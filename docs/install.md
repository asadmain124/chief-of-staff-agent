# Install on a Mac or a Windows PC

The app runs entirely on your own computer. It opens in your browser, but it is not a website:
it listens only on this machine, and your keys go into your system keychain.

## Install the desktop app (recommended, about 2 minutes)

Download the file for your computer from the repository's **Releases** page (built automatically by
`.github/workflows/desktop.yml` for every `v*` tag), or from the latest **desktop** workflow run's artifacts.

| | Mac | Windows |
| --- | --- | --- |
| File | `ChiefOfStaff-<version>-mac-arm64.dmg` (Apple Silicon) or `-mac-x86_64.dmg` (Intel) | `ChiefOfStaff-<version>-windows-x64.exe` |
| 1 | Open the `.dmg` and drag **Chief of Staff** onto **Applications** | Save the `.exe` anywhere (for example your Desktop) |
| 2 | First time only: right-click the app, choose **Open**, then **Open** | First time only: if SmartScreen appears, choose **More info**, then **Run anyway** |
| 3 | Double-click **Chief of Staff** in Applications or Launchpad | Double-click it |

Nothing else to install: Python and every library are inside the app. The step-2 warning appears because
the app is not yet signed with an Apple Developer ID or a Windows code-signing certificate.
If macOS says the app "is damaged", run `xattr -dr com.apple.quarantine "/Applications/Chief of Staff.app"` once.

What you will see: a small **Chief of Staff** window, and the app opening in your browser.

- **Open Chief of Staff** opens it in your browser again. Clicking the Dock icon on a Mac does the same.
- **Show my files** opens the folder with your roles, data and settings.
- **Quit** (or closing the window, or Cmd-Q) stops it.
- Opening the app while it is already running just brings you back to the running copy.
- Its log is in the files folder under `logs/app.log`.

The Google, Microsoft and Slack connectors start helper programs: install `uv` for Google and Node.js
for Microsoft and Slack (the Setup page tells you which are missing). The app finds them in their usual
folders even when started from Finder or the Start menu.

### Build the app yourself

| | Command | Result |
| --- | --- | --- |
| Mac | `packaging/build-mac.sh` (add `--install` to copy it into /Applications) | `dist/Chief of Staff.app` and a `.dmg` |
| Windows | `powershell -ExecutionPolicy Bypass -File packaging\build-windows.ps1` | `dist\ChiefOfStaff.exe` |

Both need `uv`. To publish a release: bump `version` in `pyproject.toml`, then `git tag v<version> && git push --tags`.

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
- The packaged `.app` was built, opened from Finder, and tested on an Apple Silicon Mac: pages, sign-in token, adding an account, saving a key to the Keychain, a live model call, reopening while running, and quitting. The `desktop` workflow builds and starts the Mac (Apple Silicon and Intel) and Windows apps on GitHub's machines.
- The `.app` and `.exe` are not signed with an Apple Developer ID or a Windows certificate, and the Mac app is not notarized, hence the one-time "Open anyway" step.
