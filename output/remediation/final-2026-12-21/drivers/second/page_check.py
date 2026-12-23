"""P10, the page check: every page of ours held against pages it does NOT rest on (trial sample 1, 2026-12-23: 10 % errors, 20 % unclear).

    S=output/remediation/final-2026-12-21/drivers/second/page_check.py; RUN=output/remediation/final-2026-12-21/pages-1
    $PY $S links  --run RUN --snapshot SNAPSHOT.jsonl        # RUN/LINKS.jsonl: the references of each site's own articles (Wikipedia API)
    $PY $S fetch  --run RUN --snapshot S [--sites FILE]      # RUN/PAGES.jsonl: up to four such pages a site, cut to what concerns it
    $PY $S build  --run RUN --snapshot S --sites FILE --out HANDOFF_DIR --first N --size 16
    $PY $S status --run RUN                                  # which sites of the packets have their "read" line

The first review judged a page against its own source, the second look against the articles in other languages. What is left are mistakes
only a third page shows: a register's measure, a museum's date, the neighbour's height. The pages are fetched by code, so a reader spends
its tokens on reading. Answers go to RUN/web/<packet>.jsonl in the form of a spot check; `spot_findings.py --spot RUN` imports them.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
import web_store as WS  # noqa: E402

ENTITIES = ROOT / "output/remediation/fields/harvest/entities"
#: Wikidata properties whose page says something of the site: Pleiades, UNESCO, ToposText, described at, Britannica, Store norske, Atlas Obscura, official site
REGISTERS = {"P1584": "https://pleiades.stoa.org/places/{}/json", "P757": "https://whc.unesco.org/en/list/{}", "P8068": "https://topostext.org/place/{}", "P973": "{}",
             "P1417": "https://www.britannica.com/{}", "P4342": "https://snl.no/{}", "P7772": "https://www.atlasobscura.com/places/{}", "P856": "{}"}  # fmt: skip
NOT_WORTH = re.compile(r"(^|\.)(wikipedia|wikidata|wikimedia|wiktionary|wikivoyage|geohack|toolforge|wmflabs|books\.google|google|worldcat|viaf|archive|jstor|doi|facebook|twitter|x|youtube|"
                       r"instagram|flickr|amazon|tripadvisor|booking|ancientnerds|issn|isbn|loc|d-nb|bnf|semanticscholar|academia|handle|geonames|openstreetmap|pinterest|find-?agrave|"
                       r"historicengland|heritagegateway|web\.archive|britishnewspaperarchive|newspapers|nytimes|imdb|persee-dummy|census|statistics|streetmap|gridreferencefinder|multimap|opendomesday|idref|musicbrainz|nkp|nlg|naturalengland|english-nature|telegraph|populationstat\w*)\.\w+(\.\w+)?$", re.I)  # fmt: skip
TELLS = re.compile(r"\d[\d.,]*\s*(?:km|kilomet|met(?:er|re)|m\b|mile|feet|ft\b|hectare|ha\b|acre|cm\b|BC|BCE|AD|CE|v\. Chr|a\.C|av\. J|century|siglo|si[eè]cle|secolo|Jh)|\b(?:oldest|largest|tallest|highest|longest|earliest|first|only|"
                   r"discovered|excavated|built|founded|destroyed|dated?|dating)\b", re.I)  # fmt: skip


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []


def fetched(run: Path) -> list[dict]:
    return [r for path in sorted(run.glob("PAGES*.jsonl")) for r in rows(path)]


def article(url: str | None) -> tuple[str, str] | None:
    m = re.match(r"https?://(\w[\w-]*)\.(?:m\.)?wikipedia\.org/(?:wiki/([^?#]+)|w/index\.php\?title=([^&#]+))", url or "")
    return (m[1], unquote(m[2] or m[3]).replace("_", " ")) if m else None


def own_urls(site: dict) -> list[str]:
    return [u for u in dict.fromkeys([site["source_url"], *(c.get("url") for c in site["citations"] or [])]) if u]


def links(run: Path, snapshot: Path) -> dict:
    """The external links of the site's own articles, 50 titles a request, one request at a time through the queue of the lanes."""
    asked: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    done = {(r["lang"], r["title"]) for r in rows(run / "LINKS.jsonl")}
    for s in rows(snapshot):
        titles = {a for a in map(article, own_urls(s)) if a} | {("en", t) for t in s.get("enwiki") or [] if isinstance(t, str)}
        for lang, title in titles:
            if (lang, title) not in done:
                asked[lang][title].add(s["site_id"])
    client, made = WS.StoreClient(), 0
    with (run / "LINKS.jsonl").open("a", encoding="utf-8", newline="\n") as out:
        for lang, titles in asked.items():
            names = sorted(titles)
            for k in range(0, len(names), 50):
                part = names[k : k + 50]
                params = {"action": "query", "format": "json", "formatversion": "2", "prop": "extlinks", "ellimit": "max", "redirects": "1", "titles": "|".join(part), "maxlag": "5"}
                got, alias = defaultdict(list), {}
                while True:
                    answer = client.get(f"https://{lang}.wikipedia.org/w/api.php", params=params)
                    body = answer.json()
                    if "error" in body:
                        if body["error"].get("code") != "maxlag":
                            raise SystemExit(f"{lang}: {body['error']}")
                        time.sleep(6)
                        continue
                    for m in [*body["query"].get("normalized", []), *body["query"].get("redirects", [])]:
                        alias[m["from"]] = m["to"]
                    for page in body["query"].get("pages", []):
                        got[page["title"]] += [e.get("url") for e in page.get("extlinks", [])]
                    if "continue" not in body:
                        break
                    params = {**params, **body["continue"]}
                for title in part:
                    final = title
                    while final in alias:
                        final = alias.pop(final) if alias[final] == final else alias[final]
                    out.write(json.dumps({"lang": lang, "title": title, "links": [u for u in got.get(final, []) if u]}, ensure_ascii=False) + "\n")
                    made += 1
                out.flush()
    return {"titles": made}


