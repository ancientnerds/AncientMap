"""Before and after of the campaign: two site-review snapshots compared.

    before_after.py output/remediation/final-2026-12-21/spot-5/SNAPSHOT-1.jsonl
"""

import collections
import json
import sys

BEFORE = "output/remediation/final-2026-12-21/review/SNAPSHOT-1.jsonl"
FIELDS = ("description", "card", "name", "site_type", "period_name", "period_start", "source_url", "thumbnail_url", "country")


def load(path):
    with open(path, encoding="utf-8") as fh:
        return {row["site_id"]: row for row in map(json.loads, fh)}


def stats(sites):
    rows = sites.values()
    lengths = sorted(len(r["description"]) for r in rows if r["description"])
    dated = [r for r in rows if r["period_start"] is not None or (r["period_name"] and r["period_name"] != "Undated")]
    system = collections.Counter(str((r.get("description_provenance") or {}).get("ai_system"))[:60] for r in rows)
    checked = [r for r in rows if r["card"] and ((r.get("card_provenance") or {}).get("verify") or {}).get("verdict") == "VERIFIED"]
    return {
        "sites": len(sites),
        "descriptions": len(lengths),
        "under_450": sum(1 for n in lengths if n < 450),
        "median_length": lengths[len(lengths) // 2],
        "cards": sum(1 for r in rows if r["card"]),
        "cards_web_verified": len(checked),
        "dated": len(dated),
        "site_type": sum(1 for r in rows if r["site_type"] and r["site_type"] != "Unknown"),
        "source_link": sum(1 for r in rows if r["source_url"]),
        "picture": sum(1 for r in rows if (r.get("picture") or {}).get("url") or r.get("thumbnail_url")),
        "wikidata": sum(1 for r in rows if r["qids"]),
        "written_by": system.most_common(6),
    }


def main():
    a, b = load(BEFORE), load(sys.argv[1])
    print("before", json.dumps(stats(a), ensure_ascii=False))
    print("after ", json.dumps(stats(b), ensure_ascii=False))
    common = set(a) & set(b)
    print("new", len(set(b) - set(a)), "gone", len(set(a) - set(b)))
    for f in FIELDS:
        print("changed", f, sum(1 for i in common if a[i][f] != b[i][f]))
    moved = {i for i in common if abs(a[i]["lat"] - b[i]["lat"]) + abs(a[i]["lon"] - b[i]["lon"]) > 1e-6}
    print("changed point", len(moved))
    touched = {i for i in common if any(a[i][f] != b[i][f] for f in (*FIELDS, "qids"))} | moved
    print("changed anything", len(touched))


if __name__ == "__main__":
    main()
