"""Whether the campaign of 2026-12-21 has reached its goal, and its closing ledger.

`output/remediation/GOAL_2026-12-21.md`, section 0, as code: production (one read-only read) and the
campaign folder decide, nobody's word does.

    goal_status.py [status] [--out FILE]      the table; its last lines are ZIEL ERREICHT: JA, or
                                              ZIEL ERREICHT: NEIN and the open points. --out FILE: every
                                              open point as one JSON line (package, site, aspect)
    goal_status.py close --from FILE.jsonl    prove closing rows and append them to LEDGER.jsonl; one
                                              row that fails is named and nothing is appended (exit 1)
    goal_status.py draw --n 100 --seed N      the spot check's sites into SPOTCHECK.json

The campaign folder (`--campaign`, default `output/remediation/final-2026-12-21` of the main checkout):

    review/REVIEW.jsonl   the site review (`site_review/run.py import`), the latest round per site counts
    second/REVIEW.jsonl   the second look at a site through its articles in other languages, in the same
                          shape: a finding of it stands beside those of the review, with its own time
    LEDGER.jsonl          the closing rows, append-only; the latest row per site and aspect counts
    SPOTCHECK.json        {seed, n, drawn_at, sites: [{site_id, name, result}]}; the driver sets each
                          result to "ok", "unclear" or "error"
    lang-1/SITES.jsonl    the language check's sites (owner, 2026-12-24), frozen: {site_id, home, langs}, the
                          articles to read, the one in the language of the country first
    lang-1/READ.jsonl     one proven reading per site: {site_id, langs, at, extend, found}
    pages-4/LEFT.jsonl    the sites no page outside Wikipedia was read for on 2026-12-23, frozen
    pages-4/READ.jsonl    their reading since: {site_id, at, result: "ok" with url, or "no-source" with detail}
    CLOSEOUT.json         {"export_check": {"at", "raw"}, "card_stats_confirm": {"at", "raw"}}: when each
                          ran and the file with its raw output

A closing row is `{site_id, aspect, outcome, evidence, by, at}`; paths are absolute or relative to the
main checkout:

    fixed       evidence {"run_stamp": S}: the journal holds a write of S to a column of that aspect of
                that site (of identity: of the part the review named), later than the review row; S is
                no rollback, and no rollback of that cell came after it
    confirmed   evidence {"path": P, "quote": Q}: the file exists and holds the quote
    no-source   evidence {"path": P}: the research answer that found nothing citable
    owner       evidence {"path": P}: the owner list entry

What is open: a site without a review row; a `wrong` or `unclear` finding without a closing row later
than it; a gap production shows (no description or one under 300 characters, no card, picture, date,
type or source link) whose latest closing row is neither `no-source` nor `owner` - `fixed` and
`confirmed` never hide a gap that is still there, and a gap filled in production needs no row. A
`missing` finding is such a gap, so production alone decides it. A duplicate whose other record is no
longer visible is closed by that.

The language check is open for a site until its reading names every article it was given, until every
finding of that reading stands in `second/REVIEW.jsonl` (or the aspect is with the owner, or on record
without a source), and, where an article could add to a text under 450 characters (`extend: facts`), until
the text has 450 or a later row of the aspect `language` says how it ended: `fixed` (written anew, that is
all the articles carry), `no-source` or `owner`.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import shutil
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve()
for _root in (str(_HERE.parents[2]), str(_HERE.parent)):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from identity import common  # noqa: E402
from identity.export import QUIET, READ_ONLY_SET, SHOWN  # noqa: E402
from mechanical.plan import (  # noqa: E402
    PlanError,
    parse_tagged_export,
    psql_json_reader,
    sql_ids,
    tagged_export_script,
)
from opus_audit import quotes as Q  # noqa: E402
from prod_write import send  # noqa: E402
from run_files import now, write_json  # noqa: E402
from site_review import questions as QU  # noqa: E402
from site_review.run import latest  # noqa: E402

CAMPAIGN_SUBDIR = Path("output") / "remediation" / "final-2026-12-21"
CAMPAIGN_START = "2026-12-21"
REVIEW, LEDGER = Path("review") / "REVIEW.jsonl", "LEDGER.jsonl"
SECOND = Path("second") / "REVIEW.jsonl"
SPOTCHECK, CLOSEOUT = "SPOTCHECK.json", "CLOSEOUT.json"
LANGUAGE_SITES, LANGUAGE_READ = Path("lang-1") / "SITES.jsonl", Path("lang-1") / "READ.jsonl"
OUTSIDE_SITES, OUTSIDE_READ = Path("pages-4") / "LEFT.jsonl", Path("pages-4") / "READ.jsonl"

FIXED, CONFIRMED, NO_SOURCE, OWNER = "fixed", "confirmed", "no-source", "owner"
OUTCOMES = (FIXED, CONFIRMED, NO_SOURCE, OWNER)
#: The outcomes that close a gap production still shows.
CLOSES_GAP = frozenset({NO_SOURCE, OWNER})
ROW_KEYS = frozenset({"site_id", "aspect", "outcome", "evidence", "by", "at"})

MIN_DESCRIPTION = 300
#: How many sites the two rounds of 2026-12-24 have, as the owner's goal names them, and the length
#: (without the source markers) under which a text was to be added to.
LANGUAGE_COUNT, OUTSIDE_COUNT, SHORT_TEXT = 1594, 48, 450
SPOT_SITES, SPOT_ERRORS, SPOT_UNCLEAR = 100, 3, 10
SPOT_RESULTS = ("ok", "unclear", "error")
FREE_BYTES = 15 * 10**9
#: What the raw output of a close-out step must say (`static_export_check.py`; `mechanical/
#: card_stats.py --write` of the confirm wave).
CLOSEOUT_PROOF: Mapping[str, tuple[str, re.Pattern[str]]] = {
    "export_check": ("Exportprüfung", re.compile(r"^differing sites: 0\s*$", re.M)),
    "card_stats_confirm": ("card_stats-Bestätigungslauf", re.compile(r'"cells": 0\b')),
}

#: The columns that change which picture the page shows. A credit (author, licence), a size or a
#: title changes nothing of what is seen.
PICTURE_COLUMNS = (
    *(
        ("wiki_images", column)
        for column in (
            "filename", "original_url", "is_hero", "is_lead", "is_excluded", "sort_order", "site_id",
        )
    ),
    ("unified_sites", "thumbnail_url"),
)  # fmt: skip
#: What the review says is about another place (`questions.IDENTITY_PART`) -> the journalled cells
#: that change it. An external id is journalled as `value` of the row `<site>/<kind>`.
IDENTITY_COLUMNS: Mapping[str, tuple[tuple[str, str], ...]] = {
    "article": (("unified_sites", "source_url"), ("site_external_ids", "enwiki_title")),
    "item": (("site_external_ids", "wikidata_qid"),),
    "description": (("unified_sites", "description"),),
    "card": (("card_stats", "card_description"),),
    "picture": PICTURE_COLUMNS,
}
#: The two rounds of 2026-12-24: the article in another language, and a page outside Wikipedia.
LANGUAGE, OUTSIDE = "language", "outside"
#: Aspect -> the journalled columns that change what the review judged: of the period its start, the
#: band is made of it. The page prints the other names too, and the looks of 2026-12-23 judge them under
#: `name`: a foreign one is fixed when its row goes. Identity goes by its part.
ASPECT_COLUMNS: Mapping[str, tuple[tuple[str, str], ...]] = {
    "name": (("unified_sites", "name"), ("unified_site_names", "name")),
    "site_type": (("unified_sites", "site_type"),),
    "period": (("unified_sites", "period_start"),),
    "location": tuple(("unified_sites", column) for column in ("lat", "lon", "geom", "country")),
    "source_url": (("unified_sites", "source_url"),),
    "description": (("unified_sites", "description"),),
    "card": (("card_stats", "card_description"),),
    "picture": PICTURE_COLUMNS,
    "duplicate": (("unified_sites", "scope_status"),),
    "scope": (("unified_sites", "scope_status"),),
    LANGUAGE: (("unified_sites", "description"),),
}

#: A site of the insert lane (`insert_site/plan.py`: `source_record_id` is `d57-<item>`).
NEW_SITE = "new_site"
NEW_SITES = 37
_NEW_RECORD = re.compile(r"^d57-Q\d+\Z")

#: The packages of the goal file, section 2, with the aspects each one works on.
PACKAGES: Mapping[str, tuple[str, tuple[str, ...]]] = {
    "P1": ("Prüfung aller Sites", ("review",)),
    "P2": ("Karten", ("card",)),
    "P3": ("Beschreibungen", ("description",)),
    "P4": ("Identität, Dubletten, Scope", ("identity", "duplicate", "scope")),
    "P5": ("Felder", ("name", "site_type", "period", "location", "source_url")),
    "P6": ("Bilder", ("picture",)),
    "P7": ("Neue Sites", (NEW_SITE,)),
    "P8": ("Sprachabgleich", (LANGUAGE,)),
    "P9": ("Außenquelle gelesen", (OUTSIDE,)),
}
PACKAGE_OF = {aspect: package for package, (_, aspects) in PACKAGES.items() for aspect in aspects}

UNREVIEWED, WRONG, UNCLEAR, GAP = "ungeprüft", "falsch", "unklar", "Lücke"
KINDS = (WRONG, UNCLEAR, GAP)


class GoalError(ValueError):
    """The campaign folder or the request is not one this command can work on."""


# ------------------------------------------------------------------------------------ production
SITES_SQL = rf"""
SELECT u.id::text AS site_id, u.name, u.source_record_id,
       length(btrim(coalesce(u.description, ''))) AS description_chars,
       length(btrim(regexp_replace(
         coalesce(u.description, ''), '\s*\[\d+(,\s*\d+)*\]', '', 'g'
       ))) AS plain_chars,
       coalesce(btrim(c.card_description), '') <> '' AS has_card,
       coalesce(u.thumbnail_url, '') <> '' OR EXISTS (
         SELECT 1 FROM wiki_images w WHERE w.site_id = u.id AND w.is_excluded IS NOT TRUE
       ) AS has_picture,
       u.period_start IS NOT NULL AS has_period,
       coalesce(btrim(u.site_type), '') <> '' AS has_type,
       coalesce(btrim(u.source_url), '') <> '' AS has_source
  FROM unified_sites u
  LEFT JOIN card_stats c ON c.site_id = u.id
 WHERE {SHOWN}
 ORDER BY u.id"""
WRITES_SQL = f"""
SELECT count(*) AS writes, max(l.applied_at)::text AS last_write
  FROM remediation_change_log l WHERE l.applied_at >= '{CAMPAIGN_START}'"""


@dataclass(frozen=True)
class Live:
    """What production shows: the visible sites, and the last journalled write of the campaign."""

    sites: Mapping[str, Mapping[str, Any]]
    writes: int
    last_write: str | None
    read_at: str


def live_script() -> str:
    parts = (("site", SITES_SQL), ("journal", WRITES_SQL))
    return QUIET + READ_ONLY_SET + tagged_export_script(parts).removeprefix(QUIET)


def read_live() -> Live:
    proc = send(live_script(), rows=True, timeout=120)
    if proc.returncode != 0:
        raise GoalError(f"the read failed (psql exit {proc.returncode}): {proc.stderr.strip()}")
    return parse_live(proc.stdout)


def parse_live(text: str) -> Live:
    rows, read_at = parse_tagged_export(text, ("site", "journal"))
    if not rows["site"]:
        raise GoalError("the read holds no visible site: production did not answer")
    [journal] = rows["journal"]
    return Live(
        {row["site_id"]: row for row in rows["site"]},
        journal["writes"],
        journal["last_write"],
        read_at,
    )


def gaps(site: Mapping[str, Any]) -> dict[str, str]:
    """Aspect -> the gap production shows at a visible site."""
    out = {}
    if not site["description_chars"]:
        out["description"] = "keine Beschreibung"
    elif site["description_chars"] < MIN_DESCRIPTION:
        out["description"] = f"Beschreibung unter {MIN_DESCRIPTION} Zeichen"
    for aspect, column, text in (
        ("card", "has_card", "kein Kartentext"),
        ("picture", "has_picture", "kein Bild"),
        ("period", "has_period", "keine Datierung"),
        ("site_type", "has_type", "kein Typ"),
        ("source_url", "has_source", "kein Quellenlink"),
    ):
        if not site[column]:
            out[aspect] = text
    return out


# ------------------------------------------------------------------------------------ the points
def moment(text: str) -> datetime:
    """A time with its zone: `2026-12-22T10:00:00+00:00`, or as Postgres prints it."""
    at = datetime.fromisoformat(text)
    if at.tzinfo is None:
        raise ValueError(f"{text!r} names no time zone")
    return at


@dataclass(frozen=True)
class Point:
    """One open point of one site."""

    site_id: str
    name: str
    aspect: str
    kind: str
    detail: str

    @property
    def package(self) -> str:
        return PACKAGE_OF[self.aspect]


def closing_rows(
    ledger: Iterable[Mapping[str, Any]],
) -> dict[tuple[str, str], Mapping[str, Any]]:
    """(site, aspect) -> its latest closing row; of two at the same time the later line."""
    out: dict[tuple[str, str], Mapping[str, Any]] = {}
    for row in ledger:
        key = (row["site_id"], row["aspect"])
        if key not in out or moment(row["at"]) >= moment(out[key]["at"]):
            out[key] = row
    return out


def standing(
    review: Iterable[Mapping[str, Any]], second: Iterable[Mapping[str, Any]] = ()
) -> dict[str, dict[str, Any]]:
    """Site id -> its review row, every aspect with the time it was judged. A finding of the second look
    takes the place of the review's word on that aspect; what the second look did not name stays."""
    out = {
        sid: {**row, "aspects": {a: {**e, "at": row["at"]} for a, e in row["aspects"].items()}}
        for sid, row in latest(review).items()
    }
    for row in second:
        if row["site_id"] not in out:
            raise GoalError(f"{SECOND}: {row['site_id']} has no review row")
        for aspect, entry in row["aspects"].items():
            known = out[row["site_id"]]["aspects"].get(aspect)
            if QU.finding_status(entry) is not None and (
                known is None or moment(row["at"]) > moment(known["at"])
            ):
                out[row["site_id"]]["aspects"][aspect] = {**entry, "at": row["at"]}
    return out


