"""Phase 8: the one owner list of everything that stays empty, unsourced or open after the repair.

MASTER_PLAN Phase 8: "the owner list of everything that stays empty or unsourced". Every lane that
cannot source a value leaves it as it is and lists it for the owner (D3, D8, D19, D22, D48, D49 ...);
those lists live in each lane's own directory. This collects them, and adds what only production
can say, into

    output/remediation/final-2026-10-08/OWNER_LIST_FINAL.jsonl   one row per site, topic and source
    output/remediation/final-2026-10-08/OWNER_LIST_FINAL.md      per topic, per site (for the owner)

It reads files and production (one read-only export) and writes nothing else. It is rerunnable:
each run rebuilds both files from the state of that moment. **Run it from the main checkout**: the
field runs and their waves are gitignored data there, and a wave names its run by the path the
lane resolved (`fields/owner_list.py`'s `_shown`), so a worktree would match no wave.

## The sources

* **The field runs** (`FIELD_RUNS`: WD3, WD4, wd5 and their pilots and re-asks, the two D99 pilots
  `wd5r/pilot` and `wd5r/pilot2`, the D124 re-ask `d121/d124`; then every listed-point run
  `wd5-point/<label>`, `field_run_names`), each rebuilt with
  `fields/owner_list.build` - never read from an older `OWNER_LIST.jsonl`, which a later run may have
  answered. A `(site, field)` that several runs asked belongs to the **last** run that asked it: a
  wd5 `keep` closes what WD3 left `unresolved`. The adversarial lists (`<run>/adv/OWNER.jsonl`) are in
  those rows already (`FIELDS_WD5.md` section 5: "the owner list shows them as `unresolved`").
* **The identity lanes' lists** (`LANE_LISTS`): the retarget and scope-window results
  (`identity/run.py ... result`), whose rows carry a state and a reason.
* **The image lanes' run lists** (`RUN_LISTS`): every lane run writes its own list into its own
  dated run directory, so they are found by a glob. The picture research's
  (`candidate_search/*/D17_OWNER_LIST.jsonl`, `image_roles/d59.py research-outcomes`: why a site
  was left without a picture - D17/D82) and the hotlinked Commons thumbnails'
  (`.../D59_OWNER_LIST.jsonl`, `d59.py outcomes` - D59) are read from every run; of the hero moves'
  (`served_image/hero-moves-*/OWNER_LIST.jsonl` - D48/D49/D82) only the last plan's, because each
  plan lists the whole population from a fresh read. A row is open while production still says so: a
  research row while the site has no live image row, a hotlink row while it shows only its
  thumbnail, a hero row while the site still measures one of the problems it names
  (`hero_moves.problems_of` on today's row - a later D15 swap or INSERT wave may have answered the
  plan's read), and it names only those. **Every shown site without any picture has to carry a
  research row** unless D158 cancelled the research. The ones without are always named
  (`image_none_unresearched`).
* **Production** (`TOPICS`): what stays empty on a shown curated site - no description, no card,
  an old card the shorts-v1 lane kept (D5), no picture, a thumbnail without any gallery row, a small
  hero a larger live row could replace (D48) or one without the credit its licence asks for, no type, no period, a rule-made period, an
  unsourced or unmarked point, no source URL, no Wikidata item, a pending scope, and a card whose
  Wikidata id or article link is no longer its site's (the fill-only `card_stats_ext` lane never
  corrects one an identity lane moved afterwards).
* **The close-out's follow-ups** (`FOLLOWUPS`, `final-2026-10-08/CLOSEOUT_FOLLOWUPS.jsonl`): the
  sites the close-out of 2026-10-24 handed to a lane. A follow-up is listed (`closeout-followup`)
  while production still shows its defect - each has its check (`FOLLOWUP_CHECKS`: Sybaris on the
  Traeis still at Sybaris' point, Tichit still under Dhar Tichitt's text, Qasr Qaroun without a
  hero and not under `image-none`); one that no check is registered for stays open while its site
  is shown. The report counts the closed ones and says how each closed.

## The small heroes (D48)

D48 puts "the 433 small heroes" on the owner list. The census of 2026-10-08 defined them
(`state-2026-10-08/workflow_result.json`, "Served hero size buckets"; `census_digest.md`: "give the
owner the 433 as a list ... swapping to a larger row is his call"): a shown site's hero - its first
`is_hero`, non-excluded `wiki_images` row - below 1600x900 whose site holds **another** non-excluded
row of at least 1600x900. That is the swap the owner decides, so `hero-small` lists exactly those and
names the largest such row (and how many there are). A small hero without a larger row offers
nothing to decide: the report counts it, the list does not carry it. Measured read-only on
2026-10-24: 809 heroes below 1600x900, 433 of them with a larger live row - the census's figure.

D82 (2026-11-05) has these sites searched: the hero-moves lane plans them as `small`
(`served_image/hero_moves.py`) and moves the hero where the image roles confirm a large row and the
review accepts it - never where the hero is the picture the owner linked by hand (his decisions of
2026-10-05 and 2026-10-06 made it the hero at that size; the move away from it is his to decide).
`hero-small` is measured on production, so it lists what is still small after that; the last
plan's `OWNER_LIST.jsonl` row of such a site (`hero-problem-kept`, problem `small`) says why the
hero stayed: it is the owner's own picture, or what each other row of the site lacks. A site whose
planned move the review vetoed has no such row - it is in that run's `VETOED.jsonl` with the
reviewer's reason - and is on `hero-small` alone.

## What is read, and what is named

Every owner-facing artefact under `output/remediation` - a file or directory whose name holds
`owner` or `human_only` (`OWNER_NAME`), outside caches - is either a source above, the field runs'
own lists (rebuilt from their runs), this builder's output, or one of `OUT_OF_SCOPE` with the reason
the list does not read it (the report names those too). Anything else is `unregistered`.

A lane row is still open only while production says so: a row of a retired site is set aside, and
a field row whose stored value production no longer holds was answered by a later write
(`superseded`). Both are counted, never listed.

Every `OWNER_LIST.jsonl` / `OWNER.jsonl` under `output/remediation` that no source covers is named in
the report (`unregistered`). `--final` refuses while a source is missing, a list is unregistered, an
open field row is still `pending` or a site without a picture carries no research row; without it
the report names them.

Use `--d158` for the owner's lean close-out. Only absent D13, D17 and D59 lists are reported
as cancelled. Existing lists still count, including the research requirement if a D17 list
exists. Without a D17 list the unresearched sites stay open under `image-none`. Use `--dry-run`
to check the result without writing either file.

    $PY scripts/remediation/owner_list_final.py build [--final] [--d158] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve()
REPO = _HERE.parents[2]
for _root in (str(REPO), str(REPO / "scripts" / "remediation")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from fields import owner_list as OL  # noqa: E402
from fields import rule as R  # noqa: E402
from licenses import credit_columns  # noqa: E402
from mechanical import site_type_merge as STM  # noqa: E402
from mechanical.field_prov import read_production  # noqa: E402
from mechanical.lane import FIELDS_ROOTS  # noqa: E402
from mechanical.plan import parse_tagged_export, tagged_export_script  # noqa: E402
from served_image import hero_moves as HM  # noqa: E402

ROOT = REPO / "output" / "remediation"
OUT_DIR = "final-2026-10-08"
OUT_JSONL, OUT_MD = "OWNER_LIST_FINAL.jsonl", "OWNER_LIST_FINAL.md"
#: The field runs, in the order they ran: a later run's answer closes an earlier run's question.
#: A name is the run's directory under `fields/`: the two D99 pilots (2026-11-06/07) and the D124
#: re-ask (2026-11-07) lie one level deeper.
FIELD_RUNS = (
    "wd3-pilot",
    "wd3",
    "wd4",
    "wd5-pilot",
    "wd5",
    "wd5-reask",
    "wd5r/pilot",
    "wd5r/pilot2",
    "d121/d124",
)
CURATED, RETIRED, SHOWN_CONTRACT = "ancient_nerds", "retired", "shorts-v1"
#: A hero below this is "small", and a row of at least this size can replace it (owner decision
#: D48 over the census of 2026-10-08: "809 heroes under 1600x900; 433 of the 809 have another live
#: row >=1600x900").
HERO_WIDTH, HERO_HEIGHT = 1600, 900
#: An owner-facing artefact: a file (`.jsonl`, `.json`, `.md`) or directory whose name holds this.
OWNER_NAME = re.compile(r"owner|human_only", re.IGNORECASE)
OWNER_SUFFIXES = frozenset({".jsonl", ".json", ".md"})
#: Directories that hold caches, pages or scratch, never a lane's list.
SKIP_PARTS = frozenset({"cache", "pages", "harvest", "wiki_cache"})
#: Owner-facing artefacts that are no list of open sites, each with why this list does not read
#: it (relative to output/remediation). The report names them.
OUT_OF_SCOPE: dict[str, str] = {
    "HUMAN_ONLY.md": (
        "the 2026-09 questions for the owner; answered by HUMAN_ONLY_DECISIONS_2026-09-26.md and "
        "OWNER_DECISIONS_2026-10-08.md - decisions, no open site"
    ),
    "HUMAN_ONLY_DECISIONS_2026-09-26.md": "the owner's answers to HUMAN_ONLY.md - no open site",
    "OWNER_DECISIONS_2026-10-08.md": (
        "the decisions D1-D158 and the orchestrator's O1-O30 the topics cite - no open site"
    ),
    "teaser/runs/owner-d47-2026-10-19": (
        "the 6 cards D47 cleared: each has no card text now and is listed under `card-empty` "
        "from production"
    ),
    "fields/wd5x/OWNER_SHOWN.candidates.json": (
        "the 30 cells drawn for the spot check of the D70 dating extractor's wave (O3); the wave "
        "never went (gold round 1: 0.7034, D71 asks 0.95) and D99 asks the undated sites instead - "
        "a sample of cells, no open site"
    ),
    "fields/wd5x/report-615/OWNER_SCOPE.jsonl": (
        "the 5 undated sites whose start the D70 dating extractor read outside the D58 window "
        "(O1: listed, not written); the extractor failed its gold (D71) and three spot checks "
        "judged 26 to 29 of its 30 shown cells wrong (D99), so its reading is no finding - the "
        "five are listed under `period-undated` from production"
    ),
    "insert_site/d57-2026-11-05/D114_OWNER_ROUND.json": (
        "the question D114 released for one more research round of the D57 insert (Nan Madol's "
        "start; `insert_site/run.py research export-reask --owner-round`) - a round's input, "
        "decided, no open site"
    ),
    "insert_site/d57-2026-11-05/D130_OWNER_ROUND.json": (
        "the questions D130 released for one more research round of the D57 insert (the starts "
        "of three sites) - a round's input, decided, no open site"
    ),
    "insert_site/d57-2026-11-05/D143_OWNER_ROUND.json": (
        "the question the D57 insert's research is asked once more under D143 (Pella's start; "
        "O12: no sixth round, a vetoed Pella is left out of the insert) - a round's input, no "
        "open site"
    ),
}
#: Where the listed-point runs live under `fields/`: one directory per run, `wd5-point/<label>`
#: (`fields/population.py build --stage wd5 --sites FILE --point`).
POINT_RUNS = OL.POP.POINT_RUNS


@dataclass(frozen=True)
class LaneList:
    """A lane's own owner list: where it lies, the topic its rows are, and the decision behind it."""

    name: str
    path: str  # relative to output/remediation
    topic: str
    decision: str


