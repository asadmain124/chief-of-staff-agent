"""Where the app keeps its files on each operating system."""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "ChiefOfStaff"


def app_home() -> Path:
    """Per-user folder for roles, settings and data. Override with COS_HOME."""
    if os.environ.get("COS_HOME"):
        return Path(os.environ["COS_HOME"]).expanduser()
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP_NAME


def ensure_home(home: Path) -> Path:
    for sub in ("roles", "signatures", "data", "briefs"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    return home
