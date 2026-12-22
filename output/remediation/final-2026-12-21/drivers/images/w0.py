"""W0 of the images playbook: the targets whose site is still shown, still named as read and still without a picture."""
import json, subprocess, sys
from pathlib import Path
c, t, drop = Path(sys.argv[1]), Path(sys.argv[2]), set(sys.argv[3:])
t.mkdir(parents=True, exist_ok=True)
rd = lambda p: [json.loads(l) for l in p.read_text(encoding='utf-8').splitlines() if l.strip()]
pop = {r['site_id']: r['name'] for r in rd(c / 'POPULATION.jsonl')}
ids = [r['site_id'] for r in rd(c / 'TARGETS.jsonl')]
if not ids: sys.exit('no target: no INSERT wave for this run')
sql = ("SELECT u.id, u.name FROM unified_sites u WHERE u.scope_status IS DISTINCT FROM 'retired' "
       "AND NOT EXISTS (SELECT 1 FROM wiki_images w WHERE w.site_id = u.id AND NOT w.is_excluded) "
       "AND u.id IN (" + ', '.join(f"'{i}'" for i in ids) + ") ORDER BY u.id;")
out = subprocess.run(['ssh', 'ancientnerds', 'docker exec -i ancient_nerds_db psql -U ancient_map -d ancient_map -X -At -F "|"'],
                     input=sql.encode(), capture_output=True, check=True).stdout.decode('utf-8')
now = dict(l.split('|', 1) for l in out.splitlines() if l.strip())
keep = [i for i in ids if now.get(i) == pop[i] and i[:8] not in drop]
(t / 'CLAIM_SITES.txt').write_text(''.join(i + '\n' for i in keep), encoding='utf-8', newline='\n')
print('targets kept', len(keep), 'of', len(ids))
for i in ids:
    if i not in keep: print('dropped', i, 'was', repr(pop[i]), 'now', repr(now.get(i)), '(by hand)' if i[:8] in drop else '')
