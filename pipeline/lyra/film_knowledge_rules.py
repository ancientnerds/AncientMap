"""What a film's delivery has to be before its facts enter the database.

The film studio sends what a film was made from: the order with the owner's words, the spoken
text, the ledger of its sources, and `knowledge.json`, the statements that Claude wrote from the
ledger (docs/procedures/FILM_KNOWLEDGE.md). Every rule about it that a machine can check stands
here and nowhere else. The studio checks nothing of this, it shows our answer.

Two kinds of failure, never mixed: a delivery that is no approved film of ours is refused as a
whole (`DeliveryRefused`), first for its form and then, with every reason at once, for its content.
A single row that is no evidence, a statement that does not stand alone and a page note that has no
ground are refused with their reason, and the rest goes in (`Refused`, `RefusedNote`).

When the owner takes his yes back, the film's name and the reason are enough (`Withdrawal`): the
order has lost his word by then, and nothing else of the delivery is asked.

No database and no network here. `film_knowledge.py` stores what this module returns.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal, TypeVar
from urllib.parse import unquote, urlparse

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from pipeline.lyra.blocked_domains import listed_domain_of
from pipeline.sites_html_renderer import site_id_prefix_from_slug

#: The studio makes films for more than one channel. Only this project's facts are ours
#: (owner, 31 December 2026: nothing from another channel).
PROJECT = "an"
OUR_DOMAINS = frozenset({"ancientnerds.com"})
WEB_ARCHIVES = frozenset({"web.archive.org"})
#: Wikipedia names sources, it is none. A row needs an address that is neither its nor blocked.
ENCYCLOPEDIAS = frozenset({"wikipedia.org"})
LEDGER_COLUMNS = ("id", "claim", "source", "url", "status", "as_of")
STATEMENT_LENGTH = range(20, 601)
#: More than two things that a page lacks are a wish list and no correction.
MOST_MISSING = 2

NoteKind = Literal["contradicts", "missing"]
NoteField = Literal["description", "card", "start", "type", "point", "name"]
Proof = Literal["quote_found", "read_on_scan"]
_Model = TypeVar("_Model", bound=BaseModel)

_SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_YOUTUBE_ID = re.compile(r"[A-Za-z0-9_-]{11}")
#: A quotation opens where a word cannot (start, space, bracket, colon) and closes before a space,
#: punctuation or the end. So the apostrophe in "king's" is none, and typographic ones never are.
_QUOTE = re.compile(r"(?<![\w’'])'(?=\S)(.+?)(?<=\S)'(?![\w'])", re.DOTALL)
#: "The script" is a writing system as often as ours, and "the short inscription" is no film. Those
#: are left to the second reader.
_ABOUT_THE_FILM = re.compile(
    r"\b(?:(?:the|this|our)\s+film|our\s+(?:short|script)|voice-?over)\b", re.IGNORECASE
)
#: Where in a work a row was read: from here on, a source names no work any more.
_PLACE_IN_WORK = re.compile(
    r"[,.;]?\s*\(?\b(?:PDF |caption of )?(?:pp?\.|pages?|notes?|lines?|figures?|figs?\.)\s*(?=\d)",
    re.IGNORECASE,
)
_CHAPTER = re.compile(r",\s*(?:chapters?|ch\.|sections?)\s+(?:\d[\d.]*|[IVXLC]+)\b", re.IGNORECASE)
_NUMBER = re.compile(r"\d+")
#: 27,000 and 27.000 and 27 000 are one number.
_THOUSANDS = re.compile(r"(?<=\d)[,.\u00a0\u202f ](?=\d{3}(?!\d))")


class DeliveryRefused(ValueError):
    """The delivery is no approved film of ours. `problems` names every reason."""

    def __init__(self, problems: Iterable[str]) -> None:
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


# ─── What arrives ────────────────────────────────────────────────────────────


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class _OwnerWord(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    words: str = Field(min_length=1)
    date: date


class _OrderWords(BaseModel):
    text: _OwnerWord


class _Order(BaseModel):
    """The studio's order.json. It has more fields than we need, so others are allowed here."""

    model_config = ConfigDict(str_strip_whitespace=True)

    project: str
    format: str = Field(min_length=1, max_length=40)
    slug: str
    title: str = Field(min_length=1, max_length=300)
    language: str = Field(min_length=2, max_length=20)
    script_sha256: str
    words: _OrderWords


class _Video(_Strict):
    youtube_id: str
    public_at: datetime


class _StatementIn(_Strict):
    id: str
    statement: str
    contested: bool


class _LeftOutIn(_Strict):
    id: str
    reason: str = Field(min_length=1)


class _NoteIn(_Strict):
    kind: NoteKind
    field: NoteField
    page_says: str
    fact_ids: list[str] = Field(min_length=1)
    note: str = Field(min_length=1)
    proposal: str = Field(min_length=1)


