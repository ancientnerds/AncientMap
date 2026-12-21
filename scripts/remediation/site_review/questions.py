"""The site review's question and the machine checks of its answer.

One question is `rules(...)` plus one packet (`packet.render`). The answer is one JSON object per site
with every aspect of `ASPECTS`; a plain "ok" stands for `{"status": "ok"}`. `check_answer` refuses an
answer unless every closed list holds, every quote stands in the packet or in the full article file
(`opus_audit/quotes.normalise`: whitespace and reference markers, nothing fuzzier) outside the words
it judges (for a field of the record: outside the record), every card claim stands in the card and
together they cover it, every sentence of the text is answered, a proposed type is one the map stores,
a proposed value is another than the one shown, a neighbour is one of the packet's, and "missing" is
said of exactly the empty fields.

A recorded round keeps the text it asked (its prompt files); a changed question is a new
`PROMPT_ID` with a text of its own, never an edit of this one.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve()
for _root in (str(_HERE.parents[3]), str(_HERE.parents[1])):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from identity import scope_judge as SJ  # noqa: E402 - the project's scope rule, as it is asked
from opus_audit import quotes as Q  # noqa: E402

from pipeline.normalizers.site_type import CANONICAL_TYPES  # noqa: E402
from pipeline.periods import PeriodError, epoch_band, states_period  # noqa: E402
from pipeline.utils.text import categorize_period  # noqa: E402

PROMPT_ID = "site-review-v1"
ROLE = "site_reviewer"
STAGE = "site-review"

OK, WRONG, UNCLEAR, MISSING = "ok", "wrong", "unclear", "missing"
NONE, SAME_PLACE = "none", "same_place"
IN, OUT = "in", "out"

#: Aspect -> the statuses an answer may give it, in the order the answer lists them.
ASPECTS: Mapping[str, tuple[str, ...]] = {
    "identity": (OK, WRONG, UNCLEAR),
    "name": (OK, WRONG, UNCLEAR),
    "site_type": (OK, WRONG, UNCLEAR, MISSING),
    "period": (OK, WRONG, UNCLEAR, MISSING),
    "location": (OK, WRONG, UNCLEAR),
    "source_url": (OK, WRONG, UNCLEAR, MISSING),
    "description": (OK, WRONG, UNCLEAR, MISSING),
    "card": (OK, WRONG, UNCLEAR, MISSING),
    "picture": (OK, WRONG, UNCLEAR, MISSING),
    "duplicate": (NONE, SAME_PLACE, UNCLEAR),
    "scope": (IN, OUT, UNCLEAR),
}
#: What a finding is called, whatever word its aspect uses.
FINDING: Mapping[str, str] = {
    WRONG: WRONG,
    SAME_PLACE: WRONG,
    OUT: WRONG,
    UNCLEAR: UNCLEAR,
    MISSING: MISSING,
}
#: The aspects whose field can be empty.
CAN_MISS = tuple(aspect for aspect, statuses in ASPECTS.items() if MISSING in statuses)

CONTRADICTED, NOT_IN_SOURCE, OTHER_PLACE = "contradicted", "not_in_source", "other_place"
REFERENT_LOST, HEDGE_LOST, STALE = "referent_lost", "hedge_lost", "stale"
NOT_ABOUT_SITE, BROKEN, MISLEADING = "not_about_site", "broken", "misleading"
SENTENCE_WHY = (
    CONTRADICTED,
    NOT_IN_SOURCE,
    OTHER_PLACE,
    REFERENT_LOST,
    HEDGE_LOST,
    STALE,
    NOT_ABOUT_SITE,
    BROKEN,
)
CLAIM_WHY = (CONTRADICTED, NOT_IN_SOURCE, OTHER_PLACE, HEDGE_LOST, MISLEADING)
PICTURE_WHY = (OTHER_PLACE, "not_the_site", "region_or_type", "unreadable")
#: The scope lane's verdicts that retire an entry, as the review names them.
SCOPE_WHY = tuple(verdict.lower() for verdict in SJ.RETIRING)
IDENTITY_PART = ("article", "item", "description", "card", "picture")
#: Reasons that rest on what a source says: they carry a quote whatever the status.
QUOTED_WHY = frozenset({CONTRADICTED, HEDGE_LOST, STALE})
#: A quote shorter than this proves nothing about a sentence.
MIN_QUOTE_CHARS = 8
PLACEHOLDER_TYPE = "Archaeological site"
NEEDS_WEB = "needs_web"
MAX_NEEDS_WEB = 6


class AnswerRefused(ValueError):
    """An answer the machine checks do not let through; `problems` names every one."""

    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = tuple(problems)


# ------------------------------------------------------------------------------------ the question
_RULES = """You review entries of the Ancient Nerds map of ancient sites ({prompt_id}). Each site has a \
packet: the record as the public page shows it, then what is on disk about the site. Decide, aspect by \
aspect, whether what the page shows is right. Your findings decide which repair lane works on which \
site: an error you miss stays online, a false alarm costs a repair run.

