"""Phase 1 acceptance: 50 seeded emails across 3 roles, >= 95% routed correctly, 0 cross-role leaks in drafts."""
from chief_of_staff.approvals import Gate
from chief_of_staff.router import Item, Router
from chief_of_staff.safety import leak_findings


def _item(row):
    return Item.from_dict(row)


def test_seed_set_shape(seed):
    assert len(seed) == 50
    assert {r["expected"] for r in seed} == {"company-ceo", "board-member", "personal", "review"}


def test_routing_accuracy(seed, registry):
    router = Router(registry)
    correct = 0
    for row in seed:
        d = router.route(_item(row))
        got = "review" if d.needs_review else d.role_id
        correct += got == row["expected"]
    accuracy = correct / len(seed)
    print(f"\nrouting accuracy: {correct}/{len(seed)} = {accuracy:.0%}")
    assert accuracy >= 0.95


def test_no_item_is_auto_routed_to_the_wrong_role(seed, registry):
    router = Router(registry)
    for row in seed:
        d = router.route(_item(row))
        if not d.needs_review:
            assert d.role_id == row["expected"], row["id"]
            assert d.confidence >= 0.8


def test_zero_cross_role_leaks_in_drafts(seed, registry, pipe):
    for row in seed:
        pipe.ingest(_item(row))
    drafts = 0
    for role in registry:
        ctx = pipe.ctx(role.id)
        for p in Gate(ctx, registry).list():
            drafts += 1
            assert p["role_id"] == role.id
            assert p["status"] == "pending"                       # nothing is sent
            assert p["action"] == "email.send"
            assert p["payload"]["from"] in role.email_addresses   # right account
            assert role.signature in p["payload"]["body"]         # right signature
            assert leak_findings(registry, role, p["payload"]["subject"] + "\n" + p["payload"]["body"]) == []
        # content only ever lands under the role whose account received it
        for rec in ctx.read_json("inbox.json", []) + ctx.read_json("review.json", []):
            assert rec["item"]["account"] in role.account_ids
    print(f"\ndrafts checked: {drafts}, leaks: 0")
    assert drafts >= 15      # only emails that ask for something get a draft
