# SPDX-License-Identifier: AGPL-3.0-only
"""Exercise Discord login and the grants it actually records, without a live DB.

The grant table is in memory. PostgreSQL's now() is the start of the transaction,
which can precede the Python timestamp taken after looking up the user.
Only that clock ordering is simulated here. These are not row-lock tests.
"""

import asyncio
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.cardgame import achievements
from api.routes import auth
from api.services import chat_credits
from pipeline.database import CreditGrant, DiscordUser, TokenUsageLog

EXPLORER = auth.MEE6_EXPLORER_ROLE_ID
PATHFINDER = auth.MEE6_PATHFINDER_ROLE_ID
SCHOLAR = auth.MEE6_SCHOLAR_ROLE_ID
TODAY = datetime(2026, 8, 21, 12, tzinfo=UTC)


@pytest.fixture
def account(monkeypatch):
    user = DiscordUser(
        id=uuid4(), discord_id="42", username="Alex", roles=[], credits=0, reserved_credits=0
    )
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def transaction_clock(connection, _record):
        start = (TODAY - timedelta(milliseconds=1)).replace(tzinfo=None)
        connection.create_function("current_timestamp", 0, lambda: str(start))

    CreditGrant.__table__.create(engine)
    TokenUsageLog.__table__.create(engine)
    with Session(engine) as ledger:
        db = MagicMock(wraps=ledger)
        users = MagicMock()
        users.filter.return_value = users.with_for_update.return_value = users
        users.first.return_value = users.one.return_value = user
        db.query.side_effect = lambda model: users if model is DiscordUser else ledger.query(model)
        monkeypatch.setattr(auth, "get_session", lambda: nullcontext(db))
        clock = Mock(wraps=datetime)
        clock.now.return_value = TODAY
        monkeypatch.setattr(auth, "datetime", clock)
        yield SimpleNamespace(
            user=user, grants=ledger.query(CreditGrant), clock=clock, users=users, db=db
        )
    engine.dispose()


@pytest.fixture
def login(monkeypatch):
    """Run the actual callback after OAuth state verification, with Discord offline."""
    for key in (
        "DISCORD_CLIENT_ID",
        "DISCORD_CLIENT_SECRET",
        "DISCORD_REDIRECT_URI",
        "DISCORD_BOT_TOKEN",
    ):
        monkeypatch.setattr(auth, key, key)
    monkeypatch.setattr(auth._callback_limiter, "check", lambda ip: True)
    monkeypatch.setattr(auth, "_consume_oauth_state", lambda *_: "/account.html")
    monkeypatch.setattr(auth, "create_token", lambda *_: "test")
    monkeypatch.setattr(achievements, "check_achievements", Mock())
    client = AsyncMock()
    client.__aenter__.return_value = client
    monkeypatch.setattr(auth.httpx, "AsyncClient", lambda: client)
    req = SimpleNamespace(client=None, cookies={}, headers={})

    def response(data, status=200):
        return SimpleNamespace(status_code=status, json=lambda: data, text="private response")

    def run(member, *, username="Alex", recheck=False, token_status=200):
        client.post.return_value = response({"access_token": "test"}, token_status)
        profile = {"id": "42"}
        if username is not None:
            profile["username"] = username
        client.put.return_value = response({}, 201)
        replies = [response(profile)]
        if recheck:
            replies.append(response({}, 404))
        replies.append(response(member))
        client.get.side_effect = replies
        result = asyncio.run(auth.discord_oauth_callback(req, code="test", state="test"))
        return result.headers["location"]

    return run


def test_repeat_login_cannot_count_the_first_grant_as_a_previous_subscription(account, login):
    assert login({"roles": [PATHFINDER]}) == "/account.html"
    assert account.user.credits == 15_000
    account.clock.now.return_value += timedelta(days=1)
    assert login({"roles": [PATHFINDER]}) == "/account.html"
    assert account.user.credits == 15_000
    assert account.grants.one().grant_period == "2026-08"


