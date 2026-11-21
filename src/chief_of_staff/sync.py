"""Sync: pull inbound items and calendar from each role's connectors; deliver approved actions."""
from __future__ import annotations

from datetime import date, timedelta

from .apps import RoleApps
from .audit import AuditLog
from .connectors import ClickUpTasks, build_connectors
from .pipeline import Pipeline
from .store import RoleContext

DELIVERY_MODES = ("drafts", "send")
HORIZON_DAYS = 7


def sync_role(pipe: Pipeline, role_id: str, day: str, connectors: list | None = None) -> dict:
    ctx = pipe.ctx(role_id)
    connectors = build_connectors(ctx.role) if connectors is None else connectors
    seen = set(ctx.read_json("seen.json", []))
    stats = {"new": 0, "errors": []}
    calendar, has_calendar = [], False
    for c in connectors:
        if c.role_id != role_id:
            raise PermissionError(f"connector for role {c.role_id} offered to role {role_id}")
        try:
            for item in c.fetch_inbound():
                if item.id in seen:
                    continue
                pipe.ingest(item)
                seen.add(item.id)
                stats["new"] += 1
            # Titles stay inside the role; other roles only ever get start and end through share_out.
            if hasattr(c, "events"):
                calendar += c.events(day, HORIZON_DAYS)
                has_calendar = True
        except Exception as e:  # one failing account must not stop the others
            stats["errors"].append(f"{type(c).__name__}: {type(e).__name__}")
            AuditLog(ctx).append(actor="sync", event="connector_error", detail=f"{type(c).__name__}: {type(e).__name__}")
    ctx.write_json("seen.json", sorted(seen))
    if not stats["errors"] and has_calendar:
        end = (date.fromisoformat(day) + timedelta(days=HORIZON_DAYS)).isoformat()
        others = [e for e in ctx.read_json("calendar.json", []) if not (day <= e["start"][:10] < end)]
        ctx.write_json("calendar.json", others + calendar)
        ctx.write_json("calendar_meta.json", {"from": day, "until": end})   # slots are only offered inside this window
    pipe.propose_filing(role_id)
    return stats


class ConnectorExecutor:
    """Carries out an approved proposal through the role's own connectors.

    delivery="drafts": an approved email is placed in the provider's Drafts folder for you to send.
    delivery="send":   an approved email is sent.
    """

    def __init__(self, delivery: str = "drafts", connectors: list | None = None, tasks=None, apps=None):
        if delivery not in DELIVERY_MODES:
            raise ValueError(f"delivery must be one of {DELIVERY_MODES}")
        self.delivery, self._connectors, self._tasks, self._apps = delivery, connectors, tasks, apps

    def _mail(self, connectors: list, role_id: str, account: str):
        mail = next((c for c in connectors if c.channel == "email" and c.address == account), None)
        if mail is None:
            raise PermissionError(f"{account} is not an account of role {role_id}")
        return mail

    def execute(self, ctx: RoleContext, action: str, payload: dict) -> str:
        connectors = build_connectors(ctx.role) if self._connectors is None else self._connectors
        if any(c.role_id != ctx.role_id for c in connectors):
            raise PermissionError("connector does not belong to this role")
        if action == "email.send":
            mail = self._mail(connectors, ctx.role_id, payload.get("from", ""))
            return mail.send(payload) if self.delivery == "send" else "draft: " + mail.create_draft(payload)
        if action == "email.organize":
            return self._mail(connectors, ctx.role_id, payload.get("account", "")).organize(payload)
        if action == "calendar.accept":
            return self._mail(connectors, ctx.role_id, payload.get("account", "")).rsvp(payload)
        if action == "calendar.create_hold":
            account = payload.get("account") or (ctx.role.email_addresses[0] if ctx.role.email_addresses else "")
            return self._mail(connectors, ctx.role_id, account).create_hold(payload)
        if action == "chat.post":
            chats = [c for c in connectors if c.channel == "chat"]
            chat = next((c for c in chats if c.account == payload.get("account")), chats[0] if len(chats) == 1 else None)
            if chat is None:
                raise PermissionError(f"role {ctx.role_id} has no matching chat workspace")
            if self.delivery != "send":
                raise PermissionError("chat has no drafts folder; set delivery to send to post approved messages")
            return chat.send(payload)
        if action == "tasks.create":
            return (self._tasks or ClickUpTasks(ctx.role)).create(payload)
        if action == "app.write":
            return (self._apps or RoleApps(ctx.role)).write(payload)
        raise NotImplementedError(f"{action} has no connector yet")
