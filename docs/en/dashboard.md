# Dashboard — live values, history and logs

The dashboard opens with a **header** that stays visible on every tab: the
performance rings with GPU temperature and power draw, the active model and a
strip of the running services. Its ⚙ button opens *Display and account* —
colour (Ember/Neon), shape (angular/rounded), width
(normal/wide/full) and height (normal/full) on the PC, also freely by dragging the
lower right corner (double-click resets), size (70 to 200 %) and font, remembered per device and
also used by the *Sources*, *Devices*, sign-in and pairing pages. Next to it
(below it on the phone), **five tabs** organize the rest — **Controls (Engines +
Services) · Chat · OpenCode · Benchmark · History + Logs**. The system block (admin only) holds AI
Full Stop and the power actions and folds by its header; the backup lives in
the ⚙ menu. One area at a time, usable at
any window size and with more engines; the last used tab is remembered. Areas
can be hidden individually via `config.json` (key `ui.hide`, managed on the
*Sources* page in the ⚙ account menu, card *Areas*).

<p align="center">
  <img src="../../docs/screenshots/gear-menu.png" alt="The gear menu (Display and account) open over the Controls tab" width="700">
</p>
<p align="center">
  <sub><b>Gear menu</b> — sign out, language, sources, devices, certificate and backup with last run, plus colour, shape and font</sub>
</p>

Related pages: [Engines and services](services.md) · [Chat](chat.md) ·
[Library](library.md) · [Phone and access](access.md) ·
[Security](security.md) · [Configuration](configuration.md)

## Live values and overview

- **Live performance** (`nvidia-smi`): dual rings for VRAM + RAM with the GPU
  temperature and power draw in the middle, GPU and CPU load as values below; the
  history graphs live on the *History + Logs* tab.
- **Active model** shown in the header, with a built-in
  **speed test** (tok/s) on the *Benchmark* tab. The selector offers
  **Text** (the configured `speedtest.prompt`), **Chat**, **JSON** and
  **Prefill** (an assistant continuation). Each test sends one user-triggered
  request to `/v1/chat/completions`. The last 50 results are stored locally in
  `data/speedtests.json`; the history list shows the last eight, newest first,
  and labels each row with its benchmark type. A tok/s value the engine could
  not measure exactly is labelled „· estimated".
- **Memory and drives**: the overview shows used and total RAM as well as VRAM.
  The drive view lists free and total space for the fixed drives detected on
  the PC; removable, network and optical drives are skipped. *Show storage* in
  the gear menu hides or shows this view; the choice is stored per device and
  defaults to on.
  Below it, the view lists the **physical disks** Windows reports (number, media
  type, size, state) as short lines, e.g. “SSD 3 · 932 GB · OK”. The query
  (`Get-PhysicalDisk`) runs in a background thread at start and then every six
  hours (15 minutes after a failure) with a 30-second limit; a status request never waits for it. An
  unrecognised value, a failed query and the state before the first result show
  *unknown*, never *OK*. A state away from *OK* is written to the action log once
  per disk. Wear, temperature and error counts (`Get-StorageReliabilityCounter`)
  are missing on purpose: they need administrator rights, which locAIdash does
  not ask for. Physical disks are not drive letters; the view does not say which
  letter belongs to which disk.
- **Service strip** (header): a compact status of Basalt, Strata, Open WebUI,
  SearXNG and OpenCode (Phone, Desktop). Added AI engines and status tiles join
  the strip by themselves while they run; it grows with them, and from 17 entries
  on a button reveals the rest. The WSL rows (WSL, Odysseus, WSL SearXNG, WSL Ollama) only appear when
  the optional **WSL module** is enabled (new in 0.4.0, off by default);
  locAIdash never starts WSL itself.
- **Message bar** (bottom of every view, also in the full-screen chat): results
  and errors with the time, newest first. It keeps the last 50 messages of the
  open page, counts repeats and can be cleared with ×.
