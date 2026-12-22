"""Closing rows for the scope lane (D20, D162): a record that stays is `confirmed`, a disputed one goes to the owner.

    ./.venv/Scripts/python.exe -X utf8 output/remediation/final-2026-12-21/drivers/d13/close_scope.py --run-dir D [--dry-run]
    ... goal_status.py close --from <the file it prints>

D is the run directory of `identity/run.py --lane scope-window`. A record both readers want retired gets no row: its
retirement takes it off the map. A record of D13's owner list with an open `scope` point goes to the owner as well, for
which place it means decides whether it is one.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT), str(Path(__file__).resolve().parent)]
import close_owner as O  # noqa: E402
import goal_status as G  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    lane = args.run_dir / "scope-window"
    states = {r["site_id"]: r for r in O.rows_of(lane / "RESULT.jsonl")}
    answers = collections.defaultdict(list)
    for stage in ("scope-window-web", "scope-window-recheck"):
        for answer in O.rows_of(lane / stage / "DECISIONS.jsonl"):
            answers[answer["site_id"]].append(answer)
    d13 = {r["site_id"] for r in O.rows_of(O.LANE / "OWNER_LIST.jsonl")}
    campaign = G.read_campaign(ROOT / O.HERE)
    now = datetime.now(UTC).isoformat(timespec="seconds")
    label = args.run_dir.name
    evidence = O.HERE / f"drivers/d13/SCOPE_EVIDENCE_{label}.txt"
    rows, left = [], []
    for p in G.open_points(G.read_live(), campaign.review, campaign.ledger):
        if p.aspect != "scope":
            continue
        state = states.get(p.site_id, {}).get("state")
        row = {"site_id": p.site_id, "aspect": "scope", "by": "scope", "at": now}
        if state == "kept":
            quote = max((q["quote"] for q in answers[p.site_id][0]["data"]["quotes"]), key=len)
            if len(quote) < G.QU.MIN_QUOTE_CHARS:  # one word names a place and proves nothing about the record
                rows.append({**row, "outcome": "owner", "evidence": {"path": evidence.as_posix()}})
                continue
            rows.append({**row, "outcome": "confirmed", "evidence": {"path": evidence.as_posix(), "quote": quote}})
        elif state in ("rejected", "held"):
            rows.append({**row, "outcome": "owner", "evidence": {"path": evidence.as_posix()}})
        elif p.site_id in d13:
            path = O.HERE / "drivers/d13/OWNER_EVIDENCE.txt"
            rows.append({**row, "outcome": "owner", "evidence": {"path": path.as_posix()}})
        else:
            left.append((p.site_id, state))
    print(json.dumps(collections.Counter(r["outcome"] for r in rows)), "left:", left)
    if args.dry_run:
        return 0
    text = [
        "\n".join([f"## {s} - {r['verdict']}, {r['state']}: is it a site inside the scope?", *map(O.said, answers[s])])
        for s, r in sorted(states.items())
    ]
    (ROOT / evidence).write_text("\n\n".join(text) + "\n", encoding="utf-8", newline="\n")
    out = O.HERE / f"closings/{label}.jsonl"
    (ROOT / out).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8", newline="\n")
    print(out.as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
