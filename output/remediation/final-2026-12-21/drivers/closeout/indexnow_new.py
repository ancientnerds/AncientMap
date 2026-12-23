"""Announce the pages of the sites added on 22 December 2026 (D164) to IndexNow. Runs in the API container
after the export: scp, `docker cp … ancient_nerds_api:/tmp/y.py`, `docker exec ancient_nerds_api python /tmp/y.py`.
`--dry` prints the addresses only."""

import sys

from pipeline.database import get_session
from pipeline.indexnow import page_url, paths_for, submit
from sqlalchemy import text

with get_session() as s:
    rows = s.execute(
        text(
            "SELECT country, name, id::text FROM unified_sites WHERE source_id = 'ancient_nerds' "
            "AND source_record_id LIKE 'd57-%' AND created_at > '2026-12-21' "
            "AND scope_status IS DISTINCT FROM 'retired' ORDER BY name"
        )
    ).fetchall()
urls = [page_url(p) for p in paths_for([], [], [], [tuple(r) for r in rows])]
print("\n".join(urls))
print(len(rows), "sites,", len(urls), "addresses", "" if "--dry" in sys.argv else submit(urls))
