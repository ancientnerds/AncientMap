# SPDX-License-Identifier: AGPL-3.0-only
"""Private, versioned ancient_nerds globe index for checks between full exports.

    python -m pipeline.curated_export build --output output/curated-index
    python -m pipeline.curated_export verify
    python -m pipeline.curated_export check
    python -m pipeline.curated_export rollback --expect-sha256 CURRENT_HASH

The database commands run in the API environment. Build reads just this source in a
single read-only snapshot. Each immutable JSON file contains the compact markers and
the IDs retired at that revision. Its SHA-256 is the source revision, including changes
to names, cards and images even when updated_at stayed the same. Keep the output private.

Consumers call read_index(output) to follow the manifest once and verify the bytes.
Verify works offline. Check compares all exported fields against a fresh database read.
Rollback switches back to the previous verified file, including its scope at the time.
The public mixed-source files, historical pins, scheduled full export and the final
static_export_check.py gate all remain independent.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from pipeline.database import get_session
from pipeline.static_exporter import StaticExporter, preflight, save_json
from pipeline.utils.job_locks import REBUILD_STATIC_JOB, InstanceLock, JobAlreadyRunning
from pipeline.utils.public_sites import not_retired

DEFAULT_OUTPUT = Path("output/curated-index")
SOURCE = "ancient_nerds"
SCHEMA = 1


def _validate(index: dict[str, Any]) -> set[str]:
    sites, retired = index["sites"], index["retired_ids"]
    if not sites or index["count"] != len(sites) or index["by_source"] != {SOURCE: len(sites)}:
        raise ValueError("invalid curated site count")
    if any(row["s"] != SOURCE for row in sites):
        raise ValueError("foreign source in curated index")
    shown = {row["i"] for row in sites}
    ids = shown.union(retired)
    if len(ids) != len(sites) + len(retired) or any(str(UUID(i)) != i for i in ids):
        raise ValueError("duplicate, invalid or retired site in curated index")
    return shown


def _snapshot() -> dict[str, Any]:
    with get_session() as session:
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        census = session.execute(
            text(f"""
                SELECT us.id, {not_retired("us")} AS shown
                FROM unified_sites us WHERE us.source_id = 'ancient_nerds'
            """)
        )
        shown, retired = set(), []
        for row in census:
            if row.shown:
                shown.add(str(row.id))
            else:
                retired.append(str(row.id))
        sites = StaticExporter().site_index_rows(session, curated_only=True)
    index = {
        "sites": sites,
        "count": len(shown),
        "by_source": {SOURCE: len(shown)},
        "retired_ids": sorted(retired),
    }
    if _validate(index) != shown:
        raise ValueError("curated site ids differ from the database census")
    return index


def _digest(index: dict[str, Any]) -> str:
    # Match save_json's compact on-disk encoding exactly.
    data = json.dumps(index, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _manifest(path: Path) -> dict[str, Any]:
    meta = json.loads(path.read_bytes())
    if meta["schema"] != SCHEMA or meta["source"] != SOURCE:
        raise ValueError("unexpected source or schema in curated manifest")
    return meta


def _read(directory: Path, version: dict[str, Any]) -> dict[str, Any]:
    revision = version["sha256"]
    if not re.fullmatch("[0-9a-f]{64}", revision):
        raise ValueError("invalid curated revision")
    data = (directory / f"{revision}.json").read_bytes()
    if hashlib.sha256(data).hexdigest() != revision:
        raise ValueError("curated index checksum mismatch")
    index = json.loads(data)
    _validate(index)
    if index["count"] != version["count"] or len(index["retired_ids"]) != version["retired"]:
        raise ValueError("curated index count differs from the manifest")
    return index


def read_index(output: Path = DEFAULT_OUTPUT) -> dict[str, Any]:
    """Resolve the current version and verify it before returning its markers and retired IDs."""
    directory = output / SOURCE
    return _read(directory, _manifest(directory / "manifest.json")["current"])


def run(
    action: str, output: Path = DEFAULT_OUTPUT, *, expected: str | None = None
) -> dict[str, Any]:
    """Build and rollback share the rebuild lock. Neither writes a database status row."""
    path = output / SOURCE / "manifest.json"
    if action == "verify":
        current = _manifest(path)["current"]
        _read(path.parent, current)
        return current
    if action not in ("build", "check", "rollback"):
        raise ValueError("unknown curated export operation")
    if action != "check":
        preflight([path])
    lock = InstanceLock(REBUILD_STATIC_JOB)
    if not lock.try_acquire():
        raise JobAlreadyRunning(REBUILD_STATIC_JOB)
    try:
        current = None
        if action != "build" or path.exists():
            manifest = _manifest(path)
            current = manifest["current"]
            if action == "rollback":
                if current["sha256"] != expected:
                    raise ValueError("current revision differs from the expected SHA-256")
                previous = manifest["previous"]
                if previous is None:
                    raise ValueError("no previous curated revision")
                _read(path.parent, previous)
                save_json(
                    path, manifest | {"current": previous, "previous": current}, compress=False
                )
                return previous
            _read(path.parent, current)

        index = _snapshot()
        revision = _digest(index)
        if current and current["sha256"] == revision:
            return current
        if action == "check":
            raise ValueError(f"curated export differs from the database revision {revision}")

        version = {
            "sha256": revision,
            "count": index["count"],
            "retired": len(index["retired_ids"]),
            "exported_at": datetime.now(UTC).isoformat(),
        }
        target = path.parent / f"{revision}.json"
        if not target.exists():
            save_json(target, index, compress=False)
        # Never move the pointer until the complete file on disk verifies.
        _read(path.parent, version)
        manifest = {"schema": SCHEMA, "source": SOURCE, "current": version, "previous": current}
        save_json(path, manifest, compress=False)
        return version
    finally:
        lock.release()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("action", choices=("build", "verify", "check", "rollback"))
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--expect-sha256", help="current revision required for rollback")
    args = parser.parse_args(argv)
    if (args.action == "rollback") != (args.expect_sha256 is not None):
        parser.error("--expect-sha256 is required for rollback only")
    try:
        result = run(args.action, args.output, expected=args.expect_sha256)
    except JobAlreadyRunning:
        print("A static export is already running.", file=sys.stderr)
        return 3
    except (ValueError, KeyError, TypeError, OSError, SQLAlchemyError) as exc:
        print(f"Curated export failed. {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"source": SOURCE, **result}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
