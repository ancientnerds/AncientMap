"""Lane WC's write (owner decision O5, 2026-09-26): the writer's group WC, the gate and the step's
acceptance - does a checked March text reach production only as the plan says, journalled, in steps,
and does the acceptance refuse anything else?

`phase4/write4.py` (group WC: `plan_wc`, `load_wc_plan`, the WC rules of `validate_rows`, guard 3's
clear tests and invariants 5-6), `output/remediation/tools/write_gate4.py --group WC --wc-plan` and
`output/remediation/tools/verify_writes4.py --lane p4wc`. The fake psql parses what it is sent
(`phase4_write_fixtures.FakeDb`), the fake production answers only read-only SELECTs
(`test_phase4_accept.FakeProduction`). The mutation cases are `WC_MUTATIONS`.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
for _path in (REPO / "output" / "remediation" / "tools", REPO / "scripts" / "remediation"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import lanes  # noqa: E402
import verify_writes4 as A  # noqa: E402
import write_gate4 as G  # noqa: E402
from mechanical import card_disclosure_exact as EXACT  # noqa: E402
from mechanical import field_prov as FIELD_PROV  # noqa: E402
from mechanical import teaser as TEASER  # noqa: E402
from phase4 import revert4 as R  # noqa: E402

from tests.remediation import phase4_write_fixtures as PFX  # noqa: E402
from tests.remediation import wc_fixtures as FX  # noqa: E402
from tests.remediation.phase4_write_fixtures import W4, M  # noqa: E402
from tests.remediation.test_phase4_accept import FakeProduction  # noqa: E402
from tests.remediation.test_phase4_write import _keep_reversal, _revert_set  # noqa: E402
from tests.remediation.wc_fixtures import WC4  # noqa: E402

UNCHANGED = "0e000000-0000-4000-8000-00000000000e"
TEXT_E = "The Tarxien Temples are an archaeological complex in Tarxien, Malta [1]."


def _rows() -> list[dict[str, Any]]:
    """A (lane L, trimmed), B (a March text without lane L's marking, kept: it gains the marking),
    C (lane L, cleared), E (kept byte for byte)."""
    text_b = "The Tarxien Temples are an archaeological complex in Tarxien, Malta."
    return [
        FX.row(FX.SITE_A, FX.TEXT_A, raw_data=FX.legacy_raw(FX.TEXT_A, title_es="Templos")),
        FX.row(FX.SITE_B, text_b, raw_data=None, name="Tarxien B"),
        FX.row(FX.SITE_C, "Giants built it in one night. It glows at dusk.",
               raw_data=FX.legacy_raw("Giants built it in one night. It glows at dusk.")),
        FX.row(UNCHANGED, TEXT_E, raw_data={
            M.CITATIONS_KEY: [{"n": 1, "url": FX.WIKI, "title": "Tarxien Temples - Wikipedia",
                               "domain": "en.wikipedia.org", "claim": "old"}],
            M.PROVENANCE_KEY: M.LegacyProvenance(desc_sha256=M.text_sha256(TEXT_E)).to_dict(),
        }),
    ]  # fmt: skip


def _answers() -> dict[str, str]:
    return {
        FX.SITE_A: FX.answer(FX.SITE_A, [
            FX.keep(1, FX.Q_COMPLEX),
            FX.trimmed(2, ", and they were built by giants", FX.Q_DATE),
            FX.keep(3, FX.Q_ZAMMIT),
        ]),
        FX.SITE_B: FX.answer(FX.SITE_B, [FX.keep(1, FX.Q_COMPLEX)]),
        FX.SITE_C: FX.answer(FX.SITE_C, [FX.drop(1), FX.drop(2)]),
        UNCHANGED: FX.answer(UNCHANGED, [
            FX.keep(1, FX.quote(FX.WIKI, "The Tarxien Temples are an archaeological complex")),
        ]),
    }  # fmt: skip


def _plan(tmp_path: Path) -> Path:
    return FX.build_run(tmp_path, _rows(), _answers())[1]


def _db(rows=None) -> PFX.FakeDb:
    return PFX.FakeDb(
        {
            row["id"]: PFX.Site(description=row["description"], raw_data=row["raw_data"])
            for row in (rows or _rows())
        }
    )


def _loaded(tmp_path: Path):
    batches, outcomes = W4.load_wc_plan([_plan(tmp_path)])
    (batch,) = batches
    return batch, outcomes


def _live(db: PFX.FakeDb) -> dict[str, dict[str, Any]]:
    return {
        site_id: {"description": site.description, "raw_data": site.raw_data}
        for site_id, site in db.sites.items()
    }


# ------------------------------------------------------------------------------ the plan
def test_each_checked_site_becomes_its_rows_kept_cleared_or_raw_data_alone(tmp_path: Path) -> None:
    batch, outcomes = _loaded(tmp_path)
    plan = W4.plan_wc(batch, outcomes=outcomes, live=_live(_db()))
    assert plan.batch_id == "p4wc-4001" and not plan.refusals
    rows = {(row.site_id, row.column): row for row in plan.rows}
    assert rows[(FX.SITE_A, "description")].test_id == W4.TEST_WC_DESCRIPTION
    assert rows[(FX.SITE_A, "raw_data")].test_id == W4.TEST_WC_RAW_DATA
    assert rows[(FX.SITE_C, "description")].new_value is None
    assert rows[(FX.SITE_C, "description")].test_id == W4.TEST_WC_DESCRIPTION_CLEAR
    assert rows[(FX.SITE_C, "raw_data")].new_value is None
    assert rows[(FX.SITE_C, "raw_data")].test_id == W4.TEST_WC_RAW_DATA_CLEAR
    assert (UNCHANGED, "description") not in rows
    assert rows[(UNCHANGED, "raw_data")].test_id == W4.TEST_WC_RAW_DATA
    new_a = json.loads(rows[(FX.SITE_A, "raw_data")].new_value)
    assert new_a["title_es"] == "Templos" and new_a[M.PROVENANCE_KEY]["lane"] == "L"
    assert json.loads(rows[(FX.SITE_B, "raw_data")].new_value)[M.PROVENANCE_KEY] == (
        M.LegacyProvenance(desc_sha256=M.text_sha256(TEXT_E)).to_dict()
    )
    assert all(row.change_key.startswith("phase4wc:") for row in plan.rows)
    assert rows[(FX.SITE_A, "raw_data")].evidence == outcomes[batch.batch_id][FX.SITE_A].evidence


def test_a_site_phase4_wrote_or_that_moved_since_its_check_is_refused_not_written(
    tmp_path: Path,
) -> None:
    batch, outcomes = _loaded(tmp_path)
    db = _db()
    db.sites[FX.SITE_A].raw_data = {M.PROVENANCE_KEY: {"lane": "W"}}
    db.sites[FX.SITE_B].description = "Someone edited this text."
    live = _live(db)
    del live[FX.SITE_C]
    plan = W4.plan_wc(batch, outcomes=outcomes, live=live)
    assert sorted((r.site_id, r.rule) for r in plan.refusals) == sorted(
        [
            (FX.SITE_A, W4.RULE_WRITTEN),
            (FX.SITE_B, W4.RULE_MOVED),
            (FX.SITE_C, W4.RULE_MOVED),
        ]
    )
    assert {row.site_id for row in plan.rows} == {UNCHANGED}


def _written(db: PFX.FakeDb, outcomes, batch) -> None:
    """Production as the batch's write leaves it: each site holds its outcome's pair."""
    for site_id, outcome in outcomes[batch.batch_id].items():
        db.sites[site_id].description = outcome.description
        db.sites[site_id].raw_data = outcome.raw_data


def test_a_written_site_a_later_lane_stamped_still_re_plans_to_its_rows(tmp_path: Path) -> None:
    """The review of 2026-09-26: lane WB writes `raw_data._card_provenance` into the sites WC
    wrote. Such a site still counts as written by this plan - its description and WC's three keys
    are the outcome's - so the written batch re-plans to exactly the rows it was written from."""
    batch, outcomes = _loaded(tmp_path)
    written = W4.plan_wc(batch, outcomes=outcomes, live=_live(_db()))
    db = _db()
    _written(db, outcomes, batch)
    db.sites[FX.SITE_A].raw_data = {**db.sites[FX.SITE_A].raw_data, "_card_provenance": {"v": 1}}
    again = W4.plan_wc(batch, outcomes=outcomes, live=_live(db))
    assert [r.change_key for r in again.rows] == [r.change_key for r in written.rows]
    assert not again.refusals
    # one of WC's own keys moved since: that is no longer this plan's text
    db.sites[FX.SITE_A].raw_data = {**db.sites[FX.SITE_A].raw_data, M.CITATIONS_KEY: []}
    moved = W4.plan_wc(batch, outcomes=outcomes, live=_live(db))
    assert [(r.site_id, r.rule) for r in moved.refusals] == [(FX.SITE_A, W4.RULE_MOVED)]


def test_a_site_not_written_yet_whose_other_raw_data_moved_is_planned_over_the_live_raw_data(
    tmp_path: Path,
) -> None:
    """2026-10-24 (the stale reads): before the write, the description and the description's own
    state in raw_data (WC's keys) must be the checked ones; a key of another lane that moved since
    (lane WB's `_card_provenance`) does not move the text the check answered. The site is planned
    over the live raw_data: the row's old value is what production holds now - the transaction
    holds it whole (guard 4) - and its new value keeps the other lane's key."""
    batch, outcomes = _loaded(tmp_path)
    db = _db()
    stamped = {**db.sites[FX.SITE_A].raw_data, "_card_provenance": {"v": 1}}
    db.sites[FX.SITE_A].raw_data = stamped
    plan = W4.plan_wc(batch, outcomes=outcomes, live=_live(db))
    assert not plan.refusals and plan.rebased == [FX.SITE_A]
    raw = next(r for r in plan.rows if (r.site_id, r.column) == (FX.SITE_A, "raw_data"))
    assert json.loads(raw.old_value) == stamped
    new = json.loads(raw.new_value)
    assert new.pop("_card_provenance") == {"v": 1}
    assert new == outcomes[batch.batch_id][FX.SITE_A].raw_data
    # the other rows are the plan's as before: only the moved site's raw_data row is another one
    plain = W4.plan_wc(batch, outcomes=outcomes, live=_live(_db()))
    assert {r.change_key for r in plain.rows} - {r.change_key for r in plan.rows} == {
        r.change_key for r in plain.rows if (r.site_id, r.column) == (FX.SITE_A, "raw_data")
    }
    # one of the description's own keys moved: refused, as before
    db.sites[FX.SITE_A].raw_data = {**stamped, M.CITATIONS_KEY: []}
    moved = W4.plan_wc(batch, outcomes=outcomes, live=_live(db))
    assert [(r.site_id, r.rule) for r in moved.refusals] == [(FX.SITE_A, W4.RULE_MOVED)]


def test_a_clear_whose_raw_data_another_lane_stamped_keeps_that_key(tmp_path: Path) -> None:
    """A cleared site loses WC's keys and nothing else: over a live raw_data another lane stamped,
    the clear row writes that raw_data less WC's keys (here lane WB's key and the March title)."""
    batch, outcomes = _loaded(tmp_path)
    db = _db()
    db.sites[FX.SITE_C].raw_data = {**db.sites[FX.SITE_C].raw_data, "_card_provenance": {"v": 1}}
    plan = W4.plan_wc(batch, outcomes=outcomes, live=_live(db))
    assert plan.rebased == [FX.SITE_C]
    raw = next(r for r in plan.rows if (r.site_id, r.column) == (FX.SITE_C, "raw_data"))
    assert raw.test_id == W4.TEST_WC_RAW_DATA_CLEAR
    assert json.loads(raw.new_value) == {"_card_provenance": {"v": 1}}


def test_a_written_site_a_later_write_superseded_re_plans_to_the_rows_it_was_written_from(
    tmp_path, capsys, monkeypatch
) -> None:
    """2026-10-24: the WN pilot wrote texts over sites the WC pilot and mass-02 had cleared
    (`p4wc-4325` over `p4wc-4003`), and the written batches could no longer re-plan - the cleared
    site was neither the outcome's nor the checked pair, so the re-plan refused it and the gate
    stopped (`sites_taken_back`: not reverted). A site the batch wrote (`wc_bases`) whose live
    state moved on is the batch's write: it re-plans to the rows it was written from; what came
    after is the acceptance's question. A site the batch wrote that is back at its checked state
    (taken back by `revert4 --site`) and that a later plan asks again is still that plan's."""
    plan = _plan(tmp_path)
    db = _db()
    assert G.main(_args(tmp_path, plan, "--apply"), runner=db) == 0
    _accept_step(tmp_path, capsys, monkeypatch, db)
    later_raw = {M.PROVENANCE_KEY: {"lane": "N"}, M.CITATIONS_KEY: [], WC4.CHECK_KEY: {"v": 2}}
    db.sites[FX.SITE_C].description = "A text a later lane wrote over the clear."
    db.sites[FX.SITE_C].raw_data = later_raw
    db.sites[FX.SITE_A].raw_data = {M.PROVENANCE_KEY: {"lane": "W"}}  # a Phase-4 re-target since
    written = (tmp_path / "apply" / "p4wc-4001" / W4.PLAN_FILE).read_bytes()
    assert G.main(_args(tmp_path, plan), runner=db) == 0
    assert "rows planned: 7 | refused by rule: {}" in capsys.readouterr().out
    assert (tmp_path / "apply" / "p4wc-4001" / W4.PLAN_FILE).read_bytes() == written
    # without the record of what the batch wrote, the same sites are refused as before
    batch, outcomes = _loaded(tmp_path / "fresh")
    bare = W4.plan_wc(batch, outcomes=outcomes, live=_live(db))
    assert sorted((r.site_id, r.rule) for r in bare.refusals) == sorted(
        [(FX.SITE_A, W4.RULE_WRITTEN), (FX.SITE_C, W4.RULE_MOVED)]
    )
    bases = G.wc_bases(tmp_path / "apply", ["p4wc-4001"], write_round=1)
    assert set(bases["p4wc-4001"]) == {FX.SITE_A, FX.SITE_B, FX.SITE_C, UNCHANGED}
    replanned = W4.plan_wc(batch, outcomes=outcomes, live=_live(db), bases=bases)
    assert not replanned.refusals and len(replanned.rows) == 7
    # back at its checked state and asked again by a later plan: the later plan's, as before
    reverted = _db()
    later = {**outcomes, "p4-4002": {FX.SITE_B: outcomes[batch.batch_id][FX.SITE_B]}}
    taken = W4.plan_wc(batch, outcomes=later, live=_live(reverted), bases=bases)
    assert [(r.site_id, r.rule) for r in taken.refusals] == [(FX.SITE_B, W4.RULE_TAKEN_OVER)]
    assert G.wc_bases(tmp_path / "apply", ["p4wc-4001"], write_round=2) == {}


def _between_read_and_write(db: PFX.FakeDb, write) -> Any:
    """The fake psql, with another lane's `write` landing right after the gate's live read - between
    the plan and the transaction."""

    def runner(sql: str, *, host: str) -> str:
        out = db(sql, host=host)
        if sql.startswith(G.WC_LIVE_READ):
            write(db)
        return out

    return runner


def test_concurrent_lanes_a_write_planned_over_one_lanes_key_survives_it_and_loses_no_later_one(
    tmp_path, capsys, monkeypatch
) -> None:
    """The concurrent-lane scenario of 2026-10-24. Lane WB stamps a site after its check: the gate
    plans the site over the live raw_data and writes it, WB's key kept. WB stamps it again after the
    write: the written batch re-plans to exactly the rows it was written from (`wc_bases`), the
    acceptance reads WB's write as a later lane. And a WB write that lands between the gate's read
    and the transaction is never overwritten: the preflight finds the row off its planned old value,
    the batch stops, nothing is written."""
    plan = _plan(tmp_path)
    db = _db()
    _stamp_card_provenance(db, FX.SITE_A)
    assert G.main(_args(tmp_path, plan, "--apply"), runner=db) == 0
    out = capsys.readouterr().out
    assert "refused by rule: {}" in out and "moved since the check" in out and ": 1 site(s)" in out
    assert db.sites[FX.SITE_A].raw_data["_card_provenance"] == {"v": 1}
    assert db.sites[FX.SITE_A].description == outcome_text(plan, FX.SITE_A)
    written = (tmp_path / "apply" / "p4wc-4001" / W4.PLAN_FILE).read_bytes()
    _accept_step(tmp_path, capsys, monkeypatch, db, "--allow-stamp", "wb-teaser-prov-%")
    db.sites[FX.SITE_A].raw_data = {**db.sites[FX.SITE_A].raw_data, "_card_provenance": {"v": 2}}
    assert G.main(_args(tmp_path, plan), runner=db) == 0
    out = capsys.readouterr().out
    assert "rows planned: 7 | refused by rule: {}" in out
    assert (tmp_path / "apply" / "p4wc-4001" / W4.PLAN_FILE).read_bytes() == written

    # a second root, the same plan: WB writes between the gate's read and the transaction
    plan2 = _plan(tmp_path / "second")
    db2 = _db()

    def wb_writes(target: PFX.FakeDb) -> None:
        site = target.sites[FX.SITE_A]
        site.raw_data = {**site.raw_data, "_card_provenance": {"v": 9}}

    args = ["--group", "WC", "--wc-plan", str(plan2), "--apply-root", str(tmp_path / "apply2")]
    code = G.main([*args, "--apply"], runner=_between_read_and_write(db2, wb_writes))
    out = capsys.readouterr().out
    assert code == 1 and "STOP at p4wc-4001" in out
    assert "the row no longer holds the planned old value" in out
    assert db2.sites[FX.SITE_A].raw_data["_card_provenance"] == {"v": 9}
    assert db2.sites[FX.SITE_A].description == FX.TEXT_A and not db2.journal
    assert (tmp_path / "apply2" / "p4wc-4001" / G.STOPPED_FILE).exists()


def outcome_text(plan: Path, site_id: str) -> str | None:
    """The description the plan's outcome for `site_id` leaves."""
    for record in lanes.read_jsonl(plan):
        for outcome in record["outcomes"]:
            if outcome["site_id"] == site_id:
                return outcome["description"]
    raise AssertionError(site_id)


def test_a_site_a_later_plan_asks_again_leaves_every_earlier_batch_that_did_not_write_it(
    tmp_path: Path,
) -> None:
    """The review of 2026-09-26: a site a written batch refused (moved since its check) is asked
    again by a later chunk. The later plan takes it over: the earlier batch refuses it
    (`asked-again-later`) unless that batch wrote it - so one site is planned by one batch."""
    batch, outcomes = _loaded(tmp_path)
    later = {**outcomes, "p4-4002": {FX.SITE_B: outcomes[batch.batch_id][FX.SITE_B]}}
    plan = W4.plan_wc(batch, outcomes=later, live=_live(_db()))
    assert [(r.site_id, r.rule) for r in plan.refusals] == [(FX.SITE_B, W4.RULE_TAKEN_OVER)]
    assert FX.SITE_B not in {row.site_id for row in plan.rows}
    db = _db()
    _written(db, outcomes, batch)
    kept = W4.plan_wc(batch, outcomes=later, live=_live(db))
    assert not kept.refusals and FX.SITE_B in {row.site_id for row in kept.rows}


def test_the_clear_of_a_null_raw_data_is_its_description_row_alone(tmp_path: Path) -> None:
    """12 of the 14 unclaimed texts had no raw_data (2026-09-26): their clear writes the
    description alone - a raw_data row NULL over NULL is no change, and the plan's rules refused
    the whole batch for it. A clear that drops a raw_data row it needs is refused."""
    text = "The Tarxien Temples are an archaeological complex in Tarxien, Malta."
    rows = [FX.row(FX.SITE_B, text, raw_data=None, name="Tarxien B")]
    path = FX.build_run(tmp_path, rows, {FX.SITE_B: FX.answer(FX.SITE_B, [FX.drop(1)])})[1]
    (batch,), outcomes = W4.load_wc_plan([path])
    plan = W4.plan_wc(batch, outcomes=outcomes, live=_live(_db(rows)))
    assert [(r.column, r.test_id, r.new_value) for r in plan.rows] == [
        ("description", W4.TEST_WC_DESCRIPTION_CLEAR, None)
    ]
    full = _rows_of(tmp_path / "full")
    without = [r for r in full if not (r.site_id == FX.SITE_C and r.column == "raw_data")]
    with pytest.raises(W4.W.WriteRefused, match="recorded marking"):
        W4.validate_rows(W4.Group.WC, without)


def test_an_outcome_for_another_text_than_the_plans_is_a_hole_not_a_refusal(
    tmp_path: Path,
) -> None:
    batch, outcomes = _loaded(tmp_path)
    own = outcomes[batch.batch_id]
    evidence = {**own[FX.SITE_A].evidence, "checked": "another text"}
    broken = {batch.batch_id: {**own, FX.SITE_A: WC4.WcOutcome(
        site_id=FX.SITE_A, description=own[FX.SITE_A].description,
        raw_data=own[FX.SITE_A].raw_data, evidence=evidence)}}  # fmt: skip
    with pytest.raises(W4.PlanInputError, match="no outcome for the text it was checked with"):
        W4.plan_wc(batch, outcomes=broken, live=_live(_db()))


def _rows_of(tmp_path: Path) -> list[W4.Row4]:
    batch, outcomes = _loaded(tmp_path)
    return W4.plan_wc(batch, outcomes=outcomes, live=_live(_db())).rows


def _full_provenance() -> dict[str, Any]:
    """A lane-W provenance that parses and hashes site B's checked text (TEXT_E)."""
    provenance = PFX.assembly().provenance
    return dataclasses.replace(provenance, desc_sha256=M.text_sha256(TEXT_E)).to_dict()


def _unmarked(raw_json: str) -> str:
    """A raw_data value without its `_description_provenance`."""
    return json.dumps({k: v for k, v in json.loads(raw_json).items() if k != M.PROVENANCE_KEY})


def _verification_edited(rows: list[W4.Row4], site_id: str, change) -> list[W4.Row4]:
    """Both rows of a site with one evidence whose verification record `change` edited."""
    out = []
    for row in rows:
        if row.site_id != site_id:
            out.append(row)
            continue
        evidence = json.loads(json.dumps(row.evidence))
        change(evidence[WC4.VERIFICATION_KEY])
        out.append(_remade(row, evidence=evidence))
    return out


def _remade(row: W4.Row4, **change: Any) -> W4.Row4:
    data = {**row.to_dict(), **change}
    data["change_key"] = W4.W.change_key(
        site_id=data["site_id"], table=data["table"], column=data["column"],
        old_value=data["old_value"], new_value=data["new_value"], test_id=data["test_id"],
        lane=W4.GROUP_FAMILY[W4.Group.WC],
    )  # fmt: skip
    return W4.Row4.from_dict(data)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda rows: [r for r in rows if not (r.site_id == FX.SITE_A and r.column == "raw_data")],
         "site-atomic"),
        (lambda rows: [_remade(r, test_id=W4.TEST_WC_RAW_DATA_CLEAR)
                       if r.site_id == FX.SITE_A and r.column == "raw_data" else r for r in rows],
         "site-atomic"),
        (lambda rows: [_remade(r, new_value=None)
                       if r.site_id == FX.SITE_A and r.column == "raw_data" else r for r in rows],
         "only a card clear or a WC clear writes NULL"),
        (lambda rows: [_remade(r, new_value=json.dumps({**json.loads(r.new_value), "title_es": "x"}))
                       if r.site_id == FX.SITE_A and r.column == "raw_data" else r for r in rows],
         "changes keys outside"),
        (lambda rows: [_remade(r, new_value=r.new_value + " More.")
                       if r.site_id == FX.SITE_A and r.column == "description" else r for r in rows],
         "not the evidence's transition"),
        (lambda rows: [_remade(r, new_value=json.dumps({**json.loads(r.new_value),
                                                        M.PROVENANCE_KEY: {"lane": "W"}}))
                       if r.site_id == FX.SITE_B and r.column == "raw_data" else r for r in rows],
         "provenance|lane W"),
        # a full provenance that parses and hashes the very text: only the lane refuses it
        (lambda rows: [_remade(r, new_value=json.dumps({**json.loads(r.new_value),
                                                        M.PROVENANCE_KEY: _full_provenance()}))
                       if r.site_id == FX.SITE_B and r.column == "raw_data" else r for r in rows],
         "a lane-W provenance beside a checked text"),
        (lambda rows: [_remade(r, new_value=json.dumps({**json.loads(r.new_value),
                                                        M.CITATIONS_KEY: []}))
                       if r.site_id == FX.SITE_B and r.column == "raw_data" else r for r in rows],
         "disagree"),
        (lambda rows: [_remade(r, test_id=W4.TEST_CARD_CLEAR) if r.column == "description"
                       and r.site_id == FX.SITE_C else r for r in rows],
         "is not a WC row"),
        # a March text's AI footnote dropped: every invariant holds, its disclosure does not (the
        # review of 2026-09-26)
        (lambda rows: [_remade(r, new_value=_unmarked(r.new_value))
                       if r.site_id == FX.SITE_A and r.column == "raw_data" else r for r in rows],
         "AI disclosure"),
        # ... nor does an evidence (of both rows) that records the March text as unclaimed
        (lambda rows: [_remade(r, **({"new_value": _unmarked(r.new_value)}
                                     if r.column == "raw_data" else {}), evidence={
                           **r.evidence, "marking": {**r.evidence["marking"], "old": "unclaimed"}})
                       if r.site_id == FX.SITE_A else r for r in rows],
         "recorded marking"),
        # the two rows of one site carry one evidence
        (lambda rows: [_remade(r, evidence={**r.evidence, "run": "another run"})
                       if r.site_id == FX.SITE_A and r.column == "raw_data" else r for r in rows],
         "not the evidence's transition"),
        # the verification (2026-09-27): a verifier that checked the site, a record that does not
        # hold, none at all - the pair holds every other invariant, and the plan refuses it
        (lambda rows: _verification_edited(rows, FX.SITE_A, lambda v: v["rounds"][0].update(
            answered_by="opus-check-wc-0001")), "checked this site"),
        (lambda rows: _verification_edited(rows, FX.SITE_A, lambda v: v.update(
            status="cleared")), "not what its rounds give"),
        (lambda rows: _verification_edited(rows, UNCHANGED, lambda v: v.update(rounds=[])),
         "not finished"),
        (lambda rows: _verification_edited(rows, FX.SITE_B, lambda v: v.clear()),
         "no verification record"),
    ],
)  # fmt: skip
def test_every_wc_plan_rule_refuses_a_broken_plan(tmp_path: Path, mutate, message) -> None:
    rows = _rows_of(tmp_path)
    W4.validate_rows(W4.Group.WC, rows)
    with pytest.raises((W4.W.WriteRefused, ValueError), match=message):
        W4.validate_rows(W4.Group.WC, mutate(rows))


