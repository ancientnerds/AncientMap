"""The served-image decisions as planned rows for the shared image writer, and their acceptance.

One rule per outcome (O6: "Belegt ersetzen, sonst leeren"), each site decided on its own:

* **confirmed** - the vision check called the served image `depicts` (or, with `--population
  unconfirmed`, the pre-check confirmed it): the page keeps it. `wd2-align`: the site's
  `thumbnail_url` becomes the served row's local file when it names anything else, so the globe
  shows the confirmed image too (`gallery_audit/decide.py` rule T1). A served thumbnail that was
  checked through its file because its own address serves no picture (`vision.file_behind`) gets
  the rendering of that file the check was shown (`wd2-thumb`).
* **replaced** - the replacement stage picked a gallery row (`G`) it called `depicts`: `wd2-hero`
  moves the hero flag onto it (and off the row that held it), `wd2-align` points the thumbnail at
  it, and `wd2-exclude` takes out of the gallery every live row judged `other_site` - the served
  one by the check, the others by the replacement stage: another site's picture does not stay on
  this site's page. A row judged `region_or_type` stays in the gallery below the new hero.
* **cleared** - nothing the lane can serve depicts the site: `wd2-exclude` excludes every live row
  (each was called not `depicts` - the served one by the check, every other one by the replacement
  stage) and takes the hero flag off it; `wd2-thumb` sets `thumbnail_url` to the rendering of the
  confirmed Commons file the replacement stage picked (`W`) - the bytes the agent was shown - else
  to NULL. The site then serves no image on its page.
* **no image** - the site serves nothing and nothing this run found depicts it: nothing moves. The
  measured reason is the answer's `basis` in `REPLACE.jsonl`, and no row moves, so no journal row
  is written for it.
* **unjudged** - the site serves an image and this run did not judge it: the population of a
  claim-only plan, which examines the claims of the sites that serve nothing and leaves the rest
  as the delivered run left them. The plan says "unjudged" instead of claiming a verdict it never
  made, and moves nothing.
* **claimed** - the site serves nothing while its own Wikidata item claims a file (P18/P373), and
  the replacement stage called a claimed file `depicts`: `wd2-thumb` sets `thumbnail_url` to the
  rendering the agent was shown, which is the whole write - the popup and the detail page read
  `thumbnail_url` first, and the site has no image row to move.

A site that serves nothing is left as it is. Every change carries the verdicts it rests on.

**A run of the site review** (`--population review`) moves or removes a picture only on two answers
(`_twice_denied`). The served picture has them from the review and the check; every other one from
the replacement stage and its second agent (`served-confirm`). So a new hero and a new thumbnail
need two `depicts`, and a row leaves the gallery when both agents say it is not this site. A row
that stays although no picture is confirmed - one only one agent called wrong, or the owner's own
link that shows the region or the type - is what the page then falls back on: the outcome is
**removed**, `STAYS.jsonl` lists the row, and `review.unsettled` has a disputed one asked again.

The writer is `gallery_audit/chunk_writer.py` (chunks of at most 100 sites, one transaction each,
the conditional old value, the journal row, `ROLLBACK.sql` written first). Its read-back proves the
rows; `accept` proves the outcome - every site of a chunk serves exactly what this plan says, on
the page and on the globe - read-only, and exits 0 only with 0 deviations.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve()
ROOT = _HERE.parents[3]
for _path in (ROOT, ROOT / "scripts" / "remediation"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from gallery_audit import chunk_writer as CW  # noqa: E402
from hero_repair.thumbnail import local_path  # noqa: E402
from image_roles.stage import folder_size  # noqa: E402

from served_image import precheck as PC  # noqa: E402
from served_image import state as ST  # noqa: E402
from served_image import vision as V  # noqa: E402

LANE_NAME = "served-image"
TEST_ID = "WD2/served-image"
LABEL = "served image"
#: `served-image-2026-09-26`, `...-26b` (a second run of the day) or `...-2026-10-08-os47` (a named
#: run: the D15 re-check of the 47 heroes). The group is the journal stamp.
RUN_RE = re.compile(r"served-image-(\d{4}-\d{2}-\d{2}(?:[a-z]|-[a-z0-9]+)?)")

RULE_ALIGN = "wd2-align"
RULE_HERO = "wd2-hero"
RULE_EXCLUDE = "wd2-exclude"
RULE_THUMB = "wd2-thumb"

CHUNKS = "chunks"
EXPECTED = "EXPECTED.jsonl"
SUMMARY = "PLAN_SUMMARY.json"
#: The gallery rows of a review run that were not called `depicts` and stay all the same.
STAYS = "STAYS.jsonl"
STAYS_OWNER = "the owner's own link shows the region or the type"
STAYS_DISPUTED = "one of two agents says it is not this site"

CONFIRMED, REPLACED, CLEARED, NOTHING = "confirmed", "replaced", "cleared", "no image"
#: D15: a rechecked hero the checker called `region_or_type` stays - the picture is the owner's 2025
#: link and a view of the right place is not a picture of another site. Planned like `confirmed`
#: (the globe's thumbnail follows the served row), named apart so the report can tell them.
KEPT = "kept"
#: A picture the site review could only call unclear and this check says is not the site: one verdict
#: against it, so nothing moves until the second check of a run of its own (`review.unsettled`).
UNSETTLED = V.UNSETTLED
#: A denied picture left, none is confirmed in its place, and a row nobody may remove (`STAYS`) is
#: what the page shows now.
REMOVED = "removed"
#: The site serves nothing, its own Wikidata item claims a file, and the replacement stage called a
#: claimed file `depicts`: it now serves that file. Not `cleared` - that outcome means the site was
#: emptied, and the goal's report tells the two apart.
CLAIMED = "claimed"
#: The site serves an image and this run did not judge it: a claim-only plan leaves it alone and
#: says so, rather than leaving the cell unnamed or claiming a verdict it never made.
UNJUDGED = "unjudged"


def lane_for(run: Path) -> CW.Lane:
    """The journal identity of a run: lane `served-image`, stamped with the run directory's date."""
    match = RUN_RE.fullmatch(run.name)
    if match is None:
        raise ST.StateError(f"{run} is not a run directory (served-image-YYYY-MM-DD[a-z|-name])")
    return CW.Lane(LANE_NAME, TEST_ID, f"{LANE_NAME}-{match.group(1)}", "authoritative", LABEL)


