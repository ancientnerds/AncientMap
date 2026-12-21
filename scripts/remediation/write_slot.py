"""One production write at a time on this machine: runs one command under an exclusive slot.

The campaign of 2026-12-21 runs several lanes at once, and their writes share tables, journal
sequences and the acceptance of the step before. A lane therefore sends every command that writes
to production through this:

    $PY scripts/remediation/write_slot.py --owner cards --stamp 'wb-teaser-*' [--wait 3600] -- \\
        bash output/remediation/orchestration/wb_step.sh ...

* **The slot** is one file in the main checkout (`final-2026-12-21/WRITE_SLOT.json`), so every
  worktree meets the same one. It names the owner, the start time, the stamp, the command and its
  processes. A second caller is refused with that record, or waits `--wait SECONDS` for it.
* **A dead holder** (none of its processes lives) is reported with its label and refuses every
  caller, a waiting one too: its write may have landed halfway through its steps. Read the journal
  for its stamp first, then clear it with `--owner <you> --clear-dead`. That is recorded.
* **The night window.** Nothing starts between 02:10 and 04:45 UTC (dump 02:15, vector reindex
  03:00, static export 04:30) without `--allow-window`.
* **The restore drill.** Nothing starts unless the server's drill report of today (the server's
  date, Berlin time) ends in its good verdict. The drill:
  `ssh ancientnerds 'cd /var/www/ancientnerds/scripts/remediation && ./00_restore_drill.sh $(date +%F)_remediation'`.
* **The record.** `final-2026-12-21/WRITES.jsonl` gets a line at the start and one at the end with
  the exit code. A start without an end is a holder that died.

Exit codes: the command's own; 90 when nothing was started, or for `--clear-dead` nothing cleared.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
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
from prod_write import SSH_HOST, SSH_OPTIONS  # noqa: E402

CAMPAIGN = Path("output") / "remediation" / "final-2026-12-21"
SLOT = "WRITE_SLOT.json"
WRITES = "WRITES.jsonl"
WINDOW = (clock_time(2, 10), clock_time(4, 45))
#: The last line of a passed drill (`00_restore_drill.sh`).
GOOD_VERDICT = "VERDICT: dump is restorable and matches production row-for-row."
NO_REPORT = "NO DRILL REPORT"
DRILL_COMMAND = (
    "f=/var/www/ancientnerds/backups/$(date +%F)_remediation/DRILL_REPORT.txt; "
    f'if [ -f "$f" ]; then cat "$f"; else echo "{NO_REPORT}"; fi'
)
POLL_SECONDS = 5.0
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


def hold_with(folder: Path, record: dict[str, Any], child: subprocess.Popen[bytes]) -> None:
    """The slot is the command's as well: it outlives a slot process that is killed."""
    try:
        record["processes"].append(identity_of(child.pid))
    except psutil.NoSuchProcess:
        return  # it has ended already
    temp = _write_temp(folder, record)
    patiently(lambda: os.replace(temp, folder / SLOT))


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


def clear_dead(folder: Path, owner: str) -> None:
    path = folder / SLOT
    if not path.exists():
        raise SlotError("nobody holds the write slot")
    holder = json.loads(path.read_text(encoding="utf-8"))
    if not is_dead(holder):
        raise SlotError(f"the holder of the write slot lives: {describe(holder)}")
    now = utcnow()
    append(folder, {"event": "cleared-dead", "owner": owner, "at": _stamp_of(now), "holder": holder})  # fmt: skip
    patiently(path.unlink)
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
    """Today's drill report as the server holds it; empty when there is none."""
    proc = subprocess.run(
        ["ssh", *shlex.split(SSH_OPTIONS), SSH_HOST, DRILL_COMMAND],
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    if proc.returncode != 0:
        raise SlotError(f"the drill report cannot be read: {proc.stderr.strip()[-300:]}")
    return "" if proc.stdout.strip() == NO_REPORT else proc.stdout


def check_drill() -> None:
    lines = read_drill().strip().splitlines()
    if not lines or lines[-1].strip() != GOOD_VERDICT:
        raise SlotError(
            "today's restore drill has no good verdict on the server ("
            + (f"last line {lines[-1]!r}" if lines else "no report")
            + "); run 00_restore_drill.sh first"
        )


# ------------------------------------------------------------------------------ the run
def run(folder: Path, args: argparse.Namespace) -> int:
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
    try:
        check_window(args.allow_window)  # the wait may have ended inside the window
        check_drill()
        row = {k: record[k] for k in ("id", "owner", "stamp", "command")}
        record["at"] = _stamp_of(utcnow())  # the start, not the start of the wait
        append(folder, {"event": "start", "at": record["at"], **row})
        child = subprocess.Popen([program, *args.command[1:]])
        hold_with(folder, record, child)
        return child.wait()
    finally:
        # Interrupted while the command still runs: the slot stays its own, and `--clear-dead` frees
        # it once that process is gone.
        code = None if child is None else child.poll()
        if code is not None:
            append(folder, {"event": "end", "at": _stamp_of(utcnow()), "exit_code": code, **row})
        if child is None or code is not None:
            patiently((folder / SLOT).unlink)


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
