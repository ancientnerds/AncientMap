"""Retirements on two agreeing answers (`mechanical/scope_agree.py`, D162).

DB-less and offline: the live read is a fixture, the answers are real handoff files in a temporary
directory, every cited page is stored beforehand. Each refusal is asserted by what it produces.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "scripts" / "remediation") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts" / "remediation"))

import opus_handoff as OH  # noqa: E402
from identity.rounds import AnswerError  # noqa: E402
from mechanical import apply as MA  # noqa: E402
from mechanical import scope_agree as S  # noqa: E402
from mechanical.lane import resolve_lane  # noqa: E402
from mechanical.plan import PlanError  # noqa: E402

from tests.remediation.identity_b_fixtures import FakeClient, html, store  # noqa: E402

WAVE = "2026-12-22"
SID = "0a0a0a0a-0000-4000-8000-000000000001"
NAME = "Newtown Bandstand"
ONE = {"url": "https://town.example/history", "quote": "The bandstand was built in 1898"}
TWO = {"url": "https://heritage.example/list/7", "quote": "nothing older is known on this plot"}
PROMPT = f"id: {SID}\nname: {NAME}\npoint: 45.5, 9.25\n"


def answer(
    root: Path,
    stage: str,
    data: dict[str, Any],
    *,
    by: str,
    prompt: str = PROMPT,
    label: str = SID,
    at: str = "2026-12-22T10:00:00+00:00",
) -> str:
    """One question exported and answered through the real handoff writer; the answer's path."""
    OH.export(root, batch_id="r1-b01", stage=stage, label=label, field=None, prompt=prompt)
    OH.write_answer(
        root,
        batch_id="r1-b01",
        stage=stage,
        label=label,
        text=json.dumps({"site_id": label, "why": "w", **data}),
        answered_by=by,
        model=OH.OPUS_5_6_MODEL,
        now=lambda: at,
    )
    return (root / OH.answer_relpath("r1-b01", stage, label)).as_posix()


def row(tmp: Path, verdict: str = "RETIRE", **over: Any) -> dict[str, Any]:
    first = {"verdict": verdict, "found_start": None, "kind": None, "quotes": [ONE], **over}
    a = answer(tmp / "h1", "web", first, by="web:b01")
    b = answer(
        tmp / "h2",
        "recheck",
        {"verdict": "CONFIRM", "quotes": [TWO]},
        by="adversarial:b01",
        prompt=PROMPT + f"THE PROPOSAL (verdict {verdict})\n",
        at="2026-12-22T11:00:00+00:00",
    )
    return {
        "site_id": SID,
        "verdict": verdict,
        "reason": "A bandstand of 1898, nothing ancient there.",
        "first": {"answer_path": a, **ONE},
        "second": {"answer_path": b, **TWO},
    }


def live(**over: Any) -> dict[str, Any]:
    return {
        "site_id": SID,
        "source_id": "ancient_nerds",
        "name": NAME,
        "site_type": "Temple",
        "country": "Italy",
        "lat": 45.5,
        "lon": 9.25,
        "period_start": None,
        "period_end": None,
        "scope_status": None,
        "scope_reason": None,
        "premise": f"{NAME} | Temple",
        **over,
    }


