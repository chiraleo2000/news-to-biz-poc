<#
  One-command local deploy for Windows + Docker Desktop with LM Studio as the model backend.

    powershell -ExecutionPolicy Bypass -File scripts\local_up.ps1

  1. checks Docker (and picks `docker-compose` or `docker compose`)
  2. creates .env from .env.example with generated local secrets (or only adds missing keys to an existing .env)
  3. checks that LM Studio answers at /v1/models, lists the loaded models and pins chat / embedding model ids
  4. builds and starts the whole stack (`up -d --wait`)
  5. prints the URLs and the active provider/model (GET /v1/system/llm)

  Options:
    -LmStudioUrl      host URL of the LM Studio server (default http://localhost:1234/v1)
    -ForceLmStudio    set LLM_PROVIDER / EMBED_PROVIDER to lmstudio in an existing .env
    -RequireLmStudio  stop if LM Studio is not reachable (default: warn, the stack falls back to rules / hash embeddings)
    -SkipBuild        start without rebuilding images
    -ComposeProfile   extra compose profile(s), e.g. crawl
  Nothing here is destructive: volumes are never removed.
#>
param(
  [string]$LmStudioUrl = 'http://localhost:1234/v1',
  [switch]$ForceLmStudio,
  [switch]$RequireLmStudio,
  [switch]$SkipBuild,
  [string[]]$ComposeProfile = @()
)
$ErrorActionPreference = 'Continue'
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$envFile = Join-Path $root '.env'
$example = Join-Path $root '.env.example'

function Say($m) { Write-Host "== $m" -ForegroundColor Cyan }
function Warn($m) { Write-Host "!! $m" -ForegroundColor Yellow }
function Fail($m) { Write-Host "XX $m" -ForegroundColor Red; exit 1 }

function New-Secret([int]$len = 32) {
  $chars = 'abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'
  -join (1..$len | ForEach-Object { $chars[(Get-Random -Maximum $chars.Length)] })
}

function Read-EnvFile([string]$path) {
  $map = [ordered]@{}
  if (Test-Path $path) {
    foreach ($line in [IO.File]::ReadAllLines($path)) {
      if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$') { $map[$Matches[1]] = $Matches[2] }
    }
  }
  return $map
}

function Set-EnvValue([string]$key, [string]$value) {
  $lines = [System.Collections.Generic.List[string]]([IO.File]::ReadAllLines($envFile))
  $found = $false
  for ($i = 0; $i -lt $lines.Count; $i++) {
    if ($lines[$i] -match "^\s*$([regex]::Escape($key))=") { $lines[$i] = "$key=$value"; $found = $true }
  }
  if (-not $found) { $lines.Add("$key=$value") }
  [IO.File]::WriteAllText($envFile, (($lines -join "`n") + "`n"), (New-Object Text.UTF8Encoding($false)))
}

# --- 1. Docker ---------------------------------------------------------------------------------
Say '1/5 Docker'
docker info *> $null
if ($LASTEXITCODE -ne 0) { Fail 'Docker is not running. Start Docker Desktop and retry.' }
$dc = $null
docker-compose version *> $null
if ($LASTEXITCODE -eq 0) { $dc = @('docker-compose') } else {
  docker compose version *> $null
  if ($LASTEXITCODE -eq 0) { $dc = @('docker', 'compose') }
}
if (-not $dc) { Fail 'Neither docker-compose nor the docker compose plugin works.' }
$env:COMPOSE_PROGRESS = 'plain'          # readable logs
$env:COMPOSE_PARALLEL_LIMIT = '1'        # parallel pip installs hit flaky Docker Desktop DNS
Write-Host ("compose command: " + ($dc -join ' '))
$dcExe = $dc[0]
$dcPre = @(); if ($dc.Count -gt 1) { $dcPre = $dc[1..($dc.Count - 1)] }
function Invoke-Compose { & $dcExe @dcPre @args }

# --- 2. .env -----------------------------------------------------------------------------------
Say '2/5 .env'
if (-not (Test-Path $envFile)) {
  $text = [IO.File]::ReadAllText($example)
  $text = [regex]::Replace($text, '(?m)^(JWT_SECRET)=.*$', { param($m) "JWT_SECRET=$(New-Secret 48)" })
  $text = [regex]::Replace($text, '(?m)^([A-Z0-9_]*(?:PASSWORD))=change-me[^\r\n]*$', { param($m) "$($m.Groups[1].Value)=$(New-Secret 24)" })
  [IO.File]::WriteAllText($envFile, $text.Replace("`r`n", "`n"), (New-Object Text.UTF8Encoding($false)))
  Write-Host 'created .env with generated local secrets (not tracked by git)'
} else {
  $have = Read-EnvFile $envFile
  $want = Read-EnvFile $example
  $added = @()
  foreach ($k in $want.Keys) {
    if (-not $have.Contains($k)) { Set-EnvValue $k $want[$k]; $added += $k }
  }
  if ($added.Count) { Write-Host ("added missing keys to .env: " + ($added -join ', ')) } else { Write-Host '.env exists and is complete' }
}
$cfg = Read-EnvFile $envFile
if ($ForceLmStudio) {
  Set-EnvValue 'LLM_PROVIDER' 'lmstudio'; Set-EnvValue 'EMBED_PROVIDER' 'lmstudio'
  $cfg = Read-EnvFile $envFile
}
foreach ($k in 'LLM_PROVIDER', 'EMBED_PROVIDER') {
  if ($cfg[$k] -ne 'lmstudio') { Warn "$k=$($cfg[$k]) in .env (LM Studio is the intended default; pass -ForceLmStudio to switch)" }
}

# --- 3. LM Studio ------------------------------------------------------------------------------
Say '3/5 LM Studio'
$models = @()
try {
  $resp = Invoke-RestMethod -Uri ($LmStudioUrl.TrimEnd('/') + '/models') -TimeoutSec 5
  $models = @($resp.data | ForEach-Object { $_.id })
} catch {
  $msg = "LM Studio is not answering at $LmStudioUrl ($($_.Exception.Message))"
  if ($RequireLmStudio) { Fail $msg }
  Warn $msg
  Warn 'Open LM Studio -> Developer -> Start Server (port 1234) and load a chat model. Continuing: the pipeline will use rule-based fallbacks until it is up.'
}
if ($models.Count) {
  Write-Host ("models reported by LM Studio: " + ($models -join ', '))
  $embedRx = 'embed|bge-|e5-|gte-|rerank'
  $chat = @($models | Where-Object { $_ -notmatch $embedRx })
  $emb = @($models | Where-Object { $_ -match $embedRx })
  if (-not $cfg['LMSTUDIO_MODEL'] -and $chat.Count) {
    # Prefer the largest model by the "<n>b" size in its id (better JSON); otherwise the first listed.
    $pick = $chat | Sort-Object { if ($_ -match '(\d+(?:\.\d+)?)b') { [double]$Matches[1] } else { 0 } } -Descending | Select-Object -First 1
    Set-EnvValue 'LMSTUDIO_MODEL' $pick; Write-Host "pinned LMSTUDIO_MODEL=$pick"
  }
  if (-not $cfg['LMSTUDIO_EMBED_MODEL'] -and $emb.Count) { Set-EnvValue 'LMSTUDIO_EMBED_MODEL' $emb[0]; Write-Host "pinned LMSTUDIO_EMBED_MODEL=$($emb[0])" }
  if (-not $chat.Count) { Warn 'No chat model is listed. Load one in LM Studio (e.g. a Gemma / Qwen instruct model).' }
  if (-not $emb.Count) { Warn 'No embedding model is listed: embeddings fall back to the built-in hash embedder (load nomic-embed-text-v1.5 for semantic search).' }
}

# --- 4. Build + start --------------------------------------------------------------------------
Say '4/5 build + start (up -d --wait)'
$profArgs = @(); foreach ($p in $ComposeProfile) { $profArgs += @('--profile', $p) }
if (-not $SkipBuild) {
  Invoke-Compose @profArgs build
  if ($LASTEXITCODE -ne 0) { Fail 'build failed (if pip/DNS timed out, just run the script again)' }
}
Invoke-Compose @profArgs up -d --wait
if ($LASTEXITCODE -ne 0) { Fail 'stack did not become healthy; inspect with: docker-compose ps ; docker-compose logs --tail 50 <service>' }

# --- 5. Summary --------------------------------------------------------------------------------
Say '5/5 ready'
$cfg = Read-EnvFile $envFile
function Port($k, $d) { if ($cfg[$k]) { $cfg[$k] } else { $d } }
$api = Port 'N2B_API_PORT' '18010'
Write-Host ("Console      http://127.0.0.1:" + (Port 'N2B_CONSOLE_PORT' '13000'))
Write-Host ("API / docs   http://127.0.0.1:$api/docs")
Write-Host ("MCP          http://127.0.0.1:" + (Port 'N2B_MCP_PORT' '8101') + '/mcp')
Write-Host ("MinIO        http://127.0.0.1:" + (Port 'N2B_MINIO_CONSOLE_PORT' '19001'))
Write-Host ("Neo4j        http://127.0.0.1:" + (Port 'N2B_NEO4J_HTTP_PORT' '17474'))
Write-Host 'Demo logins (admin@betimes.local / user@ / viewer@): passwords are the DEMO_*_PASSWORD values in .env'
try {
  $st = Invoke-RestMethod -Uri "http://127.0.0.1:$api/v1/system/llm" -TimeoutSec 20
  Write-Host 'Active model backend (GET /v1/system/llm):' -ForegroundColor Green
  $st | ConvertTo-Json -Depth 6
  if ($st.lmstudio -and -not $st.lmstudio.reachable) {
    Warn 'The API container cannot reach LM Studio. See README "LM Studio" troubleshooting (host.docker.internal / firewall / server not started).'
  }
} catch { Warn "could not read /v1/system/llm: $($_.Exception.Message)" }
