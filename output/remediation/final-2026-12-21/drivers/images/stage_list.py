"""The next stage of part C: sites without a picture that no earlier stage took and whose identity is not open."""
import glob, json, sys
ids_file, open_file, out = sys.argv[1:4]
done = set()
for p in glob.glob('output/remediation/candidate_search/d17-*-s[0-9][0-9]*/POPULATION.jsonl'):
    done |= {json.loads(l)['site_id'] for l in open(p, encoding='utf-8') if l.strip()}
read = lambda p: [l.strip() for l in open(p, encoding='utf-8') if l.strip()]
ids, waiting = read(ids_file), set(read(open_file))
left = [i for i in ids if i not in done]
take = [i for i in left if i not in waiting][:int(sys.argv[4]) if len(sys.argv) > 4 else 150]
open(out, 'w', encoding='utf-8', newline='\n').write(''.join(i + '\n' for i in take))
print('population', len(ids), 'in earlier stages', len(ids) - len(left), 'identity open', len([i for i in left if i in waiting]), 'this stage', len(take))
