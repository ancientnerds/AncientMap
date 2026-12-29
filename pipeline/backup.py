"""
Backup utilities for AncientMap database operations.
Automatically creates backups before destructive operations.
"""

import json
import os
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from loguru import logger

from pipeline.config import settings
from pipeline.utils.files import atomic_write_json


@dataclass
class BackupResult:
    success: bool
    backup_id: str
    database_path: Path | None = None
    contributions_path: Path | None = None
    error: str | None = None


# VPS paths
BACKUP_DIR = Path("/var/www/ancientnerds/backups")
DATA_DIR = Path("/var/www/ancientnerds.com/data")

# Fallback for local development
if not BACKUP_DIR.parent.exists():
    BACKUP_DIR = Path("backups/production")
    DATA_DIR = Path("data")


def _run_postgres(tool: str, *args: str, stdout=None) -> None:
    """Target the loader's database and keep credentials out of the command line."""
    db = settings.database
    subprocess.run(
        [tool, "-U", db.user, "-h", db.host, "-p", str(db.port), "-d", db.db, *args],
        stdout=stdout,
        env={**os.environ, "PGPASSWORD": db.password},
        check=True,
    )


def _read_contributions(path: Path) -> bytes:
    """Validate the legacy list of submissions and preserve its original bytes."""
    data = path.read_bytes()
    submissions = json.loads(data.decode("utf-8"))
    if not isinstance(submissions, list) or not all(isinstance(s, dict) for s in submissions):
        raise ValueError(f"Expected a list of contributions in {path}")
    return data


def _parts_record(timestamp: str) -> Path:
    """Names the parts a complete backup holds. Backups from before 2026-12-29 have none."""
    return BACKUP_DIR / f"parts_{timestamp}.json"


def create_backup(include_db: bool = True, include_contributions: bool = True) -> BackupResult:
    """Create backup of database and/or contributions before destructive ops.

    Args:
        include_db: Whether to backup the PostgreSQL database
        include_contributions: Whether to backup contributions.json

    Returns:
        BackupResult with paths to created backups and success status
    """
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    contrib_src = DATA_DIR / "contributions.json"
    if not include_db and not include_contributions:
        return BackupResult(False, timestamp, error="No backup component selected")
    if include_contributions and not contrib_src.exists():
        if not include_db:
            return BackupResult(False, timestamp, error="No contributions.json found")
        logger.info("No contributions.json found (OK if new install)")
        include_contributions = False

    db_dst = BACKUP_DIR / f"database_{timestamp}.dump"
    contrib_dst = BACKUP_DIR / f"contributions_{timestamp}.json"
    if db_dst.exists() or contrib_dst.exists():
        return BackupResult(False, timestamp, error=f"Backup already exists for {timestamp}")

    result = BackupResult(success=True, backup_id=timestamp)
    operation = "contributions backup"
    try:
        # Stage each file on the same volume. Linking a complete file cannot
        # overwrite an archive that another run created in the meantime.
        with TemporaryDirectory(dir=BACKUP_DIR) as staging:
            pending_db = Path(staging) / db_dst.name
            pending_contrib = Path(staging) / contrib_dst.name
            if include_contributions:
                pending_contrib.write_bytes(_read_contributions(contrib_src))
            if include_db:
                operation = "pg_dump"
                with pending_db.open("wb") as f:
                    _run_postgres("pg_dump", "-Fc", stdout=f)
                if not pending_db.stat().st_size:
                    raise OSError("empty archive")
                db_dst.hardlink_to(pending_db)
                result.database_path = db_dst
                logger.info(f"Backed up database -> {db_dst}")
            if include_contributions:
                operation = "contributions backup"
                contrib_dst.hardlink_to(pending_contrib)
                result.contributions_path = contrib_dst
                logger.info(f"Backed up contributions.json -> {contrib_dst}")
            operation = "backup record"
            parts = {"database": include_db, "contributions": include_contributions}
            atomic_write_json(_parts_record(timestamp), parts)
    except (OSError, ValueError, subprocess.CalledProcessError) as e:
        result.success = False
        result.error = f"{operation} failed: {e}"
        logger.error(result.error)

    return result


def list_backups() -> list[tuple[str, dict[str, Path]]]:
    """List available backups.

    Returns:
        List of tuples (timestamp, {type: path}) sorted by timestamp descending
    """
    if not BACKUP_DIR.exists():
        return []

    backups: dict[str, dict[str, Path]] = {}

    # Find database backups
    for f in BACKUP_DIR.glob("database_*.dump"):
        ts = f.stem.replace("database_", "")
        backups.setdefault(ts, {})["database"] = f

    # Find contributions backups
    for f in BACKUP_DIR.glob("contributions_*.json"):
        ts = f.stem.replace("contributions_", "")
        backups.setdefault(ts, {})["contributions"] = f

    return sorted(backups.items(), reverse=True)


def restore_backup(
    timestamp: str, restore_db: bool = True, restore_contributions: bool = True
) -> bool:
    """Restore from a specific backup.

    Args:
        timestamp: Backup timestamp (e.g., "20260126_143022")
        restore_db: Whether to restore database
        restore_contributions: Whether to restore contributions.json

    Returns:
        True if restore succeeded
    """
    if not restore_db and not restore_contributions:
        logger.error("No restore component selected")
        return False
    db_src = BACKUP_DIR / f"database_{timestamp}.dump"
    contrib_src = BACKUP_DIR / f"contributions_{timestamp}.json"
    if restore_db and (not db_src.is_file() or not db_src.stat().st_size):
        logger.error(f"Missing or empty database backup for {timestamp}")
        return False
    if restore_db and restore_contributions and _parts_record(timestamp).is_file():
        held = json.loads(_parts_record(timestamp).read_text(encoding="utf-8"))
        if not held["contributions"]:
            logger.info(f"Backup {timestamp} was made without contributions.json")
            restore_contributions = False
    if restore_contributions and not contrib_src.is_file():
        logger.error(
            f"No contributions backup found for {timestamp}. "
            "Use --no-contributions to restore the database alone."
        )
        return False

    try:
        contributions = _read_contributions(contrib_src) if restore_contributions else None
    except (OSError, ValueError) as e:
        logger.error(f"Cannot restore contributions: {e}")
        return False
    if restore_db:
        try:
            _run_postgres("pg_restore", "-c", str(db_src))
        except (OSError, subprocess.CalledProcessError) as e:
            logger.error(f"pg_restore failed: {e}")
            return False
        logger.info(f"Restored database from {db_src}")

    if contributions is not None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=DATA_DIR) as staging:
            pending = Path(staging) / "contributions.json"
            pending.write_bytes(contributions)
            pending.replace(DATA_DIR / pending.name)
        logger.info(f"Restored contributions.json from {contrib_src}")

    return True


def cleanup_old_backups(keep_count: int = 10):
    """Remove old backups, keeping the most recent ones.

    Args:
        keep_count: Number of backups to keep
    """
    if not BACKUP_DIR.exists():
        return

    # Cleanup database backups
    db_files = sorted(BACKUP_DIR.glob("database_*.dump"), reverse=True)
    for f in db_files[keep_count:]:
        f.unlink()
        logger.info(f"Removed old backup: {f}")

    # Cleanup contributions backups
    contrib_files = sorted(BACKUP_DIR.glob("contributions_*.json"), reverse=True)
    for f in contrib_files[keep_count:]:
        f.unlink()
        logger.info(f"Removed old backup: {f}")

    remaining = {_parts_record(timestamp) for timestamp, _ in list_backups()}
    for f in BACKUP_DIR.glob("parts_*.json"):
        if f not in remaining:
            f.unlink()
