"""The one exception type every studio step raises for a user-facing failure.

The CLI prints its message and exits 2. Anything else (a bug) propagates with its traceback.
"""

from __future__ import annotations

import subprocess
from pathlib import Path


class StudioError(RuntimeError):
    """A studio step cannot go on; the message says exactly why and what to fix."""


def tool_reason(exc: subprocess.CalledProcessError) -> str:
    """Why ffmpeg or ffprobe failed: the tool, its exit code and the end of its stderr.

    pipeline.video runs them with capture_output, so without this the reason (for example "No
    NVENC capable devices found") would be lost behind a bare exit code.
    """
    stderr = exc.stderr or ""
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", "replace")
    tool = Path(str(exc.cmd[0])).name
    return f"{tool} failed (exit {exc.returncode}): {stderr.strip()[-2000:]}"