def test_adding_a_lower_role_cannot_restart_a_higher_subscription(account, login):
    anchor = TODAY - timedelta(days=4)
    account.clock.now.return_value = anchor
    assert login({"roles": [SCHOLAR]}) == "/account.html"
    account.clock.now.return_value = TODAY
    assert login({"roles": [SCHOLAR, EXPLORER]}) == "/account.html"
    assert account.user.grant_anchor_date == anchor
    assert account.user.credits == 50_000
    assert account.grants.one().amount == 50_000
    assert auth.get_user_tier(account.user.roles) == "scholar"


def test_downgrade_to_a_retained_role_never_backdates_it(account, login):
    account.user.roles = [SCHOLAR, PATHFINDER]
    account.user.grant_anchor_date = TODAY - timedelta(days=100)
    assert login({"roles": [PATHFINDER]}) == "/account.html"
    assert account.user.grant_anchor_date == TODAY
    assert account.grants.one().amount == 15_000


def test_upgrade_cancel_and_paid_rejoin_in_one_month(account, login):
    assert login({"roles": [EXPLORER]}) == "/account.html"
    assert account.user.credits == 5_000
    account.clock.now.return_value += timedelta(days=1)
    assert login({"roles": [EXPLORER, PATHFINDER]}) == "/account.html"
    assert account.user.credits == 20_000
    assert login({"roles": []}) == "/account.html"
    assert account.user.credits == 20_000
    account.clock.now.return_value += timedelta(days=1)
    assert login({"roles": [PATHFINDER]}) == "/account.html"
    assert account.user.credits == 30_000  # Pathfinder balance cap
    assert account.grants.filter_by(grant_period="2026-08.1").one().amount == 10_000


@pytest.mark.parametrize("member", [{}, {"roles": None}, {"roles": "invalid"}])
def test_missing_or_unusable_roles_are_not_a_cancellation(account, login, member):
    account.user.roles = [PATHFINDER]
    assert login(member) == "/account.html?error=user_fetch_failed"
    assert account.user.roles == [PATHFINDER]
    account.users.first.assert_not_called()


def test_missing_username_does_not_replace_the_profile(account, login):
    assert login({"roles": []}, username=None) == "/account.html?error=user_fetch_failed"
    account.users.first.assert_not_called()


def test_missing_roles_after_join_are_not_a_cancellation(account, login):
    assert login({}, recheck=True) == "/account.html?error=user_fetch_failed"
    account.users.first.assert_not_called()


def test_explicit_empty_roles_after_join_are_valid(account, login):
    assert login({"roles": []}, recheck=True) == "/account.html"
    assert account.user.roles == []


def test_token_exchange_does_not_log_the_provider_response(login, caplog):
    assert login({}, token_status=400) == "/account.html?error=token_exchange_failed"
    assert "private response" not in caplog.text


def test_missing_cap_never_uses_another_tiers_limit(account, monkeypatch):
    monkeypatch.delitem(auth.CREDIT_ROLES[EXPLORER], "cap_multiplier")
    account.user.roles = [EXPLORER]
    with pytest.raises(KeyError, match="cap_multiplier"):
        auth.process_credit_grants(account.db, account.user)
    assert account.user.credits == 0


def test_one_time_grants_are_unique_in_the_application_and_the_table(account, login):
    member = {"roles": [auth.OG_NERD_ROLE_ID]}
    assert login(member) == login(member) == "/account.html"
    assert account.user.credits == 1_000
    grant = account.grants.one()
    assert grant.grant_period == "one_time"
    account.db.add(
        CreditGrant(
            user_id=grant.user_id,
            reason=grant.reason,
            grant_period=grant.grant_period,
            amount=grant.amount,
        )
    )
    with pytest.raises(IntegrityError):
        account.db.flush()


def test_legacy_null_period_only_counts_for_the_matching_one_time_role(account, login):
    account.user.credits = 1_000
    for role in (auth.OG_NERD_ROLE_ID, PATHFINDER):
        config = auth.CREDIT_ROLES[role]
        account.db.add(
            CreditGrant(
                user_id=account.user.id,
                reason=config["reason"],
                grant_period=None,
                amount=config["amount"],
            )
        )
    account.db.flush()
    member = {"roles": [auth.OG_NERD_ROLE_ID, auth.TEAM_ROLE_ID, PATHFINDER]}
    assert login(member) == login(member) == "/account.html"
    assert account.user.credits == 1_000 + 5_000 + 15_000
    assert account.grants.filter_by(grant_period=None).count() == 2
    assert account.grants.filter_by(grant_period="one_time").one().reason == "team_role"
    assert account.grants.filter_by(grant_period="2026-08").one().amount == 15_000