HOW TO JUDGE
- Judge only from the packet, the full article file it names and the picture sheet. No web, no other \
file, nothing from memory. What you know and do not find here goes into "{needs_web}" as a short claim \
worth checking, never into a finding.
- "wrong": the packet or the article file contradicts the value. It needs a "quote" that says so.
- "unclear": you cannot tell, or something is lost or unsupported. "missing": the field is empty, and \
only then.
- A "quote" is copied character by character from the packet or the article file (line breaks do not \
matter), at least {min_quote} characters, no "..." inside. It may not be the words you judge; for \
name, site_type, period, location and source_url that is the whole record at the top of the packet. \
The machine looks it up; an answer with a quote it cannot find is refused.
- Every status that is not ok carries a "detail": one short sentence that says what is wrong.
- Quotes listed under a sentence or under WHY THESE VALUES were found on the named page by code: they \
count as a source.
- Style, length and emphasis are not judged.

THE ASPECTS
identity: record, linked article, Wikidata item, text, card and picture are about one place. \
ok | wrong | unclear; "part" names what is about something else: {parts}. wrong when the \
article or the item is the modern town, a museum or the wider region and the record means one site in \
it. unclear when the article is a living town that treats the ancient place in one section. An article \
about the ancient place that also tells its later history is ok.
name: ok | wrong | unclear. wrong when it is the name of something else, misspelled or broken; give \
"proposed". Another spelling or language of the same name is ok.
site_type: ok | wrong | unclear | missing. ok when the type fits what the packet describes, even if a \
second type would fit too. wrong when the packet describes another kind of thing. The general \
"{placeholder}" is unclear when the packet names a kind that is in the list. Give "proposed", exactly \
one of: {types}.
period: ok | wrong | unclear | missing. The page shows a band, so judge the band: the time the place \
began must lie in it. A different year inside the band is ok, and so is one of several beginnings the \
packet gives. wrong when the packet puts the beginning into another band; give "proposed": the start \
year (BC negative), or the period word when your quote has it in English ("Iron Age"). unclear when \
nothing in the packet dates the place, or only something later or vague. For missing, give "proposed" \
and "quote" when the packet dates the place; when it does so only by a period word of another \
language, leave "proposed" out and say it in "detail".
location: point and country. ok | wrong | unclear. ok up to about 1 km from the item's or article's \
point, or inside a large or long site. wrong when the packet shows the point at another place or in \
another country; quote the distance or the place. unclear when the point is only that of the modern \
village, or 1 to 5 km off without a reason. No other point known: ok unless the texts contradict it.
source_url: ok | wrong | unclear | missing. wrong when the linked page is about something else or \
does not exist; unclear when the address is a home page, a search, a shop or a tour seller. A page you \
cannot read whose address names the site is ok.
description: missing, or "sentences" with every sentence by its number, and "coherent" (true when the \
sentences together make sense and tell what the place is; if false, say why in "detail"). A bare number \
means ok; otherwise {{"n", "status", "why", "quote", "detail"}}. why is one of:
  contradicted    a source says otherwise. Always wrong
  not_in_source   no quote under the sentence and no line of the article supports it. Always unclear, \
