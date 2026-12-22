"""Lane WB's write: a run's teaser outcomes as journalled mechanical lanes, in steps of 100 sites.

The cards are decided by `scripts/remediation/teaser/run.py` (writer, independent checker, up to two
rewrites, then the independent web verification of every accepted card with one rewrite after a
failed one; `OUTCOMES.jsonl`). This module plans their write and nothing else: only a VERIFIED card
is written (an accepted outcome without that verification is listed `not-verified`), and a site the
run cleared - `contradicted-after-verify` included - loses its card; `mechanical/apply.py` renders,
rehearses, probes, applies and reads back every statement, as for every other mechanical lane.
Contract and runbook: `docs/procedures/CARD_DESCRIPTIONS.md`.

## Why a mechanical lane and not `write_gate4.py --group P5`

The P5 writer is built around the Phase-4 plan: it writes the card of a site whose `PLAN4.jsonl`
assembly carries one, pins the card to `_description_provenance.card` (an extractive card: sentence
items and drops), refuses every site outside `SCOPE4`, and its code lives in `phase4/`, whose
package hash the Phase-4 mass runs check before every batch (lane WA runs there). A teaser card has
no items, comes from a lane-WB run, covers every curated site, and needs a provenance of its own
(`pipeline.utils.card_provenance`). Generalising P5 would change a writer mid-flight; a mechanical
lane already offers the whole write discipline - plan-pinned statements, the rollback rendered
before the apply, rehearsal, guard probes, conditional writes through `apply_remediation_change()`,
the read-back - and needs only the one extension this lane brings: a column that may be **cleared**
(`lane.Column.clears`), for the card of a site that gets none.

## Two lanes per step

`card_stats.card_description` and `unified_sites.raw_data` are two tables; a lane writes one. Each
step of at most 100 sites is therefore two lanes, written in this order:

1. **`teaser-prov-sNNN`** (`unified_sites.raw_data`): the site's `_card_provenance` (the checked
   card's hash, the description's hash, the checker's verdict and claims, the verifier and its
   VERIFIED verdict, the web facts a rewrite's claims cite), and
   `_description_provenance.card` set to `null` where a Phase-5 extractive card key is left - the
   card it names is being replaced, and acceptance D4 would otherwise fail. For a cleared card the
   row removes a teaser provenance and nulls that key, and is planned only when there is one to
   remove. Premise (guard 5): the sha256 of the description, as the outcome's `desc_sha256` names
   it - a description changed after the check refuses the write.
2. **`teaser-card-sNNN`** (`card_stats.card_description`): the new card, or `NULL`. Premise: the
   teaser provenance's card hash and description hash and the description's live hash
   (`text|desc|desc`), so the card is written only onto the provenance step 1 wrote and while the
   description is the one checked; a clear's premise is `||<desc>`, no teaser provenance left.

Between the two applies the old card is live and marked by nothing (its Phase-5 key is nulled, and
the teaser provenance hashes the new card): a window of minutes in which the site claims less, never
more. Undo runs the other way: the card lane's `ROLLBACK.sql` first, then the provenance lane's.

## Files and gates

`output/remediation/mechanical_teaser/`: `STEPS.jsonl` (every planned step, its run and sites),
`sNNN/PLAN.md`, `sNNN/SKIPPED.jsonl`, `sNNN/export.jsonl` (the read-only production read the step
was planned from), `sNNN/prov/` and `sNNN/card/` (each lane's `PLAN.jsonl`, `ROLLBACK.sql`, and after
`apply.py --emit` its `APPLY.sql`), `ACCEPTED/step-NNN.json` and `REVERTED/step-NNN.json`. A step is
**closed** by either record. A site a step listed `judge-not-clean` is planned again once a later
`judge-import` of its run made the verdict clean (a page that had refused the machine answered),
unless a later step wrote the site meanwhile (`recovered`).
`plan --step N` refuses while step N-1 is not closed; `accept --step N`
re-reads production (read-only) and records the acceptance only at 0 deviations, and never for a
step closed as undone. A step that was undone (its `ROLLBACK.sql` files run) - after its acceptance
or before it - or planned and never applied, is closed by `close-reverted --step N` on production's
proof that none of its writes stands (every planned cell holds its value from before the step, every
write it had is reversed by its inverse). Its `REVERTED` record stands beside an acceptance the step
had (which it copies as `superseded_acceptance`), and a later step plans its sites again.
A card write is database-only: the database is the one copy of a card text (D25), no file follows.

## Contract shorts-v1 and the Claude re-check

A run of contract shorts-v1 (`teaser/shorts_v1.py`) accepts nameless Shorts cards with a version-3
provenance (`pipeline.utils.card_provenance`, owner decisions D1-D6 of 2026-10-08). Three things differ
here:

* a site whose chain failed, or whose writer declined its thin description, **keeps its card** (D5):
  its outcome is `kept` and the planner lists it (`KEPT`) with no clear and no `card-clear-*` row. A
  card a re-check run confirmed (`confirmed`, owner decision D10) stands the same way (`CONFIRMED`).
  A card a re-check run cleared is a plain clear, `card-clear-recheck-<reason>`;
* a version-3 provenance names its models, and its `ai_system` must be the string derived from them
  (`model4.ai_system_for`): `new_raw_data` refuses any other, since `pipeline/` holds the shape and
  this module the strings;
* a card is nameless **against the live name**: owner decisions D13 and D23 can rename a site or add
  aliases after a card was written, so the planner runs the name rule again (`shorts_v1.name_problems`,
  the live name, its aliases and its country) and lists a card that gives its site away as
  `name-changed`.

    M=scripts/remediation/mechanical
    $M/teaser.py plan --run <run> --step N      (read-only; the next <=100 sites of the run;
                                                 <run> is the run's directory or its bare name)
    $M/apply.py --lane teaser-prov-sNNN --emit | --rehearse | --probe-guards | --apply | --verify
    $M/apply.py --lane teaser-card-sNNN --emit | --rehearse | --probe-guards | --apply | --verify
    $M/apply.py --lane teaser-card-sNNN --rehearse-rollback ; then teaser-prov-sNNN
    $M/teaser.py accept --step N                (read-only; ACCEPT_EXIT=0 at 0 deviations)
    $M/teaser.py close-reverted --step N        (read-only; after an undo: its sites are planned again)
    $M/teaser.py stale                          (read-only; teaser cards whose description moved)

## The D50 clear (orchestrator decision O17, 2026-11-10)

"The six cards [of the retired D50 sites] are cleared the D47 way, so the un-retire needs no new
card." The D47 way is an owner run: a run directory whose `OUTCOMES.jsonl` holds one `cleared`
outcome per card, each naming the card it clears (`seeded_card_sha256`, and the run that wrote it
where a teaser provenance names one), planned and written as a step like every other clear.
`d50-clear --run d50-card-clear-<wave>` builds that run from one read-only production read of
`lane.D50_DISPUTED_SITES`. Its outcomes carry the reason `D50_CLEAR_REASON`, the one reason a
**retired** site is planned for, and only on those six sites: every other outcome of a retired
site stays listed `retired`, and no card run asks a retired site (`teaser/run.py classify`,
`seed_reason`). The un-retire (`scope_unretire.py`) shows a D50 site that holds no card text.

    $M/teaser.py d50-clear --run d50-card-clear-<wave>   (read-only; writes the run's OUTCOMES.jsonl)
    $M/teaser.py plan --run d50-card-clear-<wave> --step N   and the step's commands above
"""

from __future__ import annotations

