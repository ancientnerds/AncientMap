"""P19, the language check (owner, goal of 2026-12-24): every text that rests on the English Wikipedia article alone, held against the
article in the language of the country, else against the fullest one in another language; texts under 450 characters say what could be added.

    S=output/remediation/final-2026-12-21/drivers/second/language_check.py; RUN=output/remediation/final-2026-12-21/lang-1
    $PY $S sizes  --run RUN                       # RUN/SIZES.jsonl: how long each article of the site's item is (Wikipedia API)
    $PY $S choose --run RUN                       # RUN/SITES.jsonl: the language of the country (if it has an article) and the fullest others
    $PY $S fetch  --run RUN [--shard k/n]         # the articles that are not on disk yet
    $PY $S links  --run RUN                       # the references of those articles, for the pages outside Wikipedia
    $PY $S build  --run RUN --out DIR --sites FILE --first N --size 8     # the readers' packets
    $PY $S check  --run RUN --packet p001         # what is missing or not proven in an answer file
    $PY $S import --run RUN                       # RUN/READ.jsonl: one proven reading per site, what goal_status.py counts
    $PY $S status --run RUN

RUN/LIST.json is frozen: the 1,594 sites of 2026-12-23 with one citation, the English article, and an item that links other languages.
All languages of Wikipedia count as one source: where they disagree a page outside Wikipedia decides, else the point is open ("unclear").
Findings have the form of a spot check: `spot_findings.py --spot RUN --run second --unclear` hands them to the repair lanes.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deep_check as DC  # noqa: E402
import page_check as PC  # noqa: E402
import second_look as SL  # noqa: E402

ROOT = SL.ROOT
SHORT = 450
#: Wikipedias written by programs, or in simple English: no reading of a second author.
LEFT_OUT = frozenset({"en", "simple", "ceb", "arz", "war", "commons", "species", "meta", "azb", "ce", "tt", "min", "vo", "mg", "ha", "zh_min_nan", "new", "bpy", "lld", "sco"})
#: country -> its languages; groups in order, inside a group (equal official languages) the fullest article counts.
HOME = {
    **{c: (langs,) for c, langs in {
        "Greece": "el", "Cyprus": "el tr", "Peru": "es", "Italy": "it", "Türkiye": "tr", "Mexico": "es", "Egypt": "ar", "Portugal": "pt", "Germany": "de", "Bulgaria": "bg", "Guatemala": "es", "Serbia": "sr sh",
        "Croatia": "hr sh", "Malta": "mt", "Ukraine": "uk", "Azerbaijan": "az", "Sweden": "sv", "Denmark": "da", "Greenland": "da kl", "Saudi Arabia": "ar", "Iraq": "ar ckb ku", "Georgia": "ka", "Albania": "sq", "Lebanon": "ar",
        "Poland": "pl", "Switzerland": "de fr it", "Israel": "he", "Iran": "fa", "North Macedonia": "mk", "Austria": "de", "Armenia": "hy", "Tunisia": "ar", "Algeria": "ar", "Bolivia": "es", "South Korea": "ko", "North Korea": "ko",
        "Netherlands": "nl", "Kazakhstan": "kk ru", "Syria": "ar", "Jordan": "ar", "Norway": "no nn", "Belgium": "nl fr de", "Indonesia": "id", "Honduras": "es", "Finland": "fi sv", "Chile": "es", "Taiwan": "zh", "China": "zh",
        "Libya": "ar", "Bosnia and Herzegovina": "bs sr hr sh", "Panama": "es", "Morocco": "ar", "Slovakia": "sk", "Mongolia": "mn", "Romania": "ro", "Hungary": "hu", "Russia": "ru", "Brazil": "pt", "Wales": "cy", "Scotland": "gd",
        "Ireland": "ga", "Northern Ireland": "ga", "Pakistan": "ur", "Afghanistan": "fa ps", "India": "hi bn te mr ta gu kn or ml pa as sa", "Thailand": "th", "Myanmar": "my", "Mauritania": "ar", "Yemen": "ar", "Eritrea": "ti ar", "Ethiopia": "am", "France": "fr",
    }.items()},
    "Spain": ("es", "ca gl eu ast"), "Canada": ("fr",),
}  # fmt: skip
#: Bytes of one letter in UTF-8, so that a Georgian article is not taken for three times as long as it is.
WIDE = {**dict.fromkeys("ka hi bn te mr ta gu kn or ml pa as sa ne si th my km lo am ti".split(), 3.0), **dict.fromkeys("el ru uk bg sr mk be kk mn ar fa he ur hy ps ckb yi ky tg ba os ab cv udm mhr be_x_old pnb sd ug".split(), 1.95)}


def host(lang: str) -> str:
    """The site key of Wikidata as the name in an address."""
    return {"be_x_old": "be-tarask", "nb": "no"}.get(lang, lang.replace("_", "-"))


def listed(run: Path) -> list[dict]:
    return json.loads((run / "LIST.json").read_text(encoding="utf-8"))


def ask(client, lang: str, titles: list[str], params: dict) -> tuple[dict[str, str], list[dict]]:
    """One question of the API over up to 50 titles, continued to its end; the titles' final names and the page parts."""
    alias, pages = {}, []
    params = {"action": "query", "format": "json", "formatversion": "2", "redirects": "1", "titles": "|".join(titles), "maxlag": "5", **params}
    while True:
        body = client.get(f"https://{host(lang)}.wikipedia.org/w/api.php", params=params).json()
        if "error" in body:
            if body["error"].get("code") != "maxlag":
                raise SystemExit(f"{lang}: {body['error']}")
            time.sleep(6)
            continue
        for m in [*body["query"].get("normalized", []), *body["query"].get("redirects", [])]:
            alias[m["from"]] = m["to"]
        pages += body["query"].get("pages", [])
        if "continue" not in body:
            return alias, pages
        params = {**params, **body["continue"]}


