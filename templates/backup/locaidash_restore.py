# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
# This program is free software under the GNU Affero General Public License v3 (see LICENSE); WITHOUT ANY WARRANTY.#
"""Neutral restore script for the locAIdash dashboard (Python 3.10+, standard library only).

Restores parts from a snapshot made by locaidash_backup.py. It never deletes
anything, never stops a program and never touches a file before every check
passed. The manifest is untrusted and is checked before anything else.

Usage:
  python locaidash_restore.py restore [--config PATH] [--snapshot NAME]
                                      [--select ID1,ID2] [--test-target DIR]
                                      [--echt]

Without --echt it is a trial run and writes nothing. With --echt the word
RESTORE must be typed after the plan is shown. --test-target maps C:\\x to
<dir>\\C\\x. locaidash_backup.py is loaded from this script's own folder by
path (importlib), because Python runs with -I.

Exit codes: 0 = done or nothing chosen, 1 = file errors, 2 = invalid input or
manifest, 3 = stopped before the first write.
"""
from __future__ import annotations

import argparse
import ctypes
import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))

# The backup module lives next to this script and is loaded by path, because
# Python runs isolated (-I) and the script folder is not on sys.path.
try:
    _spec = importlib.util.spec_from_file_location(
        "locaidash_backup_for_restore", os.path.join(HERE, "locaidash_backup.py"))
    B = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(B)
    BackupError = B.BackupError
except Exception:  # the backup module is missing or broken
    B = None

    class BackupError(Exception):
        def __init__(self, message: str, code: int = 2):
            super().__init__(message)
            self.code = code

if B is not None:
    fs = B.fs
    is_link = B.is_link
else:  # keeps this module importable; every restore run needs B
    def fs(path):
        return path

    def is_link(path):
        return False

SNAP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}$")
DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
RESERVED = ({"CON", "PRN", "AUX", "NUL"}
            | {f"COM{i}" for i in range(1, 10)}
            | {f"LPT{i}" for i in range(1, 10)})
TMP_SUFFIX = ".restore-tmp"


def _bad(msg: str) -> BackupError:
    return BackupError(msg, 2)


class _WriteFailed(Exception):
    """One file could not be written: the run reports it and goes on."""


def _free_tmp_path(tgt: str) -> str:
    """A free temporary name next to the target. A name that already exists
    was not created by this run: pick another one, never overwrite it."""
    tmp = tgt + TMP_SUFFIX
    n = 1
    while os.path.exists(fs(tmp)):
        tmp = f"{tgt}{TMP_SUFFIX}.{n}"
        n += 1
    return tmp


def _aside_path(path: str) -> str:
    """A free name in the same folder for a side file moved aside; an
    existing name is never overwritten."""
    aside = path + ".restore-old"
    n = 1
    while os.path.exists(fs(aside)):
        aside = f"{path}.restore-old.{n}"
        n += 1
    return aside


def _check_rel(rel, what: str) -> str:
    """A stored relative path: no '..', no drive, no ':', no reserved names,
    no trailing dot or space. Anything else is a hostile manifest (exit 2)."""
    if not isinstance(rel, str) or not rel:
        raise _bad(f"{what}: rel must be a non-empty string")
    if ":" in rel:
        raise _bad(f"{what}: rel must not contain a colon: {rel}")
    if os.path.splitdrive(rel)[0] or rel.startswith(("\\", "/")) or os.path.isabs(rel):
        raise _bad(f"{what}: rel must not be absolute: {rel}")
    for comp in re.split(r"[\\/]", rel):
        if comp in ("", ".", ".."):
            raise _bad(f"{what}: rel must not contain empty, '.' or '..' parts: {rel}")
        if comp != comp.rstrip(". "):
            raise _bad(f"{what}: a part of rel ends with a dot or space: {rel}")
        if comp.split(".")[0].upper() in RESERVED:
            raise _bad(f"{what}: rel uses a reserved Windows name: {rel}")
    return rel


def _check_source(src, what: str) -> str:
    """A manifest source: absolute on a drive letter. UNC is refused."""
    if not isinstance(src, str) or not src:
        raise _bad(f"{what}: source must be a non-empty string")
    if not DRIVE_RE.match(src):
        raise _bad(f"{what}: source must be an absolute path on a drive "
                   f"(a UNC path is refused): {src}")
    return src


