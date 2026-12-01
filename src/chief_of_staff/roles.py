"""Role registry: loads roles/*.yaml, validates against the JSON Schema, refuses to start on any failure."""
from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

PERMISSION_KEYS = ("email.send", "email.organize", "calendar.accept", "calendar.create_hold", "chat.post",
                   "tasks.create", "app.write")


class RoleConfigError(Exception):
    """Raised when any role profile is invalid. The system must not start."""


@dataclass(frozen=True)
class Role:
    id: str
    display_name: str
    raw: dict
    signature: str

    @property
    def email_addresses(self) -> list[str]:
        return [a["address"].lower() for a in self.raw["accounts"].get("email", [])]

    @property
    def account_ids(self) -> set[str]:
        acc = self.raw["accounts"]
        ids = {a["address"].lower() for a in acc.get("email", [])}
        ids |= {a["id"].lower() for a in acc.get("calendar", [])}
        ids |= {f'{a["provider"]}:{a["workspace"]}'.lower() for a in acc.get("chat", [])}
        return ids

    @property
    def domains(self) -> list[str]:
        return [d.lower() for d in self.raw["match"].get("domains", [])]

    @property
    def contacts(self) -> list[str]:
        return [c.lower() for c in self.raw["match"].get("contacts", [])]

    @property
    def keywords(self) -> list[str]:
        return list(self.raw["match"].get("keywords", []))

    @property
    def memory_namespace(self) -> str:
        return self.raw["memory_namespace"]

    @property
    def confidentiality(self) -> str:
        return self.raw["confidentiality"]

    @property
    def share_out(self) -> dict:
        s = self.raw["share_out"]
        return {
            "calendar": s.get("calendar", "none"),
            "tasks": s.get("tasks", "none"),
            "in_combined_brief": s.get("in_combined_brief", True),
        }

    def permission(self, action: str) -> str:
        """Every permission defaults to `approve`; unknown actions are denied."""
        if action not in PERMISSION_KEYS:
            return "deny"
        return self.raw["permissions"].get(action, "approve")

    @property
    def leak_markers(self) -> list[str]:
        """Strings that identify this role and must not appear in another role's outgoing text."""
        own_domains = {a.split("@", 1)[1] for a in self.email_addresses}
        return sorted(set(self.domains) | own_domains | set(self.contacts) | set(self.keywords)
                      | set(self.raw.get("leak_markers", [])), key=str.lower)


class RoleRegistry:
    def __init__(self, roles: list[Role]):
        self._roles = {r.id: r for r in roles}

    def __iter__(self):
        return iter(self._roles.values())

    def __len__(self):
        return len(self._roles)

    def get(self, role_id: str) -> Role:
        try:
            return self._roles[role_id]
        except KeyError:
            raise RoleConfigError(f"unknown role: {role_id}") from None

    def ids(self) -> list[str]:
        return list(self._roles)


def _schema() -> dict:
    return json.loads(resources.files("chief_of_staff").joinpath("role.schema.json").read_text(encoding="utf-8"))


def load_roles(roles_dir: str | Path, repo_root: str | Path | None = None) -> RoleRegistry:
    roles_dir = Path(roles_dir)
    repo_root = Path(repo_root) if repo_root else roles_dir.parent
    files = sorted(roles_dir.glob("*.yaml"))
    if not files:
        raise RoleConfigError(f"no role profiles found in {roles_dir}")
    validator = Draft202012Validator(_schema())
    errors: list[str] = []
    roles: list[Role] = []
    for f in files:
        try:
            raw = yaml.safe_load(f.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            errors.append(f"{f.name}: invalid YAML: {e}")
            continue
        errs = sorted(validator.iter_errors(raw), key=lambda e: list(e.path))
        if errs:
            errors += [f"{f.name}: {'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in errs]
            continue
        if raw["id"] != f.stem:
            errors.append(f"{f.name}: id '{raw['id']}' must match the file name")
        signature = ""
        sig = raw["persona"].get("signature_file")
        if sig:
            sig_path = repo_root / sig
            if not sig_path.is_file():
                errors.append(f"{f.name}: signature file not found: {sig}")
            else:
                signature = sig_path.read_text(encoding="utf-8").strip()
        roles.append(Role(raw["id"], raw["display_name"], raw, signature))

    # Cross-profile invariants: nothing that binds data to a role may be shared between roles.
    for label, getter in (("account", lambda r: r.account_ids), ("memory_namespace", lambda r: {r.memory_namespace}),
                          ("match.domain", lambda r: set(r.domains)), ("match.contact", lambda r: set(r.contacts))):
        seen: dict[str, str] = {}
        for r in roles:
            for value in getter(r):
                if value in seen and seen[value] != r.id:
                    errors.append(f"{label} '{value}' is claimed by both '{seen[value]}' and '{r.id}'")
                seen[value] = r.id
    if errors:
        raise RoleConfigError("refusing to start; invalid role profiles:\n  " + "\n  ".join(errors))
    return RoleRegistry(roles)
