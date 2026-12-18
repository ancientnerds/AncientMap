# SPDX-License-Identifier: AGPL-3.0-only
"""Auto-promote gate: score 100 + high AI confidence required, then the scope rule D58."""

from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from pipeline.database import UserContribution
from pipeline.lyra.config import LyraSettings
from pipeline.lyra.site_identifier import _maybe_promote


def _contribution(score=100, confidence="high", lat=37.0, lon=38.0, **fields):
    c = UserContribution(name="Test Site", source="lyra")
    c.score = score
    c.lat = lat
    c.lon = lon
    for key, value in fields.items():
        setattr(c, key, value)
    c.enrichment_data = {"identification": {"confidence": confidence}}
    return c


def test_default_promotion_threshold_is_100():
    assert LyraSettings().min_score_for_promotion == 100


@pytest.mark.parametrize(
    ("fields", "allowed"),
    [
        ({}, True),
        ({"post_text": None}, False),
        ({"significance": None}, False),
        ({"significance": 1}, False),
        ({"news_category": "speculative", "speculative_tag": None}, False),
        ({"news_category": "unverified"}, False),
        ({"speculative_tag": "alternative"}, False),
        ({"radar_verified": False}, False),
        ({"timestamp_seconds": None}, False),
        ({"timestamp_seconds": -1}, False),
    ],
)
def test_auto_publication_only_counts_a_visible_non_speculative_citation(fields, allowed):
    from pipeline.database import NewsItem
    from pipeline.lyra.site_identifier import _citable

    record = {
        "post_text": "story",
        "significance": 2,
        "timestamp_seconds": 0,
        "news_category": "general",
        "radar_verified": True,
    }
    assert _citable(NewsItem(**{**record, **fields})) is allowed


def test_cache_refresh_runs_only_after_publication_commits(monkeypatch):
    from contextlib import contextmanager

    from pipeline.lyra import site_identifier as si

    events = []
    session = MagicMock()
    session.query.return_value.filter.return_value.order_by.return_value.all.return_value = [
        _verified()
    ]

    @contextmanager
    def transaction():
        yield session
        events.append("commit")

    def promote(_, c, *_args):
        c.promoted_site_id = uuid4()

    monkeypatch.setattr(si, "get_session", transaction)
    monkeypatch.setattr(si, "_maybe_promote", promote)
    monkeypatch.setattr(si, "_refresh_publication_caches", lambda: events.append("refresh"))
    si._promote_ready(LyraSettings())
    assert events == ["commit", "refresh"]


@patch("pipeline.lyra.site_identifier.label_scope")
def test_below_threshold_returns_early(mock_scope):
    session = MagicMock()
    settings = LyraSettings()
    _maybe_promote(session, _contribution(score=99), "Test Site", settings)
    mock_scope.assert_not_called()


@patch("pipeline.lyra.site_identifier.label_scope")
def test_medium_confidence_returns_early(mock_scope):
    session = MagicMock()
    settings = LyraSettings()
    _maybe_promote(session, _contribution(confidence="medium"), "Test Site", settings)
    mock_scope.assert_not_called()


@patch("pipeline.lyra.site_identifier.label_scope")
def test_missing_confidence_returns_early(mock_scope):
    session = MagicMock()
    settings = LyraSettings()
    contribution = _contribution()
    contribution.enrichment_data = {}
    _maybe_promote(session, contribution, "Test Site", settings)
    mock_scope.assert_not_called()


@patch("pipeline.lyra.site_identifier.label_scope", return_value="out_of_scope")
def test_high_confidence_and_score_100_proceeds_to_the_scope_rule(mock_scope):
    session = MagicMock()
    settings = LyraSettings()
    _maybe_promote(session, _contribution(wikidata_id="Q5"), "Test Site", settings)
    mock_scope.assert_called_once()
    assert mock_scope.call_args.args[1] == ("Q5",)


