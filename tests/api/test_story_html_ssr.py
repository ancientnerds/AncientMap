# SPDX-License-Identifier: AGPL-3.0-only
"""Die Story-Routen übergeben Payload-Dicts an den SSR-Splice (react-ssr Task 14).

DB-los: die Routen werden direkt mit einer Fake-ORM-Session aufgerufen; der
Sidecar (render_page) und die gebaute Shell (render_app_shell) sind gemockt.
Geprüft wird der Payload-Vertrag Richtung React — die Feldnamen hier sind
der Vertrag, den anRoute.ts (StoryRoute/StoryArchiveRoute) deklariert: rohe
snake_case-Zeilenfelder. Quellen-Filter, &t=-Deeplink, Blurbs und
Datumsformat leben in src/seo/ bzw. StoryPage/StoryArchivePage.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from api.routes.articles_html import (
    _like_escape,
    _story_row,
    news_archive_page,
    story_page,
    story_page_query,
)
from pipeline.utils.slugs import story_slug


def test_related_ranking_allows_missing_category_but_rejects_unscored_input():
    import pytest

    fields = (1, "A story", None, None, None, None, None)
    assert _story_row(*fields, 3, datetime(2026, 1, 1), None).news_category == ""
    with pytest.raises(ValueError, match="significance"):
        _story_row(*fields, None, datetime(2026, 1, 1), None)


def _orm_db(*, first=None, rows=None, count=0) -> MagicMock:
    """Eine MagicMock-Query, deren Kettenglieder auf sich selbst zeigen.

    Deckt beide Query-Formen der Routen ab: .first() für die Story selbst,
    .all() für Related/Listing, .count() für die Pagination.
    """
    q = MagicMock()
    for name in (
        "join",
        "outerjoin",
        "filter",
        "options",
        "order_by",
        "offset",
        "limit",
        "with_entities",
    ):
        getattr(q, name).return_value = q
    q.first.return_value = first
    q.all.return_value = rows or []
    q.count.return_value = count
    db = MagicMock()
    db.query.return_value = q
    return db


def _patched():
    return (
        patch("api.seo_shell.render_page", return_value=("<title>x</title>", "<p>y</p>")),
        patch("api.seo_shell.render_app_shell", return_value="<html>ok</html>"),
    )


def _item(**overrides) -> SimpleNamespace:
    video = SimpleNamespace(
        id="abc123",
        title="Sun Chariot's Lost Twin?",
        published_at=datetime(2026, 3, 14, 9, 30),
        channel=SimpleNamespace(name="Ancient Architects"),
    )
    site = SimpleNamespace(
        id="1b2c3d4e-0000-4000-8000-000000000000",
        name="Trundholm Mose",
        country="Denmark",
        source_id="ancient_nerds",
        # Seit 2026-08-21 im Payload: die Story-Seite rendert damit dieselben
        # Badges wie die Karten (SiteBadges/CountryFlag).
        site_type="Burial mound",
        period_name="Bronze Age",
        period_start=-1400,
        # E4 (migration 0020): NULL = never assessed, shown.
        scope_status=None,
    )
    row = {
        "id": 4711,
        "headline": "Sun Chariot fragment found",
        "summary": "A second fragment.",
        "facts": ["Second fragment found"],
        "post_text": "Archaeologists re-examined spoil heaps.",
        "site_name_extracted": None,
        "screenshot_url": "/data/news/screenshots/4711.jpg",
        "news_category": "Excavation",
        "web_sources": [
            {
                "url": "https://en.natmus.dk/sun-chariot/",
                "title": "The Sun Chariot",
                "snippet": "The Sun Chariot was found in 1902 in the Trundholm bog.",
            },
            {
                "url": "javascript:alert(1)",
                "title": "evil",
                "snippet": "Linked in video description",
            },
        ],
        "timestamp_seconds": 754,
        "speculative_tag": None,
        "tags": None,
        "significance": 8,
        "created_at": datetime(2026, 3, 15, 8, 0),
        "video": video,
        "site": site,
        "site_id": site.id,
    }
    row.update(overrides)
    return SimpleNamespace(**row)


def _candidate(item: SimpleNamespace) -> tuple:
    """A row of the related-stories column query (_related_stories)."""
    site = item.site
    return (
        item.id,
        item.headline,
        item.tags,
        item.site_id,
        item.site_name_extracted,
        site.name if site else None,
        site.country if site else None,
        item.significance,
        item.created_at,
        item.news_category,
    )


def test_story_with_paired_site_links_the_verified_comparison():
    item = _item()
    item.site.id = "21b2278e-c3f2-4723-ae40-fa8a6161e3fb"
    db = _orm_db(first=item)
    other = "4c6ce4c1-8c8c-4982-a0fc-8df781a35ef6"
    db.execute.return_value.fetchone.return_value = SimpleNamespace(
        id=other,
        country="England",
        name="Avebury",
        site_type="Henge",
        source_url="https://example.org/avebury",
        lat=51.0,
        lon=-1.0,
        period_name="< 4500 BC",
    )
    render, shell = _patched()
    with render as call, shell:
        asyncio.run(story_page("sun-chariot-fragment-found-4711", db=db))
    payload = call.call_args[0][0]
    assert payload["site_comparison"]["id"] == other
    assert payload["site_comparison"]["question"]


def test_story_hands_the_full_raw_payload():
    item = _item()
    related = [_candidate(_item(id=4600, headline="Trundholm bog survey planned"))]
    render, shell = _patched()
    with render as render_mock, shell as shell_mock:
        resp = asyncio.run(
            story_page("sun-chariot-fragment-found-4711", db=_orm_db(first=item, rows=related))
        )

    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "public, max-age=3600"
    assert shell_mock.call_args[0][0] == "story.html"
    route = render_mock.call_args[0][0]
    assert route["type"] == "story"
    assert route["id"] == 4711
    assert route["headline"] == "Sun Chariot fragment found"
    assert route["summary"] == "A second fragment."
    assert route["facts"] == ["Second fragment found"]
    assert route["post_text"] == "Archaeologists re-examined spoil heaps."
    # Der http(s)-Filter ist eine Anzeigeentscheidung und lebt in StoryPage; der
    # javascript:-Eintrag darf dort nie ein href werden (render.test.tsx beweist das).
    # Title and link only (owner decisions D141/O22, 2026-11-10): the search-result
    # excerpt of an entry does not reach the served document.
    assert route["web_sources"] == [
        {"url": "https://en.natmus.dk/sun-chariot/", "title": "The Sun Chariot"},
        {"url": "javascript:alert(1)", "title": "evil"},
    ]
    assert "found in 1902" not in str(route)
    assert route["timestamp_seconds"] == 754
    assert route["screenshot_url"] == "/data/news/screenshots/4711.jpg"
    # Video-Datum gewinnt vor created_at; roher ISO-String, Format in TS.
    assert route["published_at"] == "2026-03-14T09:30:00"
    # The row's own creation time beside it: storyMeta() keys the Google-only noindex of
    # stage A on it (a story created on or after 2026-11-11), never on the video's date.
    assert route["created_at"] == "2026-03-15T08:00:00"
    assert route["youtube_url"] == "https://www.youtube.com/watch?v=abc123"
    assert route["video_title"] == "Sun Chariot's Lost Twin?"
    assert route["channel_name"] == "Ancient Architects"
    assert route["site_name"] == "Trundholm Mose"
    assert route["site_id"] == "1b2c3d4e-0000-4000-8000-000000000000"
    assert route["site_country"] == "Denmark"
    assert route["site_curated"] is True
    # Badge-Felder: dieselben drei, die der Feed den Karten gibt, plus der
    # Score für den Signifikanz-Stempel.
    assert route["site_type"] == "Burial mound"
    assert route["site_period_name"] == "Bronze Age"
    assert route["site_period_start"] == -1400
    assert route["significance"] == 8
    assert route["related"] == [
        {
            "slug": "trundholm-bog-survey-planned-4600",
            "headline": "Trundholm bog survey planned",
            "kind": "site",
        }
    ]


def test_story_without_site_gets_related_stories_by_topic():
    """The elongated-skull cluster (7364, 6770, 5839) has no site and sits in
    "general": until 2026-10-20 its block listed the newest "general" stories.
    The candidate query includes the story itself; the ranking skips it."""
    base = {"site": None, "site_id": None, "news_category": "general"}
    item = _item(id=7364, headline="Elongated skulls of Pacific Northwest covered up", **base)
    cluster = [
        _item(id=5839, headline="Chinook elongated skulls documented by Lewis and Clark", **base),
        _item(id=6770, headline="Coffin Rock: 3,000 elongated skull burials destroyed", **base),
    ]
    unrelated = [
        _item(id=100 + i, headline=f"Temple number {i} restored", **base) for i in range(400)
    ]
    rows = [_candidate(r) for r in [item, *cluster, *unrelated]]
    render, shell = _patched()
    with render as render_mock, shell:
        asyncio.run(story_page(story_slug(item.headline, 7364), db=_orm_db(first=item, rows=rows)))

    related = render_mock.call_args[0][0]["related"]
    assert [(r["slug"].rsplit("-", 1)[1], r["kind"]) for r in related] == [
        ("6770", "topic"),
        ("5839", "topic"),
    ]


def test_story_without_researched_sources_hands_none():
    """599 news_items rows carry no web_sources (psql 2026-11-10): the payload says null, and the
    page then lists only the link of the post text, if it has one."""
    render, shell = _patched()
    with render as render_mock, shell:
        asyncio.run(
            story_page("sun-chariot-fragment-found-4711", db=_orm_db(first=_item(web_sources=None)))
        )

    assert render_mock.call_args[0][0]["web_sources"] is None


def test_new_story_hands_its_creation_time_not_the_video_date():
    """Stage A (owner decisions D141/O22): the rule is about when the story was written.
    A video of 2019 summarised on 2026-11-11 is a new story."""
    item = _item(created_at=datetime(2026, 11, 11, 0, 0, 0, 948972))
    item.video.published_at = datetime(2019, 5, 1, 12, 0)
    render, shell = _patched()
    with render as render_mock, shell:
        asyncio.run(story_page("sun-chariot-fragment-found-4711", db=_orm_db(first=item)))

    route = render_mock.call_args[0][0]
    assert route["created_at"] == "2026-11-11T00:00:00.948972"
    assert route["published_at"] == "2019-05-01T12:00:00"


def test_bulk_imported_site_is_not_marked_curated():
    """/sites/{country}/{slug} serviert nur kuratierte Sites — der Detail-Link
    entsteht in StoryPage nur mit site_curated (268-404s-Bug, 2026-08-09)."""
    item = _item()
    item.site.source_id = "wikidata"
    render, shell = _patched()
    with render as render_mock, shell:
        asyncio.run(story_page("sun-chariot-fragment-found-4711", db=_orm_db(first=item)))

    assert render_mock.call_args[0][0]["site_curated"] is False


def test_retired_site_is_not_marked_curated():
    """A retired site's page answers 410 (E4) - the story must not link it."""
    item = _item()
    item.site.scope_status = "retired"
    render, shell = _patched()
    with render as render_mock, shell:
        asyncio.run(story_page("sun-chariot-fragment-found-4711", db=_orm_db(first=item)))

    assert render_mock.call_args[0][0]["site_curated"] is False


