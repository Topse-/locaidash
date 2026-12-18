# AGENTS.md - install locAIdash with an AI assistant

This file is written for **AI coding agents** (OpenCode, Claude Code, Codex and similar) that help a
**non-technical user** install locAIdash on **Windows**. Work through the steps in order, one at a time.
Talk to the user in their own language, in short plain sentences, and tell them what you are about to do
before you do it. Humans: you can also just read this as a checklist; the full documentation is in
[README.md](README.md) (English) and [README.de.md](README.de.md) (Deutsch), with detailed topic pages in
`docs/en/` and `docs/de/` (setup, configuration, dashboard, services, chat, library, access, security).

locAIdash is a small dashboard (Python standard library only, one file `locaidash.py`) that shows and
controls a local AI stack (Basalt, Strata, Open WebUI, SearXNG, OpenCode) from a phone, inside the home
network (LAN) or over the user's own VPN. All commands below run in **PowerShell** on the user's PC.

## Hard rules (read first, they override everything else)

1. **Never expose anything to the internet.** No port-forwarding on the router, no tunnels, no public
   URLs, no "Any"/Public firewall profile, no `allowed_networks` entry like `0.0.0.0/0`. locAIdash is for the
   LAN or a private VPN only. If the user asks for access from outside, point them to their own VPN (for
   example the router's VPN) and stop there.
2. **You must never print passwords, keys or tokens**: not the dashboard password, not `*.key`, `*.pw`,
   `*.pfx`, API-key files, `devices.json`, cookies, or the contents of `data\`. Create secrets straight
   into files without echoing them, and tell the user only the file's location. If a command might print
   a secret, do not run it.
3. **Back up before changing any existing file** (copy it to `<name>.bak-<yyyy-MM-dd_HHmmss>` next to it).
   Never overwrite a file of the user's without a backup. Never delete anything without asking first.
4. **Ask before: the firewall rule, autostart, installing software (Python, Git, Open WebUI), deleting or
   moving anything, and anything that starts or stops the user's AI programs.** Ask in plain words, wait for
   a clear "yes", and do only that one thing.
5. Do not load models, shut down or restart the PC, or stop programs the user is working with.
6. Keep everything local: do not upload `config.json`, certificates, logs or screenshots anywhere, and
   do not paste the user's IP addresses, host names, paths or e-mail into chats, tickets or commits.
7. Do not edit `locaidash.py`, the UI or the scripts to "make something work". If something does not
   work, use the troubleshooting section, or tell the user what you found.
8. Never commit `config.json`, `data\`, `logs\` or certificates (they are git-ignored on purpose).

## 1. Check the prerequisites

Run these checks and tell the user what is missing. Install nothing without asking (rule 4).

```powershell
[Environment]::OSVersion.Version          # Windows 10 or 11
python --version                          # needs 3.10 or newer (standard library only, no pip packages)
py -3 --version                           # alternative if "python" is not found
Get-Command pythonw.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source
git --version                             # optional (only needed to clone)
Test-Path 'C:\Program Files\Git\usr\bin\openssl.exe'   # openssl comes with Git for Windows
nvidia-smi                                # optional: GPU numbers on the dashboard
```

- "Python was not found; run without arguments to install from the Microsoft Store" is only the Windows
  app alias, not a real Python. Offer to install Python 3.12 (`winget install Python.Python.3.12`) and wait
  for permission. Note the full path of `pythonw.exe` of the Python that works (needed as `python_exe`).
- `openssl` is needed for the certificate (Git for Windows ships one; `make-cert.ps1` finds it).

## 2. Get the files

Use the repository address or ZIP the user gives you. Ask where to put the folder (default idea:
`C:\locaidash`; avoid system folders and cloud-synced folders such as OneDrive).

```powershell
git clone <repository-url> C:\locaidash        # or unpack the ZIP into C:\locaidash
cd C:\locaidash
```

If the folder already exists and is in use, stop and ask (rule 3, do not overwrite).

## 3. Ask the user (collect all answers first)

Ask these questions in plain words and note the answers; never guess paths.

1. Which network should be allowed? Show the PC's addresses with `ipconfig` (look for the IPv4 address of
   the Wi-Fi/LAN adapter, usually `192.168.x.y`) and propose the matching `/24` subnet, for example
   `192.168.1.0/24`. Only private ranges (`10.`, `172.16-31.`, `192.168.`) or the user's VPN subnet.
2. Which names or addresses will the user type on the phone (the PC's LAN address, maybe the PC name)?
3. Which of these are installed, and where? **Skip what they do not have**; missing sources simply show
   as "not found" on the dashboard.
   - Basalt folder (`paths.basalt_root`), Strata (`paths.strata_desktop`),
   - Open WebUI folder (`paths.owui_dir`) with a Python venv that contains `open-webui.exe`,
   - the folder with their own helper scripts (`paths.tools_dir`) for OpenCode and SearXNG.
4. Is the default port 8098 fine?
5. Should family members get access later (they get the *Familie* role, see step 11)?

## 3a. Detect paths first, then ask (minimal manual entry)

Before you ask the user for any path, detect the common ones and show the result: Strata at the default
`%LOCALAPPDATA%\Programs\Strata\strata-desktop.exe` (and `%LOCALAPPDATA%\Strata\terminal\current\bin\strata.cmd`),
a Basalt folder that contains `bin\basalt.exe`, an Open WebUI folder with its venv, `opencode.exe` (PATH or the usual install
folders), Python, Git/openssl, and the tools folder for the templates. Ask only for what is not found or ambiguous. Show the
found paths to the user and get a confirmation **before** you write `config.json`. The manual route (editing `config.json`
by hand) stays documented in the configuration pages (`docs/en/configuration.md`,
`docs/de/configuration.md`).

## 3b. Core scope, templates and the WSL module

The core is Windows-only: Basalt, Strata, Open WebUI, SearXNG and OpenCode Phone. WSL (Odysseus, WSL Ollama, ...) is an
optional module and **off by default**: only set `"wsl": {"enabled": true}` (`wsl.enabled`) if the user asks for it. Without it there are no
`wsl.exe`/docker calls, no WSL status rows and no `wsl --shutdown` in AI Full Stop. Copy the neutral scripts into the tools
folder (`paths.tools_dir`) only for the sources the user has, and only if the user has no working script already:
`templates/opencode/` (`OpenCode-Server-start.ps1`/`-stop.ps1`, picks up the Strata API key automatically; the key is never
printed), `templates/searxng/` (`SearXNG-start.ps1`/`-stop.ps1`), `templates/strata/Strata-stop.ps1` (the Strata start stays the
official exe). Copy the matching `*.config.example.json` to `*.config.json` if the defaults do not fit. Buttons report a missing
script at once and point here. Firewall rules and autostart: only after asking (rules 4, steps 9 and 10).
`basalt-model.py` (used by the Basalt buttons) is not part of locAIdash and must be in the Basalt folder. A neutral copy
with multi-config support lives in `templates/basalt/` (copy it into `paths.basalt_root` and adjust the settings at the
top; see `templates/basalt/README.md`).

## 4. Create `config.json`

```powershell
Copy-Item .\config.example.json .\config.json      # only if config.json does not exist yet; otherwise back it up first
```

Edit `config.json` with a JSON-aware tool (for example Python's `json` module), not by blind text
replacement, and keep the file valid JSON. Set at least:

- `port`, `python_exe` (full path to `pythonw.exe`), `password_file` (step 5),
- `allowed_networks`: `127.0.0.0/8`, `::1/128` and the subnet from step 3,
- `allowed_hosts`: `127.0.0.1`, `localhost`, `::1` and every address or name the user will type,
- `paths`: only the entries the user has; remove the example values that do not apply,
- `tls.extra_san`: the PC name and any extra DNS names (optional).

The example file also contains sample entries for `engines`, `tiles`, `vram_estimates_mib`, `backup`
and `links`. **Remove or empty the ones the user does not use** (do not leave `YOUR_USER`
placeholders or example IPs in place). Check the result:

```powershell
python -c "import json; json.load(open('config.json', encoding='utf-8-sig')); print('config.json is valid')"
```

`config.json` is git-ignored. Never commit it and never paste it into a chat.

## 5. Create the password file (without showing it)

Pick a place **outside** the repository folder, for example `%USERPROFILE%\locaidash-secrets\password.txt`.
Generate a random password of at least 24 characters directly into that file, without printing it:

```powershell
$dir = Join-Path $env:USERPROFILE 'locaidash-secrets'
New-Item -ItemType Directory -Force $dir | Out-Null
python -c "import secrets,sys; open(sys.argv[1],'w',encoding='utf-8').write(secrets.token_urlsafe(24))" (Join-Path $dir 'password.txt')
icacls $dir /inheritance:r /grant:r "$($env:USERNAME):(OI)(CI)F" | Out-Null
```

Set `password_file` in `config.json` to that path. Tell the user where the file is and that they can open it
themselves when they need the password for the sign-in on the PC. Never display it (rule 2). If a password
file already exists, keep it.

## 6. Create the certificate and install it on the phones

```powershell
powershell -ExecutionPolicy Bypass -File .\make-cert.ps1
```

It creates a small private CA plus a server certificate in `data\tls\` and copies the public CA certificate to
the Desktop as `locaidash-cert.crt`. The printed SHA-256 fingerprint of the public certificate may be shown
to the user. The private keys stay in `data\tls\` (rule 2).

Phones install the **public** CA through the dashboard itself: after the first start (step 8) open
`https://<pc-address>:<port>/` on the phone, accept the warning once and tap *Download certificate* (it
serves only the public CA at `/ca.crt`). The section "Install the certificate on your phone" in
`docs/en/security.md` (German: `docs/de/security.md`) has the
Android and iPhone steps. Without the certificate everything still works, the browser just warns.

