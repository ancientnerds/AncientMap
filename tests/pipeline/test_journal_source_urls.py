# SPDX-License-Identifier: AGPL-3.0-only
"""The citation and its numbered source must link to the same URL."""

from pipeline.article_html_renderer import (
    journal_citation_anchors,
    markdown_to_html,
    parse_web_citations,
)


def test_parentheses_in_a_source_url_survive_in_the_citation():
    url = "https://en.wikipedia.org/wiki/Troy_(archaeological_site)"
    text = f"The excavations [1].\n\n### Sources\n\n1. [Troy]({url})\n"
    html = journal_citation_anchors(markdown_to_html(text), parse_web_citations(text))
    assert html.count(f'href="{url}"') == 2
