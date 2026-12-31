# SPDX-License-Identifier: AGPL-3.0-only
"""Lyra's chat pipeline at its HTTP, model and retrieval boundaries, without external services."""

import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError

from api.routes.lyra import LyraChatRequest, _stream_response
from api.services import lyra_agent as agent
from api.services import lyra_tools as tools
from api.services.lyra_schema import validate_structured_response
from api.services.lyra_tool_prompts import TOOL_RESULT_INSTRUCTIONS
from tests.fake_sql import RecordingSession


@pytest.mark.parametrize(("kind", "value"), [("site", "bad-site"), ("news", "not-a-story")])
def test_invalid_context_fails_before_retrieval(kind, value):
    with pytest.raises(ValidationError, match="context_id"):
        LyraChatRequest(message="Where?", context_type=kind, context_id=value)


def test_valid_context_ids_are_accepted():
    for kind, value in [
        ("site", "12345678-1234-4321-8123-123456789abc"),
        ("news", "37"),
        ("empire", "it_roman_principate"),
        ("global", None),
    ]:
        chat = LyraChatRequest(message="Where?", context_type=kind, context_id=value)
        assert chat.context_id == value


@pytest.mark.parametrize(
    "values",
    [
        {"message": ""},
        {"message": "a" * 4001},
        {"history": [{"role": "user", "content": "a" * 4001}]},
        {"history": [{"role": "user", "content": "hi"}] * 51},
        {"history": [{"role": "system", "content": "hi"}]},
        {"images": [{"data": "data:image/jpeg;base64,QQ=="}] * 6},
        {"images": [{"data": "data:image/jpeg;base64," + "A" * 2_000_000}]},
        {"images": [{"data": "data:image/svg+xml;base64,QQ=="}]},
    ],
)
def test_http_request_limits(values):
    with pytest.raises(ValidationError):
        LyraChatRequest.model_validate({"message": "hi"} | values)


def _reply(content="A summary.", *calls, **extra):
    return {
        "content": content,
        "tool_calls": list(calls),
        "usage": {"input": 50, "output": 15},
        **extra,
    }


def _call(name, args, index=1):
    return {"id": f"tool_{index}", "name": name, "args": args}


def _answer(text="A summary.", **fields):
    return _reply(json.dumps({"on_topic": True, "text": text, **fields}))


@pytest.fixture
def chat(monkeypatch):
    """Run the actual chat loop with recorded model responses and no remote retrieval."""
    monkeypatch.setattr(agent, "_expand_query", AsyncMock(return_value=["Rome"]))
    monkeypatch.setattr(
        agent, "_auto_retrieve", Mock(return_value=("", [], [], None, 0, [], [], [], []))
    )
    monkeypatch.setattr(agent, "_get_related_news", Mock(return_value=[]))
    backend = SimpleNamespace(generate=AsyncMock())
    monkeypatch.setattr(agent, "get_backend", Mock(return_value=backend))

    async def stream(*replies, filters=None, **options):
        if filters is None:
            filters = _reply("{}")
        backend.generate.side_effect = [filters, *replies]
        return [event async for event in agent.run_agent_stream("Where is Rome?", **options)]

    return stream


def _events(events, stage):
    return [event for event in events if event.get("stage") == stage]


@pytest.mark.parametrize(
    "bad", ['{"limit": 999}', '{"site_names":"Rome"}', "{", "", '{"min_significance":0}']
)
async def test_bad_filter_response_is_reported_without_reaching_sql(chat, bad):
    events = await chat(_reply(), _answer(), filters=_reply(bad))
    assert _events(events, "filter_extraction")[-1]["status"] == "error"
    agent._get_related_news.assert_not_called()
    assert events[-1]["type"] == "done"


async def test_filters_keep_zero_and_drop_only_null_values(chat):
    events = await chat(_reply(), _answer(), filters=_reply('{"max_year":0,"country":null}'))
    assert _events(events, "filter_extraction")[-1]["status"] == "done"
    agent._get_related_news.assert_called_once_with(max_year=0)


