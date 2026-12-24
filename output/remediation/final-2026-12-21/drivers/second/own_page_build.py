import json,re,collections,pathlib
X='output/remediation/final-2026-12-21/'; N=24
S=[json.loads(l) for l in open(X+'own-page-1/SNAPSHOT-1.jsonl',encoding='utf-8')]
S=[d for d in S if d.get('scope_status')!='retired']
types=collections.Counter(d['site_type'] for d in S); bands=collections.Counter(d['band'] for d in S)
print(len(S),types.most_common(60)); print(bands)
S.sort(key=lambda d:(d['country'] or '',d['name']))
strip=lambda t:re.sub(r'\s*\[\d+\]','',t or '-')
H=pathlib.Path('output/remediation/handoff/own-page-1'); H.mkdir(parents=True,exist_ok=True)
HEAD=open('C:/tmp/lang/own_page_brief.txt',encoding='utf-8').read().replace('{TYPES}',' | '.join(t or '(none)' for t,_ in types.most_common()))
size=0
for i in range(N):
    part=S[i::N]; k=f'p{i+1:02d}'; lines=[]
    for d in part:
        al=', '.join(a for a in (d.get('aliases') or [])[:4]) if isinstance(d.get('aliases'),list) else ''
        lines.append(f"### {d['site_id']}\nNAME {d['name']}"+(f" (also: {al})" if al else '')+f"\nCOUNTRY {d['country']} | TYPE {d['site_type']} | PERIOD {d['band']}\nTEXT {strip(d['description'])}\nCARD {d['card'] or '-'}\n")
    t=HEAD.replace('{K}',k).replace('{COUNT}',str(len(part)))+'\n'+'\n'.join(lines); (H/f'{k}.txt').write_text(t,encoding='utf-8',newline='\n'); size+=len(t)
print(N,'packets',size,'chars')
