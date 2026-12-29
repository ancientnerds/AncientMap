# SPDX-License-Identifier: AGPL-3.0-only
"""Committed card rewards and PostgreSQL draw queries in the private test cluster."""

import asyncio
import random
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
import pytest
from sqlalchemy import Column, LargeBinary, MetaData, Table, func, text
from sqlalchemy import event as sql_event
from sqlalchemy.orm import sessionmaker

import pipeline.database as db
from api.cardgame import achievements, battle, expedition, lyra_duel, packs, quiz, rewards, routes
from api.cardgame import discord_commands as dc
from api.cardgame.constants import DAILY_CREDITS, EXPEDITION_WIN_CREDITS, LYRA_TIERS, PACK_PRICES
from api.cardgame.models import (
    Achievement,
    CardBattle,
    CardCollection,
    CardDeck,
    CardPackLog,
    CardPlayerStats,
    CardStats,
    EmpireCollection,
    ExpeditionProgress,
    LyraBattle,
    QuizSession,
    UserAchievement,
)
from api.routes import interactions

pytestmark = pytest.mark.integration


@pytest.fixture
def game(pg_engine, monkeypatch):
    # No PostGIS in the isolated cluster. Cards read no coordinates. Keep the
    # eager site's projection, with its unused geometry NULL in every fixture.
    sites = Table(
        "unified_sites",
        MetaData(),
        *[
            Column(c.name, LargeBinary if c.name == "geom" else c.type, primary_key=c.primary_key)
            for c in db.UnifiedSite.__table__.columns
        ],
    )
    sites.create(pg_engine)
    with pg_engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE FUNCTION st_asewkb(bytea) RETURNS bytea LANGUAGE SQL STRICT AS 'SELECT $1'"
        )
    models = [
        db.DiscordUser,
        db.CreditGrant,
        db.SiteBookmark,
        db.SiteLike,
        db.ResearchRequest,
        Achievement,
        UserAchievement,
        CardBattle,
        CardCollection,
        CardDeck,
        CardPackLog,
        CardPlayerStats,
        CardStats,
        EmpireCollection,
        ExpeditionProgress,
        LyraBattle,
        QuizSession,
    ]
    db.Base.metadata.create_all(pg_engine, tables=[model.__table__ for model in models])
    factory = sessionmaker(bind=pg_engine, autoflush=db.SessionLocal.kw["autoflush"])
    monkeypatch.setattr(db, "SessionLocal", factory)
    monkeypatch.setattr(packs, "_weighted_rarity_roll", lambda tier: tier)
    with db.get_session() as session:
        achievements.seed_achievements(session)
    return sites


def _player(session, *, credits=0):
    uid = uuid.uuid4()
    session.add(
        db.DiscordUser(id=uid, username="Player", discord_id=str(uid.int)[:18], credits=credits)
    )
    session.flush()
    return uid


def _cards(session, sites, *tiers):
    ids = []
    for i, tier in enumerate(tiers):
        cid = uuid.uuid4()
        ids.append(cid)
        session.execute(
            sites.insert().values(
                id=cid, name=f"Site {i}", country=f"Country {i % 4}", period_name=f"Period {i % 4}"
            )
        )
        session.add(
            CardStats(
                site_id=cid,
                antiquity=1,
                fortification=1,
                cultural_influence=1,
                mystery=1,
                legacy=1,
                total_power=5,
                rarity_score=1,
                rarity_tier=tier,
                category_group="Other",
                civilization="Egypt",
            )
        )
    session.flush()
    return ids


def _balance(session, uid, start, earned):
    player = session.get(db.DiscordUser, uid)
    granted = session.query(func.sum(db.CreditGrant.amount)).filter_by(user_id=uid).scalar()
    assert player.credits == start + earned
    assert granted == earned


@pytest.mark.parametrize(
    "generate", [quiz._generate_period_question, quiz._generate_country_question]
)
def test_postgres_draws_three_different_wrong_answers(game, generate):
    with db.get_session() as session:
        _cards(session, game, 1, 1, 1, 1, 1)
        question = generate(session, random.Random(1))  # noqa: S311
    assert len(set(question["choices"])) == 4
    assert question["correct"] in question["choices"]


