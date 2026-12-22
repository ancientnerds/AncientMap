"""Lane WC: the March descriptions that stay are checked sentence by sentence and trimmed.

Owner decision O5 of 2026-09-26 (`output/remediation/FINISH_PLAN_2026-09-26.md`, "Satzweise pruefen
und kuerzen"): a curated description that is still 2026-03 AI text after the Phase-4 runs - lane L's
marking, or an unmarked old text - is checked sentence by sentence by Opus agents against sources on
the web. A sentence stays only on a verbatim quote from a reputable, independent source that code
has found on the fetched page; a contradicted or unsupported one goes; one clause may be cut out of
an otherwise supported sentence. Nothing kept: the description is cleared. The research, the
answers and the quote check live in `scripts/remediation/wc/`; the write is the writer's group WC
(`phase4/write4.py`, `write_gate4.py --group WC`), accepted by `verify_writes4.py --lane p4wc`. The
runbook is `docs/procedures/SENTENCE_CHECK.md`.

This module is the lane's deterministic core, pure (no file, no network, no clock), shared by the
research CLI, the writer and the acceptance so the three cannot read a checked text differently:

* **The question's sentences** (`checked_sentences`): the stored text with its `[N]` markers taken
  out (the frontend's marker shape, `seo/text.ts` `stripCitations`), split by Phase 4's own sentence
  splitter (`phase4/sentences.split_source`, which numbers the whole text from 1), a piece that ends
  on an abbreviation the splitter does not know (`JOIN_AFTER`: "Rev.", "Col.", ...) joined to the
  next; the text between two sentences must be whitespace, or the split lost words and the site is
  not asked.
* **A trim** (`trim`): exactly one exact substring removed, whose edges fall between words
  (`cuts_token`); never one that is nothing but protected tokens or a hedge frame (a bare hedge,
  negation or restriction, "It is likely that " - `bare_modifier`), nor one that takes a qualifier
  off what stays (`qualifier_problem`: a telling or doubt of the sentence, a report of it outside
  its own figure, a cut into a negation's clause); the capital restored when the piece opened the
  sentence (Phase 4's edit 4), and the rest must not have a problem of `sentence_problems` the
  sentence did not have, its opening and its end asked apart. Code repairs nothing else: a piece
  that leaves a double space or a dangling comma is refused and the agent names a cleaner one.
* **The pronoun rule** (`follow_drops`): a kept sentence that leans on the sentence before it
  (`sentences.leans_on_predecessor`, Phase 4's own reading of V6) goes when that sentence goes.
* **The text** (`compose`): the kept sentences in their order, each followed by one marker per
  distinct page its verified quotes come from (`with_markers`: `' [n]'` before the final punctuation,
  Phase 4's edit 5), numbered by first appearance; `description_citations` is rebuilt from those pages
  (`n`, `url`, `title`, `domain` - `assemble.domain_of`), so D1 holds by construction.
* **The verification** (`run_verification`, `apply_verification`; owner decisions O5 and O2, the
  pilots of 2026-09-27): an independent agent verifies the kept text of every site as it would be
  published (`verify`); an UNSUPPORTED or WRONG sentence is dropped, and so is every sentence the
  verifier names as the one whose reference or meaning broke; an incoherent text with none named
  is cleared; a text a drop changed goes to a new agent (`verify2`), which keeps it only when every
  sentence is SUPPORTED and the text coherent, and clears it otherwise. Nothing is ever added back.
  Each round records the sha256 of the text its question showed (`text_sha256`, the review of
  2026-09-27): a round is read only over the text it showed, so a check that moved after a
  verifier answered is refused wherever the record is read. The record (`VERIFICATION_KEY`) is in
  the journal evidence; the check record names the verifiers and the recorded sha256 of the text
  the last one confirmed (`verified_sha256`, held to the served text's).
* **The raw_data** (`written_raw_data`): the old object without `description_citations`,
  `_description_provenance` and `_description_check`, then - for a kept text - the new citations,
  the check record (`DescriptionCheck`, key `_description_check`) and, for a March text, lane L's
  provenance hashing the new text (`provenance_after`: the old text carried lane L's marking, or
  lane L's own rule claims it and no marking was stored yet; `legacy4.legacy_provenance` also
  withdraws the claim if the kept text were the pre-March one). An unclaimed old text (HUMAN_ONLY
  D7: its origin is not provable) gets no provenance. A cleared site keeps none of the three keys,
  and `raw_data` is NULL when nothing else remains, so D1 and D4 hold on the NULL description too.
* **The invariants** (`wc_problems`) the writer's plan, its read-back and the acceptance ask of a
  written site, and **the journal evidence** (`evidence_problems`): production must be exactly
  what the evidence's decisions compose, after a passed verification (`verification_problems`),
  with the AI disclosure its recorded marking requires (`marking_record`, `disclosure_problems`;
  the writer re-derives the marking from the row's old value, `old_marking_problems`).

**Two extensions of 2026-10-01** (owner decisions "Wikipedia/Wikidata reicht" and "Neu aus
Webquellen"; runbook `docs/procedures/SENTENCE_CHECK.md` sections 11 and 12). A run may be given an
explicit list of curated sites (`wc/cli.py export --sites`), and then also asks a Phase-4 text
(`Marking.PHASE4`: lane W/S/T/R's full provenance - such a text is only kept or dropped sentence by
sentence, never trimmed, and its provenance is the old one filtered to the kept sentences,
`filtered_provenance`: the attribution and the AI mark stay true) or a text a WC check kept before
(its check record is replaced). And lane WN writes a description for a site that has none
(`Marking.NONE`, `Marking.WEB`): its sentences are written by an agent from verbatim quotes, verified
exactly as a kept March sentence is, and carry `model4.WebProvenance` (lane N, `ai: generated`).

The check record is public (`/api/sites/{id}` serves `raw_data` whole; the leading underscore keeps
it out of the popup's field panel). It therefore carries each quote's sha256 and never its words:
the verbatim quotes of restricted pages are kept in the journal only, as Phase 4 keeps lane R's
(`write4.journal_evidence`). The API renders the checked text exactly as before: lane L's
`ai: generated` shows the existing AI footnote (`api/services/description_provenance.py`).
"""

from __future__ import annotations

import dataclasses
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from census.tests.t08_citation_markers import entries, marker_sequence  # noqa: E402

from phase4 import assemble as A  # noqa: E402 - the marker edit and the citation domain
from phase4 import legacy4  # noqa: E402 - lane L's claim, one spelling
from phase4 import model4 as M  # noqa: E402
from phase4 import sentences as S  # noqa: E402 - the splitter, the protected tokens, the pronouns
from pipeline.lyra.text_sentences import ends_like_a_sentence, opens_like_a_sentence  # noqa: E402

#: The `raw_data` key of the check record. The leading underscore keeps it out of the popup's
#: generic field panel (`ancient-nerds-map/src/config/sourceFields.ts`), as for the provenance.
CHECK_KEY = "_description_check"
#: v2 (2026-09-27): the record names the text's verifiers and the sha256 of the text they confirmed.
#: No v1 record was ever written (production held none on 2026-09-27, read-only).
CHECK_VERSION = 2
#: The keys a WC write replaces (or, for a cleared site, removes): nothing else of `raw_data` moves.
#: The `raw_data` key of the enrichment record (lane E, owner decisions D3/D4/D21, orchestrator
#: decision X1 of 2026-10-08): sentences added to a checked or Phase-4 text, `DescriptionEnrichment`.
#: An enriched text carries it in place of `_description_check` (the old record moves into it as
#: `base_check`), so a WC write owns it like the other three.
ENRICH_KEY = "_description_enrichment"
WC_KEYS = frozenset({M.CITATIONS_KEY, M.PROVENANCE_KEY, CHECK_KEY, ENRICH_KEY})
#: The WC gate plan's batches carry this in `pass` (a P4 plan's carry none, lane L's
#: `legacy4.PLAN_MARK`), so one is never read as another.
PLAN_MARK = "phase4-wc"
#: The first plan batch number of the WC block: past lane L's p4-1001 .. p4-1334 and the blocks
#: REPAIR_TEXTS_2026-09-26 reserved for scope v3 (p4-2001 ..) and group C (p4-3001 ..). A journal
#: stamp names its batch (`phase4wc:p4wc-NNNN:chunk-NNNN`), so a run's plan starts past every
#: batch an earlier WC plan numbered (`build --first-batch`).
FIRST_BATCH = 4001
#: Sites per write batch: five write batches are one step of 100 sites.
BATCH_SIZE = 20
#: The frontend's marker, with the horizontal whitespace before it (`seo/text.ts` stripCitations,
#: `/[^\S\n]*\[\d+\]/g`; the dangling-markers lane's `_RUN`).
_MARKER = re.compile(r"[^\S\n]*\[\d+\]")
#: A trimmed sentence is at least this long: V5's lower bound for a published Phase-4 sentence.
MIN_TRIMMED_CHARS = S.MIN_SENTENCE_CHARS
_SPACE_BEFORE_PUNCTUATION = re.compile(r"\s[.,;:!?)]")
_DANGLING_PUNCTUATION = re.compile(r"[,;:(]\s*[.,;:!?)]")
_EMPTY_PARENTHESES = re.compile(r"\(\s*\)")
#: A word or a number as the trim reads it: letters and digits, joined by a hyphen, an apostrophe or
#: a number's group or decimal separator (`3,500`, `2.5`, `Hal-Saflieni`, `Zammit's`). A cut never
#: falls inside one (`cuts_token`): what is left would be a token no source wrote.
_TOKEN = re.compile(r"[^\W_]+(?:[-'’.,][^\W_]+)*")
#: Words that report what stands beside them as someone's belief, telling or supposition: V4's
#: reporting hedges (`model4.PROTECTED_TOKENS`: believed, thought, claimed, alleged*, reportedly,
#: suggest*, suppos*, reputed*, purported*, presum*, assum*) and their forms V4 does not list
#: (believe, belief, think, say, said, says, considered, regarded, report*, argu*). Such a word may go
#: only as the inner clause of the figure it reports (`reports_its_own_figure`).
_REPORTING = re.compile(
    r"\b(?:believ\w*|belief\w*|thought|think\w*|claim\w*|alleg\w*|report\w*|suggest\w*|suppos\w*|"
    r"reputed\w*|purport\w*|presum\w*|assum\w*|said|says|say|considered|regarded|argu\w*)\b",
    re.IGNORECASE,
)
#: Words that put the whole sentence under a source's telling, wherever they stand: "according
#: to", legend, tradition (V4's), myth, folklore (the review of 2026-09-26). A piece with one never
#: goes: what stays would be stated as fact.
_SENTENCE_FRAME = re.compile(r"\b(?:according|legend\w*|tradition\w*|myth\w*|folklor\w*)\b", re.I)
#: V4's refutation words (disputed, uncertain, unknown, attributed, theor*, ...): a piece with one
#: never goes either - the doubt may be about what stays.
_REFUTATION = S.protected_pattern("refutation")
#: V4's negations (not, no, never, neither, nor, without, cannot, *n't): a cut inside a negation's
#: clause widens or inverts what it says ("never excavated by Evans" -> "never excavated").
_NEGATION = S.protected_pattern("negations")
#: What closes a clause: a comma, a semicolon, a colon, a bracket or a dash.
_CLAUSE_BREAK = re.compile(r"[,;:()\[\]–—]")
#: The words a hedge frame is built of around the claim that stays ("It is likely that ",
#: ", it seems,", "It has been suggested that ", "It is uncertain whether "): pronouns,
#: auxiliaries, articles, the linking words and the frame's reporting nouns and verbs. A piece of
#: nothing but these, V4's words and `_REPORTING`'s hedges what stays and carries no claim of its
#: own (`bare_modifier`).
_FRAME_WORDS = re.compile(
    r"\b(?:it|its|this|there|is|was|are|were|be|been|being|has|have|had|that|which|who|whether|"
    r"if|to|the|a|an|by|as|of|so|told|tells|held|holds|widely|generally|commonly|often|long|many|"
    r"most|scholars|historians|archaeologists|researchers|experts|locals|people|sources|accounts|"
    r"myths?|folklore|lore|stor(?:y|ies)|tales?|local|popular|folk|oral)\b",
    re.IGNORECASE,
)
#: Abbreviations the shared splitter (`pipeline.lyra.text_sentences`, through Phase 4's
#: `sentences.split_source`) does not protect, so it ends a sentence after them. Measured on the
#: population of 2026-09-26 (3,937 texts, 15,141 pieces): 8 such breaks in 7 sites - "Rev." (2),
#: "Col." (2, one after "Lt."), "Lt." (1), "cal." (2), "(no." (1); every join a whole sentence -
#: plus the ranks and titles of the same kind. A piece whose last word is one of these is joined
#: to the next piece (15,133 sentences), so no question shows half a sentence. The shared
#: splitter itself stays as it is: it is Phase 4's parity-tested split (sentence ids of written
#: provenance) and Lyra's.
JOIN_AFTER = frozenset(
    {"Rev.", "Revd.", "Lt.", "Col.", "Gen.", "Maj.", "Capt.", "Sgt.", "Gov.", "(no.", "cal."}
)
#: What may close a sentence after its final . ! or ? (a quotation, a bracket).
CLOSERS = "\"'”’»)]"


class WcError(ValueError):
    """A WC record, text or plan is not what the lane's contract says: never guessed around."""


class Verdict(StrEnum):
    """The answer about one sentence (the question's three) and what code makes of it."""

    KEEP = "KEEP"
    KEEP_TRIMMED = "KEEP_TRIMMED"
    DROP = "DROP"


KEPT = frozenset({Verdict.KEEP, Verdict.KEEP_TRIMMED})


class DropReason(StrEnum):
    """Why a sentence is not published. The first two are the checker's, the next two code's, the
    last four the verification's (`run_verification`)."""

    CONTRADICTED = "contradicted"  #: a source contradicts a claim of it
    UNSUPPORTED = "unsupported"  #: no reputable, independent source supports every claim
    UNVERIFIED = "unverified"  #: its quotes were not found on the pages after the re-ask round
    LEANS = "leans-on-dropped"  #: it leans on the sentence before it, and that one went
    #: a verifier found a claim of it supported by no source
    VERIFY_UNSUPPORTED = "verify-unsupported"
    #: a verifier found a claim of it contradicted - its quote found by code or not
    VERIFY_WRONG = "verify-wrong"
    #: a verifier named it as a sentence whose reference or meaning broke in the kept text
    VERIFY_INCOHERENT = "verify-incoherent"
    #: the verification cleared the site: an incoherent text whose broken sentence the verifier
    #: could not name, or a text a drop changed that the second verifier did not confirm
    VERIFY_CLEARED = "verify-cleared"
    #: the chunk's sampled judge found it WRONG (decision O23: a chunk whose judge failed is
    #: written without the judge's WRONG and UNSUPPORTED kept sentences, `apply_judge_drops`)
    JUDGE_WRONG = "judge-wrong"
    #: the chunk's sampled judge found it UNSUPPORTED (decision O23)
    JUDGE_UNSUPPORTED = "judge-unsupported"
    #: decision O33: a source shows that the sentence is about another place than the site
    OTHER_PLACE = "other-place"
    #: decision O33: what the sentence refers to is not in the text (any more)
    REFERENT_LOST = "referent-lost"


AGENT_REASONS = frozenset({DropReason.CONTRADICTED, DropReason.UNSUPPORTED})
#: Decision O33 of 2026-12-21: why the checker may drop a sentence of a text copied from a pinned
#: article. That no second source states it is no reason; the first two need a quote code finds.
PINNED_REASONS = frozenset(
    {DropReason.CONTRADICTED, DropReason.OTHER_PLACE, DropReason.REFERENT_LOST}
)
VERIFY_REASONS = frozenset(
    {
        DropReason.VERIFY_UNSUPPORTED,
        DropReason.VERIFY_WRONG,
        DropReason.VERIFY_INCOHERENT,
        DropReason.VERIFY_CLEARED,
    }
)
JUDGE_REASONS = frozenset({DropReason.JUDGE_WRONG, DropReason.JUDGE_UNSUPPORTED})


