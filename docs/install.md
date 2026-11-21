# Install on a Mac or a Windows PC

The app runs entirely on your own computer. It opens in your browser, but it is not a website:
it listens only on this machine, and your keys go into your system keychain.

## Install (about 5 minutes)

| | Mac | Windows |
| --- | --- | --- |
| 1 | Download this repository and unzip it | Same |
| 2 | Double-click `launchers/install-mac.command` | Double-click `launchers/install-windows.bat` |
| 3 | If it asks for `uv`, paste the one line it shows into Terminal, then repeat step 2 | Same, in PowerShell |
| 4 | Double-click **Chief of Staff** on your Desktop | Same |

On a Mac, the first double-click may be blocked: right-click the file, choose Open, then Open.
The app needs Python 3.13, which `uv` downloads for you.

## First run

Your browser opens on the Setup page.

1. **Add an account** for each role: the address, Google or Microsoft, and whether it is work, a board seat, or personal.
2. **Choose your AI model** and paste your own API key. See the table below.
3. **Choose what approval does.** Start with "Keep it in a local outbox only".
4. **Connections** shows whether `uvx` (for Google) and `npx` (for Microsoft 365 and Slack) are installed.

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

## Add your own capabilities

Any app with an MCP server can be bound to a role: open the role's file in the `roles` folder
and add it under `apps:` with the tools the agent may read and the tools that need your approval.
`cos apps catalog` lists vetted servers; `docs/setup.md` has the format.

## Where your files are

| | Location |
| --- | --- |
| Mac | `~/Library/Application Support/ChiefOfStaff` |
| Windows | `%APPDATA%\ChiefOfStaff` |

Run `cos where` to print the exact folders. Set `COS_HOME` to use a different one.

## What has been checked

- The automated tests and an app start-up check run on Mac, Windows and Linux machines in GitHub's CI on every push.
- The installers themselves, the keychain on a real Mac or PC, and the live connectors have not been run by anyone yet.
- There is no signed, packaged `.app` or `.exe`. The launcher is a small script on your Desktop.
