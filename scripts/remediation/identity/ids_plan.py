"""The write of the ids lane: the links two independent answers agree on, wave by wave.

A wave (at most 100 sites, `waves.py`) is one link step of L5's kind: `site_external_ids` rows by their
full key and `unified_sites.source_url`, rendered by `qid_repair.render_split(removals=True)` and run
through `l5/links.py` (check, rehearse, probe-guards, apply, verify, rehearse-rollback). An answer
inserts a missing row, replaces a wrong one, and removes one nothing replaces. The step's guards
refuse an insert where a row stands and an item another curated site carries.

**source_url** changes only when it is an English Wikipedia article other than the one the answer
gives. It then becomes that article, or the page the readers named as being about exactly this site,
or empty. Left alone it would undo the write: the daily `refresh_site_external_ids` derives both ids
from it for a site without a row.

Nothing here writes to production.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve()
REPO = _HERE.parents[3]
for _root in (str(REPO), str(_HERE.parents[1]), str(REPO / "output" / "remediation" / "tools")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

import qid_repair as QR  # noqa: E402
from l5 import links as L5K  # noqa: E402
from l5 import plan as L5P  # noqa: E402
from mechanical import plan as MP  # noqa: E402

from identity import common, ids, waves  # noqa: E402
from identity import retarget_plan as RP  # noqa: E402
from identity.retarget import article_url  # noqa: E402
from pipeline.lyra.prospector.wiki import enwiki_title_from_url  # noqa: E402

RESEARCH = "ids 2026-12-21 (two independent readers name the same item, quotes machine-checked)"
LINK_STEP = 1
STEP_DIR = "ids"
SKIPPED_FILE = "LINKS_SKIPPED.jsonl"
RESULT_FILE = "RESULT.jsonl"
DUPLICATES_FILE = "DUPLICATES.jsonl"
OPEN_FILE = "OPEN_IDENTITY.txt"
CLOSING_FILE = "CLOSING.jsonl"
BY = "identity/ids"


def lane_dir(run: Path) -> Path:
    return run / ids.LANE


def step_wave(wave: str) -> Callable[[int], QR.Wave]:
    """The journal identity of a wave's link step."""

    def make(number: int) -> QR.Wave:
        if not 1 <= number <= 999:
            raise MP.PlanError(f"step {number} is not a step number")
        return QR.Wave(
            5,
            (),
            f"{wave}_ids-links-{number:03d}",
            QR.OUT / STEP_DIR / wave / f"step-{number:03d}",
            RESEARCH,
            None,
        )

    return make


def link_commands(wave: str) -> dict[str, Callable[[int], int]]:
    """The step's production commands (`l5/links.py`), bound to this wave's step identity."""
    make = step_wave(wave)
    return {
        name: (lambda number, _cmd=cmd: _cmd(number, step_wave=make))
        for name, cmd in L5K.COMMANDS.items()
    }


# ------------------------------------------------------------------------------------ the target
def target(ctx: Mapping[str, Any], agreed: Sequence[Mapping[str, Any]]) -> dict[str, str | None]:
    """The links and the source_url the agreed answers leave the site with."""
    answers = [d["data"] for d in agreed]
    title = answers[0]["enwiki_title"]
    url = ctx["source_url"]
    stored = enwiki_title_from_url(url)
    if stored is not None and stored != title:
        named = [a["source_url"] for a in answers if a["source_url"] is not None]
        url = article_url(title) if title is not None else (named[0] if named else None)
    return {"wikidata_qid": answers[0]["qid"], "enwiki_title": title, QR.URL_COLUMN: url}


def cells(ctx: Mapping[str, Any], goal: Mapping[str, str | None]) -> list[tuple[str, Any, Any]]:
    """`(kind, old, new)` for every value the target changes, on the links the question showed."""
    old = {
        "wikidata_qid": ctx["qids"][0] if ctx["qids"] else None,
        "enwiki_title": ctx["enwiki"][0] if ctx["enwiki"] else None,
        QR.URL_COLUMN: ctx["source_url"],
    }
    return [(kind, old[kind], new) for kind, new in goal.items() if new != old[kind]]


