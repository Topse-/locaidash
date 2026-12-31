<p align="center">
  <img src="docs/logo.jpg" alt="locAIdash logo" width="220">
</p>

# locAIdash

> [!WARNING]
> locAIdash is built and tested for **Basalt and Strata**. The additional
> engine types (Ollama, llama.cpp / llama-swap, LM Studio, OpenAI-compatible),
> custom status tiles, the local library (RAG) and the switchable one-engine
> lock are **experimental and not yet sufficiently tested**.
>
> **Basalt Desktop is not supported.** If you use it, switch off *Offer Basalt
> update* on the *Sources* page (`updates.basalt`). This only hides the update
> function; it does not make locAIdash compatible with Basalt Desktop.
>
> **Restoring from a backup is experimental.** Make your own separate copy of
> your data first, start with the dry run, and use it only on the PC itself.
> Databases and settings at their original places are untested. See
> [Setup](docs/en/setup.md#scope-wsl-module-and-script-templates).

<p align="center">
  <a href="https://ko-fi.com/topse"><img src="docs/badges/kofi-banner.svg" alt="Support me on Ko-fi" width="223"></a>
</p>

**English** · [Deutsch](README.de.md)

A small, self-hosted control panel for a Windows PC that runs local AI engines
(Basalt, Strata) and services (Open WebUI, SearXNG, OpenCode). Built for phone
and desktop, with a dark UI, in German and English.

> **The easiest way to set up:** let an AI coding agent (OpenCode, Claude Code,
> Codex and similar) do the installation for you. This repository ships its own
> step-by-step instructions for agents ([AGENTS.md](AGENTS.md)) — the agent
> works through the checklist, asks before it touches anything on your system
> and never shows secrets in plain text. Details:
> [Setup](docs/en/setup.md#install-with-an-ai-assistant).

> **Home network only.** locAIdash can start and stop services and shut down the PC.
> Never expose it to the internet, and never forward its port on your router
> (for example in the Fritz!Box/MyFritz app or via UPnP port mapping).
> Reach it from outside only through your own VPN.

> **Use at your own risk.** The author is not liable for any damage caused by
> using this software. Legal details: [Disclaimer](#disclaimer) under License.

## Privacy

<p align="center">
  <img src="docs/badges/privacy-en.svg" alt="local by default">
  <img src="docs/badges/account-en.svg" alt="no account">
  <img src="docs/badges/telemetry-en.svg" alt="no telemetry">
  <img src="docs/badges/network-en.svg" alt="LAN/VPN only">
  <img src="docs/badges/license.svg" alt="AGPL-3.0">
</p>

- **Local by default.** The dashboard and AI engines run on your own PC. No account,
  no sign-up, no cloud service.
- **No telemetry, no tracking.** No analytics, usage statistics or crash reports are sent
  to the developer or any third party. Its outgoing HTTP requests go to local
  services on `127.0.0.1` (your AI engines and tools). Internet access is limited to
  clearly marked features: the chat's web search may download the full text of its hits,
  and the library's *Fetch link* button loads one page whose address you type (see
  [Chat](docs/en/chat.md) and [Library](docs/en/library.md)). With `updates.enabled`
  (default `true`), a check also retrieves release metadata from GitHub for Basalt
  and Strata: at startup and then about once a day while locAIdash runs; it sends
  no chat, library, device or settings data there. The Strata *Update*
  button runs Strata's own `strata update`, which downloads the new version from the internet; the
  Basalt *Update* button downloads the official Windows archive from the GitHub release (size and
  SHA-256 checksum are checked) and may then run `uv sync`, which downloads Python packages from
  PyPI; the optional Strata start script may download a missing model (`strata launch --yes`). The
  OpenCode tab only talks to OpenCode on your PC; OpenCode itself contacts the provider of the
  model you selected there. The
  page itself loads no fonts, scripts or images from the internet. Links in the UI (for
  example to Open WebUI) are only followed when you tap them.
- **LAN/VPN only.** Reachable only from the networks you allow in `config.json`.
- **Your data stays on your PC.** Device pairings, logs, settings, own links, the metrics history and
  speed test results live in `data/`, `logs/`
  and `config.json` (plus the password file you choose). Logs can contain the IP addresses
  and labels of your own devices; they never leave the PC.
- **You stay in control.** No personal data is sent to the developer. For internet features,
  the respective provider receives the request data necessary for that request (privacy by design).

> Note, not legal advice: for purely private use at home, the "household exemption" of the
> GDPR (Art. 2(2)(c)) usually applies. If you use locAIdash in a business or give other people
> access, check your own obligations. This README makes no compliance claim.
> The images in this README are hosted in this repository; the Ko-fi link only opens when you click it.

## Screenshots

The desktop dashboard with the **Controls** tab: engine lock, model pickers and
services. The left column (rings, active model, running services, system block)
stays visible on every tab, and so does the message bar at the bottom. AI Full
Stop and the power actions are admin only; the backup sits in the ⚙ menu, with an
optional, experimental restore entry (`backup.restore_script`) that opens your own restore script
on the PC only. The interface is bilingual, the ⚙ menu switches between English and German. The
screenshots show the real interface with sample data, in the *Neon* colour
theme. More of them (Controls, Chat, Benchmark, History, Logs) are on the topic pages below.

<p align="center">
  <img src="docs/screenshots/desktop.png" alt="locAIdash desktop dashboard, Controls tab" width="900">
</p>

On the phone: the dashboard and the pairing code. Below, the device approval on the PC:

<p align="center">
  <img src="docs/screenshots/phone.png" alt="locAIdash phone dashboard" width="360">
  &nbsp;
  <img src="docs/screenshots/pair.png" alt="Phone pairing code" width="360">
</p>

<p align="center">
  <img src="docs/screenshots/devices.png" alt="Device approval on the PC" width="700">
</p>

## OpenCode

The **OpenCode** tab lets you continue the coding sessions of your PC from the phone or
tablet, at home or through your own VPN. locAIdash uses OpenCode's background service on
the PC, so the OpenCode program does not have to be open. If the service is not running,
the tab offers a start button.

<p align="center">
  <img src="docs/screenshots/opencode.png" alt="OpenCode tab on the PC: a session with a request waiting for approval" width="620">
  &nbsp;
  <img src="docs/screenshots/opencode-phone.png" alt="OpenCode session on the phone in full-screen view with the model panel open" width="260">
</p>

- **Sessions and chat:** open a session or start a new one in a known project folder, send
  messages, stop a running answer, and switch to full screen.
- **Who is working:** a line above the input shows whether the session is ready, waits for your
  answer or is working: the model, the current step and the time, plus running helpers.
- **Images:** the **+** button attaches up to four pictures or screenshots; the browser shrinks
  large ones. Pasting works too. The selected model must be able to read images.
- **Approvals:** when OpenCode asks for permission, you see what it wants to do and allow it
  once or reject it. There is no "always allow". Forms can be answered too.
- **Model per session:** switch the model and its level for one session. A local model must
  already be running on the PC.

> **What to keep in mind.** OpenCode can change files and run commands on your PC. The tab is
> therefore for **admin devices only**; family devices never see it. Your messages go to the
> model selected in the session: with a local model they stay on the PC, with a cloud model
> OpenCode sends them to that provider.

You need an installed OpenCode desktop app; it was tested with OpenCode 2.7. Details:
[Dashboard](docs/en/dashboard.md#opencode).

## Features

The dashboard opens with a **header** that stays visible on every tab: the
performance rings with GPU temperature and power draw, the active model and a
strip of the running services. Next to it (below it on the phone), **five tabs**
organize the rest — **Controls (Engines + Services) · Chat · OpenCode · Benchmark ·
History + Logs**.
The system block on the left (admin only) holds AI Full Stop and the power
actions and folds away; the backup lives in the ⚙ menu. A narrow message bar at
the bottom of every view collects results and errors. Every area has its own page:

- **[Dashboard](docs/en/dashboard.md)** — live rings (VRAM + RAM), GPU and
  CPU load, temperature and power, disk health, history graphs up to 30 days with
  electricity use and service outages, speed test and model comparison, the log viewer; plus
  own links, custom status tiles (experimental) and the *Sources* settings page.
- **[OpenCode](docs/en/dashboard.md#opencode)** — read and continue the OpenCode
  sessions of your PC, see [above](#opencode).
- **[Engines and services](docs/en/services.md)** — Basalt and Strata model
  management with the one-model lock, optional Strata model picker and start
  script, added AI engines (experimental), the Open WebUI / SearXNG / OpenCode
  buttons with fail-fast reporting, AI Full Stop, power and backup.
- **[Chat](docs/en/chat.md)** — native chat with streaming, web search (it may
  download the full text of its hits from the internet), attachments, voice
  input, memory, autocomplete and modes.
- **[Library](docs/en/library.md)** — large documents and whole folders with
  local search (RAG), optional text recognition (OCR) for photos and scans;
  its *Fetch link* button loads one page from the internet on request.
- **[Phone and access](docs/en/access.md)** — device pairing (6-digit code or
  QR), roles (admin/family) and the PWA install.
- **[Security](docs/en/security.md)** — security model, HTTPS and the phone
  certificate, firewall, password and lockout, CSRF.
- **[Setup](docs/en/setup.md)** — requirements, the step-by-step setup, scope
  and script templates, the AI-assistant install, start and stop, test mode.
- **[Configuration](docs/en/configuration.md)** — the `config.json` keys.

## Quick start

The short route; the full details and the AI-assistant route live in
[Setup](docs/en/setup.md).

1. Copy `config.example.json` to `config.json` and adjust paths, subnet, host
   addresses and links ([Configuration](docs/en/configuration.md)).
2. Create a password file (at least 24 characters) **outside** this folder and
   point `password_file` to it.
3. Create the certificate (PowerShell):

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\make-cert.ps1
   ```

4. Allow the port in the Windows firewall for your LAN only — run this **once
   as Administrator**:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\firewall-locaidash.ps1
   ```

5. Start locAIdash and open the local page:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start-locaidash.ps1 -Browser
   ```

6. Pair your phone (see [Phone and access](docs/en/access.md)) and install the
   certificate on it to remove the browser warning (see
   [Security](docs/en/security.md)).
7. Optional: start locAIdash automatically at logon:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install-autostart.ps1
   ```

`config.json`, `data/` (device store and TLS keys), and `logs/` are git-ignored.

## License

locAIdash is free software under the
[GNU Affero General Public License v3.0 only](LICENSE) (SPDX: `AGPL-3.0-only`).
It is open source in the sense of the [Open Source Definition](https://opensource.org/osd).
Copyright (C) 2026 Topse-.

You may use, study, change and share it, including for commercial purposes,
as long as you follow the AGPL. In particular, if you run a modified version
and others interact with it over a network, you must offer them the corresponding
source code (AGPL section 13).

Other licensing (for example if you cannot use the AGPL in your organization)
is available on request. Contact: **topse.projects [at] pm [dot] me**
(replace `[at]` with `@` and `[dot]` with `.`). Please do not send confidential
data in the first mail.

"locAIdash" and the logo are not licensed for use as your own product name or branding.
Modified versions must not be presented as the original.

The project's composition and third-party notices (no bundled third-party code,
one bundled font under the SIL Open Font License, licenses of the optional
integrations) are documented in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

### Disclaimer
The software is provided "as is". Liability is excluded as far as the
law allows; liability for intent, gross negligence, injury to life, body or health
and under mandatory law (e.g. German Product Liability Act) is not affected.
locAIdash can start/stop services and shut down your PC and changes Windows settings
only through the scripts you run yourself (`firewall-locaidash.ps1`,
`install-autostart.ps1`). Read them before running them. Use at your own risk,
only in a trusted home network or behind your own VPN.

### About AI assistance
Large parts of this project (code, interface, tests and documentation) were
written with the help of various AI assistants. The maintainer decides what goes
in, reviews and tests the changes, and is responsible for the result. The logo is
the maintainer's own idea, created to his specifications with an AI image
generator (Created with Grok Bot).

### Trademarks
Basalt, Strata, Open WebUI, SearXNG, OpenCode, Ollama, llama.cpp, llama-swap,
LM Studio, OpenAI, Ko-fi, NVIDIA, AVM/Fritz!Box, GitHub and other names are trademarks of their respective owners. They are used only to
describe compatibility. locAIdash is not affiliated with or endorsed by them.
See also [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Bugs and feature requests

This is a solo project maintained by Topse: there are no code contributions,
no pull requests and no collaborators. Bugs and feature requests belong in
the [issue tracker](https://github.com/Topse-/locaidash/issues).
Security vulnerabilities are reported privately — see [SECURITY.md](SECURITY.md).

## Support

[Buy Topse a coffee on Ko-fi](https://ko-fi.com/topse) if you would like to support
development (voluntary; no entitlement to features, support or a different license).