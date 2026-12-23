"""What Commons says of each shown picture, 300 sites a reader: which pictures are of another place, or no picture of the site (P11, pictures).

    facts_packets.py --snapshot SNAPSHOT.jsonl --facts COMMONS.jsonl --run RUN --out HANDOFF_DIR --size 300     # answers: RUN/web/<packet>.jsonl
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

HEAD = """You are reader {packet} of a picture check of a curated map of ancient sites (ancientnerds.com, never cite it). {n} lines, one a site: id | our name | country | type | file name on Wikimedia
Commons | its description | its categories | how far from our point the camera stood, where it is known. Each picture stands on the page of its site as THE picture of that site. Find those that are not:
- other_place: it shows another site, another monument of the same name, another town, a museum piece of another site, a copy or reconstruction standing elsewhere.
- not_the_site: it shows an object, a map, a plan, a model, a drawing, a person, a modern building or street, not the site or its remains. (An object found at this very site: result "unclear".)
- region_or_type: it shows only the wider landscape, the region, the modern town at large, or a similar site.
Harmless: another spelling or language, a part of the site, a building within the ancient town, a view of the hill it stands on, an old photograph or an aerial view of it, a camera a few
kilometres off that looks at it, a reconstruction standing on the site itself; a modern town that has the ancient one under it when a view of its old centre or ruins is shown.
Work on this file and on web pages only; never grep or find over output/remediation, read no ledger or report. No WebSearch, no search page of any site.
1. Read the file once and mark the suspects: names that do not match, categories of another place, words like museum, model, map, plan, replica, reconstruction, a camera far away.
2. Settle each suspect on its Commons page or on an article, many in one call, at most 40 pages for the file:
     cd C:/PythonProjects/AncientMap; ./.venv/Scripts/python.exe -X utf8 scripts/remediation/web_store.py batch <<'E'
     --url 'https://commons.wikimedia.org/wiki/<file name with underscores>' --find 'Description' 'Category' --max 600
     E
3. Write one JSON object a line, with one script FILE of your own under C:/tmp/new/, into {answers}
   {{"site_id": "<full id>", "aspect": "picture", "claim": "<the file name>", "result": "error"|"unclear", "why": "other_place"|"not_the_site"|"region_or_type",
     "url": "<page>", "quote": "<its words, verbatim, that say what the picture shows>", "detail": "<one sentence>"}}
   only for the pictures that are not the site: error for another place or a thing elsewhere; unclear for an object of this very site, a plan, a landscape or a town view. And one last line
   {{"site_id": "all", "aspect": "read", "claim": "", "result": "ok", "url": "", "quote": "", "detail": "<number of lines read>"}}.
Report at the end only: how many error, how many unclear, and anything that stopped you.
"""


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def km(a: float, b: float, c: float, d: float) -> float:
    return 6371.0 * math.hypot(math.radians(d - b) * math.cos(math.radians((a + c) / 2)), math.radians(c - a))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for name in ("snapshot", "facts", "run", "out"):
        ap.add_argument(f"--{name}", type=Path, required=True)
    ap.add_argument("--size", type=int, default=300)
    a = ap.parse_args()
    sites = {s["site_id"]: s for s in rows(a.snapshot)}
    lines = []
    for f in {r["site_id"]: r for r in rows(a.facts)}.values():
        s = sites[f["site_id"]]
        spots = [c for c in f.get("coordinates") or [] if s["lat"] is not None]
        far = f"{min(km(s['lat'], s['lon'], c[0], c[1]) for c in spots):.1f} km" if spots else "-"
        lines.append((s["country"] or "", s["name"], f"{s['site_id']} | {s['name']} | {s['country']} | {s['site_type']} | {f['title']} | {(f.get('description') or 'NONE')[:240]} | {'; '.join((f.get('categories') or [])[:6])} | {far}"))
    lines.sort()
    a.out.mkdir(parents=True, exist_ok=True)
    made = []
    for k in range(0, len(lines), a.size):
        packet, part = f"i{1 + k // a.size:02d}", lines[k : k + a.size]
        text = HEAD.format(packet=packet, n=len(part), answers=f"C:/PythonProjects/AncientMap/{(a.run / 'web' / packet).as_posix()}.jsonl") + "\n" + "\n".join(x[2] for x in part) + "\n"
        (a.out / f"{packet}.txt").write_text(text, encoding="utf-8", newline="\n")
        made.append([packet, len(part), len(text)])
    print(json.dumps({"pictures": len(lines), "packets": made}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
