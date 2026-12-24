import json
O='C:/PythonProjects/AncientMap/output/remediation/final-2026-12-21/own-page-8/web/k01.jsonl'
COOKE='https://stri-apps.si.edu/docs/publications/pdfs/Cooke_GoldanPower03.pdf'
MIN='https://edspace.american.edu/silkroadjournal/wp-content/uploads/sites/984/2017/09/On-the-Chronology-of-the-Noyon.pdf'
BAL='https://en.wikipedia.org/wiki/Ballynahatty,_County_Down'
LYK='https://www.lykaionexcavation.org/documents/79/Hesp93-4_Voyatzis_and_Romano_EtAl_Offprint_1.pdf'
R=[
('658a18d9-ae09-4a8b-b16e-abeb92fa91bc','description','Dated to AD 450-900 based on goldwork and polychrome ceramics',COOKE,'Radiocarbon chronology (Cooke et al. 2000) suggests that the Sitio Conte burials represent the period cal A.D. 750–950','The date in the text rests on the older dating by goldwork and pottery style; the radiocarbon chronology of Cooke and co-authors puts the burials at cal A.D. 750-950.'),
('da470f76-02c7-479e-b4e5-809381183ab8','description','large burial mounds dating from the 1st century BCE to the 1st century CE',MIN,'the establishment of the cemeteries at Noyon uul mountain dates no earlier than the end of the first century BCE and more likely was in the first century CE.','The study of the chronology of these very barrows has the cemeteries founded no earlier than the end of the first century BC and more likely in the first century AD.'),
('da470f76-02c7-479e-b4e5-809381183ab8','card','dated from the 1st century BC to the 1st century AD',MIN,'the establishment of the cemeteries at Noyon uul mountain dates no earlier than the end of the first century BCE and more likely was in the first century CE.','The study of the chronology of these very barrows has the cemeteries founded no earlier than the end of the first century BC and more likely in the first century AD; the card gives the older, wider span as plain fact.'),
('e0d56737-6459-4329-9ef5-1a46e8d75f10','description','dates its construction to about 2700 BC, in the Neolithic period',BAL,'Monumental constructions followed in the Mid-Neolithic (c.3600–3100 cal BC), including a passage tomb and the Giant’s Ring henge, which encircles the tomb','The text gives only the 2700 BC of the Department for Communities; the survey of the townland puts the passage tomb and the henge in the Mid-Neolithic, c. 3600-3100 cal BC. Both datings belong in the text.'),
('e0d56737-6459-4329-9ef5-1a46e8d75f10','card','It was built around 2700 BC.',BAL,'Monumental constructions followed in the Mid-Neolithic (c.3600–3100 cal BC), including a passage tomb and the Giant’s Ring henge, which encircles the tomb','The card states one of two datings as plain fact: the passage tomb and the henge are also put in the Mid-Neolithic, c. 3600-3100 cal BC.'),
('a88980f8-c949-4f48-94c6-0185f01a6862','card','signs of activity from as early as 3000 BC',LYK,'was in use since the Final Neolithic period (ca. 4500 bce)','The excavators now have the southern peak in use since the Final Neolithic, about 4500 BC (Hesperia 93, 2024); 3000 BC is the state of the press reports of 2008.'),
]
with open(O,'w',encoding='utf-8',newline='\n') as f:
    for s,a,c,u,q,d in R: f.write(json.dumps({'site_id':s,'aspect':a,'claim':c,'result':'unclear','url':u,'quote':q,'detail':d},ensure_ascii=False)+'\n')
print(len(R))
P='https://www.persee.fr/doc/etaf_0768-2352_1989_mon_2_1?pageId=T1_196'
M=[('01e7b609-0bfd-4cf2-b9a6-91553a137fcc','location','34.074, -5.553',P,'CL. 470,5-401,1',"Euzennat (Le limes de Tingitane, 1989, p. 196, note 84) prints the Moroccan Lambert coordinates of the ruins of Sidi Said: CL. 470,5-401,1. The grid reader of this lane now converts them: 34.20876, -5.71857, beside Sidi Kacem at the mouth of the Rdom gorge, 20 km north-west of Volubilis as his text says. The stored point lies beside Volubilis and is another place."),
('22a7c5e7-0000','location','15.74166, -90.36628','','UTM 15P 754553 1726792',"Elin Danien took GPS readings on the mounds of Chama in 1999: zone 15P, E 754553, N 1726792 between the two pyramids of the Cemetery Group, about 15.606, -90.626, at the confluence of the Tsalbha and the Chixoy; the stored point lies about 32 km north-east of it.")]
import re
S={}
for l in open('C:/PythonProjects/AncientMap/output/remediation/final-2026-12-21/own-page-7/SNAPSHOT-1.jsonl',encoding='utf-8'):
    d=json.loads(l); S[d['site_id'][:8]]=d
src=None
for l in open('C:/PythonProjects/AncientMap/output/remediation/fields/wd5s/2026-12-24l/adv/VERDICTS.jsonl',encoding='utf-8'):
    v=json.loads(l)
    if v['site_id'].startswith('22a7c5e7') and v['field']=='coordinates': src=v; print(json.dumps(v,ensure_ascii=False)[:1500])
with open(O,'a',encoding='utf-8',newline='\n') as f:
    for s,a,c,u,q,d in M:
        x=S[s[:8]]
        if s.startswith('22a7'): 
            qs=[z for z in src['quotes']]; u=qs[1]['source']; q=qs[1]['quote']
        f.write(json.dumps({'site_id':x['site_id'],'aspect':a,'claim':f"{x['lat']}, {x['lon']}",'result':'unclear','url':u,'quote':q,'detail':d},ensure_ascii=False)+'\n'); print(x['name'],x['lat'],x['lon'],u,q)
