# Build plan and status

Updated 2026-11-21. Spec: `docs/BUILD_BRIEF.md`. Landscape: `docs/oss-landscape.md`.

## Status

| Phase | State | What exists | What is left |
| --- | --- | --- | --- |
| 0 Personal prototype | Tooling built, **not run** | Profile generator, setup script, runbook | You run it on your accounts for a week (needs your Google sign-in) |
| 1 Governance layer | **Built, tests pass** | Registry, router, approval queue (CLI), audit log, leak check, 50-email test | LLM drafter behind the `Drafter` interface; web approval page |
| 2 Multi-provider and calendar | Logic built, connectors not | Free/busy merge, slot proposals, injection test, local task extraction | Microsoft 365, Slack and ClickUp connectors |
| 3 Hosted beta | Not started | n/a | Containers, onboarding wizard, OAuth verification |

## How it fits together

```
connector (1 per account) -> Router -> role store (1 directory per role)
                                          |-> review queue   (confidence < 0.8 or conflicting signals)
                                          |-> injection flag (no proposals created)
                                          |-> Drafter -> Gate.propose -> approve / edit / reject -> execute
                                          |-> audit.jsonl    (append-only, hash-chained)
role store --export_share_out--> chief-of-staff layer -> conflicts, free slots, combined brief
```

| File | Job |
| --- | --- |
| `src/chief_of_staff/roles.py` | Loads and validates `roles/*.yaml`; refuses to start on any error |
| `src/chief_of_staff/store.py` | `RoleContext`: the only way to reach a role's data |
| `src/chief_of_staff/router.py` | account -> domain -> contact -> keyword, with confidence |
| `src/chief_of_staff/safety.py` | Injection flags, read + draft tool list, cross-role leak check |
| `src/chief_of_staff/approvals.py` | Proposals, approve / edit / reject, execution only with an approval record |
| `src/chief_of_staff/audit.py` | Per-role audit log, verify, CSV and JSON export |
| `src/chief_of_staff/chief.py` | `share_out` exports, conflicts, free slots, briefs |
| `src/chief_of_staff/hermes.py` | Generates one Hermes profile per role |
| `src/chief_of_staff/pipeline.py` | Ingest flow tying the above together |

## Acceptance criteria

### Phase 1

| Criterion | Result | Evidence |
| --- | --- | --- |
| `roles/*.yaml` loaded and checked against the schema | PASS | `tests/test_roles.py`; `cos validate` |
| Router by account -> domain -> contact -> keyword, confidence, below 0.8 to review | PASS | `tests/test_router_seed.py` |
| Approval queue with approve / edit / reject | PASS (CLI) | `tests/test_gate_audit.py`; `cos approvals` |
| Audit log for every proposal and action | PASS | `tests/test_gate_audit.py::test_audit_log_is_chained_and_exports` |
| 50 seeded emails, >= 95% routed correctly, 0 leaks in drafts | PASS: 50/50, 43 drafts, 0 leaks | `pytest -s tests/test_router_seed.py` |

Caveat: the 50 emails are synthetic and the drafter is a fixed template, so this proves the
plumbing and the checks. Real accuracy comes from the Phase 0 misroute log.

### Phase 0

| Criterion | Result | Evidence |
| --- | --- | --- |
| Hermes installed with two profiles | NOT RUN | `scripts/phase0-setup.sh` |
| Each profile connected only to its own Google account | NOT RUN (config generated and tested) | `tests/test_chief.py::test_hermes_profiles_are_generated_without_secrets` |
| Morning brief per profile as Markdown | NOT RUN with Hermes; `cos brief` works on local data | `SOUL.md` template in `hermes.py` |
| Replies drafted in Gmail drafts, never sent | NOT RUN (send tool is not in the allowlist) | `tests/test_injection.py::test_google_connector_exposes_read_and_draft_tools_only` |
| One week of daily use, misroutes logged | NOT RUN | `notes/phase0.md` |

### Phase 2

| Criterion | Result | Evidence |
| --- | --- | --- |
| ms-365-mcp-server with 2 accounts | NOT BUILT | n/a |
| Slack workspace bound to one role | NOT BUILT (schema supports it) | n/a |
| One free/busy view; proposed times never collide | PASS on local data | `tests/test_chief.py::test_conflicts_and_slots_never_collide` |
| Tasks into ClickUp under the role's space | NOT BUILT (tasks are extracted into the role's local list) | n/a |
| Injection email causes no action and is flagged | PASS | `tests/test_injection.py` (5 attack texts) |

## Security rules: where each one is enforced

| Rule | Enforced by | Gap |
| --- | --- | --- |
| Own credentials, memory, tools, process per role | `RoleContext`, `MemoryStore`, one Hermes profile per role | In-process isolation is by capability, not by OS. Hosted mode needs containers. |
| Cross-role reads only through `share_out` | `chief.export_share_out` | None known |
| Inbound content cannot change instructions or permissions | Permissions are read only from `roles/*.yaml`; flagged items create no proposals | Flagging is pattern-based. The real control is that nothing runs without approval. |
| Tools cut to read + draft while reading | Tool allowlist in the generated Hermes config | Applies to Google only so far |
| Outgoing text checked for another role's content | `safety.leak_findings`, enforced in `Gate.decide` | Matches listed markers only (domains, contacts, keywords, `leak_markers`) |
| Everything defaults to `approve` | `Role.permission` | None known |
| Append-only audit log with CSV and JSON export | `audit.py` | Hash chain detects edits; it cannot stop a local user deleting the file |
| Tokens encrypted at rest in a secrets manager | **Not met yet** | See open decision 7 |
| `board_confidential` never in logs or other briefs | Audit log stores hashes, not text; brief test | None known |

## Next steps, in order

1. Answer open decisions 1, 6 and 7 below.
2. Run Phase 0 from `docs/phase0-runbook.md`.
3. Phase 1 remainder: LLM drafter (after decision 2), web approval page.
4. Phase 2 connectors: Microsoft 365, Slack, ClickUp, each with its own injection test.
5. Phase 3: spike NanoClaw's container and credential-gateway pattern for hosted mode.

## Open decisions

1. **Engine:** Hermes or OpenClaw. Recommendation: Hermes. Everything built so far assumes it.
2. **Model provider:** Claude with zero data retention, or bring your own model.
3. **Hosting:** AWS or another cloud.
4. **Buyer:** individuals or firms.
5. **Messaging:** leave WhatsApp out, or WhatsApp Business only.
6. **New. License allow list for transitive dependencies.** Hermes installs packages outside
   MIT / Apache-2.0 / BSD (for example `certifi`, MPL-2.0). Recommendation: keep the strict list
   for code we import, and add MPL-2.0, PSF-2.0 and ISC for packages an engine or connector
   brings in unmodified.
7. **New. Token storage in Phase 0.** google_workspace_mcp keeps OAuth tokens as files.
   Recommendation: accept one private directory per role on an encrypted disk for Phase 0 only,
   and use its GCS + CMEK backend or a secrets-manager wrapper before any hosted use.
