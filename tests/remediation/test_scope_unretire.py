"""The label rule's SQL and the scope lane's un-retire (owner decisions D58, D50 and D143 with O12).

`mechanical.lane` renders the label rule (`pipeline/normalizers/dates.py`) into SQL; evaluated in
SQLite over every kind of row the rule distinguishes it must answer exactly what Python answers.
`mechanical/scope_unretire.py` plans the un-retire as a pure function of a read-only export, and
`identity_lanes.scope_unretire_lane` writes it with an invariant inside the transaction - both are
exercised here offline: the invariant's predicate runs in SQLite over the rows it must refuse and
the rows it must let through. Nothing here opens a socket or touches a database.
"""

from __future__ import annotations

import hashlib
import json
import re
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
from mechanical import identity_lanes as IL  # noqa: E402
from mechanical import lane as L  # noqa: E402
from mechanical import plan as MP  # noqa: E402
from mechanical import scope_unretire as U  # noqa: E402
from phase4 import wc4  # noqa: E402

from pipeline.normalizers import dates as D  # noqa: E402
from pipeline.utils import card_provenance as CP  # noqa: E402

WAVE = "2026-11-12"
#: The wave applied before the D57 class existed: it keeps the text it was applied with.
DELIVERED_WAVE = "2026-10-24"
SCOPE_E4 = "2026-09-23_mechanical-scope-e4"
INSERT_STAMP = "d57-2026-11-05_insert-site-s001"
PELLA = "e0000000-0000-4000-8000-00000000000e"
MERV = "f0000000-0000-4000-8000-00000000000f"
STAGED_REASON = (
    f"{L.D57_STAGED_PREFIX} inserted hidden as an Ancient Nerds Original by the insert lane, "
    f"{INSERT_STAMP} (D57, in scope under D58); shown by the scope lane once it holds a "
    "description and a picture (O12)"
)
STAGED_TEXT = "Pella was the capital of the ancient kingdom of Macedon [1]."
HERO_FILE = "Pella_House_of_Dionysos.webp"
PRAMBANAN = "21bd525e-fe10-40dd-96be-32d3c8d36d26"
CHROBRY = "a26993c6-b562-4c28-a584-8de2c9312dad"
NIHA = "a451f6be-a506-41f6-9bf7-85d8c7c7ac8e"
OSAKA = "a3fdb1d8-083b-4e8f-a170-5b98638d5b53"
KHUSHUU = "71d8e2bc-7406-4c4a-b68d-2ff1b71800e8"
GROSS_RADEN = "9bbea428-26aa-4cb9-a9c8-d3f8f059972d"
OTHER_MUSEUM = "b0000000-0000-4000-8000-00000000000b"
NORSE = "c0000000-0000-4000-8000-00000000000c"
DUPLICATE = "d0000000-0000-4000-8000-00000000000d"
YONAGUNI = "01296632-a2a1-4610-a4a9-d0c3be77b788"
RICHAT = "84b456ff-0b44-4d75-92a4-5cbe22026b95"
BALTIC = "c8d2c13e-fd9a-466c-9fdc-fc26ee798ded"
SOURCE_A = {
    "url": "https://example.org/geology",
    "title": "Geology",
    "quote": "A natural formation.",
}
SOURCE_B = {
    "url": "https://example.net/claim",
    "title": "Claim",
    "quote": "Kimura claims a monument.",
}


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def hashed_by(key: str, text: str = STAGED_TEXT) -> str:
    """A `raw_data` whose record `key` hashes `text`."""
    return json.dumps({key: {"desc_sha256": sha256(text)}})


# ------------------------------------------------------------------------------ the label SQL
def _rows() -> list[tuple[str | None, float | None, float]]:
    rows: list[tuple[str | None, float | None, float]] = [
        ("Poland", 51.56, 15.52),
        ("England", 54.53, -1.07),
        ("Türkiye", 37.18, 40.95),
        ("TR", 39.0, 35.0),
        ("Cyprus", 35.1, 33.4),
        ("Baltic Sea", 61.38, 18.45),
        ("Bavaria, Germany", 48.1, 11.6),
        ("Iceland", 64.1, -21.9),
        ("Russia", 58.72, 57.64),
        ("Russia", 43.07, 132.68),
        ("Russia", 56.8, 60.0),
        ("Russia", 66.0, -172.0),
        ("RU", 52.67, 88.53),
        ("Russia", None, 40.0),
        ("Spain", 28.1, -15.4),
        ("Spain", 40.4, -3.7),
        ("France", -21.12, 55.53),
        ("France", -16.84, -151.36),
        ("France", 4.9, -52.3),
        ("France", 48.85, 2.35),
        ("Cambodia", 13.45, 103.86),
        ("Indonesia", -7.75, 110.49),
        ("Lebanon", 33.58, 35.61),
        ("Syria", 33.25, 35.71),
        ("Greenland", 61.16, -45.43),
        ("Egypt", 28.56, 33.98),
        ("Iraq", 33.09, 44.58),
        ("Australia", -33.75, 143.08),
        ("Mexico", 20.0, -100.0),
        (None, 51.0, 15.0),
        (None, 20.0, -100.0),
        ("", 13.45, 103.86),
        ("Korea, South", 37.57, 126.98),
        # the names `lookup_country` gives that the first lists lacked (review, 2026-10-24)
        ("Republic of Serbia", 43.49, 20.53),  # Studenica Monastery
        ("Aland", 60.2, 20.0),  # Kastelholm
        ("Vatican", 41.9, 12.45),
        ("Cyprus No Mans Area", 35.15, 33.3),
        # countries no list recognises: the Old World's 500 AD
        ("Aberdeenshire", 57.1, -2.5),
        ("Italien", 41.9, 12.5),
        ("Republik Türkei", 39.0, 35.0),
        ("Kashmir", 34.1, 74.8),
        # Islamic Europe (the owner's open question) and its neighbours
        ("Spain", 40.74, -3.51),
        ("Portugal", 39.4, -8.2),
        ("Portugal", 39.4, -31.2),  # Flores, the Azores: inside the Americas' window
        ("Malta", 35.9, 14.5),
        ("Italy", 37.5, 14.0),  # Sicily
        ("Italy", 45.43, 12.33),  # Venice
        ("Morocco", 31.6, -8.0),
    ]
    for parts in (D.NON_EUROPEAN_PARTS, D.ISLAMIC_EUROPE_PARTS):
        for state, boxes in parts.items():
            for lon_min, lat_min, lon_max, lat_max in boxes:
                rows += [(state, lat_min, lon_min), (state, lat_max, lon_max)]
                rows += [(state, lat_min - 0.5, lon_min + 0.1), (state, lat_max, lon_max + 0.5)]
    return rows


def _sites_db(rows: list[dict[str, Any]]) -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    # Postgres' `encode(sha256(convert_to(<text>, 'UTF8')), 'hex')`, which the card test hashes with
    for name, args, function in (
        ("convert_to", 2, lambda text, _encoding: text.encode("utf-8")),
        ("sha256", 1, lambda data: hashlib.sha256(data).digest()),
        ("encode", 2, lambda data, _format: data.hex()),
    ):
        db.create_function(name, args, lambda *a, f=function: None if a[0] is None else f(*a))
    db.execute(
        "CREATE TABLE unified_sites (id TEXT, source_id TEXT, name TEXT, site_type TEXT, "
        "country TEXT, lat REAL, lon REAL, period_start INT, period_end INT, scope_status TEXT, "
        "scope_reason TEXT, description TEXT, raw_data TEXT, thumbnail_url TEXT)"
    )
    db.execute(
        "CREATE TABLE remediation_change_log (id INT, table_name TEXT, column_name TEXT, "
        "row_pk TEXT, old_value TEXT, new_value TEXT, evidence TEXT, run_stamp TEXT)"
    )
    db.execute("CREATE TABLE card_stats (site_id TEXT, card_description TEXT)")
    db.execute("CREATE TABLE site_external_ids (site_id TEXT, kind TEXT, value TEXT)")
    db.execute(
        "CREATE TABLE wiki_images (site_id TEXT, filename TEXT, is_hero INT, is_excluded INT)"
    )
    # Postgres' `encode(sha256(convert_to(text, 'UTF8')), 'hex')`, piece by piece and strict as
    # there: NULL in, NULL out
    for name, args, call in (
        ("convert_to", 2, lambda value, _encoding: value.encode("utf-8")),
        ("sha256", 1, lambda data: hashlib.sha256(data).digest()),
        ("encode", 2, lambda data, _format: data.hex()),
    ):
        db.create_function(name, args, lambda *a, call=call: None if a[0] is None else call(*a))
    for r in rows:
        db.execute(
            "INSERT INTO unified_sites VALUES (:id, 'ancient_nerds', :name, :site_type, :country, "
            ":lat, :lon, :period_start, :period_end, :scope_status, :scope_reason, :description, "
            ":raw_data, :thumbnail_url)",
            {
                "name": "a site",
                "site_type": "Temple complex",
                "period_end": None,
                "scope_status": "in_scope",
                "scope_reason": None,
                "description": "A text.",
                "thumbnail_url": None,
                **r,
                # a mapping is stored as the JSON text Postgres' jsonb prints; text as it is
                "raw_data": (
                    json.dumps(r["raw_data"])
                    if isinstance(r.get("raw_data"), dict)
                    else r.get("raw_data")
                ),
            },
        )
    return db


