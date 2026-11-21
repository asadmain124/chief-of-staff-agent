"""Chief-of-staff layer: the only code that sees across roles, and only at each role's share_out level."""
from __future__ import annotations

from datetime import datetime, timedelta

from .store import RoleContext


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def export_share_out(ctx: RoleContext) -> dict:
    """Runs inside the role. Returns exactly what the role's share_out allows, nothing more."""
    share = ctx.role.share_out
    out = {"role_id": ctx.role_id, "in_combined_brief": share["in_combined_brief"], "busy": [], "tasks": [], "counts": {}}
    if share["calendar"] == "free_busy":
        out["busy"] = [{"start": e["start"], "end": e["end"]} for e in ctx.read_json("calendar.json", [])]
    if share["tasks"] == "titles_only":
        out["tasks"] = [t["title"] for t in ctx.read_json("tasks.json", []) if not t.get("done")]
    if share["in_combined_brief"] and ctx.role.confidentiality == "internal":
        out["counts"] = {
            "inbox": len(ctx.read_json("inbox.json", [])),
            "review": len(ctx.read_json("review.json", [])),
            "pending_approvals": sum(1 for p in ctx.read_json("approvals.json", {}).values() if p["status"] == "pending"),
        }
    return out


def conflicts(exports: list[dict]) -> list[dict]:
    blocks = sorted(((_dt(b["start"]), _dt(b["end"]), e["role_id"]) for e in exports for b in e["busy"]), key=lambda b: b[0])
    found = []
    for i, (s1, e1, r1) in enumerate(blocks):
        for s2, e2, r2 in blocks[i + 1:]:
            if s2 >= e1:
                break
            if r1 != r2:
                found.append({"start": max(s1, s2).isoformat(), "end": min(e1, e2).isoformat(), "roles": sorted([r1, r2])})
    return found


def propose_slots(exports: list[dict], day: str, duration_min: int = 30, work_hours: tuple[int, int] = (9, 17),
                  tz: str = "+00:00", count: int = 3) -> list[dict]:
    """Free slots on `day` that collide with no busy block in any role."""
    start = _dt(f"{day}T{work_hours[0]:02d}:00:00{tz}")
    end = _dt(f"{day}T{work_hours[1]:02d}:00:00{tz}")
    busy = sorted((_dt(b["start"]), _dt(b["end"])) for e in exports for b in e["busy"])
    step, length = timedelta(minutes=30), timedelta(minutes=duration_min)
    slots, cursor = [], start
    while cursor + length <= end and len(slots) < count:
        clash = next((b for b in busy if b[0] < cursor + length and b[1] > cursor), None)
        if clash:
            cursor = max(cursor + step, clash[1])
            # keep slots on the half-hour grid
            minutes = (cursor - start) // timedelta(minutes=1)
            cursor = start + timedelta(minutes=-(-minutes // 30) * 30)
            continue
        slots.append({"start": cursor.isoformat(), "end": (cursor + length).isoformat()})
        cursor += length
    return slots


def role_brief(ctx: RoleContext, day: str, waiting: list[dict] | None = None) -> str:
    """Morning brief for one role. Runs inside the role and may use everything the role owns."""
    inbox = sorted(ctx.read_json("inbox.json", []), key=lambda r: -r.get("triage", {}).get("priority", 0))
    review = ctx.read_json("review.json", [])
    pending = [p for p in ctx.read_json("approvals.json", {}).values() if p["status"] == "pending"]
    tasks = [t for t in ctx.read_json("tasks.json", []) if not t.get("done")]
    events = [e for e in ctx.read_json("calendar.json", []) if e["start"].startswith(day)]

    def cat(name: str) -> list[dict]:
        return [r for r in inbox if r.get("triage", {}).get("category", "fyi") == name]

    def line(r: dict) -> str:
        flag = f" ⚠ flagged: {', '.join(r['flags'])}" if r["flags"] else ""
        why = "; ".join(r.get("triage", {}).get("reasons", [])[1:])
        return f"- **{r['item']['subject']}** from {r['item']['sender']}" + (f" ({why})" if why else "") + flag

    lines = [f"# Morning brief: {ctx.role.display_name}", "", f"{day} · role `{ctx.role_id}`", "", "## Today"]
    lines += [f"- {e['start'][11:16]}–{e['end'][11:16]} {e.get('title', 'Busy')}" for e in sorted(events, key=lambda e: e["start"])] or ["- No events."]
    lines += ["", f"## Needs a reply ({len(cat('needs_reply'))})"]
    lines += [line(r) for r in cat("needs_reply")] or ["- Nothing."]
    if cat("invite"):
        lines += ["", f"## Invitations ({len(cat('invite'))})"] + [line(r) for r in cat("invite")]
    if waiting:
        lines += ["", f"## Waiting on others ({len(waiting)})"]
        lines += [f"- {', '.join(f['to'])}: {f['subject']} (since {f['sent_at'][:10]})" for f in waiting]
    lines += ["", f"## For information ({len(cat('fyi'))})"]
    lines += [line(r) for r in cat("fyi")] or ["- Nothing."]
    quiet = len(cat("newsletter")) + len(cat("notification"))
    if quiet:
        lines += ["", f"{len(cat('newsletter'))} newsletters and {len(cat('notification'))} automatic notifications are not listed."]
    lines += ["", f"## Needs filing ({len(review)})"]
    lines += [f"- {r['item']['subject']} ({r['decision']['reason']})" for r in review] or ["- Nothing."]
    lines += ["", f"## Waiting for your approval ({len(pending)})"]
    lines += [f"- `{p['id']}` {p['action']}: {p['payload'].get('subject', p['payload'].get('title', p['payload'].get('text', '')))}"
              for p in pending] or ["- Nothing."]
    lines += ["", f"## Open tasks ({len(tasks)})"]
    lines += [f"- {t['title']}" for t in tasks] or ["- Nothing."]
    return "\n".join(lines) + "\n"


def combined_brief(exports: list[dict], display_names: dict[str, str], day: str) -> str:
    """One view of the day built from share_out exports only."""
    lines = ["# Combined brief", "", day, "", "## Calendar conflicts"]
    todays = [{**e, "busy": [b for b in e["busy"] if b["start"].startswith(day)]} for e in exports]
    found = conflicts(todays)

    def label(role_id: str) -> str:
        e = next(x for x in exports if x["role_id"] == role_id)
        return display_names[role_id] if e["in_combined_brief"] else "another commitment"

    lines += [f"- {c['start'][11:16]}–{c['end'][11:16]}: {label(c['roles'][0])} overlaps {label(c['roles'][1])}"
              for c in found] or ["- None."]
    lines += ["", "## Busy time (all roles, no details)"]
    blocks = sorted((b["start"], b["end"]) for e in todays for b in e["busy"])
    lines += [f"- {s[11:16]}–{e[11:16]}" for s, e in blocks] or ["- Nothing booked."]
    lines += ["", "## By role"]
    for e in exports:
        if not e["in_combined_brief"]:
            continue
        lines.append(f"### {display_names[e['role_id']]}")
        if e["counts"]:
            c = e["counts"]
            lines.append(f"- {c['inbox']} in inbox, {c['review']} to review, {c['pending_approvals']} drafts awaiting approval")
        lines += [f"- Task: {t}" for t in e["tasks"]]
        if not e["counts"] and not e["tasks"]:
            lines.append("- Details stay inside this role. Open its own brief.")
    return "\n".join(lines) + "\n"