import argparse
import functools
import json
import re
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve()
REPO = _HERE.parents[3]
for _root in (str(REPO), str(REPO / "scripts" / "remediation")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from phase3.run import read_jsonl  # noqa: E402 - the strict JSON-lines reader (no line skipped)
from phase4 import (
    model4 as M,  # noqa: E402 - AI_SYSTEMS: the disclosures a write may carry; the correction pairs (CORRECTIONS)
)
from phase4 import write4 as W4  # noqa: E402 - the exit line
from prod_write import send  # noqa: E402
from teaser import shorts_v1 as SV  # noqa: E402 - the name rule, run again against the live name

from mechanical import card_disclosure_list as CORRECTED  # noqa: E402 - the 185 sites' pinned ids
from mechanical.citations import canonical, premise_of, reprint  # noqa: E402
from mechanical.lane import (  # noqa: E402
    CARD_STATS,
    D50_DISPUTED_SITES,
    LOCK_TIMEOUT,
    ORPHAN_CITATIONS,
    PROVENANCE_HASH_DIFFERS,
    STATEMENT_TIMEOUT,
    TEASER_LANE,
    UNIFIED_SITES,
    Column,
    Lane,
    Residual,
    journal_readback,
    sql_literal,
)
from mechanical.plan import (  # noqa: E402
    JournalLink,
    Plan,
    PlanError,
    Verdict,
    journal_break,
    parse_tagged_export,
    sql_ids,
    tagged_export_script,
    write_plan_jsonl,
    write_rollback_sql,
    write_skipped_jsonl,
)
from pipeline.utils import card_provenance as CP  # noqa: E402

ROOT_NAME = "mechanical_teaser"
ROOT = REPO / "output" / "remediation" / ROOT_NAME
#: `teaser/run.py`'s RUNS, ACCEPTED and CLEARED: the outcomes this module reads are that CLI's
#: (a test pins the spellings; this module does not import the `teaser` package, whose name its own
#: file shares when it runs as a script).
RUNS = REPO / "output" / "remediation" / "teaser" / "runs"
MAX_SITES = 100
PROV, CARD = "prov", "card"
DESCRIPTION_PROVENANCE_KEY = "_description_provenance"
RETIRED = "retired"
ACCEPTED, CLEARED = "accepted", "cleared"
#: The two closing records of a step (directories under the root): written as planned (`accept`),
#: or undone (`close-reverted`) - after an acceptance, beside it, or instead of one.
ACCEPTED_DIR, REVERTED_DIR = "ACCEPTED", "REVERTED"

#: Guard 5 of the provenance lane: the description's sha256, as Postgres computes it - the
#: orphan-citations lane's premise, the same text (`citations.premise_of` is its Python half).
PROV_PREMISE_SQL = ORPHAN_CITATIONS.premise_sql
#: Guard 5 of the card lane: the teaser provenance's card and description hashes, and the live
#: description's hash.
CARD_PREMISE_SQL = (
    "coalesce(u.raw_data -> '_card_provenance' ->> 'text_sha256', '') || '|' || "
    "coalesce(u.raw_data -> '_card_provenance' ->> 'desc_sha256', '') || '|' || "
    f"{PROV_PREMISE_SQL}"
)
#: The teaser provenances that do not describe their site's live card, or whose description moved.
_TEASER_NOT_LIVE = (
    "raw_data ? '_card_provenance' AND NOT EXISTS (SELECT 1 FROM card_stats cs WHERE cs.site_id = "
    "unified_sites.id AND encode(sha256(convert_to(cs.card_description, 'UTF8')), 'hex') = "
    "unified_sites.raw_data -> '_card_provenance' ->> 'text_sha256')"
)
_TEASER_STALE = (
    "raw_data ? '_card_provenance' AND encode(sha256(convert_to(coalesce(description, ''), "
    "'UTF8')), 'hex') IS DISTINCT FROM raw_data -> '_card_provenance' ->> 'desc_sha256'"
)
_RESIDUAL = Residual(
    "curated sites whose teaser provenance does not hash their live card", _TEASER_NOT_LIVE
)
#: D4's card half: a Phase-5 card key that does not hash the live card.
_P5_KEY_NOT_LIVE = (
    "jsonb_typeof(raw_data -> '_description_provenance' -> 'card') = 'object' AND NOT EXISTS "
    "(SELECT 1 FROM card_stats cs WHERE cs.site_id = unified_sites.id AND "
    "encode(sha256(convert_to(cs.card_description, 'UTF8')), 'hex') = "
    "unified_sites.raw_data -> '_description_provenance' -> 'card' ->> 'text_sha256')"
)
_CURATED = "FROM unified_sites WHERE source_id = 'ancient_nerds' AND "


# ------------------------------------------------------------------------------ the correction
#: Lane WB's disclosure correction (`mechanical/card_disclosure.py`, owner decision 2026-10-01): 185
#: live cards were written by a Sonnet 5.5 rewrite agent while their provenance names Opus only
#: (`M.AI_SYSTEM_OPUS`). It rewrites exactly one key of exactly those sites' `raw_data` -
#: `_card_provenance.ai_system`, to `M.AI_SYSTEM_CLAUDE` (the disclosure of that day, not the alias
#: `M.AI_SYSTEM` a new write carries) - under the stamps `wb-card-disclosure-sNNN`, and this
#: module's acceptance reads a step's provenance cell as that lane left it, by that name and for
#: that one key only (`corrected_cell`): a later lane that moved anything else is a deviation.
CORRECTION_STAMP_PREFIX = "wb-card-disclosure-s"
CORRECTION_STAMP = re.compile(r"^wb-card-disclosure-s\d{3}\Z")
#: The exact-disclosure correction (`mechanical/card_disclosure_exact.py`, owner decision D56 of
#: 2026-10-24): the version-3 cards whose models are all Opus while their provenance names Opus and
#: Sonnet (`M.AI_SYSTEM_CLAUDE`) get the Opus-only string `M.AI_SYSTEM_CLAUDE_OPUS` - the same one
#: key, under the stamps `wb-card-exact-sNNN`, read by the acceptance the same way.
EXACT_STAMP_PREFIX = "wb-card-exact-s"
EXACT_STAMP = re.compile(r"^wb-card-exact-s\d{3}\Z")
ROLLBACK_SUFFIX = "-rollback"


@dataclass(frozen=True)
class Correction:
    """A disclosure correction lane: its stamps, and the one value of `_card_provenance.ai_system`
    it replaces with the other. Pinned to strings in production, never to an alias."""

    stamp: re.Pattern[str]
    prefix: str
    old: str
    new: str


DISCLOSURE_CORRECTION = Correction(
    CORRECTION_STAMP, CORRECTION_STAMP_PREFIX, M.AI_SYSTEM_OPUS, M.AI_SYSTEM_CLAUDE
)
EXACT_CORRECTION = Correction(
    EXACT_STAMP, EXACT_STAMP_PREFIX, M.AI_SYSTEM_CLAUDE, M.AI_SYSTEM_CLAUDE_OPUS
)
#: The later lanes an acceptance of this module reads by name, for the one key only.
CORRECTIONS = (DISCLOSURE_CORRECTION, EXACT_CORRECTION)


def correction_of(stamp: str) -> Correction | None:
    """The correction lane whose own stamp `stamp` is (its reversals are not), else `None`."""
    return next((c for c in CORRECTIONS if c.stamp.match(stamp)), None)


def names_disclosure(raw: Mapping[str, Any] | None, value: str) -> bool:
    """Whether `raw` carries a teaser provenance whose `ai_system` is `value`."""
    teaser = None if raw is None else raw.get(CP.CARD_PROVENANCE_KEY)
    return isinstance(teaser, dict) and teaser.get("ai_system") == value


def rewrite_disclosure(raw: Mapping[str, Any], correction: Correction) -> dict[str, Any]:
    """`raw` with `_card_provenance.ai_system` set to the correction's new value and nothing else
    changed; the value it replaces must be the correction's old one (the old-value rule)."""
    if not names_disclosure(raw, correction.old):
        raise PlanError(f"{CP.CARD_PROVENANCE_KEY}.ai_system is not {correction.old!r}")
    return {
        **raw,
        CP.CARD_PROVENANCE_KEY: {**raw[CP.CARD_PROVENANCE_KEY], "ai_system": correction.new},
    }


def moves_disclosure_key(old: str | None, new: str | None, correction: Correction) -> bool:
    """Whether `old` -> `new` (two `raw_data` texts) is exactly `correction`: the provenance names
    its old value before and, with that one key set to its new value, every other key at every
    depth as it was, after."""
    if old is None or new is None:
        return False
    before = json.loads(old)
    # canonical text, not dict equality: Python reads 1 == True == 1.0, the journal does not
    return names_disclosure(before, correction.old) and canonical(
        reprint(rewrite_disclosure(before, correction))
    ) == canonical(new)


def names_opus_only(raw: Mapping[str, Any] | None) -> bool:
    """Whether `raw` carries a teaser provenance that names `M.AI_SYSTEM_OPUS` - the one value the
    correction lane of 2026-10-01 replaces."""
    return names_disclosure(raw, DISCLOSURE_CORRECTION.old)


def correct_disclosure(raw: Mapping[str, Any]) -> dict[str, Any]:
    """`raw` with `_card_provenance.ai_system` set to `M.AI_SYSTEM_CLAUDE` and nothing else changed;
    the value it replaces must be `M.AI_SYSTEM_OPUS`, the two strings the correction lane owns (it
    wrote 185 provenances with that pair on 2026-10-01; `M.AI_SYSTEM` moved on 2026-10-03 and names
    the disclosure of a new write)."""
    return rewrite_disclosure(raw, DISCLOSURE_CORRECTION)


def moves_one_key(old: str | None, new: str | None) -> bool:
    """Whether `old` -> `new` (two `raw_data` texts) is exactly the disclosure correction of
    2026-10-01 (`moves_disclosure_key`)."""
    return moves_disclosure_key(old, new, DISCLOSURE_CORRECTION)


def corrected_cell(
    site_id: str, planned_raw: str | None, journal: Sequence[Mapping[str, Any]]
) -> str | None:
    """The `raw_data` a site holds after a disclosure correction lane (`CORRECTIONS`) wrote it, as a
    step's acceptance may expect it - or `None` when no such write stands.

    Only a correction lane's own stamp counts, and only its rows that start from exactly the
    raw_data this step planned: a site carries the correction of an earlier step's cell too (High
    Peak, Devon and Huerfano Butte hold a 2026-10-01 `wb-card-disclosure-s001` row of the version-2
    card of teaser step 17 and 14 under step 37's version-3 one), and that row is not this step's.
    Of those, one standing write: a transition to exactly the planned value with the one key
    corrected by that lane's pair (`rewrite_disclosure`), written once and not reversed; any other
    later value of the cell stays what it is - a deviation of the step."""
    if planned_raw is None:
        return None
    start = canonical(planned_raw)
    writes = [
        (j, correction)
        for j in journal
        if j["row_pk"] == site_id
        and j["column_name"] == "raw_data"
        and (correction := correction_of(j["run_stamp"])) is not None
        and canonical(j["old_value"]) == start
    ]
    undone = {
        j["run_stamp"]
        for j in journal
        if j["row_pk"] == site_id and j["run_stamp"].endswith(ROLLBACK_SUFFIX)
    }
    standing = [(j, c) for j, c in writes if j["run_stamp"] + ROLLBACK_SUFFIX not in undone]
    if len(standing) != 1:
        return None
    ((entry, correction),) = standing
    planned = json.loads(planned_raw)
    if not names_disclosure(planned, correction.old):
        return None
    wanted = canonical(reprint(rewrite_disclosure(planned, correction)))
    if canonical(entry["new_value"]) != wanted:
        return None
    return wanted


# ------------------------------------------------------------------------------ the lanes
def step_name(step: int) -> str:
    if not 1 <= step <= 999:
        raise ValueError(f"step {step} is not 1-999")
    return f"s{step:03d}"


def teaser_lane(kind: str, step: int) -> Lane:
    """The lane of one kind (`prov` or `card`) of one step: its own stamp, key prefix and directory."""
    name = f"teaser-{kind}-{step_name(step)}"
    common: dict[str, Any] = {
        "name": name,
        "key_prefix": name,
        "run_stamp": f"wb-{name}",
        "confidence": "opus-checked",
        "out_dir_name": f"{ROOT_NAME}/{step_name(step)}/{kind}",
        "post_commit_residual": _RESIDUAL,
        "rehearsal_residual": _RESIDUAL,
        "lock_timeout": LOCK_TIMEOUT,
        "statement_timeout": STATEMENT_TIMEOUT,
    }
    if kind == PROV:
        return Lane(
            **common,
            test_id="WB/card-provenance",
            label="teaser card provenance",
            plan_table="_teaser_prov_plan",
            premise_sql=PROV_PREMISE_SQL,
            target=UNIFIED_SITES,
            cells=(Column("raw_data", "jsonb", fills_null=True),),
        )
    if kind == CARD:
        return Lane(
            **common,
            test_id="WB/teaser-card",
            label="teaser card",
            plan_table="_teaser_card_plan",
            premise_sql=CARD_PREMISE_SQL,
            target=CARD_STATS,
            cells=(
                Column(
                    "card_description",
                    "character varying",
                    max_chars=W4.CARD_MAX_CHARS,
                    fills_null=True,
                    clears=True,
                ),
            ),
        )
    raise ValueError(f"{kind!r} is not a lane-WB lane kind ({PROV}, {CARD})")


def lane_of(name: str) -> Lane:
    """`teaser-prov-s001` / `teaser-card-s001` -> the lane; `KeyError` for any other name."""
    match = TEASER_LANE.match(name)
    if match is None:
        raise KeyError(name)
    return teaser_lane(match.group(1), int(match.group(2)))


@functools.cache
def teaser_readback(lane: Lane) -> str:
    """The read-only verification of one lane-WB lane, before and after its write."""
    return journal_readback(
        lane,
        [
            (
                "curated sites carrying a teaser provenance",
                _CURATED + "raw_data ? '_card_provenance'",
            ),
            (_RESIDUAL.metric, _CURATED + _TEASER_NOT_LIVE),
            (
                "curated sites whose teaser card is stale (description moved)",
                _CURATED + _TEASER_STALE,
            ),
            (
                "curated sites whose Phase-5 card key does not hash the live card",
                _CURATED + _P5_KEY_NOT_LIVE,
            ),
            (
                "curated rows whose description is not the one its provenance hashes",
                _CURATED + PROVENANCE_HASH_DIFFERS,
            ),
            (
                "curated sites with a card",
                "FROM card_stats cs JOIN unified_sites u ON u.id = cs.site_id WHERE "
                "u.source_id = 'ancient_nerds' AND cs.card_description IS NOT NULL",
            ),
        ],
    )


# ------------------------------------------------------------------------------ the read
def site_sql(site_ids: Iterable[str]) -> str:
    return (
        "SELECT u.id::text AS site_id, u.name, u.country, u.description, u.scope_status, "
        "u.raw_data::text AS raw_data, (c.site_id IS NOT NULL) AS has_card_row, "
        "c.card_description AS card, "
        "coalesce((SELECT json_agg(n.name ORDER BY n.name) FROM unified_site_names n "
        "WHERE n.site_id = u.id), '[]'::json) AS alt_names "
        "FROM unified_sites u LEFT JOIN card_stats c ON "
        f"c.site_id = u.id WHERE u.source_id = 'ancient_nerds' AND u.id::text IN "
        f"({sql_ids(site_ids)}) ORDER BY u.id"
    )


def journal_sql(site_ids: Iterable[str]) -> str:
    """Every journal row of the two cells this lane writes, for these sites."""
    return (
        "SELECT l.id, l.row_pk, l.table_name, l.column_name, l.run_stamp, "
        "coalesce(l.test_id, '') AS test_id, l.old_value, l.new_value FROM remediation_change_log l "
        "WHERE ((l.table_name = 'unified_sites' AND l.column_name = 'raw_data') OR "
        "(l.table_name = 'card_stats' AND l.column_name = 'card_description')) "
        f"AND l.row_pk IN ({sql_ids(site_ids)}) ORDER BY l.id"
    )


def export_script(site_ids: Sequence[str]) -> str:
    return tagged_export_script([("site", site_sql(site_ids)), ("journal", journal_sql(site_ids))])


def read_production(script: str) -> str:
    """Send a read-only export to production and return its output as it came."""
    proc = send(script, rows=True, timeout=900)
    if proc.returncode != 0:
        raise PlanError(f"the read-only export failed (psql exit {proc.returncode}): {proc.stderr}")
    return proc.stdout


@dataclass(frozen=True)
class Live:
    """One site as the step's export read it."""

    site_id: str
    name: str
    description: str | None
    scope_status: str | None
    raw_data: str | None
    has_card_row: bool
    card: str | None
    #: The site's country and every name the catalogue stores for it, read with the site: the
    #: version-3 name rule is run against them (`classify`).
    country: str = ""
    alt_names: tuple[str, ...] = ()


def _live(r: Mapping[str, Any]) -> Live:
    return Live(
        site_id=str(r["site_id"]),
        name=str(r["name"]),
        description=r["description"],
        scope_status=r["scope_status"],
        raw_data=r["raw_data"],
        has_card_row=bool(r["has_card_row"]),
        card=r["card"],
        country=r["country"] or "",
        alt_names=tuple(r["alt_names"]),
    )


def parse_export(text: str) -> tuple[dict[str, Live], dict[tuple[str, str], list[JournalLink]]]:
    rows, _at = parse_tagged_export(text, ("site", "journal"))
    live = {str(r["site_id"]): _live(r) for r in rows["site"]}
    journal: dict[tuple[str, str], list[JournalLink]] = {}
    for r in sorted(rows["journal"], key=lambda r: int(r["id"])):
        journal.setdefault((str(r["row_pk"]), str(r["column_name"])), []).append(
            JournalLink(int(r["id"]), r["run_stamp"], r["test_id"], r["old_value"], r["new_value"])
        )
    return live, journal


# ------------------------------------------------------------------------------ the decision
NOT_VERIFIED = "not-verified"
STALE_DESCRIPTION = "stale-description"
SITE_RETIRED = "retired"
NO_CARD_ROW = "no-card-row"
NOT_CURATED = "not-a-curated-site"
RAW_DATA_NOT_OBJECT = "raw-data-not-an-object"
NOT_REPRINTED = "raw-data-not-reprinted"
NOTHING_TO_CHANGE = "nothing-to-change"
DISCLOSURE_CORRECTED = "disclosure-corrected-since"
#: An outcome that writes nothing: the site keeps its card (owner decision D5, contract shorts-v1) or
#: a re-check run confirmed the card (owner decision D10). The spellings are `teaser/run.py`'s `KEPT`
#: and `CONFIRMED` (a test pins them).
KEPT = "kept"
CONFIRMED = "confirmed"
#: A version-3 card gives its site away against the live name, aliases or country.
NAME_CHANGED = "name-changed"
#: Owner decision D53 (2026-10-19): the pilot judge (Opus xhigh) judges every accepted version-3 card
#: as the last gate before the write; a card with a claim it did not prove SUPPORTED is not written.
#: Since D165 (2026-12-22) it may read a sample of the run's cards instead (`_read_judged`).
JUDGE_NOT_CLEAN = "judge-not-clean"
#: A re-check clear (contract recheck-v1) judged another card than the one the site holds now: a
#: newer card was written through the journal after the run seeded the live one. The spelling is
#: `teaser/run.py`'s `CARD_CHANGED` (a test pins it).
CARD_CHANGED = "card-changed"
#: Owner decision D81 with orchestrator decision O7 (2026-11-05): an accepted card whose run found a
#: contradicted sentence in the very description it was checked against (`DESCRIPTION_DEFECTS.jsonl`,
#: same `desc_sha256`) is held: the description is repaired through lane WC (D25b) first, and the
#: card is written afresh by a new run on the repaired text. A defect on another description (one
#: repaired since) holds nothing.
DESCRIPTION_DEFECT_HELD = "description-defect-held"
#: Orchestrator decision O17 (2026-11-10, under owner decisions D50 and D21): the cards of the six
#: retired D50 sites are cleared the D47 way. The reason of such a clear's outcome
#: (`d50_clear_outcomes`), and the one reason a retired site is planned for (`classify`).
D50_CLEAR_REASON = "owner-o17-d50-disputed"
D50_CLEAR_FINDING = (
    "orchestrator decision O17 (2026-11-10) under owner decisions D50 and D21: no card asserts the "
    "claim of a disputed site - the card of a D50 site is cleared the D47 way, and the site is "
    "shown again without a card"
)
#: The run such a clear lives in, directly under `RUNS`: `d50-card-clear-<wave>`.
D50_CLEAR_RUN = re.compile(r"^d50-card-clear-\d{4}-\d{2}-\d{2}[a-z]?\Z")
REFUSAL_MEANING = {
    KEPT: "the site keeps its card: its chain failed, its writer declined its thin description or a "
    "truth check did not prove it wrong (owner decision D5) - nothing is written, nothing is cleared",
    CONFIRMED: "a re-check run confirmed the live card: it stands (owner decision D10)",
    CARD_CHANGED: "a re-check clear judged another card than the live one (a newer card was "
    "written after the run seeded it): the live card is not cleared on the old verdict",
    JUDGE_NOT_CLEAN: "the run's web judge found a claim of the card CONTRADICTED, DISPUTED or "
    "unproven (owner decision D53): never written - the site keeps its card (D5)",
    DESCRIPTION_DEFECT_HELD: "the run found a contradicted sentence in the description this card "
    "was checked against (owner decisions D81, O7): held until lane WC repairs the description, "
    "then a new run writes the card - the site keeps its card meanwhile",
    NAME_CHANGED: "the card gives its site away against the live name, aliases or country (a name "
    "changed or an alias was added since it was written): write the card again",
    NOT_VERIFIED: "the accepted card carries no VERIFIED web verification (an outcome written "
    "before the verify stage existed): never written - ask the site again in a new run",
    STALE_DESCRIPTION: "the description changed after the card was checked: run lane WB again",
    SITE_RETIRED: "the site was retired after the run: its card is never drawn",
    NO_CARD_ROW: "no card_stats row to write the card into",
    NOT_CURATED: "the site is no longer a curated site",
    RAW_DATA_NOT_OBJECT: "raw_data is JSON but not an object",
    NOT_REPRINTED: "raw_data is not printed the way this planner prints JSON",
    "journal-chain-broken": "a cell's journal is not continuous",
    "journal-disagrees": "a cell's journal does not end at the live value",
    NOTHING_TO_CHANGE: "the site already holds exactly this card and provenance",
    DISCLOSURE_CORRECTED: "the outcome names the Opus-only disclosure of a card a Sonnet agent "
    "wrote (lane WB's disclosure correction, CARD_DESCRIPTIONS.md 5.9): writing it again would "
    "undo the correction - rebuild the outcome with the current ai_system first",
}


def new_raw_data(
    raw: Mapping[str, Any] | None, outcome: Mapping[str, Any]
) -> dict[str, Any] | None:
    """The raw_data a step writes: the teaser provenance set (accepted) or removed (cleared), and a
    Phase-5 card key of the description provenance set to null; every other key as it was. A NULL
    raw_data stays NULL unless a provenance is written into it."""
    if raw is None and outcome["status"] != ACCEPTED:
        return None
    out = {key: value for key, value in (raw or {}).items() if key != CP.CARD_PROVENANCE_KEY}
    described = out.get(DESCRIPTION_PROVENANCE_KEY)
    if isinstance(described, dict) and described.get("card") is not None:
        out[DESCRIPTION_PROVENANCE_KEY] = {**described, "card": None}
    if outcome["status"] == ACCEPTED:
        provenance = CP.validate(outcome["provenance"])
        # `pipeline/` cannot import this lane's model strings, so its validator holds the shape
        # only; the strings a card provenance may disclose are held here, at the one place a
        # teaser provenance enters a write.
        if provenance["ai_system"] not in M.AI_SYSTEMS:
            raise ValueError(
                f"{CP.CARD_PROVENANCE_KEY}: ai_system {provenance['ai_system']!r} is not one of "
                f"{sorted(M.AI_SYSTEMS)!r}"
            )
        if provenance["v"] == CP.VERSION_3:
            derived = M.ai_system_for(m for m in provenance["models"].values() if m is not None)
            if provenance["ai_system"] != derived:
                raise ValueError(
                    f"{CP.CARD_PROVENANCE_KEY}: ai_system {provenance['ai_system']!r} is not the "
                    f"one derived from its models, {derived!r}"
                )
        out[CP.CARD_PROVENANCE_KEY] = provenance
    return out


def card_premise(raw: Mapping[str, Any] | None, description: str | None) -> str:
    """`CARD_PREMISE_SQL` in Python, over the raw_data the provenance lane leaves behind."""
    teaser = None if raw is None else raw.get(CP.CARD_PROVENANCE_KEY)
    text, desc = ("", "") if teaser is None else (teaser["text_sha256"], teaser["desc_sha256"])
    return f"{text}|{desc}|{premise_of(description)}"


def _refused(site_id: str, name: str, reason: str, note: str) -> Verdict:
    return Verdict(
        site_id=site_id,
        site_name=name,
        ok=False,
        old_value=None,
        new_value=None,
        rule="",
        reason=reason,
        note=note,
        phase3=False,
        finding_test_id="WB/teaser-card",
    )


def _evidence(outcome: Mapping[str, Any], run: str) -> tuple[dict[str, Any], ...]:
    source = f"output/remediation/teaser/runs/{run}/OUTCOMES.jsonl"
    if outcome["status"] == ACCEPTED:
        check = outcome["provenance"]["check"]
        verify = outcome["provenance"]["verify"]
        claims = "; ".join(f"{c['claim']} [{', '.join(c['support'])}]" for c in check["claims"])
        final = outcome["verifications"][-1]
        judged = "; ".join(
            f"{c['claim']} [{c['verdict']}{'' if c['proven'] else ', no proving quote'}: "
            f"{c['url']}]"
            for c in final["claims"]
        )
        return (
            {
                "source": f"lane WB run {run}: writer {outcome['writer']['answered_by']}",
                "url": source,
                "quote": outcome["card"],
            },
            {
                "source": f"lane WB run {run}: checker {check['by']} ({check['stage']}), PASS",
                "url": source,
                "quote": claims,
            },
            {
                "source": f"lane WB run {run}: verifier {verify['by']} ({verify['stage']}), "
                f"{verify['verdict']}",
                "url": source,
                "quote": judged,
            },
            *(
                {"source": f"web fact {fact['id']}", "url": fact["url"], "quote": fact["quote"]}
                for fact in outcome["provenance"]["web_facts"]
            ),
        )
    reasons = "; ".join(r for f in outcome["findings"] for r in f["reasons"]) or outcome["reason"]
    return ({"source": f"lane WB run {run}: {outcome['reason']}", "url": source, "quote": reasons},)


def judge_problem(
    outcome: Mapping[str, Any], judged: Mapping[str, Mapping[str, Any]] | None
) -> str | None:
    """Owner decision D53: why an accepted version-3 card may not be written on its run's judge
    (`JUDGE.jsonl`, `teaser/run.py judge-import`), or `None` when every claim the judge listed is
    SUPPORTED with a quote the machine found. A card the judge never saw is no refusal but a plan
    error: the judge round of the run is missing."""
    row = None if judged is None else judged.get(outcome["site_id"])
    if row is None:
        raise PlanError(
            f"{outcome['site_id']}: an accepted version-3 card without a judge verdict - owner "
            "decision D53 has the judge judge every card: `run.py judge-export`, the answers, "
            "`judge-import`, then plan"
        )
    if row["card"] != outcome["card"]:
        raise PlanError(f"{outcome['site_id']}: the judge judged another card than the outcome's")
    failed = [c for c in row["claims"] if not (c["proven"] and c["verdict"] == "SUPPORTED")]
    if not failed:
        return None
    return "; ".join(
        f"{c['claim']} [{c['verdict']}{'' if c['proven'] else ', no proving quote'}]"
        for c in failed
    )


def classify(
    outcome: Mapping[str, Any],
    live: Live | None,
    journal: Mapping[tuple[str, str], Sequence[JournalLink]],
    run: str,
    judged: Mapping[str, Mapping[str, Any]] | None = None,
    defects: Mapping[str, frozenset[str]] | None = None,
) -> tuple[Verdict | None, Verdict | None] | Verdict:
    """One site's two cells - (provenance, card), either `None` when it needs no change - or the
    refusal that lists it. `judged` is the run's judge verdicts by site (`JUDGE.jsonl`), which an
    accepted version-3 card needs (owner decision D53); `defects` is the run's contradicted
    description sentences, by site the `desc_sha256` values they were found in
    (`DESCRIPTION_DEFECTS.jsonl`, owner decisions D81/O7)."""
    site_id, name = outcome["site_id"], outcome["name"]
    if outcome["status"] in (KEPT, CONFIRMED):
        return _refused(site_id, name, outcome["status"], REFUSAL_MEANING[outcome["status"]])
    # only a VERIFIED card is written; an OUTCOMES.jsonl from before the verify stage has no key
    if outcome["status"] == ACCEPTED and outcome.get("verification") != CP.VERIFIED:
        return _refused(site_id, name, NOT_VERIFIED, "no VERIFIED web verification")
    if outcome["status"] == ACCEPTED and outcome["desc_sha256"] in (defects or {}).get(
        site_id, frozenset()
    ):
        return _refused(site_id, name, DESCRIPTION_DEFECT_HELD, "DESCRIPTION_DEFECTS names it")
    shorts_card = outcome["status"] == ACCEPTED and outcome["provenance"]["v"] == CP.VERSION_3
    judge_failed = judge_problem(outcome, judged) if shorts_card else None
    if judge_failed is not None:
        return _refused(site_id, name, JUDGE_NOT_CLEAN, judge_failed)
    if (
        outcome["status"] == ACCEPTED
        and site_id in CORRECTED.SITE_IDS
        and outcome["provenance"]["ai_system"] == M.AI_SYSTEM_OPUS
    ):
        return _refused(site_id, name, DISCLOSURE_CORRECTED, "the outcome names the Opus-only text")
    d50_clear = outcome["status"] == CLEARED and outcome["reason"] == D50_CLEAR_REASON
    if d50_clear and (site_id not in D50_DISPUTED_SITES or "seeded_card_sha256" not in outcome):
        raise PlanError(
            f"{site_id}: {D50_CLEAR_REASON} clears the card of a D50 site and names the card it "
            "clears (`teaser.py d50-clear` writes such an outcome) - this one does not"
        )
    if live is None:
        return _refused(site_id, name, NOT_CURATED, "the export did not return the site")
    if live.scope_status == RETIRED and not d50_clear:
        return _refused(site_id, name, SITE_RETIRED, "retired since the run")
    if not live.has_card_row:
        return _refused(site_id, name, NO_CARD_ROW, "no card_stats row")
    if premise_of(live.description) != outcome["desc_sha256"]:
        return _refused(
            site_id, name, STALE_DESCRIPTION, "the live description is not the one checked"
        )
    if outcome["status"] == ACCEPTED and outcome["provenance"]["v"] == CP.VERSION_3:
        if not live.country:
            raise PlanError(f"{site_id}: the export carries no country for the name rule")
        leaks = SV.name_problems(outcome["card"], live.name, live.alt_names, live.country)
        if leaks:
            return _refused(site_id, name, NAME_CHANGED, "; ".join(leaks))
    raw = None if live.raw_data is None else json.loads(live.raw_data)
    if raw is not None and not isinstance(raw, dict):
        return _refused(site_id, name, RAW_DATA_NOT_OBJECT, f"raw_data is a {type(raw).__name__}")
    if live.raw_data is not None and reprint(raw) != live.raw_data:
        return _refused(site_id, name, NOT_REPRINTED, "the journal would record another spelling")
    # a re-check outcome names the card it judged and the run that wrote it
    if "seeded_card_sha256" in outcome:
        if live.card is None or CP.text_sha256(live.card) != outcome["seeded_card_sha256"]:
            return _refused(site_id, name, CARD_CHANGED, "the live card is not the one re-checked")
        if outcome["seeded_run"] is not None:
            written = (raw or {}).get("_card_provenance")
            if not isinstance(written, dict) or written.get("run") != outcome["seeded_run"]:
                return _refused(
                    site_id,
                    name,
                    CARD_CHANGED,
                    f"the live card is not of run {outcome['seeded_run']}",
                )
    for column, value in (("raw_data", canonical(live.raw_data)), ("card_description", live.card)):
        links = journal.get((site_id, column), ())
        if column == "raw_data":
            links = [
                JournalLink(
                    link.id,
                    link.run_stamp,
                    link.test_id,
                    canonical(link.old_value),
                    canonical(link.new_value),
                )
                for link in links
            ]
        broken = journal_break(list(links), value)
        if broken is not None:
            return _refused(site_id, name, broken[0], f"{column}: {broken[1]}")
    new_raw = new_raw_data(raw, outcome)
    new_raw_text = None if new_raw is None else reprint(new_raw)
    rule = "teaser-card" if outcome["status"] == ACCEPTED else f"card-clear-{outcome['reason']}"
    evidence = _evidence(outcome, run)
    common = {
        "site_id": site_id,
        "site_name": name,
        "ok": True,
        "reason": "",
        "phase3": False,
        "evidence": evidence,
    }
    prov = None
    if canonical(new_raw_text) != canonical(live.raw_data):
        prov = Verdict(
            **common,
            old_value=live.raw_data,
            new_value=new_raw_text,
            rule=rule,
            note="raw_data._card_provenance "
            + ("set" if outcome["status"] == ACCEPTED else "removed")
            + "; a Phase-5 card key of _description_provenance nulled; every other key as it was",
            finding_test_id="WB/card-provenance",
            premise=premise_of(live.description),
            column="raw_data",
        )
    card = None
    if outcome["card"] != live.card:
        card = Verdict(
            **common,
            old_value=live.card,
            new_value=outcome["card"],
            rule=rule,
            note=(
                f"teaser card, {len(outcome['card'])} characters, checked PASS, web-verified "
                "VERIFIED"
                if outcome["status"] == ACCEPTED
                else f"card cleared ({outcome['reason']})"
            ),
            finding_test_id="WB/teaser-card",
            premise=card_premise(new_raw, live.description),
            column="card_description",
        )
    if prov is None and card is None:
        return _refused(site_id, name, NOTHING_TO_CHANGE, "card and provenance already hold")
    return prov, card


@dataclass(frozen=True)
class StepPlan:
    step: int
    run: str
    sites: tuple[str, ...]
    prov: Plan
    card: Plan
    skipped: tuple[Verdict, ...]


def build_step(
    step: int,
    run: str,
    outcomes: Sequence[Mapping[str, Any]],
    live: Mapping[str, Live],
    journal: Mapping[tuple[str, str], Sequence[JournalLink]],
    *,
    built_at: str,
    judged: Mapping[str, Mapping[str, Any]] | None = None,
    defects: Mapping[str, frozenset[str]] | None = None,
) -> StepPlan:
    """The two lane plans of one step over `outcomes` (at most 100 sites). Pure."""
    if len(outcomes) > MAX_SITES:
        raise PlanError(f"a step writes at most {MAX_SITES} sites, not {len(outcomes)}")
    prov: list[Verdict] = []
    card: list[Verdict] = []
    skipped: list[Verdict] = []
    for outcome in sorted(outcomes, key=lambda o: o["site_id"]):
        decided = classify(outcome, live.get(outcome["site_id"]), journal, run, judged, defects)
        if isinstance(decided, Verdict):
            skipped.append(decided)
            continue
        if decided[0] is not None:
            prov.append(decided[0])
        if decided[1] is not None:
            card.append(decided[1])
    counters = Counter(v.reason for v in skipped)

    def plan(kind: str, changes: list[Verdict]) -> Plan:
        return Plan(
            changes=tuple(changes),
            skipped=tuple(skipped) if kind == CARD else (),
            built_at=built_at,
            counters={"cells": len(changes), **dict(sorted(counters.items()))},
            lane=teaser_lane(kind, step),
        )

    return StepPlan(
        step=step,
        run=run,
        sites=tuple(sorted({v.site_id for v in [*prov, *card]})),
        prov=plan(PROV, prov),
        card=plan(CARD, card),
        skipped=tuple(skipped),
    )


# ------------------------------------------------------------------------------ the steps
def read_steps(root: Path = ROOT) -> list[dict[str, Any]]:
    path = root / "STEPS.jsonl"
    if not path.exists():
        return []
    return read_jsonl(path)


def _closing(kind: str, step: int, root: Path) -> Path:
    """The path of a step's closing record of one kind (`ACCEPTED_DIR` or `REVERTED_DIR`)."""
    return root / kind / f"step-{step:03d}.json"


def accepted(step: int, root: Path = ROOT) -> bool:
    """Whether the step was accepted as written (`accept`) - it may have been undone since."""
    return _closing(ACCEPTED_DIR, step, root).exists()


def reverted(step: int, root: Path = ROOT) -> bool:
    """Whether the step was closed as undone: none of its writes stands, its sites are planned
    again."""
    return _closing(REVERTED_DIR, step, root).exists()


def closed(step: int, root: Path = ROOT) -> bool:
    """Whether the step is settled - accepted as written, or closed as undone - so the next step
    may be planned."""
    return accepted(step, root) or reverted(step, root)


def _record_closing(kind: str, step: int, root: Path, record: Mapping[str, Any]) -> None:
    """A step's closing record of one kind; each kind is written once."""
    path = _closing(kind, step, root)
    if path.exists():
        raise PlanError(f"step {step} has its {kind} record already ({path})")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"step": step, **record}, indent=1, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def run_name(value: str) -> str:
    """The run `plan --run` names: its bare name, or its directory as `teaser/run.py --run` takes
    it (relative to the repository or absolute), which must lie directly under `RUNS`."""
    path = Path(value)
    if len(path.parts) == 1:
        return value
    resolved = (path if path.is_absolute() else REPO / path).resolve()
    if resolved.parent != RUNS.resolve():
        raise PlanError(f"{value} is not a run directory (a run lies directly under {RUNS})")
    return resolved.name