def writable(
    final: Sequence[Mapping[str, Any]], asked: Mapping[str, Mapping[str, Any]]
) -> dict[str, Mapping[str, Any]]:
    """The agreed sites whose links change: `site -> its final row`."""
    return {
        r["site_id"]: r
        for r in final
        if r["state"] in (ids.S_ITEM, ids.S_NONE)
        and cells(asked[r["site_id"]], target(asked[r["site_id"]], r["agreed"]))
    }


# ------------------------------------------------------------------------------------ the plan
def _evidence(agreed: Sequence[Mapping[str, Any]], kind: str, new: str | None) -> tuple[str, ...]:
    lines = [f"{kind} -> {new or '(removed)'}: two independent readers agree"]
    for d in agreed:
        data = d["data"]
        lines.append(
            f"{d['answered_by']} ({d['round']}): {data['verdict']} {data['qid'] or ''} - {data['why']}"
        )
        lines += [f'{q["url"]}: "{q["quote"]}"' for q in data["quotes"]]
        if data["facts"] is not None:
            lines.append(f"machine check: {data['facts']['note']}")
    return tuple(lines)


def _change(
    ctx: Mapping[str, Any], agreed: Sequence[Mapping[str, Any]], kind: str, old: Any, new: Any
) -> QR.Change:
    table = QR.SITES_TABLE if kind == QR.URL_COLUMN else QR.TABLE
    sid, test_id = str(ctx["site_id"]), f"IDS/{kind}"
    return QR.Change(
        site_id=sid,
        name=str(ctx["name"]),
        kind=kind,
        old_value=old,
        new_value=new,
        test_id=test_id,
        confidence=RP.CONFIDENCE,
        evidence=_evidence(agreed, kind, new),
        change_key=QR.change_key(sid, kind, old, new, test_id, table=table),
        table=table,
    )


def build_links(
    rows: Mapping[str, Mapping[str, Any]],
    asked: Mapping[str, Mapping[str, Any]],
    live: RP.Live,
) -> RP.LinkPlan:
    """A pure function of the agreed answers, the contexts they judged and one live read. A site that
    moved since it was asked, or whose item another curated record carries (hidden ones too: the
    step's guard counts them) or another site of the wave is given, is skipped with its reason."""
    plan = RP.LinkPlan()
    goals = {sid: target(asked[sid], r["agreed"]) for sid, r in rows.items()}
    planned: dict[str, list[str]] = {}
    for sid, goal in goals.items():
        if goal["wikidata_qid"] is not None:
            planned.setdefault(goal["wikidata_qid"], []).append(sid)
    for sid in sorted(rows):
        ctx, now, item = asked[sid], live.sites.get(sid), goals[sid]["wikidata_qid"]

        def skip(reason: str, note: str, _sid: str = sid, _name: str = ctx["name"]) -> None:
            plan.skipped.append({"site_id": _sid, "name": _name, "reason": reason, "note": note})

        if now is None:
            skip("gone", "the site is no longer in unified_sites")
            continue
        if now["source_id"] != QR.CURATED or now["scope_status"] == "retired":
            skip("not-live", f"{now['source_id']} row, scope {now['scope_status']!r}")
            continue
        links = RP.stored_links(now["ext"])
        moved = [
            f"{what}: {was!r} -> {is_!r}"
            for what, was, is_ in (
                ("wikidata_qid", sorted(ctx["qids"]), sorted(links["wikidata_qid"])),
                ("enwiki_title", sorted(ctx["enwiki"]), sorted(links["enwiki_title"])),
                ("source_url", ctx["source_url"], now["source_url"]),
                ("name", ctx["name"], now["name"]),
            )
            if was != is_
        ]
        if moved:
            skip("changed-since-the-question", "; ".join(moved))
            continue
        if any(len(v) > 1 for v in links.values()):
            skip("links-not-one-each", f"stored links {links}: one row of a kind at most")
            continue
        if item is not None:
            others = [h for h in live.item_holders.get(item, []) if str(h["site_id"]) != sid]
            if others:
                named = ", ".join(f"{h['name']} ({h['site_id']})" for h in others)
                skip("item-carried-by-another-site", f"{item} is {named}'s")
                continue
            twins = [t for t in planned[item] if t != sid]
            if twins:
                skip("item-planned-for-another-site", f"{item} is also {', '.join(twins)}'s: D14")
                continue
        plan.links += [
            _change(ctx, rows[sid]["agreed"], kind, old, new)
            for kind, old, new in cells(ctx, goals[sid])
        ]
    return plan


