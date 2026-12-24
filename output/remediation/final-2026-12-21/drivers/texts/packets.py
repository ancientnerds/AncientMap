"""The economy round of lane WN (owner decision D165): one packet file per batch instead of web research.

    PY=./.venv/Scripts/python.exe; T=output/remediation/final-2026-12-21/drivers/texts/packets.py
    $PY -X utf8 $T pages  --run R [--refs REFS.jsonl]            # the pages of the run's sites, once; `refs.py` found more of them
    $PY -X utf8 $T pages  --run R --second RUN                   # a repair of the second look (P8): the articles its findings quote, first
    $PY -X utf8 $T cited  --run R                                # before the verify packets: the pages the drafts quote beside those
    $PY -X utf8 $T build  --run R --handoff H [--group 3]        # H/../<name>-packets/<batch>.txt, or g01.txt of 3 batches
    $PY -X utf8 $T check  --run R --handoff H --batch-id B       # every answer file of the batch
    $PY -X utf8 $T record --run R --handoff H --batch-id B

A packet holds the exported questions as they are and the text of the site's own pages: its articles, its
stored source and the pages its old text cites. The writer writes from them, the verifier is the second
independent reader of the same pages, the judge reads the text with its quotes. Every quote is still checked by
code against the live page at `check-answer` and at the import; nothing of the contract changes.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import sys
import textwrap
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
import opus_handoff  # noqa: E402
import web_store as WS  # noqa: E402
from phase4.wc4 import checked_sentences  # noqa: E402
from wc import cli  # noqa: E402

PY = "./.venv/Scripts/python.exe"
CACHE = Path("output/remediation/final-2026-10-08/wiki_cache")
NEVER = ("ancientnerds", "grokipedia", "wikiwand", "kiddle", "dbpedia", "alchetron", "aroundus", "archive.org",
         "youtube", "facebook", "tripadvisor", "wikidata.org")
WORDS = ("archaeolog", "excavat", "ruins", "ancient", "century BC", "BCE", "Roman", "prehistoric", "tomb", "temple")
STAGE = {
    "w": ("write", "check-answer", "fact_checker"),
    "r": ("revise", "check-answer", "fact_checker"),
    "v": ("verify", "verify-check-answer", "wc_web_verifier"),
    "j": ("judge", "judge-check-answer", "pilot_judge"),
    "c": ("check", "check-answer", "fact_checker"),
}


#: A site whose pages together hold less than this (3,000 characters of a page counted at most) may be searched for by its writer.
THIN_PAGES = 1500


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def clip(text: str, name: str, head: int, total: int) -> str:
    """The start of a page and, of a long one, the passages with the site's name or a word of its past."""
    text = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()
    if len(text) <= total:
        return text
    out, left = [text[:head]], total - head
    short = re.split(r"[,(]", name)[0].strip()
    found, _ = WS.passages(text[head:], [short, *WORDS] if short else WORDS, 700)
    for start, passage in found:
        if left <= 200:
            break
        out.append(f"[... at {head + start}] {passage[:left]}")
        left -= len(passage)
    return "\n".join(out)


def urls_of(site: dict, cached: dict[str, list[dict]]) -> list[str]:
    raw = site["raw_data"]
    raw = json.loads(raw) if isinstance(raw, str) else raw or {}
    found = []
    if site["enwiki_title"]:
        found.append("https://en.wikipedia.org/wiki/" + quote(site["enwiki_title"].replace(" ", "_"), safe="_(),'"))
    source = ((raw.get("_description_provenance") or {}).get("attribution") or {}).get("url") or ""
    pinned = re.match(r"https://(\w+)\.wikipedia\.org/w/index\.php\?title=([^&]+)&oldid=", source)
    if pinned:  # the article the sentences were copied from, in its present version
        found.append(f"https://{pinned[1]}.wikipedia.org/wiki/{pinned[2]}")
    found += [f"https://{p['lang']}.wikipedia.org/wiki/" + quote(p["title"].replace(" ", "_"), safe="_(),'")
              for p in cached.get(site["id"], []) if p["lang"] != "en"]
    found.append(site["source_url"] or "")
    found += [c.get("url") or "" for c in raw.get("description_citations") or []]
    out: list[str] = []
    for url in found:
        if url.startswith("http") and not any(n in url for n in NEVER) and WS.page_url(url) not in map(WS.page_url, out):
            out.append(url)
    wiki = [u for u in out if "wikipedia.org" in u][:3]
    return wiki + [u for u in out if "wikipedia.org" not in u][:3]


