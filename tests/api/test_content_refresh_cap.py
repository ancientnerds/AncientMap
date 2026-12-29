# SPDX-License-Identifier: AGPL-3.0-only
"""The refresh limiter keeps its memory cap even when every stored address still waits."""

from types import SimpleNamespace

import pytest

from api.routes import content
from api.services import rate_limiter

NOW = 1_000_000.0


@pytest.fixture
def refresh(monkeypatch):
    clock = {"now": NOW}
    monkeypatch.setattr(content, "_MAX_REFRESH_ENTRIES", 3)
    monkeypatch.setattr(content, "_refresh_timestamps", {})
    monkeypatch.setattr(content, "time", SimpleNamespace(time=lambda: clock["now"]))
    monkeypatch.setattr(rate_limiter, "get_client_ip", lambda req: req)

    async def call(ip, at):
        clock["now"] = NOW + at
        return (await content.verify_refresh(req=ip, _user=None)).verified

    return call


async def test_active_addresses_cannot_exceed_the_cap(refresh):
    for second, ip in enumerate("abcd"):
        assert await refresh(ip, second) is True
        assert len(content._refresh_timestamps) <= 3
    # Only the address whose wait ended first made room.
    assert set(content._refresh_timestamps) == {"b", "c", "d"}
    assert await refresh("d", 5) is False


async def test_a_renewed_address_is_not_the_oldest(refresh):
    for second, ip in enumerate("abc"):
        assert await refresh(ip, second) is True
    assert await refresh("a", 300) is True
    assert await refresh("d", 301) is True
    assert set(content._refresh_timestamps) == {"c", "a", "d"}
    assert await refresh("a", 302) is False
