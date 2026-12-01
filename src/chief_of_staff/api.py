"""JSON API and static files for the desktop interface (the React app under /app/).

Read endpoints return what the HTML pages show, as data. Every change goes through `web.perform`,
the same function the HTML forms use, so the approval gate, leak checks, audit log and setup
rules do not depend on which interface the user picks.

Security: requests need the same session cookie as the pages. Changes also need the CSRF token in
an `X-COS-CSRF` header and a JSON body, which a page on another site cannot send without the
browser asking this server first (and this server never says yes).
"""
from __future__ import annotations

import hmac
import json
import mimetypes
import re
from datetime import date, datetime, timezone
from importlib import metadata, resources
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import yaml

from .approvals import Gate
from .chief import conflicts, export_share_out
from .llm import PROVIDERS, key_name
from .roles import PERMISSION_KEYS
from .secrets import has_secret

FRONTEND = Path(__file__).resolve().parent / "webui"
MAX_BODY = 1_000_000
KIND_LABELS = {"internal": "Work", "board_confidential": "Board seat", "personal": "Personal"}
DELIVERY = {"local": "Keep it in a local outbox only (safe for trying things out)",
            "drafts": "Put it in that account's Drafts folder, and I send it myself",
            "send": "Send it"}
ACTIONS = {"/sync", "/notes", "/review", "/decide", "/setup/account", "/setup/model", "/setup/delivery", "/setup/secret",
           "/setup/role", "/setup/role/remove", "/setup/app", "/setup/app/remove", "/setup/app/tools", "/setup/app/choose",
           "/setup/app/signin", "/setup/check", "/setup/mslogin"}
FRONTEND_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
                "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def has_frontend() -> bool:
    return (FRONTEND / "index.html").is_file()


def _version() -> str:
    try:
        return metadata.version("chief-of-staff")
    except metadata.PackageNotFoundError:
        return "dev"


# ------------------------------------------------------------------------------------ transport
def _json(handler, code: int, data) -> None:
    body = json.dumps(data, ensure_ascii=False, default=str).encode()
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.end_headers()
    handler.wfile.write(body)


def handle(handler, state, csrf: str, method: str) -> None:
    url = urlparse(handler.path)
    if not handler._authed():
        return _json(handler, 403, {"error": "Not signed in. Open the app again."})
    if method == "GET":
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        route = GETS.get(url.path)
        if route is None:
            return _json(handler, 404, {"error": "not found"})
        try:
            return _json(handler, 200, route(state, q, csrf))
        except LookupError as e:
            return _json(handler, 404, {"error": str(e).strip("'")})
    # POST
    if not hmac.compare_digest(handler.headers.get("X-COS-CSRF", ""), csrf):
        return _json(handler, 403, {"error": "Forbidden"})
    if not handler.headers.get("Content-Type", "").startswith("application/json"):
        return _json(handler, 415, {"error": "Send JSON"})
    length = int(handler.headers.get("Content-Length", 0) or 0)
    if length > MAX_BODY:
        return _json(handler, 413, {"error": "Too large"})
    try:
        body = json.loads(handler.rfile.read(length) or b"{}")
    except ValueError:
        return _json(handler, 400, {"error": "Bad JSON"})
    if url.path == "/api/connect" and isinstance(body, dict):
        return _json(handler, 200, connect(state, body))
    if url.path != "/api/action" or not isinstance(body, dict) or body.get("action") not in ACTIONS:
        return _json(handler, 404, {"error": "not found"})
    form = {}
    for k, v in (body.get("fields") or {}).items():
        if isinstance(v, bool):
            form[str(k)] = "1" if v else ""
        elif isinstance(v, (list, tuple)):
            form[str(k)] = ", ".join(str(x) for x in v)
        elif v is not None:
            form[str(k)] = str(v)
    from .web import NotFound, perform
    try:
        ok, message, _back = perform(state, body["action"], form)
    except NotFound as e:
        return _json(handler, 404, {"ok": False, "message": str(e)})
    if not ok and not message:
        message = "Add an account first."
    _json(handler, 200, {"ok": ok, "message": message})