def test_story_without_video_and_site_falls_back():
    item = _item(video=None, site=None, site_id=None, site_name_extracted="Somewhere")
    render, shell = _patched()
    with render as render_mock, shell:
        asyncio.run(story_page("sun-chariot-fragment-found-4711", db=_orm_db(first=item)))

    route = render_mock.call_args[0][0]
    assert route["published_at"] == "2026-03-15T08:00:00"  # created_at
    assert route["youtube_url"] == ""
    assert route["video_title"] == ""
    assert route["channel_name"] == ""
    assert route["site_name"] == "Somewhere"  # der rohe Extraktor-Fund
    assert route["site_id"] == ""
    assert route["site_curated"] is False


def test_unknown_story_is_a_404_without_touching_the_renderer():
    render, shell = _patched()
    with render as render_mock, shell as shell_mock:
        resp = asyncio.run(story_page("no-such-story-999", db=_orm_db(first=None)))

    assert resp.status_code == 404
    render_mock.assert_not_called()
    shell_mock.assert_not_called()


def test_malformed_slug_is_a_404():
    """Kein numerischer ID-Suffix → gar keine DB-Abfrage nach der Story."""
    render, shell = _patched()
    with render as render_mock, shell:
        resp = asyncio.run(story_page("no-id-suffix", db=_orm_db(first=None)))

    assert resp.status_code == 404
    render_mock.assert_not_called()


