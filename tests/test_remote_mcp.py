"""Hosted MCP servers: browser sign-in with OAuth and PKCE, tokens in the keychain, refresh, isolation per role."""
import json
import urllib.parse
import urllib.request

import pytest

from chief_of_staff import secrets
from chief_of_staff.approvals import Gate
from chief_of_staff.mcp_client import McpError
from chief_of_staff.mcp_server import RoleServer
from chief_of_staff.remote_mcp import (NeedsSignIn, RemoteMcpClient, TokenStore, begin_sign_in, check_url, discover,
                                       finish_sign_in)
from chief_of_staff.sync import ConnectorExecutor
from fake_hosted import FakeHosted
from test_setup_ui import NoRedirect, ui  # noqa: F401  (shared fixture)

REDIRECT = "http://127.0.0.1:8765/oauth/callback"


@pytest.fixture
def hosted():
    server = FakeHosted()
    yield server
    server.stop()


@pytest.fixture
def vault(monkeypatch):
    store = {}

    def get(name):
        if name not in store:
            raise secrets.SecretNotFound(name)
        return store[name]
    monkeypatch.setattr(secrets, "get_secret", get)
    monkeypatch.setattr(secrets, "set_secret", store.__setitem__)
    return store


def browser_sign_in(auth_url):
    """What the user's browser does: open the provider's page, which sends it back with a code."""
    opener = urllib.request.build_opener(NoRedirect)
    try:
        opener.open(auth_url)
    except urllib.error.HTTPError as e:
        assert e.code == 302
        return e.headers["Location"]
    raise AssertionError("no redirect")


def test_only_https_or_this_computer():
    assert check_url("https://mcp.example.com/mcp")
    assert check_url("http://127.0.0.1:9000/mcp")
    for bad in ("http://mcp.example.com/mcp", "file:///etc/passwd", "ftp://x/y", "https://"):
        with pytest.raises(McpError):
            check_url(bad)
    with pytest.raises(McpError):      # an https server may not point us at a plain-http sign-in page
        check_url("http://127.0.0.1:1/token", allow_loopback_like="https://mcp.example.com/mcp")


def test_full_sign_in_then_tool_calls_and_refresh(hosted, vault):
    url = hosted.base + "/mcp"
    with pytest.raises(NeedsSignIn) as need:
        RemoteMcpClient(url, TokenStore("role-a", "tracker"))
    meta = discover(url, need.value.www_authenticate)
    assert meta["token_endpoint"] == hosted.base + "/token" and meta["scope"] == "read write"

    auth_url, pending = begin_sign_in(url, REDIRECT, www_authenticate=need.value.www_authenticate)
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(auth_url).query))
    assert q["code_challenge_method"] == "S256" and q["resource"] == url and q["client_id"] == "client-1"
    assert pending["verifier"] not in auth_url                      # the PKCE secret never goes through the browser
    back = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(browser_sign_in(auth_url)).query))
    assert back["state"] == pending["state"]

    with pytest.raises(NeedsSignIn):                                 # a stolen code is useless without the verifier
        finish_sign_in({**pending, "verifier": "wrong"}, back["code"])
    auth_url, pending = begin_sign_in(url, REDIRECT)
    back = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(browser_sign_in(auth_url)).query))
    store = TokenStore("role-a", "tracker")
    store.save(finish_sign_in(pending, back["code"]))
    assert set(vault) == {"oauth-role-a-tracker-access", "oauth-role-a-tracker-refresh", "oauth-role-a-tracker-meta"}

    with RemoteMcpClient(url, store) as mcp:
        assert mcp.list_tools() == ["list_issues", "create_issue"]
        assert mcp.call("list_issues", {}) == "Issue 12: fix login"   # answered as an event stream
        first = vault["oauth-role-a-tracker-access"]
        hosted.expire_access_tokens()                                 # the provider expires the token
        assert mcp.call("list_issues", {}) == "Issue 12: fix login"   # refreshed without bothering the user
    assert vault["oauth-role-a-tracker-access"] != first
    assert hosted.token_requests[-1]["grant_type"] == "refresh_token"

    assert not TokenStore("role-b", "tracker").signed_in()           # another role has no token for this app
    with pytest.raises(NeedsSignIn):
        store.access_token("https://other.example.com/mcp")          # and a token is never sent to another server


