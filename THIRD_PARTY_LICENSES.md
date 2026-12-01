# Third-party licenses

Allow list: MIT, Apache-2.0, BSD. `scripts/check_licenses.py` fails CI when an installed
dependency is outside the allow list, on the blocked list, or missing from this file.

## Python packages installed with this repo

Licenses read from each package's own metadata on 2026-11-21.

| Package | Version | License | Used for |
| --- | --- | --- | --- |
| pyyaml | 6.0.3 | MIT | Reading role profiles |
| jsonschema | 4.26.0 | MIT | Validating role profiles |
| attrs | 26.1.0 | MIT | jsonschema dependency |
| referencing | 0.37.0 | MIT | jsonschema dependency |
| rpds-py | 2026.6.3 | MIT | jsonschema dependency |
| jsonschema-specifications | 2025.9.1 | MIT | jsonschema dependency |
| keyring | 25.7.0 | MIT | macOS Keychain and Windows Credential Manager (not installed on Linux) |
| jaraco-classes | 3.4.0 | MIT | keyring dependency |
| jaraco-functools | 4.6.0 | MIT | keyring dependency |
| jaraco-context | 6.1.2 | MIT | keyring dependency |
| more-itertools | 11.2.1 | MIT | keyring dependency |
| pywin32-ctypes | not pinned | BSD-3-Clause | keyring dependency, Windows only (license as declared by the package; checked by CI on Windows) |
| colorama | not pinned | BSD-3-Clause | pytest dependency, Windows only (dev only) |
| pytest | 9.1.1 | MIT | Tests (dev only) |
| iniconfig | 2.3.0 | MIT | pytest dependency (dev only) |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause | pytest dependency; license checker (dev only) |
| pluggy | 1.6.0 | MIT | pytest dependency (dev only) |
| pygments | 2.21.0 | BSD-2-Clause | pytest dependency (dev only) |

## Tools run beside this repo (not imported, not vendored)

| Tool | Pinned version | License | Checked from | Used for |
| --- | --- | --- | --- | --- |
| hermes-agent | 0.19.0 | MIT | PyPI wheel metadata (`License-Expression: MIT`) | Agent engine, one profile per role |
| workspace-mcp (google_workspace_mcp) | 2.6.0 | MIT | PyPI wheel metadata (`License-Expression: MIT`) | Gmail and Calendar connector, one instance per account |

| @softeria/ms-365-mcp-server | 0.190.2 | MIT | npm package `package.json` | Microsoft 365 mail and calendar connector |
| slack-mcp-server | 1.3.0 | MIT | npm package `package.json` | Slack connector, one workspace per role |
| uv | 0.13.9 | MIT OR Apache-2.0 | PyPI wheel metadata | Runs workspace-mcp (`uvx`) in the container image |

ClickUp is reached through its own REST API with the standard library; no package is involved.
mem0 (Apache-2.0) is not used yet; role memory is a local store with the same namespace contract.

## Optional extra: `claude`

| Package | Version | License | Used for |
| --- | --- | --- | --- |
| anthropic | 2.12.0 | MIT | Reply drafting with Claude (`pip install '.[claude]'`) |

The SDK is MIT, but its dependency tree includes `typing-extensions` (PSF-2.0), which is outside
the allow list. It is therefore an optional extra, off by default, and not covered by the CI
license check. Turning it on is a decision for Asad (open decision in `docs/plan.md`).

## Desktop app builds (`packaging/`)

The Mac `.app`/`.dmg` and Windows installer built by `.github/workflows/desktop.yml` contain, in addition to
the packages above:

| Component | License | Notes |
| --- | --- | --- |
| CPython 3.13 runtime and standard library | PSF-2.0 | The interpreter itself, as with any frozen Python app |
| Electron 45 (includes Chromium and Node.js) | MIT; Chromium's own notices ship in the app as `LICENSES.chromium.html` | The app window |
| React, React DOM, scheduler | MIT | The interface (`frontend/`); CI fails if another runtime package appears |
| OpenSSL (through CPython) | Apache-2.0 | HTTPS to model providers and hosted apps |
| PyInstaller bootloader | GPL-2.0-or-later with the PyInstaller exception | The exception explicitly allows distributing built apps under any license |
| The `claude` extra: anthropic, anyio, httpx2, httpcore2, h11, idna, sniffio, jiter, pydantic, pydantic-core, annotated-types, typing-inspection, docstring-parser, truststore, opentelemetry-api | MIT, Apache-2.0, BSD-3-Clause | Same extra the `launchers/` installers already install |
| typing-extensions | PSF-2.0 | Pulled in by the `claude` extra; the one package outside the allow list (see below) |

PyInstaller, electron-builder, Vite and TypeScript are build tools only and are not shipped.

## Known gap

Hermes Agent's own dependency tree has about 120 direct requirements, and it includes packages
outside the allow list (for example `certifi`, MPL-2.0). They are not imported by this repo, but
they are installed on any machine that runs the engine. See the open decisions in `docs/plan.md`.

## Blocked

inbox-zero (AGPL + commercial restriction), Nango (Elastic License 2.0), mautrix bridges (AGPL-3.0),
whatsapp-mcp and other unofficial WhatsApp clients, any skill from ClawHub or another public skill
marketplace, OpenWork `ee/` directory (source-available).
