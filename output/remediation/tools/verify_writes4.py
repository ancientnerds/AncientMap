"""The acceptance of the Phase-4/5 writes (WB-C3): the journal, production and the verifier agree.

Design entry [6] of `output/remediation/logs/design_texts_images_2026-09-22.json`, section
verification, "WRITE ACCEPTANCE". A writer's own read-back is not an acceptance, so this asks
production directly, read-only, after every step of 100 sites and once more at the end:

1. **The journal chain** (`verify_writes.Link` and `check_chain`, the Phase-3 reader, imported):
   every journal row of the lane is a planned row's, with the planned old and new value, written
   once, and the last link of a continuous chain that ends in the live value. A planned row without
   a lane row still holds its old value (a later step) - or, with `--complete`, is a deviation. A
   planned row that holds neither is a deviation too: that is how a `matched_0` shows here.
   `raw_data` is jsonb, so its old, new and live values are compared as JSON, not as text:
   Postgres prints the keys in its own order. A lane row with its own kept reversal - a journal
   row of its field under its change key **and** its run stamp plus `-rollback`, revert4's
   `_reversed` - is **reverted**: it is not "changed later" and not a second write of its row, and
   a planned row whose lane rows are all reverted is judged like one not yet written. So a batch
   reverted and written again as round 2 (`write_gate4 --round 2`) is accepted on its round-2 rows.
   **A later lane the operator allows** (`--allow-stamp`, repeatable, a SQL LIKE pattern such as
   `phase4l:%`; Phase 3's `verify_writes --allow-stamp`, 2026-09-25): a planned row the lane did
   not write, or whose lane rows are all reverted, that no longer holds its old value is
   **superseded**, not MOVED, when its field's chain after the lane's last own link (a write or
   its own reversal; the whole chain when the lane has none in it) is a continuous run of links
   from the planned old value to the live value, every one by an allowed stamp that is not the
   lane's own. As in `verify_writes`, the same holds after a written lane row: superseded instead
   of CHANGED LATER, and not carried (production holds the later lane's value, so the site is not
   verified again as the lane's). The count is printed per allowed pattern. Anything else stays a
   deviation. Roman Bath, York and Altar of Athena Polias are the case: written by P4, taken back
   with `revert4 --site`, held, then marked by lane L, whose raw_data is now L's. One lane is read by
   key, not only by stamp: a link of lane WB's disclosure correction (`wb-card-disclosure-sNNN`)
   supersedes only as the one-key transition `_card_provenance.ai_system` `AI_SYSTEM_OPUS` ->
   `AI_SYSTEM_CLAUDE`, and one of its exact-disclosure correction (`wb-card-exact-sNNN`, D56) only
   as `AI_SYSTEM_CLAUDE` -> `AI_SYSTEM_CLAUDE_OPUS` (`teaser.CORRECTIONS`), whichever pattern
   allows it.
2. **V1-V15 again** (`--run`, lanes `p4` and `p5`): every written site's description and
   `raw_data` read back from production, its card from production (`p5`) or from the run's
   `assembly.jsonl` (`p4`, before the cards are written; only where production's
   `provenance.card` pins one - a card-held site is written with `card: null`), the pinned texts
   from the run's store,
   and the quotes from the journal's evidence (`evidence.sentences[i].quote`, which must name the
   provenance's own offsets), through `verify4.verify_site`. Any hold is a deviation.
3. **The in-database hash invariants**: Postgres' own `sha256` of the description equals
   `_description_provenance.desc_sha256` (`p4`, `p4l`), and of the card equals its `card.
   text_sha256` (`p5`).
4. **T08** (`census t08_citation_markers.run`) over the written sites (`p4`): 0 findings.
5. **The boot logs** (`--boot-logs --since <StartedAt>`, after Push #2): 0 `[STARTUP] Card
   description overwritten` lines in `ancient_nerds_api` and `ancient_nerds_api2`.

Every deviation is printed by name; the last line is `ACCEPT_EXIT=0` (none) or `ACCEPT_EXIT=1`,
and that line - not the process status of a wrapper - is what is read. The five sampled SSR pages
of the design are a Playwright check against production and not part of this tool.

    verify_writes4.py --lane p4 --plan <PLAN.jsonl> --run <runs/<run>> [--run <runs/<run2>>]
    verify_writes4.py --lane p4 --plan <PLAN.jsonl> --run <runs/<run>> --allow-stamp 'phase4l:%'
    verify_writes4.py --lane p4l --plan <PLAN.jsonl>
    verify_writes4.py --lane p5 --plan <PLAN.jsonl> --run <runs/<run>>
    verify_writes4.py --lane p4wc --plan <PLAN.jsonl>
    verify_writes4.py --boot-logs --since 2026-09-24T10:00:00Z

The lanes' journal stamps come from `lanes.py` (`p4`, `p4l`, `p5`: `phase4:`, `phase4l:`,
`phase5:`, WB-D1; `p4wc`: `phase4wc:`); `--stamp-like` overrides one.

**Lane p4wc** (the sentence check, owner decision O5 of 2026-09-26; `phase4/wc4.py`) reads no run:
its journal evidence carries every decision and verified quote, so steps 1 and 3-4 re-check each
written site from the database alone - the chain as above, lane WC's invariants on the live pair
(`wc4.wc_problems`: the check record's and lane L's hashes, D1's citations, a clear without the WC
keys), T08, and that the live description, citations and check record are exactly what the
journal evidence of the site's last WC write composes (`wc4.evidence_problems`).
"""

from __future__ import annotations

