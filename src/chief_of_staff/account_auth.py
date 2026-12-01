"""One-click sign-in for a role's Google and Microsoft accounts.

Google: the standard OAuth flow for installed apps. The browser opens Google's own sign-in page; Google
sends the browser back to this computer (127.0.0.1) with a one-time code; the app exchanges it, using
PKCE, and checks the account is the role's address before keeping anything. The result is written where
the Google connector (workspace-mcp) reads it, in this role's own credentials folder.

Microsoft: the pinned Microsoft 365 connector runs its own browser sign-in (its public client, a
callback on this computer), pinned to the role's address with --expected-username.

The app never sees a password. Sign-in pages always open in the user's normal browser: Google refuses
sign-in inside embedded app windows, and the browser keeps the user's password manager and passkeys.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets as pysecrets
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from .connectors import MS365_MCP, _creds
from .mcp_client import McpError, resolve_command
from .oauth_clients import google_client

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
G = "https://www.googleapis.com/auth/"
# What the Google connector's modes need (workspace-mcp levels gmail:drafts/organize, calendar:full).
GOOGLE_SCOPES = ["openid", G + "userinfo.email", G + "userinfo.profile", G + "gmail.readonly", G + "gmail.labels",
                 G + "gmail.modify", G + "gmail.compose", G + "calendar.readonly", G + "calendar", G + "calendar.events"]
GOOGLE_SEND_SCOPE = G + "gmail.send"       # only asked for when approved replies are sent directly
SIGN_IN_TTL = 900


class NeedsSetup(Exception):
    """No OAuth client is available for this provider yet."""


def google_scopes(delivery: str) -> list[str]:
    return GOOGLE_SCOPES + ([GOOGLE_SEND_SCOPE] if delivery == "send" else [])


def _google_file(role_id: str, address: str) -> Path:
    return Path(_creds(role_id)) / f"{quote(address.lower(), safe='@._-')}.json"


def _ms_marker(role_id: str) -> Path:
    return Path(_creds(role_id)) / "ms365-connected.json"


def _private_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


# ------------------------------------------------------------------------------------ status
def account_status(state, role) -> list[dict]:
    """For each email account of the role: connected, needs_more_access, not_connected or working."""
    out = []
    delivery = state.settings.get("delivery", "local")
    for acct in role.raw["accounts"].get("email", []):
        address, provider = acct["address"].lower(), acct["provider"]
        entry = {"address": address, "provider": provider, "status": "not_connected", "detail": "", "connectedAt": 0}
        if provider == "google":
            try:
                path = _google_file(role.id, address)
                saved = json.loads(path.read_text(encoding="utf-8"))
                entry["connectedAt"] = int(path.stat().st_mtime)
                missing = set(google_scopes(delivery)) - set(saved.get("scopes") or [])
                if not saved.get("refresh_token"):
                    entry["detail"] = "The saved sign-in cannot renew itself. Connect again."
                elif missing:
                    entry["status"] = "needs_more_access"
                    entry["detail"] = ("Sending directly needs one more permission." if missing == {GOOGLE_SEND_SCOPE}
                                       else "Some access was not granted. Connect again and allow every box.")
                else:
                    entry["status"] = "connected"
            except (OSError, ValueError):
                pass
        else:
            job = state.jobs.get(("microsoft", role.id))
            try:
                marker = json.loads(_ms_marker(role.id).read_text(encoding="utf-8"))
                if marker.get("address") == address:
                    entry["status"] = "connected"
                    entry["connectedAt"] = int(datetime.fromisoformat(marker["at"]).timestamp())
            except (OSError, ValueError):
                pass
            if job and job.get("address") == address:
                if not job["done"]:
                    entry["status"] = "working"
                elif job.get("error"):
                    entry["detail"] = job["error"]
        out.append(entry)
    return out


# ------------------------------------------------------------------------------------ Google
def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def begin_google(state, role_id: str, address: str) -> str:
    """Returns the Google sign-in address to open. The callback finishes it."""
    client = google_client()
    if client is None:
        raise NeedsSetup("google")
    verifier = pysecrets.token_urlsafe(64)
    st = pysecrets.token_urlsafe(32)
    redirect = f"{state.base_url}/oauth/callback"
    scopes = google_scopes(state.settings.get("delivery", "local"))
    query = {"client_id": client.client_id, "redirect_uri": redirect, "response_type": "code", "scope": " ".join(scopes),
             "state": st, "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256",
             "access_type": "offline", "prompt": "consent", "include_granted_scopes": "true", "login_hint": address}
    for old in [k for k, v in state.oauth.items()
                if time.time() - v["started"] > SIGN_IN_TTL or (v.get("kind"), v.get("role"), v.get("address")) == ("google", role_id, address)]:
        del state.oauth[old]
    state.oauth[st] = {"kind": "google", "role": role_id, "address": address.lower(), "verifier": verifier,
                       "redirect_uri": redirect, "client": client, "scopes": scopes, "started": time.time()}
    return f"{GOOGLE_AUTH}?{urllib.parse.urlencode(query)}"


def _post_form(url: str, form: dict) -> dict:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(form).encode(), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read() or b"{}")
        except ValueError:
            body = {}
        raise ValueError(f"Google did not accept the sign-in ({body.get('error_description') or body.get('error') or e.code}).") from None
    except (urllib.error.URLError, OSError):
        raise ValueError("Could not reach Google. Check the internet connection and try again.") from None


def _id_token_email(id_token: str) -> tuple[str, bool]:
    """The account Google signed in. The token came straight from Google's token endpoint over TLS."""
    try:
        payload = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return str(claims.get("email", "")).lower(), bool(claims.get("email_verified"))
    except (IndexError, ValueError):
        return "", False


