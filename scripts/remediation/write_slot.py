"""One production write at a time on this machine: runs one command under an exclusive slot.

The campaign of 2026-12-21 runs several lanes at once, and their writes share tables, journal
sequences and the acceptance of the step before. A lane therefore sends every command that writes
to production through this:

    $PY scripts/remediation/write_slot.py --owner cards --stamp 'wb-teaser-*' [--wait 3600] -- \\
        bash output/remediation/orchestration/wb_step.sh ...

* **The slot** is one file in the main checkout (`final-2026-12-21/WRITE_SLOT.json`), so every
  worktree meets the same one. It names the owner, the start time, the stamp, the command and the
  process of its slot. A second caller is refused with that record, or waits `--wait SECONDS` for it.
* **The command and all it starts** run in one Windows job (`Job`). The slot is free only when the
  last of them has ended, also after the command itself was killed or left one behind. When the slot
  process is killed, Windows ends every one of them: no write outlives its slot on this machine.
* **A dead holder** (its slot process is gone) is reported with its label and refuses every caller, a
  waiting one too: its write may have landed halfway through its steps. Read the journal for its
  stamp first, then clear it with `--owner <you> --clear-dead`. That is refused while a psql
  transaction is open on the server, because the server finishes what it had received and the
  journal does not show it yet. The clearing is recorded.
* **The night window.** Nothing starts between 02:10 and 04:45 UTC (dump 02:15, vector reindex
  03:00, static export 04:30) without `--allow-window`.
* **The restore drill.** Nothing starts unless the server's drill report of today (the server's
  date, Berlin time) ends in its good verdict. Once the day's dump exists, the drill is
  `ssh ancientnerds 'cd /var/www/ancientnerds/scripts/remediation && ./00_restore_drill.sh $(date +%F)_remediation'`.
  **From midnight in Berlin (23:00 UTC in winter, 22:00 in summer) until the nightly dump there is no
  dump of the new day**, so every write is refused: `DO_DRILL=1 ./00_backup_and_drill.sh` in the same
  directory makes one and drills it.
* **The record.** `final-2026-12-21/WRITES.jsonl` gets a line at the start and one at the end with
  the exit code. A start without an end is a holder that died.

It runs on the owner's Windows workstation only. Exit codes: the command's own; 90 when nothing was started, or for `--clear-dead` nothing cleared.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from ctypes import wintypes
from datetime import UTC, datetime
from datetime import time as clock_time
from pathlib import Path
from typing import Any

import psutil

_HERE = Path(__file__).resolve()
REPO = _HERE.parents[2]
for _root in (str(REPO), str(REPO / "scripts" / "remediation")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from identity.common import main_checkout  # noqa: E402
from prod_write import SSH_HOST, SSH_OPTIONS, OutcomeUnknown, send  # noqa: E402

CAMPAIGN = Path("output") / "remediation" / "final-2026-12-21"
SLOT = "WRITE_SLOT.json"
WRITES = "WRITES.jsonl"
WINDOW = (clock_time(2, 10), clock_time(4, 45))
#: The last line of a passed drill (`00_restore_drill.sh`).
GOOD_VERDICT = "VERDICT: dump is restorable and matches production row-for-row."
NO_REPORT, NO_DUMP = "NO DRILL REPORT", "NO DUMP OF TODAY"
DRILL_COMMAND = (
    "s=$(date +%F)_remediation; d=/var/www/ancientnerds/backups/$s; "
    f'if [ -f "$d/DRILL_REPORT.txt" ]; then cat "$d/DRILL_REPORT.txt"; '
    f'elif [ -f "$d/database_$s.dump" ]; then echo "{NO_REPORT}"; else echo "{NO_DUMP}"; fi'
)
#: What to run on the server, by what the read found.
DRILL_NEXT = {
    NO_REPORT: "the dump of today is not drilled yet: run 00_restore_drill.sh $(date +%F)_remediation",
    NO_DUMP: "the server has no dump of today yet (the cron makes it in the night): run "
    "DO_DRILL=1 ./00_backup_and_drill.sh",
}
#: The transactions open on production through psql, the way every lane writes.
OPEN_SQL = (
    "SELECT 'pid ' || pid || ' since ' || xact_start || ': ' "
    "|| left(regexp_replace(query, '\\s+', ' ', 'g'), 80) FROM pg_stat_activity "
    "WHERE datname = current_database() AND application_name = 'psql' "
    "AND xact_start IS NOT NULL AND pid <> pg_backend_pid();"
)
POLL_SECONDS = 5.0
#: How long what a command started may take to end after it before the caller is told.
LEFT_SECONDS = 2.0
EXIT_REFUSED = 90


class SlotError(RuntimeError):
    """Nothing was started, and why."""


def campaign_dir() -> Path:
    return main_checkout() / CAMPAIGN


def utcnow() -> datetime:
    return datetime.now(UTC)


def _stamp_of(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def append(folder: Path, row: dict[str, Any]) -> None:
    with (folder / WRITES).open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


# ------------------------------------------------------------------------------ the processes
def identity_of(pid: int) -> tuple[int, float]:
    """A process by number and creation time: the number alone is reused."""
    return pid, psutil.Process(pid).create_time()


def identity_of_this_process() -> tuple[int, float]:
    return identity_of(os.getpid())


def lives(pid: int, created: float) -> bool:
    try:
        process = psutil.Process(pid)
        return abs(process.create_time() - created) < 1 and process.is_running()
    except psutil.NoSuchProcess:
        return False


def is_dead(holder: dict[str, Any]) -> bool:
    return not any(lives(int(pid), float(created)) for pid, created in holder["processes"])


# ------------------------------------------------------------------------------ the job
CREATE_SUSPENDED = 0x4
_KILL_ON_JOB_CLOSE = 0x2000
_EXTENDED_LIMITS, _PROCESS_IDS = 9, 3
_MAX_PROCESSES = 4096


class _Limits(ctypes.Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION; only the flags are set."""

    _fields_ = [
        ("times", ctypes.c_int64 * 2),
        ("flags", wintypes.DWORD),
        ("working_set", ctypes.c_size_t * 2),
        ("active", wintypes.DWORD),
        ("affinity", ctypes.c_size_t),
        ("classes", wintypes.DWORD * 2),
        ("io", ctypes.c_uint64 * 6),
        ("memory", ctypes.c_size_t * 4),
    ]


