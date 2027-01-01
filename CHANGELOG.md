# Changelog
All notable changes are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
versioning: [SemVer](https://semver.org/).

## [Unreleased]

## [0.40.0] - 2027-01-01

### Added

- History: ranges of 24 hours, 7 and 30 days next to 1, 3 and 6 hours,
  stored as 10-minute averages and maximums in `data/metrics-long.json`.
- History: electricity for today, 7 and 30 days, with the cost in euros when
  `history.price_ct_kwh` is set. GPU and CPU are measured; `history.base_w`
  adds a fixed allowance for the rest of the PC.
- History: outages of Basalt, Open WebUI, SearXNG and OpenCode (Phone) with
  start and duration, and whether locAIdash acted on the service itself.
- Benchmark tab: model comparison table (`data/model-compare.json`) with the latest
  speed test, the load time of successful Basalt/Strata starts, a VRAM estimate
  for known models and a per-model note (admin only, max. 200 characters).
- Own links: personal bookmarks (`data/links.json`, max. 20) on the Controls
  tab, managed on the Sources page (admin only); family devices only receive
  links marked "for family". The server never fetches the addresses.
- Warnings at the top of the dashboard when RAM, VRAM or GPU temperature
  stays at its limit (`alerts` in `config.json`, 0 switches one off).
- Basalt model settings: "Unload when idle" selection (off, 15, 30, 60, 120
  minutes) writes `idle-unload` to the model entry; *Off* removes the key. It
  applies at the next Basalt start, and *Original values* restores it, including
  "was not set".
- Logs: "Live" switch next to the log selection (admin only) reloads the
  chosen log every 3 seconds while the tab is open and the page is visible;
  it is off at every page load. Only the selected log is fetched, by its
  known label, and the view stays where the user left it unless they were
  at the end.
- Sources page: foldable "Help for messages" section with 18 German/English
  help entries for typical locAIdash messages (meaning, where the message
  comes from, what to do) and a client-side search field.
- Disk health: the system card lists the physical disks Windows reports
  (number, media type, size, state) below the drive view, queried in a
  background thread at start and every 6 hours (`Get-PhysicalDisk`, no
  administrator rights). Unknown values and failed queries show "unknown",
  never "OK"; a state away from OK is written to the action log once per
  disk. Wear, temperature and error counts
  (`Get-StorageReliabilityCounter`) need administrator rights and are not
  read.
- Display settings: width (normal, wide, full) and height (normal, full) on the
  PC, also by dragging the lower right corner, and size (70 to 200 %) of the
  dashboard, remembered per device. On narrow screens the size is limited so
  that the menu stays reachable.
- OpenCode: a new admin-only tab works with the OpenCode background
  service on this PC — sessions list, messages, one-time approvals and forms,
  and start from the dashboard. The tab prefers the background service
  (registration `service.json`, validated loopback URL and listening pid) and
  falls back to the phone server; the desktop app and the phone do not need to
  be open. The start button runs the new admin action
  `opencode_service_start` (the CLI ships with the desktop app; hidden, no
  shell, waits for the registration). An open session can be shown full screen
  (button in the session head; the button or Esc leaves). Under the head a
  model button shows the current model of the session and switches it inline:
  the list comes from the session's own folder, the change applies from the
  next answer and only for this session; the list rows name the model too.
  A status line above the input shows whether the session is ready, waits for
  an answer or is working (model, current step, elapsed time) and lists running
  helper sessions. Tool calls and reasoning steps are folded into one line, and
  the details of an approval can be folded. The + button or pasting attaches up
  to four images per message, shrunk in the browser when needed; the server
  passes on image data only. The input grows with the text and stays above the
  phone keyboard.
  The server credential never leaves the process. Like the other areas it can
  be hidden via `ui.hide`.

### Changed

- The speed test and the model comparison moved from *History + Logs* to their
  own *Benchmark* tab. It can be hidden like the other areas.

- History: electricity and service outages stand side by side on wide screens.
  The live GPU load line is gone; the GPU load graph above it shows the same.

- Engine cards: the yellow lock notice is folded to "Lock active"; a tap shows
  the details. Each device remembers whether it was open.

- Engine update check: GitHub release metadata is now requested at startup
  and then about once a day while locAIdash runs. A version changed
  outside of locAIdash (for example in the Strata desktop app) shows up
  by itself within about a minute, without a request to GitHub.

- Engine cards: while the selected model is the one running, its green
  start button shows "Running", is disabled, and a hint line below the
  buttons explains to stop it first. Otherwise nothing changes.

- Model settings: "Read images" is always shown and can be switched on
  and off for Basalt and Strata. Basalt offers "on" only when the model
  file contains the image part. Parallel, KV and MTP on the Strata card
  are selection lists too, and the value of the last start is marked
  "last".

- READMEs and topic pages: a section about the OpenCode tab, renewed
  screenshots, and a security note that OpenCode can run commands on the PC.

- Model settings: selection lists have the same width, and the line for
  changed Basalt values now names the original ones ("Originally: ...").

### Fixed

- Power: standby from the dashboard no longer risks switching off the wake
  events of Windows, so Wake-on-LAN can wake the PC again. Shut down and
  restart now use `shutdown /sg` and `/g`: if Windows allows automatic
  sign-in after a restart, it signs in and locks at the next start, and
  locAIdash is reachable again without anyone at the PC.

- The two Strata update guard tests no longer need an installed Strata on
  the PC: they use an empty dummy strata.cmd like the refresh test does.

- Engine update check: a late answer from GitHub no longer replaces a
  newer local version that was read in the meantime.

- Notices such as the VRAM warning and the power countdown no longer flicker
  when several devices have the dashboard open.

## [0.30.0] - 2026-12-30

### Added

- Engine start visibility: while a Basalt or Strata start runs, the engine
  card shows "starting … <model> · for m:ss" with a spinner, and the other
  engine is marked locked right away. Every device sees the same state from
  the server (`engine_start` in `/api/status` — a live value attached to a
  copy, the cached payload stays untouched), so model name and elapsed time
  stay in sync; the start buttons stay disabled until the start ends.
- Basalt model settings: a *Thinking* selection (off, low, high, maximum) writes
  `reasoning-effort` to the model entry, with a backup and *Original values* like
  the other settings (needs Basalt 0.4.1 or newer). The documented default level is
  shown for Mistral 5 and Qwen4 (*high*). The choice applies from the next start
  to requests that name no level themselves. *Off* is not offered for Mistral 5 and
  Muse Glimmer, because Basalt treats it as *low* there.
- Strata model settings: the same *Thinking* selection (off, low, high, very high)
  for the model families that support it (Qwen4, Hy4, NemoChonk, Muse Glimmer).
  It applies to that start only and is passed to the start script as `-Effort`;
  the documented default is *high*. Users with their own copy of
  `Strata-start.ps1` need the new template.
- `updates.basalt` config key (default `true`): switches off only the Basalt
  part of the update feature. With `false` there is no GitHub request for
  Basalt, no Basalt update button, and the Basalt update action is refused
  with a clear message before anything runs, while the installed Basalt
  version stays visible and Strata is unaffected. The checkbox sits next to
  *Update check* in the update card on /settings and is saved through
  `/api/updates/toggle` (`{"basalt": false}`; non-boolean values are
  rejected); switching it back on triggers a fresh check when
  `updates.enabled` is on. Basalt Desktop is not supported; its users should
  switch this off. Note: this only hides the update function — it does **not**
  make locAIdash compatible with the Basalt desktop app.
- Per-model settings for Basalt and Strata (collapsible). Shown values come
  from the real launch and install files (Strata) or the saved choices. Missing
  values are marked *not set*; a suggested target value can be applied for the
  next start. A fit prediction compares the VRAM estimate with the available
  VRAM: green *fits* / red *does not fit*, *ran before* stays green. Basalt
  estimates from a configured value or file size plus overhead; Strata uses a
  hybrid: a configured `strata_models[].est_mib` value takes precedence,
  otherwise single-file models (`--model`) use file size, while pack models
  (`--pack`) and unresolved artifacts stay neutral without that value, since
  Strata offloads MoE experts to RAM. Basalt checkboxes save the selected
  values with a timestamped backup; insufficient-VRAM starts can offer
  configuration suggestions. Also: model recommendation with a held-model hint,
  benchmark types, RAM display and dynamic drive detection.
- Speed tests offer four benchmark types: *Text*, *Chat*, *JSON* and *Prefill*.
  The last 50 results are stored locally; the history list shows the last eight,
  newest first, and labels each entry with its benchmark type.
- Version number next to the Basalt and Strata titles, plus an update check at
  every start against the GitHub releases of both projects: one background
  request per repo, about five seconds per check, silent on any error. An
  *update available* row shows the new tag: Strata gets a button that runs
  `strata update` (admin, with confirmation), Basalt a link to its release
  page and an update button (below). The check is on by default
  (`updates.enabled`, default `true`) and can be switched off on /settings
  (admin). Strata's update is refused while Strata or Basalt is running.
- Basalt update button (admin, with confirmation): the Basalt row now updates
  Basalt itself, next to the release-page link. After confirmation locAIdash
  downloads the official Windows x64 archive of the latest GitHub release
  (`jesdga95/basalt`), checks its size and SHA-256 checksum and extracts it
  into a fresh staging folder that is always removed afterwards. Before
  anything is copied it backs up every overwritten file in `basalt_root` under
  `backup-v<old>-<time>` and never overwrites configurations
  (`basalt_config*.json`), `models/`, `basalt-model.py`, `last-model.txt`,
  `.venv`, `cuda-libs` or `backup-*` folders; if `uv.lock` changed it runs
  `uv sync` (may download Python packages from PyPI; refused up front without
  `uv`). It then verifies the installed version and `basalt.exe --help` and
  restores all backed-up files if anything fails. The update is refused while
  Basalt or Strata runs or while another update runs. Limits: the checksum
  comes from the same GitHub release, so a compromised GitHub account would
  pass it (the release signature is not verified), and Basalt Desktop is not
  updated.
- While an update started in locAIdash runs, the affected engine row shows
  *Update running …* with its step (download, installation, check) instead of
  the buttons, and the start buttons of both engines are disabled; status
  polling keeps working. Basalt and Strata share one update state, so only one
  update runs at a time.
- A clickable asterisk next to the Strata update notice opens a short explanation:
  the dashboard button updates Engine and Control, while the desktop app is updated
  separately in the Strata app. The dialog works in German and English and closes
  with the button, a backdrop click, or Escape.
- Basalt models that ran here before are marked green *ran before*, like Strata.
  Loaded Basalt model files are remembered in `data/basalt-ran.json` (local only);
  since Basalt can offload parts to RAM, such models stay green even when the VRAM
  estimate says they do not fit, and the recommendation no longer claims that no
  Basalt model fits while one is loaded or has run before.
- Strata models are discovered automatically from Strata's own run configs
  (`%LOCALAPPDATA%\Strata\install\strata-*.json`) and family tables (`setup.py`,
  read as text only, nothing is executed). Configured `strata_models` entries
  still win; a model is listed only if every `--model`/`--pack` path in its run
  config exists, and unknown families are skipped. New optional key
  `paths.strata_setup` points to `setup.py`.
- The backup item in the ⚙ menu shows the error lines of the last backup
  protocol (at most 5) and warns when the last backup is 7 days old or older.
- Selectable backup (`backup.selectable`, default `false`): the backup script
  can answer `-Liste` with one JSON line listing its backup parts (id, group,
  label, size, default) plus free space, and a backup can then run only the
  selected parts via `-Auswahl id1,id2`. The part list is served to admin
  devices only; without the setting the backup runs exactly as before.
- With `backup.selectable` on, the backup dialog lists the parts with their
  sizes, sums them against the free space, names what is *not included* and
  remembers the last choice on the device.
- Backup progress: while a backup runs, the ⚙-menu card shows a progress bar
  (percent, GB done/total, the script's label, elapsed minutes) when the
  script prints `##P|<doneBytes>|<totalBytes>|<label>` lines, and the finished
  run is announced once. Scripts without those lines behave exactly as before.
- Neutral backup template (`templates/backup/`, Python standard library only): backs up settings,
  tools, the Open WebUI data folder, single projects and models into a dated folder, with part
  selection and progress in the dashboard. Databases are copied through SQLite's backup function
  and checked. A missing source, a locked file or a failed copy is reported as an error. The
  backup is **not encrypted**; known key and password files are left out by name and listed in
  the protocol.
- **Experimental:** restore script in the same template. The dry run writes nothing. A real run
  needs the typed word `RESTORE`, verifies every stored file first, keeps a copy of each file it
  overwrites under `pre-restore`, never deletes the user's own files and never stops a program.
  Make your own copy of your data and start with the dry run.
- **Experimental:** optional restore entry (`backup.restore_script`, default empty). A real restore
  to the original place was tried with tool scripts only; databases and settings are untested
  there, so keep a separate copy of your data. On the PC itself only
  (admin + 127.0.0.1), the ⚙ menu offers *Restore from backup*, which opens the user's own
  interactive restore script in a new console window (*Dry run* or *Restore*, the latter adds
  `-Echt`); the dashboard never restores by itself.

### Changed

- The Sources page (/settings) is grouped into five collapsible sections:
  AI engines (with the exclusive lock and the add-engine form), services,
  custom tiles, updates and version, and view (hidden areas). Only *AI
  engines* is open by default; the open/closed state of every section is
  remembered per browser (`aib_src_sec` in localStorage). Arrows move a
  source only within its own group. The *show* checkboxes and the arrows now
  save at once like the other switches, so the page-wide save button is gone;
  if saving fails, the last saved state comes back. Forms with typed values
  keep their own save button. Messages stay visible at the bottom.
- Strata update status separates the Control (engine) update from the
  desktop-app update. The payload adds `control_local`, `control_latest`,
  `control_update` (true/false/null) and `app_update`. The installed
  Control version is read from `%LOCALAPPDATA%\Strata\components\control\<version>`
  (the `active.json` pointer when usable, else the highest valid version
  folder); the newest Control version comes from the
  `strata-control-<version>-windows-x86_64.zip` asset of the already-fetched
  release JSON, so no extra request is made. If Control is up to date but
  a newer desktop app is available, the row shows only the note *Engine up to date ·
  Desktop app: update to v… in the Strata app* (info asterisk kept, no
  update button, no stop-first hint); a running update still takes
  precedence, and a missing desktop executable no longer hides the Control
  verdict.
- Strata start template also passes through vision, parallel, kv and mtp
  (context was already passed on).
- Basalt stop only touches the Basalt of locAIdash's own `basalt_root`: a
  `basalt.exe` from another install (e.g. Basalt Desktop) or one whose executable
  path cannot be read is never stopped, and the dashboard reports that Basalt
  runs outside of locAIdash instead.
- Strata entries are marked red while the exclusive lock (`engine_exclusive`)
  blocks a start.
- The drive view can be hidden with *Show storage* in the gear menu; the choice
  is stored per device and defaults to on.

- Model settings: context choice (32k, 64k, 128k), a *permanent* note and an
  admin-only *Original values* button for Basalt, the VRAM taken at the last
  Basalt start, and remembered Strata choices per model and device.
- The backup selection lists the script's per-project items under their own
  "Projects" heading; a remembered "projekte" choice still selects all
  projects, and new projects default to checked.

### Fixed

- Strata models whose launch file names no family (Qwen4) are recognised as
  *ran before* again, and their settings show the values of the last start.
- Model settings: the selection lists for Basalt name the value that stays, for
  example *unchanged (low)*. For Strata the last used context and thinking level
  stay selectable and the empty entry is called *no preference*; before, a
  remembered choice was silently dropped at the next start.
- The Basalt VRAM estimate no longer counts the drafter with `spec: 0`
  and the vision part with `vision: off`, so models that fit are no
  longer marked as not fitting; models that offload parts to RAM are
  still estimated too high.
- The configured `ports.basalt` is now used everywhere instead of a fixed
  8080: service status, start and stop, the running-Basalt checks of both
  update actions, the start-wait and its message, and the `basalt-model.py`
  helper (it receives the port from locAIdash via `LOCAIDASH_BASALT_PORT`).
  If you keep your own copy of `basalt-model.py`, replace it with the new
  template when your port is not 8080.
- Starting another Basalt model while Basalt is running is now refused with a
  message to stop it first. The former in-place switch could fail with
  *404: model not found* when the models use different config files. Nothing is
  stopped automatically and no config value is changed.
- While a backup runs, the message bar at the bottom shows a live line with
  percent, size, elapsed time and a small bar, so the gear menu no longer has
  to stay open. The line disappears when the backup finishes.
- Stopping Strata now reports what actually happened (model unloaded, nothing
  was loaded, or still running) based on the state before and after the stop,
  instead of repeating the output of the stop script. A stop that leaves the
  model loaded is reported as an error.
- The Basalt VRAM suggestion message and the two *Not found … (check the
  'strata_cmd'/'strata_start' path in config.json)* messages now have full
  English translations; the specific rules run before the generic *Not
  found:* rule, so the config hint no longer stays German.
- `basalt_reset` returns a normal error instead of raising when the model's
  config file was renamed or deleted in the meantime; nothing is written.
- The Basalt *Original values* (reset) button is only rendered for admin
  devices; family devices were already refused by the server.
- A model that is already loaded now shows green *running now* in the model
  settings instead of a red *does not fit* based on the VRAM estimate. The
  loaded state also suppresses the red model-list warning.
- Ticked "apply on start" checkboxes survive the 10 s status rebuild (only
  while the same model stays selected), and the model picker keeps the config
  dialog answer across the unload confirmation retry.
- The Basalt config is now applied only after the start is confirmed and
  allowed, right before the model really starts: a cancelled or refused start
  and dry runs no longer touch the config file.
- Family-role devices can no longer rewrite the Basalt config through
  `config_apply`: the server strips it for non-admin roles and the UI hides
  the apply checkboxes and dialog choices.
- The Strata update button no longer bypasses the `updates.enabled` switch:
  after the update the version check re-runs without *force*, so with the
  check switched off no GitHub request is sent. A disabled check also clears
  stale *update available* flags, so the banner does not keep an old verdict.
- The version compare zero-pads both sides, so a tag `v1.0.0` is no longer
  treated as newer than a local version `1.0`.
- The available-VRAM calculation now adds back the VRAM of the model Basalt
  currently holds (switching frees it too); if that amount is unknown, the
  fit is left undecided instead of shown as red *does not fit*. The risky-start
  suggestions use the same calculation.
- Boolean values are rejected for `max-context` and `max-running`
  (`true` no longer passes as the number 1).
- Strata per-model settings without a configured start script are shown
  info-only: their checkboxes would have been silently ignored at start.
- The Basalt model list now preselects the loaded model once when it changes; a
  manual pick afterwards is kept.
- Fixed the German spelling in the hint *Gesperrt: Basalt läuft*.
- The Basalt (and Strata) model list is rebuilt when a model is swapped for
  another, not only when the number of models changes.
- Basalt settings and context size now use the config the start script reads:
  when several configs list a model, the matching `basalt_config.<name>.json`
  wins over the stale default `basalt_config.json`.
- While a backup is running, the backup card hides the previous run's errors
  (result text and protocol error lines); they show again after the run.

## [0.20.0] - 2026-12-26

### Added

- Font choice in the ⚙ menu. The default font Jost is bundled as local woff2
  subsets (SIL Open Font License 1.1, text in `ui/fonts/OFL.txt`); nothing is
  loaded from the internet.
- Message bar at the bottom of every view, also in the full-screen chat: results
  and errors with the time, newest first, the last 50 per open page. It also
  reports a lost and a restored connection to the dashboard.
- Chat: *Library only* and *Citations* now show a chip while active, like
  *Research*, *Detailed* and *CJK filter*.
- Added AI engines and custom status tiles appear in the service strip while
  they run.

### Changed

- Calmer interface: one frame around the page, flat surfaces, thin dividers. Red
  is kept for AI Full Stop; stop buttons turn red on hover.
- Services and engines show only the actions that fit their state. While the
  state is unclear, all actions stay visible.
- VRAM, RAM, GPU and CPU values are labelled; GPU temperature and power moved into
  the rings.
- The lock notice appears only while the lock is in effect.
- Chat: answers without a box, quiet actions below them, and one frame for input,
  tools, active options and context size.
- History + Logs: compact range switch, one live GPU row, more room for the log.
- Sources, Devices, sign-in and pairing pages use the same look and follow the
  colour, shape and font chosen in the dashboard. Paths on the Sources page are
  folded per source.
- Sleep, restart and shut down can be folded; the state is remembered per device.
- README and topic pages: new English screenshots with sample data.

### Removed

- The *Cancel (shutdown /a)* button in the system block. The countdown banner
  still offers *Cancel*.
- The help texts *What the actions do* and *Standby tip* in the system block.

### Fixed

- Chat no longer says "No model loaded" while Strata serves a model.
- History charts: the areas under the curves were black instead of tinted.
- Printing a chat no longer prints the scan lines of the Neon theme.
- The ⚙ menu opens next to its button on wide screens.
- Devices page: the *Allow chat* checkbox had a wrong size.
- OpenCode Phone start now prefers the current Strata runtime record
  (`*.ready.json`) and only falls back to native instance files, so it finds
  Strata on port 8081 instead of a stale instance port.
- Removed the Basalt *Wechseln* (switch) button from the dashboard; use
  Stop then Start to change the Basalt model.

## [0.11.0] - 2026-12-26

### Added

- Optional Strata model picker and start script (`paths.strata_start` and
  `strata_models`). The start button passes only configured values to
  `strata launch`; the template script launches on port 8081. A missing model
  may be downloaded, and a running model is never replaced silently.
- Config validation for `strata_models`, with clear errors for malformed entries
  and duplicate IDs.

### Changed

- Strata status, endpoint, fingerprint and wait logic now share one runtime
  record selection, preferring ready records and falling back to native
  instances. Keys stay internal and are never logged or returned to clients.

### Fixed

- Basalt start and switch now report a failed model load instead of success,
  and a failed switch no longer stops the Basalt process tree.
- Chat stop now clears pending state only for the matching run, so an older
  request cannot reset a newer one.

## [0.10.0] - 2026-12-21

> **Testing status:** the new chat controls and safety fixes are covered by the local
> unit and HTTP tests. The library (RAG) is still **not yet fully tested** — treat it
> as experimental.

### Added
- **Persistent chat access switches** (21.12., admin only): the gear menu's *Account*
  section now has *Chat off for everyone* and *Chat off for family*. They hide and
  disable chat, stop an affected active run and are stored in
  `data/chat-settings.json`. Admins can reopen the switch and turn chat back on even
  while it is locked. New endpoint `GET/POST /api/chat/access`.
- **Git version on the Sources page** (21.12.): the settings page shows the Git
  version and commit. If Git or repository metadata is unavailable, it shows
  `unknown` / `unbekannt`.

### Changed
- **Legacy devices without a stored role now get the least-privilege role** (21.12.):
  devices paired before v0.2.0 without a role are **family**, not admin. Pairing now
  also requires an explicit valid role instead of silently defaulting to admin.
  **Migration:** after updating, set the role of an old admin device to *admin* on
  `/devices` if it should keep admin rights. The local PC remains admin.
- **The login lock also covers device-key sign-in** (21.12.): automatic sign-in with
  an already paired device's key now respects the same IP and global locks as the
  password form; after the lock expires, a valid key works again.
- **Documentation corrected (EN/DE)** (21.12.): topic pages and template guides now
  match the current tab names, speed-test model order and endpoint, image upload
  limits, certificate download, paired-admin password fallback and interface
  wording. RAG, OCR, Whisper and OpenCode guides were corrected; RAG, OCR and
  Whisper are split into English and German, and the test harness guide now matches
  the OpenCode-only tests.

### Fixed
- **Chat stop is run-specific and reliable** (21.12.): each run has an id; the server
  checks id, owner and role, and the UI waits for confirmation before aborting the
  local stream. Duplicate stops and delayed stops cannot abort a newer run. Stop
  checks now cover library search, web search, article reads, document extraction,
  OCR, title and summary work, so a stopped run does not start further work or save
  a late answer. A vanished family client closes a blocked model response; an admin
  run can still finish in the background.
- **Chat locks and device changes stop affected runs safely** (21.12.): turning chat
  off, changing a device role or revoking a device stops its active run. Role and
  chat permission are rechecked under lock, and a final save or `done` event cannot
  race a stop or lock.
- **Chat save failures are reported** (21.12.): final saves and summary writes no
  longer fail silently or show a successful `done`; the run ends with an error and
  releases its locks.
- **Deleting a busy chat is refused** (21.12.): deleting while the chat is being
  saved, renamed or streamed returns `409 busy`; wait for the answer or stop it first.
- **Input and configuration validation is stricter** (21.12.): action requests must
  contain a JSON object; the device chat form accepts only a missing value (off) or
  exactly `1` (on); boolean configuration flags must be JSON `true` or `false`.
  Invalid configuration stops startup with a clear message before the listener opens.

## [0.9.0] - 2026-12-19

> **Testing status:** the new chat features of this cycle (autocomplete, follow-up chips,
> background answers, voice input, per-device modes, foldable history) and the library (RAG)
> with OCR are new and **not yet fully tested** — treat them as experimental. The core
> (dashboard, pairing, engines, services, backup) is stable.

### Added
- **Voice input in chat** (16.12., admin only): a microphone button next to „+" records speech
  on the Phone; a local faster-whisper venv transcribes it and the text lands in the input
  field, ready to edit before sending. Nothing leaves the PC — no browser speech recognition,
  no cloud. New config block `chat.whisper` (off by default: `enabled`, `python_exe`,
  `model_dir`, `model_size`, `language`, `timeout_s`, `max_bytes`) and the setup script
  `templates/whisper/transcribe.py` (own venv, the dashboard stays standard-library only).
- **PDF attachments in chat**: the „+" button also accepts `.pdf` (2.5 MB cap). The text layer
  is extracted with standard-library code (Flate and plain streams, Tj/TJ/' operators). Scanned
  PDFs without a text layer get a clear message — attach the scan as a photo instead, the
  vision model can read images.
- **Library (large documents, local RAG)** (16.12., admin only, off by
  default): documents over the 2.5 MB attachment cap (`.txt`, `.md`, `.docx`,
  `.pdf`, `.htm`, `.html`) are no longer rejected when the library is enabled — they upload to
  it instead (progress + status chip: waiting → indexing → ready; limit up to
  500 MB per document, `chat.rag.max_upload_mb`). The gear menu's
  *RAG* block (admin only) opens the library: document list, upload, themes
  and a per-document sharing switch. Indexing is fully local: its
  own venv (`templates/rag/rag.py`, `pip install fastembed pypdf`) embeds
  with `multilingual-e5-base` on the CPU — the GPU stays free — into
  `data/rag.sqlite3`; a one-time model download (~1.1 GB) is the only
  internet use during setup — at runtime the library stays local (the
  explicit *Fetch link* button below is the exception). Chat questions search
  the library automatically and hits
  travel with an honest source line (theme, document, page)
  into the context. Family devices only see documents released for everyone.
  New config block `chat.rag` (`enabled`,
  `python_exe`, `model_dir`, `max_upload_mb`, `timeout_s`).
- **Chat interface overhaul** (16./17.12.): the header keeps the performance
  rings, GPU temperature and power draw, the large active model and engine, a
  strip of the running services and AI Full Stop visible on every tab; its ⚙
  button opens *Display and account* (palette Ember/Neon, shape Angular/Rounded —
  remembered per device). The tab row shrank to **four tabs**: Engines,
  Services, Chat, History + Logs. The router button and the router tile
  are removed.
- **Chat: timestamps and „Regenerate"** (17.12.): every message shows its
  time (TT.MM.JJJJ HH:MM:SS); a small ↻ under the last answer re-sends the
  same question — the question stands (with its timestamp), only the answer
  is written anew.
- **Chat: follow-up chips** (18.12.): after an answer the model suggests
  follow-up questions as tappable chips under it (a local endpoint — no new
  service); admin and family chats both. Gear toggle *Follow-ups* (default
  on, per device).
- **Chat: library toggles** (18.12.): two new gear switches — *Answer from
  library only* (strict mode: forces the library search even when the
  quick RAG toggle is off; hidden when the library is off) and *Cite sources*
  (the answer names the documents and pages it used). Both
  default off, remembered per device.
- **Library: import from a PC path (admin only)** (18.12.): the *From PC path*
  button in the library panel — the admin types a
  folder on the PC, the server walks it and copies the allowed documents
  (`.txt`, `.md`, `.docx`, `.pdf`, `.htm`, `.html`) into the library itself.
  Subfolders are kept as folders; symlinks and hidden files are ignored; at
  most 200 files, depth 8, per-file limit as for uploads.
- **Library: fetch a link (admin only)** (18.12.): a *Fetch link* field in
  the library panel downloads one web page into the library and indexes it
  like an upload. Public http/https addresses only: the host must resolve to a
  public address and every redirect target is re-checked (SSRF guard), with a
  size cap. New endpoint `POST /api/rag/link`.
- **Status-change log + PWA polish** (18.12.): the action log now records the
  PC's status changes — an entry when sleep is initiated (written
  before the PC sleeps, when the process can still write), and an entry
  with wake time and standby duration when the history loop notices a long gap
  after waking up. No banner, no push: the *History + Logs* tab (and
  `logs/locaidash-actions.log`) is the record. The PWA gains an install hint
  (Android/Chrome, via `beforeinstallprompt`), an update hint with a reload
  button, manifest shortcuts (the tabs — `/?tab=…` opens the
  matching tab directly) and iPhone status-bar/safe-area support.
- **Chat: answers keep running in the background** (18.12., admin chats): an
  answer is computed in a worker thread that is detached from the browser
  connection. When the admin's client disappears (screen lock, app switch,
  Wi-Fi hiccup) the run keeps going and the full answer is saved to the chat;
  reopening the page reattaches via `/api/chat/bg` and shows the result. The
  send button doubles as a clean stop: it posts `/api/chat/stop` before the
  abort, so a stopped run is discarded. Family chats are not stored
  server-side: their runs stop with the client.
- **Chat: foldable history** (18.12.): once a conversation passes 12 messages
  the older ones fold into a collapsed box; the last 6 messages stay open and
  the fold always starts at a question, so no conversation is cut in half.
- **Library: delete and rename documents (admin only)** (18.12.): every
  document in the library panel gets ✎ and ✕ buttons next to its size. Delete
  asks for confirmation first, then removes the database row (its chunks
  cascade with it), deletes the file best-effort and tidies up empty
  subfolders. Rename changes only the display name in the database — the file
  on disk keeps its name. New endpoints `/api/rag/docs/delete` and
  `/api/rag/docs/rename`.
- **Chat: Autocomplete with a prompt collection** (18.12.): while typing, a
  suggestion menu opens above the input field — own saved questions and own
  older questions from the open chat, ordered by how often they are used.
  Arrow keys pick, Tab/Enter takes the row over, Escape closes; a „Save new"
  row saves the typed text (which stays in the input field). A small
  star on one's own question adds it to the collection, a pencil on a
  collection entry in the menu opens it for editing. The *Collection* dialog
  (gear → *Basics*) lists every entry with edit and delete. Storage follows the
  role: admin entries live in `data/prompts.json` (all admin devices sync
  through it), family entries stay in the device's browser storage (never on
  the server). New gear toggle *Autocomplete* under *Modes* (default on, per
  device); new endpoints `/api/chat/prompts` and
  `/api/chat/prompts-save|-use|-update|-delete` (admin only).
