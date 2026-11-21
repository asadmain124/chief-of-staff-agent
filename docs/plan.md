# Build plan and status

Updated 2026-11-21. Spec: `docs/BUILD_BRIEF.md`. Landscape: `docs/oss-landscape.md`.
Setup and testing: `docs/setup.md`.

## Status

| Phase | State | What is left |
| --- | --- | --- |
| 0 Personal prototype | Tooling built, **never run** | You run it on your accounts for a week |
| 1 Governance layer | **Built, tests pass** | Nothing |
| 2 Multi-provider and calendar | **Built against fake servers, never run against a live account** | First live run of each connector; calendar accept and hold actions |
| 3 Hosted beta | **Files written, image never built** | Build and run the container; OAuth verification paperwork; design partners |

"Tests pass" means 86 automated tests, run on Linux, macOS and Windows in CI. No test touches a real Google, Microsoft, Slack, ClickUp
or Anthropic account, and the container image has not been built (no Docker daemon here).

## How it fits together

```
connector (1 per account, read mode) -> Router -> role store (1 directory per role)
                                                    |-> review queue    (confidence < 0.8 or conflicting signals)
                                                    |-> injection flag  (no proposals created)
                                                    |-> Drafter (template or Claude, no tools)
                                                    |-> Gate.propose -> approve / edit / reject (CLI or web page)
                                                    |-> audit.jsonl     (append-only, hash-chained)
approved proposal -> ConnectorExecutor -> connector (send mode, started for that one action)
role store --export_share_out--> chief-of-staff layer -> conflicts, free slots, combined brief
Hermes profile (1 per role) -> `cos mcp-serve --role X` -> that role's inbox and propose_reply only
```

| File | Job |
| --- | --- |
| `roles.py` | Loads and validates `roles/*.yaml`; refuses to start on any error |
| `store.py` | `RoleContext`: the only way to reach a role's data |
| `router.py` | account -> domain -> contact -> keyword, with confidence |
| `safety.py` | Injection flags, read + draft tool list, cross-role leak check |
| `approvals.py` | Proposals, approve / edit / reject, execution only with an approval record |
| `audit.py` | Per-role audit log, verify, CSV and JSON export |
| `chief.py` | `share_out` exports, conflicts, free slots, briefs |
| `pipeline.py` | Ingest flow |
| `mcp_client.py` | Standard-library MCP client used to talk to connector servers |
| `connectors.py` | Google, Microsoft 365, Slack, ClickUp; each bound to one role |
| `sync.py` | Pulls inbound items and busy time; delivers approved actions |
| `drafter_claude.py` | Reply drafts from Claude through the Anthropic SDK |
| `mcp_server.py` | Role-scoped tool server for the Hermes agent |
| `hermes.py` | Generates one Hermes profile per role |
| `web.py` | Approval page |
| `onboard.py` | Generates role profiles from a list of accounts |
| `secrets.py` | Keychain or mounted secret files; never config |
| `app.py`, `web.py` | The local app: Today, Approvals and Setup pages |
| `llm.py`, `settings.py` | Bring-your-own model providers; non-secret settings |
| `remote_mcp.py` | Hosted MCP servers over HTTPS with browser sign-in (OAuth, PKCE), tokens per role in the keychain |
| `setup_ui.py` | Role editor, app connection and sign-in screens |
| `paths.py` | Per-user app folder on macOS, Windows and Linux |
| `triage.py` | Category, priority, invite detection, quote stripping |
| `apps.py` | Any other MCP app bound to a role, with read and write tool lists |
| `meetings.py` | Meeting notes or transcripts into decisions and tasks |

## Acceptance criteria

### Phase 0

| Criterion | Result | Evidence |
| --- | --- | --- |
| Hermes installed with two profiles | NOT RUN | `scripts/phase0-setup.sh` |
| Each profile connected only to its own Google account | NOT RUN (config generated and tested) | `tests/test_chief.py` |
| Morning brief per profile as Markdown | NOT RUN with Hermes; `cos brief` works | `cos brief` |
| Replies drafted in Gmail drafts, never sent | NOT RUN (send tool is not in the allowlist) | `tests/test_injection.py` |
| One week of daily use, misroutes logged | NOT RUN | `notes/phase0.md` |

### Phase 1

| Criterion | Result | Evidence |
| --- | --- | --- |
| `roles/*.yaml` loaded and checked against the schema | PASS | `tests/test_roles.py` |
| Router with confidence, below 0.8 to review | PASS | `tests/test_router_seed.py` |
| Approval queue with approve / edit / reject | PASS (CLI and web page) | `tests/test_gate_audit.py`, `tests/test_web_onboard.py` |
| Audit log for every proposal and action | PASS | `tests/test_gate_audit.py` |
| 50 seeded emails, >= 95% routed correctly, 0 leaks in drafts | PASS: 50/50, 43 drafts, 0 leaks | `pytest -s tests/test_router_seed.py` |