def serve_frontend(handler, path: str) -> None:
    """Files of the built interface. Unknown paths get index.html (the app routes them itself)."""
    if not has_frontend():
        handler._send(404, "The new interface is not built. Use the classic pages at /.", "text/plain")
        return
    rel = path[len("/app"):].lstrip("/") or "index.html"
    target = (FRONTEND / rel).resolve()
    if not target.is_relative_to(FRONTEND.resolve()) or not target.is_file():
        target = FRONTEND / "index.html"
    data = target.read_bytes()
    ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    if ctype.startswith("text/") or ctype in ("application/javascript", "image/svg+xml"):
        ctype += "; charset=utf-8"
    handler.send_response(200)
    handler.send_header("Content-Type", ctype)
    handler.send_header("Content-Length", str(len(data)))
    immutable = "/assets/" in path
    handler.send_header("Cache-Control", "private, max-age=31536000, immutable" if immutable else "no-store")
    handler.send_header("Content-Security-Policy", FRONTEND_CSP)
    handler.send_header("X-Frame-Options", "DENY")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Referrer-Policy", "no-referrer")
    handler.end_headers()
    handler.wfile.write(data)


# ------------------------------------------------------------------------------------ read endpoints
def _role_summary(pipe, role, state=None) -> dict:
    ctx = pipe.ctx(role.id)
    inbox = ctx.read_json("inbox.json", [])
    return {"id": role.id, "name": role.display_name, "kind": role.confidentiality, "kindLabel": KIND_LABELS[role.confidentiality],
            "emails": role.email_addresses,
            "pending": len(Gate(ctx, pipe.registry).list("pending")),
            "review": len(ctx.read_json("review.json", [])),
            "needsReply": sum(1 for r in inbox if r.get("triage", {}).get("category") == "needs_reply"),
            "tasks": sum(1 for t in ctx.read_json("tasks.json", []) if not t.get("done"))}


def session(state, q, csrf) -> dict:
    pipe = state.pipe            # one snapshot per request: setup changes swap in a new pipeline
    from .account_auth import account_status
    roles = [{**_role_summary(pipe, r), "accounts": account_status(state, r)} for r in pipe.registry] if pipe is not None else []
    home = str(state.roles_dir.parent) if state.roles_dir is not None else ""
    return {"csrf": csrf, "version": _version(), "home": home, "problem": state.problem,
            "canSetup": state.roles_dir is not None, "roles": roles,
            "pending": sum(r["pending"] for r in roles), "review": sum(r["review"] for r in roles),
            "llmProvider": state.settings.get("llm_provider", "none"), "delivery": state.settings.get("delivery", "local")}


def _item(rec: dict, body_chars: int = 600) -> dict:
    item, triage = rec["item"], rec.get("triage", {})
    return {"id": item["id"], "subject": item.get("subject", ""), "sender": item.get("sender", ""), "channel": item.get("channel", "email"),
            "receivedAt": item.get("received_at", ""), "snippet": (item.get("body") or "")[:body_chars],
            "category": triage.get("category", "fyi"), "priority": triage.get("priority", 0),
            "reasons": triage.get("reasons", [])[1:], "flags": rec.get("flags", [])}


def today(state, q, csrf) -> dict:
    pipe = state.pipe
    if pipe is None:
        return {"date": date.today().isoformat(), "roles": [], "conflicts": [], "busy": [], "lastSync": {}}
    day = q.get("date") or date.today().isoformat()
    names = {r.id: r.display_name for r in pipe.registry}
    exports = [export_share_out(pipe.ctx(r.id)) for r in pipe.registry]
    todays = [{**e, "busy": [b for b in e["busy"] if b["start"].startswith(day)]} for e in exports]
    shown = {e["role_id"]: e["in_combined_brief"] for e in exports}

    def label(rid: str) -> str:
        return names[rid] if shown[rid] else "another commitment"

    roles = []
    for role in pipe.registry:
        ctx = pipe.ctx(role.id)
        inbox = sorted(ctx.read_json("inbox.json", []), key=lambda r: -r.get("triage", {}).get("priority", 0))
        cat = lambda name: [_item(r) for r in inbox if r.get("triage", {}).get("category", "fyi") == name]  # noqa: E731
        events = sorted((e for e in ctx.read_json("calendar.json", []) if e["start"].startswith(day)), key=lambda e: e["start"])
        meetings = ctx.read_json("meetings.json", [])[-3:][::-1]
        roles.append({**_role_summary(pipe, role),
                      "events": [{"start": e["start"], "end": e["end"], "title": e.get("title", "Busy")} for e in events],
                      "needsReplyItems": cat("needs_reply"), "invites": cat("invite"), "fyi": cat("fyi")[:20],
                      "quiet": {"newsletter": len(cat("newsletter")), "notification": len(cat("notification"))},
                      "waiting": [{"to": f["to"], "subject": f["subject"], "since": f["sent_at"][:10]} for f in pipe.waiting_on(role.id)],
                      "taskItems": [t["title"] for t in ctx.read_json("tasks.json", []) if not t.get("done")][:30],
                      "meetings": meetings})
    return {"date": day, "roles": roles,
            "conflicts": [{"start": c["start"], "end": c["end"], "labels": [label(r) for r in c["roles"]]} for c in conflicts(todays)],
            "busy": sorted(({"start": b["start"], "end": b["end"]} for e in todays for b in e["busy"]), key=lambda b: b["start"]),
            "lastSync": state.last_sync}


