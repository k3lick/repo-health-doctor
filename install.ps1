# repo-health-doctor installer/launcher — Windows (PowerShell).
# Usage:
#   .\install.ps1              start in background
#   .\install.ps1 -Foreground  start in the foreground instead
#   .\install.ps1 -Stop        stop the background server
# NOTE: syntax-reviewed on the build machine; not executed there (no PowerShell).
param(
    [switch]$Foreground,
    [switch]$Stop
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Find-Python {
    foreach ($candidate in @("python", "python3", "py")) {
        $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
        if ($cmd) { return $candidate }
    }
    return $null
}

if ($Stop) {
    if (Test-Path ".doctor.pid") {
        $pidValue = Get-Content ".doctor.pid" -ErrorAction SilentlyContinue
        if ($pidValue) {
            try { Stop-Process -Id ([int]$pidValue) -ErrorAction Stop; Write-Host "Stopped repo-health-doctor (PID $pidValue)." }
            catch { Write-Host "No running server found for PID $pidValue." }
        }
        Remove-Item ".doctor.pid" -ErrorAction SilentlyContinue
    } else {
        Write-Host "No .doctor.pid found - server is not running."
    }
    exit 0
}

$py = Find-Python
if (-not $py) {
    Write-Host "Error: Python 3 is required but was not found on PATH."
    Write-Host "Install Python 3 from https://www.python.org/downloads/ and re-run."
    exit 1
}

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host "Warning: git not found - audits of git repos will fail until git is installed."
}

if (-not (Test-Path ".env") -and (Test-Path ".env.example")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example (edit it to add an optional AI key)."
}

$port = "8765"
if (Test-Path ".env") {
    $line = Get-Content ".env" | Where-Object { $_ -match "^PORT=" } | Select-Object -Last 1
    if ($line) { $port = ($line -split "=", 2)[1].Trim() }
}

if ($Foreground) {
    Write-Host "Starting repo-health-doctor on http://127.0.0.1:$port (foreground, Ctrl+C to stop)"
    & $py server.py
    exit 0
}

if (Test-Path ".doctor.pid") {
    $old = Get-Content ".doctor.pid" -ErrorAction SilentlyContinue
    if ($old) { try { Stop-Process -Id ([int]$old) -ErrorAction SilentlyContinue } catch {} }
    Remove-Item ".doctor.pid" -ErrorAction SilentlyContinue
}

$proc = Start-Process -FilePath $py -ArgumentList "server.py" -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput ".doctor.log" -RedirectStandardError ".doctor.err.log"
$proc.Id | Out-File ".doctor.pid" -Encoding ascii
Write-Host "Started (PID $($proc.Id)). Waiting for health check..."
for ($i = 0; $i -lt 10; $i++) {
    try {
        $resp = Invoke-WebRequest -Uri "http://127.0.0.1:$port/healthz" -UseBasicParsing -TimeoutSec 2
        if ($resp.StatusCode -eq 200) {
            Write-Host "Server is up. Dashboard: http://127.0.0.1:$port"
            Write-Host "Stop it with: .\install.ps1 -Stop"
            exit 0
        }
    } catch { Start-Sleep -Seconds 1 }
}
Write-Host "Server did not answer the health check yet - see .doctor.log"
exit 1
