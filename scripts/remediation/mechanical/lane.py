"""The mechanical lanes: one write path, several columns, each with its own journal identity.

`apply.py` renders, rehearses, probes and applies a plan through `apply_remediation_change()`, one
conditional UPDATE plus one journal row per planned row, all in one transaction. Nothing in that path
depends on *which* repair the plan is, except what a `Lane` names:

* the column it writes and that column's declared width (a longer value is an error, never a
  truncation - measured with `information_schema.columns` on production, 2026-09-22:
  `unified_sites.country`, `period_name` and `site_type` are all `character varying(100)`);
* the journal identity - run stamp, test id, confidence and the `change_key` prefix - so the read-back
  can count exactly this lane's rows and a reversal is a transition of its own;
* the values the lane owns (`allowed_new_values`): when it is non-empty the transaction carries a
  fourth scope guard, and the plan-side mirror a fourth check, refusing any planned value outside it;
* `premise_sql`, the live input the plan derived its value from. When it is set, every planned row
  carries that input as text and a fifth guard refuses the transaction if the row no longer holds it:
  a derived value is only right while what it was derived from is unchanged;
* `lock_timeout` and `statement_timeout`, the transaction's server-side bounds (2026-09-23). A
  client timeout or a dropped ssh channel does not stop the server: psql has the whole script on
  its stdin and runs it to the `COMMIT` after the client gave up (measured on the VPS: the remote
  psql ran the next statement 17 s after the client ssh was killed). Bounded on the server, a lock
  wait or a runaway statement raises inside the transaction instead - psql stops the script
  (exit 3) and nothing is kept, well inside the client's 900 s;
* the residual predicates the read-backs print, and the output directory;
* `write_invariant` (2026-09-26, the L5 name lane): a residual that must count 0 over the planned
  sites once their rows are written, checked *inside* the transaction, write and reversal alike -
  for a value whose correctness is a relation between cells the lane writes together (a name and
  its match key), which no guard on the old values can see.

## Two shapes: a column lane and a cell lane (2026-09-23)

A lane is a `(table, key column, value column, curated-scope predicate)`:

* **The target** (`Target`) is the table `apply_remediation_change()` writes and its key column.
  The plan's key is always a site id - `unified_sites.id`, or a table keyed by it
  (`card_stats.site_id`) - and the **curated-scope predicate** is the site's `source_id`, tested on
  `u`: the written row itself on `unified_sites`, the site the row belongs to on any other table.
* **A column lane** writes one `unified_sites` column (`column`, `max_chars`,
  `allowed_new_values`), and its records do not name it. The four lanes of 2026-09-21/22 are column
  lanes, and their statements are pinned by sha256 in `tests/remediation/test_mechanical.py`: the
  generalisation below renders them byte for byte as before.
* **A cell lane** (`cells`) writes several columns of one target in one transaction, and every
  record names its column: `card_stats` (the generator's twelve columns), `scope_status` with
  `scope_reason`, a list of journal rows to reverse. Each `Column` carries the type its planned
  text is compared in (`p.old_value::integer`), its width, the values it owns and whether its old
  value may be NULL (a column the lane *fills*, whose reversal restores the NULL).

A third shape is the **row lane** (`row_cells`, D14 of 2026-10-08, `rowlane.py`): its cells are
columns of rows that carry an id of their own - `wiki_images`, `site_content_links`,
`unified_site_names` (`ROW_TARGETS`) - and belong to a site only through `site_id`. The plan names
each cell by table, row id and column, and the site it concerns; the lane's `row_invariants` count
violations over the whole plan after the write. `dup-merge-move-<wave>` is the one row lane; its
sisters `dup-merge-retire-<wave>` and `parent-<wave>` are ordinary cell lanes with their own
survivor and parent checks (see the section "D14 and D25" below).

T05 is the country lane that was applied on 2026-09-21. Its rendering is pinned byte for byte in
`tests/remediation/test_mechanical.py` (sha256 of `APPLY.sql`/`ROLLBACK.sql` rendered from the
delivered plan), so it carries no fourth or fifth guard and no server bounds: `allowed_new_values=()`,
`premise_sql=None` and no timeouts render exactly the statement that was rehearsed and written.

A leaf module: it imports nothing from `plan.py` or `apply.py`, so both can import it. It does
import the pipeline's own vocabularies a lane owns (the period buckets, the canonical site types,
the scope vocabulary), so they are never copied, and the generated journal-row lists of
journal-reversal-3 (`reversal_3_list.py`) and of the wrong-both correction (`wrong_both_list.py`).
The card_stats lanes
live in `card_stats.py`, which imports the card generator: `resolve_lane` reaches them lazily, so
this module - and every lane that does not write card_stats - never imports the API package.
"""

from __future__ import annotations

import functools
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from prod_write import sql_literal  # noqa: F401 - the one quoting rule, re-exported for the lanes

from mechanical.reversal_3_list import JOURNAL_IDS as REVERSAL_3_JOURNAL_IDS
from mechanical.wrong_both_list import JOURNAL_IDS as WRONG_BOTH_JOURNAL_IDS
from pipeline.lyra.site_key import site_key_sql
from pipeline.normalizers.site_type import CANONICAL_TYPES
from pipeline.utils.public_sites import (
    D57_STAGED_PREFIX,  # noqa: F401 - re-exported for the lanes, beside the D50 list
    RETIRED,
    SCOPE_STATUSES,
    d57_staged,
    is_retired,
    not_retired,
)
from pipeline.utils.text import PERIOD_BUCKETS, UNDATED

_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*\Z")
#: The label is spliced into RAISE message literals: no quote (it would end the literal) and no `%`
#: (it would be read as a placeholder and consume an argument).
_LABEL = re.compile(r"^[A-Za-z0-9 _/-]+\Z")
_KEY_PREFIX = re.compile(r"^[a-z0-9-]+\Z")
#: A Postgres duration as `SET LOCAL ... = '<value>'` takes it: digits and a unit, nothing else.
_DURATION = re.compile(r"^[1-9][0-9]*(ms|s|min)\Z")


@dataclass(frozen=True)
class Residual:
    """A count the read-backs print: what the lane exists to remove, read from the database."""

    metric: str
    predicate: str


#: The tables a lane may write, each with its key column. The first two keys are a site id, which is
#: what makes the curated-scope predicate (`u.source_id`) and the journal's `site_id_ref` one rule
#: for every cell lane. The other three are keyed by a row id of their own (`ROW_TARGETS`): only a
#: **row lane** (`Lane.row_cells`, D14) writes them, and its plan names the row beside the site it
#: belongs to. `apply_remediation_change()` allows one more table (`site_external_ids`).
TARGET_KEYS = {
    "unified_sites": "id",
    "card_stats": "site_id",
    "wiki_images": "id",
    "site_content_links": "id",
    "unified_site_names": "id",
}
#: The tables keyed by a row id (an integer serial) and owned by a site through their `site_id`.
ROW_TARGETS = frozenset({"wiki_images", "site_content_links", "unified_site_names"})

#: The types a cell's planned text is cast to before it is compared with the stored value - the
#: base types of the columns the cell lanes write (read from the catalog on production,
#: 2026-09-23; `double precision` and `geometry` for `unified_sites.lat`/`lon`/`geom`, read
#: 2026-09-26: `geometry(Point,4326)`, no trigger on the table). Spliced into SQL as `::<type>`,
#: so the set is closed.
CELL_TYPES = frozenset(
    {
        "integer",
        "jsonb",
        "text",
        "character varying",
        "double precision",
        "geometry",
        "uuid",
        "boolean",
    }
)


@dataclass(frozen=True)
class Target:
    """The table a lane writes, its key column, and the alias the rendered guards give the row.

    The plan's key is always a site id. The **curated-scope predicate** is that site's
    `source_id`, read on `u`: the written row itself when the target is `unified_sites`, the site
    the written row belongs to (`u.id = p.site_id`) on any other table.
    """

    table: str
    key_column: str
    alias: str

    def __post_init__(self) -> None:
        if TARGET_KEYS.get(self.table) != self.key_column:
            raise ValueError(
                f"{self.table}.{self.key_column} is not a target: a lane writes "
                + ", ".join(f"{t}.{k}" for t, k in sorted(TARGET_KEYS.items()))
            )
        if not _IDENTIFIER.match(self.alias) or (self.alias == "u") != self.is_site:
            raise ValueError(f"{self.alias!r}: `u` is the site, and only the site")

    @property
    def is_site(self) -> bool:
        """Whether the written row is the curated site itself."""
        return self.table == "unified_sites"

    @property
    def row_keyed(self) -> bool:
        """Whether the table is keyed by a row id of its own (a row lane writes it): the plan's
        site id is then the *owner* of the row, never its key."""
        return self.table in ROW_TARGETS


UNIFIED_SITES = Target("unified_sites", "id", "u")
CARD_STATS = Target("card_stats", "site_id", "t")
WIKI_IMAGES = Target("wiki_images", "id", "w")
SITE_CONTENT_LINKS = Target("site_content_links", "id", "c")
SITE_NAMES = Target("unified_site_names", "id", "n")


@dataclass(frozen=True)
class Column:
    """One column a cell lane writes, and how its planned text meets the stored value.

    `sql_type` is the base type the plan's text is cast to in every comparison
    (`t.mystery IS DISTINCT FROM p.old_value::integer`), so a comparison is made in the column's
    own type the way `apply_remediation_change()` makes it. `max_chars` is a declared width
    (`character varying(50)`), `None` for a type without one. `clears`: the lane may write NULL
    into the column - lane WB clears the card of a site that gets none - and the reversal of such
    a clear starts from NULL (2026-09-26). `fills_null`: the stored value may be
    NULL - the lane fills an unassessed column (`scope_status`), and its reversal restores the NULL.
    `clears`: the planned value may be NULL - the lane empties the column (owner decision O6 of
    2026-09-26, "replace only with a sourced value, else empty the field"), and its reversal
    restores the value it emptied. A NULL is no value a lane owns: guard 4 never reads it.
    """

    name: str
    sql_type: str
    max_chars: int | None = None
    allowed_new_values: tuple[str, ...] = ()
    fills_null: bool = False
    clears: bool = False

    def __post_init__(self) -> None:
        if not _IDENTIFIER.match(self.name):
            raise ValueError(f"{self.name!r} is not a plain column name")
        if self.sql_type not in CELL_TYPES:
            raise ValueError(f"{self.name}: {self.sql_type!r} is not one of {sorted(CELL_TYPES)}")
        if self.max_chars is not None and self.max_chars <= 0:
            raise ValueError(f"{self.name}: the column width must be positive")
        for value in self.allowed_new_values:
            if not value or (self.max_chars is not None and len(value) > self.max_chars):
                raise ValueError(f"{self.name}: {value!r} cannot be written into {self.name}")

    def cast(self, expression: str) -> str:
        """`expression` compared in this column's type."""
        return f"{expression}::{self.sql_type}"


#: What a site invariant's RAISE says after `<label>: <count> ` - spliced into the message literal,
#: so the lane label's rule holds for it too, and it must name what is wrong.
_SAYS = re.compile(r"^[A-Za-z0-9 _/,()-]+\Z")
#: A probe value that stands for the planned site's own id: a site named as its own parent (D25) is
#: a value no list of fixed ids can hold, because it differs from plan row to plan row.
PROBE_SELF = "{self}"
#: A probe value that stands for a curated shown site near the planned site (the retire lane's
#: `scope_reason` names a survivor that passes every other check and is not the decided one): which
#: row that is depends on the plan, so `apply.cmd_probe_guards` reads one from production and
#: `apply.probe_cases` splices its id in where the placeholder stands.
PROBE_NEIGHBOUR = "{neighbour}"


@dataclass(frozen=True)
class SiteInvariant:
    """A condition every planned site must satisfy once its cells are written - checked inside the
    write's transaction, after the loop, so a violating plan is rolled back whole.

    `predicate` is SQL over the written site `u` and its plan row `p` (`p.site_id`) that is TRUE for
    a site that violates the invariant; `{plan}` stands for the plan's temp table, so a predicate
    can ask which of the site's cells are planned. It runs on the write only: a reversal restores the
    state before the write, which the invariant may never have held (one curated site carried a NULL
    `geom` on 2026-09-26). `probe_column` and `probe_values` let `--probe-guards` prove it: the probe
    writes the first probe value that is neither the cell's old nor its new value into the first
    planned cell of that column. The probe is called `invariant-<probe_name>` - its run stamp's
    suffix - and `probe_name` is the probe column unless set: two invariants that probe one column
    (the duplicate hide's three survivor checks, 2026-09-29) name their probes apart.
    """

    says: str
    predicate: str
    probe_column: str
    probe_values: tuple[str, ...]
    probe_name: str = ""

    def __post_init__(self) -> None:
        if not _SAYS.match(self.says):
            raise ValueError(f"{self.says!r} cannot be spliced into a RAISE message")
        if not self.predicate.strip() or "$$" in self.predicate:
            raise ValueError(f"{self.says}: the predicate is empty or would end the DO block")
        placeholder = len(self.probe_values) == 1 and (
            self.probe_values == (PROBE_SELF,) or PROBE_NEIGHBOUR in self.probe_values[0]
        )
        if not _IDENTIFIER.match(self.probe_column) or (
            len(self.probe_values) < 3 and not placeholder
        ):
            raise ValueError(
                f"{self.says}: a probe needs its column and three values (one differs from any "
                "old and new value), or one placeholder (the site's own id, or a neighbour)"
            )
        if self.probe_name and not _KEY_PREFIX.match(self.probe_name):
            raise ValueError(f"{self.says}: {self.probe_name!r} is not a probe name like a-b")

    @property
    def probe_suffix(self) -> str:
        """The probe's name, which ends its run stamp: `invariant-<probe_name or column>`."""
        return f"invariant-{self.probe_name or self.probe_column}"


@dataclass(frozen=True)
class RowCell:
    """One column of a row-keyed table (`ROW_TARGETS`) that a row lane writes.

    A row lane (`Lane.row_cells`, D14) writes cells of rows that carry an id of their own - the
    images and content links of a duplicate, the name row that becomes an alias. The plan names
    each cell by `(table, row id, column)` and, beside it, the site the cell concerns (the journal's
    `site_id_ref` and the curated-scope check); `column` carries the type the planned text is
    compared in, its width and the values the lane owns, exactly as a cell lane's.
    """

    table: str
    column: Column

    def __post_init__(self) -> None:
        if self.table not in ROW_TARGETS:
            raise ValueError(f"{self.table!r} is not a row-keyed table ({sorted(ROW_TARGETS)})")

    @property
    def qualified(self) -> str:
        """`table.column`: what a plan cell is looked up by."""
        return f"{self.table}.{self.column.name}"


@dataclass(frozen=True)
class RowInvariant:
    """A condition a row lane's whole write must leave true - checked inside the transaction after
    the loop (the write only; a reversal restores a state the invariant may never have held).

    `bad_sql` is the `FROM ... WHERE ...` of a `SELECT count(*) INTO bad` over the plan's temp
    table (`{plan}`): the violations it counts; `says` names what is wrong, spliced into the RAISE
    message like a site invariant's.
    `probe` names the corruption `--probe-guards` applies to prove the invariant can fail
    (`rowlane.PROBES`): a probe that the plan cannot carry is reported as not probed.
    """

    says: str
    bad_sql: str
    probe: str

    def __post_init__(self) -> None:
        if _SAYS.match(self.says) is None:
            raise ValueError(f"{self.says!r} cannot be spliced into a RAISE message")
        if "{plan}" not in self.bad_sql or "$$" in self.bad_sql:
            raise ValueError(f"{self.says}: the count must read the plan and not end the DO block")
        if not _KEY_PREFIX.match(self.probe):
            raise ValueError(f"{self.says}: {self.probe!r} is not a probe name like a-b")


def typed_case(
    cells: Sequence[Column],
    value: str,
    *,
    alias: str,
    compare: str,
    column_expr: str,
    otherwise: str,
) -> str:
    """`CASE <column> WHEN 'c' THEN <alias>.c <compare> <value>::<type> ... ELSE <otherwise> END`.

    One comparison per cell, each in its column's own type, built from the cells themselves - the
    guards (`apply.cell_case`) and a reversal's residual (`reversal_residual`) alike, so a column
    added to a lane's cells is compared everywhere at once. CASE because only CASE fixes the
    evaluation order: in an `OR` of `(column = 'mystery' AND x::integer ...)` terms Postgres may
    cast a `category_group` text to integer first and raise.
    """
    whens = "".join(
        f"\n                WHEN {sql_literal(cell.name)} THEN {alias}.{cell.name} {compare} "
        f"{cell.cast(value)}"
        for cell in cells
    )
    return f"CASE {column_expr}{whens}\n                ELSE {otherwise} END"


def _check_column_lane(lane: Lane) -> None:
    """A column lane writes one `unified_sites` column named on the lane."""
    if not _IDENTIFIER.match(lane.column):
        raise ValueError(f"{lane.column!r} is not a plain column name")
    if lane.max_chars <= 0:
        raise ValueError(f"{lane.name}: the column width must be positive")
    for value in lane.allowed_new_values:
        if not value or len(value) > lane.max_chars:
            raise ValueError(f"{lane.name}: {value!r} cannot be written into {lane.column}")
    if not lane.target.is_site or lane.reverses_journal:
        raise ValueError(
            f"{lane.name}: a column lane writes one unified_sites column; another table or a "
            "journal reversal is a cell lane (`cells`)"
        )


def _check_cell_lane(lane: Lane) -> None:
    """A cell lane names its columns in `cells` and nothing in the column lane's fields."""
    if lane.column or lane.max_chars or lane.allowed_new_values:
        raise ValueError(
            f"{lane.name}: a cell lane names its columns in `cells`, not in `column`, "
            "`max_chars` or `allowed_new_values`"
        )
    if lane.target.row_keyed or lane.row_invariants:
        raise ValueError(
            f"{lane.name}: {lane.target.table} is keyed by a row id of its own - a row lane "
            "(`row_cells`) writes it, a cell lane's plan key is a site id (and its row invariants "
            "belong to a row lane)"
        )
    names = [cell.name for cell in lane.cells]
    if len(set(names)) != len(names):
        raise ValueError(f"{lane.name}: a column appears twice in `cells`")
    for invariant in lane.site_invariants:
        if not lane.target.is_site or invariant.probe_column not in names:
            raise ValueError(
                f"{lane.name}: a site invariant reads a unified_sites row and probes one of the "
                f"lane's cells, not {invariant.probe_column!r}"
            )
    probes = [invariant.probe_suffix for invariant in lane.site_invariants]
    if len(set(probes)) != len(probes):
        raise ValueError(
            f"{lane.name}: two site invariants share one probe name ({', '.join(probes)}) - a "
            "probe's run stamp would read as the other's; set each one's probe_name"
        )


def _check_row_lane(lane: Lane) -> None:
    """A row lane names its cells in `row_cells` and nothing in the column or cell lane's fields."""
    if lane.column or lane.max_chars or lane.allowed_new_values or lane.cells:
        raise ValueError(
            f"{lane.name}: a row lane names its cells in `row_cells`, not in `column`, "
            "`max_chars`, `allowed_new_values` or `cells`"
        )
    if lane.site_invariants or lane.write_invariant is not None or lane.reverses_journal:
        raise ValueError(
            f"{lane.name}: a row lane checks `row_invariants`; site invariants, a write invariant "
            "and a journal reversal belong to a cell lane"
        )
    if lane.target is not UNIFIED_SITES:
        raise ValueError(
            f"{lane.name}: a row lane's curated-scope predicate reads unified_sites (`u`); the "
            "tables it writes are named by its `row_cells`"
        )
    names = [cell.qualified for cell in lane.row_cells]
    if len({*names}) < len(names):
        raise ValueError(f"{lane.name}: a cell appears twice in `row_cells`")
    probes = [invariant.probe for invariant in lane.row_invariants]
    if len({*probes}) < len(probes):
        raise ValueError(f"{lane.name}: two row invariants share one probe ({', '.join(probes)})")


