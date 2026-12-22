"""The research questions of a fields run in packets (owner decision D165): each rule once, and the pages of every site.

    A=output/remediation/final-2026-12-21/drivers/fields/ask_packets.py
    $PY $A pages  --run $P --handoff $H-r0 --refs REFS.jsonl     # $H-r0-packets/PAGES.jsonl, once (texts/refs.py wrote REFS)
    $PY $A build  --run $P --handoff $H-r0 --group 2             # $H-r0-packets/pNNN.txt
    $PY $A check  --run $P --handoff $H-r0 --packet p001
    $PY $A record --run $P --handoff $H-r0 --packet p001

The pages are the ones the question names (item, article, stored source, the findings' own pages) and those `refs.py`
found. A page that prints coordinates shows them first, for they often stand in a corner a clipping would lose. The
answer form, the machine checks and the import are those of `fields/handoff.py`.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import textwrap
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT), str(ROOT / "output/remediation/final-2026-12-21/drivers/texts")]
import packets as TP  # noqa: E402
import web_store as WS  # noqa: E402

PY = "./.venv/Scripts/python.exe"
CLI, HANDOFF = "scripts/remediation/fields/handoff.py", "scripts/remediation/opus_handoff.py"
OWN = ("Stored value", "Open because", "The finding", "Why you are asked", "Quotes on record", "What the machine read", "  - ")
POINT = re.compile(r"[^\n]{0,50}(?:\d{1,3}(?:[.,]\d+)?\s?°[^\n]{0,60}|-?\d{1,3}\.\d{3,}\s?[,;/ ]\s?-?\d{1,3}\.\d{3,})")
DATED = ("century BC", "BCE", "century AD", "founded", "Bronze Age", "Iron Age", "Neolithic", "millennium", "v. Chr.", "a.C.", "av. J.-C.", "до н. э.")
ITEM = ("coordinate location", "inception", "start time", "time period", "culture", "instance of")
HEAD = """You are field researcher {packet} of a curated database of ancient sites (owner decision D165: sparing, but strict). You answer {n} questions, each about another site, each on its own. This file holds everything: the RULES once, then per site its QUESTION and PAGES, the text of the pages we fetched for it. Read no other file of the repository, no database, no git history.
How you work:
- Read PAGES first. They take the place of the research the rules describe; most fields are decided from them. A page about a namesake, the modern town, the municipality or another monument decides nothing: name AND place must fit.
- Where PAGES leave a field open: one WebSearch per site at most (name, country, kind of place, what is missing), at most six in the whole file, spent on the sites where a register or museum page is likely. A refused search is not replaced by another search tool: open likely pages by their address. Read pages in at most four calls for the whole file: {py} -X utf8 scripts/remediation/web_store.py batch <<'E' (one line per page: --url '<url>' --find '<words>' '<other words>' --max 1500), then E. HTTP 403 or 429 is a throttle and never a finding.
- A quote is copied character for character from a page (not across a "[... at" mark). A field no page decides is "unresolved" with a reasoning that names what was read and searched: that is an answer. Never stretch a source.
- Answer every question.
STEPS (from C:/PythonProjects/AncientMap)
1. With one Python script (name it {packet}_fields.py, other agents share the folder) write every answer, only its JSON object, to {scratch}/<label>.json
2. {py} -X utf8 {tool} check --run {run} --handoff {handoff} --packet {packet}
3. Correct what it names, never the judgement, then {py} -X utf8 {tool} record --run {run} --handoff {handoff} --packet {packet}
Then report in two or three sentences what stayed unresolved and what looks wrong beside the question.
"""


def places(handoff: Path, packet: str) -> tuple[Path, Path, Path]:
    base = handoff.parent
    return base / f"{handoff.name}-packets" / f"{packet}.txt", base / f"{handoff.name}-packets" / f"{packet}.json", base / f"{handoff.name}-scratch" / packet


def questions(handoff: Path) -> list[dict]:
    return [
        {"batch": m.parent.name, "label": line["label"], "text": (handoff / line["prompt_path"]).read_text(encoding="utf-8")}
        for m in sorted(handoff.glob("*/MANIFEST.jsonl")) for line in TP.rows(m)
    ]


def sections(text: str) -> tuple[str, dict[str, list[str]], str]:
    """The site's own lines, the lines of each field, and the rules every question ends with."""
    start, fields, end = text.index("## The site"), text.index("## The fields you decide"), text.index("## How to research")
    parts = re.split(r"^### (\w+)$", text[fields:end], flags=re.M)[1:]
    return text[start:fields], {k: v.strip().splitlines() for k, v in zip(parts[::2], parts[1::2], strict=True)}, text[end:]


