# SPDX-License-Identifier: AGPL-3.0-only
"""One question gets one answer, built from what the tools returned. No external services."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from api.services import lyra_agent as agent
from api.services import lyra_tools as tools
from api.services.lyra_schema import expand_markers
from tests.api.lyra.test_chat_validation import (  # noqa: F401 - chat is a fixture
    _answer,
    _call,
    _events,
    _reply,
    chat,
)
from tests.fake_sql import RecordingSession

ROME = "it_roman_principate"


def _catalogue() -> dict:
    """The entities the annotation call was given."""
    prompt = agent.get_backend.return_value.generate.await_args.args[0][-1].content
    text = prompt.split("## Entities Catalogue\n", 1)[1].split("\n\n## Prose to Annotate", 1)[0]
    return json.loads(text)


def _shown(events: list[dict]) -> list[str]:
    return [event["content"] for event in events if event["type"] == "diffusion"]


@pytest.fixture
def failing_model(monkeypatch):
    """Three retryable failures, which end a round without a reply."""
    monkeypatch.setattr(agent.asyncio, "sleep", AsyncMock())
    return [RuntimeError("empty content")] * 3


async def test_relative_years_follow_the_current_year(chat, monkeypatch):  # noqa: F811
    clock = Mock(wraps=datetime)
    clock.now.return_value = datetime(2027, 1, 2, tzinfo=UTC)
    monkeypatch.setattr(agent, "datetime", clock)
    await chat(_reply(), _answer())
    prompt = agent.get_backend.return_value.generate.await_args_list[0].args[0][0].content
    assert "The current year is 2027." in prompt
    assert "2026" not in prompt
    assert '"older than N years" → 2027 - N' in prompt
    assert '"last 3000 years" → -973' in prompt
    assert '"max_year": 27,' in prompt


async def test_a_failed_round_after_a_tool_leaves_the_answer_to_the_synthesis(chat, failing_model):  # noqa: F811
    call = _call("get_empire_data", json.dumps({"empire_id": ROME}))
    events = await chat(
        _reply("", call), *failing_model, _reply("Rome grew."), _answer("Rome grew.")
    )
    assert _shown(events) == ["Rome grew."]
    rounds = [event["status"] for event in _events(events, "llm_round")]
    assert rounds == ["start", "done", "start", "error", "start", "done"]
    assert events[-1]["type"] == "done"


async def test_a_failed_round_without_tools_still_answers_from_the_retrieved_data(
    chat,  # noqa: F811
    failing_model,
):
    events = await chat(*failing_model)
    assert _shown(events) == [agent._build_fallback_response("", [], [])]
    assert [event["status"] for event in _events(events, "llm_round")] == ["start", "error"]


async def test_a_refused_round_is_closed_in_the_trace(chat):  # noqa: F811
    events = await chat(agent.LyraRefusal(None))
    assert _shown(events) == [agent._REFUSAL_RESPONSE]
    assert [event["status"] for event in _events(events, "llm_round")] == ["start", "done"]


def test_empire_data_names_the_polity_it_describes():
    details = json.loads(tools.get_empire_data.invoke({"empire_id": ROME}))
    assert details["polity_id"] == ROME
    unknown = json.loads(tools.get_empire_data.invoke({"empire_id": "atlantis"}))
    assert "polity_id" not in unknown


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("get_empire_data", {"empire_id": ROME}),
        ("search_empires", {"query": "Rome"}),
        ("vector_search", {"query": "Rome", "collection": "empires"}),
    ],
)
async def test_every_empire_tool_reaches_the_annotation(chat, monkeypatch, name, args):  # noqa: F811
    # The full payload of a polity runs past any fixed cut of the tool's text.
    item = {"polity_id": ROME, "name": "Roman Empire", "text_preview": "Rome. " * 1000}
    monkeypatch.setattr(tools, "_hybrid_search", Mock(return_value=([item], 1)))
    await chat(_reply("", _call(name, json.dumps(args))), _reply(), _reply("Rome grew."), _answer())
    (empire,) = _catalogue()["empires"]
    assert empire["polity_id"] == ROME
    assert empire["name"]


async def test_an_empire_found_twice_is_catalogued_once(chat, monkeypatch):  # noqa: F811
    item = {"polity_id": ROME, "name": "Roman Empire"}
    monkeypatch.setattr(tools, "_hybrid_search", Mock(return_value=([item], 1)))
    calls = [
        _call("search_empires", '{"query": "Rome"}', 1),
        _call("get_empire_data", json.dumps({"empire_id": ROME}), 2),
    ]
    await chat(_reply("", *calls), _reply(), _reply("Rome grew."), _answer())
    assert _catalogue()["empires"] == [{"polity_id": ROME, "name": "Roman Empire"}]


async def test_a_long_channel_list_reaches_the_annotation(chat, monkeypatch):  # noqa: F811
    rows = [
        SimpleNamespace(id=f"UC{n:022}", name=f"Channel {n}", enabled=True, video_count=n)
        for n in range(100)
    ]
    db = RecordingSession({"FROM news_channels": rows})
    monkeypatch.setattr(tools, "get_session", lambda: db)
    await chat(_reply("", _call("list_channels", "{}")), _reply(), _reply("Many."), _answer())
    links = _catalogue()["links"]
    assert len(links) == 10
    assert links[0] == {
        "text": "Channel 0",
        "url": f"https://www.youtube.com/channel/UC{0:022}",
    }


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("IT", "[Italy](flag:IT)"),
        ("it", "[Italy](flag:it)"),
        ("GB-SCT", "[Italy](flag:GB-SCT)"),  # flags-flat ships the home nations
        ("ITA", "Italy"),
        ("", "Italy"),
        ("../x", "Italy"),
    ],
)
def test_only_a_country_code_becomes_a_flag(code, expected):
    country = {"marker": "f0", "name": "Italy", "code": code}
    text, issues = expand_markers({"text": "«f0»", "countries": [country]})
    assert text == expected
    assert bool(issues) == (expected == "Italy")
