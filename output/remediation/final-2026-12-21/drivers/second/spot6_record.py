import json,glob
X='output/remediation/final-2026-12-21/'
spot=json.load(open(X+'SPOTCHECK.json',encoding='utf-8'))
led={}
for l in open(X+'LEDGER.jsonl',encoding='utf-8'):
    r=json.loads(l)
    if r['at'][:19].replace('T',' ')<=spot['drawn_at'][:19]: led[r['site_id'],r['aspect']]=r['outcome']  # the state at the draw, not what was closed after it
found={}
for f in sorted(glob.glob(X+'spot-6/web/*.jsonl')):
    for l in open(f,encoding='utf-8'):
        if l.strip():
            r=json.loads(l)
            if r['result']!='ok': found.setdefault(r['site_id'],[]).append(r)
own_page=set()  # (site_id, aspect) whose mistake the page's own source or card shows (GOAL 0.4); filled after reading each point
for s in spot['sites']:
    s['findings']=[]
    for r in found.get(s['site_id'],[]):
        o=led.get((r['site_id'],r['aspect'])); key=(r['site_id'],r['aspect'])
        s['findings'].append({**r,'counted':key in own_page or o not in ('owner','no-source'),'ledger':o})
    c=[r['result'] for r in s['findings'] if r['counted']]
    s['result']='error' if 'error' in c else 'unclear' if c else 'ok'
json.dump(spot,open(X+'SPOTCHECK.json','w',encoding='utf-8',newline='\n'),ensure_ascii=False,indent=1)
for k in ('error','unclear'): print(k,[s['name'] for s in spot['sites'] if s['result']==k])
print('not counted',[(s['name'],r['aspect'],r['result'],r['ledger']) for s in spot['sites'] for r in s['findings'] if not r['counted']])
