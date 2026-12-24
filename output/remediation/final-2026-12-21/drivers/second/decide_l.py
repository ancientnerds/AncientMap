import json
f='C:/PythonProjects/AncientMap/output/remediation/final-2026-12-21/drivers/owner_list/DECIDE.md'
S={}
for l in open('C:/PythonProjects/AncientMap/output/remediation/final-2026-12-21/own-page-9/SNAPSHOT-1.jsonl',encoding='utf-8'):
    d=json.loads(l); S[d['site_id'][:8]]=d
def p(k): return f"{S[k]['lat']:.4f} / {S[k]['lon']:.4f}".replace('-','−').replace('.',',')
t=open(f,encoding='utf-8').read()
a=[l for l in t.split('\n') if l.startswith('| {a6d480fd} | 42,6635')][0]
new=[f"| {{fc514046}} | {p('fc514046')} | −17,350 / −68,136 (Mitte des Schutzgebiets nach Gesetz 3597, ungefähr) | 5 km |",f"| {{f82d4a70}} | {p('f82d4a70')} | 16,988 / −89,662 (Halbinsel am Nordufer des Salpetén-Sees, von der Karte abgelesen) | 1,3 km |"]
t=t.replace(a,a+'\n'+'\n'.join(new))
b=[l for l in t.split('\n') if l.startswith('| {d6fabe8c} |')][0]
rows=["| {049c8637} | Der Punkt ist die Stadt Rasgrad, also das antike Abritus. Dausdava lag zwischen Nikopolis und Abritus, die Stelle ist nicht bekannt. |",
"| {8b190e2c} | Der Punkt ist die Stadt Alosno. Der Hügel Cabezo Juré liegt 3 km südöstlich des Bergbaureviers Tharsis. |",
"| {dd538ad7} | Der Punkt liegt bei Hengchun, die Stätte über 10 km weiter südöstlich, 2 km östlich der Fundstelle Eluanbi II. |",
"| {9110faff} | Der Punkt ist die Stadt El Salto, die Höhle liegt in der Sierra von Milpillas. |",
"| {50e8bf7e} | Der Punkt ist die Ortsmitte von Ollantaytambo, die Stätte liegt über dem Dorf Socma. |",
"| {69fb2e9b} | Der Punkt liegt in der Stadt Nuñoa, die Ruine 17 bis 18 km außerhalb. Zwei Quellen nennen verschiedene Richtungen. |",
"| {fe9d2d34} | Der Punkt liegt rund 5 km zu weit südlich. Der genaue Punkt steht in einem Blog, aber das US-Denkmalregister hält die Adresse zum Schutz der Felsbilder geheim. Vorschlag: so lassen oder nur grob verorten. |"]
t=t.replace(b,b+'\n'+'\n'.join(rows))
open(f,'w',encoding='utf-8',newline='\n').write(t); print('\n'.join(new+rows))
