"""The reading check of shortened texts: does each still read as one after its sentences were taken out?

    coherence.py build  --run RUN --out FOLDER [--group 95]      # FOLDER/briefN.txt, one per reader, from the plan's texts
    coherence.py collect --run RUN --out FOLDER --also FILE      # the texts that fail, as `replace_after_drop.py --also` reads them; RUN/HOLD.txt
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
from phase4.wc4 import checked_sentences  # noqa: E402

HEAD = """You read shortened texts about ancient sites, the way a visitor of the page reads them. From each text some sentences were taken out, because sources contradict them. What stands was checked against the sources; do not check facts and open no pages. Your one question per text: does it still read as one?
Name a text only when a reader stumbles: a word points at something that is no longer there ("this column", "the temple", "during that time", "later", "also", "the latter" without what it refers to), a pronoun now stands for the wrong thing, or the text no longer says what the place is. A text that is merely short, or a plain list of facts, is fine.
Write ONE JSON list to {answer} with only the texts that fail: [{{"site_id": "...", "n": 3, "why": "'This column' has no column before it"}}]. An empty list is a good answer. Then end with one line: how many of how many fail.
"""


CITED = re.compile(r" *\[\d+\]")


def planned(run: Path) -> list[tuple[str, str, str]]:
    out = []
    for line in (run / "WC4.jsonl").read_text(encoding="utf-8").splitlines():
        batch = json.loads(line)
        names = {s["site_id"]: s["name"] for s in batch["sites"]}
        out += [(o["site_id"], names[o["site_id"]], o["description"]) for o in batch["outcomes"] if o.get("description")]
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("build", "collect"))
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--group", type=int, default=95)
    parser.add_argument("--also", type=Path)
    args = parser.parse_args()
    if args.command == "build":
        texts = planned(args.run)
        args.out.mkdir(parents=True, exist_ok=True)
        parts = [texts[i : i + args.group] for i in range(0, len(texts), args.group)]
        for number, part in enumerate(parts, 1):
            body = "".join(f"\n### {sid} {name}\n" + "\n".join(f"[{n}] {CITED.sub('', s)}" for n, s in enumerate(checked_sentences(text), 1)) + "\n"
                           for sid, name, text in part)
            answer = (ROOT / args.out / f"part{number}.json").as_posix()
            (args.out / f"brief{number}.txt").write_text(HEAD.format(answer=answer) + body, encoding="utf-8", newline="\n")
        print(json.dumps({"texts": len(texts), "briefs": len(parts)}))
        return 0
    failed: dict[str, list[str]] = {}
    briefs = sorted(args.out.glob("brief*.txt"))
    for brief in briefs:
        known = set(re.findall(r"^### (\S+)", brief.read_text(encoding="utf-8"), re.M))  # the judge may have taken one out of the plan since
        for row in json.loads(brief.with_name(brief.name.replace("brief", "part")).with_suffix(".json").read_text(encoding="utf-8")):
            if row["site_id"] not in known:
                raise SystemExit(f"{row['site_id']} is no text of {brief.name}")
            failed.setdefault(row["site_id"], []).append(f"sentence {row['n']}: {row['why']}")
    args.also.write_text(json.dumps([{"site_id": s, "reason": "; ".join(w)} for s, w in failed.items()], ensure_ascii=False, indent=1), encoding="utf-8")
    hold = args.run / "HOLD.txt"
    held = hold.read_text(encoding="utf-8").split() if hold.exists() else []
    hold.write_text("".join(s + "\n" for s in dict.fromkeys([*held, *failed])), encoding="utf-8", newline="\n")
    print(json.dumps({"briefs": len(briefs), "fail": len(failed), "held": len(set(held) | set(failed))}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