def final_of(alias: dict[str, str], title: str) -> str:
    seen = set()
    while title in alias and title not in seen:
        seen.add(title)
        title = alias[title]
    return title


def readable(links_: dict[str, str]) -> dict[str, str]:
    """The articles worth a reading; where only a program has written one, that one."""
    good = {x: t for x, t in links_.items() if x not in LEFT_OUT}
    return good or {x: t for x, t in links_.items() if x not in ("en", "simple", "commons", "species", "meta")}


def sizes(run: Path) -> dict:
    path = run / "SIZES.jsonl"
    done = {(r["lang"], r["title"]) for r in PC.rows(path)}
    want: dict[str, set[str]] = defaultdict(set)
    for r in listed(run):
        for lang, title in readable(r["links"]).items():
            if (lang, title) not in done:
                want[lang].add(title)
    client, asked = PC.WS.StoreClient(), 0
    with path.open("a", encoding="utf-8", newline="\n") as out:
        for lang, titles in sorted(want.items()):
            names = sorted(titles)
            for k in range(0, len(names), 50):
                alias, pages = ask(client, lang, names[k : k + 50], {"prop": "info"})
                size = {p["title"]: p.get("length", 0) for p in pages}
                asked += 1
                for t in names[k : k + 50]:
                    out.write(json.dumps({"lang": lang, "title": t, "bytes": size.get(final_of(alias, t), 0)}, ensure_ascii=False) + "\n")
            out.flush()
    return {"requests": asked}


def choose(run: Path) -> dict:
    size = {(r["lang"], r["title"]): r["bytes"] / WIDE.get(r["lang"], 1.0) for r in PC.rows(run / "SIZES.jsonl")}
    live = {r["site_id"]: r for r in PC.rows(run / "SNAPSHOT-1.jsonl")}
    out, tally = [], Counter()
    for r in listed(run):
        site = live.get(r["site_id"])
        have = {x: size.get((x, t), 0) for x, t in readable(r["links"]).items()}
        have = {x: n for x, n in have.items() if n > 0}
        home = None
        for group in HOME.get(site["country"], ()) if site else ():
            mine = [x for x in group.split() if x in have]
            if mine:
                home = max(mine, key=have.get)
                break
        others = sorted((x for x in have if x != home), key=lambda x: -have[x])
        langs = [home] if home else []
        langs += others[: (2 if home is None or have[home] < 2500 else 1)]
        tally["home" if home else "fullest other" if langs else "only wikis written by programs"] += 1
        tally["not shown now"] += site is None
        out.append({"site_id": r["site_id"], "name": r["name"], "qid": r["qid"], "country": site and site["country"], "home": home, "langs": langs, "titles": {x: r["links"][x] for x in langs}, "size": {x: round(have[x]) for x in langs}})
    SL.common.write_jsonl(run / "SITES.jsonl", out)
    return {**tally, "articles": sum(len(r["langs"]) for r in out), "on_disk": sum(path_of(run, x, r["qid"]) is not None for r in out for x in r["langs"])}


