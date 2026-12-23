"""P11, the deep check of the texts whose sentences were taken from Wikipedia (trial sample 2, 2026-12-23: 7 % of them with an error the
page check had passed, because its readers mostly judged on excerpts).

    S=output/remediation/final-2026-12-21/drivers/second/deep_check.py; RUN=output/remediation/final-2026-12-21/pages-2
    $PY $S build --run RUN --snapshot SNAPSHOT.jsonl --sites FILE --out HANDOFF_DIR --first N --size 11
    $PY drivers/second/page_check.py status --run RUN       # sites read, findings

`--outside` (P18, spot check 2, 2026-12-23: four errors, all in texts that rest on the English article alone and were never held against a page outside
Wikipedia): the packet names only pages outside Wikipedia (registers, the article's references, museums, papers), and only such a page counts as read.

A packet names for every site the pages a reader can open: the articles in other languages, the registers and the references of its own
article. The reader opens at least one page our text does not rest on and says which. Answers have the form of a spot check;
`spot_findings.py --spot RUN --unclear` imports them.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import page_check as PC  # noqa: E402

LANGUAGE = {"Greece": "el", "Cyprus": "el", "Peru": "es", "Spain": "es", "Mexico": "es", "Guatemala": "es", "Bolivia": "es", "Honduras": "es", "Panama": "es", "Chile": "es", "Costa Rica": "es", "Ecuador": "es", "Venezuela": "es", "Belize": "es",
            "Italy": "it", "Türkiye": "tr", "France": "fr", "Algeria": "fr", "Tunisia": "fr", "Morocco": "fr", "Belgium": "fr", "Switzerland": "de", "Wales": "cy", "Portugal": "pt", "Brazil": "pt", "Germany": "de", "Austria": "de", "Bulgaria": "bg",
            "Serbia": "sr", "Croatia": "hr", "Bosnia and Herzegovina": "bs", "North Macedonia": "mk", "Malta": "mt", "Ukraine": "uk", "Russia": "ru", "Kazakhstan": "ru", "Azerbaijan": "az", "Sweden": "sv", "Denmark": "da", "Norway": "no", "Finland": "fi",
            "Netherlands": "nl", "Poland": "pl", "Slovakia": "sk", "Romania": "ro", "Hungary": "hu", "Albania": "sq", "Georgia": "ka", "Armenia": "hy", "Israel": "he", "Iran": "fa", "Iraq": "ar", "Egypt": "ar", "Syria": "ar", "Lebanon": "ar", "Jordan": "ar",
            "Saudi Arabia": "ar", "Libya": "ar", "Yemen": "ar", "Bahrain": "ar", "China": "zh", "Taiwan": "zh", "Japan": "ja", "South Korea": "ko", "North Korea": "ko", "Indonesia": "id", "Thailand": "th", "Pakistan": "ur", "India": "hi", "Mongolia": "mn"}  # fmt: skip
#: hosts that never answered the store or need a login; every other reference is named, a refusal costs the reader one line
CLOSED = re.compile(r"(^|\.)(wikipedia|wikidata|wikimedia|wiktionary|geohack|toolforge|wmflabs|books\.google|google|worldcat|viaf|facebook|twitter|x|youtube|instagram|flickr|amazon|tripadvisor|booking|ancientnerds|issn|isbn|academia|jstor|"
                    r"d-nb|bnf|geonames|openstreetmap|pinterest|findagrave|find-a-grave|imdb|census|streetmap|gridreferencefinder|idref|musicbrainz|nlg|nkp|telegraph|nytimes|britishnewspaperarchive|newspapers|id\.loc)\.\w+(\.\w+)?$", re.I)  # fmt: skip

HEAD = """You are reader {packet} of a deep check of a curated map of ancient sites (ancientnerds.com, never cite it). {n} sites. {origin} Two earlier
readings passed them, yet a sample showed about one site in seven still with a wrong claim: the page used was itself wrong, or a sentence lost its context on the way. Your work is to find
those. Work on this file and on web pages only; never grep or find over output/remediation, read no ledger or report. No WebSearch and no search page of any site or catalogue.

For every site:
1. Open at least ONE page our text does not rest on (PAGES names some: articles in other languages, registers, the references; you may open others you can address directly), and look at our own article
   round the sentences that could have lost their context (who "he", "the site", "today" is; a traveller's report of 1850 told as the present state; an owner's, a legend's or one scholar's view told as fact;
   a find or a building that belongs to the neighbouring place).