def recovered(
    run: str,
    outcomes: Sequence[Mapping[str, Any]],
    steps: Sequence[Mapping[str, Any]],
    skipped: Mapping[int, Mapping[str, str]],
    judged: Mapping[str, Mapping[str, Any]] | None,
    undone: frozenset[int] = frozenset(),
) -> frozenset[str]:
    """The sites of the run whose last step listed them `judge-not-clean` although the run's judge
    verdict is clean now: a later `judge-import` read a page that had refused the machine before.
    `skipped` is each step's listed sites with the reason (`read_skipped`). A site a later step wrote
    - another run's card, or a clear - is not among them: this outcome is older than that write."""
    by_site = {o["site_id"]: o for o in outcomes}
    standing = [step for step in steps if step["step"] not in undone]
    last: dict[str, int] = {}
    for step in standing:
        if step["run"] == run:
            for site in step["outcomes"]:
                last[site] = max(step["step"], last.get(site, 0))
    found = set()
    for site, number in last.items():
        if skipped.get(number, {}).get(site) != JUDGE_NOT_CLEAN:
            continue
        written_since = any(s["step"] > number and site in s["sites"] for s in standing)
        if not written_since and judge_problem(by_site[site], judged) is None:
            found.add(site)
    return frozenset(found)


def next_outcomes(
    run: str,
    outcomes: Sequence[Mapping[str, Any]],
    steps: Sequence[Mapping[str, Any]],
    undone: frozenset[int] = frozenset(),
    again: frozenset[str] = frozenset(),
) -> list[Mapping[str, Any]]:
    """The run's outcomes no earlier step planned - a step closed as undone (`undone`) plans
    nothing - and the ones to plan once more (`again`, `recovered`), in site order, at most 100."""
    done = {
        site
        for step in steps
        if step["run"] == run and step["step"] not in undone
        for site in step["outcomes"]
    } - again
    return [o for o in sorted(outcomes, key=lambda o: o["site_id"]) if o["site_id"] not in done][
        :MAX_SITES
    ]


