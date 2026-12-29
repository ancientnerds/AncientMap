# Development and release checks

The local gate is `./scripts/check.sh` in Git Bash or a POSIX shell. It runs from the
checkout that owns the script, including when invoked from another directory. Use
`& 'C:\Program Files\Git\bin\bash.exe' ./scripts/check.sh` in Windows PowerShell.
A missing tool, a failed test or a stale generated asset stops the command.

## Setup

Use the repository Python environment. `pyproject.toml` requires Python 3.11 or later.
CI uses 3.11. The workstation uses 3.13. Set up a fresh environment only if the
project environment is missing. In a linked checkout the script looks for the local
`.venv` first and otherwise uses the main checkout's `.venv`. Keep worktrees independent,
especially for files under `output/`. Directory junctions can make removing one worktree
erase another's environment.

- The backend test job installs `requirements-api.txt` and `requirements.lyra.txt` plus
  the test and geodata packages listed under `tests` in `.github/workflows/ci.yml`.
  Other pipeline tools have separate requirements. Use the pins in the active workflow
  for Ruff, mypy, import-linter and Vulture. Check the dependency-aware API types as well
  as CI's separate lint-only environment when auditing or changing API models.
- Run `npm ci` in `ancient-nerds-map/` and `video/` with their own lockfiles.
  CI selects Node 20 for the site and Node 22 for the renderer. The recorder is a third
  TypeScript project under `ancient-nerds-map/video/`.
- Install Git LFS. The tests need hydrated `public/data/historical/**` and
  `data/boundaries/countries.geojson`. Do not copy production data or keys to run unit tests.
  The gate supplies CI's dummy model settings only to the pytest process. The default
  database engine reads `POSTGRES_*` settings independently of `DATABASE_URL`. Pointing
  the latter at SQLite does not isolate a test. Use the session fakes in `tests/fake_sql.py`
  and substitute every network client or job launcher in unit tests.
  The local command directs the default PostgreSQL and Redis settings to loopback port 1.
  Its pytest plugin `tests.local_only` blocks external Python socket lookups and connects
  and fails the run even when the caller swallowed the exception. Native drivers, subprocesses
  and the Node test suites have separate transports. Review those mocks independently.
  Keep `STUDIO_ASSETS` and test fixtures isolated before importing modules that resolve paths.

## What the command covers

Read [the script](../../scripts/check.sh) for the exact commands. It checks backend
lint and formatting, import boundaries, dead code, shared data, mypy, the database-free
test selection and project contracts. It checks the site, recorder and renderer types,
unused frontend files and dependencies, both Vitest suites, production size budget and
browser and SSR builds. The builds write to the checkout's generated build directories.
Production, live models, release infrastructure and browser/GPU proof remain separate.

In Git Bash, from the root of a Windows checkout with its own environment, focused examples are

```bash
./.venv/Scripts/python.exe -m pytest -q -rs --timeout 90 -m "not integration and not live_llm" tests/api/test_seo_shell.py
./.venv/Scripts/python.exe pipeline/generate_shared_data.py --verify
(cd ancient-nerds-map && ./node_modules/.bin/vitest run src/seo/__tests__/render.test.tsx)
(cd video && npm run test)
```

Check the actual marker selection even when running one file. Report each skip and
distinguish expected missing fixtures from failures. A test that sometimes passes
needs diagnosis. An unprefixed `python` may select a foreign environment.
Use the equals form of comma-separated arguments in Windows PowerShell, for example
`--include=files,dependencies,devDependencies`.

### Transaction tests

Use only a private instance for row locks, commit ordering or PostgreSQL-specific SQL.
Set `PG16_BIN` to the absolute directory containing PostgreSQL 16 `initdb` and `pg_ctl`
and run this isolated test directory as a regular user.

```bash
./.venv/Scripts/python.exe -m pytest -q -rs --timeout 90 -m integration tests/postgres
```

The fixture creates a temporary cluster on loopback with a random password and port and
an empty schema per test. It accepts no existing connection URL. It stops the server
after the session. These tests use synthetic tables and data. They do not prove the
PostGIS, Redis, Qdrant or full-service paths. Never omit the directory from that command.
The other integration tests can insert real rows. Never target production or bring up
the project compose stack for a test.