import argparse
import collections
import json
import pathlib
import re
import subprocess
import sys
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import lanes  # noqa: E402 - paths, the JSON-lines reader and the database seam
import verify_writes as VW  # noqa: E402 - the Phase-3 journal-chain reader (Link, check_chain)
import write_gate4  # noqa: E402 - like_matches: SQL LIKE over one stamp, as the gate reads stamps
from census.tests import t08_citation_markers as T08  # noqa: E402 - on sys.path via lanes
from journal_chain import ROLLBACK_SUFFIX  # noqa: E402
from mechanical import teaser as WB  # noqa: E402 - lane WB's disclosure corrections, by stamp
from phase3 import fetch_stage as F  # noqa: E402
from phase3 import write_stage as W  # noqa: E402 - utf8_streams, the writers' stream rule
from phase4 import batch4 as B  # noqa: E402 - the stages' own holds reader
from phase4 import model4 as M  # noqa: E402
from phase4 import verify4 as V4  # noqa: E402
from phase4 import wc4  # noqa: E402 - lane WC's invariants and its evidence re-check

REPO = lanes.REPO

#: The (table, column) pairs each lane may write (production_write, ROW GROUPS).
LANE_COLUMNS: dict[str, frozenset[tuple[str, str]]] = {
    "p4": frozenset({("unified_sites", "description"), ("unified_sites", "raw_data")}),
    "p4l": frozenset({("unified_sites", "raw_data")}),
    "p5": frozenset({("card_stats", "card_description")}),
    "p4wc": frozenset({("unified_sites", "description"), ("unified_sites", "raw_data")}),
}
#: The jsonb column: compared as JSON.
JSON_COLUMNS = frozenset({("unified_sites", "raw_data")})
#: The keys a planned row must carry (`write_stage.WriteRow`'s, which the P4/P5 plans reuse).
PLAN_KEYS = ("site_id", "table", "column", "pk", "old_value", "new_value", "change_key")
WINDOW = 200

#: production_write, step 3i: the line `api/services/card_descriptions.py` logged for every card the
#: boot import overwrote (the import is gone since D25; the logs the check reads predate it).
OVERWRITE_LINE = "[STARTUP] Card description overwritten"
API_CONTAINERS = ("ancient_nerds_api", "ancient_nerds_api2")
#: An RFC 3339 instant, as `docker inspect -f '{{.State.StartedAt}}'` prints it. Checked because it
#: travels through ssh into a remote shell.
_INSTANT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})")

Key = tuple[str, str, str]  #: (table, column, row_pk)


def canonical(table: str, column: str, value: Any) -> str | None:
    """A value as the chain compares it: text as it is, jsonb as sorted JSON (`None` stays)."""
    if value is None:
        return None
    if (table, column) in JSON_COLUMNS:
        parsed = M.parse_json(value) if isinstance(value, str) else value
        return json.dumps(parsed, ensure_ascii=False, sort_keys=True)
    return str(value)


def _canonical_link(link: VW.Link) -> VW.Link:
    return VW.Link(
        id=link.id,
        table=link.table,
        column=link.column,
        pk=link.pk,
        old=canonical(link.table, link.column, link.old),
        new=canonical(link.table, link.column, link.new),
        stamp=link.stamp,
    )


# ------------------------------------------------------------------------------------------------
# 1. The journal chain
# ------------------------------------------------------------------------------------------------


@dataclass
class Acceptance4:
    """What production says about one lane's rows, counted and named."""

    carried: set[Key] = field(default_factory=set)  #: lane rows that hold their new value
    untouched: int = 0  #: planned rows not yet written that still hold their old value
    #: rows only allowed later stamps changed after the lane, by the `--allow-stamp` pattern that
    #: allowed the last of those links (`superseding`)
    superseded: dict[str, int] = field(default_factory=collections.Counter)
    deviations: list[str] = field(default_factory=list)
    #: ids of the lane journal rows that stand: written and not reverted (a chain of two writes of
    #: one cell keeps both; a reverted one is out)
    open_ids: set[int] = field(default_factory=set)


def reverses(other: VW.Link, link: VW.Link, change_keys: Mapping[int, str | None]) -> bool:
    """`other` is the lane row `link`'s own kept reversal: a row under its change key **and** its
    run stamp, each plus `-rollback` (revert4 `_reversed`). The key alone names a transition, which
    a round-2 write journals again; only the stamp tells the rounds apart. A row journalled without
    a change key has no reversal of its own (SQL: `NULL || '-rollback'`)."""
    key = change_keys[link.id]
    return (
        key is not None
        and other.stamp == link.stamp + ROLLBACK_SUFFIX
        and change_keys[other.id] == key + ROLLBACK_SUFFIX
    )


def reverted(
    link: VW.Link, chain: Sequence[VW.Link], change_keys: Mapping[int, str | None]
) -> bool:
    """The lane row `link` has its own kept reversal in its field's chain (`reverses`)."""
    return any(reverses(other, link, change_keys) for other in chain)


def after_the_lane(
    chain: Sequence[VW.Link], links: Sequence[VW.Link], change_keys: Mapping[int, str | None]
) -> list[VW.Link]:
    """The links of a field's `chain` after the lane's last own link - one of its writes `links` or
    their own reversals (`reverses`). With no own link in the chain, all of it: there is no point
    after which the lane left the field."""
    own = [
        index
        for index, other in enumerate(chain)
        if any(other.id == link.id or reverses(other, link, change_keys) for link in links)
    ]
    return list(chain[own[-1] + 1 :]) if own else list(chain)


