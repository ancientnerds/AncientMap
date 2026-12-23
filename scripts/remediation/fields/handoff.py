"""WD1 step 3: every site with a field in CONFLICT, MISSING or flagged, asked of Opus, imported.

No model is called here. The orchestrator's cycle (run from the repository root;
`F=scripts/remediation/fields/handoff.py`, `R=output/remediation/fields/wd1`,
`H=output/remediation/handoff/fields-wd1`):

    $F export --run $R --handoff $H-r0          one question per site, its flagged fields only,
                                                batches of `--batch-size` sites (default `BATCH_SIZE`;
                                                recorded in the round; a re-ask keeps round 0's)
    $F brief --run $R --handoff $H-r0 --batch-id B      the instruction of batch B's Opus agent;
        the agent answers each question and records it with `opus_handoff.py answer`
    $F check-answer --run $R --handoff $H-r0 --batch-id B --label L --text-file F
                                                the answer's shape and page-free checks
    opus_handoff.py validate --dir $H-r0        every answer in, in shape, by Opus
    $F import --run $R                          parse, fetch every quoted page once, quote-check,
                                                decide: ATTEMPTS.jsonl, DECISIONS.jsonl, REASK.json
    $F export-reask --run $R --handoff $H-r1    the fields without a counted answer, to new agents
                                                (at most `MAX_ROUND` times; answer, validate, import)
    $F pilot-report --run $R                    a finished pilot's clears on exhaustion: PASS/STOP
    $F status --run $R

**A question** is one site (`label` = its id) and exactly its flagged fields, rendered from
CLASSIFIED.jsonl (`classify.py`): the site, what the machine found per field and why it is asked,
the field's rules, how to research and quote (the acceptance's research text, `acceptance.questions.
RESEARCH`), and the answer format (`answers.py`). Import renders every prompt again and refuses one
that is not the prompt the manifest names - a question is answered as it was asked.

**A field counts** when its answer passes `answers.check_shape` and every quote is found verbatim in
its page as fetched once by this run (`opus_audit/quotes.py`: NFC and whitespace only), and - for a
source_url value - the value's page was served (2xx) at that URL, not redirected to another page,
and, on Wikipedia, is an article of its own (not missing, not a redirect, not a disambiguation page:
the wiki's API, `harvest.resolve_wiki_titles`). A field without a counted answer is asked again, of
a new agent, at most `MAX_ROUND` times - the re-ask shows why the last answer did not count; then it
is **exhausted**: a clearable field is cleared (owner decision O6: "replace only with a sourced
value, else empty the field"), the coordinates stay and are held for the owner - a point cannot be
cleared - and a field whose last answer failed only on pages the checker could not read (no answer,
401/403/406/429, a server error, content it cannot read) is **held** too: "the checker could not
read the page" is not "no source exists" (the English registers refuse the checker).

**A fetch that failed transiently is asked again.** Every import first forgets the kept fetch of
each cited URL that failed for a reason that may pass (no answer, 429, a server error;
`transient`), so one dropped connection does not fail every later quote from that page. An earlier
round's answer can therefore count only at a later import; the latest counted answer decides. A
refusal (401/403/406) is kept: it is the host's answer to the checker, not a moment's failure.

**The pilot.** `pilot-report` measures a finished run's fields cleared on exhaustion, overall and
per country, against `PILOT_MAX_RATE` / `PILOT_MAX_COUNTRY_RATE` (a chosen line): the runbook runs a
pilot of about ten batches (`classify.py ... --pilot`) through all its rounds before a part's bulk.

Files in `--run` (beside CLASSIFIED.jsonl): ROUNDS.jsonl (every exported round, its directory, its
batches, each question's fields and the notes its prompt showed), ATTEMPTS.jsonl (every answer of
every round as parsed, each field's quotes and their outcomes, whether it counted, whether it failed
only on unreadable pages), DECISIONS.jsonl (one line per decided site and field - what `plan.py`
writes from), REASK.json, PAGES.jsonl, `pages/` and PILOT.json.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

_HERE = Path(__file__).resolve()
REPO = _HERE.parents[3]
for _root in (str(REPO), str(REPO / "scripts" / "remediation")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

import opus_handoff as OH  # noqa: E402
import roles as RO  # noqa: E402
import web_rules as WR  # noqa: E402 - what an agent may take from the cache, and how it fetches
from acceptance.answers import AnswerError  # noqa: E402
from acceptance.questions import RESEARCH, definitions  # noqa: E402
from census.fetch import Fetcher  # noqa: E402
from opus_audit import quotes as Q  # noqa: E402
from phase4.route_stage import wikipedia_title  # noqa: E402

from fields import answers as A  # noqa: E402
from fields import carry as CA  # noqa: E402
from fields import classify as C  # noqa: E402
from fields import harvest as H  # noqa: E402
from fields import rule as R  # noqa: E402
from fields import type_words as TY  # noqa: E402
from fields import wiki as W  # noqa: E402
from pipeline import periods as P  # noqa: E402

#: WD1's handoff stage (`Rule.stage`); a run's own stage is its rule's.
STAGE = R.TWO_FAMILIES.stage
#: Sites per batch of a new run (owner decision D36, 2026-10-09: every agent re-reads its brief
#: and the repository instructions, so fewer, larger batches cost less quota). The size is an
#: export parameter (`export --batch-size`) and is recorded in the round's record; a run
#: exported before the change keeps its 8: its re-ask rounds read the size from round 0.
BATCH_SIZE = 12
LEGACY_BATCH_SIZE = 8
#: Round 0 and two re-asks, as the acceptance does.
MAX_ROUND = 2
ROUNDS_FILE = "ROUNDS.jsonl"
ATTEMPTS_FILE = "ATTEMPTS.jsonl"
DECISIONS_FILE = "DECISIONS.jsonl"
REASK_FILE = "REASK.json"
PAGES_DIR = "pages"
PAGES_INDEX = "PAGES.jsonl"
COUNTED, EXHAUSTED = "counted", "exhausted"
#: The exhausted field whose last answer failed only on pages the checker could not read: neither
#: written nor cleared, listed for the owner (the wave's HELD.jsonl, WF's report).
HELD = "held"
#: The statuses by which a host refuses the checker itself (a bot challenge, a login, a refused
#: agent, a rate limit): the page may hold the quote, the checker cannot tell.
REFUSED_STATUS = frozenset({401, 403, 406, 429})
#: The pilot's gate - a chosen line, not a measured one: the share of a finished pilot's asked
#: fields cleared on exhaustion, overall and in each country with at least `PILOT_MIN_FIELDS`.
PILOT_MAX_RATE = 0.10
PILOT_MAX_COUNTRY_RATE = 0.20
PILOT_MIN_FIELDS = 10
#: WD3 clears nothing, so its pilot guards the other way a run can go wrong - a checker that cannot
#: read what the agents cite (every such field ends `held`): a chosen line, not a measured one. An
#: unsourced field (`unresolved`) is a finding, not a defect: the population is what WD1 could not
#: source, and its rate (every `unresolved` decision, answered outright or on exhaustion) is
#: reported. The other way a run goes wrong is an agent that answers `unresolved` without
#: researching: a field of a site whose question showed a Wikidata item or an English Wikipedia
#: article usually has a source, so the share of those fields answered `unresolved` outright is
#: gated, overall and when at least `PILOT_MIN_FIELDS` of them were asked (a chosen line).
PILOT_MAX_HELD_RATE = 0.20
PILOT_MAX_COUNTRY_HELD_RATE = 0.30
PILOT_MAX_HINTED_UNRESOLVED_RATE = 0.60
PILOT_FILE = "PILOT.json"
#: The adversarial re-check of lane wd5 (`adversarial.py`) is selected from DECISIONS.jsonl and then
#: rewrites it: its files sit beside the run's own, and `import` refuses to write the decisions again
#: from the handoffs once the cells are selected - the check was asked of those decisions, and the
#: verdicts would be silently dropped. `plan.py wave` reads only the applied file.
ADV_DIR = "adv"
ADV_SELECTED = Path(ADV_DIR) / "CELLS.json"
ADV_APPLIED = Path(ADV_DIR) / "APPLIED.json"
#: The role that must have given every answer of a rule's rounds (`roles.ROLES`): the registry says
#: which model that is, and an answer that names another role or another stamp is refused at import
#: (the model census of 2026-10-01 found 8,471 answers stamped Opus that Sonnet had written).
RULE_ROLE = {R.RECHECK.name: "field_researcher", R.OPEN_FIELDS.name: "field_researcher"}
#: The model of lane wd5's brief is the registry's for that role, never written out again: a tier move
#: (2026-10-09, Sonnet to Opus) would otherwise leave the brief naming a model the import refuses.
RECHECK_MODEL = RO.role(RULE_ROLE[R.RECHECK.name]).model


class HandoffStepError(ValueError):
    """The step must not run on this state. Nothing was written by it."""


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows)
    path.write_text(text, encoding="utf-8", newline="\n")


def _write_json(path: Path, data: Any) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _resolve(path: Path) -> Path:
    return path if path.is_absolute() else REPO / path


def _shown(path: Path) -> str:
    try:
        return _resolve(path).resolve().relative_to(REPO.resolve()).as_posix()
    except ValueError:
        # the resolved path, never the path as spelled: a run reached through a junction or a
        # `..` component is the same run, and a wave's `run` is compared against this (2026-10-04)
        return path.resolve().as_posix()


def read_classified(run: Path) -> dict[str, dict[str, Any]]:
    rows = _read_jsonl(run / C.CLASSIFIED_FILE)
    if not rows:
        raise HandoffStepError(f"{run / C.CLASSIFIED_FILE} is missing or empty - classify first")
    return {row["site_id"]: row for row in rows}


def read_rounds(run: Path) -> list[dict[str, Any]]:
    return _read_jsonl(run / ROUNDS_FILE)


#: The claim the site's own article carried when the dataset was imported (2025-12-18), per site:
#: the run's own copy of the measured rows in `output/remediation/period_wave/
#: original_periods.jsonl` (`Year`, `Period` and the join that put the row on this site). A run
#: without the file asks the same question without it.
HINTS_FILE = "ORIGINAL_PERIODS.jsonl"
HINT_KEYS = frozenset(
    {"site_id", "name", "source_url", "match", "title", "year", "period", "category"}
)


def read_hints(run: Path) -> dict[str, dict[str, Any]]:
    """`{site_id: hint}` of the run's own `ORIGINAL_PERIODS.jsonl`, or `{}` when it has no such
    file. A row that is not a hint row is refused: the join behind it was measured once, and a row
    of another shape is a file the owner has to look at."""
    path = run / HINTS_FILE
    return parse_hints(path) if path.exists() else {}


def copy_hints(run: Path, source: Path) -> dict[str, Any]:
    """Copy the original import's period claims (`source`, WD4's own `ORIGINAL_PERIODS.jsonl`) into a
    run, byte for byte and once - the run's prompts show them (`HINT_STAGES`), so they are fixed
    before the first question is exported and never change after it.

    Refused: a run whose rule shows no hint; a run that has a hint file already or has exported a
    round; a source that is not hint rows (`parse_hints`). Returns how many hints there are and how
    many of the run's period questions have one."""
    rule = R.read_rule(run)
    if rule.stage not in HINT_STAGES:
        raise HandoffStepError(
            f"{run} runs the {rule.name} rule, whose question shows no original-import claim"
        )
    target = run / HINTS_FILE
    if target.exists():
        raise HandoffStepError(f"{target} exists: a run's hints are copied once")
    if read_rounds(run):
        raise HandoffStepError(
            f"{run} has exported a round: its prompts are pinned, the hints come before"
        )
    hints = parse_hints(source)
    classified = read_classified(run)
    target.write_bytes(source.read_bytes())
    asked = [sid for sid, line in classified.items() if "period_start" in line["asked"]]
    return {
        "hints": len(hints),
        "period_questions": len(asked),
        "period_questions_with_a_hint": sum(1 for sid in asked if sid in hints),
    }


def parse_hints(path: Path) -> dict[str, dict[str, Any]]:
    """`{site_id: hint}` of a hint file; a row that is not a hint row is refused."""
    out: dict[str, dict[str, Any]] = {}
    for row in _read_jsonl(path):
        if not isinstance(row, dict) or set(row) != HINT_KEYS:
            shown = sorted(row) if isinstance(row, dict) else type(row).__name__
            raise HandoffStepError(f"{HINTS_FILE}: a row carries {shown}, not {sorted(HINT_KEYS)}")
        if not all(isinstance(row[key], str) for key in HINT_KEYS - {"match"}) or not (
            row["match"] is None or isinstance(row["match"], str)
        ):
            raise HandoffStepError(
                f"{HINTS_FILE}: the row of {row['site_id']!r} carries a value that is not a string"
            )
        out[row["site_id"]] = row
    return out


