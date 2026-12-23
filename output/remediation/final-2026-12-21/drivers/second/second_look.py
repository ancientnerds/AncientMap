"""P8, the second look: what a page says, held against the site's articles in OTHER languages (spot check 1, 2026-12-23).

    S=output/remediation/final-2026-12-21/drivers/second/second_look.py; RUN=output/remediation/final-2026-12-21/second
    $PY $S list   --run RUN --snapshot SNAPSHOT.jsonl --lanes W,L,N [--sites FILE]   # RUN/SITES.jsonl, what there is to read
    $PY $S fetch  --run RUN                                                          # the articles still missing (1 a second)
    $PY $S build  --run RUN --handoff H --snapshot S [--group 12] [--first N] [--ready] [--after H0 ...]   # H-packets/pNNN.txt
        # --ready: only sites whose articles are all on disk; --after: not the sites an earlier handoff asks
    $PY $S check  --run RUN --handoff H --packet p001
    $PY $S record --run RUN --handoff H --packet p001 --answered-by AGENT --model claude-opus-5-6
    $PY $S import --run RUN --handoff H                                              # RUN/REVIEW.jsonl, the shape of the site review
    $PY $S merge  --run RUN --snapshot S                                             # one row per site for the open findings of several looks
    $PY $S doubts --run RUN --after H0 H1 --out FILE                                 # what the knowledge checks could not settle
    $PY $S build  --own --doubted FILE --run RUN --handoff H --snapshot S [--group]  # the doubt round over that file
    $PY $S build  --own --run RUN --handoff H --snapshot S [--group 30] [--sites F]  # P9, the knowledge check: every page, no articles

The site review judged every page against its own sources, for most sites one English article. The first spot check found what
that cannot show: a mistake of that article. The article in the language of the country, or the fullest one in another, often
knows better. A finding needs a quote the code finds in such an article (or on a page the agent read through the page server).
Only findings are written; what no other article contradicts is not touched. The run is a review of its own: `goal_status.py`
counts its findings beside those of the first round, and the repair lanes read its REVIEW.jsonl like the first one.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
import goal_status as GS  # noqa: E402
import opus_handoff as OH  # noqa: E402
import roles as RO  # noqa: E402
import web_store as WS  # noqa: E402
from bcases.collect import api_json  # noqa: E402
from fields import harvest as HV  # noqa: E402
from identity import common  # noqa: E402
from identity.wiki import article_url  # noqa: E402
from opus_audit import quotes as Q  # noqa: E402
from phase4.wc4 import checked_sentences, strip_markers  # noqa: E402
from run_files import now  # noqa: E402
from site_review import packet as P  # noqa: E402
from site_review import questions as QU  # noqa: E402

HARVEST = ROOT / "output/remediation/fields/wd5s/harvest-2026-12-23c"
#: The site review whose confirmed card claims a finding here leaves standing.
FIRST = ROOT / "output/remediation/final-2026-12-21/review/REVIEW.jsonl"
STAGE, ROLE, PROMPT_ID = "second-look", "site_reviewer", "second-look-v1"
#: Read besides `harvest.READ_LANGS`; kept in the run's own directory.
MORE_LANGS = ("ar", "fa", "he", "ja", "zh", "ko", "ka", "hy", "az", "sq", "eu", "gl", "cy", "be")
LANGS = (*HV.READ_LANGS, *MORE_LANGS)
DENSE = frozenset({"ar", "fa", "he", "ja", "zh", "ko", "ka", "hy", "ru", "uk", "bg", "sr", "mk", "el", "be"})
HOME = {
    "Greece": "el", "Cyprus": "el tr", "Peru": "es", "Spain": "es ca", "Italy": "it", "Türkiye": "tr de", "France": "fr", "Mexico": "es", "Egypt": "de ar",
    "Portugal": "pt", "Germany": "de", "Bulgaria": "bg", "Guatemala": "es", "Serbia": "sr", "Croatia": "hr", "Malta": "it", "Ukraine": "uk", "Azerbaijan": "az ru",
    "Sweden": "sv", "Algeria": "fr ar", "Denmark": "da", "Greenland": "da", "Saudi Arabia": "ar", "Iraq": "de ar", "Belize": "es", "Georgia": "ka ru",
    "Albania": "sq", "Kosovo": "sq sr", "Lebanon": "fr ar", "Poland": "pl", "Switzerland": "de fr", "Israel": "he", "Palestine": "he ar", "Iran": "fa de",
    "North Macedonia": "mk", "Austria": "de", "Armenia": "hy ru", "Tunisia": "fr ar", "Bolivia": "es", "South Korea": "ko", "Netherlands": "nl",
    "Kazakhstan": "ru", "Syria": "de ar", "Jordan": "de ar", "Norway": "no", "Bahrain": "ar", "Belgium": "nl fr", "Indonesia": "id", "Honduras": "es",
    "Finland": "fi sv", "Chile": "es", "Taiwan": "zh", "North Korea": "ko", "China": "zh", "Libya": "it ar", "Bosnia and Herzegovina": "bs sr", "Panama": "es",
    "Morocco": "fr ar", "Slovakia": "sk", "Mongolia": "ru", "Romania": "ro", "Hungary": "hu", "Czechia": "cs", "Slovenia": "sl", "Montenegro": "sr", "Moldova": "ro",
    "Russia": "ru", "Uzbekistan": "ru", "Turkmenistan": "ru", "Tajikistan": "ru", "Kyrgyzstan": "ru", "Japan": "ja", "Colombia": "es", "Ecuador": "es",
    "Argentina": "es", "Brazil": "pt", "Costa Rica": "es", "El Salvador": "es", "Nicaragua": "es", "Cuba": "es", "Venezuela": "es", "Wales": "cy", "Sudan": "de ar",
    "Yemen": "ar de", "Oman": "ar de", "United Arab Emirates": "ar", "Kuwait": "ar", "Qatar": "ar", "Belarus": "be ru", "Cambodia": "fr de", "Laos": "fr", "Vietnam": "fr",
}  # fmt: skip
THEN = ("de", "fr", "es", "it", "ru", "nl", "pt", "pl", "ca", "sv", "uk", "cs", "tr", "hu", "da", "no", "fi")
ARTICLES, WIDE, DENSE_WIDE = 2, 4200, 2600
WHERE = {"description": QU.SENTENCE_WHY, "card": QU.CLAIM_WHY}
ASPECTS = ("description", "card", "period", "location", "site_type", "name", "identity")
YEARS = re.compile(r"\d{3,4}|\b[IVX]{1,5}\b|a\. ?C|v\. ?Chr|av\. J|ante|до н|пр\. ?н|π\.Χ|MÖ|Jh|siglo|secolo|siècle|siecle|століт|столет|век", re.I)
WORD = re.compile(r"[^\W_]{4,}|\d+")

RULES = """You are agent {packet} of the Ancient Nerds second look (role {role}). {n} site pages were written from English sources, for most of them one English Wikipedia article. For every page this file prints what it says and the site's articles in other languages. Find what the page gets WRONG: the slips of the English article that another source shows.

