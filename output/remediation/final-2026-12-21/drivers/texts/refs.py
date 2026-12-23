"""More pages for a text without a model: the other-language articles of a site's item and the pages these articles cite.

    $PY output/remediation/final-2026-12-21/drivers/texts/refs.py --run-dir D --sites IDS.txt --out REFS.jsonl [--workers 6]

D holds an `EXPORT.jsonl` (`identity/export.py --run-dir D`). One JSON line a site: `{site_id, name, words, articles, pages}`;
`pages` are the cited pages that name the site, the ones that name it most first, each with its passages. Every page goes
through the page store (one queue, one fetch); a site that is in OUT already is not asked again. `packets.py pages --refs`
puts them into the packet of the site. `--articles-only` names the articles without reading what they cite (minutes
instead of an hour for 500 sites). Nothing here is a finding: a writer reads the pages, code checks the quotes.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, urlsplit

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
import web_store as WS  # noqa: E402
from identity import common as IC  # noqa: E402
from identity import entities as IE  # noqa: E402
from identity import export as EX  # noqa: E402

#: Hosts that never carry a readable page about the site, refuse our fetcher, or may not be quoted.
SKIP = ("wikipedia.org", "wikidata.org", "wikimedia.org", "wiktionary.org", "geohack", "toolforge", "doi.org", "jstor.org", "books.google", "worldcat",
        "semanticscholar", "d-nb.info", "viaf.org", "id.loc.gov", "archive.org", "archive.today", "ancientnerds", "youtube", "facebook", "twitter.com",
        "instagram", "tripadvisor", "openstreetmap", "google.", "geonames", "historicengland.org.uk", "heritagegateway", "canmore.org.uk",
        "britishmuseum.org", "megalithic.co.uk", "smarthistory", "academia.edu", "researchgate", "sciencedirect", "tandfonline", "wiley.com",
        "bnf.fr", "idref.fr", "isni.org", "issn.org", "handle.net", "musicbrainz", "britannica.com/print", "grokipedia", "wikiwand", "dbpedia", "alchetron")
GOOD = ("museum", "archaeolog", "archeolog", "arkeolo", "arqueolog", "archeo", "heritage", "monument", "cadw", "coflein", "pleiades", "unesco", "gov", "culture",
        "cultura", "kultur", "patrimoni", "edu", ".ac.", "persee", "openedition", "excavat", "inah", "academy", "history", "univ")
ARTICLES, ASKED, KEPT = 4, 9, 4


def plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).casefold()


def words_of(names: list[str]) -> list[str]:
    short = [re.split(r"[,(]", n)[0].strip() for n in names]
    return list(dict.fromkeys(n for n in short if len(n) >= 4))[:12]


def articles_of(entity: dict | None, enwiki: str | None, source: str | None) -> list[str]:
    links = (entity or {}).get("sitelinks") or {}
    keys = [k for k in links if k.endswith("wiki") and k not in ("commonswiki", "specieswiki", "simplewiki", "cebwiki", "arzwiki", "warwiki")]
    ranked = sorted(keys, key=lambda k: (k != "enwiki", k not in ("dewiki", "frwiki", "eswiki", "itwiki", "trwiki", "elwiki", "ruwiki", "plwiki", "ptwiki"), k))
    urls = [f"https://{k[:-4].replace('_', '-')}.wikipedia.org/wiki/" + quote(links[k]["title"].replace(" ", "_"), safe="_(),'") for k in ranked]
    if enwiki:
        urls.insert(0, "https://en.wikipedia.org/wiki/" + quote(enwiki.replace(" ", "_"), safe="_(),'"))
    if source and "wikipedia.org/wiki/" in source:
        urls.append(source)
    seen: dict[str, str] = {}
    for url in urls:
        seen.setdefault(WS.page_url(url), url)
    return list(seen.values())[:ARTICLES]


def cited(article: str, client: WS.StoreClient) -> list[str]:
    parts = urlsplit(article)
    title = parts.path.removeprefix("/wiki/")
    api = f"https://{parts.netloc}/w/api.php?action=query&prop=extlinks&titles={title}&ellimit=300&redirects=1&format=json&formatversion=2"
    found = re.findall(r"^https?://\S+$", WS.read(api, client).text, re.M)
    return [u for u in found if not any(s in u for s in SKIP)]


def site_line(site: dict, entity: dict | None, client: WS.StoreClient) -> dict:
    words = words_of([site["name"], *site["names"]])
    marks = [plain(w) for w in words]
    articles, links, problems = articles_of(entity, site["enwiki"], site["source"]), [], []
    for article in articles:
        try:
            links += cited(article, client)
        except Exception as exc:  # noqa: BLE001 - an article that cannot be read is named
            problems.append(f"{article}: {type(exc).__name__}: {str(exc)[:100]}")
    if site["source"] and not any(s in site["source"] for s in SKIP):
        links.insert(0, site["source"])
    unique = list(dict.fromkeys(links))
    ranked = sorted(unique, key=lambda u: (u != site["source"], -sum(g in u.lower() for g in GOOD)))[:ASKED]
    pages = []
    for url in ranked:
        try:
            text = WS.read(url, client).text
        except Exception as exc:  # noqa: BLE001 - a page that cannot be read is named
            problems.append(f"{url}: {type(exc).__name__}: {str(exc)[:100]}")
            continue
        text = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()
        held = plain(text)
        times = sum(held.count(m) for m in marks)
        if times == 0 or len(text) < 200:
            continue
        shown = text if len(text) <= 3500 else text[:500] + "".join(f"\n[... at {500 + at}] {p[:800]}" for at, p in WS.passages(text[500:], words, 800)[0][:4])
        pages.append({"url": url, "chars": len(text), "times": times, "text": shown[:3800]})
    pages.sort(key=lambda p: (-min(p["times"], 6), -p["chars"]))
    return {"site_id": site["site_id"], "name": site["name"], "words": words, "articles": articles, "pages": pages[:KEPT], "cited": len(unique), "problems": problems[:12]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--sites", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--articles-only", action="store_true")
    args = parser.parse_args()
    held = EX.load_export(args.run_dir / "EXPORT.jsonl")
    sites = {str(r["id"]): {"site_id": str(r["id"]), "name": r["name"], "source": r["source_url"], "qid": None, "enwiki": None, "names": []} for r in held.shown}
    for x in held.ext_ids:
        if str(x["site_id"]) in sites and x["kind"] in ("wikidata_qid", "enwiki_title"):
            sites[str(x["site_id"])]["qid" if x["kind"] == "wikidata_qid" else "enwiki"] = x["value"]
    for x in held.names:
        if str(x["site_id"]) in sites:
            sites[str(x["site_id"])]["names"].append(x["name"])
    done = {json.loads(x)["site_id"] for x in args.out.read_text(encoding="utf-8").splitlines()} if args.out.exists() else set()
    asked = [sites[s] for s in args.sites.read_text(encoding="utf-8").split() if s in sites and s not in done]
    main_dir = IC.main_checkout()
    print(IE.fetch_delta({s["qid"] for s in asked if s["qid"]}, IC.harvest_dir(main_dir), IE.delta_dir(IC.run_dir(main_dir))), flush=True)
    store = IE.EntityStore(IC.harvest_dir(main_dir), IE.delta_dir(IC.run_dir(main_dir)))
    entities = {s["site_id"]: store.get(s["qid"])[0] if s["qid"] else None for s in asked}
    client, lock = WS.StoreClient(), threading.Lock()

    def one(site: dict) -> int:
        entity = entities[site["site_id"]]
        if args.articles_only:
            line = {"site_id": site["site_id"], "name": site["name"], "words": [], "articles": articles_of(entity, site["enwiki"], site["source"]), "pages": []}
        else:
            line = site_line(site, entity, client)
        with lock, args.out.open("a", encoding="utf-8", newline="\n") as out:
            out.write(json.dumps(line, ensure_ascii=False) + "\n")
        return len(line["pages"])

    with ThreadPoolExecutor(args.workers) as pool:
        kept = list(pool.map(one, asked))
    print(json.dumps({"sites": len(kept), "with_a_cited_page": sum(k > 0 for k in kept), "pages": sum(kept)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
