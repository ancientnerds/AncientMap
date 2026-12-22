"""What the agents of the fleets told the orchestrator, out of the session's workflow files into PROBLEMS.jsonl.

    ./.venv/Scripts/python.exe -X utf8 output/remediation/final-2026-12-21/drivers/fleet/collect_problems.py SESSION_DIR

One line per finished batch with a remark ({run, fleet, batch, remark}); a second call adds only what is new."""

import json
import sys
from pathlib import Path

OUT = Path(__file__).with_name("PROBLEMS.jsonl")


def main(session: Path) -> None:
    known = set()
    if OUT.exists():
        for line in OUT.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            known.add((row["run"], row["batch"], row["remark"]))
    new = []
    for path in sorted((session / "workflows").glob("wf_*.json")):
        flow = json.loads(path.read_text(encoding="utf-8"))
        result = flow.get("result")
        if flow.get("workflowName") != "brief-fleet" or not isinstance(result, dict):
            continue
        for problem in result.get("problems", []):
            batch, _, remark = problem.partition(": ")
            if (flow["runId"], batch, remark) not in known:
                new.append({"run": flow["runId"], "fleet": result["name"], "batch": batch, "remark": remark})
    with OUT.open("a", encoding="utf-8", newline="\n") as handle:
        for row in new:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{len(known)} known, {len(new)} new -> {OUT}")


main(Path(sys.argv[1]))