HOW TO JUDGE
- Read each page sentence by sentence against the other articles: dates and centuries, numbers and measures, who and by whom, where (region, side of the river, distance), which material, what kind of place, what was found, what still stands, "first", "largest", "only".
- A finding needs a QUOTE: words copied exactly from an article printed here (in its language), at least 8 characters, no "..." inside, or from a page you read yourself. The code looks it up.
- "wrong": the other source contradicts the page and is the better witness (more precise, local, cites the excavation, or common sense and the page's own words side with it). "unclear": two sources of the same weight disagree and the page states one of them as settled.
- NOT a finding: something the page leaves out; another spelling; rounding, or a measure within about 10 %; a more precise date that fits the page's; an article that plainly is about another place, the modern town or a wider area (say so under identity only when the page's own item is the wrong one); your own knowledge without a quote.
- period: the page shows a band. Report it when the other article puts the BEGINNING of the place (first building, first settlement) into another band, or when the page shows "(empty)" and the article dates the place. "right" is then the start year, BC negative (a century or epoch by its first year).
- location: report it when the article gives a point or place more than about 1 km from the page's point (its infobox is not printed; words such as "13 km south-west of X" are).
- Expect about one page in six to have a finding. An invented finding costs a repair run and may damage a right page; a missed one stays online.
- When a contradiction matters and the printed articles do not settle it, you may read pages: at most {calls} for this whole file, {py} -X utf8 scripts/remediation/web_store.py read --url URL --find 'WORDS'. Never cite ancientnerds.com.

ANSWER: one JSON list with one object per site, in the order of the file:
[{{"site_id": "...", "findings": []}},
 {{"site_id": "...", "findings": [
   {{"aspect": "description", "n": 3, "status": "wrong", "why": "contradicted", "quote": "situé dans l'ouest de la Serbie", "source": "fr", "right": "Mount Cer lies in western Serbia", "detail": "The page says central Serbia."}},
   {{"aspect": "card", "claim": "in central Serbia", "status": "wrong", "why": "contradicted", "quote": "...", "source": "fr", "right": "...", "detail": "..."}},
   {{"aspect": "period", "status": "wrong", "right": -900, "quote": "...", "source": "it", "detail": "..."}}]}}]
aspect: description (with "n", the number of the sentence) | card (with "claim", words copied from the card) | period | location | site_type | name | identity.
why (description, card): contradicted | hedge_lost (the page states as settled what is a guess or a dispute) | other_place (it tells of another place) | {more}.
source: the language code printed over the article, or the address of a page you read. right: what is right, in English. detail: one short sentence.

STEPS (from C:/PythonProjects/AncientMap)
1. Write the whole list with one script to {scratch}/answers.json
2. {py} -X utf8 {me} check --run {run} --handoff {handoff} --packet {packet}
3. Mend the shape it names, never drop a true finding for it; then {py} -X utf8 {me} record --run {run} --handoff {handoff} --packet {packet} --answered-by {packet} --model claude-opus-5-6
Then end with one line: how many findings, and anything the next step must know."""


OWN_RULES = """You are agent {packet} of the Ancient Nerds knowledge check (role {role}). This file holds {n} pages about ancient sites, grouped by country. Each was checked against its own source before. What is left are the mistakes that source itself makes, and slips between text, card and record. Find them with what you know.

