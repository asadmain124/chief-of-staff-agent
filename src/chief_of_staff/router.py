"""Router: assigns every inbound item to exactly one role, or sends it to the review queue.

Signals are checked in the order account -> domain -> contact -> keyword. Strong signals that
point at different roles are a conflict and always go to review.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .roles import RoleRegistry

THRESHOLD = 0.8
WEIGHTS = {"account": 0.9, "domain": 0.85, "contact": 0.9, "keyword": 0.5}
STRONG = ("account", "domain", "contact")


@dataclass
class Item:
    id: str
    channel: str  # email | chat
    account: str  # the mailbox or workspace the item arrived on
    sender: str
    subject: str = ""
    body: str = ""
    recipients: list[str] = field(default_factory=list)
    received_at: str = ""
    cc: list[str] = field(default_factory=list)
    thread_id: str = ""        # provider thread (Gmail thread, Slack thread_ts, Teams chat)
    message_id: str = ""       # RFC 822 Message-ID, used to reply inside the thread
    headers: dict = field(default_factory=dict)   # list_unsubscribe, list_id, precedence
    attachments: list[str] = field(default_factory=list)   # file names only
    event: dict = field(default_factory=dict)     # for invites: event_id, title, start, end
    direct: bool = True        # addressed to the user (To line, DM) rather than cc or a channel
    mentions_me: bool = False

    @classmethod
    def from_dict(cls, d: dict) -> "Item":
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})


@dataclass
class Decision:
    item_id: str
    role_id: str | None      # best guess; None when there is no signal at all
    owner: str | None        # role whose account received it (where the content is stored)
    confidence: float
    needs_review: bool
    signals: dict[str, list[str]]
    reason: str


def _keyword_in(keyword: str, text: str) -> bool:
    return re.search(r"(?<!\w)" + re.escape(keyword) + r"(?!\w)", text, re.IGNORECASE) is not None


class Router:
    def __init__(self, registry: RoleRegistry, threshold: float = THRESHOLD):
        self.registry = registry
        self.threshold = threshold

    def route(self, item: Item) -> Decision:
        account = item.account.lower()
        sender = item.sender.lower()
        sender_domain = sender.rsplit("@", 1)[-1] if "@" in sender else ""
        text = f"{item.subject}\n{item.body}"

        signals: dict[str, list[str]] = {}
        owner = None
        for role in self.registry:
            found = []
            if account and account in role.account_ids:
                found.append("account")
                owner = role.id
            if sender_domain and any(sender_domain == d or sender_domain.endswith("." + d) for d in role.domains):
                found.append("domain")
            if sender in role.contacts:
                found.append("contact")
            if any(_keyword_in(k, text) for k in role.keywords):
                found.append("keyword")
            if found:
                signals[role.id] = found

        if not signals:
            return Decision(item.id, None, owner, 0.0, True, {}, "no signal matched any role")

        def score(found: list[str]) -> float:
            base = max(WEIGHTS[s] for s in found)
            return min(1.0, base + 0.05 * (len(found) - 1))

        ranked = sorted(signals.items(), key=lambda kv: score(kv[1]), reverse=True)
        best_id, best = ranked[0]
        confidence = score(best)
        reason = f"matched {', '.join(best)}"
        for other_id, other in ranked[1:]:
            if any(s in STRONG for s in other) and any(s in STRONG for s in best):
                confidence = min(confidence, 0.6)
                reason = f"conflict: {best_id} ({', '.join(best)}) vs {other_id} ({', '.join(other)})"
                break
            confidence -= 0.05
        confidence = round(max(confidence, 0.0), 2)
        return Decision(item.id, best_id, owner, confidence, confidence < self.threshold, signals, reason)