# ------------------------------------------------------------------------------ the question
FIELD_RULES = {
    "coordinates": (
        "The site's point: the place of the site itself - its centre or its main monument - not "
        "the nearest village, a namesake, the museum that keeps its finds, the hill or island it "
        "stands on, or the region.\n"
        f"- keep: two independent sources give a point within {A.KEEP_KM:g} km of the stored point. "
        'value = "lat, lon" of the point they give, in decimal degrees.\n'
        f"- replace: the stored point is more than {A.KEEP_KM:g} km from the site; two independent "
        'sources give the site\'s point. value = "lat, lon" in decimal degrees (at most 6 '
        "decimals).\n"
        "- unresolved: no two independent sources can be quoted for the site's point. The point "
        "cannot be emptied: every site stays on the map, and an unresolved point is held for the "
        "owner.\n"
        "Each quote must hold exactly the two coordinates as the page prints them - signed decimal "
        'degrees, latitude first ("51.1789, -1.8262"), or degrees with a hemisphere letter each '
        '("51°10′44″N 1°49′34″W", "51.1789°N 1.8262°W") - with nothing around them but labels such '
        f'as "Coordinates:". They must lie within {A.KEEP_KM:g} km of your value. A grid reference '
        "(OSGB, UTM) is not read."
    ),
    "period_start": (
        "period_start is the year the site's securely attested history as a site begins - its "
        "construction, foundation or first occupation - negative for BC. The map shows only its "
        "bucket.\n"
        "- keep: two independent sources date the start into the stored value's bucket. value = "
        "the attested start year.\n"
        "- replace: the attested start lies in another bucket (or the field is empty). value = "
        'that year, e.g. "-2500" for c. 2500 BC; a century as its first year ("the 8th century BC" '
        '-> "-800", "the 2nd century AD" -> "101").\n'
        "- clear: no two independent sources date the start. The field is emptied - an empty "
        "field beats a wrong one.\n"
        "Each quote must carry the date as the page states it (a year, a century, a millennium), "
        'and at least one must state your value itself: its year ("c. 2500 BC" for -2500), or its '
        'century or millennium with that word ("the 26th century BC", "the 3rd millennium BC"). A '
        'year worked out from "4,500 years ago" or a BP date is not read.'
    ),
    "site_type": (
        "site_type is one canonical type: the most specific one that holds what the sources say "
        "the site is. A generic type (Ruin, Archaeological site, Site, Heritage site, Scheduled "
        "monument) only when nothing more specific fits.\n"
        "- keep: two independent sources describe the site as the stored type. value = the stored "
        "type.\n"
        "- replace: the sources describe it as another type. value = one canonical type.\n"
        "- clear: no two independent sources say what kind of site it is. The field is emptied.\n"
        'At least one quote must hold a word of the chosen type ("temple" for Temple, '
        '"tumulus" or "mound" for Mound/tumulus).'
    ),
    "source_url": (
        "source_url is the page the site's entry names as its source. It must load without a "
        "login or a script and be about this very site - not the island, town, region or hill it "
        "lies in, not a namesake, not a list. Prefer the site's own Wikipedia article in English, "
        "else in another language, else a heritage register entry or a scholarly page.\n"
        "- keep: the stored page is about this site. value = the stored URL, unchanged.\n"
        "- replace: another page is about this site. value = its URL - the article's own URL, not "
        "a redirect, a section link (no #...), a search or a translation proxy - written "
        "percent-encoded, as a browser's address bar copies it (\"https://de.wikipedia.org/wiki/"
        'G%C3%B6bekli_Tepe", not "Göbekli_Tepe"); check-answer prints the form it wants.\n'
        "- clear: no page about this site can be found. The field is emptied.\n"
        "For keep and replace, at least one quote is from the value's page itself and names the "
        "site; a second quote, from an independent source family, names it too."
    ),
}

KNOWN_FETCH_TROUBLE = (
    "## Pages the quote check cannot read\n"
    "\n"
    "The checker fetches each page with a plain GET and no browser. On 2026-09-26 it was refused "
    "(403, most of them a bot challenge) by Historic England's list, the Heritage Gateway, the "
    "UNESCO World Heritage Centre (whc.unesco.org), Atlas Obscura and Britannica, and it cannot "
    "read scanned PDFs or pages that build their text with scripts. Wikipedia (every language), "
    "Wikidata, Pleiades, the Megalithic Portal and most national registers and museum pages "
    "work. Prefer pages that show their text as plain HTML; a quote from a page the checker "
    "cannot read does not count. A field whose last answer failed only because the checker "
    "could not read its pages is held for the owner, not cleared - but a readable source is "
    "always better.\n"
)

ANSWER_FORMAT = (
    "## Your answer\n"
    "\n"
    'One JSON object and nothing else: {{"fields": {{...}}}} with exactly these keys: {keys}. Each '
    "is\n"
    '{{"decision": "...", "value": "..." or null, "quotes": [{{"url": "https://...", "quote": '
    '"verbatim text"}}], "reasoning": "..."}}\n'
    "keep and replace carry the value and at least two quotes from at least two independent "
    "source families; clear and unresolved carry value null and quotes []. The reasoning says, in "
    "a sentence or two, what the sources say and why that decides it.\n"
)


# ---------------------------------------------------------------------------- lane WD3's texts
#: WD3's rules per field: the same checks as WD1's, but one source suffices and an answer that
#: cannot be sourced is `unresolved` - never `clear`: the field stays as it is.
FIELD_RULES_WD3 = {
    "coordinates": (
        "The site's point: the place of the site itself - its centre or its main monument - not "
        "the nearest village, a namesake, the museum that keeps its finds, the hill or island it "
        "stands on, or the region.\n"
        f"- keep: a source gives a point within {A.KEEP_KM:g} km of the stored point. The stored "
        'point then counts as sourced. value = "lat, lon" of the point the source gives, in '
        "decimal degrees.\n"
        f"- replace: the stored point is more than {A.KEEP_KM:g} km from the site and a source "
        'gives the site\'s point. value = "lat, lon" in decimal degrees (at most 6 decimals).\n'
        "- unresolved: no source can be quoted for the site's point. The stored point stays - "
        "it cannot be emptied, every site stays on the map - and the site goes to the owner's "
        "list.\n"
        "Each quote must hold exactly the two coordinates as the page prints them - signed decimal "
        'degrees, latitude first ("51.1789, -1.8262"), or degrees with a hemisphere letter each '
        '("51°10′44″N 1°49′34″W", "51.1789°N 1.8262°W") - with nothing around them but labels such '
        f'as "Coordinates:". They must lie within {A.KEEP_KM:g} km of your value, and be written '
        "at least to whole arcminutes. A grid reference (OSGB, UTM) is not read."
    ),
    "period_start": (
        "period_start is the year a source gives for the start of the site's history as a site - "
        "its construction, foundation or first occupation - negative for BC. The map shows only "
        "its bucket.\n"
        "- keep: only when the field holds a value: a source dates the start into the stored "
        "value's bucket. value = the attested start year.\n"
        "- replace: a source dates the start (the field is empty, or the start lies in another "
        'bucket). value = that year, e.g. "-2500" for c. 2500 BC; a century as its first year '
        '("the 8th century BC" -> "-800", "the 2nd century AD" -> "101").\n'
        "- unresolved: no source dates the start. The field stays as it is - an empty one stays "
        "empty - and the site goes to the owner's list.\n"
        "Each quote must carry the date as the page states it (a year, a century, a millennium), "
        'and at least one must state your value itself: its year ("c. 2500 BC" for -2500), or its '
        'century or millennium with that word ("the 26th century BC", "the 3rd millennium BC"). A '
        'year worked out from "4,500 years ago" or a BP date is not read.\n'
        "What dates this site (owner rule of 2026-10-01: one source suffices): a year, century or "
        "millennium a source gives for the start of THIS site counts also when the source hedges "
        'it ("c.", "around", "probably", "is thought to", "vers", "vraisemblablement") - give that '
        'year - unless the same source rejects it ("its date cannot be traced"). What does not '
        'date it: a period word alone ("Iron Age hillfort", "an Inca site", "Neolithic"), or a '
        'range a source gives for a whole class of monuments ("slight univallate hillforts were '
        'built from the 8th to the 5th century BC"): then answer unresolved.'
    ),
    "site_type": (
        "site_type is one canonical type: the most specific one that holds what the sources say "
        "the site is. A generic type (Ruin, Archaeological site, Site, Heritage site, Scheduled "
        "monument) only when nothing more specific fits.\n"
        "- keep: only when the field holds a value: a source describes the site as the stored "
        "type. value = the stored type.\n"
        "- replace: a source describes the site as a type (the field is empty, or it is another "
        "type). value = one canonical type.\n"
        "- unresolved: no source says what kind of site it is. The field stays as it is and the "
        "site goes to the owner's list.\n"
        'A quote must hold a word of the chosen type ("temple" for Temple, "tumulus" or "mound" '
        "for Mound/tumulus)."
    ),
    "source_url": (
        "source_url is the page the site's entry names as its source. It must load without a "
        "login or a script and be about this very site - not the island, town, region or hill it "
        "lies in, not a namesake, not a list. Prefer the site's own Wikipedia article in English, "
        "else in another language, else a heritage register entry or a scholarly page.\n"
        "- keep: only when the field holds a URL: the stored page is about this site. value = the "
        "stored URL, unchanged.\n"
        "- replace: a page is about this site (the field is empty, or another page is the "
        "better one). value = its URL - the article's own URL, not a redirect, a section link "
        "(no #...), a search or a translation proxy - written percent-encoded, as a browser's "
        'address bar copies it ("https://de.wikipedia.org/wiki/G%C3%B6bekli_Tepe", not '
        '"Göbekli_Tepe"); check-answer prints the form it wants.\n'
        "- unresolved: no page about this site can be found. The field stays as it is and the "
        "site goes to the owner's list.\n"
        "For keep and replace, one quote is from the value's page itself and names the site."
    ),
}

#: Where lane WD3's agents start, and what they must not use. The machine-checked half of the
#: quotes' rules is `RESEARCH`'s second section, kept word for word.
RESEARCH_WD3 = (
    "## How to research\n"
    "\n"
    "Start from what the database already holds about this site, in this order:\n"
    "1. the site's Wikidata item and its English Wikipedia article (above), then the same "
    "article in other languages (its language links) and the item's other statements;\n"
    "2. the stored source_url and the pages the site's own page links to (listed above, with "
    "their kind) - each was found for this site, but read it before you trust it;\n"
    "3. then reputable sources: heritage agencies and national monument registers, UNESCO, "
    "museums, universities, journals and excavation reports, Pleiades, established "
    "encyclopedias.\n"
    "\n"
    "- A national register's own record is often readable by a plain GET where a portal, a "
    "search page or a site restating it is not: find the record itself (e.g. Peru's tourism "
    "inventory at consultasenlinea.mincetur.gob.pe/fichaInventario/index.aspx?cod_Ficha=<n>, "
    "France's Merimee at pop.culture.gouv.fr/notice/merimee/<id>) and quote it, not a mirror.\n"
    "- Never use ancientnerds.com (it is this database), AI-written content farms, travel "
    "blogs that restate Wikipedia, or Wikipedia mirrors (Wikiwand, DBpedia and the like): a "
    "quote from one of them is refused.\n"
    "- Before any answer, make sure the source is about this very site: its name AND its place.\n"
    "- One source suffices. One Wikipedia article (in any language), its Wikidata item and "
    "Wikimedia Commons are ONE source; so are all pages of one website. One verbatim quote from "
    "one page is enough when it states the value itself.\n"
    "- A field no source supports stays as it is: answer unresolved. That is an answer, not a "
    "failure - do not stretch a source to fill a field.\n"
    "\n"
) + RESEARCH[RESEARCH.index("## Quotes are checked by machine") :]


def _period_list(periods: Iterable[str]) -> str:
    """The period names the question accepts, as lines for the prompt. The whole vocabulary is in
    the question on purpose: a name it does not hold is refused by name, so the agent reads the
    refusal against this list instead of guessing a spelling."""
    names = sorted(periods)
    return "\n".join(", ".join(names[start : start + 8]) for start in range(0, len(names), 8))


#: WD4's rules per field: WD3's, with one change to `period_start` (the period word is an answer).
#: Every other field's text is WD3's own string, not a copy of it.
FIELD_RULES_WD4 = {
    **FIELD_RULES_WD3,
    "period_start": (
        "period_start is the year a source gives for the start of the site's history as a site - "
        "its construction, foundation or first occupation - negative for BC. The map shows only "
        "its bucket.\n"
        "- keep: only when the field holds a value: a source dates the start into the stored "
        "value's bucket. value = the attested start year.\n"
        "- replace: a source dates the start (the field is empty, or the start lies in another "
        'bucket). value = that year, e.g. "-2500" for c. 2500 BC; a century as its first year '
        '("the 8th century BC" -> "-800", "the 2nd century AD" -> "101").\n'
        "- unresolved: no source dates the start. The field stays as it is - an empty one stays "
        "empty - and the site goes to the owner's list.\n"
        "Each quote must carry the date as the page states it (a year, a century, a millennium), "
        'and at least one must state your value itself: its year ("c. 2500 BC" for -2500), or its '
        'century or millennium with that word ("the 26th century BC", "the 3rd millennium BC"). A '
        'year worked out from "4,500 years ago" or a BP date is not read.\n'
        "What dates this site (owner rule of 2026-10-01: one source suffices): a year, century or "
        "millennium a source gives for the start of THIS site counts also when the source hedges "
        'it ("c.", "around", "probably", "is thought to", "vers", "vraisemblablement") - give that '
        'year - unless the same source rejects it ("its date cannot be traced").\n'
        'A period word is a date too, and this lane takes it (owner decision of 2026-10-04, "a '
        'named period is a value"). When a source calls the site a period of its own ("an Iron '
        'Age hillfort", "a Neolithic causeway enclosure", "Romano-British", "Maya"), answer:\n'
        '- "decision": "replace" (or "keep"), "value": null, "period_name": the period as the '
        "source names it, and the quote that names it.\n"
        "The year is then read from a fixed table, not from you: the one start the vocabulary "
        'holds for that name ("iron age" -> -800, "neolithic" -> -4000, "victorian" -> 1837). '
        "Never write a year next to a period_name. A name the table does not know is refused, so "
        "use one of these spellings: "
        f"{_period_list(P.PERIODS)}\n"
        "What still dates nothing: a period a source gives for a whole class of monuments rather "
        'than for this site ("slight univallate hillforts were built from the 8th to the 5th '
        'century BC"), a period a source rejects, or a site a source dates no way: then answer '
        "unresolved."
    ),
}


ANSWER_FORMAT_WD3 = (
    "## Your answer\n"
    "\n"
    'One JSON object and nothing else: {{"fields": {{...}}}} with exactly these keys: {keys}. Each '
    "is\n"
    '{{"decision": "...", "value": "..." or null, "quotes": [{{"url": "https://...", "quote": '
    '"verbatim text"}}], "reasoning": "..."}}\n'
    "keep and replace carry the value and at least one quote; unresolved carries value null and "
    "quotes []. The reasoning says, in a sentence or two, what the source says and why that "
    "decides it.\n"
)

