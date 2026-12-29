# SPDX-License-Identifier: AGPL-3.0-only
"""The in-memory limiter counts every request when FastAPI's worker threads share it.

Synchronous endpoints run in a thread pool and use one limiter per module. The stores
below pause at the point where a second thread used to interfere, so the result does not
depend on the scheduler. With the update serialized, the second thread cannot arrive and
the pause runs into its timeout.
"""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from api.services import rate_limiter
from api.services.rate_limiter import RateLimiter

PAUSE = 0.3


@pytest.fixture(autouse=True)
def _redis_is_down(monkeypatch):
    monkeypatch.setattr(rate_limiter, "_get_redis", lambda: None)


class _BothRead(dict):
    """Lets two threads read the same timestamps before either writes them back."""

    def __init__(self):
        super().__init__()
        self._barrier = threading.Barrier(2)

    def get(self, key, default=None):
        value = super().get(key, default)
        try:
            self._barrier.wait(PAUSE)
        except threading.BrokenBarrierError:
            pass  # the other thread is kept out until this one has written
        return value


class _PausedIteration(dict):
    """Stops the cleanup after its first entry until another request was stored."""

    def __init__(self, entries):
        super().__init__(entries)
        self.iterating = threading.Event()
        self.other_request_done = threading.Event()

    def items(self):
        first = not self.iterating.is_set()
        for entry in super().items():
            yield entry
            if first:
                first = False
                self.iterating.set()
                self.other_request_done.wait(PAUSE)


def test_two_simultaneous_requests_cannot_share_one_slot():
    limiter = RateLimiter(max_requests=1, window_seconds=60)
    limiter._store = _BothRead()

    with ThreadPoolExecutor(2) as pool:
        allowed = list(pool.map(limiter.check, ["203.0.113.7"] * 2))

    assert sorted(allowed) == [False, True]


def test_cleanup_survives_a_request_from_a_new_address():
    limiter = RateLimiter(max_requests=5, window_seconds=60)
    store = _PausedIteration({"203.0.113.1": [], "203.0.113.2": []})
    limiter._store = store

    def second_request():
        assert store.iterating.wait(5)
        allowed = limiter.check("203.0.113.9")
        store.other_request_done.set()
        return allowed

    with ThreadPoolExecutor(2) as pool:
        other = pool.submit(second_request)
        first = pool.submit(limiter.check, "203.0.113.8")
        assert first.result(10) is True
        assert other.result(10) is True

    # The expired addresses are gone and both live ones are counted.
    assert {ip: len(times) for ip, times in store.items()} == {
        "203.0.113.8": 1,
        "203.0.113.9": 1,
    }
