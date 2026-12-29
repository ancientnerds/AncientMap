# SPDX-License-Identifier: AGPL-3.0-only
"""Share images from the database, HTTP and the on-disk cache, without a network."""

from functools import partial

import httpx
import pytest

from api.routes import og
from pipeline.utils.slugs import BASE_URL

SITE_ID = "12345678-0000-4000-8000-000000000000"


@pytest.fixture
def thumbnail(monkeypatch, tmp_path):
    requests = []
    monkeypatch.setattr(og, "OG_CACHE_DIR", tmp_path)

    def serve(url, response):
        def handler(request):
            requests.append(str(request.url))
            return response

        monkeypatch.setattr(og, "_thumbnail_url", lambda *_: url)
        client = partial(httpx.AsyncClient, transport=httpx.MockTransport(handler))
        monkeypatch.setattr(og.httpx, "AsyncClient", client)
        return requests

    return serve


async def test_local_hero_is_fetched_at_its_public_url_and_cached(thumbnail):
    path = "/data/images/wiki/12345678/hero.webp?v=321"
    requests = thumbnail(
        path, httpx.Response(200, headers={"content-type": "image/webp"}, content=b"hero")
    )
    first = await og.get_og_image(SITE_ID, db=None)
    cached = await og.get_og_image(SITE_ID, db=None)
    assert requests == [f"{BASE_URL}{path}"]
    assert first.body == cached.body == b"hero"
    assert first.media_type == cached.media_type == "image/webp"


@pytest.mark.parametrize("headers", [{}, {"content-type": "text/html"}])
async def test_a_non_image_reply_does_not_become_a_jpeg(thumbnail, headers):
    url = "https://example.org/thumbnail"
    thumbnail(url, httpx.Response(200, headers=headers, content=b"not an image"))
    assert await og._fetch_thumbnail(url) is None


async def test_an_empty_image_is_not_a_thumbnail(thumbnail):
    url = "https://example.org/thumbnail"
    thumbnail(url, httpx.Response(200, headers={"content-type": "image/jpeg"}))
    assert await og._fetch_thumbnail(url) is None


async def test_refresh_replaces_the_old_format_in_the_cache(thumbnail):
    thumbnail(
        "https://example.org/hero.webp",
        httpx.Response(200, headers={"content-type": "image/webp"}, content=b"new"),
    )
    og._save_cached_image(SITE_ID, b"old", "image/jpeg")
    fresh = await og.get_og_image(SITE_ID, refresh=True, db=None)
    cached = await og.get_og_image(SITE_ID, db=None)
    assert cached.body == fresh.body == b"new"
    assert cached.media_type == fresh.media_type == "image/webp"


async def test_an_uncached_image_format_never_changes_type_on_a_repeat_visit(thumbnail):
    thumbnail(
        "https://example.org/hero.gif",
        httpx.Response(200, headers={"content-type": "image/gif"}, content=b"gif"),
    )
    first = await og.get_og_image(SITE_ID, db=None)
    again = await og.get_og_image(SITE_ID, db=None)
    assert again.media_type == first.media_type == "image/gif"
