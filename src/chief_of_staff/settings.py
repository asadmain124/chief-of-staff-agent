"""Non-secret settings, kept in cos.yaml. API keys and tokens are never written here."""
from __future__ import annotations

from pathlib import Path

import yaml

from .llm import PROVIDERS
from .roles import RoleConfigError

DEFAULTS = {"delivery": "local", "sync_minutes": 15, "llm_provider": "none", "llm_model": "", "llm_base_url": "",
            "llm_board_confidential": False}
ALLOWED = {"delivery": ("local", "drafts", "send"), "llm_provider": tuple(PROVIDERS)}
LEGACY = ("drafter", "model")


def load_settings(path: str | Path) -> dict:
    """delivery: local (outbox file) | drafts (provider Drafts folder) | send (send after approval)."""
    settings = dict(DEFAULTS)
    p = Path(path)
    if p.is_file():
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        unknown = set(raw) - set(DEFAULTS) - set(LEGACY)
        if unknown:
            raise RoleConfigError(f"{p}: unknown settings: {', '.join(sorted(unknown))}")
        if raw.get("drafter") == "claude" and "llm_provider" not in raw:   # older files
            raw["llm_provider"], raw["llm_model"] = "anthropic", raw.get("model", "")
        settings.update({k: v for k, v in raw.items() if k in DEFAULTS})
    for key, allowed in ALLOWED.items():
        if settings[key] not in allowed:
            raise RoleConfigError(f"{p}: {key} must be one of {', '.join(allowed)}")
    return settings


def save_settings(path: str | Path, settings: dict) -> None:
    clean = {k: settings[k] for k in DEFAULTS if k in settings}
    for key, allowed in ALLOWED.items():
        if clean.get(key, DEFAULTS[key]) not in allowed:
            raise RoleConfigError(f"{key} must be one of {', '.join(allowed)}")
    Path(path).write_text(encoding="utf-8", data="# No secrets in this file. Keys live in your keychain.\n"
                          + yaml.safe_dump(clean, sort_keys=False))