LANE_LISTS: tuple[LaneList, ...] = (
    LaneList(
        "identity-retarget",
        f"{OUT_DIR}/identity/retarget/OWNER_LIST.jsonl",
        "identity-not-retargeted",
        "D13",
    ),
    LaneList(
        "identity-scope-window",
        f"{OUT_DIR}/identity/scope-window/OWNER_LIST.jsonl",
        "scope-undecided",
        "D20/D58",
    ),
)


@dataclass(frozen=True)
class RunList:
    """An owner list every run of a lane leaves in its own dated run directory: the glob that
    finds them (relative to output/remediation), the topic of their rows and the decision behind
    it, how a row words its reason, and whether production still says a row is open (`still_open`;
    a row that fails it was answered by a later write). Both are asked of the list's row and the
    site's production row of today. `latest_only`: each run lists the lane's whole population from
    a fresh read, so only the last run's list (by run-directory name) is read - the earlier ones
    are registered, not listed."""

    name: str
    pattern: str
    topic: str
    title: str
    decision: str
    reason: Callable[[Mapping[str, Any], Mapping[str, Any]], str]
    still_open: Callable[[Mapping[str, Any], Mapping[str, Any]], bool]
    latest_only: bool = False


def _blank(value: Any) -> bool:
    return value is None or not str(value).strip()


