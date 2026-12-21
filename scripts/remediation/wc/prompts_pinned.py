"""The frozen texts of decision O33 (2026-12-21): the check, the verification and the judge of a text
whose sentences were copied from a pinned Wikipedia article (Phase 4's lanes W and S), and the way a
site-list run shows what the offline site review noted.

Why they exist: under the texts of `prompts.py` and `prompts_sonnet.py` such a sentence stays only when a
second, independent source supports every claim in it. That kept 32 % of the sentences of these texts,
although most of the lost ones were what the article says. And their question told every agent that a web
check had found an error, which was true of the first runs only. Here the pinned article carries its own
sentences, and a sentence goes only when a source contradicts it, when it is about another place, or
when it has lost its referent (`wc4.pinned_problems` holds the build and the writer to it).

The texts of the finished runs stay as they are; a site-list run exported from 2026-12-21 on names the
rule in `POPULATION.json` and in each site (`cli.LIST_RULE`). The verifier's, the judge's and the briefs'
texts are derived from the old ones by exact replacements (`prompts_sonnet._derive`). Every text is pinned
by a byte hash in `tests/remediation/test_texts2.py`.
"""

from __future__ import annotations

from wc import prompts as P
from wc import prompts_sonnet as P2

#: `ORIGINS` of a site-list run under the rule: what the text is, and no claim about any check of it.
ORIGIN = (
    "The description was assembled in 2026 by an AI system from sentences of the article revision(s) "
    "named below."
)
#: One line per pinned source of the text's provenance.
SOURCE_LINE = "- {url} (revision {revid}, read {read})\n"

#: The rule itself, one text for the checker, the verifier and the judge.
RULE = """\
THE RULE FOR THIS TEXT. Its sentences were copied from the pinned article below, so the article is \
their source, and that no second source repeats a sentence is no reason to remove it. A sentence of \
this text is removed for one of three reasons only:
- a source contradicts it: a reputable page states something incompatible with the sentence as it is \
worded - another date, count, place or identity outside the sentence's own hedge, or that a matter the \
sentence gives as settled is disputed - or the article itself says otherwise elsewhere;
- it is about another place: a namesake, the modern town, the region, a museum, a neighbouring site;
- it has lost its referent: it speaks of something ("it", "the later phase", "these") that this text \
does not name.
The first two need a verbatim quote that shows it; without one the sentence stays. A rounding, an \
overlapping range, another spelling, the same fact in other words, and a page that merely leaves the \
fact out are no contradiction.
PINNED ARTICLE (the permalink opens exactly the revision the sentences were copied from)
{sources}"""

# ------------------------------------------------------------------ what the site review noted
#: What was noted about the text (`review-defects`, `DESCRIPTION_DEFECTS` lines), in place of
#: `prompts_sonnet.DEFECTS_HEAD`, which reports a web check of every line: here only a line that says so
#: (`WEB_LINE`) had one.
REVIEW_HEAD = (
    "WHAT WAS NOTED ABOUT THIS TEXT. An agent read it offline, against the stored record and the cached "
    "article, without any web check; a point that comes from a web check says so in its line. A note may "
    "be mistaken and is no verdict:\n"
)
REVIEW_TAIL = (
    "SETTLE EACH ONE YOURSELF on the web, and say in the sentence's note what you found. A note that "
    "is tied to no sentence is checked against every sentence.\n\n"
)
#: `{where}` as in `DEFECT_LINE`; `{read}` is empty or `REVIEW_READ`.
REVIEW_LINE = "{where}: {claim}{read}\n"
REVIEW_READ = ' - it read: "{quote}"'
#: A claim of a web check beside them (a card run's `DESCRIPTION_DEFECTS.jsonl`).
WEB_LINE = (
    '{where}: a web check took this claim to be contradicted: "{claim}" - page {url} says: "{quote}" '
    "(code {found} this quote on that page)\n"
)


# ------------------------------------------------------------------ the check
def _between(text: str, start: str, end: str) -> str:
    """The part of an old template from `start` up to `end`, both of which must occur once."""
    if text.count(start) != 1 or text.count(end) != 1:
        raise ImportError(f"the old template no longer holds {start!r} and {end!r} once")
    return text[text.index(start) : text.index(end)]


#: Rules 2 to 4 of the old check question: which source counts, how a quote is copied and fetched.
_QUOTING = _between(P.CHECK_QUESTION, "2. A source is reputable", '5. "remove" (KEEP_TRIMMED only)')

