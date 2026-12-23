"""P12, the check of one class of statement over every page: rankings ("the largest", "the oldest known", "the longest inscription in
Lycia", "one of the largest in the county"). Trial sample 3 found one that two readings of its page had passed: a reader of ten whole
pages weighs dates and names and lets a ranking stand, because the page it was taken from says it too.

    S=output/remediation/final-2026-12-21/drivers/second/ranking_check.py; RUN=output/remediation/final-2026-12-21/ranks-1
    $PY $S build --run RUN --snapshot SNAPSHOT.jsonl --out HANDOFF_DIR [--size 60]

A packet holds only these sentences, each with the one before it. Answers have the form of a spot check (RUN/web/rNN.jsonl);
`spot_findings.py --spot RUN --unclear --open-only` imports them.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deep_check as DC  # noqa: E402
import page_check as PC  # noqa: E402

RANK = re.compile(
    r"\b(larg|old|long|high|tall|bigg|earli|small|great|rich|wid|deep|dens|strong|fin|young|lat)(est|iest)\b(?!\s+(part|side|point|room|one|phase|level|layer|date|period|finds?|stones?|sarsen|wall|mound|chamber|buildings?|structures?) (of|at|in) (the|this) (site|fort|tomb|complex|village|temple|cave|hill))"
    r"|\bbest[- ]preserved\b|\bunique\b|\bonly (known|surviving|remaining|example|other|one of its|place|site|such|roman|greek|egyptian)\b|\bthe (first|only)( known| recorded)? \w+ (in|of|to|outside|from) (the (world|country|region|county|island|province|state|city|valley|mediterranean|balkans|peninsula|near east|americas)|[A-Z]\w+)"
    r"|\bmore than any other\b|\bsecond[- ](largest|oldest|longest|highest)\b|\bmost (important|significant|extensive|complete|northerly|southerly|famous)\b",
    re.I,
)
AT_LEAST = re.compile(r"\bat (the )?(latest|earliest|least)\b|\bgreatest extent\b|\bthe latest (finds?|coins?|excavations?|date)\b", re.I)

HEAD = """You are reader {packet} of a check of one class of statement on a curated map of ancient sites (ancientnerds.com, never cite it): rankings. "The largest", "the oldest known",
"the longest inscription in Lycia", "one of the largest in the county", "the only surviving", "the first in". {n} sentences of {sites} sites, each marked >> with its page (TEXT or CARD) and the sentence before it.
Such a claim is copied from article to article long after it stopped being true, or loses its limit on the way ("of its kind", "in Britain", "excavated so far", "when it was built", "according to the excavator").
Work on this file and on web pages only; never grep or find over output/remediation, read no ledger or report. No WebSearch and no search page of any site or catalogue.

1. Go through all sentences and hold each against what you know: is there a larger, older, longer, better preserved one inside the limit the sentence names? Most will be fine or too general to be false.
2. For every one you doubt (and for the boldest dozen even without a doubt: world, continent, country) open pages: the article of the rival you think of, a list ("List of largest ..."), our own source (does it carry the claim, with what
   limit?), a register. Several passages in one call, together at most {web} pages:
     cd C:/PythonProjects/AncientMap; ./.venv/Scripts/python.exe -X utf8 scripts/remediation/web_store.py batch <<'E'
     --url '<url>' --find '<words>' '<other words>' --max 900
     E
   A page that refuses is no finding: go to the next one.

Write one JSON object a line, with one script FILE of your own under C:/tmp/new/, into {answers}
   {{"site_id": "<full id>", "aspect": "description"|"card", "claim": "<the words of our page, verbatim>", "result": "error"|"unclear", "url": "<page>", "quote": "<its words, verbatim, 20 to 400 characters>",
     "detail": "<one sentence: what is right instead, naming the rival and its measure or date>"}}
one line per finding (a claim that stands in text and card: one line each), and at the end one line per sentence you tested on a page and found right: {{"site_id": "<full id>", "aspect": "read", "claim": "<the claim, short>", "result": "ok",
"url": "<page>", "quote": "", "detail": "<what bore it out>"}}.
How to count, strictly and fairly:
- error: a reliable page, quoted, shows a rival inside the limit the sentence names, or shows that the claim is made of something else.
- unclear: two sources of the same weight disagree and our page gives one side as settled, or the source our text names does not carry the claim or carries it with a limit our sentence dropped.
- "One of the largest", "among the best preserved", "important", "famous" are findings only when clearly wrong (a seven-hectare fort among the largest of a county where others have thirty). A claim that names its holder ("according to INAH") is
  held to what the holder said. What you merely cannot confirm is no finding. No finding without a quote.
Report at the end only: how many errors, unclear, sentences tested on pages, and anything that stopped you.
"""


def sentences(text: str) -> list[str]:
    said = re.sub(r"\s*\[\d+(?:,\s*\d+)*\]", "", text or "")
    return [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\"“])", said) if s]


def ranked(text: str) -> list[tuple[str, str]]:
    parts = sentences(text)
    return [(parts[i - 1] if i else "", s) for i, s in enumerate(parts) if RANK.search(AT_LEAST.sub(" ", s))]


def build(run: Path, snapshot: Path, out: Path, size: int) -> dict:
    sites = PC.rows(snapshot)
    known = {(r["lang"], r["title"]): r["links"] for r in PC.rows(run.parent / "pages-1" / "LINKS.jsonl")}
    out.mkdir(parents=True, exist_ok=True)
    (run / "web").mkdir(parents=True, exist_ok=True)
    blocks = []
    for r in sorted(sites, key=lambda r: (r["country"] or "", r["site_id"])):  # one country's rivals stand in one packet
        found = [("TEXT", *x) for x in ranked(r["description"])] + [("CARD", *x) for x in ranked(r["card"])]
        if not found:
            continue
        wikis, _ = DC.pages(r, known)
        lines = [f"[{kind}] {before} >> {said}" if before else f"[{kind}] >> {said}" for kind, before, said in found]
        blocks.append((r["site_id"], len(found), f"\n## {r['site_id']} | {r['name']} | {r['country']} | {r['site_type']} | band {r['band'] or 'undated'}\n" + "\n".join(lines) + f"\nOUR SOURCES: {' '.join(PC.own_urls(r)[:3])}\nPAGES: {' '.join(wikis[:3]) or '(none known)'}"))
    packets, part, count = [], [], 0
    for block in blocks:
        part.append(block)
        count += block[1]
        if count >= size:
            packets.append(part)
            part, count = [], 0
    if part:
        packets.append(part)
    with (run / "PACKETS.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for k, part in enumerate(packets, 1):
            packet = f"r{k:02d}"
            n = sum(b[1] for b in part)
            head = HEAD.format(packet=packet, n=n, sites=len(part), web=40, answers=f"C:/PythonProjects/AncientMap/{(run / 'web' / packet).as_posix()}.jsonl")
            (out / f"{packet}.txt").write_text(head + "\n".join(b[2] for b in part) + "\n", encoding="utf-8", newline="\n")
            f.write(json.dumps({"packet": packet, "sites": [b[0] for b in part], "sentences": n}) + "\n")
    return {"sites": len(blocks), "sentences": sum(b[1] for b in blocks), "packets": len(packets)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=("build",))
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--snapshot", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--size", type=int, default=60)
    a = ap.parse_args()
    print(json.dumps(build(a.run, a.snapshot, a.out, a.size)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
