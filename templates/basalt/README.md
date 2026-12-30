# Basalt model helper template

`basalt-model.py` is a neutral helper for Basalt model selection and loading. It is **not part of
locAIdash**: copy it into your Basalt folder (`paths.basalt_root`, the folder with `bin\basalt.exe`
and `models\`) as `basalt-model.py`. The Basalt buttons in the dashboard call it (`status`,
`select`, `load`, `wait`); your own scripts can also use `ensure-opencode` and `check-strata`.
Without it the Basalt buttons report "helper script not found" and point here.

## Interface

- Human text goes to stderr, machine JSON goes to stdout (the dashboard reads only the JSON fields).
- Exit codes: `select` 0/1, `load` 0/2 (blocked by Strata) /3 (load failed), `wait` 0/1,
  `ensure-opencode` 0/1, `check-strata` 0/2, `status` 0.
- `select --file <name>` looks for `<name>.basalt` in `models\`; without `--file` it picks the
  default (currently loaded model, else last used, else the first entry of the config) and asks
  interactively only on a terminal.

## Settings at the top of the script

- `ROOT` defaults to the script's own folder (your Basalt folder), so no path editing is needed.
- `PORT` is the Basalt server port and `BASE` the URL built from it (default `http://127.0.0.1:8080`).
  The port is read from the environment variable `LOCAIDASH_BASALT_PORT` (decimal integer 1..65535;
  missing or invalid falls back to 8080); locAIdash sets it automatically from `ports.basalt`.
  If you keep your own copy of `basalt-model.py`, replace it with this template (back it up first)
  when your Basalt port is not 8080: older copies do not read the port from locAIdash.
- `DEFAULT_ENTRY` are the values a newly registered model entry in the config gets.
- `EXTRA_CONFIGS` is the multi-config support: Basalt 0.7 `basalt serve --config X` only switches
  between models listed in exactly that config. Map a lowercase substring of the model file name
  to an extra config file (e.g. `basalt_config.<name>.json`) with its own entry defaults and CLI
  flags. Empty list = all models live in `basalt_config.json`.

## Notes

- Nothing is deleted: config edits are backed up as `<name>.bak-<timestamp>` first.
- It refuses to load while Strata runs (Basalt and Strata must not hold the GPU memory at the same
  time); `check-strata` reports the same state for your own scripts.
- `ensure-opencode` registers a model in your OpenCode config (`%USERPROFILE%\.config\opencode\
  opencode.jsonc`, path configurable at the top) under the `basalt` provider, with a backup first.