def _check_int(value, what: str, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise _bad(f"{what}: must be an integer >= {minimum}")
    return value


def _under_snapshot(snap: str, path: str, what: str) -> str:
    """The path must lie inside the snapshot folder (realpath, both forms)."""
    snap_r = os.path.realpath(fs(snap))
    p_r = os.path.realpath(fs(path))
    base = snap_r.rstrip(os.sep)
    if p_r != base and not p_r.startswith(base + os.sep):
        raise _bad(f"{what}: lies outside the snapshot: {path}")
    return path


def load_manifest(snap: str, test_target: str):
    """Read manifest.json and check every entry. Returns the entries list and
    the per-part empty-folder list. Any problem is exit 2; nothing is written."""
    mpath = os.path.join(snap, "manifest.json")
    if not os.path.isfile(fs(mpath)):
        raise _bad(f"snapshot has no manifest.json: {snap}")
    try:
        with open(fs(mpath), "r", encoding="utf-8-sig") as fh:
            man = json.load(fh)
    except (ValueError, OSError) as exc:
        raise _bad(f"manifest.json cannot be read: {exc}") from exc
    if not isinstance(man, dict):
        raise _bad("manifest.json must contain a JSON object")
    if man.get("format") != 1:
        raise _bad(f"unknown manifest format: {man.get('format')!r}")
    parts = man.get("parts")
    if not isinstance(parts, list) or not parts:
        raise _bad("manifest.json: parts must be a non-empty list")

    entries: list = []
    part_dirs: list = []
    for pi, part in enumerate(parts, start=1):
        if not isinstance(part, dict):
            raise _bad(f"part {pi}: must be an object")
        pid = part.get("id")
        if not isinstance(pid, str) or not pid:
            raise _bad(f"part {pi}: id must be a non-empty string")
        what = f"part {pi} ({pid})"
        pdir = _check_rel(part.get("dir"), what)
        part_dir_abs = os.path.normpath(os.path.join(snap, *pdir.split("/")))
        _under_snapshot(snap, part_dir_abs, what + " dir")
        roots = part.get("roots")
        if not isinstance(roots, list) or not roots:
            raise _bad(f"{what}: roots must be a non-empty list")
        for ri, root in enumerate(roots, start=1):
            if not isinstance(root, dict):
                raise _bad(f"{what} root {ri}: must be an object")
            _check_source(root.get("source"), f"{what} root {ri}")
            if root.get("kind") not in ("dir", "file"):
                raise _bad(f"{what} root {ri}: kind must be 'dir' or 'file'")
            _check_rel(root.get("dir", ""), f"{what} root {ri}")
        files = part.get("files")
        if not isinstance(files, list):
            raise _bad(f"{what}: files must be a list")
        for fi, fe in enumerate(files, start=1):
            if not isinstance(fe, dict):
                raise _bad(f"{what} file {fi}: must be an object")
            fwhat = f"{what} file {fi}"
            root_no = _check_int(fe.get("root"), fwhat + " root", 1)
            if root_no > len(roots):
                raise _bad(f"{fwhat}: root {root_no} does not exist")
            rel = _check_rel(fe.get("rel"), fwhat)
            nbytes = _check_int(fe.get("bytes"), fwhat + " bytes")
            sha = fe.get("sha256")
            if not isinstance(sha, str) or not SHA_RE.match(sha):
                raise _bad(f"{fwhat}: sha256 must be 64 hex characters")
            # Optional since format 1: the source file's sha for SQLite files
            # (the stored backup-API copy differs in volatile header bytes).
            # Older manifests do not have it; classify then falls back.
            src_sha = fe.get("src_sha256")
            if src_sha is not None:
                if not isinstance(src_sha, str) or not SHA_RE.match(src_sha):
                    raise _bad(f"{fwhat}: src_sha256 must be 64 hex characters")
            root = roots[root_no - 1]
            if root["kind"] == "file" and rel != os.path.basename(root["source"]):
                raise _bad(f"{fwhat}: a file root restores to its source path, "
                           f"rel must be the file name: {rel}")
            stored = os.path.join(part_dir_abs, str(root_no), *rel.split("/"))
            stored = os.path.normpath(stored)
            _under_snapshot(snap, stored, fwhat)
            if not os.path.isfile(fs(stored)):
                raise _bad(f"{fwhat}: stored file does not exist: {stored}")
            target = map_target(root["source"], rel, test_target, root["kind"])
            _check_path_clear(target, fwhat)
            entry = {"part_index": pi, "part_id": pid, "root": root_no,
                     "rel": rel, "bytes": nbytes, "sha256": sha,
                     "stored": stored, "target": target}
            if src_sha is not None:
                entry["src_sha256"] = src_sha
            entries.append(entry)
        dirs_meta = part.get("dirs", [])
        if not isinstance(dirs_meta, list):
            raise _bad(f"{what}: dirs must be a list")
        pdirs = []
        for di, de in enumerate(dirs_meta, start=1):
            if not isinstance(de, dict):
                raise _bad(f"{what} dir {di}: must be an object")
            root_no = _check_int(de.get("root"), f"{what} dir {di} root", 1)
            if root_no > len(roots):
                raise _bad(f"{what} dir {di}: root {root_no} does not exist")
            drel = _check_rel(de.get("rel"), f"{what} dir {di}")
            target_dir = map_target(roots[root_no - 1]["source"], drel, test_target)
            _check_path_clear(target_dir, f"{what} dir {di}")
            pdirs.append(target_dir)
        label = part.get("label", "")
        if not isinstance(label, str):
            raise _bad(f"{what}: label must be a string")
        part_dirs.append({"part_index": pi, "part_id": pid, "label": label,
                          "roots": roots, "dirs": pdirs})
    return entries, part_dirs


def map_target(source: str, rel: str, test_target: str, kind: str = "dir") -> str:
    """A dir root joins rel below the source. A file root restores to exactly
    its source path (rel is the file name). With a test target, C:\\x maps to
    <test_target>\\C\\x."""
    p = source if kind == "file" else os.path.join(source, *rel.split("/"))
    if not test_target:
        return os.path.normpath(p)
    drive, rest = os.path.splitdrive(os.path.abspath(p))
    letter = drive.rstrip(":\\")
    if not letter:
        raise _bad(f"cannot map a path without a drive: {p}")
    parts = [x for x in re.split(r"[\\/]", rest) if x]
    return os.path.normpath(os.path.join(test_target, letter, *parts))


def _check_path_clear(target: str, what: str) -> None:
    """No link (junction, symlink) on the way to a target and none at the
    target itself. Such a path is refused, nothing is written through it.
    lexists is used on purpose: a broken junction still lies on the way,
    even when its target does not exist."""
    p = os.path.abspath(target)
    while True:
        if os.path.lexists(fs(p)) and is_link(p):
            raise _bad(f"{what}: refused, a link lies on the way to the target: {p}")
        parent = os.path.dirname(p)
        if not parent or parent == p:
            return
        p = parent


def pre_copy_path(target_dir: str, stamp: str, target_path: str) -> str:
    """<target_dir>\\pre-restore\\<stamp>\\<drive letter>\\<path below the drive>."""
    ap = os.path.abspath(target_path)
    drive, rest = os.path.splitdrive(ap)
    letter = drive.rstrip(":\\") or "data"
    parts = [x for x in re.split(r"[\\/]", rest) if x]
    return os.path.join(target_dir, "pre-restore", stamp, letter, *parts)


def verify_copy(src: str, dst: str):
    """Raw-copy one file and verify it by sha256. Returns an error or None."""
    _sha, _size, err = B.copy_file(src, dst)
    if err is not None:
        return f"copy failed: {err}"
    sha_s, _n, e1 = B.sha256_of(src)
    sha_d, _n, e2 = B.sha256_of(dst)
    if e1 is not None or e2 is not None:
        return "copy or original cannot be read"
    if sha_s != sha_d:
        return "copy does not match the original"
    return None


if os.name == "nt":
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _CreateFileW = _kernel32.CreateFileW
    _CreateFileW.restype = ctypes.c_void_p
    _CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                             ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
                             ctypes.c_void_p]
    _CloseHandle = _kernel32.CloseHandle
    _CloseHandle.argtypes = [ctypes.c_void_p]
    _CloseHandle.restype = ctypes.c_bool
    _GENERIC_WRITE = 0x40000000
    _OPEN_EXISTING = 3
    _FILE_ATTRIBUTE_NORMAL = 0x80
    _ERROR_SHARING_VIOLATION = 32
    _ERROR_ACCESS_DENIED = 5


