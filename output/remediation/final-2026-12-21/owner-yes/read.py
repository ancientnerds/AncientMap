"""The live rows of the sites the owner's yes touches (read-only)."""
import json, subprocess, sys
from pathlib import Path
W = Path("output/remediation/final-2026-12-21/owner-yes")
ids = [i for i in (W / "IDS8.txt").read_text().split()] + sys.argv[2:]
like = " OR ".join(f"u.id::text LIKE '{i}%'" for i in ids)
sql = f"""COPY (SELECT json_build_object('id', u.id, 'name', u.name, 'key', u.name_normalized, 'country', u.country,
 'lat', u.lat, 'lon', u.lon, 'type', u.site_type, 'start', u.period_start, 'end', u.period_end, 'period', u.period_name,
 'source_url', u.source_url, 'scope', u.scope_status, 'reason', u.scope_reason, 'parent', u.parent_site_id,
 'thumb', u.thumbnail_url, 'description', u.description, 'spoken', u.spoken_name,
 'card', (SELECT c.card_description FROM card_stats c WHERE c.site_id = u.id),
 'ids', (SELECT json_agg(json_build_array(e.kind, e.value)) FROM site_external_ids e WHERE e.site_id = u.id),
 'names', (SELECT json_agg(json_build_array(n.name, n.name_type)) FROM unified_site_names n WHERE n.site_id = u.id),
 'children', (SELECT count(*) FROM unified_sites k WHERE k.parent_site_id = u.id),
 'images', (SELECT count(*) FROM wiki_images w WHERE w.site_id = u.id),
 'prov', u.raw_data->'description_provenance', 'raw_keys', (SELECT json_agg(k) FROM jsonb_object_keys(u.raw_data) k))
 FROM unified_sites u WHERE u.source_id = 'ancient_nerds' AND ({like}) ORDER BY u.id) TO STDOUT;"""
r = subprocess.run(["ssh", "ancientnerds", "docker exec -i ancient_nerds_db psql -U ancient_map -d ancient_map -q -At"],
                   input="SET default_transaction_read_only = on;\n" + sql, capture_output=True, text=True, encoding="utf-8")
if r.returncode or r.stderr.strip():
    sys.exit(r.stderr)
rows = [json.loads(l.replace("\\\\", "\\")) for l in r.stdout.splitlines() if l.startswith("{")]
Path(W / sys.argv[1]).write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows), encoding="utf-8")
print(len(rows), "of", len(ids))
