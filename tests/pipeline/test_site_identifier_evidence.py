# SPDX-License-Identifier: AGPL-3.0-only
"""Radar types, their recorded source and the shared match rules. No network, model or database."""

from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from pipeline.database import UserContribution
from pipeline.lyra import radar_policy, site_identifier
from pipeline.lyra.config import LyraSettings
from pipeline.lyra.site_researcher import ResearchResult
from pipeline.normalizers.site_type import CANONICAL_TYPES
from pipeline.utils.text import normalize_name


@pytest.mark.parametrize(
    ("labels", "expected"),
    [
        (["temple"], "Temple"),
        (["archaeological site", "temple"], "Temple"),
        (["ruins", "archaeological site", "shrine"], "Sanctuary"),
        (["temple", "necropolis"], "Temple"),
        (["archaeological site", "human settlement"], "Archaeological site"),
        (["human settlement", "castle"], "Castle"),
        (["human settlement"], None),
        ([None, "cave"], "Cave"),
        ([None], None),
    ],
)
def test_the_type_is_the_most_specific_canonical_one_the_item_names(monkeypatch, labels, expected):
    qids = [f"Q{i}" for i in range(1, len(labels) + 1)]
    known = {qid: label for qid, label in zip(qids, labels, strict=True) if label}
    monkeypatch.setattr(site_identifier, "_fetch_qid_labels", lambda ids: known)
    found = site_identifier._resolve_site_type_from_p31(qids)
    assert found == expected
    assert found is None or found in CANONICAL_TYPES


def test_a_modern_date_is_cleared_for_rock_art_as_for_the_other_ancient_types():
    assert site_identifier._ANCIENT_TYPES <= set(CANONICAL_TYPES)
    found = UserContribution(name="Ur", site_type="Rock art", period_start=1901, period_name="x")
    site_identifier._validate_period_start(found)
    assert found.period_start is found.period_name is None


THUMB = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Ur.jpg/330px-Ur.jpg"


def _matched(monkeypatch, *, wikidata=None, labels=None, metadata=None, thumbnail=None):
    """Run the Wikidata path for Q1 and return the contribution."""
    entity = {
        "qid": "Q1",
        "wikipedia_title": "Ur",
        "wikipedia_url": "https://en.wikipedia.org/wiki/Ur",
        **(wikidata or {}),
    }
    summary = {"description": "Ur was a city of ancient Mesopotamia. " * 8}
    if thumbnail:
        summary["thumbnail_url"] = thumbnail
    monkeypatch.setattr(site_identifier, "_check_enwiki_sitelinks", lambda ids: {"Q1": True})
    monkeypatch.setattr(site_identifier, "_enrich_from_wikidata", lambda qid: entity)
    monkeypatch.setattr(site_identifier, "_fetch_qid_labels", lambda ids: labels or {})
    monkeypatch.setattr(site_identifier, "_fetch_wikipedia_summary", lambda title: summary)
    monkeypatch.setattr(
        site_identifier, "_extract_metadata_from_wikipedia", lambda *a, **k: metadata
    )
    found = UserContribution(name="Ur", source="lyra", status="pending")
    assert site_identifier._handle_wikidata_match(
        None, found, {}, [{"qid": "Q1", "label": "Ur"}], SimpleNamespace(model_identify=None)
    )
    return found


def test_each_field_names_the_source_its_value_came_from(monkeypatch):
    found = _matched(
        monkeypatch,
        wikidata={"instance_of": ["Q9"], "start_time": "-3800-00-00T00:00:00Z", "country": "Iraq"},
        labels={"Q9": "temple"},
        metadata={"period": "500 BC - 1 AD", "site_type": "tomb"},
    )
    assert (found.site_type, found.period_start) == ("Temple", -3800)
    sources = found.enrichment_data["field_sources"]
    from_item = ("wikidata_id", "country", "site_type", "period_start", "period_name")
    assert {sources[field] for field in from_item} == {"wikidata:Q1"}
    assert sources["description"] == sources["wikipedia_url"] == "wikipedia:Ur"


