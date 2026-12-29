# SPDX-License-Identifier: AGPL-3.0-only
"""Opt-in guard for the local pytest command. Never log addresses or arguments."""

import ipaddress
import os
import sys
from collections import Counter

import pytest


def _loopback(host: str | bytes | None) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", errors="replace")
    if not host or host.lower().rstrip(".") == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_unspecified


def pytest_sessionstart(session: pytest.Session) -> None:
    attempts: Counter[str] = Counter()

    def guard(event, args):
        if event == "socket.getaddrinfo":
            host = args[0]
        elif event == "socket.connect" and isinstance(args[1], tuple):
            host = args[1][0]
        else:
            return
        if _loopback(host):
            return
        # A retrying library or a broad exception handler may conceal this failure.
        location = os.environ.get("PYTEST_CURRENT_TEST", "collection").split("[", 1)[0]
        attempts[location] += 1
        raise OSError("Unmocked network call during the local test run")

    # The script starts pytest in a dedicated process. Keep the hook out of live runs.
    sys.addaudithook(guard)
    session.config.stash[_ATTEMPTS] = attempts


_ATTEMPTS = pytest.StashKey[Counter[str]]()


@pytest.hookimpl(tryfirst=True)
def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    attempts = session.config.stash[_ATTEMPTS]
    if not attempts:
        return
    if exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
    reporter = session.config.pluginmanager.getplugin("terminalreporter")
    if reporter is not None:
        reporter.write_sep("=", "Unexpected network calls in local tests")
        for location, count in sorted(attempts.items()):
            reporter.write_line(f"{location} ({count} blocked)")
