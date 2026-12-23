"""The web findings of a failed spot check as rows of the second look's review (P8), so that the same lanes repair them.

    spot_findings.py --spot SPOT_DIR --run RUN [--also ID:ASPECT ...]

Every `error` of SPOT_DIR/web/*.jsonl on a text, a card, a period, a place or a picture becomes a finding with its page and
quote; an `unclear` one only when it is named with --also (a page that could not be opened is no finding). A site the second
look read already keeps those findings: its new row holds both, and the latest row of a site counts.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import second_look as SL  # noqa: E402

TAKEN = ("description", "card", "period", "location", "picture")
KNOWN_ELSEWHERE = ("identity", "source_url", "site_type", "name")  # other lanes hold these points


def words(text: str) -> set[str]:
    return {w.casefold() for w in re.findall(r"\w{3,}|\d+", text)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--spot", type=Path, required=True)
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--also", nargs="*", default=[])
    ap.add_argument("--hold", nargs="*", default=[], help="sites another lane settles")
    a = ap.parse_args()
    snapshot = a.spot / "SNAPSHOT-1.jsonl"
    sites = {r["site_id"]: r for r in SL.rows(snapshot)}
    found = defaultdict(list)
    for path in sorted((a.spot / "web").glob("*.jsonl")):
        for w in SL.rows(path):
            key = f"{w['site_id'][:8]}:{w['aspect']}"
            if w["aspect"] in TAKEN and w["site_id"][:8] not in a.hold and (w["result"] == "error" or key in a.also):
                found[w["site_id"]].append(w)
    known = SL.rows(a.run / "REVIEW.jsonl")
    last = {r["site_id"]: r for r in known}
    first = {r["site_id"]: r for r in SL.rows(SL.FIRST)}
    fresh = []
    for sid, points in found.items():
        site, before = sites[sid], last.get(sid)
        aspects = json.loads(json.dumps(before["aspects"])) if before else {}
        said = SL.checked_sentences(site["description"])
        for aspect in {p["aspect"] for p in points}:
            mine = [p for p in points if p["aspect"] == aspect]
            status = SL.QU.WRONG if any(p["result"] == "error" for p in mine) else SL.QU.UNCLEAR
            notes = [{"status": SL.QU.WRONG if p["result"] == "error" else SL.QU.UNCLEAR, "why": SL.QU.CONTRADICTED if p["result"] == "error" else SL.QU.HEDGE_LOST,
                      "claim": p["claim"], "quote": p["quote"], "url": p["url"], "detail": f"{p['detail']} (source: {p['url']})"} for p in mine]  # fmt: skip
            if aspect == "description":
                old = {s["n"]: s for s in aspects.get("description", {}).get("sentences", []) if s["status"] != SL.QU.OK}
                for note in notes:
                    n = max(range(1, len(said) + 1), key=lambda i: len(words(said[i - 1]) & words(note["claim"])))
                    old.setdefault(n, {"n": n, "text": said[n - 1], **{k: v for k, v in note.items() if k != "claim"}})
                worst = SL.QU.WRONG if any(s["status"] == SL.QU.WRONG for s in old.values()) else SL.QU.UNCLEAR
                aspects[aspect] = {"coherent": True, "status": worst, "sentences": [old.get(n, {"n": n, "status": SL.QU.OK}) for n in range(1, len(said) + 1)]}
            elif aspect == "card":
                bad = [c for c in aspects.get("card", {}).get("claims", []) if c["status"] != SL.QU.OK] + notes
                aspects[aspect] = {"status": status, "claims": [*bad, *SL.confirmed_claims(first.get(sid), site, [c["claim"] for c in bad])]}
            else:
                aspects.setdefault(aspect, {**notes[0], "status": status})
        fresh.append({"site_id": sid, "name": site["name"], "round": 1, "batch_id": a.spot.name, "at": SL.now(), "by": f"spot check {a.spot.name}", "model": "claude-opus-5-6",
                      "lane": SL.P.lane_of(site), "description_sha256": SL.P.sha(site["description"]), "card": site["card"], "handoff": a.spot.as_posix(), "aspects": aspects})  # fmt: skip
    SL.common.write_jsonl(a.run / "REVIEW.jsonl", [*known, *fresh])
    print(json.dumps({"sites": len(fresh), "findings": dict(Counter(f"{x}:{v['status']}" for r in fresh for x, v in r["aspects"].items()))}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
