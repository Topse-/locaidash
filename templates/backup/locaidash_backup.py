# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
# This program is free software under the GNU Affero General Public License v3 (see LICENSE); WITHOUT ANY WARRANTY.#
"""Neutral backup script for the locAIdash dashboard (Python 3.10+, standard library only).

Copies the parts you configure into one snapshot folder on the backup target.
No encryption, no network, no other programs. Known secret files are left out by
file name and named in the protocol (never copied, never printed).

Usage:
  python locaidash_backup.py list [--config PATH]
  python locaidash_backup.py backup [--config PATH] [--select ID1,ID2]

Settings: backup.config.json next to this script (or --config PATH); see README.md.
Exit codes: 0 = ok, 1 = finished with file errors, 2 = settings/selection,
3 = target missing, too little space or snapshot name taken.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
import time
from datetime import datetime
from urllib.parse import quote

CHUNK = 1024 * 1024
SPACE_SLACK = 100 * 1024 * 1024  # keep 100 MiB free on top of (total + 1 percent)

# Same ids as the dashboard expects (locaidash.py, _BACKUP_ITEM_ID_RE).
ITEM_ID_RE = re.compile(r"^(config|projekte|owui|tools|wsl|(basalt|strata):[A-Za-z0-9._ -]{1,150}|projekt:[^,\\/\"']{1,150})$")

SECRET_PATTERNS = ["*.key", "*.pw", "*.pfx", "*.p12", "*.pem", "id_rsa*", "id_ed25519*",
                   "id_ecdsa*", ".env", ".env.*", "auth.json", "devices.json", "credentials*",
                   "*password*.txt", "*passwort*.txt", ".webui_secret_key"]
DEFAULT_EXCLUDE_DIRS = ["node_modules", ".venv", "venv", "__pycache__", ".cache"]
SQLITE_SIDECARS = ("-wal", "-shm", "-journal")
SQLITE_BUSY_SEC = 30.0         # a locked database is waited for at most this long
SQLITE_LOCK_TIMEOUT_SEC = 0.5  # short lock timeout on the read-only connection
RENAME_RETRY_SEC = 5.0         # the final rename is retried this long (virus scanners)


class BackupError(Exception):
    """Settings/selection problem (code 2) or backup target problem (code 3)."""

    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


class SqliteBusy(Exception):
    """The database is locked by another program for longer than SQLITE_BUSY_SEC."""


def fs(path: str) -> str:
    """Extended-length path for Windows file operations, so paths over 260 chars work."""
    if os.name != "nt":
        return path
    ap = os.path.abspath(path)
    if ap.startswith("\\\\?\\"):
        return ap
    if ap.startswith("\\\\"):
        return "\\\\?\\UNC\\" + ap[2:]
    return "\\\\?\\" + ap


def plain(path: str) -> str:
    """Without the extended-length prefix, for the manifest and the protocol."""
    if path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path[8:]
    if path.startswith("\\\\?\\"):
        return path[4:]
    return path


def is_link(path: str) -> bool:
    """True for the name surrogates that stand for another path: junctions
    and symlinks. Other reparse points (a cloud placeholder, for example)
    are ordinary files or folders and are not links."""
    try:
        st = os.lstat(fs(path))
    except OSError:
        return False
    tag = getattr(st, "st_reparse_tag", None)
    if tag is not None:
        # The reparse tag tells the name surrogates apart from the rest;
        # the tags of junctions and symlinks have this bit set.
        return bool(tag & 0x20000000)
    # Python without st_reparse_tag: the attribute check is the fallback.
    return bool(st.st_mode & stat.S_IFLNK == stat.S_IFLNK
                or getattr(st, "st_file_attributes", 0) & 0x400)


def _path_variants(path: str) -> set:
    """The absolute and the realpath form of a path, both normcase-folded."""
    ap = os.path.abspath(path)
    try:
        rp = os.path.realpath(path)
    except OSError:
        rp = ap
    return {os.path.normcase(ap), os.path.normcase(rp)}


def _contains(outer: str, inner: str) -> bool:
    """True when inner == outer or lies inside it. Both the absolute and the
    realpath form are checked; drive roots like C:\\ are handled correctly."""
    for o in _path_variants(outer):
        for i in _path_variants(inner):
            if o == i:
                return True
            base = o.rstrip(os.sep)
            if base:
                if i.startswith(base + os.sep):
                    return True
            elif o.endswith(os.sep) and i.startswith(os.sep):
                return True
    return False


def _match_any(name: str, patterns: list) -> bool:
    low = name.lower()
    return any(fnmatch.fnmatchcase(low, p.lower()) for p in patterns)


def is_secret_name(name: str) -> bool:
    """Known secret file names (case-insensitive); *.example files are always kept."""
    if name.lower().endswith(".example"):
        return False
    return _match_any(name, SECRET_PATTERNS)


def is_sqlite_file(path: str) -> bool:
    """SQLite is recognised by its header, not by its name."""
    try:
        with open(fs(path), "rb") as fh:
            return fh.read(16) == b"SQLite format 3\0"
    except OSError:
        return False


def has_unsaved_data(path: str) -> bool:
    """True when a non-empty -wal or -journal lies next to a database: data
    SQLite has not written into the database file yet. An empty side file or
    a -shm alone does not count."""
    for suffix in ("-wal", "-journal"):
        try:
            if os.path.getsize(fs(path + suffix)) > 0:
                return True
        except OSError:
            pass
    return False


def _sidecar_base(name: str):
    """The base name of a -wal/-shm/-journal file (case-insensitive), or None."""
    low = name.lower()
    for suffix in SQLITE_SIDECARS:
        if low.endswith(suffix):
            return name[:-len(suffix)]
    return None


_STR_KEYS = ("target_dir", "python_exe", "owui_data_dir", "projects_dir",
             "basalt_models_dir", "strata_models_dir")
_LIST_KEYS = ("config_paths", "tools_paths", "exclude_dirs", "exclude_files")


def default_config_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "backup.config.json")


def load_config(path: str) -> dict:
    """Read and check the settings file (%VARS% expanded, utf-8-sig accepted)."""
    p = os.path.abspath(path)
    if not os.path.isfile(fs(p)):
        raise BackupError(f"settings file not found: {p}")
    try:
        with open(fs(p), "r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except ValueError as exc:
        raise BackupError(f"settings file is not valid JSON: {exc}") from exc
    except OSError as exc:
        raise BackupError(f"settings file cannot be read: {exc}") from exc
    if not isinstance(data, dict):
        raise BackupError("settings file must contain a JSON object")
    cfg: dict = {}
    for key in _STR_KEYS:
        value = data.get(key, "")
        if not isinstance(value, str):
            raise BackupError(f"settings key {key!r} must be a string")
        cfg[key] = os.path.expandvars(value).strip()
    for key in _LIST_KEYS:
        value = data.get(key, None)
        if value is None:
            # Only a MISSING key gets the defaults; [] means "exclude nothing".
            value = list(DEFAULT_EXCLUDE_DIRS) if key == "exclude_dirs" else []
        if not isinstance(value, list) or any(not isinstance(x, str) for x in value):
            raise BackupError(f"settings key {key!r} must be a list of strings")
        cfg[key] = [os.path.expandvars(x).strip() for x in value]

    def abs_setting(key: str, value: str) -> str:
        """Every path setting must be absolute after %VARS% expansion (an
        unresolved %VAR% is therefore an error too); stored normalised."""
        if not value:
            return value
        if not os.path.isabs(value):
            raise BackupError(f"settings key {key!r} must be an absolute path: {value}")
        return os.path.normpath(value)

    for key in ("target_dir", "owui_data_dir", "projects_dir",
                "basalt_models_dir", "strata_models_dir"):
        cfg[key] = abs_setting(key, cfg[key])
    for key in ("config_paths", "tools_paths"):
        cfg[key] = [abs_setting(key, v) for v in cfg[key]]
    return cfg


def free_bytes_on(path: str) -> int:
    return shutil.disk_usage(fs(path)).free


def snapshot_name(now=None) -> str:
    return (now or datetime.now()).strftime("%Y-%m-%d_%H-%M")


def _add_roots(roots: list, sources: list, notes: list, what: str) -> list:
    """Add the existing sources as roots. Returns the configured sources that
    do not exist (they are also named on stderr)."""
    missing: list = []
    for s in sources:
        if not s:
            continue
        if is_link(s):
            notes.append(f"{what}: link skipped, never followed: {s}")
            continue
        if os.path.isdir(fs(s)):
            roots.append({"source": s, "kind": "dir"})
        elif os.path.isfile(fs(s)):
            roots.append({"source": s, "kind": "file"})
        else:
            notes.append(f"{what}: source does not exist, not listed: {s}")
            missing.append(s)
    return missing


def collect_parts(cfg: dict):
    """All parts the settings offer, in dashboard order.
    Returns (parts, stderr notes, unavailable). Configured sources that do not
    exist end up in part['missing'] (an error when the part is chosen); whole
    parts that are missing or skipped are named in unavailable and on stderr,
    never backed up silently."""
    parts: list = []
    notes: list = []
    unavailable: list = []

    def add(pid: str, group: str, label: str, default: bool, roots: list,
            missing: list) -> bool:
        if not roots:
            for s in missing:
                unavailable.append(f"{pid}: source does not exist: {s}")
            return False
        if not ITEM_ID_RE.match(pid):
            notes.append(f"skipped, name not allowed for an item id: {pid}")
            unavailable.append(f"{pid}: name not allowed for an item id")
            return False
        parts.append({"id": pid, "group": group, "label": label,
                      "default": default, "roots": roots, "missing": missing})
        return True

    roots = []
    add("config", "basis", "Configuration files", True, roots,
        _add_roots(roots, cfg["config_paths"], notes, "config"))

    roots = []
    missing = _add_roots(roots, [cfg["owui_data_dir"]], notes, "owui") \
        if cfg["owui_data_dir"] else []
    add("owui", "basis", "Open WebUI data", True, roots, missing)

    roots = []
    add("tools", "basis", "Tools and scripts", True, roots,
        _add_roots(roots, cfg["tools_paths"], notes, "tools"))

    proj = cfg["projects_dir"]
    if proj:
        if os.path.isdir(fs(proj)):
            names = []
            try:
                entries = list(os.scandir(fs(proj)))
            except OSError as exc:
                notes.append(f"projects_dir cannot be read: {proj}: {exc}")
                unavailable.append(f"projekte: projects_dir cannot be read: {proj}")
                entries = []
            for e in entries:
                try:
                    if not e.is_dir(follow_symlinks=False):
                        continue
                    if is_link(e.path):
                        notes.append(f"projects_dir: link skipped, never followed: {plain(e.path)}")
                        unavailable.append(f"projekt:{e.name}: link skipped, never followed")
                        continue
                    names.append(e.name)
                except OSError:
                    continue
            for name in sorted(names):
                add(f"projekt:{name}", "projekte", f"Project: {name}", True,
                    [{"source": os.path.join(proj, name), "kind": "dir"}], [])
        else:
            notes.append(f"projects_dir does not exist, not listed: {proj}")
            unavailable.append(f"projekte: projects_dir does not exist: {proj}")

    bdir = cfg["basalt_models_dir"]
    if bdir:
        if os.path.isdir(fs(bdir)):
            seen = set()
            found = []
            stack = [bdir]
            while stack:
                d = stack.pop()
                try:
                    entries = list(os.scandir(fs(d)))
                except OSError as exc:
                    notes.append(f"basalt_models_dir cannot be read: {plain(d)}: {exc}")
                    continue
                for e in entries:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if is_link(e.path):
                                notes.append(f"link skipped, never followed: {plain(e.path)}")
                                continue
                            if _match_any(e.name, cfg["exclude_dirs"]):
                                continue
                            stack.append(e.path)
                        elif e.is_file(follow_symlinks=False) and e.name.lower().endswith(".basalt"):
                            found.append((e.name, plain(e.path)))
                    except OSError:
                        continue
            added = 0
            for name, path in sorted(found):
                if name in seen:
                    notes.append(f"skipped, duplicate basalt file name: {name}")
                    continue
                seen.add(name)
                if add(f"basalt:{name}", "basalt", f"Basalt model: {name}", False,
                       [{"source": path, "kind": "file"}], []):
                    added += 1
            if not found:
                unavailable.append(f"basalt: no *.basalt file in: {bdir}")
            elif added == 0 and not any(u.startswith("basalt:") for u in unavailable):
                unavailable.append(f"basalt: no usable model file in: {bdir}")
        else:
            notes.append(f"basalt_models_dir does not exist, not listed: {bdir}")
            unavailable.append(f"basalt: basalt_models_dir does not exist: {bdir}")

    sdir = cfg["strata_models_dir"]
    if sdir:
        if os.path.isdir(fs(sdir)):
            try:
                entries = sorted(os.scandir(fs(sdir)), key=lambda e: e.name)
            except OSError as exc:
                notes.append(f"strata_models_dir cannot be read: {sdir}: {exc}")
                entries = []
            added = 0
            for e in entries:
                try:
                    if is_link(e.path):
                        notes.append(f"link skipped, never followed: {plain(e.path)}")
                        unavailable.append(f"strata:{e.name}: link skipped, never followed")
                        continue
                    if e.is_dir(follow_symlinks=False):
                        if _match_any(e.name, cfg["exclude_dirs"]):
                            continue
                        if add(f"strata:{e.name}", "strata", f"Strata: {e.name}", False,
                               [{"source": plain(e.path), "kind": "dir"}], []):
                            added += 1
                    elif e.name.lower().endswith(".gguf"):
                        if add(f"strata:{e.name}", "strata", f"Strata: {e.name}", False,
                               [{"source": plain(e.path), "kind": "file"}], []):
                            added += 1
                except OSError:
                    continue
            if not entries:
                unavailable.append(f"strata: no usable file in: {sdir}")
            elif added == 0 and not any(u.startswith("strata:") for u in unavailable):
                unavailable.append(f"strata: no usable file in: {sdir}")
        else:
            notes.append(f"strata_models_dir does not exist, not listed: {sdir}")
            unavailable.append(f"strata: strata_models_dir does not exist: {sdir}")

    return parts, notes, unavailable


def plan_part(part: dict, cfg: dict) -> dict:
    """Walk all roots of one part (read-only). Returns files (with root number,
    absolute path, '/'-separated relative path, byte size and sqlite flag),
    the empty folders to keep, omitted secret/excluded files, skipped links
    and errors."""
    files: list = []
    dirs: list = []
    omitted: list = []
    skipped: list = []
    errors: list = []
    exclude_dirs = cfg["exclude_dirs"]
    exclude_files = cfg["exclude_files"]

    for root_no, root in enumerate(part["roots"], start=1):
        source = root["source"]
        if root["kind"] == "file":
            if is_link(source):
                skipped.append(source)
                continue
            if not os.path.isfile(fs(source)):
                errors.append(f"{part['id']}: source does not exist: {source}")
                continue
            name = os.path.basename(source)
            if _match_any(name, exclude_files) or is_secret_name(name):
                omitted.append(source)
                continue
            try:
                size = os.stat(fs(source)).st_size
            except OSError as exc:
                errors.append(f"{part['id']}: {source}: {exc}")
                continue
            files.append({"root": root_no, "abs": source, "rel": name,
                          "bytes": size, "sqlite": is_sqlite_file(source)})
            continue

        if is_link(source):
            skipped.append(source)
            continue
        if not os.path.isdir(fs(source)):
            errors.append(f"{part['id']}: source does not exist: {source}")
            continue
        stack = [source]
        while stack:
            d = stack.pop()
            try:
                entries = sorted(os.scandir(fs(d)), key=lambda e: e.name)
            except OSError as exc:
                errors.append(f"{part['id']}: {plain(d)}: {exc}")
                continue
            names = {e.name for e in entries}
            direct_files = 0
            for e in entries:
                name = e.name
                p = plain(e.path)
                try:
                    st = os.lstat(fs(e.path))
                except OSError as exc:
                    errors.append(f"{part['id']}: {p}: {exc}")
                    continue
                if is_link(e.path):
                    skipped.append(p)  # never follow links
                    continue
                if st.st_mode & stat.S_IFDIR == stat.S_IFDIR:
                    if _match_any(name, exclude_dirs):
                        continue
                    stack.append(e.path)
                    continue
                if not st.st_mode & stat.S_IFREG:
                    continue
                base = _sidecar_base(name)
                if base is not None and base in names \
                        and is_sqlite_file(os.path.join(d, base)):
                    continue  # -wal/-shm/-journal of a real database: never copied, never listed
                if _match_any(name, exclude_files) or is_secret_name(name):
                    omitted.append(p)
                    continue
                files.append({"root": root_no, "abs": p,
                              "rel": os.path.relpath(fs(e.path), fs(source)).replace(os.sep, "/"),
                              "bytes": st.st_size, "sqlite": is_sqlite_file(e.path)})
                direct_files += 1
            if direct_files == 0 and d != source:
                # An empty folder (no copied file directly inside) is kept,
                # otherwise for example Git repositories would lose their structure.
                dirs.append({"root": root_no,
                             "rel": os.path.relpath(fs(d), fs(source)).replace(os.sep, "/")})
    return {"files": files, "dirs": dirs, "omitted": omitted,
            "skipped": skipped, "errors": errors}


class Progress:
    """'##P|done|total|label' on stdout, at most twice a second and once at the end."""

    def __init__(self) -> None:
        self.done = 0
        self.total = 0
        self.label = ""
        self._last = 0.0

    def start(self, total: int) -> None:
        self.done, self.total = 0, total
        self._last = time.monotonic()

    def tick(self, delta: int) -> None:
        self.done += delta
        now = time.monotonic()
        if now - self._last >= 0.5:
            self._last = now
            self._emit()

    def finish(self) -> None:
        self._emit()

    def _emit(self) -> None:
        sys.stdout.write(f"##P|{self.done}|{self.total}|{self.label}\n")
        sys.stdout.flush()


def _remove_quiet(path: str) -> None:
    try:
        os.remove(fs(path))
    except OSError:
        pass


def copy_file(src: str, dst: str, on_bytes=None):
    """Stream one file in chunks and hash it while copying; keep the modification
    time. Size or mtime changed during the copy: try once more, then an error.
    Returns (sha256, bytes, error or None)."""
    last_err = None
    for _ in range(2):
        try:
            st1 = os.stat(fs(src))
            digest = hashlib.sha256()
            size = 0
            with open(fs(src), "rb") as fi, open(fs(dst), "wb") as fo:
                while True:
                    chunk = fi.read(CHUNK)
                    if not chunk:
                        break
                    digest.update(chunk)
                    size += len(chunk)
                    fo.write(chunk)
                    if on_bytes:
                        on_bytes(len(chunk))
            st2 = os.stat(fs(src))
            if st2.st_size != st1.st_size or st2.st_mtime_ns != st1.st_mtime_ns:
                last_err = "file changed during the copy"
                continue
            try:
                os.utime(fs(dst), ns=(st2.st_atime_ns, st2.st_mtime_ns))
            except OSError:
                pass
            return digest.hexdigest(), size, None
        except OSError as exc:
            last_err = str(exc)
    return None, 0, last_err or "copy failed"


def sha256_of(path: str):
    try:
        digest = hashlib.sha256()
        size = 0
        with open(fs(path), "rb") as fh:
            while True:
                chunk = fh.read(CHUNK)
                if not chunk:
                    break
                digest.update(chunk)
                size += len(chunk)
        return digest.hexdigest(), size, None
    except OSError as exc:
        return None, 0, str(exc)


def copy_sqlite(src: str, dst: str):
    """Copy a (possibly live) SQLite database with the backup API from a
    read-only connection; PRAGMA integrity_check on the copy must say ok.
    A database that another program holds with an exclusive lock is waited for
    at most SQLITE_BUSY_SEC (the progress callback ends the attempt), never
    forever. Never falls back to a raw copy. Returns (error or None)."""
    _remove_quiet(dst)
    deadline = time.monotonic() + SQLITE_BUSY_SEC

    def on_progress(status, remaining, total):
        # 5 = SQLITE_BUSY, 6 = SQLITE_LOCKED: another program holds the database.
        if (status == 5 or status == 6) and time.monotonic() > deadline:
            raise SqliteBusy(f"locked for more than {SQLITE_BUSY_SEC:g} seconds")

    try:
        # The extended-length prefix (fs) plus full percent-encoding makes long
        # and UNC paths work; SQLite decodes the URI back to the real path.
        uri = "file:" + quote(fs(src), safe="") + "?mode=ro"
        source = sqlite3.connect(uri, uri=True, timeout=SQLITE_LOCK_TIMEOUT_SEC)
        try:
            target = sqlite3.connect(fs(dst))
            try:
                source.backup(target, progress=on_progress)
                row = target.execute("PRAGMA integrity_check").fetchone()
            finally:
                target.close()
        finally:
            source.close()
    except SqliteBusy as exc:
        _remove_quiet(dst)
        return f"SQLite database is locked by another program, gave up: {exc}"
    except (sqlite3.Error, OSError) as exc:
        _remove_quiet(dst)
        return f"SQLite backup failed: {exc}"
    if not row or row[0] != "ok":
        _remove_quiet(dst)
        return "SQLite integrity_check failed on the copy"
    try:
        st = os.stat(fs(src))
        os.utime(fs(dst), ns=(st.st_atime_ns, st.st_mtime_ns))
    except OSError:
        pass
    return None


def cmd_list(args) -> int:
    """Read-only: the last stdout line is one JSON object with the parts."""
    cfg = load_config(args.config or default_config_path())
    parts, notes, unavailable = collect_parts(cfg)
    for note in notes:
        print(note, file=sys.stderr)
    for u in unavailable:
        print(u, file=sys.stderr)
    items = []
    for part in parts:
        plan = plan_part(part, cfg)
        items.append({"id": part["id"], "group": part["group"], "label": part["label"],
                      "bytes": sum(f["bytes"] for f in plan["files"]),
                      "default": part["default"]})
    free = None
    target = cfg["target_dir"]
    if target and os.path.isabs(target):
        try:
            free = free_bytes_on(target)
        except OSError:
            free = None
    sys.stdout.write(json.dumps({"items": items, "free_bytes": free}, ensure_ascii=True) + "\n")
    sys.stdout.flush()
    return 0


def run_backup(cfg: dict, selection) -> int:
    """Create one snapshot on the backup target. Returns the exit code."""
    parts, notes, unavailable = collect_parts(cfg)
    for note in notes:
        print(note, file=sys.stderr)
    for u in unavailable:
        print(u, file=sys.stderr)

    if selection is None:
        chosen = [p for p in parts if p["default"]]
    else:
        by_id = {p["id"]: p for p in parts}
        chosen = []
        seen = set()
        for sid in selection:
            if sid not in by_id:
                raise BackupError(f"unknown selection id: {sid}")
            if sid in seen:
                continue
            seen.add(sid)
            chosen.append(by_id[sid])

    # Target rules: absolute, existing, and no source/target overlap. The
    # configured directories are checked too, not only the found parts.
    target = cfg["target_dir"]
    if not target:
        raise BackupError("settings key target_dir is empty")
    if not os.path.isabs(target):
        raise BackupError(f"backup target_dir must be an absolute path: {target}")
    checked = [r["source"] for p in parts for r in p["roots"]]
    for key in ("owui_data_dir", "projects_dir", "basalt_models_dir", "strata_models_dir"):
        if cfg[key]:
            checked.append(cfg[key])
    if not os.path.isdir(fs(target)):
        raise BackupError(f"backup target does not exist: {target}", 3)
    for s in checked:
        if _contains(s, target):
            raise BackupError(f"backup target lies inside a source: {target}")
        if _contains(target, s):
            raise BackupError(f"a backup source lies inside the target: {s}")

    if not chosen:
        raise BackupError("nothing to back up: no parts selected")

    # The running folder is <name>.partial and is renamed at the end, so a broken
    # run never looks like a snapshot. Old or partial snapshots are never touched.
    name = snapshot_name()
    final = os.path.join(target, name)
    partial = final + ".partial"
    for taken in (final, partial):
        if os.path.exists(fs(taken)):
            raise BackupError(f"snapshot name already taken on the target: {taken}", 3)

    # Plan everything before the first write.
    plans = []
    omitted: list = []
    skipped: list = []
    errors: list = []
    total = 0
    for part in chosen:
        # A chosen part with at least one existing source: every configured
        # source of the same part that is missing is an error (exit 1).
        for s in part.get("missing", []):
            errors.append(f"{part['id']}: configured source does not exist: {s}")
        plan = plan_part(part, cfg)
        errors.extend(plan["errors"])
        omitted.extend(plan["omitted"])
        skipped.extend(plan["skipped"])
        size = sum(f["bytes"] for f in plan["files"])
        total += size
        plans.append((part, plan, size))

    # Free space before the first write: total + 1 percent + 100 MiB.
    need = int(total * 1.01) + SPACE_SLACK
    try:
        free = free_bytes_on(target)
    except OSError as exc:
        raise BackupError(f"backup target cannot be checked for free space: {exc}", 3) from exc
    if free < need:
        raise BackupError(f"too little free space on the backup target: "
                          f"need {need} bytes, free {free} bytes", 3)

    try:
        os.makedirs(fs(partial), exist_ok=True)
    except OSError as exc:
        raise BackupError(f"snapshot folder cannot be created: {exc}", 3) from exc

    started = time.monotonic()
    prog = Progress()
    prog.start(total)
    manifest_parts = []

    for index, (part, plan, _size) in enumerate(plans, start=1):
        part_dir = f"parts/{index:02d}"
        prog.label = part["id"]
        roots_meta = []
        part_files = []
        dirs_meta = []
        by_root = {}
        for f in plan["files"]:
            by_root.setdefault(f["root"], []).append(f)
        for root_no, root in enumerate(part["roots"], start=1):
            root_dir = f"{part_dir}/{root_no}"
            roots_meta.append({"source": root["source"], "kind": root["kind"], "dir": root_dir})
            # Empty folders are recreated, otherwise Git repos and similar
            # structures would lose their layout.
            for de in plan["dirs"]:
                if de["root"] != root_no:
                    continue
                dst_dir = os.path.join(partial, *part_dir.split("/"), str(root_no),
                                       *de["rel"].split("/"))
                try:
                    os.makedirs(fs(dst_dir), exist_ok=True)
                except OSError as exc:
                    errors.append(f"{part['id']}: {de['rel']}: {exc}")
                    continue
                dirs_meta.append({"root": root_no, "rel": de["rel"]})
            for f in by_root.get(root_no, []):
                rel_parts = part_dir.split("/") + [str(root_no)] + f["rel"].split("/")
                dst = os.path.join(partial, *rel_parts)
                try:
                    os.makedirs(os.path.dirname(fs(dst)), exist_ok=True)
                except OSError as exc:
                    errors.append(f"{part['id']}: {f['abs']}: {exc}")
                    continue
                src_sha = None
                if f["sqlite"]:
                    # The backup-API copy differs from the source in a few
                    # volatile header bytes (change counter, version-valid-
                    # for). Record the source sha so restore can tell an
                    # untouched database from a changed one.
                    # Only when the file alone holds everything: rows that are
                    # still in a -wal or -journal are in the snapshot, but not
                    # in the source file, and must not look untouched later.
                    src_sha, _ssz, _serr = sha256_of(f["abs"])
                    if has_unsaved_data(f["abs"]):
                        src_sha = None
                    err = copy_sqlite(f["abs"], dst)
                    if src_sha and (has_unsaved_data(f["abs"])
                                    or sha256_of(f["abs"])[0] != src_sha):
                        src_sha = None
                    if err is None:
                        sha, size, err = sha256_of(dst)
                    else:
                        sha, size = None, 0
                    prog.tick(f["bytes"])
                else:
                    sha, size, err = copy_file(f["abs"], dst, on_bytes=prog.tick)
                if err is not None:
                    _remove_quiet(dst)  # never leave a broken file in the snapshot
                    errors.append(f"{part['id']}: {f['abs']}: {err}")
                    continue
                entry = {"root": root_no, "rel": f["rel"],
                         "bytes": size, "sha256": sha}
                if src_sha:
                    entry["src_sha256"] = src_sha
                part_files.append(entry)
        manifest_parts.append({"id": part["id"], "label": part["label"], "dir": part_dir,
                               "roots": roots_meta, "files": part_files, "dirs": dirs_meta})

    manifest = {"format": 1,
                "created": datetime.now().isoformat(timespec="seconds"),
                "parts": manifest_parts}
    try:
        with open(fs(os.path.join(partial, "manifest.json")), "w", encoding="utf-8") as fh:
            # ensure_ascii: names that cannot be encoded stay escaped, never crash.
            json.dump(manifest, fh, ensure_ascii=True, indent=1)
    except OSError as exc:
        errors.append(f"manifest.json: {exc}")

    # Protocol first (inside .partial, with the final name), then the atomic
    # rename: a finished snapshot folder always contains its protocol.
    minutes = (time.monotonic() - started) / 60.0
    head = [f"backup target: {target}",
            f"snapshot: {name}",
            "parts: " + ", ".join(p["id"] for p, _pl, _s in plans)]
    if omitted:
        head.append("left out (secret or excluded files):")
        head.extend("  " + p for p in omitted)
    if skipped:
        head.append("skipped (links, never followed):")
        head.extend("  " + p for p in skipped)
    if unavailable:
        head.append("not available, not backed up:")
        head.extend("  " + u for u in unavailable)

    def build_text(errs: list) -> str:
        out = list(head)
        out.append(f"Dauer: {minutes:.1f} Minuten")
        if errs:
            out.append(f"{len(errs)} Fehler, siehe oben")
            out.append("FEHLER:")
            out.extend(errs)
        else:
            out.append("nichts fehlgeschlagen.")
        return "\n".join(out) + "\n"

    text = build_text(errors)
    try:
        with open(fs(os.path.join(partial, f"protokoll-{name}.txt")), "w",
                  encoding="utf-8", errors="replace") as fh:
            fh.write(text)
    except OSError as exc:
        # A snapshot without its protocol must never look like a success.
        errors.append(f"protocol file cannot be written: {exc}")
        text = build_text(errors)

    # The final rename can be blocked for a moment (virus scanners): retry
    # briefly, then give up. The folder stays .partial and the text says so.
    deadline = time.monotonic() + RENAME_RETRY_SEC
    while True:
        try:
            os.replace(fs(partial), fs(final))
            break
        except PermissionError as exc:
            if time.monotonic() < deadline:
                time.sleep(0.2)
                continue
            errors.append(f"snapshot cannot be renamed, folder stays .partial: {exc}")
            text = build_text(errors)
            break
        except OSError as exc:
            errors.append(f"snapshot cannot be renamed, folder stays .partial: {exc}")
            text = build_text(errors)
            break

    # If the folder is still .partial, its protocol must carry the final text.
    if os.path.isdir(fs(partial)):
        try:
            with open(fs(os.path.join(partial, f"protokoll-{name}.txt")), "w",
                      encoding="utf-8", errors="replace") as fh:
                fh.write(text)
        except OSError:
            pass

    prog.finish()
    sys.stdout.write(text)
    sys.stdout.flush()
    return 1 if errors else 0


def cmd_backup(args) -> int:
    cfg = load_config(args.config or default_config_path())
    selection = None
    if args.select is not None:
        selection = [s.strip() for s in args.select.split(",")]
        selection = [s for s in selection if s]
        if not selection:
            raise BackupError("the selection is empty")
    return run_backup(cfg, selection)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="locaidash_backup.py",
        description="Neutral backup for the locAIdash dashboard (backup only; see README.md).")
    sub = parser.add_subparsers(dest="command", required=True)
    p_list = sub.add_parser("list", help="list the parts as JSON (read-only)")
    p_list.add_argument("--config", default="",
                        help="settings file (default: backup.config.json next to the script)")
    p_backup = sub.add_parser("backup", help="create one snapshot on the backup target")
    p_backup.add_argument("--config", default="",
                          help="settings file (default: backup.config.json next to the script)")
    p_backup.add_argument("--select", default=None,
                          help="comma-separated part ids (default: all parts marked default)")
    return parser


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        if args.command == "list":
            return cmd_list(args)
        return cmd_backup(args)
    except BackupError as exc:
        print(str(exc), file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))