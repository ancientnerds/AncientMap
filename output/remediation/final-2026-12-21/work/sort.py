"""Sort the review's findings into work lists, one file of site ids per list (dependencies: identity, text, card)."""
import collections, json, sys
from pathlib import Path
B = Path("output/remediation/final-2026-12-21")
W = B / "work"
rows = {}
for line in (B / "review/REVIEW.jsonl").open(encoding="utf-8"):
    r = json.loads(line)
    if r["site_id"] not in rows or r["round"] >= rows[r["site_id"]]["round"]:
        rows[r["site_id"]] = r
snap = {}
for p in sorted((B / "review").glob("SNAPSHOT-*.jsonl")):
    for line in p.open(encoding="utf-8"):
        s = json.loads(line); snap[s["site_id"]] = s
funnel = {json.loads(x)["id"] for x in open("output/remediation/final-2026-10-08/identity-2026-10-24/IDENTITY_FUNNEL.jsonl", encoding="utf-8")}
def st(r, k):
    v = r["aspects"][k]
    return v["status"] if isinstance(v, dict) else v
c1 = set(Path("output/remediation/final-2026-12-21/drivers/cards/c1.txt").read_text().split())
lists = collections.defaultdict(list)
cross = collections.Counter()
for i, r in rows.items():
    s = {k: st(r, k) for k in r["aspects"]}
    ident = s["identity"] != "ok"
    dup = s["duplicate"] != "none"
    scope = s["scope"] != "in"
    blocked = ident or dup or scope or s["name"] != "ok"
    n = len(snap[i].get("description") or "")
    if ident: lists["identity"].append(i)
    if dup: lists["duplicate"].append(i)
    if scope: lists["scope"].append(i)
    if s["name"] != "ok": lists["name"].append(i)
    for k in ("period", "site_type", "location", "source_url", "picture"):
        if s[k] != "ok": lists[k].append(i)
    text = s["description"] != "ok" or n < 300
    if s["description"] != "ok": lists["text-bad"].append(i)
    if s["description"] == "ok" and n < 300: lists["text-thin"].append(i)
    card = s["card"] != "ok"
    if card: lists["card-bad"].append(i)
    if card and not blocked and s["description"] == "ok" and n >= 300 and i not in c1: lists["card-now"].append(i)
    if text and not blocked: lists["text-now"].append(i)
    cross[(("ident" if ident else "") + ("+dup" if dup else "") + ("+scope" if scope else "") + ("+name" if s["name"] != "ok" else "")) or "free", s["description"] if s["description"] != "ok" else ("thin" if n < 300 else "ok"), "card " + ("bad" if card else "ok")] += 1
W.mkdir(exist_ok=True)
for k, v in sorted(lists.items()):
    (W / f"{k}.txt").write_text("\n".join(v) + "\n", encoding="utf-8", newline="\n")
    print(f"{k:12} {len(v):5}   in the town funnel {len(set(v) & funnel)}")
for k, v in cross.most_common(40): print(v, k)
print(len(rows), "rows; funnel in rows", len(funnel & set(rows)), "without an identity finding", len([i for i in funnel & set(rows) if st(rows[i], "identity") == "ok"]))
