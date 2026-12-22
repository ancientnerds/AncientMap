"""The write of the ids lane: the links two independent answers agree on, wave by wave.

A wave (at most 100 sites, `waves.py`) is one link step of L5's kind: `site_external_ids` rows by their
full key and `unified_sites.source_url`, rendered by `qid_repair.render_split(removals=True)` and run
through `l5/links.py` (check, rehearse, probe-guards, apply, verify, rehearse-rollback). An answer
inserts a missing row, replaces a wrong one, and removes one nothing replaces. The step's guards
refuse an insert where a row stands and an item another curated site carries.

**source_url** changes only when it is an English Wikipedia article other than the one the answer
gives. It then becomes that article, or the page both agreeing readers named as being about exactly
this site, or empty: a page only one of them named is listed (`RESULT.jsonl`, `sources_named`), not
written. Left alone it would undo the write: the daily `refresh_site_external_ids` derives both ids
from it for a site without a row.

**The wave's plan is written once.** `plan-links` refuses a wave that has one, and `verify` reads what
was planned from it, so a driver that starts over after a restart cannot lose what a write did.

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
from opus_audit import quotes as Q  # noqa: E402

from identity import common, ids, waves  # noqa: E402
from identity import retarget_plan as RP  # noqa: E402
from identity.findings import Finding, later, moment  # noqa: E402
from identity.retarget import article_url  # noqa: E402
from pipeline.lyra.prospector.wiki import enwiki_title_from_url  # noqa: E402

RESEARCH = "ids 2026-12-21 (two independent readers give the same answer, quotes machine-checked)"
LINK_STEP = 1
STEP_DIR = "ids"
SKIPPED_FILE = "LINKS_SKIPPED.jsonl"
RESULT_FILE = "RESULT.jsonl"
DUPLICATES_FILE = "DUPLICATES.jsonl"
UNPLACED_FILE = "UNPLACED.jsonl"
#: The unplaced items the orchestrator placed by hand (`ids.place`); absent until there is one.
PLACED_FILE = "PLACED.jsonl"
OPEN_FILE = "OPEN_IDENTITY.txt"
CLOSING_FILE = "CLOSING.jsonl"
BY = "identity/ids"
#: The part of an identity finding -> the values whose change fixes it (`goal_status.py`).
PART_KINDS = {"article": ("enwiki_title", QR.URL_COLUMN), "item": ("wikidata_qid",)}
#: The skips whose cause is another record: over once no other record carries the item.
CARRIED, TWICE = "item-carried-by-another-site", "item-planned-for-another-site"
#: The skip of a site another lane wrote after its answers: it is asked again (`ask_again`).
MOVED = "changed-since-the-question"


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
    answer = agreed[0]["data"]
    title = answer["enwiki_title"]
    url = ctx["source_url"]
    stored = enwiki_title_from_url(url)
    if stored is not None and stored != title:
        url = article_url(title) if title is not None else shared_source(agreed)
    return {"wikidata_qid": answer["qid"], "enwiki_title": title, QR.URL_COLUMN: url}


def sources_named(agreed: Sequence[Mapping[str, Any]]) -> list[str]:
    """The pages about the site the agreeing readers named, each once."""
    named = (d["data"]["source_url"] for d in agreed)
    return sorted({Q.canonical_url(url)[0] for url in named if url is not None})


def shared_source(agreed: Sequence[Mapping[str, Any]]) -> str | None:
    """The one page both agreeing readers named, or `None`."""
    named = sources_named(agreed)
    both = all(d["data"]["source_url"] is not None for d in agreed)
    return named[0] if both and len(named) == 1 else None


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
        if r["state"] in ids.SETTLED
        and cells(asked[r["site_id"]], target(asked[r["site_id"]], r["agreed"]))
    }


# ------------------------------------------------------------------------------------ the plan
def _support(row: Mapping[str, Any], kind: str, new: str | None) -> str:
    """Who stands behind one planned value, in the journal's words."""
    who = "two independent readers"
    if row["review"] is not None:
        who = "the site review and an independent reader"
    if row["dissent"] is not None:
        who = "two of three independent readers"
    named = sources_named(row["agreed"])
    if new is None and kind == QR.URL_COLUMN:
        page = f"; the page about the site was not agreed on ({', '.join(named)})" if named else ""
        return f"{who} give up the stored article{page}"
    if new is None:
        return f"{who} find the stored link to be about something else"
    if kind == QR.URL_COLUMN and new in named:
        return f"{who} give up the stored article and name this page"
    return f"{who} name it" if kind != QR.URL_COLUMN else f"the article {who} name"


