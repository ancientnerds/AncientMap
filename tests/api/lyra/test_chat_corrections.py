# SPDX-License-Identifier: AGPL-3.0-only
"""A refused tool call and a made-up video cost the chat only themselves. No external services."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from api.services import lyra_agent as agent
from api.services import lyra_tools as tools
from tests.api.lyra.test_chat_validation import (  # noqa: F401 - chat is a fixture
    _answer,
    _call,
    _events,
    _reply,
    chat,
)
from tests.fake_sql import RecordingSession

GOOD = "study123456"
BAD = "invented123"


@pytest.fixture
def requests(chat, monkeypatch):  # noqa: F811
    """What each model call was given at the time. The agent goes on writing to its message list."""
    recorded = []
    backend = agent.get_backend.return_value

    async def generate(messages, **options):
        recorded.append((list(messages), options))
        return await backend.generate(messages, **options)

    monkeypatch.setattr(agent, "get_backend", Mock(return_value=SimpleNamespace(generate=generate)))
    return recorded


@pytest.fixture
def db(monkeypatch):
    session = RecordingSession()
    monkeypatch.setattr(tools, "get_session", lambda: session)
    return session


@pytest.mark.parametrize(
    ("args", "sent", "named"),
    [
        (
            '{"query": "excavation", "country": "Turkey"}',
            {"query": "excavation", "country": "Turkey"},
            "country",
        ),
        ('{"query": ', {}, "JSON object"),
        ('["excavation"]', {}, "JSON object"),
    ],
)
async def test_the_model_learns_why_its_tool_call_did_not_run(
    chat,  # noqa: F811
    requests,
    db,
    args,
    sent,
    named,
):
    corrected = _call("search_news", '{"query": "excavation"}', 2)
    events = await chat(
        _reply("", _call("search_news", args)),
        _reply("", corrected),
        _reply(),
        _reply("A trench."),
        _answer("A trench."),
    )
    # requests[0] extracts the news filters, requests[1] is the round with the bad call.
    turn, result = requests[2][0][-2:]
    assert isinstance(turn, AIMessage)
    assert [(call["id"], call["args"]) for call in turn.tool_calls] == [("tool_1", sent)]
    assert isinstance(result, ToolMessage)
    assert result.tool_call_id == "tool_1"
    assert named in result.content
    assert "query" in result.content or not sent
    # The refused call never searched. The corrected one did, and its result is the answer's.
    assert len(db.statements()) == 1
    assert [event["status"] for event in _events(events, "tool_call")] == ["error", "start", "done"]
    assert events[-1]["metadata"]["tool_calls"] == 1


async def test_a_sound_call_beside_a_refused_one_keeps_its_own_result(chat, requests, db):  # noqa: F811
    calls = [_call("search_news", '{"limt": 3}', 1), _call("search_news", '{"query": "dig"}', 2)]
    await chat(_reply("", *calls), _reply(), _reply("A trench."), _answer("A trench."))
    turn = next(m for m in requests[2][0] if isinstance(m, AIMessage))
    refused, answered = [m for m in requests[2][0] if isinstance(m, ToolMessage)]
    assert [call["id"] for call in turn.tool_calls] == ["tool_1", "tool_2"]
    assert (refused.tool_call_id, answered.tool_call_id) == ("tool_1", "tool_2")
    assert "limt" in refused.content
    assert "limt" not in answered.content
    assert len(db.statements()) == 1


@pytest.mark.parametrize(
    ("args", "database", "error"),
    [
        ('{"country": "Turkey"}', RecordingSession(), "search_news has no country"),
        ("{}", RuntimeError("connection refused"), "search_news — service temporarily unavailable"),
    ],
)
async def test_the_answer_without_any_tool_result_knows_the_tool_errors(
    chat,  # noqa: F811
    requests,
    monkeypatch,
    args,
    database,
    error,
):
    monkeypatch.setattr(tools, "get_session", Mock(side_effect=[database] * 3))
    events = await chat(
        *[_reply("", _call("search_news", args, n)) for n in range(1, 4)], _answer("A trench.")
    )
    messages, options = requests[-1]
    # This call offers no tools, so it carries no tool turns either.
    assert options["tools"] is None
    assert not [m for m in messages if isinstance(m, ToolMessage) or getattr(m, "tool_calls", None)]
    assert messages[-1].content.count(error) == 3
    assert [event["content"] for event in events if event["type"] == "diffusion"] == ["A trench."]


def _video(marker, video_id, channel="Dig"):
    return {"marker": marker, "video_id": video_id, "channel": channel, "timestamp_seconds": 90}


def _shown(text):
    # The second channel's name would end a sentence of its own.
    videos = [_video("v0", GOOD), _video("v1", BAD, "Who Dug? A Show"), _video("v2", "x" + BAD)]
    data = {"on_topic": True, "text": text, "videos": videos}
    shown, structured, _ = agent._parse_structured_output(json.dumps(data), valid_video_ids={GOOD})
    assert [video["video_id"] for video in structured["videos"]] == [GOOD]
    assert BAD not in shown
    return shown


KEPT = f"[▶ Dig 1:30](lyra-video:{GOOD}:90)"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "The wall is 4.5 m high and Roman legions built it around 122 AD «v1». It fell later.",
            "The wall is 4.5 m high and Roman legions built it around 122 AD. It fell later.",
        ),
        (
            "The tomb was opened in 1922 «v0», and Carter found gold in it «v1». It is in Luxor.",
            f"The tomb was opened in 1922 {KEPT}, and Carter found gold in it. It is in Luxor.",
        ),
        (
            "Dr. Reed dated the gate to c. 2500 BC (see «v1»). It still stands.",
            "Dr. Reed dated the gate to c. 2500 BC. It still stands.",
        ),
        ("The gate burned. See «v1» and «v0».", f"The gate burned. See {KEPT}."),
        ("The gate burned. See «v0» and «v1».", f"The gate burned. See {KEPT}."),
        ("The gate burned. See «v0», «v1» and «v2».", f"The gate burned. See {KEPT}."),
        ("The gate burned. See «v1», «v2» and «v0».", f"The gate burned. See {KEPT}."),
        ("The gate burned in 700 BC. «v1»", "The gate burned in 700 BC."),
        ("The gate burned in 700 BC. «v1».", "The gate burned in 700 BC."),
        (
            "- The gate burned in 700 BC. «v1»\n- It stood.",
            "- The gate burned in 700 BC.\n- It stood.",
        ),
    ],
)
def test_a_made_up_video_leaves_the_facts_and_the_real_video_beside_it(text, expected):
    assert _shown(text) == expected


@pytest.mark.parametrize(
    "pointer",
    [
        "Watch «v1» for more.",
        "For a short documentary, «v1».",
        "See «v1».",
        "You can learn more about this in «v1»!",
    ],
)
def test_a_sentence_that_only_points_to_a_made_up_video_goes_with_it(pointer):
    assert _shown(f"The wall is 4.5 m high. {pointer} It fell later.") == (
        "The wall is 4.5 m high. It fell later."
    )
    assert _shown(f"The wall is 4.5 m high.\n- {pointer}\n- It fell later.") == (
        "The wall is 4.5 m high.\n- It fell later."
    )
