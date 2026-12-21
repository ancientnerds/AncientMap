"""The answers of lane WN's second contract (decision O32 of 2026-12-21): write, repair, verify, judge.

The first contract (`answers.parse_write`, runs exported before 2026-12-21) let a writer state one
page's figure as settled and let one doubt clear a whole text; both December pilots failed on that.
Here the shape of an answer carries what the rules need, so that code can hold it:

* **write** (`parse_write`): `{site_id, name, sentences, note}`; `name` is what the text calls the
  site, sentence 1 carries it and no figure; each sentence `{text, quotes, attributed_to, note}`. A
  sentence with a figure (a digit, a century, a millennium; the name's own digits aside) rests on two
  independent pages or names in its own words who says so (`attributed_to`);
* **repair** (`parse_revise`): `{site_id, withdraw, name, changes, note}`; only the objected sentences
  are revised or deleted, a direct neighbour may be adjusted, and every other sentence is the source's
  own, put back by code - an agent cannot touch a confirmed sentence by accident;
* **verify** (`parse_verify`): the first contract's verdicts with `proposed`, the wording the sources
  support, on each objection; an incoherent text always names the broken sentence;
* **judge** (`parse_judge`): the first contract's verdicts with `coherent_without`, whether the text
  still reads once every sentence not called SUPPORTED is gone.

`publish_problem` is the one rule of what may be published: at least `wc4.MIN_PUBLISHED` sentences, one
of which names the site. Whether it reads as one text is the judge's answer.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from acceptance.answers import AnswerError, load_object
from phase4 import licences, wc4

from wc import answers as A

MIN_SENTENCES = wc4.MIN_PUBLISHED
#: What the question asks for where the sources carry it, and the most the parser takes.
WANTED_SENTENCES = 4
MAX_SENTENCES = 8
MAX_NAME_CHARS = 120
MAX_HOLDER_CHARS = 120

WRITE_KEYS = frozenset({"site_id", "name", "sentences", "note"})
WRITTEN_KEYS = frozenset({"text", "quotes", "attributed_to", "note"})
REVISE_KEYS = frozenset({"site_id", "withdraw", "name", "changes", "note"})
CHANGE_KEYS = frozenset({"n", "action", "text", "quotes", "attributed_to", "note"})
VERIFY_KEPT_KEYS = A.JUDGE_KEPT_KEYS | {"proposed"}
JUDGE_KEYS = A.JUDGE_KEYS | {"coherent_without"}
REVISE, ADJUST, DELETE = "revise", "adjust", "delete"
ACTIONS = (REVISE, ADJUST, DELETE)

#: A figure code can see. Spelled-out numbers, superlatives, name origins and causes are the
#: verifier's and the judge's to hold; the question asks the same of them.
_FIGURE = re.compile(r"\d|\bcentur(?:y|ies)\b|\bmillenni(?:um|a)\b", re.IGNORECASE)
_WIKIMEDIA = ("wikipedia.org", "wikidata.org", "wikimedia.org")
#: Second-level labels that are no organisation's name (`cadw.gov.wales` needs none, `x.gov.uk` does).
_PUBLIC_LABELS = frozenset("ac co com edu gob gouv gov gub nic nom org net".split())


# ------------------------------------------------------------------------------ names and figures
def _plain(text: str) -> str:
    """Case, accents and punctuation aside: how a name is found in a sentence."""
    decomposed = unicodedata.normalize("NFKD", text)
    bare = "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()
    return " ".join(re.findall(r"\w+", bare))


def names_site(sentence: str, name: str) -> bool:
    """Does the sentence carry the name (whole words; case, accents and punctuation aside)?"""
    return f" {_plain(name)} " in f" {_plain(sentence)} "


def has_figure(sentence: str, names: Sequence[str]) -> bool:
    """Does the sentence state a figure, the digits of the site's own names aside?"""
    rest = sentence
    for name in sorted((n for n in names if n), key=len, reverse=True):
        rest = re.sub(re.escape(name), " ", rest, flags=re.IGNORECASE)
    return _FIGURE.search(rest) is not None


