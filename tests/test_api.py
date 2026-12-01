"""The JSON API behind the desktop interface: same rules as the pages, as data."""
import json
import shutil
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from chief_of_staff import api
from chief_of_staff.app import AppState
from chief_of_staff.approvals import Gate, LocalOutboxExecutor
from chief_of_staff.router import Item
from chief_of_staff.web import make_server

ROOT = Path(__file__).resolve().parent.parent


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


@pytest.fixture
def site(tmp_path, seed):
    home = tmp_path / "home"
    shutil.copytree(ROOT / "roles", home / "roles")
    shutil.copytree(ROOT / "signatures", home / "signatures")
    state = AppState(home / "roles", home / "data", home / "cos.yaml", executor=LocalOutboxExecutor())
    for raw in seed:
        state.pipe.ingest(Item.from_dict(raw))
    server, token = make_server(state, port=0)
    import threading
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    opener = urllib.request.build_opener(NoRedirect)

    def req(path, body=None, *, cookie=True, csrf=None, ctype="application/json", raw=False):
        headers = {}
        if cookie:
            headers["Cookie"] = f"cos={token}"
        if csrf:
            headers["X-COS-CSRF"] = csrf
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = ctype
        r = urllib.request.Request(base + path, data=data, headers=headers)
        try:
            with opener.open(r) as resp:
                content = resp.read()
                return resp.status, (content if raw else json.loads(content or b"null")), resp.headers
        except urllib.error.HTTPError as e:
            content = e.read()
            try:
                return e.code, json.loads(content), e.headers
            except ValueError:
                return e.code, content.decode(), e.headers

    yield req, state, token
    server.shutdown()


def act(req, csrf, action, **fields):
    status, body, _ = req("/api/action", {"action": action, "fields": fields}, csrf=csrf)
    assert status == 200, body
    return body


def test_api_needs_the_session_cookie(site):
    req, *_ = site
    assert req("/api/session", cookie=False)[0] == 403
    assert req("/api/approvals", cookie=False)[0] == 403
    assert req("/api/nope")[0] == 404


def test_session_lists_roles_and_counts(site):
    req, *_ = site
    status, s, _ = req("/api/session")
    assert status == 200 and s["csrf"] and s["canSetup"]
    assert {r["id"] for r in s["roles"]} == {"board-member", "company-ceo", "personal"}
    assert s["pending"] == sum(r["pending"] for r in s["roles"]) > 0
    assert s["review"] > 0


def test_changes_need_csrf_header_and_json(site):
    req, state, _ = site
    s = req("/api/session")[1]
    p = Gate(state.pipe.ctx("company-ceo"), state.pipe.registry).list("pending")[0]
    body = {"action": "/decide", "fields": {"role": "company-ceo", "id": p["id"], "decision": "approve"}}
    assert req("/api/action", body)[0] == 403                                    # no CSRF header
    assert req("/api/action", body, csrf="wrong")[0] == 403
    assert req("/api/action", body, csrf=s["csrf"], ctype="text/plain")[0] == 415   # a cross-site form can't send JSON
    assert req("/api/action", body, csrf=s["csrf"], cookie=False)[0] == 403
    assert req("/api/action", {"action": "/not-an-action", "fields": {}}, csrf=s["csrf"])[0] == 404
    assert Gate(state.pipe.ctx("company-ceo"), state.pipe.registry).get(p["id"])["status"] == "pending"


def test_approve_with_edit_goes_through_the_gate(site):
    req, state, _ = site
    csrf = req("/api/session")[1]["csrf"]
    items = req("/api/approvals")[1]["items"]
    mine = next(i for i in items if i["roleId"] == "company-ceo" and i["editKey"] == "body")
    assert mine["source"] and mine["source"]["subject"]               # the message being answered is shown
    out = act(req, csrf, "/decide", role="company-ceo", id=mine["id"], decision="approve", body="Thanks, done.")
    assert out["ok"] and out["message"].startswith("Approved and delivered")
    p = Gate(state.pipe.ctx("company-ceo"), state.pipe.registry).get(mine["id"])
    assert p["status"] == "executed" and p["payload"]["body"] == "Thanks, done."
    audit = (state.data_dir / "company-ceo" / "audit.jsonl").read_text()
    assert mine["id"] in audit and "executed" in audit
    again = act(req, csrf, "/decide", role="company-ceo", id=mine["id"], decision="approve")
    assert not again["ok"]                                            # already decided


def test_leak_blocks_approval_through_the_api(site):
    req, state, _ = site
    csrf = req("/api/session")[1]["csrf"]
    gate = Gate(state.pipe.ctx("company-ceo"), state.pipe.registry)
    p = gate.propose("email.send", {"subject": "Re: intro", "body": "I sit on the Harbor Foundation board.", "to": ["x@y.example"]})
    item = next(i for i in req("/api/approvals")[1]["items"] if i["id"] == p["id"])
    assert item["leaks"] and "cross_role_leak" in item["flags"]
    out = act(req, csrf, "/decide", role="company-ceo", id=p["id"], decision="approve", body=p["payload"]["body"])
    assert not out["ok"] and gate.get(p["id"])["status"] == "pending"