@patch("pipeline.lyra.site_identifier._promote_to_unified_sites")
@patch("pipeline.lyra.site_identifier._check_spatial_an_match", return_value=None)
@patch("pipeline.lyra.radar_policy.lookup_country", return_value=None)
class TestTheScopeRuleAtPromotion:
    """D58 at Lyra's auto-promotion: a borderline record waits for the founder, a Viking subject is
    out by its item, a non-European site of 500-1500 is promoted."""

    def promote(self, contribution):
        _maybe_promote(MagicMock(), contribution, "Test Site", LyraSettings())

    def test_a_crusader_castle_s_date_in_syria_waits_for_the_founder(
        self, _lookup, _match, promote
    ):
        c = _contribution(lat=34.76, lon=36.29, country="Syria", period_start=1142)
        self.promote(c)
        promote.assert_not_called()
        assert c.enrichment_status != "promoted"

    def test_a_norse_farm_in_greenland_waits_for_the_founder(self, _lookup, _match, promote):
        c = _contribution(lat=61.16, lon=-45.43, country="Greenland", period_start=1100)
        self.promote(c)
        promote.assert_not_called()

    def test_l_anse_aux_meadows_is_never_promoted(self, _lookup, _match, promote):
        c = _contribution(
            lat=51.60, lon=-55.53, country="Canada", period_start=1000, wikidata_id="Q189113"
        )
        self.promote(c)
        promote.assert_not_called()

    def test_a_site_of_europe_after_500_is_never_promoted(self, _lookup, _match, promote):
        c = _contribution(lat=51.56, lon=15.52, country="Poland", period_start=1000)
        self.promote(c)
        promote.assert_not_called()

    def test_prambanan_needs_verified_sources_even_when_in_scope(self, _lookup, _match, promote):
        promote.return_value = None
        c = _contribution(lat=-7.75, lon=110.49, country="Indonesia", period_start=850)
        self.promote(c)
        promote.assert_not_called()


def _verified():
    from pipeline.lyra.radar_policy import review_fingerprint

    c = _contribution(
        id=uuid4(),
        lat=-7.75,
        lon=110.49,
        country="Indonesia",
        period_start=850,
        period_name="Medieval",
        site_type="Temple",
        wikidata_id="Q123",
        wikipedia_url="https://en.wikipedia.org/wiki/Test",
        thumbnail_url="https://example.org/a",
        description="A sufficiently long archaeological description of this archaeological site.",
        status="pending",
        enrichment_status="enriched",
    )
    c.enrichment_data.update(
        news_item_ids=[1], identification={"confidence": "high", "is_site": True}
    )
    c.enrichment_data["verified_sources"] = [
        {
            "kind": "register",
            "url": "https://example.org/1",
            "origin_id": "registry-1",
            "verified": True,
            "reliable": True,
            "verified_by": "reviewer",
            "locator": "item 1",
            "review_fingerprint": review_fingerprint(vars(c)),
        }
    ]
    return c


def test_location_conflict_is_never_silently_repaired(monkeypatch):
    from pipeline.lyra import radar_policy as policy

    monkeypatch.setattr(policy, "lookup_country", lambda *_: "Italy")
    monkeypatch.setattr("pipeline.lyra.site_identifier._check_spatial_an_match", lambda *_: None)
    c = _verified()
    assert "location_conflict" in policy.automatic_eligibility(vars(c), duplicate=False)
    with patch("pipeline.lyra.site_identifier._promote_to_unified_sites") as promote:
        _maybe_promote(MagicMock(), c, c.name, LyraSettings())
        promote.assert_not_called()
    assert c.country == "Indonesia"


def test_independence_is_by_origin_and_verified_version(monkeypatch):
    from pipeline.lyra import radar_policy as policy

    monkeypatch.setattr(policy, "lookup_country", lambda *_: "Indonesia")
    c = _verified()

    def blockers():
        return policy.automatic_eligibility(vars(c), duplicate=False)

    assert blockers() == ()
    src = c.enrichment_data["verified_sources"]
    src[0]["kind"] = "video"
    src.append({**src[0], "url": "https://elsewhere.org/reupload"})
    assert "sources" in blockers()
    src[1]["origin_id"] = "report-2"
    assert blockers() == ()
    src[1]["reliable"] = False
    assert "sources" in blockers()
    src[1]["reliable"] = True
    c.lon = 111.0
    assert "sources" in blockers()