def test_an_unmapped_class_does_not_take_credit_for_the_article_s_type(monkeypatch):
    found = _matched(
        monkeypatch,
        wikidata={"instance_of": ["Q9"]},
        metadata={"period": "Unknown", "site_type": "settlement"},
    )
    assert found.site_type == "Settlement"
    assert found.enrichment_data["field_sources"]["site_type"] == "wikipedia:Ur"


def test_an_unreadable_date_does_not_take_credit_for_the_article_s_period(monkeypatch):
    found = _matched(
        monkeypatch,
        wikidata={"inception_time": "+0000-00-00T00:00:00Z"},
        metadata={"period": "500 BC - 1 AD", "site_type": "Unknown"},
    )
    assert found.period_start is not None
    sources = found.enrichment_data["field_sources"]
    assert sources["period_start"] == sources["period_name"] == "wikipedia:Ur"


@pytest.mark.parametrize(
    ("image", "origin"),
    [({"thumbnail_url": THUMB}, "wikidata:Q1"), ({}, "wikipedia:Ur")],
)
def test_the_item_s_image_stays_the_item_s_when_the_article_shows_the_same(
    monkeypatch, image, origin
):
    found = _matched(monkeypatch, wikidata=image, thumbnail=THUMB)
    assert found.thumbnail_url == THUMB
    assert found.enrichment_data["field_sources"]["thumbnail_url"] == origin


def test_a_failed_candidate_search_is_not_an_empty_one():
    session = MagicMock()
    session.execute.side_effect = RuntimeError("function word_similarity does not exist")
    with pytest.raises(RuntimeError, match="word_similarity"):
        site_identifier._fetch_db_candidates(session, "Stonehenge")


def _candidate(name_similarity, similarity=0.9, source="osm_historic", name="Match"):
    return {
        "site_id": "00000000-0000-0000-0000-000000000001",
        "name": name,
        "country": None,
        "source": source,
        "similarity": similarity,
        "matched_alias": "match",
        "name_similarity": name_similarity,
    }


SEARCH_PATHS = ["identified name", "original name", "alternative name"]


def _processed(monkeypatch, path, name, candidates):
    """Process a find where only the search on `path`, for `name`, returns `candidates`.

    The research returns `name` on every path: its prompt asks for the original name too.
    Returns the mocks for the match handling and the research step.
    """
    found = UserContribution(
        name=name if path != "alternative name" else "Garbled",
        status="pending",
        source="lyra",
        enrichment_data={"news_item_ids": [1]},
    )
    identified = {"original name": "Corrected"}.get(path, found.name)
    result = ResearchResult()
    result.pre_research = {"alternative_names": [name]}
    handle, research = Mock(return_value=True), Mock(return_value=result)
    monkeypatch.setattr(site_identifier, "_aggregate_facts", lambda *a: ([], [], []))
    monkeypatch.setattr(
        site_identifier,
        "_call_ai",
        lambda *a, **k: {"is_site": True, "site_name": identified, "confidence": "high"},
    )
    monkeypatch.setattr(
        site_identifier,
        "_fetch_db_candidates",
        lambda session, asked_name, threshold: candidates if asked_name == name else [],
    )
    monkeypatch.setattr(site_identifier, "_handle_db_match", handle)
    monkeypatch.setattr(site_identifier, "research_site", research)
    assert site_identifier._process_single(None, found, "", LyraSettings())
    return handle, research


@pytest.mark.parametrize("path", SEARCH_PATHS)
@pytest.mark.parametrize(
    ("name", "name_similarity", "same_site", "asked", "matched"),
    [
        ("Hattusa", 0.29, True, False, False),
        ("Hattusa", 0.3, False, True, False),
        ("Hattusa", 0.79, True, True, True),
        ("Hattusa", 0.8, False, False, True),
        ("Kis", 0.1, True, True, True),
        ("Kis", 1.0, False, True, False),
    ],
)
def test_every_search_path_shares_the_alias_guard(
    monkeypatch, path, name, name_similarity, same_site, asked, matched
):
    verify = Mock(return_value=same_site)
    monkeypatch.setattr(site_identifier, "_verify_alias_match", verify)
    handle, research = _processed(monkeypatch, path, name, [_candidate(name_similarity)])
    assert (verify.called, handle.called) == (asked, matched)
    assert [call.args[1] for call in verify.call_args_list] == [name] * asked
    # A rejected match goes on to the research, which is where alternative names come from.
    assert research.called is (path == "alternative name" or not matched)


