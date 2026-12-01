"""Ingest pipeline: route -> store under the owning role -> flag -> triage -> tasks -> draft -> propose."""
from __future__ import annotations

import json
import re
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol

from .approvals import Gate
from .audit import AuditLog
from .chief import export_share_out, propose_slots
from .roles import Role, RoleRegistry
from .router import Decision, Item, Router
from .safety import injection_flags
from .store import RoleContext, quarantine_dir
from .triage import invite_title, triage

_TASK_RX = re.compile(
    r"(?:^|(?<=[.!?\n]))\s*((?:please|can you|could you|kindly|action required:?|todo:?)\b[^.!?\n]{8,160})", re.IGNORECASE)


_SCHEDULING_RX = re.compile(r"\b(meet|meeting|call|catch up|sync up|find (a )?time|available|availability|schedule|"
                            r"when (are|would) you)\b", re.IGNORECASE)


class Drafter(Protocol):
    def draft(self, role: Role, item: Item, slots: list[dict] | None = None) -> dict: ...


def reply_subject(subject: str) -> str:
    return subject if subject.lower().startswith("re:") else f"Re: {subject}"


class TemplateDrafter:
    """Deterministic placeholder drafter. The model drafter plugs in behind the same interface."""

    def draft(self, role: Role, item: Item, slots: list[dict] | None = None) -> dict:
        if item.channel == "chat":
            return {"text": "Thanks, I have seen this and will come back to you shortly."}
        name = item.sender.split("@")[0].split(".")[0].capitalize()
        middle = "Thank you for your note. I have it and will come back to you shortly."
        if slots:
            middle = "Thank you for your note. I could do any of these times (UTC):\n" + "\n".join(
                f"- {s['start'][:10]} {s['start'][11:16]}–{s['end'][11:16]}" for s in slots)
        return {"body": f"Hi {name},\n\n{middle}\n\n{role.signature}".strip()}


def extract_tasks(item: Item) -> list[str]:
    return [m.group(1).strip() for m in _TASK_RX.finditer(item.body)][:5]


def _overlaps(a_start: str, a_end: str, b_start: str, b_end: str) -> bool:
    f = datetime.fromisoformat
    return f(a_start) < f(b_end) and f(b_start) < f(a_end)


