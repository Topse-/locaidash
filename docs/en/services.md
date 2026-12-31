# Engines and services

Related pages: [Dashboard](dashboard.md) · [Chat](chat.md) ·
[Setup](setup.md) · [Configuration](configuration.md)

## Engines

<p align="center">
  <img src="../../docs/screenshots/engines.png" alt="Engines on the Controls tab" width="640">
</p>
<p align="center">
  <sub><b>Engines</b> — the lock, Basalt and Strata; added engines appear between them</sub>
</p>

- **Model picker**: lists the models in `C:\basalt\models`, shows an estimated
  VRAM need next to the free VRAM, and starts the chosen model with one tap.
  Loaded models sort to the top and are preselected (new in 0.4.0). If Strata
  holds a model, locAIdash asks first and then stops Strata before Basalt
  starts while the exclusive lock is on. With the lock off, Basalt and Strata
  may run at the same time. Starting another Basalt model while Basalt is
  running is refused with a message to stop it first; nothing is stopped
  automatically and no config value is changed. While the selected model
  runs, the start button shows "Running" and stays disabled, and a hint
  line below explains to stop it first.
- **Basalt**: start / stop; choose another model through the model picker. Supports Basalt 0.7 (new in 0.4.0):
  models that need their own flags live in separate `basalt_config.<name>.json`
  files, and the Basalt light tells the states apart — “Active” (model loaded),
  “loading …” and “Server running, no model loaded”.
  Basalt Desktop is not supported yet: locAIdash only stops the Basalt from its
  own `basalt_root` and otherwise shows that Basalt runs outside of locAIdash.
- **Strata**: shows the model Strata is currently serving (read-only) and
  starts the Strata app. Without extra setup the model is chosen in the Strata
  app itself. Optionally you can configure a start script (`paths.strata_start`):
  the Strata card then shows a model picker, and the start button launches
  Strata directly with the chosen model through Strata's own command line
  (`strata launch`, configured values only). The picker lists the configured
  `strata_models` entries (they always win) plus the models discovered
  automatically from Strata's own run configs
  (`%LOCALAPPDATA%\Strata\install\strata-*.json`) and family tables (`setup.py`,
  read as text only, nothing is executed): a model is listed only if every
  `--model`/`--pack` path in its run config exists, and unknown families are
  skipped. `paths.strata_setup` can point to `setup.py`.
  A model that already runs is never replaced silently — stop Strata first.
  Stop reports what actually happened: model unloaded, nothing was loaded, or
  still running. A stop that leaves the model loaded is reported as an error.
  See also [Configuration](configuration.md).
- **Hard lock**: only one engine may hold a model in VRAM. It can be switched
  off for machines with enough VRAM (checkbox on the *Controls* tab or on the
  *Sources* page, key `engine_exclusive`).
- **Start visibility**: while an engine start runs, the engine card shows
  "starting … <model> · for m:ss" with a spinner, and the other engine is
  marked locked on every device right away. The elapsed time is counted on
  the server, so all devices see the same state; no percentage is shown.
