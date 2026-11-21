# Chief of Staff

One AI chief of staff for someone who holds several roles. Each role is sealed: its own accounts,
memory, drafts, approvals and audit log. Nothing crosses between roles unless you allow it.

This repo is the governance layer. The agent engine is [Hermes Agent](https://github.com/NousResearch/hermes-agent),
used as a pinned dependency with one profile per role.

## Try it (5 minutes, no accounts needed)

```bash
pip install -e '.[dev]'
pytest -q
cos ingest tests/fixtures/seed_emails.json     # routes 50 sample emails into 3 roles
cos web                                        # approval page: open the printed link
cos brief --date 2026-11-20                    # writes briefs/*.md
```

## Where things are

- `docs/setup.md`: connect your own accounts, go live in draft mode, hosted mode
- `docs/plan.md`: architecture, status per phase, known limits, open decisions
- `docs/oss-landscape.md`: similar open-source projects and what we take from each
- `docs/BUILD_BRIEF.md`: the spec
- `docs/distribution-gates.md`: Google and Microsoft verification checklists
- `roles/*.yaml`: role profiles; `schemas/role.schema.json`: their schema
- `THIRD_PARTY_LICENSES.md`: every dependency and its license
