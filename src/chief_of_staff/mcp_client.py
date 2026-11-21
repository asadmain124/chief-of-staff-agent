"""Minimal MCP stdio client (JSON-RPC 2.0, newline-delimited). Standard library only.
Works on macOS, Windows and Linux."""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading

PROTOCOL_VERSION = "2025-06-18"
# Only these variables pass from our process to a connector. Secrets are added explicitly per launch.
SAFE_ENV = ("PATH", "HOME", "USER", "LANG", "LC_ALL", "TMPDIR",
            # Windows needs these to start programs and find user folders.
            "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "USERPROFILE", "USERNAME", "APPDATA", "LOCALAPPDATA",
            "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "TEMP", "TMP", "HOMEDRIVE", "HOMEPATH")


class McpError(Exception):
    pass


def resolve_command(command: list[str]) -> list[str]:
    """Find the real executable. On Windows `npx` and `uvx` are .cmd/.exe files that need a full path."""
    found = shutil.which(command[0])
    if found is None:
        raise McpError(f"'{command[0]}' is not installed or not on PATH")
    return [found, *command[1:]]


class McpClient:
    """One connector process. The child gets only a short safe environment plus what it is given."""

    def __init__(self, command: list[str], env: dict[str, str] | None = None, timeout: float = 120.0):
        child_env = {k: v for k, v in os.environ.items() if k.upper() in SAFE_ENV}
        child_env.update(env or {})
        self._timeout = timeout
        self._id = 0
        self._proc = subprocess.Popen(resolve_command(command), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, env=child_env, text=True, encoding="utf-8",
                                      errors="replace", bufsize=1)
        # A reader thread instead of select(): select() does not work on pipes on Windows.
        self._lines: queue.Queue[str | None] = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()
        try:
            self._request("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                                         "clientInfo": {"name": "chief-of-staff", "version": "0.3.0"}})
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except Exception:
            self.close()
            raise

    def _pump(self) -> None:
        for line in self._proc.stdout:
            self._lines.put(line)
        self._lines.put(None)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        if self._proc.poll() is None:
            try:
                self._proc.stdin.close()
                self._proc.wait(timeout=5)
            except (subprocess.TimeoutExpired, OSError):
                self._proc.kill()

    def _send(self, msg: dict) -> None:
        try:
            self._proc.stdin.write(json.dumps(msg) + "\n")
            self._proc.stdin.flush()
        except OSError as e:
            raise McpError("connector is not running") from e

    def _request(self, method: str, params: dict) -> dict:
        self._id += 1
        self._send({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params})
        while True:
            try:
                line = self._lines.get(timeout=self._timeout)
            except queue.Empty:
                raise McpError(f"timeout waiting for {method}") from None
            if line is None:
                raise McpError(f"connector exited during {method}")
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue  # stray log line on stdout
            if not isinstance(msg, dict) or msg.get("id") != self._id:
                continue  # notification or unrelated message
            if "error" in msg:
                raise McpError(f"{method}: {msg['error'].get('message', 'error')}")
            return msg.get("result", {})

    def list_tools(self) -> list[str]:
        return [t["name"] for t in self._request("tools/list", {}).get("tools", [])]

    def call(self, name: str, arguments: dict) -> str:
        result = self._request("tools/call", {"name": name, "arguments": arguments})
        text = "\n".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
        if result.get("isError"):
            raise McpError(f"{name} failed: {text[:200]}")
        return text
