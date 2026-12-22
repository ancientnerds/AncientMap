"""The economy round of lane WN (owner decision D165): one packet file per batch instead of web research.

    PY=./.venv/Scripts/python.exe; T=output/remediation/final-2026-12-21/drivers/texts/packets.py
    $PY -X utf8 $T pages  --run R                                # the pages of the run's sites, once
    $PY -X utf8 $T build  --run R --handoff H --round w|v|j      # H/../<name>-packets/<batch>.txt
    $PY -X utf8 $T check  --run R --handoff H --batch-id B       # every answer file of the batch
    $PY -X utf8 $T record --run R --handoff H --batch-id B

A packet holds the exported questions as they are and the text of the site's own pages: its articles, its
stored source and the pages its old text cites. The writer writes from them, the verifier is the second
independent reader of the same pages, the judge reads the text with its quotes. Every quote is still checked by
code against the live page at `check-answer` and at the import; nothing of the contract changes.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import textwrap
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, urlsplit

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
import web_store as WS  # noqa: E402

PY = "./.venv/Scripts/python.exe"
CLI, HANDOFF = "scripts/remediation/wc/cli.py", "scripts/remediation/opus_handoff.py"
CACHE = Path("output/remediation/final-2026-10-08/wiki_cache")
NEVER = ("ancientnerds", "grokipedia", "wikiwand", "kiddle", "dbpedia", "alchetron", "aroundus", "archive.org",
         "youtube", "facebook", "tripadvisor", "wikidata.org")
WORDS = ("archaeolog", "excavat", "ruins", "ancient", "century BC", "BCE", "Roman", "prehistoric", "tomb", "temple")
STAGE = {
    "w": ("write", "check-answer", "fact_checker"),
    "v": ("verify", "verify-check-answer", "wc_web_verifier"),
    "j": ("judge", "judge-check-answer", "pilot_judge"),
}


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def clip(text: str, name: str, head: int, total: int) -> str:
    """The start of a page and, of a long one, the passages with the site's name or a word of its past."""
    text = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()
    if len(text) <= total:
        return text
    out, left = [text[:head]], total - head
    short = re.split(r"[,(]", name)[0].strip()
    found, _ = WS.passages(text[head:], [short, *WORDS] if short else WORDS, 700)
    for start, passage in found:
        if left <= 200:
            break
        out.append(f"[... at {head + start}] {passage[:left]}")
        left -= len(passage)
    return "\n".join(out)


def urls_of(site: dict, cached: dict[str, list[dict]]) -> list[str]:
    raw = site["raw_data"]
    raw = json.loads(raw) if isinstance(raw, str) else raw or {}
    found = []
    if site["enwiki_title"]:
        found.append("https://en.wikipedia.org/wiki/" + quote(site["enwiki_title"].replace(" ", "_"), safe="_(),'"))
    found += [f"https://{p['lang']}.wikipedia.org/wiki/" + quote(p["title"].replace(" ", "_"), safe="_(),'")
              for p in cached.get(site["id"], []) if p["lang"] != "en"]
    found.append(site["source_url"] or "")
    found += [c.get("url") or "" for c in raw.get("description_citations") or []]
    out: list[str] = []
    for url in found:
        if url.startswith("http") and not any(n in url for n in NEVER) and WS.page_url(url) not in map(WS.page_url, out):
            out.append(url)
    wiki = [u for u in out if "wikipedia.org" in u][:3]
    return wiki + [u for u in out if "wikipedia.org" not in u][:3]


def pages(run: Path) -> dict:
    asked = set((run / "CANDIDATES.txt").read_text(encoding="utf-8").split())
    sites = [r for r in rows(run / "ROWS.jsonl") if r["id"] in asked]
    cached = defaultdict(list)
    for line in rows(CACHE / "INDEX.jsonl"):
        cached[line["site_id"]].append(line)
    client = WS.StoreClient()

    def one(site: dict) -> dict:
        got = []
        for url in urls_of(site, cached):
            try:
                text = WS.read(url, client).text
            except Exception as exc:  # noqa: BLE001 - a page that cannot be read is left out, and named
                got.append({"url": url, "problem": f"{type(exc).__name__}: {str(exc)[:160]}"})
                continue
            wiki = "wikipedia.org" in url
            got.append({"url": url, "chars": len(text),
                        "text": clip(text, site["name"], 4500 if wiki else 1500, 8000 if "en.wiki" in url else 4000)})
        return {"site_id": site["id"], "name": site["name"], "pages": got}

    with ThreadPoolExecutor(6) as pool:
        done = list(pool.map(one, sites))
    (run / "PACKET_PAGES.jsonl").write_text("".join(json.dumps(d, ensure_ascii=False) + "\n" for d in done), encoding="utf-8")
    amount = [sum(p.get("chars", 0) for p in d["pages"]) for d in done]
    return {"sites": len(done), "without_800_chars": sum(a < 800 for a in amount),
            "pages": sum(1 for d in done for p in d["pages"] if "text" in p),
            "not_read": sum(1 for d in done for p in d["pages"] if "problem" in p)}