@pytest.mark.parametrize("start", [0, 10000])
def test_weekly_pack_is_free_and_keeps_the_daily_grant(game, start):
    with db.get_session() as session:
        uid = _player(session, credits=start)
        _cards(session, game, 1, 1, 1, 2)
        session.add(
            CardPlayerStats(
                user_id=uid, daily_streak=6, last_daily=datetime.now(UTC) - timedelta(days=1)
            )
        )
    with db.get_session() as session:
        result = rewards.claim_daily(session, session.get(db.DiscordUser, uid))
    with db.get_session() as session:
        _balance(session, uid, start, DAILY_CREDITS)
        stats = session.get(CardPlayerStats, uid)
        assert result["daily_streak"] == stats.daily_streak == 7
        assert stats.packs_opened == 1
        assert (
            stats.total_cards == session.query(CardCollection).filter_by(user_id=uid).count() == 4
        )


@pytest.mark.parametrize("mode", ["lyra", "expedition"])
def test_winning_a_pack_keeps_the_battle_reward(game, monkeypatch, mode):
    with db.get_session() as session:
        uid = _player(session)
        ids = _cards(session, game, 3, 3, 3, 3, 3, 2, 2, 1, 1)
        session.add(CardPlayerStats(user_id=uid, total_cards=5))
        for cid in ids[:5]:
            session.add(CardCollection(user_id=uid, site_id=cid, acquired_via="starter"))
        session.add(
            CardDeck(user_id=uid, name="Main", is_active=True, card_ids=list(map(str, ids[:5])))
        )
        session.add(ExpeditionProgress(user_id=uid, expedition_id="nile_valley", current_stage=4))
    victory = {
        "winner": "challenger",
        "challenger_wins": 5,
        "defender_wins": 0,
        "rounds": [],
        "challenger_synergies": [],
        "defender_synergies": [],
    }
    monkeypatch.setattr(battle, "resolve_battle", lambda *a, **k: victory)
    with db.get_session() as session:
        player = session.get(db.DiscordUser, uid)
        if mode == "lyra":
            result = lyra_duel.resolve_lyra_duel(session, player, 3)
            expected = LYRA_TIERS[3]["win_credits"]
        else:
            result = expedition.play_expedition_stage(session, player, "nile_valley")
            expected = EXPEDITION_WIN_CREDITS
    assert result["player_won"]
    with db.get_session() as session:
        _balance(session, uid, 0, expected)
        assert session.get(CardPlayerStats, uid).packs_opened == 1


def test_duplicates_inside_one_pack_evolve_only_the_first_card(game):
    price = PACK_PRICES["common"]["cost"]
    with db.get_session() as session:
        uid = _player(session, credits=price)
        _cards(session, game, 1)
    with db.get_session() as session:
        cards = packs.open_pack(session, session.get(db.DiscordUser, uid), "common")
    with db.get_session() as session:
        _balance(session, uid, price, -price)
        assert session.get(CardPlayerStats, uid).total_cards == 1
        assert session.query(CardCollection).filter_by(user_id=uid).one().card_xp == len(cards) - 1
    assert [card["duplicate"] for card in cards] == [False, True, True]


def test_first_bookmark_unlocks_its_achievement_in_the_same_request(game):
    with db.get_session() as session:
        uid = _player(session)
        (site_id,) = _cards(session, game, 1)
    response = interactions.toggle_bookmark(site_id, SimpleNamespace(id=uid))
    assert "curator_first_bookmark" in {r["id"] for r in response["achievements_unlocked"]}
    with db.get_session() as session:
        assert session.query(db.SiteBookmark).filter_by(user_id=uid).count() == 1
        assert (
            session.query(UserAchievement)
            .filter_by(user_id=uid, achievement_id="curator_first_bookmark")
            .count()
            == 1
        )


