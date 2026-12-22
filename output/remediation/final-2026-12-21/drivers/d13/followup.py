"""The articles and the replacement list of a wave of moved records (D13).

    followup.py cache --wave W              reads the new article of every site of the wave into the shared
                                            Wikipedia cache and takes the old place's articles off its index
    followup.py reasons --wave W --run R    after `wc/cli.py read --run-dir R`: MOVED.txt and
                                            MOVED.txt.reasons.jsonl, every stored sentence flagged, because
                                            the text was written about the modern place

A site without a text is left out of `reasons`; the run for sites without a text takes it.
"""
import argparse, json, os, subprocess, sys
from pathlib import Path
root = Path(__file__).resolve().parents[5]
sys.path[:0] = [str(root), str(root / "scripts" / "remediation"), str(root / "output/remediation/final-2026-10-08/tools")]
RUN = root / "output/remediation/final-2026-10-08/identity/retarget/waves"
CACHE = root / "output/remediation/final-2026-10-08/wiki_cache"
p = argparse.ArgumentParser(); p.add_argument("what", choices=["cache", "reasons"]); p.add_argument("--wave", required=True)
p.add_argument("--run", type=Path); a = p.parse_args()
sites = json.loads((RUN / a.wave / "WAVE.json").read_text(encoding="utf-8"))["sites"]
if a.what == "cache":
    import wiki_cache as W
    listed = ",".join(f"'{s}'" for s in sites)
    sql = ("select json_agg(x) from (select us.id, us.name, us.source_url, (select e.value from site_external_ids e where e.site_id=us.id and e.kind='enwiki_title' limit 1) enwiki, "
           f"(select e.value from site_external_ids e where e.site_id=us.id and e.kind='wikidata_qid' limit 1) qid from unified_sites us where us.id in ({listed})) x")
    out = subprocess.run(["ssh", "ancientnerds", "docker exec -i ancient_nerds_db psql -U ancient_map -d ancient_map -X -At"], input=sql.encode(), capture_output=True, check=True)
    titles = RUN / a.wave / "titles.out"; titles.write_bytes(out.stdout)
    subprocess.run([sys.executable, "-X", "utf8", str(root / "output/remediation/final-2026-10-08/tools/wiki_cache.py"), "--sites", str(titles), "--out", str(CACHE)], check=True)
    now = {(s["id"], lang, title.replace("_", " ")) for s in W.load_sites(titles) for lang, title in W.wiki_pages(s)}
    index = CACHE / "INDEX.jsonl"; lines = index.read_text(encoding="utf-8").splitlines(); keep, gone = [], []
    for line in lines:
        r = json.loads(line)
        (gone if r["site_id"] in sites and (r["site_id"], r["lang"], r["title"].replace("_", " ")) not in now else keep).append(line)
    if gone:
        part = index.with_suffix(".tmp"); part.write_text("\n".join(keep) + "\n", encoding="utf-8", newline="\n"); os.replace(part, index)
        with (RUN / a.wave / "INDEX_DROPPED.jsonl").open("a", encoding="utf-8", newline="\n") as h: h.write("\n".join(gone) + "\n")
    print(json.dumps({"sites": len(sites), "pages_now": len(now), "old_lines_dropped": len(gone)}))
else:
    from phase4 import model4 as M, wc4
    rows = {}
    for line in (a.run / "ROWS.jsonl").open(encoding="utf-8"):
        r = json.loads(line)
        if r["id"] in sites: rows[r["id"]] = r
    out, none = [], []
    for s in sites:
        text = rows[s]["description"]
        if wc4.is_empty(text): none.append(s); continue
        n = len(wc4.checked_sentences(text))
        out.append({"site_id": s, "desc_sha256": M.text_sha256(text), "flawed": list(range(1, n + 1)),
                    "reason": f"the record was moved from the modern place to the ancient site {rows[s]['name']} (D13, wave {a.wave}); the text was written about the modern place"})
    (a.run / "MOVED.txt").write_text("".join(r["site_id"] + "\n" for r in out), encoding="utf-8", newline="\n")
    (a.run / "MOVED.txt.reasons.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out), encoding="utf-8", newline="\n")
    print(json.dumps({"listed": len(out), "without_text": none}))
