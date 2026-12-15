"""Export the curated sites as the GeoJSON of the "Ancient Sites" layer for God's Eye View.

Facts only, under CC BY 4.0 (owner decision 2026-10-11): name, position, site type, start year,
era bucket, country, Wikidata QID and the canonical ancientnerds.com page. Descriptions (mostly
Wikipedia-derived, CC BY-SA), images (per-file Commons credits) and card texts are never exported.

Reads production read-only over the project's one transport (`scripts/remediation/prod_write.py`)
and applies the platform's one "shown" predicate, so a retired site never leaves.

    ./.venv/Scripts/python.exe scripts/export_gods_eye_view_layer.py OUT.geojsonl

The file is GeoJSON Lines, one Feature per line, the format of God's Eye View's bundled
snapshots (`src/data/local_data/dams/dams.geojsonl`). Licence and attribution travel in the
snapshot's README there, not in the file.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "remediation"))

from prod_write import jsonl_lines, send  # noqa: E402

from pipeline.sites_html_renderer import encode_path, site_path  # noqa: E402
from pipeline.utils.public_sites import not_retired  # noqa: E402

SITE_ORIGIN = "https://ancientnerds.com"
SQL = f"""
SELECT json_build_object(
    'id', u.id, 'name', u.name, 'lat', u.lat, 'lon', u.lon, 'type', u.site_type,
    'start', u.period_start, 'era', u.period_name, 'country', u.country,
    'qid', (SELECT min(e.value) FROM site_external_ids e
            WHERE e.site_id = u.id AND e.kind = 'wikidata_qid'))
FROM unified_sites u
WHERE u.source_id = 'ancient_nerds' AND {not_retired("u")}
ORDER BY u.id;
"""


def feature(row: dict) -> dict:
    """One GeoJSON point feature; absent facts are left out rather than written as null."""
    props = {
        "name": row["name"],
        "type": row["type"],
        "start_year": row["start"],
        "era": None if row["era"] == "Undated" else row["era"],
        "country": row["country"],
        "wikidata": row["qid"],
        "url": SITE_ORIGIN + encode_path(site_path(row["country"], row["name"], row["id"])),
    }
    return {
        "type": "Feature",
        "id": row["id"],
        "geometry": {"type": "Point", "coordinates": [round(row["lon"], 5), round(row["lat"], 5)]},
        "properties": {k: v for k, v in props.items() if v is not None},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("out", type=Path, help="GeoJSON Lines file to write")
    args = parser.parse_args()

    proc = send(SQL, rows=True, timeout=300)
    if proc.returncode != 0:
        print(proc.stderr, file=sys.stderr)
        return 1
    rows = [json.loads(line) for line in jsonl_lines(proc.stdout) if line.strip()]
    lines = (json.dumps(feature(r), ensure_ascii=False, separators=(",", ":")) for r in rows)
    data = "".join(line + "\n" for line in lines).encode("utf-8")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(data)
    print(f"{len(rows)} features, {len(data)} bytes, sha256 {hashlib.sha256(data).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