## 7. Open WebUI templates (only if the user has Open WebUI)

The repository ships neutral, non-interactive scripts in `templates/open-webui/`:
`start-owui.ps1`, `stop-owui.ps1` and `owui.config.example.json`. The dashboard's Open WebUI buttons call
`start-owui.ps1` / `stop-owui.ps1` in `paths.owui_dir`. If they are missing the dashboard says so and points
here.

1. Find the Open WebUI folder (`paths.owui_dir`) and its venv: `<folder>\.venv\Scripts\open-webui.exe`
   must exist. If Open WebUI is not installed, do **not** install it unless the user asks (it is a separate
   program; ask before running `pip install open-webui` in a new venv).
2. If `start-owui.ps1` or `stop-owui.ps1` already exist there, **back them up** first (rule 3), and tell the
   user the old scripts are kept as `.bak-...` files.
3. Copy the templates:

   ```powershell
   Copy-Item .\templates\open-webui\start-owui.ps1, .\templates\open-webui\stop-owui.ps1 <owui_dir>\
   Copy-Item .\templates\open-webui\owui.config.example.json <owui_dir>\owui.config.json   # only if it does not exist
   ```

4. Edit `<owui_dir>\owui.config.json` if needed: `venv_dir` (default `.venv`), `data_dir`, `port`
   (default 3000) and `host`. Keep `host` at `127.0.0.1` unless the user wants Open WebUI on the LAN
   (family on other devices); then ask, set `0.0.0.0`, and mention that the firewall must allow it only
   for the LAN (ask, step 9; never port-forward). Do not put keys or passwords in this file; API
   connections are set in Open WebUI's own admin page.
