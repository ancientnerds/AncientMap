import json,glob,sys,collections
X='output/remediation/final-2026-12-21/'
S={json.loads(l)['site_id']:json.loads(l) for l in open(X+'own-page-1/SNAPSHOT-1.jsonl',encoding='utf-8')}
last={}
for l in open(X+"LEDGER.jsonl",encoding="utf-8"):
    r=json.loads(l); k=(r["site_id"],r["aspect"])
    if k not in last or r["at"][:19].replace("T"," ")>=last[k]["at"][:19].replace("T"," "): last[k]=r
rows=[json.loads(l) for f in sorted(glob.glob(X+'own-page-1/web/p*.jsonl')) for l in open(f,encoding='utf-8') if l.strip()]
bad=[r for r in rows if r['site_id'] not in S]; print(len(rows),'rows, unknown ids',len(bad))
print(collections.Counter((r['aspect'],r.get('sure'),(last.get((r['site_id'],r['aspect'])) or {}).get('outcome')) for r in rows))
want=sys.argv[1]; a,b=int(sys.argv[2]),int(sys.argv[3])
rows=[r for r in rows if r['aspect']==want and r['site_id'] in S]
for r in rows[a:b]:
    d=S[r['site_id']]; o=(last.get((r['site_id'],r['aspect'])) or {}).get('outcome')
    print(f"{r['site_id'][:8]} {d['name']} [{d['country']}|{d['site_type']}|{d['band']}] {r.get('sure')} led={o}\n   {r['claim'][:120]} :: {r['own_words'][:230]} -> {r['detail'][:260]}")
