"""The missing and the wrong links: which Wikidata item and English article is this very site?

Campaign of 2026-12-21. 359 shown sites carry no Wikidata item and no English Wikipedia article, the
duplicate question (D14) found 22 links wrong, and some records carry the article of a kind of thing
("Theatre", "Iron Age"). The re-target lane (`retarget.py`, D13) asks which place a record designates;
this lane asks a record whose place is not in doubt for its links only.

**Population** (`population`): the sites without an item; the `wrong_id` rows of `DUP_DECISIONS.jsonl`;
the sites whose article is one of `GENERIC_TITLES`; and the sites whose article or item the site review
found wrong or unclear (`--findings FILE`; a finding about the description, the card or the picture is
another lane's).

**Leads** (`collect_candidates`, one process, serial): the item behind the record's own Wikipedia page
in another language, the Wikidata items within 1 km of the point, the hits for its name. They are
stored once in `ids/CANDIDATES.jsonl`, stand in the question, and are never an answer.

**Three stages**, all with one answer shape - `ITEM` (with the English title, or without one when the
item has no English article), `UNPLACED` (an item is about the site, but nothing places it within 1 km of
the point) or `NONE` (no item is about the site), each with quotes. An answer that gives up a link the
record carries says what that link is about instead and quotes its page:

* `ids-web` (role `web_verifier`) asks every site;
* `ids-confirm` (role `adversarial`) asks the **same question** again for every decided first answer,
  `NONE` too. It is not told that there is a first answer, so the two are independent;
* `ids-settle` (role `adversarial`) asks the same question a third time where the two differ. It is not
  told of them either, so whichever two agree are independent.

An answer stands when two of them name the same item and article, or say `NONE` (`final_state`). The
machine's gates are L5's: every quote found, the item no redirect, the title exactly the item's own
article, and the item (or its article) within 1 km of the stored point. `UNPLACED` is not written and
stays open, unless the orchestrator places it by hand on the answer's quotes (`ids/PLACED.jsonl`,
`place`). An item another shown record carries, or is given by two answers of its own, is not written
either: the two records are one site or one of them is wrong, which D14 decides. Who carries it is read
from the export of the day, so the site goes on once D14 has decided.

The write is `ids_plan.py`.
"""

from __future__ import annotations

import json
import re
import sys
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any
from urllib.parse import urlsplit

