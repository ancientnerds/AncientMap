# SPDX-License-Identifier: AGPL-3.0-only
"""A check whose model part gave no verdict is not checked: no point, no repair, no new pass.

The stored value is None. It used to be True, so a model outage earned the check mark."""

import json
from unittest.mock import AsyncMock, Mock

import pytest

from pipeline.lyra import citation_verifier, research_stages
from pipeline.lyra import journal_assessor as assessor
from tests.pipeline.test_journal_assessor_reports import SOURCES, _assess
from tests.pipeline.test_journal_assessor_reports import answers as answers
from tests.pipeline.test_journal_headline_retry import GOOD
from tests.pipeline.test_journal_headline_retry import journal as journal

DOWN = RuntimeError("model is down")
KEYS = {
    "ProperNouns": "D1_proper_nouns",
    "Spelling": "D6_spelling",
    "SummaryCheck": "D9_summary_accuracy",
}
CHECKS = {
    "ProperNouns": lambda body: assessor._check_d1_proper_nouns(body, SOURCES, None),
    "Spelling": assessor._check_d6_spelling,
    "SummaryCheck": assessor._check_d9_summary,
}
#: Every mechanical check passes, and all three model parts have something to read.
BODY = (
    "*Work at Karnak Temple.*\n\n---\n\n## Egypt\n\nThe Karnak Temple was surveyed. "
    + "field " * 790
    + "[1]."
)
#: The real loop: the journal fixture replaces it.
assess_and_fix = assessor.assess_and_fix


@pytest.mark.parametrize("answer", [DOWN, "", "no JSON", "[]", {}])
@pytest.mark.parametrize("check", CHECKS)
def test_a_model_part_without_a_verdict_leaves_the_dimension_unchecked(answers, check, answer):
    answers[check] = answer
    assert CHECKS[check](BODY)["passed"] is None


@pytest.mark.parametrize("check", CHECKS)
def test_an_answered_check_still_passes(answers, check):
    assert CHECKS[check](BODY)["passed"] is True


@pytest.mark.parametrize("check", KEYS)
def test_an_unchecked_dimension_earns_no_point_and_starts_no_repair(answers, monkeypatch, check):
    monkeypatch.setattr(assessor, "_fix_d1_d4_d6_d9", Mock(side_effect=AssertionError("repair")))
    monkeypatch.setattr(assessor, "_regenerate_summary", Mock(side_effect=AssertionError("new")))
    answers[check] = DOWN
    fixed, result = _assess(BODY, iterations=5)
    assert fixed == BODY
    assert {k for k, v in result.dimensions.items() if v is None} == {KEYS[check]}
    assert False not in result.dimensions.values()
    assert (result.score, result.passed) == (9, False)
    assert result.iteration == 1
    assert result.fixes_applied == []


def test_the_log_names_an_unchecked_dimension_apart_from_a_failed_one(answers, caplog):
    caplog.set_level("INFO")
    answers["Spelling"] = DOWN
    _assess("## Egypt\n\nA short week [1].")
    (line,) = [m for m in caplog.messages if "Iteration 1:" in m]
    assert "FAIL: D10_section_balance; not checked: D6_spelling" in line


@pytest.mark.parametrize("check", ["ProperNouns", "Spelling"])
def test_a_known_misspelling_is_repaired_although_the_model_is_down(answers, check):
    """The dictionary's finding is a defect of its own. The next pass finds nothing more."""
    answers[check] = DOWN
    body = BODY.replace("## Egypt", "## Egypt\n\nThe Volkonsky Dolman stands.")
    assert CHECKS[check](body)["passed"] is False
    fixed, result = _assess(body, iterations=5)
    assert fixed == body.replace("Dolman", "Dolmen")
    assert result.dimensions[KEYS[check]] is None
    assert result.iteration == 2


def test_a_summary_noun_the_journal_never_uses_fails_although_the_model_is_down(answers):
    answers["SummaryCheck"] = DOWN
    result = assessor._check_d9_summary(BODY.replace("Work at Karnak Temple", "Xanadu Palace"))
    assert result["passed"] is False


def test_the_journal_is_published_and_stores_what_was_not_checked(journal, monkeypatch):
    prose = "\n\n".join(
        f"The Karnak Temple was surveyed. {'field ' * 170}[{i}]" for i in range(1, 6)
    )
    sources = research_stages.research_cluster.return_value.sources
    cluster = research_stages.ClusterResult(prose, sources, [], 80, True)
    monkeypatch.setattr(research_stages, "research_cluster", Mock(return_value=cluster))
    monkeypatch.setattr(
        citation_verifier, "verify_all_citations", AsyncMock(side_effect=lambda body, *a, **k: body)
    )
    monkeypatch.setattr(assessor, "assess_and_fix", assess_and_fix)
    monkeypatch.setattr(assessor, "call_api", Mock(side_effect=DOWN))
    assert journal.run(json.dumps(GOOD)) is True
    (article,) = journal.session.add.call_args.args
    report = json.loads(json.dumps(article.quality_report))
    assert {k for k, v in report["assessment_dimensions"].items() if v is None} == {
        "D1_proper_nouns",
        "D6_spelling",
    }
    assert report["assessment_iterations"] == 1
    assert report["assessment_score"] == 8