def path_of(run: Path, lang: str, qid: str) -> Path | None:
    for p in (run / "wikis" / lang / f"{qid}.json", SL.HARVEST / "wikis" / lang / f"{qid}.json", run.parent / "second" / "wikis" / lang / f"{qid}.json"):
        if p.exists() and not json.loads(p.read_text(encoding="utf-8")).get("missing"):
            return p
    return None


def article(run: Path, lang: str, qid: str) -> str:
    path = path_of(run, lang, qid)
    return SL.P.body(json.loads(path.read_text(encoding="utf-8"))["text"]) if path else ""


def fetch(run: Path, shard: str) -> dict:
    part, of = map(int, shard.split("/"))
    client, got = PC.WS.StoreClient(), 0
    for i, r in enumerate(PC.rows(run / "SITES.jsonl")):
        if i % of != part - 1:
            continue
        for lang in r["langs"]:
            if path_of(run, lang, r["qid"]):
                continue
            _, pages = ask(client, lang, [r["titles"][lang]], {"prop": "extracts|info", "explaintext": "1", "exsectionformat": "wiki"})
            page = pages[0]
            path = run / "wikis" / lang / f"{r['qid']}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"qid": r["qid"], "lang": lang, "title": page.get("title"), "revid": page.get("lastrevid"), "missing": bool(page.get("missing")) or page.get("extract") is None,
                                        "text": page.get("extract"), "fetched_at": SL.now()}, ensure_ascii=False), encoding="utf-8")  # fmt: skip
            got += 1
    return {"fetched": got}


def links(run: Path) -> dict:
    path = run / "LINKS.jsonl"
    done = {(r["lang"], r["title"]) for r in PC.rows(path)}
    want: dict[str, set[str]] = defaultdict(set)
    for r in PC.rows(run / "SITES.jsonl"):
        for lang, title in r["titles"].items():
            if (lang, title) not in done:
                want[lang].add(title)
    client, asked = PC.WS.StoreClient(), 0
    with path.open("a", encoding="utf-8", newline="\n") as out:
        for lang, titles in sorted(want.items()):
            names = sorted(titles)
            for k in range(0, len(names), 50):
                alias, pages = ask(client, lang, names[k : k + 50], {"prop": "extlinks", "ellimit": "max"})
                got = defaultdict(list)
                for p in pages:
                    got[p["title"]] += [e.get("url") for e in p.get("extlinks", [])]
                asked += 1
                for t in names[k : k + 50]:
                    out.write(json.dumps({"lang": lang, "title": t, "links": [u for u in got[final_of(alias, t)] if u]}, ensure_ascii=False) + "\n")
            out.flush()
    return {"requests": asked}

