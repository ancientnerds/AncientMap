"""Findings of the run after 2026-12-23d: values its second check named in the reason of a rejection, and dates the parser reads since.

    ./.venv/Scripts/python.exe -X utf8 output/remediation/final-2026-12-21/drivers/fields/better_values.py

Writes `second/FIELDS-2026-12-23e.jsonl` (one row per site, the form of `review_file.py`) and the SITES file of the run.
Each row carries the quote and the page of the verifier or the researcher; the run asks the value anew and checks it a
second time like any other, so nothing here is written by itself.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

RUN = Path("output/remediation/fields/wd5s/2026-12-23d")
OUT = Path("output/remediation/final-2026-12-21/second/FIELDS-2026-12-23e.jsonl")
SITES = Path("output/remediation/fields/wd5s/SITES-2026-12-23e.jsonl")
PROPOSED = {
    "0f4db519": "2nd millennium BC (-2000)", "20f1479a": "8130 BP (about -6180)", "22f53fa2": "about 4000 BC (-4000)",
    "2a44dd94": "43.347753, 24.798117 (Pleiades 216822, https://pleiades.stoa.org/places/216822)",
    "47eb07cd": "6th century BC (-600)", "4f637b33": "tombs from 650 BC (-650)", "4ff99d9d": "graves of about 1400 BC (-1400)",
    "74cdba2f": "start of the 6th century BC (-600)", "7be75434": "second half of the 5th millennium BC (-4500)",
    "89a2046e": "early Classical period (-500)", "8de5905a": "3rd millennium BC (-3000)", "a38ebb14": "400 BC (-400)",
    "aae112c2": "about AD 300", "bf6f967e": "4th millennium BC (-4000)", "ca012875": "first half of the 1st millennium BC (-1000)",
    "d56cc124": "Augustan times (-27)", "e8bb0905": "late 11th century (1001)", "f4f03f57": "Early Bronze Age",
    "fa2075b9": "more than 8,000 years (about -6000)",
}
READABLE = {
    "16e413ef": "late Nordic Bronze Age", "5d316e03": "end of the Bronze Age (finals de l'edat del bronze)",
    "632d47b7": "beginning of the 3rd millennium BC (-3000)", "a7dcc8b1": "3rd century BC (-300)", "e62c980a": "late Roman imperial period",
    "bebf0066": "5,200 A.P. (about -3250)", "d6a95fc5": "archaic period",
}


def rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def main() -> int:
    now = datetime.now(UTC).isoformat(timespec="seconds")
    found = {}
    for cell in rows(RUN / "adv/OWNER.jsonl"):
        key = cell["site_id"][:8]
        if key in PROPOSED:
            quotes = [f"{q['quote']} ({q['source']})" for q in cell["counter_quotes"]]
            found[key] = (cell, PROPOSED[key], cell["reason"], " | ".join(quotes))
    for cell in rows(RUN / "DECISIONS.jsonl"):
        key = cell["site_id"][:8]
        if key in READABLE and cell["field"] == "period_start":
            found[key] = (cell, READABLE[key], f"{cell['reasoning']} The quote check reads this wording since 2026-12-23.", "")
    missing = sorted({*PROPOSED, *READABLE} - set(found))
    if missing:
        raise SystemExit(f"no cell for {missing}")
    out = []
    for cell, proposed, detail, quote in found.values():
        aspect = "location" if cell["field"] == "coordinates" else "period"
        finding = {"detail": detail, "proposed": proposed, "quote": quote, "status": "wrong", "at": now}
        out.append({"site_id": cell["site_id"], "name": cell["name"], "round": 1, "aspects": {aspect: finding}, "read_at": now})
    OUT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out), encoding="utf-8", newline="\n")
    lines = [{"site_id": r["site_id"], "reason": "a better value stands in the second check of run 2026-12-23d"} for r in out]
    SITES.write_text("".join(json.dumps(r) + "\n" for r in lines), encoding="utf-8", newline="\n")
    print(json.dumps({"sites": len(out), "file": OUT.as_posix(), "sites_file": SITES.as_posix()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