ANSWER_FORMAT_WD4 = (
    "## Your answer\n"
    "\n"
    'One JSON object and nothing else: {{"fields": {{...}}}} with exactly these keys: {keys}. Each '
    "is\n"
    '{{"decision": "...", "value": "..." or null, "period_name": "..." (period_start only), '
    '{{"url": "https://...", "quote": "verbatim text"}} quotes, "reasoning": "..."}}\n'
    "keep and replace carry the value and at least one quote; unresolved carries value null and "
    "quotes []. The reasoning says, in a sentence or two, what the source says and why that "
    "decides it. A period_start that rests on a period word carries period_name instead of a value "
    '(period_name: "iron age", value: null) - the year is read from the vocabulary, so a value '
    "beside it is refused.\n"
)


# ---------------------------------------------------------------------------- lane wd5's texts
def _swap(text: str, old: str, new: str) -> str:
    """`text` with the one sentence `old` replaced by `new` - refused when `old` is not in it, so a
    later edit of the text this one is derived from fails here instead of shipping unchanged."""
    if text.count(old) != 1:
        raise ValueError(f"the text to derive wd5's rule from no longer holds {old!r} once")
    return text.replace(old, new)


#: How the plan treats `unresolved` per field under the recheck rule (`plan.site_cells`): what the
#: agent is told, so that an answer is never given for the sake of its consequence.
_WD5_UNRESOLVED = {
    "coordinates": (
        "What unresolved does in this lane: a point a MiniMax agent moved is moved back to the "
        "point it had before; any other stored point stays - it cannot be emptied - and the site "
        "goes to the owner's list (such a site gets no Short). Answer unresolved only when no "
        "source can be quoted; a page you could not open is not a finding, say so in the "
        "reasoning."
    ),
    "site_type": (
        "What unresolved does in this lane: a type a MiniMax agent wrote is withdrawn; any other "
        "stored type stays and the site goes to the owner's list."
    ),
    "source_url": (
        "What unresolved does in this lane: a page a MiniMax agent wrote is withdrawn; any other "
        "stored page stays and the site goes to the owner's list."
    ),
}

_WD5_BP = (
    ' A date in years before the present is read too - "40,000 years ago", "12,000 BP", '
    '"12,000 cal BP", "45 ka", "1.2 Ma" (also "between 12,000 and 10,000 years ago"): the '
    'year is 1950 minus that number ("12,000 BP" is -10050), and a quote states your year when '
    "it is within one unit of that number's last significant digit (at least 76 years). A "
    "site a source dates older than 6,450 years before the present (4500 BC) is in the band "
    '"< 4500 BC", the only thing the map shows of it: give the year the number works out to, '
    "or -4501, the band's own year."
)
#: The readers of a quote in another language (`dates.py`, `points.py`, 2026-10-09): the pilot's spot
#: check found agents answering `unresolved` for a Hungarian century, a Russian hemisphere and a
#: table with the longitude first, because they took the checker for English-only.
_WD5_DATES_ANY_LANGUAGE = (
    " A quote stays in the language of its page: a year, century or millennium with its BC/AD marker "
    "is read in English, German, French, Spanish, Italian, Portuguese, Dutch, Polish, Czech, "
    "Croatian/Serbian, Hungarian, Greek, Russian, Ukrainian, Bulgarian, Turkish and the Nordic "
    'languages ("i. e. 7. században", "V secolo a.C.", "5. Jahrhundert v. Chr.", '
    '"в V веке до н. э.", "MÖ 7. yüzyıl", "f.Kr."), and so are years before the present '
    '("vor 12.000 Jahren", "il y a 12 000 ans", "hace 12.000 años"). A number with no marker is '
    'read as AD, so a BC date needs its BC marker (or a minus sign, "-330") in the quote itself.'
)
_WD5_POINTS_ANY_LANGUAGE = (
    " A quote may also hold the point as the page prints it in another language or order: "
    'hemisphere letters of another language ("16°15′30″ ю. ш. 46°44′27″ з. д.", "é. sz.", '
    '"s. š."; an O is read by the page\'s language), and two decimals whose axes the quote '
    'labels - "Long. Lat." heading the numbers of a table row, "lon 65.58, lat 31.55" - longitude '
    "first when the labels say so. Two unlabelled decimals are latitude first."
)
_WD5_UNRESOLVED_PERIOD = (
    "- unresolved: no source dates the start. What follows is this lane's own rule: a start that a "
    'rule made (the stored value says so above) becomes "Undated" with no year, and a start a '
    "MiniMax agent wrote is withdrawn. Answer unresolved only when no source can be quoted - a "
    "page you could not open is not a finding, say so in the reasoning - and never keep or "
    "replace a start to avoid that: the stored start has no source behind it.\n"
)

#: wd5's rules per field: WD4's, with the BP reader named in `period_start` and what `unresolved`
#: does said per field. Every other sentence is WD3's/WD4's own string, not a copy of it.
FIELD_RULES_WD5 = {
    **{field: FIELD_RULES_WD4[field] + "\n" + note for field, note in _WD5_UNRESOLVED.items()},
    "coordinates": FIELD_RULES_WD4["coordinates"]
    + _WD5_POINTS_ANY_LANGUAGE
    + "\n"
    + _WD5_UNRESOLVED["coordinates"],
    "period_start": _swap(
        _swap(
            FIELD_RULES_WD4["period_start"],
            ' A year worked out from "4,500 years ago" or a BP date is not read.',
            _WD5_BP + _WD5_DATES_ANY_LANGUAGE,
        ),
        "- unresolved: no source dates the start. The field stays as it is - an empty one stays "
        "empty - and the site goes to the owner's list.\n",
        _WD5_UNRESOLVED_PERIOD,
    ),
}

RESEARCH_WD5 = _swap(
    RESEARCH_WD3,
    "- A field no source supports stays as it is: answer unresolved. That is an answer, not a "
    "failure - do not stretch a source to fill a field.\n",
    "- A field no source supports: answer unresolved (the field's rules say what that does). That "
    "is an answer, not a failure - do not stretch a source to fill a field, and do not keep a "
    "stored value because it is stored: every field of this question has no source behind it yet.\n",
)

ANSWER_FORMAT_WD5 = ANSWER_FORMAT_WD4


# --------------------------------------------------------------------------- lane wd5s' texts
#: wd5s' rules per field (campaign of 2026-12-21, `rule.OPEN_FIELDS`): WD4's - an `unresolved` field
#: stays and is listed, which is this lane's rule for every field - with the readers wd5 added and
#: the ones that refused right answers until then. The country is asked where a finding names it.
FIELD_RULES_WD5S = {
    **FIELD_RULES_WD4,
    "coordinates": _swap(
        FIELD_RULES_WD4["coordinates"],
        " A grid reference (OSGB, UTM) is not read.",
        _WD5_POINTS_ANY_LANGUAGE
        + "\nA grid reference is read too when the page prints no degrees: an Ordnance Survey "
        'reference of at least two figures each way ("SE7060407233", "SP 78865 91693", "SJ 569 091") '
        'or a UTM easting and northing ("19L 192420 8504473", "8 181 271 N, 763 804 E"). Quote it as '
        "the page prints it and give the point in decimal degrees, which this command works out:\n"
        "   ./.venv/Scripts/python.exe scripts/remediation/fields/grids.py --near "
        '"<stored point>" "<the reference>"\n'
        "OpenStreetMap, GeoNames and Mapcarta are no source of a point and are refused.\n"
        f"A stored point nearer than {A.KEEP_KM:g} km may still be another thing's: the village, the "
        "parish or the museum this record was once named after. When the source's point is the site's "
        f"own and lies more than {A.NEAR_KM:g} km from the stored one, answer replace and say in the "
        "reasoning what the stored point marks.",
    ),
    "period_start": _swap(
        FIELD_RULES_WD4["period_start"],
        ' A year worked out from "4,500 years ago" or a BP date is not read.',
        _WD5_BP + _WD5_DATES_ANY_LANGUAGE,
    ),
    "site_type": FIELD_RULES_WD4["site_type"]
    + ' A word that means the type counts in any language: "broch" for Minaret/tower, "hillfort" for '
    'Fortress/citadel, "asentamiento" or "tell" for City/town/settlement, "kurgan" for '
    'Mound/tumulus, "sarn\u0131\u00e7" for Reservoir/aqueduct/canal. When check-answer finds no word '
    "of the type in a quote, quote the sentence in which the page says what the site is.",
    "source_url": FIELD_RULES_WD4["source_url"] + " Any of the names on record above names it.",
    "country": (
        "country is the modern state the site lies in; in the United Kingdom its part (England, "
        "Scotland, Wales, Northern Ireland).\n"
        "- keep: a source places the site in the stored country. value = the stored value.\n"
        "- replace: a source places it in another one. value = that country in the spelling this "
        "database uses (listed above).\n"
        "- unresolved: no source says where this very site lies. The field stays as it is and the "
        "site goes to the owner's list.\n"
        "A quote must name the country, in English or in the spelling above, as the place of this "
        "very site."
    ),
}

RESEARCH_WD5S = _swap(
    RESEARCH_WD3,
    "- A national register's own record is often",
    "- Search in English and in the language of the country, with every name on record above, and "
    "look for the site in the national or regional register of its country before you give up: most "
    "sites that no English page dates have a record there.\n"
    "- A national register's own record is often",
)
#: WD4's answer object with its `quotes` key written out: its text named the key behind the list.
ANSWER_FORMAT_WD5S = _swap(
    ANSWER_FORMAT_WD4,
    '{{"url": "https://...", "quote": "verbatim text"}} quotes, ',
    '"quotes": [{{"url": "https://...", "quote": "verbatim text"}}], ',
)

#: Owner decision D101 (2026-11-06): a period word writes the start of that period in the site's own
#: country (`pipeline.periods.REGIONAL_STARTS`), and a year the source states beats the period word
#: (`answers.date_stated`). A round exported since records `PERIOD_RULE_KEY: D101` (D111 from 2026-11-06 on) and is asked
#: the sentence below in place of the fixed-table one; a round exported before records no key and
#: keeps the text it was asked, because import renders every prompt again and compares its hash.
PERIOD_RULE_KEY = R.PERIOD_RULE_KEY
#: A wd5s round's record of the types and countries its earlier rounds settled (`_counted_beside`).
COUNTED_BESIDE = "counted_beside"
D101 = "D101"
#: Owner decision D111 (2026-11-06, after the D99 pilot dated 7 of 50 sites and 2 of those wrongly):
#: the D101 sentence plus `_D111_SENTENCE`. A round exported from now on records D111; a D101 round
#: keeps the text it was asked.
D111 = R.D111
#: Owner decision D136 (2026-11-07) with D137: every epoch word dates, by the band it begins in. The
#: rounds of a run built since the campaign of 2026-12-21 record it (`rule.run_period_rule`).
D136 = R.D136
PERIOD_RULES = (D101, D111, D136)
_FIXED_TABLE_SENTENCE = (
    "The year is then read from a fixed table, not from you: the one start the vocabulary "
    'holds for that name ("iron age" -> -800, "neolithic" -> -4000, "victorian" -> 1837). '
)
_D101_SENTENCE = (
    "The year is then read from a fixed table, not from you, and it is the start of that period in "
    'the site\'s own country (owner decision D101): "neolithic" is -10000 in Syria or Jordan and '
    '-4000 in England, "roman" is 43 in England and -218 in Spain, "victorian" is 1837 everywhere. '
    "A period that began at different times in different regions is refused for a country the table "
    "holds no start for: then only a year from a source answers, or unresolved. A year beats a "
    "period word: when a page you quote states a year, century, millennium or BP age for the START "
    "of this site, answer with that year and no period_name - a period-word answer whose quote "
    "states a date is refused (leave out a quote whose date is not the start). "
)
#: What D111 adds to the D101 sentence. The four mistakes are the D99 pilot's (PILOT_REPORT.md of
#: output/remediation/fields/wd5r): Čertova pec and Rock Carvings at Åsli at the Palaeolithic or
#: Stone Age edge -3,000,000, Bant's Carn at the bare Bronze Age where the infobox says Middle Bronze
#: Age, Round Loaf from an uncited Russian stub and Tiverton from a community timeline, Petrovaradin
#: from "the territory of", Port Way from a sentence that only classifies the road. The coarse words
#: and the countries are `pipeline.periods.COARSE` and `SUBPHASE_REQUIRED`.
_D111_SENTENCE = (
    "Owner decision D111 adds four rules. (1) A coarse period word gives no year and is refused: "
    '"stone age", "palaeolithic" or "paleolithic" without lower, middle or upper, "prehistoric", '
    '"prehistory", "ancient history", "classical antiquity" (and "ancient" or "antiquity" are no '
    'names at all); a bare "bronze age" is refused in Britain, Ireland, Türkiye, the Levant, Greece, '
    "France and Italy, where only the early, middle or late Bronze Age a source names answers. (2) "
    "Answer the most precise epoch the source gives for the site's own beginning: where the page "
    "names a phase (Middle Bronze Age, Late Iron Age, Upper Palaeolithic, Late Roman, Chimu), answer "
    "that phase and never the wider word above it. (3) A weak source alone does not count: a "
    "Wikipedia stub in any language that cites no publication for the date, or a travel, tourism, "
    "community, personal or blog page. Read it as a lead and answer from a referenced article, a "
    "heritage register, a museum or a public body, or a scholarly publication that states the "
    "start - or answer unresolved. (4) The start is the beginning of THE SITE ITSELF: not of the "
    "territory, area, parish or modern town it lies in, not of a culture in general, not a first "
    "mention; and a sentence that only classifies the site (a road in the Roman road numbering "
    "system, a type of monument) dates nothing when the same source says the site may be older. "
)


