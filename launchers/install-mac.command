#!/bin/bash
# Chief of Staff installer for macOS. Double-click this file, or run it in Terminal.
set -euo pipefail
cd "$(dirname "$0")/.."
if ! command -v uv >/dev/null 2>&1; then
  echo "This app needs 'uv' (a small, free Python installer from Astral)."
  echo "Install it by pasting this line into Terminal, then run this installer again:"
  echo
  echo "    curl -LsSf https://astral.sh/uv/install.sh | sh"
  echo
  read -r -p "Press Return to close." _
  exit 1
fi
uv tool install --force --python 3.13 "$(pwd)[claude]"
launcher="$HOME/Desktop/Chief of Staff.command"
printf '#!/bin/bash\nexport PATH="$HOME/.local/bin:$PATH"\nexec cos app\n' > "$launcher"
chmod +x "$launcher"
echo
echo "Installed. Double-click 'Chief of Staff' on your Desktop to start."
read -r -p "Press Return to close." _
