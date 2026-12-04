# Stop the repo-health-doctor server started by install.ps1.
# NOTE: syntax-reviewed on the build machine; not executed there (no PowerShell).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (Test-Path ".doctor.pid") {
    $pidValue = Get-Content ".doctor.pid" -ErrorAction SilentlyContinue
    if ($pidValue) {
        try { Stop-Process -Id ([int]$pidValue) -ErrorAction Stop; Write-Host "Stopped repo-health-doctor (PID $pidValue)." }
        catch { Write-Host "No running server found for PID $pidValue." }
    }
    Remove-Item ".doctor.pid" -ErrorAction SilentlyContinue
} else {
    Write-Host "No .doctor.pid found - server is not running (or was started in the foreground)."
}
