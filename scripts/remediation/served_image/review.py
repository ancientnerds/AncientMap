"""The site review's picture findings as the input of the re-check chain (campaign of 2026-12-21).

The site review (`site_review/run.py`) looks at the shown picture of every visible site. This module
makes the chain of D15 work on what it found, with the review as the first verdict and the re-check
on the web as the second:

    run.py read / precheck
    run.py derive-review    the pictures called wrong or unclear -> `OTHER_SITE_HEROES.jsonl`,
                            `SITES.txt`; what is not asked -> `REVIEW_NOT_ASKED.jsonl`
    run.py context / export-check --population review / ... / plan / accept

A picture is replaced or removed only when both verdicts say it is not this site
(`vision.review_result`). So a picture the review could only call unclear and the re-check denies
is left `unsettled`: `derive-second` hands it to a run of its own, where the first run's check is
the first verdict and another agent's the second. A picture the owner linked himself in 2025 that
the review calls a view of the region or an example of the type is not asked at all: it stays and is
listed. `review-outcomes` writes what a run settled as closing rows for `goal_status.py close`.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from gallery_audit import chunk_writer as CW
from phase3.run import read_jsonl

from served_image import plan as PL
from served_image import recheck as RC
from served_image import state as ST
from served_image import vision as V

#: The files of a review run (`site_review/run.py`) this module reads.
REVIEW_FILE = "REVIEW.jsonl"
SNAPSHOT_FILE = "SNAPSHOT.jsonl"
NOT_ASKED_FILE = "REVIEW_NOT_ASKED.jsonl"
OUTCOMES_FILE = "REVIEW_OUTCOMES.jsonl"

ASPECT = "picture"
WRONG, UNCLEAR = "wrong", V.UNCLEAR
FIRST_STAGE, SECOND_STAGE = "site-review", "served-check"
#: What each reason of a review's `wrong` picture says in the check's words.
FIRST_VERDICT = {
    "other_place": V.OTHER_SITE,
    "not_the_site": V.REGION_OR_TYPE,
    "region_or_type": V.REGION_OR_TYPE,
    "unreadable": UNCLEAR,
}
#: Why a finding is not asked.
OWNER_LINK = "the owner's own link shows the region or the type: it stays"
IDENTITY_OPEN = "the site's identity is open: its picture waits"
NOT_SHOWN = "the site is no longer shown"
CHANGED = "the page shows another picture than the one judged"


def _by_site(rows: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    return {str(row["site_id"]): row for row in rows}


def read_review(review: Path) -> tuple[list[dict[str, Any]], dict[str, Mapping[str, Any]]]:
    """The review's row of each site - its latest round - and the read its questions were made of."""
    latest: dict[str, dict[str, Any]] = {}
    for row in read_jsonl(review / REVIEW_FILE):
        known = latest.get(row["site_id"])
        if known is None or row["round"] > known["round"]:
            latest[row["site_id"]] = row
    return list(latest.values()), _by_site(read_jsonl(review / SNAPSHOT_FILE))


def _served(state: ST.State, sid: str) -> ST.Served:
    return ST.served_of(state.sites[sid], state.rows.get(sid, ()))


def _is_picture(served: ST.Served, image_id: int | None, url: str | None) -> bool:
    """Whether the page still shows the picture that was judged: the gallery row, or - for a site
    without one - the thumbnail's address."""
    if image_id is not None:
        return served.kind == ST.GALLERY and served.image_id == image_id
    return served.kind == ST.THUMBNAIL and served.url == url