def judged_at(found: Mapping[str, Any], aspect: str) -> str:
    """When the aspect of a `standing` row was judged; an aspect it does not name, with the row."""
    return str(found["aspects"].get(aspect, found)["at"])


def _detail(entry: Mapping[str, Any]) -> str:
    parts = [*entry.get("sentences", []), *entry.get("claims", [])]
    said = [entry.get("detail"), *(p.get("detail") for p in parts if p["status"] != QU.OK)]
    return " ".join(str(text) for text in said if text)


def open_points(
    live: Live,
    review: Sequence[Mapping[str, Any]],
    ledger: Sequence[Mapping[str, Any]],
    second: Sequence[Mapping[str, Any]] = (),
) -> list[Point]:
    reviews = standing(review, second)
    closed = closing_rows(ledger)
    out: list[Point] = []
    for sid, site in live.sites.items():
        name = site["name"]
        for aspect, text in gaps(site).items():
            row = closed.get((sid, aspect))
            if row is None or row["outcome"] not in CLOSES_GAP:
                out.append(Point(sid, name, aspect, GAP, text))
        found = reviews.get(sid)
        if found is None:
            out.append(Point(sid, name, "review", UNREVIEWED, "keine Prüfzeile"))
            continue
        for aspect, entry in found["aspects"].items():
            status = QU.finding_status(entry)
            if status is None or status == QU.MISSING:
                continue
            row = closed.get((sid, aspect))
            if row is not None and moment(row["at"]) > moment(entry["at"]):
                continue
            if aspect == "duplicate" and entry.get("of") and entry["of"] not in live.sites:
                continue
            kind = WRONG if status == QU.WRONG else UNCLEAR
            out.append(Point(sid, name, aspect, kind, _detail(entry)))
    return out