EDIT_LABELS = {"body": "Draft", "text": "Message", "response": "Response"}


def approvals(state, q, csrf) -> dict:
    from .web import edit_key
    items, review, pipe = [], [], state.pipe
    for role in (pipe.registry if pipe is not None else []):
        ctx = pipe.ctx(role.id)
        inbox = {r["item"]["id"]: r for r in ctx.read_json("inbox.json", [])}
        for p in Gate(ctx, pipe.registry).list("pending"):
            key = edit_key(p["payload"])
            src = inbox.get(p.get("source_item", ""))
            items.append({"roleId": role.id, "roleName": role.display_name, "kind": role.confidentiality,
                          "id": p["id"], "action": p["action"], "payload": p["payload"], "flags": p["flags"], "leaks": p["leaks"],
                          "editKey": key, "editLabel": EDIT_LABELS.get(key, ""),
                          "source": {**_item(src, 4000), "body": src["item"].get("body", "")[:8000]} if src else None})
        for rec in ctx.read_json("review.json", []):
            d = rec["decision"]
            review.append({"roleId": role.id, "roleName": role.display_name, "item": _item(rec, 400),
                           "reason": d.get("reason", ""), "confidence": d.get("confidence", 0)})
    return {"items": items, "review": review}


def settings(state, q, csrf) -> dict:
    from .oauth_clients import google_client
    from .web import CONNECTOR_SECRETS
    s = state.settings
    return {"settings": {k: s.get(k) for k in ("llm_provider", "llm_model", "llm_base_url", "llm_board_confidential", "delivery", "sync_minutes")},
            "providers": [{"id": k, "label": v["label"], "needsKey": v["key"], "defaultModel": v["model"], "defaultBaseUrl": v["base_url"],
                           "keySaved": bool(v["key"]) and has_secret(key_name(k))} for k, v in PROVIDERS.items()],
            "delivery": [{"id": k, "label": v} for k, v in DELIVERY.items()],
            "requirements": state.requirements(),
            "connectorSecrets": [{"name": n, "label": label, "saved": has_secret(n)} for n, label in CONNECTOR_SECRETS],
            "googleClient": (lambda c: c.source if c else "")(google_client()),
            "problem": state.problem, "home": str(state.roles_dir.parent) if state.roles_dir is not None else "", "version": _version()}


def role(state, q, csrf) -> dict:
    from .account_auth import account_status
    from .remote_mcp import TokenStore
    from .setup_ui import CONFIDENTIALITY, PERMISSION_CHOICES, PERMISSION_LABELS, TOOL_CHOICES
    rid, pipe = q.get("id", ""), state.pipe
    if pipe is None or rid not in pipe.registry.ids():
        raise LookupError("That role no longer exists.")
    r = pipe.registry.get(rid)
    raw = r.raw
    slack = next((c for c in raw["accounts"].get("chat", []) if c["provider"] == "slack"), {})
    triage = raw.get("triage", {})
    apps = []
    for app in raw.get("apps", []):
        name, hosted = app["name"], bool(app.get("url"))
        waiting = next((v for v in state.oauth.values() if (v.get("role"), v.get("app")) == (rid, name)), None)
        found = state.app_tools.get((rid, name))
        apps.append({"name": name, "hosted": hosted, "where": app["url"] if hosted else " ".join(app["command"]),
                     "signedIn": hosted and TokenStore(rid, name).signed_in(),
                     "readTools": app["read_tools"], "writeTools": app.get("write_tools", []),
                     "signInUrl": waiting["auth_url"] if waiting else "",
                     "signInHost": waiting["auth_url"].split("/")[2] if waiting else "",
                     "tools": [{"name": t, "choice": "read" if t in app["read_tools"] else "write" if t in app.get("write_tools", []) else "blocked"}
                               for t in found] if found else None})
    job = state.jobs.get(rid)
    return {"id": rid, "displayName": r.display_name, "emails": r.email_addresses,
            "accounts": [{"address": a.get("address", ""), "provider": a["provider"]} for a in raw["accounts"].get("email", [])],
            "confidentiality": r.confidentiality, "confidentialityChoices": CONFIDENTIALITY,
            "title": raw["persona"].get("title", ""), "voice": raw["persona"].get("voice", ""), "signature": r.signature,
            "domains": r.domains, "contacts": r.contacts, "keywords": r.keywords,
            "priorities": raw.get("priorities", []), "leakMarkers": raw.get("leak_markers", []),
            "permissions": [{"key": k, "label": PERMISSION_LABELS[k], "value": r.permission(k)} for k in PERMISSION_KEYS],
            "permissionChoices": PERMISSION_CHOICES,
            "share": {"calendar": r.share_out["calendar"] == "free_busy", "tasks": r.share_out["tasks"] == "titles_only",
                      "combined": bool(r.share_out["in_combined_brief"])},
            "triage": {"newsletter": "newsletter" in triage.get("archive", []), "notification": "notification" in triage.get("archive", []),
                       "followupDays": triage.get("followup_days", 3)},
            "slack": {"workspace": slack.get("workspace", ""), "channels": slack.get("channels", []), "userId": slack.get("user_id", ""),
                      "tokenSaved": has_secret(f"slack-token-{rid}")},
            "hasMicrosoft": any(a["provider"] == "microsoft" for a in raw["accounts"].get("email", [])),
            "teams": any(c["provider"] == "teams" for c in raw["accounts"].get("chat", [])),
            "clickup": {"listId": raw.get("tasks", {}).get("list_id", ""), "tokenSaved": has_secret(f"clickup-token-{rid}")},
            "apps": apps, "toolChoices": TOOL_CHOICES,
            "msJob": {"lines": job["lines"], "done": job["done"]} if job else None,
            "audit": {"csv": f"/audit?role={rid}&format=csv", "json": f"/audit?role={rid}&format=json"},
            "connections": account_status(state, r)}


