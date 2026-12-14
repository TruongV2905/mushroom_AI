$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$PythonExe = Join-Path $Root ".venv\Scripts\python.exe"

if (-not (Test-Path $PythonExe)) {
    throw "Virtual environment not found at $PythonExe. Run scripts\setup.ps1 first."
}

Push-Location $Root
try {
    & $PythonExe -m capture_service.server
} finally {
    Pop-Location
}