@pytest.mark.parametrize("args", ["{", "[]", "null", "", '"not an object"', '{"unsupported":true}'])
async def test_malformed_tool_arguments_never_start_a_default_search(chat, monkeypatch, args):
    db = RecordingSession()
    monkeypatch.setattr(tools, "get_session", lambda: db)
    events = await chat(_reply("", _call("search_news", args)), _reply(), _answer(), _answer())
    assert not db.statements()
    assert _events(events, "tool_call")[-1]["status"] == "error"
    assert events[-1]["type"] == "done"


@pytest.mark.parametrize("detail", ["internal detail", "database not found"])
async def test_tool_error_is_neither_a_miss_nor_a_raw_database_error(chat, monkeypatch, detail):
    monkeypatch.setattr(tools, "get_session", Mock(side_effect=RuntimeError(detail)))
    events = await chat(_reply("", _call("list_channels", "{}")), _reply(), _answer())
    assert _events(events, "tool_call")[-1]["status"] == "error"
    assert detail not in json.dumps(events)
    assert "found no results" not in json.dumps(events)


def test_unrecognized_radar_status_does_not_expand_to_all_discoveries(monkeypatch):
    db = RecordingSession()
    monkeypatch.setattr(tools, "get_session", lambda: db)
    result = tools.search_radar.invoke({"status": "unrecognized"})
    assert not db.statements()
    assert "invalid" in result.lower()


def test_radar_at_the_prime_meridian_is_not_missing_a_coordinate(monkeypatch):
    row = SimpleNamespace(
        name="Settlement",
        corrected_name=None,
        enrichment_status="enriched",
        mention_count=1,
        score=1,
        country="UK",
        site_type="fort",
        period_name=None,
        description=None,
        lat=51,
        lon=0,
        wikipedia_url=None,
    )
    db = RecordingSession({"FROM user_contributions": [row]})
    monkeypatch.setattr(tools, "get_session", lambda: db)
    (item,) = json.loads(tools.search_radar.invoke({"status": "enriched"}))
    assert (item["lat"], item["lon"]) == (51, 0)


def test_site_context_and_empire_year_zero_are_not_unknown(monkeypatch):
    from api.services import lyra_prompts

    row = SimpleNamespace(
        name="Fort",
        site_type="fort",
        period_name=None,
        country="UK",
        description=None,
        period_start=0,
    )
    db = RecordingSession({"FROM unified_sites": [row]})
    monkeypatch.setattr(lyra_prompts, "get_session", lambda: db)
    monkeypatch.setattr(lyra_prompts, "load_seshat_polities", lambda: {"a": {"name": "Rome"}})
    assert "(start: 0)" in lyra_prompts._build_context_prompt(
        "site", "12345678-1234-4321-8123-123456789abc", None
    )
    assert "at year 0" in lyra_prompts._build_context_prompt("empire", "a", 0)


async def test_bad_filter_diagnostic_is_not_exposed_in_pipeline_metadata(chat):
    events = await chat(_reply(), _answer(), filters=RuntimeError("internal detail"))
    assert "internal detail" not in json.dumps(events)
    assert _events(events, "filter_extraction")[-1]["status"] == "error"


async def test_no_done_event_for_an_empty_answer(chat):
    agent.get_backend.return_value.generate.return_value = _reply(" ")
    response = _stream_response("Hi", None, None, "global", None, None)
    events = [chunk async for chunk in response.body_iterator]
    assert events[-1].startswith("event: error")
    assert not any(event.startswith("event: done") for event in events)


def test_chat_instructions_refer_only_to_registered_tools():
    registered = {tool.name for tool in tools.TOOLS}
    calls = re.findall(r"`((?:vector_|search_|get_|list_)\w+)", agent.LYRA_SYSTEM_PROMPT)
    assert set(calls) <= registered
    assert TOOL_RESULT_INSTRUCTIONS.keys() == registered