def file_in_use(path: str):
    """Open an existing file for writing with no sharing (share mode 0) and
    close it at once; it is never truncated. Returns (in_use, note)."""
    if os.name != "nt" or not os.path.exists(fs(path)):
        return False, ""
    ctypes.set_last_error(0)
    h = _CreateFileW(fs(path), _GENERIC_WRITE, 0, None, _OPEN_EXISTING,
                     _FILE_ATTRIBUTE_NORMAL, None)
    err = ctypes.get_last_error()
    if h is not None and h not in (0, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF):
        _CloseHandle(h)
        return False, ""
    if err == _ERROR_SHARING_VIOLATION:
        return True, ""
    if err == _ERROR_ACCESS_DENIED:
        # A read-only file or a full deny: the write step reports it, we do not
        # remove the attribute.
        return False, "access denied (write protected?)"
    return False, f"cannot be checked (Windows error {err})"


def open_webui_running():
    """True, False or None when it could not be checked (tasklist failed)."""
    try:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq open-webui.exe", "/NH"],
                           capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return "open-webui.exe" in r.stdout.decode("utf-8", "replace").lower()


def ask(input_func, prompt: str) -> str:
    try:
        return input_func(prompt)
    except EOFError:
        raise BackupError("the input ended (no console), stopping", 3) from None


