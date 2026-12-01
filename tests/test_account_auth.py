"""One-click Google and Microsoft sign-in: the right account, the right place, nothing kept on a mismatch."""
import base64
import json
import shutil
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from chief_of_staff import account_auth
from chief_of_staff.app import AppState
from chief_of_staff.oauth_clients import OAuthClient
from chief_of_staff.web import make_server

ROOT = Path(__file__).resolve().parent.parent
CEO = "alex@acme-ai.example"


def id_token(email: str, verified: bool = True) -> str:
    body = base64.urlsafe_b64encode(json.dumps({"email": email, "email_verified": verified}).encode()).rstrip(b"=").decode()
    return f"x.{body}.sig"


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "user"))
    monkeypatch.setattr(account_auth, "google_client", lambda: OAuthClient("cid.apps.googleusercontent.com", "csecret", "built-in"))
    home = tmp_path / "home"
    shutil.copytree(ROOT / "roles", home / "roles")
    shutil.copytree(ROOT / "signatures", home / "signatures")
    state = AppState(home / "roles", home / "data", home / "cos.yaml")
    server, token = make_server(state, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def api(path, body=None):
        headers = {"Cookie": f"cos={token}"}
        if body is not None:
            csrf = api("/api/session")["csrf"]
            headers.update({"Content-Type": "application/json", "X-COS-CSRF": csrf})
        req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None, headers=headers)
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())
    yield api, state, base, tmp_path / "user"
    server.shutdown()


def start_google(api):
    out = api("/api/connect", {"role": "company-ceo", "address": CEO})
    assert out["ok"], out
    url = urllib.parse.urlparse(out["url"])
    q = dict(urllib.parse.parse_qsl(url.query))
    assert url.netloc == "accounts.google.com" and q["login_hint"] == CEO and q["code_challenge_method"] == "S256"
    assert q["access_type"] == "offline" and "gmail.send" not in q["scope"]          # least access while delivery is local
    return q


def callback(base, q, **params):
    query = urllib.parse.urlencode({"state": q["state"], **params})
    return urllib.request.urlopen(f"{base}/oauth/callback?{query}").read().decode()


def test_google_sign_in_writes_the_connector_credentials(site, monkeypatch):
    api, state, base, user = site
    q = start_google(api)
    sent = {}

    def fake_post(url, form):
        sent.update(form, url=url)
        return {"access_token": "at", "refresh_token": "rt", "expires_in": 3600, "id_token": id_token(CEO),
                "scope": " ".join(account_auth.google_scopes("local"))}
    monkeypatch.setattr(account_auth, "_post_form", fake_post)
    monkeypatch.setattr(account_auth.finish_google, "__defaults__", (fake_post,))
    page = callback(base, q, code="the-code")
    assert "re connected" in page and CEO in page
    assert sent["url"] == account_auth.GOOGLE_TOKEN and sent["code"] == "the-code" and len(sent["code_verifier"]) > 40
    saved_path = user / ".chief-of-staff" / "credentials" / "company-ceo" / f"{CEO}.json"
    saved = json.loads(saved_path.read_text())
    assert saved["refresh_token"] == "rt" and saved["client_id"].startswith("cid") and saved["token_uri"] == account_auth.GOOGLE_TOKEN
    assert "+" not in saved["expiry"] and "Z" not in saved["expiry"]                 # naive, as the connector expects
    if sys.platform != "win32":
        assert saved_path.stat().st_mode & 0o077 == 0
    status = {a["address"]: a["status"] for a in api("/api/connections?id=company-ceo")["accounts"]}
    assert status[CEO] == "connected"
    assert "Not connected" in callback(base, q, code="again")                         # the state value works once


def test_google_wrong_account_is_refused_and_nothing_kept(site, monkeypatch):
    api, state, base, user = site
    q = start_google(api)
    post = lambda url, form: {"access_token": "at", "refresh_token": "rt", "id_token": id_token("someone@else.example")}  # noqa: E731
    monkeypatch.setattr(account_auth.finish_google, "__defaults__", (post,))
    page = callback(base, q, code="c")
    assert "Not connected" in page and "someone@else.example" in page and CEO in page
    assert not (user / ".chief-of-staff" / "credentials" / "company-ceo").exists()


def test_google_partial_consent_and_send_need_more_access(site, monkeypatch):
    api, state, base, user = site
    q = start_google(api)
    granted = [s for s in account_auth.GOOGLE_SCOPES if "gmail.modify" not in s]
    post = lambda url, form: {"access_token": "at", "refresh_token": "rt", "id_token": id_token(CEO), "scope": " ".join(granted)}  # noqa: E731
    monkeypatch.setattr(account_auth.finish_google, "__defaults__", (post,))
    callback(base, q, code="c")
    acct = next(a for a in api("/api/connections?id=company-ceo")["accounts"] if a["address"] == CEO)
    assert acct["status"] == "needs_more_access" and "allow every box" in acct["detail"]


def test_cancelled_and_forged_callbacks(site):
    api, state, base, user = site
    q = start_google(api)
    assert "cancelled" in callback(base, q, error="access_denied")
    assert "Not connected" in urllib.request.urlopen(f"{base}/oauth/callback?state=forged&code=x").read().decode()


def test_google_needs_a_client_first(site, monkeypatch):
    api, *_ = site
    monkeypatch.setattr(account_auth, "google_client", lambda: None)
    out = api("/api/connect", {"role": "company-ceo", "address": CEO})
    assert not out["ok"] and out["needsSetup"] == "google"
    assert not api("/api/connect", {"role": "company-ceo", "address": "not-mine@x.example"})["ok"]


def test_microsoft_sign_in_runs_the_connector_login(site, tmp_path):
    api, state, base, user = site
    role = state.pipe.registry.get("company-ceo")
    role.raw["accounts"]["email"] = [{"provider": "microsoft", "address": "alex@contoso.example"}]
    fake = tmp_path / "fake_login.py"

    def run(upn):
        fake.write_text("import json\nprint('Opening browser for Microsoft sign-in...')\n"
                        f"print(json.dumps({{'success': True, 'userData': {{'userPrincipalName': '{upn}'}}}}))\n")
        account_auth.begin_microsoft(state, "company-ceo", "alex@contoso.example", command=[sys.executable, str(fake)])
        for _ in range(100):
            if state.jobs[("microsoft", "company-ceo")]["done"]:
                break
            time.sleep(0.05)
        return account_auth.account_status(state, role)[0]

    wrong = run("other@contoso.example")
    assert wrong["status"] == "not_connected" and "other@contoso.example" in wrong["detail"]
    right = run("ALEX@contoso.example")
    assert right["status"] == "connected"
