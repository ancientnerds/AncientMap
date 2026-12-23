"""Other names that belong to another place or thing: a second, independent check of what the looks reported.

    $PY $N build  --handoff H --snapshot S [--group 40]          # every open `name` finding of the second look; H-packets/pNNN.txt
    $PY $N check  --handoff H --snapshot S --packet pNNN         # H-scratch/pNNN/answers.json
    $PY $N record --handoff H --snapshot S --packet pNNN --answered-by pNNN --model claude-opus-5-6
    $PY $N import --handoff H --out LIST.json                    # [{site_id, names, quote, source}] for stale_names.py plan --listed
    $PY $N build  --handoff H --snapshot S --fresh BEFORE        # names that came since the snapshot BEFORE (a backfill), nobody
                                                                 # has read them: two rounds H, then
    $PY $N both   --lists A.json B.json --out LIST.json          # the names both rounds call foreign, with the quote of A

A finding is the first look, this answer the second: only a name both call foreign leaves the site. A modern town on the
spot of the ancient one, and what another language calls the place, are names of it and stay.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
import goal_status as GS  # noqa: E402
import opus_handoff as OH  # noqa: E402
import roles as RO  # noqa: E402
import web_store as WS  # noqa: E402
from identity import common  # noqa: E402
from opus_audit import quotes as Q  # noqa: E402

STAGE, ROLE, PROMPT_ID = "other-names", "web_verifier", "other-names-v1"
HERE = ROOT / "output/remediation/final-2026-12-21"
RULES = """You are agent {packet} of the Ancient Nerds name check (role {role}). {n} sites. Each lists its other names; the site page prints them and the search finds the site by them. {first} Decide for every site, with fresh eyes, which of its listed names must go.

REMOVE a name when it names another thing: another ancient site, a village or parish that lies beside the place (not on it), a district or municipality, a person, a god, an object found there, a period, or when it is only a word of a kind ("archaeological site", "Roman theatre" for a named one).
KEEP a name when it is this place in any language, spelling or time: the modern town that stands on the ancient one (Solin for Salona), the ancient name of the modern place, an official register title, an older or doubtful name a source uses for it.
When the first reader is wrong, or you cannot prove it, remove nothing. Look at the whole list: other foreign names of the same kind go as well.

A removal needs a QUOTE from a page that shows what the name really stands for, copied exactly, at least 8 characters. Read pages with one or two calls, at most {calls} pages for this file:
   {py} -X utf8 scripts/remediation/web_store.py batch <<'E'
   --url 'https://...' --find 'WORDS' --max 700
   E
   No WebSearch, no search page of any site.

ANSWER: one JSON list with one object per site, in the order of the file:
[{{"site_id": "...", "remove": ["Lezhë District"], "why": "a district of 479 km2, not the ancient town", "quote": "...", "source": "https://..."}},
 {{"site_id": "...", "remove": [], "why": "Solin is the town on the spot"}}]
Names in "remove" exactly as listed. One quote per site is enough when the names are of one kind.

