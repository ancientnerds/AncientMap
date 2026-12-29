# SPDX-License-Identifier: AGPL-3.0-only
"""HTTP ownership and request pacing must stay local to each connector and protocol."""

import asyncio
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from pipeline.connectors import BaseConnector
from pipeline.connectors.protocols import (
    ArcGISProtocol,
    CTSProtocol,
    IIIFProtocol,
    MediaWikiProtocol,
    OAIPMHProtocol,
    RestProtocol,
    SparqlProtocol,
)


class FixtureConnector(BaseConnector):
    connector_id = "fixture"

    async def search(self, **kwargs):
        raise AssertionError("Unexpected search")

    async def get_item(self, item_id):
        raise AssertionError("Unexpected lookup")


_ENDPOINT = "https://example.invalid"
_CASES = [
    (FixtureConnector, (), 30, 1),
    (ArcGISProtocol, (_ENDPOINT,), 60, 2),
    (CTSProtocol, (_ENDPOINT,), 30, 2),
    (IIIFProtocol, (), 30, 5),
    (MediaWikiProtocol, (), 30, 5),
    (OAIPMHProtocol, (_ENDPOINT,), 60, 0.33),
    (RestProtocol, (_ENDPOINT,), 30, 1),
    (SparqlProtocol, (_ENDPOINT,), 60, 0.5),
]


def _client_name(cls):
    return "http_client" if issubclass(cls, BaseConnector) else "client"


@pytest.fixture(params=_CASES, ids=lambda case: case[0].__name__)
def factory(request):
    cls, args, timeout, rate = request.param
    return partial(cls, *args), _client_name(cls), timeout, rate


async def test_owned_client_is_lazy_reusable_and_closed_on_error(factory, monkeypatch):
    create, name, timeout, _ = factory
    clients = [SimpleNamespace(aclose=AsyncMock()) for _ in range(2)]
    constructor = Mock(side_effect=clients)
    monkeypatch.setattr(httpx, "AsyncClient", constructor)
    owner = create()
    constructor.assert_not_called()
    assert getattr(owner, name) is clients[0]
    with pytest.raises(ValueError, match="user error"):
        async with owner as entered:
            assert entered is owner
            assert getattr(entered, name) is clients[0]
            constructor.assert_called_once_with(timeout=timeout, follow_redirects=True)
            raise ValueError("user error")
    clients[0].aclose.assert_awaited_once()
    owner.timeout = 17
    async with owner:
        assert constructor.call_count == 2
        constructor.assert_called_with(timeout=17, follow_redirects=True)
        assert getattr(owner, name) is clients[1]
    clients[1].aclose.assert_awaited_once()


async def test_borrowed_client_is_never_replaced_or_closed(factory, monkeypatch):
    create, name, _, _ = factory
    borrowed = SimpleNamespace(aclose=AsyncMock())
    constructor = Mock(side_effect=AssertionError("Borrowed client must be reused"))
    monkeypatch.setattr(httpx, "AsyncClient", constructor)
    owner = create(http_client=borrowed)
    async with owner:
        assert getattr(owner, name) is borrowed
    assert getattr(owner, name) is borrowed
    borrowed.aclose.assert_not_awaited()


async def test_mediawiki_nested_contexts_keep_the_client_until_last_exit(monkeypatch):
    client = SimpleNamespace(aclose=AsyncMock())
    constructor = Mock(return_value=client)
    monkeypatch.setattr(httpx, "AsyncClient", constructor)
    owner = MediaWikiProtocol()
    async with owner:
        async with owner:
            assert owner.client is client
        client.aclose.assert_not_awaited()
    client.aclose.assert_awaited_once()
    constructor.assert_called_once()


async def test_pacing_uses_the_actual_wakeup_and_separate_instance_clocks(factory, monkeypatch):
    create, _, _, rate = factory
    owner = create()
    other = create()
    assert owner._request_lock is not other._request_lock
    now = 0.0
    waits = []

    async def sleep(seconds):
        nonlocal now
        assert owner._request_lock.locked()
        waits.append(seconds)
        now += seconds + 0.1

    loop = SimpleNamespace(time=lambda: now)
    monkeypatch.setattr(asyncio, "get_event_loop", lambda: loop)
    monkeypatch.setattr(asyncio, "sleep", sleep)
    await owner._rate_limit()
    now = 0.25 / rate
    await other._rate_limit()
    await owner._rate_limit()
    await owner._rate_limit()
    now += 2 / rate
    await owner._rate_limit()
    for disabled in (0, -1):
        owner.rate_limit = disabled
        await owner._rate_limit()
    assert waits == pytest.approx([0.75 / rate, 1 / rate])


def test_common_http_rules_have_one_implementation():
    classes = [case[0] for case in _CASES]
    assert len({cls._rate_limit for cls in classes}) == 1
    assert len({getattr(cls, _client_name(cls)).fget for cls in classes}) == 1
    ordinary = [cls for cls in classes if cls is not MediaWikiProtocol]
    assert len({cls.__aenter__ for cls in ordinary}) == 1
    assert len({cls.__aexit__ for cls in ordinary}) == 1