def hero_problems(row: Mapping[str, Any], site: Mapping[str, Any]) -> list[str]:
    """The problems of a hero-moves owner row that the site still measures today
    (`hero_moves.problems_of`, the planner's own rule, over the production row). The list is the
    last plan's and states its read: a later lane - the D15 swap of a strip, an INSERT wave, a
    credit repair - may have answered a row since. The rule asks of the live rows whether the
    site serves any, which `images` counts, and for `small` (D82) whether another one is at least
    1600x900 beside the hero: `hero_larger`, the same measure in SQL (`_LARGER`)."""
    hero, larger = site["hero"], site["hero_larger"]
    live = [row for row in (hero, larger) if row] or [site] * int(site["images"])
    now = HM.problems_of(site, live, hero)
    return [problem for problem in row["problems"] if problem in now]


#: D158 cancelled exactly these sources. Match the complete registered paths, never a directory
#: or a decision prefix (the D20 scope and D48 hero lists remain required).
D17_LIST = "candidate_search/*/D17_OWNER_LIST.jsonl"
D158_CANCELLED = {
    f"{OUT_DIR}/identity/retarget/OWNER_LIST.jsonl": "D158 cancelled D13 retargeting",
    D17_LIST: "D158 cancelled D17 picture research",
    "candidate_search/*/D59_OWNER_LIST.jsonl": "D158 cancelled D59 thumbnail research",
}
#: The image lanes' lists (owner decisions D17/D82, D59, D48/D49).
RESEARCH_TOPIC = "image-research-none"
RUN_LISTS: tuple[RunList, ...] = (
    RunList(
        "images-d17",
        D17_LIST,
        RESEARCH_TOPIC,
        "no usable Commons picture: why the picture research left the site without one",
        "D17/D82",
        lambda row, site: str(row["reason"]),
        lambda row, site: site["images"] == 0,
    ),
    RunList(
        "images-d59",
        "candidate_search/*/D59_OWNER_LIST.jsonl",
        "image-hotlink-uncredited",
        "a hotlinked Commons thumbnail that keeps no stored credit",
        "D59",
        lambda row, site: str(row["reason"]),
        lambda row, site: site["images"] == 0 and not _blank(site["thumbnail_url"]),
    ),
    RunList(
        "hero-moves",
        "served_image/hero-moves-*/OWNER_LIST.jsonl",
        "hero-problem-kept",
        "a strip, uncredited, unflagged, hotlinked or small hero no checked row could replace",
        "D48/D49/D82",
        lambda row, site: f"{', '.join(hero_problems(row, site))}: {row['reason']}",
        lambda row, site: bool(hero_problems(row, site)),
        latest_only=True,
    ),
)


@dataclass(frozen=True)
class Topic:
    """One thing production can say stays empty, and the decision that leaves it so."""

    key: str
    title: str
    decision: str
    test: Callable[[Mapping[str, Any]], str | None]


def _small(hero: Mapping[str, Any] | None) -> bool:
    """A hero with a stored size below `HERO_WIDTH` x `HERO_HEIGHT`."""
    if not hero or hero["width"] is None or hero["height"] is None:
        return False
    return hero["width"] < HERO_WIDTH or hero["height"] < HERO_HEIGHT


def _hero_small(row: Mapping[str, Any]) -> str | None:
    """D48: a small hero whose site holds another live row of at least the size - the swap the
    owner decides. A small hero without one is counted (`hero_sizes`), not listed."""
    hero = row["hero"]
    if not _small(hero):
        return None
    larger = row["hero_larger"]
    if larger is None:
        return None
    return (
        f"hero {hero['filename']} is {hero['width']}x{hero['height']}; the largest other live row "
        f"is {larger['id']} {larger['filename']} ({larger['width']}x{larger['height']}), one of "
        f"{row['hero_larger_rows']} at least {HERO_WIDTH}x{HERO_HEIGHT}"
    )


def _hero_size_unknown(row: Mapping[str, Any]) -> str | None:
    hero = row["hero"]
    if hero and (hero["width"] is None or hero["height"] is None):
        return f"hero {hero['filename']} has no stored size"
    return None


def _hero_credit(row: Mapping[str, Any]) -> str | None:
    hero = row["hero"]
    if not hero:
        return None
    wanted = credit_columns(hero["license"] or "")
    missing = [c for c in wanted if _blank(hero[c])]
    if missing:
        return f"hero {hero['filename']} ({hero['license'] or 'no licence'}) lacks {', '.join(missing)}"
    return None


def _card_drift(row: Mapping[str, Any]) -> str | None:
    """`card_stats_ext.readback`'s two drift metrics, per site: a filled card id that is not the
    site's `site_external_ids` value."""
    out = []
    if row["card_qid"] is not None and row["card_qid"] != row["qid"]:
        out.append(f"card wikidata_qid {row['card_qid']}, the site's {row['qid']}")
    if row["card_wiki_url"] is not None and row["card_wiki_url"] != _english_url(
        row["enwiki_title"]
    ):
        out.append(f"card best_wiki_url {row['card_wiki_url']}, the site's {row['enwiki_title']!r}")
    return "; ".join(out) or None


def _english_url(title: str | None) -> str | None:
    return None if title is None else "https://en.wikipedia.org/wiki/" + title.replace(" ", "_")


