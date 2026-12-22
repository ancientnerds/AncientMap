"""The page server: `web_store.py read` and `batch` answered by one process that stays.

    ./.venv/Scripts/python.exe scripts/remediation/web_server.py        # until it is stopped

It writes its address and a token to `<store>/server.json` and removes the file when it ends; the calls
find it there (`web_client.py`). It listens on this machine alone and answers only what the two
commands print, for a caller that knows the token. Every call has a thread, all share one `StoreClient`,
so the machine's one queue paces them as before and a host's connection is used again. It runs the code
it was started with: after a change to `web_store.py`, `web_queue.py` or `opus_audit/quotes.py` start it
again: the new one takes the calls over, the old one can be stopped when its last call is answered. A
killed server leaves the file behind; a call that finds nobody there does the work itself.
"""

from __future__ import annotations

import argparse
import hmac
import io
import json
import os
import secrets
import socketserver
import sys
import threading
from collections.abc import Callable, Sequence
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

import run_files as RF
import web_queue as WQ
import web_store as WS

#: What `web_client.SERVER_FILE` is called in the store.
SERVER_FILE = "server.json"
Say = Callable[[dict[str, Any]], None]
_PARSING = threading.Lock()  # argparse writes to the process's own streams


def reply(argv: list[str], stdin: str, client: WS.StoreClient, say: Say) -> int:
    """What `web_store.py` prints for this call, said part by part, and its exit code."""
    shown = io.StringIO()
    try:
        with _PARSING, redirect_stdout(shown), redirect_stderr(shown):
            args = WS.parser().parse_args(argv)
    except SystemExit as exc:
        say({"err" if exc.code else "out": shown.getvalue()})
        return int(exc.code or 0)
    try:
        if args.command == "batch":
            return WS.batch(stdin.splitlines(), client, lambda text: say({"out": text}))
        code, text = WS.read_one(args, client)
    except (WS.StoreError, WQ.QueueDamaged) as exc:
        code, text = WS.EXIT_NOT_READ, f"NOT READ: {args.command}: {exc}"
    say({"err" if code else "out": text})
    return code


class Server(socketserver.ThreadingTCPServer):
    """One thread per call, on a free port of 127.0.0.1."""

    daemon_threads = True
    request_queue_size = 128

    def __init__(self, client: WS.StoreClient) -> None:
        super().__init__(("127.0.0.1", 0), Call)
        self.client = client
        self.token = secrets.token_hex(16)

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A caller that went away (its shell's time was up) is no error; its page is kept."""
        if not isinstance(sys.exception(), ConnectionError):
            super().handle_error(request, client_address)


class Call(socketserver.StreamRequestHandler):
    server: Server

    def _say(self, part: dict[str, Any]) -> None:
        self.wfile.write(json.dumps(part).encode("ascii") + b"\n")

    def handle(self) -> None:
        call = json.loads(self.rfile.readline())
        if not hmac.compare_digest(str(call["token"]), self.server.token):
            return
        self._say({"code": reply(call["argv"], call["stdin"], self.server.client, self._say)})


def serve(server: Server, path: Path) -> None:
    """Answer until the server is shut down, its address in `path` meanwhile."""
    partial = path.with_suffix(".tmp")
    RF.write_json(
        partial, {"port": server.server_address[1], "token": server.token, "pid": os.getpid()}
    )
    os.replace(partial, path)
    try:
        server.serve_forever()
    finally:
        if json.loads(path.read_text(encoding="utf-8"))["token"] == server.token:
            path.unlink()  # else a newer server has taken over, and the calls go there


def main(argv: Sequence[str] | None = None) -> int:
    about = "Answer web_store.py read and batch for the whole machine until it is stopped."
    argparse.ArgumentParser(description=about).parse_args(argv)  # no option but --help
    with WS.StoreClient() as client, Server(client) as server:
        print(f"page server on port {server.server_address[1]}", flush=True)
        try:
            serve(server, client.store.root / SERVER_FILE)
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
