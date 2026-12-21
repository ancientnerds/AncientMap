"""One step of a card run (lane WB, contract shorts-v1): does everything that is due and needs no
agent, then prints one JSON line - the batches that wait for an agent, a wait, or the end.

    ./.venv/Scripts/python.exe -X utf8 output/remediation/final-2026-12-21/drivers/cards/card_step.py RUN

Order of the stages: write, rate, check, two rewrites with rate and check, verify, rewrite-v, check-v,
verify2, then outcomes and the judge. A stage is exported once, its open batches get a brief file each,
its import runs when every answer is in. A batch whose checker passed the seeded defect is voided and
asked again. An import that could not fetch a page for a passing reason is repeated after a wait,
before the next export (`transient_failures`). Nothing here writes to production.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
PY = "./.venv/Scripts/python.exe"
RUNNER = "scripts/remediation/teaser/run.py"
HANDOFF = "scripts/remediation/opus_handoff.py"
HERE = Path("output/remediation/final-2026-12-21/drivers/cards")
STAGES = ("write", "rate", "check", "rewrite1", "rate1", "check1", "rewrite2", "rate2", "check2",
          "verify", "rewrite-v", "check-v", "verify2")
FETCHING = ("verify", "verify2")
MAX_WAITS = 4


def tool(*args: str) -> tuple[int, str, str]:
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    done = subprocess.run([PY, "-X", "utf8", *args], capture_output=True, text=True, encoding="utf-8", env=env)
    return done.returncode, done.stdout, done.stderr


def note(run: str, text: str) -> None:
    with (HERE / "NOTES.md").open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {run} {text}\n")


def finish(run: str, status: str, did: list[str], **more: object) -> None:
    print(json.dumps({"status": status, "run": run, "did": did, **more}, ensure_ascii=False))
    sys.exit(0)


def blocked(run: str, did: list[str], what: str) -> None:
    note(run, "BLOCKED " + what[:600].replace("\n", " "))
    finish(run, "blocked", did, jobs=[], blocked_on=what[:3000])


def open_jobs(run: str, stage: str, did: list[str]) -> list[dict[str, object]]:
    """A brief file for every batch of the round with an open answer."""
    folder = f"output/remediation/handoff/teaser-{run}-{stage}"
    code, text, err = tool(HANDOFF, "validate", "--dir", folder)
    try:
        check = json.loads(text)
    except ValueError:
        blocked(run, did, f"validate {folder}: exit {code}: {err[-1500:]}")
    if check["malformed"] or check["stale"] or check["orphans"]:
        blocked(run, did, f"{folder}: " + json.dumps({k: check[k] for k in ("malformed", "stale", "orphans")})[:2500])
    missing: dict[str, list[str]] = {}
    for line in check["missing"]:
        missing.setdefault(line["batch_id"], []).append(line["label"])
    if not missing:
        return []
    code, text, err = tool(RUNNER, "agents", "--run", f"output/remediation/teaser/runs/{run}", "--handoff", folder)
    if code:
        blocked(run, did, f"agents {folder}: {err[-1500:]}")
    briefs = HERE / "briefs"
    briefs.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    jobs = []
    for job in json.loads(text):
        batch = job["batch_id"]
        labels = missing.get(batch)
        if not labels:
            continue
        scratch = Path(folder + "-scratch") / batch
        left = [scratch / f"{label}.json" for label in labels if (scratch / f"{label}.json").exists()]
        if left:
            aside = scratch / f"stopped-{stamp}"
            aside.mkdir(parents=True)
            for path in left:
                path.replace(aside / path.name)
        name = briefs / f"{run}-{batch}.txt"
        name.write_text(
            "Working directory: C:/PythonProjects/AncientMap (Git Bash; run every command from there, with the "
            "paths exactly as given). Python: ./.venv/Scripts/python.exe. You are one answering agent of the card "
            f"lane, run {run}, stage {stage}. The brief below is your whole job: follow it exactly and do nothing "
            "else. Write only into your batch's scratch directory (create files with a Bash heredoc or Python) and "
            "record only through opus_handoff.py as the brief says; touch no other file, run no git command. At the "
            "end report in one line how many answers you recorded, and every problem.\n\n--- BRIEF ---\n"
            + job["brief"] + "\n--- END BRIEF ---\n", encoding="utf-8", newline="\n")
        jobs.append({"label": f"{run.removeprefix('wb-shorts-')}:{batch}", "brief_file": f"{ROOT.as_posix()}/{name.as_posix()}",
                     "effort": job["effort"], "web": job["max_parallel"] is not None, "open": len(labels)})
    return jobs


def waits(run: str, stage: str) -> Path:
    return HERE / "waits" / f"{run}-{stage}.json"


def wait_or_go(run: str, stage: str, failing: list[object], did: list[str]) -> None:
    """A page that failed for a passing reason is tried again up to MAX_WAITS times, 10 minutes apart."""
    path = waits(run, stage)
    if not failing:
        path.unlink(missing_ok=True)
        return
    count = json.loads(path.read_text(encoding="utf-8"))["count"] + 1 if path.exists() else 1
    if count > MAX_WAITS:
        did.append(f"{stage}: {len(failing)} page(s) still failing after {MAX_WAITS} tries, going on")
        note(run, did[-1])
        path.unlink()
        (path.parent / f"{run}-{stage}.given-up").write_text(json.dumps(failing, ensure_ascii=False), encoding="utf-8")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"count": count, "failing": failing}, ensure_ascii=False), encoding="utf-8")
    finish(run, "wait", did + [f"{stage}: {len(failing)} page(s) failed for a passing reason, try {count}"], seconds=600, jobs=[])


def main(run: str) -> None:
    os.chdir(ROOT)
    root = Path("output/remediation/teaser/runs") / run
    did: list[str] = []
    if not (root / "RUN.json").exists():
        blocked(run, did, f"{root} is not selected")
    lock = HERE / "locks" / run
    lock.parent.mkdir(parents=True, exist_ok=True)
    try:
        lock.mkdir()
    except FileExistsError:
        finish(run, "busy", ["another step of this run is at work: " + (lock / "pid").read_text(encoding="utf-8")], jobs=[])
    try:
        (lock / "pid").write_text(str(os.getpid()), encoding="utf-8")
        step(run, root, did)
    finally:
        (lock / "pid").unlink(missing_ok=True)
        lock.rmdir()


def take(run: str, root: Path, stage: str, did: list[str]) -> list[dict[str, object]]:
    """Import one answered stage; the jobs of voided batches when a checker passed its canary."""
    code, text, err = tool(RUNNER, "import", "--run", root.as_posix(), "--stage", stage)
    if code:
        found = re.search(r"the checker of batch\(es\) (.+?) passed the seeded-defect card", err)
        if not found:
            blocked(run, did, f"import {stage}: {err[-2500:]}")
        for batch in found.group(1).split(", "):
            code, text, err = tool(RUNNER, "void-batch", "--run", root.as_posix(), "--handoff",
                                   f"output/remediation/handoff/teaser-{run}-{stage}", "--batch-id", batch)
            if code:
                blocked(run, did, f"void-batch {batch}: {err[-1500:]}")
            did.append(f"voided {batch}")
            note(run, did[-1])
        return open_jobs(run, stage, did)
    result = json.loads(text)
    did.append(f"imported {stage}: " + json.dumps({k: v for k, v in result.items() if isinstance(v, (int, str))}, ensure_ascii=False)[:300])
    note(run, did[-1])
    if stage in FETCHING:
        wait_or_go(run, stage, result.get("transient_failures") or [], did)
    return []


def step(run: str, root: Path, did: list[str]) -> None:
    for number, stage in enumerate(STAGES):
        folder = Path(f"output/remediation/handoff/teaser-{run}-{stage}")
        if (root / f"STAGE-{stage}.jsonl").exists():
            if stage in FETCHING and waits(run, stage).exists():
                take(run, root, stage, did)
            continue
        if not folder.exists():
            code, text, err = tool(RUNNER, "export", "--run", root.as_posix(), "--stage", stage, "--handoff", folder.as_posix())
            if code:
                blocked(run, did, f"export {stage}: {err[-2500:]}")
            result = json.loads(text)
            if result["questions"] == 0:
                continue
            did.append(f"exported {stage}: {result['questions']} questions")
            note(run, did[-1])
        jobs = open_jobs(run, stage, did)
        if not jobs:
            jobs = take(run, root, stage, did)
        if jobs:
            finish(run, "jobs", did, stage=stage, jobs=jobs)
    if not (root / "OUTCOMES.jsonl").exists():
        code, text, err = tool(RUNNER, "outcomes", "--run", root.as_posix())
        if code:
            blocked(run, did, f"outcomes: {err[-2500:]}")
        did.append("outcomes: " + " ".join(text.split())[:400])
        note(run, did[-1])
    folder = Path(f"output/remediation/handoff/teaser-{run}-judge")
    if not folder.exists():
        code, text, err = tool(RUNNER, "judge-export", "--run", root.as_posix(), "--handoff", folder.as_posix())
        if code:
            blocked(run, did, f"judge-export: {err[-2500:]}")
        did.append("judge exported: " + " ".join(text.split())[:200])
        note(run, did[-1])
    if not (root / "JUDGE.jsonl").exists() or waits(run, "judge").exists():
        jobs = open_jobs(run, "judge", did)
        if jobs:
            finish(run, "jobs", did, stage="judge", jobs=jobs)
        code, text, err = tool(RUNNER, "judge-import", "--run", root.as_posix())
        if not text.strip():
            blocked(run, did, f"judge-import: exit {code}: {err[-2500:]}")
        result = json.loads(text)
        did.append("judge imported: " + json.dumps({k: v for k, v in result.items() if isinstance(v, (int, str, float))})[:300])
        note(run, did[-1])
        wait_or_go(run, "judge", result.get("transient_failures") or [], did)
    finish(run, "done", did, jobs=[])


if __name__ == "__main__":
    main(sys.argv[1])
