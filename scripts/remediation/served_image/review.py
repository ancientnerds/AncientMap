"""The site review's picture findings as the input of the re-check chain (campaign of 2026-12-21).

The site review (`site_review/run.py`) looks at the shown picture of every visible site. This module
makes the chain of D15 work on what it found, with the review as the first verdict and the re-check
on the web as the second:

    run.py read / precheck
    run.py derive-review    the pictures called wrong or unclear -> `OTHER_SITE_HEROES.jsonl`,
                            `SITES.txt`; what is not asked -> `REVIEW_NOT_ASKED.jsonl`
    run.py context / export-check --population review / ... / plan / accept

A picture is replaced or removed only when both verdicts say it is not this site
(`vision.review_result`; the other rows of its gallery: `plan._twice_denied`). So a picture the
review could only call unclear and the re-check denies is left `unsettled`: `derive-second` hands it
to a run of its own, where the first run's check is the first verdict and another agent's the
second. A picture the owner linked himself in 2025 that the review calls a view of the region or an
example of the type is not asked at all: it stays and is listed. `review-outcomes` writes what a run
settled as closing rows for `goal_status.py close`.

The chain runs once per finished block of the review, whose file keeps every earlier row. A finding
is asked once: `asked_before` reads the runs beside this one, and `REVIEW_NOT_ASKED.jsonl` names
what they made of it. The 47 heroes of D15 (`derive-sites`) follow the same rule (`old_verdicts`).

The review names one part of a site that is about another place. When that part is the picture, the
rest agrees and the picture does not wait: its record says `closes: [picture, identity]`, and what
settles the picture closes both findings.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterator, Mapping, Sequence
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
ROUNDS_FILE = "ROUNDS.jsonl"
NOT_ASKED_FILE = "REVIEW_NOT_ASKED.jsonl"
OUTCOMES_FILE = "REVIEW_OUTCOMES.jsonl"

ASPECT, IDENTITY = "picture", "identity"
#: What the outcome of a picture closes when the identity finding of its site is about it alone.
BOTH = (ASPECT, IDENTITY)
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
ASKED = "an earlier run has asked this finding"
#: The outcomes after which a site's identity is settled; `owner` and `no-source` leave it open.
SETTLES_IDENTITY = ("fixed", "confirmed")


def _by_site(rows: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    return {str(row["site_id"]): row for row in rows}


def read_review(review: Path) -> list[dict[str, Any]]:
    """The review's row of each site: its latest round."""
    latest: dict[str, dict[str, Any]] = {}
    for row in read_jsonl(review / REVIEW_FILE):
        known = latest.get(row["site_id"])
        if known is None or row["round"] > known["round"]:
            latest[row["site_id"]] = row
    return list(latest.values())


