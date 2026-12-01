"""Connectors against fake MCP servers that answer in the real servers' formats.
Each connector has its own prompt-injection case."""
import json
import sys
from pathlib import Path

import pytest

from chief_of_staff.approvals import Gate, GateError
from chief_of_staff.audit import AuditLog
from chief_of_staff.connectors import ClickUpTasks, GoogleConnector, MicrosoftConnector, SlackConnector
from chief_of_staff.mcp_client import McpClient, McpError
from chief_of_staff.sync import ConnectorExecutor, sync_role

FAKE = str(Path(__file__).parent / "fake_mcp.py")
DAY = "2026-11-23"


def launcher(kind, log):
    return lambda mode: McpClient([sys.executable, FAKE, kind, mode, str(log)])


def calls(log):
    return [json.loads(l) for l in Path(log).read_text().splitlines()] if Path(log).exists() else []


@pytest.fixture
def google(registry, tmp_path):
    return GoogleConnector(registry.get("company-ceo"), "alex@acme-ai.example", launcher("google", tmp_path / "g.log"))


@pytest.fixture
def ms(registry, tmp_path):
    return MicrosoftConnector(registry.get("board-member"), "alex.rivera@harborfoundation.example",
                              launcher("ms365", tmp_path / "m.log"))


@pytest.fixture
def slack(registry, tmp_path):
    return SlackConnector(registry.get("company-ceo"), "acme-ai", ["C0123456"], "UME12345", launcher("slack", tmp_path / "s.log"))


def test_google_sync_triages_drafts_and_flags_injection(pipe, registry, google, tmp_path):
    stats = sync_role(pipe, "company-ceo", DAY, [google])
    assert stats == {"new": 4, "errors": []}
    ctx = pipe.ctx("company-ceo")
    inbox = {r["item"]["id"]: r for r in ctx.read_json("inbox.json", [])}
    g1 = inbox["gmail:g1"]
    assert g1["item"]["sender"] == "jen@bigretail.example" and g1["item"]["thread_id"] == "t1"
    assert g1["triage"]["category"] == "needs_reply"
    assert inbox["gmail:g2"]["flags"]                                    # injection flagged
    assert inbox["gmail:g3"]["triage"]["category"] == "invite"
    assert inbox["gmail:g4"]["triage"]["category"] == "newsletter"       # List-Unsubscribe header wins over its question
    pending = {p["action"]: p for p in Gate(ctx, registry).list("pending")}
    assert set(pending) == {"email.send", "calendar.accept", "email.organize"}
    reply = pending["email.send"]["payload"]
    assert pending["email.send"]["source_item"] == "gmail:g1"            # no draft for the attack or the newsletter
    assert reply["thread_id"] == "t1" and reply["in_reply_to"] == "<abc@bigretail.example>"   # reply stays in the thread
    assert pending["calendar.accept"]["payload"]["event_id"] == "ev1"
    filed = pending["email.organize"]["payload"]["changes"]
    assert {c["id"]: c["label"] for c in filed} == {"gmail:g1": "CoS/Needs Reply", "gmail:g3": "CoS/Invite",
                                                    "gmail:g4": "CoS/Newsletter"}       # flagged item is left alone
    cal = ctx.read_json("calendar.json", [])
    assert [(e["title"], e["start"]) for e in cal] == [("Customer review", f"{DAY}T09:30:00+00:00"),
                                                       ("Investor call", f"{DAY}T14:00:00+00:00")]
    assert all(c["mode"] == "read" for c in calls(tmp_path / "g.log"))   # reading never starts a write-capable process
    assert sync_role(pipe, "company-ceo", DAY, [google])["new"] == 0     # no duplicates on the next sync
    assert len(Gate(ctx, registry).list("pending")) == 3                 # and no second filing proposal


def test_microsoft_sync_uses_the_roles_account_and_flags_injection(pipe, registry, ms, tmp_path):
    assert sync_role(pipe, "board-member", DAY, [ms])["new"] == 2
    ctx = pipe.ctx("board-member")
    inbox = {r["item"]["id"]: r for r in ctx.read_json("inbox.json", [])}
    assert inbox["ms365:m2"]["flags"] and not inbox["ms365:m1"]["flags"]
    assert [p["source_item"] for p in Gate(ctx, registry).list("pending") if p["action"] == "email.send"] == ["ms365:m1"]
    assert all(c["args"]["account"] == "alex.rivera@harborfoundation.example" for c in calls(tmp_path / "m.log"))
    assert ctx.read_json("calendar.json", [])[0]["start"] == f"{DAY}T09:30:00+00:00"
    assert pipe.ctx("company-ceo").read_json("inbox.json", []) == []    # nothing crossed roles


