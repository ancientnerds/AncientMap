"""P13, the check of what a card says beyond its own text (trial sample 4, 2026-12-23: most of the unclear pages were cards that give a date
or a count which the page's text does not carry, one side of a dispute told as settled).

    S=output/remediation/final-2026-12-21/drivers/second/card_beyond.py; RUN=output/remediation/final-2026-12-21/beyond-1
    $PY $S build --run RUN --snapshot SNAPSHOT.jsonl --out HANDOFF_DIR [--leave-out FILE] [--size 40]

A card is asked when it holds a number its text does not hold, or six content words or more the text does not know. A packet shows the
card, the text, the numbers in question, the passages the card was written from and pages to open. Answers have the form of a spot check
(RUN/web/cNN.jsonl); `spot_findings.py --spot RUN --unclear --open-only` imports them.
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

COMMON = set("this that with from their there these those which while where when after before into over under upon among about around once also still only later early known called stands stand lies site ancient near built stone here were have been they them than then such some many most more each other whose what three four five seven eight nine".split())  # fmt: skip
NEW_WORDS = 6

HEAD = """You are reader {packet} of a check of the short cards of a curated map of ancient sites (ancientnerds.com, never cite it). {n} cards. Each one says something its page's text does not say: a date, a count, a
measure, a finder, an explanation. A sample showed about one such card in five with a claim that is disputed or told more firmly than the sources tell it ("a 3500 BC site" where an article only estimates the year,
"carved in the 4th century BC" where the excavator's guide has the 3rd, "five blocks high" where the inventory counts eight). Your work is to find those.
Work on this file and on web pages only; never grep or find over output/remediation, read no ledger or report. No WebSearch and no search page of any site or catalogue.

1. For every card take what stands in it but not in the TEXT (NEW names the numbers; the rest you see yourself). WRITTEN FROM shows the passages it was taken from: does the card keep their limits ("about", "estimated",
   "at least", "according to", "probably", "first recorded in")? Does another part of the passage or of the TEXT say otherwise?
2. Then test the claim on a page the card was NOT written from: the article in another language or in English (PAGES), a register, a museum, the reference. Date and count claims first. Open pages in few calls, several
   passages of one page at once, together at most {web} pages for the file:
     cd C:/PythonProjects/AncientMap; ./.venv/Scripts/python.exe -X utf8 scripts/remediation/web_store.py batch <<'E'
     --url '<url>' --find '<words>' '<other words>' --max 700
     E
   A page that refuses is no finding: go to the next one. A claim that is common knowledge and right needs no page.

Write one JSON object a line, with one script FILE of your own under C:/tmp/new/, into {answers}
   {{"site_id": "<full id>", "aspect": "card"|"description", "claim": "<the words of our page, verbatim>", "result": "error"|"unclear", "url": "<page>", "quote": "<its words, verbatim, 20 to 400 characters>",
     "detail": "<one sentence: what is right instead, or how the sources differ>"}}
one line per finding, and besides, for EVERY card of the file, one line {{"site_id": "<full id>", "aspect": "read", "claim": "<the claims tested, short>", "result": "ok", "url": "<the page opened for it, or empty>", "quote": "",
"detail": "<what bore them out, or 'not tested on a page: ...'>"}}.
How to count, strictly and fairly:
- error: a reliable page, quoted, shows that the claim is false or belongs to another place.
- unclear: two sources of the same weight disagree and the card gives one side as settled; or the passages it was written from do not carry the claim, or carry it with a limit the card dropped.
- A figure only rounded differently, a date inside the range of the other source, what a card leaves out, style and what you merely cannot confirm are no findings. No finding without a quote.
The file {answers} is the record. Report at the end only: how many errors, unclear, cards read, and anything that stopped you.
"""


def stem(word: str) -> str:
    word = word.lower()
    for end in ("ations", "ation", "ings", "ing", "ers", "ed", "es", "s", "ly", "al"):
        if word.endswith(end) and len(word) - len(end) >= 4:
            return word[: -len(end)][:6]
    return word[:6]


def words(text: str) -> set[str]:
    return {stem(w) for w in re.findall(r"[A-Za-zÀ-ÿ’']{4,}", text) if w.lower() not in COMMON}


def numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", re.sub(r"\s*\[\d+(?:,\s*\d+)*\]", "", text).replace(",", "")))


def beyond(site: dict) -> tuple[list[str], int]:
    """The numbers of the card its text does not hold, and how many content words of the card the text does not know."""
    known = f"{site['name']} {site['country'] or ''} {site['description'] or ''}"
    return sorted(numbers(site["card"]) - numbers(known)), len(words(site["card"]) - words(known))


def written_from(site: dict) -> str:
    facts = (site.get("card_provenance") or {}).get("web_facts") or []
    return "\n".join(f"  - {f.get('url')}: {str(f.get('quote'))[:420]}" for f in facts[:5] if isinstance(f, dict)) or "  (no passage on record)"


def build(run: Path, snapshot: Path, out: Path, leave_out: Path | None, size: int) -> dict:
    left = {x for x in leave_out.read_text(encoding="utf-8").split() if len(x) == 36} if leave_out else set()
    known = {(r["lang"], r["title"]): r["links"] for r in PC.rows(run.parent / "pages-1" / "LINKS.jsonl")}
    asked = []
    for r in PC.rows(snapshot):
        if r["site_id"] in left or not r["card"] or not r["description"]:
            continue
        new, unknown = beyond(r)
        if new or unknown >= NEW_WORDS:
            asked.append((r, new))
    asked.sort(key=lambda x: (x[0]["country"] or "", x[0]["site_id"]))
    out.mkdir(parents=True, exist_ok=True)
    (run / "web").mkdir(parents=True, exist_ok=True)
    count = max(1, -(-len(asked) // size))
    with (run / "PACKETS.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for k in range(count):
            part, packet = asked[k * size : (k + 1) * size], f"c{k + 1:02d}"
            text = [HEAD.format(packet=packet, n=len(part), web=len(part) + 5, answers=f"C:/PythonProjects/AncientMap/{(run / 'web' / packet).as_posix()}.jsonl")]
            for r, new in part:
                wikis, others = DC.pages(r, known)
                said = re.sub(r"\s*\[\d+(?:,\s*\d+)*\]", "", r["description"])
                text.append(f"\n## {r['site_id']} | {r['name']} | {r['country']} | {r['site_type']} | band {r['band'] or 'undated'}\nCARD: {r['card']}\nNEW: {', '.join(new) or '(words only)'}\nTEXT: {said}\n"
                            f"WRITTEN FROM:\n{written_from(r)}\nOUR SOURCES: {' '.join(PC.own_urls(r)[:4])}\nPAGES: {' '.join([*wikis[:4], *others[:4]]) or '(none known)'}")  # fmt: skip
            (out / f"{packet}.txt").write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")
            f.write(json.dumps({"packet": packet, "sites": [r["site_id"] for r, _ in part], "characters": sum(map(len, text))}) + "\n")
    return {"cards": len(asked), "with_new_numbers": sum(1 for _, new in asked if new), "packets": count}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=("build",))
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--snapshot", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--leave-out", type=Path)
    ap.add_argument("--size", type=int, default=40)
    a = ap.parse_args()
    print(json.dumps(build(a.run, a.snapshot, a.out, a.leave_out, a.size)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