def read_snapshots(review: Path, rows: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    """The site of each review row as its own round read it. A review has a read per number, and a
    later round may have asked from a later one, which says nothing of the picture judged here."""
    read_of = {entry["round"]: entry["snapshot"] for entry in read_jsonl(review / ROUNDS_FILE)}
    asked: dict[str, set[str]] = {}
    for row in rows:
        asked.setdefault(read_of[row["round"]], set()).add(str(row["site_id"]))
    return {
        str(site["site_id"]): site
        for name, sites in asked.items()
        for site in read_jsonl(review / name)
        if site["site_id"] in sites
    }


def _only_the_picture(identity: Mapping[str, Any]) -> bool:
    """Whether the review doubts the identity of a site for its picture alone."""
    return identity["status"] in (WRONG, UNCLEAR) and identity["part"] == ASPECT


def _picture_finding(aspects: Mapping[str, Any]) -> Mapping[str, Any]:
    """What the review says of the picture; when it said so under identity alone, that."""
    found, identity = aspects[ASPECT], aspects[IDENTITY]
    if found["status"] in (WRONG, UNCLEAR) or not _only_the_picture(identity):
        return found
    return {
        "status": identity["status"],
        "why": "other_place",
        "seen": None,
        "detail": identity["detail"],
    }


def identity_open(
    rows: Sequence[Mapping[str, Any]], ledger: Sequence[Mapping[str, Any]]
) -> set[str]:
    """The sites whose identity the review calls wrong or unclear, without a ledger row
    (`goal_status.py close`) that settled it after the review: they get no new picture. A site whose
    picture alone is of another place is not one of them: another picture is what settles it."""
    settled: dict[str, datetime] = {}
    for line in ledger:
        if line["aspect"] == IDENTITY and line["outcome"] in SETTLES_IDENTITY:
            at, sid = datetime.fromisoformat(line["at"]), str(line["site_id"])
            settled[sid] = max(at, settled.get(sid, at))
    waiting = set()
    for row in rows:
        sid, reviewed = str(row["site_id"]), datetime.fromisoformat(row["at"])
        identity = row["aspects"][IDENTITY]
        doubted = identity["status"] in (WRONG, UNCLEAR) and not _only_the_picture(identity)
        if doubted and not (sid in settled and settled[sid] > reviewed):
            waiting.add(sid)
    return waiting


def _taken_up(run: Path) -> Iterator[tuple[dict[str, Any], str]]:
    """The pictures the other runs beside `run` took up, with what became of each: asked there, or
    listed as the owner's own link."""
    for other in sorted(p for p in run.resolve().parent.iterdir() if p != run.resolve()):
        if not (other / NOT_ASKED_FILE).is_file():
            continue
        checks = _by_site(read_jsonl(other / V.CHECK)) if (other / V.CHECK).exists() else {}
        heroes = other / RC.HEROES_FILE
        for row in read_jsonl(heroes) if heroes.exists() else ():
            check = checks.get(row["site_id"])
            result = "no answer imported yet" if check is None else V.review_result(check)
            yield row, f"{other.name}: {result}"
        for row in read_jsonl(other / NOT_ASKED_FILE):
            if row["reason"] == OWNER_LINK:
                yield row, f"{other.name}: listed for the owner"


def asked_before(run: Path, review: Path) -> dict[tuple[str, int], str]:
    """`(site id, review round) -> what became of it` for the findings of this review that the other
    runs beside `run` took up."""
    source = review.resolve().as_posix()
    return {
        (row["site_id"], row["review_round"]): result
        for row, result in _taken_up(run)
        if row.get("review") == source
    }


def old_verdicts(
    run: Path, heroes: Sequence[Mapping[str, Any]], identity_open: Collection[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The heroes of D15 to ask, and those not asked. Its verdict of 2026-09-30 is a first one only
    for a picture no run beside `run` took up: one a run has just confirmed would go on one answer."""
    taken = {row["image_id"]: result for row, result in _taken_up(run)}
    ask, left = [], []
    for hero in heroes:
        record = {**hero, "closes": [ASPECT]}
        if hero["image_id"] in taken:
            left.append(record | {"reason": ASKED, "result": taken[hero["image_id"]]})
        elif hero["site_id"] in identity_open:
            left.append(record | {"reason": IDENTITY_OPEN})
        else:
            ask.append(record)
    return ask, left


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
    asked: Mapping[tuple[str, int], str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The hero records of the review's wrong and unclear pictures, and the findings not asked.

    A record has the shape of `recheck.other_site_heroes`, so `run.py context` reads it as it is.
    A site the read no longer shows, or whose picture changed since the review, is not asked: the
    verdict is about another picture. Nor is a site of `identity_open`: what its picture has to
    show is not settled. Nor a finding of `asked` (`asked_before`): asking until somebody denies the
    picture would remove it on one answer. A reason this module does not know is refused."""
    asked = asked or {}
    heroes, left = [], []
    for row in sorted(rows, key=lambda r: str(r["site_id"])):
        sid, found = str(row["site_id"]), _picture_finding(row["aspects"])
        if found["status"] not in (WRONG, UNCLEAR):
            continue
        why = found["why"]
        if why not in FIRST_VERDICT:
            raise RC.RecheckError(f"{sid}: the review's reason {why!r} is not known here")
        record = {
            "image_id": row["picture_id"],
            "site_id": sid,
            "stage": FIRST_STAGE,
            "review_round": row["round"],
            "verdict": FIRST_VERDICT[why] if found["status"] == WRONG else UNCLEAR,
            "shows": found["seen"],
            "basis": found.get("detail") or found.get("quote"),
            "answered_by": row["by"],
            "model": row["model"],
            "closes": list(BOTH) if _only_the_picture(row["aspects"][IDENTITY]) else [ASPECT],
        }
        if (sid, row["round"]) in asked:
            result = asked[(sid, row["round"])]
            left.append(record | {"file": None, "reason": ASKED, "result": result})
            continue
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


def _fallen_back_on(run: Path) -> dict[str, dict[str, Any]]:
    """`site id -> its STAYS.jsonl row` for the sites a planned run left on a row that stays."""
    shows = {
        (want["site_id"], want["served_image_id"])
        for want in read_jsonl(run / PL.CHUNKS / PL.EXPECTED)
        if want["outcome"] == PL.REMOVED
    }
    rows = read_jsonl(run / PL.CHUNKS / PL.STAYS)
    return {r["site_id"]: r for r in rows if (r["site_id"], r["image_id"]) in shows}


def unsettled(state: ST.State, first: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The pictures the planned review run `first` left with one verdict against them, that answer
    being the first verdict of the new run: a served picture its check denied alone, and a gallery
    row the page fell back on that only one of the two replacement agents denied. A site that
    changed since - or whose chunk is not applied yet - is not asked."""
    judged = ("verdict", "basis", "answered_by", "model")
    checks = _checks(first)
    closes = {row["site_id"]: row["closes"] for row in read_jsonl(first / RC.HEROES_FILE)}
    found: list[tuple[dict[str, Any], str | None]] = []
    for check in checks:
        if V.review_result(check) == V.UNSETTLED:
            served = check["served"]
            record = {
                "image_id": served["image_id"] if served["kind"] == ST.GALLERY else None,
                "site_id": str(check["site_id"]),
                "stage": SECOND_STAGE,
                "file": served["file"],
                "shows": check["shows"],
            }
            found.append((record | {k: check[k] for k in judged}, served["url"]))
    for row in _fallen_back_on(first).values():
        if row["reason"] == PL.STAYS_DISPUTED:
            record = {k: row[k] for k in ("image_id", "site_id", "file")}
            record |= {"stage": V.STAGE_REPLACE, "shows": None}
            found.append((record | {k: row[k] for k in judged}, None))
    heroes, left = [], []
    for picture, url in sorted(found, key=lambda pair: pair[0]["site_id"]):
        sid = picture["site_id"]
        record = picture | {"closes": closes[sid]}
        if sid not in state.sites:
            left.append(record | {"reason": NOT_SHOWN})
        elif not _is_picture(_served(state, sid), record["image_id"], url):
            left.append(record | {"reason": CHANGED})
        else:
            heroes.append(record)
    return heroes, left


def write_derivation(
    run: Path,
    heroes: Sequence[Mapping[str, Any]],
    left: Sequence[Mapping[str, Any]],
    review: Path | None = None,
) -> dict[str, Any]:
    """The files of the re-check (`recheck.write_derivation`) and `REVIEW_NOT_ASKED.jsonl`. Without
    a picture to ask only the latter is written, and there is nothing to re-check. Findings of a
    `review` name it, so that the next block's run knows them (`asked_before`)."""
    if review is not None:
        source = {"review": review.resolve().as_posix()}
        heroes, left = [h | source for h in heroes], [r | source for r in left]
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
    which reads production: only the search (D17) or the owner's list closes that. An identity
    finding that is about the picture alone gets the picture's row as its own (`closes`). A run whose
    derivation found no picture to ask has no check and no plan: only its list is closed."""
    asked = (run / RC.HEROES_FILE).is_file()
    checks = _by_site(_checks(run)) if asked else {}
    planned = read_jsonl(run / PL.CHUNKS / PL.EXPECTED) if asked else []
    fallen_back = _fallen_back_on(run) if asked else {}
    closes = {r["site_id"]: r["closes"] for r in read_jsonl(run / RC.HEROES_FILE)} if asked else {}
    stamp_of = {sid: chunk.run_stamp for chunk in applied for sid in chunk.sites}
    rows, still = [], Counter[str]()

    def close(sid: str, outcome: str, by: str, evidence: dict[str, str]) -> None:
        rows.extend(
            {
                "site_id": sid,
                "aspect": aspect,
                "outcome": outcome,
                "evidence": evidence,
                "by": by,
                "at": now,
            }
            for aspect in closes[sid]
        )

    judged = {"path": (run / V.CHECK).resolve().as_posix()}
    listed = {"path": (run / NOT_ASKED_FILE).resolve().as_posix()}
    stayed = {"path": (run / PL.CHUNKS / PL.STAYS).resolve().as_posix()}
    for want in planned:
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
        elif outcome == PL.REMOVED and fallen_back[sid]["reason"] == PL.STAYS_DISPUTED:
            still["one verdict against the picture it shows now: derive-second"] += 1
        elif outcome == PL.REMOVED:
            close(sid, "owner", fallen_back[sid]["answered_by"], stayed)
        else:
            close(sid, "fixed", check["answered_by"], {"run_stamp": stamp_of[sid]})
    for row in read_jsonl(run / NOT_ASKED_FILE):
        if row["reason"] == OWNER_LINK:
            closes[row["site_id"]] = row["closes"]
            close(row["site_id"], "owner", row["answered_by"], listed)
        elif row["reason"] != ASKED:  # that run's own outcomes close it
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
