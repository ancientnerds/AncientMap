# SPDX-License-Identifier: AGPL-3.0-only
"""An image run that could not ask its provider must not look like one that found nothing."""

from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from sqlalchemy.sql.dml import Update

from pipeline.site_images import batch_updater, megalithic_images, sketchfab_images
from pipeline.site_images import wikimedia_fallback as images
from pipeline.utils.http import HTTPError, RateLimitError
from tests.fake_sql import RecordingSession

HAWARA = ("s1", "Hawara", 29.27, 30.9)
LISHT = ("s2", "Lisht", 29.57, 31.23)


class Sites(RecordingSession):
    """Two sites without an image. Keeps the thumbnails the run writes."""

    def __init__(self, rows=(HAWARA, LISHT)):
        super().__init__({"thumbnail_url IS NULL": list(rows)})
        self.thumbnails = {}
        self.refuse_updates = False

    def execute(self, stmt, params=None):
        if isinstance(stmt, Update):
            if self.refuse_updates:
                raise RuntimeError("lock timeout")
            values = stmt.compile().params
            self.thumbnails[str(values["id_1"])] = values["thumbnail_url"]
        return super().execute(stmt, params)


def _answer(payload=None, **kwargs):
    kwargs = kwargs or {"json": payload}
    return httpx.Response(200, request=httpx.Request("GET", "https://example.org"), **kwargs)


def _provider(monkeypatch, module, answer):
    """Every request goes to answer(params). A returned exception is raised."""

    def fetch(url, params=None, **_kwargs):
        result = answer(params)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(module, "fetch_with_retry", fetch)
    monkeypatch.setattr(module.time, "sleep", lambda _seconds: None)


@pytest.fixture
def session(monkeypatch):
    fake = Sites()
    for module in (images, batch_updater, megalithic_images, sketchfab_images):
        monkeypatch.setattr(module, "get_session", lambda: fake)
    monkeypatch.setattr(images, "get_image_stats", lambda _session: {"with_image": 7})
    monkeypatch.setattr(images, "print_stats", lambda _stats: None)
    return fake


def _binding(qid, name, point, image):
    return {
        "item": {"value": f"http://www.wikidata.org/entity/{qid}"},
        "itemLabel": {"value": name},
        "coord": {"value": point},
        "image": {"value": image},
    }


FAILURES = [
    RateLimitError("Rate limited", status_code=429),
    HTTPError("HTTP 503", status_code=503),
    httpx.ReadTimeout("slow"),
    _answer(text='{"results": {"bindings": ['),
]


# --------------------------------------------------------------------- Wikidata


@pytest.mark.parametrize("failure", FAILURES)
def test_a_failed_wikidata_query_is_not_an_empty_result(session, monkeypatch, failure):
    _provider(monkeypatch, images, lambda _params: failure)
    with pytest.raises(RuntimeError, match="Wikidata"):
        images.run_wikimedia_fallback(wikidata_only=True)


def test_the_pages_before_a_failed_wikidata_query_are_kept(session, monkeypatch):
    monkeypatch.setattr(images, "WIKIDATA_BATCH_SIZE", 1)
    row = _binding("Q1", "Hawara", "Point(30.9 29.27)", "https://example.org/hawara.jpg")
    first = _answer({"results": {"bindings": [row]}})
    _provider(
        monkeypatch,
        images,
        lambda params: first if "OFFSET 0" in params["query"] else FAILURES[1],
    )
    with pytest.raises(RuntimeError, match="1 failed image request"):
        images.run_wikimedia_fallback(wikidata_only=True)
    assert session.thumbnails == {"s1": "https://example.org/hawara.jpg"}
    assert session.commits


def test_a_wikidata_item_without_earth_coordinates_is_not_placed_at_zero(monkeypatch):
    rows = [
        _binding(
            "Q1", "Fallen Astronaut", "<http://www.wikidata.org/entity/Q405> Point(3 26)", "m.jpg"
        ),
        _binding("Q2", "Null Island", "Point(0 0)", "https://example.org/buoy.jpg"),
    ]
    pages = iter([rows, []])
    _provider(monkeypatch, images, lambda _params: _answer({"results": {"bindings": next(pages)}}))
    session = Sites([("s0", "Buoy", 0.0, 0.0)])
    monkeypatch.setattr(images, "get_session", lambda: session)
    monkeypatch.setattr(images, "get_image_stats", lambda _session: {"with_image": 7})
    monkeypatch.setattr(images, "print_stats", lambda _stats: None)
    images.run_wikimedia_fallback(wikidata_only=True)
    assert session.thumbnails == {"s0": "https://example.org/buoy.jpg"}


# ---------------------------------------------------------------------- Commons


def _commons(url):
    page = {"title": "File:A.jpg", "imageinfo": [{"mime": "image/jpeg", "thumburl": url}]}
    return _answer({"query": {"pages": {"1": page}}})


