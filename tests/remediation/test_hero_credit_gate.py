# SPDX-License-Identifier: AGPL-3.0-only
"""D49 release checks use the existing gallery and judgments, never a new search."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "remediation"))

from served_image import hero_credit_gate as gate  # noqa: E402
from served_image import hero_moves as moves  # noqa: E402

SITE = "11111111-1111-4111-8111-111111111111"
ENTRY = {
    "site_id": SITE,
    "name": "Test",
    "country": "Greece",
    "topic": "hero-credit-missing",
    "state": "open",
    "source": "production",
    "reason": "hero hero.webp (CC BY 4.0) lacks author",
}


def image(number=1, **overrides):
    return {
        "id": number,
        "site_id": SITE,
        "name": "Test",
        "country": "Greece",
        "thumbnail_url": "/data/hero.webp",
        "filename": "hero.webp" if number == 1 else f"{number}.webp",
        "is_hero": number == 1,
        "is_excluded": False,
        "is_lead": False,
        "sort_order": number,
        "title": f"Image{number}.jpg",
        "original_url": f"https://upload.wikimedia.org/wikipedia/commons/a/ab/Image{number}.jpg",
        "license": "CC BY 4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0",
        "width": 2000,
        "height": 1200,
        "author": None if number == 1 else "Example",
        **overrides,
    }


def check(number, **overrides):
    return moves.Check(
        SITE,
        f"Image{number}.jpg",
        overrides.pop("verdict", "depicts"),
        "CHECK.jsonl",
        "served-check",
        "check-01",
        "test",
        **overrides,
    )


def test_credited_size_matches_are_not_automatically_replacements():
    rows = [
        image(),
        image(2),
        image(3, is_excluded=True),
        image(4, width=900),
        image(5, author=None),
    ]
    report = gate.assess([ENTRY], rows, {2: check(2)}, {})
    assert report["gate"] == "hold"
    item = report["sites"][0]
    assert item["size_credit_matches"] == [2]
    assert item["decision"] == "no_verified_pick"
    assert item["candidate"] is None


def test_correct_pick_still_needs_review_and_vetoes_win():
    rows = [image(), image(2)]
    checks = {2: check(2, picked=True)}
    report = gate.assess([ENTRY], rows, checks, {})
    assert report["gate"] == "hold"
    assert report["sites"][0]["decision"] == "review_required"
    assert report["sites"][0]["candidate"] == 2
    vetoed = gate.assess([ENTRY], rows, checks, {SITE: {2: "replica"}})
    assert vetoed["sites"][0]["candidate"] is None
    assert vetoed["sites"][0]["decision"] == "no_verified_pick"


def test_prior_wrong_site_judgment_stops_the_swap_even_with_an_alternative():
    report = gate.assess(
        [ENTRY],
        [image(), image(2)],
        {
            1: check(1, verdict="other_site"),
            2: check(2, picked=True),
        },
        {},
    )
    assert report["sites"][0]["decision"] == "other_site"
    assert report["sites"][0]["candidate"] is None


def test_no_alternative_and_population_drift_stay_on_hold():
    report = gate.assess([ENTRY], [image()], {}, {})
    assert report["sites"][0]["decision"] == "no_alternative"
    for rows in ([], [image(filename="changed.webp")], [image(), image(2, is_hero=True)]):
        report = gate.assess([ENTRY], rows, {}, {})
        assert report["gate"] == "hold"
        assert report["sites"][0]["decision"] == "recheck"
    with pytest.raises(ValueError):
        gate.assess([], [], {}, {})
    with pytest.raises(ValueError):
        gate.assess([ENTRY, ENTRY], [], {}, {})


def test_an_actual_credit_repair_clears_the_issue():
    report = gate.assess([ENTRY], [image(author="Recovered")], {}, {})
    assert report["gate"] == "clear"
    assert report["sites"][0]["missing"] == []


def test_reader_is_read_only_scoped_and_rejects_bad_ids():
    sql = gate.query([ENTRY])
    assert "BEGIN READ ONLY" in sql and "ROLLBACK" in sql
    assert "u.source_id = 'ancient_nerds'" in sql
    assert "u.scope_status IS DISTINCT FROM 'retired'" in sql
    assert SITE in sql
    with pytest.raises(ValueError):
        gate.query([dict(ENTRY, site_id="no-id")])