def test_registered_tools_are_read_only_and_limit_retrieval(monkeypatch):
    from pipeline.lyra import site_search

    site_id = "12345678-1234-4321-8123-123456789abc"
    db = RecordingSession({"SELECT id::text FROM unified_sites": [SimpleNamespace(id=site_id)]})
    monkeypatch.setattr(tools, "get_session", lambda: db)
    monkeypatch.setattr(site_search, "get_session", lambda: db)
    hybrid = Mock(return_value=([], 1))
    monkeypatch.setattr(tools, "_hybrid_search", hybrid)
    query = "Rome" * 150
    search = {"query": query, "limit": 999}
    calls = {
        "search_sites": search,
        "get_site_details": {"site_id": site_id},
        "search_news": {**search, "days_back": 999},
        "get_empire_data": {"empire_id": "it_roman_principate"},
        "vector_search": search,
        "search_radar": search,
        "list_channels": {},
        "get_site_images": {"site": site_id, "limit": 999},
        "search_articles": search,
        "search_empires": search,
    }
    results = {tool.name: tool.invoke(calls[tool.name]) for tool in tools.TOOLS}
    assert results.keys() == calls.keys()
    assert all(isinstance(value, str) for value in results.values())
    assert results["list_channels"] == "[]"
    assert results["search_articles"] == "No article passages found matching the search."
    assert all(sql.lstrip().startswith("SELECT") and query not in sql for sql in db.statements())
    assert db.commits == 0
    params = [params for _, params in db.log if "limit" in params]
    assert sorted(p["limit"] for p in params) == [20, 20, 25, 50, 50]
    assert next(p["days_interval"] for p in params if "days_interval" in p) == 365
    assert {c.kwargs["collection"]: c.kwargs["limit"] for c in hybrid.call_args_list} == {
        "sites": 20,
        "articles": 10,
        "empires": 10,
    }
    assert all(c.args[0] == query[:500] for c in hybrid.call_args_list)


@pytest.mark.parametrize("data", [None, "{}", '{"polities": []}'])
def test_missing_or_malformed_seshat_data_does_not_claim_a_polity_is_unknown(monkeypatch, data):
    monkeypatch.setattr(tools, "_seshat_data", None)
    if data is None:
        exists = tools.Path.exists
        monkeypatch.setattr(
            tools.Path, "exists", lambda path: path.name != "polities.json" and exists(path)
        )
        monkeypatch.setattr(tools.Path, "read_text", Mock(side_effect=FileNotFoundError))
        error = FileNotFoundError
    else:
        monkeypatch.setattr(tools.Path, "read_text", Mock(return_value=data))
        error = ValueError
    with pytest.raises(error):
        tools.get_empire_data.invoke({"empire_id": "it_roman_principate"})


def test_empire_tool_reads_the_shipped_file_independently_of_the_cwd(monkeypatch, tmp_path):
    path = Path("ancient-nerds-map/src/data/seshat/polities.json")
    expected = json.loads(path.read_text(encoding="utf-8"))["polities"]
    monkeypatch.setattr(tools, "_seshat_data", None)
    monkeypatch.chdir(tmp_path)
    details = json.loads(tools.get_empire_data.invoke({"empire_id": "it_roman_principate"}))
    assert "name" in details
    assert tools.load_seshat_polities() == expected


async def test_journal_passages_are_reused_without_a_second_vector_query(chat, monkeypatch):
    item = {"article_id": 37, "title": "Forum", "text_preview": "Excavations in Rome."}
    search = Mock(return_value=([item], 42))
    monkeypatch.setattr(tools, "_hybrid_search", search)
    monkeypatch.setattr(agent, "_hybrid_search", search)
    args = json.dumps({"query": "R" * 550, "limit": 0})
    events = await chat(_reply("", _call("search_articles", args)), _reply(), _reply(), _answer())
    search.assert_called_once_with("R" * 500, collection="articles", limit=1)
    assert events[-1]["metadata"]["tokens"]["voyage"] == 42
    annotation = agent.get_backend.return_value.generate.await_args.args[0][-1].content
    assert '"article_id": 37' in annotation