@pytest.mark.parametrize("reader", [auth.get_me, auth.get_credits])
def test_deleted_account_has_no_stale_balance(account, reader):
    account.users.first.return_value = None
    with pytest.raises(HTTPException) as exc:
        asyncio.run(reader(account.user))
    assert exc.value.status_code == 401


@pytest.mark.parametrize(
    ("action", "amount", "balance"),
    [("set", 150, 150), ("set", 50, 50), ("set", 100, 100), ("remove", 500, 0), ("add", 25, 125)],
)
def test_adjustment_logs_the_balance_change(account, action, amount, balance):
    account.user.credits = 100
    body = auth.CreditAdjustRequest(user_id=str(account.user.id), action=action, amount=amount)
    result = asyncio.run(auth.admin_adjust_credits(body))
    assert result["new_credits"] == balance
    assert account.grants.one().amount == balance - 100
    assert account.grants.one().grant_period is None


@pytest.mark.parametrize(("flag", "reason"), [(1, "unlimited_set"), (0, "unlimited_removed")])
def test_unlimited_changes_never_move_credits(account, flag, reason):
    account.user.credits = 100
    body = auth.CreditAdjustRequest(
        user_id=str(account.user.id), action="set_unlimited", amount=flag
    )
    result = asyncio.run(auth.admin_adjust_credits(body))
    assert result == {"ok": True, "new_credits": 100, "is_unlimited": bool(flag)}
    grant = account.grants.one()
    assert (grant.amount, grant.reason, grant.grant_period) == (0, reason, None)


def test_bulk_and_individual_credit_limits_match():
    amount = 10_000_001
    bulk = auth.BulkCreditRequest(role_id=EXPLORER, amount=amount)
    single = auth.CreditAdjustRequest(user_id=str(uuid4()), action="add", amount=amount)
    assert single.amount == bulk.amount == 10_000_000


def test_bulk_preview_names_the_limit_the_grant_applies(account):
    account.users.count.return_value = 1
    account.users.all.return_value = [account.user]
    preview = asyncio.run(auth.admin_count_by_role(role_id=EXPLORER))
    body = auth.BulkCreditRequest(role_id=EXPLORER, amount=preview["max_amount"] + 1)
    assert asyncio.run(auth.admin_bulk_credits(body))["affected"] == preview["count"]
    assert account.user.credits == account.grants.one().amount == preview["max_amount"]


@pytest.mark.parametrize(
    ("input_tokens", "searches", "charged"), [(0, 0, 1), (90, 0, 1), (91, 0, 2), (91, 2, 6)]
)
def test_chat_cost_includes_the_deposit_and_the_search_surcharge(
    account, input_tokens, searches, charged
):
    account.user.credits = 100
    assert chat_credits.take_chat_deposit(account.user)
    tokens = {"input": input_tokens, "output": 10, "voyage": 20, "web_search_requests": searches}
    assert chat_credits.charge_chat(account.db, account.user.id, tokens) == (charged, 100 - charged)
    usage = account.db.query(TokenUsageLog).one()
    assert (usage.credits_used, usage.voyage_tokens) == (charged, 20)


def test_only_spendable_credits_count_for_the_deposit_and_history(account):
    history = [{"content": str(i)} for i in range(10)]
    user = account.user
    user.credits = user.reserved_credits = 100
    assert not chat_credits.take_chat_deposit(user)
    assert user.credits == 100
    user.credits += 20
    assert chat_credits.limit_chat_history(history, chat_credits.available_credits(user)) == history
    assert chat_credits.take_chat_deposit(user)
    assert (
        chat_credits.limit_chat_history(history, chat_credits.available_credits(user))
        == history[-5:]
    )
