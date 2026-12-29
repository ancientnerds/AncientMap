"""
Discord OAuth2 authentication routes.

Endpoints:
- GET /auth/discord          → redirect to Discord OAuth
- GET /auth/discord/callback → handle OAuth callback, create JWT
- GET /auth/me               → get current user profile
- GET /auth/credits          → get credits balance + recent usage
- POST /auth/logout          → no-op (JWT is stateless, frontend clears token)
"""

import calendar
import hashlib
import hmac
import logging
import os
import re
import secrets
import uuid
from collections.abc import Awaitable
from datetime import UTC, datetime, timedelta
from typing import TypeGuard

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, field_validator
from sqlalchemy import or_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from api.services import jwt_auth
from api.services.jwt_auth import FOUNDER_ROLE_ID, create_token, get_current_user, require_founder
from api.services.lyra_tools import _escape_ilike
from api.services.rate_limiter import RateLimiter, get_client_ip
from pipeline.database import CreditGrant, DiscordUser, TokenUsageLog, get_session

logger = logging.getLogger(__name__)

router = APIRouter()

# Discord OAuth config
DISCORD_CLIENT_ID = os.getenv("DISCORD_CLIENT_ID", "")
DISCORD_CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET", "")
DISCORD_REDIRECT_URI = os.getenv("DISCORD_REDIRECT_URI", "")
DISCORD_GUILD_ID = os.getenv("DISCORD_GUILD_ID", "932330696956063765")
DISCORD_BOT_TOKEN = os.getenv("DISCORD_BOT_TOKEN", "")
OG_NERD_ROLE_ID = "972439407086944266"

# MEE6 Monetize tier role IDs (configured in Discord server + MEE6 dashboard)
MEE6_EXPLORER_ROLE_ID = "1083785196861657198"
MEE6_PATHFINDER_ROLE_ID = "1083785565398380544"
MEE6_SCHOLAR_ROLE_ID = "1083785826586075278"

# One-time credit role IDs
TEAM_ROLE_ID = "933104896310378546"
RESEARCHER_ROLE_ID = "933105424264220815"
ADEPTUS_MAJOR_ROLE_ID = "1083087065010417775"
ADEPTUS_MINOR_ROLE_ID = "1083088517510484009"
INITIATE_ROLE_ID = "1083088899494129695"
ADEPT_ROLE_ID = "1083088426074640466"
NEOPHYTE_ROLE_ID = "1083088078379417630"
ANCIENT_NERDS_ROLE_ID = "968574705760100392"

# --- Role-based credit configuration ---
# Each Discord role that grants credits is defined here.
# Types: "one_time" = single grant, "monthly" = recurring
# Note: "unlimited" is now a per-user flag (is_unlimited), toggled by admins.
CREDIT_ROLES: dict[str, dict] = {
    OG_NERD_ROLE_ID: {
        "name": "OG Nerd",
        "type": "one_time",
        "amount": 1000,
        "reason": "og_nerd_role",
    },
}

CREDIT_ROLES[MEE6_EXPLORER_ROLE_ID] = {
    "name": "Explorer",
    "type": "monthly",
    "amount": 5000,
    "cap_multiplier": 1,
    "reason": "monthly_patron_explorer",
}
CREDIT_ROLES[MEE6_PATHFINDER_ROLE_ID] = {
    "name": "Pathfinder",
    "type": "monthly",
    "amount": 15000,
    "cap_multiplier": 2,
    "reason": "monthly_patron_archaeologist",
}
CREDIT_ROLES[MEE6_SCHOLAR_ROLE_ID] = {
    "name": "Scholar",
    "type": "monthly",
    "amount": 50000,
    "cap_multiplier": 3,
    "reason": "monthly_patron_scholar",
}

CREDIT_ROLES[TEAM_ROLE_ID] = {
    "name": "Team",
    "type": "one_time",
    "amount": 5000,
    "reason": "team_role",
}
CREDIT_ROLES[RESEARCHER_ROLE_ID] = {
    "name": "Researcher",
    "type": "one_time",
    "amount": 3000,
    "reason": "researcher_role",
}
CREDIT_ROLES[ADEPTUS_MAJOR_ROLE_ID] = {
    "name": "Adeptus Major",
    "type": "one_time",
    "amount": 2000,
    "reason": "adeptus_major_role",
}
CREDIT_ROLES[ADEPTUS_MINOR_ROLE_ID] = {
    "name": "Adeptus Minor",
    "type": "one_time",
    "amount": 1500,
    "reason": "adeptus_minor_role",
}
CREDIT_ROLES[INITIATE_ROLE_ID] = {
    "name": "Initiate",
    "type": "one_time",
    "amount": 1000,
    "reason": "initiate_role",
}
CREDIT_ROLES[ADEPT_ROLE_ID] = {
    "name": "Adept",
    "type": "one_time",
    "amount": 500,
    "reason": "adept_role",
}
CREDIT_ROLES[NEOPHYTE_ROLE_ID] = {
    "name": "Neophyte",
    "type": "one_time",
    "amount": 300,
    "reason": "neophyte_role",
}
CREDIT_ROLES[ANCIENT_NERDS_ROLE_ID] = {
    "name": "Ancient Nerds",
    "type": "one_time",
    "amount": 300,
    "reason": "ancient_nerds_role",
}