# ------------------------------------------------------------------------------ the sentences
def strip_markers(text: str) -> str:
    """The text without its `[N]` markers and the whitespace before each."""
    return _MARKER.sub("", text)


def checked_sentences(description: str) -> tuple[str, ...]:
    """The numbered sentences a description is asked in: markers out, then Phase 4's split, with a
    piece that ends on an abbreviation of `JOIN_AFTER` joined to the next one.

    Refused (`WcError`): a text that still carries a marker once the plain ones are out (a grouped
    or range form, which the census expands - none is stored today, measured 2026-09-26), a text
    with no sentence, and a split that dropped anything but whitespace between two sentences.
    """
    text = strip_markers(description)
    if marker_sequence(text):
        raise WcError("a grouped or range citation marker is left once the plain ones are out")
    pieces = S.split_source("W", text)
    if not pieces:
        raise WcError("the text holds no sentence")
    cursor = 0
    for piece in pieces:
        if text[cursor : piece.start].strip():
            raise WcError(f"the split lost {text[cursor : piece.start].strip()[:40]!r}")
        cursor = piece.end
    if text[cursor:].strip():
        raise WcError(f"the split lost {text[cursor:].strip()[:40]!r}")
    ranges: list[tuple[int, int]] = []
    for piece in pieces:
        if ranges and text[ranges[-1][0] : ranges[-1][1]].split()[-1] in JOIN_AFTER:
            ranges[-1] = (ranges[-1][0], piece.end)
        else:
            ranges.append((piece.start, piece.end))
    return tuple(text[start:end] for start, end in ranges)


def with_markers(sentence: str, numbers: Sequence[int]) -> str:
    """The published sentence with one `' [n]'` per citation number, in order: in front of the
    final . ! or ? (Phase 4's edit 5, `assemble.with_marker`); after the closing quotation mark or
    bracket that follows it, so the marker stays outside the quotation (`of the City." [1]`); and
    for a sentence that ends without . ! or ? (a stored text's last sentence, measured 4 of 15,133
    on 2026-09-26), after the sentence with a full stop behind the markers - the one character code
    adds to a stored sentence."""
    if not numbers:
        raise WcError("a published sentence carries at least one marker")
    if sentence[-1] in A.TERMINAL:
        for number in numbers:
            sentence = A.with_marker(sentence, number)
        return sentence
    tail = "".join(f" [{number}]" for number in numbers)
    opened = sentence.rstrip(CLOSERS)
    if opened != sentence and opened[-1:] and opened[-1] in A.TERMINAL:
        return sentence + tail
    return sentence + tail + "."


def sentence_problems(sentence: str) -> list[str]:
    """What keeps a trimmed sentence from being published as it stands; empty = nothing."""
    problems: list[str] = []
    if sentence != sentence.strip():
        problems.append("it has leading or trailing whitespace")
    if len(sentence) < MIN_TRIMMED_CHARS:
        problems.append(f"it is {len(sentence)} characters, under {MIN_TRIMMED_CHARS}")
    # The two halves of `is_complete_sentence`, apart: a stored sentence that lacks one (a capital
    # outside ASCII) must still keep the other through a trim (the review of 2026-09-26).
    if not opens_like_a_sentence(sentence):
        problems.append("it does not open with a capital or a digit")
    if not ends_like_a_sentence(sentence):
        problems.append("it does not end with . ! or ? (a sentence end, not an abbreviation)")
    if S.garbled(sentence):
        problems.append("it is garbled (a full stop before a lower-case word, or 'of,')")
    if "  " in sentence:
        problems.append("it has a double space")
    if _SPACE_BEFORE_PUNCTUATION.search(sentence):
        problems.append("it has a space before punctuation")
    if _DANGLING_PUNCTUATION.search(sentence):
        problems.append("it has dangling punctuation (', .', ',,', '(,')")
    if _EMPTY_PARENTHESES.search(sentence) or sentence.count("(") != sentence.count(")"):
        problems.append("its parentheses are empty or unbalanced")
    return problems


def cuts_token(sentence: str, at: int) -> bool:
    """Does a cut at offset `at` fall inside a word or a number (`_TOKEN`: letters and digits, and
    the hyphen, apostrophe or separator that joins them - `3,500`, `2.5`, `Hal-Saflieni`)? A piece
    copied one character short (` c. 3000 BC` of ` c. 3000 BCE.`) or cut from inside a number (`5`
    of `3500`) leaves a token no source wrote (`builtE`, `300 BC`), and no sentence check sees it."""
    return any(token.start() < at < token.end() for token in _TOKEN.finditer(sentence))


def bare_modifier(piece: str) -> bool:
    """Is the piece nothing but hedge, negation, contrast, refutation or restriction words (Phase
    4's V4 list, `sentences.PROTECTED`), reporting words (`_REPORTING`), the words of a hedge frame
    (`_FRAME_WORDS`) and punctuation? Cutting such a piece strips the modifier off a claim that
    stays (`probably `, ` not`, `only `, `approximately `, `It is likely that `, `, it seems,`). A
    piece that takes a whole clause with its own modifier (` (c. 3000 BC)`, `, probably a tomb,`)
    leaves nothing the modifier bore: it may go. Phase 4 refuses every span with such a word, since
    its spans cut Wikipedia sentences a reader trusts; here the cut is the check's answer to an
    unsupported clause, and 2,476 of the population's 15,133 sentences (16.4 %, measured
    2026-09-26) carry a hedged number - the March texts' commonest invention (`draw-2026-09-25b`) -
    which the stricter rule could only DROP whole.
    """
    if not (S.carries_protected_token(piece) or _REPORTING.search(piece)):
        return False
    rest = _FRAME_WORDS.sub("", _REPORTING.sub("", S.PROTECTED.sub("", piece)))
    return not any(character.isalnum() for character in rest)


def reports_its_own_figure(sentence: str, at: int, end: int) -> bool:
    """May the piece `sentence[at:end]`, which carries a reporting word (`_REPORTING`), go? Only as
    the inner clause of the figure it reports (`, believed to date to about 10,000 BC,`): it neither
    opens nor closes the sentence - an opening or closing report is a frame of what stays
    ("Believed to date to 3000 BC, ...", "..., as was reported in 1990.") - and every reporting word
    in it is followed, inside the piece, by the infinitive of its claim (`believed to`, `said to`)
    or is an adverb before its claim (`reportedly raised`), with a number or date after it in the
    piece. ", as Evans believed in 1920," reports the rest and stays; so does ", believed to be the
    oldest in Malta,", which reports no figure - code cannot tell what else a report covers."""
    if at == 0 or not sentence[end:].strip(CLOSERS + A.TERMINAL + " "):
        return False
    piece = sentence[at:end]
    for word in _REPORTING.finditer(piece):
        after = piece[word.end() :]
        joined = re.match(r"\s+to\s+\w", after) or (
            word.group().lower().endswith("ly") and re.match(r"\s+\w", after)
        )
        if not joined or not any(character.isdigit() for character in after):
            return False
    return True


def ends_a_clause(sentence: str, end: int) -> bool:
    """Does a piece that ends at `end` end its clause - its own last character, or the next one
    after the space, a clause break (`_CLAUSE_BREAK`), or nothing but the final mark after it?"""
    piece_end = sentence[:end].rstrip()[-1:]
    after = sentence[end:].lstrip()
    return (
        bool(_CLAUSE_BREAK.match(piece_end))
        or bool(_CLAUSE_BREAK.match(after[:1]))
        or not after.strip(CLOSERS + A.TERMINAL)
    )


def qualifier_problem(sentence: str, at: int, end: int) -> str | None:
    """Why the piece `sentence[at:end]` would take a qualifier off what stays, or `None` (the review
    of 2026-09-26: the mass run has no judge, so code is the guard against a trim that states a
    report, a doubt or a negated claim as plain fact).

    * a telling or doubt of the whole sentence (`_SENTENCE_FRAME`, `_REFUTATION`) never goes;
    * a reporting word goes only as the inner clause of its own figure (`reports_its_own_figure`);
    * a negation in the piece goes only with the rest of its clause (`ends_a_clause`), and the piece
      may not stand inside the clause of a negation that stays before it ("The site was never
      excavated by Evans" - " by Evans" widens the "never")."""
    piece = sentence[at:end]
    if _SENTENCE_FRAME.search(piece) or _REFUTATION.search(piece):
        return (
            "the piece carries a sentence hedge - a telling or a doubt (according to, legend, "
            "tradition, myth, folklore, disputed, uncertain, unknown, attributed, ...): what stays "
            "would be stated as fact - DROP the sentence instead"
        )
    if _REPORTING.search(piece) and not reports_its_own_figure(sentence, at, end):
        return (
            "the piece carries a reporting hedge (believed, thought, said, claimed, reportedly, "
            "considered, ...) that is not the inner clause of the number or date it reports "
            "(', believed to date to about 3000 BC,'): removing it would state as fact what a "
            "source only reports - DROP the sentence, or cut that whole inner clause"
        )
    if _NEGATION.search(piece) and not ends_a_clause(sentence, end):
        return (
            "the piece carries a negation whose clause goes on after it: what stays would say "
            "something else - cut the negation with the whole of its clause, or DROP the sentence"
        )
    before = sentence[:at]
    negations = list(_NEGATION.finditer(before))
    if negations and not _CLAUSE_BREAK.search(before[negations[-1].end() :]):
        return (
            f"the piece stands in the clause of the negation {negations[-1].group()!r}, which "
            "stays: removing it widens or inverts what the negation says ('never excavated by "
            "Evans' -> 'never excavated') - DROP the sentence instead"
        )
    return None


def trim(sentence: str, remove: str) -> str:
    """`sentence` without the one exact substring `remove`, or `WcError` naming why not.

    The piece's edges fall between words (`cuts_token`); it is no bare modifier or hedge frame
    (`bare_modifier`) and takes no qualifier off what stays (`qualifier_problem`: a telling or doubt
    of the sentence, a report of it, a negation's clause); it takes no end of a sentence stored
    without its final mark. The rest must not have a problem (`sentence_problems`) the sentence did
    not have - the opening and the end asked apart: a trim may leave a stored oddity as it was - a
    name that opens with a capital outside ASCII (`Židovar`, which `opens_like_a_sentence` does not
    know as a capital), a closing initial (`Mrauk U.`) - but never add one."""
    if not remove.strip():
        raise WcError("the piece to remove is empty")
    if sentence.count(remove) != 1:
        raise WcError(
            f"the piece to remove occurs {sentence.count(remove)} times in the sentence, not once "
            "(copy it exactly, with the comma or space that goes with it)"
        )
    if remove.strip() == sentence.strip():
        raise WcError("the piece to remove is the whole sentence: that is a DROP")
    at = sentence.index(remove)
    end = at + len(remove)
    if cuts_token(sentence, at) or cuts_token(sentence, end):
        raise WcError(
            f"the piece {remove!r} cuts a word or number: it must begin and end between words "
            "(copy the whole word or number, e.g. ' c. 3000 BCE', not ' c. 3000 BC')"
        )
    if bare_modifier(remove):
        raise WcError(
            "the piece is only a hedge, negation, contrast or restriction word (the V4 list), or a "
            "hedge frame around the rest ('It is likely that ', ', it is said,'): removing it "
            "would change what the rest says - DROP the sentence instead"
        )
    why = qualifier_problem(sentence, at, end)
    if why is not None:
        raise WcError(why)
    if end == len(sentence) and not ends_like_a_sentence(sentence):
        raise WcError(
            "the sentence is stored without its final mark (. ! or ?): a piece may not take its "
            "end, or what stays ends on a fragment"
        )
    rest = sentence[:at] + sentence[end:]
    if at == 0:
        rest = rest[:1].upper() + rest[1:]
    stored = sentence_problems(sentence)
    problems = [problem for problem in sentence_problems(rest) if problem not in stored]
    if problems:
        raise WcError(f"the trimmed sentence {rest!r}: " + "; ".join(problems))
    return rest


# ------------------------------------------------------------------------------ the decisions
@dataclass(frozen=True)
class Quote:
    """A verbatim quote, the page it is on and that page's title as the agent read it."""

    url: str
    title: str
    quote: str

    def to_dict(self) -> dict[str, str]:
        return {"url": self.url, "title": self.title, "quote": self.quote}


@dataclass(frozen=True)
class Decision:
    """The final decision on one sentence of the checked text (after every round).

    `quotes` of a kept sentence are the machine-verified ones its markers cite; a dropped sentence
    carries none here (the journal keeps what the agent gave, and what the check said of it).
    """

    n: int
    sentence: str
    verdict: Verdict
    remove: str | None
    reason: DropReason | None

    def __post_init__(self) -> None:
        if self.n < 1:
            raise WcError(f"sentence number {self.n} is not 1-based")
        if (self.verdict is Verdict.KEEP_TRIMMED) != (self.remove is not None):
            raise WcError(f"S{self.n}: a piece to remove belongs to KEEP_TRIMMED, and only there")
        if (self.verdict is Verdict.DROP) != (self.reason is not None):
            raise WcError(f"S{self.n}: a drop reason belongs to DROP, and only there")

    @property
    def kept(self) -> bool:
        return self.verdict in KEPT

    @property
    def text(self) -> str | None:
        """The published sentence (trimmed where it is), `None` for a dropped one."""
        if self.verdict is Verdict.DROP:
            return None
        if self.remove is None:
            return self.sentence
        return trim(self.sentence, self.remove)


def follow_drops(decisions: Sequence[Decision]) -> list[Decision]:
    """Phase 4's pronoun rule: a kept sentence that leans on the sentence before it
    (`sentences.leans_on_predecessor`) is dropped when that sentence is dropped - in order, so a
    drop carries on down a chain of such sentences. The first sentence leans on nothing."""
    out: list[Decision] = []
    for index, decision in enumerate(decisions):
        text = decision.text
        if index and text is not None and not out[index - 1].kept and S.leans_on_predecessor(text):
            decision = dataclasses.replace(
                decision, verdict=Verdict.DROP, remove=None, reason=DropReason.LEANS
            )
        out.append(decision)
    return out


# ------------------------------------------------------------------------------ the text
@dataclass(frozen=True)
class Composed:
    """What a checked site's description becomes: `None` when nothing is kept."""

    description: str | None
    citations: tuple[dict[str, Any], ...]
    #: per decision, in order: the citation numbers its markers carry (empty for a drop)
    cites: tuple[tuple[int, ...], ...]