COMMONS_FAILURES = [*FAILURES, _answer({"error": {"code": "ratelimited", "info": "Slow down"}})]


@pytest.mark.parametrize("failure", COMMONS_FAILURES)
def test_a_failed_commons_search_takes_no_looser_match_and_fails_the_run(
    session, monkeypatch, failure
):
    def answer(params):
        if params["gsrsearch"] == '"Hawara"':
            return failure
        return _commons(f"https://example.org/{params['gsrsearch']}")

    _provider(monkeypatch, images, answer)
    with pytest.raises(RuntimeError, match="1 failed image request.*Hawara"):
        images.run_wikimedia_fallback(commons_only=True)
    assert session.thumbnails == {"s2": 'https://example.org/"Lisht"'}
    assert session.commits


def test_a_commons_search_without_hits_is_a_completed_run(session, monkeypatch):
    # MediaWiki leaves out "query" when a generator finds nothing.
    _provider(monkeypatch, images, lambda _params: _answer({"batchcomplete": ""}))
    assert images.run_wikimedia_fallback(commons_only=True) == {"with_image": 7}
    assert session.thumbnails == {}


def test_the_single_site_probe_tells_a_failure_from_no_image(monkeypatch):
    _provider(monkeypatch, images, lambda _params: FAILURES[1])
    with pytest.raises(HTTPError):
        batch_updater.test_single_site("Hawara")


# -------------------------------------------------------------------- Wikipedia


def _wikipedia(failing):
    def answer(params):
        if params["action"] == failing or params.get("search") == failing:
            return COMMONS_FAILURES[-1]
        if params["action"] == "opensearch":
            return _answer([params["search"], [params["search"]], [], []])
        pages = {
            str(n): {"title": t, "thumbnail": {"source": f"https://example.org/{t}"}}
            for n, t in enumerate(params["titles"].split("|"))
        }
        return _answer({"query": {"pages": pages}})

    return answer


@pytest.mark.parametrize(
    ("failing", "stored"),
    [
        ("Hawara", {"s2": "https://example.org/Lisht"}),
        ("query", {}),
        ("", {"s1": "https://example.org/Hawara", "s2": "https://example.org/Lisht"}),
    ],
)
def test_a_failed_wikipedia_request_fails_the_run_after_the_other_sites(
    session, monkeypatch, failing, stored
):
    _provider(monkeypatch, images, _wikipedia(failing))
    if failing:
        with pytest.raises(RuntimeError, match="1 failed image request.*Wikipedia"):
            images.run_wikimedia_fallback(wikipedia_only=True)
    else:
        assert images.run_wikimedia_fallback(wikipedia_only=True) == {"with_image": 7}
    assert session.thumbnails == stored


# --------------------------------------------------------------------- Database


@pytest.mark.parametrize("phase", ["wikipedia_only", "wikidata_only", "commons_only"])
def test_a_refused_thumbnail_write_stops_the_run(session, monkeypatch, phase):
    row = _binding("Q1", "Hawara", "Point(30.9 29.27)", "https://example.org/hawara.jpg")
    pages = iter([[row], []])
    answers = {
        "wikipedia_only": _wikipedia(""),
        "wikidata_only": lambda _params: _answer({"results": {"bindings": next(pages)}}),
        "commons_only": lambda _params: _commons("https://example.org/a.jpg"),
    }
    _provider(monkeypatch, images, answers[phase])
    session.refuse_updates = True
    with pytest.raises(RuntimeError, match="lock timeout"):
        images.run_wikimedia_fallback(**{phase: True})


# ------------------------------------------------------------- Megalithic Portal


def _feed(lat, lon):
    return (
        f"<rss><item><point>{lat} {lon}</point>"
        f'<enclosure type="image/jpeg" url="https://example.org/{lat}"/></item></rss>'
    )


@pytest.fixture
def megaliths(session, monkeypatch):
    rows = [(site, "1", name, lat, lon) for site, name, lat, lon in (HAWARA, LISHT)]
    session.answers = {"thumbnail_url IS NULL": rows}
    monkeypatch.setattr(
        megalithic_images, "get_stats", lambda _session: {"without_image": 2, "with_image": 3}
    )
    monkeypatch.setattr(megalithic_images, "print_stats", lambda _stats: None)
    return session


@pytest.mark.parametrize("failure", [*FAILURES[:3], _answer(text="<html>Maintenance<br></html>")])
def test_a_failed_georss_request_fails_the_run_after_the_other_sites(
    megaliths, monkeypatch, failure
):
    def answer(params):
        if params["lat"].startswith("29.27"):
            return failure
        return _answer(text=_feed(29.57, 31.23))

    _provider(monkeypatch, megalithic_images, answer)
    with pytest.raises(RuntimeError, match="1 failed image request.*Hawara"):
        megalithic_images.run_megalithic_images()
    assert megaliths.thumbnails == {"s2": "https://example.org/29.57"}
    assert megaliths.commits