#: The text of a D136 round in place of the fixed-table sentence. Its rules 2 to 4 are D111's own.
_D136_SENTENCE = (
    "The year is then read from a fixed table, not from you: it is the first year of the band of "
    "this database in which that epoch begins in the site's own country (owner decision D136: "
    '"iron age" begins about 800 BC in England, so the site is filed under 1500 - 500 BC and -1500 '
    "is written). A year beats a period word: when a page you quote states a year, century, "
    "millennium or BP age for the START of this site, answer with that year and no period_name - a "
    "period-word answer whose quote states a date before 1500 AD is refused (leave out a quote whose "
    "date is not the start). The period_name you send is English, from the list below; the quote "
    'stays in the language of its page ("Edad del Hierro", "Jungsteinzeit", "\u043f\u043e\u0441\u0435\u043b\u0435\u043d\u0438\u0435 '
    '\u0431\u0440\u043e\u043d\u0437\u043e\u0432\u043e\u0433\u043e \u0432\u0435\u043a\u0430"). '
    'A late phase the list holds no name of is sent with "late" before it ("late chalcolithic", '
    '"late copper age", "late la tene"); where it holds one ("late bronze age", "late middle ages" for '
    'late medieval), the wider word is refused. A page that names a span of phases ("Middle to Late '
    'Bronze Age") dates the site by the phase the span begins with ("middle bronze age"; the whole epoch '
    "where the list holds no name of that phase). "
    "Four rules. (1) Every epoch word dates the site, a wide one too: a bare "
    '"bronze age", "stone age" or "prehistoric" is an answer, never a reason for unresolved; the '
    "table reads a coarse word with the site's own monument type. The word must date the site "
    "itself: not a word inside its name, not finds of its surroundings, not a later renewal. "
) + _D111_SENTENCE[_D111_SENTENCE.index("(2) Answer") :]


#: The names `pipeline.periods.PERIODS` gained after rounds had been asked, each with the moment it
#: came in (D113: commit 86d9b82, 2026-11-06T15:37:58Z). The period_start rule lists every name
#: (`_period_list`), so a round exported before an addition was asked the list without it, and its
#: import renders it so (`period_rule_text`'s `asked_at`, the round's `exported_at`). A name added
#: to the table from now on is listed here with its commit's time.
PERIOD_NAMES_ADDED = (("2026-11-06T15:37:58+00:00", frozenset({"chimu", "late roman", "vinca"})),)


def _as_listed(text: str, asked_at: str) -> str:
    """`text` with the period list a round exported at `asked_at` was shown."""
    when = datetime.fromisoformat(asked_at)
    later: frozenset[str] = frozenset().union(
        *(names for at, names in PERIOD_NAMES_ADDED if datetime.fromisoformat(at) > when)
    )
    if not later:
        return text
    if not later <= P.PERIODS.keys():
        raise HandoffStepError(
            f"PERIOD_NAMES_ADDED names {sorted(later - P.PERIODS.keys())}, which the period table "
            "no longer holds"
        )
    current = _period_list(P.PERIODS)
    if current not in text:
        return text
    return _swap(text, current, _period_list(P.PERIODS.keys() - later))


def period_rule_text(text: str, period_rule: str | None, asked_at: str | None = None) -> str:
    """A field rule's text as a round with `period_rule` asks it: the D101 sentence in place of the
    fixed-table one for a D101 round, the D101 and the D111 sentence for a D111 round, the D136
    text for a D136 round, the text
    unchanged for a round exported before D101 (None).
    Any other value is refused: a round names the rule it was asked under or none. `asked_at` is
    the round's `exported_at` when an import renders the round again (the period list as it was
    then, `PERIOD_NAMES_ADDED`); None renders the list of now, as an export does."""
    if asked_at is not None:
        text = _as_listed(text, asked_at)
    if period_rule is None:
        return text
    if period_rule not in PERIOD_RULES:
        raise HandoffStepError(
            f"a round's {PERIOD_RULE_KEY} {period_rule!r} is not {D101!r} or {D111!r} "
            f"(nor {D136!r}, a run's own since 2026-12-21)"
        )
    if _FIXED_TABLE_SENTENCE not in text:
        return text
    if period_rule == D136:
        return _swap(text, _FIXED_TABLE_SENTENCE, _D136_SENTENCE)
    sentence = _D101_SENTENCE + (_D111_SENTENCE if period_rule == D111 else "")
    return _swap(text, _FIXED_TABLE_SENTENCE, sentence)


#: What a D99 question tells the researcher about its empty start (`OPEN_TEXT["d99-undated"]`). The
#: mistakes it names are the ones the three independent checkers of the D70 extractor found
#: (`output/remediation/fields/wd5x/spotcheck-{1,2,3}.json`, 2026-11-06).
D99_OPEN_TEXT = (
    "the start is empty (Undated). Owner decision D99 asks you for the START of this site, after a "
    "machine extractor that read the same sources failed. FIRST run\n"
    "   ./.venv/Scripts/python.exe scripts/remediation/fields/d99.py sources --label <the label>\n"
    "It prints what is already on disk for the site, each with the URL to cite: the cached English "
    "Wikipedia article, the item's articles in other languages, its Wikidata date claims, its "
    "Pleiades record and the register and other pages earlier passes cited. Read all of it, then "
    "the web if it states no start. Quote the article as a reader sees it (its prose), never its "
    "wikitext or infobox source, and never Wikidata: a Wikidata claim is a lead to a page that "
    "states it.\n"
    "The start is when THE SITE ITSELF was built, founded, first settled or first used. It is "
    "never: when it was discovered, excavated, surveyed or first mentioned in a text; a later event "
    "(a conquest, a Roman colony or refoundation, a mint, a destruction, a peak or 'main period' "
    "of occupation, 'flourished', 'important in Roman times'); a neighbouring site, a sub-site, a "
    "find, or a modern town or village of the same name; an upper bound ('4th century AD or "
    "earlier').\n"
    "The machine extractor was judged 26 of 30 wrong for these mistakes - do not repeat them: "
    "(1) 'Roman' written as AD 43 for a site outside Britain (Siponto, Thibilis, Asseria, "
    "Tilurium, Pompeii); (2) a period word taken from a sentence about something else - a find, "
    "a neighbour, flint knapping at the spot rather than the monument, or the site's own name "
    "('Wari Willka'); (3) a hedged pair ('Late Neolithic or Bronze Age') taken as a date; (4) a "
    "period's edge year written where the source dates the site otherwise (a bowl barrow the "
    "article dates to 2400-1500 BC is not -2900); (5) a collective entity - a village, parish, "
    "nature reserve, region or park - dated by a monument inside it; (6) a later phase taken as "
    "the start where the same article says the place existed earlier (pre-Roman Asseria, the "
    "Illyrian hill-fort under Roman Tilurium, Palaeolithic Perrin).\n"
    "Read the WHOLE article for an earlier start before you answer. When the sources give several "
    "starts of the site itself, answer the earliest one a source states for it and name in your "
    "reasoning the later dates you set aside. When no source states a start of the site itself, "
    "answer unresolved and say 'no dating stated' - that is an answer, not a failure"
)


#: A field of a WD3 question is open for one of these reasons (`population.py`).
OPEN_TEXT = {
    "empty": "the field is empty",
    "unresolved": "the stored point has no sourced witness: an earlier pass found none",
    "held": "the stored value has no source: an earlier pass could not read the pages it cited. "
    "A source that confirms it is a keep; a source for another value is a replace, which is "
    "listed for the owner and not written - only an empty field is filled",
    "unsourced": "the stored value has no source: an earlier pass found none (its clear was "
    "refused). A source that confirms it is a keep; a source for another value is a replace, "
    "which is listed for the owner and not written - only an empty field is filled",
    # lane wd5: a stored value is replaced, when it is one of these three
    "rule-made": "the stored start was made by a rule and found in no source: the beginning of "
    "the epoch a rule gives the site's type, the edge of the band the 2025 import filed the site "
    "under, or the inception date of the site's Wikidata item. No source stands behind it",
    "minimax-answered": "an earlier pass answered this field with a MiniMax model, whose answers "
    "failed their calibration (64.71 % agreement, the bar was 90 %). Whatever it decided - a "
    "value it wrote, a value it kept, or no value - no reliable pass has checked a source for it",
    "unsourced-point": "the stored point has no source: earlier passes found none for it, or "
    "found a better point that a guard refused",
    # lane wd5, a reader-gap run (`population.reader_gap_fields`): the period is empty
    "reader-gap": "the start is empty: an earlier Claude pass answered unresolved, yet its own "
    "answer names a dated value. The readers that checked its quotes then could not read the "
    "sentence (another language, a period name, a BP age); they read it now. A source that states "
    "the start is an answer - quote it in its own language; the empty field stays empty only when "
    "none can be quoted",
    # owner decision D99 (2026-11-06): the undated shown sites, asked by a Claude researcher after
    # the deterministic extractor of D70 failed (gold 0.7034, three spot checks 26-29 of 30 wrong)
    "d99-undated": D99_OPEN_TEXT,
    # a listed-point run (`population.py build --stage wd5 --sites FILE --point`): the orchestrator
    # names a stored point a later finding puts in doubt; its reason is the question's "What stands"
    "listed-point": "the stored point is asked once more: no source stands behind it, and a later "
    "finding puts it in doubt - what was found is below, under 'What stands'. The point of "
    "another site of a similar name, of the modern town or of the region is not this site's point",
    # lane wd5s (`open_fields.py`): the finding stands below the reason
    "review-wrong": "a review of this site's page found the stored value wrong (below). The review "
    "read our record, the site's article and our own text and opened no other page: look its "
    "statement up in the article before you follow it. A source may confirm the stored value (keep) "
    "or give another (replace)",
    "review-unclear": "a review of this site's page could not tell whether the stored value is "
    "right (below). A source that confirms it is a keep; a source for another value is a replace",
    "referent-changed": "this record was moved to another place of the same or a similar name "
    "(below): its name, its item and its source page are the new place's, and its point, its type and "
    "its start may still be the old one's. Decide the field for the place the record names now",
    "place-refused": "an earlier answer about this site's place was not written, because the point "
    "and the country would not have agreed (below). Both are asked again: decide each for this very "
    "site, so that the point lies in the country",
}
REFERENT_CHANGED = "referent-changed"
WD1_SHOWN_CHARS = 600
#: How many of a site's own links a WD3 question lists (best first).
LINKS_SHOWN = 10

#: What the site's own article carried when the dataset was imported, told to the agent as a claim
#: to check. Measured 2026-10-04 against the 2,775 curated sites that have a period: the file's
#: nine-band `Period` agrees with the stored `period_start` in 70.6 % of the cases and its `Year` in
#: 20.9 %, and none of 1,544 Years lands inside the stored [period_start, period_end] span. No code
#: path reads a value because it equals the claim: an answer needs a page it quotes either way.
ORIGINAL_CLAIM = (
    "The original import of this database (2025-12-18) kept what the site's own article carried "
    'then ("{title}", matched on its {match}): Year "{year}", Period "{period}".\n'
    "A claim to confirm or contradict, not a source. The band spans up to a thousand years, the "
    "file disagrees with what this database holds for about a third of the sites that have both, "
    "and no answer is read because it agrees with it: confirm or contradict it with a page you "
    "quote.\n"
)


#: The stages that show the original import's claim: WD4's and the recheck's.
HINT_STAGES = (R.ONE_FAMILY_PERIOD.stage, R.RECHECK.stage, R.OPEN_FIELDS.stage)


def _original_claim(hint: Mapping[str, Any] | None, rule: R.Rule) -> list[str]:
    """The lines of the original import's own period claim, or none. WD4 and wd5 only: the two
    older lanes asked their question without it, and their prompts are pinned by hash."""
    if hint is None or rule.stage not in HINT_STAGES:
        return []
    year, period = str(hint.get("year") or "").strip(), str(hint.get("period") or "").strip()
    if not year and not period:
        return []
    return [
        ORIGINAL_CLAIM.format(
            title=hint.get("title") or "the article",
            match=hint.get("match") or "stored URL",
            year=year or "empty",
            period=period or "empty",
        )
    ]


def _evidence_lines(field: str, status: Mapping[str, Any]) -> list[str]:
    ev = status["evidence"]
    lines: list[str] = []
    if field == "coordinates":
        for w in ev.get("witnesses", []):
            lines.append(
                f"  - {w['source']}: {w['point'][0]}, {w['point'][1]} "
                f"({w['km_from_stored']} km from the stored point)"
            )
        if ev.get("stacked"):
            lines.append(
                f"  - {ev['stacked']} other site(s) of the database hold exactly the stored point"
            )
    elif field == "period_start":
        for d in ev.get("dates", []):
            lines.append(f"  - wikidata {d['property']}: {d['time']}")
        for d in ev.get("modern", []):
            lines.append(
                f"  - wikidata {d['property']}: {d['time']} - not read: a date from "
                f"{C.MODERN} AD on is a designation, park or museum date, not the site's start"
            )
        if status["stored"] is not None:
            lines.append(f"  - the stored value's bucket: {C.bucket(int(status['stored']))}")
    elif field == "site_type":
        for c in ev.get("classes", []):
            lines.append(f"  - the item is an instance of: {c['label']} ({c['qid']})")
    elif field == "country":
        lines.append("  - the spellings of this database: " + ", ".join(ev["spellings"]))
    else:
        kind = ev.get("kind")
        if kind == H.URL_WIKIPEDIA:
            lines.append(
                f"  - {ev['lang']}.wikipedia: resolves to {ev['resolved_title']!r}"
                + (f"#{ev['fragment']}" if ev.get("fragment") else "")
                + (" (a redirect)" if ev.get("redirected") else "")
                + (" - missing" if ev.get("missing") else "")
            )
        elif kind == H.URL_WEB:
            lines.append(
                f"  - HTTP {ev.get('status')}, served at {ev.get('final_url')}, title "
                f"{ev.get('page_title')!r}" + (f", error {ev['error']}" if ev.get("error") else "")
            )
    return lines


@dataclass(frozen=True)
class Texts:
    """What a rule's question says in its own words: the opening, each field's rules, what an empty
    field and a re-ask are told, how to research and the answer's format."""

    intro: str
    field_rules: Mapping[str, str]
    empty_note: str
    retry_note: str
    research: str
    answer_format: str


