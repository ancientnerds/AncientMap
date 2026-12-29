"""A journal repair may only report verified results and must preserve unrelated text."""

import json
from types import SimpleNamespace

import pytest

from pipeline.lyra import journal_assessor as assessor

IMAGE = "![Karnak temple](https://example.org/karnak.jpg)"
TARGET = "The Karnak temple was built here."


@pytest.mark.parametrize("renamed", [True, False])
def test_screenshot_survives_moved_or_renamed_final_paragraph(renamed):
    body = f"## Excavations\n\nThe fields are dry.\n\n{IMAGE}\n\n{TARGET}"
    moves = assessor._check_d4_screenshots(body)["issues"]
    assert len(moves) == 1
    edits = {"d4_issues": moves}
    if renamed:
        edits["d1_issues"] = [{"find": TARGET, "replace": "The Luxor temple was built here."}]
    fixed, fixes = assessor._fix_d1_d4_d6_d9(body, edits)
    if renamed:
        assert fixed == body.replace(TARGET, edits["d1_issues"][0]["replace"])
        assert [f["dimension"] for f in fixes] == ["D1"]
    else:
        assert fixed.endswith(TARGET + "\n\n" + IMAGE)
        assert fixed.count(IMAGE) == 1
        assert [f["dimension"] for f in fixes] == ["D4"]


@pytest.fixture
def local_journal(monkeypatch):
    monkeypatch.setattr(
        assessor, "call_api", lambda **kw: SimpleNamespace(text='{"corrections":[]}')
    )
    sources = [{"citation": 1, "url": "https://example.org", "label": "Survey"}]
    return "## Fieldwork\n\n" + "field " * 797 + "[1].", sources


def test_d9_regeneration_error_cannot_pass_or_report_a_repair(local_journal, monkeypatch):
    body, sources = local_journal
    journal = "*Wrong place.*\n\n---\n\n" + body
    monkeypatch.setattr(assessor, "_check_d9_summary", lambda b: {"passed": False})
    fixed, result = assessor.assess_and_fix(journal, sources, settings=object(), max_iterations=1)
    assert fixed == journal
    assert not result.passed
    assert not result.dimensions["D9_summary_accuracy"]
    assert result.fixes_applied == []


@pytest.mark.parametrize("correct", [True, False])
def test_d9_rechecks_the_replacement_and_reports_the_actual_summary(
    local_journal, monkeypatch, correct
):
    body, sources = local_journal
    summary = "This week the excavation team reported a recent discovery in the field."
    journal = "*Wrong place.*\n\n---\n\n" + body
    checks = []

    def verify(b):
        checks.append(b)
        return {"passed": correct and summary in b}

    monkeypatch.setattr(assessor, "_check_d9_summary", verify)
    monkeypatch.setattr(
        assessor,
        "call_api",
        lambda **kw: SimpleNamespace(
            text=f"*{summary}*" if "response_format" not in kw else '{"corrections":[]}'
        ),
    )
    fixed, result = assessor.assess_and_fix(journal, sources, settings=object(), max_iterations=2)
    assert checks == [journal, fixed]
    assert result.passed is correct
    assert result.dimensions["D9_summary_accuracy"] is correct
    assert [f["corrected_summary"] for f in result.fixes_applied] == [summary]


def test_d5_preserves_prose_and_never_restores_a_removed_source(local_journal):
    body, sources = local_journal
    bad = "https://quizlet.com/" + "page" * 50
    sources.append({"citation": 2, "url": bad, "label": "Flashcards"})
    journal = (
        body
        + f"\n\n2. Details [2].\n\n### Sources\n\n1. [Survey](https://example.org)\n2. [Flashcards]({bad})"
    )
    fixed, result = assessor.assess_and_fix(journal, sources, settings=object(), max_iterations=2)
    assert bad not in fixed
    assert "2. Details." in fixed
    assert "1. [Survey](https://example.org)" in fixed
    assert result.passed


def test_d5_and_research_use_the_same_domain_policy():
    bad = "https://old.reddit.com./news"
    sources = [{"citation": 1, "url": bad}, {"citation": 2, "url": "https://notreddit.com"}]
    result = assessor._check_d5_source_quality(sources)
    assert [s["url"] for s in result["bad_sources"]] == [bad]


def test_d10_does_not_trim_a_valid_section_for_its_reference_list(local_journal, monkeypatch):
    body, sources = local_journal
    journal = (
        body + "\n\n### Sources\n\n1. [A detailed report on field surveying](https://example.org)"
    )
    monkeypatch.setattr(
        assessor, "call_api", lambda **kw: pytest.fail("No section exceeds its limit")
    )
    assert assessor._check_d10_section_balance(journal)["passed"]
    assert assessor._fix_d10_section_balance(journal, sources, object()) == journal


@pytest.mark.parametrize("indices", [None, "0", [True], [0.0], [1, "0"]])
def test_d10_invalid_model_indices_leave_the_section_intact(monkeypatch, indices):
    body = "## Fieldwork\n\n" + "A long sentence about archaeology. " * 180 + "Survey [1]."
    monkeypatch.setattr(
        assessor,
        "call_api",
        lambda **kw: SimpleNamespace(text=json.dumps({"keep_indices": indices})),
    )
    assert assessor._fix_d10_section_balance(body, [], object()) == body