def catalog(state, q, csrf) -> dict:
    path = state.roles_dir.parent / "apps" / "catalog.yaml" if state.roles_dir is not None else None
    if path is not None and path.is_file():
        text = path.read_text(encoding="utf-8")
    else:
        text = resources.files("chief_of_staff").joinpath("catalog.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    hosted = [{"name": h["name"], "summary": h["summary"],
               "address": h["address"] if re.match(r"https://\S+$", str(h["address"])) else "",
               "docs": str(h["address"]).removeprefix("see ").strip() if not str(h["address"]).startswith("https://") or " " in str(h["address"]) else ""}
              for h in data.get("hosted", [])]
    local = [{"name": a["name"], "summary": a["summary"], "license": a["license"], "repo": a.get("repo", ""),
              "transport": a.get("transport", "")} for a in data.get("apps", [])]
    return {"hosted": hosted, "local": local}


def connect(state, body: dict) -> dict:
    """Start a sign-in. Returns the page to open (Google, hosted apps), or says the sign-in is running (Microsoft)."""
    from . import account_auth, setup_ui
    from .mcp_client import McpError
    rid, pipe = str(body.get("role", "")), state.pipe
    if pipe is None or rid not in pipe.registry.ids():
        return {"ok": False, "message": "That role no longer exists."}
    role_ = pipe.registry.get(rid)
    try:
        if body.get("app"):
            name = str(body["app"])
            with state.lock:
                message = setup_ui.start_sign_in(state, rid, name)
            waiting = next((v for v in state.oauth.values() if (v.get("role"), v.get("app")) == (rid, name)), None)
            return {"ok": True, "message": message, "url": waiting["auth_url"] if waiting else ""}
        address = str(body.get("address", "")).lower()
        acct = next((a for a in role_.raw["accounts"].get("email", []) if a["address"].lower() == address), None)
        if acct is None:
            return {"ok": False, "message": "That account is not part of this role."}
        if acct["provider"] == "google":
            return {"ok": True, "url": account_auth.begin_google(state, rid, address), "message": "Continue in your browser."}
        account_auth.begin_microsoft(state, rid, address)
        return {"ok": True, "url": "", "waiting": True, "message": "Microsoft's sign-in page is opening in your browser."}
    except account_auth.NeedsSetup as e:
        return {"ok": False, "needsSetup": str(e), "message": "Google sign-in needs to be set up once on this computer."}
    except (McpError, ValueError) as e:
        return {"ok": False, "message": str(e)}


def connections(state, q, csrf) -> dict:
    from . import account_auth
    rid, pipe = q.get("id", ""), state.pipe
    if pipe is None or rid not in pipe.registry.ids():
        raise LookupError("That role no longer exists.")
    return {"accounts": account_auth.account_status(state, pipe.registry.get(rid))}


def health(state, q, csrf) -> dict:
    return {"ok": True, "time": datetime.now(timezone.utc).isoformat()}


GETS = {"/api/connections": connections, "/api/session": session, "/api/today": today, "/api/approvals": approvals, "/api/settings": settings,
        "/api/role": role, "/api/catalog": catalog, "/api/health": health}