2. Hold the two to four riskiest claims of text and card against those pages: measures, counts and register numbers; dates and centuries; "oldest", "only", "largest", "first"; who built, found or dug it and when;
   what an ancient author says (Strabo, Pausanias, Pliny: read the passage where a page prints it); in which museum a find is; distance and side of a neighbour; what stands there today.
3. The point, the time band, the type and the name of the picture: report what you meet; a program checks the points besides.
Read pages in few calls, several passages of a page at once, together at most {web} pages for the file:
     cd C:/PythonProjects/AncientMap; ./.venv/Scripts/python.exe -X utf8 scripts/remediation/web_store.py batch <<'E'
     --url '<url>' --find '<words>' '<other words>' --max 900
     E
A page that refuses is no finding: go to the next one.

Write one JSON object a line, with one script FILE of your own under C:/tmp/new/, into {answers}
   {{"site_id": "<full id>", "aspect": "description"|"card"|"period"|"location"|"site_type"|"name"|"picture", "claim": "<the words or value of our page, verbatim>", "result": "error"|"unclear",
     "url": "<page>", "quote": "<its words, verbatim, 20 to 400 characters>", "detail": "<one sentence: what is right instead>"}}
one line per finding (a claim that stands in text and card: one line each), and besides, for EVERY site of the file, one line {{"site_id": "<full id>", "aspect": "read", "claim": "<the claims tested, short>",
"result": "ok", "url": "<the page you opened for it that our text does not rest on>", "quote": "", "detail": "<what bore them out>"}}.
How to count, strictly and fairly:
- error: a reliable page, quoted, shows that the claim is false, or that the point or picture is that of another place (a point more than about 1 km off, for a long or large site outside it).
- unclear: two sources of the same weight disagree and our page gives one side as settled, or the source our text names does not carry the claim.
- A figure only rounded differently, what a text leaves out, style, length and what you merely cannot confirm are no findings. No finding without a quote.
- The time band is right when the site's beginning, or the beginning of the epoch the sources name for the region, lies in it or next to its edge.
Report at the end only: how many errors, unclear, sites read, and anything that stopped you.
"""


OUTSIDE = """1. Open at least ONE page outside Wikipedia and Wikidata (PAGES names the article's references and the registers; you may open others you can address directly: the national monument register, Pleiades,
   the museum, the excavation report, a journal). Articles of Wikipedia in other languages are not part of this check: do not open them. Look at our own article only where a sentence could have lost its context
   (who "he", "the site", "today" is; an old report told as the present state; an owner's, a legend's or one scholar's view told as fact; a find or a building that belongs to the neighbouring place).
2. The article itself may be wrong. Hold the two to four riskiest claims of text and card against the outside pages: where exactly in the site a find, carving or inscription is or was, and whether it is from this site at all;
   what the name means; who built, found, drew or dug it and when; when a later change happened; measures, counts and population figures; dates and centuries; "oldest", "only", "largest", "first"; what an ancient author
   says (read the passage where a page prints it); in which museum a find is; what stands there today."""
ORIGIN = {"wikipedia": "Most sentences below were taken from an article of Wikipedia.", "written": "The texts below were written from the pages named under OUR SOURCES (often Wikipedia, else a register or a paper)."}


def pages(site: dict, known: dict[tuple[str, str], list[str]]) -> tuple[list[str], list[str]]:
    """The articles in other languages (the country's first) and up to eight references or registers, one a host."""
    own = {PC.WS.page_url(u) for u in PC.own_urls(site)}
    wikis, found = [], []
    for q in site.get("qids") or []:
        path = PC.ENTITIES / f"{q if isinstance(q, str) else q.get('qid')}.json"
        if not path.exists():
            continue
        entity = json.loads(path.read_text(encoding="utf-8"))
        links = {k.removesuffix("wiki"): v["title"] for k, v in (entity.get("sitelinks") or {}).items() if re.fullmatch(r"[a-z_]{2,8}wiki", k) and k not in ("commonswiki", "specieswiki", "metawiki")}
        first = [LANGUAGE.get(site["country"] or "", ""), "en", "de", "fr", "es", "it", "nl", "pl", "ru", "ca", "sv", "pt", "tr"]
        for lang in sorted(links, key=lambda x: first.index(x) if x in first else 99):
            wikis.append(f"https://{lang.replace('_', '-')}.wikipedia.org/wiki/{quote(links[lang].replace(' ', '_'), safe='(),:!')}")
        for prop, form in PC.REGISTERS.items():
            for claim in (entity.get("claims") or {}).get(prop, [])[:2]:
                value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
                if isinstance(value, str):
                    found.append(form.format(value.split("-")[0] if prop == "P757" else value))
    for title in [a for a in map(PC.article, PC.own_urls(site)) if a] + [("en", t) for t in site.get("enwiki") or [] if isinstance(t, str)]:
        found += known.get(title, [])
    words = re.findall(r"\w{4,}", site["name"].casefold())
    kept, hosts = [], Counter()
    for u in sorted(dict.fromkeys(found), key=lambda u: not any(w in unquote(u).casefold() for w in words)):
        u = "https:" + u if u.startswith("//") else u
        host = (urlsplit(u).hostname or "").removeprefix("www.")
        if not u.startswith("http") or not host or CLOSED.search(host) or PC.WS.page_url(u) in own or hosts[host] >= 2 or re.search(r"\.(jpe?g|png|gif|zip|kmz?|mp[34])$", u, re.I):
            continue
        hosts[host] += 1
        kept.append(u)
    return [u for u in wikis if PC.WS.page_url(u) not in own][:5], kept[:9]


def build(run: Path, snapshot: Path, only: Path, out: Path, first: int, size: int, origin: str, outside: bool = False) -> dict:
    head = HEAD[: HEAD.index("1. Open at least ONE")] + OUTSIDE + HEAD[HEAD.index("\n3. The point,") :] if outside else HEAD
    sites = {r["site_id"]: r for r in PC.rows(snapshot)}
    known = {(r["lang"], r["title"]): r["links"] for r in PC.rows(run.parent / "pages-1" / "LINKS.jsonl")}
    order = [s for s in only.read_text(encoding="utf-8").split() if s in sites]
    out.mkdir(parents=True, exist_ok=True)
    (run / "web").mkdir(parents=True, exist_ok=True)
    made = 0
    with (run / "PACKETS.jsonl").open("a", encoding="utf-8", newline="\n") as f:
        for k in range(0, len(order), size):
            packet, part = f"p{first + k // size:03d}", order[k : k + size]
            text = [head.format(packet=packet, origin=ORIGIN[origin], n=len(part), web=5 * len(part), answers=f"C:/PythonProjects/AncientMap/{(run / 'web' / packet).as_posix()}.jsonl")]
            for sid in part:
                r = sites[sid]
                said = re.sub(r"\s*\[\d+(?:,\s*\d+)*\]", "", r["description"] or "")
                numbered = " ".join(f"({i}) {s}" for i, s in enumerate(re.split(r"(?<=[.!?])\s+(?=[A-Z\"“])", said), 1))
                wikis, others = pages(r, known)
                wikis = [] if outside else wikis
                shown = (r["picture"].get("title") or r["picture"].get("filename")) if r["picture"] else "(none)"
                text.append(f"\n## {sid} | {r['name']} | {r['country']} | {r['site_type']} | point {r['lat']:.5f}, {r['lon']:.5f} | band {r['band'] or 'undated'}\nTEXT: {numbered}\nCARD: {r['card'] or '(none)'}\n"
                            f"PICTURE: {shown}\nOUR SOURCES: {' '.join(PC.own_urls(r)[:4])}\nPAGES: {' '.join([*wikis, *others]) or '(none known)'}")  # fmt: skip
            (out / f"{packet}.txt").write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")
            f.write(json.dumps({"packet": packet, "sites": part, "characters": sum(map(len, text))}) + "\n")
            made += 1
    return {"sites": len(order), "packets": made, "last": packet}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=("build",))
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--snapshot", type=Path, required=True)
    ap.add_argument("--sites", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--first", type=int, default=1)
    ap.add_argument("--size", type=int, default=11)
    ap.add_argument("--outside", action="store_true", help="only pages outside Wikipedia")
    ap.add_argument("--origin", choices=sorted(ORIGIN), default="wikipedia")
    a = ap.parse_args()
    print(json.dumps(build(a.run, a.snapshot, a.sites, a.out, a.first, a.size, a.origin, a.outside)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
