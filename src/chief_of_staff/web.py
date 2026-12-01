"""The local app's pages: Today, Approvals and Setup. Standard library only.

Listens on this computer only. Every request needs the access token (a cookie set by the login
link the app opens), and every form carries a CSRF token.
"""
from __future__ import annotations

import hmac
import html
import json
import re
import secrets
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

from .app import AppState
from .approvals import Gate, GateError
from .audit import AuditLog
from .chief import combined_brief, export_share_out, role_brief
from .llm import PROVIDERS, DraftError, key_name, test_drafter
from .onboard import write_roles
from .pipeline import TemplateDrafter
from .mcp_client import McpError
from .meetings import add_meeting
from .secrets import SecretNotFound, has_secret, set_secret
from . import account_auth, api, setup_ui

CSS = """
:root{--bg:#f6f5f1;--card:#fff;--ink:#1c1b19;--muted:#6b6862;--line:#dcd9d1;--ok:#1f6f4a;--no:#9b2c2c;--warn:#8a5a00;--warnbg:#fdf3d7}
@media (prefers-color-scheme:dark){:root{--bg:#161614;--card:#1f1f1c;--ink:#ecebe6;--muted:#9c998f;--line:#34332e;--ok:#5fbf8f;--no:#e07a7a;--warn:#e3b341;--warnbg:#3a2f10}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif}
main{max-width:860px;margin:0 auto;padding:16px 16px 64px}h1{font-size:1.5rem;margin:16px 0 4px}
h2{font-size:1.1rem;margin:32px 0 8px;padding-bottom:6px;border-bottom:2px solid var(--line)}h3{font-size:1rem;margin:16px 0 4px}
nav{display:flex;gap:4px;flex-wrap:wrap;border-bottom:1px solid var(--line);padding-bottom:8px}
nav a{padding:6px 12px;border-radius:6px;text-decoration:none;font-weight:600;color:var(--muted)}nav a.on{background:var(--card);color:var(--ink);border:1px solid var(--line)}
.sub,.meta{color:var(--muted);font-size:.875rem}.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:16px;margin:12px 0}
.flag{background:var(--warnbg);color:var(--warn);border-radius:4px;padding:2px 8px;font-size:.8rem;font-weight:600;margin-right:6px}
.good{color:var(--ok);font-weight:600}.bad{color:var(--no);font-weight:600}
textarea,input,select{width:100%;font:inherit;background:var(--bg);color:var(--ink);border:1px solid var(--line);border-radius:6px;padding:8px 10px}
textarea{min-height:150px;font:14px/1.5 ui-monospace,monospace}textarea.short{min-height:64px;font:inherit}
a.cta{display:inline-block;font-weight:600;padding:8px 16px;border-radius:6px;background:var(--ok);color:#fff;text-decoration:none}
pre.log{background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:10px;overflow-x:auto;font-size:.8rem;white-space:pre-wrap}
.row{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;align-items:end}.row>div{flex:1 1 160px}
button{font:inherit;font-weight:600;padding:8px 16px;border-radius:6px;border:1px solid var(--line);background:var(--card);color:var(--ink);cursor:pointer}
button.ok{background:var(--ok);color:#fff;border-color:var(--ok)}button.no{color:var(--no)}
.msg{padding:10px 14px;border-radius:6px;background:var(--warnbg);color:var(--warn);margin:12px 0}a{color:inherit}
label{font-size:.875rem;color:var(--muted);display:block;margin-top:8px}ul{padding-left:20px;margin:4px 0}
label.check{display:flex;gap:8px;align-items:center;color:var(--ink)}label.check input{width:auto}
"""

EDIT_LABELS = {"body": "Draft (edit before approving if needed)", "text": "Message (edit before approving if needed)",
               "response": "Response: accepted, tentative or declined"}
CONNECTOR_SECRETS = [("google-oauth-client-id", "Google OAuth client ID"), ("google-oauth-client-secret", "Google OAuth client secret")]


ROLE_ACTIONS = ("/setup/role", "/setup/role/remove", "/setup/app", "/setup/app/remove", "/setup/app/tools", "/setup/app/choose",
                "/setup/app/signin", "/setup/check", "/setup/mslogin")