@pytest.mark.parametrize("path", ["identified name", "original name"])
def test_a_refusal_stands_when_the_research_repeats_the_name(monkeypatch, path):
    verify = Mock(side_effect=[False, True])
    monkeypatch.setattr(site_identifier, "_verify_alias_match", verify)
    handle, research = _processed(monkeypatch, path, "Hattusa", [_candidate(0.5)])
    assert research.called
    assert (verify.call_count, handle.called) == (1, False)


@pytest.mark.parametrize("path", SEARCH_PATHS)
@pytest.mark.parametrize(
    ("second", "expected", "asked"),
    [
        (_candidate(0.9, 0.9, "ancient_nerds", "Curated"), "Curated", False),
        (_candidate(0.9, 0.8, name="Close"), "Close", True),
        (_candidate(0.9, 0.79, name="Far"), "Match", False),
    ],
)
def test_every_search_path_shares_the_candidate_preference(
    monkeypatch, path, second, expected, asked
):
    choose = Mock(return_value=second)
    monkeypatch.setattr(site_identifier, "_disambiguate_db_candidates", choose)
    handle, _ = _processed(monkeypatch, path, "Hattusa", [_candidate(0.9), second])
    assert handle.call_args.args[2]["name"] == expected
    assert choose.called is asked


@pytest.mark.parametrize(
    ("path", "expected"),
    [("identified name", "Match"), ("original name", "Match"), ("alternative name", "Curated")],
)
def test_which_candidate_a_confirmed_unclear_match_stands_for(monkeypatch, path, expected):
    monkeypatch.setattr(site_identifier, "_verify_alias_match", Mock(return_value=True))
    curated = _candidate(0.9, 0.9, "ancient_nerds", "Curated")
    handle, _ = _processed(monkeypatch, path, "Hattusa", [_candidate(0.5), curated])
    assert handle.call_args.args[2]["name"] == expected


@pytest.mark.parametrize(("setting", "floor"), [(50, 100), (100, 100), (120, 120)])
def test_a_setting_can_raise_the_publication_score_but_never_lower_it(monkeypatch, setting, floor):
    """Passed before the floor got its single definition too."""
    settings = LyraSettings(min_score_for_promotion=setting)
    session = MagicMock()
    session.__enter__.return_value = session
    ordered = session.query.return_value.filter.return_value.order_by.return_value
    ordered.all.return_value = []
    monkeypatch.setattr(site_identifier, "get_session", lambda: session)
    site_identifier._promote_ready(settings)
    asked = [
        str(rule.compile(compile_kwargs={"literal_binds": True}))
        for rule in session.query.return_value.filter.call_args.args
        if "score" in str(rule)
    ]
    assert asked == [f"user_contributions.score >= {floor}"]

    found = UserContribution(name="Ur", score=floor - 1, enrichment_data={})
    session.reset_mock()
    site_identifier._maybe_promote(session, found, "Ur", settings)
    session.execute.assert_not_called()
    below = radar_policy.automatic_eligibility(vars(found), duplicate=False, threshold=setting)
    assert "score" in below
    found.score = floor
    reached = radar_policy.automatic_eligibility(vars(found), duplicate=False, threshold=setting)
    assert "score" not in reached


@pytest.mark.parametrize(
    "name", ["Ake (Yucatan)", "Ake [Mexico]", "Ake (a) and [b] Tepe", "Gate (East", "Ake"]
)
def test_the_search_drops_the_same_remarks_as_the_shared_name_rule(monkeypatch, name):
    monkeypatch.setattr(site_identifier, "_name_key", lambda session, kept: kept)
    kept = site_identifier._fuzzy_key(None, name)
    plain = normalize_name(kept, remove_parentheses=False, remove_brackets=False)
    assert plain == normalize_name(name)
