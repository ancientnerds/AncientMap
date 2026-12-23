import json,sys,pathlib
r=pathlib.Path(sys.argv[1]); ids=[]
for l in (r/"SITES.jsonl").read_text(encoding="utf-8").splitlines():
    d=json.loads(l); ids.append(d.get("site_id") or d.get("id"))
(r/"CANDIDATES.txt").write_text("\n".join(ids)+"\n",encoding="utf-8"); print(len(ids),ids[:2])
