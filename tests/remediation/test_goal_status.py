"""The goal's status: what is open, what closes it, and which closing rows the ledger refuses."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

_REMEDIATION = Path(__file__).resolve().parents[2] / "scripts" / "remediation"
if str(_REMEDIATION) not in sys.path:
    sys.path.insert(0, str(_REMEDIATION))

import goal_status as G  # noqa: E402
from identity import common  # noqa: E402
from site_review import questions as QU  # noqa: E402

A = "aaaaaaaa-0000-4000-8000-000000000001"
B = "bbbbbbbb-0000-4000-8000-000000000002"
REVIEWED = "2026-12-22T10:00:00+00:00"
LATER = "2026-12-23T10:00:00+00:00"
NOW = "2026-12-24T00:00:00+00:00"
CLEAN = G.Machine(0, 50 * 10**9)


def live_site(sid: str, **fields: Any) -> dict[str, Any]:
    full = {
        "site_id": sid, "name": sid[:1].upper(), "source_record_id": sid, "description_chars": 400,
        "plain_chars": 380,
        "has_card": True, "has_picture": True, "has_period": True, "has_type": True,
        "has_source": True,
    }  # fmt: skip
    return {**full, **fields}


def new_sites(count: int) -> list[dict[str, Any]]:
    return [
        live_site(f"{n:08d}-0000-4000-8000-000000000000", source_record_id=f"d57-Q{n}")
        for n in range(1, count + 1)
    ]


def live(*sites: dict[str, Any], last_write: str | None = None) -> G.Live:
    return G.Live(
        {s["site_id"]: s for s in sites}, 0 if last_write is None else 5, last_write,
        "2026-12-24 00:00:00+00",
    )  # fmt: skip


def review(sid: str, number: int = 1, at: str = REVIEWED, **aspects: Any) -> dict[str, Any]:
    entries = {aspect: {"status": statuses[0]} for aspect, statuses in QU.ASPECTS.items()}
    return {"site_id": sid, "round": number, "at": at, "aspects": {**entries, **aspects}}


def closing(outcome: str, aspect: str = "card", at: str = LATER, **fields: Any) -> dict[str, Any]:
    row = {
        "site_id": A, "aspect": aspect, "outcome": outcome, "evidence": {"path": "x"}, "by": "lane",
        "at": at,
    }  # fmt: skip
    return {**row, **fields}


def points(site: dict[str, Any], rows: list[Any], ledger: list[Any]) -> list[tuple[str, str]]:
    found = G.open_points(live(site), rows, ledger)
    return [(point.aspect, point.kind) for point in found]


WRONG = {"status": "wrong", "detail": "x"}


# ------------------------------------------------------------------------------------ what is open
def test_a_site_without_a_review_row_is_open() -> None:
    assert points(live_site(A), [], []) == [("review", G.UNREVIEWED)]
    assert points(live_site(A), [review(A)], []) == []


@pytest.mark.parametrize(
    ("field", "aspect"),
    [
        ({"description_chars": 0}, "description"),
        ({"description_chars": 299}, "description"),
        ({"has_card": False}, "card"),
        ({"has_picture": False}, "picture"),
        ({"has_period": False}, "period"),
        ({"has_type": False}, "site_type"),
        ({"has_source": False}, "source_url"),
    ],
)
def test_a_gap_in_production_is_open_until_nothing_citable_is_on_record(
    field: dict[str, Any], aspect: str
) -> None:
    site, rows = live_site(A, **field), [review(A)]
    assert points(site, rows, []) == [(aspect, G.GAP)]
    for outcome, still_open in (
        ("no-source", False), ("owner", False), ("fixed", True), ("confirmed", True),
    ):  # fmt: skip
        assert bool(points(site, rows, [closing(outcome, aspect)])) is still_open, outcome


def test_a_description_of_300_characters_is_no_gap() -> None:
    assert points(live_site(A, description_chars=300), [review(A)], []) == []


def test_a_gap_filled_in_production_needs_no_row() -> None:
    assert points(live_site(A), [review(A, card={"status": "missing"})], []) == []


@pytest.mark.parametrize("outcome", G.OUTCOMES)
def test_every_outcome_closes_a_finding_when_it_is_later_than_the_review(outcome: str) -> None:
    rows = [review(A, card=WRONG)]
    assert points(live_site(A), rows, []) == [("card", G.WRONG)]
    assert points(live_site(A), rows, [closing(outcome)]) == []
    assert points(live_site(A), rows, [closing(outcome, at=REVIEWED)]) == [("card", G.WRONG)]
    assert points(live_site(A), rows, [closing(outcome, "picture")]) == [("card", G.WRONG)]


def test_a_wrong_card_that_was_cleared_leaves_the_gap_open() -> None:
    site, rows = live_site(A, has_card=False), [review(A, card=WRONG)]
    assert points(site, rows, [closing("fixed")]) == [("card", G.GAP)]
    later = closing("no-source", at="2026-12-23T11:00:00+00:00")
    assert points(site, rows, [closing("fixed"), later]) == []


def test_the_latest_round_counts_and_opens_a_closed_aspect_again() -> None:
    first, ledger = review(A, card=WRONG), [closing("fixed")]
    second = review(A, 2, at="2026-12-23T12:00:00+00:00", card={"status": "unclear", "detail": "x"})
    assert points(live_site(A), [first, second], ledger) == [("card", G.UNCLEAR)]
    assert points(live_site(A), [first, review(A, 2)], []) == []


def test_a_finding_of_the_second_look_is_open_until_a_later_row_closes_it() -> None:
    first, after = review(A, card=WRONG), "2026-12-23T12:00:00+00:00"
    second = {"site_id": A, "at": after, "aspects": {"card": {"status": "unclear", "detail": "y"}}}

    def kinds(*ledger: dict[str, Any]) -> list[tuple[str, str]]:
        found = G.open_points(live(live_site(A)), [first], ledger, [second])
        return [(point.aspect, point.kind) for point in found]

    assert points(live_site(A), [first], [closing("fixed")]) == []
    assert kinds(closing("fixed")) == [("card", G.UNCLEAR)]
    assert kinds(closing("fixed", at="2026-12-23T13:00:00+00:00")) == []
    # what it does not name keeps the word of the review
    nothing = {**second, "aspects": {}}
    assert [p.kind for p in G.open_points(live(live_site(A)), [first], [], [nothing])] == [G.WRONG]
    assert G.open_points(live(live_site(A)), [review(A)], [], [nothing]) == []


def test_the_time_that_counts_is_that_of_the_finding(tmp_path: Path) -> None:
    after = "2026-12-23T12:00:00+00:00"
    second = {"site_id": A, "at": after, "aspects": {"card": WRONG}}
    folder = tmp_path / "campaign"
    (folder / "review").mkdir(parents=True)
    (folder / "second").mkdir()
    common.write_jsonl(folder / G.REVIEW, [review(A, name=WRONG)])
    common.write_jsonl(folder / G.SECOND, [second])
    (tmp_path / "x").write_text("nothing found", encoding="utf-8")

    def close(aspect: str, at: str) -> dict[str, Any]:
        rows = [closing("owner", aspect, at=at)]
        return G.close(folder, rows, root=tmp_path, read=lambda _: [], clock=lambda: NOW)

    assert "closes nothing" in close("card", LATER)["problems"][0]
    assert close("name", LATER)["appended"] == 1
    assert close("card", "2026-12-23T12:00:01+00:00")["appended"] == 1


def test_a_second_look_at_a_site_nobody_reviewed_is_refused() -> None:
    with pytest.raises(G.GoalError, match="no review row"):
        G.standing([review(A)], [{"site_id": B, "at": LATER, "aspects": {}}])


def test_scope_and_duplicate_findings_are_open_and_a_retired_twin_closes_its_own() -> None:
    out = {"status": "out", "detail": "x"}
    same = {"status": "same_place", "of": B, "detail": "x"}
    rows = [review(A, scope=out, duplicate=same), review(B)]
    both = G.open_points(live(live_site(A), live_site(B)), rows, [])
    assert [(p.aspect, p.kind, p.package) for p in both] == [
        ("duplicate", G.WRONG, "P4"), ("scope", G.WRONG, "P4"),
    ]  # fmt: skip
    assert points(live_site(A), rows, []) == [("scope", G.WRONG)]


def test_every_aspect_has_columns_and_a_package() -> None:
    assert {*G.ASPECT_COLUMNS, "identity"} == {*QU.ASPECTS, G.LANGUAGE}
    assert set(G.IDENTITY_COLUMNS) == set(QU.IDENTITY_PART)
    assert set(G.PACKAGE_OF) == {*QU.ASPECTS, "review", G.NEW_SITE, G.LANGUAGE, G.OUTSIDE}


def test_new_sites_are_open_until_visible_or_closed() -> None:
    assert G.new_sites_open(live(live_site(A)), []) == 37
    # a March record id that happens to start with d57 is no new site
    odd = live_site(A, source_record_id="d570a6d4-f4a9-4a82-856f-e66c4b55d056")
    ledger = [closing("owner", G.NEW_SITE, site_id="d57-Q99")]
    assert G.new_sites_open(live(odd, *new_sites(2)), ledger) == 34


# ------------------------------------------------------------------------ spot check and close-out
def spot(errors: int = 0, unclear: int = 0, unread: int = 0, total: int = 100) -> dict[str, Any]:
    results = ["error"] * errors + ["unclear"] * unclear + [None] * unread
    results += ["ok"] * (total - len(results))
    sites = [{"site_id": str(n), "name": "x", "result": r} for n, r in enumerate(results)]
    return {"seed": 5, "n": total, "drawn_at": LATER, "sites": sites}


@pytest.mark.parametrize(
    ("record", "last_write", "expected"),
    [
        (spot(3, 10), None, []),
        (spot(3, 10), "2026-12-23 09:59:59+00", []),
        (spot(4), None, ["4 Sites mit Fehler"]),
        (spot(0, 11), None, ["11 Sites unklar"]),
        (spot(unread=1), None, ["1 Sites ungelesen"]),
        (spot(total=99), None, ["weniger als 100"]),
        (spot(), "2026-12-23 10:00:00+00", ["vor dem letzten Produktionswrite"]),
        (None, None, ["noch nicht gezogen"]),
    ],
)
def test_the_spot_checks_limits(record: Any, last_write: str | None, expected: list[str]) -> None:
    _, problems = G.spot_problems(record, last_write)
    assert len(problems) == len(expected)
    assert all(word in problem for word, problem in zip(expected, problems, strict=True))


def test_an_unknown_spot_check_result_is_refused() -> None:
    record = spot()
    record["sites"][0]["result"] = "fine"
    with pytest.raises(G.GoalError, match="fine"):
        G.spot_problems(record, None)


@pytest.fixture
def closeout(tmp_path: Path) -> dict[str, Any]:
    (tmp_path / "export.txt").write_text("shown: 4866\ndiffering sites: 0\n", encoding="utf-8")
    (tmp_path / "stats.txt").write_text('{\n "cells": 0,\n "skipped": 14\n}\n', encoding="utf-8")
    return {
        "export_check": {"at": LATER, "raw": "export.txt"},
        "card_stats_confirm": {"at": LATER, "raw": "stats.txt"},
    }


def test_the_close_out_reads_the_raw_output(closeout: dict[str, Any], tmp_path: Path) -> None:
    assert G.closeout_problems(closeout, "2026-12-23 09:00:00+00", tmp_path)[1] == []
    late = G.closeout_problems(closeout, "2026-12-23 11:00:00+00", tmp_path)[1]
    assert len(late) == 2 and all("älter als der letzte" in problem for problem in late)
    assert len(G.closeout_problems({}, None, tmp_path)[1]) == 2
    (tmp_path / "export.txt").write_text("differing sites: 12\n", encoding="utf-8")
    (tmp_path / "stats.txt").unlink()
    first, second = G.closeout_problems(closeout, None, tmp_path)[1]
    assert "kein sauberes Ergebnis" in first and "fehlt" in second


def test_the_machine_must_be_clean_and_have_room() -> None:
    assert G.machine_problems(CLEAN)[1] == []
    assert len(G.machine_problems(G.Machine(2, 15 * 10**9))[1]) == 2
    assert G.machine_problems(G.Machine(0, 15 * 10**9 + 1))[1] == []


# ----------------------------------------------------------------------- the rounds of 2026-12-24
def reading(sid: str = A, **fields: Any) -> dict[str, Any]:
    return {
        "site_id": sid,
        "langs": ["el", "de"],
        "at": LATER,
        "extend": None,
        "found": {},
        **fields,
    }


def finished_rounds(unread: int = 0, no_page: int = 0) -> G.Rounds:
    """Both rounds read to the end, the first sites of them visible (`new_sites`)."""
    ids = [site["site_id"] for site in new_sites(G.LANGUAGE_COUNT)]
    return G.Rounds(
        [{"site_id": sid, "home": "el", "langs": ["el", "de"]} for sid in ids],
        [reading(sid) for sid in ids[unread:]],
        [{"site_id": sid} for sid in ids[: G.OUTSIDE_COUNT]],
        [{"site_id": sid, "at": LATER, "result": "ok"} for sid in ids[no_page : G.OUTSIDE_COUNT]],
    )


AFTER = "2026-12-23T12:00:00+00:00"


@pytest.mark.parametrize(
    ("read", "chars", "ledger", "second", "kind"),
    [
        (None, 500, [], [], G.UNREVIEWED),
        (reading(langs=["de"]), 500, [], [], G.UNREVIEWED),  # not the language of the country
        (reading(langs=["de", "el", "fr"]), 500, [], [], None),
        (reading(extend="facts"), 449, [], [], G.GAP),
        (reading(extend="facts"), 450, [], [], None),
        (reading(extend="nothing"), 100, [], [], None),
        (reading(extend="facts"), 100, [closing("fixed", G.LANGUAGE, at=AFTER)], [], None),
        (reading(extend="facts"), 100, [closing("no-source", G.LANGUAGE, at=AFTER)], [], None),
        (reading(extend="facts"), 100, [closing("fixed", G.LANGUAGE)], [], G.GAP),  # not later
        (reading(extend="facts"), 100, [closing("fixed", "description", at=AFTER)], [], G.GAP),
        (reading(found={"card:error": 1}), 500, [], [], G.UNCLEAR),
        (reading(found={"card:error": 1}), 500, [], ["card"], None),
        (reading(found={"card:error": 1}), 500, [], ["description"], G.UNCLEAR),
        (reading(found={"card:unclear": 1}), 500, [closing("owner", at=REVIEWED)], [], None),
        (reading(found={"card:unclear": 1}), 500, [closing("fixed", at=REVIEWED)], [], G.UNCLEAR),
        (reading(found={"card:settled": 1}), 500, [], [], None),
    ],
)
def test_what_is_open_of_the_language_check(
    read: Any, chars: int, ledger: list[Any], second: list[str], kind: str | None
) -> None:
    rounds = G.Rounds([{"site_id": A, "home": "el", "langs": ["el", "de"]}], [read] if read else [])
    looks = [{"site_id": A, "handoff": "x/lang-1", "aspects": {a: WRONG}} for a in second]
    # the same finding of another look is not the one of this round
    looks.append({"site_id": A, "handoff": "x/pages-4", "aspects": {"card": WRONG}})
    found = G.round_points(live(live_site(A, plain_chars=chars)), rounds, ledger, looks)
    assert [(p.aspect, p.kind) for p in found] == ([] if kind is None else [(G.LANGUAGE, kind)])
    assert G.round_points(live(live_site(B)), rounds, ledger, looks) == []  # retired since


def test_a_page_outside_wikipedia_is_read_or_on_record_as_not_found() -> None:
    rounds = G.Rounds(outside=[{"site_id": A}, {"site_id": B}], outside_read=[{"site_id": B}])
    [point] = G.round_points(live(live_site(A), live_site(B)), rounds, [])
    assert (point.site_id, point.aspect, point.package) == (A, G.OUTSIDE, "P9")


def test_a_shortened_list_is_no_finished_round() -> None:
    assert finished_rounds().problems() == []
    assert len(G.Rounds().problems()) == 2


def test_a_row_of_the_language_check_answers_its_reading(folder: Path) -> None:
    fixed = closing("fixed", G.LANGUAGE, at=AFTER, evidence={"run_stamp": "cards-1"})
    text = write(1, table_name="unified_sites", column_name="description")
    late = {**text, "applied_at": "2026-12-23 11:00:00+00"}
    assert "no review row" in close(folder, [fixed], [late])["problems"][0]
    common.write_jsonl(folder / G.LANGUAGE_READ, [reading()])
    assert "before the review" in close(folder, [fixed], [text])["problems"][0]
    assert (
        "nothing of language"
        in close(folder, [fixed], [{**late, **{"column_name": "name"}}])["problems"][0]
    )
    assert close(folder, [fixed], [late])["appended"] == 1


# ------------------------------------------------------------------------------------ the verdict
def test_the_goal_is_reached_only_when_every_part_holds(
    closeout: dict[str, Any], tmp_path: Path
) -> None:
    now = live(*new_sites(37), last_write="2026-12-23 09:00:00+00")
    rows = [review(sid) for sid in now.sites]
    read = finished_rounds()
    good = G.Campaign(rows, [], spot(), closeout, (), read)
    lines, open_ = G.status_lines(now, good, CLEAN, tmp_path)
    assert lines[-1] == "ZIEL ERREICHT: JA" and open_ == []
    for campaign, machine in (
        (G.Campaign(rows[1:], [], spot(), closeout, (), read), CLEAN),
        (G.Campaign(rows, [], None, closeout, (), read), CLEAN),
        (G.Campaign(rows, [], spot(), {}, (), read), CLEAN),
        (G.Campaign(rows, [], spot(), closeout), CLEAN),
        (G.Campaign(rows, [], spot(), closeout, (), finished_rounds(unread=1)), CLEAN),
        (G.Campaign(rows, [], spot(), closeout, (), finished_rounds(no_page=1)), CLEAN),
        (good, G.Machine(1, 50 * 10**9)),
    ):
        lines, _ = G.status_lines(now, campaign, machine, tmp_path)
        at = lines.index("ZIEL ERREICHT: NEIN")
        assert lines[at + 1 :] and all(line.startswith("- ") for line in lines[at + 1 :])


def test_the_table_counts_sites_per_package_and_fits_40_lines(tmp_path: Path) -> None:
    site = live_site(A, has_card=False, has_period=False, has_type=False, has_picture=False)
    rows = [review(A, name=WRONG, identity=WRONG, description=WRONG)]
    lines, _ = G.status_lines(live(site, live_site(B)), G.Campaign(rows, [], spot(9, 20, 5, 90), {}),
                              G.Machine(3, 1), tmp_path)  # fmt: skip
    assert len(lines) <= 40
    [fields] = [line for line in lines if line.startswith("P5")]
    assert fields.split() == ["P5", "Felder", "1", "1", "0", "2"]
    assert "- P1 Prüfung aller Sites: 1 Sites offen" in lines


def test_the_read_is_one_read_only_transaction_over_visible_sites() -> None:
    script = G.live_script()
    assert "READ ONLY" in script and script.count("BEGIN") == 1 and G.SHOWN in script
    assert "is_excluded IS NOT TRUE" in script


def test_an_unfinished_or_empty_read_is_no_status() -> None:
    journal = {"kind": "journal", "row": {"writes": 0, "last_write": None}}
    end = {"kind": "snapshot", "row": {"exported_at": NOW}}
    with pytest.raises(G.GoalError, match="did not answer"):
        G.parse_live("\n".join(map(json.dumps, (journal, end))))
    with pytest.raises(G.PlanError):
        G.parse_live(json.dumps({"kind": "site", "row": live_site(A)}))


# ------------------------------------------------------------------------------------ the ledger
def write(number: int, **fields: Any) -> dict[str, Any]:
    row = {
        "id": number, "applied_at": "2026-12-22 12:00:00.5+00", "run_stamp": "cards-1",
        "table_name": "card_stats", "column_name": "card_description", "row_pk": A, "site_id": A,
    }  # fmt: skip
    return {**row, **fields}


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    common.write_jsonl(tmp_path / G.REVIEW, [review(A, card=WRONG)])
    (tmp_path / "answer.json").write_text(
        json.dumps({"text": json.dumps({"quote": "Drei Wälle\nund ein Tor"})}), encoding="utf-8"
    )
    return tmp_path


def close(folder: Path, rows: list[dict[str, Any]], journal: Any = ()) -> dict[str, Any]:
    def read(sql: str) -> list[dict[str, Any]]:
        assert A in sql and "remediation_change_log" in sql
        return list(journal)

    return G.close(folder, rows, root=folder, read=read, clock=lambda: NOW)


def ledger(folder: Path) -> list[dict[str, Any]]:
    path = folder / G.LEDGER
    return common.read_jsonl(path) if path.exists() else []


FIXED = closing("fixed", evidence={"run_stamp": "cards-1"})


def test_a_proven_fixed_is_appended_once(folder: Path) -> None:
    assert close(folder, [FIXED], [write(1)])["appended"] == 1
    assert close(folder, [FIXED], [write(1)]) == {"appended": 0, "known": 1, "outcomes": {}}
    assert ledger(folder) == [FIXED]


@pytest.mark.parametrize(
    ("journal", "expected"),
    [
        ([], "holds no write of 'cards-1'"),
        ([write(1, run_stamp="other")], "holds no write of 'cards-1'"),
        ([write(1, column_name="mystery")], "wrote card_stats.mystery, nothing of card"),
        ([write(1, applied_at="2026-12-22 09:59:59+00")], "wrote before the review"),
        ([write(1), write(2, run_stamp="cards-1-rollback")], "was rolled back"),
    ],
)
def test_a_false_fixed_is_refused_and_nothing_is_appended(
    folder: Path, journal: list[Any], expected: str
) -> None:
    good = closing("owner", "name", evidence={"path": "answer.json"})
    out = close(folder, [good, FIXED], journal)
    assert out["appended"] == 0 and len(out["problems"]) == 1
    assert expected in out["problems"][0] and out["problems"][0].startswith(f"{A} card")
    assert ledger(folder) == []


def test_a_rollback_of_another_cell_or_before_the_write_leaves_it_proven(folder: Path) -> None:
    journal = [
        write(1, run_stamp="cards-0-rollback"),
        write(2),
        write(3, run_stamp="x-rollback", column_name="mystery"),
    ]
    assert close(folder, [FIXED], journal)["appended"] == 1


def test_the_stamp_of_a_rollback_proves_nothing(folder: Path) -> None:
    row = closing("fixed", evidence={"run_stamp": "cards-1-rollback"})
    journal = [write(1), write(2, run_stamp="cards-1-rollback")]
    out = close(folder, [row], journal)
    assert out["appended"] == 0 and "it put the old value back" in out["problems"][0]


CELLS = {
    "qid": write(
        1, table_name="site_external_ids", column_name="value", row_pk=f"{A}/wikidata_qid"
    ),
    "title": write(
        1, table_name="site_external_ids", column_name="value", row_pk=f"{A}/enwiki_title"
    ),
    "link": write(1, table_name="unified_sites", column_name="source_url"),
    "text": write(1, table_name="unified_sites", column_name="description"),
    "card": write(1),
    "hero": write(1, table_name="wiki_images", column_name="is_hero", row_pk="77"),
    "thumb": write(1, table_name="unified_sites", column_name="thumbnail_url"),
    "credit": write(1, table_name="wiki_images", column_name="author", row_pk="77"),
    "alias": write(1, table_name="unified_site_names", column_name="site_id", row_pk="5"),
    "other name": write(1, table_name="unified_site_names", column_name="name", row_pk="5"),
    "name": write(1, table_name="unified_sites", column_name="name"),
    "start": write(1, table_name="unified_sites", column_name="period_start"),
    "label": write(1, table_name="unified_sites", column_name="period_name"),
}


@pytest.mark.parametrize(
    ("aspect", "part", "fixed_by"),
    [
        ("picture", None, {"hero", "thumb"}),
        ("name", None, {"name", "other name"}),
        ("period", None, {"start"}),
        ("identity", "article", {"link", "title"}),
        ("identity", "item", {"qid"}),
        ("identity", "description", {"text"}),
        ("identity", "card", {"card"}),
        ("identity", "picture", {"hero", "thumb"}),
        ("identity", None, set()),  # the review found it ok
    ],
)
def test_only_a_write_to_what_was_judged_fixes_it(
    aspect: str, part: str | None, fixed_by: set[str]
) -> None:
    found = {"status": "wrong", "detail": "x"} if part is None else {**WRONG, "part": part}
    row = closing("fixed", aspect, evidence={"run_stamp": "cards-1"})
    judged = G.standing([review(A, **{aspect: found})])[A]
    proven = {name for name, cell in CELLS.items() if G.prove_fixed(row, judged, [cell]) is None}
    assert proven == fixed_by


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        (closing("confirmed", evidence={"path": "gone.json", "quote": "Drei Wälle"}), "not exist"),
        (closing("confirmed", evidence={"path": "answer.json"}), "needs a quote"),
        (
            closing("confirmed", evidence={"path": "answer.json", "quote": "Vier Wälle und"}),
            "is not in answer.json",
        ),
        (closing("no-source", evidence={"path": "gone.json"}), "does not exist"),
        (closing("owner", evidence={}), "does not exist"),
        (closing("fixed", evidence={}), "needs evidence.run_stamp"),
        (closing("done"), "no outcome"),
        (closing("owner", "parent"), "no aspect"),
        (closing("owner", evidence="x"), "not an object"),
        (closing("owner", by=" "), "needs by"),
        (closing("owner", at="2026-12-23T10:00:00"), "no time zone"),
        (closing("owner", at="2026-12-25T10:00:00+00:00"), "in the future"),
        (closing("owner", at=REVIEWED), "closes nothing"),
        (closing("owner", site_id=B), "no review row"),
        ({**closing("owner"), "note": "x"}, "exactly the keys"),
        (closing("owner", G.NEW_SITE), "named by its record"),
        (closing("fixed", G.NEW_SITE, site_id="d57-Q1"), "by being visible"),
    ],
)
def test_the_ledger_refuses(folder: Path, row: dict[str, Any], expected: str) -> None:
    out = close(folder, [row], [write(1)])
    assert out["appended"] == 0 and expected in out["problems"][0]
    assert ledger(folder) == []


def test_the_other_outcomes_are_appended_with_their_file(folder: Path) -> None:
    rows = [
        closing("confirmed", evidence={"path": "answer.json", "quote": "Drei Wälle und ein Tor"}),
        closing("no-source", "period", evidence={"path": "answer.json"}),
        closing("owner", "name", evidence={"path": str(folder / "answer.json")}),
        closing("owner", G.NEW_SITE, site_id="d57-Q12", evidence={"path": "answer.json"}),
    ]
    assert close(folder, rows)["outcomes"] == {"confirmed": 1, "no-source": 1, "owner": 2}
    assert len(ledger(folder)) == 4


# ------------------------------------------------------------------------------------ the draw
def test_a_draw_is_repeatable_and_an_earlier_one_is_kept(tmp_path: Path) -> None:
    sites = live(*new_sites(37))
    G.draw(tmp_path, sites, 5, 1)
    first = json.loads((tmp_path / G.SPOTCHECK).read_text(encoding="utf-8"))
    assert len({row["site_id"] for row in first["sites"]}) == 5
    assert {row["result"] for row in first["sites"]} == {None}
    assert first["drawn_at"] == sites.read_at
    with pytest.raises(G.GoalError, match="new seed"):
        G.draw(tmp_path, sites, 5, 1)
    G.draw(tmp_path, sites, 5, 2)
    kept = json.loads((tmp_path / "SPOTCHECK-1.json").read_text(encoding="utf-8"))
    assert kept == first
    with pytest.raises(G.GoalError, match="new seed"):
        G.draw(tmp_path, sites, 5, 1)


def test_the_command_line(folder: Path, capsys: Any, monkeypatch: Any) -> None:
    now = live(live_site(A))
    monkeypatch.setattr(G, "read_live", lambda: now)
    monkeypatch.setattr(G, "read_machine", lambda root: CLEAN)
    # the command line keeps the real clock: every time here lies before the campaign's first day ends
    common.write_jsonl(folder / G.REVIEW, [review(A, at="2026-12-21T00:00:00+00:00", card=WRONG)])
    fixed = {**FIXED, "at": "2026-12-21T02:00:00+00:00"}
    done = write(1, applied_at="2026-12-21 01:00:00+00")
    monkeypatch.setattr(G, "psql_json_reader", lambda **options: lambda sql: [done])
    camp = ["--campaign", str(folder)]
    assert G.main([*camp, "--out", str(folder / "open.jsonl")]) == 0
    assert "ZIEL ERREICHT: NEIN" in capsys.readouterr().out
    assert common.read_jsonl(folder / "open.jsonl")[0]["package"] == "P2"
    common.write_jsonl(folder / "rows.jsonl", [fixed])
    assert G.main(["close", *camp, "--from", str(folder / "rows.jsonl")]) == 0
    common.write_jsonl(folder / "rows.jsonl", [closing("done")])
    assert G.main(["close", *camp, "--from", str(folder / "rows.jsonl")]) == 1
    assert "NOTHING APPENDED" in capsys.readouterr().err
    assert G.main(["draw", *camp, "--n", "1", "--seed", "7"]) == 0
    assert G.main(["draw", *camp, "--n", "1", "--seed", "7"]) == 2
    assert G.main(["status", "--campaign", str(folder / "none")]) == 2