def test_first_quiz_earns_its_achievements_in_the_submission_request(game):
    with db.get_session() as session:
        uid = _player(session)
        _cards(session, game, 1)
        quiz_id = uuid.uuid4()
        session.add(
            QuizSession(
                id=quiz_id,
                user_id=uid,
                questions=[{"type": "country"}] * 5,
                answers_key=["Egypt"] * 5,
                explanations=["Giza"] * 5,
            )
        )
    response = routes.submit_quiz(
        routes.QuizAnswerRequest(session_id=str(quiz_id), answers=["Egypt"] * 5),
        SimpleNamespace(id=uid),
    )
    unlocked = {r["id"] for r in response["achievements_unlocked"]}
    assert {"historian_first_quiz", "historian_first_perfect"} <= unlocked
    with db.get_session() as session:
        player_stats = session.get(CardPlayerStats, uid)
        assert player_stats.xp == response["rewards"]["xp"] and player_stats.total_cards == 1
        _balance(session, uid, 0, response["rewards"]["credits"])


def test_scholar_achievements_match_only_the_players_discord_id(game):
    with db.get_session() as session:
        uid = _player(session)
        for who in (uid, _player(session)):
            discord_id = session.get(db.DiscordUser, who).discord_id
            session.add(
                db.ResearchRequest(
                    user_id=discord_id,
                    question="Why?",
                    effort="research",
                    status="completed",
                    is_public=who == uid,
                    result_json='{"audit":{"total_citations":1}}',
                )
            )
    with db.get_session() as session:
        ids = {
            entry["id"]
            for event in ("research_submit", "research_publish", "research_citation")
            for entry in achievements.check_achievements(session, uid, event)
        }
    assert ids == {
        "scholar_first_research",
        "scholar_first_publication",
        "scholar_citation_starter",
    }


def _invitation(sites):
    with db.get_session() as session:
        players = sorted([_player(session, credits=100) for _ in range(2)], reverse=True)
        ids = _cards(session, sites, 1, 1, 1, 1, 1)
        for uid in players:
            session.add(
                CardDeck(user_id=uid, name="Main", is_active=True, card_ids=list(map(str, ids)))
            )
            for cid in ids:
                session.add(CardCollection(user_id=uid, site_id=cid, acquired_via="starter"))
        battle_id = uuid.uuid4()
        session.add(
            CardBattle(
                id=battle_id, challenger_id=players[0], defender_id=players[1], stake_credits=20
            )
        )
    return battle_id, players


def _click(user=2):
    return SimpleNamespace(
        user=SimpleNamespace(id=user),
        response=AsyncMock(),
        followup=AsyncMock(),
        message=AsyncMock(),
    )


@pytest.mark.parametrize("event", ["accept", "timeout"])
def test_decline_cannot_be_overwritten_by_concurrent_invitation_callback(game, pg_engine, event):
    bid, players = _invitation(game)

    async def callback():
        view = dc.DuelView(str(bid), "1", "2")
        if event == "timeout":
            await view.on_timeout()
        else:
            await view.accept_button.callback(_click())

    with ThreadPoolExecutor(1) as pool:
        with db.get_session() as session:
            row = session.get(CardBattle, bid, with_for_update=True)
            session.get(db.DiscordUser, players[0], with_for_update=True)
            pid = session.scalar(text("select pg_backend_pid()"))
            pending = pool.submit(asyncio.run, callback())
            # Release only when the callback is waiting for our row lock. An
            # unlocked read would have captured "pending" by this point.
            with pg_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as monitor:
                end = monotonic() + 10
                while not monitor.scalar(
                    text(
                        "select exists(select 1 from pg_stat_activity where :pid = ANY(pg_blocking_pids(pid)))"
                    ),
                    {"pid": pid},
                ):
                    if pending.done():
                        pending.result()
                        pytest.fail("The callback did not wait for the pending decline")
                    assert monotonic() < end
                    sleep(0.02)
            row.status = "declined"
        pending.result(timeout=10)

    with db.get_session() as session:
        assert session.get(CardBattle, bid).status == "declined"
        assert all(session.get(db.DiscordUser, uid).credits == 100 for uid in players)
        assert session.query(db.CreditGrant).count() == 0


