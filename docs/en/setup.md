# Setup

Related pages: [Configuration](configuration.md) · [Security](security.md) ·
[Phone and access](access.md)

## Requirements

- Windows 10 or 11
- Python 3.10+ (standard library only — no pip packages)
- NVIDIA driver (`nvidia-smi`) for GPU metrics
- The helper scripts for the dashboard's service buttons — they ship in `templates/` and are **not installed
  automatically**: you or an AI assistant copy them into the folders configured in `config.json` (`paths`),
  see [Scope, WSL module and script templates](#scope-wsl-module-and-script-templates)
- `openssl` to create certificates (ships with [Git for Windows](https://git-scm.com/download/win))

## Setup

1. Copy `config.example.json` to `config.json` and adjust paths, subnet, host
   addresses, and links. Use your real LAN or VPN subnet in `allowed_networks`
   and the addresses you will type in the browser in `allowed_hosts` (for example
   `192.168.1.10` or `my-pc`). All keys: [Configuration](configuration.md).
2. Create a password file (at least 24 characters) **outside** this folder and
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

   Details: [Firewall](security.md#firewall).
5. Start locAIdash and open the local page:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start-locaidash.ps1 -Browser
   ```

6. Pair your phone (see [Device pairing](access.md#device-pairing)). The phone gets its own
   key and signs in without a password. To remove the browser warning, install the
   public CA certificate on the phone (see [HTTPS](security.md#https)).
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
dashboard reads. Existing scripts are not silently overwritten; a backup is required before a template replaces
one:

| Service | Template in the repo | Where locAIdash expects it on the user's computer |
| --- | --- | --- |
| OpenCode Phone | `templates/opencode/OpenCode-Server-start.ps1`, `OpenCode-Server-stop.ps1` | `paths.tools_dir` |
| SearXNG | `templates/searxng/SearXNG-start.ps1`, `SearXNG-stop.ps1` | `paths.tools_dir` |
| Strata (stop; optional start) | `templates/strata/Strata-stop.ps1`, `templates/strata/Strata-start.ps1` | `paths.tools_dir` for the stop; the optional start script lives at the path set in `paths.strata_start` |
| Open WebUI | `templates/open-webui/start-owui.ps1`, `stop-owui.ps1` | `paths.owui_dir` |
| Basalt (model helper) | `templates/basalt/basalt-model.py` | `paths.basalt_root` |
| Backup and restore (optional, restore experimental) | `templates/backup/` (whole folder) | any stable folder; the paths go into `backup.script` and `backup.restore_script` |

Each template folder also has a `*.config.example.json`: copy it to `*.config.json` next to the script only if the
defaults do not fit. The OpenCode template takes engine and model automatically from the running model (Basalt
first — no API key needed; otherwise the newest Strata instance file) and never prints the Strata key — it lives
only as an environment variable of the server. With no model running anywhere the start refuses (exit code 7) with
a clear message. Switches for that: `basalt_pickup` and `basalt_helper` (model registration via
`basalt-model.py ensure-opencode`), alongside `strata_pickup`.
A button whose script is missing reports it at once and points to `templates/`. If you set up by hand instead of
with an AI assistant, edit `config.json` yourself (see `config.example.json`); the assistant detects common paths
first and only asks for the rest.

**Backup and restore template.** `templates/backup/` contains a neutral backup script and an **experimental** restore
script (Python standard library only, no other programs):

1. Copy the whole folder to a stable place, copy `backup.config.example.json` to `backup.config.json` and enter your
   folders and the target.
2. Set `backup.script`, `backup.target_dir` and `backup.selectable: true` in `config.json`, and `backup.restore_script` if
   you want the restore entry.
3. Run a backup from the ⚙ menu and read its result.
4. Before the first real restore: make your own separate copy of your data, then choose the **dry run**. It writes nothing
   and shows which files are new, changed or identical. A real restore needs the word `RESTORE`, keeps a copy of every
   file it overwrites under `pre-restore` in the backup target, and never deletes your own files.

<p align="center">
  <img src="../../docs/screenshots/backup-dialog.png" alt="Backup dialog with the selectable parts and their sizes" width="360">
</p>
<p align="center">
  <sub><b>Backup dialog</b> — choose the parts and compare their size with the free space</sub>
</p>

The dialog always calls the settings part *Settings and keys*. This template leaves known key files out; your own
script may include them.

The restore window asks these questions:

| Question in the window | Answer |
| --- | --- |
| `Which parts? …` | Numbers separated by commas, for example `1,3`; `a` for all; Enter alone ends without doing anything |
| `Type RESTORE to continue` | `RESTORE` in capitals starts the real restore, anything else cancels |
| `Press Enter to check again, or q to stop` | Close the named program and press Enter, or stop with `q` |
| `Type "closed" to continue, or q to stop` | Check that Open WebUI is closed, then type `closed` |

The backup is **not encrypted**. Known key and password files are left out by their names and listed in the protocol,
but chats in databases or access data inside settings files can still be in it, so keep it on a drive you trust. The
restore was tested with sample data; databases and settings at their original places have not been tried yet. Details:
[template README](../../templates/backup/README.md).

## Install with an AI assistant

Prefer not to do the setup by hand? Let an AI coding assistant (OpenCode, Claude Code, Codex and similar)
do it together with you. [`AGENTS.md`](../../AGENTS.md) is written for such assistants: it walks a non-technical
user step by step through the prerequisites, `config.json`, the password file, the certificate (and
installing the CA on phones via `/ca.crt`), the Open WebUI scripts, the first start, device pairing
(family devices get the *Familie* role) and troubleshooting. Open the locAIdash folder in your assistant
and ask it to "install locAIdash following AGENTS.md".

The guide has hard rules for the assistant: it never exposes anything to the internet or forwards a port, never
prints passwords or keys, backs up files before changing them, and asks you before it touches the firewall
(`firewall-locaidash.ps1`), sets up autostart (`install-autostart.ps1`) or deletes anything.

**Open WebUI templates.** [`templates/open-webui/`](../../templates/open-webui/) contains neutral start and stop
scripts (`start-owui.ps1`, `stop-owui.ps1`, `owui.config.example.json`) that the dashboard's Open WebUI
buttons use. Copy them into your Open WebUI folder (`paths.owui_dir`). They need no console and no prompts,
start `open-webui.exe serve` in the background with a clean Python environment, write logs and a pid file,
wait for the port and `/health`, and report distinct exit codes. If the script is missing, the dashboard says
so at once and points to the templates; if it crashes, the button shows the exit code and the last log lines
instead of waiting three minutes. See the [template README](../../templates/open-webui/README.md).

## Start and stop

```powershell
.\start-locaidash.ps1          # start in the background (pythonw, no window)
.\start-locaidash.ps1 -Browser # start and open https://127.0.0.1:<port>/
.\stop-locaidash.ps1           # stop only this locAIdash process
```

`start-locaidash.ps1` reads the port, TLS setting, and Python path from
`config.json`. If the port is already in use, it leaves the running process alone
and only opens the browser when `-Browser` is set.

## Test mode (dry run)

With `"dry_run": true` in `config.json`, locAIdash never starts or stops anything.
Every action, the speed test and the backup only report what they would do,
including the exact predefined commands. This is useful for trying the dashboard
or testing changes.