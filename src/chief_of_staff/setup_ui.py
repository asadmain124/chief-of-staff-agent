"""Setup through the interface: edit a role, connect apps, check connections. No file editing needed."""
from __future__ import annotations

import html
import os
import re
import shlex
import subprocess
import threading
import time

import yaml

from .app import AppState
from .apps import RoleApps
from .audit import AuditLog
from .connectors import MS365_MCP
from .mcp_client import McpError, resolve_command
from .remote_mcp import NeedsSignIn, RemoteMcpClient, TokenStore, begin_sign_in, check_url, finish_sign_in
from .roles import PERMISSION_KEYS
from .secrets import SecretNotFound, has_secret, set_secret

PERMISSION_LABELS = {
    "email.send": "Send or draft an email reply", "email.organize": "Label and archive email",
    "calendar.accept": "Answer a meeting invitation", "calendar.create_hold": "Put a hold on the calendar",
    "chat.post": "Post a chat message", "tasks.create": "Create a task", "app.write": "Change something in a connected app",
}
PERMISSION_CHOICES = {"approve": "Ask me every time", "auto": "Do it without asking", "deny": "Never"}
CONFIDENTIALITY = {"internal": "Work", "board_confidential": "Board seat (confidential)", "personal": "Personal"}
TOOL_CHOICES = {"blocked": "Not allowed", "read": "May read", "write": "Needs my approval"}


def _list(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"[,\n]", text or "") if x.strip()]


def _role_file(state: AppState, role_id: str):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}", role_id or ""):
        raise ValueError("unknown role")
    path = state.roles_dir / f"{role_id}.yaml"
    if not path.is_file():
        raise ValueError("unknown role")
    return path


def _save(state: AppState, role_id: str, change) -> None:
    """Apply `change(raw)` to a role file. If the result is not a valid set of roles, put the old file back."""
    path = _role_file(state, role_id)
    before = path.read_text(encoding="utf-8")
    raw = yaml.safe_load(before)
    change(raw)
    path.write_text(encoding="utf-8", data="# Managed by the Setup page.\n" + yaml.safe_dump(raw, sort_keys=False, allow_unicode=True))
    state.reload()
    if state.pipe is None:
        problem = state.problem
        path.write_text(encoding="utf-8", data=before)
        state.reload()
        raise ValueError("Not saved. " + problem.split("\n", 1)[-1].strip())


