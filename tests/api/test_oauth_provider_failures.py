# SPDX-License-Identifier: AGPL-3.0-only
"""A failing Discord is not a missing membership, and it never reaches the account.

Only Discord's 404 for the member record says that the visitor is not in the guild. Every
other failure used to start the join and end on the "join our server" screen, and an
answer that could not be read ended in a bare HTTP 500. DB-less and offline: httpx talks
to a mock transport, so the callback handles real httpx responses and errors.
"""

import asyncio
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import httpx
import pytest

from api.cardgame import achievements
from api.routes import auth

ABSENT = httpx.Response(404, json={"message": "Unknown Guild", "code": 10004})
JOINED = httpx.Response(201, json={})
MEMBER = httpx.Response(200, json={"roles": ["1"]})
TIMEOUT = httpx.ReadTimeout("private timeout detail")
UNREADABLE = [
    pytest.param(TIMEOUT, id="timeout"),
    pytest.param(httpx.Response(200, text="<html>private body</html>"), id="html"),
    pytest.param(httpx.Response(200, content=b'"\xff"'), id="not-utf-8"),
    pytest.param(httpx.Response(200, json=["private body"]), id="list"),
    pytest.param(httpx.Response(200, content=b"null"), id="null"),
]


def _refused(status):
    return httpx.Response(status, json={"message": "private body"})


@pytest.fixture
def login(monkeypatch):
    """Run the callback against canned Discord answers. Records its requests and writes."""
    for key in ("CLIENT_ID", "CLIENT_SECRET", "REDIRECT_URI", "BOT_TOKEN"):
        monkeypatch.setattr(auth, f"DISCORD_{key}", key)
    monkeypatch.setattr(auth._callback_limiter, "check", lambda _ip: True)
    monkeypatch.setattr(auth, "_consume_oauth_state", lambda *_: "/account.html")
    monkeypatch.setattr(auth, "create_token", lambda *_: "test")
    monkeypatch.setattr(auth, "process_credit_grants", Mock())
    monkeypatch.setattr(achievements, "check_achievements", Mock())
    register = Mock(return_value=(SimpleNamespace(id=uuid4()), True))
    monkeypatch.setattr(auth, "lock_or_register_user", register)
    database = Mock(side_effect=lambda: nullcontext(MagicMock()))
    monkeypatch.setattr(auth, "get_session", database)
    client_class = httpx.AsyncClient

    def run(*, token=None, profile=None, member=(MEMBER,), join=JOINED):
        members = iter(member)
        requests = []

        def discord(request):
            path = request.url.path
            if path.endswith("/oauth2/token"):
                name, answer = "token", token or httpx.Response(200, json={"access_token": "abc"})
            elif path.endswith("/users/@me"):
                name, answer = (
                    "profile",
                    profile or httpx.Response(200, json={"id": "42", "username": "Alex"}),
                )
            elif request.method == "PUT":
                name, answer = "join", join
            else:
                name, answer = "member", next(members)
            requests.append(name)
            if isinstance(answer, Exception):
                raise answer
            return answer

        monkeypatch.setattr(
            auth.httpx, "AsyncClient", lambda: client_class(transport=httpx.MockTransport(discord))
        )
        req = SimpleNamespace(client=None, cookies={}, headers={})
        result = asyncio.run(auth.discord_oauth_callback(req, code="test", state="test"))
        return SimpleNamespace(location=result.headers["location"], requests=requests)

    return SimpleNamespace(run=run, database=database, register=register)


@pytest.mark.parametrize(
    "answer",
    [pytest.param(_refused(status), id=str(status)) for status in (401, 403, 429, 500, 503)]
    + UNREADABLE,
)
def test_a_failed_member_lookup_is_not_an_absence(login, caplog, answer):
    # The later lookups would succeed: the first failure alone must decide.
    result = login.run(member=(answer, MEMBER, MEMBER))
    assert result.location == "/account.html?error=user_fetch_failed"
    assert result.requests == ["token", "profile", "member"]
    login.database.assert_not_called()
    assert "Discord member lookup failed" in caplog.text
    assert "private" not in caplog.text


def test_a_failed_lookup_after_the_join_is_not_an_absence(login):
    result = login.run(member=(ABSENT, _refused(503), ABSENT))
    assert result.location == "/account.html?error=user_fetch_failed"
    assert result.requests == ["token", "profile", "member", "join", "member"]
    login.database.assert_not_called()


def test_a_confirmed_absence_starts_the_join(login):
    result = login.run(member=(ABSENT, MEMBER))
    assert result.location == "/account.html"
    assert result.requests == ["token", "profile", "member", "join", "member"]
    assert login.register.call_args.args[4] == ["1"]


@pytest.mark.parametrize("join", [_refused(403), _refused(503), TIMEOUT])
def test_an_absent_visitor_who_could_not_be_joined_is_asked_to_join(login, join):
    result = login.run(member=(ABSENT, ABSENT), join=join)
    assert result.location == "/account.html?error=not_in_guild"
    assert result.requests == ["token", "profile", "member", "join", "member"]
    login.database.assert_not_called()


def test_a_join_that_took_effect_despite_a_timeout_counts(login):
    result = login.run(member=(ABSENT, MEMBER), join=TIMEOUT)
    assert result.location == "/account.html"
    assert login.register.call_args.args[4] == ["1"]


def test_an_absent_visitor_without_a_bot_token_is_asked_to_join(login, monkeypatch):
    monkeypatch.setattr(auth, "DISCORD_BOT_TOKEN", "")
    result = login.run(member=(ABSENT, ABSENT))
    assert result.location == "/account.html?error=not_in_guild"
    assert "join" not in result.requests


@pytest.mark.parametrize("answer", UNREADABLE)
@pytest.mark.parametrize(
    ("step", "error", "requests"),
    [
        ("token", "token_exchange_failed", ["token"]),
        ("profile", "user_fetch_failed", ["token", "profile"]),
    ],
)
def test_an_unreadable_earlier_answer_ends_the_login(login, caplog, step, error, requests, answer):
    result = login.run(**{step: answer})
    assert result.location == f"/account.html?error={error}"
    assert result.requests == requests
    login.database.assert_not_called()
    assert "private" not in caplog.text
