"""Connectors: one per account, each bound to exactly one role.

Each connector talks to a pinned MCP server over stdio. A process is started in one mode and
only has the scopes and tools of that mode:
  read      read + draft. Used whenever inbound content is fetched.
  organize  label / archive / mark read. Started for one approved filing.
  calendar  RSVP and holds. Started for one approved calendar action.
  send      send mail / post chat. Started for one approved message.

Output parsing follows the formats in workspace-mcp 2.6.0, @softeria/ms-365-mcp-server 0.190.2
and slack-mcp-server 1.3.0 as read from the packages. None has been run against a live account yet.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import urllib.request
from datetime import date, timedelta
from typing import Callable

from .mcp_client import McpClient
from .roles import Role
from .router import Item
from .secrets import get_secret
from .triage import invite_title, is_invite, strip_quotes

WORKSPACE_MCP = "workspace-mcp==2.6.0"
MS365_MCP = "@softeria/ms-365-mcp-server@0.190.2"
SLACK_MCP = "slack-mcp-server@1.3.0"
_ISO = r"\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d)?(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d)?"
_ADDR = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_EVENT_LINE = re.compile(rf'^- "(?P<title>.*)" \(Starts: (?P<start>{_ISO}), Ends: (?P<end>{_ISO})\).*?ID: (?P<id>\S+)', re.MULTILINE)

Launcher = Callable[[str], McpClient]


def _addr(text: str) -> str:
    m = _ADDR.search(text or "")
    return m.group(0).lower() if m else (text or "").strip().lower()


def _addrs(text: str) -> list[str]:
    return [a.lower() for a in _ADDR.findall(text or "")]


def _iso(s: str) -> str:
    s = s.replace("Z", "+00:00")
    return s if re.search(r"[+-]\d\d:?\d\d$", s) else s + "+00:00"


def _creds(role_id: str) -> str:
    return f"{os.path.expanduser('~')}/.chief-of-staff/credentials/{role_id}"


class GoogleConnector:
    """Gmail and Google Calendar for one address."""
    channel = "email"
    PERMISSIONS = {"read": ["gmail:drafts", "calendar:readonly"], "organize": ["gmail:organize", "calendar:readonly"],
                   "calendar": ["gmail:readonly", "calendar:full"], "send": ["gmail:send", "calendar:readonly"]}

    def __init__(self, role: Role, address: str, launcher: Launcher | None = None):
        self.role_id, self.address = role.id, address.lower()
        self._launch = launcher or self._default_launcher

    def _default_launcher(self, mode: str) -> McpClient:
        from .oauth_clients import google_client
        from .secrets import SecretNotFound
        client = google_client()
        if client is None:
            raise SecretNotFound("secret 'google-oauth-client-id' not found")
        env = {"USER_GOOGLE_EMAIL": self.address,
               "GOOGLE_OAUTH_CLIENT_ID": client.client_id,
               "GOOGLE_OAUTH_CLIENT_SECRET": client.client_secret,
               "WORKSPACE_MCP_CREDENTIALS_DIR": _creds(self.role_id)}
        return McpClient(["uvx", WORKSPACE_MCP, "--single-user", "--permissions", *self.PERMISSIONS[mode]], env)

    def _args(self, **kw) -> dict:
        return {"user_google_email": self.address, **kw}

    # -- reading -------------------------------------------------------------------
    def _parse_message(self, mid: str, thread_id: str, text: str) -> Item:
        head, _, body = text.partition("--- BODY ---")

        def field(name: str) -> str:
            m = re.search(rf"^{name}:\s*(.*)$", head, re.MULTILINE)
            return m.group(1).strip() if m else ""

        to, cc = _addrs(field("To")), _addrs(field("Cc"))
        body, _, attached = body.partition("\n--- ATTACHMENTS ---")
        return Item(
            id=f"gmail:{mid}", channel="email", account=self.address, sender=_addr(field("From")),
            subject=field("Subject"), body=strip_quotes(body), received_at=field("Date"), recipients=to, cc=cc,
            thread_id=thread_id, message_id=field("Message-ID"),
            headers={k: v for k, v in (("list_unsubscribe", field("List-Unsubscribe")), ("list_id", field("List-Id")),
                                       ("precedence", field("Precedence"))) if v},
            attachments=re.findall(r"^\s*\d+\.\s*(.+?)\s*\(", attached, re.MULTILINE),
            direct=self.address in to or not to)

    def fetch_inbound(self, limit: int = 25) -> list[Item]:
        with self._launch("read") as mcp:
            listing = mcp.call("search_gmail_messages", self._args(query="in:inbox newer_than:2d -from:me", page_size=limit))
            threads = dict(re.findall(r"Message ID:\s*(\S+)[\s\S]*?Thread ID:\s*(\S+)", listing))
            items = []
            for mid in dict.fromkeys(re.findall(r"Message ID:\s*(\S+)", listing)):
                item = self._parse_message(mid, threads.get(mid, ""), mcp.call("get_gmail_message_content", self._args(message_id=mid)))
                if is_invite(item):
                    item.event = self._find_event(mcp, invite_title(item.subject))
                items.append(item)
            return items

    def _events(self, mcp: McpClient, time_min: str, time_max: str, query: str = "") -> list[dict]:
        args = self._args(time_min=time_min, time_max=time_max, max_results=50)
        if query:
            args["query"] = query
        return [{"event_id": m["id"], "title": m["title"], "start": _iso(m["start"]), "end": _iso(m["end"])}
                for m in _EVENT_LINE.finditer(mcp.call("get_events", args))]

    def _find_event(self, mcp: McpClient, title: str) -> dict:
        today = date.today()
        found = self._events(mcp, f"{today}T00:00:00Z", f"{today + timedelta(days=60)}T00:00:00Z", title) if title else []
        return found[0] if found else {}

    def events(self, day: str, days: int = 1) -> list[dict]:
        """Titled events for the role's own brief. Never leaves the role."""
        end = (date.fromisoformat(day) + timedelta(days=days)).isoformat()
        with self._launch("read") as mcp:
            return self._events(mcp, f"{day}T00:00:00Z", f"{end}T00:00:00Z")

    def busy(self, day: str) -> list[dict]:
        with self._launch("read") as mcp:
            text = mcp.call("query_freebusy", self._args(time_min=f"{day}T00:00:00Z", time_max=f"{day}T23:59:59Z"))
        blocks = []
        for line in text.splitlines():
            stamps = re.findall(_ISO, line)
            if len(stamps) == 2 and not line.strip().lower().startswith("time range"):
                blocks.append({"start": _iso(stamps[0]), "end": _iso(stamps[1]), "title": "Busy"})
        return blocks

    # -- actions (each needs an approval record before the gate calls it) ----------------
    def _message(self, payload: dict) -> dict:
        msg = self._args(to=", ".join(payload["to"]), subject=payload["subject"], body=payload["body"])
        if payload.get("thread_id"):
            msg["thread_id"] = payload["thread_id"]
        if payload.get("in_reply_to"):
            msg["in_reply_to"] = payload["in_reply_to"]
        return msg

    def create_draft(self, payload: dict) -> str:
        with self._launch("read") as mcp:
            return mcp.call("draft_gmail_message", self._message(payload))

    def send(self, payload: dict) -> str:
        with self._launch("send") as mcp:
            return mcp.call("send_gmail_message", self._message(payload))

    def organize(self, payload: dict) -> str:
        with self._launch("organize") as mcp:
            known = dict(re.findall(r"•\s*(.+?)\s*\(ID:\s*([^)]+)\)", mcp.call("list_gmail_labels", self._args())))
            groups: dict[tuple[str, bool], list[str]] = {}
            for ch in payload["changes"]:
                groups.setdefault((ch["label"], ch["archive"]), []).append(ch["id"].split(":", 1)[1])
            for (label, archive), ids in groups.items():
                if label not in known:
                    created = mcp.call("manage_gmail_label", self._args(action="create", name=label))
                    known[label] = re.search(r"ID:\s*(\S+)", created).group(1)
                mcp.call("batch_modify_gmail_message_labels", self._args(
                    message_ids=ids, add_label_ids=[known[label]], remove_label_ids=["INBOX"] if archive else []))
        return f"filed {len(payload['changes'])}"

    def rsvp(self, payload: dict) -> str:
        with self._launch("calendar") as mcp:
            return mcp.call("manage_event", self._args(action="rsvp", event_id=payload["event_id"], response=payload["response"]))

    def create_hold(self, payload: dict) -> str:
        with self._launch("calendar") as mcp:
            return mcp.call("manage_event", self._args(action="create", summary=payload["title"],
                                                       start_time=payload["start"], end_time=payload["end"]))


