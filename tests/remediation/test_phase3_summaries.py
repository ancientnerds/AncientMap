"""Read-only Phase 3 summaries, with synthetic batch reports only."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "output" / "remediation" / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import found_summary  # noqa: E402
import lanes  # noqa: E402
import review_all  # noqa: E402
import review_totals  # noqa: E402
from phase3 import fetch_stage as F  # noqa: E402
from phase3 import ledger as L  # noqa: E402
from phase3 import mass_run  # noqa: E402
from phase3 import review_stage as RS  # noqa: E402
from phase3 import write_stage as W  # noqa: E402


@pytest.fixture
def batch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(lanes, "RUNS", tmp_path)
    root = tmp_path / lanes.MASS / "batch-0001"
    root.mkdir(parents=True)
    (root / W.INPUT_FILE).write_text('{"sites":[]}', encoding="utf-8")
    return root


def _report(batch: Path, verdicts: list[RS.ReviewVerdict]) -> dict:
    return RS.ReviewReport(
        batch.name, RS.STAGE.value, sum(v.asked for v in verdicts), 0, 0.125, 10, 5, verdicts
    ).to_dict()


def test_summary_distinguishes_refuted_unresolved_and_problematic_answers(
    batch: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = _report(
        batch,
        [
            RS.ReviewVerdict("a", "country", True, "refuted"),
            RS.ReviewVerdict("b", "country", None, "uncertain"),
            RS.ReviewVerdict("c", "country", False, "", problems=("missing WHY",)),
            RS.ReviewVerdict("d", "country", None, "no page", unreviewable="no page"),
            RS.ReviewVerdict("e", "unknown", False, "outside the writer's columns"),
        ],
    )
    report["verdicts"][0]["applies"] = True
    report["verdicts"][3]["asked"] = True
    (batch / W.REVIEW_FILE).write_text(json.dumps(report), encoding="utf-8")
    assert review_totals.main([]) == 0
    text = capsys.readouterr().out
    assert "freigegeben: 1 | widerlegt: 1" in text
    assert "nicht entschieden: 1 | mit Problemen: 1" in text
    assert "'nicht gestellt': 1" in text
    assert "freigegeben auf schreibbaren Feldern: 0" in text


def test_cleared_proposal_uses_the_same_filename_as_the_finder(
    batch: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = _report(batch, [RS.ReviewVerdict("a/b", "country", False, "confirmed")])
    (batch / W.REVIEW_FILE).write_text(json.dumps(report), encoding="utf-8")
    answer = F.EvidenceStore(batch / W.ANSWERS_DIR).path_for("a/b", "country")
    answer.parent.mkdir()
    answer.write_text("EVIDENCE: location\nPROPOSED: Spain\nVERDICT: WRONG\n", encoding="utf-8")
    assert review_totals.main([]) == 0
    assert "neu: Spain" in capsys.readouterr().out


@pytest.mark.parametrize("site", [None, {"site_id": "a", "findings": [None]}])
def test_undecodable_answer_and_malformed_input_leave_the_cleared_finding_visible(
    batch: Path, capsys: pytest.CaptureFixture[str], site: dict | None
) -> None:
    report = _report(batch, [RS.ReviewVerdict("a", "country", False, "confirmed")])
    (batch / W.REVIEW_FILE).write_text(json.dumps(report), encoding="utf-8")
    (batch / W.INPUT_FILE).write_text(json.dumps({"sites": [site]}), encoding="utf-8")
    answer = F.EvidenceStore(batch / W.ANSWERS_DIR).path_for("a", "country")
    answer.parent.mkdir()
    answer.write_bytes(b"\xe2")
    assert review_totals.main([]) == 0
    text = capsys.readouterr().out
    assert "freigegeben: 1" in text
    assert "input.json" in text and answer.name in text and "alt: ?" in text


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("calls", True),
        ("calls", -1),
        ("cost_usd", None),
        ("cost_usd", 1e309),
        ("cost_usd", -1),
        ("verdicts", [None]),
    ],
)
def test_bad_reports_do_not_add_fake_counts_or_part_of_a_batch(
    batch: Path, capsys: pytest.CaptureFixture[str], key: str, value: object
) -> None:
    report = _report(batch, [RS.ReviewVerdict("a", "country", False, "cleared")])
    report[key] = value
    (batch / W.REVIEW_FILE).write_text(json.dumps(report), encoding="utf-8")
    assert review_totals.main([]) == 0
    text = capsys.readouterr().out
    assert "Pruefberichte gelesen: 0 von 1" in text and batch.name in text
    assert "Pruef-Aufrufe: 0" in text
    assert "freigegeben: 0" in text


@pytest.mark.parametrize("contents", [b"{", b'{"a":"\xe2', b"{}"])
def test_both_torn_reports_are_named_and_neither_counts_as_a_completed_batch(
    batch: Path, capsys: pytest.CaptureFixture[str], contents: bytes
) -> None:
    for name in ("model.json", W.REVIEW_FILE):
        (batch / name).write_bytes(contents)
    found_summary.main([])
    text = capsys.readouterr().out
    assert "Modellbericht: 0 | Pruefbericht: 0 | zerrissen: 2" in text
    assert f"{batch.name}/model.json" in text and f"{batch.name}/{W.REVIEW_FILE}" in text


def test_pending_review_is_not_torn_and_a_model_without_call_count_is_not_complete(
    batch: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    model = {"sites": ["example"], "judgements": [], "totals": {}}
    path = batch / "model.json"
    path.write_text(json.dumps(model), encoding="utf-8")
    found_summary.main([])
    assert "Modellbericht: 0 | Pruefbericht: 0 | zerrissen: 1" in capsys.readouterr().out
    model["totals"]["calls"] = -1
    path.write_text(json.dumps(model), encoding="utf-8")
    found_summary.main([])
    assert "zerrissen: 1" in capsys.readouterr().out
    model["totals"]["calls"] = 0
    path.write_text(json.dumps(model), encoding="utf-8")
    found_summary.main([])
    assert "Modellbericht: 1 | Pruefbericht: 0 | zerrissen: 0" in capsys.readouterr().out


def test_legacy_site_id_does_not_replace_an_explicitly_missing_id(
    batch: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    site = {"id": "legacy", "site_id": None}
    report = {"sites": [site], "judgements": [], "totals": {"calls": 0}}
    path = batch / "model.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    found_summary.main([])
    assert "zerrissen: 1" in capsys.readouterr().out
    del site["site_id"]
    path.write_text(json.dumps(report), encoding="utf-8")
    found_summary.main([])
    assert "Sites im Lauf: 1" in capsys.readouterr().out


BAD_AMOUNTS = (True, "4.50", -1, float("nan"), float("inf"), 10**400)


@pytest.mark.parametrize("bad", BAD_AMOUNTS)
def test_reviewer_reports_unreadable_charges_and_keeps_real_charges(
    tmp_path: Path, bad: object
) -> None:
    ledger = tmp_path / "LEDGER.jsonl"
    rows = [
        {"stage": "reviewer", "kind": "model_call", "cost_usd": amount}
        for amount in (2.5, bad, None, 0)
    ]
    ledger.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    assert review_all.reviewer_spend(ledger) == (2.5, 1)


@pytest.mark.parametrize("bad", BAD_AMOUNTS)
def test_summary_and_spend_guard_refuse_the_same_corrupt_amount(
    tmp_path: Path, bad: object
) -> None:
    ledger = tmp_path / "LEDGER.jsonl"
    row = {"stage": "reviewer", "kind": "model_call", "input_tokens": 1, "output_tokens": 2}
    ledger.write_text(json.dumps({**row, "cost_usd": bad}) + "\n", encoding="utf-8")
    with pytest.raises(mass_run.LedgerDamage, match="cost_usd"):
        mass_run.Spend.from_ledger(ledger)
    with pytest.raises(L.LedgerError, match="cost_usd"):
        L.summarise(ledger)


@pytest.mark.parametrize("amount", [float("nan"), float("inf")])
def test_invalid_ceilings_cannot_start_a_mass_run(amount: float) -> None:
    with pytest.raises(ValueError, match="max-usd"):
        mass_run.Budget(max_usd=amount)


@pytest.mark.parametrize("amount", [float("nan"), float("inf")])
def test_invalid_ceilings_cannot_start_a_reviewer_pass(amount: float) -> None:
    with pytest.raises(ValueError, match="cap-usd"):
        review_all.review_batches(
            ["example"],
            run=lambda _: pytest.fail("scheduled before checking the ceiling"),
            spend=lambda: (0.0, 0),
            cap=amount,
            workers=1,
        )


def test_reviewer_reports_lines_that_cannot_describe_a_charge(tmp_path: Path) -> None:
    ledger = tmp_path / "LEDGER.jsonl"
    ledger.write_text("null\n{}\n", encoding="utf-8")
    assert review_all.reviewer_spend(ledger) == (0.0, 2)


def test_a_charge_too_large_to_total_cannot_be_recorded() -> None:
    with pytest.raises(L.LedgerError, match="cost_usd"):
        L.Entry(
            kind=L.LedgerKind.MODEL_CALL,
            stage=RS.STAGE,
            batch_id="batch-0001",
            label="site/country",
            model="metered",
            input_tokens=3,
            output_tokens=1,
            cost_usd=10**400,
        )


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("input_tokens", None),
        ("output_tokens", -1),
        ("cache_read_tokens", False),
        ("cache_write_tokens", "42"),
        ("kind", "unexpected"),
    ],
)
def test_ledger_summary_never_manufactures_counts_from_damaged_rows(
    tmp_path: Path, field: str, bad: object
) -> None:
    ledger = tmp_path / "LEDGER.jsonl"
    row = {"stage": "reviewer", "kind": "model_call", "input_tokens": 1, "output_tokens": 2}
    row[field] = bad
    ledger.write_text(json.dumps(row) + "\n", encoding="utf-8")
    with pytest.raises(L.LedgerError, match=field):
        L.summarise(ledger)


@pytest.mark.parametrize("bad", [None, "70", True, -1])
def test_legacy_fetches_still_require_a_measured_byte_count(tmp_path: Path, bad: object) -> None:
    ledger = tmp_path / "LEDGER.jsonl"
    row = {"stage": "reviewer", "kind": "fetch", "bytes": bad}
    ledger.write_text(json.dumps(row) + "\n", encoding="utf-8")
    with pytest.raises(L.LedgerError, match="bytes"):
        L.summarise(ledger)
    row["bytes"] = 0
    ledger.write_text(json.dumps(row) + "\n", encoding="utf-8")
    assert L.summarise(ledger).total.fetches == 1


@pytest.mark.parametrize("row", [None, [], {}, {"kind": "unknown", "stage": "reviewer"}])
def test_unknown_ledger_rows_cannot_disappear_from_the_call_ceiling(
    tmp_path: Path, row: object
) -> None:
    ledger = tmp_path / "LEDGER.jsonl"
    ledger.write_text(json.dumps(row) + "\n", encoding="utf-8")
    with pytest.raises(mass_run.LedgerDamage, match="LEDGER.jsonl:1"):
        mass_run.Spend.from_ledger(ledger)
    with pytest.raises(L.LedgerError):
        L.summarise(ledger)
    assert review_all.reviewer_spend(ledger) == (0.0, 1)


def test_finite_charges_can_still_overflow_a_ledger_total(tmp_path: Path) -> None:
    ledger = tmp_path / "LEDGER.jsonl"
    row = {
        "kind": "model_call",
        "stage": "reviewer",
        "input_tokens": 1,
        "output_tokens": 2,
        "cost_usd": 1e308,
    }
    ledger.write_text((json.dumps(row) + "\n") * 2, encoding="utf-8")
    with pytest.raises(mass_run.LedgerDamage, match="cost_usd"):
        mass_run.Spend.from_ledger(ledger)
    with pytest.raises(L.LedgerError, match="cost_usd"):
        L.summarise(ledger)
    with pytest.raises(L.LedgerError, match="cost_usd"):
        review_all.reviewer_spend(ledger)