class TestTheLabelWindowInSql:
    """The rendered SQL is the Python rule, row for row, in a real SQL engine."""

    def records(self) -> list[dict[str, Any]]:
        out = []
        n = 0
        for country, lat, lon in _rows():
            for year in (499, 500, 501, 975, 1500, 1501, None):
                for end in (None, 0):
                    n += 1
                    out.append(
                        {
                            "id": f"s{n}",
                            "country": country,
                            "lat": lat,
                            "lon": lon,
                            "period_start": year,
                            "period_end": end,
                        }
                    )
        return out

    def test_outside_label_window_is_passes_date_cutoff_negated(self) -> None:
        records = self.records()
        db = _sites_db(records)
        got = dict(db.execute(f"SELECT id, {L.outside_label_window('u.')} FROM unified_sites u"))
        want = {r["id"]: int(not D.passes_date_cutoff(r)) for r in records}
        assert got == want
        by = {(r["country"], r["lat"], r["lon"], r["period_start"]): r["id"] for r in records}
        assert got[by[("Poland", 51.56, 15.52, 975)]] == 1
        assert got[by[("Cambodia", 13.45, 103.86, 975)]] == 0
        assert got[by[("Türkiye", 37.18, 40.95, 975)]] == 0  # borderline: the window keeps it
        assert got[by[("Cyprus", 35.1, 33.4, 975)]] == 1  # Byzantium
        assert got[by[("Russia", 43.07, 132.68, 975)]] == 0
        assert got[by[(None, 51.0, 15.0, 975)]] == 1  # no country: the Old World's 500 AD
        assert got[by[(None, 20.0, -100.0, 975)]] == 0  # the Americas need no country
        assert got[by[("Republic of Serbia", 43.49, 20.53, 975)]] == 1  # Studenica: Europe
        assert got[by[("Aland", 60.2, 20.0, 975)]] == 1
        assert got[by[("Aberdeenshire", 57.1, -2.5, 975)]] == 1  # unrecognised: 500 AD
        assert got[by[("Italien", 41.9, 12.5, 975)]] == 1
        assert got[by[("Morocco", 31.6, -8.0, 975)]] == 0

    def test_in_rest_of_world_sql_is_the_python_rule(self) -> None:
        records = self.records()
        db = _sites_db(records)
        got = dict(db.execute(f"SELECT id, {L.in_rest_of_world_sql('u.')} FROM unified_sites u"))
        want = {r["id"]: D.in_rest_of_world(r["country"], r["lat"], r["lon"]) for r in records}
        assert {k: bool(v) for k, v in got.items()} == want

    def test_label_open_question_sql_is_label_open_question(self) -> None:
        records = self.records()
        db = _sites_db(records)
        got = dict(db.execute(f"SELECT id, {L.label_open_question_sql('u.')} FROM unified_sites u"))
        want = {r["id"]: D.label_open_question(r) for r in records}
        assert {k: bool(v) for k, v in got.items()} == want
        by = {(r["country"], r["lat"], r["lon"], r["period_start"]): r["id"] for r in records}
        assert want[by[("Spain", 40.74, -3.51, 975)]] is True
        assert want[by[("Italy", 37.5, 14.0, 975)]] is True
        assert want[by[("Italy", 45.43, 12.33, 975)]] is False
        assert want[by[("Portugal", 39.4, -31.2, 975)]] is False  # the Americas' window first
        assert want[by[("Spain", 28.1, -15.4, 975)]] is False  # the Canaries: not Europe
        assert want[by[("Spain", 40.74, -3.51, 500)]] is False
        assert want[by[("Spain", 40.74, -3.51, 1501)]] is False

    def test_label_borderline_sql_is_label_borderline(self) -> None:
        records = self.records()
        db = _sites_db(records)
        got = dict(db.execute(f"SELECT id, {L.label_borderline_sql('u.')} FROM unified_sites u"))
        want = {r["id"]: int(D.label_borderline(r)) for r in records}
        assert {k: bool(v) for k, v in got.items()} == {k: bool(v) for k, v in want.items()}
        assert sum(want.values()) > 0
        by = {(r["country"], r["lat"], r["lon"], r["period_start"]): r["id"] for r in records}
        assert got[by[("Türkiye", 37.18, 40.95, 975)]] == 1  # SQLite's lower agrees on this one
        assert got[by[("TR", 39.0, 35.0, 975)]] == 1

    def test_in_medieval_old_world_sql_is_the_python_rule(self) -> None:
        records = self.records()
        db = _sites_db(records)
        got = dict(
            db.execute(f"SELECT id, {L.in_medieval_old_world_sql('u.')} FROM unified_sites u")
        )
        want = {r["id"]: D.in_medieval_old_world(r["country"], r["lat"], r["lon"]) for r in records}
        assert {k: bool(v) for k, v in got.items()} == want

    def test_the_sql_is_rendered_from_the_lists(self) -> None:
        sql = L.outside_label_window()
        assert (
            f"THEN {D.LABEL_CUTOFF_REST_OF_WORLD} ELSE {D.LABEL_CUTOFF_MEDIEVAL_OLD_WORLD} END"
            in sql
        )
        assert L.in_rest_of_world_sql() in sql and "'indonesia'" in sql
        # the medieval Old World and an unrecognised country share the ELSE: no list of theirs
        assert "'cyprus'" not in sql and "'republic of serbia'" not in sql
        medieval = L.in_medieval_old_world_sql()
        assert "'cyprus'" in medieval and "'baltic sea'" in medieval
        assert "'republic of serbia'" in medieval and "'aland'" in medieval
        assert "'türkiye'" in L.label_borderline_sql() and "'türkiye'" in L.in_rest_of_world_sql()
        assert "'türkiye'" not in L.in_medieval_old_world_sql()
        assert L.in_oceania_sql("u.") in L.outside_label_window("u.")
        assert L.outside_e3_window() != sql, "the delivered lanes keep the E3 text"

    def test_the_residual_is_the_label_window(self) -> None:
        assert L.UNDECIDED_OUTSIDE_LABEL_WINDOW.predicate == (
            f"{L.outside_label_window()} AND scope_status IS NULL"
        )


# ------------------------------------------------------------------------------ the lane
def cells(site_id: str, reason: str, *, old_reason: str = "E3: period_start 850 is past") -> list:
    base: dict[str, Any] = {
        "site_id": site_id,
        "site_name": "a site",
        "rule": "d58-label-rule",
        "condition": "x",
        "reason": "scope-unretire: x",
        "evidence": ({"source": "test", "quote": "x"},),
        "premise": "a site | Temple complex | 1 | 2 | Indonesia | 850 | NULL | md5",
    }
    return [
        A.ChangeRecord(**base, old_value="retired", new_value="in_scope", column="scope_status"),
        A.ChangeRecord(**base, old_value=old_reason, new_value=reason, column="scope_reason"),
    ]


class TestTheLane:
    lane = IL.scope_unretire_lane(WAVE)

    def test_its_identity_cells_and_premise(self) -> None:
        assert self.lane.name == f"scope-unretire-{WAVE}"
        assert self.lane.run_stamp == f"{WAVE}_mechanical-scope-unretire"
        assert self.lane.test_id == "D58/scope-unretire"
        assert self.lane.columns == ("scope_status", "scope_reason")
        status = self.lane.cell("scope_status")
        assert status.allowed_new_values == ("in_scope",) and not status.fills_null
        assert not self.lane.cell("scope_reason").fills_null
        assert ", md5(coalesce(u.description, '')), " in self.lane.premise_sql
        assert (
            ", md5(coalesce((SELECT cs.card_description FROM card_stats cs WHERE cs.site_id = "
            "u.id), '')), "
        ) in self.lane.premise_sql
        assert self.lane.premise_sql.startswith(L.SCOPE_REVIEW_PREMISE_SQL.removesuffix(")"))
        window = L.UNDECIDED_OUTSIDE_LABEL_WINDOW
        assert self.lane.post_commit_residual.metric == window.metric
        assert self.lane.post_commit_residual.predicate == IL.as_delivered(WAVE, window.predicate)

    def test_only_a_wave_since_d170_knows_the_golan_name(self) -> None:
        """The country list took "Syria (Golan Heights)" with D170: a wave applied before keeps its
        text, one of today reads the name."""
        name = "'syria (golan heights)'"
        for wave, knows in ((WAVE, False), ("2026-12-24z", False), ("2026-12-25", True)):
            lane = IL.scope_unretire_lane(wave)
            assert (name in lane.site_invariants[0].predicate) is knows, wave
            assert (name in lane.post_commit_residual.predicate) is knows, wave
            assert (name in lane.rehearsal_residual.predicate) is knows, wave

    def test_the_premise_holds_the_picture_a_staged_site_is_shown_with(self) -> None:
        assert self.lane.premise_sql == IL.SCOPE_UNRETIRE_PREMISE_SQL
        assert self.lane.premise_sql.endswith(
            ", coalesce(u.thumbnail_url, 'NULL'), coalesce((SELECT string_agg(w.filename, ' ; ' "
            "ORDER BY w.filename) FROM wiki_images w WHERE w.site_id = u.id AND w.is_hero IS TRUE "
            "AND w.is_excluded IS NOT TRUE), 'NULL'))"
        )

    def test_the_delivered_wave_keeps_the_text_it_was_applied_with(self) -> None:
        """The wave of 2026-10-24 is applied: `--rehearse-rollback` and the rollback itself verify
        its committed ROLLBACK.sql against what the lane renders, so its premise (guard 5 of both
        statements) and its invariant are the ones of before the D57 class."""
        delivered = IL.scope_unretire_lane(DELIVERED_WAVE)
        assert IL.WAVES_BEFORE_D57 == {DELIVERED_WAVE}
        assert delivered.premise_sql.endswith(
            "md5(coalesce((SELECT cs.card_description FROM card_stats cs WHERE cs.site_id = u.id), "
            "'')))"
        )
        rule = IL.unretire_violation_sql(d57=False)
        assert delivered.site_invariants[0].predicate == IL.as_delivered(DELIVERED_WAVE, rule)
        assert "D57" not in delivered.site_invariants[0].predicate
        assert "D57" not in delivered.site_invariants[0].says
        assert "D57" in self.lane.site_invariants[0].says
        directory = A.lane_dir(delivered)
        records = A.load_records(directory / "PLAN.jsonl")
        for name, statement in (
            ("APPLY.sql", A.apply_statement),
            ("ROLLBACK.sql", A.rollback_statement),
        ):
            MP.verify_pinned(
                directory / name,
                plan_path=directory / "PLAN.jsonl",
                expected=statement(records, delivered),
            )

    def test_resolve_lane_and_the_readback_reach_it(self) -> None:
        assert L.resolve_lane(f"scope-unretire-{WAVE}") == self.lane
        assert A.readback_for(self.lane) == IL.scope_unretire_readback(self.lane)
        for bad in ("scope-unretire-x", "scope-unretire-2026-10-24-1"):
            with pytest.raises((KeyError, ValueError)):
                L.resolve_lane(bad)
        with pytest.raises(ValueError, match="is not a wave label"):
            IL.scope_unretire_lane("tomorrow")

    def test_the_one_transition_is_a_guarded_un_retirement_and_its_rollback_retires(self) -> None:
        records = cells(PRAMBANAN, IL.D58_REASON_PREFIX + "x")
        A.validate_records(records, lane=self.lane)
        sql = A.render_transaction(records, site_ids={PRAMBANAN}, lane=self.lane)
        assert "guard 3" in sql and self.lane.site_invariants[0].predicate in sql
        rule = IL.as_delivered(WAVE, IL.unretire_violation_sql())
        assert self.lane.site_invariants[0].predicate == rule
        undo = [
            A.ChangeRecord(**{**r.__dict__, "old_value": r.new_value, "new_value": r.old_value})
            for r in records
        ]
        A.validate_records(undo, lane=self.lane, rollback=True)

    def test_it_owns_no_other_status_and_never_fills_a_null(self) -> None:
        bad = cells(PRAMBANAN, "x")
        bad[0] = A.ChangeRecord(**{**bad[0].__dict__, "new_value": "retired", "old_value": None})
        with pytest.raises(MP.PlanError):
            A.validate_records(bad, lane=self.lane)
        pending = cells(PRAMBANAN, "x")
        pending[0] = A.ChangeRecord(**{**pending[0].__dict__, "new_value": "pending"})
        with pytest.raises(MP.PlanError, match="is not a value"):
            A.validate_records(pending, lane=self.lane)

    def test_the_invariant_has_its_probe(self) -> None:
        records = cells(PRAMBANAN, IL.D58_REASON_PREFIX + "x")
        foreign = {"id": "11111111-1111-1111-1111-111111111111", "name": "x", "premise": "p"}
        probes = {c[0] for c in A.probe_cases(records, self.lane, foreign)}
        assert "invariant-scope_reason" in probes and "guard5-premise" in probes

    def test_the_readback_counts_what_the_wave_moves(self) -> None:
        text = IL.scope_unretire_readback(self.lane)
        for metric in (
            "curated rows retired for their date inside the D58 window, not borderline",
            "curated rows retired for their date that are D58 borderline",
            "curated D50 sites shown",
            "curated D50 sites shown without a dispute-enriched description",
            "curated D50 sites shown with a card not judged against their dispute text",
            "curated D57 sites staged, not shown yet",
            "curated D57 sites shown by the un-retire",
            "curated D57 sites shown without a checked description",
            "curated D57 sites shown without a confirmed picture",
            "curated sites D84 leaves without a country shown with one",
            "curated rows outside the D58 label window with no scope decision",
            "journal rows for this run that write a status other than in_scope",
            "curated rows with scope_status retired",
        ):
            assert metric in text, metric