CHECK_QUESTION = (
    """\
You check one site description of the Ancient Nerds archaeology database sentence by sentence. \
{origin} It is shown on the public page of the site. You research on the web yourself.

THE SITE (identify it by these values; a namesake elsewhere is another site)
{site}

"""
    + RULE
    + """
THE SENTENCES (as served, citation markers removed)
{sentences}
{reask}
{defects}DECIDE, for each of the sentences {asked}, exactly one of:
- KEEP: none of the three reasons holds. Give 1 to 4 quotes that together carry its claims: from the \
pinned article (its permalink above is a page you may quote) or from another reputable page.
- DROP: give the reason "contradicted" or "other-place", each with at least one quote that shows it, \
or "referent-lost" (no quote; the note names what is missing).
No sentence of this text is trimmed: its words are the article's.

RULES
1. Look for what contradicts each sentence before you keep it: every name, number, date, measurement, \
attribution, superlative and stated fact, and every word that puts it in the present. Read the whole \
passage of the article the sentence came from, and the rest of the article, for a statement that \
says otherwise; then search other reputable pages for one. If two reputable pages disagree with each \
other about what the sentence gives as settled, that is a contradiction: quote the one that says \
otherwise.
"""
    + _QUOTING
    + """\
5. A sentence that opens with a pronoun (It, Its, This, These, They, ...) is removed by code when \
the sentence before it is removed; judge each sentence on its own claims.
6. Answer from what the pages say, never from memory alone. You need not find a second source for a \
sentence the article carries; you must not remove one because you found none.

ANSWER with exactly one JSON object and nothing around it (no code fence):
{{"site_id": "{site_id}", "sentences": [
  {{"n": 1, "verdict": "KEEP", "remove": null, "reason": null, "quotes": [{{"url": "https://...", \
"title": "...", "quote": "..."}}], "note": "what you looked for and that nothing contradicts it"}},
  {{"n": 2, "verdict": "DROP", "remove": null, "reason": "contradicted", "quotes": [...], "note": \
"what the source says instead"}},
  {{"n": 3, "verdict": "DROP", "remove": null, "reason": "referent-lost", "quotes": [], "note": \
"what the sentence refers to that is not in the text"}}
]}}
One object per sentence of {asked}, in that order; "remove" is always null; "note" is a short plain \
sentence, at most 600 characters.
"""
)

#: The adversarial second check of such a text (`export --adversarial`).
CHECK_QUESTION_ADVERSARIAL = P2._derive(
    CHECK_QUESTION,
    (
        "You check one site description of the Ancient Nerds archaeology database sentence by sentence.",
        "You are the adversarial second checker of one site description of the Ancient Nerds "
        "archaeology database. A claim of it was reported as wrong, and an earlier check still kept the "
        "sentence. You do not defend the description: you try to show that the reported claim is right. "
        "Search first for the strongest evidence against the sentence, read the page named in full "
        "where one is named, and KEEP a sentence only when you found nothing that removes it under the "
        "rule below.",
    ),
)

# ------------------------------------------------------------------ the verifier and the judge
VERIFY_QUESTION = P2._derive(
    P.VERIFY_QUESTION,
    (
        "DECIDE\n- For each kept sentence K<k>: SUPPORTED (",
        RULE
        + "\nWhat follows is read under this rule: a kept sentence that the pinned article carries is "
        "SUPPORTED unless you show, with a found quote, that a source contradicts it or that it is about "
        "another place - that is WRONG. UNSUPPORTED is not used for this text: code reads it, and a "
        "WRONG whose quote it does not find, as no objection. A lost referent is the coherence "
        "question.\n\nDECIDE\n- For each kept sentence K<k>: SUPPORTED (",
    ),
)

JUDGE_QUESTION = P2._derive(
    P.JUDGE_QUESTION,
    (
        "DECIDE in three steps, in this order.",
        RULE
        + "\nWhat follows is read under this rule, which goes before the steps where they differ: a "
        "kept sentence that the pinned article carries is SUPPORTED unless a source contradicts it or it "
        "is about another place, which is WRONG with that quote; UNSUPPORTED is only for a kept sentence "
        "the article does not carry and no other source does. A dropped sentence is DROP_OK when one of "
        "the three reasons holds, else DROP_WRONG with a quote that carries it.\n\nDECIDE in three "
        "steps, in this order.",
    ),
)

#: What the briefs of a run with such texts say before the note on the shared cache and before their own
#: checks, both of which were written for texts the article does not carry.
BRIEF_NOTE = (
    "Some questions of this batch hold a section THE RULE FOR THIS TEXT, about sentences copied from a "
    "pinned article. In those questions that rule goes before everything this instruction says about "
    "the stored or cached article being no confirmation, about unsupported sentences and about "
    "trimming: the pinned article carries the sentence, and it is removed only for one of the three "
    "reasons the rule names. In every other question this instruction holds as it stands."
)


def _noted(brief: str) -> str:
    return P2._derive(brief, ("{wiki_cache_note}\n", BRIEF_NOTE + "\n\n{wiki_cache_note}\n"))


CHECK_BRIEF = _noted(P.CHECK_BRIEF)
VERIFY_BRIEF = _noted(P.VERIFY_BRIEF)
JUDGE_BRIEF = _noted(P.JUDGE_BRIEF)