HOW
1. Read every page as the archaeologist who knows that region. Hold every statement against what you know and against the rest of the page: dates, centuries and rulers; who found or dug it, and when; the material; measures; direction and distance (the point is printed: does a place "south of X" lie inside X, is the region or municipality the right one?); the kind of monument (temple or tomb, engraving or painting, dolmen or menhir, bridge of which age); what stands today (original, rebuilt, a replica, moved to a museum); "only", "first", "oldest", "largest", "never"; card against text against period; other names that are no names of this place (a word for "archaeological site", the modern town, another place).
2. Note each doubt that has a concrete reason: you remember it otherwise, or the page contradicts itself or the map. Then settle your best doubts on pages that must know: the heritage register, the museum, the excavation, a university, UNESCO, the Wikipedia article in the language of the country. At most {calls} page reads for this file, all in one or two calls:
   {py} -X utf8 scripts/remediation/web_store.py batch <<'E'
   --url 'https://...' --find 'WORDS' --max 1200
   E
   No WebSearch, no search page of any site. An address that does not answer is not tried again. Never cite ancientnerds.com.
3. A finding needs a QUOTE from a page you read: words copied exactly, at least 8 characters, no "..." inside. The code looks it up. Your memory alone is no finding.
- "wrong": the page you read contradicts the statement and is a good witness. "unclear": two sources of the same weight disagree and the page states one of them as settled.
- NOT a finding: something the page leaves out; spelling; rounding, or a measure within about 10 %; a more precise date that fits the page's; an epoch word shown as its band's edge.
- period: report it when the BEGINNING of the place (first building, first settlement) falls into another band, or the page shows "(empty)" and a page you read dates the place. "right" is the start year, BC negative.
- location: report a point more than about 1 km from the place, or a country that is not the place's.
- name: report a name that misleads (a word for "archaeological site", another place, a god or a person the place is only named after), not a spelling.
- A doubt you could not settle goes into "doubts" in one short sentence. Most pages have neither.

ANSWER: one JSON list with one object per site, in the order of the file:
[{{"site_id": "...", "findings": [], "doubts": []}},
 {{"site_id": "...", "findings": [
   {{"aspect": "description", "n": 3, "status": "wrong", "why": "contradicted", "quote": "situé dans l'ouest de la Serbie", "source": "https://fr.wikipedia.org/wiki/...", "right": "Mount Cer lies in western Serbia", "detail": "The page says central Serbia."}},
   {{"aspect": "card", "claim": "in central Serbia", "status": "wrong", "why": "contradicted", "quote": "...", "source": "https://...", "right": "...", "detail": "..."}},
   {{"aspect": "period", "status": "wrong", "right": -900, "quote": "...", "source": "https://...", "detail": "..."}}],
  "doubts": ["n 5: the wall is Byzantine as far as I know; no page read"]}}]
aspect: description (with "n", the number of the sentence) | card (with "claim", words copied from the card) | period | location | site_type | name | identity.
A mistake that stands in text and card is two findings.
why (description, card): contradicted | hedge_lost (the page states as settled what is a guess or a dispute) | other_place (it tells of another place) | {more}.
source: the address of the page you read. right: what is right, in English. detail: one short sentence.

STEPS (from C:/PythonProjects/AncientMap)
1. Write the whole list with one script to {scratch}/answers.json
2. {py} -X utf8 {me} check --run {run} --handoff {handoff} --packet {packet}
3. Mend the shape it names, never drop a true finding for it; then {py} -X utf8 {me} record --run {run} --handoff {handoff} --packet {packet} --answered-by {packet} --model claude-opus-5-6
Then end with one line: how many findings and doubts, and anything the next step must know."""

#: The round after the knowledge check: the doubts it could not settle, each with the page it is about.
DOUBT_RULES = (
    """You are agent {packet} of the Ancient Nerds doubt round (role {role}). This file holds {n} pages about ancient sites. An archaeologist read each and doubted something in it, but had no page at hand to settle it. The doubts stand under each page. Settle them.

HOW
1. For each doubt find a page that must know: the excavation or its report, the heritage register, the museum, the university, UNESCO, a journal article, the Wikipedia article in the language of the country or about the person, king, battle or neighbouring place the doubt speaks of. You may read {calls} pages for this file, in a few calls:
   {py} -X utf8 scripts/remediation/web_store.py batch <<'E'
   --url 'https://...' --find 'WORDS' --max 1200
   E
   and use WebSearch for the hardest doubts, at most 8 searches for the file; when it says its budget is used up, go on without it. No search page of any site by other means. An address that does not answer is not tried again. Never cite ancientnerds.com.