# ------------------------------------------------------------------------------ the invariant
ENRICH_RUN = "enrich-disputes-2026-11-pilot"
KEEP, DROP = wc4.Verdict.KEEP.value, wc4.Verdict.DROP.value
BOTH_KEPT = ((wc4.DISPUTE_A, KEEP), (wc4.DISPUTE_B, KEEP))


def _evidence(*, decision: str = wc4.EVIDENCE_DECISION_ENRICH, dispute: Any = "brief",
              run: str = ENRICH_RUN) -> str:  # fmt: skip
    brief = {"site_id": YONAGUNI} if dispute == "brief" else dispute
    return json.dumps(
        {"decision": decision, "run": run, wc4.ENRICH_EVIDENCE_KEY: {"dispute": brief}}
    )


def enrichment_record(
    sentences: tuple[tuple[str, str], ...] = BOTH_KEPT, *, run: str = ENRICH_RUN
) -> dict[str, Any]:
    """What the gate reads of `raw_data._description_enrichment` (`wc4.DescriptionEnrichment`): the
    run and, per appended sentence in order, its class and its verdict after the verification."""
    return {
        "run": run,
        "sentences": [
            {"n": n, "class": kind, "verdict": verdict}
            for n, (kind, verdict) in enumerate(sentences, start=1)
        ],
    }


def _enriched(sentences: tuple[tuple[str, str], ...] = BOTH_KEPT, **over: Any) -> dict[str, Any]:
    """The `raw_data` of a site whose text lane E enriched."""
    return {wc4.ENRICH_KEY: enrichment_record(sentences, **over)}


def _judged(card: str, description: str) -> dict[str, Any]:
    """What the card test reads of a teaser provenance (`raw_data._card_provenance`): the hash of
    the card it describes and of the description that card was checked against."""
    return {
        CP.CARD_PROVENANCE_KEY: {
            "text_sha256": CP.text_sha256(card),
            "desc_sha256": CP.text_sha256(description),
        }
    }


