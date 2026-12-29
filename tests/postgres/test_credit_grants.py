# SPDX-License-Identifier: AGPL-3.0-only
"""Real PostgreSQL transactions for role grants and the Discord chat deposit."""

import asyncio
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier, local
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from api.cardgame import achievements
from api.cardgame.models import CardPlayerStats
from api.routes import auth, lyra
from api.services import discord_bot
from api.services.theo_config import THEO_RESEARCH_COST
from pipeline import database
from pipeline.database import CreditGrant, DiscordUser, TokenUsageLog, get_session

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def credit_tables(pg_engine, monkeypatch):
    for model in (DiscordUser, CreditGrant, TokenUsageLog, CardPlayerStats):
        model.__table__.create(pg_engine)
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=pg_engine, autoflush=False))


def _member(*roles, credits=0):
    return DiscordUser(
        id=uuid4(), discord_id="42", username="Alex", roles=list(roles), credits=credits
    )


def test_postgres_transaction_start_cannot_turn_a_grant_into_an_earlier_cycle():
    with get_session() as session:
        user = _member(auth.MEE6_PATHFINDER_ROLE_ID)
        session.add(user)
        session.flush()
        auth.process_credit_grants(session, user)
    with get_session() as session:
        user = session.query(DiscordUser).with_for_update().one()
        auth.process_credit_grants(session, user)
    with get_session() as session:
        user = session.query(DiscordUser).one()
        assert user.credits == 15_000
        assert session.query(CreditGrant).one().created_at >= user.grant_anchor_date


def test_legacy_null_grant_is_preserved_and_prevents_reissuing_a_one_time_role():
    user = _member(auth.OG_NERD_ROLE_ID, credits=37)
    with get_session() as session:
        session.add(user)
        session.flush()
        session.add(CreditGrant(user_id=user.id, reason="og_nerd_role", amount=1_000))
    with get_session() as session:
        user = session.query(DiscordUser).with_for_update().one()
        auth.process_credit_grants(session, user)
    with get_session() as session:
        assert session.query(DiscordUser).one().credits == 37
        assert session.query(CreditGrant).one().grant_period is None


@pytest.mark.parametrize("bulk", [False, True])
def test_repeatable_founder_actions_can_commit_twice_in_one_second(monkeypatch, bulk):
    clock = Mock(wraps=datetime)
    clock.now.return_value = datetime(2026, 8, 21, 12, tzinfo=UTC)
    monkeypatch.setattr(auth, "datetime", clock)
    user = _member(auth.TEAM_ROLE_ID, credits=100)
    user_id = str(user.id)
    with get_session() as session:
        session.add(user)
    for amount in (7, 11):
        if bulk:
            body = auth.BulkCreditRequest(role_id=auth.TEAM_ROLE_ID, amount=amount)
            assert asyncio.run(auth.admin_bulk_credits(body))["affected"] == 1
        else:
            body = auth.CreditAdjustRequest(user_id=user_id, action="add", amount=amount)
            assert asyncio.run(auth.admin_adjust_credits(body))["ok"]
    with get_session() as session:
        assert session.query(DiscordUser).one().credits == 118
        rows = session.query(CreditGrant).order_by(CreditGrant.amount).all()
        assert [(row.amount, row.grant_period) for row in rows] == [(7, None), (11, None)]


@pytest.mark.parametrize("role", [auth.OG_NERD_ROLE_ID, auth.MEE6_PATHFINDER_ROLE_ID])
def test_unrelated_integrity_errors_propagate_instead_of_reporting_a_duplicate(role):
    with pytest.raises(IntegrityError) as exc, get_session() as session:
        # A foreign-key failure is not a duplicate grant.
        auth.process_credit_grants(session, _member(role))
    assert exc.value.orig.pgcode == "23503"


