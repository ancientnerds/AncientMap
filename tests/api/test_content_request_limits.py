# SPDX-License-Identifier: AGPL-3.0-only
"""Every content route must request at least one result and retain all type filters."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes import content
from api.services import jwt_auth
from pipeline.connectors.types import (
    ConnectorStatus,
    ContentItem,
    ContentSearchResult,
    ContentType,
    QueryTestResult,
    SampleItem,
)


@pytest.mark.parametrize(
    ("path", "method", "type_key"),
    [
        ("/search?query=Rome", "search_all", "content_type"),
        ("/by-location?lat=0&lon=10", "get_by_location_all", "content_type"),
        ("/by-site?name=Rome", "get_for_site", "content_types"),
        ("/by-empire/rome?empire_name=Rome", "get_for_empire", "content_types"),
    ],
)
@pytest.mark.parametrize(("limit", "per_source"), [(1, 1), (50, 10)])
def test_search_limits_and_type_filters(monkeypatch, path, method, type_key, limit, per_source):
    results = [
        ContentItem(str(i), "museum", ContentType.PHOTO, "Rome", "https://example.org")
        for i in range(2)
    ]
    lookup = AsyncMock(return_value=ContentSearchResult(items=results, total_count=len(results)))
    monkeypatch.setattr(content.ConnectorRegistry, method, lookup)
    app = FastAPI()
    app.include_router(content.router)
    response = TestClient(app).get(f"{path}&limit={limit}&content_types=photo&content_types=map")
    assert response.status_code == 200
    assert len(response.json()["items"]) == min(limit, len(results))
    args = lookup.await_args.kwargs
    assert args["limit_per_source"] == per_source
    assert args[type_key] == [ContentType.PHOTO, ContentType.MAP]


def test_more_selected_sources_than_requested_items(monkeypatch):
    lookup = AsyncMock(return_value=ContentSearchResult())
    monkeypatch.setattr(content.ConnectorRegistry, "search_all", lookup)
    app = FastAPI()
    app.include_router(content.router)
    client = TestClient(app)
    query = "/search?query=coin&sources=a&sources=b&sources=c&limit=2"
    assert client.get(query + "&content_types=invalid").status_code == 400
    lookup.assert_not_awaited()
    assert client.get(query + "&content_types=coin").status_code == 200
    assert lookup.await_args.kwargs["content_type"] == ContentType.COIN
    assert lookup.await_args.kwargs["limit_per_source"] == 1


@pytest.mark.parametrize("empty", [False, True])
def test_single_and_full_checks_preserve_the_registry_test_results(monkeypatch, empty):
    result = QueryTestResult("q", "Dig", 1, [SampleItem("i", "Vase", "https://example.org")])
    failed = QueryTestResult("err", "Empty", 0, error="No reply")
    tests = {} if empty else {"q": result, "err": failed}
    status = ConnectorStatus("museum", "Museum", "museums", "ok", test_results=tests)
    monkeypatch.setattr(
        content.ConnectorRegistry, "run_connector_tests", AsyncMock(return_value=tests)
    )
    monkeypatch.setattr(content.ConnectorRegistry, "get_cached_status", lambda: [status])
    monkeypatch.setattr(
        jwt_auth, "get_current_user", lambda req: SimpleNamespace(roles=[jwt_auth.FOUNDER_ROLE_ID])
    )
    app = FastAPI()
    app.include_router(content.router)
    client = TestClient(app)
    single = client.get("/connectors/status?run_tests_for=museum").json()
    cached = client.get("/connectors/status").json()["connectors"][0]
    expected = {key: value.to_dict() for key, value in tests.items()}
    assert single["test_results"] == expected
    assert cached["test_results"] == (None if empty else expected)