def _read(d: Mapping[str, Any]) -> str:
    data = d["data"]
    return (
        f"{d['answered_by']} ({d['round']}): {data['verdict']} {data['qid'] or ''} - {data['why']}"
    )


def _evidence(row: Mapping[str, Any], kind: str, new: str | None) -> tuple[str, ...]:
    lines = [f"{kind} -> {new or '(removed)'}: {_support(row, kind, new)}"]
    for d in row["agreed"]:
        data = d["data"]
        lines.append(_read(d))
        if data["stored_about"] is not None:
            lines.append(f"the stored links: {data['stored_about']}")
        lines += [f'{q["url"]}: "{q["quote"]}"' for q in data["quotes"]]
        if data["facts"] is not None:
            lines.append(f"machine check: {data['facts']['note']}")
    if row["review"] is not None:
        said = row["review"]
        quoted = "" if said.quote is None else f' - "{said.quote}"'
        lines.append(f"site review {said.at}: {said.part} {said.status}: {said.detail}{quoted}")
    if row["placed"] is not None:
        said = row["placed"]
        lines.append(f"placed by hand, {said['by']} {said['at']}: {said['why']}")
    if row["dissent"] is not None:
        lines.append(f"the third reader answered otherwise: {_read(row['dissent'])}")
    return tuple(lines)


