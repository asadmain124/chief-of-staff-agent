# Chief of Staff

One AI chief of staff for someone who holds several roles. Each role is sealed: its own accounts,
memory, drafts, approvals and audit log. Nothing crosses between roles unless you allow it.

This repo is the governance layer. The agent engine is [Hermes Agent](https://github.com/NousResearch/hermes-agent),
used as a pinned dependency with one profile per role.

## Try it (2 minutes)

```bash
pip install -e '.[dev]'
cos validate
cos ingest tests/fixtures/seed_emails.json     # routes 50 sample emails into 3 roles
cos review list                                # items the router would not decide alone
cos approvals list --role company-ceo          # drafts waiting for you
cos brief --date 2026-11-20                    # writes briefs/*.md
cos audit verify --role company-ceo
pytest -q
```

## Where things are

- `docs/BUILD_BRIEF.md`: the spec
- `docs/plan.md`: plan, status per phase, open decisions
- `docs/oss-landscape.md`: similar open-source projects and what we take from each
- `docs/phase0-runbook.md`: connecting your own accounts through Hermes
- `roles/*.yaml`: role profiles; `schemas/role.schema.json`: their schema
- `THIRD_PARTY_LICENSES.md`: every dependency and its license
