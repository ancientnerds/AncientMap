# SPDX-License-Identifier: AGPL-3.0-only
"""The gallery picker reads the model's query list with the shared parser."""

import importlib
import json
from unittest.mock import Mock

import pytest

from pipeline.lyra import minimax_shared


@pytest.fixture
def picker(monkeypatch, tmp_path):
    # The script reads .env from the working directory at import. This one is empty.
    (tmp_path / ".env").write_text("", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return importlib.import_module("scripts.pick_meaningful_gallery")


@pytest.mark.parametrize("answer", ['["Ur ziggurat"]', '"Ur"', "null", "7", '{"queries": 7}'])
def test_an_answer_without_a_query_list_gives_no_queries(picker, monkeypatch, caplog, answer):
    monkeypatch.setattr(minimax_shared, "minimax_chat_anthropic", Mock(return_value=answer))
    assert picker.generate_queries("A paragraph.", "Ur", None) == []
    assert "no query list" in caplog.text


def test_a_paragraph_keeps_up_to_seven_queries(picker, monkeypatch):
    answer = "```json\n" + json.dumps({"queries": [f"Ur {n}" for n in range(9)]}) + "\n```"
    monkeypatch.setattr(minimax_shared, "minimax_chat_anthropic", Mock(return_value=answer))
    assert picker.generate_queries("A paragraph.", "Ur", None) == [f"Ur {n}" for n in range(7)]
