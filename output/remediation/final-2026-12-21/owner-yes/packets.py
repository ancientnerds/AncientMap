"""One packet per batch for the second look at every value the owner said yes to."""
import json, re
from pathlib import Path
W = Path("output/remediation/final-2026-12-21/owner-yes")
live = {r["id"][:8]: r for r in map(json.loads, (W / "LIVE.jsonl").read_text(encoding="utf-8").splitlines())}
md = (W.parent / "drivers/owner_list/DECIDE.md").read_text(encoding="utf-8")
def table(title):
    part = md.split(title, 1)[1]
    part = re.split(r"\n#{2,3} ", part, maxsplit=1)[0]
    out = {}
    for line in part.splitlines():
        m = re.match(r"\| \{([0-9a-f]{8})\} \|(.*)\|\s*$", line)
        if m:
            out[m.group(1)] = [c.strip() for c in m.group(2).split(" | ")]
    return out
names = lambda t: re.sub(r"\{([0-9a-f]{8})\}", lambda m: f"{live[m.group(1)]['name']} ({m.group(1)})", t)
starts = table("### Bessere Werte, die der Ablauf nicht selbst schreiben durfte")
points = table("### Punkte, die daneben liegen, mit einem Vorschlag")
single = table("## 1. Entscheidungen mit Empfehlung")
START = {"a7dcc8b1": -300, "fa2075b9": -6050, "bebf0066": -3250, "70762563": -4501, "379931c0": 1, "a85d081b": 193, "f947a367": 19,
  "20f1479a": -7100, "8e1838d6": 1450, "348770cd": -4300, "7d453e37": None, "2882893b": 1, "2dceb336": 1, "9a4ccc75": -3000, "9085faef": -3000,
  "c2b44932": -3000, "b3b5da82": None, "68e1b08b": -2100, "88c417e9": None, "9aab078b": -50, "a9c5d1bf": -400, "82b9ba8e": -1800,
  "89dd3a0c": -1650, "6fa8cd4d": -4000, "f3ab5721": 155, "8fc0c418": -100, "15264f9b": -1500}
assert set(START) == set(starts), set(START) ^ set(starts)
def item(k, change, approved, value):
    r = live[k]
    return {"site_id": k, "change": change, "approved_by_owner": approved, "value_to_write": value,
            "page_now": {f: r[f] for f in ("name", "country", "type", "start", "period", "lat", "lon", "source_url", "ids", "description", "card")},
            "cited_pages": None}
batches = {}
s = [item(k, "start of the site (negative = BC, null = Undated)", names(f"stored: {v[0]}; proposal: {v[1]}; why it was not written before: {v[2]}"), START[k]) for k, v in starts.items()]
p = [item(k, "point (lat, lon)", names(f"stored: {v[0]}; proposal: {v[1]}; distance {v[2]}"), v[1]) for k, v in points.items()]
for i in range(3): batches[f"start-{i+1}"] = s[i::3]
for i in range(5): batches[f"point-{i+1}"] = p[i::5]
take = lambda keys, change: [item(k, change, names("; recommendation: ".join(single[k])), names(single[k][-1])) for k in keys]
batches["ids-points"] = take(["33d852f7", "f523b5df", "1db67c2f", "64b2e0cd", "251ac618", "0057a907", "1baa447b"], "point and/or Wikidata link")
free = {"e8bb0905": "a parish", "9e551c56": "a building type", "36359f5c": "a building type", "2c1d6960": "a building type", "00daa905": "a fen landscape",
        "d7b8c0a6": "a whole state", "0a3362a9": "a bridge the specialist articles date to the Middle Ages (about 1150-1250)", "dca491e4": "a bridge the specialist articles date to the Middle Ages"}
batches["retire"] = take(["3b04e370", "27d45d98", "34d064de", "78123025", "cecfe56c", "22362770", "86383b38"], "take the entry off the map, or keep it") + [
    item(k, "take the entry off the map (retire)", f"not one ancient site: {v}", "retired") for k, v in free.items()]
land = {"fdc3a783": "Palestine", "cc775c2a": "Palestine", "ce7db300": "Syria (Golan Heights)", "ad1ee295": "Syria (Golan Heights)", "1e02642d": "Kosovo", "a6d480fd": "Kosovo"}
batches["names"] = take(["c74cd952", "3f170e16", "0fb3b6cd", "5f3d80f4", "d7f5b63f"], "display name") + take(["70695bd4"], "site type (the project's word for it: Palace)") + [
    item(k, "country", "the articles place it there, not in the stored country", v) for k, v in land.items()]
for name, rows in batches.items():
    (W / "check" / f"{name}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
print({k: len(v) for k, v in batches.items()}, sum(map(len, batches.values())))
