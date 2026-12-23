"""Evidence files and closing rows for the last points no lane's own closing step reaches (2026-12-23).

    $PY drivers/close_hand.py        # writes the evidence files and closings/hand-2026-12-23.jsonl
    $PY scripts/remediation/goal_status.py close --from output/remediation/final-2026-12-21/closings/hand-2026-12-23.jsonl

A place no page describes: `no-source`, with the research notes of every text round that asked for it. An identity two
independent answers settle: `confirmed` with a quote. What only the owner can decide: `owner`, with the answers.
"""

from __future__ import annotations

import collections
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
import goal_status as G  # noqa: E402

HERE = Path("output/remediation/final-2026-12-21")
RUNS = ROOT / "output/remediation"
IDENTITY = ROOT / "output/remediation/final-2026-10-08/identity"
LEFT_POINTS = "output/remediation/fields/wd5s/2026-12-23/LEFT_POINTS.jsonl"
NO_TEXT = (
    "0057a907 036346d9 0784c790 0f32e3d9 2c1c70ac 34d064de 4c5103a2 6a4de08f 6dfdc2fb 6f52e782 706c0a4d 7e23ac5b "
    "ac5e0ce6 ace74343 bebaa4d3 bee72fdb c54e678e c95bfa77 d7f5b63f dcbbad93 df07f4a1 e6f95365 fc4faaa4 27d45d98"
).split()
POINTS = "03be9fbc 14aacb74 46da573c 473987c8 cc5fb86d db85cd62".split()
#: aspect identity: settled as they are
CONFIRMED = {
    "cae9d762": ("https://en.wikipedia.org/wiki/Aynuna", "The excavations focus on a complex of buildings of a trading post"),
    "d59ec0f1": ("https://en.wikipedia.org/wiki/Damb_Sadat", "is an archaeological mound and ancient settlement in the Baluchistan region of Pakistan."),
    "51db73ea": ("https://en.wikipedia.org/wiki/Tongeren", "Tongeren is the oldest town in Belgium, as the only Roman administrative capital within the country's borders"),
}
#: aspect identity: for the owner, with what we advise
OWNER = {
    "1baa447b": "The hill fort's own item is Q5016860, 41 m from the point; Wikidata hangs the article of the other Caer Caradoc (Chapel Lawn) on it, so the link cannot be written with that article. Advice: link Q5016860 and mend the sitelink on Wikidata.",
    "9b3a51e8": "Item and article are the desert area Al Thumamah, 27 m from the point; the excavated settlement has no item of its own. The site review calls the link wrong, a later answer calls it right. Advice: keep the link.",
    "8df1e714": "Two independent answers name Q105217701, Tsitsamuri (historic site), as the site's own item; it has no coordinates, so no rule of the lane may write it. Advice: link Q105217701.",
    "33d852f7": "The site's own item is Q38281449, Pellana site; it lies 1,192 m from the point, on the other side of the village. Advice: link Q38281449 and move the point to it.",
    "27d45d98": "The record is named after one cistern of Kyaneai, text and card tell of the city. No page describes the cistern. Advice: merge it into the record of Kyaneai or retire it.",
    "78123025": "The record means a class of some hundred tombs all over Sardinia, not one place. Advice: retire it, or tie it to one named tomb.",
    "34d064de": "The point is in Fethiye, the card tells of a tomb in Kas; no page says which tomb is meant. Advice: retire it.",
    "fc4faaa4": "No page ties the name Saba or the point to a site. Advice: retire it.",
    "3b04e370": "Name, item, article and text mean the natural granite tor; type, date and source link mean the deserted settlement Hundatorra beside it, which has its own record (4fa6f0c5). One answer calls the record the settlement, the duplicate question calls the two records two places. Advice: retire Hound Tor, its remains stand in the record of Hundatorra.",
}
#: aspect card: left as it is because no source carries a better one (D47: a card is cleared only when proven wrong)
CARDS = {
    "0784c790": "tells of the whole class of tombs, not of this one",
    "27d45d98": "tells of the city, not of the cistern",
    "34d064de": "tells of a tomb in Kas, the point is in Fethiye",
    "7e23ac5b": "the culture behind the tower is not in the sources",
    "bebaa4d3": "the only page describes one cist grave, not several dolmens",
    "c95bfa77": "no reputable page calls the Tomb of the False Door the Tomb of Ramhai",
    "d7f5b63f": "tells of all menhirs of Sardinia, the point is the row of Brentoni",
    "dcbbad93": "royalty and vanishing are claims of a tour seller's blog",
    "df07f4a1": "no reputable page describes the place",
    "fc4faaa4": "no page describes the place",
    "78123025": "the number of tombs has no source in the packet",
    "600e2f90": "two repair runs gave no card both checks pass (37 mounds not all Slavic, pagan rites only a possibility)",
    "d1162cc7": "two repair runs gave no card both checks pass (date and unfinished circuit have no source)",
}
NO_CARD = ("036346d9", "4c5103a2")


