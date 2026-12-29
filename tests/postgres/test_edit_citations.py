# SPDX-License-Identifier: AGPL-3.0-only
"""A replaced description keeps exactly the citations whose [n] marker it still carries."""

import json

import pytest
from sqlalchemy import text

from api.routes import sites
from api.services import snapshots
from tests.postgres.test_site_uploads import EDIT, _seed
from tests.postgres.test_site_uploads import client as client
from tests.postgres.test_site_uploads import site_db as site_db
from tests.postgres.test_site_uploads import upload_db as upload_db

pytestmark = pytest.mark.integration

OLD_TEXT = "The gate is old [1]. It was rebuilt [2][3]."
CITATIONS = [
    {"n": n, "url": f"https://example.org/{n}", "title": f"Quelle „{n}“", "domain": "example.org"}
    for n in (1, 2, 3)
]
NOTE = {"note": "kept"}


def _site(db, description=OLD_TEXT):
    sid = _seed(db)
    db.execute(
        text("UPDATE unified_sites SET description = :text, raw_data = CAST(:raw AS jsonb)"),
        {
            "text": description,
            "raw": json.dumps({**NOTE, "description_citations": CITATIONS}),
        },
    )
    db.commit()
    return sid


def _edit(client, form, sid, description):
    if form == "popup":
        return client.put(f"/{sid}", json={**EDIT, "description": description})
    new = {"description": description}
    new = {"changes": new} if form == "sparse" else {**EDIT, **new}
    return client.post("/batch-update", json=[{"id": sid, **new}])


def _raw(db):
    return db.scalar(text("SELECT raw_data FROM unified_sites"))


@pytest.mark.parametrize("form", ["popup", "batch", "sparse"])
def test_every_edit_form_drops_the_sources_the_new_text_does_not_name(client, upload_db, form):
    sid = _site(upload_db)
    response = _edit(client, form, sid, "It was rebuilt [3]. The gate is old [1].")
    assert response.status_code == 200, response.text
    assert _raw(upload_db) == {**NOTE, "description_citations": [CITATIONS[0], CITATIONS[2]]}


@pytest.mark.parametrize(
    ("description", "kept"),
    [
        ("The gate is very old [1]. It was rebuilt [2][3].", [1, 2, 3]),
        ("It was rebuilt [2][3].", [2, 3]),
        # CitationText.tsx links [n] only. It prints a group as plain text, without a source.
        ("The gate is old [1, 2]. It was rebuilt [3].", [3]),
        ("Dated to 1 BC (2) with layer [13].", []),
        ("A new text without sources.", []),
        ("", []),
        (None, []),
    ],
)
def test_a_new_text_keeps_only_the_citations_it_names(client, upload_db, description, kept):
    sid = _site(upload_db)
    response = _edit(client, "sparse", sid, description)
    assert response.status_code == 200, response.text
    cited = [entry for entry in CITATIONS if entry["n"] in kept]
    # Like the citation repair of 2026-09-25: no cited source leaves no key.
    assert _raw(upload_db) == {**NOTE, **({"description_citations": cited} if cited else {})}


@pytest.mark.parametrize("form", ["popup", "batch", "sparse"])
def test_an_edit_that_keeps_the_text_keeps_even_unnamed_citations(client, upload_db, form):
    text_without_two = "The gate is old [1]."
    sid = _site(upload_db, text_without_two)
    if form == "sparse":
        response = client.post("/batch-update", json=[{"id": sid, "changes": {"title": "Gate"}}])
    else:
        response = _edit(client, form, sid, text_without_two)
    assert response.status_code == 200, response.text
    assert _raw(upload_db) == {**NOTE, "description_citations": CITATIONS}


@pytest.mark.parametrize("form", ["popup", "batch"])
@pytest.mark.parametrize(("stored", "sent"), [(None, ""), ("", None), ("", "")])
def test_a_blank_form_field_is_no_new_text_for_a_site_without_one(
    client, upload_db, form, stored, sent
):
    # The popup shows a missing description as "" and sends that with every other change.
    sid = _site(upload_db, stored)
    assert _edit(client, form, sid, sent).status_code == 200
    assert _raw(upload_db) == {**NOTE, "description_citations": CITATIONS}


