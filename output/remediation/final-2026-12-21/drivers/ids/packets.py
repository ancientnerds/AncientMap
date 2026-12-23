"""The question of lane ids in packets (owner decision D165): the items and pages it turns on, in one file.

    T=output/remediation/final-2026-12-21/drivers/ids/packets.py; H=output/remediation/handoff/ids-web-r2x
    $PY $T pages  --handoff $H --round r2                 # items into the entity delta, pages through the page server
    $PY $T build  --handoff $H --round r2 --group 4       # $H-packets/pNNN.txt
    $PY $T check  --handoff $H --round r2 --packet p001
    $PY $T record --handoff $H --round r2 --packet p001

The items stand as facts (label, description, class, distance, articles), never as a verdict; what another lane or the
review concluded is not shown. The import checks every quote on its live page, as always.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import textwrap
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
import opus_handoff as OH  # noqa: E402
import web_store as WS  # noqa: E402
from identity import common as IC  # noqa: E402
from identity import entities as IE  # noqa: E402
from identity import ids as ID  # noqa: E402

PY = "./.venv/Scripts/python.exe"
CLI, HANDOFF = "scripts/remediation/identity/run.py", "scripts/remediation/opus_handoff.py"
RUN_DIR = Path("output/remediation/final-2026-10-08/identity")
DECISIONS = RUN_DIR / "retarget/retarget-web/DECISIONS.jsonl"
MAX_ITEMS, MAX_PAGES = 8, 4
HEAD = """You are agent {packet} of the identity pass of the Ancient Nerds final repair (lane ids, role {role}; owner decision D165: sparing, but strict). You answer {n} questions, each about another curated site of the map, each on its own.
Everything you need is in this file: first THE QUESTION AND ITS RULES (the same for all), then per site the RECORD, the ITEMS (Wikidata items the record carries or a machine found near the point or with a like name: facts, never an answer) and PAGES (the text of the pages around them). Read no other file of the repository.
How you work:
- Decide from RECORD, ITEMS and PAGES: which item is about EXACTLY this site - not the town, municipality, region, park, larger complex, a part of it, a class of monuments, a namesake? The item must be the site itself; its class and description usually say it. The record's current item or article may be the right one.
- Quotes: an item is quoted from its JSON page https://www.wikidata.org/wiki/Special:EntityData/<QID>.json - a label or description exactly as ITEMS prints it between the quotation marks. A page is quoted character for character from PAGES. At least one quote is a phrase, not the bare name.
- Before a NONE, and where the packet leaves a real doubt, open pages, all sites together in at most four calls: {py} -X utf8 scripts/remediation/web_store.py batch <<'E' (one line per page: --url '<url>' --find '<words>' '<other words>' --max 1200), then E. At most 20 pages in all; at most 5 WebSearch calls in all. This replaces "search before you say NONE" and "no cap on requests". A throttled or refused page is never a finding.
- A wrong item is worse than none. A NONE deletes the links the record carries: an item that is about this site and cannot be placed is UNPLACED.
STEPS (from C:/PythonProjects/AncientMap)
1. With one Python script write every answer, only its JSON object, to {scratch}/<site_id>.json
2. {py} -X utf8 {tool} check --handoff {handoff} --round {round} --packet {packet}
3. Correct the shape it names, never the finding, then {py} -X utf8 {tool} record --handoff {handoff} --round {round} --packet {packet}
Then report how many ITEM, UNPLACED and NONE you recorded.
"""


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def questions(handoff: Path) -> list[dict]:
    out = []
    for manifest in sorted(handoff.glob("*/MANIFEST.jsonl")):
        for line in rows(manifest):
            text = (handoff / line["prompt_path"]).read_text(encoding="utf-8")
            out.append({"batch": manifest.parent.name, "label": line["label"], "text": text})
    return out


def parts(text: str) -> dict:
    record = text[text.index("THE RECORD") : text.index("LEADS A MACHINE")] if "LEADS A MACHINE" in text else text[text.index("THE RECORD") : text.index("THE QUESTION")]
    leads = re.findall(r"^  - (Q\d+)", text[text.index("LEADS A MACHINE") : text.index("THE QUESTION")], re.M) if "LEADS A MACHINE" in text else []
    held = lambda key: (re.search(rf"^  {key}:\s+(.*)$", record, re.M) or [None, ""])[1]  # noqa: E731
    point = re.search(r"point:\s+(-?[\d.]+), (-?[\d.]+)", record)
    return {"record": record.rstrip(), "leads": leads, "current": (re.match(r"Q\d+", held("Wikidata")) or [None])[0],
            "article": (re.search(r"\((https://en\.wikipedia\.org/wiki/[^)\s]+(?:\([^)]*\))?[^)\s]*)\)\s*$", held("Wikipedia")) or [None, None])[1],
            "source": held("source_url") if held("source_url").startswith("http") else None, "name": held("name"),
            "point": None if point is None else (float(point[1]), float(point[2])), "rules": text[text.index("THE QUESTION") :]}


def own_items() -> dict[str, str]:
    """The item a D13 reader named as the record's own: one more item to look at, never shown as a verdict."""
    found = {}
    for d in rows(DECISIONS):
        named = re.search(r"own item: (Q\d+)", (d.get("data") or {}).get("why") or "")
        if named:
            found[d["site_id"]] = named[1]
    return found