TEXTS = {
    R.TWO_FAMILIES.name: Texts(
        intro=(
            "You are an Opus researcher in the structured-field repair (lane WD1) of a curated "
            "database of ancient sites. This question is about ONE site and the fields listed "
            "below. Research each field on its own and decide it from sources you quote."
        ),
        field_rules=FIELD_RULES,
        empty_note=(
            "The field is empty, so keep is no answer: replace with a sourced value, or clear "
            "to leave it empty."
        ),
        retry_note=(
            "An earlier answer to this field did not count: {why}. Answer it again "
            "from sources the checker can read - or clear it (unresolved for coordinates) "
            "when none can be quoted."
        ),
        research=RESEARCH + "\n" + KNOWN_FETCH_TROUBLE,
        answer_format=ANSWER_FORMAT,
    ),
    R.ONE_FAMILY.name: Texts(
        intro=(
            "You are a researcher in the structured-field fill (lane WD3) of a curated database "
            "of ancient sites. This question is about ONE site and the open fields listed below: "
            "each is empty, or holds a value no source stands behind yet. Research each field on "
            "its own and decide it from a source you quote."
        ),
        field_rules=FIELD_RULES_WD3,
        empty_note=(
            "The field is empty, so keep is no answer: replace with a sourced value, or answer "
            "unresolved to leave it empty."
        ),
        retry_note=(
            "An earlier answer to this field did not count: {why}. Answer it again "
            "from a source the checker can read - or answer unresolved when none can be quoted."
        ),
        research=RESEARCH_WD3 + "\n" + KNOWN_FETCH_TROUBLE,
        answer_format=ANSWER_FORMAT_WD3,
    ),
    R.ONE_FAMILY_PERIOD.name: Texts(
        intro=(
            "You are a researcher in the structured-field fill (lane WD4) of a curated database "
            "of ancient sites. This question is about ONE site and the open fields listed below: "
            "each is empty, or holds a value no source stands behind yet. Research each field on "
            "its own and decide it from a source you quote."
        ),
        field_rules=FIELD_RULES_WD4,
        empty_note=(
            "The field is empty, so keep is no answer: replace with a sourced value or a sourced "
            "period name, or answer unresolved to leave it empty."
        ),
        retry_note=(
            "An earlier answer to this field did not count: {why}. Answer it again "
            "from a source the checker can read - or answer unresolved when none can be quoted."
        ),
        research=RESEARCH_WD3 + "\n" + KNOWN_FETCH_TROUBLE,
        answer_format=ANSWER_FORMAT_WD4,
    ),
    R.RECHECK.name: Texts(
        intro=(
            "You are a researcher in the structured-field re-check (lane wd5) of a curated "
            "database of ancient sites. This question is about ONE site and the fields listed "
            "below: each holds a value, or nothing, that no reliable pass has found a source "
            "for. Research each field on its own and decide it from a source you quote."
        ),
        field_rules=FIELD_RULES_WD5,
        empty_note=(
            "The field is empty, so keep is no answer: replace with a sourced value or a sourced "
            "period name, or answer unresolved."
        ),
        retry_note=(
            "An earlier answer to this field did not count: {why}. Answer it again "
            "from a source the checker can read - or answer unresolved when none can be quoted."
        ),
        research=RESEARCH_WD5 + "\n" + KNOWN_FETCH_TROUBLE,
        answer_format=ANSWER_FORMAT_WD5,
    ),
    R.OPEN_FIELDS.name: Texts(
        intro=(
            "You are a researcher in the repair of open fields (lane wd5s) of a curated database of "
            "ancient sites. This question is about ONE site and the fields listed below: each is "
            "empty, or holds a value a finding calls wrong or unclear. Research each field on its "
            "own and decide it from a source you quote."
        ),
        field_rules=FIELD_RULES_WD5S,
        empty_note=(
            "The field is empty, so keep is no answer: replace with a sourced value or a sourced "
            "period name, or answer unresolved to leave it empty."
        ),
        retry_note=(
            "An earlier answer to this field did not count: {why}. Answer it again "
            "from a source the checker can read - or answer unresolved when none can be quoted."
        ),
        research=RESEARCH_WD5S + "\n" + KNOWN_FETCH_TROUBLE,
        answer_format=ANSWER_FORMAT_WD5S,
    ),
}


def _site_lines(line: Mapping[str, Any], rule: R.Rule) -> list[str]:
    item = line["qid"]
    out = [
        f"- name: {line['name']}",
        f"- country: {line['country']}",
        f"- stored point: {line['fields']['coordinates']['stored']} (latitude, longitude)",
        f"- Wikidata item: {'https://www.wikidata.org/wiki/' + item if item else 'none'}"
        + (
            f" - possibly not the site: it is a {', '.join(line['identity']['containers'])}"
            if line["identity"]["doubt"]
            else ""
        ),
        f"- English Wikipedia article of the item: {line['enwiki'] or 'none'}",
    ]
    if rule.asks_open_fields:
        out.append(f"- stored source_url: {line['fields']['source_url']['stored'] or 'none'}")
        links = line["links"]
        if links:
            out.append("- pages the site's own page links to (best first):")
            out.extend(
                f"  - [{link['type']}] {link['title']} - {link['url']}"
                for link in links[:LINKS_SHOWN]
            )
        else:
            out.append("- pages the site's own page links to: none")
    if rule.open_fields:
        out.append(f"- other names on record: {'; '.join(line['aliases']) or 'none'}")
    return out


#: Where the quote of a review finding stands: the review's packet, no page of its own.
REVIEWED = "in what the review read (our record, the site's article or our own text)"


def finding_lines(finding: Mapping[str, Any]) -> list[str]:
    """A wd5s finding as a question shows it: whose it is, what it says, its quotes."""
    return [
        f"The finding ({finding['source']}): {finding['text']}",
        *(
            f"  - {q['url'] or REVIEWED}: {json.dumps(q['quote'], ensure_ascii=False)}"
            for q in finding["quotes"]
        ),
    ]


def _open_lines(line: Mapping[str, Any], field: str) -> list[str]:
    """WD3: why the field is open, and what the earlier pass (WD1, which asked for two source
    families) made of it - a lead to check, not evidence."""
    opened = line["open"][field]
    out = [f"Open because: {OPEN_TEXT[opened['why']]}."]
    made = opened.get("made")
    if made is not None:
        out.append(f"What stands: {made} (a lead to check, not evidence).")
    earlier = opened["wd1"]
    if earlier is not None:
        out.append(
            f"The earlier pass (lane WD1, two independent source families required) decided "
            f"{earlier['decision']}: {earlier['reasoning'][:WD1_SHOWN_CHARS]} "
            "(a lead to check, not evidence)."
        )
    finding = opened.get("finding")
    if finding is not None:
        out.extend(finding_lines(finding))
    if opened.get("earlier"):
        out.append(
            "Quotes on record for this field, found on their page by an earlier pass, with what "
            "became of the answer (leads: read the page again before you quote it):"
        )
        out.extend(
            f"  - {q['url']}: {json.dumps(q['quote'], ensure_ascii=False)} - {q['became']}"
            for q in opened["earlier"]
        )
    return out


def vocabulary_of(field: str, rule: R.Rule) -> str:
    """The values a field can hold: the acceptance's own text, and in lane wd5s the site types
    without the merged aliases (D25), which its check refuses."""
    if field == "site_type" and rule.open_fields:
        types = ", ".join(f"`{name}`" for name in TY.offered_types())
        return f"The canonical types - the only values this field can hold: {types}."
    return definitions(field)


def render_prompt(
    line: Mapping[str, Any],
    fields: Sequence[str],
    notes: Mapping[str, str] | None = None,
    rule: R.Rule = R.DEFAULT,
    hint: Mapping[str, Any] | None = None,
    period_rule: str | None = None,
    asked_at: str | None = None,
) -> str:
    """The exact question for one site and `fields` - a pure function of the classified line, of
    the rule the run decides under, of the site's original-import claim (`hint`, `read_hints`, WD4
    only), of the round's `period_rule` (`period_rule_text`: D111, D101 or, for a round exported
    before D101, None), of when the round was asked (`asked_at`: its `exported_at` on import, None on
    export) and, in a re-ask, of why each field's last answer did not count (`notes`, kept in the
    round's record)."""
    notes = notes or {}
    fields = [f for f in C.ASKED_FIELDS if f in fields]
    if not fields:
        raise HandoffStepError(f"{line['site_id']}: a question needs at least one field")
    texts = TEXTS[rule.name]
    out = [
        texts.intro,
        "",
        "## The site",
        "",
        *_site_lines(line, rule),
        "",
        "## The fields you decide",
        "",
    ]
    for field in fields:
        status = line["fields"][field]
        out.append(f"### {field}")
        out.append("")
        out.append(f"Stored value: {json.dumps(status['stored'], ensure_ascii=False)}")
        if rule.asks_open_fields:
            out.extend(_open_lines(line, field))
        out.append(f"Why you are asked: {status['status']} - {status['reason']}")
        evidence = _evidence_lines(field, status)
        if evidence:
            out.append("What the machine read:")
            out.extend(evidence)
        if field == "period_start":
            moved = "open" in line and line["open"][field]["why"] == REFERENT_CHANGED
            # the import's claim was made for the place the record named before
            claim = [] if moved else _original_claim(hint, rule)
            if claim:
                out.extend(claim)
        if status["flags"]:
            out.append(
                "An earlier reading found this field wrong (a lead to check, not evidence - "
                "decide from the sources you quote):"
            )
            out.extend(f"  - {flag}" for flag in status["flags"])
        if status["stored"] is None:
            out.append(texts.empty_note)
        if field in notes:
            out.append(texts.retry_note.format(why=notes[field]))
        out.append("")
        out.append(period_rule_text(texts.field_rules[field], period_rule, asked_at))
        vocabulary = vocabulary_of(field, rule)
        if vocabulary:
            out.append("")
            out.append(vocabulary)
        out.append("")
    out.append(texts.research)
    out.append(texts.answer_format.format(keys=", ".join(f'"{f}"' for f in fields)))
    return "\n".join(out)


# ------------------------------------------------------------------------------ export
def batches(
    labels: Sequence[str],
    classified: Mapping[str, Any],
    round_no: int,
    stage: str = STAGE,
    size: int = BATCH_SIZE,
) -> list[tuple[str, list[str]]]:
    """Sites by country, then name, cut into batches of `size` (`BATCH_SIZE` unless the export names
    one) - one agent reads one country's registers for a whole batch."""
    if isinstance(size, bool) or size < 1:
        raise HandoffStepError(f"batch size {size!r} is not a count of 1 or more")
    ordered = sorted(
        labels,
        key=lambda s: (classified[s]["country"] or "", classified[s]["name"].casefold(), s),
    )
    return [
        (f"{stage}-r{round_no}-b{number + 1:04d}", ordered[i : i + size])
        for number, i in enumerate(range(0, len(ordered), size))
    ]


def _answering_model(run: Path, model: str | None) -> str | None:
    """The model id this round's answers are recorded under, or `None` when the rule's own brief
    asks each agent to name what it runs as (WD1). It must be one of `opus_handoff.NEW_ANSWER_MODELS`
    (Claude's, owner decision D6, 2026-10-08), because the brief writes it into the recording
    command and the journal keeps it - a typo here would be a stamp no model ever earned
    (2026-10-04: WD3's round 1 lost eight answers to an invented stamp, "wrong model", 0 of 91
    counted)."""
    rule = R.read_rule(run)
    if model is None:
        named = BRIEF_PARTS[rule.name]["model"]
        return None if named.startswith("<") else named
    if model not in OH.NEW_ANSWER_MODELS:
        raise HandoffStepError(
            f"{model!r} is not one of the model ids a new answer may carry: "
            f"{list(OH.NEW_ANSWER_MODELS)}"
        )
    return model


def _counted_beside(run: Path, fields_of: Mapping[str, Sequence[str]]) -> dict[str, dict[str, str]]:
    """The type and the country the earlier rounds of a run settled for the sites asked again: a
    period word of the new round is read with them (`answers.read_beside`)."""
    out: dict[str, dict[str, str]] = {}
    for a in _read_jsonl(run / ATTEMPTS_FILE):
        if a["counted"] and a["field"] in A.BESIDE and a["site_id"] in fields_of:
            if a["answer"]["decision"] in (A.KEEP, A.REPLACE):
                out.setdefault(a["site_id"], {})[a["field"]] = a["answer"]["value"]
    return out


def _export_round(
    run: Path,
    handoff: Path,
    round_no: int,
    fields_of: Mapping[str, Sequence[str]],
    notes: Mapping[str, Mapping[str, str]],
    model: str | None = None,
    batch_size: int = BATCH_SIZE,
) -> dict[str, Any]:
    rule = R.read_rule(run)
    _refuse_machine_rule(run, rule)
    answering = _answering_model(run, model)
    rounds = read_rounds(run)
    if any(r["round"] == round_no for r in rounds):
        raise HandoffStepError(f"round {round_no} is already exported")
    target = _resolve(handoff)
    if target.exists() and any(target.iterdir()):
        raise HandoffStepError(f"{handoff} is not empty: a round gets a directory of its own")
    classified = read_classified(run)
    hints = read_hints(run)
    period_rule = R.run_period_rule(run)
    groups = batches(list(fields_of), classified, round_no, rule.stage, batch_size)
    for batch_id, labels in groups:
        for label in labels:
            OH.export(
                target,
                batch_id=batch_id,
                stage=rule.stage,
                label=label,
                field="+".join(fields_of[label]),
                prompt=render_prompt(
                    classified[label],
                    fields_of[label],
                    notes.get(label),
                    rule,
                    hints.get(label),
                    period_rule,
                ),
            )
    record = {
        "round": round_no,
        "handoff": _shown(handoff),
        "model": answering,
        "batch_size": batch_size,
        "batches": dict(groups),
        "fields": {label: list(fields_of[label]) for label in sorted(fields_of)},
        "notes": {label: dict(notes[label]) for label in sorted(notes)},
        PERIOD_RULE_KEY: period_rule,
        "exported_at": H.now(),
    }
    if rule.open_fields:
        record[COUNTED_BESIDE] = _counted_beside(run, fields_of) if rounds else {}
    _write_jsonl(run / ROUNDS_FILE, [*rounds, record])
    return {
        "round": round_no,
        "handoff": record["handoff"],
        "sites": len(fields_of),
        "fields": sum(len(f) for f in fields_of.values()),
        "batches": len(groups),
    }


