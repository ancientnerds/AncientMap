# SPDX-License-Identifier: AGPL-3.0-only
"""Row budgets for database queries and in-memory backfills."""

DEFAULT_IMAGE_SITE_LIMIT = 1_000_000


def row_limit(limit: int | None, default: int | None = None) -> int | None:
    """Keep an explicit zero and reject negative slices such as rows[:-1]."""
    if limit is None:
        return default
    if limit < 0:
        raise ValueError("Row limit must be non-negative")
    return limit
