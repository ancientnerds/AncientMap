"""Closings for texts whose noted sentences both readers of a sentence check kept: `confirmed`, with what they said.

    close_kept.py --run RUN     # drivers/texts/evidence/kept-<run>.json and closings/kept-<run>.jsonl; then goal_status.py close

A review noted a sentence, the checker read it against the pages and kept it with a quote, the second reader called it
SUPPORTED. Two against one: the finding is closed. A site with one noted sentence the second reader did not support, or
whose finding is later than the check, stays open and is printed.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
import goal_status as G  # noqa: E402
from phase4.wc4 import checked_sentences  # noqa: E402

HERE, RUNS, H = Path("output/remediation/final-2026-12-21"), Path("output/remediation/wc_runner/runs"), Path("output/remediation/handoff")


def answers(folder: Path) -> dict[str, dict]:
    out = {}
    for path in folder.glob("*/*/*.answer.json"):
        held = json.loads(path.read_text(encoding="utf-8"))
        out[path.name.split(".")[0]] = {**json.loads(held["text"]), "at": held["answered_at"], "prompt": path.with_name(path.name.replace(".answer.json", ".prompt.txt"))}
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True)
    run = parser.parse_args().run
    summary = json.loads((RUNS / run / "SUMMARY.json").read_text(encoding="utf-8"))
    checks, second = answers(H / f"{run}-c1"), answers(H / f"{run}-v")
    campaign = G.read_campaign(ROOT / G.CAMPAIGN_SUBDIR)
    review, closed = G.standing(campaign.review, campaign.second), G.closing_rows(campaign.ledger)
    evidence, rows, left = [], [], []
    for sid in summary["not_planned"]["defect-kept"]:
        row, check, verify = review[sid], checks[sid], second.get(sid)
        if row["aspects"]["description"]["status"] not in ("wrong", "unclear"):
            continue
        if (sid, "description") in closed and G.moment(closed[(sid, "description")]["at"]) >= G.moment(G.judged_at(row, "description")):
            continue
        noted = sorted({d["sentence"] for d in summary["defects_kept"][sid]})
        kept = [s["n"] for s in check["sentences"] if s["verdict"].startswith("KEEP")]
        said = {kept[k["k"] - 1]: k for k in verify["kept"]} if verify and len(verify["kept"]) == len(kept) else {}
        by_n = {s["n"]: s for s in check["sentences"]}
        why = ("the finding is later than the check" if G.moment(G.judged_at(row, "description")) > G.moment(check["at"]) else
               "a noted sentence was not kept and supported" if any(n not in said or said[n]["verdict"] != "SUPPORTED" or not by_n[n]["quotes"] for n in noted) else None)
        if why:
            left.append((sid, why))
            continue
        text = {int(n): s for n, s in re.findall(r"(?m)^S(\d+): (.*)$", check["prompt"].read_text(encoding="utf-8"))}
        evidence.append({"site_id": sid, "notes": summary["defects_kept"][sid], "sentences": [
            {"n": n, "sentence": text.get(n), "checker": by_n[n]["note"], "quotes": by_n[n]["quotes"], "second_reader": said[n]["note"] or said[n]["verdict"]} for n in noted]})
        rows.append({"site_id": sid, "aspect": "description", "outcome": "confirmed", "by": "texts", "at": datetime.now(UTC).isoformat(timespec="seconds"),
                     "evidence": {"path": (HERE / f"drivers/texts/evidence/kept-{run}.json").as_posix(), "quote": by_n[noted[0]]["quotes"][0]["quote"]}})
    (HERE / f"drivers/texts/evidence/kept-{run}.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=1), encoding="utf-8")
    out = HERE / f"closings/kept-{run}.jsonl"
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(json.dumps({"closings": len(rows), "left": left, "file": out.as_posix()}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