def superseding(
    key: Key,
    run: Sequence[VW.Link],
    *,
    start: str | None,
    live: str | None,
    allowed: Sequence[str],
    own_stamps: Collection[str],
) -> str | None:
    """The `--allow-stamp` pattern that allowed the last link of `run` when `run` is a continuous
    sequence of links from `start` to the live value (the Phase-3 chain reader), every one of them
    by a stamp an allowed SQL LIKE pattern matches and that is not one of the lane's own - else
    `None`. The lane never supersedes itself. `verify_writes` counts a superseded row under its
    last later link's stamp; here that link's pattern is the first listed one that matches it."""
    if not run or run[0].old != start:
        return None
    problems, _ = VW.check_chain(key, list(run), live, missing=False)
    if problems:
        return None
    # Lane WB's disclosure corrections (2026-10-01; D56, 2026-10-24) are allowed by their own stamps
    # for their one key only: whatever pattern names one, a link of it that moved anything else, or
    # from another value than its old one, is not superseding.
    if any(
        (correction := WB.correction_of(link.stamp)) is not None
        and not WB.moves_disclosure_key(link.old, link.new, correction)
        for link in run
    ):
        return None
    patterns = [
        None
        if link.stamp in own_stamps
        else next((p for p in allowed if write_gate4.like_matches(p, link.stamp)), None)
        for link in run
    ]
    return None if None in patterns else patterns[-1]


