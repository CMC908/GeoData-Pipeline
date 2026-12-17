# GeoData Pipeline setup for Windows (PowerShell).
#   powershell -ExecutionPolicy Bypass -File setup_windows.ps1        # runtime dependencies
#   powershell -ExecutionPolicy Bypass -File setup_windows.ps1 -Dev   # plus test/lint tools
param([switch]$Dev)
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$py = $null
foreach ($v in @("3.12", "3.13", "3.11")) {
    try { & py "-$v" -c "import sys" 2>$null; if ($LASTEXITCODE -eq 0) { $py = @("py", "-$v"); break } } catch {}
}
if (-not $py) {
    try { & python -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)"; if ($LASTEXITCODE -eq 0) { $py = @("python") } } catch {}
}
if (-not $py) { Write-Error "Python 3.11+ not found. Install it from https://www.python.org/downloads/ (tick 'Add to PATH')." }
Write-Host "Using:" (& $py[0] $py[1..9] --version)

if (-not (Test-Path ".venv")) { & $py[0] $py[1..9] -m venv .venv }
$vpy = ".\.venv\Scripts\python.exe"
& $vpy -m pip install --upgrade pip
if ($Dev) { & $vpy -m pip install -r requirements-dev.txt } else { & $vpy -m pip install -r requirements.txt }
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env"; Write-Host "Created .env from .env.example - edit the database settings." }
& $vpy scripts\verify_installation.py
Write-Host ""
Write-Host "Next: run_windows.bat pipeline   (or: run_windows.bat dashboard)"