def _bool(value: Any) -> str:
    return "true" if value else "false"


@dataclass
class SitePlan:
    """One site's outcome: what it will serve, and the changes that make it so."""

    site_id: str
    outcome: str
    served_image_id: int | None
    thumbnail_url: str | None
    changes: list[CW.Change] = field(default_factory=list)
    may_empty: bool = False
    #: The site's rows of `STAYS.jsonl`.
    stays: list[dict[str, Any]] = field(default_factory=list)

    def expected(self) -> dict[str, Any]:
        return {
            "site_id": self.site_id,
            "outcome": self.outcome,
            "served_image_id": self.served_image_id,
            "thumbnail_url": self.thumbnail_url,
        }


def _evidence_check(check: Mapping[str, Any]) -> dict[str, Any]:
    first = {"first_verdict": check["first_verdict"]} if "first_verdict" in check else {}
    return first | {
        "source": "served_image/CHECK.jsonl",
        "stage": V.STAGE_CHECK,
        "image_id": check["served"].get("image_id"),
        "file": check["served"].get("file"),
        "verdict": check["verdict"],
        "shows": check["shows"],
        "basis": check["basis"],
        "answered_by": check["answered_by"],
        "prompt_sha256": check["prompt_sha256"],
    }


def _evidence_precheck(pre: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "source": "served_image/PRECHECK.jsonl",
        "status": pre["status"],
        "reason": pre["reason"],
        "qid": pre["qid"],
        "file": pre["served"].get("file"),
    }


def _evidence_replace(
    rep: Mapping[str, Any], label: str | None, stage: str = V.STAGE_REPLACE
) -> dict[str, Any]:
    shown = {c["label"]: c for c in rep["candidates_shown"]}
    out = {
        "source": f"served_image/{V.STAGE_FILES[stage][2]}",
        "stage": stage,
        "pick": rep["pick"],
        "basis": rep["basis"],
        "answered_by": rep["answered_by"],
        "prompt_sha256": rep["prompt_sha256"],
    }
    if label is not None:
        out |= {
            "label": label,
            "verdict": rep["candidates"][label],
            "image_id": shown[label]["image_id"],
            "file": shown[label]["file"],
        }
    return out


def _thumb(
    site: Mapping[str, Any], new: str | None, rule: str, reason: str, evidence: list[dict[str, Any]]
) -> list[CW.Change]:
    old = site.get("thumbnail_url") or None
    if old == new:
        return []
    sid = str(site["id"])
    return [CW.Change("unified_sites", "thumbnail_url", sid, sid, old, new, rule, reason, evidence)]


