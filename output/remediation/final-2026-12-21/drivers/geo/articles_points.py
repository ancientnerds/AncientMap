"""The coordinates every language's article prints for a site, read through the Wikipedia API (P11, points).

    articles_points.py --snapshot SNAPSHOT.jsonl --out DIR      # DIR/ARTICLE_POINTS.jsonl, one row a title; a second run goes on

50 titles a request, one request at a time through the queue of the lanes. The titles come from the harvested Wikidata items.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
import web_store as WS  # noqa: E402

ENTITIES = ROOT / "output/remediation/fields/harvest/entities"


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--snapshot", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    target = a.out / "ARTICLE_POINTS.jsonl"
    done = {(r["lang"], r["title"]) for r in rows(target)}
    asked: dict[str, set[str]] = defaultdict(set)
    for s in rows(a.snapshot):
        for q in s.get("qids") or []:
            path = ENTITIES / f"{q if isinstance(q, str) else q.get('qid')}.json"
            if path.exists():
                for wiki, link in (json.loads(path.read_text(encoding="utf-8")).get("sitelinks") or {}).items():
                    if re.fullmatch(r"[a-z_]{2,12}wiki", wiki) and wiki not in ("commonswiki", "specieswiki", "metawiki", "cebwiki", "warwiki", "arzwiki"):
                        asked[wiki.removesuffix("wiki").replace("_", "-")].add(link["title"])
        for t in s.get("enwiki") or []:
            asked["en"].add(t)
    client, made, failed = WS.StoreClient(), 0, {}
    with target.open("a", encoding="utf-8", newline="\n") as out:
        for lang, titles in sorted(asked.items(), key=lambda kv: -len(kv[1])):
            names = sorted(t for t in titles if (lang, t) not in done)
            for k in range(0, len(names), 50):
                part = names[k : k + 50]
                params = {"action": "query", "format": "json", "formatversion": "2", "prop": "coordinates", "coprimary": "primary", "colimit": "max", "redirects": "1", "titles": "|".join(part), "maxlag": "5"}
                while True:
                    answer = client.get(f"https://{lang}.wikipedia.org/w/api.php", params=params)
                    body = answer.json()
                    if (body.get("error") or {}).get("code") != "maxlag":
                        break
                    time.sleep(6)
                if "error" in body:
                    failed[lang] = body["error"].get("code")
                    break
                alias = {m["from"]: m["to"] for kind in ("normalized", "redirects") for m in body["query"].get(kind, [])}
                got = {p["title"]: (p.get("coordinates") or [None])[0] for p in body["query"].get("pages", [])}
                for title in part:
                    final, steps = title, 0
                    while final in alias and steps < 4:
                        final, steps = alias[final], steps + 1
                    c = got.get(final)
                    out.write(json.dumps({"lang": lang, "title": title, "lat": c and c["lat"], "lon": c and c["lon"]}, ensure_ascii=False) + "\n")
                    made += 1
                out.flush()
    print(json.dumps({"titles": made, "failed": failed}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
