# SPDX-License-Identifier: AGPL-3.0-only
"""Read complete record lists from NCEI's Hazel API, which serves them in pages."""

from collections.abc import Callable

from loguru import logger

from pipeline.ingesters.base import required_records
from pipeline.utils.http import fetch_with_retry

_HEADERS = {
    "Accept": "application/json",
    "User-Agent": "AncientNerds/1.0 (Research Platform; archaeological research)",
}


def fetch_hazel_json(url: str, timeout: int, params: dict | None = None) -> dict:
    response = fetch_with_retry(url, params=params, headers=_HEADERS, timeout=timeout)
    if response.status_code != 200:
        raise ValueError(f"{url} returned status {response.status_code}")
    return response.json()


def fetch_hazel_records(
    url: str,
    record_id: Callable[[dict], str | None],
    timeout: int,
    report_progress: Callable[[int, int, str], None],
) -> list[dict]:
    """Every record of a list. A missing page, record or ID is an error, not a shorter list."""
    records = []
    page = 1
    while True:
        data = fetch_hazel_json(url, timeout, params={"page": page})
        records.extend(required_records(data, "items"))
        total = data["totalItems"]
        logger.info(f"Page {page}/{data['totalPages']}: {len(records):,} of {total:,} records")
        report_progress(len(records), total, f"{len(records):,} records")
        if page >= data["totalPages"]:
            break
        page += 1

    ids = {record_id(record) for record in records}
    if None in ids:
        raise ValueError(f"{url} returned a record without an ID")
    if not len(ids) == len(records) == total:
        raise ValueError(
            f"{url} reported {total} records but sent {len(records)} with {len(ids)} different IDs"
        )
    return records
