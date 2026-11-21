"""Minimal MCP stdio client (JSON-RPC 2.0, newline-delimited). Standard library only."""
from __future__ import annotations

import json
import os
import select
import subprocess

PROTOCOL_VERSION = "2025-06-18"
SAFE_ENV = ("PATH", "HOME", "USER", "LANG", "LC_ALL", "TMPDIR")


class McpError(Exception):
    pass


class McpClient:
    """One connector process. The child gets only a short safe environment plus what it is given."""

    def __init__(self, command: list[str], env: dict[str, str] | None = None, timeout: float = 120.0):
        child_env = {k: os.environ[k] for k in SAFE_ENV if k in os.environ}
        child_env.update(env or {})
        self._timeout = timeout
        self._id = 0
        self._proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, env=child_env, text=True, bufsize=1)
        self._request("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                                     "clientInfo": {"name": "chief-of-staff", "version": "0.2.0"}})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        if self._proc.poll() is None:
            self._proc.stdin.close()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()

    def _send(self, msg: dict) -> None:
        self._proc.stdin.write(json.dumps(msg) + "\n")
        self._proc.stdin.flush()

    def _request(self, method: str, params: dict) -> dict:
        self._id += 1
        self._send({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params})
        while True:
            ready, _, _ = select.select([self._proc.stdout], [], [], self._timeout)
            if not ready:
                raise McpError(f"timeout waiting for {method}")
            line = self._proc.stdout.readline()
            if not line:
                raise McpError(f"connector exited during {method}")
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue  # stray log line on stdout
            if msg.get("id") != self._id:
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
