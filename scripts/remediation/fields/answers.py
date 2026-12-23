"""WD1: the strict parser of an Opus answer, and the machine checks that need no page.

An answer is one JSON object `{"fields": {<field>: {...}, ...}}` whose `fields` holds exactly the
fields the question asked (`load_object`: no code fence, no prose, no key twice, no NaN - the
acceptance's reader). Each field is parsed on its own, so one malformed field costs only itself:

    {"decision": "keep" | "replace" | "clear" | "unresolved",
     "value": <string> | null,
     "quotes": [{"url": "https://...", "quote": "verbatim text"}, ...],
     "reasoning": "<non-empty>"}

and under lane WD4's `one-family-period` rule a `period_start` may carry the one optional key
`PERIOD_KEY` in place of `value` (see `_period_of_answer`).

**keep** and **replace** carry a value and rest on at least two quotes from at least two independent
source families (`acceptance.answers.source_family`: one Wikipedia article in any language, its
Wikidata item and Commons are one family, `wikimedia`; otherwise the registrable domain). **clear**
empties the field (owner decision O6, "replace only with a sourced value, else empty the field") and
**unresolved** is the coordinates' answer when no two sources can be quoted - the point is NOT NULL
and cannot be emptied (FIELD_CONTRACT section 3): both carry no value and no quote.

That is the `two-families` rule of lane WD1. Under the `one-family` rule of lane WD3 (`rule.py`) one
quote from one source suffices - never from the project's own site or a Wikipedia mirror
(`Rule.forbidden_families`) - and **unresolved** is every field's answer when nothing can be quoted:
WD3 never clears, a field nobody could source stays as it is. Lane WD4's `one-family-period` rule is
WD3's on a stage of its own and adds one answer kind: a period word is a date. Every check below
applies under all three.

Per field, beyond the shape (every rule here needs no page - `check_shape`):

* **coordinates** - the value is `"lat, lon"` in decimal degrees. keep: within `KEEP_KM` of the stored
  point; replace: farther than that. Every quote must hold exactly two coordinates the owner-case
  web-witness parser reads (`bcases.web_witness.parse_coordinates`: signed decimals or degrees with a
  hemisphere letter, nothing but labels around them), also as the page prints them in another
  language or axis order (`points.quote_point`), within `KEEP_KM` of the value - or within
  half the grid the page's own digits are written on (`bcases.classify.grid_of`), which may be no
  coarser than whole arcminutes (`MAX_GRID`).
* **period_start** - an integer year, negative for BC. keep: the stored value's bucket
  (`categorize_period`); replace: another bucket, or any year when the stored value is empty. Every
  quote must carry a date - a digit, or a century or millennium word (`DATE_WORDS`) - and at
  least one must state the value itself (`states_year`: its year, or its century or millennium).
  Under **one-family-period** (lane WD4) an answer may rest on a period word instead: it carries
  `PERIOD_KEY` and no value, and the year is the vocabulary's (`_check_period`) - since owner
  decision D101 (2026-11-06) the period's start in the site's country (`line["country"]`,
  `pipeline.periods.REGIONAL_STARTS`), and refused when a quote of the answer states a date
  (`date_stated`): a year the source states beats the period word.
* **site_type** - one canonical type (`CANONICAL_TYPES`, a fixed point of `normalize_site_type`).
  keep: the stored type; replace: another. At least one quote must hold a word of the type
  (`type_stems`: each word of the type cut to its stem, found where a word of the folded quote
  begins - `holds_stem`).
* **source_url** - an http(s) URL that is public, not production, not a search or translation URL
  (`harvest.url_kind`), without a `#fragment` (a section link), written as httpx sends it
  (`classify.url_form`: percent-encoded, the host in lower case). keep: the stored URL; replace: another. At least one quote is from the
  value's page itself, and at least one quote names the site (`classify.names_it`: a distinctive
  word of the name, or the whole name - or its core without a generic frame - when it has none).

What needs the pages - every quote found verbatim (`opus_audit/quotes.py`), and the value page of a
source_url served and not redirected elsewhere - is `handoff.import_rounds`.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

from acceptance.answers import AnswerError, _point, _quotes, _year, load_object, source_family
from bcases.classify import fold, grid_name, grid_of
from bcases.web_witness import Rejected
from census.tests.t01_wikidata_claims import METRES_PER_DEGREE
from opus_audit import quotes as Q

from fields import classify as C
from fields import dates as D
from fields import grids as G
from fields import harvest as H
from fields import period_words as PW
from fields import points as PT
from fields import rule as R
from fields import type_words as TY
from pipeline import periods as P
from pipeline.normalizers.site_type import CANONICAL_TYPES, normalize_site_type
from pipeline.utils.country_lookup import country_name_variants
from pipeline.utils.geo import haversine_distance
from pipeline.utils.text import PERIOD_BUCKETS, bucket_edge

KEEP, REPLACE, CLEAR, UNRESOLVED = "keep", "replace", "clear", "unresolved"
DECISIONS = {
    "coordinates": (KEEP, REPLACE, UNRESOLVED),
    "period_start": (KEEP, REPLACE, CLEAR),
    "site_type": (KEEP, REPLACE, CLEAR),
    "source_url": (KEEP, REPLACE, CLEAR),
    "country": (KEEP, REPLACE, UNRESOLVED),
}
#: WD3 never clears: an exhausted field stays, so every field may be answered `unresolved`.
FILL_DECISIONS = (KEEP, REPLACE, UNRESOLVED)
ANSWER_KEYS = frozenset({"fields"})
FIELD_KEYS = frozenset({"decision", "value", "quotes", "reasoning"})
#: The optional key of a period-word answer: the name of the period the quotes name ("iron age"),
#: the year comes from `pipeline.periods` (`_check_period`). It is period_start's own key, and it
#: is NOT the `period_name` column of `unified_sites` - that is the bucket label of the written
#: start (`classify.bucket`), which `plan.py` writes beside the year this key resolves to.
PERIOD_KEY = "period_name"
#: The rules whose question offers a period word as an answer (`handoff.FIELD_RULES_WD4`, and wd5's
#: that repeats it). Under the two older rules the key is no key at all: their answers never carry
#: one.
PERIOD_RULES = (R.ONE_FAMILY_PERIOD, R.RECHECK, R.OPEN_FIELDS)
QUOTE_KEYS = frozenset({"url", "quote"})
#: A point within this distance of the stored one is the stored point (the acceptance's F3 row:
#: "within 1 km is right").
KEEP_KM = 1.0
#: Lane wd5s: a stored point this near marks the site. Between the two distances it may be another
#: thing's - after a record was given its real site, 15 points still marked the village it was named
#: after, 0.5 to 0.99 km off (wave 2026-12-22b) - and a source's own point may replace it.
NEAR_KM = 0.3
#: The coarsest digits a coordinate quote may be written in: whole arcminutes (about 1.9 km of
#: latitude a step, half of it the rounding). A whole degree or a tenth cannot place a site.
MAX_GRID = 1 / 60
#: Hosts that are no source of a point (lane wd5s, campaign of 2026-12-21): OpenStreetMap, GeoNames
#: and the map that re-publishes both.
NO_POINT_SOURCES = frozenset({"openstreetmap.org", "osm.org", "geonames.org", "mapcarta.com"})
#: The parts of the United Kingdom the database spells apart: `country_name_variants` gives one list
#: for all four, so a part is read as its own name only.
UK_PARTS = frozenset({"England", "Scotland", "Wales", "Northern Ireland"})
#: The years a period_start may name: the oldest curated site is dated -1,400,000 (Atapuerca), and
#: nothing in the database starts after the present.
YEARS = range(-3_000_000, 2027)
#: A quote that dates something carries a digit or one of these words (a Roman-numeral century has
#: its word beside it). Case-folded, compared as whole words.
DATE_WORDS = frozenset(
    {
        "century", "centuries", "millennium", "millennia", "siecle", "siecles", "millenaire",
        "secolo", "secoli", "millennio", "siglo", "siglos", "milenio", "seculo", "seculos",
        "jahrhundert", "jahrhunderts", "jahrtausend", "eeuw", "wiek", "tysiaclecie",
    }
)  # fmt: skip
#: Words of a canonical type that name no kind of site.
TYPE_STOPWORDS = frozenset({"and", "of", "the", "complex", "structures"})
#: A digit group separator between thousands: "3,000", "3.000", "3 000" (also no-break spaces).
_THOUSANDS = re.compile(r"(?<=\d)[,.\u00a0\u202f\u2009 ](?=\d{3}(?!\d))")


@dataclass(frozen=True)
class FieldAnswer:
    field: str
    decision: str
    value: str | None
    quotes: tuple[tuple[str, str], ...]
    reasoning: str
    #: The period the quotes name, for a period-word answer; `value` is then the vocabulary's year
    period_name: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ------------------------------------------------------------------------------ the shape
#: A Wayback Machine copy `/web/<timestamp>/<original>`, the original with or without its scheme
#: (Wayback serves both; `acceptance.answers.source_family` unwraps only the one with a scheme).
_WAYBACK = re.compile(r"/web/[^/]+/(?:https?://)?(.+)", re.DOTALL)


def family_of(url: str, rule: R.Rule) -> str:
    """The source family of a quote's URL under `rule`. WD1's rule keeps the acceptance's own
    `source_family`; a rule with forbidden families (WD3) also unwraps a scheme-less Wayback copy
    to its original - `archive.org` is what stays of a copy whose original cannot be read - and
    names a refused host as itself."""
    if not rule.forbidden_families:
        return source_family(url)
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().rstrip(".")
    if host == "web.archive.org":
        archived = _WAYBACK.fullmatch(parts.path)
        if archived:
            return family_of("https://" + archived.group(1), rule)
    if host in rule.forbidden_families:
        return host  # a refused host that shares its registrable domain (translate.google.com)
    return source_family(url)


def decisions_of(field: str, rule: R.Rule) -> tuple[str, ...]:
    """The decisions an answer to `field` may take under `rule`."""
    return DECISIONS[field] if rule.clearable else FILL_DECISIONS


def _block(
    field: str,
    data: Any,
    rule: R.Rule,
    *,
    country: str | None = None,
    banded: Mapping[str, Any] | None = None,
) -> FieldAnswer:
    """One field's answer in shape. `country` is the site's, which a period-word answer's year
    depends on (D101, `pipeline.periods.start_year`); no other field reads it. `banded`: the site a
    period word is read with in a round dated under D136 (`read_beside`), where the year is the edge
    of the word's band."""
    if not isinstance(data, dict) or not FIELD_KEYS <= set(data) <= (FIELD_KEYS | {PERIOD_KEY}):
        shown = sorted(data) if isinstance(data, dict) else type(data).__name__
        raise AnswerError(f"{field}: carries {shown}, not {sorted(FIELD_KEYS)}")
    if PERIOD_KEY in data and not (field == "period_start" and rule in PERIOD_RULES):
        asking = " and ".join(f"{r.name}'s (lane {r.stage})" for r in PERIOD_RULES)
        raise AnswerError(
            f"{field}: {PERIOD_KEY} is period_start's own answer key and only {asking} question "
            "asks for it"
        )
    decision = data["decision"]
    if decision not in decisions_of(field, rule):
        raise AnswerError(
            f"{field}: decision {decision!r} is not one of {decisions_of(field, rule)}"
        )
    reasoning = data["reasoning"]
    if not isinstance(reasoning, str) or not reasoning.strip():
        raise AnswerError(f"{field}: the reasoning is not a non-empty string")
    quotes = _quotes(data["quotes"], QUOTE_KEYS)
    value = data["value"]
    named = data.get(PERIOD_KEY)
    if decision in (CLEAR, UNRESOLVED):
        if value is not None or quotes:
            raise AnswerError(f"{field}: {decision} carries no value and no quote")
        if named is not None:
            raise AnswerError(
                f"{field}: {decision} names a period: it carries no value and no quote"
            )
        return FieldAnswer(field, decision, None, (), reasoning)

    def year_of(name: str) -> int:
        if banded is None:
            return P.start_year(name, country=country)
        return PW.band_year(name, banded, [q.quote for q in quotes])

    period = _period_of_answer(named, value, field, decision, year_of)
    if period is None and (
        not isinstance(value, str) or not value.strip() or value != value.strip()
    ):
        raise AnswerError(f"{field}: {decision} needs its value as a trimmed, non-empty string")
    families = {family_of(q.url, rule) for q in quotes}
    if len(quotes) < rule.min_quotes or len(families) < rule.min_families:
        raise AnswerError(f"{field}: {decision} rests on {rule.rests_on}")
    if families & rule.forbidden_families:
        raise AnswerError(
            f"{field}: a quote from {sorted(families & rule.forbidden_families)} is no source - "
            "never the project's own site or a Wikipedia mirror"
        )
    if period is not None:
        return FieldAnswer(
            field, decision, str(period), tuple((q.url, q.quote) for q in quotes), reasoning, named
        )
    return FieldAnswer(field, decision, value, tuple((q.url, q.quote) for q in quotes), reasoning)


