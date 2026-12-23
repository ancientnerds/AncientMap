"""P14, the claims a card check once found contradicted (2026-12-23: the web check of run v3d contradicted a sentence of Mezine's TEXT, and
nobody had read those answers for the texts; the defect lists of the card runs were never gathered in this campaign).

    S=output/remediation/final-2026-12-21/drivers/second/contradicted.py; RUN=output/remediation/final-2026-12-21/contra-1
    $PY $S build --run RUN --snapshot SNAPSHOT.jsonl --out HANDOFF_DIR [--leave-out FILE] [--size 60]

Reads every CONTRADICTED or DISPUTED claim of all card runs (their web checks, judges and lists of text defects) and keeps those the live text or
card may still carry: half of the claim's words and numbers stand in it. A packet shows the claim, the page that spoke against it and our live text
and card. Answers have the form of a spot check (RUN/web/xNN.jsonl); `spot_findings.py --spot RUN --unclear --open-only` imports them.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import card_beyond as CB  # noqa: E402
import page_check as PC  # noqa: E402

RUNS = Path("output/remediation/teaser/runs")
ANSWERS = ("VERIFY.jsonl", "STAGE-verify.jsonl", "STAGE-verify2.jsonl", "JUDGE.jsonl")
AGAINST = ("CONTRADICTED", "DISPUTED")
SHARE = 0.5

HEAD = """You are reader {packet} of a check of a curated map of ancient sites (ancientnerds.com, never cite it). {n} claims about {s} sites. Earlier checks of the short cards found a page that speaks against each of these
claims. The cards were mended then; nobody made sure that the TEXT of the page (and today's CARD) no longer says the same. That is your work.
Work on this file and on web pages only; never grep or find over output/remediation, read no ledger or report. No WebSearch and no search page of any site or catalogue.

For every claim: does today's TEXT or CARD still say it, as a settled fact? If not (it is gone, softened, or the text names both sides), it is done. If yes, weigh AGAINST: is it about the same thing and the same place,
and is the page at least as good as ours? If the quote is too short to tell, open the page (one call for several, at most {web} pages for the file):
     cd C:/PythonProjects/AncientMap; ./.venv/Scripts/python.exe -X utf8 scripts/remediation/web_store.py batch <<'E'
     --url '<url>' --find '<words>' '<other words>' --max 700
     E

Write one JSON object a line, with one script FILE of your own under C:/tmp/new/, into {answers}
   {{"site_id": "<full id>", "aspect": "card"|"description", "claim": "<the words of OUR TEXT or CARD that are wrong or doubtful, verbatim>", "result": "error"|"unclear", "url": "<page>", "quote": "<its words, verbatim, 20 to 400
     characters>", "detail": "<one sentence: what is right instead, or how the sources differ>"}}
one line per finding (one for the text and one for the card when both say it), and besides, for EVERY site of the file, one line {{"site_id": "<full id>", "aspect": "read", "claim": "<the numbers of its claims>", "result": "ok",
"url": "", "quote": "", "detail": "<gone | both sides named | the page against it is weaker or speaks of something else: why, in a few words>"}}.
How to count, strictly and fairly:
- error: a reliable page, quoted, shows that our words are false or belong to another place.
- unclear: sources of the same weight disagree and our page gives one side as settled.
- A figure only rounded differently, a date inside the range of the other source, a wording that means the same, what we leave out and style are no findings. A lone blog, a shop, a travel portal against a museum, a register, an
  excavator or a well sourced article is no finding either. No finding without a quote.
The file {answers} is the record. Report at the end only: how many errors, unclear, sites read, and anything that stopped you.
"""


def against() -> dict[str, list[dict]]:
    """site id -> the claims some page spoke against, one row per wording, the oldest answer first."""
    seen, found = set(), defaultdict(list)

    def add(site: str, claim: str | None, row: dict) -> None:
        key = (site, re.sub(r"\W+", " ", (claim or "").lower()).strip())
        if claim and key not in seen:
            seen.add(key)
            found[site].append({"claim": claim, **row})

    for path in sorted(RUNS.glob("*/DESCRIPTION_DEFECTS.jsonl")):
        for r in PC.rows(path):
            add(r["site_id"], r["claim"], {"verdict": "CONTRADICTED", "url": r.get("url"), "quote": r.get("quote"), "note": "", "run": path.parent.name})
    for path in sorted(p for name in ANSWERS for p in RUNS.glob(f"*/{name}")):
        for r in PC.rows(path):
            for c in r.get("claims") or []:
                if isinstance(c, dict) and c.get("verdict") in AGAINST:
                    row = {"verdict": c["verdict"], "url": c.get("url"), "quote": c.get("quote"), "note": c.get("note") or "", "run": path.parent.name}
                    add(r.get("site_id") or r["label"], c.get("claim"), row)
    return found


def tokens(text: str) -> set[str]:
    return CB.words(text) | CB.numbers(text)


def carried(claim: str, text: str | None) -> bool:
    asked = tokens(claim)
    return bool(asked) and len(asked & tokens(text or "")) >= SHARE * len(asked)


def build(run: Path, snapshot: Path, out: Path, leave_out: Path | None, size: int) -> dict:
    left = {x for x in leave_out.read_text(encoding="utf-8").split() if len(x) == 36} if leave_out else set()
    sites, found, counted = {r["site_id"]: r for r in PC.rows(snapshot)}, against(), Counter()
    asked = []
    for sid, claims in found.items():
        if sid not in sites or sid in left:
            counted["not asked: site gone or left out"] += len(claims)
            continue
        live = f"{sites[sid]['description'] or ''}\n{sites[sid]['card'] or ''}"
        kept = [c for c in claims if carried(c["claim"], sites[sid]["description"]) or carried(c["claim"], sites[sid]["card"])]
        counted["not asked: words no longer on the page"] += len(claims) - len(kept)
        if kept and live.strip():
            asked.append((sites[sid], kept))
    asked.sort(key=lambda x: (x[0]["country"] or "", x[0]["site_id"]))
    packets, room = [[]], size
    for site, claims in asked:
        if len(claims) > room and packets[-1]:
            packets.append([])
            room = size
        packets[-1].append((site, claims))
        room -= len(claims)
    out.mkdir(parents=True, exist_ok=True)
    (run / "web").mkdir(parents=True, exist_ok=True)
    with (run / "PACKETS.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for k, part in enumerate(packets, 1):
            packet, n = f"x{k:02d}", sum(len(c) for _, c in part)
            text = [HEAD.format(packet=packet, n=n, s=len(part), web=25, answers=f"C:/PythonProjects/AncientMap/{(run / 'web' / packet).as_posix()}.jsonl")]
            for r, claims in part:
                lines = "\n".join(f"  {i}. {c['claim']}\n     AGAINST ({c['verdict'].lower()}): {c['url']}: \"{str(c['quote'])[:420]}\"{' | ' + c['note'][:300] if c['note'] else ''}" for i, c in enumerate(claims, 1))
                text.append(f"\n## {r['site_id']} | {r['name']} | {r['country']} | {r['site_type']} | band {r['band'] or 'undated'}\nTEXT: {r['description']}\nCARD: {r['card']}\nOUR SOURCES: {' '.join(PC.own_urls(r)[:4])}\nCLAIMS:\n{lines}")  # fmt: skip
            (out / f"{packet}.txt").write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")
            f.write(json.dumps({"packet": packet, "sites": [r["site_id"] for r, _ in part], "claims": n, "characters": sum(map(len, text))}) + "\n")
    return {"claims_against": sum(map(len, found.values())), **counted, "asked": sum(len(c) for _, c in asked), "sites": len(asked), "packets": len(packets)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=("build",))
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--snapshot", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--leave-out", type=Path)
    ap.add_argument("--size", type=int, default=60)
    a = ap.parse_args()
    print(json.dumps(build(a.run, a.snapshot, a.out, a.leave_out, a.size)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
