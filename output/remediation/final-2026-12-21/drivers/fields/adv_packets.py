"""The adversarial re-check of a fields run in packets (owner decision D165): several batches in one file, each rule text once.

    A=output/remediation/final-2026-12-21/drivers/fields/adv_packets.py
    $PY $A build  --adv $P/adv --handoff $H-adv-r0 --group 3     # $H-adv-r0-packets/pNNN.txt
    $PY $A check  --adv $P/adv --handoff $H-adv-r0 --packet p001
    $PY $A record --adv $P/adv --handoff $H-adv-r0 --packet p001

A question already shows the decision, the quote and the page around it. The checker decides from that and opens a page
only where it leaves a doubt. The answer form, the machine checks and the import are those of `adversarial.py`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

PY = "./.venv/Scripts/python.exe"
CLI, HANDOFF = "scripts/remediation/fields/adversarial.py", "scripts/remediation/opus_handoff.py"
RULES = "## What to check"
HEAD = """You are adversarial checker {packet} of the re-check of a curated database of ancient sites (owner decision D165: sparing, but strict). You answer {n} check questions, each about another decision, each as if it were the only one. This file holds all of them: first the RULES per field, then the questions. Read no other file of the repository.
How you work:
- A question shows the value, the researcher's quote and the page around it. Most are decided by reading exactly that: is the passage about THIS very site (not a namesake, a class of monuments, the region, the museum, a neighbour), does it state the value, was it converted rightly, does another line of the excerpt contradict it?
- Only where that leaves a real doubt, open pages: collect them and read them in at most three calls for the whole file: {py} -X utf8 scripts/remediation/web_store.py batch <<'E' (one line per page: --url '<url>' --find '<words>' '<other words>' --max 1200), then E. At most 15 pages in all, no WebSearch. This replaces "read as many pages as the claim needs" in the rules. A page that is throttled or refused is never a finding.
- Doubt that stays is "unclear" or "reject", never "confirm". Expect some wrong decisions among these.
STEPS (from C:/PythonProjects/AncientMap)
1. With one Python script write every answer, only its JSON object, to {scratch}/<label>.json (the label is printed with each question).
2. {py} -X utf8 {tool} check --adv {adv} --handoff {handoff} --packet {packet}
3. Correct what it names, never the judgement, then {py} -X utf8 {tool} record --adv {adv} --handoff {handoff} --packet {packet}
Then report how many you confirmed, rejected and left unclear.
"""


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def places(handoff: Path, packet: str) -> tuple[Path, Path, Path]:
    base = handoff.parent
    return base / f"{handoff.name}-packets" / f"{packet}.txt", base / f"{handoff.name}-packets" / f"{packet}.json", base / f"{handoff.name}-scratch" / packet


def build(adv: Path, handoff: Path, group: int) -> dict:
    batches = sorted(p.parent for p in handoff.glob("*/MANIFEST.jsonl"))
    made = {}
    for number, start in enumerate(range(0, len(batches), group), 1):
        packet = f"p{number:03d}"
        text, index, scratch = places(handoff, packet)
        text.parent.mkdir(exist_ok=True)
        scratch.mkdir(parents=True, exist_ok=True)
        lines = [{"batch": b.name, **line} for b in batches[start : start + group] for line in rows(b / "MANIFEST.jsonl")]
        rules: dict[str, str] = {}
        asked = []
        for i, line in enumerate(lines, 1):
            label, field = line["label"], line["label"].split(".")[-1]
            question = (handoff / line["prompt_path"]).read_text(encoding="utf-8")
            cut = question.index(RULES)
            tail = question[cut:]
            rules.setdefault(field, "\n".join(x for x in tail.splitlines() if not x.startswith("An earlier answer")))
            known = set(rules[field].splitlines())
            own = "".join("\n" + x for x in tail.splitlines() if x not in known)
            intro = question.index("## The site")
            asked.append(f"\n########## QUESTION {i} of {len(lines)} - label {label}\n{question[intro:cut].rstrip()}{own}")
        head = HEAD.format(packet=packet, n=len(lines), py=PY, scratch=scratch.as_posix(), adv=adv.as_posix(), handoff=handoff.as_posix(),
                           tool=Path(__file__).resolve().relative_to(Path.cwd()).as_posix())
        told = "".join(f"\n\n=== RULES for a question about {field} ===\n{tail}" for field, tail in rules.items())
        text.write_text(head + told + "\n" + "\n".join(asked), encoding="utf-8", newline="\n")
        index.write_text(json.dumps([[x["batch"], x["label"]] for x in lines]), encoding="utf-8")
        made[packet] = [len(lines), text.stat().st_size]
    return made


def each(adv: Path, handoff: Path, packet: str, recording: bool) -> int:
    _, index, scratch = places(handoff, packet)
    bad = 0
    for batch, label in json.loads(index.read_text(encoding="utf-8")):
        source = scratch / f"{label}.json"
        if not source.exists():
            print(f"{label}: NO ANSWER FILE")
            bad += 1
            continue
        common = ["--handoff", handoff.as_posix()] if not recording else ["--dir", handoff.as_posix()]
        args = ([HANDOFF, "answer", *common, "--batch-id", batch, "--stage", "adv", "--label", label, "--answered-by", f"{handoff.name[-6:]}-{packet}",
                 "--model", "claude-opus-5-6", "--role", "adversarial", "--text-file", source.as_posix()] if recording else
                [CLI, "check-answer", "--adv", adv.as_posix(), *common, "--batch-id", batch, "--label", label, "--text-file", source.as_posix()])
        done = subprocess.run([PY, "-X", "utf8", *args], capture_output=True, text=True, encoding="utf-8")
        if done.returncode:
            bad += 1
            said = "\n".join(x for x in (done.stdout + done.stderr).splitlines() if "Logging configured" not in x)
            print(f"{label}: PROBLEM\n{said[-900:]}")
    print(f"{bad} with a problem" if bad else f"all {'recorded' if recording else 'ok'}")
    return 1 if bad else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("build", "check", "record"))
    parser.add_argument("--adv", type=Path, required=True)
    parser.add_argument("--handoff", type=Path, required=True)
    parser.add_argument("--group", type=int, default=3)
    parser.add_argument("--packet")
    args = parser.parse_args()
    if args.command == "build":
        print(json.dumps(build(args.adv, args.handoff, args.group)))
        return 0
    return each(args.adv, args.handoff, args.packet, args.command == "record")


if __name__ == "__main__":
    raise SystemExit(main())
