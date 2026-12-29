# SPDX-License-Identifier: AGPL-3.0-only
"""Shared schema of the credit ledger, usable before the database engine is set up.

Explicit periods distinguish one-time and monthly role grants (including renewal
suffixes). Repeatable events such as packs and stakes have a NULL period.
"""

GRANT_PERIOD_LENGTH = 10
GRANT_PERIOD_CONSTRAINT = "uq_credit_grants_user_reason_period"