class _KnowledgeIn(_Strict):
    facts: list[_StatementIn]
    left_out: list[_LeftOutIn]
    page_notes: list[_NoteIn]


class _DeliveryIn(BaseModel):
    """`script` and `ledger_csv` stay byte for byte: the owner's yes names the script's hash."""

    model_config = ConfigDict(extra="forbid")

    film: str = Field(max_length=80)
    studio_film: str | None = Field(default=None, max_length=120)
    order: _Order
    script: str = Field(min_length=1)
    ledger_csv: str = Field(min_length=1)
    site_page: str
    video: _Video | None = None
    knowledge: _KnowledgeIn
    withdrawn: None = None


class _WithdrawalIn(BaseModel):
    """All that is read of a delivery with `withdrawn`."""

    film: str
    withdrawn: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


# ─── What it becomes ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Fact:
    fact_id: str
    statement: str
    contested: bool
    proof: Proof
    claim: str
    quotes: list[str]
    source: str
    urls: list[str]
    as_of: str
    spoken_in: list[int]


@dataclass(frozen=True)
class Refused:
    fact_id: str
    reason: str


@dataclass(frozen=True)
class PageNote:
    kind: NoteKind
    field: NoteField
    page_says: str
    fact_ids: list[str]
    note: str
    proposal: str

    @property
    def key(self) -> str:
        """One remark about one passage of the page, so a repeated delivery adds none twice."""
        text = json.dumps([self.field, self.page_says, self.note], ensure_ascii=False)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class RefusedNote:
    field: NoteField
    note: str
    reason: str


@dataclass(frozen=True)
class Withdrawal:
    """The owner took his yes back: every fact of the film goes."""

    film: str
    reason: str


@dataclass(frozen=True)
class Delivery:
    film: str
    studio_film: str | None
    title: str
    format: str
    language: str
    script_sha256: str
    text_approved_on: date
    approval_words: str
    site_prefix: str
    youtube_id: str | None
    public_at: datetime | None
    received: int
    facts: list[Fact]
    refused: list[Refused]
    left_out: list[Refused]
    notes: list[PageNote]
    refused_notes: list[RefusedNote]


# ─── Reading ─────────────────────────────────────────────────────────────────


def quotations(claim: str) -> list[str]:
    """The passages of a source that a ledger row quotes, in their order."""
    return [match.group(1) for match in _QUOTE.finditer(claim)]


def spoken_lines(script: str) -> dict[str, list[int]]:
    """{row id: the numbers of the spoken lines that rest on it}, counted from 1.

    A line is `what is spoken | id id`. A line that begins with `# ` is a heading of a long film.
    """
    lines: dict[str, list[int]] = {}
    number = 0
    for line in script.splitlines():
        if not line.strip() or line.startswith("# "):
            continue
        number += 1
        _, _, ids = line.partition("|")
        for fact_id in dict.fromkeys(ids.split()):
            lines.setdefault(fact_id, []).append(number)
    return lines


def _host(url: str) -> str:
    """The host of a web address, or "" when it is none. urllib raises for some, such as one with a
    bracket or a full-width slash, as Chinese pages write it."""
    try:
        parsed = urlparse(url)
        return (parsed.hostname or "").lower() if parsed.scheme in ("http", "https") else ""
    except ValueError:
        return ""


def _is(host: str, domains: frozenset[str]) -> bool:
    return listed_domain_of(host, domains) is not None


def addresses(row: Mapping[str, str]) -> list[str]:
    """The addresses of a row, each once. The work comes first, for a reader links the first one."""
    urls = dict.fromkeys(row["url"].split())
    return sorted(urls, key=lambda url: _is(_host(url), ENCYCLOPEDIAS))


def quoted_at(urls: Sequence[str], quotes: Sequence[str]) -> str | None:
    """The one address whose words the quotations are, or None when nobody can say which.

    Copies in a web archive do not count beside their original. Several quotations of a row with
    several addresses may come from different works, and no author may get another one's words.
    """
    works = [url for url in urls if not (_is(_host(url), WEB_ARCHIVES) and _original(url, urls))]
    return works[0] if len(works) == 1 or len(quotes) == 1 else None


def work_of(source: str) -> str:
    """The name of the work without the place in it. The address of a book is the whole book, so who
    reads on there must not carry the page of one row along."""
    whole = _PLACE_IN_WORK.split(source, maxsplit=1)[0]
    return _CHAPTER.sub("", whole).strip(" ,.;") or source


def _original(copy: str, urls: Iterable[str]) -> bool:
    return any(url != copy and copy.rstrip("/").endswith(url.rstrip("/")) for url in urls)


def _named_rows(text: str, ids: Iterable[str]) -> list[str]:
    return sorted(set(re.findall(r"\b[a-z]+\d+\b", text)) & set(ids))


