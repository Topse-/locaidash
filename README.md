<p align="center">
  <img src="docs/logo.jpg" alt="locAIdash logo" width="220">
</p>

# locAIdash

> [!WARNING]
> locAIdash is built and tested for **Basalt and Strata**. The additional
> engine types (Ollama, llama.cpp / llama-swap, LM Studio, OpenAI-compatible),
> custom status tiles and the switchable one-engine lock are
> **experimental and not yet sufficiently tested**.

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
> [Install with an AI assistant](#install-with-an-ai-assistant).

> **Home network only.** locAIdash can start and stop services and shut down the PC.
> Never expose it to the internet, and never forward its port on your router
> (for example in the Fritz!Box/MyFritz app or via UPnP port mapping).
> Reach it from outside only through your own VPN.

> **Use at your own risk.** The author is not liable for any damage caused by
> using this software. Legal details: [Disclaimer](#disclaimer) under License.

## Privacy

<p align="center">
  <img src="docs/badges/privacy-en.svg" alt="100% local">
  <img src="docs/badges/account-en.svg" alt="no account">
  <img src="docs/badges/telemetry-en.svg" alt="no telemetry">
  <img src="docs/badges/network-en.svg" alt="LAN/VPN only">
  <img src="docs/badges/license.svg" alt="AGPL-3.0">
</p>

- **100% local.** Everything runs on your own PC. No account, no sign-up, no cloud service.
- **No telemetry, no tracking.** No analytics, usage statistics or crash reports. The app sends
  nothing to the developer or any third party. Its only outgoing HTTP requests go to local
  services on `127.0.0.1` (your AI engines and tools); the page loads no fonts, scripts or
  images from the internet. Links in the UI (for example to Open WebUI) are
  only followed when you tap them.
- **LAN/VPN only.** Reachable only from the networks you allow in `config.json`.
- **Your data stays on your PC.** Device pairings, logs, settings, the metrics history and
  speed test results live in `data/`, `logs/`
  and `config.json` (plus the password file you choose). Logs can contain the IP addresses
  and labels of your own devices; they never leave the PC.
- No personal data is sent to the developer or to any third party; you stay in control of
  your data (privacy by design).

> Note, not legal advice: for purely private use at home, the "household exemption" of the
> GDPR (Art. 2(2)(c)) usually applies. If you use locAIdash in a business or give other people
> access, check your own obligations. This README makes no compliance claim.
> The images in this README are hosted in this repository; the Ko-fi link only opens when you click it.

## Contents

- [Privacy](#privacy)
- [Screenshots](#screenshots)
- [Features](#features)
- [Chat](#chat)
- [Security model](#security-model)
- [HTTPS](#https)
- [Requirements](#requirements)
- [Setup](#setup)
- [Scope, WSL module and script templates](#scope-wsl-module-and-script-templates)
- [Install with an AI assistant](#install-with-an-ai-assistant)
- [Start and stop](#start-and-stop)
- [Firewall](#firewall)
- [Device pairing](#device-pairing)
- [Roles](#roles)
- [Sources (settings page)](#sources-settings-page)
- [Added AI engines (experimental)](#added-ai-engines-experimental)
- [Custom status tiles (experimental)](#custom-status-tiles-experimental)
- [Install as an app](#install-as-an-app)
- [Test mode (dry run)](#test-mode-dry-run)
- [Password and lockout](#password-and-lockout)
- [CSRF and browser protections](#csrf-and-browser-protections)
- [Resource use](#resource-use)
- [Configuration](#configuration)
- [License](#license)
- [Contributing and security](#contributing-and-security)
- [Support](#support)

## Screenshots

The desktop dashboard on a home PC: the **Overview** tab with the live rings.
The hero (rings, active model, AI Full Stop) stays visible on every tab. The
interface is bilingual — the button in the top right switches between English
and German. The screenshots of the other tabs (Engines, Services, History,
Logs) appear with the matching feature below.

<p align="center">
  <img src="docs/screenshots/desktop.png" alt="locAIdash desktop dashboard, Overview tab" width="900">
</p>

On the phone (the phone and device images use placeholder names and addresses):

<p align="center">
  <img src="docs/screenshots/phone.png" alt="locAIdash phone dashboard" width="360">
  &nbsp;
  <img src="docs/screenshots/pair.png" alt="Phone pairing code" width="360">
</p>

<p align="center">
  <img src="docs/screenshots/devices.png" alt="Device approval on the PC" width="700">
</p>

## Features

The dashboard opens with a **header** that stays visible on every tab: the
performance rings, GPU temperature and power draw, the active model and engine
shown large, a strip of the running services and AI Full Stop. Its ⚙ button
opens *Display and account* — colour (Ember/Neon) and shape (angular/rounded),
remembered per device. Below it, **four tabs** organize the rest —
**Engines · Services · Chat · History + Logs**. One area at a time, usable at
any window size and with more engines; the last used tab is remembered. Areas
can be hidden individually via `config.json` (key `ui.hide`, managed on the
*Sources* page in the ⚙ account menu, card *Areas*). Each group below shows
the matching tab.

### Live values and overview

- **Live performance** (`nvidia-smi`): dual rings for VRAM + RAM and GPU + CPU
  load, GPU temperature and power draw in the header; the GPU-load sparkline
  and the history graphs live on the *History* tab.
- **Active model** shown large in the header (name and engine), with a built-in
  **speed test** (tok/s) against the active engine's OpenAI-compatible `/v1`
  endpoint on the *History* tab. The last 50 results are stored locally in
  `data/speedtests.json` and shown as a history there. A tok/s value the
  engine could not measure exactly is labelled „· estimated".
- **Service strip** (header): a compact status of Basalt, Strata, Open WebUI,
  SearXNG and OpenCode (Phone, Desktop, Terminal); the „+n" button reveals the
  rest. The WSL rows (WSL, Odysseus, WSL SearXNG, WSL Ollama) only appear when
  the optional **WSL module** is enabled (new in 0.4.0, off by default);
  locAIdash never starts WSL itself.
- **Custom status tiles (experimental, new in 0.3.0)**: show the state of your
  own local services with a traffic light and response time (display only).
  See [Custom status tiles](#custom-status-tiles-experimental).

### Engines

<p align="center">
  <img src="docs/screenshots/engines.png" alt="Engines tab" width="640">
</p>
<p align="center">
  <sub><b>Engines</b> — model picker, Basalt, added engines and Strata</sub>
</p>

- **Model picker**: lists the models in `C:\basalt\models`, shows an estimated
  VRAM need next to the free VRAM, and starts the chosen model with one tap.
  Loaded models sort to the top and are preselected (new in 0.4.0). If Strata
  holds a model, locAIdash asks first and then stops Strata before Basalt
  starts — both engines never hold a model at the same time.
- **Basalt**: start / switch model / stop. Supports Basalt 0.7 (new in 0.4.0):
  models that need their own flags live in separate `basalt_config.<name>.json`
  files, and the Basalt light tells the states apart — “Active” (model loaded),
  “loading …” and “Server running, no model loaded”.
- **Strata**: shows the model Strata is currently serving (read-only) and
  starts the Strata app. The model is chosen in the Strata app itself: Strata's
  open API only serves its current model, and locAIdash deliberately does not
  use the Strata CLI or any unofficial API, so your app settings are never
  bypassed.
- **Hard lock**: only one engine may hold a model in VRAM. It can be switched
  off for machines with enough VRAM (checkbox in the *Engines* tab or on the
  *Sources* page, key `engine_exclusive`).
- **Added AI engines (experimental, new in 0.3.0)**: add Ollama (also WSL
  Ollama), llama.cpp server, llama-swap, LM Studio or any OpenAI-compatible
  server on the *Sources* page. The hard lock covers all engines. See
  [Added AI engines](#added-ai-engines-experimental).

### Services

<p align="center">
  <img src="docs/screenshots/services.png" alt="Services tab" width="640">
</p>
<p align="center">
  <sub><b>Services</b> — Open WebUI, SearXNG, OpenCode Phone, OpenCode PC (desktop & terminal), power and backup</sub>
</p>

- **Services with traffic lights**: Open WebUI, SearXNG and OpenCode server —
  green (port open and HTTP answers), amber (port open, no proper answer),
  grey (off) — each with start / restart / stop through the configured
  scripts. SearXNG also has its own start button (new in 0.4.0): no restart
  needed when it is simply off.
- **Fail-fast buttons (new in 0.4.0)**: a missing script is reported at once
  with a pointer to `templates/`; a script that exits early shows its exit
  code and the last log lines instead of waiting three minutes.
- **OpenCode PC · Terminal (admin only)**: starts your interactive OpenCode
  on the PC itself in a visible window. The engine pulldown is gone: the row
  takes engine and model of the running model automatically (Basalt first,
  then Strata — same order as the status card) and passes them to your script
  via `-Engine`/`-Modell`. With no model running it starts nothing ("No model
  is running - please start a model first."). Uses your own
  `Basalt-opencode.ps1` from `paths.tools_dir`; no templates ship for it.
  Stoppen closes only the terminal window this dashboard started itself —
  never one you opened by hand.
  Optional project pulldown: set `opencode_pc.projects_root` to a folder with
  one subfolder per project (plus `opencode_pc.default_project` for the
  preselection); start then passes `-Projekt <folder>` to your script, so it
  opens directly in the chosen project (no folder dialog on the PC) and the
  last choice is remembered for phone and PC.
- **OpenCode PC · Desktop (admin only)**: starts and stops the OpenCode
  desktop app — like a double click, the app keeps its own configuration
  (engine and model are set by the app itself). Path from
  `paths.opencode_desktop` (default: the usual install location under
  `%LOCALAPPDATA%`). The project pulldown (same list as the terminal row)
  passes the folder as a start argument — the app may ignore it, especially
  when it already runs. Stoppen asks first: running sessions — assistant
  sessions included — end with the app.
- **OpenCode Phone: sign-in button (admin only)**: "Sign in on phone"
  ("Am Phone anmelden" in German) creates a sign-in link for the running
  phone server: an OpenCode pairing code plus the direct link in a dialog
  (valid 5 minutes, single use). On the phone tap "Open here" — the phone
  then keeps its own long-lived sign-in and no longer needs the server
  password. The
  password is read from the phone server's password file (`password_file`
  in `opencode.config.json`, same lookup as the start script) and never
  shown.
- **Backup button (admin only, optional)**: if nothing is configured, the
  whole backup block stays hidden — back up however you like. With a `backup`
  entry in `config.json` the button asks what should be backed up (a selection
  dialog, if `backup.options` maps its switches) and shows the last run and
  its result. *Experimental*: the dialog and the result display depend on your
  own script's switches and its output; it is not guaranteed to work the same
  way with every script.
- **AI Full Stop** (hero): opens a checkbox dialog — engines, web (Open WebUI
  + SearXNG) and OpenCode Phone are checked by default; the desktop app is
  not, and its entry warns that running sessions (assistant sessions
  included) end with it. WSL (when enabled) always stops along and is not
  part of the dialog. Afterwards the dashboard warns if VRAM is still in use.
- **Power**: sleep, restart and shutdown (30 second delay, cancellable), each
  with confirmation.
- **Wake-on-LAN hint**: locAIdash runs on the PC it controls, so it cannot
  wake that PC; the dashboard shows a hint to use your router's Wake-on-LAN
  function.

### Chat

A native chat tab between *Services* and *History*: it talks directly to the
model that is loaded right now (Basalt → Strata → your added engines) — no Open
WebUI needed. Everything stays on your PC and inside your LAN/VPN.

<p align="center">
  <img src="docs/screenshots/chat-en.png" alt="Chat tab on the PC (English interface): a question answered in German with pinyin and tone notes" width="700">
</p>
<p align="center">
  <sub><b>Chat</b> — the answer, the mode chips and the input on the PC</sub>
  &nbsp;
  <img src="docs/screenshots/chat-gear-phone-en.png" alt="Chat tab on the phone (English interface): the gear menu with all entries" width="220">
</p>
<p align="center">
  <sub><b>Gear menu</b> — all entries fully visible on the phone</sub>
</p>
<p align="center">
  <img src="docs/screenshots/chat-picker.png" alt="File picker at the chat input (German interface in this shot): the chat's stored documents listed for the next message" width="700">
</p>
<p align="center">
  <sub><b>File picker</b> — the chat's stored documents, right at the input</sub>
</p>

- **Streaming**: answers arrive token by token and the stop button aborts the
  run. Per answer the tab shows engine/model, tokens, tok/s and the time to the
  first token (like the speed test). Reasoning models get a collapsible
  thinking area.
- **Messages**: Markdown rendering (headings, bold, nested lists, tables with
  alignment, quotes, strikethrough, horizontal rules, code blocks — each with
  its own copy button — and links) and share as text, `.md` download or the
  system share menu. Under each answer a *Summarize* button condenses it into a
  short note and a *Memory* button suggests an entry worth keeping (see below).
- **Attachments without the picker**: Ctrl+V (a screenshot or file from the
  clipboard) and dragging a file onto the chat pane attach it like the 📎
  button does (same 2.5 MB cap).
- **Voice input** (admin only): the microphone button next to the „+" button
  records speech on the Phone; a local faster-whisper venv transcribes it and
  the text lands in the input field, ready to edit before sending. The audio
  never leaves the PC — no browser speech recognition, no cloud. Setup once:
  `templates/whisper/README.md` (own venv + model download, then `chat.whisper`
  in `config.json`; off by default). All components are installed separately by
  the user under permissive licenses (MIT / BSD); nothing is bundled — see
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- **Context hint**: a small line above the input shows the open chat's rough
  context size (≈ characters/4 tokens + message count) — a guideline, not an
  exact measure.
- **Gear menu (⚙)**: redesigned (17.12.) — the *modes* row at the top (see
  below), then a collapsed *Basic* section (the per-chat prompt, the
  temperature slider and the web search *sources*, admin only, plus the memory
  list) and *Manage* (the chat folder, *Pin* — keeps a chat at the front tab
  row with a 📌 — the library and a full-text search over the saved chats);
  print and share sit at the end of the same menu.
  Prompts follow a priority: per-chat prompt > personal default (set in the
  gear, stored in `data/chat-settings.json`) > bundled default.
- **Temperature** (gear): a slider from 0.0 to 1.5. With no value set the model
  keeps its own default (for Qwen4's thinking mode that is 1.0 — the officially
  recommended setting).
- **Modes (gear)**: toggles remembered **per device** (17.12.: one set for the
  whole device instead of per chat — the last used state wins; the old per-chat
  values are migrated once) and shown as small chips above the input while
  active:
  - *Research* digs deeper in the web search: more search rounds, more hits as
    context and sub-questions instead of a single query;
  - *Detailed* asks the model for a long, structured answer instead of the
    short-and-clear default;
  - *CJK filter* hard-bans Chinese/Japanese/Korean characters in the answer
    (Basalt ≥ 0.7.2, per-request `script_filter: ban-cjk`; older engines ignore
    it). It only applies to German-like questions — a genuine Chinese question
    keeps its Chinese answer.
  - *Follow-ups* (18.12., default on): after an answer the model suggests two
    or three follow-up questions as tappable chips under it (admin and family
    chats both);
  - *Answer only from the library* (18.12., default off, only with a library
    enabled): strict mode — every question searches the library, even when the
    quick RAG toggle is off;
  - *Cite sources* (18.12., default off): the answer names the documents and
    pages it used.
- **Timestamps & regenerate** (17.12.): every message shows its time
  (TT.MM.JJJJ HH:MM:SS); a small ↻ *Regenerate* under the last answer re-sends
  the same question — the question stands (with its timestamp), only the
  answer is written anew.
- **Admin chats** are stored on the PC in `data/chats/<id>/chat.json`: a tab row
  for the last five chats plus a *More ...* dialog for the rest, readable folder
  names (the first prompt becomes the title), an optional per-chat system prompt,
  delete, and an automatic summary when a chat gets long (a dashed marker line
  replaces the old pages).
- **Family devices**: chat is **off by default**. An admin enables it per
  device on the *Devices* page (*Allow chat*). Family chats are **never stored
  on the server** — only in that browser's localStorage — and use a fixed,
  simple prompt with answer-length limits (`chat.family` in `config.json`).
- **Web search** (toggle at the input): the loaded model first judges whether
  the question actually needs current information — greetings, small talk and
  pure knowledge questions skip the search silently, like the built-in search
  of other chat apps. When it does, the top hits of your local SearXNG are
  added as context, including the engine's date hints. A small note under your
  question shows the hit count — or a clear message when there are no hits or
  SearXNG is not answering. Below the answer a *Sources* list links the hits
  (stored with the message). SearXNG must have the `json` format enabled;
  without SearXNG or without hits the chat simply continues. The gear's *Sources*
  (admin only) lists preferred and excluded sites — entries are reduced to bare
  hostnames (up to 20 each). When an admin opens the chat tab while SearXNG is
  stopped, locAIdash starts it once per session automatically; a short hint
  appears before that.
- **Refresh & identity**: a small ⟳ sign above the web-search toggle reloads
  the current chat and the chat list — messages written from another device
  (phone) appear after pressing it (a running answer is never touched). The
  server also appends a runtime line naming the active engine/model, so the
  assistant can answer which model it is.
- **Memory**: the *Memory* button under an answer suggests a one/two-sentence
  entry worth keeping. The gear's *Memory* entry lists the saved entries — view,
  edit and delete (admin: `data/memory.json`; family devices: that browser's
  localStorage).
- **Documents**: the 📎 button also accepts `.txt`, `.md`, `.docx` and `.pdf`
  files (max 2.5 MB). PDF text is extracted with standard-library code; a
  scanned PDF has no text layer and gets a clear message — attach the scan as
  a photo instead, the vision model can read images. Big documents (more than
  ~12,000 characters of extracted text)
  are used in three parts: the beginning goes in verbatim, a keyword search
  digs through the rest (hits keep their original line numbers), and overview
  questions („what is this about?") or questions without a search hit get a
  bounded summary of the remainder instead. A marker line tells the model
  exactly which parts are visible — so its answer never claims more (or less)
  than it actually got. The extracted text is context for that one answer. On
  family devices the attachment is capped at `chat.family.doc_max_chars`
  characters (default 2000).
- **Attachment archive**: attachments stay in the chat folder
  (`data/chats/<id>/attachments/`) — documents and images — and later questions
  in the same chat can use them again without re-attaching. A single stored
  document is searched like a fresh attachment (small ones in full, big ones
  head + hits with their line numbers, no hit -> named only); if several
  documents are stored and the question names none, nothing is searched and
  the model first asks which one is meant — naming a file in the question
  picks it directly, and a bare pick („die zweite") keeps the topic of the
  previous question. Next to the chat input a small file picker lists the
  chat's stored documents — the pick travels with the next message, so the
  model consults exactly that file. Images are listed by name (their bytes are never
  re-sent), and an honest marker line tells the model exactly what it sees.
  Admin chats only — family chats stay in the browser and nothing is stored
  server-side.
- **Library** (admin only, optional): documents over the 2.5 MB attachment
  cap (`.txt`, `.md`, `.docx`, `.pdf`, `.htm`, `.html`) are no longer rejected
  when the library is enabled — they upload to it instead, with progress and a
  status chip (waiting → indexing → ready; default limit 100 MB per document).
  A *From PC path* button (admin only) imports a whole folder instead of
  uploading: type a folder on the PC, the server walks it and copies the
  allowed documents itself — subfolders are kept, symlinks and hidden files
  are ignored, at most 200 files per import. The gear menu's *Library* entry
  (admin only) manages collections, uploads, a
  per-document sharing switch and what each chat searches. Indexing is fully
  local — own venv, embedding model on the CPU (the GPU stays free), stored
  in `data/rag.sqlite3` — and chat questions search the library
  automatically; every hit travels into the context with an honest source
  line (collection or chat folder, document, page). Family devices only see
  documents explicitly released for everyone. Setup once:
  `templates/rag/README.md` (own venv + one-time model download, then
  `chat.rag` in `config.json`; off by default). All components are installed
  separately by the user under permissive licenses (MIT / Apache / BSD);
  nothing is bundled — see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- **Umlaut chips**: on an English keyboard type `ae`, `oe` or `ue` inside a word
  and tap the suggested chip to get ä/ö/ü — in the chat input, the prompt field
  and the memory text area. Nothing is replaced automatically.
- **Images**: the image button only appears when the loaded model is listed in
  `chat.vision_models` in `config.json`. Accepted formats: `.jpg`, `.jpeg`,
  `.png`, `.gif`, `.webp`, `.bmp` — max 8 MB each.
- **One answer at a time**: while an answer runs, a second send is refused with
  a *busy* hint (no queue). With no model loaded the tab points to *Engines*.

### History

<p align="center">
  <img src="docs/screenshots/history.png" alt="History tab" width="640">
</p>
<p align="center">
  <sub><b>History</b> — temperature, power, load and RAM/VRAM graphs, speed tests</sub>
</p>

- **History graphs**: GPU temperature, power, load and RAM/VRAM over the last
  1, 3 or 6 hours. Sampled every 30 s into a small ring buffer in `data/`;
  drawn as inline SVG (no chart library, nothing loaded from the internet).
- **Speed-test history**: the last 50 results with a small graph.

### Logs

<p align="center">
  <img src="docs/screenshots/logs.png" alt="Logs tab" width="640">
</p>
<p align="center">
  <sub><b>Logs</b> — what the dashboard did, and the certificate download</sub>
</p>

- **Log viewer** (admin only): the action log and the service logs, secrets
  are masked.
- **Download certificate**: installs the public CA on the phone so the browser
  warning disappears (see [HTTPS](#https)).

### Phone and access

- **Install as an app (PWA)** on the phone's home screen. The service worker
  caches only the icons, the manifest and a static offline page; pages and API
  answers behind the login are never cached. (Phone screenshot above.)
- **Roles**: each paired device is *admin* or *family* (see
  [Roles](#roles)).
- **QR pairing**: the `/devices` page on the PC shows a QR code with a
  one-time link (screenshot above).
- **German and English**, chosen from the browser language, with a manual
  toggle; also for the messages that actions return.

## Security model

locAIdash is meant for a trusted home LAN or your own VPN, not for the public internet.

1. **Network filter** — only clients from `allowed_networks` (loopback plus your
   LAN or VPN subnet) are accepted. `allowed_hosts` rejects unknown `Host` headers
   (DNS-rebinding protection).
2. **Device pairing** — a new device (phone, laptop) must be approved **once,
   directly at the PC**: the device shows a 6-digit code, you open
   `https://127.0.0.1:<port>/devices` on the PC itself, sign in, and approve the
   matching code. Only then does the server create a **random key for that device
   alone** (`secrets.token_urlsafe(32)`) and hand it to the device exactly once,
   bound to the device's own pairing request. The key is stored as an HttpOnly,
   Secure, SameSite=Strict cookie (one year); only its SHA-256 hash is stored in
   `data/devices.json` and it is compared in constant time. The key is never
   logged and never shown. Devices can be revoked there at any time (the key and
   all sessions of that device end immediately; other devices are not affected).
   Approval is only possible from a loopback connection.
3. **Sign-in** — a paired device signs in automatically with its own key, **no
   shared password is typed or known**; family devices never need the password.
   The role always comes from the device record, never from how you signed in.
   The shared password is only (a) how the PC itself signs in at `127.0.0.1` and
   (b) an optional fallback for **admin** devices. A password sign-in is refused
   for family devices and can never raise a device's role. Five failed password
   attempts from one IP lock that IP for 15 minutes; 30 failed attempts overall
   lock all non-local password sign-ins for 15 minutes. Sessions use HttpOnly,
   SameSite=Strict, Secure cookies and last 12 hours by default; after that the
   device signs in again with its key. *Sign out* ends the session and turns the
   automatic sign-in off until you sign in again. Trade-off: whoever copies a
   device's key cookie (for example from an unlocked, unencrypted phone) is that
   device until you revoke it, so keep devices locked and revoke lost ones.
4. **CSRF** — every POST needs a per-session CSRF token; sign-in and pairing use a
   double-submit token; cross-origin POSTs are rejected. A strict
   Content-Security-Policy with script nonces is set.
5. **Fixed actions only** — the server runs a fixed list of actions, never
   arbitrary commands.
6. **HTTPS only** — there is no silent fallback to plain HTTP. If the certificate
   or key is missing, locAIdash refuses to start.

## HTTPS

locAIdash serves **HTTPS** (`tls.enabled` in `config.json`). `make-cert.ps1` creates
a small private CA (10 years) and a server certificate (825 days) with the SANs
from `allowed_hosts`, `tls.extra_san`, the PC name, and `localhost`. Keys live in
`data\tls\` (git-ignored, readable only by your Windows user). Cookies are marked
`Secure`. Plain `http://` requests to the port are not answered.

Renew the server certificate about every two years (phones keep working):

```powershell
.\make-cert.ps1 -Renew
```

Then restart locAIdash.

### Install the certificate on your phone (removes the browser warning)

The pairing page, `/devices` and the *Logs* tab on the dashboard (*Protokoll*)
have a *Download certificate* button. It serves only the
public CA certificate from `/ca.crt` (`data/tls/locaidash-ca.crt`, or `tls.ca`
if you set that path). The private key stays on the PC and is never offered.
The button on the dashboard is visible to every signed-in role, including
family (already-paired devices skip the pairing page). After a first visit you
may have to accept the browser warning once, then you can download the file and
install it.

`make-cert.ps1` also copies the same public CA certificate to your Desktop as
`locaidash-cert.crt`. You can transfer that file instead (USB, a cloud drive,
or e-mail to yourself — the public certificate is not secret).

Compare the SHA-256 fingerprint printed by `make-cert.ps1` with the fingerprint
shown on the phone if you want to be sure you installed the right file.

- **Android (Chrome, Edge, Samsung Internet):** Settings → Security (and privacy) →
  More security settings → Encryption & credentials → *Install a certificate* →
  *CA certificate* → *Install anyway* → pick `locaidash-cert.crt`.
  Then open `https://<pc-ip>:<port>`. Firefox for Android ignores user certificates
  by default.
- **iPhone / iPad (Safari):** open the file → *Profile Downloaded* → Settings →
  *Profile Downloaded* → Install. Then Settings → General → About →
  *Certificate Trust Settings* → enable full trust for *locAIdash Local CA*.
- **Windows PC (optional):** `certutil -user -addstore Root locaidash-cert.crt`
  (confirm the dialog).

Without installing the certificate everything still works; the browser just shows
a warning once per session.

## Requirements

- Windows 10 or 11
- Python 3.10+ (standard library only — no pip packages)
- NVIDIA driver (`nvidia-smi`) for GPU metrics
- The helper scripts for the dashboard's service buttons — they ship in `templates/` and are **not installed
  automatically**: you or an AI assistant copy them into the folders configured in `config.json` (`paths`),
  see *Scope, WSL module and script templates*
- `openssl` to create certificates (ships with [Git for Windows](https://git-scm.com/download/win))

## Setup

1. Copy `config.example.json` to `config.json` and adjust paths, subnet, host
   addresses, and links. Use your real LAN or VPN subnet in `allowed_networks`
   and the addresses you will type in the browser in `allowed_hosts` (for example
   `192.168.1.10` or `my-pc`).
2. Create a password file (at least 16 characters) **outside** this folder and
   point `password_file` to it. Do not put the password in `config.json` or in
   this repository.
3. Create the certificate (PowerShell):

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\make-cert.ps1
   ```

4. Allow the port in the Windows firewall for your LAN only. Run this **once as
   Administrator**:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\firewall-locaidash.ps1
   ```

5. Start locAIdash and open the local page:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start-locaidash.ps1 -Browser
   ```

6. Pair your phone (see [Device pairing](#device-pairing)). The phone gets its own
   key and signs in without a password.
7. Optional: start locAIdash automatically at logon:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install-autostart.ps1
   ```

`config.json`, `data/` (device store and TLS keys), and `logs/` are git-ignored.

## Scope, WSL module and script templates

The core is Windows-only: Basalt, Strata, Open WebUI, SearXNG and OpenCode Phone. WSL (Odysseus, WSL Ollama) is an optional
module, off by default: set `"wsl": {"enabled": true}` in `config.json` to show the WSL status rows and to include WSL in
AI Full Stop.

**The service scripts are not installed automatically.** Neutral templates ship in the repository, but you or an AI
assistant (see [Install with an AI assistant](#install-with-an-ai-assistant)) have to copy them into the folders the
dashboard reads. Existing scripts are never overwritten:

| Service | Template in the repo | Where locAIdash expects it on the user's computer |
| --- | --- | --- |
| OpenCode Phone | `templates/opencode/OpenCode-Server-start.ps1`, `OpenCode-Server-stop.ps1` | `paths.tools_dir` |
| SearXNG | `templates/searxng/SearXNG-start.ps1`, `SearXNG-stop.ps1` | `paths.tools_dir` |
| Strata (stop only) | `templates/strata/Strata-stop.ps1` | `paths.tools_dir` |
| Open WebUI | `templates/open-webui/start-owui.ps1`, `stop-owui.ps1` | `paths.owui_dir` |
| Basalt (model helper) | `templates/basalt/basalt-model.py` | `paths.basalt_root` |

Each template folder also has a `*.config.example.json`: copy it to `*.config.json` next to the script only if the
defaults do not fit. The OpenCode template takes engine and model automatically from the running model (Basalt
first — no API key needed; otherwise the newest Strata instance file) and never prints the Strata key — it lives
only as an environment variable of the server. With no model running anywhere the start refuses (exit code 7) with
a clear message. Switches for that: `basalt_pickup` and `basalt_helper` (model registration via
`basalt-model.py ensure-opencode`), alongside `strata_pickup`.
A button whose script is missing reports it at once and points to `templates/`. If you set up by hand instead of
with an AI assistant, edit `config.json` yourself (see `config.example.json`); the assistant detects common paths
first and only asks for the rest.

## Install with an AI assistant

Prefer not to do the setup by hand? Let an AI coding assistant (OpenCode, Claude Code, Codex and similar)
do it together with you. [`AGENTS.md`](AGENTS.md) is written for such assistants: it walks a non-technical
user step by step through the prerequisites, `config.json`, the password file, the certificate (and
installing the CA on phones via `/ca.crt`), the Open WebUI scripts, the first start, device pairing
(family devices get the *Familie* role) and troubleshooting. Open the locAIdash folder in your assistant
and ask it to "install locAIdash following AGENTS.md".

The guide has hard rules for the assistant: it never exposes anything to the internet or forwards a port, never
prints passwords or keys, backs up files before changing them, and asks you before it touches the firewall
(`firewall-locaidash.ps1`), sets up autostart (`install-autostart.ps1`) or deletes anything.

**Open WebUI templates.** [`templates/open-webui/`](templates/open-webui/) contains neutral start and stop
scripts (`start-owui.ps1`, `stop-owui.ps1`, `owui.config.example.json`) that the dashboard's Open WebUI
buttons use. Copy them into your Open WebUI folder (`paths.owui_dir`). They need no console and no prompts,
start `open-webui.exe serve` in the background with a clean Python environment, write logs and a pid file,
wait for the port and `/health`, and report distinct exit codes. If the script is missing, the dashboard says
so at once and points to the templates; if it crashes, the button shows the exit code and the last log lines
instead of waiting three minutes. See the [template README](templates/open-webui/README.md).
## Start and stop

```powershell
.\start-locaidash.ps1          # start in the background (pythonw, no window)
.\start-locaidash.ps1 -Browser # start and open https://127.0.0.1:<port>/
.\stop-locaidash.ps1           # stop only this locAIdash process
```

`start-locaidash.ps1` reads the port, TLS setting, and Python path from
`config.json`. If the port is already in use, it leaves the running process alone
and only opens the browser when `-Browser` is set.

## Firewall

`firewall-locaidash.ps1` must be run as Administrator. It is not run automatically.
It creates an inbound TCP rule for the port in `config.json`, on the **Private**
profile only, limited to the non-loopback entries in `allowed_networks`.

Do not forward this port on your router, and do not change the rule to "Any" or
to the Public profile.

## Device pairing

1. On the phone (same Wi-Fi, or your own VPN such as a Fritzbox VPN), open
   `https://<pc-ip>:<port>/`. The default port is `8098`.
2. Tap *Request access*. The phone shows a 6-digit code.
3. On the PC, open `https://127.0.0.1:<port>/devices`, sign in, and approve the
   same code. You can give the device a label; you can revoke it later.
4. After approval the phone picks up its own random key (once) and is signed in
   automatically. You never type the shared password on the phone.

Approval works only from a loopback connection on the PC, so a device on the LAN
cannot approve itself. Revoking a device on `/devices` makes its key worthless at
once. If the phone's browser data is cleared, its key is gone and the device has
to be paired again (admin devices can still use the password as a fallback only
while the key cookie exists). If you open the pairing page via one of the PC's own LAN
addresses instead of `127.0.0.1`, a hint points you to
`https://127.0.0.1:<port>/` (configured port), where you do not need a code.

**With a QR code:** the `/devices` page shows a QR code. Scan it with the phone
camera; the phone opens a one-time link (valid 10 minutes, usable once) and the
request appears on the PC, marked *via QR*. It still has to be approved there.
The link uses `pair_host` from `config.json`, or the first non-local entry in
`allowed_hosts`. The pairing page, `/devices` and the *Logs* tab on the
dashboard also offer *Download certificate* so you can install the public CA on
the phone (see [HTTPS](#https)).

## Roles

Each paired device has a role, chosen when you approve it and changeable later on
`/devices`:

- **admin**: everything.
- **family**: sees the status, graphs and the loaded model. It cannot shut down,
  restart services, run the backup, see logs or change anything. Optionally it may
  start models (`roles.family_can_start_models`) and run the speed test
  (`roles.family_can_speedtest`); both are off by default.

The server checks the role on every request; hidden buttons are only a convenience.
Devices paired before v0.2.0 are admins. The PC itself (localhost) is always admin.

## Sources (settings page)

> [!WARNING]
> **Experimental:** adding further sources, AI engines (Ollama,
> llama.cpp / llama-swap, LM Studio, generic OpenAI-compatible servers) and custom
> status tiles on the *Sources* page is **not yet sufficiently tested**. Use it
> with care and check the result on the dashboard.

The *Sources* page (`/settings`, admins only) detects which sources are installed
— Basalt, Strata, Open WebUI, SearXNG and OpenCode — by checking their known
files and ports (read-only).

- **From any admin device (also the phone):** turn sources on or off and change
  their order. A disabled source disappears from the dashboard and its actions are
  refused by the server.
- **Only directly on the PC (`127.0.0.1`):** edit paths, ports and the Basalt model
  folder, or fill in a source that was not detected. The server enforces this.
  Paths must exist, ports must be numbers (1–65535). There is no field for
  commands: start and stop always use the predefined templates for each engine
  type, so nothing arbitrary can be executed.

Changes are written to `config.json` (keys `sources`, `paths`, `ports`). Before
every write, a timestamped backup `config.json.bak-YYYYMMDD-HHMMSS` is created.
`config.json` stays readable and can still be edited by hand. Changed paths and
ports take effect after restarting locAIdash; on/off and order apply right away.
Limit: each built-in source type (Basalt, Strata, Open WebUI, SearXNG, OpenCode)
exists once. Added AI engines can have several instances (up to 10), see below.

## Added AI engines (experimental)

> [!WARNING]
> **Experimental, not yet sufficiently tested.** The engine types below were
> built strictly from each project's public documentation and tested against
> local mock servers. They have not yet been tested enough against real
> installations. Please report problems.

On the *Sources* page, **directly on the PC (`127.0.0.1`)**, you can add AI
engines from a fixed list of types. Each engine needs a name and an address of the
form `http://127.0.0.1:<port>` or `http://localhost:<port>` — other hosts,
HTTPS, paths and command fields are not accepted. An optional API key file
(absolute path) is sent as a Bearer token and never shown. Up to 10 engines,
several of the same type are fine. locAIdash suggests Ollama (port 11434) and
LM Studio (port 1234) when they answer a read-only request on their default port.
Each change is written to `config.json` (key `engines`) with a timestamped backup
and applies right away. Admins on any device can turn engines on or off and
reorder them like other sources.

| Type | Status and model list | Load / unload from locAIdash | Documented API used |
| --- | --- | --- | --- |
| Ollama | yes | yes | `GET /api/ps`, `GET /api/tags`; load `POST /api/generate` with an empty prompt and `keep_alive: -1`; unload `keep_alive: 0` |
| llama-swap | yes | yes | `GET /running`, `GET /v1/models`; load by a 1-token chat request naming the model (on-demand loading); unload `POST /api/models/unload` |
| LM Studio (0.4.0+) | yes | yes | `GET /api/v1/models`; `POST /api/v1/models/load`, `POST /api/v1/models/unload` |
| llama.cpp server | yes | no | `GET /v1/models` (the served model) |
| OpenAI-compatible | yes | no | `GET /v1/models` (the served model) |

- **Only one engine holds a model.** Before a model is loaded anywhere,
  locAIdash checks every other engine — Basalt, Strata and all added engines. If
  one holds a model, it asks first and then unloads or stops it through its
  official mechanism (Basalt and Strata through their existing scripts). A
  llama.cpp server or OpenAI-compatible server that serves a model cannot be
  unloaded from here, so it blocks loading elsewhere until you stop it yourself.
  If a model's VRAM estimate exceeds the whole GPU memory, you get a warning (no
  block), because engines such as Basalt can run parts of a model in system RAM.
- **The one-engine lock can be switched off** for machines with enough VRAM:
  checkbox under the lock line on the home screen, or *Sources* page → *Only one
  engine holds a model*, with a `config.json` backup (key `engine_exclusive`,
  default `true`). Admins can change it from any device, including a phone
  (with the same confirmation); family sees the checkbox read-only. When it is
  off, locAIdash does not stop or unload any other engine before a load, and
  Basalt and Strata may run at the same time. The VRAM check still runs: if the
  VRAM in use plus the new model's estimate exceeds the GPU memory, you get a
  warning (no block).
- **Speed test** works with every engine that serves the OpenAI-compatible
  `/v1/chat/completions` endpoint, when no Basalt or Strata model is loaded.
- **Strata is unchanged**: current model shown, start button, stop through the
  existing script, no model selection.
- Roles apply as usual: loading needs admin, or family with
  `roles.family_can_start_models`; unloading needs admin.
- In test mode (`dry_run`), load and unload only show the exact requests that
  would be sent.

## Custom status tiles (experimental)

> [!WARNING]
> **Experimental, not yet sufficiently tested.**

On the *Sources* page, **directly on the PC (`127.0.0.1`)**, you can add status
tiles from four fixed check types. They appear in the *Status* section with a
traffic light and the response time. Tiles are **display only**: there are no
restart buttons and no command fields.

| Type | Target | Check (read-only, with timeout) |
| --- | --- | --- |
| HTTP | `http://127.0.0.1:<port>/path` or `http://localhost:<port>/path`, optional expected status code | `GET`, no redirects, 3 s; green = expected code (or 2xx/3xx), amber = other answer |
| TCP port | `127.0.0.1:<port>`, `localhost:<port>` or just the port | TCP connect, 2 s |
| Windows service | service name (letters, digits, `_ . -`) | `sc.exe query <name>`, 5 s |
| Process | program name such as `ollama.exe` (letters, digits, `_ . -`) | `tasklist.exe` filter by image name, 5 s |

Up to 20 tiles. Every value is strictly validated, commands are started with an
argument list (no shell), and each write to `config.json` (key `tiles`) makes a
timestamped backup first. Admins can turn tiles on or off and reorder them on any
device (also the phone); family devices see the tiles read-only like the rest of
the status.

## Install as an app

Open locAIdash on the phone and choose *Add to Home screen* (Android: browser menu
→ *Install app*; iPhone: Share → *Add to Home Screen*). The phone must trust the
locAIdash certificate (see [HTTPS](#https)), otherwise the browser does not allow
the service worker.

## Test mode (dry run)

With `"dry_run": true` in `config.json`, locAIdash never starts or stops anything.
Every action, the speed test and the backup only report what they would do,
including the exact predefined commands. This is useful for trying the dashboard
or testing changes.

## Password and lockout

Paired devices sign in with their own key (see [Security model](#security-model));
the shared password is used by the PC itself (`127.0.0.1`) and as an optional
fallback for admin devices. Use a long password (at least 16 characters) stored in
the file pointed to by `password_file`.

- 5 failed password attempts from one IP lock that IP for 15 minutes.
- 30 failed password attempts overall lock all password sign-ins that are not from
  the PC itself for 15 minutes.
- Sessions last 12 hours (`session_hours` in `config.json`). They are kept in
  memory only: when locAIdash restarts, all sign-ins are forgotten. Paired
  devices then sign in again automatically with their key; the PC needs its
  password again.
- Cookies are HttpOnly, SameSite=Strict, and Secure.

The password file is plain text on disk. Keep it outside the repository folder
and let only your own Windows account read it (for example with
`icacls <datei> /inheritance:r /grant:r "%USERNAME%":F`).

## CSRF and browser protections

- Every state-changing POST needs a per-session CSRF token.
- Sign-in and pairing use a double-submit token (`lcsrf`).
- Cross-origin POSTs are rejected.
- A strict Content-Security-Policy with per-page script nonces is set.
- `allowed_hosts` protects against DNS rebinding. Keep it set to the
  addresses and names you use: if it is empty and locAIdash binds to anything
  other than localhost, it logs a warning at startup.

## Resource use

The server is a single Python process (started with `pythonw`, no console window).
It typically uses around **35 MB of RAM**. Live metrics are polled only while a
browser page is open. For the history graphs, one `nvidia-smi` query runs every
30 seconds in the background (`history.interval_s`).

## Configuration

See `config.example.json` for a complete template. Important keys:

| Key | Meaning |
| --- | --- |
| `port` | Listen port (default `8098`) |
| `bind` | Bind address (default `0.0.0.0`, still filtered by `allowed_networks`) |
| `python_exe` | Path to `pythonw.exe` |
| `password_file` | Path to the password file, **outside** this folder |
| `allowed_networks` | CIDR ranges that may connect (loopback + your LAN or VPN) |
| `allowed_hosts` | Hostnames and IPs allowed in the `Host` header and on the certificate |
| `paths` | Locations of Basalt, Strata, Open WebUI, and related tools |
| `tls.enabled` | Must stay `true` for HTTPS |
| `tls.cert` / `tls.key` | Server certificate and key (default under `data/tls/`) |
| `tls.ca` | Public CA certificate offered at `/ca.crt` (default `data/tls/locaidash-ca.crt`) |
| `tls.extra_san` | Extra DNS names for the certificate, for example `my-pc` |
| `pair_host` | Host name used in the pairing QR code (default: first non-local `allowed_hosts` entry) |
| `roles` | `family_can_start_models`, `family_can_speedtest` (both `false` by default) |
| `history` | `interval_s` (default 30) and `hours` (default 6) for the graphs |
| `vram_overhead_mib` | Added to the model file size for the VRAM estimate (default 1500) |
| `vram_estimates_mib` | Optional fixed VRAM estimates per model file |
| `backup` | `script`, `args` and `target_dir` of your own backup script (optional); `options` maps the backup dialog's checkboxes onto your script's switches (`basalt_all`, `qwen_skip`, `wsl`) |
| `dry_run` | `true` = test mode, nothing is started or stopped |
| `sources` | `order` and `disabled` (list of source ids), normally set on the *Sources* page |
| `paths.basalt_models_dir` | Basalt model folder (default `<basalt_root>\models`) |
| `paths.opencode_desktop` | Path to the OpenCode desktop app `OpenCode.exe` (default: `%LOCALAPPDATA%\Programs\ai.opencode.desktop\OpenCode.exe`) |
| `tiles` | Custom status tiles (experimental): list of `id`, `type` (`http`, `tcp`, `service`, `process`), `name`, `target`, optional `expect`; normally set on the *Sources* page |
| `engine_exclusive` | `true` (default) = only one engine holds a model; `false` = lock off, VRAM check only warns. Changeable on the home screen or the *Sources* page by an admin (including from a phone) |
| `engines` | Added AI engines (experimental): list of `id`, `type` (`ollama`, `llamaswap`, `lmstudio`, `llamacpp`, `openai`), `name`, `base_url` (`http://127.0.0.1:<port>`), optional `api_key_file`; normally set on the *Sources* page |
| `ui.hide` | Dashboard areas to hide: any of `overview`, `engines`, `services`, `history`, `logs`; empty (default) = all visible. Normally managed by an admin on the *Sources* page (card *Areas*); the hero and message banners always stay visible |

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
licenses of the optional integrations) are documented in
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
Created with the help of Grok Bot. Large parts of this project were written with the
help of an AI assistant (Grok Bot). The logo was created with an AI image
generator (Created with Grok Bot). Recent fixes and tests were done with OpenCode and
the Qwen4 35B A3B (Basalt) model. The code was reviewed and tested by the maintainer.

### Trademarks
Basalt, Strata, Open WebUI, SearXNG, OpenCode, Ollama, llama.cpp, llama-swap,
LM Studio, OpenAI, Ko-fi, NVIDIA, AVM/Fritz!Box, GitHub and other names are trademarks of their respective owners. They are used only to
describe compatibility. locAIdash is not affiliated with or endorsed by them.
See also [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Contributing and security
See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) and
[CHANGELOG.md](CHANGELOG.md).

## Support

[Buy Topse a coffee on Ko-fi](https://ko-fi.com/topse) if you would like to support
development (voluntary; no entitlement to features, support or a different license).
