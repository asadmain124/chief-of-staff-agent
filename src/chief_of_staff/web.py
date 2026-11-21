"""Approval page. Standard library only. Every request needs the access token."""
from __future__ import annotations

import hmac
import html
import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .approvals import Executor, Gate, GateError
from .audit import AuditLog
from .pipeline import Pipeline

CSS = """
:root{--bg:#f6f5f1;--card:#fff;--ink:#1c1b19;--muted:#6b6862;--line:#dcd9d1;--ok:#1f6f4a;--no:#9b2c2c;--warn:#8a5a00;--warnbg:#fdf3d7}
@media (prefers-color-scheme:dark){:root{--bg:#161614;--card:#1f1f1c;--ink:#ecebe6;--muted:#9c998f;--line:#34332e;--ok:#5fbf8f;--no:#e07a7a;--warn:#e3b341;--warnbg:#3a2f10}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif}
main{max-width:860px;margin:0 auto;padding:24px 16px 64px}h1{font-size:1.5rem;margin:0 0 4px}
h2{font-size:1.1rem;margin:32px 0 8px;padding-bottom:6px;border-bottom:2px solid var(--line)}
.sub,.meta{color:var(--muted);font-size:.875rem}.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:16px;margin:12px 0}
.flag{background:var(--warnbg);color:var(--warn);border-radius:4px;padding:2px 8px;font-size:.8rem;font-weight:600;margin-right:6px}
textarea{width:100%;min-height:150px;font:14px/1.5 ui-monospace,monospace;background:var(--bg);color:var(--ink);border:1px solid var(--line);border-radius:6px;padding:10px}
.row{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}button{font:inherit;font-weight:600;padding:8px 16px;border-radius:6px;border:1px solid var(--line);background:var(--card);color:var(--ink);cursor:pointer}
button.ok{background:var(--ok);color:#fff;border-color:var(--ok)}button.no{color:var(--no)}
.msg{padding:10px 14px;border-radius:6px;background:var(--warnbg);color:var(--warn);margin:12px 0}a{color:inherit}
label{font-size:.875rem;color:var(--muted)}
"""


EDIT_LABELS = {"body": "Draft (edit before approving if needed)", "text": "Message (edit before approving if needed)",
               "response": "Response: accepted, tentative or declined"}


def edit_key(payload: dict) -> str:
    """The one field of a proposal the approver may change on the page."""
    return next((k for k in ("body", "text", "response") if k in payload), "")


def render(pipe: Pipeline, csrf: str, message: str = "") -> str:
    e = html.escape
    out = [f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
           f"<title>Approvals</title><style>{CSS}</style><main><h1>Approvals</h1>"
           "<p class=sub>Nothing leaves any account until you approve it here. Each role is listed separately.</p>"]
    if message:
        out.append(f"<div class=msg role=status>{e(message)}</div>")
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
            text = pl.get(key, "")
            extra = ""
            if p["action"] == "calendar.accept":
                clash = " · <strong>clashes with another commitment</strong>" if pl.get("conflict") else ""
                extra = f"<div class=meta>{e(pl.get('start', ''))} to {e(pl.get('end', ''))}{clash}</div>"
            elif p["action"] == "email.organize":
                extra = "".join(f"<div class=meta>{e(c['id'])} → {e(c['label'])}{' · archive' if c['archive'] else ''}</div>"
                                for c in pl.get("changes", [])[:12])
            elif p["action"] == "app.write":
                extra = f"<div class=meta>{e(json.dumps(pl.get('arguments', {}))[:400])}</div>"
            out.append(f"<div class=card>{flags}<strong>{e(pl.get('subject', pl.get('title', p['action'])))}</strong>"
                       f"<div class=meta>{e(p['action'])} · from {e(pl.get('from', pl.get('account', '')))} · to {e(to)} · id {e(p['id'])}</div>{extra}{leaks}"
                       f"<form method=post action=/decide><input type=hidden name=csrf value='{csrf}'>"
                       f"<input type=hidden name=role value='{e(role.id)}'><input type=hidden name=id value='{e(p['id'])}'>"
                       + (f"<label for='b{e(p['id'])}'>{e(EDIT_LABELS[key])}</label>"
                          f"<textarea id='b{e(p['id'])}' name=body>{e(str(text))}</textarea>" if key else "")
                       + "<div class=row>"
                       "<button class=ok name=decision value=approve>Approve</button>"
                       "<button class=no name=decision value=reject>Reject</button></div></form></div>")
        if not pending and not review:
            out.append("<p class=meta>Nothing waiting.</p>")
    return "".join(out) + "</main></html>"


