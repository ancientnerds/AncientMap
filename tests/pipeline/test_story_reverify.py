"""pipeline.lyra.story_reverify: the current web verifier over published stories, in waves."""

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from pipeline.lyra import story_reverify as sr
from pipeline.lyra.tweet_verifier import apply_web_verdict


def _story(item_id=6609, **fields):
    row = {
        "id": item_id,
        "headline": "Baalbek's megaliths predate the Romans",
        "facts": ["The stones predate the Romans by thousands of years."],
        "post_text": "Ancient mystery indeed!",
        "web_sources": [],
        "significance": 7,
        "news_category": "architecture",
    }
    row.update(fields)
    return SimpleNamespace(**row)


CORRECTED = {
    "verdict": "CORRECTED",
    "corrected_headline": "Video argues Baalbek's megaliths predate the Romans",
    "corrected_facts": ["The video argues the stones predate the Romans.", "The temple is Roman."],
    "corrected_text": "The video argues the megaliths are older; the excavators date them Roman.",
    "reason": "pre-Roman dating stated as fact",
}


def test_a_rerun_never_withdraws_a_published_story():
    """A re-run holds a REJECT for review: the story may be indexed and visited."""
    story = _story()
    assert (
        apply_web_verdict(story, {"verdict": "REJECT"}, withdraw_on_reject=False) == "reject_held"
    )
    assert (story.significance, story.news_category) == (7, "architecture")


def test_the_live_cycle_still_withdraws_a_rejected_new_story():
    story = _story()
    assert apply_web_verdict(story, {"verdict": "REJECT"}, withdraw_on_reject=True) == "rejected"
    assert (story.significance, story.news_category) == (1, "unverified")


class _Session:
    def __init__(self, items):
        self.items = {i.id: i for i in items}
        self.commits = self.rollbacks = 0
        #: Every URL list handed to IndexNow; the tests never reach the network.
        self.announced: list[list[str]] = []

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def get(self, _model, item_id):
        # Session.get answers None for an id with no row.
        return self.items.get(item_id)


def _wave(monkeypatch, tmp_path, story, verdict=CORRECTED):
    session = _Session([story])

    @contextmanager
    def fake_session():
        yield session

    monkeypatch.setattr(sr, "JOURNAL_DIR", tmp_path)
    monkeypatch.setattr(sr, "get_session", fake_session)
    monkeypatch.setattr(sr, "_get_settings", lambda: SimpleNamespace())
    monkeypatch.setattr(sr, "open_web_verifier", lambda settings: object())
    monkeypatch.setattr(
        sr, "pick", lambda s, limit, done, alt_first: [story] if story.id not in done else []
    )
    monkeypatch.setattr(
        sr, "web_verify_item", lambda item, verifier, settings: ("ok", dict(verdict), None)
    )
    monkeypatch.setattr(sr, "submit", lambda urls: session.announced.append(list(urls)) or True)
    return session