@dataclass(frozen=True)
class Lane:
    """Everything `apply.py` needs to know about one mechanical write that is not in its rows.

    A **column lane** sets `column`, `max_chars` and `allowed_new_values`; a **cell lane** sets
    `cells` instead (see the module docstring). `target` is the table written and its key;
    `reverses_journal` makes every planned cell the exact inverse of a named journal row.
    """

    name: str
    key_prefix: str
    run_stamp: str
    test_id: str
    confidence: str
    label: str
    plan_table: str
    out_dir_name: str
    post_commit_residual: Residual
    rehearsal_residual: Residual
    column: str = ""
    max_chars: int = 0
    allowed_new_values: tuple[str, ...] = ()
    premise_sql: str | None = None
    lock_timeout: str | None = None
    statement_timeout: str | None = None
    target: Target = UNIFIED_SITES
    cells: tuple[Column, ...] = ()
    reverses_journal: bool = False
    write_invariant: Residual | None = None
    #: Conditions every planned site satisfies after the write (`SiteInvariant`); cell lanes only.
    site_invariants: tuple[SiteInvariant, ...] = ()
    #: A **row lane** (D14, 2026-10-08) writes cells of row-keyed tables (`ROW_TARGETS`) instead of
    #: columns of a site: each plan cell names `(table, row id, column)` and the site it concerns.
    row_cells: tuple[RowCell, ...] = ()
    #: Conditions the row lane's whole write leaves true (`RowInvariant`).
    row_invariants: tuple[RowInvariant, ...] = ()

    def __post_init__(self) -> None:
        """Every field that reaches SQL unquoted is checked here, once, instead of trusted."""
        if self.row_cells:
            _check_row_lane(self)
        elif self.cells:
            _check_cell_lane(self)
        else:
            if self.row_invariants:
                raise ValueError(f"{self.name}: row invariants belong to a row lane")
            if self.site_invariants:
                raise ValueError(f"{self.name}: site invariants belong to a cell lane")
            _check_column_lane(self)
        if not _IDENTIFIER.match(self.plan_table) or not self.plan_table.startswith("_"):
            raise ValueError(f"{self.plan_table!r} is not a temp-table name of the form _name")
        if not _LABEL.match(self.label):
            raise ValueError(f"{self.label!r} cannot be spliced into a RAISE message")
        if not _KEY_PREFIX.match(self.key_prefix):
            raise ValueError(f"{self.key_prefix!r} is not a change_key prefix")
        if not self.run_stamp or not self.test_id or not self.confidence:
            raise ValueError(
                f"{self.name}: a journal identity needs a stamp, a test id and a confidence"
            )
        for bound in (self.lock_timeout, self.statement_timeout):
            if bound is not None and not _DURATION.match(bound):
                raise ValueError(f"{self.name}: {bound!r} is not a duration like '10s'")
        if self.write_invariant is not None and (
            not self.cells
            or not self.target.is_site
            or not _LABEL.match(self.write_invariant.metric)
        ):
            raise ValueError(
                f"{self.name}: a write invariant belongs to a cell lane on unified_sites (its "
                "probe corrupts one cell of two written together), and its metric - spliced "
                "into the statement - is plain words"
            )

    @property
    def rollback_run_stamp(self) -> str:
        """The reversal's journal stamp: derived from the write's stamp, never equal to it."""
        return f"{self.run_stamp}-rollback"

    @property
    def probe_run_stamp(self) -> str:
        """Probes write nothing that survives; their own stamp makes a survivor visible."""
        return f"{self.run_stamp}-probe"

    @property
    def columns(self) -> tuple[str, ...]:
        """The columns this lane writes: its one column, its cells' names, or - on a row lane -
        each cell as `table.column`."""
        if self.row_cells:
            return tuple(cell.qualified for cell in self.row_cells)
        return tuple(cell.name for cell in self.cells) if self.cells else (self.column,)

    def row_cell(self, table: str | None, column: str | None) -> RowCell:
        """The row cell `table.column` - refused unless this is a row lane that owns it."""
        for cell in self.row_cells:
            if cell.table == table and cell.column.name == column:
                return cell
        raise ValueError(f"{self.name}: {table}.{column} is not a cell this lane writes")

    def row_change_key(self, table: str, row_id: str, column: str) -> str:
        """The journal's identity of one row lane cell's *write*: the cell, not the site."""
        return f"{self.key_prefix}:{table}:{row_id}:{column}"

    def row_rollback_change_key(self, table: str, row_id: str, column: str) -> str:
        """The journal's identity of one row lane cell's *reversal*."""
        return f"{self.key_prefix}-rollback:{table}:{row_id}:{column}"

    def cell(self, column: str | None) -> Column:
        """The cell spec of `column` - refused unless this is a cell lane that owns it."""
        for cell in self.cells:
            if cell.name == column:
                return cell
        raise ValueError(f"{self.name}: {column!r} is not a column this lane writes")

    def _cell_suffix(self, column: str | None) -> str:
        """`:<column>` for a cell lane's key; nothing for a column lane, whose key is the site's.

        Whether a cell lane owns the column is not decided here but where it is enforced - the
        plan-side mirror and guard 2 - so a probe can render a cell in a column the lane does not
        own and show guard 2 refusing it.
        """
        if not self.cells:
            if column not in (None, self.column):
                raise ValueError(f"{self.name}: writes {self.column}, not {column!r}")
            return ""
        if column is None:
            raise ValueError(f"{self.name}: a cell lane's key names the cell's column")
        return f":{column}"

    def change_key(self, site_id: str, column: str | None = None) -> str:
        """The journal's identity for one row's *write* (one cell's, on a cell lane).

        `change_key` names the exact transition, so the write and its reversal must not share one:
        `Georgia (country) -> Georgia` and `Georgia -> Georgia (country)` are two different
        transitions, and a single key for both makes them indistinguishable in
        `remediation_change_log` - the reversal would read as a duplicate of the write it undoes.
        """
        return f"{self.key_prefix}:{site_id}" + self._cell_suffix(column)

    def rollback_change_key(self, site_id: str, column: str | None = None) -> str:
        """The journal's identity for one row's *reversal*: G0's `-rollback` suffix, same shape."""
        return f"{self.key_prefix}-rollback:{site_id}" + self._cell_suffix(column)


# ----------------------------------------------------------------------------------- the lanes
#: The country lane applied on 2026-09-21 (35 rows, `mechanical/APPLIED.md`). The run stamp is
#: deliberately not the hero write's `2026-09-20_remediation`: the read-back counts journal rows by
#: run stamp, and a shared stamp would make "0 rows unaccounted" unprovable. The census emits
#: `T05/disambiguated` and `T05/compound`; this lane's transition is a decided write, and the finding
#: that named the row is recorded in every record's evidence - one test id for the whole run is what
#: makes the journal read-back unambiguous.
T05 = Lane(
    name="t05",
    column="country",
    max_chars=100,
    key_prefix="country-canonical",
    run_stamp="2026-09-21_mechanical-country",
    test_id="T05/country-canonical",
    confidence="authoritative",
    label="country repair",
    plan_table="_country_plan",
    out_dir_name="mechanical",
    post_commit_residual=Residual(
        "curated rows still holding a parenthetical or comma country",
        "(country LIKE '%(%)%' OR country LIKE '%,%')",
    ),
    rehearsal_residual=Residual(
        "curated rows still holding the old value",
        "(country LIKE '%(%' OR country LIKE '%,%')",
    ),
)

#: The server-side bounds of the lanes written after T05. A lane's statement changes a few hundred
#: rows through `apply_remediation_change` and finishes in well under a second; 10 s is a lock held
#: by another session (the API writing the same site), 120 s is a statement that has run away. Both
#: raise inside the transaction, so the script stops at psql exit 3 with nothing kept - the one
#: outcome `apply.py --apply` can settle as NOT COMMITTED from the journal alone.
LOCK_TIMEOUT = "10s"
STATEMENT_TIMEOUT = "120s"
#: Both as the lines a statement carries right after its `BEGIN;`, for the writers that render their
#: own statement (`gallery_audit/`, `import_hero/insert.py`; campaign of 2026-12-21).
TRANSACTION_BOUNDS = (
    f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}';\n"
    f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}';\n"
)

#: The United Kingdom's parts, spelled by region (owner decision B9, 2026-09-21). The lane owns the
#: four Natural Earth geo units of the United Kingdom and nothing else, and every row's value is
#: derived from its own point: `premise_sql` is that point as the database prints it.
UK_PARTS = Lane(
    name="uk-parts",
    column="country",
    max_chars=100,
    key_prefix="country-uk-part",
    run_stamp="2026-09-22_mechanical-uk-parts",
    test_id="B9/uk-country-part",
    confidence="authoritative",
    label="UK country part",
    plan_table="_uk_part_plan",
    out_dir_name="mechanical_uk",
    post_commit_residual=Residual(
        "curated rows still spelled as the whole United Kingdom",
        "country IN ('United Kingdom', 'UK', 'Great Britain')",
    ),
    rehearsal_residual=Residual(
        "curated rows still spelled as the whole United Kingdom",
        "country IN ('United Kingdom', 'UK', 'Great Britain')",
    ),
    allowed_new_values=("England", "Northern Ireland", "Scotland", "Wales"),
    premise_sql="u.lat::text || ',' || u.lon::text",
    lock_timeout=LOCK_TIMEOUT,
    statement_timeout=STATEMENT_TIMEOUT,
)


# ------------------------------------------------------------------------------- the read-backs
def written_where(lane: Lane) -> str:
    """Where a lane's journal rows belong, in words: `unified_sites.country`, or a cell lane's
    `card_stats.(mystery, rarity_tier)`, or a row lane's `table.column` list."""
    if lane.row_cells:
        return ", ".join(lane.columns)
    if not lane.cells:
        return f"unified_sites.{lane.column}"
    return f"{lane.target.table}.({', '.join(lane.columns)})"


def outside(lane: Lane, prefix: str = "") -> str:
    """SQL: a journal row (its columns prefixed with `prefix`) that is none of this lane's cells."""
    if lane.row_cells:
        listed = ", ".join(sql_literal(column) for column in lane.columns)
        return f"({prefix}table_name || '.' || {prefix}column_name NOT IN ({listed}))"
    if not lane.cells:
        return (
            f"({prefix}table_name <> 'unified_sites' OR {prefix}column_name <> "
            f"{sql_literal(lane.column)})"
        )
    listed = ", ".join(sql_literal(column) for column in lane.columns)
    return (
        f"({prefix}table_name <> {sql_literal(lane.target.table)} OR {prefix}column_name "
        f"NOT IN ({listed}))"
    )


def journal_readback(lane: Lane, extra: Sequence[tuple[str, str]]) -> str:
    """The read-only verification of a lane, before and after its write: the same text both times.

    Every lane gets the journal metrics that make its write accountable - rows for its run stamp,
    test id and rollback stamp, and the three ways a row can land where it must not (another column,
    a non-curated row, another site's `site_id_ref`). `extra` is the lane's own measure of the data:
    `(metric, "FROM ... WHERE ...")` pairs, each counted.

    Ordered by metric, like T05's `VERIFY_SQL`: a `UNION ALL` has no order of its own (read on
    production 2026-09-22, the metrics came back scrambled), and the before and after runs of
    `--apply` must be comparable line by line.
    """
    stamp = sql_literal(lane.run_stamp)
    # A row lane's journal rows are keyed by the row of another table; the site they concern is
    # their `site_id_ref`, which is therefore the curated-scope read (and never the row key).
    row_whose = (
        (
            "journal rows for this run on non-curated sites",
            "FROM remediation_change_log l LEFT JOIN unified_sites u ON u.id = l.site_id_ref "
            f"WHERE l.run_stamp = {stamp} AND (u.id IS NULL OR u.source_id <> 'ancient_nerds')",
        ),
        (
            "journal rows for this run with no site_id_ref",
            f"FROM remediation_change_log WHERE run_stamp = {stamp} AND site_id_ref IS NULL",
        ),
    )
    site_whose = (
        (
            "journal rows for this run on non-curated rows",
            "FROM remediation_change_log l LEFT JOIN unified_sites u ON u.id::text = l.row_pk "
            f"WHERE l.run_stamp = {stamp} AND (u.id IS NULL OR u.source_id <> 'ancient_nerds')",
        ),
        (
            "journal rows for this run with a site_id_ref of another site",
            f"FROM remediation_change_log WHERE run_stamp = {stamp} "
            "AND site_id_ref::text IS DISTINCT FROM row_pk",
        ),
    )
    whose = row_whose if lane.row_cells else site_whose
    metrics: list[tuple[str, str]] = [
        ("curated sites", "FROM unified_sites WHERE source_id = 'ancient_nerds'"),
        *extra,
        (
            "journal rows for this run stamp",
            f"FROM remediation_change_log WHERE run_stamp = {stamp}",
        ),
        (
            "journal rows for this test id",
            f"FROM remediation_change_log WHERE test_id = {sql_literal(lane.test_id)}",
        ),
        (
            "journal rows for the rollback stamp",
            f"FROM remediation_change_log WHERE run_stamp = {sql_literal(lane.rollback_run_stamp)}",
        ),
        (
            f"journal rows for this run outside {written_where(lane)}",
            f"FROM remediation_change_log WHERE run_stamp = {stamp} AND {outside(lane)}",
        ),
        *whose,
    ]
    body = "\nUNION ALL\n".join(
        f"SELECT {sql_literal(metric)} AS metric, count(*)::text AS value\n  {source}"
        for metric, source in metrics
    )
    return (
        "-- Read-only. The same text before and after the apply.\n\\pset footer off\n"
        + body
        + "\nORDER BY 1;\n"
    )


def _country_rows(values: Sequence[str]) -> list[tuple[str, str]]:
    return [
        (
            f"rows country = {value!r}",
            "FROM unified_sites WHERE source_id = 'ancient_nerds' "
            f"AND country = {sql_literal(value)}",
        )
        for value in values
    ]


#: The UK lane's read-back (not named like apply.py's T05 statement on purpose: the mutation sweep
#: pins that one by its assignment text). The spellings are the British-Isles family measured on
#: 2026-09-22; card_stats.civilization is the named residual, as in T05.
UK_PARTS_READBACK = journal_readback(
    UK_PARTS,
    [
        *_country_rows(
            ("Ireland", "Northern Ireland", "United Kingdom", "England", "Scotland", "Wales")
        ),
        (
            "journal rows for this run with old value 'Ireland'",
            f"FROM remediation_change_log WHERE run_stamp = {sql_literal(UK_PARTS.run_stamp)} "
            "AND old_value = 'Ireland'",
        ),
        (
            "journal rows for this run with old value 'United Kingdom'",
            f"FROM remediation_change_log WHERE run_stamp = {sql_literal(UK_PARTS.run_stamp)} "
            "AND old_value = 'United Kingdom'",
        ),
        (
            "phase-3 country rows superseded by this run",
            "FROM remediation_change_log p WHERE p.run_stamp LIKE 'phase3:%' "
            "AND p.table_name = 'unified_sites' AND p.column_name = 'country' AND EXISTS ("
            "SELECT 1 FROM remediation_change_log l WHERE l.row_pk = p.row_pk "
            f"AND l.column_name = 'country' AND l.run_stamp = {sql_literal(UK_PARTS.run_stamp)} "
            "AND l.id > p.id)",
        ),
        (
            "card_stats rows whose civilization differs from the site country",
            "FROM card_stats cs JOIN unified_sites u ON u.id = cs.site_id "
            "WHERE u.source_id = 'ancient_nerds' AND cs.civilization IS DISTINCT FROM u.country",
        ),
    ],
)


def bucket_case(column: str = "period_start", *, yearless: str | None = UNDATED) -> str:
    """`categorize_period` as a SQL expression, built from the table it walks (upper bounds only).

    The same rule as the pipeline function and the frontend's `categorizePeriod`: the first bucket
    is open below, the last open above. A row with **no year** answers `yearless`, the owner's
    residue label (`UNDATED`), because the column is `period_name` and the owner's rule of 2026-10-04
    says a curated site that nothing dates carries a visible entry rather than nothing: the label is
    the bucket of the year, or `Undated` when there is no year. This is the one place that rule is
    stated, so every lane that checks a period label checks it - `categorize_period` itself still
    answers `None`, because it answers "which bucket is this year in".

    `yearless=None` renders `THEN NULL` instead. That is the `period-name` lane's own rendering of
    2026-09-22, and it is passed only by `_PERIOD_NAME_AS_APPLIED`, which freezes the predicate a
    delivered statement was applied under. Every lane that runs today leaves the default in place.
    """
    whens = " ".join(
        f"WHEN {column} < {hi} THEN {sql_literal(label)}" for label, _lo, hi in PERIOD_BUCKETS[:-1]
    )
    return (
        f"(CASE WHEN {column} IS NULL THEN {sql_literal(yearless) if yearless else 'NULL'} "
        f"{whens} ELSE {sql_literal(PERIOD_BUCKETS[-1][0])} END)"
    )


_PERIOD_MISMATCH = Residual(
    "curated rows whose period_name is not the bucket of period_start, or not Undated where there is none",
    f"period_name IS DISTINCT FROM {bucket_case()}",
)

#: The `period-name` lane's residual **as it was applied on 2026-09-22**: a curated row's label was
#: the bucket of its year, and a row with no year carried no label at all. Frozen deliberately. The
#: applied statement, its undo, the rehearsal and the probes are pinned byte for byte
#: (`test_mechanical.py`), and the evidence in the delivered plan quotes them - so this lane has to
#: render what it rendered, whatever the rule became afterwards.
#:
#: The owner's residue rung (2026-10-04) makes a yearless row carry `Undated`. That is a *later*
#: rule with its own lanes and its own stamps (`residue_period.py`), and backdating it here would
#: turn the delivered artifacts into claims about a statement that was never executed. The live rule
#: stays `_PERIOD_MISMATCH` above, and every lane that runs today uses that one.
_PERIOD_NAME_AS_APPLIED = Residual(
    "curated rows whose period_name is not the bucket of period_start",
    f"period_name IS DISTINCT FROM {bucket_case(yearless=None)}",
)

#: Phase 6 item 2 (2026-09-22): `period_name` re-derived from `period_start` wherever the two
#: disagree - the gold standard's own rule (`GOLD_STANDARD.md:79`: "equals
#: categorize_period(period_start)"). Phase 3 corrected 389 `period_start` values and left 219 of
#: their labels in another bucket. The lane owns the nine bucket labels and nothing else, and every
#: write is conditioned on the `period_start` it was derived from.
PERIOD_NAME = Lane(
    name="period-name",
    column="period_name",
    max_chars=100,
    key_prefix="period-name-bucket",
    run_stamp="2026-09-22_mechanical-period-name",
    test_id="P6/period-name-bucket",
    confidence="authoritative",
    label="period_name derivation",
    plan_table="_period_name_plan",
    out_dir_name="mechanical_period_name",
    post_commit_residual=_PERIOD_NAME_AS_APPLIED,
    rehearsal_residual=_PERIOD_NAME_AS_APPLIED,
    allowed_new_values=tuple(label for label, _lo, _hi in PERIOD_BUCKETS),
    premise_sql="u.period_start::text",
    lock_timeout=LOCK_TIMEOUT,
    statement_timeout=STATEMENT_TIMEOUT,
)

PERIOD_NAME_READBACK = journal_readback(
    PERIOD_NAME,
    [
        (
            _PERIOD_MISMATCH.metric,
            f"FROM unified_sites WHERE source_id = 'ancient_nerds' AND {_PERIOD_MISMATCH.predicate}",
        ),
        (
            "curated rows with period_name '> 1500 AD'",
            "FROM unified_sites WHERE source_id = 'ancient_nerds' AND period_name = '> 1500 AD'",
        ),
        (
            "curated rows whose period_name is neither the bucket of a year nor Undated without one",
            "FROM unified_sites WHERE source_id = 'ancient_nerds' "
            f"AND period_start IS NULL AND period_name IS DISTINCT FROM {sql_literal(UNDATED)}",
        ),
        (
            "journal rows for this run whose value is not the row's bucket",
            "FROM remediation_change_log l JOIN unified_sites u ON u.id::text = l.row_pk "
            f"WHERE l.run_stamp = {sql_literal(PERIOD_NAME.run_stamp)} "
            f"AND l.new_value IS DISTINCT FROM {bucket_case('u.period_start')}",
        ),
    ],
)

#: The owner's residue rung (2026-10-04) as a lane family, one lane per scope and wave:
#: `period-label-undated-<wave>` writes `Undated` on the rows that carry no year at all, and
#: `period-label-bucket-<wave>` re-derives a label that contradicts the year it sits on. Two scopes
#: and not one, because a crash between them must leave no half-written state and each stamp covers
#: exactly one rule; `residue_period.py` builds them, `resolve_lane` finds them by name.
PERIOD_LABEL_LANE = re.compile(r"^period-label-(undated|bucket)-(\d{4}-\d{2}-\d{2}[a-z]?)\Z")
PERIOD_LABEL_TEST_ID = "period-label/residue"
#: The live input a period label is derived from: the site's own year, or - for the residue rung -
#: the **absence** of one. Guard 5 compares this as text, and `u.period_start::text` is NULL on a
#: yearless row, which a plan refuses as a missing premise; naming the absence is what lets the
#: `undated` lane condition its write at all, and it makes the guard mean what it says: if a year
#: appears between the plan and the apply, the row no longer holds `no period_start` and the write
#: is refused rather than labelling a dated site `Undated`.
PERIOD_LABEL_PREMISE = (
    "CASE WHEN u.period_start IS NULL THEN 'no period_start' ELSE u.period_start::text END"
)


