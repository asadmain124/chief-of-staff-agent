"""Role A cannot read role B's data. Written before any feature that touches data."""
import sys

import pytest

from chief_of_staff.approvals import Gate, GateError
from chief_of_staff.audit import AuditLog
from chief_of_staff.store import IsolationError, MemoryStore


def test_path_escape_is_blocked(pipe):
    ceo, board = pipe.ctx("company-ceo"), pipe.ctx("board-member")
    board.write_json("inbox.json", [{"secret": "board only"}])
    for attempt in ("../board-member/inbox.json", "../../data/board-member/inbox.json", str(board.path("inbox.json"))):
        with pytest.raises(IsolationError):
            ceo.read_json(attempt, None)
    assert ceo.read_json("inbox.json", []) == []


def test_memory_namespace_is_enforced(pipe):
    ceo, board = pipe.ctx("company-ceo"), pipe.ctx("board-member")
    MemoryStore(board).add("board-member", "chair prefers calls")
    with pytest.raises(IsolationError):
        MemoryStore(ceo).search("board-member")
    with pytest.raises(IsolationError):
        MemoryStore(ceo).add("board-member", "x")
    assert MemoryStore(ceo).search("company-ceo") == []


def test_proposals_and_audit_are_per_role(pipe, registry):
    board_gate = Gate(pipe.ctx("board-member"), registry)
    p = board_gate.propose("email.send", {"subject": "Minutes", "body": "Approved."})
    ceo_gate = Gate(pipe.ctx("company-ceo"), registry)
    assert ceo_gate.list() == []
    with pytest.raises(GateError):
        ceo_gate.decide(p["id"], "approve", "asad")
    assert AuditLog(pipe.ctx("company-ceo")).records() == []
    assert all(r["role_id"] == "board-member" for r in AuditLog(pipe.ctx("board-member")).records())


@pytest.mark.skipif(sys.platform == "win32", reason="Windows uses ACLs, not mode bits")
def test_data_directories_are_private(pipe):
    assert (pipe.ctx("personal").root.stat().st_mode & 0o777) == 0o700