def test_story_archive_keeps_its_pagination():
    render, shell = _patched()
    with render as render_mock, shell as shell_mock:
        resp = asyncio.run(news_archive_page(2, db=_orm_db(rows=[_item()], count=120)))

    assert resp.status_code == 200
    # Kürzerer Cache als die Einzelstory — das Listing ändert sich täglich.
    assert resp.headers["cache-control"] == "public, max-age=1800"
    assert shell_mock.call_args[0][0] == "story.html"
    route = render_mock.call_args[0][0]
    assert route["type"] == "storyArchive"
    assert route["page"] == 2
    assert route["total_pages"] == 3  # ceil(120 / 50)
    assert route["total"] == 120
    assert route["q"] == ""  # kein Suchbegriff → leer, nie fehlend
    assert route["stories"] == [
        {
            "slug": "sun-chariot-fragment-found-4711",
            "headline": "Sun Chariot fragment found",
            "summary": "A second fragment.",
            "published_at": "2026-03-14T09:30:00",
            "news_category": "Excavation",
            "site_name": "Trundholm Mose",
            "channel_name": "Ancient Architects",
            "speculative_tag": None,
            "screenshot_url": "/data/news/screenshots/4711.jpg",
        }
    ]


def test_archive_search_carries_q_and_filters_the_listing():
    """?q= landet getrimmt/gekappt im Payload; die Query bekommt den
    zusätzlichen ILIKE-Filter (headline OR summary) VOR count()."""
    db = _orm_db(rows=[_item()], count=1)
    render, shell = _patched()
    with render as render_mock, shell:
        resp = asyncio.run(news_archive_page(1, q="  chariot  ", db=db))

    assert resp.status_code == 200
    route = render_mock.call_args[0][0]
    assert route["q"] == "chariot"
    assert route["total"] == 1
    assert route["total_pages"] == 1