#: What a `site_type` value that is *not a site type* looks like, measured on the phase-3 writes of
#: 2026-09-21/22: a lowercase snake_case marker a program emitted (`suspect_modern`, twice) and the
#: model's own statement that no type fits (`Grave (burial site) — not representable`). No canonical
#: type matches either (pinned by a test), so the shape alone cannot misread a real type.
NOT_A_TYPE_MARKER = r"^[a-z0-9]+(_[a-z0-9]+)+$"
NOT_A_TYPE_PHRASE = "not representable"

_NOT_A_TYPE = Residual(
    "curated rows whose site_type is a marker token or a model refusal",
    f"(site_type ~ {sql_literal(NOT_A_TYPE_MARKER)} "
    f"OR site_type ILIKE {sql_literal('%' + NOT_A_TYPE_PHRASE + '%')})",
)

#: Phase 6 item 1 (2026-09-22): phase 3 wrote three values into `site_type` that are not site types
#: and are live in page titles. The lane restores the value each of those writes replaced - the
#: journal's `old_value` - and owns the canonical types only (`pipeline/normalizers/site_type.py`).
SITE_TYPE_SHAPE = Lane(
    name="site-type-shape",
    column="site_type",
    max_chars=100,
    key_prefix="site-type-shape",
    run_stamp="2026-09-22_mechanical-site-type-shape",
    test_id="P6/site-type-shape",
    confidence="authoritative",
    label="site_type shape repair",
    plan_table="_site_type_plan",
    out_dir_name="mechanical_site_type",
    post_commit_residual=_NOT_A_TYPE,
    rehearsal_residual=_NOT_A_TYPE,
    allowed_new_values=tuple(CANONICAL_TYPES),
    lock_timeout=LOCK_TIMEOUT,
    statement_timeout=STATEMENT_TIMEOUT,
)

SITE_TYPE_SHAPE_READBACK = journal_readback(
    SITE_TYPE_SHAPE,
    [
        (
            _NOT_A_TYPE.metric,
            f"FROM unified_sites WHERE source_id = 'ancient_nerds' AND {_NOT_A_TYPE.predicate}",
        ),
        (
            "curated rows whose site_type is outside the canonical list",
            "FROM unified_sites WHERE source_id = 'ancient_nerds' AND (site_type IS NULL OR "
            "site_type NOT IN (" + ", ".join(sql_literal(t) for t in CANONICAL_TYPES) + "))",
        ),
        (
            "journal rows for this run whose value is not canonical",
            f"FROM remediation_change_log WHERE run_stamp = {sql_literal(SITE_TYPE_SHAPE.run_stamp)} "
            "AND new_value NOT IN (" + ", ".join(sql_literal(t) for t in CANONICAL_TYPES) + ")",
        ),
    ],
)


# ------------------------------------------------------------------------ the scope lane (E4)
def country_key_sql(prefix: str = "") -> str:
    """SQL: `pipeline.normalizers.dates.country_key` - the text after the country's last comma,
    spaces trimmed, lower-cased. `rtrim(c, replace(c, ',', ''))` strips from the right every
    character but the comma, which leaves the value up to its last comma (or '' without one);
    replacing that prefix by '' leaves the last part. Portable: PostgreSQL and SQLite read `rtrim`
    and `replace` alike (the equivalence test runs the rendered SQL in SQLite)."""
    c = f"{prefix}country"
    return f"lower(trim(replace({c}, rtrim({c}, replace({c}, ',', '')), '')))"


def in_oceania_sql(prefix: str = "") -> str:
    """SQL: the row lies in Oceania - `pipeline.normalizers.dates.in_oceania`, rendered from the
    same lists: its `country_key` is one of `OCEANIA_COUNTRIES`, or it names a state of
    `OCEANIA_PARTS` and its point lies in one of that state's Pacific boxes (edges included)."""
    from pipeline.normalizers.dates import OCEANIA_COUNTRIES, OCEANIA_PARTS

    p = prefix
    country = country_key_sql(p)
    listed = ", ".join(sql_literal(name) for name in sorted(OCEANIA_COUNTRIES))
    parts = " OR ".join(
        f"({country} = {sql_literal(state)} AND {p}lon BETWEEN {lon_min} AND {lon_max} "
        f"AND {p}lat BETWEEN {lat_min} AND {lat_max})"
        for state, boxes in sorted(OCEANIA_PARTS.items())
        for lon_min, lat_min, lon_max, lat_max in boxes
    )
    return f"({country} IN ({listed}) OR {parts})"


def outside_e3_window(prefix: str = "", *, before_o7: bool = False) -> str:
    """SQL: the row's date lies past the E3 cutoff of its region - `passes_e3_cutoff()` negated.

    The rule the delivered scope lanes ran with; the rule in force is the label rule D58
    (`outside_label_window`).

    Built from the project's own rule and constants (`pipeline/normalizers/dates.py`), never
    re-typed: the date is `period_end or period_start` (Python's `or`, so a 0 `period_end` falls
    through too), the region is `e3_region`'s - Oceania (`in_oceania_sql`), then the longitude
    window of the Americas, then the rest of the world - and a row without a date or a longitude
    is never outside (the function includes it). `prefix` qualifies the columns (`u.`).

    `before_o7=True` renders the rule as it stood until the owner's decision O7 (2026-09-26,
    Oceania through 1500 AD): the longitude window alone. The scope-e4 lane was rehearsed and
    applied on 2026-09-25 with that text in its residual, and its committed APPLY.sql and
    ROLLBACK.sql must stay what its plan renders (`tests/remediation/test_mechanical.py`,
    `TestTheDeliveredLanes`), so it keeps it.
    """
    p = prefix
    date = (
        f"(CASE WHEN {p}period_end IS NOT NULL AND {p}period_end <> 0 THEN {p}period_end "
        f"ELSE {p}period_start END)"
    )
    cutoff = e3_cutoff_sql(p, before_o7=before_o7)
    return f"({p}lon IS NOT NULL AND {date} > {cutoff})"


def e3_cutoff_sql(prefix: str = "", *, before_o7: bool = False) -> str:
    """SQL: the E3 cutoff year of the row's region - `E3_CUTOFFS[e3_region(row)]`, Oceania first,
    then the longitude window of the Americas, then the rest of the world. Only meaningful for a
    row with a longitude (`e3_region` has no region without one); `before_o7` as in
    `outside_e3_window`."""
    from pipeline.normalizers.dates import (
        AMERICAS_LON_MAX,
        AMERICAS_LON_MIN,
        DATE_CUTOFF_AMERICAS,
        DATE_CUTOFF_OCEANIA,
        DATE_CUTOFF_REST_OF_WORLD,
    )

    p = prefix
    oceania = "" if before_o7 else f"WHEN {in_oceania_sql(p)} THEN {DATE_CUTOFF_OCEANIA} "
    return (
        f"(CASE {oceania}WHEN {p}lon BETWEEN {AMERICAS_LON_MIN} AND {AMERICAS_LON_MAX} "
        f"THEN {DATE_CUTOFF_AMERICAS} ELSE {DATE_CUTOFF_REST_OF_WORLD} END)"
    )


def _boxes_sql(
    prefix: str, parts: Mapping[str, tuple[tuple[float, float, float, float], ...]]
) -> str:
    """SQL: the row names a state of `parts` and its point lies in one of that state's boxes
    (edges included) - the box half of `in_oceania` and `in_medieval_old_world`."""
    p = prefix
    country = country_key_sql(p)
    return " OR ".join(
        f"({country} = {sql_literal(state)} AND {p}lon BETWEEN {lon_min} AND {lon_max} "
        f"AND {p}lat BETWEEN {lat_min} AND {lat_max})"
        for state, boxes in sorted(parts.items())
        for lon_min, lat_min, lon_max, lat_max in boxes
    )


def in_medieval_old_world_sql(prefix: str = "") -> str:
    """SQL: the row lies in the medieval Old World - `pipeline.normalizers.dates.
    in_medieval_old_world`, rendered from the same lists: its `country_key` is one of
    `MEDIEVAL_OLD_WORLD_COUNTRIES` and its point lies in no `NON_EUROPEAN_PARTS` box of that state
    (a row without a point lies in none, so its country decides - `coalesce` makes the unknown box
    test false, as the Python rule reads it)."""
    from pipeline.normalizers.dates import MEDIEVAL_OLD_WORLD_COUNTRIES, NON_EUROPEAN_PARTS

    listed = ", ".join(sql_literal(name) for name in sorted(MEDIEVAL_OLD_WORLD_COUNTRIES))
    return (
        f"({country_key_sql(prefix)} IN ({listed}) "
        f"AND NOT coalesce(({_boxes_sql(prefix, NON_EUROPEAN_PARTS)}), false))"
    )


def in_rest_of_world_sql(prefix: str = "") -> str:
    """SQL: the row's country is positively of the rest of the world - `pipeline.normalizers.
    dates.in_rest_of_world`, rendered from the same lists: its `country_key` is one of
    `REST_OF_WORLD_COUNTRIES`, or its point lies in a `NON_EUROPEAN_PARTS` box of the medieval
    Old World state it names (`coalesce`: a row without a point lies in no box)."""
    from pipeline.normalizers.dates import NON_EUROPEAN_PARTS, REST_OF_WORLD_COUNTRIES

    listed = ", ".join(sql_literal(name) for name in sorted(REST_OF_WORLD_COUNTRIES))
    return (
        f"({country_key_sql(prefix)} IN ({listed}) "
        f"OR coalesce(({_boxes_sql(prefix, NON_EUROPEAN_PARTS)}), false))"
    )


def _window_date_sql(prefix: str) -> str:
    """SQL: `dates.window_date` - `period_end` unless it is NULL or 0, else `period_start`."""
    p = prefix
    return (
        f"(CASE WHEN {p}period_end IS NOT NULL AND {p}period_end <> 0 THEN {p}period_end "
        f"ELSE {p}period_start END)"
    )


def label_cutoff_sql(prefix: str = "") -> str:
    """SQL: the cutoff of the row's region under the label rule D58 (`dates.scope_region`,
    `dates.LABEL_CUTOFFS`) - Oceania, the Americas' longitude window, the rest of the world by a
    recognised country (`in_rest_of_world_sql`), else 500 AD: the medieval Old World and the
    unplaced Old World (no country, or one no list recognises) share the `ELSE`, as they share
    the cutoff (the SQLite equivalence test holds the two renderings equal row for row)."""
    from pipeline.normalizers.dates import (
        AMERICAS,
        AMERICAS_LON_MAX,
        AMERICAS_LON_MIN,
        LABEL_CUTOFFS,
        MEDIEVAL_OLD_WORLD,
        OCEANIA,
        REST_OF_WORLD,
    )

    p = prefix
    return (
        f"(CASE WHEN {in_oceania_sql(p)} THEN {LABEL_CUTOFFS[OCEANIA]} "
        f"WHEN {p}lon BETWEEN {AMERICAS_LON_MIN} AND {AMERICAS_LON_MAX} "
        f"THEN {LABEL_CUTOFFS[AMERICAS]} "
        f"WHEN {in_rest_of_world_sql(p)} THEN {LABEL_CUTOFFS[REST_OF_WORLD]} "
        f"ELSE {LABEL_CUTOFFS[MEDIEVAL_OLD_WORLD]} END)"
    )


def outside_label_window(prefix: str = "") -> str:
    """SQL: the row's date lies past the cutoff of its region under the owner's label rule (D58,
    2026-10-24) - `passes_date_cutoff()` negated, rendered from the same lists and constants
    (`pipeline/normalizers/dates.py`), never re-typed. A row without a date or a longitude is
    never outside: the function includes it. `prefix` qualifies the columns (`u.`)."""
    p = prefix
    return (
        f"({p}lon IS NOT NULL AND coalesce({_window_date_sql(p)} > {label_cutoff_sql(p)}, false))"
    )


def label_borderline_sql(prefix: str = "") -> str:
    """SQL: `dates.label_borderline` - the row has a point, is dated after 500 AD and through 1500
    AD, and its country is one of `LABEL_BORDERLINE_COUNTRIES` (none of which is Oceania's or the
    medieval Old World's): the label, not the region, decides it."""
    from pipeline.normalizers.dates import (
        LABEL_BORDERLINE_COUNTRIES,
        LABEL_CUTOFF_MEDIEVAL_OLD_WORLD,
        LABEL_CUTOFF_REST_OF_WORLD,
    )

    p = prefix
    date = _window_date_sql(p)
    listed = ", ".join(sql_literal(name) for name in sorted(LABEL_BORDERLINE_COUNTRIES))
    return (
        f"({p}lon IS NOT NULL AND {date} > {LABEL_CUTOFF_MEDIEVAL_OLD_WORLD} "
        f"AND {date} <= {LABEL_CUTOFF_REST_OF_WORLD} AND {country_key_sql(p)} IN ({listed}))"
    )


def label_open_question_sql(prefix: str = "") -> str:
    """SQL: `dates.label_open_question` - the owner's open question on Islamic Europe holds the
    row: it has a point, is dated after 500 AD and through 1500 AD, lies in the medieval Old World
    (outside the Americas' window: no Oceania state is one of these) and names Spain, Portugal or
    Malta (`ISLAMIC_EUROPE_COUNTRIES`) or lies on Sicily (`ISLAMIC_EUROPE_PARTS`)."""
    from pipeline.normalizers.dates import (
        AMERICAS_LON_MAX,
        AMERICAS_LON_MIN,
        ISLAMIC_EUROPE_COUNTRIES,
        ISLAMIC_EUROPE_PARTS,
        LABEL_CUTOFF_MEDIEVAL_OLD_WORLD,
        LABEL_CUTOFF_REST_OF_WORLD,
    )

    p = prefix
    date = _window_date_sql(p)
    listed = ", ".join(sql_literal(name) for name in sorted(ISLAMIC_EUROPE_COUNTRIES))
    return (
        f"({p}lon IS NOT NULL AND {date} > {LABEL_CUTOFF_MEDIEVAL_OLD_WORLD} "
        f"AND {date} <= {LABEL_CUTOFF_REST_OF_WORLD} "
        f"AND NOT ({p}lon BETWEEN {AMERICAS_LON_MIN} AND {AMERICAS_LON_MAX}) "
        f"AND {in_medieval_old_world_sql(p)} "
        f"AND ({country_key_sql(p)} IN ({listed}) "
        f"OR coalesce(({_boxes_sql(p, ISLAMIC_EUROPE_PARTS)}), false)))"
    )


#: D50 (owner, 2026-10-19): the retired "mystery" sites "all return as disputed sites ... each
#: description states the scholarly position and the claim, both sourced; no card or page asserts
#: the claim". The six the scope review retired as natural formations on 2026-09-30
#: (`2026-09-30_mechanical-scope-review`, read on production 2026-10-24), by id. The dispute screen
#: and lane E ask them although they are retired (`wc/disputes.py`, `wc/cli.py`), and the scope
#: lane shows them again only once their description is a lane-E dispute enrichment
#: (`identity_lanes.scope_unretire_lane`).
D50_DISPUTED_SITES: Mapping[str, str] = {
    "01296632-a2a1-4610-a4a9-d0c3be77b788": "Yonaguni Monument",
    "0fd636ac-1a80-4a77-b9d0-a065ae811656": "Bosnian Pyramid of the Moon",
    "3c466fde-b751-4065-8de2-bd5c9280afe5": "Bosnian Pyramid of the Sun",
    "84b456ff-0b44-4d75-92a4-5cbe22026b95": "Richat Structure",
    "8df8659c-49be-4a66-b25a-ecbf96541515": "Bosnian Pyramid of Love",
    "c8d2c13e-fd9a-466c-9fdc-fc26ee798ded": "Baltic Sea Anomaly",
}
#: The reason the un-retire writes for a D50 site (`identity_lanes.scope_unretire_lane`).
D50_REASON_PREFIX = "D50 disputed site (owner, 2026-10-19): "


def d50_site_sql(alias: str = "u") -> str:
    """SQL: the row is one of `D50_DISPUTED_SITES`."""
    listed = ", ".join(sql_literal(site_id) for site_id in sorted(D50_DISPUTED_SITES))
    return f"CAST({alias}.id AS text) IN ({listed})"


def d57_staged_sql(alias: str = "u") -> str:
    """SQL: the row is a staged D57 insert - the other retired rows a lane may be asked to work on.

    Orchestrator decision O12 (2026-11-10): the insert lane (`insert_site/`) writes its rows hidden,
    `retired` with a reason that begins `D57_STAGED_PREFIX`; the description and picture lanes work
    on them while they are hidden, and the scope lane shows each once it holds both. The prefix and
    the spelling are `pipeline.utils.public_sites`' own, because IndexNow reads them in the Lyra
    image; the lanes take both from here."""
    return d57_staged(alias)


#: D84 (owner, 2026-11-05) with D149 (owner, 2026-11-10): the Baltic Sea Anomaly lies in
#: international waters. Its `country` is empty, it has no country page and no `/sites/` route
#: ("Globe only: no route without a country"). By site id, the name and the country it held (read
#: on production 2026-11-11: 'Baltic Sea', written by no journalled lane). A `country-d84-<wave>`
#: lane empties the cell (`identity_lanes.country_d84_lane`, `country_d84.py`), and the un-retire
#: shows such a site only without a country (`identity_lanes.unretire_violation_sql`,
#: `scope_unretire.py`).
D84_NO_COUNTRY_SITES: Mapping[str, tuple[str, str]] = {
    "c8d2c13e-fd9a-466c-9fdc-fc26ee798ded": ("Baltic Sea Anomaly", "Baltic Sea"),
}


def d84_site_sql(alias: str = "u") -> str:
    """SQL: the row is one of `D84_NO_COUNTRY_SITES`."""
    listed = ", ".join(sql_literal(site_id) for site_id in sorted(D84_NO_COUNTRY_SITES))
    return f"CAST({alias}.id AS text) IN ({listed})"


#: The scope lanes that retire (`scope-review-<wave>`, `scope-window-<wave>`) never retire a D50
#: site: D50 shows them as disputed, and the question that retired them on 2026-09-30 (natural
#: formation, no site) would retire them again. The second leg - no site of these lanes leaves with
#: a D50 reason, which only the un-retire writes - is what `--probe-guards` corrupts: a probe
#: cannot plant a D50 site into a plan, it can write a D50 reason into the first planned one.
D50_NOT_RETIRED = SiteInvariant(
    says="planned site(s) retired although D50 shows them as disputed, or given a D50 reason",
    predicate=(
        f"(u.scope_status = 'retired' AND {d50_site_sql('u')}) "
        f"OR u.scope_reason LIKE {sql_literal(D50_REASON_PREFIX + '%')}"
    ),
    probe_column="scope_reason",
    probe_values=(
        D50_REASON_PREFIX + "probe one",
        D50_REASON_PREFIX + "probe two",
        D50_REASON_PREFIX + "probe three",
    ),
)

#: The D58 window's residual: what the scope-window and scope-unretire lanes read back.
UNDECIDED_OUTSIDE_LABEL_WINDOW = Residual(
    "curated rows outside the D58 label window with no scope decision",
    f"{outside_label_window()} AND scope_status IS NULL",
)


_UNDECIDED_OUT_OF_WINDOW = Residual(
    "curated rows outside the E3 window with no scope decision",
    f"{outside_e3_window(before_o7=True)} AND scope_status IS NULL",
)

#: A duplicate is retired with the reason `duplicate_of:<survivor id>` (`scope.py`, rule c), and two
#: curated rows are one site only within 100 m (the scope lane's rule; the owner-case list's 2 km is
#: `bcases.classify.DUP_MAX_M`). Here, not in `scope.py`: the duplicate hide of HUMAN_ONLY Nr. 7
#: (below) renders both into its guards, and this module imports no planner.
DUPLICATE_PREFIX = "duplicate_of:"
DUPLICATE_METRES = 100


def scope_status_counts() -> list[tuple[str, str]]:
    """The read-back rows every scope lane prints: the curated rows per `scope_status`, NULL too."""
    return [
        (
            f"curated rows with scope_status {status}",
            "FROM unified_sites WHERE source_id = 'ancient_nerds' AND "
            + (
                "scope_status IS NULL"
                if status == "NULL"
                else f"scope_status = {sql_literal(status)}"
            ),
        )
        for status in ("NULL", *SCOPE_STATUSES)
    ]


