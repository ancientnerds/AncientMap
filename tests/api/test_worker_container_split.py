# SPDX-License-Identifier: AGPL-3.0-only
"""The research worker owns its own container (2026-08-08).

It used to run as a background task inside the API process, so every API
rebuild killed the run in flight — twice on 2026-08-07, each costing a
multi-hour paper and ~9% of the weekly token budget. These tests pin the
three pieces that keep the split honest; break any one of them and either
two workers race for the same queue, or deploys resume murdering runs.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

_ROOT = Path(__file__).resolve().parents[2]


def _compose() -> dict:
    return yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))


class TestComposeWiring:
    @pytest.mark.parametrize(
        ("disabled", "heartbeat_age", "healthy"),
        [
            ("1", None, True),
            ("1", 600, True),
            (None, None, False),
            ("0", 10, True),
            (None, 300, False),
            (None, -600, False),
            ("true", 301, False),
        ],
    )
    def test_worker_healthcheck(self, tmp_path, disabled, heartbeat_age, healthy):
        *command, probe = _compose()["services"]["theo-worker"]["healthcheck"]["test"]
        assert command == ["CMD", "python", "-c"]
        heartbeat = tmp_path / "heartbeat"
        if heartbeat_age is not None:
            heartbeat.touch()
            stamp = time.time() - heartbeat_age
            os.utime(heartbeat, (stamp, stamp))
        env = os.environ.copy()
        env.pop("THEO_WORKER_DISABLED", None)
        if disabled is not None:
            env["THEO_WORKER_DISABLED"] = disabled
        probe = probe.replace("'/tmp/theo_worker_heartbeat'", repr(str(heartbeat)))
        result = subprocess.run([sys.executable, "-c", probe], env=env, capture_output=True)
        assert result.returncode == (0 if healthy else 1), result.stderr
        if disabled == "1":
            assert b"paused" in result.stdout.lower()

    def test_worker_service_runs_the_worker_entrypoint(self):
        svc = _compose()["services"]["theo-worker"]
        assert svc["command"] == ["python", "scripts/run_theo_worker.py"]
        # Same image as the API: the worker imports api.services.* .
        assert svc["build"]["dockerfile"] == "Dockerfile"

    def test_api_does_not_run_a_second_worker(self):
        """Both loops claiming the same queued rows would double-spend credits."""
        api_env = _compose()["services"]["api"]["environment"]
        assert str(api_env["THEO_WORKER_EXTERNAL"]) == "1"

    def test_worker_reaches_the_services_a_run_needs(self):
        svc = _compose()["services"]["theo-worker"]
        env = svc["environment"]
        assert env["POSTGRES_HOST"] == "db"
        assert env["QDRANT_HOST"] == "qdrant"  # paper indexing
        assert env["REDIS_URL"].startswith("redis://redis")
        assert set(svc["depends_on"]) == {"db", "redis", "qdrant"}


class TestApiRespectsTheFlag:
    def test_lifespan_skips_the_worker_when_external(self):
        main_src = (_ROOT / "api" / "main.py").read_text(encoding="utf-8")
        assert 'os.environ.get("THEO_WORKER_EXTERNAL") == "1"' in main_src
        # The guard must sit before the start call, not after it.
        guard = main_src.index("THEO_WORKER_EXTERNAL")
        start = main_src.index("start_worker as _start_theo")
        assert guard < start


class TestDeploySkipsBusyWorker:
    def test_deploy_checks_for_running_research(self):
        ci = (_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        assert "THEO_BUSY=" in ci
        assert "FROM research_requests WHERE status" in ci

    def test_busy_query_escapes_its_quotes(self):
        """The deploy body is ONE single-quoted ssh argument, so a bare
        'running' ends the string early — the query then returns "unknown"
        and the fail-safe silently skips the rebuild (observed 2026-08-08,
        the worker sat on stale code for a whole deploy)."""
        ci = (_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        escaped = "'" + '"' + "'" + '"' + "'" + "running" + "'" + '"' + "'" + '"' + "'"
        assert escaped in ci, "status literal must use the '\"'\"' escape dance"

    def test_missing_container_is_created_even_while_busy(self):
        """Otherwise the first deploy after the split leaves Theo with no
        worker at all: the API stopped running one, and the busy-check would
        skip creating the container."""
        ci = (_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        assert "THEO_EXISTS=" in ci
        assert 'if [ -z "$THEO_EXISTS" ]; then' in ci

    def test_unknown_busy_state_is_treated_as_busy(self):
        """Fail-safe: if the DB check errors it yields 'unknown', which must
        NOT equal the '0' that permits a rebuild."""
        ci = (_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        assert 'echo "unknown"' in ci
        assert '[ "$THEO_BUSY" = "0" ]' in ci
