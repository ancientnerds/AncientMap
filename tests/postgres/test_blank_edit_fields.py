# SPDX-License-Identifier: AGPL-3.0-only
"""The editors send "" for a value the site does not have. That stores and erases nothing."""

import json

import pytest
from sqlalchemy import text

from api.routes import sites
from pipeline import database
from tests.postgres.test_site_uploads import EDIT, SITE, _seed, _upload
from tests.postgres.test_site_uploads import client as client
from tests.postgres.test_site_uploads import site_db as site_db
from tests.postgres.test_site_uploads import upload_db as upload_db

pytestmark = pytest.mark.integration


def _site(db, **values):
    sid = _seed(db)
    fields = ", ".join(f"{name} = :{name}" for name in values)
    db.execute(text(f"UPDATE unified_sites SET {fields}"), values)
    db.add(database.UserContribution(name="Submitted", promoted_site_id=sid))
    db.commit()
    return sid


def _full_edit(client, form, sid, **changes):
    """The two callers of a full edit: the popup and the older batch form."""
    if form == "popup":
        return client.put(f"/{sid}", json={**EDIT, **changes})
    if "location" in changes:
        changes["country"] = changes.pop("location")
    return client.post("/batch-update", json=[{"id": sid, **EDIT, **changes}])


def _stored(db, columns):
    row = tuple(db.execute(text(f"SELECT {columns} FROM unified_sites")).one())
    # The radar row of the site is a copy and must agree.
    assert tuple(db.execute(text(f"SELECT {columns} FROM user_contributions")).one()) == row
    return row


@pytest.mark.parametrize("form", ["popup", "batch"])
@pytest.mark.parametrize("country,blank", [(None, ""), (None, "  "), ("Egypt", "")])
def test_a_blank_country_is_stored_as_missing(client, upload_db, form, country, blank):
    sid = _site(upload_db, country=country)
    response = _full_edit(client, form, sid, location=blank)
    assert response.status_code == 200, response.text
    assert _stored(upload_db, "country") == (None,)


def test_a_sparse_edit_clears_the_country_with_a_blank(client, upload_db):
    sid = _site(upload_db, country="Egypt")
    response = client.post("/batch-update", json=[{"id": sid, "changes": {"country": ""}}])
    assert response.status_code == 200, response.text
    assert _stored(upload_db, "country") == (None,)


def test_an_upload_neither_stores_nor_erases_with_a_blank_country(client, upload_db):
    sid = _site(upload_db, country="Egypt")
    response = _upload(client, {"existing_id": sid, "country": ""}, {**SITE, "country": ""})
    assert response.status_code == 200, response.text
    rows = upload_db.execute(text("SELECT name, country FROM unified_sites")).all()
    assert {tuple(row) for row in rows} == {("Old", "Egypt"), ("Gate (East)", None)}


@pytest.mark.parametrize("form", ["popup", "batch"])
@pytest.mark.parametrize("label", [None, "500 BC - 1 AD"])
def test_a_blank_period_keeps_the_stored_year_and_label(client, upload_db, form, label):
    sid = _site(upload_db, period_start=-317, period_name=label)
    response = _full_edit(client, form, sid, period="")
    assert response.status_code == 200, response.text
    assert _stored(upload_db, "period_start, period_name") == (-317, label)


@pytest.mark.parametrize("label", [None, "500 BC - 1 AD"])
def test_the_static_index_names_the_stored_period(client, upload_db, label):
    sid = _site(upload_db, period_start=-317, period_name=label)
    index = sites.PUBLIC_SITES_PATH
    index.write_text(json.dumps({"sites": [{"id": sid, "n": "Old", "pn": "?"}]}), encoding="utf-8")
    assert _full_edit(client, "popup", sid, period="").json()["staticUpdated"] is True
    [site] = json.loads(index.read_text(encoding="utf-8"))["sites"]
    assert (site.get("pn"), site["p"]) == (label, [-317, None])


def test_unknown_still_clears_the_year_of_a_site(client, upload_db):
    sid = _site(upload_db, period_start=-317, period_name=None)
    assert _full_edit(client, "popup", sid, period="Unknown").status_code == 200
    assert _stored(upload_db, "period_start, period_name") == (None, "Unknown")


def test_a_sparse_edit_cannot_submit_a_blank_period(client, upload_db):
    # This form carries only fields the founder changed, and a blank names no band.
    sid = _site(upload_db, period_start=-317, period_name=None)
    response = client.post("/batch-update", json=[{"id": sid, "changes": {"period": " "}}])
    assert response.status_code == 422
    row = upload_db.execute(text("SELECT period_start, period_name FROM unified_sites")).one()
    assert tuple(row) == (-317, None)
