"""Closing rows for the records whose place lane D13 could not decide: they go to the owner.

    ./.venv/Scripts/python.exe -X utf8 output/remediation/final-2026-12-21/drivers/d13/close_owner.py [--dry-run]
    ... goal_status.py close --from <the file it prints>

`retarget/OWNER_LIST.jsonl` holds the records a web round left `undecided` or whose change the re-check rejected. Each
open `identity` point of such a record becomes `owner`, and so does its open `location` point: which place is meant
decides where it lies. The evidence is one text file with every answer of both rounds: verdict, reason, quotes.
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

HERE = Path("output/remediation/final-2026-12-21")
LANE = ROOT / "output/remediation/final-2026-10-08/identity/retarget"
ASPECTS = ("identity", "location")


def rows_of(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def said(answer: dict) -> str:
    data = answer["data"] or {}
    head = f"{answer['answered_by']} ({answer['model']}): {data.get('verdict') or answer['status']}"
    quotes = [f"  quote: {q['quote']}\n    at {q['url']} ({q['outcome']})" for q in data.get("quotes") or []]
    return "\n".join([f"{head}: {data.get('why') or answer['reason']}", *quotes])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    listed = {r["site_id"]: r for r in rows_of(LANE / "OWNER_LIST.jsonl")}
    answers = collections.defaultdict(list)
    for stage in ("retarget-web", "retarget-recheck"):
        for answer in rows_of(LANE / stage / "DECISIONS.jsonl"):
            answers[answer["site_id"]].append(answer)
    campaign = G.read_campaign(ROOT / HERE)
    evidence = HERE / "drivers/d13/OWNER_EVIDENCE.txt"
    now = datetime.now(UTC).isoformat(timespec="seconds")
    rows = [
        {"site_id": p.site_id, "aspect": p.aspect, "outcome": "owner", "evidence": {"path": evidence.as_posix()}, "by": "d13", "at": now}
        for p in G.open_points(G.read_live(), campaign.review, campaign.ledger)
        if p.site_id in listed and p.aspect in ASPECTS
    ]
    print(json.dumps(collections.Counter(r["aspect"] for r in rows)), "without an answer:", [s for s in listed if not answers[s]])
    if args.dry_run:
        return 0
    text = [
        "\n".join([f"## {s} {r['name']} - {r['state']}: which place is meant?", r["reason"], *map(said, answers[s])])
        for s, r in sorted(listed.items(), key=lambda pair: pair[1]["name"])
    ]
    (ROOT / evidence).write_text("\n\n".join(text) + "\n", encoding="utf-8", newline="\n")
    out = HERE / "closings/d13-owner-2026-12-22.jsonl"
    (ROOT / out).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8", newline="\n")
    print(out.as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