def shown(text: str, name: str) -> str:
    points = list(dict.fromkeys(m.group(0).strip() for m in POINT.finditer(text)))[:4]
    said = "".join(f"\n[a point on this page] {p}" for p in points)
    short = re.split(r"[,(]", name)[0].strip()
    text = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()
    if len(text) > 4500:
        found, _ = WS.passages(text[2200:], [short, *DATED], 500)
        body, left = [text[:2200]], 2800
        for at, passage in found:
            if left <= 150:
                break
            body.append(f"[... at {2200 + at}] {passage[:left]}")
            left -= len(passage)
        text = "\n".join(body)
    return text + said


def pages(handoff: Path, refs: Path) -> dict:
    more = {r["site_id"]: r for r in TP.rows(refs)}
    client = WS.StoreClient()

    def one(q: dict) -> dict:
        site, fields, _ = sections(q["text"])
        name = re.search(r"^- name: (.+)$", site, re.M)[1]
        asked = "\n".join([site, *("\n".join(x for x in lines if x.startswith("  - http")) for lines in fields.values())])
        found = [u.rstrip('.,;:)"') if not u.endswith(")") else u for u in re.findall(r"https?://[^\s\"<>]+", asked)]
        found = [u.rstrip(':"') for u in found]
        ref = more.get(q["label"], {})
        got, held = [], set()
        for url in [*dict.fromkeys(found), *ref.get("articles", [])][:12]:
            if WS.page_url(url) in held or "ancientnerds" in url:
                continue
            held.add(WS.page_url(url))
            try:
                text = WS.read(url, client).text
            except Exception as exc:  # noqa: BLE001 - a page that cannot be read is named in the packet
                got.append({"url": url, "problem": f"{type(exc).__name__}: {str(exc)[:120]}"})
                continue
            if "wikidata.org" in url:
                cut = "\n".join(p for _, p in WS.passages(text, list(ITEM), 260)[0])[:2500]
                got.append({"url": url, "chars": len(text), "text": cut})
            else:
                got.append({"url": url, "chars": len(text), "text": shown(text, name)})
        got += [p for p in ref.get("pages", []) if WS.page_url(p["url"]) not in held]
        return {"site_id": q["label"], "name": name, "pages": got}

    with ThreadPoolExecutor(6) as pool:
        done = list(pool.map(one, questions(handoff)))
    out = places(handoff, "x")[0].with_name("PAGES.jsonl")
    out.parent.mkdir(exist_ok=True)
    out.write_text("".join(json.dumps(d, ensure_ascii=False) + "\n" for d in done), encoding="utf-8", newline="\n")
    return {"sites": len(done), "pages": sum("text" in p for d in done for p in d["pages"]), "not_read": sum("problem" in p for d in done for p in d["pages"])}


