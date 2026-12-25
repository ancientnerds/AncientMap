"""The one writer slot (`scripts/remediation/write_slot.py`, campaign of 2026-12-21): does a second
production write wait or stop, is a dead holder named and never cleared silently, and does nothing
run in the night window or without today's restore drill?

The clock, the drill report and the server's open transactions are replaced; every command is a real
child process. The slot needs a Windows job object, so the module runs on the workstation only.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

if sys.platform != "win32":
    pytest.skip("the write slot needs a Windows job object", allow_module_level=True)

# After the skip: psutil is on the workstation only, the CI image has none.
import psutil  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
for _path in (REPO, REPO / "scripts" / "remediation"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import write_slot as S  # noqa: E402

NOON = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
GOOD = f"rows compared: 42\n{S.GOOD_VERDICT}\n"
PY = sys.executable


@pytest.fixture
def slot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(S, "campaign_dir", lambda: tmp_path)
    monkeypatch.setattr(S, "utcnow", lambda: NOON)
    monkeypatch.setattr(S, "read_drill", lambda: GOOD.strip())
    monkeypatch.setattr(S, "open_transactions", list)
    monkeypatch.setattr(S, "POLL_SECONDS", 0.05)
    return tmp_path


def ask(*command: str, options: tuple[str, ...] = ()) -> int:
    return S.main(["--owner", "cards", "--stamp", "wb-teaser-*", *options, "--", *command])


def log(folder: Path) -> list[dict[str, Any]]:
    path = folder / S.WRITES
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def hold(folder: Path, pid: int, created: float, **more: Any) -> None:
    record = {
        "id": "20261221T110000-1", "owner": "texts", "stamp": "phase4wc:*", "command": ["x"],
        "at": "2026-12-21T11:00:00+00:00", "processes": [[pid, created]], **more,
    }  # fmt: skip
    (folder / S.SLOT).write_text(json.dumps(record), encoding="utf-8")


def driver(folder: Path) -> str:
    """The command line's code over `folder`, for a slot process of its own (`python -c`)."""
    return (
        "import sys, datetime as d; from pathlib import Path\n"
        f"sys.path[:0] = [{str(REPO)!r}, {str(REPO / 'scripts' / 'remediation')!r}]\n"
        "import write_slot as S\n"
        f"S.campaign_dir = lambda: Path({str(folder)!r})\n"
        "S.utcnow = lambda: d.datetime(2026, 12, 21, 12, tzinfo=d.UTC)\n"
        "S.read_drill = lambda: S.GOOD_VERDICT; S.POLL_SECONDS = 0.02\n"
    )


def until(holds: Callable[[], object], seconds: float = 30) -> None:
    deadline = time.monotonic() + seconds
    while not holds():
        assert time.monotonic() < deadline, "it never happened"
        time.sleep(0.05)


def dead_pid() -> int:
    child = subprocess.Popen([PY, "-c", "pass"])
    child.wait()
    return child.pid


