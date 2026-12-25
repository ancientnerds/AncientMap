"""The owner list of the run of 2026-12-21 (German), from the ledger's `owner` rows and the hand-written part DECIDE.md.

    $PY output/remediation/final-2026-12-21/drivers/owner_list/build.py [--out output/remediation/OWNER_LIST_2026-12-21.md]

One line a site. What the readers found stays in their words (English). `DECIDE.md` (decisions with advice) and
`REMARKS.md` (remarks of the readers nobody has to act on) are written by hand; everything else is computed, so the list
can be built again after the last closing. A retired site leaves the list by itself.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
HERE = Path(__file__).resolve().parent
LEDGER = ROOT / "output/remediation/final-2026-12-21/LEDGER.jsonl"
SQL = "select json_build_object('id', id, 'name', name, 'country', coalesce(country, '-'), 'shown', scope_status is distinct from 'retired') from unified_sites where source_id = 'ancient_nerds'"
WHAT = {
    "identity": "Zuordnung", "location": "Punkt", "period": "Datierung", "site_type": "Typ", "name": "Name", "card": "Kartentext",
    "description": "Beschreibung", "picture": "Bild", "source_url": "Quellenlink", "scope": "Zeitrahmen", "duplicate": "Dublette",
    "language": "Kurze Beschreibung, zu der auch die anderen Sprachen nichts Belegtes ergänzen",
}  # fmt: skip
#: `{1a2b3c4d}` in the hand-written parts becomes the site's name with a link to its page.
PLACE = re.compile(r"\{([0-9a-f]{8})\}")
HEADER = re.compile(r"^## ([0-9a-f]{8}-[0-9a-f-]{27})\b(.*)$")


def rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def short(text: str, size: int = 330) -> str:
    text = " ".join(str(text).split()).replace("|", "/")
    if len(text) <= size:
        return text
    cut = text[:size]
    end = max(cut.rfind(". "), cut.rfind("; "))
    return cut[: end + 1] if end > size // 2 else cut[: cut.rfind(" ")] + " ..."


def curated_sites() -> dict[str, dict]:
    done = subprocess.run(
        ["ssh", "ancientnerds", "docker exec -i ancient_nerds_db psql -U ancient_map -d ancient_map -X -A -t"],
        input=SQL, capture_output=True, text=True, encoding="utf-8", check=True,
    )  # fmt: skip
    return {r["id"]: r for r in map(json.loads, done.stdout.splitlines())}


def page_urls() -> dict[str, str]:
    asked = urllib.request.Request("https://ancientnerds.com/sitemap-sites.xml", headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(asked, timeout=60) as answer:  # noqa: S310 - our own sitemap
        text = answer.read().decode("utf-8")
    return {url[-8:]: url for url in re.findall(r"<loc>(https://[^<]+)</loc>", text)}


def sections(path: Path) -> dict[str, list[str]]:
    """`## <id> ...` blocks of an evidence file, the header's rest first."""
    out: dict[str, list[str]] = {}
    lines: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if found := HEADER.match(line):
            lines = out.setdefault(found[1], [])
            lines.append(found[2].strip())
        elif lines:
            lines.append(line)
    return out


SAID = re.compile(r"^(?:web_verifier|adversarial|field_researcher|field_judge)[^:]*:[^:]*?: ?(?:[A-Z_]+(?: Q\d+)?: )(.*)$")