HEAD = """You are reader {packet} of the language check of a curated map of ancient sites (ancientnerds.com, never cite it). {n} sites. The TEXT of each rests on one source, the English article of Wikipedia. Under each site stand the
article in the language of the country and the fullest one in another language, printed from our own copy; no request to Wikipedia is needed. Spot checks found errors in such texts that the article in another language
would have shown at once. Work on this file and on web pages only; never grep or find over output/remediation, read no ledger or report. No WebSearch and no search page of any site or catalogue.

For every site:
1. Read the articles printed under it, then hold every sentence of TEXT, every claim of CARD, the time band, the place (point, region, side of the river, distance), the type and the name against them: dates and centuries,
   numbers and measures, who built, found or dug it and when, what the name means, which find comes from here and where it is kept, what stands there today, "first", "largest", "only", "oldest". An article is cut where a line says so;
   the whole of it lies in the file named there (open it when the cut part matters).
2. All languages of Wikipedia together are ONE source: that two of them disagree proves nothing yet. Settle every contradiction that matters on a page OUTSIDE Wikipedia: PAGES names registers and the references of the articles, and you
   may open others you can address directly (the monument register, the museum, the excavation, a journal, Pleiades). Read them in few calls, together at most {web} pages for the file:
     cd C:/PythonProjects/AncientMap; ./.venv/Scripts/python.exe -X utf8 scripts/remediation/web_store.py batch <<'E'
     --url '<url>' --find '<words>' '<other words>' --max 900
     E
   A page that refuses is no finding: go to the next one, never wait for it.
   - the outside page contradicts our page: "error", with its address and words;
   - it bears our page out: no finding, name it in the read line;
   - no outside page settles it: "unclear", with the address and the words of the article that disagrees;
   - "error" on an article's words alone only where no witness is needed: our sentence speaks of another place or person, contradicts itself, the arithmetic or the map (country, region, river, direction).
3. A site marked SHORT has a text under {short} characters. Say what the articles add that a visitor would want and that is about THIS place (not the modern town, not the region): what it is, where it lies, when it was used, who dug it
   and what was found, size, what is to be seen. One "extend" line: up to six facts, each with its words copied from the article, or "nothing" when the articles say no more than our text.
4. A site with OPEN POINTS carries doubts of earlier readers. Settle each one the same way: a finding line when it holds, or a line with result "settled" when a page outside Wikipedia proves our words right (its address and words).

Write one JSON object a line, with one script FILE of your own under C:/tmp/lang/, into {answers}
   a finding: {{"site_id": "<full id>", "aspect": "description"|"card"|"period"|"location"|"site_type"|"name"|"picture", "claim": "<the words or value of our page, verbatim>", "result": "error"|"unclear"|"settled",
     "url": "<page>", "quote": "<its words, verbatim, 20 to 400 characters, in its language>", "detail": "<one sentence: what is right instead>"}}   (a claim that stands in text and card: one line each; for period give "proposed": <start year, BC negative>)
   for a SHORT site: {{"site_id": "<full id>", "aspect": "extend", "result": "facts"|"nothing", "facts": [{{"fact": "<in English>", "lang": "<code>", "quote": "<words of that article, verbatim>"}}], "detail": "<for nothing: why>"}}
   for EVERY site: {{"site_id": "<full id>", "aspect": "read", "result": "ok", "langs": [<codes of the articles printed that you read>], "claim": "<the claims you held against them, short>",
     "url": "<the outside page you opened for it, or empty>", "quote": "<20 to 300 characters copied from the FIRST article printed, the passage that says most about our claims>", "detail": "<what bore them out, or what the article lacks>"}}
Then check the file, and mend what is named (the shape or a quote, never a true finding):
     cd C:/PythonProjects/AncientMap; ./.venv/Scripts/python.exe -X utf8 {me} check --run {run} --packet {packet}
How to count, strictly and fairly:
- error and unclear as above. A figure only rounded differently (within about 10 %), another spelling, what our text leaves out, style, length and what you merely cannot confirm are no findings. No finding without a quote.
- The time band is right when the site's beginning, or the beginning of the epoch the sources name for the region, lies in it or next to its edge. A point within about 1 km, or anywhere on a long or large site, is right.
- An article that is plainly about another place, the modern town or a wider area says nothing against ours; say so in the read line.
Report at the end only: how many errors, unclear, settled, extend, sites read, and anything that stopped you or that the next step must know.
"""
#: Letters of an article a packet prints: the first (the country's own) and the others.
FIRST_CHARS, OTHER_CHARS = 9000, 5500
PLAIN = re.compile(r"\s*\[\d+(?:,\s*\d+)*\]")


def plain_of(site: dict) -> str:
    return PLAIN.sub("", site["description"] or "")