@pytest.mark.parametrize("action", ["snap_button", "accept_snap", "retreat_snap"])
def test_stale_snap_buttons_neither_overwrite_nor_announce_an_outcome(game, action):
    bid, _ = _invitation(game)
    with db.get_session() as session:
        session.get(CardBattle, bid).status = "resolved"

    async def callback():
        click = _click()
        result = {"winner": "draw", "challenger_wins": 0, "defender_wins": 0, "rounds": []}
        if action == "snap_button":
            view = dc.SnapView(str(bid), "1", "2", result, 20)
        else:
            view = dc.SnapResponseView(str(bid), "1", "2", result, "1", "2", 40)
        await getattr(view, action).callback(click)
        return click

    click = asyncio.run(callback())
    with db.get_session() as session:
        row = session.get(CardBattle, bid)
        assert row.status == "resolved" and row.snap_multiplier == 1 and not row.snapped_by
        assert session.query(db.CreditGrant).count() == 0
    click.message.edit.assert_not_awaited()
    assert "no longer" in click.followup.send.await_args.args[0]


@pytest.mark.parametrize("event", ["accept_snap", "retreat_snap", "timeout"])
def test_staked_battle_settles_once_for_first_time_players(game, event):
    bid, players = _invitation(game)

    async def callback():
        duel = dc.DuelView(str(bid), "1", "2")
        accept = _click()
        await duel.accept_button.callback(accept)
        snap = accept.followup.send.await_args.kwargs["view"]
        snap.result["winner"] = "draw"
        issue = _click(1)
        await snap.snap_button.callback(issue)
        response = issue.followup.send.await_args.kwargs["view"]
        if event == "timeout":
            await response.on_timeout()
        else:
            await getattr(response, event).callback(_click())
        await response.on_timeout()

    asyncio.run(callback())
    with db.get_session() as session:
        row = session.get(CardBattle, bid)
        assert row.status == "resolved"
        drawn = event == "accept_snap"
        assert row.snap_multiplier == (2 if drawn else 1)
        assert row.winner_id == (None if drawn else players[0])
        for i, uid in enumerate(players):
            expected = 0 if drawn else (20 + battle.BATTLE_WIN_CREDITS if i == 0 else -20)
            _balance(session, uid, 100, expected)
            stats = session.get(CardPlayerStats, uid)
            assert stats.wins + stats.losses + stats.draws == 1


def test_stale_preview_cannot_replace_or_settle_an_outstanding_snap(game, pg_engine):
    bid, players = _invitation(game)
    with db.get_session() as session:
        session.add_all(CardPlayerStats(user_id=uid, total_cards=5) for uid in players)
    locks = []

    @sql_event.listens_for(pg_engine, "before_cursor_execute")
    def observe_locks(conn, cursor, statement, params, context, many):
        if "FROM discord_users" in statement and "FOR UPDATE" in statement:
            locks.extend(value for value in params.values() if value in players)

    async def callback():
        duel = dc.DuelView(str(bid), "1", "2")
        accept = _click()
        await duel.accept_button.callback(accept)
        snap = accept.followup.send.await_args.kwargs["view"]
        await snap.snap_button.callback(_click(1))
        stale = _click(2)
        await snap.snap_button.callback(stale)
        await snap.on_timeout()
        return stale

    stale = asyncio.run(callback())
    assert locks[:2] == sorted(players)
    with db.get_session() as session:
        row = session.get(CardBattle, bid)
        assert row.status == "active" and row.snapped_by == ["1"]
        for uid in players:
            _balance(session, uid, 100, -20)
    assert "no longer" in stale.followup.send.await_args.args[0]


