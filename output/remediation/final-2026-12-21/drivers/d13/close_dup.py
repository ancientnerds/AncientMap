"""Closing rows of the duplicate questions (D14): two records that are different places are `confirmed`.

    ./.venv/Scripts/python.exe -X utf8 output/remediation/final-2026-12-21/drivers/d13/close_dup.py --run-dir N [--dry-run]
    ... goal_status.py close --from <the file it prints>

A member judged DISTINCT or PART_OF keeps its record: its open `duplicate` point closes with the reason of the recorded
answer. A merged pair is no case here: its `duplicate` points close as `fixed` with the stamp of the merge wave
(`close_writes.py --stamp <W>_mechanical-dup-merge-retire --aspect duplicate`), a pair the re-check rejected goes to
`dup/OWNER_LIST.jsonl` and closes as `owner`.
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


def rows_of(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    verdicts, owner = args.run_dir / "dup/dup-verdict/DECISIONS.jsonl", args.run_dir / "dup/OWNER_LIST.jsonl"
    members: dict[str, list[dict]] = collections.defaultdict(list)
    for cluster in rows_of(verdicts):
        for member in cluster["members"]:
            members[member["site_id"]].append(member)
    disputed = {r["site_id"] for r in rows_of(owner)}
    campaign = G.read_campaign(ROOT / HERE)
    now, rows, left = datetime.now(UTC).isoformat(timespec="seconds"), [], []
    for p in G.open_points(G.read_live(), campaign.review, campaign.ledger):
        if p.aspect != "duplicate":
            continue
        said = members.get(p.site_id, [])
        row = {"site_id": p.site_id, "aspect": "duplicate", "by": "d14", "at": now}
        if p.site_id in disputed:
            rows.append(row | {"outcome": "owner", "evidence": {"path": owner.as_posix()}})
        elif said and all(m["verdict"] in ("DISTINCT", "PART_OF") and m["why"] for m in said):
            quote = json.dumps(said[0]["why"], ensure_ascii=False)[1:-1]
            rows.append(row | {"outcome": "confirmed", "evidence": {"path": verdicts.as_posix(), "quote": quote}})
        else:
            left.append((p.site_id, [m["verdict"] for m in said]))
    print(json.dumps(collections.Counter(r["outcome"] for r in rows)), "left:", left)
    if not args.dry_run and rows:
        out = HERE / "closings" / f"d14-{args.run_dir.name}.jsonl"
        (ROOT / out).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8", newline="\n")
        print(out.as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
