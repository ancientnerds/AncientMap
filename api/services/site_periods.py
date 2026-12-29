# SPDX-License-Identifier: AGPL-3.0-only
"""Site period expressions for the API, from the same bands as categorize_period."""

from pipeline.utils.text import PERIOD_BUCKETS

# These are fixed labels from the code. Like categorize_period, compare upper
# bounds only and leave the last band open above.
PERIOD_LABEL_SQL = (
    "CASE WHEN period_start IS NULL THEN 'Unknown' "
    + " ".join(
        f"WHEN period_start < {upper} THEN '{label}'" for label, _, upper in PERIOD_BUCKETS[:-1]
    )
    + f" ELSE '{PERIOD_BUCKETS[-1][0]}' END"
)