class TestTheInvariantInSql:
    """`unretire_violation_sql` over the written site: TRUE refuses the whole wave."""

    def violators(
        self,
        rows: list[dict[str, Any]],
        journal: list[tuple],
        *,
        stamp: str = SCOPE_E4,
        cards: tuple[tuple[str, str], ...] = (),
        card_rows: tuple[tuple[int, str], ...] = (),
        qids: tuple[tuple[str, str], ...] = (),
        images: tuple[tuple[str, str, int, int], ...] = (),
        reasons: tuple[tuple[int, str, str | None, str], ...] = (),
    ) -> set[str]:
        """The violators among `rows`, each retired by one journal row under `stamp` (ids below
        every other row), with the description rows `journal` (id, site, text, evidence), the card
        texts `cards`, the card journal rows `card_rows`, the Wikidata items `qids`, the image rows
        `images` (site, file, hero, excluded) and the `scope_reason` journal rows `reasons` (id,
        site, old value, new value)."""
        db = _sites_db(rows)
        db.executemany("INSERT INTO wiki_images VALUES (?, ?, ?, ?)", images)
        db.executemany(
            "INSERT INTO remediation_change_log (id, table_name, column_name, row_pk, old_value, "
            "new_value) VALUES (?, 'unified_sites', 'scope_reason', ?, ?, ?)",
            reasons,
        )
        db.executemany(
            "INSERT INTO remediation_change_log (id, table_name, column_name, row_pk, new_value, "
            "run_stamp) VALUES (?, 'unified_sites', 'scope_status', ?, 'retired', ?)",
            [(-1 - n, r["id"], stamp) for n, r in enumerate(rows)],
        )
        db.executemany(
            "INSERT INTO remediation_change_log (id, table_name, column_name, row_pk, new_value, "
            "evidence) VALUES (?, 'unified_sites', 'description', ?, ?, ?)",
            journal,
        )
        db.executemany("INSERT INTO card_stats VALUES (?, ?)", cards)
        db.executemany(
            "INSERT INTO remediation_change_log (id, table_name, column_name, row_pk, new_value) "
            "VALUES (?, 'card_stats', 'card_description', ?, 'a card')",
            card_rows,
        )
        db.executemany("INSERT INTO site_external_ids VALUES (?, 'wikidata_qid', ?)", qids)
        sql = f"SELECT u.id FROM unified_sites u WHERE {IL.unretire_violation_sql()}"
        return {row[0] for row in db.execute(sql)}

    def site(self, sid: str, reason: str, **over: Any) -> dict[str, Any]:
        return {"id": sid, "scope_reason": reason, "country": "Indonesia", "lat": -7.75,
                "lon": 110.49, "period_start": 850, **over}  # fmt: skip

    def test_a_label_un_retirement_inside_the_window_passes_and_every_other_fails(self) -> None:
        d58 = IL.D58_REASON_PREFIX + "rest of world ..."
        rows = [
            self.site(PRAMBANAN, d58),
            self.site(CHROBRY, d58, country="Poland", lat=51.56, lon=15.52, period_start=1000),
            self.site(OSAKA, d58, country="Japan", lat=34.7, lon=135.5, period_start=1583),
            self.site(NIHA, d58, country="Lebanon", lat=33.58, lon=35.61, period_start=975),
            self.site(RICHAT, d58, country="Mauritania", lat=21.1, lon=-11.4, period_start=None),
            self.site(DUPLICATE, "a reason that names no rule"),
            self.site(NORSE, "D58 label rule probe"),
        ]
        assert self.violators(rows, []) == {CHROBRY, OSAKA, NIHA, RICHAT, DUPLICATE, NORSE}

    def test_a_label_un_retirement_rests_on_the_numeric_cut_s_retirement(self) -> None:
        """A D20 scope-window wave writes the same reason under the label window: its retirement
        is not taken back, whatever the stored date says."""
        rows = [self.site(PRAMBANAN, IL.D58_REASON_PREFIX + "x")]
        assert self.violators(rows, []) == set()
        assert self.violators(rows, [], stamp="2026-10-30_mechanical-scope-window") == {PRAMBANAN}

    def test_a_label_un_retirement_needs_a_placed_dated_site_that_is_no_viking_or_non_site(
        self,
    ) -> None:
        d58 = IL.D58_REASON_PREFIX + "x"
        rows = [
            self.site(PRAMBANAN, d58),
            self.site(CHROBRY, d58, period_start=None),
            self.site(OSAKA, d58, lon=None),
            self.site(NIHA, d58, site_type="Natural feature"),
            self.site(NORSE, d58, country="Canada", lat=51.6, lon=-55.53, period_start=1000),
        ]
        got = self.violators(rows, [], qids=((NORSE, "Q189113"), (PRAMBANAN, "Q1")))
        assert got == {CHROBRY, OSAKA, NIHA, NORSE}

    def test_a_museum_un_retirement_needs_a_museum_outside_the_medieval_old_world(self) -> None:
        museum = IL.D58_MUSEUM_REASON_PREFIX + "its exhibits ..."
        rows = [
            self.site(KHUSHUU, museum, site_type="Museum", country="Mongolia", period_start=2008),
            self.site(
                GROSS_RADEN,
                museum,
                site_type="Museum",
                country="Germany",
                lat=53.7,
                lon=11.9,
                period_start=800,
            ),  # fmt: skip
            self.site(OTHER_MUSEUM, museum, site_type="Temple complex", country="Mongolia"),
            self.site(NORSE, museum, site_type="Museum", country=None),
            self.site(DUPLICATE, museum, site_type="Museum", country="Mongolei"),  # unrecognised
        ]
        assert self.violators(rows, []) == {GROSS_RADEN, OTHER_MUSEUM, NORSE, DUPLICATE}
        khushuu = [rows[0]]
        assert self.violators(khushuu, [], stamp="2026-10-30_mechanical-scope-window") == {KHUSHUU}
        unplaced = [self.site(KHUSHUU, museum, site_type="Museum", country="Mongolia", lon=None)]
        assert self.violators(unplaced, []) == {KHUSHUU}

    def test_a_d50_site_passes_only_with_its_dispute_text(self) -> None:
        d50 = IL.D50_REASON_PREFIX + "shown as disputed ..."
        text = "A text with both positions."
        rows = [
            self.site(YONAGUNI, d50, description=text, country="Japan", raw_data=_enriched()),
            self.site(RICHAT, d50, description=text, country="Mauritania", raw_data=_enriched()),
            self.site(PRAMBANAN, d50, description=text, raw_data=_enriched()),
        ]
        good = [(1, YONAGUNI, text, _evidence()), (2, PRAMBANAN, text, _evidence())]
        assert self.violators(rows, good) == {RICHAT, PRAMBANAN}, "no text; no D50 site"
        for broken in (
            (1, YONAGUNI, "An older text.", _evidence()),
            (1, YONAGUNI, text, _evidence(decision=wc4.EVIDENCE_DECISION)),
            (1, YONAGUNI, text, _evidence(dispute=None)),
            (1, YONAGUNI, text, _evidence(run="another-run")),
        ):
            assert YONAGUNI in self.violators(rows, [broken]), broken
        d58_on_d50 = [self.site(YONAGUNI, IL.D58_REASON_PREFIX + "x", country="Japan")]
        assert self.violators(d58_on_d50, []) == {YONAGUNI}

    def test_a_d50_site_passes_only_with_both_positions_kept(self) -> None:
        """D21: both positions are named. The gate reads what the verification kept
        (`raw_data._description_enrichment`), not what the writer appended: a position that was
        written and then dropped is not in the text."""
        d50 = IL.D50_REASON_PREFIX + "shown as disputed ..."
        text = "A text with both positions."
        journal = [(1, YONAGUNI, text, _evidence())]

        def violators(raw_data: dict[str, Any] | None) -> set[str]:
            row = self.site(YONAGUNI, d50, description=text, country="Japan", raw_data=raw_data)
            return self.violators([row], journal)

        a, b, fact, hook = wc4.DISPUTE_A, wc4.DISPUTE_B, wc4.FACT, wc4.OPEN_QUESTION
        assert violators(_enriched()) == set()
        # the pair after three facts and before the open question: the most an enrichment appends
        full = ((fact, KEEP), (fact, DROP), (fact, KEEP), (a, KEEP), (b, KEEP), (hook, KEEP))
        assert len(full) == U.E.MAX_APPENDED and violators(_enriched(full)) == set()
        for sentences in (
            ((a, KEEP), (b, DROP)),
            ((a, DROP), (b, KEEP)),
            ((a, DROP), (b, DROP), (hook, KEEP)),
            ((fact, KEEP), (a, KEEP), (b, DROP), (hook, KEEP)),
            ((a, KEEP), (hook, KEEP)),
            ((fact, KEEP), (hook, KEEP)),
        ):
            assert violators(_enriched(sentences)) == {YONAGUNI}, sentences
        assert violators(None) == {YONAGUNI}, "no enrichment record on the site"
        assert violators({"_card_provenance": {}}) == {YONAGUNI}
        assert violators(_enriched(run="another-run")) == {YONAGUNI}, "another run's record"

    def test_a_d50_site_passes_only_without_a_card_or_with_one_judged_against_its_text(
        self,
    ) -> None:
        """D50: "no card or page asserts the claim". O17 clears the six cards, and the one card
        that passes is one the card lane judged against the description the site holds: its
        teaser provenance hashes that card and that text. A journal row later than the dispute
        text proves nothing - the reversal of the clear is one (review of 2026-11-11: dispute
        text 500, clear 600, the card lane's ROLLBACK.sql 601 puts the old card back)."""
        d50 = IL.D50_REASON_PREFIX + "shown as disputed ..."
        text = "A text with both positions."
        old = "Still fiercely contested: natural geology or submerged ruins?"
        good = [(500, YONAGUNI, text, _evidence())]
        undone = ((600, YONAGUNI), (601, YONAGUNI))

        def violators(
            provenance: dict[str, Any] | None = None,
            *,
            cards: tuple[tuple[str, str | None], ...] = ((YONAGUNI, old),),
            card_rows: tuple[tuple[int, str], ...] = (),
        ) -> set[str]:
            raw_data = {**_enriched(), **(provenance or {})}
            rows = [self.site(YONAGUNI, d50, description=text, country="Japan", raw_data=raw_data)]
            return self.violators(rows, good, cards=cards, card_rows=card_rows)

        assert violators(cards=()) == set(), "no card: nothing asserts the claim"
        assert violators(cards=((YONAGUNI, None),)) == set(), "a NULL card"
        assert violators(cards=(), card_rows=undone[:1]) == set(), "the clear after the text"
        assert violators() == {YONAGUNI}, "a card no teaser run wrote"
        assert violators(card_rows=((400, YONAGUNI),)) == {YONAGUNI}
        assert violators(card_rows=((600, YONAGUNI),)) == {YONAGUNI}, "a later row is no proof"
        assert violators(card_rows=undone) == {YONAGUNI}, "the clear, undone: the old card is back"
        # Richat's case: the undo puts the teaser card back and the provenance of before the text
        before = _judged(old, "The text of before the dispute.")
        assert violators(before, card_rows=undone) == {YONAGUNI}
        # between the two applies of a card step the provenance hashes the card to come
        assert violators(_judged("The card to come.", text)) == {YONAGUNI}
        assert violators(_judged(old, text)) == set(), "judged against the text it holds"
        assert violators(_judged(old, text), card_rows=((400, YONAGUNI),)) == set()

    def test_a_site_d84_leaves_without_a_country_passes_only_without_one(self) -> None:
        """D84 and D149: the Baltic Sea Anomaly lies in international waters and is shown on the
        globe only. Shown with a country it would get a country page and a `/sites/` route, so the
        wave that shows it is refused while it holds one; every other D50 site keeps its country."""
        d50 = IL.D50_REASON_PREFIX + "shown as disputed ..."
        text = "A text with both positions."

        def violators(sid: str, country: str | None) -> set[str]:
            row = self.site(sid, d50, description=text, country=country, raw_data=_enriched())
            return self.violators([row], [(500, sid, text, _evidence())])

        assert violators(BALTIC, None) == set()
        assert violators(BALTIC, "Baltic Sea") == {BALTIC}
        assert violators(BALTIC, "") == {BALTIC}, "an empty string is not no country"
        assert violators(YONAGUNI, "Japan") == set()
        assert violators(YONAGUNI, None) == set(), "D84 names one site"
        counted = (
            "SELECT count(*) FROM unified_sites u WHERE u.source_id = 'ancient_nerds' AND "
            f"{L.d84_site_sql('u')} AND u.scope_status IS DISTINCT FROM 'retired' "
            "AND u.country IS NOT NULL"
        )
        assert counted.split("FROM unified_sites u WHERE ", 1)[1] in IL.scope_unretire_readback(
            IL.scope_unretire_lane(WAVE)
        )
        for country, shown_with_one in (("Baltic Sea", 1), (None, 0)):
            db = _sites_db([self.site(BALTIC, d50, country=country)])
            assert db.execute(counted).fetchone() == (shown_with_one,), country

    # -- D57: a staged insert, shown with its checked description and its confirmed picture
    shown_reason = IL.D57_REASON_PREFIX + "the staged insert holds ..."

    def shown(self, sid: str = PELLA, **over: Any) -> dict[str, Any]:
        """A site as the un-retirement leaves it: the D57 reason, a hashed text, its thumbnail."""
        row = self.site(
            sid,
            self.shown_reason,
            country="Greece",
            lat=40.76,
            lon=22.52,
            period_start=-400,
            description=STAGED_TEXT,
            raw_data=hashed_by(wc4.M.PROVENANCE_KEY),
            thumbnail_url=f"/data/images/wiki/{sid[:8]}/{HERO_FILE}",
        )
        return {**row, **over}

    def staged_violators(self, row: dict[str, Any], **over: Any) -> set[str]:
        """`row` after its un-retirement: one live hero row and the journal row that took its
        staged reason away, unless `over` says otherwise."""
        given: dict[str, Any] = {
            "images": ((row["id"], HERO_FILE, 1, 0),),
            "reasons": ((900, row["id"], STAGED_REASON, row["scope_reason"]),),
            "stamp": INSERT_STAMP,
            **over,
        }
        return self.violators([row], [], **given)

    def test_a_staged_site_passes_with_its_checked_description_and_its_confirmed_picture(
        self,
    ) -> None:
        assert self.staged_violators(self.shown()) == set()
        by_check = self.shown(raw_data=hashed_by(wc4.CHECK_KEY))
        assert self.staged_violators(by_check) == set(), "the check record hashes it as well"
        d50 = self.shown(YONAGUNI)
        assert self.staged_violators(d50) == {YONAGUNI}, "a D50 site is shown by D50 alone"

    def test_a_staged_site_passes_only_with_a_checked_description(self) -> None:
        for raw_data, text in (
            (None, STAGED_TEXT),  # no record at all
            (json.dumps({"description_citations": []}), STAGED_TEXT),  # neither record
            (hashed_by(wc4.M.PROVENANCE_KEY, "An older text."), STAGED_TEXT),  # edited since
            (hashed_by(wc4.CHECK_KEY, "An older text."), STAGED_TEXT),
            (hashed_by(wc4.M.PROVENANCE_KEY, ""), ""),  # a blank text, even a hashed one
            (hashed_by(wc4.M.PROVENANCE_KEY, "  "), "  "),
            (hashed_by(wc4.M.PROVENANCE_KEY), None),
        ):
            row = self.shown(raw_data=raw_data, description=text)
            assert self.staged_violators(row) == {PELLA}, (raw_data, text)

    def test_a_staged_site_passes_only_with_one_live_hero_its_thumbnail_names(self) -> None:
        row = self.shown()
        for images in (
            (),  # no image row
            ((PELLA, HERO_FILE, 0, 0),),  # a row, but no hero
            ((PELLA, HERO_FILE, 1, 1),),  # the hero row is excluded
            ((PELLA, HERO_FILE, 1, 0), (PELLA, "Second.webp", 1, 0)),  # two live heroes
            ((PELLA, "Other.webp", 1, 0),),  # the thumbnail names another file
            ((PELLA, "Other.webp", 1, 0), (PELLA, HERO_FILE, 0, 0)),  # ... a row that is no hero
            ((MERV, HERO_FILE, 1, 0),),  # another site's hero
        ):
            assert self.staged_violators(row, images=images) == {PELLA}, images
        beside = ((PELLA, HERO_FILE, 1, 0), (PELLA, "Gallery.webp", 0, 0), (PELLA, "X.webp", 1, 1))
        assert self.staged_violators(row, images=beside) == set(), "other rows are no heroes"
        for thumb in (None, "", f"/data/images/wiki/{MERV[:8]}/{HERO_FILE}", HERO_FILE):
            assert self.staged_violators(self.shown(thumbnail_url=thumb)) == {PELLA}, thumb

    def test_a_staged_site_passes_only_when_this_write_took_its_staged_reason_away(self) -> None:
        row = self.shown()
        reason = row["scope_reason"]
        for reasons in (
            (),  # no journal row of its reason
            ((900, PELLA, "D57 insert undone (x-rollback): retired", reason),),  # an undone insert
            ((900, PELLA, None, reason),),
            ((900, PELLA, STAGED_REASON, "another reason"),),  # not the reason it holds
            ((900, PELLA, STAGED_REASON, reason), (901, PELLA, "x", reason)),  # the latest decides
            ((900, MERV, STAGED_REASON, reason),),  # another site's row
        ):
            assert self.staged_violators(row, reasons=reasons) == {PELLA}, reasons
        later = ((899, PELLA, None, STAGED_REASON), (900, PELLA, STAGED_REASON, reason))
        assert self.staged_violators(row, reasons=later) == set()

    def test_the_d57_readback_counts_a_shown_site_without_its_text_or_its_picture(self) -> None:
        rows = [self.shown(), self.shown(MERV, description="Edited by hand.", thumbnail_url=None)]
        db = _sites_db(rows)
        db.execute("INSERT INTO wiki_images VALUES (?, ?, 1, 0)", (PELLA, HERO_FILE))
        count = "SELECT count(*) FROM unified_sites u WHERE NOT "
        assert db.execute(count + IL.description_checked_sql("u")).fetchone() == (1,)
        assert db.execute(count + IL.picture_confirmed_sql("u")).fetchone() == (1,)

    def test_the_d50_readback_counts_a_shown_site_without_its_text(self) -> None:
        sql = (
            "SELECT count(*) FROM unified_sites u WHERE u.source_id = 'ancient_nerds' AND "
            f"NOT {IL.dispute_enriched_sql('u')}"
        )
        one_position = ((wc4.DISPUTE_A, KEEP), (wc4.DISPUTE_B, DROP))
        for raw_data, journalled, counted in (
            (_enriched(), False, 1),
            (_enriched(), True, 0),
            # a shown site that kept one position, or has no record, is counted: never NULL
            (_enriched(one_position), True, 1),
            (None, True, 1),
        ):
            rows = [self.site(YONAGUNI, "x", description="t", country="Japan", raw_data=raw_data)]
            db = _sites_db(rows)
            if journalled:
                db.execute(
                    "INSERT INTO remediation_change_log (id, table_name, column_name, row_pk, "
                    "new_value, evidence) VALUES (1, 'unified_sites', 'description', ?, 't', ?)",
                    (YONAGUNI, _evidence()),
                )
            assert db.execute(sql).fetchone() == (counted,), (raw_data, journalled)


