# Template test harness

Local, self-contained test harness for the PowerShell start/stop templates in
`templates/opencode/`, `templates/searxng/` and `templates/strata/`.

Run it with:

```powershell
powershell -ExecutionPolicy Bypass -File tests\harness\run-tests.ps1
```

The script finds the repository from its own location, so the working
directory does not matter. It starts fake stub servers on local ports
4600-4960 (the Python and cmd files in this folder) and exercises the
scenarios A-G against the template scripts: start, password handling and
stop paths, including the "foreign listener must survive" case.

Nothing real is started, stopped or sent: only the stubs in this folder and
the template scripts under test. The script creates a `work/` folder next to
itself for generated files (configs, logs, pid files and a generated test
password file). `work/` is git-ignored; never commit its contents.

The script stops its stubs when a scenario ends. If a port stays occupied
afterwards, the leftover process was started from this folder and can be
closed; do not kill unrelated Python processes.