def accept4(
    *,
    planned: Iterable[Mapping[str, Any]],
    lane_links: Iterable[VW.Link],
    chains: Mapping[Key, list[VW.Link]],
    live: Mapping[Key, str | None],
    present: set[tuple[str, str]],
    columns: frozenset[tuple[str, str]],
    complete: bool,
    change_keys: Mapping[int, str | None],
    allowed: Sequence[str],
) -> Acceptance4:
    """The chain acceptance as a pure function of what the database returned.

    `lane_links`, `chains` and `live` carry canonical values (`canonical`); `present` holds the
    `(table, pk)` rows the live read found; `columns` are the lane's; `complete` makes a planned row
    that the lane did not write a deviation rather than a later step; `change_keys` are the change
    keys of every journal row read, by id (`reverted`); `allowed` are the SQL LIKE patterns of the
    later stamps that may change a planned row after the lane (`--allow-stamp`, `superseding`).
    """
    result = Acceptance4()
    #: The planned rows of each cell, in plan order. A cell the lane writes twice (lane WC: a clear,
    #: then a text for the same site) is two rows that chain: each one's old value is the one before
    #: its new value.
    plan: dict[Key, list[Mapping[str, Any]]] = {}
    #: A reverted round's own plan rows (`write_gate4.ROUND_STAMP`), by (that round's stamp, key):
    #: they judge that round's reverted journal rows only - never a planned row still to write.
    archived: dict[tuple[str, Key], Mapping[str, Any]] = {}
    #: plan rows (index into `plan[key]`) whose old value is not the new value of the row before:
    #: PLANNED TWICE unless allowed later stamps bridge the gap in the journal (O29, 2026-11-13: a
    #: lane-WB card write between two WC writes of one site's raw_data)
    gaps: dict[Key, list[int]] = collections.defaultdict(list)
    for row in planned:
        key = (row["table"], row["column"], row["pk"])
        if (key[0], key[1]) not in columns:
            result.deviations.append(
                f"PLANNED OUTSIDE THE LANE {key[2]} {key[0]}.{key[1]}: the lane writes "
                f"{sorted(f'{t}.{c}' for t, c in columns)} only"
            )
        if write_gate4.ROUND_STAMP in row:
            twice = (row[write_gate4.ROUND_STAMP], key) in archived
            archived[(row[write_gate4.ROUND_STAMP], key)] = row
        else:
            rows_here = plan.setdefault(key, [])
            if bool(rows_here) and canonical(
                key[0], key[1], rows_here[-1]["new_value"]
            ) != canonical(key[0], key[1], row["old_value"]):
                gaps[key].append(len(rows_here))
            twice = False
            rows_here.append(row)
        if twice:  # never the last one silently (audit 2026-09-25 m15)
            result.deviations.append(
                f"PLANNED TWICE {key[2]} {key[0]}.{key[1]}: the lane plan names the row twice"
            )
    lane_by_key: dict[Key, list[VW.Link]] = collections.defaultdict(list)
    for link in lane_links:
        if (link.table, link.column) not in columns:
            result.deviations.append(
                f"OUTSIDE THE LANE {link.pk} {link.table}.{link.column}: journal row {link.id} "
                f"({link.stamp}) is a lane write of a column the lane does not write"
            )
            continue
        lane_by_key[link.key].append(link)
    lane_stamps = {link.stamp for links in lane_by_key.values() for link in links}
    own_stamps = lane_stamps | {stamp + ROLLBACK_SUFFIX for stamp in lane_stamps}

    for key, indexes in sorted(gaps.items()):
        chain = chains.get(key, [])
        ids_in_chain = [link.id for link in chain]
        rows = plan[key]

        def written_as(row: Mapping[str, Any], key: Key = key) -> VW.Link | None:
            transition = (
                canonical(key[0], key[1], row["old_value"]),
                canonical(key[0], key[1], row["new_value"]),
            )
            return next(
                (
                    link
                    for link in lane_by_key.get(key, [])
                    if (link.old, link.new) == transition and link.id in ids_in_chain
                ),
                None,
            )

        for index in indexes:
            before, after = written_as(rows[index - 1]), written_as(rows[index])
            # The later row may still wait for its step (2026-12-22, lane plan step 35): then the
            # allowed run has to end at the live value, and that has to be the row's old value.
            waits = after is None and not complete
            until = canonical(key[0], key[1], rows[index]["old_value"])
            end = len(chain) if after is None else ids_in_chain.index(after.id)
            bridged = (
                before is not None
                and (after is not None or (waits and live.get(key) == until))
                and ids_in_chain.index(before.id) < end
                and superseding(
                    key,
                    chain[ids_in_chain.index(before.id) + 1 : end],
                    start=before.new,
                    live=until,
                    allowed=allowed,
                    own_stamps=own_stamps,
                )
                is not None
            )
            if not bridged:
                result.deviations.append(
                    f"PLANNED TWICE {key[2]} {key[0]}.{key[1]}: the lane plan names the row twice"
                )

    #: the planned rows of each cell no standing lane write accounts for, in plan order
    unwritten: dict[Key, list[Mapping[str, Any]]] = {key: list(rows) for key, rows in plan.items()}
    for key, links in sorted(lane_by_key.items()):
        where = f"{key[2]} {key[0]}.{key[1]}"
        chain = chains.get(key, [])
        problems, _ = VW.check_chain(
            key, chain, live.get(key), missing=(key[0], key[2]) not in present
        )
        result.deviations.extend(problems)
        rows = plan.get(key, [])
        closed = {link.id for link in links if reverted(link, chain, change_keys)}
        open_links = [link for link in links if link.id not in closed]
        result.open_ids.update(link.id for link in open_links)
        net = {link.id for link in links if link.id in closed} | {
            other.id for other in chain if any(reverses(other, link, change_keys) for link in links)
        }
        if not rows and not all(
            link.id in closed and (link.stamp, key) in archived for link in links
        ):
            result.deviations.append(f"OUTSIDE THE PLAN {where}: journalled, never planned")
        if len(open_links) > max(1, len(rows)):
            ids = ", ".join(str(link.id) for link in open_links)
            result.deviations.append(f"WRITTEN TWICE {where}: journal rows {ids}")
        ids_in_chain = [link.id for link in chain]
        sound = not problems and 1 <= len(open_links) <= len(rows)
        for link in links:
            # A reverted round's row is judged against the plan that round was written from.
            judged = archived.get((link.stamp, key))
            candidates = rows if judged is None else [judged]
            transition = (link.old, link.new)
            if candidates and not any(
                transition
                == (
                    canonical(key[0], key[1], r["old_value"]),
                    canonical(key[0], key[1], r["new_value"]),
                )
                for r in candidates
            ):
                sound = False
                result.deviations.append(
                    f"OTHER VALUE {where}: journal row {link.id} wrote another transition "
                    "than the plan names"
                )
            if link.id not in ids_in_chain:
                sound = False
                result.deviations.append(
                    f"CHAIN INCOMPLETE {where}: journal row {link.id} is missing from the chain"
                )
                continue
            if link.id in closed:
                continue  # its own reversal wrote after it: reverted, not changed later
            later = chain[ids_in_chain.index(link.id) + 1 :]
            planned_writes = open_links[: len(rows)]  # the plan names these; more are later ones
            following = [
                other
                for other in planned_writes
                if ids_in_chain.index(other.id) > ids_in_chain.index(link.id)
            ]
            if following:
                # a chain of the lane's own writes: only the link that ends it is judged against
                # later writers, this one against whatever wrote between it and the next
                nxt = ids_in_chain.index(following[0].id)
                later = chain[ids_in_chain.index(link.id) + 1 : nxt]
            # the lane's own reverted writes and their reversals net to nothing
            later = [other for other in later if other.id not in net]
            if later and following:
                # O29: allowed later stamps may write between two of the lane's own writes when
                # they form a continuous run from the earlier write's new value to the next one's
                # old value; the lane's next write then supersedes them, so nothing is counted
                if (
                    superseding(
                        key,
                        later,
                        start=link.new,
                        live=following[0].old,
                        allowed=allowed,
                        own_stamps=own_stamps,
                    )
                    is None
                ):
                    sound = False
                    stamps = list(dict.fromkeys(other.stamp for other in later))
                    result.deviations.append(
                        f"CHANGED LATER {where}: {stamps} wrote between {link.id} and "
                        f"{following[0].id}"
                    )
                continue
            if later:
                sound = False
                pattern = superseding(
                    key,
                    later,
                    start=link.new,
                    live=live.get(key),
                    allowed=allowed,
                    own_stamps=own_stamps,
                )
                if pattern is not None:
                    result.superseded[pattern] += 1  # not carried: the value is a later lane's
                else:
                    stamps = list(dict.fromkeys(other.stamp for other in later))
                    result.deviations.append(
                        f"CHANGED LATER {where}: {stamps} wrote after {link.id}"
                    )
        # a standing write accounts for the planned row of its transition (else the first one: the
        # mismatch is flagged above), the rest are still to write
        for link in open_links:
            rest = unwritten.get(key, [])
            at = next(
                (
                    index
                    for index, r in enumerate(rest)
                    if (link.old, link.new)
                    == (
                        canonical(key[0], key[1], r["old_value"]),
                        canonical(key[0], key[1], r["new_value"]),
                    )
                ),
                0,
            )
            if rest:
                del rest[at]
        if sound:
            result.carried.add(key)

    for key, rest in sorted(unwritten.items()):
        for index, row in enumerate(rest):
            where = f"{key[2]} {key[0]}.{key[1]}"
            if (key[0], key[2]) not in present:
                if index == 0:
                    result.deviations.append(f"MISSING {where}: the row is not in the database")
            elif complete:
                result.deviations.append(f"NOT WRITTEN {where}: the acceptance is --complete")
            elif index:
                result.untouched += 1  # the next of a chain: waits for the one before it
            elif live.get(key) != canonical(key[0], key[1], row["old_value"]):
                pattern = superseding(
                    key,
                    after_the_lane(chains.get(key, []), lane_by_key.get(key, []), change_keys),
                    start=canonical(key[0], key[1], row["old_value"]),
                    live=live.get(key),
                    allowed=allowed,
                    own_stamps=own_stamps,
                )
                if pattern is not None:
                    result.superseded[pattern] += 1
                else:
                    result.deviations.append(
                        f"MOVED {where}: not written by the lane, and it no longer holds its "
                        "planned old value (a write elsewhere, or a chunk refused as matched_0)"
                    )
                break  # the rest of the chain is judged by the first
            else:
                result.untouched += 1
    return result


# ------------------------------------------------------------------------------------------------
# The reads (read-only; every statement a SELECT through the writer's seam)
# ------------------------------------------------------------------------------------------------

