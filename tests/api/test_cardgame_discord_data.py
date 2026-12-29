# SPDX-License-Identifier: AGPL-3.0-only
"""Exercise the actual slash commands without a Discord login or database."""

import asyncio
import uuid
from contextlib import contextmanager, nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.orm import make_transient_to_detached

import pipeline.database
from api.cardgame import discord_commands, rewards
from api.cardgame.models import CardStats, EmpireCollection
from api.services import discord_bot
from tests.fake_sql import OrmSession


@pytest.fixture
def command(monkeypatch):
    monkeypatch.setattr(discord_bot, "_bot", None)
    bot = discord_bot._get_bot()
    user = SimpleNamespace(id=uuid.uuid4(), credits=100)
    monkeypatch.setattr(discord_commands, "_get_user_or_none", lambda _: user)
    monkeypatch.setattr(pipeline.database, "get_session", lambda: nullcontext(OrmSession([[user]])))

    def run(name, *args):
        interaction = SimpleNamespace(
            user=SimpleNamespace(id=42), response=AsyncMock(), followup=AsyncMock()
        )
        asyncio.run(bot.tree.get_command(name).callback(interaction, *args))
        return interaction.followup.send.await_args

    return run


def test_empire_list_reads_owned_rows_before_the_session_expires(command, monkeypatch):
    owned = EmpireCollection(id=uuid.uuid4(), empire_id="roman", acquired_via="expedition")
    make_transient_to_detached(owned)
    session = OrmSession([[owned]])
    session._real.add(owned)

    @contextmanager
    def get_session():
        yield session
        session._real.expire_all()
        session._real.close()

    monkeypatch.setattr(pipeline.database, "get_session", get_session)
    embed = command("empires").kwargs["embed"]
    assert "expedition" in embed.description
    assert "/set-commander" in embed.footer.text


@pytest.mark.parametrize(
    ("kind", "value", "label"),
    [("credits", "150", "150 credits"), ("pack", "uncommon", "Uncommon Pack")],
)
def test_daily_reports_the_actual_streak_bonus(command, monkeypatch, kind, value, label):
    monkeypatch.setattr(discord_commands._daily_limiter, "check", lambda _: True)
    result = {
        "credits": 100,
        "card": None,
        "daily_streak": 3,
        "streak_reward": {"type": kind, "value": value},
    }
    monkeypatch.setattr(rewards, "claim_daily", lambda *_args: result)
    assert label in command("daily").kwargs["embed"].description


def test_discord_never_presents_a_placeholder_as_a_common_card(command, monkeypatch):
    site = SimpleNamespace(
        name="Giza", id=uuid.uuid4(), country="Egypt", period_name=None, thumbnail_url=None
    )
    placeholder = CardStats(
        site_id=site.id,
        rarity_tier=0,
        category_group="unknown",
        total_power=0,
        antiquity=0,
        fortification=0,
        cultural_influence=0,
        mystery=0,
        legacy=0,
    )
    session = OrmSession([[site], [placeholder]])
    monkeypatch.setattr(pipeline.database, "get_session", lambda: nullcontext(session))
    assert "doesn't have card stats yet" in command("card", "Giza").args[0]
