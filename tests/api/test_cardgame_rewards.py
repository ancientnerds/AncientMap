# SPDX-License-Identifier: AGPL-3.0-only
"""Reward paths must distinguish deleted sites, new players and existing cards."""

import uuid
from types import SimpleNamespace

import pytest

from api.cardgame import packs, quiz, rewards
from api.cardgame.constants import PACK_PRICES, QUIZ_XP_PER_CORRECT
from api.cardgame.models import CardCollection, CardPlayerStats, CardStats
from tests.fake_sql import OrmSession


def _player():
    return SimpleNamespace(
        id=uuid.uuid4(), credits=PACK_PRICES["common"]["cost"], reserved_credits=0
    )


def test_owned_ids_omit_deleted_sites_without_losing_starter_history():
    card = uuid.uuid4()
    session = OrmSession([[(None,), (card,)], [(None,)]])
    player = _player()
    assert rewards.owned_site_ids(session, player.id) == {card}
    assert rewards.has_claimed_starter(session, player.id)


def test_pack_never_passes_deleted_sites_to_not_in(monkeypatch):
    player = _player()
    draws = [[CardStats(site_id=uuid.uuid4())] for _ in PACK_PRICES["common"]["guarantees"]]
    session = OrmSession([[player], [(None,), (uuid.uuid4(),)], *draws])
    monkeypatch.setattr(packs, "_card_to_dict", lambda s, c: {"site_id": str(c.site_id)})
    monkeypatch.setattr(packs, "_weighted_rarity_roll", lambda _: 1)
    packs.open_pack(session, player, "common")
    draws = [sql for sql in session.sql if "FROM card_stats" in sql]
    assert draws and all("NOT IN" in sql and "NULL" not in sql for sql in draws)


@pytest.mark.parametrize("perfect", [False, True])
def test_a_first_quiz_earns_xp_before_player_stats_have_been_inserted(monkeypatch, perfect):
    player = _player()
    row = SimpleNamespace(
        id=uuid.uuid4(),
        user_id=player.id,
        score=None,
        answers_key=["England", "Peru"],
        explanations=["Stonehenge", "Machu Picchu"],
    )
    card = CardStats(site_id=uuid.uuid4())
    session = OrmSession([[row], [row], [player], [], [(None,)], [card]])
    monkeypatch.setattr(packs, "_card_to_dict", lambda s, c: {"site_id": str(c.site_id)})
    result = quiz.submit_quiz_answers(
        session, player, str(row.id), ["England", "Peru" if perfect else "Chile"]
    )
    (stats,) = [r for r in session.added if isinstance(r, CardPlayerStats)]
    assert stats.xp == result["score"] * QUIZ_XP_PER_CORRECT
    assert stats.total_cards == int(perfect)
    if perfect:
        assert result["rewards"]["bonus_card"]["site_id"] == str(card.site_id)
        assert all("NOT IN (NULL)" not in sql for sql in session.sql)


def test_daily_does_not_insert_an_owned_card_when_no_new_card_remains(monkeypatch):
    player = _player()
    stats = CardPlayerStats(user_id=player.id, total_cards=1)
    owned = CardStats(site_id=uuid.uuid4())
    # A pack can draw the duplicate for evolution. A daily must not insert it twice.
    session = OrmSession([[player], [stats], [(owned.site_id,)], [], [owned]])
    monkeypatch.setattr(packs, "_card_to_dict", lambda s, c: {"site_id": str(c.site_id)})
    rewards.claim_daily(session, player)
    assert stats.total_cards == 1
    assert not any(isinstance(row, CardCollection) for row in session.added)
