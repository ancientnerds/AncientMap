"""The shell driver must honor the reserve after every wait and the CLI exit status."""

import subprocess
from pathlib import Path

import pytest

from tests.scripts.test_ci_deploy import BASH

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "rework_paper_images.sh"
STUBS = """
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
sed() { echo "Images added"; }
docker() {
    case "$3" in
        psql) echo sample; return "$LIST_EXIT" ;;
        python)
            if [ "$4" = "-c" ]; then
                if [ -f probed ]; then echo "$SECOND"; else touch probed; echo "$FIRST"; fi
                return "$PROBE_EXIT"
            fi
            touch attempted
            echo "Images added"
            return "$BACKFILL_EXIT" ;;
        *) return 93 ;;
    esac
}
"""


def _run(tmp_path, *, first="90 70", second="90 70", probe=0, backfill=0, listing=0):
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


def test_failed_backfill_is_not_logged_as_done(tmp_path):
    code, progress = _run(tmp_path, backfill=2)
    assert code == 2
    assert "DONE" not in progress and "FAILED" in progress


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
