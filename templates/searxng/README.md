# SearXNG templates

One-time install (ask the user first): clone `https://github.com/searxng/searxng` into `<root>\src`, create a venv in
`<root>\.venv` with `granian` and the SearXNG requirements, and write `<root>\settings.yml` with your own random `secret_key`
(never commit it). `<root>` defaults to a `searxng` folder next to the scripts (`searxng.config.example.json`: `root`, `port`).

`SearXNG-start.ps1` binds to 127.0.0.1 only (port 8888), starts in the background, writes `searxng.pid` and logs and waits until
it answers. `SearXNG-stop.ps1` stops only the SearXNG process. Optional (documented only, never installed silently): a
scheduled task that restarts SearXNG after standby; set its name as `searxng_resume_task` in `config.json` to show the hint.