class TestOneCommand:
    def test_it_runs_holds_the_slot_and_records_start_and_end(self, slot: Path) -> None:
        seen = slot / "seen.json"
        code = f"import shutil; shutil.copy({str(slot / S.SLOT)!r}, {str(seen)!r}); raise SystemExit(3)"
        assert ask(PY, "-c", code) == 3  # the command's own exit code
        held = json.loads(seen.read_text(encoding="utf-8"))
        assert (held["owner"], held["stamp"]) == ("cards", "wb-teaser-*")
        assert held["at"] == NOON.isoformat() and held["command"][1] == "-c"
        assert not (slot / S.SLOT).exists()
        start, end = log(slot)
        assert (start["event"], end["event"]) == ("start", "end")
        assert start["id"] == end["id"] == held["id"]
        assert start["owner"] == end["owner"] == "cards" and end["stamp"] == "wb-teaser-*"
        assert end["exit_code"] == 3 and "exit_code" not in start

    def test_a_command_that_does_not_exist_is_refused_and_nothing_is_recorded(
        self, slot: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert ask("no-such-program-anywhere") == S.EXIT_REFUSED
        assert "no-such-program-anywhere" in capsys.readouterr().err
        assert log(slot) == [] and not (slot / S.SLOT).exists()

    @pytest.mark.parametrize("argv", [["--owner", "a"], ["--owner", "a", "--stamp", "s", "--"]])
    def test_a_call_without_a_command_is_a_usage_error(self, slot: Path, argv: list[str]) -> None:
        with pytest.raises(SystemExit) as exc:
            S.main(argv)
        assert exc.value.code == 2


class TestTheHeldSlot:
    def test_a_second_caller_is_refused_and_told_who_holds_it(
        self, slot: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        hold(slot, *S.identity_of_this_process())
        ran = slot / "ran"
        assert ask(PY, "-c", f"open({str(ran)!r}, 'w')") == S.EXIT_REFUSED
        said = capsys.readouterr().err
        assert "texts" in said and "phase4wc:*" in said and "--wait" in said
        assert not ran.exists() and log(slot) == []
        assert json.loads((slot / S.SLOT).read_text(encoding="utf-8"))["owner"] == "texts"

    def test_a_waiting_caller_runs_once_the_slot_is_free(self, slot: Path) -> None:
        hold(slot, *S.identity_of_this_process())
        # Windows refuses the unlink while the waiting caller reads the file; the holder is patient too.
        free = f"""
import os, time
time.sleep(0.5)
while True:
    try:
        os.unlink({str(slot / S.SLOT)!r})
        break
    except PermissionError:
        time.sleep(0.01)
"""
        freer = subprocess.Popen([PY, "-c", free])
        assert ask(PY, "-c", "pass", options=("--wait", "30")) == 0
        freer.wait()
        assert [row["event"] for row in log(slot)] == ["start", "end"]

    def test_a_waiting_caller_gives_up_after_its_seconds(self, slot: Path) -> None:
        hold(slot, *S.identity_of_this_process())
        assert ask(PY, "-c", "pass", options=("--wait", "0.2")) == S.EXIT_REFUSED

    def test_two_callers_at_once_never_overlap(self, slot: Path) -> None:
        """Real processes over one folder: every start is followed by its own end."""
        code = driver(slot) + (
            "sys.exit(S.main(['--owner', sys.argv[1], '--stamp', 's', '--wait', '60', '--',"
            " sys.executable, '-c', 'import time; time.sleep(0.2)']))"
        )
        callers = [subprocess.Popen([PY, "-c", code, name]) for name in ("a", "b", "c")]
        assert [caller.wait(timeout=80) for caller in callers] == [0, 0, 0]
        rows = log(slot)
        assert [row["event"] for row in rows] == ["start", "end"] * 3
        assert all(rows[i]["owner"] == rows[i + 1]["owner"] for i in (0, 2, 4))


class TestADeadHolder:
    def test_it_is_named_and_not_cleared_even_by_a_waiting_caller(
        self, slot: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        hold(slot, dead_pid(), 1.0)
        assert ask(PY, "-c", "pass", options=("--wait", "60")) == S.EXIT_REFUSED
        said = capsys.readouterr().err
        assert "dead" in said and "texts" in said and "--clear-dead" in said
        assert (slot / S.SLOT).exists() and log(slot) == []

    def test_a_reused_process_number_is_not_the_holder(self, slot: Path) -> None:
        pid, created = S.identity_of_this_process()
        hold(slot, pid, created - 1000)
        assert ask(PY, "-c", "pass") == S.EXIT_REFUSED
        assert S.main(["--owner", "cards", "--clear-dead"]) == 0

    def test_clear_dead_frees_the_slot_and_leaves_the_record(
        self, slot: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        hold(slot, dead_pid(), 1.0)
        assert S.main(["--owner", "cards", "--clear-dead"]) == 0
        assert "phase4wc:*" in capsys.readouterr().out  # whose journal rows to read
        (row,) = log(slot)
        assert row["event"] == "cleared-dead" and row["owner"] == "cards"
        assert row["holder"]["owner"] == "texts"
        assert ask(PY, "-c", "pass") == 0

    def test_clear_dead_refuses_a_live_holder_and_an_empty_slot(self, slot: Path) -> None:
        assert S.main(["--owner", "cards", "--clear-dead"]) == S.EXIT_REFUSED
        hold(slot, *S.identity_of_this_process())
        assert S.main(["--owner", "cards", "--clear-dead"]) == S.EXIT_REFUSED
        assert (slot / S.SLOT).exists()

    def test_clear_dead_takes_no_command(self, slot: Path) -> None:
        with pytest.raises(SystemExit):
            S.main(["--owner", "cards", "--clear-dead", "--", PY, "-c", "pass"])

    def test_clear_dead_waits_for_what_the_server_still_runs(
        self, slot: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        hold(slot, dead_pid(), 1.0)
        monkeypatch.setattr(S, "open_transactions", lambda: ["pid 7 since 12:00: UPDATE x"])
        assert S.main(["--owner", "cards", "--clear-dead"]) == S.EXIT_REFUSED
        assert "UPDATE x" in capsys.readouterr().err
        assert (slot / S.SLOT).exists() and log(slot) == []

    def test_a_server_that_does_not_answer_clears_nothing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def lost(*_a: Any, **_k: Any) -> Any:
            raise S.OutcomeUnknown("x")

        monkeypatch.setattr(S, "send", lost)
        with pytest.raises(S.SlotError, match="60 s"):
            S.open_transactions()
        failed = subprocess.CompletedProcess([], 255, "", "connection refused")
        monkeypatch.setattr(S, "send", lambda *a, **k: failed)
        with pytest.raises(S.SlotError, match="connection refused"):
            S.open_transactions()

    def test_a_second_clearing_never_frees_the_slot_of_a_new_holder(
        self, slot: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Two callers saw the same dead holder; before the second clears, the first has cleared
        and a third holds the slot."""
        hold(slot, dead_pid(), 1.0)
        third = {**json.loads((slot / S.SLOT).read_text(encoding="utf-8")), "id": "third",
                 "owner": "fields", "processes": [S.identity_of_this_process()]}  # fmt: skip

        def the_others_go_first() -> list[str]:
            monkeypatch.setattr(S, "open_transactions", list)
            S.clear_dead(slot, "first")
            assert S.take(slot, third) is None
            return []

        monkeypatch.setattr(S, "open_transactions", the_others_go_first)
        assert S.main(["--owner", "second", "--clear-dead"]) == S.EXIT_REFUSED
        assert "fields" in capsys.readouterr().err
        assert json.loads((slot / S.SLOT).read_text(encoding="utf-8"))["id"] == "third"
        assert [(row["event"], row["owner"]) for row in log(slot)] == [("cleared-dead", "first")]


class TestWhatTheCommandStarts:
    """The write is a grandchild of the slot (bash starts python, python starts ssh)."""

    def start(self, slot: Path, command_waits: bool) -> tuple[subprocess.Popen[bytes], int]:
        """A slot process whose command starts a grandchild; the grandchild's process number."""
        write = (
            "import os, pathlib, time; p = pathlib.Path('.'); "
            "(p / 'tmp').write_text(str(os.getpid())); os.replace('tmp', 'pid')\n"
            "for _ in range(600):\n    time.sleep(0.05)\n    if (p / 'go').exists(): break\n"
            "(p / 'written').write_text('x')"
        )
        command = (
            f"import subprocess, sys; g = subprocess.Popen([sys.executable, '-c', {write!r}]); "
            f"{'g.wait(); ' if command_waits else ''}sys.exit(7)"
        )
        code = driver(slot) + (
            "sys.exit(S.main(['--owner', 'cards', '--stamp', 's', '--', sys.executable, '-c',"
            f" {command!r}]))"
        )
        holder = subprocess.Popen([PY, "-c", code], cwd=slot)
        until((slot / "pid").exists)
        return holder, int((slot / "pid").read_text())

    def test_no_write_outlives_a_killed_slot(self, slot: Path) -> None:
        holder, write = self.start(slot, command_waits=True)
        slot_pid = json.loads((slot / S.SLOT).read_text(encoding="utf-8"))["processes"][0][0]
        psutil.Process(slot_pid).kill()
        holder.wait(timeout=30)
        until(lambda: not psutil.pid_exists(write), 10)
        assert not (slot / "written").exists()
        assert S.main(["--owner", "cards", "--clear-dead"]) == 0

    def test_the_slot_is_held_until_what_the_command_left_behind_has_ended(
        self, slot: Path
    ) -> None:
        holder, write = self.start(slot, command_waits=False)
        time.sleep(1)  # the command itself ended long ago
        assert psutil.pid_exists(write)
        assert ask(PY, "-c", "pass") == S.EXIT_REFUSED
        assert [row["event"] for row in log(slot)] == ["start"]
        (slot / "go").touch()
        assert holder.wait(timeout=30) == 7
        assert (slot / "written").exists() and not (slot / S.SLOT).exists()
        assert [row["event"] for row in log(slot)] == ["start", "end"]


class TestTheNightWindow:
    @pytest.mark.parametrize(
        ("clock", "inside"),
        [("02:09", False), ("02:10", True), ("03:00", True), ("04:44", True), ("04:45", False)],
    )
    def test_nothing_runs_inside_it(
        self, slot: Path, monkeypatch: pytest.MonkeyPatch, clock: str, inside: bool
    ) -> None:
        hour, minute = map(int, clock.split(":"))
        monkeypatch.setattr(S, "utcnow", lambda: NOON.replace(hour=hour, minute=minute))
        assert ask(PY, "-c", "pass") == (S.EXIT_REFUSED if inside else 0)
        assert not (slot / S.SLOT).exists()
        assert bool(log(slot)) is not inside
        assert ask(PY, "-c", "pass", options=("--allow-window",)) == 0

    def test_a_caller_that_waited_into_the_window_is_refused(
        self, slot: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        hold(slot, *S.identity_of_this_process())
        clock = {"now": NOON.replace(hour=2, minute=9)}

        def tick(_seconds: float) -> None:
            clock["now"] += timedelta(minutes=2)
            (slot / S.SLOT).unlink(missing_ok=True)

        monkeypatch.setattr(S, "utcnow", lambda: clock["now"])
        monkeypatch.setattr(S.time, "sleep", tick)
        assert ask(PY, "-c", "pass", options=("--wait", "600")) == S.EXIT_REFUSED
        assert log(slot) == [] and not (slot / S.SLOT).exists()


class TestTheRestoreDrill:
    @pytest.mark.parametrize(
        "report", ["", "VERDICT: FAILED - do not proceed.", GOOD + "VERDICT: FAILED"]
    )
    def test_no_good_verdict_today_refuses_and_frees_the_slot(
        self, slot: Path, monkeypatch: pytest.MonkeyPatch, report: str
    ) -> None:
        monkeypatch.setattr(S, "read_drill", lambda: report)
        assert ask(PY, "-c", "pass") == S.EXIT_REFUSED
        assert log(slot) == [] and not (slot / S.SLOT).exists()

    @pytest.mark.parametrize(
        ("found", "script"),
        [(S.NO_REPORT, "00_restore_drill.sh"), (S.NO_DUMP, "DO_DRILL=1 ./00_backup_and_drill.sh")],
    )
    def test_a_missing_drill_names_the_script_that_mends_it(
        self,
        slot: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        found: str,
        script: str,
    ) -> None:
        monkeypatch.setattr(S, "read_drill", lambda: found)
        assert ask(PY, "-c", "pass") == S.EXIT_REFUSED
        assert script in capsys.readouterr().err
        assert log(slot) == [] and not (slot / S.SLOT).exists()

    def test_the_verdict_is_the_one_the_drill_script_prints(self) -> None:
        script = REPO / "scripts" / "remediation" / "00_restore_drill.sh"
        assert f'echo "{S.GOOD_VERDICT}"' in script.read_text(encoding="utf-8")

    def test_the_report_is_read_and_a_server_that_does_not_answer_refuses(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def answer(code: int, out: str = "", err: str = ""):  # type: ignore[no-untyped-def]
            return lambda *a, **k: subprocess.CompletedProcess(a, code, out, err)

        def silent(*a: Any, **k: Any) -> Any:
            raise subprocess.TimeoutExpired("ssh", 60)

        monkeypatch.setattr(S.subprocess, "run", answer(0, S.NO_REPORT + "\n"))
        assert S.read_drill() == S.NO_REPORT
        monkeypatch.setattr(S.subprocess, "run", answer(0, GOOD))
        assert S.read_drill() == GOOD.strip()
        monkeypatch.setattr(S.subprocess, "run", silent)
        with pytest.raises(S.SlotError, match="60 s"):
            S.read_drill()
        monkeypatch.setattr(S.subprocess, "run", answer(255, "", "connection timed out"))
        with pytest.raises(S.SlotError, match="connection timed out"):
            S.read_drill()


def test_a_worktree_shares_the_slot_of_the_main_checkout() -> None:
    folder = S.campaign_dir()
    assert ".worktrees" not in folder.parts
    assert folder.as_posix().endswith("output/remediation/final-2026-12-21")