@dataclass(frozen=True)
class Rounds:
    """The two rounds of 2026-12-24: the frozen lists and what was read of them."""

    language: Sequence[Mapping[str, Any]] = ()
    language_read: Sequence[Mapping[str, Any]] = ()
    outside: Sequence[Mapping[str, Any]] = ()
    outside_read: Sequence[Mapping[str, Any]] = ()

    def problems(self) -> list[str]:
        """A list that is not the one the goal names: a round cannot be done over fewer sites."""
        return [
            f"{title}: die Liste hat {number(found)} statt {number(count)} Sites"
            for title, found, count in (
                ("Sprachabgleich", len({r["site_id"] for r in self.language}), LANGUAGE_COUNT),
                ("Außenquelle", len({r["site_id"] for r in self.outside}), OUTSIDE_COUNT),
            )
            if found != count
        ]


def language_problem(
    asked: Mapping[str, Any],
    read: Mapping[str, Any] | None,
    site: Mapping[str, Any],
    closed: Mapping[tuple[str, str], Mapping[str, Any]],
    taken_in: frozenset[tuple[str, str]],
) -> tuple[str, str] | None:
    """Kind and text of what is open of the language check of one site, or `None`."""
    sid = asked["site_id"]
    if read is None or not set(asked["langs"]) <= set(read["langs"]):
        return UNREVIEWED, f"nicht gegen den Artikel in {', '.join(asked['langs'])} geprüft"
    later = {
        aspect
        for (owner, aspect), row in closed.items()
        if owner == sid and (row["outcome"] in CLOSES_GAP or moment(row["at"]) > moment(read["at"]))
    }
    for found in read["found"]:
        aspect, result = found.split(":")
        if result != "settled" and (sid, aspect) not in taken_in and aspect not in later:
            return UNCLEAR, f"Befund zu {aspect} nicht übernommen"
    row = closed.get((sid, LANGUAGE))
    ended = row is not None and moment(row["at"]) > moment(read["at"])
    if read["extend"] == "facts" and site["plain_chars"] < SHORT_TEXT and not ended:
        return GAP, f"unter {SHORT_TEXT} Zeichen, die Artikel geben mehr her"
    return None