5. Test only after the user agrees to start Open WebUI (rule 4):

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File <owui_dir>\start-owui.ps1; "exit code: $LASTEXITCODE"
   ```

   Exit codes: `0` ready (or already running), `2` invalid settings, `3` `open-webui.exe` not found,
   `4` port used by another program, `5` Open WebUI exited early (the last log lines are printed),
   `6`/`7` timeout (port never opened / `/health` never answered). Start-up can take a minute.
   Logs: `<owui_dir>\logs\owui-<timestamp>.out.log` and `.err.log`. Stop with `stop-owui.ps1`; it only stops
   the Open WebUI process (never other Python programs).

For OpenCode and SearXNG the dashboard expects the scripts `OpenCode-Server-start.ps1`,
`OpenCode-Server-stop.ps1`, `SearXNG-start.ps1` and `SearXNG-stop.ps1` (and `Strata-stop.ps1`) in
`paths.tools_dir`. Neutral templates for these exist in `templates/opencode/`, `templates/searxng/` and
`templates/strata/` (step 3b): copy them there only if the user has no working script already. Do not
invent other scripts. If the user has none and no templates were copied, those buttons simply report
"not found".

## 8. First start and check

```powershell
powershell -ExecutionPolicy Bypass -File .\start-locaidash.ps1 -Browser
```

It starts locAIdash hidden in the background (`pythonw`) and opens `https://127.0.0.1:<port>/`. Check:

```powershell
Get-NetTCPConnection -LocalPort <port> -State Listen | Select-Object LocalAddress, LocalPort
Get-Content .\logs\locaidash-actions.log -Tail 20     # if it does not answer
```

To try the buttons without any effect, set `"dry_run": true` in `config.json` and restart; set it back to
`false` when done. Stop locAIdash with `.\stop-locaidash.ps1` (it stops only its own process).

## 9. Firewall (ask the user first, rule 4)

