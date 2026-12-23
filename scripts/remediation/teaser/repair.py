"""Lane WB, contract repair-v1: a live card with one bad claim is repaired, not written anew (D165).

The site review (`site_review/run.py`) read every live card claim by claim against its sources. Most
cards it objects to have one claim no source states; the others it found right. The shorts-v1 chain
writes such a card from nothing and looks up every claim on the web again. This contract keeps what the
review confirmed, replaces the rest from facts on record, and has two further agents read the result.
Owner decision D165 (2026-12-22): the review is the first check of a finding, the repair the second.

    repair  (card_writer)        the card without the claims the review objects to, each claim with the
                                 facts it rests on
    check   (card_fact_checker)  a fresh agent: does every claim follow from the facts it names, and
                                 from nothing else? One seeded-defect card per batch (`canary`); a batch
                                 that passes it is void
    verify  (card_web_verifier)  another fresh agent: do the source passages prove every claim, and does
                                 any of them say otherwise?

The facts of a site (`facts_of`), all from disk and from one read-only read of production
(`site_review/run.py snapshot`, in the run directory):

* `S1`, `S2`, ... - the live description's sentences (`contract.description_sentences`), without the
  ones the review called wrong or unclear while the description is the one it read;
* `W1`, `W2`, ... - passages of the site's sources, copied by code: the quotes the review gives for its
  findings, the quotes the accepted sentence check has on record, and the sentences of the cached
  articles nearest to the card's claims. Each has its page's address.

A site whose identity, duplicate or scope is open is not asked (its text may be about another place),
nor one without a description, nor a version-3 card (it goes the shorts-v1 way). A card that fails the
check or the verification gets one more round with the reason; then the live card stays (D5).

`outcomes` writes `OUTCOMES.jsonl` in the shape `mechanical/teaser.py plan` reads: the write, its undo and
its acceptance are lane WB's (`docs/procedures/CARD_DESCRIPTIONS.md` 5.4). The provenance is version 2.
The review's finding is the failed verification of its scheme, the repair the rewrite after it, so the
stages it names are `check-v` and `verify2`; a card for a site that had none rests on the description
alone and names `check` and `verify`.

    $PY scripts/remediation/site_review/run.py snapshot --run R
    $PY scripts/remediation/teaser/repair.py select  --run R --points POINTS.jsonl [--hold FILE ...]
    $PY ... export  --run R --stage repair|check|verify [--batch-size 30]
    $PY ... brief   --run R --batch-id B
    $PY ... record  --run R --batch-id B --answered-by A --model M --file F
    $PY ... import  --run R --stage S        # complete batches only; a void batch is named
    $PY ... outcomes --run R
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import uuid
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve()
for _root in (str(_HERE.parents[3]), str(_HERE.parents[1])):
    if _root not in sys.path:
        sys.path.insert(0, _root)

import opus_handoff as OH  # noqa: E402
import roles as RO  # noqa: E402
from identity import common  # noqa: E402
from identity.wiki import WikiIndex, article_url  # noqa: E402
from opus_audit import quotes as Q  # noqa: E402
from phase4 import model4 as M  # noqa: E402
from phase4 import verify4 as V  # noqa: E402
from phase4 import wc4 as W4  # noqa: E402
from run_files import now, write_json  # noqa: E402
from site_review import packet as P  # noqa: E402
from site_review import questions as QU  # noqa: E402
from site_review import run as SR  # noqa: E402

from pipeline.lyra.text_sentences import split_sentences  # noqa: E402
from pipeline.utils import card_provenance as CP  # noqa: E402
from teaser import contract as C  # noqa: E402
from teaser import shorts_v1 as SV  # noqa: E402

CONTRACT = "repair-v1"
REPAIR, CHECK, VERIFY = "repair", "check", "verify"
STAGES = (REPAIR, CHECK, VERIFY)
STAGE_ROLE = {REPAIR: "card_writer", CHECK: "card_fact_checker", VERIFY: "card_web_verifier"}
#: One repair and, where it failed, one more with the reason.
ROUNDS = 2
BATCH_SIZE = 30
MIN_CHARS, MAX_CHARS = 110, 190
MAX_PASSAGES, PASSAGE_CHARS = 12, 420
LEAD_PASSAGES = 3
SITES, ORDER = "SITES.jsonl", "ORDER.jsonl"
HANDOFF_SUBDIR = Path("output") / "remediation" / "handoff"
MARK = "\n\n===== THE SITES =====\n"
PASS, FAIL = "PASS", "FAIL"
SUPPORTED, CONTRADICTED, UNPROVEN = "SUPPORTED", "CONTRADICTED", "UNPROVEN"
#: The seeded defects a named card can carry (`shorts_v1.DEFECT_KINDS` without the name rule's).
CANARY_KINDS = ("superlative", "period", "unknown", "hedge")
#: The points of these aspects keep a site out: what its text is about is not settled.
BLOCKING = frozenset({"identity", "duplicate", "scope"})


class RepairError(ValueError):
    """The run directory or the request is not one this command can work on."""


class AnswerRefused(ValueError):
    """An answer that breaks the shape or the contract; every problem is named."""

    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = list(problems)


# ------------------------------------------------------------------------------------ the facts
_TOKEN = re.compile(r"[^\W_]+")
_STOP = frozenset(
    """a an the and or but of in on at by to from for with into onto over under as is are was were be
    been has have had it its this that these those which who whose where when while one two site
    ancient""".split()
)


def tokens(text: str) -> frozenset[str]:
    return frozenset(
        word
        for word in _TOKEN.findall(text.casefold())
        if word not in _STOP and (len(word) > 2 or word.isdigit())
    )


def nearness(claim: frozenset[str], passage: frozenset[str]) -> float:
    """How much of the claim's words the passage has; a number counts three times."""
    if not claim:
        return 0.0

    def weight(word: str) -> int:
        return 3 if word[0].isdigit() else 1

    return sum(weight(w) for w in claim & passage) / sum(weight(w) for w in claim)