#: The retired duplicates, and those whose survivor is gone from view - read back by every lane
#: that retires a duplicate.
RETIRED_DUPLICATES = Residual(
    "curated rows retired as a duplicate",
    f"{is_retired()} AND scope_reason LIKE {sql_literal(DUPLICATE_PREFIX + '%')}",
)
_DUPLICATE_SURVIVOR_GONE = (
    "retired duplicates whose survivor is retired or not curated",
    "FROM unified_sites d WHERE d.source_id = 'ancient_nerds' AND d.scope_status = "
    "'retired' AND d.scope_reason LIKE 'duplicate_of:%' AND NOT EXISTS (SELECT 1 FROM "
    "unified_sites s WHERE s.id::text = substring(d.scope_reason from 14 for 36) AND "
    "s.source_id = 'ancient_nerds' AND s.scope_status IS DISTINCT FROM 'retired')",
)

#: E4 (owner decision 2026-09-19, migration 0020): flag an out-of-scope site AND hide it
#: platform-wide - never DELETE it. The lane fills `scope_status` and `scope_reason`, both NULL on
#: every curated row until now (read on production 2026-09-23), in one transaction, so no site is
#: ever retired without its reason. Every decision rests on the row's date, place, type and name,
#: and a reviewed one on a quote of its description (`scope.py`), and is conditioned on them: the
#: premise is those inputs as the database prints it, the description as its md5. A duplicate's
#: ranking against its survivor is not in it - the survivor is not a planned row (`scope.py`).
SCOPE = Lane(
    name="scope-e4",
    key_prefix="scope-e4",
    run_stamp="2026-09-23_mechanical-scope-e4",
    test_id="E4/scope-status",
    confidence="authoritative",
    label="E4 scope decision",
    plan_table="_scope_plan",
    out_dir_name="mechanical_scope",
    post_commit_residual=_UNDECIDED_OUT_OF_WINDOW,
    rehearsal_residual=_UNDECIDED_OUT_OF_WINDOW,
    premise_sql=(
        "concat_ws(' | ', coalesce(u.period_start::text, 'NULL'), "
        "coalesce(u.period_end::text, 'NULL'), u.lat::text, u.lon::text, "
        "coalesce(u.site_type, 'NULL'), u.name, md5(coalesce(u.description, '')))"
    ),
    lock_timeout=LOCK_TIMEOUT,
    statement_timeout=STATEMENT_TIMEOUT,
    cells=(
        Column("scope_status", "text", allowed_new_values=SCOPE_STATUSES, fills_null=True),
        Column("scope_reason", "text", fills_null=True),
    ),
)

#: A scope decision without its reason - 0 on every read since scope-e4.
_STATUS_WITHOUT_REASON = (
    "curated rows with a scope_status but no scope_reason",
    "FROM unified_sites WHERE source_id = 'ancient_nerds' AND scope_status IS NOT NULL "
    "AND (scope_reason IS NULL OR scope_reason = '')",
)
SCOPE_READBACK = journal_readback(
    SCOPE,
    [
        *scope_status_counts(),
        (
            _UNDECIDED_OUT_OF_WINDOW.metric,
            "FROM unified_sites WHERE source_id = 'ancient_nerds' AND "
            + _UNDECIDED_OUT_OF_WINDOW.predicate,
        ),
        (
            "curated rows without a date and no scope decision",
            "FROM unified_sites WHERE source_id = 'ancient_nerds' AND period_start IS NULL "
            "AND period_end IS NULL AND scope_status IS NULL",
        ),
        (
            RETIRED_DUPLICATES.metric,
            "FROM unified_sites WHERE source_id = 'ancient_nerds' AND "
            + RETIRED_DUPLICATES.predicate,
        ),
        _STATUS_WITHOUT_REASON,
        _DUPLICATE_SURVIVOR_GONE,
    ],
)


# ------------------------------------------------------------------ the journal-reversal lanes
def reversal_residual(journal_ids: Sequence[int], cells: Sequence[Column]) -> Residual:
    """Curated sites with a cell that still holds the value one of `journal_ids` wrote - what
    the reversal exists to remove, read in each column's own type; a site counts once, however
    many of its cells the list undoes. The comparison is built from the lane's
    `cells` (`typed_case`): a journal row of a column the lane does not write reads as false."""
    listed = ", ".join(str(int(i)) for i in journal_ids)
    holds = typed_case(
        cells,
        "l.new_value",
        alias="unified_sites",
        compare="IS NOT DISTINCT FROM",
        column_expr="l.column_name",
        otherwise="false",
    )
    return Residual(
        "curated sites still holding a value this reversal list undoes",
        "EXISTS (SELECT 1 FROM remediation_change_log l WHERE l.id IN ("
        + listed
        + ") AND l.table_name = 'unified_sites' AND l.row_pk = unified_sites.id::text AND "
        + holds
        + ")",
    )


#: The first reversal list (2026-09-23), each a phase-3 write read-only verified wrong or not a
#: correction (`reversal.py`, `mechanical_reversal_1/PLAN.md`): 28384 Ahin Posh Tape country
#: Afghanistan -> Pakistan; 28018 Stanydale Temple and 28638 Agri Bavnehøj period_start -3000 ->
#: -2500 / -1800, values the gold standard had judged CORRECT.
REVERSAL_1_JOURNAL_IDS: tuple[int, ...] = (28018, 28384, 28638)
_REVERSAL_1_CELLS = (
    Column("country", "character varying", max_chars=100),
    Column("period_start", "integer"),
)
_REVERSAL_1_RESIDUAL = reversal_residual(REVERSAL_1_JOURNAL_IDS, _REVERSAL_1_CELLS)

REVERSAL_1 = Lane(
    name="journal-reversal-1",
    key_prefix="journal-reversal-1",
    run_stamp="2026-09-23_mechanical-journal-reversal-1",
    test_id="P6/journal-reversal",
    confidence="authoritative",
    label="journal reversal",
    plan_table="_journal_reversal_plan",
    out_dir_name="mechanical_reversal_1",
    post_commit_residual=_REVERSAL_1_RESIDUAL,
    rehearsal_residual=_REVERSAL_1_RESIDUAL,
    lock_timeout=LOCK_TIMEOUT,
    statement_timeout=STATEMENT_TIMEOUT,
    cells=_REVERSAL_1_CELLS,
    reverses_journal=True,
)


def reversal_metrics(
    lane: Lane, journal_ids: Sequence[int], residual: Residual
) -> list[tuple[str, str]]:
    """The two counts every reversal lane reads back: the cells still holding a value the list
    undoes, and the listed journal rows a write other than this lane's has superseded since."""
    return [
        (
            residual.metric,
            f"FROM unified_sites WHERE source_id = 'ancient_nerds' AND {residual.predicate}",
        ),
        (
            "journal rows of this list that a later write superseded",
            "FROM remediation_change_log l WHERE l.id IN ("
            + ", ".join(str(i) for i in journal_ids)
            + ") AND EXISTS (SELECT 1 FROM remediation_change_log m WHERE m.table_name = "
            "l.table_name AND m.column_name = l.column_name AND m.row_pk = l.row_pk AND m.id > l.id "
            f"AND m.run_stamp <> {sql_literal(lane.run_stamp)})",
        ),
    ]


REVERSAL_1_READBACK = journal_readback(
    REVERSAL_1,
    [
        *reversal_metrics(REVERSAL_1, REVERSAL_1_JOURNAL_IDS, _REVERSAL_1_RESIDUAL),
        (
            "card_stats rows whose civilization differs from the site country",
            "FROM card_stats cs JOIN unified_sites u ON u.id = cs.site_id "
            "WHERE u.source_id = 'ancient_nerds' AND cs.civilization IS DISTINCT FROM u.country",
        ),
    ],
)

#: The second reversal list (2026-09-23). 45 written phase-3 rows - 30 `site_type`, 15
#: `period_start` - that the first re-review decided to reverse
#: (`output/remediation/phase3_runner/REREVIEW_1.md`: one new reviewer call per row, the row kept
#: only on a clean clearance; `REREVIEW_1_FINAL.jsonl` with its hand read), and the 8 `period_name`
#: labels the period-name lane derived from 8 of those `period_start` values (30335-30536): with
#: the start restored, its label goes back to the bucket it names (`reversal.py`,
#: `mechanical_reversal_2/`).
REVERSAL_2_JOURNAL_IDS: tuple[int, ...] = (
    27752, 27924, 28004, 28092, 28325, 28597, 28607, 28621, 28627, 28632, 28663, 28670, 28675,
    28744, 28757, 28770, 28776, 28785, 28804, 28870, 28872, 28970, 28978, 28998, 29025, 29073,
    29082, 29136, 29176, 29246, 29272, 29275, 29285, 29326, 29410, 29436, 29497, 29552, 29563,
    29578, 29617, 29618, 29628, 29633, 29642,
    30335, 30386, 30405, 30441, 30451, 30454, 30512, 30536,
)  # fmt: skip
_REVERSAL_2_CELLS = (
    Column("site_type", "character varying", max_chars=100),
    Column("period_start", "integer"),
    Column("period_name", "character varying", max_chars=100),
)
_REVERSAL_2_RESIDUAL = reversal_residual(REVERSAL_2_JOURNAL_IDS, _REVERSAL_2_CELLS)

REVERSAL_2 = Lane(
    name="journal-reversal-2",
    key_prefix="journal-reversal-2",
    run_stamp="2026-09-23_mechanical-journal-reversal-2",
    test_id="P6/journal-reversal-2",
    confidence="authoritative",
    label="journal reversal",
    plan_table="_journal_reversal_2_plan",
    out_dir_name="mechanical_reversal_2",
    post_commit_residual=_REVERSAL_2_RESIDUAL,
    rehearsal_residual=_REVERSAL_2_RESIDUAL,
    lock_timeout=LOCK_TIMEOUT,
    statement_timeout=STATEMENT_TIMEOUT,
    cells=_REVERSAL_2_CELLS,
    reverses_journal=True,
)

REVERSAL_2_READBACK = journal_readback(
    REVERSAL_2,
    [
        *reversal_metrics(REVERSAL_2, REVERSAL_2_JOURNAL_IDS, _REVERSAL_2_RESIDUAL),
        (
            _PERIOD_MISMATCH.metric,
            f"FROM unified_sites WHERE source_id = 'ancient_nerds' AND {_PERIOD_MISMATCH.predicate}",
        ),
    ],
)

#: Each reversal lane and the journal rows it reverses - the list its `REASONS.json` must name.
REVERSAL_LISTS: dict[str, tuple[int, ...]] = {
    REVERSAL_1.name: REVERSAL_1_JOURNAL_IDS,
    REVERSAL_2.name: REVERSAL_2_JOURNAL_IDS,
}

LANES: dict[str, Lane] = {
    lane.name: lane
    for lane in (T05, UK_PARTS, PERIOD_NAME, SITE_TYPE_SHAPE, SCOPE, REVERSAL_1, REVERSAL_2)
}

#: The read-only verification per lane, except T05's: that one is `apply.VERIFY_SQL`, kept there
#: unchanged since the write it verified. A card_stats wave's is `card_stats.card_stats_readback`.
LANE_READBACKS: dict[str, str] = {
    UK_PARTS.name: UK_PARTS_READBACK,
    PERIOD_NAME.name: PERIOD_NAME_READBACK,
    SITE_TYPE_SHAPE.name: SITE_TYPE_SHAPE_READBACK,
    SCOPE.name: SCOPE_READBACK,
    REVERSAL_1.name: REVERSAL_1_READBACK,
    REVERSAL_2.name: REVERSAL_2_READBACK,
}

#: The third reversal list (2026-09-25): every write the Opus re-verification decided to revert (a
#: final revert, not superseded; `output/remediation/opus_audit/REVERSAL_3_INPUT.jsonl`), and the
#: `period_name` labels the period-name lane derived from those of its `period_start` values whose
#: restored start falls in another bucket. The journal ids are read from production by change_key
#: and generated into `reversal_3_list.py` by `reversal_opus.py --write`, together with
#: `mechanical_reversal_3/REASONS.json`; each audit row quotes the verdicts that decided it
#: (`opus:<change_key>`, `reversal.py`). Registered below the lists of the first two, which stay
#: as they were written.
_REVERSAL_3_CELLS = (
    Column("site_type", "character varying", max_chars=100),
    Column("period_start", "integer"),
    Column("period_name", "character varying", max_chars=100),
    Column("country", "character varying", max_chars=100),
)
_REVERSAL_3_RESIDUAL = reversal_residual(REVERSAL_3_JOURNAL_IDS, _REVERSAL_3_CELLS)

REVERSAL_3 = Lane(
    name="journal-reversal-3",
    key_prefix="journal-reversal-3",
    run_stamp="2026-09-25_mechanical-journal-reversal-3",
    test_id="P6/journal-reversal-3",
    confidence="authoritative",
    label="journal reversal",
    plan_table="_journal_reversal_3_plan",
    out_dir_name="mechanical_reversal_3",
    post_commit_residual=_REVERSAL_3_RESIDUAL,
    rehearsal_residual=_REVERSAL_3_RESIDUAL,
    lock_timeout=LOCK_TIMEOUT,
    statement_timeout=STATEMENT_TIMEOUT,
    cells=_REVERSAL_3_CELLS,
    reverses_journal=True,
)

REVERSAL_3_READBACK = journal_readback(
    REVERSAL_3,
    [
        *reversal_metrics(REVERSAL_3, REVERSAL_3_JOURNAL_IDS, _REVERSAL_3_RESIDUAL),
        (
            _PERIOD_MISMATCH.metric,
            f"FROM unified_sites WHERE source_id = 'ancient_nerds' AND {_PERIOD_MISMATCH.predicate}",
        ),
        (
            "card_stats rows whose civilization differs from the site country",
            "FROM card_stats cs JOIN unified_sites u ON u.id = cs.site_id "
            "WHERE u.source_id = 'ancient_nerds' AND cs.civilization IS DISTINCT FROM u.country",
        ),
    ],
)
REVERSAL_LISTS[REVERSAL_3.name] = REVERSAL_3_JOURNAL_IDS
LANES[REVERSAL_3.name] = REVERSAL_3
LANE_READBACKS[REVERSAL_3.name] = REVERSAL_3_READBACK

#: The wrong-both correction (2026-09-25): where the Opus re-verification reverted a write and its
#: judges named the right value (RULES.md rule 5: "wrong-both rows carry a proposed value ... It goes
#: to a later correction lane that writes only with a machine-verified verbatim quote"), that value
#: is written over the old value journal-reversal-3 restored - with the `period_name` label of a
#: `period_start` it moves to another bucket (`wrong_both.py`). The lane owns the canonical site
#: types and the bucket labels. Its list is the journal-reversal-3 rows whose restored value a
#: correction replaces, generated into `wrong_both_list.py` by `wrong_both.py --list`: the residual
#: is the curated sites still holding one of those restored values. It reverses no journal row and
#: derives from no premise: every cell is conditioned on its old value (guard 3). Registered below
#: the three reversal lists, which stay as they were written.
_WRONG_BOTH_CELLS = (
    Column(
        "site_type", "character varying", max_chars=100, allowed_new_values=tuple(CANONICAL_TYPES)
    ),
    Column("period_start", "integer"),
    Column(
        "period_name",
        "character varying",
        max_chars=100,
        allowed_new_values=tuple(label for label, _lo, _hi in PERIOD_BUCKETS),
    ),
    Column("country", "character varying", max_chars=100),
)
_WRONG_BOTH_RESIDUAL = Residual(
    "curated sites still holding a restored value a wrong-both correction replaces",
    reversal_residual(WRONG_BOTH_JOURNAL_IDS, _WRONG_BOTH_CELLS).predicate,
)

WRONG_BOTH = Lane(
    name="wrong-both",
    key_prefix="wrong-both",
    run_stamp="2026-09-25_mechanical-wrong-both",
    test_id="P6/wrong-both",
    confidence="authoritative",
    label="wrong-both correction",
    plan_table="_wrong_both_plan",
    out_dir_name="mechanical_wrong_both",
    post_commit_residual=_WRONG_BOTH_RESIDUAL,
    rehearsal_residual=_WRONG_BOTH_RESIDUAL,
    lock_timeout=LOCK_TIMEOUT,
    statement_timeout=STATEMENT_TIMEOUT,
    cells=_WRONG_BOTH_CELLS,
)

#: The period pair and the card country, read back as the reversal lanes read them.
_CURATED_ROWS = "FROM unified_sites WHERE source_id = 'ancient_nerds' AND "
_CARD_COUNTRY = (
    "card_stats rows whose civilization differs from the site country",
    "FROM card_stats cs JOIN unified_sites u ON u.id = cs.site_id WHERE u.source_id = "
    "'ancient_nerds' AND cs.civilization IS DISTINCT FROM u.country",
)
WRONG_BOTH_READBACK = journal_readback(
    WRONG_BOTH,
    [
        *reversal_metrics(WRONG_BOTH, WRONG_BOTH_JOURNAL_IDS, _WRONG_BOTH_RESIDUAL),
        (_PERIOD_MISMATCH.metric, _CURATED_ROWS + _PERIOD_MISMATCH.predicate),
        _CARD_COUNTRY,
    ],
)
LANES[WRONG_BOTH.name] = WRONG_BOTH
LANE_READBACKS[WRONG_BOTH.name] = WRONG_BOTH_READBACK


# ------------------------------------------------------------ the orphan-citations lane (D1)
def marker_matches(text: str) -> str:
    """Every `[n]` of the text expression `text`, as the set-returning `regexp_matches`: a
    citation marker as the census and the acceptance's D1 read one (`t08_citation_markers.
    _MARKER_RE`). The census expands grouped and range forms first (`normalize_grouped_markers`);
    no curated description carries one (measured 2026-09-25, `citations.py`)."""
    return rf"regexp_matches(coalesce({text}, ''), '\[(\d+)\]', 'g')"


#: Every marker of a curated description, as rows of `m(g)`; on the data of 2026-09-25 this SQL
#: finds exactly the 78 sites the Python D1 finds.
_MARKERS_SQL = marker_matches("description")
#: Every `raw_data.description_citations` entry of the row, as rows of `e(entry)`; none where the
#: key is absent or not an array.
_ENTRIES_SQL = (
    "jsonb_array_elements(CASE WHEN jsonb_typeof(raw_data -> 'description_citations') = 'array' "
    "THEN raw_data -> 'description_citations' ELSE '[]'::jsonb END)"
)
_ENTRY_CITED = (
    "jsonb_typeof(e.entry -> 'n') = 'number' AND (e.entry ->> 'n')::numeric = m.g[1]::numeric"
)
#: D1's two halves on an unqualified `unified_sites` row: an entry no marker cites, a marker no
#: entry answers.
CITATIONS_UNCITED = (
    f"EXISTS (SELECT 1 FROM {_ENTRIES_SQL} AS e(entry) WHERE NOT EXISTS "
    f"(SELECT 1 FROM {_MARKERS_SQL} AS m(g) WHERE {_ENTRY_CITED}))"
)
CITATIONS_UNANSWERED = (
    f"EXISTS (SELECT 1 FROM {_MARKERS_SQL} AS m(g) WHERE NOT EXISTS "
    f"(SELECT 1 FROM {_ENTRIES_SQL} AS e(entry) WHERE {_ENTRY_CITED}))"
)
_D1_FAILS = Residual(
    "curated rows D1 fails on (a marker without an entry, or an entry no marker cites)",
    f"({CITATIONS_UNCITED} OR {CITATIONS_UNANSWERED})",
)

#: The acceptance's D1 (`acceptance/checks.py`) on the curated rows (2026-09-25): every `[N]` of the
#: description has an entry in `raw_data.description_citations`, and every entry is cited. The lane
#: removes the entries no marker cites - with the key where the text cites nothing - and writes
#: nothing else: not the description, not another `raw_data` key (`citations.py`). Its value is
#: derived from the description's markers, so each write is conditioned on the description it read,
#: as the sha256 `_description_provenance.desc_sha256` pins it.
ORPHAN_CITATIONS = Lane(
    name="orphan-citations",
    key_prefix="orphan-citations",
    run_stamp="2026-09-25_mechanical-orphan-citations",
    test_id="T08/orphan-citations",
    confidence="authoritative",
    label="orphan citation removal",
    plan_table="_orphan_citations_plan",
    out_dir_name="mechanical_citations",
    post_commit_residual=_D1_FAILS,
    rehearsal_residual=_D1_FAILS,
    premise_sql="encode(sha256(convert_to(coalesce(u.description, ''), 'UTF8')), 'hex')",
    lock_timeout=LOCK_TIMEOUT,
    statement_timeout=STATEMENT_TIMEOUT,
    cells=(Column("raw_data", "jsonb"),),
)