def round_points(
    live: Live,
    rounds: Rounds,
    ledger: Sequence[Mapping[str, Any]],
    second: Sequence[Mapping[str, Any]] = (),
) -> list[Point]:
    """What is open of the two rounds, over the sites of their lists that are still visible."""
    closed: dict[str, dict[tuple[str, str], Mapping[str, Any]]] = defaultdict(dict)
    for key, row in closing_rows(ledger).items():
        closed[key[0]][key] = row
    read = {row["site_id"]: row for row in rounds.language_read}
    taken_in = frozenset(
        (row["site_id"], aspect)
        for row in second
        if Path(row.get("handoff", "")).name == LANGUAGE_READ.parent.name
        for aspect in row["aspects"]
    )
    out = []
    for asked in rounds.language:
        sid = asked["site_id"]
        if sid not in live.sites:
            continue
        site = live.sites[sid]
        problem = language_problem(asked, read.get(sid), site, closed[sid], taken_in)
        if problem is not None:
            out.append(Point(sid, site["name"], LANGUAGE, *problem))
    seen = {row["site_id"] for row in rounds.outside_read}
    out += [
        Point(sid, live.sites[sid]["name"], OUTSIDE, UNREVIEWED, "keine Außenquelle gelesen")
        for sid in (row["site_id"] for row in rounds.outside)
        if sid in live.sites and sid not in seen
    ]
    return out


