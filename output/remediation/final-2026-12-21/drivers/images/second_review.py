"""The picture findings of the second look as a review directory `served_image/run.py derive-review` reads.

    second_review.py --second RUN [--second RUN2] --snapshot SNAPSHOT.jsonl --reasons REASONS.json --out DIR

The second look writes its picture findings without the reason word of the site review; REASONS.json gives it per site
({site_id: not_the_site | other_place | region_or_type}). One row per site: its latest wrong or unclear picture finding, with
the shown picture's id of the snapshot. Nothing is judged here: the row is the first verdict, the re-check gives the second.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--second", type=Path, action="append", required=True)
    for name in ("snapshot", "reasons", "out"):
        ap.add_argument(f"--{name}", type=Path, required=True)
    a = ap.parse_args()
    reasons = json.loads(a.reasons.read_text(encoding="utf-8"))
    shown = {r["site_id"]: r for r in rows(a.snapshot) if r["site_id"] in reasons}
    found: dict[str, dict] = {}
    for row in (r for run in a.second for r in rows(run / "REVIEW.jsonl")):
        said = row["aspects"].get("picture")
        if row["site_id"] in reasons and said and said["status"] in ("wrong", "unclear"):
            found[row["site_id"]] = row
    missing = sorted(set(reasons) - set(found) | set(reasons) - set(shown))
    if missing:
        raise SystemExit(f"no finding or no shown site: {missing}")
    out = []
    for sid, row in sorted(found.items()):
        said = row["aspects"]["picture"]
        picture = {"status": said["status"], "why": reasons[sid], "seen": said.get("claim") or said.get("seen"), "detail": said["detail"]}
        ok = {"status": "ok", "part": None, "detail": None}
        out.append({"site_id": sid, "round": 1, "at": row["at"], "by": row["by"], "model": row["model"], "picture_id": shown[sid]["picture"]["id"], "aspects": {"picture": picture, "identity": ok}})
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "SNAPSHOT-1.jsonl").write_text("".join(json.dumps(shown[r["site_id"]], ensure_ascii=False) + "\n" for r in out), encoding="utf-8")
    (a.out / "ROUNDS.jsonl").write_text(json.dumps({"round": 1, "snapshot": "SNAPSHOT-1.jsonl"}) + "\n", encoding="utf-8")
    (a.out / "REVIEW.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out), encoding="utf-8")
    print(json.dumps({"sites": len(out)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