def compose(
    decisions: Sequence[Decision],
    quotes: Mapping[int, Sequence[Quote]],
    *,
    base: Base | None = None,
) -> Composed:
    """The kept sentences in their order, each with one marker per distinct page of its verified
    quotes (`quotes`, by sentence number), numbered by the pages' first appearance; the citations
    of exactly those pages. A kept sentence without a verified quote is a contract breach.

    With a `base` (lane E, the enrichment: `compose_append`) the kept sentences are appended to the
    stored text: it stays byte for byte, with its markers, and so does its citation list; a page the
    base already cites keeps its number, every other page is numbered from N+1 (N the highest
    number of the base) by first appearance. `description` is `None` when nothing was kept, whatever
    the base holds."""
    numbers: dict[str, int] = {}
    titles: dict[str, str] = {}
    if base is not None:
        numbers.update({citation["url"]: citation["n"] for citation in base.citations})
    first_new = len(numbers) + 1
    published: list[str] = []
    cites: list[tuple[int, ...]] = []
    for decision in decisions:
        text = decision.text
        if text is None:
            cites.append(())
            continue
        own = quotes.get(decision.n, ())
        if not own:
            raise WcError(f"S{decision.n} is kept without a verified quote")
        numbered: list[int] = []
        for quote in own:
            if quote.url not in numbers:
                numbers[quote.url] = len(numbers) + 1
                titles[quote.url] = quote.title
            if numbers[quote.url] not in numbered:
                numbered.append(numbers[quote.url])
        # ascending within the sentence ("[1] [2]"): a sentence's new numbers are larger than every
        # number before it, so the order of first use stays 1..N
        numbered.sort()
        published.append(with_markers(text, numbered))
        cites.append(tuple(numbered))
    new = tuple(
        {"n": number, "url": url, "title": titles[url], "domain": A.domain_of(url)}
        for url, number in numbers.items()
        if number >= first_new
    )
    if base is None:
        return Composed(
            description=" ".join(published) if published else None,
            citations=new,
            cites=tuple(cites),
        )
    return Composed(
        description=f"{base.text} {' '.join(published)}" if published else None,
        citations=(*(dict(citation) for citation in base.citations), *new),
        cites=tuple(cites),
    )


def compose_append(
    base: Base, decisions: Sequence[Decision], quotes: Mapping[int, Sequence[Quote]]
) -> Composed:
    """The enrichment's text (lane E): the stored text `base` with the kept sentences appended - the
    old text and its `[n]` markers byte for byte, the stored citations verbatim, every new page numbered
    from N+1 (N the highest number of the base) and a page the base already cites keeping its number.
    `compose` with a base; `description` is `None` when nothing was kept."""
    return compose(decisions, quotes, base=base)


# ------------------------------------------------------------------------------ the verification
#: The verification rounds, in order (owner decisions O5 and O2 of 2026-09-26: every published
#: sentence is correct). A single check lets about one error in 50-60 kept sentences through (the
#: pilots of 2026-09-27); as in lane WB (CARD_DESCRIPTIONS.md 2.1) an independent agent verifies
#: every site whose check kept a sentence (`verify`), and a new one every site whose kept text a
#: drop of `verify` changed (`verify2`). Nothing is ever added: a verification only drops.
VERIFY_STAGES = ("verify", "verify2")
#: The journal evidence's key of the verification record (`apply_verification`).
VERIFICATION_KEY = "verification"
SUPPORTED, UNSUPPORTED, WRONG = "SUPPORTED", "UNSUPPORTED", "WRONG"
#: What a verifier says of one kept sentence: the pilot judge's kept verdicts.
VERIFY_VERDICTS = (SUPPORTED, UNSUPPORTED, WRONG)


class VerifyStatus(StrEnum):
    """Where a site's verification ended."""

    #: the last verifier confirmed every kept sentence and the kept text's coherence
    VERIFIED = "verified"
    #: nothing is left: the drops took every sentence, or the verification cleared the site
    CLEARED = "cleared"
    #: the check kept nothing, so there was nothing to verify
    NOTHING_KEPT = "nothing-kept"
    #: decision O32 (`WHOLE_JUDGED_DECISIONS`): the verifier doubted a sentence, it was dropped and
    #: the rest stands; no second verifier reads the shortened text, the whole judge does
    LESS_DROPS = "verified-less-drops"


#: The states whose kept sentences go on to publication.
CONFIRMED = frozenset({VerifyStatus.VERIFIED.value, VerifyStatus.LESS_DROPS.value})


#: One verification round as `cli.py verify-import` records it: which agent answered which
#: question, the sentence numbers the question showed as K1..Km (`shown`), the sha256 of the text
#: those sentences composed (`text_sha256`: the text as published, markers included - the review
#: of 2026-09-27 tied a round to its text, not only to its sentence numbers), each kept sentence's
#: verdict (`VERDICT_KEYS`, with what code's quote check found), `coherent` and the K numbers the
#: verifier named as broken.
ROUND_KEYS = frozenset(
    {
        "round",
        "stage",
        "batch_id",
        "answered_by",
        "answered_at",
        "prompt_sha256",
        "answer_sha256",
        "shown",
        "text_sha256",
        "verdicts",
        "coherent",
        "broken",
        "note",
    }
)
VERDICT_KEYS = frozenset({"k", "n", "verdict", "quotes", "note", "quotes_found", "quote_results"})
_RECORD_KEYS = frozenset({"status", "before", "rounds", "kept"})


def agent_name(answered_by: str) -> str:
    """The agent's own name in an `answered_by`: an answer recorded with `opus_handoff.py answer
    --role` is `<role>:<agent>` (a plain name has no colon), and two answers are one agent's when the
    agent is - a role does not make a writer another agent than the verifier that borrowed its name."""
    return answered_by.partition(":")[2] if ":" in answered_by else answered_by


def kept_numbers(decisions: Sequence[Decision]) -> list[int]:
    """The numbers of the kept sentences, in order."""
    return [decision.n for decision in decisions if decision.kept]


def _read_round(
    index: int, given: Any, shown: Sequence[int], text: str
) -> tuple[list[str], bool, list[int]]:
    """One recorded round, strictly: its number and stage, the sentences it showed (the kept ones
    of the text at that round) and the text they composed (`text`, whose sha256 the round
    recorded), one verdict per shown sentence, and `broken` - K numbers in 1..m, ascending, none
    when the text is coherent. Returns the verdicts, `coherent` and `broken`."""
    if not isinstance(given, Mapping) or set(given) != ROUND_KEYS:
        keys = sorted(given) if isinstance(given, Mapping) else given
        raise WcError(f"verification round {index} carries {keys!r}, not {sorted(ROUND_KEYS)}")
    if index > len(VERIFY_STAGES) or (given["round"], given["stage"]) != (
        index,
        VERIFY_STAGES[index - 1],
    ):
        raise WcError(
            f"verification round {index} is recorded as round {given['round']!r}, stage "
            f"{given['stage']!r}: the rounds are {list(VERIFY_STAGES)}, in order"
        )
    if list(given["shown"]) != list(shown):
        raise WcError(
            f"verification round {index} showed sentences {given['shown']}, the text it verified "
            f"holds {list(shown)}"
        )
    if given["text_sha256"] != M.text_sha256(text):
        raise WcError(
            f"verification round {index} verified the text of sha256 {given['text_sha256']!r}, "
            f"the kept text now composes {M.text_sha256(text)!r}: the check moved after the "
            "verifier answered - a text is published only as a verifier was shown it"
        )
    verdicts = given["verdicts"]
    if not isinstance(verdicts, list) or any(
        not isinstance(v, Mapping) or set(v) != VERDICT_KEYS for v in verdicts
    ):
        raise WcError(f"verification round {index}: a verdict is not {sorted(VERDICT_KEYS)}")
    if [v["k"] for v in verdicts] != list(range(1, len(shown) + 1)) or [
        v["n"] for v in verdicts
    ] != list(shown):
        raise WcError(f"verification round {index}: not one verdict per shown sentence, in order")
    if any(v["verdict"] not in VERIFY_VERDICTS for v in verdicts):
        raise WcError(f"verification round {index}: a verdict is not one of {VERIFY_VERDICTS}")
    coherent, broken = given["coherent"], given["broken"]
    if not isinstance(coherent, bool):
        raise WcError(f"verification round {index}: coherent is true or false")
    if (
        not isinstance(broken, list)
        or any(isinstance(k, bool) or not isinstance(k, int) for k in broken)
        or broken != sorted(set(broken))
        or any(not 1 <= k <= len(shown) for k in broken)
    ):
        raise WcError(f"verification round {index}: broken {broken!r} is not ascending K numbers")
    if coherent and broken:
        raise WcError(f"verification round {index}: a coherent text names no broken sentence")
    return [v["verdict"] for v in verdicts], coherent, list(broken)


def run_verification(
    decisions: Sequence[Decision],
    quotes: Mapping[int, Sequence[Quote]],
    rounds: Sequence[Mapping[str, Any]],
    *,
    base: Base | None = None,
    whole_judged: bool = False,
    pinned: bool = False,
) -> tuple[list[Decision], list[dict[str, Any]], VerifyStatus | None]:
    """The decisions after the recorded verification rounds, each round with what code derives
    from it - `passed`, `drops` (sentence number -> why) and `cleared` - and where the
    verification stands: `None` while a round is due. A round is read only over the text it
    showed: its `shown` sentence numbers and its `text_sha256` must be what the decisions give at
    that round (`_read_round`), so a check that moved after a verifier answered is refused.

    `decisions` are the check's (every round, the pronoun rule), `quotes` the verified quotes of
    each sentence the check kept. Per round, on the kept sentences of the text as it stands:

    * every sentence SUPPORTED and the text coherent: the site is verified, nothing moves;
    * round 1 otherwise: an UNSUPPORTED or WRONG sentence is dropped (a WRONG whether code found
      its contradicting quote or not), and so is every sentence the verifier named as broken; an
      incoherent text with no sentence named is cleared; then the pronoun rule (`follow_drops`).
      A text a drop changed and that keeps a sentence is due for round 2 (`verify2`), because a
      drop can break what stays;
    * round 2 otherwise: the site is cleared - a text is published only as a verifier confirmed it.

    Nothing is ever added back. No round follows a verified or cleared site, or round 2.

    With a `base` (lane E) the decisions are the appended sentences only and a round's text is the
    whole text as the verifier saw it: the base with the kept sentences appended (`compose`).

    `whole_judged` (decision O32, `WHOLE_JUDGED_DECISIONS`): one round, whose doubts drop the doubted
    sentence and never clear the site (`VerifyStatus.LESS_DROPS`); the judge reads every text after
    it. Such a verifier names the broken sentence of an incoherent text, or the round is refused.

    `pinned` (decision O33, `EVIDENCE_DECISION_PINNED`): the pinned article supports the sentence, so
    a verifier's objection counts only with a quote code found (`proven_verdict`); an objection
    without one is read as SUPPORTED. A broken referent needs none."""
    current = list(decisions)
    derived: list[dict[str, Any]] = []
    status = None if kept_numbers(current) else VerifyStatus.NOTHING_KEPT
    for index, given in enumerate(rounds, start=1):
        if status is not None:
            raise WcError(f"verification round {index}: the verification had ended ({status})")
        shown = kept_numbers(current)
        verdicts, coherent, broken = _read_round(
            index, given, shown, str(compose(current, quotes, base=base).description)
        )
        if pinned:
            verdicts = [proven_verdict(verdict) for verdict in given["verdicts"]]
        passed = coherent and all(verdict == SUPPORTED for verdict in verdicts)
        drops: dict[int, DropReason] = {}
        if whole_judged and (index > 1 or not (coherent or broken)):
            raise WcError(
                f"verification round {index}: O32 has one round, and its verifier names the broken "
                "sentence of an incoherent text"
            )
        cleared = not passed and (index == len(VERIFY_STAGES) or not (coherent or broken))
        if cleared:
            drops = dict.fromkeys(shown, DropReason.VERIFY_CLEARED)
        elif not passed:
            for n, verdict in zip(shown, verdicts, strict=True):
                if verdict == WRONG:
                    drops[n] = DropReason.VERIFY_WRONG
                elif verdict == UNSUPPORTED:
                    drops[n] = DropReason.VERIFY_UNSUPPORTED
            for k in broken:
                drops.setdefault(shown[k - 1], DropReason.VERIFY_INCOHERENT)
        current = [
            dataclasses.replace(d, verdict=Verdict.DROP, remove=None, reason=drops[d.n])
            if d.n in drops
            else d
            for d in current
        ]
        if not cleared:
            current = follow_drops(current)
        derived.append(
            {
                **given,
                "passed": passed,
                "drops": {str(n): reason.value for n, reason in sorted(drops.items())},
                "cleared": cleared,
            }
        )
        if passed:
            status = VerifyStatus.VERIFIED
        elif not kept_numbers(current):
            status = VerifyStatus.CLEARED
        elif whole_judged:
            status = VerifyStatus.LESS_DROPS
    return current, derived, status


def proven_verdict(verdict: Mapping[str, Any]) -> str:
    """What a verifier's or judge's verdict about a sentence of a pinned text amounts to (O33): WRONG
    with a found quote, else SUPPORTED by the pinned article."""
    return WRONG if verdict["verdict"] == WRONG and verdict["quotes_found"] else SUPPORTED


def apply_verification(
    decisions: Sequence[Decision],
    quotes: Mapping[int, Sequence[Quote]],
    rounds: Sequence[Mapping[str, Any]],
    *,
    base: Base | None = None,
    whole_judged: bool = False,
    pinned: bool = False,
) -> tuple[list[Decision], dict[str, Any]]:
    """The verified decisions and the verification record (`VERIFICATION_KEY`): its status, the
    sentences the check kept (`before`), every round with what code derives from it, and the
    sentences kept after the verification. A verification still due is refused (`WcError`)."""
    current, derived, status = run_verification(
        decisions, quotes, rounds, base=base, whole_judged=whole_judged, pinned=pinned
    )
    if status is None:
        raise WcError(
            f"the verification is not finished: round {len(derived) + 1} "
            f"({VERIFY_STAGES[len(derived)]}) is due"
        )
    record = {
        "status": status.value,
        "before": kept_numbers(decisions),
        "rounds": derived,
        "kept": kept_numbers(current),
    }
    return current, record


# ------------------------------------------------------------------------------ the O23 judge drops
#: Orchestrator decision O23 of 2026-11-12 (under the owner's D158; `OWNER_DECISIONS_2026-10-08.md`):
#: a chunk whose sampled judge failed is not left unwritten - a WC write only removes sentences, so
#: the March text stays live with every error the judge found. It is written as what is strictly
#: better than the live text: the judge's WRONG and UNSUPPORTED kept sentences are dropped too, a
#: site the judge called incoherent is not written. The decision is recorded per run
#: (`wc/cli.py judge-drops`, `judge/O23.json`) and named in the evidence of every journal row of
#: such a run (`JUDGE_KEY`) and in the check record of every text it shortened (`JUDGED_KEY`).
O23_DECISION = (
    "O23 2026-11-12: a chunk whose sampled judge failed is written without the judge's WRONG and "
    "UNSUPPORTED kept sentences; a site the judge called incoherent is not written"
)
#: Owner-side decision O32 of 2026-12-21 extends the rule to the texts lane WN writes: the judge
#: reads **every** text (never a sample), so its record is there for each of them - with drops or
#: without - and replaces the pilot's "0 WRONG" as the gate's approval (`wc/cli.py judge-drops`,
#: `judge/O32.json`). What is served is the text the judge read less the sentences it did not call
#: SUPPORTED, with at least `MIN_PUBLISHED` sentences, one of which names the site, and coherent.
O32_DECISION = (
    "O32 2026-12-21: the judge reads every written text and only the sentences it calls SUPPORTED "
    "are published; a text needs a sentence that names the site and at least two sentences, and "
    "an incoherent one is not written"
)
#: Every decision a judge record may name.
JUDGE_DECISIONS = frozenset({O23_DECISION, O32_DECISION})
#: The least number of sentences of a text written under O32.
MIN_PUBLISHED = 2
#: The journal evidence's key of a run written under O23 or O32: `{decision, decision_sha256, judge,
#: judged_sha256, drops}` - the decision file's sha256, the judge's `answered_by` and the sha256 of
#: the text the judge was shown (both `None` for a site outside the sample, whose `drops` are empty),
#: and the judge's drops by sentence number.
JUDGE_KEY = "judge"
_JUDGE_RECORD_KEYS = frozenset({"decision", "decision_sha256", "judge", "judged_sha256", "drops"})
#: The check record's key of a text the judge's drops shortened: `{decision, dropped}`. Its
#: `verified_sha256` stays the sha256 of the text the last verifier confirmed - which is then not
#: the served text, and this key says why. Under O32 every record has it, with the sha256 of the
#: text the judge read (`judged_sha256`); `dropped` is empty where the judge took nothing.
JUDGED_KEY = "judged"
_JUDGED_KEYS = frozenset({"decision", "dropped"})
_JUDGED_WHOLE_KEYS = _JUDGED_KEYS | {"judged_sha256"}