def new_sites_open(live: Live, ledger: Sequence[Mapping[str, Any]]) -> int:
    """How many of the 37 new sites (D164) are neither visible nor closed."""
    records = {str(site["source_record_id"]) for site in live.sites.values()}
    done = {record for record in records if _NEW_RECORD.match(record)}
    done |= {
        row["site_id"]
        for (_, aspect), row in closing_rows(ledger).items()
        if aspect == NEW_SITE and row["outcome"] in CLOSES_GAP
    }
    return max(NEW_SITES - len(done), 0)


# ------------------------------------------------------------------------ spot check and close-out
def spot_problems(spot: Mapping[str, Any] | None, last_write: str | None) -> tuple[str, list[str]]:
    """The spot check's line of the table and what keeps it from passing."""
    if spot is None:
        return "nicht gezogen", ["Stichprobe: noch nicht gezogen"]
    tally = Counter(row["result"] for row in spot["sites"])
    unknown = sorted(str(r) for r in tally if r is not None and r not in SPOT_RESULTS)
    if unknown:
        raise GoalError(f"{SPOTCHECK}: {unknown} is no result of {list(SPOT_RESULTS)}")
    line = (
        f"Seed {spot['seed']}, {len(spot['sites'])} Sites: {tally['error']} mit Fehler, "
        f"{tally['unclear']} unklar, {tally[None]} ungelesen"
    )
    problems = []
    if len({row["site_id"] for row in spot["sites"]}) < SPOT_SITES:
        problems.append(f"Stichprobe: weniger als {SPOT_SITES} Sites")
    if tally[None]:
        problems.append(f"Stichprobe: {tally[None]} Sites ungelesen")
    if tally["error"] > SPOT_ERRORS:
        problems.append(f"Stichprobe: {tally['error']} Sites mit Fehler (höchstens {SPOT_ERRORS})")
    if tally["unclear"] > SPOT_UNCLEAR:
        problems.append(f"Stichprobe: {tally['unclear']} Sites unklar (höchstens {SPOT_UNCLEAR})")
    if last_write is not None and moment(spot["drawn_at"]) <= moment(last_write):
        problems.append("Stichprobe: vor dem letzten Produktionswrite gezogen")
    return line, problems


def closeout_problems(
    record: Mapping[str, Any], last_write: str | None, root: Path
) -> tuple[str, list[str]]:
    done, problems = [], []
    for step, (title, proof) in CLOSEOUT_PROOF.items():
        entry = record.get(step)
        if entry is None:
            problems.append(f"{title}: nicht protokolliert")
            continue
        raw = root / entry["raw"]
        if not raw.is_file():
            problems.append(f"{title}: Rohausgabe {entry['raw']} fehlt")
        elif not proof.search(raw.read_text(encoding="utf-8")):
            problems.append(f"{title}: Rohausgabe zeigt kein sauberes Ergebnis")
        elif last_write is not None and moment(entry["at"]) <= moment(last_write):
            problems.append(f"{title}: älter als der letzte Produktionswrite")
        else:
            done.append(title)
    return f"{len(done)} von {len(CLOSEOUT_PROOF)} Nachweisen", problems


@dataclass(frozen=True)
class Machine:
    """The state of the workstation the close-out asks for."""

    changed_files: int
    free_bytes: int


def read_machine(root: Path) -> Machine:
    proc = common.run_git(root, "status", "--porcelain", "--untracked-files=no")
    if proc.returncode != 0:
        raise GoalError(f"git status failed: {proc.stderr.strip()}")
    return Machine(len(proc.stdout.splitlines()), shutil.disk_usage("C:/").free)


def machine_problems(machine: Machine) -> tuple[str, list[str]]:
    free = machine.free_bytes / 10**9
    problems = []
    if machine.changed_files:
        problems.append(f"Git: {machine.changed_files} geänderte Dateien nicht committet")
    if machine.free_bytes <= FREE_BYTES:
        problems.append(f"C: nur {free:.0f} GB frei (mehr als {FREE_BYTES // 10**9} nötig)")
    return f"{machine.changed_files} geänderte Dateien, C: {free:.0f} GB frei", problems


# ------------------------------------------------------------------------------------ the status
@dataclass(frozen=True)
class Campaign:
    """The campaign folder, as read. A file that is not there yet is a step not taken yet, and the
    status says so."""

    review: Sequence[Mapping[str, Any]]
    ledger: Sequence[Mapping[str, Any]]
    spot: Mapping[str, Any] | None
    closeout: Mapping[str, Any]
    second: Sequence[Mapping[str, Any]] = ()
    rounds: Rounds = Rounds()