def _highest_monthly_role(roles: list[str] | None) -> str | None:
    """Use one effective subscription for tier display, cycle changes and grants."""
    if not roles:
        return None
    return max(
        (rid for rid in roles if rid in CREDIT_ROLES and CREDIT_ROLES[rid]["type"] == "monthly"),
        key=lambda rid: CREDIT_ROLES[rid]["amount"],
        default=None,
    )


def get_user_tier(roles: list[str]) -> str:
    """Return the highest tier name for a user's roles.

    Priority: MEE6 Monetize tiers first, then Discord-only tiers.
    """
    monthly_role = _highest_monthly_role(roles)
    if monthly_role is not None:
        return CREDIT_ROLES[monthly_role]["name"].lower()
    # Discord-only tiers
    if FOUNDER_ROLE_ID in roles:
        return "founder"
    if TEAM_ROLE_ID in roles:
        return "team"
    if RESEARCHER_ROLE_ID in roles:
        return "researcher"
    if OG_NERD_ROLE_ID in roles:
        return "og_nerd"
    return "free"


# OAuth state is signed with API_SECRET_KEY (HMAC via PyJWT) so it survives
# API restarts. Previously a process-local dict — every deploy wiped pending
# logins and users mid-flow saw "invalid_state". JWT also gives us a built-in
# expiry check via `exp`, so no cleanup task is needed.
_OAUTH_STATE_TTL_SECONDS = 600
_OAUTH_STATE_AUDIENCE = "oauth_state"
# Browser-binding nonce (audit 2026-08-05, M3): the state JWT alone is valid
# in ANY browser — an attacker could complete their own OAuth flow inside a
# victim's session (login CSRF). The redirect sets this cookie; the state
# carries only the SHA-256 of its value; the callback requires both to match.
_OAUTH_NONCE_COOKIE = "an_oauth_nonce"

# Rate limit on OAuth redirects: 15 per minute per IP. Was 5/min, but legitimate
# users retrying after a flaky first attempt routinely tripped it.
_oauth_limiter = RateLimiter(max_requests=15, window_seconds=60, namespace="oauth_redirect")

# Rate limit on OAuth callbacks: 15 per minute per IP (prevent token exchange abuse)
_callback_limiter = RateLimiter(max_requests=15, window_seconds=60, namespace="oauth_callback")

_ALLOWED_RETURN_PATHS = frozenset(
    {
        "/",
        "/account.html",
        "/news.html",
        "/game.html",
        "/index.html",
        "/theo.html",
        "/cards.html",
        "/globe.html",
        "/search.html",
        "/library.html",
        "/knowledge.html",
        # Lyra's chat page is a build input of the same Vite app: same dist,
        # same vhost (ancientnerds-nginx-config), and /api/ is proxied on that
        # vhost too — same origin as every other entry. Without it, the chat
        # page's own login bounced the returner to /account.html.
        "/lyra.html",
        "/sites/",
        "/news-archive/",
        "/research/",
        "/articles/",
        # stats.ancientnerds.com: the Discord round trip ends here, where the
        # 120 s handoff cookie becomes the founder-only stats session.
        "/api/auth/stats-handoff",
    }
)

# The indexed pages live under generated paths (/sites/{country}/{slug},
# /news-archive/{slug}, …), so an exact allowlist cannot cover them. Five of
# six tested paths bounced the Discord returner to /account.html.
_ALLOWED_RETURN_PREFIXES = ("/sites/", "/news-archive/", "/research/", "/articles/")


