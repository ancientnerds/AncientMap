# SPDX-License-Identifier: AGPL-3.0-only
"""Quiz draws use valid PostgreSQL queries and only consume playable attempts."""

import random
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from api.cardgame import quiz, routes
from api.cardgame.constants import QUIZ_QUESTIONS_PER_SESSION
from tests.fake_sql import OrmSession


def test_placeholder_cards_cannot_enter_the_draw_pool():
    session = OrmSession()
    quiz._generate_category_question(session, random.Random(1))  # noqa: S311
    assert "card_stats.rarity_tier" in session.sql[0].split("WHERE", 1)[1]


def test_placeholder_has_no_public_stats(monkeypatch):
    from contextlib import nullcontext

    sid = uuid.uuid4()
    session = OrmSession([[SimpleNamespace(site_id=sid, rarity_tier=0)], []])
    monkeypatch.setattr(routes, "get_session", lambda: nullcontext(session))
    with pytest.raises(HTTPException) as exc:
        routes.get_card_stats(str(sid))
    assert exc.value.status_code == 404


@pytest.mark.parametrize(
    ("generator", "field"),
    [(quiz._generate_country_question, "country"), (quiz._generate_period_question, "period_name")],
)
def test_wrong_answers_are_distinct_before_sampling(generator, field):
    site = SimpleNamespace(name="Giza", **{field: "correct"})
    session = OrmSession([[(None, site)], [("first",), ("second",), ("third",)]])
    question = generator(session, random.Random(1))  # noqa: S311 - quiz shuffling
    assert set(question["choices"]) == {"correct", "first", "second", "third"}
    sql = " ".join(session.sql[1].split())
    # PostgreSQL rejects SELECT DISTINCT column ORDER BY random(). Adding random()
    # to the projection would defeat uniqueness, so group before drawing instead.
    assert f"GROUP BY unified_sites.{field} ORDER BY random() LIMIT 3" in sql
    assert "correct" in sql


@pytest.mark.parametrize("available", [0, QUIZ_QUESTIONS_PER_SESSION - 1])
def test_an_incomplete_quiz_does_not_spend_a_daily_attempt(monkeypatch, available):
    def generate(_session, _rng):
        nonlocal available
        if not available:
            return None
        available -= 1
        return {
            "type": "country",
            "question": "Where is Giza?",
            "choices": ["Egypt", "Peru"],
            "correct": "Egypt",
            "explanation": "Giza is in Egypt.",
        }

    monkeypatch.setattr(quiz, "_GENERATORS", [generate])
    session = OrmSession()
    with pytest.raises(RuntimeError, match="quiz questions"):
        quiz.generate_quiz(session, uuid.uuid4())
    assert not session.added
