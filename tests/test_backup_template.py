# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
"""Tests for the neutral backup template (part 1: backup, part 2: restore).

Everything runs in temporary folders that the tests create and remove again.
No real user data, no AI program is touched. The end-to-end test runs the real
backup.ps1 with powershell.exe and feeds the captured output through the
dashboard's own functions from locaidash.py. The restore tests call the real
entry points (locaidash_restore.main, restore.ps1 through powershell.exe).
Run:  python -m unittest tests.test_backup_template -v
"""
import errno
import hashlib
import importlib
import importlib.util
import io
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
TEMPLATE_DIR = REPO / "templates" / "backup"
BACKUP_PY = TEMPLATE_DIR / "locaidash_backup.py"
BACKUP_PS1 = TEMPLATE_DIR / "backup.ps1"
RESTORE_PY = TEMPLATE_DIR / "locaidash_restore.py"
RESTORE_PS1 = TEMPLATE_DIR / "restore.ps1"
DEFAULT_EXCLUDE = ["node_modules", ".venv", "venv", "__pycache__", ".cache"]


def load_backup():
    """Load templates/backup/locaidash_backup.py by path (importlib)."""
    spec = importlib.util.spec_from_file_location("locaidash_backup", str(BACKUP_PY))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_restore():
    """Load templates/backup/locaidash_restore.py by path (importlib). The
    module loads locaidash_backup.py from its own folder itself."""
    spec = importlib.util.spec_from_file_location("locaidash_restore", str(RESTORE_PY))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_locaidash():
    """Import locaidash the same way tests/test_locaidash.py does. When both test
    modules run in one process, that module's own import (with its own config)
    wins and is reused here; a minimal config is only created when locaidash was
    not imported yet (standalone run of this file)."""
    if "locaidash" in sys.modules:
        return sys.modules["locaidash"]
    tmp = Path(tempfile.mkdtemp(prefix="locaidash-a05-cfg-"))
    old_env = os.environ.get("LOCAIDASH_CONFIG")
    try:
        pw = tmp / "pw.txt"
        pw.write_text("testpw", encoding="utf-8")
        cfg = {"port": 8099, "bind": "127.0.0.1", "password_file": str(pw),
               "data_dir": str(tmp / "data"), "log_dir": str(tmp / "logs"),
               "allowed_hosts": ["127.0.0.1", "localhost"], "dry_run": True}
        (tmp / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        os.environ["LOCAIDASH_CONFIG"] = str(tmp / "config.json")
        if str(REPO) not in sys.path:
            sys.path.insert(0, str(REPO))
        return importlib.import_module("locaidash")
    finally:
        if old_env is None:
            os.environ.pop("LOCAIDASH_CONFIG", None)
        else:
            os.environ["LOCAIDASH_CONFIG"] = old_env
        shutil.rmtree(tmp, ignore_errors=True)


class BackupTemplateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="a05-backup-test-"))
        self.src = self.tmp / "sources"
        self.target = self.tmp / "target"
        self.src.mkdir()
        self.target.mkdir()
        self.m = load_backup()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- helpers ---------------------------------------------------------
    def write_cfg(self, **over):
        cfg = {"target_dir": str(self.target), "python_exe": "",
               "config_paths": [], "tools_paths": [], "owui_data_dir": "",
               "projects_dir": "", "basalt_models_dir": "", "strata_models_dir": "",
               "exclude_dirs": list(DEFAULT_EXCLUDE), "exclude_files": []}
        cfg.update(over)
        path = self.tmp / "backup.config.json"
        path.write_text(json.dumps(cfg), encoding="utf-8")
        return str(path)

    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = self.m.main(argv)
        return code, out.getvalue(), err.getvalue()

    def backup(self, cfg_path, select=None):
        argv = ["backup", "--config", cfg_path]
        if select is not None:
            argv += ["--select", select]
        return self.run_main(argv)

    def list_parts(self, cfg_path):
        code, out, err = self.run_main(["list", "--config", cfg_path])
        self.assertEqual(code, 0, err)
        lines = [l for l in out.splitlines() if l.strip()]
        self.assertTrue(lines)
        self.assertTrue(lines[-1].lstrip().startswith("{"))
        return json.loads(lines[-1]), out, err

    def snapshots(self):
        return sorted(p for p in self.target.iterdir() if p.is_dir())

    def stored(self, snap):
        """{file name: path} of everything stored inside a snapshot."""
        return {p.name: p for p in snap.rglob("*") if p.is_file()}

    def manifest_of(self, snap):
        return json.loads((snap / "manifest.json").read_text(encoding="utf-8"))
    # -- list -------------------------------------------------------------
    def test_list_ids_groups_defaults_read_only(self):
        cfg_dir = self.src / "cfg"
        cfg_dir.mkdir()
        (cfg_dir / "app.conf").write_text("x=1", encoding="utf-8")
        proj = self.src / "projekte"
        (proj / "Prüfung Süd").mkdir(parents=True)
        (proj / "Prüfung Süd" / "note.md").write_text("hi", encoding="utf-8")
        bdir = self.src / "models"
        (bdir / "sub").mkdir(parents=True)
        (bdir / "m1.basalt").write_text("{}", encoding="utf-8")
        (bdir / "sub" / "m2.basalt").write_text("{}", encoding="utf-8")
        sdir = self.src / "strata"
        (sdir / "folder").mkdir(parents=True)
        (sdir / "big.gguf").write_bytes(b"0123456789")
        (sdir / "folder" / "w.gguf").write_bytes(b"xy")
        owui = self.src / "owui"
        owui.mkdir()
        (owui / "webui.db").write_bytes(b"data")
        tools = self.src / "tools"
        tools.mkdir()
        (tools / "start.ps1").write_text("# t", encoding="utf-8")
        path = self.write_cfg(target_dir=str(self.target), config_paths=[str(cfg_dir)],
                              tools_paths=[str(tools)], owui_data_dir=str(owui),
                              projects_dir=str(proj), basalt_models_dir=str(bdir),
                              strata_models_dir=str(sdir))
        data, out, err = self.list_parts(path)
        items = {it["id"]: it for it in data["items"]}
        self.assertEqual(items["config"]["group"], "basis")
        self.assertTrue(items["config"]["default"])
        self.assertEqual(items["owui"]["group"], "basis")
        self.assertTrue(items["owui"]["default"])
        self.assertEqual(items["tools"]["group"], "basis")
        self.assertTrue(items["tools"]["default"])
        self.assertEqual(items["projekt:Prüfung Süd"]["group"], "projekte")
        self.assertTrue(items["projekt:Prüfung Süd"]["default"])
        self.assertEqual(items["basalt:m1.basalt"]["group"], "basalt")
        self.assertFalse(items["basalt:m1.basalt"]["default"])
        self.assertIn("basalt:m2.basalt", items)  # found recursively
        self.assertIn("strata:big.gguf", items)
        self.assertIn("strata:folder", items)
        self.assertFalse(items["strata:folder"]["default"])
        self.assertEqual(items["strata:big.gguf"]["bytes"], 10)
        self.assertEqual(items["config"]["bytes"], len("x=1"))
        for iid in items:
            self.assertTrue(self.m.ITEM_ID_RE.match(iid), iid)
        # read-only: nothing written to the target, sources unchanged
        self.assertEqual(self.snapshots(), [])
        self.assertTrue((cfg_dir / "app.conf").is_file())
        self.assertTrue((proj / "Prüfung Süd" / "note.md").is_file())

    def test_list_missing_source_and_bad_id_not_listed(self):
        proj = self.src / "projekte"
        (proj / "a,b").mkdir(parents=True)  # id 'projekt:a,b' is not allowed
        path = self.write_cfg(projects_dir=str(proj),
                              basalt_models_dir=str(self.src / "fehlt"))
        data, out, err = self.list_parts(path)
        ids = [it["id"] for it in data["items"]]
        self.assertNotIn("projekt:a,b", ids)
        self.assertIn("not allowed", err)
        self.assertIn("basalt_models_dir does not exist", err)
        self.assertEqual(ids, [])

    # -- settings and selection -------------------------------------------
    def test_config_errors_exit_2_or_3(self):
        d = self.src / "c"
        d.mkdir()
        (d / "a.txt").write_text("a", encoding="utf-8")
        # missing settings file
        code, out, err = self.run_main(["backup", "--config", str(self.tmp / "nein.json")])
        self.assertEqual(code, 2)
        self.assertIn("not found", err)
        # not a JSON object
        bad = self.tmp / "bad.json"
        bad.write_text("[]", encoding="utf-8")
        code, out, err = self.run_main(["backup", "--config", str(bad)])
        self.assertEqual(code, 2)
        self.assertIn("JSON object", err)
        # wrong value type
        bad2 = self.tmp / "bad2.json"
        bad2.write_text(json.dumps({"target_dir": 5}), encoding="utf-8")
        code, out, err = self.run_main(["backup", "--config", str(bad2)])
        self.assertEqual(code, 2)
        self.assertIn("must be a string", err)
        # relative target
        path = self.write_cfg(config_paths=[str(d)], target_dir="relativ")
        code, out, err = self.backup(path)
        self.assertEqual(code, 2)
        self.assertIn("absolute", err)
        # target missing -> code 3
        path = self.write_cfg(config_paths=[str(d)], target_dir=str(self.tmp / "fehlt"))
        code, out, err = self.backup(path)
        self.assertEqual(code, 3)
        self.assertIn("does not exist", err)
        self.assertEqual(self.snapshots(), [])

    def test_unknown_or_empty_selection_exit_2(self):
        d = self.src / "c"
        d.mkdir()
        (d / "a.txt").write_text("a", encoding="utf-8")
        path = self.write_cfg(config_paths=[str(d)])
        code, out, err = self.backup(path, select="config,nicht-da")
        self.assertEqual(code, 2)
        self.assertIn("nicht-da", err)
        self.assertEqual(self.snapshots(), [])
        code, out, err = self.backup(path, select="")
        self.assertEqual(code, 2)
        self.assertIn("empty", err)
        self.assertEqual(self.snapshots(), [])

    # -- secrets ----------------------------------------------------------
    def test_secrets_left_out_examples_kept(self):
        d = self.src / "conf"
        d.mkdir()
        names = ("server.key", "api.pw", "cert.pem", "password.txt", "passwort.txt",
                 "auth.json", "devices.json", "credentials.json", ".env", ".env.local",
                 "id_rsa", "skipme.txt")
        for name in names:
            (d / name).write_text("secret", encoding="utf-8")
        (d / "server.key.example").write_text("example", encoding="utf-8")
        (d / "note.txt").write_text("public", encoding="utf-8")
        path = self.write_cfg(config_paths=[str(d)], exclude_files=["skipme.txt"])
        code, out, err = self.backup(path)
        self.assertEqual(code, 0, err)
        snap = self.snapshots()[0]
        stored = {p.name for p in snap.rglob("*") if p.is_file()}
        self.assertIn("server.key.example", stored)  # *.example wins
        self.assertIn("note.txt", stored)
        for bad in names:
            self.assertNotIn(bad, stored)
        self.assertIn("left out (secret or excluded files):", out)
        for bad in names:
            self.assertTrue(any(ln.rstrip().endswith("\\" + bad) for ln in out.splitlines()),
                            f"{bad} not named in the protocol")

    # -- SQLite -----------------------------------------------------------
    def test_sqlite_wal_live_copy(self):
        d = self.src / "db"
        d.mkdir()
        dbp = d / "chat.db"
        writer = sqlite3.connect(str(dbp))
        try:
            self.assertEqual(writer.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower(), "wal")
            writer.execute("CREATE TABLE t (x INTEGER PRIMARY KEY)")
            writer.execute("INSERT INTO t VALUES (1), (2)")
            writer.commit()
            writer.execute("INSERT INTO t VALUES (3)")
            writer.commit()  # the latest committed rows must be in the copy
            path = self.write_cfg(config_paths=[str(dbp)])
            code, out, err = self.backup(path)
            self.assertEqual(code, 0, err)
            snap = self.snapshots()[0]
            copies = [p for p in snap.rglob("*") if p.is_file() and p.name.startswith("chat.db")]
            self.assertEqual(len(copies), 1)  # the -wal sidecar is never copied
            ro = sqlite3.connect(str(copies[0]))
            try:
                rows = [r[0] for r in ro.execute("SELECT x FROM t ORDER BY x")]
            finally:
                ro.close()
            self.assertEqual(rows, [1, 2, 3])
            self.assertIn("nichts fehlgeschlagen.", out)
        finally:
            writer.close()

    def test_corrupt_sqlite_exit_1_protocol_end(self):
        d = self.src / "db2"
        d.mkdir()
        (d / "broken.db").write_bytes(b"SQLite format 3\0" + b"\x00" * 5000)
        (d / "good.txt").write_text("fine", encoding="utf-8")
        path = self.write_cfg(config_paths=[str(d)])
        code, out, err = self.backup(path)
        self.assertEqual(code, 1, err)
        self.assertIn("1 Fehler, siehe oben", out)
        lines = out.rstrip("\n").splitlines()
        self.assertEqual(lines[-2].strip(), "FEHLER:")
        self.assertIn("broken.db", lines[-1])  # the error line is the very last line
        snap = self.snapshots()[0]
        stored = {p.name for p in snap.rglob("*") if p.is_file()}
        self.assertIn("good.txt", stored)  # other files are still copied
        self.assertNotIn("broken.db", stored)
        proto = list(snap.glob("protokoll-*.txt"))[0]
        ptlines = proto.read_text(encoding="utf-8").rstrip("\n").splitlines()
        self.assertEqual(ptlines[-2].strip(), "FEHLER:")
        self.assertIn("broken.db", ptlines[-1])

    # -- links, long paths --------------------------------------------------
    def test_junction_not_followed(self):
        inner = self.src / "proj" / "inner"
        inner.mkdir(parents=True)
        (inner / "real.txt").write_text("real", encoding="utf-8")
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "outside.txt").write_text("not mine", encoding="utf-8")
        link = self.src / "proj" / "link"
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)],
                           capture_output=True)
        if r.returncode != 0:
            self.skipTest("mklink /J not available: " + (r.stdout or b"").decode("utf-8", "replace"))
        try:
            self.assertTrue(self.m.is_link(str(link)))
            path = self.write_cfg(config_paths=[str(self.src / "proj")])
            code, out, err = self.backup(path)
            self.assertEqual(code, 0, err)
            snap = self.snapshots()[0]
            allnames = {p.name for p in snap.rglob("*")}
            self.assertIn("real.txt", allnames)
            self.assertNotIn("outside.txt", allnames)
            self.assertNotIn("link", allnames)
            self.assertIn("skipped (links, never followed):", out)
            self.assertTrue(any(ln.rstrip().endswith("\\link") for ln in out.splitlines()))
        finally:
            if link.exists():
                os.rmdir(str(link))

    def test_long_path_over_260(self):
        deep = self.src / "deep"
        p = deep
        while len(str(p)) < 300:
            p = p / ("teil_" + "x" * 40)
        p.mkdir(parents=True)
        f = p / "lang.txt"
        f.write_text("langinhalt", encoding="utf-8")
        self.assertGreater(len(str(f)), 260)
        path = self.write_cfg(config_paths=[str(deep)])
        code, out, err = self.backup(path)
        self.assertEqual(code, 0, err)
        snap = self.snapshots()[0]
        copies = list(snap.rglob("lang.txt"))
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].read_text(encoding="utf-8"), "langinhalt")
        man = self.manifest_of(snap)
        rels = [fe["rel"] for part in man["parts"] for fe in part["files"]]
        self.assertTrue(any("/" in r for r in rels))
        self.assertFalse(any(r.startswith("\\\\?\\") for r in rels))
    # -- exit code 3 and containment --------------------------------------
    def test_taken_name_or_partial_exit_3(self):
        d = self.src / "c"
        d.mkdir()
        (d / "a.txt").write_text("a", encoding="utf-8")
        path = self.write_cfg(config_paths=[str(d)])
        fixed = "2026-01-02_03-04"
        with mock.patch.object(self.m, "snapshot_name", return_value=fixed):
            # final name already taken
            (self.target / fixed).mkdir()
            code, out, err = self.backup(path)
            self.assertEqual(code, 3)
            self.assertIn("taken", err)
            (self.target / fixed).rmdir()
            # a .partial folder is never touched, it blocks the run
            (self.target / (fixed + ".partial")).mkdir()
            code, out, err = self.backup(path)
            self.assertEqual(code, 3)
            self.assertIn("taken", err)
            self.assertTrue((self.target / (fixed + ".partial")).is_dir())
            (self.target / (fixed + ".partial")).rmdir()
        self.assertEqual(self.snapshots(), [])

    def test_too_little_space_exit_3_before_write(self):
        d = self.src / "c"
        d.mkdir()
        (d / "a.txt").write_text("a" * 1000, encoding="utf-8")
        path = self.write_cfg(config_paths=[str(d)])
        with mock.patch.object(self.m, "free_bytes_on", return_value=10):
            code, out, err = self.backup(path)
        self.assertEqual(code, 3)
        self.assertIn("too little free space", err)
        # nothing written at all: not even the snapshot folder
        self.assertEqual(list(self.target.iterdir()), [])

    def test_target_source_containment_exit_2(self):
        d = self.src / "c"
        d.mkdir()
        (d / "a.txt").write_text("a", encoding="utf-8")
        # target inside a source
        inside = self.src / "c" / "target"
        inside.mkdir()
        path = self.write_cfg(config_paths=[str(d)], target_dir=str(inside))
        code, out, err = self.backup(path)
        self.assertEqual(code, 2)
        self.assertIn("inside a source", err)
        # a source inside the target
        src_in_target = self.target / "projects"
        (src_in_target / "p").mkdir(parents=True)
        path = self.write_cfg(config_paths=[], projects_dir=str(src_in_target),
                              target_dir=str(self.target))
        code, out, err = self.backup(path)
        self.assertEqual(code, 2)
        self.assertIn("inside the target", err)
        # nothing written: the only thing in target is the test's own source folder
        self.assertEqual([p for p in self.target.iterdir() if p.name != "projects"], [])

    # -- snapshot content ----------------------------------------------------
    def test_manifest_hashes_match_stored_files(self):
        d = self.src / "m"
        d.mkdir()
        (d / "a.txt").write_text("AAAA", encoding="utf-8")
        (d / "sub").mkdir()
        (d / "sub" / "b.bin").write_bytes(bytes(range(256)) * 4)
        path = self.write_cfg(config_paths=[str(d)])
        code, out, err = self.backup(path)
        self.assertEqual(code, 0, err)
        snap = self.snapshots()[0]
        man = self.manifest_of(snap)
        self.assertEqual(man["format"], 1)
        self.assertTrue(man["created"])
        self.assertEqual(len(man["parts"]), 1)
        part = man["parts"][0]
        self.assertEqual(part["id"], "config")
        self.assertEqual(part["dir"], "parts/01")
        self.assertEqual(len(part["roots"]), 1)
        root = part["roots"][0]
        self.assertEqual(root["dir"], "parts/01/1")
        self.assertEqual(root["kind"], "dir")
        self.assertTrue(os.path.isabs(root["source"]))
        self.assertFalse(root["source"].startswith("\\\\?\\"))
        seen = set()
        for fe in part["files"]:
            rel = fe["rel"]
            self.assertNotIn("\\", rel)
            stored = snap / "parts" / "01" / "1"
            for piece in rel.split("/"):
                stored = stored / piece
            self.assertTrue(stored.is_file(), rel)
            data = stored.read_bytes()
            self.assertEqual(len(data), fe["bytes"])
            self.assertEqual(hashlib.sha256(data).hexdigest(), fe["sha256"])
            seen.add(rel)
        self.assertEqual(seen, {"a.txt", "sub/b.bin"})
        protos = list(snap.glob("protokoll-*.txt"))
        self.assertEqual(len(protos), 1)
        self.assertIn("nichts fehlgeschlagen.", protos[0].read_text(encoding="utf-8"))

    def test_default_selection_skips_models(self):
        d = self.src / "c"
        d.mkdir()
        (d / "a.txt").write_text("a", encoding="utf-8")
        proj = self.src / "projekte"
        (proj / "P1").mkdir(parents=True)
        (proj / "P1" / "b.txt").write_text("b", encoding="utf-8")
        bdir = self.src / "models"
        bdir.mkdir()
        (bdir / "m.basalt").write_text("{}", encoding="utf-8")
        path = self.write_cfg(config_paths=[str(d)], projects_dir=str(proj),
                              basalt_models_dir=str(bdir))
        code, out, err = self.backup(path)  # no --select: defaults only
        self.assertEqual(code, 0, err)
        snap = self.snapshots()[0]
        man = self.manifest_of(snap)
        self.assertEqual([p["id"] for p in man["parts"]], ["config", "projekt:P1"])
        rels = {fe["rel"] for p in man["parts"] for fe in p["files"]}
        self.assertEqual(rels, {"a.txt", "b.txt"})

    # -- review round: locked SQLite (item 1) -------------------------------
    def test_sqlite_locked_gives_up_exit_1(self):
        d = self.src / "lock"
        d.mkdir()
        dbp = d / "busy.db"
        w = sqlite3.connect(str(dbp))
        w.execute("CREATE TABLE t(x)")
        w.execute("INSERT INTO t VALUES (1)")
        w.commit()
        w.execute("BEGIN EXCLUSIVE")  # another program holds the database
        try:
            (d / "gut.txt").write_text("fein", encoding="utf-8")
            path = self.write_cfg(config_paths=[str(d)])
            with mock.patch.object(self.m, "SQLITE_BUSY_SEC", 1.0):
                code, out, err = self.backup(path)
            self.assertEqual(code, 1, err)
            self.assertIn("1 Fehler, siehe oben", out)
            lines = out.rstrip("\n").splitlines()
            self.assertEqual(lines[-2].strip(), "FEHLER:")
            self.assertIn("busy.db", lines[-1])  # error line is the very last
            self.assertIn("locked", out)
            snap = self.snapshots()[0]
            stored = {p.name for p in snap.rglob("*") if p.is_file()}
            self.assertIn("gut.txt", stored)  # the run went on with other files
            self.assertNotIn("busy.db", stored)
        finally:
            w.rollback()
            w.close()

    # -- review round: missing sources are errors / listed (item 2) ---------
    def test_missing_configured_source_of_chosen_part_exit_1(self):
        d = self.src / "c"
        d.mkdir()
        (d / "a.txt").write_text("a", encoding="utf-8")
        fehlt = str(self.src / "es-gibt-mich-nicht")
        path = self.write_cfg(config_paths=[str(d), fehlt])
        code, out, err = self.backup(path)
        self.assertEqual(code, 1, err)
        self.assertIn("configured source does not exist", out)
        self.assertIn("es-gibt-mich-nicht", out)
        lines = out.rstrip("\n").splitlines()
        self.assertEqual(lines[-2].strip(), "FEHLER:")
        self.assertIn("es-gibt-mich-nicht", lines[-1])
        snap = self.snapshots()[0]
        self.assertTrue((snap / "parts" / "01" / "1" / "a.txt").is_file())

    # -- review round: protocol and rename failures (item 3) ----------------
    def test_protocol_write_failure_counts_as_error(self):
        d = self.src / "c"
        d.mkdir()
        (d / "a.txt").write_text("a", encoding="utf-8")
        path = self.write_cfg(config_paths=[str(d)])
        real_open = open

        def fake_open(file, *a, **kw):
            try:
                p = os.fspath(file)
            except TypeError:
                p = ""
            if "protokoll-" in str(p):
                raise PermissionError("simuliert: Protokoll ist blockiert")
            return real_open(file, *a, **kw)

        with mock.patch("builtins.open", new=fake_open):
            code, out, err = self.backup(path)
        self.assertEqual(code, 1, err)
        self.assertIn("protocol file cannot be written", out)
        self.assertIn("FEHLER:", out)
        self.assertNotIn("nichts fehlgeschlagen.", out)
        lines = out.rstrip("\n").splitlines()
        self.assertEqual(lines[-2].strip(), "FEHLER:")
        self.assertIn("protocol file cannot be written", lines[-1])
        snap = self.snapshots()[0]  # the snapshot is still there ...
        self.assertEqual(len(list(snap.glob("protokoll-*.txt"))), 0)  # ... without protocol
        self.assertTrue((snap / "manifest.json").is_file())

    def test_rename_permission_error_retry_then_give_up(self):
        d = self.src / "c"
        d.mkdir()
        (d / "a.txt").write_text("a", encoding="utf-8")
        path = self.write_cfg(config_paths=[str(d)])
        real_replace = os.replace
        calls = []

        def fake_replace(src, dst, *a, **kw):
            if ".partial" in str(src):
                calls.append(str(src))
                raise PermissionError(13, "simuliert: Umbenennen blockiert")
            return real_replace(src, dst, *a, **kw)

        with mock.patch.object(self.m, "RENAME_RETRY_SEC", 0.3), \
                mock.patch("os.replace", new=fake_replace):
            code, out, err = self.backup(path)
        self.assertEqual(code, 1, err)
        self.assertGreaterEqual(len(calls), 2)  # it really retried
        self.assertIn("folder stays .partial", out)
        self.assertIn("FEHLER:", out)
        self.assertNotIn("nichts fehlgeschlagen.", out)
        partials = [p for p in self.target.iterdir() if p.name.endswith(".partial")]
        self.assertEqual(len(partials), 1)
        self.assertEqual([p for p in self.target.iterdir() if not p.name.endswith(".partial")], [])
        protos = list(partials[0].glob("protokoll-*.txt"))
        self.assertEqual(len(protos), 1)  # the protocol was written before the rename
        self.assertIn("folder stays .partial", protos[0].read_text(encoding="utf-8"))

    def test_unavailable_parts_listed_before_dauer(self):
        t = self.src / "t"
        t.mkdir()
        (t / "a.txt").write_text("a", encoding="utf-8")
        leer = self.src / "leer"
        leer.mkdir()  # basalt dir without any *.basalt file
        path = self.write_cfg(config_paths=[str(self.src / "fehlt")],
                              tools_paths=[str(t)], basalt_models_dir=str(leer))
        code, out, err = self.backup(path)
        self.assertEqual(code, 0, err)
        self.assertIn("not available, not backed up:", out)
        self.assertLess(out.index("not available, not backed up:"),
                        out.index("Dauer:"))
        section = out.split("not available, not backed up:", 1)[1].split("Dauer:", 1)[0]
        self.assertIn("config", section)
        self.assertIn("basalt", section)
        # the names also reach stderr
        self.assertIn("config", err)
        self.assertIn("basalt", err)
        snap = self.snapshots()[0]
        self.assertTrue((snap / "parts" / "01" / "1" / "a.txt").is_file())


    # -- review round: overlap with drive roots and configured dirs (item 4)
    def test_overlap_drive_root_exit_2(self):
        d = self.src / "c"
        d.mkdir()
        (d / "a.txt").write_text("a", encoding="utf-8")
        root = os.path.splitdrive(os.path.abspath(self.tmp))[0] + "\\"
        path = self.write_cfg(config_paths=[str(d)], target_dir=root)
        # The fake free-space value makes the OLD code continue to the space
        # check (exit 3); the fixed code must refuse the overlap (exit 2)
        # before anything is written.
        with mock.patch.object(self.m, "free_bytes_on", return_value=10):
            code, out, err = self.backup(path)
        self.assertEqual(code, 2, err)
        self.assertIn("inside the target", err)

    def test_overlap_configured_dir_exit_2(self):
        models = self.src / "models"
        models.mkdir()
        (models / "m.basalt").write_text("{}", encoding="utf-8")
        outdir = models / "out"
        outdir.mkdir()  # the target lies inside the configured basalt dir
        d = self.src / "c"
        d.mkdir()
        (d / "a.txt").write_text("a", encoding="utf-8")
        path = self.write_cfg(config_paths=[str(d)], basalt_models_dir=str(models),
                              target_dir=str(outdir))
        code, out, err = self.backup(path)
        self.assertEqual(code, 2, err)
        self.assertIn("inside a source", err)
        self.assertEqual([p for p in outdir.iterdir()], [])  # nothing written

    # -- review round: relative paths in any setting (item 5) --------------
    def test_relative_path_settings_exit_2(self):
        cases = [
            {"owui_data_dir": "rel-owui"},
            {"projects_dir": "rel-proj"},
            {"basalt_models_dir": "rel-bas"},
            {"strata_models_dir": "rel-str"},
            {"config_paths": ["rel-cfg"]},
            {"tools_paths": ["rel-tools"]},
            {"projects_dir": "%A05_UNBEKANNT%\\ordner"},  # unresolved %VAR%
        ]
        for over in cases:
            path = self.write_cfg(**over)
            code, out, err = self.backup(path)
            key = next(iter(over))
            self.assertEqual(code, 2, f"{over}: {err}")
            self.assertIn(key, err, f"{over}: {err}")
        self.assertEqual(self.snapshots(), [])

    def test_relative_target_dir_names_key(self):
        path = self.write_cfg(target_dir="rel-target")
        code, out, err = self.backup(path)
        self.assertEqual(code, 2)
        self.assertIn("target_dir", err)


    # -- review round: sidecars only for real SQLite (item 6) ---------------
    def test_sidecars_skipped_only_for_real_sqlite(self):
        d = self.src / "side"
        d.mkdir()
        dbp = d / "echt.db"
        w = sqlite3.connect(str(dbp))
        w.execute("CREATE TABLE t(x)")
        w.execute("INSERT INTO t VALUES (7)")
        w.commit()
        w.close()
        (d / "echt.db-wal").write_bytes(b"waldummy")
        (d / "falsch.db").write_text("keine Datenbank", encoding="utf-8")
        (d / "falsch.db-wal").write_text("auch keine", encoding="utf-8")
        (d / "verwaist.db-shm").write_bytes(b"shm")  # no base file at all
        path = self.write_cfg(config_paths=[str(d)])
        code, out, err = self.backup(path)
        self.assertEqual(code, 0, err)
        snap = self.snapshots()[0]
        stored = {p.name for p in snap.rglob("*") if p.is_file()}
        self.assertIn("echt.db", stored)
        self.assertNotIn("echt.db-wal", stored)  # sidecar of a real database
        self.assertIn("falsch.db", stored)
        self.assertIn("falsch.db-wal", stored)  # base is NOT sqlite -> copied
        self.assertIn("verwaist.db-shm", stored)  # no base -> copied
        self.assertNotIn("echt.db-wal", out)  # and not listed as omitted/skipped

    # -- review round: empty folders kept (item 7) --------------------------
    def test_empty_dirs_kept_and_in_manifest(self):
        d = self.src / "repo"
        (d / "leer").mkdir(parents=True)
        (d / "sub" / "tief").mkdir(parents=True)
        (d / "nur_ausgeschlossen").mkdir()
        (d / "nur_ausgeschlossen" / "node_modules").mkdir()
        (d / "nur_ausgeschlossen" / "node_modules" / "x.js").write_text("x", encoding="utf-8")
        (d / "a.txt").write_text("a", encoding="utf-8")
        path = self.write_cfg(config_paths=[str(d)])
        code, out, err = self.backup(path)
        self.assertEqual(code, 0, err)
        snap = self.snapshots()[0]
        base = snap / "parts" / "01" / "1"
        self.assertTrue((base / "leer").is_dir())
        self.assertTrue((base / "sub").is_dir())
        self.assertTrue((base / "sub" / "tief").is_dir())
        self.assertTrue((base / "nur_ausgeschlossen").is_dir())
        self.assertFalse((base / "nur_ausgeschlossen" / "node_modules").exists())
        self.assertTrue((base / "a.txt").is_file())
        man = self.manifest_of(snap)
        dirs = {de["rel"] for de in man["parts"][0]["dirs"]}
        self.assertEqual(dirs, {"leer", "sub", "sub/tief", "nur_ausgeschlossen"})


    # -- review round: broken destination removed (item 8) ------------------
    def test_failed_copy_removes_partial_destination(self):
        d = self.src / "c"
        d.mkdir()
        (d / "a.txt").write_text("AAAA", encoding="utf-8")
        (d / "b.txt").write_text("BBBB", encoding="utf-8")
        path = self.write_cfg(config_paths=[str(d)])
        real_copy = self.m.copy_file

        def fake_copy(src, dst, on_bytes=None):
            if os.path.basename(str(dst)) == "b.txt":
                with real_open_wb(dst) as fh:
                    fh.write(b"halb")  # leaves a broken file behind
                return None, 4, "simulierter Kopierfehler"
            return real_copy(src, dst, on_bytes=on_bytes)

        def real_open_wb(dst):
            return open(os.fspath(dst), "wb")

        with mock.patch.object(self.m, "copy_file", new=fake_copy):
            code, out, err = self.backup(path)
        self.assertEqual(code, 1, err)
        self.assertIn("simulierter Kopierfehler", out)
        snap = self.snapshots()[0]
        stored = {p.name for p in snap.rglob("*") if p.is_file()}
        self.assertIn("a.txt", stored)
        self.assertNotIn("b.txt", stored)  # the broken file is gone

    # -- review round: [] excludes nothing (item 9) -------------------------
    def test_exclude_dirs_empty_list_excludes_nothing(self):
        d = self.src / "ex"
        (d / "node_modules").mkdir(parents=True)
        (d / "node_modules" / "pkg.js").write_text("x", encoding="utf-8")
        (d / "note.txt").write_text("y", encoding="utf-8")
        path = self.write_cfg(config_paths=[str(d)], exclude_dirs=[])
        code, out, err = self.backup(path)
        self.assertEqual(code, 0, err)
        snap = self.snapshots()[0]
        stored = {p.name for p in snap.rglob("*") if p.is_file()}
        self.assertIn("pkg.js", stored)  # no default exclusion for []
        self.assertIn("note.txt", stored)

    # -- review round: nothing selected is an error (item 10) ---------------
    def test_nothing_selected_exit_2(self):
        path = self.write_cfg()  # every path setting empty: no part at all
        code, out, err = self.backup(path)
        self.assertEqual(code, 2)
        self.assertIn("nothing to back up", err)
        self.assertEqual(self.snapshots(), [])


    # -- review round: junctions in projects_dir (item 11) ------------------
    def test_junction_in_projects_dir_not_offered(self):
        proj = self.src / "projekte"
        (proj / "echt").mkdir(parents=True)
        (proj / "echt" / "a.txt").write_text("a", encoding="utf-8")
        outside = self.tmp / "draussen"
        outside.mkdir()
        link = proj / "link"
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)],
                           capture_output=True)
        if r.returncode != 0:
            self.skipTest("mklink /J not available: " + (r.stdout or b"").decode("utf-8", "replace"))
        try:
            path = self.write_cfg(projects_dir=str(proj))
            data, out, err = self.list_parts(path)
            ids = [it["id"] for it in data["items"]]
            self.assertIn("projekt:echt", ids)
            self.assertNotIn("projekt:link", ids)  # a junction is no project
            self.assertIn("link skipped", err)
            self.assertIn("link", err)  # and it is named
        finally:
            if link.exists():
                os.rmdir(str(link))

    # -- review round: unencodable file names (item 12) ---------------------
    def test_surrogate_names_do_not_crash(self):
        d = self.src / "uni"
        d.mkdir()
        bad_bin = "kaputt\ud800.bin"   # copied: reaches manifest.json
        bad_txt = "aus\ud800.txt"      # excluded: reaches the protocol
        try:
            (d / bad_bin).write_bytes(b"x")
            (d / bad_txt).write_text("y", encoding="utf-8")
        except OSError as exc:
            self.skipTest("surrogate names not possible here: %s" % exc)
        path = self.write_cfg(config_paths=[str(d)], exclude_files=["*.txt"])
        code, out, err = self.backup(path)
        self.assertEqual(code, 0, err)
        self.assertIn("nichts fehlgeschlagen.", out)
        snap = self.snapshots()[0]
        man = self.manifest_of(snap)  # ensure_ascii: the name stays escaped
        rels = [fe["rel"] for fe in man["parts"][0]["files"]]
        self.assertTrue(any("\ud800" in r for r in rels), rels)
        proto = list(snap.glob("protokoll-*.txt"))[0]
        ptext = proto.read_text(encoding="utf-8", errors="replace")
        self.assertIn("left out (secret or excluded files):", ptext)
        self.assertIn("aus", ptext)  # errors="replace" wrote the name safely

    # -- review round: long-path SQLite with odd characters (item 13) -------
    def test_sqlite_long_path_odd_name(self):
        p = self.src
        while len(str(p)) < 300:
            p = p / ("teil_" + "y" * 40)
        p.mkdir(parents=True)
        odd = p / "Prüfung Süd"
        odd.mkdir()
        dbp = odd / "zäh #1.db"
        w = sqlite3.connect(str(dbp))
        w.execute("CREATE TABLE t(x)")
        w.execute("INSERT INTO t VALUES (42)")
        w.commit()
        w.close()
        path = self.write_cfg(config_paths=[str(p)])
        code, out, err = self.backup(path)
        self.assertEqual(code, 0, err)
        snap = self.snapshots()[0]
        copies = list(snap.rglob("zäh #1.db"))
        self.assertEqual(len(copies), 1)
        ro = sqlite3.connect(str(copies[0]))
        try:
            rows = [r[0] for r in ro.execute("SELECT x FROM t")]
        finally:
            ro.close()
        self.assertEqual(rows, [42])