def _period_of_answer(
    named: Any, value: Any, field: str, decision: str, year_of: Callable[[str], int]
) -> int | None:
    """The vocabulary's year for the period a period-word answer names, or None for a year answer.

    The contract (owner decision of 2026-10-04, a named period IS a value): the agent sends
    `period_name` and its quotes and **no** value - the table holds the one year for the one name,
    so an invented year is refused here rather than read (`pipeline.periods.period_of`). Since
    owner decision D101 (2026-11-06) that year is the period's start in the site's `country` for a
    period that began at different times in different regions ("neolithic" is -10000 in Jordan and
    -4000 in England); a country the table holds no start for refuses the answer. `year_of` reads
    it, and under D136 the edge of the band the period begins in (`_block`).
    """
    if named is None:
        return None
    if not isinstance(named, str) or not named.strip() or named != named.strip():
        raise AnswerError(f"{field}: {decision} needs {PERIOD_KEY} as a trimmed, non-empty string")
    try:
        year = year_of(named)
    except P.PeriodError as exc:
        raise AnswerError(f"{field}: {exc}") from exc
    if value is not None:
        raise AnswerError(
            f"{field}: {decision} names the period {named!r}, so the year comes from the "
            f"vocabulary: value is null and {year} is read"
        )
    return year


#: The fields that say with which site a period word is read (`read_beside`).
BESIDE = ("site_type", "country")


