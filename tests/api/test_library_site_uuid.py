# SPDX-License-Identifier: AGPL-3.0-only
"""Site IDs in citation JSON are strings in canonical UUID format."""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api.routes import library
from api.routes.library import library_by_site
from tests.fake_sql import OrmSession

SITE = "9c8b7a65-4321-4cba-8000-111122223333"


@pytest.mark.parametrize("site", [SITE, SITE.upper(), SITE.replace("-", "")])
def test_all_accepted_uuid_spellings_find_the_same_library_references(site):
    session = OrmSession([[(17,)], []])
    library_by_site(site, db=session)
    story_lookup, references = session.sql
    assert f'"id": "{SITE}"' in references
    assert SITE in story_lookup
    assert '"id": "17"' in references


def test_invalid_site_id_still_returns_422_before_any_lookup():
    session = OrmSession()
    with pytest.raises(HTTPException) as error:
        library_by_site("invalid", db=session)
    assert error.value.status_code == 422
    assert session.sql == []


@pytest.mark.parametrize("refs", [None, [], [{"type": "site", "id": SITE}], {}])
def test_both_library_reads_serialize_the_same_source(refs):
    source = SimpleNamespace(
        id="item",
        title="Forum",
        url="https://example.org",
        domain=None,
        snippet=None,
        reliability_tier=0,
        citation_count=0,
        source_types=None,
        parent_refs=refs,
    )
    session = OrmSession([[source], [source], [], [source]])
    app = FastAPI()
    app.include_router(library.router)
    app.dependency_overrides[library.get_db] = lambda: session
    client = TestClient(app, raise_server_exceptions=False)
    search = client.get("/search")
    by_site = client.get(f"/by-site/{SITE}")
    if isinstance(refs, dict):
        assert search.status_code == by_site.status_code == 500
        return
    assert search.status_code == by_site.status_code == 200
    assert search.json()["items"] == by_site.json()
    row = by_site.json()[0]
    assert row["source_types"] == []
    assert row["parent_refs"] == ([] if refs is None else refs)
    assert row["reliability_tier"] == row["citation_count"] == 0