def candidates(site: dict, known: dict[tuple[str, str], list[str]]) -> list[str]:
    """Pages about the site that our page does not name: registers first, then the references of its articles, one a host."""
    own = own_urls(site)
    mine = {WS.page_url(u) for u in own}
    found: list[str] = []
    for q in site.get("qids") or []:
        path = ENTITIES / f"{q if isinstance(q, str) else q.get('qid')}.json"
        if not path.exists():
            continue
        entity = json.loads(path.read_text(encoding="utf-8"))
        for prop, form in REGISTERS.items():
            for claim in (entity.get("claims") or {}).get(prop, [])[:2]:
                value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
                if isinstance(value, str):
                    found.append(form.format(value.split("-")[0] if prop == "P757" else value))
    for title in [a for a in map(article, own) if a] + [("en", t) for t in site.get("enwiki") or [] if isinstance(t, str)]:
        found += known.get(title, [])
    words = re.findall(r"\w{4,}", site["name"].casefold())
    kept, hosts = [], Counter()
    scored = sorted(dict.fromkeys(found), key=lambda u: (not u.startswith("https://pleiades"), "whc.unesco" not in u, not any(w in unquote(u).casefold() for w in words)))
    for u in scored:
        u = "https:" + u if u.startswith("//") else u
        host = (urlsplit(u).hostname or "").removeprefix("www.")
        if not u.startswith("http") or not host or NOT_WORTH.search(host) or WS.page_url(u) in mine or hosts[host] >= 1 or re.search(r"\.(jpe?g|png|gif|zip|kmz?|mp[34])$", u, re.I):
            continue
        hosts[host] += 1
        kept.append(u)
    return kept[:9]


def cut(text: str, name: str, country: str, limit: int = 1500) -> str:
    """What a page says about the site: of the passages round its name those with the most numbers, dates and superlatives."""
    text = re.sub(r"[ \t]+", " ", re.sub(r"\s*\n\s*", "\n", text)).strip()
    short = re.split(r"[,(–]| - ", name)[0].strip()
    longest = max(re.findall(r"[^\W\d_]{6,}", short), key=len, default="")
    for needle, least in ((short, 1), (longest, 3)):  # a single word of the name only where the page keeps using it
        if not needle or needle.casefold() in country.casefold():
            continue
        got, _ = WS.passages(text, [needle], 520)
        if sum(len(re.findall(re.escape(needle), part, re.I)) for _, part in got) < least:
            continue
        out, left = [], limit
        for at, part in sorted(got, key=lambda p: -len(TELLS.findall(p[1]))):
            if left < 150 or not TELLS.search(part):
                break
            out.append((at, part[:left]))
            left -= len(part)
        return "\n".join(f"[at {at}] {part}" for at, part in sorted(out))
    return ""