def _is_allowed_return(return_to: object) -> TypeGuard[str]:
    """Whether return_to is a safe same-origin path to redirect to.

    The allowlist checks the path before the query and optional globe focus.
    A query string rides along because the returner
    needs its context back (/lyra.html?site=<uuid>, /globe.html?site=<uuid>).
    It is NOT byte-identical through the round trip: the response layer
    re-encodes it (measured 2026-09-20: "/globe.html?site=a b" becomes
    "site=a%20b", "türkiye" becomes "%C3%BC"). Nothing decodes it a second
    time. A query is not a redirect target and cannot change the origin, so it
    must never widen a check: every rejection below runs on the FULL string,
    before the allowlist lookup can short-circuit to True.

    Explicit checks, not a sanitiser: anything not recognised is rejected.
    "//evil.com" and "/\\evil.com" are protocol-relative URLs that browsers
    resolve to a different origin, and CR/LF would split the Location header
    even when they sit after the "?".

    These CR/LF rules are DEFENCE IN DEPTH, not the only wall: measured
    2026-09-20, a raw "\r\n" never reaches the wire anyway — RedirectResponse
    percent-encodes control characters, and both candidate HTTP layers reject
    them (h11 raises for CR/LF/VT/FF/NUL, httptools' HEADER_VALUE_RE covers
    [\x00-\x08\n-\x1f\x7f]). Characters outside that list (\x00, \x0b, \x0c,
    \x1b, \x7f) DO pass this function today and are stopped only by those
    layers. Keep the checks: the response layer is another project's code, and
    a future version that writes the header itself would lose them.
    """
    if not isinstance(return_to, str) or not return_to:
        return False
    # Reject on the full string first: a backslash or CR/LF (literal or
    # percent-encoded) in the QUERY would otherwise never be looked at again.
    if "\\" in return_to or any(c in return_to for c in "\r\n\t"):
        return False
    lowered = return_to.lower()
    if "%0d" in lowered or "%0a" in lowered:
        return False
    if not return_to.startswith("/") or return_to.startswith("//"):
        return False
    target, separator, fragment = return_to.partition("#")
    path = target.split("?", 1)[0]
    if separator:
        # Only the globe's canonical #focus=<UUID> deep link needs a fragment.
        if path != "/globe.html" or not re.fullmatch(
            r"focus=[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", fragment, re.IGNORECASE
        ):
            return False
    if path in _ALLOWED_RETURN_PATHS:
        return True
    return path.startswith(_ALLOWED_RETURN_PREFIXES)


def _create_oauth_state(return_to: str, nonce: str) -> str:
    """Create a signed CSRF state token bound to a browser nonce.

    Stateless — survives API restarts. The state embeds only the nonce's
    SHA-256; the raw nonce lives in an httpOnly cookie, so a state token is
    worthless outside the browser that started the flow.
    """
    if not jwt_auth.SECRET_KEY:
        raise RuntimeError("API_SECRET_KEY not set — cannot sign OAuth state")
    payload = {
        "aud": _OAUTH_STATE_AUDIENCE,
        "rt": return_to,
        "nh": hashlib.sha256(nonce.encode()).hexdigest(),
        "exp": datetime.now(UTC) + timedelta(seconds=_OAUTH_STATE_TTL_SECONDS),
        "iat": datetime.now(UTC),
    }
    return jwt.encode(payload, jwt_auth.SECRET_KEY, algorithm=jwt_auth.ALGORITHM)


def _consume_oauth_state(state: str, nonce_cookie: str | None) -> str | None:
    """Verify a signed state token + browser nonce, return return_to or None.

    Returns None for any failure (expired, tampered, wrong audience,
    return_to not in allowlist, missing/mismatched nonce cookie). A login
    link opened in a DIFFERENT browser than the one that started the flow
    has no nonce cookie and fails here by design — the user simply restarts
    the login. Callers redirect to /account.html?error=... on None.
    """
    if not state or not jwt_auth.SECRET_KEY:
        return None
    try:
        payload = jwt.decode(
            state,
            jwt_auth.SECRET_KEY,
            algorithms=[jwt_auth.ALGORITHM],
            audience=_OAUTH_STATE_AUDIENCE,
        )
    except jwt.PyJWTError:
        return None
    nonce_hash = payload.get("nh")
    if not isinstance(nonce_hash, str) or not nonce_cookie:
        return None
    if not hmac.compare_digest(nonce_hash, hashlib.sha256(nonce_cookie.encode()).hexdigest()):
        return None
    return_to = payload.get("rt")
    if not _is_allowed_return(return_to):
        return None
    return return_to


def _clamp_day(year: int, month: int, day: int) -> int:
    """Clamp a day to the max days in a given month (e.g. 31 in Feb → 28)."""
    return min(day, calendar.monthrange(year, month)[1])


def get_eligible_periods(anchor: datetime, now: datetime) -> list[str]:
    """Return period strings ("YYYY-MM") from anchor to now where the anniversary day has passed.

    Limited to the last 3 entries (accumulation window).
    """
    periods: list[str] = []
    anchor_day = anchor.day
    y, m = anchor.year, anchor.month

    while True:
        due_day = _clamp_day(y, m, anchor_day)
        due_date = datetime(y, m, due_day, tzinfo=UTC)
        if due_date > now:
            break
        periods.append(f"{y:04d}-{m:02d}")
        # Advance one month
        if m == 12:
            y += 1
            m = 1
        else:
            m += 1

    # Cap to last 3 periods (accumulation window)
    return periods[-3:]