def with_refs(got: list[dict], ref: dict | None, name: str, client: WS.StoreClient) -> list[dict]:
    """The pages of a site and those `refs.py` found: the articles in other languages, the cited pages that name it."""
    held = {WS.page_url(p["url"]) for p in got}
    for url in (ref or {}).get("articles", []):
        if WS.page_url(url) not in held:
            with contextlib.suppress(Exception):  # an article that cannot be read was named by `refs.py`
                text = WS.read(url, client).text
                got.append({"url": url, "chars": len(text), "text": clip(text, name, 3000, 5000 if "en.wiki" in url else 3000)})
    return got + [p for p in (ref or {}).get("pages", []) if WS.page_url(p["url"]) not in held]


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).casefold()


def quotes_of(run: Path) -> list[tuple[str, str, str]]:
    """What a run's texts rest on, as (site id, address, quote): of its drafts, or of the sentences its check kept."""
    if (run / "DRAFTS.jsonl").exists():
        return [(d["site_id"], q["url"], q["quote"]) for d in rows(run / "DRAFTS.jsonl") for s in d["drafted"] for q in s["quotes"]]
    said: dict[tuple[str, str], dict] = {}  # a later round asks again only what the earlier one left open
    for path in sorted(run.glob("round-*/ANSWERS.jsonl"), key=lambda p: int(p.parent.name.split("-")[1])):
        said.update({(a["label"], n): r["answer"] for a in rows(path) for n, r in a["results"].items()})
    return [(site_id, q["url"], q["quote"]) for (site_id, _), s in said.items() if s["verdict"].startswith("KEEP") for q in s["quotes"]]


def live_quotes(run: Path, snapshot: Path) -> list[tuple[str, str, str]]:
    """The quotes the last accepted check found for the sentences that stand live, for the sites of the run."""
    from site_review import packet as P  # noqa: PLC0415 - only this step reads the runs

    asked, evidence = set((run / "CANDIDATES.txt").read_text(encoding="utf-8").split()), P.Evidence(run.resolve().parent)
    return [(row["site_id"], q["url"], q["quote"]) for row in rows(snapshot) if row["site_id"] in asked and (row["description_check"] or {}).get("run")
            for found in evidence.quotes(row, checked_sentences(row["description"])) for q in found]


def cited(run: Path, snapshot: Path | None = None) -> dict:
    """The passages the drafts quote and the packet does not hold yet: of a page it lacks, and of one it cut before them.
    With the snapshot of a sentence check also those the live sentences rest on."""
    held, client, added, lost = rows(run / "PACKET_PAGES.jsonl"), WS.StoreClient(), 0, []
    wanted: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for site_id, url, said in quotes_of(run) + (live_quotes(run, snapshot) if snapshot else []):
        wanted[site_id][url].append(said)
    for site in held:
        have = {WS.page_url(p["url"]): p for p in site["pages"] if "text" in p}
        for url, quotes in wanted[site["site_id"]].items():
            page = have.get(WS.page_url(url))
            if page is not None:
                quotes = [q for q in quotes if flat(q)[:60] not in flat(page["text"])]
                if not quotes or page["chars"] <= len(page["text"]):
                    continue
            try:
                text = WS.read(url, client).text
            except Exception as exc:  # noqa: BLE001 - named; the verifier sees the quote alone
                lost.append(f"{url}: {type(exc).__name__}")
                continue
            passages = WS.passages(text, [q[:60] for q in quotes], 900)[0]
            if page is not None:
                page["text"] += "".join(f"\n[... at {at}] {part}" for at, part in passages)[:18000]
                added += 1
                continue
            shown_text = text if len(text) <= 3000 else text[:400] + "".join(f"\n[... at {at}] {part}" for at, part in passages)[:18000]
            site["pages"].append({"url": url, "chars": len(text), "text": shown_text, "cited": True})
            added += 1
    (run / "PACKET_PAGES.jsonl").write_text("".join(json.dumps(d, ensure_ascii=False) + "\n" for d in held), encoding="utf-8")
    return {"added": added, "not_read": lost}


