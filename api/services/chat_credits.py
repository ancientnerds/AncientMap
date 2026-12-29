# SPDX-License-Identifier: AGPL-3.0-only
"""Credit availability and shared accounting for website and Discord chat."""

from math import ceil
from uuid import UUID

from sqlalchemy.orm import Session

from pipeline.database import DiscordUser, TokenUsageLog, get_session

CHAT_DEPOSIT = 1
LOW_CREDIT_THRESHOLD = 20
LOW_CREDIT_MAX_HISTORY = 5


def available_credits(user: DiscordUser) -> int:
    """Credits still spendable while Theo holds a research reservation."""
    return user.credits - user.reserved_credits


def take_chat_deposit(user: DiscordUser) -> bool:
    """Debit a locked account only when the deposit is available."""
    if available_credits(user) < CHAT_DEPOSIT:
        return False
    user.credits -= CHAT_DEPOSIT
    return True


def limit_chat_history(history: list[dict] | None, balance: int) -> list[dict] | None:
    """Bound the cost of a long conversation when little credit remains."""
    if history and balance < LOW_CREDIT_THRESHOLD:
        return history[-LOW_CREDIT_MAX_HISTORY:]
    return history


def _lock_account(session: Session, user_id: UUID) -> DiscordUser:
    return session.query(DiscordUser).filter(DiscordUser.id == user_id).with_for_update().one()


def refund_chat_deposit(user_id: UUID) -> None:
    """Undo the deposit when the stream or its final accounting failed."""
    with get_session() as session:
        _lock_account(session, user_id).credits += CHAT_DEPOSIT


def charge_chat(session: Session, user_id: UUID, tokens: dict) -> tuple[int, int]:
    """Record full token usage and return the actual debit and remaining balance.

    The deposit has already been paid. Another request can spend some of the
    remaining balance while the answer is being generated.
    """
    input_tokens = tokens["input"]
    output_tokens = tokens["output"]
    searches = tokens["web_search_requests"]
    cost = max(CHAT_DEPOSIT, ceil((input_tokens + output_tokens) / 100)) + 2 * searches

    user = _lock_account(session, user_id)
    additional = min(cost - CHAT_DEPOSIT, max(0, available_credits(user)))
    user.credits -= additional
    charged = CHAT_DEPOSIT + additional
    session.add(
        TokenUsageLog(
            user_id=user_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            voyage_tokens=tokens["voyage"],
            web_search_requests=searches,
            credits_used=charged,
        )
    )
    return charged, user.credits