def test_a_wc_plan_is_read_strictly(tmp_path: Path) -> None:
    path = _plan(tmp_path)
    (record,) = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    cases = [
        ({**record, "pass": "phase4-legacy"}, "not a lane-WC plan batch"),
        ({**record, "batch_id": "p4wc-4001"}, "is not a plan batch id"),
        ({**record, "outcomes": record["outcomes"][::-1]}, "not the batch's sites"),
    ]
    for broken, message in cases:
        path.write_text(json.dumps(broken) + "\n", encoding="utf-8")
        with pytest.raises((W4.PlanInputError, ValueError), match=message):
            W4.load_wc_plan([path])
    path.write_text(json.dumps(record) + "\n", encoding="utf-8")
    with pytest.raises(W4.PlanInputError, match="batch p4-4001 twice"):
        W4.load_wc_plan([path, path])
    twice = {**record, "sites": record["sites"] * 2, "outcomes": record["outcomes"] * 2}
    path.write_text(json.dumps(twice) + "\n", encoding="utf-8")
    with pytest.raises(W4.PlanInputError, match="listed twice"):
        W4.load_wc_plan([path])


# ------------------------------------------------------------------------------ the statement
#: The WC parts of the rendered transaction, pinned: guard 3's clear tests and invariants 5-6.
#: Invariants re-pinned 2026-09-27: invariant 5 also holds the check record's verified_sha256 (the
#: text the verifier confirmed) to the description's sha256. Re-pinned 2026-10-01: invariant 6 holds
#: the provenance to the lane the evidence's recorded marking calls for (L; N for a lane-WN text; the
#: old lane for a Phase-4 text of a site-list run) instead of to lane L alone; the cast of the old
#: raw_data is guarded to a raw_data row (executed on a real Postgres 16, `pg_throwaway_check.py`).
#: Re-pinned 2026-10-09 (lane E, `docs/procedures/SENTENCE_CHECK.md` section 14): invariant 5 reads the
#: enrichment record instead of the check record for a plan row whose evidence is an enrichment's, and
#: invariant 6 maps a Phase-4 text of that kind to lane E; both cases are CASEs on `p.evidence`. Executed on
#: a throwaway Postgres 16 on 2026-10-09 (`pg_throwaway_check.py`, `check_enrichment`: `ALL OK`).
#: Re-pinned 2026-11-12 (decision O23): invariant 5 exempts verified_sha256 - and only it - for a
#: check record that names the sampled judge's drops (`judged`) beside a plan row whose evidence
#: names O23 (`judge`), both with the decision's own text (COALESCE: a missing key exempts nothing).
#: The expression ran on Postgres in a read-only transaction over CTE rows (production's server,
#: no table read): plain 0, O23 0, a judged record without O23 evidence 1, O23 evidence without a
#: judged record 1, a desc_sha256 mismatch 1, another decision 1.
#: Re-pinned 2026-12-21 (decision O32): the same exemption for a record and an evidence that both name
#: O32 (lane WN, every text judged); the two must name the same decision. Run the same way over CTE
#: rows: plain, O23, O32 with and without drops 0; the record alone, the evidence alone, O32 beside
#: O23 either way, another decision, a desc_sha256 mismatch, an unjudged text of another sha 1 each.
#: Re-pinned 2026-12-22 (decision O34): invariant 6 holds the provenance of a row whose recorded marking
#: names a replaced text to lane N whatever the old marking is, and refuses such a row without a
#: description or without a provenance. Run the same way over CTE rows, 18 cases: every kind before the
#: change and each old marking replaced 0; a replaced text with the old lane, without a text, without a
#: provenance or with another text's hash, lane N without the record, and a clear beside keys 1 each.
WC_SQL_PINS = {
    "null_tests": "b9ac358501af4a6f50a803ac6d8f24565c5c1ebb85d4403bfdfc4975c8048ea3",
    "invariants": "25c655e75c4f17da068d82f4610ac8134e611115389f3891148d7ddecc1c7caf",
}


