import csv
import io
import json

import pytest

from chief_of_staff.approvals import Gate, GateError, LocalOutboxExecutor
from chief_of_staff.audit import AuditLog

DRAFT = {"subject": "Re: Pilot renewal", "body": "Happy to share pricing."}


def test_nothing_executes_without_an_approval_record(pipe, registry):
    gate = Gate(pipe.ctx("company-ceo"), registry)
    p = gate.propose("email.send", DRAFT, source_item="seed-004")
    assert p["status"] == "pending"
    with pytest.raises(GateError, match="no approval record"):
        gate.execute(p["id"], LocalOutboxExecutor())
    with pytest.raises(GateError, match="human approver"):
        gate.decide(p["id"], "approve", "agent")
    gate.decide(p["id"], "approve", "asad")
    assert gate.execute(p["id"], LocalOutboxExecutor()) == "outbox:1"
    with pytest.raises(GateError):
        gate.execute(p["id"], LocalOutboxExecutor())  # cannot run twice


def test_auto_deny_and_reject(pipe, registry):
    gate = Gate(pipe.ctx("company-ceo"), registry)
    hold = gate.propose("calendar.create_hold", {"title": "Focus time"})
    assert (hold["status"], hold["approver"]) == ("approved", "policy:auto")   # this role set it to auto
    assert gate.propose("payments.send", {"title": "x"})["status"] == "rejected"  # unknown action: deny
    board = Gate(pipe.ctx("board-member"), registry)
    assert board.propose("calendar.create_hold", {"title": "Hold"})["status"] == "pending"
    p = board.propose("email.send", DRAFT)
    assert board.decide(p["id"], "reject", "asad")["status"] == "rejected"


def test_cross_role_leak_blocks_approval_until_edited(pipe, registry):
    gate = Gate(pipe.ctx("company-ceo"), registry)
    p = gate.propose("email.send", {"subject": "Re: Intro", "body": "I also sit on the Harbor Foundation board."})
    assert "cross_role_leak" in p["flags"] and p["leaks"][0]["role_id"] == "board-member"
    with pytest.raises(GateError, match="another role's content"):
        gate.decide(p["id"], "approve", "asad")
    fixed = gate.decide(p["id"], "edit", "asad", edited_payload={"subject": "Re: Intro", "body": "Happy to connect."})
    assert fixed["status"] == "approved" and fixed["flags"] == []


def test_flagged_proposal_is_never_auto_approved(pipe, registry):
    gate = Gate(pipe.ctx("company-ceo"), registry)
    p = gate.propose("calendar.create_hold", {"title": "Hold"}, flags=["bulk-exfiltration"])
    assert p["status"] == "pending"


def test_audit_log_is_chained_and_exports(pipe, registry):
    ctx = pipe.ctx("company-ceo")
    gate = Gate(ctx, registry)
    p = gate.propose("email.send", DRAFT, source_item="seed-004")
    gate.decide(p["id"], "approve", "asad")
    gate.execute(p["id"], LocalOutboxExecutor())
    log = AuditLog(ctx)
    recs = log.records()
    assert [r["event"] for r in recs] == ["proposed", "approved", "executed"]
    assert all(r["role_id"] == "company-ceo" and r["source_item"] == "seed-004" and r["ts"] for r in recs)
    assert recs[1]["approver"] == "asad"
    assert "Happy to share pricing" not in ctx.path("audit.jsonl").read_text()   # hashes, not content
    assert log.verify() == (True, "ok")
    assert len(json.loads(log.export("json"))) == 3
    assert len(list(csv.DictReader(io.StringIO(log.export("csv"))))) == 3

    lines = ctx.path("audit.jsonl").read_text().splitlines()
    tampered = json.loads(lines[1]) | {"approver": "mallory"}
    ctx.path("audit.jsonl").write_text("\n".join([lines[0], json.dumps(tampered), lines[2]]) + "\n")
    assert log.verify()[0] is False