@dataclass(frozen=True)
class Passage:
    url: str
    text: str


def article_passages(text: str, url: str) -> list[Passage]:
    """The sentences of an article that can be quoted whole, in its order."""
    out = []
    for line in P.body(text).split("\n"):
        if line.startswith("== "):
            continue
        for sentence in split_sentences(line.strip()):
            clean = Q.normalise(sentence)
            if 30 <= len(clean) <= PASSAGE_CHARS:
                out.append(Passage(url, clean))
    return out


def flagged_sentences(
    row: Mapping[str, Any], review: Mapping[str, Any] | None
) -> dict[str, Mapping[str, Any]]:
    """Live sentence (its exact words) -> the review's finding on it; empty for a text the review
    did not read."""
    if review is None or not row["description"]:
        return {}
    if review["description_sha256"] != P.sha(row["description"]):
        return {}
    found = review["aspects"].get("description") or {}
    return {
        s["text"]: s for s in found.get("sentences", []) if s["status"] != QU.OK and s.get("text")
    }


def usable_sentences(
    row: Mapping[str, Any], review: Mapping[str, Any] | None
) -> tuple[C.Sentence, ...]:
    """The description's sentences a card may rest on, with their ids. Where the two splitters cut
    differently, a sentence that shares its words with a flagged one is left out."""
    flagged = [Q.normalise(text) for text in flagged_sentences(row, review)]
    out = []
    for sentence in C.description_sentences(row["description"]):
        text = Q.normalise(sentence.text)
        if not any(text in bad or bad in text for bad in flagged):
            out.append(sentence)
    return tuple(out)