and only after you searched the full article file; "searched" lists the words you looked for
  other_place     it tells of another place, person or thing as if it were this site
  referent_lost   it starts with a pronoun or "the site" and what it means is gone
  hedge_lost      it states as settled what the source gives as a range, an estimate or a dispute; \
quote the source's wording
  stale           the source shows it is no longer true; quote it
  not_about_site  true, but not about this place or its past
  broken          cut off, garbled or without sense
A sentence "taken word for word" stands in its article: check the last six reasons, not whether it is \
supported.
card: missing, or "claims": every single claim of the card, each copied verbatim from it in whole \
words. Together they cover the card: only small words such as "it is" or "and the" may stay outside. A \
bare string means ok; otherwise {{"claim", "status", "why", "quote", "detail"}}. why: contradicted (wrong), \
not_in_source (unclear, with "searched"), other_place, hedge_lost, or misleading (true words that \
leave a false impression). The description counts as a source unless you found that sentence wrong. \
Look hard at numbers, dates, superlatives ("oldest", "only", "unique") and at what the place was used for.
picture: ok | wrong | unclear | missing. Look at the cell with the site's number. ok when it shows the \
site or remains of it. why: other_place; not_the_site (an object, map, plan, portrait, modern \
building or street); region_or_type (the landscape, the region or a similar site); unreadable. \
"seen" says what the picture shows. For wrong, quote the title or what the packet says about the site \
that the picture contradicts. An object or a plan of this very site is unclear, not wrong. A picture \
that is not local is judged by its title alone: ok when the title names the site, else unclear.
duplicate: none | same_place | unclear. same_place when a neighbour of the list is this very place \
under another name; "of" is its id. A part of a larger site, or a second monument beside it, is none.
scope: in | out | unclear. The map covers ancient sites up to the cutoff year in the packet's "scope" \
line. "why":
{scope}
medieval_subject is only for an entry whose "scope" line speaks of Byzantium, the Crusaders or the Norse.

ANSWER with one JSON list, one object per site in the order of the packets, nothing else. A plain \
value stands for a status without more to say. Example:
[{{"site_id": "0a1b...", "identity": "ok", "name": "ok", "site_type": "ok",
  "period": {{"status": "wrong", "proposed": -3700, "quote": "was inhabited around 3700", "detail": \
"The band is 5000 years too early."}},
  "location": "ok", "source_url": "ok",
  "description": {{"coherent": true, "sentences": [1, 2, {{"n": 3, "status": "unclear", "why": \
"hedge_lost", "quote": "perhaps built by", "detail": "The builder is only a guess."}}]}},
  "card": {{"claims": ["Two banks ring the hill", {{"claim": "the oldest fort in Wales", "status": \
"unclear", "why": "not_in_source", "searched": ["oldest", "earliest"], "detail": "No source ranks it."}}]}},
  "picture": {{"status": "wrong", "why": "not_the_site", "seen": "a street with parked cars", "quote": \
"Manchester Road, Deepcar", "detail": "A modern street, not the camp."}},
  "duplicate": "none", "scope": "in", "{needs_web}": []}}]