_HERE = Path(__file__).resolve()
REPO = _HERE.parents[3]
for _root in (str(REPO), str(_HERE.parents[1]), str(REPO / "output" / "remediation" / "tools")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from bcases import qid_research as QRS  # noqa: E402 - the Wikidata reads around a point
from bcases.collect import claims_record  # noqa: E402
from census.fetch import Fetcher  # noqa: E402
from fields import harvest as H  # noqa: E402
from l5 import decide as L5D  # noqa: E402
from opus_audit import quotes as Q  # noqa: E402
from phase4.route_stage import wikipedia_title  # noqa: E402
from wc.answers import url_problem  # noqa: E402

from identity import answers as A  # noqa: E402
from identity import common, export  # noqa: E402
from identity.findings import Finding, current, later  # noqa: E402
from identity.prompts import (  # noqa: E402
    cache_entries,
    cache_section,
    earlier_section,
    wiki_cache_dir,
)
from identity.retarget import (  # noqa: E402
    ENTITY_DATA,
    GATE_M,
    QID_RE,
    article_url,
    holders_of,
)
from identity.rounds import (  # noqa: E402
    DECIDED,
    HELD,
    AnswerError,
    Env,
    Outcome,
    Question,
    StageSpec,
    now_utc,
)
from pipeline.lyra.prospector.wiki import CONTROL_RE, enwiki_title_from_url  # noqa: E402

LANE = "ids"
WEB, CONFIRM, SETTLE = "ids-web", "ids-confirm", "ids-settle"
ITEM, UNPLACED, NONE = "ITEM", "UNPLACED", "NONE"
VERDICTS = (ITEM, UNPLACED, NONE)
ANSWER_KEYS = frozenset(
    {
        "site_id", "verdict", "qid", "enwiki_title", "source_url", "stored_about", "why", "quotes",
    }
)  # fmt: skip
#: The parts of an identity finding this lane answers (`site_review/questions.py` IDENTITY_PART), as a
#: question names them.
PARTS = {"article": "English Wikipedia article", "item": "Wikidata item"}
#: Where a question's context and an answer hold the link a finding's part names.
PART_LINKS = {"article": ("enwiki", "enwiki_title"), "item": ("qids", "qid")}
CANDIDATES_FILE = "CANDIDATES.jsonl"
#: English articles about a kind of thing, a period or a subject: never one site's article.
GENERIC_TITLES = frozenset(
    {
        "Archaeological site", "Archaeology", "Dolmen", "Domus de Janas", "Greek pyramids", "Hillfort",
        "History", "Iron Age", "Milecastle", "Mortuary temple", "Naveta", "Nuraghe", "Taula", "Theatre",
        "Tumulus",
    }
)  # fmt: skip
#: Wikidata marks a sitelink that points to a redirect with one of these badges: the item has no
#: article of its own then.
REDIRECT_BADGES = frozenset({"Q70893996", "Q70894304"})
#: Leads shown per question, and items read per site (one `wbgetentities` request holds 50).
MAX_CANDIDATES = 12
MAX_READ = 50
#: A lead further away than this is not shown: the gate is 1 km.
LEAD_METRES = 5000.0


# ------------------------------------------------------------------------------------ the population
def population(
    exported: export.Export,
    decisions: Sequence[Mapping[str, Any]],
    found: Mapping[str, Finding] = MappingProxyType({}),
    again: Collection[str] = (),
) -> dict[str, list[str]]:
    """`site -> why it is asked`, in site order. A site with a finding that is no shown site is refused;
    a `wrong_id` site that left the map since is gone from the export and from this list. `again`: the
    sites a moved round asks, also where another lane's write (an item, a point) took away the reason
    they were asked for first."""
    by_id = common.rows_by_id(exported.shown)
    found = own_findings(found)
    unknown = sorted(set(found) - set(by_id))
    if unknown:
        raise common.IdentityError(
            f"{len(unknown)} flagged site(s) are not shown in the export: {unknown[:3]}"
        )
    qids = export.qids_by_site(exported.ext_ids)
    titles = export.enwiki_by_site(exported.ext_ids)
    why: dict[str, list[str]] = {}
    for sid in sorted(by_id):
        if sid not in qids:
            why.setdefault(sid, []).append("the record carries no Wikidata item")
        for title in titles.get(sid, []):
            if title in GENERIC_TITLES:
                why.setdefault(sid, []).append(
                    f'its article "{title}" is about a kind of thing, a period or a subject'
                )
    for decision in decisions:
        for wrong in decision["wrong_id"]:
            if wrong["site_id"] in by_id:
                why.setdefault(wrong["site_id"], []).append(
                    f"an earlier reading found its links wrong: {wrong['why']}"
                )
    for sid, finding in found.items():
        why.setdefault(sid, []).append(
            f"a review of the whole record found its {PARTS[str(finding.part)]} wrong or unclear"
        )
    for sid in again:
        if sid in by_id:
            why.setdefault(sid, ["its name, links or point were changed: do the links fit it now?"])
    return dict(sorted(why.items()))


def own_findings(found: Mapping[str, Finding]) -> dict[str, Finding]:
    """The identity findings this lane answers: those about the article or the item."""
    return {sid: f for sid, f in found.items() if f.part in PARTS}


# ------------------------------------------------------------------------------------ the leads
def _label(names: Mapping[str, Any]) -> str | None:
    labels = names["labels"]
    for code in ("en", "mul", *sorted(labels)):
        if code in labels:
            return str(labels[code])
    return None


def lead(
    qid: str, facts: Mapping[str, Any], row: Mapping[str, Any], found_by: Sequence[str]
) -> dict[str, Any]:
    """One item as a question shows it."""
    p625 = facts["claims"]["p625"]
    return {
        "qid": qid,
        "label": _label(facts["names"]),
        "description": facts["description"],
        "metres": None if p625 is None else round(common.metres(row, p625)),
        "enwiki": facts["claims"]["enwiki"],
        "found_by": list(found_by),
    }


def shortlist(row: Mapping[str, Any], leads: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The `MAX_CANDIDATES` best leads: the item of the record's own page first, then those that share
    a significant word with the name, then the nearest. One with a point beyond `LEAD_METRES` could
    not pass the gate and is left out."""
    words = common.tokens(row["name"])

    def order(c: Mapping[str, Any]) -> tuple[bool, bool, float, str]:
        far = float("inf") if c["metres"] is None else float(c["metres"])
        return (
            OWN_PAGE not in c["found_by"],
            not words & common.tokens(c["label"] or ""),
            far,
            c["qid"],
        )

    near = [dict(c) for c in leads if c["metres"] is None or c["metres"] <= LEAD_METRES]
    return sorted(near, key=order)[:MAX_CANDIDATES]


OWN_PAGE = "the record's own Wikipedia page"
AROUND = "a point within 1 km"
BY_NAME = "a search for the name"


def read_leads(
    net: Fetcher,
    row: Mapping[str, Any],
    *,
    sleep: Callable[[float], None] = time.sleep,
    pace: float = H.PACE_SECONDS,
) -> list[dict[str, Any]]:
    """The leads of one site, at most four requests one after the other."""
    found: dict[str, list[str]] = {}
    page = wikipedia_title(row["source_url"]) if row["source_url"] else None
    if page is not None and page[0] != "en":
        lang, title = page
        resolved = H.resolve_wiki_titles(net, lang, [title])[title]
        sleep(pace)
        if resolved["wikibase_item"]:
            found.setdefault(resolved["wikibase_item"], []).append(OWN_PAGE)
    for source, qids in (
        (AROUND, QRS.neighbours(net, float(row["lat"]), float(row["lon"]))),
        (BY_NAME, QRS.search(net, str(row["name"]))),
    ):
        sleep(pace)
        for qid in qids:
            if QID_RE.fullmatch(qid):
                found.setdefault(qid, []).append(source)
    # the page's item and the name's hits before the neighbours: a town has a hundred of those
    wanted = sorted(found, key=lambda q: (found[q] == [AROUND], list(found).index(q)))[:MAX_READ]
    if not wanted:
        return []
    facts = QRS.entities(net, wanted)
    sleep(pace)
    return shortlist(
        row,
        [lead(q, facts[q], row, found[q]) for q in wanted if not facts[q]["claims"]["missing"]],
    )


def searched_as(row: Mapping[str, Any]) -> dict[str, Any]:
    """What a site's leads were looked up with. Another lane may change it (D13 gives a record its
    ancient site's name and point): leads around the old place are none for the new one."""
    return {key: row[key] for key in ("name", "lat", "lon")}


def collect_candidates(
    path: Path,
    net: Fetcher,
    rows: Sequence[Mapping[str, Any]],
    *,
    now: Callable[[], str] = now_utc,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, int]:
    """Read the leads of every site that `path` does not hold under its name and point of now, and
    append them, one line per site as it is read: an interrupted run goes on where it stopped, and of
    two lines of a site the last one counts (`web_questions`)."""
    lines = common.read_jsonl(path) if path.exists() else []
    known = {r["site_id"]: r["searched_as"] for r in lines}
    todo = [r for r in rows if known.get(r["id"]) != searched_as(r)]
    path.parent.mkdir(parents=True, exist_ok=True)
    empty = 0
    for row in todo:
        leads = read_leads(net, row, sleep=sleep)
        empty += not leads
        line = {
            "site_id": row["id"],
            "read_at": now(),
            "searched_as": searched_as(row),
            "candidates": leads,
        }
        with path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n")
    return {"sites": len(rows), "read": len(todo), "known": len(known), "without_a_lead": empty}


# ------------------------------------------------------------------------------------ the questions
def context(
    row: Mapping[str, Any],
    why: Sequence[str],
    ext: Mapping[str, Sequence[str]],
    names: Sequence[str],
    candidates: Sequence[Mapping[str, Any]],
    holders: Mapping[str, Sequence[Mapping[str, Any]]],
    cache: Sequence[Mapping[str, str]],
    exported_at: str,
) -> dict[str, Any]:
    """Everything the question is a function of, JSON-able and stored with the round."""
    return {
        "site_id": row["id"],
        "exported_at": exported_at,
        "name": row["name"],
        "names": [n for n in names if n != row["name"]],
        "country": row["country"],
        "site_type": row["site_type"],
        "lat": row["lat"],
        "lon": row["lon"],
        "source_url": row["source_url"],
        "scope_status": row["scope_status"],
        "description": row["description"],
        "qids": list(ext.get("wikidata_qid", [])),
        "enwiki": list(ext.get("enwiki_title", [])),
        "why": list(why),
        "candidates": [
            {
                **c,
                "carried_by": [
                    {"site_id": h["site_id"], "name": h["name"]}
                    for h in holders.get(c["qid"], [])
                    if h["site_id"] != row["id"]
                ],
            }
            for c in candidates
        ],
        "cache": list(cache),
    }


def load_population(
    run: Path, found: Mapping[str, Finding], again: Collection[str] = ()
) -> tuple[export.Export, dict[str, list[str]]]:
    exported = export.load_export(run / common.EXPORT_FILE)
    decisions = common.read_jsonl(run / "DUP_DECISIONS.jsonl")
    return exported, population(exported, decisions, found, again)


def links_of(record: Mapping[str, Any]) -> dict[str, Any]:
    """The part of a question's context another lane's write can change under its answer."""
    return {key: record[key] for key in ("name", "qids", "enwiki", "lat", "lon")}


def shown_links(exported: export.Export) -> dict[str, dict[str, Any]]:
    """`links_of` every shown site, as the export holds it."""
    qids, titles = export.qids_by_site(exported.ext_ids), export.enwiki_by_site(exported.ext_ids)
    return {
        r["id"]: links_of({**r, "qids": qids.get(r["id"], []), "enwiki": titles.get(r["id"], [])})
        for r in exported.shown
    }


def web_questions(
    run: Path,
    *,
    root: Path | None = None,
    found: Mapping[str, Finding] = MappingProxyType({}),
    again: Collection[str] = (),
) -> list[Question]:
    """One question per site of the population, from the discovery's files and the stored leads."""
    exported, why = load_population(run, found, again)
    path = run / LANE / CANDIDATES_FILE
    if not path.exists():
        raise common.IdentityError(
            f"{path} does not exist: run `--lane ids candidates` first (the leads each question shows)"
        )
    by_id = common.rows_by_id(exported.shown)
    last = {r["site_id"]: r for r in common.read_jsonl(path)}
    leads = {s: r["candidates"] for s, r in last.items() if s in why and r["searched_as"] == searched_as(by_id[s])}  # fmt: skip
    missing = sorted(set(why) - set(leads))
    if missing:
        raise common.IdentityError(
            f"{len(missing)} site(s) have no leads in {path} under their name and point of now: run "
            f"`--lane ids candidates` again with the same --findings: {missing[:3]}"
        )
    ext: dict[str, dict[str, list[str]]] = {}
    for e in exported.ext_ids:
        ext.setdefault(e["site_id"], {}).setdefault(e["kind"], []).append(e["value"])
    names: dict[str, dict[str, None]] = {}
    for n in exported.names:
        names.setdefault(n["site_id"], {})[n["name"]] = None
    holders, cache = holders_of(exported), cache_entries(wiki_cache_dir(root))
    return [
        Question(
            sid,
            context(
                by_id[sid], lines, ext.get(sid, {}), list(names.get(sid, {})), leads[sid], holders,
                cache.get(sid, []), exported.exported_at,
            ),
        )
        for sid, lines in why.items()
    ]  # fmt: skip


# -------------------------------------------------------------------------------------- the prompt
TEMPLATE = """You are a web verifier of the identity pass of the Ancient Nerds final repair. One \
curated record of a map of ancient sites; find the Wikidata item and the English Wikipedia article \
that are about exactly this site, or establish that there is none. Research on the open web; read the \
pages you cite.

THE RECORD, as the database holds it (read {exported_at})
  id:           {site_id}
  name:         {name}
  other names:  {names}
  country:      {country}
  point:        {lat}, {lon}
  type:         {site_type}
  source_url:   {source_url}
  Wikidata:     {qids}
  Wikipedia:    {titles}
  description (its first {chars} characters):
{description}

WHY THIS RECORD IS ASKED
{why}
LEADS A MACHINE FOUND (items near the point or with a like name; never an answer by themselves)
{candidates}
{cache}{earlier}
THE QUESTION. Decide ONE verdict:
  ITEM  a Wikidata item is about exactly this site. Give its id as "qid". Give the exact title of its \
English Wikipedia article as "enwiki_title", or null when the item has no English article. The \
record's current item or article may be the right one: then give that.
  UNPLACED  a Wikidata item is about exactly this site, but it has no coordinates or they lie more than \
1 km from the point above. Give "qid" and "enwiki_title" as for ITEM, and say in "why" what makes you \
sure that it is this site.
  NONE  no Wikidata item is about exactly this site, with or without coordinates.

THE RULES
1. Exactly this site: not the town, region, park or larger complex it lies in, not a part of it, not \
a kind of thing ("Taula", "Theatre"), a period or a people, not a namesake elsewhere. An article that \
gives the site a section is not its article.
2. Search before you say NONE: Wikidata for the names above, their spellings in the local language and \
script and the ancient name; the Wikipedia of the country's language; the leads. "why" then names what \
you searched and the nearest thing you found.
3. qid: quote https://www.wikidata.org/wiki/Special:EntityData/<QID>.json verbatim (for example the \
label or the description). The machine reads its coordinates and its article's: for ITEM one of them \
lies within 1 km of the point above, for UNPLACED none does. Never answer NONE because an item cannot be \
placed.
4. enwiki_title: an article, not a redirect and not a disambiguation page, whose Wikidata item is the \
qid you give. Cite https://en.wikipedia.org/wiki/<Title> and quote a sentence that names the site.
5. source_url: only when the record's source_url is an English Wikipedia article about something else \
and there is no English article to give: the URL of another page about exactly this site (a museum, an \
excavation, a heritage register, a paper, a Wikipedia in another language), quoted as well. Otherwise \
null.
6. stored_about: when an ITEM or a NONE gives up the record's current item or article (NONE while it \
carries one, or another item or article than it carries; its source_url counts when it is an English \
Wikipedia article), one sentence that says what each of them is about instead. Open it and quote it: \
the item at https://www.wikidata.org/wiki/Special:EntityData/<QID>.json, the article at its \
en.wikipedia URL as the record gives it. A link is deleted on this answer: if you cannot show that the \
current one is about something else, do not give it up. One exception: a current article URL that only \
redirects to the article you give. For it write "redirect to <Title>" and quote the page it opens, \
citing the URL the record gives. Otherwise null; an UNPLACED gives nothing up, so there it is always null.
7. Every verdict carries quotes: verbatim text (whitespace may differ) of a page you cite by its URL. \
A NONE quotes at least one page that describes this very site - not Wikidata, and not the page of a \
link it gives up - so that it is on \
record which place was searched for. The machine fetches every cited URL and does not count a verdict \
whose quote it cannot find there; at least one quote is a phrase, not the bare name. Never cite ancientnerds.com.

ANSWER with only this JSON object:
{{
 "site_id": "{site_id}",
 "verdict": "ITEM | UNPLACED | NONE",
 "qid": null,
 "enwiki_title": null,
 "source_url": null,
 "stored_about": null,
 "why": "one to three sentences",
 "quotes": [{{"url": "https://...", "quote": "..."}}]
}}
"""


def _candidate_lines(ctx: Mapping[str, Any]) -> str:
    lines = []
    for c in ctx["candidates"]:
        where = "no coordinates" if c["metres"] is None else f"{c['metres']} m from the point"
        article = f'en.wikipedia "{c["enwiki"]}"' if c["enwiki"] else "no English article"
        lines.append(
            f"  - {c['qid']} {c['label'] or '(no label)'}: {c['description'] or 'no description'}; "
            f"{where}; {article}; found by {', '.join(c['found_by'])}"
        )
        lines += [
            f"      already the item of another record of the map: {h['name']} ({h['site_id']})"
            for h in c["carried_by"]
        ]
    return "\n".join(lines) or "  (none)"


def render(ctx: Mapping[str, Any], earlier: str | None = None) -> str:
    """The exact question for one record. Pure: the stored context and, for a re-ask, why the
    earlier answer was held."""
    description = str(ctx["description"] or "(none)")
    return TEMPLATE.format(
        exported_at=ctx["exported_at"],
        site_id=ctx["site_id"],
        name=ctx["name"],
        names="; ".join(ctx["names"]) or "none",
        country=ctx["country"],
        lat=ctx["lat"],
        lon=ctx["lon"],
        site_type=ctx["site_type"],
        source_url=ctx["source_url"] or "none",
        qids=", ".join(f"{q} (https://www.wikidata.org/wiki/{q})" for q in ctx["qids"]) or "none",
        titles=", ".join(f"{t} ({article_url(t)})" for t in ctx["enwiki"]) or "none",
        chars=len(description),
        description="    " + description.replace("\n", "\n    "),
        why="\n".join(f"  - {line}" for line in ctx["why"]),
        candidates=_candidate_lines(ctx),
        cache=cache_section(ctx),
        earlier=earlier_section(earlier),
    )


# ------------------------------------------------------------------------------------ the answer
@dataclass(frozen=True)
class Answer:
    site_id: str
    verdict: str
    qid: str | None
    enwiki_title: str | None
    source_url: str | None
    stored_about: str | None
    why: str
    quotes: tuple[dict[str, str], ...]


def _is_enwiki(url: str) -> bool:
    """An address of the English Wikipedia in any spelling (http, mobile, `index.php`)."""
    labels = (urlsplit(url).hostname or "").lower().split(".")
    return labels[-2:] == ["wikipedia", "org"] and set(labels[:-2]) <= {"en", "m", "www"}


def _parse_source(value: Any, title: str | None, quotes: Sequence[Mapping[str, str]]) -> str | None:
    if value is None:
        return None
    url = A.text_of(value, "source_url", max_chars=1000)
    problem = url_problem(url)
    if problem is not None:
        raise AnswerError(f"source_url: {problem}")
    if _is_enwiki(url) and (title is None or url != article_url(title)):
        raise AnswerError(
            "source_url: an English Wikipedia address is only ever the article given as enwiki_title"
        )
    if re.match(r"https?://(www\.)?wikidata\.org/", url):
        raise AnswerError("source_url: a Wikidata page is no page about the site")
    if not A.cites(quotes, url):
        raise AnswerError("source_url: a quote cites the page given")
    return url


def given_up(ctx: Mapping[str, Any], qid: str | None, title: str | None) -> list[str]:
    """The pages of the links the record carries and an answer naming `qid` and `title` drops."""
    titles = {*ctx["enwiki"], enwiki_title_from_url(ctx["source_url"])} - {None, title}
    return [ENTITY_DATA.format(q) for q in ctx["qids"] if q != qid] + [
        article_url(t) for t in sorted(titles)
    ]


def _cites_page(quotes: Sequence[Mapping[str, str]], page: str) -> bool:
    title = enwiki_title_from_url(page)
    if title is None:
        return A.cites(quotes, page)
    return any(enwiki_title_from_url(q["url"]) == title for q in quotes)


def _parse_stored(
    value: Any, dropped: Sequence[str], quotes: Sequence[Mapping[str, str]]
) -> str | None:
    """What the links an answer gives up are about: each is quoted, so none is removed unread."""
    if not dropped:
        if value is not None:
            raise AnswerError("stored_about is null when no current item or article is given up")
        return None
    if value is None:
        raise AnswerError(
            f"stored_about: the answer gives up {', '.join(dropped)}: say what each is about instead"
        )
    unread = [page for page in dropped if not _cites_page(quotes, page)]
    if unread:
        raise AnswerError(f"stored_about: a quote cites {', '.join(unread)}")
    return A.text_of(value, "stored_about", max_chars=600)


def parse(text: str, ctx: Mapping[str, Any]) -> Answer:
    """The answer in its exact shape; every rule it can break on its own. Nothing is fetched."""
    data = A.load_object(text, ANSWER_KEYS)
    if data["site_id"] != ctx["site_id"]:
        raise AnswerError(f"site_id {data['site_id']!r} is not this question's {ctx['site_id']}")
    verdict = data["verdict"]
    if verdict not in VERDICTS:
        raise AnswerError(f"verdict {verdict!r} is not one of {', '.join(VERDICTS)}")
    why = A.text_of(data["why"], "why", max_chars=900)
    quotes = A.quotes_of(data["quotes"], "quotes", minimum=1)
    qid, title = data["qid"], data["enwiki_title"]
    if verdict == NONE:
        if qid is not None or title is not None:
            raise AnswerError("qid and enwiki_title are null for NONE")
        lost = given_up(ctx, None, None)
        if all(
            "wikidata.org/" in q["url"] or any(_cites_page([q], page) for page in lost)
            for q in quotes
        ):
            raise AnswerError(
                "a NONE quotes a page that describes the site, other than Wikidata and the links it "
                "gives up"
            )
    else:
        qid = A.text_of(qid, "qid")
        if QID_RE.fullmatch(qid) is None:
            raise AnswerError(f"qid {qid!r} is not a Wikidata item id")
        if not A.cites(quotes, ENTITY_DATA.format(qid)):
            raise AnswerError(f"qid: a quote cites {ENTITY_DATA.format(qid)}")
        if title is not None:
            title = A.text_of(title, "enwiki_title", max_chars=255)
            if CONTROL_RE.search(title) or "#" in title or "|" in title:
                raise AnswerError(f"enwiki_title: {title!r} is not an article title")
            if not _cites_page(quotes, article_url(title)):
                raise AnswerError(f"enwiki_title: a quote cites {article_url(title)}")
    source = _parse_source(data["source_url"], title, quotes)
    dropped = [] if verdict == UNPLACED else given_up(ctx, qid, title)
    about = _parse_stored(data["stored_about"], dropped, quotes)
    A.needs_a_phrase(quotes)
    return Answer(ctx["site_id"], verdict, qid, title, source, about, why, quotes)


def cited(answer: Answer, ctx: Mapping[str, Any]) -> set[str]:
    return A.urls_of(answer.quotes)


def titles(answer: Answer, ctx: Mapping[str, Any]) -> set[str]:
    return set() if answer.enwiki_title is None else {answer.enwiki_title}


# ------------------------------------------------------------------------------------ the decision
def _own_article(entity: Mapping[str, Any]) -> str | None:
    """The item's English article, or `None` when it has none or only a redirect."""
    link = (entity.get("sitelinks") or {}).get("enwiki")
    if link is None or REDIRECT_BADGES & set(link.get("badges") or ()):
        return None
    return str(link["title"])


def check_item(answer: Answer, ctx: Mapping[str, Any], env: Env) -> dict[str, Any]:
    """The gates of an `ITEM` or an `UNPLACED`; the first failure raises `L5D.Held`. Returns the
    item's facts."""
    qid, title = str(answer.qid), answer.enwiki_title
    article = "" if title is None else L5D.article_check(title, env.titles, qid)
    entity = L5D.entity_page(env.library, qid, "qid")
    if title is None and (own := _own_article(entity)) is not None:
        raise L5D.Held(
            f"enwiki_title: the English article of {qid} is {own!r}: give it, or another item if that "
            "article is about something else"
        )
    record = claims_record(entity)
    points = [("P625", record["p625"])]
    if title is not None and env.titles[title]["lat"] is not None:
        points.append(("the article", env.titles[title]))
    proofs = [(what, common.metres(ctx, point)) for what, point in points if point is not None]
    placed = any(metres <= GATE_M for _, metres in proofs)
    seen = ", ".join(f"{what} {metres:.0f} m" for what, metres in proofs) or "no coordinates"
    if placed != (answer.verdict == ITEM):
        raise L5D.Held(
            f"qid: {qid} lies at the site's place ({seen}): an item about exactly this site is ITEM"
            if placed
            else f"qid: {qid} is not proven at the site's place ({seen}; the gate is {GATE_M:.0f} m): "
            "if it is about exactly this site the answer is UNPLACED, never NONE"
        )
    if placed:
        what, metres = min(proofs, key=lambda p: p[1])
        seen = f"{what} {metres:.0f} m"
    return {
        "label": record["en_label"],
        "note": f"{qid} ({record['en_label']!r}): {seen} from the stored point"
        if proofs
        else f"{qid} ({record['en_label']!r}): no coordinates",
        "article": article,
    }


def decide(answer: Answer, ctx: Mapping[str, Any], env: Env) -> Outcome:
    """Every machine check of one parsed answer; the first failure holds the site. Who else carries
    the item is no matter of the answer, which may be right and the other record the wrong one:
    `final_state` reads that from the export of the day."""
    counted, noted, reason = A.check_quotes(answer.quotes, ctx["site_id"], env.library)
    data: dict[str, Any] = {
        "verdict": answer.verdict,
        "qid": answer.qid,
        "enwiki_title": answer.enwiki_title,
        "source_url": answer.source_url,
        "stored_about": answer.stored_about,
        "why": answer.why,
        "quotes": noted,
        "facts": None,
    }
    if not counted:
        return Outcome(HELD, f"quotes: a quote does not count ({reason})", data)
    if answer.verdict != NONE:
        try:
            data["facts"] = check_item(answer, ctx, env)
        except L5D.Held as exc:
            return Outcome(HELD, str(exc), data)
    return Outcome(DECIDED, "", data)


def spec(stage: str) -> StageSpec:
    """A stage of the lane. The three ask one question: they differ in the role and the sites."""
    return StageSpec(
        lane=LANE,
        stage=stage,
        role={WEB: "web_verifier", CONFIRM: "adversarial", SETTLE: "adversarial"}[stage],
        render=render,
        parse=parse,
        decide=decide,
        cited=cited,
        titles=titles,
        per_batch=5,
        guidance=(
            "A wrong item is worse than none: it brings another place's facts and pictures to the "
            "site. A NONE after a real search is a full answer, but it deletes the links the record "
            "carries: an item that is about this site and cannot be placed is UNPLACED."
        ),
    )


# ------------------------------------------------------------------------------------ the agreement
def _named(decision: Mapping[str, Any]) -> tuple[str, str | None, str | None]:
    data = decision["data"]
    return data["verdict"], data["qid"], data["enwiki_title"]


def _decided(decision: Mapping[str, Any] | None) -> bool:
    return decision is not None and decision["status"] == DECIDED


def settled_by_review(
    web: Mapping[str, Mapping[str, Any]],
    asked: Mapping[str, Mapping[str, Any]],
    found: Mapping[str, Finding],
) -> dict[str, Finding]:
    """The sites one answer settles (D165: the review is the first check of a finding, the answer the
    second): the review named the stored item or article, the answer came after it and is decided, and
    either it gives the named link up, or the review only had doubts and it keeps the link. An answer
    that keeps a link the review calls wrong contradicts it: a second reader is asked."""
    out = {}
    for sid, finding in own_findings(found).items():
        first = web.get(sid)
        if first is None or not _decided(first) or not later(first["answered_at"], finding.at):
            continue
        kind, answer = PART_LINKS[str(finding.part)]
        if (asked[sid][kind] or [None])[0] != first["data"][answer] or finding.status == "unclear":
            out[sid] = finding
    return out


def confirm_questions(
    asked: Sequence[Question],
    web: Mapping[str, Mapping[str, Any]],
    settled: Collection[str] = (),
) -> list[Question]:
    """Every site with a decided first answer, on the context that answer was given on: nothing in it
    says that there is one. Without the sites one answer settles (`settled_by_review`)."""
    return [q for q in asked if _decided(web.get(q.site_id)) and q.site_id not in settled]


def settle_questions(
    asked: Sequence[Question],
    web: Mapping[str, Mapping[str, Any]],
    confirm: Mapping[str, Mapping[str, Any]],
) -> list[Question]:
    """The sites whose two decided answers name different things, asked the same question once more:
    a reader who was shown the two answers would not be a second independent one for either."""
    confirm = current(confirm, web)
    return [
        q
        for q in asked
        if _decided(web.get(q.site_id))
        and _decided(confirm.get(q.site_id))
        and _named(web[q.site_id]) != _named(confirm[q.site_id])
    ]


#: Where a site stands. Only `item` and `none` are written, and only where they change a link.
S_HELD, S_WAITING, S_DISPUTED = "held", "waiting", "disputed"
S_ITEM, S_NONE, S_UNPLACED, S_DUPLICATE = "item", "none", "unplaced", "duplicate"
SETTLED = (S_ITEM, S_NONE)
STATE_OF = {ITEM: S_ITEM, UNPLACED: S_UNPLACED, NONE: S_NONE}


def final_state(
    web: Mapping[str, Mapping[str, Any]],
    confirm: Mapping[str, Mapping[str, Any]],
    settle: Mapping[str, Mapping[str, Any]],
    exported: export.Export,
    settled: Mapping[str, Finding] | None = None,
    placed: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Where every asked site stands: `{site_id, state, reason, agreed, dissent, review, placed,
    answered_at}`. `placed`: the unplaced items the orchestrator placed by hand (`place`).
    `review` is the finding that makes one answer enough (`settled`, `settled_by_review`), used only
    while no second reader was asked; `agreed` then holds that one answer. Else `agreed`
    is the pair of decisions that name the same thing (`item`, `none`, `unplaced`, `duplicate`), else
    empty; `dissent` the third one where a pair needed three; `answered_at` the time of the last answer
    once every one is decided. `exported` says who carries an item now."""
    confirm = current(confirm, web)
    settle = current(settle, web, confirm)
    out = []
    for sid, first in sorted(web.items()):
        row: dict[str, Any] = {
            "site_id": sid, "state": S_WAITING, "reason": "", "agreed": [], "dissent": None,
            "review": None, "placed": None, "answered_at": None,
        }  # fmt: skip
        out.append(row)
        if settled and sid in settled and sid not in confirm:
            row["agreed"], row["review"] = [first], settled[sid]
            row["answered_at"], row["state"] = first["answered_at"], STATE_OF[_named(first)[0]]
            continue
        chain = [(WEB, first), (CONFIRM, confirm.get(sid))]
        if _decided(first) and _decided(confirm.get(sid)) and _named(first) != _named(confirm[sid]):
            chain.append((SETTLE, settle.get(sid)))
        for stage, decision in chain:
            if decision is None:
                row["reason"] = f"{stage} is not answered yet"
                break
            if decision["status"] != DECIDED:
                row["state"], row["reason"] = S_HELD, f"{stage}: {decision['reason']}"
                break
        else:
            *before, last = (d for _, d in chain if d is not None)
            row["answered_at"] = last["answered_at"]
            pair = [d for d in before if _named(d) == _named(last)]
            if not pair:
                row["state"], row["reason"] = S_DISPUTED, "three answers, no two the same"
                continue
            row["agreed"] = [pair[0], last]
            row["dissent"] = next((d for d in before if d is not pair[0]), None)
            row["state"] = STATE_OF[_named(last)[0]]
    by_hand = placed or {}
    for row in out:
        if row["state"] == S_UNPLACED and row["site_id"] in by_hand:
            place(row, by_hand[row["site_id"]])
    _mark_duplicates(out, exported)
    return out


def place(row: dict[str, Any], by_hand: Mapping[str, Any]) -> None:
    """An `UNPLACED` item becomes the site's `item` on the orchestrator's word, given on the answer's
    own quotes: `{site_id, item, source_url, why, by, at}`. It holds for the item it names only, and
    its `source_url` is a page the answer quotes about the site, or `None`."""
    data = [d["data"] for d in row["agreed"]]
    pages = {q["url"] for d in data for q in d["quotes"]}
    if {d["qid"] for d in data} != {by_hand["item"]}:
        raise ValueError(f"{row['site_id']}: placed as {by_hand['item']}, the answer names another")
    if by_hand["source_url"] is not None and by_hand["source_url"] not in pages:
        raise ValueError(
            f"{row['site_id']}: {by_hand['source_url']} is not a page the answer quotes"
        )
    row["agreed"] = [
        {**d, "data": {**d["data"], "source_url": by_hand["source_url"]}} for d in row["agreed"]
    ]
    row["state"], row["placed"] = S_ITEM, dict(by_hand)


def _mark_duplicates(rows: Sequence[dict[str, Any]], exported: export.Export) -> None:
    """An agreed item that another shown record carries, or was given by two answers of its own, is
    `duplicate`: D14 says whether the two are one site or which of them is wrong."""
    by_id = common.rows_by_id(exported.shown)
    owners: dict[str, dict[str, str]] = {
        qid: {h["site_id"]: h["name"] for h in held} for qid, held in holders_of(exported).items()
    }
    items = {r["site_id"]: r["agreed"][0]["data"]["qid"] for r in rows if r["state"] == S_ITEM}
    for sid, qid in items.items():
        if sid in by_id:
            owners.setdefault(qid, {})[sid] = by_id[sid]["name"]
    for row in rows:
        qid = items.get(row["site_id"])
        others = {s: n for s, n in owners.get(str(qid), {}).items() if s != row["site_id"]}
        if others:
            row["state"] = S_DUPLICATE
            row["reason"] = f"{qid} is the item of " + ", ".join(
                f"{name} ({sid})" for sid, name in sorted(others.items())
            )
