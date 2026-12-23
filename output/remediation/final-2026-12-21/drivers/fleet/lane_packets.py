"""The questions of `identity/run.py` (scope window, names) in packets (owner decision D165).

    T=output/remediation/final-2026-12-21/drivers/fleet/lane_packets.py
    $PY drivers/texts/refs.py --run-dir D --sites IDS.txt --out D/REFS.jsonl       # the pages, without a model
    $PY $T build  --lane scope-window --run-dir D --handoff H --round r1 [--group 3] [--refs D/REFS.jsonl]      # H-packets/pNNN.txt; --run-dir is the one that holds the round
    $PY $T check|record --lane scope-window --run-dir D --handoff H --round r1 --packet p001

One file a packet: the rules every question shares once, then per question its own lines, the articles of the site and the
pages they cite. The questions are the lane's own and unchanged; the import checks every quote on its live page.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT), str(ROOT / "output/remediation/final-2026-12-21/drivers/texts")]
import packets as TP  # noqa: E402 - the text lane's packet: how a page is clipped and shared lines are found
import web_store as WS  # noqa: E402

PY = "./.venv/Scripts/python.exe"
CLI, HANDOFF = "scripts/remediation/identity/run.py", "scripts/remediation/opus_handoff.py"
ROLE = {"scope-window-web": "web_verifier", "scope-window-recheck": "adversarial", "name-clean-web": "web_verifier", "name-clean-recheck": "adversarial"}
HEAD = """You are agent {packet} of the Ancient Nerds final repair (lane {lane}, {stage}, role {role}; owner decision D165: sparing, but strict). You answer {n} questions, each about one entry; answer each on its own.
Everything you need is in this file: first THE RULES every question shares (printed once; <site_id> is the entry's own id), then per question its own lines and PAGES, the text we fetched: the articles about the place and the pages they cite. Open this file once, whole. No repository, no database, no git.
How you work:
- Decide from PAGES. Where they leave a real doubt that a page could settle, open pages, all questions together in at most five calls: {py} -X utf8 scripts/remediation/web_store.py batch <<'E' (one line per page: --url '<url>' --find '<words>' '<other words>'; then a line E). For a question PAGES hold nothing about, one WebSearch is allowed; a refused search is not replaced by another search tool.
- Is the passage about THIS place at THIS point, or about the modern town, a namesake, the region? Only the first counts.
- Quotes are copied character for character from the page (one line, not across a "[... at" mark, no footnote mark) with that page's URL. An item is quoted from https://www.wikidata.org/wiki/Special:EntityData/<QID>.json.
- Answer every question. Where no page settles one, give the answer the evidence comes closest to, with its quote, and begin the reason with "Not proven:"; a second check of such an answer rejects it, and the entry goes to the owner.
STEPS (from C:/PythonProjects/AncientMap)
1. With one Python script write every answer, only its JSON object, to {scratch}/<site_id>.json
2. {py} -X utf8 {tool} check --lane {lane} --run-dir {run} --handoff {handoff} --round {round} --packet {packet}
3. Correct the shape it names, never the finding, then {py} -X utf8 {tool} record --lane {lane} --run-dir {run} --handoff {handoff} --round {round} --packet {packet}
Then report in at most five lines how many you recorded by verdict, and what needs the orchestrator.
"""


def questions(handoff: Path) -> list[dict]:
    return [
        {"batch": m.parent.name, "stage": x["stage"], "label": x["label"], "text": (handoff / x["prompt_path"]).read_text(encoding="utf-8")}
        for m in sorted(handoff.glob("*/MANIFEST.jsonl"))
        for x in TP.rows(m)
    ]


def articles(ref: dict, client: WS.StoreClient) -> list[str]:
    out = []
    for number, url in enumerate(ref["articles"][:3]):
        try:
            text = WS.read(url, client).text
        except Exception as exc:  # noqa: BLE001 - a page that cannot be read is named in the packet
            out.append(f"--- {url}: not readable today ({type(exc).__name__})")
            continue
        out.append(f"--- {url} ({len(text)} characters)\n{TP.wrapped(TP.clip(text, ref['name'], 1800, 4500 if number == 0 else 2200))}")
    return out


def build(lane: str, run: Path, handoff: Path, round_: str, group: int, refs_file: Path) -> dict:
    out = handoff.parent / f"{handoff.name}-packets"
    out.mkdir(exist_ok=True)
    refs, asked = {r["site_id"]: r for r in TP.rows(refs_file)}, questions(handoff)
    batches, client, made = sorted({q["batch"] for q in asked}), WS.StoreClient(), {}
    for number, start in enumerate(range(0, len(batches), group), 1):
        packet, mine = f"p{number:03d}", [q for q in asked if q["batch"] in batches[start : start + group]]
        scratch = handoff.parent / f"{handoff.name}-scratch" / packet
        scratch.mkdir(parents=True, exist_ok=True)
        texts = [q["text"].replace(q["label"], "<site_id>").splitlines() for q in mine]
        rules = TP.shared_lines(texts)
        parts = [
            HEAD.format(
                packet=packet,
                lane=lane,
                stage=mine[0]["stage"],
                role=ROLE[mine[0]["stage"]],
                n=len(mine),
                py=PY,
                scratch=scratch.as_posix(),
                run=run.as_posix(),
                handoff=handoff.as_posix(),
                round=round_,
                tool=Path(__file__).resolve().relative_to(ROOT).as_posix(),
            ),
            "THE RULES (every question below)",
            *rules,
        ]
        for i, (q, lines) in enumerate(zip(mine, texts, strict=True), 1):
            ref = refs[q["label"]]
            parts.append(f"\n########## QUESTION {i} of {len(mine)}: {q['label']}\n" + "\n".join(x for x in lines if x not in rules))
            parts += ["\nPAGES", *articles(ref, client), *(f"--- {p['url']} ({p['chars']} characters)\n{TP.wrapped(p['text'][:3000])}" for p in ref["pages"])]
        (out / f"{packet}.txt").write_text("\n".join(parts), encoding="utf-8", newline="\n")
        (out / f"{packet}.json").write_text(json.dumps([[q["batch"], q["stage"], q["label"]] for q in mine]), encoding="utf-8")
        made[packet] = [len(mine), sum(map(len, parts))]
    return made


def each(lane: str, run: Path, handoff: Path, round_: str, packet: str, recording: bool) -> int:
    index, scratch = handoff.parent / f"{handoff.name}-packets" / f"{packet}.json", handoff.parent / f"{handoff.name}-scratch" / packet
    bad = 0
    for batch, stage, label in json.loads(index.read_text(encoding="utf-8")):
        source = scratch / f"{label}.json"
        if not source.exists():
            print(f"{label}: no answer file")
            bad += 1
            continue
        args = (
            [
                HANDOFF,
                "answer",
                "--dir",
                handoff.as_posix(),
                "--batch-id",
                batch,
                "--stage",
                stage,
                "--label",
                label,
                "--answered-by",
                f"{round_}-{packet}",
                "--role",
                ROLE[stage],
                "--model",
                "claude-opus-5-6",
                "--text-file",
                source.as_posix(),
            ]
            if recording
            else [
                CLI,
                "--lane",
                lane,
                "--run-dir",
                run.as_posix(),
                "check-answer",
                "--stage",
                stage,
                "--round",
                round_,
                "--batch-id",
                batch,
                "--label",
                label,
                "--text-file",
                source.as_posix(),
            ]
        )
        done = subprocess.run([PY, "-X", "utf8", *args], capture_output=True, text=True, encoding="utf-8")
        if done.returncode:
            bad += 1
            said = "\n".join(x for x in (done.stdout + done.stderr).splitlines() if "Logging configured" not in x)
            print(f"{label}: PROBLEM\n{' '.join(said.split())[-600:]}")
    print(f"{bad} not {'recorded' if recording else 'ok'}" if bad else f"all {'recorded' if recording else 'ok'}")
    return 1 if bad else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("build", "check", "record"))
    parser.add_argument("--lane", required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--handoff", type=Path, required=True)
    parser.add_argument("--round", required=True)
    parser.add_argument("--group", type=int, default=3)
    parser.add_argument("--refs", type=Path, help="build: the page list, when it is not the run directory's own")
    parser.add_argument("--packet")
    args = parser.parse_args()
    if args.command == "build":
        print(json.dumps(build(args.lane, args.run_dir, args.handoff, args.round, args.group, args.refs or args.run_dir / "REFS.jsonl")))
        return 0
    return each(args.lane, args.run_dir, args.handoff, args.round, args.packet, args.command == "record")


if __name__ == "__main__":
    raise SystemExit(main())