def _claimed(site: Mapping[str, Any], rep: Mapping[str, Any] | None, *, asked: bool) -> SitePlan:
    """A site that serves no image, asked about the files its own Wikidata item claims.

    There is no gallery row to exclude and no hero to move, so the whole write is `wd2-thumb`:
    the popup and the detail page read `thumbnail_url` first (`useGalleryData.ts`,
    `siteApi.ts`), so the confirmed file's rendering is what the site then serves. A pick of
    nothing keeps the outcome `no image` - the measured reason is the answer's `basis` in
    `REPLACE.jsonl`, and no row moves, so no journal row is written for it.
    """
    sid = str(site["id"])
    thumb = site.get("thumbnail_url") or None
    if rep is None:
        if asked:
            raise ST.StateError(
                f"{sid}: asked about the files its item claims and has no replacement answer"
            )
        return SitePlan(sid, NOTHING, None, thumb)
    shown = {c["label"]: c for c in rep["candidates_shown"]}
    pick = rep["pick"]
    if pick is None:
        return SitePlan(sid, NOTHING, None, thumb)
    chosen = shown[pick]
    if chosen["kind"] != V.COMMONS_CANDIDATE:
        raise ST.StateError(
            f"{sid}: picked {pick}, a gallery file, but the site serves no gallery file"
        )
    new = str(chosen["url"])
    reason = (
        f"the site served no image; the Commons file {chosen['file']!r}, which its own Wikidata "
        f"item claims, depicts it"
    )
    evidence = [_evidence_replace(rep, pick)]
    return SitePlan(sid, CLAIMED, None, new, _thumb(site, new, RULE_THUMB, reason, evidence))


def decide_site(
    site: Mapping[str, Any],
    rows: Sequence[Mapping[str, Any]],
    pre: Mapping[str, Any],
    check: Mapping[str, Any] | None,
    rep: Mapping[str, Any] | None,
    *,
    population: str,
    asked: bool = False,
    second: Mapping[str, Any] | None = None,
) -> SitePlan:
    sid = str(site["id"])
    served = pre["served"]
    thumb = site.get("thumbnail_url") or None
    if pre["status"] == PC.NO_IMAGE:
        return _claimed(site, rep, asked=asked)
    live = ST.live_rows(rows)
    if check is None:
        if population == V.CLAIMED_ONLY:
            # This run judged the claims of the sites that serve nothing, nothing else: the site
            # keeps what it serves, unexamined here. A verdict of its own would be a lie.
            return SitePlan(sid, UNJUDGED, served.get("image_id"), thumb, ())
        if population != V.UNCONFIRMED_ONLY or pre["status"] not in PC.CONFIRMED:
            raise ST.StateError(f"{sid}: the served image has no check answer")
        evidence = [_evidence_precheck(pre)]
    elif not V.needs_replacement(check, population):
        evidence = [_evidence_precheck(pre), _evidence_check(check)]
    elif population == V.REVIEW:
        return _twice_denied(site, live, pre, check, rep, second)
    else:
        return _not_depicting(site, live, pre, check, rep)
    if population == V.REVIEW and check is not None and V.review_result(check) == V.UNSETTLED:
        row_id = served["image_id"] if served["kind"] == ST.GALLERY else None
        return SitePlan(sid, UNSETTLED, row_id, thumb)
    outcome = KEPT if check is not None and check["verdict"] == V.REGION_OR_TYPE else CONFIRMED
    if served["kind"] != ST.GALLERY:
        repair = check["repair"] if check is not None else None
        if repair is None:
            return SitePlan(sid, outcome, None, thumb)
        reason = (
            f"the served thumbnail's file depicts the site, but its address serves no picture "
            f"({repair['error']}): the thumbnail becomes the file's rendering the check was shown"
        )
        evidence = [*evidence, {"source": "served_image/CHECK.jsonl", "repair": dict(repair)}]
        new = repair["render_url"]
        return SitePlan(sid, outcome, None, new, _thumb(site, new, RULE_THUMB, reason, evidence))
    row = next(r for r in live if int(r["id"]) == served["image_id"])
    target = local_path(sid, str(row["filename"]))
    what = (
        "stays: the recheck calls it a view of the right place, and it is the owner's link"
        if outcome == KEPT
        else "depicts the site"
    )
    reason = f"the served image {row['id']} {what}; the globe shows it too"
    changes = _thumb(site, target, RULE_ALIGN, reason, evidence)
    return SitePlan(sid, outcome, int(row["id"]), target, changes)


