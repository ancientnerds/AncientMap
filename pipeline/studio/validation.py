"""JSON validation shared by the workstation and the API's Studio ledger."""

import math
from typing import TypeGuard


def is_number(value: object) -> TypeGuard[int | float]:
    """Only finite numbers can travel from Python's JSON decoder to the renderer."""
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
