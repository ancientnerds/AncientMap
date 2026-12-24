import json,glob,re,os
W="C:/Users/marti/.claude/projects/C--PythonProjects-AncientMap/292f672f-a3f0-4330-a2a4-ffb9e372e9f8/subagents/workflows/wf_85624bff-3d6/"
import collections
v=collections.defaultdict(list)
for f in glob.glob(W+'agent-*.jsonl'):
    for l in open(f,encoding='utf-8'):
        if 'own_p' not in l: continue
        try: d=json.loads(l)
        except Exception: continue
        c=(d.get('message') or {}).get('content')
        if not isinstance(c,list): continue
        for x in c:
            if x.get('type')=='tool_use':
                i=x['input']; m=re.search(r'own_(p\d\d)\.py',json.dumps(i))
                if m and (x['name']=='Write' or ('command' in i and '<<' in i['command'])): v[m.group(1)].append((str(d.get('timestamp') or os.path.getmtime(f)),os.path.basename(f)[:20],x['name'],i.get('content') or i.get('command')))
for k in sorted(v): print(k,[(t[11:19],a,n,len(s)) for t,a,n,s in v[k]])
os.makedirs('C:/tmp/lang/own_old',exist_ok=True)
for k in ('p08','p11','p13','p24'):
    t,a,n,s=sorted(v[k])[0]; open(f'C:/tmp/lang/own_old/{k}.txt','w',encoding='utf-8').write(s)