#: D4 of the acceptance in SQL, on an unqualified `unified_sites` row: the row carries a
#: `_description_provenance` whose `desc_sha256` is not the sha256 of its description.
PROVENANCE_HASH_DIFFERS = (
    "raw_data ? '_description_provenance' AND "
    "encode(sha256(convert_to(coalesce(description, ''), 'UTF8')), 'hex') "
    "IS DISTINCT FROM raw_data -> '_description_provenance' ->> 'desc_sha256'"
)
#: A `raw_data` journal row `l` whose new citation array holds an entry its old one did not.
_ENTRY_ADDED = (
    "EXISTS (SELECT 1 FROM jsonb_array_elements(coalesce(l.new_value::jsonb -> "
    "'description_citations', '[]'::jsonb)) AS x(entry) WHERE NOT coalesce("
    "l.old_value::jsonb -> 'description_citations', '[]'::jsonb) @> "
    "jsonb_build_array(x.entry))"
)
#: The read-back rows both citation lanes print: D1's two halves and D4, over the curated rows.
_CITATION_STATE = (
    (
        "curated rows with a description_citations entry no marker cites",
        _CURATED_ROWS + CITATIONS_UNCITED,
    ),
    (
        "curated rows with a marker no description_citations entry answers",
        _CURATED_ROWS + CITATIONS_UNANSWERED,
    ),
)
_D4_FAILS = (
    "curated rows whose description is not the one its provenance hashes",
    _CURATED_ROWS + PROVENANCE_HASH_DIFFERS,
)

_ORPHAN_STAMP = sql_literal(ORPHAN_CITATIONS.run_stamp)
ORPHAN_CITATIONS_READBACK = journal_readback(
    ORPHAN_CITATIONS,
    [
        (_D1_FAILS.metric, _CURATED_ROWS + _D1_FAILS.predicate),
        *_CITATION_STATE,
        (
            "curated rows carrying description_citations",
            _CURATED_ROWS + "raw_data ? 'description_citations'",
        ),
        _D4_FAILS,
        (
            "journal rows for this run that changed a raw_data key other than "
            "description_citations",
            f"FROM remediation_change_log WHERE run_stamp = {_ORPHAN_STAMP} AND "
            "(old_value::jsonb - 'description_citations') IS DISTINCT FROM "
            "(new_value::jsonb - 'description_citations')",
        ),
        (
            "journal rows for this run that added a citation entry",
            f"FROM remediation_change_log l WHERE l.run_stamp = {_ORPHAN_STAMP} AND "
            + _ENTRY_ADDED,
        ),
    ],
)
LANES[ORPHAN_CITATIONS.name] = ORPHAN_CITATIONS
LANE_READBACKS[ORPHAN_CITATIONS.name] = ORPHAN_CITATIONS_READBACK

# ------------------------------------------------------------ the dangling-markers lane (D9)
#: The markers of D9 (2026-09-25): a `[N]` of the description with no citation entry. The
#: orphan-citations lane listed these sites for a human; the owner's order of 2026-09-25 takes D9's
#: option (b) for the ones Phase 4 held - the marker points to no source, so it leaves the text and
#: the claims stay, under lane L's marking that the text is AI-generated (`dangling_markers.py`).
#: The lane writes two cells of one site in one transaction: the description without its dangling
#: markers, and `raw_data` with `_description_provenance.desc_sha256` moved to the new text (D4) -
#: plus, where the removal leaves an entry no marker cites, without that entry (D1, the
#: orphan-citations rule). The premise is the legacy provenance less the hash it moves: guard 5
#: refuses a site whose text is no longer lane L's, and holds for the write and its reversal alike.
DANGLING_MARKERS = Lane(
    name="dangling-markers",
    key_prefix="dangling-markers",
    run_stamp="2026-09-25_mechanical-dangling-markers",
    test_id="T08/dangling-markers",
    confidence="authoritative",
    label="dangling marker removal",
    plan_table="_dangling_markers_plan",
    out_dir_name="mechanical_dangling_markers",
    post_commit_residual=_D1_FAILS,
    rehearsal_residual=_D1_FAILS,
    premise_sql=(
        "coalesce((u.raw_data -> '_description_provenance') - 'desc_sha256', 'null'::jsonb)::text"
    ),
    lock_timeout=LOCK_TIMEOUT,
    statement_timeout=STATEMENT_TIMEOUT,
    cells=(Column("description", "text"), Column("raw_data", "jsonb")),
)

_DANGLING_STAMP = sql_literal(DANGLING_MARKERS.run_stamp)
_DANGLING_ROWS = f"FROM remediation_change_log l WHERE l.run_stamp = {_DANGLING_STAMP} AND "
#: A description as the markers' surroundings: every marker and every whitespace taken out.
_PROSE = r"regexp_replace(regexp_replace(coalesce({}, ''), '\[\d+\]', '', 'g'), '\s', '', 'g')"


def _raw_data_rows(predicate: str) -> str:
    """This run's `raw_data` rows meeting `predicate` - behind a CASE, because the lane's
    description rows are not JSON and a WHERE does not fix the order its casts run in."""
    return _DANGLING_ROWS + f"CASE WHEN l.column_name = 'raw_data' THEN {predicate} ELSE false END"


DANGLING_MARKERS_READBACK = journal_readback(
    DANGLING_MARKERS,
    [
        (_D1_FAILS.metric, _CURATED_ROWS + _D1_FAILS.predicate),
        *_CITATION_STATE,
        _D4_FAILS,
        (
            "journal rows for this run whose description differs in more than markers and "
            "whitespace",
            _DANGLING_ROWS
            + "l.column_name = 'description' AND "
            + _PROSE.format("l.old_value")
            + " IS DISTINCT FROM "
            + _PROSE.format("l.new_value"),
        ),
        (
            "journal rows for this run whose description gained a marker",
            _DANGLING_ROWS
            + "l.column_name = 'description' AND EXISTS (SELECT 1 FROM "
            + f"{marker_matches('l.new_value')} AS m(g) WHERE NOT EXISTS (SELECT 1 FROM "
            + f"{marker_matches('l.old_value')} AS o(g) WHERE o.g = m.g))",
        ),
        (
            "journal rows for this run whose raw_data changed more than the citations and the hash",
            _raw_data_rows(
                "((l.old_value::jsonb - 'description_citations') #- "
                "'{_description_provenance,desc_sha256}') IS DISTINCT FROM "
                "((l.new_value::jsonb - 'description_citations') #- "
                "'{_description_provenance,desc_sha256}')"
            ),
        ),
        (
            "journal rows for this run whose citation array gained an entry",
            _raw_data_rows(_ENTRY_ADDED),
        ),
        (
            "journal rows for this run whose provenance hash is not the description it wrote",
            _raw_data_rows(
                "NOT EXISTS (SELECT 1 FROM remediation_change_log d WHERE d.run_stamp = "
                "l.run_stamp AND d.row_pk = l.row_pk AND d.column_name = 'description' AND "
                "encode(sha256(convert_to(d.new_value, 'UTF8')), 'hex') = "
                "l.new_value::jsonb -> '_description_provenance' ->> 'desc_sha256')"
            ),
        ),
        (
            "journal rows for this run whose provenance is not lane L",
            _raw_data_rows(
                "(l.new_value::jsonb -> '_description_provenance' ->> 'lane') IS DISTINCT FROM 'L'"
            ),
        ),
    ],
)
LANES[DANGLING_MARKERS.name] = DANGLING_MARKERS
LANE_READBACKS[DANGLING_MARKERS.name] = DANGLING_MARKERS_READBACK

# ------------------------------------------------------------------ the B2 country lane (WE)
#: HUMAN_ONLY B2-L, decided 2026-09-26 under the owner's O9 ("nach meiner Empfehlung entscheiden",
#: `output/remediation/HUMAN_ONLY_DECISIONS_2026-09-26.md`): the two curated rows whose country the
#: B2 classifier found wrong and no lane wrote. `(site id, name, stored value, decided value)`.
#: Achladia lies with its item's P625 on Crete (P17 Greece); Delphinion lies in Miletus, 20 m from
#: its item's P625. The dataset spells Türkiye (218 curated rows, 0 `Turkey`, read 2026-09-26).
COUNTRY_B2_DECISIONS: tuple[tuple[str, str, str, str], ...] = (
    ("74145e9b-76a6-48de-a902-08ecb2f1f7bb", "Achladia", "Germany", "Greece"),
    ("6aa4c8de-3794-42fe-b68e-6b6ab77bd8ed", "Delphinion", "Greece", "Türkiye"),
)
_B2_WRONG = Residual(
    "curated rows still holding a country the B2 decision replaces",
    "("
    + " OR ".join(
        f"(id = {sql_literal(site)}::uuid AND country = {sql_literal(old)})"
        for site, _name, old, _new in COUNTRY_B2_DECISIONS
    )
    + ")",
)

#: The country lane of the B2 decision (`country_b2.py`). A column lane like the UK lane: it owns
#: exactly the decided values, and every row carries its point as the premise - the decision rests
#: on where the row lies, so a row whose point moved after the plan is refused (guard 5).
COUNTRY_B2 = Lane(
    name="country-b2",
    column="country",
    max_chars=100,
    key_prefix="country-b2",
    run_stamp="2026-09-26_mechanical-country-b2",
    test_id="B2/country",
    confidence="authoritative",
    label="B2 country repair",
    plan_table="_country_b2_plan",
    out_dir_name="mechanical_country_b2",
    post_commit_residual=_B2_WRONG,
    rehearsal_residual=_B2_WRONG,
    allowed_new_values=tuple(sorted({new for _site, _name, _old, new in COUNTRY_B2_DECISIONS})),
    premise_sql="u.lat::text || ',' || u.lon::text",
    lock_timeout=LOCK_TIMEOUT,
    statement_timeout=STATEMENT_TIMEOUT,
)
COUNTRY_B2_READBACK = journal_readback(
    COUNTRY_B2,
    [
        (_B2_WRONG.metric, _CURATED_ROWS + _B2_WRONG.predicate),
        *_country_rows(("Germany", "Greece", "Türkiye")),
        _CARD_COUNTRY,
    ],
)
LANES[COUNTRY_B2.name] = COUNTRY_B2
LANE_READBACKS[COUNTRY_B2.name] = COUNTRY_B2_READBACK

# ------------------------------------------------------------------ the L5 name lane (WE)
#: A curated row whose match key is not the key Postgres derives from its name: the name lane's
#: residual, 0 before (read 2026-09-26) and after - the lane writes each name and its key together.
_NAME_KEY_DIFFERS = Residual(
    "curated rows whose name_normalized is not the key of their name",
    f"name_normalized IS DISTINCT FROM {site_key_sql('name')}",
)
#: A rename's two cells - the name and its match key - as every name lane writes them.
NAME_CELLS = (
    Column("name", "character varying", max_chars=500),
    Column("name_normalized", "character varying", max_chars=500),
)

#: HUMAN_ONLY B1-N and Nr. 7, decided 2026-09-26 under O9: L5's name pass renames a curated site
#: only to a sourced name of that very site - an Opus reading whose quote the machine found
#: (`scripts/remediation/l5/`) - and "Zoque Culture Archaeological Zone" to "Chiapa de Corzo", the
#: English label of its item Q4384315. `name` is NOT NULL and `varchar(500)`; its match key moves
#: with it in the same transaction, as the key Postgres computed from the new name when the plan
#: was read (FIELD_CONTRACT 2.2: write `left(lower(unaccent(name)), 500)`, never a Python key); the
#: transaction itself refuses to commit a planned site whose key is not its name's key
#: (`write_invariant`), the rename and its reversal alike.
NAME_L5 = Lane(
    name="name-l5",
    key_prefix="name-l5",
    run_stamp="2026-09-26_mechanical-name-l5",
    test_id="B1/name-l5",
    confidence="authoritative",
    label="L5 name repair",
    plan_table="_name_l5_plan",
    out_dir_name="mechanical_name_l5",
    post_commit_residual=_NAME_KEY_DIFFERS,
    rehearsal_residual=_NAME_KEY_DIFFERS,
    lock_timeout=LOCK_TIMEOUT,
    statement_timeout=STATEMENT_TIMEOUT,
    cells=NAME_CELLS,
    write_invariant=_NAME_KEY_DIFFERS,
)


def name_journal_metrics(lane: Lane) -> tuple[tuple[str, str], ...]:
    """A name lane's journal checks. A site journals one row (a rename that changes only case or
    accents keeps its key, and a cell that does not change is not written) or two (the name and
    its key): a key row always has the name row whose key it is, and a name row whose key moved
    always has its key row."""
    stamp = sql_literal(lane.run_stamp)
    return (
        (
            "journal rows for this run whose key is not the key of the name it wrote",
            f"FROM remediation_change_log l WHERE l.run_stamp = {stamp} AND "
            "l.column_name = 'name_normalized' AND NOT EXISTS (SELECT 1 FROM "
            f"remediation_change_log n WHERE n.run_stamp = {stamp} AND n.row_pk = l.row_pk "
            f"AND n.column_name = 'name' AND {site_key_sql('n.new_value')} = l.new_value)",
        ),
        (
            "journal rows for this run renaming a site whose key moved without its key row",
            f"FROM remediation_change_log l WHERE l.run_stamp = {stamp} AND "
            f"l.column_name = 'name' AND {site_key_sql('l.old_value')} <> "
            f"{site_key_sql('l.new_value')} AND NOT EXISTS (SELECT 1 FROM remediation_change_log k "
            f"WHERE k.run_stamp = {stamp} AND k.row_pk = l.row_pk "
            "AND k.column_name = 'name_normalized')",
        ),
    )


NAME_L5_JOURNAL_METRICS = name_journal_metrics(NAME_L5)
NAME_L5_READBACK = journal_readback(
    NAME_L5,
    [
        (_NAME_KEY_DIFFERS.metric, _CURATED_ROWS + _NAME_KEY_DIFFERS.predicate),
        *NAME_L5_JOURNAL_METRICS,
    ],
)
LANES[NAME_L5.name] = NAME_L5
LANE_READBACKS[NAME_L5.name] = NAME_L5_READBACK

# -------------------------------------------------------------- the scope review (WD2, O7)
#: The E3 scope review of 2026-09-26 (`scope_review.py`): an entry that is no archaeological site
#: at all is retired with its reason - decided per site by Opus through the handoff, carried by
#: machine-checked quotes, never by a pattern - and a scope-e4 retirement the O7 rule (Oceania
#: through 1500 AD) no longer carries is taken back to `in_scope`. Two cells per site, like
#: scope-e4; the old value may be NULL (an unassessed row) or a status (a `pending` row, a
#: retirement taken back). The premise is what the decision rests on - the name, the type, the
#: point, the country the O7 rule reads and the dates - and not the description: the description
#: lanes (WA/WC) rewrite it in parallel, and a new text of the same entry does not move its scope.
#:
#: **One lane per wave** (`scope-review-<wave>`, like the card_stats waves): a write lands at
#: most 100 sites, and a run stamp is applied once (`apply.py` refuses a stamp that already
#: journals rows), so every step - and every later round's decisions - is a wave with its own
#: stamp, key prefix and directory (`mechanical_scope_review/<wave>/`).
SCOPE_REVIEW_LANE = re.compile(r"^scope-review-(\d{4}-\d{2}-\d{2}[a-z]?)\Z")
SCOPE_REVIEW_ROOT = "mechanical_scope_review"
_UNDECIDED_OUT_OF_WINDOW_O7 = Residual(
    "curated rows outside the E3 window (O7) with no scope decision",
    f"{outside_e3_window()} AND scope_status IS NULL",
)
#: The reason prefix of the lane's retirements, which the read-back counts.
NOT_A_SITE_PREFIX = "E3: not an archaeological site"
#: Site types that do not by themselves say "human-made" (each a canonical type).
NON_SITE_TYPES = frozenset(
    {
        "Natural feature",
        "Geological interest",
        "Magnetic anomaly",
        "Underwater structures",
        "Impact crater",
        "Elongated skulls",
        "Unknown",
    }
)
SCOPE_REVIEW_PREMISE_SQL = (
    "concat_ws(' | ', u.name, coalesce(u.site_type, 'NULL'), u.lat::text, u.lon::text, "
    "coalesce(u.country, 'NULL'), coalesce(u.period_start::text, 'NULL'), "
    "coalesce(u.period_end::text, 'NULL'))"
)


def scope_review_lane(wave: str) -> Lane:
    """The scope review's write of one wave: its own stamp, key prefix and directory.

    `wave` is a date label (`2026-09-26`, `2026-09-26b`): the only labels `apply.py --lane
    scope-review-<wave>` resolves, so a plan written under any other label could never be applied.
    """
    if SCOPE_REVIEW_LANE.match(f"scope-review-{wave}") is None:
        raise ValueError(f"{wave!r} is not a wave label like 2026-09-26 or 2026-09-26b")
    return Lane(
        name=f"scope-review-{wave}",
        key_prefix=f"scope-review-{wave}",
        run_stamp=f"{wave}_mechanical-scope-review",
        test_id="E3/scope-review",
        confidence="authoritative",
        label="E3 scope review",
        plan_table="_scope_review_plan",
        out_dir_name=f"{SCOPE_REVIEW_ROOT}/{wave}",
        post_commit_residual=_UNDECIDED_OUT_OF_WINDOW_O7,
        rehearsal_residual=_UNDECIDED_OUT_OF_WINDOW_O7,
        premise_sql=SCOPE_REVIEW_PREMISE_SQL,
        lock_timeout=LOCK_TIMEOUT,
        statement_timeout=STATEMENT_TIMEOUT,
        cells=(
            Column("scope_status", "text", allowed_new_values=SCOPE_STATUSES, fills_null=True),
            Column("scope_reason", "text", fills_null=True),
        ),
        site_invariants=(D50_NOT_RETIRED,),
    )


@functools.cache
def scope_review_readback(lane: Lane) -> str:
    """The read-only verification of a scope-review wave, before and after its write: the scope
    counts, the O7 residual, the retirements it exists to write and the ones O7 takes back."""
    return journal_readback(
        lane,
        [
            *scope_status_counts(),
            (
                _UNDECIDED_OUT_OF_WINDOW_O7.metric,
                _CURATED_ROWS + _UNDECIDED_OUT_OF_WINDOW_O7.predicate,
            ),
            (
                "curated rows retired as no archaeological site",
                _CURATED_ROWS
                + "scope_status = 'retired' AND "
                + f"scope_reason LIKE {sql_literal(NOT_A_SITE_PREFIX + '%')}",
            ),
            (
                "curated Oceania rows retired for their date",
                _CURATED_ROWS
                + "scope_status = 'retired' AND scope_reason LIKE 'E3: period_start%' AND "
                + in_oceania_sql(),
            ),
            _STATUS_WITHOUT_REASON,
        ],
    )


#: A card_stats recompute is re-run after every later write wave, each wave a lane of its own
#: (`card-stats-2026-09-23`, `card-stats-2026-09-24b`): its own run stamp, so "never apply a stamp
#: twice" still holds, and its own directory.
CARD_STATS_LANE = re.compile(r"^card-stats-(\d{4}-\d{2}-\d{2}[a-z]?)\Z")
#: Lane WB writes each step of at most 100 sites as two lanes of its own (`mechanical/teaser.py`):
#: `teaser-prov-sNNN` (the card provenance in raw_data) and `teaser-card-sNNN` (the card).
TEASER_LANE = re.compile(r"^teaser-(prov|card)-s(\d{3})\Z")
#: The provenance markers of a site's period and point (`mechanical/field_prov.py`, owner decisions
#: D12 and D19 of 2026-10-08): `period-prov-<wave>-sNNN` writes `raw_data._period_provenance`,
#: `coord-prov-<wave>-sNNN` writes `raw_data._coord_provenance`, a step of at most 100 sites each.
FIELD_PROV_LANE = re.compile(r"^(period|coord)-prov-(\d{4}-\d{2}-\d{2}[a-z]?)-s(\d{3})\Z")
#: The site_type vocabulary merge (`mechanical/site_type_merge.py`, owner decision D25): one step of
#: at most 100 sites per lane, `site-type-merge-<wave>-sNNN`, over the pinned map.
SITE_TYPE_MERGE_LANE = re.compile(r"^site-type-merge-(\d{4}-\d{2}-\d{2}[a-z]?)-s(\d{3})\Z")
#: The five card_stats columns no generator fills (`mechanical/card_stats_ext.py`, D25 "fill the dead
#: card_stats columns from the Wikidata ids"): `card-stats-ext-<wave>-sNNN`, at most 100 sites a step.
CARD_STATS_EXT_LANE = re.compile(r"^card-stats-ext-(\d{4}-\d{2}-\d{2}[a-z]?)-s(\d{3})\Z")
#: Owner decisions D121/D122/D124 (2026-11-07): the period correction (`mechanical/period_fix.py`),
#: `period-fix-<wave>-sNNN`, at most 100 sites a step, the period pair of the wd5 cells.
PERIOD_FIX_LANE = re.compile(r"^period-fix-(\d{4}-\d{2}-\d{2}[a-z]?)-s(\d{3})\Z")

