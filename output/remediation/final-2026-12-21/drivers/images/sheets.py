"""The picture questions of a round as contact sheets (owner decision D165): many pictures in one look.

    A=output/remediation/final-2026-12-21/drivers/images/sheets.py
    $PY $A build  --tool served|roles --run-dir S --handoff H --group 3 [--columns 3]     # H-packets/pNNN.txt and its sheets
    $PY $A check  --tool served|roles --run-dir S --handoff H --packet p001
    $PY $A record --tool served|roles --run-dir S --handoff H --packet p001

A question names its pictures one a line, "G1: images/<file> - ...". A sheet shows nine of them (or sixteen) with their labels.
The agent opens the sheets, and one picture alone at full size where the sheet leaves a doubt. Question, answer form, checks and
import stay those of `served_image/run.py` and `image_roles/run.py`.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote, unquote

from PIL import Image, ImageDraw, ImageFont, ImageOps

PY = "./.venv/Scripts/python.exe"
TOOL = {"served": "scripts/remediation/served_image/run.py", "roles": "scripts/remediation/image_roles/run.py"}
HANDOFF = "scripts/remediation/opus_handoff.py"
ROLE = {"served-replace": "image_adversarial", "served-confirm": "image_adversarial", "image-prefilter": "image_prefilter", "image-depicts": "image_depicts",
        "image-recheck": "image_adversarial"}
PICTURE = re.compile(r"^(?:- )?([A-Z]\d+): (images/\S+)", re.M)
#: A re-check asks about one picture: its tile carries the number of the question ("Q7").
ONE_PICTURE = re.compile(r"^You re-check a verdict\. The picture (images/\S+) is.*? It comes from: (\S+)", re.M)
HEAD = """You are agent {packet} of the Ancient Nerds picture repair ({stage}, role {role}; owner decision D165: sparing, but strict). You answer {n} question(s), each about another site, each on its own.
Everything is in this file: first THE RULES the questions share (printed once; <site_id> stands for the question's own label), then the questions. The pictures of a question are printed together on SHEETS, each tile with its label; open the sheets with the Read tool, several per call. Open a single picture (its path is in the question, below {handoff}/) only where the tile is too small to decide, at most six per question.
- Picture, file name and page text decide most of them. Only where a real doubt remains and the answer would change something, look at pages: at most three calls for the whole file: {py} -X utf8 scripts/remediation/web_store.py batch <<'E' (one line per page: --url '<url>' --find '<words>'; then a line E). No WebSearch. A doubt that stays is no "depicts".
STEPS (from C:/PythonProjects/AncientMap)
1. With one Python script write every answer, only its JSON object, to {scratch}/<label>.json
2. {py} -X utf8 {me} check --tool {tool} --run-dir {run} --handoff {handoff} --packet {packet}{round}
3. Correct the shape it names, never the finding, then {py} -X utf8 {me} record --tool {tool} --run-dir {run} --handoff {handoff} --packet {packet}{round}
Then report in at most three lines how many you recorded and what needs the orchestrator.
"""


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def sheet(items: list[tuple[str, Path]], columns: int, out: Path) -> None:
    """Tiles of the pictures with their labels, on a page of 1,560 pixels: no reader shrinks it further."""
    width = 1560 // columns
    height = width * 3 // 4
    lines = -(-len(items) // columns)
    page = Image.new("RGB", (width * columns, height * lines), "white")
    draw, font = ImageDraw.Draw(page), ImageFont.load_default(size=26)
    for at, (label, path) in enumerate(items):
        x, y = at % columns * width, at // columns * height
        with Image.open(path) as picture:
            tile = ImageOps.contain(picture.convert("RGB"), (width - 6, height - 6))
        page.paste(tile, (x + (width - tile.width) // 2, y + (height - tile.height) // 2))
        draw.rectangle((x, y, x + 16 * len(label) + 10, y + 32), fill="black")
        draw.text((x + 5, y + 1), label, fill="yellow", font=font)
        draw.rectangle((x, y, x + width - 1, y + height - 1), outline="black")
    page.save(out, quality=86)


def commons_name(address: str) -> str:
    """The file name in an upload address: `.../commons/thumb/9/92/<file>/1280px-<file>` or `.../commons/9/92/<file>`."""
    parts = address.split("/")
    return unquote(parts[-2] if "/thumb/" in address else parts[-1])


def file_pages(names: list[str]) -> dict[str, str]:
    """What the Commons file page says of each picture: description, object name, date, point, categories."""
    sys.path.insert(0, "scripts/remediation")
    import research_web

    found = {}
    with research_web.client() as client:
        for at in range(0, len(names), 25):
            titles = quote("|".join("File:" + x for x in names[at : at + 25]))
            more = ""
            while more is not None:
                answer = client.get(
                    "https://commons.wikimedia.org/w/api.php?action=query&format=json&formatversion=2&prop=imageinfo|categories&clshow=!hidden&cllimit=500"
                    f"&iiprop=extmetadata&iiextmetadatalanguage=en&titles={titles}{more}"
                )
                answer.raise_for_status()
                body = answer.json()
                for page in body["query"]["pages"]:
                    meta = page.get("imageinfo", [{}])[0].get("extmetadata", {})
                    plain = {k: " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(v["value"]))).split()) for k, v in meta.items()}
                    row = found.setdefault(page["title"].removeprefix("File:"), {})
                    row.update({k: plain[k][:600] for k in ("ObjectName", "ImageDescription", "DateTimeOriginal", "GPSLatitude", "GPSLongitude") if plain.get(k)})
                    row.setdefault("categories", []).extend(c["title"].removeprefix("Category:") for c in page.get("categories", []))
                more = "".join(f"&{k}={quote(str(v))}" for k, v in body["continue"].items()) if "continue" in body else None
    return {k: "; ".join(f"{a}: {', '.join(b) if isinstance(b, list) else b}" for a, b in v.items()) for k, v in found.items()}


def build(tool: str, run: Path, handoff: Path, group: int, columns: int, round_: str | None) -> dict:
    out = handoff.parent / f"{handoff.name}-packets"
    out.mkdir(exist_ok=True)
    asked = [(m.parent.name, line) for m in sorted(handoff.glob("*/MANIFEST.jsonl")) for line in rows(m)]
    batches, made = sorted({b for b, _ in asked}), {}
    for number, start in enumerate(range(0, len(batches), group), 1):
        packet, mine = f"p{number:03d}", [(b, q) for b, q in asked if b in batches[start : start + group]]
        scratch = handoff.parent / f"{handoff.name}-scratch" / packet
        scratch.mkdir(parents=True, exist_ok=True)
        texts = [(handoff / q["prompt_path"]).read_text(encoding="utf-8").replace(q["label"], "<site_id>").splitlines() for _, q in mine]
        shared = [x for x in texts[0] if len(x) > 60 and all(x in t for t in texts[1:])] if len(texts) > 1 else []
        stage = mine[0][1]["stage"]
        parts = [HEAD.format(packet=packet, stage=stage, role=ROLE[stage], n=len(mine), py=PY, scratch=scratch.as_posix(), me=Path(__file__).as_posix(),
                             tool=tool, run=run.as_posix(), handoff=handoff.as_posix(), round=f" --round {round_}" if round_ else ""), "THE RULES", *shared]
        shown = 0
        single = [(i, m) for i, lines in enumerate(texts, 1) if (m := ONE_PICTURE.search("\n".join(lines)))]
        pages = file_pages([commons_name(m.group(2)) for _, m in single]) if single else {}
        if single:
            parts.append("You are the second, independent look: decide from the picture and the page before you weigh what the earlier check said, and refute it where you can."
                         " The Commons file page was read for you and stands at the end of each question; it counts as opened, name its address in \"basis\"."
                         " Here you may look at up to ten pages for the whole file (the site's cached article, a page that names the place), where file page and picture leave it open.")
            parts.append("THE SHEETS of this packet (a tile's label Q7 = question 7):")
            for at in range(0, len(single), columns * columns):
                some, target = single[at : at + columns * columns], out / f"{packet}-all-{at // (columns * columns) + 1}.jpg"
                sheet([(f"Q{i}", handoff / m.group(1)) for i, m in some], columns, target)
                parts.append(f"  {target.as_posix()}  (Q{some[0][0]} to Q{some[-1][0]})")
            shown = len(single)
            for i, m in single:
                name = commons_name(m.group(2)).replace("_", " ")
                texts[i - 1].append(f"The Commons file page (https://commons.wikimedia.org/wiki/File:{quote(name.replace(' ', '_'))}) says, read for you: {pages[name]}")
        for i, ((_, q), lines) in enumerate(zip(mine, texts, strict=True), 1):
            found = [(label, handoff / file) for label, file in PICTURE.findall("\n".join(lines))]
            sheets, size = [], columns * columns
            for at in range(0, len(found), size):
                target = out / f"{packet}-{i:02d}-{at // size + 1}.jpg"
                sheet(found[at : at + size], columns, target)
                sheets.append(f"  {target.as_posix()}  ({found[at][0]} to {found[min(at + size, len(found)) - 1][0]})")
            shown += len(found)
            parts.append(f"\n########## QUESTION {i} of {len(mine)}: {q['label']}\n" + ("SHEETS\n" + "\n".join(sheets) + "\n" if sheets else "") + "\n".join(x for x in lines if x not in shared))
        (out / f"{packet}.txt").write_text("\n".join(parts), encoding="utf-8", newline="\n")
        (out / f"{packet}.json").write_text(json.dumps([[b, q["stage"], q["label"]] for b, q in mine]), encoding="utf-8")
        made[packet] = [len(mine), shown]
    return made


def each(tool: str, run: Path, handoff: Path, packet: str, recording: bool, round_: str | None) -> int:
    bad = 0
    for batch, stage, label in json.loads((handoff.parent / f"{handoff.name}-packets" / f"{packet}.json").read_text(encoding="utf-8")):
        source = handoff.parent / f"{handoff.name}-scratch" / packet / f"{label}.json"
        if not source.exists():
            print(f"{label}: no answer file")
            bad += 1
            continue
        if recording:
            args = [HANDOFF, "answer", "--dir", handoff.as_posix(), "--batch-id", batch, "--stage", stage, "--label", label, "--answered-by",
                    f"{handoff.name.rsplit('-', 1)[-1]}-{packet}", "--role", ROLE[stage], "--model", "claude-opus-5-6", "--text-file", source.as_posix()]
        else:
            args = [TOOL[tool], "check-answer", "--run-dir", run.as_posix(), "--handoff", handoff.as_posix(), "--batch-id", batch, "--label", label,
                    "--text-file", source.as_posix()]
            if tool == "roles":
                args += ["--stage", stage, *(["--round", round_] if round_ else [])]
        done = subprocess.run([PY, "-X", "utf8", *args], capture_output=True, text=True, encoding="utf-8")
        if done.returncode:
            bad += 1
            said = " ".join(x for x in (done.stdout + done.stderr).splitlines() if "Logging configured" not in x)
            print(f"{label}: PROBLEM {' '.join(said.split())[-600:]}")
    print(f"{bad} not {'recorded' if recording else 'ok'}" if bad else f"all {'recorded' if recording else 'ok'}")
    return 1 if bad else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("build", "check", "record"))
    parser.add_argument("--tool", required=True, choices=sorted(TOOL))
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--handoff", type=Path, required=True)
    parser.add_argument("--group", type=int, default=3)
    parser.add_argument("--columns", type=int, default=3)
    parser.add_argument("--packet")
    parser.add_argument("--round")
    args = parser.parse_args()
    if args.command == "build":
        print(json.dumps(build(args.tool, args.run_dir, args.handoff, args.group, args.columns, args.round)))
        return 0
    return each(args.tool, args.run_dir, args.handoff, args.packet, args.command == "record", args.round)


if __name__ == "__main__":
    raise SystemExit(main())