def fetch(run: Path, snapshot: Path, only: Path | None, workers: int, wanted: int, shard: str) -> dict:
    known: dict[tuple[str, str], list[str]] = {(r["lang"], r["title"]): r["links"] for r in rows(run / "LINKS.jsonl")}
    done = {r["site_id"] for r in fetched(run)}
    part, of = map(int, shard.split("/"))
    target = run / ("PAGES.jsonl" if of == 1 else f"PAGES-{part}.jsonl")  # one file a process
    names = set(only.read_text(encoding="utf-8").split()) if only else None
    todo = [s for s in rows(snapshot) if s["site_id"] not in done and (names is None or s["site_id"] in names) and int(s["site_id"][:6], 16) % of == part - 1]
    client, lock, bad = WS.StoreClient(wait_seconds=40), threading.Lock(), Counter()

    def one(site: dict) -> None:
        got, misses = [], []
        for url in candidates(site, known):
            if len(got) >= wanted:
                break
            host = urlsplit(url).hostname or ""
            if bad[host] >= 4:  # a host that refused four times is not asked for the next site
                continue
            try:
                text = WS.read(url, client).text
            except Exception as exc:  # noqa: BLE001 - named in the row, and the next page is tried
                bad[host] += 1
                misses.append(f"{url}: {str(exc)[:80]}")
                continue
            part = cut(text, site["name"], site["country"] or "")
            if len(part) >= 200:
                got.append({"url": url, "text": part})
        with lock, target.open("a", encoding="utf-8", newline="\n") as out:
            out.write(json.dumps({"site_id": site["site_id"], "name": site["name"], "pages": got, "misses": misses}, ensure_ascii=False) + "\n")

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(one, todo))
    mine = [r for r in fetched(run) if names is None or r["site_id"] in names]
    return {"sites": len(mine), "pages": Counter(len(r["pages"]) for r in mine), "misses": sum(len(r["misses"]) for r in mine)}


HEAD = """You are reader {packet} of a page check of a curated map of ancient sites (ancientnerds.com, never cite it). {n} sites. For each: what our page says (numbered
sentences, the card, the point, the time band), then NOTES of a program, then OTHER PAGES: excerpts of pages our page does not rest on. The easy mistakes are gone; what is left
are mistakes that only a page of another source, or good knowledge of the place, shows. Expect them on about one site in five. Work on this file and on web pages only; never grep or
find over output/remediation, read no ledger or report.

How to work:
1. Read the file once. For every site hold each sentence, the card, the point and the band against OTHER PAGES and against what you know: measures, counts, distances and sides
   ("3 km west of X"), dates, superlatives ("oldest", "only", "highest"), who found or dug it and when, which people or king, what lies next to it, what the point falls on.
2. Where an excerpt or your knowledge raises a doubt, settle it on a page: collect all doubts of the file and open the pages in few calls, together at most {web} pages:
     cd C:/PythonProjects/AncientMap; ./.venv/Scripts/python.exe -X utf8 scripts/remediation/web_store.py batch <<'E'
     --url '<url>' --find '<words>' '<other words>' --max 900
     E
   The neighbour's or the river's own article, the article in another language, a register, a museum, a paper. A search with the WebSearch tool is allowed once or twice for the
   whole file; if it is refused go on without it, and never use the search page of a site instead. A page that refuses is no finding.
3. Write one JSON object a line, with one script, into {answers}
   {{"site_id": "<full id>", "aspect": "description"|"card"|"period"|"location"|"site_type"|"name", "claim": "<the words or value of our page>", "result": "error"|"unclear",
     "url": "<page>", "quote": "<its words, verbatim, 20 to 400 characters>", "detail": "<one sentence: what is right instead>"}}
   one line per finding, and besides, for EVERY site of the file, one line {{"site_id": "<full id>", "aspect": "read", "claim": "", "result": "ok", "url": "", "quote": "", "detail": "<the claim you
   tested hardest and what bore it out, in a few words>"}}.
How to count, strictly and fairly:
- error: a reliable page, quoted, shows that the claim is false, or that the point is that of another place (more than about 1 km off, for a long or large site outside it).
- unclear: two sources of the same weight disagree and our page gives one side as settled. A figure that is only rounded differently (12 and 12.5 m, 4 and 4.2 ha) is no finding.
- What you merely cannot confirm, what a text leaves out, style and length are no findings. No finding without a quote.
- The time band is right when the site's beginning, or the beginning of the epoch the sources name for the region, lies in it or next to its edge.
Report at the end only: how many errors, unclear, sites read, and anything that stopped you.
"""