2. A doubt that proves right is a finding: with a QUOTE from a page you read, words copied exactly, at least 8 characters, no "..." inside. The code looks it up. Memory alone is no finding. A doubt that proves wrong, or that no page settles, is left out. What you see on the way and can prove as well is a finding too.
"""
    + OWN_RULES[OWN_RULES.index('- "wrong": the page you read') :].replace("- A doubt you could not settle goes into \"doubts\" in one short sentence. Most pages have neither.\n", "- A doubt no page settles stays in \"doubts\", in one short sentence.\n")
)



def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def text_path(run: Path, lang: str, qid: str) -> Path:
    if lang in HV.READ_LANGS and (kept := HARVEST / "wikis" / lang / f"{qid}.json").exists():
        return kept
    return run / "wikis" / lang / f"{qid}.json"


def article(run: Path, lang: str, qid: str) -> str:
    path = text_path(run, lang, qid)
    if not path.exists():
        return ""
    data = json.loads(path.read_text(encoding="utf-8"))
    return "" if data["missing"] else P.body(data["text"])


def links(entity: dict) -> dict[str, str]:
    held = entity.get("sitelinks") or {}
    return {lang: held[f"{lang}wiki"]["title"] for lang in LANGS if f"{lang}wiki" in held}


def make_list(run: Path, snapshot: Path, lanes: set[str], only: Path | None, closed: set[str]) -> dict:
    wanted = None if only is None else set(only.read_text(encoding="utf-8").split())
    out, left = [], Counter()
    for site in rows(snapshot):
        sid = site["site_id"]
        if wanted is not None and sid not in wanted:
            continue
        lane = P.lane_of(site)
        if lane is None or lane not in lanes:
            left[f"lane {lane}"] += 1
        elif sid in closed:
            left["the place itself is open"] += 1
        elif len(site["qids"]) != 1:
            left["no item"] += 1
        elif not (HARVEST / "entities" / f"{site['qids'][0]}.json").exists():
            left["item not harvested"] += 1
        else:
            qid = site["qids"][0]
            have = links(json.loads((HARVEST / "entities" / f"{qid}.json").read_text(encoding="utf-8")))
            linked = P.url_page(site["source_url"] or "")
            have = {lang: title for lang, title in have.items() if linked is None or linked[0] != lang}
            if not have:
                left["English article only"] += 1
                continue
            home = [x for x in HOME.get(site["country"], "").split() if x in have]
            order = [*home, *(x for x in THEN if x in have and x not in home), *(x for x in LANGS if x in have and x not in home and x not in THEN)]
            on_disk = [x for x in order if x not in home and text_path(run, x, qid).exists()]
            on_disk.sort(key=lambda x: -len(article(run, x, qid)))
            chosen = list(dict.fromkeys([*home[:2], *on_disk, *order]))[:ARTICLES]
            out.append({"site_id": sid, "qid": qid, "lane": lane, "langs": chosen, "titles": {x: have[x] for x in chosen}})
    run.mkdir(parents=True, exist_ok=True)
    common.write_jsonl(run / "SITES.jsonl", out)
    missing = sum(not text_path(run, x, r["qid"]).exists() for r in out for x in r["langs"])
    return {"sites": len(out), "left_out": dict(left), "articles_to_fetch": missing}


def fetch(run: Path, pace: float) -> dict:
    asked = 0
    with HV.open_fetcher(HARVEST) as net:
        for r in rows(run / "SITES.jsonl"):
            for lang in r["langs"]:
                path = text_path(run, lang, r["qid"])
                if path.exists():
                    continue
                time.sleep(pace if asked else 0)
                asked += 1
                body = api_json(net, f"https://{lang}.wikipedia.org/w/api.php", {
                    "action": "query", "prop": "extracts|info", "explaintext": "1", "exsectionformat": "wiki", "titles": r["titles"][lang],
                    "redirects": "1", "format": "json", "formatversion": "2"}, ns=f"second_{lang}wiki")  # fmt: skip
                page = body["query"]["pages"][0]
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"qid": r["qid"], "lang": lang, "title": page.get("title"), "revid": page.get("lastrevid"),
                                            "missing": bool(page.get("missing")) or page.get("extract") is None, "text": page.get("extract"), "fetched_at": now()},
                                           ensure_ascii=False), encoding="utf-8")  # fmt: skip
    return {"fetched": asked}


def excerpt(text: str, about: str, limit: int) -> str:
    """The start of the article, then the paragraphs that share the most names, numbers and datings with the page."""
    parts = [x.strip() for x in text.split("\n") if x.strip() and not x.startswith("==")]
    known = {w.casefold() for w in WORD.findall(about)}
    kept, used = set(), 0
    for i, part in enumerate(parts):
        if used + len(part) > limit * 0.4 and kept:
            break
        kept.add(i)
        used += len(part)
    ranked = sorted((i for i in range(len(parts)) if i not in kept),
                    key=lambda i: -(len({w.casefold() for w in WORD.findall(parts[i])} & known) + 1.5 * len(YEARS.findall(parts[i]))) / (len(parts[i]) + 200))  # fmt: skip
    for i in ranked:
        if used + len(parts[i]) <= limit:
            kept.add(i)
            used += len(parts[i])
    return "\n".join(P.wrap(P.start_of(parts[i], limit)) for i in sorted(kept))


def said_by(site: dict) -> tuple[str, ...]:
    """The numbered sentences of a page's text; a page without one has none."""
    return tuple(checked_sentences(site["description"])) if site["description"] else ()


def own_text(site: dict) -> str:
    said = said_by(site)
    return "\n".join([*P._record(site)[:6], "DESCRIPTION", *(f"[{i}] {s}" for i, s in enumerate(said, 1)), f"CARD: {site['card'] or '(empty)'}"])


def page_text(site: dict, run: Path, entry: dict, harvest: P.Harvest) -> str:
    said = said_by(site)
    out = [*P._record(site)[:5], "DESCRIPTION"]
    out += [f"[{i}] {s}" for i, s in enumerate(said, 1)]
    out += [f"CARD: {site['card'] or '(empty)'}", *P._wikidata(site, harvest)[:9]]
    about = " ".join([site["name"], site["description"], site["card"] or ""])
    for lang in entry["langs"]:
        text = article(run, lang, entry["qid"])
        if len(text) >= 120:
            out += [f"--- ARTICLE {lang}: {entry['titles'][lang]}", excerpt(text, about, DENSE_WIDE if lang in DENSE else WIDE)]
    return "\n".join(out)


