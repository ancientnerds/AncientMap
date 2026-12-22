"""The writers of the picture and alias lanes start from their own path, whatever the caller's PYTHONPATH is."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "tool",
    [
        "gallery_audit/chunk_writer.py",
        "gallery_audit/persist_verdicts.py",
        "import_hero/insert_writer.py",
        "web_server.py",
    ],
)
def test_the_tool_starts_without_a_python_path(tool: str) -> None:
    env = {name: value for name, value in os.environ.items() if name != "PYTHONPATH"}
    done = subprocess.run(
        [sys.executable, "-X", "utf8", str(ROOT / "scripts" / "remediation" / tool), "--help"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=80,
    )
    assert done.returncode == 0, done.stderr[-600:]
    assert "usage:" in done.stdout
