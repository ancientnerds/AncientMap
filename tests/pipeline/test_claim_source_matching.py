"""Regression cases for locating a claim and comparing copied record identifiers."""

import pytest

from pipeline.lyra.claim_support import locate_support, sentence_defects
from pipeline.lyra.paper_claim_gate import check_paragraph_markers


@pytest.mark.parametrize(
    ("claim", "record"),
    [
        ("doi:10.1029/1999JA900500", "https://doi.org/10.1029/1999ja900500"),
        ("PMID: 11755611", "https://pubmed.ncbi.nlm.nih.gov/11755611/"),
        ("ISBN 978-0-306-40615-7", "ISBN: 978-0-306-40615-7"),
        ("arXiv:1607.03963", "https://arxiv.org/abs/1607.03963"),
    ],
)
def test_identifier_gate_compares_the_parsed_ids_on_both_sides(claim, record):
    issues = check_paragraph_markers(f"The record is {claim} [1].", {1: record})
    assert "identifier" not in {issue.rule for issue in issues}


@pytest.mark.parametrize(
    ("claim", "record", "rule"),
    [
        ("doi:10.1029/1999ja90050", "doi:10.1029/1999ja900500", "identifier"),
        ("PMID:1175561", "PMID:11755611", "identifier"),
        ("LA 1156", "LA 11568", "site_code"),
    ],
)
def test_a_prefix_of_another_record_is_not_the_same_record(claim, record, rule):
    issues = check_paragraph_markers(f"The record is {claim} [1].", {1: record})
    assert rule in {issue.rule for issue in issues}


def test_literal_claim_matches_whole_words_even_if_a_partial_match_comes_first():
    assert locate_support("built the wall.", "They rebuilt the wall.") is None
    source = "They built the walls. They built the wall."
    located = locate_support("They built the wall.", source)
    assert located is not None
    assert located.quote == "They built the wall."


def test_lowercase_expansion_preserves_original_source_offsets():
    # Capital dotted I lowercases to two code points.
    source = "The road leads to İzmir. The stones remain"
    located = locate_support("The stones remain.", source)
    assert located is not None
    assert source[located.start : located.end] == located.quote == "The stones remain"


def test_a_marker_only_line_does_not_break_sentence_checks():
    assert sentence_defects("[1] [2]\nThis remains unresolved..")[0].kind == "double_stop"


def test_sentence_check_does_not_trim_the_final_letters_of_a_function_word():
    assert sentence_defects("The wall stood unless.")[0].kind == "ends_on_function_word"