def read_beside(line: Mapping[str, Any], given: Mapping[str, str | None]) -> dict[str, Any]:
    """The site a period word is dated with (D136, D137): its name, and its type and country as the
    answers leave them. `given` holds each of the two that was asked, with the value kept or replaced
    - None when nobody could source it. A type under question that got no value is no type: the word
    "prehistoric" beside the type of another place would date that place. The country on record holds
    until an answer moves it."""
    asked = "site_type" in given or "site_type" in line.get("open", {})
    return {
        "name": line["name"],
        "site_type": given.get("site_type") if asked else line["fields"]["site_type"]["stored"],
        "country": given.get("country") or line["country"],
    }


def _given(answer: FieldAnswer | str) -> str | None:
    if isinstance(answer, str) or answer.decision not in (KEEP, REPLACE):
        return None
    return answer.value


def parse(
    text: str,
    fields: Sequence[str],
    rule: R.Rule = R.DEFAULT,
    *,
    country: str | None = None,
    banded: Mapping[str, Any] | None = None,
    counted: Mapping[str, str] | None = None,
) -> dict[str, FieldAnswer | str]:
    """Each asked field's answer, or the problem that makes it not one. A text that is not the
    answer object at all raises `AnswerError`. `country` as in `_block`; `banded` is the site's line
    in a round dated under D136 and `counted` the type and country an earlier round of the run
    settled: the period is read last, with what the same answer says of both."""
    data = load_object(text, ANSWER_KEYS)["fields"]
    if not isinstance(data, dict) or set(data) != set(fields):
        shown = sorted(data) if isinstance(data, dict) else type(data).__name__
        raise AnswerError(f"`fields` carries {shown}, not the asked {sorted(fields)}")
    out: dict[str, FieldAnswer | str] = {}
    for field in sorted(fields, key=lambda name: name == "period_start"):
        site = None
        if banded is not None and field == "period_start":
            said = {name: _given(out[name]) for name in BESIDE if name in out}
            site = read_beside(banded, {**(counted or {}), **said})
        try:
            out[field] = _block(field, data[field], rule, country=country, banded=site)
        except AnswerError as exc:
            out[field] = str(exc)
    return {field: out[field] for field in fields}