TOPICS: tuple[Topic, ...] = (
    Topic(
        "description-empty",
        "no description",
        "D22",
        lambda r: "the description is empty" if r["no_description"] else None,
    ),
    Topic(
        "card-empty",
        "no card text",
        "D3/D22/D53",
        lambda r: "no card text" if _blank(r["card_description"]) else None,
    ),
    Topic(
        "card-old-kept",
        "an old card the shorts-v1 lane did not replace",
        "D5",
        lambda r: (
            f"card contract {r['card_contract'] or 'none'}"
            if not _blank(r["card_description"]) and r["card_contract"] != SHOWN_CONTRACT
            else None
        ),
    ),
    Topic(
        "image-none",
        "no picture at all",
        "D17",
        lambda r: (
            "no thumbnail and no gallery row"
            if _blank(r["thumbnail_url"]) and r["images"] == 0
            else None
        ),
    ),
    Topic(
        "image-thumbnail-only",
        "a thumbnail without any gallery row",
        "D59",
        lambda r: (
            f"thumbnail {r['thumbnail_url']} only"
            if not _blank(r["thumbnail_url"]) and r["images"] == 0
            else None
        ),
    ),
    Topic(
        "hero-small",
        f"a hero below {HERO_WIDTH}x{HERO_HEIGHT} that a larger live row could replace",
        "D48",
        _hero_small,
    ),
    Topic("hero-size-unknown", "a hero without a stored size", "D48", _hero_size_unknown),
    Topic(
        "hero-credit-missing", "a hero without the credit its licence asks", "D49/D28", _hero_credit
    ),
    Topic(
        "site-type-empty",
        "no site type",
        "O14",
        lambda r: "site_type is empty" if _blank(r["site_type"]) else None,
    ),
    Topic(
        "period-undated",
        "no period (Undated)",
        "D12",
        lambda r: f"period_name {r['period_name']!r}" if r["period_start"] is None else None,
    ),
    Topic(
        "period-rule-made",
        "a period a rule made, found in no source",
        "D12",
        lambda r: (
            f"marker kind {r['period_kind']}" if r["period_kind"] in ("derived", "band") else None
        ),
    ),
    Topic(
        "period-unmarked",
        "a period without a provenance marker",
        "D12",
        lambda r: "no raw_data._period_provenance" if r["period_kind"] is None else None,
    ),
    Topic(
        "point-unsourced",
        "a point no source stands behind (no Short)",
        "D19",
        lambda r: f"point {r['lat']}, {r['lon']}" if r["coord_kind"] == "unsourced" else None,
    ),
    Topic(
        "point-unmarked",
        "a point without a provenance marker",
        "D19",
        lambda r: "no raw_data._coord_provenance" if r["coord_kind"] is None else None,
    ),
    Topic(
        "source-url-empty",
        "no source URL",
        "D10",
        lambda r: "source_url is empty" if _blank(r["source_url"]) else None,
    ),
    Topic(
        "wikidata-id-none",
        "no Wikidata item",
        "D25",
        lambda r: "no site_external_ids wikidata_qid" if not r["has_qid"] else None,
    ),
    Topic(
        "scope-pending",
        "a scope still pending",
        "D20",
        lambda r: "scope_status pending" if r["scope_status"] == "pending" else None,
    ),
    Topic(
        "card-id-drift",
        "a card whose Wikidata id or article link is no longer its site's",
        "D25",
        _card_drift,
    ),
)
TOPIC_OF = {t.key: t for t in TOPICS}
FIELD_TOPIC = {
    field: f"field-{field}"
    for field in ("coordinates", "period_start", "site_type", "source_url", "country")
}

#: How much of a description the export carries: enough to tell whose text it is (`FOLLOWUPS`).
DESCRIPTION_START = 80
#: Another live row of the site (`h` is its hero) of at least the size: a row D48 could swap in.
_LARGER = (
    "x.site_id = u.id AND NOT x.is_excluded AND x.id <> h.id AND "
    f"x.width >= {HERO_WIDTH} AND x.height >= {HERO_HEIGHT}"
)
SITES_SQL = (
    "SELECT u.id::text AS site_id, u.name, u.country, u.scope_status, u.site_type, "
    "u.period_start, u.period_name, u.lat::text AS lat, u.lon::text AS lon, u.source_url, "
    "u.thumbnail_url, (u.description IS NULL OR btrim(u.description) = '') AS no_description, "
    f"left(btrim(u.description), {DESCRIPTION_START}) AS description_start, "
    "c.card_description, coalesce(u.raw_data -> '_card_provenance' ->> 'contract', '') AS "
    "card_contract, u.raw_data -> '_coord_provenance' ->> 'kind' AS coord_kind, "
    "u.raw_data -> '_period_provenance' ->> 'kind' AS period_kind, "
    "(SELECT count(*) FROM wiki_images w WHERE w.site_id = u.id AND NOT w.is_excluded) AS images, "
    "CASE WHEN h.id IS NULL THEN NULL ELSE json_build_object('id', h.id, 'filename', h.filename, "
    "'width', h.width, 'height', h.height, 'license', h.license, 'author', h.author, "
    "'license_url', h.license_url) END AS hero, "
    "(SELECT json_build_object('id', x.id, 'filename', x.filename, 'width', x.width, 'height', "
    f"x.height) FROM wiki_images x WHERE {_LARGER} ORDER BY x.width::bigint * x.height DESC, x.id "
    "LIMIT 1) AS hero_larger, "
    f"(SELECT count(*) FROM wiki_images x WHERE {_LARGER}) AS hero_larger_rows, "
    "EXISTS (SELECT 1 FROM site_external_ids e WHERE e.site_id = u.id AND "
    "e.kind = 'wikidata_qid') AS has_qid, c.wikidata_qid AS card_qid, c.best_wiki_url AS "
    "card_wiki_url, (SELECT e.value FROM site_external_ids e WHERE e.site_id = u.id AND "
    "e.kind = 'wikidata_qid') AS qid, (SELECT e.value FROM site_external_ids e WHERE "
    "e.site_id = u.id AND e.kind = 'enwiki_title') AS enwiki_title "
    "FROM unified_sites u LEFT JOIN card_stats c ON c.site_id = u.id "
    "LEFT JOIN LATERAL (SELECT w.* FROM wiki_images w WHERE w.site_id = u.id AND w.is_hero AND "
    "NOT w.is_excluded ORDER BY w.id LIMIT 1) h ON true "
    f"WHERE u.source_id = '{CURATED}' ORDER BY u.id"
)


class OwnerListFinalError(RuntimeError):
    """The list cannot be built as asked (a missing source in `--final`)."""


