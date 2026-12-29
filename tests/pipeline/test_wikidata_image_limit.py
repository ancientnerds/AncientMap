# SPDX-License-Identifier: AGPL-3.0-only
"""--limit counts the sites that get an image. It does not cut what they are compared with."""

import pytest
from sqlalchemy.sql.dml import Update

from pipeline.site_images import wikimedia_fallback as images
from tests.fake_sql import RecordingSession


class Sites(RecordingSession):
    """Sites without an image, in the order of the query. A stored thumbnail takes one out."""

    def __init__(self, sites):
        super().__init__()
        self.sites = sites
        self.thumbnails = {}

    def execute(self, stmt, params=None):
        if isinstance(stmt, Update):
            values = stmt.compile().params
            self.thumbnails[values["id_1"]] = values["thumbnail_url"]
        elif params and "limit" in params:
            left = [site for site in self.sites if site[0] not in self.thumbnails]
            self.answers = {"thumbnail_url IS NULL": left[: params["limit"]]}
        return super().execute(stmt, params)


@pytest.fixture
def session(monkeypatch):
    """The names of the sites sort the other way round than the catalogue. The first has no item."""
    places = [("a", 10.0), ("b", 20.0), ("c", 30.0), ("d", 40.0)]
    session = Sites([(name, name, lat, 10.0) for name, lat in places])
    catalogue = [
        images.WikidataResult(f"Q{lat}", name, lat, 10.0, name, f"https://example.org/{name}")
        for name, lat in reversed(places[1:])
    ]
    monkeypatch.setattr(images, "get_session", lambda: session)
    monkeypatch.setattr(images, "get_image_stats", lambda _session: {})
    monkeypatch.setattr(images, "print_stats", lambda _stats: None)
    monkeypatch.setattr(
        images, "fetch_wikidata_images", lambda _failures, limit: iter(catalogue[:limit])
    )
    return session


@pytest.mark.parametrize(
    ("limit", "stored"),
    [(1, ["b"]), (2, ["b", "c"]), (50, ["b", "c", "d"]), (None, ["b", "c", "d"])],
)
def test_a_limited_run_fills_that_many_sites(session, limit, stored):
    images.run_wikimedia_fallback(limit=limit, wikidata_only=True)
    assert list(session.thumbnails) == stored


def test_a_repeated_run_goes_on_with_the_next_sites(session):
    for _ in range(3):
        images.run_wikimedia_fallback(limit=1, wikidata_only=True)
    assert list(session.thumbnails) == ["b", "c", "d"]
