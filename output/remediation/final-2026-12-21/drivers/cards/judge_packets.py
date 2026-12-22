"""The card judge from packets (owner decision D165): the cards a failed sample leaves to be judged.

    PY=./.venv/Scripts/python.exe; T=output/remediation/final-2026-12-21/drivers/cards/judge_packets.py
    $PY -X utf8 $T build  --run RUN [--group 3]             # <judge handoff>-packets/gNN.txt: the batches without an answer
    $PY -X utf8 $T check  --run RUN --batch-id B1,B2,B3     # every answer file of the packet
    $PY -X utf8 $T record --run RUN --batch-id B1,B2,B3

A packet holds the cards and, per card, passages of the site's articles and of the pages its web verification read:
the start of an article and the windows that share most words, names and figures with the card. The judge is the third
reader, so the packet names no earlier verdict. Every quote is still checked by code at the import.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT), str(ROOT / "output/remediation/final-2026-12-21/drivers/texts")]
import opus_handoff  # noqa: E402
import web_store as WS  # noqa: E402
from packets import CACHE, NEVER, PY, called, rows, shared_lines, wrapped  # noqa: E402
from teaser import run as teaser  # noqa: E402

STOP = set("about after again against ancient around because became become before being between could country during earlier every first "
           "found from have itself later little made many might more most much never nobody once only other over people place region "
           "remains ruins several since site sites small some still that their them then there these they this those through today "
           "under until were what when where which while whose with within without would years".split())
HEAD = """You are judge {batch} of the Ancient Nerds card texts (economy round of owner decision D165). You check {n} short card texts, each on its own. You wrote, rated and verified none of them.
Everything you need is in this file: the rules once, then per card the site, the text and PAGES, passages of pages about the site. PAGES take the place of the web research the rules ask for: no WebSearch, no other page, no other file.
- List every claim of the text (4 to 8 of them): each fact, number, date, name, superlative and each "nobody knows", as the text words it. Then read PAGES for what supports and for what contradicts it.
- SUPPORTED: a passage states it about this site. CONTRADICTED: a passage states something incompatible with it. DISPUTED: the pages disagree with each other, or give the claim only as one view, and the text gives it as settled. UNVERIFIABLE: no passage settles it - only then.
- A quote is copied character for character from one passage of PAGES (never across a "[... at" mark), 20 to 400 characters, with that page's URL.
STEPS (run from C:/PythonProjects/AncientMap)
1. With one Python script write every answer, only its JSON object, to {scratch}/<site_id>.json
2. Check them all: {py} -X utf8 {tool} check --run {run} --batch-id {batch}
3. Correct the shape it names, never the finding, and record: {py} -X utf8 {tool} record --run {run} --batch-id {batch}
Then report in one or two sentences how many you recorded and which cards have a CONTRADICTED or DISPUTED claim.
"""


def handoff_of(run: Path) -> Path:
    return Path(next(r["handoff"] for r in rows(run / "ROUNDS.jsonl") if r["stage"] == "judge"))


def windows(text: str, card: str, total: int) -> list[tuple[int, str]]:
    """The passages of a page that share most words, names and figures with the card."""
    words = {w.lower() for w in re.findall(r"[^\W\d_]{4,}", card)} - STOP
    wanted = [w[:7] for w in words] + re.findall(r"\d[\d.,]*\d|\d", card)
    scored = []
    for start in range(0, max(1, len(text) - 200), 300):
        piece = text[start : start + 600].lower()
        scored.append((sum((2 if w[0].isdigit() else 1) for w in wanted if w in piece), start))
    out: list[int] = []
    for score, start in sorted(scored, key=lambda s: (-s[0], s[1])):
        if score < 2 or len(out) * 600 >= total:
            break
        if all(abs(start - other) >= 600 for other in out):
            out.append(start)
    return [(s, text[s : s + 600]) for s in sorted(out)]


def pages_of(site: dict, cached: list[dict], claims: list[dict], client: WS.StoreClient) -> str:
    urls = [f"https://{p['lang']}.wikipedia.org/wiki/" + quote(p["title"].replace(" ", "_"), safe="_(),'")
            for p in sorted(cached, key=lambda p: p["lang"] != "en")[:2]]
    cited = defaultdict(int)
    for claim in claims:
        if claim.get("url"):
            cited[claim["url"]] += 1
    urls += sorted(cited, key=lambda u: -cited[u])
    out, seen, left = [], set(), 6500
    for url in urls:
        key = WS.page_url(url)
        if key in seen or any(n in url for n in NEVER) or left < 500 or len(seen) == 5:
            continue
        seen.add(key)
        try:
            text = re.sub(r"\s+", " ", WS.read(url, client).text)
        except Exception as exc:  # noqa: BLE001 - a page that cannot be read is left out, and named
            print(f"{site['site_id']}: {url}: {type(exc).__name__}: {str(exc)[:120]}", file=sys.stderr)
            continue
        own = "wikipedia.org" in url and not re.search(r"Main menu|Hauptmen|Menu principal|Menù principale", text[:200])
        parts = [text[:500]] if own else []
        parts += [f"[... at {s}] {p}" for s, p in windows(text, site["card"], min(1800, left)) if s >= 500 or not parts]
        if parts:
            body = "\n".join(parts)
            left -= len(body)
            out.append(f"--- {url}\n{wrapped(body)}")
    return "\n".join(out)


def build(run: Path, group: int) -> dict:
    handoff = handoff_of(run)
    cached = defaultdict(list)
    for line in rows(CACHE / "INDEX.jsonl"):
        cached[line["site_id"]].append(line)
    claims: dict[str, list[dict]] = {}
    for name in ("STAGE-verify.jsonl", "STAGE-verify2.jsonl"):
        for row in rows(run / name) if (run / name).exists() else []:
            claims[row["site_id"]] = row["claims"]
    cards = {r["site_id"]: r for r in teaser.read_outcomes(run)}
    batches = {m.parent.name: rows(m) for m in sorted(handoff.glob("*/MANIFEST.jsonl"))}
    todo = [b for b, lines in batches.items() if not all((handoff / x["answer_path"]).exists() for x in lines)]
    packets = handoff.parent / f"{handoff.name}-packets"
    packets.mkdir(exist_ok=True)
    client, sizes = WS.StoreClient(), {}
    with ThreadPoolExecutor(6) as pool:
        ids = [x["label"] for b in todo for x in batches[b]]
        texts = dict(zip(ids, pool.map(lambda s: pages_of({"site_id": s, "card": cards[s]["card"]}, cached[s], claims.get(s, []), client), ids), strict=True))
    for start in range(0, len(todo), group):
        members = todo[start : start + group]
        lines = [x for b in members for x in batches[b]]
        scratch = handoff.parent / f"{handoff.name}-scratch" / members[0]
        scratch.mkdir(parents=True, exist_ok=True)
        asked = [(handoff / x["prompt_path"]).read_text(encoding="utf-8").splitlines() for x in lines]
        rules = shared_lines(asked)
        parts = [HEAD.format(batch=",".join(members), n=len(lines), py=PY, run=run.as_posix(), scratch=scratch.as_posix(),
                             tool=Path(__file__).resolve().relative_to(ROOT).as_posix()), "THE RULES (of every card)", *rules]
        for number, (line, question) in enumerate(zip(lines, asked, strict=True), 1):
            parts.append(f"\n########## CARD {number} of {len(lines)}: {line['label']}\n" + "\n".join(x for x in question if x and x not in rules))
            parts.append("PAGES\n" + (texts[line["label"]] or "(none could be read)"))
        packet = f"g{start // group + 1:02d}"
        (packets / f"{packet}.txt").write_text("\n".join(parts), encoding="utf-8", newline="\n")
        sizes[packet] = len("\n".join(parts))
    return {"packets": packets.as_posix(), "cards": len(ids), "without_pages": [s for s in ids if not texts[s]], "chars": sizes}


def each(run: Path, members: list[str], recording: bool) -> int:
    handoff, bad = handoff_of(run), 0
    scratch = handoff.parent / f"{handoff.name}-scratch" / members[0]
    for batch in members:
        for line in rows(handoff / batch / "MANIFEST.jsonl"):
            sid, source = line["label"], scratch / f"{line['label']}.json"
            if not source.exists():
                code, said = 1, f"NO ANSWER FILE {source.as_posix()}"
            elif recording:
                code, said = called(opus_handoff.main, ["answer", "--dir", handoff.as_posix(), "--batch-id", batch, "--stage", "judge", "--label", sid,
                                                        "--answered-by", f"teaser-{batch}", "--role", "pilot_judge", "--model", "claude-opus-5-6",
                                                        "--text-file", source.as_posix()])
            else:
                code, said = called(teaser.main, ["check-answer", "--run", run.as_posix(), "--handoff", handoff.as_posix(), "--batch-id", batch,
                                                  "--label", sid, "--text-file", source.as_posix()])
            bad += code != 0
            print(f"{sid}: " + (("recorded" if recording else "ok") if code == 0 else f"PROBLEM\n{said[-1200:]}"))
    print(f"{bad} of the packet with a problem")
    return 1 if bad else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("build", "check", "record"))
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--batch-id", default="")
    parser.add_argument("--group", type=int, default=3)
    args = parser.parse_args()
    if args.command == "build":
        print(json.dumps(build(args.run, args.group)))
        return 0
    return each(args.run, args.batch_id.split(","), args.command == "record")


if __name__ == "__main__":
    raise SystemExit(main())