def store_of() -> IE.EntityStore:
    main = IC.main_checkout()
    return IE.EntityStore(IC.harvest_dir(main), IE.delta_dir(IC.run_dir(main)))


def items_of(p: dict, own: str | None) -> list[str]:
    return list(dict.fromkeys(q for q in (p["current"], own, *p["leads"]) if q))[:MAX_ITEMS]


def distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    la, lb = math.radians(a[0]), math.radians(b[0])
    h = math.sin((lb - la) / 2) ** 2 + math.cos(la) * math.cos(lb) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    return 12742000 * math.asin(math.sqrt(h))


def shown(qid: str, entity: dict | None, store: IE.EntityStore, point: tuple | None, current: bool) -> str:
    tag = f"  {qid}{' (the record carries it)' if current else ''}"
    if entity is None:
        return f"{tag}: not readable today"
    labels, texts, links = entity.get("labels") or {}, entity.get("descriptions") or {}, entity.get("sitelinks") or {}
    label = [f'{k} "{labels[k]["value"]}"' for k in (["en", "mul"] + [k for k in labels if k not in ("en", "mul")]) if k in labels][:4]
    text = [f'{k} "{texts[k]["value"]}"' for k in (["en"] + [k for k in texts if k != "en"]) if k in texts][:3]
    alias = [a["value"] for v in (entity.get("aliases") or {}).values() for a in v][:5]
    where = ""
    claims = (entity.get("claims") or {}).get("P625") or []
    value = ((claims[0].get("mainsnak") or {}).get("datavalue") or {}).get("value") if claims else None
    if value and point:
        where = f"; {value['latitude']:.5f}, {value['longitude']:.5f} = {distance(point, (value['latitude'], value['longitude'])):,.0f} m from the point"
    wiki = [f"{k[:-4]}: {v['title']}" for k, v in sorted(links.items(), key=lambda kv: kv[0] != "enwiki") if k.endswith("wiki") and k not in ("commonswiki", "specieswiki")]
    kind = ", ".join(store.class_label(c) for c in IE.instance_of(entity)[:4])
    return (f"{tag}: label {', '.join(label) or 'none'}; description {', '.join(text) or 'none'}; class: {kind or 'none'}{where or '; no coordinates'}"
            f"; articles: {'; '.join(wiki[:4]) or 'none'}{f' (+{len(wiki) - 4})' if len(wiki) > 4 else ''}{'; also ' + ', '.join(alias) if alias else ''}")


def pages_of(p: dict, items: list[tuple[str, dict | None]]) -> list[tuple[str, int]]:
    """The record's article and source, then the best article of each other item near the point: `(url, characters)`."""
    out = [(u, 1500) for u in (p["article"], p["source"]) if u]
    for qid, entity in items:
        links = (entity or {}).get("sitelinks") or {}
        wiki = [k for k in links if k.endswith("wiki") and k not in ("commonswiki", "specieswiki")]
        if qid == p["current"] or not wiki:
            continue
        key = "enwiki" if "enwiki" in links else sorted(wiki)[0]
        out.append((f"https://{key[:-4].replace('_', '-')}.wikipedia.org/wiki/" + quote(links[key]["title"].replace(" ", "_"), safe="_(),'"), 700))
    seen, kept = set(), []
    for url, size in out:
        if WS.page_url(url) not in seen:
            seen.add(WS.page_url(url))
            kept.append((url, size))
    return kept[: MAX_PAGES + 1]


def pages(handoff: Path) -> dict:
    asked, own = [(q["label"], parts(q["text"])) for q in questions(handoff)], own_items()
    main = IC.main_checkout()
    wanted = {i for sid, p in asked for i in items_of(p, own.get(sid))}
    fetched = IE.fetch_delta(wanted, IC.harvest_dir(main), IE.delta_dir(IC.run_dir(main)))
    store, client = store_of(), WS.StoreClient()

    def one(entry: tuple[str, dict]) -> dict:
        sid, p = entry
        got = []
        for url, size in pages_of(p, [(q, store.get(q)[0]) for q in items_of(p, own.get(sid))]):
            try:
                text = WS.read(url, client).text
            except Exception as exc:  # noqa: BLE001 - a page that cannot be read is left out, and named
                got.append({"url": url, "problem": f"{type(exc).__name__}: {str(exc)[:120]}"})
                continue
            text = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()
            short = re.split(r"[,(]", p["name"])[0].strip()
            more, _ = WS.passages(text[size:], [short], 500) if len(text) > size and short else ([], None)
            got.append({"url": url, "text": text[:size] + "".join(f"\n[... at {size + at}] {found[:600]}" for at, found in more[:2])})
        return {"site_id": sid, "pages": got}

    with ThreadPoolExecutor(6) as pool:
        done = list(pool.map(one, asked))
    out = handoff.parent / f"{handoff.name}-packets"
    out.mkdir(exist_ok=True)
    (out / "PAGES.jsonl").write_text("".join(json.dumps(d, ensure_ascii=False) + "\n" for d in done), encoding="utf-8")
    return {"sites": len(done), "items": len(wanted), **fetched, "pages": sum("text" in p for d in done for p in d["pages"]),
            "not_read": sum("problem" in p for d in done for p in d["pages"])}