def write_step_md(plan: StepPlan, path: Path) -> None:
    lines = [
        f"# Lane WB step {plan.step:03d} (run `{plan.run}`)",
        "",
        f"Planned by `scripts/remediation/mechanical/teaser.py plan`. {len(plan.sites)} site(s): "
        f"{len(plan.prov.changes)} provenance cell(s) (`{plan.prov.lane.name}`, stamp "
        f"`{plan.prov.lane.run_stamp}`), {len(plan.card.changes)} card cell(s) "
        f"(`{plan.card.lane.name}`, stamp `{plan.card.lane.run_stamp}`); {len(plan.skipped)} "
        "listed.",
        "",
        "Apply the provenance lane first, then the card lane; undo the card lane first.",
        "",
        "## Cards",
        "",
    ]
    for change in plan.card.changes:
        lines.append(f"- {change.site_name} (`{change.site_id[:8]}`): {change.new_value!r}")
    lines += ["", "## Listed, not written", "", "| reason | sites | meaning |", "|---|---|---|"]
    for reason, count in sorted(Counter(v.reason for v in plan.skipped).items()):
        lines.append(f"| `{reason}` | {count} | {REFUSAL_MEANING.get(reason, '')} |")
    for v in plan.skipped:
        lines.append(f"- {v.site_name} (`{v.site_id}`): `{v.reason}` - {v.note}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _read_outcomes(run: str) -> list[dict[str, Any]]:
    path = RUNS / run / "OUTCOMES.jsonl"
    if not path.exists():
        raise PlanError(f"{path} does not exist - run `teaser/run.py outcomes` first")
    return read_jsonl(path)


def _read_judged(run: str) -> dict[str, dict[str, Any]] | None:
    """The run's judge verdicts by site (`JUDGE.jsonl`), or `None` for a run that has none. A judge
    who read a sample that passed (`JUDGE_SAMPLE.json`, owner decision D165) speaks for the run's
    other cards too: each stands here with the card as the sample recorded it and no claim."""
    path = RUNS / run / "JUDGE.jsonl"
    if not path.exists():
        return None
    judged = {row["site_id"]: row for row in read_jsonl(path)}
    drawn = RUNS / run / "JUDGE_SAMPLE.json"
    sample = json.loads(drawn.read_text(encoding="utf-8")) if drawn.exists() else None
    if sample is not None and sample["result"] is not None and sample["result"]["passed"]:
        for row in sample["unjudged"]:
            judged.setdefault(row["site_id"], {**row, "claims": []})
    return judged


def _read_defects(run: str) -> dict[str, frozenset[str]]:
    """The run's contradicted description sentences (`DESCRIPTION_DEFECTS.jsonl`, written by
    `teaser/run.py outcomes`): by site, the `desc_sha256` values they were found in. A run planned
    before that file existed has none."""
    path = RUNS / run / "DESCRIPTION_DEFECTS.jsonl"
    found: dict[str, set[str]] = {}
    for row in read_jsonl(path) if path.exists() else []:
        found.setdefault(row["site_id"], set()).add(row["desc_sha256"])
    return {site: frozenset(shas) for site, shas in found.items()}


def read_skipped(steps: Sequence[Mapping[str, Any]], root: Path) -> dict[int, dict[str, str]]:
    """Each step's listed sites with the reason, from its `SKIPPED.jsonl` - only of the steps that
    listed a site `judge-not-clean`, the one reason that can end (`recovered`)."""
    return {
        step["step"]: {
            row["site_id"]: row["reason"]
            for row in read_jsonl(root / step_name(step["step"]) / "SKIPPED.jsonl")
        }
        for step in steps
        if JUDGE_NOT_CLEAN in step["skipped"]
    }


def plan_step(
    run: str,
    step: int,
    *,
    read: Callable[[str], str] = read_production,
    root: Path = ROOT,
    outcomes: Sequence[Mapping[str, Any]] | None = None,
    judged: Mapping[str, Mapping[str, Any]] | None = None,
    defects: Mapping[str, frozenset[str]] | None = None,
) -> dict[str, Any]:
    """Plan step `step` from the run's next outcomes and a fresh read-only production read."""
    steps = read_steps(root)
    expected = max((s["step"] for s in steps), default=0) + 1
    if step != expected:
        raise PlanError(f"the next step is {expected}, not {step}")
    if step > 1 and not closed(step - 1, root):
        raise PlanError(
            f"step {step - 1} has no acceptance: `teaser.py accept --step {step - 1}` (or "
            "`close-reverted` after an undo)"
        )
    undone = frozenset(s["step"] for s in steps if reverted(s["step"], root))
    if outcomes is None:
        outcomes, judged, defects = _read_outcomes(run), _read_judged(run), _read_defects(run)
    of_run = [s for s in steps if s["run"] == run]
    again = recovered(run, outcomes, steps, read_skipped(of_run, root), judged, undone)
    todo = next_outcomes(run, outcomes, steps, undone, again)
    if not todo:
        raise PlanError(f"run {run}: every outcome is planned")
    out = root / step_name(step)
    if out.exists():
        raise PlanError(f"{out} exists but STEPS.jsonl has no step {step}: settle it by hand")
    text = read(export_script([o["site_id"] for o in todo]))
    live, journal = parse_export(text)
    plan = build_step(
        step,
        run,
        todo,
        live,
        journal,
        built_at=datetime.now(UTC).isoformat(),
        judged=judged,
        defects=defects,
    )
    out.mkdir(parents=True)
    (out / "export.jsonl").write_text(text, encoding="utf-8", newline="\n")
    lanes: dict[str, Any] = {}
    for kind, lane_plan in ((PROV, plan.prov), (CARD, plan.card)):
        lane_out = out / kind
        lane_out.mkdir()
        write_plan_jsonl(lane_plan, lane_out / "PLAN.jsonl")
        if lane_plan.changes:
            write_rollback_sql(
                lane_plan, lane_out / "ROLLBACK.sql", plan_path=lane_out / "PLAN.jsonl"
            )
        lanes[kind] = {"lane": lane_plan.lane.name, "cells": len(lane_plan.changes)}
    write_skipped_jsonl(plan.card, out / "SKIPPED.jsonl")
    write_step_md(plan, out / "PLAN.md")
    planned_again = [o["site_id"] for o in todo if o["site_id"] in again]
    record = {
        "step": step,
        "run": run,
        "outcomes": [o["site_id"] for o in todo],
        "sites": list(plan.sites),
        **({"recovered": planned_again} if planned_again else {}),
        "planned_at": datetime.now(UTC).isoformat(timespec="seconds"),
        **lanes,
        "skipped": dict(sorted(Counter(v.reason for v in plan.skipped).items())),
    }
    root.mkdir(parents=True, exist_ok=True)
    with (root / "STEPS.jsonl").open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    return record


# ------------------------------------------------------------------------------ the D50 clear
def d50_clear_outcomes(live: Mapping[str, Live]) -> tuple[list[dict[str, Any]], list[str]]:
    """The owner run of orchestrator decision O17, from one read of the six D50 sites: a `cleared`
    outcome for every site that holds a card text, in the shape of the D47 run
    (`owner-d47-2026-10-19`) - the card it clears by its hash, the run of the teaser provenance
    that wrote it (None for a card no teaser run wrote), the description it was read beside - and
    the sites that hold no card text, which need no clear. Pure."""
    missing = sorted(set(D50_DISPUTED_SITES) - set(live))
    if missing:
        raise PlanError(f"the read returned no curated row of the D50 site(s) {', '.join(missing)}")
    outcomes: list[dict[str, Any]] = []
    without_card: list[str] = []
    for site_id in sorted(D50_DISPUTED_SITES):
        site = live[site_id]
        if site.card is None:
            without_card.append(site_id)
            continue
        teaser = CP.card_provenance_of(site.raw_data)
        outcomes.append(
            {
                "attempts": 0,
                "card": None,
                "desc_sha256": premise_of(site.description),
                "findings": [{"card": site.card, "reasons": [D50_CLEAR_FINDING]}],
                "name": site.name,
                "provenance": None,
                "reason": D50_CLEAR_REASON,
                "seeded_card_sha256": CP.text_sha256(site.card),
                "seeded_run": None if teaser is None else teaser["run"],
                "site_id": site_id,
                "status": CLEARED,
                "verification": None,
                "verifications": [],
                "writer": None,
            }
        )
    return outcomes, without_card


def write_d50_clear(
    run: str, *, read: Callable[[str], str] = read_production, runs: Path = RUNS
) -> dict[str, Any]:
    """Build the run `d50-card-clear-<wave>` under `runs` from a fresh read-only production read:
    `EXPORT.jsonl` (the read as it came) and `OUTCOMES.jsonl` (`d50_clear_outcomes`), which
    `plan --run` then plans as a step. A run is written once; one without a card to clear is not
    written."""
    if D50_CLEAR_RUN.match(run) is None:
        raise PlanError(f"{run!r} is not a run name like d50-card-clear-2026-11-12")
    target = runs / run
    if target.exists():
        raise PlanError(f"{target} exists - a run is written once and never replaced")
    text = read(export_script(sorted(D50_DISPUTED_SITES)))
    live, _journal = parse_export(text)
    outcomes, without_card = d50_clear_outcomes(live)
    if not outcomes:
        raise PlanError("no D50 site holds a card text - there is nothing to clear")
    target.mkdir(parents=True)
    (target / "EXPORT.jsonl").write_text(text, encoding="utf-8", newline="\n")
    (target / "OUTCOMES.jsonl").write_text(
        "".join(json.dumps(o, ensure_ascii=False, sort_keys=True) + "\n" for o in outcomes),
        encoding="utf-8",
        newline="\n",
    )
    return {
        "run": run,
        "dir": str(target),
        "cleared": {o["site_id"]: o["name"] for o in outcomes},
        "without_card": without_card,
    }


# ------------------------------------------------------------------------------ the acceptance
#: The journal rows of a step's four stamps, and the disclosure corrections' rows on the step's
#: sites (`corrected_cell`): the later lanes an acceptance names (`CORRECTIONS`).
ACCEPT_JOURNAL_SQL = (
    "SELECT l.row_pk, l.column_name, l.run_stamp, l.old_value, l.new_value "
    "FROM remediation_change_log l WHERE l.run_stamp IN ({stamps}) OR (("
    + " OR ".join(f"l.run_stamp LIKE '{c.prefix}%'" for c in CORRECTIONS)
    + ") AND l.table_name = 'unified_sites' AND l.column_name = 'raw_data' AND l.row_pk IN "
    "({sites})) ORDER BY l.id"
)


def deviations(
    step: Mapping[str, Any],
    prov_rows: Sequence[Mapping[str, Any]],
    card_rows: Sequence[Mapping[str, Any]],
    live: Mapping[str, Live],
    journal: Sequence[Mapping[str, Any]],
    outcomes: Mapping[str, Mapping[str, Any]],
) -> list[str]:
    """What production holds that the step did not plan, or lacks that it did. Pure."""
    found: list[str] = []
    for kind, rows in ((PROV, prov_rows), (CARD, card_rows)):
        lane = teaser_lane(kind, step["step"])
        written = [j for j in journal if j["run_stamp"] == lane.run_stamp]
        undone = [j for j in journal if j["run_stamp"] == lane.rollback_run_stamp]
        if undone:
            found.append(f"{lane.name}: {len(undone)} rollback journal row(s)")
        by_site = {j["row_pk"]: j for j in written}
        if len(by_site) != len(written) or set(by_site) != {r["site_id"] for r in rows}:
            found.append(f"{lane.name}: {len(written)} journal row(s) for {len(rows)} planned")
        for row in rows:
            site = live[row["site_id"]]
            entry = by_site.get(row["site_id"])
            if kind == PROV:
                expected = corrected_cell(row["site_id"], row["new_value"], journal)
                held = canonical(site.raw_data) == canonical(
                    row["new_value"] if expected is None else expected
                )
                same = entry is not None and canonical(entry["new_value"]) == canonical(
                    row["new_value"]
                )
            else:
                held = site.card == row["new_value"]
                same = entry is not None and entry["new_value"] == row["new_value"]
            if not held:
                found.append(f"{lane.name} {row['site_id']}: does not hold the planned value")
            if not same:
                found.append(f"{lane.name} {row['site_id']}: the journal row is not the plan's")
    for site_id in step["sites"]:
        site, outcome = live[site_id], outcomes[site_id]
        raw = {} if site.raw_data is None else json.loads(site.raw_data)
        teaser = CP.card_provenance_of(raw)
        described = raw.get(DESCRIPTION_PROVENANCE_KEY)
        if isinstance(described, dict) and described.get("card") is not None:
            found.append(f"{site_id}: _description_provenance still names a card")
        if outcome["status"] == ACCEPTED:
            if teaser is None or not CP.describes(teaser, site.card):
                found.append(f"{site_id}: no teaser provenance hashes the live card")
            elif CP.stale(teaser, site.description):
                found.append(f"{site_id}: the teaser provenance is stale")
            if site.card != outcome["card"]:
                found.append(f"{site_id}: the live card is not the accepted one")
        else:
            if site.card is not None or teaser is not None:
                found.append(f"{site_id}: a cleared card or its provenance is still there")
    return found


def _step_read(
    step: int, read: Callable[[str], str], root: Path
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], dict[str, Live], list, str]:
    """A planned step's record and plans, and one read-only production read of its sites and of
    the journal rows of its four stamps (the two lanes' writes and reversals)."""
    record = next((s for s in read_steps(root) if s["step"] == step), None)
    if record is None:
        raise PlanError(f"step {step} was never planned")
    out = root / step_name(step)
    prov_rows = read_jsonl(out / PROV / "PLAN.jsonl")
    card_rows = read_jsonl(out / CARD / "PLAN.jsonl")
    listed = ", ".join(
        sql_literal(stamp)
        for kind in (PROV, CARD)
        for stamp in (teaser_lane(kind, step).run_stamp, teaser_lane(kind, step).rollback_run_stamp)
    )
    text = read(
        tagged_export_script(
            [
                ("site", site_sql(record["sites"])),
                (
                    "journal",
                    ACCEPT_JOURNAL_SQL.format(stamps=listed, sites=sql_ids(record["sites"])),
                ),
            ]
        )
    )
    rows, exported_at = parse_tagged_export(text, ("site", "journal"))
    live = {str(r["site_id"]): _live(r) for r in rows["site"]}
    return record, prov_rows, card_rows, live, rows["journal"], exported_at


