# Install on a Mac or a Windows PC

The app runs entirely on your own computer. It opens in your browser, but it is not a website:
it listens only on this machine, and your keys go into your system keychain.

## Install the desktop app (recommended, about 2 minutes)

Download the file for your computer from the repository's **Releases** page (built automatically by
`.github/workflows/desktop.yml` for every `v*` tag), or from the latest **desktop** workflow run's artifacts.

| | Mac | Windows |
| --- | --- | --- |
| File | `ChiefOfStaff-<version>-mac-arm64.dmg` (Apple Silicon) or `-mac-x86_64.dmg` (Intel) | `ChiefOfStaff-Setup-<version>-windows-x64.exe` |
| 1 | Open the `.dmg` and drag **Chief of Staff** onto **Applications** | Run the installer. It adds Start menu and Desktop shortcuts |
| 2 | First time only: right-click the app, choose **Open**, then **Open** | First time only: if SmartScreen appears, choose **More info**, then **Run anyway** |
| 3 | Open **Chief of Staff** from Applications or Launchpad | It opens when the installer finishes |

Nothing else to install: the engine (Python and every library) is inside the app. The step-2 warning
appears because the app is not yet signed with an Apple Developer ID or a Windows code-signing certificate.
If macOS says the app "is damaged", run `xattr -dr com.apple.quarantine "/Applications/Chief of Staff.app"` once.

It opens in its own window (no browser tab). The first time, a short setup asks for your first account and,
optionally, your AI model.

| Screen | What it is for |
| --- | --- |
| Today | What needs a reply across all roles, today's schedule and clashes, open tasks, recent meetings. Filter by role. "Add meeting notes" turns notes into tasks. |
| Approvals | Every draft waiting for you, with the message it answers. Edit, then **Approve** (Cmd/Ctrl+Enter) or **Reject**. `j`/`k` move through the list. "To file" holds messages the assistant could not place. |
| A role (sidebar) | Profile, what belongs to the role, permissions, sharing, Slack/ClickUp, connected apps, connection check, audit export. |
| Settings | Accounts, AI model, what happens on approval, Google sign-in client, theme. |

- Menu **Go** (Cmd/Ctrl+1 to 4) jumps between screens; **File → Show My Files** opens your data folder.
- Links to other sites, and vendor sign-ins, open in your normal browser. Come back to the app when done.
- On a Mac, closing the window keeps the app in the Dock (it keeps checking for new mail). Quit with Cmd+Q.
- The earlier interface is still available from Settings → About → "Open the previous interface".

### Connecting your accounts

Each account has a **Connect** button: on Today until it is connected, on its role's page, and during first-run setup.

1. Press **Connect**. Google's or Microsoft's own sign-in opens in your browser, already set to that address.
2. Sign in and allow access. The browser shows "You're connected" and closes itself.
3. The app updates on its own: the account shows **Connected**.

- Sign-in happens in your normal browser on purpose: Google refuses sign-in inside app windows, and your browser has your saved passwords and passkeys.
- The app checks you signed in with the right address. Choosing a different account is refused and nothing is kept.
- Google: the access you grant is saved for that role only, in a private file only you can read (`~/.chief-of-staff/credentials/<role>`). Sending directly ("Send it" in Settings) asks for one more permission; the account then shows **Needs more access** until you reconnect.
- Microsoft 365 needs no setup. It needs Node.js installed (Settings → Connections shows whether it is found).
- Apps with a web address (Linear, Atlassian, Todoist, ...) have a **Sign in** button on the role's Apps tab that works the same way.

**Google sign-in client.** Google requires every app to have its own sign-in client. If the copy you downloaded includes one
(Settings → Connections says "Included with this app"), there is nothing to do. If not, the first **Connect** for a Google
account opens a short guide with direct links: create a project, turn on Gmail and Calendar, set up the consent screen,
create a "Desktop app" client, and paste its ID and secret. This is needed once per computer.

**For the publisher: build Google sign-in into the app.** Create the "Desktop app" OAuth client once in the company's Google Cloud
project (consent screen with the app name, logo from `packaging/brand/`, support email and privacy policy), then add two repository
secrets, `COS_GOOGLE_CLIENT_ID` and `COS_GOOGLE_CLIENT_SECRET`. The desktop workflow writes them into the build and they are never committed.
Until Google verifies the app, only test users listed on the consent screen can sign in (up to 100); see `docs/distribution-gates.md`.

The Google, Microsoft and Slack connectors start helper programs: install `uv` for Google and Node.js
for Microsoft and Slack (Settings → Connections tells you which are missing). The app finds them in their usual
folders even when started from Finder or the Start menu.

### Build the app yourself

Needs `uv` and Node.js 20 or later.

| | Command | Result |
| --- | --- | --- |
| Mac | `packaging/build-mac.sh` (add `--install` to copy it into /Applications) | `dist/Chief of Staff.app` and a `.dmg` |
| Windows | `powershell -ExecutionPolicy Bypass -File packaging\build-windows.ps1` | `dist\ChiefOfStaff-Setup-<version>-windows-x64.exe` |