class Pipeline:
    def __init__(self, registry: RoleRegistry, data_dir: str | Path, drafter: Drafter | None = None):
        self.registry = registry
        self.data_dir = Path(data_dir)
        self.router = Router(registry)
        self.drafter = drafter or TemplateDrafter()

    def ctx(self, role_id: str) -> RoleContext:
        return RoleContext(self.registry.get(role_id), self.data_dir)

    def today(self) -> str:
        return date.today().isoformat()

    # -- cross-role view: free/busy only, through each role's share_out --------------
    def busy_elsewhere(self, role_id: str) -> list[dict]:
        return [b for r in self.registry if r.id != role_id for b in export_share_out(self.ctx(r.id))["busy"]]

    def safe_slots(self, today: str, minutes: int = 30, count: int = 3) -> list[dict]:
        """Free slots over the next working days that collide with nothing in any role.

        Returns nothing unless every role with a calendar has been synced for the whole window:
        offering a time from an unsynced calendar could double-book.
        """
        start = date.fromisoformat(today)
        days = [start + timedelta(days=n) for n in range(1, 6)]
        days = [d for d in days if d.weekday() < 5][:3]
        for r in self.registry:
            if not r.raw["accounts"].get("calendar"):
                continue
            meta = self.ctx(r.id).read_json("calendar_meta.json", {})
            if not meta or not (meta["from"] <= days[0].isoformat() and days[-1].isoformat() < meta["until"]):
                return []
        exports = [export_share_out(self.ctx(r.id)) for r in self.registry]
        slots: list[dict] = []
        for d in days:
            slots += propose_slots(exports, d.isoformat(), minutes, count=1)
        return slots[:count]

    # -- proposals -------------------------------------------------------------------
    def _reply_payload(self, role: Role, item: Item, draft: dict) -> tuple[str, dict]:
        if item.channel == "chat":
            teams = item.account.startswith("teams:")
            channel = item.thread_id if teams else (item.id.split(":")[1] if item.id.count(":") >= 2 else "")
            return "chat.post", {"account": item.account, "channel": channel, "thread_ts": "" if teams else item.thread_id,
                                 "to": [item.sender], "text": draft.get("text") or draft.get("body", "")}
        return "email.send", {"from": item.account if item.account in role.email_addresses else
                              (role.email_addresses[0] if role.email_addresses else ""),
                              "to": [item.sender], "subject": reply_subject(item.subject),
                              "body": draft.get("body") or draft.get("text", ""),
                              "thread_id": item.thread_id, "in_reply_to": item.message_id}

    def _propose_rsvp(self, ctx: RoleContext, gate: Gate, item: Item) -> None:
        ev = item.event
        if not ev.get("event_id"):
            return  # the invite could not be matched to a calendar event; it stays in the brief as an invite
        clash = [b for b in self.busy_elsewhere(ctx.role_id)
                 if ev.get("start") and ev.get("end") and _overlaps(ev["start"], ev["end"], b["start"], b["end"])]
        gate.propose("calendar.accept", {
            "title": f"RSVP: {ev.get('title') or invite_title(item.subject)}", "account": item.account,
            "event_id": ev["event_id"], "start": ev.get("start", ""), "end": ev.get("end", ""),
            # Only the fact of a clash crosses roles, never what the other commitment is.
            "conflict": bool(clash), "response": "tentative" if clash else "accepted",
        }, source_item=item.id)

    def ingest(self, item: Item) -> Decision:
        decision = self.router.route(item)
        flags = injection_flags(f"{item.subject}\n{item.body}")
        record = {"item": asdict(item), "decision": asdict(decision), "flags": flags}

        # Content is stored only under the role whose account received it. An item that looks like
        # it belongs to another role is NOT moved there; it waits in the owner's review queue.
        if decision.owner is None:
            q = quarantine_dir(self.data_dir) / "review.json"
            items = json.loads(q.read_text(encoding="utf-8")) if q.exists() else []
            items.append(record)
            q.write_text(encoding="utf-8", data=json.dumps(items, indent=2))
            return decision

        ctx = self.ctx(decision.owner)
        audit = AuditLog(ctx)
        contacts = ctx.read_json("contacts.json", {})
        record["triage"] = triage(item, ctx.role, contacts)
        if decision.needs_review or decision.role_id != decision.owner:
            decision.needs_review = True
            record["decision"] = asdict(decision)
            ctx.write_json("review.json", ctx.read_json("review.json", []) + [record])
            audit.append(actor="router", event="review_queued", source_item=item.id,
                         detail=f"confidence={decision.confidence} {decision.reason}")
            return decision

        ctx.write_json("inbox.json", ctx.read_json("inbox.json", []) + [record])
        audit.append(actor="router", event="routed", source_item=item.id,
                     detail=f"confidence={decision.confidence} {decision.reason} category={record['triage']['category']}")
        self._note_contact(ctx, contacts, item)
        self._close_followups(ctx, item)
        if flags:
            # Flagged content produces no proposals of any kind. A person looks at it first.
            audit.append(actor="safety", event="flagged", source_item=item.id, detail=",".join(flags))
            return decision

        gate = Gate(ctx, self.registry)
        category = record["triage"]["category"]
        tasks = extract_tasks(item) if category in ("needs_reply", "fyi") else []
        if tasks:
            existing = ctx.read_json("tasks.json", [])
            ctx.write_json("tasks.json", existing + [{"title": t, "source_item": item.id, "done": False} for t in tasks])
            if ctx.role.raw.get("tasks", {}).get("provider") == "clickup" and ctx.role.raw["tasks"].get("list_id"):
                for t in tasks:
                    gate.propose("tasks.create", {"title": t}, source_item=item.id)
        if category == "invite":
            self._propose_rsvp(ctx, gate, item)
        elif category == "needs_reply":
            try:
                slots = self.safe_slots(self.today()) if item.channel == "email" and _SCHEDULING_RX.search(
                    f"{item.subject}\n{item.body}") else []
                draft = self.drafter.draft(ctx.role, item, slots)
            except Exception as e:  # a failed draft must not lose the item; it stays in the inbox
                audit.append(actor="drafter", event="draft_failed", source_item=item.id, detail=type(e).__name__)
            else:
                action, payload = self._reply_payload(ctx.role, item, draft)
                gate.propose(action, payload, source_item=item.id)
        return decision

    # -- per-role memory of people and open loops ---------------------------------------
    @staticmethod
    def _note_contact(ctx: RoleContext, contacts: dict, item: Item) -> None:
        c = contacts.setdefault(item.sender.lower(), {"count": 0, "last": ""})
        c["count"] += 1
        c["last"] = item.received_at
        ctx.write_json("contacts.json", contacts)

    @staticmethod
    def _close_followups(ctx: RoleContext, item: Item) -> None:
        follow = ctx.read_json("followups.json", [])
        changed = False
        for f in follow:
            same_thread = item.thread_id and f.get("thread_id") == item.thread_id
            if f["open"] and (same_thread or item.sender.lower() in f["to"]):
                f["open"], changed = False, True
        if changed:
            ctx.write_json("followups.json", follow)

    def waiting_on(self, role_id: str, now: datetime | None = None) -> list[dict]:
        ctx = self.ctx(role_id)
        days = ctx.role.raw.get("triage", {}).get("followup_days", 3)
        now = now or datetime.now(timezone.utc)
        return [f for f in ctx.read_json("followups.json", [])
                if f["open"] and (now - datetime.fromisoformat(f["sent_at"])).days >= days]

    def propose_filing(self, role_id: str) -> dict | None:
        """One proposal per run that labels (and optionally archives) newly triaged email."""
        ctx = self.ctx(role_id)
        cfg = ctx.role.raw.get("triage", {})
        prefix, archive = cfg.get("label_prefix", "CoS"), set(cfg.get("archive", []))
        inbox = ctx.read_json("inbox.json", [])
        by_account: dict[str, list[dict]] = {}
        for rec in inbox:
            if rec["item"]["channel"] != "email" or rec.get("filed") or rec["flags"] or "triage" not in rec:
                continue
            cat = rec["triage"]["category"]
            by_account.setdefault(rec["item"]["account"], []).append({
                "id": rec["item"]["id"], "label": f"{prefix}/{cat.replace('_', ' ').title()}", "archive": cat in archive})
            rec["filed"] = True
        if not by_account:
            return None
        ctx.write_json("inbox.json", inbox)
        last = None
        for account, changes in by_account.items():
            n_arch = sum(c["archive"] for c in changes)
            title = f"File {len(changes)} emails" + (f" and archive {n_arch}" if n_arch else "")
            last = Gate(ctx, self.registry).propose("email.organize", {"title": title, "account": account, "changes": changes})
        return last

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