def test_a_wave_corrects_and_journals_before_and_after(monkeypatch, tmp_path):
    story = _story()
    session = _wave(monkeypatch, tmp_path, story)

    assert sr.run_wave(limit=10, dry_run=False) == {"corrected": 1}

    assert story.headline == CORRECTED["corrected_headline"]
    [line] = [
        json.loads(x) for x in (tmp_path / "journal.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert line["item_id"] == 6609 and line["outcome"] == "corrected"
    assert line["before"]["headline"] == "Baalbek's megaliths predate the Romans"
    assert set(line["after"]) == {"headline", "facts", "post_text"}
    assert session.commits == 1
    # A journalled story is never picked again.
    assert sr.run_wave(limit=10, dry_run=False) == {}


def test_a_dry_run_changes_nothing_and_marks_nothing_done(monkeypatch, tmp_path):
    story = _story()
    session = _wave(monkeypatch, tmp_path, story)

    assert sr.run_wave(limit=10, dry_run=True) == {"corrected": 1}

    assert session.rollbacks == 1 and session.commits == 0
    assert (tmp_path / "dry_run.jsonl").exists()
    assert not (tmp_path / "journal.jsonl").exists()


def test_rollback_restores_the_before_values(monkeypatch, tmp_path):
    story = _story()
    _wave(monkeypatch, tmp_path, story)
    sr.run_wave(limit=10, dry_run=False)

    before = sr.rollback(6609)

    assert story.headline == before["headline"] == "Baalbek's megaliths predate the Romans"
    assert story.facts == ["The stones predate the Romans by thousands of years."]


def test_a_failed_check_is_tried_again_by_a_later_wave(monkeypatch, tmp_path):
    story = _story()
    _wave(monkeypatch, tmp_path, story)
    monkeypatch.setattr(
        sr,
        "web_verify_item",
        lambda item, verifier, settings: ("failed", None, "model call failed: 429"),
    )

    assert sr.run_wave(limit=10, dry_run=False) == {"failed": 1}
    assert sr.journalled_ids(tmp_path / "journal.jsonl") == set()


def test_a_failed_check_says_why_in_the_journal(monkeypatch, tmp_path):
    """The six failed stories of 2026-10-12 were journalled with reason null,
    which reads like a check that never ran: only the container log explained
    them (a Token Plan 429 the old httpx path gave up on after nine seconds)."""
    story = _story()
    _wave(monkeypatch, tmp_path, story)
    monkeypatch.setattr(
        sr,
        "web_verify_item",
        lambda item, verifier, settings: ("failed", None, "model call failed: 429 Token Plan"),
    )

    sr.run_wave(limit=10, dry_run=False)

    [line] = [
        json.loads(x) for x in (tmp_path / "journal.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert line["outcome"] == "failed"
    assert line["reason"] == "model call failed: 429 Token Plan"


OLD_URL = "https://ancientnerds.com/news-archive/baalbeks-megaliths-predate-the-romans-6609"
NEW_URL = (
    "https://ancientnerds.com/news-archive/video-argues-baalbeks-megaliths-predate-the-romans-6609"
)


def test_a_correction_is_announced_under_its_new_and_its_old_url(monkeypatch, tmp_path):
    """The hourly IndexNow step only sees new stories; a re-run's corrections
    never reached Bing (Bing Webmaster Tools, 2026-10-09)."""
    story = _story()
    session = _wave(monkeypatch, tmp_path, story)

    sr.run_wave(limit=10, dry_run=False)

    assert session.announced == [[NEW_URL, OLD_URL, "https://ancientnerds.com/news-archive/"]]


def test_a_verified_story_and_a_dry_run_announce_nothing(monkeypatch, tmp_path):
    story = _story()
    session = _wave(monkeypatch, tmp_path, story, verdict={"verdict": "VERIFIED", "reason": "fine"})
    sr.run_wave(limit=10, dry_run=False)
    assert session.announced == []

    other = _story(item_id=7000)
    session = _wave(monkeypatch, tmp_path, other)
    sr.run_wave(limit=10, dry_run=True)
    assert session.announced == []


def test_a_rollback_announces_the_url_it_brings_back(monkeypatch, tmp_path):
    story = _story()
    session = _wave(monkeypatch, tmp_path, story)
    sr.run_wave(limit=10, dry_run=False)
    session.announced.clear()

    sr.rollback(6609)

    assert session.announced == [[OLD_URL, NEW_URL, "https://ancientnerds.com/news-archive/"]]


def _withdrawn(item_id=6937):
    return _story(
        item_id,
        significance=1,
        news_category="unverified",
        speculative_tag=None,
        score_reason=None,
    )


def _reinstate(monkeypatch, tmp_path, story, verdict, score):
    session = _wave(monkeypatch, tmp_path, story, verdict)
    monkeypatch.setattr(sr, "score_item", lambda s, item, settings: score)
    return session


SCORE_OK = {"significance": 4, "news_category": "architecture", "reason": "solid"}


def test_a_withdrawn_story_that_passes_is_scored_and_public_again(monkeypatch, tmp_path):
    story = _withdrawn()
    session = _reinstate(monkeypatch, tmp_path, story, CORRECTED, SCORE_OK)

    assert sr.reinstate([6937], dry_run=False) == {"reinstated": 1}

    assert (story.significance, story.news_category) == (4, "architecture")
    assert story.headline == CORRECTED["corrected_headline"]
    assert session.commits == 1
    assert session.announced and session.announced[0][0].endswith("-6937")


def test_a_reject_or_a_scorer_one_keeps_the_story_withdrawn(monkeypatch, tmp_path):
    story = _withdrawn()
    _reinstate(monkeypatch, tmp_path, story, {"verdict": "REJECT"}, SCORE_OK)
    assert sr.reinstate([6937], dry_run=False) == {"still_withdrawn": 1}
    assert story.significance == 1

    other = _withdrawn(7278)
    session = _reinstate(
        monkeypatch,
        tmp_path,
        other,
        {"verdict": "VERIFIED"},
        {"significance": 1, "news_category": "general", "reason": "not archaeology"},
    )
    assert sr.reinstate([7278], dry_run=False) == {"still_withdrawn": 1}
    assert other.significance == 1
    assert session.announced == []


def test_a_failed_rescore_commits_nothing_and_is_tried_again(monkeypatch, tmp_path):
    story = _withdrawn()
    session = _reinstate(monkeypatch, tmp_path, story, CORRECTED, None)

    assert sr.reinstate([6937], dry_run=False) == {"rescore_failed": 1}

    assert session.commits == 0 and session.rollbacks == 1
    assert sr.journalled_ids(tmp_path / "journal.jsonl") == set()


def test_a_public_story_is_not_touched_by_reinstate(monkeypatch, tmp_path):
    story = _story()
    session = _reinstate(monkeypatch, tmp_path, story, CORRECTED, SCORE_OK)

    assert sr.reinstate([6609], dry_run=False) == {"skipped": 1}
    assert session.commits == 0


def test_rollback_withdraws_a_reinstated_story_again(monkeypatch, tmp_path):
    story = _withdrawn()
    _reinstate(monkeypatch, tmp_path, story, CORRECTED, SCORE_OK)
    sr.reinstate([6937], dry_run=False)

    sr.rollback(6937)

    assert (story.significance, story.news_category) == (1, "unverified")
    assert story.headline == "Baalbek's megaliths predate the Romans"


STORY_URL = "https://ancientnerds.com/news-archive/baalbeks-megaliths-predate-the-romans-7858"


def _journal(tmp_path, name="journal.jsonl"):
    return [json.loads(x) for x in (tmp_path / name).read_text(encoding="utf-8").splitlines()]


def test_withdraw_takes_a_public_story_off_and_journals_its_scores(monkeypatch, tmp_path):
    """Owner, 2026-10-20: four junk stories off the site, journalled and reversible."""
    story = _story(7858, speculative_tag="speculative", score_reason="mystery video")
    session = _wave(monkeypatch, tmp_path, story)

    assert sr.withdraw([7858], reason="junk", dry_run=False) == {"withdrawn": 1}

    assert story.significance == 1
    assert session.commits == 1
    [line] = _journal(tmp_path)
    assert line["item_id"] == 7858 and line["outcome"] == "withdrawn"
    assert line["reason"] == "junk" and line["dry_run"] is False
    assert line["before"] == {
        "significance": 7,
        "news_category": "architecture",
        "speculative_tag": "speculative",
        "score_reason": "mystery video",
    }
    assert line["after"] == {"significance": 1}
    # The page now answers 410: IndexNow hears of the URL and the hub.
    assert session.announced == [[STORY_URL, "https://ancientnerds.com/news-archive/"]]


def test_a_withdraw_dry_run_changes_nothing_and_announces_nothing(monkeypatch, tmp_path):
    story = _story(7858, speculative_tag=None, score_reason=None)
    session = _wave(monkeypatch, tmp_path, story)

    assert sr.withdraw([7858], reason="junk", dry_run=True) == {"withdrawn": 1}

    assert session.commits == 0 and session.rollbacks == 1
    assert _journal(tmp_path, "dry_run.jsonl")[0]["dry_run"] is True
    assert not (tmp_path / "journal.jsonl").exists()
    assert session.announced == []


def test_withdraw_refuses_the_whole_run_when_one_story_is_not_public(monkeypatch, tmp_path):
    public = _story(7858, speculative_tag=None, score_reason=None)
    session = _wave(monkeypatch, tmp_path, public)
    session.items[5608] = _withdrawn(5608)

    with pytest.raises(SystemExit, match=r"5608 \(not public: significance 1") as err:
        sr.withdraw([7858, 5608, 4747], reason="junk", dry_run=False)

    assert "4747 (no such story)" in str(err.value)
    assert public.significance == 7
    assert session.commits == 0
    assert not (tmp_path / "journal.jsonl").exists()


def test_rollback_makes_a_withdrawn_story_public_again(monkeypatch, tmp_path):
    story = _story(7858, speculative_tag=None, score_reason="solid")
    session = _wave(monkeypatch, tmp_path, story)
    sr.withdraw([7858], reason="junk", dry_run=False)
    session.announced.clear()

    sr.rollback(7858)

    assert story.significance == 7
    assert session.announced == [[STORY_URL, "https://ancientnerds.com/news-archive/"]]


def test_a_withdrawn_story_is_settled_for_waves_and_a_plain_reinstate(monkeypatch, tmp_path):
    story = _story(7858, speculative_tag=None, score_reason=None)
    session = _reinstate(monkeypatch, tmp_path, story, CORRECTED, SCORE_OK)
    sr.withdraw([7858], reason="junk", dry_run=False)

    assert 7858 in sr.journalled_ids(tmp_path / "journal.jsonl")
    assert sr.run_wave(limit=10, dry_run=False) == {}
    assert sr.reinstate([7858], dry_run=False) == {"skipped": 1}
    assert story.significance == 1 and session.commits == 1


def test_reinstate_checks_a_withdrawn_story_only_when_asked(monkeypatch, tmp_path):
    story = _story(7858, speculative_tag=None, score_reason=None)
    _reinstate(monkeypatch, tmp_path, story, CORRECTED, SCORE_OK)
    sr.withdraw([7858], reason="junk", dry_run=False)

    assert sr.reinstate([7858], dry_run=False, include_withdrawn=True) == {"reinstated": 1}

    assert story.significance == 4
    assert _journal(tmp_path)[-1]["outcome"] == "reinstated"
    # Settled again: a second explicit run does not check it twice.
    assert sr.reinstate([7858], dry_run=False, include_withdrawn=True) == {"skipped": 1}


def test_withdraw_needs_a_reason(monkeypatch):
    monkeypatch.setattr("sys.argv", ["story_reverify", "--withdraw", "7858"])
    with pytest.raises(SystemExit) as err:
        sr.main()
    assert err.value.code == 2


@pytest.mark.parametrize("action", ["wave", "reinstate", "withdraw"])
def test_a_run_that_stops_still_announces_the_stories_it_changed(monkeypatch, tmp_path, action):
    make = _withdrawn if action == "reinstate" else _story
    stories = [
        make(i) if action == "reinstate" else make(i, speculative_tag=None, score_reason=None)
        for i in (1, 2)
    ]
    session = _reinstate(monkeypatch, tmp_path, stories[0], CORRECTED, SCORE_OK)
    session.items[2] = stories[1]
    monkeypatch.setattr(sr, "pick", lambda *a: stories)
    commit = session.commit

    def second_commit_fails():
        if session.commits == 1:
            raise RuntimeError("connection lost")
        commit()

    session.commit = second_commit_fails
    run = {
        "wave": lambda: sr.run_wave(limit=10, dry_run=False),
        "reinstate": lambda: sr.reinstate([1, 2], dry_run=False),
        "withdraw": lambda: sr.withdraw([1, 2], reason="junk", dry_run=False),
    }[action]
    with pytest.raises(RuntimeError, match="connection lost"):
        run()
    [urls] = session.announced
    assert any(u.endswith("-1") for u in urls)
    assert not any(u.endswith("-2") for u in urls)