# ------------------------------------------------------------------------------ the values
def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    return haversine_distance(a[0], a[1], b[0], b[1])


def _stored_point(line: Mapping[str, Any]) -> tuple[float, float]:
    lat, lon = str(line["fields"]["coordinates"]["stored"]).split(", ")
    return float(lat), float(lon)


def quote_point_km(quote: str, value: tuple[float, float], url: str = "") -> float:
    """How far the one point a coordinate quote holds lies from `value`, less half the grid its
    digits are written on - `Rejected` when the quote holds no such point, `AnswerError` when its
    digits are coarser than `MAX_GRID` and cannot place a site. The point is read as the page
    prints it (`points.quote_point`): Cyrillic and other localised hemispheres, `url` for the
    language of an `O`, a longitude-first pair when the quote labels its axes."""
    lat, lon = PT.quote_point(quote, url)
    step = grid_of(lat, lon)
    if step > MAX_GRID * (1 + 1e-9):
        raise AnswerError(f"{quote!r} is written in {grid_name(step)}: too coarse to place a site")
    slack = step * METRES_PER_DEGREE / 2.0 / 1000.0
    return max(0.0, _km((lat, lon), value) - slack)


def dated(quote: str) -> bool:
    if re.search(r"\d", quote):
        return True
    return bool(set(fold(quote, keep_parentheses=True).split()) & DATE_WORDS) or D.has_unit_word(
        quote
    )


def dated_period(
    quote: str, name: str, names: Callable[[str, str], bool] = P.states_period
) -> bool:
    """Whether a quote dates something under a period-word answer: a date as `dated` reads one, or
    the period the answer names. "an Iron Age hillfort" carries no digit and no century word, and it
    is the sentence 792 of WD3's 1,338 dropped answers were made of (measured 2026-10-04) - so the
    period is a dating quote beside the year, never instead of it."""
    return dated(quote) or names(quote, name)