def save_role(state: AppState, role_id: str, form: dict) -> str:
    old = state.pipe.registry.get(role_id)
    changed_perms: list[str] = []

    def change(raw: dict) -> None:
        raw["display_name"] = form.get("display_name", "").strip() or raw["display_name"]
        raw["persona"]["title"] = form.get("title", "").strip()
        raw["persona"]["voice"] = form.get("voice", "").strip() or "direct, concise, warm"
        if form.get("confidentiality") in CONFIDENTIALITY:
            raw["confidentiality"] = form["confidentiality"]
        raw["match"] = {"domains": [d.lower() for d in _list(form.get("domains"))],
                        "contacts": [c.lower() for c in _list(form.get("contacts"))], "keywords": _list(form.get("keywords"))}
        raw["priorities"] = _list(form.get("priorities"))
        raw["leak_markers"] = _list(form.get("leak_markers"))
        perms = raw.setdefault("permissions", {})
        for key in PERMISSION_KEYS:
            new = form.get(f"perm:{key}", "approve")
            if new in PERMISSION_CHOICES and perms.get(key, "approve") != new:
                changed_perms.append(f"{key}: {perms.get(key, 'approve')} -> {new}")
                perms[key] = new
        raw["share_out"] = {"calendar": "free_busy" if form.get("share_calendar") == "1" else "none",
                            "tasks": "titles_only" if form.get("share_tasks") == "1" else "none",
                            "in_combined_brief": form.get("in_combined_brief") == "1"}
        triage = {"archive": [c for c in ("newsletter", "notification") if form.get(f"archive:{c}") == "1"]}
        if form.get("followup_days", "").isdigit():
            triage["followup_days"] = int(form["followup_days"])
        raw["triage"] = triage
        chat = [c for c in raw["accounts"].get("chat", []) if c["provider"] not in ("slack", "teams")]
        if form.get("slack_workspace", "").strip():
            entry = {"provider": "slack", "workspace": form["slack_workspace"].strip(), "channels": _list(form.get("slack_channels"))}
            if form.get("slack_user_id", "").strip():
                entry["user_id"] = form["slack_user_id"].strip()
            chat.append(entry)
        if form.get("teams") == "1":
            chat.append({"provider": "teams", "workspace": raw["id"]})
        raw["accounts"]["chat"] = chat
        list_id = form.get("clickup_list_id", "").strip()
        raw["tasks"] = {"provider": "clickup", "list_id": list_id} if list_id else {"provider": "local"}

    _save(state, role_id, change)
    signature = form.get("signature", "").replace("\r\n", "\n").strip()
    sig_file = old.raw["persona"].get("signature_file")
    if sig_file:
        (state.repo_root / sig_file).write_text(encoding="utf-8", data=signature + "\n")
        state.reload()
    for name, value in (("slack_token", f"slack-token-{role_id}"), ("clickup_token", f"clickup-token-{role_id}")):
        if form.get(name):
            set_secret(value, form[name])
    if changed_perms:   # the user changing a permission is itself an auditable event
        AuditLog(state.pipe.ctx(role_id)).append(actor=state.approver, event="permission_changed", approver=state.approver,
                                                 detail="; ".join(changed_perms))
    return "Saved."


def remove_role(state: AppState, role_id: str, confirmed: bool) -> str:
    if not confirmed:
        raise ValueError("Tick the box to confirm.")
    path = _role_file(state, role_id)
    path.rename(path.with_suffix(".yaml.removed"))   # kept on disk; its data and audit log are untouched
    state.reload()
    return "Role removed. Its messages and audit log are kept."


def save_app(state: AppState, role_id: str, form: dict) -> str:
    name = form.get("app_name", "").strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,30}", name):
        raise ValueError("Give the app a short name using letters, digits or dashes.")
    url = form.get("app_url", "").strip()
    command: list[str] = []
    if url:
        try:
            check_url(url)
        except McpError:
            raise ValueError("The address must start with https://") from None
    else:
        command = shlex.split(form.get("app_command", ""), posix=os.name != "nt")
        if os.name == "nt":   # non-POSIX splitting keeps the quotes around paths with spaces
            command = [c[1:-1] if len(c) > 1 and c[0] == c[-1] == '"' else c for c in command]
        if not command:
            raise ValueError("Enter the app's web address, or the command that starts its server.")
    env_var = form.get("app_env", "").strip()
    if env_var and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", env_var):
        raise ValueError("The setting name for the token should look like GITHUB_TOKEN.")
    secret = f"app-{role_id}-{name}"

    def change(raw: dict) -> None:
        apps = [a for a in raw.get("apps", []) if a["name"] != name]
        previous = next((a for a in raw.get("apps", []) if a["name"] == name), {})
        entry = {"name": name, "read_tools": previous.get("read_tools", []), "write_tools": previous.get("write_tools", [])}
        if url:
            entry["url"] = url
            if form.get("app_client_id", "").strip():
                entry["client_id"] = form["app_client_id"].strip()
        else:
            entry["command"] = command
            if env_var:
                entry["secrets"] = {env_var: secret}
        raw["apps"] = apps + [entry]

    _save(state, role_id, change)
    if form.get("app_token"):
        set_secret(secret, form["app_token"])
    if url:
        return f"App '{name}' saved. Now press 'Sign in'."
    return f"App '{name}' saved. Now press 'Find its tools' and choose what it may do."