def build_own(run: Path, handoff: Path, snapshot: Path, group: int, only: Path | None, after: list[Path], doubted: Path | None = None) -> dict:
    """P9, the knowledge check: every page without an article, the pages of a country together, from west to east.
    With `doubted` (the file of `doubts`): only those pages, each with the doubts to settle."""
    before = {line["label"] for earlier in after for line in OH.manifest(earlier)}
    wanted = None if only is None else set(only.read_text(encoding="utf-8").split())
    sites = [r for r in rows(snapshot) if r["site_id"] not in before and (wanted is None or r["site_id"] in wanted)]
    sites.sort(key=lambda r: (r["country"] or "", r["lon"], r["lat"]))
    if doubted is None:
        return packets_of([(r["site_id"], own_text(r)) for r in sites], OWN_RULES, 24, run, handoff, snapshot, group)
    said = {r["site_id"]: r["doubts"] for r in rows(doubted)}
    texts = [(r["site_id"], own_text(r) + "\nDOUBTS TO SETTLE\n" + "\n".join(f"- {d}" for d in said[r["site_id"]])) for r in sites if r["site_id"] in said]
    return packets_of(texts, DOUBT_RULES, 40, run, handoff, snapshot, group)


def build(run: Path, handoff: Path, snapshot: Path, group: int, first: int | None, ready: bool, after: list[Path]) -> dict:
    harvest = P.Harvest(HARVEST)
    sites = {r["site_id"]: r for r in rows(snapshot)}
    before = {line["label"] for earlier in after for line in OH.manifest(earlier)}
    entries = [e for e in rows(run / "SITES.jsonl") if e["site_id"] not in before]
    if ready:
        entries = [e for e in entries if all(text_path(run, x, e["qid"]).exists() for x in e["langs"])]
    texts = [(e["site_id"], page_text(sites[e["site_id"]], run, e, harvest)) for e in entries]
    texts = [(sid, text) for sid, text in texts if "--- ARTICLE" in text]
    out = packets_of(texts[:first] if first else texts, RULES, 4, run, handoff, snapshot, group)
    return {**out, "without_article": len(entries) - len(texts)}


