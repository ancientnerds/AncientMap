#!/bin/sh
# Local gates for every checkout, including Git worktrees. Never install on demand.
set -eu

cd "$(dirname "$0")/.."
root=$(pwd -P)
venv="$root/.venv"
if [ ! -d "$venv" ]; then
    # Linked worktrees use the main checkout's environment without a directory junction.
    common=$(git rev-parse --path-format=absolute --git-common-dir)
    venv=$(dirname "$common")/.venv
fi

case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*) python="$venv/Scripts/python.exe"; imports="$venv/Scripts/lint-imports.exe" ;;
    *) python="$venv/bin/python"; imports="$venv/bin/lint-imports" ;;
esac
site=ancient-nerds-map
require_tool() {
    if [ ! -x "$1" ]; then
        printf 'check: missing executable %s\n' "$1" >&2
        exit 1
    fi
}
run() {
    printf '\n==> %s\n' "$*"
    "$@"
}

require_tool "$python"
require_tool "$imports"
command -v npm >/dev/null || { echo "check: npm is missing" >&2; exit 1; }
for tool in tsc vitest; do
    require_tool "$site/node_modules/.bin/$tool"
    require_tool "video/node_modules/.bin/$tool"
done
for tool in knip vite size-limit; do
    require_tool "$site/node_modules/.bin/$tool"
done

export PYTHONUTF8=1
run "$python" -m ruff check api/ pipeline/
run "$python" -m ruff format --check api/ pipeline/
run "$imports"
run "$python" -m vulture api/ pipeline/ .vulture_whitelist.py --min-confidence 80
run "$python" pipeline/generate_shared_data.py --verify
run "$python" -m mypy api/
(
    # Same dummy values as CI. A unit test must not need a developer's credentials.
    export LYRA_ANTHROPIC_API_KEY=ci-dummy LYRA_MINIMAX_API_KEY=ci-dummy
    export ANTHROPIC_API_KEY=ci-dummy MINIMAX_API_KEY=ci-dummy LYRA_THEO_LOW_PRIORITY=0
    # Native database drivers need their own isolation from the checkout's .env. Redis is
    # read from REDIS_URL alone, and without it the default port of the machine.
    export POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=1 REDIS_URL=redis://127.0.0.1:1/0
    run "$python" -m pytest -p tests.local_only -q -rs --timeout 90 -m "not integration and not live_llm" --tb=short
)
(
    cd "$site"
    run npm run type-check
    run ./node_modules/.bin/tsc -p video/tsconfig.json --noEmit
    run ./node_modules/.bin/knip --no-progress --include=files,dependencies,devDependencies
    run npm run test -- --maxWorkers=4
    run npm run build
    run npm run size
    run npm run build:ssr
)
(
    cd video
    run npm run typecheck
    run npm run test -- --maxWorkers=4
)
printf '\nAll local gates passed.\n'