# ------------------------------------------------------------------------------ the planner
def site_row(sid: str, **over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": sid, "name": "Prambanan Temple", "country": "Indonesia", "site_type": "Temple complex",
        "lat": -7.75, "lon": 110.49, "period_start": 850, "period_end": None,
        "scope_status": "retired",
        "scope_reason": "E3: period_start 850 is 350 years past the rest of world cutoff of 500 AD",
        "qids": [], "has_card": False, "card_judged": False, "premise": f"premise-{sid[:8]}",
    }  # fmt: skip
    row.update(over)
    return row


def journal(sid: str, n: int, *, new: str = "retired", stamp: str = "2026-09-23_mechanical-scope-e4",
            old: str | None = None) -> dict[str, Any]:  # fmt: skip
    return {"id": n, "row_pk": sid, "old_value": old, "new_value": new, "run_stamp": stamp}


def staged_row(sid: str = PELLA, **over: Any) -> dict[str, Any]:
    """A staged D57 site as the export reads it, complete: a text its provenance hashes, one live
    hero row and the thumbnail that names its file."""
    row = site_row(
        sid, name="Pella", country="Greece", site_type="Settlement", lat=40.76, lon=22.52,
        period_start=-400, scope_reason=STAGED_REASON, has_description=True,
        description_sha256=sha256(STAGED_TEXT), check_sha256=None,
        provenance_sha256=sha256(STAGED_TEXT), hero_files=[HERO_FILE],
        thumbnail_url=f"/data/images/wiki/{sid[:8]}/{HERO_FILE}",
    )  # fmt: skip
    row.update(over)
    return row


def created(sid: str = PELLA, n: int = 700) -> dict[str, Any]:
    """The journal row of the staged insert: the site is created retired."""
    return journal(sid, n, stamp=INSERT_STAMP)


def brief(sid: str = YONAGUNI, **over: Any) -> dict[str, Any]:
    position = {"claim": "c", "holders": "geologists", "sources": [SOURCE_A]}
    record = {
        "site_id": sid, "name": "Yonaguni Monument", "desc_sha256": "a" * 64, "verdict": "dispute",
        "position_a": position, "position_b": {**position, "holders": "Kimura", "sources": [SOURCE_B]},
        "asserting": [], "note": "n", "researched_by": "field_researcher:ds-0001",
        "adjudicated_by": "adversarial:da-0001",
    }  # fmt: skip
    record.update(over)
    return record


def dispute_row(sid: str = YONAGUNI, n: int = 500, **over: Any) -> dict[str, Any]:
    row = {
        "id": n, "row_pk": sid, "run_stamp": "2026-10-30_wc-enrich-s001",
        "decision": wc4.EVIDENCE_DECISION_ENRICH, "dispute": brief(sid),
        "run": ENRICH_RUN, "record": enrichment_record(),
    }  # fmt: skip
    row.update(over)
    return row


D50_REASON_NOW = "E3: not an archaeological site (natural_formation): a sandstone formation"


def export(sites: list[dict], rows: list[dict], disputes: list[dict] = ()) -> U.Export:
    return U.Export(tuple(sites), tuple(rows), tuple(disputes), "2026-10-24 08:00:00+00", "sha")


def build(ex: U.Export) -> MP.Plan:
    return U.build_plan(ex, built_at="t", lane=IL.scope_unretire_lane(WAVE))


def skipped(plan: MP.Plan) -> dict[str, str]:
    return {v.site_id: v.reason for v in plan.skipped}


