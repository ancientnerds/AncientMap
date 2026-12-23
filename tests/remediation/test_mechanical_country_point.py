"""Does a `country-point-<wave>` lane move Flevum and Narona to their confirmed country and point,
and nothing else, and only while the evidence and the live row still say what the pin says?

`country_point.evidence_for` proves each pin from the wd5 run's own files (fixtures here, in their
shape), `classify` decides the live row, and the lane (`identity_lanes.country_point_lane`) carries
the two invariants, whose predicates run in SQLite. Nothing here opens a socket or a database.
"""

from __future__ import annotations

import copy
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
for _p in (REPO, REPO / "scripts" / "remediation"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from mechanical import apply as A  # noqa: E402
from mechanical import country_point as C  # noqa: E402
from mechanical import identity_lanes as IL  # noqa: E402
from mechanical import lane as L  # noqa: E402
from mechanical import plan as P  # noqa: E402

FLEVUM = "edfde098-e28e-4206-83d9-bb2846ba735d"
NARONA = "4f616866-4a3f-4754-9855-193df8e63fdc"
LANE = IL.country_point_lane("2026-12-21")
PINS = IL.COUNTRY_POINT_SITES
KM = {"Netherlands": 0.0, "Croatia": 2.2}


def outside(country: str, _lat: float, _lon: float) -> float:
    return KM[country]


def decision(site_id: str, **over: Any) -> dict[str, Any]:
    pin = PINS[site_id]
    base = {
        "site_id": site_id, "field": "coordinates", "decision": "replace", "model": "claude-x",
        "answered_by": "field_researcher:b1", "stored": f"{pin.point_from[0]}, {pin.point_from[1]}",
        "value": f"{pin.point[0]}, {pin.point[1]}",
        "quotes": [{"source": "https://x.org/a", "quote": "the point", "outcome": "found"},
                   {"source": "https://x.org/b", "quote": "gone", "outcome": "not-found"}],
        "adversarial": {"verdict": "confirm", "answered_by": "adversarial:b1", "reason": "it is"},
    }  # fmt: skip
    return base | over


def entity(site_id: str, country: str | None = None, rank: str = "normal") -> dict[str, Any]:
    value = {"value": {"id": country or PINS[site_id].country_qid}}
    claim = {"rank": rank, "mainsnak": {"snaktype": "value", "datavalue": value}}
    return {"id": PINS[site_id].qid, "claims": {"P17": [claim]}}


def evidence(site_id: str, decisions: list[dict[str, Any]] | None = None, **over: Any) -> Any:
    return C.evidence_for(
        site_id,
        PINS[site_id],
        [decision(site_id)] if decisions is None else decisions,
        over.get("entity") or entity(site_id),
        over.get("outside") or outside,
    )


def row(site_id: str, **over: Any) -> dict[str, Any]:
    pin = PINS[site_id]
    return {
        "id": site_id, "name": pin.name, "country": pin.country_from, "source_id": "ancient_nerds",
        "scope_status": None, "lat": repr(pin.point_from[0]), "lon": repr(pin.point_from[1]),
        "geom": f"0101-{pin.name}", "geom_is_point": True, "premise": f"{pin.name} | NULL",
    } | over  # fmt: skip


def read_text(
    sites: list[dict[str, Any]] | None = None,
    journal: list[dict[str, Any]] | None = None,
    stamps: list[dict[str, Any]] | None = None,
) -> str:
    kinds = (
        ("site", [row(FLEVUM), row(NARONA)] if sites is None else sites),
        ("journal", journal or []),
        ("stamp", stamps or []),
        ("snapshot", [{"exported_at": "2026-12-21 20:00:00+00"}]),
    )
    return "".join(json.dumps({"kind": k, "row": r}) + "\n" for k, rows in kinds for r in rows)


def plan(text: str) -> P.Plan:
    return C.build_plan(
        text, evidence={s: evidence(s) for s in PINS}, built_at="2026-12-21T20:00:00Z", lane=LANE
    )


def cells(of: P.Plan) -> dict[tuple[str, str], tuple[Any, Any]]:
    return {(c.site_name, str(c.column)): (c.old_value, c.new_value) for c in of.changes}


class TestTheEvidence:
    def test_a_confirmed_point_carries_its_found_quotes_the_country_and_the_boundary(self) -> None:
        flevum, narona = evidence(FLEVUM), evidence(NARONA)
        assert [e["quote"] for e in flevum] == [
            "the point", "it is", "Q55 (Netherlands)", "inside Netherlands",
        ]  # fmt: skip
        assert flevum[0]["outcome"] == "found" and flevum[0]["url"] == "https://x.org/a"
        assert narona[-1]["quote"].startswith("2.20 km outside Croatia: pinned exception up to 3.0")

    @pytest.mark.parametrize(
        ("change", "says"),
        [
            ({"decision": "keep"}, "not a confirmed replacement"),
            (
                {"adversarial": {"verdict": "reject", "answered_by": "a", "reason": "r"}},
                "confirmed",
            ),
            ({"value": "52.4, 4.6"}, "the decision finds"),
            ({"stored": "1.0, 2.0"}, "the decision replaces"),
            ({"quotes": [{"source": "u", "quote": "q", "outcome": "not-found"}]}, "no quote"),
            ({"field": "country"}, "holds 0 coordinates decision"),
        ],
    )
    def test_a_run_that_does_not_carry_the_pin_refuses(
        self, change: dict[str, Any], says: str
    ) -> None:
        with pytest.raises(P.PlanError, match=f"Flevum.*{says}"):
            evidence(FLEVUM, [decision(FLEVUM, **change)])

    def test_the_item_must_name_the_country_and_the_border_exception_is_narona_s(self) -> None:
        with pytest.raises(P.PlanError, match="not Q55"):
            evidence(FLEVUM, entity=entity(FLEVUM, "Q183"))
        with pytest.raises(P.PlanError, match="not Q55"):
            evidence(FLEVUM, entity=entity(FLEVUM, rank="deprecated"))
        with pytest.raises(P.PlanError, match="2.20 km outside Netherlands"):
            evidence(FLEVUM, outside=lambda *_: 2.2)
        with pytest.raises(P.PlanError, match="3.10 km outside Croatia"):
            evidence(NARONA, outside=lambda *_: 3.1)

    def test_the_boundary_file_draws_both_points_as_the_pins_say(self) -> None:
        km = C.boundary_distance()
        assert km("Netherlands", *PINS[FLEVUM].point) == 0
        assert 2 < km("Croatia", *PINS[NARONA].point) < 3
        assert km("Germany", *PINS[FLEVUM].point) > 100
        with pytest.raises(P.PlanError, match="knows no country"):
            km("Atlantis", 0.0, 0.0)


class TestTheRow:
    def test_flevum_moves_country_and_point_narona_the_point_only(self) -> None:
        assert cells(plan(read_text())) == {
            ("Flevum", "country"): ("Germany", "Netherlands"),
            ("Flevum", "lat"): ("53.48332050379842", "52.451944"),
            ("Flevum", "lon"): ("7.566688155012994", "4.669444"),
            ("Flevum", "geom"): ("0101-Flevum", "SRID=4326;POINT(4.669444 52.451944)"),
            ("Narona", "lat"): ("43.04655352450502", "43.081"),
            ("Narona", "lon"): ("17.59865401208795", "17.624"),
            ("Narona", "geom"): ("0101-Narona", "SRID=4326;POINT(17.624 43.081)"),
        }

    @pytest.mark.parametrize(
        ("change", "reason"),
        [
            ({"source_id": "wikidata"}, "row-not-in-curated-source"),
            ({"name": "Castellum Flevum"}, "name-moved"),
            ({"scope_status": "retired"}, "row-retired"),
            ({"country": "Netherlands"}, "stored-value-moved"),
            ({"lat": "53.4"}, "stored-value-moved"),
            ({"country": "Netherlands", "lat": "52.451944", "lon": "4.669444"}, "already-written"),
            ({"geom_is_point": False}, "geom-not-point"),
        ],
    )
    def test_a_row_the_evidence_is_not_about_is_refused_whole(
        self, change: dict[str, Any], reason: str
    ) -> None:
        got = plan(read_text([row(FLEVUM, **change), row(NARONA)]))
        assert {c.site_name for c in got.changes} == {"Narona"}
        assert [(s.site_id, s.reason) for s in got.skipped] == [(FLEVUM, reason)]

    def test_a_journal_that_does_not_end_at_the_live_value_refuses(self) -> None:
        entry = {"id": 1, "row_pk": NARONA, "column_name": "lat", "run_stamp": "x", "test_id": "t",
                 "old_value": "1", "new_value": "2"}  # fmt: skip
        got = plan(read_text(journal=[entry]))
        assert [(s.site_name, s.reason) for s in got.skipped] == [("Narona", "journal-disagrees")]

    def test_a_lost_row_and_a_wave_that_has_written_stop_the_plan(self) -> None:
        with pytest.raises(P.PlanError, match="Narona .* is not in unified_sites"):
            plan(read_text([row(FLEVUM)]))
        with pytest.raises(P.PlanError, match="never re-planned"):
            plan(read_text(stamps=[{"run_stamp": LANE.run_stamp, "n": 7}]))


class TestTheLane:
    def test_its_identity_and_its_cells(self) -> None:
        assert L.resolve_lane("country-point-2026-12-21") == LANE
        assert LANE.run_stamp == "2026-12-21_mechanical-country-point"
        assert LANE.out_dir_name == "mechanical_country_point/2026-12-21"
        assert LANE.columns == ("country", "lat", "lon", "geom")
        assert LANE.cell("country").allowed_new_values == ("Netherlands",)
        assert (LANE.lock_timeout, LANE.statement_timeout) == ("10s", "120s")
        readback = A.readback_for(LANE)
        assert "pinned sites not at their confirmed country and point" in readback
        with pytest.raises(KeyError):
            L.resolve_lane("country-point-x")

    def test_the_statement_is_one_transaction_with_both_invariants_and_its_undo(self) -> None:
        records = [A.ChangeRecord(**r) for r in map(_as_record, plan(read_text()).changes)]
        sql = A.render_transaction(records, site_ids=set(PINS), lane=LANE)
        assert sql.count("\nBEGIN;\n") == 1 and sql.count("\nCOMMIT;\n") == 1
        for invariant in LANE.site_invariants:
            assert invariant.says in sql
        undo = P.render_rollback_sql(records, site_ids=set(PINS), lane=LANE)
        assert "'Germany'" in undo and "pinned country and point" not in undo
        # the premise is checked on the undo too, so it holds no cell the write changed
        assert "u.country" not in LANE.premise_sql and "u.lat" not in LANE.premise_sql

    def test_every_invariant_has_its_probe(self) -> None:
        records = [A.ChangeRecord(**r) for r in map(_as_record, plan(read_text()).changes)]
        assert A.unprobed_invariants(records, LANE) == []

    def test_a_probe_reaches_its_own_invariant_first(self) -> None:
        """2026-12-23, Narona: the pin's probe writes a wrong `lat`, and the `geom` invariant refused
        it first, so `--probe-guards` never saw the pin refuse and stopped the wave. The pin says
        nothing of `geom`, so with the pin first each probe reaches the invariant it is meant for."""
        pinned, geom = LANE.site_invariants
        assert "pinned country and point" in pinned.says and "geom" in geom.says
        assert (pinned.probe_column, geom.probe_column) == ("lat", "geom")
        assert "geom" not in pinned.predicate and "u.geom" in geom.predicate
        records = [A.ChangeRecord(**r) for r in map(_as_record, plan(read_text()).changes)]
        sql = A.render_transaction(records, site_ids=set(PINS), lane=LANE)
        assert sql.index(pinned.says) < sql.index(geom.says)

    def pinned(self) -> str:
        """The pin's predicate, whichever place it has."""
        return next(i.predicate for i in LANE.site_invariants if "pinned" in i.says)

    def violators(self, rows: list[tuple[str, str, float, float]]) -> set[str]:
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE unified_sites (id TEXT, country TEXT, lat REAL, lon REAL)")
        db.executemany("INSERT INTO unified_sites VALUES (?, ?, ?, ?)", rows)
        predicate = self.pinned()
        return {r[0] for r in db.execute(f"SELECT u.id FROM unified_sites u WHERE {predicate}")}

    def test_a_planned_site_ends_at_its_pin(self) -> None:
        good = [(s, p.country, *p.point) for s, p in PINS.items()]
        assert self.violators(good) == set()
        assert self.violators([(FLEVUM, "Germany", *PINS[FLEVUM].point)]) == {FLEVUM}
        assert self.violators([(NARONA, "Croatia", 43.081, 17.5)]) == {NARONA}
        assert self.violators([(FLEVUM, "Croatia", *PINS[NARONA].point)]) == {FLEVUM}
        assert self.violators([("another", "Netherlands", *PINS[FLEVUM].point)]) == {"another"}


def _as_record(change: P.Verdict) -> dict[str, Any]:
    return {
        "site_id": change.site_id, "site_name": change.site_name, "old_value": change.old_value,
        "new_value": change.new_value, "rule": change.rule, "condition": "c", "reason": "r",
        "evidence": change.evidence, "premise": change.premise, "column": change.column,
    }  # fmt: skip


class TestTheFiles:
    def wd5(self, tmp_path: Path, decisions: list[dict[str, Any]]) -> Path:
        run = tmp_path / "wd5"
        (run / "harvest" / "entities").mkdir(parents=True)
        (run / "DECISIONS.jsonl").write_text(
            "".join(json.dumps(d) + "\n" for d in decisions), encoding="utf-8"
        )
        for site_id, pin in PINS.items():
            path = run / "harvest" / "entities" / f"{pin.qid}.json"
            path.write_text(json.dumps(entity(site_id)), encoding="utf-8")
        return run

    def write(self, tmp_path: Path, decisions: list[dict[str, Any]], read: Any) -> dict[str, Any]:
        return C.write(
            tmp_path / "out", "2026-12-21", wd5=self.wd5(tmp_path, decisions), read=read,
            outside=outside, built_at="2026-12-21T20:00:00+00:00",
        )  # fmt: skip

    def test_write_delivers_the_plan_and_an_undo_pinned_to_it(self, tmp_path: Path) -> None:
        sent: list[str] = []

        def read(script: str) -> str:
            sent.append(script)
            return read_text()

        got = self.write(tmp_path, [decision(FLEVUM), decision(NARONA)], read)
        assert (got["sites"], got["changes"], got["skipped"]) == (2, 7, 0)
        assert "READ ONLY" in sent[0]
        out = tmp_path / "out" / "2026-12-21"
        records = A.load_records(out / "PLAN.jsonl")
        P.verify_pinned(
            out / "ROLLBACK.sql",
            plan_path=out / "PLAN.jsonl",
            expected=A.rollback_statement(records, LANE),
        )
        assert "| Flevum" in (out / "PLAN.md").read_text(encoding="utf-8")
        with pytest.raises(P.PlanError, match="never replaced"):
            (tmp_path / "wd5").rename(tmp_path / "wd5-old")
            self.write(tmp_path, [decision(FLEVUM), decision(NARONA)], read)

    def test_missing_evidence_stops_before_production_is_read(self, tmp_path: Path) -> None:
        def read(_script: str) -> str:
            raise AssertionError("production was read")

        bad = copy.deepcopy(decision(NARONA))
        bad["adversarial"]["verdict"] = "reject"
        with pytest.raises(P.PlanError, match="Narona"):
            self.write(tmp_path, [decision(FLEVUM), bad], read)

    def test_the_cli_needs_a_wave(self) -> None:
        with pytest.raises(SystemExit):
            C.main(["--write"])
        with pytest.raises(SystemExit):
            C.main(["--write", "--wave", "tomorrow"])
