# SPDX-License-Identifier: AGPL-3.0-only
"""restore-all-uploads undoes today's uploads for every site that still exists.

It is an UPDATE. A site deleted since its snapshot comes back through that snapshot's own
restore, so it is counted in the answer and must not block all the others.
"""

import pytest
from sqlalchemy import text

from tests.postgres.test_site_uploads import SITE, SOURCE, _seed, _suppress_write, _upload
from tests.postgres.test_site_uploads import client as client
from tests.postgres.test_site_uploads import site_db as site_db
from tests.postgres.test_site_uploads import upload_db as upload_db

pytestmark = pytest.mark.integration


def _names(db):
    return sorted(db.scalars(text("SELECT name FROM unified_sites")))


def _break(client, source, *ids):
    rows = [{"existing_id": sid, "name": "Broken"} for sid in ids]
    response = client.post("/batch-upload", json={"sites": rows, "target_source": source})
    assert response.status_code == 200, response.text


def test_a_replaced_source_does_not_block_the_undo_of_another_upload(client, upload_db):
    curated = _seed(upload_db, "Keep", "lyra")
    _seed(upload_db, "Replaced")
    assert _upload(client, SITE, replace=True).status_code == 200
    _break(client, "lyra", curated)
    response = client.post("/snapshots/restore-all-uploads")
    assert response.status_code == 200, response.text
    assert response.json() == {"restored": 1, "missing": 1}
    assert _names(upload_db) == ["Gate (East)", "Keep"]


def test_a_site_deleted_after_the_upload_does_not_block_the_others(client, upload_db):
    keep, gone = _seed(upload_db, "Keep"), _seed(upload_db, "Gone")
    _break(client, SOURCE, keep, gone)
    assert client.delete(f"/{gone}").status_code == 200
    response = client.post("/snapshots/restore-all-uploads")
    assert response.status_code == 200, response.text
    assert response.json() == {"restored": 1, "missing": 1}
    assert _names(upload_db) == ["Keep"]


def test_a_deleted_site_does_not_excuse_an_existing_one_that_was_not_restored(client, upload_db):
    keep, gone = _seed(upload_db, "Keep"), _seed(upload_db, "Gone")
    _break(client, SOURCE, keep, gone)
    assert client.delete(f"/{gone}").status_code == 200
    _suppress_write(upload_db, "UPDATE")
    response = client.post("/snapshots/restore-all-uploads")
    assert response.status_code == 409
    assert _names(upload_db) == ["Broken"]