# ------------------------------------------------------------------------------ production
def production_rows(sites: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One row per open topic of every shown curated site. Pure."""
    out: list[dict[str, Any]] = []
    for site in sites:
        if site["scope_status"] == RETIRED:
            continue
        for topic in TOPICS:
            reason = topic.test(site)
            if reason is not None:
                out.append(_row(site, topic.key, "production", "open", reason, topic.decision))
    return out


def _row(
    site: Mapping[str, Any], topic: str, source: str, state: str, reason: str, decision: str
) -> dict[str, Any]:
    return {
        "site_id": str(site["site_id"]),
        "name": site.get("name"),
        "country": site.get("country"),
        "topic": topic,
        "source": source,
        "state": state,
        "reason": str(reason)[: OL.REASON_CHARS],
        "decision": decision,
    }


# ------------------------------------------------------------------------------ the field runs
def _same(field: str, stored: Any, site: Mapping[str, Any], type_merges: Mapping[str, str]) -> bool:
    """Whether production still holds the value a field run classified (`stored` as the run's
    CLASSIFIED.jsonl printed it: a point as `lat, lon`). A site type also counts as held when
    production holds the site_type merge's target of the stored alias (`type_merges`, alias ->
    target): the merge renames the vocabulary and answers no question, so a row it moved from
    `Settlement` to `City/town/settlement` stays open. Any other change of the type (`Settlement`
    to `Urban` included, though both merge into one target) is a later write: superseded."""
    if field == "coordinates":
        if stored is None or site["lat"] is None:
            return stored is None and site["lat"] is None
        lat, lon = (float(part) for part in str(stored).split(","))
        return lat == float(site["lat"]) and lon == float(site["lon"])
    if field == "site_type" and stored in type_merges:
        return site[field] in (stored, type_merges[stored])
    return stored == site[field]


def field_rows(
    runs: Sequence[tuple[str, Mapping[str, Any], set[tuple[str, str]]]],
    sites: Mapping[str, Mapping[str, Any]],
    type_merges: Mapping[str, str],
) -> tuple[list[dict[str, Any]], Counter[str]]:
    """The open field rows: per `(site, field)` the row of the **last** run that asked it, kept only
    while the site is shown and holds the value the run classified (a site type up to the merge
    map, `_same`). `runs` is `(name, build result, asked cells)` in the order the runs ran. Pure."""
    latest: dict[tuple[str, str], tuple[str, dict[str, Any] | None]] = {}
    for name, result, asked in runs:
        listed = {(r["site_id"], r["field"]): r for r in result["rows"]}
        for cell in asked:
            latest[cell] = (name, listed.get(cell))
    out: list[dict[str, Any]] = []
    set_aside: Counter[str] = Counter()
    for (site_id, field), (name, row) in sorted(latest.items()):
        if row is None:
            continue
        site = sites.get(site_id)
        if site is None or site["scope_status"] == RETIRED:
            set_aside["retired-or-gone"] += 1
            continue
        if not _same(field, row["stored"], site, type_merges):
            set_aside["superseded"] += 1
            continue
        reason = f"{row['open_because']}: {row['reason']}"
        if field == "site_type" and row["stored"] != site[field]:
            reason = f"(the site_type merge renamed {row['stored']!r} to {site[field]!r}) {reason}"
        out.append(
            _row(site, FIELD_TOPIC[field], f"fields-{name}", row["state"], reason, "D10/D12/D19")
        )
    return out, set_aside


def asked_cells(run: Path) -> set[tuple[str, str]]:
    """Every `(site, field)` the run speaks for: its rounds and carried cells, or - for a run without
    rounds - its whole classification (`owner_list.asked_by_rounds`), and the points a wd5s run
    left as they are."""
    return _asked(run) | {(row["site_id"], row["field"]) for row in OL.left_points(run)}


def _asked(run: Path) -> set[tuple[str, str]]:
    asked = OL.asked_by_rounds(run)
    if asked is not None:
        return asked
    return {
        (line["site_id"], field)
        for line in OL._rows(run / OL.C.CLASSIFIED_FILE)
        for field in line["asked"]
    }


def build_field_run(root: Path, name: str) -> tuple[dict[str, Any], set[tuple[str, str]]]:
    run = root / "fields" / name
    stage = R.read_rule(run).stage
    return OL.build([run], root / FIELDS_ROOTS[stage]), asked_cells(run)


def field_run_names(root: Path) -> tuple[str, ...]:
    """`FIELD_RUNS`, then the listed-point runs under `root` (`fields/wd5-point/<label>`, by
    label) and the wd5s runs (`fields/wd5s/<label>`, `open_fields.py`): each asks what the runs
    before it left open, so its answer is the last one."""
    labels = sorted(p.parent.name for p in (root / "fields" / POINT_RUNS).glob(f"*/{R.RUN_FILE}"))
    before = (*FIELD_RUNS, *(f"{POINT_RUNS}/{label}" for label in labels))
    stage = R.OPEN_FIELDS.stage
    asked = sorted(p.parent.name for p in (root / "fields" / stage).glob(f"*/{R.RUN_FILE}"))
    return (*before, *(f"{stage}/{label}" for label in asked))


def _of_a_field_run(rel: str, runs: Iterable[str]) -> bool:
    """Whether the artefact is a field run's own file: `<run>/<file>` (its `OWNER_LIST.{jsonl,md}`,
    a `DECISIONS.pre-owner-<n>.jsonl`) or `<run>/adv/<file>` (the adversarial lists)."""
    return any(
        rel.startswith(f"fields/{run}/") and rel.count("/") - run.count("/") in (2, 3)
        for run in runs
    )


# ------------------------------------------------------------------------------ the lane lists
def lane_rows(
    lane: LaneList, rows: Iterable[Mapping[str, Any]], sites: Mapping[str, Mapping[str, Any]]
) -> tuple[list[dict[str, Any]], int]:
    """A lane list's rows that are still open: the site is shown. Pure."""
    out: list[dict[str, Any]] = []
    aside = 0
    for row in rows:
        site = sites.get(str(row["site_id"]))
        if site is None or site["scope_status"] == RETIRED:
            aside += 1
            continue
        state = str(row.get("state") or "listed")
        verdict = row.get("verdict")
        reason = f"{verdict}: {row.get('reason', '')}" if verdict else str(row.get("reason", ""))
        out.append(_row(site, lane.topic, lane.name, state, reason, lane.decision))
    return out, aside


