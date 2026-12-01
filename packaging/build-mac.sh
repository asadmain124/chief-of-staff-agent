#!/bin/bash
# Build the Chief of Staff desktop app for macOS: the interface, the engine, and the Electron app around them.
# Needs uv (https://docs.astral.sh/uv/) and Node.js 20+.
# Usage: packaging/build-mac.sh            -> dist/Chief of Staff.app and dist/ChiefOfStaff-<version>-mac-<arch>.dmg
#        packaging/build-mac.sh --install  -> also copies the app into /Applications
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)
ARCH=$(uname -m)

echo "== interface"
npm --prefix frontend ci --no-fund --no-audit
npm --prefix frontend run build

echo "== engine"
# Built-in Google sign-in client (optional): from the publisher's secrets, never committed.
if [ -n "${COS_GOOGLE_CLIENT_ID:-}" ] && [ -n "${COS_GOOGLE_CLIENT_SECRET:-}" ]; then
  python3 -c 'import json,os; json.dump({"google": {"client_id": os.environ["COS_GOOGLE_CLIENT_ID"], "client_secret": os.environ["COS_GOOGLE_CLIENT_SECRET"]}}, open("src/chief_of_staff/oauth_clients.json", "w"))'
  echo "built-in Google sign-in client included"
fi
uv venv --python 3.13 --allow-existing build/venv-mac >/dev/null
PY=build/venv-mac/bin/python
uv pip install --python "$PY" -q --reinstall-package chief-of-staff '.[claude]' 'pyinstaller>=6.11,<7'
[ -f packaging/icons/icon.icns ] || "$PY" packaging/make_icons.py
rm -rf dist/engine
"$PY" -m PyInstaller --noconfirm --clean --distpath dist --workpath build/pyinstaller packaging/engine.spec
VERSION=$("$PY" -c "from importlib.metadata import version; print(version('chief-of-staff'))")

echo "== desktop app"
npm --prefix desktop ci --no-fund --no-audit
rm -rf desktop/dist
(cd desktop && npx electron-builder --mac dir --publish never -c.extraMetadata.version="$VERSION")
BUILT=$(find desktop/dist -maxdepth 2 -name "Chief of Staff.app" -type d | head -1)
APP="dist/Chief of Staff.app"
rm -rf "$APP"; cp -R "$BUILT" "$APP"
codesign --force --deep --sign - "$APP"          # ad-hoc signature; Apple Silicon refuses unsigned code
codesign --verify --deep "$APP"

DMG="dist/ChiefOfStaff-$VERSION-mac-$ARCH.dmg"
STAGE=$(mktemp -d); cp -R "$APP" "$STAGE/"; ln -s /Applications "$STAGE/Applications"
rm -f "$DMG"; hdiutil create -quiet -volname "Chief of Staff" -srcfolder "$STAGE" -ov -format UDZO "$DMG"; rm -rf "$STAGE"
echo "Built: $ROOT/$APP"; echo "Built: $ROOT/$DMG"
if [ "${1:-}" = "--install" ]; then
  osascript -e 'tell application id "io.chiefofstaff.desktop" to quit' >/dev/null 2>&1 || true
  rm -rf "/Applications/Chief of Staff.app"; cp -R "$APP" /Applications/
  echo "Installed: /Applications/Chief of Staff.app"
fi