How it fits together: `frontend/` is the interface (React), built into `src/chief_of_staff/webui/` and served by
the engine at `/app/`; `packaging/engine.spec` freezes the engine; `desktop/` is the Electron shell, which starts
the engine, shows its pages, and stops it when you quit. For interface work, run `cos app --no-browser`, then
`npm --prefix frontend run dev` (open the printed login link on port 8765 once so the cookie is set).

To publish a release: bump `version` in `pyproject.toml`, then `git tag v<version> && git push --tags`.

## Install with the script launchers (developers)


| | Mac | Windows |
| --- | --- | --- |
| 1 | Download this repository and unzip it | Same |
| 2 | Double-click `launchers/install-mac.command` | Double-click `launchers/install-windows.bat` |
| 3 | If it asks for `uv`, paste the one line it shows into Terminal, then repeat step 2 | Same, in PowerShell |
| 4 | Double-click **Chief of Staff** on your Desktop | Same |

On a Mac, the first double-click may be blocked: right-click the file, choose Open, then Open.
The app needs Python 3.13, which `uv` downloads for you.

## First run: everything is set up in the app

Your browser opens on the Setup page. You never need to edit a file or type a command.

| Step | Where | What you do |
| --- | --- | --- |
| 1 | Setup → Your roles and accounts | Add each account: address, Google or Microsoft, and work, board seat or personal |
| 2 | Setup → Your AI model | Pick a provider, paste your own API key, press "Save and test" |
| 3 | Setup → What happens when you approve | Start with "Keep it in a local outbox only" |
| 4 | Setup → Connections | Paste the Google OAuth client ID and secret (once, for all Google accounts) |
| 5 | A role → Edit, connect and add apps | Press "Check connection". Google opens a sign-in window; Microsoft shows a code to enter |
| 6 | Same page | Set key people, keywords, what the assistant may do without asking, Slack, ClickUp, and other apps |

On a role's page you can also connect any other app. New apps start with every tool blocked;
press "Find its tools" and choose for each one: not allowed, may read, or needs your approval.

| Kind of app | What you enter | How you sign in |
| --- | --- | --- |
| Hosted by the vendor (Atlassian, Linear, HubSpot, Zoom, Todoist ...) | Its web address | Press "Sign in", then "Continue to sign in": you log in on the vendor's own page and are sent back |
| Runs on your computer (GitHub, Notion, Airtable ...) | Its start command and a token | The token is stored in your keychain |

Sign-in details: the app never sees your password; the token is kept in your keychain, separately
for each role; it is only ever sent to the server it was issued for; and it renews itself.
A few vendors need a client ID from their developer settings; there is a field for it.

## Bring your own model

| Provider | You supply | Notes |
| --- | --- | --- |
| Anthropic (Claude) | API key | Model defaults to `claude-opus-5-5` |
| OpenAI | API key and model name | |
| Google Gemini | API key and model name | Uses Gemini's OpenAI-compatible address; check it against Google's docs if a test fails |
| Other OpenAI-compatible service | API key, model name, service address | OpenRouter, Groq, Mistral, Azure and similar |
| Local model (Ollama, LM Studio) | Model name | No key. Nothing leaves your computer. |
| No model | Nothing | Fixed template replies |

- Each provider's key is stored separately in macOS Keychain or Windows Credential Manager. It is never written to a file and never shown again on the page.
- "Save and test" sends one harmless message to check the key, address and model name.
- Board-confidential roles are not sent to an outside provider unless you tick the box. A local model is always allowed.
- The model has no tools. An email can only produce draft text, which still waits for your approval.

## Where your files are

| | Location |
| --- | --- |
| Mac | `~/Library/Application Support/ChiefOfStaff` |
| Windows | `%APPDATA%\ChiefOfStaff` |

Run `cos where` to print the exact folders. Set `COS_HOME` to use a different one.

## What has been checked

- The automated tests and an app start-up check run on Mac, Windows and Linux machines in GitHub's CI on every push.
- The installers themselves, the keychain on a real Mac or PC, and the live connectors have not been run by anyone yet.
- Hosted-app sign-in is tested against a fake server that follows the MCP sign-in standard, and in a real browser, but not against any real vendor.
- The Electron app was built and run on an Apple Silicon Mac. A script drove the real window through first-run setup, adding accounts, Today filters, meeting notes, approving an edited draft with Cmd+Enter, rejecting, the cross-role leak block, filing, role permissions and tags, connecting and removing an app, audit export, model settings and dark mode. The `desktop` workflow builds the Mac (Apple Silicon and Intel) and Windows apps and starts each packaged engine on GitHub's machines.
- The Windows installer has only been checked on GitHub's machines, not on a real PC.
- The apps are not signed with an Apple Developer ID or a Windows certificate, and the Mac app is not notarized, hence the one-time "Open anyway" step.
