# SPDX-License-Identifier: AGPL-3.0-only
"""A pending challenge does not reserve a player's deck or its cards."""

import asyncio
import uuid
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

import pipeline.database
from api.cardgame import battle, expedition, routes
from api.cardgame.discord_commands import DuelView
from api.cardgame.models import CardBattle, CardDeck, CardStats
from tests.fake_sql import OrmSession


class DeckSession(OrmSession):
    """Queue each model independently so that checks may run in either order."""

    def __init__(self):
        super().__init__()
        self.players = [
            SimpleNamespace(id=uuid.uuid4(), credits=100, reserved_credits=0) for _ in range(2)
        ]
        self.battle = CardBattle(
            id=uuid.uuid4(),
            challenger_id=self.players[0].id,
            defender_id=self.players[1].id,
            stake_credits=20,
            status="pending",
        )
        self.decks = [
            CardDeck(
                user_id=p.id,
                card_ids=[str(uuid.uuid4()) for _ in range(5)],
                commander_empire_id="roman",
            )
            for p in self.players
        ]
        self.cards = {
            cid: CardStats(site_id=uuid.UUID(cid)) for deck in self.decks for cid in deck.card_ids
        }
        self.progress = SimpleNamespace(current_stage=0, completed=False, last_stage_played_at=None)

    def get(self, model, key, *, with_for_update=False):
        if model is CardBattle:
            assert with_for_update
            assert key == self.battle.id
            return self.battle
        assert model is CardStats
        return self.cards.get(str(key))

    def next_rows(self):
        sql = self.sql[-1]
        if "FROM discord_users" in sql:
            return [p for p in self.players if str(p.id) in sql]
        if "FROM card_decks" in sql:
            return [d for d in self.decks if str(d.user_id) in sql]
        if "FROM card_stats" in sql:
            return [card for cid, card in reversed(self.cards.items()) if cid in sql]
        if "FROM expedition_progress" in sql:
            return [self.progress]
        raise AssertionError(sql)


def _accept(monkeypatch, db):
    monkeypatch.setattr(pipeline.database, "get_session", lambda: nullcontext(db))
    interaction = SimpleNamespace(
        user=SimpleNamespace(id=2),
        response=AsyncMock(),
        followup=AsyncMock(),
        message=AsyncMock(),
    )

    async def click():
        view = DuelView(str(db.battle.id), "1", "2")
        await view.accept_button.callback(interaction)
        return view

    return asyncio.run(click()), interaction


@pytest.mark.parametrize("side", [0, 1], ids=["challenger", "defender"])
@pytest.mark.parametrize("change", ["deleted", "shortened", "missing_card", "invalid_id"])
def test_accept_rechecks_both_decks_before_taking_a_stake(monkeypatch, side, change):
    db = DeckSession()
    ids = db.decks[side].card_ids
    if change == "deleted":
        db.decks.pop(side)
    elif change == "shortened":
        ids.pop()
    elif change == "invalid_id":
        ids[0] = "None"  # legacy deck saved with an orphaned collection row
    else:
        del db.cards[ids[0]]
    resolve = Mock(return_value={"rounds": []})
    monkeypatch.setattr(battle, "resolve_battle", resolve)
    view, click = _accept(monkeypatch, db)

    assert db.battle.status == "cancelled"
    assert view.is_finished()
    assert "deck" in click.followup.send.await_args.args[0].lower()
    assert [p.credits for p in db.players] == [100, 100]
    assert not db.added
    resolve.assert_not_called()


def test_friendly_duel_keeps_saved_card_order_and_commanders(monkeypatch):
    db = DeckSession()
    db.battle.stake_credits = 0
    resolve = Mock(return_value={"rounds": []})
    apply = Mock()
    monkeypatch.setattr(battle, "resolve_battle", resolve)
    monkeypatch.setattr(battle, "apply_battle_result", apply)
    monkeypatch.setattr("api.cardgame.discord_commands._build_result_embed", lambda *args: "result")
    _, click = _accept(monkeypatch, db)
    resolve.assert_called_once_with(
        *[[db.cards[cid] for cid in d.card_ids] for d in db.decks],
        str(db.battle.id),
        challenger_commander="roman",
        defender_commander="roman",
    )
    apply.assert_called_once_with(db, db.battle, resolve.return_value, *db.players)
    click.followup.send.assert_awaited_once_with(embed="result")


def test_expedition_does_not_consume_a_turn_with_a_missing_card(monkeypatch):
    db = DeckSession()
    del db.cards[db.decks[0].card_ids[-1]]
    monkeypatch.setattr(expedition, "_build_npc_deck", lambda *_args: list(db.cards.values()))
    resolve = Mock(return_value={"winner": "defender"})
    monkeypatch.setattr(battle, "resolve_battle", resolve)
    with pytest.raises(ValueError, match="deck"):
        expedition.play_expedition_stage(db, db.players[0], "nile_valley")
    assert db.progress.last_stage_played_at is None
    resolve.assert_not_called()


@pytest.mark.parametrize("create", [True, False])
def test_an_orphaned_collection_row_cannot_be_saved_as_a_card(monkeypatch, create):
    player = SimpleNamespace(id=uuid.uuid4())
    deck = CardDeck(id=uuid.uuid4(), user_id=player.id, card_ids=[])
    session = OrmSession([[player if create else deck], [(None,)]])
    monkeypatch.setattr(routes, "get_session", lambda: nullcontext(session))
    data = routes.DeckCreateRequest(name="Test", card_ids=["None"])
    with pytest.raises(HTTPException) as exc:
        if create:
            routes.create_or_update_deck(data, player)
        else:
            routes.update_deck(str(deck.id), data, player)
    assert exc.value.status_code == 400
    assert deck.card_ids == []
    assert not session.added
