"""The shell driver must honor the reserve after every wait and the CLI exit status."""

import json
import logging
import subprocess
import traceback
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from pipeline.lyra import backfill_probative_images as backfill
from tests.scripts.test_ci_deploy import BASH

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "rework_paper_images.sh"
STUBS = """
PATH="/usr/bin:/bin:$PATH"
PROGRESS=./progress
MIN_WEEKLY=45
MIN_5H=25
WAIT_STEP_S=1
MAX_WAIT_5H_S=1
sleep() { :; }
date() { echo now; }
touch() { : > "$1"; }
tail() { while IFS= read -r line; do echo "$line"; done; }
tr() { tail; }
docker() {
    case "$3" in
        psql) echo sample; echo next; return "$LIST_EXIT" ;;
        python)
            if [ "$4" = "-c" ]; then
                if [ -f probed ]; then echo "$SECOND"; else touch probed; echo "$FIRST"; fi
                return "$PROBE_EXIT"
            fi
            echo "$7" >> attempted
            if [ "$7" = next ]; then echo "INFO:   Images added: 1"; return 0; fi
            cat backfill.log
            return "$BACKFILL_EXIT" ;;
        *) return 93 ;;
    esac
}
"""


REPORT = "# Paper\n\nDetails of the dig."
EMPTY = {"report": REPORT}
CURATED = {**EMPTY, "published_report": "# Paper\n\nReviewed text."}


def _run(
    tmp_path, *, first="90 70", second="90 70", probe=0, backfill=0, listing=0, log="Images added"
):
    (tmp_path / "backfill.log").write_text(log + "\n", encoding="utf-8", newline="\n")
    source = SCRIPT.read_text(encoding="utf-8").replace('log="/tmp/rework_', 'log="./rework_')
    assert 'log="./rework_' in source
    values = (
        f"FIRST='{first}'\nSECOND='{second}'\nPROBE_EXIT={probe}\n"
        f"BACKFILL_EXIT={backfill}\nLIST_EXIT={listing}\n"
    )
    run = subprocess.run(
        [BASH, "--noprofile", "--norc", "-s"],
        input=(STUBS + values + source).encode(),
        capture_output=True,
        cwd=tmp_path,
    )
    return run.returncode, (tmp_path / "progress").read_text(encoding="utf-8")


def _attempted(tmp_path):
    return (tmp_path / "attempted").read_text(encoding="utf-8").split()


def test_failed_backfill_is_not_logged_as_done(tmp_path):
    code, progress = _run(tmp_path, backfill=2)
    assert code == 2
    assert "DONE" not in progress and "FAILED" in progress
    assert _attempted(tmp_path) == ["sample"]


@pytest.mark.parametrize(
    "options", [{"listing": 2}, {"probe": 1}, {"first": "bad 80"}, {"first": "80 -1"}]
)
def test_unreadable_measurement_or_list_cannot_start_paid_work(tmp_path, options):
    code, _ = _run(tmp_path, **options)
    assert code != 0
    assert not (tmp_path / "attempted").exists()


def test_weekly_reserve_is_rechecked_after_five_hour_wait(tmp_path):
    code, progress = _run(tmp_path, first="80 0", second="20 90")
    assert code == 0
    assert "STOP" in progress
    assert not (tmp_path / "attempted").exists()


def test_valid_recovery_runs_one_backfill(tmp_path):
    code, progress = _run(tmp_path, first="80 0")
    assert code == 0
    assert progress.count("DONE sample") == 1
    assert _attempted(tmp_path) == ["sample", "next"]


@pytest.fixture
def command(monkeypatch, caplog):
    """Exit status and log of the real backfill command for one stored paper, no model call."""

    async def run(stored=None, journalled=False):
        connection = MagicMock()
        rows = connection.connect.return_value.__enter__.return_value.execute.return_value
        rows.fetchone.return_value = (1,) if journalled else None
        rows.fetchall.return_value = [
            Mock(id="1", slug="sample", question="Where?", result_json=json.dumps(stored))
        ]
        monkeypatch.setattr(backfill, "engine", connection)
        images = AsyncMock(return_value=(REPORT, [], {}, {}, {}))
        monkeypatch.setattr(backfill, "embed_probative_images", images)
        try:
            with caplog.at_level(logging.INFO):
                code = await backfill.backfill("sample", True, process_all=False, replace=True)
            crash = ""
        except Exception:
            code, crash = 1, traceback.format_exc()
        lines = [f"{r.levelname}: {r.getMessage()}" for r in caplog.records]
        return {"backfill": code, "log": "\n".join([*lines, crash])}

    return run


@pytest.mark.parametrize(
    ("paper", "reason"),
    [
        ({"stored": EMPTY}, "NO IMAGES EMBEDDED"),
        ({"stored": CURATED}, "DIVERGES FROM REPORT"),
        ({"journalled": True}, "a journalled paper changes only through theo_publish"),
    ],
    ids=["no candidate", "curated", "journalled"],
)
async def test_a_valid_paper_without_a_new_image_does_not_end_the_run(
    tmp_path, command, paper, reason
):
    outcome = await command(**paper)
    assert outcome["backfill"] == 1
    code, progress = _run(tmp_path, **outcome)
    assert code == 0
    assert _attempted(tmp_path) == ["sample", "next"]
    [line] = [line for line in progress.splitlines() if "UNCHANGED sample" in line]
    assert reason in line
    assert "DONE sample" not in progress
    assert "DONE next :: INFO:   Images added: 1" in progress


async def test_a_damaged_paper_ends_the_run(tmp_path, command):
    outcome = await command(stored={"report": 1})
    assert outcome["backfill"] == 1
    code, progress = _run(tmp_path, **outcome)
    assert code == 1
    assert "FAILED sample (exit 1)" in progress
    assert _attempted(tmp_path) == ["sample"]


def test_a_crash_with_the_same_exit_status_ends_the_run(tmp_path):
    code, progress = _run(tmp_path, backfill=1, log="sqlalchemy.exc.OperationalError: refused")
    assert code == 1
    assert "FAILED sample (exit 1)" in progress
    assert _attempted(tmp_path) == ["sample"]
