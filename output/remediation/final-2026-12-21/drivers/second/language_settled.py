"""The open points a language reader proved right on a page outside Wikipedia, as closing rows.

    $PY output/remediation/final-2026-12-21/drivers/second/language_settled.py --run X/lang-1 --points OPEN.jsonl --out CLOSE.jsonl [--not ID8:ASPECT ...]

One `confirmed` row per site and aspect that stood open and whose lines in `lang-1/web` are all `settled`; the evidence is the
answer file with the quote. A point with a finding beside it stays open. `--not` leaves out what the orchestrator does not accept.
"""

from __future__ import annotations

import argparse
import datetime
import json
from collections import defaultdict
from pathlib import Path


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--points", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--not", dest="refused", nargs="*", default=[])
    a = ap.parse_args()
    opened = {(p["site_id"], p["aspect"]) for p in rows(a.points)}
    said = defaultdict(list)
    for path in sorted((a.run / "web").glob("p*.jsonl")):
        for w in rows(path):
            said[w["site_id"], w["aspect"]].append((path, w))
    at = datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")
    out = []
    for key in sorted(opened):
        if not said[key] or {w["result"] for _, w in said[key]} != {"settled"} or f"{key[0][:8]}:{key[1]}" in a.refused:
            continue
        path, w = said[key][0]
        out.append({"site_id": key[0], "aspect": key[1], "outcome": "confirmed", "at": at, "by": "language check: an open point proven right on a page outside Wikipedia",
                    "evidence": {"path": path.as_posix(), "quote": w["quote"], "url": w["url"], "detail": w["detail"]}})  # fmt: skip
    a.out.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in out), encoding="utf-8", newline="\n")
    print(json.dumps({"rows": len(out)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
