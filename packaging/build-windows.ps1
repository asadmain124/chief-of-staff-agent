# Build ChiefOfStaff.exe on Windows. Needs uv (https://docs.astral.sh/uv/).
# Usage: powershell -ExecutionPolicy Bypass -File packaging\build-windows.ps1  -> dist\ChiefOfStaff.exe
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
uv venv --python 3.13 --allow-existing build\venv-win | Out-Null
$py = "build\venv-win\Scripts\python.exe"
uv pip install --python $py -q ".[claude]" "pyinstaller>=6.11,<7"
if ($LASTEXITCODE -ne 0) { throw "dependency install failed" }
if (-not (Test-Path packaging\icons\icon.ico)) { & $py packaging\make_icons.py }
& $py -m PyInstaller --noconfirm --clean --distpath dist --workpath build\pyinstaller packaging\chief-of-staff.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
Write-Host "Built: dist\ChiefOfStaff.exe"
