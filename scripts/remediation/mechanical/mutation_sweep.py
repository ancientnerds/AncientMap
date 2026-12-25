"""Mutation sweep for the mechanical lanes: every guard must be able to fail.

Each case removes or inverts exactly one guard and asks the named test to go red. A case that stays
green means the guard is not actually covered by its test.

A case counts as **fired** only when every one of these holds:

* the needle occurs exactly once in its file, matched in the file's own line endings;
* the mutant compiles - a mutant that is a SyntaxError proves nothing about any test;
* the named test PASSED against the unmutated file, and was not skipped;
* the named test is reported FAILED, by name, against the mutant.

Anything else fails the sweep: a SKIPPED case (needle count != 1), an INVALID one (the mutant does
not compile), an UNPROVEN one (the named test does not pass, or is skipped, on the original), an
ERRORED one (pytest could not run the named test against the mutant) and, of course, a SURVIVED one.

Why the rules are this strict (measured 2026-09-22, recorded in AUDIT_LOG.md): the delivered sweep
counted a skipped case as fired, and counted any non-zero pytest exit as fired. Its `if False:`
replacement dropped the guard's indentation, so 17 of its 30 mutants were IndentationErrors that
failed *collection* - the named test never ran - and on a CRLF checkout 3 more needles matched
nothing. The printed result was still `cases: 30  fired: 30  survived: 0`, exit 0.
"""

from __future__ import annotations

import ast
import hashlib
import re
import subprocess
import sys
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
MECHANICAL = REPO / "scripts/remediation/mechanical"
PLAN = MECHANICAL / "plan.py"
APPLY = MECHANICAL / "apply.py"
LANE = MECHANICAL / "lane.py"
UK = MECHANICAL / "uk_parts.py"
PERIOD = MECHANICAL / "period_name.py"
SHAPE = MECHANICAL / "site_type_shape.py"
TEXT = REPO / "pipeline/utils/text.py"
PROD_WRITE = REPO / "scripts/remediation/prod_write.py"
JOURNAL_CHAIN = REPO / "scripts/remediation/journal_chain.py"
CARD_STATS = MECHANICAL / "card_stats.py"
SCOPE = MECHANICAL / "scope.py"
REVERSAL = MECHANICAL / "reversal.py"
GENERATOR = REPO / "api/cardgame/generator.py"
TESTFILE = "tests/remediation/test_mechanical.py"
UK_TESTS = "tests/remediation/test_mechanical_uk.py"
PERIOD_TESTS = "tests/remediation/test_mechanical_period_name.py"
SHAPE_TESTS = "tests/remediation/test_mechanical_site_type.py"
PROD_TESTS = "tests/remediation/test_prod_write.py"
CHAIN_TESTS = "tests/remediation/test_journal_chain.py"
LOADER_TESTS = "tests/remediation/test_mechanical_loaders.py"
CELL_TESTS = "tests/remediation/test_mechanical_cells.py"
CARD_TESTS = "tests/remediation/test_mechanical_card_stats.py"
SCOPE_TESTS = "tests/remediation/test_mechanical_scope.py"
REVERSAL_TESTS = "tests/remediation/test_mechanical_reversal.py"
GENERATOR_TESTS = "tests/api/test_cardgame_generator_stats.py"

#: The interpreter that runs the sweep runs the tests too: a hard-coded `.venv` path does not exist in
#: a git worktree, and a second interpreter could test different packages than the one reporting.
PY = sys.executable

FIRED = "fired"
SURVIVED = "SURVIVED"
SKIPPED = "SKIPPED"
INVALID = "INVALID"
UNPROVEN = "UNPROVEN"
ERRORED = "ERRORED"


@dataclass(frozen=True)
class Case:
    """One guard, the edit that removes it, and the test that has to notice."""

    label: str
    path: Path
    old: str
    new: str
    test: str
    testfile: str = TESTFILE


def falsify(needle: str) -> str:
    """The same `if` guard with its condition replaced by `False`, at the guard's own indentation.

    The indentation is the point: `if False:` at column 0 inside a function body is an
    IndentationError, and a mutant that does not compile fails every test in the file for a reason
    that has nothing to do with the guard.
    """
    first, sep, rest = needle.partition("\n")
    stripped = first.strip()
    if not (stripped.startswith("if ") and stripped.endswith(":")):
        raise ValueError(f"not an if-guard needle: {first!r}")
    indent = first[: len(first) - len(first.lstrip(" "))]
    return f"{indent}if False:{sep}{rest}"


def guard(label: str, path: Path, needle: str, test: str, testfile: str = TESTFILE) -> Case:
    """A case that turns the guard's `if` condition into `False`."""
    return Case(label, path, needle, falsify(needle), test, testfile)


CASES: list[Case] = [
    guard(
        "finding not applicable",
        PLAN,
        "    if not finding.applicable:",
        "test_a_review_finding_is_refused",
    ),
    guard(
        "curated source only",
        PLAN,
        "    if site.source_id != CURATED_SOURCE:",
        "test_a_row_of_another_source_is_refused",
    ),
    guard(
        "snapshot matches live",
        PLAN,
        "    if snapshot_country is not None and snapshot_country != site.country:",
        "test_a_snapshot_value_the_database_no_longer_holds_is_refused",
    ),
    guard(
        "finding not stale",
        PLAN,
        "    if finding.current_value != site.country:",
        "test_a_stale_finding_is_refused",
    ),
    guard(
        "canonical equals proposal",
        PLAN,
        "    if canonical != finding.proposed_value:",
        "test_a_canonical_form_that_disagrees_with_the_proposal_is_refused",
    ),
    guard(
        "ISO code unchanged",
        PLAN,
        "    if old_iso is None or new_iso is None or old_iso != new_iso:",
        "test_a_write_that_would_change_the_iso_code_is_refused",
    ),
    guard(
        "value is a frontend key",
        PLAN,
        "    if value not in codes or codes[value] != new_iso:",
        "test_a_frontend_map_that_carries_another_code_is_refused",
    ),
    guard(
        "point inside the polygon",
        PLAN,
        '    if not ok:\n        return refuse("geography-contradicts"',
        "test_a_point_in_another_country_is_refused",
    ),
    guard(
        "wikidata non-contradicting",
        PLAN,
        "    if witness_ok is False:",
        "test_an_external_contradiction_refuses",
    ),
    guard(
        "fixed point",
        PLAN,
        "    if not _is_canonical(value, dict(codes), normalize):",
        "test_a_value_the_census_would_flag_again_is_refused",
    ),
    guard(
        "the value is a change",
        PLAN,
        "    if value == site.country:",
        "test_a_reduction_that_changes_nothing_is_refused",
    ),
    Case(
        "preferred rank is decisive",
        PLAN,
        '    preferred = [c for c in claims if c.get("rank") == "preferred"]',
        "    preferred = []",
        "test_history_beside_a_preferred_country_is_not_a_contradiction",
    ),
    Case(
        "compound needs a state",
        PLAN,
        "            countries = [p for p in known if names_a_country(atlas, p)]",
        "            countries = known",
        "test_compound_reduces_to_the_state_not_the_territory",
    ),
    Case(
        "Natural Earth names the state",
        PLAN,
        "    return any(key == _fold(f.admin) or key in f.name_keys for f in atlas.features)",
        "    return True",
        "test_both_vocabularies_know_the_territory_as_chile",
    ),
    Case(
        "compound refuses two countries",
        PLAN,
        "        if len({_iso(p, normalize) for p in known}) == 1 and known:",
        '        return known[0], "compound-label"\n'
        "        if len({_iso(p, normalize) for p in known}) == 1 and known:",
        "test_two_candidate_countries_refuse",
    ),
    guard(
        "plan-side source check",
        APPLY,
        "    if source != CURATED_SOURCE:",
        "test_a_foreign_source_is_refused",
    ),
    guard(
        "plan-side old value",
        APPLY,
        "    if not r.old_value:",
        "test_the_plan_side_mirror_refuses_a_corrupt_record",
    ),
    guard(
        "plan-side new value",
        APPLY,
        "    if not r.new_value:",
        "test_the_plan_side_mirror_refuses_a_corrupt_record",
    ),
    guard(
        "plan-side is a change",
        APPLY,
        "    if r.new_value == r.old_value:",
        "test_the_plan_side_mirror_refuses_a_corrupt_record",
    ),
    guard(
        "plan-side column length",
        APPLY,
        "    if len(r.new_value) > lane.max_chars:",
        "test_the_plan_side_mirror_refuses_a_corrupt_record",
    ),
    guard(
        "plan-side evidence",
        APPLY,
        "        if not r.reason or not r.evidence:",
        "test_the_plan_side_mirror_refuses_a_corrupt_record",
    ),
    guard(
        "plan-side duplicates",
        APPLY,
        "        if cell in seen:",
        "test_the_same_site_twice_is_refused",
    ),
    Case(
        "no empty transaction",
        APPLY,
        '    if not records:\n        raise PlanError("refusing to render a transaction with no rows")',
        "    if not records:\n        pass",
        "test_an_empty_plan_is_refused",
    ),
    guard(
        "rollback written first",
        APPLY,
        "    if not rollback_path.exists():",
        "test_emit_refuses_when_the_rollback_does_not_exist",
    ),
    guard(
        "statement must commit",
        APPLY,
        "    if commits != 1:\n        raise PlanError(",
        "test_a_statement_without_a_commit_cannot_be_rehearsed",
    ),
    Case(
        "rollback rehearsal must commit",
        APPLY,
        '    head = _before_the_one_commit(sql, "ROLLBACK.sql")',
        '    head = sql.partition("\\nCOMMIT;\\n")[0]',
        "test_a_rollback_without_a_commit_cannot_be_rehearsed",
    ),
    Case(
        "in-transaction scope guard",
        APPLY,
        'add(f"     WHERE u.id IS NULL OR u.source_id <> {_literal(source)};")',
        'add("     WHERE u.id IS NULL;")',
        "test_the_scope_guard_names_the_curated_source",
    ),
    Case(
        "journal reconciles the data",
        APPLY,
        "row(s) outside ",
        "row(s) next to ",
        "test_the_journal_is_reconciled_inside_the_transaction",
    ),
    Case(
        "the write uses the old value",
        APPLY,
        "            r.old_value, r.new_value,",
        "            r.new_value, r.new_value,",
        "test_the_conditional_write_uses_the_planned_old_value",
    ),
    Case(
        "the read-back names its run",
        APPLY,
        'VERIFY_SQL = f"""\\',
        'VERIFY_SQL = """\\',
        "test_the_verify_statement_names_the_run_it_reads_back",
    ),
    Case(
        "the reversal must exist",
        APPLY,
        '    if not path.exists():\n        raise PlanError(f"{path} does not exist - there is no '
        'reversal to rehearse")',
        "    if not path.exists():\n        pass",
        "test_the_rollback_rehearsal_refuses_without_a_reversal",
    ),
    # ------------------------------------------------------------------ the lane (2026-09-22)
    guard(
        "plan-side owned value",
        APPLY,
        "    if lane.allowed_new_values and owned not in lane.allowed_new_values:",
        "test_the_plan_side_mirror_refuses_a_value_the_lane_does_not_own",
    ),
    Case(
        "plan-side reversal owns its old value",
        APPLY,
        "    owned = r.old_value if rollback else r.new_value",
        "    owned = r.new_value",
        "test_a_reversal_that_undoes_a_value_the_lane_never_wrote_is_refused",
    ),
    guard(
        "plan-side premise required",
        APPLY,
        "        if lane.premise_sql is not None and r.premise is None:",
        "test_a_lane_with_a_premise_refuses_a_record_without_one",
    ),
    guard(
        "plan-side premise nobody checks",
        APPLY,
        "        if lane.premise_sql is None and r.premise is not None:",
        "test_a_lane_without_a_premise_refuses_one_it_would_not_check",
    ),
    guard(
        "rendered guard 4 (owned values)",
        APPLY,
        "    if lane.allowed_new_values:\n        owned = ",
        "test_the_fourth_guard_is_rendered_only_for_a_lane_that_owns_its_values",
    ),
    Case(
        "rendered guard 4 reads the old value on a reversal",
        APPLY,
        '        owned = "p.old_value" if rollback else "p.new_value"',
        '        owned = "p.new_value"',
        "test_the_uk_reversal_undoes_only_values_the_lane_owns",
    ),
    guard(
        "rendered guard 5 (premise)",
        APPLY,
        '    if premise:\n        add(\n            "    -- scope guard 5',
        "test_the_fifth_guard_conditions_the_write_on_its_premise",
    ),
    Case(
        "the writer journals the lane's test id",
        APPLY,
        'f"            {_literal(lane.test_id)}, {_literal(run_stamp)}, r.change_key, "',
        'f"            {_literal(TEST_ID)}, {_literal(run_stamp)}, r.change_key, "',
        "test_the_uk_statement_carries_its_own_journal_identity_and_none_of_t05s",
    ),
    Case(
        "the rendered width is the lane's",
        APPLY,
        'add(f"        OR length(p.new_value) > {lane.max_chars};")',
        'add("        OR length(p.new_value) > 100;")',
        "test_the_column_width_is_the_lane_s",
    ),
    Case(
        "the reversal has its own key",
        LANE,
        '        return f"{self.key_prefix}-rollback:{site_id}"',
        '        return f"{self.key_prefix}:{site_id}"',
        "test_the_uk_reversal_undoes_only_values_the_lane_owns",
    ),
    Case(
        "the rollback rehearsal reads each row's value",
        APPLY,
        '        holds = f"u.{lane.column} IS NOT DISTINCT FROM p.written"',
        '        holds = f"u.{lane.column} IS NOT NULL"',
        "test_the_rollback_rehearsal_reads_name_the_planned_rows",
    ),
    guard(
        "probe for guard 4",
        APPLY,
        "    if lane.allowed_new_values:\n        not_owned",
        "test_every_rendered_guard_has_its_probe",
    ),
    guard(
        "probe for guard 5",
        APPLY,
        "    if lane.premise_sql is not None:\n        moved",
        "test_every_rendered_guard_has_its_probe",
    ),
    *(
        guard(
            f"lane refuses {what}",
            LANE,
            needle,
            "test_a_lane_that_would_splice_something_unsafe_into_sql_is_refused",
        )
        for what, needle in (
            ("an unsafe column", "    if not _IDENTIFIER.match(lane.column):"),
            (
                "an unsafe temp table",
                "        if not _IDENTIFIER.match(self.plan_table) or not "
                'self.plan_table.startswith("_"):',
            ),
            ("an unsafe label", "        if not _LABEL.match(self.label):"),
            ("an unsafe key prefix", "        if not _KEY_PREFIX.match(self.key_prefix):"),
            ("a non-positive width", "    if lane.max_chars <= 0:"),
            (
                "an incomplete journal identity",
                "        if not self.run_stamp or not self.test_id or not self.confidence:",
            ),
            (
                "an unwritable owned value",
                "        if not value or len(value) > lane.max_chars:",
            ),
        )
    ),
    # ------------------------------------------------------------- the UK lane (2026-09-22)
    *(
        guard(f"uk: {label}", UK, needle, test, UK_TESTS)
        for label, needle, test in (
            (
                "curated source only",
                "    if site.source_id != CURATED_SOURCE:",
                "test_schematic_a_row_of_another_source_is_refused",
            ),
            (
                "Ireland and United Kingdom rows only",
                "    if stored not in IN_SCOPE:",
                "test_schematic_a_region_already_spelled_out_is_out_of_scope",
            ),
            (
                "a point to locate",
                "    if site.lat is None or site.lon is None:",
                "test_schematic_a_row_without_a_point_is_refused",
            ),
            (
                "a decided unit",
                "    if where.unit is None:",
                "test_schematic_a_point_5_km_at_sea_is_undecided",
            ),
            (
                "the Republic's side of the border",
                "    if unit == IRELAND:",
                "test_schematic_a_united_kingdom_row_in_the_republic_contradicts",
            ),
            (
                "an Ireland row in the Republic is consistent",
                "        if stored == IRELAND:\n            return verdict(",
                "test_schematic_an_ireland_row_in_the_republic_is_consistent",
            ),
            (
                "one of the four UK units",
                "    if unit not in UK_UNITS:",
                "test_schematic_a_crown_dependency_is_not_a_uk_part",
            ),
            (
                "not at the border",
                "        if to_ireland <= TOLERANCE_M:",
                "test_schematic_an_ireland_row_300_m_from_the_border_is_ambiguous",
            ),
            (
                "GB in both vocabularies",
                '    if codes.get(new) != "GB" or new_iso != "GB":',
                "test_schematic_without_the_vocabulary_change_northern_ireland_is_refused",
            ),
            (
                "the expected ISO transition",
                "    if (old_iso, new_iso) != EXPECTED_ISO[str(stored)]:",
                "test_schematic_an_unexpected_iso_transition_is_refused",
            ),
            (
                "fixed point",
                "    if not _is_canonical(new, dict(codes), normalize):",
                "test_schematic_a_value_the_census_would_flag_again_is_refused",
            ),
            (
                "exactly one entity",
                "    if len(candidate.qids) != 1:",
                "test_schematic_a_site_needs_exactly_one_entity",
            ),
            (
                "the entity was collected",
                "    if entity is None:",
                "test_schematic_an_entity_missing_from_the_cache_is_refused",
            ),
            (
                "the entity has a point",
                "    if point is None:",
                "test_schematic_an_entity_without_a_point_is_refused",
            ),
            (
                "the entity point is in the same unit",
                "    if wd_where.unit != unit:",
                "test_schematic_an_entity_point_in_another_unit_is_refused",
            ),
            (
                "P17 does not contradict",
                "    if p17_ok is False:",
                "test_schematic_a_preferred_p17_of_ireland_contradicts",
            ),
            (
                "P131* reaches no other unit",
                "    if others:",
                "test_schematic_a_p131_chain_to_another_unit_contradicts",
            ),
            (
                "categories name no other unit",
                "    if named - {unit}:",
                "test_schematic_a_category_naming_the_republic_contradicts",
            ),
            (
                "a category can witness",
                "    if states_neither and unit in named:",
                "test_schematic_a_category_counts_only_when_it_names_the_unit",
            ),
            (
                "an ISO change needs a witness",
                "    if iso_changes and not witnessed:",
                "test_schematic_an_ireland_row_without_a_positive_witness_is_refused",
            ),
            (
                "unique unit names",
                "        if not units or len(names) != len(set(names)):",
                "test_schematic_duplicate_unit_names_are_refused",
            ),
            (
                "one covering unit decides",
                "        if len(covering) == 1:",
                "test_schematic_one_covering_unit_decides",
            ),
            (
                "one unit within tolerance decides",
                "        if len(near) == 1:",
                "test_schematic_an_offshore_row_takes_the_only_unit_within_tolerance",
            ),
        )
    ),
    *(
        Case(f"uk: {label}", UK, old, new, test, UK_TESTS)
        for label, old, new, test in (
            (
                "a category only when the entity states neither P17 nor P131",
                "    if states_neither and unit in named:",
                "    if unit in named:",
                "test_schematic_a_category_is_no_witness_for_an_entity_that_states_p131",
            ),
            (
                "a category must name the unit",
                '        if title.endswith(f" in {suffix}")',
                "        if True",
                "test_schematic_a_category_counts_only_when_it_names_the_unit",
            ),
            (
                "the tolerance is T02's 1000 m",
                "if (metres := self.distance_m(u.name, lat, lon)) <= TOLERANCE_M",
                "if (metres := self.distance_m(u.name, lat, lon)) <= 10 * TOLERANCE_M",
                "test_schematic_a_point_5_km_at_sea_is_undecided",
            ),
            (
                "a phase-3 value is flagged as superseded",
                '    phase3 = last is not None and last.run_stamp.startswith("phase3:")',
                "    phase3 = False",
                "test_schematic_a_phase3_write_is_superseded_and_named",
            ),
            (
                "a write carries its premise",
                "            premise=candidate.premise if ok else None,",
                "            premise=None,",
                "test_schematic_one_covering_unit_decides",
            ),
            (
                "an offshore write is named as such",
                '        rule="geo-unit" if where.inside else "geo-unit-within-tolerance",',
                '        rule="geo-unit",',
                "test_schematic_an_offshore_row_takes_the_only_unit_within_tolerance",
            ),
            (
                "the unit is GEOUNIT, not NAME",
                "        units.append(Unit(_text(row.GEOUNIT), _text(row.SOVEREIGNT), geom))",
                "        units.append(Unit(_text(row.NAME), _text(row.SOVEREIGNT), geom))",
                "test_schematic_the_unit_is_the_geounit_and_not_the_short_name",
            ),
        )
    ),
    # ------------------------------------------------ the planners' shared helpers (plan.py)
    guard(
        "journal chain unbroken",
        PLAN,
        "    if at is not None:\n        before, after = links[at - 1], links[at]",
        "test_the_planners_use_the_shared_rule",
        CHAIN_TESTS,
    ),
    guard(
        "journal agrees with the live value",
        PLAN,
        "    if links and links[-1].new_value != live:",
        "test_the_planners_use_the_shared_rule",
        CHAIN_TESTS,
    ),
    guard(
        "the chain rule: each link starts where the last ended",
        JOURNAL_CHAIN,
        "        if transitions[index][0] != transitions[index - 1][1]:",
        "test_a_link_that_starts_elsewhere_breaks_the_chain_at_its_index",
        CHAIN_TESTS,
    ),
    Case(
        "a reversal is named by its suffix",
        JOURNAL_CHAIN,
        "    return stamp.endswith(ROLLBACK_SUFFIX)",
        "    return False",
        "test_every_writer_names_its_reversal_with_the_suffix",
        CHAIN_TESTS,
    ),
    # ------------------------------------------- the planners read production as they assume
    *(
        Case(f"loader: {label}", path, old, new, test, testfile)
        for label, path, old, new, test, testfile in (
            (
                "the journal is read oldest first",
                PLAN,
                'row_pk IN ({sql_ids(ids)}) ORDER BY id"',
                'row_pk IN ({sql_ids(ids)})"',
                "test_load_journal_reads_one_column_oldest_first",
                LOADER_TESTS,
            ),
            (
                "the journal is read for one column",
                PLAN,
                'f"AND column_name = {sql_literal(column)} AND row_pk IN',
                'f"AND row_pk IN',
                "test_load_journal_reads_one_column_oldest_first",
                LOADER_TESTS,
            ),
            (
                "the UK premise is the database's",
                UK,
                '                premise=r["premise"],',
                "                premise=f\"{r['lat']},{r['lon']}\",",
                "test_the_uk_candidates_carry_the_database_s_premise_qids_and_country_chain",
                LOADER_TESTS,
            ),
            (
                "the period premise is the database's",
                PERIOD,
                '            premise=r["premise"],',
                '            premise=str(r["period_start"]),',
                "test_the_period_rows_carry_both_journals_and_the_printed_year",
                LOADER_TESTS,
            ),
            (
                "the site_type restore is what the last write replaced",
                SHAPE,
                "    restore = last.old_value",
                "    restore = row.journal[0].old_value",
                "test_a_two_link_chain_restores_what_the_last_write_replaced",
                SHAPE_TESTS,
            ),
            (
                "the snapshot vouches for where the chain began",
                SHAPE,
                "    first = row.journal[0]",
                "    first = row.journal[-1]",
                "test_a_two_link_chain_restores_what_the_last_write_replaced",
                SHAPE_TESTS,
            ),
        )
    ),
    guard(
        "no identifier is interpolated unchecked",
        PLAN,
        "        if not UUID_RE.match(sid):",
        "test_a_non_uuid_is_never_interpolated",
        UK_TESTS,
    ),
    # ----------------------------------------------------------- the period lane (2026-09-22)
    *(
        guard(f"period: {label}", PERIOD, needle, test, PERIOD_TESTS)
        for label, needle, test in (
            (
                "curated source only",
                "    if row.source_id != CURATED_SOURCE:",
                "test_a_row_of_another_source_is_refused",
            ),
            (
                "no year, no bucket",
                "    if row.period_start is None:",
                "test_a_label_without_a_year_is_refused",
            ),
            (
                "no year and no label is consistent",
                "        if row.period_name is None:\n            return verdict(False, CONSISTENT",
                "test_no_year_and_no_label_is_consistent",
            ),
            (
                "the two implementations agree",
                "    if bucket != shown:",
                "test_two_implementations_that_disagree_refuse",
            ),
            (
                "a label that is the bucket is left alone",
                "    if bucket == row.period_name:",
                "test_a_label_that_is_already_the_bucket_is_consistent",
            ),
            (
                "a label to condition the write on",
                "    if not row.period_name:",
                "test_a_year_without_a_label_is_refused",
            ),
            (
                "both journals end at the live values",
                "        if broken is not None:\n            reason, note = broken",
                "test_a_period_start_written_around_the_journal_is_refused",
            ),
            (
                "the frontend function exists",
                "    if len(body) != 2:",
                "test_a_source_without_the_function_is_refused",
            ),
            (
                "the frontend comparisons were read",
                "    if not steps or last is None:",
                "test_a_function_without_comparisons_is_refused",
            ),
        )
    ),
    *(
        Case(f"period: {label}", PERIOD, old, new, test, PERIOD_TESTS)
        for label, old, new, test in (
            (
                "the period_name journal is checked too",
                '        ("period_name", row.name_journal, row.period_name),\n',
                "",
                "test_a_period_name_written_around_the_journal_is_refused",
            ),
            (
                "a label after a phase-3 year is flagged",
                '    phase3 = last_start is not None and last_start.run_stamp.startswith("phase3:")',
                "    phase3 = False",
                "test_a_label_left_behind_is_written_as_the_bucket",
            ),
            (
                "a write carries its year",
                "            premise=row.premise if ok else None,",
                "            premise=None,",
                "test_a_label_left_behind_is_written_as_the_bucket",
            ),
        )
    ),
    Case(
        "period: the SQL bucket compares upper bounds strictly",
        LANE,
        'f"WHEN {column} < {hi} THEN {sql_literal(label)}"',
        'f"WHEN {column} <= {hi} THEN {sql_literal(label)}"',
        "test_the_sql_bucket_is_the_frontend_bucket",
        PERIOD_TESTS,
    ),
    # ------------------------------------------------------- the site_type lane (2026-09-22)
    *(
        guard(f"site_type: {label}", SHAPE, needle, test, SHAPE_TESTS)
        for label, needle, test in (
            (
                "curated source only",
                "    if row.source_id != CURATED_SOURCE:",
                "test_a_row_of_another_source_is_refused",
            ),
            (
                "a type to repair",
                "    if row.site_type is None:",
                "test_a_row_without_a_type_is_refused",
            ),
            (
                "only a not-a-type shape is repaired",
                "    if shape is None:",
                "test_a_real_word_outside_the_list_goes_to_review",
            ),
            (
                "the journal ends at the live value",
                "    if broken is not None:\n        return verdict(False, *broken)",
                "test_a_journal_that_disagrees_with_the_row_is_refused",
            ),
            (
                "a written value to restore",
                "    if last is None:",
                "test_a_value_without_a_journal_row_is_refused",
            ),
            (
                "only phase 3's writes",
                '    if not last.run_stamp.startswith("phase3:"):',
                "test_a_value_written_by_another_lane_is_refused",
            ),
            (
                "the restore is canonical",
                "    if restore not in CANONICAL_TYPES:",
                "test_a_non_canonical_restore_is_refused",
            ),
            (
                "the restore survives the boot normaliser",
                "    if normalize_site_type(restore) != restore:",
                "test_a_restore_the_boot_normaliser_would_rewrite_is_refused",
            ),
            (
                "the snapshot knows the site",
                "    if row.site_id not in snapshot:",
                "test_a_site_missing_from_the_snapshot_is_refused",
            ),
            (
                "the snapshot confirms the journal",
                "    if snapshot[row.site_id] != first.old_value:",
                "test_a_snapshot_that_disagrees_with_the_journal_is_refused",
            ),
            (
                "a marker is not a type",
                "    if MARKER.match(value):",
                "test_only_a_marker_or_a_refusal_is_not_a_type",
            ),
            (
                "a refusal is not a type",
                "    if NOT_A_TYPE_PHRASE in value.casefold():",
                "test_only_a_marker_or_a_refusal_is_not_a_type",
            ),
        )
    ),
    Case(
        "site_type: the marker is lowercase snake_case only",
        LANE,
        'NOT_A_TYPE_MARKER = r"^[a-z0-9]+(_[a-z0-9]+)+$"',
        'NOT_A_TYPE_MARKER = r"^[A-Za-z0-9]+(_[a-z0-9]+)+$"',
        "test_only_a_marker_or_a_refusal_is_not_a_type",
        SHAPE_TESTS,
    ),
    Case(
        "site_type: a review item names the write it reviews",
        SHAPE,
        '"add it to the vocabulary or map it to a canonical type - a vocabulary decision",\n'
        "            written,",
        '"add it to the vocabulary or map it to a canonical type - a vocabulary decision",',
        "test_a_real_word_outside_the_list_goes_to_review",
        SHAPE_TESTS,
    ),
    # --------------------------------- [H] SECURITY 3 / BACKEND B7: the pin and the commit state
    *(
        guard(f"pin: {label}", path, needle, test)
        for label, path, needle, test in (
            (
                "a plan to pin to",
                PLAN,
                '    if not path.exists():\n        raise PlanError(f"{path} does not exist - there is no plan',
                "test_a_missing_plan_cannot_pin_anything",
            ),
            (
                "a statement to verify",
                PLAN,
                '    if not path.exists():\n        raise PlanError(f"{path} does not exist - emit it',
                "test_a_missing_apply_is_refused",
            ),
            (
                "a pin at all",
                PLAN,
                "    if not declared:",
                "test_an_apply_without_a_pin_is_refused",
            ),
            ("one pin only", PLAN, "    if len(declared) > 1:", "test_two_pins_are_refused"),
            (
                "the pin names the plan as it is now",
                PLAN,
                "    if declared[0] != digest:",
                "test_a_plan_changed_after_the_emit_is_refused",
            ),
            (
                "the body is the plan's rendering",
                PLAN,
                "    if text != pinned(expected, digest):",
                "test_a_hand_edited_apply_is_refused",
            ),
            (
                "a stamp is applied once",
                APPLY,
                "    if already:",
                "test_a_stamp_that_already_journals_rows_is_never_applied_again",
            ),
            (
                "a failed exit is settled from the journal",
                APPLY,
                "    if proc.returncode != 0:\n        return settle(",
                "test_a_failed_exit_with_the_whole_journal_is_committed",
            ),
            (
                "all rows journalled means committed",
                APPLY,
                "    if count == len(records):\n        return COMMITTED",
                "test_a_timeout_after_the_commit_is_reported_as_committed",
            ),
            (
                "no row journalled means not committed",
                APPLY,
                "    if count == 0 and session_ended:\n        return NOT_COMMITTED",
                "test_a_script_error_with_an_empty_journal_is_not_committed",
            ),
            (
                "settle says NOT COMMITTED",
                APPLY,
                "    if state == NOT_COMMITTED:",
                "test_a_script_error_with_an_empty_journal_is_not_committed",
            ),
            (
                "a committed read-back is asserted",
                APPLY,
                "        if got.get(name) != want:",
                "test_every_disagreement_is_refused",
            ),
            (
                "an empty journal after a lost answer is no answer",
                APPLY,
                "    if count == 0:\n        raise OutcomeUnknown(",
                "test_a_timeout_with_an_empty_journal_is_an_unknown_outcome",
            ),
            (
                "a probe that leaves a journal row fails",
                APPLY,
                "        if left:",
                "test_a_probe_that_leaves_a_journal_row_is_a_failure",
            ),
            (
                "the server bounds are rendered",
                APPLY,
                "    if lane.lock_timeout is not None or lane.statement_timeout is not None:",
                "test_the_new_lanes_bound_the_transaction_on_the_server",
            ),
            (
                "a journal count has one value",
                APPLY,
                "    if len(rows) != 1 or len(rows[0]) != 1:",
                "test_a_journal_count_of_the_wrong_shape_is_refused",
            ),
        )
    ),
    *(
        Case(f"pin: {label}", path, old, new, test, testfile)
        for label, path, old, new, test, testfile in (
            (
                "the digest is of the text, not the checkout's bytes",
                PLAN,
                '    return hashlib.sha256(path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()',
                "    return hashlib.sha256(path.read_bytes()).hexdigest()",
                "test_the_digest_is_the_same_on_a_crlf_checkout",
                TESTFILE,
            ),
            (
                "the undo is written pinned",
                PLAN,
                '    path.write_text(pinned(sql, plan_sha256(plan_path)), encoding="utf-8", newline="\\n")',
                '    path.write_text(sql, encoding="utf-8", newline="\\n")',
                "test_emit_writes_the_apply_next_to_an_existing_rollback",
                TESTFILE,
            ),
            (
                "emit refuses an undo of another plan",
                APPLY,
                "    verify_pinned(rollback_path, plan_path=plan_path, expected=rollback_statement(records, lane))",
                "    pass",
                "test_emit_refuses_the_rollback_of_another_plan",
                TESTFILE,
            ),
            (
                "emit pins the apply",
                APPLY,
                "        pinned(apply_statement(records, lane), plan_sha256(plan_path)),",
                "        apply_statement(records, lane),",
                "test_the_apply_is_pinned_to_the_plan_and_verifies",
                TESTFILE,
            ),
            (
                "the rehearsal sends only the verified statement",
                APPLY,
                '    sql = verify_pinned(\n        out / "APPLY.sql", plan_path=plan_path, expected=apply_statement(records, lane)\n    )\n    script = rehearse',
                '    sql = (out / "APPLY.sql").read_text(encoding="utf-8")\n    script = rehearse',
                "test_a_plan_changed_after_the_emit_is_refused",
                TESTFILE,
            ),
            (
                "the apply sends only the verified statement",
                APPLY,
                '    sql = verify_pinned(\n        out / "APPLY.sql", plan_path=plan_path, expected=apply_statement(records, lane)\n    )\n    # The undo',
                '    sql = (out / "APPLY.sql").read_text(encoding="utf-8")\n    # The undo',
                "test_a_hand_edited_apply_is_refused",
                TESTFILE,
            ),
            (
                "the rollback rehearsal sends only the verified undo",
                APPLY,
                "    verify_pinned(path, plan_path=plan_path, expected=rollback_statement(records, lane))",
                "    pass",
                "test_the_rollback_rehearsal_refuses_a_rollback_of_another_plan",
                TESTFILE,
            ),
            (
                "a timeout is settled from the journal",
                APPLY,
                '    except OutcomeUnknown as exc:\n        return settle(records, lane, f"psql timed out',
                '    except KeyError as exc:\n        return settle(records, lane, f"psql timed out',
                "test_a_timeout_after_the_commit_is_reported_as_committed",
                TESTFILE,
            ),
            (
                "an empty journal is final only after psql's own stop",
                APPLY,
                "    if count == 0 and session_ended:",
                "    if count == 0:",
                "test_a_timeout_with_an_empty_journal_is_an_unknown_outcome",
                TESTFILE,
            ),
            (
                "a timeout never ends the session",
                APPLY,
                'f"psql timed out ({exc})", session_ended=False)',
                'f"psql timed out ({exc})", session_ended=True)',
                "test_a_timeout_with_an_empty_journal_is_an_unknown_outcome",
                TESTFILE,
            ),
            (
                "only psql's exit 3 ends the session",
                APPLY,
                "            session_ended=proc.returncode == PSQL_SCRIPT_ERROR,",
                "            session_ended=True,",
                "test_a_dropped_channel_with_an_empty_journal_is_an_unknown_outcome",
                TESTFILE,
            ),
            (
                "the commit state counts this lane's stamp",
                APPLY,
                "        count = journal_count(lane.run_stamp)",
                "        count = journal_count(lane.rollback_run_stamp)",
                "test_a_timeout_after_the_commit_is_reported_as_committed",
                TESTFILE,
            ),
            (
                "apply-once counts this lane's stamp",
                APPLY,
                "    already = journal_count(lane.run_stamp)",
                "    already = journal_count(lane.rollback_run_stamp)",
                "test_a_stamp_that_already_journals_rows_is_never_applied_again",
                TESTFILE,
            ),
            (
                "a settled commit is read back",
                APPLY,
                "    unconfirmed = confirm_committed(records, lane, what)\n    if unconfirmed is not None:\n"
                '        return unconfirmed\n    print(\n        "APPLY LANDED',
                '    print(\n        "APPLY LANDED',
                "test_a_read_back_that_disagrees_after_a_lost_answer_is_no_landing",
                TESTFILE,
            ),
            (
                "a clean commit is read back",
                APPLY,
                "    unconfirmed = confirm_committed(records, lane, what)\n    if unconfirmed is not None:\n"
                '        return unconfirmed\n    print("APPLY OK',
                '    print("APPLY OK',
                "test_a_read_back_that_disagrees_after_a_clean_commit_is_no_success",
                TESTFILE,
            ),
            (
                "a disagreeing read-back is committed, not refused",
                APPLY,
                "    except (OutcomeUnknown, PlanError) as exc:\n        return committed_unconfirmed(lane, what, exc)\n    for name",
                "    except KeyError as exc:\n        return committed_unconfirmed(lane, what, exc)\n    for name",
                "test_a_read_back_that_disagrees_after_a_clean_commit_is_no_success",
                TESTFILE,
            ),
            (
                "a failing read-back after the COMMIT is never a refusal",
                APPLY,
                "    except (OutcomeUnknown, PlanError) as exc:\n        return committed_unconfirmed(lane, what, exc)\n    # Printed",
                "    except KeyError as exc:\n        return committed_unconfirmed(lane, what, exc)\n    # Printed",
                "test_a_read_back_that_fails_after_the_commit_is_never_a_refusal",
                TESTFILE,
            ),
            (
                "a probe counts only its own guard's refusal",
                APPLY,
                "        own = proc.returncode == PSQL_SCRIPT_ERROR and refused_by_its_guard(lane, expected, errors)",
                "        own = bool(errors)",
                "test_a_probe_refused_by_another_guard_is_a_failure",
                TESTFILE,
            ),
            (
                "a probe counts only when psql stopped the script",
                APPLY,
                "        own = proc.returncode == PSQL_SCRIPT_ERROR and refused_by_its_guard(lane, expected, errors)",
                "        own = refused_by_its_guard(lane, expected, errors)",
                "test_a_probe_that_psql_did_not_stop_on_its_guard_is_a_failure",
                TESTFILE,
            ),
            (
                "a probe's refusal names the guard's text",
                APPLY,
                '    own = re.compile(re.escape(f"{lane.label}: ") + r"\\d+ " + re.escape(says))',
                '    own = re.compile(re.escape(f"{lane.label}: "))',
                "test_a_probe_refused_by_another_guard_is_a_failure",
                TESTFILE,
            ),
            (
                "failed probes have an exit code of their own",
                APPLY,
                "        return EXIT_PROBE_FAILED if cmd_probe_guards(records, out, lane) else EXIT_OK",
                "        return cmd_probe_guards(records, out, lane)",
                "test_a_probe_refused_by_another_guard_is_a_failure",
                TESTFILE,
            ),
            (
                "the lane read-backs are ordered",
                LANE,
                '        + "\\nORDER BY 1;\\n"',
                '        + ";\\n"',
                "test_every_lane_readback_is_ordered_by_metric",
                TESTFILE,
            ),
            (
                "a server bound is a plain duration",
                LANE,
                "            if bound is not None and not _DURATION.match(bound):",
                "            if False:",
                "test_a_lane_that_would_splice_something_unsafe_into_sql_is_refused",
                TESTFILE,
            ),
            (
                "a partial journal is no outcome",
                APPLY,
                '    raise OutcomeUnknown(\n        f"the journal holds {count} of',
                '    return COMMITTED or OutcomeUnknown(\n        f"the journal holds {count} of',
                "test_a_partial_journal_is_an_unknown_outcome",
                TESTFILE,
            ),
            (
                "an unreadable journal is an unknown outcome",
                APPLY,
                "    except (OutcomeUnknown, PlanError) as exc:\n        raise OutcomeUnknown(",
                "    except KeyError as exc:\n        raise OutcomeUnknown(",
                "test_a_journal_read_that_fails_is_an_unknown_outcome",
                TESTFILE,
            ),
            (
                "the CLI reports an unknown outcome",
                APPLY,
                '    except OutcomeUnknown as exc:\n        print(f"OUTCOME UNKNOWN',
                '    except KeyError as exc:\n        print(f"OUTCOME UNKNOWN',
                "test_main_reports_an_unknown_outcome_with_its_own_exit_code",
                TESTFILE,
            ),
            (
                "the CLI reports a refusal",
                APPLY,
                '    except PlanError as exc:\n        print(f"REFUSED',
                '    except KeyError as exc:\n        print(f"REFUSED',
                "test_the_cli_never_re_emits_before_it_sends",
                TESTFILE,
            ),
            (
                "only --emit writes APPLY.sql",
                APPLY,
                "    if args.emit:\n        emit(",
                "    if args.emit or args.apply:\n        emit(",
                "test_the_cli_never_re_emits_before_it_sends",
                TESTFILE,
            ),
            (
                "a timeout is never a plain failure",
                PROD_WRITE,
                "    except subprocess.TimeoutExpired as exc:",
                "    except KeyError as exc:",
                "test_a_timeout_is_an_unknown_outcome",
                PROD_TESTS,
            ),
            (
                "a dead channel cannot hang",
                PROD_WRITE,
                'shlex.split(f"ssh {SSH_OPTIONS} {host}',
                'shlex.split(f"ssh {host}',
                "test_a_dead_channel_cannot_hang",
                PROD_TESTS,
            ),
            (
                "the pin is a sha256 digest",
                PROD_WRITE,
                '    if not re.fullmatch(r"[0-9a-f]{64}", digest):',
                "    if False:",
                "test_pin_line_refuses_what_is_not_a_digest",
                PROD_TESTS,
            ),
        )
    ),
    # ------------------------------------------ cell lanes (2026-09-23): the lane shape
    *(
        guard(f"cells: lane refuses {label}", LANE, needle, test, CELL_TESTS)
        for label, needle, test in (
            (
                "a table that is not a target",
                "        if TARGET_KEYS.get(self.table) != self.key_column:",
                "test_a_target_is_a_table_with_its_key",
            ),
            (
                "u as anything but the site",
                '        if not _IDENTIFIER.match(self.alias) or (self.alias == "u") != self.is_site:',
                "test_u_is_the_site_and_only_the_site",
            ),
            (
                "an unsafe cell column",
                "        if not _IDENTIFIER.match(self.name):",
                "test_a_column_that_would_splice_something_unsafe_is_refused",
            ),
            (
                "a cast type outside the closed set",
                "        if self.sql_type not in CELL_TYPES:",
                "test_a_column_that_would_splice_something_unsafe_is_refused",
            ),
            (
                "a non-positive cell width",
                "        if self.max_chars is not None and self.max_chars <= 0:",
                "test_a_column_that_would_splice_something_unsafe_is_refused",
            ),
            (
                "an unwritable owned cell value",
                "            if not value or (self.max_chars is not None and len(value) > self.max_chars):",
                "test_a_column_that_would_splice_something_unsafe_is_refused",
            ),
            (
                "a cell lane that names a column",
                "    if lane.column or lane.max_chars or lane.allowed_new_values:",
                "test_a_cell_lane_names_its_columns_only_in_cells",
            ),
            (
                "a cell named twice",
                "    if len(set(names)) != len(names):",
                "test_a_cell_lane_names_its_columns_only_in_cells",
            ),
            (
                "a column lane off unified_sites or reversing",
                "    if not lane.target.is_site or lane.reverses_journal:",
                "test_a_column_lane_writes_unified_sites_and_reverses_nothing",
            ),
            (
                "a cell key without its column",
                "        if column is None:",
                "test_a_cell_key_names_its_column_and_a_reversal_its_suffix",
            ),
            (
                "a column lane key of another column",
                "            if column not in (None, self.column):",
                "test_a_cell_key_names_its_column_and_a_reversal_its_suffix",
            ),
            (
                "an unknown lane name",
                "    if match is None:",
                "test_a_card_stats_wave_resolves_and_nothing_else_does",
            ),
        )
    ),
    Case(
        "cells: a wave label is a date",
        LANE,
        r'CARD_STATS_LANE = re.compile(r"^card-stats-(\d{4}-\d{2}-\d{2}[a-z]?)\Z")',
        r'CARD_STATS_LANE = re.compile(r"^card-stats-(.+)\Z")',
        "test_a_card_stats_wave_resolves_and_nothing_else_does",
        CELL_TESTS,
    ),
    Case(
        "scope: no longitude is inside the window",
        LANE,
        '    return f"({p}lon IS NOT NULL AND {date} > {cutoff})"',
        '    return f"({date} > {cutoff})"',
        "test_the_residual_is_the_project_s_own_rule_negated",
        SCOPE_TESTS,
    ),
    # ------------------------------------------------------- cell lanes: the plan-side mirror
    *(
        guard(f"cells: plan-side {label}", APPLY, needle, test, CELL_TESTS)
        for label, needle, test in (
            (
                "a column lane record of another column",
                "        if r.column not in (None, lane.column):",
                "test_a_column_lane_record_may_not_name_another_column",
            ),
            (
                "an integer spelled otherwise",
                "        if str(number) != text:",
                "test_every_cell_is_checked_in_its_column_s_type",
            ),
            (
                "NULL where the lane never leaves one",
                "    if values[filled_side] is None and not cell.clears:",
                "test_a_fill_may_start_from_null_but_never_end_in_it",
            ),
            (
                "NULL in a column the lane does not fill",
                "    if values[empty_side] is None and not cell.fills_null:",
                "test_a_column_the_lane_does_not_fill_is_never_null",
            ),
            (
                "an empty new value",
                '    if r.new_value == "":',
                "test_every_cell_is_checked_in_its_column_s_type",
            ),
            (
                "a typed no-op",
                '    if values["old"] is not None and typed["old"] == typed["new"]:',
                "test_every_cell_is_checked_in_its_column_s_type",
            ),
            (
                "a cell wider than its column",
                "    if cell.max_chars is not None and r.new_value is not None and len(r.new_value) > cell.max_chars:",
                "test_every_cell_is_checked_in_its_column_s_type",
            ),
            (
                "a value the cell does not own",
                "    if cell.allowed_new_values and lane_value not in cell.allowed_new_values:",
                "test_an_owned_column_refuses_a_value_the_lane_does_not_own",
            ),
            (
                "two premises for one site",
                "        if premises.setdefault(r.site_id, r.premise) != r.premise:",
                "test_every_cell_of_a_site_carries_the_same_premise",
            ),
            (
                "a reversal without its journal row",
                "        if wants_journal_id and r.journal_id is None:",
                "test_a_reversal_names_its_journal_row_and_only_a_reversal_does",
            ),
            (
                "a journal row nobody checks",
                "        if not wants_journal_id and r.journal_id is not None:",
                "test_a_reversal_names_its_journal_row_and_only_a_reversal_does",
            ),
        )
    ),
    *(
        Case(f"cells: plan-side {label}", APPLY, old, new, test, CELL_TESTS)
        for label, old, new, test in (
            (
                "a cell of an unowned column",
                "        lane.cell(r.column)\n    except ValueError",
                "        pass\n    except ValueError",
                "test_a_cell_must_name_a_column_the_lane_owns",
            ),
            (
                "jsonb that does not parse",
                "            return json.loads(text)",
                "            return text",
                "test_every_cell_is_checked_in_its_column_s_type",
            ),
            (
                "a reversal owns the value it undoes",
                "    lane_value = r.old_value if rollback else r.new_value",
                "    lane_value = r.new_value",
                "test_an_owned_column_refuses_a_value_the_lane_does_not_own",
            ),
            (
                "only a reversal's write names journal rows",
                "        wants_journal_id = lane.reverses_journal and not rollback",
                "        wants_journal_id = lane.reverses_journal",
                "test_a_reversal_names_its_journal_row_and_only_a_reversal_does",
            ),
        )
    ),
    # ------------------------------------------------------------- cell lanes: the statement
    *(
        Case(f"cells: rendered {label}", APPLY, old, new, test, CELL_TESTS)
        for label, old, new, test in (
            (
                "guard 1 needs the target row",
                'add(f"     WHERE {row} IS NULL OR u.id IS NULL OR u.source_id <> {_literal(source)};")',
                'add(f"     WHERE u.id IS NULL OR u.source_id <> {_literal(source)};")',
                "test_scope_guard_1_needs_the_card_stats_row_and_a_curated_site",
            ),
            (
                "guard 2 refuses NULL on the filled side",
                '            refused.append(f"{filled} IS NULL")',
                "            pass",
                "test_guard_2_allows_null_only_on_the_side_the_lane_fills",
            ),
            (
                "guard 2 refuses an unowned column",
                '    return "CASE p.column_name" + "".join(whens) + "\\n                ELSE true END"',
                '    return "CASE p.column_name" + "".join(whens) + "\\n                ELSE false END"',
                "test_every_comparison_is_made_in_the_column_s_type",
            ),
            (
                "guards 3 and invariant 1 refuse an unowned column",
                '    otherwise: str = "true",',
                '    otherwise: str = "false",',
                "test_every_comparison_is_made_in_the_column_s_type",
            ),
            (
                "guard 4 reads the old value on a reversal",
                '        lane_side = "p.old_value" if rollback else "p.new_value"',
                '        lane_side = "p.new_value"',
                "test_guard_4_covers_the_owned_columns_only",
            ),
            (
                "guard 6 only on a reversal's write",
                "    journal_guard = lane.reverses_journal and not rollback",
                "    journal_guard = lane.reverses_journal",
                "test_guard_6_is_rendered_for_a_reversal_s_write_only",
            ),
            (
                "guard 6 refuses a later write",
                'add(f"             WHERE {journal_cell} AND l.id > p.journal_id);")',
                'add(f"             WHERE {journal_cell} AND l.id < p.journal_id);")',
                "test_guard_6_is_rendered_for_a_reversal_s_write_only",
            ),
            (
                "the writer names the target",
                'f"            {_literal(target.table)}, r.column_name, {_literal(target.key_column)}, "',
                "f\"            'unified_sites', r.column_name, 'id', \"",
                "test_the_writer_names_the_target_and_each_cell_s_column",
            ),
            (
                "invariant 2 joins each cell's column",
                "add(f\"       AND l.column_name = {'p.column_name' if cells else _literal(column)}\")",
                'add(f"       AND l.column_name = {_literal(column)}")',
                "test_the_writer_names_the_target_and_each_cell_s_column",
            ),
            (
                "a journal row of another column never reads as landed",
                '            column_expr="l.column_name",\n            otherwise="false",',
                '            column_expr="l.column_name",\n            otherwise="true",',
                "test_the_read_backs_compare_each_cell_in_its_type",
            ),
            (
                "a probe value valid in its type",
                '    "integer": "-987654321",',
                '    "integer": "never",',
                "test_each_corrupted_value_is_valid_in_its_column_s_type",
            ),
            (
                "the foreign-column probe names an unowned column",
                "            corrupt(0, column=next(c for c in FOREIGN_COLUMNS if c not in "
                "lane.columns)),",
                "            corrupt(0),",
                "test_the_foreign_column_probe_names_a_column_the_lane_does_not_own",
            ),
            (
                "the foreign row of a cell lane reads no column",
                '            f"SELECT u.id::text AS id, u.name{premise} "\n            "FROM unified_sites u',
                '            f"SELECT u.id::text AS id, u.name, u.x AS value{premise} "\n            "FROM unified_sites u',
                "test_the_probes_read_another_source_s_site_without_a_column",
            ),
        )
    ),
    *(
        guard(f"cells: rendered {label}", APPLY, needle, test, CELL_TESTS)
        for label, needle, test in (
            (
                "guard 2 refuses NULL in a column the lane does not fill",
                "        if not cell.fills_null:",
                "test_guard_2_allows_null_only_on_the_side_the_lane_fills",
            ),
            (
                "guard 2 checks each width",
                "        if cell.max_chars is not None:",
                "test_every_comparison_is_made_in_the_column_s_type",
            ),
            (
                "guard 4 on the owned cells",
                "    if owned_cells:",
                "test_guard_4_covers_the_owned_columns_only",
            ),
            (
                "guard 5 once per site",
                "        if cells:\n            # the premise is the site's",
                "test_guard_5_reads_each_site_s_premise_once",
            ),
            (
                "guard 6",
                "    if journal_guard:\n        journal_cell",
                "test_guard_6_is_rendered_for_a_reversal_s_write_only",
            ),
            (
                "a cell lane's probes",
                "    if lane.cells:\n        return _cell_probe_cases(",
                "test_each_corrupted_value_is_valid_in_its_column_s_type",
            ),
            (
                "the too-long probe",
                "    if wide is not None:",
                "test_the_probes_match_the_guards_each_lane_renders",
            ),
            (
                "the guard-6 probe",
                "    if lane.reverses_journal:\n        probes.append(",
                "test_the_probes_match_the_guards_each_lane_renders",
            ),
        )
    ),
    Case(
        "cells: the column lanes render as before",
        APPLY,
        '        add("    site_id     UUID PRIMARY KEY,")',
        '        add("    site_id     UUID  PRIMARY KEY,")',
        "test_every_statement_is_the_pre_generalisation_rendering",
        TESTFILE,
    ),
    # ------------------------------------------------------------ cell lanes: the plan records
    *(
        guard(f"cells: plan record {label}", PLAN, needle, test, CELL_TESTS)
        for label, needle, test in (
            (
                "names an owned column",
                "    if lane.cells:\n        lane.cell(column)",
                "test_a_plan_record_names_its_table_key_and_cell",
            ),
            (
                "keeps the premise expression on a column lane's lines",
                "        if not lane.cells:\n            # A cell lane's premise",
                "test_a_column_lane_record_still_names_its_premise_expression",
            ),
            (
                "carries the journal row",
                "    if lane.reverses_journal:\n        if change.journal_id is None:",
                "test_a_reversal_record_carries_its_journal_row",
            ),
            (
                "refuses a reversal without its journal row",
                "        if change.journal_id is None:",
                "test_a_reversal_record_carries_its_journal_row",
            ),
            (
                "reverses a cell into its own column",
                "    if lane.cells:\n        # A cell's reversal",
                "test_the_undo_restores_null_where_the_lane_filled_it",
            ),
        )
    ),
    Case(
        "cells: plan record keeps the premise expression off each cell",
        PLAN,
        "        if not lane.cells:\n            # A cell lane's premise",
        "        if True:\n            # A cell lane's premise",
        "test_a_plan_record_names_its_table_key_and_cell",
        CELL_TESTS,
    ),
    # ----------------------------------------------------------------- the card_stats planner
    *(
        guard(f"card_stats: {label}", CARD_STATS, needle, test, CARD_TESTS)
        for label, needle, test in (
            (
                "the jsonb spelling is the database's",
                '        if text is not None and cell_text("empires", json.loads(text)) != text:',
                "test_empires_are_spelled_the_way_the_database_prints_them",
            ),
            (
                "the generator's description filter",
                '        if not row["description"]:',
                "test_a_row_without_a_description_is_not_recomputed",
            ),
            (
                "an empire production does not list",
                "        if unranked:",
                "test_an_empire_production_does_not_list_is_refused",
            ),
            (
                "the tagger reads the repository",
                "    if here != HISTORICAL.resolve():",
                "test_the_tagger_must_read_the_repository_s_boundaries",
            ),
            (
                "production lists every empire",
                "    if unlisted:",
                "test_the_tagger_must_read_the_repository_s_boundaries",
            ),
            (
                "only inputs are put back",
                "        if column not in INPUT_COLUMNS:",
                "test_journalled_inputs_are_put_back_newest_first",
            ),
            (
                "the counterfactual must reproduce the cards",
                "    if differ:",
                "test_a_model_that_does_not_reproduce_them_refuses_to_plan",
            ),
            (
                "no row is inserted",
                '        if not row["has_card"]:',
                "test_a_row_without_a_card_is_reported_not_inserted",
            ),
            (
                "an empty plan leaves no statement, a full one its undo",
                "    if plan.changes:\n        write_rollback_sql(",
                "test_a_plan_with_cells_gets_its_undo",
            ),
            (
                "no cell is cleared",
                "            if new is None:",
                "test_a_cell_the_generator_would_clear_is_reported_not_written",
            ),
            # ---- 2026-09-23 review: the guards it found without a case, and the basis
            (
                "a wave label nothing could apply",
                '    if CARD_STATS_LANE.match(f"card-stats-{wave}") is None:',
                "test_a_wave_label_nothing_could_apply_is_refused",
            ),
            (
                "an export without sites",
                '    if not rows["site"]:',
                "test_an_export_without_its_snapshot_line_or_sites_is_refused",
            ),
            (
                "an export without an empire order",
                "    if not empire_order:",
                "test_an_export_without_an_empire_order_is_refused",
            ),
            (
                "a failed empire listing",
                "    if proc.returncode != 0:",
                "test_the_empire_order_is_production_s_listing_or_a_refusal",
            ),
            (
                "an empty empire listing",
                "    if not names:",
                "test_the_empire_order_is_production_s_listing_or_a_refusal",
            ),
            (
                "an incomplete export on disk",
                "        if not needed.exists():",
                "test_the_empire_order_file_is_a_list_of_names",
            ),
            (
                "a tagger that finds no empire",
                "    if not empires:",
                "test_a_tagger_that_finds_no_empire_is_refused",
            ),
            (
                "a row the generator skips",
                "        if stats is None:",
                "test_a_row_the_generator_skips_is_left_as_the_generator_leaves_it",
            ),
            (
                "a row of another source",
                '        if row["source_id"] != CURATED_SOURCE:',
                "test_a_row_of_another_source_is_reported_not_written",
            ),
            (
                "a wave's write names its after-side",
                "        if stamp == lane.run_stamp:",
                "test_the_write_and_the_undo_name_their_own_sides",
            ),
            (
                "a wave's undo names its before-side",
                "        if stamp == lane.rollback_run_stamp:",
                "test_the_write_and_the_undo_name_their_own_sides",
            ),
            (
                "a missing basis file",
                "    if not path.exists():",
                "test_a_missing_basis_file_refuses",
            ),
            (
                "the basis file is the applied plan's",
                '    if cells_digest(wrote) != record["cells_sha256"]:',
                "test_a_basis_file_that_is_not_the_applied_plan_s_refuses",
            ),
            (
                "an undo is the exact inverse of its write",
                '        if cells_digest(undone) != record["cells_sha256"]:',
                "test_an_undo_that_is_not_the_exact_inverse_refuses",
            ),
            (
                "a basis of another wave",
                '    if record["wave"] != wave:',
                "test_a_basis_of_another_wave_refuses",
            ),
            (
                "after a wave, its own export is the basis",
                '    if side == "after":',
                "test_a_like_after_a_wave_s_export_is_put_back",
            ),
            (
                "the curated sites are the basis's",
                "    if set(by_id) != set(basis.unjournalled):",
                "test_a_site_the_basis_does_not_know_refuses",
            ),
            (
                "a row committed below the horizon",
                "    if seen != basis.journal_rows:",
                "test_a_row_committed_below_the_horizon_after_the_export_refuses",
            ),
            (
                "a cell the basis wave refused is not compared",
                '            if (row["id"], column) in excluded:',
                "test_a_cell_the_basis_wave_refused_is_not_compared",
            ),
            (
                "an applied wave is never re-planned",
                "    if applied:",
                "test_an_applied_wave_is_never_re_planned",
            ),
        )
    ),
    *(
        Case(f"card_stats: {label}", CARD_STATS, old, new, test, CARD_TESTS)
        for label, old, new, test in (
            (
                "production's empire order",
                '        stats["empires"] = sorted(stats["empires"], key=rank.__getitem__)',
                "        pass",
                "test_the_empires_take_production_s_directory_order",
            ),
            (
                "mystery counts every curated row",
                '    combos = Counter((row["site_type"], row["period_name"]) for row in sites)',
                '    combos = Counter((row["site_type"], row["period_name"]) for row in sites if row["description"])',
                "test_mystery_counts_every_curated_row_with_a_description_or_not",
            ),
            (
                "only writes past the basis horizon are put back",
                '        if entry["table_name"] != "unified_sites" or int(entry["id"]) <= basis.since:',
                '        if entry["table_name"] != "unified_sites" or int(entry["id"]) <= 0:',
                "test_only_what_was_written_after_the_basis_horizon_is_put_back",
            ),
            (
                "the journal is put back newest first",
                '    for entry in sorted(journal, key=lambda j: int(j["id"]), reverse=True):',
                '    for entry in sorted(journal, key=lambda j: int(j["id"])):',
                "test_journalled_inputs_are_put_back_newest_first",
            ),
            (
                "the unjournalled inputs are the basis's",
                '        row.update(basis.unjournalled[row["id"]])',
                "        pass",
                "test_a_like_after_a_wave_s_export_is_put_back",
            ),
            (
                "a card_stats row no wave wrote refuses",
                "    raise PlanError(\n        f\"card_stats journal row {last['id']} was written by",
                "    return None\n    raise PlanError(\n        f\"card_stats journal row {last['id']} was written by",
                "test_a_card_stats_row_no_wave_wrote_refuses",
            ),
            (
                "an undo restores the basis its wave's proof stood on",
                '    inner = record["proof_basis"]',
                "    inner = None",
                "test_an_undo_of_a_later_wave_restores_the_earlier_wave_s_basis",
            ),
            (
                "--wave is checked before a plan is written",
                "        card_stats_lane(value)\n    except ValueError",
                "        pass\n    except ValueError",
                "test_a_wave_label_nothing_could_apply_is_refused",
            ),
            (
                "--write keeps the wave's basis",
                "            write_basis_json(basis_record(result, export, args.wave), out / BASIS_FILE)\n",
                "",
                "test_main_writes_the_wave_s_basis_next_to_its_plan",
            ),
        )
    ),
    *(
        Case(f"generator: {label}", GENERATOR, old, new, test, GENERATOR_TESTS)
        for label, old, new, test in (
            (
                "a missing content type is a type",
                "        content_types.add(link.content_type)",
                "        content_types.add(link.content_type or 'reference')",
                "test_content_stats_counts_links_types_and_a_3d_model",
            ),
            (
                "a lonely combination counts as one",
                "    combo_count = combo_counts.get(combo_key, 1)",
                "    combo_count = combo_counts.get(combo_key, 100)",
                "test_a_combination_nobody_else_has_counts_as_one",
            ),
            (
                "the upsert writes site_card_stats",
                "            engagement=_get_engagement(session, site.id),",
                "            engagement=(0, 0),",
                "test_the_upsert_writes_exactly_what_site_card_stats_returns",
            ),
        )
    ),
    # ---------------------------------------------------------------------- the scope planner
    *(
        guard(f"scope: {label}", SCOPE, needle, test, SCOPE_TESTS)
        for label, needle, test in (
            (
                "a duplicate needs both names within 100 m",
                '        if float(pair["metres"]) > DUPLICATE_METRES or not all(known):',
                "test_a_name_that_is_not_one_of_the_item_s_is_no_duplicate",
            ),
            (
                "a decision names its site",
                '            if decision.name != site["name"]:',
                "test_a_decision_that_names_another_site_is_refused",
            ),
            (
                "the quote is in the description",
                '            if decision.quote not in (site["description"] or ""):',
                "test_a_quote_the_description_does_not_hold_is_refused",
            ),
            (
                "a museum needs a reviewed decision",
                '            if decision is None or decision.rule != "d" or decision.status == PENDING:',
                "test_a_museum_past_the_cutoff_needs_a_reviewed_decision",
            ),
            (
                "a retired survivor keeps its duplicate",
                "        if survivor_retired:",
                "test_a_survivor_that_is_retired_keeps_its_duplicate",
            ),
            (
                "one decision per site",
                "        if decision.site_id in out:",
                "test_a_site_decided_twice_is_refused",
            ),
            (
                "the decision vocabulary",
                '        if decision.status not in SCOPE_STATUSES or decision.rule not in ("a", "b", "d"):',
                "test_a_malformed_entry_is_refused",
            ),
            (
                "a decision needs its evidence",
                "        if not decision.quote or not decision.note:",
                "test_a_malformed_entry_is_refused",
            ),
            # ---- 2026-09-23 review: the guards it found without a test or a case
            (
                "a T11 kind this lane does not decide",
                "        if rule is None:",
                "test_a_t11_kind_this_lane_does_not_decide_is_refused",
            ),
            (
                "T11 reports a site once",
                "        if finding.site_id in by_site:",
                "test_t11_reporting_a_site_twice_is_refused",
            ),
            (
                "a pair's item was collected",
                "        if entity is None:",
                "test_a_pair_whose_item_was_not_collected_is_refused",
            ),
            (
                "Wikidata answered every item",
                "    if missing:",
                "test_wikidata_answering_no_entity_is_refused",
            ),
            (
                "a decision names a curated site",
                "        if site is None:",
                "test_a_decision_for_a_site_that_is_not_curated_is_refused",
            ),
            (
                "the decisions file exists",
                '    if not path.exists():\n        raise PlanError(f"{path} is missing - the reviewed decisions',
                "test_a_missing_decisions_file_is_refused",
            ),
            (
                "a decision names a UUID",
                "        if not UUID_RE.match(decision.site_id):",
                "test_a_malformed_entry_is_refused",
            ),
            (
                "an export holds a curated site",
                '    if not rows["site"]:',
                "test_an_export_is_its_one_snapshot_and_at_least_one_site",
            ),
            # ---- 2026-09-23: the owner-case duplicate list (bcases/DUPLICATES.jsonl)
            (
                "the duplicate list exists",
                '    if not path.exists():\n        raise PlanError(f"{path} is missing - the owner-case',
                "test_a_missing_list_is_refused",
            ),
            (
                "a listed row is a UUID",
                "            if not UUID_RE.match(sid):",
                "test_a_malformed_list_is_refused",
            ),
            (
                "a listed loser has another row as survivor and evidence",
                "        if listed.loser == listed.survivor or not listed.evidence:",
                "test_a_malformed_list_is_refused",
            ),
            ("a loser is listed once", "    if twice:", "test_a_malformed_list_is_refused"),
            (
                "the held file exists",
                '    if not path.exists():\n        raise PlanError(f"{path} is missing - the pairs held',
                "test_the_held_file_names_every_site_of_its_groups",
            ),
            (
                "a held site is a UUID",
                "            if not UUID_RE.match(str(sid)):",
                "test_the_held_file_names_every_site_of_its_groups",
            ),
            (
                "a listed row is curated",
                "        if loser is None or survivor is None:",
                "test_a_listed_site_that_is_not_curated_is_refused",
            ),
            (
                "a listed pair still shares the item it names",
                '        if qid is None or _item_of(survivor) != qid or f"both rows carry {qid};" not in claim:',
                "test_a_listed_pair_that_no_longer_shares_its_item_is_refused",
            ),
            (
                "a listed pair is within the list's 2 km",
                "        if metres > DUP_MAX_M:",
                "test_a_listed_pair_now_further_apart_than_the_list_allows_is_refused",
            ),
            (
                "no pair held for the owner",
                "        if {dup.loser, dup.survivor} & held:",
                "test_a_pair_held_for_the_owner_is_never_retired",
            ),
            (
                "the listed evidence goes into the journal",
                "        if dup.listed:",
                "test_a_listed_loser_is_retired_as_a_duplicate_of_its_survivor",
            ),
        )
    ),
    *(
        Case(f"scope: {label}", SCOPE, old, new, test, SCOPE_TESTS)
        for label, old, new, test in (
            (
                "rule (a) turns retired into pending only",
                '            elif decision.rule == "a" and decision.status == PENDING:',
                "            elif True:",
                "test_rule_a_can_only_turn_a_retirement_into_pending",
            ),
            (
                "only a Museum row is kept by the museum rule",
                '            and "museum" in str(site["site_type"]).casefold()',
                "            and True",
                "test_an_undated_museum_is_kept_by_the_museum_rule_and_nothing_else_is",
            ),
            (
                "the older row survives",
                '        str(site["created_at"]),\n',
                "",
                "test_the_older_row_survives_before_the_one_with_more_links",
            ),
            (
                "an assessed site is left alone",
                '    out = [d for d in out if d.site["scope_status"] is None]',
                "    out = list(out)",
                "test_a_site_already_assessed_is_left_alone",
            ),
            (
                "a decision without a finding is refused",
                "    for site_id in sorted(unused):",
                "    for site_id in sorted(set()):",
                "test_a_decision_without_a_finding_is_refused",
            ),
            (
                "names fold width",
                '    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())',
                '    return " ".join(name.casefold().split())',
                "test_names_fold_case_width_and_spaces_but_nothing_else",
            ),
            (
                "rule (b) retires or keeps pending, nothing else",
                '        elif decision.rule == "b" and decision.status in (RETIRED, PENDING):',
                '        elif decision.rule == "b":',
                "test_an_undated_row_cannot_be_kept_in_scope_by_rule_b",
            ),
            (
                "a duplicate loser another rule decided",
                "        if dup.loser in decided or dup.loser in retired_survivors - {dup.survivor}:",
                "        if dup.loser in retired_survivors - {dup.survivor}:",
                "test_a_duplicate_loser_another_rule_decided_is_refused",
            ),
            (
                "a duplicate loser that is another pair's survivor",
                "        if dup.loser in decided or dup.loser in retired_survivors - {dup.survivor}:",
                "        if dup.loser in decided:",
                "test_a_duplicate_chain_never_retires_a_survivor",
            ),
            (
                "a pair found and listed is one retirement",
                "        elif own.survivor == dup.survivor:",
                "        elif False:",
                "test_a_pair_found_and_listed_is_one_retirement_with_both_evidences",
            ),
            (
                "a disputed loser is not retired",
                "    for loser in sorted(set(by_loser) - disputed):",
                "    for loser in sorted(set(by_loser)):",
                "test_a_loser_the_two_name_with_different_survivors_is_refused",
            ),
            (
                "the planner reads the list",
                "                listed=load_listed_duplicates(DUPLICATES_LIST),",
                "                listed=(),",
                "test_the_planner_reads_the_list_and_the_held_pairs",
            ),
            (
                "the planner reads the held pairs",
                "                held=load_held_sites(DUPLICATES_HELD),",
                "                held=frozenset(),",
                "test_the_planner_reads_the_list_and_the_held_pairs",
            ),
        )
    ),
    Case(
        "scope: the premise holds the description",
        LANE,
        "        \"coalesce(u.site_type, 'NULL'), u.name, md5(coalesce(u.description, '')))\"",
        "        \"coalesce(u.site_type, 'NULL'), u.name)\"",
        "test_the_premise_holds_the_description_a_quote_rests_on",
        SCOPE_TESTS,
    ),
    # ------------------------------------------------------------------- the reversal planner
    *(
        guard(f"reversal: {label}", REVERSAL, needle, test, REVERSAL_TESTS)
        for label, needle, test in (
            (
                "the list is the code's",
                "    if sorted(ids) != sorted(expected) or len(set(ids)) != len(ids):",
                "test_the_reviewed_list_and_the_code_must_name_the_same_rows",
            ),
            (
                "the journal row exists",
                "    if entry is None:",
                "test_each_check_refuses_with_its_reason",
            ),
            (
                "a column the lane owns",
                "    if reason.column not in lane.columns:",
                "test_a_column_the_lane_does_not_own_is_refused",
            ),
            (
                "a curated site",
                '    if site is None or site["source_id"] != CURATED_SOURCE:',
                "test_each_check_refuses_with_its_reason",
            ),
            ("an unbroken chain", "    if broken is not None:", "test_a_broken_chain_is_refused"),
            (
                "the last write of its cell",
                "    if not cell.chain or cell.chain[-1].id != reason.journal_id:",
                "test_a_row_another_write_superseded_is_not_undone",
            ),
            (
                "no NULL restored",
                "    if restored is None:",
                "test_a_row_that_replaced_null_is_not_restored",
            ),
            (
                "every quote is where it says",
                '        if problem is not None:\n            return verdict(False, "evidence-not-found", problem)',
                "test_evidence_that_is_not_where_it_says_refuses",
            ),
            # ---- 2026-09-23: the second list - the re-review, the journal quote, the period label
            (
                "the re-review file exists",
                '    if not path.exists():\n        raise PlanError(f"{path} is missing - the re-review',
                "test_the_re_review_file_is_read_by_change_key_once_each",
            ),
            (
                "the re-review decides a write once",
                '        if row["change_key"] in rows:',
                "test_the_re_review_file_is_read_by_change_key_once_each",
            ),
            (
                "a re-review quote names a row of the re-review",
                "    if row is None:",
                "test_a_re_review_row_that_did_not_reverse_this_write_refuses",
            ),
            (
                "the re-review decided to reverse",
                '    if row["decision"] != "reverse":',
                "test_a_re_review_row_that_did_not_reverse_this_write_refuses",
            ),
            (
                "the re-review row is the journal row's write",
                "    if decided != written:",
                "test_a_re_review_row_that_did_not_reverse_this_write_refuses",
            ),
            (
                "a re-review problem refuses the quote",
                "        if problem is not None:\n            return problem",
                "test_a_re_review_row_that_did_not_reverse_this_write_refuses",
            ),
            (
                "the undone row carries evidence",
                '        if entry.get("evidence") is None:',
                "test_a_journal_row_without_evidence_refuses",
            ),
            (
                "a restored label is its start's bucket",
                "        if v.new_value != bucket:",
                "test_a_label_whose_start_is_not_restored_is_refused",
            ),
            (
                "a start never leaves its label behind",
                "        if _bucket(v.new_value) != label:",
                "test_a_start_that_would_leave_its_label_behind_is_refused",
            ),
            (
                "a pair broken before the list does not hold a start",
                "        if _bucket(site[PERIOD_START]) != site[PERIOD_NAME]:",
                "test_a_label_that_was_not_the_bucket_before_does_not_hold_the_start",
            ),
            (
                "the gold standard judged it CORRECT",
                '        if verdict is None or verdict["verdict"] != "CORRECT":',
                "test_the_gold_standard_must_judge_the_restored_value_itself",
            ),
            (
                "the gold standard judged the restored value",
                '        if str(record["db_fields"].get(reason.column)) != str(restored):',
                "test_the_gold_standard_must_judge_the_restored_value_itself",
            ),
            (
                "the gold record is the site's",
                "        if record is None or ref != reason.site_id:",
                "test_a_gold_record_of_another_site_does_not_count",
            ),
            # ---- 2026-09-23 review: the guards it found without a test or a case
            (
                "the reasons file exists",
                '    if not path.exists():\n        raise PlanError(f"{path} is missing - the reviewed reasons',
                "test_a_missing_reasons_file_is_refused",
            ),
            (
                "a reversal needs a reason and quotes",
                "        if not r.reason or not r.quotes or any(not q.text.strip() for q in r.quotes):",
                "test_a_reversal_without_a_reason_or_evidence_is_refused",
            ),
            (
                "a quoted page was collected",
                "        if quote.source not in pages:",
                "test_evidence_that_is_not_where_it_says_refuses",
            ),
            (
                "the quote is in its source",
                "    if quote.text not in text:",
                "test_evidence_that_is_not_where_it_says_refuses",
            ),
        )
    ),
    *(
        Case(f"reversal: {label}", REVERSAL, old, new, test, REVERSAL_TESTS)
        for label, old, new, test in (
            (
                "the named row is the reason's cell",
                '    if (\n        entry["table_name"] != "unified_sites"',
                '    if False and (\n        entry["table_name"] != "unified_sites"',
                "test_each_check_refuses_with_its_reason",
            ),
            (
                "the restored value reads in its column",
                "    try:\n        typed_value(lane.cell(reason.column), str(restored))",
                "    try:\n        pass",
                "test_a_restored_value_the_column_cannot_read_is_refused",
            ),
            (
                "a source this lane cannot check",
                '        return f"{quote.source!r} is not a source this lane can check"',
                "        text = quote.text",
                "test_a_quote_of_a_source_this_lane_cannot_check_refuses",
            ),
            (
                "a journal quote names no other row",
                '    elif kind == "journal" and not ref:',
                '    elif kind == "journal":',
                "test_a_journal_quote_names_no_other_row",
            ),
            (
                "a restored label follows the list's start",
                "            starts[v.site_id].new_value if v.site_id in starts else sites[v.site_id][PERIOD_START]",
                "            sites[v.site_id][PERIOD_START]",
                "test_a_start_and_its_label_go_back_together",
            ),
            (
                "a start is checked against the list's label",
                "        label = names[v.site_id].new_value if v.site_id in names else site[PERIOD_NAME]",
                "        label = site[PERIOD_NAME]",
                "test_a_start_and_its_label_go_back_together",
            ),
            (
                "the list keeps the period label",
                "    verdicts = keep_the_period_label(verdicts, sites)",
                "    pass",
                "test_a_start_that_would_leave_its_label_behind_is_refused",
            ),
            (
                "the period pair is read for every site",
                "    return (*lane.columns, *(c for c in (PERIOD_START, PERIOD_NAME) if c not in lane.columns))",
                "    return lane.columns",
                "test_load_state_reads_the_row_the_site_and_the_chain",
            ),
            (
                "a list that quotes the re-review is found",
                '    return any(q.source.partition(":")[0] == REREVIEW_KIND for r in reasons for q in r.quotes)',
                "    return False",
                "test_only_a_list_that_cites_the_re_review_needs_it",
            ),
            (
                "--lane names a reversal lane",
                '    ap.add_argument("--lane", required=True, choices=sorted(REVERSAL_LISTS))',
                '    ap.add_argument("--lane", required=True)',
                "test_the_lane_is_named_and_must_be_a_reversal_lane",
            ),
            (
                "--write reads the re-review copy",
                "            rereview = load_rereview(out / REREVIEW_FILE) if cites_the_rereview(reasons) else {}",
                "            rereview = {}",
                "test_write_plans_a_rereview_quoted_list_from_the_lane_s_copy",
            ),
        )
    ),
    Case(
        "reversal: the second list reads back the period pair",
        LANE,
        "        (\n            _PERIOD_MISMATCH.metric,\n            f\"FROM unified_sites WHERE source_id = 'ancient_nerds' AND {_PERIOD_MISMATCH.predicate}\",\n        ),\n    ],\n)\n\n#: Each reversal lane",
        "    ],\n)\n\n#: Each reversal lane",
        "test_the_second_list_reads_back_the_period_pair_and_its_own_residual",
        REVERSAL_TESTS,
    ),
    # ------------------------------------------ the tagged export the cell lanes share (plan.py)
    *(
        guard(f"tagged export: {label}", PLAN, needle, test, CELL_TESTS)
        for label, needle, test in (
            (
                "a kind is a plain word",
                "        if not _EXPORT_KIND.match(kind) or kind == SNAPSHOT_KIND:",
                "test_a_kind_that_is_not_a_plain_word_is_refused",
            ),
            (
                "one snapshot line",
                "    if len(stamps) != 1:",
                "test_the_rows_of_each_kind_and_one_snapshot",
            ),
        )
    ),
    *(
        Case(f"tagged export: {label}", PLAN, old, new, test, CELL_TESTS)
        for label, old, new, test in (
            (
                "a line of a kind nobody asked for",
                '            raise PlanError(f"the export holds a line of kind {kind!r}: {line[:80]!r}")',
                "            continue",
                "test_the_rows_of_each_kind_and_one_snapshot",
            ),
            (
                "a failed export",
                '    if proc.returncode != 0:\n        raise PlanError(f"the export failed',
                '    if False:\n        raise PlanError(f"the export failed',
                "test_a_failed_export_is_refused_and_keeps_nothing",
            ),
        )
    ),
    # ------------------------------------------ guard 6's inverse clause, its probe, the residual
    *(
        Case(f"cells: {label}", path, old, new, test, CELL_TESTS)
        for label, path, old, new, test in (
            (
                "guard 6: the named row wrote the planned old value",
                APPLY,
                '        add("               AND l.new_value IS NOT DISTINCT FROM p.old_value")\n',
                "",
                "test_guard_6_requires_the_exact_inverse_of_the_named_row",
            ),
            (
                "guard 6: the named row replaced the planned new value",
                APPLY,
                '        add("               AND l.old_value IS NOT DISTINCT FROM p.new_value)")',
                '        add("               )")',
                "test_guard_6_requires_the_exact_inverse_of_the_named_row",
            ),
            (
                "the inverse probe restores another value from its own row",
                APPLY,
                '                "guard 6 - a cell that names its journal row but restores another '
                'value",\n                corrupt(0, new_value=NEVER_STORED[first_cell.sql_type]),',
                '                "guard 6 - a cell that names its journal row but restores another '
                'value",\n                corrupt(0, journal_id=0),',
                "test_the_inverse_probe_names_its_own_row_and_restores_another_value",
            ),
            (
                "the reversal residual covers every cell",
                LANE,
                '    holds = typed_case(\n        cells,\n        "l.new_value",',
                '    holds = typed_case(\n        cells[:1],\n        "l.new_value",',
                "test_the_residual_compares_each_cell_of_the_lane_in_its_type",
            ),
        )
    ),
    Case(
        "reversal: the site is read through its key",
        REVERSAL,
        '            f"WHERE id IN ({sql_ids(r.site_id for r in reasons)})"',
        '            f"WHERE id::text IN ({sql_ids(r.site_id for r in reasons)})"',
        "test_load_state_reads_the_row_the_site_and_the_chain",
        REVERSAL_TESTS,
    ),
    Case(
        "categorize_period: the first bucket is open below",
        TEXT,
        "        if year < hi:",
        "        if _lo <= year < hi:",
        "test_a_year_below_the_table_floor_is_the_deep_past",
        "tests/pipeline/test_categorize_period.py",
    ),
]


# ------------------------------------------------------------------------------ the image lanes
#: The Phase-2 image residue (design entry 7): the shared chunk writer, the hero repair's
#: extracted invariant and transport, G0b, the attribution lane, and the code fixes W2/W3/W14/W15.
#: Every label starts with "img" - `mutation_sweep.py img` runs exactly these.
CHUNK = REPO / "scripts/remediation/gallery_audit/chunk_writer.py"
HERO_APPLY = REPO / "scripts/remediation/hero_repair/apply.py"
PERSIST = REPO / "scripts/remediation/gallery_audit/persist_verdicts.py"
ATTRIB = REPO / "scripts/remediation/gallery_audit/attribution.py"
DOWNLOADER = REPO / "pipeline/wiki_image_downloader.py"
WIKI_ROUTE = REPO / "api/routes/wiki_images.py"
SHORTS = REPO / "pipeline/video/shorts_select.py"
EXPORTER = REPO / "pipeline/static_exporter.py"
T09 = REPO / "scripts/remediation/census/tests/t09_commons_dimensions.py"
CHUNK_TESTS = "tests/remediation/test_image_chunk_writer.py"
GALLERY_TESTS = "tests/remediation/test_gallery_audit.py"
ATTRIB_TESTS = "tests/remediation/test_gallery_attribution.py"
DL_TESTS = "tests/pipeline/test_wiki_image_downloader_fetch.py"
HERO_TESTS = "tests/api/test_wiki_images_hero.py"
SHORTS_TESTS = "tests/pipeline/test_shorts_select_strict.py"
EXPORT_TESTS = "tests/pipeline/test_static_exporter_served_image.py"
T09_TESTS = "tests/remediation/test_t09.py"
EXPRESS = "test_a_change_the_writer_cannot_express_exactly_is_refused"
DO_BLOCK = "test_every_guard_of_the_transaction_is_rendered_with_its_exact_condition"
INVARIANTS = "test_the_readback_names_every_broken_invariant"
JOURNAL = "test_the_readback_compares_every_journal_column_with_the_plan"

IMAGE_CASES: list[Case] = [
    # -- the shared chunk writer (W4)
    guard(
        "img chunk: only the writable columns", CHUNK, "    if kind is None:", EXPRESS, CHUNK_TESTS
    ),
    guard(
        "img chunk: a boolean is true or false",
        CHUNK,
        '        if kind == "boolean" and value not in ("true", "false"):',
        EXPRESS,
        CHUNK_TESTS,
    ),
    guard(
        "img chunk: a no-op is refused",
        CHUNK,
        "    if change.old_value == change.new_value:",
        EXPRESS,
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: a unified_sites row is its site",
        CHUNK,
        "    elif change.row_key != change.site_id:",
        "    elif False:",
        EXPRESS,
        CHUNK_TESTS,
    ),
    guard(
        "img chunk: a row planned twice",
        CHUNK,
        "        if ident in seen:",
        "test_a_row_planned_twice_is_refused",
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: 100 whole sites per chunk",
        CHUNK,
        "    for number, start in enumerate(range(0, len(order), sites_per_chunk), start=1):",
        "    for number, start in enumerate(range(0, len(order), sites_per_chunk - 1), start=1):",
        "test_chunks_hold_at_most_100_whole_sites_in_the_callers_order",
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: key casts are guarded by CASE",
        CHUNK,
        "    return f\"CASE WHEN p.table_name = {L(table)} THEN {_key(table, 'p.row_key')} END\"",
        '    return _key(table, "p.row_key")',
        "test_every_key_cast_is_guarded_by_its_table",
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: the lint reads the write verbs",
        CHUNK,
        '    for word in ("DELETE", "UPDATE", "TRUNCATE", "DROP", "ALTER"):',
        "    for word in ():",
        "test_the_lint_reads_code_and_not_literals_or_comments",
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: the lint blanks literals",
        CHUNK,
        "    code = re.sub(r\"'(?:[^']|'')*'\", \"''\", sql)",
        "    code = sql",
        "test_the_lint_reads_code_and_not_literals_or_comments",
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: the undo is written first",
        CHUNK,
        '    (directory / "ROLLBACK.sql").write_text(rollback_sql, encoding="utf-8", newline="\\n")\n'
        '    (directory / "APPLY.sql").write_text(apply_sql, encoding="utf-8", newline="\\n")',
        '    (directory / "APPLY.sql").write_text(apply_sql, encoding="utf-8", newline="\\n")\n'
        '    (directory / "ROLLBACK.sql").write_text(rollback_sql, encoding="utf-8", newline="\\n")',
        "test_the_undo_is_written_before_the_write",
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: a delivered chunk is never replaced",
        CHUNK,
        '            raise ChunkError(\n                f"{directory} holds another chunk',
        '            print(\n                f"{directory} holds another chunk',
        "test_a_delivered_chunk_is_never_replaced",
        CHUNK_TESTS,
    ),
    guard(
        "img chunk: the delivered bytes are the render",
        CHUNK,
        '        if text not in (rendered, rendered.replace(TRANSACTION_BOUNDS, "", 1)):',
        "test_a_file_that_is_not_the_plans_is_refused_before_anything_is_sent",
        CHUNK_TESTS,
    ),
    guard(
        "img chunk: the pin names this plan",
        CHUNK,
        "        if pin is None or pin.group(1) != digest:",
        "test_a_file_that_is_not_the_plans_is_refused_before_anything_is_sent",
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: a CRLF checkout is still the plan",
        CHUNK,
        '    return path.read_text(encoding="utf-8")',
        '    return path.read_bytes().decode("utf-8")',
        "test_a_chunk_checked_out_with_crlf_is_still_the_plans",
        CHUNK_TESTS,
    ),
    guard(
        "img chunk: never apply twice",
        CHUNK,
        "    if already:",
        "test_the_apply_writes_journals_and_reads_back_both_ways",
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: only psql's exit 3 ends the session",
        CHUNK,
        "            session_ended=proc.returncode == PSQL_SCRIPT_ERROR,",
        "            session_ended=True,",
        "test_a_dropped_channel_with_an_empty_journal_is_unknown_not_uncommitted",
        CHUNK_TESTS,
    ),
    guard(
        "img chunk: an ended session with no journal",
        CHUNK,
        "    if count == 0 and session_ended:",
        "test_data_changed_underneath_is_not_committed",
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: readback journal -> plan",
        CHUNK,
        "    for ident in sorted(set(journal) - set(planned)):",
        "    for ident in []:",
        "test_the_readback_names_a_journal_row_the_plan_does_not_have",
        CHUNK_TESTS,
    ),
    guard(
        "img chunk: readback plan -> journal",
        CHUNK,
        '        if row is None:\n            problems.append(f"plan -> journal:',
        "test_the_readback_names_a_planned_row_the_journal_does_not_have",
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: readback of the data",
        CHUNK,
        "        elif now[ident] != want_value:",
        "        elif False:",
        "test_the_readback_names_a_row_that_does_not_hold_its_new_value",
        CHUNK_TESTS,
    ),
    guard(
        "img chunk: readback of the invariants",
        CHUNK,
        "            if value != 0:",
        INVARIANTS,
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: a rehearsal shows read-back and ROLLBACK",
        CHUNK,
        '        READBACK_LABEL in proc_stdout and "ROLLBACK" in proc_stdout and "COMMIT" not in proc_stdout\n    )',
        "        True\n    )",
        "test_the_rehearsal_that_never_showed_its_read_back_and_rollback_fails",
        CHUNK_TESTS,
    ),
    guard(
        "img chunk: nothing survives a rehearsal",
        CHUNK,
        "    if left != 0:",
        "test_the_rehearsal_fails_when_its_run_stamp_already_journals_rows",
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: the scope guard names the source",
        CHUNK,
        "     WHERE u.id IS NULL OR u.source_id <> {L(lane.source)};",
        "     WHERE u.id IS NULL;",
        "test_the_scope_guard_refuses_every_site_outside_the_curated_source",
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: may_empty sites are named",
        CHUNK,
        "        if may_empty\n        else",
        "        if False\n        else",
        "test_a_site_the_chunk_may_empty_is_named_in_the_statement",
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: only named sites may lose their image",
        CHUNK,
        "       AND b.site_id NOT IN (SELECT site_id FROM _img_may_empty);",
        "       AND true;",
        "test_a_site_the_chunk_may_empty_is_named_in_the_statement",
        CHUNK_TESTS,
    ),
    # -- the hero repair: extracted invariant and transport (W4)
    Case(
        "img hero: the transport is prod_write's",
        HERO_APPLY,
        "    proc = send(sql, host=host, timeout=timeout)",
        '    proc = subprocess.run(["ssh", host], input=sql, capture_output=True, text=True, timeout=timeout)',
        "test_the_hero_transport_reports_a_timeout_as_an_unknown_outcome",
        CHUNK_TESTS,
    ),
    Case(
        "img hero: the CLI reports an unknown outcome",
        HERO_APPLY,
        '    except OutcomeUnknown as exc:\n        print(\n            f"OUTCOME UNKNOWN',
        '    except KeyError as exc:\n        print(\n            f"OUTCOME UNKNOWN',
        "test_the_hero_transport_reports_a_timeout_as_an_unknown_outcome",
        CHUNK_TESTS,
    ),
    Case(
        "img hero: the at-most form compares > 1",
        HERO_APPLY,
        '"several rows", "> 1"',
        '"several rows", "<> 1"',
        "test_the_hero_invariant_is_the_hero_repairs_own_in_its_at_most_form",
        CHUNK_TESTS,
    ),
    Case(
        "img hero: the exact form compares <> 1",
        HERO_APPLY,
        '"two rows", "<> 1"',
        '"two rows", "> 1"',
        "test_the_hero_statement_is_byte_identical_after_the_extraction",
        CHUNK_TESTS,
    ),
    guard(
        "img hero: the RAISE label is quote-safe",
        HERO_APPLY,
        "    if not LABEL_RE.fullmatch(label):",
        "test_the_invariant_function_refuses_what_cannot_stand_in_its_sql",
        CHUNK_TESTS,
    ),
    # -- G0b: the kinds stated in the rejections (W6)
    guard(
        "img g0b: only PROVEN is written",
        PERSIST,
        '        if mapping != "PROVEN":',
        "test_a_mapping_that_is_not_proven_is_a_named_refusal",
        GALLERY_TESTS,
    ),
    guard(
        "img g0b: the stated kind is the reason's",
        PERSIST,
        "        if named != kind:",
        "test_a_malformed_mapping_record_stops_the_lane",
        GALLERY_TESTS,
    ),
    Case(
        "img g0b: production still holds the proof's row",
        PERSIST,
        "        if v.site_id is not None and (",
        "        if False and (",
        "test_a_row_that_no_longer_matches_the_proof_is_refused",
        GALLERY_TESTS,
    ),
    Case(
        "img g0b: the stamp is decided against G0's plan",
        PERSIST,
        "    stamp = run_stamp if run_stamp is not None else run_stamp_for(write)",
        "    stamp = run_stamp if run_stamp is not None else run_stamp_for(write, output=output)",
        "test_g0b_never_journals_under_the_landed_g0_stamp",
        GALLERY_TESTS,
    ),
    Case(
        "img g0b: its own directory",
        PERSIST,
        '"rejected-kinds", "G0b", "rejected_kinds"',
        '"rejected-kinds", "G0b", None',
        "test_g0b_lives_in_its_own_directory_and_leaves_g0s_files_alone",
        GALLERY_TESTS,
    ),
    Case(
        "img g0b: its SQL raises as G0b",
        PERSIST,
        '"rejected-kinds", "G0b", "rejected_kinds"',
        '"rejected-kinds", "G0", "rejected_kinds"',
        "test_the_g0b_statement_raises_under_its_own_scope_and_writes_its_own_kinds",
        GALLERY_TESTS,
    ),
    Case(
        "img g0b: verify reads for the batch's kinds",
        PERSIST,
        "        unjournalled_label(kinds),",
        '        unjournalled_label(("site_photo",)),',
        "test_the_g0b_verify_reads_for_its_own_kinds",
        GALLERY_TESTS,
    ),
    guard(
        "img g0b: one image, one kind",
        PERSIST,
        '        if image_id in seen and seen[image_id] != kind:\n            raise PersistError(f"{where}: image',
        "test_one_image_with_two_stated_kinds_stops_the_lane",
        GALLERY_TESTS,
    ),
    guard(
        "img g0b: a batch is one source",
        PERSIST,
        "    if len(sources) != 1:",
        "test_a_batch_that_mixes_the_two_sources_is_refused",
        GALLERY_TESTS,
    ),
    # -- the attribution lane (W7)
    guard(
        "img attrib: no fall-through past a present field",
        ATTRIB,
        "        if result is not None:\n            return result",
        "test_a_present_field_that_cannot_be_read_exactly_ends_the_row",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: a replacement character",
        ATTRIB,
        '    if "\\N{REPLACEMENT CHARACTER}" in author:',
        "test_a_present_field_that_cannot_be_read_exactly_ends_the_row",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: an undecoded HTML entity",
        ATTRIB,
        '    if any(_ENTITY.search(text) for text in (author, url or "")):',
        "test_an_entity_parse_attribution_would_store_literally_is_refused",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: 200 characters",
        ATTRIB,
        "    if len(author) > MAX_AUTHOR:",
        "test_a4_refuses_what_it_cannot_read_exactly",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: a non-name",
        ATTRIB,
        '    if author.strip().casefold().rstrip(".") in NOT_A_NAME:',
        "test_a4_refuses_what_it_cannot_read_exactly",
        ATTRIB_TESTS,
    ),
    Case(
        "img attrib: A3 needs exactly one user link",
        ATTRIB,
        "    if len(users) != 1:",
        "    if not users:",
        "test_an_own_work_credit_without_exactly_one_user_link_ends_the_row",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: A3 needs the own-work marker",
        ATTRIB,
        "    if 'class=\"int-own-work\"' not in credit:",
        "test_a_credit_without_the_own_work_marker_is_not_a3",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: A4 reads markup only as one link",
        ATTRIB,
        "    if re.search(r\"[\\[\\]{}<>|=]|''|~~~|https?://\", value):",
        "test_a4_refuses_what_it_cannot_read_exactly",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: one {{Information}} only",
        ATTRIB,
        "    if len(starts) != 1:",
        "test_an_empty_or_doubled_information_template_gives_no_route",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: one credit, one source",
        ATTRIB,
        '        if row.author_url not in (None, "") and row.author_url != found.author_url:',
        "test_a_row_whose_url_is_another_sources_is_listed_not_mixed",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: an author already set stops the lane",
        ATTRIB,
        '        if row.author not in (None, ""):',
        "test_a_row_that_already_has_an_author_stops_the_lane",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: author_url where the span names one",
        ATTRIB,
        '        if found.author_url is not None and row.author_url in (None, ""):',
        "test_the_plan_writes_author_and_its_url_with_a_pointer_to_the_evidence_line",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: the recheck compares revids",
        ATTRIB,
        '        if page.revid != record["revid"]:',
        "test_the_recheck_passes_on_the_same_page_and_names_every_drift",
        ATTRIB_TESTS,
    ),
    Case(
        "img attrib: maxlag is asked again",
        ATTRIB,
        '        if not answer.get("error"):\n            break',
        "        if True:\n            break",
        "test_a_maxlag_refusal_is_asked_again_and_then_raises",
        ATTRIB_TESTS,
    ),
    # -- the downloader's fetch rule (W2)
    guard(
        "img downloader: a small original is fetched itself",
        DOWNLOADER,
        "    if original_width <= FETCH_BUCKET:",
        "test_an_original_no_wider_than_the_bucket_is_fetched_itself",
        DL_TESTS,
    ),
    guard(
        "img downloader: an upscale is refused",
        DOWNLOADER,
        "            if img.width > original_width:",
        "test_an_image_wider_than_its_original_is_refused_as_an_upscale",
        DL_TESTS,
    ),
    guard(
        "img downloader: a non-200 raises",
        DOWNLOADER,
        "    if resp.status_code != 200:\n        raise DownloadError",
        "test_a_commons_400_is_an_error_and_not_a_skip",
        DL_TESTS,
    ),
    Case(
        "img downloader: never overwrite a file",
        DOWNLOADER,
        '        with dest_path.open("xb") as fh:',
        '        with dest_path.open("wb") as fh:',
        "test_an_existing_file_is_never_overwritten",
        DL_TESTS,
    ),
    guard(
        "img downloader: downscale to LOCAL_MAX_WIDTH",
        DOWNLOADER,
        "            if target != img.size:",
        "test_a_large_original_arrives_as_the_bucket_and_is_stored_at_1600",
        DL_TESTS,
    ),
    Case(
        "img downloader: failures are collected",
        DOWNLOADER,
        '                failures.append(FailedDownload(img.get("title", "?"), e.url, e.reason))',
        "                pass",
        "test_the_sequential_runner_returns_every_failure_by_name",
        DL_TESTS,
    ),
    guard(
        "img downloader: the run exits non-zero",
        DOWNLOADER,
        "    if failures:\n        for failure in failures:",
        "test_a_run_with_failures_exits_non_zero_and_lists_them",
        DL_TESTS,
    ),
    # -- the set-hero endpoint (W3)
    Case(
        "img set-hero: 1600 px",
        WIKI_ROUTE,
        "HERO_WIDTH = 1600",
        "HERO_WIDTH = 800",
        "test_a_wide_source_becomes_a_1600_px_hero_with_its_aspect_kept",
        HERO_TESTS,
    ),
    Case(
        "img set-hero: never upscale",
        WIKI_ROUTE,
        "    if img.width > HERO_WIDTH:",
        "    if img.width != HERO_WIDTH:",
        "test_a_source_narrower_than_the_hero_width_is_never_upscaled",
        HERO_TESTS,
    ),
    Case(
        "img hero-status: the row's own file",
        WIKI_ROUTE,
        '            "path": f"/data/images/wiki/{sid_short}/{row[3]}",',
        '            "path": f"/data/images/wiki/{sid_short}/hero.webp",',
        "test_hero_status_names_the_hero_rows_own_file",
        HERO_TESTS,
    ),
    # -- the shorts selector on the strict VLM call (W14)
    Case(
        "img shorts: auth and quota raise at once",
        SHORTS,
        "        except VLM_NOT_RETRIED:\n            raise\n",
        "",
        "test_a_dead_key_or_a_spent_budget_raises_at_once",
        SHORTS_TESTS,
    ),
    guard(
        "img shorts: the last failure raises",
        SHORTS,
        "            if attempt == VLM_ATTEMPTS:\n                exc.add_note(",
        "test_a_failure_that_outlasts_the_retries_raises_and_names_the_image",
        SHORTS_TESTS,
    ),
    guard(
        "img shorts: no verdict raises",
        SHORTS,
        "        if attempt == VLM_ATTEMPTS:\n            raise NoVerdictError(",
        "test_an_answer_that_never_carries_a_json_verdict_stops_the_run",
        SHORTS_TESTS,
    ),
    Case(
        "img shorts: the strict call",
        SHORTS,
        "            raw = mm.minimax_vlm_strict(client, vlm_bytes(path), prompt)",
        "            raw = mm.minimax_vlm(client, vlm_bytes(path), prompt)",
        "test_a_2xx_whose_base_resp_reports_an_error_is_an_error_not_a_verdict",
        SHORTS_TESTS,
    ),
    # -- the static export's site image (W15)
    Case(
        "img export: an excluded image is never the site image",
        EXPORTER,
        "WHERE site_id = us.id AND is_excluded IS NOT TRUE",
        "WHERE site_id = us.id",
        "test_the_exported_site_image_is_never_an_excluded_row",
        EXPORT_TESTS,
    ),
    # -- review of 2026-09-23: the DO block, condition by condition
    Case(
        "img chunk: guard 2, the image row lives on the named site",
        CHUNK,
        "     WHERE p.table_name = 'wiki_images' AND (w.id IS NULL OR w.site_id IS DISTINCT FROM"
        " p.site_id);",
        "     WHERE false;",
        DO_BLOCK,
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: guard 3 compares the old value",
        CHUNK,
        "       AND t.{column}::text IS DISTINCT FROM p.old_value;",
        "       AND false;",
        DO_BLOCK,
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: exactly the planned rows moved",
        CHUNK,
        "    IF moved <> expected THEN",
        "    IF false THEN",
        DO_BLOCK,
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: invariant 1 compares the new value",
        CHUNK,
        "       AND t.{column}::text IS DISTINCT FROM p.new_value;",
        "       AND false;",
        DO_BLOCK,
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: invariant 2 compares values and keys",
        CHUNK,
        "     WHERE l.id IS NULL OR l.old_value IS DISTINCT FROM p.old_value\n"
        "        OR l.new_value IS DISTINCT FROM p.new_value OR l.change_key IS DISTINCT FROM"
        " p.change_key;",
        "     WHERE l.id IS NULL;",
        DO_BLOCK,
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: invariant 3 counts the whole stamp",
        CHUNK,
        "    IF bad > 0 OR (SELECT count(*) FROM remediation_change_log WHERE run_stamp = {s})"
        " <> expected THEN",
        "    IF bad > 0 THEN",
        DO_BLOCK,
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: invariant 5 reads excluded heroes",
        CHUNK,
        "     WHERE w.site_id IN (SELECT site_id FROM {PLAN_TABLE}) AND w.is_hero AND"
        " w.is_excluded IS TRUE;",
        "     WHERE false;",
        DO_BLOCK,
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: invariant 6 knows the live sites",
        CHUNK,
        "   WHERE w.site_id IN (SELECT site_id FROM {PLAN_TABLE}) AND w.is_excluded IS NOT TRUE;",
        "   WHERE false;",
        DO_BLOCK,
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: invariant 7 reads the vocabulary",
        CHUNK,
        "       AND w.image_kind IS NOT NULL AND w.image_kind NOT IN ({vocab});",
        "       AND false;",
        DO_BLOCK,
        CHUNK_TESTS,
    ),
    # -- the read-back: the invariant read, the journal read, and the settling
    Case(
        "img chunk: after-read, two heroes",
        CHUNK,
        "     GROUP BY w.site_id HAVING count(*) FILTER (WHERE w.is_hero) > 1) x)::int AS"
        " sites_with_two_heroes,",
        "     GROUP BY w.site_id HAVING count(*) FILTER (WHERE w.is_hero) > 9) x)::int AS"
        " sites_with_two_heroes,",
        INVARIANTS,
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: after-read, excluded heroes",
        CHUNK,
        "     AND w.is_hero AND w.is_excluded IS TRUE)::int AS excluded_heroes,",
        "     AND w.is_hero)::int AS excluded_heroes,",
        INVARIANTS,
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: after-read, kinds",
        CHUNK,
        "     AND w.image_kind IS NOT NULL AND w.image_kind NOT IN ({vocab}))::int AS"
        " kinds_outside_vocabulary,",
        "     AND w.image_kind IS NOT NULL)::int AS kinds_outside_vocabulary,",
        INVARIANTS,
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: after-read, the curated source",
        CHUNK,
        "     AND u.source_id <> {source})::int AS sites_outside_the_curated_source",
        "     AND u.source_id <> 'lyra')::int AS sites_outside_the_curated_source",
        INVARIANTS,
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: the journal read selects test id and confidence",
        CHUNK,
        '        " new_value, change_key, test_id, confidence FROM remediation_change_log"',
        '        " new_value, change_key FROM remediation_change_log"',
        JOURNAL,
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: readback compares test id and confidence",
        CHUNK,
        '            "test_id": lane.test_id,\n            "confidence": lane.confidence,\n',
        "",
        JOURNAL,
        CHUNK_TESTS,
    ),
    guard(
        "img chunk: a journal row held twice",
        CHUNK,
        "        if ident in journal:",
        "test_the_readback_names_a_journal_row_it_holds_twice",
        CHUNK_TESTS,
    ),
    guard(
        "img chunk: a partial journal is unknown",
        CHUNK,
        "    if count != len(chunk.changes):",
        "test_a_journal_that_holds_part_of_the_chunk_is_an_unknown_outcome",
        CHUNK_TESTS,
    ),
    # -- the plan files and the change model
    guard(
        "img chunk: the change key is the lane's",
        CHUNK,
        '        if row["change_key"] != change_key(lane, change):',
        "test_a_plan_record_whose_change_key_this_lane_does_not_make_is_refused",
        CHUNK_TESTS,
    ),
    guard(
        "img chunk: a rule is a rule id",
        CHUNK,
        "    if not TOKEN_RE.fullmatch(change.rule.lower()):",
        EXPRESS,
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: a reason carries no control character",
        CHUNK,
        '    _no_control(change.reason, what="a reason")',
        "    pass",
        EXPRESS,
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: line separators are control characters",
        CHUNK,
        "    return any(ord(ch) < 32 or 127 <= ord(ch) <= 159 or ch in LINE_BREAKERS for ch in value)",
        "    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)",
        EXPRESS,
        CHUNK_TESTS,
    ),
    Case(
        "img chunk: a plan is split at newlines only",
        CHUNK,
        '    for lineno, line in enumerate(pv.jsonl_lines(plan_path.read_text(encoding="utf-8")),'
        " start=1):",
        '    for lineno, line in enumerate(plan_path.read_text(encoding="utf-8").splitlines(),'
        " start=1):",
        "test_a_delivered_value_with_a_line_separator_is_refused_by_name_not_by_traceback",
        CHUNK_TESTS,
    ),
    # -- persist_verdicts: the kind test and the JSON-lines readers
    guard(
        "img pv: kind_test reads the vocabulary",
        PERSIST,
        "    if not kinds or any(kind not in VOCAB for kind in kinds):",
        "test_kind_test_refuses_what_is_not_a_set_of_image_kinds",
        GALLERY_TESTS,
    ),
    Case(
        "img pv: JSON lines split at newlines only",
        PROD_WRITE,  # moved from persist_verdicts on 2026-09-25 (audit m9); pv re-exports it
        '    return text.split("\\n")',
        "    return text.splitlines()",
        "test_a_plan_record_with_a_line_separator_is_read_whole",
        GALLERY_TESTS,
    ),
    Case(
        "img pv: production rows split at newlines only",
        PERSIST,
        "    for line in jsonl_lines(proc.stdout):",
        "    for line in proc.stdout.splitlines():",
        "test_a_production_row_with_a_line_separator_is_read_whole",
        GALLERY_TESTS,
    ),
    # -- the attribution lane
    guard(
        "img attrib: wiki markup is not a name",
        ATTRIB,
        '    if any(mark in text for text in (author, url or "") for mark in WIKI_MARKUP):',
        "test_wiki_markup_in_a_rendered_field_is_not_a_name",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: a Wikimedia link must be a user page",
        ATTRIB,
        "    if url is not None and names_the_platform(url):",
        "test_a_link_into_wikimedia_that_is_not_a_user_page_names_the_platform",
        ATTRIB_TESTS,
    ),
    Case(
        "img attrib: a user page does not name the platform",
        ATTRIB,
        "    return not _USER_PATH.fullmatch(urllib.parse.unquote(parts.path))",
        "    return True",
        "test_a_user_page_or_the_authors_own_site_is_the_authors_link",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: only a Wikimedia host names the platform",
        ATTRIB,
        '    if not any(host == domain or host.endswith(f".{domain}") for domain in WIKIMEDIA_DOMAINS):',
        "test_a_user_page_or_the_authors_own_site_is_the_authors_link",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: a control character or line separator",
        ATTRIB,
        '    if any(CW.has_control(text) for text in (author, url or "")):',
        "test_a_control_character_or_line_separator_in_the_span_is_refused",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: a plain web address",
        ATTRIB,
        r"""    if url is not None and not re.fullmatch(r"https?://[^\s\"'<>]+", url):""",
        "test_a_link_that_is_not_a_plain_web_address_is_refused",
        ATTRIB_TESTS,
    ),
    Case(
        "img attrib: A3 without one user link ends the row",
        ATTRIB,
        "        return Refused(\n"
        '            "A3", f"the own-work credit carries {len(users)} user links, not exactly one",'
        " credit\n"
        "        )",
        "        return None",
        "test_an_own_work_credit_without_exactly_one_user_link_ends_the_row",
        ATTRIB_TESTS,
    ),
    Case(
        "img attrib: A3's refusal ends the row",
        ATTRIB,
        '    return _read("A3", "Credit", anchor, anchor)',
        '    found = _read("A3", "Credit", anchor, anchor)\n'
        "    return found if isinstance(found, Found) else None",
        "test_an_own_work_user_link_that_cannot_be_read_ends_the_row",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: a batch answer carries its query",
        ATTRIB,
        '    if "query" not in payload["json"]:',
        "test_a_batch_answer_without_a_query_stops_the_lane",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: one revision and its imageinfo",
        ATTRIB,
        "        if len(revisions) != 1 or info is None:",
        "test_a_page_without_one_revision_and_its_imageinfo_is_named",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: the recheck hashes the stored span",
        ATTRIB,
        '        if sha256_text(str(record["span"])) != record["span_sha256"]:',
        "test_the_recheck_passes_on_the_same_page_and_names_every_drift",
        ATTRIB_TESTS,
    ),
    guard(
        "img attrib: an unclosed template",
        ATTRIB,
        "    if body is None:",
        "test_an_unclosed_information_template_gives_no_route",
        ATTRIB_TESTS,
    ),
    Case(
        "img attrib: evidence is split at newlines only",
        ATTRIB,
        '        for line in pv.jsonl_lines(path.read_text(encoding="utf-8"))',
        '        for line in path.read_text(encoding="utf-8").splitlines()',
        "test_the_evidence_file_is_read_back_whole_when_a_span_carries_a_line_separator",
        ATTRIB_TESTS,
    ),
    # -- the downloader's site run
    Case(
        "img downloader: answers keyed by the asked title",
        DOWNLOADER,
        "        page = pages.get(dereference(title, normalized))",
        "        page = pages.get(title)",
        "test_an_underscore_media_list_title_is_stored_with_its_width_and_a_bare_url",
        DL_TESTS,
    ),
    Case(
        "img downloader: the original URL is parse_attribution's",
        DOWNLOADER,
        '            "original_url": original["original_url"],',
        '            "original_url": info.get("url"),',
        "test_the_metadata_batch_answers_under_the_title_that_was_asked",
        DL_TESTS,
    ),
    guard(
        "img downloader: an upload original has no query",
        DOWNLOADER,
        "    if parsed.query or parsed.fragment:",
        "test_what_has_no_valid_fetch_is_refused_by_name",
        DL_TESTS,
    ),
    guard(
        "img downloader: the byte cap",
        DOWNLOADER,
        "    if len(raw_bytes) > MAX_RAW_BYTES:",
        "test_an_answer_over_the_byte_limit_is_refused",
        DL_TESTS,
    ),
    Case(
        "img downloader: the rows are read with --force too",
        DOWNLOADER,
        "        rows = session.execute(\n"
        '            text("SELECT original_url, filename FROM wiki_images WHERE site_id = :sid"),',
        "        rows = [] if force else session.execute(\n"
        '            text("SELECT original_url, filename FROM wiki_images WHERE site_id = :sid"),',
        "test_a_file_on_disk_that_a_row_names_is_done",
        DL_TESTS,
    ),
    guard(
        "img downloader: a file no row names is a failure",
        DOWNLOADER,
        "        if on_disk and not registered:",
        "test_a_file_on_disk_that_no_row_names_is_a_named_failure",
        DL_TESTS,
    ),
    guard(
        "img downloader: an insert failure is named",
        DOWNLOADER,
        '            if not (isinstance(exc, IntegrityError) and "uq_wiki_image_site_url" in str(exc)):',
        "test_an_insert_that_fails_is_a_named_failure_and_moves_no_thumbnail",
        DL_TESTS,
    ),
    Case(
        "img downloader: no site-level catch",
        DOWNLOADER,
        "        count, failures = process_site(\n"
        "            site, dry_run=dry_run, max_per_category=max_per_category, force=force\n"
        "        )",
        "        try:\n"
        "            count, failures = process_site(\n"
        "                site, dry_run=dry_run, max_per_category=max_per_category, force=force\n"
        "            )\n"
        "        except Exception:\n"
        "            continue",
        "test_an_error_that_is_not_an_image_failure_stops_the_run",
        DL_TESTS,
    ),
    # -- T09's historic caps, bound to the snapshot they made
    guard(
        "img t09: the caps are bound to their snapshot",
        T09,
        "    if datetime.fromisoformat(exported_at) >= HISTORIC_CAPS_UNTIL:",
        "test_the_800_and_1600_px_notes_are_refused_for_a_later_snapshot",
        T09_TESTS,
    ),
    guard(
        "img t09: a snapshot without an export time",
        T09,
        "    if exported_at is None:",
        "test_the_800_and_1600_px_notes_are_refused_for_a_later_snapshot",
        T09_TESTS,
    ),
]
CASES += IMAGE_CASES


# ------------------------------------------------------------ journal-reversal-3 (2026-09-25)
#: The third reversal list: the `opus:<change_key>` source kind (`reversal.load_opus`,
#: `_opus_text`), the lane's registration in `lane.py` and the list's builder (`reversal_opus.py`).
#: A block of its own after the image lanes; every label starts with "reversal 3" -
#: `mutation_sweep.py "reversal 3"` runs exactly these.
REVERSAL_OPUS = MECHANICAL / "reversal_opus.py"
REVERSAL_OPUS_TESTS = "tests/remediation/test_mechanical_reversal_opus.py"
REVERSAL_3_CASES: list[Case] = [
    *(
        guard(f"reversal 3: {label}", REVERSAL, needle, test, REVERSAL_TESTS)
        for label, needle, test in (
            (
                "an opus quote names a row of the audit",
                "    if judged is None:",
                "test_a_decision_that_did_not_revert_this_write_refuses",
            ),
            (
                "the audit decided a reversal",
                "    if not judged.reversal:",
                "test_a_decision_that_did_not_revert_this_write_refuses",
            ),
            (
                "the audit judged the journal row's write",
                "    if audited != wrote:",
                "test_a_decision_that_did_not_revert_this_write_refuses",
            ),
            (
                "an audit problem refuses the quote",
                "        if unjudged is not None:\n            return unjudged",
                "test_a_decision_that_did_not_revert_this_write_refuses",
            ),
            (
                "an opus quote's page is the audit's decisions",
                "    if kind == OPUS_KIND:\n        return OPUS_URL",
                "test_the_audits_decision_to_revert_is_the_evidence",
            ),
            (
                "the audit's decisions exist",
                '    if not path.exists():\n        raise PlanError(\n            f"{path} is missing - the Opus',
                "test_the_decisions_file_is_read_by_change_key_once_each",
            ),
            (
                "the audit decides a write once",
                "        if key in out:",
                "test_the_decisions_file_is_read_by_change_key_once_each",
            ),
            (
                "a basis names a verdict file of the audit",
                "    if not OPUS_VERDICT_FILE.fullmatch(name):",
                "test_a_basis_names_a_verdict_file_of_the_audit_only",
            ),
            (
                "a basis the verdict file holds",
                "    if verdict is None:",
                "test_a_basis_the_verdict_file_does_not_hold_is_refused",
            ),
            (
                "the verdict file holds the basis's verdict",
                '            if verdict["verdict"] != basis["verdict"]:',
                "test_a_basis_the_verdict_file_does_not_hold_is_refused",
            ),
            (
                "the quote check is the verdict's own",
                '            if [c["source"] for c in checked] != [q["source"] for q in verdict["quotes"]]:',
                "test_the_quote_check_must_be_the_verdicts_own",
            ),
        )
    ),
    *(
        Case(f"reversal 3: {label}", REVERSAL, old, new, test, REVERSAL_TESTS)
        for label, old, new, test in (
            (
                "an opus quote is a source the lane checks",
                "    elif kind == OPUS_KIND:",
                "    elif False:",
                "test_the_audits_decision_to_revert_is_the_evidence",
            ),
            (
                "the change key is part of the write",
                "    audited = (judged.change_key, judged.site_id, judged.column)",
                '    audited = (entry["change_key"], judged.site_id, judged.column)',
                "test_a_decision_on_another_write_of_the_same_cell_refuses",
            ),
            (
                "a keep verdict decides a revert",
                '            if basis["verdict"] == OPUS_KEEP or not basis["counted"]:',
                '            if not basis["counted"]:',
                "test_a_quote_the_deciding_verdicts_do_not_carry_refuses",
            ),
            (
                "a verdict that does not count carries quotes",
                '            if basis["verdict"] == OPUS_KEEP or not basis["counted"]:',
                '            if basis["verdict"] == OPUS_KEEP:',
                "test_a_verdict_that_does_not_count_carries_no_quote",
            ),
            (
                "a quote the audit's check did not find",
                '                if c["outcome"] == OPUS_FOUND',
                "                if True",
                "test_a_quote_the_audits_check_did_not_find_is_none",
            ),
            (
                "a list that quotes the audit is found",
                '    return any(q.source.partition(":")[0] == OPUS_KIND for r in reasons for q in r.quotes)',
                "    return False",
                "test_only_a_list_that_cites_the_opus_audit_needs_it",
            ),
            (
                "a quote is checked against the audit",
                "        problem = quote_problem(quote, reason, cell, pages, gold, rereview, opus)",
                "        problem = quote_problem(quote, reason, cell, pages, gold, rereview)",
                "test_the_audits_decision_to_revert_is_the_evidence",
            ),
            (
                "the plan passes the audit on",
                "            rereview=rereview,\n            opus=opus,\n        )",
                "            rereview=rereview,\n        )",
                "test_a_start_the_audit_reverts_and_its_label_go_back_together",
            ),
            (
                "--write reads the audit",
                "            opus = load_opus(OPUS_AUDIT) if cites_the_opus_audit(reasons) else NO_OPUS",
                "            opus = NO_OPUS",
                "test_write_plans_an_opus_quoted_list_from_the_audit_files",
            ),
            (
                "--write plans on the audit",
                "                built_at=_now(),\n                opus=opus,",
                "                built_at=_now(),",
                "test_write_plans_an_opus_quoted_list_from_the_audit_files",
            ),
        )
    ),
    # ------------------------------------------------------------------- the lane (lane.py)
    *(
        Case(f"reversal 3: {label}", LANE, old, new, test, REVERSAL_TESTS)
        for label, old, new, test in (
            (
                "the lane writes country",
                '    Column("period_name", "character varying", max_chars=100),\n'
                '    Column("country", "character varying", max_chars=100),\n)',
                '    Column("period_name", "character varying", max_chars=100),\n)',
                "test_the_lane_writes_every_column_the_audit_reverts_and_the_labels",
            ),
            (
                "the lane is a reversal list",
                "REVERSAL_LISTS[REVERSAL_3.name] = REVERSAL_3_JOURNAL_IDS",
                "pass",
                "test_the_lane_writes_every_column_the_audit_reverts_and_the_labels",
            ),
            (
                "the lane is registered",
                "LANES[REVERSAL_3.name] = REVERSAL_3",
                "pass",
                "test_the_lane_writes_every_column_the_audit_reverts_and_the_labels",
            ),
            (
                "the lane has its read-back",
                "LANE_READBACKS[REVERSAL_3.name] = REVERSAL_3_READBACK",
                "pass",
                "test_the_lane_reads_back_its_residual_the_period_pair_and_the_card_country",
            ),
            (
                "the lane reads back the period pair",
                "        (\n            _PERIOD_MISMATCH.metric,\n"
                "            f\"FROM unified_sites WHERE source_id = 'ancient_nerds' AND "
                '{_PERIOD_MISMATCH.predicate}",\n        ),\n        (\n'
                '            "card_stats rows whose civilization differs from the site country",',
                '        (\n            "card_stats rows whose civilization differs from the site country",',
                "test_the_lane_reads_back_its_residual_the_period_pair_and_the_card_country",
            ),
            (
                "the lane reads back the card country",
                '        (\n            "card_stats rows whose civilization differs from the site country",\n'
                '            "FROM card_stats cs JOIN unified_sites u ON u.id = cs.site_id "\n'
                "            \"WHERE u.source_id = 'ancient_nerds' AND cs.civilization IS DISTINCT FROM "
                'u.country",\n        ),\n    ],\n)\nREVERSAL_LISTS[REVERSAL_3.name]',
                "    ],\n)\nREVERSAL_LISTS[REVERSAL_3.name]",
                "test_the_lane_reads_back_its_residual_the_period_pair_and_the_card_country",
            ),
        )
    ),
    # ------------------------------------------------------ the list's builder (reversal_opus.py)
    *(
        guard(f"reversal 3 list: {label}", REVERSAL_OPUS, needle, test, REVERSAL_OPUS_TESTS)
        for label, needle, test in (
            (
                "only a phase-3 change key is sent",
                "        if not CHANGE_KEY.fullmatch(key):",
                "test_a_change_key_that_is_not_a_phase_3_key_is_never_sent",
            ),
            (
                "no start reads no label",
                "    if not sites:\n        return []",
                "test_no_start_that_changes_bucket_reads_no_label",
            ),
            (
                "a change key is one journal row",
                "    if len(found) != 1:",
                "test_a_change_key_that_is_not_exactly_one_journal_row_is_refused",
            ),
            (
                "the journal row is the write the input names",
                "    if wrote != named:",
                "test_a_journal_row_that_is_not_the_write_the_audit_judged_is_refused",
            ),
            (
                "two label rows citing one start",
                "    if len(found) > 1:",
                "test_two_label_rows_citing_one_start_are_refused",
            ),
            (
                "a start within its bucket takes no label",
                "        if not changes_bucket(r):\n            continue",
                "test_a_start_within_its_bucket_takes_no_label",
            ),
            (
                "a journal row named twice",
                "    if len(set(ids)) != len(ids):",
                "test_a_journal_row_named_twice_is_refused",
            ),
        )
    ),
    *(
        Case(f"reversal 3 list: {label}", REVERSAL_OPUS, old, new, test, REVERSAL_OPUS_TESTS)
        for label, old, new, test in (
            (
                "the write is not unified_sites",
                '    named = ("unified_sites", r["column"], r["site_id"], r["old_value"], r["new_value"])',
                '    named = (row["table_name"], r["column"], r["site_id"], r["old_value"], r["new_value"])',
                "test_a_journal_row_that_is_not_the_write_the_audit_judged_is_refused",
            ),
            (
                "a start that keeps its bucket changes it",
                '    return r["column"] == "period_start" and _bucket(r["old_value"]) != _bucket(r["new_value"])',
                '    return r["column"] == "period_start" and _bucket(r["old_value"]) == _bucket(r["new_value"])',
                "test_a_start_that_changes_bucket_takes_the_label_the_period_name_lane_derived",
            ),
            (
                "the label cites any start",
                '        if e.get("source") == cites',
                '        if str(e.get("source")).startswith("remediation_change_log:")',
                "test_only_the_label_row_that_cites_the_start_s_own_write_is_taken",
            ),
            (
                "the label is any site's",
                '        if row["row_pk"] == r["site_id"]',
                "        if True",
                "test_a_label_row_of_another_site_is_never_taken",
            ),
            (
                "an unlabelled start is not reported",
                '            unlabelled.append(r["name"])',
                "            pass",
                "test_only_the_label_row_that_cites_the_start_s_own_write_is_taken",
            ),
            (
                "the reasons are not sorted by journal row",
                '            "reversals": sorted(entries, key=lambda e: e["journal_id"]),',
                '            "reversals": entries,',
                "test_every_audit_row_is_undone_by_its_journal_row_on_its_deciding_quotes",
            ),
            (
                "labels are read for every row",
                '        labels = read_labels(reader, [r["site_id"] for r in bucket_changes(rows)])',
                '        labels = read_labels(reader, [r["site_id"] for r in rows])',
                "test_write_builds_the_reasons_and_the_list_from_the_input",
            ),
            (
                "the input's digest is not recorded",
                "        sha = hashlib.sha256(data).hexdigest()",
                '        sha = "0" * 64',
                "test_write_builds_the_reasons_and_the_list_from_the_input",
            ),
            (
                "the list module is not written",
                "    args.module.write_text(render_list_module(built.ids, sha), "
                'encoding="utf-8", newline="\\n")',
                "    pass",
                "test_write_builds_the_reasons_and_the_list_from_the_input",
            ),
        )
    ),
]
CASES += REVERSAL_3_CASES


# ------------------------------------------------------------- the wrong-both lane (2026-09-25)
#: The correction lane of RULES.md rule 5 (`wrong_both.py`) and its registration in `lane.py`. A
#: block of its own after journal-reversal-3's; every label starts with "wrong-both" -
#: `mutation_sweep.py wrong-both` runs exactly these.
WRONG_BOTH = MECHANICAL / "wrong_both.py"
WRONG_BOTH_TESTS = "tests/remediation/test_mechanical_wrong_both.py"
_YEAR_IN = "test_a_year_with_its_era_states_it"
_YEAR_OUT = "test_a_year_without_its_era_or_in_another_does_not"
_TYPE_IN = "test_a_term_the_normalizer_resolves_to_the_type_states_it"
_COUNTRY_OUT = "test_a_country_outside_the_convention_is_named"
_WRITTEN = "test_a_row_whose_judges_agree_and_whose_quote_states_the_value_is_written"
WRONG_BOTH_CASES: list[Case] = [
    *(
        guard(f"wrong-both: {label}", WRONG_BOTH, needle, test, WRONG_BOTH_TESTS)
        for label, needle, test in (
            (
                "the verdict file holds the basis's verdict",
                '    if verdict["verdict"] != basis["verdict"]:',
                "test_a_basis_whose_verdict_file_holds_another_verdict_is_refused",
            ),
            (
                "the quote check is the verdict's own",
                '    if [c["source"] for c in checked] != [q["source"] for q in verdict["quotes"]]:',
                "test_a_quote_check_that_is_not_the_verdicts_own_is_refused",
            ),
            (
                "the decisions exist",
                '    if not path.exists():\n        raise PlanError(f"{path} is missing',
                "test_missing_decisions_are_refused",
            ),
            (
                "a decision once",
                "        if key in seen:",
                "test_a_decision_named_twice_is_refused",
            ),
            (
                "a candidate carries a wrong-both",
                "        if not any(j.verdict == WRONG_BOTH_VERDICT for j in judges):",
                "test_every_row_with_a_wrong_both_on_its_route_is_a_candidate_with_its_judges",
            ),
            (
                "the year's era",
                '        if (match["bc"] is not None) == (year < 0):',
                _YEAR_IN,
            ),
            (
                "AD before the year",
                "    if year > 0:\n        for match in _PREFIX.finditer(text):",
                _YEAR_IN,
            ),
            (
                "the year after AD is the year",
                '            if int(match["n"].replace(",", "")) == year:',
                _YEAR_IN,
            ),
            (
                "a quote from the row's evidence file is about the site",
                "    if not Q.is_url(source):\n        return EVIDENCE_FILE",
                _WRITTEN,
            ),
            (
                "a page that cannot be read refuses",
                "    if read.failure:\n        raise PlanError(",
                "test_a_page_the_audit_found_the_quote_on_must_still_hold_it",
            ),
            (
                "a page without the name near the quote",
                "            if word is None:\n                return None",
                "test_a_page_quote_that_stands_far_from_the_site_s_name_is_no_evidence",
            ),
            (
                "a country spelling the project carries",
                "    if not _is_canonical(value, dict(codes), normalize):",
                _COUNTRY_OUT,
            ),
            ("a country with an ISO code", "    if iso is None:", _COUNTRY_OUT),
            (
                "the United Kingdom by its parts",
                '    if iso == "GB" and value not in UK_PARTS.allowed_new_values:',
                _COUNTRY_OUT,
            ),
            (
                "an uncounted judge gives no evidence",
                "        if not judge.counted:\n            continue",
                "test_a_quote_of_a_judge_that_does_not_count_is_no_evidence",
            ),
            (
                "a quote the check did not find",
                "            if outcome != Q.FOUND:",
                "test_a_quote_the_check_did_not_find_is_no_evidence",
            ),
            (
                "a quote that states nothing",
                "            if stated is None:",
                "test_no_quote_that_states_the_value_lists_the_row",
            ),
            (
                "a quote not about the site",
                "            if about is None:",
                "test_a_page_quote_that_stands_far_from_the_site_s_name_is_no_evidence",
            ),
            (
                "why no quote carries it",
                "    if not stating:",
                "test_no_quote_that_states_the_value_lists_the_row",
            ),
            (
                "a kept row is listed",
                "    if c.decision != REVERT:",
                "test_a_row_the_audit_kept_is_listed",
            ),
            (
                "a curated site",
                '    if site is None or site["source_id"] != CURATED_SOURCE:',
                "test_a_site_that_is_not_curated_is_listed",
            ),
            (
                "the journal ends at the live value",
                "    if broken is not None:\n        return refuse(*broken)",
                "test_a_journal_that_does_not_end_at_the_live_value_is_listed",
            ),
            (
                "the judges name one value",
                "    if len(named) != 1:",
                "test_judges_that_name_two_values_are_listed",
            ),
            (
                "not the old value",
                "    if value == c.old_value:",
                "test_a_proposal_of_the_old_or_the_written_value_is_listed",
            ),
            (
                "not the reverted value",
                "    if value == c.written_value:",
                "test_a_proposal_of_the_old_or_the_written_value_is_listed",
            ),
            (
                "a canonical site type",
                "        if value not in CANONICAL_TYPES:",
                "test_a_site_type_that_is_not_a_canonical_fixed_point_is_listed",
            ),
            (
                "the bucket rules agree",
                "        if frontend(year) != bucket:",
                "test_the_bucket_rules_must_agree",
            ),
            (
                "a start in another bucket takes its label",
                "        if live_label != bucket:",
                "test_a_start_that_changes_bucket_writes_its_label_with_it",
            ),
            (
                "a label to condition on",
                "            if live_label is None:",
                "test_a_label_the_row_holds_none_of_is_listed",
            ),
            (
                "the label's journal ends at it",
                "            if label_broken is not None:",
                "test_a_label_whose_journal_does_not_end_at_it_is_listed",
            ),
            (
                "the country convention lists the row",
                "        if problem is not None:",
                "test_a_country_row_outside_the_convention_is_listed",
            ),
            (
                "no evidence lists the row",
                "    if evidence is None:",
                "test_no_quote_that_states_the_value_lists_the_row",
            ),
            (
                "a correction without a label",
                "    if label is None:\n        return (written,)",
                _WRITTEN,
            ),
            (
                "list and write are two runs",
                "    if args.list and args.write:",
                "test_list_and_write_in_one_run_are_refused",
            ),
            (
                "no flag reads nothing",
                "    if not (args.list or args.write):",
                "test_no_flag_reads_nothing",
            ),
            (
                "the plan follows the lane's list",
                "            if rows != listed_rows():",
                "test_write_refuses_a_plan_that_is_not_the_lane_s_list",
            ),
            (
                "--list writes the list",
                "        if args.list:",
                "test_list_writes_the_journal_rows_the_corrections_follow",
            ),
        )
    ),
    *(
        Case(f"wrong-both: {label}", WRONG_BOTH, old, new, test, WRONG_BOTH_TESTS)
        for label, old, new, test in (
            (
                "a year in the other era states nothing",
                '        if (match["bc"] is not None) == (year < 0):',
                "        if True:",
                _YEAR_OUT,
            ),
            (
                "another year after AD states nothing",
                '            if int(match["n"].replace(",", "")) == year:',
                "            if True:",
                _YEAR_OUT,
            ),
            (
                "the judge counts as its basis says",
                '        counted=bool(basis["counted"]),',
                "        counted=True,",
                "test_a_basis_that_did_not_count_is_read_as_one",
            ),
            (
                "a term of several words",
                "min(len(words), i + MAX_TERM_WORDS) + 1",
                "min(len(words), i + 1) + 1",
                _TYPE_IN,
            ),
            (
                "a slash joins a word",
                r'_WORD = re.compile(r"[^\W\d_]+(?:/[^\W\d_]+)*")',
                r'_WORD = re.compile(r"[^\W\d_]+")',
                _TYPE_IN,
            ),
            (
                "the normalizer resolves the term",
                "            if normalize_site_type(run) == value:",
                "            if run.lower() == value.lower():",
                _TYPE_IN,
            ),
            (
                "the number is the year's",
                '        if match is None or int(match["n"].replace(",", "")) != abs(year):',
                "        if match is None:",
                _YEAR_IN,
            ),
            (
                "a range reads on to its era",
                r'_RANGE = r"(?:\s?[–—\-/]\s?\d[\d,]*|\s(?:to|and)\s\d[\d,]*)*"',
                '_RANGE = r""',
                _YEAR_IN,
            ),
            (
                "the era stands whole",
                r'r"\s?(?:(?P<bc>" + _BC + r")|(?P<ad>" + _AD + r"))(?![^\W\d_])"',
                r'r"\s?(?:(?P<bc>" + _BC + r")|(?P<ad>" + _AD + r"))"',
                _YEAR_OUT,
            ),
            (
                "a number starts whole",
                r'_DIGIT = re.compile(r"(?<![\d.,])\d")',
                r'_DIGIT = re.compile(r"\d")',
                _YEAR_OUT,
            ),
            (
                "a number with thousands commas",
                r'_NUMBER = r"(?P<n>\d{1,3}(?:,\d{3})+|\d+)"',
                r'_NUMBER = r"(?P<n>\d+)"',
                _YEAR_IN,
            ),
            (
                "AD stands whole before the year",
                r'_PREFIX = re.compile(r"(?<![^\W\d_])(?:A\.\s?D\.|AD)\s?" + _NUMBER + r"(?![^\W_]|[.,]\d)")',
                r'_PREFIX = re.compile(r"(?:A\.\s?D\.|AD)\s?" + _NUMBER + r"(?![^\W_]|[.,]\d)")',
                _YEAR_OUT,
            ),
            (
                "a longer country name is not the country",
                '        text = text.replace(longer, " " * len(longer))',
                "        pass",
                "test_a_country_is_stated_by_its_name_standing_whole",
            ),
            (
                "a country name stands whole",
                r'match = re.search(r"(?<![^\W_])" + re.escape(value) + r"(?![^\W_])", text)',
                "match = re.search(re.escape(value), text)",
                "test_a_country_is_stated_by_its_name_standing_whole",
            ),
            (
                "another column is refused",
                '    raise PlanError(f"{column!r} is not a column a wrong-both correction writes")',
                "    return None",
                "test_a_column_the_lane_does_not_correct_is_refused",
            ),
            (
                "a page that no longer holds the quote refuses",
                "    raise PlanError(f\"{source} no longer holds {text!r}, which the audit's check "
                'found there")',
                "    return None",
                "test_a_page_the_audit_found_the_quote_on_must_still_hold_it",
            ),
            (
                "only a counted judge names a value",
                "        if judge.counted and judge.right_value:",
                "        if judge.right_value:",
                "test_only_a_counted_judge_s_value_counts",
            ),
            (
                "the last write is a journal row",
                "        last is None\n        or last.run_stamp",
                "        False\n        or last.run_stamp",
                "test_a_cell_the_journal_holds_nothing_for_is_listed",
            ),
            (
                "the last write is journal-reversal-3's",
                "        or last.run_stamp != REVERSAL_3.run_stamp\n",
                "",
                "test_a_cell_journal_reversal_3_did_not_restore_from_the_judged_write_is_listed",
            ),
            (
                "journal-reversal-3 restored the judged write",
                "        or (last.old_value, last.new_value) != (c.written_value, c.old_value)\n",
                "",
                "test_a_cell_journal_reversal_3_did_not_restore_from_the_judged_write_is_listed",
            ),
            (
                "an integer year as the database prints it",
                "            year = typed_value(LANE.cell(PERIOD_START), value)",
                "            year = int(float(value))",
                "test_a_period_start_that_is_not_an_integer_year_is_listed",
            ),
            (
                "the corrections are counted apart from the labels",
                '            "corrections": sum(v.rule == RULE for v in changes),',
                '            "corrections": len(changes),',
                "test_the_plan_writes_the_corrections_and_lists_the_rest",
            ),
            (
                "the list is the corrections' rows",
                "    return tuple(sorted(int(str(v.journal_id)) for v in plan.changes if v.rule == "
                "RULE))",
                "    return tuple(sorted(int(str(v.journal_id)) for v in plan.changes))",
                "test_the_plan_writes_the_corrections_and_lists_the_rest",
            ),
        )
    ),
    *(
        Case(f"wrong-both: {label}", LANE, old, new, test, WRONG_BOTH_TESTS)
        for label, old, new, test in (
            (
                "the lane is registered",
                "LANES[WRONG_BOTH.name] = WRONG_BOTH\n",
                "",
                "test_the_lane_owns_four_cells_and_reverses_no_journal_row",
            ),
            (
                "the lane reads back",
                "LANE_READBACKS[WRONG_BOTH.name] = WRONG_BOTH_READBACK\n",
                "",
                "test_the_lane_owns_four_cells_and_reverses_no_journal_row",
            ),
            (
                "the lane owns the canonical types",
                '        "site_type", "character varying", max_chars=100, '
                "allowed_new_values=tuple(CANONICAL_TYPES)\n",
                '        "site_type", "character varying", max_chars=100\n',
                "test_the_lane_owns_four_cells_and_reverses_no_journal_row",
            ),
            (
                "the lane owns the bucket labels",
                "        allowed_new_values=tuple(label for label, _lo, _hi in PERIOD_BUCKETS),\n"
                "    ),\n"
                '    Column("country", "character varying", max_chars=100),\n)\n'
                "_WRONG_BOTH_RESIDUAL",
                "    ),\n"
                '    Column("country", "character varying", max_chars=100),\n)\n'
                "_WRONG_BOTH_RESIDUAL",
                "test_the_lane_owns_four_cells_and_reverses_no_journal_row",
            ),
            (
                "the residual is the lane's list",
                "    reversal_residual(WRONG_BOTH_JOURNAL_IDS, _WRONG_BOTH_CELLS).predicate,",
                "    reversal_residual(REVERSAL_3_JOURNAL_IDS, _WRONG_BOTH_CELLS).predicate,",
                "test_the_residual_is_the_restored_values_the_list_names",
            ),
            (
                "the lane reads back its list",
                "        *reversal_metrics(WRONG_BOTH, WRONG_BOTH_JOURNAL_IDS, "
                "_WRONG_BOTH_RESIDUAL),\n",
                "",
                "test_the_residual_is_the_restored_values_the_list_names",
            ),
            (
                "the lane reads back the period pair",
                "        (_PERIOD_MISMATCH.metric, _CURATED_ROWS + _PERIOD_MISMATCH.predicate),\n",
                "",
                "test_the_residual_is_the_restored_values_the_list_names",
            ),
        )
    ),
]
CASES += WRONG_BOTH_CASES

# ------------------------------------------ the card_stats basis next to Phase 5 (2026-09-25)
#: Phase 5 journals `card_stats.card_description` (`phase4/write4.py`); the basis pointer reads
#: the twelve columns only, so a card text never makes a later wave refuse to plan - and a write
#: to one of the twelve that no wave made still does, whoever made it.
_BASIS_ROWS = (
    '    cards = [j for j in journal if j["table_name"] == "card_stats" and j["column_name"] in '
    "COLUMNS]"
)
CARD_STATS_P5_CASES: list[Case] = [
    Case(f"card_stats: {label}", CARD_STATS, _BASIS_ROWS, new, test, CARD_TESTS)
    for label, new, test in (
        (
            "a Phase-5 card text names no basis",
            '    cards = [j for j in journal if j["table_name"] == "card_stats"]',
            "test_a_phase_5_card_text_is_no_basis_of_the_stats",
        ),
        (
            "the next wave plans after Phase 5",
            '    cards = [j for j in journal if j["table_name"] == "card_stats"]',
            "test_the_next_wave_plans_after_phase_5_wrote_card_texts",
        ),
        (
            "the twelve columns name the basis",
            '    cards = [j for j in journal if j["table_name"] == "card_stats" and j["column_name"] '
            "not in COLUMNS]",
            "test_the_write_and_the_undo_name_their_own_sides",
        ),
        (
            "a stats cell of Phase 5 still refuses",
            '    cards = [j for j in journal if j["table_name"] == "card_stats" and not '
            'str(j["run_stamp"]).startswith("phase5:")]',
            "test_a_stats_cell_written_by_phase_5_still_refuses",
        ),
    )
]
CASES += CARD_STATS_P5_CASES

# ------------------------------------------- T1 for a thumbnail on an excluded row (2026-09-25)
#: `hero_repair/thumbnail.py`: the thumbnail that names the local file of its own site's excluded
#: row gets the served image's file, or none (Dedan). Labels start with "img" like every image case.
THUMB = REPO / "scripts/remediation/hero_repair/thumbnail.py"
DECIDE = REPO / "scripts/remediation/gallery_audit/decide.py"
THUMB_TESTS = "tests/remediation/test_hero_thumbnail.py"
THUMBNAIL_CASES: list[Case] = [
    *(
        guard(f"img thumbnail: {label}", THUMB, needle, test, THUMB_TESTS)
        for label, needle, test in (
            (
                "an image row of no site of the read",
                '        if str(row["site_id"]) not in by_site:',
                "test_an_image_row_of_a_site_the_read_did_not_return_is_refused",
            ),
            (
                "only curated sites",
                '        if site["source_id"] != CURATED_SOURCE:',
                "test_a_site_outside_the_curated_source_is_refused",
            ),
            (
                "a thumbnail on no excluded row is listed",
                "        if not excluded:",
                "test_a_thumbnail_that_names_a_live_row_is_not_this_lane_s",
            ),
            (
                "another shard's file is not the site's",
                "        if not excluded:",
                "test_a_file_of_another_shard_is_not_the_site_s",
            ),
            (
                "a file a live row shares is still served",
                "        if len(excluded) != len(named):",
                "test_a_file_an_excluded_and_a_live_row_share_is_still_served",
            ),
            (
                "the directory names the date",
                "    if match is None:",
                "test_the_stamp_is_the_output_directory_s_date",
            ),
            (
                "an empty plan writes nothing",
                "    if not changes:",
                "test_a_read_that_plans_nothing_writes_nothing",
            ),
        )
    ),
    *(
        Case(f"img thumbnail: {label}", path, old, new, test, THUMB_TESTS)
        for label, path, old, new, test in (
            (
                "the shard is the site's short id",
                THUMB,
                '    return f"/data/images/wiki/{site_id_short(site_id)}/{filename}"',
                '    return f"/data/images/wiki/{site_id[:8]}/{filename}"',
                "test_the_shard_is_the_site_s_short_id",
            ),
            (
                "the served image's file, or none",
                THUMB,
                '        new = None if served is None else local_path(site_id, str(served["filename"]))',
                "        new = None",
                "test_a_site_that_serves_a_live_image_gets_that_image_s_file",
            ),
            (
                "the exclusion's journal rows are evidence",
                THUMB,
                '                for entry in history.get(str(row["id"]), ())',
                "                for entry in ()",
                "test_a_site_that_serves_no_image_has_no_thumbnail",
            ),
            (
                "T1 names what a site without an image gets",
                DECIDE,
                "<served filename>', or NULL when the site serves no image (hero_repair",
                "<served filename>' (hero_repair",
                "test_the_rule_table_says_what_a_site_without_an_image_gets",
            ),
        )
    ),
]
CASES += THUMBNAIL_CASES

# ----------------------------------------------- Phase 6 follow-through (2026-09-25)
#: The match-key lane (`name_key/plan.py`) and the chunk writer's two key columns, the static
#: export's preflight, Lyra's semantic search without retired sites and Lyra's alias key in SQL.
NAME_KEY = REPO / "scripts/remediation/name_key/plan.py"
NAME_KEY_TESTS = "tests/remediation/test_name_key_lane.py"
LYRA_TOOLS = REPO / "api/services/lyra_tools.py"
SITE_IDENTIFIER = REPO / "pipeline/lyra/site_identifier.py"
PREFLIGHT_TESTS = "tests/pipeline/test_static_export_preflight.py"
VECTOR_TESTS = "tests/api/test_lyra_vector_search_scope.py"
ALIAS_TESTS = "tests/pipeline/test_wikidata_alias_key.py"
PHASE6_CASES: list[Case] = [
    *(
        guard(f"name key: {label}", path, needle, test, testfile)
        for label, path, needle, test, testfile in (
            (
                "the name row guard is rendered",
                CHUNK,
                '    if any(c.table == "unified_site_names" for c in rows):',
                "test_the_name_row_guard_is_rendered_in_both_directions",
                NAME_KEY_TESTS,
            ),
            (
                "a key is never cleared",
                CHUNK,
                '    if change.column == "name_normalized" and change.new_value is None:',
                "test_a_key_is_never_cleared",
                NAME_KEY_TESTS,
            ),
            (
                "a key another row holds is listed",
                NAME_KEY,
                '    if row.get("collides_with") is not None:',
                "test_a_key_another_row_of_the_site_already_holds_is_listed_not_planned",
                NAME_KEY_TESTS,
            ),
            (
                "only the writer's source is planned",
                NAME_KEY,
                '    if row["source_id"] != source:',
                "test_a_row_of_another_source_is_listed_not_planned",
                NAME_KEY_TESTS,
            ),
            (
                "a row already keyed is a bad read",
                NAME_KEY,
                "    if key == stored:",
                "test_a_read_the_plan_cannot_trust_is_refused",
                NAME_KEY_TESTS,
            ),
            (
                "a key comes from Postgres",
                NAME_KEY,
                "    if not isinstance(key, str) or not key:",
                "test_a_read_the_plan_cannot_trust_is_refused",
                NAME_KEY_TESTS,
            ),
            (
                "an empty plan writes nothing",
                NAME_KEY,
                "    if not changes:",
                "test_nothing_divergent_plans_nothing_and_writes_nothing",
                NAME_KEY_TESTS,
            ),
            (
                "the directory names the date",
                NAME_KEY,
                "    if match is None:",
                "test_the_lane_is_stamped_with_its_directory_s_date",
                NAME_KEY_TESTS,
            ),
            (
                "the export refuses root",
                EXPORTER,
                '    if hasattr(os, "geteuid") and os.geteuid() == 0:',
                "test_the_export_refuses_to_run_as_root",
                PREFLIGHT_TESTS,
            ),
            (
                "the export names an unwritable path",
                EXPORTER,
                "        if not _writable(probe):",
                "test_every_unwritable_target_is_named_before_anything_is_written",
                PREFLIGHT_TESTS,
            ),
            (
                "Lyra's site search reads the scope",
                LYRA_TOOLS,
                '    if collection == "sites":',
                "test_a_retired_site_is_dropped_before_the_rerank",
                VECTOR_TESTS,
            ),
        )
    ),
    *(
        Case(f"name key: {label}", path, old, new, test, testfile)
        for label, path, old, new, test, testfile in (
            (
                "the premise is the write's only",
                CHUNK,
                "    if not rollback:",
                "    if True:",
                "test_the_key_premise_is_postgres_s_own_key_of_the_row_name_on_the_write_only",
                NAME_KEY_TESTS,
            ),
            (
                "the premise is Postgres's key",
                CHUNK,
                '                    .replace("{derived}", site_key_sql(f"{alias}.name"))',
                '                    .replace("{derived}", "p.old_value")',
                "test_the_key_premise_is_postgres_s_own_key_of_the_row_name_on_the_write_only",
                NAME_KEY_TESTS,
            ),
            (
                "a name row is keyed by its integer id",
                CHUNK,
                'KEY_TYPES = {"wiki_images": "integer", "unified_sites": "uuid", '
                '"unified_site_names": "integer"}',
                'KEY_TYPES = {"wiki_images": "integer", "unified_sites": "uuid", '
                '"unified_site_names": "uuid"}',
                "test_a_name_row_is_keyed_by_its_integer_id",
                NAME_KEY_TESTS,
            ),
            (
                "the export runs its preflight",
                EXPORTER,
                "        preflight(export_targets(self.output_dir, sites_only=sites_only, "
                "library=library))",
                "        pass",
                "test_every_unwritable_target_is_named_before_anything_is_written",
                PREFLIGHT_TESTS,
            ),
            (
                "the hubs refresh runs its preflight",
                EXPORTER,
                "    preflight([path])",
                "    pass",
                "test_the_hubs_only_refresh_is_checked_too",
                PREFLIGHT_TESTS,
            ),
            (
                "Lyra's site search drops the retired",
                LYRA_TOOLS,
                "    return [p for p in points if str(p.id) not in retired]",
                "    return points",
                "test_a_retired_site_is_dropped_before_the_rerank",
                VECTOR_TESTS,
            ),
            (
                "an alias is not the site's own name",
                SITE_IDENTIFIER,
                "    f\"WHERE {site_key_sql(':name')} <> {site_key_sql(':canonical')} \"",
                '    "WHERE TRUE "',
                "test_the_key_is_computed_in_the_insert_from_the_raw_name",
                ALIAS_TESTS,
            ),
        )
    ),
]
CASES += PHASE6_CASES

#: The acceptance draw (`acceptance/draw.py`), sealed with PROTOCOL.md.
DRAW = REPO / "scripts/remediation/acceptance/draw.py"
DRAW_TESTS = "tests/remediation/test_acceptance_draw.py"
ACCEPTANCE_CASES: list[Case] = [
    guard(
        "acceptance: a pool below 60 refuses",
        DRAW,
        "    if len(pool) < SAMPLE_SIZE:",
        "test_a_pool_smaller_than_the_sample_refuses",
        DRAW_TESTS,
    ),
    guard(
        "acceptance: a draw is taken once",
        DRAW,
        "    if out.exists():",
        "test_a_draw_is_taken_once",
        DRAW_TESTS,
    ),
    Case(
        "acceptance: the exclusions are applied",
        DRAW,
        "        excluded.update(removed)",
        "        pass",
        "test_the_draw_is_the_project_s_seeded_draw_over_the_pool",
        DRAW_TESTS,
    ),
    Case(
        "acceptance: a country donor is far away",
        DRAW,
        "        if distance >= COUNTRY_CANARY_MIN_KM:",
        "        if True:",
        "test_a_country_canary_is_another_country_far_away",
        DRAW_TESTS,
    ),
]
CASES += ACCEPTANCE_CASES

#: The fresh draw of PROTOCOL.md section 10 (`acceptance/redraw.py`): draw.py stays sealed, and the
#: next seed and the previous draws' exclusion are this module's. Labels start "acceptance-redraw".
REDRAW = REPO / "scripts/remediation/acceptance/redraw.py"
REDRAW_TESTS = "tests/remediation/test_acceptance_redraw.py"
REDRAW_CASES: list[Case] = [
    *(
        guard(f"acceptance-redraw: {label}", REDRAW, needle, test, REDRAW_TESTS)
        for label, needle, test in (
            (
                "a previous draw has its result",
                '    if not (run / "RESULT.md").is_file():',
                "test_a_previous_draw_without_its_result_refuses",
            ),
            (
                "the previous sample is the pinned one",
                '    if digest != draw["sha256"]["SAMPLE.jsonl"]:',
                "test_a_sample_that_is_not_the_one_its_draw_pins_refuses",
            ),
            (
                "the previous sample holds its draw's sites",
                '    if len(set(ids)) != len(ids) or len(ids) != int(draw["sample_size"]):',
                "test_a_sample_that_is_not_its_draw_s_size_refuses",
            ),
            (
                "a previous draw is named",
                "    if not previous:",
                "test_there_is_no_fresh_draw_without_a_previous_one",
            ),
            (
                "a pool below 60 refuses",
                "    if len(pool) < D.SAMPLE_SIZE:",
                "test_a_pool_smaller_than_the_sample_refuses",
            ),
            ("a draw is taken once", "    if out.exists():", "test_a_fresh_draw_is_taken_once"),
            (
                "the Phase-4 audit samples are required",
                "    if not args.phase4_audit_samples:",
                "test_the_phase4_audit_samples_are_still_required",
            ),
        )
    ),
    *(
        Case(f"acceptance-redraw: {label}", REDRAW, old, new, test, REDRAW_TESTS)
        for label, old, new, test in (
            (
                "the seed is one past the last",
                "    return max(p.seed for p in previous) + 1",
                "    return max(p.seed for p in previous)",
                "test_the_next_seed_is_one_past_the_highest_previous_seed",
            ),
            (
                "the previous draws' sites are excluded",
                "        excluded.update(removed)",
                "        pass",
                "test_only_the_previous_draws_own_sites_are_excluded_and_recorded",
            ),
            (
                "the draw takes the next seed",
                "    drawn = draw_sample(sorted(frame_ids), seed=seed,",
                "    drawn = draw_sample(sorted(frame_ids), seed=D.SEED,",
                "test_the_draw_is_the_project_s_seeded_draw_with_the_next_seed",
            ),
            (
                "the canaries take the seed after the draw's",
                "    canary_rows = D.canaries(values, frame, seed=seed)",
                "    canary_rows = D.canaries(values, frame)",
                "test_the_canaries_are_picked_with_the_seed_after_the_draw_s",
            ),
            (
                "DRAW.json names the fresh draw's script",
                '        "redraw_py_sha256": D.sha256_of(_HERE),\n',
                "",
                "test_a_fresh_draw_writes_the_files_the_judging_reads_and_pins_them",
            ),
        )
    ),
]
CASES += REDRAW_CASES

# -------------------------------------------------- the orphan-citations lane (D1, 2026-09-25)
#: The repair of the acceptance's D1 class (`citations.py`) and its registration in `lane.py`.
#: Every label starts with "orphan-citations" - `mutation_sweep.py orphan-citations` runs these.
CITATIONS = MECHANICAL / "citations.py"
CITATIONS_TESTS = "tests/remediation/test_mechanical_citations.py"
_LANE_TEST = "test_the_lane_writes_one_jsonb_cell_conditioned_on_the_description"
ORPHAN_CITATIONS_CASES: list[Case] = [
    *(
        guard(f"orphan-citations: {label}", CITATIONS, needle, test, CITATIONS_TESTS)
        for label, needle, test in (
            (
                "a site D1 holds on is no candidate",
                "    if failure is None:",
                "test_a_site_d1_holds_on_is_no_candidate",
            ),
            (
                "a marker without an entry lists the site",
                "    if unanswered:",
                "test_a_marker_without_an_entry_is_listed_and_nothing_of_the_site_is_written",
            ),
            (
                "the journal ends at the live value",
                "    if broken is not None:",
                "test_a_journal_that_does_not_end_at_the_live_value_is_listed",
            ),
            (
                "the value is printed as Postgres prints it",
                "    if site.raw_data is None or reprint(raw) != site.raw_data:",
                "test_a_raw_data_the_writer_would_not_print_as_postgres_does_is_listed",
            ),
            (
                "the plan is read against D1",
                "            if after is not None:",
                "test_a_plan_whose_value_would_not_make_d1_hold_is_refused",
            ),
            (
                "--write plans",
                "        if args.write:",
                "test_write_writes_the_lane_s_files_from_the_export_alone",
            ),
            (
                "--export reads production",
                "        if args.export:",
                "test_export_reads_production_into_the_lane_s_export_directory",
            ),
        )
    ),
    *(
        Case(f"orphan-citations: {label}", CITATIONS, old, new, test, CITATIONS_TESTS)
        for label, old, new, test in (
            (
                "unreadable entries are listed",
                "    except ValueError as exc:\n        return listed(NOT_READABLE",
                "    except KeyError as exc:\n        return listed(NOT_READABLE",
                "test_unreadable_citations_are_listed",
            ),
            (
                "the journal is compared as JSON",
                "                canonical(link.new_value),",
                "                link.new_value,",
                "test_the_raw_data_journal_is_compared_as_json",
            ),
            (
                "a text without markers loses the key",
                "if key != CITATIONS_KEY}",
                "if True}",
                "test_entries_of_a_text_without_markers_go_with_their_key_and_nothing_else_moves",
            ),
            (
                "only the uncited entries go",
                'key: [e for e in value if e["n"] in markers] if key',
                "key: [e for e in value] if key",
                "test_uncited_entries_go_and_the_cited_stay_byte_for_byte",
            ),
            (
                "the journal is read in id order",
                'for r in sorted(rows["journal"], key=lambda r: int(r["id"])):',
                'for r in rows["journal"]:',
                "test_the_export_is_parsed_into_sites_and_each_site_s_journal",
            ),
            (
                "the export reads the raw_data journal",
                "l.column_name = 'raw_data'",
                "l.column_name = 'description'",
                "test_the_export_is_one_read_only_snapshot_of_the_curated_rows_and_their_raw_data"
                "_journal",
            ),
            (
                "the write is conditioned on its premise",
                "        premise=site.premise,\n",
                "",
                "test_the_plan_is_one_the_framework_renders_and_reverses",
            ),
        )
    ),
    *(
        Case(f"orphan-citations: {label}", LANE, old, new, test, CITATIONS_TESTS)
        for label, old, new, test in (
            (
                "the lane is registered",
                "LANES[ORPHAN_CITATIONS.name] = ORPHAN_CITATIONS\n",
                "",
                _LANE_TEST,
            ),
            (
                "the lane reads back",
                "LANE_READBACKS[ORPHAN_CITATIONS.name] = ORPHAN_CITATIONS_READBACK\n",
                "",
                _LANE_TEST,
            ),
            (
                "the premise is the description's sha256",
                "    premise_sql=\"encode(sha256(convert_to(coalesce(u.description, ''), 'UTF8')), "
                "'hex')\",\n",
                "    premise_sql=\"md5(coalesce(u.description, ''))\",\n",
                _LANE_TEST,
            ),
            (
                "the residual reads both halves",
                '    f"({CITATIONS_UNCITED} OR {CITATIONS_UNANSWERED})",',
                '    f"({CITATIONS_UNCITED})",',
                "test_the_residual_is_d1_read_with_the_census_marker",
            ),
            (
                "the residual reads the census marker",
                "(\\d+)\\]', 'g')",
                "(\\d)\\]', 'g')",
                "test_the_residual_is_d1_read_with_the_census_marker",
            ),
            (
                "the readback counts added entries",
                '            "journal rows for this run that added a citation entry",\n',
                '            "journal rows for this run that removed a citation entry",\n',
                "test_the_readback_measures_both_halves_and_that_nothing_else_moved",
            ),
        )
    ),
]
CASES += ORPHAN_CITATIONS_CASES

# ---------------------------------------------- the dangling-markers lane (D9 (b), 2026-09-25)
#: The removal of the markers without an entry (`dangling_markers.py`) and its registration in
#: `lane.py`. Every label starts with "dangling-markers" - `mutation_sweep.py dangling-markers`.
DANGLING = MECHANICAL / "dangling_markers.py"
DANGLING_TESTS = "tests/remediation/test_mechanical_dangling_markers.py"
_DANGLING_LANE_TEST = (
    "test_the_lane_writes_the_description_and_raw_data_of_a_site_in_one_transaction"
)
_RULE = "test_a_dangling_marker_goes_with_the_space_before_its_run"
_FAULTS = "test_a_removal_that_is_not_clean_is_named"
DANGLING_MARKERS_CASES: list[Case] = [
    *(
        guard(f"dangling-markers: {label}", DANGLING, needle, test, DANGLING_TESTS)
        for label, needle, test in (
            (
                "a site D1 holds on is no candidate",
                "    if failure is None:",
                "test_a_site_d1_holds_on_is_no_candidate",
            ),
            (
                "the export's premise is its provenance",
                "    if parse_json(site.premise) != parse_json(premise_of(raw)):",
                "test_an_export_whose_premise_is_not_its_provenance_is_refused",
            ),
            (
                "a failure without a dangling marker is listed",
                "    if not dangling:",
                "test_the_orphan_citations_class_is_listed_not_repaired_here",
            ),
            (
                "grouped markers are listed",
                "    if [int(n) for n in _TOKEN.findall(text)] != markers:",
                "test_grouped_markers_are_listed",
            ),
            (
                "no provenance is refused",
                "    if provenance is None:\n        return listed(NO_PROVENANCE",
                "test_a_site_without_the_lane_l_marking_is_refused",
            ),
            (
                "a Phase-4 provenance is refused",
                '    if not isinstance(provenance, dict) or provenance.get("lane") != '
                "TextLane.L.value:",
                "test_a_site_with_live_phase4_provenance_is_refused",
            ),
            (
                "a hash that already differs is listed",
                "    if legacy.desc_sha256 != text_sha256(text):",
                "test_a_provenance_that_already_disagrees_with_the_text_is_listed",
            ),
            (
                "each cell's journal ends at the live value",
                "        if broken is not None:",
                "test_the_description_journal_must_end_at_the_live_text",
            ),
            (
                "the value is printed as Postgres prints it",
                "    if site.raw_data is None or reprint(raw) != site.raw_data:",
                "test_a_raw_data_the_writer_would_not_print_as_postgres_does_is_listed",
            ),
            (
                "an unclean removal is listed",
                "    if faults:",
                "test_a_removal_that_is_not_clean_is_listed",
            ),
            (
                "the kept markers are the old ones",
                "    if marker_sequence(new) != kept:",
                _FAULTS,
            ),
            (
                "nothing but the tokens changes",
                '    if re.sub(r"\\s", "", new) != re.sub(r"\\s", "", tokens_out):',
                _FAULTS,
            ),
            (
                "no spacing fault is added",
                "        if len(pattern.findall(new)) > len(pattern.findall(old)):",
                _FAULTS,
            ),
            (
                "--write plans",
                "        if args.write:",
                "test_write_writes_the_lane_s_files_from_the_export_alone",
            ),
            (
                "--export reads production",
                "        if args.export:",
                "test_export_reads_production_into_the_lane_s_export_directory",
            ),
            (
                "the reversal is written with the plan",
                "            if plan.changes:",
                "test_write_writes_the_lane_s_files_from_the_export_alone",
            ),
        )
    ),
    *(
        Case(f"dangling-markers: {label}", DANGLING, old, new, test, DANGLING_TESTS)
        for label, old, new, test in (
            (
                "unreadable entries are listed",
                "    except ValueError as exc:\n        return listed(NOT_READABLE",
                "    except KeyError as exc:\n        return listed(NOT_READABLE",
                "test_unreadable_citations_are_listed",
            ),
            (
                "an unreadable legacy provenance is listed",
                "    except ValueError as exc:\n        return listed(PROVENANCE_NOT_READABLE",
                "    except KeyError as exc:\n        return listed(PROVENANCE_NOT_READABLE",
                "test_a_provenance_that_does_not_read_is_listed",
            ),
            (
                "the raw_data journal is compared as JSON",
                "                    canonical(link.new_value),",
                "                    link.new_value,",
                "test_the_raw_data_journal_is_compared_as_json_and_must_end_at_the_live_value",
            ),
            (
                "a run keeps its space while it keeps a marker",
                '        return match["space"] + kept if kept else ""',
                "        return kept",
                _RULE,
            ),
            (
                "a run that loses every marker loses its space",
                '        return match["space"] + kept if kept else ""',
                '        return match["space"] + kept',
                _RULE,
            ),
            (
                "only the dangling markers go",
                "            if int(token.group(1)) not in dangling",
                "            if int(token.group(1)) in dangling",
                _RULE,
            ),
            (
                "the hash moves to the new text",
                "        key: {**value, HASH_KEY: text_sha256(description)} if key",
                "        key: {**value} if key",
                "test_a_dangling_marker_is_removed_and_the_hash_moves_in_the_same_site",
            ),
            (
                "an entry left uncited goes",
                "    fixed = repaired(raw, markers)",
                "    fixed = dict(raw)",
                "test_an_entry_the_removal_leaves_uncited_goes_with_the_orphan_citations_rule",
            ),
            (
                "the premise leaves out the hash",
                "provenance.items() if key != HASH_KEY})",
                "provenance.items()})",
                "test_the_premise_is_the_legacy_provenance_without_the_hash_the_lane_moves",
            ),
            (
                "the plan is read against D1",
                '(("D1", d1(after)), ("D4", d4(after)))',
                '(("D1", None), ("D4", d4(after)))',
                "test_a_plan_on_which_d1_would_still_fail_is_refused",
            ),
            (
                "the plan is read against D4",
                '(("D1", d1(after)), ("D4", d4(after)))',
                '(("D1", d1(after)), ("D4", None))',
                "test_a_plan_on_which_d4_would_fail_is_refused",
            ),
            (
                "the journal is read in id order",
                'for r in sorted(rows["journal"], key=lambda r: int(r["id"])):',
                'for r in rows["journal"]:',
                "test_the_export_is_parsed_into_sites_and_each_cell_s_journal_in_id_order",
            ),
            (
                "the export reads both journals",
                "l.column_name IN ('description', 'raw_data')",
                "l.column_name IN ('raw_data')",
                "test_the_export_is_one_read_only_snapshot_of_the_rows_and_both_journals",
            ),
            (
                "the write is conditioned on its premise",
                '        "premise": site.premise,\n',
                "",
                "test_the_plan_is_one_the_framework_renders_and_reverses",
            ),
        )
    ),
    *(
        Case(f"dangling-markers: {label}", LANE, old, new, test, DANGLING_TESTS)
        for label, old, new, test in (
            (
                "the lane is registered",
                "LANES[DANGLING_MARKERS.name] = DANGLING_MARKERS\n",
                "",
                _DANGLING_LANE_TEST,
            ),
            (
                "the lane reads back",
                "LANE_READBACKS[DANGLING_MARKERS.name] = DANGLING_MARKERS_READBACK\n",
                "",
                _DANGLING_LANE_TEST,
            ),
            (
                "the lane writes both cells",
                '    cells=(Column("description", "text"), Column("raw_data", "jsonb")),',
                '    cells=(Column("raw_data", "jsonb"),),',
                _DANGLING_LANE_TEST,
            ),
            (
                "the premise is the provenance less its hash",
                "\"coalesce((u.raw_data -> '_description_provenance') - 'desc_sha256', "
                "'null'::jsonb)::text\"",
                "\"coalesce(u.raw_data -> '_description_provenance', 'null'::jsonb)::text\"",
                "test_the_premise_is_the_legacy_provenance_without_the_hash_the_lane_moves",
            ),
            (
                "the raw_data casts sit behind a CASE",
                "    return _DANGLING_ROWS + f\"CASE WHEN l.column_name = 'raw_data' THEN "
                '{predicate} ELSE false END"',
                '    return _DANGLING_ROWS + f"{predicate}"',
                "test_every_raw_data_cast_of_the_readback_skips_the_description_rows",
            ),
            (
                "the readback names the provenance lane",
                '            "journal rows for this run whose provenance is not lane L",\n',
                '            "journal rows for this run whose provenance is not lane W",\n',
                "test_the_residual_is_d1_and_the_readback_measures_d4_and_what_the_journal_may_hold",
            ),
            (
                "the D4 predicate is shared",
                '        _D4_FAILS,\n        (\n            "journal rows for this run that changed',
                '        (\n            "journal rows for this run that changed',
                "test_the_d4_predicate_is_shared_with_the_orphan_citations_readback",
            ),
        )
    ),
]
CASES += DANGLING_MARKERS_CASES


#: The fixes of the 2026-09-25 code audit (`output/remediation/CODE_AUDIT_2026-09-25.md`) in the
#: mechanical lanes and the shared transport. Every label starts with "audit-fix:", so the list runs
#: on its own: `mutation_sweep.py audit-fix:`.
AUDIT_FIX_CASES: list[Case] = [
    Case(
        "audit-fix: M2 send delivers LF as LF",
        PROD_WRITE,
        '            input=sql.encode("utf-8"),',
        '            input=sql.replace("\\n", "\\r\\n").encode("utf-8"),',
        "test_send_delivers_a_newline_as_lf_on_every_platform",
        PROD_TESTS,
    ),
    Case(
        "audit-fix: M7 AD-then-year has no right boundary",
        MECHANICAL / "wrong_both.py",
        r'_NUMBER + r"(?![^\W_]|[.,]\d)")',
        "_NUMBER)",
        "test_a_year_without_its_era_or_in_another_does_not",
        "tests/remediation/test_mechanical_wrong_both.py",
    ),
    Case(
        "audit-fix: M8 a found loser keeps its last pair",
        SCOPE,
        "    for dup in found:\n        own = by_loser.get(dup.loser)\n",
        "    for dup in found:\n        own = None  # mutant\n",
        "test_a_loser_found_with_two_survivors_is_refused_in_any_pair_order",
        SCOPE_TESTS,
    ),
    Case(
        "audit-fix: M9 the value table splits on |",
        APPLY,
        "    rows = psql_json_reader()(\n"
        '        f"SELECT {lane.column} AS value, count(*) AS n FROM unified_sites "',
        '    rows = (lambda sql: [dict(zip(("value", "n"), r)) for r in read_rows(sql)])(\n'
        '        f"SELECT {lane.column} AS value, count(*) AS n FROM unified_sites "',
        "test_a_value_with_the_separator_or_a_newline_is_read_whole",
    ),
    Case(
        "audit-fix: m1 the apply sends beside an unverified undo",
        APPLY,
        '    verify_pinned(\n        out / "ROLLBACK.sql", plan_path=plan_path, expected=rollback_statement(records, lane)\n    )\n    already',
        "    already",
        "test_the_apply_refuses_an_edited_rollback_before_anything_is_sent",
    ),
    Case(
        "audit-fix: m2 a second COMMIT is rehearsed away",
        APPLY,
        "    if commits != 1:\n",
        "    if commits == 0:  # mutant\n",
        "test_a_statement_with_two_commits_cannot_be_rehearsed",
    ),
    guard(
        "audit-fix: m3 a NUL reaches psql inside a literal",
        PROD_WRITE,
        '    if "\\x00" in value:',
        "test_one_quoting_rule_for_every_writer_and_it_refuses_nul",
        PROD_TESTS,
    ),
    guard(
        "audit-fix: m4 a spliced $$ ends the DO block",
        APPLY,
        '    if "$$" in block:',
        "test_a_value_that_would_end_the_do_block_is_refused",
    ),
    Case(
        "audit-fix: m6 an empty quote is evidence",
        REVERSAL,
        " or any(not q.text.strip() for q in r.quotes):",
        ":",
        "test_a_quote_without_text_is_no_evidence",
        REVERSAL_TESTS,
    ),
    guard(
        "audit-fix: m7 a list provenance crashes the premise",
        MECHANICAL / "dangling_markers.py",
        "    if isinstance(provenance, list):",
        "test_a_provenance_that_is_no_object_is_listed_not_a_crash",
        "tests/remediation/test_mechanical_dangling_markers.py",
    ),
    guard(
        "audit-fix: m8 the citations export's premise is not checked",
        MECHANICAL / "citations.py",
        "    if site.premise != premise_of(site.description):",
        "test_an_export_whose_premise_is_not_its_description_is_refused",
        "tests/remediation/test_mechanical_citations.py",
    ),
    Case(
        "audit-fix: m10 any other column is taken for the country",
        MECHANICAL / "wrong_both.py",
        "    elif c.column == COUNTRY:\n",
        "    elif True:  # mutant\n",
        "test_a_country_row_outside_the_convention_is_listed",
        "tests/remediation/test_mechanical_wrong_both.py",
    ),
    guard(
        "audit-fix: m11 an undated Museum without a decision is pending",
        SCOPE,
        '        if decision is None and "museum" in str(site["site_type"]).casefold():',
        "test_an_undated_museum_without_a_decision_is_refused_not_pending",
        SCOPE_TESTS,
    ),
    Case(
        "audit-fix: m13 a UUID may end in a newline",
        PLAN,
        r'[0-9a-f]{12}\Z")',
        r'[0-9a-f]{12}$")',
        "test_a_uuid_with_a_trailing_newline_is_not_a_uuid",
    ),
    Case(
        "audit-fix: m13 a lane constant may end in a newline",
        LANE,
        r'_KEY_PREFIX = re.compile(r"^[a-z0-9-]+\Z")',
        r'_KEY_PREFIX = re.compile(r"^[a-z0-9-]+$")',
        "test_a_lane_constant_with_a_trailing_newline_is_refused",
    ),
    Case(
        "audit-fix: M10 the curated name match sends a Python key",
        REPO / "pipeline/lyra/site_identifier.py",
        "    site_ids = _match_site_ids(session, site_name)",
        "    site_ids = _match_site_ids(session, normalized)",
        "test_the_raw_name_goes_to_the_postgres_key",
        "tests/pipeline/test_site_match_key.py",
    ),
    Case(
        "audit-fix: M10 the curated name match takes any source",
        REPO / "pipeline/lyra/site_identifier.py",
        '.filter(UnifiedSite.id.in_(site_ids), UnifiedSite.source_id == "ancient_nerds")',
        ".filter(UnifiedSite.id.in_(site_ids))",
        "test_no_python_key_is_compared_with_the_column",
        "tests/pipeline/test_site_match_key.py",
    ),
    Case(
        "audit-fix: m9 jsonl_lines splits at every line break",
        PROD_WRITE,
        '    return text.split("\\n")',
        "    return text.splitlines()",
        "test_every_psql_json_reader_splits_at_lf_only",
        PROD_TESTS,
    ),
    Case(
        "audit-fix: m9 the tagged export splits at every line break",
        PLAN,
        "    for number, line in enumerate(jsonl_lines(text), start=1):",
        "    for number, line in enumerate(text.splitlines(), start=1):",
        "test_every_psql_json_reader_splits_at_lf_only",
        PROD_TESTS,
    ),
    Case(
        "audit-fix: m9 the JSON reader splits at every line break",
        PLAN,
        "        for number, line in enumerate(jsonl_lines(proc.stdout), start=1):",
        "        for number, line in enumerate(proc.stdout.splitlines(), start=1):",
        "test_every_psql_json_reader_splits_at_lf_only",
        PROD_TESTS,
    ),
]
CASES += AUDIT_FIX_CASES

# ------------------------------------------------ lane WB: teaser cards (owner O2-O4, O10, 2026-09-26)
TEASER = MECHANICAL / "teaser.py"
TEASER_CONTRACT = REPO / "scripts/remediation/teaser/contract.py"
TEASER_ANSWERS = REPO / "scripts/remediation/teaser/answers.py"
TEASER_RUN = REPO / "scripts/remediation/teaser/run.py"
SHORTS_RENDER = REPO / "pipeline/video/shorts_render.py"
SHORTS_AUDIT = REPO / "pipeline/video/shorts_audit.py"
PHASE4_VERIFY = REPO / "scripts/remediation/phase4/verify4.py"
CARD_PROVENANCE = REPO / "pipeline/utils/card_provenance.py"
PUBLIC_SITES = REPO / "pipeline/utils/public_sites.py"
TEASER_WRITE_TESTS = "tests/remediation/test_mechanical_teaser.py"
TEASER_TESTS = "tests/remediation/test_teaser.py"
SHORTS_TESTS_VIDEO = "tests/pipeline/video/test_shorts.py"
AI_ACT_TESTS = "tests/api/test_ai_act_marking.py"
LASTMOD_TESTS = "tests/api/test_sitemap_lastmod.py"
_TEASER_CHANGED = "test_a_site_that_changed_is_listed_not_written"

TEASER_CASES: list[Case] = [
    # ------------------------------------------------ the write: apply.py's clear, the lane's name
    Case(
        "teaser: NULL to NULL is never a change",
        APPLY,
        "    if r.old_value is None and r.new_value is None:",
        "    if False:",
        "test_null_to_null_is_never_a_change",
        TEASER_WRITE_TESTS,
    ),
    Case(
        "teaser: a clearing column may write NULL",
        APPLY,
        "    if values[filled_side] is None and not cell.clears:",
        "    if values[filled_side] is None:",
        "test_a_clear_and_its_reversal_are_valid_on_the_card_lane",
        TEASER_WRITE_TESTS,
    ),
    Case(
        "teaser: guard 2 drops the NULL refusal only for a clearing column",
        APPLY,
        "        if not cell.clears:\n            refused.append",
        "        if True:\n            refused.append",
        "test_guard_2_lets_the_card_lane_write_null_and_nothing_else",
        TEASER_WRITE_TESTS,
    ),
    guard(
        "teaser: apply resolves a step's lanes by name",
        LANE,
        "    if TEASER_LANE.match(name):",
        "test_the_lanes_resolve_by_name_for_apply",
        TEASER_WRITE_TESTS,
    ),
    # ------------------------------------------------ the write: one site's two cells
    *(
        guard(f"teaser: {label}", TEASER, needle, test, TEASER_WRITE_TESTS)
        for label, needle, test in (
            (
                "a site the export lost",
                "    if live is None:",
                "test_a_site_the_export_did_not_return_is_listed",
            ),
            (
                "a site retired since the run",
                "    if live.scope_status == RETIRED and not d50_clear:",
                _TEASER_CHANGED,
            ),
            ("a site without a card row", "    if not live.has_card_row:", _TEASER_CHANGED),
            (
                "a description changed since the check",
                '    if premise_of(live.description) != outcome["desc_sha256"]:',
                _TEASER_CHANGED,
            ),
            (
                "raw_data that is not an object",
                "    if raw is not None and not isinstance(raw, dict):",
                _TEASER_CHANGED,
            ),
            (
                "raw_data the planner would spell differently",
                "    if live.raw_data is not None and reprint(raw) != live.raw_data:",
                _TEASER_CHANGED,
            ),
            (
                "a journal that does not end at the live value",
                "        if broken is not None:",
                "test_a_cell_whose_journal_does_not_end_at_the_live_value_is_listed",
            ),
            (
                "nothing to change is listed",
                "    if prov is None and card is None:",
                "test_nothing_to_change_is_listed",
            ),
            (
                "the Phase-5 card key is nulled",
                '    if isinstance(described, dict) and described.get("card") is not None:\n'
                "        out[DESCRIPTION_PROVENANCE_KEY]",
                "test_an_accepted_card_writes_its_provenance_and_the_card",
            ),
            (
                "a step writes at most 100 sites",
                "    if len(outcomes) > MAX_SITES:",
                "test_a_step_writes_at_most_100_sites",
            ),
            (
                "a step follows the closed one",
                "    if step > 1 and not closed(step - 1, root):",
                "test_the_next_step_waits_for_the_acceptance_of_the_last",
            ),
            (
                "a run directory lies under the runs",
                "    if resolved.parent != RUNS.resolve():",
                "test_a_run_is_named_by_its_name_or_by_its_directory",
            ),
            (
                "steps are numbered in order",
                "    if step != expected:",
                "test_the_next_step_waits_for_the_acceptance_of_the_last",
            ),
            (
                "the acceptance counts rollback rows",
                "        if undone:",
                "test_a_rollback_row_is_a_deviation",
            ),
            (
                "the acceptance counts the journal rows",
                '        if len(by_site) != len(written) or set(by_site) != {r["site_id"] for r in '
                "rows}:",
                "test_a_missing_journal_row_is_a_deviation",
            ),
            (
                "the acceptance reads the planned value",
                "            if not held:",
                "test_a_card_that_does_not_hold_is_a_deviation",
            ),
            (
                "the acceptance finds a Phase-5 card key left",
                '        if isinstance(described, dict) and described.get("card") is not None:\n'
                "            found.append",
                "test_a_phase5_card_key_left_behind_is_a_deviation",
            ),
            (
                "a step is closed once",
                "    if path.exists():",
                "test_a_step_is_closed_once",
            ),
            (
                "an undone step is never accepted",
                "    if reverted(step, root):",
                "test_an_undone_step_is_never_accepted_afterwards",
            ),
            (
                "an undone step holds its old values",
                '            if same(held) != same(row["old_value"]) and not moved_by_others:',
                "test_a_write_still_standing_is_refused",
            ),
            (
                "an undone step has a reversal per write",
                "            if len(writes) > 1 or len(undos) != len(writes):",
                "test_a_write_still_standing_is_refused",
            ),
            (
                "an undone step's reversal is the write's inverse",
                "                if not inverse:",
                "test_a_reversal_that_is_not_the_inverse_is_refused",
            ),
        )
    ),
    *(
        Case(f"teaser: {label}", TEASER, old, new, test, TEASER_WRITE_TESTS)
        for label, old, new, test in (
            (
                "a planned site is not planned again",
                '    return [o for o in sorted(outcomes, key=lambda o: o["site_id"]) if o["site_id"] '
                "not in done][",
                '    return [o for o in sorted(outcomes, key=lambda o: o["site_id"])][',
                "test_a_planned_site_is_not_planned_again",
            ),
            (
                "an undone step's sites are planned again",
                '        if step["run"] == run and step["step"] not in undone',
                '        if step["run"] == run',
                "test_an_undone_step_is_closed_and_its_sites_are_planned_again",
            ),
            (
                "an undone step is read as undone",
                "    return _closing(REVERTED_DIR, step, root).exists()",
                "    return False",
                "test_an_undone_step_is_closed_and_its_sites_are_planned_again",
            ),
            (
                "a cell another lane moved does not hold a never-applied step open",
                "            moved_by_others = not writes and not undos and same(held) != "
                'same(row["new_value"])',
                "            moved_by_others = False",
                "test_a_step_never_applied_is_closed_although_another_lane_moved_its_cells",
            ),
            (
                "a planned value without a journal row is not another lane's",
                "            moved_by_others = not writes and not undos and same(held) != "
                'same(row["new_value"])',
                "            moved_by_others = not writes and not undos",
                "test_a_planned_value_without_a_journal_row_is_refused",
            ),
            (
                "an acceptance is recorded once",
                "    if not found and not closed(step, root):",
                "    if not found:",
                "test_an_acceptance_is_recorded_once",
            ),
            (
                "an accepted step can still be undone",
                "    if not found:\n        _record_closing(\n            REVERTED_DIR,",
                "    if not found and not accepted(step, root):\n        _record_closing(\n"
                "            REVERTED_DIR,",
                "test_an_accepted_step_is_undone_closed_and_planned_again",
            ),
            (
                "the undo keeps the acceptance it supersedes",
                "                    if acceptance.exists()\n                    else None",
                "                    if False\n                    else None",
                "test_an_accepted_step_is_undone_closed_and_planned_again",
            ),
            (
                "the acceptance finds a stale provenance",
                "            elif CP.stale(teaser, site.description):",
                "            elif False:",
                "test_a_stale_provenance_is_a_deviation",
            ),
        )
    ),
    # ------------------------------------------------ the card contract
    *(
        guard(f"teaser: {label}", TEASER_CONTRACT, needle, test, TEASER_TESTS)
        for label, needle, test in (
            (
                "160-190 characters",
                "    if not MIN_CHARS <= length <= MAX_CHARS:",
                "test_the_length_is_160_to_190_characters",
            ),
            (
                "one line, no double space",
                '    if card != card.strip() or "  " in card or any(ch in card for ch in '
                '"\\n\\r\\t"):',
                "test_layout_and_ending",
            ),
            ("a final stop", "    if not _TERMINAL.search(card):", "test_layout_and_ending"),
            (
                "one or two sentences",
                "    if len(pieces) > MAX_SENTENCES:",
                "test_at_most_two_sentences",
            ),
            (
                "at most one question",
                '    if card.count("?") > MAX_QUESTIONS:',
                "test_at_most_one_short_question",
            ),
            (
                "a short question",
                '        if "?" in piece and len(piece.strip()) > MAX_QUESTION_CHARS:',
                "test_at_most_one_short_question",
            ),
            (
                "no bracket, marker, emoji or symbol",
                "    if bad:",
                "test_brackets_markers_emojis_and_symbols_are_refused",
            ),
            ("no bare circa", "    if _BARE_CIRCA.search(card):", "test_a_bare_circa_is_refused"),
            (
                "every numeral grounded",
                "    if ungrounded:",
                "test_every_numeral_is_grounded_in_the_description",
            ),
            (
                "the card names the site",
                "    if not names_in(card, site.forms):",
                "test_the_card_names_the_site",
            ),
            ("the shorts font", "    if measured.missing:", "test_the_shorts_font_and_frame"),
            (
                "the caption frame",
                "    if measured.drawn_px > V.MAX_CAPTION_PX:",
                "test_the_shorts_font_and_frame",
            ),
            (
                "no card without a description",
                "    if not description.strip():",
                "test_a_site_without_a_description_has_no_basis",
            ),
            (
                "a sentence id of this description",
                "    if unknown:",
                "test_anything_else_is_refused",
            ),
            (
                "a sentence id once",
                "    if len(set(ids)) != len(ids):",
                "test_anything_else_is_refused",
            ),
        )
    ),
    *(
        Case(f"teaser: {label}", TEASER_CONTRACT, old, new, test, TEASER_TESTS)
        for label, old, new, test in (
            (
                "a derived name form of 3 characters at least",
                "            if len(key) >= MIN_FORM_CHARS and key not in seen:",
                "            if key not in seen:",
                "test_a_short_derived_form_is_dropped_but_a_short_name_stays",
            ),
            (
                "no exclamation mark, hashtag or asterisk",
                "            or ch in MARKS\n",
                "",
                "test_brackets_markers_emojis_and_symbols_are_refused",
            ),
            (
                "no exclamation at the end",
                '_TERMINAL = re.compile(r"[.?]',
                '_TERMINAL = re.compile(r"[.!?]',
                "test_layout_and_ending",
            ),
            (
                "no math symbol or arrow",
                '_FORBIDDEN_CATEGORIES = frozenset({"So", "Sm", "Cs", "Co", "Cn", "No"})',
                '_FORBIDDEN_CATEGORIES = frozenset({"So", "Cs", "Co", "Cn", "No"})',
                "test_brackets_markers_emojis_and_symbols_are_refused",
            ),
            (
                "a long word is judged as the short draws it",
                "    if measured.drawn_px > V.MAX_CAPTION_PX:",
                "    if measured.px > V.MAX_CAPTION_PX:",
                "test_a_word_too_wide_at_the_caption_size_is_drawn_smaller_and_passes",
            ),
            (
                "an alias only where the description uses it",
                "    derived += [alt for alt in sorted(set(alt_names)) if names_in(description, "
                "[alt])]",
                "    derived += sorted(set(alt_names))",
                "test_an_alias_counts_only_where_the_description_uses_it",
            ),
        )
    ),
    # ------------------------------------------------ the long caption words: drawn smaller
    guard(
        "teaser: the render keeps a word that fits at the caption size",
        SHORTS_RENDER,
        "        if caption_px(shown, sized) <= CAPTION_MAX_PX:",
        "test_a_caption_word_too_wide_gets_the_largest_size_at_which_it_fits",
        SHORTS_TESTS_VIDEO,
    ),
    *(
        Case(f"teaser: {label}", path, old, new, test, testfile)
        for label, path, old, new, test, testfile in (
            (
                "the render never draws a word below the floor",
                SHORTS_RENDER,
                "    for size in range(CAPTION_SIZE, CAPTION_MIN_SIZE, -1):",
                "    for size in range(CAPTION_SIZE, 0, -1):",
                "test_a_caption_word_is_never_drawn_below_the_floor",
                SHORTS_TESTS_VIDEO,
            ),
            (
                "the render takes the largest size that fits",
                SHORTS_RENDER,
                "    for size in range(CAPTION_SIZE, CAPTION_MIN_SIZE, -1):",
                "    for size in range(CAPTION_MIN_SIZE + 1, CAPTION_SIZE + 1):",
                "test_a_caption_word_too_wide_gets_the_largest_size_at_which_it_fits",
                SHORTS_TESTS_VIDEO,
            ),
            (
                "the render draws each word at its own size",
                SHORTS_RENDER,
                "fontsize={word_face(shown, face).size}:",
                "fontsize={CAPTION_SIZE}:",
                "test_captions_filter_draws_a_long_word_at_its_own_size",
                SHORTS_TESTS_VIDEO,
            ),
            (
                "the audit measures each word at its drawn size",
                SHORTS_AUDIT,
                "        w = caption_px(shown, word_face(shown, font) if drawn else font) "
                "if shown else 0",
                "        w = caption_px(shown, font) if shown else 0",
                "test_the_audit_measures_each_word_at_the_size_it_is_drawn",
                SHORTS_TESTS_VIDEO,
            ),
            (
                "the short's audit measures the captions as drawn",
                SHORTS_AUDIT,
                "    return widest_word_px(words, caption_font(font_path), drawn=True)",
                "    return widest_word_px(words, caption_font(font_path))",
                "test_the_caption_audit_measures_through_the_public_helper",
                SHORTS_TESTS_VIDEO,
            ),
            (
                "card_fit measures the card as the short draws it",
                PHASE4_VERIFY,
                "    drawn, drawn_px = shorts_audit.widest_word_px(card.split(), face, drawn=True)",
                "    drawn, drawn_px = shorts_audit.widest_word_px(card.split(), face)",
                "test_card_fit_measures_each_word_as_the_short_draws_it",
                TEASER_TESTS,
            ),
            (
                "the contract refuses a word past the render's floor",
                SHORTS_RENDER,
                "CAPTION_MIN_SIZE = NAME_LAYOUTS[-1][1]",
                "CAPTION_MIN_SIZE = 1",
                "test_a_word_wider_than_the_frame_at_the_floor_is_refused",
                TEASER_TESTS,
            ),
        )
    ),
    # ------------------------------------------------ the answer shapes
    *(
        guard(f"teaser: {label}", TEASER_ANSWERS, needle, test, TEASER_TESTS)
        for label, needle, test in (
            ("a card rests on a sentence", "    if not basis:", "test_anything_else_is_refused"),
            (
                "no PASS with an unsupported claim",
                "        if unsupported:",
                "test_a_pass_with_an_unsupported_claim_is_refused",
            ),
            (
                "no PASS with a broken rule",
                '        if not (data["tone_ok"] and data["this_site"]):',
                "test_a_pass_with_a_broken_rule_is_refused",
            ),
            (
                "no PASS with a reason",
                "        if reasons:",
                "test_a_pass_with_a_reason_is_refused",
            ),
            (
                "an UNVERIFIABLE claim cites nothing",
                '            if raw["url"] is not None or raw["quote"] is not None:',
                "test_anything_else_is_refused",
            ),
            (
                "a judge's quote of 20 characters at least",
                "        if len(quote.strip()) < MIN_QUOTE_CHARS:",
                "test_anything_else_is_refused",
            ),
        )
    ),
    Case(
        "teaser: no FAIL without a reason",
        TEASER_ANSWERS,
        "    elif not reasons:",
        "    elif False:",
        "test_a_fail_needs_a_reason",
        TEASER_TESTS,
    ),
    # ------------------------------------------------ the run
    *(
        guard(f"teaser: {label}", TEASER_RUN, needle, test, TEASER_TESTS)
        for label, needle, test in (
            (
                "a sentence check is a basis while it hashes the text",
                '    if row["check_desc_sha256"] == digest:',
                "test_a_sentence_checked_text_is_a_basis_while_its_check_hashes_it",
            ),
            (
                "a text nothing sources is not final",
                "    if basis_of(row) is None:",
                "test_who_is_a_candidate",
            ),
            (
                "a run is selected once",
                '    if (run / "RUN.json").exists():\n'
                '        raise RunError(f"{run} is selected already: a run\'s sites are fixed once")\n'
                '    export = run / "EXPORT.jsonl"\n'
                "    read(export)\n"
                '    text = export.read_text(encoding="utf-8")\n'
                "    try:\n"
                '        parsed, exported_at = parse_tagged_export(text, ("site",))\n'
                "    except PlanError as exc:\n"
                "        raise RunError(str(exc)) from exc\n"
                "    wanted = None",
                "test_select_fixes_the_candidates_once",
            ),
            (
                "the sites file is the pinned one",
                '    if CP.text_sha256(path.read_bytes().decode("utf-8").replace("\\r\\n", "\\n")) '
                "!= record[key]:",
                "test_a_changed_sites_file_is_refused",
            ),
            (
                "a mechanical failure goes to a rewrite",
                '        if written["problems"]:',
                "test_a_card_that_fails_goes_to_a_rewrite_with_its_findings",
            ),
            (
                "only a PASS accepts",
                '        if checked["verdict"] == A.PASSED:',
                "test_all_accepted_in_the_first_round",
            ),
            (
                "an earlier stage is imported first",
                "    if waiting:",
                "test_an_earlier_stage_must_be_imported_before_the_next_is_asked",
            ),
            (
                "the import rebuilds the question",
                '        if OH.prompt_sha256(prompt) != line["prompt_sha256"]:',
                "test_a_question_the_run_would_now_ask_differently_is_refused",
            ),
            (
                "a checker is not the writer",
                "            if answer.answered_by in others:",
                "test_a_checker_that_wrote_the_card_is_refused",
            ),
            ("outcomes wait for every site", "    if due:", "test_outcomes_wait_for_every_site"),
            (
                "a site without a description gets its card cleared",
                '        if listed["reason"] == NO_DESCRIPTION and listed["card"] is not None:',
                "test_all_accepted_in_the_first_round",
            ),
            (
                "a judge answered nothing else in the run",
                "            if answer.answered_by in workers:",
                "test_the_pilot_s_judge_is_no_verifier_of_the_run",
            ),
            (
                "an unproven contradiction is counted",
                '                if result["verdict"] == CONTRADICTED:',
                "test_an_unproven_contradiction_fails_the_pilot",
            ),
        )
    ),
    *(
        Case(f"teaser: {label}", TEASER_RUN, old, new, test, TEASER_TESTS)
        for label, old, new, test in (
            (
                "a Phase-4 lane counts only while it hashes the text",
                '    if row["lane"] in BASIS_LANES and row["provenance_desc_sha256"] == digest:',
                '    if row["lane"] in BASIS_LANES:',
                "test_a_description_its_provenance_does_not_hash_is_not_final",
            ),
            (
                "a clear is premised on the text as it was read",
                '                    "desc_sha256": listed["desc_sha256"],',
                '                    "desc_sha256": CP.text_sha256(""),',
                "test_a_blank_description_clears_the_card_on_the_text_as_it_was_read",
            ),
            (
                "a stale teaser is asked again",
                "        and not CP.stale(teaser, description)\n",
                "        and True\n",
                "test_a_live_teaser_is_current_and_a_stale_one_a_candidate",
            ),
            (
                "a site asked before is not asked again",
                '        elif found is None and earlier.get(site_id) == CP.text_sha256(row["description"]):',
                "        elif False:",
                "test_a_site_asked_before_is_asked_again_only_after_its_description_moved",
            ),
            (
                "the pilot gate refuses a contradiction",
                "        no_contradiction = self.contradicted == 0 and self.contradicted_unproven == 0",
                "        no_contradiction = self.contradicted_unproven == 0",
                "test_a_proven_contradiction_fails_the_pilot",
            ),
            (
                "the pilot gate refuses an unproven contradiction",
                "        no_contradiction = self.contradicted == 0 and self.contradicted_unproven == 0",
                "        no_contradiction = self.contradicted == 0",
                "test_an_unproven_contradiction_fails_the_pilot",
            ),
            (
                "a run asks only its bases",
                "        elif basis is not None and basis_of(row) not in basis:",
                "        elif False:",
                "test_a_run_can_ask_one_basis_only",
            ),
            (
                "a quote proves only when the page holds it",
                "        proven = outcome == Q.FOUND",
                "        proven = judged.url is not None",
                "test_a_quote_the_page_does_not_hold_proves_nothing",
            ),
        )
    ),
    # ------------------------------------------------ the web verification of every card (wip/wb2)
    *(
        guard(f"teaser: {label}", TEASER_RUN, needle, test, TEASER_TESTS)
        for label, needle, test in (
            (
                "verify: a contradiction is never VERIFIED",
                '    if any(claim["verdict"] == CONTRADICTED for claim in claims):',
                "test_a_contradiction_proven_or_not_is_contradicted",
            ),
            (
                "verify: a VERIFIED card is accepted",
                '    if first["verdict"] == VERIFIED:',
                "test_all_accepted_in_the_first_round",
            ),
            (
                "verify: a rewrite VERIFIED again is accepted",
                '    if second["verdict"] == VERIFIED:',
                "test_a_correction_rests_on_its_web_fact_and_the_fact_basis_records_it",
            ),
            (
                "verify: a rewrite that fails the mechanical checks clears",
                '    if rewritten["problems"]:',
                "test_a_rewrite_that_fails_the_mechanical_checks_clears_the_site",
            ),
            (
                "verify: a rewrite the checker fails clears",
                '    if rechecked["verdict"] != A.PASSED:',
                "test_a_rewrite_the_checker_fails_clears_the_site",
            ),
            (
                "verify: a sentence repeated by no claim is no defect",
                "            if repeat is None:",
                "test_each_mapped_contradiction_is_a_description_defect_for_its_lane",
            ),
            (
                "verify: the rewrite sees the web facts",
                "    if stage == VERIFY_REWRITE:\n"
                "        return site.with_web(web_facts(state.verified[0]))",
                "test_a_contradicted_card_is_rewritten_with_the_pages_and_quotes",
            ),
            (
                "verify: the rewrite's check sees its web facts",
                "    if stage == VERIFY_CHECK:\n        assert state.writer is not None",
                "test_a_correction_rests_on_its_web_fact_and_the_fact_basis_records_it",
            ),
            (
                "verify: recorded web facts are still the offered ones",
                "    if recorded != web_facts(state.verified[0]):",
                "test_the_rewrite_and_its_check_keep_the_web_facts_they_were_asked_with",
            ),
            (
                "verify: a judgement counts only for its card",
                '    if judged is not None and judged["card"] != written["card"]:',
                "test_a_judgement_of_another_card_is_refused",
            ),
            (
                "verify: a re-import cannot swap a judged card",
                '    if judged is not None and judged["card"] != written["card"]:',
                "test_a_stage_imported_again_with_another_card_is_refused",
            ),
            (
                "verify: a second verifier's contradiction is a defect",
                "        if len(state.verified) == 2:",
                "test_still_contradicted_after_the_rewrite_the_site_gets_no_card",
            ),
            (
                "verify: web facts alone make no defect",
                "            if not candidates:",
                "test_a_second_contradiction_of_a_card_on_web_facts_alone_is_no_defect",
            ),
            (
                "verify: a verifier lists the checker's claims",
                "    if listed < floor:",
                "test_a_verifier_who_lists_fewer_claims_than_the_checker_is_refused",
            ),
            (
                "verify: the verify import holds the claim floor",
                "                if short is not None:\n"
                "                    raise A.AnswerError(short)\n"
                "                parsed: dict[str, Any] = {}",
                "test_a_verifier_who_lists_fewer_claims_than_the_checker_is_refused",
            ),
        )
    ),
    *(
        Case(f"teaser: {label}", TEASER_RUN, old, new, test, TEASER_TESTS)
        for label, old, new, test in (
            (
                "verify: at most one claim without a proving quote",
                "    if len(unproven) > max_unproven or not proves(claims[0]):",
                "    if not proves(claims[0]):",
                "test_two_unproven_claims_are_too_many",
            ),
            (
                "verify: never the central claim without one",
                "    if len(unproven) > max_unproven or not proves(claims[0]):",
                "    if len(unproven) > max_unproven:",
                "test_the_central_claim_is_never_unproven",
            ),
            (
                "verify: a claim is proven only by a found quote",
                '    return claim["verdict"] == "SUPPORTED" and claim["proven"]',
                '    return claim["verdict"] == "SUPPORTED"',
                "test_a_quote_the_page_does_not_hold_proves_nothing",
            ),
            (
                "verify: a web fact is a proven contradiction",
                '        if claim["verdict"] == CONTRADICTED and claim["proven"]',
                '        if claim["verdict"] == CONTRADICTED',
                "test_the_web_facts_are_the_proven_contradictions_beyond_the_central_claim",
            ),
            (
                "verify: the central claim is never a web fact",
                '        for claim in verified["claims"][1:]',
                '        for claim in verified["claims"]',
                "test_the_web_facts_are_the_proven_contradictions_beyond_the_central_claim",
            ),
            (
                "verify: a proof's page passes lane WC's source rule",
                "        elif (refused := url_problem(judged.url)) is not None:",
                "        elif False:",
                "test_a_quote_on_a_page_the_source_rule_refuses_proves_nothing",
            ),
            (
                "verify: a refused page is never fetched",
                "    return sorted({j.url for j in claims if j.url is not None and url_problem(j.url) "
                "is None})",
                "    return sorted({j.url for j in claims if j.url is not None})",
                "test_a_quote_on_a_page_the_source_rule_refuses_proves_nothing",
            ),
            (
                "verify: the provenance's web facts are the recorded ones",
                '    offered = recorded_web_facts(check, state) if check["stage"] == VERIFY_CHECK '
                "else ()\n    return CP.build(",
                '    offered = web_facts(state.verified[0]) if check["stage"] == VERIFY_CHECK '
                "else ()\n    return CP.build(",
                "test_the_rewrite_and_its_check_keep_the_web_facts_they_were_asked_with",
            ),
            (
                "verify: an import that would swap a judged card is refused",
                "        progress(site_id, settled, spec)",
                "        del site_id",
                "test_a_stage_imported_again_with_another_card_is_refused",
            ),
            (
                "verify: check-answer holds the claim floor",
                "claims_floor(len(claims), judge_floor(run, stage, label))",
                "claims_floor(len(claims), 0)",
                "test_a_verifier_who_lists_fewer_claims_than_the_checker_is_refused",
            ),
            (
                "verify: the pilot judge holds the claim floor",
                "                short = claims_floor(len(parsed[site_id][1]), floor)\n"
                "                if short is not None:",
                "                short = claims_floor(len(parsed[site_id][1]), floor)\n"
                "                if False:",
                "test_a_judge_who_lists_fewer_claims_than_the_checker_is_refused",
            ),
            (
                "verify: a failed fetch that may pass is tried again",
                "    return status is None or status == TOO_MANY_REQUESTS or status >= 500",
                "    return False",
                "test_a_fetch_that_failed_for_a_passing_reason_is_tried_again",
            ),
            (
                "verify: no answer at all may pass",
                "    return status is None or status == TOO_MANY_REQUESTS or status >= 500",
                "    return status == TOO_MANY_REQUESTS or status >= 500",
                "test_a_fetch_that_failed_for_a_passing_reason_is_tried_again",
            ),
            (
                "verify: a 429 may pass",
                "    return status is None or status == TOO_MANY_REQUESTS or status >= 500",
                "    return status is None or status >= 500",
                "test_a_fetch_that_failed_for_a_passing_reason_is_tried_again",
            ),
            (
                "verify: a 5xx may pass",
                "    return status is None or status == TOO_MANY_REQUESTS or status >= 500",
                "    return status is None or status == TOO_MANY_REQUESTS",
                "test_a_fetch_that_failed_for_a_passing_reason_is_tried_again",
            ),
            (
                "verify: a verifier never wrote or checked the card",
                "        if stage in spec.independent:",
                "        if stage in spec.checkers:",
                "test_a_verifier_who_wrote_or_checked_the_card_is_refused",
            ),
            (
                "verify: the second verifier is a new one",
                "        if stage in spec.independent:",
                "        if stage in spec.checkers:",
                "test_the_second_verifier_is_a_new_one",
            ),
            (
                "verify: still contradicted is its own reason",
                '    reason = AFTER_VERIFY[second["verdict"]]',
                "    reason = UNPROVEN_AFTER_VERIFY",
                "test_still_contradicted_after_the_rewrite_the_site_gets_no_card",
            ),
            (
                "verify: eight cards per verifier batch",
                "        size = sizes[stage_kind(stage, spec)]",
                '        size = sizes["main"]',
                "test_every_accepted_card_is_asked_eight_to_a_batch",
            ),
            (
                "verify: check-answer takes a verifier's shape",
                "    if stage == JUDGE_STAGE or stage in spec.verifiers:",
                "    if stage == JUDGE_STAGE:",
                "test_check_answer_takes_a_verifier_s_shape_only",
            ),
        )
    ),
    *(
        guard(f"teaser: {label}", TEASER_ANSWERS, needle, test, TEASER_TESTS)
        for label, needle, test in (
            (
                "verify: one repeats entry per contradicted claim",
                "    if not isinstance(repeats, list) or len(repeats) != contradicted:",
                "test_the_rewrite_names_the_sentence_each_contradicted_claim_repeats",
            ),
            (
                "verify: a repeats entry is a description sentence",
                "        if entry is not None and entry not in site.described_ids:",
                "test_the_rewrite_names_the_sentence_each_contradicted_claim_repeats",
            ),
        )
    ),
    guard(
        "teaser: verify: only a VERIFIED card is written",
        TEASER,
        '    if outcome["status"] == ACCEPTED and outcome.get("verification") != CP.VERIFIED:',
        "test_an_accepted_card_that_is_not_verified_is_never_written",
        TEASER_WRITE_TESTS,
    ),
    *(
        Case(f"teaser: {label}", CARD_PROVENANCE, old, new, test, AI_ACT_TESTS)
        for label, old, new, test in (
            (
                "verify: only VERIFIED is a teaser provenance",
                '    _need(verify["verdict"] == VERIFIED,',
                "    _need(True,",
                "test_only_a_verified_card_within_the_limit_is_a_teaser_provenance",
            ),
            (
                "verify: the verification follows the check's stage",
                '        verify["stage"] == (SECOND_VERIFY if after_rewrite else FIRST_VERIFY),',
                "        True,",
                "test_only_a_verified_card_within_the_limit_is_a_teaser_provenance",
            ),
            (
                "verify: the verifier is not the checker",
                '    _need(verify["by"] != check["by"],',
                "    _need(True,",
                "test_only_a_verified_card_within_the_limit_is_a_teaser_provenance",
            ),
            (
                "verify: at most one unproven claim in the provenance",
                "0 <= unproven <= min(MAX_UNPROVEN_CLAIMS, claims - 1),",
                "0 <= unproven <= claims - 1,",
                "test_only_a_verified_card_within_the_limit_is_a_teaser_provenance",
            ),
            (
                "verify: never every claim unproven in the provenance",
                "0 <= unproven <= min(MAX_UNPROVEN_CLAIMS, claims - 1),",
                "0 <= unproven <= MAX_UNPROVEN_CLAIMS,",
                "test_only_a_verified_card_within_the_limit_is_a_teaser_provenance",
            ),
            (
                "verify: the web facts are exactly the cited ones",
                "        cited == set(ids),",
                "        True,",
                "test_a_web_fact_is_recorded_exactly_where_a_claim_of_a_rewrite_cites_it",
            ),
            (
                "verify: web facts only after a failed verification",
                "        not ids or stage == VERIFY_REWRITE_CHECK,",
                "        True,",
                "test_a_web_fact_is_recorded_exactly_where_a_claim_of_a_rewrite_cites_it",
            ),
            (
                "verify: a web fact id once",
                "    _need(len(set(ids)) == len(ids),",
                "    _need(True,",
                "test_a_web_fact_is_recorded_exactly_where_a_claim_of_a_rewrite_cites_it",
            ),
            (
                "verify: the verified text is the card",
                '        verify["text_sha256"] == card_sha256,',
                "        True,",
                "test_only_a_verified_card_within_the_limit_is_a_teaser_provenance",
            ),
        )
    ),
    # ------------------------------------------------ the page date: lane WB's card writes only
    *(
        Case(f"teaser: {label}", PUBLIC_SITES, old, new, test, LASTMOD_TESTS)
        for label, old, new, test in (
            (
                "an earlier card write leaves the page date",
                "        f\"(table_name = '{table}' AND column_name = '{column}' AND run_stamp LIKE "
                "'{stamp_like}')\"",
                "        f\"(table_name = '{table}' AND column_name = '{column}')\"",
                "test_a_card_write_before_lane_wb_does_not_advance_the_page",
            ),
            (
                "a stamped column is not counted unstamped",
                '        "\'" + column + "\'" for column in columns if (table, column) not in '
                "PAGE_COLUMN_STAMPS",
                '        "\'" + column + "\'" for column in columns',
                "test_a_card_write_before_lane_wb_does_not_advance_the_page",
            ),
            (
                "a lane-WB card write moves the page date",
                '    f"AND ({_PAGE_WRITE} OR {_STAMPED_PAGE_WRITE}) "',
                '    f"AND ({_PAGE_WRITE}) "',
                "test_a_lane_wb_card_write_advances_the_page",
            ),
        )
    ),
    # ------------------------------------------------ the provenance and its readers
    *(
        Case(f"teaser: {label}", CARD_PROVENANCE, old, new, test, AI_ACT_TESTS)
        for label, old, new, test in (
            (
                "only a PASS is a teaser provenance",
                '    _need(check["verdict"] == ACCEPTING_VERDICT,',
                "    _need(True,",
                "test_a_malformed_teaser_provenance_is_refused_not_ignored",
            ),
            (
                "a claim names a sentence id",
                "            and bool(support)\n",
                "            and True\n",
                "test_a_claim_without_a_sentence_id_is_refused",
            ),
            (
                "the mark is for the hashed card only",
                "    return AI_GENERATED if describes(provenance, card) else None",
                "    return AI_GENERATED",
                "test_a_teaser_provenance_is_the_only_statement_about_the_card",
            ),
        )
    ),
]
CASES += TEASER_CASES


# ------------------------------------------ the WE lanes (HUMAN_ONLY decisions of 2026-09-26)
#: The B2-L country lane, the lane invariant of the L5 name lane, the Lyra alias keys (Nr. 9) and
#: L5's own checks (`scripts/remediation/l5/`).
COUNTRY_B2 = MECHANICAL / "country_b2.py"
COUNTRY_B2_TESTS = "tests/remediation/test_mechanical_country_b2.py"
L5_DIR = REPO / "scripts/remediation/l5"
L5_TESTS = "tests/remediation/test_l5.py"
QID_REPAIR = REPO / "output/remediation/tools/qid_repair.py"
WE_CASES: list[Case] = [
    *(
        guard(f"we: {label}", path, needle, test, testfile)
        for label, path, needle, test, testfile in (
            (
                "b2: a row that moved is written",
                COUNTRY_B2,
                "    if site.country != candidate.decided_old:",
                "test_each_check_refuses_on_its_own",
                COUNTRY_B2_TESTS,
            ),
            (
                "b2: a point outside the new country is written",
                COUNTRY_B2,
                "    if not inside or geo is None:",
                "test_each_check_refuses_on_its_own",
                COUNTRY_B2_TESTS,
            ),
            (
                "b2: an item's P625 elsewhere is ignored",
                COUNTRY_B2,
                "        if not agrees:",
                "test_a_p625_in_another_country_refuses",
                COUNTRY_B2_TESTS,
            ),
            (
                "name lane: the lane invariant is not rendered",
                APPLY,
                "    if lane.write_invariant is not None:\n        add(",
                "test_the_statements_refuse_a_key_that_is_not_the_name_s",
                L5_TESTS,
            ),
            (
                "lyra keys: a lyra lane writes any column",
                CHUNK,
                "    if other:",
                "test_a_lyra_lane_writes_alias_keys_and_nothing_else",
                NAME_KEY_TESTS,
            ),
            (
                "l5: a replacement far from the site is decided",
                L5_DIR / "decide.py",
                "            if not placed:",
                "test_a_replacement_item_far_from_the_site_is_held",
                L5_TESTS,
            ),
            (
                "l5: an entity redirect is decided",
                L5_DIR / "decide.py",
                "    if qid not in entities:",
                "test_an_entity_page_of_another_item_is_a_redirect_and_held",
                L5_TESTS,
            ),
            (
                "l5: an article of another item is decided",
                L5_DIR / "decide.py",
                '    if res["qid"] != item:',
                "test_the_article_must_be_the_item_s_own",
                L5_TESTS,
            ),
            (
                "l5: a site changed since the question is written",
                L5_DIR / "plan.py",
                "        if changed is not None:",
                "test_a_site_changed_since_the_question_is_skipped",
                L5_TESTS,
            ),
            (
                "l5: a replacement another site carries is written",
                L5_DIR / "plan.py",
                "            if others:",
                "test_a_replacement_another_curated_site_carries_is_a_duplicate_not_a_link",
                L5_TESTS,
            ),
            (
                "l5: a step is applied twice",
                L5_DIR / "links.py",
                "    if already:",
                "test_apply_verifies_what_landed",
                L5_TESTS,
            ),
            (
                "l5: a rename without its name in a quote parses",
                L5_DIR / "questions.py",
                '            if not name.quotes or not any(_normal(new) in _normal(q["quote"]) for q in name.quotes):',
                "test_a_rename_quotes_its_new_name",
                L5_TESTS,
            ),
            # the review of e36de10 (2026-09-26): one item for two sites, the rename's tie to the
            # site's own item, the pinned rename's wait, the rounds' order, what WD1 may trust
            (
                "l5: an item decided for two sites is written",
                L5_DIR / "plan.py",
                "            if twins:",
                "test_two_decisions_replacing_to_one_item_are_both_skipped",
                L5_TESTS,
            ),
            (
                "l5: the write renders no guard 6",
                QID_REPAIR,
                "    if removals and not reversal:",
                "test_the_write_refuses_an_item_planned_twice_and_checks_it_afterwards",
                L5_TESTS,
            ),
            (
                "l5: no guard 6 probe",
                L5_DIR / "links.py",
                "        if second:",
                "test_the_guard6_probe_gives_a_second_site_the_first_site_s_new_item",
                L5_TESTS,
            ),
            (
                "l5: a rename to any name is decided",
                L5_DIR / "decide.py",
                "    if Q.normalise(new) not in {Q.normalise(n) for n in names}:",
                "test_a_name_of_neither_the_item_nor_the_article_holds_the_site",
                L5_TESTS,
            ),
            (
                "l5: a rename to a shared item's name is decided",
                L5_DIR / "decide.py",
                "    if others:",
                "test_a_kept_item_another_visible_site_carries_holds_the_rename",
                L5_TESTS,
            ),
            (
                "l5: a rename without links is decided",
                L5_DIR / "decide.py",
                "    if item is None:",
                "test_a_site_left_without_links_keeps_its_name",
                L5_TESTS,
            ),
            (
                "l5: the pinned rename does not wait",
                L5_DIR / "plan.py",
                '        if row["scope_status"] != "retired" or row["scope_reason"] != reason:',
                "test_the_pinned_rename_waits_for_the_empty_row_to_be_hidden",
                L5_TESTS,
            ),
            (
                "l5: a kept shared item is trusted",
                L5_DIR / "plan.py",
                "    if not others:",
                "test_a_kept_item_another_visible_curated_site_carries_is_listed",
                L5_TESTS,
            ),
            (
                "l5: an older round is imported",
                L5_DIR / "handoff.py",
                "    if record.name != newest:",
                "test_only_the_newest_round_is_imported",
                L5_TESTS,
            ),
            (
                "l5: a fourth round is exported",
                L5_DIR / "handoff.py",
                "    if len(rounds) >= MAX_ROUNDS:",
                "test_a_re_ask_waits_for_the_import_and_stops_after_round_three",
                L5_TESTS,
            ),
            (
                "l5: the plan reads a round not imported",
                L5_DIR / "handoff.py",
                "    if not imported(out, rounds[-1].name):",
                "test_the_plan_waits_for_the_newest_round_s_import",
                L5_TESTS,
            ),
        )
    ),
    Case(
        "we: l5: a self-contradicting record is asked its name",
        L5_DIR / "population.py",
        '            ask_name="name-n7" in entry["groups"] and sid not in PINNED_NAMES,',
        '            ask_name=("name-n7" in entry["groups"] or sid in SELF_CONTRADICTORY)\n'
        "            and sid not in PINNED_NAMES,",
        "test_the_groups_come_from_the_waves_and_the_classifier",
        L5_TESTS,
    ),
    Case(
        "we: l5: a held site is trusted",
        L5_DIR / "plan.py",
        '        elif decided[sid]["status"] == HELD:',
        "        elif False:",
        "test_excluded_held_and_skipped_sites_are_listed_with_their_stored_links",
        L5_TESTS,
    ),
    Case(
        "we: l5: a step is written beside another plan",
        L5_DIR / "plan.py",
        "    for wave, rows in waves:\n        _delivered(wave, _body(rows))\n",
        "",
        "test_no_step_is_written_while_a_later_one_holds_another_plan",
        L5_TESTS,
    ),
    Case(
        "we: name lane: a key-keeping rename reads as moved",
        LANE,
        "f\"l.column_name = 'name' AND {site_key_sql('l.old_value')} <> \"",
        "f\"l.column_name = 'name' AND {site_key_sql('l.old_value')} = \"",
        "test_a_key_keeping_rename_and_a_full_rename_read_zero",
        L5_TESTS,
    ),
    Case(
        "we: lyra keys: an undecided lyra row is planned",
        NAME_KEY,
        "    if source == LYRA_SOURCE and (\n"
        '        table != "unified_site_names" or int(row_key) not in LYRA_ALIAS_ROWS\n'
        "    ):\n",
        "    if False:\n",
        "test_the_lyra_lane_lists_every_other_row",
        NAME_KEY_TESTS,
    ),
]
CASES += WE_CASES

# ------------------------------------------------------------------------------ WD2 (2026-09-26)
#: The served-image lane (O6), the E3 scope review (non-sites, O7 reinstatements) and its wave
#: lane, and the O7 rule itself. Every label starts with "wd2" - `mutation_sweep.py wd2` runs
#: exactly these.
SCOPE_REVIEW = MECHANICAL / "scope_review.py"
DATES = REPO / "pipeline/normalizers/dates.py"
SERVED = REPO / "scripts/remediation/served_image"
SCOPE_REVIEW_TESTS = "tests/remediation/test_scope_review.py"
O7_TESTS = "tests/pipeline/test_e3_oceania.py"
SERVED_TESTS = "tests/remediation/test_served_image.py"
REPLACE_SHAPE = "test_a_replace_answer_out_of_shape"

WD2_CASES: list[Case] = [
    # -- the scope review: the funnel
    Case(
        "wd2 scope: a retired site is never asked",
        SCOPE_REVIEW,
        '        if site["scope_status"] == RETIRED or str(site["id"]) in D50_DISPUTED_SITES:\n'
        '            continue\n        sid = str(site["id"])',
        '        if str(site["id"]) in D50_DISPUTED_SITES:\n            continue\n        sid = str(site["id"])',
        "test_a_retired_site_is_never_asked",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "wd2 scope: the harvest covers every shown site",
        SCOPE_REVIEW,
        '        sid = str(site["id"])\n        if sid not in harvest.qids:',
        '        sid = str(site["id"])\n        if False:',
        "test_a_shown_site_the_harvest_lacks_stops_the_funnel",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "wd2 scope: the harvest covers every re-ask",
        SCOPE_REVIEW,
        "            reason = REASK_UNCOUNTED\n        if sid not in harvest.qids:",
        "            reason = REASK_UNCOUNTED\n        if False:",
        "test_a_site_the_harvest_no_longer_lists_stops_the_re_ask",
        SCOPE_REVIEW_TESTS,
    ),
    guard(
        "wd2 scope: the type signal",
        SCOPE_REVIEW,
        '        if site["site_type"] in NON_SITE_TYPES:',
        "test_every_signal_puts_a_site_in_and_nothing_else_does",
        SCOPE_REVIEW_TESTS,
    ),
    guard(
        "wd2 scope: the Wikidata signal",
        SCOPE_REVIEW,
        "            if natural:",
        "test_every_signal_puts_a_site_in_and_nothing_else_does",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "wd2 scope: a deprecated class is no class",
        MECHANICAL / "plan.py",
        '    return [c for c in (entity.get("claims") or {}).get(prop, []) if c.get("rank") != "deprecated"]',
        '    return [c for c in (entity.get("claims") or {}).get(prop, [])]',
        "test_a_deprecated_class_is_no_signal",
        SCOPE_REVIEW_TESTS,
    ),
    # -- the scope review: the answers and the quote check
    guard(
        "wd2 scope: the shape wants two websites",
        SCOPE_REVIEW,
        "        if len(sites) < MIN_SITES:",
        "test_an_answer_out_of_shape",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "wd2 scope: the Wikimedia projects are one website",
        SCOPE_REVIEW,
        "    return WIKIMEDIA if domain in _WIKIMEDIA_DOMAINS else domain",
        "    return domain",
        "test_the_website_of_a_url",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "wd2 scope: a copy of Wikipedia is Wikipedia",
        SCOPE_REVIEW,
        '        "wikiwand.com",\n',
        "",
        "test_the_website_of_a_url",
        SCOPE_REVIEW_TESTS,
    ),
    guard(
        "wd2 scope: a site answer carries no quotes",
        SCOPE_REVIEW,
        "    if decision == SITE and quotes:",
        "test_an_answer_out_of_shape",
        SCOPE_REVIEW_TESTS,
    ),
    guard(
        "wd2 scope: the import names every answer out of shape",
        SCOPE_REVIEW,
        "    if problems:",
        "test_an_answer_out_of_shape_stops_the_import_and_names_the_remedy",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "wd2 scope: the import fetches every cited page",
        SCOPE_REVIEW,
        '    collect([quote["url"] for _q, a, _r in parsed for quote in a.quotes])',
        "    collect([])",
        "test_a_not_a_site_counts_with_two_found_quotes_from_two_websites",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "wd2 scope: counted needs found quotes of two websites",
        SCOPE_REVIEW,
        "        counted = a.decision == SITE or len({website(r.source) for r in found}) >= MIN_SITES",
        "        counted = a.decision == SITE or len(found) >= MIN_SITES",
        "test_two_found_quotes_of_one_website_do_not_count",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "wd2 scope: counted needs the quotes found",
        SCOPE_REVIEW,
        "        counted = a.decision == SITE or len({website(r.source) for r in found}) >= MIN_SITES",
        "        counted = a.decision == SITE or len({website(r.source) for r in results}) >= MIN_SITES",
        "test_a_quote_the_page_does_not_hold_does_not_count",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "wd2 scope: the import renders from the round snapshot",
        SCOPE_REVIEW,
        "    snapshot = parse_export(snapshot_text)",
        "    snapshot = read_export(export_path(out))",
        "test_the_import_renders_from_the_round_s_snapshot",
        SCOPE_REVIEW_TESTS,
    ),
    guard(
        "wd2 scope: the snapshot is the recorded one",
        SCOPE_REVIEW,
        '    if sha256_text(snapshot_text) != record["snapshot_sha256"]:',
        "test_a_changed_snapshot_is_refused",
        SCOPE_REVIEW_TESTS,
    ),
    guard(
        "wd2 scope: round N leaves a counted answer on its entry",
        SCOPE_REVIEW,
        '            if site["premise"] == latest["premise"]:',
        "test_round1_asks_only_what_round0_left_uncounted",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "wd2 scope: round N asks a moved entry again",
        SCOPE_REVIEW,
        "            reason = REASK_MOVED",
        "            continue",
        "test_a_counted_answer_whose_entry_moved_is_asked_again",
        SCOPE_REVIEW_TESTS,
    ),
    guard(
        "wd2 scope: three asks at one premise at most",
        SCOPE_REVIEW,
        '            if sum(1 for r in rows if r["premise"] == site["premise"]) >= MAX_ASKS:',
        "test_an_uncounted_answer_is_asked_three_times_at_most",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "wd2 scope: a retired site is not asked again",
        SCOPE_REVIEW,
        '        if site["scope_status"] == RETIRED or sid in D50_DISPUTED_SITES:\n'
        '            continue\n        if latest["counted"]:',
        '        if sid in D50_DISPUTED_SITES:\n            continue\n        if latest["counted"]:',
        "test_a_retired_site_is_not_asked_again",
        SCOPE_REVIEW_TESTS,
    ),
    guard(
        "wd2 scope: a round that asks nothing writes nothing",
        SCOPE_REVIEW,
        "    if not asked:",
        "test_a_round_that_asks_nothing_is_refused_before_it_writes",
        SCOPE_REVIEW_TESTS,
    ),
    guard(
        "wd2 scope: rounds run in order",
        SCOPE_REVIEW,
        "        if not files.record.is_file():",
        "test_rounds_run_in_order",
        SCOPE_REVIEW_TESTS,
    ),
    guard(
        "wd2 scope: a round not imported stops the plan",
        SCOPE_REVIEW,
        "        if not files.answers.is_file():",
        "test_a_round_exported_but_not_imported_stops_the_plan",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "wd2 scope: the latest answer decides",
        SCOPE_REVIEW,
        '        if rows[-1]["decision"] == NOT_A_SITE and rows[-1]["counted"]',
        '        if any(r["decision"] == NOT_A_SITE and r["counted"] for r in rows)',
        "test_the_latest_answer_decides",
        SCOPE_REVIEW_TESTS,
    ),
    # -- the scope review: the plan
    Case(
        "wd2 scope: a site retired since is skipped",
        SCOPE_REVIEW,
        '        if site["scope_status"] == RETIRED:\n            skipped.append(',
        "        if False:\n            skipped.append(",
        "test_a_site_retired_since_the_question_is_skipped",
        SCOPE_REVIEW_TESTS,
    ),
    guard(
        "wd2 scope: an entry that moved is skipped",
        SCOPE_REVIEW,
        '        if site["premise"] != row["premise"]:',
        "test_an_entry_that_moved_since_the_answer_is_skipped",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "wd2 scope: the evidence is the found quotes",
        SCOPE_REVIEW,
        '            if q["outcome"] == Q.FOUND\n',
        "            if True\n",
        "test_a_counted_not_a_site_is_retired_with_its_reason_and_found_quotes",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "wd2 scope: O7 takes back Oceania only",
        SCOPE_REVIEW,
        "        if e3_region(site) == OCEANIA and passes_e3_cutoff(site):",
        "        if passes_e3_cutoff(site):",
        "test_nothing_else_is_taken_back",
        SCOPE_REVIEW_TESTS,
    ),
    guard(
        "wd2 scope: O7 takes back rule (a) only",
        SCOPE_REVIEW,
        '        if not str(site["scope_reason"] or "").startswith("E3: period_start"):',
        "test_nothing_else_is_taken_back",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "wd2 scope: a wave is at most 100 sites",
        SCOPE_REVIEW,
        "    chosen = set(sorted({c.site_id for c in plan.changes})[:MAX_SITES])",
        "    chosen = set(sorted({c.site_id for c in plan.changes}))",
        "test_a_wave_is_its_first_hundred_sites",
        SCOPE_REVIEW_TESTS,
    ),
    guard(
        "wd2 scope: one export plans one wave",
        SCOPE_REVIEW,
        '        if json.loads(earlier.read_text(encoding="utf-8"))["export_sha256"] == export.sha256:',
        "test_a_second_wave_from_the_same_export_is_refused",
        SCOPE_REVIEW_TESTS,
    ),
    guard(
        "wd2 scope: a delivered wave is never replaced",
        SCOPE_REVIEW,
        '    if (target / "PLAN.jsonl").exists():',
        "test_a_delivered_wave_is_never_replaced",
        SCOPE_REVIEW_TESTS,
    ),
    guard(
        "wd2 scope: a wave writes something",
        SCOPE_REVIEW,
        "    if not plan.changes:",
        "test_a_wave_with_nothing_to_write_is_refused",
        SCOPE_REVIEW_TESTS,
    ),
    # -- the scope review's wave lane
    Case(
        "wd2 lane: a scope-review wave label is a date",
        LANE,
        r'SCOPE_REVIEW_LANE = re.compile(r"^scope-review-(\d{4}-\d{2}-\d{2}[a-z]?)\Z")',
        r'SCOPE_REVIEW_LANE = re.compile(r"^scope-review-(.+)\Z")',
        "test_a_wave_label_resolves_and_nothing_else_does",
        SCOPE_REVIEW_TESTS,
    ),
    guard(
        "wd2 lane: resolve_lane reaches the waves",
        LANE,
        "    if review is not None:",
        "test_a_wave_label_resolves_and_nothing_else_does",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "wd2 lane: the premise holds the country",
        LANE,
        "    \"coalesce(u.country, 'NULL'), coalesce(u.period_start::text, 'NULL'), \"",
        "    \"coalesce(u.period_start::text, 'NULL'), \"",
        "test_the_premise_is_what_the_decision_rests_on_and_not_the_description",
        SCOPE_REVIEW_TESTS,
    ),
    guard(
        "wd2 lane: the readback of a wave is its own",
        APPLY,
        "    if SCOPE_REVIEW_LANE.match(lane.name) is not None:",
        "test_the_readback_counts_the_review_s_own_rows",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "wd2 lane: the country key SQL is the last part",
        LANE,
        "    return f\"lower(trim(replace({c}, rtrim({c}, replace({c}, ',', '')), '')))\"",
        '    return f"lower(trim({c}))"',
        "test_the_country_key_is_python_s_in_a_real_sql_engine",
        SCOPE_TESTS,
    ),
    # -- the O7 rule
    Case(
        "wd2 o7: Oceania is placed before the Americas",
        DATES,
        '    if in_oceania(record.get("country"), record.get("lat"), lon):\n        return OCEANIA',
        "    if False:\n        return OCEANIA",
        "test_passes_date_cutoff",
        O7_TESTS,
    ),
    Case(
        "wd2 o7: the ISO codes are Oceania",
        DATES,
        "OCEANIA_COUNTRIES = OCEANIA_ISO_CODES | frozenset(",
        "OCEANIA_COUNTRIES = frozenset(",
        "test_oceania",
        O7_TESTS,
    ),
    Case(
        "wd2 o7: the key is the last comma part",
        DATES,
        '    return country.rsplit(",", 1)[-1].strip(" ").lower()',
        '    return country.strip(" ").lower()',
        "test_oceania",
        O7_TESTS,
    ),
    Case(
        "wd2 o7: the code of a state has its boxes",
        DATES,
        '    "us": _US_PACIFIC,\n',
        "",
        "test_a_state_s_code_has_the_state_s_boxes",
        O7_TESTS,
    ),
    guard(
        "wd2 o7: the box of a state needs the point",
        DATES,
        "    if lat is None or lon is None:",
        "test_a_state_s_box_needs_the_point",
        O7_TESTS,
    ),
    Case(
        "wd2 o7: the cutoff is the region's",
        DATES,
        "    return date <= E3_CUTOFFS[region]",
        "    return date <= DATE_CUTOFF_REST_OF_WORLD",
        "test_passes_date_cutoff",
        O7_TESTS,
    ),
    # -- the served image: the read and the pre-check
    guard(
        "wd2 img: a thumbnail URL names its file",
        SERVED / "state.py",
        '    if host.endswith("wikimedia.org") and "commons" in parts and "thumb" in parts:',
        "test_file_of_url",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: the item image confirms",
        SERVED / "precheck.py",
        "    if names & set(p18):",
        "test_the_item_s_image_confirms",
        SERVED_TESTS,
    ),
    Case(
        "wd2 img: category membership is direct",
        SERVED / "precheck.py",
        "    hit = sorted(set(p373) & set(info.categories))",
        "    hit = sorted(set(p373))",
        "test_a_subcategory_does_not_confirm",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: a missing file is unconfirmed",
        SERVED / "precheck.py",
        "    if info.status != OK:",
        "test_everything_else_is_unconfirmed",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: the harvest covers the read",
        SERVED / "precheck.py",
        "    if missing and not subset:",
        "test_the_run_covers_the_read_or_names_a_subset",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: a harvest site the read does not know",
        SERVED / "precheck.py",
        "    if stray and not subset:",
        "test_a_harvest_of_every_curated_site_lists_the_retired_ones_too",
        SERVED_TESTS,
    ),
    Case(
        "wd2 img: a retired harvest site passes",
        SERVED / "precheck.py",
        "    stray = [sid for sid in harvest.qids if sid not in state.sites and sid not in state.retired]",
        "    stray = [sid for sid in harvest.qids if sid not in state.sites]",
        "test_a_harvest_of_every_curated_site_lists_the_retired_ones_too",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: a site both shown and retired",
        SERVED / "state.py",
        "    if retired & set(sites):",
        "test_a_site_both_shown_and_retired_is_refused",
        SERVED_TESTS,
    ),
    # -- the served image: the Commons transport
    guard(
        "wd2 img: a busy host stops the command",
        SERVED / "commons.py",
        '        if response.status_code != 200:\n            raise CommonsError(f"{response.url}',
        "test_a_busy_host_stops_the_command",
        SERVED_TESTS,
    ),
    Case(
        "wd2 img: the tracking query is dropped",
        SERVED / "commons.py",
        '    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))',
        "    return url",
        "test_imageinfo_drops_the_tracking_query",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: a private address is never fetched",
        SERVED / "commons.py",
        "        if not is_public_http_url(url):",
        "test_a_private_address_is_never_fetched",
        SERVED_TESTS,
    ),
    Case(
        "wd2 img: a picture is a still image",
        SERVED / "commons.py",
        '    if info["status"] != OK or info.get("mime") not in STILL_IMAGE_MIMES:',
        '    if info["status"] != OK:',
        "test_a_picture_is_a_still_image_with_its_rendering",
        SERVED_TESTS,
    ),
    Case(
        "wd2 img: no thumburl is no rendering",
        SERVED / "commons.py",
        '                    "render_url": plain_url(thumb) if thumb else None,',
        '                    "render_url": plain_url(thumb or info["url"]),',
        "test_a_file_without_a_rendering_has_no_render_url",
        SERVED_TESTS,
    ),
    # -- the served image: the vision stages
    Case(
        "wd2 img: every served image is asked by default",
        SERVED / "vision.py",
        "    population: str = ALL,",
        "    population: str = UNCONFIRMED_ONLY,",
        "test_every_served_image_is_asked_by_default",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: a gallery file at production size",
        SERVED / "vision.py",
        '        if size != row["file_size_bytes"]:',
        "test_a_gallery_file_is_shown_only_at_production_s_size",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: every candidate gets a verdict",
        SERVED / "vision.py",
        "    if not isinstance(given, dict) or set(given) != set(labels):",
        REPLACE_SHAPE,
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: no null pick while one depicts",
        SERVED / "vision.py",
        "        if depicting:",
        REPLACE_SHAPE,
        SERVED_TESTS,
    ),
    Case(
        "wd2 img: the pick depicts",
        SERVED / "vision.py",
        "    elif pick not in depicting:",
        "    elif False:",
        REPLACE_SHAPE,
        SERVED_TESTS,
    ),
    Case(
        "wd2 img: a gallery pick before a Commons pick",
        SERVED / "vision.py",
        "    elif gallery and pick not in gallery:",
        "    elif False:",
        REPLACE_SHAPE,
        SERVED_TESTS,
    ),
    Case(
        "wd2 img: a broken thumbnail is checked through its file",
        SERVED / "vision.py",
        "                behind = file_behind(pictures, served, source, exc)",
        "                behind = None",
        "test_a_thumbnail_whose_address_is_broken_is_checked_through_its_file",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: a gone file behind a thumbnail is no picture",
        SERVED / "vision.py",
        "    if render is None:",
        "test_a_broken_thumbnail_whose_file_is_gone_has_no_picture",
        SERVED_TESTS,
    ),
    Case(
        "wd2 img: the repair is the rendering shown",
        SERVED / "vision.py",
        '    return {"render_url": render, "stored_url": stored_url, "error": str(error)}, data',
        '    return {"render_url": info["url"], "stored_url": stored_url, "error": str(error)}, data',
        "test_a_thumbnail_whose_address_is_broken_is_checked_through_its_file",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: a W candidate is a picture",
        SERVED / "vision.py",
        "        if shown is None:",
        "test_a_candidate_is_a_still_picture_shown_as_its_rendering",
        SERVED_TESTS,
    ),
    Case(
        "wd2 img: an unserved rendering is listed",
        SERVED / "vision.py",
        '                unavailable.append(gone | {"detail": str(exc)})',
        "                raise",
        "test_a_rendering_that_is_not_served_is_listed_not_fatal",
        SERVED_TESTS,
    ),
    Case(
        "wd2 img: a W pick is stored as its rendering",
        SERVED / "vision.py",
        '                image_id, file, url = None, c["file"], c["picture_url"]',
        '                image_id, file, url = None, c["file"], c["file"]',
        "test_a_commons_pick_stores_the_rendering_the_agent_saw",
        SERVED_TESTS,
    ),
    Case(
        "wd2 img: no question, no handoff",
        SERVED / "vision.py",
        '    if record["questions"]:  # the handoff exists from its first question on (`OH.export`)',
        "    if True:",
        "test_a_check_without_questions_records_its_unfetchable_thumbnails",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: an export that asked nothing",
        SERVED / "vision.py",
        '    if stage != STAGE_CHECK and record["questions"] == 0:',
        "test_an_export_that_asked_nothing_has_nothing_to_import",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: the pre-check is the pinned one",
        SERVED / "vision.py",
        '    if ST.file_sha256(run / PC.PRECHECK_FILE) != record["precheck_sha256"]:',
        "test_a_pre_check_run_again_after_the_check_export_is_refused",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: a record file is written once",
        SERVED / "state.py",
        "    if path.exists():",
        "test_the_pre_check_is_written_once",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: the import checks the shown picture",
        SERVED / "vision.py",
        "            if hashlib.sha256(shown.read_bytes()).hexdigest() != question.jpeg_sha256:",
        "test_the_import_refuses_a_changed_picture",
        SERVED_TESTS,
    ),
    # -- the served image: the plan and its acceptance
    Case(
        "wd2 img: a confirmed image aligns the thumbnail",
        SERVED / "plan.py",
        "    changes = _thumb(site, target, RULE_ALIGN, reason, evidence)\n    return SitePlan(sid, outcome",
        "    changes = []\n    return SitePlan(sid, outcome",
        "test_a_confirmed_image_aligns_the_thumbnail",
        SERVED_TESTS,
    ),
    Case(
        "wd2 img: a repaired thumbnail gets its rendering",
        SERVED / "plan.py",
        "        if repair is None:\n            return SitePlan(sid, outcome, None, thumb)",
        "        if True:\n            return SitePlan(sid, outcome, None, thumb)",
        "test_a_depicting_file_behind_a_broken_thumbnail_repairs_the_address",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: the old hero loses its flag",
        SERVED / "plan.py",
        '            if row.get("is_hero") and int(row["id"]) != new_id:',
        "test_a_gallery_pick_moves_the_hero",
        SERVED_TESTS,
    ),
    Case(
        "wd2 img: other sites leave a replaced gallery",
        SERVED / "plan.py",
        "        changes += _other_sites_out(sid, live, served, check, rep or {}, shown)\n",
        "",
        "test_a_gallery_pick_moves_the_hero",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: the served row of another site leaves",
        SERVED / "plan.py",
        '    if check["verdict"] == V.OTHER_SITE:',
        "test_a_gallery_pick_excludes_the_served_row_that_shows_another_site",
        SERVED_TESTS,
    ),
    Case(
        "wd2 img: no pick leaves no thumbnail",
        SERVED / "plan.py",
        "        new_thumb = None\n",
        '        new_thumb = site.get("thumbnail_url") or None\n',
        "test_no_pick_clears_to_no_image",
        SERVED_TESTS,
    ),
    Case(
        "wd2 img: a row nobody judged is never excluded",
        SERVED / "plan.py",
        "        elif rid in labels and rep is not None:",
        "        elif True:",
        "test_a_live_row_nobody_judged_is_never_excluded",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: accept compares the served row",
        SERVED / "plan.py",
        '        if served != want["served_image_id"]:',
        "test_every_difference_is_named",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: accept compares the thumbnail",
        SERVED / "plan.py",
        '        if (site["thumbnail_url"] or None) != want["thumbnail_url"]:',
        "test_every_difference_is_named",
        SERVED_TESTS,
    ),
    guard(
        "wd2 img: accept names two heroes",
        SERVED / "plan.py",
        '        if len(heroes) > 1 or any(r["is_excluded"] for r in heroes):',
        "test_two_heroes_or_an_excluded_hero_deviate",
        SERVED_TESTS,
    ),
    # -- D18 (2026-10-08): the credit rule, the INSERT lane's NULL credit, route A5 and the re-seed
    Case(
        "wd2 d18: a free licence asks for no credit",
        REPO / "scripts/remediation/licenses.py",
        "    if is_free(license_name):",
        "    if False:",
        "test_a_public_domain_or_cc0_file_asks_for_no_credit",
        "tests/remediation/test_licenses.py",
    ),
    Case(
        "wd2 d18: the free prefixes",
        REPO / "scripts/remediation/licenses.py",
        "    return name in FREE_LICENSES or name.startswith(FREE_LICENSE_PREFIXES)",
        "    return name in FREE_LICENSES",
        "test_a_public_domain_or_cc0_file_asks_for_no_credit",
        "tests/remediation/test_licenses.py",
    ),
    Case(
        "wd2 d18: Attribution asks for the author only",
        REPO / "scripts/remediation/licenses.py",
        "    if license_name.strip().casefold() in AUTHOR_ONLY_LICENSES:",
        "    if False:",
        "test_commons_attribution_asks_for_the_author_and_has_no_licence_page",
        "tests/remediation/test_licenses.py",
    ),
    Case(
        "wd2 d18: the author_url is never demanded",
        REPO / "scripts/remediation/licenses.py",
        '    return ("author", "license_url")',
        '    return ("author", "author_url", "license_url")',
        "test_the_author_url_is_never_demanded",
        "tests/remediation/test_licenses.py",
    ),
    Case(
        "wd2 d18: the scope predicate leaves the free names out",
        REPO / "scripts/remediation/licenses.py",
        "AND lower({column}) NOT IN ({exact}) AND NOT ({likes}))",
        "AND lower({column}) NOT IN ({exact}))",
        "test_the_sql_predicate_is_built_from_the_same_names",
        "tests/remediation/test_licenses.py",
    ),
    Case(
        "wd2 d18: the manifest names what a licence demands",
        REPO / "scripts/remediation/import_hero/fetch.py",
        "    if missing:",
        "    if False:",
        "test_the_author_is_required_where_the_licence_asks_for_attribution",
        "tests/remediation/test_import_hero.py",
    ),
    Case(
        "wd2 d18: a manifest of a free licence may carry no credit",
        REPO / "scripts/remediation/import_hero/fetch.py",
        '    required = required_columns(entry["license"])',
        '    required = required_columns("CC BY 4.0")',
        "test_a_free_licence_needs_neither_an_author_nor_a_licence_url",
        "tests/remediation/test_import_hero.py",
    ),
    Case(
        "wd2 d18: the update path stores a missing credit as NULL",
        REPO / "scripts/remediation/import_hero/plan.py",
        '        elif column in NULLABLE_FETCH_COLUMNS and str(value) == "":',
        "        elif False:",
        "test_the_hero_wave_stores_a_missing_credit_as_null",
        "tests/remediation/test_import_hero.py",
    ),
    Case(
        "wd2 d18: a missing credit is NULL in the planned row",
        REPO / "scripts/remediation/import_hero/insert.py",
        '    return None if column in NULLABLE_FETCH_COLUMNS and text == "" else text',
        "    return text",
        "test_the_manifests_empty_credit_becomes_none_in_the_planned_row",
        "tests/remediation/test_import_hero_insert.py",
    ),
    Case(
        "wd2 d18: the temp table allows the NULL",
        REPO / "scripts/remediation/import_hero/insert.py",
        '        null = "" if column in NULLABLE_FETCH_COLUMNS else " NOT NULL"',
        '        null = " NOT NULL"',
        "test_the_statement_inserts_null_and_the_temp_table_allows_it",
        "tests/remediation/test_import_hero_insert.py",
    ),
    Case(
        "wd2 d18: a chunk file keeps None as None",
        REPO / "scripts/remediation/import_hero/insert.py",
        '            values={k: None if v is None else str(v) for k, v in dict(record["values"]).items()},',
        '            values={k: str(v) for k, v in dict(record["values"]).items()},',
        "test_a_chunk_file_keeps_none_as_none",
        "tests/remediation/test_import_hero_insert.py",
    ),
    Case(
        "wd2 d18: the read-back compares the credit",
        REPO / "scripts/remediation/import_hero/insert_writer.py",
        "            if held.get(column) != planned.values[column]:",
        "            if False:",
        "test_the_readback_compares_null_with_null",
        "tests/remediation/test_import_hero_insert.py",
    ),
    Case(
        "wd2 d18: a re-seed keeps the source it was given",
        REPO / "scripts/remediation/import_hero/insert.py",
        '                    "source": str(refusal.get("source") or "")\n                    or (',
        '                    "source": ""\n                    or (',
        "test_a_source_refusal_with_a_source_of_its_own_keeps_it",
        "tests/remediation/test_import_hero_insert.py",
    ),
    Case(
        "wd2 d18: a named site must be a target",
        REPO / "scripts/remediation/candidate_search/judge.py",
        "        if absent:",
        "        if False:",
        "test_a_named_site_that_is_no_target_is_refused_by_name",
        "tests/remediation/test_candidate_judge.py",
    ),
    Case(
        "wd2 d18: a re-seed claims only the named sites",
        REPO / "scripts/remediation/candidate_search/judge.py",
        '        targets = [t for t in targets if str(t.get("site_id") or "") in wanted]',
        "        targets = targets",
        "test_a_re_seed_claims_only_the_sites_it_names",
        "tests/remediation/test_candidate_judge.py",
    ),
    Case(
        "wd2 d18: only credit columns make a credit refusal",
        REPO / "scripts/remediation/import_hero/credit_refusals.py",
        "    return columns is not None and set(columns) <= set(NULLABLE_FETCH_COLUMNS)",
        "    return columns is not None",
        "test_only_credit_columns_make_a_credit_refusal",
        "tests/remediation/test_credit_refusals.py",
    ),
    Case(
        "wd2 d18: a fetched site is not asked again",
        REPO / "scripts/remediation/import_hero/credit_refusals.py",
        "if s not in fetched and is_credit_refusal(why)",
        "if is_credit_refusal(why)",
        "test_a_site_a_later_wave_fetched_is_not_asked_again",
        "tests/remediation/test_credit_refusals.py",
    ),
    Case(
        "wd2 d18: A5 refuses a bot uploader",
        REPO / "scripts/remediation/gallery_audit/attribution.py",
        "    if _BOT_NAME.search(user):",
        "    if False:",
        "test_a5_refuses_a_bot_account_as_the_author",
        "tests/remediation/test_gallery_attribution.py",
    ),
    Case(
        "wd2 d18: A5 refuses a file with no upload version",
        REPO / "scripts/remediation/gallery_audit/attribution.py",
        "    if not user:",
        "    if False:",
        "test_a5_refuses_a_file_with_no_upload_version",
        "tests/remediation/test_gallery_attribution.py",
    ),
    Case(
        "wd2 d18: A5 waits for the upload history",
        REPO / "scripts/remediation/gallery_audit/attribution.py",
        "    if not page.uploader_read:",
        "    if False:",
        "test_a_self_licensed_file_with_no_author_anywhere_waits_for_its_upload_history",
        "tests/remediation/test_gallery_attribution.py",
    ),
    Case(
        "wd2 d18: an earlier route beats A5",
        REPO / "scripts/remediation/gallery_audit/attribution.py",
        "        route_wikitext,\n        route_self_licensed,\n    ):",
        "        route_self_licensed,\n        route_wikitext,\n    ):",
        "test_an_earlier_route_beats_a5",
        "tests/remediation/test_gallery_attribution.py",
    ),
    Case(
        "wd2 d18: an own-work credit with no one named is A5",
        REPO / "scripts/remediation/gallery_audit/attribution.py",
        "    if not users and not _ANCHOR.search(credit):",
        "    if False:",
        "test_a5_takes_an_own_work_credit_that_names_no_one",
        "tests/remediation/test_gallery_attribution.py",
    ),
    Case(
        "wd2 d18: the plan stops on an unread history",
        REPO / "scripts/remediation/gallery_audit/attribution.py",
        "        if isinstance(found, NeedsUploader):",
        "        if False:",
        "test_a_plan_over_a_page_whose_history_was_not_read_stops",
        "tests/remediation/test_gallery_attribution.py",
    ),
    Case(
        "wd2 d18: a long history is refused",
        REPO / "scripts/remediation/gallery_audit/attribution.py",
        '    if "continue" in answer:',
        "    if False:",
        "test_a_history_longer_than_one_answer_is_refused",
        "tests/remediation/test_gallery_attribution.py",
    ),
    Case(
        "wd2 d18: the first version is the oldest",
        REPO / "scripts/remediation/gallery_audit/attribution.py",
        "    oldest = versions[-1]",
        "    oldest = versions[0]",
        "test_the_upload_history_is_read_oldest_first_and_only_where_a5_applies",
        "tests/remediation/test_gallery_attribution.py",
    ),
    Case(
        "wd2 d18: the history is read only where A5 applies",
        REPO / "scripts/remediation/gallery_audit/attribution.py",
        "        if isinstance(page, Page) and isinstance(resolve(page), NeedsUploader):",
        "        if isinstance(page, Page):",
        "test_the_upload_history_is_read_oldest_first_and_only_where_a5_applies",
        "tests/remediation/test_gallery_attribution.py",
    ),
    Case(
        "wd2 d18: the A5 evidence names the uploader",
        REPO / "scripts/remediation/gallery_audit/attribution.py",
        '    if found.rule == "A5":',
        "    if False:",
        "test_the_plan_writes_the_uploader_as_author_with_its_evidence",
        "tests/remediation/test_gallery_attribution.py",
    ),
    Case(
        "wd2 d18: only hero rows are listed for the swap",
        REPO / "scripts/remediation/gallery_audit/attribution.py",
        "    hero = {row.id: row for row in rows if row.is_hero}",
        "    hero = {row.id: row for row in rows}",
        "test_a_hero_row_that_stays_uncredited_is_listed_for_the_swap",
        "tests/remediation/test_gallery_attribution.py",
    ),
    Case(
        "wd2 d18: the scope is the licences that ask for an author",
        REPO / "scripts/remediation/gallery_audit/attribution.py",
        '{needs_attribution_sql("w.license")}',
        "w.license LIKE 'CC BY%'",
        "test_the_scope_is_every_licence_that_asks_for_an_author",
        "tests/remediation/test_gallery_attribution.py",
    ),
    Case(
        "wd2 d18: a run is dated",
        REPO / "scripts/remediation/gallery_audit/attribution.py",
        '    if not re.fullmatch(r"\\d{4}-\\d{2}-\\d{2}", date):',
        "    if False:",
        "test_a_run_of_2026_10_08_is_stamped_attribution_and_its_date",
        "tests/remediation/test_gallery_attribution.py",
    ),
    # -- a staged D57 site (O12, 2026-11-10): read by the research that names it and by the image
    #    INSERT lane's read, and by neither as a retired site
    Case(
        "wd2 d57: the research leaves a staged site its list names out",
        REPO / "scripts/remediation/candidate_search/population.py",
        "            scope = f\"({scope} OR {d57_staged_sql('u')})\"",
        "            pass",
        "test_the_research_reads_a_staged_d57_site_that_its_site_list_names",
        "tests/remediation/test_candidate_routes.py",
    ),
    Case(
        "wd2 d57: a population without a list reads the staged sites",
        REPO / "scripts/remediation/candidate_search/population.py",
        "    scope = \"u.scope_status IS DISTINCT FROM 'retired'\"",
        "    scope = f\"(u.scope_status IS DISTINCT FROM 'retired' OR {d57_staged_sql('u')})\"",
        "test_a_population_without_a_site_list_never_reads_a_staged_site",
        "tests/remediation/test_candidate_routes.py",
    ),
    Case(
        "wd2 d57: the credit lane reads a staged site",
        REPO / "scripts/remediation/candidate_search/population.py",
        '        if kind == RESEARCH:\n            scope = f"(',
        '        if True:\n            scope = f"(',
        "test_the_credit_lane_never_reads_a_staged_site",
        "tests/remediation/test_candidate_routes.py",
    ),
    Case(
        "wd2 d57: the insert lane's read holds the shown sites only",
        REPO / "scripts/remediation/import_hero/read.py",
        "IN_THE_READ = f\"(u.scope_status IS DISTINCT FROM 'retired' OR {d57_staged_sql('u')})\"",
        "IN_THE_READ = \"(u.scope_status IS DISTINCT FROM 'retired')\"",
        "test_the_read_holds_a_staged_site_with_the_shown_ones",
        "tests/remediation/test_import_hero_insert.py",
    ),
    Case(
        "wd2 d57: the insert lane's read holds every retired site with a reason",
        REPO / "scripts/remediation/import_hero/read.py",
        "IN_THE_READ = f\"(u.scope_status IS DISTINCT FROM 'retired' OR {d57_staged_sql('u')})\"",
        "IN_THE_READ = \"(u.scope_status IS DISTINCT FROM 'retired' OR u.scope_reason IS NOT NULL)\"",
        "test_a_staged_site_is_not_among_the_reads_retired_and_every_other_retired_site_is",
        "tests/remediation/test_import_hero_insert.py",
    ),
    Case(
        "wd2 d57: the read's sites are the shown ones",
        REPO / "scripts/remediation/import_hero/read.py",
        "   WHERE u.source_id = 'ancient_nerds' AND {IN_THE_READ}\n   ORDER BY u.id",
        "   WHERE u.source_id = 'ancient_nerds' AND u.scope_status IS DISTINCT FROM 'retired'\n"
        "   ORDER BY u.id",
        "test_the_read_holds_a_staged_site_with_the_shown_ones",
        "tests/remediation/test_import_hero_insert.py",
    ),
    Case(
        "wd2 d57: the read's image rows are the shown sites' only",
        REPO / "scripts/remediation/import_hero/read.py",
        "   WHERE u.source_id = 'ancient_nerds' AND {IN_THE_READ}\n   ORDER BY w.site_id, w.id",
        "   WHERE u.source_id = 'ancient_nerds' AND u.scope_status IS DISTINCT FROM 'retired'\n"
        "   ORDER BY w.site_id, w.id",
        "test_the_read_holds_a_staged_site_with_the_shown_ones",
        "tests/remediation/test_import_hero_insert.py",
    ),
    Case(
        "wd2 d57: a staged site is listed among the read's retired",
        REPO / "scripts/remediation/import_hero/read.py",
        "   WHERE u.source_id = 'ancient_nerds' AND NOT {IN_THE_READ}",
        "   WHERE u.source_id = 'ancient_nerds' AND u.scope_status = 'retired'",
        "test_a_staged_site_is_not_among_the_reads_retired_and_every_other_retired_site_is",
        "tests/remediation/test_import_hero_insert.py",
    ),
    Case(
        "wd2 d57: a site retired for another reason is planned a row",
        REPO / "scripts/remediation/import_hero/insert.py",
        '        if site is None:\n            out.append(Refusal(site_id, "retired", "the site is not in the read"))\n'
        "            continue\n        rows = state.rows.get(site_id, ())\n        d59 =",
        '        if False:\n            out.append(Refusal(site_id, "retired", "the site is not in the read"))\n'
        "            continue\n        rows = state.rows.get(site_id, ())\n        d59 =",
        "test_a_staged_site_of_the_read_gets_its_first_row_and_is_accepted_from_the_read_alone",
        "tests/remediation/test_import_hero_insert.py",
    ),
    # the same path from the read's own statements (`read` -> `insert-plan` -> `insert-accept`)
    Case(
        "wd2 d57: insert-plan refuses a staged site of production as retired",
        REPO / "scripts/remediation/import_hero/read.py",
        "IN_THE_READ = f\"(u.scope_status IS DISTINCT FROM 'retired' OR {d57_staged_sql('u')})\"",
        "IN_THE_READ = \"(u.scope_status IS DISTINCT FROM 'retired')\"",
        "test_a_staged_site_of_the_read_gets_its_first_row_and_is_accepted_from_the_read_alone",
        "tests/remediation/test_import_hero_insert.py",
    ),
    # -- the read says which of its sites is staged, and the 2025 import's join leaves those out:
    #    no image role judged the import's picture (Pella, Nan Madol: measured 2026-11-11)
    Case(
        "wd2 d57: the read marks no site staged",
        REPO / "scripts/remediation/import_hero/read.py",
        '{d57_staged_sql("u")} AS staged',
        "false AS staged",
        "test_a_staged_site_of_the_read_gets_its_first_row_and_is_accepted_from_the_read_alone",
        "tests/remediation/test_import_hero_insert.py",
    ),
    guard(
        "wd2 d57: a read that cannot say which site is staged is joined",
        REPO / "scripts/remediation/import_hero/read.py",
        "    if unmarked:",
        "test_a_read_that_cannot_say_which_site_is_staged_is_refused_where_the_join_asks",
        "tests/remediation/test_import_hero.py",
    ),
    guard(
        "wd2 d57: the 2025 import's join claims a staged site",
        REPO / "scripts/remediation/import_hero/plan.py",
        "        if sid in staged:",
        "test_the_join_claims_no_staged_site",
        "tests/remediation/test_import_hero.py",
    ),
    Case(
        "wd2 d57: a fetch over a read without claims joins the staged sites",
        REPO / "scripts/remediation/import_hero/run.py",
        "    state = ST.load_read(read_path)\n"
        "    claims = IH.join_import(state, IH.read_import(source), staged=RD.staged(data))",
        "    state = ST.load_read(read_path)\n"
        "    claims = IH.join_import(state, IH.read_import(source))",
        "test_a_fetch_in_a_run_that_holds_a_read_but_no_claims_gives_a_staged_site_nothing",
        "tests/remediation/test_import_hero.py",
    ),
    Case(
        "wd2 d57: a fetch that starts a wave joins the staged sites",
        REPO / "scripts/remediation/import_hero/run.py",
        "        claims = IH.join_import(state, IH.read_import(source), staged=RD.staged(data))",
        "        claims = IH.join_import(state, IH.read_import(source))",
        "test_a_fetch_that_starts_a_wave_joins_no_staged_site",
        "tests/remediation/test_import_hero.py",
    ),
    Case(
        "wd2 d57: a plan joins the read's staged sites",
        REPO / "scripts/remediation/import_hero/run.py",
        "    claims = IH.join_import(state, features, staged=RD.staged(data))",
        "    claims = IH.join_import(state, features)",
        "test_a_plan_over_the_read_joins_no_staged_site",
        "tests/remediation/test_import_hero.py",
    ),
]
CASES += WD2_CASES

# --------------------- the INSERT wave's files on the VPS, and the offsite copy's stray fetches
#                       (import_hero/transfer.py, 2026-11-11: code gaps images#6/#7, d57-insert#6)
TRANSFER = REPO / "scripts/remediation/import_hero/transfer.py"
IMPORT_HERO_RUN = REPO / "scripts/remediation/import_hero/run.py"
TRANSFER_TESTS = "tests/remediation/test_import_hero_transfer.py"
_SERVED_IF = (
    '        if status != 200 or content_type != "image/webp" or sha256 != entry["sha256"]:'
)
_TO_SEND = (
    "        to_send = list(files) if rehearse else "
    "[file for file in files if file.rel not in before]"
)
WD2_TRANSFER_CASES: list[Case] = [
    guard(
        "wd2 transfer: a name with a separator travels",
        TRANSFER,
        "        if illegal:",
        "test_a_name_that_cannot_travel_as_one_line_and_one_member_is_refused",
        TRANSFER_TESTS,
    ),
    guard(
        "wd2 transfer: a name a row already holds is sent",
        TRANSFER,
        "    if held:",
        "test_a_name_a_row_of_the_site_already_holds_is_refused_before_anything_is_sent",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer: a row of another site holds the name",
        TRANSFER,
        "        for row in state.rows.get(file.site_id, ())",
        "        for rows in state.rows.values()\n        for row in rows",
        "test_a_row_of_another_site_with_the_same_name_does_not_refuse",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer: a file at another size is sent",
        TRANSFER,
        "        elif hit[1] != file.size:",
        "        elif False:",
        "test_a_file_at_another_byte_count_than_its_row_is_refused",
        TRANSFER_TESTS,
    ),
    guard(
        "wd2 transfer: an unfit offsite file is sent",
        TRANSFER,
        "    if unfit:",
        "test_a_file_in_another_case_is_not_the_rows_file",
        TRANSFER_TESTS,
    ),
    guard(
        "wd2 transfer: other bytes on the VPS pass",
        TRANSFER,
        "        if other:",
        "test_a_name_production_holds_with_other_bytes_refuses_the_wave_and_is_never_overwritten",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer: a file that arrived is sent twice",
        TRANSFER,
        _TO_SEND,
        "        to_send = list(files)",
        "test_a_file_that_arrived_whole_on_an_earlier_call_is_not_sent_twice",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer: a rehearsal sends only what is missing",
        TRANSFER,
        _TO_SEND,
        "        to_send = [file for file in files if file.rel not in before]",
        "test_a_rehearsal_sends_the_whole_wave_into_a_scratch_directory_and_removes_it",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer: a rehearsal unpacks into the tree",
        TRANSFER,
        "        vps.unpack(remote_tar, scratch)",
        "        vps.unpack(remote_tar, vps.tree)",
        "test_a_rehearsal_sends_the_whole_wave_into_a_scratch_directory_and_removes_it",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer: a rehearsal leaves its scratch directory",
        TRANSFER,
        "        vps.remove(scratch)\n        vps.remove(remote_tar)",
        "        vps.remove(remote_tar)",
        "test_a_rehearsal_is_verified_in_its_scratch_directory",
        TRANSFER_TESTS,
    ),
    guard(
        "wd2 transfer: a file that arrived wrong passes",
        TRANSFER,
        "    if wrong:",
        "test_a_file_that_does_not_arrive_as_it_left_fails_the_transfer",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer: the tree is not asked after the unpack",
        TRANSFER,
        "        after = landed if rehearse else vps.in_production(rels)",
        "        after = landed if rehearse else local",
        "test_a_file_that_does_not_arrive_as_it_left_fails_the_transfer",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer: the scratch directory is not asked",
        TRANSFER,
        "        after = landed if rehearse else vps.in_production(rels)",
        "        after = local if rehearse else vps.in_production(rels)",
        "test_a_rehearsal_is_verified_in_its_scratch_directory",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer: the unpack replaces an existing file",
        TRANSFER,
        "-xkf {shlex.quote(remote_tar)}",
        "-xf {shlex.quote(remote_tar)}",
        "test_the_unpack_never_replaces_a_file_and_keeps_the_trees_modes",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer: the unpack runs under the login umask",
        TRANSFER,
        '    return f"umask 000 && tar -C',
        '    return f"tar -C',
        "test_the_unpack_never_replaces_a_file_and_keeps_the_trees_modes",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer: the tar's sha256 is not compared",
        TRANSFER,
        "        O.require_same_hash(name, sha256, O.remote_sha256(self.host, REMOTE_TMP, name))",
        "        O.remote_sha256(self.host, REMOTE_TMP, name)",
        "test_the_tar_is_unpacked_only_after_its_sha256_matched_on_the_vps",
        TRANSFER_TESTS,
    ),
    guard(
        "wd2 transfer: any path is removed",
        TRANSFER,
        '        if not path.startswith(REMOTE_PREFIX) or "/" in path[len(REMOTE_PREFIX) :]:',
        "test_only_a_scratch_path_of_the_transfer_is_ever_removed",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer: a path that climbs out of /tmp is removed",
        TRANSFER,
        '        if not path.startswith(REMOTE_PREFIX) or "/" in path[len(REMOTE_PREFIX) :]:',
        "        if not path.startswith(REMOTE_PREFIX):",
        "test_only_a_scratch_path_of_the_transfer_is_ever_removed",
        TRANSFER_TESTS,
    ),
    guard(
        "wd2 transfer: an answer nobody asked for is taken",
        TRANSFER,
        "    if unasked:",
        "test_an_answer_for_a_file_nobody_asked_about_is_refused",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer: production is asked on the host, not in the container",
        TRANSFER,
        "        return self._hashes(container_command(self.container, self.container_tree), rels)",
        "        return self._hashes(hash_script(self.tree), rels)",
        "test_production_is_asked_inside_the_api_container_with_the_names_on_stdin",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer: the hash script answers for a name that is no file",
        TRANSFER,
        'if [ -f "$f" ]; then sha256sum -- "$f"; fi;',
        'sha256sum -- "$f";',
        "test_the_hash_script_answers_for_the_files_that_exist_and_only_those",
        TRANSFER_TESTS,
    ),
    guard(
        "wd2 transfer: the record is written twice",
        IMPORT_HERO_RUN,
        "    if not rehearse and path.is_file():",
        "test_the_command_writes_the_record_once",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer: a rehearsal writes the transfer's record",
        IMPORT_HERO_RUN,
        "    path = run / (TR.REHEARSAL if rehearse else TR.RECORD)",
        "    path = run / TR.RECORD",
        "test_a_rehearsal_writes_its_own_record_and_never_the_transfers",
        TRANSFER_TESTS,
    ),
    guard(
        "wd2 transfer: a fetch into the offsite root",
        IMPORT_HERO_RUN,
        '    if (root / "images" / "wiki").is_dir():',
        "test_a_fetch_into_the_offsite_root_is_refused",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer: stdin goes through a text pipe",
        REPO / "scripts/remediation/offsite_sync.py",
        "    proc = subprocess.run(argv, input=stdin, capture_output=True",
        '    proc = subprocess.run(argv, input=stdin and stdin.replace(b"\\n", b"\\r\\n"), '
        "capture_output=True",
        "test_stdin_reaches_the_far_side_byte_for_byte",
        TRANSFER_TESTS,
    ),
    # -- served: each of the three conditions
    Case(
        "wd2 transfer served: any status passes",
        TRANSFER,
        _SERVED_IF,
        '        if content_type != "image/webp" or sha256 != entry["sha256"]:',
        "test_a_file_that_is_not_served_as_it_was_sent_is_a_problem",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer served: any content type passes",
        TRANSFER,
        _SERVED_IF,
        '        if status != 200 or sha256 != entry["sha256"]:',
        "test_a_file_that_is_not_served_as_it_was_sent_is_a_problem",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer served: any bytes pass",
        TRANSFER,
        _SERVED_IF,
        '        if status != 200 or content_type != "image/webp":',
        "test_a_file_that_is_not_served_as_it_was_sent_is_a_problem",
        TRANSFER_TESTS,
    ),
    guard(
        "wd2 transfer served: a rehearsal's record is asked",
        TRANSFER,
        '    if record.get("mode") != "transfer":',
        "test_a_rehearsals_record_is_no_proof_of_a_served_file",
        TRANSFER_TESTS,
    ),
    guard(
        "wd2 transfer served: a run without a transfer is asked",
        IMPORT_HERO_RUN,
        "    if not path.is_file():\n        raise IH.ImportHeroError(\n"
        '            f"{path} does not exist - `transfer --run-dir {run}` writes it, and only a "',
        "test_served_before_a_transfer_is_refused_by_name",
        TRANSFER_TESTS,
    ),
    # -- the offsite merge
    guard(
        "wd2 transfer merge: a file the tree holds is planned",
        TRANSFER,
        "    if tree == stray:",
        "test_only_the_bytes_production_serves_enter_the_tree",
        TRANSFER_TESTS,
    ),
    guard(
        "wd2 transfer merge: a file the VPS lacks enters the tree",
        TRANSFER,
        "    if production is None:",
        "test_only_the_bytes_production_serves_enter_the_tree",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer merge: bytes production does not serve enter the tree",
        TRANSFER,
        "    if production == stray:",
        "    if production is not None:",
        "test_only_the_bytes_production_serves_enter_the_tree",
        TRANSFER_TESTS,
    ),
    guard(
        "wd2 transfer merge: a stale stray file is not told from a foreign one",
        TRANSFER,
        "    if production == tree:",
        "test_only_the_bytes_production_serves_enter_the_tree",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer merge: a name in another case is written over",
        TRANSFER,
        "            elif name.casefold() in other_case:",
        "            elif False:",
        "test_a_name_the_tree_holds_in_another_case_is_left_alone",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer merge: every folder beside the tree is a site's",
        TRANSFER,
        "for s, names in pilot.build_tree(stray).items() if SHARD.fullmatch(s)}",
        "for s, names in pilot.build_tree(stray).items()}",
        "test_the_merge_plan_reads_the_site_folders_beside_the_tree_and_asks_production",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer merge: production is asked about every stray file",
        TRANSFER,
        'if "outcome" not in row and row["tree_sha256"] != row["sha256"]',
        'if "outcome" not in row',
        "test_production_is_not_asked_about_a_file_the_tree_already_holds",
        TRANSFER_TESTS,
    ),
    guard(
        "wd2 transfer merge: every stray file is copied",
        TRANSFER,
        '        if row["outcome"] not in (COPY, REPLACE):',
        "test_the_merge_copies_what_production_serves_and_leaves_everything_else",
        TRANSFER_TESTS,
    ),
    guard(
        "wd2 transfer merge: a copy that differs from the plan is swapped in",
        TRANSFER,
        '        if copied != row["sha256"]:',
        "test_a_stray_file_that_changed_since_the_plan_is_not_merged",
        TRANSFER_TESTS,
    ),
    guard(
        "wd2 transfer merge: the tree is merged into itself",
        TRANSFER,
        "    if stray.resolve() == root.resolve():",
        "test_the_tree_is_not_merged_into_itself",
        TRANSFER_TESTS,
    ),
    guard(
        "wd2 transfer merge: an applied merge is recorded twice",
        IMPORT_HERO_RUN,
        "    if apply and path.is_file():",
        "test_the_merge_command_plans_without_apply_and_records_an_apply_once",
        TRANSFER_TESTS,
    ),
    Case(
        "wd2 transfer merge: a plan is applied",
        IMPORT_HERO_RUN,
        "    merged = TR.merge_apply(stray, root, rows) if apply else 0",
        "    merged = TR.merge_apply(stray, root, rows)",
        "test_the_merge_command_plans_without_apply_and_records_an_apply_once",
        TRANSFER_TESTS,
    ),
]
CASES += WD2_TRANSFER_CASES

# ------------------------------------------------------ the WD1 structured-field lane (2026-09-26)
FIELDS = REPO / "scripts/remediation/fields"
FIELDS_LANE_TESTS = "tests/remediation/test_mechanical_fields_lane.py"
FIELDS_ANSWER_TESTS = "tests/remediation/test_fields_answers.py"
FIELDS_CLASSIFY_TESTS = "tests/remediation/test_fields_classify.py"
FIELDS_HANDOFF_TESTS = "tests/remediation/test_fields_handoff.py"
FIELDS_PLAN_TESTS = "tests/remediation/test_fields_plan.py"

#: What the mechanical writer gained for WD1 (a column a lane may empty, the coordinate types, site
#: invariants) and WD1's own guards (the answer checks, the identity rule, the write plan's
#: refusals, the step gate). Every label starts with "wd1:", so the list runs on its own:
#: `mutation_sweep.py wd1:`.
WD1_CASES: list[Case] = [
    guard(
        "wd1: plan-side NULL to NULL is no change",
        APPLY,
        "    if r.old_value is None and r.new_value is None:",
        "test_null_to_null_is_no_change",
        FIELDS_LANE_TESTS,
    ),
    guard(
        "wd1: plan-side an emptied cell owns no value",
        APPLY,
        "    if lane_value is None:",
        "test_an_emptied_owned_cell_owns_no_value",
        FIELDS_LANE_TESTS,
    ),
    guard(
        "wd1: plan-side a double is read as a number",
        APPLY,
        '    if cell.sql_type == "double precision":',
        "test_a_double_is_compared_as_a_number",
        FIELDS_LANE_TESTS,
    ),
    guard(
        "wd1: guard 2 refuses NULL where a column does not clear",
        APPLY,
        "        if not cell.clears:",
        "test_guard_2_lets_a_clearing_column_end_in_null",
        FIELDS_LANE_TESTS,
    ),
    Case(
        "wd1: site invariants run on the write only",
        APPLY,
        "    for invariant in () if rollback else lane.site_invariants:",
        "    for invariant in lane.site_invariants:",
        "test_the_site_invariants_run_after_the_write_and_only_on_the_write",
        FIELDS_LANE_TESTS,
    ),
    Case(
        "wd1: site invariants are rendered",
        APPLY,
        "    for invariant in () if rollback else lane.site_invariants:",
        "    for invariant in ():",
        "test_the_site_invariants_run_after_the_write_and_only_on_the_write",
        FIELDS_LANE_TESTS,
    ),
    Case(
        "wd1: every invariant gets its probe",
        APPLY,
        "    for invariant in lane.site_invariants:\n        # the first planned cell",
        "    for invariant in ():\n        # the first planned cell",
        "test_each_invariant_gets_a_probe_that_breaks_it",
        FIELDS_LANE_TESTS,
    ),
    guard(
        "wd1: a site invariant's message is checked",
        LANE,
        "        if not _SAYS.match(self.says):",
        "test_a_site_invariant_is_checked_before_it_is_spliced",
        FIELDS_LANE_TESTS,
    ),
    guard(
        "wd1: site invariants belong to a cell lane",
        LANE,
        "            if self.site_invariants:",
        "test_a_site_invariant_is_checked_before_it_is_spliced",
        FIELDS_LANE_TESTS,
    ),
    guard(
        "wd1: answers rest on two families",
        FIELDS / "answers.py",
        "    if len(quotes) < rule.min_quotes or len(families) < rule.min_families:",
        "test_keep_and_replace_rest_on_two_families",
        FIELDS_ANSWER_TESTS,
    ),
    guard(
        "wd1: a replaced point moves more than a kilometre",
        FIELDS / "answers.py",
        "    if answer.decision == REPLACE and distance <= same:",
        "test_replace_moves_more_than_a_kilometre",
        FIELDS_ANSWER_TESTS,
    ),
    guard(
        "wd1: a coarse coordinate quote cannot place a site",
        FIELDS / "answers.py",
        "    if step > MAX_GRID * (1 + 1e-9):",
        "test_a_coarse_quote_is_read_within_its_own_digits",
        FIELDS_ANSWER_TESTS,
    ),
    guard(
        "wd1: a period quote carries a date",
        FIELDS / "answers.py",
        "        if not dated(quote):",
        "test_every_quote_carries_a_date",
        FIELDS_ANSWER_TESTS,
    ),
    guard(
        "wd1: a type is quoted by its word",
        FIELDS / "answers.py",
        "    if not any(holds_stem(quote, stem) for quote in texts for stem in stems):",
        "test_a_type_that_is_not_canonical_or_not_quoted_is_refused",
        FIELDS_ANSWER_TESTS,
    ),
    guard(
        "wd1: a source_url is quoted from its own page",
        FIELDS / "answers.py",
        "    if not any(_page_of(url) == value for url, _ in answer.quotes):",
        "test_what_a_source_url_value_may_not_be",
        FIELDS_ANSWER_TESTS,
    ),
    Case(
        "wd1: a container puts the item in doubt",
        FIELDS / "classify.py",
        "    return Identity(bool(containers) and not held, containers)",
        "    return Identity(False, containers)",
        "test_a_container_that_holds_no_stored_type_puts_the_item_in_doubt",
        FIELDS_CLASSIFY_TESTS,
    ),
    guard(
        "wd1: a specific class speaks before a generic one",
        FIELDS / "classify.py",
        "    if specific:\n        labels = ",
        "test_a_generic_type_beside_a_specific_class_is_a_downgrade",
        FIELDS_CLASSIFY_TESTS,
    ),
    guard(
        "wd1: a section redirect is a conflict",
        FIELDS / "classify.py",
        '        if record["fragment"]:',
        "test_what_makes_an_article_a_conflict",
        FIELDS_CLASSIFY_TESTS,
    ),
    guard(
        "wd1: the harvest and the stored export are one state",
        FIELDS / "classify.py",
        "        if not _agrees(site, row):",
        "test_a_harvest_and_an_export_of_different_states_are_refused",
        FIELDS_CLASSIFY_TESTS,
    ),
    guard(
        "wd1: a quote that is not found does not count",
        FIELDS / "handoff.py",
        "            if failed:",
        "test_a_quote_not_on_its_page_is_asked_again",
        FIELDS_HANDOFF_TESTS,
    ),
    guard(
        "wd1: the import refuses an edited prompt",
        FIELDS / "handoff.py",
        '            if OH.prompt_sha256(prompt) != line["prompt_sha256"]:',
        "test_an_edited_prompt_is_refused_at_import",
        FIELDS_HANDOFF_TESTS,
    ),
    Case(
        "wd1: an exhausted point is held, not cleared",
        FIELDS / "handoff.py",
        '            elif field == "coordinates" or not rule.clearable:\n                outcome = A.UNRESOLVED',
        "            elif False:\n                outcome = A.UNRESOLVED",
        "test_after_the_last_round_a_field_is_cleared_and_a_point_held",
        FIELDS_HANDOFF_TESTS,
    ),
    guard(
        "wd1: a point that crosses a border is held",
        FIELDS / "plan.py",
        '            if not country["agrees"]:',
        "test_a_point_that_crosses_a_border_is_held",
        FIELDS_PLAN_TESTS,
    ),
    guard(
        "wd1: a decision about another value is refused",
        FIELDS / "plan.py",
        "        if current_text != stored_text:",
        "test_a_decision_about_another_value_is_refused",
        FIELDS_PLAN_TESTS,
    ),
    guard(
        "wd1: a start after the end is refused",
        FIELDS / "plan.py",
        "            if new is not None and end is not None and int(end) != 0 and int(new) > int(end):",
        "test_a_start_after_the_end_is_refused",
        FIELDS_PLAN_TESTS,
    ),
    Case(
        "wd1: a zero end is no end",
        FIELDS / "plan.py",
        "end is not None and int(end) != 0 and int(new) > int(end):",
        "end is not None and int(new) > int(end):",
        "test_a_zero_end_is_no_end",
        FIELDS_PLAN_TESTS,
    ),
    Case(
        "wd1: a label follows its start",
        FIELDS / "plan.py",
        '    elif label != live["period_name"]:',
        "    elif False:",
        "test_a_label_follows_an_unchanged_start",
        FIELDS_PLAN_TESTS,
    ),
    guard(
        "wd1: a step waits for the one before it",
        FIELDS / "plan.py",
        '    if not accepted.exists():\n        raise PlanError(f"step {step - 1} is not accepted',
        "test_a_step_waits_for_the_one_before_it",
        FIELDS_PLAN_TESTS,
    ),
    guard(
        "wd1: a deviation refuses the step",
        FIELDS / "plan.py",
        "    if found:",
        "test_any_deviation_refuses_the_step",
        FIELDS_PLAN_TESTS,
    ),
    guard(
        "wd1: a stacked point is a conflict",
        FIELDS / "classify.py",
        "    if stacked:",
        "test_a_stacked_point_is_a_conflict_whatever_the_witnesses",
        FIELDS_CLASSIFY_TESTS,
    ),
    Case(
        "wd1: a retired site stacks nothing",
        FIELDS / "classify.py",
        '        if row["scope_status"] != "retired"\n    )',
        "    )",
        "test_a_point_another_live_site_holds_is_stacked",
        FIELDS_CLASSIFY_TESTS,
    ),
    Case(
        "wd1: a flag asks its field",
        FIELDS / "classify.py",
        "        return self.status in ASKED or bool(self.flags)",
        "        return self.status in ASKED",
        "test_a_flag_asks_a_field_the_machine_confirms",
        FIELDS_CLASSIFY_TESTS,
    ),
    guard(
        "wd1: the seeds file must exist",
        FIELDS / "classify.py",
        '    if not path.exists():\n        raise ClassifyError(f"{path} is missing - run `seeds.py',
        "test_the_seeds_must_be_there_and_well_formed",
        FIELDS_CLASSIFY_TESTS,
    ),
    guard(
        "wd1: a seed names a WD1 field",
        FIELDS / "classify.py",
        '        if tuple(seed) != SEED_KEYS or seed["field"] not in FIELDS:',
        "test_the_seeds_must_be_there_and_well_formed",
        FIELDS_CLASSIFY_TESTS,
    ),
    guard(
        "wd1: an empty source_url is asked",
        FIELDS / "classify.py",
        "    if kind == H.URL_NONE:",
        "test_no_url_is_asked_for_and_a_search_url_is_a_conflict",
        FIELDS_CLASSIFY_TESTS,
    ),
    guard(
        "wd1: a stale url record is refused",
        FIELDS / "harvest.py",
        '    if record["source_url"] != site["source_url"]:\n        raise HarvestError(',
        "test_a_record_of_another_url_is_asked_again_and_never_read",
        "tests/remediation/test_fields_harvest.py",
    ),
    guard(
        "wd1: a stale url record is asked again",
        FIELDS / "harvest.py",
        '        if record["source_url"] != site["source_url"]:\n            return True',
        "test_a_record_of_another_url_is_asked_again_and_never_read",
        "tests/remediation/test_fields_harvest.py",
    ),
    guard(
        "wd1: a canary is no seed",
        FIELDS / "seeds.py",
        '        if (str(row["site_id"]), str(row["field"])) in planted:',
        "test_a_counted_wrong_verdict_on_a_wd1_field_is_a_seed",
        "tests/remediation/test_fields_seeds.py",
    ),
    guard(
        "wd1: B13 takes only its two reasons",
        FIELDS / "seeds.py",
        '        if row["reason"] not in WRONG_BOTH_REASONS:',
        "test_only_the_two_open_reasons_are_seeds",
        "tests/remediation/test_fields_seeds.py",
    ),
    Case(
        "wd1: a part takes only its own sites",
        FIELDS / "classify.py",
        '        lines = [line for line in lines if in_conflict_part(line) == (part == "conflict")]',
        "        lines = list(lines)",
        "test_the_two_parts_split_the_sites_by_conflict_or_flag",
        FIELDS_CLASSIFY_TESTS,
    ),
    guard(
        "wd1: the prompt shows a flag",
        FIELDS / "handoff.py",
        '        if status["flags"]:',
        "test_a_flag_and_an_empty_field_are_shown",
        FIELDS_HANDOFF_TESTS,
    ),
    # the review's fixes (2026-09-26)
    guard(
        "wd1: a period quote states the value",
        FIELDS / "answers.py",
        "    if not any(states_year(quote, year) for _, quote in answer.quotes):",
        "test_a_quote_states_the_value_itself",
        FIELDS_ANSWER_TESTS,
    ),
    Case(
        "wd1: a type stem begins a word",
        FIELDS / "answers.py",
        'return re.search(r"(?<!\\w)" + re.escape(stem), fold(',
        "return re.search(re.escape(stem), fold(",
        "test_a_type_word_is_read_where_a_word_begins",
        FIELDS_ANSWER_TESTS,
    ),
    guard(
        "wd1: a source_url value is written as sent",
        FIELDS / "answers.py",
        "    if C.url_form(value) != value:",
        "test_a_value_is_written_percent_encoded_and_without_a_fragment",
        FIELDS_ANSWER_TESTS,
    ),
    guard(
        "wd1: a source_url value is no section link",
        FIELDS / "answers.py",
        "    if fragment:",
        "test_a_value_is_written_percent_encoded_and_without_a_fragment",
        FIELDS_ANSWER_TESTS,
    ),
    Case(
        "wd1: a quote URL is compared in its sent form",
        FIELDS / "answers.py",
        "    return C.url_form(Q.canonical_url(url)[0])",
        "    return Q.canonical_url(url)[0]",
        "test_a_quote_on_the_value_s_page_may_spell_its_url_either_way",
        FIELDS_ANSWER_TESTS,
    ),
    Case(
        "wd1: a name without a distinctive word is read whole",
        FIELDS / "classify.py",
        "    return any(_has_phrase(phrase, hay) for phrase in name_phrases(name))",
        "    return False",
        "test_names_it_reads_a_name_without_a_distinctive_word_whole",
        FIELDS_CLASSIFY_TESTS,
    ),
    guard(
        "wd1: a name's generic frame is dropped",
        FIELDS / "classify.py",
        "    if len(core) >= 2 and core != words:",
        "test_names_it_reads_a_name_without_its_generic_frame",
        FIELDS_CLASSIFY_TESTS,
    ),
    Case(
        "wd1: a one-word core names nothing",
        FIELDS / "classify.py",
        "    if len(core) >= 2 and core != words:",
        "    if core != words:",
        "test_names_it_reads_a_name_without_its_generic_frame",
        FIELDS_CLASSIFY_TESTS,
    ),
    Case(
        "wd1: the same page reads the percent-encoding",
        FIELDS / "classify.py",
        'return host, unquote(parts.path).rstrip("/") or "/", unquote(parts.query)',
        'return host, parts.path.rstrip("/") or "/", parts.query',
        "test_a_percent_encoded_url_is_the_same_page",
        FIELDS_CLASSIFY_TESTS,
    ),
    guard(
        "wd1: a stored section link is a conflict",
        FIELDS / "classify.py",
        "    if urlsplit(url).fragment:",
        "test_a_stored_section_link_is_a_conflict",
        FIELDS_CLASSIFY_TESTS,
    ),
    guard(
        "wd1: one witness confirms nothing",
        FIELDS / "classify.py",
        "    if len(witnesses) == 1:",
        "test_one_witness_confirms_nothing",
        FIELDS_CLASSIFY_TESTS,
    ),
    guard(
        "wd1: a pilot draws from the asked sites only",
        FIELDS / "classify.py",
        "    if size > len(asked):",
        "test_a_pilot_is_a_seeded_sample_of_asked_sites",
        FIELDS_CLASSIFY_TESTS,
    ),
    Case(
        "wd1: a part without its pilot drops the pilot's sites",
        FIELDS / "classify.py",
        '        lines = [line for line in lines if line["site_id"] not in taken]',
        "        lines = list(lines)",
        "test_a_part_without_its_pilot_is_disjoint_from_it",
        FIELDS_CLASSIFY_TESTS,
    ),
    guard(
        "wd1: a transient fetch failure is forgotten",
        FIELDS / "handoff.py",
        '        if meta_path.exists() and transient(json.loads(meta_path.read_text(encoding="utf-8"))):',
        "test_a_transient_failure_is_fetched_again_before_the_next_import",
        FIELDS_HANDOFF_TESTS,
    ),
    Case(
        "wd1: a server error is transient",
        FIELDS / "handoff.py",
        "    return status is None or int(status) == 429 or int(status) >= 500",
        "    return status is None",
        "test_a_transient_failure_is_fetched_again_before_the_next_import",
        FIELDS_HANDOFF_TESTS,
    ),
    guard(
        "wd1: an unreadable-only exhaustion is held",
        FIELDS / "handoff.py",
        '            if tries[-1]["unreadable"] and (not rule.clearable or field != "coordinates"):',
        "test_a_field_whose_pages_cannot_be_read_is_held_not_cleared",
        FIELDS_HANDOFF_TESTS,
    ),
    Case(
        "wd1: a refuted quote is not unreadable",
        FIELDS / "handoff.py",
        "                blind = all(_unreadable_quote(r, pages) for r in failed)",
        "                blind = True",
        "test_a_quote_that_is_not_there_still_clears",
        FIELDS_HANDOFF_TESTS,
    ),
    guard(
        "wd1: a counted answer must still count",
        FIELDS / "handoff.py",
        '            if (attempt["round"], site, field) in before and not attempt["counted"]:',
        "test_an_answer_that_counted_must_still_count",
        FIELDS_HANDOFF_TESTS,
    ),
    guard(
        "wd1: a re-ask never names a counted field",
        FIELDS / "handoff.py",
        "    if stale:",
        "test_a_re_ask_never_names_a_field_with_a_counted_answer",
        FIELDS_HANDOFF_TESTS,
    ),
    guard(
        "wd1: a re-ask shows why the answer failed",
        FIELDS / "handoff.py",
        "        if field in notes:",
        "test_a_re_ask_says_why_the_earlier_answer_did_not_count",
        FIELDS_HANDOFF_TESTS,
    ),
    Case(
        "wd1: the latest counted answer decides",
        FIELDS / "handoff.py",
        "            chosen = counted[-1]",
        "            chosen = counted[0]",
        "test_when_two_rounds_count_the_latest_decides",
        FIELDS_HANDOFF_TESTS,
    ),
    guard(
        "wd1: a pilot waits for every re-ask",
        FIELDS / "handoff.py",
        '    if reask["fields"]:\n        waiting = sum(',
        "test_a_pilot_is_reported_when_every_field_is_decided",
        FIELDS_HANDOFF_TESTS,
    ),
    guard(
        "wd1: a country above its rate stops the pilot",
        FIELDS / "handoff.py",
        '        if figures["fields"] >= PILOT_MIN_FIELDS and figures[gated] > max_country:',
        "test_a_country_above_its_rate_stops_the_part",
        FIELDS_HANDOFF_TESTS,
    ),
    Case(
        "wd1: the wave lists held fields",
        FIELDS / "plan.py",
        '        if d["decision"] in (A.UNRESOLVED, HO.HELD)',
        '        if d["decision"] in (A.UNRESOLVED,)',
        "test_the_wave_lists_every_held_field",
        FIELDS_PLAN_TESTS,
    ),
    guard(
        "wd1: an edited wave is refused",
        FIELDS / "plan.py",
        "    if _sha256_text(path) != pin:",
        "test_an_edited_wave_is_refused",
        FIELDS_PLAN_TESTS,
    ),
    guard(
        "wd1: a step holds at most 100 sites",
        FIELDS / "plan.py",
        "    if len(sites) > STEP_SITES:",
        "test_a_step_holds_at_most_a_hundred_sites",
        FIELDS_PLAN_TESTS,
    ),
    guard(
        "wd1: a held field is refused",
        FIELDS / "plan.py",
        '        if decision["decision"] == HO.HELD:',
        "test_a_held_field_is_neither_written_nor_cleared",
        FIELDS_PLAN_TESTS,
    ),
    Case(
        "wd1: a point is written whole",
        FIELDS / "plan.py",
        "            broken = [v for v in group if not v.ok]",
        "            broken = []",
        "test_a_point_is_written_whole_or_not_at_all",
        FIELDS_PLAN_TESTS,
    ),
    guard(
        "wd1: a start is written only with its label",
        FIELDS / "plan.py",
        "    if not named.ok and started:",
        "test_a_start_is_written_only_with_its_label",
        FIELDS_PLAN_TESTS,
    ),
    Case(
        "wd1: a source_url value's own page is collected",
        FIELDS / "handoff.py",
        '            and a["field"] == "source_url"\n            and a["answer"]["decision"] in (A.KEEP, A.REPLACE)\n        }',
        "            and False\n        }",
        "test_a_value_is_fetched_itself_however_its_quotes_spell_it",
        FIELDS_HANDOFF_TESTS,
    ),
    guard(
        "wd1: the hand-off waits for every step",
        FIELDS / "plan.py",
        '        if not accepted.exists():\n            raise PlanError(f"step {number} is not accepted',
        "test_the_hand_off_lists_what_the_accepted_steps_wrote",
        FIELDS_PLAN_TESTS,
    ),
]
CASES += WD1_CASES


# ------------------------------------------------------ lane WD3 (2026-10-01): the one-family rule
WD3_TESTS = "tests/remediation/test_fields_wd3.py"

#: What lane WD3 added to WD1's package: the rule switch and its pin, the one-quote answer and the
#: sources it refuses, the fill-only write plan, the population and WD1's records it reads, the lane's
#: own identity, the owner list. Every label starts with "wd3:", so the list runs on its own:
#: `mutation_sweep.py wd3:`.
WD3_CASES: list[Case] = [
    Case(
        "wd3: one quote from one source suffices",
        FIELDS / "rule.py",
        'ONE_FAMILY = Rule("one-family", "wd3", 1, 1, FORBIDDEN_FAMILIES, False, True)',
        'ONE_FAMILY = Rule("one-family", "wd3", 2, 2, FORBIDDEN_FAMILIES, False, True)',
        "test_one_quote_from_one_source_suffices",
        WD3_TESTS,
    ),
    guard(
        "wd3: a run's rule is pinned",
        FIELDS / "rule.py",
        "    if existing.exists() and read_rule(run) != rule:",
        "test_the_rule_is_pinned_in_the_run_s_file",
        WD3_TESTS,
    ),
    guard(
        "wd3: the project's pages and mirrors are no source",
        FIELDS / "answers.py",
        "    if families & rule.forbidden_families:",
        "test_the_project_s_own_pages_and_wikipedia_mirrors_are_no_source",
        WD3_TESTS,
    ),
    Case(
        "wd3: a clear is no answer",
        FIELDS / "answers.py",
        "    return DECISIONS[field] if rule.clearable else FILL_DECISIONS",
        "    return DECISIONS[field]",
        "test_a_field_nobody_can_source_is_unresolved_never_clear",
        WD3_TESTS,
    ),
    Case(
        "wd3: an exhausted field is unresolved, not cleared",
        FIELDS / "handoff.py",
        '            elif field == "coordinates" or not rule.clearable:',
        '            elif field == "coordinates":',
        "test_an_exhausted_field_is_unresolved_never_cleared",
        WD3_TESTS,
    ),
    Case(
        "wd3: an unreadable point is held",
        FIELDS / "handoff.py",
        '            if tries[-1]["unreadable"] and (not rule.clearable or field != "coordinates"):',
        '            if tries[-1]["unreadable"] and field != "coordinates":',
        "test_a_point_whose_pages_cannot_be_read_is_held_under_wd3_and_unresolved_under_wd1",
        WD3_TESTS,
    ),
    guard(
        "wd3: the pilot stops on unreadable pages",
        FIELDS / "handoff.py",
        "    if overall[gated] > max_rate:",
        "test_a_checker_that_cannot_read_what_the_agents_cite_stops_the_run",
        WD3_TESTS,
    ),
    guard(
        "wd3: a field not open is never replaced",
        FIELDS / "plan.py",
        '            if under.fill_only and field not in line["open"]:',
        "test_a_field_the_question_did_not_name_open_is_never_replaced",
        WD3_TESTS,
    ),
    guard(
        "wd3: a clear is refused per cell",
        FIELDS / "plan.py",
        '            if decision["decision"] == A.CLEAR:',
        "test_a_clear_is_refused",
        WD3_TESTS,
    ),
    guard(
        "wd3: an unresolved field is listed, not written",
        FIELDS / "plan.py",
        '        if action == A.UNRESOLVED and field != "coordinates":',
        "test_an_unresolved_field_of_any_kind_is_listed_and_not_written",
        WD3_TESTS,
    ),
    guard(
        "wd3: a label only beside a written start",
        FIELDS / "plan.py",
        "    if under.asks_open_fields and not started:",
        "test_a_label_that_disagrees_with_its_start_is_not_rewritten",
        WD3_TESTS,
    ),
    guard(
        "wd3: the wave refuses a clear",
        FIELDS / "plan.py",
        '    if not rule.clearable and any(d["decision"] == A.CLEAR for d in decisions):',
        "test_a_clear_decision_refuses_the_wave",
        WD3_TESTS,
    ),
    Case(
        "wd3: a label alone is no wave site",
        FIELDS / "plan.py",
        "    if rule.asks_open_fields:\n        return False",
        "    if False:\n        return False",
        "test_a_site_whose_only_flaw_is_its_label_is_no_wave_site",
        WD3_TESTS,
    ),
    guard(
        "wd3: a wave is read under its own stage",
        FIELDS / "plan.py",
        "    if rule.stage != stage:",
        "test_a_wave_is_not_read_as_the_other_stage",
        WD3_TESTS,
    ),
    guard(
        "wd3: a sourced field is not asked",
        FIELDS / "population.py",
        "        if verdict in (A.KEEP, A.REPLACE):",
        "test_a_value_with_a_sourced_decision_that_is_empty_is_listed_and_not_asked",
        WD3_TESTS,
    ),
    guard(
        "wd3: a cell WD1 decided twice is refused",
        FIELDS / "population.py",
        "            if cell in decisions:",
        "test_a_cell_two_runs_decided_is_refused",
        WD3_TESTS,
    ),
    guard(
        "wd3: WD1's steps are all accepted",
        FIELDS / "population.py",
        "        if not accepted.exists():",
        "test_a_step_that_is_not_accepted_is_refused",
        WD3_TESTS,
    ),
    guard(
        "wd3: WD1's held pairs are its waves'",
        FIELDS / "population.py",
        "        if listed.get(run) != wanted:",
        "test_a_run_whose_held_fields_its_waves_do_not_list_is_refused",
        WD3_TESTS,
    ),
    guard(
        "wd3: a run is built once",
        FIELDS / "population.py",
        '    if (out / "ROUNDS.jsonl").exists():',
        "test_a_run_that_was_asked_is_not_built_again",
        WD3_TESTS,
    ),
    Case(
        "wd3: the lane's stamp is its own",
        LANE,
        '        run_stamp=f"{wave}_fields-{stage}-s{step:03d}",',
        '        run_stamp=f"{wave}_fields-wd1-s{step:03d}",',
        "test_the_two_stages_never_share_a_stamp_a_table_or_a_directory",
        WD3_TESTS,
    ),
    Case(
        "wd3: the lane's directory is its own",
        LANE,
        '        out_dir_name=f"{FIELDS_ROOTS[stage]}/{wave}/s{step:03d}",',
        "        out_dir_name=f\"{FIELDS_ROOTS['wd1']}/{wave}/s{step:03d}\",",
        "test_the_two_stages_never_share_a_stamp_a_table_or_a_directory",
        WD3_TESTS,
    ),
    guard(
        "wd3: the owner list is final without pending",
        FIELDS / "owner_list.py",
        "    if final and pending:",
        "test_the_list_is_written_and_final_only_without_pending",
        WD3_TESTS,
    ),
    guard(
        "wd3: a refusal is listed with its reason",
        FIELDS / "owner_list.py",
        '    if cell.get("refused"):',
        "test_what_stays_open_is_listed_with_its_reason",
        WD3_TESTS,
    ),
    guard(
        "wd3: a settled wave's silence is listed",
        FIELDS / "owner_list.py",
        "    if settled:",
        "test_a_replace_that_a_settled_wave_neither_wrote_nor_refused_is_listed",
        WD3_TESTS,
    ),
    guard(
        "wd3: a stored value is never replaced",
        FIELDS / "plan.py",
        "        if under.fill_only and current_text is not None and current_text.strip():",
        "test_a_stored_value_is_never_replaced_only_an_empty_field_is_filled",
        WD3_TESTS,
    ),
    guard(
        "wd3: another lane's sourced point is not open",
        FIELDS / "population.py",
        "            if journal_sourced_point(stored, last_point_write):",
        "test_a_point_a_journalled_lane_sourced_is_not_open_whatever_wd1_decided",
        WD3_TESTS,
    ),
    guard(
        "wd3: a scheme-less Wayback copy is unwrapped",
        FIELDS / "answers.py",
        '    if host == "web.archive.org":',
        "test_a_wayback_copy_counts_as_its_original_with_or_without_a_scheme",
        WD3_TESTS,
    ),
    guard(
        "wd3: an unresolved answered outright is tallied",
        FIELDS / "handoff.py",
        '            if d["via"] == COUNTED:',
        "test_a_pilot_of_lazy_unresolved_answers_where_a_source_exists_stops",
        WD3_TESTS,
    ),
]
CASES += WD3_CASES


# ------------------------------------ lane wd5 (2026-10-08): the combined re-check of D10, D12, D19
WD5_TESTS = "tests/remediation/test_fields_wd5.py"
FIELD_PROV = MECHANICAL / "field_prov.py"
FIELD_PROV_TESTS = "tests/remediation/test_mechanical_field_prov.py"
BCASES_CLASSIFY = REPO / "scripts/remediation/bcases/classify.py"
OWNER_LIST = FIELDS / "owner_list.py"

#: What lane wd5 added: the BP reader of `answers.py`, the recheck rule and its stage, the population
#: of the values no source stands behind, the plan that replaces such a value and withdraws one it
#: cannot source, the coast guard of `country_after_move`, the owner list's two fixes, and the
#: provenance markers of a period and a point. Every label starts with "wd5:", so the list runs on
#: its own: `mutation_sweep.py wd5:`.
WD5_CASES: list[Case] = [
    # -- the BP reader
    guard(
        "wd5: a BP quote states its year",
        FIELDS / "answers.py",
        "    if states_bp(quote, year):",
        "test_years_ago_and_bp_state_a_year",
        FIELDS_ANSWER_TESTS,
    ),
    Case(
        "wd5: a quote without a unit states nothing",
        FIELDS / "answers.py",
        '    (r"years?\\s+ago\\b", 1),',
        '    (r"years?\\b", 1),',
        "test_a_quote_without_a_unit_states_nothing",
        FIELDS_ANSWER_TESTS,
    ),
    Case(
        "wd5: a BP date has the gap between 1950 and now as its floor",
        FIELDS / "answers.py",
        "max(BP_FLOOR, min(int(unit), int(age) // BP_SHARE))",
        "min(int(unit), int(age) // BP_SHARE)",
        "test_a_precise_number_still_has_the_gap_between_1950_and_now",
        FIELDS_ANSWER_TESTS,
    ),
    guard(
        "wd5: older than 6,450 BP is the first bucket",
        FIELDS / "answers.py",
        "        if BP_PRESENT - stated > BP_BUCKET_AGE and year == edge:",
        "test_a_number_older_than_6450_bp_states_the_edge_of_the_first_bucket",
        FIELDS_ANSWER_TESTS,
    ),
    Case(
        "wd5: the bucket edge is only the edge year",
        FIELDS / "answers.py",
        "        if BP_PRESENT - stated > BP_BUCKET_AGE and year == edge:",
        "        if BP_PRESENT - stated > BP_BUCKET_AGE and year <= edge:",
        "test_the_bucket_edge_is_stated_only_for_that_year",
        FIELDS_ANSWER_TESTS,
    ),
    guard(
        "wd5: a period word is the recheck's answer, not WD3's",
        FIELDS / "answers.py",
        '    if PERIOD_KEY in data and not (field == "period_start" and rule in PERIOD_RULES):',
        "test_a_period_word_is_an_answer_under_the_recheck_and_the_period_rule_only",
        WD5_TESTS,
    ),
    Case(
        "wd5: a round number is trusted to a tenth of itself",
        FIELDS / "answers.py",
        "max(BP_FLOOR, min(int(unit), int(age) // BP_SHARE))",
        "max(BP_FLOOR, int(unit))",
        "test_a_round_number_is_trusted_to_a_tenth_of_itself_not_to_its_unit",
        FIELDS_ANSWER_TESTS,
    ),
    Case(
        "wd5: a range is read with the finer unit of its two ends",
        FIELDS / "answers.py",
        "unit = min(10 ** age.normalize()",
        "unit = max(10 ** age.normalize()",
        "test_a_range_is_read_with_the_finer_unit_of_its_two_ends",
        FIELDS_ANSWER_TESTS,
    ),
    Case(
        "wd5: radiocarbon and uncalibrated years are read",
        FIELDS / "answers.py",
        r"(?:(?:un)?cal(?:ibrated)?\.?\s*|radiocarbon\s+|14C\s+)?",
        r"(?:cal\.?\s*)?",
        "test_the_other_ways_to_write_years_before_the_present_are_read",
        FIELDS_ANSWER_TESTS,
    ),
    Case(
        "wd5: years before present are read",
        FIELDS / "answers.py",
        r'    (r"(?:yrs?\.?|years?)\s+before\s+present\b", 1),' + "\n",
        "",
        "test_the_other_ways_to_write_years_before_the_present_are_read",
        FIELDS_ANSWER_TESTS,
    ),
    # -- the rule, the lane, the population
    guard(
        "wd5: a value wd5 withdrew is sourced by nothing",
        FIELDS / "population.py",
        '    if row["withdrawn"]:',
        "test_a_value_wd5_withdrew_is_sourced_by_nothing",
        WD5_TESTS,
    ),
    Case(
        "wd5: the build counts the sourced fields it leaves alone",
        FIELDS / "population.py",
        "            skipped_sourced.update(sourced)",
        "            skipped_sourced.update([])",
        "test_a_sourced_field_is_left_alone_and_counted",
        WD5_TESTS,
    ),
    Case(
        "wd5: one quote from one source suffices",
        FIELDS / "rule.py",
        'RECHECK = Rule("recheck", "wd5", 1, 1, FORBIDDEN_FAMILIES, False, False, True)',
        'RECHECK = Rule("recheck", "wd5", 2, 2, FORBIDDEN_FAMILIES, False, False, True)',
        "test_the_recheck_rule_has_a_stage_of_its_own",
        WD5_TESTS,
    ),
    Case(
        "wd5: the recheck asks open fields like a fill",
        FIELDS / "rule.py",
        "        return self.fill_only or self.recheck",
        "        return self.fill_only",
        "test_it_replaces_but_never_clears_by_answer",
        WD5_TESTS,
    ),
    Case(
        "wd5: the stage is a lane of its own",
        LANE,
        '    r"^fields-(wd1|wd3|wd4|wd5|wd5x|wd5s)-',
        '    r"^fields-(wd1|wd3|wd4|wd5x|wd5s)-',
        "test_wd5_is_a_lane_of_its_own",
        WD5_TESTS,
    ),
    Case(
        "wd5: only wd5 may write the residue label",
        LANE,
        "        cells=_STAGE_CELLS.get(stage, FIELDS_CELLS),",
        "        cells=FIELDS_CELLS_WD5,",
        "test_only_wd5_may_write_the_residue_label",
        WD5_TESTS,
    ),
    Case(
        "wd5: wd5 may write the residue label",
        LANE,
        "        cells=_STAGE_CELLS.get(stage, FIELDS_CELLS),",
        "        cells=FIELDS_CELLS,",
        "test_only_wd5_may_write_the_residue_label",
        WD5_TESTS,
    ),
    Case(
        "wd5: the stage rests on one quote",
        LANE,
        '    "wd5": "one_source",\n    "wd5x"',
        '    "wd5": "two_source",\n    "wd5x"',
        "test_wd5_is_a_lane_of_its_own",
        WD5_TESTS,
    ),
    Case(
        "wd5: a later lane's decision overrides an earlier one",
        FIELDS / "population.py",
        '            answers.setdefault((str(row["site_id"]), str(row["field"])), []).append((run, row))',
        '            answers.setdefault((str(row["site_id"]), str(row["field"])), []).insert(0, (run, row))',
        "test_the_history_runs_wd1_then_wd3_then_wd4",
        WD5_TESTS,
    ),
    guard(
        "wd5: a wd5 run needs the history",
        FIELDS / "population.py",
        "    if rule.recheck and history is None:",
        "test_a_wd5_run_needs_the_history_and_the_made_by_export",
        WD5_TESTS,
    ),
    guard(
        "wd5: another lane's sourced write is never asked",
        FIELDS / "population.py",
        "        if kind == SOURCED:",
        "test_another_lanes_sourced_write_is_never_asked_whatever_minimax_said",
        WD5_TESTS,
    ),
    guard(
        "wd5: a period a rule made is asked whoever answered it",
        FIELDS / "population.py",
        '        if field == "period_start" and kind == RULE:',
        "test_a_period_a_rule_made_is_asked_whoever_else_answered_it",
        WD5_TESTS,
    ),
    guard(
        "wd5: a value that moved since its journal row claims nothing",
        FIELDS / "population.py",
        "    if not same:",
        "test_a_row_that_no_longer_ends_at_the_stored_value_claims_nothing",
        WD5_TESTS,
    ),
    Case(
        "wd5: a counted keep sources the point",
        FIELDS / "population.py",
        '    return decision["decision"] != A.KEEP',
        "    return True",
        "test_a_point_nobody_sourced_is_asked_and_a_counted_keep_is_not",
        WD5_TESTS,
    ),
    Case(
        "wd5: a confirmed point is not asked",
        FIELDS / "population.py",
        '        return line["fields"]["coordinates"]["status"] != C.CONFIRMED',
        "        return True",
        "test_a_site_no_pass_asked_is_read_by_the_machine_status",
        WD5_TESTS,
    ),
    Case(
        "wd5: a minimax stamp is read",
        FIELDS / "population.py",
        '    return decision is not None and "minimax" in str(decision.get("model") or "").lower()',
        "    return False",
        "test_a_field_a_minimax_agent_wrote_or_decided_is_asked",
        WD5_TESTS,
    ),
    guard(
        "wd5: the original import's claim is shown to the recheck only after wd4",
        FIELDS / "handoff.py",
        "    if hint is None or rule.stage not in HINT_STAGES:",
        "test_the_original_import_claim_is_shown",
        WD5_TESTS,
    ),
    # -- the write plan
    Case(
        "wd5: a sourced value is never replaced",
        FIELDS / "plan.py",
        "            and not _replaceable(line, field, kinds, under)\n        ):",
        "            and False\n        ):",
        "test_a_sourced_value_is_never_replaced",
        WD5_TESTS,
    ),
    Case(
        "wd5: a sourced point is never replaced",
        FIELDS / "plan.py",
        "                and not _replaceable(line, field, kinds, under)\n            ):",
        "                and False\n            ):",
        "test_a_sourced_point_is_never_replaced_and_a_better_point_is_still_guarded",
        WD5_TESTS,
    ),
    Case(
        "wd5: the open reason names who may have made the value",
        FIELDS / "plan.py",
        "    return why in REPLACEABLE and POP.field_kind(kinds, field) in REPLACEABLE[why]",
        "    return POP.field_kind(kinds, field) != POP.SOURCED",
        "test_a_sourced_value_is_never_replaced",
        WD5_TESTS,
    ),
    guard(
        "wd5: only a rule-made start clears to Undated",
        FIELDS / "plan.py",
        '    if field == "period_start" and kind == POP.RULE:',
        "test_only_a_rule_made_start_clears_to_undated",
        WD5_TESTS,
    ),
    Case(
        "wd5: a start a minimax agent wrote is restored, not cleared",
        FIELDS / "plan.py",
        '    if field == "period_start" and kind == POP.RULE:',
        '    if field == "period_start":',
        "test_a_start_a_minimax_agent_wrote_is_restored_never_cleared_to_undated",
        WD5_TESTS,
    ),
    guard(
        "wd5: a value a minimax agent wrote is restored from the journal",
        FIELDS / "plan.py",
        "    if kind == POP.MINIMAX:",
        "test_a_type_or_url_a_minimax_agent_wrote_is_restored",
        WD5_TESTS,
    ),
    guard(
        "wd5: only an unresolved answer withdraws",
        FIELDS / "plan.py",
        "    if under.open_fields or not (under.recheck and answer == A.UNRESOLVED):",
        "test_a_start_a_rule_made_is_replaced_with_its_label",
        WD5_TESTS,
    ),
    Case(
        "wd5: a restored point keeps the coordinate nobody moved",
        FIELDS / "plan.py",
        '    lon = journals["lon"][-1].old_value if kinds.get("lon") == POP.MINIMAX else live["lon_text"]',
        '    lon = journals["lon"][-1].old_value if True else live["lon_text"]',
        "test_a_point_one_coordinate_of_which_a_minimax_agent_moved_restores_that_one",
        WD5_TESTS,
    ),
    guard(
        "wd5: a label follows only a start the step writes",
        FIELDS / "plan.py",
        "    if under.asks_open_fields and not started:",
        "test_a_label_follows_only_a_start_the_step_writes",
        WD5_TESTS,
    ),
    Case(
        "wd5: no start is the residue label",
        FIELDS / "plan.py",
        "        label = UNDATED if under.recheck else None",
        "        label = None",
        "test_only_a_rule_made_start_clears_to_undated",
        WD5_TESTS,
    ),
    guard(
        "wd5: the wave takes the unresolved answers it may withdraw",
        FIELDS / "plan.py",
        "    if rule.recheck and line is not None:",
        "test_the_wave_lives_under_wd5_and_takes_the_unresolved_it_may_withdraw",
        WD5_TESTS,
    ),
    Case(
        "wd5: an unsourced point nobody wrote has nothing to withdraw",
        FIELDS / "plan.py",
        '            and line["open"].get(d["field"], {}).get("why") in WITHDRAWABLE',
        '            and line["open"].get(d["field"], {}).get("why") is not None',
        "test_an_unresolved_of_an_unsourced_point_is_no_wave_site",
        WD5_TESTS,
    ),
    # -- the coast guard
    Case(
        "wd5: the tolerance needs an empty polygon query",
        BCASES_CLASSIFY,
        "    elif not agrees and not polygons and tolerance_km > 0:",
        "    elif not agrees and tolerance_km > 0:",
        "test_a_point_inside_another_country_is_refused_however_near_the_stored_one_is",
        WD5_TESTS,
    ),
    Case(
        "wd5: a point beyond the tolerance is refused",
        BCASES_CLASSIFY,
        "        if coast <= tolerance_km:",
        "        if coast <= tolerance_km * 100:",
        "test_the_tolerance_is_2_5_km_and_no_more",
        WD5_TESTS,
    ),
    Case(
        "wd5: the coast tolerance never crosses a land border",
        BCASES_CLASSIFY,
        "        own = [g for n, g in zip(names_, geoms, strict=True) if CC.canonical(n) in wanted]",
        "        own = list(geoms)",
        "test_only_the_stored_countrys_coast_counts",
        WD5_TESTS,
    ),
    Case(
        "wd5: the coast distance is geodesic",
        BCASES_CLASSIFY,
        'f"+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84"',
        'f"+proj=eqc +lat_0={lat} +lon_0={lon} +datum=WGS84"',
        "test_the_distance_is_geodesic_not_degrees",
        WD5_TESTS,
    ),
    Case(
        "wd5: Cyprus is one island",
        BCASES_CLASSIFY,
        "    return POLITICAL_EQUIVALENTS.get(own, frozenset()) | {own}",
        "    return frozenset({own})",
        "test_cyprus_is_one_island",
        WD5_TESTS,
    ),
    Case(
        "wd5: Kosovo is not Serbia (X3)",
        BCASES_CLASSIFY,
        'POLITICAL_EQUIVALENTS = {\n    "cyprus": frozenset(',
        'POLITICAL_EQUIVALENTS = {\n    "serbia": frozenset({"kosovo"}),\n    "cyprus": frozenset(',
        "test_kosovo_is_not_serbia_and_stays_refused",
        WD5_TESTS,
    ),
    # -- the owner list
    Case(
        "wd5: a lane's own write is not a refusal",
        OWNER_LIST,
        '            and _same_value(column, cell.get("values", {}).get(column), holds)',
        "            and False",
        "test_a_value_the_lane_wrote_and_a_later_wave_found_is_filled_not_refused",
        WD5_TESTS,
    ),
    Case(
        "wd5: any other refusal stands",
        OWNER_LIST,
        '            and _same_value(column, cell.get("values", {}).get(column), holds)',
        "            and True",
        "test_a_value_the_lane_wrote_and_a_later_wave_found_is_filled_not_refused",
        WD5_TESTS,
    ),
    Case(
        "wd5: a write that is not accepted explains no refusal",
        OWNER_LIST,
        '            and cell.get("accepted")\n            and _same_value',
        "            and True\n            and _same_value",
        "test_a_write_that_is_not_accepted_does_not_explain_a_refusal",
        WD5_TESTS,
    ),
    Case(
        "wd5: a rule-made period is its own state",
        OWNER_LIST,
        '        cell.get("rule_made")\n        and cell.get("accepted")',
        '        False\n        and cell.get("accepted")',
        "test_a_start_a_rule_made_is_its_own_state_with_the_rules_reason",
        WD5_TESTS,
    ),
    Case(
        "wd5: a rule-made start a later lane kept with a quote is sourced",
        OWNER_LIST,
        '        and cell.get("rule", "").endswith("-replace")\n        and not kept\n',
        '        and cell.get("rule", "").endswith("-replace")\n        and True\n',
        "test_a_rule_made_start_that_a_later_lane_kept_with_a_quote_is_sourced",
        WD5_TESTS,
    ),
    Case(
        "wd5: a later write overrides the rule",
        OWNER_LIST,
        "                    rule_made=bool(made),",
        '                    rule_made=bool(made) or cell.get("rule_made", False),',
        "test_a_rule_s_start_that_a_later_wave_replaced_is_no_longer_the_rules",
        WD5_TESTS,
    ),
    # -- the provenance markers
    guard(
        "wd5: a marker never names a kind the journal does not",
        FIELD_PROV,
        "    if kind is None:",
        "test_a_marker_never_names_a_kind_the_journal_does_not",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: a rule row is never marked quote",
        FIELD_PROV,
        '    if any(e.get("status") == "RULE" for e in row.evidence):',
        "test_a_rule_row_names_its_rule_and_never_a_quote",
        FIELD_PROV_TESTS,
    ),
    Case(
        "wd5: a rule row is a quote only when claude kept it",
        FIELD_PROV,
        "            if kind in RULE_VIA or (",
        "            if False or (",
        "test_a_rule_made_start_is_a_quote_only_when_claude_kept_it_with_a_found_quote",
        FIELD_PROV_TESTS,
    ),
    Case(
        "wd5: a confirmed rule or minimax value names no journal row",
        FIELD_PROV,
        "                return marker(QUOTE, decision.run, None)",
        "                return marker(QUOTE, decision.run, newest)",
        "test_a_rule_made_start_is_a_quote_only_when_claude_kept_it_with_a_found_quote",
        FIELD_PROV_TESTS,
    ),
    Case(
        "wd5: a quote row claude kept names the decision's run",
        FIELD_PROV,
        "                return marker(QUOTE, decision.run, newest)\n            if kind in RULE_VIA",
        "                return marker(QUOTE, newest.run_stamp, newest)\n            if kind in RULE_VIA",
        "test_a_quote_row_claude_kept_names_the_decisions_run_and_its_own_row",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: a value wd5 withdrew is unsourced",
        FIELD_PROV,
        '    if any(e.get("decision") == "unresolved" for e in row.evidence):',
        "test_a_value_wd5_withdrew_is_unsourced_whatever_its_confidence_says",
        FIELD_PROV_TESTS,
    ),
    Case(
        "wd5: a minimax keep confirms nothing",
        FIELD_PROV,
        "        and not decision.by_minimax\n        and decision.found_quote\n    )",
        "        and decision.found_quote\n    )",
        "test_a_rule_made_start_is_a_quote_only_when_claude_kept_it_with_a_found_quote",
        FIELD_PROV_TESTS,
    ),
    Case(
        "wd5: a keep without a found quote confirms nothing",
        FIELD_PROV,
        "        and not decision.by_minimax\n        and decision.found_quote\n    )",
        "        and not decision.by_minimax\n    )",
        "test_a_rule_made_start_is_a_quote_only_when_claude_kept_it_with_a_found_quote",
        FIELD_PROV_TESTS,
    ),
    Case(
        "wd5: a decision about another value confirms nothing",
        FIELD_PROV,
        '        and _about(spec, live, decision)\n        and decision.verdict == "keep"',
        '        and decision.verdict == "keep"',
        "test_a_rule_made_start_is_a_quote_only_when_claude_kept_it_with_a_found_quote",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: a minimax value is listed until claude confirmed it",
        FIELD_PROV,
        '    if any(MINIMAX_WORD in str(e.get("model") or "").lower() for e in row.evidence):',
        "test_a_minimax_value_is_listed_until_claude_confirmed_it",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: an empty start is undated",
        FIELD_PROV,
        "    if spec.kind == PERIOD and live.period_start is None:",
        "test_an_empty_start_is_undated_and_the_origin_is_the_import_or_the_journal",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: a point nobody sourced is unsourced",
        FIELD_PROV,
        "    if spec.kind == COORD:",
        "test_a_point_nobody_sourced_is_unsourced",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: a minimax decision gets no marker",
        FIELD_PROV,
        "    if decided.by_minimax:",
        "test_a_period_nobody_dated_and_a_minimax_decision_get_no_marker",
        FIELD_PROV_TESTS,
    ),
    Case(
        "wd5: a decision about another value is not read",
        FIELD_PROV,
        "    decided = decision if _about(spec, live, decision) else None",
        "    decided = decision",
        "test_a_value_with_no_journal_row_is_the_imports",
        FIELD_PROV_TESTS,
    ),
    Case(
        "wd5: wd1's keep is the import kept",
        FIELD_PROV,
        '        kind = IMPORT_KEPT if decided.row.get("model") is None else QUOTE',
        "        kind = QUOTE",
        "test_wd1_s_keep_is_the_import_kept_and_a_later_lanes_keep_is_a_quote",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: a retired site gets no marker",
        FIELD_PROV,
        "    if live.scope_status == RETIRED:",
        "test_a_site_that_is_gone_retired_or_oddly_stored_is_listed",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: a raw_data that is no object gets no marker",
        FIELD_PROV,
        "    if raw is not None and not isinstance(raw, dict):",
        "test_a_site_that_is_gone_retired_or_oddly_stored_is_listed",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: a raw_data the journal would print otherwise gets no marker",
        FIELD_PROV,
        "    if live.raw_data is not None and reprint(raw) != live.raw_data:",
        "test_a_site_that_is_gone_retired_or_oddly_stored_is_listed",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: a journal that disagrees gets no marker",
        FIELD_PROV,
        "        if broken is not None:",
        "test_a_journal_that_does_not_end_at_the_live_value_is_listed",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: a marker that is already there is not written again",
        FIELD_PROV,
        "    if canonical(new_text) == canonical(live.raw_data):",
        "test_a_marker_that_is_already_there_is_listed_not_written_again",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: a marker step holds at most 100 sites",
        FIELD_PROV,
        "    if len(sites) > MAX_SITES:",
        "test_a_step_holds_at_most_a_hundred_sites",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: a marker wave is planned once",
        FIELD_PROV,
        "    if (target / WAVE_FILE).exists():",
        "test_a_wave_is_planned_once_and_an_edited_one_is_refused",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: an edited marker wave is refused",
        FIELD_PROV,
        '    if _pin(path) != (target / WAVE_PIN_FILE).read_text(encoding="utf-8").strip():',
        "test_a_wave_is_planned_once_and_an_edited_one_is_refused",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: a changed decision file is refused",
        FIELD_PROV,
        '        if _pin(path) != record["decisions"][path.as_posix()]:',
        "test_a_decision_file_that_changed_since_the_wave_is_refused",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: a marker step waits for the one before it",
        FIELD_PROV,
        "    if step > 1 and not (_step_dir(kind, wave, step - 1, root) / ACCEPTED_FILE).exists():",
        "test_a_step_waits_for_the_one_before_it",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: a marker step is planned once",
        FIELD_PROV,
        "    if out.exists():",
        "test_a_step_is_planned_from_a_fresh_read_and_writes_its_files",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: a marker acceptance names a stale marker",
        FIELD_PROV,
        '        if held is None or held.get("sha") != sha_of(site.premise):',
        "test_the_acceptance_reads_production_back_and_records_it_once",
        FIELD_PROV_TESTS,
    ),
    guard(
        "wd5: a marker acceptance names a reversal",
        FIELD_PROV,
        "    if undone:",
        "test_the_acceptance_names_what_production_lacks",
        FIELD_PROV_TESTS,
    ),
    Case(
        "wd5: the marker lane checks its raw_data inside the transaction",
        FIELD_PROV,
        "        write_invariant=broken,",
        "        write_invariant=None,",
        "test_the_lane_checks_the_marker_inside_the_transaction_and_probes_it",
        FIELD_PROV_TESTS,
    ),
    Case(
        "wd5: the marker lane pins the value it describes",
        FIELD_PROV,
        "        premise_sql=premise_sql(spec),",
        "        premise_sql=None,",
        "test_the_premise_is_the_value_described_and_the_sha_hashes_it",
        FIELD_PROV_TESTS,
    ),
    Case(
        "wd5: a point may be unsourced and a period may not",
        FIELD_PROV,
        "        (QUOTE, TWO_SOURCE, AUTHORITATIVE, IMPORT_KEPT, UNSOURCED),",
        "        (QUOTE, TWO_SOURCE, AUTHORITATIVE, IMPORT_KEPT),",
        "test_the_vocabularies_are_the_owners",
        FIELD_PROV_TESTS,
    ),
]
CASES += WD5_CASES


# ------------- lane wd5, the readers of a quote in another language (2026-10-09): dates, points, periods
DATES = FIELDS / "dates.py"
POINTS = FIELDS / "points.py"
GRIDS = FIELDS / "grids.py"
WORDS_TESTS = "tests/remediation/test_fields_words.py"
PERIODS_PY = REPO / "pipeline/periods.py"
DATES_TESTS = "tests/remediation/test_fields_dates.py"
POINTS_TESTS = "tests/remediation/test_fields_points.py"
PERIODS_TESTS = "tests/pipeline/test_periods.py"

#: What the WD5 pilot's spot check asked for (a Hungarian century, a regional period name, a table
#: with the longitude first, Russian hemisphere letters) and the guards that keep those readers from
#: reading more than a quote says. Every label starts with "wd5l:", so the list runs on its own:
#: `mutation_sweep.py wd5l:`.
WD5L_CASES: list[Case] = [
    # -- dates.py: BC phrases, ranges and the Czech age
    guard(
        "wd5l: a before word and an AD marker make a BC one",
        DATES,
        "        if found is None and self.toks[i].low in _BEFORE_WORDS and i + 1 < len(self.toks):",
        "test_an_ad_abbreviation_after_a_before_word_is_a_bc_marker",
        DATES_TESTS,
    ),
    guard(
        "wd5l: a comma, bracket or full stop ends a range",
        DATES,
        "        if _BREAKS.search(gap):",
        "test_a_quote_does_not_state_what_it_does_not_say",
        DATES_TESTS,
    ),
    Case(
        "wd5l: a determiner alone is no range",
        DATES,
        "        return any(t.low in words for t in self.toks[end:start])",
        "        return True",
        "test_a_quote_does_not_state_what_it_does_not_say",
        DATES_TESTS,
    ),
    Case(
        "wd5l: a run of years is joined by a range word, not by a determiner",
        DATES,
        "                    and self._joined(k - gap, at, CONNECTORS)\n",
        "",
        "test_a_quote_does_not_state_what_it_does_not_say",
        DATES_TESTS,
    ),
    Case(
        "wd5l: Czech and Slovak vek is an age",
        DATES,
        "    if word in CENTURY_ABBREVIATIONS or word in CENTURY_OR_AGE_FORMS:\n        return CENTURY, True\n",
        "    if word in CENTURY_ABBREVIATIONS:\n        return CENTURY, True\n"
        "    if word in CENTURY_OR_AGE_FORMS:\n        return CENTURY, False\n",
        "test_czech_and_slovak_age_is_no_century_word",
        DATES_TESTS,
    ),
    # -- dates.py: the era is read, not assumed
    guard(
        "wd5l: ad, ce, sm and mo count in capitals only",
        DATES,
        "            if key in _UPPER_ONLY and not all(t.raw.isupper() for t in self.toks[i : i + length]):",
        "test_a_quote_does_not_state_what_it_does_not_say",
        DATES_TESTS,
    ),
    guard(
        "wd5l: Hungarian i. e. needs a Hungarian date",
        DATES,
        "            if key in _HUNGARIAN_ONLY and not hungarian:",
        "test_a_quote_does_not_state_what_it_does_not_say",
        DATES_TESTS,
    ),
    Case(
        "wd5l: a Hungarian ending is the ending of a Hungarian year",
        DATES,
        "            and toks[index + 1].low in _HUNGARIAN_ENDINGS",
        "            and True",
        "test_a_quote_does_not_state_what_it_does_not_say",
        DATES_TESTS,
    ),
    guard(
        "wd5l: an abbreviated unit needs its marker",
        DATES,
        "                if abbreviated and found is None:",
        "test_a_quote_does_not_state_what_it_does_not_say",
        DATES_TESTS,
    ),
    guard(
        "wd5l: a unit glued to its number is a decade",
        DATES,
        "            if abbreviated and run and tok.start == self.toks[u - 1].end:",
        "test_a_quote_does_not_state_what_it_does_not_say",
        DATES_TESTS,
    ),
    Case(
        "wd5l: the last century is BC only",
        DATES,
        "        return [r for r in raw if not (r[2].last_century and r[2].era != BC)]",
        "        return list(raw)",
        "test_a_quote_does_not_state_what_it_does_not_say",
        DATES_TESTS,
    ),
    guard(
        "wd5l: a number below 100 beside no marker is no year",
        DATES,
        "                if era is None and not 100 <= n.value <= 2026:",
        "test_a_quote_does_not_state_what_it_does_not_say",
        DATES_TESTS,
    ),
    guard(
        "wd5l: joined numbers are ordinals",
        DATES,
        "                if run and gap and not number.ordinal:",
        "test_a_quote_does_not_state_what_it_does_not_say",
        DATES_TESTS,
    ),
    Case(
        "wd5l: a lone i is a connector away from the unit word",
        DATES,
        '        if tok.low == "i":  # Roman one beside a unit word, "and" elsewhere',
        "        if False:",
        "test_a_quote_states_the_year_it_prints",
        DATES_TESTS,
    ),
    guard(
        "wd5l: a small Roman numeral beside the unit word",
        DATES,
        '        if adjacent and letters.upper() in ROMAN and letters != "i":',
        "test_a_quote_states_the_year_it_prints",
        DATES_TESTS,
    ),
    guard(
        "wd5l: a statement takes the next one's marker",
        DATES,
        "            if s.era is None and nxt.era is not None and self._only_joints(s, end, start):",
        "test_a_quote_states_the_year_it_prints",
        DATES_TESTS,
    ),
    Case(
        "wd5l: a minus sign is a BC year",
        DATES,
        "                era = BC if toks[n.first].minus else (found[0] if found else None)",
        "                era = found[0] if found else None",
        "test_a_quote_states_the_year_it_prints",
        DATES_TESTS,
    ),
    Case(
        "wd5l: a run of years ends where a marker begins",
        DATES,
        "                    and self._marker_at(k, False) is None\n",
        "",
        "test_a_marker_made_of_joint_words_ends_a_run_of_years",
        DATES_TESTS,
    ),
    Case(
        "wd5l: Roman numerals after a unit end at a marker",
        DATES,
        "            while k < len(self.toks) and self._marker_at(k, False) is None:",
        "            while k < len(self.toks):",
        "test_a_marker_goes_with_the_statement_before_it_not_the_number_after_it",
        DATES_TESTS,
    ),
    Case(
        "wd5l: the 50s are ten years",
        DATES,
        "        return 99 if n.value % 100 == 0 else 9 if n.value % 10 == 0 else 0",
        "        return 0",
        "test_a_quote_states_the_year_it_prints",
        DATES_TESTS,
    ),
    Case(
        "wd5l: AP counts in capitals only",
        DATES,
        '        r"antes\\s+do\\s+presente|prima\\s+del\\s+presente|(?-i:AP))\\b",',
        '        r"antes\\s+do\\s+presente|prima\\s+del\\s+presente|AP)\\b",',
        "test_a_phrase_without_both_number_and_unit_states_no_far_year",
        DATES_TESTS,
    ),
    # -- answers.py: the readers are the answer's
    Case(
        "wd5l: a year is stated through the dates reader",
        FIELDS / "answers.py",
        "    return D.states_year(quote, year)",
        "    return False",
        "test_a_quote_states_the_year_it_prints",
        DATES_TESTS,
    ),
    Case(
        "wd5l: a unit word of any language is a date",
        FIELDS / "answers.py",
        "    return bool(set(fold(quote, keep_parentheses=True).split()) & DATE_WORDS) or D.has_unit_word(\n"
        "        quote\n"
        "    )\n",
        "    return bool(set(fold(quote, keep_parentheses=True).split()) & DATE_WORDS)\n",
        "test_a_foreign_quote_without_a_digit_is_a_date_through_its_unit_word",
        DATES_TESTS,
    ),
    Case(
        "wd5l: years before the present in other languages",
        FIELDS / "answers.py",
        "    for ages in D.bp_ages(quote):",
        "    for ages in ():",
        "test_years_before_the_present_are_read_in_other_languages",
        DATES_TESTS,
    ),
    Case(
        "wd5l: a coordinate quote is read by its url's language",
        FIELDS / "answers.py",
        "    lat, lon = PT.quote_point(quote, url)",
        "    lat, lon = PT.quote_point(quote)",
        "test_an_o_is_read_by_the_url_of_the_quote_in_an_answer",
        POINTS_TESTS,
    ),
    Case(
        "wd5l: the check hands the quote's url to the reader",
        FIELDS / "answers.py",
        "        return quote_point_km(quote, value, url)",
        "        return quote_point_km(quote, value)",
        "test_an_o_is_read_by_the_url_of_the_quote_in_an_answer",
        POINTS_TESTS,
    ),
    # -- points.py
    guard(
        "wd5l: a grid reference is not read, labelled or not",
        POINTS,
        '        if refused.code == "grid-reference":',
        "test_a_quote_whose_order_or_letters_are_not_decided_is_refused",
        POINTS_TESTS,
    ),
    guard(
        "wd5l: a hemisphere letter on a labelled pair is refused",
        POINTS,
        "    if _LONE_HEMISPHERE.search(text):",
        "test_a_quote_whose_order_or_letters_are_not_decided_is_refused",
        POINTS_TESTS,
    ),
    guard(
        "wd5l: a labelled pair has two decimals and two labels",
        POINTS,
        "    if len(numbers) != 2 or len(labels) < 2:",
        "test_a_quote_whose_order_or_letters_are_not_decided_is_refused",
        POINTS_TESTS,
    ),
    guard(
        "wd5l: labels that head a table row order its numbers",
        POINTS,
        "    if len(labels) == 2 and labels[1].end() <= numbers[0].start():",
        "test_a_quote_is_read_as_the_page_prints_it",
        POINTS_TESTS,
    ),
    Case(
        "wd5l: a label after its number labels it",
        POINTS,
        "        elif after and _AFTER_NUMBER_LABEL.match(text[number.end() : after[0].start()]):",
        "        elif False:",
        "test_a_quote_is_read_as_the_page_prints_it",
        POINTS_TESTS,
    ),
    guard(
        "wd5l: a labelled pair is a point on Earth",
        POINTS,
        "    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):",
        "test_a_quote_whose_order_or_letters_are_not_decided_is_refused",
        POINTS_TESTS,
    ),
    Case(
        "wd5l: O is east in German",
        POINTS,
        '    "O": {"de": "E", "nl": "E",',
        '    "O": {"de": "W", "nl": "E",',
        "test_a_quote_is_read_as_the_page_prints_it",
        POINTS_TESTS,
    ),
    Case(
        "wd5l: a decimal comma before the degree sign",
        POINTS,
        '    text = _DECIMAL_COMMA.sub(".", text)',
        "    text = text",
        "test_a_quote_is_read_as_the_page_prints_it",
        POINTS_TESTS,
    ),
    Case(
        "wd5l: a hemisphere is written with a full stop",
        POINTS,
        '    text = _HEMISPHERE_POINT.sub(r"\\g<letter>", text)',
        "    text = text",
        "test_a_quote_is_read_as_the_page_prints_it",
        POINTS_TESTS,
    ),
    Case(
        "wd5l: decimal minutes stand without their sign",
        POINTS,
        "    text = _UNSIGNED_MINUTES.sub(r\"\\g<minutes>'\", text)",
        "    text = text",
        "test_a_quote_is_read_as_the_page_prints_it",
        POINTS_TESTS,
    ),
    Case(
        "wd5l: seconds stand without their sign",
        POINTS,
        "    return _UNSIGNED_SECONDS.sub(r'\\g<seconds>\"', text)",
        "    return text",
        "test_a_quote_is_read_as_the_page_prints_it",
        POINTS_TESTS,
    ),
    Case(
        "wd5l: a Spanish y stands between the two values",
        POINTS,
        '    text = _SPANISH_AND.sub(", ", _ONE_LETTER.sub(one_letter, text))',
        "    text = _ONE_LETTER.sub(one_letter, text)",
        "test_a_quote_is_read_as_the_page_prints_it",
        POINTS_TESTS,
    ),
    guard(
        "wd5l: a host declares its language",
        POINTS,
        "    if host in _LANGUAGE_BY_HOST:",
        "test_the_language_of_a_page_is_its_wikipedia_edition_or_its_country",
        POINTS_TESTS,
    ),
    Case(
        "wd5l: a Gauss-Krueger pair is read beside the UTM one",
        GRIDS,
        "    found = british or _moroccan_lambert(text) or [*_utm(text, near), *_gauss_krueger(text)]",
        "    found = british or _moroccan_lambert(text) or _utm(text, near)",
        "test_a_reference_is_read",
        WORDS_TESTS,
    ),
    Case(
        "wd5l: a CL. pair is read in the Moroccan Lambert zones",
        GRIDS,
        "    found = british or _moroccan_lambert(text) or [*_utm(text, near), *_gauss_krueger(text)]",
        "    found = british or [*_utm(text, near), *_gauss_krueger(text)]",
        "test_a_reference_is_read",
        WORDS_TESTS,
    ),
    guard(
        "wd5l: a Gauss-Krueger easting lies in its zone",
        GRIDS,
        "        if easting in _EASTINGS and north in _NORTHINGS:",
        "test_a_reference_is_read",
        WORDS_TESTS,
    ),
    Case(
        "wd5l: a country domain gives the language",
        POINTS,
        '    return _LANGUAGE_TLD.get(host.rsplit(".", 1)[-1])',
        "    return None",
        "test_the_language_of_a_page_is_its_wikipedia_edition_or_its_country",
        POINTS_TESTS,
    ),
    Case(
        "wd5l: Cyrillic z. d. is west",
        POINTS,
        '    (r"з\\.?\\s?г\\.?\\s?д\\.?|зх\\.?\\s?д\\.?|з\\.?\\s?д\\.?|z\\.\\s?d\\.|ny\\.\\s?h\\.", "W"),',
        '    (r"з\\.?\\s?г\\.?\\s?д\\.?|зх\\.?\\s?д\\.?|з\\.?\\s?д\\.?|z\\.\\s?d\\.|ny\\.\\s?h\\.", "E"),',
        "test_a_quote_is_read_as_the_page_prints_it",
        POINTS_TESTS,
    ),
    # -- periods.py
    Case(
        "wd5l: woodland is named capitalised",
        PERIODS_PY,
        '_PROPER = frozenset({"classic", "initial period", "woodland"})',
        '_PROPER = frozenset({"classic", "initial period"})',
        "test_the_small_spelling_and_a_longer_word_name_nothing",
        PERIODS_TESTS,
    ),
    Case(
        "wd5l: a sentence start names the period only with its next word capitalised",
        PERIODS_PY,
        "        if inside_sentence or _SENTENCE_START[key].match(quote, found.start()):",
        "        if True:",
        "test_the_small_spelling_and_a_longer_word_name_nothing",
        PERIODS_TESTS,
    ),
    guard(
        "wd5l: classic and the initial period are named capitalised",
        PERIODS_PY,
        "    if key in _PROPER and not _names_capitalised(key, quote):",
        "test_the_small_spelling_and_a_longer_word_name_nothing",
        PERIODS_TESTS,
    ),
]
CASES += WD5L_CASES


# ------------------- lane wd5, the adversarial re-check and the glue around it (2026-10-09)
CARRY = FIELDS / "carry.py"
WIKI_CACHE = FIELDS / "wiki.py"
ADVERSARIAL = FIELDS / "adversarial.py"
POOLS = FIELDS / "pools.py"
FIELDS_HANDOFF = FIELDS / "handoff.py"
FIELDS_PLAN = FIELDS / "plan.py"
CALIBRATE = FIELDS.parent / "calibrate_claude.py"
FIELDS_POPULATION = FIELDS / "population.py"
CARRY_TESTS = "tests/remediation/test_fields_carry.py"
OPS_TESTS = "tests/remediation/test_fields_wd5_ops.py"
ADV_TESTS = "tests/remediation/test_fields_adversarial.py"
POOL_TESTS = "tests/remediation/test_fields_pools.py"
ROLES_PY = FIELDS.parent / "roles.py"
ROLES_TESTS = "tests/remediation/test_roles.py"

#: The guards of the decisions the refused points carry into a run (`carry.py`), the cached
#: Wikipedia text, the hints, the role every wd5 answer is recorded under, the adversarial re-check
#: (`adversarial.py`: select, rounds, import, apply, and the plan's refusal to write without it) and
#: the calibration pools (`pools.py`). Every label starts with "wd5-adv:", so the list runs on its own:
#: `mutation_sweep.py wd5-adv:`.
WD5_ADV_CASES: list[Case] = [
    # -- the carried points
    Case(
        "wd5-adv: only a country refusal is carried",
        CARRY,
        '                if row.get("reason") == COUNTRY_REFUSAL and row.get("column") == REFUSED_COLUMN:',
        '                if row.get("column") == REFUSED_COLUMN:',
        "test_another_refusal_of_the_plan_is_no_country_refusal",
        CARRY_TESTS,
    ),
    Case(
        "wd5-adv: only a refusal of the point is carried",
        CARRY,
        '                if row.get("reason") == COUNTRY_REFUSAL and row.get("column") == REFUSED_COLUMN:',
        '                if row.get("reason") == COUNTRY_REFUSAL:',
        "test_another_refusal_of_the_plan_is_no_country_refusal",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: a lane whose waves are missing is refused",
        CARRY,
        "        if not root.is_dir():",
        "test_a_lane_whose_waves_are_missing_is_refused_not_skipped",
        CARRY_TESTS,
    ),
    Case(
        "wd5-adv: the origin run holds the very decision",
        CARRY,
        '                and row["answered_by"] == decision["answered_by"]',
        "                and True",
        "test_a_decision_no_run_holds_has_no_origin_and_no_pages",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: a point nobody decided is asked",
        CARRY,
        "    if decision is None:",
        "test_a_refused_point_nobody_decided_since_is_asked",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: only a replace with a value is carried",
        CARRY,
        '    if decision["decision"] != A.REPLACE or not decision["value"]:',
        "test_only_a_counted_replace_about_the_stored_point_is_carried",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: only a counted answer is carried",
        CARRY,
        '    if decision["via"] != "counted":',
        "test_only_a_counted_replace_about_the_stored_point_is_carried",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: a MiniMax decision is asked again",
        CARRY,
        '    if "minimax" in answering_model(decision, census).lower():',
        "test_a_decision_a_minimax_model_made_is_asked_again",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: a decision that names its model is read as it is",
        CARRY,
        '    if "model" in decision:',
        "test_a_decision_that_names_its_model_does_not_need_the_census",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: a WD1 decision the census lacks is refused",
        CARRY,
        "    if key not in census:",
        "test_a_wd1_decision_the_census_does_not_hold_is_refused_not_carried_without_a_model",
        CARRY_TESTS,
    ),
    Case(
        "wd5-adv: a carried row names the model that answered",
        CARRY,
        '                "model": answering_model(decision, census),\n',
        "",
        "test_a_wd1_decision_takes_the_model_the_census_found_behind_its_answer",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: the model census must be there",
        CARRY,
        '    if not path.exists():\n        raise CarryError(f"{path} is missing: the carried WD1',
        "test_a_missing_census_is_refused",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: the census names one model per answer",
        CARRY,
        '        if models.setdefault(key, str(row["true_model"])) != row["true_model"]:',
        "test_a_census_that_names_two_models_for_one_answer_is_refused",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: a decision about another point is asked again",
        CARRY,
        '    if decision["stored"] != line["fields"][FIELD]["stored"]:',
        "test_only_a_counted_replace_about_the_stored_point_is_carried",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: a point the guard still refuses is asked",
        CARRY,
        '    if not country["agrees"]:',
        "test_a_point_the_guard_still_refuses_is_asked_not_carried",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: only a wd5 run carries",
        CARRY,
        "    if R.read_rule(run) is not R.RECHECK:",
        "test_only_a_wd5_run_carries",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: a run that was asked cannot carry",
        CARRY,
        '    if (run / "ROUNDS.jsonl").exists():',
        "test_a_run_that_was_asked_cannot_carry",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: a run carries once",
        CARRY,
        "    if (run / CARRIED_META).exists() or (run / CARRIED_FILE).exists():",
        "test_a_run_carries_once",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: a run carries into its classification",
        CARRY,
        '    if not path.exists():\n        raise CarryError(f"{path} is missing - build the population first")',
        "test_a_run_without_a_classification_has_nothing_to_carry_into",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: a point the run does not ask is no business of the run",
        CARRY,
        '        if line is None or FIELD not in line["asked"]:',
        "test_a_refused_point_the_run_does_not_ask_is_no_business_of_the_run",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: an edited carried file is refused",
        CARRY,
        "    if _sha256_text(file) != pinned:",
        "test_an_edited_file_is_not_the_file_that_was_pinned",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: the carried file and its pin come together",
        CARRY,
        "    if not (file.exists() and meta.exists()):",
        "test_the_file_and_its_pin_come_together",
        CARRY_TESTS,
    ),
    guard(
        "wd5-adv: a run that carried nothing reads empty",
        CARRY,
        "    if not file.exists() and not meta.exists():",
        "test_a_run_that_carried_nothing_reads_empty",
        CARRY_TESTS,
    ),
    Case(
        "wd5-adv: the pin ignores the line ending",
        CARRY,
        '    return hashlib.sha256(path.read_bytes().replace(b"\\r\\n", b"\\n")).hexdigest()',
        "    return hashlib.sha256(path.read_bytes()).hexdigest()",
        "test_the_pin_ignores_the_line_ending",
        CARRY_TESTS,
    ),
    # -- the cached Wikipedia text
    guard(
        "wd5-adv: a cache without an index is refused",
        WIKI_CACHE,
        "        if not index.exists():",
        "test_the_command_refuses_where_there_is_no_cache",
        OPS_TESTS,
    ),
    guard(
        "wd5-adv: a malformed index line is refused",
        WIKI_CACHE,
        "            if set(row) != INDEX_KEYS:",
        "test_a_malformed_index_line_is_refused",
        OPS_TESTS,
    ),
    guard(
        "wd5-adv: an index line whose file is gone is refused",
        WIKI_CACHE,
        "            if not path.exists():",
        "test_an_index_line_whose_file_is_not_on_disk_is_refused",
        OPS_TESTS,
    ),
    guard(
        "wd5-adv: the agent is told a site has no cached page",
        WIKI_CACHE,
        "    if not pages:",
        "test_a_site_the_cache_never_held_has_no_page_and_the_agent_is_told",
        OPS_TESTS,
    ),
    Case(
        "wd5-adv: an article's address has underscores",
        WIKI_CACHE,
        '    title = str(page.get("resolved_title") or page["title"]).replace(" ", "_")',
        '    title = str(page.get("resolved_title") or page["title"])',
        "test_a_sites_cached_article_is_printed_with_its_own_url",
        OPS_TESTS,
    ),
    # -- the hints, the questions, the role
    guard(
        "wd5-adv: only a rule that shows the claim takes the hints",
        FIELDS_HANDOFF,
        "    if rule.stage not in HINT_STAGES:",
        "test_a_run_whose_rule_shows_no_hint_takes_none",
        OPS_TESTS,
    ),
    guard(
        "wd5-adv: a run copies its hints once",
        FIELDS_HANDOFF,
        '    if target.exists():\n        raise HandoffStepError(f"{target} exists: a run\'s hints are copied once")',
        "test_a_run_copies_once_and_never_after_its_first_question",
        OPS_TESTS,
    ),
    guard(
        "wd5-adv: hints come before the first question",
        FIELDS_HANDOFF,
        '    if read_rounds(run):\n        raise HandoffStepError(\n            f"{run} has exported a round',
        "test_a_run_copies_once_and_never_after_its_first_question",
        OPS_TESTS,
    ),
    Case(
        "wd5-adv: a carried cell is not asked",
        FIELDS_HANDOFF,
        '        sid: [field for field in line["asked"] if (sid, field) not in carried]',
        '        sid: list(line["asked"])',
        "test_a_carried_cell_is_not_asked_and_its_siblings_are",
        OPS_TESTS,
    ),
    Case(
        "wd5-adv: a site with nothing left to ask asks nothing",
        FIELDS_HANDOFF,
        "    fields_of = {sid: fields for sid, fields in fields_of.items() if fields}",
        "    fields_of = dict(fields_of)",
        "test_a_site_whose_only_open_field_is_carried_asks_nothing",
        OPS_TESTS,
    ),
    Case(
        "wd5-adv: the wd5 brief records under the role",
        FIELDS_HANDOFF,
        '        "role_flag": f" --role {RULE_ROLE[R.RECHECK.name]}",',
        '        "role_flag": "",',
        "test_it_sends_the_agent_to_the_cache_and_records_under_the_role",
        OPS_TESTS,
    ),
    Case(
        "wd5-adv: the wd5 brief sends the agent to the cache",
        FIELDS_HANDOFF,
        '            "   ./.venv/Scripts/python.exe scripts/remediation/fields/handoff.py wiki-text "',
        '            "   ./.venv/Scripts/python.exe scripts/remediation/fields/handoff.py status "',
        "test_it_sends_the_agent_to_the_cache_and_records_under_the_role",
        OPS_TESTS,
    ),
    Case(
        "wd5-adv: the older briefs name no role",
        FIELDS_HANDOFF,
        '        "role_flag": "",\n        **BRIEF_PARTS[rule.name],',
        "        **BRIEF_PARTS[rule.name],",
        "test_the_older_lanes_briefs_name_no_role_and_no_cache",
        OPS_TESTS,
    ),
    guard(
        "wd5-adv: the older rules need no role",
        FIELDS_HANDOFF,
        "    if role is None:\n        return None",
        "test_the_older_rules_take_the_answers_they_always_took",
        OPS_TESTS,
    ),
    guard(
        "wd5-adv: an answer must name the role",
        FIELDS_HANDOFF,
        "    if RO.role_of(answer.answered_by) != role:",
        "test_an_answer_of_another_role_is_refused",
        OPS_TESTS,
    ),
    Case(
        "wd5-adv: an answer must carry the role's model",
        FIELDS_HANDOFF,
        "    return RO.answer_problem(answer.answered_by, answer.model, answered_at=answer.answered_at)",
        "    return None",
        "test_an_answer_whose_stamp_is_not_the_roles_model_is_refused",
        OPS_TESTS,
    ),
    Case(
        "wd5-adv: an import refuses an answer outside the role",
        FIELDS_HANDOFF,
        "            problem = role_problem(rule, answer)\n            if problem is not None:",
        "            problem = role_problem(rule, answer)\n            if False:",
        "test_an_answer_recorded_without_a_role_is_refused_by_name",
        OPS_TESTS,
    ),
    guard(
        "wd5-adv: an import cannot change the decisions the check was asked of",
        FIELDS_HANDOFF,
        "    if (run / ADV_SELECTED).exists():",
        "test_an_import_cannot_change_the_decisions_the_check_was_asked_of",
        OPS_TESTS,
    ),
    guard(
        "wd5-adv: a carried cell is not asked as well",
        FIELDS_HANDOFF,
        "        if twice:",
        "test_a_carried_cell_that_was_asked_as_well_is_refused",
        OPS_TESTS,
    ),
    Case(
        "wd5-adv: the carried decisions are decisions of the run",
        FIELDS_HANDOFF,
        '        decisions = sorted([*decisions, *carried], key=lambda d: (d["site_id"], d["field"]))',
        "        decisions = decisions",
        "test_the_import_writes_the_carried_decision_beside_the_answered_ones",
        OPS_TESTS,
    ),
    Case(
        "wd5-adv: the owner list counts a carried cell",
        OWNER_LIST,
        "    return CA.carried_cells(run) | {",
        "    return {",
        "test_the_owner_list_counts_a_carried_cell_among_the_cells_the_run_asked",
        OPS_TESTS,
    ),
    Case(
        "wd5-adv: the history holds WD3's pilot",
        FIELDS_POPULATION,
        'HISTORY_RUNS = ("wd3-pilot", R.ONE_FAMILY.stage, R.ONE_FAMILY_PERIOD.stage)',
        "HISTORY_RUNS = (R.ONE_FAMILY.stage, R.ONE_FAMILY_PERIOD.stage)",
        "test_the_history_holds_the_decisions_of_wd3s_pilot_too",
        WD5_TESTS,
    ),
    # -- what the plan reads and writes
    Case(
        "wd5-adv: a wd5 wave needs the re-check",
        FIELDS_PLAN,
        "        _require_adversarial(run)\n",
        "        pass\n",
        "test_a_wave_is_planned_only_from_the_decisions_the_check_was_applied_to",
        ADV_TESTS,
    ),
    Case(
        "wd5-adv: a wd5 wave needs the calibrations",
        FIELDS_PLAN,
        "        calibrations = _require_calibrated()\n",
        "        pass\n",
        "test_the_wave_is_planned_only_after_the_roles_passed_their_calibration",
        WD5_TESTS,
    ),
    guard(
        "wd5-adv: a calibration that is not passed everywhere is refused",
        CALIBRATE,
        "    if unmet:",
        "test_the_wave_is_planned_only_after_the_roles_passed_their_calibration",
        WD5_TESTS,
    ),
    Case(
        "wd5-adv: a failed verdict is no calibration",
        CALIBRATE,
        '        if path.stem in seals and json.loads(path.read_text(encoding="utf-8"))["passed"]',
        "        if path.stem in seals",
        "test_the_wave_is_planned_only_after_the_roles_passed_their_calibration",
        WD5_TESTS,
    ),
    Case(
        "wd5-adv: a calibration names the pool it passed",
        CALIBRATE,
        '        and seal["comparison"] == comparison',
        "        and True",
        "test_the_wave_is_planned_only_after_the_roles_passed_their_calibration",
        WD5_TESTS,
    ),
    Case(
        "wd5-adv: a calibration binds the role as it is now",
        CALIBRATE,
        '        and seal["role_sha256"] == RO.role_sha256(role)',
        "        and True",
        "test_the_wave_is_planned_only_after_the_roles_passed_their_calibration",
        WD5_TESTS,
    ),
    guard(
        "wd5-adv: a wave needs the applied marker",
        FIELDS_PLAN,
        "    if not applied.exists():",
        "test_a_wave_is_planned_only_from_the_decisions_the_check_was_applied_to",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a wave reads the decisions the re-check was applied to",
        FIELDS_PLAN,
        "    if _sha256_text(run / HO.DECISIONS_FILE) != pinned:",
        "test_a_wave_is_planned_only_from_the_decisions_the_check_was_applied_to",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: the journal's evidence carries the verdict",
        FIELDS_PLAN,
        '    if "adversarial" in decision:',
        "test_the_journal_evidence_of_a_written_cell_carries_the_verdict",
        ADV_TESTS,
    ),
    # -- the cells
    guard(
        "wd5-adv: a page that cannot be read is no passage",
        ADVERSARIAL,
        "    if read.failure:",
        "test_a_page_that_cannot_be_read_is_refused_by_name",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a quote the page no longer holds is refused",
        ADVERSARIAL,
        "    if not holding:",
        "test_a_quote_the_page_no_longer_holds_is_refused_by_name",
        ADV_TESTS,
    ),
    Case(
        "wd5-adv: the passage is read in the narrowest reading",
        ADVERSARIAL,
        "    _, reading, text = min(holding, key=lambda found: found[0])",
        "    _, reading, text = holding[0]",
        "test_a_json_page_is_read_in_the_narrowest_reading_that_holds_the_quote",
        ADV_TESTS,
    ),
    Case(
        "wd5-adv: a missing article gives no lead",
        ADVERSARIAL,
        '        if not page.get("missing"):',
        "        if True:",
        "test_a_missing_article_gives_no_lead",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a carried decision is read in the pages of its own run",
        ADVERSARIAL,
        '    if decision["via"] == CA.CARRIED:',
        "test_a_carried_decision_is_read_in_the_pages_of_the_run_it_was_made_in",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: only a wd5 run is selected",
        ADVERSARIAL,
        "    if not rule.recheck:",
        "test_only_a_wd5_run_with_every_field_decided_is_selected_once",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a share of keeps is a share",
        ADVERSARIAL,
        "    if not 0 < keep_share <= 1:",
        "test_a_share_outside_zero_and_one_is_refused",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: the cells are selected once",
        ADVERSARIAL,
        "    if (adv / CELLS_FILE).exists():",
        "test_only_a_wd5_run_with_every_field_decided_is_selected_once",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: the check is asked of the final decisions",
        ADVERSARIAL,
        '    if reask["fields"]:',
        "test_only_a_wd5_run_with_every_field_decided_is_selected_once",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a decided site the run never classified is refused",
        ADVERSARIAL,
        "    if missing:",
        "test_a_decision_of_a_site_the_run_never_classified_is_refused",
        ADV_TESTS,
    ),
    Case(
        "wd5-adv: a share of the keeps rounds up",
        ADVERSARIAL,
        "    wanted = math.ceil(round(keep_share * len(keeps), 6))",
        "    wanted = math.floor(round(keep_share * len(keeps), 6))",
        "test_the_share_of_the_keeps_is_rounded_up_and_not_by_a_float",
        ADV_TESTS,
    ),
    Case(
        "wd5-adv: a share of the keeps is not a float's",
        ADVERSARIAL,
        "    wanted = math.ceil(round(keep_share * len(keeps), 6))",
        "    wanted = math.ceil(keep_share * len(keeps))",
        "test_the_share_of_the_keeps_is_rounded_up_and_not_by_a_float",
        ADV_TESTS,
    ),
    Case(
        "wd5-adv: every replace is checked",
        ADVERSARIAL,
        '    replaces = sorted((d for d in decisions if d["decision"] == A.REPLACE), key=key)',
        '    replaces = sorted((d for d in decisions if d["decision"] == A.CLEAR), key=key)',
        "test_every_replace_and_a_seeded_tenth_of_the_keeps_are_checked",
        ADV_TESTS,
    ),
    # -- the question
    guard(
        "wd5-adv: a real cell shows the stored point",
        ADVERSARIAL,
        '    if cell["stored_point"] is not None:',
        "test_it_shows_the_decision_the_quote_and_the_passage",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: the lead of the sites own article is shown",
        ADVERSARIAL,
        "    if wiki is not None:",
        "test_the_lead_of_the_sites_own_article_is_shown",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: the bucket of a period is shown",
        ADVERSARIAL,
        '    if field == "period_start" and cell["value"] is not None:',
        "test_it_shows_the_decision_the_quote_and_the_passage",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: why the field was asked is shown",
        ADVERSARIAL,
        '    if cell["why_open"]:',
        "test_why_the_field_was_asked_is_shown",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: the page a value names is shown",
        ADVERSARIAL,
        '    if cell["value_page"]:',
        "test_the_page_a_source_url_value_names_is_shown",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a keep is checked against the stored value",
        ADVERSARIAL,
        '    if cell["decision"] == A.KEEP:',
        "test_a_keep_is_checked_against_the_stored_value",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a re-ask says why",
        ADVERSARIAL,
        "    if note:",
        "test_a_re_ask_says_why_the_last_answer_could_not_be_used",
        ADV_TESTS,
    ),
    # -- the answer
    guard(
        "wd5-adv: an answer holds the asked field",
        ADVERSARIAL,
        "    if not isinstance(fields, dict) or set(fields) != {field}:",
        "test_what_is_not_in_shape_is_refused_by_name",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: an answer holds the four keys",
        ADVERSARIAL,
        "    if not isinstance(row, dict) or set(row) != FIELD_KEYS:",
        "test_what_is_not_in_shape_is_refused_by_name",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a check answers confirm, reject or unclear",
        ADVERSARIAL,
        "    if decision not in VERDICTS:",
        "test_what_is_not_in_shape_is_refused_by_name",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: the value of a check is null",
        ADVERSARIAL,
        '    if row["value"] is not None:',
        "test_what_is_not_in_shape_is_refused_by_name",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a reason is a sentence",
        ADVERSARIAL,
        "    if not isinstance(reasoning, str) or len(reasoning.strip()) < MIN_REASON_CHARS:",
        "test_what_is_not_in_shape_is_refused_by_name",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a confirm carries no quote",
        ADVERSARIAL,
        "    if decision == CONFIRM and quotes:",
        "test_what_is_not_in_shape_is_refused_by_name",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a counter-quote is at most three",
        ADVERSARIAL,
        "    if len(quotes) > MAX_COUNTER_QUOTES:",
        "test_what_is_not_in_shape_is_refused_by_name",
        ADV_TESTS,
    ),
    # -- the rounds
    guard(
        "wd5-adv: a round 0 is exported once",
        ADVERSARIAL,
        "    if read_rounds(adv):",
        "test_one_question_per_cell_in_batches_by_country_and_name",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a round gets a directory of its own",
        ADVERSARIAL,
        "    if target.exists() and any(target.iterdir()):",
        "test_a_round_needs_a_directory_of_its_own",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: nothing is exported before the cells are selected",
        ADVERSARIAL,
        '    if not path.exists():\n        raise AdversarialError(f"{path} is missing - run `select` first")',
        "test_nothing_is_exported_before_the_cells_are_selected",
        ADV_TESTS,
    ),
    Case(
        "wd5-adv: a re-ask needs a round before it",
        ADVERSARIAL,
        '    rounds = read_rounds(adv)\n    if not rounds:\n        raise AdversarialError("nothing was exported")',
        '    rounds = read_rounds(adv)\n    if False:\n        raise AdversarialError("nothing was exported")',
        "test_a_re_ask_needs_a_round_before_it",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a re-ask needs the round before it imported",
        ADVERSARIAL,
        '    if not path.exists() or json.loads(path.read_text(encoding="utf-8"))["after_round"] != last:',
        "test_a_re_ask_needs_the_round_before_it_imported",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: there is something to ask again",
        ADVERSARIAL,
        "    if not reask:",
        "test_the_re_ask_goes_to_a_new_agent_and_is_decided_after_one_more_round",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: an answer is checked against its round",
        ADVERSARIAL,
        '    if label not in record["batches"].get(batch_id, []):',
        "test_check_answer_names_the_shape_problem",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a brief is of a batch of the round",
        ADVERSARIAL,
        '    if batch_id not in record["batches"]:',
        "test_the_brief_names_the_role_the_model_and_the_cache",
        ADV_TESTS,
    ),
    # -- the import
    guard(
        "wd5-adv: an answer must name the adversarial role",
        ADVERSARIAL,
        "    if RO.role_of(answer.answered_by) != ROLE:",
        "test_an_answer_recorded_without_the_role_is_refused_by_name",
        ADV_TESTS,
    ),
    Case(
        "wd5-adv: an answer must carry the adversarial role's model",
        ADVERSARIAL,
        "    return RO.answer_problem(answer.answered_by, answer.model, answered_at=answer.answered_at)",
        "    return None",
        "test_an_answer_stamped_with_another_model_is_refused",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: the re-check import refuses an answer outside the role",
        ADVERSARIAL,
        "            if problem is not None:",
        "test_an_answer_recorded_without_the_role_is_refused_by_name",
        ADV_TESTS,
    ),
    Case(
        "wd5-adv: nothing is imported before anything is exported",
        ADVERSARIAL,
        '    rounds = sorted(read_rounds(adv), key=lambda r: r["round"])\n    if not rounds:',
        '    rounds = sorted(read_rounds(adv), key=lambda r: r["round"])\n    if False:',
        "test_nothing_is_imported_before_anything_is_exported",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: nothing is imported before every answer is in",
        ADVERSARIAL,
        "        if not check.ok:",
        "test_nothing_is_imported_before_every_answer_is_in",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: the manifest is the round's record",
        ADVERSARIAL,
        "        if set(manifest) != asked:",
        "test_a_manifest_that_is_not_the_rounds_record_is_refused",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a question is answered as it was asked",
        ADVERSARIAL,
        '            if OH.prompt_sha256(prompt) != line["prompt_sha256"]:',
        "test_an_exported_prompt_that_changed_is_refused",
        ADV_TESTS,
    ),
    Case(
        "wd5-adv: a counter-quote that is not in its page is reported",
        ADVERSARIAL,
        '        if q["outcome"] != Q.FOUND\n',
        '        if q["outcome"] == Q.FOUND\n',
        "test_a_counter_quote_is_found_in_its_page_or_reported",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: no answer is pending",
        ADVERSARIAL,
        "    if not attempts:",
        "test_the_state_of_a_cell",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a decisive answer is the cell's state",
        ADVERSARIAL,
        '    if last["verdict"] in (CONFIRM, REJECT):',
        "test_the_state_of_a_cell",
        ADV_TESTS,
    ),
    Case(
        "wd5-adv: an undecided answer is final after the last round",
        ADVERSARIAL,
        '    return (UNCLEAR if last["round"] >= MAX_ROUND else REASK), last',
        '    return (UNCLEAR if last["round"] > MAX_ROUND else REASK), last',
        "test_the_state_of_a_cell",
        ADV_TESTS,
    ),
    # -- the apply
    guard(
        "wd5-adv: the re-check is applied once",
        ADVERSARIAL,
        "    if (adv / APPLIED_FILE).exists():",
        "test_it_is_applied_once",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a half-applied re-check is named",
        ADVERSARIAL,
        "    if (adv / PRE_FILE).exists():",
        "test_a_half_applied_check_is_named",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: the decisions are those the cells were selected from",
        ADVERSARIAL,
        '    if _sha256_text(run / HO.DECISIONS_FILE) != selection["decisions_sha256"]:',
        "test_decisions_that_changed_since_the_selection_are_refused",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: the apply needs the import",
        ADVERSARIAL,
        '    if not path.exists():\n        raise AdversarialError(f"{path} is missing - import the answers first")',
        "test_the_apply_needs_the_import",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a cell without its final verdict blocks the apply",
        ADVERSARIAL,
        "    if waiting:",
        "test_a_cell_without_its_final_verdict_blocks_the_apply",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a decision nobody checked is left as it was",
        ADVERSARIAL,
        "        if cell not in cells:",
        "test_a_decision_nobody_checked_is_left_as_it_was",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: a confirm stands with its verdict",
        ADVERSARIAL,
        "    if state == CONFIRM:",
        "test_a_confirm_stands_a_reject_is_unresolved_an_unclear_is_held",
        ADV_TESTS,
    ),
    Case(
        "wd5-adv: an unclear is held, not rejected",
        ADVERSARIAL,
        "    outcome = A.UNRESOLVED if state == REJECT else HO.HELD",
        "    outcome = A.UNRESOLVED",
        "test_an_unclear_after_the_last_round_is_held",
        ADV_TESTS,
    ),
    guard(
        "wd5-adv: the owner is given the rejected and the held",
        ADVERSARIAL,
        "        if state != CONFIRM:",
        "test_the_owner_is_given_every_rejected_and_held_cell",
        ADV_TESTS,
    ),
    # -- the calibration pools
    guard(
        "wd5-adv: a pool is built once",
        POOLS,
        "    if out.exists() and any(out.iterdir()):",
        "test_a_pool_is_built_once_in_a_directory_of_its_own",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: a MiniMax answer is no gold",
        POOLS,
        "    if stamp == OH.MINIMAX_MODEL:",
        "test_a_site_a_minimax_model_answered_is_never_ground_truth",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: an answer without a known stamp is no gold",
        POOLS,
        "    if stamp not in OH.ANSWER_MODELS.values():",
        "test_an_answer_that_carries_no_known_stamp_is_no_gold",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: a run without a round 0 is refused",
        POOLS,
        '        if not rounds or rounds[0]["round"] != 0:',
        "test_a_run_that_asked_nothing_is_refused_by_name",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: only a round 0 answer is gold",
        POOLS,
        '                    (d := decisions.get((label, f))) is not None and d["round"] == 0 for f in fields\n',
        "                    (d := decisions.get((label, f))) is not None for f in fields\n",
        "test_a_field_counted_only_after_a_re_ask_makes_its_site_ineligible",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a site is drawn once",
        POOLS,
        "            while lines[field] and lines[field][-1] in picked:",
        "            while lines[field] and False:",
        "test_a_field_with_no_sites_left_gives_its_turn_to_the_others",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a draw stops at its size",
        POOLS,
        "            if lines[field] and len(picked) < size:",
        "            if lines[field]:",
        "test_the_draw_goes_round_robin_over_the_fields",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: too few eligible sites are refused",
        POOLS,
        '    if len(picked) < size:\n        raise PoolError(f"only {len(picked)} WD1 sites are eligible',
        "test_more_sites_than_are_eligible_is_refused_by_name",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: only the first bucket's edge is the edge case",
        POOLS,
        "            edge = edge or (FIRST_BUCKET in reached and len(reached) > 1)",
        "            edge = edge or len(reached) > 1",
        "test_an_age_near_another_buckets_edge_is_no_edge_case",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: an age that is not accepted as a year says the reader was the obstacle",
        POOLS,
        "not readable|not accepted|",
        "not readable|",
        "test_a_year_worked_out_from_an_age_that_is_not_accepted_says_the_reader_was_the_obstacle",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: a MiniMax reasoning is no BP gold",
        POOLS,
        '            if "minimax" in str(a.get("model") or "").lower():',
        "test_a_minimax_reasoning_neither_dates_nor_cleans_a_claude_candidate",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a BP run that is not there is refused",
        POOLS,
        "        for a in POP._read_jsonl(run / HO.ATTEMPTS_FILE):",
        "        for a in HO._read_jsonl(run / HO.ATTEMPTS_FILE):",
        "test_a_run_file_that_is_not_there_is_refused_not_skipped",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: a BP candidate was left without a period",
        POOLS,
        "        if final.get(site) not in (A.CLEAR, A.UNRESOLVED, HO.HELD) or site not in lines:",
        "test_a_site_is_clean_when_one_bucket_holds_and_the_reader_was_the_obstacle",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a clean candidate says the reader was the obstacle",
        POOLS,
        "            and any(UNREADABLE.search(t) for t in stated)",
        "            and True",
        "test_a_site_is_clean_when_one_bucket_holds_and_the_reader_was_the_obstacle",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a clean candidate is not disputed",
        POOLS,
        "            and not any(DISPUTED.search(t) for t in stated)",
        "            and True",
        "test_a_site_is_clean_when_one_bucket_holds_and_the_reader_was_the_obstacle",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: a named BP site the candidates lack is refused",
        POOLS,
        "        if not found:",
        "test_a_named_site_the_candidates_lack_is_refused_by_name",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: a BP pool needs an edge case",
        POOLS,
        "    if not edges:",
        "test_a_pool_without_an_edge_case_is_refused",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: the BP fill stops at its size",
        POOLS,
        "        if len(picked) >= size:",
        "test_the_named_sites_the_edge_case_and_a_seeded_fill",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: too few clean BP candidates are refused",
        POOLS,
        '    if len(picked) < size:\n        raise PoolError(f"only {len(picked)} clean BP',
        "test_too_few_clean_candidates_is_refused_by_count",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: two decisions are the same word",
        POOLS,
        "    if _word(old) != _word(new):",
        "test_two_decisions_are_the_same_in_the_terms_the_database_keeps_the_value",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: only a replace has a value to compare",
        POOLS,
        "    if _word(old) != A.REPLACE:",
        "test_two_decisions_are_the_same_in_the_terms_the_database_keeps_the_value",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: two points within a kilometre are the same",
        POOLS,
        "        return A._km(_point(left), _point(right)) <= A.KEEP_KM",
        "        return A._km(_point(left), _point(right)) <= A.KEEP_KM * 100",
        "test_two_decisions_are_the_same_in_the_terms_the_database_keeps_the_value",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: two starts in one bucket are the same",
        POOLS,
        "        return C.bucket(int(left)) == C.bucket(int(right))",
        "        return int(left) == int(right)",
        "test_two_decisions_are_the_same_in_the_terms_the_database_keeps_the_value",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: an unreadable answer is unanswered",
        POOLS,
        "        if old is None or new is None:",
        "test_an_answer_that_is_not_the_field_shape_is_unanswered_not_agreement",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: only the cells both decide are agreement",
        POOLS,
        "            if gold is None or _word(gold) in UNDECIDED or _word(verdict) in UNDECIDED:",
        "test_only_the_cells_both_sides_decide_are_agreement",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: the undecided rate is measured against the gold's",
        POOLS,
        "        undecided_excess=round(fresh_rate - gold_rate, 4),",
        "        undecided_excess=round(fresh_rate, 4),",
        "test_a_gold_that_decided_nothing_is_a_rate_of_its_own",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: a BP answer not in shape is a miss",
        POOLS,
        "    if answer is None:",
        "test_every_other_outcome_is_a_miss_with_its_reason",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: an unresolved BP answer is a miss",
        POOLS,
        '    if answer["decision"] not in (A.REPLACE, A.KEEP):',
        "test_every_other_outcome_is_a_miss_with_its_reason",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: a BP answer whose quote was not found is a miss",
        POOLS,
        '    if not attempt["counted"]:',
        "test_every_other_outcome_is_a_miss_with_its_reason",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a BP answer lies in an accepted bucket",
        POOLS,
        "    return None if bucket in expected else",
        "    return None if bucket else",
        "test_the_edge_case_accepts_either_bucket_and_no_other",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: the BP pool needs the imported calibration run",
        POOLS,
        "    if not attempts_file.exists():",
        "test_the_calibration_run_must_have_been_imported",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: a BP site nobody answered is unanswered",
        POOLS,
        "        if site not in fresh or attempt is None:",
        "test_a_site_nobody_answered_is_unanswered_never_a_hit",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: an adversarial cell nobody answered is unanswered",
        POOLS,
        "        if cell not in fresh:",
        "test_a_cell_nobody_answered_is_unanswered_and_leaves_the_rates_alone",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: the calibration run gets the frozen cells",
        POOLS,
        "    if (run / AD.CELLS_FILE).exists():",
        "test_a_checker_that_rejects_the_wrong_and_confirms_the_right_passes",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: the calibration run's round has notes",
        POOLS,
        '    round_.setdefault("notes", {})',
        "    pass",
        "test_the_pool_seals_prepares_and_agrees_with_itself",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: the calibration run's round has the model",
        POOLS,
        '    round_.setdefault("model", source.get("model"))',
        "    pass",
        "test_the_pool_seals_and_prepares_as_a_truth_pool",
        POOL_TESTS,
    ),
    # -- the tier move of the field researcher, the enrich writer, the known-truth pool (2026-10-09)
    guard(
        "wd5-adv: a registry that is not where the applied moves end",
        ROLES_PY,
        "        if roles[name].model != model:",
        "test_a_registry_that_moved_without_its_record_is_refused",
        ROLES_TESTS,
    ),
    guard(
        "wd5-adv: a tier move of more than one tier",
        ROLES_PY,
        '        if not owner and move["to"] != next_tier(move["from"]):',
        "test_a_registry_that_moved_without_its_record_is_refused",
        ROLES_TESTS,
    ),
    guard(
        "wd5-adv: a chain of tier moves that does not join",
        ROLES_PY,
        '        if move["from"] != ended.get(name, move["from"]):',
        "test_a_registry_that_moved_without_its_record_is_refused",
        ROLES_TESTS,
    ),
    guard(
        "wd5-adv: a tier move of a role nobody registered",
        ROLES_PY,
        "        if name not in roles:",
        "test_a_registry_that_moved_without_its_record_is_refused",
        ROLES_TESTS,
    ),
    Case(
        "wd5-adv: a thin record of a tier move",
        ROLES_PY,
        "        elif set(move) != _ESCALATION_KEYS or not all(str(v).strip() for v in move.values()):",
        "        elif False:",
        "test_a_registry_that_moved_without_its_record_is_refused",
        ROLES_TESTS,
    ),
    Case(
        # since owner decisions D153 and D157 the registry holds one model for every role; where
        # the writer stood until then is the `from` of its D153 move, which the test's registry is
        # built from
        "wd5-adv: the lane E writer follows the researcher to Opus",
        ROLES_PY,
        '    _uncalibrated_move("D153", "enrich_writer", "claude-sonnet-5-5", "high"),',
        '    _uncalibrated_move("D153", "enrich_writer", "claude-opus-5-5", "high"),',
        "test_the_enrich_writer_stays_on_sonnet_under_its_own_calibration_set",
        ROLES_TESTS,
    ),
    Case(
        "wd5-adv: lane E answers as the field researcher",
        FIELDS.parent / "wc" / "prompts_enrich.py",
        'WRITER_ROLE = "enrich_writer"',
        'WRITER_ROLE = "field_researcher"',
        "test_each_brief_records_its_answer_in_the_role_d6_registers",
        "tests/remediation/test_enrich_model.py",
    ),
    Case(
        "wd5-adv: the wd5 brief names a model of its own",
        FIELDS_HANDOFF,
        "RECHECK_MODEL = RO.role(RULE_ROLE[R.RECHECK.name]).model",
        'RECHECK_MODEL = "claude-opus-5-5"',
        "test_the_brief_names_a_model_that_is_a_parameter",
        "tests/remediation/test_fields_wd5.py",
    ),
    Case(
        "wd5-adv: the dispute brief calls its researcher by a fixed family",
        FIELDS.parent / "wc" / "disputes.py",
        "    family = OH.ANSWER_FAMILIES[model]",
        '    family = "opus"',
        "test_the_research_round_asks_one_question_per_candidate",
        "tests/remediation/test_disputes.py",
    ),
    Case(
        "wd5-adv: the checker's calibration is the old comparison",
        POOLS,
        '    ("adversarial", COMPARISON_ADV_KNOWN),',
        '    ("adversarial", "adv-truth"),',
        "test_the_gate_names_the_researchers_two_pools_and_the_known_truth_checker",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a perturbed start in the next bucket",
        POOLS,
        "if abs(i - here) >= MIN_BUCKET_GAP]",
        "if abs(i - here) >= 1]",
        "test_a_wrong_start_lies_at_least_three_buckets_from_the_true_one",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a wrong type a quote holds a word of",
        POOLS,
        "        and not any(A.holds_stem(text, stem) for text in texts for stem in A.type_stems(t))",
        "        and True",
        "test_a_wrong_type_is_none_a_quote_holds_a_word_of_nor_one_the_item_names",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a wrong type the item's classes name",
        POOLS,
        "        if t != true_type and t not in named",
        "        if t != true_type",
        "test_a_wrong_type_is_none_a_quote_holds_a_word_of_nor_one_the_item_names",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a point moved only a few km",
        POOLS,
        "    km = rng.uniform(MIN_MOVE_KM, MAX_MOVE_KM)",
        "    km = rng.uniform(1.0, 5.0)",
        "test_a_moved_point_is_forty_to_one_hundred_twenty_km_away",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a cell carries its own reasoning",
        POOLS,
        '"model": None, "reasoning": NEUTRAL_REASONING, "value_page": None,',
        '"model": None, "reasoning": "Verified.", "value_page": None,',
        "test_a_cell_tells_nothing_but_its_value_and_its_quotes",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a cell is a replace, not a keep",
        POOLS,
        '"stored": stored, "decision": A.KEEP,',
        '"stored": stored, "decision": A.REPLACE,',
        "test_a_cell_tells_nothing_but_its_value_and_its_quotes",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: an entry of another site's name",
        POOLS,
        '        if line["name"] != entry.name:',
        "test_an_entry_that_is_not_the_site_or_the_article_it_names_is_refused",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: a sentence the article does not hold",
        POOLS,
        "        if not held:",
        "test_an_entry_that_is_not_the_site_or_the_article_it_names_is_refused",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: a site the wd5 run never classified",
        POOLS,
        "        if line is None:",
        "test_an_entry_that_is_not_the_site_or_the_article_it_names_is_refused",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: a site the cache holds no article of",
        POOLS,
        "        if not pages:",
        "test_a_site_the_wiki_cache_holds_no_article_of_is_refused",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a keep with one source",
        POOLS,
        'len(d["quotes"]) >= 2',
        'len(d["quotes"]) >= 1',
        "test_wd1_keeps_are_the_counted_two_quote_keeps_whose_quotes_were_found",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a keep with a quote nobody found",
        POOLS,
        'all(q["outcome"] == Q.FOUND for q in d["quotes"])',
        "True",
        "test_wd1_keeps_are_the_counted_two_quote_keeps_whose_quotes_were_found",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a known-right start the quotes do not give",
        POOLS,
        '        return int(d["stored"]) == int(d["value"])',
        "        return True",
        "test_a_keep_whose_stored_value_is_not_the_quoted_one_is_no_known_right_cell",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a known-right point off the quoted one",
        POOLS,
        "<= EXACT_POINT_KM",
        "<= 1000.0",
        "test_a_keep_whose_stored_value_is_not_the_quoted_one_is_no_known_right_cell",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a pool cell that tells its open reason",
        POOLS,
        '    cell["why_open"] = cell["made"] = None',
        "    pass",
        "test_a_cell_tells_nothing_but_its_value_and_its_quotes",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a site used by two cells",
        POOLS,
        '                taken.add(keep.decision["site_id"])',
        "                pass",
        "test_a_site_is_in_the_pool_once",
        POOL_TESTS,
    ),
    guard(
        "wd5-adv: a cell twice in the pool",
        POOLS,
        "    if len(set(ids)) != len(ids):",
        "test_a_table_that_names_a_site_twice_is_refused",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: the seal bounds the undecided cells of a pool where unclear is a miss",
        POOLS,
        "        if comparison == COMPARISON_DECIDED",
        "        if comparison != COMPARISON_BP",
        "test_the_seal_command_is_the_checkers_with_its_own_comparison_and_no_undecided_bound",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: a rate exactly at the threshold fails",
        POOLS,
        'if rates[c] is None or rates[c] < sealed["threshold"]',
        'if rates[c] is None or rates[c] <= sealed["threshold"]',
        "test_the_rate_of_each_class_is_its_own_and_both_must_hold",
        POOL_TESTS,
    ),
    Case(
        "wd5-adv: an unclear answer is a hit",
        POOLS,
        '        if verdict == entry["expected"]:',
        '        if verdict in (entry["expected"], AD.UNCLEAR):',
        "test_an_unclear_or_malformed_answer_is_a_miss_in_its_class",
        POOL_TESTS,
    ),
]
CASES += WD5_ADV_CASES


# ---------------- the release of a held verdict (2026-10-09): calibrate_claude.py release/require_passed
RELEASE_TESTS = "tests/remediation/test_calibrate_claude.py"
RELEASE_CASES: list[Case] = [
    guard(
        "release: a passed verdict is not released",
        CALIBRATE,
        '    if held["passed"]:',
        "test_a_passed_verdict_is_not_released",
        RELEASE_TESTS,
    ),
    guard(
        "release: a verdict with a tier move is not released",
        CALIBRATE,
        '    if held["tier_move"] is not None:',
        "test_a_verdict_with_a_tier_move_is_moved_not_released",
        RELEASE_TESTS,
    ),
    guard(
        "release: only a held verdict is released",
        CALIBRATE,
        '    if not held.get("held"):',
        "test_a_failed_verdict_that_is_not_held_is_not_released",
        RELEASE_TESTS,
    ),
    guard(
        "release: the verdict is the seal's role",
        CALIBRATE,
        '    if held["role"] != sealed["role"]:',
        "test_a_verdict_of_another_role_than_the_seal_is_not_released",
        RELEASE_TESTS,
    ),
    guard(
        "release: it names who decided",
        CALIBRATE,
        "    if not decided_by.strip():",
        "test_a_release_names_who_decided_and_why",
        RELEASE_TESTS,
    ),
    guard(
        "release: it names why",
        CALIBRATE,
        "    if not reason.strip():",
        "test_a_release_names_who_decided_and_why",
        RELEASE_TESTS,
    ),
    guard(
        "release: it needs evidence",
        CALIBRATE,
        "    if not evidence:",
        "test_a_release_needs_evidence_that_exists_once_each",
        RELEASE_TESTS,
    ),
    guard(
        "release: evidence is a file",
        CALIBRATE,
        "        if not file.is_file():\n"
        '            raise CalibrationError(f"evidence {file} is not a file")',
        "test_a_release_needs_evidence_that_exists_once_each",
        RELEASE_TESTS,
    ),
    guard(
        "release: evidence is named once",
        CALIBRATE,
        "    if len(set(files)) != len(files):",
        "test_a_release_needs_evidence_that_exists_once_each",
        RELEASE_TESTS,
    ),
    Case(
        "release: the role is unchanged since the seal",
        CALIBRATE,
        "    _need_unchanged_role(sealed)\n    verdict_path = root / VERDICTS_DIR",
        "    verdict_path = root / VERDICTS_DIR",
        "test_a_release_of_a_role_that_changed_after_the_seal_is_refused",
        RELEASE_TESTS,
    ),
    Case(
        "release: a release stands only for a held verdict's own release file",
        CALIBRATE,
        '        if path.stem in seals and (root / RELEASES_DIR / f"{path.stem}.json").exists()',
        "        if path.stem in seals",
        "test_a_held_verdict_without_its_release_does_not_stand",
        RELEASE_TESTS,
    ),
    guard(
        "release: a release is checked against what it rests on",
        CALIBRATE,
        "        if how == RELEASED:",
        "test_a_release_whose_binding_changed_is_refused_by_name",
        RELEASE_TESTS,
    ),
    guard(
        "release: the verdict is unchanged since the release",
        CALIBRATE,
        '    if record["verdict_sha256"] != sha256_file(verdict_path):',
        "test_a_release_whose_binding_changed_is_refused_by_name",
        RELEASE_TESTS,
    ),
    guard(
        "release: the seal is unchanged since the release",
        CALIBRATE,
        '    if record["seal_sha256"] != seal_sha256(seal) or record["role_sha256"] != seal["role_sha256"]:',
        "test_a_release_whose_binding_changed_is_refused_by_name",
        RELEASE_TESTS,
    ),
    guard(
        "release: the evidence is still there",
        CALIBRATE,
        "        if not file.is_file():\n"
        '            raise CalibrationError(f"{moved}: evidence {file} is gone")',
        "test_a_release_whose_binding_changed_is_refused_by_name",
        RELEASE_TESTS,
    ),
    guard(
        "release: the evidence is unchanged",
        CALIBRATE,
        '        if sha256_file(file) != item["sha256"]:',
        "test_a_release_whose_binding_changed_is_refused_by_name",
        RELEASE_TESTS,
    ),
    guard(
        "release: the release names the seal's calibration and role",
        CALIBRATE,
        '    if record["calibration_id"] != calibration_id or record["role"] != seal["role"]:',
        "test_a_release_naming_another_calibration_or_role_does_not_stand",
        RELEASE_TESTS,
    ),
    Case(
        "release: a release beside a passed verdict is refused",
        CALIBRATE,
        '    elif verdict["passed"] or verdict["tier_move"] is not None or not verdict.get("held"):',
        '    elif verdict["tier_move"] is not None or not verdict.get("held"):',
        "test_a_release_beside_a_passed_verdict_is_not_a_release",
        RELEASE_TESTS,
    ),
    Case(
        "release: a release beside a verdict with a tier move is refused",
        CALIBRATE,
        '    elif verdict["passed"] or verdict["tier_move"] is not None or not verdict.get("held"):',
        '    elif verdict["passed"] or not verdict.get("held"):',
        "test_a_release_beside_a_verdict_with_a_tier_move_does_not_stand",
        RELEASE_TESTS,
    ),
    Case(
        "release: a release beside a verdict that is not held is refused",
        CALIBRATE,
        '    elif verdict["passed"] or verdict["tier_move"] is not None or not verdict.get("held"):',
        '    elif verdict["passed"] or verdict["tier_move"] is not None:',
        "test_a_release_beside_a_failed_verdict_that_is_not_held_does_not_stand",
        RELEASE_TESTS,
    ),
    guard(
        "release: a release rests on evidence",
        CALIBRATE,
        '    if not record["evidence"]:',
        "test_a_release_with_no_evidence_does_not_stand",
        RELEASE_TESTS,
    ),
    Case(
        "release: the wave records how each calibration stands",
        FIELDS_PLAN,
        '        record["calibrations"] = result["calibrations"] = calibrations\n',
        "        pass\n",
        "test_a_released_calibration_is_named_released_in_the_wave",
        WD5_TESTS,
    ),
    Case(
        "release: a pass is named passed before a release",
        CALIBRATE,
        "    candidates += [\n        (path.stem, seals[path.stem], RELEASED)",
        "    candidates = [\n        (path.stem, seals[path.stem], RELEASED)",
        "test_a_pass_is_named_passed_and_is_preferred_to_a_release",
        RELEASE_TESTS,
    ),
]
CASES += RELEASE_CASES


# ---------------- owner decision D36 (2026-10-09): owner moves, owner-decision releases, candidate-model
# trials and the recorded batch sizes
OPUS_HANDOFF = REPO / "scripts/remediation/opus_handoff.py"
D36_CASES: list[Case] = [
    # ---- roles.py: the owner move and the candidate model
    guard(
        "d36: an owner move names a decision id",
        ROLES_PY,
        '    if not _DECISION.fullmatch(move["decision"]):',
        "test_a_thin_or_unknown_owner_move_is_refused",
        ROLES_TESTS,
    ),
    guard(
        "d36: an owner move names registrable models",
        ROLES_PY,
        "        if move[end] not in OH.NEW_ANSWER_MODELS:",
        "test_a_thin_or_unknown_owner_move_is_refused",
        ROLES_TESTS,
    ),
    guard(
        "d36: an owner move moves something",
        ROLES_PY,
        '    if move["from"] == move["to"]:',
        "test_a_thin_or_unknown_owner_move_is_refused",
        ROLES_TESTS,
    ),
    guard(
        "d36: an owner move names a known effort",
        ROLES_PY,
        '    if move["effort"] not in EFFORTS:',
        "test_a_thin_or_unknown_owner_move_is_refused",
        ROLES_TESTS,
    ),
    guard(
        "d36: the registry stands at the effort of the last owner move",
        ROLES_PY,
        "        if roles[name].effort != level:",
        "test_a_registry_that_left_its_owner_move_is_refused_in_model_and_in_effort",
        ROLES_TESTS,
    ),
    guard(
        "d36: an owner decision must have been applied",
        ROLES_PY,
        "    if move is None:",
        "test_require_owner_move_names_what_is_missing",
        ROLES_TESTS,
    ),
    guard(
        "d36: an owner decision releases the model the owner kept",
        ROLES_PY,
        "    if entry.model != model:",
        "test_require_owner_move_names_what_is_missing",
        ROLES_TESTS,
    ),
    guard(
        "d36: the decision's move ends at the verdict's model",
        ROLES_PY,
        '    if move["to"] != model:',
        "test_an_owner_decision_does_not_reach_past_a_later_move_of_the_role",
        ROLES_TESTS,
    ),
    guard(
        "d36: the move rests on the calibration released",
        ROLES_PY,
        '    if calibration_id not in move["evidence"]:',
        "test_require_owner_move_names_what_is_missing",
        ROLES_TESTS,
    ),
    guard(
        "d36: a candidate is a registrable model",
        ROLES_PY,
        "    if model_id not in OH.NEW_ANSWER_MODELS:",
        "test_a_candidate_is_a_registrable_model_that_is_not_the_registered_one",
        ROLES_TESTS,
    ),
    guard(
        "d36: a candidate is not the registered model",
        ROLES_PY,
        "    if model_id == registered:",
        "test_a_candidate_is_a_registrable_model_that_is_not_the_registered_one",
        ROLES_TESTS,
    ),
    Case(
        "d36: a candidate digest is the entry with the candidate",
        ROLES_PY,
        '            "model": entry.model if model is None else model,',
        '            "model": entry.model,',
        "test_a_candidate_digest_is_the_entry_with_the_candidate_and_leaves_the_registry_alone",
        ROLES_TESTS,
    ),
    Case(
        "d36: a candidate stamp is the candidate's",
        ROLES_PY,
        "    expected = OH.ANSWER_MODELS[model_id]\n    if stamp != expected:",
        "    expected = OH.ANSWER_MODELS[model_id]\n    if False:",
        "test_a_candidate_stamp_is_the_stamp_of_the_candidate_only",
        ROLES_TESTS,
    ),
    # ---- opus_handoff.py: the recorder of a trial
    Case(
        "d36: a registered answer names the registered model",
        OPUS_HANDOFF,
        "            if args.candidate_model is None:\n                roles.require_model(",
        "            if True:\n                roles.require_model(",
        "test_answer_of_a_candidate_trial_records_the_role_and_the_candidates_stamp",
        ROLES_TESTS,
    ),
    Case(
        "d36: a trial answer names a candidate",
        OPUS_HANDOFF,
        "                roles.candidate_model(args.role, args.candidate_model)\n",
        "                pass\n",
        "test_a_candidate_trial_answer_names_a_candidate_that_is_not_the_registered_model",
        ROLES_TESTS,
    ),
    guard(
        "d36: a trial answer is the candidate's",
        OPUS_HANDOFF,
        "                if args.model != args.candidate_model:",
        "test_a_candidate_trial_answer_names_a_candidate_that_is_not_the_registered_model",
        ROLES_TESTS,
    ),
    guard(
        "d36: a trial answer needs a role",
        OPUS_HANDOFF,
        '    if args.command == "answer" and args.candidate_model is not None and args.role is None:',
        "test_a_candidate_trial_answer_needs_a_role",
        ROLES_TESTS,
    ),
    # ---- calibrate_claude.py: the release under an owner decision
    Case(
        "d36: release asks the owner decision",
        CALIBRATE,
        "    else:\n        check_owner_release(\n"
        '            held, owner_decision, candidate=sealed.get("candidate_model") is not None\n'
        "        )",
        "    else:\n        pass",
        "test_an_owner_decision_nobody_applied_releases_nothing",
        RELEASE_TESTS,
    ),
    guard(
        "d36: an owner decision does not release a candidate trial",
        CALIBRATE,
        "    if candidate:",
        "test_an_owner_decision_does_not_release_a_candidate_trial",
        RELEASE_TESTS,
    ),
    guard(
        "d36: an owner decision releases a verdict with a tier move",
        CALIBRATE,
        '    if verdict["tier_move"] is None:',
        "test_an_owner_decision_releases_only_a_verdict_that_has_a_tier_move",
        RELEASE_TESTS,
    ),
    Case(
        "d36: an owner decision does not release a pass",
        CALIBRATE,
        '    if verdict["passed"]:\n        raise CalibrationError(f"{calibration_id} passed: there is nothing to release")',
        '    if False:\n        raise CalibrationError(f"{calibration_id} passed: there is nothing to release")',
        "test_an_owner_decision_releases_only_a_verdict_with_a_tier_move",
        "tests/remediation/test_teaser_calibrate_release.py",
    ),
    Case(
        "d36: the gate asks the owner decision again",
        CALIBRATE,
        "    if decision is not None:\n        try:\n            check_owner_release(",
        "    if False:\n        try:\n            check_owner_release(",
        "test_a_forged_owner_release_is_checked_again_at_the_gate",
        RELEASE_TESTS,
    ),
    guard(
        "d36: the gate names an owner decision",
        CALIBRATE,
        '            if "owner_decision" in record:',
        "test_a_gate_names_a_release_under_an_owner_decision",
        RELEASE_TESTS,
    ),
    # ---- calibrate_claude.py: the candidate-model trial
    guard(
        "d36: a seal checks the candidate",
        CALIBRATE,
        "    if candidate_model is not None:\n        RO.candidate_model(role, candidate_model)",
        "test_a_candidate_must_be_another_registrable_model",
        RELEASE_TESTS,
    ),
    Case(
        "d36: a trial seal binds the entry with the candidate",
        CALIBRATE,
        '        "role_sha256": RO.role_sha256(role, model=candidate_model),',
        '        "role_sha256": RO.role_sha256(role),',
        "test_a_candidate_seal_records_the_candidate_and_leaves_the_registry_alone",
        RELEASE_TESTS,
    ),
    Case(
        "d36: a trial seal also meets the entry an owner move gave the role",
        CALIBRATE,
        '        unchanged = now in (seal["registered_role_sha256"], seal["role_sha256"])',
        '        unchanged = now == seal["registered_role_sha256"]',
        "test_a_trial_may_still_be_prepared_after_an_owner_move_registered_the_candidate",
        RELEASE_TESTS,
    ),
    Case(
        "d36: a trial seal also meets the registered entry",
        CALIBRATE,
        '        unchanged = now in (seal["registered_role_sha256"], seal["role_sha256"])',
        '        unchanged = now == seal["role_sha256"]',
        "test_a_trial_is_compared_on_the_candidates_stamp",
        RELEASE_TESTS,
    ),
    Case(
        "d36: a trial is compared on the candidate's stamp",
        CALIBRATE,
        '            RO.require_candidate_stamp(sealed["candidate_model"], answer["model"])',
        "            pass",
        "test_a_trial_refuses_an_answer_of_the_registered_model",
        RELEASE_TESTS,
    ),
    Case(
        "d36: a registered role is compared on its own stamp",
        CALIBRATE,
        '        if sealed.get("candidate_model") is None:\n            RO.require_stamp(',
        "        if True:\n            RO.require_stamp(",
        "test_a_trial_is_compared_on_the_candidates_stamp",
        RELEASE_TESTS,
    ),
    guard(
        "d36: a failed trial moves nobody",
        CALIBRATE,
        '    if sealed.get("candidate_model") is not None:\n        # a trial moves nothing',
        "test_a_failed_trial_names_the_candidate_and_moves_nobody",
        RELEASE_TESTS,
    ),
    Case(
        "d36: no gate takes a trial before an owner move",
        CALIBRATE,
        "        moved is not None\n        and moved.get(",
        "        True\n        and moved.get(",
        "test_a_trial_does_not_vouch_when_the_registry_holds_the_candidate_without_an_owner_move",
        RELEASE_TESTS,
    ),
    Case(
        "d36: only an owner move registers the candidate",
        CALIBRATE,
        '        and moved.get("kind") == RO.OWNER_KIND\n',
        "        and True\n",
        "test_a_tier_move_that_put_the_candidate_in_the_registry_is_no_owner_move",
        RELEASE_TESTS,
    ),
    Case(
        "d36: a trial stands only while the registry holds the candidate",
        CALIBRATE,
        '    if seal["role_sha256"] != RO.role_sha256(role):\n        return False\n    moved',
        "    if False:\n        return False\n    moved",
        "test_a_candidate_seal_is_in_force_only_once_an_owner_move_registered_the_candidate",
        RELEASE_TESTS,
    ),
    Case(
        "d36: the import gate refuses a trial of another model",
        REPO / "scripts/remediation/identity/label_rounds.py",
        "            elif not CC.candidate_in_force(sealed):",
        "            elif False:",
        "test_a_candidate_trial_does_not_stand_for_the_registered_role",
        "tests/remediation/test_identity_rounds_wiki.py",
    ),
    Case(
        "d36: the BP pool keeps its eights",
        POOLS,
        "RESEARCHER_MODEL, batch_size=HO.LEGACY_BATCH_SIZE)",
        "RESEARCHER_MODEL)",
        "test_the_pool_is_cut_into_eights_and_records_the_size",
        POOL_TESTS,
    ),
    # ---- the recorded batch sizes
    Case(
        "d36: a re-ask of an old fields run keeps its eight",
        FIELDS / "handoff.py",
        '.get("batch_size", LEGACY_BATCH_SIZE)',
        '.get("batch_size", BATCH_SIZE)',
        "test_a_round_exported_before_the_size_was_recorded_is_re_asked_in_eights",
        "tests/remediation/test_fields_handoff.py",
    ),
    guard(
        "d36: a fields batch size is a count",
        FIELDS / "handoff.py",
        "    if isinstance(size, bool) or size < 1:",
        "test_a_named_size_cuts_the_batches_and_is_recorded",
        "tests/remediation/test_fields_handoff.py",
    ),
    Case(
        "d36: a re-ask of an old adversarial check keeps its eight",
        FIELDS / "adversarial.py",
        '.get("batch_size", LEGACY_BATCH_SIZE)',
        '.get("batch_size", BATCH_SIZE)',
        "test_a_re_ask_of_a_check_exported_before_the_size_was_recorded_is_cut_into_eight",
        "tests/remediation/test_fields_adversarial.py",
    ),
    guard(
        "d36: an adversarial batch size is a count",
        FIELDS / "adversarial.py",
        "    if isinstance(size, bool) or size < 1:",
        "test_the_batch_size_is_an_explicit_parameter_and_is_recorded",
        "tests/remediation/test_fields_adversarial.py",
    ),
    Case(
        "d36: a run selected before the sizes were recorded keeps its own",
        TEASER_RUN,
        '    return dict(record.get("batch_sizes", LEGACY_BATCH_SIZES))',
        '    return dict(record.get("batch_sizes", DEFAULT_BATCH_SIZES))',
        "test_a_run_selected_before_the_sizes_were_recorded_keeps_its_own",
        "tests/remediation/test_teaser_shorts_run.py",
    ),
    guard(
        "d36: a stage is exported at the size named",
        TEASER_RUN,
        "    if batch_size is not None:\n        sizes = {**sizes, kind: batch_size}",
        "test_a_stage_is_exported_at_the_size_named_and_the_round_records_it",
        "tests/remediation/test_teaser_shorts_run.py",
    ),
    Case(
        "d36: a run keeps the size of its first round",
        REPO / "scripts/remediation/wc/cli.py",
        '.get("batch_size", LEGACY_BATCH_SIZE)',
        '.get("batch_size", BATCH_SIZE)',
        "test_a_run_exported_before_the_size_was_recorded_keeps_its_five",
        "tests/remediation/test_wc.py",
    ),
    guard(
        "d36: a size named for a wc round wins",
        REPO / "scripts/remediation/wc/cli.py",
        "    if explicit is not None:",
        "test_a_later_round_follows_the_size_of_the_first_unless_one_is_named",
        "tests/remediation/test_wc.py",
    ),
]
CASES += D36_CASES


# ---------------------------------------------- HUMAN_ONLY Nr. 7: the Chiapa lanes (2026-09-29)
#: Every guard the two Chiapa lanes added (`mechanical/chiapa.py`, `lane.CHIAPA_HIDE`,
#: `lane.CHIAPA_NAME`): the plan-side checks, the SQL of the empty-row premise, the three survivor
#: checks and the rename's premise that waits for the hide (evaluated in SQLite by the tests), and
#: the probe names that keep three probes of one column apart. Every label starts with "chiapa:",
#: so the group runs on its own: `mutation_sweep.py chiapa:`.
CHIAPA = MECHANICAL / "chiapa.py"
CHIAPA_TESTS = "tests/remediation/test_mechanical_chiapa.py"
_CHIAPA_REFUSES = "test_each_check_refuses_on_its_own"
_CHIAPA_SURVIVOR = "test_each_survivor_check_fires_for_its_kind_alone"
_CHIAPA_WAITS = "test_the_rename_premise_is_the_hide_it_waits_for"
CHIAPA_CASES: list[Case] = [
    *(
        guard(f"chiapa: {label}", CHIAPA, needle, test, CHIAPA_TESTS)
        for label, needle, test in (
            ("a row that is gone is planned", "    if row is None:", _CHIAPA_REFUSES),
            (
                "a row of another source is planned",
                '    if row["source_id"] != P.CURATED_SOURCE:',
                _CHIAPA_REFUSES,
            ),
            (
                "a renamed row is hidden",
                '    if hidden["name"] != RENAME.new:',
                _CHIAPA_REFUSES,
            ),
            (
                "a decided row is hidden again",
                '    if hidden["scope_status"] is not None or hidden["scope_reason"] is not None:',
                _CHIAPA_REFUSES,
            ),
            (
                "a row with links or images is hidden",
                '    if hidden["hide_premise"] != EMPTY_ROW_PREMISE:',
                _CHIAPA_REFUSES,
            ),
            (
                "a journal that disagrees is planned on",
                "    if broken is not None:",
                _CHIAPA_REFUSES,
            ),
            (
                "a retired survivor is kept",
                '    if kept["scope_status"] == RETIRED:',
                _CHIAPA_REFUSES,
            ),
            (
                "a pair past 100 m is one site",
                "    if read.metres > DUPLICATE_METRES:",
                _CHIAPA_REFUSES,
            ),
            (
                "the survivor rule is not asked",
                '    if sorted((hidden, kept), key=survivor_rank)[0]["id"] != KEPT:',
                _CHIAPA_REFUSES,
            ),
            (
                "a moved name is renamed",
                '    if kept["name"] != RENAME.old or kept["name_normalized"] is None:',
                _CHIAPA_REFUSES,
            ),
            (
                "a row already retired onto the kept row",
                '    if kept["name_premise"] != duplicates_retired_onto([]):',
                _CHIAPA_REFUSES,
            ),
            ("another visible row keeps the name", "    if others:", _CHIAPA_REFUSES),
            ("a lane that wrote is re-planned", "    if written:", _CHIAPA_REFUSES),
            (
                "a read with two pairs is parsed",
                '    if len(rows["pair"]) != 1 or len(rows["key"]) != 1:',
                "test_the_tagged_lines_become_the_read",
            ),
        )
    ),
    *(
        Case(f"chiapa: {label}", path, old, new, test, CHIAPA_TESTS)
        for label, path, old, new, test in (
            (
                "a retired holder of the name blocks",
                CHIAPA,
                'for h in read.holders if h["scope_status"] != RETIRED)',
                "for h in read.holders)",
                "test_a_retired_holder_of_the_name_is_no_obstacle",
            ),
            (
                "the survivor may be of any source",
                LANE,
                "    \"AND s.source_id = 'ancient_nerds'\"\n)",
                '    "AND true"\n)',
                _CHIAPA_SURVIVOR,
            ),
            (
                "a survivor nobody curates passes",
                LANE,
                'predicate=f"NOT EXISTS (SELECT 1 FROM unified_sites s WHERE {_NAMES_SURVIVOR})",',
                'predicate=f"1 = 0 AND EXISTS (SELECT 1 FROM unified_sites s WHERE {_NAMES_SURVIVOR})",',
                _CHIAPA_SURVIVOR,
            ),
            (
                "a retired survivor passes",
                LANE,
                "f\"AND {is_retired('s')})\"",
                'f"AND 1 = 0)"',
                _CHIAPA_SURVIVOR,
            ),
            (
                "a far survivor passes",
                LANE,
                "return f\"{sphere_metres('s', 'u')} > {metres}\"",
                "return f\"{sphere_metres('s', 'u')} < {metres}\"",
                _CHIAPA_SURVIVOR,
            ),
            (
                "one site reaches 1 km",
                LANE,
                "DUPLICATE_METRES = 100\n",
                "DUPLICATE_METRES = 1000\n",
                _CHIAPA_SURVIVOR,
            ),
            (
                "the empty row may hold images",
                LANE,
                'FROM wiki_images w WHERE w.site_id = u.id) "',
                'FROM wiki_images w WHERE 1 = 0) "',
                "test_the_empty_row_premise_counts_links_and_images",
            ),
            (
                "the empty row may hold links",
                LANE,
                'FROM site_content_links c WHERE c.site_id = u.id) "',
                'FROM site_content_links c WHERE 1 = 0) "',
                "test_the_empty_row_premise_counts_links_and_images",
            ),
            (
                "the rename counts a visible duplicate",
                LANE,
                "d.source_id = 'ancient_nerds' AND {is_retired('d')} \"",
                "d.source_id = 'ancient_nerds' \"",
                _CHIAPA_WAITS,
            ),
            (
                "the rename counts any source",
                LANE,
                "f\"FROM unified_sites d WHERE d.source_id = 'ancient_nerds' AND ",
                'f"FROM unified_sites d WHERE ',
                _CHIAPA_WAITS,
            ),
            (
                "the rename counts any duplicate reason",
                LANE,
                'f"AND d.scope_reason = {sql_literal(DUPLICATE_PREFIX)} || CAST(u.id AS text)"',
                "f\"AND d.scope_reason LIKE {sql_literal(DUPLICATE_PREFIX + '%')}\"",
                _CHIAPA_WAITS,
            ),
            (
                "the planned premise names the lowest id",
                LANE,
                "highest id {max(ids) if ids else 'none'}\"",
                "highest id {min(ids) if ids else 'none'}\"",
                _CHIAPA_WAITS,
            ),
            (
                "the rename does not wait for the hide",
                LANE,
                "    premise_sql=DUPLICATES_RETIRED_ONTO_SQL,",
                "    premise_sql=None,",
                "test_the_rename_waits_for_the_hide_both_ways",
            ),
            (
                "the rename writes a key of any name",
                LANE,
                "    cells=NAME_CELLS,\n    write_invariant=_NAME_KEY_DIFFERS,\n)\n\n_RETIRED",
                "    cells=NAME_CELLS,\n)\n\n_RETIRED",
                "test_the_rename_waits_for_the_hide_both_ways",
            ),
            (
                "the hide does not ask for an empty row",
                LANE,
                "    premise_sql=EMPTY_ROW_PREMISE_SQL,",
                "    premise_sql=None,",
                "test_the_survivor_checks_run_after_the_write_and_only_on_it",
            ),
            (
                "the hide checks no survivor",
                LANE,
                "    site_invariants=DUPLICATE_SURVIVOR_INVARIANTS,",
                "    site_invariants=(),",
                "test_the_survivor_checks_run_after_the_write_and_only_on_it",
            ),
            (
                "the hide may write any status",
                LANE,
                'Column("scope_status", "text", allowed_new_values=(RETIRED,), fills_null=True),',
                'Column("scope_status", "text", allowed_new_values=SCOPE_STATUSES, fills_null=True),',
                "test_the_hide_writes_retired_and_nothing_else",
            ),
            (
                "the probes of one column share a name",
                APPLY,
                "                invariant.probe_suffix,",
                '                f"invariant-{invariant.probe_column}",',
                "test_every_guard_of_the_hide_has_its_probe",
            ),
            (
                "the rename's cells carry no premise",
                L5_DIR / "plan.py",
                "            premise=premise,\n",
                "",
                "test_the_hide_and_the_rename_as_decided",
            ),
        )
    ),
    guard(
        "chiapa: two invariants share a probe name",
        LANE,
        "    if len(set(probes)) != len(probes):",
        "test_two_invariants_probing_one_column_are_named_apart",
        CHIAPA_TESTS,
    ),
    guard(
        "chiapa: a probe name is not checked",
        LANE,
        "        if self.probe_name and not _KEY_PREFIX.match(self.probe_name):",
        "test_two_invariants_probing_one_column_are_named_apart",
        CHIAPA_TESTS,
    ),
]
CASES += CHIAPA_CASES


# ----------------------------------- owner decision O9: the five duplicates retired (2026-10-01)
#: Every guard `dup-retire` added (`mechanical/dups.py`, `lane.DUP_RETIRE`): the plan-side checks,
#: the 2,000 m of the survivor checks (the Chiapa hide's are 100 m), the premise and the cells.
#: Every label starts with "dups:", so the group runs on its own: `mutation_sweep.py dups:`.
DUPS = MECHANICAL / "dups.py"
DUPS_TESTS = "tests/remediation/test_mechanical_dups.py"
_DUPS_REFUSES = "test_each_check_refuses_on_its_own"
_DUPS_SURVIVOR = "test_each_survivor_check_fires_for_its_kind_alone_at_2000_m"
_DUPS_RUNS = "test_the_survivor_checks_run_after_the_write_and_only_on_it"
_DUPS_LIMIT = "test_two_thousand_metres_is_the_limit_and_the_two_far_pairs_pass_it"
_DUPS_PREMISE = "test_the_premise_is_the_name_the_counts_the_ids_and_the_survivors_name_and_ids"
_DUPS_STATUS = "test_the_lane_writes_retired_and_nothing_else"
_DUPS_INVARIANTS = "    site_invariants=duplicate_survivor_invariants(DUP_RETIRE_METRES),"
DUPS_CASES: list[Case] = [
    *(
        guard(f"dups: {label}", DUPS, needle, test, DUPS_TESTS)
        for label, needle, test in (
            ("a row that is gone is planned", "    if row is None:", _DUPS_REFUSES),
            (
                "a row of another source is planned",
                '    if row["source_id"] != P.CURATED_SOURCE:',
                _DUPS_REFUSES,
            ),
            ("a row of another name is planned", '    if row["name"] != name:', _DUPS_REFUSES),
            (
                "a decided row is retired again",
                '    if loser["scope_status"] is not None or loser["scope_reason"] is not None:',
                _DUPS_REFUSES,
            ),
            (
                "a journal that broke is planned over",
                "        if broken is not None:",
                _DUPS_REFUSES,
            ),
            (
                "a retired survivor is kept",
                '    if survivor["scope_status"] == RETIRED:',
                _DUPS_REFUSES,
            ),
            ("a row retired onto the loser is ignored", "    if onto:", _DUPS_REFUSES),
            ("a pair of other items is planned", "        if values != [wanted]:", _DUPS_REFUSES),
            (
                "a premise other than the read's rows give is planned",
                '    if loser["premise"] != premise:',
                _DUPS_REFUSES,
            ),
            ("a pair without a distance is planned", "    if metres is None:", _DUPS_REFUSES),
            ("a far pair is planned", "    if metres > DUP_RETIRE_METRES:", _DUPS_REFUSES),
            (
                "the survivor rule is not asked",
                '    if sorted((loser, survivor), key=survivor_rank)[0]["id"] != pair.survivor:',
                _DUPS_REFUSES,
            ),
            (
                "a description without the quote is planned",
                '    if _fold(quote) not in _fold(str(row["description"])):',
                _DUPS_REFUSES,
            ),
            (
                "a row in two pairs is planned",
                "    if len(set(ids)) != len(ids):",
                "test_a_row_in_two_pairs_is_refused",
            ),
            ("a lane that has written is re-planned", "    if written:", _DUPS_REFUSES),
        )
    ),
    *(
        Case(f"dups: {label}", path, old, new, test, DUPS_TESTS)
        for label, path, old, new, test in (
            (
                "the lane allows 20 km",
                LANE,
                "DUP_RETIRE_METRES = 2000\n",
                "DUP_RETIRE_METRES = 20000\n",
                _DUPS_LIMIT,
            ),
            (
                "the lane's survivors may be 100 m away only",
                LANE,
                _DUPS_INVARIANTS,
                "    site_invariants=DUPLICATE_SURVIVOR_INVARIANTS,",
                _DUPS_SURVIVOR,
            ),
            (
                "the lane checks no survivor",
                LANE,
                _DUPS_INVARIANTS,
                "    site_invariants=(),",
                _DUPS_RUNS,
            ),
            (
                "the lane asks no premise",
                LANE,
                "    premise_sql=DUP_RETIRE_PREMISE_SQL,",
                "    premise_sql=None,",
                _DUPS_RUNS,
            ),
            (
                "the premise forgets the name",
                LANE,
                "    f\"u.name || ' | ' || {EMPTY_ROW_PREMISE_SQL} || ' | ' || {NAME_FIX_PREMISE_SQL} \"",
                "    f\"{EMPTY_ROW_PREMISE_SQL} || ' | ' || {NAME_FIX_PREMISE_SQL} \"",
                _DUPS_PREMISE,
            ),
            (
                "the premise forgets the counts",
                LANE,
                "    f\"u.name || ' | ' || {EMPTY_ROW_PREMISE_SQL} || ' | ' || {NAME_FIX_PREMISE_SQL} \"",
                "    f\"u.name || ' | ' || {NAME_FIX_PREMISE_SQL} \"",
                _DUPS_PREMISE,
            ),
            (
                "the premise forgets the survivor",
                LANE,
                "    \"|| ' | survivor ' || coalesce((SELECT s.name || ' | ' || \"\n"
                "    f\"{external_ids_sql('s')} FROM unified_sites s WHERE CAST(s.id AS text) = "
                "{_SURVIVOR_OF}), '')\"",
                "    \"|| ''\"",
                _DUPS_PREMISE,
            ),
            (
                "the lane may write any status",
                LANE,
                'Column("scope_status", "text", allowed_new_values=(RETIRED,), fills_null=True),',
                'Column("scope_status", "text", allowed_new_values=SCOPE_STATUSES, fills_null=True),',
                _DUPS_STATUS,
            ),
        )
    ),
]
CASES += DUPS_CASES


# ---------------------------------------------- lane WB: a site no card can be written for
#: The decline of a site whose every name form holds a glyph the shorts font cannot draw
#: (`Jabal al-ʿHayn`, run wb-ws-2026-09-27-02, batch write-014): the answer's shape, the contract's
#: proof, the clear it flows to and the option's place in the brief - never in a prompt, whose
#: sha256 an export pins. Every label starts with "teaser: undrawable", so the group runs on its
#: own (and with the rest of lane WB under "teaser:"): `mutation_sweep.py "teaser: undrawable"`.
TEASER_PROMPTS = REPO / "scripts/remediation/teaser/prompts.py"
_DECLINE_SHAPE = "test_the_decline_is_exactly_its_shape"
_DECLINE_FLOWS = "test_a_declined_site_is_cleared_and_no_later_stage_asks_it"
_DECLINE_CHECKED = "test_the_decline_is_accepted_for_the_site_and_refused_for_another"
_DECLINE_BRIEF = "test_the_question_does_not_offer_the_decline_only_the_brief_does"
_DECLINE_IMPORT = (
    "test_the_import_records_the_proof_and_refuses_a_decline_the_contract_does_not_prove"
)
_DECLINE_STORED = "test_the_stored_name_is_drawn_with_every_card_so_its_glyphs_count_in_every_form"
_DECLINE_STAGES = "test_the_rewrite_after_a_failed_verification_never_declines"
_DECLINE_SHAPE_IF = (
    '    if data["card"] is not None or data["basis"] != [] or data["undrawable"] is not True:'
)
_DECLINE_STAGES_NEEDLE = "DECLINING_STAGES = tuple(writer for writer, _ in CHECK_ROUNDS)"
_DECLINE_BRIEF_NEEDLE = ' if stage in DECLINING_STAGES else ""'
UNDRAWABLE_CASES: list[Case] = [
    *(
        Case(f"teaser: undrawable: {label}", path, old, new, test, TEASER_TESTS)
        for label, path, old, new, test in (
            (
                "a decline carries no card",
                TEASER_ANSWERS,
                _DECLINE_SHAPE_IF,
                '    if data["basis"] != [] or data["undrawable"] is not True:',
                _DECLINE_SHAPE,
            ),
            (
                "a decline names no sentence",
                TEASER_ANSWERS,
                _DECLINE_SHAPE_IF,
                '    if data["card"] is not None or data["undrawable"] is not True:',
                _DECLINE_SHAPE,
            ),
            (
                "a decline says true, not something truthy",
                TEASER_ANSWERS,
                _DECLINE_SHAPE_IF,
                '    if data["card"] is not None or data["basis"] != [] or not data["undrawable"]:',
                _DECLINE_SHAPE,
            ),
            (
                "a decline says true at all",
                TEASER_ANSWERS,
                _DECLINE_SHAPE_IF,
                '    if data["card"] is not None or data["basis"] != []:',
                _DECLINE_SHAPE,
            ),
            (
                "a decline is one of the writer's shapes",
                TEASER_ANSWERS,
                "    if not isinstance(data, dict) or set(data) not in shapes:",
                "    if not isinstance(data, dict) or set(data) not in shapes[:1]:",
                "test_a_site_no_card_can_be_written_for_is_declined",
            ),
            (
                "the stored name is drawn with every form",
                TEASER_CONTRACT,
                "    glyphs = {form: tuple(fit(site.name, form).missing) for form in site.forms}",
                "    glyphs = {form: tuple(fit(form, form).missing) for form in site.forms}",
                _DECLINE_STORED,
            ),
            (
                "a form the font draws is a drawable form",
                TEASER_CONTRACT,
                "    drawable = [form for form, missing in glyphs.items() if not missing]",
                "    drawable = [form for form, missing in glyphs.items() if missing]",
                "test_a_site_whose_every_name_form_holds_an_undrawable_glyph_is_proved",
            ),
            (
                "a declined site is cleared",
                TEASER_RUN,
                '        if written["card"] is None:  # declined: the contract proved no card can be '
                "written",
                "        if False:  # declined: the contract proved no card can be written",
                _DECLINE_FLOWS,
            ),
            (
                "the decline is proved by the contract",
                TEASER_RUN,
                "                    proof = C.undrawable_proof(shown, fit=fit)",
                "                    proof = {}",
                _DECLINE_CHECKED,
            ),
            (
                "check-answer shows a proved decline",
                TEASER_RUN,
                '        if parsed["card"] is None:  # declined, and the contract proved it',
                "        if False:  # declined, and the contract proved it",
                _DECLINE_CHECKED,
            ),
            (
                "the import counts the declines",
                TEASER_RUN,
                '            "undrawable": sum(1 for row in rows if row["card"] is None),',
                '            "undrawable": 0,',
                _DECLINE_IMPORT,
            ),
            (
                "the proof is the finding of the clear",
                TEASER_RUN,
                "        if state.reason == NAME_UNDRAWABLE:  # no card was tried: the proof is the "
                "finding",
                "        if False:  # no card was tried: the proof is the finding",
                _DECLINE_FLOWS,
            ),
            (
                "the brief offers the decline to a writer of a card",
                TEASER_RUN,
                _DECLINE_BRIEF_NEEDLE,
                ' if False else ""',
                _DECLINE_BRIEF,
            ),
            (
                "the brief offers it to no checker",
                TEASER_RUN,
                _DECLINE_BRIEF_NEEDLE,
                ' if True else ""',
                _DECLINE_BRIEF,
            ),
            (
                "the rewrite after a verification never declines",
                TEASER_RUN,
                _DECLINE_STAGES_NEEDLE,
                "DECLINING_STAGES = WRITER_STAGES",
                _DECLINE_STAGES,
            ),
            (
                "every writer of a card may decline",
                TEASER_RUN,
                _DECLINE_STAGES_NEEDLE,
                'DECLINING_STAGES = ("write",)',
                _DECLINE_STAGES,
            ),
            (
                "the question does not offer the decline",
                TEASER_PROMPTS,
                "sentences your card\\'s facts come from.'",
                "sentences your card\\'s facts come from. Or undrawable.'",
                _DECLINE_BRIEF,
            ),
        )
    ),
    *(
        guard(f"teaser: undrawable: {label}", path, needle, test, TEASER_TESTS)
        for label, path, needle, test in (
            ("the decline's shape is checked", TEASER_ANSWERS, _DECLINE_SHAPE_IF, _DECLINE_SHAPE),
            (
                "a card is still parsed as a card",
                TEASER_ANSWERS,
                "    if set(data) == WRITER_KEYS:",
                "test_a_card_and_its_basis",
            ),
            (
                "a site with a drawable form is never declined",
                TEASER_CONTRACT,
                "    if drawable:",
                "test_a_site_with_a_name_form_the_font_can_draw_is_refused",
            ),
            (
                "the decline is recognised in an answer",
                TEASER_RUN,
                "            if isinstance(written, A.Declined):",
                _DECLINE_CHECKED,
            ),
        )
    ),
]
CASES += UNDRAWABLE_CASES

# ------------------------------------------------ contract shorts-v1 and the Claude re-check (2026-10-09)
SHORTS_V1 = REPO / "scripts/remediation/teaser/shorts_v1.py"
ANSWERS_SHORTS = REPO / "scripts/remediation/teaser/answers_shorts.py"
CALIBRATE_SHORTS = REPO / "scripts/remediation/teaser/calibrate.py"
SHORTS_RULE_TESTS = "tests/remediation/test_teaser_shorts.py"
SHORTS_RUN_TESTS = "tests/remediation/test_teaser_shorts_run.py"
SHORTS_WRITE_TESTS = "tests/remediation/test_mechanical_teaser_shorts.py"
PROVENANCE_V3_TESTS = "tests/remediation/test_card_provenance_v3.py"
CALIBRATE_TESTS = "tests/remediation/test_teaser_calibrate.py"

TEASER_SHORTS_CASES: list[Case] = [
    # ------------------------------------------------ the mechanical rules (shorts_v1.py)
    *(
        guard(f"teaser-shorts: {label}", SHORTS_V1, needle, test, SHORTS_RULE_TESTS)
        for label, needle, test in (
            (
                "a thin decline needs a thin description",
                "    if not site.thin:",
                "test_a_thin_decline_is_refused_for_a_description_with_enough_in_it",
            ),
            ("C7 the stored name is refused", "    if hit:", "test_the_stored_name_is_refused"),
            (
                "C7 a stored name among the aliases is reported once",
                "        if not key or key in {fold(form) for form in forms}:",
                "test_a_stored_name_among_the_aliases_is_reported_once",
            ),
            (
                "C7 a single common word is no alias",
                "        if len(key.split()) == 1 and _generic(key):",
                "test_a_single_common_word_alias_is_no_name",
            ),
            (
                "C7 an alias is refused whole",
                "        if names_in(card, [alias]):",
                "test_every_alias_is_refused_whole",
            ),
            (
                "C7 a distinctive word of the name is refused",
                "    if leaked:",
                "test_a_distinctive_word_of_the_name_is_refused",
            ),
            (
                "C8 the country and its people are refused",
                "    if named:",
                "test_the_country_and_its_people_are_refused",
            ),
            (
                "C13 a proper noun is a capitalised word that opens no sentence",
                "            if bare[:1].isupper():",
                "test_a_proper_noun_of_the_description_may_reach_1000_px",
            ),
            (
                "C5 exactly two sentences",
                "    if len(pieces) != SENTENCES:",
                "test_exactly_two_sentences",
            ),
            (
                "C5 each sentence ends with a full stop",
                '        if not piece.endswith("."):',
                "test_each_sentence_ends_with_a_full_stop",
            ),
            (
                "C5 sentence one is 40-85 characters",
                "    if pieces and not S1_MIN <= len(pieces[0]) <= S1_MAX:",
                "test_sentence_one_is_40_to_85_characters",
            ),
            (
                "C3 at most two numerals",
                "    if count > MAX_NUMERALS:",
                "test_at_most_two_numerals",
            ),
            (
                "C3 at most eight digits",
                "    if digits > MAX_DIGITS:",
                "test_at_most_eight_digits",
            ),
            (
                "C3 at most four digits in sentence one",
                "    if s1_digits > MAX_S1_DIGITS:",
                "test_at_most_four_digits_in_sentence_one",
            ),
            (
                "C3 a regnal number is spelled out",
                "    if _ROMAN.search(card):",
                "test_a_roman_numeral_is_spelled_out",
            ),
            (
                "C9 no location word opens sentence one",
                "    if head in LOCATION_PREPOSITIONS and not following[:1].isdigit():",
                "test_a_location_word_opens_no_sentence_one",
            ),
            (
                "C9 these words open no sentence one",
                "    if head in BAD_OPENERS:",
                "test_these_words_open_no_sentence_one",
            ),
            (
                "C9 no bare type label opens sentence one",
                "        if typed:",
                "test_a_bare_type_label_is_no_opener",
            ),
            (
                "C8 no administrative word in sentence one",
                "    if hits:",
                "test_an_administrative_word_in_sentence_one_is_refused",
            ),
            (
                "C10 no question, exclamation or ellipsis",
                '    if any(mark in card for mark in ("?", "!", "...", "…")):',
                "test_no_question_mark_at_all",
            ),
            (
                "C10 no you",
                r'    if re.search(r"\byou(?:r|rs|rself)?\b", lowered):',
                "test_no_you",
            ),
            ("C10 no call to action", "    if called:", "test_no_call_to_action"),
            (
                "C11 a mystery word needs its stem in the description",
                "    if unsupported:",
                "test_a_mystery_word_needs_the_same_stem_in_the_description",
            ),
            (
                "C13 a word wider than its limit is refused",
                "        if seen[bare] > limit:",
                "test_a_common_word_wider_than_696_px_is_refused",
            ),
            (
                "C14 a site that cannot be a short names no anchor",
                "    if not site.shorts_eligible:\n        return [",
                "test_a_site_that_cannot_be_a_short_names_no_anchor",
            ),
            (
                "C14 one to three anchors",
                "    if not 1 <= len(anchors) <= MAX_ANCHORS:",
                "test_an_eligible_card_names_one_to_three_anchors",
            ),
            (
                "C14 an anchor is in the card once",
                "        if card.count(anchor) != 1:",
                "test_an_anchor_is_in_the_card_once_verbatim",
            ),
            (
                "C14 the anchors are in the order of the card",
                "    if starts != sorted(starts):",
                "test_the_anchors_are_in_the_order_of_the_card",
            ),
            (
                "C14 anchor one ends in the tail of sentence one",
                "    if not len(s1) - ANCHOR_S1_TAIL <= end <= len(s1):",
                "test_anchor_one_ends_in_the_last_25_characters_of_sentence_one",
            ),
            (
                "C14 a later anchor starts at character 95",
                "        if start < ANCHOR_LATER_START:",
                "test_a_later_anchor_starts_at_character_95_or_later",
            ),
            (
                "C14 anchors start 28 characters apart",
                "        if after - before < ANCHOR_GAP:",
                "test_anchors_start_28_characters_apart",
            ),
            (
                "C15 a reserve is a list",
                "    if not isinstance(reserve, list | tuple) or not reserve:",
                "test_a_reserve_is_sentence_ids_the_card_does_not_use_or_reveal",
            ),
            (
                "C15 a reserve names an entry once",
                "    if len(set(reserve)) != len(reserve):",
                "test_a_reserve_is_sentence_ids_the_card_does_not_use_or_reveal",
            ),
            (
                "C15 a reserve entry is a sentence of the description",
                "        if entry not in site.described_ids:",
                "test_a_reserve_is_sentence_ids_the_card_does_not_use_or_reveal",
            ),
            (
                "C6 the narration is at most 14 seconds",
                "    if narration_seconds(card) > NARRATION_MAX_S:",
                "test_the_narration_estimate_caps_at_14_seconds",
            ),
            (
                "C16 no five-word opening repeats",
                "    if any(opening(other, 5) == five for other in others):",
                "test_a_repeated_five_word_opening_is_refused",
            ),
            (
                "C16 a three-word opening in one percent of the run",
                "    if 1 + sum(1 for other in others if opening(other, 3) == three) > allowed:",
                "test_a_three_word_opening_may_occur_in_one_percent_of_the_run",
            ),
            (
                "canary: a defect that does not apply is refused",
                "        if match is None:",
                "test_a_defect_that_does_not_apply_is_refused",
            ),
        )
    ),
    *(
        Case(f"teaser-shorts: {label}", SHORTS_V1, old, new, test, SHORTS_RULE_TESTS)
        for label, old, new, test in (
            (
                "C4 the v1 rules without the name rule",
                "        if not p.startswith(inverted)",
                "        if True",
                "test_every_sample_passes_the_contract",
            ),
            (
                "C9 a number after a location word makes it a number opener",
                "    if head in LOCATION_PREPOSITIONS and not following[:1].isdigit():",
                "    if head in LOCATION_PREPOSITIONS:",
                "test_a_location_word_before_a_number_is_allowed",
            ),
            (
                "C9 a bare type label needs an article",
                "    if head in ARTICLES:",
                "    if True:",
                "test_a_site_noun_is_only_a_bare_type_label_after_an_article",
            ),
            (
                "C11 a stem the description has is allowed",
                "        if re.search(pattern, lowered) and not re.search(pattern, source)",
                "        if re.search(pattern, lowered)",
                "test_first_and_rare_are_allowed_where_the_description_says_them",
            ),
            (
                "C13 a proper noun may be wider",
                "        limit = PROPER_WORD_PX if bare in proper else COMMON_WORD_PX",
                "        limit = COMMON_WORD_PX",
                "test_a_proper_noun_of_the_description_may_reach_1000_px",
            ),
            (
                "C15 a reserve is not a sentence the card uses",
                "        elif entry in basis:",
                "        elif False:",
                "test_a_reserve_is_sentence_ids_the_card_does_not_use_or_reveal",
            ),
            (
                "C14 a card of a site that can be a short needs its sixth image",
                "    return pool_images >= MIN_POOL_IMAGES and len(description) >= MIN_ELIGIBLE_CHARS",
                "    return len(description) >= MIN_ELIGIBLE_CHARS",
                "test_eligible_needs_six_images_and_300_characters",
            ),
            (
                "C14 a card of a site that can be a short needs 300 characters",
                "    return pool_images >= MIN_POOL_IMAGES and len(description) >= MIN_ELIGIBLE_CHARS",
                "    return pool_images >= MIN_POOL_IMAGES",
                "test_eligible_needs_six_images_and_300_characters",
            ),
            (
                "the narration counts each digit",
                "    return base + per_char * len(card) + per_digit * sum(ch.isdigit() for ch in card)",
                "    return base + per_char * len(card)",
                "test_the_narration_estimate_caps_at_14_seconds",
            ),
            (
                "the canary removes the first hedge it finds",
                '                    return card[: found.start()] + card[found.start("next") :]',
                "                    return card",
                "test_the_hedge_defect_removes_the_hedge",
            ),
        )
    ),
    # ------------------------------------------------ the answer shapes (answers_shorts.py)
    *(
        guard(f"teaser-shorts: {label}", ANSWERS_SHORTS, needle, test, SHORTS_RULE_TESTS)
        for label, needle, test in (
            (
                "a variant rests on a sentence",
                "    if not basis:",
                "test_each_variant_is_exactly_its_shape",
            ),
            (
                "a variant's hook type is declared",
                '    if data["hook_type"] not in SV.HOOK_TYPES:',
                "test_each_variant_is_exactly_its_shape",
            ),
            (
                "the writer answers exactly three variants",
                "    if not isinstance(raw, list) or len(raw) != SV.VARIANTS:",
                "test_exactly_three_variants",
            ),
            (
                "the variants are different cards",
                "    if len({v.card for v in variants}) != len(variants):",
                "test_the_variants_differ_in_card_and_in_their_first_three_words",
            ),
            (
                "the variants open differently",
                "    if len(set(openings)) != len(openings):",
                "test_the_variants_differ_in_card_and_in_their_first_three_words",
            ),
            (
                "a thin decline is exactly its shape",
                '        if data["card"] is not None or data["thin"] is not True:',
                "test_a_thin_decline_is_exactly_its_shape",
            ),
            (
                "a rating is exactly its shape",
                "        if not isinstance(entry, dict) or set(entry) != RATING_KEYS:",
                "test_each_rating_is_exactly_its_shape",
            ),
            (
                "a rating names a variant shown",
                "        if type(number) is not int or number not in cards:",
                "test_one_rating_per_variant_shown",
            ),
            (
                "a hook is a whole number one to five",
                "        if type(hook) is not int or not MIN_HOOK <= hook <= MAX_HOOK:",
                "test_the_hook_is_a_whole_number_one_to_five",
            ),
            (
                "the first five words are copied exactly",
                "        if first5 != first_five(cards[number]):",
                "test_the_first_five_words_are_copied_exactly",
            ),
            (
                "one rating per variant",
                "    if sorted(number for number, _, _ in ratings) != sorted(cards):",
                "test_one_rating_per_variant_shown",
            ),
            (
                "best is a variant shown",
                "    if type(best) is not int or best not in cards:",
                "test_best_has_the_highest_rating",
            ),
            (
                "best has the highest hook",
                "    if next(hook for number, _, hook in ratings if number == best) != top:",
                "test_best_has_the_highest_rating",
            ),
            (
                "a PASS has no unsupported claim",
                "        if unsupported:",
                "test_a_pass_with_an_unsupported_claim_or_a_reason_is_refused",
            ),
            (
                "a PASS has no name leak",
                '        if data["name_leak"]:',
                "test_a_pass_with_a_name_leak_is_refused",
            ),
            (
                "a PASS has every judgement field good",
                "        if bad:",
                "test_a_pass_with_a_field_false_is_refused",
            ),
            (
                "a PASS has no reason",
                "        if reasons:",
                "test_a_pass_with_an_unsupported_claim_or_a_reason_is_refused",
            ),
            (
                "the rewrite lists a repeat per contradicted claim",
                "    if not isinstance(repeats, list) or len(repeats) != contradicted:",
                "test_the_repeats_follow_v1",
            ),
        )
    ),
    *(
        guard(f"teaser-shorts: {label}", ANSWERS_SHORTS, needle, test, SHORTS_RULE_TESTS)
        for label, needle, test in (
            (
                "a variant is exactly its shape",
                "    if not isinstance(data, dict) or set(data) != VARIANT_KEYS:",
                "test_a_variant_with_another_key_is_refused",
            ),
            (
                "a variant's anchors are phrases",
                "    if not isinstance(anchors, list) or not all(isinstance(a, str) and a.strip() for a in anchors):",
                "test_each_variant_is_exactly_its_shape",
            ),
            (
                "a thin decline is told from three variants",
                "    if set(data) == THIN_KEYS:",
                "test_a_thin_decline_for_a_thin_description",
            ),
            (
                "a repeats entry is null or a sentence of the description",
                "        if entry is not None and entry not in site.described_ids:",
                "test_the_repeats_follow_v1",
            ),
            (
                "the ratings are a list",
                "    if not isinstance(raw, list):",
                "test_each_rating_is_exactly_its_shape",
            ),
            (
                "the checker lists claims",
                "    if not isinstance(raw_claims, list) or not raw_claims:",
                "test_every_field_is_a_boolean_and_the_claims_a_list",
            ),
            (
                "a claim is exactly its shape",
                '        if not isinstance(raw, dict) or set(raw) != {"claim", "support"}:',
                "test_a_claim_is_exactly_its_shape_and_the_verdict_one_of_two",
            ),
            (
                "every judgement field is a boolean",
                "        if not isinstance(data[key], bool):",
                "test_every_field_is_a_boolean_and_the_claims_a_list",
            ),
            (
                "the verdict is PASS or FAIL",
                '    if data["verdict"] not in A.VERDICTS:',
                "test_a_claim_is_exactly_its_shape_and_the_verdict_one_of_two",
            ),
            (
                "the reasons are a list",
                "    if not isinstance(raw_reasons, list):",
                "test_a_claim_is_exactly_its_shape_and_the_verdict_one_of_two",
            ),
        )
    ),
    Case(
        "teaser-shorts: a variant's reserve is null or a list",
        ANSWERS_SHORTS,
        "    if reserve is not None and (",
        "    if False and (",
        "test_each_variant_is_exactly_its_shape",
        SHORTS_RULE_TESTS,
    ),
    Case(
        "teaser-shorts: a FAIL needs a reason",
        ANSWERS_SHORTS,
        "    elif not reasons:",
        "    elif False:",
        "test_a_fail_needs_a_reason",
        SHORTS_RULE_TESTS,
    ),
    # ------------------------------------------------ the provenance, version 3
    *(
        Case(
            f"teaser-shorts: provenance: {label}",
            CARD_PROVENANCE,
            old,
            new,
            test,
            PROVENANCE_V3_TESTS,
        )
        for label, old, new, test in (
            (
                "a version is 2 or 3",
                '    _need(type(version) is int and version in VERSIONS, f"v is not one of {list(VERSIONS)}")',
                "    pass",
                "test_any_other_version_is_refused",
            ),
            (
                "version 3 carries its keys",
                "    keys = _KEYS if version == VERSION else _KEYS_V3",
                "    keys = _KEYS",
                "test_a_version_3_provenance_without_its_keys_is_refused",
            ),
            (
                "version 3 is held to its shape",
                '    if version == VERSION_3:\n        _shorts(value, check["stage"])',
                '    if False:\n        _shorts(value, check["stage"])',
                "test_the_contract_is_shorts_v1",
            ),
            (
                "the contract is shorts-v1",
                '        value["contract"] == CONTRACT_SHORTS,',
                "        True,",
                "test_the_contract_is_shorts_v1",
            ),
            (
                "the models name the four stages",
                "        isinstance(models, dict) and set(models) == set(MODEL_STAGES),",
                "        True,",
                "test_the_models_of_the_four_stages_are_named",
            ),
            (
                "only the unrated rewrite has no rate model",
                '        (models["rate"] is None) == unrated,',
                "        True,",
                "test_the_unrated_card_names_no_rating_and_no_variant",
            ),
            (
                "the hook is the hook shape",
                '    _need(isinstance(hook, dict) and set(hook) == _HOOK_KEYS, "hook is not the hook shape")',
                "    pass",
                "test_the_hook_is_a_declared_type_a_rating_and_a_variant",
            ),
            (
                "the hook type is declared",
                '    _need(hook["type"] in HOOK_TYPES, f"hook.type {hook[\'type\']!r} is not one of {HOOK_TYPES}")',
                "    pass",
                "test_the_hook_is_a_declared_type_a_rating_and_a_variant",
            ),
            (
                "the unrated card has no rating",
                "        if unrated:\n            _need(hook[key] is None",
                "        if False:\n            _need(hook[key] is None",
                "test_the_unrated_card_names_no_rating_and_no_variant",
            ),
            (
                "the rated card has a rating and a variant",
                "                type(hook[key]) is int and 1 <= hook[key] <= top,",
                "                True,",
                "test_the_hook_is_a_declared_type_a_rating_and_a_variant",
            ),
            (
                "the anchors are at most three phrases",
                "        and len(anchors) <= MAX_ANCHORS",
                "        and True",
                "test_the_anchors_are_at_most_three_phrases",
            ),
            (
                "the reserve is null or sentence ids",
                "        reserve is None\n        or (",
                "        True\n        or (",
                "test_the_reserve_is_null_or_sentence_ids_and_reveal",
            ),
            (
                "shorts_ready is a boolean",
                '    _need(type(ready) is bool, "shorts_ready is not true or false")',
                "    pass",
                "test_shorts_ready_needs_a_reserve_and_an_anchor",
            ),
            (
                "shorts_ready needs a reserve and an anchor",
                "        not ready or (reserve is not None and bool(anchors)),",
                "        True,",
                "test_shorts_ready_needs_a_reserve_and_an_anchor",
            ),
            (
                "a stale card is not pinned",
                "    if stale(provenance, description):\n        return None\n    if provenance",
                "    if False:\n        return None\n    if provenance",
                "test_a_shorts_ready_card_is_pinned_while_its_description_is_unchanged",
            ),
            (
                "a version-2 card is not pinned",
                '    if provenance["v"] != VERSION_3 or not provenance["shorts_ready"]:',
                '    if not provenance["shorts_ready"]:',
                "test_a_version_2_provenance_is_never_a_shorts_pin",
            ),
            (
                "a card that is not shorts-ready is not pinned",
                '    if provenance["v"] != VERSION_3 or not provenance["shorts_ready"]:',
                '    if provenance["v"] != VERSION_3:',
                "test_a_card_that_is_not_shorts_ready_is_not_pinned",
            ),
        )
    ),
    # ------------------------------------------------ the write plan (mechanical/teaser.py)
    *(
        guard(f"teaser-shorts: {label}", TEASER, needle, test, SHORTS_WRITE_TESTS)
        for label, needle, test in (
            (
                "a kept or confirmed outcome writes nothing",
                '    if outcome["status"] in (KEPT, CONFIRMED):',
                "test_a_site_that_keeps_its_card_is_listed_not_cleared",
            ),
            (
                "a version-3 card is held to its models",
                '        if provenance["v"] == CP.VERSION_3:',
                "test_an_ai_system_that_is_not_the_derived_one_is_refused",
            ),
            (
                "a version-3 ai_system is the derived one",
                '            if provenance["ai_system"] != derived:',
                "test_an_ai_system_that_is_not_the_derived_one_is_refused",
            ),
            (
                "the name rule is run against the live name",
                '    if outcome["status"] == ACCEPTED and outcome["provenance"]["v"] == CP.VERSION_3:',
                "test_a_renamed_site_whose_new_name_is_in_the_card_is_refused",
            ),
            (
                "the live country is read for the name rule",
                "        if not live.country:",
                "test_a_version_3_outcome_needs_the_country_in_the_export",
            ),
            (
                "the judge gates every accepted version-3 card (owner decision D53)",
                "    if judge_failed is not None:",
                "test_a_card_with_a_claim_the_judge_did_not_prove_is_not_written",
            ),
            (
                "a card the judge proved SUPPORTED claim by claim is written",
                "    if not failed:",
                "test_a_clean_verdict_lets_the_card_be_written",
            ),
            (
                "a card that gives its site away is listed",
                "        if leaks:",
                "test_a_renamed_site_whose_new_name_is_in_the_card_is_refused",
            ),
        )
    ),
    # ------------------------------------------------ the run by contract (run.py)
    *(
        guard(f"teaser-shorts: {label}", TEASER_RUN, needle, test, SHORTS_RUN_TESTS)
        for label, needle, test in (
            (
                "a run names a known contract",
                "    if value not in (SHORTS, RECHECK, TRUTH):",
                "test_an_unknown_contract_is_refused",
            ),
            (
                "a v1 run holds an object",
                "    if isinstance(value, dict):",
                "test_a_v1_run_holds_its_limits_as_an_object_and_is_contract_v1",
            ),
            (
                "a role-bound run records its roles",
                '    if "roles" not in record:',
                "test_a_role_bound_run_records_its_roles",
            ),
            (
                "an answer is given in the stage's role",
                "    if named != role:",
                "test_an_answer_in_another_role_is_refused",
            ),
            (
                "an answer is stamped with the role's model",
                "    if stamp != expected:",
                "test_a_stamp_that_is_not_the_roles_model_is_refused",
            ),
            (
                "only a version-3 card of the contract is current",
                "    if contract == SHORTS:\n        return teaser[",
                "test_only_a_version_3_card_of_the_contract_is_current",
            ),
            (
                "a shorts site row carries its images",
                "    if contract == SHORTS:\n        found[",
                "test_the_candidates_carry_their_images_and_the_bases_their_names",
            ),
            (
                "a run of another contract is no exclusion",
                "        if other != contract:",
                "test_a_run_of_another_contract_is_no_exclusion_and_a_v1_site_is_asked_again",
            ),
            (
                "a round that would be one batch is split for the canary",
                "    if stage in spec.canary and len(groups) == 1 and len(groups[0]) > 1:",
                "test_a_round_that_would_be_one_batch_is_split_so_each_canary_has_a_donor",
            ),
            (
                "an escalation needs the registry to name the new model",
                '    if RO.role(role).model != move["to"]:',
                "test_an_escalation_needs_the_registry_to_name_the_new_model_first",
            ),
            (
                "a re-check run is seeded not selected",
                "    if contract not in (V1, SHORTS):",
                "test_a_recheck_run_is_seeded_never_selected",
            ),
            (
                "the chain follows the contract",
                "    if spec.name == SHORTS:\n        return shorts_progress(site_id, records, defect_stop=spec.defect_stop)",
                "test_every_stage_in_order_to_a_version_3_provenance",
            ),
            (
                "the re-check chain follows the contract",
                "    if spec.name == RECHECK:\n        return recheck_progress(site_id, records)",
                "test_a_card_that_passes_check_verify_and_adversary_is_confirmed",
            ),
            (
                "a rating judges the variant it was shown",
                '    if variant["card"] != rated["card"]:',
                "test_a_stage_imported_again_after_it_was_rated_is_refused",
            ),
            (
                "a rating below the floor names every opening",
                "        if below:",
                "test_a_best_opening_below_the_floor_sends_the_site_to_a_rewrite",
            ),
            (
                "a rating's diversity finding is the chosen card's",
                '        if shown["number"] == rated["chosen"]:',
                "test_a_rating_that_fails_diversity_is_a_failed_round",
            ),
            (
                "a thin decline keeps the card",
                '        if written["thin"]:',
                "test_a_thin_decline_keeps_the_card_and_asks_no_more",
            ),
            (
                "no clean variant is a failed round",
                "        if not clean:",
                "test_every_variant_failing_goes_to_a_rewrite_with_its_problems",
            ),
            (
                "a rating is asked",
                "        if rated is None:",
                "test_a_variant_with_a_mechanical_problem_is_not_rated",
            ),
            (
                "the hook floor",
                '        if rated["problems"] or rated["best_rating"] < AS.HOOK_FLOOR:',
                "test_a_best_opening_below_the_floor_sends_the_site_to_a_rewrite",
            ),
            (
                "a checker failure is a finding",
                '        if checked["verdict"] != A.PASSED:\n            findings.append(P.Finding(view',
                "test_a_site_whose_chain_fails_keeps_its_card_it_is_never_cleared",
            ),
            (
                "a re-check run has its seeded card",
                '    if written is None:\n        raise RunError(f"{site_id}: no seeded card',
                "test_a_recheck_run_without_its_seeded_card_is_refused",
            ),
            (
                "a re-checked card with a mechanical problem is cleared",
                '    if written["problems"]:\n        found = (P.Finding(written["card"], P.findings_of(written)),)',
                "test_a_re_checked_card_with_a_mechanical_problem_is_cleared_without_a_question",
            ),
            (
                "a re-check failed by the checker is cleared",
                '    if checked["verdict"] != A.PASSED:\n        found = (P.Finding(written["card"], P.findings_of(checked)),)',
                "test_any_failure_clears_the_card_with_its_reason",
            ),
            (
                "a re-check failed by the verifier is cleared",
                '    if verified["verdict"] != VERIFIED:',
                "test_any_failure_clears_the_card_with_its_reason",
            ),
            (
                "a re-check failed by the adversary is cleared",
                '    if reviewed["verdict"] != A.PASSED:',
                "test_any_failure_clears_the_card_with_its_reason",
            ),
            (
                "a seeded stage is never asked",
                "    if stage in spec.seeded:",
                "test_the_write_stage_is_seeded_never_asked",
            ),
            (
                "a stage belongs to the contract",
                "    if stage not in spec.stages:",
                "test_the_write_stage_is_seeded_never_asked",
            ),
            (
                "a check batch carries a canary",
                "    if stage not in spec.canary:",
                "test_every_check_batch_carries_one_blind_seeded_defect_beside_its_questions",
            ),
            (
                "the canary is not imported as a site",
                "        if (batch_id, site_id) in seeded:",
                "test_a_checker_that_catches_its_canary_is_imported_without_it",
            ),
            (
                "an answer is bound to its role",
                '        if spec.roles:\n            why = role_problem(\n                roles,\n                spec.roles[stage],\n                answer.answered_by,\n                answer.model,\n                answered_at=answer.answered_at,\n            )\n            if why is not None:\n                raise RunError(f"{batch_id}/{site_id}: {why}")',
                "test_an_answer_not_given_in_a_role_is_refused",
            ),
            (
                "a canary answer is bound to its role",
                "        if spec.roles:\n            why = role_problem(\n                roles,\n                spec.roles[stage],\n                answer.answered_by,\n                answer.model,\n                answered_at=answer.answered_at,\n            )\n            if why is not None:\n                raise RunError(f\"{batch_id}/{canary['label']}: {why}\")",
                "test_the_canary_answer_must_be_in_the_role_too",
            ),
            (
                "a rater, checker or verifier is new to the site",
                "        if stage in spec.independent:",
                "test_a_rater_that_rated_the_site_before_is_refused",
            ),
            (
                "the canaries are read",
                "    if canaries:\n        read_canaries(",
                "test_a_checker_that_passes_its_canary_voids_the_batch_and_nothing_is_written",
            ),
            (
                "a rating is checked for diversity",
                "    if stage in spec.raters:\n        rate_diversity(",
                "test_a_repeated_opening_between_two_sites_fails_the_second_rating",
            ),
            (
                "a canary the checker passed voids the batch",
                '        if parsed["verdict"] == A.PASSED:\n            passed.append(batch_id)',
                "test_a_checker_that_passes_its_canary_voids_the_batch_and_nothing_is_written",
            ),
            (
                "a void batch refuses the import",
                "    if passed:\n        raise CanaryPassed(passed)",
                "test_a_checker_that_passes_its_canary_voids_the_batch_and_nothing_is_written",
            ),
            (
                "a rating answer is checked",
                '    if parsed["kind"] == "rate":',
                "test_check_answer_takes_a_rating",
            ),
            (
                "only a batch with a canary is voided",
                '    if canary is None:\n        raise RunError(f"batch {batch_id} of',
                "test_a_batch_whose_canary_was_caught_is_not_voided",
            ),
            (
                "a role needs a failed calibration to move",
                '    if verdict.get("role") != role or verdict.get("passed") is not False or move is None:',
                "test_an_escalation_needs_a_failed_verdict_of_that_role_one_tier_up",
            ),
            (
                "a role of the run moves",
                "    if role not in recorded:",
                "test_a_role_the_run_does_not_use_is_not_moved",
            ),
            (
                "a role moves one tier",
                '    if move["from"] != recorded[role]["model"] or move["to"] != RO.next_tier(move["from"]):',
                "test_an_escalation_needs_a_failed_verdict_of_that_role_one_tier_up",
            ),
            (
                "a role that answered does not move",
                "    if begun or (role == JUDGE_ROLE and _round(run, JUDGE_STAGE) is not None):",
                "test_a_failed_calibration_moves_a_role_up_one_tier_before_its_first_round",
            ),
            (
                "a re-check run is seeded once",
                '    if (run / "RUN.json").exists():\n'
                '        raise RunError(f"{run} is selected already: a run\'s sites are fixed once")\n'
                '    export = run / "EXPORT.jsonl"\n'
                "    read(export)\n"
                '    text = export.read_text(encoding="utf-8")\n'
                "    try:\n"
                '        parsed, exported_at = parse_tagged_export(text, ("site",))\n'
                "    except PlanError as exc:\n"
                "        raise RunError(str(exc)) from exc\n"
                "    sites: list[dict[str, Any]] = []",
                "test_a_recheck_run_is_seeded_once",
            ),
            (
                "a re-check run seeds only the cards of its run",
                '    if teaser is None or teaser["run"] != provenance_run:',
                "test_the_seed_lists_the_sites_it_does_not_re_check",
            ),
            (
                "a re-check run seeds only a card its provenance hashes",
                '    if not CP.describes(teaser, row["card"]):',
                "test_the_seed_lists_the_sites_it_does_not_re_check",
            ),
            (
                "a re-check run seeds only a card",
                '    if not row["has_card_row"] or row["card"] is None:',
                "test_the_seed_lists_the_sites_it_does_not_re_check",
            ),
            (
                "a re-check run needs a card to re-check",
                '    if not sites:\n        raise RunError(f"no live card',
                "test_a_run_with_no_card_of_the_run_is_refused",
            ),
            (
                "a role-bound contract has agent jobs",
                "    if not spec.roles:",
                "test_a_v1_run_has_no_roles_and_no_agent_jobs",
            ),
            (
                "a role-bound brief names its role",
                "    if spec.roles:\n        return role_brief",
                "test_a_writer_brief_names_the_role_the_fixed_model_and_the_flags",
            ),
            (
                "the pilot's judge is the contract's",
                "    if contract_of(run) == SHORTS:\n        return PS.judge_prompt",
                "test_the_pilot_judge_is_the_pilot_judge_role",
            ),
            (
                "a re-check run has no pilot judge",
                '    if spec_of(run).name == RECHECK:\n        raise RunError("a re-check run has no pilot judge',
                "test_a_pilot_judge_is_refused_for_a_recheck_run",
            ),
            (
                "a re-check run has no description defects",
                "    if spec_of(run).name == RECHECK:\n        return []",
                "test_any_failure_clears_the_card_with_its_reason",
            ),
            (
                "the judge is bound to its role",
                "            if spec.roles:\n                why = role_problem(\n                    roles,\n                    JUDGE_ROLE,",
                "test_the_pilots_judge_answers_in_its_role",
            ),
        )
    ),
    *(
        Case(f"teaser-shorts: {label}", TEASER_RUN, old, new, test, SHORTS_RUN_TESTS)
        for label, old, new, test in (
            (
                "the bases of a shorts run carry their images",
                "    shorts = contract_of(run) == SHORTS",
                "    shorts = False",
                "test_the_candidates_carry_their_images_and_the_bases_their_names",
            ),
            (
                "a rating counts the cards of other sites",
                "        if site_id not in asking",
                "        if True",
                "test_the_cards_of_the_earlier_rounds_of_other_sites_count",
            ),
            (
                "a failed shorts site keeps its card",
                '"status": KEPT if spec.name == SHORTS else state.status,\n                    "reason": state.reason,',
                '"status": state.status,\n                    "reason": state.reason,',
                "test_a_site_whose_chain_fails_keeps_its_card_it_is_never_cleared",
            ),
            (
                "a no-description site keeps its card",
                '"status": KEPT if spec.name == SHORTS else CLEARED,\n                    "reason": NO_DESCRIPTION,',
                '"status": CLEARED,\n                    "reason": NO_DESCRIPTION,',
                "test_a_shorts_site_without_a_description_keeps_its_card",
            ),
            (
                "a re-checked card is confirmed",
                '"status": CONFIRMED if spec.name == RECHECK else ACCEPTED,',
                '"status": ACCEPTED,',
                "test_a_card_that_passes_check_verify_and_adversary_is_confirmed",
            ),
            (
                "shorts_ready needs the site, a reserve and an anchor",
                '            site.shorts_eligible and writer["reserve"] is not None and bool(writer["anchors"])',
                "            True",
                "test_shorts_ready_needs_an_eligible_site_a_reserve_and_an_anchor",
            ),
            (
                "a rewrite is not rated",
                '            "rating": None if rated is None else rated["best_rating"],',
                '            "rating": 3,',
                "test_a_contradicted_card_is_rewritten_and_carries_no_rating",
            ),
            (
                "a web agent is told about the Wikipedia cache",
                "    web = kind in WEB_KINDS",
                "    web = False",
                "test_a_verifier_is_told_where_the_wikipedia_text_is_and_that_a_403_is_no_finding",
            ),
            (
                "a void batch is set aside, not deleted",
                "            answer.replace(destination)",
                "            answer.unlink()",
                "test_a_voided_batch_is_answered_again_by_a_new_agent",
            ),
            (
                "a batch caught its canary and stands",
                '        raise RunError(f"the checker of batch {batch_id} caught its canary: the batch stands")',
                "        pass",
                "test_a_batch_whose_canary_was_caught_is_not_voided",
            ),
        )
    ),
    # ------------------------------------------------ the calibration (calibrate.py)
    *(
        guard(
            f"teaser-shorts: calibration: {label}", CALIBRATE_SHORTS, needle, test, CALIBRATE_TESTS
        )
        for label, needle, test in (
            (
                "nothing is sealed after a case or a verdict",
                "    if present:",
                "test_a_directory_with_a_case_or_a_verdict_cannot_be_sealed",
            ),
            (
                "a sealed file is never rewritten",
                '    if path.exists() and path.read_text(encoding="utf-8") != text:',
                "test_a_sealed_file_is_never_rewritten",
            ),
            (
                "the thresholds do not change after the seal",
                "    if _sha(text) != entries[0][SEALED_KEY]:",
                "test_the_thresholds_cannot_change_after_the_seal",
            ),
            (
                "the prompts do not change after the seal",
                "    if moved:",
                "test_a_prompt_that_changed_after_the_seal_refuses_the_calibration",
            ),
            (
                "the registry does not change after the seal",
                "        if not _registry_as_sealed(name, entry):",
                "test_a_role_registry_that_changed_after_the_seal_refuses_the_calibration",
            ),
            (
                "a recorded answer is ground truth unless MiniMax's",
                "    if model is not None:",
                "test_the_ground_truth_rule",
            ),
            (
                "a pool has the sealed number of cases",
                "    if len(pool) < count:",
                "test_a_pool_smaller_than_the_sealed_set_is_refused",
            ),
            (
                "a base card breaks no rule",
                '        if found:\n            raise CalibrationError(\n                f"{path}: the card',
                "test_a_base_card_that_breaks_the_contract_is_refused",
            ),
            (
                "the base cards are as many as sealed",
                '    if len(base_cards) < needed or spec["checker_good"]["cases"] > len(base_cards):',
                "test_the_base_cards_are_as_many_as_sealed_and_the_samples_exactly",
            ),
            (
                "the samples are exactly as many as sealed",
                '    if len(strong) != hooks["strong"]:',
                "test_the_base_cards_are_as_many_as_sealed_and_the_samples_exactly",
            ),
            (
                "the cases are fixed before the first export",
                '    if (run_dir / HANDOFFS_FILE).exists():\n        raise CalibrationError(f"{run_dir / HANDOFFS_FILE} exists',
                "test_cases_cannot_be_fixed_after_a_role_was_exported",
            ),
            (
                "a fixed sample is never rewritten",
                "    if fixed - {digest}:",
                "test_the_cases_are_fixed_once_and_logged",
            ),
            (
                "the fixed cases are the logged ones",
                '    if len(fixed) != 1 or not path.is_file() or _sha(path.read_text("utf-8")) != fixed[0]:',
                "test_a_case_file_changed_after_it_was_fixed_is_refused",
            ),
            ("a role has cases", "    if not jobs:", "test_a_role_without_cases_is_refused"),
            (
                "a role is exported once",
                "    if role in exported:",
                "test_a_role_is_exported_once_into_a_directory_of_its_own",
            ),
            (
                "a role gets a directory of its own",
                "    if handoff.exists() and any(handoff.iterdir()):",
                "test_a_role_is_exported_once_into_a_directory_of_its_own",
            ),
            (
                "a role is exported before it is answered",
                "    if exported is None:\n"
                '        raise CalibrationError(f"role {role} was never exported")\n'
                '    handoff = Path(exported["handoff"])',
                "test_a_role_never_exported_is_refused",
            ),
            (
                "a role is exported before its agents are asked for",
                "    if exported is None:\n"
                '        raise CalibrationError(f"role {role} was never exported")\n'
                '    fixed = thresholds["registry"][role]',
                "test_a_role_never_exported_has_no_agents",
            ),
            (
                "every case is answered",
                "    if not check.ok:",
                "test_an_unanswered_case_is_no_agreement",
            ),
            (
                "an answer is given in the set's role",
                "            if RO.role_of(answer.answered_by) != role:",
                "test_the_answers_must_be_the_roles_and_the_sealed_models",
            ),
            (
                "an answer is stamped with the sealed model",
                "            if answer.model != OH.ANSWER_MODELS[model]:",
                "test_a_stamp_that_is_not_the_sealed_model_is_refused",
            ),
            (
                "a verdict is written once",
                '    if path.exists():\n        raise CalibrationError(f"{path} exists',
                "test_a_verdict_is_written_once",
            ),
            (
                "the writer is measured on a pilot run",
                "        if writer_run is None:",
                "test_a_pilot_run_is_needed_and_must_be_shorts_v1",
            ),
            (
                "the pilot run is a shorts-v1 run",
                "    if R.contract_of(writer_run) != R.SHORTS:",
                "test_a_pilot_run_is_needed_and_must_be_shorts_v1",
            ),
            (
                "the pilot has its sealed sites",
                '    if len(rows) < rule["sites"]:',
                "test_the_pilot_must_have_its_sealed_number_of_sites",
            ),
            (
                "the pilot's first answers are the writer's",
                "    if wrong:",
                "test_a_pilot_written_by_another_model_is_refused",
            ),
        )
    ),
    *(
        Case(
            f"teaser-shorts: calibration: {label}",
            CALIBRATE_SHORTS,
            old,
            new,
            test,
            CALIBRATE_TESTS,
        )
        for label, old, new, test in (
            (
                "a false pass fails the checker",
                '        and len(false_pass) <= rule["false_pass_max"],',
                "        and True,",
                "test_one_false_pass_fails_the_role_even_when_agreement_is_high",
            ),
            (
                "the checker must agree",
                '        "passed": _met(same / len(agree), rule["verdict_agreement_min"])',
                '        "passed": True',
                "test_a_checker_that_fails_the_recorded_passes_disagrees",
            ),
            (
                "a recorded failure must fail again",
                '        "passed": failed >= required,',
                '        "passed": True,',
                "test_a_checker_that_passes_the_recorded_failures_fails",
            ),
            (
                "a seeded defect must be caught",
                '        "passed": len(caught) >= rule["caught_min"],',
                '        "passed": True,',
                "test_a_defect_the_checker_passes_is_named_by_its_kind",
            ),
            (
                "a good card must pass",
                '        "passed": passed >= spec["checker_good"]["pass_min"],',
                '        "passed": True,',
                "test_a_checker_that_fails_the_good_cards_fails",
            ),
            (
                "a contradiction must be caught",
                '            "passed": len(caught) >= required,',
                '            "passed": True,',
                "test_a_verifier_that_misses_a_contradiction_fails",
            ),
            (
                "a verified card is not called contradicted",
                '            "passed": len(falsely) <= rule_v["falsely_contradicted_max"]',
                '            "passed": True',
                "test_a_good_card_called_contradicted_is_counted",
            ),
            (
                "a verifier cites no false source",
                '            and len(false_sources) <= rule_v["false_sources_max"],',
                "            and True,",
                "test_a_quote_the_page_does_not_hold_is_a_false_source",
            ),
            (
                "a strong opener is rated above a weak one",
                '            "passed": ordered >= rule["ordered_right_min"]',
                '            "passed": True',
                "test_one_misordered_pair_fails_the_role",
            ),
            (
                "a rater stays near the reference",
                '            and close >= rule["reference_within_one_min"],',
                "            and True,",
                "test_a_rater_far_from_the_reference_fails",
            ),
            (
                "a reviewer agrees with the record",
                '        "passed": agreement >= spec["adversarial_agreement"]["agreement_min"],',
                '        "passed": True,',
                "test_a_reviewer_that_passes_everything_fails_the_role",
            ),
            (
                "the writer's first answers are clean",
                '            "passed": share >= rule["clean_first_min"],',
                '            "passed": True,',
                "test_a_writer_below_the_floor_is_held_for_the_owner_on_the_top_tier",
            ),
        )
    ),
    # ------------------------------------------------ the fix round (2026-10-09, review of package cards)
    *(
        Case(
            f"teaser-shorts: calibration: {label}",
            CALIBRATE_SHORTS,
            old,
            new,
            test,
            CALIBRATE_TESTS,
        )
        for label, old, new, test in (
            (
                "a case key says nothing of its case",
                "        key = str(uuid.UUID(int=rng.getrandbits(128), version=4))",
                "        key = f\"{job['set']}-{job['number']:03d}\"",
                "test_a_key_says_nothing_of_its_case",
            ),
            (
                "the questions carry one neutral stage",
                '                stage=STAGE,\n                label=job["key"],',
                '                stage=job["set"],\n                label=job["key"],',
                "test_the_questions_do_not_tell_the_role_what_kind_of_case_each_is",
            ),
            (
                "a role's cases are shuffled together",
                "    rng.shuffle(order)",
                "    order = list(order)",
                "test_the_questions_do_not_tell_the_role_what_kind_of_case_each_is",
            ),
            (
                "a good card and its flawed twin are never in one batch",
                '            if len(batch) < size and all(other["site_id"] != job["site_id"] for other in batch):',
                "            if len(batch) < size:",
                "test_the_questions_do_not_tell_the_role_what_kind_of_case_each_is",
            ),
            (
                "the checker must agree on the claims",
                '        and _met(claim_cover.coverage, rule["claim_coverage_min"])\n',
                "",
                "test_verdicts_that_agree_with_claims_that_do_not_fail_the_role",
            ),
        )
    ),
    *(
        Case(f"teaser-shorts: {label}", TEASER_RUN, old, new, test, SHORTS_RUN_TESTS)
        for label, old, new, test in (
            (
                "the canary label is blind",
                '            "label": str(uuid.uuid4()),',
                '            "label": f"canary-{donor}",',
                "test_every_check_batch_carries_one_blind_seeded_defect_beside_its_questions",
            ),
            (
                "the canary card is a site outside the batch",
                "        donor = groups[(index + 1) % len(groups)][1][0]  # one batch: its only site",
                "        donor = groups[index][1][0]  # one batch: its only site",
                "test_every_check_batch_carries_one_blind_seeded_defect_beside_its_questions",
            ),
            (
                "the canary sits at a random place",
                "            canary_at = random.SystemRandom().randrange(len(questions) + 1)",
                "            canary_at = len(questions)",
                "test_the_canary_sits_at_a_random_place_not_always_last",
            ),
            (
                "a re-check outcome names the card it judged",
                '            common["seeded_card_sha256"] = CP.text_sha256(state.writer["card"])',
                '            common["seeded_card_sha256"] = None',
                "test_any_failure_clears_the_card_with_its_reason",
            ),
            (
                "a re-check outcome names the run that wrote the card",
                '            common["seeded_run"] = seeded_run',
                '            common["seeded_run"] = None',
                "test_any_failure_clears_the_card_with_its_reason",
            ),
            (
                "the seeded card keeps the web facts of its provenance",
                '        "web_facts": [dict(fact) for fact in teaser["web_facts"]],',
                '        "web_facts": [],',
                "test_a_card_resting_on_a_web_fact_is_asked_with_that_fact",
            ),
            (
                "a re-check question shows the web facts",
                '        return site.with_web(C.WebFact(**fact) for fact in state.writer["web_facts"])',
                "        return site",
                "test_a_card_resting_on_a_web_fact_is_asked_with_that_fact",
            ),
            (
                "the seeded card's figures may come from its web facts",
                '    ).with_web(C.WebFact(**fact) for fact in teaser["web_facts"])',
                "    )",
                "test_a_card_resting_on_a_web_fact_is_asked_with_that_fact",
            ),
        )
    ),
    *(
        guard(f"teaser-shorts: {label}", TEASER, needle, test, SHORTS_WRITE_TESTS)
        for label, needle, test in (
            (
                "a re-check outcome is held to the card it judged",
                '    if "seeded_card_sha256" in outcome:',
                "test_a_card_written_after_the_seed_is_not_cleared_on_the_old_verdict",
            ),
            (
                "a newer card is not cleared on the old verdict",
                '        if live.card is None or CP.text_sha256(live.card) != outcome["seeded_card_sha256"]:',
                "test_a_card_written_after_the_seed_is_not_cleared_on_the_old_verdict",
            ),
            (
                "a seeded run is held to its card",
                '        if outcome["seeded_run"] is not None:',
                "test_a_card_of_another_run_with_the_same_text_is_not_cleared_either",
            ),
            (
                "a card of another run is not cleared",
                '            if not isinstance(written, dict) or written.get("run") != outcome["seeded_run"]:',
                "test_a_card_of_another_run_with_the_same_text_is_not_cleared_either",
            ),
        )
    ),
    Case(
        "teaser-shorts: a NULL country is no country",
        TEASER,
        '        country=r["country"] or "",',
        '        country=str(r["country"]),',
        "test_a_null_country_in_the_export_is_no_country",
        SHORTS_WRITE_TESTS,
    ),
    Case(
        "teaser-shorts: a card without a card provenance is not pinned",
        REPO / "pipeline/video/shorts_export.py",
        "        return None, None, None",
        '        return row["card_text_sha256"], None, None',
        "test_s13_a_card_without_a_card_provenance_is_never_pinned",
        SHORTS_TESTS_VIDEO,
    ),
]
CASES += TEASER_SHORTS_CASES

#: The reader-gap run of lane wd5 (`population.py build --stage wd5 --reask-cleared | --sites`): which
#: answers are a gap, what a build refuses and what it leaves alone. Every label starts with
#: "wd5r:", so the list runs on its own: `mutation_sweep.py wd5r:`.
WD5R_TESTS = "tests/remediation/test_fields_wd5_reask.py"
WD5R_CASES: list[Case] = [
    # -- which answers are a reader gap
    guard(
        "wd5r: an answer that blames no reader is a dropped lead",
        FIELDS / "population.py",
        '    if READER_BLAME.search(str(latest["reasoning"])) is None:',
        "test_a_date_in_an_answer_that_blames_no_reader_is_a_lead_the_agent_dropped",
        WD5R_TESTS,
    ),
    Case(
        "wd5r: only a counted answer is a gap",
        FIELDS / "population.py",
        '        or latest.get("via") != "counted"\n',
        "        or False\n",
        "test_an_adversarial_rejection_is_a_source_that_was_read",
        WD5R_TESTS,
    ),
    Case(
        "wd5r: only a Claude answer is a gap",
        FIELDS / "population.py",
        "        or not _answered_by_claude(latest)\n",
        "        or False\n",
        "test_a_minimax_answer_or_one_without_a_model_is_not_a_claude_answer",
        WD5R_TESTS,
    ),
    Case(
        "wd5r: only an unresolved answer is a gap",
        FIELDS / "population.py",
        '        latest["decision"] != A.UNRESOLVED\n',
        "        False\n",
        "test_a_keep_is_not_a_gap",
        WD5R_TESTS,
    ),
    Case(
        "wd5r: a year with no era marker states no start",
        FIELDS / "population.py",
        "        if statement.era is not None and statement.hi <= READER_GAP_LATEST_YEAR:",
        "        if statement.hi <= READER_GAP_LATEST_YEAR:",
        "test_a_modern_year_and_a_late_one_state_no_start",
        WD5R_TESTS,
    ),
    Case(
        "wd5r: a year after the scope states no start",
        FIELDS / "population.py",
        "        if statement.era is not None and statement.hi <= READER_GAP_LATEST_YEAR:",
        "        if statement.era is not None:",
        "test_a_modern_year_and_a_late_one_state_no_start",
        WD5R_TESTS,
    ),
    # -- what a site is left alone for
    guard(
        "wd5r: a period stored since is not asked",
        FIELDS / "population.py",
        '    if not is_empty("period_start", stored):',
        "test_a_period_stored_since_is_left_alone_and_counted",
        WD5R_TESTS,
    ),
    guard(
        "wd5r: a site the reader-gap run decided is not asked again",
        FIELDS / "population.py",
        "            if site in reask.already:",
        "test_a_site_a_reader_gap_run_decided_is_skipped_and_counted",
        WD5R_TESTS,
    ),
    # -- what a build refuses
    guard(
        "wd5r: a reader-gap run is a wd5 run",
        FIELDS / "population.py",
        "    if reask is not None and not rule.recheck:",
        "test_a_reader_gap_run_is_one_run_of_the_recheck_rule",
        WD5R_TESTS,
    ),
    guard(
        "wd5r: a reader-gap run has no pilot",
        FIELDS / "population.py",
        "    if reask is not None and (pilot is not None or without is not None):",
        "test_a_reader_gap_run_is_one_run_of_the_recheck_rule",
        WD5R_TESTS,
    ),
    guard(
        "wd5r: a reader-gap run asks something",
        FIELDS / "population.py",
        "    if reask is not None and not (reask.detect or reask.listed):",
        "test_a_reader_gap_run_is_one_run_of_the_recheck_rule",
        WD5R_TESTS,
    ),
    guard(
        "wd5r: a listed site must be askable",
        FIELDS / "population.py",
        "    if bad:",
        "test_a_listed_site_must_be_askable",
        WD5R_TESTS,
    ),
    guard(
        "wd5r: a listed site is a curated site",
        FIELDS / "population.py",
        "        if row is None:\n            bad.append",
        "test_a_listed_site_must_be_askable",
        WD5R_TESTS,
    ),
    guard(
        "wd5r: a listed site was decided by the reader-gap run",
        FIELDS / "population.py",
        "        if again:",
        "test_a_listed_site_that_cannot_be_asked_refuses_before_anything_is_written",
        WD5R_TESTS,
    ),
    guard(
        "wd5r: a listed site comes with a reason",
        FIELDS / "population.py",
        "        if not reason:",
        "test_a_malformed_file_is_refused_by_line",
        WD5R_TESTS,
    ),
    guard(
        "wd5r: a site is listed once",
        FIELDS / "population.py",
        "        if site in listed:",
        "test_a_malformed_file_is_refused_by_line",
        WD5R_TESTS,
    ),
    guard(
        "wd5r: a listed file lists a site",
        FIELDS / "population.py",
        "    if not listed:",
        "test_a_malformed_file_is_refused_by_line",
        WD5R_TESTS,
    ),
    guard(
        "wd5r: the flags are for stage wd5",
        FIELDS / "population.py",
        "            if args.reask_cleared and args.stage != R.RECHECK.stage:",
        "test_the_main_refuses_the_flags_of_another_stage",
        WD5R_TESTS,
    ),
]
CASES += WD5R_CASES


# ------------------------------------------------------------------ lane wd5s: open and flagged fields
OPEN_FIELDS = FIELDS / "open_fields.py"
WD5S_TESTS = "tests/remediation/test_fields_open.py"
WD5S_WORD_TESTS = "tests/remediation/test_fields_words.py"
WD5S_CASES: list[Case] = [
    guard(
        "wd5s: a finding about a value written since is not used",
        OPEN_FIELDS,
        '    if _written_since(site, columns, inputs, row["read_at"]):',
        "test_a_value_written_after_the_review_read_it_is_not_asked",
        WD5S_TESTS,
    ),
    guard(
        "wd5s: only a wrong location asks the country",
        OPEN_FIELDS,
        '    if field == "country" and found["status"] != WRONG:',
        "test_a_wrong_location_asks_the_country_and_an_unclear_one_does_not",
        WD5S_TESTS,
    ),
    Case(
        "wd5s: a settled question is not asked again",
        OPEN_FIELDS,
        "            if state is None:",
        "            if True:",
        "test_a_field_this_lane_decided_is_not_asked_again_for_the_same_reason",
        WD5S_TESTS,
    ),
    Case(
        "wd5s: a rejected answer is asked no third time",
        OPEN_FIELDS,
        "        if states[-1] is not None or len(states) >= ASKED_AT_MOST",
        "        if states[-1] is not None",
        "test_a_field_this_lane_decided_is_not_asked_again_for_the_same_reason",
        WD5S_TESTS,
    ),
    guard(
        "wd5s: a road keeps its point",
        OPEN_FIELDS,
        "        if reason is not None:",
        "test_a_road_keeps_its_point_and_is_listed",
        WD5S_TESTS,
    ),
    Case(
        "wd5s: an emptied cell is not sourced",
        FIELDS / "population.py",
        '    sourced = row["new_value"] is not None and row["confidence"] in SOURCED_CONFIDENCE',
        '    sourced = row["confidence"] in SOURCED_CONFIDENCE',
        "test_a_cell_a_two_source_lane_emptied_is_not_sourced",
        WD5S_TESTS,
    ),
    Case(
        "wd5s: only an asked field is replaced",
        FIELDS / "plan.py",
        '        return field in line["open"]',
        "        return True",
        "test_a_field_the_question_did_not_ask_is_not_replaced",
        WD5S_TESTS,
    ),
    Case(
        "wd5s: a country and its point agree or neither is written",
        FIELDS / "plan.py",
        '    if verdict["agrees"]:',
        "    if True:",
        "test_a_country_and_a_point_are_written_together",
        WD5S_TESTS,
    ),
    guard(
        "wd5s: OpenStreetMap and GeoNames give no point",
        FIELDS / "answers.py",
        "        if rule.open_fields and source_family(url) in NO_POINT_SOURCES:",
        "test_openstreetmap_and_geonames_are_no_source_of_a_point",
        WD5S_WORD_TESTS,
    ),
    guard(
        "wd5s: a merged type is no answer",
        FIELDS / "answers.py",
        "    if target is not None:",
        "test_a_merged_alias_is_refused_with_its_target",
        WD5S_WORD_TESTS,
    ),
    Case(
        "wd5s: a confirmed value waits for its write",
        OPEN_FIELDS,
        '    return SETTLED if decision["site_id"] in written.sites else WAITING',
        "    return SETTLED",
        "test_a_written_value_is_done_and_an_unplanned_one_waits",
        WD5S_TESTS,
    ),
    guard(
        "wd5s: a refused write opens its question again",
        OPEN_FIELDS,
        '    if (decision["site_id"], decision["field"]) in written.refusals:',
        "test_a_refused_write_is_asked_again_at_most_once",
        WD5S_TESTS,
    ),
    guard(
        "wd5s: a refused place asks point and country",
        OPEN_FIELDS,
        "    if place is not None and since and any(field in out for field in PLACE):",
        "test_a_settled_partner_comes_along_with_what_the_run_said",
        WD5S_TESTS,
    ),
    Case(
        "wd5s: a review of the old place is stale",
        OPEN_FIELDS,
        '        columns += ["name", "source_url"]',
        "        columns += []",
        "test_a_review_of_the_old_place_is_not",
        WD5S_TESTS,
    ),
    Case(
        "wd5s: the old place's type keeps no point",
        OPEN_FIELDS,
        "        own_type = moved is None and not doubted",
        "        own_type = not doubted",
        "test_the_old_places_type_does_not_keep_its_point",
        WD5S_TESTS,
    ),
    Case(
        "wd5s: a generic class says no shape",
        OPEN_FIELDS,
        '        if kind != "generic"\n        and not FRAMES',
        "        if not FRAMES",
        "test_what_is_a_line_or_an_area",
        WD5S_TESTS,
    ),
    Case(
        "wd5s: the old place's article is not shown",
        FIELDS / "handoff.py",
        '    if not line.get("moved"):',
        "    if True:",
        "test_a_moved_record_shows_only_the_article_it_names_now",
        WD5S_TESTS,
    ),
    Case(
        "wd5s: a start falls with its type",
        FIELDS / "adversarial.py",
        '    if year == int(decision["value"]):',
        "    if True:",
        "test_a_start_falls_with_the_type_it_was_read_with",
        WD5S_TESTS,
    ),
    Case(
        "wd5s: a type under question dates nothing",
        FIELDS / "answers.py",
        '    asked = "site_type" in given or "site_type" in line.get("open", {})',
        "    asked = False",
        "test_the_type_under_question_does_not",
        WD5S_WORD_TESTS,
    ),
    guard(
        "wd5s: the late phase has a key of its own",
        FIELDS / "period_words.py",
        "    if phase is not None and own is not None:",
        "test_the_wider_word_is_refused_where_the_table_holds_the_late_phase",
        WD5S_WORD_TESTS,
    ),
    Case(
        "wd5s: a span says its epoch once",
        FIELDS / "period_words.py",
        "_SPAN_GLUED.sub(glued, _SPAN_BEFORE.sub(before, text))",
        "_SPAN_GLUED.sub(glued, text)",
        "test_a_span_is_dated_by_the_phase_it_begins_with",
        WD5S_WORD_TESTS,
    ),
    Case(
        "wd5s: a span whose phase stands behind",
        FIELDS / "period_words.py",
        "    text = _SPAN_AFTER.sub(after, ",
        "    text = str(",
        "test_a_span_of_phases_names_each_of_them",
        WD5S_WORD_TESTS,
    ),
    Case(
        "wd5s: one mention in two languages",
        FIELDS / "period_words.py",
        "*filter(_is_late, found))]",
        ")]",
        "test_a_late_phase_with_a_start_of_its_own",
        WD5S_WORD_TESTS,
    ),
    Case(
        "wd5s: late medieval is a key",
        FIELDS / "period_words.py",
        '_LATE_KEYS = {"medieval": "late middle ages", ',
        "_LATE_KEYS = {",
        "test_late_medieval_is_the_late_middle_ages",
        WD5S_WORD_TESTS,
    ),
    Case(
        "wd5s: a late phase begins at its own year",
        PERIODS_PY,
        "    start = LATE_STARTS.get(key)",
        "    start = None",
        "test_a_late_phase_with_a_start_of_its_own",
        WD5S_WORD_TESTS,
    ),
    Case(
        "wd5s: an end on an edge closes the band before",
        PERIODS_PY,
        "categorize_period(end - 1 if start is None else start)",
        "categorize_period(end if start is None else start)",
        "test_an_end_on_the_edge_of_a_band_closes_the_band_before_it",
        PERIODS_TESTS,
    ),
    Case(
        "wd5s: a long earthwork has no one point",
        OPEN_FIELDS,
        "        or (site_type == EARTHWORK and LINEAR_NAME.search(name))\n",
        "",
        "test_what_is_a_line_or_an_area",
        WD5S_TESTS,
    ),
]
CASES += WD5S_CASES

# ----------------------------------------------- D57 (2026-10-24): the insert lane's guards
INSERT_SITE = REPO / "scripts/remediation/insert_site"
INSERT_CANDIDATES = INSERT_SITE / "candidates.py"
INSERT_RESEARCH = INSERT_SITE / "research.py"
INSERT_PLAN = INSERT_SITE / "plan.py"
INSERT_WRITER = INSERT_SITE / "writer.py"
INSERT_TESTS = "tests/remediation/test_insert_site.py"

INSERT_SITE_CASES: list[Case] = [
    # the candidate list
    guard(
        "insert-site: the list is the 38 in-rows",
        INSERT_CANDIDATES,
        "    if len(chosen) != EXPECTED_IN_ROWS:",
        "test_a_csv_with_another_count_is_not_the_list",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a candidate needs a point",
        INSERT_CANDIDATES,
        '        if line["p625"] is None:',
        "test_what_does_not_resolve_says_why",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: a pinned exclusion is excluded",
        INSERT_CANDIDATES,
        "        elif qid in excluded:",
        "        elif False:",
        "test_a_pinned_exclusion_is_resolved_and_excluded",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a curated item is curated already",
        INSERT_CANDIDATES,
        '        if line["status"] == CANDIDATE and held:',
        "test_a_curated_item_or_article_makes_the_candidate_curated_already",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a parent pin names one site",
        INSERT_CANDIDATES,
        "            if len(found) != 1:",
        "test_a_parent_pin_must_name_one_curated_site",
        INSERT_TESTS,
    ),
    # the research answer
    guard(
        "insert-site: a name carries no D23 defect",
        INSERT_RESEARCH,
        "    if defects:",
        "test_a_name_with_a_comma_qualifier_is_refused",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a quote holds the name",
        INSERT_RESEARCH,
        "    if not any(_names(q, value) for _, q in answer.quotes):",
        "test_a_name_no_quote_holds_is_refused",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: the UK by its parts",
        INSERT_RESEARCH,
        "    if value == UNITED_KINGDOM:",
        "test_a_country_the_lane_cannot_take_is_refused",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a census-clean country",
        INSERT_RESEARCH,
        "    if not _country_is_canonical(value):",
        "test_a_country_the_lane_cannot_take_is_refused",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a quote names the country",
        INSERT_RESEARCH,
        "    if not any(_names(q, form) for _, q in answer.quotes for form in forms):",
        "test_a_country_the_lane_cannot_take_is_refused",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: two to eight sources",
        INSERT_RESEARCH,
        "    if not MIN_SOURCES <= len(quotes) <= MAX_SOURCES:",
        "test_the_description_sources_are_bounded_and_never_our_own_site",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: no source of our own",
        INSERT_RESEARCH,
        "    if families & RULE.forbidden_families:",
        "test_the_description_sources_are_bounded_and_never_our_own_site",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: the role answers",
        INSERT_RESEARCH,
        "                if problem is not None:",
        "test_an_answer_without_the_role_is_refused",
        INSERT_TESTS,
    ),
    # the plan
    guard(
        "insert-site: plan waits for the re-asks",
        INSERT_PLAN,
        "    if waiting:",
        "test_the_plan_waits_for_the_reasks",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a step is planned once",
        INSERT_PLAN,
        "    if (target / PLAN_FILE).exists():",
        "test_a_step_is_planned_once",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: plan refuses a curated item",
        INSERT_PLAN,
        "        if ids.get(qid):",
        "test_a_curated_item_is_refused",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a taken id plans again",
        INSERT_PLAN,
        "        if taken.get(qid):",
        "test_a_taken_id_means_plan_again",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: the country holds the point",
        INSERT_PLAN,
        '        if not verdict["agrees"]:',
        "test_a_point_outside_its_country_is_refused",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a name twin nearby",
        INSERT_PLAN,
        "        if near:",
        "test_a_name_twin_nearby_is_refused_and_a_far_one_is_not",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: the scope refusal is applied",
        INSERT_PLAN,
        "        if out_of_scope is not None:",
        "test_a_dated_site_out_of_scope_is_refused",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: D58 nothing after 1500",
        INSERT_PLAN,
        "    if period_start > LAST_YEAR:",
        "test_the_scope_rule_d58",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: D58 medieval Europe",
        INSERT_PLAN,
        '        if iso is not None and _continents().get(iso) == "Europe":',
        "test_the_scope_rule_d58",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a retired parent",
        INSERT_PLAN,
        '    if row["scope_status"] == RETIRED:',
        "test_a_pinned_parent_must_hold_the_d25_invariants",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a parent at depth one",
        INSERT_PLAN,
        '    if row["parent_site_id"] is not None:',
        "test_a_pinned_parent_must_hold_the_d25_invariants",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a parent in reach",
        INSERT_PLAN,
        '    if row["country"] != country or metres > PARENT_METRES:',
        "test_a_pinned_parent_must_hold_the_d25_invariants",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a promoted proposal",
        INSERT_PLAN,
        '        if p["status"] in C.CLOSED_PROPOSALS:',
        "test_a_proposal_the_lane_cannot_close_refuses_the_site",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a radar row is promoted with it",
        INSERT_PLAN,
        '        if p["contribution_id"] is not None:',
        "test_a_radar_backed_proposal_is_closed_and_its_contribution_promoted",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a promoted radar row refuses",
        INSERT_PLAN,
        '            if p["contribution_status"] == PROMOTED or p["contribution_promoted"] is not None:',
        "test_a_proposal_the_lane_cannot_close_refuses_the_site",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the radar row is journalled",
        INSERT_PLAN,
        "            + len(CONTRIBUTION_COLUMNS) * len(self.contributions)\n",
        "",
        "test_a_radar_backed_proposal_is_closed_and_its_contribution_promoted",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: a twin by a curated alias",
        INSERT_PLAN,
        '        f"({site}.name_normalized = {key} OR EXISTS (SELECT 1 FROM unified_site_names tn "\n'
        '        f"WHERE tn.site_id = {site}.id AND tn.name_normalized = {key}))"',
        '        f"({site}.name_normalized = {key})"',
        "test_the_twin_read_and_guard_4_read_the_curated_names_too",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: one alias per key",
        INSERT_PLAN,
        "                if key not in seen:",
        "                if True:",
        "test_a_proposal_name_with_the_labels_key_adds_no_alias",
        INSERT_TESTS,
    ),
    # the writer
    guard(
        "insert-site: a refusal text fits its literal",
        INSERT_WRITER,
        "    if not _SAYS.match(says):",
        "test_a_refusal_text_that_would_break_its_literal_is_refused",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: guard 2 compares the record",
        INSERT_WRITER,
        "u.source_record_id = p.source_record_id",
        "u.source_record_id = u.source_record_id",
        "test_each_guard_reads_what_it_names",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: guard 3 compares the item",
        INSERT_WRITER,
        "AND e.value = p.qid)",
        "AND e.value = e.value)",
        "test_each_guard_reads_what_it_names",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the journal is counted per site",
        INSERT_WRITER,
        "WHERE COALESCE(l.n, 0) <> p.journal_rows",
        "WHERE COALESCE(l.n, 0) < p.journal_rows",
        "test_each_invariant_reads_what_it_names",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the undo moves only the reason",
        INSERT_WRITER,
        "        len(step.inserts)\n        + len(P.PROPOSAL_COLUMNS) * len(proposal_rows)",
        "        2 * len(step.inserts)\n        + len(P.PROPOSAL_COLUMNS) * len(proposal_rows)",
        "test_the_undo_moves_only_the_staged_reason",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: the lint refuses a DELETE",
        INSERT_WRITER,
        '        if re.search(rf"\\b{forbidden}\\b", code, re.IGNORECASE):',
        "test_the_lint_refuses_another_shape",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the lint blanks literals",
        INSERT_WRITER,
        "            out.append(\"''\")",
        "            out.append(sql[i : j + 1])",
        "test_the_lint_reads_code_and_not_literals_or_comments",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: the lint drops comments",
        INSERT_WRITER,
        '        if ch == "-" and sql.startswith("--", i):',
        "test_the_lint_reads_code_and_not_literals_or_comments",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: plan lints before it writes",
        REPO / "scripts/remediation/insert_site/run.py",
        "        W.render_checked(step)  # both statements render and lint before any file is written",
        "        pass",
        "test_a_statement_the_lint_refuses_leaves_no_plan_behind",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: guard 4 reads curated aliases",
        INSERT_WRITER,
        "AND {P.twin_predicate('u', 'p.name_key')} ",
        "AND u.name_normalized = p.name_key ",
        "test_the_twin_read_and_guard_4_read_the_curated_names_too",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: guard 6 compares the radar link",
        INSERT_WRITER,
        '        + [f"{sp}.contribution_id::text IS NOT DISTINCT FROM {q}.contribution_id"]',
        "        + []",
        "test_each_guard_reads_what_it_names",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: guard 8 compares the radar row",
        INSERT_WRITER,
        'f"DISTINCT FROM {_lit(P.PROMOTED)} OR NOT ({contribution_held()})"',
        'f"DISTINCT FROM {_lit(P.PROMOTED)}"',
        "test_each_guard_reads_what_it_names",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the proposal UPDATE holds old values",
        INSERT_WRITER,
        "           AND {proposal_held()}",
        "           AND true",
        "test_each_update_carries_its_old_values_and_counts_its_rows",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the radar UPDATE holds old values",
        INSERT_WRITER,
        "           AND {contribution_held()}",
        "           AND true",
        "test_each_update_carries_its_old_values_and_counts_its_rows",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the proposal write counts its rows",
        INSERT_WRITER,
        '{_written(stamp, WRITE_SAYS["proposals"], "_ins_prop", len(P.PROPOSAL_COLUMNS))}',
        "",
        "test_each_update_carries_its_old_values_and_counts_its_rows",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the radar write counts its rows",
        INSERT_WRITER,
        '{_written(stamp, WRITE_SAYS["contributions"], "_ins_contrib", len(P.CONTRIBUTION_COLUMNS))}',
        "",
        "test_each_update_carries_its_old_values_and_counts_its_rows",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the undo locks first",
        INSERT_WRITER,
        "      ORDER BY sp.id FOR UPDATE OF sp;",
        "      ORDER BY sp.id;",
        "test_the_undo_locks_and_restores_only_what_the_insert_wrote",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the undo restores only its own write",
        INSERT_WRITER,
        "           AND {proposal_written()}",
        "           AND true",
        "test_the_undo_locks_and_restores_only_what_the_insert_wrote",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the undo restores only its own radar write",
        INSERT_WRITER,
        "           AND {contribution_written()}",
        "           AND true",
        "test_the_undo_locks_and_restores_only_what_the_insert_wrote",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the read-back checks the radar row",
        INSERT_WRITER,
        '                or held_c["enrichment_status"] != P.PROMOTED\n',
        "",
        "test_a_radar_contribution_reads_back",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: the undo read-back checks proposals",
        INSERT_WRITER,
        '            if got is None or any(got[c] != p["old"][c] for c in P.PROPOSAL_COLUMNS):',
        "test_the_undo_reads_back_the_restored_proposal_and_contribution",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: the undo read-back checks radar rows",
        INSERT_WRITER,
        '            if got is None or any(got[k] != c["old"][k] for k in P.CONTRIBUTION_COLUMNS):',
        "test_the_undo_reads_back_the_restored_proposal_and_contribution",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: probe 5 corrupts the name rows",
        INSERT_WRITER,
        '        (5, replace(first, names=[{**first.names[0], "name_key": bad_key}, *first.names[1:]])),',
        "        (5, replace(first, name_key=bad_key)),",
        "test_every_probe_corrupts_the_table_its_guard_reads",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: probe 5 spares guard 4's rows",
        INSERT_WRITER,
        '        (5, replace(first, names=[{**first.names[0], "name_key": bad_key}, *first.names[1:]])),',
        "        (5, replace(first, name_key=bad_key)),",
        "test_the_guard_5_probe_reaches_the_name_rows_and_spares_guard_4",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: guard 8 gets its probe",
        INSERT_WRITER,
        "    if contribution_holder is not None:",
        "test_a_radar_backed_step_probes_guard_8",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: an apply creates a row",
        INSERT_WRITER,
        '    if kind == "apply" and not inserting:',
        "test_the_lint_refuses_another_shape",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: the undo first",
        INSERT_WRITER,
        "    if not rollback.is_file():",
        "test_emit_needs_the_undo_first",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: only the rendered statement",
        INSERT_WRITER,
        "        if text != render(step):",
        "test_an_edited_statement_is_never_sent",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: never apply twice",
        INSERT_WRITER,
        "    if already:",
        "test_a_stamp_that_journals_already_is_never_applied_again",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: the undo rehearses on the landed rows",
        INSERT_WRITER,
        "    if journal_count(step.run_stamp) != sum(i.journal_rows for i in step.inserts):",
        "test_the_undo_is_rehearsed_only_on_the_landed_write",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: an empty journal after exit 3",
        INSERT_WRITER,
        "    if count == 0 and session_ended:",
        "test_a_stopped_script_with_an_empty_journal_did_not_commit",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a differing column deviates",
        INSERT_WRITER,
        "            if got_text != want:",
        "test_a_differing_column_is_a_deviation",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a missing journal row deviates",
        INSERT_WRITER,
        "        if len(logged) != i.journal_rows:",
        "test_a_missing_journal_row_is_a_deviation",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: accepted once",
        INSERT_WRITER,
        "    if accepted.exists():",
        "test_accept_records_once_and_lists_the_sites",
        INSERT_TESTS,
    ),
    # O12 (2026-11-10): the staged insert - written retired with the staged reason, no page
    Case(
        "insert-site: the row is planned retired",
        INSERT_PLAN,
        '            "scope_status": RETIRED,  # O12: written hidden, shown by the scope lane\'s '
        "un-retire",
        '            "scope_status": "in_scope",',
        "test_the_row_is_planned_hidden_with_the_staged_reason",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the reason is the staged one",
        INSERT_PLAN,
        '        f"{D57_STAGED_PREFIX} inserted hidden as an Ancient Nerds Original by the insert '
        'lane, "',
        '        f"D57: inserted hidden as an Ancient Nerds Original by the insert lane, "',
        "test_the_row_is_planned_hidden_with_the_staged_reason",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the row is written retired",
        INSERT_WRITER,
        "           {_lit(RETIRED)}, p.scope_reason, now(), p.parent_site_id",
        "           'in_scope', p.scope_reason, now(), p.parent_site_id",
        "test_the_row_is_written_retired_and_never_in_scope",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: a row that is not staged breaks the invariant",
        INSERT_WRITER,
        "            f\"NOT {d57_staged_sql('u')}\",\n",
        "",
        "test_the_rows_invariant_holds_the_row_staged_and_without_a_page",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: a row with a page breaks the invariant",
        INSERT_WRITER,
        "            f\"({curated_page('u')})\",\n",
        "",
        "test_the_rows_invariant_holds_the_row_staged_and_without_a_page",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: only a staged plan is rendered",
        INSERT_WRITER,
        "    if plain:",
        "test_a_plan_without_the_staged_reason_is_never_rendered",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the undo expects the staged pair",
        INSERT_WRITER,
        '            f"WHERE u.id IS NULL OR u.source_id <> {_lit(P.CURATED)} OR NOT "\n'
        "            f\"{d57_staged_sql('u')} OR u.scope_reason IS DISTINCT FROM p.scope_reason\"",
        '            f"WHERE u.id IS NULL OR u.source_id <> {_lit(P.CURATED)} OR "\n'
        '            "u.scope_reason IS DISTINCT FROM p.scope_reason"',
        "test_the_undo_moves_only_the_staged_reason",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: leaving the staged rows out keeps a retired row without a reason",
        REPO / "pipeline/utils/public_sites.py",
        "f\"AND COALESCE({_column(alias, 'scope_reason')}, '') LIKE '{prefix}%')\"",
        "f\"AND {_column(alias, 'scope_reason')} LIKE '{prefix}%')\"",
        "test_leaving_the_staged_rows_out_keeps_every_other_retired_row",
        "tests/pipeline/test_public_sites.py",
    ),
    # the card_stats row of each new site, created and journalled in the insert's transaction
    Case(
        "insert-site: the card row is counted in the journal",
        INSERT_PLAN,
        "            + len(self.card_columns())\n",
        "",
        "test_the_journal_rows_are_counted_per_write",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the card row carries its civilization",
        INSERT_PLAN,
        "            CARD_CIVILIZATION: self.country,\n",
        "",
        "test_the_card_row_leaves_no_null_the_card_stats_lane_cannot_fill",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the cards invariant holds the civilization",
        INSERT_WRITER,
        '            + f" OR c.{P.CARD_CIVILIZATION} IS DISTINCT FROM p.country OR c.empires IS '
        'DISTINCT "',
        '            + " OR c.empires IS DISTINCT "',
        "test_the_cards_invariant_holds_the_whole_placeholder",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the card row is journalled from the created row",
        INSERT_WRITER,
        "    SELECT {st}, {test}, 'card_stats', t.col, ins.site_id::text, NULL, t.val,",
        "    SELECT {st}, {test}, 'card_stats', t.col, ins.site_id::text, t.val, t.val,",
        "test_the_card_row_is_created_and_journalled_with_the_site",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a missing card row deviates",
        INSERT_WRITER,
        "        if card is None:",
        "test_a_missing_card_row_is_a_deviation",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a placeholder that differs deviates",
        INSERT_WRITER,
        "                if card[column] != want:",
        "test_a_placeholder_that_differs_is_a_deviation",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: a recomputed card is no deviation",
        INSERT_WRITER,
        "        elif _is_placeholder(card):",
        "        else:",
        "test_a_card_an_api_start_recomputed_is_said_and_is_no_deviation",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a recomputed card is said",
        INSERT_WRITER,
        "    if qids:",
        "test_a_card_an_api_start_recomputed_is_said_and_is_no_deviation",
        INSERT_TESTS,
    ),
    guard(
        "insert-site: a card journal row is held to the plan",
        INSERT_WRITER,
        '                if row["new_value"] != want:',
        "test_a_card_journal_row_that_differs_is_a_deviation",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: accept records the recomputed cards",
        INSERT_WRITER,
        '        "card_rows_recomputed": recomputed_cards(step, read=read),',
        '        "card_rows_recomputed": [],',
        "test_accept_holds_after_an_api_start_and_records_the_recomputed_cards",
        INSERT_TESTS,
    ),
    # the card_stats lane after an insert (its counterfactual must know the new sites)
    Case(
        "insert-site: card_stats reads past a created card",
        CARD_STATS,
        '        if not (j["old_value"] is None and (j["run_stamp"], j["row_pk"]) in created)',
        "        if True",
        "test_a_card_the_insert_lane_created_is_not_a_foreign_write",
        CARD_TESTS,
    ),
    Case(
        "insert-site: card_stats reads past a creation and nothing else",
        CARD_STATS,
        '        if not (j["old_value"] is None and (j["run_stamp"], j["row_pk"]) in created)',
        '        if (j["run_stamp"], j["row_pk"]) not in created',
        "test_only_the_rows_of_a_creation_are_read_past",
        CARD_TESTS,
    ),
    Case(
        "insert-site: a creation is told by the card's own key",
        CARD_STATS,
        '        and j["new_value"] == j["row_pk"]\n    }\n\n\ndef basis_pointer(',
        "    }\n\n\ndef basis_pointer(",
        "test_only_the_rows_of_a_creation_are_read_past",
        CARD_TESTS,
    ),
    Case(
        "insert-site: card_stats leaves an inserted site out",
        CARD_STATS,
        'for row in sites if row["id"] not in created}',
        "for row in sites}",
        "test_a_site_the_insert_lane_created_after_the_horizon_was_not_there",
        CARD_TESTS,
    ),
    Case(
        "insert-site: card_stats reads only inserts past the horizon",
        CARD_STATS,
        'and int(entry["id"]) > basis.since',
        "and True",
        "test_a_site_the_insert_lane_created_after_the_horizon_was_not_there",
        CARD_TESTS,
    ),
    # the plan and the last exported round (G8); the undo's reason IndexNow reads (G7)
    guard(
        "insert-site: the last exported round is imported",
        INSERT_PLAN,
        "    if unimported:",
        "test_the_plan_waits_for_the_import_of_the_last_exported_round",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the rounds after the import are the unimported ones",
        INSERT_RESEARCH,
        '    return [r["round"] for r in read_rounds(run) if r["round"] > imported]\n',
        '    return [r["round"] for r in read_rounds(run) if r["round"] < imported]\n',
        "test_the_plan_waits_for_the_import_of_the_last_exported_round",
        INSERT_TESTS,
    ),
    Case(
        "insert-site: the undo's reason begins with the undone prefix",
        INSERT_WRITER,
        '        f"{D57_UNDONE_PREFIX} ({step.rollback_stamp}): retired, never deleted - '
        'ancient_nerds is "\n',
        '        f"D57 undone ({step.rollback_stamp}): retired, never deleted - ancient_nerds is "\n',
        "test_the_undo_moves_only_the_staged_reason",
        INSERT_TESTS,
    ),
]
CASES += INSERT_SITE_CASES


# ------------------------------- lane WB's exact-disclosure correction (owner decision D56, 2026-10-24)
#: `card_disclosure_exact.py` (the list, the one-key decision, the step, the acceptance), the
#: correction pair it shares with lane WB's acceptance (`teaser.py`), its registration in
#: `lane.py`/`apply.py`, and `verify_writes4`'s key rule for its stamp.
CARD_EXACT = MECHANICAL / "card_disclosure_exact.py"
CARD_EXACT_TESTS = "tests/remediation/test_card_disclosure_exact.py"
VERIFY_WRITES4 = REPO / "output/remediation/tools/verify_writes4.py"
CARD_EXACT_CASES: list[Case] = [
    *(
        guard(f"card exact: {label}", path, needle, test, CARD_EXACT_TESTS)
        for label, path, needle, test in (
            (
                "a version-2 provenance is read as one with models",
                CARD_EXACT,
                '        if provenance.get("v") != CP.VERSION_3:',
                "test_a_card_whose_disclosure_its_models_derive_is_not_listed",
            ),
            (
                "a card whose disclosure its models derive is listed",
                CARD_EXACT,
                "        if held == derived:",
                "test_a_card_whose_disclosure_its_models_derive_is_not_listed",
            ),
            (
                "another pair of disclosures is corrected by a guess",
                CARD_EXACT,
                "        if (held, derived) != (OLD, NEW):",
                "test_another_pair_is_refused_never_guessed",
            ),
            (
                "raw_data spelled otherwise is written",
                CARD_EXACT,
                "    if reprint(raw) != live.raw_data:",
                "test_a_site_that_cannot_be_corrected_is_listed_not_written",
            ),
            (
                "a corrected site is planned again",
                CARD_EXACT,
                '    if held == {**item.provenance, "ai_system": NEW}:',
                "test_a_site_that_cannot_be_corrected_is_listed_not_written",
            ),
            (
                "a provenance written again since is corrected",
                CARD_EXACT,
                "    if held != item.provenance:",
                "test_a_site_that_cannot_be_corrected_is_listed_not_written",
            ),
            (
                "the live models are not asked again",
                CARD_EXACT,
                "    if derived_of(held) != NEW:",
                "test_a_provenance_whose_models_no_longer_derive_the_opus_only_string_is_listed",
            ),
            (
                "an export of two snapshots is planned",
                CARD_EXACT,
                "    if live.premise != C.premise_of(held):",
                "test_an_export_that_is_not_one_snapshot_is_refused",
            ),
            (
                "a list that is not the pinned one is planned",
                CARD_EXACT,
                "    if sorted(by_site) != sorted(set(LIST.SITE_IDS)) or len(by_site) != len(listed):",
                "test_a_list_that_is_not_the_pinned_one_is_refused",
            ),
            (
                "a step is planned twice",
                CARD_EXACT,
                "    if out.exists():",
                "test_a_step_is_planned_once_and_the_next_waits",
            ),
            (
                "a rollback row is accepted",
                CARD_EXACT,
                "    if undone:",
                "test_a_rollback_row_is_a_deviation",
            ),
            (
                "a plan that moves a second key is accepted",
                CARD_EXACT,
                '        if not W.moves_disclosure_key(row["old_value"], row["new_value"], CORRECTION):',
                "test_a_correction_that_moved_more_than_one_key_is_a_deviation",
            ),
            (
                "an acceptance is recorded at deviations, or twice",
                CARD_EXACT,
                "    if not found and not path.exists():",
                "test_the_written_step_is_accepted_once",
            ),
            (
                "rewrite_disclosure writes over another value",
                TEASER,
                "    if not names_disclosure(raw, correction.old):",
                "test_rewrite_disclosure_holds_the_old_value",
            ),
            (
                "lane WB's acceptance takes two standing corrections",
                TEASER,
                "    if len(standing) != 1:",
                "test_two_standing_corrections_are_not_the_steps",
            ),
            (
                "the lane does not resolve for apply.py",
                LANE,
                "    if CARD_EXACT_LANE.match(name):",
                "test_the_lanes_resolve_by_name_for_apply",
            ),
            (
                "apply.py reads another lane's read-back",
                APPLY,
                "    if CARD_EXACT_LANE.match(lane.name):",
                "test_the_lanes_resolve_by_name_for_apply",
            ),
        )
    ),
    *(
        Case(f"card exact: {label}", path, old, new, test, CARD_EXACT_TESTS)
        for label, path, old, new, test in (
            (
                "the acceptance does not derive the disclosure from the models again",
                CARD_EXACT,
                "        elif derived_of(provenance) != NEW:",
                "        elif False:",
                "test_a_disclosure_its_models_do_not_derive_is_a_deviation",
            ),
            (
                "a journal row that moved a second key is accepted",
                CARD_EXACT,
                '        elif not W.moves_disclosure_key(entry["old_value"], entry["new_value"], CORRECTION):',
                "        elif False:",
                "test_a_correction_that_moved_more_than_one_key_is_a_deviation",
            ),
            (
                "the lane corrects to the 2026-09 Opus string",
                TEASER,
                "    EXACT_STAMP, EXACT_STAMP_PREFIX, M.AI_SYSTEM_CLAUDE, M.AI_SYSTEM_CLAUDE_OPUS",
                "    EXACT_STAMP, EXACT_STAMP_PREFIX, M.AI_SYSTEM_CLAUDE, M.AI_SYSTEM_OPUS",
                "test_the_lane_owns_the_claude_string_and_the_opus_only_string_of_d56",
            ),
            (
                "every stamp is read as the exact lane's",
                TEASER,
                "    return next((c for c in CORRECTIONS if c.stamp.match(stamp)), None)",
                "    return EXACT_CORRECTION",
                "test_the_two_corrections_have_their_own_stamps",
            ),
            (
                "lane WB's acceptance forgets the exact lane",
                TEASER,
                "CORRECTIONS = (DISCLOSURE_CORRECTION, EXACT_CORRECTION)",
                "CORRECTIONS = (DISCLOSURE_CORRECTION,)",
                "test_the_step_after_its_site_was_corrected_is_still_accepted",
            ),
            (
                "lane WB's acceptance takes a correction from another value",
                TEASER,
                "    if not names_disclosure(planned, correction.old):\n        return None\n",
                "    if False:\n        return None\n",
                "test_a_cell_that_names_another_value_is_not_corrected_by_this_lane",
            ),
            (
                "lane WB's acceptance counts a correction of an earlier step's cell",
                TEASER,
                '        and canonical(j["old_value"]) == start',
                "        and True",
                "test_an_earlier_steps_correction_on_the_site_is_not_this_steps",
            ),
            (
                "lane WB's acceptance takes a correction from another start",
                TEASER,
                '        and canonical(j["old_value"]) == start',
                "        and True",
                "test_a_correction_that_starts_from_another_value_is_not_the_steps",
            ),
            (
                "verify_writes4 takes the exact lane's stamp for any keys",
                VERIFY_WRITES4,
                "        and not WB.moves_disclosure_key(link.old, link.new, correction)",
                "        and False",
                "test_a_correction_that_moved_a_second_key_is_never_superseding",
            ),
        )
    ),
]
CASES += CARD_EXACT_CASES


# ---------------------------------------------- D58 the label rule, D50 the disputed sites (2026-10-24)
#: The label rule (`pipeline/normalizers/dates.py`), its SQL (`lane.py`), the un-retire lane
#: (`identity_lanes.scope_unretire_lane`) and its planner (`scope_unretire.py`). Every label starts
#: with "d58" or "d50" - `mutation_sweep.py d58 d50` runs exactly these.
UNRETIRE = MECHANICAL / "scope_unretire.py"
#: `DATES` names `scripts/remediation/fields/dates.py` from the WD3 group on.
LABEL_RULE = REPO / "pipeline/normalizers/dates.py"
IDENTITY_LANES = MECHANICAL / "identity_lanes.py"
LABEL_TESTS = "tests/pipeline/test_scope_label_rule.py"
UNRETIRE_TESTS = "tests/remediation/test_scope_unretire.py"
UNRETIRE_STAYS = "test_a_date_retirement_the_label_rule_does_not_keep_stays"
UNRETIRE_MUSEUM = "test_a_pinned_museum_comes_back_outside_the_medieval_old_world_only"
UNRETIRE_D50_WAITS = "test_a_d50_site_waits_for_its_dispute_text"
UNRETIRE_D50_SQL = "test_a_d50_site_passes_only_with_its_dispute_text"
#: D21 in the D50 gate (code gap wn-and-disputes#3, 2026-11-11): both positions kept, not written.
UNRETIRE_D50_KEPT_SQL = "test_a_d50_site_passes_only_with_both_positions_kept"
UNRETIRE_D50_KEPT = "test_a_d50_site_whose_text_kept_one_position_waits"
#: The export's own SQL, run in SQLite and handed to the planner (review of B4, 2026-11-11).
UNRETIRE_D50_EXPORT = "test_the_dispute_export_hands_the_gate_the_run_and_the_record_it_decides_on"
UNRETIRE_DATE_SQL = "test_a_label_un_retirement_inside_the_window_passes_and_every_other_fails"
UNRETIRE_MUSEUM_SQL = "test_a_museum_un_retirement_needs_a_museum_outside_the_medieval_old_world"
UNRETIRE_JOURNAL = "test_only_a_journalled_retirement_is_taken_back"
UNRETIRE_WAVES = "test_a_wave_writes_its_files_and_is_never_replaced_or_planned_twice"
UNRETIRE_PLACED_SQL = (
    "test_a_label_un_retirement_needs_a_placed_dated_site_that_is_no_viking_or_non_site"
)
#: The card test (review of B5, 2026-11-11): no card, or one the card lane judged against the
#: text the site holds - never "a later journal row", which the reversal of the clear is.
UNRETIRE_CARD_SQL = "test_a_d50_site_passes_only_without_a_card_or_with_one_judged_against_its_text"
UNRETIRE_D50_CARD = "test_a_d50_site_waits_until_its_card_is_cleared_or_judged_against_its_text"
UNRETIRE_EXPORT = "test_the_export_is_one_read_only_snapshot_of_the_retired_and_their_journal"
#: The doors the label rule guards where no verdict is asked (D58, review of 2026-10-24).
LOADER_SCOPE = REPO / "pipeline/unified_loader.py"
LOADER_SCOPE_TESTS = "tests/pipeline/test_loader_scope_rule.py"
LOADER_SCOPE_TEST = "test_the_loader_keeps_only_what_the_label_rule_admits_without_a_verdict"
SITE_IDENTIFIER = REPO / "pipeline/lyra/site_identifier.py"
PROMOTE_TESTS = "tests/pipeline/test_radar_auto_promote.py"
PROSPECTOR = REPO / "pipeline/lyra/prospector"
PROSPECTOR_TESTS = "tests/pipeline/test_prospector_scope_rule.py"
_DATE_KEPT = (
    "        f\"AND NOT {outside_label_window('u.')} AND NOT {label_borderline_sql('u.')} \"\n"
)
_NOT_VIKING_NOT_NON_SITE = "        f\"AND NOT {viking_subject_sql('u')} AND coalesce(u.site_type, '') NOT IN ({non_site}))\"\n"
_MUSEUM_KEPT = (
    "        f\"AND {numeric_cut_sql('u')} AND u.site_type = 'Museum' AND u.lon IS NOT NULL \"\n"
)
_MUSEUM_OUTSIDE = "        f\"AND {label_cutoff_sql('u.')} = {LABEL_CUTOFF_REST_OF_WORLD})\"\n"
SCOPE_WINDOW_PY = REPO / "scripts/remediation/identity/scope_window.py"
SCOPE_JUDGE_PY = REPO / "scripts/remediation/identity/scope_judge.py"
PLAN4 = REPO / "scripts/remediation/phase4/plan4.py"

D58_CASES: list[Case] = [
    # -- the rule
    Case(
        "d58 rule: the medieval Old World keeps 500 AD",
        LABEL_RULE,
        "LABEL_CUTOFF_MEDIEVAL_OLD_WORLD = 500\n",
        "LABEL_CUTOFF_MEDIEVAL_OLD_WORLD = 1500\n",
        "test_passes_date_cutoff",
        LABEL_TESTS,
    ),
    Case(
        "d58 rule: the rest of the world keeps 1500 AD",
        LABEL_RULE,
        "LABEL_CUTOFF_REST_OF_WORLD = 1500\n",
        "LABEL_CUTOFF_REST_OF_WORLD = 500\n",
        "test_passes_date_cutoff",
        LABEL_TESTS,
    ),
    Case(
        "d58 rule: Byzantium is Cyprus",
        LABEL_RULE,
        '            "cyprus", "northern cyprus", "akrotiri sovereign base area",\n',
        '            "akrotiri sovereign base area",\n',
        "test_the_medieval_old_world",
        LABEL_TESTS,
    ),
    Case(
        "d58 rule: Asian Russia is not Europe",
        LABEL_RULE,
        '    "russia": _ASIAN_RUSSIA,\n',
        "",
        "test_the_other_regions",
        LABEL_TESTS,
    ),
    Case(
        "d58 rule: the Canaries are not Europe",
        LABEL_RULE,
        '    "spain": _CANARY_ISLANDS,\n',
        "",
        "test_the_other_regions",
        LABEL_TESTS,
    ),
    guard(
        "d58 rule: a part of a state needs the point",
        LABEL_RULE,
        "    if key is None or lat is None or lon is None:",
        "test_the_medieval_old_world",
        LABEL_TESTS,
    ),
    Case(
        "d58 rule: a row without a country is the unplaced Old World",
        LABEL_RULE,
        '    if in_rest_of_world(country, record.get("lat"), lon):\n        return REST_OF_WORLD\n'
        "    return UNPLACED_OLD_WORLD\n",
        "    return REST_OF_WORLD\n",
        "test_a_region_that_cannot_be_told_is_none",
        LABEL_TESTS,
    ),
    Case(
        "d58 rule: an unrecognised country is the unplaced Old World",
        LABEL_RULE,
        '    if in_rest_of_world(country, record.get("lat"), lon):\n        return REST_OF_WORLD\n'
        "    return UNPLACED_OLD_WORLD\n",
        "    return REST_OF_WORLD\n",
        "test_a_country_no_list_recognises_keeps_the_old_world_s_500",
        LABEL_TESTS,
    ),
    Case(
        "d58 rule: the rest of the world is a recognised country",
        LABEL_RULE,
        "    return key in REST_OF_WORLD_COUNTRIES or _in_boxes(key, lat, lon, NON_EUROPEAN_PARTS)",
        "    return _in_boxes(key, lat, lon, NON_EUROPEAN_PARTS)",
        "test_the_other_regions",
        LABEL_TESTS,
    ),
    Case(
        "d58 rule: the lookup's European names are listed",
        LABEL_RULE,
        '            "republic of serbia", "slovenia", "spain", "kosovo",\n',
        '            "slovenia", "spain", "kosovo",\n',
        "test_the_review_s_examples_are_out",
        LABEL_TESTS,
    ),
    Case(
        "d58 rule: Islamic Europe is a question",
        LABEL_RULE,
        "    if label_open_question(record):\n        return LABEL_QUESTION\n",
        "    if False:\n        return LABEL_QUESTION\n",
        "test_a_held_site_is_a_question_not_admitted_and_not_out",
        LABEL_TESTS,
    ),
    guard(
        "d58 rule: the open question is dated 500-1500",
        LABEL_RULE,
        "    if date is None or not LABEL_CUTOFF_MEDIEVAL_OLD_WORLD < date <= LABEL_CUTOFF_REST_OF_WORLD:",
        "test_label_open_question",
        LABEL_TESTS,
    ),
    guard(
        "d58 rule: the open question is the medieval Old World's",
        LABEL_RULE,
        "    if scope_region(record) != MEDIEVAL_OLD_WORLD:",
        "test_label_open_question",
        LABEL_TESTS,
    ),
    Case(
        "d58 rule: Sicily is a box of Italy",
        LABEL_RULE,
        "    return key in ISLAMIC_EUROPE_COUNTRIES or _in_boxes(\n",
        "    return key in ISLAMIC_EUROPE_COUNTRIES or False and _in_boxes(\n",
        "test_label_open_question",
        LABEL_TESTS,
    ),
    Case(
        "d58 rule: Oceania before Europe",
        LABEL_RULE,
        '    if in_oceania(country, record.get("lat"), lon):\n        return OCEANIA',
        "    if False:\n        return OCEANIA",
        "test_the_other_regions",
        LABEL_TESTS,
    ),
    Case(
        "d58 rule: the cutoff is the label's",
        LABEL_RULE,
        "    return date <= LABEL_CUTOFFS[region]",
        "    return date <= E3_CUTOFFS.get(region, DATE_CUTOFF_REST_OF_WORLD)",
        "test_passes_date_cutoff",
        LABEL_TESTS,
    ),
    guard(
        "d58 rule: borderline is dated 500-1500",
        LABEL_RULE,
        "    if not LABEL_CUTOFF_MEDIEVAL_OLD_WORLD < date <= LABEL_CUTOFF_REST_OF_WORLD:",
        "test_label_borderline",
        LABEL_TESTS,
    ),
    guard(
        "d58 rule: borderline needs a point and a date",
        LABEL_RULE,
        '    if record.get("lon") is None or date is None:',
        "test_label_borderline",
        LABEL_TESTS,
    ),
    # -- the SQL
    Case(
        "d58 sql: the medieval and the unplaced Old World keep 500",
        LANE,
        '        f"ELSE {LABEL_CUTOFFS[MEDIEVAL_OLD_WORLD]} END)"',
        '        f"ELSE {LABEL_CUTOFFS[REST_OF_WORLD]} END)"',
        "test_outside_label_window_is_passes_date_cutoff_negated",
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 sql: the rest of the world is in the CASE",
        LANE,
        '        f"WHEN {in_rest_of_world_sql(p)} THEN {LABEL_CUTOFFS[REST_OF_WORLD]} "\n',
        "",
        "test_outside_label_window_is_passes_date_cutoff_negated",
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 sql: the rest of the world takes a state's parts in",
        LANE,
        '        f"OR coalesce(({_boxes_sql(prefix, NON_EUROPEAN_PARTS)}), false))"',
        '        "OR false)"',
        "test_in_rest_of_world_sql_is_the_python_rule",
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 sql: the open question keeps to the Old World",
        LANE,
        '        f"AND NOT ({p}lon BETWEEN {AMERICAS_LON_MIN} AND {AMERICAS_LON_MAX}) "\n',
        "",
        "test_label_open_question_sql_is_label_open_question",
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 sql: the open question's Sicily box",
        LANE,
        '        f"OR coalesce(({_boxes_sql(p, ISLAMIC_EUROPE_PARTS)}), false)))"',
        '        "OR false))"',
        "test_label_open_question_sql_is_label_open_question",
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 sql: the boxes take a state's parts out",
        LANE,
        '        f"AND NOT coalesce(({_boxes_sql(prefix, NON_EUROPEAN_PARTS)}), false))"',
        '        "AND true)"',
        "test_in_medieval_old_world_sql_is_the_python_rule",
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 sql: borderline lies past 500",
        LANE,
        '        f"({p}lon IS NOT NULL AND {date} > {LABEL_CUTOFF_MEDIEVAL_OLD_WORLD} "\n'
        '        f"AND {date} <= {LABEL_CUTOFF_REST_OF_WORLD} AND {country_key_sql(p)} IN ({listed}))"',
        '        f"({p}lon IS NOT NULL AND {date} > -100000 "\n'
        '        f"AND {date} <= {LABEL_CUTOFF_REST_OF_WORLD} AND {country_key_sql(p)} IN ({listed}))"',
        "test_label_borderline_sql_is_label_borderline",
        UNRETIRE_TESTS,
    ),
    # -- the lane and its invariant
    Case(
        "d58 lane: an un-retirement stays inside the window",
        IDENTITY_LANES,
        _DATE_KEPT,
        "        f\"AND NOT {label_borderline_sql('u.')} \"\n",
        UNRETIRE_DATE_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 lane: a borderline un-retirement is refused",
        IDENTITY_LANES,
        _DATE_KEPT,
        "        f\"AND NOT {outside_label_window('u.')} \"\n",
        UNRETIRE_DATE_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 lane: a museum un-retirement needs a museum",
        IDENTITY_LANES,
        _MUSEUM_KEPT,
        "        f\"AND {numeric_cut_sql('u')} AND u.lon IS NOT NULL \"\n",
        UNRETIRE_MUSEUM_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 lane: a museum un-retirement has the 1500 cutoff",
        IDENTITY_LANES,
        _MUSEUM_OUTSIDE,
        '        "AND true)"\n',
        UNRETIRE_MUSEUM_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 lane: a D50 site needs its dispute text",
        IDENTITY_LANES,
        "        f\"AND {dispute_enriched_sql('u')} AND {card_cleared_sql('u')})\"\n",
        "        f\"AND {card_cleared_sql('u')})\"\n",
        UNRETIRE_D50_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 lane: a D58 reason on a D50 site is refused",
        IDENTITY_LANES,
        "        f\"(u.scope_reason LIKE {sql_literal(D58_REASON_PREFIX + '%')} AND NOT {d50} \"\n",
        "        f\"(u.scope_reason LIKE {sql_literal(D58_REASON_PREFIX + '%')} \"\n",
        UNRETIRE_D50_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 sql: the dispute text is the current description",
        IDENTITY_LANES,
        '        f"AND l.new_value = {a}.description "\n',
        "",
        UNRETIRE_D50_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 sql: an enrichment's evidence",
        IDENTITY_LANES,
        "        f\"AND l.evidence->>'decision' = {sql_literal(wc4.EVIDENCE_DECISION_ENRICH)} \"\n",
        "",
        UNRETIRE_D50_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 sql: the brief is there",
        IDENTITY_LANES,
        "        f\"AND l.evidence->{sql_literal(wc4.ENRICH_EVIDENCE_KEY)}->>'dispute' IS NOT NULL \"\n",
        "",
        UNRETIRE_D50_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 sql: position B was kept",
        IDENTITY_LANES,
        '        f"AND {kept(wc4.DISPUTE_B)})"\n',
        '        ")"\n',
        UNRETIRE_D50_KEPT_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 sql: position A was kept",
        IDENTITY_LANES,
        '        f"AND {kept(wc4.DISPUTE_A)} "\n',
        "",
        UNRETIRE_D50_KEPT_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 sql: a position written and dropped is not kept",
        IDENTITY_LANES,
        "                f\"AND {record}->'sentences'->{index}->>'verdict' = {keep})\"\n",
        '                ")"\n',
        UNRETIRE_D50_KEPT_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 sql: the record is the one of the run that wrote the text",
        IDENTITY_LANES,
        "        f\"AND l.evidence->>'run' = {record}->>'run' \"\n",
        "",
        UNRETIRE_D50_KEPT_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 sql: every sentence an enrichment appends is read",
        IDENTITY_LANES,
        "                for index in range(enrich.MAX_APPENDED)\n",
        "                for index in range(2)\n",
        UNRETIRE_D50_KEPT_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 lane: the invariant is the violation SQL",
        IDENTITY_LANES,
        "                predicate=as_delivered(wave, unretire_violation_sql(d57=d57)),\n",
        '                predicate="1 = 0",\n',
        "test_the_one_transition_is_a_guarded_un_retirement_and_its_rollback_retires",
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 lane: the premise holds the description",
        IDENTITY_LANES,
        "    + \", md5(coalesce(u.description, '')), md5(coalesce((SELECT cs.card_description FROM \"\n"
        "    \"card_stats cs WHERE cs.site_id = u.id), '')))\"\n",
        '    + ")"\n',
        "test_its_identity_cells_and_premise",
        UNRETIRE_TESTS,
    ),
    Case(
        "d170 lane: an earlier wave keeps its country list",
        IDENTITY_LANES,
        "    return text if wave >= GOLAN_NAME_SINCE else text.replace(\"'syria (golan heights)', \", \"\")\n",
        "    return text\n",
        "test_the_delivered_wave_keeps_the_text_it_was_applied_with",
        UNRETIRE_TESTS,
    ),
    Case(
        "d170 lane: a wave from D170 on knows the Golan's name",
        IDENTITY_LANES,
        "    return text if wave >= GOLAN_NAME_SINCE else text.replace(\"'syria (golan heights)', \", \"\")\n",
        "    return text.replace(\"'syria (golan heights)', \", \"\")\n",
        "test_only_a_wave_since_d170_knows_the_golan_name",
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 lane: the scope window reads back the label window",
        IDENTITY_LANES,
        "        post_commit_residual=_undecided_as_delivered(wave),\n"
        "        rehearsal_residual=_undecided_as_delivered(wave),\n"
        "        premise_sql=SCOPE_REVIEW_PREMISE_SQL,\n",
        '        post_commit_residual=Residual("x", "false"),\n'
        "        rehearsal_residual=_undecided_as_delivered(wave),\n"
        "        premise_sql=SCOPE_REVIEW_PREMISE_SQL,\n",
        "test_the_readback_counts_the_window_the_dates_and_the_statuses",
        "tests/remediation/test_identity_b_lanes.py",
    ),
    # -- the planner
    guard(
        "d58 plan: a borderline site is skipped",
        UNRETIRE,
        "    if label_borderline(site):",
        UNRETIRE_STAYS,
        UNRETIRE_TESTS,
    ),
    guard(
        "d58 plan: outside the label window stays",
        UNRETIRE,
        "    if not passes_date_cutoff(site):",
        UNRETIRE_STAYS,
        UNRETIRE_TESTS,
    ),
    guard(
        "d58 plan: a Viking subject stays out",
        UNRETIRE,
        "    if vikings:",
        UNRETIRE_STAYS,
        UNRETIRE_TESTS,
    ),
    guard(
        "d58 plan: the region must be told",
        UNRETIRE,
        "    if region is None or window_date(site) is None:",
        UNRETIRE_STAYS,
        UNRETIRE_TESTS,
    ),
    guard(
        "d58 plan: the retirement must be journalled",
        UNRETIRE,
        "        if entry is None:",
        UNRETIRE_JOURNAL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 plan: the latest scope row decides",
        UNRETIRE,
        '    last = max(rows, key=lambda entry: int(entry["id"]))',
        '    last = min(rows, key=lambda entry: int(entry["id"]))',
        UNRETIRE_JOURNAL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 plan: only a retirement row counts",
        UNRETIRE,
        '    return last if last["new_value"] == RETIRED else None',
        "    return last",
        UNRETIRE_JOURNAL,
        UNRETIRE_TESTS,
    ),
    guard(
        "d58 plan: no decision names another retirement",
        UNRETIRE,
        "        if not d50 and not reason_now.startswith(CLASS_PREFIXES):",
        "test_a_retirement_no_decision_names_is_left_alone_and_not_listed",
        UNRETIRE_TESTS,
    ),
    guard(
        "d58 plan: a museum must be pinned",
        UNRETIRE,
        "    if exhibits is None:",
        UNRETIRE_MUSEUM,
        UNRETIRE_TESTS,
    ),
    guard(
        "d58 plan: the museum's reason names its exhibits",
        UNRETIRE,
        '    if exhibits not in str(site["scope_reason"]):',
        UNRETIRE_MUSEUM,
        UNRETIRE_TESTS,
    ),
    guard(
        "d58 plan: a museum is a Museum",
        UNRETIRE,
        '    if site["site_type"] != "Museum":',
        UNRETIRE_MUSEUM,
        UNRETIRE_TESTS,
    ),
    guard(
        "d58 plan: a European museum stays",
        UNRETIRE,
        "    if region in (MEDIEVAL_OLD_WORLD, UNPLACED_OLD_WORLD):",
        UNRETIRE_MUSEUM,
        UNRETIRE_TESTS,
    ),
    guard(
        "d50 plan: a D50 site needs the review's retirement",
        UNRETIRE,
        '    if not str(site["scope_reason"] or "").startswith(NOT_A_SITE_PREFIX):',
        "test_a_d50_site_retired_for_another_reason_is_not_its_lane_s",
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 plan: no dispute text, no un-retire",
        UNRETIRE,
        '    if problems:\n        return _skip(\n            site,\n            "d50-no-dispute-text",',
        '    if False:\n        return _skip(\n            site,\n            "d50-no-dispute-text",',
        UNRETIRE_D50_WAITS,
        UNRETIRE_TESTS,
    ),
    guard(
        "d50 plan: the row is an enrichment",
        UNRETIRE,
        '    if row["decision"] != wc4.EVIDENCE_DECISION_ENRICH:',
        UNRETIRE_D50_WAITS,
        UNRETIRE_TESTS,
    ),
    guard(
        "d50 plan: a brief is there",
        UNRETIRE,
        "    if brief is None:",
        UNRETIRE_D50_WAITS,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 plan: the brief is well-formed",
        UNRETIRE,
        "    problems = list(E.dispute_record_problems(brief))",
        "    problems = []",
        UNRETIRE_D50_WAITS,
        UNRETIRE_TESTS,
    ),
    guard(
        "d50 plan: the brief is this site's",
        UNRETIRE,
        '    if not problems and brief["site_id"] != site_id:',
        UNRETIRE_D50_WAITS,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 plan: both positions were kept",
        UNRETIRE,
        "    for needed in (wc4.DISPUTE_A, wc4.DISPUTE_B):",
        "    for needed in ():",
        UNRETIRE_D50_WAITS,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 plan: a position written and dropped is not kept",
        UNRETIRE,
        '        if sentence["verdict"] == wc4.Verdict.KEEP.value\n',
        "        if True\n",
        UNRETIRE_D50_KEPT,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 plan: the record is the one of the run that wrote the text",
        UNRETIRE,
        '    if record is None or record["run"] != row["run"]:',
        "    if record is None:",
        UNRETIRE_D50_WAITS,
        UNRETIRE_TESTS,
    ),
    guard(
        "d50 plan: a site without an enrichment record waits",
        UNRETIRE,
        '    if record is None or record["run"] != row["run"]:',
        UNRETIRE_D50_WAITS,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 export: the run is the one the evidence names, not the stamp",
        UNRETIRE,
        "    f\"l.evidence->>'run' AS run, u.raw_data->",
        '    f"l.run_stamp AS run, u.raw_data->',
        UNRETIRE_D50_EXPORT,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 export: the record is the enrichment's, not the check's",
        UNRETIRE,
        "u.raw_data->{sql_literal(wc4.ENRICH_KEY)} AS record ",
        "u.raw_data->{sql_literal(wc4.CHECK_KEY)} AS record ",
        UNRETIRE_D50_EXPORT,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 export: only the row that wrote the description as it stands",
        UNRETIRE,
        '    f"AND l.new_value = u.description AND CAST(u.id AS text) IN ({_D50_IDS}) ORDER BY l.id"',
        '    f"AND CAST(u.id AS text) IN ({_D50_IDS}) ORDER BY l.id"',
        UNRETIRE_D50_EXPORT,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 export: only the D50 sites",
        UNRETIRE,
        '    f"AND l.new_value = u.description AND CAST(u.id AS text) IN ({_D50_IDS}) ORDER BY l.id"',
        '    "AND l.new_value = u.description ORDER BY l.id"',
        UNRETIRE_D50_EXPORT,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 plan: the latest description row decides",
        UNRETIRE,
        '    row = max(mine, key=lambda r: int(r["id"]))',
        '    row = min(mine, key=lambda r: int(r["id"]))',
        "test_a_d50_site_with_its_dispute_text_comes_back_disputed",
        UNRETIRE_TESTS,
    ),
    guard(
        "d58 plan: a shown site stops the plan",
        UNRETIRE,
        '        if site["scope_status"] != RETIRED:',
        "test_a_shown_site_in_the_export_stops_the_plan",
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 plan: a wave is at most 100 sites",
        UNRETIRE,
        "    chosen = set(sorted({c.site_id for c in plan.changes})[:MAX_SITES])",
        "    chosen = set(sorted({c.site_id for c in plan.changes}))",
        "test_a_wave_is_its_first_hundred_sites",
        UNRETIRE_TESTS,
    ),
    guard(
        "d58 plan: one export plans one wave",
        UNRETIRE,
        '        if json.loads(earlier.read_text(encoding="utf-8"))["export_sha256"] == export.sha256:',
        UNRETIRE_WAVES,
        UNRETIRE_TESTS,
    ),
    guard(
        "d58 plan: a delivered wave is never replaced",
        UNRETIRE,
        '    if (target / "PLAN.jsonl").exists():',
        UNRETIRE_WAVES,
        UNRETIRE_TESTS,
    ),
    guard(
        "d58 plan: a wave writes something",
        UNRETIRE,
        "    if not plan.changes:",
        "test_a_wave_with_nothing_to_write_is_refused_and_says_why",
        UNRETIRE_TESTS,
    ),
    # -- the review of 2026-10-24 (D58 at every door, D50 kept, the numeric cut)
    Case(
        "d58 rule: Anatolia is borderline",
        LABEL_RULE,
        '        "greenland", "türkiye", "turkiye", "turkey",\n',
        '        "greenland",\n',
        "test_label_borderline",
        LABEL_TESTS,
    ),
    guard(
        "d58 rule: label_scope puts a Viking subject out",
        LABEL_RULE,
        "    if viking_subjects(qids):",
        "test_l_anse_aux_meadows_is_out_by_its_subject",
        LABEL_TESTS,
    ),
    guard(
        "d58 rule: label_scope applies the window",
        LABEL_RULE,
        "    if not passes_date_cutoff(record):",
        "test_label_scope",
        LABEL_TESTS,
    ),
    guard(
        "d58 rule: label_scope holds a borderline record",
        LABEL_RULE,
        "    if label_borderline(record):",
        "test_label_scope",
        LABEL_TESTS,
    ),
    Case(
        "d58 loader: only in_scope is loaded",
        LOADER_SCOPE,
        "                if scope != LABEL_IN_SCOPE:",
        "                if scope not in (LABEL_IN_SCOPE, LABEL_QUESTION):",
        LOADER_SCOPE_TEST,
        LOADER_SCOPE_TESTS,
    ),
    Case(
        "d58 loader: the record's items are asked",
        LOADER_SCOPE,
        "                scope = label_scope(record, record_qids(record))",
        "                scope = label_scope(record)",
        LOADER_SCOPE_TEST,
        LOADER_SCOPE_TESTS,
    ),
    guard(
        "d58 lyra: a borderline record waits for the founder",
        SITE_IDENTIFIER,
        "    if scope == LABEL_QUESTION:",
        "test_a_crusader_castle_s_date_in_syria_waits_for_the_founder",
        PROMOTE_TESTS,
    ),
    Case(
        "d58 lyra: the contribution's item is asked",
        SITE_IDENTIFIER,
        "    scope = label_scope(record, (contribution.wikidata_id,))",
        "    scope = label_scope(record)",
        "test_l_anse_aux_meadows_is_never_promoted",
        PROMOTE_TESTS,
    ),
    Case(
        "d58 prospector: the resolved item is asked",
        PROSPECTOR / "resolve.py",
        "        (res.qid,),\n",
        "        (),\n",
        "test_l_anse_aux_meadows_is_out_of_scope_by_its_item",
        PROSPECTOR_TESTS,
    ),
    Case(
        "d58 prospector: the radar's item is asked",
        PROSPECTOR / "extract_radar.py",
        "                (unit.wikidata_id,),\n",
        "                (),\n",
        "test_a_viking_item_is_out_of_scope_wherever_it_lies",
        "tests/pipeline/test_prospector_increment2.py",
    ),
    Case(
        "d58 prospector: a borderline verdict is filed as it is",
        PROSPECTOR / "propose.py",
        '        "scope_verdict": LABEL_IN_SCOPE if res is None else res.scope,',
        '        "scope_verdict": LABEL_IN_SCOPE if res is None or res.scope != LABEL_OUT_OF_SCOPE '
        "else res.scope,",
        "test_a_borderline_record_is_filed_for_the_founder_s_label_question",
        PROSPECTOR_TESTS,
    ),
    Case(
        "d58 prospector: only out_of_scope is the status",
        PROSPECTOR / "propose.py",
        '    if res is not None and res.verdict == "resolved" and res.scope == LABEL_OUT_OF_SCOPE:',
        '    if res is not None and res.verdict == "resolved" and res.scope != LABEL_IN_SCOPE:',
        "test_a_borderline_record_is_filed_for_the_founder_s_label_question",
        PROSPECTOR_TESTS,
    ),
    guard(
        "d58 api: a Viking subject is never approved",
        REPO / "api/routes/proposals.py",
        "    if vikings:",
        "test_a_viking_subject_is_refused_before_anything_is_written",
        PROSPECTOR_TESTS,
    ),
    # -- D50 kept by the lanes that retire
    Case(
        "d50 scope: a shown D50 site is no candidate",
        SCOPE_REVIEW,
        '        if site["scope_status"] == RETIRED or str(site["id"]) in D50_DISPUTED_SITES:\n',
        '        if site["scope_status"] == RETIRED:\n',
        "test_a_shown_d50_site_is_no_candidate",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "d50 scope: a shown D50 site is never asked again",
        SCOPE_REVIEW,
        '        if site["scope_status"] == RETIRED or sid in D50_DISPUTED_SITES:\n',
        '        if site["scope_status"] == RETIRED:\n',
        "test_a_shown_d50_site_is_never_asked_again",
        SCOPE_REVIEW_TESTS,
    ),
    guard(
        "d50 scope: an old answer retires no D50 site",
        SCOPE_REVIEW,
        "        if sid in D50_DISPUTED_SITES:",
        "test_its_old_counted_answer_retires_nothing",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "d50 lane: the scope review keeps D50 sites",
        LANE,
        "        site_invariants=(D50_NOT_RETIRED,),\n",
        "",
        "test_the_lane_s_invariant_refuses_retiring_one",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "d50 lane: a retired D50 site breaks the invariant",
        LANE,
        "        f\"(u.scope_status = 'retired' AND {d50_site_sql('u')}) \"\n",
        '        "(1 = 0) "\n',
        "test_the_lane_s_invariant_refuses_retiring_one",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "d50 lane: a D50 reason breaks the invariant",
        LANE,
        "        f\"OR u.scope_reason LIKE {sql_literal(D50_REASON_PREFIX + '%')}\"\n",
        '        "OR 1 = 0"\n',
        "test_the_lane_s_invariant_refuses_retiring_one",
        SCOPE_REVIEW_TESTS,
    ),
    Case(
        "d50 lane: the scope window keeps D50 sites",
        IDENTITY_LANES,
        "        site_invariants=(D50_NOT_RETIRED,),\n",
        "",
        "test_the_lane_refuses_retiring_a_d50_site",
        "tests/remediation/test_identity_b_scope.py",
    ),
    guard(
        "d50 window: a D50 site is never decided",
        REPO / "scripts/remediation/identity/scope_judge.py",
        "        if sid in D50_DISPUTED_SITES:",
        "test_a_d50_site_is_never_decided_here",
        "tests/remediation/test_identity_b_scope.py",
    ),
    Case(
        "d50 window: a D50 site is never asked",
        REPO / "scripts/remediation/identity/scope_window.py",
        '        if not found or row["id"] in D50_DISPUTED_SITES:',
        "        if not found:",
        "test_a_d50_site_is_never_in_the_population",
        "tests/remediation/test_identity_scope_parents.py",
    ),
    # -- the un-retire's invariant: the numeric cut, a placed and dated site, no Viking, no non-site
    Case(
        "d58 lane: an un-retirement rests on the numeric cut",
        IDENTITY_LANES,
        "        f\"AND {numeric_cut_sql('u')} AND u.lon IS NOT NULL \"\n",
        '        "AND u.lon IS NOT NULL "\n',
        "test_a_label_un_retirement_rests_on_the_numeric_cut_s_retirement",
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 lane: an un-retirement has a point",
        IDENTITY_LANES,
        "        f\"AND {numeric_cut_sql('u')} AND u.lon IS NOT NULL \"\n",
        "        f\"AND {numeric_cut_sql('u')} \"\n",
        UNRETIRE_PLACED_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 lane: an un-retirement has a date",
        IDENTITY_LANES,
        "        f\"AND {_window_date_sql('u.')} IS NOT NULL \"\n",
        "",
        UNRETIRE_PLACED_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 lane: an un-retirement is no Viking subject",
        IDENTITY_LANES,
        _NOT_VIKING_NOT_NON_SITE,
        "        f\"AND coalesce(u.site_type, '') NOT IN ({non_site}))\"\n",
        UNRETIRE_PLACED_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 lane: an un-retirement is no non-site type",
        IDENTITY_LANES,
        _NOT_VIKING_NOT_NON_SITE,
        "        f\"AND NOT {viking_subject_sql('u')})\"\n",
        UNRETIRE_PLACED_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 lane: a museum un-retirement rests on the numeric cut",
        IDENTITY_LANES,
        _MUSEUM_KEPT,
        "        f\"AND u.site_type = 'Museum' AND u.lon IS NOT NULL \"\n",
        UNRETIRE_MUSEUM_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 lane: a museum un-retirement has a point",
        IDENTITY_LANES,
        _MUSEUM_KEPT,
        "        f\"AND {numeric_cut_sql('u')} AND u.site_type = 'Museum' \"\n",
        UNRETIRE_MUSEUM_SQL,
        UNRETIRE_TESTS,
    ),
    # -- the review of 2026-10-24, second round: Islamic Europe, the numeric cut's other retirements
    Case(
        "d58 plan: Islamic Europe stays retired",
        UNRETIRE,
        "    if label_open_question(site):\n",
        "    if False:\n",
        UNRETIRE_STAYS,
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 plan: the numeric cut's other retirements are listed",
        UNRETIRE,
        '            if entry is not None and entry["run_stamp"] in NUMERIC_CUT_STAMPS:\n',
        "            if False:\n",
        "test_the_numeric_cut_s_other_retirements_are_listed",
        UNRETIRE_TESTS,
    ),
    # -- X13 (2026-10-24, O15): Islamic and Byzantine Europe is medieval Europe in the D20 lane; the
    #    two holds of the review above are gone, and a mutant that puts one back is noticed
    Case(
        "x13 window: Islamic Europe is asked like any site past the window",
        SCOPE_WINDOW_PY,
        '        if not found or row["id"] in D50_DISPUTED_SITES:\n',
        '        if not found or row["id"] in D50_DISPUTED_SITES or row["label_open_question"]:\n',
        "test_a_site_of_islamic_europe_is_asked_like_any_site_past_the_window",
        "tests/remediation/test_identity_scope_parents.py",
    ),
    Case(
        "x13 window: the region retires an Islamic Europe site",
        SCOPE_JUDGE_PY,
        "        if sid in D50_DISPUTED_SITES:\n",
        '        if sid in D50_DISPUTED_SITES or now["country"] in ("Spain", "Portugal"):\n',
        "test_a_site_of_islamic_or_byzantine_europe_is_retired_like_any_european_site",
        "tests/remediation/test_identity_b_scope.py",
    ),
    Case(
        "d58 phase4: scope-pending is what the label rule does not admit",
        PLAN4,
        '    return undated or label_scope(dict(row), (row["wikidata_qid"],)) != LABEL_IN_SCOPE',
        '    return undated or label_scope(dict(row), (row["wikidata_qid"],)) == "out_of_scope"',
        "test_scope_pending_is_whatever_the_label_rule_does_not_admit",
        "tests/remediation/test_phase4_plan.py",
    ),
    Case(
        "d50 lane: a D50 site's card is cleared or judged against its text",
        IDENTITY_LANES,
        "        f\"AND {dispute_enriched_sql('u')} AND {card_cleared_sql('u')})\"\n",
        "        f\"AND {dispute_enriched_sql('u')})\"\n",
        UNRETIRE_CARD_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 sql: a card nobody judged does not clear",
        IDENTITY_LANES,
        '    return f"({no_card} OR {card_judged_sql(alias)})"',
        '    return f"({no_card} OR true)"',
        UNRETIRE_CARD_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 sql: no card clears",
        IDENTITY_LANES,
        '    return f"({no_card} OR {card_judged_sql(alias)})"',
        '    return f"({card_judged_sql(alias)})"',
        UNRETIRE_CARD_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 sql: the provenance hashes the card the site holds",
        IDENTITY_LANES,
        "        \"AND encode(sha256(convert_to(cs.card_description, 'UTF8')), 'hex') = \"\n"
        "        f\"{provenance}->>'text_sha256' \"\n",
        "",
        UNRETIRE_CARD_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 sql: the provenance hashes the description the site holds",
        IDENTITY_LANES,
        "        f\"AND encode(sha256(convert_to(coalesce({a}.description, ''), 'UTF8')), 'hex') = \"\n"
        "        f\"{provenance}->>'desc_sha256')\"\n",
        '        ")"\n',
        UNRETIRE_CARD_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 lane: the premise holds the card",
        IDENTITY_LANES,
        "    + \", md5(coalesce(u.description, '')), md5(coalesce((SELECT cs.card_description FROM \"\n"
        "    \"card_stats cs WHERE cs.site_id = u.id), '')))\"\n",
        "    + \", md5(coalesce(u.description, '')))\"\n",
        "test_its_identity_cells_and_premise",
        UNRETIRE_TESTS,
    ),
    # -- the un-retire's planner
    Case(
        "d58 plan: only the numeric cut is taken back",
        UNRETIRE,
        '        elif entry["run_stamp"] not in NUMERIC_CUT_STAMPS:',
        "        elif False:",
        "test_only_the_numeric_cut_s_retirement_is_taken_back",
        UNRETIRE_TESTS,
    ),
    guard(
        "d58 plan: a non-site type asks its question first",
        UNRETIRE,
        '    if site["site_type"] in NON_SITE_TYPES:',
        UNRETIRE_STAYS,
        UNRETIRE_TESTS,
    ),
    guard(
        "d58 plan: a reason without a year stays",
        UNRETIRE,
        "    if year is None:",
        UNRETIRE_STAYS,
        UNRETIRE_TESTS,
    ),
    guard(
        "d58 plan: the year the retirement named is in the window",
        UNRETIRE,
        '    if not passes_date_cutoff({**site, "period_start": year, "period_end": None}):',
        UNRETIRE_STAYS,
        UNRETIRE_TESTS,
    ),
    Case(
        "d58 plan: a negative year is a year",
        UNRETIRE,
        '_RETIRED_YEAR = re.compile(r"^E3: period_start (-?\\d+) ")',
        '_RETIRED_YEAR = re.compile(r"^E3: period_start (\\d+) ")',
        "test_the_year_the_retirement_named_is_read_from_its_reason",
        UNRETIRE_TESTS,
    ),
    guard(
        "d58 plan: a museum must be placed",
        UNRETIRE,
        "    if region is None:",
        UNRETIRE_MUSEUM,
        UNRETIRE_TESTS,
    ),
    guard(
        "d50 plan: the card must be cleared",
        UNRETIRE,
        "    if card is not None:",
        UNRETIRE_D50_CARD,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 plan: no card clears",
        UNRETIRE,
        '    if not site["has_card"] or site["card_judged"]:',
        '    if site["card_judged"]:',
        UNRETIRE_D50_CARD,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 plan: a card nobody judged does not clear",
        UNRETIRE,
        '    if not site["has_card"] or site["card_judged"]:',
        '    if not site["has_card"] or site["has_card"]:',
        UNRETIRE_D50_CARD,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 plan: a card judged against the text clears",
        UNRETIRE,
        '    if not site["has_card"] or site["card_judged"]:',
        '    if not site["has_card"]:',
        UNRETIRE_D50_CARD,
        UNRETIRE_TESTS,
    ),
    Case(
        "d50 plan: the export reads the invariant's own card test",
        UNRETIRE,
        "    f\"{card_judged_sql('u')} AS card_judged, \"\n",
        '    "true AS card_judged, "\n',
        UNRETIRE_EXPORT,
        UNRETIRE_TESTS,
    ),
]
CASES += D58_CASES


# ------------------------------------------------------------------ Phase 8 (D25, 2026-10-24)
#: The site_type vocabulary merge (`site_type_merge.py`) and the five dead card_stats columns
#: (`card_stats_ext.py`). Run the family with `mutation_sweep.py d25-`.
MERGE = MECHANICAL / "site_type_merge.py"
MERGE_TESTS = "tests/remediation/test_mechanical_site_type_merge.py"
EXT = MECHANICAL / "card_stats_ext.py"
EXT_TESTS = "tests/remediation/test_mechanical_card_stats_ext.py"

D25_CASES: list[Case] = [
    *(
        guard(f"d25-merge: {label}", MERGE, needle, test, MERGE_TESTS)
        for label, needle, test in (
            ("the map holds its keys", "    if set(data) != MAP_KEYS:",
             "test_the_map_holds_its_four_keys_and_merges_something"),
            ("an entry names target and why",
             '        if set(entry) != {"target", "why"} or not str(entry["why"]).strip():',
             "test_an_entry_names_its_target_and_why"),
            ("an alias is canonical", "        if alias not in CANONICAL_TYPES:",
             "test_an_alias_must_be_a_canonical_type"),
            ("a target is a canonical fixed point",
             "        if target not in CANONICAL_TYPES or normalize_site_type(target) != target:",
             "test_a_target_must_be_a_canonical_fixed_point"),
            ("a target is no alias", '        if target == alias or target in data["aliases"]:',
             "test_a_target_is_never_an_alias_itself"),
            ("a merge stays in its group", "        if groups[alias] != groups[target]:",
             "test_a_merge_never_crosses_a_category_group"),
            ("the map merges something", "    if not merges:",
             "test_the_map_holds_its_four_keys_and_merges_something"),
            ("merged or kept, never both", "    if both:",
             "test_a_value_is_merged_or_kept_never_both"),
            ("the map is the pinned one", "    if digest != pin:",
             "test_an_edited_map_is_refused_until_its_pin_moves"),
            ("a gone site is refused", "    if site is None:", "test_a_site_that_is_gone_is_refused"),
            ("curated rows only", "    if site.source_id != CURATED_SOURCE:",
             "test_a_row_of_another_source_is_refused"),
            ("only an alias is written", "    if merge is None:",
             "test_a_row_that_no_longer_holds_an_alias_is_listed"),
            ("the journal ends at the live value", "    if broken is not None:",
             "test_a_journal_that_does_not_end_at_the_live_value_is_refused"),
            ("a step holds at most 100 sites", "    if len(sites) > MAX_SITES:",
             "test_a_step_holds_at_most_a_hundred_sites"),
            ("an undecided map plans no wave",
             '    if merge_map.decision is None:\n        raise PlanError(\n            "the map is a proposal',
             "test_an_undecided_map_plans_no_wave"),
            ("an undecided map moves no table",
             '    if merge_map.decision is None:\n        raise PlanError(\n            "the map is undecided',
             "test_an_undecided_map_moves_no_table"),
            ("the table waits for the last wave", '    if rows["site"]:',
             "test_the_table_waits_for_the_last_merge_wave"),
            ("a table is merged once", "    if not changed:",
             "test_a_merged_table_is_not_merged_twice"),
            ("a merged type is listed once", "            if merged not in types:",
             "test_the_merged_table_offers_no_alias_and_keeps_the_rest"),
            ("a wave is planned once", "    if (target / WAVE_FILE).exists():",
             "test_a_wave_is_planned_once_and_an_edited_one_is_refused"),
            ("an edited wave is refused",
             '    if sha256_file(path) != (target / WAVE_PIN_FILE).read_text(encoding="utf-8").strip():',
             "test_a_wave_is_planned_once_and_an_edited_one_is_refused"),
            ("a step is over its wave's map", '    if record["map_sha256"] != merge_map.sha256:',
             "test_a_step_is_never_planned_over_another_map"),
            ("a step lies in its wave", '    if not 1 <= step <= len(record["steps"]):',
             "test_a_step_waits_for_the_one_before_it"),
            ("a step waits for the one before",
             "    if step > 1 and not (_step_dir(wave, step - 1, root) / ACCEPTED_FILE).exists():",
             "test_a_step_waits_for_the_one_before_it"),
            ("a step is planned once", "    if out.exists():",
             "test_a_step_is_planned_from_a_fresh_read_and_writes_its_files"),
            ("acceptance: a rollback row deviates", "    if undone:",
             "test_the_acceptance_names_what_production_lacks"),
            ("acceptance: one journal row per planned row",
             '    if len(by_site) != len(written) or set(by_site) != {r["site_id"] for r in rows}:',
             "test_the_acceptance_names_what_production_lacks"),
            ("acceptance: the row holds the value",
             '        if site is None or site.site_type != row["new_value"]:',
             "test_the_acceptance_reads_production_back_and_records_it_once"),
        )
    ),
    Case(
        "d25-merge: a decision names by, at and check",
        MERGE,
        "    if decision is not None and (",
        "    if False and (",
        "test_a_decision_names_who_when_and_the_check",
        MERGE_TESTS,
    ),
    Case(
        "d25-merge: acceptance: the journal row is the plan's",
        MERGE,
        '        if entry is None or (entry["old_value"], entry["new_value"]) != (',
        "        if entry is None or False and (",
        "test_the_acceptance_names_what_production_lacks",
        MERGE_TESTS,
    ),
    Case(
        "d25-merge: the lane owns the map's targets",
        MERGE,
        "        allowed_new_values=merge_map.targets,",
        "        allowed_new_values=tuple(CANONICAL_TYPES),",
        "test_the_lane_owns_the_map_s_targets_only",
        MERGE_TESTS,
    ),
    *(
        guard(f"d25-ext: {label}", EXT, needle, test, EXT_TESTS)
        for label, needle, test in (
            ("an image needs a P18", "    if not files:",
             "test_the_best_rank_is_preferred_else_normal_and_never_deprecated"),
            ("a designation is never guessed", "    if unlabelled:",
             "test_a_designation_without_an_english_label_is_never_guessed"),
            ("an inception is a year",
             '        if match is None or int(value.get("precision") or 0) < YEAR_PRECISION:',
             "test_an_inception_coarser_than_a_year_states_none"),
            ("two inception years conflict", "    if len(set(years)) > 1:",
             "test_two_inception_years_are_a_conflict"),
            ("a modern inception is no start", "    if year >= C.MODERN:",
             "test_a_modern_inception_is_the_park_not_the_site"),
            ("a P571 the period wave refused is no start",
             '    if (str(entity.get("id")), year) in refused:',
             "test_a_year_the_period_wave_refused_is_no_start"),
            ("a site without a longitude has no window", "    if region is None:",
             "test_a_site_without_a_longitude_has_no_window"),
            ("a year past the E3 window is no start", "    if year > E3_CUTOFFS[region]:",
             "test_a_medieval_charter_of_a_roman_city_is_no_start"),
            ("a site without a period states no year", "    if dated is None:",
             "test_a_site_without_a_period_states_no_year"),
            ("a year after the period's band is no start", "    if year >= band_end(dated):",
             "test_a_year_after_the_band_of_the_stored_period_is_a_later_phase"),
            ("only a refused P571 is a refused date",
             '        if r["property"] == P_INCEPTION and r["usable_as_period"] is False:',
             "test_the_refused_dates_are_the_period_wave_s_refused_p571s"),
            ("the refused dates are the wave's",
             '    if not refused_path.exists() or sha256_file(refused_path) != record["refused_sha256"]:',
             "test_a_refused_dates_file_that_moved_refuses_the_step"),
            ("a retired card is not filled", "    if site.scope_status == RETIRED:",
             "test_a_site_whose_card_is_not_this_lane_s_is_listed"),
            ("a card row must exist", "    if not site.has_card:",
             "test_a_site_whose_card_is_not_this_lane_s_is_listed"),
            ("curated cards only", "    if site.source_id != CURATED_SOURCE:",
             "test_a_site_whose_card_is_not_this_lane_s_is_listed"),
            ("a value fits its column",
             "        if cell.max_chars is not None and len(found.value) > cell.max_chars:",
             "test_a_value_longer_than_its_column_is_refused"),
            ("a filled cell is never overwritten", "        if stored is not None:",
             "test_a_filled_cell_is_never_overwritten"),
            ("a step holds at most 100 sites", "    if len(sites) > MAX_SITES:",
             "test_a_step_holds_at_most_a_hundred_sites"),
            ("the fetch needs a harvest", "    if not (harvest / H.ENTITIES).is_dir():",
             "test_the_fetch_needs_a_harvest"),
            ("a wave needs every item", "    if missing:",
             "test_a_wave_needs_its_labels_and_every_item"),
            ("a wave is planned once", "    if (target / WAVE_FILE).exists():",
             "test_the_wave_pins_the_items_and_the_labels_in_steps_of_100"),
            ("a step waits for the one before",
             "    if step > 1 and not (_step_dir(wave, step - 1, root) / ACCEPTED_FILE).exists():",
             "test_a_step_waits_for_the_one_before_it"),
            ("the labels are the wave's",
             '    if sha256_file(wave_dir(wave, root) / LABELS_FILE) != record["labels_sha256"]:',
             "test_labels_that_moved_since_the_wave_refuse_the_step"),
            ("an item is the wave's", "        if here is not None and here.qid and sha != pinned:",
             "test_an_item_that_moved_since_the_wave_refuses_the_step"),
            ("a step is planned once", "    if out.exists():",
             "test_a_step_is_planned_from_a_fresh_read_and_renders"),
            ("acceptance: a rollback row deviates", "    if undone:",
             "test_the_acceptance_names_what_production_lacks"),
            ("acceptance: the card holds the value",
             '        if site is None or site.stored[row["column"]] != row["new_value"]:',
             "test_the_acceptance_reads_production_back_and_records_it_once"),
            ("acceptance: the journal row is the plan's",
             '        if entry is None or (entry["old_value"], entry["new_value"]) != (None, row["new_value"]):',
             "test_the_acceptance_names_what_production_lacks"),
        )
    ),
    Case(
        "d25-ext: the best rank is the preferred one",
        EXT,
        "    return preferred or statements",
        "    return statements",
        "test_the_best_rank_is_preferred_else_normal_and_never_deprecated",
        EXT_TESTS,
    ),
    Case(
        "d25-ext: a merged item gives no item cell",
        EXT,
        '    elif entity.get("id") != site.qid:',
        "    elif False:",
        "test_a_merged_item_refuses_every_item_cell",
        EXT_TESTS,
    ),
    Case(
        "d25-ext: a refused-dates file is read whole",
        EXT,
        '            raise PlanError(f"{path} record {n} lacks its qid, property, year or verdict: {r}")',
        "            continue",
        "test_a_refused_dates_file_is_read_whole",
        EXT_TESTS,
    ),
    Case(
        "d25-ext: the band end is the band's upper bound",
        EXT,
        "    return next(hi for name, _lo, hi in PERIOD_BUCKETS if name == label)",
        "    return next(lo for name, lo, _hi in PERIOD_BUCKETS if name == label)",
        "test_a_band_edge_period_admits_its_whole_band",
        EXT_TESTS,
    ),
    guard(
        "d25-ext: a planned wave refuses the fetch",
        EXT,
        "    if (wave_dir(wave, root) / WAVE_FILE).exists():",
        "test_a_fetch_for_a_planned_wave_is_refused",
        EXT_TESTS,
    ),
    Case(
        "d25-ext: an ended designation is not in force",
        EXT,
        '            (ended if _ended(statement) else current).append(value["id"])',
        '            current.append(value["id"])',
        "test_an_ended_designation_is_not_in_force",
        EXT_TESTS,
    ),
    Case(
        "d25-ext: a novalue end time never ended",
        EXT,
        '        q.get("snaktype") != "novalue"',
        "        True",
        "test_a_designation_whose_end_is_novalue_is_in_force",
        EXT_TESTS,
    ),
    guard(
        "d25-ext: only ended designations refuse as ended",
        EXT,
        "        if ended:\n            return Derived(",
        "test_an_ended_designation_is_not_in_force",
        EXT_TESTS,
    ),
    Case(
        "d25-ext: the labels file is needed",
        EXT,
        '        raise PlanError(f"{path} is missing - run `card_stats_ext.py fetch` first")',
        "        return {}",
        "test_a_wave_needs_its_labels_and_every_item",
        EXT_TESTS,
    ),
    # The recompute's two insert guards are swept by the insert lane's `insert-site: card_stats ...`
    # cases (one pair kept when closeout/insert-lane and closeout/phase8 met, 2026-10-24).
    Case(
        "d25-recompute: the proof counts the inserted sites",
        CARD_STATS,
        '"counterfactual_sites_added_since_basis": len(export.sites) - len(rows),',
        '"counterfactual_sites_added_since_basis": 0,',
        "test_the_proof_counts_the_sites_the_insert_lane_added",
        CARD_TESTS,
    ),
]  # fmt: skip
CASES += D25_CASES
OWNER_FINAL = REPO / "scripts/remediation/owner_list_final.py"
OWNER_FINAL_TESTS = "tests/remediation/test_owner_list_final.py"

D25_OWNER_CASES: list[Case] = [
    *(
        guard(f"d25-owner: {label}", OWNER_FINAL, needle, test, OWNER_FINAL_TESTS)
        for label, needle, test in (
            ("a retired site is never listed", '        if site["scope_status"] == RETIRED:',
             "test_a_retired_site_is_never_listed"),
            ("a small hero without a larger row is no D48 swap", "    if larger is None:",
             "test_a_small_hero_without_a_larger_row_is_counted_not_listed"),
            ("a hero without a size is not small",
             '    if not hero or hero["width"] is None or hero["height"] is None:\n        return False',
             "test_the_hero_sizes_count_the_swaps_d48_asks_about"),
            ("a hero without a size is listed",
             '    if hero and (hero["width"] is None or hero["height"] is None):',
             "test_each_gap_is_its_own_topic"),
            ("a missing credit is listed", "    if missing:", "test_each_gap_is_its_own_topic"),
            ("a moved value is superseded",
             '        if not _same(field, row["stored"], site, type_merges):',
             "test_a_value_a_later_write_replaced_is_superseded"),
            ("registered and out-of-scope artefacts are no lane list",
             "        if rel in known or rel in OUT_OF_SCOPE:",
             "test_an_owner_list_no_source_covers_is_named"),
            ("the field runs' own lists are rebuilt",
             "        if _of_a_field_run(rel, runs):",
             "test_an_owner_list_no_source_covers_is_named"),
            ("a cache is never an owner list", "            if name in SKIP_PARTS:",
             "test_an_owner_list_no_source_covers_is_named"),
            ("an owner directory is named, not descended", "            if OWNER_NAME.search(name):",
             "test_an_owner_list_no_source_covers_is_named"),
            ("a card on another item drifted",
             '    if row["card_qid"] is not None and row["card_qid"] != row["qid"]:',
             "test_each_gap_is_its_own_topic"),
            ("final refuses an unfinished list",
             "    if final and (missing or unregistered or pending or without_reason):",
             "test_a_missing_source_is_named_and_refused_when_final"),
        )
    ),
    Case(
        "d25-owner: a card on another article drifted",
        OWNER_FINAL,
        '    if row["card_wiki_url"] is not None and row["card_wiki_url"] != _english_url(',
        '    if False and row["card_wiki_url"] is not None and row["card_wiki_url"] != _english_url(',
        "test_each_gap_is_its_own_topic",
        OWNER_FINAL_TESTS,
    ),
    Case(
        "d25-owner: a small hero is listed",
        OWNER_FINAL,
        '    return hero["width"] < HERO_WIDTH or hero["height"] < HERO_HEIGHT',
        "    return False",
        "test_each_gap_is_its_own_topic",
        OWNER_FINAL_TESTS,
    ),
    Case(
        "d25-owner: the report counts the swaps apart",
        OWNER_FINAL,
        '    larger = sum(1 for s in small if s["hero_larger"] is not None)',
        "    larger = len(small)",
        "test_the_hero_sizes_count_the_swaps_d48_asks_about",
        OWNER_FINAL_TESTS,
    ),
    Case(
        "d25-owner: the site_type merge answers no question",
        OWNER_FINAL,
        "        return site[field] in (stored, type_merges[stored])",
        "        return site[field] == stored",
        "test_a_site_type_the_merge_renamed_is_still_open",
        OWNER_FINAL_TESTS,
    ),
    Case(
        "d25-owner: only the merge's own rename stays open",
        OWNER_FINAL,
        "        return site[field] in (stored, type_merges[stored])",
        "        return type_merges.get(site[field], site[field]) == type_merges[stored]",
        "test_a_type_moved_to_another_alias_of_its_target_was_a_write",
        OWNER_FINAL_TESTS,
    ),
    Case(
        "d25-owner: the last run that asked decides",
        OWNER_FINAL,
        "            latest[cell] = (name, listed.get(cell))",
        "            latest.setdefault(cell, (name, listed.get(cell)))",
        "test_the_last_run_that_asked_a_field_decides_it",
        OWNER_FINAL_TESTS,
    ),
    Case(
        "d25-owner: a point is compared as numbers",
        OWNER_FINAL,
        '        return lat == float(site["lat"]) and lon == float(site["lon"])',
        "        return True",
        "test_a_point_is_compared_as_numbers",
        OWNER_FINAL_TESTS,
    ),
    Case(
        "d25-owner: an empty card is not an old one",
        OWNER_FINAL,
        '            if not _blank(r["card_description"]) and r["card_contract"] != SHOWN_CONTRACT',
        '            if r["card_contract"] != SHOWN_CONTRACT',
        "test_an_empty_card_is_not_also_an_old_one",
        OWNER_FINAL_TESTS,
    ),
    Case(
        "d25-owner: a field row of a retired site is set aside",
        OWNER_FINAL,
        '        if site is None or site["scope_status"] == RETIRED:\n            set_aside',
        "        if False:\n            set_aside",
        "test_a_retired_or_gone_site_is_set_aside",
        OWNER_FINAL_TESTS,
    ),
    Case(
        "d25-owner: a lane row of a retired site is set aside",
        OWNER_FINAL,
        '        if site is None or site["scope_status"] == RETIRED:\n            aside += 1',
        "        if False:\n            aside += 1",
        "test_a_lane_row_of_a_retired_site_is_set_aside",
        OWNER_FINAL_TESTS,
    ),
    # Task A5 (2026-11-11), gap images#9: the image lanes' run lists and the research reason every
    # site without a picture carries. Every label holds "d25-owner: a5".
    Case(
        "d25-owner: a5 a run row of a retired site is set aside",
        OWNER_FINAL,
        '        if site is None or site["scope_status"] == RETIRED:\n            aside["retired',
        '        if False:\n            aside["retired',
        "test_a_research_row_of_a_site_that_got_a_picture_since_is_superseded",
        OWNER_FINAL_TESTS,
    ),
    guard(
        "d25-owner: a5 a run row production answered is superseded",
        OWNER_FINAL,
        "        if not lane.still_open(row, site):",
        "test_a_research_row_of_a_site_that_got_a_picture_since_is_superseded",
        OWNER_FINAL_TESTS,
    ),
    Case(
        "d25-owner: a5 a hotlink row needs the thumbnail still there",
        OWNER_FINAL,
        '        lambda row, site: site["images"] == 0 and not _blank(site["thumbnail_url"]),',
        '        lambda row, site: site["images"] == 0,',
        "test_a_hotlink_row_is_open_while_the_site_shows_only_its_thumbnail",
        OWNER_FINAL_TESTS,
    ),
    Case(
        "d25-owner: a5 a hero row names its problems",
        OWNER_FINAL,
        """        lambda row, site: f"{', '.join(hero_problems(row, site))}: {row['reason']}",""",
        """        lambda row, site: str(row["reason"]),  # mutant""",
        "test_a_hero_row_names_its_problems",
        OWNER_FINAL_TESTS,
    ),
    # The review of A5 (finding 6): the last hero plan states its read, production may have moved.
    Case(
        "d25-owner: a5 review a hero row a later lane answered is superseded",
        OWNER_FINAL,
        "        lambda row, site: bool(hero_problems(row, site)),",
        "        lambda row, site: True,",
        "test_a_hero_row_is_open_while_the_site_still_has_a_problem_it_names",
        OWNER_FINAL_TESTS,
    ),
    Case(
        "d25-owner: a5 review a hero row names only the problems still measured",
        OWNER_FINAL,
        '    return [problem for problem in row["problems"] if problem in now]',
        '    return list(row["problems"])',
        "test_a_hero_row_is_open_while_the_site_still_has_a_problem_it_names",
        OWNER_FINAL_TESTS,
    ),
    Case(
        "d25-owner: a5 only the last hero plan is read",
        OWNER_FINAL,
        "    return (found[-1:] if lane.latest_only else found), found",
        "    return found, found",
        "test_every_research_and_hotlink_run_is_read_and_only_the_last_hero_plan",
        OWNER_FINAL_TESTS,
    ),
    Case(
        "d25-owner: a5 an earlier hero plan is registered too",
        OWNER_FINAL,
        "        registered += [p.relative_to(root).as_posix() for p in found]",
        "        registered += [p.relative_to(root).as_posix() for p in read_paths]",
        "test_the_image_lanes_lists_are_sources_and_no_longer_unregistered",
        OWNER_FINAL_TESTS,
    ),
    guard(
        "d25-owner: a5 a lane without a run list is a missing source",
        OWNER_FINAL,
        "        if not found and not run_lane.optional:",
        "test_a_missing_run_list_is_named_and_refused_when_final",
        OWNER_FINAL_TESTS,
    ),
    Case(
        "d25-owner: a5 a research row is a site's reason",
        OWNER_FINAL,
        '        and str(s["site_id"]) not in reasoned\n',
        "",
        "test_a_site_without_a_picture_and_without_a_research_row_is_named",
        OWNER_FINAL_TESTS,
    ),
    Case(
        "d25-owner: a5 only a shown site needs a reason",
        OWNER_FINAL,
        '        if s["scope_status"] != RETIRED\n        and test(s) is not None',
        "        if test(s) is not None",
        "test_a_site_without_a_picture_and_without_a_research_row_is_named",
        OWNER_FINAL_TESTS,
    ),
    Case(
        "d25-owner: a5 final refuses a site without its research reason",
        OWNER_FINAL,
        "    if final and (missing or unregistered or pending or without_reason):",
        "    if final and (missing or unregistered or pending):",
        "test_a_site_without_a_picture_needs_its_research_reason_to_be_final",
        OWNER_FINAL_TESTS,
    ),
    # Task A6 (images#3): D82's `small` is measured beside the hero's larger live row.
    Case(
        "d25-owner: a6 a small hero row is measured beside its larger row",
        OWNER_FINAL,
        '    live = [row for row in (hero, larger) if row] or [site] * int(site["images"])',
        '    live = [hero] if hero else [site] * int(site["images"])',
        "test_a_small_hero_row_is_open_while_a_larger_live_row_stands_beside_the_hero",
        OWNER_FINAL_TESTS,
    ),
]  # fmt: skip
CASES += D25_OWNER_CASES

# ------------------------------------------- D70 (2026-11-05): the dating extractor (lane wd5x)
DATING = FIELDS / "dating.py"
DATING_GOLD = FIELDS / "dating_gold.py"
DATING_TESTS = "tests/remediation/test_fields_dating.py"
DATING_GOLD_TESTS = "tests/remediation/test_fields_dating_gold.py"
#: The traps of the design (D70_EXTRACTOR_DESIGN.md section 2) and the gates of D71: each guard of
#: the extractor, the gold and the wave, and the test that notices it gone. Every label starts with
#: "wd5x:", so the list runs on its own: `mutation_sweep.py wd5x:`.
WD5X_CASES: list[Case] = [
    guard("wd5x: a hedge abstains", DATING, "    if HEDGES.search(low):",
          "test_a_hedge_abstains_rather_than_lowers", DATING_TESTS),
    Case("wd5x: a number with a unit is no year", DATING,
         '    if _word_after(low, located.end) in UNITS:\n        return "unit"\n', "",
         "test_a_number_with_a_unit_or_without_a_marker_is_no_start", DATING_TESTS),
    Case("wd5x: an event's date is no start", DATING,
         '        if cue is None or cue[0] != "start":', "        if cue is None:",
         "test_an_event_date_is_no_start", DATING_TESTS),
    guard("wd5x: another subject vetoes the sentence", DATING, "        if other is not None:",
          "test_a_sub_site_s_date_is_not_the_site_s", DATING_TESTS),
    Case("wd5x: a prefix vetoes a period word", DATING,
         "                if any(x <= a < y for x, y in compounds) or PERIOD_PREFIXES.search(low[:a]):",
         "                if any(x <= a < y for x, y in compounds):",
         "test_pre_inca_is_no_inca_and_the_site_s_own_name_is_no_period", DATING_TESTS),
    guard("wd5x: two starts in one sentence abstain", DATING,
          "    if len({c.bucket for c in dated}) > 1:",
          "test_two_starts_of_one_sentence_in_two_buckets_abstain", DATING_TESTS),
    guard("wd5x: a park's founding is no start", DATING, '            if prop == "P571" and modern:',
          "test_a_park_s_founding_is_no_start", DATING_TESTS),
    guard("wd5x: a collective entity abstains", DATING, "    if collective is not None:",
          "test_abstentions_say_why", DATING_TESTS),
    guard("wd5x: Pleiades' minDate alone is not written", DATING,
          '    if decisive.kind == PLEIADES and not solo["pleiades"]:',
          "test_pleiades_min_date_alone_is_not_written", DATING_TESTS),
    guard("wd5x: a start outside the D58 window is held", DATING, "    if problem is not None:",
          "test_a_start_outside_the_d58_window_is_held_for_the_owner", DATING_TESTS),
    guard("wd5x: an unfound decisive quote withdraws the start", DATING,
          '        if row["decision"] == A.REPLACE and row["quotes"][0]["outcome"] != "found":',
          "test_a_decisive_quote_not_found_withdraws_the_start", DATING_TESTS),
    guard("wd5x: the gold is sealed", DATING_GOLD,
          '    if _sha256(round_dir / GOLD_FILE) != pin or pin != seal["gold_sha256"]:',
          "test_an_edited_gold_is_refused", DATING_GOLD_TESTS),
    guard("wd5x: the gold is measured with the frozen code", DATING_GOLD,
          '    if dict(code) != frozen["code"]:',
          "test_measure_needs_the_frozen_code_and_runs_once", DATING_GOLD_TESTS),
    guard("wd5x: the threshold", DATING_GOLD, '    if gold["precision"] < threshold:',
          "test_the_verdict_fails_below_and_says_why", DATING_GOLD_TESTS),
    Case("wd5x: the wave needs a passing gold", FIELDS / "plan.py",
         "        return DG.require_passed(DG.GOLD_ROOT, now)", "        return {}",
         "test_the_wave_needs_a_passing_gold_of_the_current_code", DATING_GOLD_TESTS),
    guard("wd5x: the wave needs the shown cells", FIELDS / "plan.py",
          '    if record["n"] < DT.SHOWN_CELLS or record["wrong"] > DT.SHOWN_MAX_WRONG or not record["go"]:',
          "test_the_shown_cells_gate", DATING_GOLD_TESTS),
]  # fmt: skip
CASES += WD5X_CASES


# ---------------- owner moves without calibration: decisions D153 and D154 (2026-11-10, every role
# on Fable 5.2), D157 (2026-11-11, every role on Opus 5.5) and D159 (2026-12-21, every role on Opus
# 5.6), each an owner move per role that rests on no calibration and records when it took effect
# (`roles.UNCALIBRATED_DECISIONS`); a role stands by the decision (`roles.owner_standing`, held to
# its window by `standing_problem`), an answer's stamp is the model its role stood on when it was
# recorded (`roles.answer_problem`, `model_at`) and a run that began before goes on with the current
# model (`roles.model_now`, `run_model_at`). The labels start with "d153:" (the rules, and what D153
# added) or "d159:" (what D159 added: the stamp, its disclosures, the hero review), so the group
# runs on its own: `mutation_sweep.py d153: d159:`. The guards `roles.py` runs at import (the chain,
# the settlements, the decision table) have no case here: a mutant of one stops the import of every
# test, which proves nothing about any.
FABLE_TESTS = "tests/remediation/test_roles_fable.py"
SHORTS_NOTE_TESTS = "tests/pipeline/video/test_shorts.py"
P4_MODEL_PY = REPO / "scripts/remediation/phase4/model4.py"
REMEDIATION = REPO / "scripts/remediation"
_D153_STANDS = "test_a_role_moved_again_after_d159_stands_by_its_calibration_again"
_D153_NO_DECISION = "test_no_role_stood_by_an_owner_decision_before_d153"
_D153_MOVE = "test_a_move_without_calibration_rests_on_none_and_may_not_name_one"
_D153_STAMP = "test_each_stamp_is_valid_in_its_own_window_only"
_D153_RUN = "test_a_run_that_recorded_an_earlier_model_goes_on_with_opus"
_D153_WINDOW = "test_a_run_takes_each_model_in_its_window"
_D153_IDENTITY = "test_the_identity_gates_name_the_decision_and_ask_no_calibration_id"
_D153_GATES = "test_every_gate_still_refuses_a_role_that_stands_by_no_decision"
_D153_MIXED = "test_a_round_answered_by_opus_then_fable_then_opus_imports"
_D153_FOR = "test_ai_system_for_names_fable_alone_or_beside_the_earlier_models"
_D159_FOR = "test_ai_system_for_names_opus_5_6_alone_or_beside_the_earlier_models"
#: The accepted disclosures of `phase4/model4.py`, as written there.
_AI_SYSTEMS = (
    "AI_SYSTEMS = frozenset(\n    {\n        AI_SYSTEM_OPUS,\n        AI_SYSTEM,\n"
    "        AI_SYSTEM_FABLE,\n        AI_SYSTEM_OPUS_5_6,\n        AI_SYSTEM_OPUS_5_6_FABLE,\n"
    "        *CLAUDE_DISCLOSURES.values(),\n    }\n)"
)
D153_CASES: list[Case] = [
    # ---- roles.py: the move
    guard(
        "d153: a move without calibration names none",
        ROLES_PY,
        "        if evidence:",
        _D153_MOVE,
        FABLE_TESTS,
    ),
    guard(
        "d153: a move without calibration ends at its decision's model",
        ROLES_PY,
        '        if move["to"] != made["to"]:',
        _D153_MOVE,
        FABLE_TESTS,
    ),
    guard(
        "d153: a move without calibration took effect at its decision's time",
        ROLES_PY,
        '        if move["at"] != made["at"]:',
        _D153_MOVE,
        FABLE_TESTS,
    ),
    Case(
        "d153: only a move without calibration may rest on none",
        ROLES_PY,
        "        or (not evidence and not without)",
        "        or False",
        _D153_MOVE,
        FABLE_TESTS,
    ),
    Case(
        "d153: the enrich writer stood on Sonnet when D153 found it",
        ROLES_PY,
        '    _uncalibrated_move("D153", "enrich_writer", "claude-sonnet-5-5", "high"),',
        '    _uncalibrated_move("D153", "enrich_writer", "claude-opus-5-5", "high"),',
        "test_each_role_got_there_by_an_owner_move_of_its_own_under_each_decision",
        FABLE_TESTS,
    ),
    # ---- roles.py: the rules
    guard(
        "d153: the decisions cover a role only while one of them is its last move",
        ROLES_PY,
        "        if not uncalibrated(move):",
        _D153_STANDS,
        FABLE_TESTS,
    ),
    guard(
        "d153: a role without such a move stands by no decision",
        ROLES_PY,
        "    if not tail:",
        _D153_NO_DECISION,
        FABLE_TESTS,
    ),
    guard(
        "d153: the standing covers only what was answered since it began",
        ROLES_PY,
        '    if _time(answered_at) < _time(standing["since"]):',
        "test_the_standing_covers_the_answers_recorded_since_it_began",
        FABLE_TESTS,
    ),
    Case(
        "d153: a stamp is judged by the time it was recorded",
        ROLES_PY,
        "    model = model_at(name, answered_at)",
        "    model = role(name).model",
        _D153_STAMP,
        FABLE_TESTS,
    ),
    guard(
        "d153: an answer recorded before a move keeps the earlier model's stamp",
        ROLES_PY,
        '        if move["role"] == name and uncalibrated(move) and when < _time(move["at"]):',
        _D153_STAMP,
        FABLE_TESTS,
    ),
    guard(
        "d153: a trial cannot take a model an owner move took the role from",
        ROLES_PY,
        "    if taken:",
        "test_a_candidate_trial_cannot_take_a_model_an_owner_move_took_the_role_from",
        FABLE_TESTS,
    ),
    guard(
        "d153: a run that recorded another model is not moved",
        ROLES_PY,
        "    if start is None:",
        _D153_RUN,
        FABLE_TESTS,
    ),
    guard(
        "d153: a run takes each model in its window",
        ROLES_PY,
        '        if answered_at is None or _time(answered_at) >= _time(move["at"]):',
        _D153_WINDOW,
        FABLE_TESTS,
    ),
    guard(
        "d153: the recorder refuses a role written into answered_by",
        OPUS_HANDOFF,
        "        if named is not None:",
        "test_the_recorder_refuses_a_role_written_into_answered_by",
        FABLE_TESTS,
    ),
    # ---- the gates: each asks `owner_standing` first, and still asks its calibration otherwise
    guard(
        "d153: the fields gate asks the owner standing",
        CALIBRATE,
        "        if by_owner is not None:",
        "test_the_fields_wave_gate_names_the_decision_and_needs_no_verdict",
        FABLE_TESTS,
    ),
    guard(
        "d153: the card lane's standing asks the owner standing",
        CALIBRATE_SHORTS,
        "    if by_owner is not None:",
        "test_the_card_lanes_standing_names_the_decision",
        FABLE_TESTS,
    ),
    guard(
        "d153: the image gate asks the owner standing",
        REMEDIATION / "image_roles" / "standing.py",
        "    if by_owner is not None:",
        "test_the_image_lanes_gate_names_the_decision_for_every_slot",
        FABLE_TESTS,
    ),
    guard(
        "d153: the identity import gate asks the owner standing",
        REMEDIATION / "identity" / "rounds.py",
        "    if by_owner is not None:",
        _D153_IDENTITY,
        FABLE_TESTS,
    ),
    guard(
        "d153: a role that stands by no decision names its calibration",
        REMEDIATION / "identity" / "rounds.py",
        "    if calibration_id is None:",
        _D153_GATES,
        FABLE_TESTS,
    ),
    guard(
        "d153: an import under the decision refuses an answer from before its standing",
        REMEDIATION / "identity" / "rounds.py",
        "        if before:",
        "test_an_answer_from_before_the_owners_standing_is_not_imported",
        "tests/remediation/test_identity_b_rounds.py",
    ),
    Case(
        "d153: an import under the decision has no calibration time",
        REMEDIATION / "identity" / "rounds.py",
        "        if decided_at is None\n",
        "        if False\n",
        "test_a_role_that_stands_by_the_owners_decision_imports_without_a_calibration",
        "tests/remediation/test_identity_b_rounds.py",
    ),
    Case(
        "d153: the identity import prints how the role stands",
        REMEDIATION / "identity" / "run.py",
        '        standing = verdict["standing"] if "owner_decision" in verdict else CC.PASSED',
        "        standing = CC.PASSED",
        "test_the_import_names_the_owners_decision_and_asks_no_calibration",
        "tests/remediation/test_identity_b_run.py",
    ),
    guard(
        "d153: the judges' gate asks the owner standing",
        REMEDIATION / "identity" / "label_rounds.py",
        "        if by_owner is not None:",
        _D153_IDENTITY,
        FABLE_TESTS,
    ),
    guard(
        "d153: the enrichment approval asks the owner standing",
        REMEDIATION / "wc" / "enrich.py",
        "    if by_owner is not None:",
        "test_the_enrichment_approval_names_the_decision_in_place_of_a_verdict",
        FABLE_TESTS,
    ),
    # ---- a run or round that began before the decision
    Case(
        "d153: a card run that began before takes each answer in its window",
        TEASER_RUN,
        "    model = RO.run_model_at(role, recorded, answered_at)",
        "    model = recorded",
        _D153_MIXED,
        FABLE_TESTS,
    ),
    Case(
        "d153: a card run that began before is briefed with the current model",
        TEASER_RUN,
        '    return {**fixed, "model": RO.model_now(role, fixed["model"])}',
        "    return dict(fixed)",
        "test_the_open_batches_are_briefed_with_opus",
        FABLE_TESTS,
    ),
    Case(
        "d153: an insert round exported before is briefed with the current model",
        INSERT_RESEARCH,
        '        model=RO.model_now(record["role"], record["model"]),',
        '        model=record["model"],',
        "test_a_round_exported_before_d153_is_briefed_with_opus",
        INSERT_TESTS,
    ),
    guard(
        "d153: a wd5 round exported before is briefed with the current model",
        FIELDS_HANDOFF,
        "        if rule.name in RULE_ROLE:",
        "test_the_brief_names_a_model_that_is_a_parameter",
        "tests/remediation/test_fields_wd5.py",
    ),
    Case(
        "d153: an adversarial round exported before is briefed with the current model",
        ADVERSARIAL,
        '        model=RO.model_now(ROLE, record["model"]),',
        '        model=record["model"],',
        "test_a_round_exported_before_d153_is_briefed_with_opus",
        "tests/remediation/test_fields_adversarial.py",
    ),
    Case(
        "d153: the hero review takes a Fable answer",
        REMEDIATION / "served_image" / "hero_review.py",
        "REVIEW_MODELS = (REVIEW_MODEL, OH.FABLE_MODEL, OH.OPUS_5_6_MODEL)",
        "REVIEW_MODELS = (REVIEW_MODEL, OH.OPUS_5_6_MODEL)",
        "test_a_fable_review_imports_as_an_opus_one_does",
        "tests/remediation/test_hero_review.py",
    ),
    guard(
        "d153: the hero review takes no third model's answer",
        REMEDIATION / "served_image" / "hero_review.py",
        "        if answer.model not in REVIEW_MODELS:",
        "test_a_sonnet_answer_is_no_review_here",
        "tests/remediation/test_hero_review.py",
    ),
    # ---- the stamp and the disclosure
    Case(
        "d153: the Fable stamp is not one of the accepted models",
        OPUS_HANDOFF,
        '        "claude-fable-5-2": FABLE_MODEL,\n',
        "",
        "test_the_cli_offers_the_claude_models_and_refuses_minimax",
        "tests/remediation/test_opus_handoff.py",
    ),
    Case(
        "d153: a Fable answer is stamped as another model's",
        OPUS_HANDOFF,
        'FABLE_MODEL = "anthropic/claude-fable-5-2 (Claude Code agent)"',
        'FABLE_MODEL = "anthropic/claude-opus-5-5 (Claude Code agent)"',
        "test_the_cli_offers_the_claude_models_and_refuses_minimax",
        "tests/remediation/test_opus_handoff.py",
    ),
    Case(
        "d153: a MiniMax text a Fable answer changed discloses no Fable",
        P4_MODEL_PY,
        "        return AI_SYSTEM_FABLE if OH.FABLE_MODEL in named else AI_SYSTEM",
        "        return AI_SYSTEM",
        _D153_FOR,
        "tests/remediation/test_phase4_model.py",
    ),
    Case(
        "d153: an Opus-and-Fable write discloses Fable alone",
        P4_MODEL_PY,
        "        frozenset({OH.OPUS_MODEL, OH.FABLE_MODEL}): AI_SYSTEM_CLAUDE_OPUS_FABLE,",
        "        frozenset({OH.OPUS_MODEL, OH.FABLE_MODEL}): AI_SYSTEM_CLAUDE_FABLE,",
        _D153_FOR,
        "tests/remediation/test_phase4_model.py",
    ),
    Case(
        "d153: the Fable disclosures are not accepted",
        P4_MODEL_PY,
        _AI_SYSTEMS,
        "AI_SYSTEMS = frozenset({AI_SYSTEM_OPUS, AI_SYSTEM, AI_SYSTEM_OPUS_5_6, "
        '*(s for s in CLAUDE_DISCLOSURES.values() if "fable" not in s)})',
        "test_a_provenance_accepts_each_disclosed_ai_system",
        "tests/remediation/test_phase4_model.py",
    ),
    Case(
        "d153: the shorts note cannot name Claude Fable",
        SHORTS_RENDER,
        '_CLAUDE_ID = re.compile(r"claude-(opus|sonnet|haiku|fable)-(\\d+)-(\\d+)")',
        '_CLAUDE_ID = re.compile(r"claude-(opus|sonnet|haiku)-(\\d+)-(\\d+)")',
        "test_the_teaser_note_names_claude_fable",
        SHORTS_NOTE_TESTS,
    ),
    # ---- D159: the window of Opus 5.6
    Case(
        "d159: the roles moved a day later than they did",
        ROLES_PY,
        '"at": "2026-12-21T21:15:15+00:00",',
        '"at": "2026-12-22T21:15:15+00:00",',
        "test_each_stamp_is_valid_in_its_own_window_only",
        FABLE_TESTS,
    ),
    # ---- the stamp
    Case(
        "d159: an Opus 5.6 answer is stamped as an Opus 5.5 one",
        OPUS_HANDOFF,
        'OPUS_5_6_MODEL = "anthropic/claude-opus-5-6 (Claude Code agent)"',
        'OPUS_5_6_MODEL = "anthropic/claude-opus-5-5 (Claude Code agent)"',
        "test_the_cli_offers_the_claude_models_and_refuses_minimax",
        "tests/remediation/test_opus_handoff.py",
    ),
    Case(
        "d159: the Opus 5.6 stamp is not one of the accepted models",
        OPUS_HANDOFF,
        '        "claude-opus-5-6": OPUS_5_6_MODEL,\n',
        "",
        "test_the_cli_offers_the_claude_models_and_refuses_minimax",
        "tests/remediation/test_opus_handoff.py",
    ),
    Case(
        "d159: an Opus 5.6 answer is labelled by another family",
        OPUS_HANDOFF,
        '        "claude-opus-5-6": "opus",\n',
        '        "claude-opus-5-6": "fable",\n',
        "test_the_answer_models_are_opus_sonnet_haiku_and_the_recorded_minimax",
        "tests/remediation/test_opus_handoff.py",
    ),
    Case(
        "d159: the hero review takes an Opus 5.6 answer",
        REMEDIATION / "served_image" / "hero_review.py",
        "REVIEW_MODELS = (REVIEW_MODEL, OH.FABLE_MODEL, OH.OPUS_5_6_MODEL)",
        "REVIEW_MODELS = (REVIEW_MODEL, OH.FABLE_MODEL)",
        "test_an_opus_5_6_review_imports_as_an_opus_5_5_one_does",
        "tests/remediation/test_hero_review.py",
    ),
    # ---- the disclosure
    Case(
        "d159: a MiniMax text an Opus 5.6 answer changed discloses no Opus 5.6",
        P4_MODEL_PY,
        "        return AI_SYSTEM_OPUS_5_6_FABLE if OH.FABLE_MODEL in named else AI_SYSTEM_OPUS_5_6",
        "        return AI_SYSTEM_FABLE if OH.FABLE_MODEL in named else AI_SYSTEM",
        _D159_FOR,
        "tests/remediation/test_phase4_model.py",
    ),
    Case(
        "d159: a write of several models discloses one of them too few",
        P4_MODEL_PY,
        '    ids = [stamp.removesuffix(" (Claude Code agent)") for stamp, _ in named]',
        '    ids = [stamp.removesuffix(" (Claude Code agent)") for stamp, _ in named[:4]]',
        "test_each_claude_disclosure_names_exactly_the_models_that_answered",
        "tests/remediation/test_phase4_model.py",
    ),
    Case(
        "d159: an Opus 5.6 write beside an earlier one names Claude Opus twice",
        P4_MODEL_PY,
        "    families = list(dict.fromkeys(family for _, family in named))",
        "    families = [family for _, family in named]",
        _D159_FOR,
        "tests/remediation/test_phase4_model.py",
    ),
    Case(
        "d159: the Opus 5.6 disclosures of a Claude write are not accepted",
        P4_MODEL_PY,
        _AI_SYSTEMS,
        _AI_SYSTEMS.replace("*CLAUDE_DISCLOSURES.values()", "*_DISCLOSED_UNTIL_D159.values()"),
        "test_a_provenance_accepts_each_disclosed_ai_system",
        "tests/remediation/test_phase4_model.py",
    ),
]
CASES += D153_CASES


# ---------------- D57 go-live (owner decision D143, orchestrator decision O12 of 2026-11-10)
#: The un-retire class of the staged inserts (`scope_unretire.py`, `identity_lanes.py`) and
#: IndexNow's removed pages, which leave out a site the insert created hidden. Every label starts
#: with "d57 unretire" or "d57 indexnow" - `mutation_sweep.py "d57 unretire" "d57 indexnow"` runs
#: exactly these (a bare "d57" also runs the image lanes' "wd2 d57" cases).
INDEXNOW = REPO / "pipeline/indexnow.py"
INDEXNOW_TESTS = "tests/pipeline/test_indexnow.py"
INDEXNOW_HIDDEN = "test_ein_versteckt_angelegter_d57_ort_ist_keine_entfernte_seite"
PUBLIC_SITES = REPO / "pipeline/utils/public_sites.py"
D57_SHOWN = "test_a_staged_site_with_its_text_and_its_picture_is_shown"
D57_TEXT = "test_a_staged_site_waits_for_its_checked_description"
D57_PICTURE = "test_a_staged_site_waits_for_its_confirmed_picture"
D57_SQL = "test_a_staged_site_passes_with_its_checked_description_and_its_confirmed_picture"
D57_TEXT_SQL = "test_a_staged_site_passes_only_with_a_checked_description"
D57_PICTURE_SQL = "test_a_staged_site_passes_only_with_one_live_hero_its_thumbnail_names"
D57_STAGED_SQL = "test_a_staged_site_passes_only_when_this_write_took_its_staged_reason_away"
_LIVE_HERO = (
    '    return f"w.site_id = {alias}.id AND w.is_hero IS TRUE AND w.is_excluded IS NOT TRUE"\n'
)
_TEXT_CHECKED = (
    "    return f\"(trim(coalesce({a}.description, '')) <> '' AND coalesce({recorded}, false))\"\n"
)

D57_GO_LIVE_CASES: list[Case] = [
    # -- the planner
    Case(
        "d57 unretire plan: the staged reason is a class",
        UNRETIRE,
        "CLASS_PREFIXES = (DATE_RETIRED_PREFIX, MUSEUM_PREFIX, D57_STAGED_PREFIX)\n",
        "CLASS_PREFIXES = (DATE_RETIRED_PREFIX, MUSEUM_PREFIX)\n",
        D57_SHOWN,
        UNRETIRE_TESTS,
    ),
    Case(
        "d57 unretire plan: a staged site has its own decision",
        UNRETIRE,
        "        elif reason_now.startswith(D57_STAGED_PREFIX):\n"
        "            decided = _staged_decision(site, entry)\n",
        "",
        D57_SHOWN,
        UNRETIRE_TESTS,
    ),
    Case(
        "d57 unretire plan: a shown site is no staged one",
        UNRETIRE,
        '        f"{D57_REASON_PREFIX}the staged insert holds a checked description and one hero '
        'picture "\n',
        '        f"{D57_STAGED_PREFIX} the staged insert holds a checked description and one hero '
        'picture "\n',
        D57_SHOWN,
        UNRETIRE_TESTS,
    ),
    guard(
        "d57 unretire plan: the staged retirement is journalled",
        UNRETIRE,
        "        if entry is None:",
        "test_only_a_journalled_staged_retirement_is_taken_back",
        UNRETIRE_TESTS,
    ),
    guard(
        "d57 unretire plan: no text, no page",
        UNRETIRE,
        "    if text is not None:",
        D57_TEXT,
        UNRETIRE_TESTS,
    ),
    guard(
        "d57 unretire plan: a blank text is none",
        UNRETIRE,
        '    if not site["has_description"]:',
        D57_TEXT,
        UNRETIRE_TESTS,
    ),
    guard(
        "d57 unretire plan: the text is the checked one",
        UNRETIRE,
        '    if site["description_sha256"] not in recorded:',
        D57_TEXT,
        UNRETIRE_TESTS,
    ),
    guard(
        "d57 unretire plan: no picture, no page",
        UNRETIRE,
        "    if picture is not None:",
        D57_PICTURE,
        UNRETIRE_TESTS,
    ),
    guard(
        "d57 unretire plan: exactly one live hero",
        UNRETIRE,
        "    if len(heroes) != 1:",
        D57_PICTURE,
        UNRETIRE_TESTS,
    ),
    guard(
        "d57 unretire plan: the thumbnail names the hero",
        UNRETIRE,
        '    if site["thumbnail_url"] != wanted:',
        D57_PICTURE,
        UNRETIRE_TESTS,
    ),
    # -- the invariant
    Case(
        "d57 unretire sql: a D50 site is shown by D50 alone",
        IDENTITY_LANES,
        "        f\"(u.scope_reason LIKE {sql_literal(D57_REASON_PREFIX + '%')} AND NOT {d50} \"\n",
        "        f\"(u.scope_reason LIKE {sql_literal(D57_REASON_PREFIX + '%')} \"\n",
        D57_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d57 unretire sql: this write took the staged reason",
        IDENTITY_LANES,
        "        f\"AND {staged_before_sql('u')} \"\n",
        "",
        D57_STAGED_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d57 unretire sql: the reason before was the staged one",
        IDENTITY_LANES,
        '        f"coalesce((SELECT prior.new_value = {a}.scope_reason AND prior.old_value LIKE "\n'
        "        f\"{sql_literal(D57_STAGED_PREFIX + '%')} FROM remediation_change_log prior \"\n",
        '        f"coalesce((SELECT prior.new_value = {a}.scope_reason FROM remediation_change_log prior "\n',
        D57_STAGED_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d57 unretire sql: the latest reason row decides",
        IDENTITY_LANES,
        '        f"AND prior.row_pk = CAST({a}.id AS text) ORDER BY prior.id DESC LIMIT 1), false)"\n',
        '        f"AND prior.row_pk = CAST({a}.id AS text) ORDER BY prior.id LIMIT 1), false)"\n',
        D57_STAGED_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d57 unretire sql: the invariant asks the text",
        IDENTITY_LANES,
        "        f\"AND {description_checked_sql('u')} \"\n",
        "",
        D57_TEXT_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d57 unretire sql: a blank text is none",
        IDENTITY_LANES,
        _TEXT_CHECKED,
        '    return f"(coalesce({recorded}, false))"\n',
        D57_TEXT_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d57 unretire sql: a record hashes the text",
        IDENTITY_LANES,
        _TEXT_CHECKED,
        "    return f\"(trim(coalesce({a}.description, '')) <> '')\"\n",
        D57_TEXT_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d57 unretire sql: the provenance hashes it too",
        IDENTITY_LANES,
        "        for key in (wc4.CHECK_KEY, wc4.M.PROVENANCE_KEY)\n",
        "        for key in (wc4.CHECK_KEY,)\n",
        D57_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d57 unretire sql: the check record hashes it too",
        IDENTITY_LANES,
        "        for key in (wc4.CHECK_KEY, wc4.M.PROVENANCE_KEY)\n",
        "        for key in (wc4.M.PROVENANCE_KEY,)\n",
        D57_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d57 unretire sql: the invariant asks the picture",
        IDENTITY_LANES,
        "        f\"AND {picture_confirmed_sql('u')})\"\n",
        '        ")"\n',
        D57_PICTURE_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d57 unretire sql: exactly one live hero",
        IDENTITY_LANES,
        '        f"((SELECT count(*) {live}) = 1 "\n',
        '        f"((SELECT count(*) {live}) >= 1 "\n',
        D57_PICTURE_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d57 unretire sql: the thumbnail names the hero",
        IDENTITY_LANES,
        '        f"AND EXISTS (SELECT 1 {live} AND {a}.thumbnail_url = {path}))"\n',
        '        f"AND EXISTS (SELECT 1 {live}))"\n',
        D57_PICTURE_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d57 unretire sql: a hero row carries the flag",
        IDENTITY_LANES,
        _LIVE_HERO,
        '    return f"w.site_id = {alias}.id AND w.is_excluded IS NOT TRUE"\n',
        D57_PICTURE_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d57 unretire sql: an excluded row is no hero",
        IDENTITY_LANES,
        _LIVE_HERO,
        '    return f"w.site_id = {alias}.id AND w.is_hero IS TRUE"\n',
        D57_PICTURE_SQL,
        UNRETIRE_TESTS,
    ),
    Case(
        "d57 unretire sql: the hero is the site's own",
        IDENTITY_LANES,
        _LIVE_HERO,
        '    return f"w.is_hero IS TRUE AND w.is_excluded IS NOT TRUE"\n',
        D57_PICTURE_SQL,
        UNRETIRE_TESTS,
    ),
    # -- the lane
    Case(
        "d57 unretire lane: the premise holds the picture",
        IDENTITY_LANES,
        "        premise_sql=SCOPE_UNRETIRE_PREMISE_SQL if d57 else _PREMISE_BEFORE_D57,\n",
        "        premise_sql=_PREMISE_BEFORE_D57,\n",
        "test_the_premise_holds_the_picture_a_staged_site_is_shown_with",
        UNRETIRE_TESTS,
    ),
    Case(
        "d57 unretire lane: the delivered wave keeps its text",
        IDENTITY_LANES,
        "    d57 = wave not in WAVES_BEFORE_D57\n",
        "    d57 = True\n",
        "test_the_delivered_wave_keeps_the_text_it_was_applied_with",
        UNRETIRE_TESTS,
    ),
    Case(
        "d57 unretire lane: the export reads the live heroes",
        UNRETIRE,
        "    f\"WHERE {live_hero_sql('u')}) AS hero_files, \"\n",
        '    "WHERE w.site_id = u.id) AS hero_files, "\n',
        "test_the_export_is_one_read_only_snapshot_of_the_retired_and_their_journal",
        UNRETIRE_TESTS,
    ),
    # -- IndexNow's removed pages
    Case(
        "d57 indexnow: a site created hidden is no removed page",
        INDEXNOW,
        '    + " AND NOT (l.old_value IS NULL AND ("\n'
        '    + d57_staged("u")\n'
        '    + " OR "\n'
        '    + d57_undone("u")\n'
        '    + "))"\n',
        "",
        INDEXNOW_HIDDEN,
        INDEXNOW_TESTS,
    ),
    Case(
        "d57 indexnow: a staged site is left out",
        INDEXNOW,
        '    + d57_staged("u")\n    + " OR "\n',
        "",
        INDEXNOW_HIDDEN,
        INDEXNOW_TESTS,
    ),
    Case(
        "d57 indexnow: an undone insert is left out",
        INDEXNOW,
        '    + " OR "\n    + d57_undone("u")\n',
        "",
        INDEXNOW_HIDDEN,
        INDEXNOW_TESTS,
    ),
    Case(
        "d57 indexnow: only the creating row is left out",
        INDEXNOW,
        '    + " AND NOT (l.old_value IS NULL AND ("\n',
        '    + " AND NOT (("\n',
        "test_ein_gezeigter_und_wieder_versteckter_d57_ort_wird_gemeldet",
        INDEXNOW_TESTS,
    ),
    Case(
        "d57 indexnow: the undone predicate reads the undo's reason",
        PUBLIC_SITES,
        "    return _retired_as(alias, D57_UNDONE_PREFIX)\n",
        "    return _retired_as(alias, D57_STAGED_PREFIX)\n",
        "test_d57_undone_is_a_retired_row_with_the_undos_reason",
        "tests/pipeline/test_public_sites.py",
    ),
]
CASES += D57_GO_LIVE_CASES


# ---------------- owner decision D20, the corrected starts (`period_fix.py wave --d20`, rule
# `d20-sourced`): the scope window's PERIOD_WRONG.jsonl is read by the period lane. Each guard of the
# reader and of the decision, and the hand-off's stamp on the writer's side. Every label starts with
# "d20 start:", so the group runs on its own: `mutation_sweep.py "d20 start:"`.
PERIOD_FIX = MECHANICAL / "period_fix.py"
PERIOD_FIX_TESTS = "tests/remediation/test_mechanical_period_fix.py"
_D20_ROW_REFUSED = "test_a_row_that_is_no_found_claude_answer_is_refused"
D20_START_CASES: list[Case] = [
    guard(
        "d20 start: the scope wave's write comes first",
        PERIOD_FIX,
        "    if site.scope_status != IN_SCOPE:",
        "test_a_site_the_scope_wave_has_not_written_in_scope_is_refused",
        PERIOD_FIX_TESTS,
    ),
    guard(
        "d20 start: the stored start is the one the answer judged",
        PERIOD_FIX,
        "    if site.period_start != stored:",
        "test_a_start_that_moved_since_the_answer_is_refused",
        PERIOD_FIX_TESTS,
    ),
    guard(
        "d20 start: a found quote states the year",
        PERIOD_FIX,
        '    if not any(states_date(str(q["quote"]), start) for q in row["quotes"]):',
        "test_a_year_no_found_quote_states_is_listed_not_written",
        PERIOD_FIX_TESTS,
    ),
    Case(
        "d20 start: a measure, a count or a bare number states no year",
        PERIOD_FIX,
        "        item.statement.lo <= year <= item.statement.hi and acceptable(item, low) is None\n",
        "        item.statement.lo <= year <= item.statement.hi\n",
        "test_a_bare_number_that_is_no_date_does_not_state_the_year",
        PERIOD_FIX_TESTS,
    ),
    Case(
        "d20 start: the statement that reads as a date is the one of the year",
        PERIOD_FIX,
        "        item.statement.lo <= year <= item.statement.hi and acceptable(item, low) is None\n",
        "        acceptable(item, low) is None\n",
        "test_a_bare_number_that_is_no_date_does_not_state_the_year",
        PERIOD_FIX_TESTS,
    ),
    Case(
        "d20 start: a borderline start needs the label question",
        PERIOD_FIX,
        "    if label_asked and label_borderline(",
        "    if label_borderline(",
        "test_a_start_that_makes_a_site_borderline_unasked_is_listed_not_written",
        PERIOD_FIX_TESTS,
    ),
    Case(
        "d20 start: the label question decides a borderline start",
        PERIOD_FIX,
        "        problem = _scope(site, d.new_start, label_asked=sid in label_asked)\n",
        "        problem = _scope(site, d.new_start)\n",
        "test_a_borderline_start_is_written_where_the_answer_was_asked_the_label",
        PERIOD_FIX_TESTS,
    ),
    Case(
        "d20 start: the window still holds where the label was asked",
        PERIOD_FIX,
        "    if label_asked and label_borderline(",
        "    if label_asked or label_borderline(",
        "test_a_start_outside_the_window_is_listed_even_where_the_label_was_asked",
        PERIOD_FIX_TESTS,
    ),
    guard(
        "d20 start: a row in another shape is not read",
        PERIOD_FIX,
        "        if set(r) != D20_KEYS:",
        "test_a_row_without_the_answer_s_stamp_is_refused",
        PERIOD_FIX_TESTS,
    ),
    guard(
        "d20 start: the year is an integer",
        PERIOD_FIX,
        "        if isinstance(start, bool) or not isinstance(start, int):",
        _D20_ROW_REFUSED,
        PERIOD_FIX_TESTS,
    ),
    Case(
        "d20 start: every quote was found on its page",
        PERIOD_FIX,
        '            q["outcome"] == "found" and str(q["quote"]).strip()',
        '            str(q["quote"]).strip()',
        _D20_ROW_REFUSED,
        PERIOD_FIX_TESTS,
    ),
    guard(
        "d20 start: a Claude answer with its agent",
        PERIOD_FIX,
        '        if not str(r["model"]).startswith("anthropic/claude-") or not str(r["answered_by"]).strip():',
        _D20_ROW_REFUSED,
        PERIOD_FIX_TESTS,
    ),
    Case(
        "d20 start: the wave reads the hand-off",
        PERIOD_FIX,
        "    d20 = load_d20(d20_path) if d20_path is not None else []\n",
        "    d20 = []\n",
        "test_the_wave_plans_the_start_its_label_and_a_rollback",
        PERIOD_FIX_TESTS,
    ),
    Case(
        "d20 start: the hand-off carries the answer's stamp",
        SCOPE_JUDGE_PY,
        '                    "model": decision["model"],\n',
        "",
        "test_a_wrong_period_keeps_the_entry_and_hands_the_year_to_the_period_lane",
        "tests/remediation/test_identity_b_scope.py",
    ),
    Case(
        "d20 start: the hand-off says whether the label was asked",
        SCOPE_JUDGE_PY,
        '                    "label_borderline": ctx["label_borderline"],\n',
        '                    "label_borderline": False,\n',
        "test_the_period_lane_reads_the_hand_off_as_the_plan_writes_it",
        "tests/remediation/test_identity_b_scope.py",
    ),
]
CASES += D20_START_CASES


# ------------------------------- the un-retire of the D50 sites: O17 and D84/D149 (2026-11-11)
#: What the six D50 sites need to be shown again (code gaps wn-and-disputes#4 and #5). O17: their
#: cards are cleared the D47 way - the owner run `teaser.py d50-clear` builds, and the one outcome
#: of a retired site the card planner plans (`teaser.classify`). D84 and D149: the Baltic Sea
#: Anomaly holds no country - a `country-d84-<wave>` lane (`identity_lanes.country_d84_lane`,
#: `country_d84.py`: a wave, written while the site is retired, its premise holding that), and
#: the un-retire's gate for it (`identity_lanes.unretire_violation_sql`, `scope_unretire.py`).
#: Every label starts with "d50 clear" or "d84": `mutation_sweep.py "d50 clear" d84` runs exactly
#: these.
COUNTRY_D84_PY = MECHANICAL / "country_d84.py"
D84_TESTS = "tests/remediation/test_mechanical_country_d84.py"
_D50_CLEAR_RUN_SHAPE = "test_the_run_holds_one_cleared_outcome_per_card_in_the_shape_of_the_d47_run"
_D50_CLEAR_NAMED = "test_the_d50_reason_clears_a_d50_site_s_named_card_and_nothing_else"
_D50_CLEAR_WRITTEN = "test_the_run_is_written_once_from_one_read_and_planned_as_a_step"
_D50_CLEAR_REFUSED = "test_a_run_with_nothing_to_clear_or_another_name_is_not_written"
_D84_WAITS = "test_the_baltic_sea_anomaly_waits_until_its_country_is_emptied"
_D84_INVARIANT = "test_a_planned_site_holds_no_country_and_is_one_d84_names"
_D84_REFUSED = "test_each_check_refuses_on_its_own"
_D84_STOPPED = "test_a_row_the_read_lost_and_a_wave_that_has_written_stop_the_plan"
_D84_WAVE = "test_a_wave_has_a_stamp_keys_and_a_directory_of_its_own"
_D84_PREMISE = "test_the_premise_holds_the_scope_status_so_the_reversal_refuses_a_shown_site"
_D84_FILES = "test_write_keeps_the_read_and_delivers_the_plan_with_its_undo"

D50_UNRETIRE_CASES: list[Case] = [
    # -- O17: the card planner
    Case(
        "d50 clear: only the D50 reason plans a retired site",
        TEASER,
        '    d50_clear = outcome["status"] == CLEARED and outcome["reason"] == D50_CLEAR_REASON\n',
        '    d50_clear = outcome["status"] == CLEARED\n',
        "test_no_other_outcome_of_a_retired_site_is_planned",
        TEASER_WRITE_TESTS,
    ),
    Case(
        "d50 clear: a retired D50 site is planned for its clear",
        TEASER,
        "    if live.scope_status == RETIRED and not d50_clear:",
        "    if live.scope_status == RETIRED:",
        "test_a_retired_d50_site_is_planned_for_its_clear",
        TEASER_WRITE_TESTS,
    ),
    Case(
        "d50 clear: the reason is a D50 site's alone",
        TEASER,
        '    if d50_clear and (site_id not in D50_DISPUTED_SITES or "seeded_card_sha256" not in outcome):',
        '    if d50_clear and "seeded_card_sha256" not in outcome:',
        _D50_CLEAR_NAMED,
        TEASER_WRITE_TESTS,
    ),
    Case(
        "d50 clear: the clear names the card it clears",
        TEASER,
        '    if d50_clear and (site_id not in D50_DISPUTED_SITES or "seeded_card_sha256" not in outcome):',
        "    if d50_clear and site_id not in D50_DISPUTED_SITES:",
        _D50_CLEAR_NAMED,
        TEASER_WRITE_TESTS,
    ),
    # -- O17: the owner run
    Case(
        "d50 clear: the outcome pins the card that was read",
        TEASER,
        '                "seeded_card_sha256": CP.text_sha256(site.card),\n',
        '                "seeded_card_sha256": CP.text_sha256(site.name),\n',
        _D50_CLEAR_RUN_SHAPE,
        TEASER_WRITE_TESTS,
    ),
    Case(
        "d50 clear: the outcome names the run of the teaser provenance",
        TEASER,
        '                "seeded_run": None if teaser is None else teaser["run"],\n',
        '                "seeded_run": None,\n',
        _D50_CLEAR_RUN_SHAPE,
        TEASER_WRITE_TESTS,
    ),
    *(
        guard(f"d50 clear: {label}", TEASER, needle, test, TEASER_WRITE_TESTS)
        for label, needle, test in (
            (
                "a site without a card text gets no outcome",
                "        if site.card is None:",
                _D50_CLEAR_RUN_SHAPE,
            ),
            (
                "a read without a D50 site stops the run",
                "    if missing:",
                "test_a_read_that_lost_a_d50_site_stops_the_run",
            ),
            ("a run is written once", "    if target.exists():", _D50_CLEAR_WRITTEN),
            (
                "the run is named as a D50 clear",
                "    if D50_CLEAR_RUN.match(run) is None:",
                _D50_CLEAR_REFUSED,
            ),
            ("nothing to clear writes no run", "    if not outcomes:", _D50_CLEAR_REFUSED),
        )
    ),
    # -- D84, D149: the un-retire's gate
    Case(
        "d84 gate: the invariant shows a D84 site only without a country",
        IDENTITY_LANES,
        "        f\"AND (u.country IS NULL OR NOT {d84_site_sql('u')}) \"\n",
        "",
        "test_a_site_d84_leaves_without_a_country_passes_only_without_one",
        UNRETIRE_TESTS,
    ),
    guard(
        "d84 gate: the plan waits for the emptied country",
        UNRETIRE,
        "    if country is not None:",
        _D84_WAITS,
        UNRETIRE_TESTS,
    ),
    Case(
        "d84 gate: only a D84 site is asked for no country",
        UNRETIRE,
        '    if str(site["id"]) not in D84_NO_COUNTRY_SITES or site["country"] is None:',
        '    if site["country"] is None:',
        _D84_WAITS,
        UNRETIRE_TESTS,
    ),
    # -- D84: the lane
    Case(
        "d84 lane: a planned site holds no country",
        IDENTITY_LANES,
        "                predicate=f\"u.country IS NOT NULL OR NOT {d84_site_sql('u')}\",\n",
        "                predicate=f\"NOT {d84_site_sql('u')}\",\n",
        _D84_INVARIANT,
        D84_TESTS,
    ),
    Case(
        "d84 lane: only a site D84 names is planned",
        IDENTITY_LANES,
        "                predicate=f\"u.country IS NOT NULL OR NOT {d84_site_sql('u')}\",\n",
        '                predicate="u.country IS NOT NULL",\n',
        _D84_INVARIANT,
        D84_TESTS,
    ),
    Case(
        "d84 lane: the cell is emptied and never filled",
        IDENTITY_LANES,
        '        cells=(Column("country", "character varying", max_chars=100, clears=True),),\n',
        '        cells=(Column("country", "character varying", max_chars=100, clears=True, '
        "fills_null=True),),\n",
        "test_the_clear_and_its_reversal_are_valid_and_nothing_fills_a_null",
        D84_TESTS,
    ),
    Case(
        "d84 lane: the residual is a D84 site that holds a country",
        IDENTITY_LANES,
        "    f\"({d84_site_sql('unified_sites')} AND country IS NOT NULL)\",\n",
        "    f\"({d84_site_sql('unified_sites')})\",\n",
        "test_the_residual_counts_a_d84_site_that_still_holds_a_country",
        D84_TESTS,
    ),
    # -- review of B5 (2026-11-11): the retired status is a guard, and the lane is a wave
    Case(
        "d84 lane: the premise holds the scope status",
        IDENTITY_LANES,
        "    \"concat_ws(' | ', u.name, coalesce(u.lat::text, 'NULL'), coalesce(u.lon::text, 'NULL'), \"\n"
        "    \"coalesce(u.scope_status, 'NULL'))\"\n",
        "    \"concat_ws(' | ', u.name, coalesce(u.lat::text, 'NULL'), coalesce(u.lon::text, 'NULL'))\"\n",
        _D84_PREMISE,
        D84_TESTS,
    ),
    Case(
        "d84 lane: a wave has a stamp of its own",
        IDENTITY_LANES,
        '        run_stamp=f"{wave}_mechanical-country-d84",\n',
        '        run_stamp="2026-11-11_mechanical-country-d84",\n',
        _D84_WAVE,
        D84_TESTS,
    ),
    Case(
        "d84 lane: a wave has journal keys of its own",
        IDENTITY_LANES,
        '        key_prefix=f"country-d84-{wave}",\n',
        '        key_prefix="country-d84",\n',
        _D84_WAVE,
        D84_TESTS,
    ),
    Case(
        "d84 lane: a wave has a directory of its own",
        IDENTITY_LANES,
        '        out_dir_name=f"{COUNTRY_D84_ROOT}/{wave}",\n',
        "        out_dir_name=COUNTRY_D84_ROOT,\n",
        _D84_WAVE,
        D84_TESTS,
    ),
    guard(
        "d84 lane: a label that is no wave is refused",
        IDENTITY_LANES,
        '    if COUNTRY_D84_LANE.match(f"country-d84-{wave}") is None:',
        _D84_WAVE,
        D84_TESTS,
    ),
    Case(
        "d84 plan: a wave's read asks for its own two stamps",
        COUNTRY_D84_PY,
        '        + ", ".join(sql_literal(stamp) for stamp in (lane.run_stamp, lane.rollback_run_stamp))\n',
        '        + ", ".join(sql_literal(stamp) for stamp in (lane.run_stamp,))\n',
        "test_the_read_is_one_read_only_snapshot_of_the_decided_row",
        D84_TESTS,
    ),
    Case(
        "d84 plan: a wave is planned into its own directory",
        COUNTRY_D84_PY,
        "    out = out / wave\n",
        "",
        _D84_FILES,
        D84_TESTS,
    ),
    guard(
        "d84 plan: the CLI writes a named wave only",
        COUNTRY_D84_PY,
        "    if args.wave is None:",
        "test_the_cli_writes_a_named_wave_only",
        D84_TESTS,
    ),
    # -- D84: the planner
    Case(
        "d84 plan: what is written is no country",
        COUNTRY_D84_PY,
        "            new_value=None,\n",
        '            new_value="International waters",\n',
        "test_the_retired_row_is_emptied_on_its_name_and_point",
        D84_TESTS,
    ),
    *(
        guard(f"d84 plan: {label}", COUNTRY_D84_PY, needle, test, D84_TESTS)
        for label, needle, test in (
            ("a curated row only", '    if row["source_id"] != P.CURATED_SOURCE:', _D84_REFUSED),
            ("the row is still the site D84 names", '    if row["name"] != name:', _D84_REFUSED),
            ("a row without a country is listed", '    if row["country"] is None:', _D84_REFUSED),
            (
                "the row holds the country D84 empties",
                '    if row["country"] != held:',
                _D84_REFUSED,
            ),
            (
                "a shown row is not planned",
                '    if row["scope_status"] != RETIRED:',
                _D84_REFUSED,
            ),
            (
                "a journal that does not end at the live value",
                "    if broken is not None:",
                "test_a_journal_that_does_not_end_at_the_live_value_refuses",
            ),
            ("a wave that has written is not re-planned", "    if written:", _D84_STOPPED),
            (
                "a row the read lost stops the plan",
                "        if site_id not in sites:",
                _D84_STOPPED,
            ),
            (
                "a delivered plan is never replaced",
                '    if (out / "PLAN.jsonl").exists():',
                _D84_FILES,
            ),
            (
                "an empty plan is not delivered",
                "    if not plan.changes:",
                "test_a_read_that_leaves_nothing_to_write_delivers_no_plan",
            ),
        )
    ),
]
CASES += D50_UNRETIRE_CASES

# ---------------- phase 8 close-out (2026-11-11): the owner list's sources, the listed-point run
#: Code gaps phase8-closeout#2 (every owner artefact a source or out of scope; the follow-ups a
#: source) and #3 (one named site's coordinates asked again). Every label starts with "p8 owner:"
#: or "p8 point:", so `mutation_sweep.py "p8 "` runs exactly these.
POINT_TESTS = "tests/remediation/test_fields_listed_point.py"
_P8_RUN_FILES = "test_a_file_deeper_in_a_run_or_of_a_run_of_a_similar_name_is_not_the_runs"
_P8_POINT_RUNS = "test_a_listed_point_run_is_found_and_read_after_every_other_run"
_P8_SAME_POINT = "test_a_record_at_another_records_point_is_open_until_it_moves"
_P8_OTHER_TEXT = "test_a_record_under_another_records_text_is_open_until_the_text_is_its_own"
_P8_NO_HERO = "test_a_record_without_a_hero_is_open_unless_image_none_lists_it"
_P8_RETIRED = "test_a_follow_up_of_a_retired_or_gone_site_is_closed"
_P8_UNCHECKED = "test_a_follow_up_without_a_check_stays_open_while_its_site_is_shown"
_P8_SOURCE = "test_the_follow_ups_are_a_source_whose_open_rows_are_listed"
_P8_MISSING = "test_missing_follow_ups_are_named_and_refused_when_final"
_P8_ASKABLE = "test_a_listed_point_must_be_askable"
_P8_POINT_RUN = "test_the_run_asks_the_point_of_the_listed_site_and_nothing_else"

P8_CASES: list[Case] = [
    # -- #2: which artefacts are a field run's own
    Case(
        "p8 owner: a file deeper in a run is not the run's",
        OWNER_FINAL,
        '        rel.startswith(f"fields/{run}/") and rel.count("/") - run.count("/") in (2, 3)',
        '        rel.startswith(f"fields/{run}/")',
        _P8_RUN_FILES,
        OWNER_FINAL_TESTS,
    ),
    Case(
        "p8 owner: a run of a similar name is another run",
        OWNER_FINAL,
        '        rel.startswith(f"fields/{run}/") and rel.count("/") - run.count("/") in (2, 3)',
        '        rel.startswith(f"fields/{run}") and rel.count("/") - run.count("/") in (2, 3)',
        _P8_RUN_FILES,
        OWNER_FINAL_TESTS,
    ),
    Case(
        "p8 owner: a listed-point run is a field run",
        OWNER_FINAL,
        '    before = (*FIELD_RUNS, *(f"{POINT_RUNS}/{label}" for label in labels))',
        "    before = FIELD_RUNS",
        _P8_POINT_RUNS,
        OWNER_FINAL_TESTS,
    ),
    Case(
        "p8 owner: a directory without RUN.json is no run",
        OWNER_FINAL,
        'sorted(p.parent.name for p in (root / "fields" / POINT_RUNS).glob(f"*/{R.RUN_FILE}"))',
        'sorted(p.name for p in (root / "fields" / POINT_RUNS).glob("*"))',
        _P8_POINT_RUNS,
        OWNER_FINAL_TESTS,
    ),
    Case(
        "p8 owner: the listed-point runs are built",
        OWNER_FINAL,
        "    for name in field_run_names(root):",
        "    for name in FIELD_RUNS:",
        _P8_POINT_RUNS,
        OWNER_FINAL_TESTS,
    ),
    # -- #2: the follow-ups
    Case(
        "p8 owner: a follow-up's point is compared as numbers",
        OWNER_FINAL,
        '    if float(site["lat"]) == float(other["lat"]) and float(site["lon"]) == float(other["lon"]):',
        '    if site["lat"] == other["lat"] and site["lon"] == other["lon"]:',
        _P8_SAME_POINT,
        OWNER_FINAL_TESTS,
    ),
    Case(
        "p8 owner: one moved coordinate is another point",
        OWNER_FINAL,
        '    if float(site["lat"]) == float(other["lat"]) and float(site["lon"]) == float(other["lon"]):',
        '    if float(site["lat"]) == float(other["lat"]) or float(site["lon"]) == float(other["lon"]):',
        _P8_SAME_POINT,
        OWNER_FINAL_TESTS,
    ),
    guard(
        "p8 owner: another record's text keeps the follow-up open",
        OWNER_FINAL,
        '    if str(site["description_start"] or "").startswith(DHAR_TICHITT_TEXT):',
        _P8_OTHER_TEXT,
        OWNER_FINAL_TESTS,
    ),
    Case(
        "p8 owner: image-none closes the picture follow-up",
        OWNER_FINAL,
        '    if site["hero"] is None and TOPIC_OF["image-none"].test(site) is None:',
        '    if site["hero"] is None:',
        _P8_NO_HERO,
        OWNER_FINAL_TESTS,
    ),
    Case(
        "p8 owner: a hero closes the picture follow-up",
        OWNER_FINAL,
        '    if site["hero"] is None and TOPIC_OF["image-none"].test(site) is None:',
        '    if TOPIC_OF["image-none"].test(site) is None:',
        _P8_NO_HERO,
        OWNER_FINAL_TESTS,
    ),
    Case(
        "p8 owner: a follow-up of a retired site is closed",
        OWNER_FINAL,
        '        if site is None or site["scope_status"] == RETIRED:\n            closed[site_id]',
        '        if site is None:\n            closed[site_id]',
        _P8_RETIRED,
        OWNER_FINAL_TESTS,
    ),
    guard(
        "p8 owner: a closed follow-up is not listed",
        OWNER_FINAL,
        "        if check is not None and left is None:",
        _P8_SAME_POINT,
        OWNER_FINAL_TESTS,
    ),
    Case(
        "p8 owner: a follow-up without a check stays open",
        OWNER_FINAL,
        "        left = FOLLOWUP_UNCHECKED if check is None else check.left(site, sites)",
        "        left = None if check is None else check.left(site, sites)",
        _P8_UNCHECKED,
        OWNER_FINAL_TESTS,
    ),
    Case(
        "p8 owner: the open follow-ups are rows of the list",
        OWNER_FINAL,
        "        rows += still\n",
        "",
        _P8_SOURCE,
        OWNER_FINAL_TESTS,
    ),
    Case(
        "p8 owner: missing follow-ups are a missing source",
        OWNER_FINAL,
        "        missing.append(FOLLOWUPS)",
        "        pass",
        _P8_MISSING,
        OWNER_FINAL_TESTS,
    ),
    # -- #3: which listed points are asked
    Case(
        "p8 point: an unknown site is refused",
        FIELDS / "population.py",
        "        if row is None:\n            refused.append(",
        "        if False:\n            refused.append(",
        _P8_ASKABLE,
        POINT_TESTS,
    ),
    Case(
        "p8 point: a retired site is refused",
        FIELDS / "population.py",
        '        elif row["scope_status"] == "retired":\n            refused.append(',
        "        elif False:\n            refused.append(",
        _P8_ASKABLE,
        POINT_TESTS,
    ),
    Case(
        "p8 point: another lane's sourced point is not asked",
        FIELDS / "population.py",
        '        elif field_kind(made_kinds(row, made, site), "coordinates") == SOURCED:',
        "        elif False:",
        _P8_ASKABLE,
        POINT_TESTS,
    ),
    Case(
        "p8 point: a kept point is not asked",
        FIELDS / "population.py",
        '        elif said and said[-1][1]["decision"] == A.KEEP:',
        "        elif False:",
        _P8_ASKABLE,
        POINT_TESTS,
    ),
    Case(
        "p8 point: the latest answer says whether a point was kept",
        FIELDS / "population.py",
        '        elif said and said[-1][1]["decision"] == A.KEEP:',
        '        elif said and said[0][1]["decision"] == A.KEEP:',
        "test_a_point_no_source_stands_behind_may_be_asked_again",
        POINT_TESTS,
    ),
    guard(
        "p8 point: a listed point that cannot be asked refuses",
        FIELDS / "population.py",
        "    if refused:",
        _P8_ASKABLE,
        POINT_TESTS,
    ),
    Case(
        "p8 point: the listed points are checked before the run is pinned",
        FIELDS / "population.py",
        "        check_listed_points(point.listed, stored_all, made, point.answers)",
        "        pass",
        "test_a_listed_point_a_source_stands_behind_refuses_before_anything_is_written",
        POINT_TESTS,
    ),
    # -- #3: what the run asks
    Case(
        "p8 point: a listed-point run asks the point, not the period",
        FIELDS / "population.py",
        "    point = reask if reask is not None and reask.why == WHY_LISTED_POINT else None",
        "    point = None",
        _P8_POINT_RUN,
        POINT_TESTS,
    ),
    Case(
        "p8 point: a site the list does not name is not asked",
        FIELDS / "population.py",
        "    if listed is None:\n        return {}\n    note = ",
        "    if False:\n        return {}\n    note = ",
        "test_a_site_the_list_does_not_name_is_not_asked",
        POINT_TESTS,
    ),
    Case(
        "p8 point: the latest answer is the lead",
        FIELDS / "population.py",
        "        run, latest = answers[-1]\n        said = ",
        "        run, latest = answers[0]\n        said = ",
        "test_the_latest_answer_about_the_point_is_shown_as_a_lead",
        POINT_TESTS,
    ),
    Case(
        "p8 point: the run records its reason",
        FIELDS / "population.py",
        '            **({"why": reask.why} if reask.why != WHY_READER_GAP else {}),',
        '            **({"why": WHY_D99} if reask.why == WHY_D99 else {}),',
        _P8_POINT_RUN,
        POINT_TESTS,
    ),
    guard(
        "p8 point: a listed-point run neither detects nor skips",
        FIELDS / "population.py",
        "    if point is not None and (point.detect or point.already):",
        "test_a_listed_point_run_neither_detects_nor_skips",
        POINT_TESTS,
    ),
    Case(
        "p8 point: --point needs its stage and its list",
        FIELDS / "population.py",
        "            if args.point and (\n                args.stage != R.RECHECK.stage\n",
        "            if False and (\n                args.stage != R.RECHECK.stage\n",
        "test_the_main_refuses_point_without_its_flags",
        POINT_TESTS,
    ),
    guard(
        "p8 point: the run is built where the owner list reads it",
        FIELDS / "population.py",
        "            if args.point and args.out.resolve().parent.name != POINT_RUNS:",
        "test_the_main_builds_a_listed_point_run_only_where_the_owner_list_reads_it",
        POINT_TESTS,
    ),
    # -- #3: the question and the write plan
    Case(
        "p8 point: the question names the reason to the agent",
        FIELDS / "handoff.py",
        '    "listed-point": "the stored point is asked once more',
        '    "listed-point-x": "the stored point is asked once more',
        "test_the_question_names_the_reason_to_the_agent",
        POINT_TESTS,
    ),
    Case(
        "p8 point: a sourced answer replaces a listed point",
        FIELDS / "plan.py",
        "    POP.WHY_LISTED_POINT: (POP.MINIMAX, None),\n",
        "",
        "test_a_sourced_point_replaces_the_listed_one",
        POINT_TESTS,
    ),
    Case(
        "p8 point: another lane's sourced point is never replaced",
        FIELDS / "plan.py",
        "    POP.WHY_LISTED_POINT: (POP.MINIMAX, None),",
        "    POP.WHY_LISTED_POINT: (POP.MINIMAX, None, POP.SOURCED),",
        "test_a_point_another_lane_sourced_since_is_not_replaced",
        POINT_TESTS,
    ),
]  # fmt: skip
CASES += P8_CASES


# ------------------------------------------------------------------------------ the mutation
class NeedleCount(ValueError):
    """The needle does not occur exactly once: the case cannot say which guard it removes."""

    def __init__(self, count: int) -> None:
        super().__init__(f"needle appears {count}x")
        self.count = count


def read(path: Path) -> str:
    """Read without newline translation, so a restored file is byte-identical."""
    with path.open(encoding="utf-8", newline="") as fh:
        return fh.read()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def line_ending(text: str) -> str:
    """The file's own line ending. A file that mixes two is refused rather than half-matched."""
    crlf = text.count("\r\n")
    if crlf and crlf != text.count("\n"):
        raise ValueError("the file mixes CRLF and LF line endings")
    return "\r\n" if crlf else "\n"


def mutate(text: str, old: str, new: str) -> str:
    """`text` with the one occurrence of `old` replaced by `new`, in the file's line endings.

    A checkout with `core.autocrlf=true` stores the same source with CRLF, where a needle spanning
    two lines would otherwise match nothing (measured: 3 of the delivered cases on this worktree).
    """
    eol = line_ending(text)
    needle, replacement = old.replace("\n", eol), new.replace("\n", eol)
    count = text.count(needle)
    if count != 1:
        raise NeedleCount(count)
    return text.replace(needle, replacement)


def compiles(source: str, path: Path) -> bool:
    try:
        ast.parse(source, filename=str(path))
    except SyntaxError:
        return False
    return True


# ------------------------------------------------------------------------------ the test runs
_OUTCOME = re.compile(
    r"^\S+?\.py::(?P<node>.+?) (?P<outcome>PASSED|FAILED|SKIPPED|ERROR|XFAIL|XPASS)\b", re.M
)


def outcomes(stdout: str) -> dict[str, list[str]]:
    """Per test *function* name, the outcomes pytest -v reported (one per parametrisation)."""
    got: dict[str, list[str]] = defaultdict(list)
    for match in _OUTCOME.finditer(stdout):
        name = match["node"].split("[", 1)[0].rsplit("::", 1)[-1]
        got[name].append(match["outcome"])
    return dict(got)


def run_tests(testfile: str, selector: str) -> tuple[int, str]:
    proc = subprocess.run(
        [PY, "-m", "pytest", testfile, "-v", "-p", "no:cacheprovider", "--timeout", "120"]
        + ["-k", selector],
        cwd=REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, proc.stdout + proc.stderr


def proven(results: Sequence[str]) -> bool:
    """The named test ran and passed on the unmutated file - every parametrisation of it."""
    return bool(results) and all(r == "PASSED" for r in results)


def fired(returncode: int, results: Sequence[str]) -> str:
    """FIRED only when pytest reports the named test FAILED; any other red is not a fire."""
    if returncode == 1 and "FAILED" in results and "ERROR" not in results:
        return FIRED
    if returncode == 0 and results and all(r in ("PASSED", "SKIPPED") for r in results):
        return SURVIVED
    return ERRORED


def exit_code(results: Iterable[str]) -> int:
    """0 only when every case fired; a skip, a survivor, an invalid or unproven case fails."""
    return 0 if all(r == FIRED for r in results) else 1


def baseline(cases: Sequence[Case]) -> dict[tuple[str, str], list[str]]:
    """Every named test, run once against the unmutated files."""
    by_file: dict[str, set[str]] = defaultdict(set)
    for case in cases:
        by_file[case.testfile].add(case.test)
    seen: dict[tuple[str, str], list[str]] = {}
    for testfile, names in sorted(by_file.items()):
        _, stdout = run_tests(testfile, " or ".join(sorted(names)))
        got = outcomes(stdout)
        for name in names:
            seen[(testfile, name)] = got.get(name, [])
    return seen


def main(cases: Sequence[Case] = CASES) -> int:
    paths = sorted({case.path for case in cases})
    originals = {p: read(p) for p in paths}
    hashes = {p: sha(p) for p in paths}
    rows: list[tuple[str, str, str, str]] = []
    try:
        base = baseline(cases)
        for case in cases:
            before = base[(case.testfile, case.test)]
            if not proven(before):
                rows.append(
                    (case.label, case.test, UNPROVEN, f"on the original: {before or 'not run'}")
                )
                continue
            text = originals[case.path]
            try:
                mutant = mutate(text, case.old, case.new)
            except NeedleCount as exc:
                rows.append((case.label, case.test, SKIPPED, str(exc)))
                continue
            if not compiles(mutant, case.path):
                rows.append((case.label, case.test, INVALID, "the mutant does not compile"))
                continue
            case.path.write_text(mutant, encoding="utf-8", newline="")
            try:
                returncode, stdout = run_tests(case.testfile, case.test)
            finally:
                case.path.write_text(originals[case.path], encoding="utf-8", newline="")
            after = outcomes(stdout).get(case.test, [])
            result = fired(returncode, after)
            rows.append((case.label, case.test, result, f"pytest exit {returncode}: {after}"))
    finally:
        for path in originals:
            assert sha(path) == hashes[path], f"{path} not restored"
    print(f"{'guard removed':<34} {'test asked to fail':<64} result")
    for label, test, result, detail in rows:
        print(f"{label:<34} {test:<64} {result} ({detail})")
    print()
    tally = {name: sum(1 for r in rows if r[2] == name) for name in (FIRED, SKIPPED, SURVIVED)}
    others = {name: sum(1 for r in rows if r[2] == name) for name in (INVALID, UNPROVEN, ERRORED)}
    print(
        f"cases: {len(rows)}  fired: {tally[FIRED]}  skipped: {tally[SKIPPED]}  "
        f"survived: {tally[SURVIVED]}  invalid: {others[INVALID]}  unproven: {others[UNPROVEN]}  "
        f"errored: {others[ERRORED]}"
    )
    failing = [f"{label} ({result})" for label, _, result, _ in rows if result != FIRED]
    if failing:
        print("NOT FIRED: " + ", ".join(failing))
    return exit_code(r[2] for r in rows)


if __name__ == "__main__":
    # `mutation_sweep.py [label substring ...]` runs the cases whose label holds any of them,
    # like the phase-3 sweep; no argument runs them all.
    wanted = [c for c in CASES if not sys.argv[1:] or any(a in c.label for a in sys.argv[1:])]
    if not wanted:
        sys.exit(f"no case label contains any of {sys.argv[1:]}")
    sys.exit(main(wanted))