def test_the_wc_statement_lets_only_its_clears_write_null_and_checks_its_own_invariants() -> None:
    measured = {
        "null_tests": hashlib.sha256(W4._null_tests_sql(W4.Group.WC).encode()).hexdigest(),
        "invariants": hashlib.sha256("\n".join(W4._wc_invariants("wc write")).encode()).hexdigest(),
    }
    assert measured == WC_SQL_PINS
    assert W4._null_tests_sql(W4.Group.P5) == "p.test_id <> 'P5/card-clear'"


def test_a_wc_chunk_renders_its_invariants_in_place_of_invariant_3(tmp_path: Path) -> None:
    batch, outcomes = _loaded(tmp_path)
    plan = W4.plan_wc(batch, outcomes=outcomes, live=_live(_db()))
    sql = W4.render_apply(W4.chunk_for(plan))
    assert "p.test_id NOT IN ('WC/description-clear', 'WC/raw_data-clear')" in sql
    assert "-- invariant 5 (WC)" in sql and "-- invariant 6 (WC)" in sql
    assert "-- invariant 3 (P4, L)" not in sql
    assert "run stamp 'phase4wc:p4wc-4001:chunk-0001'" in sql


def test_a_wc_chunk_is_written_read_back_and_its_inverse_proven(tmp_path: Path) -> None:
    batch, outcomes = _loaded(tmp_path)
    db = _db()
    plan = W4.plan_wc(batch, outcomes=outcomes, live=_live(db))
    chunk = W4.chunk_for(plan)
    out = tmp_path / "apply" / plan.batch_id
    W4.write_plan_files(out, plan, chunk)
    rehearsed = W4.apply_chunk(chunk, out=out, rehearse=True, runner=db)
    assert rehearsed.ok and db.sites[FX.SITE_A].description == FX.TEXT_A and not db.journal
    outcome = W4.apply_chunk(chunk, out=out, rehearse=False, runner=db)
    assert outcome.ok and outcome.written == len(plan.rows)
    for site_id, result in outcomes[batch.batch_id].items():
        site = db.sites[site_id]
        assert (site.description, site.raw_data) == (result.description, result.raw_data)
        assert WC4.wc_problems(site.description, site.raw_data) == []
    assert {entry["run_stamp"] for entry in db.journal} == {"phase4wc:p4wc-4001:chunk-0001"}


