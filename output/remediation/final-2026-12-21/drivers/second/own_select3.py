import json,collections
src=open('C:/tmp/lang/own_split.py',encoding='utf-8').read().split("if __name__")[0]; exec(src)
P='own-page-3/web/k01.jsonl'
noC=set('860263d7 54bbb6a0 94cf34a3'.split())
D=set('8fc0c418 629670bb 867e1487 86c101ad 76bd4687 4ccebe8e 9ba7c034 0c879c8d'.split())
noT={'1a877fee'}
Cx=set('b14ea9dc 4df0cef0 b6ecca26 ab2ae6ec 0d801018'.split())
N=set('cb672d70 902d16b9 7aee6833 6726100a 2a486734 b864c402 720142c4 1ac10af9 7191058f 5573e1bf 043054e2 4b8583a1 5b66df99 0453d752 5fffbfc9 22e88a26 4e168b2a 5c46562f 56f32f70 027622e9 0c879c8d fc4faaa4 3f170e16 5f3d80f4 8802e0ba 0fb3b6cd'.split())
pick=[]
for r in rows:
    s=r['site_id'][:8]; a=r['aspect']
    ok=(a=='card' and s not in noC) or (a=='description' and s in D) or (a=='site_type' and s not in noT) or (a=='name' and s in N)
    if ok: pick.append(r)
pick+=A+B+[r for r in C if r['site_id'][:8] in Cx]
seen=set(); out=[]
for r in pick:
    k=(r['site_id'],r['aspect'],r['claim'])
    if k in seen: continue
    seen.add(k); d=S[r['site_id']]
    det=f"Our own page says: '{r['own_words'][:400]}' {r['detail']}"
    if r['aspect']=='card': det=r['detail']+f" The checked text says: '{r['own_words'][:400]}'"
    out.append({"site_id":r['site_id'],"aspect":r['aspect'],"claim":r['claim'],"result":"unclear","url":d['source_url'] or '',"quote":"","detail":det})
open(X+P,'w',encoding='utf-8',newline='\n').writelines(json.dumps(r,ensure_ascii=False)+'\n' for r in out)
print(len(out),collections.Counter(r['aspect'] for r in out)); have={r['site_id'][:8] for r in out if r['aspect']=='name'}; print('names missing',N-have,'desc missing',D-{r['site_id'][:8] for r in out if r['aspect']=='description'},'C missing',Cx-{r['site_id'][:8] for r in out if r['aspect']=='period'})
print('no url',[S[r['site_id']]['name'] for r in out if not r['url']][:30])
sal=next(r for r in rows if r['site_id'].startswith('8fc0c418')); d=S[sal['site_id']]
extra=[{"site_id":sal['site_id'],"aspect":"description","claim":"Salou is an ancient coastal settlement on Catalonia's Costa Daurada.","result":"unclear","url":d['source_url'],"quote":"","detail":"The text calls Salou an ancient settlement without any evidence, while the card, checked against sources, says that no find places a settlement of the Iberians or Romans in the town. Say what the sources give: what was found at or near the town and what is not proven, and the first firm date."}]
t=[r for r in rows if r['site_id'].startswith('5b66df99') and r['aspect']=='name']
for r in t: extra.append({"site_id":r['site_id'],"aspect":"name","claim":r['claim'],"result":"unclear","url":S[r['site_id']]['source_url'] or '',"quote":"","detail":f"Our own page says: '{r['own_words'][:300]}' {r['detail']}"})
have2={(r['site_id'],r['aspect']) for r in out}
extra=[r for r in extra if (r['site_id'],r['aspect']) not in have2]
open(X+P,'a',encoding='utf-8',newline='\n').writelines(json.dumps(r,ensure_ascii=False)+'\n' for r in extra); print('extra',[(S[r['site_id']]['name'],r['aspect']) for r in extra])
filed=set()
for l in open(X+'second/REVIEW.jsonl',encoding='utf-8'):
    r=json.loads(l)
    if 'own-page-2' in json.dumps([r.get('by'),r.get('batch_id'),r.get('handoff')]): filed|={(r['site_id'],a) for a in r['aspects']}
al=[json.loads(l) for l in open(X+P,encoding='utf-8')]; seen=set(); new=[]
for r in al:
    k=(r['site_id'],r['aspect'])
    if k in filed or k in seen: continue
    seen.add(k); new.append(r)
open(X+P,'w',encoding='utf-8',newline='\n').writelines(json.dumps(r,ensure_ascii=False)+'\n' for r in new)
print('filed before',len(filed),'new',len(new),collections.Counter((r['aspect'],(last.get((r['site_id'],r['aspect'])) or {}).get('outcome')) for r in new))
