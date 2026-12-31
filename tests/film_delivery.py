# SPDX-License-Identifier: AGPL-3.0-only
"""One small delivery of the film studio, for the tests of the film knowledge.

The film, the place and the book are invented: this repository is public, and a film of ours is
named nowhere before it is published. The rows have the form of real ones.
"""

from __future__ import annotations

import csv
import hashlib
import io
from typing import Any

FILM = "sample-hill-lamp"
TITLE = "An Invented Film"
SITE_ID = "5a3b1e00-0000-4000-8000-000000000001"
SITE_PAGE = "https://ancientnerds.com/sites/norway/sample-hill-5a3b1e00"
BOOK = "https://books.example.org/a-walk-to-sample-hill"
SCAN = "https://archive.org/details/walktosamplehill/page/62"
SOURCE = "J. Doe, A Walk to Sample Hill, chapter IV, p. 57"
SCRIPT = "They bent a hook of wire. | c2\nAnd then they set down the lamp. | c1 c2\n"
ROWS = [
    {
        "id": "c1",
        "claim": "They lit the keeper's room: 'then set the tin lamp on the shelf'",
        "source": SOURCE,
        "url": f"{BOOK} {SCAN}",
        "status": "confirmed",
        "as_of": "",
    },
    {
        "id": "c2",
        "claim": "The tool: 'a hook of wire bent over the rim'. So the film shows a hook",
        "source": SOURCE,
        "url": BOOK,
        "status": "confirmed on the scan",
        "as_of": "2026-12-30",
    },
    {
        "id": "x1",
        "claim": "against: the scene is 1.4 seconds long",
        "source": "our own count",
        "url": BOOK,
        "status": "confirmed",
        "as_of": "",
    },
    {
        "id": "x2",
        "claim": "The guide may have been a sailor",
        "source": "nobody",
        "url": BOOK,
        "status": "not confirmed",
        "as_of": "",
    },
]
FACTS = [
    {
        "id": "c1",
        "statement": "In 1911 the guides of J. Doe lit the store room at Sample Hill with a tin lamp.",
        "contested": False,
    },
    {
        "id": "c2",
        "statement": "The guides of J. Doe at Sample Hill lifted a lid with a hook of bent wire.",
        "contested": True,
    },
]
NOTE = {
    "kind": "missing",
    "field": "description",
    "page_says": "",
    "fact_ids": ["c1"],
    "note": "The page does not say that the room was lit in modern times.",
    "proposal": "In 1911 the guides of a traveller lit the store room with a tin lamp.",
}


def ledger(rows: list[dict[str, str]]) -> str:
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=list(ROWS[0]))
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def delivery(**changes: Any) -> dict[str, Any]:
    """A delivery that goes in with two facts, one row left out and one refused."""
    rows = [dict(row) for row in ROWS]
    # The first statement names the year, so its row has to.
    rows[0]["claim"] += ", in 1911"
    script = changes.get("script", SCRIPT)
    payload = {
        "film": FILM,
        "studio_film": None,
        "order": {
            "project": "an",
            "format": "short",
            "slug": FILM,
            "title": TITLE,
            "language": "en",
            "voice": "house",
            "script_sha256": hashlib.sha256(script.encode()).hexdigest(),
            "words": {"text": {"words": "yes, text and pictures", "date": "2026-12-31"}},
        },
        "script": script,
        "ledger_csv": ledger(rows),
        "site_page": SITE_PAGE,
        "video": None,
        "knowledge": {
            "facts": [dict(fact) for fact in FACTS],
            "left_out": [{"id": "x1", "reason": "it measures our picture"}],
            "page_notes": [dict(NOTE)],
        },
    }
    return {**payload, **changes}
