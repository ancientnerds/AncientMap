# SPDX-License-Identifier: AGPL-3.0-only
"""Reward research registered under the account's Discord ID, not its UUID."""

import json
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from api.cardgame import achievements
from api.cardgame.models import CardPlayerStats
from tests.fake_sql import FakeResult, OrmSession


class ResearchSession(OrmSession):
    """Only requests belonging to the account's Discord ID match."""

    def __init__(self, papers):
        super().__init__()
        self.papers = papers
        self.owner = uuid.uuid4()

    def execute(self, statement, params):
        self.sql.append(str(statement))
        if "SELECT result_json" in str(statement):
            return FakeResult(self.papers[:1])
        return FakeResult(self.next_rows())

    def next_rows(self):
        sql = self.sql[-1]
        assert "research_requests.user_id = discord_users.discord_id" in sql
        assert f"discord_users.id = '{self.owner}'" in sql
        return self.papers


@pytest.fixture(autouse=True)
def _locked(monkeypatch):
    monkeypatch.setattr(achievements, "_already_unlocked", lambda *_args: False)


@pytest.mark.parametrize(
    ("aid", "threshold"),
    [
        ("scholar_first_research", 1),
        ("scholar_ten_researches", 10),
        ("scholar_first_publication", 1),
        ("scholar_five_publications", 5),
    ],
)
def test_research_achievements_count_the_right_accounts_requests(aid, threshold):
    session = ResearchSession([object()] * (threshold - 1))
    assert not achievements._check_single(session, session.owner, aid)
    session.papers.append(object())
    assert achievements._check_single(session, session.owner, aid)
    if "publication" in aid:
        assert "research_requests.is_public IS true" in session.sql[-1]
        assert "research_requests.status = 'completed'" in session.sql[-1]


@pytest.mark.parametrize("paper", [{"audit": {"total_citations": 1}}, {"citations": ["example"]}])
def test_citation_achievement_includes_an_older_completed_paper(paper):
    session = ResearchSession([("{}",), (json.dumps(paper),)])
    assert achievements._check_single(session, session.owner, "scholar_citation_starter")
    assert "research_requests.status = 'completed'" in session.sql[-1]
    assert "LIMIT 1" not in session.sql[-1]


def test_a_malformed_paper_is_not_treated_as_having_no_citations():
    session = ResearchSession([("{",)])
    with pytest.raises(json.JSONDecodeError):
        achievements._check_single(session, session.owner, "scholar_citation_starter")


def test_claiming_the_first_login_reward_before_playing_creates_stats_once():
    user = SimpleNamespace(id=uuid.uuid4(), credits=0)
    session = MagicMock()
    session.query.return_value.filter.return_value.first.return_value = SimpleNamespace(
        id=uuid.uuid4()
    )
    session.query.return_value.filter.return_value.populate_existing.return_value.with_for_update.return_value.one.return_value = user
    session.query.return_value.filter.return_value.update.return_value = 1
    session.get.return_value = None
    result = achievements.claim_achievement_reward(session, user, "patron_first_login")
    (stats,) = [
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], CardPlayerStats)
    ]
    assert stats.xp == result["xp"] > 0
    assert user.credits == result["credits"]