- **Added AI engines (experimental, new in 0.3.0)**: add Ollama (also WSL
  Ollama), llama.cpp server, llama-swap, LM Studio or any OpenAI-compatible
  server on the *Sources* page. The hard lock covers all engines. See
  [Added AI engines](#added-ai-engines-experimental).

<p align="center">
  <img src="../../docs/screenshots/model-start.png" alt="Engine cards while a Strata model starts" width="640">
</p>
<p align="center">
  <sub><b>Start in progress</b> — model name and elapsed time; the other engine is locked</sub>
</p>

## Model settings and updates

<p align="center">
  <img src="../../docs/screenshots/model-settings.png" alt="Model settings of a Strata model with context and Thinking" width="640">
</p>
<p align="center">
  <sub><b>Model settings</b> — the values of the last start and the choice for the next one, here for Strata</sub>
</p>

- **Per-model settings**: the collapsible *Model settings* area in the model
  picker shows the values for the next start. Basalt uses its saved model
  configuration; selected values are saved to that configuration before the
  start, with a timestamped backup. **Read images** can be
  switched on and off for both; Basalt offers "on" only when the model file
  contains the image part. On the Strata card, the value of the last start is
  marked "last". Strata uses the newest real launch file,
  then the configured install file and saved choices; missing values are shown
  as *not set* and can be replaced by a suggested target value for the next
  start. The start template forwards `Context`, `Vision`, `Parallel`, `Kv`,
  `Mtp` and `Effort` (*Thinking*; only Qwen4, Hy4, NemoChonk and Muse Glimmer)
  for that start only; it does not save them as permanent settings.
- **Thinking (Basalt)**: the *Thinking* selection (off, low, high, maximum)
  writes `reasoning-effort` to the model entry, with a backup and *Original
  values* like the other settings (needs Basalt 0.4.1 or newer). The documented
  default is shown for Mistral 5 and Qwen4 (*high*). *Off* is not offered for
  Mistral 5 and Muse Glimmer, because Basalt treats it as *low* there. The choice
  applies from the next start to requests that name no level themselves.
- **Unload when idle (Basalt)**: the *Unload when idle* selection (off, 15, 30,
  60, 120 minutes) writes `idle-unload` to the model entry, with a backup and
  *Original values* like the other settings. After that time without a request
  Basalt ends the engine process and frees VRAM and RAM; the server and its port
  stay up and the next request loads the model again. *Off* removes the key and
  is the default. The choice applies from the next Basalt start (present in
  Basalt 0.12.0).
- **Context, reset, measured value**: context can be chosen from 32k, 64k and
  128k. Basalt changes are permanent. Before the first change the values are kept
  in `data/basalt-original.json`; *Original values* (admin only) writes them back.
  Changes made before this feature are not covered. After a fresh Basalt start the
  area shows the VRAM it took (used after the start minus used before,
  `data/basalt-vram.json`). In the selection lists Basalt names the saved value, for
  example *unchanged (low)*, and the line for changed values also names the original
  ones (*Originally: …*). For Strata the browser remembers your choice per model on
  that device; *no preference* sets nothing for that item.
- **VRAM estimate and fit**: Basalt uses a fixed estimate when configured,
  otherwise file size plus overhead; parts the settings keep off the GPU
  (the drafter with `spec: 0`, the vision tower with `vision: off`) are
  subtracted from the file size. Strata uses a configured
  `strata_models[].est_mib` value first; otherwise single-file models (`--model`)
  use the same method, while packs (`--pack`) or unresolved artifacts stay
  neutral without that value. The fit label compares the estimate with available
  VRAM. It is a prediction, not a start guarantee: parts may run in system RAM
  and the KV cache is not known. If Basalt's estimate exceeds available VRAM, a
  suggestion dialog can offer safe configuration changes before the start.
  A model that is already loaded is shown green as *running now*; the estimate
  does not turn it red. A Basalt model that ran here before is also shown green
  (*ran before*), since Basalt can offload parts to RAM; that is remembered
  locally in `data/basalt-ran.json`. For Strata models *ran before* means
  something else: it comes from real Strata launch files (the launch folder,
  `paths.strata_launch`), not from this local file. With
  the exclusive lock on,
  Strata is marked *Locked* while Basalt is running; estimates above available
  VRAM are marked red as well. With the lock on, the available VRAM includes
  what the model Basalt currently holds, since stopping that model frees it; if
  that amount is unknown, the fit is left undecided instead of shown as red.
- **Recommendation**: the picker suggests the largest Basalt model whose
  estimate fits, optionally with its last measured tok/s, and names the model
  Basalt currently holds.
- **Engine updates**: with `updates.enabled` (default `true`), the
  dashboard reads the local versions and checks GitHub release metadata for
  Basalt and Strata at startup and then about once a day. A version changed
  outside of locAIdash shows up by itself within about a minute, without a
  request to GitHub. Errors are silent. Strata offers an update button that
  runs `strata update` after confirmation and refuses to update while Strata or
  Basalt is running. It updates Engine and Control; the desktop app is updated
  separately in the Strata app. The asterisk opens this explanation. When the
  installed Control version already matches the release but a newer desktop
  app is available, the row only shows the note *Engine up to date · Desktop app: update
  to v… in the Strata app* (no button); the Control version is read from
  `%LOCALAPPDATA%\Strata\components\control` and the newest one from the
  already-fetched release JSON (no extra request). Admins can
  switch the check off on the *Sources* page (`/settings`, switch *Update
  check*); `updates.basalt` (default `true`) switches off only the Basalt
  part: no GitHub request, no Basalt button, the installed version stays
  visible. This only hides the update function – it does not make locAIdash
  compatible with the Basalt desktop app.
- **Update Basalt (admin only)**: next to the release-page button, the Basalt
  row offers an *Update* button; after a confirmation the run starts. It
  downloads the official Windows x64 archive of the latest release from GitHub
  (`jesdga95/basalt`), checks its size and SHA-256 checksum and extracts it
  into a fresh staging folder that is removed afterwards. Before anything is
  copied, locAIdash backs up every overwritten file in `basalt_root` under
  `backup-v<old>-<time>`; configurations (`basalt_config*.json`), models
  (`models/`), `basalt-model.py`, `last-model.txt`, `.venv`, `cuda-libs` and
  `backup-*` folders are never overwritten. If `uv.lock` changed, `uv sync`
  runs afterwards (it may download Python packages from PyPI; without `uv` the
  update is refused up front). Finally locAIdash checks the installed version
  and `basalt.exe --help` (no model is loaded); if anything fails after that,
  all backed-up files are restored. The update is refused while Basalt or
  Strata runs or while another update runs, and immediately when
  `updates.basalt` is switched off in the configuration. *Limits*: the SHA-256 checksum
  comes from the same GitHub release — a compromised GitHub account would pass
  the check, because the release signature is not verified. Basalt Desktop is
  not updated: only locAIdash's own `basalt_root` is updated.
- **"Update running" display**: while an update started in locAIdash runs, the
  affected engine row shows "Update running …" with the current step (download,
  installation, check) instead of the buttons; the start buttons of both
  engines are disabled while status polling keeps working. Only one update runs
  at a time. Updates started outside locAIdash are not shown.

## Services

<p align="center">
  <img src="../../docs/screenshots/services.png" alt="Services on the Controls tab" width="640">
</p>
<p align="center">
  <sub><b>Services</b> — Open WebUI, SearXNG, OpenCode Phone, OpenCode PC (desktop & terminal); each row offers the actions that fit its state</sub>
</p>

- **Services with traffic lights**: Open WebUI, SearXNG and OpenCode server —
  green (port open and HTTP answers), amber (port open, no proper answer),
  grey (off) — with start / restart / stop through the configured scripts. A row
  shows only the actions that fit its state; while the state is unclear (amber)
  all of them stay visible. SearXNG also has its own start button (new in 0.4.0): no restart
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
- **Backup item in the ⚙ menu (admin only, optional)**: the *Backup* item
  sits in the gear menu under *Download certificate* (19.12.) — no longer as
  a card in the left rail. If nothing is configured the item stays hidden —
  back up however you like. With a `backup` entry in `config.json` the item
  asks what should be backed up (a selection dialog, if `backup.options` maps
  its switches) and shows the last run and its result right at the item. It
  also lists the error lines of the last backup protocol (at most 5) and warns
  when the last backup is 7 days old or older. While a backup runs the item
  shows a progress bar (percent, GB done/total, label, elapsed minutes) when
  the script prints lines of the form `##P|<doneBytes>|<totalBytes>|<label>`
  to stdout; scripts without these lines behave exactly as before. The message
  bar at the bottom then also shows a live line with percent, size, elapsed time
  and a small bar, so the gear menu does not have to stay open; the line
  disappears when the backup finishes.
  With `backup.selectable` (default `false`) the dialog instead lists the parts
  your script answers to `-Liste` with their sizes, sums them against the free
  space and remembers the last choice; the run then backs up only the selected
  parts via `-Auswahl id1,id2`. Single projects are listed under their own
  *Projects* heading; new projects are checked by default.
  *Experimental*: the dialog and the result display depend on your own
  script's switches and its output; it is not guaranteed to work the same way
  with every script.
- **AI Full Stop** (hero): opens a checkbox dialog — engines, web (Open WebUI
  + SearXNG) and OpenCode Phone are checked by default; the desktop app is
  not, and its entry warns that running sessions (assistant sessions
  included) end with it. WSL (when enabled) always stops along and is not
  part of the dialog. Afterwards the dashboard warns if VRAM is still in use.
- **Power**: sleep, restart and shutdown (30 second delay), each with
  confirmation. While a countdown runs, a banner at the top offers *Cancel*. The
  arrow below AI Full Stop folds the three buttons, the header folds the whole
  system block — both states are remembered per device.
- **Back after restart and shutdown**: both use the Windows variants `shutdown /g`
  and `/sg`. If Windows allows automatic sign-in after a restart (Settings →
  Accounts → Sign-in options), it signs in and locks the PC at the next start.
  With the autostart installed, locAIdash is then reachable without anyone at the
  PC. Otherwise it starts once you sign in.
- **Wake-on-LAN**: locAIdash runs on the PC it controls, so it cannot wake that
  PC. Use your router's Wake-on-LAN function for that. Sleep leaves the wake
  events of Windows switched on. Try waking once at home before you rely on it
  from outside.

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
- **Speed test** uses the loaded Basalt model first, then the loaded Strata
  model, and otherwise a loaded model from an added engine. Every engine must
  serve the OpenAI-compatible `/v1/chat/completions` endpoint.
- **Strata**: current model shown, start button, stop through the existing
  script; a model picker only appears with a configured start script (above).
- Roles apply as usual: loading needs admin, or family with
  `roles.family_can_start_models`; unloading needs admin.
- In test mode (`dry_run`), load and unload only show the exact requests that
  would be sent.