class _ProcessIds(ctypes.Structure):
    _fields_ = [
        ("assigned", wintypes.DWORD),
        ("listed", wintypes.DWORD),
        ("ids", ctypes.c_size_t * _MAX_PROCESSES),
    ]


class Job:
    """A Windows job object: a process put into it cannot leave, everything it starts is in it too,
    and Windows ends them all when the last handle closes. This process holds the only one, so they
    end with it, however it ends. Neither the parent chain nor the environment says that much: Git
    Bash starts ssh as an orphan with an environment of its own."""

    def __init__(self) -> None:
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        self.api.CreateJobObjectW.restype = wintypes.HANDLE
        self.handle = wintypes.HANDLE(self._done(self.api.CreateJobObjectW(None, None)))
        limits = _Limits(flags=_KILL_ON_JOB_CLOSE)
        self._done(
            self.api.SetInformationJobObject(
                self.handle, _EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)
            )
        )

    @staticmethod
    def _done(result: int) -> int:
        if not result:
            raise ctypes.WinError(ctypes.get_last_error())  # type: ignore[attr-defined]
        return result

    def add(self, child: subprocess.Popen[bytes]) -> None:
        handle = wintypes.HANDLE(int(child._handle))  # type: ignore[attr-defined]
        try:
            self._done(self.api.AssignProcessToJobObject(self.handle, handle))
        except OSError:
            child.kill()  # it is suspended and has done nothing
            raise

    def processes(self) -> list[int]:
        """The numbers of the processes in the job that have not ended."""
        found = _ProcessIds()
        self._done(
            self.api.QueryInformationJobObject(
                self.handle, _PROCESS_IDS, ctypes.byref(found), ctypes.sizeof(found), None
            )
        )
        return list(found.ids[: found.listed])

    def close(self) -> None:
        self._done(self.api.CloseHandle(self.handle))


def named(pids: list[int]) -> str:
    names = []
    for pid in pids:
        try:
            names.append(f"{psutil.Process(pid).name()} ({pid})")
        except psutil.NoSuchProcess:
            continue
    return ", ".join(names)


# ------------------------------------------------------------------------------ the slot
def _temp(folder: Path) -> Path:
    return folder / f"{SLOT}.{os.getpid()}.tmp"


