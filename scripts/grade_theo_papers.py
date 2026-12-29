"""Objective quality gate for harvested Theo research papers.

Grades every `reports/<slug>.md` the drip-feeder produces (and, with --db, the
live completed rows on the VPS) against the bar the project actually cares
about: substantive length, real inline citations, a resolvable References
section, and the judge's own score/badge. Pure stdlib — no LLM, no deps.

Verdict per paper:
  TOP   — judge Platinum/score>=90 OR (>=15k chars, References present,
          >=20 inline citations, no structural defects)
  OK    — complete and cited but below the TOP bar
  FLAG  — empty / short (<4000) / no References / duplicate H1 / no citations /
          the research run did not complete

Usage:
  python scripts/grade_theo_papers.py
  python scripts/grade_theo_papers.py --reports "C:/.../reports" --db
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.lyra.theo_citations import validate_paper_artifact

DEFAULT_REPORTS = Path(r"C:\PythonProjects\FantasyAdventure\docs\entitaet\research\reports")
MIN_CHARS = 4000
TOP_CHARS = 15000
TOP_CITATIONS = 20

_H1 = re.compile(r"^# .+", re.MULTILINE)
_REFS = re.compile(r"^#+\s*References\s*$", re.MULTILINE | re.IGNORECASE)


def _grade_text(body: str, meta: dict) -> dict:
    chars = len(body)
    words = len(body.split())
    # Use the same rendered reference and inline-marker parser as publication.
    # The grade still applies its own length, citation and judge thresholds.
    audit = validate_paper_artifact(body)
    citations = audit["total_citations"]
    h1s = _H1.findall(body)
    has_refs = bool(_REFS.search(body))
    ref_entries = audit["total_references"]
    dup_title = len(h1s) >= 2 and h1s[0].strip() == h1s[1].strip()
    score = meta.get("quality_score")
    if isinstance(score, dict):  # DB stores the whole dict; .md sidecar stores int
        badge = score.get("badge")
        score = score.get("score")
    else:
        badge = meta.get("badge")
    if score is not None and (
        isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 100
    ):
        raise ValueError("Invalid quality score")
    if badge is not None and not isinstance(badge, str):
        raise ValueError("Invalid badge")
    # Sidecars written before the status was recorded have none.
    if "status" in meta and not isinstance(meta["status"], str):
        raise ValueError("Invalid research status")

    flags = []
    if "status" in meta and meta["status"] != "completed":
        flags.append(f"not-completed({meta['status']})")
    if chars < MIN_CHARS:
        flags.append(f"short({chars}c)")
    if not has_refs:
        flags.append("no-References")
    elif (
        audit["references_sections"] != 1
        or not ref_entries
        or audit["invalid_markers"]
        or audit["duplicate_ref_nums"]
        or audit["unparseable_ref_lines"]
    ):
        flags.append("unresolved-references")
    if citations == 0:
        flags.append("no-citations")
    if dup_title:
        flags.append("duplicate-H1")

    if flags:
        verdict = "FLAG"
    elif (
        (isinstance(score, (int, float)) and score >= 90)
        or badge == "Platinum"
        or (chars >= TOP_CHARS and has_refs and citations >= TOP_CITATIONS)
    ):
        verdict = "TOP"
    else:
        verdict = "OK"

    return {
        "verdict": verdict,
        "chars": chars,
        "words": words,
        "citations": citations,
        "ref_entries": ref_entries,
        "score": score,
        "badge": badge,
        "flags": ",".join(flags) or "-",
    }


def grade_reports(reports: Path) -> list[dict]:
    rows = []
    for md in sorted(reports.glob("*.md")):
        if md.name.startswith("_"):
            continue
        body = md.read_text(encoding="utf-8")
        sidecar = md.with_suffix(".json")
        try:
            meta = json.loads(sidecar.read_text(encoding="utf-8"))
        except FileNotFoundError:
            meta = {}
        except ValueError as exc:
            raise ValueError(f"{sidecar}: invalid JSON") from exc
        if not isinstance(meta, dict) or ("slug" in meta and meta["slug"] != md.stem):
            raise ValueError(f"{sidecar}: expected metadata for {md.stem}")
        try:
            grade = _grade_text(body, meta)
        except ValueError as exc:
            raise ValueError(f"{sidecar}: {exc}") from exc
        rows.append({"source": "file", "name": md.stem, **grade})
    return rows


def grade_db() -> list[dict]:
    """Grade live completed rows on the VPS via ssh+psql (read-only)."""
    # json_agg → one JSON blob so multi-line report bodies don't break parsing.
    sql = (
        "SELECT COALESCE(json_agg(json_build_object("
        "'q', left(question,40), "
        "'report', result_json::jsonb->>'report', "
        "'qs', result_json::jsonb->'quality_score')), '[]') "
        "FROM research_requests WHERE status='completed';"
    )
    cmd = [
        "ssh",
        "ancientnerds",
        f'docker exec ancient_nerds_db psql -U ancient_map -d ancient_map -t -A -c "{sql}"',
    ]
    proc = subprocess.run(cmd, check=True, capture_output=True, encoding="utf-8", timeout=120)
    records = json.loads(proc.stdout)
    if not isinstance(records, list):
        raise ValueError("Expected a JSON array from the research query")
    rows = []
    for rec in records:
        meta = {"quality_score": rec.get("qs")}
        rows.append(
            {
                "source": "db",
                "name": rec.get("q") or "?",
                **_grade_text(rec.get("report") or "", meta),
            }
        )
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reports", default=str(DEFAULT_REPORTS))
    ap.add_argument("--db", action="store_true", help="also grade live VPS rows")
    args = ap.parse_args()

    rows = grade_reports(Path(args.reports))
    if args.db:
        rows += grade_db()

    if not rows:
        print("No papers found.")
        return

    hdr = f"{'verdict':7} {'name':32} {'chars':>7} {'cites':>5} {'score':>5} {'badge':>9}  flags"
    print(hdr)
    print("-" * len(hdr))
    for r in sorted(rows, key=lambda x: ("TOP", "OK", "FLAG").index(x["verdict"])):
        print(
            f"{r['verdict']:7} {r['name'][:32]:32} {r['chars']:7} {r['citations']:5} "
            f"{str(r['score'] if r['score'] is not None else '-'):>5} "
            f"{str(r['badge'] or '-'):>9}  {r['flags']}"
        )
    n = len(rows)
    top = sum(1 for r in rows if r["verdict"] == "TOP")
    flag = sum(1 for r in rows if r["verdict"] == "FLAG")
    print(f"\n{n} papers - {top} TOP, {n - top - flag} OK, {flag} FLAG")


if __name__ == "__main__":
    main()