def judge_drops_of(record: Any) -> dict[int, DropReason]:
    """The judge's drops an O23 evidence record names (`JUDGE_KEY`), read strictly."""
    if not isinstance(record, Mapping) or set(record) != _JUDGE_RECORD_KEYS:
        keys = sorted(record) if isinstance(record, Mapping) else record
        raise WcError(f"the judge record carries {keys!r}, not {sorted(_JUDGE_RECORD_KEYS)}")
    if record["decision"] not in JUDGE_DECISIONS:
        raise WcError(f"the judge record names {record['decision']!r}, not decision O23 or O32")
    M._need_hex(record["decision_sha256"], "judge.decision_sha256")
    drops = record["drops"]
    if not isinstance(drops, Mapping):
        raise WcError("judge.drops is an object of sentence number -> reason")
    if record["judged_sha256"] is None:
        if record["judge"] is not None or drops:
            raise WcError("a site outside the judge's sample names no judge and no drop")
    else:
        M._need_hex(record["judged_sha256"], "judge.judged_sha256")
        M._need_text(record["judge"], "judge.judge")
    out: dict[int, DropReason] = {}
    for key, reason in drops.items():
        if not isinstance(key, str) or not key.isdigit() or int(key) < 1:
            raise WcError(f"judge.drops: {key!r} is not a sentence number")
        if reason not in {r.value for r in JUDGE_REASONS}:
            raise WcError(f"judge.drops: S{key} {reason!r} is not one of the judge's reasons")
        out[int(key)] = DropReason(reason)
    return dict(sorted(out.items()))


def apply_judge_drops(decisions: Sequence[Decision], record: Mapping[str, Any]) -> list[Decision]:
    """The verified decisions less the judge's WRONG and UNSUPPORTED kept sentences (decision O23),
    then the pronoun rule (`follow_drops`): a kept sentence that leans on one the judge took goes
    too. Only a kept sentence can be dropped; nothing is ever added back."""
    drops = judge_drops_of(record)
    kept = set(kept_numbers(decisions))
    stray = sorted(set(drops) - kept)
    if stray:
        raise WcError(f"the judge drops {stray}, which the verified text does not keep")
    if not drops:
        return list(decisions)
    return follow_drops(
        [
            dataclasses.replace(d, verdict=Verdict.DROP, remove=None, reason=drops[d.n])
            if d.n in drops
            else d
            for d in decisions
        ]
    )


# ------------------------------------------------------------------------------ the record
_CHECK_KEYS = frozenset(
    {
        "v",
        "run",
        "checker",
        "checked_sha256",
        "kept",
        "of",
        "trimmed",
        "sentences",
        "desc_sha256",
        "verifiers",
        "verified_sha256",
    }
)
_SENTENCE_KEYS = frozenset({"n", "verdict", "reason", "cites", "quote_sha256"})


def _need_o23_record(judged: Any, by_judge: Sequence[int], what: str) -> None:
    """The O23 part of a public record (`JUDGED_KEY`): exactly the sentences the judge dropped."""
    if not isinstance(judged, Mapping) or set(judged) != _JUDGED_KEYS:
        raise ValueError(f"{what}: {judged!r} is not {sorted(_JUDGED_KEYS)}")
    if judged["decision"] != O23_DECISION:
        raise ValueError(f"{what} names {judged['decision']!r}, not decision O23")
    if judged["dropped"] != by_judge or not by_judge:
        raise ValueError(f"{what}: dropped {judged['dropped']!r}, the sentences say {by_judge}")


@dataclass(frozen=True)
class CheckedSentence:
    """One sentence of the checked text in the public record: its verdict, the citation numbers
    its markers carry and the sha256 of each verified quote (the words stay in the journal)."""

    n: int
    verdict: Verdict
    reason: DropReason | None
    cites: tuple[int, ...]
    quote_sha256: tuple[str, ...]

    def __post_init__(self) -> None:
        M._need_int(self.n, "check sentence n", minimum=1)
        M._need_member(self.verdict, Verdict, f"check sentence {self.n}: verdict")
        kept = self.verdict in KEPT
        if kept == (self.reason is not None):
            raise ValueError(f"check sentence {self.n}: a reason belongs to a dropped sentence")
        if self.reason is not None:
            M._need_member(self.reason, DropReason, f"check sentence {self.n}: reason")
        if kept != bool(self.cites) or kept != bool(self.quote_sha256):
            raise ValueError(
                f"check sentence {self.n}: a kept sentence cites and has verified quotes, a "
                "dropped one neither"
            )
        for number in self.cites:
            M._need_int(number, f"check sentence {self.n}: cite", minimum=1)
        if len(set(self.cites)) != len(self.cites):
            raise ValueError(f"check sentence {self.n}: a citation number repeats")
        for digest in self.quote_sha256:
            M._need_hex(digest, f"check sentence {self.n}: quote_sha256")

    def to_dict(self) -> dict[str, Any]:
        return {
            "n": self.n,
            "verdict": self.verdict.value,
            "reason": None if self.reason is None else self.reason.value,
            "cites": list(self.cites),
            "quote_sha256": list(self.quote_sha256),
        }

    @classmethod
    def from_dict(cls, data: Any) -> CheckedSentence:
        d = M._obj(data, "check sentence", _SENTENCE_KEYS)
        if not isinstance(d["cites"], list) or not isinstance(d["quote_sha256"], list):
            raise ValueError("check sentence: cites and quote_sha256 are lists")
        return cls(
            n=d["n"],
            verdict=Verdict(d["verdict"]),
            reason=None if d["reason"] is None else DropReason(d["reason"]),
            cites=tuple(d["cites"]),
            quote_sha256=tuple(d["quote_sha256"]),
        )


@dataclass(frozen=True)
class DescriptionCheck:
    """`raw_data._description_check` v2: that the served text was checked sentence by sentence,
    by whom, what stayed, the text it describes (`desc_sha256`, like the provenance's), and who
    verified it (`verifiers`, one agent per verification round) and which text the last one was
    shown and confirmed (`verified_sha256`: the round's recorded `text_sha256`, which
    `run_verification` holds to what the check composes and `wc_problems` to the served text's)."""

    run: str
    checker: str
    checked_sha256: str  #: the stored March text that was checked, markers included
    kept: int
    of: int
    trimmed: int
    sentences: tuple[CheckedSentence, ...]
    desc_sha256: str
    verifiers: tuple[str, ...]  #: the agents that verified the text, one per round, in order
    verified_sha256: str  #: the recorded sha256 of the text the last verifier confirmed
    v: int = CHECK_VERSION
    #: decision O23: the sentences the chunk's sampled judge dropped from the verified text
    #: (`{decision, dropped}`, `JUDGED_KEY`); `None` for a text served as its verifier confirmed it
    judged: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.v != CHECK_VERSION or isinstance(self.v, bool):
            raise ValueError(f"check.v: {self.v!r} is not version {CHECK_VERSION}")
        M._need_text(self.run, "check.run")
        if self.checker not in M.AI_SYSTEMS:
            raise ValueError(
                f"check.checker: {self.checker!r} is not one of {sorted(M.AI_SYSTEMS)!r}"
            )
        M._need_hex(self.checked_sha256, "check.checked_sha256")
        M._need_hex(self.desc_sha256, "check.desc_sha256")
        M._need_hex(self.verified_sha256, "check.verified_sha256")
        if (
            not isinstance(self.verifiers, tuple)
            or not 1 <= len(self.verifiers) <= len(VERIFY_STAGES)
            or len(set(self.verifiers)) != len(self.verifiers)
        ):
            raise ValueError(
                f"check.verifiers: {self.verifiers!r} is not one distinct agent per verification "
                f"round (1 to {len(VERIFY_STAGES)}): a kept text is published only verified"
            )
        for name in self.verifiers:
            M._need_text(name, "check.verifiers")
        if [s.n for s in self.sentences] != list(range(1, len(self.sentences) + 1)):
            raise ValueError("check.sentences: not numbered 1..m in order")
        kept = [s for s in self.sentences if s.verdict in KEPT]
        trimmed = [s for s in kept if s.verdict is Verdict.KEEP_TRIMMED]
        if (self.kept, self.of, self.trimmed) != (len(kept), len(self.sentences), len(trimmed)):
            raise ValueError(
                f"check: kept {self.kept} of {self.of}, trimmed {self.trimmed} is not what its "
                f"sentences say ({len(kept)} of {len(self.sentences)}, {len(trimmed)})"
            )
        if not kept:
            raise ValueError("check: a record describes a kept text; nothing kept is a clear")
        by_judge = [s.n for s in self.sentences if s.reason in JUDGE_REASONS]
        if self.judged is None:
            if by_judge:
                raise ValueError(f"check: S{by_judge} dropped by the judge without the O23 record")
            return
        if isinstance(self.judged, Mapping) and self.judged.get("decision") == O32_DECISION:
            self._whole_judged(by_judge)
            return
        _need_o23_record(self.judged, by_judge, "check.judged")

    def _whole_judged(self, by_judge: Sequence[int]) -> None:
        """Decision O32: the judge read this text; what is served is that text, or less its drops."""
        judged = self.judged
        assert judged is not None
        if set(judged) != _JUDGED_WHOLE_KEYS:
            raise ValueError(f"check.judged: {judged!r} is not {sorted(_JUDGED_WHOLE_KEYS)}")
        M._need_hex(judged["judged_sha256"], "check.judged.judged_sha256")
        if judged["dropped"] != list(by_judge):
            raise ValueError(
                f"check.judged: dropped {judged['dropped']!r}, the sentences say {by_judge}"
            )
        if (judged["judged_sha256"] == self.desc_sha256) == bool(by_judge):
            raise ValueError(
                "check.judged: the served text is the one the judge read exactly when the judge "
                f"dropped nothing (dropped {by_judge})"
            )

    def to_dict(self) -> dict[str, Any]:
        judged = {} if self.judged is None else {JUDGED_KEY: dict(self.judged)}
        return {
            **judged,
            "v": self.v,
            "run": self.run,
            "checker": self.checker,
            "checked_sha256": self.checked_sha256,
            "kept": self.kept,
            "of": self.of,
            "trimmed": self.trimmed,
            "sentences": [sentence.to_dict() for sentence in self.sentences],
            "desc_sha256": self.desc_sha256,
            "verifiers": list(self.verifiers),
            "verified_sha256": self.verified_sha256,
        }

    @classmethod
    def from_dict(cls, data: Any) -> DescriptionCheck:
        judged = isinstance(data, dict) and JUDGED_KEY in data
        d = M._obj(data, "check", _CHECK_KEYS | {JUDGED_KEY} if judged else _CHECK_KEYS)
        if not isinstance(d["sentences"], list) or not isinstance(d["verifiers"], list):
            raise ValueError("check.sentences and check.verifiers are lists")
        for key in ("kept", "of", "trimmed"):
            M._need_int(d[key], f"check.{key}", minimum=0)
        return cls(
            v=d["v"],
            run=d["run"],
            checker=d["checker"],
            checked_sha256=d["checked_sha256"],
            kept=d["kept"],
            of=d["of"],
            trimmed=d["trimmed"],
            sentences=tuple(CheckedSentence.from_dict(s) for s in d["sentences"]),
            desc_sha256=d["desc_sha256"],
            verifiers=tuple(d["verifiers"]),
            verified_sha256=d["verified_sha256"],
            judged=d[JUDGED_KEY] if judged else None,
        )


def check_record(
    decisions: Sequence[Decision],
    composed: Composed,
    quotes: Mapping[int, Sequence[Quote]],
    *,
    run: str,
    checked: str | None,
    verification: Mapping[str, Any],
    checker: str,
    judge: Mapping[str, Any] | None = None,
) -> DescriptionCheck:
    """The public record of a kept text: every sentence's verdict, the numbers its markers carry
    and the sha256 of each verified quote; `checked` is the stored text that was asked, and
    `verification` the site's verification record (`apply_verification`), whose verifiers and the
    recorded sha256 of the text the last one was shown (its round's `text_sha256`) the record
    names - a kept text is published only verified. A site that had no description (lane WN) was
    asked about no stored text: `checked` is `None` and `checked_sha256` the sha256 of the empty
    text. `checker` is the disclosure the record names (one of `model4.AI_SYSTEMS`): a new write
    passes the disclosure `model4.ai_system_for` derives from the answering models; the acceptance passes the written record's own, because a text written
    before 2026-10-01 truthfully names `AI_SYSTEM_OPUS` and must re-check as written. `judge` is
    the evidence's O23 record (`JUDGE_KEY`): a text its drops shortened names them (`JUDGED_KEY`)."""
    if composed.description is None:
        raise WcError("a cleared site has no check record")
    if verification["status"] not in CONFIRMED:
        raise WcError(f"a kept text is published only verified, not {verification['status']!r}")
    rounds = verification["rounds"]
    judged: dict[str, Any] | None = None
    if judge is not None and judge["decision"] == O32_DECISION:
        judged = {
            "decision": O32_DECISION,
            "dropped": sorted(judge_drops_of(judge)),
            "judged_sha256": judge["judged_sha256"],
        }
    elif judge is not None and judge_drops_of(judge):
        judged = {"decision": O23_DECISION, "dropped": sorted(judge_drops_of(judge))}
    return DescriptionCheck(
        run=run,
        checker=checker,
        checked_sha256=M.text_sha256(checked or ""),
        kept=sum(d.kept for d in decisions),
        of=len(decisions),
        trimmed=sum(d.verdict is Verdict.KEEP_TRIMMED for d in decisions),
        sentences=tuple(
            CheckedSentence(
                n=d.n,
                verdict=d.verdict,
                reason=d.reason,
                cites=cites,
                quote_sha256=tuple(M.text_sha256(q.quote) for q in quotes.get(d.n, ()))
                if d.kept
                else (),
            )
            for d, cites in zip(decisions, composed.cites, strict=True)
        ),
        desc_sha256=M.text_sha256(composed.description),
        verifiers=tuple(r["answered_by"] for r in rounds),
        verified_sha256=rounds[-1]["text_sha256"],
        judged=judged,
    )


# ------------------------------------------------------------------------------ the raw_data
class Marking(StrEnum):
    """What the stored text is, as far as the AI disclosure goes."""

    #: lane L's provenance: a March text, marked
    L = "L"
    #: no provenance, yet lane L's own rule (`legacy4.legacy_provenance`: the text differs from the
    #: pre-March snapshot) says the March chain wrote it - a site whose P4 write a revert took back
    #: (the revert restores the raw_data from before lane L), or one lane L never reached
    MARCH = "march-unmarked"
    #: HUMAN_ONLY D7: the text is the pre-March one, or the site is not in the snapshot - nothing
    #: proves where it came from, so nothing is claimed
    UNCLAIMED = "unclaimed"
    #: a site-list run (2026-10-01): a Phase-4 text, lane W/S/T/R's full provenance. Its sentences
    #: are only kept or dropped (a trim could not be written into the provenance's spans), and the
    #: provenance it keeps is the old one filtered to the kept sentences (`filtered_provenance`)
    PHASE4 = "phase4"
    #: a site-list run: a text lane WN wrote (`model4.WebProvenance`); asked again, it stays lane N's
    WEB = "web"
    #: lane WN: the site has no description (NULL or blank); the text is written new, lane N's
    NONE = "none"


def is_empty(text: str | None) -> bool:
    """No description: NULL or blank - lane WN's population, and `Marking.NONE`."""
    return text is None or not text.strip()