def _change(
    ctx: Mapping[str, Any], row: Mapping[str, Any], kind: str, old: Any, new: Any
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
        evidence=_evidence(row, kind, new),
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
    step's guard counts them) or another site of the wave is given, is skipped with its reason, and
    so is one that was asked again after the wave was chosen and is not settled now."""
    plan = RP.LinkPlan()
    goals = {
        sid: target(asked[sid], r["agreed"]) for sid, r in rows.items() if r["state"] in ids.SETTLED
    }
    planned: dict[str, list[str]] = {}
    for sid, goal in goals.items():
        if goal["wikidata_qid"] is not None:
            planned.setdefault(goal["wikidata_qid"], []).append(sid)
    for sid in sorted(rows):
        ctx, now = asked[sid], live.sites.get(sid)

        def skip(reason: str, note: str, _sid: str = sid, _name: str = ctx["name"]) -> None:
            plan.skipped.append({"site_id": _sid, "name": _name, "reason": reason, "note": note})

        if sid not in goals:
            skip("not-settled", f"{rows[sid]['state']}: {rows[sid]['reason']}")
            continue
        item = goals[sid]["wikidata_qid"]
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
            skip(MOVED, "; ".join(moved))
            continue
        if any(len(v) > 1 for v in links.values()):
            skip("links-not-one-each", f"stored links {links}: one row of a kind at most")
            continue
        if item is not None:
            others = [h for h in live.item_holders.get(item, []) if str(h["site_id"]) != sid]
            if others:
                named = ", ".join(f"{h['name']} ({h['site_id']})" for h in others)
                skip(CARRIED, f"{item} is {named}'s")
                continue
            twins = [t for t in planned[item] if t != sid]
            if twins:
                skip(TWICE, f"{item} is also {', '.join(twins)}'s: D14")
                continue
        plan.links += [
            _change(ctx, rows[sid], kind, old, new) for kind, old, new in cells(ctx, goals[sid])
        ]
    return plan


def planned_rows(wave: str) -> list[QR.Change]:
    """The rows of the wave's link step; none while it has no plan (every site was skipped)."""
    step = step_wave(wave)(LINK_STEP)
    return L5P.load_step(step) if (step.out / "PLAN.jsonl").exists() else []


def require_unplanned(wave: str) -> None:
    """Refuse a second plan of a wave: after the apply it would read its own write as a site that
    moved, and the skips and the read-back of the write would be gone."""
    out = step_wave(wave)(LINK_STEP).out
    if (out / "PLAN.jsonl").exists():
        raise waves.WaveError(
            f"{out} holds the plan of wave {wave}: a wave is planned once - go on with its `step` "
            "commands (`step verify` says whether it has landed)"
        )


def write_links(run: Path, wave: str, plan: RP.LinkPlan, read_at: str) -> Path | None:
    """The wave's skips and its link step, once. The skips are written before the step, whose
    `PLAN.jsonl` is what refuses a second plan: a run that dies between the two is planned again.
    `read_at`: when production was read, which every skip carries (`ask_again`)."""
    require_unplanned(wave)
    out = waves.wave_dir(lane_dir(run), wave)
    out.mkdir(parents=True, exist_ok=True)
    common.write_jsonl(out / SKIPPED_FILE, [{**s, "read_at": read_at} for s in plan.skipped])
    if not plan.links:
        return None
    step = step_wave(wave)(LINK_STEP)
    L5P.write_step(step, plan.links)
    return step.out


def released(
    record_skips: Sequence[Mapping[str, Any]],
    goals: Mapping[str, Mapping[str, str | None]],
    item_holders: Mapping[str, Sequence[Mapping[str, Any]]],
) -> set[tuple[str, str]]:
    """The `(site, wave)` pairs a wave gives back: skipped for another record's item, and that record
    has left the item since. `goals` are the sites open for a wave now, so none the export still shows
    as a duplicate; `item_holders` is the live read, which sees the hidden records too."""
    return {
        (s["site_id"], s["wave"])
        for s in blocked(record_skips, goals)
        if all(
            str(h["site_id"]) == s["site_id"]
            for h in item_holders.get(str(goals[s["site_id"]]["wikidata_qid"]), [])
        )
    }


def blocked(
    record_skips: Sequence[Mapping[str, Any]], goals: Mapping[str, Any]
) -> list[Mapping[str, Any]]:
    """The skips for another record's item among the sites open for a wave now."""
    return [s for s in record_skips if s["reason"] in (CARRIED, TWICE) and s["site_id"] in goals]


# ------------------------------------------------------------------------------------ the read-back
def landed(rows: Sequence[QR.Change], live: RP.Live) -> list[dict[str, Any]]:
    """Each planned site of a wave against production now: `landed` or `deviates` (with what)."""
    by_site: dict[str, list[QR.Change]] = {}
    for row in rows:
        by_site.setdefault(row.site_id, []).append(row)
    out = []
    for sid in sorted(by_site):
        now = live.sites.get(sid)
        problems = ["the site is gone"]
        if now is not None:
            links = RP.stored_links(now["ext"])
            holds = {**links, QR.URL_COLUMN: [now["source_url"]] if now["source_url"] else []}
            problems = [
                f"{c.kind} is {holds[c.kind]}, the plan wrote {c.new_value!r}"
                for c in by_site[sid]
                if holds[c.kind] != ([] if c.new_value is None else [c.new_value])
            ]
        out.append(
            {
                "site_id": sid,
                "state": "deviates" if problems else "landed",
                "detail": "; ".join(problems),
            }
        )
    return out


# ------------------------------------------------------------------------------------ the result
def closing_row(
    row: Mapping[str, Any],
    kinds: Sequence[str],
    stamp: Mapping[str, str] | None,
    finding: Finding,
    evidence: str,
) -> dict[str, Any] | None:
    """How a site that stands as agreed closes the review's finding, as `goal_status.py close --from`
    reads it, or `None` when the finding is newer than all of it. `fixed`: the write changed the part
    the finding names (`kinds`: what it wrote). `confirmed`, with a quote: the part stands. `no-source`:
    two readers found nothing for the site. `evidence` is the result file, which holds the quotes."""
    out = {"site_id": row["site_id"], "aspect": "identity", "by": BY}
    if stamp is not None and set(kinds) & set(PART_KINDS[str(finding.part)]):
        if not later(stamp["at"], finding.at):
            return None
        proof = {"run_stamp": stamp["stamp"]}
        return {**out, "outcome": "fixed", "evidence": proof, "at": stamp["at"]}
    if not later(row["answered_at"], finding.at):
        return None
    if row["state"] == ids.S_NONE:
        proof = {"path": evidence}
        return {**out, "outcome": "no-source", "evidence": proof, "at": row["answered_at"]}
    # the goal status wants a quote of some length; a label alone may be shorter
    quote = max((q["quote"] for d in row["agreed"] for q in d["data"]["quotes"]), key=len)
    proof = {"path": evidence, "quote": quote}
    return {**out, "outcome": "confirmed", "evidence": proof, "at": row["answered_at"]}


def result_rows(
    final: Sequence[Mapping[str, Any]],
    asked: Mapping[str, Mapping[str, Any]],
    written: Mapping[str, Mapping[str, str]],
    found: Mapping[str, Finding],
    evidence: str,
) -> list[dict[str, Any]]:
    """One row per asked site: where it stands and whether its identity is `closed`: production holds
    what the two readers agree on, because it was written after their answers (`written`) or because
    nothing changes, and no finding of the review (`found`) is newer than that. `closing` is the row
    for the goal status, only for a site with a finding."""
    out = []
    for r in final:
        sid = r["site_id"]
        ctx, agreed = asked[sid], r["agreed"]
        goal = target(ctx, agreed) if agreed else None
        changes = [kind for kind, _, _ in cells(ctx, goal)] if goal else []
        stamp = written.get(sid)
        if stamp is not None and not (r["answered_at"] and later(stamp["at"], r["answered_at"])):
            stamp = None  # a write of answers given before the site was asked again
        stands = r["state"] in ids.SETTLED and (stamp is not None or not changes)
        finding, closing = found.get(sid), None
        if stands and finding is not None:
            closing = closing_row(r, changes, stamp, finding, evidence)
        out.append(
            {
                "site_id": sid,
                "name": ctx["name"],
                "state": r["state"],
                "reason": r["reason"],
                "answered_at": r["answered_at"],
                "target": goal,
                "why": [d["data"]["why"] for d in agreed],
                "facts": [d["data"]["facts"]["note"] for d in agreed if d["data"]["facts"]],
                "sources_named": sources_named(agreed),
                "quotes": [
                    {"url": q["url"], "quote": q["quote"]}
                    for d in agreed
                    for q in d["data"]["quotes"]
                ],
                "stamp": None if stamp is None else stamp["stamp"],
                "to_write": r["state"] in ids.SETTLED and bool(changes) and stamp is None,
                "closed": stands and (finding is None or closing is not None),
                "closing": closing,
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


def unplaced_rows(
    rows: Sequence[Mapping[str, Any]], asked: Mapping[str, Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """The sites whose item is known and cannot be placed at the point: nothing is written."""
    return [
        {
            "site_id": r["site_id"],
            "name": r["name"],
            "item": r["target"]["wikidata_qid"],
            "enwiki_title": r["target"]["enwiki_title"],
            "record_carries_it": not cells(asked[r["site_id"]], r["target"]),
            "why": r["why"],
            "facts": r["facts"],
            "quotes": r["quotes"],
            "ask": "over 1 km: is the record's point right? no coordinates: the owner or the "
            "orchestrator decides on the quotes",
        }
        for r in rows
        if r["state"] == ids.S_UNPLACED
    ]


# ------------------------------------------------------------------------------------ asked again
#: The states no wave writes: the site goes on when its record or the other one is changed.
STUCK = (ids.S_UNPLACED, ids.S_DISPUTED, ids.S_DUPLICATE)


def ask_again(
    rows: Sequence[Mapping[str, Any]],
    asked: Mapping[str, Mapping[str, Any]],
    found: Mapping[str, Finding],
    skips: Sequence[Mapping[str, Any]],
    shown: Mapping[str, Mapping[str, Any]],
) -> dict[str, tuple[str, str]]:
    """`site -> (why, since when)`: the decided sites a moved round of the first stage asks, on an
    export read after "since when". Three things make one: the review flagged it after its last
    answer, and no write that is still to come will close that (`to_write`; one a wave skipped,
    `skips`, will not come); a wave found it changed since it was asked, by another lane, so its answer
    judged another record and no wave takes it again, even when production holds the answer by now; or
    nothing writes it (`STUCK`) and its name, links or point are others now (`shown`), not by a write of
    this lane (`stamp`)."""
    out: dict[str, tuple[str, str]] = {}
    for r in rows:
        sid, answered = r["site_id"], r["answered_at"]
        finding, now = found.get(sid), shown.get(sid)
        if now is None or answered is None:
            continue
        since: list[tuple[str, str]] = []
        stopped = [s for s in skips if s["site_id"] == sid and later(s["read_at"], answered)]
        if finding is not None and not r["closed"] and later(finding.at, answered):
            if not r["to_write"] or stopped:
                since.append((f"review {finding.at}", finding.at))
        since += [
            (f"wave {s['wave']}: {s['note']}", s["read_at"])
            for s in stopped
            if s["reason"] == MOVED
        ]
        if not since and r["state"] in STUCK and r["stamp"] is None:
            was = ids.links_of(asked[sid])
            changed = [f"{k}: {was[k]} -> {now[k]}" for k in was if was[k] != now[k]]
            if changed:
                since.append(("; ".join(changed), asked[sid]["exported_at"]))
        if since:
            out[sid] = max(since, key=lambda s: moment(s[1]))
    return out