@pytest.fixture
def planned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """`plan(rows, live row)` with the lane's directory and pages in `tmp_path`."""
    out = tmp_path / "lane"
    monkeypatch.setattr(S, "lane_dir", lambda lane: out)
    store(out / S.PAGES_DIR, ONE["url"], html(ONE["quote"]))
    store(out / S.PAGES_DIR, TWO["url"], html(TWO["quote"]))

    def run(rows: list[dict[str, Any]], *now: dict[str, Any]) -> tuple[dict[str, Any], list, list]:
        file = tmp_path / "AGREED_INPUT.jsonl"
        file.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        report = S.plan(WAVE, file, read=lambda sql: list(now or (live(),)), http=FakeClient)
        cells = [
            json.loads(line)
            for line in (
                (out / "PLAN.jsonl").read_text(encoding="utf-8").splitlines()
                if (out / "PLAN.jsonl").exists()
                else []
            )
        ]
        skips = [
            json.loads(line)
            for line in (out / "SKIPPED.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        return report, cells, skips

    run.out = out  # type: ignore[attr-defined]
    return run


def test_two_agreeing_answers_retire_the_site_with_both_quotes_in_the_evidence(
    planned, tmp_path: Path
) -> None:
    report, cells, skips = planned([row(tmp_path)])
    assert report["sites"] == 1 and not skips
    assert {(c["column"], c["old_value"], c["new_value"]) for c in cells} == {
        ("scope_status", None, "retired"),
        (
            "scope_reason",
            None,
            "E3: not an archaeological site (modern): A bandstand of 1898, nothing ancient there.",
        ),
    }
    for c in cells:
        quotes = [(e["url"], e["quote"]) for e in c["evidence"]]
        assert (ONE["url"], ONE["quote"]) in quotes and (TWO["url"], TWO["quote"]) in quotes
        assert any("D162" in e["source"] for e in c["evidence"])
        assert any(
            "web:b01" in e["source"] and OH.OPUS_5_6_MODEL in e["source"] for e in c["evidence"]
        )
        assert any("adversarial:b01" in e["source"] for e in c["evidence"])
        assert c["premise"] == f"{NAME} | Temple"
    assert (planned.out / "ROLLBACK.sql").exists()


def test_the_plan_goes_through_the_lanes_own_statement(planned, tmp_path: Path) -> None:
    planned([row(tmp_path)])
    lane = resolve_lane(f"scope-window-{WAVE}")
    records = MA.load_records(planned.out / "PLAN.jsonl")
    sql = MA.apply_statement(records, lane)
    assert len(records) == 2 and "remediation_change_log" in sql and SID in sql


@pytest.mark.parametrize(
    ("verdict", "over", "reason"),
    [
        (
            "NOT_A_SITE",
            {"kind": "natural_formation"},
            "E3: not an archaeological site (natural_formation): A bandstand of 1898, "
            "nothing ancient there.",
        ),
        (
            "OUT_OF_WINDOW",
            {"found_start": 1898},
            "E3: period_start 1898 is past the cutoff; The bandstand was built in 1898",
        ),
        (
            "MEDIEVAL_SUBJECT",
            {"kind": "crusader"},
            "D58: a medieval Old World subject (crusader): A bandstand of 1898, nothing ancient "
            "there.; The bandstand was built in 1898",
        ),
    ],
)
def test_each_verdict_writes_the_reason_the_scope_lane_reads_back(
    planned, tmp_path: Path, verdict: str, over: dict[str, Any], reason: str
) -> None:
    _, cells, _ = planned([row(tmp_path, verdict, **over)])
    assert [c["new_value"] for c in cells if c["column"] == "scope_reason"] == [reason]


def test_a_second_answer_with_the_same_verdict_agrees_like_a_confirmation(
    planned, tmp_path: Path
) -> None:
    r = row(tmp_path)
    r["second"]["answer_path"] = answer(
        tmp_path / "h3", "web", {"verdict": "RETIRE", "quotes": [TWO]}, by="web:b07"
    )
    assert planned([r])[0]["sites"] == 1


@pytest.mark.parametrize(
    ("now", "reason"),
    [
        ({"source_id": "lyra"}, "not-curated"),
        ({"scope_status": "retired", "scope_reason": "x"}, "already-retired"),
        ({"name": "Old Newtown"}, "entry-moved"),
        ({"lat": 45.6}, "entry-moved"),
    ],
)
def test_a_site_that_is_not_the_one_judged_is_skipped(
    planned, tmp_path: Path, now: dict[str, Any], reason: str
) -> None:
    report, cells, skips = planned([row(tmp_path)], live(**now))
    assert report["sites"] == 0 and not cells
    assert [(s["site_id"], s["reason"]) for s in skips] == [(SID, reason)]


def test_a_gone_site_and_a_disputed_one_are_skipped(
    planned, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = row(tmp_path)
    assert [s["reason"] for s in planned([r], live(site_id="x"))[2]] == ["gone"]
    monkeypatch.setattr(S, "D50_DISPUTED_SITES", frozenset({SID}))
    assert [s["reason"] for s in planned([r])[2]] == ["d50-disputed"]


@pytest.mark.parametrize("second", ["REJECT", "KEEP"])
def test_a_split_goes_to_the_owner_and_not_into_the_plan(
    planned, tmp_path: Path, second: str
) -> None:
    r = row(tmp_path)
    r["second"]["answer_path"] = answer(
        tmp_path / "h3",
        "recheck",
        {"verdict": second, "quotes": [TWO]},
        by="adversarial:b02",
        prompt=PROMPT + "THE PROPOSAL (verdict RETIRE)\n",
        at="2026-12-22T11:00:00+00:00",
    )
    _, cells, skips = planned([r])
    assert not cells and [s["reason"] for s in skips] == ["split"]
    assert "owner" in skips[0]["note"]


def test_an_older_confirmation_read_another_proposal(planned, tmp_path: Path) -> None:
    r = row(tmp_path)
    r["second"]["answer_path"] = answer(
        tmp_path / "h3",
        "recheck",
        {"verdict": "CONFIRM", "quotes": [TWO]},
        by="adversarial:b02",
        prompt=PROMPT + "THE PROPOSAL (verdict RETIRE)\n",
        at="2026-12-22T09:00:00+00:00",
    )
    assert [s["reason"] for s in planned([r])[2]] == ["split"]


def test_a_confirmation_of_another_verdict_does_not_agree(planned, tmp_path: Path) -> None:
    r = row(tmp_path)
    r["second"]["answer_path"] = answer(
        tmp_path / "h3",
        "recheck",
        {"verdict": "CONFIRM", "quotes": [TWO]},
        by="adversarial:b02",
        prompt=PROMPT + "THE PROPOSAL (verdict MERGE)\n",
        at="2026-12-22T11:00:00+00:00",
    )
    assert [s["reason"] for s in planned([r])[2]] == ["split"]


def test_a_quote_its_page_does_not_hold_is_skipped(planned, tmp_path: Path) -> None:
    r = row(tmp_path)
    store(planned.out / S.PAGES_DIR, TWO["url"], html("another text"))
    _, cells, skips = planned([r])
    assert not cells and [s["reason"] for s in skips] == ["quote-not-found"]


def test_a_start_inside_the_window_never_retires(planned, tmp_path: Path) -> None:
    _, cells, skips = planned([row(tmp_path, "OUT_OF_WINDOW", found_start=400)])
    assert not cells and [s["reason"] for s in skips] == ["in-window"]


# --------------------------------------------------------------------- a file that is not the input
@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda r: r.pop("reason"), "carries"),
        (lambda r: r.update(verdict="PERIOD_WRONG"), "verdict"),
        (lambda r: r["first"].update(quote="words the answer never gave"), "is not in"),
        (lambda r: r["first"].update(answer_path="C:/nowhere/a/b/c.answer.json"), "no answer"),
        (lambda r: r.update(second=dict(r["first"])), "the same answer"),
    ],
)
def test_a_row_the_answers_do_not_carry_stops_the_plan(
    planned, tmp_path: Path, change: Any, message: str
) -> None:
    r = row(tmp_path)
    change(r)
    with pytest.raises((PlanError, AnswerError), match=message):
        planned([r])