@pytest.mark.parametrize("failed_call", ["edit", "send"])
@pytest.mark.parametrize("ending", ["timeout", "timeout during delivery", "continue"])
def test_an_undelivered_snap_leaves_the_duel_to_settle_at_the_original_stake(
    game, failed_call, ending
):
    bid, players = _invitation(game)

    async def expire(view):
        # What discord.py's timer runs. It fires once per view.
        view._dispatch_timeout()
        await asyncio.gather(*asyncio.all_tasks() - {asyncio.current_task()})

    async def callback():
        accept = _click()
        await dc.DuelView(str(bid), "1", "2").accept_button.callback(accept)
        snap = accept.followup.send.await_args.kwargs["view"]
        snap.result["winner"] = "challenger"
        snap.message = AsyncMock()

        async def fail(**kwargs):
            # discord.py retries a 5xx for up to 25 s per call, the preview lasts 30 s.
            if ending == "timeout during delivery":
                await expire(snap)
            raise discord.DiscordServerError(SimpleNamespace(status=503, reason="down"), "down")

        click = _click(1)
        (click.message.edit if failed_call == "edit" else click.followup.send).side_effect = fail
        with pytest.raises(discord.DiscordServerError):
            await snap.snap_button.callback(click)

        if ending == "continue":
            last = _click(2)
            await snap.continue_button.callback(_click(1))
            await snap.continue_button.callback(last)
            announced = last.followup.send
        else:
            announced = snap.message.reply
        await expire(snap)
        return announced

    announced = asyncio.run(callback())
    with db.get_session() as session:
        row = session.get(CardBattle, bid)
        assert (row.status, row.snap_multiplier, row.snapped_by) == ("resolved", 1, [])
        _balance(session, players[0], 100, 20 + battle.BATTLE_WIN_CREDITS)
        _balance(session, players[1], 100, -20)
    announced.assert_awaited_once()
    assert announced.await_args.kwargs["embed"].title == "Battle Results!"


def _outage():
    return discord.DiscordServerError(SimpleNamespace(status=503, reason="down"), "down")


def _assert_refunded_once(bid, players):
    with db.get_session() as session:
        assert session.get(CardBattle, bid).status == "cancelled"
        for uid in players:
            _balance(session, uid, 100, 0)
            grants = session.query(db.CreditGrant.reason, db.CreditGrant.amount)
            assert sorted(grants.filter_by(user_id=uid).all()) == [
                ("card_battle_stake_escrow", -20),
                ("card_battle_undelivered_refund", 20),
            ]
            assert session.get(CardPlayerStats, uid) is None


@pytest.mark.parametrize("failed_call", ["edit", "send"])
@pytest.mark.parametrize("notice", ["delivered", "undelivered"])
def test_an_undelivered_preview_cancels_the_duel_and_refunds_both_stakes(game, failed_call, notice):
    bid, players = _invitation(game)

    async def send(*args, **kwargs):
        if "embed" in kwargs or notice == "undelivered":
            raise _outage()

    async def callback():
        duel = dc.DuelView(str(bid), "1", "2")
        accept, again = _click(), _click()
        if failed_call == "edit":
            accept.message.edit.side_effect = _outage()
        accept.followup.send.side_effect = send
        if notice == "undelivered":
            with pytest.raises(discord.DiscordServerError):
                await duel.accept_button.callback(accept)
        else:
            await duel.accept_button.callback(accept)
        # What the duel's message still offers cannot move the credits again.
        await duel.accept_button.callback(again)
        await duel.on_timeout()
        return accept, again

    accept, again = asyncio.run(callback())
    _assert_refunded_once(bid, players)
    assert "refunded" in accept.followup.send.await_args.args[0]
    again.followup.send.assert_awaited_once_with("This duel is no longer available.")


@pytest.mark.parametrize("ending", ["resolved", "cancelled"])
def test_a_duel_that_ended_during_the_failed_delivery_is_not_refunded(game, ending):
    bid, players = _invitation(game)

    async def send(*args, **kwargs):
        if "embed" not in kwargs:
            return
        # Discord can post the preview and still answer with an error.
        if ending == "resolved":
            kwargs["view"].result["winner"] = "challenger"
            assert kwargs["view"]._settle_preview()
        else:
            with db.get_session() as session:
                session.get(CardBattle, bid).status = "cancelled"
        raise _outage()

    async def callback():
        accept = _click()
        accept.followup.send.side_effect = send
        await dc.DuelView(str(bid), "1", "2").accept_button.callback(accept)
        return accept

    accept = asyncio.run(callback())
    won = 20 + battle.BATTLE_WIN_CREDITS if ending == "resolved" else -20
    with db.get_session() as session:
        assert session.get(CardBattle, bid).status == ending
        _balance(session, players[0], 100, won)
        _balance(session, players[1], 100, -20)
    assert "refunded" not in accept.followup.send.await_args.args[0]


