"""The missing and the wrong links: which Wikidata item and English article is this very site?

Campaign of 2026-12-21. 359 shown sites carry no Wikidata item and no English Wikipedia article, the
duplicate question (D14) found 22 links wrong, and some records carry the article of a kind of thing
("Theatre", "Iron Age"). The re-target lane (`retarget.py`, D13) asks which place a record designates;
this lane asks a record whose place is not in doubt for its links only.

**Population** (`population`): the sites without an item; the `wrong_id` rows of `DUP_DECISIONS.jsonl`;
the sites whose article is one of `GENERIC_TITLES`; and the sites the site review flagged
(`--flagged FILE`, one id per line).

**Leads** (`collect_candidates`, one process, serial): the item behind the record's own Wikipedia page
in another language, the Wikidata items within 1 km of the point, the hits for its name. They are
stored once in `ids/CANDIDATES.jsonl`, stand in the question, and are never an answer.

**Three stages**, all with one answer shape - `ITEM` (with the English title, or without one when the
item has no English article) or `NONE`, each with quotes:

* `ids-web` (role `web_verifier`) asks every site;
* `ids-confirm` (role `adversarial`) asks the **same question** again for every decided first answer,
  `NONE` too. It is not told that there is a first answer, so the two are independent;
* `ids-settle` (role `adversarial`) asks only where the two differ, and is shown both.

An answer stands when two of them name the same item, or say `NONE` (`final_state`). The machine's
gates are L5's: every quote found, the item no redirect, the title exactly the item's own article, and
the item (or its article) within 1 km of the stored point. An item another shown record carries is
not written: the two records are one site or one of them is wrong, which D14 decides.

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
from typing import Any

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
from identity.prompts import (  # noqa: E402
    cache_entries,
    cache_section,
    earlier_section,
    wiki_cache_dir,
)
from identity.retarget import (  # noqa: E402
    ENTITY_DATA,
    ENWIKI,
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
ITEM, NONE = "ITEM", "NONE"
VERDICTS = (ITEM, NONE)
ANSWER_KEYS = frozenset(
    {"site_id", "verdict", "qid", "enwiki_title", "source_url", "why", "quotes"}
)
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
    flagged: Collection[str] = (),
) -> dict[str, list[str]]:
    """`site -> why it is asked`, in site order. A flagged id that is no shown site is refused; a
    `wrong_id` site that left the map since is gone from the export and from this list."""
    by_id = common.rows_by_id(exported.shown)
    unknown = sorted(set(flagged) - set(by_id))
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
    for sid in flagged:
        why.setdefault(sid, []).append(
            "a review of the whole record found its identity wrong or unclear"
        )
    return dict(sorted(why.items()))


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


def collect_candidates(
    path: Path,
    net: Fetcher,
    rows: Sequence[Mapping[str, Any]],
    *,
    now: Callable[[], str] = now_utc,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, int]:
    """Read the leads of every site not yet in `path` and append them, one line per site as it is
    read: an interrupted run goes on where it stopped."""
    known = {r["site_id"] for r in common.read_jsonl(path)} if path.exists() else set()
    todo = [r for r in rows if r["id"] not in known]
    path.parent.mkdir(parents=True, exist_ok=True)
    empty = 0
    for row in todo:
        leads = read_leads(net, row, sleep=sleep)
        empty += not leads
        line = {"site_id": row["id"], "read_at": now(), "candidates": leads}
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
    run: Path, flagged: Collection[str]
) -> tuple[export.Export, dict[str, list[str]]]:
    exported = export.load_export(run / common.EXPORT_FILE)
    decisions = common.read_jsonl(run / "DUP_DECISIONS.jsonl")
    return exported, population(exported, decisions, flagged)


def web_questions(
    run: Path, *, root: Path | None = None, flagged: Collection[str] = ()
) -> list[Question]:
    """One question per site of the population, from the discovery's files and the stored leads."""
    exported, why = load_population(run, flagged)
    path = run / LANE / CANDIDATES_FILE
    if not path.exists():
        raise common.IdentityError(
            f"{path} does not exist: run `--lane ids candidates` first (the leads each question shows)"
        )
    leads = {r["site_id"]: r["candidates"] for r in common.read_jsonl(path)}
    missing = sorted(set(why) - set(leads))
    if missing:
        raise common.IdentityError(
            f"{len(missing)} site(s) have no leads in {path}: run `--lane ids candidates` again with "
            f"the same --flagged: {missing[:3]}"
        )
    by_id = common.rows_by_id(exported.shown)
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
{cache}{earlier}{answers}
THE QUESTION. Decide ONE verdict:
  ITEM  a Wikidata item is about exactly this site. Give its id as "qid". Give the exact title of its \
English Wikipedia article as "enwiki_title", or null when the item has no English article. The \
record's current item or article may be the right one: then give that.
  NONE  no Wikidata item is about exactly this site.

