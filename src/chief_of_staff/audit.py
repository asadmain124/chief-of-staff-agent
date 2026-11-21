"""Append-only, hash-chained audit log, one file per role.

Records carry identifiers and content hashes, never message bodies, so the log itself
cannot leak board-confidential content.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import datetime, timezone

from .store import RoleContext

FIELDS = ["ts", "actor", "role_id", "event", "action", "proposal_id", "source_item", "approver", "detail", "prev_hash", "hash"]
GENESIS = "0" * 64


def content_hash(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _record_hash(rec: dict) -> str:
    body = {k: rec[k] for k in FIELDS if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


class AuditLog:
    def __init__(self, ctx: RoleContext):
        self._ctx = ctx
        self._path = ctx.path("audit.jsonl")

    def records(self) -> list[dict]:
        if not self._path.exists():
            return []
        return [json.loads(line) for line in self._path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def append(self, *, actor: str, event: str, action: str = "", proposal_id: str = "",
               source_item: str = "", approver: str = "", detail: str = "") -> dict:
        recs = self.records()
        rec = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "actor": actor, "role_id": self._ctx.role_id, "event": event, "action": action,
            "proposal_id": proposal_id, "source_item": source_item, "approver": approver, "detail": detail,
            "prev_hash": recs[-1]["hash"] if recs else GENESIS,
        }
        rec["hash"] = _record_hash(rec)
        with open(self._path, "a", encoding="utf-8") as f:  # append-only: never rewritten
            f.write(json.dumps(rec, sort_keys=True) + "\n")
        return rec

    def verify(self) -> tuple[bool, str]:
        prev = GENESIS
        for i, rec in enumerate(self.records(), 1):
            if rec.get("role_id") != self._ctx.role_id:
                return False, f"record {i}: wrong role_id"
            if rec.get("prev_hash") != prev or _record_hash(rec) != rec.get("hash"):
                return False, f"record {i}: hash chain broken"
            prev = rec["hash"]
        return True, "ok"

    def export(self, fmt: str) -> str:
        recs = self.records()
        if fmt == "json":
            return json.dumps(recs, indent=2)
        if fmt == "csv":
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=FIELDS)
            w.writeheader()
            w.writerows(recs)
            return buf.getvalue()
        raise ValueError("format must be csv or json")
