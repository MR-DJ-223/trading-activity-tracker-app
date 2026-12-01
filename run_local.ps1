# Start QuantPulse India on Windows (PowerShell). First run creates .venv and installs packages.
#   .\run_local.ps1                 (opens the browser)
#   .\run_local.ps1 --no-browser
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 run.py @args          # 'py -3' = newest Python 3 installed
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    & python run.py @args
} else {
    Write-Host "Python 3.10+ not found. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH')."
    exit 1
}
