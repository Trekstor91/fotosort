# Baut FotoSortierer-Setup.exe auf einem Windows-Rechner.
# Voraussetzungen: Python 3.12 (python.org), Inno Setup 6 (iscc im PATH oder Standardpfad).
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\..")
python -m venv .venv
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\pip install -r requirements-dev.txt
try { .\.venv\Scripts\python packaging\fetch_exiftool.py } catch { Write-Warning "ExifTool nicht geladen – App nutzt eingebauten Leser." }
.\.venv\Scripts\pyinstaller packaging\FotoSortierer.spec --noconfirm
$iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
if (-not $iscc) { $iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
& $iscc packaging\windows\FotoSortierer.iss
Write-Host "Fertig: dist\FotoSortierer-Setup.exe"
