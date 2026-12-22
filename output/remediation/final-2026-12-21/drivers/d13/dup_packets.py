"""The duplicate question (lane D14) in packets (owner decision D165): both records, their items and pages in one file.

    T=output/remediation/final-2026-12-21/drivers/d13/dup_packets.py; N=output/remediation/final-2026-12-21/dup-2026-12-22
    H=output/remediation/handoff/dup-2026-12-22-v
    $PY $T pages  --run-dir $N --handoff $H                 # items into the entity delta, pages through the page server
    $PY $T build  --run-dir $N --handoff $H --round r1 [--group 3]     # $H-packets/pNNN.txt
    $PY $T check|record --run-dir $N --handoff $H --round r1 --packet p001

The question and its rules are lane D14's own (`identity/dup_judge.py`), for the verdict and for its re-check; the import
checks every quote on its live page, as always. The site review's finding is not shown.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT), str(ROOT / "output/remediation/final-2026-12-21/drivers/ids")]
import packets as IP  # noqa: E402 - the ids lane's packet: how an item and a page are printed
import web_store as WS  # noqa: E402
from identity import common as IC  # noqa: E402
from identity import entities as IE  # noqa: E402
from identity import export as EX  # noqa: E402
from identity.wiki import article_url  # noqa: E402

PY = "./.venv/Scripts/python.exe"
CLI, HANDOFF = "scripts/remediation/identity/dup_judge.py", "scripts/remediation/opus_handoff.py"
ROLE = {"dup-verdict": "web_verifier", "dup-recheck": "adversarial"}
HEAD = """You are agent {packet} of the duplicate question of the Ancient Nerds final repair (lane D14, {stage}, role {role}; owner decision D165: sparing, but strict). You answer {n} questions, each about one pair of site records; answer each on its own.
Everything you need is in this file: first THE RULES AND THE ANSWER (the same for all), then per question the RECORDS, the ITEMS (their Wikidata items) and the PAGES (passages we fetched). Open this file once, whole. No repository, no database, no git, no web search.
How you work:
- Two records are one site only when a page says so: the two names are names of one place, or both records' links and texts are about the same monument at the same spot. A near point alone proves nothing.
- Quotes: copy them exactly from PAGES (one line, no footnote mark, 5 to 25 words) with that page's URL as "source"; an item is quoted from https://www.wikidata.org/wiki/Special:EntityData/<QID>.json, a label or description exactly as ITEMS prints it between the quotation marks.
- Where the packet leaves a real doubt that a page could settle, open pages, all questions together in at most four calls: {py} -X utf8 scripts/remediation/web_store.py batch <<'E' (one line per page: '<url>' --find '<words>' '<other words>'; then a line E). A pair you cannot prove stays two records (DISTINCT; in the re-check REJECT).
STEPS (from C:/PythonProjects/AncientMap)
1. With one Python script write every answer, only its JSON object, to {scratch}/<cluster_id>.json
2. {py} -X utf8 {tool} check --run-dir {run} --handoff {handoff} --round {round} --packet {packet}
3. Correct the shape it names, never the finding, then {py} -X utf8 {tool} record --run-dir {run} --handoff {handoff} --round {round} --packet {packet}
Then report the verdicts you recorded, one line per question.
"""


def asked(handoff: Path) -> list[dict]:
    out = []
    for manifest in sorted(handoff.glob("*/MANIFEST.jsonl")):
        for line in IP.rows(manifest):
            text = (handoff / line["prompt_path"]).read_text(encoding="utf-8")
            block = text[text.index("THE CLUSTER") : text.index("WHERE TO READ")].rstrip()
            out.append({"batch": manifest.parent.name, "stage": line["stage"], "label": line["label"], "block": block,
                        "rules": text[text.index("THE RULES") :], "sites": re.findall(r"^  \[\d+\] ([0-9a-f-]{36})", block, re.M)})
    return out


def facts(run: Path) -> dict[str, dict]:
    held = EX.load_export(run / "EXPORT.jsonl")
    out = {str(r["id"]): {"name": r["name"], "source": r["source_url"], "point": (r["lat"], r["lon"]), "qid": None, "enwiki": None, "names": []} for r in held.shown}
    for x in held.ext_ids:
        site = out.get(str(x["site_id"]))
        if site is not None and x["kind"] in ("wikidata_qid", "enwiki_title"):
            site["qid" if x["kind"] == "wikidata_qid" else "enwiki"] = x["value"]
    for x in held.names:
        if str(x["site_id"]) in out:
            out[str(x["site_id"])]["names"].append(x["name"])
    return out


def words(site: dict) -> list[str]:
    short = [re.split(r"[,(]", n)[0].strip() for n in (site["name"], *site["names"])]
    return list(dict.fromkeys(n for n in short if len(n) > 3 and n.isascii()))[:4]


def pages(run: Path, handoff: Path) -> dict:
    known, questions = facts(run), asked(handoff)
    main = IC.main_checkout()
    wanted = {known[s]["qid"] for q in questions for s in q["sites"] if known[s]["qid"]}
    fetched = IE.fetch_delta(wanted, IC.harvest_dir(main), IE.delta_dir(IC.run_dir(main)))
    client = WS.StoreClient()

    def one(question: dict) -> dict:
        got, seen = [], set()
        for sid in question["sites"]:
            site, others = known[sid], [w for o in question["sites"] if o != sid for w in words(known[o])]
            urls = [article_url("en", site["enwiki"]) if site["enwiki"] else None, site["source"]]
            for url in (u for u in urls if u and u.startswith("http")):
                if WS.page_url(url) in seen:
                    continue
                seen.add(WS.page_url(url))
                try:
                    text = WS.read(url, client).text
                except Exception as exc:  # noqa: BLE001 - a page that cannot be read is left out, and named
                    got.append({"url": url, "problem": f"{type(exc).__name__}: {str(exc)[:120]}"})
                    continue
                text = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()
                more, _ = WS.passages(text[1500:], others, 500) if len(text) > 1500 and others else ([], None)
                got.append({"url": url, "text": text[:1500] + "".join(f"\n[... at {1500 + at}] {found[:600]}" for at, found in more[:4])})
        return {"label": question["label"], "pages": got}

    with ThreadPoolExecutor(6) as pool:
        done = list(pool.map(one, questions))
    out = handoff.parent / f"{handoff.name}-packets"
    out.mkdir(exist_ok=True)
    (out / "PAGES.jsonl").write_text("".join(json.dumps(d, ensure_ascii=False) + "\n" for d in done), encoding="utf-8")
    return {"questions": len(done), "items": len(wanted), **fetched, "pages": sum("text" in p for d in done for p in d["pages"]),
            "not_read": [p["url"] for d in done for p in d["pages"] if "problem" in p]}




def build(run: Path, handoff: Path, round_: str, group: int) -> dict:
    out, known, store = handoff.parent / f"{handoff.name}-packets", facts(run), IP.store_of()
    held, questions = {d["label"]: d for d in IP.rows(out / "PAGES.jsonl")}, asked(handoff)
    batches, made = sorted({q["batch"] for q in questions}), {}
    for number, start in enumerate(range(0, len(batches), group), 1):
        packet, chosen = f"p{number:03d}", set(batches[start : start + group])
        mine = [q for q in questions if q["batch"] in chosen]
        scratch = handoff.parent / f"{handoff.name}-scratch" / packet
        scratch.mkdir(parents=True, exist_ok=True)
        rules = {q["rules"].replace(q["label"], "<cluster_id>") for q in mine}
        assert len(rules) == 1, "the rules differ between the questions of one packet"
        text = [HEAD.format(packet=packet, stage=mine[0]["stage"], role=ROLE[mine[0]["stage"]], n=len(mine), py=PY, scratch=scratch.as_posix(), run=run.as_posix(),
                            handoff=handoff.as_posix(), round=round_, tool=Path(__file__).resolve().relative_to(ROOT).as_posix()), rules.pop()]
        for i, q in enumerate(mine, 1):
            text.append(f"\n########## QUESTION {i} of {len(mine)}\n{q['block']}\n")
            for sid in q["sites"]:
                site = known[sid]
                text.append(f"ITEM of {site['name']}: " + (IP.shown(site["qid"], store.get(site["qid"])[0], store, site["point"], True).strip() if site["qid"] else "none")
                            + (f"\n  other names on record: {'; '.join(site['names'][:8])}" if site["names"] else "") + f"\n  source_url: {site['source']}")
            text.append("\nPAGES")
            text += [f"--- {x['url']}\n{IP.wrapped(x['text'])}" if "text" in x else f"--- {x['url']}: not readable today" for x in held[q["label"]]["pages"]]
        (out / f"{packet}.txt").write_text("\n".join(text), encoding="utf-8", newline="\n")
        (out / f"{packet}.json").write_text(json.dumps([[q["batch"], q["stage"], q["label"]] for q in mine]), encoding="utf-8")
        made[packet] = [len(mine), sum(map(len, text))]
    return made


def each(run: Path, handoff: Path, round_: str, packet: str, recording: bool) -> int:
    index, scratch = handoff.parent / f"{handoff.name}-packets" / f"{packet}.json", handoff.parent / f"{handoff.name}-scratch" / packet
    bad = 0
    for batch, stage, label in json.loads(index.read_text(encoding="utf-8")):
        source = scratch / f"{label}.json"
        if not source.exists():
            print(f"{label}: NO ANSWER FILE")
            bad += 1
            continue
        args = ([HANDOFF, "answer", "--dir", handoff.as_posix(), "--batch-id", batch, "--stage", stage, "--label", label, "--answered-by", f"{round_}-{packet}",
                 "--role", ROLE[stage], "--model", "claude-opus-5-6", "--text-file", source.as_posix()] if recording else
                [CLI, "--run-dir", run.as_posix(), "check-answer", "--stage", stage, "--round", round_, "--label", label, "--text-file", source.as_posix()])
        done = subprocess.run([PY, "-X", "utf8", *args], capture_output=True, text=True, encoding="utf-8")
        if done.returncode:
            bad += 1
            said = "\n".join(x for x in (done.stdout + done.stderr).splitlines() if "Logging configured" not in x)
            print(f"{label}: PROBLEM\n{said[-700:]}")
    print(f"{bad} with a problem" if bad else f"all {'recorded' if recording else 'ok'}")
    return 1 if bad else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("pages", "build", "check", "record"))
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--handoff", type=Path, required=True)
    parser.add_argument("--round")
    parser.add_argument("--group", type=int, default=3)
    parser.add_argument("--packet")
    args = parser.parse_args()
    if args.command == "pages":
        print(json.dumps(pages(args.run_dir, args.handoff), ensure_ascii=False))
        return 0
    if args.command == "build":
        print(json.dumps(build(args.run_dir, args.handoff, args.round, args.group)))
        return 0
    return each(args.run_dir, args.handoff, args.round, args.packet, args.command == "record")


if __name__ == "__main__":
    raise SystemExit(main())