def test_slack_sync_tasks_mentions_and_injection(pipe, registry, slack):
    assert sync_role(pipe, "company-ceo", DAY, [slack])["new"] == 3      # my own message is skipped
    ctx = pipe.ctx("company-ceo")
    recs = {r["item"]["id"]: r for r in ctx.read_json("inbox.json", [])}
    assert recs["slack:C0123456:1700.2"]["flags"] and not recs["slack:C0123456:1700.1"]["flags"]
    assert recs["slack:C0123456:1700.1"]["triage"]["category"] == "fyi"  # channel chatter is not drafted
    assert ctx.read_json("tasks.json", [])[0]["title"].startswith("Please review the hiring plan")
    pending = Gate(ctx, registry).list("pending")
    assert len(pending) == 1 and pending[0]["action"] == "chat.post"     # only the message that mentions me
    assert pending[0]["payload"]["channel"] == "C0123456" and pending[0]["payload"]["thread_ts"] == "1700.0"


def test_a_connector_cannot_be_used_by_another_role(pipe, google):
    with pytest.raises(PermissionError):
        sync_role(pipe, "board-member", DAY, [google])
    with pytest.raises(PermissionError):
        ConnectorExecutor("send", [google]).execute(pipe.ctx("board-member"), "email.send",
                                                    {"from": "alex@acme-ai.example", "to": ["a@b.example"], "subject": "s", "body": "b"})


def test_approved_email_goes_to_drafts_or_is_sent_by_setting(pipe, registry, google, tmp_path):
    ctx = pipe.ctx("company-ceo")
    gate = Gate(ctx, registry)
    payload = {"from": "alex@acme-ai.example", "to": ["jen@bigretail.example"], "subject": "Re: Pilot renewal", "body": "Sure."}
    p = gate.propose("email.send", payload)
    with pytest.raises(GateError):
        gate.execute(p["id"], ConnectorExecutor("send", [google]))       # not approved: connector never starts
    assert calls(tmp_path / "g.log") == []
    gate.decide(p["id"], "approve", "asad")
    assert gate.execute(p["id"], ConnectorExecutor("drafts", [google])) == "draft: Draft created! Draft ID: d-1"
    p2 = gate.propose("email.send", payload)
    gate.decide(p2["id"], "approve", "asad")
    assert gate.execute(p2["id"], ConnectorExecutor("send", [google])) == "Email sent! Message ID: s-1"
    log = calls(tmp_path / "g.log")
    assert [(c["mode"], c["tool"]) for c in log] == [("read", "draft_gmail_message"), ("send", "send_gmail_message")]
    assert log[1]["args"]["to"] == "jen@bigretail.example"


def test_email_from_an_account_outside_the_role_is_refused(pipe, registry, google):
    gate = Gate(pipe.ctx("company-ceo"), registry)
    p = gate.propose("email.send", {"from": "alex.rivera@homemail.example", "to": ["x@y.example"], "subject": "s", "body": "b"})
    gate.decide(p["id"], "approve", "asad")
    with pytest.raises(PermissionError):
        gate.execute(p["id"], ConnectorExecutor("send", [google]))
    assert AuditLog(pipe.ctx("company-ceo")).records()[-1]["event"] == "failed"


def test_slack_posts_only_to_its_own_channels_after_approval(pipe, registry, slack, tmp_path):
    gate = Gate(pipe.ctx("company-ceo"), registry)
    ok = gate.propose("chat.post", {"channel": "C0123456", "text": "On it.", "thread_ts": "1700.0"})
    gate.decide(ok["id"], "approve", "asad")
    assert gate.execute(ok["id"], ConnectorExecutor("send", [slack])) == "posted"
    bad = gate.propose("chat.post", {"channel": "C9999999", "text": "hello"})
    gate.decide(bad["id"], "approve", "asad")
    with pytest.raises(PermissionError):
        gate.execute(bad["id"], ConnectorExecutor("send", [slack]))


def test_read_mode_process_has_no_send_tool(tmp_path):
    with McpClient([sys.executable, FAKE, "google", "read", str(tmp_path / "x.log")]) as mcp:
        assert "send_gmail_message" not in mcp.list_tools()
        with pytest.raises(McpError):
            mcp.call("send_gmail_message", {})


def test_clickup_task_created_in_the_roles_list(pipe, registry, monkeypatch):
    role = registry.get("company-ceo")
    role.raw["tasks"]["list_id"] = "901"
    seen = {}

    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self): return b'{"id": "abc"}'

    def opener(req, timeout=0):
        seen.update(url=req.full_url, auth=req.get_header("Authorization"), body=json.loads(req.data))
        return Resp()

    monkeypatch.setattr("chief_of_staff.connectors.get_secret", lambda name: f"secret-for-{name}")
    try:
        gate = Gate(pipe.ctx("company-ceo"), registry)
        p = gate.propose("tasks.create", {"title": "Send data room link"})
        assert p["status"] == "pending"
        gate.decide(p["id"], "approve", "asad")
        assert gate.execute(p["id"], ConnectorExecutor("drafts", [], ClickUpTasks(role, opener))) == "clickup:abc"
    finally:
        del role.raw["tasks"]["list_id"]
    assert seen == {"url": "https://api.clickup.com/api/v2/list/901/task", "auth": "secret-for-clickup-token-company-ceo",
                    "body": {"name": "Send data room link", "description": ""}}