"""


def proposable_types(stored: Sequence[str]) -> list[str]:
    """The types a finding may propose: the canonical ones the map stores at a visible site, without
    the placeholder. The names the vocabulary merge of D25 emptied are canonical still, and no site
    carries them; offering them would bring them back."""
    return [t for t in CANONICAL_TYPES if t in set(stored) and t != PLACEHOLDER_TYPE]


def rules(types: Sequence[str]) -> str:
    """The question's text ahead of the packet: the same for every site of a round."""
    scope = "\n".join(
        f"  {verdict.lower():<17} out when the answer is yes: {SJ.QUESTIONS[verdict]}"
        for verdict in SJ.RETIRING
    )
    return _RULES.format(
        prompt_id=PROMPT_ID,
        needs_web=NEEDS_WEB,
        min_quote=MIN_QUOTE_CHARS,
        parts=", ".join(IDENTITY_PART),
        placeholder=PLACEHOLDER_TYPE,
        types="; ".join(types),  # one of them holds a comma
        scope=scope,
    )


# ------------------------------------------------------------------------------------ the checks
@dataclass(frozen=True)
class Subject:
    """What the checks need to know of one asked site: the record's values and the texts a quote may
    stand in (the packet and, when the packet cuts it, the full article)."""

    site_id: str
    name: str
    site_type: str | None
    country: str | None
    band: str | None
    sentences: tuple[str, ...]
    card: str | None
    empty: frozenset[str]
    neighbours: tuple[str, ...]
    types: tuple[str, ...]
    #: Whether the label rule asks for a medieval Old World subject (`dates.label_borderline`).
    borderline: bool
    #: The record's block of the packet: no source for the fields it shows.
    record: str
    texts: tuple[str, ...]


@dataclass
class _Check:
    subject: Subject
    problems: list[str] = field(default_factory=list)
    _texts: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        self._texts = tuple(Q.normalise(text) for text in self.subject.texts)

    def say(self, where: str, problem: str) -> None:
        self.problems.append(f"{where}: {problem}")

    def quote(self, where: str, entry: Mapping[str, Any], judged: str | None = None) -> None:
        """The entry's quote stands in one of the texts, outside the words it judges."""
        value = entry.get("quote")
        if not isinstance(value, str) or len(Q.normalise(value)) < MIN_QUOTE_CHARS:
            self.say(where, f"needs a quote of at least {MIN_QUOTE_CHARS} characters")
            return
        wanted = Q.normalise(value)
        own = Q.normalise(judged) if judged else None
        texts = [text.replace(own, "\n") if own else text for text in self._texts]
        if any(wanted in text for text in texts):
            return
        if any(wanted in text for text in self._texts):
            self.say(where, f"the quote {value[:60]!r} is the text it judges, not a source")
            return
        self.say(where, f"the quote is not in the packet or the article file: {self._hint(wanted)}")

    def _hint(self, wanted: str) -> str:
        from quote_check import hint  # here: it loads the web client the review never uses

        near = hint(wanted, [("text", text) for text in self._texts])
        return (
            f"found up to {near['quote_found_up_to'][-60:]!r}, the text goes on "
            f"{near['page_continues_with'][:60]!r}, your quote {near['quote_continues_with'][:60]!r}"
        )

    def entry(self, where: str, value: Any, statuses: Sequence[str]) -> dict[str, Any] | None:
        """An aspect's answer as an object with a status of its list."""
        if isinstance(value, str):
            value = {"status": value}
        if not isinstance(value, dict) or value.get("status") not in statuses:
            self.say(where, f"needs a status of {list(statuses)}")
            return None
        return dict(value)

    def keys(self, where: str, entry: Mapping[str, Any], allowed: Sequence[str]) -> None:
        extra = sorted(set(entry) - {"status", "detail", "quote", *allowed})
        if extra:
            self.say(where, f"unknown keys {extra}")

    def finding(
        self,
        where: str,
        entry: Mapping[str, Any],
        why: Sequence[str] = (),
        judged: str | None = None,
    ) -> None:
        """The rules every finding keeps: a detail, a reason of its list, and the quote."""
        status = entry["status"]
        if not str(entry.get("detail") or "").strip():
            self.say(where, "needs a detail")
        reason = entry.get("why")
        if why and reason not in why:
            self.say(where, f"needs a why of {list(why)}")
            return
        if reason == CONTRADICTED and status != WRONG:
            self.say(where, "contradicted is always wrong")
        if reason == NOT_IN_SOURCE:
            searched = entry.get("searched")
            if status != UNCLEAR:
                self.say(where, "not_in_source is always unclear")
            if not isinstance(searched, list) or not [s for s in searched if str(s).strip()]:
                self.say(where, "not_in_source needs searched, the words you looked for")
        if FINDING[status] == WRONG or reason in QUOTED_WHY or entry.get("quote") is not None:
            self.quote(where, entry, judged)