class MicrosoftConnector:
    """Outlook mail and calendar for one Microsoft 365 account."""
    channel = "email"
    RESPONSES = {"accepted": "accept-calendar-event", "declined": "decline-calendar-event",
                 "tentative": "tentatively-accept-calendar-event"}

    def __init__(self, role: Role, address: str, launcher: Launcher | None = None):
        self.role_id, self.address = role.id, address.lower()
        self._launch = launcher or self._default_launcher

    def _default_launcher(self, mode: str) -> McpClient:
        env = {"MS365_MCP_TOKEN_CACHE_PATH": f"{_creds(self.role_id)}/ms365-tokens.json",
               "MS365_MCP_SELECTED_ACCOUNT_PATH": f"{_creds(self.role_id)}/ms365-account.json"}
        # This server cannot narrow its tools per launch; the limit is which tool this class calls in each mode.
        return McpClient(["npx", "-y", MS365_MCP], env)

    def _call(self, mcp: McpClient, tool: str, args: dict) -> dict:
        # `account` pins the call to this role's mailbox when several accounts are signed in.
        text = mcp.call(tool, {**args, "account": self.address})
        try:
            data = json.loads(text)
            return data if isinstance(data, dict) else {"value": data}
        except json.JSONDecodeError:
            return {}

    @staticmethod
    def _to(recipients: list) -> list[str]:
        return [((r.get("emailAddress") or {}).get("address") or "").lower() for r in recipients or []]

    def fetch_inbound(self, limit: int = 25) -> list[Item]:
        with self._launch("read") as mcp:
            data = self._call(mcp, "list-mail-messages", {
                "top": limit, "orderby": "receivedDateTime desc",
                "select": "id,subject,from,toRecipients,ccRecipients,receivedDateTime,bodyPreview,conversationId,"
                          "internetMessageId,hasAttachments,meetingMessageType"})
            items = []
            for m in data.get("value", []):
                full = self._call(mcp, "get-mail-message", {"messageId": m["id"]})
                body = (full.get("body") or {}).get("content") or m.get("bodyPreview", "")
                to = self._to(m.get("toRecipients"))
                item = Item(id=f"ms365:{m['id']}", channel="email", account=self.address,
                            sender=self._to([m.get("from") or {}])[0] if m.get("from") else "",
                            subject=m.get("subject", ""), body=strip_quotes(re.sub(r"<[^>]+>", " ", body)),
                            received_at=m.get("receivedDateTime", ""), recipients=to, cc=self._to(m.get("ccRecipients")),
                            thread_id=m.get("conversationId", ""), message_id=m.get("internetMessageId", ""),
                            direct=self.address in to or not to)
                if m.get("meetingMessageType") in ("meetingRequest", "meetingForwardNotification"):
                    found = self._events(mcp, date.today().isoformat(), 60, m.get("subject", ""))
                    item.event = found[0] if found else {"title": m.get("subject", "")}
                items.append(item)
            return items

    def _events(self, mcp: McpClient, day: str, days: int = 1, subject: str = "") -> list[dict]:
        end = (date.fromisoformat(day) + timedelta(days=days)).isoformat()
        args = {"startDateTime": f"{day}T00:00:00Z", "endDateTime": f"{end}T00:00:00Z",
                "select": "id,subject,start,end,showAs"}
        if subject:
            args["filter"] = "contains(subject,'{}')".format(subject.replace("'", "''"))
        data = self._call(mcp, "get-calendar-view", args)
        return [{"event_id": e.get("id", ""), "title": e.get("subject", "Busy"), "start": _iso(e["start"]["dateTime"][:19]),
                 "end": _iso(e["end"]["dateTime"][:19])} for e in data.get("value", []) if e.get("showAs", "busy") != "free"]

    def events(self, day: str, days: int = 1) -> list[dict]:
        with self._launch("read") as mcp:
            return self._events(mcp, day, days)

    def busy(self, day: str) -> list[dict]:
        return [{"start": e["start"], "end": e["end"], "title": "Busy"} for e in self.events(day)]

    def _message(self, payload: dict) -> dict:
        return {"subject": payload["subject"], "body": {"contentType": "Text", "content": payload["body"]},
                "toRecipients": [{"emailAddress": {"address": a}} for a in payload["to"]]}

    def create_draft(self, payload: dict) -> str:
        with self._launch("read") as mcp:
            return self._call(mcp, "create-draft-email", {"body": self._message(payload)}).get("id", "draft created")

    def send(self, payload: dict) -> str:
        with self._launch("send") as mcp:
            mcp.call("send-mail", {"body": {"message": self._message(payload), "saveToSentItems": True}, "account": self.address})
        return "sent"

    def organize(self, payload: dict) -> str:
        with self._launch("organize") as mcp:
            for ch in payload["changes"]:
                mid = ch["id"].split(":", 1)[1]
                self._call(mcp, "update-mail-message", {"messageId": mid, "body": {"categories": [ch["label"]]}})
                if ch["archive"]:
                    self._call(mcp, "move-mail-message", {"messageId": mid, "body": {"destinationId": "archive"}})
        return f"filed {len(payload['changes'])}"

    def rsvp(self, payload: dict) -> str:
        with self._launch("calendar") as mcp:
            self._call(mcp, self.RESPONSES[payload["response"]], {"eventId": payload["event_id"], "body": {"sendResponse": True}})
        return payload["response"]

    def create_hold(self, payload: dict) -> str:
        with self._launch("calendar") as mcp:
            return self._call(mcp, "create-calendar-event", {"body": {
                "subject": payload["title"], "showAs": "busy",
                "start": {"dateTime": payload["start"][:19], "timeZone": "UTC"},
                "end": {"dateTime": payload["end"][:19], "timeZone": "UTC"}}}).get("id", "created")