def test_one_agent_does_not_agree_with_itself(planned, tmp_path: Path) -> None:
    r = row(tmp_path)
    r["second"]["answer_path"] = answer(
        tmp_path / "h3", "web", {"verdict": "RETIRE", "quotes": [TWO]}, by="web:b01"
    )
    with pytest.raises(PlanError, match="answered by the same"):
        planned([r])


def test_an_answer_about_another_site_stops_the_plan(planned, tmp_path: Path) -> None:
    r = row(tmp_path)
    r["second"]["answer_path"] = answer(
        tmp_path / "h3",
        "recheck",
        {"verdict": "CONFIRM", "quotes": [TWO]},
        by="adversarial:b02",
        prompt="id: another\n",
    )
    with pytest.raises(PlanError, match="does not ask about"):
        planned([r])


def test_a_site_listed_twice_and_an_empty_file_stop_the_plan(planned, tmp_path: Path) -> None:
    r = row(tmp_path)
    with pytest.raises(PlanError, match="twice"):
        planned([r, r])
    with pytest.raises(PlanError, match="no row"):
        planned([])


def test_the_plan_of_another_scope_module_is_not_overwritten(planned, tmp_path: Path) -> None:
    (planned.out / "PLAN.jsonl").write_text("{}\n", encoding="utf-8")
    with pytest.raises(PlanError, match="another"):
        planned([row(tmp_path)])


def test_the_input_is_kept_beside_the_plan_and_the_plan_can_be_built_again(
    planned, tmp_path: Path
) -> None:
    r = row(tmp_path)
    planned([r])
    kept = [
        json.loads(line)
        for line in (planned.out / S.AGREED_FILE).read_text(encoding="utf-8").splitlines()
    ]
    assert kept == [r]
    assert planned([r])[0]["sites"] == 1


def test_the_command_line_reads_its_input_file(tmp_path: Path, capsys) -> None:
    assert S.main(["plan", "--wave", WAVE, "--file", str(tmp_path / "none.jsonl")]) == 1
    assert "none.jsonl" in capsys.readouterr().err
