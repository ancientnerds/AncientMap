"""Does an `owner-values-<wave>` lane (D170) write exactly what the owner approved, whole per site, and
refuse a site that moved since, a point in another country, a start outside the window, a taken name
and a retirement onto nothing?

`owner_values.classify` and `build` are pure; `plan` runs against a fixture reader. No socket, no database.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
for _p in (REPO, REPO / "scripts" / "remediation"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from mechanical import apply as A  # noqa: E402
from mechanical import owner_values as O  # noqa: E402
from mechanical import plan as P  # noqa: E402
from mechanical.identity_lanes import owner_values_lane, readback  # noqa: E402
from mechanical.lane import D50_DISPUTED_SITES, resolve_lane  # noqa: E402

WAVE = "2026-12-25a"
LANE = owner_values_lane(WAVE)
SITE = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"
EVIDENCE = [
    {"source": "owner decision D170", "url": "OWNER_LIST", "quote": "the row"},
    {"source": "second reader", "url": "https://x.org", "quote": "the page"},
]


def value(new: dict[str, Any], stored: dict[str, Any], **over: Any) -> dict[str, Any]:
    return {
        "site_id": SITE,
        "name": "Old Name",
        "by": "owner",
        "set": new,
        "stored": stored,
        "evidence": EVIDENCE,
    } | over


def live(**over: Any) -> dict[str, Any]:
    return {
        "site_id": SITE, "name": "Old Name", "name_normalized": "old name", "source_id": "ancient_nerds",
        "country": "England", "lat": "50.5", "lon": "-3.25", "geom": "0101", "geom_is_point": True,
        "period_start": "-4500", "period_end": None, "period_name": "4500 - 3000 BC", "site_type": "Cairn",
        "scope_status": None, "scope_reason": None, "premise": "rec | abc", "has_text": True,
    } | over  # fmt: skip


def classify(row: dict[str, Any], now: dict[str, Any] | None = None, **over: Any) -> Any:
    known: dict[str, Any] = {
        "keys": {"New Name": "new name"},
        "holders": {},
        "shown": frozenset({OTHER}),
        "outside": lambda _country, _lat, _lon: None,
    }
    journals = over.pop("journals", {})
    return O.classify(row, live() if now is None else now, journals, **(known | over))


def link(old: str | None, new: str | None) -> P.JournalLink:
    return P.JournalLink(7, "a-stamp", "T", old, new)


class TestTheCells:
    def test_a_point_moves_with_its_geom(self) -> None:
        got = classify(value({"lat": 51.25, "lon": -3.25}, {"lat": 50.5, "lon": -3.25}))
        assert got == {"lat": "51.25", "geom": "SRID=4326;POINT(-3.25 51.25)"}

    @pytest.mark.parametrize(
        ("start", "band"), [(-3000, "3000 - 1500 BC"), (None, "Undated"), (1, "1 - 500 AD")]
    )
    def test_a_start_takes_its_band_with_it(self, start: int | None, band: str) -> None:
        got = classify(value({"period_start": start}, {"period_start": -4500}))
        assert got == {"period_start": None if start is None else str(start), "period_name": band}

    def test_a_start_inside_the_same_band_leaves_the_band_alone(self) -> None:
        assert classify(value({"period_start": -4000}, {"period_start": -4500})) == {
            "period_start": "-4000"
        }

    def test_a_name_takes_the_key_postgres_computed(self) -> None:
        got = classify(value({"name": "New Name"}, {"name": "Old Name"}))
        assert got == {"name": "New Name", "name_normalized": "new name"}

    def test_a_retirement_is_a_status_and_its_reason(self) -> None:
        new = {"scope_status": "retired", "scope_reason": f"duplicate_of:{OTHER}"}
        assert classify(value(new, {"scope_status": None, "scope_reason": None})) == new

    def test_a_whole_degree_is_the_text_postgres_prints(self) -> None:
        got = classify(value({"lat": 51.0, "lon": -3.25}, {"lat": 50.5, "lon": -3.25}))
        assert got == {"lat": "51", "geom": "SRID=4326;POINT(-3.25 51.0)"}
        there = live(lat="51", lon="-3")
        row = value({"lat": 52.5, "lon": -3.0}, {"lat": 51.0, "lon": -3.0})
        assert classify(row, there)["lat"] == "52.5"

    def test_a_staged_insert_with_a_text_is_shown(self) -> None:
        new = {"scope_status": "in_scope", "scope_reason": "D57 new site"}
        hidden = {"scope_status": "retired", "scope_reason": "D57 staged: hidden"}
        assert classify(value(new, hidden), live(**hidden)) == new
        assert classify(value(new, hidden), live(**hidden, has_text=False))[0] == "no-text"
        e3 = {"scope_status": "retired", "scope_reason": "E3: not an archaeological site"}
        assert classify(value(new, e3), live(**e3))[0] == "not-staged"


class TestTheRefusals:
    POINT = value({"lat": 51.25, "lon": -3.25}, {"lat": 50.5, "lon": -3.25})
    START = value({"period_start": 900}, {"period_start": -4500})

    @pytest.mark.parametrize(
        ("over", "reason"),
        [
            ({"source_id": "lyra"}, "not-curated"),
            ({"name": "Another"}, "renamed"),
            ({"scope_status": "retired", "scope_reason": "x"}, "retired"),
            ({"lat": "50.6"}, "moved"),
            ({"geom_is_point": False}, "geom-not-point"),
        ],
    )
    def test_a_site_that_moved_since_the_decision(self, over: dict[str, Any], reason: str) -> None:
        assert classify(self.POINT, live(**over))[0] == reason

    def test_a_site_that_is_gone(self) -> None:
        assert (
            O.classify(
                self.POINT,
                None,
                {},
                keys={},
                holders={},
                shown=frozenset(),
                outside=lambda *_: None,
            )[0]
            == "gone"
        )

    def test_a_value_written_around_the_journal(self) -> None:
        got = classify(self.POINT, journals={"lon": [link("1.0", "2.0")]})
        assert got[0] == "journal-disagrees"

    def test_a_point_in_another_country_unless_accepted(self) -> None:
        def outside(country: str, lat: float, lon: float) -> str:
            assert (country, lat, lon) == ("England", 51.25, -3.25)
            return "the point lies in ['Wales']"

        assert classify(self.POINT, outside=outside)[0] == "country-changes"
        accepted = self.POINT | {"accept": {"country": "the boundary file is coarse"}}
        assert classify(accepted, outside=outside)["lat"] == "51.25"

    def test_a_new_country_is_asked_at_the_live_point(self) -> None:
        asked: list[Any] = []
        row = value({"country": "Kosovo"}, {"country": "England"})
        got = classify(row, outside=lambda *a: asked.append(a))
        assert got == {"country": "Kosovo"} and asked == [("Kosovo", 50.5, -3.25)]

    def test_a_medieval_start_in_the_old_world_unless_accepted(self) -> None:
        assert classify(self.START)[0] == "d58-window"
        got = classify(self.START | {"accept": {"start": "the owner keeps it"}})
        assert got == {"period_start": "900", "period_name": "500 - 1000 AD"}

    def test_a_move_that_puts_the_stored_start_outside_the_window(self) -> None:
        peru = live(country="Peru", lat="-13.5", lon="-72", period_start="1200")
        row = value({"lat": 51.25, "lon": -3.25}, {"lat": -13.5, "lon": -72.0})
        assert classify(row | {"set": {"lat": -13.6, "lon": -72.1}}, peru)["lat"] == "-13.6"
        there = value(
            {"lat": 42.5, "lon": 21.0, "country": "Kosovo"},
            {"lat": -13.5, "lon": -72.0, "country": "Peru"},
        )
        assert classify(there, peru)[0] == "d58-window"

    def test_a_stored_end(self) -> None:
        assert classify(self.START, live(period_end=5))[0] == "period-end-stored"

    def test_a_name_another_shown_site_carries(self) -> None:
        row = value({"name": "New Name"}, {"name": "Old Name"})
        assert classify(row, holders={"New Name": [SITE, OTHER]})[0] == "name-taken"
        assert classify(row, holders={"New Name": [SITE]})["name"] == "New Name"

    @pytest.mark.parametrize(
        "reason",
        ["duplicate_of:", f"duplicate_of:{SITE}", "duplicate_of:" + OTHER.replace("2", "3")],
    )
    def test_a_duplicate_of_nothing_shown(self, reason: str) -> None:
        row = value(
            {"scope_status": "retired", "scope_reason": reason},
            {"scope_status": None, "scope_reason": None},
        )
        assert classify(row)[0] == "no-survivor"

    def test_a_disputed_site_is_not_retired(self) -> None:
        sid = next(iter(D50_DISPUTED_SITES))
        row = value(
            {"scope_status": "retired", "scope_reason": "D170"},
            {"scope_status": None, "scope_reason": None},
            site_id=sid,
        )
        assert classify(row, live(site_id=sid))[0] == "d50-disputed"

    def test_values_that_stand_already(self) -> None:
        assert (
            classify(value({"site_type": "Cairn"}, {"site_type": "Cairn"}))[0] == "already-written"
        )


class TestTheFile:
    @pytest.mark.parametrize(
        "row",
        [
            value({}, {}),
            value({"description": "x"}, {"description": "y"}),
            value({"lat": 1.0}, {"lat": 2.0}),
            value({"country": "Kosovo"}, {}),
            value({"scope_status": "retired"}, {"scope_status": None}),
            value({"site_type": "Palace"}, {"site_type": "Cairn"}, accept={"name": "x"}),
            value({"country": "Kosovo"}, {"country": "Serbia"}, accept={"country": " "}),
            value({"site_type": "Palace"}, {"site_type": "Cairn"}, by="a model"),
            value({"site_type": "Palace"}, {"site_type": "Cairn"}, evidence=EVIDENCE[:1]),
            value(
                {"site_type": "Palace"},
                {"site_type": "Cairn"},
                evidence=[EVIDENCE[0], EVIDENCE[1] | {"quote": " "}],
            ),
        ],
    )
    def test_a_malformed_row_stops_the_plan(self, row: dict[str, Any]) -> None:
        with pytest.raises(P.PlanError):
            O.check_rows([row])

    def test_a_site_twice(self) -> None:
        row = value({"site_type": "Palace"}, {"site_type": "Cairn"})
        O.check_rows([row])
        with pytest.raises(P.PlanError, match="twice"):
            O.check_rows([row, row])


ROWS = [
    value(
        {
            "name": "New Name",
            "lat": 51.25,
            "lon": -3.0,
            "period_start": -3000,
            "scope_status": "retired",
            "scope_reason": "D170 owner: no single site",
        },
        {
            "name": "Old Name",
            "lat": 50.5,
            "lon": -3.25,
            "period_start": -4500,
            "scope_status": None,
            "scope_reason": None,
        },
    ),
    value({"country": "Kosovo"}, {"country": "Serbia"}, site_id=OTHER, name="Moved Since"),
]


def reader(written: bool = False) -> O.Reader:
    def read(sql: str) -> list[dict[str, Any]]:
        if "LIMIT 1" in sql:
            return [{"n": 1}] if written else []
        if "remediation_change_log" in sql:
            return []
        if "JOIN unified_sites" in sql:
            return [{"name": "New Name", "site_id": SITE}]
        if sql.startswith("SELECT n AS name"):
            return [{"name": "New Name", "key": "new name"}]
        assert "AS geom_is_point" in sql
        return [live(), live(site_id=OTHER, name="Moved Since", country="Kosovo")]

    return read


class TestThePlan:
    def test_the_files_hold_the_whole_site_and_the_refusal(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(O, "lane_dir", lambda lane: tmp_path / lane.out_dir_name)
        values = tmp_path / "VALUES.jsonl"
        values.write_text("".join(json.dumps(r) + "\n" for r in ROWS), encoding="utf-8")
        got = O.plan(WAVE, values, read=reader(), outside=lambda *_: None)
        assert (got["sites"], got["cells"], got["skipped"]) == (1, 9, 1)
        assert [(r["site_id"], r["reason"]) for r in got["refused"]] == [(OTHER, "moved")]
        out = tmp_path / LANE.out_dir_name
        records = A.load_records(out / "PLAN.jsonl")
        assert {r.column for r in records} == {
            "name", "name_normalized", "lat", "lon", "geom", "period_start", "period_name", "scope_status", "scope_reason",
        }  # fmt: skip
        assert (out / "ROLLBACK.sql").exists()
        # every guard of the lane has a probe on this plan
        assert not A.unprobed_invariants(records, LANE)

    def test_two_sites_of_one_file(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """The same new name for both, and a duplicate of a site the file retires: neither is planned."""
        monkeypatch.setattr(O, "lane_dir", lambda lane: tmp_path / lane.out_dir_name)
        none = {"scope_status": None, "scope_reason": None}
        onto = [
            {"scope_status": "retired", "scope_reason": f"duplicate_of:{s}"} for s in (OTHER, SITE)
        ]
        values = tmp_path / "VALUES.jsonl"
        for new, stored, reason in (
            (({"name": "New Name"}, {"name": "New Name"}), {"name": "Old Name"}, "name-taken"),
            (onto, none, "no-survivor"),
        ):
            rows = [value(n, stored, site_id=s) for n, s in zip(new, (SITE, OTHER), strict=True)]
            values.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

            def read(sql: str) -> list[dict[str, Any]]:
                if "remediation_change_log" in sql or "JOIN unified_sites" in sql:
                    return []
                if sql.startswith("SELECT n AS name"):
                    return [{"name": "New Name", "key": "new name"}]
                if "AS geom_is_point" in sql:
                    return [live(), live(site_id=OTHER)]
                return [{"site_id": SITE}, {"site_id": OTHER}]

            got = O.plan(WAVE, values, read=read, outside=lambda *_: None)
            assert [r["reason"] for r in got["refused"]] == [reason] * 2

    def test_what_the_reads_find_reaches_the_decision(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(O, "lane_dir", lambda lane: tmp_path / lane.out_dir_name)
        values = tmp_path / "VALUES.jsonl"
        gone = {"scope_status": "retired", "scope_reason": f"duplicate_of:{OTHER}"}
        none = {"scope_status": None, "scope_reason": None}

        def reason(row: dict[str, Any], found: dict[str, list[dict[str, Any]]]) -> str:
            values.write_text(json.dumps(row) + "\n", encoding="utf-8")

            def read(sql: str) -> list[dict[str, Any]]:
                if "LIMIT 1" in sql:
                    return []
                if "remediation_change_log" in sql:
                    return found.get("journal", [])
                if "JOIN unified_sites" in sql:
                    return found.get("holders", [])
                if sql.startswith("SELECT n AS name"):
                    return [{"name": "New Name", "key": "new name"}]
                return [live()] if "AS geom_is_point" in sql else found.get("shown", [])

            refused = O.plan(WAVE, values, read=read, outside=lambda *_: None)["refused"]
            return refused[0]["reason"] if refused else "planned"

        name = value({"name": "New Name"}, {"name": "Old Name"})
        assert reason(name, {}) == "planned"
        assert reason(name, {"holders": [{"name": "New Name", "site_id": OTHER}]}) == "name-taken"
        around = {
            "id": 7, "row_pk": SITE, "column_name": "name", "run_stamp": "s", "test_id": "t",
            "old_value": "Older", "new_value": "Another Name",
        }  # fmt: skip
        assert reason(name, {"journal": [around]}).startswith("journal-")
        assert reason(value(gone, none), {}) == "no-survivor"
        assert reason(value(gone, none), {"shown": [{"site_id": OTHER}]}) == "planned"

    def test_whose_value_it_is(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(O, "lane_dir", lambda lane: tmp_path / lane.out_dir_name)
        values = tmp_path / "VALUES.jsonl"
        for by, rule in (("owner", "d170-owner-value"), ("second reader", "d170-second-reader")):
            row = value({"site_type": "Palace"}, {"site_type": "Cairn"}, by=by)
            assert [c.rule for c in O.build([row], {SITE: live()}, {}, LANE, keys={}, holders={}, shown=frozenset(), outside=lambda *_: None)[0]] == [rule]  # fmt: skip
        values.unlink(missing_ok=True)

    def test_the_reads_ask_for_shown_curated_rows_and_every_column(self) -> None:
        for sql in (O.holders_sql(["New Name"]), O.shown_sql([OTHER])):
            assert "u.source_id = 'ancient_nerds'" in sql
            assert "scope_status" in sql
        assert all(f"'{column}'" in O.journal_sql([SITE]) for column in O.SETTABLE)
        read = O.live_sql([SITE], LANE)
        assert LANE.premise_sql is not None and LANE.premise_sql in read
        assert "u.geom IS NOT DISTINCT FROM ST_SetSRID(ST_MakePoint(u.lon, u.lat), 4326)" in read

    def test_the_boundary_check_knows_where_a_point_lies(self) -> None:
        outside = O.boundary_check()
        assert outside("Kosovo", 42.779, 21.169) is None
        assert outside("Kosovo", 52.5, 13.4) is not None

    def test_a_wave_that_has_written_is_not_planned_again(self, tmp_path: Path) -> None:
        values = tmp_path / "VALUES.jsonl"
        values.write_text(json.dumps(ROWS[0]) + "\n", encoding="utf-8")
        with pytest.raises(P.PlanError, match="next label"):
            O.plan(WAVE, values, read=reader(written=True), outside=lambda *_: None)

    def test_the_read_back_leaves_only_a_deviation(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(O, "lane_dir", lambda _lane: tmp_path)
        cells = [("country", "Serbia", "Kosovo"), ("geom", "0101", "SRID=4326;POINT(1 2)")]
        (tmp_path / "PLAN.jsonl").write_text(
            "".join(
                json.dumps({"site_id": SITE, "column": c, "old_value": o, "new_value": n}) + "\n"
                for c, o, n in cells
            ),
            encoding="utf-8",
        )
        for country, deviations in (("Kosovo", 0), ("Serbia", 1)):
            got = O.verify_wave(
                WAVE, read=lambda _sql, c=country: [{"site_id": SITE, "country": c}]
            )
            assert (got["planned_cells"], got["deviations"], got["accepted"]) == (
                1,
                deviations,
                not deviations,
            )


class TestTheLane:
    def test_it_resolves_and_reads_back(self) -> None:
        assert resolve_lane(LANE.name) is LANE or resolve_lane(LANE.name) == LANE
        assert LANE.run_stamp in readback(LANE)
        with pytest.raises(ValueError, match="wave label"):
            owner_values_lane("25-12-2026")

    def test_its_guards(self) -> None:
        """The premise is the record's key and its description, and four invariants hold after the write."""
        assert LANE.premise_sql is not None
        assert "u.source_record_id" in LANE.premise_sql and "u.description" in LANE.premise_sql
        assert [i.probe_column for i in LANE.site_invariants] == [
            "geom",
            "period_name",
            "scope_reason",
            "name_normalized",
        ]
        scope = next(c for c in LANE.cells if c.name == "scope_status")
        assert set(scope.allowed_new_values) == {"retired", "in_scope"}
        for metric in ("name_normalized", "ST_MakePoint(lon, lat)", "scope_reason"):
            assert metric in readback(LANE)

    def test_it_owns_four_country_names_and_no_free_text_of_a_page(self) -> None:
        cells = {c.name: c for c in LANE.cells}
        assert set(cells["country"].allowed_new_values) == {
            "Kosovo",
            "Palestine",
            "Syria (Golan Heights)",
            "USA",
        }
        assert not {"description", "raw_data", "source_url", "thumbnail_url"} & set(cells)
