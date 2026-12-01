"""Meeting notes: turn a transcript or notes file into decisions and tasks inside one role."""
from __future__ import annotations

import re

from .safety import injection_flags
from .store import RoleContext

_ACTION = re.compile(r"^\s*(?:[-*]\s*)?(?:action(?: item)?|todo|next step|follow[- ]up)\s*[:\-]\s*(.{6,200})$", re.IGNORECASE)
_OWNED = re.compile(r"^\s*(?:[-*]\s*)?(?:\w[\w .'-]{0,40}:\s*)?((?:I|we|[A-Z][a-z]+) (?:will|to|needs? to|should) .{6,180})$")
_DECISION = re.compile(r"^\s*(?:[-*]\s*)?(?:decision|decided|agreed|resolved)\s*[:\-]?\s*(.{6,200})$", re.IGNORECASE)


def add_meeting(ctx: RoleContext, title: str, day: str, text: str) -> dict:
    """Transcripts are untrusted like email: they produce tasks and notes, never actions."""
    actions, decisions = [], []
    for line in text.splitlines():
        if (m := _ACTION.match(line)) or (m := _OWNED.match(line)):
            actions.append(m.group(1).strip().rstrip("."))
        elif m := _DECISION.match(line):
            decisions.append(m.group(1).strip().rstrip("."))
    flags = injection_flags(text)
    meeting = {"title": title, "date": day, "decisions": decisions, "actions": actions, "flags": flags}
    ctx.write_json("meetings.json", ctx.read_json("meetings.json", []) + [meeting])
    if not flags:
        tasks = ctx.read_json("tasks.json", [])
        ctx.write_json("tasks.json", tasks + [{"title": a, "source_item": f"meeting:{day}:{title}", "done": False} for a in actions])
    return meeting