def _write_temp(folder: Path, record: dict[str, Any]) -> Path:
    path = _temp(folder)
    path.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def patiently(action: Callable[[], Any]) -> Any:
    """`action` on the slot file, again while Windows refuses it: another caller has the file open
    for the moment of its read, or its deletion is not finished."""
    for _ in range(200):
        try:
            return action()
        except PermissionError:
            time.sleep(0.02)
    return action()


def take(folder: Path, record: dict[str, Any]) -> dict[str, Any] | None:
    """Take the slot and return None, or return the record of whoever holds it. The file appears
    with its whole content or not at all: a hard link to a finished file, which fails when the slot
    exists."""
    temp = _write_temp(folder, record)
    try:
        while True:
            try:
                patiently(lambda: os.link(temp, folder / SLOT))
                return None
            except FileExistsError:
                try:
                    text = patiently(lambda: (folder / SLOT).read_text(encoding="utf-8"))
                    return json.loads(text)
                except FileNotFoundError:
                    continue  # freed between the two calls: try again
    finally:
        temp.unlink()


def describe(holder: dict[str, Any]) -> str:
    return (
        f"{holder['owner']!r} since {holder['at']} (stamp {holder['stamp']!r}, command "
        f"{shlex.join(holder['command'])!r}, processes {[pid for pid, _ in holder['processes']]})"
    )


