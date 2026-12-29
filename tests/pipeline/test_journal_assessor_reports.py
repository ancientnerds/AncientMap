# SPDX-License-Identifier: AGPL-3.0-only
"""The public quality panel lists a fix only when the text changed, and a malformed model
answer neither stops the journal nor passes for a result."""

import json
from types import SimpleNamespace

import pytest

from pipeline.lyra import article_generator
from pipeline.lyra import journal_assessor as assessor

SOURCES = [
    {"citation": 1, "url": "https://example.org/a", "label": "Survey"},
    {"citation": 2, "url": "https://example.org/b", "label": "Dates"},
]
#: Long enough for the coverage check, two sentences for the matcher.
UNCITED = "Trench {} reached the lower floor" + " of the long hall" * 20 + ". The wall is older."


@pytest.fixture
def answers(monkeypatch):
    """The model's text per structured answer; "" is the call without a schema."""
    given = {
        "ProperNouns": {"corrections": []},
        "Spelling": {"corrections": []},
        "SummaryCheck": {"accurate": True},
    }

    def call(**kwargs):
        name = kwargs.get("response_format", {}).get("json_schema", {}).get("name", "")
        answer = given[name]
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(text=answer if isinstance(answer, str) else json.dumps(answer))

    monkeypatch.setattr(assessor, "call_api", call)
    return given


def _assess(body, iterations=1):
    return assessor.assess_and_fix(
        body, [dict(s) for s in SOURCES], settings=object(), max_iterations=iterations
    )


def _journal(*paragraphs):
    return "## Fieldwork\n\n" + "\n\n".join(paragraphs) + "\n\n" + "field " * 400 + "[1]."


def test_a_short_journal_reports_no_balance_fix(answers):
    body = "## Fieldwork\n\nA short week [1]."
    fixed, result = _assess(body, iterations=3)
    assert fixed == body
    assert not result.dimensions["D10_section_balance"]
    assert result.fixes_applied == []


@pytest.mark.parametrize(
    "answer",
    [
        {"sentence_citations": []},
        {"sentence_citations": [{"sentence_index": 0, "source_number": 1, "confidence": "medium"}]},
        RuntimeError("model unavailable"),
    ],
)
def test_paragraphs_left_uncited_report_no_citation_fix(answers, answer):
    answers["SentenceCitations"] = answer
    body = _journal(*(UNCITED.format(i) for i in range(4)))
    fixed, result = _assess(body)
    assert fixed == body
    assert not result.dimensions["D2_citation_coverage"]
    assert "D2" not in [f["dimension"] for f in result.fixes_applied]


def test_a_changed_body_is_still_reported(answers):
    answers["SentenceCitations"] = {
        "sentence_citations": [{"sentence_index": 0, "source_number": 2, "confidence": "high"}]
    }
    answers["SectionBalance"] = {"keep_indices": [0, 1]}
    body = _journal(*(UNCITED.format(i) for i in range(4)), "field " * 300 + "[1].")
    fixed, result = _assess(body)
    assert "of the long hall. [2] The wall is older." in fixed
    assert len(fixed.split()) < len(body.split())
    assert [f["dimension"] for f in result.fixes_applied] == ["D2", "D10"]


@pytest.mark.parametrize("answer", ["", "[]", RuntimeError("model unavailable")])
def test_an_academic_citation_left_in_place_reports_no_fix(answers, answer):
    answers[""] = answer
    body = _journal("The wall was dated early (Smith, 2019) by the team.")
    fixed, result = _assess(body)
    assert fixed == body
    assert not result.dimensions["D3_academic_citations"]
    assert "D3" not in [f["dimension"] for f in result.fixes_applied]


def test_a_fix_counts_the_academic_citations_it_replaced(answers):
    answers[""] = [{"find": "early (Smith, 2019)", "replace": "early [1]"}]
    body = _journal("Dated early (Smith, 2019), then late (Jones, 2021).")
    fixed, result = _assess(body)
    assert "Dated early [1], then late (Jones, 2021)." in fixed
    assert [f for f in result.fixes_applied if f["dimension"] == "D3"] == [
        {"dimension": "D3", "count": 1}
    ]


def test_a_malformed_academic_correction_does_not_stop_the_journal(answers, caplog):
    answers[""] = [
        "(Smith, 2019)",
        None,
        {"find": 2019, "replace": "[1]"},
        {"find": " ", "replace": "[1]"},
        {"find": "(Smith, 2019)", "replace": "[1]"},
    ]
    fixed, _ = _assess(_journal("The wall was dated early (Smith, 2019) by the team."))
    assert "dated early [1] by the team." in fixed
    assert "D3" in caplog.text


@pytest.mark.parametrize(
    "matches",
    [
        None,
        "0",
        ["0", None],
        [{"sentence_index": "0", "source_number": 1, "confidence": "high"}],
        [{"sentence_index": 0, "source_number": True, "confidence": "high"}],
        [{"sentence_index": 0, "source_number": 1.0, "confidence": "high"}],
        [{"sentence_index": False, "source_number": 1, "confidence": "high"}],
    ],
)
def test_a_malformed_citation_match_inserts_nothing(answers, caplog, matches):
    answers["SentenceCitations"] = {"sentence_citations": matches}
    paragraph = UNCITED.format(1)
    assert assessor._fix_d2_citation_coverage(paragraph, SOURCES, [paragraph], None) == paragraph
    assert "D2" in caplog.text


