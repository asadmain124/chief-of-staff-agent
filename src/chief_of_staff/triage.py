"""Triage: puts every inbound item into one category and gives it a priority from 0 to 100.

Deterministic on purpose. It decides only how an item is presented and whether a reply is
drafted; it can never trigger an outbound action by itself.
"""
from __future__ import annotations

import re

from .roles import Role
from .router import Item

CATEGORIES = ("invite", "needs_reply", "fyi", "notification", "newsletter")
BASE = {"invite": 60, "needs_reply": 55, "fyi": 30, "notification": 15, "newsletter": 5}

_INVITE = re.compile(r"^(updated )?invitation( from [^:]+)?:|^invitation:|\bBEGIN:VCALENDAR\b", re.IGNORECASE)
_BULK_SENDER = re.compile(r"^(newsletter|news|digest|marketing|updates|hello|info)@|@(mail|news|email|e)\.", re.IGNORECASE)
_AUTO_SENDER = re.compile(r"(no-?reply|do-?not-?reply|notifications?|mailer-daemon|billing|statements?|receipts?|alerts?|portal|support)@",
                          re.IGNORECASE)
_REQUEST = re.compile(r"\?|\b(please|can you|could you|would you|will you|let me know|confirm|rsvp|are you (able|free|in|coming)|"
                      r"need(s)? your|waiting on you|your (sign-?off|approval|comments|view|thoughts))\b", re.IGNORECASE)
_URGENT = re.compile(r"\b(urgent|asap|today|tonight|eod|end of day|deadline|immediately|time[- ]sensitive|by (noon|tomorrow))\b",
                     re.IGNORECASE)


def is_invite(item: Item) -> bool:
    return bool(item.event) or bool(_INVITE.search(item.subject)) or "BEGIN:VCALENDAR" in item.body


def invite_title(subject: str) -> str:
    title = re.sub(r"^(updated )?invitation( from [^:]+)?:\s*", "", subject, flags=re.IGNORECASE)
    return re.split(r"\s+@\s+", title)[0].strip()


def triage(item: Item, role: Role, contacts: dict | None = None) -> dict:
    sender = item.sender.lower()
    text = f"{item.subject}\n{item.body}"
    h = {k.lower(): v for k, v in item.headers.items()}
    reasons = []

    if is_invite(item):
        category = "invite"
    elif h.get("list_unsubscribe") or h.get("list_id") or h.get("precedence", "").lower() in ("bulk", "list") \
            or _BULK_SENDER.search(sender):
        category = "newsletter"
    elif _AUTO_SENDER.search(sender):
        category = "notification"
    elif _REQUEST.search(text) and (item.direct or item.mentions_me):
        category = "needs_reply"
    else:
        category = "fyi"
    reasons.append(category)

    score = BASE[category]
    if category in ("newsletter", "notification"):
        return {"category": category, "priority": score, "reasons": reasons}
    if sender in role.contacts:
        score += 25
        reasons.append("key contact")
    elif (contacts or {}).get(sender, {}).get("count", 0) >= 3:
        score += 10
        reasons.append("frequent correspondent")
    domain = sender.rsplit("@", 1)[-1] if "@" in sender else ""
    if domain and any(domain == d or domain.endswith("." + d) for d in role.domains):
        score += 10
        reasons.append("inside the organisation")
    if _URGENT.search(text):
        score += 15
        reasons.append("time-sensitive wording")
    hits = [p for p in role.raw.get("priorities", []) if re.search(r"(?<!\w)" + re.escape(p.rstrip("s")), text, re.IGNORECASE)]
    if hits:
        score += min(20, 10 * len(hits))
        reasons.append("matches priority: " + ", ".join(hits))
    if item.channel == "chat" and item.mentions_me:
        score += 10
        reasons.append("mentions you")
    if not item.direct and not item.mentions_me:
        score -= 15
        reasons.append("not addressed to you")
    return {"category": category, "priority": max(0, min(100, score)), "reasons": reasons}


_QUOTE_START = re.compile(r"^(On .{5,120} wrote:|-{2,}\s*Original Message\s*-{2,}|From: .+|_{10,})\s*$", re.IGNORECASE)


def strip_quotes(body: str) -> str:
    """Drop the quoted earlier messages from an email body so triage and drafting see only the new text."""
    kept = []
    for line in body.splitlines():
        if _QUOTE_START.match(line.strip()) and kept:
            break
        if line.lstrip().startswith(">"):
            continue
        kept.append(line)
    return "\n".join(kept).strip() or body.strip()
