"""Per-role storage and the capability object that proves which role a caller is acting as.

In-process isolation is by capability: every data API takes a RoleContext and can only reach
that role's directory and memory namespace. Process isolation (one agent process per role)
is provided by the engine: one Hermes profile, and so one HERMES_HOME, per role.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .roles import Role

UNASSIGNED = "_unassigned"


class IsolationError(Exception):
    """An attempt to reach data outside the caller's role."""


class RoleContext:
    """Capability for one role. Everything that touches data requires one."""

    def __init__(self, role: Role, data_dir: str | Path):
        self.role = role
        self.role_id = role.id
        self.root = (Path(data_dir) / role.id).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)

    def path(self, *parts: str) -> Path:
        p = self.root.joinpath(*parts).resolve()
        if p != self.root and self.root not in p.parents:
            raise IsolationError(f"role '{self.role_id}' may not access {p}")
        return p

    def read_json(self, name: str, default):
        p = self.path(name)
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default

    def write_json(self, name: str, value) -> None:
        p = self.path(name)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(encoding="utf-8", data=json.dumps(value, indent=2, sort_keys=True))
        tmp.replace(p)


class MemoryStore:
    """Role-namespaced memory. Same contract as mem0 with user_id = memory_namespace."""

    def __init__(self, ctx: RoleContext):
        self._ctx = ctx

    def _check(self, namespace: str) -> None:
        if namespace != self._ctx.role.memory_namespace:
            raise IsolationError(f"role '{self._ctx.role_id}' may not access memory namespace '{namespace}'")

    def add(self, namespace: str, text: str) -> None:
        self._check(namespace)
        items = self._ctx.read_json("memory.json", [])
        items.append(text)
        self._ctx.write_json("memory.json", items)

    def search(self, namespace: str, query: str = "") -> list[str]:
        self._check(namespace)
        return [m for m in self._ctx.read_json("memory.json", []) if query.lower() in m.lower()]


def quarantine_dir(data_dir: str | Path) -> Path:
    """Items that arrived on an account bound to no role. Owned by no role agent."""
    p = Path(data_dir) / UNASSIGNED
    p.mkdir(parents=True, exist_ok=True)
    os.chmod(p, 0o700)
    return p
