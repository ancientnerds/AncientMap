"""Maintenance commands must not invent or replace database credentials."""

import os
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@pytest.fixture
def load_script(tmp_path, monkeypatch):
    from pipeline.lyra import config

    monkeypatch.setattr(config, "_cached_settings", None)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "path", sys.path.copy())
    (tmp_path / ".env").write_text("", encoding="utf-8")
    with patch.dict(os.environ):
        yield lambda name: runpy.run_path(str(SCRIPTS / f"{name}.py"))


@pytest.mark.parametrize(
    "script",
    [
        "backtest_journals",
        "regenerate_article_minimax",
        "reassess_journals",
        "regenerate_all_journals",
        "verify_journal",
    ],
)
def test_no_script_injects_a_database_credential(load_script, script):
    os.environ.pop("POSTGRES_PASSWORD", None)
    os.environ.pop("DATABASE_URL", None)
    load_script(script)
    supplied = "POSTGRES_PASSWORD" in os.environ or "DATABASE_URL" in os.environ
    assert not supplied


@pytest.mark.parametrize("script", ["apply_meaningful_gallery", "verify_journal"])
def test_raw_connections_use_the_configured_password(load_script, script, monkeypatch):
    key = "POSTGRES_PASSWORD"
    expected = "fixture"
    os.environ[key] = expected
    connection = Mock()
    connection.cursor.return_value.fetchone.return_value = (
        ({"report": "ok"},) if script == "apply_meaningful_gallery" else ("Title", "Text")
    )
    connect = Mock(return_value=connection)
    monkeypatch.setitem(sys.modules, "psycopg2", SimpleNamespace(connect=connect))
    module = load_script(script)
    if script == "apply_meaningful_gallery":
        module["fetch_current_report"]()
    else:
        module["verify_article"](1)
    used_setting = connect.call_args.kwargs["password"] == expected
    assert used_setting
    assert connect.call_args.kwargs["port"] == 15432


@pytest.mark.parametrize("script", ["backtest_journals", "reassess_journals"])
def test_stored_journal_reader_keeps_plain_labels_and_full_urls(load_script, script):
    parse = load_script(script)["_parse_sources_from_content"]
    sources = parse("Body.\n### Sources\n1. Book\n2. [Entry](https://example.org/Road_(Roman))")
    assert [s["citation"] for s in sources] == [1, 2]
    assert sources[1]["url"] == "https://example.org/Road_(Roman)"


def test_regeneration_reports_the_configured_model(load_script, monkeypatch, caplog):
    from pipeline.lyra.minimax_shared import MINIMAX_MODEL

    module = load_script("regenerate_article_minimax")
    main = module["main"]
    monkeypatch.setattr(sys, "argv", ["regenerate_article_minimax.py"])
    monkeypatch.setenv("LYRA_MINIMAX_API_KEY", "fixture")
    monkeypatch.setitem(
        main.__globals__, "generate_weekly_article", Mock(side_effect=RuntimeError("stop"))
    )
    with caplog.at_level("INFO"), pytest.raises(RuntimeError, match="stop"):
        main()
    assert f"Model: {MINIMAX_MODEL}" in caplog.messages