def quoted_by_second(second: Path | None) -> dict[str, dict[str, list[str]]]:
    """Per site the pages the second look's findings about its description quote, each with the quotes."""
    out: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    if second is None:
        return out
    titles = {r["site_id"]: r["titles"] for r in rows(second / "SITES.jsonl")}
    for r in rows(second / "REVIEW.jsonl"):
        for s in r["aspects"].get("description", {}).get("sentences", []):
            # a finding of the own-page check quotes no page: it names no passage to print
            if s.get("quote") and (source := re.search(r"\(source: ([^()]+(?:\([^()]*\))?[^()]*)\)$", s.get("detail", ""))):
                name = source[1]
                url = name if name.startswith("http") else f"https://{name}.wikipedia.org/wiki/" + quote(titles[r["site_id"]][name].replace(" ", "_"), safe="_(),'")
                out[r["site_id"]][url].append(s["quote"])
    return out


def pages(run: Path, refs: Path | None, second: Path | None = None) -> dict:
    asked = set((run / "CANDIDATES.txt").read_text(encoding="utf-8").split())
    sites = [r for r in rows(run / "ROWS.jsonl") if r["id"] in asked]
    cached = defaultdict(list)
    for line in rows(CACHE / "INDEX.jsonl"):
        cached[line["site_id"]].append(line)
    client, more = WS.StoreClient(), {r["site_id"]: r for r in rows(refs)} if refs else {}
    found = quoted_by_second(second)
    whole = not (run / "DEFECTS.jsonl").exists()  # a new text is written from all its pages, a check needs the passages

    def one(site: dict) -> dict:
        got = []
        for url, quotes in found[site["id"]].items():
            try:
                text = WS.read(url, client).text
            except Exception as exc:  # noqa: BLE001 - named, like a page below
                got.append({"url": url, "problem": f"{type(exc).__name__}: {str(exc)[:160]}"})
                continue
            around = "".join(f"\n[... at {at}] {part}" for at, part in WS.passages(text[1500:], [q[:60] for q in quotes], 900)[0])
            got.append({"url": url, "chars": len(text), "second": True, "text": (clip(text, site["name"], 3500, 6000) if whole else text[:1500]) + around})
        own = [u for u in urls_of(site, cached) if WS.page_url(u) not in {WS.page_url(g["url"]) for g in got}]
        if second and not whole:  # beside the article a note quotes: the English one, or the two pages the text was written from
            own = [u for u in own if "en.wikipedia" in u] or own[:2]
        for url in own:
            try:
                text = WS.read(url, client).text
            except Exception as exc:  # noqa: BLE001 - a page that cannot be read is left out, and named
                got.append({"url": url, "problem": f"{type(exc).__name__}: {str(exc)[:160]}"})
                continue
            wiki = "wikipedia.org" in url
            got.append({"url": url, "chars": len(text),
                        "text": clip(text, site["name"], 4500 if wiki else 1500, 8000 if "en.wiki" in url else 4000)})
        return {"site_id": site["id"], "name": site["name"], "pages": with_refs(got, more.get(site["id"]), site["name"], client)}

    with ThreadPoolExecutor(6) as pool:
        done = list(pool.map(one, sites))
    (run / "PACKET_PAGES.jsonl").write_text("".join(json.dumps(d, ensure_ascii=False) + "\n" for d in done), encoding="utf-8")
    amount = [sum(p.get("chars", 0) for p in d["pages"]) for d in done]
    return {"sites": len(done), "without_a_second_page": sorted(d["site_id"] for d in done if second and not any("second" in p and "text" in p for p in d["pages"])),
            "without_800_chars": sum(a < 800 for a in amount),
            "pages": sum(1 for d in done for p in d["pages"] if "text" in p),
            "not_read": sum(1 for d in done for p in d["pages"] if "problem" in p)}