def accept_step(
    step: int, *, read: Callable[[str], str] = read_production, root: Path = ROOT
) -> tuple[int, list[str]]:
    """Re-read production (read-only) for one step; record its acceptance at 0 deviations - once:
    a closed step is only re-read, and a step closed as undone is never accepted."""
    record, prov_rows, card_rows, live, journal, exported_at = _step_read(step, read, root)
    outcomes = {o["site_id"]: o for o in _read_outcomes(record["run"])}
    found = deviations(record, prov_rows, card_rows, live, journal, outcomes)
    if reverted(step, root):
        found.insert(0, f"step {step} is closed as undone ({REVERTED_DIR}): it is never accepted")
    if not found and not closed(step, root):
        _record_closing(
            ACCEPTED_DIR,
            step,
            root,
            {
                "accepted_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "read_at": exported_at,
                "sites": len(record["sites"]),
                "prov_cells": len(prov_rows),
                "card_cells": len(card_rows),
            },
        )
    return (0 if not found else 1), found


def standing_writes(
    step: int,
    prov_rows: Sequence[Mapping[str, Any]],
    card_rows: Sequence[Mapping[str, Any]],
    live: Mapping[str, Live],
    journal: Sequence[Mapping[str, Any]],
) -> tuple[list[str], int]:
    """Why a step's writes are not all undone - empty when every planned cell holds its value from
    before the step and every write of it has exactly one reversal, its inverse - and how many
    cells were written and reversed. A cell this step has no journal row for was never written by it
    (a write and its row are one transaction): when it moved to a value the step did not plan, another
    lane wrote it between `plan` and `apply`, and nothing of this step stands there. Pure."""
    found: list[str] = []
    reversed_cells = 0
    for kind, rows in ((PROV, prov_rows), (CARD, card_rows)):
        lane = teaser_lane(kind, step)
        same = canonical if kind == PROV else (lambda value: value)
        for row in rows:
            site_id = row["site_id"]
            site = live[site_id]
            held = site.raw_data if kind == PROV else site.card
            writes = [
                j for j in journal if j["row_pk"] == site_id and j["run_stamp"] == lane.run_stamp
            ]
            undos = [
                j
                for j in journal
                if j["row_pk"] == site_id and j["run_stamp"] == lane.rollback_run_stamp
            ]
            moved_by_others = not writes and not undos and same(held) != same(row["new_value"])
            if same(held) != same(row["old_value"]) and not moved_by_others:
                found.append(f"{lane.name} {site_id}: does not hold its value from before the step")
            if len(writes) > 1 or len(undos) != len(writes):
                found.append(
                    f"{lane.name} {site_id}: {len(writes)} write(s), {len(undos)} reversal(s)"
                )
            elif undos:
                undo = undos[0]
                inverse = (same(undo["old_value"]), same(undo["new_value"])) == (
                    same(row["new_value"]),
                    same(row["old_value"]),
                )
                if not inverse:
                    found.append(f"{lane.name} {site_id}: the reversal is not the write's inverse")
                reversed_cells += 1
    return found, reversed_cells


