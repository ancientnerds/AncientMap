"""Private PostgreSQL for transaction tests. No existing database is accepted."""

from __future__ import annotations

import os
import secrets
import socket
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import URL, create_engine
from sqlalchemy.engine import Engine


@pytest.fixture(scope="session")
def _cluster(tmp_path_factory: pytest.TempPathFactory) -> Iterator[URL]:
    """Start an empty, password-protected cluster on loopback for this test session."""
    if not os.environ.get("PG16_BIN"):
        pytest.fail("Set PG16_BIN to a private PostgreSQL 16 binary directory (DEVELOPMENT.md)")
    bin_dir = Path(os.environ["PG16_BIN"]).resolve(strict=True)
    suffix = ".exe" if os.name == "nt" else ""
    initdb = bin_dir / f"initdb{suffix}"
    pg_ctl = bin_dir / f"pg_ctl{suffix}"
    version = subprocess.check_output([initdb, "--version"], text=True)
    if not version.startswith("initdb (PostgreSQL) 16."):
        pytest.fail(f"Expected PostgreSQL 16 binaries, got {version.strip()}")
    temp = tmp_path_factory.mktemp("postgres")
    data = temp / "data"
    password = secrets.token_urlsafe(32)
    user = "test_owner"
    pwfile = temp / "bootstrap"
    try:
        with os.fdopen(os.open(pwfile, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as stream:
            stream.write(password + "\n")
        subprocess.run(
            [
                initdb,
                "-D",
                data,
                "-U",
                user,
                "--no-locale",
                "-E",
                "UTF8",
                "--auth=scram-sha-256",
                f"--pwfile={pwfile}",
            ],
            check=True,
            timeout=90,
        )
    finally:
        pwfile.unlink(missing_ok=True)
    host = "127.0.0.1"
    with socket.socket() as sock:
        sock.bind((host, 0))
        port = sock.getsockname()[1]
    ctl = [pg_ctl, "-D", data, "-w", "-t", "45"]
    with (data / "postgresql.conf").open("a", encoding="utf-8") as conf:
        conf.write(f"\nlisten_addresses = '{host}'\nport = {port}\n")
        conf.write("unix_socket_directories = ''\ntimezone = 'UTC'\n")
    log = temp / "server.log"
    server = subprocess.run([*ctl, "-l", log, "start"])
    if server.returncode:
        pytest.fail(log.read_text(encoding="utf-8", errors="replace"))
    try:
        yield URL.create("postgresql+psycopg2", user, password, host, port, "postgres")
    finally:
        subprocess.run([*ctl, "-m", "fast", "stop"], check=True)


@pytest.fixture
def pg_engine(_cluster: URL) -> Iterator[Engine]:
    """Separate schemas allow independent connections and real commits in each test."""
    schema = f"case_{secrets.token_hex(8)}"
    admin = create_engine(_cluster)
    with admin.begin() as conn:
        conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
    engine = create_engine(
        _cluster, connect_args={"options": f"-c search_path={schema} -c statement_timeout=15000"}
    )
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        admin.dispose()