def card_claims(row: Mapping[str, Any], review: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """The review's claims of the live card; none for a card it did not read."""
    if review is None or not row["card"] or review["card"] != row["card"]:
        return []
    found = review["aspects"].get("card") or {}
    return [dict(claim) for claim in found.get("claims", [])]


def on_record(row: Mapping[str, Any], evidence: P.Evidence) -> list[Passage]:
    """The quotes the live text's own accepted sentence check has, with their pages."""
    record = row["description_check"]
    if record is None or record["desc_sha256"] != P.sha(row["description"]):
        return []
    found = evidence.quotes(row, W4.checked_sentences(row["description"]))
    return [Passage(q["url"], Q.normalise(q["quote"])) for quotes in found for q in quotes]


def passages_of(
    row: Mapping[str, Any],
    claims: Sequence[Mapping[str, Any]],
    recorded: Sequence[Passage],
    articles: Sequence[Sequence[Passage]],
    quoted: Iterable[Passage],
) -> list[Passage]:
    """The source passages a site's packet shows, the review's own quotes first, then for every claim
    it found right the nearest passages, then the first sentences of each article and what the
    sentence check has on record, at most `MAX_PASSAGES`."""
    pool = [*recorded, *(passage for article in articles for passage in article)]
    words = [(passage, tokens(passage.text)) for passage in pool]
    chosen: list[Passage] = list(quoted)
    for claim in claims:
        if claim["status"] != QU.OK:
            continue
        wanted = tokens(claim["claim"])
        ranked = sorted(words, key=lambda item: -nearness(wanted, item[1]))[:2]
        chosen += [passage for passage, have in ranked if nearness(wanted, have) >= 0.34]
    for article in articles[:2]:
        chosen += article[:LEAD_PASSAGES]
    chosen += recorded
    described = Q.normalise(row["description"])
    out: dict[str, Passage] = {}
    for passage in chosen:
        text = passage.text[:PASSAGE_CHARS]
        if text not in described and text not in out:
            out[text] = Passage(passage.url, text)
    return list(out.values())[:MAX_PASSAGES]


def review_quotes(
    claims: Sequence[Mapping[str, Any]], pages: Mapping[str, str]
) -> tuple[list[Passage], dict[str, str]]:
    """The quotes of the card's findings that stand on a source page, and per finding's claim the
    quote's text. A quote from the record itself (its fields, its neighbours) is no source. A finding
    of the second look names the page its quote was found on (`url`): that is its source."""
    out: list[Passage] = []
    said: dict[str, str] = {}
    for claim in claims:
        quote = Q.normalise(str(claim.get("quote") or ""))
        if claim["status"] == QU.OK or not quote:
            continue
        said[claim["claim"]] = quote
        if claim.get("url"):
            out.append(Passage(claim["url"], quote))
            continue
        for url, text in pages.items():
            if quote in text and len(quote) >= 20:
                out.append(Passage(url, quote))
                break
    return out, said


def facts_of(
    row: Mapping[str, Any],
    review: Mapping[str, Any] | None,
    evidence: P.Evidence,
    wiki: WikiIndex,
) -> dict[str, Any]:
    """One site of the run: the live card, the review's claims, and the numbered facts."""
    claims = card_claims(row, review)
    recorded = on_record(row, evidence)
    articles: list[list[Passage]] = []
    pages: dict[str, str] = {}
    for page in P.site_articles(row, wiki):
        url = article_url(page.lang, page.resolved_title or page.title)
        text = page.text()
        pages[url] = Q.normalise(text)
        articles.append(article_passages(text, url))
    for passage in recorded:
        pages[passage.url] = f"{pages.get(passage.url, '')}\n{passage.text}"
    quoted, said = review_quotes(claims, pages)
    found = passages_of(row, claims, recorded, articles, quoted)
    return {
        "site_id": row["site_id"],
        "name": row["name"],
        "country": row["country"],
        "site_type": row["site_type"],
        "band": row["band"],
        "description": row["description"],
        "card": row["card"] or None,
        "card_run": None if row["card_provenance"] is None else row["card_provenance"]["run"],
        "claims": [{**claim, "quote": said.get(claim["claim"])} for claim in claims],
        "sentences": [{"id": s.id, "text": s.text} for s in usable_sentences(row, review)],
        "web": [
            {"id": f"W{n}", "url": p.url, "quote": p.text} for n, p in enumerate(found, start=1)
        ],
    }


def basis_of(site: Mapping[str, Any]) -> C.Basis:
    return C.Basis(
        site_id=site["site_id"],
        name=site["name"],
        country=site["country"] or "",
        description=site["description"],
        sentences=tuple(C.Sentence(s["id"], s["text"]) for s in site["sentences"]),
        forms=(site["name"],),
        web=tuple(C.WebFact(w["id"], w["url"], w["quote"]) for w in site["web"]),
    )


# ------------------------------------------------------------------------------------ the questions
RULES = {
    REPAIR: f"""\
You repair the short map cards of the Ancient Nerds map of ancient sites. Each site below has its live \
card, what a reviewer who read the sources found about each claim of it, and the facts on record: S lines \
are sentences of the site's published description, W lines are passages copied from the named page.

THE REPAIR
- Leave out or correct every claim marked WRONG or UNCLEAR. Keep the claims marked ok, in their words where \
the sentence still reads well. Fill what falls away with a concrete fact of the S or W lines: a find, a \
number, a builder, an event, what makes this place unlike others. Where no card is live, write one from the S \
lines alone.
- The card says nothing the facts do not say. No fact of your own, no ranking ("oldest", "only", "largest", \
"one of the") that no line states, no conclusion of your own, no praise. A doubt or a range in the fact stays \
in the card ("probably", "circa", "one of"). A word like "still" or "today" only when a line says so.
- One or two plain sentences, {MIN_CHARS} to {MAX_CHARS} characters, understandable without anything else. It \
tells what is remarkable, so a reader wants to know more. No question, no "you", no exclamation mark, no \
brackets, no "Home to", no address. Write "circa", not "c.". Numbers in the figures the facts use.
- Then split your card into its claims: verbatim pieces of the card that together cover it (only small words \
such as "it is" or "and the" may stay outside), each with the ids of the lines that state it.
- When the facts carry no card of {MIN_CHARS} characters, answer "card": null with the reason.

ANSWER with one JSON list, one object per site, nothing else:
[{{"site_id": "0a1b...", "card": "Two banks ring the hill, and ...", "claims": [{{"claim": "Two banks ring the \
hill", "support": ["S2"]}}, {{"claim": "...", "support": ["S1", "W3"]}}]}},
 {{"site_id": "0c2d...", "card": null, "reason": "..."}}]""",
    CHECK: """\
You check short map cards of the Ancient Nerds map of ancient sites that another agent wrote. Each site below \
has a card, its claims with the lines each one names as its support, and all facts on record: S lines are \
sentences of the published description, W lines are passages copied from the named page.

THE CHECK
- For every claim: do the lines it names state it, fully? FAIL a card with a claim that says more than its \
lines: another number, date, place, person or order of events; a doubt, a range or an "about" that is gone; \
"the" or "all" for "some"; a ranking no line states; a present state no line states; a cause or a conclusion \
the lines do not draw; two facts joined so that they say something new.
- Read the whole card too: FAIL what no claim covers, what leaves a false impression, what contradicts \
another line, and a sentence that does not make sense on its own.
- Judge only from the lines, nothing from memory, no web. Wording, style and length are not judged. A plain \
rewording of a line passes.
- Some cards of the batch are right, some are not. A wrong card you pass goes live; a right card you fail costs \
a repair.

ANSWER with one JSON list, one object per site, nothing else:
[{"site_id": "0a1b...", "verdict": "PASS"},
 {"site_id": "0c2d...", "verdict": "FAIL", "problems": ["the claim '...' says ..., S2 only says ..."]}]""",
    VERIFY: """\
You are the last reader of short map cards of the Ancient Nerds map of ancient sites before they go live. Each \
site below has a card, its numbered claims, and source passages: P lines are copied word for word from the page \
named behind them, or are a sentence of the published description that was checked against its page before \
("description").

THE VERIFICATION
- For every claim, in its order: SUPPORTED when a passage proves it, with the ids of the passages; \
CONTRADICTED when a passage says otherwise, also when another passage supports it; UNPROVEN when no passage \
decides it. Read every claim against ALL passages of its site, not only against the fitting one: look for \
another date, number, builder, use or place, and for a doubt the card leaves out.
- Judge from the passages, not from memory. If you know that a claim is wrong or outdated, answer CONTRADICTED \
only when a passage shows it, else UNPROVEN, with what you know in the note.
- Only where a claim that matters hangs on one passage you find unclear, read its page round the passage, all of \
the batch in one call: ./.venv/Scripts/python.exe -X utf8 scripts/remediation/web_store.py batch <<'E' with one \
line per page (--url '<url>' --find '<words>' --max 1200), then E. No web search.

ANSWER with one JSON list, one object per site, one entry per claim in the order of the claims, nothing else; \
a claim that is not SUPPORTED carries a note:
[{"site_id": "0a1b...", "claims": [["SUPPORTED", ["P1"]], ["SUPPORTED", ["P2", "P4"]], ["UNPROVEN", [], \
"no passage gives a builder"]]}]""",
}


def head_lines(number: int, label: str, site: Mapping[str, Any]) -> list[str]:
    facts = [site["country"], site["site_type"], site["band"]]
    return [
        f"===== {number} | site_id {label} =====",
        f"{site['name']} ({'; '.join(str(f) for f in facts if f)})",
    ]


def fact_lines(site: Mapping[str, Any]) -> list[str]:
    return [
        *(f"{s['id']}: {s['text']}" for s in site["sentences"]),
        *(f"{w['id']}: {w['quote']} ({w['url']})" for w in site["web"]),
    ]


_SAID = {QU.OK: "ok", QU.WRONG: "WRONG", QU.UNCLEAR: "UNCLEAR"}


def repair_packet(number: int, site: Mapping[str, Any], earlier: Mapping[str, Any] | None) -> str:
    lines = [*head_lines(number, site["site_id"], site), f"LIVE CARD: {site['card'] or '(none)'}"]
    for claim in site["claims"]:
        line = f'  {_SAID[claim["status"]]}: "{claim["claim"]}"'
        if claim["status"] != QU.OK:
            line += f" - {claim['detail']}"
            if claim["quote"]:
                line += f' The source: "{claim["quote"]}"'
        lines.append(line)
    if earlier is not None:
        lines += [f"AN EARLIER REPAIR FAILED: {earlier['card']}", f"  because: {earlier['why']}"]
    return "\n".join([*lines, *fact_lines(site)])


def check_packet(
    number: int, label: str, site: Mapping[str, Any], card: str, claims: Sequence[Mapping[str, Any]]
) -> str:
    lines = [*head_lines(number, label, site), f"CARD: {card}"]
    lines += [f'  "{c["claim"]}" <- {", ".join(c["support"])}' for c in claims]
    return "\n".join([*lines, *fact_lines(site)])


def proof_passages(site: Mapping[str, Any]) -> list[Passage]:
    """What the verifier reads: the source passages, then the description's sentences."""
    return [
        *(Passage(w["url"], w["quote"]) for w in site["web"]),
        *(Passage("description", s["text"]) for s in site["sentences"]),
    ]


def verify_packet(number: int, site: Mapping[str, Any], repaired: Mapping[str, Any]) -> str:
    lines = [*head_lines(number, site["site_id"], site), f"CARD: {repaired['card']}"]
    lines += [f'  {n}. "{c["claim"]}"' for n, c in enumerate(repaired["claims"], start=1)]
    lines += [f"P{n}: {p.text} ({p.url})" for n, p in enumerate(proof_passages(site), start=1)]
    return "\n".join(lines)


# ------------------------------------------------------------------------------------ the answers
def _fit(_name: str, card: str) -> V.CardFit:
    """The font check of the card alone: a repaired card is shown under its site's name."""
    return V.card_fit("", card)


def check_repair(
    answer: Mapping[str, Any], site: Mapping[str, Any], *, fit: C.Fit = _fit
) -> dict[str, Any]:
    """The repair of one site, checked: its shape, the mechanical contract, claims that cover the card
    and rest on facts of the site, and no claim the review called wrong, word for word."""
    if set(answer) == {"site_id", "card", "reason"} and answer["card"] is None:
        if not str(answer["reason"]).strip():
            raise AnswerRefused(["a site without a card needs a reason"])
        return {"card": None, "reason": str(answer["reason"]).strip(), "claims": []}
    if set(answer) != {"site_id", "card", "claims"} or not isinstance(answer["card"], str):
        raise AnswerRefused(["needs exactly site_id, card and claims, or card null and reason"])
    card, claims = answer["card"], answer["claims"]
    basis = basis_of(site)
    problems = [
        problem
        for problem in C.problems(card, basis, fit=fit)
        if not problem.startswith(("length:", "name:", "questions:", "question:"))
    ]
    if not MIN_CHARS <= len(card) <= MAX_CHARS:
        problems.append(f"length: {len(card)} characters; a card is {MIN_CHARS}-{MAX_CHARS}")
    if "?" in card:
        problems.append("a card asks no question")
    if card == site["card"]:
        problems.append("the card is the live one, unchanged")
    plain = Q.normalise(card)
    for claim in site["claims"]:
        if claim["status"] == QU.WRONG and Q.normalise(claim["claim"]) in plain:
            problems.append(f"the card repeats a claim the review found wrong: {claim['claim']!r}")
    if not isinstance(claims, list) or not claims:
        raise AnswerRefused([*problems, "claims is not a non-empty list"])
    allowed = basis.sentence_ids if site["card"] else basis.described_ids
    read = []
    for claim in claims:
        if not isinstance(claim, dict) or set(claim) != {"claim", "support"}:
            problems.append(f"{claim!r} is not a claim with its support")
            continue
        text, support = str(claim["claim"]), claim["support"]
        if text not in card:
            problems.append(f"the claim {text[:80]!r} is not in the card word for word")
        if not isinstance(support, list) or not support or not set(support) <= allowed:
            problems.append(f"{text[:60]!r}: support {support!r} is not a list of ids of this site")
        read.append(text)
    problems += [f"no claim covers {gap[:80]!r}" for gap in QU._uncovered(card, read)]
    if problems:
        raise AnswerRefused(problems)
    return {"card": card, "claims": [dict(claim) for claim in claims], "reason": None}


def check_check(answer: Mapping[str, Any]) -> dict[str, Any]:
    if answer.get("verdict") == PASS and set(answer) == {"site_id", "verdict"}:
        return {"verdict": PASS, "problems": []}
    problems = answer.get("problems")
    if (
        answer.get("verdict") != FAIL
        or set(answer) != {"site_id", "verdict", "problems"}
        or not isinstance(problems, list)
        or not problems
        or not all(isinstance(p, str) and p.strip() for p in problems)
    ):
        raise AnswerRefused(["needs verdict PASS, or verdict FAIL with a list of problems"])
    return {"verdict": FAIL, "problems": problems}


def check_verify(
    answer: Mapping[str, Any], site: Mapping[str, Any], repaired: Mapping[str, Any]
) -> dict[str, Any]:
    """One verdict per claim, each SUPPORTED one with its passages: the url and the quote are the
    passage's own, put in by code."""
    given = answer.get("claims")
    claims = repaired["claims"]
    if set(answer) != {"site_id", "claims"} or not isinstance(given, list):
        raise AnswerRefused(["needs exactly site_id and claims"])
    if len(given) != len(claims):
        raise AnswerRefused([f"{len(given)} verdicts for {len(claims)} claims"])
    passages = {f"P{n}": p for n, p in enumerate(proof_passages(site), start=1)}
    problems, out = [], []
    for number, (claim, entry) in enumerate(zip(claims, given, strict=True), start=1):
        if (
            not isinstance(entry, list)
            or not 2 <= len(entry) <= 3
            or not isinstance(entry[1], list)
        ):
            problems.append(f"claim {number}: not [verdict, [passage ids], note]")
            continue
        verdict, ids, note = entry[0], entry[1], entry[2] if len(entry) == 3 else ""
        if verdict not in (SUPPORTED, CONTRADICTED, UNPROVEN):
            problems.append(f"claim {number}: {verdict!r} is no verdict")
        elif not set(ids) <= set(passages):
            problems.append(f"claim {number}: {ids!r} are not passages of this site")
        elif verdict in (SUPPORTED, CONTRADICTED) and not ids:
            problems.append(f"claim {number}: {verdict} names its passage")
        elif verdict != SUPPORTED and not str(note).strip():
            problems.append(f"claim {number}: {verdict} needs a note")
        else:
            first = passages[ids[0]] if ids else None
            out.append(
                {
                    "claim": claim["claim"],
                    "verdict": verdict,
                    "proven": verdict == SUPPORTED,
                    "url": None if first is None else first.url,
                    "quote": None if first is None else first.text,
                    "note": str(note).strip(),
                }
            )
    if problems:
        raise AnswerRefused(problems)
    return {"claims": out, "verdict": CP.VERIFIED if all(c["proven"] for c in out) else FAIL}


# ------------------------------------------------------------------------------------ the run
def handoff_of(run: Path, stage: str, number: int) -> Path:
    return common.main_checkout() / HANDOFF_SUBDIR / f"{run.name}-{stage}{number}"


def _rows(path: Path) -> list[dict[str, Any]]:
    return common.read_jsonl(path) if path.exists() else []


def sites_of(run: Path) -> dict[str, dict[str, Any]]:
    return {row["site_id"]: row for row in _rows(run / SITES)}


def stage_file(run: Path, stage: str) -> Path:
    return run / f"{stage.upper()}.jsonl"


@dataclass(frozen=True)
class State:
    """Where a site stands: the stage it is due for in `round`, or its end."""

    due: str | None
    round: int
    repaired: Mapping[str, Any] | None
    checked: Mapping[str, Any] | None
    verified: Mapping[str, Any] | None
    failures: tuple[Mapping[str, Any], ...]
    reason: str | None


def state_of(records: Mapping[str, Mapping[int, Mapping[str, Any]]]) -> State:
    """`records`: stage -> round -> the site's imported record."""
    failures: list[Mapping[str, Any]] = []
    for number in range(1, ROUNDS + 1):
        repaired = records[REPAIR].get(number)
        checked, verified = records[CHECK].get(number), records[VERIFY].get(number)

        def at(due: str | None, reason: str | None = None) -> State:
            return State(due, number, repaired, checked, verified, tuple(failures), reason)  # noqa: B023

        if repaired is None:
            return at(REPAIR)
        if repaired["card"] is None:
            return at(None, f"no card: {repaired['reason']}")
        if checked is None:
            return at(CHECK)
        why = None
        if checked["verdict"] == FAIL:
            why = "; ".join(checked["problems"])
        elif verified is None:
            return at(VERIFY)
        elif verified["verdict"] != CP.VERIFIED:
            why = "; ".join(
                f"{c['claim']} [{c['verdict']}: {c['note']}]"
                for c in verified["claims"]
                if not c["proven"]
            )
        if why is None:
            return at(None)
        failures.append({"card": repaired["card"], "why": why})
    return State(None, ROUNDS, None, None, None, tuple(failures), "failed-after-two-repairs")


def states(run: Path) -> dict[str, State]:
    records: dict[str, dict[str, dict[int, dict[str, Any]]]] = {
        sid: {stage: {} for stage in STAGES} for sid in sites_of(run)
    }
    for stage in STAGES:
        for row in _rows(stage_file(run, stage)):
            records[row["site_id"]][stage][row["round"]] = row
    return {sid: state_of(found) for sid, found in records.items()}


def select(
    run: Path,
    points: Sequence[Mapping[str, Any]],
    reviews: Mapping[str, Mapping[str, Any]],
    evidence: P.Evidence,
    wiki: WikiIndex,
    held: Mapping[str, str],
) -> dict[str, Any]:
    """The sites whose card point is open and that this contract can repair, with their facts."""
    if (run / SITES).exists():
        raise RepairError(f"{run} is selected already")
    aspects: dict[str, set[str]] = {}
    for point in points:
        aspects.setdefault(point["site_id"], set()).add(point["aspect"])
    snapshot, meta = SR.read_snapshot(run)
    chosen, listed = [], []
    for row in snapshot:
        sid = row["site_id"]
        open_points = aspects.get(sid, set())
        if "card" not in open_points:
            continue
        review = reviews.get(sid)
        why = held.get(sid)
        if why is None and open_points & BLOCKING:
            why = f"open: {', '.join(sorted(open_points & BLOCKING))}"
        if why is None and not row["description"]:
            why = "no description"
        if why is None and (row["card_provenance"] or {}).get("v") == CP.VERSION_3:
            why = "a version-3 card"
        if why is None and row["card"] and not card_claims(row, review):
            why = "the live card is not the one the review read"
        if why is None:
            site = facts_of(row, review, evidence, wiki)
            if site["sentences"]:
                chosen.append(site)
                continue
            why = "no sentence of the description a card may rest on"
        listed.append({"site_id": sid, "name": row["name"], "why": why})
    common.write_jsonl(run / SITES, chosen)
    common.write_jsonl(run / "LISTED.jsonl", listed)
    write_json(
        run / "RUN.json",
        {
            "contract": CONTRACT,
            "decision": "D165",
            "selected_at": now(),
            "snapshot": meta,
            "sites": len(chosen),
            "roles": {stage: RO.role(name).model for stage, name in STAGE_ROLE.items()},
        },
    )
    return {
        "sites": len(chosen),
        "without_card": sum(1 for site in chosen if site["card"] is None),
        "listed": dict(Counter(row["why"].split(":")[0] for row in listed)),
    }


def canary(
    site: Mapping[str, Any], repaired: Mapping[str, Any], index: int
) -> tuple[str, str, list[dict[str, Any]]]:
    """A flawed copy of a repaired card, its kind, and claims that cover it: the seeded words hang on
    the last claim's support, as a careless writer would have it."""
    basis = basis_of(site)
    for step in range(len(CANARY_KINDS)):
        kind = CANARY_KINDS[(index + step) % len(CANARY_KINDS)]
        try:
            flawed = SV.seed_defect(repaired["card"], basis, kind)
        except ValueError:
            continue
        support = sorted({s for claim in repaired["claims"] for s in claim["support"]})
        return kind, flawed, [{"claim": flawed, "support": support}]
    raise RepairError(f"{site['site_id']}: no seeded defect applies to its card")


def export(
    run: Path,
    stage: str,
    *,
    batch_size: int = BATCH_SIZE,
    label_of: Callable[[], str] = lambda: str(uuid.uuid4()),
) -> dict[str, Any]:
    """Every site due for `stage`, in batches; a check batch carries one flawed card of a site outside
    it at a place its label does not tell."""
    current = {sid: state for sid, state in states(run).items() if state.due == stage}
    if not current:
        return {"stage": stage, "questions": 0}
    asked = {(o["site_id"], o["stage"], o["round"]) for o in _rows(run / ORDER)}
    due = sorted(sid for sid, s in current.items() if (sid, stage, s.round) not in asked)
    if not due:
        return {"stage": stage, "questions": 0, "waiting": len(current)}
    numbers = {current[sid].round for sid in due}
    if len(numbers) > 1:
        raise RepairError(f"sites of rounds {sorted(numbers)} are due at once: import first")
    number = numbers.pop()
    sites = sites_of(run)
    handoff = handoff_of(run, stage, number)
    done = {o["batch_id"] for o in _rows(run / ORDER)}
    first = 1 + sum(1 for b in done if b.startswith(f"{stage}{number}-"))
    order: list[dict[str, Any]] = []
    batches = [due[at : at + batch_size] for at in range(0, len(due), batch_size)]
    for place, batch in enumerate(batches):
        batch_id = f"{stage}{number}-{first + place:03d}"
        questions: list[tuple[str, str, dict[str, Any]]] = []
        for sid in batch:
            questions.append((sid, sid, {}))
        if stage == CHECK:
            outside = batches[(place + 1) % len(batches)][0] if len(batches) > 1 else batch[0]
            label = label_of()
            at = int(label.replace("-", ""), 16) % (len(questions) + 1)
            kind, card, claims = canary(sites[outside], current[outside].repaired or {}, place)
            questions.insert(at, (label, outside, {"canary": kind, "card": card, "claims": claims}))
        packets = []
        for at, (label, sid, flawed) in enumerate(questions, start=1):
            state, site = current[sid], sites[sid]
            if stage == REPAIR:
                earlier = state.failures[-1] if state.failures else None
                packet = repair_packet(at, site, earlier)
            elif stage == CHECK:
                shown = flawed or state.repaired or {}
                packet = check_packet(at, label, site, shown["card"], shown["claims"])
            else:
                packet = verify_packet(at, site, state.repaired or {})
            packet = P.wrap(packet)
            OH.export(
                handoff, batch_id=batch_id, stage=stage, label=label, field=None,
                prompt=RULES[stage] + MARK + packet,
            )  # fmt: skip
            packets.append(packet)
            order.append(
                {
                    "batch_id": batch_id,
                    "stage": stage,
                    "round": number,
                    "label": label,
                    "site_id": label if flawed else sid,
                    "canary": flawed.get("canary"),
                }
            )
        folder = run / "packets"
        folder.mkdir(exist_ok=True)
        (folder / f"{batch_id}.txt").write_text(
            "\n\n".join(packets) + "\n", encoding="utf-8", newline="\n"
        )
    common.write_jsonl(run / ORDER, [*_rows(run / ORDER), *order])
    return {
        "stage": stage,
        "round": number,
        "questions": len(order),
        "batches": sorted({o["batch_id"] for o in order}),
        "handoff": handoff.as_posix(),
    }


def batch_order(run: Path, batch_id: str) -> list[dict[str, Any]]:
    rows = [row for row in _rows(run / ORDER) if row["batch_id"] == batch_id]
    if not rows:
        raise RepairError(f"{run} has no batch {batch_id}")
    return rows


def brief(run: Path, batch_id: str) -> str:
    rows = batch_order(run, batch_id)
    stage = rows[0]["stage"]
    run = run.resolve()
    answers = run / "answers" / f"{batch_id}.json"
    answers.parent.mkdir(exist_ok=True)
    python = Path(sys.executable).as_posix()
    record = (
        f"{python} -X utf8 {_HERE.as_posix()} record --run {run.as_posix()} --batch-id {batch_id} "
        f"--answered-by {run.name}-{batch_id} --model {RO.role(STAGE_ROLE[stage]).model} "
        f"--file {answers.as_posix()}"
    )
    return (
        f"{RULES[stage]}\n\nYOUR BATCH: {batch_id}, {len(rows)} sites. Read this file completely "
        f"with the Read tool, in one call:\n  {(run / 'packets' / f'{batch_id}.txt').as_posix()}\n"
        f"Write your JSON list to {answers.as_posix()} in one command, then record it, with the "
        f"model id your own system prompt names:\n  {record}\n"
        "If it answers with problems, nothing is recorded: correct those answers in the file and "
        'run it again. You are done when it prints "recorded".'
    )


def _checked(
    row: Mapping[str, Any],
    answer: Mapping[str, Any],
    site: Mapping[str, Any] | None,
    repaired: Mapping[str, Any] | None,
) -> dict[str, Any]:
    if row["stage"] == CHECK:
        return check_check(answer)
    if site is None:
        raise RepairError(f"{row['label']}: no site of the run")
    if row["stage"] == REPAIR:
        return check_repair(answer, site)
    if repaired is None:
        raise RepairError(f"{row['label']}: no repaired card to verify")
    return check_verify(answer, site, repaired)


def record(
    run: Path,
    batch_id: str,
    *,
    agent: str,
    model: str,
    answers: Any,
    clock: Callable[[], str] = now,
) -> dict[str, Any]:
    """Check every answer of a batch; record them all, or none and name every problem."""
    rows = batch_order(run, batch_id)
    stage, number = rows[0]["stage"], rows[0]["round"]
    RO.require_model(STAGE_ROLE[stage], model)
    by = RO.answered_by(STAGE_ROLE[stage], agent)
    if not isinstance(answers, list) or not all(isinstance(a, dict) for a in answers):
        raise RepairError("the file is not a JSON list of objects, one per site")
    given = Counter(str(a.get("site_id")) for a in answers)
    asked = [row["label"] for row in rows]
    problems = [f"{sid}: not a site of batch {batch_id}" for sid in given if sid not in asked]
    problems += [f"{sid}: answered {n} times" for sid, n in given.items() if n > 1]
    by_id = {str(a.get("site_id")): a for a in answers}
    sites, current = sites_of(run), states(run)
    texts: dict[str, str] = {}
    for row in rows:
        label = row["label"]
        if label not in by_id:
            problems.append(f"{label}: no answer")
            continue
        site = sites.get(label)
        try:
            _checked(row, by_id[label], site, None if site is None else current[label].repaired)
        except AnswerRefused as exc:
            name = "" if site is None else f" {site['name']}"
            problems += [f"{label}{name}: {problem}" for problem in exc.problems]
        texts[label] = json.dumps(by_id[label], ensure_ascii=False, sort_keys=True)
    if problems:
        return {"recorded": 0, "problems": problems}
    handoff = handoff_of(run, stage, number)
    for label, text in texts.items():
        OH.write_answer(
            handoff, batch_id=batch_id, stage=stage, label=label, text=text, answered_by=by,
            model=OH.ANSWER_MODELS[model], now=clock,
        )  # fmt: skip
    return {"recorded": len(texts), "batch_id": batch_id}


def import_stage(run: Path, stage: str) -> dict[str, Any]:
    """The complete batches of a stage that are not imported yet. A check batch that passed its
    seeded-defect card counts for nothing: its sites are due again and go to a new agent."""
    known = _rows(stage_file(run, stage))
    done = {row["batch_id"] for row in known}
    void = {row["batch_id"] for row in _rows(run / "VOID.jsonl")}
    sites, current = sites_of(run), states(run)
    order = _rows(run / ORDER)
    batches: dict[str, list[dict[str, Any]]] = {}
    for row in order:
        if row["stage"] == stage and row["batch_id"] not in done | void:
            batches.setdefault(row["batch_id"], []).append(row)
    fresh: list[dict[str, Any]] = []
    open_batches, passed_canary = [], []
    for batch_id, rows in batches.items():
        handoff = handoff_of(run, stage, rows[0]["round"])
        paths = [handoff / OH.answer_relpath(batch_id, stage, row["label"]) for row in rows]
        if not all(path.exists() for path in paths):
            open_batches.append(batch_id)
            continue
        found = []
        for row in rows:
            label = row["label"]
            prompt = (handoff / OH.prompt_relpath(batch_id, stage, label)).read_bytes().decode()
            answer = OH.read_answer(
                handoff, batch_id=batch_id, stage=stage, label=label, prompt=prompt
            )
            problem = RO.answer_problem(
                answer.answered_by, answer.model, answered_at=answer.answered_at
            )
            if problem is not None:
                raise RepairError(f"{batch_id}/{label}: {problem}")
            site = sites.get(label)
            checked = _checked(
                row,
                json.loads(answer.text),
                site,
                None if site is None else current[label].repaired,
            )
            found.append(
                {
                    **checked,
                    "site_id": label,
                    "canary": row["canary"],
                    "round": row["round"],
                    "batch_id": batch_id,
                    "answered_by": answer.answered_by,
                    "answered_at": answer.answered_at,
                    "model": answer.model,
                }
            )
        seeded = [row for row in found if row["canary"]]
        if any(row["verdict"] == PASS for row in seeded):
            passed_canary.append(batch_id)
            continue
        fresh += [
            {key: value for key, value in row.items() if key != "canary"}
            for row in found
            if not row["canary"]
        ]
    if passed_canary:
        common.write_jsonl(
            run / "VOID.jsonl",
            [*_rows(run / "VOID.jsonl"), *({"batch_id": b, "at": now()} for b in passed_canary)],
        )
        gone = set(passed_canary)
        common.write_jsonl(
            run / ORDER,
            [{**row, "stage": "void"} if row["batch_id"] in gone else row for row in order],
        )
    if fresh:
        common.write_jsonl(stage_file(run, stage), [*known, *fresh])
    verdicts = Counter(
        str(row.get("verdict", "card" if row.get("card") else "none")) for row in fresh
    )
    return {
        "stage": stage,
        "imported": len(fresh),
        "verdicts": dict(verdicts),
        "open_batches": open_batches,
        "void": passed_canary,
    }


# ------------------------------------------------------------------------------------ the outcomes
def provenance_of(run: Path, site: Mapping[str, Any], state: State) -> dict[str, Any]:
    repaired, checked, verified = state.repaired, state.checked, state.verified
    assert repaired is not None and checked is not None and verified is not None
    cited = {s for claim in repaired["claims"] for s in claim["support"]}
    new_card = site["card"] is None
    return CP.build(
        run=run.name,
        ai_system=M.ai_system_for([repaired["model"], checked["model"], verified["model"]]),
        card=repaired["card"],
        description=site["description"],
        stage="check" if new_card else CP.VERIFY_REWRITE_CHECK,
        checker=checked["answered_by"],
        checked_at=checked["answered_at"],
        claims=repaired["claims"],
        verify={
            "verdict": verified["verdict"],
            "stage": CP.FIRST_VERIFY if new_card else CP.SECOND_VERIFY,
            "by": verified["answered_by"],
            "at": verified["answered_at"],
            "claims": len(verified["claims"]),
            "unproven": 0,
            "text_sha256": CP.text_sha256(repaired["card"]),
        },
        web_facts=[fact for fact in site["web"] if fact["id"] in cited],
    )


def outcome_of(run: Path, site: Mapping[str, Any], state: State) -> dict[str, Any]:
    accepted = state.reason is None
    verified, repaired = state.verified, state.repaired
    row: dict[str, Any] = {
        "site_id": site["site_id"],
        "name": site["name"],
        "desc_sha256": CP.text_sha256(site["description"]),
        "attempts": len(state.failures) + (1 if accepted else 0),
        "findings": [{"card": f["card"], "reasons": [f["why"]]} for f in state.failures],
        "verification": None if not accepted or verified is None else verified["verdict"],
        "verifications": [],
        "status": "accepted" if accepted else "kept",
        "reason": state.reason,
        "card": None,
        "writer": None,
        "provenance": None,
    }
    if site["card"] is not None:  # the planner writes over this very card only
        row["seeded_card_sha256"] = CP.text_sha256(site["card"])
        row["seeded_run"] = site["card_run"]
    if accepted:
        assert repaired is not None and verified is not None
        row["card"] = repaired["card"]
        row["writer"] = {
            "stage": REPAIR,
            "answered_by": repaired["answered_by"],
            "answered_at": repaired["answered_at"],
        }
        row["verifications"] = [
            {
                "stage": VERIFY,
                "batch_id": verified["batch_id"],
                "answered_by": verified["answered_by"],
                "answered_at": verified["answered_at"],
                "card": repaired["card"],
                "verdict": verified["verdict"],
                "unproven": 0,
                "claims": verified["claims"],
            }
        ]
        row["provenance"] = provenance_of(run, site, state)
    return row


def outcomes(run: Path) -> dict[str, Any]:
    sites, current = sites_of(run), states(run)
    due = [sid for sid, state in current.items() if state.due is not None]
    if due:
        raise RepairError(f"{len(due)} site(s) are still due: {sorted(due)[:3]}")
    rows = [outcome_of(run, sites[sid], current[sid]) for sid in sorted(sites)]
    common.write_jsonl(run / "OUTCOMES.jsonl", rows)
    return {
        "outcomes": dict(Counter(row["status"] for row in rows)),
        "kept": dict(Counter(str(row["reason"]).split(":")[0] for row in rows if row["reason"])),
    }


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    parser = argparse.ArgumentParser(
        prog="card-repair", description=(__doc__ or "").splitlines()[0]
    )
    sub = parser.add_subparsers(dest="command", required=True)
    commands = {}
    for name in ("select", "export", "brief", "record", "import", "outcomes"):
        commands[name] = sub.add_parser(name)
        commands[name].add_argument("--run", type=Path, required=True)
    commands["select"].add_argument("--points", type=Path, required=True, help="the open points")
    commands["select"].add_argument("--review", type=Path, required=True, help="REVIEW.jsonl")
    commands["select"].add_argument("--hold", type=Path, action="append", default=[])
    for name in ("export", "import"):
        commands[name].add_argument("--stage", choices=STAGES, required=True)
    commands["export"].add_argument("--batch-size", type=int, default=BATCH_SIZE)
    for name in ("brief", "record"):
        commands[name].add_argument("--batch-id", required=True)
    commands["record"].add_argument("--answered-by", required=True)
    commands["record"].add_argument("--model", required=True, choices=list(OH.NEW_ANSWER_MODELS))
    commands["record"].add_argument("--file", type=Path, required=True)
    args = parser.parse_args(argv)
    run: Path = args.run
    if args.command == "brief":
        print(brief(run, args.batch_id))
        return 0
    if args.command == "select":
        root = common.main_checkout()
        held = {
            line.split()[0]: path.name
            for path in args.hold
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
        result = select(
            run,
            common.read_jsonl(args.points),
            SR.latest(common.read_jsonl(args.review)),
            P.Evidence(root / SR.WC_RUNS_SUBDIR),
            WikiIndex.load(root / SR.CACHE_SUBDIR),
            held,
        )
    elif args.command == "export":
        result = export(run, args.stage, batch_size=args.batch_size)
    elif args.command == "record":
        answers = json.loads(args.file.read_text(encoding="utf-8"))
        result = record(
            run, args.batch_id, agent=args.answered_by, model=args.model, answers=answers
        )
        if result.get("problems"):
            print("NOT RECORDED:", *result["problems"], sep="\n  ", file=sys.stderr)
            print(json.dumps({"recorded": 0, "problems": len(result["problems"])}))
            return 1
    elif args.command == "import":
        result = import_stage(run, args.stage)
    else:
        result = outcomes(run)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