def old_marking(site: M.PlanSite, *, listed: bool = False) -> Marking:
    """How the stored text is marked (`Marking`). A site without a description is `NONE` (it carries
    none of WC's three keys: they belong to a text). A full Phase-4 provenance, a lane-N one, a record
    that does not parse, and a text lane WC checked before are not a normal run's to check (`WcError`,
    `ValueError`); a site-list run (`listed`, 2026-10-01) asks them too - the marking is then what the
    stored provenance says (a check record beside it is replaced by the new one)."""
    raw = site.raw_data or {}
    if is_empty(site.description):
        stale = sorted(WC_KEYS & raw.keys())
        if stale:
            raise WcError(f"no description beside {stale} in raw_data: a cleared site carries none")
        return Marking.NONE
    if ENRICH_KEY in raw:
        raise WcError("the stored text was enriched: neither a check nor a list run asks it again")
    if CHECK_KEY in raw and not listed:
        raise WcError("the stored text was checked sentence by sentence before")
    if M.PROVENANCE_KEY in raw:
        provenance = M.provenance_from_dict(raw[M.PROVENANCE_KEY])
        if isinstance(provenance, M.LegacyProvenance):
            return Marking.L
        if not listed:
            raise WcError(f"lane {provenance.lane.value} wrote this text in Phase 4")
        return Marking.WEB if isinstance(provenance, M.WebProvenance) else Marking.PHASE4
    return Marking.UNCLAIMED if legacy4.legacy_provenance(site) is None else Marking.MARCH


def marking_record(site: M.PlanSite, *, listed: bool = False) -> dict[str, Any]:
    """The journal evidence's `marking`: how the checked text was marked (`old_marking`) and what
    lane L's claim rests on - whether the site is in the pre-March snapshot and the sha256 of its
    text there (`None` when it holds none) - so the disclosure a written text needs can be asked
    of the database alone (`disclosure_problems`)."""
    snapshot = site.snapshot_description
    return {
        "old": old_marking(site, listed=listed).value,
        "in_snapshot": site.in_snapshot,
        "snapshot_sha256": None if snapshot is None else M.text_sha256(snapshot),
    }


#: The key of the evidence's `marking` for a text that replaces a stored one (decision O34):
#: `{reason, of, flawed}` - why, how many sentences the stored text has and which of them a finding
#: names. The marking's `old` stays what the stored text was.
REPLACED_KEY = "replaced"
_REPLACED_KEYS = frozenset({"reason", "of", "flawed"})


def written_marking(marking: Mapping[str, Any]) -> str:
    """The marking whose provenance the written text carries: the asked text's own, or lane N's for a
    text that replaces it (O34) - it was written from web pages, whatever stood there before."""
    return Marking.WEB.value if REPLACED_KEY in marking else str(marking["old"])


def replaced_record(reason: str, *, of: int, flawed: Sequence[int]) -> dict[str, Any]:
    return {"reason": reason, "of": of, "flawed": sorted(flawed)}


def sound_sentences(record: Mapping[str, Any]) -> int:
    """How many sentences of the replaced text have no finding."""
    return int(record["of"]) - len(record["flawed"])


def replacement_problems(evidence: Mapping[str, Any], description: str | None) -> list[str]:
    """Decision O34, asked by the build, the writer and the acceptance: a text that replaces a stored
    one names the decision and what it replaced, never clears the site, and has at least as many
    judged sentences as the stored text had without a finding."""
    record = evidence["marking"].get(REPLACED_KEY)
    if (record is None) != (evidence["decision"] != EVIDENCE_DECISION_REPLACE):
        return ["the evidence's decision and its marking disagree on whether a text was replaced"]
    if record is None:
        return []
    checked = evidence["checked"]
    if set(record) != _REPLACED_KEYS or is_empty(checked):
        return [f"the replaced text's record is not {sorted(_REPLACED_KEYS)} of a stored text"]
    problems = []
    of, flawed = record["of"], list(record["flawed"])
    if of != len(checked_sentences(checked)) or not record["reason"]:
        problems.append("the replaced text's record is not that of the checked text")
    if flawed != sorted(set(flawed)) or any(not 1 <= n <= of for n in flawed):
        problems.append(f"the findings name sentences {flawed} of a text of {of}")
    if description is None:
        problems.append("a replacement leaves the site with a text (O34)")
    elif evidence["kept"] < sound_sentences(record):
        problems.append(
            f"{evidence['kept']} judged sentence(s) replace a text with {sound_sentences(record)} "
            "sentence(s) without a finding: the old text stays (O34)"
        )
    return problems


def old_marking_problems(
    marking: Mapping[str, Any], checked: str | None, old_raw: Mapping[str, Any] | None
) -> list[str]:
    """Is the recorded old marking the one the checked pair carries? Lane L's provenance in the
    old `raw_data` is `L`; without one, lane L's rule on the snapshot record decides - the checked
    text differs from the pre-March one: `march-unmarked`, else `unclaimed`. The writer asks this
    of the row's own old value, so a recorded marking cannot excuse a missing footnote."""
    stored = (old_raw or {}).get(M.PROVENANCE_KEY)
    if stored is not None:
        try:
            provenance = M.provenance_from_dict(stored)
        except ValueError as exc:
            return [f"the checked text's provenance does not read: {exc}"]
        if isinstance(provenance, M.LegacyProvenance):
            derived = Marking.L
        elif isinstance(provenance, M.WebProvenance):
            derived = Marking.WEB
        else:
            derived = Marking.PHASE4
    elif is_empty(checked):
        derived = Marking.NONE
    elif marking["in_snapshot"] and M.text_sha256(checked) != marking["snapshot_sha256"]:
        derived = Marking.MARCH
    else:
        derived = Marking.UNCLAIMED
    if marking["old"] != derived.value:
        return [f"the recorded marking {marking['old']!r} is not the pair's {derived.value!r}"]
    return []


#: The provenance a written text must carry, by the marking of the text that was asked (the others -
#: lane L's marked and unmarked March texts and the unclaimed - are `disclosure_problems`' own).
_WANTED_PROVENANCE: Mapping[str, type] = {
    Marking.PHASE4.value: M.Provenance,
    Marking.WEB.value: M.WebProvenance,
    Marking.NONE.value: M.WebProvenance,
}


def disclosure_problems(
    marking: Mapping[str, Any], description: str | None, raw_data: Mapping[str, Any] | None
) -> list[str]:
    """The AI disclosure (EU AI Act) a written pair must carry, required and not only checked where
    present (the review of 2026-09-26): a kept text of a March text (`L`, `march-unmarked`) carries
    lane L's provenance hashing it - unless the kept text is the pre-March one, which lane L's rule
    never claims (`legacy4.legacy_provenance`); every other pair - an unclaimed text (HUMAN_ONLY D7),
    a cleared site - carries none. A Phase-4 text (`PHASE4`) keeps its full provenance, a text lane
    WN wrote or wrote again (`NONE`, `WEB`) carries lane N's: required, hashing the written text; so
    does a text that replaced another (`written_marking`)."""
    wanted = _WANTED_PROVENANCE.get(written_marking(marking))
    if wanted is M.Provenance and marking.get("enriched"):
        wanted = M.EnrichedProvenance  # lane E (`enriched_provenance`): the W/S text, extended
    if wanted is not None:
        stored = (raw_data or {}).get(M.PROVENANCE_KEY)
        if description is None:
            return ["a provenance beside a cleared description"] if stored is not None else []
        if stored is None:
            return [f"the AI disclosure is missing: a {marking['old']} text carries its provenance"]
        try:
            provenance = M.provenance_from_dict(stored)
        except ValueError as exc:
            return [f"the AI disclosure does not read: {exc}"]
        if not isinstance(provenance, wanted) or provenance.desc_sha256 != M.text_sha256(
            description
        ):
            return [
                f"the AI disclosure is not the {wanted.__name__} of the written text "
                f"(a {marking['old']} text)"
            ]
        return []
    claims = (
        description is not None
        and marking["old"] in (Marking.L.value, Marking.MARCH.value)
        and marking["in_snapshot"]
        and M.text_sha256(description) != marking["snapshot_sha256"]
    )
    stored = (raw_data or {}).get(M.PROVENANCE_KEY)
    if not claims and stored is not None:
        return ["a provenance beside a text that claims no March AI origin"]
    if not claims:
        return []
    if stored is None:
        return ["the AI disclosure is missing: a checked March text carries lane L's provenance"]
    try:
        provenance = M.provenance_from_dict(stored)
    except ValueError as exc:
        return [f"the AI disclosure does not read: {exc}"]
    digest = M.text_sha256(str(description))
    if not isinstance(provenance, M.LegacyProvenance) or provenance.desc_sha256 != digest:
        return ["the AI disclosure is not lane L's provenance of the written text"]
    return []


def filtered_provenance(
    old: M.Provenance, kept: Sequence[int], *, of: int, description: str, ai_system: str
) -> M.Provenance:
    """The Phase-4 provenance of a text whose sentences were checked: the old one filtered to the
    kept sentences (`kept`, 1-based, of the `of` the checked text holds), `desc_sha256` the new
    text's, the sources only the kept sentences still cite, the AI system the new write's
    (`ai_system`, derived from the models that answered, `model4.ai_system_for`: the same marks,
    the attribution and the licence stay true - what was selected from the pinned source is still
    verbatim, only fewer sentences), and the card `None`
    (its items name sentences that are no longer the text's; lane WB writes the new card).

    Refused (`WcError`): a provenance whose published sentences are not the checked sentences one
    for one (the shared splitter and a join of `JOIN_AFTER` disagree - 1 of 2,781 on 2026-10-01), a
    text with no kept sentence, and one whose attribution source no kept sentence cites."""
    if len(old.sentences) != of:
        raise WcError(
            f"the provenance lists {len(old.sentences)} published sentences, the checked text "
            f"{of}: they cannot be matched one for one"
        )
    if not kept:
        raise WcError("a provenance of nothing kept")
    wanted = set(kept)
    sentences = tuple(s for n, s in enumerate(old.sentences, start=1) if n in wanted)
    cited = {sentence.src for sentence in sentences}
    sources = tuple(source for source in old.sources if source.id in cited)
    if old.attribution.url not in {source.url for source in sources}:
        raise WcError(
            "no kept sentence cites the source the attribution names: the text no longer adapts it"
        )
    return dataclasses.replace(
        old,
        ai_system=ai_system,
        sources=sources,
        sentences=sentences,
        card=None,
        desc_sha256=M.text_sha256(description),
    )


def provenance_after(
    site: M.PlanSite,
    description: str,
    *,
    ai_system: str,
    kept: Sequence[int] | None = None,
    of: int | None = None,
    trimmed: int = 0,
    listed: bool = False,
    replaced: bool = False,
) -> M.LegacyProvenance | M.Provenance | M.WebProvenance | None:
    """The provenance the kept text carries: lane L's, hashing the kept text, for a March text -
    marked by lane L, or one lane L's rule claims and no marking carries yet (`Marking.MARCH`: the
    AI footnote must not be missing from a published March text); withdrawn by
    `legacy4.legacy_provenance` should the kept text be the pre-March one. None for an unclaimed
    text (HUMAN_ONLY D7): a trimmed pre-March text is still not the March chain's. Lane N's
    (`model4.WebProvenance`) for a text lane WN wrote (`NONE`, `WEB`). For a Phase-4 text (`PHASE4`,
    site-list runs) the old provenance filtered to the kept sentences (`filtered_provenance`: `kept`
    and `of` name them; a Phase-4 text is never trimmed, `trimmed` must be 0). `ai_system` is the
    disclosure a new write carries, derived from the models that answered
    (`model4.ai_system_for`); lane L's provenance names its own. `replaced` (decision O34): the text
    is a new one written from web pages, so it is lane N's whatever the stored one was."""
    marking = Marking.WEB if replaced else old_marking(site, listed=listed)
    if marking is Marking.UNCLAIMED:
        return None
    if marking in (Marking.NONE, Marking.WEB):
        return M.WebProvenance(desc_sha256=M.text_sha256(description), ai_system=ai_system)
    if marking is Marking.PHASE4:
        if trimmed or kept is None or of is None:
            raise WcError("a Phase-4 text is only kept or dropped by sentence, never trimmed")
        old = M.provenance_from_dict((site.raw_data or {})[M.PROVENANCE_KEY])
        if not isinstance(old, M.Provenance):
            raise WcError("a Phase-4 text carries a full provenance")
        return filtered_provenance(old, kept, of=of, description=description, ai_system=ai_system)
    return legacy4.legacy_provenance(
        dataclasses.replace(
            site, description=description, description_sha256=M.text_sha256(description)
        )
    )


def written_raw_data(
    site: M.PlanSite,
    composed: Composed,
    check: DescriptionCheck | None,
    *,
    listed: bool = False,
    replaced: bool = False,
) -> dict[str, Any] | None:
    """The `raw_data` a WC write leaves: the old object less the three WC keys, plus - for a kept
    text - its citations, its check record and the provenance its marking calls for (lane L's moved
    to the kept text, the filtered Phase-4 one, lane N's, or none: `provenance_after`). `None` when
    nothing remains (a cleared site whose `raw_data` held only WC's keys)."""
    new = {key: value for key, value in (site.raw_data or {}).items() if key not in WC_KEYS}
    if composed.description is not None:
        if check is None:
            raise WcError("a kept text is written with its check record")
        new[M.CITATIONS_KEY] = [dict(citation) for citation in composed.citations]
        new[CHECK_KEY] = check.to_dict()
        provenance = provenance_after(
            site,
            composed.description,
            ai_system=check.checker,
            kept=[n for n, cites in enumerate(composed.cites, start=1) if cites],
            of=len(composed.cites),
            trimmed=check.trimmed,
            listed=listed,
            replaced=replaced,
        )
        if provenance is not None:
            new[M.PROVENANCE_KEY] = provenance.to_dict()
    elif check is not None:
        raise WcError("a cleared site carries no check record")
    return new or None


# ------------------------------------------------------------------------------ the invariants
_CITATION_KEYS = frozenset({"n", "url", "title", "domain"})


#: What a text of decision O32 breaks between its two builds, until the judge's record is there
#: (`wc/cli.py build` lets exactly these two pass on the build the judge reads; the writer none).
NOT_THE_VERIFIED_TEXT = (
    "the check record's verified_sha256 is not the sha256 of the description: the served "
    "text is not the one its verifier confirmed"
)
UNJUDGED = "no judge read this text: O32 publishes only what the judge called SUPPORTED"


