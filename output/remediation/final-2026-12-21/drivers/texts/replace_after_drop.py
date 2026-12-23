"""The texts a flow C run cannot mend by dropping sentences, as the list of a replacement run (flow B).

    replace_after_drop.py --from RUN --run NEW [--also FILE]      # NEW/REPLACE.txt, NEW/REPLACE.txt.reasons.jsonl, RUN/HOLD.txt
    replace_after_drop.py --built RUN --run NEW                   # the same after `wc build`, when the verification dropped more

A sentence check only drops whole sentences. Where the opening goes (the one that says what the place is and where), or where
less than 300 characters would stand, the text no longer reads as one: every sentence counts as flawed (`coherent: false` of
the site review means the same), the site is held in RUN and gets a new text from its pages. --also: a JSON list of
{"site_id", "reason"} for texts another lane found beyond mending. NEW must have been read (`wc read`) already.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
from phase4.wc4 import checked_sentences, strip_markers  # noqa: E402

PRONOUN = re.compile(r"(It|Its|This|These|Those|They|Their|He|She|His|Her|There|Here)\b")


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def left_after(said: tuple[str, ...], verdicts: dict[int, str]) -> tuple[list[int], int]:
    """The sentences that stand (a pronoun falls with the sentence before it) and their length together."""
    kept: list[int] = []
    for n, sentence in enumerate(said, 1):
        if verdicts[n] == "DROP" or (n > 1 and n - 1 not in kept and PRONOUN.match(sentence)):
            continue
        kept.append(n)
    return kept, len(" ".join(said[n - 1] for n in kept))


def broken_when_built(run: Path) -> dict[str, str]:
    """The built sites whose text no longer reads as one: emptied, without its opening, thin, or a drop no code can prove."""
    held = set((run / "HOLD.txt").read_text(encoding="utf-8").split()) if (run / "HOLD.txt").exists() else set()
    unproven = set(json.loads((run / "SUMMARY.json").read_text(encoding="utf-8"))["not_planned"].get("unproven-drop", []))
    out = {}
    for row in rows(run / "FINAL.jsonl"):
        gone = [d["n"] for d in row["decisions"] if d["verdict"] == "DROP"]
        chars = len(strip_markers(row["description"] or ""))
        if row["site_id"] in held or not gone or not (row["planned"] or row["site_id"] in unproven):
            continue
        why = "no sentence stands" if not chars else "the opening that says what and where the place is goes" if 1 in gone else f"only {chars} characters would stand" if chars < 300 else None
        if why is None and row["site_id"] in unproven:
            why = "what stands leans on a sentence that goes"
        if why:
            out[row["site_id"]] = f"sentence(s) {', '.join(map(str, gone))} did not hold against the sources; without them the text does not read as one: {why}"
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--from", dest="source", type=Path, action="append", default=[])
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--built", type=Path, action="append", default=[])
    ap.add_argument("--also", type=Path)
    a = ap.parse_args()
    live = {r["id"]: r for r in rows(a.run / "ROWS.jsonl")}
    out: dict[str, str] = {}
    for run in a.source:
        texts, held = {r["id"]: r["description"] for r in rows(run / "ROWS.jsonl")}, []
        for answer in rows(run / "round-1" / "ANSWERS.jsonl"):
            sid = answer["label"]
            said = checked_sentences(texts[sid])
            verdicts = {int(n): r["answer"]["verdict"] for n, r in answer["results"].items()}
            kept, chars = left_after(said, verdicts)
            gone = [n for n in range(1, len(said) + 1) if n not in kept]
            if gone and (1 in gone or chars < 300):
                why = "the opening that says what and where the place is" if 1 in gone else f"only {chars} characters would stand"
                out[sid] = f"a source contradicts sentence(s) {', '.join(str(n) for n in gone if verdicts[n] == 'DROP')}; without them the text does not read as one: {why}"
                held.append(sid)
        (run / "HOLD.txt").write_text("".join(f"{s}\n" for s in held), encoding="utf-8")
    for run in a.built:
        found = broken_when_built(run)
        out.update(found)
        with (run / "HOLD.txt").open("a", encoding="utf-8") as hold:
            hold.write("".join(f"{s}\n" for s in sorted(found)))
    for extra in json.loads(a.also.read_text(encoding="utf-8")) if a.also else []:
        out[extra["site_id"]] = extra["reason"]
    lines = []
    for sid, reason in sorted(out.items()):
        text = live[sid]["description"]
        lines.append({"desc_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "flawed": list(range(1, len(checked_sentences(text)) + 1)), "reason": reason, "site_id": sid})
    (a.run / "REPLACE.txt").write_text("".join(f"{r['site_id']}\n" for r in lines), encoding="utf-8")
    (a.run / "REPLACE.txt.reasons.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in lines), encoding="utf-8")
    print(json.dumps({"sites": len(lines), "without_an_opening": sum("opening" in r["reason"] for r in lines), "thin": sum(len(strip_markers(live[r["site_id"]]["description"])) < 300 for r in lines)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