def write_links(run: Path, wave: str, plan: RP.LinkPlan) -> Path | None:
    """The wave's link step and its skips; a step directory is never replaced (`l5.plan`)."""
    out = waves.wave_dir(lane_dir(run), wave)
    out.mkdir(parents=True, exist_ok=True)
    common.write_jsonl(out / SKIPPED_FILE, plan.skipped)
    if not plan.links:
        return None
    step = step_wave(wave)(LINK_STEP)
    L5P.write_step(step, plan.links)
    return step.out


# ------------------------------------------------------------------------------------ the read-back
def landed(
    rows: Mapping[str, Mapping[str, Any]],
    asked: Mapping[str, Mapping[str, Any]],
    live: RP.Live,
    skipped: Mapping[str, str],
) -> list[dict[str, Any]]:
    """Each site of a wave against production now: `landed`, `skipped` or `deviates` (with what)."""
    out = []
    for sid in sorted(rows):
        if sid in skipped:
            out.append({"site_id": sid, "state": "skipped", "detail": skipped[sid]})
            continue
        now = live.sites.get(sid)
        goal = target(asked[sid], rows[sid]["agreed"])
        problems = ["the site is gone"]
        if now is not None:
            links = RP.stored_links(now["ext"])
            problems = [
                f"{kind} is {links[kind]}, the plan wrote {goal[kind]!r}"
                for kind in RP.LINK_KINDS
                if links[kind] != ([] if goal[kind] is None else [goal[kind]])
            ]
            if now["source_url"] != goal[QR.URL_COLUMN]:
                problems.append(f"source_url is {now['source_url']!r}")
        out.append(
            {
                "site_id": sid,
                "state": "deviates" if problems else "landed",
                "detail": "; ".join(problems),
            }
        )
    return out


# ------------------------------------------------------------------------------------ the result
def result_rows(
    final: Sequence[Mapping[str, Any]],
    asked: Mapping[str, Mapping[str, Any]],
    written: Mapping[str, str],
) -> list[dict[str, Any]]:
    """One row per asked site: where it stands and whether its identity is `closed`: production holds
    what the two readers agree on, because it was written (`written`) or because nothing changes."""
    out = []
    for r in final:
        sid = r["site_id"]
        ctx, agreed = asked[sid], r["agreed"]
        settled = r["state"] in (ids.S_ITEM, ids.S_NONE)
        goal = target(ctx, agreed) if agreed else None
        out.append(
            {
                "site_id": sid,
                "name": ctx["name"],
                "state": r["state"],
                "reason": r["reason"],
                "target": goal,
                "why": [d["data"]["why"] for d in agreed],
                "quotes": [
                    {"url": q["url"], "quote": q["quote"]}
                    for d in agreed
                    for q in d["data"]["quotes"]
                ],
                "stamp": written.get(sid),
                "closed": settled and (sid in written or not cells(ctx, goal)),
            }
        )
    return out


def open_identities(
    rows: Sequence[Mapping[str, Any]], population: Mapping[str, Sequence[str]]
) -> list[str]:
    """The sites whose identity is open: asked and not closed, or in the population and not asked
    yet. The names lane's `--hold`."""
    closed = {r["site_id"] for r in rows if r["closed"]}
    return sorted(({r["site_id"] for r in rows} | set(population)) - closed)


def closing_rows(rows: Sequence[Mapping[str, Any]], evidence: str, at: str) -> list[dict[str, Any]]:
    """The closed sites as `goal_status.py close --from` reads them: `fixed` with the run stamp of
    the write, `confirmed` with a quote for a site whose links stay, `no-source` for one that two
    readers found nothing for. `evidence` is the result file, which holds the quotes."""
    out = []
    for r in rows:
        if not r["closed"]:
            continue
        row = {"site_id": r["site_id"], "aspect": "identity", "by": BY, "at": at}
        if r["stamp"] is not None:
            out.append({**row, "outcome": "fixed", "evidence": {"run_stamp": r["stamp"]}})
        elif r["state"] == ids.S_NONE:
            out.append({**row, "outcome": "no-source", "evidence": {"path": evidence}})
        else:
            # the goal status wants a quote of some length; a label alone may be shorter
            quote = max((q["quote"] for q in r["quotes"]), key=len)
            out.append(
                {**row, "outcome": "confirmed", "evidence": {"path": evidence, "quote": quote}}
            )
    return out
