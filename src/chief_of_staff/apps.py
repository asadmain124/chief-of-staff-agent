"""Other apps (Notion, Linear, Jira, GitHub, CRM ...) bound to a role through any MCP server.

A role profile lists each app with its launch command and two tool lists:
  read_tools   the agent may call these; results come back marked as untrusted data
  write_tools  calling one creates an `app.write` proposal that waits for approval
A tool in neither list cannot be called at all.
"""
from __future__ import annotations

import json

from .mcp_client import McpClient
from .roles import Role
from .safety import injection_flags
from .secrets import get_secret


class AppError(Exception):
    pass


class RoleApps:
    def __init__(self, role: Role, launcher=None):
        self.role_id = role.id
        self._apps = {a["name"]: a for a in role.raw.get("apps", [])}
        self._launch = launcher or self._default_launcher

    def _default_launcher(self, app: dict):
        if app.get("url"):   # hosted server: signed in through the browser, token from the keychain
            from .remote_mcp import RemoteMcpClient, TokenStore
            return RemoteMcpClient(app["url"], TokenStore(self.role_id, app["name"]))
        env = dict(app.get("env", {}))
        env.update({var: get_secret(name) for var, name in app.get("secrets", {}).items()})
        return McpClient(app["command"], env)

    def describe(self) -> list[dict]:
        return [{"app": a["name"], "read_tools": a["read_tools"], "write_tools": a.get("write_tools", [])}
                for a in self._apps.values()]

    def kind(self, app: str, tool: str) -> str:
        a = self._apps.get(app)
        if a is None:
            raise AppError(f"role '{self.role_id}' has no app '{app}'")
        if tool in a["read_tools"]:
            return "read"
        if tool in a.get("write_tools", []):
            return "write"
        raise AppError(f"tool '{tool}' of app '{app}' is not allowed for role '{self.role_id}'")

    def read(self, app: str, tool: str, arguments: dict) -> tuple[str, list[str]]:
        if self.kind(app, tool) != "read":
            raise AppError(f"'{tool}' changes data; it needs approval")
        with self._launch(self._apps[app]) as mcp:
            text = mcp.call(tool, arguments)
        return text, injection_flags(text)

    def write(self, payload: dict) -> str:
        """Called by the executor only, for an approved app.write proposal."""
        if self.kind(payload["app"], payload["tool"]) != "write":
            raise AppError("not a write tool")
        with self._launch(self._apps[payload["app"]]) as mcp:
            return mcp.call(payload["tool"], payload["arguments"]) or "done"


def describe_write(app: str, tool: str, arguments: dict) -> str:
    return f"{app}: {tool} " + json.dumps(arguments, sort_keys=True)[:200]
