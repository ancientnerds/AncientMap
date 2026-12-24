import json,re
P='output/remediation/fields/wd5s/2026-12-24l/'
S={}
for l in open('output/remediation/final-2026-12-21/own-page-7/SNAPSHOT-1.jsonl',encoding='utf-8'):
    d=json.loads(l); S[d['site_id']]=d
D={(json.loads(l)['site_id'],json.loads(l)['field']):json.loads(l) for l in open(P+'DECISIONS.jsonl',encoding='utf-8')}
V={}
for l in open(P+'adv/VERDICTS.jsonl',encoding='utf-8'):
    v=json.loads(l); V[v['site_id'],v['field']]=v['verdict']
W=re.compile(r'\b(BC|BCE|AD|CE|century|centuries|millenni\w+|Neolithic|Chalcolithic|Bronze|Iron|Archaic|Hellenistic|Classic|Preclassic|Formative|Roman|Copper|Palaeolithic|Mesolithic|oldest|earliest|first)\b')
for (sid,f),d in D.items():
    if d['decision']!='replace' or V.get((sid,f))!='confirm': continue
    s=S[sid]
    print('##',sid[:8],s['name'],'|',f,'|',s['period_start'],s['band'],'->',d['value'])
    if f=='period_start':
        for part,t in (('T',s['description'] or ''),('K',s['card'] if isinstance(s['card'],str) else json.dumps(s['card'],ensure_ascii=False) if s['card'] else '')):
            for x in re.split(r'(?<=[.!?])\s+',t):
                if W.search(x): print('   ',part,x[:330])