def run_list_paths(root: Path, lane: RunList) -> tuple[list[Path], list[Path]]:
    """`(the lists read, every list found)` of a run-list lane under `root`, by run-directory
    name: every one, or - `latest_only` - the last."""
    found = sorted(root.glob(lane.pattern))
    return (found[-1:] if lane.latest_only else found), found


def run_list_rows(
    lane: RunList,
    run_name: str,
    rows: Iterable[Mapping[str, Any]],
    sites: Mapping[str, Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], Counter[str]]:
    """A run list's rows that are still open: the site is shown and production still says what the
    list says (`still_open`: a D17 site still shows no picture, a D59 site still only its
    thumbnail, a hero still has a problem its row names). The source names the run. Pure."""
    out: list[dict[str, Any]] = []
    aside: Counter[str] = Counter()
    for row in rows:
        site = sites.get(str(row["site_id"]))
        if site is None or site["scope_status"] == RETIRED:
            aside["retired-or-gone"] += 1
            continue
        if not lane.still_open(row, site):
            aside["superseded"] += 1
            continue
        source = f"{lane.name}:{run_name}"
        out.append(_row(site, lane.topic, source, "listed", lane.reason(row, site), lane.decision))
    return out, aside


def unresearched(
    sites: Iterable[Mapping[str, Any]], rows: Iterable[Mapping[str, Any]]
) -> list[str]:
    """The shown sites without any picture (`image-none`) that no picture-research list gives a
    reason for (`RESEARCH_TOPIC`): D17 researches every such site, so each has to carry one."""
    reasoned = {r["site_id"] for r in rows if r["topic"] == RESEARCH_TOPIC}
    test = TOPIC_OF["image-none"].test
    return sorted(
        str(s["site_id"])
        for s in sites
        if s["scope_status"] != RETIRED
        and test(s) is not None
        and str(s["site_id"]) not in reasoned
    )


def owner_artefacts(root: Path) -> list[str]:
    """Every owner-facing file or directory under `root` (`OWNER_NAME`), caches left out; a
    matching directory is named once, not descended into."""
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        here = Path(dirpath).relative_to(root)
        descend = []
        for name in sorted(dirnames):
            if name in SKIP_PARTS:
                continue
            if OWNER_NAME.search(name):
                found.append((here / name).as_posix())
            else:
                descend.append(name)
        dirnames[:] = descend
        found += [
            (here / name).as_posix()
            for name in filenames
            if OWNER_NAME.search(name) and Path(name).suffix in OWNER_SUFFIXES
        ]
    return sorted(found)


def unregistered_lists(root: Path, registered: Iterable[str]) -> list[str]:
    """Every owner-facing artefact under `root` that no source covers and `OUT_OF_SCOPE` does not
    explain - so none is dropped unseen. The field runs' lists are rebuilt from their runs (their
    adversarial lists are in those rows), a registered list's `.md` is its rendering, and the
    builder's own files are its output."""
    known = set(registered) | {f"{OUT_DIR}/{OUT_JSONL}", f"{OUT_DIR}/{OUT_MD}"}
    known |= {k.removesuffix(".jsonl") + ".md" for k in known if k.endswith(".jsonl")}
    runs = field_run_names(root)
    found: list[str] = []
    for rel in owner_artefacts(root):
        if rel in known or rel in OUT_OF_SCOPE:
            continue
        if _of_a_field_run(rel, runs):
            continue  # <run>/OWNER_LIST.{jsonl,md} and <run>/adv/OWNER.jsonl
        found.append(rel)
    return found