def _cut(
    classified: dict[str, Any], fields_of: dict[str, list[str]], sites: frozenset[str]
) -> dict[str, list[str]]:
    """The named sites' questions, or a refusal naming what cannot be asked. A cut file that drifted
    from the run would otherwise export fewer batches than it claims, silently."""
    if not sites:
        raise HandoffStepError("a cut that names no site asks nothing - name at least one")
    unknown = sorted(set(sites) - set(classified))
    if unknown:
        raise HandoffStepError(
            f"the cut names {len(unknown)} site(s) the run does not hold, e.g. {unknown[0]!r}"
        )
    silent = sorted(set(sites) - set(fields_of))
    if silent:
        raise HandoffStepError(
            f"the cut names {len(silent)} site(s) with nothing open, e.g. {silent[0]!r}"
        )
    return {sid: fields_of[sid] for sid in sorted(sites)}


def _read_site_ids(path: Path) -> frozenset[str]:
    """The ids of a cut file, one per line. An unreadable file is refused by name."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise HandoffStepError(f"the cut file {path} cannot be read: {exc}") from exc
    return frozenset(line.strip() for line in text.splitlines() if line.strip())


def export(
    run: Path,
    handoff: Path,
    model: str | None = None,
    *,
    sites: frozenset[str] | None = None,
    batch_size: int = BATCH_SIZE,
) -> dict[str, Any]:
    """Round 0: every site with a field in CONFLICT or MISSING or flagged, with exactly those fields.

    `model` is the stamp the round's answers may carry, stored in the round's record and named by
    every brief of it; the default is what the run's rule names. It is the only place a model id
    reaches an answer, so a lane answered by another model says so here (2026-10-04).

    `batch_size` is the sites per batch (`BATCH_SIZE`); it is recorded in the round.

    `sites` cuts the round down to the named sites of this run, and the run keeps every site it
    classified: a round's own record lists the questions it asked, so a cut shows up as the
    questions that are not in it. A site the run does not hold, or holds with nothing open, is
    refused by name instead of being dropped. The owner's cut of 2026-10-04: 18 batches for the 144
    live sites whose period cell is empty, out of a run that holds 2,636."""
    if read_rounds(run):
        raise HandoffStepError("round 0 is exported already - re-asks go through export-reask")
    classified = read_classified(run)
    # a carried decision (`carry.py`, lane wd5) already answers its cell: it is not asked again
    carried = CA.carried_cells(run)
    fields_of = {
        sid: [field for field in line["asked"] if (sid, field) not in carried]
        for sid, line in classified.items()
    }
    fields_of = {sid: fields for sid, fields in fields_of.items() if fields}
    if sites is not None:
        fields_of = _cut(classified, fields_of, sites)
    return _export_round(run, handoff, 0, fields_of, {}, model, batch_size)


def export_reask(run: Path, handoff: Path) -> dict[str, Any]:
    rounds = read_rounds(run)
    if not rounds:
        raise HandoffStepError("nothing was exported")
    last = max(r["round"] for r in rounds)
    reask_path = run / REASK_FILE
    if not reask_path.exists():
        raise HandoffStepError(f"import round {last} before a re-ask")
    reask = json.loads(reask_path.read_text(encoding="utf-8"))
    if reask["after_round"] != last:
        raise HandoffStepError(f"import round {last} before a re-ask")
    if not reask["fields"]:
        raise HandoffStepError("nothing to ask again")
    if last >= MAX_ROUND:
        raise HandoffStepError(
            f"round {last} was the last: a field is asked at most {MAX_ROUND + 1} times"
        )
    attempts = _read_jsonl(run / ATTEMPTS_FILE)
    counted = {(a["site_id"], a["field"]) for a in attempts if a["counted"]}
    named = [(site, field) for site, fields in reask["fields"].items() for field in fields]
    stale = sorted(f"{site}/{field}" for site, field in named if (site, field) in counted)
    if stale:
        raise HandoffStepError(
            f"REASK.json names {len(stale)} field(s) with a counted answer ({stale[:3]}): import "
            "again - a counted field is never asked again"
        )
    reasons = {(a["site_id"], a["field"]): a["reason"] for a in attempts if a["round"] == last}
    notes = {
        site: {field: str(reasons[(site, field)]) for field in fields}
        for site, fields in reask["fields"].items()
    }
    # a re-ask goes to a new agent of the same lane, so it carries the round's stamp forward
    carried = next((r.get("model") for r in rounds if r["round"] == last), None)
    # the run keeps the batch size of its first round (a run exported before the size was
    # recorded was cut into 8)
    size = next(r for r in rounds if r["round"] == 0).get("batch_size", LEGACY_BATCH_SIZE)
    return _export_round(run, handoff, last + 1, reask["fields"], notes, carried, size)


# ------------------------------------------------------------------------------ the agent's aids
def _round_of(run: Path, handoff: Path) -> dict[str, Any]:
    wanted = _resolve(handoff).resolve()
    for record in read_rounds(run):
        if _resolve(Path(record["handoff"])).resolve() == wanted:
            return record
    raise HandoffStepError(f"{handoff} is not the directory of an exported round of {run}")


def check_answer(run: Path, handoff: Path, batch_id: str, label: str, text: str) -> dict[str, Any]:
    """The shape and page-free problems of one answer, per field - nothing is fetched."""
    record = _round_of(run, handoff)
    if label not in record["batches"].get(batch_id, []):
        raise HandoffStepError(f"{batch_id}/{label} is no question of {handoff}")
    line = read_classified(run)[label]
    try:
        checked = A.check_shape(
            text,
            record["fields"][label],
            line,
            R.read_rule(run),
            record.get(PERIOD_RULE_KEY),
            record.get(COUNTED_BESIDE, {}).get(label),
        )
    except AnswerError as exc:
        return {"ok": False, "problems": {"answer": str(exc)}}
    problems = {f: a for f, a in checked.items() if isinstance(a, str)}
    return {"ok": not problems, "problems": problems}


BRIEF = """You are {role} {batch} of the {lane} structured-field {work}. You answer {count} \
question(s), each about another site. Answer each one on its own, as if it were the only one.

Read ONLY your prompt files: {handoff}/{batch}/MANIFEST.jsonl lists them, one JSON line per question \
with its "label" and its "prompt_path" (relative to {handoff}). Open no other file of the repository - \
no other batch, nothing else under output/ or docs/, no database, no git history. {evidence}

For each question:
1. Read {handoff}/<prompt_path>.
2. Research on the web and decide each field, exactly as the prompt asks. Copy every quote from the \
page itself, character for character.
3. Write your answer - only the JSON object the prompt specifies - to a new UTF-8 file of your own:
   {scratch}/<label>.json
4. Check it (nothing is fetched; the quotes are checked against their pages at import):
   ./.venv/Scripts/python.exe scripts/remediation/fields/handoff.py check-answer --run {run} \
--handoff {handoff} --batch-id {batch} --label <label> --text-file {scratch}/<label>.json
   It prints the problems per field, if any: fix the answer, never the finding - a field you cannot \
source {unsourced}.
5. Record it - an answer is written once:
   ./.venv/Scripts/python.exe scripts/remediation/opus_handoff.py answer --dir {handoff} \
--batch-id {batch} --stage {stage} --label <label> --answered-by {batch} \
--model {model}{role_flag} \
--text-file {scratch}/<label>.json

When every question of the batch is recorded, report how many answers you recorded.
"""


#: What differs between the rules' briefs: who answers, where the evidence comes from, what a field
#: nobody can source is, and the model id the answer is recorded with: the current model of the
#: lanes' researcher role (`RECHECK_MODEL`, the registry's `field_researcher`), never written out -
#: an owner move (D153, D157, D159) would otherwise leave a brief naming a model the recorder
#: refuses.
#: (Owner decision 2026-10-01 had every answering agent of WD3 on Sonnet 5.5; WD1's agents named
#: what they ran as.)
BRIEF_PARTS = {
    R.TWO_FAMILIES.name: {
        "role": "Opus researcher",
        "lane": "WD1",
        "work": "repair",
        "evidence": (
            "Your evidence is your own web research, as each prompt says: heritage registers, "
            "Wikidata, Wikipedia in any language, Pleiades, excavation reports, museum and "
            "university pages. " + WR.POLITENESS
        ),
        "unsourced": 'is "clear" (or "unresolved" for coordinates)',
        "model": f"<the model id you run as: {RECHECK_MODEL}>",
    },
    R.ONE_FAMILY.name: {
        "role": f"{OH.ANSWER_FAMILIES[RECHECK_MODEL].capitalize()} researcher",
        "lane": "WD3",
        "work": "fill",
        "evidence": (
            "Your evidence is your own web research, as each prompt says: start from the site's "
            "Wikidata item, its Wikipedia article in any language, its stored source_url and the "
            "pages listed in the prompt, then reputable sources - heritage registers, museums, "
            "universities, journals, Pleiades, excavation reports. Never ancientnerds.com, AI "
            "content farms or Wikipedia mirrors. " + WR.POLITENESS
        ),
        "unsourced": 'is "unresolved"',
        "model": RECHECK_MODEL,
    },
    R.ONE_FAMILY_PERIOD.name: {
        "role": f"{OH.ANSWER_FAMILIES[RECHECK_MODEL].capitalize()} researcher",
        "lane": "WD4",
        "work": "fill",
        "evidence": (
            "Your evidence is your own web research, as each prompt says: start from the site's "
            "Wikidata item, its Wikipedia article in any language, its stored source_url and the "
            "pages listed in the prompt, then reputable sources - heritage registers, museums, "
            "universities, journals, Pleiades, excavation reports. Never ancientnerds.com, AI "
            "content farms or Wikipedia mirrors. " + WR.POLITENESS
        ),
        "unsourced": 'is "unresolved"',
        "model": RECHECK_MODEL,
    },
    R.RECHECK.name: {
        "role": f"{OH.ANSWER_FAMILIES[RECHECK_MODEL].capitalize()} researcher",
        "lane": "WD5",
        "work": "re-check",
        "evidence": (
            "Your evidence is your own web research, as each prompt says: start from the site's "
            "Wikidata item, its Wikipedia article in any language, its stored source_url and the "
            "pages listed in the prompt, then reputable sources - heritage registers, museums, "
            "universities, journals, Pleiades, excavation reports. Never ancientnerds.com, AI "
            "content farms or Wikipedia mirrors.\n"
            "\n"
            "**Read Wikipedia from the cache first.** The Wikipedia "
            "articles the database ties to a site are on disk. For a question, before you fetch "
            "any Wikipedia page, run\n"
            "   ./.venv/Scripts/python.exe scripts/remediation/fields/handoff.py wiki-text "
            "--label <label>\n"
            "It prints the cached text of each such article with its own URL and revision. Quote "
            "from that text and cite that URL: the checker reads the live article at import, and "
            "a quote must match it character for character (footnote markers such as [22] are "
            "ignored on both sides).\n"
            "\n"
            "This is a re-check of a stored value, so the cached article is never your "
            "confirmation of it. " + WR.VERIFIER_RULE
        ),
        "unsourced": 'is "unresolved"',
        "model": RECHECK_MODEL,
        "role_flag": f" --role {RULE_ROLE[R.RECHECK.name]}",
    },
}


#: A wd5s question asks an empty field or one with a finding, so the re-check's warning about the
#: cached article gives way to what is true here.
OPEN_FIELDS_EVIDENCE = (
    "A field of this question is empty, or a finding calls its value wrong or unclear. The site's own "
    "article is a source you may quote. A finding of the site review quotes what the review read - our "
    "record, the article or our own text - and names no page: look the statement up in the article, "
    "and where the two differ decide which is about this very site. Search with the WebSearch tool, in "
    "English and in the language of the country, with every name on record, and look into the "
    "national or regional heritage register before you answer unresolved. "
)


#: A D99 run asks an EMPTY start (no stored value to confirm), so the re-check's warning about the
#: cached article gives way to what D99 asks: the site's own sources first (`d99.py sources`).
D99_REPLACED_EVIDENCE = (
    "This is a re-check of a stored value, so the cached article is never your confirmation of it. "
    + WR.VERIFIER_RULE
)
D99_EVIDENCE = (
    "This is a D99 dating question (owner decision D99): the start is EMPTY, there is no stored value "
    "to confirm. Run `./.venv/Scripts/python.exe scripts/remediation/fields/d99.py sources --label "
    "<label>` first - it prints the site's cached Wikipedia articles, its other-language articles, "
    "its Wikidata claims, its Pleiades record and the pages earlier passes cited - and read it all. "
    "The site's own article in any language is a source you may quote for its start; read the WHOLE "
    "article and its other-language versions for an earlier start before you answer, and where "
    "reputable sources give different starts for the site itself, answer the earliest one a source "
    "states and name the others in your reasoning. " + WR.POLITENESS
)


BRIEF_PARTS[R.OPEN_FIELDS.name] = {
    **BRIEF_PARTS[R.RECHECK.name],
    "lane": "WD5S",
    "work": "repair of open fields",
    "evidence": _swap(
        BRIEF_PARTS[R.RECHECK.name]["evidence"],
        D99_REPLACED_EVIDENCE,
        OPEN_FIELDS_EVIDENCE + WR.POLITENESS,
    ),
}


#: The command every brief of lane wd5 names for the cached articles, and a wd5s run's own: only the
#: run knows which of its records were moved (`own_pages`).
WIKI_TEXT = "handoff.py wiki-text --label"


def wiki_text_of(run: Path) -> str:
    return f"handoff.py wiki-text --run {_shown(run)} --label"


def own_pages(pages: Sequence[dict[str, Any]], line: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The cached articles that are about the place the record names. The cache is keyed by site and
    was built before D13 moved some records: of such a record (`moved` in its line) only a page that
    its English article or its source link names now is its own."""
    if not line.get("moved"):
        return list(pages)
    link = wikipedia_title(str(line["fields"]["source_url"]["stored"] or ""))
    named = {("en", line["enwiki"]), link}
    return [
        page
        for page in pages
        if any(
            title and (page["lang"], str(title).replace("_", " ")) in named
            for title in (page["title"], page.get("resolved_title"))
        )
    ]