def witness(url: str) -> str:
    """Whose page it is, for the two-witness rule: every Wikimedia page is one witness, and so are
    all the hosts of one organisation (`lugares.inah.gob.mx` and `www.inah.gob.mx`)."""
    host = licences.host_of(url)
    if any(host == domain or host.endswith("." + domain) for domain in _WIKIMEDIA):
        return "wikimedia"
    labels = host.split(".")
    if len(labels) > 2 and len(labels[-1]) == 2 and labels[-2] in _PUBLIC_LABELS:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def publish_problem(sentences: Sequence[str], name: str | None) -> str | None:
    """Why these sentences are no publishable text (`None`: they are)."""
    if len(sentences) < wc4.MIN_PUBLISHED:
        return "too-short"
    if not name or not any(names_site(sentence, name) for sentence in sentences):
        return "no-sentence-names-the-site"
    return None


# ------------------------------------------------------------------------------ the draft
@dataclass(frozen=True)
class DraftSentence:
    """One sentence of a written or repaired text: its words, its quotes, whose claim it reports
    (`attributed_to`, words of the sentence itself) and the writer's note."""

    text: str
    quotes: tuple[wc4.Quote, ...]
    attributed_to: str | None
    note: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "quotes": [quote.to_dict() for quote in self.quotes],
            "attributed_to": self.attributed_to,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> DraftSentence:
        return cls(
            text=data["text"],
            quotes=tuple(wc4.Quote(**quote) for quote in data["quotes"]),
            attributed_to=data["attributed_to"],
            note=data["note"],
        )


@dataclass(frozen=True)
class Draft:
    """A written or repaired text: what it calls the site and its sentences (none: the site stays as
    it is)."""

    name: str | None
    sentences: tuple[DraftSentence, ...]
    note: str

    def as_check(self) -> tuple[A.SentenceAnswer, ...]:
        """The sentences as lane WC's check answer (`answers.WriteAnswer.as_check`)."""
        return tuple(
            A.SentenceAnswer(n, wc4.Verdict.KEEP, None, None, s.quotes, s.note)
            for n, s in enumerate(self.sentences, start=1)
        )

    def to_row(self, site_id: str) -> dict[str, Any]:
        """The run's `DRAFTS.jsonl` row: `called` is the name the text uses."""
        return {
            "site_id": site_id,
            "called": self.name,
            "sentences": [s.text for s in self.sentences],
            "drafted": [s.to_dict() for s in self.sentences],
            "note": self.note,
        }


def _holder(value: Any, sentence: str, where: str) -> str | None:
    if value is None:
        return None
    holder = A._text(value, f"{where}: attributed_to", limit=MAX_HOLDER_CHARS).strip()
    if holder not in sentence:
        raise AnswerError(
            f"{where}: attributed_to {holder!r} does not stand in the sentence - the sentence itself "
            "says whose claim it is"
        )
    if "wikipedia" in holder.casefold() or "wikidata" in holder.casefold():
        raise AnswerError(
            f"{where}: a claim is attributed to the person or institution that made it, never to "
            "Wikipedia or Wikidata"
        )
    return holder


def _sentence(item: Mapping[str, Any], number: int, names: Sequence[str]) -> DraftSentence:
    """One new sentence: the first contract's rules (`answers._written`) and the two-witness rule."""
    where = f"sentence {number}"
    body = A._written({key: item[key] for key in A.WRITTEN_KEYS}, number)
    holder = _holder(item["attributed_to"], body.text, where)
    witnesses = {witness(quote.url) for quote in body.quotes}
    if has_figure(body.text, names) and holder is None and len(witnesses) < 2:
        raise AnswerError(
            f"{where}: it states a figure on one witness ({', '.join(sorted(witnesses))}) - quote a "
            "second independent page, name in the sentence who says so (attributed_to), or leave the "
            "figure out"
        )
    return DraftSentence(body.text, body.quotes, holder, body.note)


def _name(value: Any) -> str:
    return A._text(value, "name", limit=MAX_NAME_CHARS).strip()