def edit_key(payload: dict) -> str:
    """The one field of a proposal the approver may change on the page."""
    return next((k for k in ("body", "text", "response") if k in payload), "")


def md_to_html(md: str) -> str:
    """Tiny Markdown subset used by the briefs: headings, bullets, bold and code. Everything is escaped first."""
    out, in_list = [], False
    for raw in md.splitlines():
        line = html.escape(raw)
        line = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", line)
        line = re.sub(r"`(.+?)`", r"<code>\1</code>", line)
        if line.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{line[2:]}</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        m = re.match(r"(#{1,3}) (.*)", line)
        if m:
            level = min(len(m.group(1)) + 1, 4)
            out.append(f"<h{level}>{m.group(2)}</h{level}>")
        elif line.strip():
            out.append(f"<p class=meta>{line}</p>")
    if in_list:
        out.append("</ul>")
    return "".join(out)


def page(title: str, active: str, body: str, pending: int = 0, message: str = "") -> str:
    tabs = [("/", "Today"), ("/approvals", f"Approvals ({pending})" if pending else "Approvals"), ("/setup", "Setup")]
    nav = "".join(f"<a href='{href}'{' class=on' if href == active else ''}>{html.escape(label)}</a>" for href, label in tabs)
    msg = f"<div class=msg role=status>{html.escape(message)}</div>" if message else ""
    return (f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{html.escape(title)} · Chief of Staff</title><style>{CSS}</style><main><nav>{nav}</nav>{msg}{body}</main></html>")


def pending_count(state: AppState) -> int:
    if state.pipe is None:
        return 0
    return sum(len(Gate(state.pipe.ctx(r.id), state.pipe.registry).list("pending")) for r in state.pipe.registry)


def render_today(state: AppState, csrf: str) -> str:
    pipe, day = state.pipe, date.today().isoformat()
    exports = [export_share_out(pipe.ctx(r.id)) for r in pipe.registry]
    out = [f"<h1>Today</h1><form method=post action=/sync class=row><input type=hidden name=csrf value='{csrf}'>"
           "<button>Check for new mail and messages</button></form>"]
    if state.last_sync:
        parts = [f"{html.escape(rid)}: {s['new']} new" + (f", problem with {html.escape('; '.join(s['errors']))}" if s["errors"] else "")
                 for rid, s in state.last_sync.items()]
        out.append(f"<p class=meta>Last check: {' · '.join(parts)}</p>")
    out.append("<div class=card>" + md_to_html(combined_brief(exports, {r.id: r.display_name for r in pipe.registry}, day)) + "</div>")
    for role in pipe.registry:
        out.append("<div class=card>" + md_to_html(role_brief(pipe.ctx(role.id), day, pipe.waiting_on(role.id))) + "</div>")
    roles = "".join(f"<option value='{html.escape(r.id)}'>{html.escape(r.display_name)}</option>" for r in pipe.registry)
    out.append(f"<h2>Add meeting notes</h2><form method=post action=/notes class=card><input type=hidden name=csrf value='{csrf}'>"
               f"<label for=nr>Role</label><select id=nr name=role>{roles}</select>"
               "<label for=nt>Meeting title</label><input id=nt name=title required>"
               "<label for=nx>Notes or transcript</label><textarea id=nx name=text required></textarea>"
               "<div class=row><button class=ok>Turn into tasks</button></div></form>")
    return "".join(out)


def render_approvals(state: AppState, csrf: str) -> str:
    e, pipe = html.escape, state.pipe
    out = ["<h1>Approvals</h1><p class=sub>Nothing leaves any account until you approve it here. Each role is listed separately.</p>"]
    for role in pipe.registry:
        ctx = pipe.ctx(role.id)
        pending = Gate(ctx, pipe.registry).list("pending")
        review = ctx.read_json("review.json", [])
        out.append(f"<h2>{e(role.display_name)} <span class=meta>· {len(pending)} waiting · {len(review)} to review · "
                   f"<a href='/audit?role={e(role.id)}&format=csv'>audit CSV</a> · "
                   f"<a href='/audit?role={e(role.id)}&format=json'>JSON</a></span></h2>")
        for rec in review:
            item, d = rec["item"], rec["decision"]
            out.append(f"<div class=card><span class=flag>Needs filing</span><strong>{e(item['subject'])}</strong>"
                       f"<div class=meta>from {e(item['sender'])} · {e(d['reason'])} · confidence {d['confidence']}</div>"
                       f"<form method=post action=/review class=row><input type=hidden name=csrf value='{csrf}'>"
                       f"<input type=hidden name=role value='{e(role.id)}'><input type=hidden name=item value='{e(item['id'])}'>"
                       f"<button>Keep in {e(role.display_name)}</button></form></div>")
        for p in pending:
            pl = p["payload"]
            flags = "".join(f"<span class=flag>{e(f)}</span>" for f in p["flags"])
            leaks = "".join(f"<div class=meta>Contains “{e(l['marker'])}”, which belongs to another role.</div>" for l in p["leaks"])
            to = ", ".join(pl.get("to", [])) or pl.get("channel", "")
            key = edit_key(pl)
            extra = ""
            if p["action"] == "calendar.accept":
                clash = " · <strong>clashes with another commitment</strong>" if pl.get("conflict") else ""
                extra = f"<div class=meta>{e(pl.get('start', ''))} to {e(pl.get('end', ''))}{clash}</div>"
            elif p["action"] == "email.organize":
                extra = "".join(f"<div class=meta>{e(c['id'])} → {e(c['label'])}{' · archive' if c['archive'] else ''}</div>"
                                for c in pl.get("changes", [])[:12])
            elif p["action"] == "app.write":
                extra = f"<div class=meta>{e(json.dumps(pl.get('arguments', {}))[:400])}</div>"
            editor = (f"<label for='b{e(p['id'])}'>{e(EDIT_LABELS[key])}</label>"
                      f"<textarea id='b{e(p['id'])}' name=body>{e(str(pl.get(key, '')))}</textarea>") if key else ""
            out.append(f"<div class=card>{flags}<strong>{e(pl.get('subject', pl.get('title', p['action'])))}</strong>"
                       f"<div class=meta>{e(p['action'])} · from {e(pl.get('from', pl.get('account', '')))} · to {e(to)} · id {e(p['id'])}</div>"
                       f"{extra}{leaks}<form method=post action=/decide><input type=hidden name=csrf value='{csrf}'>"
                       f"<input type=hidden name=role value='{e(role.id)}'><input type=hidden name=id value='{e(p['id'])}'>"
                       f"{editor}<div class=row><button class=ok name=decision value=approve>Approve</button>"
                       "<button class=no name=decision value=reject>Reject</button></div></form></div>")
        if not pending and not review:
            out.append("<p class=meta>Nothing waiting.</p>")
    return "".join(out)


def render_setup(state: AppState, csrf: str) -> str:
    e, s = html.escape, state.settings
    hidden = f"<input type=hidden name=csrf value='{csrf}'>"
    out = ["<h1>Setup</h1><p class=sub>Everything here stays on this computer. Keys go into your system keychain, never into a file.</p>"]
    if state.problem:
        out.append(f"<div class=msg>{e(state.problem)}</div>")

    out.append("<h2>1. Your roles and accounts</h2>")
    if state.pipe is not None:
        for r in state.pipe.registry:
            accounts = ", ".join(r.email_addresses) or "no email account"
            out.append(f"<div class=card><strong>{e(r.display_name)}</strong><div class=meta>{e(accounts)} · "
                       f"{e(setup_ui.CONFIDENTIALITY[r.confidentiality])}</div><div class=row>"
                       f"<a href='/setup/role?id={e(r.id)}'><button type=button>Edit, connect and add apps</button></a></div></div>")
    else:
        out.append("<p class=meta>No roles yet. Add your first account below.</p>")
    out.append(f"<form method=post action=/setup/account class=card>{hidden}<strong>Add an account</strong><div class=row>"
               "<div><label for=addr>Email address</label><input id=addr name=address type=email required></div>"
               "<div><label for=prov>Provider</label><select id=prov name=provider><option value=google>Google</option>"
               "<option value=microsoft>Microsoft 365</option></select></div>"
               "<div><label for=kind>This account is for</label><select id=kind name=kind><option value=work>Work</option>"
               "<option value=board>A board seat (confidential)</option><option value=personal>Personal</option></select></div>"
               "<div><label for=nm>Your name (for the signature)</label><input id=nm name=name></div></div>"
               "<div class=row><button class=ok>Add account</button></div>"
               "<p class=meta>After adding it, press Edit to set key people, permissions, Slack and other apps.</p></form>")

    out.append("<h2>2. Your AI model</h2>")
    options = "".join(f"<option value='{k}'{' selected' if s['llm_provider'] == k else ''}>{e(v['label'])}</option>"
                      for k, v in PROVIDERS.items())
    spec = PROVIDERS[s["llm_provider"]]
    saved = has_secret(key_name(s["llm_provider"])) if spec["key"] else False
    key_state = ("<span class=good>A key is saved for this provider.</span>" if saved else
                 "<span class=bad>No key saved yet.</span>") if spec["key"] else "This provider needs no key."
    out.append(f"<form method=post action=/setup/model class=card>{hidden}"
               f"<label for=lp>Provider</label><select id=lp name=llm_provider>{options}</select>"
               f"<label for=lm>Model name (as your provider writes it)</label><input id=lm name=llm_model value='{e(s['llm_model'])}' placeholder='{e(spec['model'] or 'for example the model ID from your provider dashboard')}'>"
               f"<label for=lb>Service address (leave empty for the provider default)</label><input id=lb name=llm_base_url value='{e(s['llm_base_url'])}' placeholder='{e(spec['base_url'])}'>"
               f"<label for=lk>API key (leave empty to keep the saved one)</label><input id=lk name=api_key type=password autocomplete=off>"
               f"<p class=meta>{key_state}</p>"
               f"<label class=check><input type=checkbox name=llm_board_confidential value=1{' checked' if s['llm_board_confidential'] else ''}>"
               "Also send board-confidential roles to this provider (off: those roles get template replies)</label>"
               "<div class=row><button class=ok name=do value=save>Save</button><button name=do value=test>Save and test</button></div>"
               "<p class=meta>Your messages are sent to the provider you choose, under your own account with them. "
               "A local model keeps everything on this computer.</p></form>")

    out.append("<h2>3. What happens when you approve</h2>")
    labels = {"local": "Keep it in a local outbox only (safe for trying things out)",
              "drafts": "Put it in that account's Drafts folder, and I send it myself",
              "send": "Send it"}
    opts = "".join(f"<option value='{k}'{' selected' if s['delivery'] == k else ''}>{e(v)}</option>" for k, v in labels.items())
    out.append(f"<form method=post action=/setup/delivery class=card>{hidden}<label for=dl>Approved replies</label>"
               f"<select id=dl name=delivery>{opts}</select>"
               f"<label for=sm>Check for new mail every this many minutes</label><input id=sm name=sync_minutes type=number min=1 max=1440 value='{int(s['sync_minutes'])}'>"
               "<div class=row><button class=ok>Save</button></div></form>")

    out.append("<h2>4. Connections</h2><div class=card>")
    for req in state.requirements():
        mark = "<span class=good>found</span>" if req["found"] else "<span class=bad>not installed</span>"
        out.append(f"<div><strong>{e(req['tool'])}</strong> {mark} <span class=meta>· needed for {e(req['needed_for'])}</span></div>")
    out.append("</div>")
    out.append("<p class=meta>Google accounts need one OAuth client of type “Desktop app” from Google Cloud Console, "
               "with the Gmail and Calendar APIs switched on. Paste its ID and secret here once; it serves all your Google accounts. "
               "Slack, ClickUp and other app tokens are entered on each role's Edit page.</p>")
    for name, label in CONNECTOR_SECRETS:
        mark = "<span class=good>saved</span>" if has_secret(name) else "<span class=bad>missing</span>"
        out.append(f"<form method=post action=/setup/secret class=card>{hidden}<input type=hidden name=name value='{e(name)}'>"
                   f"<label for='s-{e(name)}'>{e(label)} · {mark}</label><div class=row><div>"
                   f"<input id='s-{e(name)}' name=value type=password autocomplete=off required></div>"
                   "<div style='flex:0'><button>Save</button></div></div></form>")
    return "".join(out)


class NotFound(Exception):
    """The request names a page, role or action that does not exist."""


def perform(state: AppState, path: str, form: dict) -> tuple[bool, str, str]:
    """Run one action from a form or the app's API. Returns (succeeded, message for the user, page to return to).

    The HTML pages and the JSON API both come through here, so the approval gate, the leak checks,
    the audit log and the setup rules are the same whichever interface is used."""
    if path.startswith("/setup/"):
        if state.roles_dir is None:
            raise NotFound(path)
        return _perform_setup(state, path, form)
    if state.pipe is None:
        return False, "", "/setup"
    if path == "/sync":
        try:
            stats = state.sync_now()
            return True, f"Checked {len(stats)} roles, {sum(s['new'] for s in stats.values())} new items.", "/"
        except Exception as e:
            return False, f"Could not check for new items ({type(e).__name__}).", "/"
    pipe, role = state.pipe, form.get("role", "")
    if role not in pipe.registry.ids():
        raise NotFound("unknown role")
    if path == "/notes":
        mtg = add_meeting(pipe.ctx(role), form.get("title", "Meeting")[:120], date.today().isoformat(), form.get("text", ""))
        note = " It was flagged as suspicious, so no tasks were created." if mtg["flags"] else ""
        return True, f"Found {len(mtg['actions'])} action items and {len(mtg['decisions'])} decisions.{note}", "/"
    ok, msg = True, ""
    try:
        if path == "/review":
            pipe.assign_review(role, form.get("item", ""), state.approver)
            msg = "Filed."
        elif path == "/decide":
            gate = Gate(pipe.ctx(role), pipe.registry)
            p = gate.get(form.get("id", ""))
            decision, edited = form.get("decision", ""), None
            key = edit_key(p["payload"])
            if decision == "approve" and key:
                new = form.get("body", "").replace("\r\n", "\n").strip()
                if key == "response" and new not in ("accepted", "tentative", "declined"):
                    raise GateError("response must be accepted, tentative or declined")
                if new != str(p["payload"].get(key, "")).strip():
                    decision, edited = "edit", {**p["payload"], key: new}
            p = gate.decide(p["id"], decision, state.approver, edited_payload=edited)
            msg = f"{p['status'].capitalize()}."
            if p["status"] == "approved":
                msg = f"Approved and delivered: {gate.execute(p['id'], state.executor())}"
        else:
            raise NotFound(path)
    except (GateError, KeyError) as e:
        ok, msg = False, str(e).strip("'")
    except NotFound:
        raise
    except Exception as e:
        ok, msg = False, f"Approved, but delivery failed ({type(e).__name__}). It stays in the audit log as failed."
    return ok, msg, "/approvals"


def _perform_setup(state: AppState, path: str, form: dict) -> tuple[bool, str, str]:
    back, ok = "/setup", True
    if path in ROLE_ACTIONS and re.fullmatch(r"[a-z0-9-]+", form.get("role", "")):
        back = f"/setup/role?id={form['role']}"
    try:
        with state.lock:
            if path == "/setup/account":
                kinds = {"work": "internal", "board": "board_confidential", "personal": "personal"}
                if form.get("provider") not in ("google", "microsoft") or form.get("kind") not in kinds:
                    raise ValueError("choose a provider and what the account is for")
                if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", form.get("address", "")):
                    raise ValueError("that does not look like an email address")
                write_roles([(form["address"], form["provider"], kinds[form["kind"]])], state.repo_root, form.get("name", ""))
                state.reload()
                msg = state.problem or "Account added."
            elif path == "/setup/model":
                provider = form.get("llm_provider", "none")
                if provider not in PROVIDERS:
                    raise ValueError("unknown provider")
                if form.get("api_key"):
                    set_secret(key_name(provider), form["api_key"])
                state.update_settings({"llm_provider": provider, "llm_model": form.get("llm_model", "").strip(),
                                       "llm_base_url": form.get("llm_base_url", "").strip(),
                                       "llm_board_confidential": form.get("llm_board_confidential") == "1"})
                msg = state.problem or "Saved."
                if form.get("do") == "test" and state.pipe is not None and provider != "none":
                    reply = test_drafter(state.settings, next(iter(state.pipe.registry)), TemplateDrafter())
                    msg = "The model answered: " + reply[:160]
            elif path == "/setup/delivery":
                changes = {"delivery": form.get("delivery", "")}
                if form.get("sync_minutes", "").isdigit() and 1 <= int(form["sync_minutes"]) <= 1440:
                    changes["sync_minutes"] = int(form["sync_minutes"])
                state.update_settings(changes)
                msg = "Saved."
            elif path in ROLE_ACTIONS:
                rid = form.get("role", "")
                if state.pipe is None or rid not in state.pipe.registry.ids():
                    raise ValueError("unknown role")
                back = f"/setup/role?id={rid}"
                if path == "/setup/role":
                    msg = setup_ui.save_role(state, rid, form)
                elif path == "/setup/role/remove":
                    msg, back = setup_ui.remove_role(state, rid, form.get("confirm") == "1"), "/setup"
                elif path == "/setup/app":
                    msg = setup_ui.save_app(state, rid, form)
                elif path == "/setup/app/remove":
                    msg = setup_ui.remove_app(state, rid, form.get("app", ""))
                elif path == "/setup/app/signin":
                    msg = setup_ui.start_sign_in(state, rid, form.get("app", ""))
                elif path == "/setup/app/tools":
                    msg = setup_ui.discover_tools(state, rid, form.get("app", ""))
                elif path == "/setup/app/choose":
                    msg = setup_ui.save_app_tools(state, rid, form.get("app", ""), form)
                elif path == "/setup/check":
                    msg = setup_ui.check_connection(state, rid)
                else:
                    msg = setup_ui.start_microsoft_login(state, rid)
            elif path == "/setup/secret":
                if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,80}", form.get("name", "")) or not form.get("value"):
                    raise ValueError("nothing to save")
                set_secret(form["name"], form["value"])
                msg = "Saved to your keychain."
            else:
                raise NotFound(path)
    except NotFound:
        raise
    except DraftError as e:
        ok, msg = False, f"The model test failed: {e}."
    except McpError as e:
        ok, msg = False, f"Could not start or reach that app: {e}"
    except (ValueError, FileExistsError, SecretNotFound) as e:
        ok, msg = False, str(e)
    except Exception as e:  # e.g. RoleConfigError from an invalid setting
        ok, msg = False, str(e) or type(e).__name__
    return ok, msg, back


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        # The stock server looks up this machine's network name here, which can stall for
        # half a minute on a Mac. The app only ever serves this computer, so skip the lookup.
        import socketserver
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "localhost", self.server_address[1]