def wiki_text(cache: W.WikiCache, label: str, run: Path | None) -> str:
    """The cached articles of a site for an agent. With the `run` of its question the old article of
    a moved record is left out, and the agent is told where the new one is."""
    pages = cache.pages(label)
    if run is None:
        return W.render(label, pages)
    line = read_classified(run).get(label)
    if line is None:
        raise HandoffStepError(f"{label} is no site of {_shown(run)}")
    own = own_pages(pages, line)
    if own or not line.get("moved"):
        return W.render(label, own)
    article = line["enwiki"] and W.article_url({"lang": "en", "title": line["enwiki"]})
    return (
        f"No cached Wikipedia page of {line['name']}: the record was moved to this place, and the "
        "cache holds the article of the place it named before. "
        + (f"Read the article live: {article}\n" if article else "It has no English article.\n")
    )


def is_d99_run(run: Path) -> bool:
    """Whether the run was built as a D99 dating run (`population.py build --d99`). A run without
    RUN.json is a WD1 run (`rule.read_rule`), never a D99 one."""
    path = run / R.RUN_FILE
    if not path.exists():
        return False
    facts = json.loads(path.read_text(encoding="utf-8"))
    reask = facts.get("reask")
    return isinstance(reask, dict) and reask.get("why") == "d99-undated"


def _refuse_machine_rule(run: Path, rule: R.Rule) -> None:
    """A run of a rule no agent answers (`rule.MACHINE_RULES`, the dating extractor's) is neither
    exported nor imported: its DECISIONS.jsonl is `dating.py run`'s and an import would overwrite it."""
    if rule.name in R.MACHINE_RULES:
        raise HandoffStepError(
            f"{run}: the {rule.name} rule asks no agent - its decisions are written by dating.py"
        )


def brief(run: Path, handoff: Path, batch_id: str) -> str:
    record = _round_of(run, handoff)
    if batch_id not in record["batches"]:
        raise HandoffStepError(f"{batch_id} is no batch of {handoff}")
    rule = R.read_rule(run)
    shown = _shown(handoff)
    # the stamp the round was exported with; a round exported before this was recorded keeps the
    # rule's own, which is what its answers were counted under
    parts = {
        "role_flag": "",
        **BRIEF_PARTS[rule.name],
        "model": record.get("model") or BRIEF_PARTS[rule.name]["model"],
    }
    if record.get("model"):
        # the round names the model, so the role must not claim to be another one
        parts["role"] = "researcher"
        if rule.name in RULE_ROLE:
            # the model the rule's role answers with now: the current one for a round exported
            # before an owner move without calibration (D153, D157, D159) took the role from the
            # model the round recorded (`roles.model_now`)
            parts["model"] = RO.model_now(RULE_ROLE[rule.name], record["model"])
    if rule.open_fields:
        parts["evidence"] = _swap(parts["evidence"], WIKI_TEXT, wiki_text_of(run))
    if is_d99_run(run):
        parts["evidence"] = _swap(parts["evidence"], D99_REPLACED_EVIDENCE, D99_EVIDENCE)
    return BRIEF.format(
        batch=batch_id,
        count=len(record["batches"][batch_id]),
        handoff=shown,
        scratch=f"{shown}-scratch/{batch_id}",
        run=_shown(run),
        stage=rule.stage,
        **parts,
    )


# ------------------------------------------------------------------------------ import
def transient(meta: Mapping[str, Any]) -> bool:
    """Whether a kept fetch failed for a reason that may pass: no answer, 429, a server error."""
    status = meta["status"]
    return status is None or int(status) == 429 or int(status) >= 500


def unreadable(meta: Mapping[str, Any]) -> bool:
    """Whether a kept fetch says nothing about the page: no answer, a refusal of the checker
    (`REFUSED_STATUS`), a server error - as against a 404, which says the page is not there."""
    status = meta["status"]
    return status is None or int(status) in REFUSED_STATUS or int(status) >= 500


def _page_meta(url: str, pages: Path) -> dict[str, Any]:
    return json.loads((pages / f"{Q.url_key(url)}.json").read_text(encoding="utf-8"))


def forget_transient(urls: Iterable[str], pages: Path) -> int:
    """Remove the kept fetch of each URL whose fetch failed transiently, so `Q.collect` asks it
    again; how many were removed. The record goes first, then its body (`Q.store_page` writes them
    the other way round: a record always names a body)."""
    forgotten = 0
    for url in sorted({Q.canonical_url(u)[0] for u in urls}):
        meta_path = pages / f"{Q.url_key(url)}.json"
        if meta_path.exists() and transient(json.loads(meta_path.read_text(encoding="utf-8"))):
            meta_path.unlink()
            (pages / f"{Q.url_key(url)}.body").unlink()
            forgotten += 1
    return forgotten


def _unreadable_quote(result: Mapping[str, Any], pages: Path) -> bool:
    """Whether a failed quote failed only because the checker could not read its page."""
    if result["outcome"] == Q.UNREADABLE:
        return True
    return result["outcome"] == Q.FETCH_FAILED and unreadable(_page_meta(result["source"], pages))


def value_page(value: str, pages: Path, net: Fetcher | None) -> dict[str, Any]:
    """Whether a source_url value is a served page of its own (`problem` is None, else why not,
    and whether only the checker's reading failed) and, for a Wikipedia article, the item it names -
    what a site_external_ids pass re-derives the site's ids from (`plan.py handoff`)."""
    meta = _page_meta(value, pages)
    out: dict[str, Any] = {
        "problem": None,
        "unreadable": False,
        "lang": None,
        "resolved_title": None,
        "wikibase_item": None,
    }
    if meta["status"] is None or not 200 <= int(meta["status"]) < 300:
        shown = meta["error"] or f"HTTP {meta['status']}"
        return {
            **out,
            "problem": f"the value's page was not served: {shown}",
            "unreadable": unreadable(meta),
        }
    if not C.same_page(value, str(meta["final_url"])):
        return {**out, "problem": f"the value's page redirects to {meta['final_url']}"}
    titled = wikipedia_title(value)
    if titled is None:
        return out
    if net is None:
        raise HandoffStepError("a Wikipedia value needs the API client to be resolved")
    lang, title = titled
    record = H.resolve_wiki_titles(net, lang, [title])[title]
    out.update(
        lang=lang, resolved_title=record["resolved_title"], wikibase_item=record["wikibase_item"]
    )
    if record["missing"] or record["invalid"]:
        return {**out, "problem": "the value's article does not exist"}
    if record["redirected"]:
        return {
            **out,
            "problem": f"the value is a redirect to {record['resolved_title']!r}: give the "
            "article's own URL",
        }
    if record["disambiguation"]:
        return {**out, "problem": "the value is a disambiguation page"}
    return out


def role_problem(rule: R.Rule, answer: OH.Answer) -> str | None:
    """Why an answer is not the one the rule's role gives, or `None`: a rule with a role
    (`RULE_ROLE`) takes only answers recorded under it (`opus_handoff.py answer --role`), by the
    model the registry gives the role. A rule without a role (WD1, WD3, WD4) takes what it took."""
    role = RULE_ROLE.get(rule.name)
    if role is None:
        return None
    if RO.role_of(answer.answered_by) != role:
        return (
            f"answered_by {answer.answered_by!r} names no {role} role: the answer was recorded "
            f"without `--role {role}`, so nothing says the registry's model wrote it - delete it "
            "and answer again"
        )
    return RO.answer_problem(answer.answered_by, answer.model, answered_at=answer.answered_at)


#: Why a question without an answer file does not count (`--unanswered-again`).
NOT_ANSWERED = "not answered: no agent recorded an answer in this round"


def import_rounds(
    run: Path,
    *,
    client: httpx.Client | None = None,
    net: Fetcher | None = None,
    pace: float = Q.PACE_SECONDS,
    unanswered_again: bool = False,
) -> dict[str, Any]:
    """Every round's answers: validated, parsed, quote-checked, decided.

    `unanswered_again` (`--unanswered-again`): a question no agent recorded an answer to is one that
    does not count (`NOT_ANSWERED`), so its fields wait for the next round's re-ask, and the answered
    ones are decided now. Without it an unanswered question refuses the import."""
    rule = R.read_rule(run)
    _refuse_machine_rule(run, rule)
    if (run / ADV_SELECTED).exists():
        raise HandoffStepError(
            f"{run / ADV_SELECTED} exists: the adversarial re-check was selected from this run's "
            "DECISIONS.jsonl, and an import would write the decisions again from the handoffs and "
            "drop its verdicts - delete adv/ and select again after the import"
        )
    classified = read_classified(run)
    hints = read_hints(run)
    rounds = sorted(read_rounds(run), key=lambda r: r["round"])
    if not rounds:
        raise HandoffStepError("nothing was exported")
    attempts: list[dict[str, Any]] = []
    for record in rounds:
        handoff = _resolve(Path(record["handoff"]))
        check = OH.validate(handoff)
        unanswered = {(m["batch_id"], m["label"]) for m in check.missing}
        if not check.ok and not (
            unanswered_again and not (check.stale or check.malformed or check.orphans)
        ):
            raise HandoffStepError(
                f"{record['handoff']}: {len(check.missing)} missing, {len(check.stale)} stale, "
                f"{len(check.malformed)} malformed, {len(check.orphans)} orphan answer(s) - every "
                "answer is validated before anything is imported"
            )
        manifest = {(line["batch_id"], line["label"]): line for line in OH.manifest(handoff)}
        asked = {(b, label) for b, labels in record["batches"].items() for label in labels}
        if set(manifest) != asked:
            raise HandoffStepError(f"{record['handoff']}: the manifest is not the round's record")
        for (batch_id, label), line in sorted(manifest.items()):
            fields = record["fields"][label]
            prompt = render_prompt(
                classified[label],
                fields,
                record["notes"].get(label),
                rule,
                hints.get(label),
                # a round exported before D101 carries no key: it was asked the fixed-table text
                record.get(PERIOD_RULE_KEY),
                record["exported_at"],
            )
            if OH.prompt_sha256(prompt) != line["prompt_sha256"]:
                raise HandoffStepError(
                    f"{batch_id}/{label}: the exported prompt is not this question's"
                )
            if (batch_id, label) in unanswered:
                attempts.extend(
                    {
                        "round": record["round"],
                        "batch_id": batch_id,
                        "site_id": label,
                        "field": field,
                        "answered_by": None,
                        "model": None,
                        "answered_at": None,
                        "answer": None,
                        "problem": NOT_ANSWERED,
                    }
                    for field in fields
                )
                continue
            answer = OH.read_answer(
                handoff, batch_id=batch_id, stage=rule.stage, label=label, prompt=prompt
            )
            problem = role_problem(rule, answer)
            if problem is not None:
                raise HandoffStepError(f"{batch_id}/{label}: {problem}")
            try:
                checked = A.check_shape(
                    answer.text,
                    fields,
                    classified[label],
                    rule,
                    record.get(PERIOD_RULE_KEY),
                    record.get(COUNTED_BESIDE, {}).get(label),
                )
            except AnswerError as exc:
                checked = dict.fromkeys(fields, f"malformed answer: {exc}")
            for field in fields:
                parsed = checked[field]
                attempts.append(
                    {
                        "round": record["round"],
                        "batch_id": batch_id,
                        "site_id": label,
                        "field": field,
                        "answered_by": answer.answered_by,
                        "model": answer.model,
                        "answered_at": answer.answered_at,
                        "answer": None if isinstance(parsed, str) else parsed.to_dict(),
                        "problem": parsed if isinstance(parsed, str) else None,
                    }
                )

    counted_before = {
        (a["round"], a["site_id"], a["field"])
        for a in _read_jsonl(run / ATTEMPTS_FILE)
        if a["counted"]
    }
    pages = run / PAGES_DIR
    # every quoted page, and every source_url value itself: a quote may spell the value's page
    # unencoded, the value is written percent-encoded - two keys of the page cache
    urls = sorted(
        {q[0] for a in attempts if a["answer"] for q in a["answer"]["quotes"]}
        | {
            str(a["answer"]["value"])
            for a in attempts
            if a["answer"]
            and a["field"] == "source_url"
            and a["answer"]["decision"] in (A.KEEP, A.REPLACE)
        }
    )
    refetched = forget_transient(urls, pages)
    if urls:
        if client is None:
            with H.open_client() as own:
                Q.collect(urls, pages, own, now=H.now, pace=pace)
        else:
            Q.collect(urls, pages, client, now=H.now, pace=pace)
    library = Q.Library(REPO, pages)
    own_net = net is None and any(
        a["answer"] and a["field"] == "source_url" and wikipedia_title(str(a["answer"]["value"]))
        for a in attempts
    )
    api = H.open_fetcher(run) if own_net else net
    try:
        for attempt in attempts:
            answer = attempt["answer"]
            if answer is None:
                attempt.update(
                    counted=False,
                    reason=attempt["problem"],
                    unreadable=False,
                    quotes=[],
                    value_page=None,
                )
                continue
            results = [
                asdict(
                    Q.check_quote(
                        {"source": u, "quote": q},
                        {"change_key": attempt["site_id"], "evidence_files": []},
                        library,
                    )
                )
                for u, q in answer["quotes"]
            ]
            failed = [r for r in results if r["outcome"] != Q.FOUND]
            reason, blind, page = None, False, None
            if failed:
                first = failed[0]
                detail = f" ({first['detail']})" if first["detail"] else ""
                reason = f"quote {first['outcome']}: {first['source']}{detail}"
                blind = all(_unreadable_quote(r, pages) for r in failed)
            elif attempt["field"] == "source_url" and answer["decision"] in (A.KEEP, A.REPLACE):
                page = value_page(str(answer["value"]), pages, api)
                reason, blind = page["problem"], page["unreadable"]
            attempt.update(
                counted=reason is None,
                reason=reason,
                unreadable=blind,
                quotes=results,
                value_page=page,
            )
    finally:
        if own_net and api is not None:
            api.close()

    decisions, waiting = _decide(attempts, classified, counted_before, rule)
    carried = CA.read_carried(run)
    if carried:
        asked = {(a["site_id"], a["field"]) for a in attempts}
        twice = sorted(f"{c['site_id']}/{c['field']}" for c in carried
                       if (c["site_id"], c["field"]) in asked)  # fmt: skip
        if twice:
            raise HandoffStepError(
                f"{len(twice)} carried cell(s) were asked as well, e.g. {twice[0]}: a carried "
                "decision is not asked again"
            )
        decisions = sorted([*decisions, *carried], key=lambda d: (d["site_id"], d["field"]))
    _write_jsonl(run / ATTEMPTS_FILE, attempts)
    _write_jsonl(run / DECISIONS_FILE, decisions)
    _write_json(run / REASK_FILE, {"after_round": rounds[-1]["round"], "fields": waiting})
    _write_jsonl(run / PAGES_INDEX, Q.page_index(urls, pages) if urls else [])
    return {
        "rounds": len(rounds),
        "attempts": len(attempts),
        "counted": sum(1 for a in attempts if a["counted"]),
        "not_counted": dict(
            sorted(
                Counter(
                    str(a["reason"]).split(":")[0] for a in attempts if not a["counted"]
                ).items()
            )
        ),
        "decisions": dict(
            sorted(Counter(f"{d['field']}:{d['decision']}" for d in decisions).items())
        ),
        "waiting_sites": len(waiting),
        "waiting_fields": sum(len(v) for v in waiting.values()),
        "urls": len(urls),
        "refetched": refetched,
        "carried": len(carried),
    }


