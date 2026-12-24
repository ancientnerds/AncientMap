"""Does every closing that names a file still find its proof there? (a later round rewrote two such files on 2026-12-23)

    ./.venv/Scripts/python.exe -X utf8 output/remediation/final-2026-12-21/drivers/evidence_audit.py

For the newest row of each site and aspect: the file exists and holds the quote, or without a quote the site's id (whole, or {its first eight characters} as DECIDE.md writes it). Exit 1 when one does not.
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")


def flat(text: str) -> str:
    return " ".join(text.split())


def main() -> int:
    last = {}
    for line in (ROOT / "output/remediation/final-2026-12-21/LEDGER.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        last[row["site_id"], row["aspect"]] = row
    held: dict[Path, str | None] = {}
    bad, seen = defaultdict(list), Counter()
    for (site_id, aspect), row in last.items():
        name, quote = row["evidence"].get("path"), row["evidence"].get("quote")
        seen[row["outcome"]] += 1
        if not name:
            continue
        path = Path(name) if Path(name).is_absolute() else ROOT / name
        if path not in held:
            held[path] = flat(path.read_text(encoding="utf-8")) if path.exists() else None
        text = held[path]
        wanted = [flat(quote), flat(json.dumps(quote, ensure_ascii=False)[1:-1])] if quote else [site_id, "{" + site_id[:8] + "}"]
        if text is None or not any(w in text for w in wanted):
            bad[name, "no file" if text is None else "no quote" if quote else "no site"].append(f"{site_id}:{aspect}")
    print(json.dumps({"closings": dict(seen), "files": len(held), "without_proof": sum(map(len, bad.values()))}))
    for (name, why), points in bad.items():
        print(why, name, len(points), *points[:5])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