# ------------------------------------------------------------ the WD1/WD3 structured-field lanes
#: FINISH_PLAN_2026-09-26 lane WD1 (`scripts/remediation/fields/`): the decided coordinates,
#: period_start with its period_name, site_type and source_url of a step of at most 100 sites, one
#: transaction per step. Each step is a lane of its own - `fields-wd1-<wave>-s<NNN>`, its own run
#: stamp and directory - so "never apply a stamp twice" holds per step and each step is accepted
#: before the next is planned (`fields/plan.py`). Lane WD3 (owner decisions 2026-10-01: one source
#: family suffices, an open field is filled and nothing else is touched) and lane WD4 (2026-10-04:
#: WD3's question with WD3's rules, plus a named period as a value) write through the same cells and
#: invariants as `fields-wd3-<wave>-s<NNN>` and `fields-wd4-<wave>-s<NNN>`: a stamp, a test id, a
#: table and a directory of their own, so no step of one lane can be mistaken for a step of another.
FIELDS_LANE = re.compile(
    r"^fields-(wd1|wd3|wd4|wd5|wd5x|wd5s)-(\d{4}-\d{2}-\d{2}[a-z]?)-s(\d{3})\Z"
)
#: wd5x (D70, 2026-11-05) is the dating extractor's lane: `fields/dating.py` decides, no agent; it
#: fills an empty `period_start` with its label, every cell one verbatim quote and its URL.
#: wd5s (D160, 2026-12-21) asks a list of sites its open fields and those a finding names
#: (`fields/open_fields.py`), and is the one stage that may write `country`.
FIELDS_STAGES = ("wd1", "wd3", "wd4", "wd5", "wd5x", "wd5s")
#: Where each stage's waves live: `output/remediation/<FIELDS_ROOTS[stage]>/<wave>/sNNN`.
FIELDS_ROOTS = {stage: f"fields/{stage}/write" for stage in FIELDS_STAGES}
#: The journal's `confidence` of a stage's writes: WD1 rests on two quotes of two source families,
#: WD3 on one quote (the column's free text, `migrations/0017`). WD4 asks WD3's question with the
#: same discipline - a named period is a value, and one quote of one family carries it (rule
#: `one-family-period`, 2026-10-04). wd5 (rule `recheck`, 2026-10-08) rests on the same: one quote of
#: one family, whether it replaces a value, restores one from the journal or clears a rule's start.
FIELDS_CONFIDENCE = {
    "wd1": "two_source",
    "wd3": "one_source",
    "wd4": "one_source",
    "wd5": "one_source",
    "wd5x": "one_source",
    "wd5s": "one_source",
}
#: The test id of a stage's journal rows, where it is not `<STAGE>/structured-fields` (design
#: D70_EXTRACTOR_DESIGN.md section 8: the extractor's rows say what made them).
FIELDS_TEST_IDS = {"wd5x": "WD5X/dating-extractor"}
_BUCKETS = tuple(label for label, _lo, _hi in PERIOD_BUCKETS)

#: A site's point is three cells: `lat` and `lon` (NOT NULL, corrected and never cleared -
#: FIELD_CONTRACT 3) and `geom`, which every writer sets to their point
#: (`bcases/coord_plan.py`; no trigger does it, read 2026-09-26). `geom` may start NULL (one curated
#: site on 2026-09-26). The period pair and the other two fields may be emptied (owner decision O6),
#: and each may start empty: an empty field is asked too and may get a sourced value (HUMAN_ONLY B3).
FIELDS_CELLS = (
    Column("lat", "double precision"),
    Column("lon", "double precision"),
    Column("geom", "geometry", fills_null=True),
    Column("period_start", "integer", fills_null=True, clears=True),
    Column(
        "period_name",
        "character varying",
        max_chars=100,
        allowed_new_values=_BUCKETS,
        fills_null=True,
        clears=True,
    ),
    Column(
        "site_type",
        "character varying",
        max_chars=100,
        allowed_new_values=tuple(CANONICAL_TYPES),
        fills_null=True,
        clears=True,
    ),
    Column("source_url", "text", fills_null=True, clears=True),
)
#: Lane wd5 may leave a site without a start - the owner's decision D12 of 2026-10-08, "unsourced ->
#: Undated" - and then `period_name` is the residue label (`UNDATED`), which the invariant below
#: already expects (`bucket_case` answers it for a NULL start). The finished stages' cells are not
#: touched: their rendered statements are what was applied.
FIELDS_CELLS_WD5 = tuple(
    replace(cell, allowed_new_values=(*cell.allowed_new_values, UNDATED))
    if cell.name == "period_name"
    else cell
    for cell in FIELDS_CELLS
)
FIELDS_CELLS_WD5S = (
    *FIELDS_CELLS_WD5,
    Column("country", "character varying", max_chars=100, fills_null=True),
)
_STAGE_CELLS = {
    "wd5": FIELDS_CELLS_WD5,
    "wd5x": FIELDS_CELLS_WD5,
    "wd5s": FIELDS_CELLS_WD5S,
}
_POINT = "ST_SetSRID(ST_MakePoint(u.lon, u.lat), 4326)"
FIELDS_INVARIANTS = (
    SiteInvariant(
        says="planned site(s) hold a geom that is not their point",
        predicate=(
            "EXISTS (SELECT 1 FROM {plan} q WHERE q.site_id = p.site_id "
            f"AND q.column_name IN ('lat', 'lon', 'geom')) AND u.geom IS DISTINCT FROM {_POINT}"
        ),
        probe_column="geom",
        probe_values=(
            "SRID=4326;POINT(0 0)",
            "SRID=4326;POINT(1 1)",
            "SRID=4326;POINT(2 2)",
        ),
    ),
    SiteInvariant(
        says="planned site(s) hold a period_name that is not the bucket of their period_start",
        predicate=(
            "EXISTS (SELECT 1 FROM {plan} q WHERE q.site_id = p.site_id "
            "AND q.column_name IN ('period_start', 'period_name')) AND u.period_name "
            f"IS DISTINCT FROM {bucket_case('u.period_start')}"
        ),
        probe_column="period_name",
        probe_values=_BUCKETS[:3],
    ),
)
_GEOM_NOT_POINT = Residual(
    "curated rows whose geom is not their point",
    "geom IS DISTINCT FROM ST_SetSRID(ST_MakePoint(lon, lat), 4326)",
)


def fields_lane(wave: str, step: int, stage: str = "wd1") -> Lane:
    """Step `step` of the `stage` (`wd1`, `wd3`, `wd4`, `wd5`, `wd5x` or `wd5s`) wave `wave` (a date label,
    `2026-09-27` or `2026-09-27b`)."""
    name = f"fields-{stage}-{wave}-s{step:03d}"
    if FIELDS_LANE.match(name) is None or step < 1:
        raise ValueError(
            f"{wave!r} step {step} is not a {stage.upper()} wave label and step number"
        )
    return Lane(
        name=name,
        key_prefix=name,
        run_stamp=f"{wave}_fields-{stage}-s{step:03d}",
        test_id=FIELDS_TEST_IDS.get(stage, f"{stage.upper()}/structured-fields"),
        confidence=FIELDS_CONFIDENCE[stage],
        label=f"{stage.upper()} field correction",
        plan_table=f"_fields_{stage}_plan",
        out_dir_name=f"{FIELDS_ROOTS[stage]}/{wave}/s{step:03d}",
        post_commit_residual=_PERIOD_MISMATCH,
        rehearsal_residual=_PERIOD_MISMATCH,
        lock_timeout=LOCK_TIMEOUT,
        statement_timeout=STATEMENT_TIMEOUT,
        cells=_STAGE_CELLS.get(stage, FIELDS_CELLS),
        site_invariants=FIELDS_INVARIANTS,
    )


def fields_readback(lane: Lane) -> str:
    """The read-only verification of a WD1 step, before and after its write."""
    stamp = sql_literal(lane.run_stamp)
    return journal_readback(
        lane,
        [
            *((r.metric, _CURATED_ROWS + r.predicate) for r in (_PERIOD_MISMATCH, _GEOM_NOT_POINT)),
            ("curated rows with an empty period_start", _CURATED_ROWS + "period_start IS NULL"),
            ("curated rows with an empty site_type", _CURATED_ROWS + "site_type IS NULL"),
            (
                "curated rows with an empty source_url",
                _CURATED_ROWS + "(source_url IS NULL OR source_url = '')",
            ),
            (
                "journal rows for this run that empty a column",
                f"FROM remediation_change_log WHERE run_stamp = {stamp} AND new_value IS NULL",
            ),
        ],
    )


# ----------------------------------------------- HUMAN_ONLY Nr. 7: Chiapa de Corzo (2026-09-29)
#: HUMAN_ONLY Nr. 7, decided 2026-09-26 under O9 (`output/remediation/HUMAN_ONLY_DECISIONS_2026-09-26.md`):
#: "Chiapa de Corzo" (24aa135d, no content link, no image, no item) and "Zoque Culture
#: Archaeological Zone" (ed186ea9, Q4384315) are one site, 7.4 m apart. The empty row is hidden as
#: `duplicate_of:<the kept row>`, then the kept row takes the name - two lanes, in that order,
#: both planned by `mechanical/chiapa.py`. L5's `plan` ran before the hide existed and skipped the
#: rename (`duplicate-not-hidden-yet`), and `name-l5`'s stamp is applied: the rename needs a stamp
#: of its own. Two lanes and not one: each is the shape an applied lane already is - the hide
#: scope-e4's two scope cells, the rename name-l5's two name cells and invariant - with its
#: probes and read-backs, and the order is a guard (the rename's premise, below), not a sort order.


def sphere_metres(a: str, b: str) -> str:
    """SQL: the metres between the points of the rows `a` and `b` (`lat`/`lon`, NOT NULL) on
    PostGIS's sphere - within centimetres of the scope lane's spheroid at 100 m (read 2026-09-29
    for the Chiapa pair: 7.4347 m on the sphere, 7.4375 m on the spheroid). Plain calls and no
    `::geography`, so the guards that read it run in SQLite too, where the tests evaluate them."""
    return f"ST_DistanceSphere(ST_MakePoint({a}.lon, {a}.lat), ST_MakePoint({b}.lon, {b}.lat))"


#: The written site `u` names the curated row `s` as its survivor (`duplicate_of:<s.id>`).
_NAMES_SURVIVOR = (
    f"u.scope_reason = {sql_literal(DUPLICATE_PREFIX)} || CAST(s.id AS text) "
    "AND s.source_id = 'ancient_nerds'"
)


def _survivor_far(metres: int) -> str:
    """SQL: the survivor `s` lies further than `metres` from the written site `u`."""
    return f"{sphere_metres('s', 'u')} > {metres}"


_SURVIVOR_FAR = _survivor_far(DUPLICATE_METRES)


def duplicate_survivor_invariants(
    metres: int, limits: Mapping[str, int] | None = None
) -> tuple[SiteInvariant, ...]:
    """A retired duplicate's survivor is a visible curated row within `metres` - three checks after
    the write, one per way it can fail, disjoint, so each probe is refused by its own. Each probe
    writes `duplicate_of:<a row of that kind>` (read 2026-09-29): an id no row has and a GeoNames
    row; three duplicates scope-e4 retired; three visible curated sites 364 km to 11,400 km away
    (so beyond any `metres` a lane allows). The scope lane's rule and the Chiapa hide use 100 m
    (`DUPLICATE_METRES`); the owner-decided retirements of `dup-retire` 2,000 m.

    `limits` (`dup-merge-retire-<wave>`, D14) gives a loser its own distance limit - the pairs the
    evidence puts further apart than `metres`, each with a decision that says why - and the third
    check reads it per loser, `metres` for every loser it does not name."""
    if limits:
        per_loser = (
            "CASE CAST(u.id AS text) "
            + " ".join(f"WHEN {sql_literal(k)} THEN {int(v)}" for k, v in sorted(limits.items()))
            + f" ELSE {metres} END"
        )
        far = f"{sphere_metres('s', 'u')} > {per_loser}"
        says_far = f"planned site(s) name a survivor further than their limit ({metres} m or more)"
    else:
        far = _survivor_far(metres)
        says_far = f"planned site(s) name a survivor further than {metres} m"
    return (
        SiteInvariant(
            says="planned site(s) name no curated site as their survivor",
            predicate=f"NOT EXISTS (SELECT 1 FROM unified_sites s WHERE {_NAMES_SURVIVOR})",
            probe_column="scope_reason",
            probe_values=(
                f"{DUPLICATE_PREFIX}00000000-0000-0000-0000-000000000000",
                f"{DUPLICATE_PREFIX}8db5555a-a9a3-417b-944c-6ec0c04de0db",  # GeoNames Chiapa
                "a reason that names no survivor",
            ),
            probe_name="survivor-not-curated",
        ),
        SiteInvariant(
            says="planned site(s) name a retired site as their survivor",
            predicate=(
                f"EXISTS (SELECT 1 FROM unified_sites s WHERE {_NAMES_SURVIVOR} "
                f"AND {is_retired('s')})"
            ),
            probe_column="scope_reason",
            probe_values=(
                f"{DUPLICATE_PREFIX}04d8ce82-4fa3-4e48-88b7-bb41b354260c",  # Olympos Ruins
                f"{DUPLICATE_PREFIX}07fb4e2f-26e5-4720-a949-9c28d4712e11",  # Templo Romano Évora
                f"{DUPLICATE_PREFIX}13c3f25f-3887-49c1-9492-cf7e512e5782",  # Alba Fucens
            ),
            probe_name="survivor-retired",
        ),
        SiteInvariant(
            says=says_far,
            predicate=(
                f"EXISTS (SELECT 1 FROM unified_sites s WHERE {_NAMES_SURVIVOR} AND "
                f"{not_retired('s')} AND {far})"
            ),
            probe_column="scope_reason",
            probe_values=(
                f"{DUPLICATE_PREFIX}30d3fb78-6b80-42f9-87f8-7616e63bec4f",  # Tikal
                f"{DUPLICATE_PREFIX}74145e9b-76a6-48de-a902-08ecb2f1f7bb",  # Achladia
                f"{DUPLICATE_PREFIX}6aa4c8de-3794-42fe-b68e-6b6ab77bd8ed",  # Delphinion
            ),
            probe_name="survivor-far",
        ),
    )


DUPLICATE_SURVIVOR_INVARIANTS = duplicate_survivor_invariants(DUPLICATE_METRES)

#: What the hide rests on: the row is empty - no content link, no image - so hiding it takes
#: nothing out of view. Read per site as the database prints it; guard 5 refuses a row that gained
#: either since the plan read it.
EMPTY_ROW_PREMISE_SQL = (
    "'content links ' || CAST((SELECT count(*) FROM site_content_links c WHERE c.site_id = u.id) "
    "AS text) || ', images ' || CAST((SELECT count(*) FROM wiki_images w WHERE w.site_id = u.id) "
    "AS text)"
)
EMPTY_ROW_PREMISE = "content links 0, images 0"

#: What a duplicate's retirement writes: `scope_status` and `scope_reason`, filled from NULL in one
#: transaction like scope-e4's, and the only status it writes is `retired` (guard 4) - the Chiapa
#: hide's cells and the cells of `dup-retire`.
DUPLICATE_HIDE_CELLS = (
    Column("scope_status", "text", allowed_new_values=(RETIRED,), fills_null=True),
    Column("scope_reason", "text", fills_null=True),
)

#: The hide: the empty row's `scope_status` and `scope_reason`, filled from NULL in one transaction
#: like scope-e4's, and the only status it writes is `retired` (guard 4).
CHIAPA_HIDE = Lane(
    name="chiapa-hide",
    key_prefix="chiapa-hide",
    run_stamp="2026-09-29_mechanical-chiapa-hide",
    test_id="Nr7/duplicate-hide",
    confidence="authoritative",
    label="Nr 7 duplicate hide",
    plan_table="_chiapa_hide_plan",
    out_dir_name="mechanical_chiapa/hide",
    post_commit_residual=RETIRED_DUPLICATES,
    rehearsal_residual=RETIRED_DUPLICATES,
    premise_sql=EMPTY_ROW_PREMISE_SQL,
    lock_timeout=LOCK_TIMEOUT,
    statement_timeout=STATEMENT_TIMEOUT,
    cells=DUPLICATE_HIDE_CELLS,
    site_invariants=DUPLICATE_SURVIVOR_INVARIANTS,
)

#: The curated rows retired as a duplicate of the row `u`.
_RETIRED_ONTO = (
    f"FROM unified_sites d WHERE d.source_id = 'ancient_nerds' AND {is_retired('d')} "
    f"AND d.scope_reason = {sql_literal(DUPLICATE_PREFIX)} || CAST(u.id AS text)"
)
#: What the rename rests on: the duplicates retired onto the renamed row, counted and named by the
#: highest id - one, the hidden row, once the hide has landed with exactly its reason. The rename's
#: plan carries that state (`duplicates_retired_onto`), so guard 5 refuses the rename, and its
#: reversal, while the hide has not landed (or was undone), and refuses it too if another row was
#: retired onto the kept one since.
DUPLICATES_RETIRED_ONTO_SQL = (
    f"'duplicates retired onto it: ' || CAST((SELECT count(*) {_RETIRED_ONTO}) AS text) "
    f"|| ', highest id ' || coalesce((SELECT max(CAST(d.id AS text)) {_RETIRED_ONTO}), 'none')"
)


def duplicates_retired_onto(ids: Sequence[str]) -> str:
    """`DUPLICATES_RETIRED_ONTO_SQL` as the database prints it for a row onto which exactly `ids`
    are retired - the premise a rename planned before its hide carries. The tests evaluate the SQL
    in SQLite and hold the two to each other."""
    return f"duplicates retired onto it: {len(ids)}, highest id {max(ids) if ids else 'none'}"


#: The rename: the kept row's name and its match key, as name-l5 writes them (`NAME_CELLS`, the key
#: computed by Postgres, `write_invariant`), under a stamp of its own and conditioned on the hide.
CHIAPA_NAME = Lane(
    name="chiapa-name",
    key_prefix="chiapa-name",
    run_stamp="2026-09-29_mechanical-chiapa-name",
    test_id="Nr7/rename",
    confidence="authoritative",
    label="Nr 7 rename",
    plan_table="_chiapa_name_plan",
    out_dir_name="mechanical_chiapa/name",
    post_commit_residual=_NAME_KEY_DIFFERS,
    rehearsal_residual=_NAME_KEY_DIFFERS,
    premise_sql=DUPLICATES_RETIRED_ONTO_SQL,
    lock_timeout=LOCK_TIMEOUT,
    statement_timeout=STATEMENT_TIMEOUT,
    cells=NAME_CELLS,
    write_invariant=_NAME_KEY_DIFFERS,
)

_RETIRED_DUPLICATE_ROWS = (RETIRED_DUPLICATES.metric, _CURATED_ROWS + RETIRED_DUPLICATES.predicate)
CHIAPA_HIDE_READBACK = journal_readback(
    CHIAPA_HIDE,
    [
        *scope_status_counts(),
        _RETIRED_DUPLICATE_ROWS,
        _STATUS_WITHOUT_REASON,
        _DUPLICATE_SURVIVOR_GONE,
        (
            f"retired duplicates whose survivor lies further than {DUPLICATE_METRES} m",
            f"FROM unified_sites u WHERE u.source_id = 'ancient_nerds' AND {is_retired('u')} "
            f"AND EXISTS (SELECT 1 FROM unified_sites s WHERE {_NAMES_SURVIVOR} AND "
            f"{_SURVIVOR_FAR})",
        ),
    ],
)
CHIAPA_NAME_READBACK = journal_readback(
    CHIAPA_NAME,
    [
        (_NAME_KEY_DIFFERS.metric, _CURATED_ROWS + _NAME_KEY_DIFFERS.predicate),
        *name_journal_metrics(CHIAPA_NAME),
        (
            "visible curated rows sharing their name key with another visible curated row",
            f"FROM unified_sites a WHERE a.source_id = 'ancient_nerds' AND {not_retired('a')} "
            "AND EXISTS (SELECT 1 FROM unified_sites b WHERE b.source_id = 'ancient_nerds' AND "
            f"{not_retired('b')} AND b.id <> a.id AND b.name_normalized = a.name_normalized)",
        ),
        _RETIRED_DUPLICATE_ROWS,
    ],
)
LANES[CHIAPA_HIDE.name] = CHIAPA_HIDE
LANES[CHIAPA_NAME.name] = CHIAPA_NAME
LANE_READBACKS[CHIAPA_HIDE.name] = CHIAPA_HIDE_READBACK
LANE_READBACKS[CHIAPA_NAME.name] = CHIAPA_NAME_READBACK


