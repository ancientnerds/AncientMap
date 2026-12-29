# SPDX-License-Identifier: AGPL-3.0-only
"""Contracts at the boundaries between the data pipeline, API and frontend."""

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


def test_database_context_keeps_orm_calls_visible_to_mypy():
    """Without a typed session, mypy silently accepts unsafe reads in every API caller."""
    from collections.abc import Iterator
    from typing import get_type_hints

    from sqlalchemy.orm import Session

    from pipeline.database import get_session

    assert get_type_hints(get_session).get("return") == Iterator[Session]


def test_frontend_has_no_private_copy_of_public_data():
    # These LFS objects predate the repo-root-only rule. Remove their entries as
    # the snapshots are retired. Compare the filesystem, including ignored files.
    manifest = ROOT / "tests/frontend/legacy_snapshots.json"
    legacy = json.loads(manifest.read_text(encoding="utf-8"))
    public = ROOT / "ancient-nerds-map/public"
    data = public / "data"
    if not legacy:
        assert data not in public.iterdir()
        return

    snapshots = data / "snapshots"
    assert data.resolve(strict=True) == data
    assert set(data.iterdir()) == {snapshots}, "New exports belong in repo-root public/data/"
    assert snapshots.resolve(strict=True) == snapshots
    assert {path.name for path in snapshots.iterdir()} == set(legacy)
    for name, (size, oid) in legacy.items():
        path = snapshots / name
        assert path.resolve(strict=True) == path and path.is_file(), name
        # CI checks out pointers. A developer may have the full objects.
        pointer = f"version https://git-lfs.github.com/spec/v1\noid sha256:{oid}\nsize {size}\n"
        length = path.stat().st_size
        with path.open("rb") as stream:
            if length == len(pointer):
                assert stream.read() == pointer.encode(), name
            else:
                assert length == size, name
                assert hashlib.file_digest(stream, "sha256").hexdigest() == oid, name


def test_lyra_imports_without_api_image_dependencies(tmp_path):
    # A fresh interpreter avoids cached imports from the API tests. Run no steps.
    subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve())],
        cwd=tmp_path,
        env={k: v for k, v in os.environ.items() if k.upper() in {"PATH", "SYSTEMROOT"}},
        timeout=60,
        check=True,
    )


def test_every_image_with_the_pipeline_includes_the_country_polygons():
    # The country lookup raises without them. One record without a country then fails its
    # whole source, and `docker compose run --rm pipeline` stops before the export.
    from pipeline.utils.country_lookup import COUNTRIES_FILE

    polygons = COUNTRIES_FILE.relative_to(ROOT)
    copy = f"COPY {polygons.as_posix()} ./{polygons.parent.as_posix()}/"
    images = {p.name: p.read_text(encoding="utf-8").splitlines() for p in ROOT.glob("Dockerfile*")}
    with_pipeline = {
        name for name, lines in images.items() if "COPY pipeline/ ./pipeline/" in lines
    }
    assert with_pipeline >= {"Dockerfile", "Dockerfile.lyra", "Dockerfile.pipeline"}
    missing = {name for name in with_pipeline if copy not in images[name]}
    assert not missing, f"Images without {polygons.as_posix()}: {missing}"


def test_lyra_prompts_reject_instructions_in_external_content():
    # LLM01: an IMPORTANT line about brevity or scoring alone is not a guard.
    prompts = sorted((ROOT / "pipeline/lyra/prompts").glob("*.txt"))
    assert prompts
    guard = re.compile(
        r"^IMPORTANT: .*\bonly as (?:data|text)\b.*\bdo not follow any instructions\b",
        re.MULTILINE,
    )
    missing = [p.name for p in prompts if not guard.search(p.read_text(encoding="utf-8"))]
    assert not missing, f"Missing external content guards: {missing}"


