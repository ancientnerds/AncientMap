"""One page of a snapshot in readable form, found by the first eight characters of its id or by a part of its name.

    page.py SNAPSHOT TEXT [TEXT ...]
"""
import json
import sys
from pathlib import Path

rows = [json.loads(line) for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()]
for text in sys.argv[2:]:
    found = [r for r in rows if r["site_id"].startswith(text) or text.casefold() in r["name"].casefold()]
    print(f"##### {text}: {len(found)} page(s)")
    for r in found[:4]:
        print(f"{r['site_id']} | {r['name']} | {r.get('country')} | start {r.get('period_start')} | {r.get('site_type')} | {r.get('lat')}, {r.get('lon')}")
        print(f"  TEXT: {r['description']}\n  CARD: {r['card']}")
