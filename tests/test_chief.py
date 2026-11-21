from chief_of_staff.chief import combined_brief, conflicts, export_share_out, propose_slots, role_brief
from chief_of_staff.hermes import write_profiles

DAY = "2026-11-23"


def _seed_calendars(pipe):
    pipe.ctx("company-ceo").write_json("calendar.json", [
        {"start": f"{DAY}T09:00:00+00:00", "end": f"{DAY}T10:00:00+00:00", "title": "Investor call"}])
    pipe.ctx("board-member").write_json("calendar.json", [
        {"start": f"{DAY}T09:30:00+00:00", "end": f"{DAY}T11:00:00+00:00", "title": "CEO termination vote"}])
    pipe.ctx("board-member").write_json("tasks.json", [{"title": "Review severance terms", "done": False}])
    pipe.ctx("personal").write_json("calendar.json", [
        {"start": f"{DAY}T12:00:00+00:00", "end": f"{DAY}T13:00:00+00:00", "title": "Dentist"}])
    pipe.ctx("company-ceo").write_json("tasks.json", [{"title": "Send data room link", "done": False}])
    return [export_share_out(pipe.ctx(r.id)) for r in pipe.registry]


def test_share_out_exports_only_what_the_role_allows(pipe):
    exports = {e["role_id"]: e for e in _seed_calendars(pipe)}
    assert exports["board-member"]["busy"] == [{"start": f"{DAY}T09:30:00+00:00", "end": f"{DAY}T11:00:00+00:00"}]
    assert exports["board-member"]["tasks"] == [] and exports["board-member"]["counts"] == {}
    assert exports["company-ceo"]["tasks"] == ["Send data room link"]
    assert "title" not in str(exports)


def test_conflicts_and_slots_never_collide(pipe):
    exports = _seed_calendars(pipe)
    found = conflicts(exports)
    assert len(found) == 1 and found[0]["roles"] == ["board-member", "company-ceo"]
    slots = propose_slots(exports, DAY, duration_min=60, count=4)
    assert [s["start"][11:16] for s in slots] == ["11:00", "13:00", "14:00", "15:00"]
    busy = [b for e in exports for b in e["busy"]]
    assert all(not (s["start"] < b["end"] and s["end"] > b["start"]) for s in slots for b in busy)


def test_combined_brief_contains_no_confidential_or_personal_content(pipe, registry):
    exports = _seed_calendars(pipe)
    text = combined_brief(exports, {r.id: r.display_name for r in registry}, DAY)
    for secret in ("termination", "severance", "Dentist", "Personal", "Investor call"):
        assert secret not in text
    assert "09:30–10:00" in text and "Send data room link" in text
    own = role_brief(pipe.ctx("board-member"), DAY)
    assert "CEO termination vote" in own       # the role's own brief has its own detail


def test_hermes_profiles_are_generated_without_secrets(registry, tmp_path):
    dirs = write_profiles(registry, tmp_path, only=["company-ceo", "personal"], direct=True)
    assert sorted(d.name for d in dirs) == ["company-ceo", "personal"]
    ceo, personal = (tmp_path / "company-ceo/config.yaml").read_text(), (tmp_path / "personal/config.yaml").read_text()
    assert "alex@acme-ai.example" in ceo and "homemail" not in ceo
    assert "${GOOGLE_OAUTH_CLIENT_SECRET}" in ceo
    assert "credentials/company-ceo" in ceo and "credentials/personal" in personal