THE RULES
1. Exactly this site: not the town, region, park or larger complex it lies in, not a part of it, not \
a kind of thing ("Taula", "Theatre"), a period or a people, not a namesake elsewhere. An article that \
gives the site a section is not its article.
2. Search before you say NONE: Wikidata for the names above, their spellings in the local language and \
script and the ancient name; the Wikipedia of the country's language; the leads. "why" then names what \
you searched and the nearest thing you found.
3. qid: quote https://www.wikidata.org/wiki/Special:EntityData/<QID>.json verbatim (for example the \
label or the description). The machine reads its coordinates, or its article's: they must lie within \
1 km of the point above. An item without any coordinates cannot be used: answer NONE and name it in \
"why".
4. enwiki_title: an article, not a redirect and not a disambiguation page, whose Wikidata item is the \
qid you give. Cite https://en.wikipedia.org/wiki/<Title> and quote a sentence that names the site.
5. source_url: only when the record's source_url is an English Wikipedia article about something else \
and there is no English article to give: the URL of another page about exactly this site (a museum, an \
excavation, a heritage register, a paper, a Wikipedia in another language), quoted as well. Otherwise \
null.
6. Every verdict carries quotes: verbatim text (whitespace may differ) of a page you cite by its URL. \
A NONE quotes at least one page other than Wikidata that describes this very site, so that it is on \
record which place was searched for. The machine fetches every cited URL and does not count a verdict \
whose quote it cannot find there; at least one quote is a phrase, not the bare name. Never cite ancientnerds.com.

ANSWER with only this JSON object:
{{
 "site_id": "{site_id}",
 "verdict": "ITEM | NONE",
 "qid": null,
 "enwiki_title": null,
 "source_url": null,
 "why": "one to three sentences",
 "quotes": [{{"url": "https://...", "quote": "..."}}]
}}
"""

SETTLE_NOTE = """
TWO READERS ANSWERED THIS QUESTION INDEPENDENTLY AND DIFFER. Neither is settled, and both may be \
wrong. Read their pages and your own, and give your own answer to the question below.
{lines}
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


def _answer_lines(answers: Sequence[Mapping[str, Any]]) -> str:
    out = []
    for i, a in enumerate(answers, start=1):
        what = a["verdict"]
        if a["verdict"] == ITEM:
            what += f" {a['qid']}, article {a['enwiki_title'] or 'none'}"
        out.append(f"  READER {i}: {what}\n    {a['why']}")
        out += [f'    quote: "{q["quote"]}" - {q["url"]}' for q in a["quotes"]]
    return "\n".join(out)


def render(ctx: Mapping[str, Any], earlier: str | None = None) -> str:
    """The exact question for one record. Pure: the stored context and, for a re-ask, why the
    earlier answer was held. The settling question's context also holds the two `answers`."""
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
        answers=(
            SETTLE_NOTE.format(lines=_answer_lines(ctx["answers"])) if "answers" in ctx else ""
        ),
    )


# ------------------------------------------------------------------------------------ the answer
@dataclass(frozen=True)
class Answer:
    site_id: str
    verdict: str
    qid: str | None
    enwiki_title: str | None
    source_url: str | None
    why: str
    quotes: tuple[dict[str, str], ...]


def _parse_source(value: Any, title: str | None, quotes: Sequence[Mapping[str, str]]) -> str | None:
    if value is None:
        return None
    url = A.text_of(value, "source_url", max_chars=1000)
    problem = url_problem(url)
    if problem is not None:
        raise AnswerError(f"source_url: {problem}")
    if url.startswith(ENWIKI) and enwiki_title_from_url(url) != title:
        raise AnswerError("source_url: an English Wikipedia URL names the article given as its own")
    if re.match(r"https?://(www\.)?wikidata\.org/", url):
        raise AnswerError("source_url: a Wikidata page is no page about the site")
    if not A.cites(quotes, url):
        raise AnswerError("source_url: a quote cites the page given")
    return url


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
        if all("wikidata.org/" in q["url"] for q in quotes):
            raise AnswerError("a NONE quotes a page other than Wikidata that describes the site")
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
            if not any(enwiki_title_from_url(q["url"]) == title for q in quotes):
                raise AnswerError(f"enwiki_title: a quote cites {article_url(title)}")
    source = _parse_source(data["source_url"], title, quotes)
    A.needs_a_phrase(quotes)
    return Answer(ctx["site_id"], verdict, qid, title, source, why, quotes)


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
    """The gates of an `ITEM`; the first failure raises `L5D.Held`. Returns the item's facts."""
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
    placed = [p for p in proofs if p[1] <= GATE_M]
    if not placed:
        seen = ", ".join(f"{what} {m:.0f} m" for what, m in proofs) or "no coordinates"
        raise L5D.Held(
            f"qid: {qid} is not proven at the site's place ({seen}; the gate is {GATE_M:.0f} m)"
        )
    what, metres = min(placed, key=lambda p: p[1])
    return {
        "label": record["en_label"],
        "note": f"{qid} ({record['en_label']!r}): {what} {metres:.0f} m from the stored point",
        "article": article,
    }