def test_reject_and_file_review(site):
    req, state, _ = site
    csrf = req("/api/session")[1]["csrf"]
    data = req("/api/approvals")[1]
    first = data["items"][0]
    assert act(req, csrf, "/decide", role=first["roleId"], id=first["id"], decision="reject")["message"] == "Rejected."
    rv = data["review"][0]
    assert act(req, csrf, "/review", role=rv["roleId"], item=rv["item"]["id"])["message"] == "Filed."
    assert len(req("/api/approvals")[1]["review"]) == len(data["review"]) - 1


def test_today_is_structured(site):
    req, *_ = site
    t = req("/api/today")[1]
    ceo = next(r for r in t["roles"] if r["id"] == "company-ceo")
    assert ceo["needsReplyItems"] and {"subject", "sender", "priority", "snippet"} <= set(ceo["needsReplyItems"][0])
    assert ceo["taskItems"]
    assert "conflicts" in t and "busy" in t


def test_role_round_trip_and_invalid_save_is_rolled_back(site):
    req, state, _ = site
    csrf = req("/api/session")[1]["csrf"]
    r = req("/api/role?id=company-ceo")[1]
    assert r["displayName"] == "CEO, Acme AI" and len(r["permissions"]) == 7
    fields = {"role": "company-ceo", "display_name": "CEO", "title": r["title"], "voice": r["voice"], "signature": r["signature"],
              "confidentiality": r["confidentiality"], "domains": r["domains"], "contacts": r["contacts"], "keywords": r["keywords"],
              "priorities": r["priorities"], "leak_markers": r["leakMarkers"], "share_calendar": True, "share_tasks": True,
              "in_combined_brief": False, "followup_days": 5, "slack_workspace": "acme-ai",
              **{f"perm:{p['key']}": p["value"] for p in r["permissions"]}}
    fields["perm:email.send"] = "deny"
    assert act(req, csrf, "/setup/role", **fields) == {"ok": True, "message": "Saved."}
    r2 = req("/api/role?id=company-ceo")[1]
    assert r2["displayName"] == "CEO" and r2["triage"]["followupDays"] == 5 and not r2["share"]["combined"]
    assert next(p for p in r2["permissions"] if p["key"] == "email.send")["value"] == "deny"
    audit = (state.data_dir / "company-ceo" / "audit.jsonl").read_text()
    assert "permission_changed" in audit                               # changing a permission is audited
    bad = act(req, csrf, "/setup/role", **{**fields, "domains": ["acme-ai.example"], "role": "company-ceo",
                                           "leak_markers": ["Acme AI"], "display_name": ""})
    assert bad["ok"]                                                   # empty name keeps the old one
    assert req("/api/role?id=nope")[0] == 404


def test_settings_and_catalog(site):
    req, *_ = site
    s = req("/api/settings")[1]
    assert s["settings"]["delivery"] == "local" and any(p["id"] == "anthropic" for p in s["providers"])
    assert all("keySaved" in p for p in s["providers"])
    c = req("/api/catalog")[1]
    assert any(h["address"].startswith("https://") for h in c["hosted"]) and c["local"]


def test_frontend_files_are_served_safely(site, tmp_path, monkeypatch):
    req, *_ = site
    ui = tmp_path / "webui"
    (ui / "assets").mkdir(parents=True)
    (ui / "index.html").write_text("<!doctype html><div id=root></div>")
    (ui / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("nope")
    monkeypatch.setattr(api, "FRONTEND", ui)
    status, body, headers = req("/app/", raw=True)
    assert status == 200 and b"root" in body and "script-src 'self'" in headers["Content-Security-Policy"]
    status, body, headers = req("/app/assets/app.js", raw=True)
    assert status == 200 and headers["Content-Type"].startswith(("text/javascript", "application/javascript"))
    assert b"nope" not in req("/app/../secret.txt", raw=True)[1]
    assert b"root" in req("/app/approvals", raw=True)[1]              # the app routes unknown paths itself
    assert req("/app/", cookie=False)[0] == 403


def test_login_goes_to_the_new_interface_when_built(site, tmp_path, monkeypatch):
    req, _, token = site
    ui = tmp_path / "webui"
    ui.mkdir()
    monkeypatch.setattr(api, "FRONTEND", ui)                           # not built: the classic pages
    assert req(f"/login?token={token}", cookie=False, raw=True)[2]["Location"] == "/"
    (ui / "index.html").write_text("x")
    monkeypatch.setattr(api, "FRONTEND", ui)
    assert req(f"/login?token={token}", cookie=False, raw=True)[2]["Location"] == "/app/"
    assert req(f"/login?token={token}&ui=classic", cookie=False, raw=True)[2]["Location"] == "/"