def wc_problems(
    description: str | None,
    raw_data: Mapping[str, Any] | None,
    *,
    marking: str | None = None,
) -> list[str]:
    """What a WC-written site breaks; empty = nothing. The writer's plan, its read-back and the
    acceptance ask exactly this of the stored (or planned) pair:

    * a cleared site (description NULL) carries none of the three WC keys;
    * a kept text carries its check record, whose `desc_sha256` is the text's; lane L's provenance
      where present, whose `desc_sha256` is the text's too (D4) - or, when the recorded
      `marking` (`written_marking`) is a Phase-4 text's, a full provenance, and a lane-N
      text's (`none`, `web`), `model4.WebProvenance`; citations of exactly the numbers
      its markers use, numbered 1..N by first use, each `{n, url, title, domain}` with the URL's
      host as the domain (D1); and the check record's kept sentences cite those same numbers.
    """
    raw = dict(raw_data or {})
    if description is None:
        present = sorted(WC_KEYS & raw.keys())
        return [f"a cleared description beside {present} in raw_data"] if present else []
    if ENRICH_KEY in raw:
        return enrichment_pair_problems(description, raw, marking=marking)
    problems: list[str] = []
    digest = M.text_sha256(description)
    try:
        check = DescriptionCheck.from_dict(raw.get(CHECK_KEY))
    except (ValueError, KeyError) as exc:
        return [f"the check record does not read: {exc}"]
    if check.desc_sha256 != digest:
        problems.append("the check record's desc_sha256 is not the sha256 of the description")
    if check.judged is not None and check.judged["decision"] == O32_DECISION:
        # the judge, not the verifier, read the text last (`DescriptionCheck._whole_judged`)
        if check.kept < MIN_PUBLISHED:
            problems.append(f"{check.kept} sentence(s) kept, O32 needs {MIN_PUBLISHED}")
    elif check.judged is not None:
        # decision O23: the judge's drops shortened the verified text, so the served text cannot be
        # the one the verifier confirmed - and must not be
        if check.verified_sha256 == digest:
            problems.append(
                "the check record names the judge's drops (O23) beside the verified text unchanged"
            )
    elif check.verified_sha256 != digest:
        problems.append(NOT_THE_VERIFIED_TEXT)
    if M.PROVENANCE_KEY in raw:
        try:
            provenance = M.provenance_from_dict(raw[M.PROVENANCE_KEY])
        except ValueError as exc:
            provenance = None
            problems.append(f"the provenance does not read: {exc}")
        allowed = _WANTED_PROVENANCE.get(str(marking), M.LegacyProvenance)
        if provenance is not None and not isinstance(provenance, allowed):
            problems.append(f"a lane-{provenance.lane.value} provenance beside a checked text")
        elif provenance is not None and provenance.desc_sha256 != digest:
            problems.append("the provenance's desc_sha256 is not the sha256 of the description")
    try:
        listed = entries(raw.get(M.CITATIONS_KEY), "wc")
    except ValueError as exc:
        return [*problems, str(exc)]
    for entry in listed:
        if set(entry) != _CITATION_KEYS:
            problems.append(f"citation {entry.get('n')} carries {sorted(entry)}")
        elif entry["domain"] != A.domain_of(entry["url"]):
            problems.append(f"citation {entry['n']}: domain {entry['domain']!r} is not its host")
    sequence = marker_sequence(description)
    first_use = list(dict.fromkeys(sequence))
    numbers = [entry["n"] for entry in listed]
    if first_use != list(range(1, len(first_use) + 1)):
        problems.append(f"the markers {first_use} are not numbered 1..N by first use")
    if sorted(numbers) != sorted(set(first_use)) or len(set(numbers)) != len(numbers):
        problems.append(f"the markers {first_use} and the citations {numbers} disagree (D1)")
    cited = sorted({n for sentence in check.sentences for n in sentence.cites})
    if cited != sorted(set(first_use)):
        problems.append(f"the check record cites {cited}, the markers {sorted(set(first_use))}")
    return problems


# ------------------------------------------------------------------------------ the evidence
#: The journal evidence's keys (one dict for both rows of a site, like Phase 4's p_evidence): the
#: stored text that was asked (`checked`) and how it was marked (`marking`, `marking_record`), the
#: description the decisions compose (`description`, `None` for a clear), every sentence's final
#: decision with its decision before the verification (`checked`), the agent's quotes and what the
#: check said of each (`sentences`), the answers they came from, and the verification record
#: (`VERIFICATION_KEY`, `apply_verification`).
EVIDENCE_KEYS = frozenset(
    {
        "group",
        "decision",
        "run",
        "checker",
        "checked",
        "marking",
        "description",
        "kept",
        "of",
        "sentences",
        "answers",
        VERIFICATION_KEY,
    }
)
EVIDENCE_DESCRIPTION = "description"
EVIDENCE_DECISION = "O5 2026-09-26: Satzweise pruefen und kuerzen"
#: Lane WN's journal evidence names the owner decision it executes (2026-10-01).
EVIDENCE_DECISION_WN = "2026-10-01: Neu aus Webquellen"
#: Lane WN's second contract (decision O32): repaired instead of cleared, judged whole.
EVIDENCE_DECISION_WN2 = "2026-12-21: O32 Neu aus Webquellen, jeder Text beurteilt"
#: Decision O34: a text of that contract that replaces a stored one (`replacement_problems`).
EVIDENCE_DECISION_REPLACE = "2026-12-21: O34 neuer Text statt eines fehlerhaften, beurteilt"
#: The evidence decisions whose texts are read by the O32 rule: a verifier's doubt drops the
#: sentence, never the site, and nothing is written that the judge did not read.
WHOLE_JUDGED_DECISIONS = frozenset({EVIDENCE_DECISION_WN2, EVIDENCE_DECISION_REPLACE})
#: Decision O33: a Phase-4 text checked under the rule of its pinned article (`pinned_problems`).
EVIDENCE_DECISION_PINNED = "2026-12-21: O33 Satzweise pruefen, der gepinnte Artikel traegt"


@dataclass(frozen=True)
class WcOutcome:
    """One checked site in the WC gate plan: what its description and raw_data become, and the
    journal evidence both rows carry (`EVIDENCE_KEYS`)."""

    site_id: str
    description: str | None
    raw_data: dict[str, Any] | None
    evidence: dict[str, Any]

    def __post_init__(self) -> None:
        M._need_text(self.site_id, "outcome.site_id")
        M._need_opt_text(self.description, f"{self.site_id}: outcome.description")
        if self.raw_data is not None and not isinstance(self.raw_data, dict):
            raise ValueError(f"{self.site_id}: outcome.raw_data is not an object or null")
        if isinstance(self.evidence, dict) and VERIFICATION_KEY not in self.evidence:
            raise ValueError(
                f"{self.site_id}: the outcome carries no verification - it was built before the "
                "verify stage and is never written (verify-export, verify-import, build again)"
            )
        if not isinstance(self.evidence, dict) or set(self.evidence) != evidence_keys(
            self.evidence
        ):
            keys = sorted(self.evidence) if isinstance(self.evidence, dict) else self.evidence
            raise ValueError(f"{self.site_id}: outcome.evidence carries {keys}")
        if self.evidence[EVIDENCE_DESCRIPTION] != self.description:
            raise ValueError(f"{self.site_id}: the evidence names another description")

    def to_dict(self) -> dict[str, Any]:
        return {
            "site_id": self.site_id,
            "description": self.description,
            "raw_data": self.raw_data,
            "evidence": self.evidence,
        }

    @classmethod
    def from_dict(cls, data: Any) -> WcOutcome:
        d = M._obj(data, "outcome", frozenset({"site_id", "description", "raw_data", "evidence"}))
        return cls(
            site_id=d["site_id"],
            description=d["description"],
            raw_data=d["raw_data"],
            evidence=d["evidence"],
        )


def decisions_of(evidence: Mapping[str, Any]) -> tuple[list[Decision], dict[int, list[Quote]]]:
    """The final decisions and verified quotes a WC journal evidence records."""
    decisions: list[Decision] = []
    verified: dict[int, list[Quote]] = {}
    for entry in evidence["sentences"]:
        verdict = Verdict(entry["verdict"])
        decisions.append(
            Decision(
                n=entry["n"],
                sentence=entry["sentence"],
                verdict=verdict,
                remove=entry["remove"],
                reason=None if entry["reason"] is None else DropReason(entry["reason"]),
            )
        )
        if verdict in KEPT:
            verified[entry["n"]] = [
                Quote(url=q["url"], title=q["title"], quote=q["quote"])
                for q in entry["quotes"]
                if q["verified"]
            ]
    return decisions, verified


def checked_of(evidence: Mapping[str, Any]) -> tuple[list[Decision], dict[int, list[Quote]]]:
    """The decisions a WC journal evidence records from before the verification (each sentence's
    `checked`: the check rounds and the pronoun rule), and the verified quotes of every sentence
    the check kept - what the verification started from (`apply_verification`)."""
    decisions: list[Decision] = []
    verified: dict[int, list[Quote]] = {}
    for entry in evidence["sentences"]:
        checked = entry["checked"]
        verdict = Verdict(checked["verdict"])
        reason = None if checked["reason"] is None else DropReason(checked["reason"])
        if reason in VERIFY_REASONS or reason in JUDGE_REASONS:
            raise WcError(f"S{entry['n']}: a check decision carries the verification's {reason}")
        decisions.append(
            Decision(entry["n"], entry["sentence"], verdict, checked["remove"], reason)
        )
        if verdict in KEPT:
            verified[entry["n"]] = [
                Quote(url=q["url"], title=q["title"], quote=q["quote"])
                for q in entry["quotes"]
                if q["verified"]
            ]
    return decisions, verified


def verification_problems(evidence: Mapping[str, Any], description: str | None) -> list[str]:
    """Did the site pass its verification, as the journal evidence records it? The record is there
    and is exactly what its rounds give from the check's decisions (`apply_verification`: every
    round read over the text it recorded, so a check that moved under it is refused); the
    evidence's final decisions are the verified ones; a kept text is the one the last verifier
    confirmed (`text_sha256`) and a cleared site's verification ended cleared or had nothing to
    verify; and no verifier is an agent that checked the site, none verified it twice. The writer's
    plan, `build` and the acceptance ask it: a plan built before the verify stage, or whose record
    was edited, is never written."""
    record = evidence.get(VERIFICATION_KEY)
    if not isinstance(record, Mapping) or set(record) != _RECORD_KEYS:
        return [
            "the site carries no verification record: its text was never verified (a plan "
            "built before the verify stage is never written)"
        ]
    whole = evidence.get("decision") in WHOLE_JUDGED_DECISIONS
    pinned = evidence.get("decision") == EVIDENCE_DECISION_PINNED
    try:
        before, quotes = checked_of(evidence)
        given = [{key: r[key] for key in ROUND_KEYS} for r in record["rounds"]]
        final, expected = apply_verification(
            before, quotes, given, base=base_of(evidence), whole_judged=whole, pinned=pinned
        )
        confirmed = compose(final, quotes, base=base_of(evidence)).description
        recorded, _ = decisions_of(evidence)
        judge = evidence.get(JUDGE_KEY)
        judge_drops = {} if judge is None else judge_drops_of(judge)
        if judge is not None:
            final = apply_judge_drops(final, judge)
    except (KeyError, TypeError, ValueError) as exc:
        return [f"the verification does not read: {exc}"]
    problems: list[str] = []
    if dict(record) != expected:
        problems.append("the verification record is not what its rounds give")
    if final != recorded:
        problems.append("the evidence's decisions are not the verified ones")
    if pinned:
        problems.extend(pinned_problems(evidence))
    verified = expected["status"] in CONFIRMED
    if not whole and judge is not None and judge["decision"] == O32_DECISION:
        problems.append("the judge record names O32, the evidence is no text of that decision")
    if whole and description is not None:
        problems.extend(_whole_judged_problems(judge, confirmed))
    elif (
        judge is not None
        and judge["judged_sha256"] is not None
        and (not verified or expected["rounds"][-1]["text_sha256"] != judge["judged_sha256"])
    ):
        problems.append("the judge was not shown the text the last verifier confirmed (O23)")
    # a text the judge's drops took whole is cleared (O23); without them, verified is published
    published = verified and bool(kept_numbers(final))
    if (description is not None) != published:
        problems.append(
            f"a {'kept' if description is not None else 'cleared'} description beside a "
            f"verification that ended {expected['status']}"
            + (f" and the judge's drops {sorted(judge_drops)}" if judge_drops else "")
        )
    elif (
        published
        and not whole
        and not judge_drops
        and expected["rounds"][-1]["text_sha256"] != M.text_sha256(str(description))
    ):
        problems.append("the description is not the text the last verifier confirmed")
    checkers = {agent_name(attempt["answered_by"]) for attempt in evidence["answers"]}
    names = [agent_name(r["answered_by"]) for r in expected["rounds"]]
    for name in names:
        if name in checkers:
            problems.append(
                f"the verifier {name} checked this site: a verification is an independent agent's"
            )
    if len(set(names)) != len(names):
        problems.append("one agent verified the site twice: verify2 is a new agent's")
    return problems


def pinned_problems(evidence: Mapping[str, Any]) -> list[str]:
    """Decision O33: a sentence of a text copied from a pinned article is dropped only when a source
    contradicts it, when it is about another place, or when it has lost its referent - the first two
    with a quote code found. A drop for want of a second source, for a quote no page holds
    (`unverified`) or because a verifier cleared the text is none of them: the text stays."""
    if evidence["marking"]["old"] != Marking.PHASE4.value:
        return [f"decision O33 names a {evidence['marking']['old']} text, not a pinned one"]
    problems = []
    for entry in evidence["sentences"]:
        if entry["reason"] is None:
            continue
        reason = DropReason(entry["reason"])
        if reason in (DropReason.CONTRADICTED, DropReason.OTHER_PLACE):
            if not entry["quotes"] or not all(q["verified"] for q in entry["quotes"]):
                problems.append(f"S{entry['n']}: {reason.value} without a quote code found (O33)")
        elif reason not in _PINNED_DROPS:
            problems.append(f"S{entry['n']}: {reason.value} is no reason to drop it (O33)")
    return problems


#: The drops of a pinned text that need no quote of their own here: a lost referent, what leaned on a
#: dropped sentence, and the verifier's and judge's WRONG, whose found quote `run_verification` and
#: `wc/cli.py o23_decision` ask for before they drop anything.
_PINNED_DROPS = frozenset(
    {
        DropReason.REFERENT_LOST,
        DropReason.LEANS,
        DropReason.VERIFY_WRONG,
        DropReason.VERIFY_INCOHERENT,
        DropReason.JUDGE_WRONG,
    }
)


def proven_drop(evidence: Mapping[str, Any]) -> bool:
    """Did a quote code found show an error in the pinned text: the check's own drop, or a WRONG of any
    verifier (O33), also where another sentence kept the site from being written?"""
    checked = any(
        entry["reason"] in (DropReason.CONTRADICTED.value, DropReason.OTHER_PLACE.value)
        and entry["quotes"]
        and all(quote["verified"] for quote in entry["quotes"])
        for entry in evidence["sentences"]
    )
    return checked or any(
        proven_verdict(verdict) == WRONG
        for given in evidence[VERIFICATION_KEY]["rounds"]
        for verdict in given["verdicts"]
    )


def _whole_judged_problems(judge: Mapping[str, Any] | None, confirmed: str | None) -> list[str]:
    """Decision O32: a kept text was read by the judge, and what the judge read is what the
    verification left (`confirmed`, before the judge's own drops)."""
    if judge is None or judge["judged_sha256"] is None:
        return [UNJUDGED]
    if judge["decision"] != O32_DECISION:
        return [f"the judge record names {judge['decision']!r}, not decision O32"]
    if judge["judged_sha256"] != M.text_sha256(str(confirmed)):
        return ["the judge was not shown the text the verification left (O32)"]
    return []


def _phase4_provenance_problems(
    evidence: Mapping[str, Any], raw_data: Mapping[str, Any] | None
) -> list[str]:
    """A Phase-4 text keeps its provenance filtered to the kept sentences: one published sentence
    per kept sentence of the evidence, no card (`filtered_provenance`)."""
    try:
        provenance = M.provenance_from_dict((raw_data or {})[M.PROVENANCE_KEY])
    except (KeyError, ValueError):
        return []  # `disclosure_problems` names a missing or unreadable one
    if not isinstance(provenance, M.Provenance):
        return []
    problems = []
    if len(provenance.sentences) != evidence["kept"]:
        problems.append(
            f"the provenance lists {len(provenance.sentences)} published sentences, the evidence "
            f"kept {evidence['kept']}"
        )
    if provenance.card is not None:
        problems.append("the provenance still names a card of sentences that changed")
    return problems


