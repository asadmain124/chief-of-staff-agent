"""State of the local app: roles, settings, pipeline and background sync for one person on one computer."""
from __future__ import annotations

import getpass
import shutil
import threading
from datetime import date
from pathlib import Path

from .approvals import LocalOutboxExecutor
from .llm import DraftError, make_drafter
from .pipeline import Pipeline, TemplateDrafter
from .roles import RoleConfigError, load_roles
from .settings import DEFAULTS, load_settings, save_settings

TOOLS_NEEDED = {"uvx": "Google accounts (install uv from https://docs.astral.sh/uv/)",
                "npx": "Microsoft 365 and Slack (install Node.js from https://nodejs.org)"}


class AppState:
    def __init__(self, roles_dir: str | Path, data_dir: str | Path, settings_path: str | Path, executor=None):
        self.roles_dir, self.data_dir, self.settings_path = Path(roles_dir), Path(data_dir), Path(settings_path)
        self.approver = getpass.getuser()
        self._fixed_executor = executor
        self.lock = threading.Lock()          # one sync or setup change at a time
        self.last_sync: dict = {}
        self.app_tools: dict = {}             # (role, app) -> tool names found by "Find its tools"
        self.jobs: dict = {}                  # role -> output of a running sign-in
        self.oauth: dict = {}                 # state -> sign-in waiting for its browser callback
        self.base_url = "http://127.0.0.1:8765"
        self.problem = ""
        self.pipe: Pipeline | None = None
        self.settings = dict(DEFAULTS)
        self.reload()

    @classmethod
    def for_pipeline(cls, pipe: Pipeline, approver: str, executor=None) -> "AppState":
        """Wrap an existing pipeline (used by tests and by `cos web`)."""
        self = cls.__new__(cls)
        self.roles_dir = self.settings_path = None
        self.data_dir, self.approver, self._fixed_executor = pipe.data_dir, approver, executor
        self.lock, self.last_sync, self.problem, self.pipe, self.settings = threading.Lock(), {}, "", pipe, dict(DEFAULTS)
        self.app_tools, self.jobs, self.oauth, self.base_url = {}, {}, {}, "http://127.0.0.1:8765"
        return self

    @property
    def repo_root(self) -> Path:
        return self.roles_dir.parent

    def reload(self) -> None:
        """Re-read settings and role profiles. A broken profile stops everything except the Setup page."""
        # Build everything first and swap it in at the end: requests served meanwhile keep using the
        # previous pipeline instead of finding none.
        try:
            settings = load_settings(self.settings_path)
        except RoleConfigError as e:
            self.problem, self.pipe = str(e), None
            return
        try:
            registry = load_roles(self.roles_dir)
        except RoleConfigError as e:
            self.settings, self.problem, self.pipe = settings, str(e), None
            return
        problem = ""
        try:
            drafter = make_drafter(settings, TemplateDrafter())
        except DraftError as e:
            problem, drafter = f"AI model is not ready: {e}. Using template replies for now.", TemplateDrafter()
        self.settings = settings
        self.pipe, self.problem = Pipeline(registry, self.data_dir, drafter), problem

    def update_settings(self, changes: dict) -> None:
        merged = {**self.settings, **changes}
        save_settings(self.settings_path, merged)
        self.reload()

    def executor(self):
        if self._fixed_executor is not None:
            return self._fixed_executor
        if self.settings["delivery"] == "local":
            return LocalOutboxExecutor()
        from .sync import ConnectorExecutor
        return ConnectorExecutor(self.settings["delivery"])

    def requirements(self) -> list[dict]:
        return [{"tool": t, "found": shutil.which(t) is not None, "needed_for": why} for t, why in TOOLS_NEEDED.items()]

    def sync_now(self) -> dict:
        from .sync import sync_role
        if self.pipe is None:
            return {}
        with self.lock:
            day = date.today().isoformat()
            self.last_sync = {rid: sync_role(self.pipe, rid, day) for rid in self.pipe.registry.ids()}
        return self.last_sync