HEAD = {
    "c": """You are Opus checker {batch} of the Ancient Nerds Wikipedia-based descriptions (flow C, economy round of owner decision D165). You check {n} text(s) sentence by sentence, each text on its own.
Everything you need is in this file: per site its QUESTION (THE RULE FOR THIS TEXT, the sentences, what a reader noted) and then PAGES: the article the sentences were copied from, in its present version, and the other pages we hold. PAGES take the place of the web research the question asks for: no WebSearch, no other page, no other file of the repository, no git, no database.
- Settle every note first, then go through the other sentences: a sentence goes only for one of the three reasons of the rule. A sentence about the modern town, the parish, the county or another monument is "other-place"; its quote is the words of the page that show what the sentence speaks of.
- Then read the sentences you keep alone, in order, as the page will show them. One that no longer says what it speaks of is "referent-lost". The kept text must say what and where the site is; where the only sentence that says so would go, keep it unless a source contradicts it, and say so in the note.
- Quotes are copied character for character from PAGES (not across a "[... at" mark), 20 to 500 characters, with that page's URL and the page's main heading as title.
STEPS (run from C:/PythonProjects/AncientMap)
1. With one Python script write every answer, only its JSON object, to {scratch}/<site_id>.json
2. Check them all: {py} -X utf8 {tool} check --run {run} --handoff {handoff} --batch-id {batch}
3. Correct what it names, never the finding, and record: {py} -X utf8 {tool} record --run {run} --handoff {handoff} --batch-id {batch}
Then report in one or two sentences how many sentences you kept and dropped, and which texts have lost what they need to stand alone.
""",
    "r": """You are Opus repairer {batch} of the Ancient Nerds web-sourced descriptions (lane WN, economy round of owner decision D165). You settle the objections of {n} text(s), each on its own.
Everything you need is in this file: per site its QUESTION (the text, its quotes, the objections) and then PAGES, the text of the pages the text was written from. PAGES take the place of the web research the question asks for: no WebSearch, no other page, no other file.
- A sentence the objector proves wrong is reworded so that the quotes carry it (the proposed wording is often right), or deleted. A sentence no page supports loses the unsupported piece, or is deleted.
- The text keeps at least 4 sentences and 320 characters where PAGES allow it: put another fact of PAGES in the place of a deleted sentence. Below 2 supported sentences withdraw it.
- Quotes are copied character for character from PAGES (not across a "[... at" mark), 20 to 500 characters.
STEPS (run from C:/PythonProjects/AncientMap)
1. With one Python script write every answer, only its JSON object, to {scratch}/<site_id>.json
2. Check them all: {py} -X utf8 {tool} check --run {run} --handoff {handoff} --batch-id {batch}
3. Correct what it names and check again, at most twice.
4. Record them all: {py} -X utf8 {tool} record --run {run} --handoff {handoff} --batch-id {batch}
Then report in one or two sentences how many you recorded and which texts you withdrew, and why.
""",
    "w": """You are Opus writer {batch} of the Ancient Nerds web-sourced descriptions (lane WN, economy round of owner decision D165). You answer {n} question(s), each about another site, each on its own.
Everything you need is in this file: per site its QUESTION and then PAGES, the text of the pages we fetched for it. PAGES take the place of the web research the question asks for: no other file of the repository.
- A site marked THIN has too little in PAGES. For it, and only for it, one WebSearch (name, country, kind of place) and then up to four pages, all THIN sites together in at most four calls: {py} -X utf8 scripts/remediation/web_store.py batch <<'E' (one line per page: --url '<url>' --find '<words>' '<other words>'; then a line E). A refused search is not replaced by another search tool: open the likely pages (register, museum, university, Wikipedia in the country's language) by their address. A THIN site for which that finds nothing gets no sentences, and the note names what you searched and opened.
What decides whether your text is published:
- 4 to 7 sentences, together 450 to 700 characters wherever PAGES carry that much about this place, never under 320. The text on the page now is missing, too short or wrong.
- Sentence 1: what kind of place it is and where it lies; no figure, date, period or superlative; it carries the "name".
- A number, date, century, count, measurement, superlative, cause or name origin stands only on two witnesses (all Wikipedias together are ONE) or is attributed in the sentence to the scholar, excavation or institution the page names ("attributed_to"). Otherwise leave it out and say what can be seen, was found or happened there. Period words ("Iron Age", "Roman") need no second witness.
- A sentence never opens with It, Its, This, These, They, Their, He, She, There or Here, shares no run of words with its quote as long as the question forbids, and says only what its quotes say, hedges included.
- Is the passage about THIS place, or about the modern town, a namesake, the region, a museum? Only the first counts. If PAGES carry no such text of 320 characters, answer with no sentences and say in the note what they hold.
- Quotes are copied character for character from PAGES (not across a "[... at" mark), 20 to 500 characters.
STEPS (run from C:/PythonProjects/AncientMap)
1. With one Python script write every answer, only its JSON object, to {scratch}/<site_id>.json
2. Check them all: {py} -X utf8 {tool} check --run {run} --handoff {handoff} --batch-id {batch}
3. Correct what it names and check again, at most twice; a sentence you cannot repair is taken out.
4. Record them all: {py} -X utf8 {tool} record --run {run} --handoff {handoff} --batch-id {batch}
Then report in one or two sentences how many you recorded and which sites you left without a text, and why.
""",
    "v": """You are Opus verifier {batch} of the Ancient Nerds web-sourced descriptions (lane WN, economy round of owner decision D165). You verify {n} site(s), each on its own, before the text is published. You wrote none of them.
Everything you need is in this file: per site its QUESTION and then PAGES, the text of the pages the text was written from. PAGES take the place of the web research the question asks for: no WebSearch, no other page, no other file. The site's own article counts as a source here; you are the second, independent reader of the same pages.
For every kept sentence read the whole passage around its quote in PAGES, and look in the other pages of the site for a statement that disagrees:
- SUPPORTED: a page states every claim of the sentence, about THIS place (not its surroundings, the modern town, a namesake), with the hedge the page has. Every word is a claim: how, by whom, from what, "only", "largest".
- WRONG: a page contradicts a claim as worded, or the pages disagree and the sentence gives one side as settled. Give that quote.
- UNSUPPORTED: no page states some claim. For both, end the note with "Proposed:" and the whole sentence as the pages support it, or "Proposed: null" (the answer has no field of its own for it).
STEPS (run from C:/PythonProjects/AncientMap)
1. With one Python script write every answer, only its JSON object, to {scratch}/<site_id>.json
2. Check their shape: {py} -X utf8 {tool} check --run {run} --handoff {handoff} --batch-id {batch}
3. Correct what it names, never the finding, and record: {py} -X utf8 {tool} record --run {run} --handoff {handoff} --batch-id {batch}
Then report in one or two sentences how many sentences are SUPPORTED, UNSUPPORTED and WRONG and how many texts incoherent.
""",
    "j": """You are Opus judge {batch} of the Ancient Nerds web-sourced descriptions (lane WN, economy round of owner decision D165). You judge {n} finished text(s), each on its own. You neither wrote nor verified them.
A writer wrote each text from the site's pages and a second agent verified it against them. You read the text as a visitor of the page would, and each sentence beside its quotes: no WebSearch, no page, no other file. SUPPORTED: the quotes carry every claim of the sentence. UNSUPPORTED: a claim goes beyond its quotes. WRONG: a quote, or another sentence of the text, contradicts it (give that quote).
STEPS (run from C:/PythonProjects/AncientMap)
1. With one Python script write every answer, only its JSON object, to {scratch}/<site_id>.json
2. Check their shape: {py} -X utf8 {tool} check --run {run} --handoff {handoff} --batch-id {batch}
3. Correct what it names, never the finding, and record: {py} -X utf8 {tool} record --run {run} --handoff {handoff} --batch-id {batch}
Then report in one or two sentences what you found.
""",
}