def date_stated(quote: str, *, ancient: bool = False) -> str | None:
    """The date `quote` states, as words, or None: a year with its era marker ("c. 800 BC", "AD
    122"), a century or a millennium ("the 2nd century", "the 4th millennium BC") or an age before
    the present ("12,000 BP"). Owner decision D101 (2026-11-06): a year the same source states wins
    over a bare period word, so a period-word answer may not rest on a quote that dates.

    A bare number without an era marker is not read as a date here: "excavated in 1923" or "Site 3"
    states nothing about an ancient start, and `dates.statements` reads such a number as a modern
    year. `ancient` (D136's rounds) passes over a date after 1500 too: "dug in the 19th century" is
    no year of the site's start."""
    for statement in D.statements(quote):
        if ancient and statement.lo > C.MODERN:
            continue
        if statement.era is not None or statement.kind != D.YEAR:
            era = f" {statement.era}" if statement.era else ""
            return f"the {statement.kind} {statement.number}{era}"
    bp = bp_dates(quote)
    if bp:
        return f"an age before the present ({bp[0][0]})"
    return None


#: Years before the present are counted from 1950 ("BP" is "before present", the present being 1950
#: by convention). "N years ago" counts from the date of the writing, but a page's own date is
#: nowhere near exact: the 76 years from 1950 to 2026 are the floor of every tolerance below.
BP_PRESENT = 1950
BP_FLOOR = 76
#: A number is never trusted past this share of itself: "10,000 BP" has one significant digit, one
#: unit of which is 10,000 years, but it dates a site to within a tenth, not to any year of the span.
BP_SHARE = 10
#: The first bucket's edge: 6,450 BP is 4500 BC, the first year of the next bucket, so a number
#: older than that is "< 4500 BC" and is written as that band's nearest year (`bucket_edge`).
BP_BUCKET_AGE = BP_PRESENT - PERIOD_BUCKETS[0][2]
_BP_NUMBER = r"(?<!\d)(?<!\d\.)(\d+(?:\.\d+)?)"
#: The unit that follows a number, and what it multiplies it by. Case matters for the short forms:
#: `Ma` is mega-annum and `ma` is not, `BP` is "before present" and `bp` is a basis point.
_BP_YEARS = r"(?:yrs?\.?\s*|years?\s+)"
_BP_UNITS = (
    (rf"{_BP_YEARS}?(?:(?:un)?cal(?:ibrated)?\.?\s*|radiocarbon\s+|14C\s+)?{_BP_YEARS}?BP\b", 1),
    (r"(?:ka|kya)\b(?:\s*(?:cal\.?\s*)?BP\b)?", 1000),
    (r"(?:Ma|mya|Mya)\b", 1_000_000),
    (r"thousand\s+years?\s+ago\b", 1000),
    (r"million\s+years?\s+ago\b", 1_000_000),
    (r"(?:yrs?\.?|years?)\s+before\s+present\b", 1),
    (r"years?\s+ago\b", 1),
)
_BP_DATE = re.compile(
    rf"{_BP_NUMBER}(?:\s*(?:[-–—]|to|and)\s*{_BP_NUMBER})?\s*"
    + "(?:"
    + "|".join(f"(?P<u{i}>{pattern})" for i, (pattern, _) in enumerate(_BP_UNITS))
    + ")"
)


def bp_dates(quote: str) -> list[tuple[int, int]]:
    """The years a quote states in years before the present - "12,000 BP", "12,000 cal BP",
    "45 ka", "1.2 Ma", "4,500 years ago", "between 12,000 and 10,000 years ago" - each with its
    tolerance: one unit of the number's last significant digit (the finer of the two ends of a
    range), at most a `BP_SHARE`th of the number, at least `BP_FLOOR` years. The year is
    `BP_PRESENT` less the number."""
    out: list[tuple[int, int]] = []
    for match in _BP_DATE.finditer(_THOUSANDS.sub("", quote)):
        multiplier = next(m for i, (_, m) in enumerate(_BP_UNITS) if match.group(f"u{i}"))
        out.extend(
            _bp_years(
                [Decimal(t) * multiplier for t in (match.group(1), match.group(2)) if t is not None]
            )
        )
    for ages in D.bp_ages(quote):  # "vor 12.000 Jahren", "il y a 12 000 ans", "12.000 anni fa"
        out.extend(_bp_years(list(ages)))
    return out


