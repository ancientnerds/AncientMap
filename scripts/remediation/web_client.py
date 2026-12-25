"""The light half of `web_store.py read` and `batch`: hand the call to the running page server.

Starting `web_store.py` imports 700 modules, about a second of CPU, and dozens of agents read a page
every few seconds. While `web_server.py` runs on this machine, `web_store.py` asks it before its own
imports, so a call costs a tenth of that; without a server it does the work itself, with the same
output. Standard library only, on purpose: everything imported here is paid by every call.

The server's address and its token stand in `server.json` of the store of the checkout the command is
in. An answer is lines of JSON: `{"out": text}` and `{"err": text}` as they come, `{"code": n}` last.
"""

from __future__ import annotations

import json
import socket
import sys
from collections.abc import Sequence
from pathlib import Path

SERVER_FILE = Path(__file__).resolve().parents[2].joinpath(
    "output", "remediation", "cache", "web_store", "server.json"
)  # fmt: skip
#: What the server answers; an option that names a path is meant for the caller's directory.
COMMANDS = ("read", "batch")
_CONNECT_SECONDS = 5.0


def ask(argv: Sequence[str]) -> int | None:
    """Print the server's answer and return its exit code, or None when it is not for a server or
    none runs."""
    if not argv or argv[0] not in COMMANDS or any(a.startswith("--wiki-cache") for a in argv):
        return None
    try:
        server = json.loads(SERVER_FILE.read_text(encoding="utf-8"))
        link = socket.create_connection(("127.0.0.1", server["port"]), _CONNECT_SECONDS)
    except (FileNotFoundError, PermissionError, ConnectionRefusedError, TimeoutError):
        return None  # none runs, or one is writing its address this moment
    with link:
        link.settimeout(None)  # a page waits for its turn, as long as it does without a server
        # Taken before the call is sent: a server in this process (the tests) redirects both
        # streams of the process while it reads the command.
        out, err = sys.stdout, sys.stderr
        for stream in (out, err):
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        lines = sys.stdin.buffer.read().decode("utf-8") if argv[0] == "batch" else ""
        call = {"token": server["token"], "argv": list(argv), "stdin": lines}
        link.sendall(json.dumps(call).encode("ascii") + b"\n")
        with link.makefile("r", encoding="ascii") as answer:
            for line in answer:
                part = json.loads(line)
                if "code" in part:
                    return int(part["code"])
                stream = out if "out" in part else err
                print(part.get("out", part.get("err")), file=stream, flush=True)
    print("NOT READ: the page server ended before its answer, run this again", file=err)
    return 1