async def test_news_found_only_by_the_tool_are_sent_to_the_sidebar(chat, monkeypatch):
    row = SimpleNamespace(
        id=1,
        headline="Rome",
        summary="Excavations",
        significance=3,
        news_category="excavation",
        channel_name="History",
        video_id="study123456",
        video_title="Rome",
        canonical_site_name="Rome",
        site_name_extracted="Rome",
        created_at="2026-12-29",
        timestamp_seconds=0,
    )
    db = RecordingSession({"FROM news_items": [row]})
    monkeypatch.setattr(tools, "get_session", lambda: db)
    events = await chat(_reply("", _call("search_news", "{}")), _reply(), _reply(), _answer())
    news = [event["news"] for event in events if event["type"] == "news"]
    assert len(news) == 1
    assert news[0][0]["video_id"] == row.video_id
    assert news[0][0]["timestamp_seconds"] == 0


@pytest.mark.parametrize(("lat", "lon"), [(0, 27), (51, 0)])
async def test_a_site_on_an_axis_still_has_coordinates(chat, lat, lon):
    site = {"id": "site", "name": "Fort", "lat": lat, "lon": lon, "relevance": 1.0}
    agent._auto_retrieve.return_value = ("Fort", [site], [], 1.0, 0, [], [], [], [])
    events = await chat(_reply(), _answer())
    assert events[-1]["metadata"]["site_ids_found"] == ["site"]


@pytest.mark.parametrize("use_tool", [False, True])
async def test_empty_video_catalogue_never_licenses_a_made_up_video(chat, monkeypatch, use_tool):
    monkeypatch.setattr(tools, "get_session", RecordingSession)
    video = {
        "marker": "v0",
        "video_id": "invented123",
        "channel": "History",
        "timestamp_seconds": 0,
    }
    marker = _answer("The Roman Forum. See «v0»", videos=[video])
    replies = [_reply("", _call("list_channels", "{}")), _reply()] if use_tool else []
    events = await chat(*replies, _reply("The Roman Forum."), marker)
    answer = next(event["content"] for event in events if event["type"] == "diffusion")
    assert "Roman Forum" in answer
    assert "lyra-video:" not in answer
    assert "invented123" not in json.dumps(events[-1])


async def test_retrieved_video_is_kept_on_the_simple_path(chat):
    video = {
        "marker": "v0",
        "video_id": "study123456",
        "channel": "History",
        "timestamp_seconds": 0,
    }
    agent._auto_retrieve.return_value = ("[youtube: study123456]", [], [], 1.0, 0, [], [], [], [])
    events = await chat(_reply(), _answer("The Forum. See «v0».", videos=[video]))
    answer = next(event["content"] for event in events if event["type"] == "diffusion")
    assert "lyra-video:study123456:0" in answer


def test_site_content_links_can_identify_a_retrieved_video():
    site = {"content_links": [{"url": "https://youtu.be/study123456?t=1"}]}
    results = [f"[get_site_details] {json.dumps(site)}"]
    assert agent._retrieved_video_ids("", [], [], results) == {"study123456"}


@pytest.mark.parametrize("values", [{"lat": 99, "lon": 0}, {"lat": 0}, {"lat": 0, "lon": None}])
def test_invalid_coordinates_are_neither_zero_filled_nor_clickable(values):
    data = {"text": "The Forum. «c0»", "coords": [{"marker": "c0", **values}]}
    assert validate_structured_response(data)
    text, structured, _ = agent._parse_structured_output(json.dumps(data), valid_video_ids=set())
    assert "lyra-coord:" not in text
    assert not (structured or {}).get("coords")


@pytest.mark.parametrize("with_markers", [True, False])
async def test_web_citations_preserve_source_identity_when_renumbering(chat, with_markers):
    sources = [{"title": f"Report {n}", "url": f"https://example.org/{n}"} for n in range(1, 4)]
    web = _reply(web_citations=sources)
    text = "One find [2]. Another [3]."
    fields = (
        {"countries": [{"marker": "f0", "name": "Italy", "code": "IT"}]} if with_markers else {}
    )
    events = await chat(web, _reply(), _reply(text), _answer(text, **fields), web_search=True)
    answer = next(event["content"] for event in events if event["type"] == "diffusion")
    assert answer == "One find [1]. Another [2]."
    links = events[-1]["metadata"]["structured_output"]["links"]
    assert [(link["citation"], link["url"]) for link in links] == [
        (1, sources[1]["url"]),
        (2, sources[2]["url"]),
    ]