def build(run: Path, handoff: Path, group: int) -> dict:
    asked = questions(handoff)
    held = {d["site_id"]: d for d in TP.rows(places(handoff, "x")[0].with_name("PAGES.jsonl"))}
    seen: dict[str, Counter[str]] = defaultdict(Counter)
    times: Counter[str] = Counter()
    for q in asked:
        for field, lines in sections(q["text"])[1].items():
            times[field] += 1
            seen[field].update(set(lines))
    rule = {f: {x for x, n in seen[f].items() if x and not x.startswith(OWN) and n > 1 and n >= times[f] * 0.6} for f in seen}
    batches = sorted({q["batch"] for q in asked})
    made = {}
    for number, start in enumerate(range(0, len(batches), group), 1):
        packet, members = f"p{number:03d}", batches[start : start + group]
        text, index, scratch = places(handoff, packet)
        scratch.mkdir(parents=True, exist_ok=True)
        mine = [q for q in asked if q["batch"] in members]
        told: dict[str, list[str]] = {}
        body = []
        for i, q in enumerate(mine, 1):
            site, fields, _ = sections(q["text"])
            body.append(f"\n########## QUESTION {i} of {len(mine)} - label {q['label']} - fields: {', '.join(fields)}\n{site.strip()}")
            for field, lines in fields.items():
                told.setdefault(field, [x for x in lines if x in rule[field]])
                body.append(f"### {field}\n" + "\n".join(x for x in lines if x and x not in rule[field]))
            body.append("PAGES")
            for page in held[q["label"]]["pages"]:
                body.append(f"--- {page['url']} ({page['chars']} characters)\n{TP.wrapped(page['text'])}" if "text" in page else f"--- {page['url']}: not read ({page['problem']})")
        end = re.sub(r"with exactly these keys: .*?\. Each is", "with exactly the fields of that question as keys. Each is", sections(mine[0]["text"])[2])
        head = HEAD.format(packet=packet, n=len(mine), py=PY, scratch=scratch.as_posix(), run=run.as_posix(), handoff=handoff.as_posix(),
                           tool=Path(__file__).resolve().relative_to(ROOT).as_posix())
        rules = "".join(f"\n=== RULES for the field {f} ===\n" + "\n".join(x) + "\n" for f, x in told.items())
        text.write_text(f"{head}{rules}\n=== RULES for every question ===\n{end}\n" + "\n".join(body) + "\n", encoding="utf-8", newline="\n")
        index.write_text(json.dumps([[q["batch"], q["label"]] for q in mine]), encoding="utf-8")
        made[packet] = [len(mine), text.stat().st_size]
    return made


def each(run: Path, handoff: Path, packet: str, recording: bool) -> int:
    _, index, scratch = places(handoff, packet)
    bad = 0
    for batch, label in json.loads(index.read_text(encoding="utf-8")):
        source = scratch / f"{label}.json"
        if not source.exists():
            print(f"{label}: NO ANSWER FILE")
            bad += 1
            continue
        args = ([HANDOFF, "answer", "--dir", handoff.as_posix(), "--batch-id", batch, "--stage", "wd5s", "--label", label, "--answered-by", batch,
                 "--model", "claude-opus-5-6", "--role", "field_researcher", "--text-file", source.as_posix()] if recording else
                [CLI, "check-answer", "--run", run.as_posix(), "--handoff", handoff.as_posix(), "--batch-id", batch, "--label", label, "--text-file", source.as_posix()])
        done = subprocess.run([PY, "-X", "utf8", *args], capture_output=True, text=True, encoding="utf-8")
        said = "\n".join(x for x in (done.stdout + done.stderr).splitlines() if "Logging configured" not in x)
        if done.returncode or (not recording and re.search(r'"ok": false|"problems": (\[\s*"|\{\s*")', said)):
            bad += 1
            print(f"{label}: PROBLEM\n{textwrap.shorten(said, 1200)}")
    print(f"{bad} with a problem" if bad else f"all {'recorded' if recording else 'ok'}")
    return 1 if bad else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("pages", "build", "check", "record"))
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--handoff", type=Path, required=True)
    parser.add_argument("--refs", type=Path)
    parser.add_argument("--group", type=int, default=2)
    parser.add_argument("--packet")
    args = parser.parse_args()
    if args.command == "pages":
        print(json.dumps(pages(args.handoff, args.refs)))
        return 0
    if args.command == "build":
        print(json.dumps(build(args.run, args.handoff, args.group)))
        return 0
    return each(args.run, args.handoff, args.packet, args.command == "record")


if __name__ == "__main__":
    raise SystemExit(main())