def printed(run: Path, r: dict, about: str) -> list[str]:
    out = []
    for i, lang in enumerate(r["langs"]):
        text = article(run, lang, r["qid"])
        limit = round((FIRST_CHARS if i == 0 else OTHER_CHARS) / (1.0 if WIDE.get(lang, 1.0) == 1.0 and lang not in ("zh", "ja", "ko", "zh_yue", "wuu") else 1.7))
        whole = run / "articles" / lang / f"{r['qid']}.txt"
        whole.parent.mkdir(parents=True, exist_ok=True)
        whole.write_text(text, encoding="utf-8", newline="\n")
        shown = text if len(text) <= limit else SL.excerpt(text, about, limit)
        cut = "" if len(text) <= limit else f" | cut to {len(shown)} of {len(text)} characters, whole: C:/PythonProjects/AncientMap/{whole.as_posix()}"
        role = "language of the country" if lang == r["home"] else "fullest other language"
        out.append(f"--- ARTICLE {lang} ({role}): {r['titles'][lang]} | https://{host(lang)}.wikipedia.org/wiki/{DC.quote(r['titles'][lang].replace(' ', '_'), safe='(),:!')}{cut}\n{shown or '(empty)'}")
    return out


def open_points(path: Path | None) -> dict[str, list[dict]]:
    out = defaultdict(list)
    for r in PC.rows(path) if path else []:
        out[r["site_id"]].append(r)
    return out