def evidence_problems(
    evidence: Mapping[str, Any], description: str | None, raw_data: Mapping[str, Any] | None
) -> list[str]:
    """Is production exactly what the journal's evidence composes? The description from the
    evidence's decisions and verified quotes, its citations, the check record's verdicts, cites,
    quote digests and verifiers, the verification it passed (`verification_problems`), and the AI
    disclosure its recorded marking requires (`disclosure_problems`) - so the database alone
    re-checks every published sentence, its verification and its footnote. The evidence of an
    enrichment (`EVIDENCE_DECISION_ENRICH`) is asked by `enrichment_evidence_problems`."""
    if evidence.get("decision") == EVIDENCE_DECISION_ENRICH:
        return enrichment_evidence_problems(evidence, description, raw_data)
    try:
        decisions, verified = decisions_of(evidence)
        composed = compose(decisions, verified)
        disclosure = disclosure_problems(evidence["marking"], description, raw_data)
    except (KeyError, TypeError, ValueError) as exc:
        return [f"the journal evidence does not compose: {exc}"]
    problems: list[str] = list(disclosure)
    if composed.description != description:
        problems.append("the description is not what the journal evidence composes")
    if written_marking(evidence["marking"]) == Marking.PHASE4.value and description is not None:
        problems.extend(_phase4_provenance_problems(evidence, raw_data))
    problems.extend(replacement_problems(evidence, description))
    problems.extend(verification_problems(evidence, description))
    if description is None:
        return problems
    raw = dict(raw_data or {})
    if raw.get(M.CITATIONS_KEY) != [dict(c) for c in composed.citations]:
        problems.append("the citations are not the pages of the evidence's verified quotes")
    try:
        check = DescriptionCheck.from_dict(raw.get(CHECK_KEY))
        expected = check_record(
            decisions,
            composed,
            verified,
            run=evidence["run"],
            checked=evidence["checked"],
            verification=evidence[VERIFICATION_KEY],
            checker=check.checker,
            judge=evidence.get(JUDGE_KEY),
        )
    except (KeyError, TypeError, ValueError) as exc:
        return [*problems, f"the check record does not read: {exc}"]
    if check != expected:
        problems.append("the check record is not the one the evidence's decisions give")
    return problems


# ------------------------------------------------------------------------------ the enrichment
# Lane E (owner decisions D3, D4 and D21 of 2026-10-08; orchestrator decision X1; runbook
# `docs/procedures/SENTENCE_CHECK.md` section 14). A shown description that is thin (D3), or has no
# sourced open question (D4), or names a disputed matter as settled (D21) gets sentences appended
# that an agent wrote from verbatim quotes of reputable pages. The appended sentences are decided,
# verified and judged exactly as a lane-WN text's are (the decisions below are over the NEW
# sentences, `n` counts them from 1); what differs is the text they are composed into: the stored
# text stays, byte for byte, with its `[n]` markers and its citation list, and the new pages are
# numbered from N+1 (`compose(..., base=)`). The verifier is shown the whole text, so a round's
# `text_sha256` is the sha256 of the whole new description, which is what the record hashes.
ENRICH_VERSION = 1
FACT, DISPUTE_A, DISPUTE_B, OPEN_QUESTION = "fact", "dispute_a", "dispute_b", "open_question"
#: The classes of an appended sentence in the order they are read: facts first, the two positions of
#: a dispute, the open question last (the page pays the hook off at its end).
ENRICH_CLASSES = (FACT, DISPUTE_A, DISPUTE_B, OPEN_QUESTION)
#: The journal evidence of an enrichment names the owner decisions it executes.
EVIDENCE_DECISION_ENRICH = "2026-10-08: D3/D4/D21 Anreicherung"
#: The key that carries what the enrichment adds to `EVIDENCE_KEYS`: the base text, the old check
#: record, the class of each appended sentence and the dispute brief, if any.
ENRICH_EVIDENCE_KEY = "enrichment"
ENRICH_EVIDENCE_KEYS = EVIDENCE_KEYS | {ENRICH_EVIDENCE_KEY}


def evidence_keys(evidence: Any) -> frozenset[str]:
    """The keys the evidence must carry: an enrichment's have one more (`ENRICH_EVIDENCE_KEY`)."""
    enriched = isinstance(evidence, dict) and evidence.get("decision") == EVIDENCE_DECISION_ENRICH
    keys = ENRICH_EVIDENCE_KEYS if enriched else EVIDENCE_KEYS
    # a run written under decision O23 names it in every row's evidence (`JUDGE_KEY`)
    judged = isinstance(evidence, dict) and JUDGE_KEY in evidence
    return keys | {JUDGE_KEY} if judged else keys


def base_problems(text: str, citations: Any) -> list[str]:
    """Why a stored description cannot be enriched, or nothing: it is trimmed, ends on a sentence,
    splits into sentences (`checked_sentences`), and its markers and citation list agree - the
    markers numbered 1..K by first use, the list exactly those K numbers with one distinct URL each.
    The new sentences are appended after it, so none of this may be broken already."""
    if not text.strip():
        return ["the text is empty"]
    problems: list[str] = []
    if text != text.strip():
        problems.append("the text has leading or trailing whitespace")
    try:
        checked_sentences(text)
    except WcError as exc:
        problems.append(f"the text does not split into sentences: {exc}")
    if not ends_like_a_sentence(strip_markers(text)):
        problems.append(
            "the text does not end with . ! or ?: a sentence appended to it would run on"
        )
    try:
        listed = entries(citations, "enrich")
    except ValueError as exc:
        return [*problems, str(exc)]
    first_use = list(dict.fromkeys(marker_sequence(text)))
    if first_use != list(range(1, len(first_use) + 1)):
        problems.append(f"the markers {first_use} are not numbered 1..N by first use")
    numbers = [entry["n"] for entry in listed]
    if sorted(numbers) != sorted(set(first_use)) or len(set(numbers)) != len(numbers):
        problems.append(f"the markers {first_use} and the citations {numbers} disagree")
    urls = [entry.get("url") for entry in listed]
    if any(not isinstance(url, str) or not url for url in urls) or len(set(urls)) != len(urls):
        problems.append("a citation has no URL, or two citations share one")
    return problems


@dataclass(frozen=True)
class Base:
    """The stored text an enrichment is appended to and its citation list as stored (`compose`)."""

    text: str
    citations: tuple[Mapping[str, Any], ...]

    def __post_init__(self) -> None:
        problems = base_problems(self.text, list(self.citations))
        if problems:
            raise WcError("this text cannot be enriched: " + "; ".join(problems))

    @property
    def sentences(self) -> int:
        """How many sentences the stored text holds (`checked_sentences`)."""
        return len(checked_sentences(self.text))

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "citations": [dict(citation) for citation in self.citations]}

    @classmethod
    def from_dict(cls, data: Any) -> Base:
        d = M._obj(data, "enrichment base", frozenset({"text", "citations"}))
        if not isinstance(d["citations"], list):
            raise ValueError("enrichment base: citations is a list")
        return cls(text=d["text"], citations=tuple(dict(c) for c in d["citations"]))


def base_of(evidence: Mapping[str, Any]) -> Base | None:
    """The base an enrichment's evidence appended to, `None` for every other evidence."""
    if evidence.get("decision") != EVIDENCE_DECISION_ENRICH:
        return None
    return Base.from_dict(evidence[ENRICH_EVIDENCE_KEY]["base"])


def classes_of(evidence: Mapping[str, Any]) -> dict[int, str]:
    """Sentence number -> class, as the evidence of an enrichment records them."""
    return {int(n): cls for n, cls in evidence[ENRICH_EVIDENCE_KEY]["classes"].items()}


_ENRICH_SENTENCE_KEYS = frozenset({"n", "class", "verdict", "reason", "cites", "quote_sha256"})
_ENRICH_KEYS = frozenset(
    {
        "v", "run", "writer", "base_sha256", "base_sentences", "base_citations", "base_check",
        "sentences", "desc_sha256", "verifiers", "verified_sha256",
    }
)  # fmt: skip


@dataclass(frozen=True)
class EnrichedSentence:
    """One appended sentence in the public record: its class, its verdict, the citation numbers its
    markers carry (numbers of the whole text, a page the base cites keeps its number) and the sha256
    of each verified quote (the words stay in the journal)."""

    n: int
    kind: str
    verdict: Verdict
    reason: DropReason | None
    cites: tuple[int, ...]
    quote_sha256: tuple[str, ...]

    def __post_init__(self) -> None:
        M._need_int(self.n, "enriched sentence n", minimum=1)
        if self.kind not in ENRICH_CLASSES:
            raise ValueError(
                f"enriched sentence {self.n}: class {self.kind!r} is not one of "
                f"{list(ENRICH_CLASSES)}"
            )
        if self.verdict not in (Verdict.KEEP, Verdict.DROP):
            raise ValueError(f"enriched sentence {self.n}: an appended sentence is kept or dropped")
        kept = self.verdict is Verdict.KEEP
        if kept == (self.reason is not None):
            raise ValueError(f"enriched sentence {self.n}: a reason belongs to a dropped sentence")
        if self.reason is not None:
            M._need_member(self.reason, DropReason, f"enriched sentence {self.n}: reason")
        if kept != bool(self.cites) or kept != bool(self.quote_sha256):
            raise ValueError(
                f"enriched sentence {self.n}: a kept sentence cites and has verified quotes, a "
                "dropped one neither"
            )
        for number in self.cites:
            M._need_int(number, f"enriched sentence {self.n}: cite", minimum=1)
        if len(set(self.cites)) != len(self.cites):
            raise ValueError(f"enriched sentence {self.n}: a citation number repeats")
        for digest in self.quote_sha256:
            M._need_hex(digest, f"enriched sentence {self.n}: quote_sha256")

    def to_dict(self) -> dict[str, Any]:
        return {
            "n": self.n,
            "class": self.kind,
            "verdict": self.verdict.value,
            "reason": None if self.reason is None else self.reason.value,
            "cites": list(self.cites),
            "quote_sha256": list(self.quote_sha256),
        }

    @classmethod
    def from_dict(cls, data: Any) -> EnrichedSentence:
        d = M._obj(data, "enriched sentence", _ENRICH_SENTENCE_KEYS)
        if not isinstance(d["cites"], list) or not isinstance(d["quote_sha256"], list):
            raise ValueError("enriched sentence: cites and quote_sha256 are lists")
        return cls(
            n=d["n"],
            kind=d["class"],
            verdict=Verdict(d["verdict"]),
            reason=None if d["reason"] is None else DropReason(d["reason"]),
            cites=tuple(d["cites"]),
            quote_sha256=tuple(d["quote_sha256"]),
        )


@dataclass(frozen=True)
class DescriptionEnrichment:
    """`raw_data._description_enrichment` v1: that sentences were appended to the stored text, by
    whom, which stayed after the verification, and the text it describes. `desc_sha256` and
    `verified_sha256` are the sha256 of the whole new description: the verifier was shown the whole
    text and confirmed the appended sentences in it, and the card basis (`teaser/run.py`) follows
    `desc_sha256` as it follows the check record's. The stored text's own check record, where it had
    one, moves into `base_check` unchanged - it describes the base (`base_sha256`), not this text."""

    run: str
    writer: str
    base_sha256: str
    base_sentences: int
    base_citations: int
    base_check: Mapping[str, Any] | None
    sentences: tuple[EnrichedSentence, ...]
    desc_sha256: str
    verifiers: tuple[str, ...]
    verified_sha256: str
    v: int = ENRICH_VERSION
    #: decision O23: the appended sentences the chunk's sampled judge dropped (`JUDGED_KEY`)
    judged: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.v != ENRICH_VERSION or isinstance(self.v, bool):
            raise ValueError(f"enrichment.v: {self.v!r} is not version {ENRICH_VERSION}")
        M._need_text(self.run, "enrichment.run")
        if self.writer not in M.AI_SYSTEMS:
            raise ValueError(
                f"enrichment.writer: {self.writer!r} is not one of {sorted(M.AI_SYSTEMS)!r}"
            )
        M._need_hex(self.base_sha256, "enrichment.base_sha256")
        M._need_hex(self.desc_sha256, "enrichment.desc_sha256")
        M._need_hex(self.verified_sha256, "enrichment.verified_sha256")
        if self.desc_sha256 == self.base_sha256:
            raise ValueError("enrichment: the new text is the base text - nothing was appended")
        M._need_int(self.base_sentences, "enrichment.base_sentences", minimum=1)
        M._need_int(self.base_citations, "enrichment.base_citations", minimum=0)
        if self.base_check is not None:
            old = DescriptionCheck.from_dict(self.base_check)
            if old.desc_sha256 != self.base_sha256:
                raise ValueError("enrichment.base_check does not describe the base text")
        if (
            not isinstance(self.verifiers, tuple)
            or not 1 <= len(self.verifiers) <= len(VERIFY_STAGES)
            or len(set(self.verifiers)) != len(self.verifiers)
        ):
            raise ValueError(
                f"enrichment.verifiers: {self.verifiers!r} is not one distinct agent per "
                f"verification round (1 to {len(VERIFY_STAGES)})"
            )
        for name in self.verifiers:
            M._need_text(name, "enrichment.verifiers")
        if [s.n for s in self.sentences] != list(range(1, len(self.sentences) + 1)):
            raise ValueError("enrichment.sentences: not numbered 1..m in order")
        order = [ENRICH_CLASSES.index(s.kind) for s in self.sentences]
        if order != sorted(order):
            raise ValueError(f"enrichment.sentences: classes out of order {list(ENRICH_CLASSES)}")
        kept = [s for s in self.sentences if s.verdict is Verdict.KEEP]
        if not kept:
            raise ValueError("enrichment: a record describes appended sentences; none kept is none")
        fresh = sorted({n for s in kept for n in s.cites if n > self.base_citations})
        if fresh != list(range(self.base_citations + 1, self.base_citations + 1 + len(fresh))):
            raise ValueError(
                f"enrichment: the new citation numbers {fresh} do not follow the base's "
                f"{self.base_citations} without a gap"
            )
        by_judge = [s.n for s in self.sentences if s.reason in JUDGE_REASONS]
        if self.judged is not None or by_judge:
            _need_o23_record(self.judged, by_judge, "enrichment.judged")

    def to_dict(self) -> dict[str, Any]:
        judged = {} if self.judged is None else {JUDGED_KEY: dict(self.judged)}
        return {
            **judged,
            "v": self.v,
            "run": self.run,
            "writer": self.writer,
            "base_sha256": self.base_sha256,
            "base_sentences": self.base_sentences,
            "base_citations": self.base_citations,
            "base_check": None if self.base_check is None else dict(self.base_check),
            "sentences": [sentence.to_dict() for sentence in self.sentences],
            "desc_sha256": self.desc_sha256,
            "verifiers": list(self.verifiers),
            "verified_sha256": self.verified_sha256,
        }

    @classmethod
    def from_dict(cls, data: Any) -> DescriptionEnrichment:
        judged = isinstance(data, dict) and JUDGED_KEY in data
        d = M._obj(data, "enrichment", _ENRICH_KEYS | {JUDGED_KEY} if judged else _ENRICH_KEYS)
        if not isinstance(d["sentences"], list) or not isinstance(d["verifiers"], list):
            raise ValueError("enrichment.sentences and enrichment.verifiers are lists")
        if d["base_check"] is not None and not isinstance(d["base_check"], dict):
            raise ValueError("enrichment.base_check is an object or null")
        return cls(
            v=d["v"],
            run=d["run"],
            writer=d["writer"],
            base_sha256=d["base_sha256"],
            base_sentences=d["base_sentences"],
            base_citations=d["base_citations"],
            base_check=d["base_check"],
            sentences=tuple(EnrichedSentence.from_dict(s) for s in d["sentences"]),
            desc_sha256=d["desc_sha256"],
            verifiers=tuple(d["verifiers"]),
            verified_sha256=d["verified_sha256"],
            judged=d[JUDGED_KEY] if judged else None,
        )