def resolve_monthly_grant_period(
    period: str, anchor: datetime, existing_created_at: list[datetime]
) -> str | None:
    """Decide the grant_period key for a calendar period, or None to skip.

    A grant row for this calendar month may exist from a PREVIOUS
    subscription cycle: cancel + rejoin in the same month resets the anchor,
    and until 2026-08-06 the old row silently swallowed the new cycle's
    grant — a paying rejoiner received nothing until the next calendar month
    (audit finding M4). Rows created before the current anchor belong to an
    earlier cycle; the new cycle's grant gets a ".N"-suffixed period so the
    (user_id, reason, grant_period) unique constraint stays intact and
    legacy rows keep their plain "YYYY-MM" keys.
    """
    if anchor.tzinfo is None:
        anchor = anchor.replace(tzinfo=UTC)
    current_cycle = [
        c
        for c in existing_created_at
        if (c.replace(tzinfo=UTC) if c.tzinfo is None else c) >= anchor
    ]
    if current_cycle:
        return None  # this subscription cycle already got the period
    if not existing_created_at:
        return period
    return f"{period}.{len(existing_created_at)}"


def lock_or_register_user(
    session: Session, discord_id: str, username: str, avatar_hash: str | None, roles: list[str]
) -> tuple[DiscordUser, bool]:
    """Lock the account for login or the first chat debit, including a concurrent signup."""
    account = (
        session.query(DiscordUser).filter(DiscordUser.discord_id == discord_id).with_for_update()
    )
    user = account.first()
    if user is not None:
        return user, False

    # A missing row cannot be locked. If another login created it, wait for
    # that transaction and read its committed balance under the same lock.
    inserted = session.scalar(
        pg_insert(DiscordUser)
        .values(discord_id=discord_id, username=username, avatar_hash=avatar_hash, roles=roles)
        .on_conflict_do_nothing(index_elements=[DiscordUser.discord_id])
        .returning(DiscordUser.id)
    )
    return account.one(), inserted is not None


def _record_role_grant(
    session: Session, user: DiscordUser, reason: str, period: str, amount: int
) -> None:
    """Change the locked balance only if this exact grant was inserted."""
    inserted = session.scalar(
        pg_insert(CreditGrant)
        .values(
            user_id=user.id,
            reason=reason,
            grant_period=period,
            amount=amount,
            # PostgreSQL now() is the transaction start and can predate the
            # Python anchor, making a fresh grant look like a prior cycle.
            created_at=datetime.now(UTC),
        )
        .on_conflict_do_nothing(
            index_elements=[CreditGrant.user_id, CreditGrant.reason, CreditGrant.grant_period]
        )
        .returning(CreditGrant.id)
    )
    if inserted is not None:
        user.credits += amount
        logger.info(
            "Granted %s credits to %s (%s, period=%s)", amount, user.username, reason, period
        )


def process_credit_grants(session: Session, user: DiscordUser) -> None:
    """Evaluate and apply credit grants for all roles the user has.

    Handles one-time and capped monthly roles. Unlimited is a separate admin flag.
    Safe to call repeatedly — idempotent via app-level check + row lock on DiscordUser.
    """
    roles = user.roles or []
    now = datetime.now(UTC)

    highest_monthly_role = _highest_monthly_role(roles)

    for role_id, config in CREDIT_ROLES.items():
        if role_id not in roles:
            continue

        role_type = config["type"]
        reason = config["reason"]

        if role_type == "one_time":
            # Only these role reasons used NULL for a legacy one-time grant.
            # New rows use the explicit marker so the DB enforces uniqueness.
            existing = (
                session.query(CreditGrant)
                .filter(
                    CreditGrant.user_id == user.id,
                    CreditGrant.reason == reason,
                    or_(CreditGrant.grant_period == role_type, CreditGrant.grant_period.is_(None)),
                )
                .first()
            )
            if not existing:
                _record_role_grant(session, user, reason, role_type, config["amount"])

        elif role_type == "monthly":
            if role_id != highest_monthly_role:
                continue

            if user.grant_anchor_date is None:
                user.grant_anchor_date = now

            monthly_amount = config["amount"]
            cap_multiplier = config["cap_multiplier"]
            max_balance = monthly_amount * cap_multiplier

            for period in get_eligible_periods(user.grant_anchor_date, now):
                same_period = (
                    session.query(CreditGrant)
                    .filter(
                        CreditGrant.user_id == user.id,
                        CreditGrant.reason == reason,
                        CreditGrant.grant_period.like(f"{period}%"),
                    )
                    .all()
                )
                grant_period = resolve_monthly_grant_period(
                    period,
                    user.grant_anchor_date,
                    [g.created_at for g in same_period],
                )
                if grant_period is None:
                    continue

                effective = min(monthly_amount, max(0, max_balance - user.credits))
                if effective <= 0:
                    continue

                _record_role_grant(session, user, reason, grant_period, effective)


