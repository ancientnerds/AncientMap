"""Announce the pages whose site the journal changed since a time to IndexNow, with the old names' addresses left out (they redirect).
Runs in the API container after the export: scp, `docker cp … ancient_nerds_api:/tmp/z.py`,
`docker exec ancient_nerds_api python /tmp/z.py 2026-12-25T07:30`. `--dry` prints the addresses only."""

import sys

from pipeline.database import get_session
from pipeline.indexnow import page_url, paths_for, submit
from sqlalchemy import text

with get_session() as s:
    rows = s.execute(
        text(
            "SELECT country, name, id::text FROM unified_sites WHERE source_id = 'ancient_nerds' "
            "AND scope_status IS DISTINCT FROM 'retired' AND id::text IN "
            "(SELECT site_id_ref::text FROM remediation_change_log WHERE applied_at > cast(:since AS timestamptz)) ORDER BY name"
        ),
        {"since": sys.argv[1]},
    ).fetchall()
urls = [page_url(p) for p in paths_for([], [], [], [tuple(r) for r in rows])]
print("\n".join(urls))
print(len(rows), "sites,", len(urls), "addresses", "" if "--dry" in sys.argv else submit(urls))