def _decide(
    attempts: Sequence[Mapping[str, Any]],
    classified: Mapping[str, Mapping[str, Any]],
    counted_before: Iterable[tuple[int, str, str]],
    rule: R.Rule = R.DEFAULT,
) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    """Each asked (site, field): its latest counted answer, or - after the last round - exhausted.
    Under WD1's rule: held when the last answer failed only on unreadable pages (and always for
    coordinates, which cannot be cleared), else cleared. Under WD3's, which never clears: held when
    it failed only on unreadable pages, else unresolved - the field stays as it is, for the owner's
    list. `counted_before`: the (round, site, field) that counted at the last import - each must
    count still."""
    before = set(counted_before)
    by_cell: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for attempt in attempts:
        by_cell.setdefault((attempt["site_id"], attempt["field"]), []).append(attempt)
    decisions: list[dict[str, Any]] = []
    waiting: dict[str, list[str]] = {}
    for (site, field), tries in sorted(by_cell.items()):
        tries = sorted(tries, key=lambda a: a["round"])
        if [a["round"] for a in tries] != sorted({a["round"] for a in tries}):
            raise HandoffStepError(f"{site}/{field}: asked twice in one round")
        for attempt in tries:
            if (attempt["round"], site, field) in before and not attempt["counted"]:
                raise HandoffStepError(
                    f"{site}/{field}: round {attempt['round']}'s answer counted at the last import "
                    f"and no longer counts ({attempt['reason']}) - the kept pages or the answers "
                    "changed under the run"
                )
        counted = [a for a in tries if a["counted"]]
        line = classified[site]
        base = {
            "site_id": site,
            "name": line["name"],
            "field": field,
            "status": line["fields"][field]["status"],
            "stored": line["fields"][field]["stored"],
            "asked": len(tries),
        }
        if counted:
            chosen = counted[-1]
            answer = chosen["answer"]
            decisions.append(
                {
                    **base,
                    "decision": answer["decision"],
                    "value": answer["value"],
                    "via": COUNTED,
                    "round": chosen["round"],
                    "counted_rounds": [a["round"] for a in counted],
                    "answered_by": chosen["answered_by"],
                    "model": chosen["model"],
                    "quotes": chosen["quotes"],
                    "reasoning": answer["reasoning"],
                    "value_page": chosen["value_page"],
                    # the re-check reads the band again with the type and country that stand then
                    **(
                        {A.PERIOD_KEY: answer[A.PERIOD_KEY]}
                        if rule.open_fields and answer[A.PERIOD_KEY] is not None
                        else {}
                    ),
                }
            )
        elif tries[-1]["round"] >= MAX_ROUND:
            if tries[-1]["unreadable"] and (not rule.clearable or field != "coordinates"):
                outcome = HELD
            elif field == "coordinates" or not rule.clearable:
                outcome = A.UNRESOLVED
            else:
                outcome = A.CLEAR
            decisions.append(
                {
                    **base,
                    "decision": outcome,
                    "value": None,
                    "via": EXHAUSTED,
                    "round": tries[-1]["round"],
                    "counted_rounds": [],
                    "answered_by": None,
                    "model": None,
                    "quotes": [],
                    "reasoning": f"no counted answer in {len(tries)} rounds: "
                    + "; ".join(str(a["reason"]) for a in tries),
                    "value_page": None,
                }
            )
        else:
            waiting.setdefault(site, []).append(field)
    return decisions, {
        site: sorted(f, key=C.ASKED_FIELDS.index) for site, f in sorted(waiting.items())
    }


def pilot_report(run: Path) -> dict[str, Any]:
    """A finished run's exhausted fields - overall and per country - against the pilot's gate:
    PILOT.json with the verdict PASS or STOP. Under WD1's rule the gate is the share cleared on
    exhaustion (`PILOT_MAX_RATE`, `PILOT_MAX_COUNTRY_RATE` for a country with at least
    `PILOT_MIN_FIELDS` fields); under WD3's, which clears nothing, the share held because the
    checker could not read the cited pages (`PILOT_MAX_HELD_RATE`, `PILOT_MAX_COUNTRY_HELD_RATE`),
    and the share of every `unresolved` decision, whatever its `via`, is reported beside it
    (`unresolved_rate`), and the share of the fields of sites with a Wikidata item or an English
    Wikipedia article that an agent answered `unresolved` outright (`hinted_unresolved_rate`) is
    gated (`PILOT_MAX_HINTED_UNRESOLVED_RATE`): a lazy pilot cannot pass as a thin population."""
    rule = R.read_rule(run)
    reask = json.loads((run / REASK_FILE).read_text(encoding="utf-8"))
    if reask["fields"]:
        waiting = sum(len(v) for v in reask["fields"].values())
        raise HandoffStepError(
            f"{waiting} field(s) still wait for a re-ask: a pilot is reported when every field is "
            "decided"
        )
    classified = read_classified(run)
    tallies: dict[str, Counter[str]] = {}
    for d in _read_jsonl(run / DECISIONS_FILE):
        tally = tallies.setdefault(str(classified[d["site_id"]]["country"]), Counter())
        tally["fields"] += 1
        hinted = bool(classified[d["site_id"]]["qid"] or classified[d["site_id"]]["enwiki"])
        tally["hinted"] += hinted
        if d["decision"] == A.UNRESOLVED:
            tally["unresolved"] += 1
            if d["via"] == COUNTED:
                tally["hinted_unresolved"] += hinted
        if d["via"] == EXHAUSTED:
            tally[
                "exhausted_"
                + {A.CLEAR: "clear", A.UNRESOLVED: "unresolved"}.get(d["decision"], "held")
            ] += 1

    def row(tally: Counter[str]) -> dict[str, Any]:
        figures = {
            "fields": tally["fields"],
            "exhausted_clear": tally["exhausted_clear"],
            "exhausted_held": tally["exhausted_held"],
        }
        if rule.clearable:
            return {**figures, "clear_rate": round(tally["exhausted_clear"] / tally["fields"], 3)}
        return {
            **figures,
            "exhausted_unresolved": tally["exhausted_unresolved"],
            "unresolved": tally["unresolved"],
            "hinted": tally["hinted"],
            "hinted_unresolved": tally["hinted_unresolved"],
            "held_rate": round(tally["exhausted_held"] / tally["fields"], 3),
            "unresolved_rate": round(tally["unresolved"] / tally["fields"], 3),
            "hinted_unresolved_rate": (
                round(tally["hinted_unresolved"] / tally["hinted"], 3) if tally["hinted"] else 0.0
            ),
        }

    # the gated share, what it is called in a message, and its two lines
    gated, said, max_rate, max_country = (
        ("clear_rate", "cleared", PILOT_MAX_RATE, PILOT_MAX_COUNTRY_RATE)
        if rule.clearable
        else ("held_rate", "held as unreadable", PILOT_MAX_HELD_RATE, PILOT_MAX_COUNTRY_HELD_RATE)
    )
    count_key = "exhausted_clear" if rule.clearable else "exhausted_held"
    overall = row(sum(tallies.values(), Counter()))
    stopped_by = []
    if overall[gated] > max_rate:
        stopped_by.append(
            f"overall: {overall[count_key]} of {overall['fields']} fields {said} on "
            f"exhaustion ({overall[gated]})"
        )
    if (
        not rule.clearable
        and overall["hinted"] >= PILOT_MIN_FIELDS
        and overall["hinted_unresolved_rate"] > PILOT_MAX_HINTED_UNRESOLVED_RATE
    ):
        stopped_by.append(
            f"overall: {overall['hinted_unresolved']} of {overall['hinted']} fields of sites with "
            "a Wikidata item or an English Wikipedia article answered `unresolved` outright "
            f"({overall['hinted_unresolved_rate']}) - spot-check the agents' research"
        )
    countries = {country: row(tally) for country, tally in sorted(tallies.items())}
    for country, figures in countries.items():
        if figures["fields"] >= PILOT_MIN_FIELDS and figures[gated] > max_country:
            stopped_by.append(
                f"{country}: {figures[count_key]} of {figures['fields']} fields {said} on "
                f"exhaustion ({figures[gated]})"
            )
    report = {
        "verdict": "STOP" if stopped_by else "PASS",
        "stopped_by": stopped_by,
        "overall": overall,
        "countries": countries,
        "gate": {
            "rule": rule.name,
            "measure": gated,
            "max_rate": max_rate,
            "max_country_rate": max_country,
            "max_hinted_unresolved_rate": None
            if rule.clearable
            else PILOT_MAX_HINTED_UNRESOLVED_RATE,
            "min_country_fields": PILOT_MIN_FIELDS,
        },
        "reported_at": H.now(),
    }
    _write_json(run / PILOT_FILE, report)
    return report


def status(run: Path) -> dict[str, Any]:
    rounds = read_rounds(run)
    decisions = _read_jsonl(run / DECISIONS_FILE)
    return {
        "rounds": [
            {
                "round": r["round"],
                "handoff": r["handoff"],
                "batches": len(r["batches"]),
                "sites": len(r["fields"]),
            }
            for r in rounds
        ],
        "decisions": dict(
            sorted(Counter(f"{d['field']}:{d['decision']}:{d['via']}" for d in decisions).items())
        ),
    }


# ------------------------------------------------------------------------------ the CLI
def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    commands = {}
    for name in (
        "export",
        "export-reask",
        "brief",
        "check-answer",
        "import",
        "pilot-report",
        "status",
        "copy-hints",
    ):
        commands[name] = sub.add_parser(name)
        commands[name].add_argument("--run", type=Path, default=C.DEFAULT_OUT)
    commands["copy-hints"].add_argument(
        "--from",
        dest="source",
        type=Path,
        required=True,
        help="the original import's period claims (WD4's own ORIGINAL_PERIODS.jsonl), copied into "
        "the run before its first export",
    )
    wiki = sub.add_parser(
        "wiki-text", help="the cached Wikipedia articles of a site, for the agents of lane wd5"
    )
    wiki.add_argument("--label", required=True, help="the question's label: the site id")
    wiki.add_argument("--cache", type=Path, default=W.WIKI_CACHE)
    wiki.add_argument("--run", type=Path, help="the wd5s run of the question: its moved records")
    for name in ("export", "export-reask", "brief", "check-answer"):
        commands[name].add_argument("--handoff", type=Path, required=True)
    for name in ("brief", "check-answer"):
        commands[name].add_argument("--batch-id", required=True)
    commands["export"].add_argument(
        "--model",
        help="the stamp this round's answers may carry (one of opus_handoff.NEW_ANSWER_MODELS); "
        "default: what the run's rule names. The recording command in every brief names it, and it "
        "is what the journal keeps.",
    )
    commands["export"].add_argument(
        "--sites",
        type=Path,
        help="a file of site ids, one per line: this round asks only these sites of the run, and "
        "the run keeps the rest (the owner's cut of 2026-10-04: 18 of 330 batches)",
    )
    commands["export"].add_argument(
        "--batch-size",
        type=int,
        default=BATCH_SIZE,
        help="sites per batch (recorded in the round; re-ask rounds keep round 0's)",
    )
    commands["check-answer"].add_argument("--label", required=True)
    commands["check-answer"].add_argument("--text-file", type=Path, required=True)
    commands["import"].add_argument("--pace", type=float, default=Q.PACE_SECONDS)
    commands["import"].add_argument(
        "--unanswered-again",
        action="store_true",
        help="decide the answered questions now; the unanswered ones wait for the next re-ask",
    )
    args = parser.parse_args(argv)
    if args.command == "wiki-text":
        try:
            asked_in = None if args.run is None else _resolve(args.run)
            print(wiki_text(W.WikiCache(args.cache), args.label, asked_in), end="")
        except (W.WikiCacheError, HandoffStepError) as exc:
            print(f"REFUSED: {exc}", file=sys.stderr)
            return 1
        return 0
    run = _resolve(args.run)
    try:
        if args.command == "export":
            result: Any = export(
                run,
                args.handoff,
                args.model,
                sites=None if args.sites is None else _read_site_ids(_resolve(args.sites)),
                batch_size=args.batch_size,
            )
        elif args.command == "export-reask":
            result = export_reask(run, args.handoff)
        elif args.command == "brief":
            print(brief(run, args.handoff, args.batch_id))
            return 0
        elif args.command == "check-answer":
            text = _resolve(args.text_file).read_bytes().decode("utf-8")
            result = check_answer(run, args.handoff, args.batch_id, args.label, text)
            print(json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True))
            return 0 if result["ok"] else 1
        elif args.command == "import":
            result = import_rounds(run, pace=args.pace, unanswered_again=args.unanswered_again)
        elif args.command == "copy-hints":
            result = copy_hints(run, _resolve(args.source))
        elif args.command == "pilot-report":
            result = pilot_report(run)
            print(json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True))
            return 0 if result["verdict"] == "PASS" else 1
        else:
            result = status(run)
    except (HandoffStepError, OH.HandoffError, Q.AuditError, H.HarvestError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