def build(run: Path, snapshot: Path, only: Path, out: Path, first: int, size: int) -> dict:
    sites = {r["site_id"]: r for r in rows(snapshot)}
    pages = {r["site_id"]: r["pages"] for r in fetched(run)}
    order = [s for s in only.read_text(encoding="utf-8").split() if s in sites]
    out.mkdir(parents=True, exist_ok=True)
    (run / "web").mkdir(exist_ok=True)
    made = []
    for k in range(0, len(order), size):
        packet, part = f"p{first + k // size:03d}", order[k : k + size]
        text = [HEAD.format(packet=packet, n=len(part), web=2 * len(part), answers=f"C:/PythonProjects/AncientMap/{(run / 'web' / packet).as_posix()}.jsonl")]
        for sid in part:
            r = sites[sid]
            said = re.sub(r"\s*\[\d+(?:,\s*\d+)*\]", "", r["description"] or "")
            numbered = " ".join(f"({i}) {s}" for i, s in enumerate(re.split(r"(?<=[.!?])\s+(?=[A-Z\"“])", said), 1))
            cites = " ".join(own_urls(r)[:4])
            text.append(f"\n## {sid} | {r['name']} | {r['country']} | {r['site_type']} | point {r['lat']:.5f}, {r['lon']:.5f} | band {r['band'] or 'undated'}\n"
                        f"TEXT: {numbered}\nCARD: {r['card'] or '(none)'}\nOUR SOURCES: {cites}")  # fmt: skip
            for p in pages.get(sid, []):
                text.append(f"OTHER PAGE {p['url']}\n{p['text']}")
            if not pages.get(sid):
                text.append("OTHER PAGES: none fetched; use your knowledge and open one page yourself where a claim looks doubtful.")
        (out / f"{packet}.txt").write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")
        with (run / "PACKETS.jsonl").open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"packet": packet, "sites": part, "characters": sum(map(len, text))}) + "\n")
        made.append([packet, len(part), sum(map(len, text))])
    return {"sites": len(order), "packets": made}


def status(run: Path) -> dict:
    asked = {r["packet"]: r["sites"] for r in rows(run / "PACKETS.jsonl")}
    tally, missing = Counter(), {}
    for packet, sites in asked.items():
        said = rows(run / "web" / f"{packet}.jsonl")
        tally.update(r["result"] for r in said if r["aspect"] != "read")
        gone = sorted(set(sites) - {r["site_id"] for r in said})
        if gone:
            missing[packet] = len(gone)
        tally["sites_error"] += len({r["site_id"] for r in said if r["result"] == "error"})
        tally["sites_only_unclear"] += len({r["site_id"] for r in said if r["result"] == "unclear"} - {r["site_id"] for r in said if r["result"] == "error"})
        tally["sites_read"] += len(set(sites)) - len(gone)
    return {"packets": len(asked), **tally, "missing": missing}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=("links", "fetch", "build", "status"))
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--snapshot", type=Path)
    ap.add_argument("--sites", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--first", type=int, default=1)
    ap.add_argument("--size", type=int, default=16)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--pages", type=int, default=4)
    ap.add_argument("--shard", default="1/1", help="k/n: this process takes the k-th of n parts")
    a = ap.parse_args()
    if a.command == "links":
        said = links(a.run, a.snapshot)
    elif a.command == "fetch":
        said = fetch(a.run, a.snapshot, a.sites, a.workers, a.pages, a.shard)
    elif a.command == "build":
        said = build(a.run, a.snapshot, a.sites, a.out, a.first, a.size)
    else:
        said = status(a.run)
    print(json.dumps(said, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
