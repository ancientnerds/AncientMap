"""MiniMax exhaustion thresholds shared by Theo's watchdog and research preflight."""

import os

# The final five percent of the rolling window are reserved for other users of this key.
QUOTA_FREEZE_PCT = 5
# The separate weekly allowance can be exhausted even with a full rolling window.
QUOTA_WEEKLY_FREEZE_PCT = int(os.getenv("QUOTA_WEEKLY_FREEZE_PCT", "5"))