### Browser and data

Run `npm run dev` in `ancient-nerds-map/` for the site. Vite serves root `public/data/` at
`/data`. Its `/api` and `/goto` proxy uses `VITE_DEV_API_TARGET`, normally localhost:8000.
Avoid pointing a development session at a live API. The browser's DataStore requests sources
from the API and starts with `DEFAULT_SOURCE`. The exporter separately writes `on` from
`enabled_by_default` in `sources.json`. Do not confuse an active source with a selected source.

The frontend's old LFS snapshots have a shrinking manifest at
`tests/frontend/legacy_snapshots.json`. An ignored directory can still hold tracked files.
The deployment's `git clean -fd` removes neither those files nor ignored exports.
New exports belong exclusively under repository-root `public/data/`.
For shared game and historical data change the Python constants and run
`pipeline/generate_shared_data.py`. The globe layers have a dedicated builder and test.
Before changing browser, service worker or hydration behavior consult
[the project lessons](PROJECT_LESSONS.md) and verify actual client behavior.

## Release gates

A check is never permission to publish. The production pipeline is the `deploy` job in
[ci.yml](../../.github/workflows/ci.yml). Keep the pre-push hook and CI checks intact.
Local hooks need `git config core.hooksPath .githooks` once per clone. Preserve LF endings,
the executable bit in the Git index and Git LFS forwarding. On Windows check the index
mode with `git ls-files --stage`. Use `git add --chmod=+x` for executable scripts.
Forced Git LFS installation can replace the pre-push hook. Check it against Git after
installation. Local hooks cannot cover web merges or a manually started workflow.
Verify remote branch protection and required checks separately before release.
The local hook checks the tracked tree against the pushed commit and selects renderer
gates by a diff from the fetched remote main. It also runs on a dry run to main.
It does not prove that untracked input files will exist in CI. A skipped gate is not a pass.

For a release, review the whole diff, obtain authorization, run CI on the work branch first
and check which path-filtered jobs ran. Verify the following separately from the local gate.

- Run CI's dependency-light mypy, the security and supply-chain gates and the required
  checks on the target operating system. For Semgrep use the local rules and disable
  metrics. Scan the full Git history with Gitleaks and redact findings. Never include a
  credential value in a report.
- Run `pip-audit` against the three requirement files named by the workflow with the
  exceptions for that file only. The owner allowed CVE-2026-137940 for Pillow on
  2026-12-25 while no fixed version was available. Revisit the pin and propose removal
  of that exception when possible. CVE-2026-25990 is excepted only for the API file.
  Run `npm audit --audit-level=critical` in both Node projects. Fix critical dependencies
  instead of ignoring them.
- Use Trivy on copies of the Dockerfiles and compose file only. The separate image scan
  needs a built API image. Do not scan unrelated local files or start compose.
- Check [the Studio runbook](STUDIO.md) for private local GPU checks and the manual
  verification of real captures. The unit suite cannot establish a working render path.

### Deployment invariants

A push or manual workflow run on `main` deploys. CI checks the commit it will fast-forward
to. Manual edits on the VPS can be lost. The deploy applies pending SQL files by filename
and records each success in `applied_migrations`. Edit no applied migration. A changed
frontend, missing logo or mismatched build commit triggers a fresh browser build and SSR
bundle. Preserve prior hashed assets for the existing retention window.

The API and Lyra images both include `pipeline/`. SSR ships its own bundle. API drift
on either port forces a rebuild. A missing Theo container differs from a busy worker.
Do not interrupt running research or recreate the database volume. The rolling API path
starts SSR first, checks its health, then checks API instances on 8000 and 8001 in turn.
After an authorized deployment verify both running commits, `dist/.built-commit` and the
served pages. A green CI job alone cannot establish what a client receives.

### Credit ledger upgrade

Ship migration 0033 together with the corrected Lyra startup. Ensure older instances
cannot rerun their previous startup migration. It could drop repeated ledger events
and reclassify the remaining ones. The old partial index blocks a second purchase or
adjustment for the same player and reason. Migration 0033 removes only that index.
The three-column unique constraint continues to protect explicit role periods.
Historical amounts and periods must be reconciled against an independent record
before any manual repair. The migration makes no assumptions about missing history.