def stdin_is_console() -> bool:
    try:
        return sys.stdin is not None and sys.stdin.isatty()
    except (AttributeError, ValueError):
        return False


def find_snapshot(target_dir: str, name: str):
    """The snapshot folder to restore from. With a name: exactly that folder
    (its manifest must be valid, problems are exit 2). Without: the newest
    complete one; folders without a readable manifest are ignored with a
    message."""
    if name:
        snap = os.path.join(target_dir, name)
        if not os.path.isdir(fs(snap)):
            raise _bad(f"snapshot does not exist: {snap}")
        return snap
    try:
        entries = sorted(os.scandir(fs(target_dir)),
                         key=lambda e: e.name, reverse=True)
    except OSError as exc:
        raise BackupError(f"backup target cannot be read: {exc}", 3) from exc
    for e in entries:
        if not SNAP_RE.match(e.name):
            continue
        cand = os.path.join(target_dir, e.name)
        if not os.path.isdir(fs(cand)):
            continue
        mpath = os.path.join(cand, "manifest.json")
        if not os.path.isfile(fs(mpath)):
            print(f"snapshot ignored, no manifest.json: {e.name}")
            continue
        try:
            with open(fs(mpath), "r", encoding="utf-8-sig") as fh:
                man = json.load(fh)
        except (ValueError, OSError):
            print(f"snapshot ignored, manifest.json cannot be read: {e.name}")
            continue
        if not isinstance(man, dict) or man.get("format") != 1 \
                or not isinstance(man.get("parts"), list) or not man["parts"]:
            print(f"snapshot ignored, manifest.json is not a valid format 1: {e.name}")
            continue
        return cand
    raise _bad("no complete snapshot found on the backup target")


def choose_parts(parts: list, selection, input_func) -> list:
    """--select ids, or the interactive question. Nothing is preselected;
    empty input ends without doing anything."""
    if selection is not None:
        chosen, seen = [], set()
        by_id = {p["part_id"]: p for p in parts}
        for sid in selection:
            sid = sid.strip()
            if not sid:
                continue
            if sid not in by_id:
                raise _bad(f"unknown part id: {sid}")
            if sid in seen:
                continue
            seen.add(sid)
            chosen.append(by_id[sid])
        if not chosen:
            raise _bad("the selection is empty")
        return chosen
    print("Parts in this snapshot:")
    for i, p in enumerate(parts, start=1):
        print(f"  {i}. {p['part_id']} - {p.get('label', '')}")
    ans = ask(input_func, "Which parts? Numbers separated by commas, "
                          "a = all, empty = end: ").strip()
    if not ans:
        return []
    if ans.lower() == "a":
        return list(parts)
    chosen, seen = [], set()
    for tok in ans.split(","):
        tok = tok.strip()
        if not tok.isdigit() or not 1 <= int(tok) <= len(parts):
            raise _bad(f"not a part number: {tok}")
        p = parts[int(tok) - 1]
        if p["part_id"] not in seen:
            seen.add(p["part_id"])
            chosen.append(p)
    return chosen