def _identity(check: _Check, entry: dict[str, Any]) -> None:
    check.keys("identity", entry, ("part",))
    if entry["status"] != OK:
        check.finding("identity", entry)
        if entry.get("part") not in IDENTITY_PART:
            check.say("identity", f"needs a part of {list(IDENTITY_PART)}")


def _name(check: _Check, entry: dict[str, Any]) -> None:
    check.keys("name", entry, ("proposed",))
    proposed = Q.normalise(str(entry.get("proposed") or ""))
    if entry["status"] != OK:
        check.finding("name", entry, judged=check.subject.record)
    if entry["status"] == WRONG and not proposed:
        check.say("name", "wrong needs the proposed name")
    if proposed and proposed == Q.normalise(check.subject.name):
        check.say("name", f"{proposed!r} is the name the site has")


def _site_type(check: _Check, entry: dict[str, Any]) -> None:
    check.keys("site_type", entry, ("proposed",))
    proposed = entry.get("proposed")
    if entry["status"] in (WRONG, UNCLEAR):
        check.finding("site_type", entry, judged=check.subject.record)
    if entry["status"] == WRONG and proposed is None:
        check.say("site_type", "wrong needs the proposed type")
    if proposed is not None and proposed not in check.subject.types:
        check.say("site_type", f"{proposed!r} is not a type of the list")
    if proposed is not None and proposed == check.subject.site_type:
        check.say("site_type", f"{proposed!r} is the type the site has")
    if proposed is not None and entry["status"] == MISSING:
        check.quote("site_type", entry, check.subject.record)


def _period(check: _Check, entry: dict[str, Any]) -> None:
    check.keys("period", entry, ("proposed",))
    proposed, status = entry.get("proposed"), entry["status"]
    if status in (WRONG, UNCLEAR):
        check.finding("period", entry, judged=check.subject.record)
    if proposed is None:
        if status == WRONG:
            check.say("period", "wrong needs the proposed start year or period word")
        return
    if status == MISSING:
        check.quote("period", entry, check.subject.record)
    if isinstance(proposed, int) and not isinstance(proposed, bool):
        band = categorize_period(proposed)
    elif isinstance(proposed, str):
        try:
            band = epoch_band(proposed, country=check.subject.country).label
        except PeriodError as exc:
            check.say("period", f"{exc}; give the start year instead")
            return
        if not states_period(str(entry.get("quote") or ""), proposed):
            check.say("period", f"the quote does not name the period {proposed!r} in English")
    else:
        check.say("period", "proposed is a year (BC negative) or a period word")
        return
    entry["proposed_band"] = band
    if status == WRONG and band == check.subject.band:
        check.say("period", f"{proposed!r} lies in the band the page shows ({band}): that is ok")


def _plain(check: _Check, aspect: str, entry: dict[str, Any]) -> None:
    check.keys(aspect, entry, ())
    if entry["status"] in (WRONG, UNCLEAR):
        check.finding(aspect, entry, judged=check.subject.record)


def _derived(check: _Check, where: str, entry: dict[str, Any], status: str) -> None:
    """The status of a text follows from its parts; one the answer gives must agree."""
    said = entry.get("status")
    if said is not None and said != status:
        check.say(where, f"says {said!r}, but its parts make it {status!r}")
    entry["status"] = status


