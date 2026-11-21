"""Secret lookup. Secrets never live in code, config files or logs.

Order: a mounted secret file (/run/secrets/<name>, used in hosted containers, backed by the
cloud secrets manager), then the OS keychain (macOS `security`, Linux `secret-tool`).
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

SERVICE = "chief-of-staff"


class SecretNotFound(Exception):
    pass


def _secrets_dir() -> Path:
    return Path(os.environ.get("COS_SECRETS_DIR", "/run/secrets"))


def get_secret(name: str) -> str:
    f = _secrets_dir() / name
    if f.is_file():
        return f.read_text().strip()
    if shutil.which("security"):
        r = subprocess.run(["security", "find-generic-password", "-s", SERVICE, "-a", name, "-w"],
                           capture_output=True, text=True)
        if r.returncode == 0:
            return r.stdout.strip()
    if shutil.which("secret-tool"):
        r = subprocess.run(["secret-tool", "lookup", "service", SERVICE, "account", name],
                           capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    raise SecretNotFound(f"secret '{name}' not found; store it with: cos secret set {name}")


def set_secret(name: str, value: str) -> None:
    if shutil.which("security"):
        subprocess.run(["security", "add-generic-password", "-U", "-s", SERVICE, "-a", name, "-w", value], check=True)
    elif shutil.which("secret-tool"):
        subprocess.run(["secret-tool", "store", "--label", f"{SERVICE} {name}", "service", SERVICE, "account", name],
                       input=value, text=True, check=True)
    else:
        raise SecretNotFound("no OS keychain found; in hosted mode mount the secret as a file instead")