- **Chat: Autocomplete stage 2 — suggestions from all chats** (18.12.): the
  suggestion menu now also draws on the user's own older questions in *every*
  chat, not just the open one. Admin: a read-only index over all admin chats
  (new endpoint `/api/chat/ac-questions`, most used first); family: only
  their own local chats from the device's browser storage. The index loads
  at start and refreshes after each round.
- **Library: keyword search next to the vector search** (18.12.): a question
  now also matches the chunks word-for-word — a safety net for technical
  terms and error codes the embedding model ranks poorly („hysteresis").
  German and English filler words never count; rare words dominate the ranking. Keyword
  hits the cosine search missed are appended after the vector hits (at most
  four), each with the same honest source line. No new dependency: it runs
  over the chunk rows the vector search already loaded.
- **OCR: photos and scans become searchable** (18.12., Stage 1, admin only, off
  by default): an optional local text-recognition helper reads images and
  scanned PDFs on the **CPU** (RapidOCR + PP-OCRv6 models, own venv —
  `templates/ocr/ocr.py`; the dashboard stays standard-library only, nothing
  stays resident, the GPU stays free, no image ever leaves the PC). The
  library now also accepts photos (`.jpg`, `.jpeg`, `.png`, `.webp`, `.bmp`,
  `.gif`) and indexes them via OCR; scanned PDFs (empty text layer) fall back
  to OCR in the library and in the chat — without OCR the chat keeps its
  familiar clear message. New config block `chat.ocr` (`enabled`,
  `python_exe`, `model_dir`, `lang`, `max_bytes`, `timeout_s`); setup:
  `templates/ocr/README.md`.
- **Vision description as a last resort for photos** (18.12., Stage 2): when
  OCR finds no text in a library photo (or OCR is not set up) and a
  vision-capable model is loaded on the PC (Basalt reports `images` in
  `/health`), that model writes a short, factual description — so photos
  without text stay searchable too. The description is indexed like ordinary
  text (the usual approach in other RAG systems). Strictly gated: without a
  loaded vision model the clear message stays; nothing new to configure, no
  image leaves the PC, no new dependency.
- **Library: folder scan *Refresh RAG* (admin only)** (18.12.): the
  gear menu's *RAG* block gets a scan button. It compares a folder on the PC
  with the library in two steps: first a count (new, changed, unchanged)
  without copying anything; if there are changed files the UI asks once for
  the whole batch („N changed files — re-import all?"). The second
  step copies every new file (always without asking) and, on Yes, every
  changed file into the library — unchanged files are silently skipped, a
  changed file overwrites its library copy in place (same entry, same path).
  The same file at the same PC path is the same file; the same name in
  another folder is a new file. Limits as with the PC-path import. New
  endpoints `POST /api/rag/scan` and `/api/rag/scan-import`, plus
  `GET /api/rag/topics` for the theme subfolders.
### Changed
- **Chat modes are now per device** (17.12.): one set of modes for the whole
  device (Research, Detailed, CJK filter, …) instead of per chat — the
  last used state wins; old per-chat values are migrated once. The chat gear
  menu was redesigned around it: a modes row at the top, then collapsible
  *Basics* (Prompt, Temperature, Sources, Memory, Collection) and *Manage*
  (Chat folder, Pin, Search); Print/Share stay at the end.
- **Tok/s values are labelled honestly**: when the token count is not exact
  (the engine sent no usage figure), the speed test and the per-answer stats
  append „· estimated".
- `THIRD_PARTY_NOTICES.md` now lists the optional voice-input components: the OpenAI Whisper
  model, faster-whisper and CTranslate2 (all MIT), PyAV (BSD-3-Clause, whose binary wheels
  bundle FFmpeg libraries, mostly LGPL). None are redistributed — users install them
  themselves — and the project's own license (AGPL-3.0-only) is unaffected. Both READMEs
  point to the notices from the voice-input section.
- `THIRD_PARTY_NOTICES.md` also lists the library components: fastembed
  (Apache-2.0), ONNX Runtime (MIT), pypdf (BSD-3-Clause), the
  multilingual-e5-base model (MIT) and the pulled-in packages numpy
  (BSD-3-Clause), tokenizers and huggingface-hub (Apache-2.0). None are
  redistributed — users install them themselves — and the project's own
  license (AGPL-3.0-only) is unaffected. Both READMEs point to the notices
  from the library section.
- `THIRD_PARTY_NOTICES.md` also lists the OCR components: RapidOCR and the
  PP-OCRv6 models (Apache-2.0), ONNX Runtime (MIT), OpenCV headless
  (Apache-2.0), Shapely (BSD-3-Clause), pyclipper (MIT), OmegaConf (MIT),
  NumPy (BSD-3-Clause), pypdfium2 (Apache-2.0, binding PDFium, BSD-3) and
  Pillow (MIT-CMU). None are redistributed — users install them themselves —
  and the project's own license (AGPL-3.0-only) is unaffected.
- **Chat images are downscaled before upload** (18.12.): photos attached with
  the „+" button are resized in the browser (JPEG, quality 0.85; the longest
  side is stepped down from 1600 to 480 px until the image safely fits under
  the 2.5 MB cap). Animated GIFs are left untouched. Large phone photos now
  go through without hitting the size limit.
- **READMEs split into topic pages** (18.12.): the root READMEs (EN/DE) are now
  the entry point — overview, privacy, screenshots, a feature list with links,
  quick start and license. The detailed documentation moved to topic pages
  under `docs/en/` and `docs/de/` (setup, configuration, dashboard, services,
  chat, library, access, security). `AGENTS.md` references the topic pages too.
- **Privacy wording corrected** (18.12.): the READMEs no longer claim that all
  outgoing HTTP requests go to `127.0.0.1`. There are two exceptions, and both
  are triggered by the user and marked where they live: the chat's web search
  may download the full text of its hits, and the library's *Fetch link* button
  loads one page whose address the user types. The network section of
  `THIRD_PARTY_NOTICES.md` was rewritten accordingly.
- **Docs tests follow the split**: the section checks now read the topic pages
  (`docs/*/setup.md`) instead of the root READMEs.
- **The library is now one shared store for all chats** (18.12., Weg B):
  every document lives in `data\rag\bibliothek` and every chat searches the
  whole library. Collections and per-chat library folders are gone; upload,
  link, PC import and scan can pick a theme (a subfolder, created on demand).
  Renaming or deleting a chat never touches the library. The old per-chat
  search scope (`rag_scope`) is dropped silently when a chat is saved; the
  `collections` table stays in the schema for old data. The RAG on/off switch
  moved from the action row into the gear's *Modes*, and library management
  moved into a dedicated *RAG* fold in the gear menu. From the first start
  onward the library folder exists (19.12.: before, it only appeared with
  the first import).
- **Backup moved into the gear menu; the system block folds** (19.12.): the
  backup item (admin only, only when a backup script is configured) sits in
  the ⚙ menu under *Download certificate* instead of a card in the left
  rail — the last-run status stays next to the item. The certificate download
  moved into the ⚙ menu as well (a plain item next to *Devices*), out of the
  History tab; the pairing page and `/devices` keep their own button. The
  *System* card in the rail (AI Full Stop, power) collapses by clicking its
  header; the state is remembered per device (phone and PC each their own)
  and defaults to open.
- **PC layout rebuild: left status rail and three tabs** (19.12.): a new sticky
  left rail holds logo + gear, the performance rings, speed/watt, the active
  model, the sources grid and the system block; the backup item moved into the
  ⚙ menu. Engines and Services are merged into one *Controls* pane, so the tab
  row shrank from four to three — **Controls · Chat · History + Logs**. Old
  `?tab=` links, saved tab state and `ui.hide` keep working through an alias
  mapping. All three tabs share one fixed height — the chat log scrolls inside
  its pane instead of stretching the page. The manifest shortcuts follow the
  new tabs. Both READMEs and the dashboard
  topic pages were rewritten the same day.
- **Sources grid lists only active services** (19.12.): inactive services are
  hidden instead of greyed out, and the „+N more" button plus the
  item cap count only the active list; WSL entries still appear only when WSL
  is enabled.
- **Plain dark background** (19.12.): the square grid pattern and the faint
  colour glow behind the interface are gone — one calm dark colour now, both
  palettes included.
- **Solo project, issues only** (19.12.): the READMEs and CONTRIBUTING.md now
  state that the project takes no code contributions, no pull requests and no
  collaborators — bugs and feature requests go to the
  [issue tracker](https://github.com/Topse-/locaidash/issues); security
  reports stay private (SECURITY.md). The pull-request template is removed.

## [0.5.2] - 2026-12-16
### Added
- **Chat Markdown rendering** (15.12.): tables (lines with `|` join into a table even with blank
  lines between them, `:---`/`:---:`/`---:` alignment), quotes (`>`, nesting works),
  strikethrough (`~…~` and `~~…~~`), horizontal rules (`---`, `***`, `___`) and nested lists
  (indentation kept). Code blocks get a copy button that copies just that block.
- **Chat attachments by paste and drag & drop**: Strg+V (image/file from the clipboard) and
  dropping a file onto the chat pane attach it like the „+" button does (same 2.5 MB cap).
- **Chat pinning**: „Anheften“ in the chat gear menu keeps a chat at the first tabs (📌 prefix);
  works for admin and family chats.
- **Context hint**: a small line above the chat input shows a rough estimate of the open chat's
  context (≈ characters/4 tokens + message count) — a guideline, not an exact measure.
### Changed
- **Phone sign-in dialog** („Am Phone anmelden“): the QR code is removed —
  the dialog shows the link and the „Hier öffnen“ button only.

## [0.5.1] - 2026-12-15
### Added
- **OpenCode desktop app row** („OpenCode PC · Desktop“): start and stop the OpenCode desktop
  app from the Web & Apps card (admin only, LED + status text + project pulldown). New config
  `paths.opencode_desktop` (default: the usual install location `%LOCALAPPDATA%\Programs\
  ai.opencode.desktop\OpenCode.exe`). The dashboard finds the app process and reads its
  service port (loopback only) from the newest `main.log` line (`url: 'http://127.0.0.1:<port>'`).
  Stoppen asks first — the dialog warns that chat sessions are shared with the terminal and
  phone server — then closes the app gracefully and only forces it when it does not close.
  The project pulldown (same list as the terminal row) picks the folder the app opens.
### Changed
- **OpenCode PC row is now „OpenCode PC · Terminal“**: the engine pulldown is gone — the row
  takes the running model automatically (Basalt first, then Strata, same order as the status
  card). It refuses to start while no model runs („Kein Modell
  laeuft - bitte zuerst ein Modell starten.“). The row gets an LED, a status subtitle and a red
  **Stoppen** button (dialog asks first); the stop only closes terminal windows this dashboard
  started itself, never ones opened by hand.
- **OpenCode Phone row**: the three OpenCode rows now share one format (LED, name, subtitle,
  buttons in one row), all stops say „Stoppen“, and they sit stacked (Desktop, Terminal, Phone) —
  the source-order setting moves all rows of a group together instead of splitting them.
- **AI Full Stop**: the plain confirm text is replaced by a checkbox dialog — engines, web
  (Open WebUI + SearXNG) and OpenCode Phone are checked by default, the desktop app is not and
  its entry warns that running sessions (including this assistant) die with it. Both Full-Stop
  buttons („AI Full Stop“ and „Erneut stoppen“) open the dialog; the WSL area (when enabled)
  still stops with the rest and is not part of the dialog.
- **Phone server start script** (`templates/opencode/OpenCode-Server-start.ps1`): engine
  pickup like the dashboard rows — Basalt health first (no API key; the model is registered in
  the OpenCode config via `basalt-model.py ensure-opencode`, new `basalt_helper` setting) and
  only then the newest Strata instance file (port + key, key only as environment variable).
  If no model runs anywhere the script now refuses to start (exit code 7) and the dashboard
  shows the same clean „no model running“ message as the terminal row; before it started
  anyway and only warned about an unreachable Strata. New `basalt_pickup` setting (default on).
- **Phone server sign-in button** („Am Phone anmelden", admin only): one tap
  creates a sign-in link for the running phone server — an OpenCode pairing
  code plus direct link, shown as QR code and link in a dialog (valid 5
  minutes, single use). Scan the QR with the phone or tap „Hier öffnen" on
  the phone; the phone then keeps its own long-lived sign-in and no longer
  needs the server password. The password is read from the phone server's
  password file (`password_file` in `opencode.config.json`, same lookup as
  the start script) and never shown.
### Fixed
- Docs (follow-ups to 0.5.0): image formats and the 8 MB limit spelled out in
  both READMEs and in the 0.5.0 changelog entry, contents lists completed
  (scope/WSL, support), Chat link added to both contents lists.

## [0.5.0] - 2026-12-13
### Added
- **Chat: attachment archive (Verlauf-Ablage)**: a chat's attachments (documents and
  images) are now kept in the chat folder (`data/chats/<id>/attachments/`) and stay
  available for later questions in the same chat. Documents get a text sidecar
  (`attachments/text/`) for the keyword search. With a single stored document the
  search works like a fresh attachment (small ones in full, big ones as head +
  search hits with their original line numbers, no hit -> named only); with
  several stored documents and no file named in the question, nothing is
  searched and the model first asks which one is meant — naming a file picks it
  directly, a bare pick („die zweite") keeps the topic of the previous
  question for the search, and a file picker next to the chat input lets the
  user pick the stored document for the next message. Images are stored as
  original files and named in the honest marker line — their bytes are never
  re-sent. Admin chats only; family chats stay in the browser and nothing is
  stored server-side.
- **Native chat tab** (between Services and History): talk directly to the model that
  is loaded right now (Basalt → Strata → added engines) without Open WebUI. Streaming
  answers with a stop button and per-answer stats (tokens, tok/s, time to first token),
  a collapsible thinking area for reasoning models, Markdown rendering, share
  (text, `.md` download, system share) and print. Under each answer a *Summarize*
  button condenses it into a short note and a *Memory* button suggests an entry to
  keep. Admin chats are stored on the PC (`data/chats/<id>/chat.json`) with a tab row
  for the last five chats plus a *More ...* dialog for the rest, readable folder names
  (first prompt as the title), a per-chat system prompt and automatic summarization
  (marker line) when the context window gets long;
  family devices get chat only when an admin enables it per device on *Devices*
  (*Allow chat*) — family chats stay in the browser's localStorage, never on the
  server, with a fixed simple prompt and limits. An optional web-search toggle
  lets the model judge first whether the question needs current information
  (greetings and small talk skip the search silently) and then relays the top
  local SearXNG hits as context (with the engine's date hints; news-style
  questions search the news category first), shows a small note with the hit count
  or a clear error message, and lists the sources as links below the answer
  (needs the `json` format enabled in SearXNG);
  the image button appears only for models listed in the new `chat.vision_models`
  (accepted formats: `.jpg`, `.jpeg`, `.png`, `.gif`, `.webp`, `.bmp`, max 8 MB
  each). New config section `chat` (`vision_models`, `searxng_url`, `family`).
  One answer at a time (busy hint, no queue); LAN/VPN only.
- **Chat tab: gear menu, memory and documents**: the ⚙ menu collects the per-chat
  prompt (admin only), the chat folder, the web-search *sources* filter
  (preferred/excluded sites, normalised to bare hostnames), a *Memory* list to
  edit/delete saved entries, and a full-text search over the old chats. A *Memory*
  button under an answer suggests a one/two-sentence entry to keep. Prompt
  priority: per-chat prompt > personal default (`data/chat-settings.json`, set in
  the gear) > bundled default. Web search starts a stopped SearXNG automatically
  once per session (with a hint). `.txt`/`.md`/`.docx` documents can be attached
  (max 2.5 MB; the extracted text is context for one answer only, never stored in
  the chat; family devices are capped via the new `chat.family.doc_max_chars`,
  default 2000).
- **Chat: refresh sign and model identity**: a small ⟳ above the web-search
  toggle reloads the current chat and the chat list — messages written from
  another device (phone) appear after pressing it (a running answer is never
  touched). The server also appends a runtime line naming the active
  engine/model, so the assistant can answer which model it is.
- **Chat: three per-chat modes in the gear menu**, remembered per chat and
  shown as small chips above the input while active:
  *Research* digs deeper in the web search (more rounds, more hits as context,
  sub-questions instead of a single query); *Detailed* asks for a long,
  structured answer instead of the short-and-clear default; *CJK filter*
  hard-bans Chinese/Japanese/Korean characters in the answer via Basalt's
  per-request `script_filter: ban-cjk` (Basalt ≥ 0.7.2, older engines ignore
  the field) — only for German-like questions, so a genuine Chinese question
  keeps its Chinese answer.
- **Chat: temperature slider** in the gear (0.0–1.5, stored in
  `data/chat-settings.json`); with no value set the model keeps its own
  default (Qwen4 thinking mode: 1.0, the officially recommended setting).
- **Chat: large-document pipeline (admin)**: attachments longer than
  `CHAT_DOC_MAX` (12,000) extracted characters are used in three parts — the
  head verbatim, a keyword search over the remainder (diacritic-flat, 6-char
  prefixes, hits keep their original line numbers) and, for overview questions
  or when the search finds nothing, a bounded map-reduce summary of the
  remainder. A marker line tells the model exactly which parts are visible, so
  answers never claim more than they got. Family devices keep the capped
  single-block behaviour.
- **Umlaut suggestion chips** (German on an English keyboard): typing `ae`, `oe` or
  `ue` inside a word shows small chips with ä/ö/ü — tapping one replaces the tip,
  nothing changes automatically. Active in the chat input, the prompt field and the
  memory text area.
- **Backup selection dialog (admin only, optional)**: when `backup.options` in `config.json` maps the switches of
  your backup script (`basalt_all`, `qwen_skip`, `wsl`), the backup button asks on every run what should be
  backed up and passes the chosen switches to the script. Without `backup.options` the button starts the script
  exactly as before; every run still gets its own dated folder and nothing is deleted automatically.

### Changed
- READMEs (EN/DE): a prominent note at the top recommends the easiest setup —
  letting an AI coding agent install locAIdash using the repo's own
  `AGENTS.md` instructions, with a link to the detailed section.
- READMEs (EN/DE): the chat feature section gains screenshots (PC chat view,
  phone gear menu, file picker) and documents the new gear toggles, the
  temperature slider, the large-document pipeline and the attachment archive.
- READMEs (EN/DE): the feature section now shows every feature with a real screenshot (desktop and phone, German
  and English captures in `docs/screenshots/`), grouped by topic, with "new in 0.4.0" tags; the mock image stays
  only for the Overview tab.
- READMEs (EN/DE): clear statement that the service scripts are **not installed automatically** — the user or an AI
  assistant copies the `templates/` scripts into the configured folders (`paths.tools_dir`, `paths.owui_dir`,
  `paths.basalt_root`); existing scripts are never overwritten. Added a template-to-target table and a prominent
  "Use at your own risk" note at the top, linking to the detailed Disclaimer/Haftung section.

### Fixed
- Chat (phone layout): the gear menu no longer hangs off-screen — it is anchored
  to the right edge of the chat tab row (wherever the ⚙ button wraps to), gets
  a max height of 70dvh with inner scrolling, and the chat tab narrows on
  narrow screens so the whole row (name, ✎, *Neuer Chat*, *Löschen*, ⚙) fits
  on one line.

## [0.4.0] - 2026-12-08
### Added
- **SearXNG start button** and **OpenCode PC row** in the services section: SearXNG gets its own start button
  (no restart needed when it is simply off), and a new admin-only "OpenCode PC" row starts the user's
  interactive OpenCode script on the PC itself in a visible window, with an engine pulldown (Basalt for now;
  the pulldown stays for future engines). Both use the user's own scripts from `paths.tools_dir`
  (`SearXNG-start.ps1`, `Basalt-opencode.ps1`); no templates exist for the OpenCode PC scripts.
- **OpenCode PC project pulldown** (optional): `opencode_pc.projects_root` (folder with one subfolder per project)
  adds a second pulldown to the OpenCode PC row; start then passes `-Projekt <folder>` to the user's script, which
  skips its folder dialog and opens directly in the chosen project — startable from the phone. Only real subfolders
  are accepted (no arbitrary paths). `opencode_pc.default_project` preselects; the last started project is
  remembered in `data/opencode-pc.json`, so phone and PC dashboard show the same choice. Without the config entry
  the row behaves as before (the script's dialog stays).
- **Windows core scope, WSL as an optional module**: new `wsl.enabled` (default `false`). When off, there are no
  `wsl.exe`/docker calls, the WSL status rows are hidden (the Status section only shows if custom tiles exist) and AI Full
  Stop no longer runs `wsl --shutdown`. `config.example.json` now ships with empty `engines` and `tiles`.
  New optional `searxng_resume_task` (name shown in the Full Stop hint).
- **Templates** `templates/opencode/` (start/stop for the OpenCode Phone server with automatic Strata API key pick-up, key never
  logged or shown), `templates/searxng/` (start/stop, 127.0.0.1 only) and `templates/strata/Strata-stop.ps1` (uses only Strata's
  own CLI). AGENTS.md: detect common paths first, then ask, confirm before writing `config.json`.
- **`AGENTS.md`**: install guide for AI coding agents (OpenCode, Claude Code, Codex, ...) that walks a
  non-technical user through installing locAIdash on Windows: prerequisites, `config.json`, password file,
  certificate and CA download for phones, Open WebUI scripts, first start, pairing (family devices get the
  *Family* role) and troubleshooting. Hard rules: nothing is exposed to the internet, no secrets are printed,
  backups before changes, firewall and autostart only after asking. New README section "Install with an AI
  assistant" (EN/DE).
- **Open WebUI templates** in `templates/open-webui/`: `start-owui.ps1`, `stop-owui.ps1` and
  `owui.config.example.json`. Neutral and non-interactive (no prompts, no console needed), clean Python
  environment, logs and pid file, wait for port and `/health`, distinct exit codes, optional SearXNG step,
  stop script that only stops the Open WebUI process.
- The *Sources* page says where to get the Open WebUI start script when `start-owui.ps1` is missing.
- **Basalt model helper template** `templates/basalt/basalt-model.py`: a neutral copy of the helper the Basalt buttons
  call (copy it into `paths.basalt_root`). No hardcoded paths, multi-config support (a model file name can be mapped to
  its own `basalt_config.<name>.json` with entry defaults and CLI flags), same JSON interface and exit codes.
- **Startup warning for an open bind**: when `allowed_hosts` is empty and the server binds to anything other than
  `127.0.0.1`, the Host-header check (DNS-rebinding protection) is disabled. The dashboard now logs a warning
  (console and action log) at startup and points to `allowed_hosts` in `config.json`.

### Changed
- Buttons for OpenCode Phone, SearXNG, Strata stop and Basalt start now fail fast: a missing script (or `basalt.exe` /
  `basalt-model.py`) is reported at once with a pointer to `templates/` and AGENTS.md; an early exit shows the exit code and the
  log tail (same watched start as Open WebUI).
- The model picker shows at a glance what is loaded: loaded models sort to the top of the list and are selected
  automatically, so the closed picker displays the loaded model ("· loaded"). A manual pick is kept until the
  held-model state changes (load, unload or AI Full Stop). Entries are addressed by a stable key (engine + model)
  instead of the list position, so the selection can no longer shift when the list order changes.
- **Dashboard home is now a tab layout**: the hero (performance rings, active model, AI Full Stop) stays above a tab
  bar with five areas — Overview · Engines · Services · History · Logs. Each tab
  is a normally scrolling page that scales with the window width and with more engines; the phone accordion and the
  fixed desktop grid are gone. The last used tab is remembered. Message banners and the status card behave as before.
- **Hide dashboard areas**: new `ui.hide` in `config.json` (list of `overview`, `engines`, `services`, `history`,
  `logs`; empty = all visible). Managed server-wide on the *Sources* page (card *Areas*, admin only, strictly
  validated, `config.json` backup). A hidden area disappears from the tab bar; if all are hidden, only the hero
  remains. The home page reads the list from the server, so it applies to every device.
- **OpenCode PC checks for a running model first** (fresh, uncached, engine-independent): if no model is loaded
  anywhere it answers "No model is running - please start a model first." and starts nothing. With a model it
  passes `-Engine <id>` and `-Modell <name>` to the user's script (during a running load only `-Engine`), so the
  script no longer has to check, start or ask anything itself. Loading a model stays with the engine rows.
- **Basalt 0.7 support**: a running Basalt server can only switch between models listed in the config file it
  was started with, and models that need their own flags now live in separate `basalt_config.<name>.json`
  files. The dashboard reads all `basalt_config*.json` files (model aliases and context sizes come from all
  of them), starts the server with the config file the model helper picked for the selected model plus that
  model's extra flags, and the Basalt light now tells the states apart — "Active" (model loaded), "loading …"
  and "Server running, no model loaded" — instead of always showing "Active" while the server runs.
### Fixed
- Service lights could show "Port open · not answering" (amber) although the service answered fine: the health
  probes always used `127.0.0.1`, but services like the OpenCode Phone server often listen only on the LAN
  address (that is how phones reach them). The probes now use the address the port actually listens on
  (loopback when available, otherwise the real listen address) for Basalt, Open WebUI, SearXNG and OpenCode Phone.
- The Open WebUI start button could wait three minutes and then report only a timeout when the start script
  died at once (interactive script without a console, empty log). The dashboard now reports a missing script
  immediately, runs the script with a hidden console instead of none, keeps and watches the child process,
  and returns its exit code plus the last log lines as soon as it ends early. The log always gets a header
  line, the dashboard's own Python variables (`PYTHONHOME`, `PYTHONPATH`, `VIRTUAL_ENV`) are not passed on,
  and a restart no longer stops a running Open WebUI if it cannot be started again.
- Clicks that are rejected because another action is still running ("Another action is running. Please wait.") are now written
  to the action log: before, such rejected clicks left no trace at all.
- The "VRAM still occupied after Full Stop" banner no longer flashes during an intentional model start: the warning
  window closes at the start click instead of after loading finished, so a freshly loaded model is no longer mistaken
  for leftover VRAM.
- The model picker no longer keeps a stale "· loaded" label: the dashboard now reloads the picker as soon as the
  held-model state changes (AI Full Stop, engine buttons, or a load/unload done outside the dashboard), instead of
  only on page load and after picker actions.
- The Basalt model list no longer empties after AI Full Stop: if `basalt-model.py` times out or crashes and delivers
  no parseable answer, the server keeps the last successfully read list instead of reporting "no models" (a valid
  answer without files is still treated as really empty). The dashboard also no longer gives up after a single
  failed picker reload: a failed fetch retries on the next status poll (~10 s), so the picker recovers by itself
  instead of staying empty until the page is reloaded.
- Desktop layout of the left column: the AI-Engines card now grows to fill the whole column and the Status card
  sits pinned at its bottom edge, so there is no large empty gap between them and the status card no longer
  pushes the engines window around when its content changes. The status card is only as tall as its own fields.
  On the phone everything stays stacked (the status card now sits directly below the engines card).
- The action-result message bar no longer lands on an implicit grid row below the cards (where its growth stole
  height from the history charts and clipped them). It now has its own fixed row below the hero area, with a
  fixed height of 90 px and internal scrolling, so it can never squeeze the cards. On short desktop windows
  (height below 780 px) the page scrolls normally instead of clipping the cards.
- With `wsl.enabled` off and the interface in German, the status detail line (free disk space, uptime) silently
  stopped updating on every poll: the German branch referenced the WSL row list that only exists when WSL is on.
  The branch is now guarded, so disk and uptime keep updating with WSL off.
- Device labels typed when approving a pairing request have CR/LF stripped, so a label can no longer
  forge action-log lines.
## [0.3.0] - 2026-12-05
### Added (experimental, not yet sufficiently tested)
- **Added AI engines** on the *Sources* page, from fixed types: Ollama (also WSL
  Ollama), llama-swap, LM Studio (REST API v1, 0.4.0+), llama.cpp server and
  generic OpenAI-compatible servers. Only documented APIs are used. **Adding further
  sources and engines is experimental and not yet sufficiently tested** against
  real installations (tested against local mock servers).
- Add, edit and remove engines only directly on the PC (127.0.0.1): address must be
  `http://127.0.0.1:<port>` or `http://localhost:<port>`, no command fields, strict
  validation, `config.json` backup before every write, up to 10 engines (several of
  one type allowed). Read-only auto-detection of Ollama and LM Studio on their
  default ports.
- Model picker across Basalt and all added engines that can load models, with VRAM
  estimate; status blocks with an unload button for added engines.
- Speed test for added engines that serve `/v1/chat/completions`.
- **Custom status tiles** (display only): HTTP check, TCP port, Windows service and
  process, created on the *Sources* page at the PC only, with traffic light and
  response time; strict validation, timeouts, no commands, `config.json` backup.
  Admins can turn them on/off and reorder them; family sees them read-only.
  Experimental, not yet sufficiently tested.
- Experimental hint on the *Sources* page (EN/DE).
- **Download the public CA certificate** from the pairing page, from `/devices`
  and from the *Logs & links* section on the dashboard
  (`/ca.crt`, `Content-Type: application/x-x509-ca-cert`). No login required (a new
  phone needs it before it can trust the site), but still limited to the configured
  LAN/VPN. Only the public CA file is served (default `data/tls/locaidash-ca.crt`,
  or `tls.ca`); the private key is never offered. A short install hint is shown
  (Android CA certificate, iPhone profile + Certificate Trust Settings). The
  dashboard button is visible to every signed-in role, including family, because
  already-paired devices are redirected away from the pairing page.
- The one-engine lock can be switched off (`engine_exclusive`, default `true`) on the
  home screen (checkbox under the lock line) or the *Sources* page, with a
  `config.json` backup. Admins can change it from any device, including a phone
  (same confirmation as on *Sources*); family sees the checkbox read-only. When
  off, no other engine is stopped or unloaded before a load (Basalt and Strata may
  run together) and the VRAM check only warns (VRAM in use + new model's estimate
  vs. GPU memory).
- Pairing page: if the client IP is one of the PC's own LAN addresses (for example
  opening the dashboard via the LAN IP instead of `127.0.0.1`), a hint points to
  `127.0.0.1` with the configured port (EN/DE).
- **Per-device keys replace the shared password for paired devices.** After you
  approve a device at the PC, the server creates a random key for that device only
  (`secrets.token_urlsafe(32)`) and hands it over exactly once, bound to the
  device's own pairing request. It is stored as an HttpOnly, Secure,
  SameSite=Strict cookie (one year); only a SHA-256 hash is kept in
  `data/devices.json`, compared in constant time, and never logged or displayed.
  Paired devices sign in automatically without a password; family devices never
  need it. Revoking a device on `/devices` ends its key and sessions at once.
  The role always comes from the device record. The shared password remains for
  the PC itself (`127.0.0.1`) and as an optional fallback for admin devices; a
  password sign-in is refused for family devices and can never raise a role.
  *Sign out* turns the automatic sign-in off until you sign in again.
  **Migration:** none needed. Devices paired with v0.1/v0.2 already carry such a
  key (`token_urlsafe(32)`, hash only in `devices.json`), so they simply stop being
  asked for the password; their roles are unchanged (no role = admin). Back up
  `data/devices.json` before updating if you like. Trade-off: a copied key cookie
  acts as that device until it is revoked.
### Changed
- AI Full Stop button: muted dark rose background and softer text, no glow or
  gradient (easier on HDR displays). Contrast meets WCAG AA. There is no light
  theme.
- Only one engine holds a model across **all** engines (Basalt, Strata and added
  engines): locAIdash asks first, then unloads or stops the others through their
  official mechanisms. Engines that cannot be unloaded from here block the load.
- A warning (no block) when a model's VRAM estimate exceeds the GPU memory.
- Strata is unchanged (current model, start, stop via the existing script, no
  model selection).

## [0.2.0] - 2026-12-05
### Added
- Install as an app (PWA): manifest, icons, cache-safe service worker (static files
  only) and an offline page.
- Basalt model picker: one tap to start a model, VRAM estimate vs. free VRAM; Strata
  is stopped first after a confirmation, so both engines never hold a model at once.
- Strata: current model shown read-only; the model is still chosen in the Strata app
  (no Strata CLI, no unofficial API).
- Speed test history stored locally (`data/speedtests.json`, last 50 results).
- Traffic lights for Open WebUI, SearXNG and OpenCode; OpenCode restart.
- Backup button for your own backup script, with last run and result.
- History graphs for GPU temperature, power, load and RAM/VRAM (ring buffer in
  `data/`, inline SVG).
- Roles per paired device (admin / family), enforced on the server.
- QR code pairing with a one-time link; approval stays localhost-only.
- Wake-on-LAN hint.
- Sources settings page: detected sources can be turned on/off and reordered by
  admins; paths and ports can only be edited at the PC (127.0.0.1), strictly
  validated, with a timestamped backup of `config.json` before every write.
- Test mode (`dry_run`) that only reports what actions would do.
### Changed
- Backend action messages are now available in English and German; the language
  follows the browser, with a manual toggle.
- Devices paired before 0.2.0 keep full access (role admin).

## [0.1.0] - 2026-12-05
### Added
- First release: dashboard, device pairing, password sign-in, HTTPS-only with
  local CA, bilingual UI (DE/EN).