@router.get("/discord")
async def discord_oauth_redirect(req: Request, return_to: str | None = None):
    """Redirect user to Discord OAuth2 authorization page."""
    if not DISCORD_CLIENT_ID or not DISCORD_REDIRECT_URI:
        raise HTTPException(status_code=503, detail="Discord OAuth not configured")

    client_ip = get_client_ip(req)
    if not _oauth_limiter.check(client_ip):
        raise HTTPException(status_code=429, detail="Too many login attempts. Try again later.")

    # Allowlist return_to to prevent open redirect
    if not _is_allowed_return(return_to):
        return_to = "/account.html"

    nonce = secrets.token_urlsafe(32)
    state = _create_oauth_state(return_to, nonce)

    from urllib.parse import urlencode

    params = {
        "client_id": DISCORD_CLIENT_ID,
        "redirect_uri": DISCORD_REDIRECT_URI,
        "response_type": "code",
        "scope": "identify guilds.members.read guilds.join",
        "state": state,
        "prompt": "consent",
    }
    url = f"https://discord.com/api/oauth2/authorize?{urlencode(params)}"
    response = RedirectResponse(url=url)
    # samesite="lax" survives the top-level GET redirect back from Discord.
    response.set_cookie(
        key=_OAUTH_NONCE_COOKIE,
        value=nonce,
        max_age=_OAUTH_STATE_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=True,
        path="/",
    )
    return response


class _DiscordAnswerError(Exception):
    """Discord gave no usable answer. The text names the cause, never the answer's body."""

    def __init__(self, cause: str, status: int | None = None):
        super().__init__(cause)
        self.status = status


async def _discord_object(request: Awaitable[httpx.Response]) -> dict:
    """Return the JSON object of a 200 answer. Raise _DiscordAnswerError for anything else."""
    try:
        resp = await request
        if resp.status_code != 200:
            raise _DiscordAnswerError(f"status {resp.status_code}", resp.status_code)
        data = resp.json()
    except (httpx.HTTPError, ValueError) as exc:  # ValueError: neither JSON nor UTF-8
        raise _DiscordAnswerError(type(exc).__name__) from exc
    if not isinstance(data, dict):
        raise _DiscordAnswerError("not a JSON object")
    return data


async def _guild_member(client: httpx.AsyncClient, auth_headers: dict[str, str]) -> dict | None:
    """Return the user's member record, or None when Discord confirms there is none.

    Only a 404 is that confirmation. A rate limit or an outage says nothing about the
    membership and raises _DiscordAnswerError.
    """
    url = f"https://discord.com/api/v10/users/@me/guilds/{DISCORD_GUILD_ID}/member"
    try:
        return await _discord_object(client.get(url, headers=auth_headers))
    except _DiscordAnswerError as exc:
        if exc.status == 404:
            return None
        raise


async def _join_guild(client: httpx.AsyncClient, discord_id: str, access_token: str) -> bool:
    """Add the user to the guild via the bot token. False when Discord did not confirm it."""
    try:
        resp = await client.put(
            f"https://discord.com/api/v10/guilds/{DISCORD_GUILD_ID}/members/{discord_id}",
            headers={"Authorization": f"Bot {DISCORD_BOT_TOKEN}"},
            json={"access_token": access_token},
        )
    except httpx.HTTPError as exc:
        logger.warning("Auto-join failed for %s: %s", discord_id, type(exc).__name__)
        return False
    if resp.status_code not in (201, 204):
        logger.warning("Auto-join failed for %s: %s", discord_id, resp.status_code)
        return False
    logger.info("Auto-joined user %s to guild", discord_id)
    return True


