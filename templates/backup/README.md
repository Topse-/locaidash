# Backup template

A neutral backup script for the locAIdash dashboard: Python standard library only,
nothing is sent over a network, no other programs are needed (no 7-Zip, no robocopy).
It copies the parts you configure into one snapshot folder on your backup target.

**The backup is NOT encrypted.** Known secret files are left out by file name only,
so chats inside databases or keys inside settings files can still be in it.
Keep the target on a drive you trust.

## Setup

1. Copy the whole `backup` folder somewhere stable (for example `C:\tools\backup`).
2. Copy `backup.config.example.json` to `backup.config.json` next to the scripts and
   fill in the settings (table below). `%VARS%` like `%USERPROFILE%` are expanded.
3. Point the dashboard at it in the dashboard's own `config.json`:

   ```json
   "backup": {
     "script": "C:\\tools\\backup\\backup.ps1",
     "target_dir": "D:\\backup",
     "selectable": true
   }
   ```

   `selectable: true` makes the dashboard show the parts (via `-Liste`) and lets you
   pick them per run. Without it the dashboard backs up everything marked default.

The snapshot folder is named `yyyy-MM-dd_HH-mm`. While a backup runs it is called
`<name>.partial` and is renamed at the end, so a broken run never looks like a
snapshot. Each snapshot holds `parts\...` (the copied files and the empty folders
that are kept), `manifest.json` (hashes and the kept empty folders under `dirs`,
format 1) and `protokoll-<name>.txt` (the same text as stdout, with
`Dauer: ... Minuten` and `nichts fehlgeschlagen.` or `N Fehler, siehe oben`).

## Settings (backup.config.json)

| key | meaning |
| --- | --- |
| `target_dir` | absolute, existing folder for the snapshots. Must not lie inside a source, and no source may lie inside it. |
| `python_exe` | full path to `python.exe` (used by `backup.ps1`). Empty: a real `python` from PATH (the Microsoft Store alias does not count). |
| `config_paths` | files and/or folders with your settings; backed up as part `config`. |
| `tools_paths` | files and/or folders with your helper scripts; part `tools`. |
| `owui_data_dir` | Open WebUI data folder; part `owui`. |
| `projects_dir` | folder with your project folders; each direct subfolder becomes part `projekt:<name>`. |
| `basalt_models_dir` | folder that is searched (recursively) for `*.basalt` files; one part per file. |
| `strata_models_dir` | folder whose direct `*.gguf` files and direct subfolders become parts `strata:<name>`. |
| `exclude_dirs` | directory names (patterns, case-insensitive) never copied; default `node_modules, .venv, venv, __pycache__, .cache` when the key is missing (`[]` excludes nothing). |
| `exclude_files` | file names (patterns, case-insensitive) never copied. |

Every path setting must be an absolute path (after `%VARS%` expansion); a relative
path or an unresolved `%VAR%` is refused with exit code 2. Empty means the part is
not offered. A configured source that does not exist is named on stderr; when a
chosen part loses one of its sources the run counts an error (exit 1), and whole
parts that are missing or skipped are listed in the protocol under
`not available, not backed up:` before the `Dauer` line. Parts `config`, `owui`,
`tools` and `projekt:*` are backed up by default; `basalt:*` and `strata:*` only
when picked. One part backs up exactly one `*.basalt` file: a model split over
several parts must be picked completely, or it is not restorable.

Run it yourself with `backup.ps1 -Liste` (read-only) or `backup.ps1` /
`backup.ps1 -Auswahl config,tools`. Exit codes: 0 ok, 1 file errors,
2 settings/selection, 3 target missing, too little space or name taken.

## What is left out

- Known secret files by name (case-insensitive): `*.key`, `*.pw`, `*.pfx`, `*.p12`,
  `*.pem`, `id_rsa*`, `id_ed25519*`, `id_ecdsa*`, `.env`, `.env.*`, `auth.json`,
  `devices.json`, `credentials*`, `*password*.txt`, `*passwort*.txt`,
  `.webui_secret_key`, plus your `exclude_files`. Each is named in the protocol
  (never with its content). `*.example` files are kept.
