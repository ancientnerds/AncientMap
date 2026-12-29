# SPDX-License-Identifier: AGPL-3.0-only
"""The proposal queue counts its matches on every page, also past the last one."""

import re
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes import proposals
from api.services.jwt_auth import require_founder
from pipeline.database import SiteProposal, get_db
from tests.fake_sql import RecordingSession, sql_of


class QueueSession(RecordingSession):
    """Answers the queue query with its own LIMIT, OFFSET and total, like PostgreSQL."""

    def __init__(self, total):
        super().__init__()
        columns = dict.fromkeys(column.name for column in SiteProposal.__table__.columns)
        self.queue = [
            SimpleNamespace(**{**columns, "id": i, "review_version": "v", "_total": total})
            for i in range(total)
        ]

    def execute(self, stmt, params=None):
        result = super().execute(stmt, params)
        if "count(*) OVER ()" in sql_of(stmt):
            values = stmt.compile().params
            limit = values[re.search(r"LIMIT :(\w+)", str(stmt)).group(1)]
            offset = re.search(r"OFFSET :(\w+)", str(stmt))
            start = values[offset.group(1)] if offset else 0
            result._rows = self.queue[start : start + limit]
        return result


@pytest.fixture
def pages():
    app = FastAPI()
    app.include_router(proposals.router, prefix="/proposals")
    app.dependency_overrides[require_founder] = lambda: SimpleNamespace(username="tester")

    def read(total, *offsets):
        app.dependency_overrides[get_db] = lambda: QueueSession(total)
        client = TestClient(app)
        replies = [client.get(f"/proposals?limit=2&offset={n}").json() for n in offsets]
        return [(len(reply["items"]), reply["total_count"]) for reply in replies]

    return read


def test_a_page_past_the_end_keeps_the_number_of_matches(pages):
    assert pages(3, 0, 2, 4, 50) == [(2, 3), (1, 3), (0, 3), (0, 3)]


def test_no_match_at_all_is_a_total_of_zero(pages):
    assert pages(0, 0, 2) == [(0, 0), (0, 0)]