Without a firewall rule phones on the LAN cannot reach the dashboard. Explain it simply: "This allows
devices in your home network to open the dashboard on this PC, and nothing else. It needs administrator
rights." Only after a clear yes:

```powershell
powershell -ExecutionPolicy Bypass -File .\firewall-locaidash.ps1     # must run in PowerShell as Administrator
```

The rule is inbound TCP on the locAIdash port, **Private profile only**, limited to the networks in
`allowed_networks`. If your shell is not elevated, tell the user to open *Windows PowerShell (Administrator)*
and paste that one command; do not try to bypass UAC. Never change the rule to *Any* or *Public* and never
forward the port on the router (rule 1). Any other firewall change (for example for Open WebUI on port 3000)
needs its own explicit yes.

## 10. Autostart (ask the user first, rule 4)

Ask: "Should locAIdash start by itself when you sign in to Windows?" Only after a yes:

```powershell
powershell -ExecutionPolicy Bypass -File .\install-autostart.ps1
```

It creates one Startup-folder shortcut ("locAIdash Autostart"); it does not touch other autostart entries.
To undo: delete that shortcut (ask first).

## 11. Pair the user's devices

1. On the phone (same Wi-Fi or the user's VPN) open `https://<pc-address>:<port>/` and tap *Request access*;
   the phone shows a 6-digit code. (Or scan the QR code on `/devices`.)
2. On the PC open `https://127.0.0.1:<port>/devices`, sign in with the password from step 5 (the user types
   it, you do not), and approve the code. Approval works only on the PC itself.
3. **The role select defaults to "admin".** For every device, ask the user whether it is theirs (admin) or a
   family member's. For family devices change the role to **Familie** *before* approving (it can also be
   changed later with *Rolle setzen*). Admins can shut down, restart and see logs; *Familie* can only look
   (and optionally start models or run the speed test, both off by default in `config.json` `roles`).
4. After approval the phone gets its own key and signs in without a password. Revoking a device on
   `/devices` makes its key worthless at once.

## 12. Final verification (tell the user the result in plain words)

- [ ] `https://127.0.0.1:<port>/` opens on the PC and shows the dashboard after sign-in.
- [ ] A phone opens `https://<pc-address>:<port>/` (no certificate warning once the CA is installed).
- [ ] The phone is paired with the intended role (Familie for family devices).
- [ ] Sources that exist show *found*; missing ones show *not found* (that is fine).
- [ ] If Open WebUI templates were installed: the dashboard's Open WebUI start button works, or says
      clearly why not.
- [ ] No port-forward exists on the router; the firewall rule (if created) is Private-only.
- [ ] You did not print or send any secret, and `config.json` is not committed.

Finish with a short summary: what was installed where, the location of the password file, how to stop
locAIdash, what you did *not* do (for example firewall or autostart, if declined).

## 13. Troubleshooting

| Symptom | Likely cause and fix |
| --- | --- |
| Browser warns about the certificate | Normal until the CA is installed on that device (step 6). Check that the address typed is in `allowed_hosts` and was present when `make-cert.ps1` ran; if you added names later, run `make-cert.ps1 -Renew` and restart. |
| Phone cannot connect at all | Firewall rule missing (step 9, ask first), wrong subnet in `allowed_networks`, wrong address, or phone on mobile data instead of Wi-Fi/VPN. `http://` does not work, use `https://`. |
| Page loads but is refused | The address typed is not in `allowed_hosts`, or the phone's network is not in `allowed_networks`. Fix `config.json`, restart locAIdash. |
| `start-locaidash.ps1` says the port is in use | locAIdash may already run (stop it with `stop-locaidash.ps1`) or another program uses the port; pick another `port`. |
| `python` is not found | Only the Windows app alias is present; install Python after asking (step 1). |
| `make-cert.ps1` says openssl not found | Install Git for Windows (ask first) or put an `openssl.exe` in PATH. |
| Open WebUI button: "Startskript nicht gefunden" | Copy the templates (step 7). |
| Open WebUI button: "Start abgebrochen ... Code N" | The message contains the last log lines. See the exit-code list in step 7; full logs are in `<owui_dir>\logs\`. Code 3 = wrong `venv_dir`, 4 = port 3000 used by another program. |
| A source shows "not found" | The path in `config.json` `paths` is wrong or the program is not installed. Fix the path or ignore it. |
| Pairing page keeps asking | Cookies cleared or revoked device: pair again (step 11). |

When something is unclear, stop and ask the user instead of guessing. When you change a file, say which one.