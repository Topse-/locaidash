# Open WebUI templates

Neutral start and stop scripts for [Open WebUI](https://github.com/open-webui/open-webui), used by the
Open WebUI buttons of the locAIdash dashboard (and fine to run by hand). They contain no personal data,
no keys and no machine-specific paths.

| File | Purpose |
| --- | --- |
| `start-owui.ps1` | Starts `open-webui.exe serve` in the background and waits until it answers |
| `stop-owui.ps1` | Stops only the Open WebUI process (and the child processes it started) |
| `owui.config.example.json` | Optional settings; copy to `owui.config.json` next to the scripts |

## Install

1. Open WebUI needs its own folder with a Python venv that contains `open-webui.exe`
   (`<folder>\.venv\Scripts\open-webui.exe`). The templates do not install Open WebUI.
2. Copy `start-owui.ps1`, `stop-owui.ps1` (and, if you want to change defaults, `owui.config.example.json` as
   `owui.config.json`) into that folder. Back up older scripts of the same name first.
3. Set `paths.owui_dir` in locAIdash's `config.json` to that folder. Done: the dashboard's start, stop and
   restart buttons now use these scripts. [`AGENTS.md`](../../AGENTS.md) has the same steps for AI assistants.

## Settings (`owui.config.json`, all optional)

Parameters of the scripts win over `owui.config.json`, which wins over the defaults.

| Key | Default | Meaning |
| --- | --- | --- |
| `venv_dir` | `.venv` | venv folder (relative to the script folder, or absolute) |
| `data_dir` | `data` | `DATA_DIR` for Open WebUI |
| `host` | `127.0.0.1` | bind address; use `0.0.0.0` only if other devices on your LAN need Open WebUI (and never forward the port on your router) |
| `port` | `3000` | port; locAIdash's Open WebUI tile and button expect 3000 |
| `timeout_sec` | `180` | how long the start script waits for port and `/health` |
| `env` | `{}` | extra non-secret environment variables for Open WebUI (put keys and passwords in the Open WebUI admin page, not here) |
| `searxng_port` | `0` | optional: if set, check this local SearXNG port first |
| `searxng_start` | empty | optional: script to start SearXNG if the port is closed (hidden, up to 60 s) |
| `searxng_url` | empty | optional: sets `SEARXNG_QUERY_URL` for Open WebUI |

## What `start-owui.ps1` does

- Needs no console and asks nothing (no `Read-Host`, no `Write-Host`). Status lines go to stdout and to
  `<owui_dir>\logs\start-owui.log`.
- Removes `PYTHONHOME`, `PYTHONPATH` and `VIRTUAL_ENV` from the environment, sets `DATA_DIR`, and starts
  `open-webui.exe serve --host <host> --port <port>` hidden with `Start-Process -PassThru`.
- Writes Open WebUI's output to `<owui_dir>\logs\owui-<timestamp>.out.log` / `.err.log` and its process id to
  `<owui_dir>\owui.pid`.
- Waits for the port and for `GET /health`. If Open WebUI exits early, it prints the last log lines.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Open WebUI is running (started now, or it already answered on the port) |
| 2 | Invalid settings (port, timeout, broken `owui.config.json`) |
| 3 | `open-webui.exe` not found |
| 4 | The port is used by a program that does not answer like Open WebUI |
| 5 | Open WebUI exited before it was ready (see the printed log lines) |
| 6 | Timeout: the port never opened (the process is left running) |
| 7 | Timeout: port open, but `/health` never answered (the process is left running) |

`stop-owui.ps1` uses `0` (stopped, or was not running), `2`, `4` (the port belongs to a program that does not
look like Open WebUI, so it is left alone) and `6` (still listening after the stop attempt).