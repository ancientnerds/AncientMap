"""Ask records of lane D13 again whose place both readers agreed on, and whose proposal fell over a detail.

    $PY drivers/d13/ask_again.py --stage retarget-web     --handoff H --leads LEADS_AGAIN.json
    $PY drivers/d13/ask_again.py --stage retarget-recheck --handoff H2 --leads LEADS_AGAIN.json

`run.py --lane retarget` asks no decided site again. Here the reason is a better answer in sight: the re-check agreed on the
site and its item, and refused the name, the source_url or the point. The web question carries that as its `lead` (a lead,
never evidence); the answer goes the lane's own way: every quote on its live page, a new adversarial re-check, the wave.
`LEADS_AGAIN.json`: {"<first 8 of the id>": "what the readers agreed on, and which detail is missing"}.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
from identity import common as IC  # noqa: E402
from identity import export as IX  # noqa: E402
from identity import retarget as RT  # noqa: E402
from identity import rounds as R  # noqa: E402

RUN = Path("output/remediation/final-2026-10-08/identity")
WHY = "a better answer is in sight"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", required=True, choices=(RT.WEB, RT.RECHECK))
    parser.add_argument("--handoff", type=Path, required=True)
    parser.add_argument("--leads", type=Path, required=True)
    args = parser.parse_args()
    exported = IX.load_export(RUN / IC.EXPORT_FILE)
    said = json.loads(args.leads.read_text(encoding="utf-8"))
    ids = {short: next(r["id"] for r in exported.shown if r["id"].startswith(short)) for short in said}
    leads = {ids[s]: {"status": "wrong", "part": "item", "detail": text, "quote": None} for s, text in said.items()}
    web_spec = RT.web_spec(RT.holders_of(exported))
    web_dir = R.stage_dir(RUN, web_spec)
    if args.stage == RT.WEB:
        spec, now = web_spec, IC.rows_by_id(exported.shown)
        funnel = {r["id"] for r in IC.read_jsonl(RUN / "IDENTITY_FUNNEL.jsonl")}
        inside = {s: lead for s, lead in leads.items() if s in funnel}
        questions = RT.web_questions(RUN, sites=sorted(inside), leads=inside)
        for sid, context in R.load_contexts(web_dir).items():
            if sid in leads and sid not in funnel:  # listed by hand in its first round: the same question, while the record is the same
                if any(context[k] != now[sid][k] for k in ("name", "lat", "lon", "source_url", "site_type", "period_start")):
                    raise SystemExit(f"{sid}: the record changed since its first question")
                questions.append(R.Question(sid, {**context, "lead": leads[sid]}))
    else:
        spec = RT.recheck_spec()
        newest = R.load_rounds(web_dir)[-1]
        contexts = {r["site_id"]: r["context"] for r in IC.read_jsonl(web_dir / R.CONTEXTS_DIR / f"{newest.name}.jsonl")}
        questions = RT.recheck_questions([R.Question(s, c) for s, c in contexts.items() if s in leads], R.decisions_by_site(web_dir))
        again = {d["site_id"] for d in R.load_decisions(R.stage_dir(RUN, spec)) if d["status"] == R.DECIDED}
        if fresh := [q.site_id for q in questions if q.site_id not in again]:
            raise SystemExit(f"never re-checked before, they belong into a follow-on round: {fresh}")
    record = R.export_round(R.stage_dir(RUN, spec), spec, args.handoff.resolve(), questions, moved={q.site_id: WHY for q in questions})
    print(json.dumps({"round": record.name, "sites": len(record.sites), "batches": list(record.batches)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
