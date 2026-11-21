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

## Sources

- [Hermes Agent profiles docs](https://hermes-agent.nousresearch.com/docs/user-guide/profiles)
- [Hermes Agent MCP docs](https://hermes-agent.nousresearch.com/docs/user-guide/features/mcp)
- [Composio: Hermes Agent alternatives](https://composio.dev/content/hermes-agent-alternatives)
- [OpenAlternative: Hermes Agent](https://openalternative.co/alternatives/hermes-agent)
- [dev.to: OpenWork review](https://dev.to/andrew-ooo/openwork-review-open-source-claude-cowork-alternative-2ojk)
- [LangChain: ambient agents](https://blog.langchain.com/introducing-ambient-agents)