def close_reverted(
    step: int, *, read: Callable[[str], str] = read_production, root: Path = ROOT
) -> tuple[int, list[str]]:
    """Close an undone (or never applied) step on production's proof that none of its writes
    stands; its sites are then planned again by a later step. Read-only. A step accepted before
    its undo keeps its acceptance as history: the `REVERTED` record copies it
    (`superseded_acceptance`) and is what `plan` and `accept` read from then on."""
    _record, prov_rows, card_rows, live, journal, exported_at = _step_read(step, read, root)
    found, reversed_cells = standing_writes(step, prov_rows, card_rows, live, journal)
    acceptance = _closing(ACCEPTED_DIR, step, root)
    if not found:
        _record_closing(
            REVERTED_DIR,
            step,
            root,
            {
                "closed_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "superseded_acceptance": (
                    json.loads(acceptance.read_text(encoding="utf-8"))
                    if acceptance.exists()
                    else None
                ),
                "read_at": exported_at,
                "sites": len(live),
                "reversed_cells": reversed_cells,
                "unwritten_cells": len(prov_rows) + len(card_rows) - reversed_cells,
            },
        )
    return (0 if not found else 1), found


# ------------------------------------------------------------------------------ stale cards
STALE_SQL = (
    "SELECT u.id::text AS site_id, u.name, "
    "(encode(sha256(convert_to(coalesce(u.description, ''), 'UTF8')), 'hex') IS DISTINCT FROM "
    "u.raw_data -> '_card_provenance' ->> 'desc_sha256') AS stale, "
    "(encode(sha256(convert_to(coalesce(c.card_description, ''), 'UTF8')), 'hex') IS DISTINCT FROM "
    "u.raw_data -> '_card_provenance' ->> 'text_sha256') AS card_moved "
    "FROM unified_sites u LEFT JOIN card_stats c ON c.site_id = u.id "
    "WHERE u.source_id = 'ancient_nerds' AND u.scope_status IS DISTINCT FROM 'retired' "
    "AND u.raw_data ? '_card_provenance' ORDER BY u.id"
)


