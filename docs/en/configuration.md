# Configuration

Related pages: [Setup](setup.md) · [Dashboard](dashboard.md) ·
[Engines and services](services.md)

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
| `updates.enabled` | `true` (default) checks GitHub release metadata for Basalt and Strata at startup and then about once a day; `false` disables the check |
| `updates.basalt` | `true` (default) offers Basalt updates (check + button); `false` switches off only the Basalt part, Strata stays. This only hides the update function – it does **not** make locAIdash compatible with the Basalt desktop app |
| `history` | `interval_s` (default 30) and `hours` (default 6) for the graphs; `price_ct_kwh` = electricity price in cents (euro) per kWh (default 0 = kWh only, no cost); `base_w` = fixed allowance in watts for the unmeasured rest of the PC (default 0 = none, at most 1000) |
| `alerts` | Limits for warnings: `ram_pct` (92), `vram_pct` (97), `gpu_temp_c` (85); 0 switches that warning off. `hold_s` (60) = how long the value must last |
| `vram_overhead_mib` | Added to the model file size for the VRAM estimate (default 1500) |
| `vram_estimates_mib` | Optional fixed VRAM estimates per model file |
| `backup` | `script`, `args` and `target_dir` of your own backup script or of the template `templates/backup/backup.ps1` (optional); `options` maps the backup dialog's checkboxes onto your script's switches (`basalt_all`, `qwen_skip`, `wsl`) |
| `backup.selectable` | `false` (default). When `true`, backup parts can be chosen: your script answers `-Liste` with one JSON line `{"items":[{"id","group","label","bytes","default"}],"free_bytes":int\|null}` and backs up only the chosen parts via `-Auswahl id1,id2` |
| `backup.restore_script` | **Experimental** (databases and settings at their original places are untested; keep a separate copy of your data and start with the dry run). Optional path to your own restore script or to the template `templates/backup/restore.ps1`; empty (default) = no restore entry. When set, the ⚙ menu shows *Restore from backup* — on the PC itself only (admin, 127.0.0.1): the dashboard opens your interactive script in a new console window, as *Dry run* or as *Restore* (which adds `-Echt`). It never runs the restore itself |
| `dry_run` | `true` = test mode, nothing is started or stopped (see [Setup](setup.md#test-mode-dry-run)) |
| `sources` | `order` and `disabled` (list of source ids), normally set on the *Sources* page |
| `paths.basalt_models_dir` | Basalt model folder (default `<basalt_root>\models`) |
| `paths.strata_cmd` | Path to `strata.cmd` for the dashboard's Strata update action (default `%LOCALAPPDATA%\Strata\terminal\current\bin\strata.cmd`); the optional start script uses `strata_cmd` in its adjacent `strata.config.json` instead |
| `paths.strata_start` | Optional start script for Strata with a model picker (template `templates/strata/Strata-start.ps1`, configured via `strata.config.json` next to it); empty = Strata starts via the app as before. If you use your own copy, replace it with the new template (back it up first): the new one accepts the *Thinking* selection and passes on vision, parallel, kv and mtp |
| `paths.strata_setup` | Optional path to Strata's `setup.py` for the automatic model discovery (default: the newest version directory under `%LOCALAPPDATA%\Strata\components\control`); read as text only, nothing is executed |
| `strata_models` | Optional model list for the Strata card: `id`, `label`, `family`, `model`, optional `context` and `est_mib` (positive MiB override for the VRAM estimate). `family`, `model` and `context` reach the start script; `est_mib` is dashboard-only. Configured entries always win over the models discovered automatically (see [Engines and services](services.md)) |
| `paths.opencode_desktop` | Path to the OpenCode desktop app `OpenCode.exe` (default: `%LOCALAPPDATA%\Programs\ai.opencode.desktop\OpenCode.exe`) |
| `tiles` | Custom status tiles (experimental): list of `id`, `type` (`http`, `tcp`, `service`, `process`), `name`, `target`, optional `expect`; normally set on the *Sources* page |
| `engine_exclusive` | `true` (default) = only one engine holds a model; `false` = lock off, VRAM check only warns. Changeable on the home screen or the *Sources* page by an admin (including from a phone) |
| `engines` | Added AI engines (experimental): list of `id`, `type` (`ollama`, `llamaswap`, `lmstudio`, `llamacpp`, `openai`), `name`, `base_url` (`http://127.0.0.1:<port>`), optional `api_key_file`; normally set on the *Sources* page |
| `ui.hide` | Dashboard areas to hide: any of `steuerung` (Controls), `chat`, `opencode`, `benchmark`, `history`; empty (default) = all visible. Normally managed by an admin on the *Sources* page (card *Areas*); the hero and message banners always stay visible |

Notes:

- Many keys are normally set on the *Sources* page instead of by hand
  ([Sources (settings page)](dashboard.md#sources-settings-page)); every write
  to `config.json` from there makes a timestamped backup first.
- Feature-specific keys are documented with the feature: the chat
  (`chat.whisper`, `chat.family`, `chat.vision_models`) on the [Chat](chat.md)
  page, the library (`chat.rag`, `chat.ocr`) on the [Library](library.md)
  page, and the engines/services keys (`wsl`, `opencode_pc`, `engine_exclusive`)
  on the [Engines and services](services.md) page.
- Test mode: `"dry_run": true` — see [Setup](setup.md#test-mode-dry-run).