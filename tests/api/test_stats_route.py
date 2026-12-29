# SPDX-License-Identifier: AGPL-3.0-only
"""GET /api/stats counts in a worker thread. A failed count stays an error."""

import threading

import httpx
import pytest
from sqlalchemy.exc import OperationalError

from api import main


@pytest.fixture
def client():
    transport = httpx.ASGITransport(app=main.app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


async def test_the_counts_do_not_block_the_event_loop(client, monkeypatch):
    threads = []

    def counts():
        threads.append(threading.get_ident())
        return {"total_sites": 3}

    monkeypatch.setattr(main, "get_site_stats", counts)
    async with client:
        response = await client.get("/api/stats")
    assert response.json() == {"total_sites": 3}
    assert len(threads) == 1
    assert threads[0] != threading.get_ident()


async def test_a_failed_count_is_an_error_without_details(client, monkeypatch):
    def counts():
        raise OperationalError("SELECT", {}, Exception("private host"))

    monkeypatch.setattr(main, "get_site_stats", counts)
    async with client:
        response = await client.get("/api/stats")
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