def test_archive_search_with_no_hits_renders_page_one_not_a_404():
    """0 Treffer → total_pages=1 → Seite 1 rendert die leere Liste samt
    Suchfeld, statt in den Out-of-range-404 zu laufen."""
    render, shell = _patched()
    with render as render_mock, shell:
        resp = asyncio.run(news_archive_page(1, q="xenoglyph", db=_orm_db(rows=[], count=0)))

    assert resp.status_code == 200
    route = render_mock.call_args[0][0]
    assert route["stories"] == []
    assert route["q"] == "xenoglyph"


def test_like_escape_neutralises_wildcards():
    assert _like_escape("100%_done\\") == "100\\%\\_done\\\\"


def test_out_of_range_page_is_a_404_without_touching_the_renderer():
    render, shell = _patched()
    with render as render_mock, shell as shell_mock:
        resp = asyncio.run(news_archive_page(4, db=_orm_db(count=120)))  # 3 Seiten

    assert resp.status_code == 404
    render_mock.assert_not_called()
    shell_mock.assert_not_called()


def test_rejected_story_keeps_no_page(monkeypatch):
    """story_page_query filtert seit 2026-09-11 auf significance.

    Vorher verlangte sie nur post_text — die 767 vom Scorer mit 1 („keine
    Archäologie") verworfenen Items verschwanden damit aus dem Feed, behielten
    aber eine indexierbare Seite. Die Klausel spiegelt /api/news/feed.
    """
    q = MagicMock()
    q.join.return_value = q
    q.filter.return_value = q
    db = MagicMock()
    db.query.return_value = q

    story_page_query(db)

    conditions = q.filter.call_args[0]
    assert len(conditions) == 2, "post_text UND significance müssen gefiltert werden"
    # literal_binds, sonst rendert der Schwellwert als :significance_1 und die
    # Zusicherung überlebt jede Mutation (>= 1 statt >= 2). Seit 2026-10-09 ohne
    # IS-NULL-Zweig: eine noch nicht bewertete Story hat noch keine Seite.
    compiled = [str(c.compile(compile_kwargs={"literal_binds": True})) for c in conditions]
    assert compiled == [
        "news_items.post_text IS NOT NULL",
        "news_items.significance >= 2",
    ]