def _other_sites_out(
    sid: str,
    live: Sequence[Mapping[str, Any]],
    served: Mapping[str, Any],
    check: Mapping[str, Any],
    rep: Mapping[str, Any],
    shown: Mapping[str, Mapping[str, Any]],
) -> list[CW.Change]:
    """A replaced site's live rows judged `other_site` leave its gallery, each with its verdict:
    the served row by the check, a `G` candidate by the replacement stage."""
    judged: dict[int, list[dict[str, Any]]] = {}
    if check["verdict"] == V.OTHER_SITE:
        judged[int(served["image_id"])] = [_evidence_check(check)]
    for label, verdict in rep["candidates"].items():
        if verdict == V.OTHER_SITE and shown[label]["kind"] == V.GALLERY_CANDIDATE:
            judged[int(shown[label]["image_id"])] = [
                _evidence_check(check),
                _evidence_replace(rep, label),
            ]
    return [
        CW.Change(
            "wiki_images",
            "is_excluded",
            str(row["id"]),
            sid,
            "false",
            "true",
            RULE_EXCLUDE,
            f"row {row['id']} shows another site and leaves the gallery; a picture of this site "
            "replaces the served image",
            judged[int(row["id"])],
        )
        for row in live
        if int(row["id"]) in judged
    ]


def _not_depicting(
    site: Mapping[str, Any],
    live: Sequence[Mapping[str, Any]],
    pre: Mapping[str, Any],
    check: Mapping[str, Any],
    rep: Mapping[str, Any] | None,
) -> SitePlan:
    """A served image the check did not call `depicts`: replaced by a gallery row, or cleared."""
    sid = str(site["id"])
    served = pre["served"]
    base = [_evidence_check(check)]
    pick = rep["pick"] if rep is not None else None
    shown = {c["label"]: c for c in rep["candidates_shown"]} if rep is not None else {}
    if pick is not None and shown[pick]["kind"] == V.GALLERY_CANDIDATE:
        new_id = int(shown[pick]["image_id"])
        new = next(r for r in live if int(r["id"]) == new_id)
        evidence = [*base, _evidence_replace(rep or {}, pick)]
        changes: list[CW.Change] = []
        for row in live:
            if row.get("is_hero") and int(row["id"]) != new_id:
                changes.append(
                    CW.Change(
                        "wiki_images",
                        "is_hero",
                        str(row["id"]),
                        sid,
                        "true",
                        "false",
                        RULE_HERO,
                        f"the hero {row['id']} does not depict the site; {new_id} replaces it",
                        evidence,
                    )
                )
        changes.append(
            CW.Change(
                "wiki_images",
                "is_hero",
                str(new_id),
                sid,
                _bool(new.get("is_hero")),
                "true",
                RULE_HERO,
                f"{new_id} depicts the site and replaces the served image",
                evidence,
            )
        )
        changes += _other_sites_out(sid, live, served, check, rep or {}, shown)
        target = local_path(sid, str(new["filename"]))
        changes += _thumb(site, target, RULE_ALIGN, "the globe shows the replacement too", evidence)
        return SitePlan(sid, REPLACED, new_id, target, changes)
    # cleared: no gallery row depicts the site
    changes = []
    labels = {c["image_id"]: c["label"] for c in shown.values() if c["image_id"] is not None}
    for row in live:
        rid = int(row["id"])
        if rid == served.get("image_id"):
            evidence = base
        elif rid in labels and rep is not None:
            evidence = [*base, _evidence_replace(rep, labels[rid])]
        else:
            raise ST.StateError(
                f"{sid}: live row {rid} was neither checked nor shown as a candidate"
            )
        reason = f"row {rid} does not depict the site, and no gallery row does"
        if row.get("is_hero"):
            changes.append(
                CW.Change(
                    "wiki_images",
                    "is_hero",
                    str(rid),
                    sid,
                    "true",
                    "false",
                    RULE_EXCLUDE,
                    reason,
                    evidence,
                )
            )
        changes.append(
            CW.Change(
                "wiki_images",
                "is_excluded",
                str(rid),
                sid,
                "false",
                "true",
                RULE_EXCLUDE,
                reason,
                evidence,
            )
        )
    if pick is not None:
        chosen = shown[pick]
        new_thumb: str | None = str(chosen["url"])
        reason = f"no gallery row depicts the site; the Commons file {chosen['file']!r} does"
        evidence = [*base, _evidence_replace(rep or {}, pick)]
    else:
        new_thumb = None
        reason = "nothing the lane can serve depicts the site (O6: else no image)"
        evidence = [*base] + ([_evidence_replace(rep, None)] if rep is not None else [])
    changes += _thumb(site, new_thumb, RULE_THUMB, reason, evidence)
    return SitePlan(sid, CLEARED, None, new_thumb, changes, may_empty=bool(live))


