# SPDX-License-Identifier: AGPL-3.0-only
"""Die /sites/-Routen übergeben Payload-Dicts an den SSR-Splice (react-ssr Tasks 10/11).

DB-los: die Routen werden direkt mit einer Fake-Session aufgerufen; der
Sidecar (render_page) und die gebaute Shell (render_app_shell) sind gemockt.
Geprüft wird der Payload-Vertrag Richtung React — die Feldnamen hier sind
der Vertrag, den anRoute.ts (SitesIndexRoute/CountryRoute/SiteRoute)
deklariert.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from api.routes.sites_html import site_detail, sites_by_country, sites_index


class FakeDb:
    """Liefert je execute()-Aufruf das nächste vorbereitete Zeilen-Set."""

    def __init__(self, *result_sets: list):
        self._results = list(result_sets)

    def execute(self, *args, **kwargs):
        rows = self._results.pop(0)
        return SimpleNamespace(
            fetchall=lambda: rows,
            fetchone=lambda: rows[0] if rows else None,
        )


def _patched():
    return (
        patch("api.seo_shell.render_page", return_value=("<title>x</title>", "<p>y</p>")),
        patch("api.seo_shell.render_app_shell", return_value="<html>ok</html>"),
    )


def test_comparisons_are_symmetric_and_only_fetch_visible_curated_sites():
    from api.services.site_comparisons import _COMPARISONS, site_comparison

    assert len(_COMPARISONS) == 14
    for own, (other, question) in _COMPARISONS.items():
        assert own != other and _COMPARISONS[other] == (own, question)
        assert site_comparison(own, FakeDb([])) is None
        db = MagicMock()
        db.execute.return_value.fetchone.return_value = SimpleNamespace(
            id=other,
            country="Italy",
            name="Other house",
            period_name="500 BC - 1 AD",
            lat=40.0,
            lon=14.0,
            site_type="House",
            source_url="https://example.org/house",
        )
        comparison = site_comparison(own, db)
        assert comparison["id"] == other and comparison["question"] == question
        sql, params = db.execute.call_args.args
        assert "source_id = 'ancient_nerds'" in str(sql)
        assert "retired" in str(sql) and params["sid"] == other
        assert comparison["path"].endswith(other[:8])
    assert site_comparison("unlisted", FakeDb()) is None


def test_sites_index_hands_the_countries_payload():
    rows = [
        SimpleNamespace(country="Denmark", count=42),
        SimpleNamespace(country="Türkiye", count=218),
    ]
    render, shell = _patched()
    with render as render_mock, shell as shell_mock:
        resp = asyncio.run(sites_index(db=FakeDb(rows)))

    assert resp.status_code == 200
    assert shell_mock.call_args[0][0] == "site.html"
    assert render_mock.call_args[0][0] == {
        "type": "sitesIndex",
        "countries": [
            {"name": "Denmark", "count": 42, "path": "/sites/denmark"},
            {"name": "Türkiye", "count": 218, "path": "/sites/türkiye"},
        ],
    }


def test_country_route_hands_the_raw_sites_payload():
    country_rows = [SimpleNamespace(country="Denmark")]
    site_rows = [
        SimpleNamespace(
            id="5281654c-0000-4000-8000-000000000000",
            name="Borremose",
            site_type="Fortification",
            period_name="500 BC - 1 AD",
            period_start=-500,
            description="An Iron Age bog fortress.",
            thumbnail_url="/data/images/wiki/5281654c/hero.webp",
            hero_filename=None,
        ),
        # Hotlinked thumbnail, but a downloaded hero exists: the hub serves the
        # local copy (Wikimedia answers Googlebot with 403).
        SimpleNamespace(
            id="7a1b2c3d-0000-4000-8000-000000000000",
            name="Trelleborg",
            site_type="Fortification",
            period_name="500 - 1000 AD",
            period_start=980,
            description="A Viking ring fortress.",
            thumbnail_url="https://upload.wikimedia.org/wikipedia/commons/thumb/x/Trelleborg.jpg/800px-Trelleborg.jpg",
            hero_filename="hero.webp",
        ),
    ]
    render, shell = _patched()
    with render as render_mock, shell as shell_mock:
        resp = asyncio.run(sites_by_country("denmark", db=FakeDb(country_rows, site_rows)))

    assert resp.status_code == 200
    assert shell_mock.call_args[0][0] == "site.html"
    route = render_mock.call_args[0][0]
    assert route["type"] == "country"
    assert route["country"] == "Denmark"
    # Rohe Zeilen, keine vorgruppierten Sektionen: die Gruppierung ist eine
    # Darstellungsentscheidung und lebt seit dem Cutover in src/seo/grouping.ts.
    assert "sections" not in route
    assert route["sites"] == [
        {
            "name": "Borremose",
            "description": "An Iron Age bog fortress.",
            "path": "/sites/denmark/borremose-5281654c",
            "site_type": "Fortification",
            "period_name": "500 BC - 1 AD",
            "period_start": -500,
            "thumbnail_url": "/data/images/wiki/5281654c/hero.webp",
        },
        {
            "name": "Trelleborg",
            "description": "A Viking ring fortress.",
            "path": "/sites/denmark/trelleborg-7a1b2c3d",
            "site_type": "Fortification",
            "period_name": "500 - 1000 AD",
            "period_start": 980,
            "thumbnail_url": "/data/images/wiki-thumbs/7a1b2c3d/hero.webp",
        },
    ]


def test_country_case_variant_301s_to_the_sitemap_slug():
    """/sites/Denmark is the same hub as /sites/denmark: one permanent hop to
    the slug the sitemap lists, like the detail route does for its country
    segment — it answered 404 before (render audit 2026-09-15)."""
    render, shell = _patched()
    with render as render_mock, shell as shell_mock:
        resp = asyncio.run(
            sites_by_country("Denmark", db=FakeDb([SimpleNamespace(country="Denmark")]))
        )

    assert resp.status_code == 301
    assert resp.headers["location"] == "/sites/denmark"
    render_mock.assert_not_called()
    shell_mock.assert_not_called()


def test_unknown_country_is_a_404_without_touching_the_renderer():
    render, shell = _patched()
    with render as render_mock, shell as shell_mock:
        resp = asyncio.run(
            sites_by_country("atlantis", db=FakeDb([SimpleNamespace(country="Denmark")]))
        )

    assert resp.status_code == 404
    render_mock.assert_not_called()
    shell_mock.assert_not_called()


def _borremose_row() -> SimpleNamespace:
    return SimpleNamespace(
        id="5281654c-0000-4000-8000-000000000000",
        name="Borremose",
        country="Denmark",
        site_type="Fortification",
        period_name="500 BC - 1 AD",
        period_start=-500,
        period_end=1,
        description="An Iron Age bog fortress.\nThree causeways cross the moat.",
        lat=56.78,
        lon=9.52,
        source_url="https://example.org/borremose",
        parent_site_id=None,
        description_citations=[
            {"n": 1, "url": "https://example.org/ref", "title": "Ref", "domain": "example.org"}
        ],
        description_provenance=None,
        card_provenance=None,
        best_wiki_url="https://da.wikipedia.org/wiki/Borremose",
        source_language="da",
        card_description=None,
    )


def test_site_detail_hands_the_full_raw_payload():
    """Task 11: Rohzeile + _related_content mit fertigen Pfaden, kein Stub mehr."""
    alt_rows = [SimpleNamespace(name="Borremose fortress")]
    img_rows = [
        SimpleNamespace(
            filename="hero.webp",
            author="J. Fotograf",
            license="CC BY-SA 4.0",
            license_url="https://creativecommons.org/licenses/by-sa/4.0/",
            commons_page_url="https://commons.wikimedia.org/wiki/File:Borremose.jpg",
            width=1600,
            height=900,
        )
    ]
    link_rows = [
        SimpleNamespace(
            title="Museum page", content_url="https://museum.dk/borremose", content_type="reference"
        )
    ]
    sibling_rows = [
        SimpleNamespace(id="99887766-0000-4000-8000-000000000000", name="Lindholm Høje")
    ]
    external_rows = [
        SimpleNamespace(kind="wikidata_qid", value="Q3352612"),
        SimpleNamespace(kind="enwiki_title", value="Borremose"),
    ]
    paper_rows = [
        SimpleNamespace(slug="bog-fortresses-of-jutland", title="Bog Fortresses of Jutland")
    ]
    # public_stories_query ist eine ORM-Query — FakeDb kann sie nicht liefern.
    news_chain = MagicMock()
    news_chain.filter.return_value.order_by.return_value.limit.return_value.all.return_value = [
        SimpleNamespace(headline="Bog body found at Borremose", id=4321)
    ]

    render, shell = _patched()
    with (
        render as render_mock,
        shell as shell_mock,
        patch("api.routes.sites_html.public_stories_query", return_value=news_chain),
    ):
        resp = asyncio.run(
            site_detail(
                "denmark",
                "borremose-5281654c",
                db=FakeDb(
                    [_borremose_row()],
                    alt_rows,
                    img_rows,
                    link_rows,
                    sibling_rows,
                    external_rows,
                    paper_rows,
                ),
            )
        )

    assert resp.status_code == 200
    assert shell_mock.call_args[0][0] == "site.html"
    route = render_mock.call_args[0][0]
    # Rohzeile, snake_case — Anzeigelogik (Periode, Koordinaten) lebt in
    # src/seo/display.ts, nicht im Payload.
    assert route["type"] == "site"
    assert route["id"] == "5281654c-0000-4000-8000-000000000000"
    assert route["name"] == "Borremose"
    assert route["country"] == "Denmark"
    assert route["site_type"] == "Fortification"
    assert route["period_name"] == "500 BC - 1 AD"
    assert route["period_start"] == -500
    assert route["period_end"] == 1
    assert route["lat"] == 56.78
    assert route["lon"] == 9.52
    assert route["source_url"] == "https://example.org/borremose"
    assert route["best_wiki_url"] == "https://da.wikipedia.org/wiki/Borremose"
    assert route["source_language"] == "da"
    assert route["description_citations"][0]["url"] == "https://example.org/ref"
    # No provenance, no disclosure: nothing is claimed for a text without one.
    assert route["description_ai"] is None and route["description_attribution"] is None
    assert route["card_ai"] is None
    # _related_content: fertige Pfade, Attribution vollständig.
    assert route["alt_names"] == ["Borremose fortress"]
    assert route["image"] == {
        "url": "/data/images/wiki/5281654c/hero.webp",
        "author": "J. Fotograf",
        "license": "CC BY-SA 4.0",
        "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
        "commons_url": "https://commons.wikimedia.org/wiki/File:Borremose.jpg",
        # Pixelmasse für `<img width height>` — ohne sie springt das Layout
        # (CLS). Altbestand ohne Masse liefert None, siehe
        # scripts/backfill_image_dimensions.py.
        "width": 1600,
        "height": 900,
        # The phone copy for the srcset (pipeline/wiki_thumbs.py), named only because the
        # original's width is known and wider than it (owner decision 2026-10-20).
        "url_800": "/data/images/wiki-800/5281654c/hero.webp",
    }
    assert route["news"] == [
        {"slug": "bog-body-found-at-borremose-4321", "headline": "Bog body found at Borremose"}
    ]
    assert route["links"] == [
        {"title": "Museum page", "url": "https://museum.dk/borremose", "content_type": "reference"}
    ]
    assert route["parent"] is None
    assert route["siblings"] == [
        {"name": "Lindholm Høje", "path": "/sites/denmark/lindholm-høje-99887766"}
    ]
    # Research on this site: the reviewed links of migration 0031, public papers only.
    assert route["papers"] == [
        {"slug": "bog-fortresses-of-jutland", "title": "Bog Fortresses of Jutland"}
    ]
    # The place's identity for sameAs: only values no other shown site shares reach here.
    assert route["wikidata_qid"] == "Q3352612"
    assert route["enwiki_title"] == "Borremose"


def test_site_detail_hands_the_disclosure_of_the_description_it_serves():
    """Phase 4 (design entry [6], licensing_and_ai_act): the page carries the AI mark and the
    CC BY-SA attribution derived by the same function /api/sites/{id} uses - and it selects the
    provenance in the same statement as the description it describes."""
    import hashlib

    row = _borremose_row()
    permalink = "https://en.wikipedia.org/w/index.php?title=Borremose&oldid=42"
    row.description_provenance = {
        "lane": "W",
        "ai": "selected",
        "ai_system": (
            "Claude Opus (Anthropic): anthropic/claude-opus-5-5 (Claude Code agent), "
            "an-sites-remediation-2026-09"
        ),
        "licence": "CC BY-SA 4.0",
        "attribution": {
            "title": "Borremose",
            "url": permalink,
            "licence_url": "https://creativecommons.org/licenses/by-sa/4.0/",
            "changes": "sentences selected and shortened",
        },
        "sources": [{"url": permalink, "rev_timestamp": "2026-09-01T10:00:00Z"}],
        "desc_sha256": hashlib.sha256(row.description.encode("utf-8")).hexdigest(),
    }
    news_chain = MagicMock()
    news_chain.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []
    db = FakeDb([row], [], [], [], [], [], [])
    render, shell = _patched()
    with (
        render as render_mock,
        shell,
        patch("api.routes.sites_html.public_stories_query", return_value=news_chain),
    ):
        asyncio.run(site_detail("denmark", "borremose-5281654c", db=db))
    route = render_mock.call_args[0][0]
    assert route["description_ai"] == "selected"
    assert route["description_attribution"] == {
        "title": "Borremose",
        "url": permalink,
        "licence": "CC BY-SA 4.0",
        "licenceUrl": "https://creativecommons.org/licenses/by-sa/4.0/",
        "changes": "sentences selected and shortened",
        "revisionDate": "2026-09-01",
    }


def _teaser_route(row: SimpleNamespace) -> dict:
    news_chain = MagicMock()
    news_chain.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []
    render, shell = _patched()
    with (
        render as render_mock,
        shell,
        patch("api.routes.sites_html.public_stories_query", return_value=news_chain),
    ):
        asyncio.run(
            site_detail("denmark", "borremose-5281654c", db=FakeDb([row], [], [], [], [], [], []))
        )
    return render_mock.call_args[0][0]


def test_site_detail_marks_a_teaser_card_as_ai_generated():
    """Lane WB (owner decision O10): the card is not on the page, but the SiteCard that opens it
    is, so the page carries the card's AI mark - read with the card in the same statement, and
    only while the teaser provenance hashes that card."""
    from pipeline.utils import card_provenance as CP

    row = _borremose_row()
    row.card_description = (
        "A bog fortress of the Iron Age, where three causeways still cross a moat."
    )
    row.card_provenance = CP.build(
        run="wb-test",
        ai_system="Claude Opus (Anthropic)",
        card=row.card_description,
        description=row.description,
        stage="check",
        checker="teaser-check-b001",
        checked_at="2026-09-26T12:00:00+00:00",
        claims=[{"claim": "an Iron Age bog fortress", "support": ["S1"]}],
        verify={
            "verdict": "VERIFIED",
            "stage": "verify",
            "by": "teaser-verify-001",
            "at": "2026-09-26T13:00:00+00:00",
            "claims": 2,
            "unproven": 0,
            "text_sha256": CP.text_sha256(row.card_description),
        },
        web_facts=[],
    )
    assert _teaser_route(row)["card_ai"] == "generated"
    row.card_description = "Another card, written by another path."
    assert _teaser_route(row)["card_ai"] is None
    row.card_provenance = {**row.card_provenance, "ai": "selected"}
    with pytest.raises(ValueError, match="ai"):
        _teaser_route(row)


def test_site_detail_301s_a_stale_slug_to_the_canonical_url():
    """Umbenennung darf keine URL verwaisen — der ID-Suffix löst auf, 301 heilt."""
    render, shell = _patched()
    with render as render_mock, shell as shell_mock:
        resp = asyncio.run(
            site_detail("denmark", "old-name-5281654c", db=FakeDb([_borremose_row()]))
        )

    assert resp.status_code == 301
    assert resp.headers["location"] == "/sites/denmark/borremose-5281654c"
    render_mock.assert_not_called()
    shell_mock.assert_not_called()


def test_site_detail_404s_a_malformed_slug_without_touching_the_db():
    render, shell = _patched()
    with render as render_mock, shell as shell_mock:
        resp = asyncio.run(site_detail("denmark", "no-id-suffix", db=FakeDb()))

    assert resp.status_code == 404
    render_mock.assert_not_called()
    shell_mock.assert_not_called()


def _image_route(width: int | None) -> dict:
    img_rows = [
        SimpleNamespace(
            filename="Göbekli Tepe, Urfa.webp",
            author=None,
            license=None,
            license_url=None,
            commons_page_url=None,
            width=width,
            height=None if width is None else 584,
        )
    ]
    news_chain = MagicMock()
    news_chain.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []
    render, shell = _patched()
    with (
        render as render_mock,
        shell,
        patch("api.routes.sites_html.public_stories_query", return_value=news_chain),
    ):
        asyncio.run(
            site_detail(
                "denmark",
                "borremose-5281654c",
                db=FakeDb([_borremose_row()], [], img_rows, [], [], [], []),
            )
        )
    return render_mock.call_args[0][0]["image"]


@pytest.mark.parametrize(
    ("width", "expected"),
    [
        (1600, "/data/images/wiki-800/5281654c/G%C3%B6bekli%20Tepe%2C%20Urfa.webp"),
        (801, "/data/images/wiki-800/5281654c/G%C3%B6bekli%20Tepe%2C%20Urfa.webp"),
        # Not wider than the copy: pipeline/wiki_thumbs.py writes none, the page keeps one file.
        (800, None),
        (640, None),
        # Width not backfilled yet: the srcset could not name the original's width.
        (None, None),
    ],
)
def test_the_hero_offers_its_800_px_copy_only_when_the_original_is_wider(width, expected):
    assert _image_route(width)["url_800"] == expected


def test_the_hero_copy_width_is_the_one_the_thumbnail_job_writes():
    from api.routes import sites_html
    from pipeline import wiki_thumbs

    assert sites_html._HERO_800_WIDTH == wiki_thumbs.HERO_WIDTH
    assert wiki_thumbs.HERO_DIR.as_posix().endswith("/data/images/wiki-800")


def test_the_site_papers_query_reads_public_papers_of_the_reviewed_links():
    from api.routes import sites_html

    sql = " ".join(str(sites_html._SITE_PAPERS_SQL).split())
    assert "FROM research_paper_sites ps JOIN research_requests r ON r.id = ps.request_id" in sql
    assert "ps.site_id = CAST(:sid AS uuid)" in sql
    assert "r.is_public = TRUE AND r.status = 'completed' AND r.slug IS NOT NULL" in sql


def test_a_site_without_papers_gets_no_papers_key():
    """Like a paper's extras: the payload of a site no paper treats stays byte-identical."""
    row = _borremose_row()
    assert "papers" not in _teaser_route(row)