def rows_of(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> int:
    live = G.read_live()
    ids = {s[:8]: s for s in live.sites}
    campaign = G.read_campaign(ROOT / HERE)
    still = collections.defaultdict(set)
    for p in G.open_points(live, campaign.review, campaign.ledger):
        still[p.site_id[:8]].add(p.aspect)
    now = datetime.now(UTC).isoformat(timespec="seconds")
    out = []

    def close(short: str, aspect: str, outcome: str, evidence: dict, by: str) -> None:
        if aspect in still[short]:
            out.append({"site_id": ids[short], "aspect": aspect, "outcome": outcome, "evidence": evidence, "by": by, "at": now})

    notes = collections.defaultdict(list)
    for path in sorted((ROOT / sys.argv[1]).glob("wn-2026-12-2*/DRAFTS.jsonl")):
        for d in rows_of(path):
            if d["site_id"][:8] in NO_TEXT and d.get("note"):
                notes[d["site_id"][:8]].append(f"{path.parent.name}: {d['note']}")
    texts = HERE / "drivers/texts/evidence/2026-12-23-no-text.txt"
    lines = ["No page describes these places well enough for a text of 300 characters. What each text round read and found:", ""]
    for s in NO_TEXT:
        if not notes[s]:
            print("NO NOTE", s)
        lines += [f"## {ids[s]} {live.sites[ids[s]]['name']}", *notes[s], ""]
        close(s, "description", "no-source", {"path": texts.as_posix()}, "texts")
        if s in NO_CARD:
            close(s, "card", "no-source", {"path": texts.as_posix()}, "texts")
    (ROOT / texts).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    answers = collections.defaultdict(list)
    for stage in ("ids/ids-web", "ids/ids-confirm", "retarget/retarget-web", "retarget/retarget-recheck"):
        for d in rows_of(IDENTITY / stage / "DECISIONS.jsonl"):
            answers[d["site_id"][:8]].append((stage, d))
    who = HERE / "drivers/ids/evidence/2026-12-23-hand.txt"
    lines = ["Identity points closed by hand: every answer of the lanes, and what follows from it.", ""]
    for s in [*CONFIRMED, *OWNER]:
        lines += [f"## {ids[s]} {live.sites[ids[s]]['name']}", OWNER.get(s) or "The linked item and article are about this site."]
        for stage, d in answers[s]:
            data = d["data"] or {}
            lines.append(f"{stage} {d['answered_by']}: {data.get('verdict') or d['status']} {data.get('qid') or ''}: {data.get('why') or d['reason']}")
            lines += [f"  quote: {q['quote']}\n    at {q['url']} ({q['outcome']})" for q in data.get("quotes") or []]
        lines.append("")
        if s in CONFIRMED:
            url, quote = CONFIRMED[s]
            lines += [f"  settled by: {quote}\n    at {url}", ""]
            close(s, "identity", "confirmed", {"path": who.as_posix(), "quote": quote}, "ids")
        else:
            close(s, "identity", "owner", {"path": who.as_posix()}, "ids")
            if s == "3b04e370":  # the picture shows the tor: right or wrong with the identity
                close(s, "picture", "owner", {"path": who.as_posix()}, "ids")
    (ROOT / who).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    cards = HERE / "drivers/cards/evidence/2026-12-23-kept.txt"
    lines = ["Cards that stay as they are: no source carries a better one, and none is proven wrong (D47). For the owner.", ""]
    for s, why in CARDS.items():
        lines += [f"## {ids[s]} {live.sites[ids[s]]['name']}", why, ""]
        close(s, "card", "owner", {"path": cards.as_posix()}, "cards")
    (ROOT / cards).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    for s in POINTS:
        close(s, "location", "owner", {"path": LEFT_POINTS}, "fields")
    target = HERE / "closings/hand-2026-12-23.jsonl"
    (ROOT / target).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out), encoding="utf-8", newline="\n")
    print(target.as_posix(), collections.Counter((r["aspect"], r["outcome"]) for r in out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
