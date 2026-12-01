# Open-source landscape

Checked on 2026-11-21 from each repo's GitHub page. Last-commit dates were not shown on the
pages I could read, so maintenance is judged from commit counts and archive status only.

## Recommendation

Keep **Hermes Agent** as the engine and build the governance layer ourselves. No open-source
project found does role separation, several organizations at once, and a per-role audit trail.
That gap is the product.

## Engines and personal agents

| Project | License | Stars | What it gives us | Fit |
| --- | --- | --- | --- | --- |
| [Hermes Agent](https://github.com/NousResearch/hermes-agent) | MIT | 265.2k | Profiles (one process and home directory per profile), MCP tool allowlists, cron, skills | **Chosen engine.** Profiles map to roles. |
| [OpenClaw](https://github.com/openclaw/openclaw) | MIT | 395k | Gateway with many chat channels, multi-agent | Runner-up. Tools run on the host unless sandboxing is configured. Choose it only for shared team deployments. |
| [NanoClaw](https://github.com/qwibitai/nanoclaw) | MIT | 31.1k | One Linux container per agent; credentials injected by a gateway and never enter the container | **Best reference for Phase 3** (container per user). Worth a spike as a hosted-mode engine. |
| [OpenWork](https://github.com/different-ai/openwork) | MIT, except `ee/` (source-available) | 24.6k | Desktop app positioned as a Claude Cowork alternative, built on OpenCode | UI reference only. Never import from `ee/`. |
| [Open-Claude-Cowork](https://github.com/DevAgentForge/Open-Claude-Cowork) | MIT | 3.4k | Electron desktop shell over the Claude Agent SDK | UI reference only. 61 commits, roadmap is a placeholder. |

## Executive-assistant projects

| Project | License | Stars | What it does | Fit |
| --- | --- | --- | --- | --- |
| [executive-ai-assistant](https://github.com/langchain-ai/executive-ai-assistant) | MIT | 2.2k | Email triage (ignore / notify / draft), scheduling, review in Agent Inbox | Good triage-rule reference. **Archived Jul 27, 2026.** One email account per deployment. Don't depend on it. |
| [Clira](https://github.com/Rushik-B/Clira) | MIT | 21 | Email, calendar, reminders; draft queue; "nothing sends without explicit approval"; policy layer limits tools | Closest in spirit. Tiny community. No role separation. Read its policy layer for ideas. |
| [Edwin](https://github.com/bwelker/edwin) | Apache-2.0 | 20 | "Personal AI chief of staff" on Claude Code; 15 connectors; morning briefings | Briefing-format reference. macOS only, single user. |
| [agent-inbox](https://github.com/langchain-ai/agent-inbox) | MIT (per the brief; not re-checked) | n/a | Approval queue UI for LangGraph agents | Reference for the Phase 1 web approval page. |

Found but not vetted: Zylch (multi-account Gmail, sales focus), ZeroClaw, nanobot, PicoClaw, ExecOS.
Excluded: Executive Copilot MCP (AGPL-3.0).

## What nobody does

| Capability | Hermes | OpenClaw | NanoClaw | EAIA | Clira | Ours |
| --- | --- | --- | --- | --- | --- | --- |
| Approval before sending | terminal commands only | configurable | n/a | via Agent Inbox | yes | yes, every outbound action |
| One account bound to one role | manual, via profiles | manual | manual | no | no | enforced by schema |
| Router with a review queue | no | no | no | triage only | no | yes |
| Cross-role leak check on outgoing text | no | no | no | no | no | yes |
| Per-role audit log with export | no | no | no | no | no | yes |

## Red flags

- **Hermes approvals cover terminal commands, not MCP tool calls.** Our control for email is the
  tool allowlist (the send tool is never exposed), not Hermes's approval mode.
- **Hermes profiles are not sandboxes.** The docs say an agent keeps your user's filesystem
  access on the default terminal backend. Phase 0 is acceptable on your own machine; hosted mode needs containers.
- **google_workspace_mcp stores OAuth tokens as files** in a credentials directory. That does not
  meet "encrypted at rest in a secrets manager" by itself. See `docs/plan.md`, open decision 7.
- **OpenWork's license is split.** Everything in `ee/` needs a subscription for production use.

## Components to add next

From a second research pass on 2026-11-21. License, stars and archive status were read from each
project's GitHub page by a research agent; I did not re-open every page myself. Nothing in this
section is integrated yet. The app servers that passed are listed in `apps/catalog.yaml`.

### Adopt first

| # | Project | License | Gives us | How |
| --- | --- | --- | --- | --- |
| 1 | [sandbox-runtime](https://github.com/anthropic-experimental/sandbox-runtime) | Apache-2.0 | File and network allowlist per connector process, no container needed | Wrap each connector launch. Labelled a beta research preview. |
| 2 | [CaMeL](https://github.com/google-research/camel-prompt-injection) and the design-patterns paper | Apache-2.0 | The pattern we already follow: the reader of untrusted mail has no tools | Design reference only. The repo is unmaintained. |
| 3 | [AgentDojo](https://github.com/ethz-spylab/agentdojo) | MIT | A prompt-injection attack suite | Run it against the drafter and the agent before any role goes live. |
| 4 | [LlamaFirewall](https://github.com/meta-llama/PurpleLlama) | Code MIT; model weights under the Llama community licence | A trained injection classifier to replace our regex flags | Python library. The model licence needs your decision. |
| 5 | [Cedar](https://github.com/cedar-policy/cedar) with [cedar-py](https://github.com/k9securityio/cedar-py) | Apache-2.0 | Per-role tool permissions as reviewable policy | Replace the permission lookup once roles need finer rules. cedar-py is small (70 stars). |
| 6 | [OneCLI](https://github.com/onecli/onecli) | Apache-2.0, except `ee/` | A proxy that injects credentials so connectors never hold tokens | One identity per role. Solves the tokens-as-files gap. Avoid `ee/`. |
| 7 | [icalendar](https://github.com/collective/icalendar), [dateparser](https://github.com/scrapinghub/dateparser), [talon](https://github.com/mailgun/talon) | BSD-2, BSD-3, Apache-2.0 | Invite parsing, natural-language dates, quote and signature stripping | Python libraries. We use small built-in versions today. |
| 8 | [Tessera](https://github.com/transparency-dev/tessera) | Apache-2.0 | An external anchor for the audit log's hash chain | Periodically publish the chain head, so deleting the local log is detectable. |
| 9 | [Graphiti](https://github.com/getzep/graphiti) | Apache-2.0 | Relationship memory: who people are and what was promised | One graph database per role. Its `group_id` is not an access boundary. |
| 10 | [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [whisperX](https://github.com/m-bain/whisperX) | MIT, BSD-2 | Local meeting transcription feeding `cos meeting add` | Python libraries. whisperX's speaker model is CC-BY-4.0 and gated. |

### Ideas taken from other assistants

| Project | License | Idea | Status here |
| --- | --- | --- | --- |
| [claude-chief-of-staff](https://github.com/mimurchison/claude-chief-of-staff) | MIT | Goals drive triage; contacts go stale | Built: role `priorities` raise triage scores; per-role contact counts. Staleness alerts not built. |
| [rowboat](https://github.com/rowboatlabs/rowboat) | Apache-2.0 | Knowledge graph from mail, meetings and chat as local Markdown | Not built. Graphiti is the likely route. |
| [Zero](https://github.com/Mail-0/Zero) | MIT | Self-hostable AI mail client | Interface reference only. |
| GAIA | PolyForm Noncommercial, blocked | "Waiting on you / waiting on them" desk | Built independently as follow-up tracking. No code used. |

### Do not use

| Project | Reason |
| --- | --- |
| immudb | Business Source License 1.1 |
| OpenBao | MPL-2.0, outside the allow list |
| GAIA, inbox-ai | Non-commercial licences |
| llm-guard, rebuff, oso, salesforcecli/mcp | Archived |
| Daytona | Archived and moved to a private codebase |
| OneCLI `ee/`, Infisical `ee`, Anarlog enterprise parts | Commercial licence inside a permissive repo |
| Prompt Guard and Llama Guard weights | Llama community licence (the LlamaFirewall code is MIT) |

## Sources

- [Hermes Agent profiles docs](https://hermes-agent.nousresearch.com/docs/user-guide/profiles)
- [Hermes Agent MCP docs](https://hermes-agent.nousresearch.com/docs/user-guide/features/mcp)
- [Composio: Hermes Agent alternatives](https://composio.dev/content/hermes-agent-alternatives)
- [OpenAlternative: Hermes Agent](https://openalternative.co/alternatives/hermes-agent)
- [dev.to: OpenWork review](https://dev.to/andrew-ooo/openwork-review-open-source-claude-cowork-alternative-2ojk)
- [LangChain: ambient agents](https://blog.langchain.com/introducing-ambient-agents)