# ------------------------------------------------------------ the name-fix lane (2026-10-01)
#: What a Wikipedia-sourced rename rests on: the external ids the site carries - above all the
#: `enwiki_title` its new name is. Read per site as the database prints it; guard 5 refuses the
#: rename, and its reversal, once the site's ids moved (an item merged away, a title replaced).
def external_ids_sql(row: str) -> str:
    """SQL: the external ids of the site `row` (a `unified_sites` alias) as the database prints them,
    `kind=value` joined in `kind, value` order - '' for a site without any."""
    return (
        "coalesce((SELECT string_agg(e.kind || '=' || e.value, ', ' ORDER BY e.kind, e.value) "
        f"FROM site_external_ids e WHERE e.site_id = {row}.id), '')"
    )


NAME_FIX_PREMISE_SQL = external_ids_sql("u")
#: Curated names that hold a zero-width character (U+200B-U+200F, U+2060, U+FEFF): the second
#: rename's defect, read as a count before and after (`\u` is the regex's own escape).
ZERO_WIDTH_NAME = r"name ~ '[\u200b-\u200f\u2060\ufeff]'"
#: Two renames decided on 2026-10-01 (`name_fix.py`): a name that is not the site's own - "Temple of
#: Augustus, Split" for the Roman temple of Pula - and one that carries a U+200C between two words.
#: Each new name is the site's own English Wikipedia title (`enwiki_title`, an external id the plan
#: reads), its match key computed by Postgres like every name lane (`NAME_CELLS`,
#: `write_invariant`), conditioned on the ids the title is read from (`premise_sql`).
NAME_FIX = Lane(
    name="name-fix",
    key_prefix="name-fix",
    run_stamp="2026-10-01_mechanical-name-fix",
    test_id="B1/name-fix",
    confidence="authoritative",
    label="name fix",
    plan_table="_name_fix_plan",
    out_dir_name="mechanical_name_fix",
    post_commit_residual=_NAME_KEY_DIFFERS,
    rehearsal_residual=_NAME_KEY_DIFFERS,
    premise_sql=NAME_FIX_PREMISE_SQL,
    lock_timeout=LOCK_TIMEOUT,
    statement_timeout=STATEMENT_TIMEOUT,
    cells=NAME_CELLS,
    write_invariant=_NAME_KEY_DIFFERS,
)
NAME_FIX_READBACK = journal_readback(
    NAME_FIX,
    [
        (_NAME_KEY_DIFFERS.metric, _CURATED_ROWS + _NAME_KEY_DIFFERS.predicate),
        *name_journal_metrics(NAME_FIX),
        ("curated names holding a zero-width character", _CURATED_ROWS + ZERO_WIDTH_NAME),
        (
            "visible curated rows sharing their name key with another visible curated row",
            f"FROM unified_sites a WHERE a.source_id = 'ancient_nerds' AND {not_retired('a')} "
            "AND EXISTS (SELECT 1 FROM unified_sites b WHERE b.source_id = 'ancient_nerds' AND "
            f"{not_retired('b')} AND b.id <> a.id AND b.name_normalized = a.name_normalized)",
        ),
    ],
)
LANES[NAME_FIX.name] = NAME_FIX
LANE_READBACKS[NAME_FIX.name] = NAME_FIX_READBACK

# --------------------------------------------- the duplicate retirement (owner decision O9, 2026-10-01)
#: Five confirmed duplicate pairs (HUMAN_ONLY_DECISIONS_2026-09-26.md B1-D and B6, `dups.py`): the
#: loser of each is retired as `duplicate_of:<survivor id>`, deleting nothing - scope-e4's two cells
#: and its three survivor checks (`duplicate_survivor_invariants`). Two things differ from the Chiapa
#: hide and scope-e4. The pairs are owner-decided, not found by the 100 m rule: two lie 290 m and
#: 470 m apart, so the survivor may be as far as the owner-case list's 2 km
#: (`bcases.classify.DUP_MAX_M`). And a loser is not empty - Banias holds 4 content links and 20
#: images - so its premise is not the empty-row count that must be zero but what the decision read
#: it on: its name, how many content links and images it holds (a loser that gained content since
#: the read would be hidden unnoticed), the external ids (the shared Wikidata item and Wikipedia
#: title) the pair is one site by - and the same for its survivor, named per loser in
#: `DUP_SURVIVORS`: a survivor renamed or re-keyed since the read refuses the plan, in the same
#: transaction as the write (guard 5), not only the survivor checks after it.
DUP_RETIRE_METRES = 2000
#: loser id -> survivor id; `dups.PAIRS` holds the same five pairs (a test holds the two together).
DUP_SURVIVORS = {
    "ae2ca7b1-89da-46cb-8924-f9d04dd5da2e": "ce7db300-8777-425d-917a-2f6d9f325b58",
    "3ebb514f-ac4a-4913-b54b-409bcc29eff4": "51daf6c9-25d3-4818-8857-0543f1203c57",
    "dafc7527-c6c8-45c3-8c7d-4813d20a4dcf": "d41368ba-6aa2-4b75-adf4-8f2cd3cc7e4d",
    "f23a31c3-6833-4df6-8583-3b3930b5a74f": "21ac323f-7214-4891-9499-74e55c3d7d56",
    "f967e3c4-fc5b-4cd0-91d1-06030d51e31c": "0d8af59c-71cb-4ff6-9620-3eb1faf2ebd3",
}
_SURVIVOR_OF = (
    "CASE CAST(u.id AS text) "
    + " ".join(f"WHEN {sql_literal(k)} THEN {sql_literal(v)}" for k, v in DUP_SURVIVORS.items())
    + " END"
)
DUP_RETIRE_PREMISE_SQL = (
    f"u.name || ' | ' || {EMPTY_ROW_PREMISE_SQL} || ' | ' || {NAME_FIX_PREMISE_SQL} "
    "|| ' | survivor ' || coalesce((SELECT s.name || ' | ' || "
    f"{external_ids_sql('s')} FROM unified_sites s WHERE CAST(s.id AS text) = {_SURVIVOR_OF}), '')"
)
DUP_RETIRE = Lane(
    name="dup-retire",
    key_prefix="dup-retire",
    run_stamp="2026-10-01_mechanical-dup-retire",
    test_id="O9/duplicate-retire",
    confidence="authoritative",
    label="O9 duplicate retirement",
    plan_table="_dup_retire_plan",
    out_dir_name="mechanical_dups",
    post_commit_residual=RETIRED_DUPLICATES,
    rehearsal_residual=RETIRED_DUPLICATES,
    premise_sql=DUP_RETIRE_PREMISE_SQL,
    lock_timeout=LOCK_TIMEOUT,
    statement_timeout=STATEMENT_TIMEOUT,
    cells=DUPLICATE_HIDE_CELLS,
    site_invariants=duplicate_survivor_invariants(DUP_RETIRE_METRES),
)
DUP_RETIRE_READBACK = journal_readback(
    DUP_RETIRE,
    [
        *scope_status_counts(),
        _RETIRED_DUPLICATE_ROWS,
        _STATUS_WITHOUT_REASON,
        _DUPLICATE_SURVIVOR_GONE,
        (
            f"retired duplicates whose survivor lies further than {DUP_RETIRE_METRES} m",
            f"FROM unified_sites u WHERE u.source_id = 'ancient_nerds' AND {is_retired('u')} "
            f"AND EXISTS (SELECT 1 FROM unified_sites s WHERE {_NAMES_SURVIVOR} AND "
            f"{_survivor_far(DUP_RETIRE_METRES)})",
        ),
    ],
)
LANES[DUP_RETIRE.name] = DUP_RETIRE
LANE_READBACKS[DUP_RETIRE.name] = DUP_RETIRE_READBACK

# ----------------------------------- D14 and D25: merge the duplicates, parents of components
#: The three lane families of the identity workstream (owner decisions D14 and D25 of 2026-10-08),
#: one lane per wave of at most 100 sites, each with a run stamp, a key prefix and a directory of
#: its own - a stamp is applied once (`apply.py` refuses a stamp that journals rows already):
#:
#: * `dup-merge-move-<wave>` - a **row lane**: the images, content links and the name row of a
#:   duplicate go to the survivor, in one transaction (`MOVE_CELLS`);
#: * `dup-merge-retire-<wave>` - the loser is retired as `duplicate_of:<survivor>`, `dup-retire`'s
#:   two cells and three survivor checks, its pairs read from the wave's `PAIRS.json`;
#: * `parent-<wave>` - `parent_site_id` of a component site (`PARENT_CELLS`).
#:
#: The order is move, then retire; the reversal is retire, then move (the retire's premise counts
#: what the loser holds after the move, so the retire's reversal must come first).
_WAVE = r"\d{4}-\d{2}-\d{2}[a-z]?"
DUP_MERGE_MOVE_LANE = re.compile(rf"^dup-merge-move-({_WAVE})\Z")
DUP_MERGE_RETIRE_LANE = re.compile(rf"^dup-merge-retire-({_WAVE})\Z")
PARENT_LANE = re.compile(rf"^parent-({_WAVE})\Z")
#: Every lane of the family; `readback_for` reads one regex.
IDENTITY_LANE = re.compile(rf"^(?:dup-merge-(?:move|retire)|parent)-({_WAVE})\Z")
DUP_MERGE_ROOT = "mechanical_dup_merge"
PARENT_ROOT = "mechanical_parent"
PAIRS_FILE = "PAIRS.json"
#: Where the run tree lives (`output/remediation/`, gitignored): a wave's `PAIRS.json` is read from
#: there, by the lane factory and by the planners, so the lane and its plan name the same pairs.
REMEDIATION_ROOT = Path(__file__).resolve().parents[3] / "output" / "remediation"
PARENT_METRES = 5000
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")


@dataclass(frozen=True)
class MergePair:
    """One duplicate pair of a wave: the loser, the survivor it moves onto and the distance the
    survivor may be at (`DUP_RETIRE_METRES` unless the wave's decision gives evidence for more)."""

    loser: str
    survivor: str
    metres_limit: int = DUP_RETIRE_METRES

    def __post_init__(self) -> None:
        if not _UUID.match(self.loser) or not _UUID.match(self.survivor):
            raise ValueError(f"{self.loser!r} / {self.survivor!r}: a pair is two lower-case uuids")
        if self.loser == self.survivor:
            raise ValueError(f"{self.loser}: a site is not its own survivor")
        if self.metres_limit < DUP_RETIRE_METRES:
            raise ValueError(
                f"{self.loser}: the limit {self.metres_limit} m is below the default "
                f"{DUP_RETIRE_METRES} m - a limit only ever widens, with evidence"
            )


def check_wave(wave: str) -> None:
    """`wave` is a date label like `2026-10-10` or `2026-10-10b`: the only labels `resolve_lane` finds."""
    if re.match(rf"^{_WAVE}\Z", wave) is None:
        raise ValueError(f"{wave!r} is not a wave label like 2026-10-10 or 2026-10-10b")


def check_pairs(pairs: Sequence[MergePair]) -> None:
    """A wave's pairs: one pair per loser, and no survivor that is another pair's loser - a chain
    retires the survivor of the pair before it, and the duplicates pointing at it with it."""
    if not pairs:
        raise ValueError("a wave holds at least one pair")
    losers = [p.loser for p in pairs]
    if len(set(losers)) != len(losers):
        raise ValueError("a loser appears in two pairs of the wave")
    chained = sorted({p.survivor for p in pairs} & set(losers))
    if chained:
        raise ValueError(f"{chained}: a survivor is another pair's loser - a chain, not a pair")


def pairs_path(wave: str, root: Path | None = None) -> Path:
    """`<run tree>/mechanical_dup_merge/<wave>/PAIRS.json`."""
    check_wave(wave)
    return (root or REMEDIATION_ROOT) / DUP_MERGE_ROOT / wave / PAIRS_FILE


def load_pairs(wave: str, root: Path | None = None) -> tuple[MergePair, ...]:
    """The pairs of a wave, read from its `PAIRS.json`: `{"wave": W, "pairs": [{"loser",
    "survivor", "metres_limit"?}, ...]}`. A file of another wave is refused."""
    path = pairs_path(wave, root)
    if not path.exists():
        raise FileNotFoundError(f"{path} does not exist - plan the wave first (dup_merge.py waves)")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("wave") != wave:
        raise ValueError(f"{path} is the file of wave {data.get('wave')!r}, not {wave!r}")
    pairs = tuple(
        MergePair(p["loser"], p["survivor"], int(p.get("metres_limit", DUP_RETIRE_METRES)))
        for p in data["pairs"]
    )
    check_pairs(pairs)
    return pairs


def _pair_case(subject: str, pairs: Sequence[MergePair], pick: str) -> str:
    """SQL: `CASE <subject> WHEN '<loser>' THEN <pair.pick> ... END` - the lane's own data, the way
    `DUP_RETIRE` names its survivors (`_SURVIVOR_OF`); NULL for a site the lane names no pair for."""
    whens = " ".join(
        f"WHEN {sql_literal(p.loser)} THEN "
        + (sql_literal(p.survivor) if pick == "survivor" else str(p.metres_limit))
        for p in pairs
    )
    return f"CASE {subject} {whens} END"


#: What the move rests on: the loser's name and external ids, its scope status and reason, and its
#: survivor's name and ids. Not the counts of what it holds - the move changes those, and the
#: reversal runs after it. The scope status and reason are there so that the move cannot be undone
#: while the retirement stands: the retirement is rolled back first, then the move, and the move's
#: reversal (guard 5) refuses a loser that is retired.
def _move_premise_sql(pairs: Sequence[MergePair], *, indexed: bool = True) -> str:
    """`indexed=False` is the text of `WAVES_BEFORE_O27`: the survivor found by a text cast of
    every `unified_sites.id`, one full scan per planned site."""
    survivor_of = _pair_case("CAST(u.id AS text)", pairs, "survivor")
    survivor = f"s.id = ({survivor_of})::uuid" if indexed else f"CAST(s.id AS text) = {survivor_of}"
    return (
        f"u.name || ' | ' || {external_ids_sql('u')} || ' | ' || "
        "coalesce(u.scope_status, 'NULL') || ' | ' || coalesce(u.scope_reason, 'NULL') || "
        "' | survivor ' || coalesce((SELECT "
        f"s.name || ' | ' || {external_ids_sql('s')} FROM unified_sites s "
        f"WHERE {survivor}), '')"
    )


#: The cells a duplicate's move writes: its images and content links change site, a hero that
#: would be a second hero is demoted, and its name row becomes an alias of the survivor.
MOVE_CELLS = (
    RowCell("wiki_images", Column("site_id", "uuid")),
    RowCell("wiki_images", Column("is_hero", "boolean", allowed_new_values=("false",))),
    RowCell("site_content_links", Column("site_id", "uuid")),
    RowCell("unified_site_names", Column("site_id", "uuid")),
    RowCell(
        "unified_site_names",
        Column(
            "name_type",
            "character varying",
            max_chars=50,
            allowed_new_values=("alias",),
            fills_null=True,
        ),
    ),
)
#: The waves applied before O27 (2026-11-12): their committed APPLY.sql and ROLLBACK.sql must stay
#: what their plan renders - `--rehearse-rollback` and the rollback itself verify the file against
#: the lane - so they keep the premise and the invariants they were applied with, which compared
#: `CAST(<id> AS text)` with a text and so read all 1.76 M sites (or names) once per planned cell.
WAVES_BEFORE_O27 = frozenset({"2026-11-05"})
#: The site a planned cell moves to, as a uuid, so that its comparison with `unified_sites.id` or a
#: `site_id` is the index's (O27). The plan table holds every cell, and the new value of an
#: `is_hero` or `name_type` cell is no uuid: Postgres does not promise to evaluate the
#: `column_name` test of a WHERE before the cast, so the cast reads the new value only through
#: this CASE, which is NULL (no site) for any other cell.
MOVED_TO_SITE = "(CASE WHEN q.column_name = 'site_id' THEN q.new_value END)::uuid"
#: How the move's invariants name a site, by `indexed`: uuid against uuid, which the primary key
#: and the `site_id` indexes answer, or the text casts of `WAVES_BEFORE_O27`.
_MOVE_IDS = {
    True: {
        "moved_to": f"s.id = {MOVED_TO_SITE}",
        "plan_site": "q.site_id",
        "moved_site": MOVED_TO_SITE,
        "image_of": "w.site_id = t.sid",
        "loser_row": "l.id = t.sid",
        "name_of": "n.site_id = ({survivor})::uuid",
    },
    False: {
        "moved_to": "CAST(s.id AS text) = q.new_value",
        "plan_site": "CAST(q.site_id AS text)",
        "moved_site": "q.new_value",
        "image_of": "CAST(w.site_id AS text) = t.sid",
        "loser_row": "CAST(l.id AS text) = t.sid",
        "name_of": "CAST(n.site_id AS text) = {survivor}",
    },
}


def move_invariants(
    pairs: Sequence[MergePair], *, indexed: bool = True
) -> tuple[RowInvariant, ...]:
    """What the move leaves true, five checks after the write, each with its own probe
    (`rowlane.PROBES`): every moved cell lands on a shown curated site, on the survivor the lane
    names for its site and within that pair's distance, no touched site ends with two live heroes,
    and every loser's name is a name of its survivor. `indexed=False` renders the text the waves of
    `WAVES_BEFORE_O27` were applied with."""
    ids = _MOVE_IDS[indexed]
    moved_to, plan_site, moved_site = ids["moved_to"], ids["plan_site"], ids["moved_site"]
    image_of, loser_row = ids["image_of"], ids["loser_row"]
    survivor_q = _pair_case("CAST(q.site_id AS text)", pairs, "survivor")
    limit_q = _pair_case("CAST(q.site_id AS text)", pairs, "limit")
    survivor_t = _pair_case("CAST(t.sid AS text)", pairs, "survivor")
    name_of = ids["name_of"].format(survivor=survivor_t)
    return (
        RowInvariant(
            says="planned cell(s) move to a site that is not a curated one",
            bad_sql=(
                "FROM {plan} q WHERE q.column_name = 'site_id' AND NOT EXISTS (SELECT 1 FROM "
                f"unified_sites s WHERE {moved_to} AND s.source_id = 'ancient_nerds')"
            ),
            probe="dest-curated",
        ),
        RowInvariant(
            says="planned cell(s) move to a retired site",
            bad_sql=(
                "FROM {plan} q WHERE q.column_name = 'site_id' AND EXISTS (SELECT 1 FROM "
                f"unified_sites s WHERE {moved_to} AND s.source_id = 'ancient_nerds' AND "
                f"{is_retired('s')})"
            ),
            probe="dest-shown",
        ),
        RowInvariant(
            says="planned cell(s) move to a site other than the survivor named for their site "
            "or beyond its distance limit",
            bad_sql=(
                "FROM {plan} q JOIN unified_sites l ON l.id = q.site_id "
                f"WHERE q.column_name = 'site_id' AND (q.new_value IS DISTINCT FROM {survivor_q} "
                f"OR EXISTS (SELECT 1 FROM unified_sites s WHERE {moved_to} AND "
                f"{sphere_metres('s', 'l')} > {limit_q}))"
            ),
            probe="dest-named-near",
        ),
        RowInvariant(
            says="touched site(s) end with more than one live hero",
            bad_sql=(
                f"FROM (SELECT {plan_site} AS sid FROM {{plan}} q UNION SELECT "
                f"{moved_site} FROM {{plan}} q WHERE q.column_name = 'site_id') t WHERE (SELECT "
                f"count(*) FROM wiki_images w WHERE {image_of} AND "
                "w.is_hero IS TRUE AND w.is_excluded IS NOT TRUE) > 1"
            ),
            probe="hero-cell",
        ),
        RowInvariant(
            says="planned site(s) end without their name among the names of their survivor",
            bad_sql=(
                f"FROM (SELECT DISTINCT {plan_site} AS sid FROM {{plan}} q) t "
                f"JOIN unified_sites l ON {loser_row} WHERE NOT EXISTS (SELECT 1 "
                f"FROM unified_site_names n WHERE {name_of} "
                f"AND n.name_normalized = {site_key_sql('l.name')})"
            ),
            probe="alias-cells",
        ),
    )


