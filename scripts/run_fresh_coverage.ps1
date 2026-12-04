<#
  Fresh-start, real-user, full-stack coverage run.

  1. tear the stack down WITH volumes (empty Postgres / Redis / MinIO / Neo4j / vault)
  2. build + start every Python service with coverage instrumentation (docker-compose.coverage.yml)
  3. run the backend journey tests (HTTP / MCP clients) and the Playwright UI journeys on brand-new news data
  4. stop services gracefully so coverage data is flushed, then combine + report
  Output: docs/test-evidence/coverage/{coverage.txt,coverage.json,html/}
#>
param(
  [switch]$SkipBuild,
  [switch]$KeepStack
)
$ErrorActionPreference = 'Continue'
Set-Location (Split-Path $PSScriptRoot -Parent)
# e2e overlay = mock RSS site + collector may reach it (plan 11.1 channel B); coverage overlay = instrumented services
$dc = @('compose', '-f', 'docker-compose.yml', '-f', 'docker-compose.coverage.yml', '-f', 'docker-compose.e2e.yml')
$ev = 'docs/test-evidence'
New-Item -ItemType Directory -Force "$ev/coverage" | Out-Null

# LM Studio check: with LLM_PROVIDER=lmstudio the AI tests use the real model, so it must be loaded before we start
$envFile = '.env'
$provider = ''
if (Test-Path $envFile) {
  $m = Select-String -Path $envFile -Pattern '^LLM_PROVIDER=(.+)$' | Select-Object -First 1
  if ($m) { $provider = $m.Matches[0].Groups[1].Value.Trim() }
}
if ($provider -eq 'lmstudio') {
  try {
    $models = (Invoke-RestMethod -Uri 'http://localhost:1234/v1/models' -TimeoutSec 5).data | ForEach-Object { $_.id }
    Write-Host ("== LM Studio is up: " + ($models -join ', ')) -ForegroundColor Green
  } catch {
    Write-Host '== LM Studio is NOT reachable on http://localhost:1234 - start it and load the chat + embedding models, or the AI checks fall back to simple summaries' -ForegroundColor Yellow
  }
} else {
  Write-Host "== LLM_PROVIDER=$provider (AI checks use simple summaries)" -ForegroundColor Yellow
}

Write-Host '== 1/5 fresh start (down -v, wipe vault + coverage data)'
docker @dc --profile test down -v --remove-orphans
if (Test-Path coverage-data) { Remove-Item coverage-data -Recurse -Force }
New-Item -ItemType Directory -Force coverage-data | Out-Null
Get-ChildItem vault -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -ne '.gitkeep' } | Remove-Item -Recurse -Force
if (Test-Path tests/e2e/screenshots/desk) { Remove-Item tests/e2e/screenshots/desk -Recurse -Force }
New-Item -ItemType Directory -Force tests/e2e/screenshots/desk | Out-Null  # news-desk screenshots for the test report

Write-Host '== 2/5 build + start (coverage instrumented)'
if (-not $SkipBuild) { docker @dc --progress plain build api mcp-ingest worker-ingest worker-tag worker-analyze collector-runner console }
docker @dc up -d --wait
docker @dc ps --format 'table {{.Name}}\t{{.Status}}' | Tee-Object "$ev/compose-ps.txt"

Write-Host '== 3/5 backend real-user journeys (pytest)'
docker @dc --profile test run --rm --build test-backend *> "$ev/backend-pytest-coverage.txt"
$pyExit = $LASTEXITCODE
Select-String -Path "$ev/backend-pytest-coverage.txt" -Pattern ' passed| failed' | Select-Object -Last 1

Write-Host '== 4/5 UI journeys (Playwright)'
docker @dc --profile test run --rm --build playwright-e2e *> "$ev/playwright-e2e.txt"
$e2eExit = $LASTEXITCODE
Select-String -Path "$ev/playwright-e2e.txt" -Pattern ' passed| failed' | Select-Object -Last 2

Write-Host '== 5/5 flush coverage + report'
New-Item -ItemType Directory -Force docs/test-evidence/coverage | Out-Null
docker @dc stop -t 25 api mcp-ingest worker-ingest worker-tag worker-analyze collector-runner
$repo = (Get-Location).Path
$reportSh = @'
pip install -q "coverage>=7.6" >/dev/null 2>&1
rm -f /tmp/.coverage*
coverage combine --rcfile=deploy/coverage/coveragerc.report --data-file=/tmp/.coverage --keep coverage-data
coverage report --rcfile=deploy/coverage/coveragerc.report --data-file=/tmp/.coverage > docs/test-evidence/coverage/coverage.txt
coverage json   --rcfile=deploy/coverage/coveragerc.report --data-file=/tmp/.coverage -o docs/test-evidence/coverage/coverage.json
coverage html   --rcfile=deploy/coverage/coveragerc.report --data-file=/tmp/.coverage -d docs/test-evidence/coverage/html
tail -n 45 docs/test-evidence/coverage/coverage.txt
'@
# here-strings carry CRLF on Windows; sh chokes on it ("Bad fd number"), so strip CR first
docker run --rm -v "${repo}:/src" -w /src python:3.11-slim sh -c ($reportSh -replace "`r", '')
if (-not $KeepStack) { docker @dc up -d }  # bring services back (without coverage data collection concerns)
Write-Host "pytest exit=$pyExit  playwright exit=$e2eExit"
exit ([int]($pyExit -ne 0 -or $e2eExit -ne 0))