- `exclude_dirs` directories (default: `node_modules`, `.venv`, `venv`,
  `__pycache__`, `.cache`).
- The `-wal`, `-shm` and `-journal` files of SQLite databases (the base file is
  checked by its header, not by its name). Databases themselves are copied with
  SQLite's backup API from a read-only connection and checked with
  `PRAGMA integrity_check`. A database that another program holds open is waited
  for at most 30 seconds and then named as an error. Empty `-wal`/`-shm` files
  can remain next to a closed WAL database; they are harmless.
- Symlinks, junctions and other reparse points are never followed and named as skipped.

Because the list of secrets works by file name only, anything else (chat messages in
databases, keys inside JSON/YAML settings, tokens in scripts) IS copied. Read the
warning at the top again before you pick the target.

## Restore

**Experimental.** Restoring writes over files on your PC. Make your own copy of
everything you might need to roll back before you try it. Only restore on the PC
itself, where the backup was made; the paths in the snapshot point at this PC.

The dashboard can point at it with its own `config.json`:

```json
"backup": {
  "restore_script": "C:\\tools\\backup\\restore.ps1"
}
```

What it never does: delete your own files, stop any program, or follow links
(symlinks, junctions). Some files were left out of the backup on purpose; the
protocol file in the snapshot names them. Set them again by hand if they are
missing; files that already exist at the target stay untouched.

### Steps

1. **Trial run first** (writes nothing, at any time):

   ```powershell
   powershell -ExecutionPolicy Bypass -File C:\tools\backup\restore.ps1
   ```

   It shows the plan: per part and root the source and the target, how many
   files are new, changed and identical, and up to 30 new and 30 changed
   files per root by name (the rest are only counted as `... and N more`). A root that is not in your settings is marked `WARNING: not in your
   settings`. The newest complete snapshot is restored by default; `-Snapshot
   NAME` picks another one. Without `-Echt` nothing is ever written.

2. Pick the parts: type the numbers (for example `1,3`), `a` for all, or an
   empty line to end without doing anything.

3. A real run needs `-Echt` **and** the word `RESTORE` typed after the plan.
   Before the first write it checks: programs that hold a file open (Open WebUI
   via `tasklist`), that every stored file still matches its sha256 hash, and
   that the target drive has enough free space for the files and the copies
   below. If the `owui` part is chosen and Open WebUI could not be checked
   (and no file is locked), the word `closed` confirms it and the run
   continues; `q` stops it. Any problem that remains stops the run before
   anything is written (exit 3); locked files can be re-checked with Enter.

4. Files that already exist at the target are raw-copied first into
   `<target_dir>\pre-restore\<time stamp>\<drive letter>\<path>`, with a small
   `copy-list.txt` that maps original path to copy. Only after a copy is
   verified is the original replaced. A SQLite database and its `-wal`/`-shm`/
   `-journal` files are copied as one group and put back together if the
   replace fails; on success the old side files are removed, their copies are
   in the `pre-restore` folder.

5. Identical files are not rewritten and not copied. To go back: close the
   programs that use the files and copy the files from the `pre-restore` folder
   over the current ones yourself, newest folder first. Old side files
   (`-wal`, `-shm`, `-journal`) were copied along with their database: copy
   them back together with it under their original names.

### Test target

`restore.ps1 -TestTarget <dir>` maps every path `C:\x` to `<dir>\C\x` and
touches no original file (copies of files it overwrites inside `<dir>` still go
to `pre-restore` in the backup target). `<dir>` must already exist (otherwise exit
2). Use it to try a restore without risk; the Open WebUI check is skipped.
The settings and the snapshot are still read from the real target.

Exit codes (same for `backup.ps1` and `restore.ps1`): 0 done or nothing chosen,
1 file errors (the run continued, each failed file is named), 2 invalid input
or manifest, 3 stopped before the first write.