def take_or_wait(folder: Path, record: dict[str, Any], seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while (holder := take(folder, record)) is not None:
        if is_dead(holder):
            raise SlotError(
                f"the holder of the write slot is dead: {describe(holder)}. Read the journal for "
                "its stamp, settle that write, then run --clear-dead"
            )
        if time.monotonic() >= deadline:
            raise SlotError(
                f"the write slot is held by {describe(holder)}"
                + (f"; waited {seconds:g} s" if seconds else "; --wait SECONDS waits for it")
            )
        time.sleep(POLL_SECONDS)


def open_transactions() -> list[str]:
    """What psql has open on production now. A write whose ssh died goes on there until it ends."""
    try:
        proc = send(OPEN_SQL, timeout=60, rows=True)
    except OutcomeUnknown as exc:
        raise SlotError("the server did not say within 60 s whether a transaction is open") from exc
    if proc.returncode != 0:
        raise SlotError(f"the open transactions cannot be read: {proc.stderr.strip()[-300:]}")
    return proc.stdout.strip().splitlines()


def clear_dead(folder: Path, owner: str) -> None:
    path = folder / SLOT
    if not path.exists():
        raise SlotError("nobody holds the write slot")
    holder = json.loads(path.read_text(encoding="utf-8"))
    if not is_dead(holder):
        raise SlotError(f"the holder of the write slot lives: {describe(holder)}")
    if still := open_transactions():
        raise SlotError(
            f"a transaction is open on production: {'; '.join(still)}. It may be the write of "
            f"{describe(holder)}: wait until it has ended"
        )
    # The file is taken away before it is judged for good: since the read above, another caller may
    # have cleared the dead holder and a third may hold the slot.
    aside = _temp(folder)
    try:
        patiently(lambda: os.rename(path, aside))
    except FileNotFoundError:
        raise SlotError("another caller has just cleared the write slot") from None
    taken = json.loads(aside.read_text(encoding="utf-8"))
    if taken["id"] != holder["id"]:
        patiently(lambda: os.link(aside, path))
        aside.unlink()
        raise SlotError(f"the write slot has a new holder: {describe(taken)}")
    append(folder, {"event": "cleared-dead", "owner": owner, "at": _stamp_of(utcnow()), "holder": holder})  # fmt: skip
    aside.unlink()
    print(
        f"cleared the dead holder {describe(holder)}. Its write may have landed: the journal rows "
        f"of stamp {holder['stamp']!r} say so"
    )


# ------------------------------------------------------------------------------ the conditions
def check_window(allowed: bool) -> None:
    now = utcnow().time()
    if WINDOW[0] <= now < WINDOW[1] and not allowed:
        raise SlotError(
            f"{now:%H:%M} UTC is inside the night window {WINDOW[0]:%H:%M}-{WINDOW[1]:%H:%M} "
            "(dump, vector reindex, static export); --allow-window overrides"
        )


def read_drill() -> str:
    """Today's drill report as the server holds it, or the word for what it holds instead
    (`DRILL_NEXT`)."""
    try:
        proc = subprocess.run(
            ["ssh", *shlex.split(SSH_OPTIONS), SSH_HOST, DRILL_COMMAND],
            capture_output=True,
            encoding="utf-8",
            timeout=60,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise SlotError("the drill report cannot be read: no answer within 60 s") from exc
    if proc.returncode != 0:
        raise SlotError(f"the drill report cannot be read: {proc.stderr.strip()[-300:]}")
    return proc.stdout.strip()


def check_drill() -> None:
    report = read_drill()
    if report in DRILL_NEXT:
        raise SlotError(DRILL_NEXT[report])
    if report.splitlines()[-1:] != [GOOD_VERDICT]:
        raise SlotError(
            f"today's restore drill has no good verdict on the server (it ends {report[-200:]!r}); "
            "nothing is written before a drill of today passes"
        )


# ------------------------------------------------------------------------------ the run
def run(folder: Path, args: argparse.Namespace) -> int:
    if sys.platform != "win32":
        raise SlotError("the write slot needs a Windows job: it runs on the workstation only")
    program = shutil.which(args.command[0])
    if program is None:
        raise SlotError(f"{args.command[0]!r} is no program on this machine")
    check_window(args.allow_window)
    now = utcnow()
    record: dict[str, Any] = {
        "id": f"{now:%Y%m%dT%H%M%S}-{os.getpid()}",
        "owner": args.owner,
        "stamp": args.stamp,
        "command": args.command,
        "at": _stamp_of(now),
        "processes": [identity_of_this_process()],
    }
    take_or_wait(folder, record, args.wait)
    child: subprocess.Popen[bytes] | None = None
    job: Job | None = None
    try:
        check_window(args.allow_window)  # the wait may have ended inside the window
        check_drill()
        job = Job()
        # Suspended until it is in the job: what it starts before that would be outside.
        child = subprocess.Popen([program, *args.command[1:]], creationflags=CREATE_SUSPENDED)
        job.add(child)
        row = {k: record[k] for k in ("id", "owner", "stamp", "command")}
        record["at"] = _stamp_of(utcnow())  # the start, not the start of the wait
        temp = _write_temp(folder, record)
        patiently(lambda: os.replace(temp, folder / SLOT))
        append(folder, {"event": "start", "at": record["at"], **row})
        psutil.Process(child.pid).resume()
        code = child.wait()
        ended, told = time.monotonic(), False
        while left := job.processes():
            if not told and time.monotonic() - ended > LEFT_SECONDS:
                told = True
                print(
                    f"the command ended with exit code {code}, but it left {named(left)} running: "
                    "the slot is held until they have ended",
                    file=sys.stderr,
                )
            time.sleep(0.1)
        append(folder, {"event": "end", "at": _stamp_of(utcnow()), "exit_code": code, **row})
        return code
    finally:
        # Interrupted while a process of the command runs: the slot stays its own. Windows ends the
        # processes with this one, and `--clear-dead` frees the slot.
        if job is None or not job.processes():
            patiently((folder / SLOT).unlink)
            if job is not None:
                job.close()


def parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--owner", required=True, help="who writes: the lane's label")
    parser.add_argument("--stamp", help="the run stamp (or its pattern) the command writes")
    parser.add_argument("--wait", type=float, default=0, metavar="SECONDS")
    parser.add_argument("--allow-window", action="store_true")
    parser.add_argument("--clear-dead", action="store_true", help="free the slot of a dead holder")
    ours, command = (
        (argv[: argv.index("--")], argv[argv.index("--") + 1 :]) if "--" in argv else (argv, [])
    )
    args = parser.parse_args(ours)
    args.command = command
    if args.clear_dead:
        if command:
            parser.error("--clear-dead takes no command: clear, read the journal, then write")
    elif not command:
        parser.error("no command: ... -- command arguments")
    elif not args.stamp:
        parser.error("--stamp is required: a lost outcome is settled by its journal rows")
    return args


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    args = parse(sys.argv[1:] if argv is None else argv)
    folder = campaign_dir()
    folder.mkdir(parents=True, exist_ok=True)
    try:
        if args.clear_dead:
            clear_dead(folder, args.owner)
            return 0
        return run(folder, args)
    except SlotError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    raise SystemExit(main())