HEAD = {
    "w": """You are Opus writer {batch} of the Ancient Nerds web-sourced descriptions (lane WN, economy round of owner decision D165). You answer {n} question(s), each about another site, each on its own.
Everything you need is in this file: per site its QUESTION and then PAGES, the text of the pages we fetched for it. PAGES take the place of the web research the question asks for: no WebSearch, no other page, no other file of the repository.
What decides whether your text is published:
- 4 to 6 sentences, together 350 to 700 characters, never under 320. The text on the page now is replaced because it is too short.
- Sentence 1: what kind of place it is and where it lies; no figure, date, period or superlative; it carries the "name".
- A number, date, century, count, measurement, superlative, cause or name origin stands only on two witnesses (all Wikipedias together are ONE) or is attributed in the sentence to the scholar, excavation or institution the page names ("attributed_to"). Otherwise leave it out and say what can be seen, was found or happened there. Period words ("Iron Age", "Roman") need no second witness.
- A sentence never opens with It, Its, This, These, They, Their, He, She, There or Here, shares no run of words with its quote as long as the question forbids, and says only what its quotes say, hedges included.
- Is the passage about THIS place, or about the modern town, a namesake, the region, a museum? Only the first counts. If PAGES carry no such text of 320 characters, answer with no sentences and say in the note what they hold.
- Quotes are copied character for character from PAGES (not across a "[... at" mark), 20 to 500 characters.
STEPS (run from C:/PythonProjects/AncientMap)
1. With one Python script write every answer, only its JSON object, to {scratch}/<site_id>.json
2. Check them all: {py} -X utf8 {tool} check --run {run} --handoff {handoff} --batch-id {batch}
3. Correct what it names and check again, at most twice; a sentence you cannot repair is taken out.
4. Record them all: {py} -X utf8 {tool} record --run {run} --handoff {handoff} --batch-id {batch}
Then report in one or two sentences how many you recorded and which sites you left without a text, and why.
""",
    "v": """You are Opus verifier {batch} of the Ancient Nerds web-sourced descriptions (lane WN, economy round of owner decision D165). You verify {n} site(s), each on its own, before the text is published. You wrote none of them.
Everything you need is in this file: per site its QUESTION and then PAGES, the text of the pages the text was written from. PAGES take the place of the web research the question asks for: no WebSearch, no other page, no other file. The site's own article counts as a source here; you are the second, independent reader of the same pages.
For every kept sentence read the whole passage around its quote in PAGES, and look in the other pages of the site for a statement that disagrees:
- SUPPORTED: a page states every claim of the sentence, about THIS place (not its surroundings, the modern town, a namesake), with the hedge the page has. Every word is a claim: how, by whom, from what, "only", "largest".
- WRONG: a page contradicts a claim as worded, or the pages disagree and the sentence gives one side as settled. Give that quote.
- UNSUPPORTED: no page states some claim. For both, "proposed" is the whole sentence as the pages support it, or null.
STEPS (run from C:/PythonProjects/AncientMap)
1. With one Python script write every answer, only its JSON object, to {scratch}/<site_id>.json
2. Check their shape: {py} -X utf8 {tool} check --run {run} --handoff {handoff} --batch-id {batch}
3. Correct what it names, never the finding, and record: {py} -X utf8 {tool} record --run {run} --handoff {handoff} --batch-id {batch}
Then report in one or two sentences how many sentences are SUPPORTED, UNSUPPORTED and WRONG and how many texts incoherent.
""",
    "j": """You are Opus judge {batch} of the Ancient Nerds web-sourced descriptions (lane WN, economy round of owner decision D165). You judge {n} finished text(s), each on its own. You neither wrote nor verified them.
A writer wrote each text from the site's pages and a second agent verified it against them. You read the text as a visitor of the page would, and each sentence beside its quotes: no WebSearch, no page, no other file. SUPPORTED: the quotes carry every claim of the sentence. UNSUPPORTED: a claim goes beyond its quotes. WRONG: a quote, or another sentence of the text, contradicts it (give that quote).
STEPS (run from C:/PythonProjects/AncientMap)
1. With one Python script write every answer, only its JSON object, to {scratch}/<site_id>.json
2. Check their shape: {py} -X utf8 {tool} check --run {run} --handoff {handoff} --batch-id {batch}
3. Correct what it names, never the finding, and record: {py} -X utf8 {tool} record --run {run} --handoff {handoff} --batch-id {batch}
Then report in one or two sentences what you found.
""",
}


def names(handoff: Path) -> tuple[Path, Path]:
    return handoff.parent / f"{handoff.name}-packets", handoff.parent / f"{handoff.name}-scratch"


def round_of(handoff: Path) -> str:
    return handoff.name.rsplit("-", 1)[-1][0]


