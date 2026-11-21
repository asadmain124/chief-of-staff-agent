# Setup and testing

## 1. Test without any account (5 minutes)

```bash
pip install -e '.[dev]'
pytest -q                                   # 65 tests
cos ingest tests/fixtures/seed_emails.json  # 50 sample emails into 3 example roles
cos web                                     # open the printed link, approve / edit / reject
cos brief --date 2026-11-20                 # writes briefs/*.md
cos audit verify --role company-ceo
```

## 2. Create your own roles (5 minutes)

```bash
rm roles/*.yaml signatures/*.txt
cos onboard you@company.com:google you@board.org:microsoft:board you@gmail.com:google:personal --name "Your Name"
cos validate
```

Then edit each `roles/*.yaml`: add `match.contacts`, `match.keywords`, `leak_markers` and the persona.
For Slack add `channels: [C0123456789]` under the chat account. For ClickUp set
`tasks: {provider: clickup, list_id: "123"}`.

Optional settings per role:

```yaml
accounts:
  chat: [{provider: slack, workspace: acme, channels: [C0123456789, D0123456789], user_id: U0123456789}]
triage:
  archive: [newsletter, notification]   # moved out of the inbox when you approve the filing proposal
  followup_days: 3                      # when an unanswered email shows under "Waiting on others"
  label_prefix: CoS
apps:                                   # any other MCP server; see `cos apps catalog`
  - name: github
    command: [<pinned launch command from the project's README>]
    secrets: {GITHUB_PERSONAL_ACCESS_TOKEN: github-token-company-ceo}
    read_tools: [<tools the agent may call>]
    write_tools: [<tools that need your approval>]
```

Run `cos apps tools --role <id> --app <name>` to see an app's tools and which are listed. A tool
in neither list cannot be called. Meeting notes: `cos meeting add notes.txt --role <id> --title "Pricing review"`.

## 3. Store secrets in the keychain (10 minutes)

| Secret name | Needed for |
| --- | --- |
| `google-oauth-client-id`, `google-oauth-client-secret` | Google accounts (one "Desktop app" OAuth client) |
| `slack-token-<role-id>` | Slack (a user token starting `xoxp-`) |
| `clickup-token-<role-id>` | ClickUp (personal API token) |

Run `cos secret set <name>` for each. Microsoft 365 signs in through its own device-code prompt:
run `npx -y @softeria/ms-365-mcp-server@0.190.2 --login` once per account. For the Claude drafter,
run `pip install -e '.[claude]'` and either `ant auth login` or export `ANTHROPIC_API_KEY`.

## 4. Go live in draft mode

```bash
cp cos.example.yaml cos.yaml     # delivery: drafts, drafter: claude
cos sync                         # first run opens a browser sign-in per Google account
cos web
```

With `delivery: drafts`, an approved reply lands in that account's Drafts folder and you send it
yourself. Change to `delivery: send` only when you trust the drafts.

**Check on the first live run** (these parts have only run against fake servers):

1. `cos sync` prints a count per role with no `errors:`.
2. Senders, subjects and bodies in `cos web` match the real emails.
3. An approved reply appears in Drafts in the right account, with the right signature.
4. `cos schedule --date <today>` shows your real busy blocks.

If a connector reports an error or a field is empty, the parser in `src/chief_of_staff/connectors.py`
needs adjusting to that server's real output.

## 5. Use Hermes as the agent (optional)

```bash
pip install hermes-agent==0.19.0
cos hermes-profiles                       # one profile per role, each wired only to `cos mcp-serve --role <id>`
hermes profile create <role-id>           # then copy build/hermes-profiles/<role-id>/* into ~/.hermes/profiles/<role-id>/
<role-id> chat
```

The agent can list and read that role's inbox and propose replies. It has no send tool and no
other role's data. For the brief's original Phase 0 (agent wired straight to Gmail, read + draft
only) use `docs/phase0-runbook.md`.

## 6. Hosted mode: one container per user

```bash
docker build -t chief-of-staff:latest .
sudo deploy/provision-user.sh alice 8801
```

Each user gets their own container, network, data volume and secrets directory. The container
runs read-only with all capabilities dropped. Put the host directory on an encrypted disk and
fill `<base>/<user>/secrets/` from your secrets manager, one file per secret name from step 3
(plus `web-token`). Put a TLS reverse proxy with your own login in front of each port.
The image has not been built or run yet.
