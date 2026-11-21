"""Connectors: one per account, each bound to exactly one role.

Each connector talks to a pinned MCP server over stdio. Two launch modes:
  read  - read + draft tools and scopes only. Used whenever inbound content is fetched.
  send  - started only to carry out one approved action, then closed.

Output parsing follows the formats in workspace-mcp 2.6.0, @softeria/ms-365-mcp-server 0.190.2
and slack-mcp-server 1.3.0 as read from the packages. None has been run against a live account yet.
"""
from __future__ import annotations

import csv
import io
import json
import re
import urllib.request
from typing import Callable

from .mcp_client import McpClient
from .roles import Role
from .router import Item
from .secrets import get_secret

WORKSPACE_MCP = "workspace-mcp==2.6.0"
MS365_MCP = "@softeria/ms-365-mcp-server@0.190.2"
SLACK_MCP = "slack-mcp-server@1.3.0"
_ISO = r"\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d)?(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d)?"
_ADDR = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")

Launcher = Callable[[str], McpClient]


def _addr(text: str) -> str:
    m = _ADDR.search(text or "")
    return m.group(0).lower() if m else (text or "").strip().lower()


def _iso(s: str) -> str:
    s = s.replace("Z", "+00:00")
    return s if re.search(r"[+-]\d\d:?\d\d$", s) else s + "+00:00"


class GoogleConnector:
    channel = "email"

    def __init__(self, role: Role, address: str, launcher: Launcher | None = None):
        self.role_id, self.address = role.id, address.lower()
        self._launch = launcher or self._default_launcher

    def _default_launcher(self, mode: str) -> McpClient:
        gmail = "gmail:send" if mode == "send" else "gmail:drafts"
        env = {
            "USER_GOOGLE_EMAIL": self.address,
            "GOOGLE_OAUTH_CLIENT_ID": get_secret("google-oauth-client-id"),
            "GOOGLE_OAUTH_CLIENT_SECRET": get_secret("google-oauth-client-secret"),
            "WORKSPACE_MCP_CREDENTIALS_DIR": f"{_home()}/.chief-of-staff/credentials/{self.role_id}",
        }
        return McpClient(["uvx", WORKSPACE_MCP, "--single-user", "--permissions", gmail, "calendar:readonly"], env)

    def fetch_inbound(self, limit: int = 25) -> list[Item]:
        with self._launch("read") as mcp:
            listing = mcp.call("search_gmail_messages", {"query": "in:inbox newer_than:2d -from:me",
                                                         "user_google_email": self.address, "page_size": limit})
            items = []
            for mid in dict.fromkeys(re.findall(r"Message ID:\s*(\S+)", listing)):
                text = mcp.call("get_gmail_message_content", {"message_id": mid, "user_google_email": self.address})
                head, _, body = text.partition("--- BODY ---")
                field = lambda name: (re.search(rf"^{name}:\s*(.*)$", head, re.MULTILINE) or [None, ""])[1].strip()
                items.append(Item(id=f"gmail:{mid}", channel="email", account=self.address, sender=_addr(field("From")),
                                  subject=field("Subject"), body=body.strip(), received_at=field("Date")))
            return items

    def busy(self, day: str) -> list[dict]:
        with self._launch("read") as mcp:
            text = mcp.call("query_freebusy", {"user_google_email": self.address,
                                               "time_min": f"{day}T00:00:00Z", "time_max": f"{day}T23:59:59Z"})
        blocks = []
        for line in text.splitlines():
            stamps = re.findall(_ISO, line)
            if len(stamps) == 2 and not line.strip().lower().startswith("time range"):
                blocks.append({"start": _iso(stamps[0]), "end": _iso(stamps[1]), "title": "Busy"})
        return blocks

    def _message(self, payload: dict) -> dict:
        return {"user_google_email": self.address, "to": ", ".join(payload["to"]),
                "subject": payload["subject"], "body": payload["body"]}

    def create_draft(self, payload: dict) -> str:
        with self._launch("read") as mcp:
            return mcp.call("draft_gmail_message", self._message(payload))

    def send(self, payload: dict) -> str:
        with self._launch("send") as mcp:
            return mcp.call("send_gmail_message", self._message(payload))


