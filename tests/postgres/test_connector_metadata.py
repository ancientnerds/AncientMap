# SPDX-License-Identifier: AGPL-3.0-only
"""A failed import must preserve the metadata of the last successful synchronization."""

from datetime import datetime

import pytest
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session

from pipeline.config import settings
from pipeline.database import SourceDatabase, SourceRecord
from pipeline.ingesters.base import ParsedSite
from pipeline.ingesters.dare import DAREIngester

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("case", ["validation", "save", "constraint", "partial", "empty"])
def test_source_sync_describes_only_completed_imports(pg_engine, tmp_path, monkeypatch, case):
    with pg_engine.begin() as conn:
        # The source record references sites. No PostGIS fields are used in this import.
        conn.exec_driver_sql("CREATE TABLE sites (id uuid PRIMARY KEY)")
        SourceDatabase.__table__.create(conn)
        SourceRecord.__table__.create(conn)

    previous_sync = datetime(2020, 1, 1)
    key = DAREIngester.source_id
    with Session(pg_engine) as seed:
        seed.add(SourceDatabase(id=key, name="Test", last_sync=previous_sync, record_count=1))
        seed.add(
            SourceRecord(
                source_database_id=key,
                source_record_id="1",
                original_name="Old",
                attribution="Test",
            )
        )
        seed.commit()

    monkeypatch.setattr(settings.pipeline, "data_raw_dir", tmp_path)
    invalid = ParsedSite(source_id="1", name="", lat=1, lon=0)
    valid = ParsedSite(source_id="1", name="New", lat=1, lon=0)
    if case == "constraint":
        valid.name = "x" * 501  # source_records.original_name is varchar(500).
    records = {"validation": [invalid], "partial": [invalid, valid], "empty": []}.get(case, [valid])
    with Session(pg_engine) as writer:
        ingester = DAREIngester(session=writer)
        monkeypatch.setattr(ingester, "fetch", lambda: tmp_path / "synthetic.json")
        monkeypatch.setattr(ingester, "parse", lambda path: iter(records))
        if case == "save":
            save = ingester.save_source_record

            def fail_after_update(site):
                save(site)
                raise ValueError("failed after preparing the update")

            monkeypatch.setattr(ingester, "save_source_record", fail_after_update)
        if case == "constraint":
            with pytest.raises(DataError):
                ingester.run()
        else:
            result = ingester.run()
            assert result.success is (case in {"partial", "empty"})

        # A separate transaction observes only committed writes.
        with Session(pg_engine) as reader:
            source = reader.get(SourceDatabase, key)
            assert source.record_count == (0 if case == "empty" else 1)
            if case in {"partial", "empty"}:
                assert source.last_sync > previous_sync
            else:
                assert source.last_sync == previous_sync
            assert reader.query(SourceRecord).one().original_name == (
                "New" if case == "partial" else "Old"
            )