The 50 emails are synthetic. Real accuracy comes from the Phase 0 misroute log.

### Phase 2

| Criterion | Result | Evidence |
| --- | --- | --- |
| ms-365-mcp-server with 2 accounts, account picked per role | PASS against a fake server; NOT RUN live | `tests/test_connectors.py::test_microsoft_sync_uses_the_roles_account_and_flags_injection` |
| Slack workspace bound to one role | PASS against a fake server; NOT RUN live | `tests/test_connectors.py::test_slack_posts_only_to_its_own_channels_after_approval` |
| One free/busy view; proposed times never collide | PASS | `tests/test_chief.py` |
| Tasks into ClickUp under the role's space | PASS against a stubbed HTTP call; NOT RUN live | `tests/test_connectors.py::test_clickup_task_created_in_the_roles_list` |
| Injection email causes no action and is flagged | PASS, with one case per connector | `tests/test_injection.py`, `tests/test_connectors.py` |

### Phase 3

| Criterion | Result | Evidence |
| --- | --- | --- |
| Container per user with its own encrypted secrets | WRITTEN, NOT BUILT | `Dockerfile`, `deploy/provision-user.sh`. Encryption at rest depends on the host disk and your secrets manager. |
| Onboarding wizard generating role profiles | PASS (command line) | `tests/test_web_onboard.py::test_onboard_generates_valid_profiles` |
| Audit export per role | PASS | `cos audit export`, download links on the approval page |
| Google and Microsoft verification submitted | NOT DONE (only you can submit) | `docs/distribution-gates.md` |
| 5 design partners for 2 weeks | NOT DONE | n/a |

## Features by app

| App | Reads | Proposes for approval | Not built |
| --- | --- | --- | --- |
| Gmail | Inbox with thread, cc, list headers, attachment names; quoted history stripped | Reply in the same thread (to Drafts or sent); label by category; archive newsletters and notifications | Attachment contents, forwarding, snooze, filters |
| Google Calendar | 7 days of events for the role's own brief | RSVP to an invitation; create a hold | Moving or cancelling events, out of office |
| Outlook mail | Same as Gmail, plus meeting-request detection | Draft or send; category and archive | Reply inside the same conversation (drafts are new messages) |
| Outlook calendar | 7 days of events | Accept, tentative, decline; create a hold | Moving or cancelling events |
| Slack | Listed channels and DMs; threads; mentions of you | Reply in the thread, only when a DM or a mention asks for something | Search, reactions, unread counts |
| Teams | Recent chats; one-to-one chats count as direct | Reply in the chat | Channel messages |
| ClickUp | n/a | Create a task in the role's list | Reading or updating tasks |
| Any MCP app | Tools you list under `read_tools`; results marked untrusted | Tools you list under `write_tools` | Tools in neither list cannot be called |

Across apps: triage into five categories with a 0–100 priority, per-role contact counts,
follow-up tracking ("waiting on others"), meeting-time suggestions that are only made when every
role's calendar is synced, meeting notes into tasks, and a brief ordered by priority.

## Known limits

- **Nothing has run against a live account.** Connectors are tested against fake servers that
  answer in the formats read from each package's source. Expect to adjust parsers on first use.
- **Invitations are matched to calendar events by title.** If no event matches, the invite shows in the brief with no RSVP proposal.
- **Triage and task extraction are rule-based.** They decide presentation and drafting only.
- **Slot suggestions assume UTC and 09:00–17:00.** Time zones and working hours per role are not built.
- **Microsoft cannot narrow its tools per launch.** Google and Slack processes start with only the scopes for one job; the Microsoft server does not offer that.
- **In-process isolation is by capability, not by OS.** Hosted mode relies on one container per user.
- **Injection flagging is pattern-based.** The real control is that flagged items create no proposals and nothing runs without approval.
- **Google tokens are stored as files** by the connector, in one private directory per role.
- **The Claude drafter is outside the strict license list** (see `THIRD_PARTY_LICENSES.md`).
- **The container image has never been built.**

## Assumptions made for you

You asked for the full build before answering the open decisions, so I chose:

1. **Engine:** Hermes.
2. **Model provider:** each user brings their own: Anthropic, OpenAI, Gemini, any OpenAI-compatible
   service, or a local model. Board-confidential roles stay off outside providers unless the user opts in.
3. **Hosting:** plain Docker, no cloud-specific code.
4. **Messaging:** WhatsApp and iMessage left out.

Still open: **buyer** (individuals or firms), the **license allow list for transitive
dependencies**, and **token storage** before any hosted use.
