"""Offline checks for source evidence, host identity and adapter failures."""

from unittest.mock import Mock

import httpx
import pytest

from pipeline.lyra import theo_sources as sources
from pipeline.lyra.theo_citations import CitationRegistry


def test_source_host_agrees_across_registry_and_blocklist():
    url = "https://WWW.Reddit.com.:443/r/history"
    registry = CitationRegistry()
    sid = registry.register_source(url, "Question", "Discussion")
    assert registry.sources[sid].domain == "reddit.com"
    assert registry.sources[sid].url == url


@pytest.mark.parametrize("host", ["Reddit.COM", "reddit.com:443", "old.reddit.com."])
def test_blocklist_uses_the_host_name(host):
    assert sources._is_blocked(f"https://{host}/r/history")


async def test_an_open_access_link_cannot_switch_to_a_blocked_host(monkeypatch):
    client = Mock()
    monkeypatch.setattr(sources.httpx, "Client", Mock(return_value=client))
    monkeypatch.setenv("THEO_UNPAYWALL_EMAIL", "fixture@example.org")
    client.get.return_value.json.return_value = {
        "best_oa_location": {"url": "https://reddit.com/x"}
    }
    original = "https://doi.org/10.0000/example"
    article = sources.RawSource(original, "Study", "Abstract", doi="10.0000/example")
    await sources.enrich_with_unpaywall([article])
    assert article.url == original
    client.close.assert_called_once_with()


async def test_unpaywall_does_not_open_an_unused_client(monkeypatch):
    client = Mock()
    monkeypatch.setattr(sources.httpx, "Client", client)
    monkeypatch.setenv("THEO_UNPAYWALL_EMAIL", "fixture@example.org")
    await sources.enrich_with_unpaywall([sources.RawSource("https://example.org", "Study", "")])
    client.assert_not_called()


async def test_a_site_name_alone_does_not_supply_a_snippet(monkeypatch):
    monkeypatch.setattr(sources, "search_sites", Mock(return_value=[{"name": "Quarry"}]))
    (source,) = await sources.UnifiedSitesAdapter().search("Quarry")
    assert "Quarry" in source.title
    assert source.snippet == ""


async def test_smithsonian_preserves_text_and_structured_titles_in_one_response(monkeypatch):
    client = Mock()
    monkeypatch.setattr(sources.httpx, "Client", Mock(return_value=client))
    titles = ["Survey", {"content": "Map"}, {"content": None}]
    rows = [
        {
            "content": {
                "descriptiveNonRepeating": {
                    "record_link": f"https://example.org/{i}",
                    "title": title,
                }
            }
        }
        for i, title in enumerate(titles)
    ]
    client.request.return_value = httpx.Response(
        200, json={"response": {"rows": rows}}, request=httpx.Request("GET", "https://example.org")
    )
    result = await sources.SmithsonianAdapter("fixture").search("Survey")
    assert [s.title for s in result] == ["Survey", "Map", ""]


@pytest.mark.parametrize(
    "adapter_type", [sources.OpenAlexAdapter, sources.SmithsonianAdapter, sources.EuropeanaAdapter]
)
async def test_status_errors_report_the_failure_without_the_query_string(
    monkeypatch, caplog, adapter_type
):
    client = Mock()
    monkeypatch.setattr(sources.httpx, "Client", Mock(return_value=client))
    request = httpx.Request("GET", "https://example.org/search?api_key=query-canary")
    client.get.return_value = client.request.return_value = httpx.Response(403, request=request)
    adapter = adapter_type() if adapter_type is sources.OpenAlexAdapter else adapter_type("fixture")
    assert await adapter.search("Quarry") == []
    assert "403" in caplog.text
    assert "query-canary" not in caplog.text