#: Added to the check packet of a repair of the second look: what the notes are, and that the rest was read before.
SECOND = """The notes of this file come from a reader who held each text against the site's articles in other languages; the article a note quotes is printed first. You are the second, independent reader: does that source contradict the sentence as it is worded, about this place? Weigh the witnesses.
- DROP the sentence when the other source is at least as good a witness as the English article (local, more precise, cites the excavation), also when two witnesses of the same weight disagree about what the sentence gives as settled.
- KEEP it when the note rests on a misreading, on another part of the site, on a rounding, or when the English article cites the better source; the note then says which.
- The other sentences were read against their article before: KEEP them with one short quote each, unless a page printed here contradicts one."""


def names(handoff: Path) -> tuple[Path, Path]:
    return handoff.parent / f"{handoff.name}-packets", handoff.parent / f"{handoff.name}-scratch"


def round_of(handoff: Path) -> str:
    """The round by the last letter of the handoff's name; a write round of a repair run holds `revise` questions."""
    kind = handoff.name.rsplit("-", 1)[-1][0]
    return "r" if kind == "w" and any(handoff.glob("*/revise")) else kind


def wrapped(text: str) -> str:
    """Lines of at most 1,000 characters, broken at a space: a quote may differ in whitespace, and no reader cuts them."""
    return "\n".join(part for line in text.splitlines() for part in (textwrap.wrap(line, 1000, break_long_words=False, break_on_hyphens=False) or [""]))