def no_evidence(row: Mapping[str, str], ids: Iterable[str]) -> str | None:
    """Why this ledger row is no evidence, or None when it is. `ids` are the rows of the ledger."""
    status = row["status"].strip()
    if not status.startswith("confirmed"):
        return f"status is '{status or 'empty'}', not confirmed"
    if not row["claim"].strip():
        return "no claim"
    if not row["source"].strip():
        return "no source named"
    named = _named_rows(row["source"], ids)
    if named:
        return f"its source is our own work with row {', '.join(named)}, and we are no source"
    hosts = [_host(url) for url in row["url"].split()]
    if not hosts:
        return "no address"
    if "" in hosts:
        return "an address is no web address"
    if any(_is(host, OUR_DOMAINS) for host in hosts):
        return "one of its addresses is ours, and we are no source"
    if all(_is(host, ENCYCLOPEDIAS) for host in hosts):
        return "its only source is Wikipedia"
    if all(_is(host, ENCYCLOPEDIAS) or listed_domain_of(host) for host in hosts):
        return "every address is Wikipedia or on the list of blocked domains"
    return None


def _numbers(text: str) -> set[str]:
    return set(_NUMBER.findall(_THOUSANDS.sub("", text)))


def stands_not_alone(statement: str, row: Mapping[str, str], ids: Iterable[str]) -> str | None:
    """Why this statement cannot go in, or None. It checks form and digits, never the meaning:
    whether the statement says what its row says is the second reader's judgment."""
    if len(statement) not in STATEMENT_LENGTH:
        low, high = STATEMENT_LENGTH[0], STATEMENT_LENGTH[-1]
        return f"the statement has {len(statement)} letters, allowed are {low} to {high}"
    if _ABOUT_THE_FILM.search(statement):
        return "the statement speaks of the film instead of the past"
    named = _named_rows(statement, ids)
    if named:
        return f"the statement names row {', '.join(named)}, which its reader cannot see"
    invented = sorted(
        _numbers(statement) - _numbers(f"{row['claim']} {row['source']} {row['as_of']}")
    )
    if invented:
        return f"the statement has the number {', '.join(invented)}, its row does not"
    return None


def no_ground(note: PageNote, facts: Collection[str]) -> str | None:
    """Why this page note cannot go to the owner, or None. `facts` are the rows that went in."""
    refused = [fact_id for fact_id in note.fact_ids if fact_id not in facts]
    if refused:
        return f"it rests on row {', '.join(refused)}, which did not go in"
    if note.kind == "missing" and note.page_says:
        return "a missing thing has no words on the page (page_says)"
    if note.kind == "contradicts" and not note.page_says:
        return "it does not say which words of the page it contradicts (page_says)"
    return None


def _ledger(text: str, problems: list[str]) -> dict[str, dict[str, str]] | None:
    """The rows by their id, or None when there is no ledger to compare anything with."""
    reader = csv.DictReader(io.StringIO(text.removeprefix("\ufeff"), newline=""))
    try:
        missing = [name for name in LEDGER_COLUMNS if name not in (reader.fieldnames or [])]
        rows = [{name: row.get(name) or "" for name in LEDGER_COLUMNS} for row in reader]
    except csv.Error as exc:
        problems.append(f"the ledger is no CSV near line {reader.line_num}: {exc}")
        return None
    if missing:
        problems.append(f"the ledger lacks the column {', '.join(missing)}")
        return None
    if not rows:
        problems.append("the ledger has no rows")
    ids = Counter(row["id"].strip() for row in rows)
    problems += [f"the ledger has row {name} twice" for name, count in ids.items() if count > 1]
    if ids[""]:
        problems.append("the ledger has a row without an id")
    return {row["id"].strip(): row for row in rows}


def site_prefix_of_page(site_page: str) -> str | None:
    """The id that ends the address of a site page of ours, or None for any other address."""
    if not _is(_host(site_page), OUR_DOMAINS):
        return None
    parts = unquote(urlparse(site_page).path).strip("/").split("/")
    return site_id_prefix_from_slug(parts[-1]) if len(parts) == 3 and parts[0] == "sites" else None


def _validated(model: type[_Model], payload: Mapping[str, Any]) -> _Model:
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        raise DeliveryRefused(
            f"{'.'.join(str(part) for part in error['loc']) or 'delivery'}: {error['msg']}"
            for error in exc.errors()
        ) from None


