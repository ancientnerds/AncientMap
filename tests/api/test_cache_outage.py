# SPDX-License-Identifier: AGPL-3.0-only
"""The memory cache carries one Redis outage. It never hands a value to the next one."""

import pytest
import redis

from api import cache

TTL = 1800


class Server:
    """One Redis behind both clients. While it is down every command fails."""

    def __init__(self):
        self.up = True
        self.store = {}

    def _require_up(self):
        if not self.up:
            raise redis.ConnectionError("server down")

    def ping(self):
        self._require_up()

    def get(self, key):
        self._require_up()
        return self.store.get(key)

    def setex(self, key, ttl, value):
        self._require_up()
        self.store[key] = value


@pytest.fixture
def server(monkeypatch):
    server = Server()
    monkeypatch.setattr(redis, "from_url", lambda url, decode_responses: server)
    monkeypatch.setattr(cache, "_REDIS_RETRY_COOLDOWN", 0.0)
    monkeypatch.setattr(cache, "_redis_client", None)
    monkeypatch.setattr(cache, "_redis_bytes_client", None)
    monkeypatch.setattr(cache, "_redis_failed_at", None)
    monkeypatch.setattr(cache, "_redis_state", "init")
    monkeypatch.setattr(cache, "_memory_cache", {})
    return server


FORMATS = {
    "json": (cache.cache_get, cache.cache_set, {"site": "old"}, {"site": "new"}),
    "bytes": (cache.cache_get_bytes, cache.cache_set_bytes, b"old", b"new"),
}


@pytest.mark.parametrize("kind", FORMATS)
def test_a_second_outage_does_not_serve_the_value_of_the_first(server, kind):
    get, put, old, new = FORMATS[kind]
    server.up = False
    put("site", old, ttl=TTL)
    assert get("site") == old  # the outage is bridged
    server.up = True
    put("site", new, ttl=TTL)
    assert get("site") == new
    server.up = False
    assert get("site") is None


def test_an_outage_first_noticed_while_connecting_does_not_serve_the_earlier_value(server):
    server.up = False
    cache.cache_set_bytes("page", b"old", ttl=TTL)
    server.up = True
    assert cache.cache_get("site") is None  # only the text client has reconnected
    server.up = False
    assert cache.cache_get_bytes("page") is None


def test_one_outage_keeps_what_it_stored_when_the_other_client_fails_too(server):
    assert cache.cache_get("site") is None  # connected
    server.up = False
    cache.cache_set("site", {"site": "now"}, ttl=TTL)
    cache.cache_set_bytes("page", b"now", ttl=TTL)
    assert cache.cache_get("site") == {"site": "now"}
    assert cache.cache_get_bytes("page") == b"now"