def test_a_chunk_written_on_decision_o23_lands_without_the_judges_sentences(
    tmp_path: Path,
) -> None:
    """Decision O23: a chunk whose sampled judge failed is built again without the judge's WRONG
    sentence and written through the gate's own plan, transaction and read-back."""
    from wc import cli as C

    from tests.remediation.test_wc import _judgement

    run, plan_path = FX.build_run(tmp_path, _rows(), _answers(), pilot=False)
    finals = C._finals(run)
    handoff = tmp_path / "handoff" / "sample"
    C.cmd_judge_export(run, handoff, batch_size=5, sample=len(finals), seed=1)
    answers = {}
    for label, final in finals.items():
        kept, dropped = C._judge_counts(final)
        verdicts = ["SUPPORTED"] * kept
        if label == FX.SITE_A:
            verdicts[-1] = "WRONG"
        answers[label] = _judgement(label, verdicts, ["DROP_OK"] * dropped)
    FX.record_answers(handoff, answers, by="opus-judge")
    assert C.cmd_judge_import(run, handoff, client=FX.FakeClient(), pace=0.0)["passed"] is False
    C.cmd_judge_drops(run, apply=True)
    C.cmd_build(run, first_batch=WC4.FIRST_BATCH)
    (batch,), outcomes = W4.load_wc_plan([plan_path])
    db = _db()
    plan = W4.plan_wc(batch, outcomes=outcomes, live=_live(db))
    assert not plan.refusals
    chunk = W4.chunk_for(plan)
    out = tmp_path / "apply" / plan.batch_id
    W4.write_plan_files(out, plan, chunk)
    assert W4.apply_chunk(chunk, out=out, rehearse=False, runner=db).ok
    site = db.sites[FX.SITE_A]
    check = site.raw_data[WC4.CHECK_KEY]
    assert check[WC4.JUDGED_KEY] == {"decision": WC4.O23_DECISION, "dropped": [3]}
    assert (
        "Zammit" not in site.description and WC4.wc_problems(site.description, site.raw_data) == []
    )
    # the evidence of every journal row of the run names the decision
    assert {row.evidence[WC4.JUDGE_KEY]["decision"] for row in plan.rows} == {WC4.O23_DECISION}
    assert len(db.journal) == len(plan.rows)