def enrichment_record(
    decisions: Sequence[Decision],
    classes: Mapping[int, str],
    composed: Composed,
    quotes: Mapping[int, Sequence[Quote]],
    *,
    run: str,
    base: Base,
    base_check: Mapping[str, Any] | None,
    verification: Mapping[str, Any],
    writer: str,
    judge: Mapping[str, Any] | None = None,
) -> DescriptionEnrichment:
    """The public record of a verified enrichment: every appended sentence's class, verdict, the
    numbers its markers carry and the sha256 of each verified quote; `verification` is the site's
    verification record (`apply_verification`, run with the same `base`), whose verifiers and whose
    last round's `text_sha256` - the whole new text - the record names. `judge` is the evidence's O23
    record, as in `check_record`."""
    if composed.description is None:
        raise WcError("nothing was appended: there is no enrichment record")
    if verification["status"] != VerifyStatus.VERIFIED.value:
        raise WcError(f"an enrichment is published only verified, not {verification['status']!r}")
    rounds = verification["rounds"]
    dropped = [] if judge is None else sorted(judge_drops_of(judge))
    return DescriptionEnrichment(
        run=run,
        writer=writer,
        base_sha256=M.text_sha256(base.text),
        base_sentences=base.sentences,
        base_citations=len(base.citations),
        base_check=base_check,
        sentences=tuple(
            EnrichedSentence(
                n=d.n,
                kind=classes[d.n],
                verdict=d.verdict,
                reason=d.reason,
                cites=cites,
                quote_sha256=tuple(M.text_sha256(q.quote) for q in quotes.get(d.n, ()))
                if d.kept
                else (),
            )
            for d, cites in zip(decisions, composed.cites, strict=True)
        ),
        desc_sha256=M.text_sha256(composed.description),
        verifiers=tuple(r["answered_by"] for r in rounds),
        verified_sha256=rounds[-1]["text_sha256"],
        judged={"decision": O23_DECISION, "dropped": dropped} if dropped else None,
    )


def union_ai_system(old: str, new: str) -> str:
    """The disclosure of a text two writes made: the one `model4.ai_system_for` derives from every
    model either disclosure names (`model4.DISCLOSED_STAMPS`, owner decision D56) - the combined
    `AI_SYSTEM` when MiniMax took part in either (the text then rests on a MiniMax judgement), else
    the string that names exactly the Claude models of both writes."""
    named = {old, new}
    unknown = named - M.AI_SYSTEMS
    if unknown:
        raise WcError(f"{sorted(unknown)!r} is no disclosure of model4.AI_SYSTEMS")
    return M.ai_system_for(M.DISCLOSED_STAMPS[old] | M.DISCLOSED_STAMPS[new])


def added_sentences(
    composed: Composed, *, base_sentences: int, sources: Sequence[M.SourceRef]
) -> tuple[M.AddedSentence, ...]:
    """Lane E's `added` list: one entry per citation of each kept appended sentence, the sentence's
    position in the whole text (the base's sentences come first), the citation number and the
    source - the pinned source whose URL the citation is, else `E<n>`."""
    by_url = {ref.url: ref.id for ref in sources}
    url_of = {citation["n"]: citation["url"] for citation in composed.citations}
    added: list[M.AddedSentence] = []
    position = base_sentences
    for cites in composed.cites:
        if not cites:
            continue
        position += 1
        for number in cites:
            added.append(
                M.AddedSentence(
                    sentence=position, n=number, src=by_url.get(url_of[number], f"E{number}")
                )
            )
    return tuple(added)


def enriched_provenance(
    raw_data: Mapping[str, Any] | None,
    composed: Composed,
    *,
    base: Base,
    ai_system: str,
    marking: Marking,
) -> M.LegacyProvenance | M.WebProvenance | M.EnrichedProvenance:
    """The provenance the enriched text carries (`raw_data` is the stored object, orchestrator decision
    X1): lane L's, hashing the new text and naming the March chain and the write that appended
    (`model4.legacy_enriched_ai_system`), for a checked March text; lane N's for a lane-WN text, naming the writers of both writes;
    for a Phase-4 text of lane W or S lane E's - the old provenance kept (attribution, sources, the
    verbatim spans) with the appended sentences in `added`. Any other text is not enriched."""
    if composed.description is None:
        raise WcError("nothing was appended: there is no provenance")
    digest = M.text_sha256(composed.description)
    old = M.provenance_from_dict((raw_data or {})[M.PROVENANCE_KEY])
    if marking is Marking.L:
        if not isinstance(old, M.LegacyProvenance):
            raise WcError("a lane-L text carries lane L's provenance")
        return M.LegacyProvenance(
            desc_sha256=digest, ai_system=M.legacy_enriched_ai_system(ai_system)
        )
    if marking is Marking.WEB:
        if not isinstance(old, M.WebProvenance):
            raise WcError("a lane-N text carries lane N's provenance")
        return M.WebProvenance(
            desc_sha256=digest, ai_system=union_ai_system(old.ai_system, ai_system)
        )
    if marking is Marking.PHASE4:
        if not isinstance(old, M.Provenance) or old.lane not in M.ENRICHABLE_LANES:
            raise WcError("only a lane-W or lane-S text is enriched from Phase 4")
        if len(old.sentences) != base.sentences:
            raise WcError(
                f"the provenance lists {len(old.sentences)} published sentences, the text "
                f"{base.sentences}: they cannot be matched one for one"
            )
        return M.EnrichedProvenance(
            run=old.run,
            base_lane=old.lane,
            ai_system=union_ai_system(old.ai_system, ai_system),
            licence=old.licence,
            attribution=dataclasses.replace(
                old.attribution, changes=M.Changes.SELECTED_AND_EXTENDED
            ),
            sources=old.sources,
            sentences=old.sentences,
            added=added_sentences(composed, base_sentences=base.sentences, sources=old.sources),
            desc_sha256=digest,
        )
    raise WcError(f"a {marking.value} text is not enriched: it is no basis of a card")


def enriched_raw_data(
    site: M.PlanSite,
    composed: Composed,
    record: DescriptionEnrichment,
    provenance: M.LegacyProvenance | M.WebProvenance | M.EnrichedProvenance,
) -> dict[str, Any]:
    """The `raw_data` an enrichment leaves: the old object less WC's keys, plus the citations (the
    stored ones verbatim, then the new pages), the enrichment record and the provenance."""
    new = {key: value for key, value in (site.raw_data or {}).items() if key not in WC_KEYS}
    new[M.CITATIONS_KEY] = [dict(citation) for citation in composed.citations]
    new[ENRICH_KEY] = record.to_dict()
    new[M.PROVENANCE_KEY] = provenance.to_dict()
    return new


def enrichment_pair_problems(
    description: str, raw: Mapping[str, Any], *, marking: str | None = None
) -> list[str]:
    """What an enriched (description, raw_data) pair breaks; the counterpart of `wc_problems`:

    * the enrichment record reads and its `desc_sha256` and `verified_sha256` are the description's;
    * no check record stands beside it (the old one moved into `base_check`);
    * the provenance is there, is the class the recorded old `marking` calls for (lane E's for a
      Phase-4 text, N's for a lane-N text, L's for a March text; any of the three when the marking
      is unknown) and hashes the description;
    * the markers are numbered 1..M by first use, the citations are exactly those numbers, the base's
      K stay as stored and every new one is `{n, url, title, domain}` with the URL's host as domain,
      and the record's sentences cite exactly the new numbers (plus numbers the base had)."""
    problems: list[str] = []
    digest = M.text_sha256(description)
    try:
        record = DescriptionEnrichment.from_dict(raw.get(ENRICH_KEY))
    except (ValueError, KeyError) as exc:
        return [f"the enrichment record does not read: {exc}"]
    if record.desc_sha256 != digest:
        problems.append("the enrichment record's desc_sha256 is not the sha256 of the description")
    if (record.verified_sha256 != digest) != (record.judged is not None):
        problems.append(
            "the enrichment record's verified_sha256 is not the sha256 of the description: the "
            "served text is not the one its verifier confirmed (and it is, exactly when no judge "
            "dropped a sentence of it: O23)"
        )
    if CHECK_KEY in raw:
        problems.append(
            "a check record beside an enrichment record: the old one moved into base_check"
        )
    wanted: tuple[type, ...] = {
        Marking.PHASE4.value: (M.EnrichedProvenance,),
        Marking.WEB.value: (M.WebProvenance,),
        Marking.NONE.value: (M.WebProvenance,),
        Marking.L.value: (M.LegacyProvenance,),
        Marking.MARCH.value: (M.LegacyProvenance,),
    }.get(str(marking), (M.LegacyProvenance, M.WebProvenance, M.EnrichedProvenance))
    if M.PROVENANCE_KEY not in raw:
        problems.append("an enriched text carries its provenance: the AI wrote part of it")
    else:
        try:
            provenance = M.provenance_from_dict(raw[M.PROVENANCE_KEY])
        except ValueError as exc:
            provenance = None
            problems.append(f"the provenance does not read: {exc}")
        if provenance is not None and not isinstance(provenance, wanted):
            problems.append(
                f"a lane-{provenance.lane.value} provenance beside an enriched {marking} text"
            )
        elif provenance is not None and provenance.desc_sha256 != digest:
            problems.append("the provenance's desc_sha256 is not the sha256 of the description")
    try:
        listed = entries(raw.get(M.CITATIONS_KEY), "enrich")
    except ValueError as exc:
        return [*problems, str(exc)]
    for entry in listed:
        if entry["n"] > record.base_citations:
            if set(entry) != _CITATION_KEYS:
                problems.append(f"citation {entry.get('n')} carries {sorted(entry)}")
            elif entry["domain"] != A.domain_of(entry["url"]):
                problems.append(
                    f"citation {entry['n']}: domain {entry['domain']!r} is not its host"
                )
    first_use = list(dict.fromkeys(marker_sequence(description)))
    numbers = [entry["n"] for entry in listed]
    if first_use != list(range(1, len(first_use) + 1)):
        problems.append(f"the markers {first_use} are not numbered 1..N by first use")
    if sorted(numbers) != sorted(set(first_use)) or len(set(numbers)) != len(numbers):
        problems.append(f"the markers {first_use} and the citations {numbers} disagree (D1)")
    cited = {n for sentence in record.sentences for n in sentence.cites}
    if not cited <= set(first_use):
        problems.append(
            f"the record cites {sorted(cited - set(first_use))}, which no marker carries"
        )
    fresh_markers = {n for n in first_use if n > record.base_citations}
    if fresh_markers != {n for n in cited if n > record.base_citations}:
        problems.append(
            f"the markers beyond the base's {record.base_citations} citations are "
            f"{sorted(fresh_markers)}, the record cites {sorted(n for n in cited if n > record.base_citations)}"
        )
    return problems


def enrichment_evidence_problems(
    evidence: Mapping[str, Any], description: str | None, raw_data: Mapping[str, Any] | None
) -> list[str]:
    """`evidence_problems` of an enrichment: production is exactly what the evidence composes - the
    stored text with the verified sentences appended (`compose(..., base=)`), the citations, the
    enrichment record, the lane-E `added` list - after a passed verification of the whole text."""
    try:
        decisions, verified = decisions_of(evidence)
        base = base_of(evidence)
        detail = evidence[ENRICH_EVIDENCE_KEY]
        classes = classes_of(evidence)
        if set(detail) != _ENRICH_DETAIL_KEYS:
            return [f"the journal evidence's enrichment block carries {sorted(detail)}"]
        composed = compose_append(base, decisions, verified)
        disclosure = disclosure_problems(evidence["marking"], description, raw_data)
    except (KeyError, TypeError, ValueError) as exc:
        return [f"the journal evidence does not compose: {exc}"]
    problems: list[str] = list(disclosure)
    if base.text != evidence["checked"]:
        problems.append("the enrichment's base text is not the stored text that was asked")
    if composed.description != description:
        problems.append("the description is not what the journal evidence composes")
    problems.extend(verification_problems(evidence, description))
    if description is None:
        return problems
    problems.extend(dispute_problems(evidence))
    raw = dict(raw_data or {})
    if raw.get(M.CITATIONS_KEY) != [dict(c) for c in composed.citations]:
        problems.append("the citations are not the base's and the pages of the verified quotes")
    try:
        stored = DescriptionEnrichment.from_dict(raw.get(ENRICH_KEY))
        expected = enrichment_record(
            decisions,
            classes,
            composed,
            verified,
            run=evidence["run"],
            base=base,
            base_check=detail["base_check"],
            verification=evidence[VERIFICATION_KEY],
            writer=evidence["checker"],
            judge=evidence.get(JUDGE_KEY),
        )
    except (KeyError, TypeError, ValueError) as exc:
        return [*problems, f"the enrichment record does not read: {exc}"]
    if stored != expected:
        problems.append(
            "the enrichment record is not the one the evidence's decisions give (its writer is "
            "the evidence's checker)"
        )
    try:
        provenance = M.provenance_from_dict(raw.get(M.PROVENANCE_KEY))
    except ValueError:
        return problems  # `disclosure_problems` names a missing or unreadable one
    problems.extend(_enriched_disclosure_problems(provenance, evidence["checker"]))
    if isinstance(provenance, M.EnrichedProvenance) and provenance.added != added_sentences(
        composed, base_sentences=base.sentences, sources=provenance.sources
    ):
        problems.append("the provenance's added list is not the evidence's appended sentences")
    return problems


def dispute_problems(evidence: Mapping[str, Any]) -> list[str]:
    """Owner decision D21: a text enriched on a dispute brief names both positions, or it is not
    written - whoever dropped the other one, the import, a verifier or the judge."""
    if evidence[ENRICH_EVIDENCE_KEY]["dispute"] is None:
        return []
    decisions, _ = decisions_of(evidence)
    classes = classes_of(evidence)
    kept = {classes[d.n] for d in decisions if d.kept}
    missing = sorted({DISPUTE_A, DISPUTE_B} - kept)
    if not missing:
        return []
    return [f"a disputed site's text without {missing}: it names both or stays as it was (D21)"]


def _enriched_disclosure_problems(provenance: Any, checker: str) -> list[str]:
    """Does the enriched text's public AI system name the write that appended to it? Lane L's is
    exactly the March chain plus that write; lane N's and E's are the union of the old one and that
    write, so they cover it (`union_ai_system`)."""
    if isinstance(provenance, M.LegacyProvenance):
        if provenance.ai_system != M.legacy_enriched_ai_system(checker):
            return ["the provenance's ai_system is not the March chain plus the enriching write's"]
        return []
    if union_ai_system(checker, provenance.ai_system) != provenance.ai_system:
        return ["the provenance's ai_system does not name the enriching write's models"]
    return []


def enrichment_base_problems(
    evidence: Mapping[str, Any], old_raw: Mapping[str, Any] | None
) -> list[str]:
    """Is the base an enrichment appended to the stored text and nothing else? The writer asks it of
    the row's own old value: the base text is the checked (stored) description, its citations the
    stored `description_citations` and its check record the stored one (it moved into `base_check`).
    Without it the evidence could carry an altered base that the provenance's verbatim spans still
    claim."""
    base = base_of(evidence)
    detail = evidence[ENRICH_EVIDENCE_KEY]
    old = old_raw or {}
    problems = []
    if base.text != evidence["checked"]:
        problems.append("the enrichment's base text is not the stored text that was asked")
    if [dict(c) for c in base.citations] != [dict(c) for c in old.get(M.CITATIONS_KEY) or []]:
        problems.append("the enrichment's base citations are not the stored ones")
    if detail["base_check"] != old.get(CHECK_KEY):
        problems.append("the enrichment's base check record is not the stored one")
    return problems


#: What the enrichment block of a journal evidence carries (`lane E`): the base text and citations
#: as stored, the old check record, each appended sentence's class, the dispute brief and whether the
#: text was thin.
_ENRICH_DETAIL_KEYS = frozenset({"base", "base_check", "classes", "dispute", "thin"})

#: Lane E's id in the provenance (`model4.Lane.E`), as the transaction's invariant 6 spells it.
ENRICHED_LANE = M.Lane.E.value
