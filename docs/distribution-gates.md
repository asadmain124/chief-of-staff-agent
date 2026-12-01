# Distribution gates

Required before any public launch. Only the account owner can submit these.

## Google OAuth verification

- [ ] Production OAuth client ("Desktop app" type) in a Google Cloud project owned by the company, stored as the repository secrets `COS_GOOGLE_CLIENT_ID` / `COS_GOOGLE_CLIENT_SECRET` so builds include it
- [ ] Until verified: every user added as a test user on the consent screen (limit 100)
- [ ] Consent screen: app name (no "Hermes" or "OpenClaw"), logo, support email, privacy policy and terms URLs on a verified domain
- [ ] Scopes requested (see `GOOGLE_SCOPES` in `src/chief_of_staff/account_auth.py`): `gmail.readonly`, `gmail.labels`, `gmail.modify`, `gmail.compose`, `calendar.readonly`, `calendar`, `calendar.events`, plus `gmail.send` only when `delivery: send` is chosen. These are what the Google connector's modes require; narrowing them means narrowing the connector's modes first
- [ ] Written justification per scope and a demo video showing the consent screen and each scope in use
- [ ] Restricted Gmail scopes: yearly third-party security assessment (CASA) by an approved lab
- [ ] Limited Use disclosure on the website

## Microsoft publisher verification

- [ ] Microsoft Partner Center account with a verified organization
- [ ] App registration in a tenant whose primary domain matches the publisher domain
- [ ] Publisher domain verified on the app registration; verified publisher ID attached
- [ ] Delegated permissions, smallest that work: `Mail.Read`, `Mail.ReadWrite` (drafts), `Calendars.Read`; `Mail.Send` only if sending is offered

## Hosted isolation

- [ ] Pen test of tenant isolation: container escape, cross-user volume access, approval page auth, secrets directory permissions
- [ ] Model provider contract with no training on customer data and zero data retention where available
- [ ] `board_confidential` roles confirmed absent from third-party logs and analytics