@pytest.mark.parametrize(
    ("description", "kept"),
    [(OLD_TEXT, [1, 2, 3]), ("It was rebuilt [2].", [2]), ("A new text without sources.", [])],
)
def test_the_static_index_pairs_the_text_with_its_stored_citations(
    client, upload_db, description, kept
):
    sid = _site(upload_db)
    index = sites.PUBLIC_SITES_PATH
    entry = {"i": sid, "n": "Old", "d": OLD_TEXT, "dc": CITATIONS}
    index.write_text(json.dumps({"sites": [entry]}), encoding="utf-8")
    assert _edit(client, "popup", sid, description).json()["staticUpdated"] is True
    [site] = json.loads(index.read_text(encoding="utf-8"))["sites"]
    assert site["d"] == description
    # The key is absent without a citation, as in the export.
    assert site.get("dc", []) == [entry for entry in CITATIONS if entry["n"] in kept]


@pytest.mark.parametrize("raw", ["null", '{"note": "kept"}', '{"description_citations": null}'])
def test_a_site_without_a_citation_list_keeps_its_metadata(client, upload_db, raw):
    sid = _site(upload_db)
    upload_db.execute(text("UPDATE unified_sites SET raw_data = CAST(:r AS jsonb)"), {"r": raw})
    upload_db.commit()
    assert _edit(client, "popup", sid, "New text [1].").status_code == 200
    assert upload_db.scalar(text("SELECT raw_data::text FROM unified_sites")) == raw


def test_a_missing_raw_data_stays_missing(client, upload_db):
    sid = _site(upload_db)
    upload_db.execute(text("UPDATE unified_sites SET raw_data = NULL"))
    upload_db.commit()
    assert _edit(client, "popup", sid, "New text [1].").status_code == 200
    assert upload_db.scalar(text("SELECT raw_data IS NULL FROM unified_sites"))


def test_the_undo_of_an_edit_restores_the_text_with_its_citations(client, upload_db):
    sid = _site(upload_db)
    response = _edit(client, "sparse", sid, "The gate is old [1].")
    assert response.status_code == 200, response.text
    assert _raw(upload_db)["description_citations"] == CITATIONS[:1]
    upload_db.commit()

    snap = response.json()["snapshot_id"]
    (site,) = client.get(f"/snapshots/{snap}/preview").json()["sites"]
    assert {field["field"] for field in site["fields"]} == {"description", "description_citations"}
    assert client.post(f"/snapshots/{snap}/restore").status_code == 200
    assert _raw(upload_db) == {**NOTE, "description_citations": CITATIONS}
    assert upload_db.scalar(text("SELECT description FROM unified_sites")) == OLD_TEXT


def test_a_failed_batch_leaves_the_citations_with_the_old_text(client, upload_db):
    sid = _site(upload_db)
    snapshots.export_file_snapshot.side_effect = OSError("no space")
    assert _edit(client, "sparse", sid, "A new text without sources.").status_code == 500
    assert _raw(upload_db) == {**NOTE, "description_citations": CITATIONS}
    assert upload_db.scalar(text("SELECT description FROM unified_sites")) == OLD_TEXT


def test_a_popup_edit_without_a_description_keeps_the_stored_text(client, upload_db):
    # The popup leaves an unchanged text out: it can show the shortened text of an old version.
    sid = _site(upload_db)
    assert "description" not in EDIT
    response = client.put(f"/{sid}", json=EDIT)
    assert response.status_code == 200, response.text
    assert upload_db.scalar(text("SELECT name FROM unified_sites")) == EDIT["title"]
    assert upload_db.scalar(text("SELECT description FROM unified_sites")) == OLD_TEXT
    assert _raw(upload_db)["description_citations"] == CITATIONS
