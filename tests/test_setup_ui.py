"""Everything is set up through the interface: roles, permissions, tokens, other apps, meeting notes."""
import re
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest
import yaml

from chief_of_staff import paths
from chief_of_staff.app import AppState
from chief_of_staff.audit import AuditLog
from chief_of_staff.web import make_server

FAKE = str(Path(__file__).parent / "fake_mcp.py")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


@pytest.fixture
def ui(tmp_path, monkeypatch):
    vault = {}
    for mod in ("web", "setup_ui"):
        monkeypatch.setattr(f"chief_of_staff.{mod}.set_secret", vault.__setitem__)
        monkeypatch.setattr(f"chief_of_staff.{mod}.has_secret", vault.__contains__)
    monkeypatch.setattr("chief_of_staff.apps.get_secret", lambda n: vault[n])
    home = paths.ensure_home(tmp_path / "home")
    state = AppState(home / "roles", home / "data", home / "cos.yaml")
    server, token = make_server(state, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base, opener = f"http://127.0.0.1:{server.server_address[1]}", urllib.request.build_opener(NoRedirect)

    def req(path, data=None):
        r = urllib.request.Request(base + path, data=urllib.parse.urlencode(data).encode() if data else None,
                                   headers={"Cookie": f"cos={token}"})
        try:
            with opener.open(r) as resp:
                return resp.status, resp.read().decode(), resp.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(), e.headers
    csrf = re.search(r"name=csrf value='([^']+)'", req("/setup")[1]).group(1)

    def post(path, **f):
        status, _, headers = req(path, {"csrf": csrf, **f})
        return urllib.parse.unquote(headers.get("Location", "").partition("m=")[2])
    post("/setup/account", address="sam@accel.example", provider="google", kind="work", name="Sam")
    post("/setup/account", address="sam@harbor.example", provider="microsoft", kind="board", name="Sam")
    yield state, req, post, vault, home
    server.shutdown()


ROLE_FORM = dict(role="accel-work", display_name="CEO, Accel", title="CEO", voice="brief and warm", signature="Sam\nCEO, Accel",
                 confidentiality="internal", domains="accel.example", contacts="dana@vc.example, lee@accel.example",
                 keywords="Copilot", priorities="investors, hiring", leak_markers="Accel", share_calendar="1",
                 in_combined_brief="1", followup_days="5", **{"archive:newsletter": "1", "perm:email.send": "approve",
                 "perm:calendar.create_hold": "auto", "perm:email.organize": "approve", "perm:calendar.accept": "approve",
                 "perm:chat.post": "approve", "perm:tasks.create": "approve", "perm:app.write": "approve"},
                 slack_workspace="accel", slack_channels="C0123456789, D0123456789", slack_user_id="U0123456789",
                 slack_token="xoxp-secret", clickup_list_id="901", clickup_token="")


def test_role_is_edited_entirely_in_the_interface(ui):
    state, req, post, vault, home = ui
    assert "Who you are in this role" in req("/setup/role?id=accel-work")[1]
    assert post("/setup/role", **ROLE_FORM) == "Saved."
    role = state.pipe.registry.get("accel-work")
    assert role.display_name == "CEO, Accel" and role.contacts == ["dana@vc.example", "lee@accel.example"]
    assert role.signature == "Sam\nCEO, Accel" and role.permission("calendar.create_hold") == "auto"
    assert role.share_out == {"calendar": "free_busy", "tasks": "none", "in_combined_brief": True}
    assert role.raw["triage"] == {"archive": ["newsletter"], "followup_days": 5}
    assert role.raw["accounts"]["chat"] == [{"provider": "slack", "workspace": "accel",
                                             "channels": ["C0123456789", "D0123456789"], "user_id": "U0123456789"}]
    assert role.raw["tasks"] == {"provider": "clickup", "list_id": "901"}
    assert vault == {"slack-token-accel-work": "xoxp-secret"}                 # empty ClickUp token field keeps what was saved
    assert "xoxp-secret" not in (home / "roles" / "accel-work.yaml").read_text() and "xoxp-secret" not in req("/setup/role?id=accel-work")[1]
    events = [(r["event"], r["detail"]) for r in AuditLog(state.pipe.ctx("accel-work")).records()]
    assert events == [("permission_changed", "calendar.create_hold: approve -> auto")]


def test_an_invalid_change_is_rejected_and_the_old_role_kept(ui):
    state, req, post, vault, home = ui
    before = (home / "roles" / "accel-work.yaml").read_text()
    msg = post("/setup/role", **{**ROLE_FORM, "domains": "harbor.example"})   # already belongs to the board role
    assert msg.startswith("Not saved.") and "claimed by both" in msg
    assert (home / "roles" / "accel-work.yaml").read_text() == before and len(state.pipe.registry) == 2
    assert post("/setup/role", **{**ROLE_FORM, "slack_channels": "general"}).startswith("Not saved.")
    assert post("/setup/role", **{**ROLE_FORM, "role": "../../etc"}) == "unknown role"


def test_connect_another_app_find_its_tools_and_choose(ui, tmp_path):
    state, req, post, vault, home = ui
    cmd = f'"{sys.executable}" "{FAKE}" app any "{tmp_path / "a.log"}"'
    msg = post("/setup/app", role="accel-work", app_name="Notes", app_command=cmd, app_env="NOTES_TOKEN", app_token="tok-123")
    assert msg.startswith("App 'notes' saved")
    app = state.pipe.registry.get("accel-work").raw["apps"][0]
    assert app["secrets"] == {"NOTES_TOKEN": "app-accel-work-notes"} and vault["app-accel-work-notes"] == "tok-123"
    assert app["read_tools"] == [] and app["write_tools"] == []               # new apps start with everything blocked
    assert post("/setup/app/tools", role="accel-work", app="notes") == "Found 3 tools. Choose what each may do, then save."
    assert "delete_page" in req("/setup/role?id=accel-work")[1]
    post("/setup/app/choose", role="accel-work", app="notes", **{"tool:search_pages": "read", "tool:create_page": "write",
                                                               "tool:delete_page": "blocked", "tool:invented": "read"})
    app = state.pipe.registry.get("accel-work").raw["apps"][0]
    assert (app["read_tools"], app["write_tools"]) == (["search_pages"], ["create_page"])
    assert post("/setup/app", role="accel-work", app_name="bad", app_command="definitely-not-installed-xyz") .startswith("App 'bad' saved")
    assert "not installed" in post("/setup/app/tools", role="accel-work", app="bad")
    post("/setup/app/remove", role="accel-work", app="bad")
    assert [a["name"] for a in state.pipe.registry.get("accel-work").raw["apps"]] == ["notes"]


def test_remove_role_needs_confirmation_and_keeps_its_data(ui):
    state, req, post, vault, home = ui
    state.pipe.ctx("harbor-board").write_json("inbox.json", [])
    assert post("/setup/role/remove", role="harbor-board") == "Tick the box to confirm."
    assert len(state.pipe.registry) == 2
    post("/setup/role/remove", role="harbor-board", confirm="1")
    assert state.pipe.registry.ids() == ["accel-work"]
    assert (home / "roles" / "harbor-board.yaml.removed").exists() and (home / "data" / "harbor-board" / "inbox.json").exists()


def test_meeting_notes_and_check_interval_from_the_pages(ui):
    state, req, post, vault, home = ui
    msg = post("/notes", role="accel-work", title="Pricing", text="Decision: go annual\nAction: Sam to email the board")
    assert msg == "Found 1 action items and 1 decisions."
    assert state.pipe.ctx("accel-work").read_json("tasks.json", [])[0]["title"] == "Sam to email the board"
    post("/setup/delivery", delivery="drafts", sync_minutes="30")
    assert (state.settings["delivery"], state.settings["sync_minutes"]) == ("drafts", 30)
    assert yaml.safe_load((home / "cos.yaml").read_text())["sync_minutes"] == 30
