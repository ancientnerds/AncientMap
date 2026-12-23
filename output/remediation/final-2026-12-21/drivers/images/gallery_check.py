"""Pictures a merge moved into another record's gallery: do they show that place? Two readers, and only a twice-given no hides one.

    A=output/remediation/final-2026-12-21/drivers/images/gallery_check.py
    $PY $A build  --stamp 2026-12-22m_mechanical-dup-merge-move --run-dir S --handoff H     # H-first-packets/, H-second-packets/
    $PY $A build  --sites SITES.txt --run-dir S --handoff H     # instead: the whole gallery of entries set from a modern town to their ancient site
    $PY $A build  ... --first-only                              # large sets: the second reader sees only the places where the first named a picture
    $PY $A second --run-dir S --handoff H                       # after the first reading is recorded: H-second-packets of those places
    $PY $A check  --run-dir S --handoff H --packet first-p01
    $PY $A record --run-dir S --handoff H --packet first-p01
    $PY $A plan   --run-dir S --handoff H                                                   # S/chunks/chunk-001 of the shared image writer

S is `served_image/gallery-<date>...`; the pictures come from the offsite copy (`refresh` of env.sh fetches the moved ones first).
A main picture is not asked here: `served_image/run.py` judges those. The write is `gallery_audit/chunk_writer.py`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT), str(Path(__file__).resolve().parent)]
import opus_handoff as OH  # noqa: E402
import sheets  # noqa: E402
from gallery_audit import chunk_writer as CW  # noqa: E402

PY = "./.venv/Scripts/python.exe"
OFFSITE = Path("C:/PythonProjects/AncientMap-Offsite/images/wiki")
STAGE, ROLE, READINGS = "gallery-check", "image_adversarial", ("first", "second")
SQL = """SELECT json_build_object('id', w.id, 'site_id', w.site_id, 'name', u.name, 'country', u.country, 'type', u.site_type, 'lat', u.lat, 'lon', u.lon,
 'text', left(u.description, 400), 'filename', w.filename, 'page', w.commons_page_url)
 FROM remediation_change_log l JOIN wiki_images w ON w.id::text = l.row_pk JOIN unified_sites u ON u.id = w.site_id
 WHERE l.run_stamp = '{stamp}' AND l.table_name = 'wiki_images' AND l.column_name = 'site_id' AND NOT w.is_excluded AND NOT w.is_hero
 ORDER BY u.name, w.id;"""
SITES_SQL = """SELECT json_build_object('id', w.id, 'site_id', w.site_id, 'name', u.name, 'country', u.country, 'type', u.site_type, 'lat', u.lat, 'lon', u.lon,
 'text', left(u.description, 400), 'filename', w.filename, 'page', w.commons_page_url)
 FROM wiki_images w JOIN unified_sites u ON u.id = w.site_id
 WHERE w.site_id::text IN ({sites}) AND u.source_id = 'ancient_nerds' AND NOT w.is_excluded AND NOT w.is_hero
 ORDER BY u.name, w.id;"""
#: Why the pictures are asked: the first line of the rules, and the note of the write.
MERGED = ("Two records of the place were merged and these pictures came along.", "came with a merge")
MOVED = ("The entry was corrected since (its point, its link or its name); the gallery was collected before that, perhaps for a modern town or another place.", "was collected before the entry was corrected")
UNREAD = ("The gallery was collected by a program from the encyclopedia article and never looked at.", "was collected by a program and never looked at")
RULES = """You read the gallery of one place of a map of ancient sites. {why}
A picture BELONGS when it shows this ancient place: its remains, its excavation, a find or an inscription from it, a plan, map or reconstruction of it, the hill or ground its remains lie on, or a monument the ancient place is known for.
It does NOT belong when it shows only the modern town or its hotels, stations and people, a country house, an animal or plant, a vehicle, a portrait, a map of a wide region, or another ancient place.
A doubt that stays counts as belongs: nothing is hidden on a guess. The file name is a hint, the picture decides.
Answer with only this JSON object, naming every picture that does not belong and none else:
{"site_id": "<site_id>", "out": [{"picture": "T1", "shows": "what the picture shows instead"}]}"""


def ask(sql: str) -> list[dict]:
    done = subprocess.run(["ssh", "ancientnerds", "docker exec -i ancient_nerds_db psql -U ancient_map -d ancient_map -X -A -t -v ON_ERROR_STOP=1"],
                          input=sql, capture_output=True, text=True, encoding="utf-8", check=True)
    return [json.loads(x) for x in done.stdout.splitlines() if x.strip()]


def names(handoff: Path, packet: str) -> tuple[Path, Path]:
    return handoff.parent / f"{handoff.name}-packets", handoff.parent / f"{handoff.name}-scratch" / packet


def build(stamp: str | None, listed: Path | None, run: Path, handoff: Path, per_packet: int, readings: tuple[str, ...], unread: bool) -> dict:
    if (stamp is None) == (listed is None):
        raise SystemExit("build takes --stamp or --sites, one of them")
    if listed:
        quoted = ", ".join(f"'{sid}'" for sid in listed.read_text(encoding="utf-8").split())
        found, why = ask(SITES_SQL.format(sites=quoted)), UNREAD if unread else MOVED
    else:
        found, why = ask(SQL.format(stamp=stamp)), MERGED
    run.mkdir(parents=True, exist_ok=True)
    (run / "WHY.txt").write_text("\n".join(why), encoding="utf-8", newline="\n")
    (run / "PICTURES.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in found), encoding="utf-8", newline="\n")
    return packets(pictures(run), run, handoff, per_packet, readings)


def packets(sites: dict[str, list[dict]], run: Path, handoff: Path, per_packet: int, readings: tuple[str, ...]) -> dict:
    rules = RULES.replace("{why}", (run / "WHY.txt").read_text(encoding="utf-8").split("\n")[0])
    groups: list[list[str]] = [[]]
    for sid in sites:
        if groups[-1] and sum(len(sites[s]) for s in groups[-1]) + len(sites[sid]) > per_packet:
            groups.append([])
        groups[-1].append(sid)
    out, _ = names(handoff, "")
    out.mkdir(parents=True, exist_ok=True)
    made = {}
    for reading in readings:
        for number, members in enumerate(groups, 1):
            packet = f"{reading}-p{number:02d}"
            scratch = names(handoff, packet)[1]
            scratch.mkdir(parents=True, exist_ok=True)
            parts = [f"You are picture reader {packet} (role {ROLE}). You answer {len(members)} questions, each about another place, each on its own.\n"
                     "THE RULES\n" + rules + "\nHOW: open the sheets with the Read tool, several per call; each tile carries its label. Then with one Python script write "
                     f"every answer to {scratch.as_posix()}/<site_id>.json, run `{PY} -X utf8 {Path(__file__).relative_to(ROOT).as_posix()} check --run-dir {run.as_posix()} "
                     f"--handoff {handoff.as_posix()} --packet {packet}`, correct the shape it names, never the finding, and run the same with `record` for `check`. "
                     "No web, no other file. Report in one or two lines."]
            for i, sid in enumerate(members, 1):
                first = sites[sid][0]
                lines = [f"{at}: {row['filename']}" for at, row in ((f"T{n}", r) for n, r in enumerate(sites[sid], 1))]
                question = (f"{rules}\n\nTHE PLACE\nsite_id {sid}\n{first['name']}, {first['country']} ({first['type']}), {first['lat']:.4f}, {first['lon']:.4f}\n{first['text']}\n"
                            f"THE PICTURES (reading {reading})\n" + "\n".join(lines))
                OH.export(handoff, batch_id=packet, stage=STAGE, label=sid, field=None, prompt=question)
                shown = []
                for at in range(0, len(lines), 9):
                    target = out / f"{sid[:8]}-{at // 9 + 1}.jpg"
                    if not target.exists():
                        sheets.sheet([(f"T{at + n + 1}", OFFSITE / sid[:8] / r["filename"]) for n, r in enumerate(sites[sid][at : at + 9])], 3, target)
                    shown.append(f"  {target.as_posix()}")
                parts.append(f"\n########## QUESTION {i} of {len(members)}: {sid}\nSHEETS\n" + "\n".join(shown) + question[len(rules):])
            (out / f"{packet}.txt").write_text("\n".join(parts) + "\n", encoding="utf-8", newline="\n")
            made[packet] = [len(members), sum(len(sites[s]) for s in members)]
    return made


def answers(handoff: Path, sites: dict[str, list[dict]]) -> tuple[dict, dict, dict]:
    said: dict[str, dict[str, dict[int, str]]] = defaultdict(dict)
    who: dict[tuple[str, str], OH.Answer] = {}
    asked: dict[tuple[str, str], str] = {}
    for line in OH.manifest(handoff):
        reading, sid = line["batch_id"].split("-")[0], line["label"]
        prompt = (handoff / line["prompt_path"]).read_text(encoding="utf-8")
        answer = OH.read_answer(handoff, batch_id=line["batch_id"], stage=STAGE, label=sid, prompt=prompt)
        asked[sid, reading] = line["batch_id"]
        said[sid][reading], who[sid, reading] = parsed(answer.text, sid, len(sites[sid])), answer
    return said, who, asked


def second(run: Path, handoff: Path, per_packet: int) -> dict:
    sites = pictures(run)
    said, _, _ = answers(handoff, sites)
    if missing := [sid for sid in sites if READINGS[0] not in said[sid]]:
        raise SystemExit(f"the first reading is not complete: {len(missing)} places, {missing[0]} first")
    return packets({sid: rows for sid, rows in sites.items() if said[sid][READINGS[0]]}, run, handoff, per_packet, READINGS[1:])


def pictures(run: Path) -> dict[str, list[dict]]:
    sites = defaultdict(list)
    for row in sheets.rows(run / "PICTURES.jsonl"):
        sites[row["site_id"]].append(row)
    return sites


def parsed(text: str, sid: str, amount: int) -> dict[int, str]:
    data = json.loads(text)
    if set(data) != {"site_id", "out"} or data["site_id"] != sid:
        raise ValueError("the answer holds exactly site_id (this question's) and out")
    out = {}
    for row in data["out"]:
        if set(row) != {"picture", "shows"} or not str(row["shows"]).strip():
            raise ValueError(f"{row}: exactly picture and shows, both filled")
        at = int(row["picture"].removeprefix("T"))
        if not 1 <= at <= amount or at in out:
            raise ValueError(f"{row['picture']} is no picture of this question, or named twice")
        out[at] = row["shows"]
    return out


def each(run: Path, handoff: Path, packet: str, recording: bool) -> int:
    sites, bad = pictures(run), 0
    for _, sid in OH.read_manifest(handoff, packet):
        source = names(handoff, packet)[1] / f"{sid}.json"
        try:
            parsed(source.read_text(encoding="utf-8"), sid, len(sites[sid]))
        except (OSError, ValueError) as exc:
            bad += 1
            print(f"{sid}: PROBLEM {exc}")
            continue
        if recording:
            done = subprocess.run([PY, "-X", "utf8", sheets.HANDOFF, "answer", "--dir", handoff.as_posix(), "--batch-id", packet, "--stage", STAGE, "--label", sid,
                                   "--answered-by", f"gallery-{packet}", "--role", ROLE, "--model", "claude-opus-5-6", "--text-file", source.as_posix()],
                                  capture_output=True, text=True, encoding="utf-8")
            if done.returncode:
                bad += 1
                print(f"{sid}: PROBLEM {(done.stdout + done.stderr)[-500:]}")
    print(f"{bad} with a problem" if bad else f"all {'recorded' if recording else 'ok'}")
    return 1 if bad else 0


def plan(run: Path, handoff: Path, hold: set[str]) -> dict:
    sites, why = pictures(run), (run / "WHY.txt").read_text(encoding="utf-8").split("\n")[1]
    said, who, asked = answers(handoff, sites)
    changes, split = [], []
    for sid, rows in sites.items():
        if said[sid] == {READINGS[0]: {}} or sid in hold:
            continue  # the first reader found nothing to object to: no second question was asked; or the orchestrator holds the place
        first, second = (said[sid][r] for r in READINGS)
        for at, row in enumerate(rows, 1):
            if at in first and at in second:
                proof = [{"source": f"{handoff.name}/{OH.answer_relpath(asked[sid, r], STAGE, sid)}", "answered_by": who[sid, r].answered_by, "model": who[sid, r].model, "file": row["filename"], "shows": said[sid][r][at]} for r in READINGS]
                changes.append(CW.Change("wiki_images", "is_excluded", str(row["id"]), sid, "false", "true", "gallery-not-this-site",
                                         f"row {row['id']} {why} and is not a picture of this site: two answers say so", proof))
            elif at in first or at in second:
                split.append({"site_id": sid, "id": row["id"], "file": row["filename"], "said": first.get(at) or second.get(at)})
    lane = CW.Lane("served-image", "WD2/gallery-check", f"served-image-{run.name.removeprefix('gallery-')}-gallery", "authoritative", "gallery check")
    CW.emit_chunks(run / "chunks", CW.chunk_changes(lane, changes))
    (run / "SPLIT.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in split), encoding="utf-8", newline="\n")
    return {"hidden": len(changes), "sites": len({c.site_id for c in changes}), "one_of_two_said_no": len(split), "stamp": lane.stamp}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("build", "second", "check", "record", "plan"))
    parser.add_argument("--stamp")
    parser.add_argument("--sites", type=Path)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--handoff", type=Path, required=True)
    parser.add_argument("--per-packet", type=int, default=90)
    parser.add_argument("--packet")
    parser.add_argument("--first-only", action="store_true")
    parser.add_argument("--hold", default="", help="with plan: full site ids, comma separated, whose gallery stays as it is (NOTES.md says why)")
    parser.add_argument("--unread", action="store_true", help="with --sites: galleries nobody read, of entries that never changed")
    args = parser.parse_args()
    if args.command == "build":
        print(json.dumps(build(args.stamp, args.sites, args.run_dir, args.handoff, args.per_packet, READINGS[:1] if args.first_only else READINGS, args.unread)))
        return 0
    if args.command == "second":
        print(json.dumps(second(args.run_dir, args.handoff, args.per_packet)))
        return 0
    if args.command == "plan":
        print(json.dumps(plan(args.run_dir, args.handoff, set(args.hold.split(",")))))
        return 0
    return each(args.run_dir, args.handoff, args.packet, args.command == "record")


if __name__ == "__main__":
    raise SystemExit(main())
