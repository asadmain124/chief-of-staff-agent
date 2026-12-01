import shutil

import pytest

from chief_of_staff.roles import RoleConfigError, load_roles
from conftest import ROOT


def _copy(tmp_path):
    shutil.copytree(ROOT / "roles", tmp_path / "roles")
    shutil.copytree(ROOT / "signatures", tmp_path / "signatures")
    return tmp_path / "roles"


def test_three_example_profiles_load(registry):
    assert sorted(registry.ids()) == ["board-member", "company-ceo", "personal"]
    board = registry.get("board-member")
    assert board.confidentiality == "board_confidential"
    assert board.share_out == {"calendar": "free_busy", "tasks": "none", "in_combined_brief": True}
    assert registry.get("personal").share_out["in_combined_brief"] is False


def test_permissions_default_to_approve(registry):
    personal = registry.get("personal")
    assert personal.permission("chat.post") == "approve"      # not listed in the profile
    assert personal.permission("payments.send") == "deny"     # unknown action


@pytest.mark.parametrize("bad", [
    "permissions:\n  email.send: yolo",          # invalid permission value
    "confidentiality: public",                   # invalid enum
    "surprise: true",                            # unknown key
])
def test_invalid_profile_refuses_to_start(tmp_path, bad):
    roles = _copy(tmp_path)
    key = bad.split(":")[0]
    text = (roles / "personal.yaml").read_text()
    lines, skip = [], False
    for line in text.splitlines():
        if line.startswith(key + ":"):
            skip = True
            continue
        if skip and line.startswith(" "):
            continue
        skip = False
        lines.append(line)
    (roles / "personal.yaml").write_text("\n".join(lines) + "\n" + bad + "\n")
    with pytest.raises(RoleConfigError):
        load_roles(roles)


def test_shared_account_between_roles_refuses_to_start(tmp_path):
    roles = _copy(tmp_path)
    text = (roles / "personal.yaml").read_text().replace("alex.rivera@homemail.example", "alex@acme-ai.example")
    (roles / "personal.yaml").write_text(text)
    with pytest.raises(RoleConfigError, match="claimed by both"):
        load_roles(roles)