class TeamsConnector:
    """Microsoft Teams chats for one account, through the same Microsoft 365 server."""
    channel = "chat"

    def __init__(self, role: Role, workspace: str, address: str, launcher: Launcher | None = None):
        self.role_id, self.workspace, self.address = role.id, workspace, address.lower()
        self.account = f"teams:{workspace}".lower()
        self._ms = MicrosoftConnector(role, address, launcher)

    def fetch_inbound(self, limit: int = 25) -> list[Item]:
        items = []
        with self._ms._launch("read") as mcp:
            for chat in self._ms._call(mcp, "list-chats", {"top": 10}).get("value", []):
                one_to_one = chat.get("chatType") == "oneOnOne"
                for m in self._ms._call(mcp, "list-chat-messages", {"chatId": chat["id"], "top": 10}).get("value", []):
                    user = ((m.get("from") or {}).get("user") or {})
                    sender = (user.get("userPrincipalName") or user.get("displayName") or "").lower()
                    if not sender or sender == self.address:
                        continue
                    body = re.sub(r"<[^>]+>", " ", (m.get("body") or {}).get("content", "")).strip()
                    mentions = any(((x.get("mentioned") or {}).get("user") or {}).get("userPrincipalName", "").lower() == self.address
                                   for x in m.get("mentions") or [])
                    items.append(Item(id=f"teams:{chat['id']}:{m['id']}", channel="chat", account=self.account, sender=sender,
                                      subject=chat.get("topic") or "Teams chat", body=body,
                                      received_at=m.get("createdDateTime", ""), thread_id=chat["id"],
                                      direct=one_to_one, mentions_me=mentions))
        return items[:limit]

    def busy(self, day: str) -> list[dict]:
        return []

    def send(self, payload: dict) -> str:
        with self._ms._launch("send") as mcp:
            self._ms._call(mcp, "send-chat-message", {"chatId": payload["channel"],
                                                       "body": {"body": {"contentType": "text", "content": payload["text"]}}})
        return "posted"