@router.get("/discord/callback")
async def discord_oauth_callback(
    req: Request, code: str | None = None, state: str | None = None, error: str | None = None
):
    """Handle Discord OAuth2 callback."""
    client_ip = get_client_ip(req)
    if not _callback_limiter.check(client_ip):
        return RedirectResponse(url="/account.html?error=rate_limited")

    if error:
        return RedirectResponse(url="/account.html?error=access_denied")

    if not code or not state:
        return RedirectResponse(url="/account.html?error=missing_params")

    # Validate CSRF state + browser nonce. _consume_oauth_state returns None
    # for tampered, expired, unknown-return-to, or nonce-mismatched tokens.
    # The user sees one error code regardless of whether the state was
    # forged, stale, or opened in a different browser.
    return_to = _consume_oauth_state(state, req.cookies.get(_OAUTH_NONCE_COOKIE))
    if return_to is None:
        return RedirectResponse(url="/account.html?error=invalid_state")

    if not DISCORD_CLIENT_ID or not DISCORD_CLIENT_SECRET or not DISCORD_REDIRECT_URI:
        return RedirectResponse(url="/account.html?error=not_configured")

    async with httpx.AsyncClient() as client:
        # Exchange code for access token
        try:
            token_data = await _discord_object(
                client.post(
                    "https://discord.com/api/v10/oauth2/token",
                    data={
                        "grant_type": "authorization_code",
                        "code": code,
                        "redirect_uri": DISCORD_REDIRECT_URI,
                        "client_id": DISCORD_CLIENT_ID,
                        "client_secret": DISCORD_CLIENT_SECRET,
                    },
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
            )
        except _DiscordAnswerError as exc:
            logger.error("Discord token exchange failed: %s", exc)
            return RedirectResponse(url="/account.html?error=token_exchange_failed")

        access_token = token_data.get("access_token")
        if not access_token:
            return RedirectResponse(url="/account.html?error=no_access_token")

        auth_headers = {"Authorization": f"Bearer {access_token}"}

        # Fetch user info
        try:
            user_data = await _discord_object(
                client.get("https://discord.com/api/v10/users/@me", headers=auth_headers)
            )
        except _DiscordAnswerError as exc:
            logger.error("Discord user fetch failed: %s", exc)
            return RedirectResponse(url="/account.html?error=user_fetch_failed")

        discord_id = user_data.get("id")
        username = user_data.get("global_name") or user_data.get("username")
        if (
            not isinstance(discord_id, str)
            or not discord_id
            or not isinstance(username, str)
            or not username
        ):
            logger.error("Discord profile lacks an id or username")
            return RedirectResponse(url="/account.html?error=user_fetch_failed")
        avatar_hash = user_data.get("avatar")

        # Fetch guild member info for roles
        try:
            member = await _guild_member(client, auth_headers)
            if member is None and DISCORD_BOT_TOKEN:
                if await _join_guild(client, discord_id, access_token):
                    member = await _guild_member(client, auth_headers)
            # Look once more before gating the login on the membership.
            if member is None:
                member = await _guild_member(client, auth_headers)
        except _DiscordAnswerError as exc:
            logger.error("Discord member lookup failed: %s", exc)
            return RedirectResponse(url="/account.html?error=user_fetch_failed")
        if member is None:
            return RedirectResponse(url="/account.html?error=not_in_guild")

        # An empty list confirms a member with no roles. A missing list
        # cannot establish cancellation or reset the next paid cycle.
        roles = member.get("roles")
        if not jwt_auth.valid_discord_roles(roles):
            logger.error("Discord member response lacks a valid role list")
            return RedirectResponse(url="/account.html?error=user_fetch_failed")

    # Upsert user in database
    try:
        with get_session() as session:
            user, created = lock_or_register_user(session, discord_id, username, avatar_hash, roles)
            if not created:
                # Only a change of effective subscription starts a paid cycle.
                # Discord can keep lower roles during upgrades and downgrades.
                monthly_role = _highest_monthly_role(roles)
                if monthly_role is not None and monthly_role != _highest_monthly_role(user.roles):
                    user.grant_anchor_date = datetime.now(UTC)

                user.username = username
                user.avatar_hash = avatar_hash
                user.roles = roles
                user.last_login = datetime.now(UTC)
            # Evaluate and apply credit grants for all roles
            process_credit_grants(session, user)

            # Check login achievement
            from api.cardgame.achievements import check_achievements

            check_achievements(session, user.id, "login")

            jwt_token = create_token(str(user.id), discord_id)
    except Exception:
        logger.exception(f"Discord callback DB error for {discord_id} ({username})")
        return RedirectResponse(url="/account.html?error=server_error")

    response = RedirectResponse(url=return_to)
    response.set_cookie(
        key="an_auth_token",
        value=jwt_token,
        max_age=120,  # Short-lived: frontend reads it immediately on load
        httponly=False,  # nosemgrep: semgrep.python-cookie-httponly-false -- OAuth handoff cookie, 120s TTL, frontend must read it (CODE_AUDIT.md documented exception)
        samesite="lax",
        secure=True,
        path="/",
    )
    # Single-use: the nonce dies with the completed login, so a captured
    # callback URL cannot be replayed even in this browser.
    response.delete_cookie(_OAUTH_NONCE_COOKIE, path="/")
    return response


def _read_credit_account(session: Session, user_id: uuid.UUID) -> DiscordUser:
    """Recheck the account while reading its balance, as it may have been deleted."""
    user = session.query(DiscordUser).filter(DiscordUser.id == user_id).first()
    if user is None:
        raise HTTPException(status_code=401, detail="User not found")
    return user


@router.get("/me")
async def get_me(user: DiscordUser = Depends(get_current_user)):
    """Get current authenticated user profile."""
    try:
        # Role grants are applied at login or bot registration.
        # Capture everything needed while the session is open — attribute access
        # after the with-block raises DetachedInstanceError.
        with get_session() as session:
            db_user = _read_credit_account(session, user.id)
            credits = db_user.credits
            is_unlimited = db_user.is_unlimited
            grant_anchor_date = db_user.grant_anchor_date
            roles = db_user.roles or []

        avatar_url = None
        if user.avatar_hash:
            avatar_url = f"https://cdn.discordapp.com/avatars/{user.discord_id}/{user.avatar_hash}.png?size=128"

        is_founder = FOUNDER_ROLE_ID in roles
        tier = get_user_tier(roles)

        # Next grant date for monthly tiers
        next_grant_date = None
        if _highest_monthly_role(roles) is not None and grant_anchor_date:
            anchor = grant_anchor_date
            now = datetime.now(UTC)
            # Find next anniversary of anchor day
            y, m = now.year, now.month
            anchor_day = anchor.day
            due_day = _clamp_day(y, m, anchor_day)
            next_due = datetime(y, m, due_day, tzinfo=UTC)
            if next_due <= now:
                if m == 12:
                    y += 1
                    m = 1
                else:
                    m += 1
                due_day = _clamp_day(y, m, anchor_day)
                next_due = datetime(y, m, due_day, tzinfo=UTC)
            next_grant_date = next_due.isoformat()

        return {
            "id": str(user.id),
            "discord_id": user.discord_id,
            "username": user.username,
            "avatar_url": avatar_url,
            "roles": roles,
            "credits": credits,
            "is_unlimited": is_unlimited,
            "is_og_nerd": OG_NERD_ROLE_ID in roles,
            "is_founder": is_founder,
            "tier": tier,
            "next_grant_date": next_grant_date,
            "created_at": user.created_at.isoformat() if user.created_at else None,
        }
    except Exception:
        logger.exception("/me failed")
        raise


@router.get("/credits")
async def get_credits(user: DiscordUser = Depends(get_current_user)):
    """Get credits balance and recent usage history."""
    with get_session() as session:
        # Refresh credits from DB (in case it was deducted by another request)
        db_user = _read_credit_account(session, user.id)
        credits = db_user.credits
        is_unlimited = db_user.is_unlimited

        # Recent usage (last 20)
        usage = (
            session.query(TokenUsageLog)
            .filter(
                TokenUsageLog.user_id == user.id,
            )
            .order_by(TokenUsageLog.created_at.desc())
            .limit(20)
            .all()
        )

        usage_list = [
            {
                "input_tokens": u.input_tokens,
                "output_tokens": u.output_tokens,
                "voyage_tokens": u.voyage_tokens,
                "web_search_requests": u.web_search_requests,
                "credits_used": u.credits_used,
                "created_at": u.created_at.isoformat(),
            }
            for u in usage
        ]

        # Total credits granted
        grants = (
            session.query(CreditGrant)
            .filter(
                CreditGrant.user_id == user.id,
            )
            .all()
        )
        grants_list = [
            {
                "amount": g.amount,
                "reason": g.reason,
                "grant_period": g.grant_period,
                "created_at": g.created_at.isoformat(),
            }
            for g in grants
        ]

    return {
        "credits": credits,
        "is_unlimited": is_unlimited,
        "usage": usage_list,
        "grants": grants_list,
    }


@router.post("/logout")
async def logout():
    """No-op endpoint — JWT is stateless, frontend clears the token."""
    return {"ok": True}


# --- Founder Admin ---


# The most one founder request changes per user. The bulk grant preview reads it.
MAX_CREDIT_AMOUNT = 10_000_000


class _CreditRequest(BaseModel):
    amount: int

    @field_validator("amount")
    @classmethod
    def cap_amount(cls, v: int) -> int:
        return min(v, MAX_CREDIT_AMOUNT)


class CreditAdjustRequest(_CreditRequest):
    user_id: str
    action: str


class BulkCreditRequest(_CreditRequest):
    role_id: str


def _record_founder_adjustment(
    session: Session, user: DiscordUser, reason: str, old_credits: int
) -> None:
    # Founder actions are repeatable, even within one second. Only role
    # grants need a period key. History shows the signed change in balance.
    session.add(
        CreditGrant(
            user_id=user.id,
            amount=user.credits - old_credits,
            reason=reason,
            grant_period=None,
        )
    )


@router.get("/admin/users")
async def admin_list_users(
    _founder: DiscordUser = Depends(require_founder),
    q: str = Query(default="", max_length=100),
    role: str = Query(default="", max_length=500),
):
    """List users for admin panel. Optional search by username and/or role filter."""
    with get_session() as session:
        query = session.query(DiscordUser)
        if q:
            q_safe = _escape_ilike(q)
            query = query.filter(DiscordUser.username.ilike(f"%{q_safe}%", escape="\\"))
        if role:
            role_ids = [r.strip() for r in role.split(",") if r.strip()]
            if role_ids:
                from sqlalchemy import cast
                from sqlalchemy.dialects.postgresql import ARRAY, TEXT

                query = query.filter(DiscordUser.roles.op("?|")(cast(role_ids, ARRAY(TEXT))))
        users = query.order_by(DiscordUser.last_login.desc()).limit(100).all()

        return {
            "users": [
                {
                    "id": str(u.id),
                    "username": u.username,
                    "avatar_url": (
                        f"https://cdn.discordapp.com/avatars/{u.discord_id}/{u.avatar_hash}.png?size=64"
                        if u.avatar_hash
                        else None
                    ),
                    "credits": u.credits,
                    "is_unlimited": u.is_unlimited,
                    "is_founder": FOUNDER_ROLE_ID in (u.roles or []),
                    "is_og_nerd": OG_NERD_ROLE_ID in (u.roles or []),
                    "roles": u.roles or [],
                    "last_login": u.last_login.isoformat() if u.last_login else None,
                    "grant_anchor_date": u.grant_anchor_date.isoformat()
                    if u.grant_anchor_date
                    else None,
                }
                for u in users
            ]
        }


@router.post("/admin/credits")
async def admin_adjust_credits(
    body: CreditAdjustRequest,
    _founder: DiscordUser = Depends(require_founder),
):
    """Set, add, remove credits, or toggle unlimited for a user."""
    if body.action not in ("set", "add", "remove", "set_unlimited"):
        raise HTTPException(
            status_code=400, detail="action must be 'set', 'add', 'remove', or 'set_unlimited'"
        )
    if body.action != "set_unlimited" and body.amount < 0:
        raise HTTPException(status_code=400, detail="amount must be non-negative")

    try:
        target_user_id = uuid.UUID(body.user_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid user_id") from None

    with get_session() as session:
        user = (
            session.query(DiscordUser)
            .filter(
                DiscordUser.id == target_user_id,
            )
            .with_for_update()
            .first()
        )
        if not user:
            raise HTTPException(status_code=404, detail="User not found")

        old_credits = user.credits
        reason = "founder_grant"
        if body.action == "set_unlimited":
            user.is_unlimited = body.amount != 0
            reason = "unlimited_set" if user.is_unlimited else "unlimited_removed"
        elif body.action == "set":
            user.credits = body.amount
        elif body.action == "add":
            user.credits += body.amount
        elif body.action == "remove":
            user.credits = max(0, user.credits - body.amount)

        _record_founder_adjustment(session, user, reason, old_credits)
        session.flush()
        new_credits = user.credits
        is_unlimited = user.is_unlimited

    return {"ok": True, "new_credits": new_credits, "is_unlimited": is_unlimited}


@router.get("/admin/users/count-by-role")
async def admin_count_by_role(
    role_id: str = Query(..., max_length=50),
    _founder: DiscordUser = Depends(require_founder),
):
    """Count users that have a specific role and name the grant limit, for the bulk preview."""
    with get_session() as session:
        count = (
            session.query(DiscordUser)
            .filter(
                DiscordUser.roles.op("?")(role_id),
            )
            .count()
        )
    return {"count": count, "max_amount": MAX_CREDIT_AMOUNT}


@router.post("/admin/credits/bulk")
async def admin_bulk_credits(
    body: BulkCreditRequest,
    _founder: DiscordUser = Depends(require_founder),
):
    """Add credits to all users with a specific role."""
    if body.amount <= 0:
        raise HTTPException(status_code=400, detail="amount must be positive")

    with get_session() as session:
        users = (
            session.query(DiscordUser)
            .filter(
                DiscordUser.roles.op("?")(body.role_id),
            )
            .with_for_update()
            .all()
        )

        for u in users:
            old_credits = u.credits
            u.credits += body.amount
            _record_founder_adjustment(session, u, "bulk_role_grant", old_credits)

        session.flush()
        affected = len(users)

    return {"ok": True, "affected": affected}