def test_a_malformed_citation_match_keeps_the_sound_one(answers):
    answers["SentenceCitations"] = {
        "sentence_citations": [
            None,
            {"sentence_index": 1, "source_number": 2, "confidence": "high"},
        ]
    }
    paragraph = UNCITED.format(1)
    fixed = assessor._fix_d2_citation_coverage(paragraph, SOURCES, [paragraph], None)
    assert fixed == paragraph + " [2]"


CHECKS = {
    "ProperNouns": lambda body: assessor._check_d1_proper_nouns(body, SOURCES, None),
    "Spelling": assessor._check_d6_spelling,
}


@pytest.mark.parametrize("check", CHECKS)
def test_one_malformed_correction_does_not_discard_the_next(answers, check):
    sound = {"find": "Monteppi Chapel", "replace": "Montesiepi Chapel"}
    answers[check] = {"corrections": ["Monteppi", {"find": 7, "replace": "x"}, sound]}
    assert CHECKS[check]("The Monteppi Chapel is notable.")["issues"] == [sound]


@pytest.mark.parametrize("check", CHECKS)
@pytest.mark.parametrize(
    "correction",
    [
        {"find": "", "replace": "Montesiepi Chapel"},
        {"find": "Montesiepi Chapel", "replace": ""},
        {"find": "Montesiepi Chapel"},
        {"find": "Barabar Caves", "replace": "Barabar Hills"},
    ],
)
def test_a_correction_that_cannot_be_applied_is_no_finding(answers, caplog, check, correction):
    """An empty find, a missing replacement or a name the journal never uses failed D1 in every
    pass, although no repair could ever clear it."""
    answers[check] = {"corrections": [correction]}
    result = CHECKS[check]("The Montesiepi Chapel is notable.")
    assert result == {"passed": True, "issues": []}
    assert "unusable correction" in caplog.text


@pytest.mark.parametrize("check", CHECKS)
@pytest.mark.parametrize("answer", [{}, [], {"corrections": None}, RuntimeError("model is down")])
def test_a_model_layer_without_an_answer_is_named_in_the_log(answers, caplog, check, answer):
    answers[check] = answer
    CHECKS[check]("The Montesiepi Chapel is notable.")
    assert any(r.levelname == "WARNING" for r in caplog.records)


SUMMARY = "*Work at Karnak Temple.*\n\n---\n\n## Egypt\n\nThe Karnak Temple was surveyed."


@pytest.mark.parametrize(
    "answer", [{}, {"accurate": "false"}, {"accurate": None}, [], RuntimeError("model is down")]
)
def test_a_summary_check_without_a_boolean_is_no_verdict(answers, caplog, answer):
    answers["SummaryCheck"] = answer
    assert assessor._check_d9_summary(SUMMARY)["passed"] is None
    assert any(r.levelname == "WARNING" for r in caplog.records)


@pytest.mark.parametrize("issues", ["wrong", None, [1, "Wrong place"]])
def test_an_inaccurate_summary_keeps_its_usable_reasons(answers, issues):
    answers["SummaryCheck"] = {"accurate": False, "issues": issues}
    result = assessor._check_d9_summary(SUMMARY)
    assert result["passed"] is False
    expected = ["(LLM) Wrong place"] if isinstance(issues, list) else []
    assert result["issues"] == expected


def _assembled(prose):
    cluster = SimpleNamespace(prose=prose, sources=[], video_sources=[])
    body, _, _ = article_generator._assemble_from_clusters([("excavation", "Fieldwork", cluster)])
    return body


@pytest.mark.parametrize("build", [_assembled, "## Fieldwork\n{}".format], ids=["journal", "tight"])
def test_an_overlong_section_is_trimmed_however_its_heading_is_spaced(answers, build):
    """The assembler leaves two blank lines under a heading. The trim looked for exactly one,
    changed nothing and was logged and reported as a fix all the same."""
    prose = " ".join(f"Sentence {i} describes the trench in detail." for i in range(150))
    body = build(prose) + "\n\n## Next\n\nKept [1]."
    answers["SectionBalance"] = {"keep_indices": [0, 1, 2]}
    fixed = assessor._fix_d10_section_balance(body, SOURCES, None)
    section, _, rest = fixed.partition("## Next")
    assert "Sentence 2 describes" in section and "Sentence 3 describes" not in section
    assert section.endswith("\n\n") and rest == "\n\nKept [1]."


def test_an_image_below_a_paragraph_of_several_lines_is_in_place(answers):
    body = (
        "## Temples\n\nThe Karnak temple columns were cleaned.\nWork went on for weeks.\n\n"
        "![Karnak temple columns](https://example.org/k.jpg)\n\nOther news follows."
    )
    assert assessor._check_d4_screenshots(body) == {"passed": True, "issues": []}
    fixed, result = _assess(body, iterations=3)
    assert fixed == body
    assert "D4" not in [f["dimension"] for f in result.fixes_applied]