def make_server(pipe: Pipeline, approver: str, executor: Executor | None = None, host: str = "127.0.0.1",
                port: int = 8765, token: str | None = None) -> tuple[ThreadingHTTPServer, str]:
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
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'")
            self.send_header("X-Frame-Options", "DENY")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            url = urlparse(self.path)
            q = parse_qs(url.query)
            if url.path == "/login" and hmac.compare_digest(q.get("token", [""])[0], token):
                return self._send(303, "", headers={"Location": "/",
                                                    "Set-Cookie": f"cos={token}; HttpOnly; SameSite=Strict; Path=/"})
            if not self._authed():
                return self._send(403, "Forbidden. Open the login link printed when the server started.", "text/plain")
            if url.path == "/":
                return self._send(200, render(pipe, csrf, q.get("m", [""])[0]))
            if url.path == "/audit":
                role, fmt = q.get("role", [""])[0], q.get("format", ["csv"])[0]
                if role not in pipe.registry.ids() or fmt not in ("csv", "json"):
                    return self._send(404, "not found", "text/plain")
                return self._send(200, AuditLog(pipe.ctx(role)).export(fmt),
                                  "text/csv" if fmt == "csv" else "application/json",
                                  {"Content-Disposition": f'attachment; filename="audit-{role}.{fmt}"'})
            self._send(404, "not found", "text/plain")

        def do_POST(self):
            form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode(),
                                                 keep_blank_values=True).items()}
            if not self._authed() or not hmac.compare_digest(form.get("csrf", ""), csrf):
                return self._send(403, "Forbidden", "text/plain")
            role = form.get("role", "")
            if role not in pipe.registry.ids():
                return self._send(404, "unknown role", "text/plain")
            msg = ""
            try:
                if self.path == "/review":
                    pipe.assign_review(role, form.get("item", ""), approver)
                    msg = "Filed."
                elif self.path == "/decide":
                    gate = Gate(pipe.ctx(role), pipe.registry)
                    p = gate.get(form.get("id", ""))
                    decision = form.get("decision", "")
                    edited = None
                    key = edit_key(p["payload"])
                    if decision == "approve" and key:
                        new = form.get("body", "").replace("\r\n", "\n").strip()
                        if key == "response" and new not in ("accepted", "tentative", "declined"):
                            raise GateError("response must be accepted, tentative or declined")
                        if new != str(p["payload"].get(key, "")).strip():
                            decision, edited = "edit", {**p["payload"], key: new}
                    p = gate.decide(p["id"], decision, approver, edited_payload=edited)
                    msg = f"{p['status'].capitalize()}."
                    if p["status"] == "approved" and executor is not None:
                        msg = f"Approved and delivered: {gate.execute(p['id'], executor)}"
                else:
                    return self._send(404, "not found", "text/plain")
            except (GateError, KeyError) as e:
                msg = str(e).strip("'")
            except Exception as e:
                msg = f"Approved, but delivery failed ({type(e).__name__}). It stays in the audit log as failed."
            from urllib.parse import quote
            self._send(303, "", headers={"Location": "/?m=" + quote(msg)})

    return ThreadingHTTPServer((host, port), Handler), token
