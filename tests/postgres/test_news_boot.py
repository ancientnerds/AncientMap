# SPDX-License-Identifier: AGPL-3.0-only
"""Replay the Lyra startup SQL with synthetic news rows, independent of PostGIS."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import select

from pipeline.database import NewsItem
from pipeline.lyra import backfill_significance, config, orchestrator
from pipeline.news_visibility import public_story_criteria
from pipeline.utils import http
from tests.pipeline.test_boot_ddl import _boot_lyra, _lyra_bare

pytestmark = pytest.mark.integration


@pytest.fixture
def news(pg_engine):
    with pg_engine.begin() as conn:
        conn.exec_driver_sql("""
            CREATE TABLE news_videos (id text PRIMARY KEY, status text, tags jsonb,
                summary_json jsonb, published_at timestamptz);
            CREATE TABLE news_items (id integer PRIMARY KEY, video_id text, headline text, post_text text,
                significance integer, news_category text, speculative_tag text, verified_at timestamp,
                site_id integer);
            CREATE TABLE unified_sites (id integer, source_id text);
        """)
    return pg_engine


def test_boot_never_publishes_an_unscored_story_or_suppresses_its_retry(news):
    with news.begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO news_videos (id, status)
                VALUES ('pending','posted'), ('retry','rescored'), ('scored','rescored');
            INSERT INTO news_items (id, video_id, post_text, significance, news_category)
                VALUES (1,'pending','new',NULL,NULL), (2,'retry','failed',NULL,NULL),
                       (3,'scored','accepted',3,'survey'), (4,'scored','withdrawn',1,'unverified');
        """)
        catalog = _lyra_bare()
        for _ in range(2):
            boot = _boot_lyra(catalog)
            catalog = boot.catalog
            for sql in boot.statements():
                if sql.lstrip().startswith(("UPDATE news_videos", "UPDATE news_items")):
                    conn.exec_driver_sql(sql)
            assert conn.scalars(select(NewsItem.id).where(*public_story_criteria())).all() == [3]
            assert conn.exec_driver_sql(
                "SELECT video_id,significance,news_category FROM news_items ORDER BY id"
            ).all() == [
                ("pending", None, None),
                ("retry", None, None),
                ("scored", 3, "survey"),
                ("scored", 1, "unverified"),
            ]
            assert dict(conn.exec_driver_sql("SELECT id,status FROM news_videos").all()) == {
                "pending": "posted",
                "retry": "verified",
                "scored": "rescored",
            }


def test_explicit_heuristic_backfill_only_fills_gaps(news, monkeypatch):
    monkeypatch.setattr(backfill_significance, "engine", news)
    with news.begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO news_items (id, headline, post_text, significance, news_category)
                VALUES (1,'Royal burial','New discovery',1,NULL),
                       (2,'Research','Background',NULL,'excavation')
        """)
    query = "SELECT significance,news_category FROM news_items ORDER BY id"
    backfill_significance.backfill(apply=False)
    with news.connect() as conn:
        assert conn.exec_driver_sql(query).all() == [(1, None), (None, "excavation")]
    backfill_significance.backfill(apply=True)
    with news.connect() as conn:
        assert conn.exec_driver_sql(query).all() == [(1, "bioarchaeology"), (2, "excavation")]


def _response(data):
    response = Mock()
    response.json.return_value = data
    return response


def _video(vid, date):
    return {"id": vid, "snippet": {"publishedAt": date}}


@pytest.mark.parametrize(
    "answer",
    [
        RuntimeError("request?key=synthetic-value"),
        {"error": {"code": 403}, "items": []},
        {},
        {"items": [_video("one", "bad")]},
        {"items": [_video("one", "2026-01-02")]},
        {"items": [_video("other", "2026-01-02T00:00:00Z")]},
    ],
)
def test_date_repair_retries_after_failed_or_invalid_answer(news, monkeypatch, caplog, answer):
    with news.begin() as conn:
        conn.exec_driver_sql("INSERT INTO news_videos (id) VALUES ('one'),('private')")
    monkeypatch.setattr(
        config, "LyraSettings", lambda: SimpleNamespace(youtube_api_key="synthetic-value")
    )
    valid = _response({"items": [_video("one", "2026-01-02T03:04:05Z")]})
    fetch = Mock(
        side_effect=[answer if isinstance(answer, Exception) else _response(answer), valid]
    )
    monkeypatch.setattr(http, "fetch_with_retry", fetch)
    orchestrator._fix_youtube_published_dates(news)
    assert "synthetic-value" not in caplog.text
    with news.connect() as conn:
        assert (
            conn.exec_driver_sql(
                "SELECT count(*) FROM news_videos WHERE tags IS NOT NULL OR published_at IS NOT NULL"
            ).scalar_one()
            == 0
        )
    orchestrator._fix_youtube_published_dates(news)
    orchestrator._fix_youtube_published_dates(news)
    assert fetch.call_count == 2
    with news.connect() as conn:
        assert (
            conn.exec_driver_sql("SELECT published_at FROM news_videos WHERE id = 'one'")
            .scalar_one()
            .isoformat()
            == "2026-01-02T03:04:05+00:00"
        )
        assert (
            conn.exec_driver_sql(
                "SELECT count(*) FROM news_videos WHERE tags IS NOT NULL"
            ).scalar_one()
            == 1
        )


def test_failed_second_batch_cannot_mark_the_date_repair_completed(news, monkeypatch):
    with news.begin() as conn:
        conn.exec_driver_sql("INSERT INTO news_videos (id) SELECT generate_series(1,51)::text")
    monkeypatch.setattr(
        config, "LyraSettings", lambda: SimpleNamespace(youtube_api_key="synthetic-value")
    )
    attempts = []

    def fake_fetch(url, params):
        batch = params["id"].split(",")
        attempts.append(len(batch))
        if len(attempts) == 2:
            raise RuntimeError("Unavailable")
        return _response({"items": [_video(vid, "2026-01-02T00:00:00Z") for vid in batch]})

    monkeypatch.setattr(http, "fetch_with_retry", fake_fetch)
    orchestrator._fix_youtube_published_dates(news)
    orchestrator._fix_youtube_published_dates(news)
    assert attempts == [50, 1, 50, 1]
    with news.connect() as conn:
        assert (
            conn.exec_driver_sql(
                "SELECT count(*) FROM news_videos WHERE published_at IS NOT NULL"
            ).scalar_one()
            == 51
        )
