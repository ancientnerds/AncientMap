"""Closing rows for the sites a picture stage searched without a result: every open `picture` point they answer.

    ./.venv/Scripts/python.exe -X utf8 $DRV/close_outcomes.py --run-dir $C [--dry-run]
    ... goal_status.py close --from <the file it prints>

The search answers for a site when its row of `D17_OUTCOMES.jsonl` says that Commons holds no candidate for its item
and names, or that no candidate passed the three looks (prefilter, depicts, re-check). A planned, refused or unclaimed
target is no answer. A gap or an unclear picture closes as `no-source`; a picture a review calls wrong stays open.
The evidence is one text file per stage, `drivers/images/evidence/<stage>.txt`: per site what was found and refused.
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
ANSWERS = {"no_candidate", "none_confirmed"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    found = {r["site_id"]: r for r in map(json.loads, (args.run_dir / "D17_OUTCOMES.jsonl").read_text(encoding="utf-8").splitlines())}
    campaign = G.read_campaign(ROOT / HERE)
    evidence = HERE / "drivers/images/evidence" / f"{args.run_dir.name}.txt"
    now = datetime.now(UTC).isoformat(timespec="seconds")
    rows, text, counts = [], [], collections.Counter()
    for point in G.open_points(G.read_live(), campaign.review, campaign.ledger):
        r = found.get(point.site_id)
        if point.aspect != "picture" or r is None:
            continue
        if r["research"] not in ANSWERS or point.kind == "falsch":
            counts[f"left open: {r['research']}/{point.kind}"] += 1
            continue
        counts[f"{point.kind} -> no-source"] += 1
        rows.append({"site_id": point.site_id, "aspect": "picture", "outcome": "no-source", "evidence": {"path": evidence.as_posix()}, "by": "images", "at": now})
        text.append(f"{point.site_id}  {r['name']} ({r['country']})\n    {r['research']}: {r['detail']}\n")
    print(json.dumps(counts, ensure_ascii=False))
    if args.dry_run or not rows:
        return 0
    (ROOT / evidence).parent.mkdir(exist_ok=True)
    head = (
        f"Picture stage {args.run_dir.name}: Wikimedia Commons searched by the Commons category and the pictures (P18) of the site's\n"
        "Wikidata item, the pictures of its Wikipedia articles and its names. A picture counts only when it shows this site,\n"
        "is at least 800x300 and carries a free licence; every candidate was looked at up to three times (prefilter, depicts, re-check).\n\n"
    )
    (ROOT / evidence).write_text(head + "".join(text), encoding="utf-8", newline="\n")
    out = HERE / "closings" / f"{args.run_dir.name}-picture-no-source.jsonl"
    (ROOT / out).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8", newline="\n")
    print(out.as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