def make_server(state, approver: str | None = None, executor=None, host: str = "127.0.0.1", port: int = 8765,
                token: str | None = None) -> tuple[ThreadingHTTPServer, str]:
    if not isinstance(state, AppState):           # a bare Pipeline: wrap it
        state = AppState.for_pipeline(state, approver or "user", executor)
    token = token or secrets.token_urlsafe(24)
    csrf = secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # no request logging: URLs and bodies may carry role content
            pass

        def _authed(self) -> bool:
            cookies = dict(c.strip().split("=", 1) for c in self.headers.get("Cookie", "").split(";") if "=" in c)
            return hmac.compare_digest(cookies.get("cos", ""), token)

        def _send(self, code: int, body: str, ctype: str = "text/html; charset=utf-8", headers: dict | None = None):
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            if "Content-Security-Policy" not in (headers or {}):
                self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'")
            self.send_header("X-Frame-Options", "DENY")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _back(self, where: str, msg: str = ""):
            self._send(303, "", headers={"Location": where + (("&" if "?" in where else "?") + "m=" + quote(msg) if msg else "")})

        def do_GET(self):
            url = urlparse(self.path)
            q = parse_qs(url.query)
            if url.path == "/login" and hmac.compare_digest(q.get("token", [""])[0], token):
                return self._send(303, "", headers={"Location": "/app/" if api.has_frontend() and q.get("ui", [""])[0] != "classic" else "/",
                                                    "Set-Cookie": f"cos={token}; HttpOnly; SameSite=Strict; Path=/"})
            if url.path == "/oauth/callback":
                # Reached by a redirect from the provider, so the app's own cookie is not sent.
                # The single-use `state` value issued when the sign-in started is the proof.
                pending = state.oauth.get(q.get("state", [""])[0])
                if pending and pending.get("kind") == "google":
                    state.oauth.pop(q["state"][0], None)
                    try:
                        if q.get("error"):
                            raise ValueError("The sign-in was cancelled." if q["error"][0] == "access_denied"
                                             else f"Google did not complete the sign-in ({q['error'][0][:60]}).")
                        if time.time() - pending["started"] > account_auth.SIGN_IN_TTL:
                            raise ValueError("This sign-in link expired. Start again from the app.")
                        done = account_auth.finish_google(pending, q.get("code", [""])[0])
                        page_html = account_auth.result_page(True, "You're connected", f"{done['address']} is connected. "
                                                             "You can close this tab and go back to Chief of Staff.")
                    except ValueError as e:
                        page_html = account_auth.result_page(False, "Not connected", str(e))
                    except Exception as e:
                        page_html = account_auth.result_page(False, "Not connected", f"Something went wrong ({type(e).__name__}).")
                    return self._send(200, page_html, headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'"})
                try:
                    if q.get("error"):
                        raise ValueError(f"The provider did not complete the sign-in ({q['error'][0][:60]}).")
                    _rid, app = setup_ui.complete_sign_in(state, q.get("state", [""])[0], q.get("code", [""])[0])
                    note, ok = f"Signed in to {app}.", True
                except (ValueError, McpError, SecretNotFound) as e:
                    note, ok = str(e), False
                except Exception as e:
                    note, ok = f"Sign-in could not be saved ({type(e).__name__}).", False
                return self._send(200, account_auth.result_page(ok, "You're connected" if ok else "Not connected",
                                                                f"{note} You can close this tab and go back to Chief of Staff." if ok else note),
                                  headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'"})
            if not self._authed():
                return self._send(403, "Forbidden. Open the link the app printed when it started.", "text/plain")
            if url.path.startswith("/api/"):
                return api.handle(self, state, csrf, "GET")
            if url.path == "/app" or url.path.startswith("/app/"):
                return api.serve_frontend(self, url.path)
            m = q.get("m", [""])[0]
            if url.path == "/setup" and state.roles_dir is not None:
                return self._send(200, page("Setup", "/setup", render_setup(state, csrf), pending_count(state), m))
            if state.pipe is None:
                return self._back("/setup")
            if url.path == "/setup/role" and state.roles_dir is not None:
                rid = q.get("id", [""])[0]
                if rid not in state.pipe.registry.ids():
                    return self._back("/setup", "That role no longer exists.")
                return self._send(200, page("Edit role", "/setup", setup_ui.render_role(state, rid, csrf), pending_count(state), m))
            if url.path == "/":
                return self._send(200, page("Today", "/", render_today(state, csrf), pending_count(state), m))
            if url.path == "/approvals":
                return self._send(200, page("Approvals", "/approvals", render_approvals(state, csrf), pending_count(state), m))
            if url.path == "/audit":
                role, fmt = q.get("role", [""])[0], q.get("format", ["csv"])[0]
                if role not in state.pipe.registry.ids() or fmt not in ("csv", "json"):
                    return self._send(404, "not found", "text/plain")
                return self._send(200, AuditLog(state.pipe.ctx(role)).export(fmt),
                                  "text/csv" if fmt == "csv" else "application/json",
                                  {"Content-Disposition": f'attachment; filename="audit-{role}.{fmt}"'})
            self._send(404, "not found", "text/plain")

        def do_POST(self):
            if self.path.startswith("/api/"):
                return api.handle(self, state, csrf, "POST")
            form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode(),
                                                 keep_blank_values=True).items()}
            if not self._authed() or not hmac.compare_digest(form.get("csrf", ""), csrf):
                return self._send(403, "Forbidden", "text/plain")
            try:
                _ok, msg, back = perform(state, self.path, form)
            except NotFound as e:
                return self._send(404, "unknown role" if str(e) == "unknown role" else "not found", "text/plain")
            self._back(back, msg)

    server = LocalServer((host, port), Handler)
    state.base_url = f"http://127.0.0.1:{server.server_address[1]}"   # where a provider sends the browser back after sign-in
    return server, token