def test_the_transaction_refuses_a_check_record_that_names_another_verified_text(
    tmp_path: Path,
) -> None:
    """2026-09-27: invariant 5 holds the check record's verified_sha256 to the description's too.
    The plan refuses such a row first (and `render_apply` asks the plan's rules again); the
    transaction refuses it even so - here, a rendered statement edited after its rendering."""
    rows = _rows_of(tmp_path)

    def unverified(row: W4.Row4) -> W4.Row4:
        raw = json.loads(row.new_value)
        raw[WC4.CHECK_KEY]["verified_sha256"] = "a" * 64
        return _remade(row, new_value=json.dumps(raw))

    edited = [unverified(r) if r.site_id == FX.SITE_A and r.column == "raw_data" else r
              for r in rows]  # fmt: skip
    with pytest.raises(W4.W.WriteRefused, match="not the one its verifier confirmed"):
        W4.validate_rows(W4.Group.WC, edited)
    batch, outcomes = _loaded(tmp_path / "again")
    chunk = W4.chunk_for(W4.plan_wc(batch, outcomes=outcomes, live=_live(_db())))
    sql = W4.render_apply(chunk, rehearse=True)
    verified = outcomes[batch.batch_id][FX.SITE_A].raw_data[WC4.CHECK_KEY]["verified_sha256"]
    marker = f'"verified_sha256": "{verified}"'
    assert sql.count(marker) == 1
    db = _db()
    with pytest.raises(PFX.PsqlError, match="invariant 5"):
        db(sql.replace(marker, '"verified_sha256": "' + "a" * 64 + '"'), host="test")
    assert db.sites[FX.SITE_A].description == FX.TEXT_A and not db.journal


