# SPDX-License-Identifier: AGPL-3.0-only
"""What a repair of the weekly journal may touch, and which pass its report describes."""

import pytest

from pipeline.lyra import journal_assessor as assessor
from tests.pipeline.test_journal_assessor_reports import SOURCES, _assess
from tests.pipeline.test_journal_assessor_reports import answers as answers

FOOTER = (
    "### Sources\n\n1. [The Epipalaeolithic Levant](https://example.org/Epipalaeolithic)\n"
    "2. [Monteppi Chapel, a guide](https://example.org/Monteppi_Chapel)"
)
LINKED = (
    "## Levant\n\n"
    "An [{period} camp](https://en.wikipedia.org/wiki/Epipalaeolithic_(Levant)) near the {chapel}"
    ' [1]. See https://example.org/Epipalaeolithic and [plan](/Monteppi_Chapel "Monteppi Chapel").'
    "\n\n![{period} hearth](https://example.org/Epipalaeolithic.jpg)\n\n" + FOOTER
)


def test_a_repair_changes_the_prose_and_keeps_link_targets_and_source_titles(answers):
    """wiki/Epipalaeolithic became wiki/Epipaleolithic, which is another page."""
    answers["ProperNouns"] = {
        "corrections": [{"find": "Monteppi Chapel", "replace": "Montesiepi Chapel"}]
    }
    body = LINKED.format(period="Epipalaeolithic", chapel="Monteppi Chapel")
    fixed, result = _assess(body, iterations=2)
    assert fixed == LINKED.format(period="Epipaleolithic", chapel="Montesiepi Chapel")
    assert {f["dimension"] for f in result.fixes_applied} == {"D1", "D6"}


@pytest.mark.parametrize("check", ["ProperNouns", "Spelling"])
def test_a_spelling_that_only_a_link_or_a_source_title_has_is_no_finding(answers, caplog, check):
    """No repair may touch it, so the dimension would have failed in every pass."""
    answers[check] = {"corrections": [{"find": "Monteppi Chapel", "replace": "Montesiepi Chapel"}]}
    body = LINKED.format(period="Epipaleolithic", chapel="Montesiepi Chapel")
    fixed, result = _assess(body, iterations=2)
    assert fixed == body
    assert result.dimensions["D1_proper_nouns"] and result.dimensions["D6_spelling"]
    assert not {f["dimension"] for f in result.fixes_applied} & {"D1", "D6"}
    assert "unusable correction" in caplog.text


def test_score_and_dimensions_belong_to_the_pass_whose_text_is_returned(answers, monkeypatch):
    """The first pass scored best, the text came from the last one."""
    correction = {"find": "Monteppi Chapel", "replace": "Montesiepi Chapel"}
    found = iter([[], [correction]])
    monkeypatch.setattr(
        assessor,
        "_check_d1_proper_nouns",
        lambda *a: {"passed": not (issues := next(found)), "issues": issues},
    )
    fixed, result = _assess("## Fieldwork\n\nThe Monteppi Chapel is notable [1].", iterations=2)
    assert "Montesiepi Chapel" in fixed
    assert result.iteration == 2
    assert result.dimensions["D1_proper_nouns"] is False
    assert result.score == sum(result.dimensions.values())
    assert [f["dimension"] for f in result.fixes_applied] == ["D1"]


IMAGE = "![Trench A](https://example.org/a.jpg)"
CLOSING_IMAGE = "![Trench B](https://example.org/b.jpg)"


def _sentence(number):
    return f"Sentence {number} describes the trench in detail."


def _section(*paragraphs):
    return "## Fieldwork\n\n" + "\n\n".join(paragraphs) + "\n\n## Next\n\nKept [1]."


def _paragraph(numbers):
    return " ".join(_sentence(n) for n in numbers)


def test_a_trim_keeps_paragraphs_and_images(answers):
    body = _section(
        _paragraph(range(60)), IMAGE, _paragraph(range(60, 120)), CLOSING_IMAGE, _sentence(120)
    )
    answers["SectionBalance"] = {"keep_indices": [0, 2, 70, 100]}
    fixed = assessor._fix_d10_section_balance(body, SOURCES, None)
    assert fixed == _section(_paragraph([0, 2]), IMAGE, _paragraph([70, 100]), CLOSING_IMAGE)


def test_a_paragraph_that_loses_every_sentence_leaves_no_gap(answers):
    body = _section(_paragraph(range(60)), _paragraph(range(60, 80)), _paragraph(range(80, 150)))
    answers["SectionBalance"] = {"keep_indices": [1, 149]}
    fixed = assessor._fix_d10_section_balance(body, SOURCES, None)
    assert fixed == _section(_sentence(1), _sentence(149))


def test_a_list_keeps_one_line_for_each_item(answers):
    items = "\n".join(f"{n}. Trench {n} was opened." for n in (1, 2, 3))
    # The splitter counts "1." and its text as two units: 150 to 155.
    answers["SectionBalance"] = {"keep_indices": [0, 150, 151, 154, 155]}
    fixed = assessor._fix_d10_section_balance(
        _section(_paragraph(range(150)), items), SOURCES, None
    )
    assert fixed == _section(_sentence(0), "1. Trench 1 was opened.\n3. Trench 3 was opened.")


def test_a_selection_over_the_limit_loses_its_last_sentences_and_no_image(answers):
    body = _section(_paragraph(range(100)), IMAGE, _paragraph(range(100, 150)))
    answers["SectionBalance"] = {"keep_indices": list(range(150))}
    fixed = assessor._fix_d10_section_balance(body, SOURCES, None)
    section = fixed.partition("## Next")[0]
    # 114 sentences of seven words and the two words of the image are the 800 of the limit.
    expected = _section(_paragraph(range(100)), IMAGE, _paragraph(range(100, 114)))
    assert section == expected.partition("## Next")[0]


def test_a_trim_of_the_last_section_keeps_the_rule_above_the_sources(answers):
    end = f"\n\n---\n\n{FOOTER}"
    answers["SectionBalance"] = {"keep_indices": [0, 1]}
    fixed = assessor._fix_d10_section_balance(
        "## Fieldwork\n\n" + _paragraph(range(150)) + end, SOURCES, None
    )
    assert fixed == "## Fieldwork\n\n" + _paragraph([0, 1]) + end