def _app(state: AppState, role_id: str, name: str) -> dict:
    app = next((a for a in state.pipe.registry.get(role_id).raw.get("apps", []) if a["name"] == name), None)
    if app is None:
        raise ValueError("unknown app")
    return app


def start_sign_in(state: AppState, role_id: str, name: str) -> str:
    """Prepares a browser sign-in for a hosted app. The page then shows a link to the provider."""
    app = _app(state, role_id, name)
    if not app.get("url"):
        raise ValueError("this app runs on your computer and uses a token, not a sign-in")
    challenge = ""
    try:
        with RemoteMcpClient(app["url"]):      # no token: either it works without one, or it tells us where to sign in
            return "This app works without signing in. Press 'Find its tools'."
    except NeedsSignIn as e:
        challenge = e.www_authenticate
    auth_url, pending = begin_sign_in(app["url"], f"{state.base_url}/oauth/callback", app.get("client_id", ""), challenge)
    for old in [k for k, v in state.oauth.items() if time.time() - v["started"] > 900 or (v.get("role"), v.get("app")) == (role_id, name)]:
        del state.oauth[old]
    state.oauth[pending["state"]] = {**pending, "role": role_id, "app": name, "auth_url": auth_url}
    return "Ready. Use the 'Continue to sign in' link under the app."


def complete_sign_in(state: AppState, state_param: str, code: str) -> tuple[str, str]:
    """Called by the browser callback. The one-time `state` value is what proves the callback is ours."""
    pending = state.oauth.pop(state_param, None)
    if pending is None or pending.get("kind") == "google" or time.time() - pending["started"] > 900:
        raise ValueError("This sign-in link is no longer valid. Start again from the role's page.")
    TokenStore(pending["role"], pending["app"]).save(finish_sign_in(pending, code))
    return pending["role"], pending["app"]


def remove_app(state: AppState, role_id: str, name: str) -> str:
    def change(raw: dict) -> None:
        raw["apps"] = [a for a in raw.get("apps", []) if a["name"] != name]
        if not raw["apps"]:
            del raw["apps"]
    _save(state, role_id, change)
    return f"App '{name}' removed."


def discover_tools(state: AppState, role_id: str, name: str) -> str:
    role = state.pipe.registry.get(role_id)
    app = next((a for a in role.raw.get("apps", []) if a["name"] == name), None)
    if app is None:
        raise ValueError("unknown app")
    with RoleApps(role)._launch(app) as mcp:
        state.app_tools[(role_id, name)] = mcp.list_tools()
    return f"Found {len(state.app_tools[(role_id, name)])} tools. Choose what each may do, then save."


def save_app_tools(state: AppState, role_id: str, name: str, form: dict) -> str:
    known = state.app_tools.get((role_id, name), [])

    def change(raw: dict) -> None:
        for a in raw.get("apps", []):
            if a["name"] == name:
                a["read_tools"] = [t for t in known if form.get(f"tool:{t}") == "read"]
                a["write_tools"] = [t for t in known if form.get(f"tool:{t}") == "write"]
    _save(state, role_id, change)
    return "Tool choices saved."


def check_connection(state: AppState, role_id: str) -> str:
    """Tries each of the role's accounts once. For Google this is also what opens the sign-in window."""
    from datetime import date

    from .connectors import build_connectors
    role = state.pipe.registry.get(role_id)
    results = []
    for c in build_connectors(role):
        label = getattr(c, "address", None) or getattr(c, "account", type(c).__name__)
        try:
            c.busy(date.today().isoformat()) if c.channel == "email" else c.fetch_inbound(1)
            results.append(f"{label}: connected")
        except SecretNotFound as e:
            missing = str(e).split("'")[1] if "'" in str(e) else ""
            friendly = {"google-oauth-client-id": "the Google OAuth client ID", "google-oauth-client-secret": "the Google OAuth client secret",
                        f"slack-token-{role_id}": "the Slack token"}.get(missing, "a token")
            where = "on this page" if missing.startswith("slack") else "on the Setup page under Connections"
            results.append(f"{label}: {friendly} has not been saved yet. Add it {where}.")
        except McpError as e:
            results.append(f"{label}: {str(e)[:160]}")
        except Exception as e:
            results.append(f"{label}: {str(e)[:160] or type(e).__name__}")
    return " · ".join(results) or "This role has no accounts to check."


