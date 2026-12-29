# SPDX-License-Identifier: AGPL-3.0-only
"""Lyra turns a supplied band into a start year, then rebuilds the label from it."""

import pytest

from pipeline.utils.text import (
    PERIOD_BUCKETS,
    bucket_edge,
    categorize_period,
    extract_period_from_text,
)


@pytest.mark.parametrize("band", [name for name, _, _ in PERIOD_BUCKETS])
def test_extracted_period_band_round_trips(band):
    year = extract_period_from_text(f" {band} ")
    assert year == bucket_edge(band)
    assert categorize_period(year) == band


def test_an_exact_boundary_year_is_still_the_year_given():
    assert extract_period_from_text("4500 BC") == -4500
