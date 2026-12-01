"""Secret lookup. Secrets never live in code, config files or logs.

Order: a mounted secret file (hosted containers), then the operating system's own store:
macOS Keychain and Windows Credential Manager through `keyring`, Linux through `secret-tool`.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

SERVICE = "chief-of-staff"


class SecretNotFound(Exception):
    pass


def _secrets_dir() -> Path:
    return Path(os.environ.get("COS_SECRETS_DIR", "/run/secrets"))


def _keyring():
    if sys.platform.startswith("linux"):
        return None
    try:
        import keyring
        return keyring
    except ImportError:
        return None


def get_secret(name: str) -> str:
    f = _secrets_dir() / name
    if f.is_file():
        return f.read_text(encoding="utf-8").strip()
    kr = _keyring()
    if kr is not None:
        value = kr.get_password(SERVICE, name)
        if value:
            return value
    elif shutil.which("secret-tool"):
        r = subprocess.run(["secret-tool", "lookup", "service", SERVICE, "account", name], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    raise SecretNotFound(f"'{name}' has not been saved yet. Add it on the Setup page.")


def has_secret(name: str) -> bool:
    try:
        return bool(get_secret(name))
    except Exception:
        return False


def set_secret(name: str, value: str) -> None:
    kr = _keyring()
    if kr is not None:
        kr.set_password(SERVICE, name, value)
    elif shutil.which("secret-tool"):
        subprocess.run(["secret-tool", "store", "--label", f"{SERVICE} {name}", "service", SERVICE, "account", name],
                       input=value, text=True, check=True)
    else:
        raise SecretNotFound("This computer has no keychain the app can use. On Linux, install 'secret-tool' (libsecret) and try again.")
