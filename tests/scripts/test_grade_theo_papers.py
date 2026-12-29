"""A paper grade requires intact inputs and resolvable inline citations."""

import json
import subprocess
import sys
from unittest.mock import Mock

import pytest

from scripts import grade_theo_papers as grader

PROSE = "# Example\n\n" + "Factual prose. " * 300
REF = "[1] Source — https://example.org/source"
PAPER = f"{PROSE}[1]\n\n## References\n\n{REF}"


@pytest.mark.parametrize(
    "sidecar",
    [
        "{",
        "[]",
        '{"slug":"other","quality_score":98}',
        '{"status":null,"quality_score":98}',
        '{"quality_score":101}',
        '{"quality_score":"invalid","badge":"Platinum"}',
    ],
)
def test_invalid_metadata_cannot_pass_as_a_valid_paper(tmp_path, sidecar):
    (tmp_path / "paper.md").write_text(PAPER, encoding="utf-8")
    (tmp_path / "paper.json").write_text(sidecar, encoding="utf-8")
    with pytest.raises(ValueError, match="paper.json"):
        grader.grade_reports(tmp_path)


def test_invalid_markdown_encoding_is_not_silently_removed(tmp_path):
    (tmp_path / "paper.md").write_bytes(PAPER.encode() + b"\xff")
    with pytest.raises(UnicodeDecodeError):
        grader.grade_reports(tmp_path)


@pytest.mark.parametrize(
    "inline, refs",
    [("", REF), ("[2]", REF), ("[1]", ""), ("[1]", "[1]"), ("[1]", f"{REF}\n{REF}")],
)
def test_reference_numbers_in_the_footer_do_not_prove_inline_citations(inline, refs):
    body = f"{PROSE}{inline}\n\n## References\n\n{refs}"
    grade = grader._grade_text(body, {"quality_score": 99})
    assert grade["verdict"] == "FLAG"
    assert grade["citations"] == int(bool(inline))


def test_optional_sidecar_and_real_inline_count(tmp_path):
    (tmp_path / "paper.md").write_text(PAPER, encoding="utf-8")
    (row,) = grader.grade_reports(tmp_path)
    assert (row["verdict"], row["citations"], row["ref_entries"]) == ("OK", 1, 1)
    assert grader._grade_text(PAPER, {"quality_score": {"score": 92}})["verdict"] == "TOP"


def test_twenty_markers_including_the_footer_are_not_twenty_inline_citations():
    body = f"{PROSE * 4}{'[1] ' * 19}\n\n## References\n\n{REF}"
    assert grader._grade_text(body, {})["verdict"] == "OK"


def test_zero_score_is_shown(monkeypatch, tmp_path, capsys):
    (tmp_path / "paper.md").write_text(PAPER, encoding="utf-8")
    (tmp_path / "paper.json").write_text(json.dumps({"quality_score": 0}), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["grade", "--reports", str(tmp_path)])
    grader.main()
    row = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("OK"))
    assert row.split()[4] == "0"


@pytest.mark.parametrize("code,payload", [(1, "[]"), (0, ""), (0, "bad"), (0, "{}")])
def test_query_failure_is_distinct_from_an_empty_result(monkeypatch, code, payload):
    def run(*args, check=False, **kwargs):
        result = subprocess.CompletedProcess(args[0], code, stdout=payload, stderr="test error")
        if check:
            result.check_returncode()
        return result

    monkeypatch.setattr(grader.subprocess, "run", run)
    with pytest.raises((ValueError, subprocess.CalledProcessError)):
        grader.grade_db()


def test_explicit_empty_database_result(monkeypatch):
    monkeypatch.setattr(grader.subprocess, "run", Mock(return_value=Mock(stdout="[]")))
    assert grader.grade_db() == []


@pytest.mark.parametrize("status", ["failed", "cancelled", "expired"])
def test_one_failed_run_does_not_hide_the_other_grades(monkeypatch, tmp_path, capsys, status):
    # The queue runner before 2026-12 left both files for a run that failed.
    (tmp_path / "bad.md").write_text(PAPER, encoding="utf-8")
    (tmp_path / "bad.json").write_text(
        json.dumps({"slug": "bad", "status": status, "quality_score": 98}), encoding="utf-8"
    )
    (tmp_path / "good.md").write_text(PAPER, encoding="utf-8")
    (tmp_path / "good.json").write_text(json.dumps({"status": "completed"}), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["grade", "--reports", str(tmp_path)])
    grader.main()
    good, bad = (line.split() for line in capsys.readouterr().out.splitlines()[2:4])
    assert good[:2] == ["OK", "good"]
    assert (bad[:2], bad[-1]) == (["FLAG", "bad"], f"not-completed({status})")
