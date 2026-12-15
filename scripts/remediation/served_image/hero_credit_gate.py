# SPDX-License-Identifier: AGPL-3.0-only
"""Recheck the D49 credit cases from the December release list.

Run from the main checkout with the original verdict files and VPS read access.
    python scripts/remediation/served_image/hero_credit_gate.py
Writes only HERO_CREDIT_GATE.json locally. Exit 1 means at least one hold.
No research, image downloads, review decisions, write plans or production changes.
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "remediation"))

from served_image import hero_moves as moves  # noqa: E402

BASE = ROOT / "output" / "remediation"
OWNER = BASE / "final-2026-10-08" / "OWNER_LIST_FINAL.jsonl"
VERDICTS = BASE / "served_image" / "served-image-2026-09-30"
REVIEW = BASE / "served_image" / "hero-moves-2026-11-06"
TOPIC = "hero-credit-missing"
Row = dict[str, Any]


def query(entries: list[Row]) -> str:
    """Canonical UUIDs are the only variable input to this one read-only snapshot."""
    ids = ", ".join(f"'{UUID(e['site_id'])}'" for e in entries)
    return f"""\\set QUIET on
BEGIN READ ONLY;
SET LOCAL statement_timeout = '15s';
SELECT row_to_json(t) FROM (
    SELECT u.id::text AS site_id, u.name, u.country, u.thumbnail_url,
           w.id, w.filename, w.title, w.commons_page_url, w.original_url,
           w.is_hero, w.is_lead, w.is_excluded, w.sort_order, w.width, w.height,
           w.license, w.license_url, w.author, w.file_size_bytes
    FROM wiki_images w JOIN unified_sites u ON u.id = w.site_id
    WHERE u.source_id = 'ancient_nerds' AND u.scope_status IS DISTINCT FROM 'retired'
      AND u.id IN ({ids})
    ORDER BY w.site_id, w.id
) t;
ROLLBACK;
"""


def assess(
    entries: list[Row],
    rows: list[Row],
    checks: dict[int, moves.Check],
    vetoes: dict[str, dict[int, str]],
) -> Row:
    ids = {e["site_id"] for e in entries}
    if not ids or len(ids) != len(entries):
        raise ValueError("Expected distinct sites on a nonempty owner list")
    galleries: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        if row["site_id"] not in ids:
            raise ValueError("Image outside the listed sites")
        galleries[row["site_id"]].append(row)

    sites: list[Row] = []
    for entry in entries:
        sid = entry["site_id"]
        gallery = galleries[sid]
        live = moves.ST.live_rows(gallery)
        heroes = [row for row in live if row["is_hero"]]
        result: Row = {
            "site_id": sid,
            "name": entry["name"],
            "country": entry["country"],
            "listed": entry["reason"],
            "decision": "recheck",
            "live_images": len(live),
            "size_credit_matches": [],
            "candidate": None,
        }
        sites.append(result)
        if len(heroes) != 1:
            result["reason"] = f"Expected one live hero, found {len(heroes)}"
            continue
        hero = heroes[0]
        missing = moves.missing_credit(hero)
        result.update(
            image_id=hero["id"],
            filename=hero["filename"],
            file=moves.ST.file_of_row(hero),
            license=hero["license"],
            missing=missing,
        )
        identity = f"hero {hero['filename']} ({hero['license'] or 'no licence'}) lacks "
        if not entry["reason"].startswith(identity) or hero["name"] != entry["name"]:
            result["reason"] = "Live site, hero filename or licence differs from the list"
            continue
        if not missing:
            result["decision"] = "credit_restored"
            continue
        if missing != ["author"]:
            result["reason"] = "Required credit fields changed since the owner list"
            continue
        site = {"id": sid, "name": entry["name"], "thumbnail_url": hero["thumbnail_url"]}
        # Apply the lane's file identity, chosen-picture and veto rules unchanged.
        decision = moves.decide(site, gallery, checks, {}, vetoes.get(sid))
        if not decision or moves.NO_AUTHOR not in decision.problems:
            raise ValueError(f"{sid} no longer matches the D49 planner")
        bounds = moves.bounds_of(hero, decision.problems)
        matches = [
            row["id"]
            for row in live
            if row["id"] != hero["id"] and moves.size_and_credit(row, **bounds) is None
        ]
        result["size_credit_matches"] = matches
        if decision.deferred:
            result["decision"] = "other_site"
            result["reason"] = "Prior other_site verdict requires separate review"
        elif decision.new:
            result["decision"] = "review_required"
            result["candidate"] = decision.new["id"]
            result["reason"] = decision.choice
        else:
            result["decision"] = "no_verified_pick" if matches else "no_alternative"
            result["reason"] = decision.owner_reason

    counts = Counter(site["decision"] for site in sites)
    return {
        "gate": "clear" if counts["credit_restored"] == len(sites) else "hold",
        "source": "ancient_nerds",
        "topic": TOPIC,
        "site_count": len(sites),
        "image_rows": len(rows),
        "sites_with_size_credit_matches": sum(bool(s["size_credit_matches"]) for s in sites),
        "decisions": dict(sorted(counts.items())),
        "policy": [
            "D18 determines the required credit fields. Missing credits stay barred from Shorts under D28.",
            "Size and credit matches are gallery row IDs only. D49 requires a verified pick and review before any swap.",
            "Keep the current heroes and galleries live under D82. D158 excludes new image research.",
        ],
        "sites": sites,
    }


def main() -> int:
    with OWNER.open(encoding="utf-8") as source:
        entries = [
            e for line in source if line.strip() and (e := json.loads(line))["topic"] == TOPIC
        ]
    if len(entries) != 43 or any(
        e["source"] != "production" or e["state"] != "open" for e in entries
    ):
        raise ValueError("The December cohort changed. Reconcile the owner list before rerunning.")
    checks = moves.served_checks([VERDICTS])
    vetoes = moves.load_vetoes(REVIEW / moves.VETOED, moves.load_read(REVIEW))
    rows = moves.CW.pv.read_rows(query(entries))
    report = assess(entries, rows, checks, vetoes)
    report["read_at"] = datetime.now(UTC).isoformat()
    report["input_sha256"] = {
        path.relative_to(ROOT).as_posix(): moves.ST.file_sha256(path)
        for path in (
            OWNER,
            VERDICTS / "CHECK.jsonl",
            VERDICTS / "REPLACE.jsonl",
            REVIEW / moves.VETOED,
        )
    }
    target = OWNER.with_name("HERO_CREDIT_GATE.json")
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(target.name, report["gate"], report["decisions"])
    return int(report["gate"] == "hold")


if __name__ == "__main__":
    raise SystemExit(main())
