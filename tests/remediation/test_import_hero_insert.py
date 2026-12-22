# SPDX-License-Identifier: AGPL-3.0-only
"""The INSERT lane: a row for the picture the owner linked, and the guards that keep it one row.

The shared writer writes conditional UPDATEs through `apply_remediation_change()` and its lint
refuses an INSERT, so the `no_target_row` sites could not be given the owner's picture. This lane
creates the row and its journal rows in one transaction instead - no migration, because the journal
has the columns for it - and undoes it with a DELETE named by the triple it wrote.
"""

from __future__ import annotations

import json
import socket
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
for _p in (REPO, REPO / "scripts" / "remediation"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from import_hero import insert as IN  # noqa: E402
from served_image import state as ST  # noqa: E402

SITE_A = "11111111-1111-1111-1111-111111111111"
SITE_B = "22222222-2222-2222-2222-222222222222"
SITE_C = "33333333-3333-3333-3333-333333333333"

FILENAME = "Area archeologica di Herakleia e Siris - 3.webp"
ORIGINAL = (
    "https://upload.wikimedia.org/wikipedia/commons/1/1e/"
    "Area_archeologica_di_Herakleia_e_Siris_-_3.jpg"
)
COMMONS_PAGE = (
    "https://commons.wikimedia.org/wiki/File:Area_archeologica_di_Herakleia_e_Siris_-_3.jpg"
)

VALUES = {
    "filename": FILENAME,
    "original_url": ORIGINAL,
    "commons_page_url": COMMONS_PAGE,
    "title": "Area archeologica di Herakleia e Siris",
    "author": "Alessandro Antonelli",
    "author_url": "https://commons.wikimedia.org/wiki/User:Una_giornata_uggiosa_%2794",
    "license": "CC BY 3.0",
    "license_url": "https://creativecommons.org/licenses/by/3.0",
    "width": "1600",
    "height": "1200",
    "file_size_bytes": "548938",
}


def _values_of(sql: str) -> list[str]:
    """The values of the first planned row, split at the commas that separate them.

    A URL, a file name and the JSON evidence all carry commas of their own, so the split has to
    know about quotes: counting commas alone read 24 values where the column list names 19.
    """
    body = sql.split(") VALUES\n", 1)[1].splitlines()[0].strip().rstrip(";")
    assert body.startswith("(") and body.endswith(")"), body[:80]
    body = body[1:-1]
    parts: list[str] = []
    current: list[str] = []
    in_string = False
    index = 0
    while index < len(body):
        char = body[index]
        if in_string:
            if char == "'":
                if body[index + 1 : index + 2] == "'":  # an escaped quote
                    current.append("''")
                    index += 2
                    continue
                in_string = False
            current.append(char)
        elif char == "'":
            in_string = True
            current.append(char)
        elif char == ",":
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(char)
        index += 1
    parts.append("".join(current).strip())
    return parts


def _row(
    row_id: int, site_id: str, *, hero: bool = False, excluded: bool = False
) -> dict[str, Any]:
    return {
        "id": row_id,
        "site_id": site_id,
        "filename": "hero.webp",
        "original_url": f"https://upload.wikimedia.org/wikipedia/commons/9/99/{row_id}.jpg",
        "commons_page_url": None,
        "title": None,
        "author": None,
        "author_url": None,
        "license": None,
        "license_url": None,
        "width": 800,
        "height": 600,
        "file_size_bytes": 12_345,
        "is_hero": hero,
        "is_excluded": excluded,
    }


def _site(site_id: str, thumbnail: str | None) -> dict[str, Any]:
    return {
        "id": site_id,
        "name": "Herakleia Siris",
        "source_url": "https://en.wikipedia.org/wiki/Herakleia_Siris",
        "thumbnail_url": thumbnail,
    }


def _state(*, rows: dict[str, list[dict[str, Any]]], thumbs: dict[str, str | None]) -> ST.State:
    return ST.State(
        sites={sid: _site(sid, thumbs.get(sid)) for sid in (SITE_A, SITE_B, SITE_C)},
        rows=rows,
        retired=(),
        read_at="2026-10-06T00:00:00Z",
        sha256="0" * 64,
    )


def _refusal(site_id: str, reason: str = "no_target_row") -> dict[str, Any]:
    return {"site_id": site_id, "reason": reason, "detail": ""}


def _fetched(*site_ids: str) -> dict[str, dict[str, str]]:
    return {sid: dict(VALUES) for sid in site_ids}


class TestThePlanOfTheInsertWave:
    def test_a_no_target_row_site_with_a_fetched_file_becomes_one_insert(self) -> None:
        state = _state(rows={SITE_A: [_row(7, SITE_A, hero=True)]}, thumbs={SITE_A: "/x/hero.webp"})
        planned = IN.plan(state, [_refusal(SITE_A)], fetched=_fetched(SITE_A))
        assert len(planned.inserts) == 1 and not planned.refusals
        row = planned.inserts[0]
        assert row.site_id == SITE_A
        assert [row.values[c] for c in IN.INSERT_COLUMNS] == [VALUES[c] for c in IN.INSERT_COLUMNS]
        # the row that gives up the flag, and the thumbnail that follows the new row
        assert row.demoted_id == "7"
        assert row.new_thumbnail == f"/data/images/wiki/{SITE_A[:8]}/{FILENAME}"
        assert row.thumbnail_changes is True
        # 14 written columns + demotion + thumbnail
        assert row.journal_rows == 16
        assert len(IN.JOURNAL_COLUMNS) == 14

    def test_an_empty_thumbnail_is_planned_as_the_empty_string_it_is(self) -> None:
        """Guard 5 compares the stored thumbnail with IS DISTINCT FROM: an empty string planned as
        NULL would refuse the site's first row at rehearsal (Temple of Diana, 2026-10-24)."""
        state = _state(rows={SITE_A: []}, thumbs={SITE_A: ""})
        planned = IN.plan(state, [_refusal(SITE_A)], fetched=_fetched(SITE_A))
        [row] = planned.inserts
        assert row.old_thumbnail == "" and row.thumbnail_changes is True

    def test_a_site_with_no_row_at_all_stays_with_the_owners_decision(self) -> None:
        """2026-10-05 (18:32): a site with only a `thumbnail_url` gets no gallery image made up."""
        state = _state(rows={SITE_A: []}, thumbs={SITE_A: "/x/whatever.webp"})
        planned = IN.plan(state, [_refusal(SITE_A)], fetched=_fetched(SITE_A))
        assert not planned.inserts
        assert [r.reason for r in planned.refusals] == ["no_row_at_all"]
        assert "2026-10-05" in planned.refusals[0].detail

    def test_a_site_that_shows_nothing_at_all_gets_its_first_row(self) -> None:
        """The owner's decision of 2026-10-06 extends the rule: its reason - a site keeps the
        picture it already shows - holds only where it shows one. Measured on the read `b053ac17`
        (2026-10-06, 4,900 shown sites), 1,144 sites have neither a row nor a `thumbnail_url`, so
        they show nothing at all; for those the first row is what the page needs.

        The row is journalled with the refusal's own words, never with the 2025 import's: nothing
        in this wave came from the import, and a journal that says otherwise is not an audit."""
        state = _state(rows={SITE_A: []}, thumbs={SITE_A: None})
        refusal = {
            **_refusal(SITE_A),
            "source": "a model judged this file 'depicts' and the site showed nothing at all",
            "evidence_source": "the candidate search's confirmed verdict",
        }
        planned = IN.plan(state, [refusal], fetched=_fetched(SITE_A))
        assert not planned.refusals
        assert len(planned.inserts) == 1
        row = planned.inserts[0]
        assert row.reason == refusal["source"]
        assert row.evidence[0]["source"] == refusal["evidence_source"]
        # nothing to demote, and the thumbnail the page had (none) is replaced by the new row's file
        assert row.demoted_id is None
        assert row.old_thumbnail is None
        assert row.new_thumbnail == f"/data/images/wiki/{SITE_A[:8]}/{FILENAME}"
        assert row.thumbnail_changes is True
        # 14 written columns, no demotion, the thumbnail change
        assert row.journal_rows == 15

    def test_a_site_whose_fetch_was_refused_is_refused_by_name(self) -> None:
        """A row cannot name a file that is not on disk."""
        state = _state(rows={SITE_A: [_row(7, SITE_A)]}, thumbs={SITE_A: None})
        planned = IN.plan(state, [_refusal(SITE_A)], fetched={})
        assert not planned.inserts
        assert [r.reason for r in planned.refusals] == ["not_fetched"]

    def test_a_site_that_has_no_hero_row_yet_needs_no_demotion(self) -> None:
        state = _state(rows={SITE_A: [_row(7, SITE_A)]}, thumbs={SITE_A: "/x/hero.webp"})
        row = IN.plan(state, [_refusal(SITE_A)], fetched=_fetched(SITE_A)).inserts[0]
        assert row.demoted_id is None
        assert row.journal_rows == 15

    def test_only_no_target_row_refusals_are_candidates(self) -> None:
        state = _state(rows={SITE_A: [_row(7, SITE_A)]}, thumbs={SITE_A: None})
        planned = IN.plan(
            state, [_refusal(SITE_A, "local_file_too_small")], fetched=_fetched(SITE_A)
        )
        assert not planned.inserts and not planned.refusals

    def test_an_empty_plan_is_refused_by_name(self, tmp_path: Path) -> None:
        empty = IN.InsertPlan(inserts=[])
        with pytest.raises(IN.ImportHeroError, match="no row"):
            IN.write_chunks(empty, tmp_path / "run")
        with pytest.raises(IN.ImportHeroError, match="per_chunk"):
            IN.chunks_of(
                IN.InsertPlan(
                    inserts=[
                        IN.plan(
                            _state(rows={SITE_A: [_row(1, SITE_A)]}, thumbs={SITE_A: None}),
                            [_refusal(SITE_A)],
                            fetched=_fetched(SITE_A),
                        ).inserts[0]
                    ]
                ),
                "run",
                per_chunk=0,
            )


#: A public-domain file as the manifest carries it: no author, no author page, no licence page.
FREE_VALUES = {
    **VALUES,
    "license": "Public domain",
    "author": "",
    "author_url": "",
    "license_url": "",
}


class TestAFileWithoutACredit:
    """D18 with X4 (2026-10-08): the credit columns a licence does not demand are NULL in the row,
    the form `wiki_images` already holds them in (no row has the empty string)."""

    def _plan(self, values: dict[str, str]) -> IN.InsertPlan:
        state = _state(rows={SITE_A: [_row(7, SITE_A)]}, thumbs={SITE_A: None})
        return IN.plan(state, [_refusal(SITE_A)], fetched={SITE_A: values})

    def test_the_manifests_empty_credit_becomes_none_in_the_planned_row(self) -> None:
        row = self._plan(FREE_VALUES).inserts[0]
        assert (row.values["author"], row.values["author_url"], row.values["license_url"]) == (
            None,
            None,
            None,
        )
        assert row.values["license"] == "Public domain"
        # every other column stays the manifest's text
        assert row.values["filename"] == FILENAME and row.values["width"] == "1600"

    def test_an_author_without_a_page_is_the_only_missing_value_none(self) -> None:
        row = self._plan({**VALUES, "author_url": ""}).inserts[0]
        assert row.values["author_url"] is None
        assert row.values["author"] == "Alessandro Antonelli"
        assert row.values["license_url"] == VALUES["license_url"]

    def test_the_statement_inserts_null_and_the_temp_table_allows_it(self, tmp_path: Path) -> None:
        planned = self._plan(FREE_VALUES)
        chunks = IN.write_chunks(planned, tmp_path / "run", per_chunk=50)
        sql = (tmp_path / "run" / f"chunk-{chunks[0].number:03d}" / "APPLY.sql").read_text(
            encoding="utf-8"
        )
        create = sql.split("CREATE TEMP TABLE _ih_insert (", 1)[1].split(") ON COMMIT DROP", 1)[0]
        for column in ("author", "author_url", "license_url"):
            line = next(ln for ln in create.splitlines() if ln.split()[:1] == [column])
            assert "NOT NULL" not in line
        for column in ("filename", "original_url", "license", "width"):
            line = next(ln for ln in create.splitlines() if ln.split()[:1] == [column])
            assert "NOT NULL" in line
        plan_list = sql.split("INSERT INTO _ih_insert (", 1)[1].split(") VALUES", 1)[0]
        named = [name.strip() for name in plan_list.split(",")]
        values = _values_of(sql)
        for column in ("author", "author_url", "license_url"):
            assert values[named.index(column)] == "NULL"
        assert values[named.index("license")] == "'Public domain'"
        # NULL, not the string 'None' nor the empty string
        assert "'None'" not in sql

    def test_the_readback_compares_null_with_null(self, tmp_path: Path, monkeypatch) -> None:
        """production answers NULL as JSON null and the journal records it as a NULL new_value; the
        read-back has to call that the plan's None, and a stray text in its place a difference."""
        from import_hero import insert_writer as IW

        chunk = IN.write_chunks(self._plan(FREE_VALUES), tmp_path / "run", per_chunk=50)[0]
        planned = chunk.inserts[0]
        held = {c: planned.values[c] for c in IN.INSERT_COLUMNS}
        held.update(
            row_id="900",
            site_id=SITE_A,
            is_hero="true",
            is_excluded="false",
            is_lead="false",
            source_type=IN.SOURCE_TYPE,
            sort_order="1",
        )
        journal = (
            [
                {
                    "site_id": SITE_A,
                    "table_name": "wiki_images",
                    "column_name": column,
                    "row_pk": "900",
                    "new_value": held.get(column),
                    "test_id": IN.LANE_TEST_ID,
                    "confidence": IN.LANE_CONFIDENCE,
                }
                for column in IN.INSERT_COLUMNS
            ]
            + [
                {
                    "site_id": SITE_A,
                    "table_name": "wiki_images",
                    "column_name": column,
                    "row_pk": "900",
                    "new_value": held[column],
                    "test_id": IN.LANE_TEST_ID,
                    "confidence": IN.LANE_CONFIDENCE,
                }
                for column in IN.STRUCTURAL_COLUMNS
            ]
            + [
                {
                    "site_id": SITE_A,
                    "table_name": "unified_sites",
                    "column_name": "thumbnail_url",
                    "row_pk": SITE_A,
                    "new_value": planned.new_thumbnail,
                    "test_id": IN.LANE_TEST_ID,
                    "confidence": IN.LANE_CONFIDENCE,
                }
            ]
        )
        held["is_lead"] = "false"
        monkeypatch.setattr(IW, "read_rows_in_production", lambda c: {SITE_A: held})
        monkeypatch.setattr(IW, "_thumbnails", lambda c: {SITE_A: planned.new_thumbnail})
        monkeypatch.setattr(IW, "journal_rows", lambda stamp: journal)
        assert IW.readback(chunk) == []
        held["author"] = "None"
        problems = IW.readback(chunk)
        assert any("author is 'None'" in p for p in problems), problems

    def test_a_chunk_file_keeps_none_as_none(self, tmp_path: Path) -> None:
        """`Insert.from_json` read every value through `str()`, which would turn None into 'None'."""
        planned = self._plan(FREE_VALUES)
        chunks = IN.write_chunks(planned, tmp_path / "run", per_chunk=50)
        again = IN.Insert.from_json(json.loads(json.dumps(chunks[0].inserts[0].as_json())))
        assert again.values["author"] is None and again.values["license_url"] is None
        assert again.values == chunks[0].inserts[0].values


class TestSeedingAWaveFromAnImportRun:
    """`fetch --target insert` reads the claims and the refusals out of the run directory, and only the
    2025 import wrote them - into its own run directories, over its own target list. A wave over the
    sites that show nothing although the import links a picture therefore has nothing to read until
    this copies those two records out of the run that refused them."""

    def _source(self, tmp_path: Path, **kwargs: Any) -> Path:
        refusals = kwargs.pop(
            "refusals",
            [{"site_id": SITE_A, "reason": "no_target_row", "detail": "its rows hold no file"}],
        )
        claims = kwargs.pop("claims", {SITE_A: {"image": ORIGINAL, "import_title": "Herakleia"}})
        source = tmp_path / "import-hero-2026-10-06-009"
        source.mkdir(parents=True, exist_ok=True)
        (source / "IMPORT_CLAIMS.json").write_text(
            json.dumps(claims, ensure_ascii=False), encoding="utf-8"
        )
        (source / "IMPORT_HERO_REFUSALS.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in refusals),
            encoding="utf-8",
            newline="\n",
        )
        return source

    def test_a_no_target_row_site_gets_the_claims_claim_and_a_refusal(self, tmp_path: Path) -> None:
        source = self._source(tmp_path)
        run = tmp_path / "insert-2026-10-07-009"
        out = IN.seed_from_import_run(source, run, [SITE_A])

        assert out["sites_seeded"] == 1 and not out["refused_sites"]
        claims = json.loads((run / "IMPORT_CLAIMS.json").read_text(encoding="utf-8"))
        assert claims[SITE_A]["image"] == ORIGINAL
        refusals = [
            json.loads(line)
            for line in (run / "IMPORT_HERO_REFUSALS.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
            if line.strip()
        ]
        assert [r["reason"] for r in refusals] == ["no_target_row"]
        # The row this produces is journalled with this refusal's own words, and they have to name
        # the run the claim came out of - the wave did not ask for this file, the import did.
        assert "no_target_row" == refusals[0]["reason"]
        assert source.name in refusals[0]["source"]
        assert source.name in refusals[0]["evidence_source"]

    def test_a_site_the_import_refused_for_another_reason_is_refused_by_name(
        self, tmp_path: Path
    ) -> None:
        """Seeding its claim would turn `local_file_too_small` into a written row."""
        source = self._source(
            tmp_path,
            refusals=[{"site_id": SITE_A, "reason": "local_file_too_small", "detail": "640x480"}],
        )
        out = IN.seed_from_import_run(source, tmp_path / "run", [SITE_A])

        assert out["sites_seeded"] == 0
        assert [r["reason"] for r in out["refused_sites"]] == ["not_a_candidate"]
        assert "local_file_too_small" in out["refused_sites"][0]["detail"]

    def test_a_site_without_a_claim_in_the_source_run_is_refused_by_name(
        self, tmp_path: Path
    ) -> None:
        source = self._source(tmp_path, refusals=[])
        out = IN.seed_from_import_run(source, tmp_path / "run", [SITE_B])

        assert out["sites_seeded"] == 0
        assert [r["reason"] for r in out["refused_sites"]] == ["no_import_claim"]

    def test_a_second_claim_for_one_site_is_refused_and_never_overwrites(
        self, tmp_path: Path
    ) -> None:
        other = "https://upload.wikimedia.org/wikipedia/commons/9/9a/Other.jpg"
        source = self._source(
            tmp_path,
            claims={SITE_A: {"image": other, "import_title": "x"}, SITE_C: {"image": ORIGINAL}},
            refusals=[
                {"site_id": SITE_A, "reason": "no_target_row", "detail": ""},
                {"site_id": SITE_C, "reason": "no_target_row", "detail": ""},
            ],
        )
        run = tmp_path / "run"
        run.mkdir()
        (run / "IMPORT_CLAIMS.json").write_text(
            json.dumps({SITE_A: {"image": ORIGINAL}}), encoding="utf-8"
        )
        out = IN.seed_from_import_run(source, run, [SITE_A, SITE_C])

        assert [r["reason"] for r in out["refused_sites"]] == ["claim_conflict"]
        assert out["sites_seeded"] == 1
        claims = json.loads((run / "IMPORT_CLAIMS.json").read_text(encoding="utf-8"))
        assert claims[SITE_A]["image"] == ORIGINAL, "the first claim stands"
        assert claims[SITE_C]["image"] == ORIGINAL

    def test_a_source_refusal_with_a_source_of_its_own_keeps_it(self, tmp_path: Path) -> None:
        """A candidate-search wave's refusal says a model confirmed the file; re-seeding it must not
        sign the journal with the 2025 import's name."""
        own = {
            "site_id": SITE_A,
            "reason": "no_target_row",
            "detail": "",
            "source": "a model judged this file 'depicts'",
            "evidence_source": "the candidate search's confirmed verdict",
        }
        source = self._source(tmp_path, refusals=[own])
        run = tmp_path / "insert-2026-10-09-001"
        IN.seed_from_import_run(source, run, [SITE_A])
        (written,) = [
            json.loads(line)
            for line in (run / "IMPORT_HERO_REFUSALS.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        assert written["source"] == own["source"]
        assert written["evidence_source"] == own["evidence_source"]

    def test_a_run_without_a_claims_file_is_refused_by_name(self, tmp_path: Path) -> None:
        empty = tmp_path / "empty"
        empty.mkdir()
        with pytest.raises(IN.ImportHeroError, match="claims"):
            IN.seed_from_import_run(empty, tmp_path / "run", [SITE_A])

    def test_a_site_the_seed_refused_is_named_in_the_run(self, tmp_path: Path) -> None:
        """A site the seed drops left no trace: the run showed its claims and its lane refusals only.

        Measured 2026-10-07 over 49 sites: the seed took 37 and refused 12 by name
        (`no_import_claim`, `unreadable_url`), and the run could not say which 12.
        """
        source = self._source(tmp_path)
        run = tmp_path / "insert-2026-10-07-010"
        IN.seed_from_import_run(source, run, [SITE_A, SITE_B, SITE_C])

        refused = [
            json.loads(line)
            for line in (run / IN.SEED_REFUSALS).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        assert {r["site_id"] for r in refused} == {SITE_B, SITE_C}
        assert {r["reason"] for r in refused} == {"no_import_claim"}

    def test_the_lane_refusals_file_holds_no_seed_refusal(self, tmp_path: Path) -> None:
        """`insert-plan` reads `IMPORT_HERO_REFUSALS.jsonl` back as the lane's own refusals."""
        source = self._source(tmp_path)
        run = tmp_path / "insert-2026-10-07-010"
        IN.seed_from_import_run(source, run, [SITE_A, SITE_B])

        lane = [
            json.loads(line)
            for line in (run / "IMPORT_HERO_REFUSALS.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
            if line.strip()
        ]
        assert [r["reason"] for r in lane] == ["no_target_row"]
        assert SITE_B not in {r["site_id"] for r in lane}

    def test_a_run_the_seed_took_every_site_of_carries_an_empty_seed_refusal_file(
        self, tmp_path: Path
    ) -> None:
        source = self._source(tmp_path)
        run = tmp_path / "insert-2026-10-07-011"
        IN.seed_from_import_run(source, run, [SITE_A])
        # The file is written whether or not anything landed in it: a missing file and an empty one
        # read differently to the next person looking for what the seed refused.
        assert (run / IN.SEED_REFUSALS).read_text(encoding="utf-8") == ""


class TestTheStatement:
    def _sql(self, tmp_path: Path, **kwargs: Any) -> str:
        state = _state(rows={SITE_A: [_row(7, SITE_A, hero=True)]}, thumbs={SITE_A: "/x/hero.webp"})
        planned = IN.plan(state, [_refusal(SITE_A)], fetched=_fetched(SITE_A))
        chunks = IN.write_chunks(planned, tmp_path / "run", per_chunk=50)
        return (tmp_path / "run" / f"chunk-{chunks[0].number:03d}" / "APPLY.sql").read_text(
            encoding="utf-8"
        )

    def test_the_row_and_its_journal_are_written_inside_one_transaction(
        self, tmp_path: Path
    ) -> None:
        sql = self._sql(tmp_path)
        assert sql.count("BEGIN;") == 1 and sql.count("COMMIT;") == 1
        assert sql.index("BEGIN;") < sql.index("INSERT INTO wiki_images")
        assert sql.index("remediation_change_log") < sql.index("COMMIT;")

    def test_the_journal_names_the_new_row_by_the_id_the_insert_returned(
        self, tmp_path: Path
    ) -> None:
        sql = self._sql(tmp_path)
        assert "RETURNING id INTO new_id" in sql
        assert "new_id::text" in sql
        # one journal row per written column, read back from the row the INSERT created - and the
        # value is the column, never the text of a name (a journal of `r.filename` passes every
        # count and means nothing)
        for column in IN.JOURNAL_COLUMNS:
            assert f"w.{column}::text" in sql
            assert f"'{column}', 'w." not in sql

    def test_the_columns_wiki_images_demands_are_written_and_journalled(
        self, tmp_path: Path
    ) -> None:
        # measured 2026-10-06: is_lead, sort_order and source_type are NOT NULL without a default,
        # so an INSERT that leaves them out does not land
        sql = self._sql(tmp_path)
        assert "is_lead, sort_order, source_type, is_hero, is_excluded" in sql
        assert "COALESCE(MAX(w2.sort_order), -1) + 1" in sql
        assert f"'{IN.SOURCE_TYPE}', true, false" in sql

    def test_no_column_is_declared_or_written_twice(self, tmp_path: Path) -> None:
        # `width` and `file_size_bytes` are both in INSERT_COLUMNS and needed as numbers: naming
        # them once from the tuple and once by hand made the statement fail with `column "width"
        # specified more than once` before it wrote anything (measured 2026-10-06)
        sql = self._sql(tmp_path)
        create = sql.split("CREATE TEMP TABLE _ih_insert (", 1)[1].split(") ON COMMIT DROP", 1)[0]
        body = [line for line in create.splitlines() if line.strip()]
        declared = [line.split()[0] for line in body]
        # every declaration but the last ends in a comma: without them the rehearsal answered
        # `syntax error at or near "site_id"` (measured 2026-10-06)
        assert all(line.rstrip().endswith(",") for line in body[:-1])
        assert len(declared) == len(set(declared)) == 2 + len(IN.INSERT_COLUMNS) + 6
        plan_list = sql.split("INSERT INTO _ih_insert (", 1)[1].split(") VALUES", 1)[0]
        named = [name.strip() for name in plan_list.split(",")]
        assert named == declared
        values = _values_of(sql)
        assert len(values) == len(named)
        assert values[:2] == ["1", f"'{SITE_A}'::uuid"]
        # the numbers are bare, the text is quoted
        assert values[named.index("width")] == "1600"
        assert values[named.index("filename")] == f"'{FILENAME}'"

    def test_the_numbers_are_written_as_numbers(self, tmp_path: Path) -> None:
        sql = self._sql(tmp_path)
        assert "width             INTEGER NOT NULL" in sql
        assert "file_size_bytes   INTEGER NOT NULL" in sql
        # a quoted '1600' would compare as text in guard 3 and against the row in invariant 1
        values = _values_of(sql)
        assert not [value for value in values if value.startswith("'1600'")]
        assert {"1600", "1200", "548938"} <= set(values)

    def test_each_chunk_carries_its_own_journal_stamp(self) -> None:
        state = _state(rows={SITE_A: [_row(7, SITE_A, hero=True)]}, thumbs={SITE_A: "/x/hero.webp"})
        planned = IN.plan(state, [_refusal(SITE_A)], fetched=_fetched(SITE_A))
        chunks = IN.chunks_of(IN.InsertPlan(inserts=planned.inserts * 2), "run-x", per_chunk=1)
        stamps = [chunk.run_stamp for chunk in chunks]
        assert stamps == ["run-x-001", "run-x-002"]
        assert chunks[0].rollback_stamp == "run-x-001-rollback"

    def test_the_statement_carries_the_five_guards(self, tmp_path: Path) -> None:
        sql = self._sql(tmp_path)
        assert "are not ancient_nerds sites" in sql
        assert "already holds this file" in sql
        assert "under the %x% this run serves" in sql
        assert "the row that held the flag for site" in sql
        assert "the thumbnail of site" in sql

    def test_the_invariants_are_checked_before_the_commit(self, tmp_path: Path) -> None:
        sql = self._sql(tmp_path)
        block = sql.split("DO $$", 1)[1].split("COMMIT;", 1)[0]
        assert block.count("RAISE EXCEPTION") >= 8
        assert "more than one live hero row" in block
        assert "do not have exactly their planned journal rows" in block
        # the loop variable is `r`, so no query in the same block may alias a table `r`: Postgres
        # refuses a reference that could mean either (measured 2026-10-06, rehearsal of chunk-001)
        assert "r    RECORD" in block
        for alias in ("FROM _ih_insert r", "JOIN _ih_insert r "):
            assert alias not in sql

    def test_the_statement_pins_the_plan_it_was_rendered_from(self, tmp_path: Path) -> None:
        sql = self._sql(tmp_path)
        digest = IN.digest_of(IN.InsertPlan(inserts=[]).inserts) if False else None
        assert "pin:" in sql
        header = json.loads(
            (tmp_path / "run" / "chunk-001" / "CHUNK.json").read_text(encoding="utf-8")
        )
        assert f"pin: {header['digest']}" in sql
        assert digest is None


class TestTheRunServesItsOwnFloor:
    """The chunk's guard is written from the run's own floor, not from the lane's constant.

    Measured 2026-10-07, wave `insert-2026-10-07-010`: `insert.py:637` wrote guard 3 from
    `HERO_MIN_WIDTH`/`HERO_MIN_HEIGHT` (1600x900) although every other step of the same run took the
    floor as a parameter. The rehearsal of a wave at the owner's 800x300 therefore failed on its own
    plan: 30 rows it had accepted were refused by the guard of the chunk it had just written.
    """

    def _chunk(self, tmp_path: Path, **kwargs: Any) -> tuple[str, dict[str, Any]]:
        state = _state(rows={SITE_A: [_row(7, SITE_A, hero=True)]}, thumbs={SITE_A: "/x/hero.webp"})
        planned = IN.plan(state, [_refusal(SITE_A)], fetched=_fetched(SITE_A))
        chunks = IN.write_chunks(planned, tmp_path / "run", per_chunk=50, **kwargs)
        directory = tmp_path / "run" / f"chunk-{chunks[0].number:03d}"
        sql = (directory / "APPLY.sql").read_text(encoding="utf-8")
        header = json.loads((directory / "CHUNK.json").read_text(encoding="utf-8"))
        return sql, header

    def test_the_guard_is_written_from_the_floor_the_run_serves(self, tmp_path: Path) -> None:
        sql, header = self._chunk(tmp_path, floor=(800, 300))
        assert "IF r.width < 800 OR r.height < 300 THEN" in sql
        assert "r.width, r.height, 800, 300;" in sql
        assert f'"min_width": {800}' in json.dumps(header)
        assert f'"min_height": {300}' in json.dumps(header)

    def test_a_run_without_a_lowered_floor_keeps_the_lane_s_own(self, tmp_path: Path) -> None:
        sql, header = self._chunk(tmp_path)
        assert f"IF r.width < {IN.HERO_MIN_WIDTH} OR r.height < {IN.HERO_MIN_HEIGHT} THEN" in sql
        assert header["min_width"] == IN.HERO_MIN_WIDTH
        assert header["min_height"] == IN.HERO_MIN_HEIGHT

    def test_the_guard_of_a_lowered_run_never_names_the_lane_s_own_floor(
        self, tmp_path: Path
    ) -> None:
        sql, _ = self._chunk(tmp_path, floor=(800, 300))
        block = sql.split("guard 3", 1)[1].split("END IF;", 1)[0]
        assert str(IN.HERO_MIN_WIDTH) not in block
        assert str(IN.HERO_MIN_HEIGHT) not in block


class TestTheWriterChecksAtTheRunsOwnFloor:
    """The writer rebuilds the chunk and re-renders its statement to compare against the file.

    Measured 2026-10-07, wave `insert-2026-10-07-010`: after the plan rendered guard 3 from the run's
    floor, `--check` refused the very file that plan had written with `APPLY.sql is not the statement
    its plan renders`. The rebuild dropped the floor, so the re-render was the lane's own 1600x900 and
    the two could never be equal. Both halves - the rebuild in `load_chunk` and the re-render in
    `check_delivered` - now take the floor from the chunk's own `CHUNK.json`.
    """

    def _written(self, tmp_path: Path, **kwargs: Any) -> Path:
        state = _state(rows={SITE_A: [_row(7, SITE_A, hero=True)]}, thumbs={SITE_A: "/x/hero.webp"})
        planned = IN.plan(state, [_refusal(SITE_A)], fetched=_fetched(SITE_A))
        IN.write_chunks(planned, tmp_path / "run", per_chunk=50, **kwargs)
        return tmp_path / "run" / "chunk-001"

    def test_the_check_accepts_a_chunk_written_at_a_lowered_floor(self, tmp_path: Path) -> None:
        from import_hero import insert_writer as IW

        directory = self._written(tmp_path, floor=(800, 300))
        chunk = IW.check_delivered(directory)
        assert chunk.floor == (800, 300)
        assert chunk.inserts[0].values["width"] == "1600"  # the row's own size, never the floor

    def test_the_check_accepts_a_chunk_written_at_the_lane_s_own_floor(
        self, tmp_path: Path
    ) -> None:
        from import_hero import insert_writer as IW

        assert IW.check_delivered(self._written(tmp_path)).floor == (
            IN.HERO_MIN_WIDTH,
            IN.HERO_MIN_HEIGHT,
        )

    def test_a_chunk_written_before_the_floor_was_recorded_serves_the_lane_s_own(
        self, tmp_path: Path
    ) -> None:
        # Waves 1-10 wrote no `min_width`/`min_height`: their guard was rendered from the constant,
        # so the absent key means the lane's own floor and not a guess at a newer one.
        from import_hero import insert_writer as IW

        directory = self._written(tmp_path)
        header_path = directory / "CHUNK.json"
        header = json.loads(header_path.read_text(encoding="utf-8"))
        del header["min_width"], header["min_height"]
        header_path.write_text(json.dumps(header, indent=1), encoding="utf-8")
        assert IW.check_delivered(directory).floor == (
            IN.HERO_MIN_WIDTH,
            IN.HERO_MIN_HEIGHT,
        )

    def test_both_statements_bound_their_transaction_like_the_mechanical_lanes(
        self, tmp_path: Path
    ) -> None:
        directory = self._written(tmp_path)
        for name in ("APPLY.sql", "ROLLBACK.sql"):
            sql = (directory / name).read_text(encoding="utf-8")
            assert (
                "\nBEGIN;\nSET LOCAL lock_timeout = '10s';\nSET LOCAL statement_timeout = '120s';\n"
            ) in sql, name

    def test_a_chunk_written_before_the_bounds_is_still_proved_and_a_changed_bound_is_not(
        self, tmp_path: Path
    ) -> None:
        from import_hero import insert_writer as IW

        directory = self._written(tmp_path)
        delivered = {
            n: (directory / n).read_text(encoding="utf-8") for n in ("APPLY.sql", "ROLLBACK.sql")
        }
        for name, sql in delivered.items():
            before = "".join(x for x in sql.splitlines(keepends=True) if "SET LOCAL" not in x)
            (directory / name).write_text(before, encoding="utf-8", newline="\n")
        assert IW.check_delivered(directory).number == 1
        (directory / "APPLY.sql").write_text(
            delivered["APPLY.sql"].replace("'10s'", "'10min'"), encoding="utf-8", newline="\n"
        )
        with pytest.raises(IW.InsertChunkError, match="not the statement its plan renders"):
            IW.check_delivered(directory)

    def test_the_check_still_refuses_a_statement_edited_at_a_lowered_floor(
        self, tmp_path: Path
    ) -> None:
        from import_hero import insert_writer as IW

        directory = self._written(tmp_path, floor=(800, 300))
        path = directory / "APPLY.sql"
        path.write_text(
            path.read_text(encoding="utf-8").replace("IF r.width < 800", "IF r.width < 1600"),
            encoding="utf-8",
        )
        with pytest.raises(IW.InsertChunkError, match="not the statement its plan renders"):
            IW.check_delivered(directory)


class TestTheReversal:
    def _rollback(self, tmp_path: Path) -> str:
        state = _state(rows={SITE_A: [_row(7, SITE_A, hero=True)]}, thumbs={SITE_A: "/x/hero.webp"})
        planned = IN.plan(state, [_refusal(SITE_A)], fetched=_fetched(SITE_A))
        IN.write_chunks(planned, tmp_path / "run", per_chunk=50)
        return (tmp_path / "run" / "chunk-001" / "ROLLBACK.sql").read_text(encoding="utf-8")

    def test_the_reversal_deletes_the_row_by_the_triple_this_lane_wrote(
        self, tmp_path: Path
    ) -> None:
        sql = self._rollback(tmp_path)
        assert "file_size_bytes = r.file_size_bytes" in sql
        assert "w.original_url = r.original_url" in sql
        # and it puts back what it took
        assert "SET is_hero = true" in sql
        assert "SET thumbnail_url = r.old_thumbnail" in sql
        assert "DELETE FROM remediation_change_log" in sql

    def test_the_reversal_never_deletes_a_site(self, tmp_path: Path) -> None:
        sql = self._rollback(tmp_path)
        assert "DELETE FROM unified_sites" not in sql
        assert "TRUNCATE" not in sql


class TestTheLint:
    def test_it_refuses_a_statement_that_creates_no_row(self) -> None:
        with pytest.raises(IN.ImportHeroError, match="creates no wiki_images row"):
            IN.lint_statement("BEGIN;\nINSERT INTO remediation_change_log SELECT 1;\nCOMMIT;\n")

    def test_an_apply_may_not_delete_and_a_rollback_may_not_create(self) -> None:
        apply_with_delete = (
            "BEGIN;\nINSERT INTO wiki_images (filename) VALUES ('a');\n"
            "INSERT INTO remediation_change_log (run_stamp) VALUES ('x');\n"
            "DELETE FROM wiki_images WHERE is_hero;\nCOMMIT;\n"
        )
        with pytest.raises(IN.ImportHeroError, match="creates rows and deletes none"):
            IN.lint_statement(apply_with_delete, kind="apply")
        rollback_with_insert = (
            "BEGIN;\nINSERT INTO wiki_images (filename) VALUES ('a');\n"
            "DELETE FROM wiki_images WHERE file_size_bytes = r.file_size_bytes;\n"
            "DELETE FROM remediation_change_log WHERE run_stamp = 'x';\nCOMMIT;\n"
        )
        with pytest.raises(IN.ImportHeroError, match="creates no row"):
            IN.lint_statement(rollback_with_insert, kind="rollback")

    def test_it_refuses_a_journal_written_after_the_commit(self) -> None:
        sql = (
            "BEGIN;\nINSERT INTO wiki_images (filename) VALUES ('a');\nCOMMIT;\n"
            "INSERT INTO remediation_change_log (run_stamp) VALUES ('x');\n"
        )
        with pytest.raises(IN.ImportHeroError, match="before the COMMIT"):
            IN.lint_statement(sql)

    def test_it_refuses_a_delete_that_does_not_name_the_row(self) -> None:
        sql = (
            "BEGIN;\nDELETE FROM wiki_images WHERE is_hero;\nCOMMIT;\n"
            "DELETE FROM remediation_change_log WHERE run_stamp = 'x';\n"
        )
        with pytest.raises(IN.ImportHeroError, match="triple this lane wrote"):
            IN.lint_statement(sql, kind="rollback")

    def test_it_refuses_a_statement_this_lane_may_not_make(self) -> None:
        for forbidden in ("TRUNCATE wiki_images", "DROP TABLE wiki_images"):
            sql = (
                "BEGIN;\nINSERT INTO wiki_images (filename) VALUES ('a');\n"
                "INSERT INTO remediation_change_log (run_stamp) VALUES ('x');\n"
                f"{forbidden};\nCOMMIT;\n"
            )
            with pytest.raises(IN.ImportHeroError):
                IN.lint_statement(sql)


class TestTheAcceptance:
    def test_a_row_that_stands_answers_all_three_questions(self) -> None:
        row = IN.Insert.from_json(
            json.loads(
                json.dumps(
                    {
                        "site_id": SITE_A,
                        "values": VALUES,
                        "demoted_id": "7",
                        "old_thumbnail": "/x/hero.webp",
                        "new_thumbnail": f"/data/images/wiki/{SITE_A[:8]}/{FILENAME}",
                        "change_key": "import-hero/insert:x",
                        "reason": "",
                        "evidence": [],
                    }
                )
            )
        )
        inserted = {**VALUES, "id": 99, "site_id": SITE_A, "is_hero": True, "is_excluded": False}
        state = _state(rows={SITE_A: [inserted]}, thumbs={SITE_A: row.new_thumbnail})
        result = IN.check(state, [row])
        assert result["ok"] is True
        assert (result["served_the_import"], result["thumbnail_follows"], result["one_hero"]) == (
            1,
            1,
            1,
        )

    def test_a_stale_thumbnail_is_reported_by_name(self) -> None:
        """The failure the hero wave ran into on 2026-10-06, pinned for this lane."""
        row = IN.Insert.from_json(
            {
                "site_id": SITE_A,
                "values": VALUES,
                "demoted_id": "7",
                "old_thumbnail": "/x/hero.webp",
                "new_thumbnail": f"/data/images/wiki/{SITE_A[:8]}/{FILENAME}",
                "change_key": "k",
                "reason": "",
                "evidence": [],
            }
        )
        inserted = {**VALUES, "id": 99, "site_id": SITE_A, "is_hero": True, "is_excluded": False}
        state = _state(rows={SITE_A: [inserted]}, thumbs={SITE_A: "/x/hero.webp"})
        result = IN.check(state, [row])
        assert result["ok"] is False
        assert any("does not name the served row" in p for p in result["problems"])

    def test_two_live_hero_rows_are_reported(self) -> None:
        row = IN.Insert.from_json(
            {
                "site_id": SITE_A,
                "values": VALUES,
                "demoted_id": None,
                "old_thumbnail": None,
                "new_thumbnail": f"/data/images/wiki/{SITE_A[:8]}/{FILENAME}",
                "change_key": "k",
                "reason": "",
                "evidence": [],
            }
        )
        inserted = {**VALUES, "id": 99, "site_id": SITE_A, "is_hero": True, "is_excluded": False}
        state = _state(
            rows={SITE_A: [inserted, _row(7, SITE_A, hero=True)]},
            thumbs={SITE_A: row.new_thumbnail},
        )
        result = IN.check(state, [row])
        assert result["ok"] is False
        assert any("live hero row" in p for p in result["problems"])


class TestAStagedD57Site:
    """Orchestrator decision O12 (2026-11-10): the insert lane creates its sites hidden - retired,
    with a reason beginning `D57 staged:` - and each gets its first picture before the scope lane
    shows it. The lane's read holds such a site with the shown ones; every other retired site
    stays out of it."""

    STAGED = "D57 staged: inserted hidden by the insert lane, d57-test-001"

    def _unified(self) -> sqlite3.Connection:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE u (id TEXT, scope_status TEXT, scope_reason TEXT)")
        conn.executemany(
            "INSERT INTO u VALUES (?, ?, ?)",
            [
                ("shown", None, None),
                ("in-scope", "in_scope", None),
                ("shown-again", "in_scope", self.STAGED),
                ("staged", "retired", self.STAGED),
                ("retired", "retired", "out of the time window"),
                ("retired-bare", "retired", None),
                ("retired-undone", "retired", "D57 insert undone (x-rollback): retired"),
            ],
        )
        return conn

    def _ids(self, where: str) -> set[str]:
        return {row[0] for row in self._unified().execute(f"SELECT id FROM u WHERE {where}")}

    def test_the_read_holds_a_staged_site_with_the_shown_ones(self) -> None:
        from import_hero import read as RD

        where = f"   WHERE u.source_id = 'ancient_nerds' AND {RD.IN_THE_READ}\n"
        assert where + "   ORDER BY u.id\n" in RD.SITES_SQL
        assert where + "   ORDER BY w.site_id, w.id\n" in RD.IMAGES_SQL
        assert self._ids(RD.IN_THE_READ) == {"shown", "in-scope", "shown-again", "staged"}

    def test_a_staged_site_is_not_among_the_reads_retired_and_every_other_retired_site_is(
        self,
    ) -> None:
        from import_hero import read as RD

        where = f"   WHERE u.source_id = 'ancient_nerds' AND NOT {RD.IN_THE_READ}\n"
        assert where + "   ORDER BY u.id\n" in RD.RETIRED_SQL
        retired = self._ids(f"NOT {RD.IN_THE_READ}")
        assert retired == {"retired", "retired-bare", "retired-undone"}
        # the two lists part the curated sites: `state.load_read` refuses a site in both
        assert not retired & self._ids(RD.IN_THE_READ)
        assert len(retired | self._ids(RD.IN_THE_READ)) == 7

    def test_a_staged_site_of_the_read_gets_its_first_row_and_is_accepted_from_the_read_alone(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """The whole path of a staged site, from the read's own statements: `read` holds it (the
        statements answer from a production that holds a staged site, a shown one and one retired
        for another reason), `insert-plan` plans its row like a shown one's and still refuses the
        other retired site, and `insert-accept` answers its three questions from a fresh read - it
        opens no connection, so a site whose page still answers 410 is accepted on what production
        holds."""
        from import_hero import read as RD
        from import_hero import run as IR

        production = _Production(
            sites=[
                (SITE_A, "retired", self.STAGED, None),  # the staged site: no row, no thumbnail
                (SITE_B, "retired", "out of the time window", None),
                (SITE_C, None, None, "/x/hero.webp"),
            ],
            images=[_row(7, SITE_C, hero=True)],
        )
        monkeypatch.setattr(RD.CW.pv, "read_rows", production.read_rows)
        run = tmp_path / "insert-2026-11-10-d57"
        assert IR.main(["read", "--run-dir", str(run)]) == 0
        read = json.loads((run / RD.READ).read_text(encoding="utf-8"))
        assert [(s["id"], s["staged"]) for s in read["sites"]] == [(SITE_A, True), (SITE_C, False)]
        assert read["retired"] == [SITE_B] and RD.staged(read) == {SITE_A}
        assert [image["site_id"] for image in read["images"]] == [SITE_C]
        summary = json.loads((run / IR.READ_SUMMARY).read_text(encoding="utf-8"))
        assert (summary["shown_sites"], summary["staged_sites"]) == (2, 1)

        # the run's records as `judge_run.py insert-claims` and the fetch leave them
        (run / IR.REFUSALS).write_text(
            "".join(json.dumps(_refusal(site)) + "\n" for site in (SITE_A, SITE_B)),
            encoding="utf-8",
        )
        (run / IR.FETCHED).write_text(json.dumps(_fetched(SITE_A, SITE_B)), encoding="utf-8")
        planned = IR.cmd_insert_plan(run)
        assert (planned["planned_sites"], planned["refusals"]) == (1, {"retired": 1})
        refused = (run / "INSERT_REFUSALS.jsonl").read_text(encoding="utf-8")
        assert SITE_B in refused and SITE_A not in refused
        (row,) = IR._planned_inserts(run)
        assert (row.site_id, row.demoted_id, row.old_thumbnail) == (SITE_A, None, None)

        # what the writer's transaction leaves: the row with the flag, the thumbnail on its file;
        # the site is still staged
        production.insert_image(99, SITE_A, {**VALUES, "is_hero": True})
        production.set_thumbnail(SITE_A, row.new_thumbnail)

        def no_connection(*args: Any, **kwargs: Any) -> None:
            raise AssertionError("insert-accept opened a connection")

        monkeypatch.setattr(socket, "socket", no_connection)
        monkeypatch.setattr(socket, "create_connection", no_connection)
        assert IR.cmd_insert_accept(run) == 0
        record = json.loads((run / IR.ACCEPTANCE_INSERT).read_text(encoding="utf-8"))
        assert record["ok"] is True and record["problems"] == []
        assert (record["sites"], record["one_hero"], record["thumbnail_follows"]) == (1, 1, 1)
        assert record["shown_sites"] == 2  # the fresh read holds the staged site as well


class _Production:
    """Production behind `persist_verdicts.read_rows`, for the lane's own read: the statements of
    `import_hero/read.py` run as they are written, in SQLite, over two tables with the columns
    they name. Only what SQLite does not speak is taken off - the `row_to_json` wrapper and the
    `::text` cast - so the predicate that decides which site the read holds is the statement's."""

    IMAGE_COLUMNS = (
        "id",
        "site_id",
        "filename",
        "title",
        "commons_page_url",
        "original_url",
        "author",
        "author_url",
        "license",
        "license_url",
        "is_hero",
        "is_lead",
        "is_excluded",
        "sort_order",
        "file_size_bytes",
        "width",
        "height",
    )
    BOOLEANS = ("staged", "is_hero", "is_lead", "is_excluded")

    def __init__(
        self,
        *,
        sites: list[tuple[str, str | None, str | None, str | None]],
        images: list[dict[str, Any]],
    ) -> None:
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            "CREATE TABLE unified_sites (id TEXT, source_id TEXT, name TEXT, country TEXT, "
            "site_type TEXT, lat REAL, lon REAL, thumbnail_url TEXT, source_url TEXT, "
            "scope_status TEXT, scope_reason TEXT)"
        )
        self.conn.execute(f"CREATE TABLE wiki_images ({', '.join(self.IMAGE_COLUMNS)})")
        for site_id, status, reason, thumbnail in sites:
            self.conn.execute(
                "INSERT INTO unified_sites VALUES (?, 'ancient_nerds', 'Herakleia Siris', 'Italy', "
                "'City/town/settlement', 40.2, 16.7, ?, ?, ?, ?)",
                (
                    site_id,
                    thumbnail,
                    "https://en.wikipedia.org/wiki/Herakleia_Siris",
                    status,
                    reason,
                ),
            )
        for image in images:
            self.insert_image(image["id"], image["site_id"], image)

    def insert_image(self, row_id: int, site_id: str, values: dict[str, Any]) -> None:
        row = {"is_hero": False, "is_lead": False, "is_excluded": False, "sort_order": 0}
        row |= {**values, "id": row_id, "site_id": site_id}
        self.conn.execute(
            f"INSERT INTO wiki_images VALUES ({', '.join('?' * len(self.IMAGE_COLUMNS))})",
            [row.get(column) for column in self.IMAGE_COLUMNS],
        )

    def set_thumbnail(self, site_id: str, thumbnail: str) -> None:
        self.conn.execute(
            "UPDATE unified_sites SET thumbnail_url = ? WHERE id = ?", (thumbnail, site_id)
        )

    def read_rows(self, sql: str) -> list[dict[str, Any]]:
        from import_hero import read as RD

        if sql == RD.READ_AT_SQL:
            return [{"read_at": "2026-11-10T00:00:00Z"}]
        head, tail = "SELECT row_to_json(t) FROM (\n", "\n) t;"
        assert sql.startswith(head) and sql.endswith(tail), sql
        rows = self.conn.execute(sql[len(head) : -len(tail)].replace("::text", "")).fetchall()
        return [
            {key: bool(row[key]) if key in self.BOOLEANS else row[key] for key in row.keys()}
            for row in rows
        ]