def shared_lines(asked: list[list[str]]) -> list[str]:
    """The lines every question of the batch holds, in order: the rules, which one print covers."""
    if len(asked) < 2:
        return []
    everywhere = set(asked[0]).intersection(*map(set, asked[1:]))
    return [x for x in asked[0] if len(x) > 60 and x in everywhere]


def build(run: Path, handoff: Path, group: int, notes: Path | None) -> dict:
    told = json.loads(notes.read_text(encoding="utf-8")) if notes else {}
    kind = round_of(handoff)
    held = {d["site_id"]: d for d in rows(run / "PACKET_PAGES.jsonl")} if kind != "j" else {}
    packets, scratch = names(handoff)
    packets.mkdir(exist_ok=True)
    sizes = {}
    batches = [m.parent.name for m in sorted(handoff.glob("*/MANIFEST.jsonl"))]
    for start in range(0, len(batches), group):
        members = batches[start : start + group]
        batch = ",".join(members)
        lines = [line for b in members for line in rows(handoff / b / "MANIFEST.jsonl")]
        (scratch / members[0]).mkdir(parents=True, exist_ok=True)
        parts = [HEAD[kind].format(batch=batch, n=len(lines), py=PY, tool=Path(__file__).resolve().relative_to(ROOT).as_posix(),
                                   run=run.as_posix(), handoff=handoff.as_posix(), scratch=(scratch / members[0]).as_posix())]
        if kind == "c" and any("second" in p for line in lines for p in held[line["label"]]["pages"]):
            parts.append(SECOND)
        asked = [(handoff / line["prompt_path"]).read_text(encoding="utf-8").replace(line["label"], "<site_id>").splitlines() for line in lines]
        rules = shared_lines(asked)
        if rules:
            parts.append("\nTHE RULES AND THE ANSWER FORMAT OF EVERY QUESTION BELOW (printed once; <site_id> is the site's own id)\n" + "\n".join(rules))
        for number, (line, question) in enumerate(zip(lines, asked, strict=True), 1):
            sid = line["label"]
            parts.append(f"\n########## SITE {number} of {len(lines)}: {sid}\nQUESTION\n" + "\n".join(x for x in question if x not in rules))
            if kind != "j":
                thin = kind == "w" and (sid in told or sum(min(p.get("chars", 0), 3000) for p in held[sid]["pages"]) < THIN_PAGES)
                if sid in told:
                    parts.append(f"\nWHY AN EARLIER WRITER LEFT THIS SITE WITHOUT A TEXT (a lead for your search): {told[sid]}")
                parts.append("\nPAGES of this site" + (": THIN - you may search for this site (see above)" if thin else ""))
                for page in held[sid]["pages"]:
                    if "text" in page and "oldid=" not in page["url"]:
                        text = page["text"][: 24000 if kind == "v" else 9000 if "\n[... at " in page["text"] else 8000 if page.get("second") else 6000 if "en.wikipedia" in page["url"] else 3000]  # the quoted passages stand at the end of a page's text
                        parts.append(f"--- {page['url']} ({page['chars']} characters)\n{wrapped(text)}")
        text = "\n".join(parts)
        packet = members[0] if group == 1 else f"g{start // group + 1:02d}"
        (packets / f"{packet}.txt").write_text(text, encoding="utf-8", newline="\n")
        sizes[packet] = len(text)
    return {"packets": str(packets), "batches": list(sizes), "chars": sum(sizes.values()), "largest": max(sizes.values())}