class RestoreTemplateTest(unittest.TestCase):
    """Part 2: restore. Real files, real entry points (locaidash_restore.main),
    everything in temporary folders. No real user data, no program is started
    or stopped by these tests."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="a05-restore-test-"))
        self.src = self.tmp / "sources"
        self.target = self.tmp / "target"
        self.src.mkdir()
        self.target.mkdir()
        self.m = load_backup()
        self.r = load_restore()
        # A small source tree: umlauts, an empty folder, a long path, a
        # database and one single file (a "file" root).
        cfg = self.src / "cfg"
        (cfg / "leer").mkdir(parents=True)
        (cfg / "notiz.txt").write_text("Hallo Süd — äöü", encoding="utf-8")
        deep = cfg
        for i in range(12):
            deep = deep / ("tief" + "e" * 20 + str(i))
        deep.mkdir(parents=True)
        self.long_file = deep / "lang.txt"
        self.long_file.write_text("langer Pfad Süd", encoding="utf-8")
        self.assertTrue(len(str(self.long_file)) > 260)
        dbdir = self.src / "db"
        dbdir.mkdir()
        con = sqlite3.connect(str(dbdir / "data.db"))
        con.execute("create table t (k text, v int)")
        con.execute("insert into t values ('alt', 1)")
        con.commit()
        con.close()
        single = self.src / "einzeln.txt"
        single.write_text("einzeln Süd", encoding="utf-8")
        self.db = dbdir / "data.db"
        self.cfg_path = self.write_cfg(config_paths=[str(cfg), str(single),
                                                     str(dbdir)])

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- helpers ---------------------------------------------------------
    def write_cfg(self, **over):
        cfg = {"target_dir": str(self.target), "python_exe": "",
               "config_paths": [], "tools_paths": [], "owui_data_dir": "",
               "projects_dir": "", "basalt_models_dir": "", "strata_models_dir": "",
               "exclude_dirs": list(DEFAULT_EXCLUDE), "exclude_files": []}
        cfg.update(over)
        path = self.tmp / "backup.config.json"
        path.write_text(json.dumps(cfg), encoding="utf-8")
        return str(path)

    def run_backup(self, select="config"):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = self.m.main(["backup", "--config", self.cfg_path,
                                "--select", select])
        return code, out.getvalue(), err.getvalue()

    def run_restore(self, extra, stdin_text=""):
        """The real main() with a piped stdin (not a console: no final pause)."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(stdin_text)), \
                redirect_stdout(out), redirect_stderr(err):
            code = self.r.main(["restore", "--config", self.cfg_path, *extra])
        return code, out.getvalue(), err.getvalue()

    def snapshot_dir(self):
        snaps = [p for p in self.target.iterdir()
                 if p.is_dir() and (p / "manifest.json").is_file()]
        self.assertEqual(len(snaps), 1)
        return snaps[0]

    def tree_listing(self, root):
        """{path: (sha256, mtime_ns, size)} of every file below root."""
        out = {}
        for p in sorted(root.rglob("*")):
            if p.is_file():
                data = p.read_bytes()
                out[str(p)] = (hashlib.sha256(data).hexdigest(),
                               p.stat().st_mtime_ns, len(data))
        return out

    def backup_and_change(self):
        """Back up, then change, delete and add at the target paths."""
        code, out, err = self.run_backup()
        self.assertEqual(code, 0, err + out)
        snap = self.snapshot_dir()
        (self.src / "cfg" / "notiz.txt").write_text("neu, geändert", encoding="utf-8")
        if (self.src / "cfg" / "leer").exists():
            (self.src / "cfg" / "leer").rmdir()
        (self.src / "cfg" / "neu.txt").write_text("neu Added", encoding="utf-8")
        (self.src / "einzeln.txt").write_text("geänderte Einzeldatei", encoding="utf-8")
        con = sqlite3.connect(str(self.db))
        con.execute("insert into t values ('neu', 2)")
        con.commit()
        con.close()
        # Side files of the old database, raw (not checked by the restore).
        Path(str(self.db) + "-wal").write_bytes(b"ALTERES WAL")
        Path(str(self.db) + "-shm").write_bytes(b"ALTERES SHM")
        return snap

    # -- round trip ------------------------------------------------------
    def test_round_trip_restores_every_byte(self):
        snap = self.backup_and_change()
        before_src = self.tree_listing(self.src)
        before_snap = self.tree_listing(snap)
        before_target = self.tree_listing(self.target)

        # Trial run first: writes nothing at all.
        code, out, err = self.run_restore(["--select", "config"])
        self.assertEqual(code, 0, err + out)
        self.assertIn("Trial run", out)
        self.assertIn("nothing was written", out)
        self.assertEqual(self.tree_listing(self.src), before_src)
        self.assertEqual(self.tree_listing(snap), before_snap)
        self.assertEqual(self.tree_listing(self.target), before_target)
        self.assertFalse((self.target / "pre-restore").exists())

        # The real run.
        code, out, err = self.run_restore(["--select", "config", "--echt"],
                                          "RESTORE\n")
        self.assertEqual(code, 0, err + out)
        # Umlauts and the changed file.
        self.assertEqual((self.src / "cfg" / "notiz.txt").read_text(encoding="utf-8"),
                         "Hallo Süd — äöü")
        # The deleted file and the empty folder are back.
        self.assertTrue((self.src / "cfg" / "leer").is_dir())
        # The added file stays (nothing is ever deleted).
        self.assertEqual((self.src / "cfg" / "neu.txt").read_text(encoding="utf-8"),
                         "neu Added")
        # The long path.
        self.assertTrue(self.long_file.is_file())
        self.assertEqual(self.long_file.read_text(encoding="utf-8"),
                         "langer Pfad Süd")
        # The single file (a "file" root) restores to exactly its source path.
        self.assertEqual((self.src / "einzeln.txt").read_text(encoding="utf-8"),
                         "einzeln Süd")
        # The database shows the rows from the backup time; the side files of
        # the newer state were moved into the pre-restore folder.
        con = sqlite3.connect(str(self.db))
        rows = con.execute("select k, v from t order by k").fetchall()
        con.close()
        self.assertEqual(rows, [("alt", 1)])
        self.assertFalse(Path(str(self.db) + "-wal").exists())
        self.assertFalse(Path(str(self.db) + "-shm").exists())
        runs = list((self.target / "pre-restore").iterdir())
        self.assertEqual(len(runs), 1)
        pre_files = [p for p in runs[0].rglob("*") if p.is_file()]
        by_name = {p.name: p for p in pre_files}
        # The pre-restore copy of the database shows the NEWEST rows. The
        # copy is checked somewhere else: the junk -wal lies next to it and
        # SQLite would clean that invalid file away on close.
        check = self.tmp / "pre-copy-check.db"
        shutil.copyfile(str(by_name["data.db"]), str(check))
        con = sqlite3.connect(str(check))
        rows2 = con.execute("select k, v from t order by k").fetchall()
        con.close()
        check.unlink()
        self.assertEqual(rows2, [("alt", 1), ("neu", 2)])
        self.assertEqual(by_name["data.db-wal"].read_bytes(), b"ALTERES WAL")
        self.assertEqual(by_name["data.db-shm"].read_bytes(), b"ALTERES SHM")
        self.assertIn("copy-list.txt", by_name)
        # No temporary files left next to any target.
        self.assertEqual(list(self.src.rglob("*.restore-tmp")), [])

    def test_second_run_is_identical_and_writes_nothing(self):
        self.backup_and_change()
        code, out, err = self.run_restore(["--select", "config", "--echt"],
                                          "RESTORE\n")
        self.assertEqual(code, 0, err + out)
        runs = list((self.target / "pre-restore").iterdir())
        self.assertEqual(len(runs), 1)
        listing = self.tree_listing(self.src)
        code, out, err = self.run_restore(["--select", "config", "--echt"],
                                          "RESTORE\n")
        self.assertEqual(code, 0, err + out)
        self.assertIn("0 written", out)
        self.assertIn("identical", out)
        # Identical files are not rewritten (mtimes stay) and nothing new is
        # pre-copied.
        self.assertEqual(self.tree_listing(self.src), listing)
        self.assertEqual(len(list((self.target / "pre-restore").iterdir())), 1)

    # -- confirmation and selection --------------------------------------
    def test_wrong_confirmation_writes_nothing(self):
        self.backup_and_change()
        before = self.tree_listing(self.src)
        code, out, err = self.run_restore(["--select", "config", "--echt"],
                                          "restore\n")
        self.assertEqual(code, 3, out + err)
        self.assertIn("RESTORE was not typed", err)
        self.assertEqual(self.tree_listing(self.src), before)
        self.assertFalse((self.target / "pre-restore").exists())

    def test_empty_choice_ends_without_doing_anything(self):
        self.backup_and_change()
        before = self.tree_listing(self.src)
        code, out, err = self.run_restore([], "\n")
        self.assertEqual(code, 0, err + out)
        self.assertIn("Nothing was chosen", out)
        self.assertEqual(self.tree_listing(self.src), before)
        self.assertFalse((self.target / "pre-restore").exists())

    def test_select_unknown_id_exit_2(self):
        self.backup_and_change()
        before = self.tree_listing(self.src)
        code, out, err = self.run_restore(["--select", "gibtsnicht", "--echt"],
                                          "RESTORE\n")
        self.assertEqual(code, 2, out + err)
        self.assertIn("unknown part id", err)
        self.assertEqual(self.tree_listing(self.src), before)

    # -- hostile manifests: every one is exit 2 and writes nothing --------
    def hostile_run(self, mutate):
        # Every case starts with a clean backup target (the hostile manifests
        # write nothing, so only snapshots could pile up).
        for p in list(self.target.iterdir()):
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink()
        snap = self.backup_and_change()
        man = json.loads((snap / "manifest.json").read_text(encoding="utf-8"))
        mutate(man, snap)
        (snap / "manifest.json").write_text(json.dumps(man, ensure_ascii=False),
                                            encoding="utf-8")
        before = self.tree_listing(self.src)
        code, out, err = self.run_restore(["--select", "config", "--echt"],
                                          "RESTORE\n")
        self.assertEqual(code, 2, out + err)
        self.assertEqual(self.tree_listing(self.src), before)
        self.assertFalse((self.target / "pre-restore").exists())
        return out + err

    def test_hostile_manifests_all_refused(self):
        def first_file(man):
            return man["parts"][0]["files"][0]

        cases = []
        cases.append(lambda man, snap: first_file(man).__setitem__("rel", "../ausserhalb.txt"))
        cases.append(lambda man, snap: first_file(man).__setitem__("rel", "/ausserhalb.txt"))
        cases.append(lambda man, snap: first_file(man).__setitem__("rel", "C:\\evil.txt"))
        cases.append(lambda man, snap: first_file(man).__setitem__("rel", "notiz.txt:$DATA"))
        cases.append(lambda man, snap: first_file(man).__setitem__("rel", "CON"))
        cases.append(lambda man, snap: first_file(man).__setitem__("rel", "notiz.txt."))
        cases.append(lambda man, snap: first_file(man).__setitem__("rel", "notiz.txt "))
        cases.append(lambda man, snap: man["parts"][0]["roots"][0].__setitem__(
            "source", "\\\\server\\share\\cfg"))
        cases.append(lambda man, snap: first_file(man).__setitem__("root", "1"))
        cases.append(lambda man, snap: man.__setitem__("format", 2))
        cases.append(lambda man, snap: man["parts"][0].__setitem__("dir", "../ausserhalb"))

        def dup_case(man, snap):
            fe = first_file(man)
            other = dict(fe)
            other["rel"] = fe["rel"].upper()
            other["sha256"] = "0" * 64
            man["parts"][0]["files"].append(other)
            # The same target with different content: the duplicate-target
            # check fires (the stored-file check is case-insensitive on
            # Windows, so the missing-file check does not).

        cases.append(dup_case)
        for i, mutate in enumerate(cases, start=1):
            with self.subTest(case=i):
                self.hostile_run(mutate)

    def test_manifest_without_file_list_type_exit_2(self):
        snap = self.backup_and_change()
        man = json.loads((snap / "manifest.json").read_text(encoding="utf-8"))
        man["parts"][0]["files"] = "kein Liste"
        (snap / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
        before = self.tree_listing(self.src)
        code, out, err = self.run_restore(["--select", "config", "--echt"],
                                          "RESTORE\n")
        self.assertEqual(code, 2, out + err)
        self.assertEqual(self.tree_listing(self.src), before)

    def test_snapshot_without_manifest_is_ignored(self):
        self.backup_and_change()
        # A second, newer folder with the snapshot name pattern but no
        # manifest.json: ignored with a clear message, the real snapshot is
        # used.
        bad = self.target / "2099-01-01_00-00"
        bad.mkdir()
        before = self.tree_listing(self.src)
        code, out, err = self.run_restore(["--select", "config"])
        self.assertEqual(code, 0, err + out)
        self.assertIn("snapshot ignored, no manifest.json", out)
        self.assertEqual(self.tree_listing(self.src), before)

    def test_stored_file_changed_exit_3(self):
        snap = self.backup_and_change()
        stored = next(p for p in snap.rglob("*")
                      if p.is_file() and p.name == "notiz.txt")
        stored.write_bytes(stored.read_bytes() + b"x")
        before = self.tree_listing(self.src)
        code, out, err = self.run_restore(["--select", "config", "--echt"],
                                          "RESTORE\n")
        self.assertEqual(code, 3, out + err)
        self.assertIn("does not match the manifest", err)
        self.assertEqual(self.tree_listing(self.src), before)
        self.assertFalse((self.target / "pre-restore").exists())

    def test_junction_on_the_way_is_refused(self):
        self.backup_and_change()
        # Replace the target folder with a junction to another folder.
        shutil.rmtree(self.src / "cfg")
        real = self.src / "real"
        real.mkdir()
        (real / "sentinel.txt").write_text("unberührt", encoding="utf-8")
        subprocess.run(["cmd", "/c", "mklink", "/J", str(self.src / "cfg"),
                        str(real)], check=True, capture_output=True)
        try:
            before = self.tree_listing(real)
            code, out, err = self.run_restore(["--select", "config", "--echt"],
                                              "RESTORE\n")
            self.assertEqual(code, 2, out + err)
            self.assertIn("link lies on the way", err)
            self.assertEqual(self.tree_listing(real), before)
        finally:
            os.rmdir(self.src / "cfg")  # removes the junction, not the target
            shutil.rmtree(real, ignore_errors=True)

    # -- failures before and during the write phase -----------------------
    def test_pre_copy_failure_leaves_target_untouched(self):
        self.backup_and_change()
        before = self.tree_listing(self.src)
        with mock.patch.object(self.r.B, "copy_file",
                               return_value=(None, 0, "simulated error")):
            code, out, err = self.run_restore(["--select", "config", "--echt"],
                                              "RESTORE\n")
        self.assertEqual(code, 1, out + err)
        self.assertIn("pre-restore copy failed", out)
        # The target files keep their new content; no temporary files remain.
        self.assertEqual(self.tree_listing(self.src), before)
        self.assertEqual(list(self.src.rglob("*.restore-tmp")), [])

    def test_target_drive_not_writable_exit_3(self):
        self.backup_and_change()
        # The pre-restore folder cannot be created (a file is in its way):
        # the run stops before the first write.
        (self.target / "pre-restore").write_text("blockiert", encoding="utf-8")
        before = self.tree_listing(self.src)
        code, out, err = self.run_restore(["--select", "config", "--echt"],
                                          "RESTORE\n")
        self.assertEqual(code, 3, out + err)
        self.assertIn("pre-restore folder cannot be created", err)
        self.assertEqual(self.tree_listing(self.src), before)

    def test_file_in_use_waits_and_q_stops(self):
        self.backup_and_change()
        before = self.tree_listing(self.src)
        # An exclusive handle on the changed file (no sharing, never truncated).
        p = str(self.src / "cfg" / "notiz.txt")
        h = self.r._CreateFileW(p, 0x80000000, 0, None, 3, 0x80, None)
        self.assertTrue(h)
        try:
            code, out, err = self.run_restore(["--select", "config", "--echt"],
                                              "RESTORE\n\nq\n")
        finally:
            self.r._CloseHandle(h)
        self.assertEqual(code, 3, out + err)
        self.assertIn("in use by another program", out)
        self.assertEqual(self.tree_listing(self.src), before)
        self.assertFalse((self.target / "pre-restore").exists())

    def test_test_target_maps_and_touches_nothing_outside(self):
        self.backup_and_change()
        tt = self.tmp / "testtarget"
        tt.mkdir()
        before = self.tree_listing(self.src)
        code, out, err = self.run_restore(
            ["--select", "config", "--echt", "--test-target", str(tt)],
            "RESTORE\n")
        self.assertEqual(code, 0, err + out)
        # Everything landed under <tt>\C\<path below the drive> ...
        drive = os.path.splitdrive(str(self.tmp))[0].rstrip(":\\")
        parts = str(self.tmp).split("\\")
        mapped = tt / drive / Path(*parts[1:])
        nota = mapped / "sources" / "cfg" / "notiz.txt"
        self.assertTrue(nota.is_file(), str(list(mapped.rglob("*"))[:5]))
        self.assertEqual(nota.read_text(encoding="utf-8"), "Hallo Süd — äöü")
        # ... and the real source paths were not touched.
        self.assertEqual(self.tree_listing(self.src), before)
        # All new files: nothing was pre-copied.
        self.assertFalse((self.target / "pre-restore").exists())

    # -- name surrogates (junctions, symlinks) -----------------------------
    def test_is_link_recognises_only_name_surrogates(self):
        def fake_st(tag=None, mode=0o100644, attrs=0):
            st = types.SimpleNamespace(st_mode=mode, st_file_attributes=attrs)
            if tag is not None:
                st.st_reparse_tag = tag
            return st

        # Junctions and symlinks are name surrogates ...
        for tag in (0xA0000003, 0xA000000C):
            with mock.patch.object(os, "lstat", return_value=fake_st(tag=tag)):
                self.assertTrue(self.m.is_link("irgendwas"), hex(tag))
        # ... other reparse points (a cloud placeholder) are not links.
        with mock.patch.object(os, "lstat",
                               return_value=fake_st(tag=0x80000017, attrs=0x400)):
            self.assertFalse(self.m.is_link("irgendwas"))
        with mock.patch.object(os, "lstat", return_value=fake_st(tag=0)):
            self.assertFalse(self.m.is_link("irgendwas"))
        # Python without st_reparse_tag: the attribute check is the fallback.
        with mock.patch.object(os, "lstat",
                               return_value=fake_st(mode=stat.S_IFLNK)):
            self.assertTrue(self.m.is_link("irgendwas"))
        with mock.patch.object(os, "lstat", return_value=fake_st(attrs=0x400)):
            self.assertTrue(self.m.is_link("irgendwas"))
        with mock.patch.object(os, "lstat", return_value=fake_st()):
            self.assertFalse(self.m.is_link("irgendwas"))

    def test_broken_junction_on_the_way_is_refused(self):
        self.backup_and_change()
        # A junction whose target does not exist: os.path.exists says False,
        # but the link still lies on the way. It must be refused (exit 2) and
        # nothing may be created through it.
        shutil.rmtree(self.src / "cfg")
        gone = self.tmp / "geht-nicht"
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(self.src / "cfg"),
                            str(gone)], capture_output=True)
        if r.returncode != 0:
            self.skipTest("mklink /J not available: "
                          + (r.stdout or b"").decode("utf-8", "replace"))
        try:
            self.assertTrue(self.m.is_link(str(self.src / "cfg")))
            code, out, err = self.run_restore(["--select", "config", "--echt"],
                                              "RESTORE\n")
            self.assertEqual(code, 2, out + err)
            self.assertIn("link lies on the way", err)
            # Nothing was created through the link and nothing was pre-copied.
            self.assertFalse(gone.exists())
            self.assertFalse((self.target / "pre-restore").exists())
        finally:
            os.rmdir(self.src / "cfg")  # removes the junction, not the target

    # -- databases and side files -------------------------------------------
    def test_wal_database_restore_handles_the_wal_file(self):
        # A real WAL-mode database whose newest rows exist only in the -wal:
        # a subprocess writes them and exits without closing (like a crash),
        # so the -wal stays and no program holds the files open.
        dbdir = self.tmp / "waldb"
        dbdir.mkdir()
        db = dbdir / "wal.db"
        con = sqlite3.connect(str(db))
        con.execute("pragma journal_mode=wal")
        con.execute("create table t (k text)")
        con.execute("insert into t values ('alt')")
        con.commit()
        con.execute("pragma wal_checkpoint(TRUNCATE)")
        con.close()
        self.write_cfg(config_paths=[str(dbdir)])
        code, out, err = self.run_backup()
        self.assertEqual(code, 0, err + out)

        script = ("import os, sqlite3\n"
                  f"c = sqlite3.connect({str(db)!r})\n"
                  "c.execute(\"insert into t values ('neu')\")\n"
                  "c.commit()\n"
                  "os._exit(0)\n")
        proc = subprocess.run([sys.executable, "-X", "utf8", "-c", script],
                              capture_output=True, timeout=60)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr.decode("utf-8", "replace"))
        wal = Path(str(db) + "-wal")
        self.assertTrue(wal.is_file())

        code, out, err = self.run_restore(["--select", "config", "--echt"],
                                          "RESTORE\n")
        self.assertEqual(code, 0, out + err)
        # The side files are gone; the restored database shows only the old row.
        self.assertFalse(wal.exists())
        self.assertFalse(Path(str(db) + "-shm").exists())
        con = sqlite3.connect(str(db))
        rows = con.execute("select k from t order by k").fetchall()
        con.close()
        self.assertEqual(rows, [("alt",)])
        # The pre-restore group, opened from a copy, shows the newest rows.
        runs = list((self.target / "pre-restore").rglob("wal.db"))
        self.assertEqual(len(runs), 1)
        check = self.tmp / "check"
        check.mkdir()
        for p in runs[0].parent.iterdir():
            shutil.copyfile(str(p), str(check / p.name))
        con = sqlite3.connect(str(check / "wal.db"))
        rows2 = con.execute("select k from t order by k").fetchall()
        con.close()
        self.assertEqual(rows2, [("alt",), ("neu",)])

    def test_new_database_with_orphan_sidecar_is_a_group(self):
        # The database is new at the target (it was deleted), but an orphan
        # -wal file lies next to it: it belongs to the group and must be moved
        # aside, so the restored database opens cleanly.
        self.backup_and_change()
        self.db.unlink()
        Path(str(self.db) + "-wal").write_bytes(b"VERWAIST WAL")
        Path(str(self.db) + "-shm").write_bytes(b"VERWAIST SHM")
        code, out, err = self.run_restore(["--select", "config", "--echt"],
                                          "RESTORE\n")
        self.assertEqual(code, 0, out + err)
        # The side files were moved aside; the restored database is clean.
        self.assertFalse(Path(str(self.db) + "-wal").exists())
        self.assertFalse(Path(str(self.db) + "-shm").exists())
        con = sqlite3.connect(str(self.db))
        rows = con.execute("select k, v from t order by k").fetchall()
        con.close()
        self.assertEqual(rows, [("alt", 1)])
        # The orphan files are preserved in the pre-restore folder.
        runs = list((self.target / "pre-restore").rglob("data.db-wal"))
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0].read_bytes(), b"VERWAIST WAL")

    def test_classify_nonempty_wal_makes_changed(self):
        dbdir = self.tmp / "cls"
        dbdir.mkdir()
        db = dbdir / "d.db"
        con = sqlite3.connect(str(db))
        con.execute("create table t (k text)")
        con.execute("insert into t values ('x')")
        con.commit()
        con.close()
        sha, size, err = self.m.sha256_of(str(db))
        self.assertIsNone(err)
        entry = {"target": str(db), "stored": str(db),
                 "bytes": size, "sha256": sha}

        def status():
            return self.r.classify([dict(entry)])[0]["status"]

        # Identical without side files ...
        self.assertEqual(status(), "identical")
        # ... empty side files do not matter, a -shm alone does not either ...
        Path(str(db) + "-wal").write_bytes(b"")
        Path(str(db) + "-shm").write_bytes(b"")
        self.assertEqual(status(), "identical")
        Path(str(db) + "-wal").unlink()
        Path(str(db) + "-shm").unlink()
        # ... a non-empty -wal does ...
        Path(str(db) + "-wal").write_bytes(b"WAL")
        self.assertEqual(status(), "changed")
        Path(str(db) + "-wal").unlink()
        # ... and so does a non-empty -journal.
        Path(str(db) + "-journal").write_bytes(b"J")
        self.assertEqual(status(), "changed")

    def test_failed_replace_leaves_side_files_unchanged(self):
        self.backup_and_change()
        # The side file bytes must survive a failed replace unchanged.
        wal = Path(str(self.db) + "-wal")
        shm = Path(str(self.db) + "-shm")
        wal_before = wal.read_bytes()
        shm_before = shm.read_bytes()
        db_before = self.db.read_bytes()
        # The restore replaces through the extended-length (fs) form.
        target_db = os.path.normcase(self.r.fs(str(self.db)))
        real_replace = os.replace

        def fake_replace(src, dst):
            if os.path.normcase(str(dst)) == target_db:
                raise OSError(errno.EXDEV, "simulated cross-device link")
            return real_replace(src, dst)

        with mock.patch.object(self.r.os, "replace", side_effect=fake_replace):
            code, out, err = self.run_restore(["--select", "config", "--echt"],
                                              "RESTORE\n")
        self.assertEqual(code, 1, out + err)
        self.assertIn("cannot be written", out)
        # The side files are back with unchanged bytes, the database too.
        self.assertEqual(wal.read_bytes(), wal_before)
        self.assertEqual(shm.read_bytes(), shm_before)
        self.assertEqual(self.db.read_bytes(), db_before)
        self.assertEqual(list(self.src.rglob("*.restore-old")), [])
        self.assertEqual(list(self.src.rglob("*.restore-tmp")), [])

    def test_write_protected_target_stays_unchanged(self):
        self.backup_and_change()
        prot = self.src / "cfg" / "notiz.txt"
        prot.chmod(stat.S_IREAD)  # read-only; the attribute must stay
        before_nota = prot.read_bytes()
        try:
            code, out, err = self.run_restore(["--select", "config", "--echt"],
                                              "RESTORE\n")
            self.assertEqual(code, 1, out + err)
            self.assertIn("write protected", out)
            # The protected file is unchanged and still read-only ...
            self.assertEqual(prot.read_bytes(), before_nota)
            self.assertFalse(os.access(str(prot), os.W_OK))
        finally:
            prot.chmod(stat.S_IWRITE | stat.S_IREAD)
        # ... the other files are restored.
        self.assertEqual((self.src / "einzeln.txt").read_text(encoding="utf-8"),
                         "einzeln Süd")

    # -- free space ----------------------------------------------------------
    def test_space_needed_counts_per_drive(self):
        # Pure function: the files to write and the pre-restore copies are
        # counted per drive, with one percent and the slack on top.
        got = self.r.space_needed({"C": 1000, "D": 0}, {"C": 0, "D": 500}, 100)
        self.assertEqual(got, {"C": int(1000 * 1.01) + 100,
                               "D": int(500 * 1.01) + 100})
        self.assertEqual(self.r.space_needed({}, {}, 0), {})

    def test_too_little_free_space_exit_3(self):
        self.backup_and_change()
        before = self.tree_listing(self.src)
        with mock.patch.object(self.r.B, "free_bytes_on", return_value=0):
            code, out, err = self.run_restore(["--select", "config", "--echt"],
                                              "RESTORE\n")
        self.assertEqual(code, 3, out + err)
        self.assertIn("too little free space", err)
        self.assertEqual(self.tree_listing(self.src), before)
        self.assertFalse((self.target / "pre-restore").exists())

    # -- copy list, plan and notes -------------------------------------------
    def test_copy_list_exists_before_the_first_replace(self):
        self.backup_and_change()
        nota = os.path.normcase(
            self.r.fs(str(self.src / "cfg" / "notiz.txt")))
        real_replace = os.replace
        state = {"checked": False, "exists": False, "content": ""}

        def watch_replace(src, dst):
            if not state["checked"] and os.path.normcase(str(dst)) == nota:
                state["checked"] = True
                lists = list((self.target / "pre-restore").rglob("copy-list.txt"))
                state["exists"] = len(lists) == 1
                if lists:
                    state["content"] = lists[0].read_text(encoding="utf-8")
            return real_replace(src, dst)

        with mock.patch.object(self.r.os, "replace", side_effect=watch_replace):
            code, out, err = self.run_restore(["--select", "config", "--echt"],
                                              "RESTORE\n")
        self.assertEqual(code, 0, out + err)
        self.assertTrue(state["checked"], "notiz.txt was never replaced")
        self.assertTrue(state["exists"],
                        "copy-list.txt was not written before the first replace")
        self.assertIn("pre-restore copies", state["content"])

    def test_plan_warns_about_roots_outside_the_settings(self):
        self.backup_and_change()
        # Empty the settings after the backup: no root lies in a configured
        # path any more, the plan must warn about every root.
        cfg = json.loads(Path(self.cfg_path).read_text(encoding="utf-8"))
        cfg["config_paths"] = []
        Path(self.cfg_path).write_text(json.dumps(cfg), encoding="utf-8")
        code, out, err = self.run_restore(["--select", "config"])
        self.assertEqual(code, 0, err + out)
        self.assertIn("WARNING: not in your settings", out)
        self.assertIn(str(self.src / "cfg"), out)   # the source path
        self.assertIn(str(self.src / "db"), out)
        self.assertIn("new:", out)
        self.assertIn("changed:", out)
        self.assertIn("identical:", out)

    def test_plan_lists_at_most_30_changed_files(self):
        # 35 files in one root, all changed after the backup: the plan shows
        # at most 30 of them and counts the rest.
        many = self.src / "cfg" / "viel"
        many.mkdir()
        for i in range(34):
            (many / f"datei{i:02d}.txt").write_text(f"Inhalt {i}",
                                                    encoding="utf-8")
        code, out, err = self.run_backup()
        self.assertEqual(code, 0, err + out)
        for i in range(34):
            (many / f"datei{i:02d}.txt").write_text(f"geaendert {i}",
                                                    encoding="utf-8")
        (self.src / "cfg" / "notiz.txt").write_text("neu, geaendert",
                                                    encoding="utf-8")
        code, out, err = self.run_restore(["--select", "config"])
        self.assertEqual(code, 0, err + out)
        self.assertEqual(out.count("[changed]"), 30)
        self.assertRegex(out, r"\.\.\. and 5 more")

    def test_rows_only_in_the_wal_at_backup_time_come_back(self):
        # The newest row was only in the -wal when the backup ran. Later the
        # -wal is lost: the database file is byte-identical to the one at
        # backup time, but the snapshot holds MORE. It must not be "identical".
        dbdir = self.tmp / "walrow"
        dbdir.mkdir()
        db = dbdir / "w.db"
        con = sqlite3.connect(str(db))
        con.execute("pragma journal_mode=wal")
        con.execute("create table t (k text)")
        con.commit()
        con.execute("pragma wal_checkpoint(TRUNCATE)")
        con.execute("insert into t values ('nur im wal')")
        con.commit()
        main_only = db.read_bytes()
        self.write_cfg(config_paths=[str(dbdir)])
        code, out, err = self.run_backup()
        con.close()
        self.assertEqual(code, 0, err + out)
        for p in dbdir.iterdir():
            p.unlink()
        db.write_bytes(main_only)
        code, out, err = self.run_restore(["--select", "config", "--echt"],
                                          "RESTORE\n")
        self.assertEqual(code, 0, out + err)
        self.assertIn("1 written, 0 identical", out)
        con = sqlite3.connect(str(db))
        rows = con.execute("select k from t").fetchall()
        con.close()
        self.assertEqual(rows, [("nur im wal",)])

    def test_restore_works_when_the_backup_is_on_another_drive(self):
        # os.replace cannot move between drives: only renames inside one
        # folder are allowed here, everything else fails like Windows does.
        self.backup_and_change()
        real_replace = os.replace

        def same_folder_only(src, dst):
            if os.path.normcase(os.path.dirname(str(src))) != \
                    os.path.normcase(os.path.dirname(str(dst))):
                raise OSError(errno.EXDEV, "simulated: other drive")
            return real_replace(src, dst)

        with mock.patch.object(self.r.os, "replace", side_effect=same_folder_only):
            code, out, err = self.run_restore(["--select", "config", "--echt"],
                                              "RESTORE\n")
        self.assertEqual(code, 0, out + err)
        con = sqlite3.connect(str(self.db))
        rows = con.execute("select k, v from t").fetchall()
        con.close()
        self.assertEqual(rows, [("alt", 1)])
        self.assertFalse(Path(str(self.db) + "-wal").exists())

    def test_cloud_folders_are_backed_up_not_skipped(self):
        # A cloud folder (OneDrive) has the reparse attribute, but it is no
        # link. Faked through lstat for every path below the sources.
        real_lstat = os.lstat

        class Cloud:
            def __init__(self, st):
                self._st = st
                self.st_file_attributes = st.st_file_attributes | 0x400
                self.st_reparse_tag = 0x9000001A  # IO_REPARSE_TAG_CLOUD

            def __getattr__(self, name):
                return getattr(self._st, name)

        def fake_lstat(path, *a, **kw):
            st = real_lstat(path, *a, **kw)
            return Cloud(st) if "sources" in str(path) else st

        with mock.patch.object(self.m.os, "lstat", side_effect=fake_lstat):
            code, out, err = self.run_backup()
        self.assertEqual(code, 0, err + out)
        self.assertNotIn("skipped (links", out)
        self.assertTrue([p for p in self.snapshot_dir().rglob("notiz.txt")])

    def test_untouched_database_classifies_identical(self):
        # Regression: the backup-API copy differs from the source database in
        # volatile header bytes (change counter, version-valid-for). An
        # untouched database must still classify as identical, because the
        # manifest carries the source sha (src_sha256) and classify uses it.
        code, out, err = self.run_backup()
        self.assertEqual(code, 0, err + out)
        code, out, err = self.run_restore(["--select", "config"])
        self.assertEqual(code, 0, err + out)
        self.assertNotIn("[changed]", out)
        self.assertNotIn("[new]", out)

    def test_secret_note_names_the_protocol_file(self):
        self.backup_and_change()
        code, out, err = self.run_restore(["--select", "config", "--echt"],
                                          "RESTORE\n")
        self.assertEqual(code, 0, out + err)
        note = ("Some files were left out of the backup on purpose; "
                "the protocol file in the snapshot names them.")
        self.assertIn(note, out)
        # The note comes with the plan, before the confirmation question ...
        self.assertLess(out.index(note), out.index("Type RESTORE to continue"))
        # ... and the trial run shows it too.
        code, out, err = self.run_restore(["--select", "config"])
        self.assertEqual(code, 0, err + out)
        self.assertIn(note, out)

    # -- duplicate targets ----------------------------------------------------
    def test_duplicate_target_with_same_content_writes_once(self):
        snap = self.backup_and_change()
        man = json.loads((snap / "manifest.json").read_text(encoding="utf-8"))
        fe = man["parts"][0]["files"][0]
        dup = dict(fe)
        dup["rel"] = fe["rel"].upper()  # the same target, only the case differs
        man["parts"][0]["files"].append(dup)
        (snap / "manifest.json").write_text(json.dumps(man, ensure_ascii=False),
                                            encoding="utf-8")
        code, out, err = self.run_restore(["--select", "config", "--echt"],
                                          "RESTORE\n")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("Errors:", out)
        self.assertEqual((self.src / "cfg" / "notiz.txt").read_text(
            encoding="utf-8"), "Hallo Süd — äöü")

    def test_duplicate_target_with_different_content_exit_2(self):
        snap = self.backup_and_change()
        man = json.loads((snap / "manifest.json").read_text(encoding="utf-8"))
        fe = man["parts"][0]["files"][0]
        dup = dict(fe)
        dup["rel"] = fe["rel"].upper()
        dup["sha256"] = "0" * 64  # different content for the same target
        man["parts"][0]["files"].append(dup)
        (snap / "manifest.json").write_text(json.dumps(man, ensure_ascii=False),
                                            encoding="utf-8")
        before = self.tree_listing(self.src)
        code, out, err = self.run_restore(["--select", "config", "--echt"],
                                          "RESTORE\n")
        self.assertEqual(code, 2, out + err)
        self.assertEqual(self.tree_listing(self.src), before)
        self.assertFalse((self.target / "pre-restore").exists())

    # -- Open WebUI check ------------------------------------------------------
    def owui_backup(self, name):
        owui = self.tmp / name
        (owui / "uploads").mkdir(parents=True)
        (owui / "uploads" / "datei.txt").write_text("wichtig", encoding="utf-8")
        self.write_cfg(owui_data_dir=str(owui))
        code, out, err = self.run_backup("owui")
        self.assertEqual(code, 0, err + out)
        return owui

    def test_owui_check_failure_accepts_the_word_closed(self):
        owui = self.owui_backup("owui-data")
        before = self.tree_listing(owui)
        (owui / "uploads" / "datei.txt").write_text("geaendert", encoding="utf-8")
        # tasklist fails (None): the word "closed" must confirm and continue.
        with mock.patch.object(self.r, "open_webui_running", return_value=None):
            code, out, err = self.run_restore(["--select", "owui", "--echt"],
                                              "RESTORE\nclosed\n")
        self.assertEqual(code, 0, out + err)
        self.assertIn("could not be checked", out)
        self.assertEqual((owui / "uploads" / "datei.txt").read_text(
            encoding="utf-8"), "wichtig")
        self.assertEqual(self.tree_listing(owui), before)

    def test_owui_check_skipped_with_test_target(self):
        self.owui_backup("owui-data2")
        tt = self.tmp / "tt"
        tt.mkdir()
        with mock.patch.object(self.r, "open_webui_running",
                               return_value=None) as pw:
            code, out, err = self.run_restore(
                ["--select", "owui", "--echt", "--test-target", str(tt)],
                "RESTORE\n")
        self.assertEqual(code, 0, out + err)
        pw.assert_not_called()
        self.assertNotIn("could not be checked", out)

    def test_temp_copy_hash_mismatch_does_not_write(self):
        self.backup_and_change()
        before = self.tree_listing(self.src)
        real_copy = self.r.B.copy_file

        def bad_sha_copy(src, dst, on_bytes=None):
            sha, size, err = real_copy(src, dst, on_bytes)
            if err is None and str(dst).endswith(self.r.TMP_SUFFIX):
                return "0" * 64, size, err
            return sha, size, err

        with mock.patch.object(self.r.B, "copy_file", side_effect=bad_sha_copy):
            code, out, err = self.run_restore(["--select", "config", "--echt"],
                                              "RESTORE\n")
        self.assertEqual(code, 1, out + err)
        self.assertIn("copy does not match the manifest", out)
        # Nothing was written and no temporary file is left.
        self.assertEqual(self.tree_listing(self.src), before)
        self.assertEqual(list(self.src.rglob("*.restore-tmp")), [])


