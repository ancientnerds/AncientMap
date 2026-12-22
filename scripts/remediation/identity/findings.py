"""The site review's findings as the ids lane and the names lane read them, and what "later" means.

The review (`site_review/run.py`) runs in rounds, so a lane's answer may be older than the finding it
would close. `goal_status.py close` takes no closing row that is not later than the review, and one
bad row refuses the whole file. So a closing row is dated by its evidence - the last answer it rests on,
or the write that landed - never by the time a command ran, and a finding newer than that evidence is
not closed: the site is asked again (`export-moved`).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from identity import common


@dataclass(frozen=True)
class Finding:
    """When the review judged a site's aspect wrong or unclear, of an identity which part, and what it
    said (the first finding of the row): the first of the two checks a change rests on (D165)."""

    at: str
    part: str | None
    status: str | None = None
    detail: str = ""
    quote: str | None = None


def read_findings(path: Path | None, aspect: str) -> dict[str, Finding]:
    """`site -> its finding`, from the rows of `site_review/run.py findings --aspect A --out FILE`
    (each site's latest round). `None`: there is no review yet."""
    if path is None:
        return {}
    out = {}
    for row in common.read_jsonl(path):
        if row["aspect"] != aspect:
            raise common.IdentityError(
                f"{path} holds a finding about {row['aspect']!r}: make it with --aspect {aspect}"
            )
        first = row["findings"][0]
        out[row["site_id"]] = Finding(
            row["at"],
            first.get("part"),
            first.get("status"),
            first.get("detail") or "",
            first.get("quote"),
        )
    return out


def moment(text: str) -> datetime:
    """A time with its zone, as a lane writes it or as Postgres prints it."""
    at = datetime.fromisoformat(text)
    if at.tzinfo is None:
        raise common.IdentityError(f"{text!r} names no time zone")
    return at


def later(at: str, than: str) -> bool:
    return moment(at) > moment(than)


def current(
    second: Mapping[str, Mapping[str, Any]], *earlier: Mapping[str, Mapping[str, Any]]
) -> dict[str, Mapping[str, Any]]:
    """The decisions of a later stage that were answered after the earlier stages' decisions on the
    same site. One answered before was about a question that has been asked again since."""
    return {
        sid: d
        for sid, d in second.items()
        if all(sid in e and not later(e[sid]["answered_at"], d["answered_at"]) for e in earlier)
    }


def fresh_after(context: Mapping[str, Any], at: str) -> None:
    """Refuse to ask a site again on an export that is not newer than what made it necessary: the
    question would show the record as it was before."""
    if not later(context["exported_at"], at):
        raise common.IdentityError(
            f"{context['site_id']} ({context['name']}): the export was read {context['exported_at']}, "
            f"not after {at}, when the site was found to need another answer: run export.py (and the "
            "discovery built on it) first"
        )
