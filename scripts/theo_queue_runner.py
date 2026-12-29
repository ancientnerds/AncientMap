"""Theo batch runner for the ENTITÄT 54-prompt set.

Submits every theo_prompts/T*.txt to the Theo API one at a time, polls
until research finishes, and writes each result's metadata to reports/.
Only completed papers have markdown. A researched dossier awaits a writer.
Resume polls the saved request ID. If submission was interrupted before
an ID arrived, reconcile that request with the API before retrying.

Reads the JWT from $THEO_TOKEN env var, falls back to ~/.theo_token.
NEVER log the token. NEVER commit the env file.

Usage on VPS:
    THEO_TOKEN=$(cat ~/.theo_token) \\
    python3 scripts/theo_queue_runner.py \\
        --prompts /var/www/ancientnerds/../FantasyAdventure/docs/entitaet/research/theo_prompts \\
        --out /var/www/ancientnerds/../FantasyAdventure/docs/entitaet/research/reports \\
        --api http://localhost:8000/api \\
        --poll 60 \\
        --max-parallel 1
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.merge_rewrites import write_json_atomic

DEFAULT_API = os.getenv("THEO_API", "http://localhost:8000/api")
DEFAULT_POLL = int(os.getenv("THEO_POLL", "60"))
PROGRESS_FILE = "theo_queue_progress.json"


def _load_token() -> str:
    token = os.getenv("THEO_TOKEN", "").strip()
    if token:
        return token
    p = Path.home() / ".theo_token"
    if p.exists():
        token = p.read_text(encoding="utf-8").strip()
        if token:
            return token
    print("FATAL: no THEO_TOKEN env var and no ~/.theo_token", file=sys.stderr)
    sys.exit(2)


def _http(method: str, url: str, token: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def _http_with_retry(
    method: str, url: str, token: str, body: dict | None = None, *, max_attempts: int = 5
) -> dict:
    """Retry on 429/502/503/connection-error with linear backoff."""
    last_err = None
    for attempt in range(max_attempts):
        try:
            return _http(method, url, token, body)
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code in (429, 502, 503, 504) and attempt < max_attempts - 1:
                wait = 5 * (attempt + 1)
                print(
                    f"  [http {e.code}] retry {attempt + 1}/{max_attempts - 1} in {wait}s",
                    flush=True,
                )
                time.sleep(wait)
                continue
            body_text = ""
            try:
                body_text = e.read().decode("utf-8")[:200]
            except Exception:
                pass
            raise RuntimeError(f"HTTP {e.code} {method} {url}: {body_text}") from e
        except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
            last_err = e
            if attempt < max_attempts - 1:
                wait = 5 * (attempt + 1)
                print(
                    f"  [conn {e!r}] retry {attempt + 1}/{max_attempts - 1} in {wait}s", flush=True
                )
                time.sleep(wait)
                continue
            raise
    raise RuntimeError(f"unreachable: {last_err!r}")


def _slug_from_filename(p: Path) -> str:
    # T01_polygonal-masonry.txt -> polygonal-masonry
    stem = p.stem  # "T01_polygonal-masonry"
    return re.sub(r"^T\d+_", "", stem)


def _read_question(p: Path) -> str:
    return p.read_text(encoding="utf-8").strip()


def _load_progress(progress_path: Path) -> dict:
    try:
        return json.loads(progress_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"done": {}, "failed": {}, "in_flight": {}}


def _submit(api: str, token: str, question: str) -> str:
    # POST reserves credits and has no idempotency key. A lost response
    # does not mean the server rejected the submission.
    resp = _http("POST", f"{api}/theo/research", token, {"question": question})
    return resp["id"]


def _poll(api: str, token: str, request_id: str, slug: str, poll_sec: int) -> dict:
    """Poll until status is terminal. Returns the final result dict."""
    terminal = {"completed", "researched", "failed", "cancelled", "expired"}
    last_status = None
    t0 = time.monotonic()
    while True:
        row = _http_with_retry("GET", f"{api}/theo/research/{request_id}", token)
        status = row["status"]
        if not status:
            raise ValueError(f"{request_id}: missing research status")
        elapsed = int(time.monotonic() - t0)
        if status != last_status:
            mins = elapsed // 60
            secs = elapsed % 60
            print(f"  [{slug}] {status} ({mins}m{secs}s)", flush=True)
            last_status = status
        if status in terminal:
            return row
        time.sleep(poll_sec)


def _submit_with_backoff(args, token: str, question: str) -> str:
    for attempt in range(1, args.max_retries):
        try:
            return _submit(args.api, token, question)
        except urllib.error.HTTPError as exc:
            if exc.code != 429:
                raise
            delay = 30 * attempt
            print(f"  [submit] rate limited, retrying in {delay}s", flush=True)
            time.sleep(delay)
    return _submit(args.api, token, question)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompts", required=True, help="dir of T*.txt prompt files")
    ap.add_argument("--out", required=True, help="dir to write <slug>.md + .json")
    ap.add_argument("--api", default=DEFAULT_API)
    ap.add_argument("--poll", type=int, default=DEFAULT_POLL)
    ap.add_argument("--max-parallel", type=int, default=1)
    ap.add_argument("--max-retries", type=int, default=3)
    ap.add_argument("--only", default="", help="comma-separated slugs to restrict to")
    ap.add_argument("--skip-slugs", default="", help="comma-separated slugs to skip")
    ap.add_argument("--progress", default=PROGRESS_FILE)
    args = ap.parse_args()
    if args.max_retries < 1:
        ap.error("--max-retries must be positive")

    prompts_dir = Path(args.prompts)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    progress_path = Path(args.progress)
    if not progress_path.is_absolute():
        progress_path = out_dir / progress_path

    token = _load_token()

    prog = _load_progress(progress_path)
    only = {s.strip() for s in args.only.split(",") if s.strip()}
    skip = {s.strip() for s in args.skip_slugs.split(",") if s.strip()}

    # Build queue: sorted T-files, exclude done/already-on-disk
    files = sorted(prompts_dir.glob("T*.txt"))
    todo: dict[str, Path] = {}
    for f in files:
        slug = _slug_from_filename(f)
        if only and slug not in only:
            continue
        if skip and slug in skip:
            continue
        if (out_dir / f"{slug}.md").exists():
            print(f"[skip] {slug}: .md already on disk", flush=True)
            continue
        if slug in prog["done"]:
            print(f"[skip] {slug}: in progress.json done", flush=True)
            continue
        if slug in todo:
            ap.error(f"Duplicate report name {slug}: {todo[slug].name} and {f.name}")
        todo[slug] = f

    print(f"[queue] {len(todo)} prompts to process out of {len(files)} total", flush=True)
    print(f"[queue] api={args.api} poll={args.poll}s out={out_dir}", flush=True)

    for slug, f in todo.items():
        question = _read_question(f)
        if len(question) < 10:
            print(f"[skip] {slug}: question too short ({len(question)} chars)", flush=True)
            continue
        if len(question) > 4000:
            print(
                f"[warn] {slug}: question {len(question)} chars exceeds the API limit",
                flush=True,
            )

        print(f"\n=== {slug} === ({len(question)} chars)", flush=True)
        previous = prog["failed"].get(slug, {})
        if slug not in prog["in_flight"] and previous.get("reason", "").startswith("poll_failed:"):
            # Earlier versions misplaced interrupted polls under failed.
            prog["in_flight"][slug] = previous["request_id"]
        if slug not in prog["in_flight"]:
            prog["failed"].pop(slug, None)
            prog["in_flight"][slug] = None
            write_json_atomic(progress_path, prog)
            try:
                prog["in_flight"][slug] = _submit_with_backoff(args, token, question)
            except urllib.error.HTTPError as exc:
                if 400 <= exc.code < 500:
                    prog["failed"][slug] = {"reason": f"HTTP {exc.code}"}
                    del prog["in_flight"][slug]
                    write_json_atomic(progress_path, prog)
                print(f"  [submit] {slug}: {exc}", flush=True)
                if exc.code == 422:
                    # The API rejects this question. Any other error would meet the next one too.
                    continue
                return 1
            except Exception as exc:
                print(f"  [submit] {slug}: outcome unknown: {exc}", flush=True)
                return 1
        request_id = prog["in_flight"][slug]
        if not request_id:
            print(f"  [submit] {slug}: check the API for the pending request before retrying")
            return 1
        prog["failed"].pop(slug, None)
        write_json_atomic(progress_path, prog)
        print(f"  polling: {request_id}", flush=True)

        # Poll
        try:
            row = _poll(args.api, token, request_id, slug, args.poll)
        except Exception as e:
            print(f"  [poll] {slug}: {e!r}", flush=True)
            return 1

        status = row["status"]
        result = row.get("result") or {}
        if status == "researched" and result.get("dossier") is None:
            print(f"  [poll] {request_id}: researched without a dossier")
            return 1
        title = result.get("title")
        # Older payloads called the report paper or paper_text.
        paper = result.get("report", result.get("paper", result.get("paper_text")))
        if status == "completed" and (not isinstance(paper, str) or not paper.strip()):
            print(f"  [poll] {request_id}: completed without a report")
            return 1
        qs = result.get("quality_score") or {}
        score = qs.get("score")
        badge = qs.get("badge")
        paper_chars = len(paper) if paper else 0

        # Persist
        meta = {
            "slug": slug,
            "request_id": request_id,
            "title": title,
            "status": status,
            "quality_score": score,
            "badge": badge,
            "paper_chars": paper_chars,
            "llm_calls": row.get("llm_calls"),
            "total_tokens": row.get("total_tokens"),
            "sites_found": row.get("sites_found"),
            "duration_ms": row.get("duration_ms"),
            "error_message": row.get("error_message"),
            "submitted_at": row.get("created_at"),
            "completed_at": row.get("completed_at"),
            "audit_gate_failures": (
                qs.get("audit_gate_failures") if isinstance(qs, dict) else None
            ),
        }
        write_json_atomic(out_dir / f"{slug}.json", meta)

        if status == "researched":
            prog["done"][slug] = {"request_id": request_id, "status": status}
            print(f"  RESEARCHED {slug}: dossier ready, no paper yet", flush=True)
        elif status == "completed":
            (out_dir / f"{slug}.md").write_text(f"# {title or slug}\n\n{paper}\n", encoding="utf-8")
            prog["done"][slug] = {"request_id": request_id, "score": score, "badge": badge}
            verdict = (
                "TOP"
                if (isinstance(score, int) and score >= 90)
                else "OK"
                if (isinstance(score, int) and score >= 70 and paper_chars >= 4000)
                else "FLAG"
            )
            print(f"  DONE {slug}: q={score} {badge} {paper_chars}ch verdict={verdict}", flush=True)
        else:
            prog["failed"][slug] = {
                "request_id": request_id,
                "reason": row.get("error_message") or status,
            }
            print(f"  FAILED {slug}: status={status} err={row.get('error_message')}", flush=True)

        prog["in_flight"].pop(slug, None)
        write_json_atomic(progress_path, prog)

    # Summary
    done = prog["done"]
    failed = prog["failed"]
    print(
        f"\n[summary] {len(done)} done, {len(failed)} failed out of {len(todo)} processed",
        flush=True,
    )
    for slug, info in done.items():
        print(f"  OK  {slug}: q={info.get('score')} {info.get('badge')}", flush=True)
    for slug, info in failed.items():
        print(f"  FAIL {slug}: {info.get('reason')}", flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