def start_microsoft_login(state: AppState, role_id: str) -> str:
    """Runs the Microsoft connector's own sign-in and shows what it prints (a web address and a code)."""
    from .connectors import _creds
    role = state.pipe.registry.get(role_id)
    job = state.jobs[role_id] = {"lines": [], "done": False}
    env = {k: v for k, v in os.environ.items()}
    os.makedirs(_creds(role.id), exist_ok=True)
    env["MS365_MCP_TOKEN_CACHE_PATH"] = f"{_creds(role.id)}/ms365-tokens.json"
    env["MS365_MCP_SELECTED_ACCOUNT_PATH"] = f"{_creds(role.id)}/ms365-account.json"
    proc = subprocess.Popen(resolve_command(["npx", "-y", MS365_MCP, "--login"]), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env, text=True, encoding="utf-8", errors="replace")

    def pump():
        for line in proc.stdout:
            job["lines"].append(line.rstrip()[:300])
            del job["lines"][:-12]
        job["done"] = True
    threading.Thread(target=pump, daemon=True).start()
    return "Microsoft sign-in started. Follow the instructions shown under this role, then press Check connection."


# ---------------------------------------------------------------------------------- rendering
def _sel(name: str, choices: dict, current: str, id_: str = "") -> str:
    opts = "".join(f"<option value='{html.escape(k)}'{' selected' if k == current else ''}>{html.escape(v)}</option>"
                   for k, v in choices.items())
    return f"<select name='{html.escape(name)}'{f' id={id_}' if id_ else ''}>{opts}</select>"


def _check(name: str, label: str, on: bool) -> str:
    return f"<label class=check><input type=checkbox name='{name}' value=1{' checked' if on else ''}>{html.escape(label)}</label>"


def _field(id_: str, label: str, value: str, hint: str = "", kind: str = "text") -> str:
    e = html.escape
    return (f"<label for='{id_}'>{e(label)}</label><input id='{id_}' name='{id_}' type={kind} value='{e(value)}'"
            f"{' autocomplete=off' if kind == 'password' else ''}>" + (f"<p class=meta>{e(hint)}</p>" if hint else ""))


def _area(id_: str, label: str, value: str, hint: str = "") -> str:
    e = html.escape
    return (f"<label for='{id_}'>{e(label)}</label><textarea id='{id_}' name='{id_}' class=short>{e(value)}</textarea>"
            + (f"<p class=meta>{e(hint)}</p>" if hint else ""))


