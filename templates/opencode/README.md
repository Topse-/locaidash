# OpenCode Phone templates

Copy `OpenCode-Server-start.ps1`, `OpenCode-Server-stop.ps1` (and, if the defaults do not fit, `opencode.config.example.json` as
`opencode.config.json`) into the tools folder (`paths.tools_dir`). Non-interactive; port 4096; background start with
`opencode-server.pid` and `opencode-server.log` next to the script.

- **Strata key pick-up**: if Strata runs, the newest instance file in `%USERPROFILE%\.strata\data\native-instances` is read, the
  loaded model is looked up and `STRATA_BASE_URL`, `STRATA_API_KEY` and `OPENCODE_MODEL` are set for the OpenCode child process only.
  The key is never printed, logged or written. The dashboard restarts OpenCode after a Strata restart, so the new key is picked up.
  In your OpenCode config use `{env:STRATA_BASE_URL}` and `{env:STRATA_API_KEY}` for the provider.
- **Password**: read from `password_file` (default `opencode-server.pw`); created with owner-only rights if missing; never printed.
- **Bind**: `127.0.0.1` (default), a LAN IPv4, or `auto-lan`. `0.0.0.0` is refused. Open the firewall only after asking the user.
- **Stop** ends only the OpenCode process (checked by name/command line), not other programs on the port.
- When you start the script from another program, redirect its output to a file (the background server inherits a pipe otherwise).