@pytest.mark.parametrize("failure", ["after the preview", "second click"])
def test_a_delivered_preview_keeps_the_stakes_for_the_snap_view(game, monkeypatch, failure):
    bid, players = _invitation(game)

    async def callback():
        duel = dc.DuelView(str(bid), "1", "2")
        accept = _click()
        if failure == "after the preview":
            monkeypatch.setattr(duel, "stop", Mock(side_effect=RuntimeError("late")))
        await duel.accept_button.callback(accept)
        if failure == "second click":
            late = _click()
            late.followup.send.side_effect = [_outage(), None]
            await duel.accept_button.callback(late)
        with db.get_session() as session:
            assert session.get(CardBattle, bid).status == "active"
            for uid in players:
                _balance(session, uid, 100, -20)
        snap = accept.followup.send.await_args_list[0].kwargs["view"]
        snap.result["winner"] = "draw"
        await snap.on_timeout()

    asyncio.run(callback())
    with db.get_session() as session:
        assert session.get(CardBattle, bid).status == "resolved"
        for uid in players:
            _balance(session, uid, 100, 0)


def test_concurrent_refunds_of_one_undelivered_duel_pay_once(game, pg_engine):
    bid, players = _invitation(game)
    duel = dc.DuelView(str(bid), "1", "2")
    assert duel._accept()[1] == 20

    with ThreadPoolExecutor(2) as pool:
        with db.get_session() as session:
            session.get(CardBattle, bid, with_for_update=True)
            refunds = [pool.submit(duel._cancel_undelivered) for _ in range(2)]
            # Both must wait for the battle row before either may read its status.
            with pg_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as monitor:
                end = monotonic() + 10
                while (
                    monitor.scalar(
                        text(
                            "select count(*) from pg_stat_activity"
                            " where cardinality(pg_blocking_pids(pid)) > 0"
                            " and query like '%FROM card_battles%'"
                        )
                    )
                    < 2
                ):
                    assert monotonic() < end
                    sleep(0.02)
        paid = [refund.result(timeout=10) for refund in refunds]

    assert sorted(paid) == [False, True]
    _assert_refunded_once(bid, players)


def test_pack_does_not_spend_credits_reserved_for_research(game):
    price = PACK_PRICES["common"]["cost"]
    with db.get_session() as session:
        uid = _player(session, credits=price)
        session.get(db.DiscordUser, uid).reserved_credits = 1
        _cards(session, game, 1)
    with (
        db.get_session() as session,
        pytest.raises(packs.InsufficientCreditsError, match=f"have {price - 1}"),
    ):
        packs.open_pack(session, session.get(db.DiscordUser, uid), "common")
    with db.get_session() as session:
        assert session.get(db.DiscordUser, uid).credits == price
        assert session.query(db.CreditGrant).count() == 0


@pytest.mark.parametrize("event", ["invite", "snap"])
def test_stakes_cannot_use_either_players_reserved_credits(game, event):
    bid, players = _invitation(game)
    with db.get_session() as session:
        session.add_all(CardPlayerStats(user_id=uid, total_cards=5) for uid in players)
        # 19 spendable rejects the original stake. 39 allows it but not the snap.
        index, reserved = (0, 81) if event == "invite" else (1, 61)
        session.get(db.DiscordUser, players[index]).reserved_credits = reserved

    async def callback():
        duel = dc.DuelView(str(bid), "1", "2")
        accept = _click()
        await duel.accept_button.callback(accept)
        if event == "snap":
            snap = accept.followup.send.await_args.kwargs["view"]
            issue = _click(1)
            await snap.snap_button.callback(issue)
            response = issue.followup.send.await_args.kwargs["view"]
            await response.accept_snap.callback(_click())

    asyncio.run(callback())
    with db.get_session() as session:
        assert session.get(CardBattle, bid).status == (
            "cancelled" if event == "invite" else "resolved"
        )
        assert session.get(CardBattle, bid).snap_multiplier == 1
        assert session.query(db.CreditGrant).filter(db.CreditGrant.amount < 0).count() == (
            0 if event == "invite" else 2
        )
        assert session.get(db.DiscordUser, players[index]).credits >= reserved
