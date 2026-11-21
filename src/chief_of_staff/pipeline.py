"""Ingest pipeline: route -> store under the owning role -> flag -> extract tasks -> draft -> propose."""
from __future__ import annotations

import json
import re
from dataclasses import asdict
from pathlib import Path
from typing import Protocol

from .approvals import Gate
from .audit import AuditLog
from .roles import Role, RoleRegistry
from .router import Decision, Item, Router
from .safety import injection_flags
from .store import RoleContext, quarantine_dir

_TASK_RX = re.compile(
    r"(?:^|(?<=[.!?\n]))\s*((?:please|can you|could you|kindly|action required:?|todo:?)\b[^.!?\n]{8,160})", re.IGNORECASE)
_NO_REPLY_RX = re.compile(r"(no-?reply|newsletter|notifications?|mailer-daemon)@", re.IGNORECASE)


class Drafter(Protocol):
    def draft(self, role: Role, item: Item) -> dict: ...


class TemplateDrafter:
    """Deterministic placeholder drafter. The engine's LLM drafter plugs in behind the same interface."""

    def draft(self, role: Role, item: Item) -> dict:
        name = item.sender.split("@")[0].split(".")[0].capitalize()
        body = (f"Hi {name},\n\nThank you for your note. I have it and will come back to you shortly.\n\n"
                f"{role.signature}").strip()
        subject = item.subject if item.subject.lower().startswith("re:") else f"Re: {item.subject}"
        return {"from": role.email_addresses[0] if role.email_addresses else "", "to": [item.sender],
                "subject": subject, "body": body}


def extract_tasks(item: Item) -> list[str]:
    return [m.group(1).strip() for m in _TASK_RX.finditer(item.body)][:5]


class Pipeline:
    def __init__(self, registry: RoleRegistry, data_dir: str | Path, drafter: Drafter | None = None):
        self.registry = registry
        self.data_dir = Path(data_dir)
        self.router = Router(registry)
        self.drafter = drafter or TemplateDrafter()

    def ctx(self, role_id: str) -> RoleContext:
        return RoleContext(self.registry.get(role_id), self.data_dir)

    def ingest(self, item: Item) -> Decision:
        decision = self.router.route(item)
        flags = injection_flags(f"{item.subject}\n{item.body}")
        record = {"item": asdict(item), "decision": asdict(decision), "flags": flags}

        # Content is stored only under the role whose account received it. An item that looks like
        # it belongs to another role is NOT moved there; it waits in the owner's review queue.
        if decision.owner is None:
            q = quarantine_dir(self.data_dir) / "review.json"
            items = json.loads(q.read_text()) if q.exists() else []
            items.append(record)
            q.write_text(json.dumps(items, indent=2))
            return decision

        ctx = self.ctx(decision.owner)
        audit = AuditLog(ctx)
        if decision.needs_review or decision.role_id != decision.owner:
            decision.needs_review = True
            record["decision"] = asdict(decision)
            ctx.write_json("review.json", ctx.read_json("review.json", []) + [record])
            audit.append(actor="router", event="review_queued", source_item=item.id,
                         detail=f"confidence={decision.confidence} {decision.reason}")
            return decision

        ctx.write_json("inbox.json", ctx.read_json("inbox.json", []) + [record])
        audit.append(actor="router", event="routed", source_item=item.id,
                     detail=f"confidence={decision.confidence} {decision.reason}")
        if flags:
            # Flagged content produces no proposals of any kind. A person looks at it first.
            audit.append(actor="safety", event="flagged", source_item=item.id, detail=",".join(flags))
            return decision

        gate = Gate(ctx, self.registry)
        tasks = extract_tasks(item)
        if tasks:
            existing = ctx.read_json("tasks.json", [])
            ctx.write_json("tasks.json", existing + [{"title": t, "source_item": item.id, "done": False} for t in tasks])
            if ctx.role.raw.get("tasks", {}).get("provider") == "clickup" and ctx.role.raw["tasks"].get("list_id"):
                for t in tasks:
                    gate.propose("tasks.create", {"title": t}, source_item=item.id)
        if item.channel == "email" and not _NO_REPLY_RX.search(item.sender):
            try:
                draft = self.drafter.draft(ctx.role, item)
            except Exception as e:  # a failed draft must not lose the item; it stays in the inbox
                audit.append(actor="drafter", event="draft_failed", source_item=item.id, detail=type(e).__name__)
            else:
                gate.propose("email.send", draft, source_item=item.id)
        return decision

    def assign_review(self, owner_role: str, item_id: str, approver: str) -> None:
        """The user confirms that a queued item stays with the role whose account received it."""
        ctx = self.ctx(owner_role)
        queue = ctx.read_json("review.json", [])
        keep = [r for r in queue if r["item"]["id"] != item_id]
        moved = [r for r in queue if r["item"]["id"] == item_id]
        if not moved:
            raise KeyError(f"no review item '{item_id}' in role '{owner_role}'")
        ctx.write_json("review.json", keep)
        ctx.write_json("inbox.json", ctx.read_json("inbox.json", []) + moved)
        AuditLog(ctx).append(actor=approver, event="review_resolved", source_item=item_id, approver=approver,
                             detail=f"kept in {owner_role}")