def wrapped(text: str) -> str:
    """Lines of at most 1,000 characters, broken at a space: a quote may differ in whitespace, and no reader cuts them."""
    return "\n".join(part for line in text.splitlines() for part in (textwrap.wrap(line, 1000, break_long_words=False, break_on_hyphens=False) or [""]))


def shared_end(asked: list[list[str]]) -> int:
    """How many lines every question of the batch ends with alike: the rules, which one print covers."""
    if len(asked) < 2:
        return 0
    count, shortest = 0, min(map(len, asked))
    while count < shortest and len({q[-1 - count] for q in asked}) == 1:
        count += 1
    return count


def build(run: Path, handoff: Path) -> dict:
    kind = round_of(handoff)
    held = {d["site_id"]: d for d in rows(run / "PACKET_PAGES.jsonl")} if kind != "j" else {}
    packets, scratch = names(handoff)
    packets.mkdir(exist_ok=True)
    sizes = {}
    for manifest in sorted(handoff.glob("*/MANIFEST.jsonl")):
        batch = manifest.parent.name
        lines = rows(manifest)
        (scratch / batch).mkdir(parents=True, exist_ok=True)
        parts = [HEAD[kind].format(batch=batch, n=len(lines), py=PY, tool=Path(__file__).resolve().relative_to(ROOT).as_posix(),
                                   run=run.as_posix(), handoff=handoff.as_posix(), scratch=(scratch / batch).as_posix())]
        asked = [(handoff / line["prompt_path"]).read_text(encoding="utf-8").replace(line["label"], "<site_id>").splitlines() for line in lines]
        common = shared_end(asked)
        if common:
            parts.append("\nTHE RULES AND THE ANSWER FORMAT OF EVERY QUESTION BELOW (printed once; <site_id> is the site's own id)\n" + "\n".join(asked[0][-common:]))
        for number, (line, question) in enumerate(zip(lines, asked, strict=True), 1):
            sid = line["label"]
            parts.append(f"\n########## SITE {number} of {len(lines)}: {sid}\nQUESTION\n" + "\n".join(question[: len(question) - common]))
            if kind != "j":
                parts.append("\nPAGES of this site")
                for page in held[sid]["pages"]:
                    if "text" in page:
                        text = page["text"][: 6000 if "en.wikipedia" in page["url"] else 3000]
                        parts.append(f"--- {page['url']} ({page['chars']} characters)\n{wrapped(text)}")
        text = "\n".join(parts)
        (packets / f"{batch}.txt").write_text(text, encoding="utf-8", newline="\n")
        sizes[batch] = len(text)
    return {"packets": str(packets), "batches": list(sizes), "chars": sum(sizes.values()), "largest": max(sizes.values())}


def each(run: Path, handoff: Path, batch: str, recording: bool) -> int:
    stage, command, role = STAGE[round_of(handoff)]
    _, scratch = names(handoff)
    bad = 0
    for line in rows(handoff / batch / "MANIFEST.jsonl"):
        sid, source = line["label"], scratch / batch / f"{line['label']}.json"
        if not source.exists():
            print(f"{sid}: NO ANSWER FILE {source.as_posix()}")
            bad += 1
            continue
        if recording:
            args = [HANDOFF, "answer", "--dir", handoff.as_posix(), "--batch-id", batch, "--stage", stage, "--label", sid,
                    "--answered-by", f"opus-{handoff.name.rsplit('-', 1)[0]}-{batch}", "--model", "claude-opus-5-6",
                    "--role", role, "--text-file", source.as_posix()]
        else:
            args = [CLI, command, "--run-dir", run.as_posix(), "--handoff", handoff.as_posix(), "--batch-id", batch,
                    "--label", sid, "--text-file", source.as_posix()]
        done = subprocess.run([PY, "-X", "utf8", *args], capture_output=True, text=True, encoding="utf-8")
        said = "\n".join(x for x in (done.stdout + done.stderr).splitlines() if "Logging configured" not in x)
        if done.returncode == 0 and (recording or '"ok": false' not in said):
            print(f"{sid}: {'recorded' if recording else 'ok'}" + ("" if recording else shown(said)))
        else:
            bad += 1
            print(f"{sid}: PROBLEM\n{said[-1800:]}")
    print(f"{bad} of the batch with a problem")
    return 1 if bad else 0


def shown(said: str) -> str:
    """The length of the text a written answer leaves."""
    found = re.search(r'"description": "((?:[^"\\]|\\.)*)"', said)
    return "" if found is None else f", {len(re.sub(r' ?\\[[0-9]+\\]', '', json.loads(chr(34) + found[1] + chr(34))))} characters"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("pages", "build", "check", "record"))
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--handoff", type=Path)
    parser.add_argument("--batch-id")
    args = parser.parse_args()
    if args.command == "pages":
        print(json.dumps(pages(args.run)))
        return 0
    if args.command == "build":
        print(json.dumps(build(args.run, args.handoff)))
        return 0
    return each(args.run, args.handoff, args.batch_id, args.command == "record")


if __name__ == "__main__":
    raise SystemExit(main())
