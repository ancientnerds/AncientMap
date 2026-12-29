"""Content fetch keeps domain policies and configuration failures visible."""

import asyncio
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from pipeline.lyra import config
from pipeline.lyra.handlers import content_fetch
from pipeline.lyra.handlers.content_fetch import fetch_domain_policy
from pipeline.lyra.research_events import EventBus, SourcesAudited
from pipeline.lyra.research_state import ResearchAngle, ResearchState
from pipeline.lyra.training_corpus import reservation_for

HOST = "example.org"
PAGE = f"https://{HOST}/articles/one"
ROBOTS = httpx.Response(200, text="User-agent: *\nDisallow: /articles/\n")
TDM = httpx.Response(200, json=[{"location": "/articles/", "tdm-reservation": 1}])


@pytest.mark.parametrize(
    ("robots", "tdmrep", "expected"),
    [
        (ROBOTS, httpx.ReadTimeout("timeout"), "robots_txt"),
        (httpx.ReadTimeout("timeout"), TDM, "tdmrep"),
        (httpx.Response(503), httpx.Response(404), "check_failed"),
        (httpx.Response(404), httpx.Response(429), "check_failed"),
        (httpx.Response(404), httpx.Response(404), ""),
    ],
)
async def test_reservation_status_survives_partial_failure(monkeypatch, robots, tdmrep, expected):
    async def get(self, url):
        answer = robots if url.endswith("/robots.txt") else tdmrep
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    policy = await fetch_domain_policy(HOST)
    decision = reservation_for(PAGE, policy)
    assert decision.signal == expected
    assert decision.opt_out is (expected in ("robots_txt", "tdmrep"))
    if expected in ("robots_txt", "tdmrep"):
        # A non-reserved path on the same host still lacks the other answer.
        assert reservation_for(f"https://{HOST}/other", policy).signal == "check_failed"


async def test_prompt_and_archive_skip_only_matching_hosts(monkeypatch):
    angle = ResearchAngle("a", "Ur", "")
    state = ResearchState(question="q", angles=[angle])
    handler = content_fetch.ContentFetchHandler(state, EventBus(state), asyncio.Semaphore(1))
    for url in (
        "https://example.org/cite/doi.org",
        "https://notyoutube.com/news",
        "https://M.YOUTUBE.COM./watch",
    ):
        angle.source_ids.append(state.registry.register_source(url, "title", "snippet"))
    monkeypatch.setattr(content_fetch, "already_archived", lambda ids: set())
    handler._domain_policies = AsyncMock(return_value={})
    handler._fetch_one = AsyncMock(return_value=None)
    await handler._on_sources_audited(SourcesAudited("a", 3, 0))
    handler._domain_policies.assert_awaited_once_with({"example.org", "notyoutube.com"})
    assert [c.args[1] for c in handler._fetch_one.await_args_list] == [
        "https://example.org/cite/doi.org",
        "https://notyoutube.com/news",
    ]


@pytest.mark.parametrize(
    "resolve", [content_fetch._resolve_archive_settings, content_fetch._resolve_max_content_chars]
)
def test_invalid_settings_reach_the_handlers_error_path(monkeypatch, resolve):
    monkeypatch.setattr(config, "_get_settings", Mock(side_effect=RuntimeError("config failure")))
    with pytest.raises(RuntimeError, match="config failure"):
        resolve()