class TestThePlanner:
    def test_a_date_retirement_the_label_rule_keeps_comes_back_with_its_reason(self) -> None:
        plan = build(export([site_row(PRAMBANAN)], [journal(PRAMBANAN, 42576)]))
        got = {c.column: c for c in plan.changes}
        assert (got["scope_status"].old_value, got["scope_status"].new_value) == (
            "retired",
            "in_scope",
        )
        assert got["scope_reason"].new_value == (
            "D58 label rule (owner, 2026-10-24): rest of world, period_start 850 lies inside its "
            "window through 1500 AD; the E3 retirement no longer holds"
        )
        assert got["scope_reason"].old_value == site_row(PRAMBANAN)["scope_reason"]
        assert got["scope_status"].premise == f"premise-{PRAMBANAN[:8]}"
        sources = [e["source"] for e in got["scope_reason"].evidence]
        assert sources == ["remediation_change_log:42576", "pipeline/normalizers/dates.py"]
        assert plan.counters["d58_date"] == 1 and plan.skipped == ()

    @pytest.mark.parametrize(
        ("over", "reason"),
        [
            ({"country": "Poland", "lat": 51.56, "lon": 15.52, "period_start": 1000},
             "outside-label-window"),
            ({"country": "Japan", "lat": 34.7, "lon": 135.5, "period_start": 1583},
             "outside-label-window"),
            ({"country": "Türkiye", "lat": 37.18, "lon": 40.95, "period_start": 750},
             "label-borderline"),  # Dara: Byzantine or not is a verdict's question
            ({"country": "Cyprus", "lat": 35.1, "lon": 33.4, "period_start": 750},
             "outside-label-window"),
            ({"country": "Russia", "lat": 43.07, "lon": 132.68, "period_start": 698,
              "site_type": "Natural feature"}, "not-a-site-question-first"),  # Mount Livadiyskaya
            ({"scope_reason": "E3: period_start 1700 is 1200 years past the rest of world cutoff"},
             "retired-year-outside-label-window"),
            ({"scope_reason": "E3: period_start is past the cutoff"}, "retired-year-unread"),
            ({"country": "Lebanon", "lat": 33.58, "lon": 35.61, "period_start": 975},
             "label-borderline"),
            ({"country": "Canada", "lat": 51.6, "lon": -55.53, "period_start": 1000,
              "qids": ["Q189113"]}, "viking-subject"),
            ({"lon": None}, "label-rule-cannot-tell"),
            ({"period_start": None}, "label-rule-cannot-tell"),
            ({"country": None}, "outside-label-window"),  # an unplaced point keeps 500
            ({"country": "Republic of Serbia", "lat": 43.49, "lon": 20.53, "period_start": 1190,
              "scope_reason": "E3: period_start 1190 is past"}, "outside-label-window"),
            ({"country": "Italien", "lat": 41.9, "lon": 12.5}, "outside-label-window"),
            ({"country": "Spain", "lat": 40.74, "lon": -3.51, "period_start": 860},
             "label-open-question"),  # al-Andalus: the owner's open question
            ({"country": "Italy", "lat": 37.5, "lon": 14.0, "period_start": 1000},
             "label-open-question"),  # the Emirate of Sicily
        ],
    )  # fmt: skip
    def test_a_date_retirement_the_label_rule_does_not_keep_stays(
        self, over: dict[str, Any], reason: str
    ) -> None:
        plan = build(export([site_row(CHROBRY, **over)], [journal(CHROBRY, 1)]))
        assert plan.changes == () and skipped(plan) == {CHROBRY: reason}

    def test_only_the_numeric_cut_s_retirement_is_taken_back(self) -> None:
        """D58 takes back "the sites retired under the numeric cut": a D20 scope-window wave's
        OUT_OF_WINDOW writes the same `E3: period_start N` reason under the label window, from the
        source's date - the stored one may lie inside the window. It stays retired."""
        d20 = journal(PRAMBANAN, 9, stamp="2026-10-30_mechanical-scope-window", old="in_scope")
        stored_400 = site_row(
            PRAMBANAN, period_start=400, scope_reason="E3: period_start 1200 is past the cutoff; q"
        )
        assert skipped(build(export([stored_400], [journal(PRAMBANAN, 1), d20]))) == {
            PRAMBANAN: "not-the-numeric-cut"
        }
        museum = site_row(
            KHUSHUU, site_type="Museum", country="Mongolia", lat=47.57, lon=102.87,
            scope_reason="E3 museum rule (plan section 8.2): (Gokturk Orkhon stelae, 8th century).",
        )  # fmt: skip
        d20_museum = journal(KHUSHUU, 9, stamp="2026-10-30_mechanical-scope-window")
        assert skipped(build(export([museum], [d20_museum]))) == {KHUSHUU: "not-the-numeric-cut"}
        assert IL.NUMERIC_CUT_STAMPS == ("2026-09-23_mechanical-scope-e4",)

    def test_the_year_the_retirement_named_is_read_from_its_reason(self) -> None:
        assert U.retired_year("E3: period_start 850 is 350 years past the cutoff") == 850
        assert U.retired_year("E3: period_start -200 is past") == -200
        assert U.retired_year("E3: period_start 1200 is past the cutoff; q") == 1200
        assert U.retired_year("E3 museum rule: x") is None

    def test_only_a_journalled_retirement_is_taken_back(self) -> None:
        plan = build(export([site_row(PRAMBANAN)], []))
        assert skipped(plan) == {PRAMBANAN: "retirement-not-journalled"}
        moved = [journal(PRAMBANAN, 1), journal(PRAMBANAN, 2, new="in_scope", old="retired")]
        assert skipped(build(export([site_row(PRAMBANAN)], moved))) == {
            PRAMBANAN: "retirement-not-journalled"
        }
        again = [journal(PRAMBANAN, 1, new="in_scope"), journal(PRAMBANAN, 2)]
        assert build(export([site_row(PRAMBANAN)], again)).counters["d58_date"] == 1

    def test_a_retirement_no_decision_names_is_left_alone_and_not_listed(self) -> None:
        later = "2026-09-30_mechanical-scope-review"
        dup = site_row(DUPLICATE, scope_reason=f"duplicate_of:{PRAMBANAN}")
        nonsite = site_row(NORSE, scope_reason="E3: not an archaeological site (modern): a hotel")
        plan = build(
            export([dup, nonsite], [journal(DUPLICATE, 1, stamp=later), journal(NORSE, 2, stamp=later)])
        )  # fmt: skip
        assert plan.changes == () and plan.skipped == ()
        assert build(export([dup], [])).skipped == (), "not journalled: no decision names it"

    def test_the_numeric_cut_s_other_retirements_are_listed(self) -> None:
        """Every retirement of scope-e4 that stands is in PLAN.jsonl or SKIPPED.jsonl: its
        duplicates and its undated natural or modern places (Popping Stone, Mookambika Wildlife
        Sanctuary) are listed as `not-a-date-retirement`."""
        undated = site_row(
            NORSE, period_start=None,
            scope_reason="E3: no date, and its own source places it outside the window: x",
        )  # fmt: skip
        dup = site_row(DUPLICATE, scope_reason=f"duplicate_of:{PRAMBANAN}")
        plan = build(export([undated, dup], [journal(NORSE, 1), journal(DUPLICATE, 2)]))
        assert plan.changes == ()
        assert skipped(plan) == {
            NORSE: "not-a-date-retirement",
            DUPLICATE: "not-a-date-retirement",
        }
        assert "2026-09-23_mechanical-scope-e4" in plan.skipped[0].note
        assert plan.counters["skipped_not-a-date-retirement"] == 2

    def test_a_pinned_museum_comes_back_outside_the_medieval_old_world_only(self) -> None:
        museum = site_row(
            KHUSHUU, name="Khushuu Tsaidam Museum", site_type="Museum", country="Mongolia",
            lat=47.57, lon=102.87, period_start=2008,
            scope_reason="E3 museum rule (plan section 8.2): Plan section 8.2: one of the 3 Museum "
            "rows that leave (Gokturk Orkhon stelae, 8th century).",
        )  # fmt: skip
        raden = site_row(
            GROSS_RADEN, site_type="Museum", country="Germany", lat=53.7, lon=11.9, period_start=800,
            scope_reason="E3 museum rule (plan section 8.2): ... (Slavic settlement and temple, "
            "9th/10th century). Phase 3 wrote period_start",
        )  # fmt: skip
        other = site_row(OTHER_MUSEUM, site_type="Museum", scope_reason="E3 museum rule: x")
        moved = {**museum, "scope_reason": "E3 museum rule: another reason"}
        plan = build(
            export([museum, raden, other], [journal(s, n) for n, s in enumerate(U.MUSEUM_EXHIBITS)]
                   + [journal(OTHER_MUSEUM, 9)])
        )  # fmt: skip
        reason = next(c.new_value for c in plan.changes if c.column == "scope_reason")
        assert reason == (
            "D58 label rule (owner, 2026-10-24), museum rule: its exhibits (Gokturk Orkhon stelae, "
            "8th century) lie in the rest of world, inside the window through 1500 AD; the E3 "
            "retirement no longer holds"
        )
        assert skipped(plan) == {
            GROSS_RADEN: "museum-exhibits-out",
            OTHER_MUSEUM: "museum-not-pinned",
        }
        assert skipped(build(export([moved], [journal(KHUSHUU, 1)]))) == {
            KHUSHUU: "museum-reason-moved"
        }
        unplaced = {**museum, "country": None}
        assert skipped(build(export([unplaced], [journal(KHUSHUU, 1)]))) == {
            KHUSHUU: "museum-exhibits-out"
        }
        retyped = {**museum, "site_type": "Temple complex"}
        assert skipped(build(export([retyped], [journal(KHUSHUU, 1)]))) == {
            KHUSHUU: "museum-type-moved"
        }
        no_point = {**museum, "lon": None}
        assert skipped(build(export([no_point], [journal(KHUSHUU, 1)]))) == {
            KHUSHUU: "label-rule-cannot-tell"
        }

    def test_a_d50_site_waits_for_its_dispute_text(self) -> None:
        yonaguni = site_row(YONAGUNI, name="Yonaguni Monument", country="Japan", lat=24.4,
                            lon=123.0, period_start=None, scope_reason=D50_REASON_NOW)  # fmt: skip
        rows = [journal(YONAGUNI, 1, new="pending"), journal(YONAGUNI, 2, old="pending")]
        plan = build(export([yonaguni], rows))
        assert plan.changes == () and skipped(plan) == {YONAGUNI: "d50-no-dispute-text"}
        assert "no journal row wrote the description" in plan.skipped[0].note
        for row, says in (
            (dispute_row(decision=wc4.EVIDENCE_DECISION), "is no lane-E enrichment"),
            (dispute_row(dispute=None), "without a dispute brief"),
            (dispute_row(dispute=brief(verdict="unverified")), "is not 'dispute'"),
            (dispute_row(dispute=brief(RICHAT)), f"is of {RICHAT}"),
            (dispute_row(record=None), "carries no enrichment record of the run"),
            (
                dispute_row(record=enrichment_record(run="another-run")),
                "carries no enrichment record of the run",
            ),
            (
                dispute_row(record=enrichment_record(((wc4.DISPUTE_A, KEEP),))),
                "kept no dispute_b",
            ),
            (dispute_row(record=enrichment_record(((wc4.FACT, KEEP),))), "kept no dispute_a"),
        ):
            got = build(export([yonaguni], rows, [row]))
            assert got.changes == () and says in got.skipped[0].note, says

    def test_a_d50_site_whose_text_kept_one_position_waits(self) -> None:
        """D21: both positions are named. A position the writer appended and the verification
        dropped is not in the text, so the site is not shown on it - whichever one it is, and
        also when both were dropped and only another new sentence stayed."""
        yonaguni = site_row(YONAGUNI, name="Yonaguni Monument", country="Japan", lat=24.4,
                            lon=123.0, period_start=None, scope_reason=D50_REASON_NOW)  # fmt: skip
        rows = [journal(YONAGUNI, 2, old="pending")]
        a, b, hook = wc4.DISPUTE_A, wc4.DISPUTE_B, wc4.OPEN_QUESTION
        for sentences, says in (
            (((a, KEEP), (b, DROP)), ["kept no dispute_b"]),
            (((a, DROP), (b, KEEP)), ["kept no dispute_a"]),
            (((a, DROP), (b, DROP), (hook, KEEP)), ["kept no dispute_a", "kept no dispute_b"]),
        ):
            row = dispute_row(record=enrichment_record(sentences))
            got = build(export([yonaguni], rows, [row]))
            assert got.changes == () and skipped(got) == {YONAGUNI: "d50-no-dispute-text"}
            assert all(text in got.skipped[0].note for text in says), sentences
        kept = dispute_row(record=enrichment_record(((wc4.FACT, DROP), (a, KEEP), (b, KEEP))))
        assert build(export([yonaguni], rows, [kept])).counters["d50_disputed"] == 1

    def test_a_d50_site_with_its_dispute_text_comes_back_disputed(self) -> None:
        yonaguni = site_row(YONAGUNI, name="Yonaguni Monument", country="Japan", lat=24.4,
                            lon=123.0, period_start=None, scope_reason=D50_REASON_NOW)  # fmt: skip
        rows = [
            journal(YONAGUNI, 129629, old="pending", stamp="2026-09-30_mechanical-scope-review")
        ]
        stale = dispute_row(n=400, decision=wc4.EVIDENCE_DECISION)
        plan = build(export([yonaguni], rows, [stale, dispute_row(n=500)]))
        got = {c.column: c for c in plan.changes}
        assert got["scope_reason"].new_value == (
            "D50 disputed site (owner, 2026-10-19): shown as disputed; its description states the "
            "scholarly position and the claim, both sourced (remediation_change_log:500)"
        )
        urls = [e["url"] for e in got["scope_reason"].evidence]
        assert urls[2:] == [SOURCE_A["url"], SOURCE_B["url"]]
        assert plan.counters["d50_disputed"] == 1
        latest_bad = [dispute_row(n=500), dispute_row(n=600, dispute=None)]
        assert build(export([yonaguni], rows, latest_bad)).changes == (), "the latest row decides"

    def test_a_d50_site_waits_until_its_card_is_cleared_or_judged_against_its_text(self) -> None:
        """D50: "no card or page asserts the claim" - the card is cleared (O17), or it is one the
        card lane judged against the description the site holds (`card_judged`, the export's
        answer of the invariant's own SQL). The planner asks no journal order: a cleared card
        that an undo put back has a later journal row and is not judged."""
        rows = [journal(YONAGUNI, 129629, stamp="2026-09-30_mechanical-scope-review")]

        def yonaguni(**card: Any) -> dict[str, Any]:
            return site_row(YONAGUNI, name="Yonaguni Monument", country="Japan", lat=24.4,
                            lon=123.0, period_start=None, scope_reason=D50_REASON_NOW,
                            **card)  # fmt: skip

        for card, cleared in (
            ({"has_card": True, "card_judged": False}, False),
            ({"has_card": True, "card_judged": True}, True),
            ({"has_card": False, "card_judged": False}, True),
        ):
            plan = build(export([yonaguni(**card)], rows, [dispute_row(n=500)]))
            assert bool(plan.changes) is cleared, card
            if not cleared:
                assert skipped(plan) == {YONAGUNI: "d50-card-not-cleared"}
                assert "the card is cleared first (O17: " in plan.skipped[0].note
                assert "a clear that was undone put the old card back" in plan.skipped[0].note

    def test_the_baltic_sea_anomaly_waits_until_its_country_is_emptied(self) -> None:
        """D84 and D149: no country, no country page, no `/sites/` route - globe only. The
        un-retire shows the site only once a `country-d84-<wave>` lane has emptied its country; its
        dispute text and its card come first, as for every D50 site."""
        rows = [journal(BALTIC, 129663, stamp="2026-09-30_mechanical-scope-review")]
        text = [dispute_row(BALTIC)]

        def baltic(**over: Any) -> dict[str, Any]:
            site: dict[str, Any] = {
                "name": "Baltic Sea Anomaly", "country": "Baltic Sea", "lat": 61.38, "lon": 18.45,
                "period_start": None, "site_type": "Natural feature",
                "scope_reason": D50_REASON_NOW,
            }  # fmt: skip
            return site_row(BALTIC, **{**site, **over})

        plan = build(export([baltic()], rows, text))
        assert plan.changes == () and skipped(plan) == {BALTIC: "d84-country-not-cleared"}
        assert "it holds the country 'Baltic Sea'" in plan.skipped[0].note
        assert "a `country-d84-<wave>` lane" in plan.skipped[0].note
        assert plan.counters["skipped_d84-country-not-cleared"] == 1
        emptied = build(export([baltic(country=None)], rows, text))
        assert emptied.counters["d50_disputed"] == 1 and emptied.skipped == ()
        assert {c.new_value for c in emptied.changes if c.column == "scope_status"} == {"in_scope"}
        # its text and its card are asked first; an emptied country does not stand in for them
        assert skipped(build(export([baltic(country=None)], rows))) == {
            BALTIC: "d50-no-dispute-text"
        }
        with_card = baltic(has_card=True)
        assert skipped(build(export([with_card], rows, text))) == {BALTIC: "d50-card-not-cleared"}
        assert U.country_problem(baltic(country=None)) is None
        yonaguni = site_row(YONAGUNI, country="Japan", scope_reason=D50_REASON_NOW)
        assert U.country_problem(yonaguni) is None, "every other D50 site keeps its country"

    def test_a_d50_site_retired_for_another_reason_is_not_its_lane_s(self) -> None:
        richat = site_row(RICHAT, scope_reason="E3: period_start 1200 is past")
        plan = build(export([richat], [journal(RICHAT, 1)], [dispute_row(RICHAT)]))
        assert skipped(plan) == {RICHAT: "d50-reason-moved"}

    # -- D57: the staged inserts (D143, O12)
    def test_a_staged_site_with_its_text_and_its_picture_is_shown(self) -> None:
        plan = build(export([staged_row()], [created()]))
        got = {c.column: c for c in plan.changes}
        assert (got["scope_status"].old_value, got["scope_status"].new_value) == (
            "retired",
            "in_scope",
        )
        assert got["scope_reason"].old_value == STAGED_REASON
        assert got["scope_reason"].new_value == (
            "D57 new site (owner D143, O12 of 2026-11-10): the staged insert holds a checked "
            "description and one hero picture its thumbnail names; shown by the scope lane"
        )
        assert not got["scope_reason"].new_value.startswith(L.D57_STAGED_PREFIX)
        assert got["scope_status"].rule == "d57-staged"
        assert got["scope_status"].premise == f"premise-{PELLA[:8]}"
        assert [(e["source"], e["quote"]) for e in got["scope_reason"].evidence] == [
            ("remediation_change_log:700", f"{INSERT_STAMP}: scope_status None -> retired"),
            ("unified_sites.raw_data._description_provenance", sha256(STAGED_TEXT)),
            ("wiki_images", HERO_FILE),
        ]
        assert plan.counters["d57_staged"] == 1 and plan.skipped == ()
        A.validate_records(
            [
                A.ChangeRecord(
                    site_id=c.site_id, site_name=c.site_name, rule=c.rule, condition="x",
                    reason="scope-unretire: x", evidence=c.evidence, premise=c.premise,
                    old_value=c.old_value, new_value=c.new_value, column=c.column,
                )
                for c in plan.changes
            ],
            lane=plan.lane,
        )  # fmt: skip
        by_check = staged_row(check_sha256=sha256(STAGED_TEXT), provenance_sha256=None)
        checked = build(export([by_check], [created()]))
        assert checked.counters["d57_staged"] == 1
        assert checked.changes[0].evidence[1]["source"] == (
            "unified_sites.raw_data._description_check"
        )

    def test_a_staged_site_rolled_back_is_planned_again(self) -> None:
        """The un-retire's rollback retires the site with the reason it had: it is staged again,
        for this lane as for every other."""
        rows = [
            created(),
            journal(PELLA, 800, new="in_scope", old="retired", stamp=f"{WAVE}_mechanical-x"),
            journal(PELLA, 801, old="in_scope", stamp=f"{WAVE}_mechanical-x-rollback"),
        ]
        assert build(export([staged_row()], rows)).counters["d57_staged"] == 1

    @pytest.mark.parametrize(
        ("over", "says"),
        [
            ({"has_description": False, "description_sha256": sha256("")}, "holds no description"),
            ({"has_description": False, "description_sha256": sha256(""),
              "provenance_sha256": sha256("")}, "holds no description"),
            ({"provenance_sha256": None}, "hashed by neither"),
            ({"provenance_sha256": sha256("An older text.")}, "hashed by neither"),
            ({"provenance_sha256": None, "check_sha256": sha256("An older text.")},
             "hashed by neither"),
        ],
    )  # fmt: skip
    def test_a_staged_site_waits_for_its_checked_description(
        self, over: dict[str, Any], says: str
    ) -> None:
        plan = build(export([staged_row(**over)], [created()]))
        assert plan.changes == () and skipped(plan) == {PELLA: "d57-no-description"}
        assert says in plan.skipped[0].note
        assert plan.counters["skipped_d57-no-description"] == 1

    @pytest.mark.parametrize(
        ("over", "says"),
        [
            ({"hero_files": []}, "0 live hero row(s)"),
            ({"hero_files": [HERO_FILE, "Second.webp"]}, "2 live hero row(s)"),
            ({"thumbnail_url": None}, "its thumbnail_url is None"),
            ({"thumbnail_url": f"/data/images/wiki/{PELLA[:8]}/Other.webp"}, "its hero file is"),
            ({"thumbnail_url": f"/data/images/wiki/{MERV[:8]}/{HERO_FILE}"}, "its hero file is"),
            ({"thumbnail_url": "https://upload.wikimedia.org/x.jpg"}, "its hero file is"),
        ],
    )
    def test_a_staged_site_waits_for_its_confirmed_picture(
        self, over: dict[str, Any], says: str
    ) -> None:
        plan = build(export([staged_row(**over)], [created()]))
        assert plan.changes == () and skipped(plan) == {PELLA: "d57-no-picture"}
        assert says in plan.skipped[0].note

    def test_a_staged_site_without_text_and_picture_is_listed_for_its_text(self) -> None:
        bare = staged_row(
            has_description=False, description_sha256=sha256(""), provenance_sha256=None,
            hero_files=[], thumbnail_url=None,
        )  # fmt: skip
        ready = staged_row(MERV, name="Merv")
        plan = build(export([bare, ready], [created(), created(MERV, 701)]))
        assert {c.site_id for c in plan.changes} == {MERV}
        assert skipped(plan) == {PELLA: "d57-no-description"}

    def test_only_a_journalled_staged_retirement_is_taken_back(self) -> None:
        assert skipped(build(export([staged_row()], []))) == {PELLA: "retirement-not-journalled"}
        undone = staged_row(scope_reason="D57 insert undone (x-rollback): retired, never deleted")
        plan = build(export([undone], [created()]))
        assert plan.changes == () and plan.skipped == (), "an undone insert is no staged site"

    def test_the_planner_and_the_invariant_agree_on_text_and_picture(self) -> None:
        """`description_problem` and `picture_problem` over the export's columns answer what
        `description_checked_sql` and `picture_confirmed_sql` answer over the rows themselves."""
        thumb = f"/data/images/wiki/{PELLA[:8]}/{HERO_FILE}"
        cases: list[tuple[str | None, str | None, str | None, list[tuple[str, int, int]]]] = [
            (STAGED_TEXT, hashed_by(wc4.M.PROVENANCE_KEY), thumb, [(HERO_FILE, 1, 0)]),
            (STAGED_TEXT, hashed_by(wc4.CHECK_KEY), thumb, [(HERO_FILE, 1, 0), ("G.webp", 0, 0)]),
            (STAGED_TEXT, hashed_by(wc4.CHECK_KEY, "Older."), thumb, [(HERO_FILE, 1, 0)]),
            (STAGED_TEXT, hashed_by(wc4.M.PROVENANCE_KEY), thumb, [(HERO_FILE, 1, 1)]),
            (STAGED_TEXT, None, None, []),
            ("", hashed_by(wc4.M.PROVENANCE_KEY, ""), thumb, [(HERO_FILE, 1, 0), ("B.webp", 1, 0)]),
            (None, hashed_by(wc4.M.PROVENANCE_KEY), thumb, [("Other.webp", 1, 0)]),
            (" ", hashed_by(wc4.CHECK_KEY, " "), thumb + "x", [(HERO_FILE, 1, 0)]),
        ]
        seen = set()
        for text, raw_data, thumbnail, images in cases:
            db = _sites_db(
                [{"id": PELLA, "country": "Greece", "lat": 40.76, "lon": 22.52, "period_start": -400,
                  "description": text, "raw_data": raw_data, "thumbnail_url": thumbnail}]
            )  # fmt: skip
            db.executemany(
                "INSERT INTO wiki_images VALUES (?, ?, ?, ?)", [(PELLA, *i) for i in images]
            )
            in_sql = db.execute(
                f"SELECT {IL.description_checked_sql('u')}, {IL.picture_confirmed_sql('u')} "
                "FROM unified_sites u"
            ).fetchone()
            record = json.loads(raw_data) if raw_data else {}
            row = staged_row(
                has_description=bool((text or "").strip(" ")),
                description_sha256=sha256(text or ""),
                check_sha256=record.get(wc4.CHECK_KEY, {}).get("desc_sha256"),
                provenance_sha256=record.get(wc4.M.PROVENANCE_KEY, {}).get("desc_sha256"),
                hero_files=sorted(name for name, hero, excluded in images if hero and not excluded),
                thumbnail_url=thumbnail,
            )
            in_python = (U.description_problem(row) is None, U.picture_problem(row) is None)
            assert tuple(bool(v) for v in in_sql) == in_python, (text, raw_data, thumbnail, images)
            seen.add(in_python)
        assert seen == {(True, True), (True, False), (False, False), (False, True)}

    def test_a_shown_site_in_the_export_stops_the_plan(self) -> None:
        with pytest.raises(U.UnretireError, match="not retired"):
            build(export([site_row(PRAMBANAN, scope_status=None)], []))

    def test_the_plan_s_records_are_the_lane_s_and_its_rollback_retires_again(
        self, tmp_path: Path
    ) -> None:
        plan = build(export([site_row(PRAMBANAN)], [journal(PRAMBANAN, 1)]))
        MP.write_plan_jsonl(plan, tmp_path / "PLAN.jsonl")
        MP.write_rollback_sql(plan, tmp_path / "ROLLBACK.sql", plan_path=tmp_path / "PLAN.jsonl")
        records = A.load_records(tmp_path / "PLAN.jsonl")
        A.validate_records(records, lane=plan.lane)
        rollback = (tmp_path / "ROLLBACK.sql").read_text("utf-8")
        assert f"{WAVE}_mechanical-scope-unretire-rollback" in rollback

    def test_a_wave_is_its_first_hundred_sites(self) -> None:
        sites, rows = [], []
        for i in range(101):
            sid = f"{i:08x}-0000-4000-8000-000000000000"
            sites.append(site_row(sid))
            rows.append(journal(sid, i + 1))
        wave = U.first_wave(build(export(sites, rows)))
        assert wave.counters["wave_sites"] == 100 and wave.counters["left_for_later_waves"] == 1
        assert len({c.site_id for c in wave.changes}) == 100