def _whole(name: str, sentences: Sequence[DraftSentence], names: Sequence[str], note: str) -> Draft:
    """The text as one: its length, sentence 1, no sentence twice, and the split back."""
    if not MIN_SENTENCES <= len(sentences) <= MAX_SENTENCES:
        raise AnswerError(
            f"{len(sentences)} sentences; a text has {MIN_SENTENCES} to {MAX_SENTENCES}, or none when "
            "no reputable page supports that many"
        )
    texts = [sentence.text for sentence in sentences]
    if not names_site(texts[0], name):
        raise AnswerError(f"sentence 1 does not carry the name {name!r} the answer gives")
    if has_figure(texts[0], names):
        raise AnswerError(
            "sentence 1 carries a figure: it says what the place is and where, nothing else"
        )
    if len({text.casefold() for text in texts}) != len(texts):
        raise AnswerError("a sentence is written twice")
    try:
        again = wc4.checked_sentences(" ".join(texts))
    except wc4.WcError as exc:
        raise AnswerError(f"the sentences together: {exc}") from None
    if again != tuple(texts):
        raise AnswerError(
            "the sentences do not split back into themselves as one text - rephrase the one that "
            "ends on an abbreviation or runs into the next"
        )
    return Draft(name, tuple(sentences), note)


def _object(text: str, keys: frozenset[str], site_id: str) -> dict[str, Any]:
    data = load_object(text, keys)
    if data["site_id"] != site_id:
        raise AnswerError(f"the answer names site {data['site_id']!r}, the question {site_id}")
    return data


def _keys(item: Any, keys: frozenset[str], what: str) -> None:
    if not isinstance(item, dict) or set(item) != keys:
        found = sorted(item) if isinstance(item, dict) else item
        raise AnswerError(f"{what} carries {found!r}, not {sorted(keys)}")


def parse_write(text: str, *, site_id: str, stored_names: Sequence[str]) -> Draft:
    """A write answer: no sentence (`name` null), or `MIN_SENTENCES` to `MAX_SENTENCES` of them.
    `stored_names` are the names the database has: their digits are no figure."""
    data = _object(text, WRITE_KEYS, site_id)
    items = data["sentences"]
    if not isinstance(items, list):
        raise AnswerError("sentences is not a list")
    note = A._text(data["note"], "note", limit=A.MAX_NOTE_CHARS)
    if not items:
        if data["name"] is not None:
            raise AnswerError("an answer without sentences names nothing (name is null)")
        return Draft(None, (), note)
    name = _name(data["name"])
    names = [name, *stored_names]
    for number, item in enumerate(items, start=1):
        _keys(item, WRITTEN_KEYS, f"sentence {number}")
    written = [_sentence(item, number, names) for number, item in enumerate(items, start=1)]
    return _whole(name, written, names, note)


# ------------------------------------------------------------------------------ the repair
def parse_revise(
    text: str, *, site_id: str, repair: Mapping[str, Any], stored_names: Sequence[str]
) -> Draft:
    """A repair answer over the text the question showed (`repair`: `called`, `sentences`,
    `objections`), as the whole new text. A sentence no objection names stays word for word, put back
    by code; only a neighbour of an objected one may be `adjust`ed. An objection to the text as a
    whole (`n` null: it does not read as one) opens every sentence, because it names none."""
    data = _object(text, REVISE_KEYS, site_id)
    note = A._text(data["note"], "note", limit=A.MAX_NOTE_CHARS)
    if not isinstance(data["withdraw"], bool) or not isinstance(data["changes"], list):
        raise AnswerError("withdraw is true or false, changes is a list")
    if data["withdraw"]:
        if data["changes"] or data["name"] is not None:
            raise AnswerError("a withdrawn text has no changes and no name (changes [], name null)")
        return Draft(None, (), note)
    source = [DraftSentence.from_dict(item) for item in repair["sentences"]]
    objected = {o["n"] for o in repair["objections"] if o["n"] is not None}
    whole = any(o["n"] is None for o in repair["objections"])
    numbers = []
    for item in data["changes"]:
        _keys(item, CHANGE_KEYS, "a change")
        numbers.append(item["n"])
    if any(isinstance(n, bool) or not isinstance(n, int) for n in numbers) or (
        numbers != sorted(set(numbers)) or any(not 1 <= n <= len(source) for n in numbers)
    ):
        raise AnswerError(
            f"changes name sentences {numbers}: ascending numbers in 1..{len(source)}"
        )
    unanswered = sorted(objected - set(numbers))
    if unanswered:
        raise AnswerError(f"S{unanswered}: an objected sentence is revised or deleted")
    if not numbers:
        raise AnswerError("the objection to the whole text is answered by at least one change")
    name = _name(data["name"])
    names = [name, *stored_names]
    out: list[DraftSentence | None] = list(source)
    for item in data["changes"]:
        out[item["n"] - 1] = _change(
            item, source[item["n"] - 1], objected=objected, whole=whole, names=names
        )
    return _whole(name, [s for s in out if s is not None], names, note)


