# SPDX-License-Identifier: AGPL-3.0-only
"""Only Discord's "unknown member" means that somebody is outside the guild.

A first question registers the player with the roles of the guild member. After a failed
lookup that account had no roles and no grants, and the answer was "No credits remaining".
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from api.services import discord_bot

FAILED = "Something went wrong. Please try again later."


def _http(kind, status):
    return kind(MagicMock(status=status, reason="test"), "test")


@pytest.fixture(params=["dm", "thread"])
def ask(request, monkeypatch):
    """Deliver one message on each path; return the members _handle_ask saw and the replies."""

    def deliver(guild):
        bot = discord_bot.LyraBot()
        monkeypatch.setattr(bot, "get_guild", lambda _id: guild)
        handle_ask = AsyncMock(return_value=("Answer", []))
        monkeypatch.setattr(discord_bot, "_handle_ask", handle_ask)
        monkeypatch.setattr(discord_bot, "_build_history", AsyncMock(return_value=[]))
        monkeypatch.setattr(discord_bot, "_purge_signin_errors", AsyncMock())
        send = AsyncMock()
        channel = MagicMock()
        channel.send = send
        message = SimpleNamespace(
            id=1, content="Question", channel=channel, author=SimpleNamespace(id=42), reply=send
        )
        handler = {"dm": bot._handle_dm_message, "thread": bot._handle_thread_message}
        asyncio.run(handler[request.param](message))
        members = [call.kwargs["member"] for call in handle_ask.await_args_list]
        return members, [call.args[0] for call in send.await_args_list]

    return deliver


def _guild(cached=None, **fetch):
    return SimpleNamespace(get_member=lambda _id: cached, fetch_member=AsyncMock(**fetch))


@pytest.mark.parametrize(
    "failure",
    [
        _http(discord.HTTPException, 429),
        _http(discord.DiscordServerError, 503),
        _http(discord.Forbidden, 403),
        TimeoutError(),
    ],
    ids=["429", "503", "403", "timeout"],
)
def test_a_failed_lookup_registers_nobody_and_says_so(ask, failure):
    assert ask(_guild(side_effect=failure)) == ([], [FAILED])


def test_an_unknown_guild_registers_nobody_and_says_so(ask):
    assert ask(None) == ([], [FAILED])


def test_a_confirmed_absence_is_asked_without_a_member(ask):
    assert ask(_guild(side_effect=_http(discord.NotFound, 404))) == ([None], ["Answer"])


def test_a_member_is_fetched_only_when_not_cached(ask):
    member = object()
    assert ask(_guild(return_value=member)) == ([member], ["Answer"])
    guild = _guild(cached=member)
    assert ask(guild) == ([member], ["Answer"])
    guild.fetch_member.assert_not_awaited()
