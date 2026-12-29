"""Poll a Theo research run via SSH, log progress, capture issues for post-mortem.

Runs until the research reaches a terminal state, including a ready dossier. Every poll:
- Records status, sites_found, tools_used, error_message
- Pulls the last 5 min of API logs via ssh, filters for warnings/errors/key markers
- Accumulates a deduped issue list in C:/tmp/theo_regen/<short_rid>_issues.json

When done, dumps the full result + a final issue summary.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.merge_rewrites import write_json_atomic

REQUEST_ID = "4a873c4d-49c5-46ee-90ec-bbd49346f1c6"
SHORT = REQUEST_ID.split("-")[0]
# Prod tokens expire and must never live in the repo — grab a fresh one from
# the browser session (see memory: reference_theo_jwt_secret) and export it.
TOKEN = os.environ["THEO_JWT"]

OUT_DIR = Path("C:/tmp/theo_regen")
RESULT_PATH = OUT_DIR / f"{SHORT}.json"
PROGRESS_LOG = OUT_DIR / f"{SHORT}_progress.log"
ISSUES_PATH = OUT_DIR / f"{SHORT}_issues.json"

# Patterns we treat as noteworthy issues. Each entry is (category, regex).
# Anything matching the regex gets recorded with the timestamp + raw line.
ISSUE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("llm_failure", re.compile(r"coherence_pass LLM failure")),
    ("llm_fallback", re.compile(r"MiniMax did not return tool_use block")),
    ("adapter_error", re.compile(r"search failed for .* 'section_text'")),
    ("rate_limit", re.compile(r"rate limited|status 429")),
    ("rate_limit_long", re.compile(r"backing off (?:[5-9]|[1-9][0-9])s")),  # >=5s
    ("error", re.compile(r"\bERROR\b")),
    ("traceback", re.compile(r"Traceback|raise [A-Z]")),
    ("hallucination_trigger", re.compile(r"hallucinat", re.IGNORECASE)),
    ("strip_legacy_refs", re.compile(r"Stripped LLM-emitted References")),
    ("strip_orphan", re.compile(r"Stripped \d+ orphan")),
    ("scrub_hex", re.compile(r"Scrubbed \d+ hex")),
    ("audit_failure", re.compile(r"audit_passed.*False|orphaned_refs.*[1-9]")),
    ("numeric_conflict", re.compile(r"numeric_conflict|high_numeric_conflicts")),
    ("contradiction_high", re.compile(r"high_contradictions.*[1-9]")),
    ("paper_step", re.compile(r"\bStep \d+(?:\.\d+)?(?:[a-z])?[: ]")),
    ("specialist_done", re.compile(r"specialist.*(?:completed|finished)")),
    ("write_section", re.compile(r"(?:section_writer|writing section)")),
    ("coherence_pass", re.compile(r"coherence_pass|run_coherence")),
    ("publish_ready", re.compile(r"publish|finalize_references")),
]


def ssh_run(cmd: str, timeout: int = 60) -> str:
    out = subprocess.run(
        ["ssh", "ancientnerds", cmd],
        check=True,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return out.stdout


class StatusUnavailable(Exception):
    """The API answered without the status. The next poll may get it."""


class StatusRefused(Exception):
    """The API will not answer this request on the next poll either."""


def fetch_status() -> dict:
    # curl exits 0 for every HTTP answer, so it prints the code behind the body.
    cmd = (
        f"curl -s -w '\\n%{{http_code}}' -H \"Authorization: Bearer {TOKEN}\" "
        f"http://localhost:8000/api/theo/research/{REQUEST_ID}"
    )
    body, _, code = ssh_run(cmd).rpartition("\n")
    if code.startswith("4") and code != "429":
        raise StatusRefused(f"HTTP {code}")
    if code != "200":
        raise StatusUnavailable(f"HTTP {code}")
    try:
        return json.loads(body)
    except ValueError:
        raise StatusUnavailable("the reply is not JSON") from None


def fetch_recent_logs(since: str = "2m") -> str:
    return ssh_run(f"docker logs ancient_nerds_api --since {since} 2>&1")


def classify_line(line: str) -> str | None:
    for category, pattern in ISSUE_PATTERNS:
        if pattern.search(line):
            return category
    return None


def _issue_key(category: str, line: str) -> str:
    body = line.split("|", 4)[-1].strip() if "|" in line else line
    return f"{category}|{body[:200]}"


def update_issues(seen: set[str], issues: dict[str, list[dict]], log_text: str) -> int:
    """Walk log lines, classify, add to issues dict. Returns count of new issues."""
    new = 0
    for raw_line in log_text.splitlines():
        # Strip the ANSI escape codes Loguru emits in container output
        line = re.sub(r"\x1b\[[\d;]*m", "", raw_line)
        category = classify_line(line)
        if not category:
            continue
        # Dedup key: category + the first 200 chars of the line (after timestamp)
        key = _issue_key(category, line)
        if key in seen:
            continue
        seen.add(key)
        issues.setdefault(category, []).append(
            {"time": datetime.now(UTC).isoformat(), "line": line[:500]}
        )
        new += 1
    return new


def write_progress(msg: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    with PROGRESS_LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def _load_issues() -> dict[str, list[dict]]:
    try:
        issues = json.loads(ISSUES_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError as exc:
        raise ValueError(f"Invalid issues file: {ISSUES_PATH}") from exc
    if not isinstance(issues, dict) or any(
        not isinstance(items, list)
        or any(
            not isinstance(item, dict) or not isinstance(item.get("line"), str) for item in items
        )
        for items in issues.values()
    ):
        raise ValueError(f"Invalid issues file: {ISSUES_PATH}")
    return issues


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    issues = _load_issues()
    seen = {
        _issue_key(category, item["line"]) for category, items in issues.items() for item in items
    }
    last_status = ""
    last_sites = -1
    start = time.time()

    write_progress(f"monitor started for {REQUEST_ID}")

    while True:
        try:
            data = fetch_status()
        except StatusRefused as exc:
            write_progress(f"status request refused: {exc}")
            return 1
        except (OSError, subprocess.SubprocessError, StatusUnavailable) as exc:
            # A subprocess exception includes the full authenticated command.
            cause = exc if isinstance(exc, StatusUnavailable) else type(exc).__name__
            write_progress(f"status fetch error: {cause}")
            time.sleep(30)
            continue

        if not isinstance(data, dict) or data.get("id") != REQUEST_ID:
            write_progress("Missing or mismatched research request ID")
            return 1
        status = data.get("status")
        result = data.get("result")
        exit_code: int | None
        if status == "completed":
            # Older reports used the paper or paper_text key.
            report = None
            if isinstance(result, dict):
                report = result.get("report", result.get("paper", result.get("paper_text")))
            if not isinstance(report, str) or not report.strip():
                write_progress("Completed research has no report")
                return 1
            exit_code = 0
        elif status == "researched":
            dossier = result.get("dossier") if isinstance(result, dict) else None
            if not isinstance(dossier, dict) or not dossier:
                write_progress("Finished research has no dossier")
                return 1
            exit_code = 0
        elif status in ("failed", "cancelled", "expired"):
            exit_code = 2
        elif status in ("queued", "running", "deferred"):
            exit_code = None
        else:
            write_progress("Missing or unknown research status")
            return 1
        sites = data.get("sites_found")
        elapsed = int(time.time() - start)

        if status != last_status or sites != last_sites:
            write_progress(
                f"status={status} sites={sites} tools={data.get('tools_used')} "
                f"duration_ms={data.get('duration_ms')} elapsed={elapsed}s"
            )
            last_status, last_sites = status, sites

        # Pull recent logs and harvest issues
        try:
            log_text = fetch_recent_logs(since="2m")
        except (OSError, subprocess.SubprocessError) as exc:
            write_progress(f"log fetch error: {type(exc).__name__}")
        else:
            n_new = update_issues(seen, issues, log_text)
            if n_new:
                write_progress(
                    f"+{n_new} new issue entries (total {sum(len(v) for v in issues.values())})"
                )
                write_json_atomic(ISSUES_PATH, issues)

        if exit_code is not None:
            write_json_atomic(RESULT_PATH, data)
            # One last log harvest with a wider window for the final phase.
            try:
                final_log = fetch_recent_logs(since="10m")
            except (OSError, subprocess.SubprocessError) as exc:
                write_progress(f"final log fetch error: {type(exc).__name__}")
                return 1
            update_issues(seen, issues, final_log)
            write_json_atomic(ISSUES_PATH, issues)
            write_progress(f"FINAL status={status} elapsed={elapsed}s")
            write_progress(f"result -> {RESULT_PATH}")
            write_progress(
                f"issues -> {ISSUES_PATH} ({sum(len(v) for v in issues.values())} total)"
            )
            return exit_code

        time.sleep(90)  # poll every 90s — enough granularity, easy on the API


if __name__ == "__main__":
    sys.exit(main())