def db_sidecars(target: str) -> list:
    """The -wal/-shm/-journal files that exist next to a target file."""
    out = []
    for suffix in B.SQLITE_SIDECARS:
        p = target + suffix
        if os.path.isfile(fs(p)):
            out.append(p)
    return out


def _remove(path: str) -> None:
    try:
        os.remove(fs(path))
    except OSError:
        pass


def classify(entries: list) -> list:
    """Status per entry: new (no target file), identical (same content as at
    backup time) or changed. A database whose -wal or -journal is not empty is
    changed: the newest data is in the side file, not in the database file.
    SQLite entries with a src_sha256 count as identical when the target
    matches the source sha (untouched since the backup) or the stored copy's
    sha (already restored): the backup-API copy differs from the source in a
    few volatile header bytes, so neither sha alone would cover both cases.
    Read-only: nothing is written here."""
    for e in entries:
        t = e["target"]
        if not os.path.exists(fs(t)):
            e["status"] = "new"
            continue
        if (B.is_sqlite_file(e["stored"]) or B.is_sqlite_file(t)) \
                and B.has_unsaved_data(t):
            e["status"] = "changed"
            continue
        ref_sha = e.get("src_sha256")
        if ref_sha:
            # SQLite: the target holds either the source as it was at backup
            # time (untouched) or the stored backup-API copy (already
            # restored); the copy differs from the source in a few volatile
            # header bytes, so both shas count as identical. No size pre-check:
            # the source size is not in the manifest and a matching sha of
            # the whole file is proof enough.
            sha, _n, err = B.sha256_of(t)
            e["status"] = ("identical" if (err is None
                                           and sha in (e["sha256"], ref_sha))
                           else "changed")
            continue
        try:
            st = os.stat(fs(t))
        except OSError:
            e["status"] = "changed"
            continue
        if st.st_size == e["bytes"]:
            sha, _n, err = B.sha256_of(t)
            if err is None and sha == e["sha256"]:
                e["status"] = "identical"
                continue
        e["status"] = "changed"
    return entries


def space_needed(need_write: dict, need_pre: dict, slack: int) -> dict:
    """Free bytes needed per drive: the files to write plus the pre-restore
    copies, with one percent and the slack on top. A pure function: no I/O."""
    total = {}
    for d in set(need_write) | set(need_pre):
        n = need_write.get(d, 0) + need_pre.get(d, 0)
        total[d] = int(n * 1.01) + slack
    return total


def _in_settings(source: str, cfg: dict) -> bool:
    """True when the source lies inside one of the configured paths."""
    paths = []
    for key in ("config_paths", "tools_paths"):
        paths.extend(p for p in (cfg.get(key) or [])
                     if isinstance(p, str) and p)
    for key in ("projects_dir", "owui_data_dir", "basalt_models_dir",
                "strata_models_dir"):
        v = cfg.get(key)
        if isinstance(v, str) and v:
            paths.append(v)
    return any(B._contains(p, source) for p in paths)


