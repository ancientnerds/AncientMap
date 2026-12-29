# SPDX-License-Identifier: AGPL-3.0-only
"""One bot token means one gateway session, so only one of the two API containers starts the bot.

api and api2 run the same image and both need DISCORD_BOT_TOKEN: the login reads a member's
roles with it. While both also started the bot, Discord delivered every direct message and
thread follow-up to both, and each answer was charged. docker-compose.yml decides which
container owns the bot, like THEO_WORKER_EXTERNAL does for the research worker.
"""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml

from api import boot_schema, main
from api.cardgame import achievements
from api.routes import contributions, vector_sync
from api.services import discord_bot, jwt_auth, static_export_schedule
from pipeline import database
from tests.fake_sql import RecordingSession

SERVICES = yaml.safe_load(
    (Path(__file__).resolve().parents[2] / "docker-compose.yml").read_text(encoding="utf-8")
)["services"]
API_SERVICES = [
    name for name, service in SERVICES.items() if service.get("image") == "ancientnerds-api"
]


@pytest.fixture
def starts_bot(monkeypatch):
    """Boot the API with the environment of one compose service and see whether the bot starts."""
    monkeypatch.setattr(jwt_auth, "verify_secret_key", lambda: None)
    monkeypatch.setattr(database.Base.metadata, "create_all", lambda **kw: None)
    monkeypatch.setattr(boot_schema, "run_api_boot_schema", lambda engine: None)
    monkeypatch.setattr(database, "get_session", RecordingSession)
    monkeypatch.setattr(achievements, "seed_achievements", lambda session: 0)
    monkeypatch.setattr(contributions, "load_contributions", list)
    monkeypatch.setattr(main, "_create_background_task", lambda coro: coro.close())
    monkeypatch.setattr(vector_sync, "start_nightly_scheduler", lambda: None)
    monkeypatch.setattr(static_export_schedule, "start_static_export_scheduler", lambda: None)
    monkeypatch.setattr(main, "get_redis_client", lambda: None)
    monkeypatch.setattr(discord_bot, "stop_bot", AsyncMock())
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "configured")

    async def boot(environment: dict) -> bool:
        start = MagicMock()
        monkeypatch.setattr(discord_bot, "start_bot", start)
        for name in ("THEO_WORKER_EXTERNAL", "DISCORD_BOT_EXTERNAL"):
            monkeypatch.delenv(name, raising=False)
            if name in environment:
                monkeypatch.setenv(name, str(environment[name]))
        async with main.lifespan(main.app):
            pass
        return start.called

    return boot


async def test_exactly_one_api_container_starts_the_bot(starts_bot):
    assert API_SERVICES == ["api", "api2"]
    started = [name for name in API_SERVICES if await starts_bot(SERVICES[name]["environment"])]
    assert started == ["api"]


async def test_a_single_api_process_starts_the_bot(starts_bot):
    assert await starts_bot({"THEO_WORKER_EXTERNAL": "1"})


def test_the_second_container_differs_only_in_name_port_and_bot():
    """`environment` of a merged service replaces the whole map, so nothing may get lost there."""
    api, api2 = (dict(SERVICES[name]) for name in API_SERVICES)
    first, second = api.pop("environment"), api2.pop("environment")
    assert second.pop("DISCORD_BOT_EXTERNAL", None) == "1"
    assert second == first
    assert (api.pop("container_name"), api2.pop("container_name")) == (
        "ancient_nerds_api",
        "ancient_nerds_api2",
    )
    assert api.pop("ports") != api2.pop("ports")
    assert api2 == api
