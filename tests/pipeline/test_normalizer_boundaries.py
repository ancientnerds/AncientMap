# SPDX-License-Identifier: AGPL-3.0-only
"""Dates the loader and the period reader must not lose or widen."""

import pytest

from pipeline.normalizers.dates import parse_iso_date, parse_year
from pipeline.periods import century_range


@pytest.mark.parametrize("parse", [parse_year, parse_iso_date])
@pytest.mark.parametrize(
    ("text", "year"),
    [
        ("-0044-03-15", -44),
        ("-0500-00-00T00:00:00Z", -500),
        ("-0044", -44),
        ("+0044-03-15", 44),
        ("2024-01-15", 2024),
        ("undated", None),
    ],
)
def test_iso_year_includes_the_sign(parse, text, year):
    assert parse(text) == year


@pytest.mark.parametrize(
    ("text", "span"),
    [
        ("EARLY 19TH CENTURY", (1801, 1850)),
        ("Late 3rd century BC", (-249, -200)),
        ("THE EARLY 3RD C. BCE", (-299, -250)),
        ("Middle 19th Century", None),
    ],
)
def test_century_qualifiers_are_case_insensitive(text, span):
    assert century_range(text) == span