def render_role(state: AppState, role_id: str, csrf: str) -> str:
    e = html.escape
    role = state.pipe.registry.get(role_id)
    raw = role.raw
    hidden = f"<input type=hidden name=csrf value='{csrf}'><input type=hidden name=role value='{e(role_id)}'>"
    slack = next((c for c in raw["accounts"].get("chat", []) if c["provider"] == "slack"), {})
    has_ms = any(a["provider"] == "microsoft" for a in raw["accounts"].get("email", []))
    teams = any(c["provider"] == "teams" for c in raw["accounts"].get("chat", []))
    share, triage = role.share_out, raw.get("triage", {})
    out = [f"<p><a href='/setup'>← Back to Setup</a></p><h1>{e(role.display_name)}</h1>"
           f"<p class=sub>{e(', '.join(role.email_addresses) or 'no email account')}</p>"]

    out.append("<h2>Connection</h2><div class=card>"
               f"<form method=post action=/setup/check class=row>{hidden}<button class=ok>Check connection</button></form>"
               "<p class=meta>For a Google account, the first check opens a Google sign-in window. Sign in with this role's account only.</p>")
    if has_ms:
        out.append(f"<form method=post action=/setup/mslogin class=row>{hidden}<button>Sign in to Microsoft 365</button></form>")
        job = state.jobs.get(role_id)
        if job:
            out.append("<pre class=log>" + e("\n".join(job["lines"]) or "Starting…") + "</pre>"
                       + ("" if job["done"] else "<p class=meta>Waiting for you to finish signing in. Reload this page to see progress.</p>"))
    out.append("</div>")

    out.append(f"<form method=post action=/setup/role>{hidden}<h2>Who you are in this role</h2><div class=card>"
               + _field("display_name", "Name of this role", role.display_name)
               + _field("title", "Your title", raw["persona"]["title"])
               + _field("voice", "How you write", raw["persona"]["voice"], "For example: direct, concise, warm")
               + _area("signature", "Signature", role.signature)
               + "<label for=confidentiality>Kind of role</label>" + _sel("confidentiality", CONFIDENTIALITY, role.confidentiality, "confidentiality")
               + "</div><h2>What belongs to this role</h2><div class=card>"
               + _area("domains", "Email domains", ", ".join(role.domains), "Mail from these domains is filed here. Separate with commas.")
               + _area("contacts", "Key people", ", ".join(role.contacts), "Email addresses that always belong here and are treated as important.")
               + _area("keywords", "Keywords", ", ".join(role.keywords), "Project or product names that point to this role.")
               + _area("priorities", "What matters most", ", ".join(raw.get("priorities", [])), "For example: investors, customers, hiring. Raises matching messages in the brief.")
               + _area("leak_markers", "Names that must never appear in another role's messages", ", ".join(raw.get("leak_markers", [])),
                       "Organisation names or document codes. A draft from another role containing one is blocked.")
               + "</div><h2>What the assistant may do</h2><div class=card>")
    for key in PERMISSION_KEYS:
        out.append(f"<label for='p-{key}'>{e(PERMISSION_LABELS[key])}</label>" + _sel(f"perm:{key}", PERMISSION_CHOICES, role.permission(key), f"'p-{key}'"))
    out.append("<p class=meta>Anything flagged as suspicious always asks you, whatever is chosen here.</p></div>"
               "<h2>What other roles may see</h2><div class=card>"
               + _check("share_calendar", "When I am busy (times only, never what the meeting is)", share["calendar"] == "free_busy")
               + _check("share_tasks", "Task titles", share["tasks"] == "titles_only")
               + _check("in_combined_brief", "Include this role in the combined daily brief", share["in_combined_brief"])
               + "</div><h2>Inbox handling</h2><div class=card>"
               + _check("archive:newsletter", "Move newsletters out of the inbox (after I approve the filing)", "newsletter" in triage.get("archive", []))
               + _check("archive:notification", "Move automatic notifications out of the inbox", "notification" in triage.get("archive", []))
               + _field("followup_days", "Remind me about unanswered emails after this many days", str(triage.get("followup_days", 3)))
               + "</div><h2>Chat and tasks</h2><div class=card>"
               + _field("slack_workspace", "Slack workspace name", slack.get("workspace", ""), "Leave empty if this role has no Slack.")
               + _area("slack_channels", "Slack channel and DM IDs", ", ".join(slack.get("channels", [])), "IDs look like C0123456789. Only these are read or posted to.")
               + _field("slack_user_id", "Your Slack member ID", slack.get("user_id", ""), "Looks like U0123456789. Used to notice when you are mentioned.")
               + _field("slack_token", f"Slack token ({'saved' if has_secret(f'slack-token-{role_id}') else 'not saved yet'})", "", "Starts with xoxp-. Leave empty to keep the saved one.", "password")
               + (_check("teams", "Read Microsoft Teams chats for this account", teams) if has_ms else "")
               + _field("clickup_list_id", "ClickUp list ID for this role's tasks", raw.get("tasks", {}).get("list_id", ""), "Leave empty to keep tasks only in this app.")
               + _field("clickup_token", f"ClickUp token ({'saved' if has_secret(f'clickup-token-{role_id}') else 'not saved yet'})", "", "Leave empty to keep the saved one.", "password")
               + "</div><div class=row><button class=ok>Save this role</button></div></form>")

    out.append("<h2>Other apps for this role</h2>")
    for app in raw.get("apps", []):
        name = app["name"]
        ah = hidden + f"<input type=hidden name=app value='{e(name)}'>"
        hosted = bool(app.get("url"))
        where = app["url"] if hosted else " ".join(app["command"])
        signed = hosted and TokenStore(role_id, name).signed_in()
        status = (" · <span class=good>signed in</span>" if signed else " · <span class=bad>not signed in</span>") if hosted else ""
        sign = f"<form method=post action=/setup/app/signin>{ah}<button class=ok>{'Sign in again' if signed else 'Sign in'}</button></form>" if hosted else ""
        out.append(f"<div class=card><strong>{e(name)}</strong><div class=meta>{e(where)}{status} · "
                   f"{len(app['read_tools'])} tools may read · {len(app.get('write_tools', []))} need approval</div>"
                   f"<div class=row>{sign}<form method=post action=/setup/app/tools>{ah}<button>Find its tools</button></form>"
                   f"<form method=post action=/setup/app/remove>{ah}<button class=no>Remove</button></form></div>")
        waiting = next((v for v in state.oauth.values() if (v.get("role"), v.get("app")) == (role_id, name)), None)
        if waiting:
            host = e(waiting["auth_url"].split("/")[2])
            out.append(f"<p><a class=cta href='{e(waiting['auth_url'])}' rel=noreferrer>Continue to sign in at {host} →</a></p>"
                       "<p class=meta>You will sign in on the provider's own page. This app never sees your password.</p>")
        tools = state.app_tools.get((role_id, name))
        if tools:
            out.append(f"<form method=post action=/setup/app/choose>{ah}")
            for t in tools:
                current = "read" if t in app["read_tools"] else "write" if t in app.get("write_tools", []) else "blocked"
                out.append(f"<label for='t-{e(t)}'>{e(t)}</label>" + _sel(f"tool:{t}", TOOL_CHOICES, current, f"'t-{e(t)}'"))
            out.append("<div class=row><button class=ok>Save tool choices</button></div></form>")
        out.append("</div>")
    out.append(f"<form method=post action=/setup/app class=card>{hidden}<strong>Connect another app</strong>"
               + _field("app_name", "Short name", "", "For example: github, notion, jira")
               + _field("app_url", "Web address of its server (hosted apps)", "", "Starts with https://. You will sign in on the provider's page. Leave empty for an app that runs on this computer.")
               + _field("app_client_id", "Client ID (only if the provider gave you one)", "")
               + "<p class=meta><strong>Or</strong>, for an app that runs on this computer:</p>"
               + _field("app_command", "Command that starts its server", "", "Copy it from the app's own instructions and include a version number.")
               + _field("app_env", "Name of the setting that holds its token", "", "For example GITHUB_PERSONAL_ACCESS_TOKEN. Leave empty if it needs none.")
               + _field("app_token", "The token", "", "Stored in your keychain.", "password")
               + "<div class=row><button class=ok>Connect app</button></div>"
               "<p class=meta>Only connect servers you trust: the command runs on this computer. New apps start with every tool blocked.</p></form>")

    out.append(f"<h2>Remove this role</h2><form method=post action=/setup/role/remove class=card>{hidden}"
               + _check("confirm", "Remove this role from the app (its messages and audit log are kept on disk)", False)
               + "<div class=row><button class=no>Remove role</button></div></form>")
    return "".join(out)
