# Chief of Staff

One AI chief of staff for someone who holds several roles. Each role is sealed: its own accounts,
memory, drafts, approvals and audit log. Nothing crosses between roles unless you allow it.

This repo is the governance layer. The agent engine is [Hermes Agent](https://github.com/NousResearch/hermes-agent),
used as a pinned dependency with one profile per role.

## Install

Runs locally on Mac and Windows as a desktop app in its own window. Download the `.dmg` (Mac) or the
installer `.exe` (Windows) from the **Releases** page and open it: the engine and every library are inside.
Build it yourself with `packaging/build-mac.sh` or `packaging/build-windows.ps1`. Details: `docs/install.md`.

You bring your own AI model: Anthropic, OpenAI, Gemini, any OpenAI-compatible service, or a local
model. Keys go into your system keychain.

## Try it as a developer (5 minutes, no accounts needed)

```bash
pip install -e '.[dev]'
pytest -q
cos ingest tests/fixtures/seed_emails.json     # routes 50 sample emails into 3 roles
cos app                                        # opens Today, Approvals and Setup in your browser (--window for the desktop window)
```

## Where things are

- `docs/install.md`: install on Mac or Windows, bring your own model
- `frontend/`: the interface (React + TypeScript), served by the engine at `/app/`
- `packaging/brand/`: the logo (geometry in `mark.py`, SVGs, logo sheet, design notes)
- `desktop/`: the Electron shell; `packaging/`: engine recipe, icons and build scripts
- `docs/setup.md`: connect your own accounts, go live in draft mode, hosted mode
- `docs/plan.md`: architecture, status per phase, known limits, open decisions
- `docs/oss-landscape.md`: similar open-source projects and what we take from each
- `docs/BUILD_BRIEF.md`: the spec
- `docs/distribution-gates.md`: Google and Microsoft verification checklists
- `roles/*.yaml`: role profiles; `schemas/role.schema.json`: their schema
- `THIRD_PARTY_LICENSES.md`: every dependency and its license
