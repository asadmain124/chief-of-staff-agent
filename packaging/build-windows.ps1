# Build the Chief of Staff desktop app for Windows: the interface, the engine, and the Electron installer.
# Needs uv (https://docs.astral.sh/uv/) and Node.js 20+.
# Usage: powershell -ExecutionPolicy Bypass -File packaging\build-windows.ps1
#   -> dist\ChiefOfStaff-Setup-<version>-windows-x64.exe
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed" } }

Write-Host "== interface"
npm --prefix frontend ci --no-fund --no-audit; Check "npm ci (frontend)"
npm --prefix frontend run build; Check "interface build"

Write-Host "== engine"
# Built-in Google sign-in client (optional): from the publisher's secrets, never committed.
if ($env:COS_GOOGLE_CLIENT_ID -and $env:COS_GOOGLE_CLIENT_SECRET) {
  @{ google = @{ client_id = $env:COS_GOOGLE_CLIENT_ID; client_secret = $env:COS_GOOGLE_CLIENT_SECRET } } | ConvertTo-Json | Set-Content -Encoding utf8 src\chief_of_staff\oauth_clients.json
  Write-Host "built-in Google sign-in client included"
}
uv venv --python 3.13 --allow-existing build\venv-win | Out-Null
$py = "build\venv-win\Scripts\python.exe"
uv pip install --python $py -q --reinstall-package chief-of-staff ".[claude]" "pyinstaller>=6.11,<7"; Check "dependency install"
if (-not (Test-Path packaging\icons\icon.ico)) { & $py packaging\make_icons.py }
if (Test-Path dist\engine) { Remove-Item -Recurse -Force dist\engine }
& $py -m PyInstaller --noconfirm --clean --distpath dist --workpath build\pyinstaller packaging\engine.spec; Check "PyInstaller"
$version = & $py -c "from importlib.metadata import version; print(version('chief-of-staff'))"

Write-Host "== desktop app"
npm --prefix desktop ci --no-fund --no-audit; Check "npm ci (desktop)"
if (Test-Path desktop\dist) { Remove-Item -Recurse -Force desktop\dist }
Push-Location desktop
npx electron-builder --win nsis --x64 --publish never "-c.extraMetadata.version=$version"; Check "electron-builder"
Pop-Location
$setup = Get-ChildItem desktop\dist\*.exe | Select-Object -First 1
Copy-Item $setup.FullName dist\
Write-Host "Built: dist\$($setup.Name)"