def called(main: Callable[[list[str]], int], args: list[str]) -> tuple[int, str]:
    """One command of a lane's tool in this process: its exit code and what it said."""
    said = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
        try:
            code = int(main(args) or 0)
        except SystemExit as stop:
            code = stop.code if isinstance(stop.code, int) else 1
        except Exception as exc:  # noqa: BLE001 - one answer's fault is named and the others are still read
            print(f"{type(exc).__name__}: {exc}")
            code = 1
    said.flush()
    return code, "\n".join(x for x in said.buffer.getvalue().decode("utf-8").splitlines() if "Logging configured" not in x)


def each(run: Path, handoff: Path, batches: str, recording: bool) -> int:
    _, command, role = STAGE[round_of(handoff)]
    _, scratch = names(handoff)
    bad = 0
    members = batches.split(",")
    for batch, line in [(b, line) for b in members for line in rows(handoff / b / "MANIFEST.jsonl")]:
        sid, source = line["label"], scratch / members[0] / f"{line['label']}.json"
        if not source.exists():
            print(f"{sid}: NO ANSWER FILE {source.as_posix()}")
            bad += 1
            continue
        if recording:
            args = ["answer", "--dir", handoff.as_posix(), "--batch-id", batch, "--stage", line["stage"], "--label", sid,
                    "--answered-by", f"opus-{handoff.name.rsplit('-', 1)[0]}-{batch}", "--model", "claude-opus-5-6",
                    "--role", role, "--text-file", source.as_posix()]
        else:
            args = [command, "--run-dir", run.as_posix(), "--handoff", handoff.as_posix(), "--batch-id", batch,
                    "--label", sid, "--text-file", source.as_posix()]
        code, said = called(opus_handoff.main if recording else cli.main, args)
        if code == 0 and (recording or '"ok": false' not in said):
            print(f"{sid}: {'recorded' if recording else 'ok'}" + ("" if recording else shown(said)))
        else:
            bad += 1
            print(f"{sid}: PROBLEM\n{said[-1800:]}")
    print(f"{bad} of the batch with a problem")
    return 1 if bad else 0


def shown(said: str) -> str:
    """The length of the text a written answer leaves."""
    found = re.search(r'"description": "((?:[^"\\]|\\.)*)"', said)
    if found is None:
        return ""
    text = re.sub(r" ?\[[0-9]+\]", "", json.loads(f'"{found[1]}"'))
    return f", {len(text)} characters"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("pages", "cited", "build", "check", "record"))
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--handoff", type=Path)
    parser.add_argument("--refs", type=Path, help="pages: the REFS.jsonl of refs.py")
    parser.add_argument("--second", type=Path, help="pages: the run of second_look.py whose findings are repaired")
    parser.add_argument("--live", type=Path, help="cited: a snapshot of the live pages; adds what the last check found for their sentences")
    parser.add_argument("--batch-id", help="one batch, or the batches of a packet joined by commas")
    parser.add_argument("--group", type=int, default=1, help="build: so many batches in one packet")
    parser.add_argument("--notes", type=Path, help="build: {site_id: why it has no text yet} as JSON; each of these sites may be searched for")
    args = parser.parse_args()
    if args.command == "pages":
        print(json.dumps(pages(args.run, args.refs, args.second)))
        return 0
    if args.command == "cited":
        print(json.dumps(cited(args.run, args.live)))
        return 0
    if args.command == "build":
        print(json.dumps(build(args.run, args.handoff, args.group, args.notes)))
        return 0
    return each(args.run, args.handoff, args.batch_id, args.command == "record")


if __name__ == "__main__":
    raise SystemExit(main())