def _worst(parts: Sequence[Mapping[str, Any]]) -> str:
    statuses = {part["status"] for part in parts}
    return WRONG if WRONG in statuses else UNCLEAR if UNCLEAR in statuses else OK


def _description(check: _Check, value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict) or not isinstance(value.get("sentences"), list):
        check.say("description", "needs sentences, one entry per sentence")
        return None
    entry = dict(value)
    check.keys("description", entry, ("sentences", "coherent"))
    texts = check.subject.sentences
    parts: list[dict[str, Any]] = []
    for given in entry["sentences"]:
        part = {"n": given, "status": OK} if isinstance(given, int) else given
        number = part.get("n") if isinstance(part, dict) else None
        if not isinstance(number, int) or not 1 <= number <= len(texts):
            check.say("description", f"{given!r} is not one of the {len(texts)} sentences")
            continue
        where = f"description sentence {number}"
        part = check.entry(where, part, (OK, WRONG, UNCLEAR))
        if part is None:
            continue
        check.keys(where, part, ("n", "why", "searched"))
        if part["status"] != OK:
            check.finding(where, part, SENTENCE_WHY, judged=texts[number - 1])
            part["text"] = texts[number - 1]
        parts.append(part)
    numbers = sorted(part["n"] for part in parts)
    if numbers != list(range(1, len(texts) + 1)):
        check.say("description", f"answers sentences {numbers}, the text has 1 to {len(texts)}")
    if not isinstance(entry.get("coherent"), bool):
        check.say("description", "needs coherent, true or false")
    status = _worst(parts)
    if entry.get("coherent") is False:
        status = UNCLEAR if status == OK else status
        if not str(entry.get("detail") or "").strip():
            check.say("description", "coherent false needs a detail")
    entry["sentences"] = parts
    _derived(check, "description", entry, status)
    return entry


_WORD = re.compile(r"\w+")
#: The words a card's claims may leave out: they say nothing by themselves. No negation, number or
#: hedge is one ("not", "one", "perhaps", "only").
_LINKING = frozenset(
    """a an the and or but as that which who whose where when while this these those it its he his
    she her they their them there here is are was were be been has have had do does did of in on at by
    to from for with into onto over under s""".split()
)


def _whole(claim: str) -> re.Pattern[str]:
    """The claim where it neither begins nor ends inside a word or a number."""
    return re.compile(rf"(?<!\w){re.escape(claim)}(?!\w)")


def _uncovered(card: str, claims: Sequence[str]) -> list[str]:
    """The stretches of a card no claim covers, without those of linking words alone."""
    covered = bytearray(len(card))
    for claim in claims:
        for hit in _whole(claim).finditer(card):
            covered[hit.start() : hit.end()] = b"\x01" * len(claim)
    left = "".join("\n" if done else char for char, done in zip(card, covered, strict=True))
    return [
        stretch.strip()
        for stretch in left.split("\n")
        if any(word not in _LINKING for word in _WORD.findall(stretch.casefold()))
    ]


def _card(check: _Check, value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict) or not isinstance(value.get("claims"), list):
        check.say("card", "needs claims, every claim of the card")
        return None
    entry = dict(value)
    check.keys("card", entry, ("claims",))
    card = Q.normalise(check.subject.card or "")
    parts: list[dict[str, Any]] = []
    read: list[str] = []
    for given in entry["claims"]:
        part = {"claim": given, "status": OK} if isinstance(given, str) else given
        claim = part.get("claim") if isinstance(part, dict) else None
        text = Q.normalise(claim) if isinstance(claim, str) else ""
        if not text or not _whole(text).search(card):
            check.say("card", f"the claim {str(claim)[:80]!r} is not in the card in whole words")
            continue
        where = f"card claim {text[:40]!r}"
        part = check.entry(where, part, (OK, WRONG, UNCLEAR))
        if part is None:
            continue
        check.keys(where, part, ("claim", "why", "searched"))
        if part["status"] != OK:
            check.finding(where, part, CLAIM_WHY, judged=check.subject.card)
        read.append(text)
        parts.append(part)
    for stretch in _uncovered(card, read):
        check.say("card", f"no claim covers {stretch[:80]!r}")
    entry["claims"] = parts
    _derived(check, "card", entry, _worst(parts))
    return entry