JOURNAL_COLUMNS = "id, table_name, column_name, row_pk, old_value, new_value, run_stamp, change_key"


def _uuids(pks: Sequence[str]) -> str:
    """Key literals in the key column's own type, so the primary-key index is used (0022)."""
    return ", ".join(f"{lanes.sql_text(pk)}::uuid" for pk in pks)


def _pairs(columns: Iterable[tuple[str, str]]) -> str:
    return ", ".join(f"({lanes.sql_text(t)}, {lanes.sql_text(c)})" for t, c in sorted(columns))


def lane_journal_sql(stamp_like: str) -> str:
    return (
        f"SELECT to_jsonb(t)::text FROM (SELECT {JOURNAL_COLUMNS} FROM remediation_change_log "
        f"WHERE run_stamp LIKE {lanes.sql_text(stamp_like)} "
        f"AND run_stamp NOT LIKE {lanes.sql_text('%' + ROLLBACK_SUFFIX)} ORDER BY id) t;\n"
    )


def chain_sql(pks: Sequence[str], columns: Iterable[tuple[str, str]]) -> str:
    """Every journal row of these rows and columns, all stamps (a kept reversal is a link)."""
    return (
        f"SELECT to_jsonb(t)::text FROM (SELECT {JOURNAL_COLUMNS} FROM remediation_change_log "
        f"WHERE (table_name, column_name) IN ({_pairs(columns)}) "
        f"AND row_pk IN ({lanes.sql_literals(pks)}) ORDER BY id) t;\n"
    )


def live_sql(pks: Sequence[str]) -> str:
    """The written values and Postgres' own hash invariants, one object per site."""
    provenance = f"u.raw_data->{lanes.sql_text(M.PROVENANCE_KEY)}"
    return (
        "SELECT to_jsonb(t)::text FROM (SELECT u.id::text AS id, u.description, u.raw_data, "
        "c.site_id IS NOT NULL AS has_card_row, c.card_description, "
        f"({provenance}->>'desc_sha256') = "
        "encode(sha256(convert_to(u.description, 'UTF8')), 'hex') AS desc_invariant, "
        f"({provenance}->'card'->>'text_sha256') = "
        "encode(sha256(convert_to(c.card_description, 'UTF8')), 'hex') AS card_invariant "
        "FROM unified_sites u LEFT JOIN card_stats c ON c.site_id = u.id "
        f"WHERE u.id IN ({_uuids(pks)})) t;\n"
    )


def evidence_sql(pks: Sequence[str]) -> str:
    """The description rows' journal evidence (the quotes), all stamps, oldest first."""
    return (
        "SELECT to_jsonb(t)::text FROM (SELECT id, row_pk, run_stamp, evidence "
        "FROM remediation_change_log WHERE table_name = 'unified_sites' "
        f"AND column_name = 'description' AND row_pk IN ({lanes.sql_literals(pks)}) "
        f"AND run_stamp NOT LIKE {lanes.sql_text('%' + ROLLBACK_SUFFIX)} ORDER BY id) t;\n"
    )


@dataclass
class Production:
    """What the reads returned, keyed for the checks."""

    lane_links: list[VW.Link]
    chains: dict[Key, list[VW.Link]]
    live: dict[Key, str | None]
    present: set[tuple[str, str]]
    rows: dict[str, dict[str, Any]]  #: the live row per site id
    change_keys: dict[int, str | None]  #: every journal row read: its change key, by id


def read_production(
    pks: Sequence[str],
    *,
    stamp_like: str,
    columns: frozenset[tuple[str, str]],
    run: Callable[[str], str],
) -> Production:
    change_keys: dict[int, str | None] = {}
    lane_links: list[VW.Link] = []
    for row in lanes.json_rows(run(lane_journal_sql(stamp_like))):
        lane_links.append(_canonical_link(VW.Link.from_row(row)))
        change_keys[int(row["id"])] = row["change_key"]
    everyone = sorted(set(pks) | {link.pk for link in lane_links})
    chains: dict[Key, list[VW.Link]] = collections.defaultdict(list)
    live: dict[Key, str | None] = {}
    present: set[tuple[str, str]] = set()
    rows: dict[str, dict[str, Any]] = {}
    for start in range(0, len(everyone), WINDOW):
        window = everyone[start : start + WINDOW]
        for row in lanes.json_rows(run(chain_sql(window, columns))):
            link = _canonical_link(VW.Link.from_row(row))
            chains[link.key].append(link)
            change_keys[link.id] = row["change_key"]
        for row in lanes.json_rows(run(live_sql(window))):
            site = row["id"]
            rows[site] = row
            present.add(("unified_sites", site))
            live[("unified_sites", "description", site)] = row["description"]
            live[("unified_sites", "raw_data", site)] = canonical(
                "unified_sites", "raw_data", row["raw_data"]
            )
            if row["has_card_row"]:
                present.add(("card_stats", site))
                live[("card_stats", "card_description", site)] = row["card_description"]
    for chain in chains.values():
        chain.sort(key=lambda link: link.id)
    return Production(lane_links, dict(chains), live, present, rows, change_keys)


# ------------------------------------------------------------------------------------------------
# 2-4. V1-V15 on the read-back, the hash invariants, T08
# ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RunSite:
    """One site of the run: its batch, its plan record and its assembly (None if it had none), and
    whether the run deferred it (`deferred_in`)."""

    batch_dir: pathlib.Path
    site: M.PlanSite
    assembly: M.Assembly | None
    deferred: bool


def deferred_in(site_id: str, holds: Iterable[M.Hold], assembly: M.Assembly | None) -> bool:
    """The batch held the site `revision-too-fresh` (site scope) and assembled nothing for it: the
    run deferred it to a later batch or a later run (`mass4` re-queue, `plan4 --take-deferred`) and
    wrote nothing of it."""
    return assembly is None and any(
        hold.site_id == site_id
        and hold.scope is M.HoldScope.SITE
        and hold.reason is M.HoldReason.REVISION_TOO_FRESH
        for hold in holds
    )


