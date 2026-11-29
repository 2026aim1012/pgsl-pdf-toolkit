<#
.SYNOPSIS
Device capacity benchmark on Windows itself (not inside WSL).
Full guide: docs\DEVICE_CAPACITY.md

.DESCRIPTION
Runs scripts\device_capacity.py on the built Windows app. Needs uv
(https://docs.astral.sh/uv/) and this project folder on a Windows drive.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File scripts\run_capacity_windows.ps1
Quick run (a few minutes) on dist\pgsl-pdf-toolkit\pgsl-pdf-toolkit.exe.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File scripts\run_capacity_windows.ps1 -Mode full
The complete benchmark (up to 2 hours).

.EXAMPLE
powershell -ExecutionPolicy Bypass -File scripts\run_capacity_windows.ps1 -App "$env:LOCALAPPDATA\Programs\PGSL PDF Toolkit\pgsl-pdf-toolkit.exe"
The installed app instead of the one in dist.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File scripts\run_capacity_windows.ps1 -Mode quick --only compress,ocr --repeat 3
Extra options go on to device_capacity.py (see: uv run python scripts\device_capacity.py --help).
#>
param(
    [string]$App = "",
    [ValidateSet("quick", "full")][string]$Mode = "quick",
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$Rest = @()
)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Error "uv is not installed: https://docs.astral.sh/uv/"
}
if (-not $App) { $App = "dist\pgsl-pdf-toolkit\pgsl-pdf-toolkit.exe" }
if (($App -ne "source") -and -not (Test-Path $App)) {
    Write-Error "No built app at $App. Build it first (docs\BUILDING.md): uv run pyinstaller pdf-toolkit.spec --noconfirm"
}

uv run python scripts\device_capacity.py --app $App --profile $Mode @Rest
exit $LASTEXITCODE
