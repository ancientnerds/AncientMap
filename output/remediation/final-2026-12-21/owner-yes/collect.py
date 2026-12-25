"""Collect the readers' answers from the workflow journal into RESULT.jsonl (one line per item)."""
import json,sys,pathlib
W=pathlib.Path(__file__).parent
J=sys.argv[1]
labels={};out=[];rem=[]
for l in open(J,encoding='utf-8'):
    r=json.loads(l)
    if r['type']=='started': labels[r['agentId']]=r['label']
    if r['type']=='result':
        lab=labels[r['agentId']];res=r['result']
        if isinstance(res,str): res=json.loads(res)
        if 'items' in res:
            for i in res['items']: out.append({'label':lab,**i})
        for k,v in res.items():
            if k!='items': rem.append({'label':lab,'key':k,'value':v})
(W/'RESULT.jsonl').write_text(''.join(json.dumps(o,ensure_ascii=False)+'\n' for o in out),encoding='utf-8')
(W/'RESULT_REMARKS.jsonl').write_text(''.join(json.dumps(o,ensure_ascii=False)+'\n' for o in rem),encoding='utf-8')
from collections import Counter
print(len(out),Counter((o['label'],o['verdict']) for o in out)); print('done',sorted({o['label'] for o in out}|{r['label'] for r in rem}))