def batch_site_ids(batch_dir: pathlib.Path) -> set[str]:
    """The site ids a batch's `input.json` plans - all the acceptance needs to know of a batch that
    holds no written site (a mass run's later batches are not assembled yet)."""
    batch = json.loads((batch_dir / M.INPUT_FILE).read_text(encoding="utf-8"))
    return {site["site_id"] for site in batch["sites"]}


def index_run(run_dir: pathlib.Path, written: Iterable[str] | None = None) -> dict[str, RunSite]:
    """Every site of every batch of the run, through `verify4.read_batch` - with `written`, of every
    batch that holds a written site. A batch read that fails stops the acceptance: its sites would
    otherwise look like sites that were never run."""
    wanted = None if written is None else set(written)
    found: dict[str, RunSite] = {}
    for batch_dir in sorted(p for p in run_dir.iterdir() if (p / M.INPUT_FILE).exists()):
        if wanted is not None and not batch_site_ids(batch_dir) & wanted:
            continue
        try:
            inputs = V4.read_batch(batch_dir)
        except (FileNotFoundError, ValueError) as exc:
            raise SystemExit(f"{batch_dir}: the batch cannot be read: {exc}") from exc
        assemblies = {assembly.site_id: assembly for assembly in inputs.assemblies}
        holds = B.read_holds(batch_dir)
        for site_id, site in inputs.sites.items():
            assembly = assemblies.get(site_id)
            found[site_id] = RunSite(
                batch_dir, site, assembly, deferred_in(site_id, holds, assembly)
            )
    return found


def index_runs(
    run_dirs: Iterable[pathlib.Path], written: Iterable[str] | None = None
) -> dict[str, RunSite]:
    """`index_run` over every run a lane was written from (the pilot's and the mass run's share the
    `phase4:` stamps). A site two runs carry is refused - which run's pinned texts it was written
    from would be a guess - unless every run but one deferred it (`RunSite.deferred`): a site the
    mass run held `revision-too-fresh` and a later plan took over (`plan4 --take-deferred`) is the
    later run's, the only one that can have assembled it. A site every run deferred is the last
    one's; none of them wrote it."""
    wanted = None if written is None else set(written)
    found: dict[str, RunSite] = {}
    for run_dir in run_dirs:
        for site_id, entry in index_run(run_dir, wanted).items():
            kept = found.get(site_id)
            if kept is not None and not kept.deferred and not entry.deferred:
                raise SystemExit(f"{site_id} is in two runs: {kept.batch_dir.parent} and {run_dir}")
            if kept is None or kept.deferred:
                found[site_id] = entry
    return found


def journal_quotes(
    evidence_rows: Iterable[Mapping[str, Any]], provenance: M.Provenance, site_id: str
) -> tuple[list[str] | None, str | None]:
    """The quotes of the site's last description write, checked against the provenance offsets.
    (quotes, None) or (None, why not)."""
    rows = [row for row in evidence_rows if row["row_pk"] == site_id]
    if not rows:
        return None, "no journal row of its description"
    evidence = rows[-1]["evidence"]
    sentences = evidence.get("sentences") if isinstance(evidence, Mapping) else None
    if not isinstance(sentences, list) or len(sentences) != len(provenance.sentences):
        return None, "the journal evidence does not list one quote per published sentence"
    quotes: list[str] = []
    for entry, sentence in zip(sentences, provenance.sentences, strict=True):
        if not isinstance(entry, Mapping) or not isinstance(entry.get("quote"), str):
            return None, "a journal evidence sentence carries no quote"
        if (entry.get("start"), entry.get("end")) != (sentence.start, sentence.end):
            return None, "the journal evidence names other offsets than the provenance"
        quotes.append(entry["quote"])
    return quotes, None


def reverify(
    *,
    site_ids: Iterable[str],
    lane: str,
    production: Production,
    evidence_rows: Sequence[Mapping[str, Any]],
    run: Mapping[str, RunSite],
) -> list[str]:
    """`verify4.verify_site` on each written site as production holds it, with the journal's
    quotes and the run's pinned texts."""
    deviations: list[str] = []
    for site_id in sorted(site_ids):
        row = production.rows.get(site_id)
        entry = run.get(site_id)
        if row is None or entry is None:
            deviations.append(f"REVERIFY {site_id}: not in the database read or not in the run")
            continue
        raw = row["raw_data"]
        try:
            provenance = M.Provenance.from_dict(raw[M.PROVENANCE_KEY])
            citations = tuple(M.Citation.from_dict(c) for c in raw[M.CITATIONS_KEY])
        except (KeyError, TypeError, ValueError) as exc:
            deviations.append(f"REVERIFY {site_id}: the written provenance does not read: {exc}")
            continue
        if lane == "p5":
            card = row["card_description"]
        elif provenance.card is None:
            # A card-scope hold: write4 wrote the description with `card: null` (without_card),
            # while the run's assembly.jsonl still carries the card it held back.
            card = None
        else:
            card = entry.assembly.card if entry.assembly is not None else None
        quotes, why = journal_quotes(evidence_rows, provenance, site_id)
        if quotes is None:
            deviations.append(f"REVERIFY {site_id}: {why}")
            continue
        try:
            assembly = M.Assembly(
                site_id=site_id,
                description=row["description"],
                citations=citations,
                card=card,
                provenance=provenance,
            )
        except ValueError as exc:
            deviations.append(f"REVERIFY {site_id}: production does not form an assembly: {exc}")
            continue
        store = F.EvidenceStore(entry.batch_dir / M.EVIDENCE_DIR)
        metas: dict[str, Any] = {}
        texts: dict[str, str] = {}
        for ref in provenance.sources:
            meta, text = V4.read_store(store, site_id, ref.id)
            if meta is not None:
                metas[ref.id] = meta
            if text is not None:
                texts[ref.id] = text
        for hold in V4.verify_site(
            entry.site,
            assembly,
            metas=metas,
            texts=texts,
            quotes=quotes,
            new_raw_data=raw,
            witness=V4.read_witness(store, site_id),
        ):
            deviations.append(
                f"REVERIFY {site_id} {hold.reason.value} ({hold.scope.value}): {hold.detail}"
            )
    return deviations


