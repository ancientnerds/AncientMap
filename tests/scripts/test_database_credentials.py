# SPDX-License-Identifier: AGPL-3.0-only
"""No tracked script carries a database password. It comes from the environment."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# A value that opens with one of these is a reference or a placeholder: $VAR, %VAR%, {var}, <pw>, ***.
LITERAL = r"(?=[^\s\"'$%{<*])"
LITERAL_PASSWORD = re.compile(
    rf"""
      (?i:PASSW(?:OR)?D)["']?\s*\]?\s*[:=]\s*["']{LITERAL}      # key = "x", ["KEY"] = "x", "key": "x"
    | (?:getenv|environ\.get|setdefault)\(\s*["']\w*PASSW(?:OR)?D["']\s*,\s*["']{LITERAL}  # a default
    | \$\{{\w*PASSW(?:OR)?D:?[-=](?=[^}}$])                     # a shell default
    | PASSW(?:OR)?D={LITERAL}(?=\w)                            # set KEY=x, export KEY=x, -e KEY=x
    | (?i:\bPASSWORD)\s+'{LITERAL}                             # CREATE USER ... PASSWORD 'x'
    | \bpostgres(?:ql)?(?:\+\w+)?://[^\s:/@"']+:{LITERAL}[^\s@/"']+@  # a connection URL
    """,
    re.VERBOSE,
)


@pytest.mark.parametrize(
    "line",
    [
        "set PGPASSWORD=example",
        "export PGPASSWORD='example'",
        "docker run -e POSTGRES_PASSWORD=example postgres",
        'PGPASSWORD="${POSTGRES_PASSWORD:-example}"',
        "psql -c \"CREATE USER reader WITH PASSWORD 'example';\"",
        'os.environ["POSTGRES_PASSWORD"] = "example"',
        'os.getenv("POSTGRES_PASSWORD", "example")',
        'psycopg2.connect(host=host, password="example")',
        '{"password": "example"}',
        "postgresql+psycopg2://reader:example@localhost/db",
    ],
)
def test_a_literal_password_is_recognised(line):
    assert LITERAL_PASSWORD.search(line)


@pytest.mark.parametrize(
    "line",
    [
        "set PGPASSWORD=%POSTGRES_PASSWORD%",
        'export PGPASSWORD="${POSTGRES_PASSWORD:?not set}"',
        'PGPASSWORD=$(grep -E "^POSTGRES_PASSWORD=" "$ENV_FILE" | cut -d= -f2-)',
        "psql -c \"CREATE USER reader WITH PASSWORD '$PGPASSWORD';\"",
        'os.environ["POSTGRES_PASSWORD"]',
        'os.getenv("POSTGRES_PASSWORD", "")',
        "psycopg2.connect(host=db.host, password=db.password)",
        "postgresql://reader:<pw>@localhost:15432/db",
        'f"postgresql://reader:{password}@localhost/db"',
    ],
)
def test_a_reference_to_the_password_is_allowed(line):
    assert not LITERAL_PASSWORD.search(line)


def test_no_tracked_script_assigns_a_literal_database_password():
    tracked = subprocess.run(
        ["git", "ls-files", "-z", "scripts"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split("\0")
    # The index still names a script whose removal is not staged yet.
    scripts = [name for name in tracked if name and (ROOT / name).is_file()]
    assert scripts
    # Name the place only. The report must never repeat the value.
    found = [
        f"{name}:{number}"
        for name in scripts
        for number, line in enumerate((ROOT / name).read_text(encoding="utf-8").splitlines(), 1)
        if LITERAL_PASSWORD.search(line)
    ]
    assert not found, f"Read the password from the environment: {found}"