def stale(*, read: Callable[[str], str] = read_production) -> dict[str, Any]:
    """Read-only: the teaser cards whose description changed since their check (not shorts-eligible
    until lane WB runs for them again - `run.py select` takes them as candidates) and those whose
    card is no longer the one the provenance hashes (written by another path)."""
    rows, exported_at = parse_tagged_export(
        read(tagged_export_script([("site", STALE_SQL)])), ("site",)
    )
    moved = [r for r in rows["site"] if r["card_moved"]]
    old = [r for r in rows["site"] if r["stale"]]
    return {
        "read_at": exported_at,
        "teasers": len(rows["site"]),
        "stale": len(old),
        "card_moved": len(moved),
        "stale_sites": [f"{r['site_id']} {r['name']}" for r in old],
        "card_moved_sites": [f"{r['site_id']} {r['name']}" for r in moved],
    }


# ------------------------------------------------------------------------------ the CLI
def _print(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True))


def _run(args: argparse.Namespace) -> int:
    if args.command == "plan":
        _print(plan_step(run_name(args.run), args.step))
        return 0
    if args.command == "accept":
        code, found = accept_step(args.step)
        for line in found:
            print(f"  {line}")
        print(f"RESULT: {len(found)} deviation(s)")
        return code
    if args.command == "close-reverted":
        code, found = close_reverted(args.step)
        for line in found:
            print(f"  {line}")
        print(f"RESULT: {len(found)} write(s) still standing")
        return code
    if args.command == "d50-clear":
        _print(write_d50_clear(args.run))
        return 0
    _print(stale())
    return 0