def _hero(
    row: Mapping[str, Any], sid: str, new: bool, rule: str, why: str, evidence: list[dict[str, Any]]
) -> CW.Change:
    old, now = _bool(row.get("is_hero")), _bool(new)
    return CW.Change("wiki_images", "is_hero", str(row["id"]), sid, old, now, rule, why, evidence)


def _twice_denied(
    site: Mapping[str, Any],
    live: Sequence[Mapping[str, Any]],
    pre: Mapping[str, Any],
    check: Mapping[str, Any],
    rep: Mapping[str, Any] | None,
    second: Mapping[str, Any] | None,
) -> SitePlan:
    """A served picture that the review and the check both deny, in a review run.

    It leaves the page. What replaces it, and which other rows leave the gallery, rests on what the
    two agents of the replacement question both say (`V.candidate_verdict`): the hero moves onto a
    row both call `depicts`; without one the rows both call wrong leave as well, and the page shows
    the Commons file both call `depicts`, a row that stays, or nothing."""
    sid, served = str(site["id"]), pre["served"]
    base = [_evidence_check(check)]
    answers = [] if rep is None else [(rep, V.STAGE_REPLACE)]
    if rep is not None and V.needs_confirmation(rep):
        if second is None:
            raise ST.StateError(f"{sid}: the replacement answer has no second one ({V.CONFIRM})")
        if second["candidates_shown"] != rep["candidates_shown"]:
            raise ST.StateError(f"{sid}: the two replacement answers are about other candidates")
        answers.append((second, V.STAGE_CONFIRM))
    shown = {c["label"]: c for c in rep["candidates_shown"]} if rep is not None else {}
    said = [answer["candidates"] for answer, _ in answers]
    verdict = {label: V.candidate_verdict(said[0][label], said[-1][label]) for label in shown}

    def proof(label: str | None) -> list[dict[str, Any]]:
        return [*base, *(_evidence_replace(answer, label, stage) for answer, stage in answers)]

    label_of = {c["image_id"]: label for label, c in shown.items() if c["image_id"] is not None}
    row_of = {int(r["id"]): r for r in live}
    unasked = set(row_of) - set(label_of) - {served.get("image_id")}
    if unasked:
        raise ST.StateError(f"{sid}: live row {min(unasked)} was neither checked nor shown")

    # the pick: what an agent chose before what neither did, and a gallery row before a file
    chosen = [answer["pick"] for answer, _ in answers]
    named = [label for label in [*chosen, *shown] if label and verdict[label] == V.DEPICTS]
    named.sort(key=lambda label: shown[label]["kind"] != V.GALLERY_CANDIDATE)
    pick = named[0] if named else None
    new_hero = None if pick is None else shown[pick]["image_id"]

    stays: list[dict[str, Any]] = []
    leaves: dict[int, list[dict[str, Any]]] = {}
    if served.get("image_id") in row_of and (new_hero is None or check["verdict"] == V.OTHER_SITE):
        leaves[served["image_id"]] = base
    for rid, label in label_of.items():
        picture = {"file": shown[label]["file"], "url": row_of[rid].get("original_url")}
        if verdict[label] == V.UNSETTLED:
            reason = STAYS_DISPUTED
        elif verdict[label] == V.REGION_OR_TYPE and V.is_owner_link(picture, check):
            reason = STAYS_OWNER
        else:
            if verdict[label] == V.OTHER_SITE or (
                verdict[label] == V.REGION_OR_TYPE and new_hero is None
            ):
                leaves[rid] = proof(label)
            continue
        against = next(answer for answer, _ in answers if answer["candidates"][label] != V.DEPICTS)
        stays.append(
            {
                "site_id": sid,
                "image_id": rid,
                "file": picture["file"],
                "reason": reason,
                "verdict": against["candidates"][label],
                "basis": against["basis"],
                "answered_by": against["answered_by"],
                "model": against["model"],
                # a file both call `depicts` that this row keeps off the page
                "confirmed_file": shown[pick]["file"] if pick and new_hero is None else None,
            }
        )

    changes: list[CW.Change] = []
    if new_hero is not None:
        evidence = proof(pick)
        for row in live:
            if row.get("is_hero") and int(row["id"]) != new_hero:
                why = f"the hero {row['id']} does not depict the site; {new_hero} replaces it"
                changes.append(_hero(row, sid, False, RULE_HERO, why, evidence))
        why = f"{new_hero} depicts the site and replaces the served image"
        changes.append(_hero(row_of[new_hero], sid, True, RULE_HERO, why, evidence))
    for row in live:
        rid = int(row["id"])
        if rid not in leaves:
            continue
        why = f"row {rid} is not a picture of this site: two answers say so"
        if new_hero is None and row.get("is_hero"):
            changes.append(_hero(row, sid, False, RULE_EXCLUDE, why, leaves[rid]))
        changes.append(
            CW.Change(
                "wiki_images", "is_excluded", str(rid), sid, "false", "true",
                RULE_EXCLUDE, why, leaves[rid],
            )
        )  # fmt: skip

    if new_hero is not None:
        target = local_path(sid, str(row_of[new_hero]["filename"]))
        why = "the globe shows the replacement too"
        changes += _thumb(site, target, RULE_ALIGN, why, evidence)
        return SitePlan(sid, REPLACED, new_hero, target, changes, stays=stays)
    head = ST.served_row([r for r in live if int(r["id"]) not in leaves])
    if head is not None:
        target = local_path(sid, str(head["filename"]))
        why = f"the served picture left the page, which shows row {head['id']} now; the globe too"
        changes += _thumb(site, target, RULE_ALIGN, why, proof(label_of[int(head["id"])]))
        return SitePlan(sid, REMOVED, int(head["id"]), target, changes, stays=stays)
    render = None if pick is None else str(shown[pick]["url"])
    why = (
        "nothing two answers call a picture of the site is left (O6: else no image)"
        if pick is None
        else f"no gallery row depicts the site; the Commons file {shown[pick]['file']!r} does"
    )
    changes += _thumb(site, render, RULE_THUMB, why, proof(pick))
    return SitePlan(sid, CLEARED, None, render, changes, may_empty=bool(live))