class MicrosoftConnector:
    channel = "email"

    def __init__(self, role: Role, address: str, launcher: Launcher | None = None):
        self.role_id, self.address = role.id, address.lower()
        self._launch = launcher or self._default_launcher

    def _default_launcher(self, mode: str) -> McpClient:
        env = {"MS365_MCP_TOKEN_CACHE_PATH": f"{_home()}/.chief-of-staff/credentials/{self.role_id}/ms365-tokens.json",
               "MS365_MCP_SELECTED_ACCOUNT_PATH": f"{_home()}/.chief-of-staff/credentials/{self.role_id}/ms365-account.json"}
        return McpClient(["npx", "-y", MS365_MCP], env)

    def _call(self, mcp: McpClient, tool: str, args: dict) -> dict:
        # `account` pins the call to this role's mailbox when several accounts are signed in.
        text = mcp.call(tool, {**args, "account": self.address})
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {}

    def fetch_inbound(self, limit: int = 25) -> list[Item]:
        with self._launch("read") as mcp:
            data = self._call(mcp, "list-mail-messages", {
                "top": limit, "orderby": "receivedDateTime desc",
                "select": "id,subject,from,receivedDateTime,bodyPreview"})
            items = []
            for m in data.get("value", []):
                full = self._call(mcp, "get-mail-message", {"messageId": m["id"]})
                body = (full.get("body") or {}).get("content") or m.get("bodyPreview", "")
                sender = ((m.get("from") or {}).get("emailAddress") or {}).get("address", "")
                items.append(Item(id=f"ms365:{m['id']}", channel="email", account=self.address, sender=sender.lower(),
                                  subject=m.get("subject", ""), body=re.sub(r"<[^>]+>", " ", body).strip(),
                                  received_at=m.get("receivedDateTime", "")))
            return items

    def busy(self, day: str) -> list[dict]:
        with self._launch("read") as mcp:
            data = self._call(mcp, "get-calendar-view", {"startDateTime": f"{day}T00:00:00Z",
                                                          "endDateTime": f"{day}T23:59:59Z",
                                                          "select": "start,end,showAs"})
        return [{"start": _iso(e["start"]["dateTime"][:19]), "end": _iso(e["end"]["dateTime"][:19]), "title": "Busy"}
                for e in data.get("value", []) if e.get("showAs", "busy") != "free"]

    def _message(self, payload: dict) -> dict:
        return {"subject": payload["subject"], "body": {"contentType": "Text", "content": payload["body"]},
                "toRecipients": [{"emailAddress": {"address": a}} for a in payload["to"]]}

    def create_draft(self, payload: dict) -> str:
        with self._launch("read") as mcp:
            return self._call(mcp, "create-draft-email", {"body": self._message(payload)}).get("id", "draft created")

    def send(self, payload: dict) -> str:
        with self._launch("send") as mcp:
            mcp.call("send-mail", {"body": {"message": self._message(payload), "saveToSentItems": True},
                                   "account": self.address})
        return "sent"


class SlackConnector:
    channel = "chat"

    def __init__(self, role: Role, workspace: str, channels: list[str], launcher: Launcher | None = None):
        self.role_id, self.workspace, self.channels = role.id, workspace, channels
        self.account = f"slack:{workspace}".lower()
        self._launch = launcher or self._default_launcher

    def _default_launcher(self, mode: str) -> McpClient:
        env = {"SLACK_MCP_XOXP_TOKEN": get_secret(f"slack-token-{self.role_id}")}
        if mode == "send":
            env["SLACK_MCP_ADD_MESSAGE_TOOL"] = ",".join(self.channels)  # posting only to this role's channels
        return McpClient(["npx", "-y", SLACK_MCP, "--transport", "stdio"], env)

    def fetch_inbound(self, limit: int = 25) -> list[Item]:
        items = []
        with self._launch("read") as mcp:
            for ch in self.channels:
                text = mcp.call("conversations_history", {"channel_id": ch, "limit": "1d"})
                for row in csv.DictReader(io.StringIO(text)):
                    low = {k.lower(): v for k, v in row.items() if k}
                    mid = low.get("msgid") or low.get("ts") or low.get("time", "")
                    items.append(Item(id=f"slack:{ch}:{mid}", channel="chat", account=self.account,
                                      sender=low.get("username") or low.get("userid", ""), subject=f"#{ch}",
                                      body=low.get("text", ""), received_at=low.get("time", "")))
        return items[:limit]

    def busy(self, day: str) -> list[dict]:
        return []

    def send(self, payload: dict) -> str:
        if payload["channel"] not in self.channels:
            raise PermissionError(f"channel {payload['channel']} is not bound to role {self.role_id}")
        with self._launch("send") as mcp:
            return mcp.call("conversations_add_message", {"channel_id": payload["channel"], "payload": payload["text"],
                                                          "content_type": "text/plain"})


class ClickUpTasks:
    """Creates tasks in the role's own ClickUp list through the official REST API."""

    def __init__(self, role: Role, opener=urllib.request.urlopen):
        self.role_id = role.id
        self.list_id = role.raw.get("tasks", {}).get("list_id", "")
        self._open = opener

    def create(self, payload: dict) -> str:
        if not self.list_id:
            raise ValueError(f"role {self.role_id} has no tasks.list_id")
        req = urllib.request.Request(
            f"https://api.clickup.com/api/v2/list/{self.list_id}/task", method="POST",
            data=json.dumps({"name": payload["title"], "description": payload.get("description", "")}).encode(),
            headers={"Authorization": get_secret(f"clickup-token-{self.role_id}"), "Content-Type": "application/json"})
        with self._open(req, timeout=30) as resp:
            return f"clickup:{json.loads(resp.read()).get('id', '')}"


def _home() -> str:
    import os
    return os.path.expanduser("~")


def build_connectors(role: Role) -> list:
    """Every connector for a role comes from that role's profile and nowhere else."""
    out = []
    for acct in role.raw["accounts"].get("email", []):
        cls = GoogleConnector if acct["provider"] == "google" else MicrosoftConnector
        out.append(cls(role, acct["address"]))
    for chat in role.raw["accounts"].get("chat", []):
        if chat["provider"] == "slack" and chat.get("channels"):
            out.append(SlackConnector(role, chat["workspace"], chat["channels"]))
    return out