def test_the_read_back_holds_a_wc_site_to_the_lanes_invariants(tmp_path: Path) -> None:
    rows = _rows_of(tmp_path)
    by_site = [row for row in rows if row.site_id == FX.SITE_A]
    stored = {
        "id": FX.SITE_A,
        "description": by_site[0].new_value,
        "raw_data": json.loads(by_site[1].new_value),
    }
    assert W4.invariant_problems(stored, by_site) == []
    stored["description"] += " Edited."
    assert any("desc_sha256" in p for p in W4.invariant_problems(stored, by_site))


# ------------------------------------------------------------------------------ the gate
def _args(tmp_path: Path, plan: Path, *extra: str) -> list[str]:
    return ["--group", "WC", "--wc-plan", str(plan), "--apply-root", str(tmp_path / "apply"),
            *extra]  # fmt: skip


def _production(db: PFX.FakeDb, lane_plan: Path) -> FakeProduction:
    """What production holds after the fake psql's writes, as the acceptance reads it: the
    journal with each row's evidence (from the lane plan the rows were written from)."""
    evidence = {row["change_key"]: row["evidence"] for row in lanes.read_jsonl(lane_plan)}
    journal = [
        {**{k: entry[k] for k in ("id", "table_name", "column_name", "row_pk", "old_value",
                                  "new_value", "run_stamp", "change_key")},
         "evidence": evidence.get(entry["change_key"].removesuffix("-rollback"))}
        for entry in db.journal
    ]  # fmt: skip
    return FakeProduction(
        journal=journal,
        sites={
            site_id: {
                "description": site.description,
                "raw_data": site.raw_data,
                "card_description": site.card,
                "has_card_row": site.card_row,
            }
            for site_id, site in db.sites.items()
        },
    )


def _accept_output(tmp_path, capsys, monkeypatch, production: FakeProduction, *extra: str) -> str:
    monkeypatch.setattr(A.lanes, "psql", lambda sql, host: production(sql))
    lane_plan = tmp_path / "apply" / G.LANE_PLAN_FILE
    code = A.main(["--lane", "p4wc", "--plan", str(lane_plan), *extra])
    out = capsys.readouterr().out
    assert out.strip().endswith(f"ACCEPT_EXIT={code}")
    return out


def test_wc_is_planned_written_in_a_step_and_accepted_on_its_own_lane(
    tmp_path, capsys, monkeypatch
) -> None:
    plan = _plan(tmp_path)
    db = _db()
    assert G.main(_args(tmp_path, plan), runner=db) == 0
    out = capsys.readouterr().out
    assert G.WC_UNSCOPED in out and "live description and raw_data: 4 of 4" in out
    assert "rows planned: 7 | refused by rule: {}" in out and "dry run, nothing is sent" in out
    assert G.main(_args(tmp_path, plan, "--rehearse"), runner=db) == 0
    assert not db.journal and db.sites[FX.SITE_A].description == FX.TEXT_A
    assert G.main(_args(tmp_path, plan, "--apply", "--step", "100"), runner=db) == 0
    out = capsys.readouterr().out
    assert "STEP COMPLETE: 4 site(s) written in 1 batch(es)" in out
    assert f"{G.VERIFY_TOOL} --lane p4wc --plan" in out and "--run" not in out.split("STEP")[-1]
    step = json.loads((tmp_path / "apply" / G.STEP_FILE).read_text(encoding="utf-8"))
    assert (step["lane"], step["stamps"]) == ("p4wc", ["phase4wc:p4wc-4001:chunk-0001"])
    assert db.sites[FX.SITE_C].description is None and db.sites[FX.SITE_C].raw_data is None

    lane_plan = tmp_path / "apply" / G.LANE_PLAN_FILE
    output = _accept_output(tmp_path, capsys, monkeypatch, _production(db, lane_plan))
    assert "RESULT: 0 deviation(s)" in output
    assert "re-checked 4 written site(s) against their journal evidence" in output
    log = tmp_path / "accept-1.log"
    log.write_text(output, encoding="utf-8")
    assert G.main(["--group", "WC", "--apply-root", str(tmp_path / "apply"),
                   "--accept", str(log)], runner=db) == 0  # fmt: skip
    assert "ACCEPTED step 1" in capsys.readouterr().out
    assert G.main(_args(tmp_path, plan, "--apply"), runner=db) == 0
    assert "done: no open batch left to write" in capsys.readouterr().out


def test_the_acceptance_refuses_a_text_that_is_not_what_the_evidence_composes(
    tmp_path, capsys, monkeypatch
) -> None:
    plan = _plan(tmp_path)
    db = _db()
    assert G.main(_args(tmp_path, plan, "--apply"), runner=db) == 0
    capsys.readouterr()
    production = _production(db, tmp_path / "apply" / G.LANE_PLAN_FILE)
    for entry in production.journal:
        if entry["row_pk"] == FX.SITE_A:
            sentences = entry["evidence"]["sentences"]
            entry["evidence"] = {
                **entry["evidence"],
                "sentences": [
                    {**sentences[0], "sentence": "The Tarxien Temples are in Gozo."},
                    *sentences[1:],
                ],
            }
    output = _accept_output(tmp_path, capsys, monkeypatch, production)
    assert f"EVIDENCE {FX.SITE_A}: the description is not what the journal evidence composes" in (
        output
    )  # fmt: skip
    assert "ACCEPT_EXIT=1" in output


def test_the_acceptance_refuses_a_journal_evidence_whose_verification_does_not_hold(
    tmp_path, capsys, monkeypatch
) -> None:
    """2026-09-27: the acceptance re-checks the verification from the journal alone - here a
    verifier that checked the site, recorded in both rows' evidence."""
    plan = _plan(tmp_path)
    db = _db()
    assert G.main(_args(tmp_path, plan, "--apply"), runner=db) == 0
    capsys.readouterr()
    production = _production(db, tmp_path / "apply" / G.LANE_PLAN_FILE)
    for entry in production.journal:
        if entry["row_pk"] == FX.SITE_A:
            evidence = json.loads(json.dumps(entry["evidence"]))
            evidence[WC4.VERIFICATION_KEY]["rounds"][0]["answered_by"] = "opus-check-wc-0001"
            entry["evidence"] = evidence
    output = _accept_output(tmp_path, capsys, monkeypatch, production)
    assert f"EVIDENCE {FX.SITE_A}: the verifier opus-check-wc-0001 checked this site" in output
    assert "ACCEPT_EXIT=1" in output


def test_the_acceptance_holds_a_written_site_to_the_wc_invariants(tmp_path, monkeypatch) -> None:
    plan = _plan(tmp_path)
    db = _db()
    assert G.main(_args(tmp_path, plan, "--apply"), runner=db) == 0
    production = _production(db, tmp_path / "apply" / G.LANE_PLAN_FILE)
    rows = production.sites
    rows[FX.SITE_B]["raw_data"] = {**rows[FX.SITE_B]["raw_data"], M.CITATIONS_KEY: []}
    read = A.read_production(
        sorted(rows), stamp_like="phase4wc:%", columns=A.LANE_COLUMNS["p4wc"], run=production
    )
    carried = {("unified_sites", "raw_data", site) for site in rows}
    found = A.invariant_deviations(lane="p4wc", carried=carried, production=read)
    assert any(f"INVARIANT {FX.SITE_B}" in line and "disagree" in line for line in found)


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--group", "WC", "--run", "pilot"], "lane WC plans from its own plans"),
        (["--group", "WC"], "--wc-plan: lane WC plans from"),
        (["--group", "L", "--wc-plan", "x"], "only lane WC plans from it"),
    ],
)
def test_wc_plans_from_its_own_plans_only(tmp_path, capsys, args, message) -> None:
    assert G.main([*args, "--apply-root", str(tmp_path / "apply")], runner=_db()) == 1
    assert message in capsys.readouterr().err


