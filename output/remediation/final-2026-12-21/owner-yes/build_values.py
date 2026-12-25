"""VALUES-<wave>.jsonl for the owner lane: the values the owner approved (D170), as the second reader confirmed them.

build_values.py WAVE PACKET[,PACKET...] [--skip id8,...] [--also FILE]
ALSO: JSON lines {"site_id","set",...} that a remark or a decision adds to the packets' values.
"""
import argparse, json, pathlib, re
W = pathlib.Path(__file__).parent
a = argparse.ArgumentParser()
a.add_argument("wave"); a.add_argument("packets"); a.add_argument("--skip", default=""); a.add_argument("--also")
o = a.parse_args()
live = {}
for l in open(W / "LIVE.jsonl", encoding="utf-8"):
    r = json.loads(l); live[r["id"][:8]] = r
packet = {}
for p in o.packets.split(","):
    if p == "-": continue
    d = json.load(open(W / "check" / f"{p}.json", encoding="utf-8"))
    for i in d if isinstance(d, list) else d["items"]:
        packet[(p, i["site_id"][:8])] = i
COL = {"name": "name", "country": "country", "lat": "lat", "lon": "lon", "site_type": "type",
       "period_start": "start", "scope_status": "scope", "scope_reason": "reason"}
BOUNDARY = {"Syria (Golan Heights)": "the boundary file has no Golan Heights of its own; both articles place the site there, on Syrian land Israel occupies",
            "Palestine": "the owner's name for the West Bank; the boundary file may give the occupying state",
            "Kosovo": "the owner's name for the country both articles place the site in"}
out = {}
skip = set(filter(None, o.skip.split(",")))
def add(sid, new, evidence, by):
    s = live[sid[:8]]
    row = out.setdefault(s["id"], {"site_id": s["id"], "name": s["name"], "set": {}, "stored": {}, "evidence": [], "accept": {}, "by": by})
    for k, v in new.items():
        if s[COL[k]] == v:
            print("SAME", s["name"], k, v); continue
        row["set"][k] = v; row["stored"][k] = s[COL[k]]
        if k == "country" and v in BOUNDARY: row["accept"]["country"] = BOUNDARY[v]
    row["evidence"] += evidence
for l in open(W / "RESULT.jsonl", encoding="utf-8"):
    r = json.loads(l); sid = r["site_id"][:8]
    if (r["label"], sid) not in packet or sid in skip: continue
    i = packet[(r["label"], sid)]
    if r["verdict"] == "do_not_write":
        print("NOT WRITTEN", live[sid]["name"], r["why"][:120]); continue
    v = r["value"]; lab = r["label"]
    if lab.startswith("start"): new = {"period_start": None if str(v).lower() in ("null", "none", "undated") else int(v)}
    elif lab.startswith("point"):
        lat, lon = (float(x) for x in re.split(r"\s*,\s*", v)); new = {"lat": lat, "lon": lon}
    elif lab == "names":
        what = i["change"]; new = {"name" if "name" in what else "country" if "country" in what else "site_type": v}
    else:
        raise SystemExit(f"{lab}: write these through --also")
    add(sid, new, [
        {"source": "owner decision D170 on the owner list of 2026-12-21", "url": None, "quote": i["approved_by_owner"]},
        {"source": f"second reader {lab} (claude-opus-5-6), verdict {r['verdict']}", "url": r["url"], "quote": r["quote"]}], "second reader" if r["verdict"] == "write_better" else "owner")
if o.also:
    for l in open(W / o.also, encoding="utf-8"):
        if l.strip():
            r = json.loads(l); add(r["site_id"], r["set"], r["evidence"], r["by"])
rows = [r for r in out.values() if r["set"]]
for r in rows:
    if not r["accept"]: del r["accept"]
(W / f"VALUES-{o.wave}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
print(len(rows), "sites", sum(len(r["set"]) for r in rows), "cells")