@pytest.mark.parametrize("missing", ["period_start", "period_name"])
def test_score_does_not_replace_actual_period_fields(missing, monkeypatch):
    from pipeline.lyra import radar_policy as policy

    monkeypatch.setattr(policy, "lookup_country", lambda *_: "Indonesia")
    c = _verified()
    setattr(c, missing, None)
    assert "incomplete" in policy.automatic_eligibility(vars(c), duplicate=False)


def test_duplicate_ids_include_aliases_and_shared_qids():
    from pipeline.lyra.radar_policy import duplicate_ids

    assert duplicate_ids(
        [
            {"id": 1, "name": "Agora", "aliases": ["Ephesós"]},
            {"id": 2, "corrected_name": "Ephesos"},
            {"id": 3, "wikidata_qid": "Q15"},
            {"id": 4, "wikidata_id": "q15"},
            {"id": 5, "name": "Other", "aliases": ["Other"]},
        ]
    ) == {"1", "2", "3", "4"}


def test_duplicate_groups_connect_name_and_identifier_without_repeated_cases():
    from pipeline.lyra.radar_policy import duplicate_groups

    rows = [
        {"id": 1, "name": "Agora"},
        {"id": 2, "aliases": ["Agóra"], "wikidata_id": "Q1"},
        {"id": 3, "wikidata_qid": "Q1"},
        {"id": 4, "name": "Other"},
        {"id": 5, "resolved_label": "Other"},
        {"id": 6, "name": "Unique"},
    ]
    assert duplicate_groups(reversed(rows)) == [{"1", "2", "3"}, {"4", "5"}]


def test_country_aliases_and_unknown_boundaries(monkeypatch):
    from pipeline.lyra import radar_policy as policy

    monkeypatch.setattr(policy, "lookup_country", lambda *_: "Türkiye")
    assert policy.location_verified(38, 35, "Turkey")
    assert policy.location_conflict(float("nan"), 35, "Turkey")
    monkeypatch.setattr(policy, "lookup_country", MagicMock(side_effect=FileNotFoundError))
    assert not policy.location_conflict(38, 35, "Turkey")
    assert not policy.location_verified(38, 35, "Turkey")
    assert policy.within_10km(0, 179.99, 0, -179.99)
    assert not policy.within_10km(0, 179.9, 0, -179.9)


@pytest.mark.parametrize("held", [True, False])
def test_current_reviewed_record_is_promoted_once_unless_on_hold(monkeypatch, held):
    from pipeline.lyra import radar_policy as policy
    from pipeline.lyra import site_identifier as si

    monkeypatch.setattr(policy, "lookup_country", lambda *_: "Indonesia")
    c, session, public_id = _verified(), MagicMock(), uuid4()
    session.execute.return_value.scalar_one.return_value = held
    promote = MagicMock(return_value=public_id)
    monkeypatch.setattr(si, "_promote_to_unified_sites", promote)
    monkeypatch.setattr(si, "_check_spatial_an_match", lambda *_: None)
    monkeypatch.setattr(si, "_match_site_ids", lambda *_: set())
    for _ in range(2):
        _maybe_promote(session, c, c.name, LyraSettings())
    assert c.promoted_site_id == (None if held else public_id)
    assert promote.call_count == (0 if held else 1)
    mirror = [
        call
        for call in session.execute.call_args_list
        if "UPDATE site_proposals" in str(call.args[0])
    ]
    assert len(mirror) == (0 if held else 1)
    assert any(
        "radar_location_holds" in str(call.args[0]) for call in session.execute.call_args_list
    )
