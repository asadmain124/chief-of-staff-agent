"""Sync: pull inbound items and busy time from each role's connectors; deliver approved actions."""
from __future__ import annotations

from .audit import AuditLog
from .connectors import ClickUpTasks, build_connectors
from .pipeline import Pipeline
from .store import RoleContext

DELIVERY_MODES = ("drafts", "send")


def sync_role(pipe: Pipeline, role_id: str, day: str, connectors: list | None = None) -> dict:
    ctx = pipe.ctx(role_id)
    connectors = build_connectors(ctx.role) if connectors is None else connectors
    seen = set(ctx.read_json("seen.json", []))
    stats = {"new": 0, "errors": []}
    busy = []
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
            busy += c.busy(day)
        except Exception as e:  # one failing account must not stop the others
            stats["errors"].append(f"{type(c).__name__}: {type(e).__name__}")
            AuditLog(ctx).append(actor="sync", event="connector_error", detail=f"{type(c).__name__}: {type(e).__name__}")
    ctx.write_json("seen.json", sorted(seen))
    if not stats["errors"]:
        others = [e for e in ctx.read_json("calendar.json", []) if not e["start"].startswith(day)]
        ctx.write_json("calendar.json", others + busy)
    return stats


class ConnectorExecutor:
    """Carries out an approved proposal through the role's own connectors.

    delivery="drafts": an approved email is placed in the provider's Drafts folder for you to send.
    delivery="send":   an approved email is sent.
    """

    def __init__(self, delivery: str = "drafts", connectors: list | None = None, tasks=None):
        if delivery not in DELIVERY_MODES:
            raise ValueError(f"delivery must be one of {DELIVERY_MODES}")
        self.delivery, self._connectors, self._tasks = delivery, connectors, tasks

    def execute(self, ctx: RoleContext, action: str, payload: dict) -> str:
        connectors = build_connectors(ctx.role) if self._connectors is None else self._connectors
        if any(c.role_id != ctx.role_id for c in connectors):
            raise PermissionError("connector does not belong to this role")
        if action == "email.send":
            mail = next((c for c in connectors if c.channel == "email" and c.address == payload.get("from")), None)
            if mail is None:
                raise PermissionError(f"{payload.get('from')} is not an account of role {ctx.role_id}")
            return mail.send(payload) if self.delivery == "send" else "draft: " + mail.create_draft(payload)
        if action == "chat.post":
            chat = next((c for c in connectors if c.channel == "chat"), None)
            if chat is None:
                raise PermissionError(f"role {ctx.role_id} has no chat workspace")
            if self.delivery != "send":
                raise PermissionError("chat has no drafts folder; set delivery to send to post approved messages")
            return chat.send(payload)
        if action == "tasks.create":
            return (self._tasks or ClickUpTasks(ctx.role)).create(payload)
        raise NotImplementedError(f"{action} has no connector yet")
