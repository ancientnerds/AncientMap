# SPDX-License-Identifier: AGPL-3.0-only
"""The library cites only the public edition of a completed research paper."""

import json
from types import SimpleNamespace

import pytest

from pipeline.library_aggregator import LibraryAggregator
from pipeline.research_html_renderer import PUBLIC_PAPER_WHERE
from tests.fake_sql import OrmSession


def _paper(result):
    return SimpleNamespace(id="1", slug="paper", question="Question", result_json=result)


def test_library_uses_the_public_research_filter():
    session = OrmSession()
    LibraryAggregator()._scan_research(session)
    assert PUBLIC_PAPER_WHERE in session.sql[0]


@pytest.mark.parametrize("published", [True, False])
def test_the_library_reads_the_version_shown_on_the_paper_page(published):
    result = {"title": "Title", "report": "## References\n[1] Draft — https://example.org/draft"}
    if published:
        result["published_report"] = "## References\n[1] Reviewed — https://example.org/public"
    library = LibraryAggregator()
    library._scan_research(OrmSession([[_paper(json.dumps(result))]]))
    (row,) = library.pending.values()
    assert row["url"] == (
        "https://example.org/public" if published else "https://example.org/draft"
    )


def test_malformed_paper_data_cannot_pass_as_a_zero_citation_scan():
    with pytest.raises(json.JSONDecodeError):
        LibraryAggregator()._scan_research(OrmSession([[_paper("{bad")]]))
