# Template test harness

Local, self-contained test harness for the OpenCode PowerShell start and stop
templates:

- `templates/opencode/OpenCode-Server-start.ps1`
- `templates/opencode/OpenCode-Server-stop.ps1`

Run it with:

```powershell
powershell -ExecutionPolicy Bypass -File tests\harness\run-tests.ps1
```

The script finds the repository from its own location, so the working
directory does not matter. It starts fake stub servers on local test ports
beginning at 4600 (the Python and cmd files in this folder) and exercises
scenarios A-G: start, repeated start, early exit, missing executable, a foreign
listener, Strata key pick-up and stop when nothing is running. The foreign
listener must survive.

No real OpenCode, SearXNG, Strata or Open WebUI service is started or stopped.
Only the stubs in this folder and the OpenCode template scripts under test are
used. At startup, the script deletes and recreates only its own `work/` folder
next to itself. Generated files include configs, logs, pid files and a generated
test password file. `work/` is git-ignored; never commit its contents.

At the end, the script stops the stubs it started. If a port stays occupied
afterwards, do not kill unrelated processes. Check which process is listening
and stop only a leftover stub from this folder.