def test_a_georss_feed_without_sites_is_a_completed_run(megaliths, monkeypatch):
    _provider(monkeypatch, megalithic_images, lambda _params: _answer(text="<rss></rss>"))
    assert megalithic_images.run_megalithic_images()["with_image"] == 3
    assert megaliths.thumbnails == {}


def test_a_refused_megalithic_write_stops_the_run(megaliths, monkeypatch):
    _provider(
        monkeypatch, megalithic_images, lambda _params: _answer(text=_feed(HAWARA[2], HAWARA[3]))
    )
    megaliths.refuse_updates = True
    with pytest.raises(RuntimeError, match="lock timeout"):
        megalithic_images.run_megalithic_images()


# -------------------------------------------------------------------- Sketchfab


@pytest.fixture
def sketchfab(session, monkeypatch):
    session.answers = {"thumbnail_url IS NULL": [("s1", "Hawara", "pleiades", "temple")]}
    monkeypatch.setattr(sketchfab_images, "get_sketchfab_api_key", lambda: None)
    monkeypatch.setattr(sketchfab_images, "get_stats", lambda _session: {"sketchfab_images": 7})
    monkeypatch.setattr(sketchfab_images, "SEARCH_QUERIES", ["pyramid", "labyrinth"])
    monkeypatch.setattr(sketchfab_images, "HERITAGE_USERS", ["museum"])
    return session


def _models(name, cursor=None):
    thumbnails = {"images": [{"width": 640, "url": f"https://example.org/{name}"}]}
    model = {"uid": name, "name": name, "thumbnails": thumbnails}
    return _answer({"results": [model], "cursors": {"next": cursor}})


@pytest.mark.parametrize("failing", ["pyramid", "museum"])
@pytest.mark.parametrize("failure", FAILURES)
def test_a_failed_sketchfab_search_fails_the_run_after_the_other_models(
    sketchfab, monkeypatch, failing, failure
):
    def answer(params):
        if failing in (params.get("q"), params.get("user")):
            # The first page already delivered a model, the second one fails.
            return failure if "cursor" in params else _models("Hawara", cursor="next")
        return _models("Unrelated")

    _provider(monkeypatch, sketchfab_images, answer)
    with pytest.raises(RuntimeError, match=f"1 failed image request.*{failing}"):
        sketchfab_images.match_sketchfab_to_sites(limit=5)
    [(_, params)] = [entry for entry in sketchfab.log if "UPDATE unified_sites" in entry[0]]
    assert params["url"] == "https://example.org/Hawara"


def test_a_complete_sketchfab_catalog_is_a_completed_run(sketchfab, monkeypatch):
    _provider(monkeypatch, sketchfab_images, lambda _params: _models("Hawara"))
    result = sketchfab_images.match_sketchfab_to_sites(limit=5)
    assert (result["models_fetched"], result["matched"]) == (1, 1)


def test_a_refused_sketchfab_write_stops_the_run(sketchfab, monkeypatch):
    _provider(monkeypatch, sketchfab_images, lambda _params: _models("Hawara"))
    execute = sketchfab.execute

    def refuse(stmt, params=None):
        if "UPDATE unified_sites" in str(stmt):
            raise RuntimeError("lock timeout")
        return execute(stmt, params)

    monkeypatch.setattr(sketchfab, "execute", refuse)
    with pytest.raises(RuntimeError, match="lock timeout"):
        sketchfab_images.match_sketchfab_to_sites(limit=5)


# ------------------------------------------------------------------ Batch runner


@pytest.fixture
def batch(session, monkeypatch):
    monkeypatch.setattr(batch_updater, "get_comprehensive_stats", lambda _session: {})
    monkeypatch.setattr(batch_updater, "print_stats", lambda _stats: None)
    wikimedia = Mock(return_value={"with_image": 7})
    megalithic = Mock(return_value={"with_image": 3})
    monkeypatch.setattr(images, "run_wikimedia_fallback", wikimedia)
    monkeypatch.setattr(megalithic_images, "run_megalithic_images", megalithic)
    return SimpleNamespace(wikimedia=wikimedia, megalithic=megalithic)


@pytest.mark.parametrize("failing", ["wikidata", "megalithic"])
def test_a_failed_source_is_named_and_fails_the_batch(batch, capsys, failing):
    if failing == "megalithic":
        batch.megalithic.side_effect = RuntimeError("portal is down")
    else:
        batch.wikimedia.side_effect = [RuntimeError("no answer"), {"with_image": 7}]
    with pytest.raises(RuntimeError, match=failing):
        batch_updater.run_all_sources()
    # The other sources still ran.
    assert batch.wikimedia.call_count == 2 and batch.megalithic.call_count == 1
    out = capsys.readouterr().out
    assert f"{failing}: FAILED" in out
    assert "BATCH UPDATE COMPLETE" not in out


def test_a_batch_without_failures_completes(batch, capsys):
    batch_updater.run_all_sources()
    assert "BATCH UPDATE COMPLETE" in capsys.readouterr().out
