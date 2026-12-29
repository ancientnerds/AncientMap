# SPDX-License-Identifier: AGPL-3.0-only
"""Verify the login, founder and Turnstile contracts offline."""

import asyncio
import secrets
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from api.routes import stats_access
from api.services import jwt_auth, turnstile


@pytest.fixture
def founder(monkeypatch):
    monkeypatch.setattr(jwt_auth, "SECRET_KEY", secrets.token_hex(32))
    user = SimpleNamespace(roles=[jwt_auth.FOUNDER_ROLE_ID], discord_id="42", username="Alex")
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = user
    monkeypatch.setattr(jwt_auth, "get_session", lambda: nullcontext(db))
    return user


def _request(token):
    return SimpleNamespace(headers={"Authorization": f"Bearer {token}"})


def test_stats_session_is_not_an_api_login(founder):
    request = _request(stats_access.mint_stats_token(founder.discord_id, founder.username))
    with pytest.raises(HTTPException) as exc:
        jwt_auth.get_current_user(request)
    assert exc.value.status_code == 401


def test_stats_session_is_anonymous_on_optional_login(founder):
    request = _request(stats_access.mint_stats_token(founder.discord_id, founder.username))
    assert jwt_auth.get_optional_user(request) is None


def test_login_is_bounded_and_founder_uses_the_users_current_roles(founder):
    token = jwt_auth.create_token("1", founder.discord_id)
    payload = jwt_auth.decode_token(token)
    assert 0 < payload["exp"] - payload["iat"] <= 7 * 86400
    assert jwt_auth.get_optional_user(_request(token)) is founder
    assert (
        asyncio.run(jwt_auth.require_founder(jwt_auth.get_current_user(_request(token)))) is founder
    )
    founder.roles = []
    with pytest.raises(HTTPException) as exc:
        asyncio.run(jwt_auth.require_founder(jwt_auth.get_current_user(_request(token))))
    assert exc.value.status_code == 403


def test_empty_signing_key_blocks_startup(monkeypatch):
    monkeypatch.setattr(jwt_auth, "SECRET_KEY", "")
    with pytest.raises(RuntimeError, match="API_SECRET_KEY"):
        jwt_auth.verify_secret_key()


@pytest.mark.parametrize(("success", "accepted"), [(True, True), (False, False), ("false", False)])
def test_turnstile_requires_an_affirmative_boolean(monkeypatch, success, accepted):
    monkeypatch.setattr(turnstile, "TURNSTILE_SECRET", secrets.token_hex(32))
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.post.return_value = SimpleNamespace(status_code=200, json=lambda: {"success": success})
    monkeypatch.setattr(turnstile.httpx, "AsyncClient", lambda **kwargs: client)
    assert asyncio.run(turnstile.verify_turnstile("x" * 24, "192.0.2.1")) is accepted
    client.post.assert_awaited_once()