def cmd_restore(args, input_func=input) -> int:
    if B is None:
        raise BackupError("locaidash_backup.py is missing next to this script")
    trial = not args.echt
    if trial:
        print("Trial run: nothing will be written.")
    cfg = B.load_config(args.config or B.default_config_path())
    target_dir = cfg["target_dir"]
    if not target_dir:
        raise BackupError("settings key target_dir is empty")
    if not os.path.isdir(fs(target_dir)):
        raise BackupError(f"backup target does not exist: {target_dir}", 3)
    test_target = args.test_target
    if test_target:
        if not os.path.isabs(test_target):
            raise _bad(f"--test-target must be an absolute path: {test_target}")
        if not os.path.isdir(fs(test_target)):
            raise _bad(f"--test-target does not exist: {test_target}")

    snap = find_snapshot(target_dir, args.snapshot)
    entries, part_dirs = load_manifest(snap, test_target)
    selection = None
    if args.select is not None:
        selection = [s for s in args.select.split(",")]
    chosen = choose_parts(part_dirs, selection, input_func)
    if not chosen:
        print("Nothing was chosen. Nothing was done.")
        return 0

    chosen_idx = {p["part_index"] for p in chosen}
    entries_sel = classify([e for e in entries if e["part_index"] in chosen_idx])
    # Two stored files can point at the same target (a name that differs only
    # in case, on Windows). Same content: write it once. Different content:
    # a hostile manifest, exit 2.
    seen_t = {}
    for e in entries_sel:
        key = os.path.normcase(os.path.normpath(e["target"]))
        prev = seen_t.get(key)
        if prev is not None:
            if prev["sha256"] != e["sha256"]:
                raise _bad("two stored files with different content point at "
                           f"the same target: {e['target']}")
            e["_dup"] = True
        else:
            seen_t[key] = e
    entries_sel = [e for e in entries_sel if not e.get("_dup")]

    print(f"Snapshot: {snap}")
    for num, p in enumerate(chosen, start=1):
        es = [e for e in entries_sel if e["part_index"] == p["part_index"]]
        label = p.get("label") or p["part_id"]
        print(f"Part {num}: {p['part_id']} - {label} ({len(es)} files)")
        for ri, root in enumerate(p.get("roots") or [], start=1):
            es_r = [e for e in es if e["root"] == ri]
            n_new = sum(1 for e in es_r if e["status"] == "new")
            n_chg = sum(1 for e in es_r if e["status"] == "changed")
            n_same = sum(1 for e in es_r if e["status"] == "identical")
            print(f"  Root {ri} ({root['kind']}): {root['source']} -> "
                  f"{map_target(root['source'], '', test_target, root['kind'])}")
            if not _in_settings(root["source"], cfg):
                print("    WARNING: not in your settings")
            print(f"    new: {n_new}, changed: {n_chg}, identical: {n_same}")
            # Identical files are only counted; new and changed ones are named.
            for status in ("new", "changed"):
                named = sorted(e["target"] for e in es_r if e["status"] == status)
                for t in named[:30]:
                    print(f"    [{status}] {t}")
                if len(named) > 30:
                    print(f"    ... and {len(named) - 30} more")

    print("Some files were left out of the backup on purpose; "
          "the protocol file in the snapshot names them.")

    if trial:
        print("Trial run finished: nothing was written.")
        return 0

    ans = ask(input_func, "Type RESTORE to continue: ")
    if ans.strip() != "RESTORE":
        raise BackupError("RESTORE was not typed, nothing was written", 3)

    # Running programs and locked files, checked before anything is written.
    to_write = [e for e in entries_sel if e["status"] in ("new", "changed")]
    lock_candidates = []
    for e in to_write:
        if e["status"] == "changed":
            lock_candidates.append(e["target"])
        # A database group covers the new database too: an orphan side file
        # could hold the newest data and must be moved aside.
        if B.is_sqlite_file(e["stored"]) or B.is_sqlite_file(e["target"]):
            lock_candidates.extend(db_sidecars(e["target"]))
    owui_selected = any(p["part_id"] == "owui" for p in chosen)
    while True:
        problems = []
        locked = [p for p in lock_candidates if file_in_use(p)[0]]
        if locked:
            problems.append("These files are in use by another program. "
                            "Close the program that uses them:")
            problems.extend("  " + p for p in locked)
        ow_state = None
        if owui_selected and not test_target:
            # With --test-target nothing real is restored: the check is
            # skipped entirely.
            ow_state = open_webui_running()
            if ow_state:
                problems.append("open-webui.exe is running. Close Open WebUI "
                                "before restoring the owui part.")
            elif ow_state is None:
                problems.append("open-webui.exe could not be checked. Make sure "
                                "Open WebUI is closed and confirm.")
        if not problems:
            break
        for line in problems:
            print(line)
        if not locked and ow_state is None and len(problems) == 1:
            # The only problem is an unchecked Open WebUI: the word "closed"
            # confirms it and the run continues.
            ans = ask(input_func, 'Type "closed" to continue, or q to stop: ')
            a = ans.strip().lower()
            if a == "q":
                raise BackupError("stopped by the user, nothing was written", 3)
            if a == "closed":
                break
            continue
        ans = ask(input_func, "Press Enter to check again, or q to stop: ")
        if ans.strip().lower() == "q":
            raise BackupError("stopped by the user, nothing was written", 3)

    # Every selected stored file must match the manifest before the first write.
    for e in entries_sel:
        sha, size, err = B.sha256_of(e["stored"])
        if err is not None or sha != e["sha256"] or size != e["bytes"]:
            detail = f" ({err})" if err is not None else " (hash mismatch)"
            raise BackupError(
                f"stored file does not match the manifest: {e['stored']}{detail}", 3)

    # Pre-restore copies, grouped per database: a database and its side files
    # are raw-copied and verified together; if one member of a group fails,
    # the whole group is skipped. A new database whose side files lie next to
    # it is a group too: the orphan files are preserved.
    pre_groups = []  # (entry, [paths to copy])
    for e in to_write:
        files = []
        if e["status"] == "changed":
            files.append(e["target"])
            if B.is_sqlite_file(e["stored"]) or B.is_sqlite_file(e["target"]):
                files.extend(db_sidecars(e["target"]))
        elif B.is_sqlite_file(e["stored"]):
            files.extend(db_sidecars(e["target"]))
        if files:
            pre_groups.append((e, files))

    # Free space, per drive: the files to write on their target drive, the
    # pre-restore copies on the backup target drive (they are written
    # there), with one percent and the slack on top.
    need_write, need_pre = {}, {}
    for e in to_write:
        d = os.path.splitdrive(os.path.abspath(e["target"]))[0].upper()
        need_write[d] = need_write.get(d, 0) + e["bytes"]
    td = os.path.splitdrive(os.path.abspath(target_dir))[0].upper()
    for _e, files in pre_groups:
        for p in files:
            try:
                size = os.stat(fs(p)).st_size
            except OSError:
                size = 0
            need_pre[td] = need_pre.get(td, 0) + size
    for d, total in sorted(space_needed(need_write, need_pre,
                                        B.SPACE_SLACK).items()):
        probe = (d + "\\") if d else target_dir
        try:
            free = B.free_bytes_on(probe)
        except OSError as exc:
            raise BackupError(f"free space cannot be checked on {probe}: {exc}", 3) from exc
        if free < total:
            raise BackupError(f"too little free space on {probe}: need {total} "
                              f"bytes, free {free} bytes", 3)

    # --- the write phase: everything above wrote nothing ---
    errors: list = []
    written = 0
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    pre_root = os.path.join(target_dir, "pre-restore", stamp) if pre_groups else None
    if pre_root is not None:
        try:
            os.makedirs(fs(pre_root), exist_ok=True)
        except OSError as exc:
            raise BackupError(f"pre-restore folder cannot be created on the "
                              f"backup target: {exc}", 3) from exc

    copy_list: list = []
    for e, files in pre_groups:
        ok = True
        for src in files:
            dst = pre_copy_path(target_dir, stamp, src)
            try:
                os.makedirs(fs(os.path.dirname(dst)), exist_ok=True)
            except OSError as exc:
                errors.append(f"{src}: pre-restore folder cannot be created: {exc}")
                ok = False
                break
            err = verify_copy(src, dst)
            if err is not None:
                errors.append(f"{src}: pre-restore copy failed, the file is "
                              f"not touched: {err}")
                ok = False
                break
            copy_list.append(f"{src} -> {dst}")
        if not ok:
            # The whole group is skipped: the database is not written.
            e["_skip"] = True

    if pre_root is not None and copy_list:
        # The list is written before the first replace: the copies are named
        # even if a later step fails.
        try:
            with open(fs(os.path.join(pre_root, "copy-list.txt")), "w",
                      encoding="utf-8", errors="replace") as fh:
                fh.write("pre-restore copies (original -> copy):\n")
                fh.write("\n".join(copy_list) + "\n")
        except OSError as exc:
            raise BackupError(f"copy list cannot be written: {exc}", 3) from exc

    dir_targets = set()
    for pd in part_dirs:
        if pd["part_index"] in chosen_idx:
            dir_targets.update(pd["dirs"])
    for e in to_write:
        dir_targets.add(os.path.dirname(e["target"]))
    for d in sorted(dir_targets):
        if not d:
            continue
        try:
            os.makedirs(fs(d), exist_ok=True)
        except OSError as exc:
            errors.append(f"{d}: folder cannot be created: {exc}")

    for e in to_write:
        if e.get("_skip"):
            continue
        tgt, stored = e["target"], e["stored"]
        if e["status"] == "changed" and os.path.isfile(fs(tgt)) \
                and not os.access(fs(tgt), os.W_OK):
            # Write protection is reported, the attribute is never removed.
            errors.append(f"{tgt}: write protected, the attribute was not changed")
            continue
        # A database group: the side files are moved aside in the same folder
        # (never across volumes), removed after a successful replace and
        # moved back if anything fails.
        group = e["status"] in ("new", "changed") and \
            (B.is_sqlite_file(stored) or B.is_sqlite_file(tgt))
        renamed = []
        tmp = ""
        ok = False
        try:
            if group:
                for sc in db_sidecars(tgt):
                    aside = _aside_path(sc)
                    os.replace(fs(sc), fs(aside))
                    renamed.append((sc, aside))
            tmp = _free_tmp_path(tgt)
            sha, _size, cerr = B.copy_file(stored, tmp)
            if cerr is not None:
                raise OSError(cerr)
            if sha != e["sha256"]:
                raise _WriteFailed("copy does not match the manifest")
            try:
                os.replace(fs(tmp), fs(tgt))
            except PermissionError as exc:
                raise _WriteFailed("cannot be written (write protected or in "
                                   f"use), the attribute was not changed: {exc}")
            except OSError as exc:
                raise _WriteFailed(f"cannot be written: {exc}")
            ok = True
            written += 1
        except _WriteFailed as exc:
            errors.append(f"{tgt}: {exc}")
        except OSError as exc:
            errors.append(f"{tgt}: {exc}")
        finally:
            if tmp and os.path.exists(fs(tmp)):
                # Only remove a temporary file this run created.
                _remove(tmp)
            if group:
                if ok:
                    for _sc, aside in renamed:
                        try:
                            os.remove(fs(aside))
                        except OSError as exc:
                            errors.append(f"{aside}: renamed side file cannot "
                                          f"be removed: {exc}")
                else:
                    for _sc, aside in renamed:
                        try:
                            os.replace(fs(aside), fs(_sc))
                        except OSError as exc:
                            errors.append(f"{aside}: side file cannot be "
                                          f"moved back: {exc}")

    identical = sum(1 for e in entries_sel if e["status"] == "identical")
    print(f"Result: {written} written, {identical} identical, {len(errors)} errors.")
    if errors:
        print("Errors:")
        for x in errors:
            print(f"  {x}")
    if pre_root is not None and pre_groups:
        print(f"Pre-restore copies: {pre_root}")
    print("Nothing was deleted. No program was stopped.")
    return 1 if errors else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="locaidash_restore.py",
        description="Neutral restore for the locAIdash dashboard (see README.md).")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("restore", help="restore parts from a backup snapshot")
    p.add_argument("--config", default="",
                   help="settings file (default: backup.config.json next to the script)")
    p.add_argument("--snapshot", default="",
                   help="snapshot folder name (default: the newest complete one)")
    p.add_argument("--select", default=None,
                   help="comma-separated part ids (default: ask interactively)")
    p.add_argument("--test-target", default="",
                   help="map C:\\x to <dir>\\C\\x, touch nothing else")
    p.add_argument("--echt", action="store_true",
                   help="really write (without it: trial run, writes nothing)")
    return parser


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        code = cmd_restore(args)
    except BackupError as exc:
        print(str(exc), file=sys.stderr)
        code = exc.code
    if stdin_is_console():
        # Never close the window before the message could be read.
        try:
            input("Press Enter to close")
        except (EOFError, OSError):
            pass
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))