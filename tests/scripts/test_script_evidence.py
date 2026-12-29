"""Missing source material must not become a clean check or a deletion."""

import sys
from unittest.mock import AsyncMock, Mock

import pytest

from scripts import apply_meaningful_gallery as gallery
from scripts import verify_journal

REPORT = "Ancient road.\n\n![road](photo.jpg)\n\n*Caption*\n[Source](source)"


@pytest.mark.parametrize(
    "picks",
    [
        [],
        [{"paragraph": "Ancient road."}],
        [{"paragraph": "Ancient road.", "picks": [], "error": "probe failed"}],
        [{"paragraph": "Ancient road.", "picks": []}] * 2,
    ],
)
def test_missing_failed_or_ambiguous_gallery_cannot_strip_images(picks):
    with pytest.raises(ValueError, match="gallery"):
        gallery.rebuild_report(REPORT, picks)


def test_successfully_reviewed_empty_selection_still_removes_images():
    result = gallery.rebuild_report(REPORT, [{"paragraph": "Ancient road.", "picks": []}])
    assert result.strip() == "Ancient road."


def test_missing_report_cannot_be_substituted_by_empty_markdown(monkeypatch):
    connection = Mock()
    connection.cursor.return_value.fetchone.return_value = ({},)
    monkeypatch.setattr(gallery, "connect_tunnel", lambda: connection)
    with pytest.raises(ValueError, match="report"):
        gallery.fetch_current_report()
    connection.close.assert_called_once()


def test_orphan_citation_is_counted_even_if_other_sources_match(monkeypatch, capsys):
    connection = Mock()
    connection.cursor.return_value.fetchone.return_value = (
        "Title",
        "Ancient road [1]. A burial [2].\n\n### Sources\n1. [Ancient road](https://example.org)",
    )
    monkeypatch.setattr(verify_journal, "connect_tunnel", lambda: connection)
    result = verify_journal.verify_article(3)
    assert result["total"] == 2
    assert result["verified"] == result["mismatches"] == 1
    output = capsys.readouterr().out
    assert "[2]" in output and "missing" in output.lower() and "CLEAN" not in output


def test_deleted_article_cannot_be_reported_clean(monkeypatch):
    connection = Mock()
    connection.cursor.return_value.fetchone.return_value = None
    monkeypatch.setattr(verify_journal, "connect_tunnel", lambda: connection)
    with pytest.raises(ValueError, match="#4 not found"):
        verify_journal.verify_article(4)
    connection.close.assert_called_once()


def test_article_with_no_citations_has_no_score(monkeypatch, capsys):
    connection = Mock()
    connection.cursor.return_value.fetchone.return_value = ("Title", "No citations.")
    monkeypatch.setattr(verify_journal, "connect_tunnel", lambda: connection)
    assert verify_journal.verify_article(5)["total"] == 0
    output = capsys.readouterr().out
    assert "CLEAN" not in output and "%" not in output


@pytest.mark.parametrize("footer", ["1. [Burial](https://example.org)", ""])
def test_source_titles_never_authorize_citation_repairs(monkeypatch, footer):
    from pipeline.lyra import citation_verifier, config

    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.fetchone.return_value = ("Title", f"Ancient road [1].\n\n### Sources\n{footer}")
    monkeypatch.setattr(verify_journal, "connect_tunnel", lambda: connection)
    monkeypatch.setattr(config, "_get_settings", Mock())
    verify = AsyncMock(return_value="Unsupported change")
    monkeypatch.setattr(citation_verifier, "verify_all_citations", verify)
    with pytest.raises(ValueError, match="source text"):
        verify_journal.verify_article(6, fix=True)
    verify.assert_not_called()
    connection.commit.assert_not_called()
    assert all(call.args[0].startswith("SELECT") for call in cursor.execute.call_args_list)


def test_topic_match_is_identified_as_a_title_comparison(monkeypatch, capsys):
    connection = Mock()
    connection.cursor.return_value.fetchone.return_value = (
        "Title",
        "Ancient road [1].\n\n### Sources\n1. Roman road",
    )
    monkeypatch.setattr(verify_journal, "connect_tunnel", lambda: connection)
    assert verify_journal.verify_article(7) == {"total": 1, "verified": 1, "mismatches": 0}
    out = capsys.readouterr().out.lower()
    assert "title" in out and "topic" in out and "verified" not in out


def test_cli_fix_explains_the_missing_evidence_before_opening_a_connection(monkeypatch, capsys):
    connect = Mock()
    monkeypatch.setattr(verify_journal, "connect_tunnel", connect)
    monkeypatch.setattr(sys, "argv", ["verify_journal.py", "--all", "--fix"])
    with pytest.raises(SystemExit) as exc:
        verify_journal.main()
    assert exc.value.code == 2
    assert "source text" in capsys.readouterr().err
    connect.assert_not_called()
