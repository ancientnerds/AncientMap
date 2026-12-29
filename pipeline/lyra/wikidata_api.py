# SPDX-License-Identifier: AGPL-3.0-only
"""Wikidata's action API for Lyra. An outage raises: no answer is not an empty answer."""

from __future__ import annotations

import httpx

from pipeline.utils.http import HTTPError, fetch_with_retry

WIKIDATA_API_URL = "https://www.wikidata.org/w/api.php"


class WikidataUnavailable(RuntimeError):
    """Wikidata gave no usable answer, so nothing is known about the place.

    The radar leaves such a find due for the next run (site_identifier), the prospector
    counts it as a failed lookup (prospector/resolve.py).
    """


def _request(**params: str) -> dict:
    action = params["action"]
    try:
        data = fetch_with_retry(WIKIDATA_API_URL, params={**params, "format": "json"}).json()
    except (httpx.HTTPError, HTTPError, ValueError) as exc:
        raise WikidataUnavailable(f"Wikidata {action} failed: {exc}") from exc
    if not isinstance(data, dict):
        raise WikidataUnavailable(f"Wikidata {action} sent no object: {data!r:.200}")
    return data


def _result(data: dict, key: str, kind: type, action: str):
    """The part of the answer the caller asked for. An error object comes with HTTP 200."""
    if data.get("error") or not isinstance(data.get(key), kind):
        raise WikidataUnavailable(f"Wikidata {action} failed: {data.get('error') or data!r:.200}")
    return data[key]


def search_items(name: str, limit: int = 5) -> list[dict]:
    """The items wbsearchentities finds for an English name, best first."""
    action = "wbsearchentities"
    data = _request(action=action, search=name, language="en", limit=str(limit))
    return _result(data, "search", list, action)


def fetch_items(qids: list[str], **params: str) -> dict[str, dict]:
    """The items of a wbgetentities request by QID, at most 50 (the API's limit).

    An item Wikidata does not have is an answer: it is marked "missing", or the reply is
    the error "no-such-entity" and nothing is returned.
    """
    action = "wbgetentities"
    data = _request(action=action, ids="|".join(qids), **params)
    if (data.get("error") or {}).get("code") == "no-such-entity":
        return {}
    return _result(data, "entities", dict, action)
