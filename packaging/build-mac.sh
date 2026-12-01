#!/bin/bash
# Build "Chief of Staff.app" and a .dmg on a Mac. Needs uv (https://docs.astral.sh/uv/).
# Usage: packaging/build-mac.sh            -> dist/Chief of Staff.app, dist/ChiefOfStaff-<version>-mac-<arch>.dmg
#        packaging/build-mac.sh --install  -> also copies the app into /Applications
set -euo pipefail
cd "$(dirname "$0")/.."
uv venv --python 3.13 --allow-existing build/venv-mac >/dev/null
PY=build/venv-mac/bin/python
uv pip install --python "$PY" -q '.[claude]' 'pyinstaller>=6.11,<7'
[ -f packaging/icons/icon.icns ] || "$PY" packaging/make_icons.py
rm -rf "dist/Chief of Staff.app" dist/ChiefOfStaff
"$PY" -m PyInstaller --noconfirm --clean --distpath dist --workpath build/pyinstaller packaging/chief-of-staff.spec
APP="dist/Chief of Staff.app"
codesign --force --deep --sign - "$APP"          # ad-hoc signature; Apple Silicon refuses unsigned code
VERSION=$("$PY" -c "from importlib.metadata import version; print(version('chief-of-staff'))")
DMG="dist/ChiefOfStaff-$VERSION-mac-$(uname -m).dmg"
STAGE=$(mktemp -d); cp -R "$APP" "$STAGE/"; ln -s /Applications "$STAGE/Applications"
rm -f "$DMG"; hdiutil create -quiet -volname "Chief of Staff" -srcfolder "$STAGE" -ov -format UDZO "$DMG"; rm -rf "$STAGE"
echo "Built: $APP"; echo "Built: $DMG"
if [ "${1:-}" = "--install" ]; then
  rm -rf "/Applications/Chief of Staff.app"; cp -R "$APP" /Applications/
  echo "Installed: /Applications/Chief of Staff.app"
fi