def packets_of(texts: list[tuple[str, str]], rules: str, calls: int, run: Path, handoff: Path, snapshot: Path, group: int) -> dict:
    out, scratch_root = handoff.parent / f"{handoff.name}-packets", handoff.parent / f"{handoff.name}-scratch"
    out.mkdir(parents=True, exist_ok=True)
    sizes = []
    for number, start in enumerate(range(0, len(texts), group), 1):
        packet, mine = f"p{number:03d}", texts[start : start + group]
        scratch = scratch_root / packet
        scratch.mkdir(parents=True, exist_ok=True)
        head = rules.format(packet=packet, role=ROLE, n=len(mine), calls=calls, py="./.venv/Scripts/python.exe", scratch=scratch.as_posix(), run=run.as_posix(),
                            handoff=handoff.as_posix(), me=Path(__file__).resolve().relative_to(ROOT).as_posix(),
                            more=" | ".join(w for w in QU.SENTENCE_WHY if w not in (QU.CONTRADICTED, QU.HEDGE_LOST, QU.OTHER_PLACE, QU.NOT_IN_SOURCE)))  # fmt: skip
        body = [head]
        for i, (sid, text) in enumerate(mine, 1):
            OH.export(handoff, batch_id=packet, stage=STAGE, label=sid, field=None, prompt=f"{PROMPT_ID}\n{text}")
            body.append(f"\n########## SITE {i} of {len(mine)}: {sid}\n{text}")
        (out / f"{packet}.txt").write_text("\n".join(body), encoding="utf-8", newline="\n")
        sizes.append(sum(map(len, body)))
    (run / f"HANDOFF-{handoff.name}.json").write_text(json.dumps({"handoff": handoff.as_posix(), "snapshot": snapshot.as_posix()}), encoding="utf-8")
    return {"sites": len(texts), "packets": len(sizes), "largest": max(sizes, default=0), "mean": sum(sizes) // max(len(sizes), 1)}


def asked(handoff: Path, packet: str) -> dict[str, str]:
    return {label: (handoff / line["prompt_path"]).read_text(encoding="utf-8") for (_, label), line in OH.read_manifest(handoff, packet).items()}


def problems_of(site: dict, prompt: str, answer: dict, client: WS.StoreClient) -> list[str]:
    said, out = said_by(site), []
    printed = Q.normalise(prompt.partition("--- ARTICLE")[2])
    for i, f in enumerate(answer.get("findings", [None]), 1):
        where = f"{site['name']} finding {i}"
        if not isinstance(f, dict) or f.get("aspect") not in ASPECTS or f.get("status") not in (QU.WRONG, QU.UNCLEAR):
            out.append(f"{where}: needs an aspect of {ASPECTS} and a status wrong or unclear")
            continue
        aspect = f["aspect"]
        if aspect in WHERE and f.get("why") not in WHERE[aspect]:
            out.append(f"{where}: why must be one of {WHERE[aspect]}")
        if f.get("why") == QU.CONTRADICTED and f["status"] != QU.WRONG:
            out.append(f"{where}: contradicted is always wrong; an even dispute is unclear with why hedge_lost")
        if aspect == "description" and not (isinstance(f.get("n"), int) and 1 <= f["n"] <= len(said)):
            out.append(f"{where}: n must be a sentence number, 1 to {len(said)}")
        if aspect == "card" and (not f.get("claim") or Q.normalise(f["claim"]) not in Q.normalise(site["card"] or "")):
            out.append(f"{where}: the claim is not in the card word for word")
        if aspect == "period" and not isinstance(f.get("right"), int):
            out.append(f"{where}: right must be the start year as a number, BC negative")
        if not f.get("right") and f.get("right") != 0 or not f.get("detail"):
            out.append(f"{where}: needs right and detail")
        quote = Q.normalise(str(f.get("quote") or ""))
        source = str(f.get("source") or "")
        if len(quote) < QU.MIN_QUOTE_CHARS:
            out.append(f"{where}: needs a quote of at least {QU.MIN_QUOTE_CHARS} characters")
        elif source.startswith("http"):
            if quote not in Q.normalise(WS.read(source, client).text):
                out.append(f"{where}: the quote is not on {source}")
        elif quote not in printed:
            out.append(f"{where}: the quote is in none of the articles printed for this site")
    return out


def judged(run: Path, handoff: Path, packet: str, answers: list) -> tuple[list[str], dict[str, dict]]:
    snapshot = Path(json.loads((run / f"HANDOFF-{handoff.name}.json").read_text(encoding="utf-8"))["snapshot"])
    prompts = asked(handoff, packet)
    sites = {r["site_id"]: r for r in rows(snapshot) if r["site_id"] in prompts}
    if not isinstance(answers, list) or not all(isinstance(a, dict) and isinstance(a.get("findings"), list) for a in answers):
        return ["the file is no JSON list of {site_id, findings: [...]}"], {}
    given = {a.get("site_id"): a for a in answers}
    problems = [f"{sites[s]['name']} ({s}): no answer" for s in prompts if s not in given] + [f"{s}: not of this packet" for s in given if s not in prompts]
    client = WS.StoreClient()
    for sid, a in given.items():
        if sid in prompts:
            problems += problems_of(sites[sid], prompts[sid], a, client)
    return problems, given


def confirmed_claims(first: dict | None, site: dict, bad: list[str]) -> list[dict]:
    """The claims of the live card the site review found right and no finding here speaks of."""
    if first is None or not site["card"] or first["card"] != site["card"]:
        return []
    said = [Q.normalise(b) for b in bad]
    claims = (first["aspects"].get("card") or {}).get("claims", [])
    return [c for c in claims if c["status"] == QU.OK and not any((t := Q.normalise(c["claim"])) in b or b in t for b in said)]


def entry_of(site: dict, findings: list[dict], titles: dict[str, str], first: dict | None) -> dict[str, dict]:
    """The findings in the shape of a review row's aspects; `url` is the page a quote was found on."""
    said, out = said_by(site), {}
    for f in findings:
        f["url"] = f["source"] if f["source"].startswith("http") else article_url(f["source"], titles[f["source"]])
    for aspect in {f["aspect"] for f in findings}:
        mine = [f for f in findings if f["aspect"] == aspect]
        worst = QU.WRONG if any(f["status"] == QU.WRONG for f in mine) else QU.UNCLEAR
        note = [{**{k: f[k] for k in ("n", "claim", "why", "quote", "status", "url") if k in f}, "detail": f"{f['detail']} Right: {f['right']} (source: {f['source']})"} for f in mine]
        if aspect == "description":
            bad = {f["n"]: {**f, "text": said[f["n"] - 1]} for f in note}
            out[aspect] = {"coherent": True, "status": worst, "sentences": [bad.get(n, {"n": n, "status": QU.OK}) for n in range(1, len(said) + 1)]}
        elif aspect == "card":
            out[aspect] = {"status": worst, "claims": [*note, *confirmed_claims(first, site, [f["claim"] for f in mine])]}
        else:
            out[aspect] = {**note[0], "status": worst, "proposed": mine[0]["right"], **({"part": "item"} if aspect == "identity" else {})}
    return out


def read_at(snapshot: Path) -> str:
    """When production was read for a snapshot: a value written later is not the one a look judged."""
    return json.loads(snapshot.with_suffix(".json").read_text(encoding="utf-8"))["read_at"]


#: The columns a finding about a field speaks of; it falls when one of them reads otherwise now.
SPOKEN_OF = {"period": ("period_start", "band"), "location": ("lat", "lon", "country"), "site_type": ("site_type",), "name": ("name", "aliases"), "identity": ("name", "source_url", "qids")}


def still_shown(aspect: str, look: dict, live: dict, snapshots: dict[str, dict[str, dict]]) -> bool:
    """Whether the page shows the value the look judged. Text and card are held against their words in `merged_entry`."""
    if aspect not in SPOKEN_OF:
        return True
    seen = snapshots[look["handoff"]][live["site_id"]]
    return all(seen[c] == live[c] for c in SPOKEN_OF[aspect])


def in_order(review: list[dict]) -> list[dict]:
    """The rows with their round: a site's looks counted in the order they were answered. The lanes read the highest round."""
    count: Counter = Counter()
    by_time = sorted(range(len(review)), key=lambda i: (GS.moment(review[i]["at"]), i))
    for i in by_time:
        count[review[i]["site_id"]] += 1
        review[i]["round"] = count[review[i]["site_id"]]
    return review


def take_in(run: Path, handoff: Path) -> dict:
    snapshot = Path(json.loads((run / f"HANDOFF-{handoff.name}.json").read_text(encoding="utf-8"))["snapshot"])
    sites = {r["site_id"]: r for r in rows(snapshot)}
    known = rows(run / "REVIEW.jsonl") if (run / "REVIEW.jsonl").exists() else []
    done = {(r["handoff"], r["site_id"]) for r in known}
    first = {r["site_id"]: r for r in rows(FIRST)}  # the latest round of a site stands last
    titles = {r["site_id"]: r["titles"] for r in rows(run / "SITES.jsonl")}
    fresh, waiting = [], 0
    for line in OH.manifest(handoff):
        sid = line["label"]
        if (handoff.as_posix(), sid) in done:
            continue
        if not (handoff / line["answer_path"]).exists():
            waiting += 1
            continue
        prompt = (handoff / line["prompt_path"]).read_text(encoding="utf-8")
        answer = OH.read_answer(handoff, batch_id=line["batch_id"], stage=STAGE, label=sid, prompt=prompt)
        if problem := RO.answer_problem(answer.answered_by, answer.model, answered_at=answer.answered_at):
            raise SystemExit(f"{sid}: {problem}")
        site = sites[sid]
        fresh.append({"site_id": sid, "name": site["name"], "round": 0, "batch_id": line["batch_id"], "at": answer.answered_at, "by": answer.answered_by, "model": answer.model,
                      "lane": P.lane_of(site), "description_sha256": P.sha(site["description"]) if site["description"] else None, "card": site["card"], "handoff": handoff.as_posix(),
                      "read_at": read_at(snapshot), "aspects": entry_of(site, json.loads(answer.text)["findings"], titles.get(sid, {}), first.get(sid))})  # fmt: skip
    common.write_jsonl(run / "REVIEW.jsonl", in_order([*known, *fresh]))
    tally = Counter(f"{a}:{e['status']}" for r in fresh for a, e in r["aspects"].items())
    return {"imported": len(fresh), "waiting": waiting, "with_finding": sum(bool(r["aspects"]) for r in fresh), "findings": dict(sorted(tally.items()))}


def one_of(found: list[dict]) -> dict:
    """Findings about the same words or field as one: a proven mistake before an open question, then the later one."""
    lead = max(enumerate(found), key=lambda x: (x[1]["status"] == QU.WRONG, x[0]))[1]
    more = [f["detail"] for f in found if f is not lead and f.get("detail") and f["detail"] != lead.get("detail")]
    return {**lead, "detail": " || ".join([lead.get("detail") or "", *more])} if more else lead


def merged_entry(aspect: str, entries: list[dict], site: dict) -> dict | None:
    """The open findings of several looks at one aspect, held against what the page says now."""
    if aspect == "description":
        said = [strip_markers(x) for x in said_by(site)]
        by_n: dict[int, list[dict]] = defaultdict(list)
        for f in (f for e in entries for f in e["sentences"] if f["status"] != QU.OK):
            if (text := strip_markers(f["text"])) in said:
                by_n[said.index(text) + 1].append(f)
        found = [{**one_of(v), "n": n, "text": said_by(site)[n - 1]} for n, v in by_n.items()]
        coherent = all(e.get("coherent", True) for e in entries)
        if not found and coherent:
            return None
        bad = {f["n"]: f for f in found}
        body = {"coherent": coherent, "sentences": [bad.get(n, {"n": n, "status": QU.OK}) for n in range(1, len(said) + 1)]}
    elif aspect == "card":
        card = Q.normalise(site["card"] or "")
        groups: list[list[dict]] = []
        for c in (c for e in entries for c in e["claims"] if c["status"] != QU.OK and Q.normalise(c["claim"]) in card):
            words = Q.normalise(c["claim"])
            same = next((g for g in groups if any(words in (w := Q.normalise(x["claim"])) or w in words for x in g)), None)
            groups.append([c]) if same is None else same.append(c)
        found = [one_of(g) for g in groups]
        if not found:
            return None
        words = [Q.normalise(x["claim"]) for g in groups for x in g]
        fine = {Q.normalise(c["claim"]): c for e in entries for c in e["claims"] if c["status"] == QU.OK}
        body = {"claims": [*found, *(c for t, c in fine.items() if t in card and not any(t in w or w in t for w in words))]}
    else:
        return one_of(entries)
    return {**body, "status": QU.WRONG if any(f["status"] == QU.WRONG for f in found) else QU.UNCLEAR}


def merge(run: Path, snapshot: Path) -> dict:
    """One row per site for the findings of several looks that no closing has settled: the lanes read a site's last row only."""
    live = {r["site_id"]: r for r in rows(snapshot)}
    closed = GS.closing_rows(rows(ROOT / "output/remediation/final-2026-12-21/LEDGER.jsonl"))
    known = rows(run / "REVIEW.jsonl")
    looks: dict[str, list[dict]] = defaultdict(list)
    for r in known:
        looks[r["site_id"]].append(r)
    at, fresh, gone = now(), [], Counter()
    snapshots = {}  # what each look read; a merged row was held against its own snapshot and is not merged again
    for r in known:
        if r["handoff"] not in snapshots and not r["handoff"].startswith("merged/"):
            path = Path(json.loads((run / f"HANDOFF-{Path(r['handoff']).name}.json").read_text(encoding="utf-8"))["snapshot"])
            snapshots[r["handoff"]] = {s["site_id"]: s for s in rows(path)}
    for sid, mine in looks.items():
        if sid not in live:
            continue
        entries: dict[str, list[tuple[dict, dict]]] = defaultdict(list)
        mine = sorted((r for r in mine if not r["handoff"].startswith("merged/")), key=lambda r: GS.moment(r["at"]))
        for r in mine:
            for aspect, e in r["aspects"].items():
                if (sid, aspect) not in closed or GS.moment(r["at"]) > GS.moment(closed[sid, aspect]["at"]):
                    if still_shown(aspect, r, live[sid], snapshots):
                        entries[aspect].append((r, e))
                    else:
                        gone[aspect] += 1
        if not mine or not any(r["aspects"] for r in mine):
            continue
        last = mine[-1]
        site, aspects = live[sid], {}
        for aspect, found in entries.items():
            one = merged_entry(aspect, [e for _, e in found], site)
            if one is None:
                gone[aspect] += 1
            else:
                aspects[aspect] = one
        if aspects == max(looks[sid], key=lambda r: GS.moment(r["at"]))["aspects"]:
            continue
        fresh.append({**last, "at": at, "batch_id": "merged", "handoff": f"merged/{at}", "description_sha256": P.sha(site["description"]) if site["description"] else None, "card": site["card"],
                      "lane": P.lane_of(site), "read_at": read_at(snapshot), "aspects": aspects, "merged": [r["at"] for r in mine]})  # fmt: skip
    common.write_jsonl(run / "REVIEW.jsonl", in_order([*known, *fresh]))
    tally = Counter(f"{a}:{e['status']}" for r in fresh for a, e in r["aspects"].items())
    return {"merged": len(fresh), "no_longer_said": dict(gone), "findings": dict(sorted(tally.items()))}


def doubts(run: Path, handoffs: list[Path], out: Path) -> dict:
    """The doubts the knowledge checks could not settle, with the page they are about."""
    listed = []
    for handoff in handoffs:
        snapshot = Path(json.loads((run / f"HANDOFF-{handoff.name}.json").read_text(encoding="utf-8"))["snapshot"])
        sites = {r["site_id"]: r for r in rows(snapshot)}
        for line in OH.manifest(handoff):
            if (path := handoff / line["answer_path"]).exists():
                answer = json.loads(json.loads(path.read_text(encoding="utf-8"))["text"])
                if said := answer.get("doubts"):
                    listed.append({"site_id": line["label"], "name": sites[line["label"]]["name"], "country": sites[line["label"]]["country"], "doubts": said})
    common.write_jsonl(out, listed)
    return {"sites": len(listed), "doubts": sum(len(x["doubts"]) for x in listed)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("list", "fetch", "build", "check", "record", "import", "merge", "doubts"))
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--handoff", type=Path)
    parser.add_argument("--lanes", default="W,L,N,S")
    parser.add_argument("--sites", type=Path)
    parser.add_argument("--group", type=int, default=12)
    parser.add_argument("--first", type=int)
    parser.add_argument("--ready", action="store_true")
    parser.add_argument("--own", action="store_true", help="build: the knowledge check (P9), pages without articles")
    parser.add_argument("--doubted", type=Path, help="build --own: the file of `doubts`, only these pages, to settle them")
    parser.add_argument("--after", type=Path, nargs="*", default=[])
    parser.add_argument("--pace", type=float, default=1.0)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--packet")
    parser.add_argument("--answered-by")
    parser.add_argument("--model")
    a = parser.parse_args()
    if a.command == "list":
        last = {}
        for r in rows(ROOT / "output/remediation/final-2026-12-21/LEDGER.jsonl"):
            last[r["site_id"], r["aspect"]] = r["outcome"]
        print(json.dumps(make_list(a.run, a.snapshot, set(a.lanes.split(",")), a.sites, {s for (s, x), o in last.items() if x == "identity" and o == "owner"})))
    elif a.command == "fetch":
        print(json.dumps(fetch(a.run, a.pace)))
    elif a.command == "build" and a.own:
        print(json.dumps(build_own(a.run, a.handoff, a.snapshot, a.group, a.sites, a.after, a.doubted)))
    elif a.command == "build":
        print(json.dumps(build(a.run, a.handoff, a.snapshot, a.group, a.first, a.ready, a.after)))
    elif a.command == "import":
        print(json.dumps(take_in(a.run, a.handoff)))
    elif a.command == "merge":
        print(json.dumps(merge(a.run, a.snapshot)))
    elif a.command == "doubts":
        print(json.dumps(doubts(a.run, a.after, a.out)))
    else:
        answers = json.loads((a.handoff.parent / f"{a.handoff.name}-scratch" / a.packet / "answers.json").read_text(encoding="utf-8"))
        problems, given = judged(a.run, a.handoff, a.packet, answers)
        if problems:
            print(json.dumps({"recorded": 0, "problems": problems}, ensure_ascii=False, indent=1))
            return 1
        if a.command == "record":
            RO.require_model(ROLE, a.model)
            for sid, answer in given.items():
                OH.write_answer(a.handoff, batch_id=a.packet, stage=STAGE, label=sid, text=json.dumps(answer, ensure_ascii=False, sort_keys=True),
                                answered_by=RO.answered_by(ROLE, a.answered_by), model=OH.ANSWER_MODELS[a.model])  # fmt: skip
        print(json.dumps({"ok": True, "sites": len(given), "findings": sum(len(x["findings"]) for x in given.values()), "recorded": len(given) if a.command == "record" else 0}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
