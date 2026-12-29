# SPDX-License-Identifier: AGPL-3.0-only
"""The chat asks for stories by the one rule of pipeline/news_visibility.py.

tests/postgres/test_lyra_chat_news.py runs the same queries on PostgreSQL. It needs a private
cluster and is not part of the gate, so this file checks the statements without a database.
"""

import pytest

from api.services import lyra_agent, lyra_prompts, lyra_tools
from pipeline.news_visibility import public_story_criteria
from tests.fake_sql import RecordingSession

SITE_ID = "12345678-1234-4321-8123-123456789abc"


@pytest.mark.parametrize(
    "ask",
    [
        lambda: lyra_tools.search_news.invoke({"query": "gate", "channel": "Architects"}),
        lambda: lyra_agent._get_related_news(site_ids=[SITE_ID], site_names=["Gate"]),
        lambda: lyra_agent._get_related_news(country="Italy", min_significance=1),
        lambda: lyra_prompts._build_context_prompt("news", "3", None),
    ],
    ids=["search_news", "news of a site", "news by filter", "the open story"],
)
def test_a_story_query_asks_for_public_stories(monkeypatch, ask):
    db = RecordingSession()
    for module in (lyra_tools, lyra_agent, lyra_prompts):
        monkeypatch.setattr(module, "get_session", lambda: db)
    ask()
    (sql,) = db.statements()
    for rule in public_story_criteria():
        assert str(rule.compile(compile_kwargs={"literal_binds": True})) in sql


def test_no_filter_is_still_no_query(monkeypatch):
    db = RecordingSession()
    monkeypatch.setattr(lyra_agent, "get_session", lambda: db)
    assert lyra_agent._get_related_news() == []
    assert not db.statements()