def test_withdrawn_story_is_410_not_404():
    """Ein Slug, dessen Zeile es noch gibt, wurde absichtlich zurückgezogen.

    410 nimmt Google die Seite dauerhaft aus dem Index; ein 404 wird monatelang
    nachgecrawlt, weil er wie „kommt vielleicht wieder" liest.
    """
    db = _orm_db()
    # 1. Aufruf: die gefilterte Story-Query findet nichts. 2. Aufruf: die
    # Existenzprüfung findet die Zeile trotzdem.
    db.query.return_value.first.side_effect = [
        None,
        SimpleNamespace(post_text="A tapestry.", significance=1),
    ]

    render, shell = _patched()
    with render as render_mock, shell as shell_mock:
        resp = asyncio.run(story_page("bayeux-tapestry-8270", db=db))

    assert resp.status_code == 410
    assert b"withdrawn" in resp.body
    assert b"410" in resp.body
    # Drei Abfragen: die gefilterte Story-Query, die Existenzprobe, und die
    # neuesten Stories für den Ausweg auf der Seite (siehe der nächste Test).
    # Ohne diese Zusicherung würde auch ein 410-Zweig durchgehen, der gar nicht
    # erst nachsieht, ob es die Zeile gibt.
    assert db.query.call_count == 3
    render_mock.assert_not_called()
    shell_mock.assert_not_called()


def test_a_story_the_scorer_has_not_reached_is_404_not_410():
    """Since 2026-10-09 a story is public from the scorer's verdict on. Before it
    the URL is not published yet: a 404 with a short cache, never the 410 that
    tells Google to drop the URL for good."""
    db = _orm_db()
    db.query.return_value.first.side_effect = [
        None,
        SimpleNamespace(post_text="A fresh story.", significance=None),
    ]

    render, shell = _patched()
    with render as render_mock, shell:
        resp = asyncio.run(story_page("fresh-story-9001", db=db))

    assert resp.status_code == 404
    assert b"withdrawn" not in resp.body
    render_mock.assert_not_called()


def test_withdrawn_story_page_offers_a_way_out():
    """Wer aus einer Suche auf einer zurückgezogenen Story landet (2026-10-01:
    12 % aller Story-Aufrufe, 24 % der Google-Klicks auf Story-Seiten), findet
    die Archivsuche, die neuesten Stories und den Globus — der Status bleibt 410."""
    newest = _item(id=4600, headline="Trundholm bog survey planned")
    db = _orm_db(rows=[newest])
    db.query.return_value.first.side_effect = [
        None,
        SimpleNamespace(post_text="A tapestry.", significance=1),
    ]

    render, shell = _patched()
    with render, shell:
        resp = asyncio.run(story_page("bayeux-tapestry-8270", db=db))

    assert resp.status_code == 410
    body = resp.body.decode()
    assert 'action="/news-archive/"' in body
    assert (
        '<a href="/news-archive/trundholm-bog-survey-planned-4600">Trundholm bog survey planned</a>'
        in body
    )
    assert 'href="/globe.html"' in body
    # Die Zeile selbst wird nicht gezeigt: sie wurde absichtlich zurückgezogen.
    assert "Bayeux" not in body


def test_unknown_id_stays_404_not_410():
    """Eine ID, die es nie gab, bleibt 404 — 410 ist für Rückzüge reserviert."""
    db = _orm_db()
    db.query.return_value.first.side_effect = [None, None]

    render, shell = _patched()
    with render, shell:
        resp = asyncio.run(story_page("never-existed-999999", db=db))

    assert resp.status_code == 404


def test_story_page_301s_a_stale_slug_to_the_canonical_url():
    """Resolution is by the trailing id; the name part is canonicalised with a
    301 instead of serving the same story under any slug (the canonical tag
    alone left /news-archive/anything-4711 answering 200)."""
    item = _item()
    render, shell = _patched()
    with render as render_mock, shell as shell_mock:
        resp = asyncio.run(story_page("old-headline-4711", db=_orm_db(first=item)))

    assert resp.status_code == 301
    assert resp.headers["location"] == "/news-archive/sun-chariot-fragment-found-4711"
    render_mock.assert_not_called()
    shell_mock.assert_not_called()


def test_story_page_keeps_the_canonical_slug_at_200():
    item = _item()
    render, shell = _patched()
    with render, shell:
        resp = asyncio.run(story_page("sun-chariot-fragment-found-4711", db=_orm_db(first=item)))

    assert resp.status_code == 200