def decide(
    answer: Answer,
    ctx: Mapping[str, Any],
    env: Env,
    holders: Mapping[str, Sequence[Mapping[str, Any]]],
) -> Outcome:
    """Every machine check of one parsed answer; the first failure holds the site. Who else carries
    the item is recorded, not held: the answer may be right and the other record the wrong one."""
    counted, noted, reason = A.check_quotes(answer.quotes, ctx["site_id"], env.library)
    data: dict[str, Any] = {
        "verdict": answer.verdict,
        "qid": answer.qid,
        "enwiki_title": answer.enwiki_title,
        "source_url": answer.source_url,
        "why": answer.why,
        "quotes": noted,
        "facts": None,
        "carried_by": [
            {"site_id": h["site_id"], "name": h["name"]}
            for h in holders.get(str(answer.qid), [])
            if h["site_id"] != ctx["site_id"]
        ],
    }
    if not counted:
        return Outcome(HELD, f"quotes: a quote does not count ({reason})", data)
    if answer.verdict == ITEM:
        try:
            data["facts"] = check_item(answer, ctx, env)
        except L5D.Held as exc:
            return Outcome(HELD, str(exc), data)
    return Outcome(DECIDED, "", data)


def spec(stage: str, holders: Mapping[str, Sequence[Mapping[str, Any]]]) -> StageSpec:
    """A stage of the lane; `holders` is who carries each item now (`retarget.holders_of`). The
    three ask one question: they differ in the role, the sites and what `SETTLE` is shown."""
    return StageSpec(
        lane=LANE,
        stage=stage,
        role={WEB: "web_verifier", CONFIRM: "adversarial", SETTLE: "adversarial"}[stage],
        render=render,
        parse=parse,
        decide=lambda a, c, e: decide(a, c, e, holders),
        cited=cited,
        titles=titles,
        per_batch=5,
        guidance=(
            "A wrong item is worse than none: it brings another place's facts and pictures to the "
            "site. A NONE after a real search is a full answer."
        ),
    )


# ------------------------------------------------------------------------------------ the agreement
def _named(decision: Mapping[str, Any]) -> tuple[str, str | None]:
    return decision["data"]["verdict"], decision["data"]["qid"]


def _decided(decision: Mapping[str, Any] | None) -> bool:
    return decision is not None and decision["status"] == DECIDED


def confirm_questions(
    asked: Sequence[Question], web: Mapping[str, Mapping[str, Any]]
) -> list[Question]:
    """Every site with a decided first answer, on the context that answer was given on: nothing in it
    says that there is one."""
    return [q for q in asked if _decided(web.get(q.site_id))]


def settle_questions(
    asked: Sequence[Question],
    web: Mapping[str, Mapping[str, Any]],
    confirm: Mapping[str, Mapping[str, Any]],
) -> list[Question]:
    """The sites whose two decided answers name different things, with both answers."""
    out = []
    for q in asked:
        first, second = web.get(q.site_id), confirm.get(q.site_id)
        if not _decided(first) or not _decided(second) or _named(first) == _named(second):
            continue
        shown = [
            {
                **{k: d["data"][k] for k in ("verdict", "qid", "enwiki_title", "why")},
                "quotes": [{"url": x["url"], "quote": x["quote"]} for x in d["data"]["quotes"]],
            }
            for d in (first, second)
        ]
        out.append(Question(q.site_id, {**q.context, "answers": shown}))
    return out


#: Where a site stands. Only `item` and `none` are written, and only where they change a link.
S_HELD, S_WAITING, S_DISPUTED = "held", "waiting", "disputed"
S_ITEM, S_NONE, S_DUPLICATE = "item", "none", "duplicate"


def final_state(
    web: Mapping[str, Mapping[str, Any]],
    confirm: Mapping[str, Mapping[str, Any]],
    settle: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Where every asked site stands: `{site_id, state, reason, agreed}`; `agreed` is the pair of
    decisions that name the same thing (`item`, `none`, `duplicate`), else empty."""
    out = []
    for sid, first in sorted(web.items()):
        agreed: list[Mapping[str, Any]] = []
        state, reason = S_WAITING, ""
        chain = [("ids-web", first), ("ids-confirm", confirm.get(sid))]
        if _decided(first) and _decided(confirm.get(sid)) and _named(first) != _named(confirm[sid]):
            chain.append(("ids-settle", settle.get(sid)))
        for stage, decision in chain:
            if decision is None:
                state, reason = S_WAITING, f"{stage} is not answered yet"
                break
            if decision["status"] != DECIDED:
                state, reason = S_HELD, f"{stage}: {decision['reason']}"
                break
        else:
            last = chain[-1][1]
            agreed = [d for _, d in chain[:-1] if _named(d) == _named(last)][:1]
            if not agreed:
                state, reason = S_DISPUTED, "three answers, no two the same"
            else:
                agreed.append(last)
                carried = agreed[0]["data"]["carried_by"]
                state = S_NONE if _named(last)[0] == NONE else S_ITEM
                if carried:
                    state = S_DUPLICATE
                    reason = f"{_named(last)[1]} is the item of " + ", ".join(
                        f"{h['name']} ({h['site_id']})" for h in carried
                    )
        out.append({"site_id": sid, "state": state, "reason": reason, "agreed": agreed})
    return out