def _retired_duplicates_holding() -> Residual:
    return Residual(
        "retired duplicates still holding an image or a content link",
        f"{is_retired()} AND scope_reason LIKE {sql_literal(DUPLICATE_PREFIX + '%')} AND "
        "(EXISTS (SELECT 1 FROM wiki_images w WHERE w.site_id = unified_sites.id) OR "
        "EXISTS (SELECT 1 FROM site_content_links c WHERE c.site_id = unified_sites.id))",
    )


def dup_merge_move_lane(wave: str, pairs: Sequence[MergePair]) -> Lane:
    """The row lane of one wave's moves (`dup-merge-move-<wave>`), for exactly `pairs`. A wave of
    `WAVES_BEFORE_O27` keeps the premise and the invariants it was applied with."""
    check_wave(wave)
    check_pairs(pairs)
    residual = _retired_duplicates_holding()
    indexed = wave not in WAVES_BEFORE_O27
    return Lane(
        name=f"dup-merge-move-{wave}",
        key_prefix=f"dup-merge-move-{wave}",
        run_stamp=f"{wave}_mechanical-dup-merge-move",
        test_id="D14/dup-merge-move",
        confidence="two_source",
        label="D14 duplicate move",
        plan_table="_dup_merge_move_plan",
        out_dir_name=f"{DUP_MERGE_ROOT}/{wave}/move",
        post_commit_residual=residual,
        rehearsal_residual=residual,
        premise_sql=_move_premise_sql(pairs, indexed=indexed),
        lock_timeout=LOCK_TIMEOUT,
        statement_timeout=STATEMENT_TIMEOUT,
        row_cells=MOVE_CELLS,
        row_invariants=move_invariants(pairs, indexed=indexed),
    )


def _retire_premise_sql(pairs: Sequence[MergePair]) -> str:
    """The retirement's premise: `DUP_RETIRE`'s - the loser's name, what it holds (after the move),
    its external ids and its survivor's name and ids - and how many live images the survivor has,
    so a loser whose images are shown is never retired onto a survivor that shows none. The
    survivor is found by uuid, through the primary key (O27); no retirement of a wave was planned
    before that, so this text has no older form to keep."""
    survivor_of = _pair_case("CAST(u.id AS text)", pairs, "survivor")
    loser = " || ' | ' || ".join(("u.name", EMPTY_ROW_PREMISE_SQL, NAME_FIX_PREMISE_SQL))
    return (
        loser + " || ' | survivor ' || coalesce((SELECT s.name || ' | ' || "
        f"{external_ids_sql('s')} || ' | live images ' || CAST((SELECT count(*) FROM wiki_images "
        "w WHERE w.site_id = s.id AND w.is_excluded IS NOT TRUE) AS text) "
        f"FROM unified_sites s WHERE s.id = ({survivor_of})::uuid), '')"
    )


def dup_merge_retire_lane(wave: str, pairs: Sequence[MergePair]) -> Lane:
    """The retirement of one wave's losers (`dup-merge-retire-<wave>`): `dup-retire`'s cells,
    residual and survivor checks, over the wave's own pairs and their distance limits."""
    check_wave(wave)
    check_pairs(pairs)
    limits = {p.loser: p.metres_limit for p in pairs if p.metres_limit != DUP_RETIRE_METRES}
    return Lane(
        name=f"dup-merge-retire-{wave}",
        key_prefix=f"dup-merge-retire-{wave}",
        run_stamp=f"{wave}_mechanical-dup-merge-retire",
        test_id="D14/dup-merge-retire",
        confidence="two_source",
        label="D14 duplicate retirement",
        plan_table="_dup_merge_retire_plan",
        out_dir_name=f"{DUP_MERGE_ROOT}/{wave}/retire",
        post_commit_residual=RETIRED_DUPLICATES,
        rehearsal_residual=RETIRED_DUPLICATES,
        premise_sql=_retire_premise_sql(pairs),
        lock_timeout=LOCK_TIMEOUT,
        statement_timeout=STATEMENT_TIMEOUT,
        cells=DUPLICATE_HIDE_CELLS,
        site_invariants=(
            *duplicate_survivor_invariants(DUP_RETIRE_METRES, limits),
            decided_survivor_invariant(pairs),
        ),
    )


def decided_survivor_invariant(pairs: Sequence[MergePair]) -> SiteInvariant:
    """A loser retires onto the survivor the wave decided for it - the move lane's `dest-named-near`
    for the retirement. The three survivor checks ask whether the named row is curated, shown and
    near; this asks whether it is *the* row. It comes after them, so its probe names a row that
    passes all three (`PROBE_NEIGHBOUR`) and only this check refuses it."""
    survivor_of = _pair_case("CAST(u.id AS text)", pairs, "survivor")
    return SiteInvariant(
        says="planned site(s) retire onto a survivor other than the one decided for them",
        predicate=f"u.scope_reason IS DISTINCT FROM {sql_literal(DUPLICATE_PREFIX)} || {survivor_of}",
        probe_column="scope_reason",
        probe_values=(f"{DUPLICATE_PREFIX}{PROBE_NEIGHBOUR}",),
        probe_name="survivor-decided",
    )


def survivor_neighbour_sql(
    loser: str, survivor: str, planned: Sequence[str], metres: int = DUP_RETIRE_METRES
) -> str:
    """SQL: the nearest curated shown site within `metres` of `loser` that is neither its survivor
    nor a site the plan writes (a planned loser is retired inside the probe's transaction)."""
    others = ", ".join(sql_literal(site) for site in sorted(planned))
    return (
        "SELECT CAST(s.id AS text) AS id FROM unified_sites s, unified_sites u "
        f"WHERE CAST(u.id AS text) = {sql_literal(loser)} AND s.source_id = 'ancient_nerds' "
        f"AND {not_retired('s')} AND CAST(s.id AS text) <> {sql_literal(survivor)} "
        f"AND CAST(s.id AS text) NOT IN ({others}) AND {sphere_metres('s', 'u')} <= {metres} "
        f"ORDER BY {sphere_metres('s', 'u')}, s.id LIMIT 1"
    )


#: A component site's parent (`parent_site_id`, NULL on every row until now): the child's name,
#: country and point are what the decision rests on. The parent's own validity is the invariants'.
PARENT_CELLS = (Column("parent_site_id", "uuid", fills_null=True),)
PARENT_PREMISE_SQL = (
    "u.name || ' | ' || coalesce(u.country, 'NULL') || ' | ' || CAST(u.lat AS text) || ', ' || "
    "CAST(u.lon AS text)"
)
_PARENT = "s.id = u.parent_site_id AND s.source_id = 'ancient_nerds'"


def parent_invariants(metres: int = PARENT_METRES) -> tuple[SiteInvariant, ...]:
    """A child's parent is a shown curated site of its country within `metres`, at depth one: four
    checks after the write, each probed with a value of its own kind (a site that is its own parent
    is the site's own id, `PROBE_SELF`). The first three are disjoint; the fourth is probed with
    a parent that passes them."""
    return (
        SiteInvariant(
            says="planned site(s) name no curated site as their parent",
            predicate=f"NOT EXISTS (SELECT 1 FROM unified_sites s WHERE {_PARENT})",
            probe_column="parent_site_id",
            # `parent_site_id` is a foreign key to `unified_sites.id`: a probe value must be a
            # row that exists, so these are three GeoNames rows (read on production 2026-10-09).
            probe_values=(
                "8db5555a-a9a3-417b-944c-6ec0c04de0db",  # GeoNames Chiapa de Corzo
                "0000a084-b9f4-4d8c-a217-08c6d688ca23",  # GeoNames Seminary Palace
                "0000db0b-1961-45ce-b069-e7fa36aff1ac",  # GeoNames Killusty Castle
            ),
            probe_name="parent-not-curated",
        ),
        SiteInvariant(
            says="planned site(s) name a retired site as their parent",
            predicate=f"EXISTS (SELECT 1 FROM unified_sites s WHERE {_PARENT} AND {is_retired('s')})",
            probe_column="parent_site_id",
            probe_values=(
                "04d8ce82-4fa3-4e48-88b7-bb41b354260c",  # Olympos Ruins
                "07fb4e2f-26e5-4720-a949-9c28d4712e11",  # Templo Romano Evora
                "13c3f25f-3887-49c1-9492-cf7e512e5782",  # Alba Fucens
            ),
            probe_name="parent-retired",
        ),
        SiteInvariant(
            says=f"planned site(s) name a parent in another country or further than {metres} m",
            predicate=(
                f"EXISTS (SELECT 1 FROM unified_sites s WHERE {_PARENT} AND {not_retired('s')} "
                f"AND (s.country IS DISTINCT FROM u.country OR {sphere_metres('s', 'u')} > {metres}))"
            ),
            probe_column="parent_site_id",
            probe_values=(
                "30d3fb78-6b80-42f9-87f8-7616e63bec4f",  # Tikal
                "74145e9b-76a6-48de-a902-08ecb2f1f7bb",  # Achladia
                "6aa4c8de-3794-42fe-b68e-6b6ab77bd8ed",  # Delphinion
            ),
            probe_name="parent-far",
        ),
        SiteInvariant(
            says="planned site(s) are their own parent or sit in a chain",
            predicate=(
                "EXISTS (SELECT 1 FROM unified_sites s WHERE "
                "s.id = u.parent_site_id AND s.parent_site_id IS NOT NULL) OR EXISTS (SELECT 1 "
                "FROM unified_sites c WHERE c.parent_site_id = u.id)"
            ),
            probe_column="parent_site_id",
            probe_values=(PROBE_SELF,),
            probe_name="parent-depth",
        ),
    )


_HAS_PARENT = Residual(
    "curated sites that name a parent",
    "parent_site_id IS NOT NULL",
)


def parent_lane(wave: str) -> Lane:
    """The `parent_site_id` fill of one wave (`parent-<wave>`)."""
    check_wave(wave)
    return Lane(
        name=f"parent-{wave}",
        key_prefix=f"parent-{wave}",
        run_stamp=f"{wave}_mechanical-parent",
        test_id="D25/parent-site",
        confidence="one_source",
        label="D25 parent site",
        plan_table="_parent_plan",
        out_dir_name=f"{PARENT_ROOT}/{wave}",
        post_commit_residual=_HAS_PARENT,
        rehearsal_residual=_HAS_PARENT,
        premise_sql=PARENT_PREMISE_SQL,
        lock_timeout=LOCK_TIMEOUT,
        statement_timeout=STATEMENT_TIMEOUT,
        cells=PARENT_CELLS,
        site_invariants=parent_invariants(),
    )


_ALL_CURATED = (
    "FROM {table} x JOIN unified_sites u ON u.id = x.site_id WHERE u.source_id = 'ancient_nerds'"
)


@functools.cache
def identity_readback(lane: Lane) -> str:
    """The read-only verification of an identity wave, before and after its write.

    Every family prints the journal metrics of `journal_readback` and its own measures: the move
    the totals that must not change (a move shifts rows between curated sites) and what is left on
    retired duplicates; the retirement the survivor checks; the parents the depth, country and
    distance of every child.
    """
    if DUP_MERGE_MOVE_LANE.match(lane.name) is not None:
        live_heroes = (
            "FROM (SELECT w.site_id FROM wiki_images w JOIN unified_sites u ON u.id = w.site_id "
            "WHERE u.source_id = 'ancient_nerds' AND w.is_hero IS TRUE AND w.is_excluded IS NOT "
            "TRUE GROUP BY w.site_id HAVING count(*) > 1) x"
        )
        return journal_readback(
            lane,
            [
                (
                    lane.post_commit_residual.metric,
                    _CURATED_ROWS + lane.post_commit_residual.predicate,
                ),
                ("wiki_images rows of curated sites", _ALL_CURATED.format(table="wiki_images")),
                (
                    "site_content_links rows of curated sites",
                    _ALL_CURATED.format(table="site_content_links"),
                ),
                (
                    "unified_site_names rows of curated sites",
                    _ALL_CURATED.format(table="unified_site_names"),
                ),
                ("curated sites with more than one live hero", live_heroes),
                (
                    "retired duplicates whose name is not among the names of their survivor",
                    "FROM unified_sites d WHERE d.source_id = 'ancient_nerds' AND "
                    f"{is_retired('d')} AND d.scope_reason LIKE 'duplicate_of:%' AND NOT EXISTS "
                    "(SELECT 1 FROM unified_site_names n WHERE CAST(n.site_id AS text) = "
                    "substring(d.scope_reason from 14 for 36) AND n.name_normalized = "
                    f"{site_key_sql('d.name')})",
                ),
                _DUPLICATE_SURVIVOR_GONE,
            ],
        )
    if DUP_MERGE_RETIRE_LANE.match(lane.name) is not None:
        return journal_readback(
            lane,
            [
                *scope_status_counts(),
                _RETIRED_DUPLICATE_ROWS,
                _STATUS_WITHOUT_REASON,
                _DUPLICATE_SURVIVOR_GONE,
                (
                    "retired duplicates with a live image whose survivor shows none",
                    "FROM unified_sites d WHERE d.source_id = 'ancient_nerds' AND "
                    f"{is_retired('d')} AND d.scope_reason LIKE 'duplicate_of:%' AND EXISTS "
                    "(SELECT 1 FROM wiki_images w WHERE w.site_id = d.id AND w.is_excluded IS NOT "
                    "TRUE) AND NOT EXISTS (SELECT 1 FROM wiki_images w WHERE CAST(w.site_id AS "
                    "text) = substring(d.scope_reason from 14 for 36) AND w.is_excluded IS NOT "
                    "TRUE)",
                ),
            ],
        )
    kids = _CURATED_ROWS + "parent_site_id IS NOT NULL"
    child = (
        "FROM unified_sites c JOIN unified_sites p ON p.id = c.parent_site_id WHERE "
        "c.source_id = 'ancient_nerds' AND "
    )
    return journal_readback(
        lane,
        [
            ("curated sites that name a parent", kids),
            (
                "curated children whose parent is retired or not curated",
                child + f"(p.source_id <> 'ancient_nerds' OR {is_retired('p')})",
            ),
            (
                "curated children in another country than their parent",
                child + "p.country IS DISTINCT FROM c.country",
            ),
            (
                f"curated children further than {PARENT_METRES} m from their parent",
                child + f"{sphere_metres('p', 'c')} > {PARENT_METRES}",
            ),
            (
                "curated sites in a chain (a child that is a parent, or its own parent)",
                "FROM unified_sites c WHERE c.source_id = 'ancient_nerds' AND "
                "c.parent_site_id IS NOT NULL AND (c.parent_site_id = c.id OR EXISTS "
                "(SELECT 1 FROM unified_sites p WHERE p.id = c.parent_site_id AND "
                "p.parent_site_id IS NOT NULL) OR EXISTS (SELECT 1 FROM unified_sites k WHERE "
                "k.parent_site_id = c.id))",
            ),
        ],
    )


def identity_lane(name: str) -> Lane | None:
    """The lane of the identity family called `name`, or `None` when `name` is none of them. A
    move or retirement wave is built from its `PAIRS.json` (`KeyError` while there is none)."""
    move = DUP_MERGE_MOVE_LANE.match(name)
    retire = DUP_MERGE_RETIRE_LANE.match(name)
    parent = PARENT_LANE.match(name)
    if parent is not None:
        return parent_lane(parent.group(1))
    if move is None and retire is None:
        return None
    wave = (move or retire).group(1)  # type: ignore[union-attr]
    try:
        pairs = load_pairs(wave)
    except FileNotFoundError as exc:
        raise KeyError(f"{name}: {exc}") from exc
    return dup_merge_move_lane(wave, pairs) if move else dup_merge_retire_lane(wave, pairs)


# ------------------------------------------- the card disclosure correction (lane WB, 2026-10-01)
#: Lane WB's disclosure correction (`card_disclosure.py`): one step of at most 100 sites per lane,
#: `card-disclosure-sNNN`, built by `card_disclosure.lane_of` (it needs the pinned site list).
CARD_DISCLOSURE_LANE = re.compile(r"^card-disclosure-s(\d{3})\Z")
#: Lane WB's exact-disclosure correction (`card_disclosure_exact.py`, owner decision D56 of
#: 2026-10-24): `card-exact-sNNN`, built by `card_disclosure_exact.lane_of` (the pinned site list).
CARD_EXACT_LANE = re.compile(r"^card-exact-s(\d{3})\Z")
#: The identity package's wave lanes (`mechanical/identity_lanes.py`, owner decisions D13, D20, D23 of
#: 2026-10-08): `scope-window-<wave>`, `name-clean-<wave>`, `retarget-name-<wave>`, `spoken-<wave>`,
#: the un-retire `scope-unretire-<wave>` (D58, D50) and its D84 country lane `country-d84-<wave>`,
#: the two pinned points of 2026-12-21, `country-point-<wave>`, and the values the owner approved on
#: 2026-12-25, `owner-values-<wave>` (D170).
IDENTITY_WAVE_LANE = re.compile(
    r"^(?:scope-window|scope-unretire|country-d84|country-point|owner-values|name-clean|retarget-name"
    r"|spoken)"
    r"-\d{4}-\d{2}-\d{2}[a-z]?\Z"
)


def resolve_lane(name: str) -> Lane:
    """The lane called `name`: a registered one, a scope-review wave, a WD1/WD3/WD4/wd5 fields step,
    a residue period-label step, a lane-WB teaser step or disclosure-correction step (either
    correction), a period or
    point provenance-marker step, a duplicate merge (`dup-merge-move-<wave>`,
    `dup-merge-retire-<wave>`; both read the wave's `PAIRS.json`) or parent (`parent-<wave>`) wave,
    a site_type merge step (`site-type-merge-<wave>-sNNN`, over the pinned map), a card_stats
    extension step (`card-stats-ext-<wave>-sNNN`) or a card_stats wave. `KeyError` otherwise.

    The card_stats lanes are built by `card_stats.card_stats_lane`, imported here and only here:
    their owned values are the card generator's own, and importing the API package is not a cost
    every other lane should pay. The residue period-label lanes come from `residue_period.lane_of`
    for the same reason: the label is the owner's decision, written out in that one module.
    """
    if name in LANES:
        return LANES[name]
    identity = identity_lane(name)
    if identity is not None:
        return identity
    review = SCOPE_REVIEW_LANE.match(name)
    if review is not None:
        return scope_review_lane(review.group(1))
    fields = FIELDS_LANE.match(name)
    if fields is not None:
        return fields_lane(fields.group(2), int(fields.group(3)), fields.group(1))
    label_lane = PERIOD_LABEL_LANE.match(name)
    if label_lane is not None:
        from mechanical.residue_period import lane_of as residue_lane_of

        return residue_lane_of(label_lane.group(1), label_lane.group(2))
    if TEASER_LANE.match(name):
        from mechanical.teaser import lane_of

        return lane_of(name)
    if FIELD_PROV_LANE.match(name):
        from mechanical.field_prov import lane_of as field_prov_lane_of

        return field_prov_lane_of(name)
    if CARD_DISCLOSURE_LANE.match(name):
        from mechanical.card_disclosure import lane_of as disclosure_lane_of

        return disclosure_lane_of(name)
    if CARD_EXACT_LANE.match(name):
        from mechanical.card_disclosure_exact import lane_of as exact_lane_of

        return exact_lane_of(name)
    if IDENTITY_WAVE_LANE.match(name):
        from mechanical.identity_lanes import lane_of as identity_wave_lane_of

        return identity_wave_lane_of(name)
    if SITE_TYPE_MERGE_LANE.match(name):
        from mechanical.site_type_merge import lane_of as merge_lane_of

        return merge_lane_of(name)
    if CARD_STATS_EXT_LANE.match(name):
        from mechanical.card_stats_ext import lane_of as ext_lane_of

        return ext_lane_of(name)
    if PERIOD_FIX_LANE.match(name):
        from mechanical.period_fix import lane_of as period_fix_lane_of

        return period_fix_lane_of(name)
    match = CARD_STATS_LANE.match(name)
    if match is None:
        raise KeyError(name)
    from mechanical.card_stats import card_stats_lane

    return card_stats_lane(match.group(1))
