"""P15, the cards of pages whose text was written anew: does the old card still agree with the new text? (2026-12-23)

    $PY …/drivers/second/card_against_text.py build --run RUN --snapshot SNAPSHOT.jsonl --texts wn-2026-12-23-z,wn-2026-12-23-za --points OPEN.jsonl --out HANDOFF_DIR [--size 70]

Asks for the sites of those rewriting runs whose card has no open point yet (`goal_status.py --out`). No web: the new text was checked sentence by
sentence, so the card is held against it. Answers have the form of a spot check (RUN/web/kNN.jsonl); `spot_findings.py` imports them.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import page_check as PC  # noqa: E402

WC = Path("output/remediation/wc_runner/runs")

HEAD = """You are reader {packet} of a check of a curated map of ancient sites (ancientnerds.com, never cite it). {n} pages. Their TEXT was written anew today and every sentence of it was checked twice against its sources. The short
CARD above the text is older. Your work: does the CARD still agree with the TEXT? Work on this file only: no web, no search, no grep or find over output/remediation, no ledger or report.

A card is a finding when it
- says something the TEXT contradicts (another date, number, measure, name, builder, kind of place, tense: "has" for what is gone);
- tells as settled what the TEXT calls disputed, probable, or the view of one scholar;
- keeps a ranking ("the largest", "the oldest known") the TEXT does not carry, or carries with a limit the card dropped.
A card that only says something the TEXT does not mention, leaves something out, or rounds a number is no finding.

Write one JSON object a line, with one script FILE of your own under C:/tmp/new/, into {answers}
   {{"site_id": "<full id>", "aspect": "card", "claim": "<the words of the CARD, verbatim>", "result": "error"|"unclear", "url": "<the address under SOURCES the sentence of the TEXT names, by its [n]>", "quote": "<the words of the
     TEXT that speak against it, verbatim>", "detail": "<one sentence: what the card should say or leave out>"}}
error: the TEXT contradicts it; unclear: the TEXT calls it disputed or does not carry the ranking. And for EVERY page one line {{"site_id": "<full id>", "aspect": "read", "claim": "", "result": "ok", "url": "", "quote": "", "detail": ""}}.
The file {answers} is the record. Report at the end only: errors, unclear, pages read, and anything that stopped you.
"""


def written(runs: list[str]) -> set[str]:
    return {o["site_id"] for r in runs for batch in PC.rows(WC / r / "WC4.jsonl") for o in batch["outcomes"]}


def build(run: Path, snapshot: Path, texts: list[str], points: Path, out: Path, size: int) -> dict:
    asked, open_cards = written(texts), {r["site_id"] for r in PC.rows(points) if r["aspect"] == "card"}
    sites = [r for r in PC.rows(snapshot) if r["site_id"] in asked - open_cards and r["card"] and r["description"]]
    out.mkdir(parents=True, exist_ok=True)
    (run / "web").mkdir(parents=True, exist_ok=True)
    count = -(-len(sites) // size)
    with (run / "PACKETS.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for k in range(count):
            part, packet = sites[k * size : (k + 1) * size], f"k{k + 1:02d}"
            text = [HEAD.format(packet=packet, n=len(part), answers=f"C:/PythonProjects/AncientMap/{(run / 'web' / packet).as_posix()}.jsonl")]
            for r in part:
                sources = " ".join(f"[{i}] {u}" for i, u in enumerate(PC.own_urls(r), 1))
                text.append(f"\n## {r['site_id']} | {r['name']} | {r['country']} | {r['site_type']} | band {r['band'] or 'undated'}\nCARD: {r['card']}\nTEXT: {r['description']}\nSOURCES: {sources}")
            (out / f"{packet}.txt").write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")
            f.write(json.dumps({"packet": packet, "sites": [r["site_id"] for r in part]}) + "\n")
    return {"texts": len(asked), "card_point_open": len(asked & open_cards), "asked": len(sites), "packets": count}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=("build",))
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--snapshot", type=Path, required=True)
    ap.add_argument("--texts", required=True)
    ap.add_argument("--points", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--size", type=int, default=70)
    a = ap.parse_args()
    print(json.dumps(build(a.run, a.snapshot, a.texts.split(","), a.points, a.out, a.size)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