def reason(block: list[str]) -> str:
    """The last reader's sentence, or the block's own reason line."""
    said = [m[1] for m in map(SAID.match, block) if m]
    if said:
        return said[-1]
    named = [line.removeprefix("reason: ") for line in block if line.startswith("reason: ")]
    if named:
        return named[-1]
    return next((line for line in block[1:] if line.strip() and not line.startswith(("quote:", "  "))), block[0])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "output/remediation/OWNER_LIST_2026-12-21.md")
    args = parser.parse_args()
    last: dict[tuple[str, str], dict] = {}
    for r in rows(LEDGER):
        last[r["site_id"], r["aspect"]] = r
    curated, urls = curated_sites(), page_urls()
    sites = {sid: r for sid, r in curated.items() if r["shown"]}
    by_short = {sid[:8]: r for sid, r in curated.items()}

    def linked(sid8: str) -> str:
        name = by_short[sid8]["name"].replace("|", "/")
        return f"[{name}]({urls[sid8]})" if sid8 in urls else f"{name} (`{sid8}`)"

    def written(name: str) -> str:
        return PLACE.sub(lambda m: linked(m[1]), (HERE / name).read_text(encoding="utf-8").strip())

    owner: dict[str, dict[str, Path]] = defaultdict(dict)
    empty: dict[str, int] = defaultdict(int)
    for (sid, aspect), r in last.items():
        if sid not in sites:
            continue
        if r["outcome"] == "owner":
            path = Path(r["evidence"]["path"])
            owner[sid][aspect] = path if path.is_absolute() else ROOT / path
        elif r["outcome"] == "no-source":
            empty[aspect] += 1
    files = {p for found in owner.values() for p in found.values()}
    texts = {p: sections(p) for p in files if p.suffix == ".txt"}
    lines_of = {p: {r["site_id"]: r for r in rows(p)} for p in files if p.suffix == ".jsonl"}

    def why(sid: str, path: Path) -> str:
        if path.suffix == ".txt":
            return short(reason(texts[path][sid]))
        r = lines_of[path][sid]
        return short(r.get("basis") or r.get("reason") or "")

    groups: dict[str, list[str]] = defaultdict(list)
    decided = (HERE / "DECIDE.md").read_text(encoding="utf-8")
    for sid in sorted(owner, key=lambda s: (sites[s]["country"], sites[s]["name"])):
        found = owner[sid]
        by_place = {a: p for a, p in found.items() if "d13" in p.parts and "SCOPE_EVIDENCE" not in p.name}
        link = linked(sid[:8])
        where = sites[sid]["country"]
        if by_place:
            path = by_place.get("identity") or next(iter(by_place.values()))
            others = ", ".join(sorted(WHAT[a] for a in found if a != "identity")) or "-"
            groups["place"].append(f"| {link} | {where} | {why(sid, path)} | {others} |")
            continue
        for aspect, path in sorted(found.items()):
            if path.name == "DECIDE.md":  # the hand-written part tells it already, with advice
                assert f"{{{sid[:8]}}}" in decided, sid
                continue
            groups[aspect].append(f"| {link} | {where} | {why(sid, path)} |")
    doubted: dict[str, dict] = {}  # a reader calls the point wrong, and no page prints a better one: closed without a source, still told
    for path in sorted(LEDGER.parent.glob("*-1*/web/*.jsonl")):
        for r in rows(path):
            if r["aspect"] != "location" or r.get("result") == "ok":  # `known-1` holds doubts only: no result, the doubt in `why`
                continue
            sid = r["site_id"] if len(r["site_id"]) > 8 else by_short[r["site_id"]]["id"]
            if sid in sites and last.get((sid, "location"), {}).get("outcome") == "no-source" and f"{{{sid[:8]}}}" not in decided:
                doubted[sid] = r
    head = "| Site | Land | Was die Prüfer gefunden haben |\n| --- | --- | --- |"
    out = ["# Owner-Liste des Laufs vom 21. Dezember 2026", ""]
    out += [f"{len(owner)} sichtbare Sites mit einer offenen Entscheidung. Alles andere ist geschrieben, bestätigt oder nach Recherche ohne Quelle.", ""]
    out += ["Die Begründungen stehen in den Worten der Prüfer (Englisch). Bis du entscheidest, bleibt jeder Eintrag, wie er ist.", ""]
    out += [written("DECIDE.md"), ""]
    out += [f"## 2. Welcher Ort ist gemeint? ({len(groups['place'])} Sites)", ""]
    out += ["Zwei unabhängige Prüfer konnten sich nicht belegbar auf einen Ort einigen. Solange der Ort offen ist, bleiben auch die Felder der letzten Spalte stehen.", ""]
    out += ["| Site | Land | Was die Prüfer gefunden haben | Hängt mit daran |", "| --- | --- | --- | --- |", *groups.pop("place"), ""]
    titles = {
        "scope": "Gehört die Site in den Zeitrahmen?", "identity": "Wikidata-Eintrag oder Artikel unklar", "location": "Punkt nicht eindeutig",
        "period": "Beginn nicht eindeutig", "site_type": "Typ nicht eindeutig", "name": "Name nicht eindeutig", "source_url": "Quellenlink nicht eindeutig",
        "card": "Kartentext, den keine Quelle verbessert", "description": "Beschreibung", "picture": "Bild, das die Site nur vielleicht zeigt", "duplicate": "Mögliche Dublette",
    }  # fmt: skip
    number = 3
    for aspect, title in titles.items():
        if aspect in groups:
            out += [f"## {number}. {title} ({len(groups[aspect])})", "", head, *groups[aspect], ""]
            number += 1
    if doubted:
        out += [f"## {number}. Punkte, an denen ein Prüfer zweifelt und für die keine Seite einen besseren druckt ({len(doubted)})", "", head]
        out += [f"| {linked(sid[:8])} | {sites[sid]['country']} | {short(doubted[sid].get('detail') or doubted[sid]['why'])} |" for sid in sorted(doubted, key=lambda s: (sites[s]["country"], sites[s]["name"]))] + [""]
        number += 1
    out += [f"## {number}. Nach Recherche ohne Quelle", ""]
    out += ["Hier hat die Suche nichts Belegbares ergeben, die Felder bleiben leer oder unverändert:", ""]
    out += [f"- {WHAT[a]}: {n}" for a, n in sorted(empty.items(), key=lambda x: -x[1])] + [""]
    out += [f"## {number + 1}. Hinweise der Prüfer", "", written("REMARKS.md"), ""]
    args.out.write_text("\n".join(out), encoding="utf-8", newline="\n")
    print(json.dumps({"sites": len(owner), "out": str(args.out), "groups": {k: len(v) for k, v in groups.items()}, "no_source": dict(empty)}, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