def invariant_deviations(
    *,
    lane: str,
    carried: Iterable[Key],
    production: Production,
    markings: Mapping[str, str] | None = None,
) -> list[str]:
    """The design's in-database invariants, as Postgres computed them in `live_sql`. `markings` (lane
    p4wc): each site's recorded old marking (the journal evidence's `marking.old`), which says what
    provenance its written text carries - a Phase-4 text's (site-list runs) and a lane-WN text's are
    not lane L's; a site without one is asked as a March text."""
    deviations: list[str] = []
    sites = sorted({key[2] for key in carried})
    for site_id in sites:
        row = production.rows[site_id]
        if lane in ("p4", "p4l") and row["desc_invariant"] is not True:
            deviations.append(
                f"INVARIANT {site_id}: desc_sha256 is not Postgres' sha256 of the description"
            )
        if lane == "p4l":
            try:
                M.LegacyProvenance.from_dict(row["raw_data"][M.PROVENANCE_KEY])
            except (KeyError, TypeError, ValueError) as exc:
                deviations.append(
                    f"INVARIANT {site_id}: the legacy provenance does not read: {exc}"
                )
        if (
            lane == "p5"
            and row["card_description"] is not None
            and row["card_invariant"] is not True
        ):
            deviations.append(
                f"INVARIANT {site_id}: card.text_sha256 is not Postgres' sha256 of the card"
            )
        if lane == "p4wc":
            deviations.extend(
                f"INVARIANT {site_id}: {problem}"
                for problem in wc4.wc_problems(
                    row["description"], row["raw_data"], marking=(markings or {}).get(site_id)
                )
            )
    return deviations


def wc_evidence_sql(pks: Sequence[str], stamp_like: str) -> str:
    """The evidence of each site's WC writes, oldest first. Both rows of one write carry the same
    evidence, and a site may write one of them alone: its raw_data (a text kept byte for byte) or
    its description (the clear of a NULL raw_data)."""
    return (
        "SELECT to_jsonb(t)::text FROM (SELECT id, row_pk, run_stamp, evidence "
        f"FROM remediation_change_log WHERE (table_name, column_name) IN "
        f"({_pairs(LANE_COLUMNS['p4wc'])}) AND row_pk IN ({lanes.sql_literals(pks)}) "
        f"AND run_stamp LIKE {lanes.sql_text(stamp_like)} "
        f"AND run_stamp NOT LIKE {lanes.sql_text('%' + ROLLBACK_SUFFIX)} ORDER BY id) t;\n"
    )


