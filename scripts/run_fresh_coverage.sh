#!/usr/bin/env bash
# Fresh-start, real-user, full-stack coverage run (Linux / macOS / WSL twin of run_fresh_coverage.ps1).
#   1. tear the stack down WITH volumes   2. build + start with coverage instrumentation
#   3. backend tests (pytest) + UI journeys (Playwright, screenshots in tests/e2e/screenshots/desk)
#   4. stop services so coverage is flushed, then combine + report into docs/test-evidence/coverage
# Usage: scripts/run_fresh_coverage.sh [--skip-build] [--keep-stack]
set -uo pipefail
cd "$(dirname "$0")/.."
SKIP_BUILD=0; KEEP=0
for a in "$@"; do case "$a" in --skip-build) SKIP_BUILD=1 ;; --keep-stack) KEEP=1 ;; esac; done
DC=(docker compose -f docker-compose.yml -f docker-compose.coverage.yml -f docker-compose.e2e.yml)
# extra overlays (e.g. a local proxy/build tweak) can be added with N2B_EXTRA_COMPOSE="a.yml b.yml"
for f in ${N2B_EXTRA_COMPOSE:-}; do DC+=(-f "$f"); done
EV=docs/test-evidence
mkdir -p "$EV/coverage"

echo "== 1/5 fresh start"
"${DC[@]}" --profile test down -v --remove-orphans
rm -rf coverage-data && mkdir -p coverage-data && chmod 777 coverage-data
mkdir -p vault && find vault -mindepth 1 -not -name .gitkeep -delete 2>/dev/null; chmod 777 vault  # workers run as a non-root user
rm -rf tests/e2e/screenshots/desk && mkdir -p tests/e2e/screenshots/desk && chmod -R 777 tests/e2e/screenshots

echo "== 2/5 build + start (coverage instrumented)"
if [ "$SKIP_BUILD" = 0 ]; then
  "${DC[@]}" --progress plain build api mcp-ingest worker-ingest worker-tag worker-analyze collector-runner console || exit 1
fi
"${DC[@]}" up -d --wait || { "${DC[@]}" ps; exit 1; }
"${DC[@]}" ps --format 'table {{.Name}}\t{{.Status}}' | tee "$EV/compose-ps.txt"

echo "== 3/5 backend (pytest)"
"${DC[@]}" --profile test run --rm --build test-backend > "$EV/backend-pytest-coverage.txt" 2>&1
PY=$?
grep -E " passed| failed" "$EV/backend-pytest-coverage.txt" | tail -1

echo "== 4/5 UI journeys (Playwright)"
"${DC[@]}" --profile test run --rm --build playwright-e2e > "$EV/playwright-e2e.txt" 2>&1
E2E=$?
grep -E " passed| failed" "$EV/playwright-e2e.txt" | tail -2

echo "== 5/5 flush coverage + report"
"${DC[@]}" stop -t 25 api mcp-ingest worker-ingest worker-tag worker-analyze collector-runner
docker run --rm -v "$PWD:/src" -w /src python:3.11-slim sh -c '
pip install -q "coverage>=7.6" >/dev/null 2>&1
rm -f /tmp/.coverage*
coverage combine --rcfile=deploy/coverage/coveragerc.report --data-file=/tmp/.coverage --keep coverage-data
coverage report --rcfile=deploy/coverage/coveragerc.report --data-file=/tmp/.coverage > docs/test-evidence/coverage/coverage.txt
coverage json   --rcfile=deploy/coverage/coveragerc.report --data-file=/tmp/.coverage -o docs/test-evidence/coverage/coverage.json
coverage html   --rcfile=deploy/coverage/coveragerc.report --data-file=/tmp/.coverage -d docs/test-evidence/coverage/html
tail -n 45 docs/test-evidence/coverage/coverage.txt'
[ "$KEEP" = 1 ] || "${DC[@]}" up -d
echo "pytest exit=$PY  playwright exit=$E2E"
[ "$PY" = 0 ] && [ "$E2E" = 0 ]
