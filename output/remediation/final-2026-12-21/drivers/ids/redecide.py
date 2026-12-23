"""Run the machine checks of a stage of lane ids, retarget or names again over its recorded answers, without a new question.

    $PY drivers/ids/redecide.py --stage ids-web [--dry-run]
    $PY drivers/ids/redecide.py --stage name-clean-web --links-of SITE   # the record's links of today, not those of the question

Until 2026-12-23 `l5/web.resolve_titles` asked Wikipedia without `colimit`, so every title of a request after the tenth came
back without its coordinates. An answer that rests on the article's point was held for it ("not proven at the site's
place"). This resolves every title without a point again and decides the held answers with the same gate; an answer that is
decided keeps its verdict. What changed stands in REDECIDED.jsonl beside DECISIONS.jsonl.

`--links-of`: a held name whose record got another item and article after the question (a link wave). A re-ask keeps the
context of its first question, so the name is judged here on the links the record carries in EXPORT.jsonl.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
from identity import common as IC  # noqa: E402
from identity import export as IX  # noqa: E402
from identity import ids as ID  # noqa: E402
from identity import names_judge as NJ  # noqa: E402
from identity import retarget as RT  # noqa: E402
from identity import rounds as R  # noqa: E402
from l5 import web  # noqa: E402

RUN = Path("output/remediation/final-2026-10-08/identity")


def specs() -> dict:
    made = [ID.spec(ID.WEB), ID.spec(ID.CONFIRM), ID.spec(ID.SETTLE), RT.web_spec(RT.holders_of(IX.load_export(RUN / IC.EXPORT_FILE))), RT.recheck_spec(), NJ.clean_spec(), NJ.recheck_spec()]
    return {spec.stage: spec for spec in made}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--links-of", metavar="SITE", help="names stages: this held site alone, on the links of today")
    parser.add_argument("--round", help="only the answers of this round (an older question may have changed with its template)")
    args = parser.parse_args()
    known = specs()
    spec = known[args.stage]
    out = R.stage_dir(RUN, spec)
    titles = R.load_titles(out)
    blind = sorted(t for t, v in titles.items() if v.get("lat") is None and not v.get("disambiguation"))
    now = datetime.now(UTC).isoformat(timespec="seconds")
    with web.client() as client:
        fresh = web.resolve_titles(blind, client)
    seen = {t: r for t, r in fresh.items() if r["lat"] is not None}
    titles.update({t: {**r, "resolved_at": now} for t, r in seen.items()})
    env = R.Env(R.Q.Library(IC.REPO, out / R.PAGES_DIR), titles)
    decisions = {d["site_id"]: d for d in R.load_decisions(out)}
    rounds = {r.name: r for r in R.load_rounds(out)}
    changed = []
    today = {}
    if args.links_of:
        exported = IX.load_export(RUN / IC.EXPORT_FILE)
        ext = NJ._ext_of(exported)
        decisions_left = [s for s in decisions if s.startswith(args.links_of)]
        today = {s: {"qids": ext[s].get("wikidata_qid", []), "enwiki": ext[s].get("enwiki_title", [])} for s in decisions_left}
    for sid, d in sorted(decisions.items()):
        if d["status"] != R.HELD or d["reason"].startswith("shape:") or (args.links_of and sid not in today):
            continue
        if args.round and d["round"] != args.round:
            continue
        record = rounds[d["round"]]
        batch = next(b for b, sids in record.batches.items() if sid in sids)
        root = Path(record.handoff)
        ctx = R._contexts(out, d["round"])[sid]
        asked = {line["label"]: line["prompt_sha256"] for line in R.OH.manifest(root)}
        prompt = R.WR.as_asked(spec.render(ctx, record.earlier.get(sid)), asked[sid])
        answer = R.OH.read_answer(root, batch_id=batch, stage=spec.stage, label=sid, prompt=prompt)
        ctx = {**ctx, **today.get(sid, {})}
        parsed = spec.parse(answer.text, ctx)
        if today:  # the links of today bring pages and titles no import of the answer has read
            with web.client() as client:
                R.Q.collect(sorted(spec.cited(parsed, ctx)), out / R.PAGES_DIR, client, now=R.now_utc)
                unread = sorted(set(spec.titles(parsed, ctx)) - set(titles))
                titles.update({t: {**r, "resolved_at": now} for t, r in web.resolve_titles(unread, client).items()})
        outcome = spec.decide(parsed, ctx, env)
        print(sid[:8], d["status"], "->", outcome.status, "|", (outcome.reason or json.dumps(outcome.data.get("note"), ensure_ascii=False))[:200])
        if outcome.status != d["status"]:
            changed.append({"site_id": sid, "at": now, "was": d["reason"], "round": d["round"]})
            decisions[sid] = {**d, "status": outcome.status, "reason": outcome.reason, "data": dict(outcome.data)}
    print(json.dumps({"titles": len(titles), "without_a_point": len(blind), "have_one": len(seen), "changed": len(changed)}))
    if args.dry_run or not (seen or changed):
        return 0
    (out / R.TITLES_FILE).write_text(json.dumps({"titles": titles}, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    R.write_jsonl(out / R.DECISIONS_FILE, [decisions[s] for s in sorted(decisions)])
    with (out / "REDECIDED.jsonl").open("a", encoding="utf-8", newline="\n") as fh:
        fh.writelines(json.dumps(c, ensure_ascii=False) + "\n" for c in changed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
