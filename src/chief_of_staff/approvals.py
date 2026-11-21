"""Approval gate: every outbound action becomes a proposal, and nothing executes without an approval record."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Protocol

from .audit import AuditLog, content_hash
from .roles import RoleRegistry
from .safety import leak_findings
from .store import RoleContext

OUTBOUND_TEXT_FIELDS = ("subject", "body", "text", "title")


class GateError(Exception):
    pass


class Executor(Protocol):
    def execute(self, ctx: RoleContext, action: str, payload: dict) -> str: ...


class LocalOutboxExecutor:
    """Draft-only executor: writes the approved action to the role's outbox. Sends nothing."""

    def execute(self, ctx: RoleContext, action: str, payload: dict) -> str:
        outbox = ctx.read_json("outbox.json", [])
        outbox.append({"action": action, "payload": payload})
        ctx.write_json("outbox.json", outbox)
        return f"outbox:{len(outbox)}"


class Gate:
    def __init__(self, ctx: RoleContext, registry: RoleRegistry):
        self.ctx = ctx
        self.registry = registry
        self.audit = AuditLog(ctx)

    # -- storage -----------------------------------------------------------------
    def _load(self) -> dict:
        return self.ctx.read_json("approvals.json", {})

    def _save(self, proposals: dict) -> None:
        self.ctx.write_json("approvals.json", proposals)

    def list(self, status: str | None = None) -> list[dict]:
        return [p for p in self._load().values() if status is None or p["status"] == status]

    def get(self, proposal_id: str) -> dict:
        try:
            return self._load()[proposal_id]
        except KeyError:
            raise GateError(f"no proposal '{proposal_id}' in role '{self.ctx.role_id}'") from None

    def _leaks(self, payload: dict) -> list[dict]:
        text = "\n".join(str(payload.get(f, "")) for f in OUTBOUND_TEXT_FIELDS)
        if "arguments" in payload:  # app.write: everything handed to the other app is outgoing text
            text += "\n" + json.dumps(payload["arguments"])
        return leak_findings(self.registry, self.ctx.role, text)

    # -- lifecycle ---------------------------------------------------------------
    def propose(self, action: str, payload: dict, *, source_item: str = "", actor: str = "agent",
                flags: list[str] | None = None) -> dict:
        flags = list(flags or [])
        leaks = self._leaks(payload)
        if leaks:
            flags.append("cross_role_leak")
        permission = self.ctx.role.permission(action)
        proposal = {
            "id": uuid.uuid4().hex[:12], "role_id": self.ctx.role_id, "action": action, "payload": payload,
            "source_item": source_item, "flags": sorted(set(flags)), "leaks": leaks,
            "status": "pending", "approver": "",
        }
        common = dict(action=action, proposal_id=proposal["id"], source_item=source_item)
        detail = f"payload_sha256={content_hash(payload)} flags={','.join(proposal['flags']) or '-'}"
        self.audit.append(actor=actor, event="proposed", detail=detail, **common)
        if permission == "deny":
            proposal["status"] = "rejected"
            proposal["approver"] = "policy:deny"
            self.audit.append(actor="policy", event="rejected", approver="policy:deny", detail="permission is deny", **common)
        elif permission == "auto" and not proposal["flags"]:
            # Auto applies only to clean proposals; anything flagged always waits for a person.
            proposal["status"] = "approved"
            proposal["approver"] = "policy:auto"
            self.audit.append(actor="policy", event="approved", approver="policy:auto", detail="role permission is auto", **common)
        proposals = self._load()
        proposals[proposal["id"]] = proposal
        self._save(proposals)
        return proposal

    def decide(self, proposal_id: str, decision: str, approver: str, *, edited_payload: dict | None = None,
               override_leak: bool = False) -> dict:
        if not approver or approver.startswith("policy:") or approver == "agent":
            raise GateError("a human approver is required")
        proposals = self._load()
        p = proposals.get(proposal_id)
        if p is None:
            raise GateError(f"no proposal '{proposal_id}' in role '{self.ctx.role_id}'")
        if p["status"] != "pending":
            raise GateError(f"proposal is {p['status']}, not pending")
        common = dict(action=p["action"], proposal_id=p["id"], source_item=p["source_item"], approver=approver)
        if decision == "reject":
            p["status"] = "rejected"
            self.audit.append(actor=approver, event="rejected", **common)
        elif decision in ("approve", "edit"):
            if decision == "edit":
                if edited_payload is None:
                    raise GateError("edit needs an edited payload")
                p["payload"] = edited_payload
                p["leaks"] = self._leaks(edited_payload)
                p["flags"] = sorted((set(p["flags"]) - {"cross_role_leak"}) | ({"cross_role_leak"} if p["leaks"] else set()))
                self.audit.append(actor=approver, event="edited", detail=f"payload_sha256={content_hash(edited_payload)}", **common)
            if p["leaks"] and not override_leak:
                self._save(proposals)
                raise GateError("blocked: outgoing text contains another role's content "
                                f"({', '.join(sorted({l['role_id'] for l in p['leaks']}))}); edit it or override explicitly")
            p["status"] = "approved"
            detail = "leak check overridden by approver" if p["leaks"] else ""
            self.audit.append(actor=approver, event="approved", detail=detail, **common)
        else:
            raise GateError("decision must be approve, edit or reject")
        p["approver"] = approver
        self._save(proposals)
        return p

    def execute(self, proposal_id: str, executor: Executor) -> str:
        proposals = self._load()
        p = proposals.get(proposal_id)
        if p is None or p["status"] != "approved" or not p["approver"]:
            raise GateError("no approval record: refusing to execute")
        common = dict(action=p["action"], proposal_id=p["id"], source_item=p["source_item"], approver=p["approver"])
        try:
            result = executor.execute(self.ctx, p["action"], p["payload"])
        except Exception as e:
            p["status"] = "failed"
            self._save(proposals)
            self.audit.append(actor="executor", event="failed", detail=type(e).__name__, **common)
            raise
        p["status"] = "executed"
        self._save(proposals)
        if p["action"] == "email.send":  # open loop: shown in the brief until the recipient answers
            follow = self.ctx.read_json("followups.json", [])
            follow.append({"to": [a.lower() for a in p["payload"].get("to", [])], "subject": p["payload"].get("subject", ""),
                           "thread_id": p["payload"].get("thread_id", ""), "open": True,
                           "sent_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
            self.ctx.write_json("followups.json", follow)
        self.audit.append(actor="executor", event="executed", detail=result, **common)
        return result