def finish_google(pending: dict, code: str, post=_post_form) -> dict:
    client = pending["client"]
    tokens = post(GOOGLE_TOKEN, {"code": code, "client_id": client.client_id, "client_secret": client.client_secret,
                                 "redirect_uri": pending["redirect_uri"], "grant_type": "authorization_code",
                                 "code_verifier": pending["verifier"]})
    email, verified = _id_token_email(tokens.get("id_token", ""))
    if not email or not verified:
        raise ValueError("Google did not say which account signed in. Please try again.")
    if email != pending["address"]:
        raise ValueError(f"You signed in as {email}, but this role is for {pending['address']}. "
                         f"Try again and choose {pending['address']} on Google's page.")
    if not tokens.get("refresh_token"):
        raise ValueError("Google did not allow lasting access. Try again and allow access when asked.")
    granted = (tokens.get("scope") or " ".join(pending["scopes"])).split()
    expiry = datetime.now(timezone.utc) + timedelta(seconds=int(tokens.get("expires_in", 3600)))
    # The format the Google connector (workspace-mcp) stores and reads.
    _private_write(_google_file(pending["role"], email), {
        "token": tokens["access_token"], "refresh_token": tokens["refresh_token"], "token_uri": GOOGLE_TOKEN,
        "client_id": client.client_id, "client_secret": client.client_secret, "scopes": granted,
        "expiry": expiry.replace(tzinfo=None).isoformat()})
    return {"address": email, "granted": granted}


# ------------------------------------------------------------------------------------ Microsoft
def _ms_env(role_id: str) -> dict:
    env = dict(os.environ)
    Path(_creds(role_id)).mkdir(parents=True, exist_ok=True)
    env["MS365_MCP_TOKEN_CACHE_PATH"] = f"{_creds(role_id)}/ms365-tokens.json"
    env["MS365_MCP_SELECTED_ACCOUNT_PATH"] = f"{_creds(role_id)}/ms365-account.json"
    return env


def begin_microsoft(state, role_id: str, address: str, command: list[str] | None = None) -> None:
    """Starts the Microsoft sign-in in the background. It opens the browser itself."""
    key = ("microsoft", role_id)
    current = state.jobs.get(key)
    if current and not current["done"] and time.time() - current["started"] < SIGN_IN_TTL:
        return                                     # already waiting for this sign-in
    cmd = command or ["npx", "-y", MS365_MCP, "--login", "--auth-browser", "--expected-username", address]
    job = state.jobs[key] = {"address": address.lower(), "done": False, "error": "", "lines": [], "started": time.time()}
    try:
        proc = subprocess.Popen(resolve_command(cmd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                env=_ms_env(role_id), text=True, encoding="utf-8", errors="replace")
    except McpError as e:
        job.update(done=True, error=f"{e}. Install Node.js from nodejs.org, then try again.")
        return

    def wait():
        result = {}
        for line in proc.stdout:
            line = line.strip()
            job["lines"] = (job["lines"] + [line[:300]])[-12:]
            if line.startswith("{"):
                try:
                    result = json.loads(line)
                except ValueError:
                    pass
        proc.wait()
        if result.get("success"):
            signed_in = str((result.get("userData") or {}).get("userPrincipalName", "")).lower()
            if signed_in and signed_in != job["address"]:
                job["error"] = f"You signed in as {signed_in}, but this role is for {job['address']}."
            else:
                _private_write(_ms_marker(role_id), {"address": job["address"], "at": datetime.now(timezone.utc).isoformat()})
        else:
            job["error"] = (result.get("message") or "The Microsoft sign-in did not finish. Please try again.")[:300]
        job["done"] = True
    threading.Thread(target=wait, daemon=True).start()


# ------------------------------------------------------------------------------------ the result page
def result_page(ok: bool, title: str, detail: str) -> str:
    """What the browser shows after the provider sends it back. Self-contained: no app session needed."""
    import html
    mark = ("<svg viewBox='0 0 24 24' width='28' height='28' fill='none' stroke='#fff' stroke-width='2.4' stroke-linecap='round' "
            "stroke-linejoin='round'><path d='M5 12.5l4.5 4.5L19 7.5'/></svg>") if ok else (
            "<svg viewBox='0 0 24 24' width='28' height='28' fill='none' stroke='#fff' stroke-width='2.4' stroke-linecap='round'>"
            "<path d='M12 7v6M12 17v.01'/></svg>")
    color = "#2b8a57" if ok else "#cf3f3f"
    close = "<script>setTimeout(function(){window.close()},2500)</script>" if ok else ""
    return f"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>
<title>{html.escape(title)} · Chief of Staff</title>
<style>
:root{{--bg:#fbfbfa;--card:#fff;--text:#1b1b1a;--muted:#6e6e69;--line:#e5e5e2}}
@media (prefers-color-scheme:dark){{:root{{--bg:#111113;--card:#18181b;--text:#ededef;--muted:#9a9aa2;--line:#26262b}}}}
body{{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);color:var(--text);
font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI Variable Text","Segoe UI",system-ui,sans-serif}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:36px 40px;max-width:420px;text-align:center;
box-shadow:0 12px 40px rgba(0,0,0,.08)}}
.mark{{width:56px;height:56px;border-radius:50%;background:{color};display:grid;place-items:center;margin:0 auto 18px}}
h1{{font-size:20px;margin:0 0 8px;letter-spacing:-.01em;text-wrap:balance}}p{{margin:0;color:var(--muted)}}
</style><div class=card><div class=mark>{mark}</div><h1>{html.escape(title)}</h1><p>{html.escape(detail)}</p></div>{close}</html>"""
