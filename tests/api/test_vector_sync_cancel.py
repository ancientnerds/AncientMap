# SPDX-License-Identifier: AGPL-3.0-only
"""The reindex lock covers the child process: it is free only once the child has ended."""

import asyncio
import sys
from types import SimpleNamespace

import pytest

from api.routes import vector_sync as vs

SLEEP = [sys.executable, "-c", "import time; time.sleep(60)"]


async def test_a_cancelled_reindex_ends_its_child_before_it_frees_the_lock(monkeypatch):
    children = []
    started = asyncio.Event()
    spawn = asyncio.create_subprocess_exec

    async def start(*cmd):
        child = await spawn(*cmd)
        children.append(child)
        started.set()
        return child

    at_release = []
    lock = SimpleNamespace(release=lambda: at_release.append(children[0].returncode))
    persisted = []
    monkeypatch.setattr(vs, "_reindex_state", {"collection": "sites"})
    monkeypatch.setattr(vs, "_persist_state", persisted.append)
    monkeypatch.setattr(vs.asyncio, "create_subprocess_exec", start)
    run = asyncio.create_task(vs._run_reindex_sequence([SLEEP, SLEEP], lock))
    try:
        await started.wait()
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run
        assert len(at_release) == 1
        assert at_release[0] is not None, "the lock was released while the child still ran"
        assert len(children) == 1  # the next command never started
        assert vs._reindex_state["last_result"] == "cancelled"
        assert persisted == ["sites"]
    finally:
        for child in children:
            if child.returncode is None:
                child.kill()
                await child.wait()
