# SPDX-License-Identifier: AGPL-3.0-only
"""A gateway replay of a recent message is never answered, and so never charged, twice.

DB-less and offline: the bot is built without logging in, and the DM handler, which
takes the credits, is replaced by a recorder.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord

from api.services import discord_bot


def test_only_the_oldest_message_is_forgotten_when_the_replay_memory_is_full(monkeypatch):
    bot = discord_bot.LyraBot()
    handler = AsyncMock()
    monkeypatch.setattr(bot, "_handle_dm_message", handler)
    author = SimpleNamespace(bot=False)
    channel = MagicMock(spec=discord.DMChannel)
    messages = [SimpleNamespace(id=i, author=author, channel=channel) for i in range(1, 502)]

    async def deliver(batch):
        for message in batch:
            await bot.on_message(message)

    def handled():
        return [call.args[0].id for call in handler.await_args_list]

    asyncio.run(deliver(messages))
    assert handled() == list(range(1, 502))

    # The message that filled the memory is the likeliest one to be replayed.
    handler.reset_mock()
    asyncio.run(deliver([messages[-1]]))
    assert handled() == []

    # All of the latest 500 are remembered. Message 1 made room for message 501.
    asyncio.run(deliver(messages[1:]))
    assert handled() == []
    asyncio.run(deliver([messages[0]]))
    assert handled() == [1]
