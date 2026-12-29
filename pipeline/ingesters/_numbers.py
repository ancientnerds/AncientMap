# SPDX-License-Identifier: AGPL-3.0-only
"""Numeric conversions for source fields without units or thousands separators."""


def parse_float(value) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def parse_measurement(value) -> float | None:
    """NCEI and HolVol also use empty strings for missing measurements."""
    return None if value == "" else parse_float(value)


def parse_integer_measurement(value) -> int | None:
    number = parse_measurement(value)
    if number is None:
        return None
    try:
        return int(number)
    except ValueError:  # NaN
        return None