def test_server_without_registration_needs_a_client_id(vault):
    server = FakeHosted(registration=False)
    try:
        with pytest.raises(McpError, match="client ID"):
            begin_sign_in(server.base + "/mcp", REDIRECT)
        server.clients["given-id"] = [REDIRECT]
        auth_url, pending = begin_sign_in(server.base + "/mcp", REDIRECT, client_id="given-id")
        assert "client_id=given-id" in auth_url
    finally:
        server.stop()


def test_sign_in_through_the_role_page(ui, hosted, vault):  # noqa: F811
    state, req, post, _, home = ui
    url = hosted.base + "/mcp"
    assert post("/setup/app", role="accel-work", app_name="tracker", app_url=url) == "App 'tracker' saved. Now press 'Sign in'."
    assert state.pipe.registry.get("accel-work").raw["apps"][0] == {"name": "tracker", "read_tools": [], "write_tools": [], "url": url}
    assert "not signed in" in req("/setup/role?id=accel-work")[1]
    assert "needs you to sign in" in post("/setup/app/tools", role="accel-work", app="tracker")

    assert post("/setup/app/signin", role="accel-work", app="tracker").startswith("Ready.")
    page = req("/setup/role?id=accel-work")[1]
    link = page.split("class=cta href='")[1].split("'")[0].replace("&amp;", "&")
    assert link.startswith(hosted.base + "/authorize") and "Continue to sign in at 127.0.0.1" in page
    callback = browser_sign_in(link)
    assert callback.startswith(state.base_url + "/oauth/callback?")

    bad = urllib.request.urlopen(state.base_url + "/oauth/callback?code=x&state=forged").read().decode()
    assert "no longer valid" in bad and not vault                     # a forged callback stores nothing
    done = urllib.request.urlopen(callback).read().decode()           # no app cookie: the state value is the proof
    assert "Signed in to tracker." in done and "/setup/role?id=accel-work" in done
    assert "no longer valid" in urllib.request.urlopen(callback).read().decode()   # single use
    assert "oauth-accel-work-tracker-access" in vault

    page = req("/setup/role?id=accel-work")[1]
    assert "signed in</span>" in page and vault["oauth-accel-work-tracker-access"] not in page
    assert vault["oauth-accel-work-tracker-access"] not in (home / "roles" / "accel-work.yaml").read_text()
    assert post("/setup/app/tools", role="accel-work", app="tracker") == "Found 2 tools. Choose what each may do, then save."
    post("/setup/app/choose", role="accel-work", app="tracker", **{"tool:list_issues": "read", "tool:create_issue": "write"})

    agent = RoleServer(state.pipe, "accel-work")
    assert "Issue 12: fix login" in agent.call("app_call", {"app": "tracker", "tool": "list_issues"})
    out = json.loads(agent.call("app_call", {"app": "tracker", "tool": "create_issue", "arguments": {"title": "New"}}))
    assert out["status"] == "pending" and [c["name"] for c in hosted.calls] == ["list_issues"]   # the write waits for approval
    gate = Gate(state.pipe.ctx("accel-work"), state.pipe.registry)
    gate.decide(out["proposal_id"], "approve", "sam")
    assert gate.execute(out["proposal_id"], ConnectorExecutor("drafts", [])) == "created issue 13"
    assert all(a.startswith("Bearer at-") or a == "" for a in hosted.seen_auth)

    assert post("/setup/app", role="accel-work", app_name="plain", app_url="http://mcp.example.com/mcp") == "The address must start with https://"


def test_hosted_app_that_needs_no_sign_in(ui, vault):  # noqa: F811
    state, req, post, _, home = ui
    server = FakeHosted(open_access=True)
    try:
        post("/setup/app", role="accel-work", app_name="open", app_url=server.base + "/mcp")
        assert post("/setup/app/signin", role="accel-work", app="open").startswith("This app works without signing in")
        assert post("/setup/app/tools", role="accel-work", app="open").startswith("Found 2 tools")
        assert server.seen_auth and set(server.seen_auth) == {""}     # no token invented or sent
    finally:
        server.stop()