def wrapped(text: str) -> str:
    return "\n".join(x for line in text.splitlines() for x in (textwrap.wrap(line, 1000, break_long_words=False, break_on_hyphens=False) or [""]))


def build(handoff: Path, round_: str, group: int) -> dict:
    out, scratch_root = handoff.parent / f"{handoff.name}-packets", handoff.parent / f"{handoff.name}-scratch"
    held, own, store = {d["site_id"]: d for d in rows(out / "PAGES.jsonl")}, own_items(), store_of()
    asked = questions(handoff)
    batches = sorted({q["batch"] for q in asked})
    made = {}
    for number, start in enumerate(range(0, len(batches), group), 1):
        packet, chosen = f"p{number:03d}", set(batches[start : start + group])
        mine = [q for q in asked if q["batch"] in chosen]
        scratch = scratch_root / packet
        scratch.mkdir(parents=True, exist_ok=True)
        rules = {parts(q["text"])["rules"].replace(q["label"], "<site_id>") for q in mine}
        assert len(rules) == 1, "the rules differ between the questions of one packet"
        text = [HEAD.format(packet=packet, role=ID.spec(stage_of(handoff)).role, n=len(mine), py=PY, scratch=scratch.relative_to(".").as_posix(), handoff=handoff.as_posix(), round=round_,
                            tool=Path(__file__).resolve().relative_to(ROOT).as_posix()), rules.pop()]
        for i, q in enumerate(mine, 1):
            p = parts(q["text"])
            text.append(f"\n########## SITE {i} of {len(mine)}: {q['label']}\n{p['record']}\n\nITEMS")
            text += [shown(x, store.get(x)[0], store, p["point"], x == p["current"]) for x in items_of(p, own.get(q["label"]))] or ["  none found"]
            text.append("\nPAGES")
            text += [f"--- {x['url']}\n{wrapped(x['text'])}" if "text" in x else f"--- {x['url']}: not readable today" for x in held[q["label"]]["pages"]]
        (out / f"{packet}.txt").write_text("\n".join(text), encoding="utf-8", newline="\n")
        (out / f"{packet}.json").write_text(json.dumps([[q["batch"], q["label"]] for q in mine]), encoding="utf-8")
        made[packet] = [len(mine), sum(map(len, text))]
    return made


def stage_of(handoff: Path) -> str:
    """The stage the handoff asks (`ids-web`, `ids-confirm`, `ids-settle`); its role follows from it."""
    stages = {line["stage"] for line in OH.manifest(handoff)}
    assert len(stages) == 1, f"{handoff} asks {sorted(stages)}"
    return stages.pop()


def each(handoff: Path, round_: str, packet: str, recording: bool) -> int:
    index, scratch = handoff.parent / f"{handoff.name}-packets" / f"{packet}.json", handoff.parent / f"{handoff.name}-scratch" / packet
    bad, stage = 0, stage_of(handoff)
    for batch, label in json.loads(index.read_text(encoding="utf-8")):
        source = scratch / f"{label}.json"
        if not source.exists():
            print(f"{label}: NO ANSWER FILE")
            bad += 1
            continue
        args = ([HANDOFF, "answer", "--dir", handoff.as_posix(), "--batch-id", batch, "--stage", stage, "--label", label, "--answered-by", f"{round_}-{packet}",
                 "--role", ID.spec(stage).role, "--model", "claude-opus-5-6", "--text-file", source.as_posix()] if recording else
                [CLI, "--lane", "ids", "check-answer", "--stage", stage, "--round", round_, "--batch-id", batch, "--label", label, "--text-file", source.as_posix()])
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
    parser.add_argument("--handoff", type=Path, required=True)
    parser.add_argument("--round", required=True)
    parser.add_argument("--group", type=int, default=4)
    parser.add_argument("--packet")
    args = parser.parse_args()
    if args.command == "pages":
        print(json.dumps(pages(args.handoff)))
        return 0
    if args.command == "build":
        print(json.dumps(build(args.handoff, args.round, args.group)))
        return 0
    return each(args.handoff, args.round, args.packet, args.command == "record")


if __name__ == "__main__":
    raise SystemExit(main())
