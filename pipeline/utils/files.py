# SPDX-License-Identifier: AGPL-3.0-only
"""Write a file completely or leave the previous one as it was."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

PENDING_SUFFIX = ".tmp"


@contextmanager
def pending_file(dest_path: Path) -> Iterator[Path]:
    """Publish a complete file in one replacement, preserving the old one on failure."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = dest_path.with_name(f".{dest_path.name}.{uuid4().hex}{PENDING_SUFFIX}")
    try:
        yield temp_path
        temp_path.replace(dest_path)
    finally:
        temp_path.unlink(missing_ok=True)


def atomic_write_bytes(dest_path: Path, content: bytes) -> Path:
    """Write bytes to file atomically."""
    dest_path = Path(dest_path)
    with pending_file(dest_path) as temp_path:
        temp_path.write_bytes(content)
    return dest_path


def atomic_write_json(dest_path: Path, data: Any, indent: int | None = None) -> Path:
    """Validate the saved JSON before replacing the previous file."""
    dest_path = Path(dest_path)
    with pending_file(dest_path) as temp_path:
        with temp_path.open("w", encoding="utf-8") as f:
            json.dump(data, f, default=str, ensure_ascii=False, indent=indent)
        with temp_path.open(encoding="utf-8") as f:
            json.load(f)
    return dest_path