STEPS (from C:/PythonProjects/AncientMap)
1. Write the whole list with one script to {scratch}/answers.json
2. {py} -X utf8 {me} check --handoff {handoff} --snapshot {snapshot} --packet {packet}
3. Mend what it names, then {py} -X utf8 {me} record --handoff {handoff} --snapshot {snapshot} --packet {packet} --answered-by {packet} --model claude-opus-5-6
Then end with one line: how many names go at how many sites, and anything the next step must know."""


REPORTED = "A first reader says that some of them belong to something else."
FRESH = "The names below came from the site's Wikidata item today and nobody has read them yet; most are right."


def rows(path: Path) -> list[dict]:
    return common.read_jsonl(path)


def build(handoff: Path, snapshot: Path, group: int, before: Path | None = None) -> dict:
    campaign = GS.read_campaign(HERE)
    closed = GS.closing_rows(campaign.ledger)
    live = {r["site_id"]: r for r in rows(snapshot)}
    listed, unheld = [], []
    if before:
        old = {r["site_id"]: set(r["aliases"]) for r in rows(before)}
        for sid, site in live.items():
            if new := [a for a in site["aliases"] if a != site["name"] and a not in old.get(sid, ())]:
                listed.append(({**site, "aliases": new}, {"detail": "none yet", "url": None}))
    reported = {} if before else GS.standing(campaign.review, campaign.second)
    for sid, found in reported.items():
        entry = found["aspects"].get("name")
        if entry is None or entry["status"] not in ("wrong", "unclear") or sid not in live:
            continue
        if (sid, "name") in closed and GS.moment(closed[sid, "name"]["at"]) > GS.moment(entry["at"]):
            continue
        site = live[sid]
        if not [a for a in site["aliases"] if a != site["name"]]:
            unheld.append(sid)  # the finding is about the site's own name: the names lane D23
            continue
        listed.append((site, entry))
    listed.sort(key=lambda x: (x[0]["country"] or "", x[0]["name"]))
    out, scratch_root = handoff.parent / f"{handoff.name}-packets", handoff.parent / f"{handoff.name}-scratch"
    out.mkdir(parents=True, exist_ok=True)
    for number, start in enumerate(range(0, len(listed), group), 1):
        packet, mine = f"p{number:03d}", listed[start : start + group]
        (scratch_root / packet).mkdir(parents=True, exist_ok=True)
        body = [RULES.format(packet=packet, role=ROLE, first=FRESH if before else REPORTED, n=len(mine), calls=len(mine), py="./.venv/Scripts/python.exe", handoff=handoff.as_posix(), snapshot=snapshot.as_posix(),
                             scratch=(scratch_root / packet).as_posix(), me=Path(__file__).resolve().relative_to(ROOT).as_posix())]  # fmt: skip
        for i, (site, entry) in enumerate(mine, 1):
            text = "\n".join([f"name: {site['name']}   country: {site['country']}   type: {site['site_type']}   point: {site['lat']:.4f}, {site['lon']:.4f}   source: {site['source_url']}",
                              "listed other names: " + " | ".join(a for a in site["aliases"] if a != site["name"]),
                              f"text: {(site['description'] or '')[:420]}", f"FIRST READER: {entry.get('detail')} (page: {entry.get('url')})"])  # fmt: skip
            OH.export(handoff, batch_id=packet, stage=STAGE, label=site["site_id"], field=None, prompt=f"{PROMPT_ID}\n{text}")
            body.append(f"\n##### SITE {i} of {len(mine)}: {site['site_id']}\n{text}")
        (out / f"{packet}.txt").write_text("\n".join(body), encoding="utf-8", newline="\n")
    return {"sites": len(listed), "packets": -(-len(listed) // group), "own_name": unheld}


def problems(handoff: Path, snapshot: Path, packet: str, answers: list) -> list[str]:
    asked = {label for (_, label) in OH.read_manifest(handoff, packet)}
    live = {r["site_id"]: r for r in rows(snapshot) if r["site_id"] in asked}
    given = {a.get("site_id"): a for a in answers}
    out = [f"{live[s]['name']} ({s}): no answer" for s in asked if s not in given] + [f"{s}: not of this packet" for s in given if s not in asked]
    client = WS.StoreClient()
    for sid, a in given.items():
        if sid not in asked:
            continue
        name = live[sid]["name"]
        if not isinstance(a.get("remove"), list) or not a.get("why"):
            out.append(f"{name}: needs remove (a list) and why")
            continue
        out += [f"{name}: {x!r} is not a listed name" for x in a["remove"] if x not in live[sid]["aliases"]]
        out += [f"{name}: {x!r} is the site's own name" for x in a["remove"] if x == name]
        if a["remove"]:
            quote = Q.normalise(str(a.get("quote") or ""))
            if len(quote) < 8 or not str(a.get("source") or "").startswith("http"):
                out.append(f"{name}: a removal needs a quote of 8 characters and its source")
            elif quote not in Q.normalise(WS.read(a["source"], client).text):
                out.append(f"{name}: the quote is not on {a['source']}")
    return out


def take_in(handoff: Path, target: Path) -> dict:
    listed, kept, waiting = [], [], 0
    for line in OH.manifest(handoff):
        if not (handoff / line["answer_path"]).exists():
            waiting += 1
            continue
        prompt = (handoff / line["prompt_path"]).read_text(encoding="utf-8")
        answer = OH.read_answer(handoff, batch_id=line["batch_id"], stage=STAGE, label=line["label"], prompt=prompt)
        if problem := RO.answer_problem(answer.answered_by, answer.model, answered_at=answer.answered_at):
            raise SystemExit(f"{line['label']}: {problem}")
        said = json.loads(answer.text)
        (listed if said["remove"] else kept).append({"site_id": line["label"], "names": said["remove"], "why": said["why"], "quote": said.get("quote"), "source": said.get("source"), "by": answer.answered_by})
    target.write_text(json.dumps({"remove": listed, "keep": kept}, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"sites": len(listed), "names": sum(len(x["names"]) for x in listed), "kept": len(kept), "waiting": waiting}


def both(lists: list[Path], target: Path) -> dict:
    """Only what two readers who did not know of each other call foreign leaves."""
    first, second = ({x["site_id"]: x for x in json.loads(p.read_text(encoding="utf-8"))["remove"]} for p in lists)
    agreed = [{**x, "names": names} for sid, x in first.items() if sid in second and (names := [n for n in x["names"] if n in second[sid]["names"]])]
    target.write_text(json.dumps({"remove": agreed, "keep": []}, ensure_ascii=False, indent=1), encoding="utf-8")
    said = [sum(len(x["names"]) for x in side.values()) for side in (first, second)]
    return {"sites": len(agreed), "names": sum(len(x["names"]) for x in agreed), "said": said}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("build", "check", "record", "import", "both"))
    parser.add_argument("--handoff", type=Path)
    parser.add_argument("--fresh", type=Path)
    parser.add_argument("--lists", type=Path, nargs=2)
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--group", type=int, default=40)
    parser.add_argument("--packet")
    parser.add_argument("--answered-by")
    parser.add_argument("--model")
    parser.add_argument("--out", type=Path)
    a = parser.parse_args()
    if a.command == "build":
        print(json.dumps(build(a.handoff, a.snapshot, a.group, a.fresh)))
    elif a.command == "both":
        print(json.dumps(both(a.lists, a.out)))
    elif a.command == "import":
        print(json.dumps(take_in(a.handoff, a.out)))
    else:
        answers = json.loads((a.handoff.parent / f"{a.handoff.name}-scratch" / a.packet / "answers.json").read_text(encoding="utf-8"))
        if found := problems(a.handoff, a.snapshot, a.packet, answers):
            print(json.dumps({"recorded": 0, "problems": found}, ensure_ascii=False, indent=1))
            return 1
        if a.command == "record":
            RO.require_model(ROLE, a.model)
            for answer in answers:
                OH.write_answer(a.handoff, batch_id=a.packet, stage=STAGE, label=answer["site_id"], text=json.dumps(answer, ensure_ascii=False, sort_keys=True),
                                answered_by=RO.answered_by(ROLE, a.answered_by), model=OH.ANSWER_MODELS[a.model])  # fmt: skip
        print(json.dumps({"ok": True, "sites": len(answers), "names": sum(len(x["remove"]) for x in answers), "recorded": len(answers) if a.command == "record" else 0}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