def build(run: Path, out: Path, only: Path, first: int, size: int, points: Path | None) -> dict:
    live = {r["site_id"]: r for r in PC.rows(run / "SNAPSHOT-1.jsonl")}
    chosen = {r["site_id"]: r for r in PC.rows(run / "SITES.jsonl")}
    known = {(r["lang"], r["title"]): r["links"] for path in (run.parent / "pages-1" / "LINKS.jsonl", run / "LINKS.jsonl") for r in PC.rows(path)}
    doubts = open_points(points)
    order = [s for s in only.read_text(encoding="utf-8").split() if s in live and s in chosen]
    out.mkdir(parents=True, exist_ok=True)
    (run / "web").mkdir(parents=True, exist_ok=True)
    sizes_, packet = [], None
    with (run / "PACKETS.jsonl").open("a", encoding="utf-8", newline="\n") as f:
        for k in range(0, len(order), size):
            packet, part = f"p{first + k // size:03d}", order[k : k + size]
            text = [HEAD.format(packet=packet, n=len(part), web=3 * len(part), short=SHORT, run=run.as_posix(), me=Path(__file__).resolve().relative_to(ROOT).as_posix(),
                                answers=f"C:/PythonProjects/AncientMap/{(run / 'web' / packet).as_posix()}.jsonl")]  # fmt: skip
            for sid in part:
                r, c = live[sid], chosen[sid]
                said = plain_of(r)
                numbered = " ".join(f"({i}) {s}" for i, s in enumerate(re.split(r"(?<=[.!?])\s+(?=[A-Z\"“])", said), 1))
                more = [u for lang in c["langs"] for u in known.get((lang, c["titles"][lang]), [])]
                _, others = DC.pages({**r, "enwiki": ["*"]}, {**known, ("en", "*"): more})
                shown = (r["picture"].get("title") or r["picture"].get("filename")) if r["picture"] else "(none)"
                text.append(f"\n########## {sid} | {r['name']} | {r['country']} | {r['site_type']} | point {r['lat']:.5f}, {r['lon']:.5f} | band {r['band'] or 'undated'}{' | SHORT' if len(said) < SHORT else ''}\n"
                            f"TEXT: {numbered}\nCARD: {r['card'] or '(none)'}\nPICTURE: {shown}\nPAGES: {' '.join(others) or '(none known)'}")  # fmt: skip
                if doubts[sid]:
                    text.append("OPEN POINTS:\n" + "\n".join(f"- {d['aspect']}: {d['detail'][:700]}" for d in doubts[sid]))
                text += printed(run, c, " ".join([r["name"], said, r["card"] or ""]))
            (out / f"{packet}.txt").write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")
            sizes_.append(sum(map(len, text)))
            f.write(json.dumps({"packet": packet, "sites": part, "characters": sizes_[-1]}) + "\n")
    return {"sites": len(order), "packets": len(sizes_), "last": packet, "mean": sum(sizes_) // max(len(sizes_), 1), "largest": max(sizes_, default=0)}


def flat(text: str) -> str:
    return SL.Q.normalise(text)


def judged(run: Path, packet: str, sites: list[str]) -> tuple[list[str], list[dict]]:
    """What is wrong with an answer file, and its lines."""
    path = run / "web" / f"{packet}.jsonl"
    if not path.exists():
        return [f"{path.as_posix()} does not exist"], []
    try:
        said = PC.rows(path)
    except json.JSONDecodeError as exc:
        return [f"not JSON lines: {exc}"], []
    live = {r["site_id"]: r for r in PC.rows(run / "SNAPSHOT-1.jsonl") if r["site_id"] in sites}
    chosen = {r["site_id"]: r for r in PC.rows(run / "SITES.jsonl") if r["site_id"] in sites}
    texts = {s: {x: flat(article(run, x, chosen[s]["qid"])) for x in chosen[s]["langs"]} for s in sites}
    client, out, read = PC.WS.StoreClient(wait_seconds=60), [], {}

    def page_text(url: str) -> str:  # one read a page: kanazawa-u.repo.nii.ac.jp stops for an hour after each
        if url not in read:
            read[url] = PC.WS.read(url, client).text
        return read[url]

    for i, w in enumerate(said, 1):
        sid, aspect, result = w.get("site_id"), w.get("aspect"), w.get("result")
        where = f"line {i} ({live[sid]['name'] if sid in live else sid}, {aspect})"
        if sid not in live:
            out.append(f"{where}: the site is not of this packet")
            continue
        quote = flat(str(w.get("quote") or ""))
        own = texts[sid]
        if aspect == "read":
            if not set(chosen[sid]["langs"]) <= set(w.get("langs") or []):
                out.append(f"{where}: langs must name every article printed: {chosen[sid]['langs']}")
            if len(own[chosen[sid]["langs"][0]]) >= 60 and (len(quote) < 15 or quote not in own[chosen[sid]["langs"][0]]):
                out.append(f"{where}: the quote is not in the first article ({chosen[sid]['langs'][0]}) word for word")
        elif aspect == "extend":
            facts = w.get("facts") or []
            if result not in ("facts", "nothing") or (result == "facts") != bool(facts) or (result == "nothing" and not w.get("detail")):
                out.append(f"{where}: result facts needs facts, nothing needs a detail")
            for f in facts:
                q = flat(str(f.get("quote") or ""))
                if len(q) < 8 or not any(q in t for t in own.values()):
                    out.append(f"{where}: the words of the fact {str(f.get('fact'))[:50]!r} are in no article printed for the site")
        elif aspect not in SL.ASPECTS + ("picture",) or result not in ("error", "unclear", "settled"):
            out.append(f"{where}: unknown aspect or result {result!r}")
        else:
            page = {"description": plain_of(live[sid]), "card": live[sid]["card"] or ""}.get(aspect)
            if page is not None and flat(PLAIN.sub("", str(w.get("claim") or ""))) not in flat(page):
                out.append(f"{where}: the claim is not in our {aspect} word for word")
            if aspect == "period" and result != "settled" and not isinstance(w.get("proposed"), int):
                out.append(f"{where}: period needs proposed, the start year")
            if len(quote) < 15 or not w.get("detail"):
                out.append(f"{where}: needs a quote of at least 15 characters and a detail")
            elif not any(quote in t for t in own.values()):
                if "wikipedia.org" in str(w.get("url")) and result == "settled":
                    out.append(f"{where}: settled needs a page outside Wikipedia")
                try:
                    if quote not in flat(page_text(str(w.get("url")))):
                        out.append(f"{where}: the quote is not on {w.get('url')}")
                except Exception as exc:  # noqa: BLE001 - named to the reader, who takes another page
                    out.append(f"{where}: {w.get('url')} cannot be read again: {str(exc)[:100]}")
    for sid in sites:
        mine = [w for w in said if w.get("site_id") == sid]
        if sum(w.get("aspect") == "read" for w in mine) != 1:
            out.append(f"{live[sid]['name']}: needs exactly one read line")
        if len(plain_of(live[sid])) < SHORT and sum(w.get("aspect") == "extend" for w in mine) != 1:
            out.append(f"{live[sid]['name']}: SHORT, needs exactly one extend line")
    return out, said


def packets(run: Path) -> dict[str, list[str]]:
    return {r["packet"]: r["sites"] for r in PC.rows(run / "PACKETS.jsonl")}


def take_in(run: Path, only: list[str]) -> dict:
    """READ.jsonl: one line per site whose packet is answered and proven; a packet with a problem is named and left out."""
    kept = {r["site_id"]: r for r in PC.rows(run / "READ.jsonl")}
    chosen = {r["site_id"]: r for r in PC.rows(run / "SITES.jsonl")}
    live = {r["site_id"]: r for r in PC.rows(run / "SNAPSHOT-1.jsonl")}
    refused, fresh = {}, 0
    for packet, sites in packets(run).items():
        if (only and packet not in only) or all(s in kept for s in sites) or not (run / "web" / f"{packet}.jsonl").exists():
            continue
        problems, said = judged(run, packet, sites)
        if problems:
            refused[packet] = problems[:4]
            continue
        at = SL.now()
        for sid in sites:
            mine = [w for w in said if w["site_id"] == sid]
            read = next(w for w in mine if w["aspect"] == "read")
            extend = next((w for w in mine if w["aspect"] == "extend"), None)
            kept[sid] = {"site_id": sid, "name": live[sid]["name"], "home": chosen[sid]["home"], "langs": chosen[sid]["langs"], "packet": packet, "at": at, "read_at": SL.read_at(run / "SNAPSHOT-1.jsonl"),
                         "chars": len(plain_of(live[sid])), "quote": read["quote"], "outside": read.get("url") or None, "extend": extend and extend["result"], "facts": (extend or {}).get("facts") or [],
                         "found": dict(Counter(f"{w['aspect']}:{w['result']}" for w in mine if w["aspect"] not in ("read", "extend")))}  # fmt: skip
            fresh += 1
    SL.common.write_jsonl(run / "READ.jsonl", list(kept.values()))
    return {"read": len(kept), "new": fresh, "refused": refused}


def status(run: Path) -> dict:
    asked = packets(run)
    kept = PC.rows(run / "READ.jsonl")
    found = Counter()
    for r in kept:
        found.update({k.split(":")[1] for k in r["found"]})
    return {"packets": len(asked), "without_answer": [p for p in asked if not (run / "web" / f"{p}.jsonl").exists()], "sites_asked": sum(map(len, asked.values())), "sites_read": len(kept), "sites_with": dict(found),
            "extend": dict(Counter(r["extend"] for r in kept if r["extend"]))}  # fmt: skip


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=("sizes", "choose", "fetch", "links", "build", "check", "import", "status"))
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--shard", default="1/1")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--sites", type=Path)
    ap.add_argument("--points", type=Path, help="build: the open points of goal_status.py --out")
    ap.add_argument("--first", type=int, default=1)
    ap.add_argument("--size", type=int, default=8)
    ap.add_argument("--packet", nargs="*", default=[])
    a = ap.parse_args()
    if a.command == "check":
        problems, said = judged(a.run, a.packet[0], packets(a.run)[a.packet[0]])
        print(json.dumps({"ok": not problems, "lines": len(said), "problems": problems[:40]}, ensure_ascii=False, indent=1))
        return 1 if problems else 0
    done = {
        "sizes": lambda: sizes(a.run), "choose": lambda: choose(a.run), "links": lambda: links(a.run), "fetch": lambda: fetch(a.run, a.shard),
        "build": lambda: build(a.run, a.out, a.sites, a.first, a.size, a.points), "import": lambda: take_in(a.run, a.packet), "status": lambda: status(a.run),
    }[a.command]()  # fmt: skip
    print(json.dumps(done, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