def wc_markings(evidence_rows: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """Each site's recorded marking from the evidence of its last WC write: what provenance the
    written text carries (`wc4.written_marking`: `marking.old`, or lane N's for a replacement)."""
    return {
        str(row["row_pk"]): wc4.written_marking(row["evidence"]["marking"])
        for row in sorted(evidence_rows, key=lambda row: row["id"])
    }


def wc_evidence_deviations(
    site_ids: Iterable[str], production: Production, evidence_rows: Sequence[Mapping[str, Any]]
) -> list[str]:
    """Each carried WC site as production holds it is exactly what the journal evidence of its
    last WC write composes (`wc4.evidence_problems`): the description from the decisions and the
    verified quotes, the citations, the check record."""
    deviations: list[str] = []
    for site_id in sorted(site_ids):
        rows = [row for row in evidence_rows if row["row_pk"] == site_id]
        if not rows:
            deviations.append(f"EVIDENCE {site_id}: no WC journal row of the site")
            continue
        row = production.rows[site_id]
        deviations.extend(
            f"EVIDENCE {site_id}: {problem}"
            for problem in wc4.evidence_problems(
                rows[-1]["evidence"], row["description"], row["raw_data"]
            )
        )
    return deviations


@dataclass(frozen=True)
class _Sites:
    """The one thing `T08.run` reads of a census context."""

    sites: list[dict[str, Any]]


def t08_deviations(site_ids: Iterable[str], production: Production) -> list[str]:
    sites = [
        {
            "id": site_id,
            "description": production.rows[site_id]["description"],
            "raw_data": production.rows[site_id]["raw_data"],
        }
        for site_id in sorted(site_ids)
    ]
    return [
        f"T08 {finding.site_id} {finding.test_id}: {finding.note}"
        for finding in T08.run(_Sites(sites))
    ]


# ------------------------------------------------------------------------------------------------
# 5. The boot logs (a command, through one seam)
# ------------------------------------------------------------------------------------------------


def run_command(argv: Sequence[str]) -> tuple[int, str]:
    """(exit status, stdout and stderr) of one command. The seam the tests replace."""
    proc = subprocess.run(
        list(argv), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def boot_log_deviations(
    since: str, *, host: str, command: Callable[[Sequence[str]], tuple[int, str]]
) -> list[str]:
    """production_write 3i: no card overwrite since the deploy, in either API container."""
    if not _INSTANT.fullmatch(since):
        raise SystemExit(f"--since {since!r} is not an RFC 3339 instant (docker inspect StartedAt)")
    deviations: list[str] = []
    for container in API_CONTAINERS:
        status, output = command(["ssh", host, "docker", "logs", "--since", since, container])
        if status != 0:
            deviations.append(f"BOOT LOG {container}: docker logs exited {status}")
            continue
        count = sum(OVERWRITE_LINE in line for line in output.splitlines())
        if count:
            deviations.append(f"BOOT LOG {container}: {count} '{OVERWRITE_LINE}' line(s)")
    return deviations


# ------------------------------------------------------------------------------------------------
# The command
# ------------------------------------------------------------------------------------------------


def read_plan(path: pathlib.Path) -> list[dict[str, Any]]:
    rows = lanes.read_jsonl(path)
    for number, row in enumerate(rows, 1):
        missing = [key for key in PLAN_KEYS if key not in row]
        if missing:
            raise SystemExit(f"{path}:{number}: a planned row without {missing}")
    return rows


def accept_lane(args: argparse.Namespace, run: Callable[[str], str]) -> list[str]:
    lane = args.lane
    columns = LANE_COLUMNS[lane]
    stamp_like = args.stamp_like or lanes.lane(lane).stamp_like
    planned = read_plan(pathlib.Path(args.plan))
    pks = sorted({row["pk"] for row in planned})
    production = read_production(pks, stamp_like=stamp_like, columns=columns, run=run)
    result = accept4(
        planned=planned,
        lane_links=production.lane_links,
        chains=production.chains,
        live=production.live,
        present=production.present,
        columns=columns,
        complete=args.complete,
        change_keys=production.change_keys,
        allowed=args.allow_stamp,
    )
    current = sum(write_gate4.ROUND_STAMP not in row for row in planned)
    print(
        f"lane {lane} | stamps {stamp_like} | planned rows {current} | lane journal rows "
        f"{len(production.lane_links)} | carried {len(result.carried)} | not yet written "
        f"{result.untouched} | superseded {sum(result.superseded.values())}"
    )
    if args.allow_stamp:
        print(f"allowed later: {' '.join(args.allow_stamp)}")
    for pattern, count in sorted(result.superseded.items()):
        print(f"superseded by {pattern}: {count}")
    deviations = list(result.deviations)
    written = {key[2] for key in result.carried}
    wc_rows: list[dict[str, Any]] = []
    if lane == "p4wc":
        ordered = sorted(written)
        for start in range(0, len(ordered), WINDOW):
            wc_rows += lanes.json_rows(
                run(wc_evidence_sql(ordered[start : start + WINDOW], stamp_like))
            )
        # a write that was reverted is not what the site carries: its evidence is out
        wc_rows = [row for row in wc_rows if int(row["id"]) in result.open_ids]
    deviations += invariant_deviations(
        lane=lane,
        carried=result.carried,
        production=production,
        markings=wc_markings(wc_rows),
    )
    if lane == "p4":
        written = {
            site
            for site in written
            if {("unified_sites", "description", site), ("unified_sites", "raw_data", site)}
            <= result.carried
        }
        deviations += t08_deviations(written, production)
    if lane == "p5":
        written = {
            site
            for site in written
            if production.live.get(("card_stats", "card_description", site)) is not None
        }
    if lane == "p4wc":
        deviations += wc_evidence_deviations(written, production, wc_rows)
        deviations += t08_deviations(written, production)
        print(f"re-checked {len(written)} written site(s) against their journal evidence")
    if lane in ("p4", "p5"):
        if not args.run:
            raise SystemExit(f"lane {lane} re-runs V1-V15 on the written sites: --run is required")
        evidence_rows: list[dict[str, Any]] = []
        ordered = sorted(written)
        for start in range(0, len(ordered), WINDOW):
            evidence_rows += lanes.json_rows(run(evidence_sql(ordered[start : start + WINDOW])))
        deviations += reverify(
            site_ids=written,
            lane=lane,
            production=production,
            evidence_rows=evidence_rows,
            run=index_runs((pathlib.Path(path) for path in args.run), written),
        )
        print(f"re-verified {len(written)} written site(s) with V1-V15")
    return deviations


def main(argv: list[str] | None = None) -> int:
    W.utf8_streams()
    parser = argparse.ArgumentParser(prog="verify-writes4")
    parser.add_argument("--lane", choices=sorted(LANE_COLUMNS))
    parser.add_argument("--plan", help="the lane's PLAN.jsonl (write4)")
    parser.add_argument(
        "--run",
        action="append",
        help="a Phase-4 run directory (runs/<run>); once per run the lane was written from",
    )
    parser.add_argument("--stamp-like", default=None, help="override the lane's stamp pattern")
    parser.add_argument(
        "--allow-stamp",
        action="append",
        default=[],
        help="a SQL LIKE pattern of later stamps that may change the lane's rows (repeatable), "
        "e.g. lane L's 'phase4l:%%'",
    )
    parser.add_argument("--complete", action="store_true", help="every planned row is written")
    parser.add_argument("--boot-logs", action="store_true", help="read both API boot logs")
    parser.add_argument("--since", help="the containers' StartedAt (with --boot-logs)")
    parser.add_argument("--host", default=lanes.HOST)
    args = parser.parse_args(argv)
    if args.boot_logs == bool(args.lane):
        parser.error("name exactly one of --lane and --boot-logs")

    deviations: list[str] = []
    if args.boot_logs:
        if args.since is None:
            parser.error("--boot-logs needs --since (the StartedAt recorded after the deploy)")
        deviations += boot_log_deviations(args.since, host=args.host, command=run_command)
    else:
        if args.plan is None:
            parser.error("--lane needs --plan")
        deviations += accept_lane(args, run=lambda sql: lanes.psql(sql, host=args.host))
    for line in deviations:
        print(f"  {line}")
    print(f"RESULT: {len(deviations)} deviation(s)")
    code = 1 if deviations else 0
    print(f"ACCEPT_EXIT={code}")
    return code


if __name__ == "__main__":
    sys.exit(main())
