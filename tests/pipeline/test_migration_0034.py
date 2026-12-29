# SPDX-License-Identifier: AGPL-3.0-only
"""Migration 0034: the Mycenaean Atlas is CC BY-SA 4.0, in the config and in the stored row."""

import sqlite3
from pathlib import Path

from pipeline.unified_loader import SOURCE_CONFIG

PATH = Path(__file__).resolve().parents[2] / (
    "migrations/0034_source_meta_mycenaean_atlas_licence.sql"
)


def test_the_stored_licence_follows_the_source_config():
    assert SOURCE_CONFIG["mycenaean_atlas"]["license"] == "CC BY-SA 4.0"
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE source_meta (id TEXT PRIMARY KEY, license TEXT)")
    db.executemany(
        "INSERT INTO source_meta VALUES (?, ?)",
        [("mycenaean_atlas", "CC BY 4.0"), ("luwian_atlas", "CC BY 4.0")],
    )
    for _ in range(2):
        db.executescript(PATH.read_text(encoding="utf-8"))
        assert dict(db.execute("SELECT id, license FROM source_meta")) == {
            "mycenaean_atlas": SOURCE_CONFIG["mycenaean_atlas"]["license"],
            "luwian_atlas": "CC BY 4.0",
        }
