"""Count what the reviewer pass produced, and list what it cleared on a writable field.

Written before the pass finished, so it reads half-written batches too: a `review.json` that does not
parse is counted and reported, never skipped in silence. The listing at the end shows candidates for
the writer's remaining checks - one line per cleared finding on a writable field, with the stored value,
the proposal and the reviewer's own reason, so a human can read the first chunk rather than trust it.
"""

from __future__ import annotations

import argparse
import collections
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import lanes  # noqa: E402 - the lane's paths

sys.path.insert(0, str(lanes.REPO / "scripts" / "remediation"))

from phase3 import discover_stage as DS  # noqa: E402  (the path has to exist first)
from phase3 import fetch_stage as F  # noqa: E402
from phase3 import ledger as L  # noqa: E402
from phase3 import review_stage as RS  # noqa: E402
from phase3 import write_stage as W  # noqa: E402


def _read_report(path: pathlib.Path) -> tuple[int, int, list[RS.ReviewVerdict]]:
    """Validate the entire batch before counting any of its calls or verdicts."""
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or not isinstance(report.get("verdicts"), list):
        raise ValueError("missing verdicts list")
    calls = report.get("calls")
    if not L.is_count(calls):
        raise ValueError("missing or invalid calls")
    cost_micro = round(L.checked_usd(report.get("cost_usd")) * 1_000_000)
    return calls, cost_micro, [W.rebuilt_verdict(v) for v in report["verdicts"]]


def _stored(path: pathlib.Path, site_id: str, field: str) -> str:
    batch = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(batch, dict) or not isinstance(batch.get("sites"), list):
        raise ValueError("missing sites list")
    for site in batch["sites"]:
        if not isinstance(site, dict):
            raise ValueError("malformed site")
        if site.get("site_id") == site_id:
            finding = DS.field_finding(site, field)
            if "current_value" not in finding:
                raise ValueError(f"{site_id}/{field} has no current_value")
            return str(finding["current_value"])
    raise ValueError(f"no site {site_id}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="review-totals")
    parser.add_argument("--lane", default=lanes.MASS, help="which run's paths (lanes.py)")
    run = lanes.lane(parser.parse_args(argv).lane).run_dir
    totals: collections.Counter[str] = collections.Counter()
    per_field: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    cleared: list[tuple[str, str, str, str, str]] = []
    unreadable: list[str] = []
    reports = sorted(run.glob(f"*/{W.REVIEW_FILE}"))

    for report_path in reports:
        root = report_path.parent
        try:
            calls, cost_micro, verdicts = _read_report(report_path)
        except (OSError, ValueError, OverflowError) as exc:
            unreadable.append(f"{root.name}/{report_path.name}: {exc}")
            continue
        totals["batches"] += 1
        totals["calls"] += calls
        totals["cost_usd_micro"] += cost_micro
        answers = F.EvidenceStore(root / W.ANSWERS_DIR)
        for verdict in verdicts:
            field, site_id = verdict.field, verdict.site_id
            counts = per_field[field]
            counts["gestellt" if verdict.asked else "nicht gestellt"] += 1
            # A problem is independent of the answer, as in ReviewReport.to_dict.
            if verdict.problems:
                counts["mit Problemen"] += 1
                totals["with_problems"] += 1
            if not verdict.asked:
                continue
            if verdict.refuted is True:
                counts["widerlegt"] += 1
                totals["widerlegt"] += 1
            elif verdict.refuted is None:
                counts["nicht entschieden"] += 1
                totals["unresolved"] += 1
            if not verdict.applies:
                continue
            counts["freigegeben"] += 1
            totals["freigegeben"] += 1
            if field not in W.WRITABLE_COLUMNS:
                continue
            answer = answers.path_for(site_id, field)
            proposed = "(keine Antwortdatei)"
            if answer.exists():
                try:
                    parsed = DS.parse_answer(answer.read_text(encoding="utf-8"))
                    proposed = parsed.proposed or "(kein Vorschlag)"
                except (OSError, ValueError) as exc:
                    unreadable.append(f"{root.name}/{answer.name}: {exc}")
                    proposed = "(Antwort unlesbar)"
            try:
                stored = _stored(root / W.INPUT_FILE, site_id, field)
            except (OSError, ValueError) as exc:
                unreadable.append(f"{root.name}/{W.INPUT_FILE}: {exc}")
                stored = "?"
            cleared.append((site_id, field, stored, proposed, verdict.reason))

    print(f"Pruefberichte gelesen: {totals['batches']} von {len(reports)} (unlesbar: {unreadable})")
    print(
        f"Pruef-Aufrufe: {totals['calls']} | Prueferkosten: {totals['cost_usd_micro'] / 1e6:.4f} USD"
    )
    print(f"freigegeben: {totals['freigegeben']} | widerlegt: {totals['widerlegt']}")
    print(f"nicht entschieden: {totals['unresolved']} | mit Problemen: {totals['with_problems']}")
    print("\nje Feld:")
    for field in sorted(per_field):
        print(f"  {field:18} {dict(per_field[field].most_common())}")
    print(
        f"\nfreigegeben auf schreibbaren Feldern: {len(cleared)} (von {len(W.WRITABLE_COLUMNS)} Feldern)"
    )
    for site_id, field, stored, proposed, reason in cleared:
        print(
            f"\n--- {site_id} / {field}\n  alt: {stored[:160]}\n  neu: {proposed[:160]}\n  {reason[:400]}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