- **Custom status tiles (experimental, new in 0.3.0)**: show the state of your
  own local services with a traffic light and response time (display only).
  See [Custom status tiles](#custom-status-tiles-experimental).
- **Own links**: personal bookmarks on the Controls tab, managed on the *Sources*
  page. See [Own links](#own-links).

## Own links

The **Controls** tab shows your personal bookmarks as a list. They are managed
on the *Sources* page (card *Own links*; the page is admin-only): add, edit,
reorder (↑/↓) and delete (with confirmation).

- At most **20 links**. Name: 1–40 characters. Address: `http://` or `https://`
  with a host, at most 500 characters, without spaces, control characters and
  user data — anything else is rejected.
- Each link can be marked as visible for **family**. Family devices only receive
  the marked links; the server applies this filter.
- The server **never fetches the links** — they only open in the browser
  (new tab). They are stored in `data/links.json`.

## Custom status tiles (experimental)

> [!WARNING]
> **Experimental, not yet sufficiently tested.**

On the *Sources* page, **directly on the PC (`127.0.0.1`)**, you can add status
tiles from four fixed check types. While they answer, they appear in the service
strip (green or amber); the *Sources* page also shows the response time. Tiles are **display only**: there are no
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

## Sources (settings page)

> [!WARNING]
> **Experimental:** adding further sources, AI engines (Ollama,
> llama.cpp / llama-swap, LM Studio, generic OpenAI-compatible servers) and custom
> status tiles on the *Sources* page is **not yet sufficiently tested**. Use it
> with care and check the result on the dashboard.

The *Sources* page (`/settings`, admins only) detects which sources are installed
— Basalt, Strata, Open WebUI, SearXNG and OpenCode — by checking their known
files and ports (read-only).

<p align="center">
  <img src="../../docs/screenshots/sources-masked-version.png" alt="Sources page: the list of sources with the paths of Basalt unfolded" width="700">
</p>
<p align="center">
  <sub><b>Sources</b> — order, visibility and the foldable paths per source (sample data)</sub>
</p>

The page is grouped into collapsible sections: **AI engines**,
**services**, **custom tiles**, **own links**, **updates and version**,
**view** (hide areas), and **help for messages**. Only *AI engines* is open by default; the state is remembered in the
browser. The arrows move a source only within its own section. Checkboxes
and arrows save at once, typed values (paths, ports, addresses) only with the
save button of their form. Messages always appear at the bottom. The
section **Help for messages** explains typical messages (what they mean, where
they come from, what to do); a search field filters the entries directly in the
browser.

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
exists once. Added AI engines can have several instances (up to 10) — see
[Added AI engines](services.md#added-ai-engines-experimental); the custom status
tiles are above; dashboard areas are hidden in the *View* section (key `ui.hide`,
see [Configuration](configuration.md)).

## OpenCode

<p align="center">
  <img src="../../docs/screenshots/opencode-list.png" alt="OpenCode tab with the list of sessions" width="640">
</p>
<p align="center">
  <sub><b>OpenCode</b> — the sessions on the PC with project, model and time (sample data)</sub>
</p>

The *OpenCode* tab (admin devices only) shows the sessions on this PC. It uses the
background service first; the phone server is the reserve. The OpenCode program on
the PC does not need to be open. The start button starts the background service
(admin action `opencode_service_start`). Open a session, send a message, stop it,
and answer requests and forms. There is deliberately no "always allow" — every
approval counts once. An open session can be shown large via the ⛶ button in the
session head; the button or Esc leaves. Under the head the model button shows
the current model and opens a small panel to switch model and level inline.
The list comes from the session's own folder; the change applies from the next
answer and only for this session; the list rows name the model too. Requests
come from the server the
tab is connected to (shown below the list). The OpenCode program on the PC uses the
same background service, so its requests appear here too. A session that runs through
another server, for example the phone server, only asks there. The
credentials stay in the locAIdash process and are never delivered to a browser.
Like the other areas the tab can be hidden via `ui.hide`.

- **Status line** above the input: ready, waiting for your answer, or working, with the
  model, the current step and the time since your message. Running helper sessions are
  listed below it.
- **Steps**: tool calls and reasoning between two texts are folded into one line, for example
  “12 steps · shell 5 · write 2”; a tap shows them. The details of an approval request
  can be folded as well; the buttons stay visible.
- **Images**: the **+** button (or pasting) attaches up to four images per message. Large
  pictures and other formats are shrunk to JPEG in the browser; the server accepts PNG,
  JPEG, WebP and GIF up to 1 MB each and passes on image data only, never file paths. The
  chat shows the number of attachments, not the pictures.

OpenCode can change files and run commands on the PC, so an approval from the phone has
the same effect as one at the PC. Messages go to the model of the session; with a cloud
model OpenCode sends them to that provider.

## Benchmark

<p align="center">
  <img src="../../docs/screenshots/benchmark.png" alt="Benchmark tab with speed tests and the model comparison table" width="640">
</p>
<p align="center">
  <sub><b>Benchmark</b> — speed tests and the model comparison (sample data)</sub>
</p>

The *Benchmark* tab holds the speed test and the model comparison.

- **Speed-test history**: the last 50 results are stored with a small graph;
  the list shows the last eight, newest first, with the benchmark type.
- **Model comparison**: a table per model with the latest speed test (tok/s,
  first token), the load time of successful Basalt/Strata starts, the VRAM
  estimate for known models and a note per model row (admin only, max. 200
  characters; an empty note removes it). Stored in `data/model-compare.json`,
  at most 100 models; missing speed values are filled from the speed-test
  history.

## History

<p align="center">
  <img src="../../docs/screenshots/history.png" alt="History tab" width="640">
</p>
<p align="center">
  <sub><b>History</b> — temperature, power, load and RAM/VRAM graphs, electricity and service outages</sub>
</p>

- **History graphs**: GPU temperature, power, load and RAM/VRAM over the last
  1, 3 or 6 hours. Sampled every 30 s into a small ring buffer in `data/`;
  drawn as inline SVG (no chart library, nothing loaded from the internet).
- **Longer ranges**: 24 hours, 7 and 30 days. For these, locAIdash stores one
  row per 10 minutes with averages and maximums in `data/metrics-long.json` and
  keeps it for 31 days.
- **Electricity**: kWh for today, 7 and 30 days, and in euros with
  `history.price_ct_kwh`. **GPU** and **CPU** are measured (Windows counter
  *Energy Meter*, no administrator rights; not every PC has it). The fixed
  allowance `history.base_w` covers board, RAM, drives, fans and power-supply
  losses; the display then says *estimated*. Find the allowance with a metering
  plug: its value minus GPU and CPU. Standby and times without locAIdash are
  missing.
- **Service outages**: when Basalt, Open WebUI, SearXNG or OpenCode (Phone)
  stopped listening, and for how long. The ports are checked once a minute, so
  shorter outages can be missed. Each entry says whether locAIdash acted on the
  service shortly before. Strata is not covered.
- **Warnings**: when RAM, VRAM or GPU temperature stays at its limit for about a
  minute, a yellow notice appears at the top (`alerts`, see
  [Configuration](configuration.md)).

## Logs

<p align="center">
  <img src="../../docs/screenshots/logs.png" alt="Logs tab" width="640">
</p>
<p align="center">
  <sub><b>Logs</b> — what the dashboard did</sub>
</p>

- **Log viewer** (admin only): the action log and the service logs, secrets
  are masked.
- **Live switch** (admin only, next to the log selection): reloads the
  selected log every 3 seconds while this tab is open and the page is
  visible; it is off at every page load. Only the selected log is fetched,
  and the view scrolls to the end only if it was already at the end.
- **Download certificate** (in the ⚙ menu, no longer in this tab): installs the
  public CA on the phone so the browser warning disappears (see
  [HTTPS](security.md#https)).

## Resource use

The server is a single Python process (started with `pythonw`, no console window).
It typically uses around **35 MB of RAM**. Live metrics are polled only while a
browser page is open. For the history graphs, one `nvidia-smi` query runs every
30 seconds in the background (`history.interval_s`).