def pictures_to_ask(
    state: ST.State,
    rows: Sequence[Mapping[str, Any]],
    snapshot: Mapping[str, Mapping[str, Any]],
    owner_links: Mapping[str, Mapping[str, Any]],
    identity_open: Collection[str] = (),
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The hero records of the review's wrong and unclear pictures, and the findings not asked.

    A record has the shape of `recheck.other_site_heroes`, so `run.py context` reads it as it is.
    A site the read no longer shows, or whose picture changed since the review, is not asked: the
    verdict is about another picture. Nor is a site of `identity_open`: what its picture has to
    show is not settled. A reason this module does not know is refused."""
    heroes, left = [], []
    for row in sorted(rows, key=lambda r: str(r["site_id"])):
        sid, found = str(row["site_id"]), row["aspects"][ASPECT]
        if found["status"] not in (WRONG, UNCLEAR):
            continue
        why = found["why"]
        if why not in FIRST_VERDICT:
            raise RC.RecheckError(f"{sid}: the review's reason {why!r} is not known here")
        record = {
            "image_id": row["picture_id"],
            "site_id": sid,
            "stage": FIRST_STAGE,
            "verdict": FIRST_VERDICT[why] if found["status"] == WRONG else UNCLEAR,
            "shows": found["seen"],
            "basis": found.get("detail") or found.get("quote"),
            "answered_by": row["by"],
            "model": row["model"],
        }
        if sid not in state.sites:
            left.append(record | {"file": None, "reason": NOT_SHOWN})
            continue
        served = _served(state, sid)
        record["file"] = served.file
        if not _is_picture(served, row["picture_id"], snapshot[sid]["picture"]["url"]):
            left.append(record | {"reason": CHANGED})
            continue
        if sid in identity_open:
            left.append(record | {"reason": IDENTITY_OPEN})
            continue
        link = RC.owner_link(owner_links, sid)
        if why == V.REGION_OR_TYPE and V.is_owner_link(served.as_json(), link):
            left.append(record | {"reason": OWNER_LINK})
            continue
        heroes.append(record)
    return heroes, left


def _checks(run: Path) -> list[dict[str, Any]]:
    """The check answers of a review run; the run of another population is refused."""
    if V.check_population(run) != V.REVIEW:
        raise RC.RecheckError(f"{run} is not a run of the site review's pictures")
    return read_jsonl(run / V.CHECK)


def unsettled(state: ST.State, first: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The pictures the review run `first` left with one verdict against them, that check being the
    first verdict of the new run; a site that changed since is not asked."""
    heroes, left = [], []
    for check in sorted(_checks(first), key=lambda c: str(c["site_id"])):
        if V.review_result(check) != V.UNSETTLED:
            continue
        sid, served = str(check["site_id"]), check["served"]
        record = {
            "image_id": served["image_id"] if served["kind"] == ST.GALLERY else None,
            "site_id": sid,
            "stage": SECOND_STAGE,
            "file": served["file"],
            **{k: check[k] for k in ("verdict", "shows", "basis", "answered_by", "model")},
        }
        if sid not in state.sites:
            left.append(record | {"reason": NOT_SHOWN})
        elif not _is_picture(_served(state, sid), record["image_id"], served["url"]):
            left.append(record | {"reason": CHANGED})
        else:
            heroes.append(record)
    return heroes, left


def write_derivation(
    run: Path, heroes: Sequence[Mapping[str, Any]], left: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """The files of the re-check (`recheck.write_derivation`) and `REVIEW_NOT_ASKED.jsonl`. Without
    a picture to ask only the latter is written, and there is nothing to re-check."""
    ST.write_text_once(run / NOT_ASKED_FILE, ST.jsonl_text(left))
    written = RC.write_derivation(run, heroes) if heroes else {"heroes": 0, "sites": 0}
    return written | {
        "first_verdicts": dict(sorted(Counter(h["verdict"] for h in heroes).items())),
        "not_asked": dict(sorted(Counter(r["reason"] for r in left).items())),
    }


# ------------------------------------------------------------------------------ the outcomes
def outcomes(
    run: Path, applied: Sequence[CW.Chunk], now: str
) -> tuple[list[dict[str, Any]], Counter[str]]:
    """The closing rows of a planned review run, and how many findings each reason leaves open.

    `applied` are the chunks written to production: a replaced or removed picture is closed by the
    journal stamp of its chunk. A site left without a picture is still a gap to `goal_status.py`,
    which reads production: only the search (D17) or the owner's list closes that."""
    checks = _by_site(_checks(run))
    stamp_of = {sid: chunk.run_stamp for chunk in applied for sid in chunk.sites}
    rows, still = [], Counter[str]()

    def close(sid: str, outcome: str, by: str, evidence: dict[str, str]) -> None:
        rows.append(
            {
                "site_id": sid,
                "aspect": ASPECT,
                "outcome": outcome,
                "evidence": evidence,
                "by": by,
                "at": now,
            }
        )

    judged = {"path": (run / V.CHECK).resolve().as_posix()}
    listed = {"path": (run / NOT_ASKED_FILE).resolve().as_posix()}
    for want in read_jsonl(run / PL.CHUNKS / PL.EXPECTED):
        sid, outcome = want["site_id"], want["outcome"]
        check = checks[sid]
        if outcome == PL.CONFIRMED:
            close(sid, "confirmed", check["answered_by"], judged | {"quote": check["basis"]})
        elif outcome == PL.KEPT:
            close(sid, "owner", check["answered_by"], judged)
        elif outcome == PL.UNSETTLED:
            still["one verdict against it: derive-second"] += 1
        elif sid not in stamp_of:
            still["planned, its chunk is not named as applied"] += 1
        else:
            close(sid, "fixed", check["answered_by"], {"run_stamp": stamp_of[sid]})
    for row in read_jsonl(run / NOT_ASKED_FILE):
        if row["reason"] == OWNER_LINK:
            close(row["site_id"], "owner", row["answered_by"], listed)
        else:
            still[row["reason"]] += 1
    return rows, still


def write_outcomes(run: Path, chunks: Sequence[Path]) -> dict[str, Any]:
    """`REVIEW_OUTCOMES.jsonl`, written anew at every call: it grows with the applied chunks."""
    applied = [CW.check_delivered(path) for path in chunks]
    rows, still = outcomes(run, applied, datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S+00:00"))
    (run / OUTCOMES_FILE).write_text(ST.jsonl_text(rows), encoding="utf-8", newline="\n")
    return {
        "closing": dict(sorted(Counter(r["outcome"] for r in rows).items())),
        "open": dict(sorted(still.items())),
        "file": (run / OUTCOMES_FILE).as_posix(),
    }
