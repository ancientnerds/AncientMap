# SPDX-License-Identifier: AGPL-3.0-only
"""An outage may use the memory cache. Healthy Redis is authoritative again."""

from types import SimpleNamespace

import pytest

from api import cache


@pytest.mark.parametrize("binary", [False, True])
def test_a_shared_cache_miss_does_not_resurrect_stale_data_after_recovery(monkeypatch, binary):
    monkeypatch.setattr(cache, "_memory_cache", {})
    get_client = "get_redis_bytes_client" if binary else "get_redis_client"
    put = cache.cache_set_bytes if binary else cache.cache_set
    get = cache.cache_get_bytes if binary else cache.cache_get
    old = b"old" if binary else {"data": "old"}
    monkeypatch.setattr(cache, get_client, lambda: None)
    put("site", old, ttl=60)
    assert get("site") == old
    monkeypatch.setattr(cache, get_client, lambda: SimpleNamespace(get=lambda key: None))
    assert get("site") is None


def test_memory_cache_limit_includes_the_just_written_entry(monkeypatch):
    monkeypatch.setattr(cache, "_memory_cache", {})
    monkeypatch.setattr(cache, "get_redis_client", lambda: None)
    for i in range(cache._MEMORY_CACHE_MAX_ENTRIES + 1):
        cache.cache_set(str(i), i, ttl=60)
    assert len(cache._memory_cache) == cache._MEMORY_CACHE_MAX_ENTRIES


def test_a_failed_json_write_cannot_claim_a_cache_hit_on_a_healthy_server(monkeypatch):
    monkeypatch.setattr(cache, "_memory_cache", {})
    server = SimpleNamespace(setex=lambda *args: pytest.fail("invalid data must not be sent"))
    monkeypatch.setattr(cache, "get_redis_client", lambda: server)
    assert cache.cache_set("site", object()) is False
    assert "site" not in cache._memory_cache
