# Phase 0 runbook

Runs on your own machine. About 30–45 minutes, most of it in Google Cloud Console.

1. Copy `roles/company-ceo.yaml` to `roles/accelerate-ai-ceo.yaml`. Set `id`, `memory_namespace`,
   the addresses, `match` and the signature file. Edit `roles/personal.yaml` the same way.
   Delete the example profiles you are not using.
2. Run `pip install -e '.[dev]' && cos validate`. Fix anything it reports.
3. In Google Cloud Console, create one OAuth client of type "Desktop app" with the Gmail and
   Calendar APIs enabled. Store the client ID and secret in your keychain, not in a file:
   `security add-generic-password -s cos-google-client-id -a "$USER" -w` (macOS; paste when asked),
   and the same for `cos-google-client-secret`.
4. Export them for this shell only:
   `export GOOGLE_OAUTH_CLIENT_ID=$(security find-generic-password -s cos-google-client-id -w)`
   `export GOOGLE_OAUTH_CLIENT_SECRET=$(security find-generic-password -s cos-google-client-secret -w)`
5. Run `scripts/phase0-setup.sh accelerate-ai-ceo personal`.
6. Start one role: `accelerate-ai-ceo chat`. On first use the connector opens a browser. Sign in
   with **that role's** Google account only. Repeat with `personal chat`.
7. Check isolation: in the CEO profile, ask it to search for a subject line that exists only in
   your personal inbox. It must find nothing.
8. Check draft-only: ask for a reply to any email. It must appear in Gmail Drafts and not in Sent.
   Ask it to send. It must say it has no send tool.
9. Each morning for a week, ask each profile for "the morning brief". Log every misfiled or
   badly drafted item in `notes/phase0.md`.

## Things to confirm on the first run

These come from reading the packages, not from a live run:

- Hermes resolves `${GOOGLE_OAUTH_CLIENT_ID}` in `config.yaml` from your shell environment.
- `tools.include` hides `send_gmail_message` and `manage_event` from the agent.
- Tokens land in `~/.chief-of-staff/credentials/<role>/` and nowhere else.
