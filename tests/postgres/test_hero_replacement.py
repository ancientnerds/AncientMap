# SPDX-License-Identifier: AGPL-3.0-only
"""A replaced external hero can be chosen again. An image a founder removed cannot.

Both rows are hidden with is_excluded: a replaced hero has no file of its own left, because
hero.webp holds the new picture, and a removed image must never come back by itself.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from api.routes import wiki_images
from tests.postgres.test_site_uploads import _seed, _upload
from tests.postgres.test_site_uploads import client as client
from tests.postgres.test_site_uploads import site_db as site_db
from tests.postgres.test_site_uploads import upload_db as upload_db

pytestmark = pytest.mark.integration

A = "https://example.invalid/a.jpg"
B = "https://example.invalid/b.jpg"


@pytest.fixture
def heroes(upload_db, monkeypatch, tmp_path):
    """The real endpoints on one site. A download answers with its own URL as the image."""
    real_client = httpx.AsyncClient

    def answer(request):
        return httpx.Response(200, content=str(request.url).encode())

    monkeypatch.setattr(
        wiki_images.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(answer), **kwargs),
    )
    monkeypatch.setattr(wiki_images, "IMAGE_DIR", tmp_path / "wiki")
    monkeypatch.setattr(wiki_images, "render_hero_webp", lambda data: (data, 1, 1))
    return Heroes(upload_db, _seed(upload_db), tmp_path / "wiki")


class Heroes:
    def __init__(self, db, sid, folder):
        self.db, self.sid = db, sid
        self.file = folder / sid[:8] / "hero.webp"

    def choose(self, url):
        body = wiki_images.SetHeroRequest(image_url=url, attribution_url="")
        asyncio.run(wiki_images.set_hero(self.sid, body, db=self.db, _user=None))

    def remove(self, url, db=None):
        body = wiki_images.RemoveImageRequest(image_url=url)
        asyncio.run(wiki_images.remove_image(self.sid, body, db=db or self.db, _user=None))

    def refuse(self, url):
        with pytest.raises(HTTPException) as error:
            self.choose(url)
        assert error.value.status_code == 409

    def shown(self):
        """The hero of the gallery and of the audit page, and the images nobody may see."""
        with Session(self.db.get_bind()) as reader:
            gallery = asyncio.run(wiki_images.get_wiki_images(self.sid, db=reader))
            status = asyncio.run(wiki_images.get_hero_status(db=reader))
        [hero] = [image["originalUrl"] for image in gallery["images"] if image["isHero"]]
        assert status[self.sid]["original_url"] == hero
        return hero, gallery["excluded"]


def test_an_earlier_external_hero_can_be_chosen_again(heroes):
    for url in (A, B, A):
        heroes.choose(url)
    assert heroes.file.read_bytes() == A.encode()
    assert heroes.shown() == (A, [B])


def test_an_upload_can_name_an_earlier_external_hero(client, heroes):
    heroes.choose(A)
    heroes.choose(B)
    response = _upload(client, {"existing_id": heroes.sid, "hero_url": A})
    assert response.status_code == 200, response.text
    assert heroes.shown() == (A, [])


@pytest.mark.parametrize("removed_as", ["current hero", "replaced hero"])
def test_a_removal_outlives_the_replacement_of_the_hero(client, heroes, removed_as):
    heroes.choose(A)
    if removed_as == "current hero":
        heroes.remove(A)
        heroes.choose(B)
    else:
        heroes.choose(B)
        heroes.remove(A)
    heroes.refuse(A)
    assert _upload(client, {"existing_id": heroes.sid, "hero_url": A}).status_code == 409
    assert heroes.file.read_bytes() == B.encode()
    assert heroes.shown() == (B, [A])


def test_a_removal_during_the_download_of_an_earlier_hero_wins(heroes, monkeypatch):
    heroes.choose(A)
    heroes.choose(B)

    def remove_while_rendering(data):
        with Session(heroes.db.get_bind()) as other, ThreadPoolExecutor() as pool:
            pool.submit(heroes.remove, A, other).result()
        return data, 1, 1

    monkeypatch.setattr(wiki_images, "render_hero_webp", remove_while_rendering)
    heroes.refuse(A)
    assert heroes.file.read_bytes() == B.encode()
    assert heroes.shown() == (B, [A])


def test_a_hidden_hero_of_the_old_endpoint_can_be_set_again(heroes):
    # Until 2026-12 the order A, B, A stored a row that was the hero and hidden at once.
    heroes.choose(A)
    heroes.db.execute(text("UPDATE wiki_images SET is_excluded = true"))
    heroes.db.commit()
    heroes.choose(A)
    assert heroes.shown() == (A, [])