def _rows(path: Path) -> list[dict[str, Any]]:
    return common.read_jsonl(path) if path.exists() else []


def _document(path: Path) -> dict[str, Any] | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def read_campaign(folder: Path) -> Campaign:
    if not folder.is_dir():
        raise GoalError(f"{folder} is not a campaign folder")
    return Campaign(
        _rows(folder / REVIEW),
        _rows(folder / LEDGER),
        _document(folder / SPOTCHECK),
        _document(folder / CLOSEOUT) or {},
        _rows(folder / SECOND),
        Rounds(*(
            _rows(folder / name)
            for name in (LANGUAGE_SITES, LANGUAGE_READ, OUTSIDE_SITES, OUTSIDE_READ)
        )),
    )  # fmt: skip


def number(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def round_lines(rounds: Rounds, live: Live) -> list[str]:
    """How far the two rounds are, in one line each."""
    out = []
    for title, asked, read in (
        ("Sprachabgleich", rounds.language, rounds.language_read),
        ("Außenquelle", rounds.outside, rounds.outside_read),
    ):
        ids = {row["site_id"] for row in asked}
        done = {row["site_id"] for row in read} & ids
        gone = len(ids - set(live.sites))
        out.append(
            f"{title}: {number(len(done))} von {number(len(ids))} Sites gelesen"
            + (f", {gone} nicht mehr sichtbar" if gone else "")
        )
    return out


def status_lines(
    live: Live, campaign: Campaign, machine: Machine, root: Path
) -> tuple[list[str], list[Point]]:
    """The German table with its verdict, at most 40 lines, and every open point behind it."""
    points = open_points(live, campaign.review, campaign.ledger, campaign.second)
    unreviewed = sum(1 for point in points if point.kind == UNREVIEWED)
    points += round_points(live, campaign.rounds, campaign.ledger, campaign.second)
    new_open = new_sites_open(live, campaign.ledger)
    visible = len(live.sites)
    lines = [
        f"Stand {live.read_at[:16]} UTC: {number(visible)} sichtbare Sites, "
        f"{number(visible - unreviewed)} geprüft",
        f"Writes seit {CAMPAIGN_START}: {number(live.writes)}, letzter "
        f"{live.last_write[:16] if live.last_write else 'keiner'}",
        "",
        f"{'Paket':<32}{'offene Sites':>13}{WRONG:>9}{UNCLEAR:>9}{GAP:>9}",
    ]
    problems = []
    for package, (title, _) in PACKAGES.items():
        mine = [point for point in points if point.package == package]
        count = new_open if package == "P7" else len({point.site_id for point in mine})
        kinds = Counter(point.kind for point in mine)
        shown = mine and package not in ("P1", "P9")
        cells = [number(kinds[kind]) if shown else "" for kind in KINDS]
        lines.append(
            f"{package + ' ' + title:<32}{number(count):>13}"
            + "".join(f"{cell:>9}" for cell in cells)
        )
        if count:
            problems.append(f"{package} {title}: {number(count)} Sites offen")
    tally = Counter(row["outcome"] for row in campaign.ledger)
    spot_line, spot = spot_problems(campaign.spot, live.last_write)
    close_line, close = closeout_problems(campaign.closeout, live.last_write, root)
    machine_line, state = machine_problems(machine)
    problems += [*campaign.rounds.problems(), *spot, *close, *state]
    lines += [
        "",
        "Abschlusszeilen: " + ", ".join(f"{name} {number(tally[name])}" for name in OUTCOMES),
        *round_lines(campaign.rounds, live),
        f"Stichprobe: {spot_line}",
        f"Abschluss: {close_line}; {machine_line}",
        "",
        f"ZIEL ERREICHT: {'NEIN' if problems else 'JA'}",
        *(f"- {problem}" for problem in problems),
    ]
    return lines, points


# ------------------------------------------------------------------------------------ the ledger
def journal_sql(site_ids: Iterable[str]) -> str:
    return (
        "SELECT l.id, l.applied_at::text AS applied_at, l.run_stamp, l.table_name, l.column_name, "
        "l.row_pk, l.site_id_ref::text AS site_id FROM remediation_change_log l "
        f"WHERE l.applied_at >= '{CAMPAIGN_START}' AND l.site_id_ref IN ({sql_ids(site_ids)}) "
        "ORDER BY l.id"
    )


def _column(row: Mapping[str, Any]) -> tuple[str, str]:
    """The journalled column, an external id by its kind."""
    if row["table_name"] == "site_external_ids":
        return row["table_name"], row["row_pk"].rsplit("/", 1)[1]
    return row["table_name"], row["column_name"]


def _cell(row: Mapping[str, Any]) -> tuple[str, str, str]:
    return row["table_name"], row["column_name"], row["row_pk"]


def _is_rollback(run_stamp: str) -> bool:
    return "rollback" in run_stamp


def prove_fixed(
    row: Mapping[str, Any], review: Mapping[str, Any], journal: Sequence[Mapping[str, Any]]
) -> str | None:
    """Why a `fixed` row is not proven against the site's review row, or `None`."""
    stamp = row["evidence"].get("run_stamp")
    if not stamp:
        return "fixed needs evidence.run_stamp"
    if _is_rollback(stamp):
        return f"{stamp!r} is a rollback: it put the old value back"
    aspect, reviewed_at = row["aspect"], judged_at(review, row["aspect"])
    if aspect == "identity":
        part = review["aspects"]["identity"].get("part")
        if part is None:
            return "the review found nothing wrong with the identity: nothing to fix"
        columns, aspect = IDENTITY_COLUMNS[part], f"the {part} the review found of another place"
    else:
        columns = ASPECT_COLUMNS[aspect]
    named = [j for j in journal if j["run_stamp"] == stamp]
    if not named:
        return f"the journal holds no write of {stamp!r} to this site"
    writes = [j for j in named if _column(j) in columns]
    if not writes:
        wrote = sorted({".".join(_column(j)) for j in named})
        return f"{stamp!r} wrote {', '.join(wrote)}, nothing of {aspect}"
    later = [j for j in writes if moment(j["applied_at"]) > moment(reviewed_at)]
    if not later:
        return f"{stamp!r} wrote before the review of {reviewed_at}"
    standing = [
        j
        for j in later
        if not any(
            _cell(other) == _cell(j) and other["id"] > j["id"] and _is_rollback(other["run_stamp"])
            for other in journal
        )
    ]
    return None if standing else f"{stamp!r} was rolled back"


def prove_file(row: Mapping[str, Any], root: Path) -> str | None:
    """Why the evidence file of a `confirmed`, `no-source` or `owner` row proves nothing, or `None`."""
    path = row["evidence"].get("path")
    if not path or not (root / path).is_file():
        return f"the evidence file {path!r} does not exist"
    if row["outcome"] != CONFIRMED:
        return None
    quote = Q.normalise(str(row["evidence"].get("quote") or ""))
    if len(quote) < QU.MIN_QUOTE_CHARS:
        return f"confirmed needs a quote of at least {QU.MIN_QUOTE_CHARS} characters"
    text = (root / path).read_text(encoding="utf-8")
    if quote in Q.normalise(text) or any(quote in Q.normalise(part) for part in _strings(text)):
        return None
    return f"the quote {quote[:60]!r} is not in {path}"


def _strings(text: str) -> list[str]:
    """The strings of a JSON or JSON-lines file, and the strings inside those that are JSON
    themselves (a handoff keeps an answer as text)."""
    if text.lstrip()[:1] not in ("{", "["):
        return []
    outer = Q.json_texts(text)
    return outer + [
        part for value in outer if value[:1] in ("{", "[") for part in Q.json_texts(value)
    ]


def prove(
    row: Mapping[str, Any],
    *,
    reviews: Mapping[str, Mapping[str, Any]],
    journal: Mapping[str, Sequence[Mapping[str, Any]]],
    root: Path,
    clock: str,
    language: Mapping[str, Mapping[str, Any]] | None = None,
) -> str | None:
    """Why a closing row may not stand on the ledger, or `None`. `language`: the readings of the language
    check, which a row of the aspect `language` answers."""
    problem = shape_problem(row)
    if problem is not None:
        return problem
    if moment(row["at"]) > moment(clock):
        return f"at {row['at']} lies in the future"
    if row["aspect"] == NEW_SITE:
        return prove_file(row, root)
    if row["aspect"] == LANGUAGE:
        read = (language or {}).get(row["site_id"])
        found = None if read is None else {"at": read["at"], "aspects": {}}
    else:
        found = reviews.get(row["site_id"])
    if found is None:
        return "the site has no review row: nothing to close"
    judged = judged_at(found, row["aspect"])
    if moment(row["at"]) <= moment(judged):
        return f"at {row['at']} is not later than the review of {judged}: it closes nothing"
    if row["outcome"] == FIXED:
        return prove_fixed(row, found, journal.get(row["site_id"], ()))
    return prove_file(row, root)


def shape_problem(row: Mapping[str, Any]) -> str | None:
    if set(row) != ROW_KEYS:
        return f"needs exactly the keys {sorted(ROW_KEYS)}"
    if row["aspect"] not in (*QU.ASPECTS, NEW_SITE, LANGUAGE):
        return f"{row['aspect']!r} is no aspect"
    if row["outcome"] not in OUTCOMES:
        return f"{row['outcome']!r} is no outcome of {list(OUTCOMES)}"
    if not isinstance(row["evidence"], dict):
        return "evidence is not an object"
    if not str(row["by"] or "").strip():
        return "needs by, who closed it"
    try:
        moment(str(row["at"]))
    except ValueError as exc:
        return f"at: {exc}"
    if row["aspect"] == NEW_SITE:
        if not _NEW_RECORD.match(str(row["site_id"])):
            return "a new site is named by its record, d57-Q<item>"
        if row["outcome"] not in CLOSES_GAP:
            return f"a new site closes by being visible, or as one of {sorted(CLOSES_GAP)}"
    return None


def close(
    folder: Path,
    rows: Sequence[Mapping[str, Any]],
    *,
    root: Path,
    read: Callable[[str], list[dict[str, Any]]],
    clock: Callable[[], str] = now,
) -> dict[str, Any]:
    """Append proven rows to the ledger; when one fails, name every failure and append nothing."""
    campaign = read_campaign(folder)
    known = {json.dumps(row, sort_keys=True) for row in campaign.ledger}
    fresh = list({json.dumps(row, sort_keys=True): row for row in rows}.items())
    todo = [row for key, row in fresh if key not in known]
    asked = {
        row["site_id"] for row in todo if shape_problem(row) is None and row["outcome"] == FIXED
    }
    journal: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entry in read(journal_sql(asked)) if asked else []:
        journal[entry["site_id"]].append(entry)
    reviews, at = standing(campaign.review, campaign.second), clock()
    language = {row["site_id"]: row for row in campaign.rounds.language_read}
    problems = []
    for row in todo:
        problem = prove(
            row, reviews=reviews, journal=journal, root=root, clock=at, language=language
        )
        if problem is not None:
            problems.append(f"{row.get('site_id')} {row.get('aspect')}: {problem}")
    if problems:
        return {"appended": 0, "problems": problems}
    with (folder / LEDGER).open("a", encoding="utf-8", newline="\n") as handle:
        for row in todo:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    return {
        "appended": len(todo),
        "known": len(rows) - len(todo),
        "outcomes": dict(sorted(Counter(row["outcome"] for row in todo).items())),
    }


# ------------------------------------------------------------------------------------ the draw
def draw(folder: Path, live: Live, count: int, seed: int) -> dict[str, Any]:
    """`SPOTCHECK.json`: `count` visible sites by seed. An earlier draw is kept under its seed."""
    path = folder / SPOTCHECK
    earlier = _document(path)
    used = {int(kept.stem.split("-")[1]) for kept in folder.glob("SPOTCHECK-*.json")}
    if seed in used | ({earlier["seed"]} if earlier else set()):
        raise GoalError(f"seed {seed} is drawn already: a new check needs a new seed")
    if earlier is not None:
        path.replace(folder / f"SPOTCHECK-{earlier['seed']}.json")
    picked = random.Random(seed).sample(sorted(live.sites), count)  # noqa: S311 - a sample, no secret
    sites = [{"site_id": s, "name": live.sites[s]["name"], "result": None} for s in picked]
    write_json(path, {"seed": seed, "n": count, "drawn_at": live.read_at, "sites": sites})
    return {"drawn": count, "seed": seed, "file": path.as_posix()}


# ------------------------------------------------------------------------------------ the CLI
def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    parser = argparse.ArgumentParser(prog="goal-status", description=(__doc__ or "").split("\n")[0])
    parser.add_argument("command", nargs="?", choices=("status", "close", "draw"), default="status")
    parser.add_argument("--campaign", type=Path)
    parser.add_argument("--out", type=Path, help="status: every open point, one JSON line each")
    parser.add_argument("--from", dest="source", type=Path, help="close: the closing rows")
    parser.add_argument("--n", type=int, default=SPOT_SITES, help="draw: how many sites")
    parser.add_argument("--seed", type=int, help="draw: a seed not used before")
    args = parser.parse_args(argv)
    root = common.main_checkout()
    folder: Path = args.campaign or root / CAMPAIGN_SUBDIR
    try:
        if args.command == "close":
            if args.source is None:
                parser.error("close needs --from FILE.jsonl")
            result = close(
                folder, common.read_jsonl(args.source), root=root,
                read=psql_json_reader(read_only=True),
            )  # fmt: skip
            if result.get("problems"):
                print("NOTHING APPENDED:", *result["problems"], sep="\n  ", file=sys.stderr)
                print(json.dumps({"appended": 0, "problems": len(result["problems"])}))
                return 1
            print(json.dumps(result, ensure_ascii=False, sort_keys=True))
            return 0
        campaign = read_campaign(folder)
        live = read_live()
        if args.command == "draw":
            if args.seed is None:
                parser.error("draw needs --seed N")
            print(json.dumps(draw(folder, live, args.n, args.seed), sort_keys=True))
            return 0
        lines, points = status_lines(live, campaign, read_machine(root), root)
    except (GoalError, PlanError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.out is not None:
        rows = [{"package": point.package, **vars(point)} for point in points]
        common.write_jsonl(args.out, rows)
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