class SlackConnector:
    """One Slack workspace, limited to the channels and DMs listed in the role profile."""
    channel = "chat"

    def __init__(self, role: Role, workspace: str, channels: list[str], user_id: str = "", launcher: Launcher | None = None):
        self.role_id, self.workspace, self.channels, self.user_id = role.id, workspace, channels, user_id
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
                    if not mid or (self.user_id and low.get("userid") == self.user_id):
                        continue  # cursor row, or my own message
                    body = low.get("text", "")
                    items.append(Item(id=f"slack:{ch}:{mid}", channel="chat", account=self.account,
                                      sender=low.get("username") or low.get("userid", ""), subject=f"#{ch}", body=body,
                                      received_at=low.get("time", ""), thread_id=low.get("threadts") or mid,
                                      direct=ch.startswith("D"),
                                      mentions_me=bool(self.user_id and f"<@{self.user_id}>" in body)))
        return items[:limit]

    def busy(self, day: str) -> list[dict]:
        return []

    def send(self, payload: dict) -> str:
        if payload["channel"] not in self.channels:
            raise PermissionError(f"channel {payload['channel']} is not bound to role {self.role_id}")
        args = {"channel_id": payload["channel"], "payload": payload["text"], "content_type": "text/plain"}
        if payload.get("thread_ts"):
            args["thread_ts"] = payload["thread_ts"]
        with self._launch("send") as mcp:
            return mcp.call("conversations_add_message", args)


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


def build_connectors(role: Role) -> list:
    """Every connector for a role comes from that role's profile and nowhere else."""
    out = []
    ms_address = ""
    for acct in role.raw["accounts"].get("email", []):
        if acct["provider"] == "google":
            out.append(GoogleConnector(role, acct["address"]))
        else:
            ms_address = acct["address"]
            out.append(MicrosoftConnector(role, acct["address"]))
    for chat in role.raw["accounts"].get("chat", []):
        if chat["provider"] == "slack" and chat.get("channels"):
            out.append(SlackConnector(role, chat["workspace"], chat["channels"], chat.get("user_id", "")))
        elif chat["provider"] == "teams" and ms_address:
            out.append(TeamsConnector(role, chat["workspace"], ms_address))
    return out
