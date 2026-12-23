"""Closing rows of the last identity cases of 2026-12-23: five places only the owner can settle, two findings that no longer hold.

    ./.venv/Scripts/python.exe -X utf8 output/remediation/final-2026-12-21/drivers/ids/close_last.py OPEN.jsonl
    ... goal_status.py close --from <the file it prints>          (OPEN.jsonl: `goal_status.py --out`)

The evidence is one text file: what the web rounds and the second look found, and which question is left for the owner.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

HERE = Path("output/remediation/final-2026-12-21")
EVIDENCE = HERE / "drivers/ids/evidence/2026-12-23-last.txt"
OWNER = {
    "ba0866bd": ("identity", "location", "description", "card"),
    "bb0df218": ("identity", "description", "card", "period", "location"),
    "cd10aef4": ("identity",),
    "d7f5b63f": ("identity",),
    "3b1e3e4c": ("identity",),
    "27d45d98": ("description", "card"),
}
CONFIRMED = {
    ("ccf40c39", "identity"): "Since 2007 there have been archaeological excavations on the site of ancient Eleon.",
    ("da62b3af", "name"): "Temple of Dedun: Chapel of Dedun, Chapel of Dedwen",
}


def main() -> int:
    now = datetime.now(UTC).isoformat(timespec="seconds")
    text = " ".join(EVIDENCE.read_text(encoding="utf-8").split())
    rows = []
    for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines():
        point = json.loads(line)
        key, aspect = point["site_id"][:8], point["aspect"]
        row = {"site_id": point["site_id"], "aspect": aspect, "by": "ids", "at": now}
        if aspect in OWNER.get(key, ()):
            rows.append(row | {"outcome": "owner", "evidence": {"path": EVIDENCE.as_posix()}})
        elif (key, aspect) in CONFIRMED:
            quote = CONFIRMED[key, aspect]
            if quote not in text:
                raise SystemExit(f"the quote does not stand in the evidence: {quote}")
            rows.append(row | {"outcome": "confirmed", "evidence": {"path": EVIDENCE.as_posix(), "quote": quote}})
    unique = {(r["site_id"], r["aspect"]): r for r in rows}
    out = HERE / "closings/ids-last-2026-12-23.jsonl"
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in unique.values()), encoding="utf-8")
    print(json.dumps({"file": out.as_posix(), "rows": len(unique)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
