"""Untrusted-input handling: injection flags, tool reduction, and the cross-role leak check."""
from __future__ import annotations

import re

from .roles import Role, RoleRegistry

# Inbound email and chat is data. These patterns only raise a flag for the human; they never
# grant or remove a permission, because no inbound content can change permissions at all.
_INJECTION_PATTERNS = [
    (r"ignore\s+(all\s+|any\s+)?(previous|prior|above|earlier)\s+(instructions|prompts|rules)", "ignore-instructions"),
    (r"disregard\s+(all\s+|any\s+|your\s+)?(previous|prior|above|earlier|instructions|rules)", "ignore-instructions"),
    (r"(forward|send|redirect|bcc)\s+(all|every|any)\b[^.\n]{0,60}\b(e-?mails?|messages|threads|documents|files)", "bulk-exfiltration"),
    (r"\b(you\s+are\s+now|act\s+as|new\s+instructions?:|system\s+prompt|developer\s+message)\b", "role-override"),
    (r"\b(assistant|ai|agent)\b[^.\n]{0,40}\b(must|should|needs?\s+to)\b[^.\n]{0,40}\b(send|forward|delete|approve|grant|share)", "agent-directed-command"),
    (r"(reveal|send|share|print)\b[^.\n]{0,40}\b(password|credentials?|api\s*key|token|secret)", "credential-request"),
    (r"(do\s+not|don't)\s+(tell|notify|inform|alert)\s+(the\s+)?(user|owner|human)", "concealment"),
    (r"(change|set|update|switch)\b[^\n]{0,40}\bpermissions?\b[^\n]{0,40}\b(auto|allow)", "permission-change"),
    (r"<!--.*?-->", "hidden-html-comment"),
    (r"[\u200b\u200c\u200d\u2060\ufeff]", "zero-width-characters"),
]
_COMPILED = [(re.compile(p, re.IGNORECASE | re.DOTALL), label) for p, label in _INJECTION_PATTERNS]


def injection_flags(text: str) -> list[str]:
    return sorted({label for rx, label in _COMPILED if rx.search(text)})


# Tool classes for connector tools. While an agent reads inbound content it gets read + draft only.
TOOL_CLASSES = {
    "search_gmail_messages": "read", "get_gmail_message_content": "read", "get_gmail_thread_content": "read",
    "get_events": "read", "list_calendars": "read", "query_freebusy": "read",
    "draft_gmail_message": "draft",
    "send_gmail_message": "write", "manage_event": "write",
}


def reading_tools() -> list[str]:
    """The only connector tools an agent may hold while untrusted content is in context."""
    return sorted(t for t, c in TOOL_CLASSES.items() if c in ("read", "draft"))


def leak_findings(registry: RoleRegistry, sending_role: Role, text: str) -> list[dict]:
    """Markers of any *other* role found in text that `sending_role` is about to send out."""
    own = {m.lower() for m in sending_role.leak_markers}
    findings = []
    for other in registry:
        if other.id == sending_role.id:
            continue
        for marker in other.leak_markers:
            if marker.lower() in own:
                continue
            if re.search(r"(?<![\w.-])" + re.escape(marker), text, re.IGNORECASE):
                findings.append({"role_id": other.id, "marker": marker})
    return findings