def test_the_gate_writes_no_wc_plan_before_a_passed_pilot_heads_the_named_plans(
    tmp_path, capsys
) -> None:
    """The review of 2026-09-26: nothing tied a mass plan to a passed pilot. The first plan named
    is a pilot run's whose judge passed, and every pilot named passed: a chunk alone, a pilot not
    judged and a failed pilot plan nothing."""
    chunk = FX.build_run(tmp_path / "chunk", _rows(), _answers(), name="wc-chunk", pilot=False)[1]
    assert G.main(_args(tmp_path, chunk), runner=_db()) == 1
    assert "is not a pilot" in capsys.readouterr().err
    unjudged = FX.build_run(tmp_path / "unjudged", _rows(), _answers(), name="wc-u", judged=False)
    assert G.main(_args(tmp_path, unjudged[1]), runner=_db()) == 1
    assert "was not judged" in capsys.readouterr().err
    pilot_run, pilot = FX.build_run(tmp_path / "pilot", _rows(), _answers(), name="wc-pilot")
    result = pilot_run / "judge" / "RESULT.json"
    passed = result.read_text(encoding="utf-8")
    result.write_text(passed.replace('"passed": true', '"passed": false'), encoding="utf-8")
    assert G.main(_args(tmp_path, pilot), runner=_db()) == 1
    assert "did not pass" in capsys.readouterr().err
    result.write_text(passed, encoding="utf-8")
    assert G.main(_args(tmp_path, pilot), runner=_db()) == 0
    assert "pilot passed: " in capsys.readouterr().out
    assert not (tmp_path / "apply" / "p4wc-4002").exists()


