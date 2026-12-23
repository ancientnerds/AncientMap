"""Ask a list of names a second time in lane D23 (`name-clean-web`, `name-clean-recheck`), whatever their state is.

    $PY drivers/ids/ask_names_again.py --stage name-clean-web|name-clean-recheck --handoff H SITE...

`run.py export-moved` asks a decided name again only when the review flagged it after the answer. Here the reason is a better
answer in sight: the re-check rejected the proposal and named the right form, or a page the first round could not open is
readable now. The question carries no word of the earlier answer; the answer goes the lane's own way (import, re-check, wave).
A site no round has asked yet goes into a follow-on round instead (`--new`); its triage row is marked for the model first.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
from identity import names_judge as NJ  # noqa: E402
from identity import rounds as R  # noqa: E402

RUN = Path("output/remediation/final-2026-10-08/identity")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", required=True, choices=(NJ.CLEAN_WEB, NJ.CLEAN_RECHECK))
    parser.add_argument("--handoff", type=Path, required=True)
    parser.add_argument("--new", action="store_true")
    parser.add_argument("sites", nargs="+")
    args = parser.parse_args()
    triage = RUN / NJ.TRIAGE_FILE
    rows = [json.loads(x) for x in triage.read_text(encoding="utf-8").splitlines() if x.strip()]
    ids = {s: next(r["id"] for r in rows if r["id"].startswith(s)) for s in args.sites}
    if args.new:
        for r in rows:
            if r["id"] in ids.values():
                r["needs_model"] = True
        triage.write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows), encoding="utf-8", newline="\n")
    asked = {q.site_id: q for q in NJ.clean_questions(RUN)}
    if args.stage == NJ.CLEAN_WEB:
        spec, questions = NJ.clean_spec(), [asked[i] for i in ids.values()]
    else:
        spec, web = NJ.recheck_spec(), R.decisions_by_site(R.stage_dir(RUN, NJ.clean_spec()))
        questions = NJ.recheck_questions([asked[i] for i in ids.values()], web, [])
    out = R.stage_dir(RUN, spec)
    moved = None if args.new else {q.site_id: "a better answer is in sight" for q in questions}
    record = R.export_round(out, spec, args.handoff.resolve(), questions, moved=moved)
    print(json.dumps({"round": record.name, "sites": len(record.sites)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