def _change(
    item: Mapping[str, Any],
    old: DraftSentence,
    *,
    objected: set[int],
    whole: bool,
    names: Sequence[str],
) -> DraftSentence | None:
    n, action = item["n"], item["action"]
    where = f"S{n}"
    if action not in ACTIONS:
        raise AnswerError(f"{where}: action {action!r} is not one of {list(ACTIONS)}")
    if action == ADJUST:
        if n in objected:
            raise AnswerError(f"{where}: an objected sentence is revised or deleted, not adjusted")
        if not whole and not {n - 1, n + 1} & objected:
            raise AnswerError(
                f"{where}: only a direct neighbour of an objected sentence is adjusted"
            )
    elif n not in objected and not whole:
        raise AnswerError(f"{where}: no objection names it - it stays as it is")
    if action == DELETE:
        if item["text"] is not None or item["quotes"] != [] or item["attributed_to"] is not None:
            raise AnswerError(f"{where}: a deleted sentence has no text, quotes or attribution")
        A._text(item["note"], f"{where}: note", limit=A.MAX_NOTE_CHARS)
        return None
    new = _sentence(item, n, names)
    if new.text == old.text and {q.quote for q in new.quotes} <= {q.quote for q in old.quotes}:
        raise AnswerError(
            f"{where}: the same words on the same quotes answer no objection - revise it, or keep the "
            "words and give a new quote that answers the objection"
        )
    return new


# ------------------------------------------------------------------------------ verify and judge
@dataclass(frozen=True)
class Verified:
    """A verifier's answer and, by K number, the wording it proposes for a sentence it objects to."""

    answer: A.VerifyAnswer
    proposed: dict[int, str]


def parse_verify(text: str, *, site_id: str, kept: int) -> Verified:
    """The first contract's verifier answer (`answers.verify_of`) with `proposed` on each sentence:
    null for a SUPPORTED one, else null or the wording the sources support. An incoherent text names
    the broken sentence: no text is cleared on a doubt nobody can place."""
    data = _object(text, A.VERIFY_KEYS, site_id)
    items = data["kept"]
    if not isinstance(items, list):
        raise AnswerError("kept is not a list")
    proposed: dict[int, str] = {}
    bare = []
    for item in items:
        _keys(item, VERIFY_KEPT_KEYS, "a kept item")
        bare.append({key: value for key, value in item.items() if key != "proposed"})
        if item["proposed"] is None:
            continue
        where = f"K{item['k']}: proposed"
        if item["verdict"] == wc4.SUPPORTED:
            raise AnswerError(f"{where}: a SUPPORTED sentence needs no other wording (null)")
        proposed[item["k"]] = A._text(item["proposed"], where, limit=A.MAX_SENTENCE_CHARS)
    answer = A.verify_of({**data, "kept": bare}, site_id=site_id, kept=kept)
    if not answer.coherent and not answer.broken:
        raise AnswerError("an incoherent text names the sentence that broke (broken is not [])")
    return Verified(answer, proposed)


def parse_judge(text: str, *, site_id: str, kept: int, dropped: int) -> A.JudgeAnswer:
    """The first contract's judge answer (`answers.judge_of`) with `coherent_without`: the coherence of
    the text less every sentence not called SUPPORTED - which is `coherent` itself where all are."""
    data = _object(text, JUDGE_KEYS, site_id)
    without = data["coherent_without"]
    if not isinstance(without, bool):
        raise AnswerError("coherent_without is true or false")
    answer = A.judge_of(
        {key: value for key, value in data.items() if key != "coherent_without"},
        site_id=site_id,
        kept=kept,
        dropped=dropped,
    )
    if all(item.verdict == wc4.SUPPORTED for item in answer.kept) and without != answer.coherent:
        raise AnswerError(
            "every sentence is SUPPORTED, so nothing is taken out: coherent_without is coherent"
        )
    return replace(answer, coherent_without=without)
