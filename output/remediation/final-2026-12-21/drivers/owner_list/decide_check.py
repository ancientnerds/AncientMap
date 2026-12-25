import json,re,sys,subprocess
live={}
for l in open(sys.argv[1],encoding='utf-8'):
    d=json.loads(l); live[d['site_id'][:8]]=d
src=open(sys.argv[2],encoding='utf-8').read()
for line in src.splitlines():
    m=re.match(r'\| \[?([^|]+?)\]?(?:\([^)]*-([0-9a-f]{8})\))? \| ([^|]*) \| ([^|]*) \| ([^|]*) \|',line)
    ids=re.findall(r'-([0-9a-f]{8})\)',line.split('|')[1]) if line.startswith('| [') else []
    if not ids or ids[0] not in live: 
        if ids: print('NOT LIVE',line[:160])
        continue
    d=live[ids[0]]; cells=[c.strip() for c in line.strip('|').split('|')]
    st=cells[1]
    p=re.search(r'(−?-?\d+,\d+) / (−?-?\d+,\d+)',st)
    if p:
        la,lo=(float(x.replace('−','-').replace(',','.')) for x in p.groups())
        if abs(la-d['lat'])>0.0002 or abs(lo-d['lon'])>0.0002: print('POINT',d['name'],st,d['lat'],d['lon'])
    elif st=='ohne Beginn':
        if d['period_start'] is not None: print('START',d['name'],st,d['period_start'])
    else:
        y=re.fullmatch(r'(?:um |rund )?(\d+) (v|n)\. Chr\.',st)
        if y:
            v=int(y[1])*(-1 if y[2]=='v' else 1)
            if d['period_start']!=v: print('START',d['name'],st,d['period_start'])