def hero_sizes(sites: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    """The shown curated sites with a small hero, and how many of them hold a larger live row (the
    `hero-small` topic, D48) or none (nothing to swap: counted, not listed). Pure."""
    small = [s for s in sites if s["scope_status"] != RETIRED and _small(s["hero"])]
    larger = sum(1 for s in small if s["hero_larger"] is not None)
    return {"small": len(small), "with_a_larger_row": larger, "without": len(small) - larger}


# ------------------------------------------------------------------------------ the follow-ups
#: The close-out's follow-ups (`CLOSEOUT_2026-10-24.md`): one site per line, `{"site_id", "name",
#: "lane", "issue", "found_by"}`, handed to the lane that can repair it.
FOLLOWUPS = f"{OUT_DIR}/CLOSEOUT_FOLLOWUPS.jsonl"
FOLLOWUP_TOPIC, FOLLOWUP_SOURCE = "closeout-followup", "closeout-followups"
FOLLOWUP_TITLE = "a follow-up of the close-out that production still shows"
FOLLOWUP_UNCHECKED = "no check of this follow-up is registered (`FOLLOWUP_CHECKS`)"
#: The record whose point follow-up 1 found on Sybaris on the Traeis.
SYBARIS = "991bd627-65d9-40d3-a97d-dfa879756da0"
#: How the description of Tichit began when follow-up 2 was written: the text of Dhar Tichitt.
DHAR_TICHITT_TEXT = "The Neolithic sites of Dhar Tichitt"


@dataclass(frozen=True)
class Followup:
    """How production says whether a follow-up is still open: `left` answers what is left of the
    defect (None once it is gone) from the site's row of today and every curated site's; `closed`
    is what the report says then; `decision` is the lane's that takes the site."""

    decision: str
    left: Callable[[Mapping[str, Any], Mapping[str, Mapping[str, Any]]], str | None]
    closed: str


def _another_sites_point(
    site: Mapping[str, Any], sites: Mapping[str, Mapping[str, Any]]
) -> str | None:
    other = sites[SYBARIS]
    if float(site["lat"]) == float(other["lat"]) and float(site["lon"]) == float(other["lon"]):
        return f"its point {site['lat']}, {site['lon']} is still the point of {other['name']}"
    return None


def _another_sites_text(site: Mapping[str, Any], _sites: Mapping[str, Any]) -> str | None:
    if str(site["description_start"] or "").startswith(DHAR_TICHITT_TEXT):
        return f"its description still begins {DHAR_TICHITT_TEXT!r}"
    return None


def _no_hero_and_unlisted(site: Mapping[str, Any], _sites: Mapping[str, Any]) -> str | None:
    if site["hero"] is None and TOPIC_OF["image-none"].test(site) is None:
        return "it has no hero row and is not listed under `image-none`"
    return None


#: The follow-ups of 2026-10-24 by site, each with the check the close-out reads it closed by
#: (`drivers/phase8-closeout/PLAYBOOK.md`, A4 and C2).
FOLLOWUP_CHECKS: dict[str, Followup] = {
    "251ac618-a557-4c31-9129-65afc47b649d": Followup(
        "D19", _another_sites_point, "the record no longer shares the point of Sybaris"
    ),
    "1e5f61dd-b362-4985-b235-dadeea0eca0f": Followup(
        "D13/D20", _another_sites_text, "the description is no longer Dhar Tichitt's"
    ),
    "3ac3c796-1538-47b5-8985-6807adf8dec3": Followup(
        "D17/D82", _no_hero_and_unlisted, "a hero row exists, or `image-none` lists the site"
    ),
}


def followup_rows(
    listed: Iterable[Mapping[str, Any]], sites: Mapping[str, Mapping[str, Any]]
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """The follow-ups production still shows, and the closed ones with how (`{site_id: how}`). A
    follow-up is closed when its site is retired or gone, or when its check finds the defect gone
    (`FOLLOWUP_CHECKS`); one that no check is registered for stays open while its site is shown.
    Pure."""
    out: list[dict[str, Any]] = []
    closed: dict[str, str] = {}
    for row in listed:
        site_id = str(row["site_id"])
        site = sites.get(site_id)
        check = FOLLOWUP_CHECKS.get(site_id)
        if site is None or site["scope_status"] == RETIRED:
            closed[site_id] = "the site is retired or gone"
            continue
        left = FOLLOWUP_UNCHECKED if check is None else check.left(site, sites)
        if check is not None and left is None:
            closed[site_id] = check.closed
            continue
        reason = f"{left} - {row['lane']}: {row['issue']}"
        decision = "-" if check is None else check.decision
        out.append(_row(site, FOLLOWUP_TOPIC, FOLLOWUP_SOURCE, "open", reason, decision))
    return out, closed


# ------------------------------------------------------------------------------ the build
def build(
    *,
    root: Path = ROOT,
    read: Callable[[str], str] = read_production,
    final: bool = False,
    d158: bool = False,
    field_run: Callable[[Path, str], tuple[dict[str, Any], set[tuple[str, str]]]] = build_field_run,
) -> dict[str, Any]:
    """Every open row and the report around them, from the files and one read-only export."""
    rows_by_kind, read_at = parse_tagged_export(
        read(tagged_export_script([("site", SITES_SQL)])), ("site",)
    )
    sites = {str(s["site_id"]): s for s in rows_by_kind["site"]}
    missing: list[str] = []
    runs = []
    for name in field_run_names(root):
        if not (root / "fields" / name / R.RUN_FILE).exists():
            missing.append(f"fields/{name}")
            continue
        result, asked = field_run(root, name)
        runs.append((name, result, asked))
    type_merges = {alias: m.target for alias, m in STM.load_map().merges.items()}
    rows, set_aside = field_rows(runs, sites, type_merges)
    followups: dict[str, Any] = {"open": [], "closed": {}}
    if (root / FOLLOWUPS).exists():
        text = (root / FOLLOWUPS).read_text(encoding="utf-8")
        noted = [json.loads(x) for x in text.splitlines() if x]
        still, followups["closed"] = followup_rows(noted, sites)
        followups["open"] = [r["site_id"] for r in still]
        rows += still
    else:
        missing.append(FOLLOWUPS)
    registered = []
    for lane in LANE_LISTS:
        path = root / lane.path
        if not path.exists():
            missing.append(lane.path)
            continue
        registered.append(lane.path)
        listed = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x]
        open_rows, aside = lane_rows(lane, listed, sites)
        rows += open_rows
        set_aside[f"{lane.name}:retired-or-gone"] += aside
    run_lists: dict[str, list[str]] = {}
    for run_lane in RUN_LISTS:
        read_paths, found = run_list_paths(root, run_lane)
        registered += [p.relative_to(root).as_posix() for p in found]
        run_lists[run_lane.name] = [p.relative_to(root).as_posix() for p in read_paths]
        if not found:
            missing.append(run_lane.pattern)
        for path in read_paths:
            listed = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x]
            open_rows, run_aside = run_list_rows(run_lane, path.parent.name, listed, sites)
            rows += open_rows
            for key, n in run_aside.items():
                set_aside[f"{run_lane.name}:{key}"] += n
    rows += production_rows(sites.values())
    unregistered = unregistered_lists(root, registered)
    cancelled: dict[str, str] = {}
    if d158:
        cancelled = {path: D158_CANCELLED[path] for path in missing if path in D158_CANCELLED}
        missing = [path for path in missing if path not in cancelled]
    unresearched_sites = unresearched(sites.values(), rows)
    without_reason = unresearched_sites
    if D17_LIST in cancelled:
        # A cancelled search is never evidence that no usable picture exists.
        without_reason = []
        for row in rows:
            if row["topic"] == "image-none":
                row["reason"] += f" (unresearched, {cancelled[D17_LIST]})"
    # a run's `pending` cell whose value production no longer holds was written by a step the run's
    # files do not show (WD3's 2026-10-04 wave kept no WAVE.json): only an open one is pending
    pending = sum(1 for r in rows if r["state"] == OL.PENDING)
    if final and (missing or unregistered or pending or without_reason):
        research = (
            f"{len(unresearched_sites)} unresearched site(s) listed under D158"
            if D17_LIST in cancelled
            else f"{len(without_reason)} site(s) without a picture that no picture "
            f"research lists (first {without_reason[:3]})"
        )
        raise OwnerListFinalError(
            f"not final: missing {missing}, unregistered {unregistered}, {pending} pending field "
            f"question(s), {research}"
        )
    rows.sort(
        key=lambda r: (r["topic"], str(r["country"]), str(r["name"]), r["site_id"], r["source"])
    )
    return {
        "read_at": read_at,
        "rows": rows,
        "counts": dict(sorted(Counter(r["topic"] for r in rows).items())),
        "sites": len({r["site_id"] for r in rows}),
        "shown_sites": sum(1 for s in sites.values() if s["scope_status"] != RETIRED),
        "set_aside": dict(sorted(set_aside.items())),
        "missing": missing,
        "cancelled": cancelled,
        "unregistered": unregistered,
        "run_lists": run_lists,
        "image_none_unresearched": unresearched_sites,
        "out_of_scope": {k: v for k, v in OUT_OF_SCOPE.items() if (root / k).exists()},
        "hero_sizes": hero_sizes(sites.values()),
        "pending": pending,
        "followups": followups,
    }