def main(argv: list[str] | None = None) -> int:
    """`accept` and `close-reverted` print `ACCEPT_EXIT=`, every other command `WRITE_EXIT=`. All
    of them are read-only on production; they write only their files: the step's plans and the closing
    record."""
    parser = argparse.ArgumentParser(prog="teaser", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan", help="plan the next step of a run (read-only)")
    plan.add_argument("--run", required=True, help="the run's directory or its bare name")
    plan.add_argument("--step", required=True, type=int)
    accept = sub.add_parser("accept", help="re-read one written step; record it at 0 deviations")
    accept.add_argument("--step", required=True, type=int)
    close = sub.add_parser("close-reverted", help="close an undone step (read-only)")
    close.add_argument("--step", required=True, type=int)
    sub.add_parser("stale", help="teaser cards whose description or card moved (read-only)")
    d50 = sub.add_parser(
        "d50-clear", help="the run that clears the cards of the six D50 sites (O17; read-only)"
    )
    d50.add_argument("--run", required=True, help="the new run's name: d50-card-clear-<wave>")
    args = parser.parse_args(argv)
    tag = "ACCEPT" if args.command in ("accept", "close-reverted") else "WRITE"

    def body() -> int:
        try:
            return _run(args)
        except PlanError as exc:
            print(f"REFUSED: {exc}", file=sys.stderr)
            return 1

    return W4.exit_line(tag, body)


if __name__ == "__main__":
    raise SystemExit(main())