def _picture(check: _Check, entry: dict[str, Any]) -> None:
    check.keys("picture", entry, ("why", "seen"))
    if entry["status"] in (WRONG, UNCLEAR):
        check.finding("picture", entry, PICTURE_WHY)
        if not str(entry.get("seen") or "").strip():
            check.say("picture", "needs seen, what the picture shows")


def _duplicate(check: _Check, entry: dict[str, Any]) -> None:
    check.keys("duplicate", entry, ("of",))
    if entry["status"] == NONE:
        return
    check.finding("duplicate", entry)
    given = str(entry.get("of") or "")
    found = [n for n in check.subject.neighbours if len(given) >= 8 and n.startswith(given)]
    if len(found) != 1:
        check.say("duplicate", f"of {given!r} is not the id of one listed neighbour")
        return
    entry["of"] = found[0]


def _scope(check: _Check, entry: dict[str, Any]) -> None:
    check.keys("scope", entry, ("why",))
    if entry["status"] != IN:
        check.finding("scope", entry, SCOPE_WHY)
        if entry.get("why") == SJ.MEDIEVAL_SUBJECT.lower() and not check.subject.borderline:
            check.say("scope", "medieval_subject is not for this entry: its region decides it")


_SIMPLE = {
    "identity": _identity,
    "name": _name,
    "site_type": _site_type,
    "period": _period,
    "picture": _picture,
    "duplicate": _duplicate,
    "scope": _scope,
}


def check_answer(answer: Any, subject: Subject) -> dict[str, Any]:
    """The answer with every aspect as an object, or `AnswerRefused` naming every problem."""
    check = _Check(subject)
    if not isinstance(answer, dict):
        raise AnswerRefused(["the answer is not a JSON object"])
    if answer.get("site_id") != subject.site_id:
        check.say("site_id", f"{answer.get('site_id')!r} is not {subject.site_id}")
    extra = sorted(set(answer) - {"site_id", NEEDS_WEB, *ASPECTS})
    if extra:
        check.say("answer", f"unknown keys {extra}")
    out: dict[str, Any] = {}
    for aspect, statuses in ASPECTS.items():
        if aspect not in answer:
            check.say(aspect, "is not answered")
            continue
        value = answer[aspect]
        said = value.get("status") if isinstance(value, dict) else value
        if (said == MISSING) != (aspect in subject.empty):
            check.say(
                aspect,
                "the field is empty: the status is missing"
                if aspect in subject.empty
                else "the field is filled: it is not missing",
            )
            continue
        if aspect in ("description", "card") and said != MISSING:
            parsed = (_description if aspect == "description" else _card)(check, value)
            if parsed is not None:
                out[aspect] = parsed
            continue
        entry = check.entry(aspect, value, statuses)
        if entry is None:
            continue
        judge = _SIMPLE.get(aspect)
        if judge is None:
            _plain(check, aspect, entry)
        else:
            judge(check, entry)
        out[aspect] = entry
    web = answer.get(NEEDS_WEB)
    if (
        not isinstance(web, list)
        or len(web) > MAX_NEEDS_WEB
        or not all(isinstance(claim, str) and claim.strip() for claim in web)
    ):
        check.say(
            NEEDS_WEB, f"is a list of at most {MAX_NEEDS_WEB} claims (empty when there are none)"
        )
    if check.problems:
        raise AnswerRefused(check.problems)
    return {"aspects": out, NEEDS_WEB: web}


def finding_status(entry: Mapping[str, Any]) -> str | None:
    """`wrong`, `unclear` or `missing` for an aspect that needs work, `None` for one that does not."""
    return FINDING.get(entry["status"])
