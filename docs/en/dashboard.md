# Dashboard — live values, history and logs

The dashboard opens with a **header** that stays visible on every tab: the
performance rings with GPU temperature and power draw, the active model and a
strip of the running services. Its ⚙ button opens *Display and account* —
colour (Ember/Neon), shape (angular/rounded) and font, remembered per device and
also used by the *Sources*, *Devices*, sign-in and pairing pages. Next to it
(below it on the phone), **three tabs** organize the rest — **Controls (Engines +
Services) · Chat · History + Logs**. The system block (admin only) holds AI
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
  live GPU-load line and the history graphs live on the *History + Logs* tab.
- **Active model** shown in the header, with a built-in
  **speed test** (tok/s) on the *History + Logs* tab. The selector offers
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

The page is grouped into five collapsible sections: **AI engines**,
**services**, **custom tiles**, **updates and version**, and **view** (hide
areas). Only *AI engines* is open by default; the state is remembered in the
browser. The arrows move a source only within its own section. Checkboxes
and arrows save at once, typed values (paths, ports, addresses) only with the
save button of their form. Messages always appear at the bottom.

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

## History

<p align="center">
  <img src="../../docs/screenshots/history.png" alt="History tab" width="640">
</p>
<p align="center">
  <sub><b>History</b> — temperature, power, load and RAM/VRAM graphs, speed tests</sub>
</p>

- **History graphs**: GPU temperature, power, load and RAM/VRAM over the last
  1, 3 or 6 hours. Sampled every 30 s into a small ring buffer in `data/`;
  drawn as inline SVG (no chart library, nothing loaded from the internet).
- **Speed-test history**: the last 50 results are stored with a small graph;
  the list shows the last eight, newest first, with the benchmark type.

## Logs

<p align="center">
  <img src="../../docs/screenshots/logs.png" alt="Logs tab" width="640">
</p>
<p align="center">
  <sub><b>Logs</b> — what the dashboard did</sub>
</p>

- **Log viewer** (admin only): the action log and the service logs, secrets
  are masked.
- **Download certificate** (in the ⚙ menu, no longer in this tab): installs the
  public CA on the phone so the browser warning disappears (see
  [HTTPS](security.md#https)).

## Resource use

The server is a single Python process (started with `pythonw`, no console window).
It typically uses around **35 MB of RAM**. Live metrics are polled only while a
browser page is open. For the history graphs, one `nvidia-smi` query runs every
30 seconds in the background (`history.interval_s`).