def read_delivery(payload: Mapping[str, Any]) -> Delivery | Withdrawal:
    """The delivery as facts, or DeliveryRefused with every reason why it is none."""
    text = json.dumps(payload, ensure_ascii=False)
    if "\\u0000" in text:
        raise DeliveryRefused(
            ["the delivery holds a NUL character, which no database text can hold"]
        )
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        raise DeliveryRefused(["the delivery holds half a character (a lone surrogate)"]) from None
    if payload.get("withdrawn") is not None:
        taken_back = _validated(_WithdrawalIn, payload)
        return Withdrawal(taken_back.film, taken_back.withdrawn)
    got = _validated(_DeliveryIn, payload)

    problems: list[str] = []
    if got.order.project != PROJECT:
        problems.append(f"order.project is {got.order.project!r}, only {PROJECT!r} belongs here")
    if not _SLUG.fullmatch(got.film):
        problems.append(f"film is no slug: {got.film!r}")
    if got.order.slug != got.film:
        problems.append(f"order.slug is {got.order.slug!r}, film is {got.film!r}")
    if hashlib.sha256(got.script.encode("utf-8")).hexdigest() != got.order.script_sha256:
        problems.append("the script is not the text the owner approved (script_sha256 differs)")
    # His day begins before the server's, which counts in UTC.
    if got.order.words.text.date > (datetime.now(UTC) + timedelta(days=1)).date():
        problems.append("the owner's yes to the text lies in the future (order.words.text.date)")
    if got.video and not _YOUTUBE_ID.fullmatch(got.video.youtube_id):
        problems.append(f"video.youtube_id is none: {got.video.youtube_id!r}")
    if got.video and got.video.public_at.tzinfo is None:
        problems.append("video.public_at has no time zone")
    site_prefix = site_prefix_of_page(got.site_page)
    if site_prefix is None:
        problems.append(f"site_page is no address of a site page of ours: {got.site_page!r}")
    ledger = _ledger(got.ledger_csv, problems)

    spoken = spoken_lines(got.script)
    statements = {item.id: item for item in got.knowledge.facts}
    left_out = {item.id: item.reason for item in got.knowledge.left_out}
    named = Counter(item.id for item in [*got.knowledge.facts, *got.knowledge.left_out])
    if ledger is not None:
        problems += [f"the script names {name}, the ledger has no such row"
                     for name in spoken if name not in ledger]  # fmt: skip
        problems += [f"knowledge names {name}, the ledger has no such row"
                     for name in named if name not in ledger]  # fmt: skip
    problems += [
        f"knowledge names {name} {count} times" for name, count in named.items() if count > 1
    ]
    for note in got.knowledge.page_notes:
        problems += [
            f"a page note names {name}, which is no fact"
            for name in note.fact_ids
            if name not in statements
        ]

    facts: list[Fact] = []
    refused: list[Refused] = []
    for fact_id, row in (ledger or {}).items():
        if fact_id in left_out:
            continue
        reason = no_evidence(row, ledger or {})
        if reason is None and fact_id not in statements:
            problems.append(
                f"row {fact_id} is confirmed and stands neither in facts nor in left_out"
            )
            continue
        if reason is None:
            reason = stands_not_alone(statements[fact_id].statement, row, ledger)
        if reason is not None:
            refused.append(Refused(fact_id, reason))
            continue
        claim = row["claim"].strip()
        facts.append(
            Fact(
                fact_id=fact_id,
                statement=statements[fact_id].statement,
                contested=statements[fact_id].contested,
                proof=(
                    "read_on_scan"
                    if row["status"].strip().startswith("confirmed on the scan")
                    else "quote_found"
                ),
                claim=claim,
                quotes=quotations(claim),
                source=row["source"].strip(),
                urls=addresses(row),
                as_of=row["as_of"].strip(),
                spoken_in=spoken.get(fact_id, []),
            )
        )
    if problems or site_prefix is None or ledger is None:
        raise DeliveryRefused(problems)

    notes: list[PageNote] = []
    refused_notes: list[RefusedNote] = []
    went_in = {fact.fact_id for fact in facts}
    for item in got.knowledge.page_notes:
        page_note = PageNote(**item.model_dump())
        reason = no_ground(page_note, went_in)
        lacks = sum(note.kind == "missing" for note in notes)
        if reason is None and page_note.kind == "missing" and lacks == MOST_MISSING:
            reason = f"the page may lack {MOST_MISSING} things at most, this is one more"
        if reason is None:
            notes.append(page_note)
        else:
            refused_notes.append(RefusedNote(page_note.field, page_note.note, reason))

    return Delivery(
        film=got.film,
        studio_film=got.studio_film,
        title=got.order.title,
        format=got.order.format,
        language=got.order.language,
        script_sha256=got.order.script_sha256,
        text_approved_on=got.order.words.text.date,
        approval_words=got.order.words.text.words,
        site_prefix=site_prefix,
        youtube_id=got.video.youtube_id if got.video else None,
        public_at=got.video.public_at if got.video else None,
        received=len(ledger),
        facts=facts,
        refused=refused,
        left_out=[Refused(fact_id, reason) for fact_id, reason in left_out.items()],
        notes=notes,
        refused_notes=refused_notes,
    )
