<#
  Shows which LLM / embedding provider is active and whether LM Studio is reachable
  (from the host and from inside the API container).
    powershell -ExecutionPolicy Bypass -File scripts\llm_status.ps1 [-ApiPort 18010] [-LmStudioUrl http://localhost:1234/v1]
#>
param(
  [int]$ApiPort = 0,
  [string]$LmStudioUrl = 'http://localhost:1234/v1'
)
$root = Split-Path $PSScriptRoot -Parent
if (-not $ApiPort) {
  $ApiPort = 18010
  $envFile = Join-Path $root '.env'
  if (Test-Path $envFile) {
    $m = Select-String -Path $envFile -Pattern '^N2B_API_PORT=(\d+)' | Select-Object -First 1
    if ($m) { $ApiPort = [int]$m.Matches[0].Groups[1].Value }
  }
}

Write-Host "== LM Studio on the host ($LmStudioUrl)" -ForegroundColor Cyan
try {
  $r = Invoke-RestMethod -Uri ($LmStudioUrl.TrimEnd('/') + '/models') -TimeoutSec 5
  $r.data | ForEach-Object { Write-Host ("  " + $_.id) }
} catch { Write-Host "  NOT reachable: $($_.Exception.Message)" -ForegroundColor Yellow }

Write-Host "== Active backend according to the API (http://127.0.0.1:$ApiPort/v1/system/llm)" -ForegroundColor Cyan
try {
  Invoke-RestMethod -Uri "http://127.0.0.1:$ApiPort/v1/system/llm" -TimeoutSec 20 | ConvertTo-Json -Depth 6
} catch { Write-Host "  API not reachable: $($_.Exception.Message)" -ForegroundColor Yellow }
