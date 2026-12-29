# SPDX-License-Identifier: AGPL-3.0-only
"""Who pays for a Theo run whose start nobody recorded in credit_hold (migration 0035).

Such a run is older than the migration, or an old API container took it while the deploy was
building. The owner's rule still holds: the state at the start of the run decides.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

from api.routes import theo
from api.services import theo_worker as worker
from pipeline import database
from tests.postgres.test_theo_cancellation import (
    COST,
    CREDIT_HOLD,
    OWNER,
    REQ,
    _founder,
    _run,
    _state,
    _wait_for_a_blocked_session,
)
from tests.postgres.test_theo_cancellation import research as research
from tests.postgres.test_theo_cancellation import submission as submission
from tests.postgres.test_theo_cancellation import submit as submit

pytestmark = pytest.mark.integration
STARTS = pytest.mark.parametrize(
    "unlimited", [False, True], ids=["started-limited", "started-unlimited"]
)
SUBMITTED = pytest.mark.parametrize("submitted", ["before-migration", "during-deploy"])


def _forget_the_start(engine, submitted):
    """Leave the row as the two old writers leave it. Neither knows credit_hold."""
    with engine.begin() as conn:
        if submitted == "before-migration":
            conn.exec_driver_sql("ALTER TABLE research_requests DROP COLUMN credit_hold")
            conn.exec_driver_sql(CREDIT_HOLD.read_text(encoding="utf-8"))
        else:
            conn.exec_driver_sql("UPDATE research_requests SET credit_hold = DEFAULT")


def _hold(engine):
    with engine.connect() as conn:
        return conn.exec_driver_sql("SELECT credit_hold FROM research_requests").scalar_one()


@STARTS
@SUBMITTED
@pytest.mark.parametrize("flipped", [False, True], ids=["same-flag", "flag-changed"])
@pytest.mark.parametrize("outcome", ["success", "defer"])
async def test_an_unrecorded_run_is_billed_by_its_start(
    research, submit, monkeypatch, unlimited, submitted, flipped, outcome
):
    """The account also holds credits for another request. They say nothing about this run."""
    await submit(unlimited=unlimited)
    if flipped:
        await _founder("set_unlimited", 0 if unlimited else 1)
    _forget_the_start(research, submitted)

    await _run(monkeypatch, research, outcome=outcome)

    assert _hold(research) == (0 if unlimited else COST)
    paid = COST if outcome == "success" and not unlimited else 0
    status = "researched" if outcome == "success" else "deferred"
    assert tuple(_state(research)) == (status, True, 3 * COST - paid, COST)


@STARTS
@SUBMITTED
async def test_an_unrecorded_deferred_run_goes_on_as_it_started(
    research, submit, monkeypatch, unlimited, submitted
):
    await submit(unlimited=unlimited)
    await _run(monkeypatch, research, outcome="quota")
    await _founder("set_unlimited", 0 if unlimited else 1)
    _forget_the_start(research, submitted)

    started = []
    await _run(monkeypatch, research, started=started)

    assert started == [("running", False, 3 * COST, COST if unlimited else 2 * COST)]
    paid = 0 if unlimited else COST
    assert tuple(_state(research)) == ("researched", True, 3 * COST - paid, COST)


@STARTS
@pytest.mark.parametrize("status", ["queued", "running"])
@pytest.mark.parametrize("flipped", [False, True], ids=["same-flag", "flag-changed"])
async def test_cancelling_an_unrecorded_run_returns_only_its_own_hold(
    research, submit, unlimited, status, flipped
):
    """A busy old worker keeps its run while the new API containers answer the DELETE."""
    await submit(unlimited=unlimited)
    with research.begin() as conn:
        conn.execute(text("UPDATE research_requests SET status=:status"), {"status": status})
    if flipped:
        await _founder("set_unlimited", 0 if unlimited else 1)
    _forget_the_start(research, "during-deploy")

    await theo.delete_research(REQ, None)

    assert tuple(_state(research)) == ("cancelled", True, 3 * COST, COST)


@STARTS
@pytest.mark.parametrize("status", ["paused", "failed"])
async def test_a_requeued_run_records_the_hold_it_takes(
    research, submit, monkeypatch, unlimited, status
):
    """The owner can put a stopped run back in the queue by hand."""
    await submit(unlimited=unlimited)
    with research.begin() as conn:
        conn.execute(
            text("UPDATE research_requests SET status=:status, reservation_released=TRUE"),
            {"status": status},
        )
        conn.execute(text("UPDATE discord_users SET reserved_credits=:cost"), {"cost": COST})
    _forget_the_start(research, "before-migration")
    with research.begin() as conn:
        conn.exec_driver_sql("UPDATE research_requests SET status='queued'")

    await _run(monkeypatch, research)

    assert _hold(research) == (0 if unlimited else COST)
    paid = 0 if unlimited else COST
    assert tuple(_state(research)) == ("researched", True, 3 * COST - paid, COST)


@pytest.mark.parametrize(
    "changes, unlimited, hold",
    [
        ([], False, COST),
        ([], True, 0),
        # The last change before the start names the state. What came later does not count.
        ([(-2, "unlimited_set"), (-1, "unlimited_removed"), (1, "unlimited_set")], True, COST),
        ([(-2, "unlimited_removed"), (-1, "unlimited_set"), (1, "unlimited_removed")], False, 0),
        # Setting the flag twice changes nothing.
        ([(-1, "unlimited_set"), (1, "unlimited_set")], True, 0),
        # Without an earlier one, the first later change replaced the state at the start.
        ([(1, "unlimited_set"), (2, "unlimited_removed")], False, COST),
        ([(1, "unlimited_removed"), (2, "unlimited_set")], True, 0),
        # Other entries of the ledger say nothing about the flag.
        ([(-1, "founder_grant"), (1, "founder_grant")], True, 0),
    ],
)
def test_the_founders_ledger_names_the_state_at_the_start(research, changes, unlimited, hold):
    with research.begin() as conn:
        conn.exec_driver_sql("UPDATE research_requests SET credit_hold = NULL")
        conn.execute(text("UPDATE discord_users SET is_unlimited=:flag"), {"flag": unlimited})
        # Another account's change in between must not count.
        conn.exec_driver_sql(
            "INSERT INTO discord_users (id, discord_id, username, credits) "
            "VALUES (gen_random_uuid(), 'other', 'Other', 0)"
        )
        for owner, hours, reason in [
            *((OWNER, hours, reason) for hours, reason in changes),
            ("other", -0.5, "unlimited_removed" if unlimited else "unlimited_set"),
        ]:
            conn.execute(
                text(
                    "INSERT INTO credit_grants (id, user_id, amount, reason, created_at) "
                    "SELECT gen_random_uuid(), u.id, 0, :reason, "
                    "r.created_at + :hours * INTERVAL '1 hour' "
                    "FROM discord_users u, research_requests r WHERE u.discord_id = :owner"
                ),
                {"owner": owner, "hours": hours, "reason": reason},
            )

    assert worker._claim_request(REQ) == "running"

    assert _hold(research) == hold


@pytest.mark.parametrize("recorded, unlimited", [(0, False), (COST, True)])
def test_a_recorded_start_is_never_decided_again(research, recorded, unlimited):
    with research.begin() as conn:
        conn.execute(text("UPDATE research_requests SET credit_hold=:hold"), {"hold": recorded})
        conn.execute(text("UPDATE discord_users SET is_unlimited=:flag"), {"flag": unlimited})

    worker._claim_request(REQ)

    assert _hold(research) == recorded


async def test_a_retry_waits_for_a_flag_change_and_keeps_its_start(research, submit):
    """The founder holds the account while an unrecorded run asks for its hold again."""
    await submit(unlimited=False)
    with research.begin() as conn:
        conn.exec_driver_sql(
            "UPDATE research_requests SET status='deferred', reservation_released=TRUE, "
            "credit_hold=NULL"
        )
        conn.execute(text("UPDATE discord_users SET reserved_credits=:cost"), {"cost": COST})

    with ThreadPoolExecutor(max_workers=1) as pool, database.get_session() as session:
        user = session.query(database.DiscordUser).with_for_update().one()
        user.is_unlimited = True
        session.add(database.CreditGrant(user_id=user.id, amount=0, reason="unlimited_set"))
        session.flush()
        claim = pool.submit(worker._claim_request, REQ)
        _wait_for_a_blocked_session(research)
        session.commit()
        assert claim.result(timeout=20) == "running"

    assert _hold(research) == COST
    assert tuple(_state(research)) == ("running", False, 3 * COST, 2 * COST)


def test_the_migration_claims_no_start_it_cannot_know(research):
    with research.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE research_requests DROP COLUMN credit_hold")
    for _ in range(2):
        with research.begin() as conn:
            conn.exec_driver_sql(CREDIT_HOLD.read_text(encoding="utf-8"))

    assert _hold(research) is None
    with research.connect() as conn:
        default = conn.exec_driver_sql(
            "SELECT column_default FROM information_schema.columns "
            "WHERE table_name = 'research_requests' AND column_name = 'credit_hold'"
        ).scalar_one()
    assert default is None