# ------------------------------------------------------------------------------ the waves
def _export_text(ex_sites: list[dict], rows: list[dict], disputes: list[dict] = ()) -> str:
    lines = [json.dumps({"kind": "site", "row": s}) for s in ex_sites]
    lines += [json.dumps({"kind": "journal", "row": r}) for r in rows]
    lines += [json.dumps({"kind": "dispute", "row": d}) for d in disputes]
    lines.append(json.dumps({"kind": "snapshot", "row": {"exported_at": "2026-10-24 08:00"}}))
    return "\n".join(lines) + "\n"


class TestTheWaves:
    def write_export(self, out: Path, text: str) -> None:
        path = U.export_path(out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def test_a_wave_writes_its_files_and_is_never_replaced_or_planned_twice(
        self, tmp_path: Path
    ) -> None:
        self.write_export(tmp_path, _export_text([site_row(PRAMBANAN)], [journal(PRAMBANAN, 1)]))
        result = U.write_wave(tmp_path, WAVE, built_at="t")
        assert result["sites"] == 1 and result["lane"] == f"scope-unretire-{WAVE}"
        for name in ("PLAN.jsonl", "SKIPPED.jsonl", "PLAN.md", "ROLLBACK.sql", "SOURCE.json"):
            assert (tmp_path / WAVE / name).is_file(), name
        assert "Prambanan Temple" in (tmp_path / WAVE / "PLAN.md").read_text("utf-8")
        with pytest.raises(U.UnretireError, match="was planned from this export"):
            U.write_wave(tmp_path, WAVE + "b", built_at="t")
        self.write_export(
            tmp_path, _export_text([site_row(PRAMBANAN, name="P")], [journal(PRAMBANAN, 1)])
        )
        with pytest.raises(U.UnretireError, match="holds a plan already"):
            U.write_wave(tmp_path, WAVE, built_at="t")

    def test_a_wave_of_staged_sites_shows_the_complete_ones_and_lists_the_others(
        self, tmp_path: Path
    ) -> None:
        """O12 from the export to the statement `apply.py` sends: the site with text and picture is
        written under the lane's premise and invariant, the others stay hidden and are listed."""
        no_text = staged_row(MERV, name="Merv", provenance_sha256=None)
        no_picture = staged_row(NIHA, name="Nan Madol", hero_files=[], thumbnail_url=None)
        rows = [created(), created(MERV, 701), created(NIHA, 702)]
        self.write_export(tmp_path, _export_text([staged_row(), no_text, no_picture], rows))
        result = U.write_wave(tmp_path, WAVE, built_at="t")
        assert (result["sites"], result["d57_staged"], result["cells"]) == (1, 1, 2)
        assert result["skipped_d57-no-description"] == result["skipped_d57-no-picture"] == 1
        listed = [
            json.loads(line)
            for line in (tmp_path / WAVE / "SKIPPED.jsonl").read_text("utf-8").splitlines()
        ]
        assert {(v["site_id"], v["reason"]) for v in listed} == {
            (MERV, "d57-no-description"),
            (NIHA, "d57-no-picture"),
        }
        text = (tmp_path / WAVE / "PLAN.md").read_text("utf-8")
        assert "* **Merv**" in text and "`d57-no-picture`" in text
        lane = IL.scope_unretire_lane(WAVE)
        records = A.load_records(tmp_path / WAVE / "PLAN.jsonl")
        A.validate_records(records, lane=lane)
        assert {r.site_id for r in records} == {PELLA}
        write = A.apply_statement(records, lane)
        assert IL.as_delivered(WAVE, IL.unretire_violation_sql()) in write
        assert IL.SCOPE_UNRETIRE_PREMISE_SQL in write
        for held in (
            IL.staged_before_sql("u"),
            IL.description_checked_sql("u"),
            IL.picture_confirmed_sql("u"),
        ):
            assert held in IL.unretire_violation_sql(), held
        # no alias of the invariant is a variable of the write's block (Postgres: "r.new_value" is
        # ambiguous, the rehearsal of 2026-12-23)
        block = write[write.index("DECLARE") : write.index("BEGIN", write.index("DECLARE"))]
        declared = re.findall(r"^\s+(\w+)\s+(?:INTEGER|RECORD)", block, re.M)
        assert "r" in declared
        sql_only = re.sub(r"'[^']*'", "''", IL.unretire_violation_sql())
        for name in declared:
            assert not re.search(rf"\b{name}\.", sql_only), name
        MP.verify_pinned(
            tmp_path / WAVE / "ROLLBACK.sql",
            plan_path=tmp_path / WAVE / "PLAN.jsonl",
            expected=A.rollback_statement(records, lane),
        )
        undo = (tmp_path / WAVE / "ROLLBACK.sql").read_text("utf-8")
        assert STAGED_REASON in undo, "the rollback stages the site again"

    def test_a_wave_with_nothing_to_write_is_refused_and_says_why(self, tmp_path: Path) -> None:
        chrobry = site_row(CHROBRY, country="Poland", lat=51.56, lon=15.52, period_start=1000)
        self.write_export(tmp_path, _export_text([chrobry], [journal(CHROBRY, 1)]))
        with pytest.raises(U.UnretireError, match="outside-label-window"):
            U.write_wave(tmp_path, WAVE, built_at="t")
        assert not (tmp_path / WAVE).exists()

    def test_a_missing_export_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(U.UnretireError, match="run `export` first"):
            U.write_wave(tmp_path, WAVE, built_at="t")

    def test_the_cli_refuses_a_label_that_is_no_wave(self, capsys: pytest.CaptureFixture) -> None:
        with pytest.raises(SystemExit):
            U.main(["write", "--wave", "soon"])
        assert "is not a wave label" in capsys.readouterr().err


class TestTheExport:
    def test_the_export_is_one_read_only_snapshot_of_the_retired_and_their_journal(self) -> None:
        script = MP.tagged_export_script(U.EXPORT_PARTS)
        assert "REPEATABLE READ READ ONLY" in script
        for verb in ("INSERT", "UPDATE", "DELETE", "ALTER", "DROP", "TRUNCATE"):
            assert verb not in script.upper().replace("UPDATED_AT", ""), verb
        assert "u.scope_status = 'retired'" in U.EXPORT_SITES_SQL
        assert f"{IL.SCOPE_UNRETIRE_PREMISE_SQL} AS premise" in U.EXPORT_SITES_SQL
        assert "e.kind = 'wikidata_qid'" in U.EXPORT_SITES_SQL
        assert "AS has_card" in U.EXPORT_SITES_SQL
        # the planner's card test is the invariant's own SQL, read by the export - no twin of it
        assert f"{IL.card_judged_sql('u')} AS card_judged, " in U.EXPORT_SITES_SQL
        assert IL.card_judged_sql("u") in IL.card_cleared_sql("u")
        assert "remediation_change_log" not in IL.card_cleared_sql("u"), "no journal order"
        for column in (
            "(trim(coalesce(u.description, '')) <> '') AS has_description",
            "encode(sha256(convert_to(coalesce(u.description, ''), 'UTF8')), 'hex') "
            "AS description_sha256",
            "u.raw_data -> '_description_check' ->> 'desc_sha256' AS check_sha256",
            "u.raw_data -> '_description_provenance' ->> 'desc_sha256' AS provenance_sha256",
            "u.thumbnail_url, ",
            "FROM wiki_images w WHERE w.site_id = u.id AND w.is_hero IS TRUE AND w.is_excluded IS "
            "NOT TRUE) AS hero_files",
        ):
            assert column in U.EXPORT_SITES_SQL, column
        assert "l.column_name = 'scope_status'" in U.EXPORT_JOURNAL_SQL
        assert "l.new_value = u.description" in U.EXPORT_DISPUTE_SQL
        for sid in L.D50_DISPUTED_SITES:
            assert f"'{sid}'" in U.EXPORT_DISPUTE_SQL

    def dispute_rows(
        self, raw_data: dict[str, Any] | None, *, text: str = "A text with both positions."
    ) -> list[dict[str, Any]]:
        """What `EXPORT_DISPUTE_SQL` itself reads (run in SQLite, as the invariant's SQL is) of
        Yonaguni holding `text` and `raw_data`, and of a site that is no D50 site: journal row 400
        wrote an older text, 500 the text of the lane-E run `ENRICH_RUN` under another stamp, 600
        the other site's. `dispute` and `record` are JSON, as `row_to_json` hands them over."""
        both = "A text with both positions."
        place = {"country": "Japan", "lat": 24.4, "lon": 123.0, "period_start": None}
        rows = [
            {"id": YONAGUNI, "description": text, "raw_data": raw_data, **place},
            {"id": PRAMBANAN, "description": both, "raw_data": _enriched(), **place},
        ]
        db = _sites_db(rows)
        db.executemany(
            "INSERT INTO remediation_change_log (id, table_name, column_name, row_pk, new_value, "
            "evidence, run_stamp) VALUES (?, 'unified_sites', 'description', ?, ?, ?, ?)",
            [
                (400, YONAGUNI, "An older text.", _evidence(run="an-older-run"), "s-400"),
                (500, YONAGUNI, both, _evidence(dispute=brief()), "2026-11-12_p4-wc"),
                (600, PRAMBANAN, both, _evidence(dispute=brief(PRAMBANAN)), "2026-11-12_p4-wc"),
            ],
        )
        cursor = db.execute(U.EXPORT_DISPUTE_SQL)
        names = [column[0] for column in cursor.description]
        found = [dict(zip(names, values, strict=True)) for values in cursor]
        for row in found:
            for key in ("dispute", "record"):
                row[key] = None if row[key] is None else json.loads(row[key])
        return found

    def test_the_dispute_export_hands_the_gate_the_run_and_the_record_it_decides_on(self) -> None:
        """The planner reads the positions kept from the export's `run` and `record` alone: the run
        the journal row's evidence names (not its stamp) and the site's enrichment record (not its
        check record). The SQL is run as it is and its rows go to the planner."""
        decoy = {wc4.CHECK_KEY: enrichment_record(run="2026-11-12_p4-wc")}
        (row,) = self.dispute_rows({**_enriched(), **decoy})
        assert row == {
            "id": 500,
            "row_pk": YONAGUNI,
            "run_stamp": "2026-11-12_p4-wc",
            "decision": wc4.EVIDENCE_DECISION_ENRICH,
            "dispute": brief(),
            "run": ENRICH_RUN,
            "record": enrichment_record(),
        }
        assert U.dispute_text_problems(YONAGUNI, [row]) == []
        yonaguni = site_row(YONAGUNI, name="Yonaguni Monument", country="Japan", lat=24.4,
                            lon=123.0, period_start=None, scope_reason=D50_REASON_NOW)  # fmt: skip
        retired = [journal(YONAGUNI, 2, old="pending")]
        assert build(export([yonaguni], retired, [row])).counters["d50_disputed"] == 1
        one = ((wc4.DISPUTE_A, KEEP), (wc4.DISPUTE_B, DROP))
        for raw_data, says in (
            ({**_enriched(one), **decoy}, "kept no dispute_b"),
            (decoy, "carries no enrichment record of the run"),
            (None, "carries no enrichment record of the run"),
            (_enriched(run="another-run"), "carries no enrichment record of the run"),
        ):
            (row,) = self.dispute_rows(raw_data)
            plan = build(export([yonaguni], retired, [row]))
            assert plan.changes == () and says in plan.skipped[0].note, says
        # only the row that wrote the description the site holds now is read
        (row,) = self.dispute_rows(_enriched(run="an-older-run"), text="An older text.")
        assert (row["id"], row["run"]) == (400, "an-older-run")
        assert self.dispute_rows(_enriched(), text="A text no journal row wrote.") == []

    def test_the_export_parses_into_its_three_parts(self) -> None:
        text = _export_text([site_row(PRAMBANAN)], [journal(PRAMBANAN, 1)], [dispute_row()])
        ex = U.parse_export(text)
        assert (len(ex.sites), len(ex.journal), len(ex.disputes)) == (1, 1, 1)
        assert ex.exported_at == "2026-10-24 08:00"

    def test_the_d50_sites_are_the_six_the_scope_review_retired(self) -> None:
        assert sorted(L.D50_DISPUTED_SITES.values()) == [
            "Baltic Sea Anomaly",
            "Bosnian Pyramid of Love",
            "Bosnian Pyramid of the Moon",
            "Bosnian Pyramid of the Sun",
            "Richat Structure",
            "Yonaguni Monument",
        ]