def test_grant_key_conflict_leaves_the_balance_and_transaction_intact(pg_engine):
    """Make the unique key exist between the application check and the grant write."""
    user = _member(auth.OG_NERD_ROLE_ID, credits=1_000)
    with get_session() as session:
        session.add(user)

    with get_session() as session:
        user = session.query(DiscordUser).with_for_update().one()

        @event.listens_for(session.connection(), "after_cursor_execute")
        def previous_grant(conn, _cursor, sql, *_):
            if "FROM credit_grants" in sql:
                conn.execute(
                    CreditGrant.__table__.insert().values(
                        user_id=user.id,
                        reason="og_nerd_role",
                        grant_period="one_time",
                        amount=1_000,
                    )
                )

        auth.process_credit_grants(session, user)
    with get_session() as session:
        assert session.query(DiscordUser).one().credits == 1_000
        assert session.query(CreditGrant).count() == 1


@pytest.fixture
def ask(monkeypatch):
    """Run the actual registration, debit and reconciliation. Never call Discord or Lyra."""
    monkeypatch.setattr(discord_bot._credits_limiter, "check", lambda _id: True)
    role = SimpleNamespace(id=auth.OG_NERD_ROLE_ID, is_default=lambda: False)
    member = SimpleNamespace(name="Alex", roles=[role], avatar=None)
    settings = SimpleNamespace(cancelled=False, input_tokens=10, complete=True, searches=0)

    async def stream(**_kwargs):
        if settings.cancelled:
            raise asyncio.CancelledError
        yield {"type": "diffusion", "content": "Answer"}
        if not settings.complete:
            return
        tokens = {
            "input": settings.input_tokens,
            "output": 10,
            "voyage": 0,
            "web_search_requests": settings.searches,
        }
        yield {"type": "done", "metadata": {"tokens": tokens}}

    monkeypatch.setitem(
        sys.modules, "api.services.lyra_agent", SimpleNamespace(run_agent_stream=stream)
    )

    def run():
        return asyncio.run(discord_bot._handle_ask("42", "Question", member=member))

    async def website(user_id):
        response = lyra._handle_cloud_backend(
            lyra.LyraChatRequest(message="Question"),
            SimpleNamespace(id=user_id),
            None,
        )
        events = []
        async for message in response.body_iterator:
            events.append(json.loads(message.split("data: ", 1)[1]))
        return events

    monkeypatch.setattr(achievements, "check_achievements", lambda *args, **kwargs: [])
    return SimpleNamespace(run=run, settings=settings, website=website)


def test_first_deposit_never_exposes_an_unlocked_intermediate_balance(pg_engine, ask):
    visible = []

    @event.listens_for(pg_engine, "before_cursor_execute")
    def observe(_conn, _cursor, sql, *_):
        if sql.startswith("UPDATE discord_users SET credits"):
            with pg_engine.begin() as other:
                visible.append(
                    other.scalar(select(DiscordUser.credits).with_for_update(skip_locked=True))
                )

    assert ask.run() == ("Answer", [])
    assert visible and all(balance is None for balance in visible)
    with get_session() as session:
        assert session.query(DiscordUser).one().credits == 999


def test_two_simultaneous_first_questions_share_one_account_and_one_grant(pg_engine, ask):
    both_read = Barrier(2, timeout=10)
    thread = local()

    @event.listens_for(pg_engine, "after_cursor_execute")
    def align_first_lookups(_conn, _cursor, sql, *_):
        if "FROM discord_users" in sql and "FOR UPDATE" in sql and not hasattr(thread, "seen"):
            thread.seen = True
            both_read.wait()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(ask.run) for _ in range(2)]
        assert [result.result() for result in results] == [("Answer", []), ("Answer", [])]
    with get_session() as session:
        assert session.query(DiscordUser).one().credits == 998
        assert session.query(CreditGrant).one().amount == 1_000
        assert session.query(TokenUsageLog).count() == 2


def test_chat_cancelled_before_the_answer_refunds_the_deposit(ask):
    ask.settings.cancelled = True
    with pytest.raises(asyncio.CancelledError):
        ask.run()
    with get_session() as session:
        assert session.query(DiscordUser).one().credits == 1_000
        assert session.query(TokenUsageLog).count() == 0


