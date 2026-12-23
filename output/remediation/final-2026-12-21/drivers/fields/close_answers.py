"""Closing rows for the field questions a run answered without a write: the value stands, or no source settles it.

    ./.venv/Scripts/python.exe -X utf8 output/remediation/final-2026-12-21/drivers/fields/close_answers.py --run $P [--dry-run]
    ... goal_status.py close --from <the file it prints>

A point is taken only while it is open today (`goal_status.open_points`) and the answer is later than the review:
`keep` closes a finding as `confirmed` with a machine-found quote; `unresolved` closes a gap or an unclear finding as
`no-source`; a value the review calls wrong and nobody could replace with a source goes to the owner (`owner`).
The evidence is one text file per run, `drivers/fields/evidence/<wave>.txt`: what was asked, the quotes, the reason.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
import goal_status as G  # noqa: E402

ASPECT = {"country": "location", "period_start": "period", "coordinates": "location", "site_type": "site_type", "source_url": "source_url"}
HERE = Path("output/remediation/final-2026-12-21")


def outcome_of(kind: str, decision: str, quotes: list[dict]) -> str | None:
    if decision == "keep" and kind != "Lücke" and any(q["outcome"] == "found" for q in quotes):
        return "confirmed"
    if decision in ("unresolved", "held"):  # held: the second check could not confirm the new value
        return "owner" if kind == "falsch" else "no-source"
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--skip", type=Path, help="JSON lines with a site_id: sites a later run still asks")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    skipped = {json.loads(line)["site_id"] for line in args.skip.read_text(encoding="utf-8").splitlines()} if args.skip else set()
    read = [json.loads(line) for line in (args.run / "DECISIONS.jsonl").read_text(encoding="utf-8").splitlines()]
    read.sort(key=lambda d: d["field"] == "coordinates")  # a finding about the place is settled by its point where one was asked
    decisions = {(d["site_id"], ASPECT[d["field"]]): d for d in read if d["site_id"] not in skipped}
    live = G.read_live()
    campaign = G.read_campaign(ROOT / HERE)
    evidence = HERE / "drivers/fields/evidence" / f"{args.run.name}.txt"
    now = datetime.now(UTC).isoformat(timespec="seconds")
    rows, text, counts = [], [], collections.Counter()
    for point in G.open_points(live, campaign.review, campaign.ledger, campaign.second):
        found = decisions.get((point.site_id, point.aspect))
        outcome = None if found is None else outcome_of(point.kind, found["decision"], found["quotes"])
        counts[(point.aspect, point.kind, found and found["decision"], outcome)] += found is not None
        if outcome is None:
            continue
        quotes = [q for q in found["quotes"] if q["outcome"] == "found"]
        first = found.get("adversarial") or {}
        text.append("\n".join([
            f"## {point.site_id} {point.name} - {found['field']}: {found['decision']} (stored {found['stored']!r}), {found['answered_by']}",
            *(f"quote: {q['quote']}\n  at {q['source']}" for q in quotes),
            f"reason: {found['reasoning']}",
            *([f"second reader ({first['answered_by']}): {first['verdict']}: {first['reason']}"] if first else []),
        ]))
        proof = {"path": evidence.as_posix()} | ({"quote": quotes[0]["quote"]} if outcome == "confirmed" else {})
        rows.append({"site_id": point.site_id, "aspect": point.aspect, "outcome": outcome, "evidence": proof, "by": "fields", "at": now})
    for key, n in sorted(counts.items(), key=str):
        if n:
            print(n, *key)
    if args.dry_run:
        return 0
    if not rows:  # an earlier call closed them all: its evidence and its rows stay as they are
        print(json.dumps({"rows": 0}))
        return 0
    evidence.parent.mkdir(exist_ok=True)
    with (ROOT / evidence).open("a", encoding="utf-8", newline="\n") as file:  # a second call must not erase what the first one's closings rest on
        file.write("\n\n".join(text) + "\n\n")
    out = HERE / "closings" / f"fields-answers-{args.run.name}.jsonl"
    (ROOT / out).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8", newline="\n")
    print(json.dumps({"rows": len(rows), "file": out.as_posix()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
