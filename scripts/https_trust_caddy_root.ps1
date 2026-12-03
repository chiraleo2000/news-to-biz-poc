<#
.SYNOPSIS
  Trust Caddy's local root CA (used by the optional "https" compose profile) for the CURRENT USER.

.DESCRIPTION
  Copies /data/caddy/pki/authorities/local/root.crt out of the running caddy container and imports it
  into Cert:\CurrentUser\Root. CurrentUser scope needs NO administrator rights (Windows will show a
  one-time confirmation dialog for the new root; click "Yes"). Idempotent: if a certificate with the
  same thumbprint is already trusted, nothing is changed. Nothing is ever removed.

  Firefox uses its own store; import the exported .crt there manually if you use it.

.EXAMPLE
  docker compose --profile https up -d --no-deps caddy
  .\scripts\https_trust_caddy_root.ps1
#>
[CmdletBinding()]
param(
    [string]$Container = "",
    [string]$OutFile = (Join-Path $env:TEMP "n2b-caddy-local-root.crt")
)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
Push-Location $repo
try {
    if (-not $Container) {
        $Container = (docker compose --profile https ps -q caddy 2>$null | Select-Object -First 1)
    }
    if (-not $Container) {
        throw "caddy container is not running. Start it first: docker compose --profile https up -d --no-deps caddy"
    }

    # Caddy creates the root CA on first TLS handshake/startup; wait briefly for it.
    $ok = $false
    for ($i = 0; $i -lt 15; $i++) {
        docker cp "${Container}:/data/caddy/pki/authorities/local/root.crt" $OutFile 2>$null
        if ($LASTEXITCODE -eq 0 -and (Test-Path $OutFile)) { $ok = $true; break }
        Start-Sleep -Seconds 1
    }
    if (-not $ok) { throw "Could not copy root.crt from the container (is Caddy healthy? check: docker compose logs caddy)." }

    $cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($OutFile)
    $existing = Get-ChildItem Cert:\CurrentUser\Root | Where-Object { $_.Thumbprint -eq $cert.Thumbprint }
    if ($existing) {
        Write-Host "Already trusted (CurrentUser\Root): $($cert.Subject)  [$($cert.Thumbprint)]" -ForegroundColor Green
    } else {
        Import-Certificate -FilePath $OutFile -CertStoreLocation Cert:\CurrentUser\Root | Out-Null
        Write-Host "Imported Caddy local root CA into CurrentUser\Root (no admin needed): $($cert.Subject)  [$($cert.Thumbprint)]" -ForegroundColor Green
    }
    Write-Host "Exported copy: $OutFile"
    Write-Host "Restart the browser, then open the https URL (default https://localhost:18443). Firefox: import the .crt manually."
}
finally {
    Pop-Location
}
