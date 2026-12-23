"""One review row per site with the field findings that stand open, for `open_fields.py --review`.

    $PY review_file.py --out output/remediation/final-2026-12-21/second/FIELDS-<label>.jsonl

`open_fields.py` reads one file and one row per site; the campaign's findings lie in two (the site review and the
looks after it). What stands is decided as in `goal_status.py`: the latest word on an aspect, without the closed ones.
`read_at` is the time the row that holds the finding read the site, so a value written since is not asked.
`round` counts the looks at the site up to the one that holds the finding: `open_fields.py` tells two questions apart by
round and day only, and several looks on one day are different questions.
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
import goal_status as GS  # noqa: E402

HERE = ROOT / "output/remediation/final-2026-12-21"
FIELDS = ("location", "period", "site_type", "source_url")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    campaign = GS.read_campaign(HERE)
    closed = GS.closing_rows(campaign.ledger)
    read_at = {}  # (site, time of the row) -> when that row read the site
    look, looks = {}, Counter()  # (site, time of the row) -> which look at the site it was
    for row in [*campaign.review, *campaign.second]:
        read_at[row["site_id"], row["at"]] = row["read_at"]
        looks[row["site_id"]] += 1
        look[row["site_id"], row["at"]] = looks[row["site_id"]]
    out, tally = [], Counter()
    for sid, row in GS.standing(campaign.review, campaign.second).items():
        mine = {}
        for aspect in FIELDS:
            found = row["aspects"].get(aspect)
            if found is None or found["status"] == "ok":
                continue
            if (sid, aspect) in closed and GS.moment(closed[sid, aspect]["at"]) >= GS.moment(found["at"]):
                continue
            mine[aspect] = found
            tally[f"{aspect}:{found['status']}"] += 1
        # one row carries one `read_at`: a value written since an older finding has its closing, so the latest counts
        if mine:
            times = {a: read_at[sid, f["at"]] for a, f in mine.items()}
            nth = max(look[sid, f["at"]] for f in mine.values())
            out.append({"site_id": sid, "name": row["name"], "round": nth, "aspects": mine, "read_at": max(times.values())})
    args.out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out), encoding="utf-8", newline="\n")
    print(json.dumps({"sites": len(out), "findings": dict(sorted(tally.items()))}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
