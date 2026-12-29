"""get_site_stats() is the one place that counts unified_sites; /api/stats and
the landing route both read it. DB-less: the session is a fake."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from sqlalchemy.exc import NoResultFound

from api.services.site_stats import get_site_stats
from tests.fake_sql import RecordingSession


def test_get_site_stats_counts_by_source_and_curated_countries_in_two_queries():
    """The total is the sum of the per-source counts: one scan of unified_sites,
    not two (TTFB audit 2026-10-20). Verify exactly two queries."""
    session = RecordingSession(
        {
            "GROUP BY source_id": [("list_inscriptions", 509_181), ("ancient_nerds", 5_004)],
            "COUNT(DISTINCT country)": [(98,)],
        }
    )
    with (
        patch("api.services.site_stats.cache_get", return_value=None),
        patch("api.services.site_stats.cache_set") as cache_set,
        patch("api.services.site_stats.get_session", return_value=session),
    ):
        stats = get_site_stats()

    assert stats == {
        "total_sites": 514_185,
        "by_source": {"list_inscriptions": 509_181, "ancient_nerds": 5_004},
        "curated_countries": 98,
    }
    assert len(session.statements()) == 2
    assert cache_set.call_args.kwargs["ttl"] == 300


def test_get_site_stats_rejects_an_absent_count_instead_of_caching_zero():
    with (
        patch("api.services.site_stats.cache_get", return_value=None),
        patch("api.services.site_stats.cache_set") as cache_set,
        patch("api.services.site_stats.get_session", return_value=RecordingSession()),
        pytest.raises(NoResultFound),
    ):
        get_site_stats()
    cache_set.assert_not_called()


def test_get_site_stats_returns_the_cached_dict_untouched():
    with patch("api.services.site_stats.cache_get", return_value={"total_sites": 1}):
        assert get_site_stats() == {"total_sites": 1}