def _bp_years(ages: Sequence[Decimal]) -> list[tuple[int, int]]:
    """Each age as `(year, tolerance)`; the tolerance is one unit of the finer end's last
    significant digit."""
    unit = min(10 ** age.normalize().as_tuple().exponent for age in ages)
    return [
        (BP_PRESENT - int(age), max(BP_FLOOR, min(int(unit), int(age) // BP_SHARE))) for age in ages
    ]


def states_bp(quote: str, year: int) -> bool:
    """Whether the quote states `year` in years before the present (`bp_dates`): within its
    tolerance, or - for a number older than `BP_BUCKET_AGE` - as the year the first bucket "< 4500
    BC" is written as, `bucket_edge`: the page dates the site into that band and the band is all
    the database shows."""
    edge = bucket_edge(PERIOD_BUCKETS[0][0])
    for stated, tolerance in bp_dates(quote):
        if abs(year - stated) <= tolerance:
            return True
        if BP_PRESENT - stated > BP_BUCKET_AGE and year == edge:
            return True
    return False


def states_year(quote: str, year: int) -> bool:
    """Whether the quote states `year` itself, in the language the page prints it (`dates`): the
    year with its era marker ("449 BC", "AD 449", "um 3.000 v. Chr.", "776 г. до н. э."), or the
    century or millennium it lies in with its marker ("the 5th century BC", "V secolo a.C.",
    "i. e. 7. században"), or a number of years before the present (`states_bp`). A number with no
    marker is AD: only a BC marker on the page states a negative year, and a quote marked BC does
    not state a positive one. The n-th century BC runs from n x 100 BC to (n-1) x 100 + 1 BC, the
    n-th AD from (n-1) x 100 + 1 (the prompt's "the 8th century BC" -> -800)."""
    if states_bp(quote, year):
        return True
    return D.states_year(quote, year)


def type_stems(site_type: str) -> list[str]:
    """The stems of the words of a canonical type: `Mound/tumulus` -> `moun`, `tumul`."""
    words = [w for w in re.split(r"[/, ]+", site_type.casefold()) if w]
    return [w[: max(4, len(w) - 2)] for w in words if w not in TYPE_STOPWORDS]


def holds_stem(quote: str, stem: str) -> bool:
    """Whether a word of the folded quote begins with `stem` ("temp" in "Tempelanlage", not in
    "contemporary")."""
    return re.search(r"(?<!\w)" + re.escape(stem), fold(quote, keep_parentheses=True)) is not None


def _quoted_km(quote: str, value: tuple[float, float], url: str, rule: R.Rule) -> float:
    """`quote_point_km`, and in lane wd5s a grid reference where the quote prints no degrees."""
    try:
        return quote_point_km(quote, value, url)
    except Rejected as refusal:
        if not rule.open_fields:
            raise
        try:
            return G.distance_km(quote, value)
        except Rejected:
            raise refusal from None


def _check_coordinates(answer: FieldAnswer, line: Mapping[str, Any], rule: R.Rule) -> None:
    value = _point(str(answer.value))
    distance = _km(value, _stored_point(line))
    if answer.decision == KEEP and distance > KEEP_KM:
        raise AnswerError(
            f"coordinates: keep, but the value is {distance:.2f} km from the stored point"
        )
    same = NEAR_KM if rule.open_fields else KEEP_KM
    if answer.decision == REPLACE and distance <= same:
        raise AnswerError(
            f"coordinates: replace, but the value is {distance:.2f} km from the stored point - "
            f"within {same} km it is the stored point: keep"
        )
    for url, quote in answer.quotes:
        if rule.open_fields and source_family(url) in NO_POINT_SOURCES:
            raise AnswerError(f"coordinates: {url} is no source of a point")
        try:
            off = _quoted_km(quote, value, url, rule)
        except Rejected as exc:
            raise AnswerError(f"coordinates: the quote on {url} holds no point: {exc}") from exc
        except AnswerError as exc:
            raise AnswerError(f"coordinates: the quote on {url}: {exc}") from exc
        if off > KEEP_KM:
            raise AnswerError(f"coordinates: the quote on {url} is {off:.2f} km from the value")


def _check_period(
    answer: FieldAnswer, line: Mapping[str, Any], rule: R.Rule, *, ancient: bool = False
) -> None:
    """The value is a year, and every quote dates it. Two ways to send it, one year:

    * a **year answer** - `value` is the year the source gives for THIS site, read by `_year`;
      every quote must carry a date (`dated`) and one must state the year (`states_year`).
    * a **period-word answer** (lane WD4) - `period_name` names the period and the quotes carry
      its name, and the year is the vocabulary's own start for it (`_block`, `pipeline.periods`).
      Every quote must then carry a date or the period itself (`dated_period`) and one must name
      the period. Nothing else changes: the keep/replace decision is still the stored value's
      bucket against that one year.

    `ancient` (D136's rounds): a period is named in any language `period_words` holds, and only a
    date before 1500 in its quote beats it.
    """
    names = PW.names_period if ancient else P.states_period
    if answer.period_name is not None:
        name = answer.period_name
        for url, quote in answer.quotes:
            if not dated_period(quote, name, names):
                raise AnswerError(
                    f"period_start: the quote on {url} names no period and carries no date"
                    + _named_instead(answer, ancient)
                )
        if not any(names(quote, name) for _, quote in answer.quotes):
            raise AnswerError(
                f"period_start: no quote names {name} - a period answer rests on the page saying "
                'so ("an Iron Age hillfort")' + _named_instead(answer, ancient)
            )
        for url, quote in answer.quotes:
            stated = date_stated(quote, ancient=ancient)
            if stated is not None:
                raise AnswerError(
                    f"period_start: the quote on {url} states {stated} - a year the source states "
                    f"beats the period word (D101): when it is the site's start, answer with that "
                    f"year and no {PERIOD_KEY}; when it dates something else, leave the quote out"
                )
        _period_decision(answer, line, int(str(answer.value)))
        return
    year = _year(str(answer.value))
    _period_decision(answer, line, year)
    for url, quote in answer.quotes:
        if not dated(quote):
            named = _period_a_quote_carries(quote) if rule in PERIOD_RULES else None
            if named is None and ancient:
                named = PW.named_in(quote)
            raise AnswerError(
                f"period_start: the quote on {url} carries no date"
                + (
                    f" - it names the period {named!r}: answer with {PERIOD_KEY} "
                    f"{named!r} and no value, not with a year"
                    if named
                    else ""
                )
            )
    if not any(states_year(quote, year) for _, quote in answer.quotes):
        raise AnswerError(
            f"period_start: no quote states {year} itself - its year, or its century or "
            "millennium with that word"
        )


def _named_instead(answer: FieldAnswer, ancient: bool) -> str:
    """The period a foreign word of the quotes names, for an answer that sent another one."""
    named = [PW.named_in(quote) for _, quote in answer.quotes] if ancient else []
    said = sorted({name for name in named if name is not None})
    return f" (the quotes name {', '.join(map(repr, said))})" if said else ""


def _period_decision(answer: FieldAnswer, line: Mapping[str, Any], year: int) -> None:
    """That `year` is a year a site can start in, and that keep/replace is the stored value's
    bucket against it - the one comparison, for a year the source gave and for a year the
    vocabulary gives a period word."""
    if year not in YEARS:
        raise AnswerError(f"period_start: {year} is not a year a site can start in")
    stored = line["fields"]["period_start"]["stored"]
    same = stored is not None and C.bucket(year) == C.bucket(int(stored))
    if answer.decision == KEEP and not same:
        raise AnswerError(
            f"period_start: keep, but {year} is not in the stored value's bucket - that is replace"
        )
    if answer.decision == REPLACE and same:
        raise AnswerError(
            f"period_start: replace, but {year} is in the stored value's bucket - that is keep"
        )


def _period_a_quote_carries(quote: str) -> str | None:
    """The period a quote names, if it names one the vocabulary knows. Used only to tell a
    dropped year answer what to send instead, under the rule that accepts a period word."""
    words = fold(quote, keep_parentheses=True).split()
    for start in range(len(words)):
        for end in range(len(words), start, -1):
            name = P.fold_name(" ".join(words[start:end]))
            if name in P.PERIODS:
                return name
    return None


def _check_site_type(answer: FieldAnswer, line: Mapping[str, Any], rule: R.Rule) -> None:
    value = str(answer.value)
    if value not in CANONICAL_TYPES or normalize_site_type(value) != value:
        raise AnswerError(f"site_type: {value!r} is not a canonical type")
    target = TY.merged_into(value) if rule.open_fields else None
    if target is not None:
        raise AnswerError(f"site_type: {value!r} was merged into {target!r} - answer with that")
    stored = line["fields"]["site_type"]["stored"]
    if answer.decision == KEEP and value != stored:
        raise AnswerError(f"site_type: keep, but {value!r} is not the stored {stored!r}")
    if answer.decision == REPLACE and value == stored:
        raise AnswerError(f"site_type: replace, but {value!r} is the stored type - that is keep")
    stems = type_stems(value)
    texts = [quote for _, quote in answer.quotes]
    if rule.open_fields and any(TY.names_type(quote, value) for quote in texts):
        return
    if not any(holds_stem(quote, stem) for quote in texts for stem in stems):
        raise AnswerError(f"site_type: no quote holds a word of {value!r} ({', '.join(stems)})")


def _page_of(url: str) -> str:
    """The page a quote URL or a value names: `&amp;` read as `&`, then httpx's form."""
    return C.url_form(Q.canonical_url(url)[0])


def names_site(line: Mapping[str, Any], quote: str, rule: R.Rule) -> bool:
    """Whether `quote` names the site. Lane wd5s also reads the other names on record and letters
    that do not decompose ("Kizkalesi" names Kızkalesi)."""
    if C.names_it(str(line["name"]), quote):
        return True
    if not rule.open_fields:
        return False
    plain = C.plain_letters(quote)
    return any(
        C.names_it(C.plain_letters(name), plain) for name in (line["name"], *line["aliases"])
    )


def _check_source_url(answer: FieldAnswer, line: Mapping[str, Any], rule: R.Rule) -> None:
    value = str(answer.value)
    if H.url_kind(value) not in (H.URL_WIKIPEDIA, H.URL_WEB) or Q.not_fetchable(value):
        raise AnswerError(f"source_url: {value!r} is not a public page about a site")
    fragment = urlsplit(value).fragment
    if fragment:
        raise AnswerError(
            f"source_url: {value!r} is a section link - give the page's own URL, without "
            f"#{fragment}"
        )
    if C.url_form(value) != value:
        raise AnswerError(
            "source_url: write the URL as it is sent, percent-encoded (a non-ASCII character or a "
            f"space as %XX, the host in lower case): {C.url_form(value)}"
        )
    stored = line["fields"]["source_url"]["stored"]
    if answer.decision == KEEP and value != stored:
        raise AnswerError(f"source_url: keep, but {value!r} is not the stored URL")
    if answer.decision == REPLACE and value == stored:
        raise AnswerError("source_url: replace, but the value is the stored URL - that is keep")
    if not any(_page_of(url) == value for url, _ in answer.quotes):
        raise AnswerError("source_url: no quote is from the value's own page")
    if not any(names_site(line, quote, rule) for _, quote in answer.quotes):
        raise AnswerError(f"source_url: no quote names the site ({line['name']!r})")


def _check_country(answer: FieldAnswer, line: Mapping[str, Any], _rule: R.Rule) -> None:
    value, entry = str(answer.value), line["fields"]["country"]
    spellings = entry["evidence"]["spellings"]
    if value not in spellings:
        raise AnswerError(f"country: {value!r} is not one of the spellings of this database")
    if answer.decision == KEEP and value != entry["stored"]:
        raise AnswerError(f"country: keep, but {value!r} is not the stored {entry['stored']!r}")
    if answer.decision == REPLACE and value == entry["stored"]:
        raise AnswerError(f"country: replace, but {value!r} is the stored value - that is keep")
    forms = {value} if value in UK_PARTS else {value, *country_name_variants(value)}
    folded = {fold(form, keep_parentheses=True) for form in forms}
    texts = [f" {fold(quote, keep_parentheses=True)} " for _, quote in answer.quotes]
    if not any(f" {form} " in text for form in folded for text in texts):
        raise AnswerError(f"country: no quote names {value} ({', '.join(sorted(forms))})")


CHECKS = {
    "coordinates": _check_coordinates,
    "site_type": _check_site_type,
    "source_url": _check_source_url,
    "country": _check_country,
}


def check_shape(
    text: str,
    fields: Sequence[str],
    line: Mapping[str, Any],
    rule: R.Rule = R.DEFAULT,
    period_rule: str | None = None,
    counted: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Every field's answer after every check that needs no page: `{field: FieldAnswer | problem}`.
    A text that is not the answer object raises `AnswerError`. `line["country"]` is the site's
    country, which a period-word answer's year depends on (D101). `period_rule` is the round's own
    (`handoff.PERIOD_RULES`): under D136 a named period is the edge of its band and a date after 1500
    in its quote is no year of the site. `counted` as in `parse`."""
    banded = line if period_rule == R.D136 else None
    out: dict[str, Any] = {}
    parsed = parse(text, fields, rule, country=line["country"], banded=banded, counted=counted)
    for field, answer in parsed.items():
        if isinstance(answer, str) or answer.decision in (CLEAR, UNRESOLVED):
            out[field] = answer
            continue
        try:
            if field == "period_start":
                _check_period(answer, line, rule, ancient=period_rule == R.D136)
            else:
                CHECKS[field](answer, line, rule)
        except AnswerError as exc:
            out[field] = str(exc)
        else:
            out[field] = answer
    return out