def test_image_paths_reach_the_page_percent_encoded_once():
    """989 of 3,808 shown heroes have a space in the file name, and 67 of 298 sampled pages
    printed it raw in <img src> (SEO evaluation 2026-10-19, tech-7). The payload encodes the
    paths it builds from a wiki_images file name; an external thumbnail_url (already encoded
    by Wikimedia) passes through untouched."""
    img_rows = [
        SimpleNamespace(
            filename="Troy National Park (Çanakkale).webp",
            author=None,
            license=None,
            license_url=None,
            commons_page_url=None,
            width=None,
            height=None,
        )
    ]
    news_chain = MagicMock()
    news_chain.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []
    render, shell = _patched()
    with (
        render as render_mock,
        shell,
        patch("api.routes.sites_html.public_stories_query", return_value=news_chain),
    ):
        asyncio.run(
            site_detail(
                "denmark",
                "borremose-5281654c",
                db=FakeDb([_borremose_row()], [], img_rows, [], [], [], []),
            )
        )
    assert render_mock.call_args[0][0]["image"]["url"] == (
        "/data/images/wiki/5281654c/Troy%20National%20Park%20%28%C3%87anakkale%29.webp"
    )

    external = "https://upload.wikimedia.org/wikipedia/commons/a/ab/G%C3%B6bekli_Tepe.jpg"
    site_rows = [
        SimpleNamespace(
            id="5281654c-0000-4000-8000-000000000000",
            name="Borremose",
            site_type=None,
            period_name=None,
            period_start=None,
            description=None,
            thumbnail_url=None,
            hero_filename="Brane burial chamber - geograph.org.uk - 1040.webp",
        ),
        SimpleNamespace(
            id="7a1b2c3d-0000-4000-8000-000000000000",
            name="Trelleborg",
            site_type=None,
            period_name=None,
            period_start=None,
            description=None,
            thumbnail_url=external,
            hero_filename=None,
        ),
    ]
    render, shell = _patched()
    with render as render_mock, shell:
        asyncio.run(
            sites_by_country("denmark", db=FakeDb([SimpleNamespace(country="Denmark")], site_rows))
        )
    thumbs = [s["thumbnail_url"] for s in render_mock.call_args[0][0]["sites"]]
    assert thumbs == [
        "/data/images/wiki-thumbs/5281654c/Brane%20burial%20chamber%20-%20geograph.org.uk%20-%201040.webp",
        external,
    ]