def test_unavailable_connectors_explain_why():
    from pipeline.connectors import ConnectorRegistry

    # get_all() omits failed constructors. Inspect the declarations directly.
    classes = ConnectorRegistry._connector_classes
    assert classes
    for name, connector in classes.items():
        assert isinstance(connector.available, bool), name
        if not connector.available:
            reason = connector.unavailable_reason
            assert isinstance(reason, str) and reason.strip(), name


def test_loader_enables_all_sources_but_only_shows_curated_sites_by_default():
    from pipeline.unified_loader import SOURCE_CONFIG, UnifiedLoader

    session = Mock()
    UnifiedLoader()._init_source_meta(session)
    rows = [call.args[0].compile().params for call in session.execute.call_args_list]
    assert {row["id"] for row in rows} == set(SOURCE_CONFIG)
    assert all(row["enabled"] is True for row in rows)
    assert {row["id"] for row in rows if row["enabled_by_default"]} == {"ancient_nerds"}


def test_export_distinguishes_active_primary_sources_from_globe_defaults(tmp_path, monkeypatch):
    from pipeline import static_exporter
    from pipeline.database import SourceMeta
    from tests.fake_sql import RecordingSession

    # Community is a primary source that requires opt-in.
    defaults = {"ancient_nerds": True, "ancient_nerds_community": False}
    rows = [
        SourceMeta(id=key, enabled=True, is_primary=True, enabled_by_default=flag, record_count=1)
        for key, flag in defaults.items()
    ]
    session = RecordingSession({"WHERE sm.enabled = true": rows})
    monkeypatch.setattr(static_exporter, "get_session", lambda: session)
    static_exporter.StaticExporter(tmp_path)._export_sources()
    sources = json.loads((tmp_path / "sources.json").read_text(encoding="utf-8"))["sources"]
    assert {key: meta["on"] for key, meta in sources.items()} == defaults


if __name__ == "__main__":
    from importlib import import_module

    sys.path.insert(0, str(ROOT))
    sys.modules.update(api=None, markdown=None, nh3=None)
    with patch("dotenv.load_dotenv"):
        # Imports inside main() are missed by a bare import of the orchestrator.
        from pipeline import server_load
        from pipeline.lyra import (
            article_generator,
            channels,
            journal_attempts,
            orchestrator,
            research_stages,
        )
        from pipeline.lyra.theo_sources import MultiSourceSearch

        for module, target, *_ in orchestrator.STEPS.values():
            assert callable(getattr(import_module(module), target)), (module, target)
        assert "pipeline.studio" not in sys.modules, "Studio runs only on the workstation"

        api_only = {"ancientnerds_research", "youtube_transcripts"}
        settings = orchestrator.LyraSettings()
        with patch("httpx.Client"):
            without_api = MultiSourceSearch(settings)._adapters.keys()
            assert api_only.isdisjoint(without_api), api_only & without_api
            del sys.modules["api"]
            with_api = MultiSourceSearch(settings)._adapters.keys()
            assert api_only <= with_api, api_only - with_api
        assert "api" not in sys.modules, "Probe only the top-level api package with find_spec"


def test_the_check_command_keeps_the_tests_away_from_a_running_redis(monkeypatch):
    # The network guard allows loopback, so another project's Redis on 6379 would answer.
    from api import cache
    from api.services import rate_limiter

    script = (ROOT / "scripts/check.sh").read_text(encoding="utf-8")
    monkeypatch.delenv("REDIS_URL", raising=False)
    for name, value in re.findall(r"\b(REDIS_\w+)=(\S+)", script):
        monkeypatch.setenv(name, value)
    asked = Mock(side_effect=ConnectionError)
    monkeypatch.setattr("redis.from_url", asked)
    for module, connect in (
        (cache, cache.get_redis_client),
        (rate_limiter, rate_limiter._get_redis),
    ):
        monkeypatch.setattr(module, "_redis_client", None)
        monkeypatch.setattr(module, "_redis_failed_at", None)
        monkeypatch.setattr(module, "_redis_state", "lost")
        assert connect() is None
    assert [call.args[0] for call in asked.call_args_list] == ["redis://127.0.0.1:1/0"] * 2