# ------------------------------------------------------------------------------ the plan
def _by_site(rows: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    out: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        if row["site_id"] in out:
            raise ST.StateError(f"{row['site_id']} is answered twice")
        out[row["site_id"]] = row
    return out


def _claims_a_file(prechecks: Mapping[str, Mapping[str, Any]]) -> bool:
    """Whether any site that serves no image has a Wikidata item - the only state `export-replace`
    can settle, because the pre-check stops at "serves no image" and never reads the item.

    The plan refuses to run without that export, so a claim can never be skipped unnoticed: the
    export names the sites that really claim a file (`claimed_sites`) and this gate cannot tell
    them apart from the ones that claim nothing.
    """
    return any(pre["status"] == PC.NO_IMAGE and pre["qid"] for pre in prechecks.values())


def _require_role(population: str, rows: Any, name: str) -> None:
    """A recheck's answers are the adversarial role's, whatever the importer was told: the plan
    reads the stamps of `name` itself (owner decision D6)."""
    role = V.population_role(population)
    if role is None:
        return
    problems = V.role_problems(list(rows), role)
    if problems:
        raise ST.StateError(
            f"{len(problems)} answer(s) of {name} are not the {role} role's (first: {problems[0]})"
        )


def build(run: Path) -> tuple[list[SitePlan], dict[str, Any]]:
    state = ST.load_read(run / "READ.json")
    V.verify_precheck(run)
    prechecks = PC.load_prechecks(run / PC.PRECHECK_FILE)
    sites = V.run_sites(run)
    if sites is not None:
        # a run restricted to named sites (D15) plans those and nothing else
        prechecks = {sid: pre for sid, pre in prechecks.items() if sid in set(sites)}
    if (run / V.EXPORT_CHECK).exists():
        record = json.loads((run / V.EXPORT_CHECK).read_text(encoding="utf-8"))
        if record["read_sha256"] != state.sha256:
            raise ST.StateError("CHECK was exported from another READ.json - re-run the lane")
        population = record["population"]
        checks = _by_site(V.read_jsonl(run / V.CHECK))
        _require_role(population, checks.values(), V.CHECK)
    else:
        # A claim-only run: the served images were judged by the 2026-09-30 run and delivered, so
        # this plan may not touch them and must say that instead of claiming them as its own.
        population = V.CLAIMED_ONLY
        checks = {}
    failed = [c for c in checks.values() if V.needs_replacement(c, population)]
    replaces: dict[str, Mapping[str, Any]] = {}
    seconds: dict[str, Mapping[str, Any]] = {}
    claimed: set[str] = set()
    without: set[str] = set()
    if failed or _claims_a_file(prechecks):
        replace_record = json.loads((run / V.EXPORT_REPLACE).read_text(encoding="utf-8"))
        if not replace_record["claimed_only"] and replace_record["check_sha256"] != ST.file_sha256(
            run / V.CHECK
        ):
            raise ST.StateError("REPLACE was exported from another CHECK.jsonl")
        if replace_record["claimed_only"] and failed:
            raise ST.StateError(
                f"the replace export covered the claimed files only, but {len(failed)} served "
                "image(s) were judged and did not show their site"
            )
        if not replace_record["claimed_only"] and population == V.CLAIMED_ONLY:
            raise ST.StateError(
                "the replace export judged the served images, but this run has no check stage"
            )
        without = {w["site_id"] for w in replace_record["without_candidates"]}
        claimed = set(replace_record["claimed_sites"])
        replaces = (
            dict(_by_site(V.read_jsonl(run / V.REPLACE)))
            if replace_record["questions"] and (run / V.REPLACE).exists()
            else {}
        )
        _require_role(population, replaces.values(), V.REPLACE)
        missing = {c["site_id"] for c in failed} - without - set(replaces)
        if missing:
            raise ST.StateError(f"{len(missing)} failed image(s) have no replacement answer")
        if population == V.REVIEW and any(map(V.needs_confirmation, replaces.values())):
            confirm_record = json.loads((run / V.EXPORT_CONFIRM).read_text(encoding="utf-8"))
            if confirm_record["replace_sha256"] != ST.file_sha256(run / V.REPLACE):
                raise ST.StateError("CONFIRM was exported from another REPLACE.jsonl")
            seconds = _by_site(V.read_jsonl(run / V.CONFIRM))
            _require_role(population, seconds.values(), V.CONFIRM)
        # A site that serves no image while its item claims a file: without this the plan would
        # plan it as "no image" and the claim would never be examined - the lane's blind spot.
        unexamined = claimed - without - set(replaces)
        if unexamined:
            raise ST.StateError(
                f"{len(unexamined)} site(s) that serve no image were asked about the files their "
                "Wikidata item claims and have no replacement answer"
            )
    plans = [
        decide_site(
            state.sites[sid],
            state.rows.get(sid, ()),
            prechecks[sid],
            checks.get(sid),
            replaces.get(sid),
            population=population,
            asked=sid in claimed,
            second=seconds.get(sid),
        )
        for sid in state.site_ids()
        if sid in prechecks
    ]
    counts: dict[str, int] = {}
    for p in plans:
        counts[p.outcome] = counts.get(p.outcome, 0) + 1
    counts["sites with a change"] = sum(1 for p in plans if p.changes)
    counts["rows"] = sum(len(p.changes) for p in plans)
    return plans, {"population": population, "counts": counts}


def write_plan(run: Path) -> dict[str, Any]:
    plans, summary = build(run)
    changes = [c for p in plans for c in p.changes]
    out = run / CHUNKS
    if (out / EXPECTED).exists():
        raise ST.StateError(f"{out} holds a plan already - a delivered plan is never replaced")
    chunks = (
        CW.chunk_changes(
            lane_for(run),
            changes,
            may_empty=[p.site_id for p in plans if p.may_empty and p.changes],
        )
        if changes
        else []
    )
    CW.emit_chunks(out, chunks)
    chunk_of = {sid: chunk.number for chunk in chunks for sid in chunk.sites}
    out.mkdir(parents=True, exist_ok=True)
    (out / EXPECTED).write_text(
        "".join(
            json.dumps(p.expected() | {"chunk": chunk_of.get(p.site_id)}, sort_keys=True) + "\n"
            for p in plans
        ),
        encoding="utf-8",
        newline="\n",
    )
    if summary["population"] == V.REVIEW:
        stays = [row for p in plans for row in p.stays]
        ST.write_text_once(out / STAYS, ST.jsonl_text(stays))
        summary["counts"]["rows that stay by name"] = len(stays)
    summary |= {"chunks": len(chunks), "lane": asdict(lane_for(run))}
    (out / SUMMARY).write_text(
        json.dumps(summary, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return summary


def prune_pictures(run: Path, handoff: Path) -> dict[str, Any]:
    """Delete the candidate pictures of a planned run: the `images/` of the replacement handoff or
    of its second agents' (one call each) and the bytes the Commons client downloaded for the run
    (`commons/files/`; its answers stay).

    The import compared each with the sha256 its question names, and nothing reads them after the
    plan. The check stage's pictures are not touched: its manifest names them, so the handoff would
    no longer validate. Refused before the plan is written and for any other handoff."""
    if not (run / CHUNKS / EXPECTED).is_file():
        raise ST.StateError(f"{run} has no plan yet: the pictures are still needed")
    if V.stage_of(run, handoff) == V.STAGE_CHECK:
        raise ST.StateError(f"{handoff} is not a replacement handoff of {run}")
    gone = {}
    for folder in (handoff / V.OH.IMAGES_DIR, run / "commons" / "files"):
        if folder.is_dir():
            files, size = folder_size(folder)
            shutil.rmtree(folder)
            gone[folder.as_posix()] = {"pictures": files, "bytes": size}
    if not gone:
        raise ST.StateError(f"{run} holds no candidate picture - nothing to prune")
    return gone


# ------------------------------------------------------------------------------ acceptance
ACCEPT_SITES_SQL = """SELECT row_to_json(t) FROM (
  SELECT u.id::text AS id, u.thumbnail_url, u.source_id FROM unified_sites u
   WHERE u.id IN ({ids}) ORDER BY u.id
) t;"""
ACCEPT_IMAGES_SQL = """SELECT row_to_json(t) FROM (
  SELECT w.id, w.site_id::text AS site_id, w.filename, w.is_hero, w.is_lead, w.is_excluded,
         w.sort_order FROM wiki_images w WHERE w.site_id IN ({ids}) ORDER BY w.site_id, w.id
) t;"""


def deviations(
    expected: Sequence[Mapping[str, Any]],
    sites: Sequence[Mapping[str, Any]],
    images: Sequence[Mapping[str, Any]],
) -> list[str]:
    """What production serves against what the plan says, per site - each difference named."""
    by_site = {str(s["id"]): s for s in sites}
    rows: dict[str, list[Mapping[str, Any]]] = {}
    for row in images:
        rows.setdefault(str(row["site_id"]), []).append(row)
    out: list[str] = []
    for want in expected:
        sid = want["site_id"]
        site = by_site.get(sid)
        if site is None or site["source_id"] != ST.CURATED_SOURCE:
            out.append(f"{sid}: not a curated site in production")
            continue
        head = ST.served_row(rows.get(sid, ()))
        served = None if head is None else int(head["id"])
        if served != want["served_image_id"]:
            out.append(f"{sid}: serves image {served}, the plan says {want['served_image_id']}")
        if (site["thumbnail_url"] or None) != want["thumbnail_url"]:
            out.append(
                f"{sid}: thumbnail_url {site['thumbnail_url']!r}, the plan says "
                f"{want['thumbnail_url']!r}"
            )
        heroes = [r for r in rows.get(sid, ()) if r["is_hero"]]
        if len(heroes) > 1 or any(r["is_excluded"] for r in heroes):
            out.append(f"{sid}: {len(heroes)} hero row(s), an excluded one among them or two")
    return out


def accept(run: Path, chunk: Path) -> dict[str, Any]:
    """Read-only: every site of `chunk` serves what the plan says. 0 deviations or exit 1."""
    delivered = CW.check_delivered(chunk)
    expected = [
        json.loads(line)
        for line in (run / CHUNKS / EXPECTED).read_text(encoding="utf-8").splitlines()
        if line
    ]
    mine = [e for e in expected if e["chunk"] == delivered.number]
    if {e["site_id"] for e in mine} != set(delivered.sites):
        raise ST.StateError(f"{chunk}: EXPECTED.jsonl and the chunk name different sites")
    ids = ", ".join(f"'{e['site_id']}'::uuid" for e in mine)
    found = deviations(
        mine,
        CW.pv.read_rows(ACCEPT_SITES_SQL.replace("{ids}", ids)),
        CW.pv.read_rows(ACCEPT_IMAGES_SQL.replace("{ids}", ids)),
    )
    return {"chunk": delivered.number, "sites": len(mine), "deviations": found}