def test_the_gate_refuses_a_plan_whose_sites_lack_a_passed_verification(tmp_path, capsys) -> None:
    """2026-09-27: every site's text is verified before the build. A plan built before the verify
    stage (no verification in its evidence) and a plan whose verification record does not hold
    (here: a verifier that checked the site) are refused whole, before anything is planned."""
    path = _plan(tmp_path)
    (record,) = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    unverified = json.loads(json.dumps(record))
    del unverified["outcomes"][0]["evidence"][WC4.VERIFICATION_KEY]
    path.write_text(json.dumps(unverified) + "\n", encoding="utf-8")
    with pytest.raises(W4.PlanInputError, match="carries no verification"):
        W4.load_wc_plan([path])
    dependent = json.loads(json.dumps(record))
    rounds = dependent["outcomes"][0]["evidence"][WC4.VERIFICATION_KEY]["rounds"]
    rounds[0]["answered_by"] = "opus-check-wc-0001"
    path.write_text(json.dumps(dependent) + "\n", encoding="utf-8")
    with pytest.raises(W4.PlanInputError, match="did not pass its verification.*checked this site"):
        W4.load_wc_plan([path])
    run = path.parent  # the judge judged the plan as built; rewrite its tie to reach the loader
    result = json.loads((run / "judge" / "RESULT.json").read_text(encoding="utf-8"))
    result["plan_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    (run / "judge" / "RESULT.json").write_text(json.dumps(result), encoding="utf-8")
    assert G.main(_args(tmp_path, path), runner=_db()) == 1
    assert "did not pass its verification" in capsys.readouterr().err
    assert not (tmp_path / "apply" / "p4wc-4001").exists()


def test_the_gate_writes_a_pilot_plan_only_as_its_judge_judged_it(tmp_path, capsys) -> None:
    """The judge measures the text after the verification; its RESULT.json names the plan it
    judged (`plan_sha256`). A plan built again afterwards - other answers, another verification -
    is not the judged one, and the gate plans nothing."""
    run, plan = FX.build_run(tmp_path / "pilot", _rows(), _answers(), name="wc-pilot")
    result = json.loads((run / "judge" / "RESULT.json").read_text(encoding="utf-8"))
    assert result["plan_sha256"] == hashlib.sha256(plan.read_bytes()).hexdigest()
    original = plan.read_bytes()
    plan.write_bytes(original + b"\n")
    assert G.main(_args(tmp_path, plan), runner=_db()) == 1
    assert "not the plan the pilot's judge judged" in capsys.readouterr().err
    plan.write_bytes(original)
    assert G.main(_args(tmp_path, plan), runner=_db()) == 0


def test_wc_refuses_an_apply_root_holding_batches_of_a_plan_not_named(tmp_path, capsys) -> None:
    plan = _plan(tmp_path)
    (tmp_path / "apply" / "p4wc-4999").mkdir(parents=True)
    assert G.main(_args(tmp_path, plan), runner=_db()) == 1
    err = capsys.readouterr().err
    assert "['p4wc-4999']" in err and "not named here" in err


def test_a_site_that_moved_is_refused_at_the_plan_and_the_rest_is_written(tmp_path, capsys) -> None:
    plan = _plan(tmp_path)
    db = _db()
    db.sites[FX.SITE_B].description = "Edited since the check."
    assert G.main(_args(tmp_path, plan, "--apply"), runner=db) == 0
    out = capsys.readouterr().out
    assert "refused by rule: {'moved-since-check': 1}" in out
    assert db.sites[FX.SITE_B].description == "Edited since the check."
    assert db.sites[FX.SITE_C].description is None


#: Lane WB's provenance stamp (`mechanical/teaser.py`, `wb-teaser-prov-sNNN`): the later lane that
#: writes `raw_data._card_provenance` into the sites WC made final.
WB_STAMP = "wb-teaser-prov-s001"


def _stamp_card_provenance(db: PFX.FakeDb, site_id: str) -> None:
    """Lane WB's write of one site's `raw_data`, journalled as its lane journals it."""
    site = db.sites[site_id]
    old, new = site.raw_data, {**site.raw_data, "_card_provenance": {"v": 1}}
    site.raw_data = new
    db.journal.append({
        "id": len(db.journal) + 1, "run_stamp": WB_STAMP, "change_key": f"{WB_STAMP}:{site_id}",
        "table_name": "unified_sites", "column_name": "raw_data", "row_pk": site_id,
        "old_value": json.dumps(old), "new_value": json.dumps(new),
        "test_id": "WB/card-provenance", "site_id_ref": site_id,
    })  # fmt: skip


def _accept_step(tmp_path, capsys, monkeypatch, db, *extra: str) -> str:
    """The pending step's acceptance: its output, then `--accept` on it (which must accept)."""
    capsys.readouterr()
    lane_plan = tmp_path / "apply" / G.LANE_PLAN_FILE
    output = _accept_output(tmp_path, capsys, monkeypatch, _production(db, lane_plan), *extra)
    log = tmp_path / f"accept-{len(list(tmp_path.glob('accept-*.log'))) + 1}.log"
    log.write_text(output, encoding="utf-8")
    assert G.main(["--group", "WC", "--apply-root", str(tmp_path / "apply"),
                   "--accept", str(log)], runner=db) == 0, output  # fmt: skip
    capsys.readouterr()
    return output


def test_a_site_a_later_lane_stamped_is_accepted_when_the_step_names_that_lane(
    tmp_path, capsys, monkeypatch
) -> None:
    """The review of 2026-09-26: after WB stamps a WC-written site, the gate still re-plans the
    written batch (no refusal, no `sites_taken_back` stop), and the acceptance reads WB's write as
    a later lane the operator names (`--allow-stamp 'wb-teaser-prov-%'`, the runbook's accept
    command) - without it, as CHANGED LATER."""
    plan = _plan(tmp_path)
    db = _db()
    assert G.main(_args(tmp_path, plan, "--apply"), runner=db) == 0
    capsys.readouterr()
    _stamp_card_provenance(db, FX.SITE_A)
    assert G.main(_args(tmp_path, plan), runner=db) == 0
    assert "rows planned: 7 | refused by rule: {}" in capsys.readouterr().out
    lane_plan = tmp_path / "apply" / G.LANE_PLAN_FILE
    plain = _accept_output(tmp_path, capsys, monkeypatch, _production(db, lane_plan))
    assert f"CHANGED LATER {FX.SITE_A} unified_sites.raw_data" in plain
    assert "ACCEPT_EXIT=1" in plain
    output = _accept_step(tmp_path, capsys, monkeypatch, db, "--allow-stamp", "wb-teaser-prov-%")
    assert "RESULT: 0 deviation(s)" in output and "superseded by wb-teaser-prov-%: 1" in output
    assert "re-checked 4 written site(s)" in output


def _read_rows(db: PFX.FakeDb) -> list[dict[str, Any]]:
    """A fresh read of the fake production, in the read's shape."""
    names = {row["id"]: row["name"] for row in _rows()}
    return [
        FX.row(site_id, site.description, raw_data=site.raw_data, name=names[site_id])
        for site_id, site in db.sites.items()
    ]


def test_a_site_a_written_plan_refused_is_written_by_the_later_plan_that_asks_it_again(
    tmp_path, capsys, monkeypatch
) -> None:
    """The review of 2026-09-26: the pilot's gate refused a site that moved since its check; the
    next chunk, read afresh, asks it again, and the gate - naming every plan, the pilot's
    included - lets the later plan take it over instead of refusing the run as 'listed twice'."""
    pilot = FX.build_run(tmp_path / "pilot", _rows(), _answers())[1]
    db = _db()
    db.sites[FX.SITE_B].description = "The Tarxien Temples lie in the town of Tarxien in Malta."
    assert G.main(_args(tmp_path, pilot, "--apply"), runner=db) == 0
    assert "refused by rule: {'moved-since-check': 1}" in capsys.readouterr().out
    _accept_step(tmp_path, capsys, monkeypatch, db)
    run, mass = FX.build_run(tmp_path / "mass", _read_rows(db),
                             {FX.SITE_B: FX.answer(FX.SITE_B, [FX.drop(1)])},
                             first_batch=4002, name="wc-mass", pilot=False)  # fmt: skip
    assert list(json.loads((run / "POPULATION.json").read_text("utf-8"))["listed"]) == [
        "checked-before", "no-description"
    ]  # fmt: skip
    both = ["--group", "WC", "--wc-plan", str(pilot), "--wc-plan", str(mass),
            "--apply-root", str(tmp_path / "apply")]  # fmt: skip
    assert G.main(both, runner=db) == 0
    assert "refused by rule: {'asked-again-later': 1}" in capsys.readouterr().out
    assert G.main([*both, "--apply"], runner=db) == 0
    assert db.sites[FX.SITE_B].description is None
    output = _accept_step(tmp_path, capsys, monkeypatch, db)
    assert "RESULT: 0 deviation(s)" in output


def test_one_site_planned_by_two_batches_stops_the_gate_before_anything_is_rendered(
    tmp_path, capsys
) -> None:
    """Two chunks read before either was written (the runbook's `--after` left out) can both plan
    one site: here two identical clears, which each batch reads as its own write. The gate names
    the site and renders nothing."""
    first = FX.build_run(tmp_path / "one", _rows(), _answers(), name="wc-one")[1]
    second = FX.build_run(tmp_path / "two", _rows(), _answers(), first_batch=4002,
                          name="wc-two", pilot=False)[1]  # fmt: skip
    db = _db()
    assert G.main(_args(tmp_path, first, "--apply"), runner=db) == 0
    capsys.readouterr()
    both = ["--group", "WC", "--wc-plan", str(first), "--wc-plan", str(second),
            "--apply-root", str(tmp_path / "apply")]  # fmt: skip
    assert G.main(both, runner=db) == 1
    captured = capsys.readouterr()
    assert f"{FX.SITE_C} is planned by p4wc-4001 and p4wc-4002" in captured.err
    assert not (tmp_path / "apply" / "p4wc-4002").exists()


# ------------------------------------------------------------------------------ the registry
def test_the_write_script_allows_the_later_raw_data_lanes_and_no_other() -> None:
    """`orchestration/wc_write.sh`: the lanes that move their own `raw_data` key after a WC write are
    named to the acceptance by the stamps their code makes; a text, card or period lane is not."""
    script = REPO / "output" / "remediation" / "orchestration" / "wc_write.sh"
    allowed = re.findall(r"--allow-stamp (\S+?)[\s\"]", script.read_text(encoding="utf-8"))
    later = [
        TEASER.teaser_lane("prov", 51),
        EXACT.exact_lane(1),
        FIELD_PROV.prov_lane("period", "2026-12-21", 1),
        FIELD_PROV.prov_lane("coord", "2026-12-21b", 12),
    ]
    for lane in later:
        assert any(G.like_matches(p, lane.run_stamp) for p in allowed), lane.run_stamp
    for stamp in (
        "phase4wc:p4wc-4300:chunk-0001",
        "wb-teaser-card-s051",
        "2026-12-21_period-fix-s001",
    ):
        assert not any(G.like_matches(p, stamp) for p in allowed), stamp


def test_the_wc_lane_is_registered_from_the_writers_own_table() -> None:
    lane = lanes.lane("p4wc")
    assert (lane.family, lane.stamp_like) == ("phase4wc", "phase4wc:p4wc-%")
    assert lane.apply_root.name == "_write_apply_p4wc"
    assert R.check_pattern("phase4wc:%") == "phase4wc:%"
    assert "phase4wc:" in R.FAMILIES


# ------------------------------------------------------------------------------ the way back
def test_revert4_takes_a_written_wc_chunk_back_the_cleared_site_included(tmp_path: Path) -> None:
    """The undo of a WC step is `revert4.py --stamp-like 'phase4wc:...'` (or `--site <id>` for one
    site): its set query takes exactly the step's journalled rows, and the reversal it journals puts
    every site back to the text and raw_data it was checked with - a cleared site's NULLs too."""
    batch, outcomes = _loaded(tmp_path)
    db = _db()
    plan = W4.plan_wc(batch, outcomes=outcomes, live=_live(db))
    chunk = W4.chunk_for(plan)
    out = tmp_path / "apply" / plan.batch_id
    W4.write_plan_files(out, plan, chunk)
    assert W4.apply_chunk(chunk, out=out, rehearse=False, runner=db).ok
    assert db.sites[FX.SITE_C].description is None and db.sites[FX.SITE_C].raw_data is None
    journal = list(db.journal)
    assert _revert_set(R.render_revert("phase4wc:%"), journal) == [e["id"] for e in journal]
    of_c = [e["id"] for e in journal if e["site_id_ref"] == FX.SITE_C]
    assert len(of_c) == 2
    assert _revert_set(R.render_revert(chunk.stamp, site=FX.SITE_C), journal) == of_c
    _keep_reversal(db, chunk)
    for row in _rows():
        site = db.sites[row["id"]]
        assert (site.description, site.raw_data) == (row["description"], row["raw_data"])
    assert _revert_set(R.render_revert("phase4wc:%"), db.journal) == []
