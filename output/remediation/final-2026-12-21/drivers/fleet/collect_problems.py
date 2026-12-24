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
        if flow.get("workflowName") not in ("brief-fleet", "lanes-to-the-end"):
            continue
        fleet = flow["result"]["name"] if isinstance(flow.get("result"), dict) else None  # a lane names the fleet in each label
        journal = session / "subagents/workflows" / flow["runId"] / "journal.jsonl"  # the result names at most 60 remarks, the journal all
        labels = {}
        for line in journal.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row["type"] == "started":
                labels[row["agentId"]] = row["label"].split(":", 1)
            elif row["type"] == "result" and isinstance(row["result"], dict) and row["result"].get("problem"):
                name, batch = labels[row["agentId"]]
                entry = (flow["runId"], batch, row["result"]["problem"])
                if entry not in known:
                    known.add(entry)
                    new.append(dict(zip(("run", "fleet", "batch", "remark"), (entry[0], fleet or name, *entry[1:]), strict=True)))
    with OUT.open("a", encoding="utf-8", newline="\n") as handle:
        for row in new:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{len(known)} known, {len(new)} new -> {OUT}")


main(Path(sys.argv[1]))