# ------------------------------------------------------------------------------ the writing
def _cell(text: Any) -> str:
    return str(text if text is not None else "-").replace("|", "/").replace("\n", " ")


def _title(topic: str) -> tuple[str, str]:
    if topic == FOLLOWUP_TOPIC:
        return FOLLOWUP_TITLE, "/".join(sorted({c.decision for c in FOLLOWUP_CHECKS.values()}))
    if topic in TOPIC_OF:
        return TOPIC_OF[topic].title, TOPIC_OF[topic].decision
    for lane in LANE_LISTS:
        if lane.topic == topic:
            return f"{lane.name} (lane list)", lane.decision
    for run_lane in RUN_LISTS:
        if run_lane.topic == topic:
            return run_lane.title, run_lane.decision
    field = topic.removeprefix("field-")
    return f"{field}: a field the research could not source (it stays as it is)", "D10/D12/D19"


def render(result: Mapping[str, Any]) -> str:
    out = [
        "# Owner list (final): everything that stays empty, unsourced or open",
        "",
        f"Built {datetime.now(UTC).replace(microsecond=0).isoformat()} by "
        "`scripts/remediation/owner_list_final.py` from the lanes' files and one read-only "
        f"production export ({result['read_at']}). {result['sites']} of {result['shown_sites']} "
        "shown curated sites carry at least one row. A lane row of a retired site, or of a value a "
        "later write replaced, is set aside (counted below, not listed).",
        "",
        "| topic | rows | decision |",
        "|---|---|---|",
    ]
    for topic, n in result["counts"].items():
        title, decision = _title(topic)
        out.append(f"| {title} (`{topic}`) | {n} | {decision} |")
    out += ["", f"Set aside: {result['set_aside'] or 'none'}."]
    closed = result["followups"]["closed"]
    out += [
        "",
        f"**Follow-ups of the close-out** (`{FOLLOWUPS}`): {len(result['followups']['open'])} "
        f"still open (listed under `{FOLLOWUP_TOPIC}`), {len(closed)} closed"
        + "".join(f"; `{site_id}`: {how}" for site_id, how in sorted(closed.items()))
        + ".",
    ]
    sizes = result["hero_sizes"]
    out += [
        "",
        f"**Small heroes (D48).** {sizes['small']} heroes are below {HERO_WIDTH}x{HERO_HEIGHT}. "
        f"`hero-small` lists the {sizes['with_a_larger_row']} whose site holds another live row of "
        "at least that size and names the largest: the swap is the owner's call (the census of "
        f"2026-10-08 counted 433). The other {sizes['without']} have no larger live row, so there "
        "is nothing to swap: they are counted here, not listed.",
    ]
    if result["out_of_scope"]:
        out += ["", "Owner-facing files this list does not read, and why:", ""]
        out += [f"- `{k}`: {v}" for k, v in result["out_of_scope"].items()]
    if result["cancelled"]:
        out += ["", "Sources cancelled under D158", ""]
        out += [f"- `{path}` — {reason}" for path, reason in result["cancelled"].items()]
    if result["missing"] or result["unregistered"]:
        out += [
            "",
            "**Not final.** Sources not built yet: "
            + (", ".join(f"`{m}`" for m in result["missing"]) or "none")
            + ". Owner lists no source covers: "
            + (", ".join(f"`{u}`" for u in result["unregistered"]) or "none")
            + ".",
        ]
    if result["pending"]:
        out += [
            "",
            f"**{result['pending']} pending field question(s)** (state `pending`): the list is "
            "final only without them.",
        ]
    read_lists = [path for paths in result["run_lists"].values() for path in paths]
    if read_lists:
        out += ["", "Run lists read: " + ", ".join(f"`{path}`" for path in read_lists) + "."]
    if D17_LIST in result["cancelled"]:
        out += [
            "",
            f"**{len(result['image_none_unresearched'])} unresearched site(s)** remain listed "
            "under `image-none` because D158 cancelled picture research.",
        ]
    elif result["image_none_unresearched"]:
        named = ", ".join(f"`{s}`" for s in result["image_none_unresearched"][:20])
        out += [
            "",
            f"**{len(result['image_none_unresearched'])} site(s) without a picture carry no "
            f"reason** (no picture-research list names them; D17 researches every one): {named}"
            + (" ..." if len(result["image_none_unresearched"]) > 20 else "")
            + ". The list is final only without them.",
        ]
    for topic in result["counts"]:
        title, decision = _title(topic)
        mine = [r for r in result["rows"] if r["topic"] == topic]
        out += [
            "",
            f"## {title}: {len(mine)} ({decision})",
            "",
            "| site | country | source | state | reason |",
            "|---|---|---|---|---|",
        ]
        out += [
            f"| {_cell(r['name'])} (`{r['site_id']}`) | {_cell(r['country'])} | {r['source']} | "
            f"{r['state']} | {_cell(r['reason'])} |"
            for r in mine
        ]
    return "\n".join(out) + "\n"


def write(result: Mapping[str, Any], out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / OUT_JSONL).write_text(
        "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in result["rows"]),
        encoding="utf-8",
        newline="\n",
    )
    (out / OUT_MD).write_text(render(result), encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("build")
    cmd.add_argument("--final", action="store_true", help="refuse while a source is not final")
    cmd.add_argument("--d158", action="store_true", help="apply the D13, D17 and D59 cancellations")
    cmd.add_argument("--dry-run", action="store_true", help="check the list without writing files")
    args = parser.parse_args(argv)
    try:
        result = build(final=args.final, d158=args.d158)
    except (OwnerListFinalError, OL.OwnerListError, R.RuleError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    if not args.dry_run:
        write(result, ROOT / OUT_DIR)
    print(
        json.dumps(
            {k: v for k, v in result.items() if k != "rows"} | {"rows": len(result["rows"])},
            ensure_ascii=False,
            indent=1,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
