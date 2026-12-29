"""Graph reports reflect committed layers and the current Seshat data."""

from contextlib import nullcontext
from unittest.mock import Mock

from pipeline import database
from pipeline.lyra import graph_full_ingest as graph


def test_empire_ingest_loads_polities_at_use_time(monkeypatch):
    from api.routes import public_v1

    load = Mock(return_value={"egypt": {"name": "Egypt", "startYear": -1200}})
    monkeypatch.setattr(public_v1, "load_seshat_polities", load)
    writer = Mock()
    graph._ingest_empires(writer)
    load.assert_called_once_with()
    writer.node.assert_any_call("Egypt", "empire", created_from="structure")
    writer.node.assert_any_call("1500 - 500 BC", "period")


def test_failed_layers_are_excluded_from_the_reported_totals(monkeypatch):
    session = Mock()
    monkeypatch.setattr(database, "get_session", lambda: nullcontext(session))

    def layer(writer):
        writer.nodes_written += 2
        writer.edges_written += 1

    def failed_layer(writer):
        layer(writer)
        raise ValueError("unavailable input")

    monkeypatch.setattr(graph, "_ingest_sites", layer)
    monkeypatch.setattr(graph, "_ingest_empires", failed_layer)
    monkeypatch.setattr(graph, "_ingest_content", layer)
    result = graph.run_full_ingest()

    assert result["nodes_total"] == result["sites_nodes"] + result["content_nodes"] == 4
    assert result["edges_total"] == result["sites_edges"] + result["content_edges"] == 2
    assert "empires_nodes" not in result
