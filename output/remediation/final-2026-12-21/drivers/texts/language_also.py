"""The list of a rewriting run after the language check: every text with a finding of `lang-1`, and every short one that can grow.

    $PY output/remediation/final-2026-12-21/drivers/texts/language_also.py --run X/lang-1 --packets p001 p060 --out ALSO.json --ids IDS.txt [--skip IDS.txt ...]

ALSO.json is what `start_wn.sh RUN ALSO.json REFS.jsonl` takes: `[{"site_id", "reason"}]`. Only answers that `language_check.py import` took count. The reason carries the findings word
for word (claim, what is right, address, quote), the open points of earlier readers that this one did not settle, and for a
text under 450 characters the facts the articles in other languages add, each with its words.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

TAIL = ("The old text rests on the English Wikipedia article alone. PAGES hold the articles in other languages and pages outside Wikipedia: rest the new text on the pages outside "
        "Wikipedia wherever they carry a statement, and leave out what such a page contradicts. All Wikipedias together are one witness.")  # fmt: skip


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--packets", nargs=2, required=True, metavar=("FIRST", "LAST"))
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--ids", type=Path, required=True)
    ap.add_argument("--points", type=Path, help="OPEN.jsonl: the open points of earlier readers")
    ap.add_argument("--skip", type=Path, nargs="*", default=[])
    args = ap.parse_args()
    imported = {r["site_id"] for r in rows(args.run / "READ.jsonl")}
    skip = {x for path in args.skip for x in path.read_text(encoding="utf-8").split()}
    said, facts, settled, before = defaultdict(list), {}, Counter(), defaultdict(list)
    for path in sorted((args.run / "web").glob("p*.jsonl")):
        if not args.packets[0] <= path.stem <= args.packets[1]:
            continue
        for w in rows(path):
            if w["site_id"] in skip or w["site_id"] not in imported:
                continue
            if w["aspect"] == "description" and w["result"] in ("error", "unclear"):
                said[w["site_id"]].append(f"{w['result']}: \"{w['claim']}\" - {w['detail']} ({w['url']}: \"{w['quote']}\")")
            elif w["aspect"] == "description":
                settled[w["site_id"]] += 1
            elif w["aspect"] == "extend" and w["result"] == "facts":
                facts[w["site_id"]] = "; ".join(f"{f['fact']} ({f['lang']}: \"{f['quote']}\")" for f in w["facts"])
    for p in rows(args.points) if args.points else []:
        if p["aspect"] == "description" and p["site_id"] in said and not settled[p["site_id"]]:
            before[p["site_id"]].append(p["detail"])
    counted = {"with_a_finding": len(said), "short": len(facts), "only_short": len(set(facts) - set(said)), "settled_only": len(set(settled) - set(said))}
    out = []
    for site_id in dict.fromkeys([*said, *facts]):
        told = " ".join(said[site_id])
        parts = said[site_id] + [f"an earlier reader: {x}" for x in before[site_id] if x.split(" (source: ")[0] not in told]
        if site_id in facts:
            parts.append(f"The text is under 450 characters; the articles in other languages add about this place: {facts[site_id]}. Take in what serves a visitor; the new text has at least 450 characters.")
        out.append({"site_id": site_id, "reason": " || ".join([*parts, TAIL])})
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    args.ids.write_text("".join(x["site_id"] + "\n" for x in out), encoding="utf-8", newline="\n")
    print(json.dumps({"texts": len(out), **counted}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