class BackupTemplateEndToEndTest(unittest.TestCase):
    """Runs the real backup.ps1 through powershell.exe (stdout redirected to a
    file, like the dashboard does) and feeds the captured output through
    locaidash's own functions."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="a05-backup-e2e-"))
        self.tpl = self.tmp / "tpl"
        shutil.copytree(TEMPLATE_DIR, self.tpl)
        self.src = self.tmp / "sources"
        self.target = self.tmp / "target"
        self.src.mkdir()
        self.target.mkdir()
        proj = self.src / "projekte"
        (proj / "Prüfung Süd").mkdir(parents=True)
        (proj / "Prüfung Süd" / "notiz.txt").write_text("Hallo Süd", encoding="utf-8")
        (proj / "Prüfung Süd" / "bild.bin").write_bytes(bytes(range(256)))
        (self.src / "cfg").mkdir()
        (self.src / "cfg" / "app.conf").write_text("x = 1", encoding="utf-8")
        cfg = {"target_dir": str(self.target), "python_exe": sys.executable,
               "config_paths": [str(self.src / "cfg")], "tools_paths": [],
               "owui_data_dir": "", "projects_dir": str(proj),
               "basalt_models_dir": "", "strata_models_dir": "",
               "exclude_dirs": [], "exclude_files": []}
        (self.tpl / "backup.config.json").write_text(json.dumps(cfg), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_ps1(self, *args):
        """Like locaidash act_backup: powershell.exe -File, stdout to a file,
        stderr merged into it, stdin DEVNULL, cwd = script folder."""
        logf = self.tmp / "run-log.txt"
        cmd = ["powershell.exe", "-NoProfile", "-NonInteractive",
               "-ExecutionPolicy", "Bypass", "-File", str(self.tpl / "backup.ps1"), *args]
        with logf.open("wb") as fh:
            proc = subprocess.run(cmd, cwd=str(self.tpl), stdin=subprocess.DEVNULL,
                                  stdout=fh, stderr=subprocess.STDOUT, timeout=300)
        return proc.returncode, logf.read_text(encoding="utf-8", errors="replace")

    def test_e2e_list_through_powershell(self):
        code, text = self.run_ps1("-Liste")
        self.assertEqual(code, 0, text)
        L = load_locaidash()
        data = None
        for line in reversed(text.splitlines()):
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if isinstance(obj, dict) and isinstance(obj.get("items"), list):
                data = obj
                break
        self.assertIsNotNone(data, text)
        ids = [it["id"] for it in data["items"]]
        self.assertIn("config", ids)
        self.assertIn("projekt:Prüfung Süd", ids)
        for iid in ids:
            self.assertTrue(L._BACKUP_ITEM_ID_RE.match(iid), iid)
        for it in data["items"]:
            self.assertIsInstance(it["label"], str)
            self.assertIsInstance(it["group"], str)
            self.assertIsInstance(it["bytes"], int)
            self.assertGreaterEqual(it["bytes"], 0)
            self.assertIsInstance(it["default"], bool)
        # list is read-only
        self.assertEqual(list(self.target.iterdir()), [])

    def test_e2e_backup_umlaut_through_powershell(self):
        code, text = self.run_ps1("-Auswahl", "config,projekt:Prüfung Süd")
        self.assertEqual(code, 0, text)
        L = load_locaidash()
        # progress lines as _BK_PROGRESS_RE / backup_progress consume them
        progs = [m for m in (L._BK_PROGRESS_RE.match(ln.strip()) for ln in text.splitlines()) if m]
        self.assertTrue(progs, text)
        done, total = int(progs[-1].group(1)), int(progs[-1].group(2))
        self.assertGreater(total, 0)
        self.assertEqual(done, total)
        # result as parse_backup_text reads it
        res = L.parse_backup_text(text)
        self.assertEqual(res["errors"], 0)
        self.assertIsNotNone(res["minutes"])
        self.assertEqual(L._bk_failed_lines(text), [])
        # the newest snapshot as backup_last_snapshot finds it
        with mock.patch.object(L, "BACKUP_DIR", self.target):
            last = L.backup_last_snapshot()
        self.assertIsNotNone(last)
        self.assertTrue(L._BK_SNAP_RE.match(last["folder"]))
        self.assertEqual(last["errors"], 0)
        self.assertEqual(last["failed"], [])
        snap = self.target / last["folder"]
        # no leftover .partial folder
        self.assertEqual([p for p in self.target.iterdir() if p.name.endswith(".partial")], [])
        nota = snap / "parts" / "02" / "1" / "notiz.txt"
        self.assertEqual(nota.read_text(encoding="utf-8"), "Hallo Süd")
        self.assertTrue((snap / "parts" / "01" / "1" / "app.conf").is_file())
        self.assertEqual((snap / "parts" / "02" / "1" / "bild.bin").stat().st_size, 256)
        proto = list(snap.glob("protokoll-*.txt"))[0]
        self.assertEqual(L.parse_backup_text(proto.read_text(encoding="utf-8"))["errors"], 0)


    def run_ps_command(self, command):
        """Like run_ps1 but through -Command (the console style: comma arrays
        are parsed by PowerShell itself)."""
        logf = self.tmp / "run-cmd-log.txt"
        cmd = ["powershell.exe", "-NoProfile", "-NonInteractive",
               "-ExecutionPolicy", "Bypass", "-Command",
               command + "; exit $LASTEXITCODE"]
        with logf.open("wb") as fh:
            proc = subprocess.run(cmd, cwd=str(self.tpl), stdin=subprocess.DEVNULL,
                                  stdout=fh, stderr=subprocess.STDOUT, timeout=300)
        return proc.returncode, logf.read_text(encoding="utf-8", errors="replace")

    def test_e2e_path_probe_without_python_exe(self):
        # No python_exe in the settings: the PATH probe (Get-Command -All,
        # >= 3.10, stderr-safe) must find a real Python.
        cfg = json.loads((self.tpl / "backup.config.json").read_text(encoding="utf-8"))
        cfg.pop("python_exe", None)
        (self.tpl / "backup.config.json").write_text(json.dumps(cfg), encoding="utf-8")
        code, text = self.run_ps1("-Liste")
        self.assertEqual(code, 0, text)

    def test_e2e_auswahl_array_via_command(self):
        # Console style: -Auswahl config,Zwei is one PowerShell array.
        zwei = self.src / "projekte" / "Zwei"
        zwei.mkdir(parents=True)
        (zwei / "datei.txt").write_text("z", encoding="utf-8")
        ps = str(self.tpl / "backup.ps1")
        code, text = self.run_ps_command(f"& '{ps}' -Auswahl config,projekt:Zwei")
        self.assertEqual(code, 0, text)
        self.assertIn("nichts fehlgeschlagen.", text)
        snaps = [p for p in self.target.iterdir() if p.is_dir()]
        self.assertEqual(len(snaps), 1)
        man = json.loads((snaps[0] / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual([p["id"] for p in man["parts"]], ["config", "projekt:Zwei"])

    def test_e2e_auswahl_empty_exit_2(self):
        # -Auswahl was given but empty: never the defaults, but exit 2.
        ps = str(self.tpl / "backup.ps1")
        code, text = self.run_ps_command(f"& '{ps}' -Auswahl ''")
        self.assertEqual(code, 2, text)
        self.assertIn("-Auswahl was given but is empty", text)
        self.assertEqual([p for p in self.target.iterdir() if p.is_dir()], [])

    # -- restore.ps1 through powershell.exe (redirected stdin) -----------
    def run_restore_ps1(self, args, stdin_text):
        """restore.ps1 with piped stdin (not a console: no final pause) and
        the answers as input, stdout to a file like the dashboard does."""
        logf = self.tmp / "restore-log.txt"
        cmd = ["powershell.exe", "-NoProfile", "-NonInteractive",
               "-ExecutionPolicy", "Bypass", "-File",
               str(self.tpl / "restore.ps1"), *args]
        with logf.open("wb") as fh:
            proc = subprocess.run(cmd, cwd=str(self.tpl),
                                  input=stdin_text.encode("utf-8"),
                                  stdout=fh, stderr=subprocess.STDOUT, timeout=300)
        return proc.returncode, logf.read_text(encoding="utf-8", errors="replace")

    def test_e2e_restore_trial_through_powershell(self):
        # A backup first, then the trial run: writes nothing at all.
        code, text = self.run_ps1("-Auswahl", "config")
        self.assertEqual(code, 0, text)
        snaps = [p for p in self.target.iterdir() if p.is_dir()]
        self.assertEqual(len(snaps), 1)
        nota = self.src / "projekte" / "Prüfung Süd" / "notiz.txt"
        before = nota.read_bytes()
        conf = self.src / "cfg" / "app.conf"
        conf_before = conf.read_bytes()
        # Part 1 is "config" (parts\01), part 2 the project.
        code, text = self.run_restore_ps1([], "1\n")
        self.assertEqual(code, 0, text)
        self.assertIn("Trial run", text)
        self.assertIn("nothing was written", text)
        self.assertEqual(nota.read_bytes(), before)
        self.assertEqual(conf.read_bytes(), conf_before)
        self.assertFalse((self.target / "pre-restore").exists())
        self.assertEqual([p for p in self.target.iterdir() if p.is_dir()], snaps)

    def test_e2e_restore_echt_test_target_through_powershell(self):
        code, text = self.run_ps1("-Auswahl", "config")
        self.assertEqual(code, 0, text)
        tt = self.tmp / "testtarget"
        tt.mkdir()
        nota = self.src / "projekte" / "Prüfung Süd" / "notiz.txt"
        before = nota.read_bytes()
        code, text = self.run_restore_ps1(
            ["-Echt", "-TestTarget", str(tt)], "1\nRESTORE\n")
        self.assertEqual(code, 0, text)
        self.assertIn("Result:", text)
        # The config part landed under <tt>\C\<path below the drive> ...
        drive = os.path.splitdrive(str(self.tmp))[0].rstrip(":\\")
        parts = str(self.tmp).split("\\")
        mapped = tt / drive / Path(*parts[1:]) / "sources" / "cfg" / "app.conf"
        self.assertTrue(mapped.is_file(), text)
        self.assertEqual(mapped.read_text(encoding="utf-8"), "x = 1")
        # ... and the real sources were not touched.
        self.assertEqual(nota.read_bytes(), before)
        self.assertEqual((self.src / "cfg" / "app.conf").read_bytes(), b"x = 1")
        # All new files: nothing was pre-copied.
        self.assertFalse((self.target / "pre-restore").exists())


if __name__ == "__main__":
    unittest.main()