def test_usage_logs_the_actual_debit_when_the_balance_runs_out(ask):
    with get_session() as session:
        session.add(_member(credits=2))
    ask.settings.input_tokens = 450
    assert ask.run() == ("Answer", [])
    with get_session() as session:
        assert session.query(DiscordUser).one().credits == 0
        usage = session.query(TokenUsageLog).one()
        assert usage.credits_used == 2
        assert usage.input_tokens == 450


def test_discord_does_not_bill_an_incomplete_stream_as_zero_tokens(ask):
    ask.settings.complete = False
    with pytest.raises(RuntimeError, match="missing usage"):
        ask.run()
    with get_session() as session:
        assert session.query(DiscordUser).one().credits == 1_000
        assert session.query(TokenUsageLog).count() == 0


def test_website_reports_only_the_actual_debit(ask):
    user = _member(credits=2)
    user_id = user.id
    with get_session() as session:
        session.add(user)
    ask.settings.searches = 2
    events = asyncio.run(ask.website(user_id))
    with get_session() as session:
        assert session.query(DiscordUser).one().credits == 0
        usage = session.query(TokenUsageLog).one()
        assert usage.credits_used == 2
        assert usage.web_search_requests == 2
    assert events[-1]["metadata"]["credits_used"] == 2
    assert events[-1]["metadata"]["credits_remaining"] == 0


def test_website_refunds_deposit_if_reconciliation_rolls_back(ask, monkeypatch):
    user = _member(credits=10)
    user_id = user.id
    with get_session() as session:
        session.add(user)

    def failed_achievement(*args, **kwargs):
        raise RuntimeError("achievement write aborted")

    monkeypatch.setattr(achievements, "check_achievements", failed_achievement)
    events = asyncio.run(ask.website(user_id))
    assert events[-1]["type"] == "error"
    with get_session() as session:
        assert session.query(DiscordUser).one().credits == 10
        assert session.query(TokenUsageLog).count() == 0


@pytest.mark.parametrize("channel", ["discord", "website"])
def test_chat_deposit_cannot_spend_an_existing_research_reservation(channel, ask):
    user = _member(credits=THEO_RESEARCH_COST)
    user_id = user.id
    user.reserved_credits = THEO_RESEARCH_COST
    with get_session() as session:
        session.add(user)
    if channel == "discord":
        with pytest.raises(ValueError, match="No credits"):
            ask.run()
    else:
        with pytest.raises(HTTPException) as exc:
            asyncio.run(ask.website(user_id))
        assert exc.value.status_code == 402
    with get_session() as session:
        assert session.query(DiscordUser).one().credits == THEO_RESEARCH_COST
        assert session.query(TokenUsageLog).count() == 0


def test_chat_final_charge_cannot_spend_reserved_credits(ask):
    user = _member(credits=THEO_RESEARCH_COST + 2)
    user.reserved_credits = THEO_RESEARCH_COST
    with get_session() as session:
        session.add(user)
    ask.settings.input_tokens = 450
    assert ask.run() == ("Answer", [])
    with get_session() as session:
        user = session.query(DiscordUser).one()
        assert user.credits == user.reserved_credits == THEO_RESEARCH_COST
        assert session.query(TokenUsageLog).one().credits_used == 2


def test_auto_registration_without_grants_is_kept_on_a_refused_question(ask):
    with pytest.raises(ValueError, match="No credits"):
        asyncio.run(discord_bot._handle_ask("42", "Question"))
    with get_session() as session:
        user = session.query(DiscordUser).one()
        assert (user.roles, user.credits) == ([], 0)
        assert session.query(TokenUsageLog).count() == 0


def test_unlimited_accounts_need_no_deposit_or_charge(ask):
    user = _member()
    user.is_unlimited = True
    user_id = user.id
    with get_session() as session:
        session.add(user)
    assert ask.run() == ("Answer", [])
    assert asyncio.run(ask.website(user_id))[-1]["type"] == "done"
    with get_session() as session:
        assert session.query(DiscordUser).one().credits == 0
        assert session.query(TokenUsageLog).count() == 0
