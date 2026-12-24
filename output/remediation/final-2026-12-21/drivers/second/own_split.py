import json,glob,sys,collections
exec(open('C:/tmp/lang/own_show.py',encoding='utf-8').read().split("want=")[0].replace("print(","(lambda *a:None)("))
A=[];B=[];C=[]
for r in rows:
    if r['aspect']!='period': continue
    d=S[r['site_id']]; o=(last.get((r['site_id'],'period')) or {}).get('outcome') or '-'
    fe=(d.get('field_evidence') or {}).get('period_start') if isinstance(d.get('field_evidence'),dict) else None
    q=(fe or {}).get('quotes') or []
    r['_o']=o; r['_q']=' || '.join(x.get('quote','')[:170]+' <'+x.get('url','')[:60]+'>' for x in q[:2]); r['_d']=d
    (A if not d['band'] else C if q else B).append(r)
if __name__=='__main__':
    for n,L in (('A undated',A),('B no evidence',B),('C evidence',C)): print(n,len(L),collections.Counter((r['sure'],r['_o']) for r in L))
    for r in C:
        if r['sure']=='high': print(f"{r['site_id'][:8]} {r['_d']['name'][:40]} [{r['_d']['country']}|{r['_d']['band']}|{r['_d']['period_start']}] {r['_o']} :: {r['detail'][:150]}\n      EV {r['_q'][:330]}")
