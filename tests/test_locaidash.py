# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
"""Offline unit tests (standard library only). Nothing is started, stopped or sent:
platform helpers are replaced with stubs and dry_run is on.
Run:  python -m unittest discover -s tests -v"""
import atexit
import importlib
import importlib.util
import inspect
import base64
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import struct
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import zipfile
import zlib
from datetime import datetime, timedelta
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

TMP = Path(tempfile.mkdtemp(prefix="locaidash-test-"))
atexit.register(shutil.rmtree, TMP, ignore_errors=True)   # large sample files: leave nothing behind
(TMP / "pw.txt").write_text(secrets.token_urlsafe(24), encoding="utf-8")
(TMP / "basalt" / "models").mkdir(parents=True)
CFG = {"port": 8097, "bind": "127.0.0.1", "password_file": str(TMP / "pw.txt"),
       "data_dir": str(TMP / "data"), "log_dir": str(TMP / "logs"), "dry_run": True,
       "allowed_hosts": ["127.0.0.1", "localhost", "my-pc.lan"],
       "paths": {"basalt_root": str(TMP / "basalt"), "tools_dir": str(TMP),
                 # Discovery darf nie von echten PC-Dateien haengen: diese Pfade existieren nicht
                 "strata_log_dir": str(TMP / "strata-install-test-fehlt"),
                 "strata_setup": str(TMP / "strata-setup-fehlt.py")},
       "backup": {"script": str(TMP / "backup.ps1"), "target_dir": str(TMP / "bk")},
       "roles": {"family_can_start_models": False}}
(TMP / "config.json").write_text(json.dumps(CFG), encoding="utf-8")
(TMP / "backup.ps1").write_text("# test", encoding="utf-8")
os.environ["LOCAIDASH_CONFIG"] = str(TMP / "config.json")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
L = importlib.import_module("locaidash")

# stubs: no netstat/CIM/nvidia-smi/powershell
L.listeners = lambda: {}
L._oct_service_file = lambda: TMP / "opencode-service-fehlt.json"   # no real service registration in tests
L.processes = lambda: []
L.gpu_holders = lambda: {"strata_procs": [], "strata_serving": False, "strata_holds": True, "basalt_holds": False}
L.metrics = lambda lang="de": {"gpu": {"ok": True, "temp_c": 55, "power_w": 120.5, "util_pct": 40,
                                        "used_mib": 4000, "total_mib": 16303}, "ram": {"pct": 33, "total_gib": 64}}


class T(unittest.TestCase):
    def test_tr(self):
        self.assertEqual(L.tr("Basalt: gestoppt\nStrata: war bereits aus", "en"), "Basalt: stopped\nStrata: was already off")
        self.assertEqual(L.tr("Open WebUI gestoppt.", "de"), "Open WebUI gestoppt.")
        self.assertIn("Locked", L.tr("Gesperrt: Basalt laeuft. Strata und Basalt duerfen nicht gleichzeitig ein Modell halten "
                                     "(16 GB VRAM). Zuerst Basalt stoppen.", "en"))

    def test_tr_recent_messages(self):
        # Speed-Test-Dry-Run mit Testart (kind) in der Klammer
        self.assertEqual(
            L.tr("DRY-RUN: Speed-Test (prefill) gegen Basalt (gemma-4b) wuerde jetzt laufen. Nichts gesendet.", "en"),
            "DRY-RUN: speed test (prefill) against Basalt (gemma-4b) would run now. Nothing was sent.")
        # act_strata_update
        self.assertEqual(L.tr("Strata läuft – bitte zuerst beenden, dann aktualisieren.", "en"),
                         "Strata is running - please stop it first, then update.")
        self.assertEqual(L.tr("Basalt läuft – bitte zuerst beenden, dann aktualisieren.", "en"),
                         "Basalt is running - please stop it first, then update.")
        self.assertEqual(L.tr("Strata-Update abgebrochen (Code 3). letzte Zeile", "en"),
                         "Strata update aborted (code 3). letzte Zeile")
        self.assertEqual(L.tr("Strata-Update abgeschlossen.", "en"), "Strata update finished.")
        # apply_basalt_config_changes
        self.assertEqual(L.tr("Unbekannte Config-Aenderung: kv", "en"), "Unknown config change: kv")
        self.assertEqual(L.tr("Vision darf nur auf off oder dynamic gesetzt werden.", "en"), "Vision can only be set to off or dynamic.")
        self.assertEqual(L.tr("Vision dynamic braucht eine Modelldatei mit Bild-Teil.", "en"),
                         "Vision dynamic needs a model file with an image part.")
        self.assertEqual(L.tr("max-context muss eine ganze Zahl sein.", "en"), "max-context must be a whole number.")
        self.assertEqual(L.tr("max-running muss eine ganze Zahl sein.", "en"), "max-running must be a whole number.")
        self.assertEqual(L.tr("max-context ausserhalb 1024..262144.", "en"), "max-context outside 1024..262144.")
        self.assertEqual(L.tr("max-running ausserhalb 1..16.", "en"), "max-running outside 1..16.")
        self.assertEqual(L.tr("Modell-Eintrag in keiner Basalt-Config gefunden.", "en"),
                         "Model entry not found in any Basalt config.")
        self.assertEqual(L.tr("Config konnte nicht geschrieben werden (PermissionError(13)).", "en"),
                         "Config could not be written (PermissionError(13)).")
        # Ablehnung bei unbekannter Strata-Option
        self.assertEqual(L.tr("Unbekannte Strata-Option: context=8k", "en"), "Unknown Strata option: context=8k")

    def test_tr_basalt_port_message(self):
        # Die Timeout-Meldung nennt den konfigurierten Basalt-Port: Uebersetzung muss Port,
        # PID und Log-Pfad uebernehmen (nicht starr 8080).
        msg = "Basalt lauscht nach 180 s nicht auf Port 18080 (PID 4321). Log in C:\\logs\\test pruefen."
        self.assertEqual(
            L.tr(msg, "en"),
            "Basalt is not listening on port 18080 after 180 s (PID 4321). Check the log in C:\\logs\\test.")

    def test_service_status_probes_lan_bind(self):
        # OpenCode Phone often binds only the LAN IP (that is how the phone reaches it): the health
        # probe must use that address instead of 127.0.0.1, or the light is a false "not answering".
        self.assertEqual(L.probe_host(4096, {4096: [("192.0.2.93", 7)]}), "192.0.2.93")
        self.assertEqual(L.probe_host(3000, {3000: [("0.0.0.0", 1)]}), "127.0.0.1")   # wildcard -> loopback
        self.assertEqual(L.probe_host(8888, {8888: [("127.0.0.1", 1), ("192.0.2.93", 1)]}), "127.0.0.1")
        self.assertEqual(L.probe_host(8080, {}), "127.0.0.1")                          # no listener -> loopback
        saved = {k: getattr(L, k) for k in ("listeners", "processes", "http_get", "strata_model", "wsl_related_status")}
        try:
            L.listeners = lambda: {4096: [("192.0.2.93", 7)]}
            L.processes = lambda: []
            L.strata_model = lambda: {"serving": False, "app_running": False, "model": None}
            L.wsl_related_status = lambda: {}
            urls = []

            def fake_http(url, *a, **k):
                urls.append(url)
                return (200, "{}") if ":4096/" in url else (0, "")
            L.http_get = fake_http
            st = L.service_status()
        finally:
            for k, v in saved.items():
                setattr(L, k, v)
        self.assertEqual(st["opencode"]["http"], 200)
        self.assertEqual(st["opencode"]["light"], "green")
        self.assertIn("http://192.0.2.93:4096/", urls)
        # OpenCode rows report their own state: desktop app (no matching process here) and the
        # terminal windows this dashboard started (none tracked) - both off
        self.assertEqual(st["opencode_desktop"], {"up": False, "port": None})
        self.assertEqual(st["opencode_pc"], {"up": False})

    def test_service_status_uses_configured_basalt_port(self):
        # Der Status darf nicht starr Port 8080 fragen, sondern PORTS["basalt"] (hier 18080).
        saved = {k: getattr(L, k) for k in ("listeners", "processes", "http_get", "strata_model", "wsl_related_status",
                                            "oc_desktop_state", "basalt_external", "_oc_pc_alive")}
        old_port = L.PORTS["basalt"]
        try:
            L.PORTS["basalt"] = 18080
            L.listeners = lambda: {18080: [("127.0.0.1", 1)]}
            L.processes = lambda: []
            L.strata_model = lambda: {"serving": False, "app_running": False, "model": None}
            L.wsl_related_status = lambda: {}
            L.oc_desktop_state = lambda procs=None: {"up": False, "port": None}
            L.basalt_external = lambda procs: False
            L._oc_pc_alive = lambda p: False
            urls = []

            def fake_http(url, *a, **k):
                urls.append(url)
                return (200, json.dumps({"loaded": True, "model": "gemma"})) if ":18080/health" in url else (0, "")
            L.http_get = fake_http
            st = L.service_status()
        finally:
            for k, v in saved.items():
                setattr(L, k, v)
            L.PORTS["basalt"] = old_port
        self.assertTrue(st["basalt"]["port"])
        self.assertEqual(st["basalt"]["model"], "gemma")
        self.assertIn("http://127.0.0.1:18080/health", urls)
        self.assertFalse([u for u in urls if ":8080" in u], urls)   # nie starr 8080

    def test_basalt_helper_passes_configured_port(self):
        # Der Helper muss den konfigurierten Basalt-Port als Umgebungsvariable bekommen.
        seen = {}
        saved_run = L.run
        old_port = L.PORTS["basalt"]
        L.run = lambda cmd, **kw: seen.update(env=kw.get("env")) or (0, "{}")
        try:
            L.PORTS["basalt"] = 18080
            L.basalt_helper("status")
        finally:
            L.run = saved_run
            L.PORTS["basalt"] = old_port
        self.assertEqual(seen["env"]["LOCAIDASH_BASALT_PORT"], "18080")
        self.assertEqual(seen["env"]["PYTHONIOENCODING"], "utf-8")

    def test_template_helper_port_env(self):
        # Der Template-Helfer liest den Port aus LOCAIDASH_BASALT_PORT; ohne gueltige
        # Zahl faellt er auf 8080 zurueck. Nur das Modul laden und PORT/BASE lesen:
        # nichts wird gestartet oder kontaktiert.
        tpl = Path(__file__).resolve().parents[1] / "templates" / "basalt" / "basalt-model.py"

        def load(env_value):
            spec = importlib.util.spec_from_file_location("basalt_model_port_test", tpl)
            with unittest.mock.patch.dict(os.environ):
                os.environ.pop("LOCAIDASH_BASALT_PORT", None)
                if env_value is not None:
                    os.environ["LOCAIDASH_BASALT_PORT"] = env_value
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
            return module.PORT, module.BASE

        self.assertEqual(load("18080"), (18080, "http://127.0.0.1:18080"))
        self.assertEqual(load(None), (8080, "http://127.0.0.1:8080"))       # Variable fehlt
        for bad in ("", "abc", "0", "70000", "-1"):
            self.assertEqual(load(bad), (8080, "http://127.0.0.1:8080"), bad)

    def test_roles(self):
        self.assertTrue(L.role_allows("admin", "power_shutdown"))
        for a in ("power_shutdown", "power_restart", "power_standby", "power_cancel",
                  "backup", "owui_restart", "stop_all", "basalt_start", "model_start",
                  "searxng_start", "opencode_pc_start", "opencode_pc_stop", "opencode_desktop_start",
                  "opencode_desktop_stop", "opencode_service_start", "speedtest"):
            self.assertFalse(L.role_allows("family", a), a)
        L.FAMILY_CAN_START_MODELS = True
        try:
            self.assertTrue(L.role_allows("family", "model_start"))
            self.assertFalse(L.role_allows("family", "basalt_stop"))
        finally:
            L.FAMILY_CAN_START_MODELS = False
        self.assertEqual(L.device_role({}), "family")             # devices from v0.1.0
        self.assertEqual(L.device_role({"role": "family"}), "family")
        self.assertEqual(L.device_role({"role": "admin"}), "admin")
        self.assertEqual(L.device_role({"role": "root"}), "family")  # unknown -> least privilege
        self.assertEqual(L.ctx_role({"local": True, "device": None}), "admin")

    def test_open_bind_warning(self):
        old_h, old_b = L.ALLOWED_HOSTS, L.BIND
        try:
            L.ALLOWED_HOSTS = {"192.168.1.10"}
            L.BIND = "0.0.0.0"
            self.assertIsNone(L.open_bind_warning())        # hosts set -> no warning
            L.ALLOWED_HOSTS = set()
            L.BIND = "127.0.0.1"
            self.assertIsNone(L.open_bind_warning())        # loopback only -> no warning
            L.BIND = "::1"
            self.assertIsNone(L.open_bind_warning())
            L.BIND = "0.0.0.0"
            w = L.open_bind_warning()
            self.assertIsNotNone(w)                         # empty hosts + open bind -> warn
            self.assertIn("allowed_hosts", w)
            L.BIND = "192.168.1.10"
            self.assertIsNotNone(L.open_bind_warning())     # LAN bind also warns
        finally:
            L.ALLOWED_HOSTS, L.BIND = old_h, old_b

    def test_dry_run_actions(self):
        saved_model = L._oc_pc_model                       # the plan shows -Engine/-Modell from a fresh check
        L._oc_pc_model = lambda: {"engine": "basalt", "name": "Qwen4-35B-A3B"}
        try:
            for name in ("owui_restart", "searxng_restart", "searxng_start", "opencode_restart", "opencode_pc_start",
                         "opencode_pc_stop", "opencode_desktop_start", "opencode_desktop_stop",
                         "power_shutdown", "strata_start", "strata_stop", "stop_all"):
                r = L.run_action(name, {}, "test")
                self.assertTrue(r.get("dry_run"), name)
                self.assertIn("DRY-RUN", r["message"])
            r = L.run_action("owui_restart", {}, "test")
            self.assertEqual(len(r["plan"]), 2)
            self.assertIn("-File", r["plan"][1])
            r = L.run_action("opencode_pc_start", {}, "test")
            self.assertTrue(r.get("dry_run"))
            self.assertEqual(len(r["plan"]), 1)
            self.assertIn("Basalt-opencode.ps1", r["plan"][0])
            self.assertIn('-Engine "basalt"', r["plan"][0])
            self.assertIn('-Modell "Qwen4-35B-A3B"', r["plan"][0])
            r = L.run_action("opencode_desktop_start", {}, "test")
            self.assertTrue(r.get("dry_run"))
            self.assertEqual(len(r["plan"]), 1)
        finally:
            L._oc_pc_model = saved_model

    def test_busy_action_is_logged(self):
        before = L.ACTION_LOG.read_text(encoding="utf-8") if L.ACTION_LOG.exists() else ""
        self.assertTrue(L.ACTION_LOCK.acquire(blocking=False))
        try:
            r = L.run_action("stop_all", {}, "test")
            self.assertFalse(r["ok"])
            self.assertIn("laeuft bereits", r["message"])
        finally:
            L.ACTION_LOCK.release()
        after = L.ACTION_LOG.read_text(encoding="utf-8")
        self.assertTrue(after.startswith(before))
        new_lines = after[len(before):].splitlines()
        self.assertTrue(any("abgelehnt: es laeuft bereits eine Aktion" in ln for ln in new_lines), new_lines)

    def test_model_start_closes_vram_warn_window(self):
        L.STATE["stop_all_at"] = time.time()
        L._MET["t"] = 999.0
        L.run_action_ex("basalt_start", {"model": None}, "test")
        self.assertEqual(L.STATE["stop_all_at"], 0.0)
        self.assertEqual(L._MET["t"], 0.0)  # metrics cache invalidated, banner gone on next poll
        L._MET["t"] = 999.0
        L.run_action_ex("stop_all", {}, "test")
        self.assertGreater(L.STATE["stop_all_at"], 0.0)
        self.assertEqual(L._MET["t"], 0.0)

    def test_model_start_needs_confirm_and_dry_run(self):
        (L.BASALT_MODELS / "m.basalt").write_bytes(b"x" * 1024)
        r = L.act_model_start({"engine": "basalt", "model": "m.basalt"})
        self.assertTrue(r.get("needs_confirm"))
        r = L.act_model_start({"engine": "basalt", "model": "m.basalt", "unload_other": True})
        self.assertTrue(r.get("dry_run"))
        self.assertIn("Strata wuerde gestoppt", r["message"])
        self.assertFalse(L.act_model_start({"engine": "strata", "model": "x"})["ok"])
        self.assertFalse(L.act_model_start({"engine": "basalt", "model": "../evil.basalt", "unload_other": True})["ok"])

    def test_vram_estimate(self):
        self.assertEqual(L.vram_estimate("a.basalt", 2**30)[0], 1024 + L.VRAM_OVERHEAD_MIB)
        L.VRAM_ESTIMATES["b.basalt"] = 9000
        self.assertEqual(L.vram_estimate("b.basalt", 1), (9000, "config"))

    @staticmethod
    def _basalt_pack(path, tensors=None, arch="llama", *, magic=b"BASALTMF", version=3,
                     extra_parts=0, n_sections=1, meta_raw=None, meta_len=None):
        """Minimal fake .basalt pack (header + section table + meta + filler), little endian.
        The filler makes the file at least as large as the tensor bytes it lists, so the
        "sum larger than the file" guard passes for valid packs. meta_len may lie about
        the real meta size to test the guards."""
        if meta_raw is None:
            meta_raw = json.dumps({"tensors": tensors or {}, "arch": arch}).encode("utf-8")
        if meta_len is None:
            meta_len = len(meta_raw)
        table_off = 64 + 128 * n_sections
        listed = sum(t["bytes"] for t in (tensors or {}).values()
                     if isinstance(t, dict) and isinstance(t.get("bytes"), int))
        filler = max(16, listed - (table_off + len(meta_raw)))
        file_size = table_off + len(meta_raw) + filler
        buf = bytearray(L.struct.pack("<8sIIQBB6s32s", magic, version, n_sections,
                                      file_size, 0, extra_parts, b"", b""))
        buf += L.struct.pack("<64sQQ32sB15s", b"meta".ljust(64, b"\0"),
                             table_off, meta_len, b"", 0, b"")
        buf += meta_raw
        buf += b"\0" * filler
        Path(path).write_bytes(bytes(buf))
        return len(buf)

    def _basalt_entry_stub(self, path, entry):
        # like the real function: the first value is the CONFIG file, never the model file
        self.addCleanup(setattr, L, "basalt_config_entry", L.basalt_config_entry)
        self.addCleanup(setattr, L, "BASALT_MODELS", L.BASALT_MODELS)
        self.addCleanup(L._BASALT_PACK_CACHE.clear)
        L.BASALT_MODELS = Path(path).parent
        L.basalt_config_entry = lambda m: (TMP / "basalt_config.json", entry)

    def test_vram_estimate_basalt_unused_parts(self):
        """spec 0 + vision off: drafter and vision tower come off the estimate."""
        path = TMP / "parts-both.basalt"
        size = self._basalt_pack(path, tensors={
            "w": {"bytes": 2**30}, "dflash.d0": {"bytes": 2**20},
            "v.tower": {"bytes": 3 * 2**20}, "v.norm": {"bytes": 2**20}})
        self._basalt_entry_stub(path, {"model": "parts-both.basalt", "spec": 0, "vision": "off"})
        self.assertEqual(L.vram_estimate("parts-both.basalt", size),
                         ((size - 5 * 2**20) // 2**20 + L.VRAM_OVERHEAD_MIB, "size"))
        # spec 16 + vision off: only the vision tower comes off, the drafter loads
        path = TMP / "parts-vision.basalt"
        size = self._basalt_pack(path, tensors={
            "w": {"bytes": 2**30}, "dflash.d0": {"bytes": 2**20}, "v.tower": {"bytes": 4 * 2**20}})
        self._basalt_entry_stub(path, {"model": "parts-vision.basalt", "spec": 16, "vision": "off"})
        self.assertEqual(L.vram_estimate("parts-vision.basalt", size),
                         ((size - 4 * 2**20) // 2**20 + L.VRAM_OVERHEAD_MIB, "size"))

    def test_basalt_vision_in_its_own_section(self):
        """Qwen4 packs have no "v." tensors and no arch: the tower is the section vision/mmproj."""
        path = TMP / "own-section.basalt"
        self._basalt_entry_stub(path, {"model": path.name, "vision": "off"})
        meta = b'{"tensors": {}}'
        off = 64 + 2 * 128
        sec = lambda name, at, n: L.struct.pack("<64sQQ32sB15s", name, at, n, b"", 0, b"")
        path.write_bytes(L.struct.pack("<8sIIQBB6s32s", b"BASALTMF", 2, 2, 0, 0, 0, b"", b"")
                         + sec(b"meta", off, len(meta)) + sec(b"vision/mmproj", off + len(meta), 500)
                         + meta + b"\0" * 500)
        self.assertEqual(L._basalt_pack_parts(path)["vision"], 500)
        row = L.basalt_model_settings(path.name)[0]
        self.assertEqual((row["key"], row["options"]), ("vision", ["dynamic"]))

    def test_vram_estimate_basalt_missing_settings_no_read(self):
        """spec and vision missing: engine defaults load everything, the file is not read."""
        path = TMP / "parts-missing.basalt"
        size = self._basalt_pack(path, tensors={"dflash.d0": {"bytes": 2**20},
                                                "v.tower": {"bytes": 2**20}})
        self._basalt_entry_stub(path, {"model": "parts-missing.basalt"})
        opens = []
        real_open = io.open

        def counting(file, *a, **kw):
            if str(file) == str(path):
                opens.append(1)
            return real_open(file, *a, **kw)

        with unittest.mock.patch("builtins.open", counting):
            est = L.vram_estimate("parts-missing.basalt", size)
        self.assertEqual(est, (size // 2**20 + L.VRAM_OVERHEAD_MIB, "size"))
        self.assertEqual(opens, [])
        # spec false (not the int 0) also counts as missing
        self._basalt_entry_stub(path, {"spec": False, "vision": None})
        self.assertEqual(L.vram_estimate("parts-missing.basalt", size), est)
        self.assertEqual(opens, [])

    def test_vram_estimate_basalt_dynamic_vision_glimmer(self):
        """vision dynamic: the tower only stays out for a glimmer arch."""
        for arch, subtracted in (("muse-glimmer", True), ("llama", False)):
            with self.subTest(arch=arch):
                name = f"parts-dyn-{arch}.basalt"
                path = TMP / name
                size = self._basalt_pack(path, tensors={"v.tower": {"bytes": 2**20}}, arch=arch)
                self._basalt_entry_stub(path, {"model": name, "vision": "dynamic"})
                est = L.vram_estimate(name, size)
                self.assertEqual(est[0], (size - (2**20 if subtracted else 0)) // 2**20
                                 + L.VRAM_OVERHEAD_MIB)

    def test_vram_estimate_basalt_broken_packs(self):
        """Every broken/unreadable pack gives the old whole-size value, no exception."""
        cases = {
            "wrong-magic": dict(magic=b"XXXXMF"),
            "extra-parts": dict(extra_parts=1),
            "too-many-sections": dict(n_sections=512),
            "no-meta": dict(n_sections=0),
            "huge-meta": dict(meta_raw=b"{}", meta_len=65 * 2**20),
            "bad-json": dict(meta_raw=b"{not json"),
            "tensors-not-dict": dict(meta_raw=json.dumps({"tensors": []}).encode()),
            "bytes-not-int": dict(tensors={"dflash.a": {"bytes": "x"}}),
            "bytes-bool": dict(tensors={"dflash.a": {"bytes": True}}),
            "bytes-negative": dict(tensors={"dflash.a": {"bytes": -5}}),
            "entry-not-dict": dict(tensors={"dflash.a": 5}),
            "sum-too-large": dict(meta_raw=json.dumps(
                {"tensors": {"dflash.a": {"bytes": 2**40}}, "arch": "llama"}).encode()),
        }
        for name, kwargs in cases.items():
            with self.subTest(case=name):
                path = TMP / f"broken-{name}.basalt"
                size = self._basalt_pack(path, arch="llama", **kwargs)
                self._basalt_entry_stub(path, {"model": path.name, "spec": 0, "vision": "off"})
                self.assertEqual(L.vram_estimate(path.name, size),
                                 (size // 2**20 + L.VRAM_OVERHEAD_MIB, "size"))
        # truncated file: header promised more bytes than are there
        path = TMP / "broken-truncated.basalt"
        size = self._basalt_pack(path, tensors={"dflash.a": {"bytes": 2**20}})
        Path(path).write_bytes(Path(path).read_bytes()[:100])
        self._basalt_entry_stub(path, {"model": "broken-truncated", "spec": 0, "vision": "off"})
        self.assertEqual(L.vram_estimate("broken-truncated.basalt", size),
                         (size // 2**20 + L.VRAM_OVERHEAD_MIB, "size"))
        # missing file
        self._basalt_entry_stub(TMP / "broken-gone.basalt", {"spec": 0, "vision": "off"})
        self.assertEqual(L.vram_estimate("broken-gone.basalt", 2**30),
                         (1024 + L.VRAM_OVERHEAD_MIB, "size"))

    def test_vram_estimate_basalt_config_wins_and_other_names(self):
        self._basalt_entry_stub(TMP / "x.basalt", {"spec": 0, "vision": "off"})
        self.addCleanup(L.VRAM_ESTIMATES.pop, "cfg.basalt", None)
        L.VRAM_ESTIMATES["cfg.basalt"] = 9000
        self.assertEqual(L.vram_estimate("cfg.basalt", 2**30), (9000, "config"))
        # not a plain .basalt name: unchanged, even with a config entry that would subtract
        self.assertEqual(L.vram_estimate("m.gguf", 2**30),
                         (1024 + L.VRAM_OVERHEAD_MIB, "size"))
        self.assertEqual(L.vram_estimate("dir/m.basalt", 2**30),
                         (1024 + L.VRAM_OVERHEAD_MIB, "size"))

    def test_vram_estimate_basalt_pack_cache(self):
        """The pack file is read once per (path, mtime, size) and again after a change."""
        path = TMP / "cache-parts.basalt"
        size1 = self._basalt_pack(path, tensors={"dflash.d0": {"bytes": 2**20},
                                                 "v.t": {"bytes": 2**20}})
        self._basalt_entry_stub(path, {"spec": 0, "vision": "off"})
        opens = []
        real_open = io.open

        def counting(file, *a, **kw):
            if str(file) == str(path):
                opens.append(1)
            return real_open(file, *a, **kw)

        with unittest.mock.patch("builtins.open", counting):
            est1 = L.vram_estimate("cache-parts.basalt", size1)
            est2 = L.vram_estimate("cache-parts.basalt", size1)
        self.assertEqual(est1, est2)
        self.assertEqual(len(opens), 1)
        size2 = self._basalt_pack(path, tensors={"dflash.d0": {"bytes": 4 * 2**20}})
        with unittest.mock.patch("builtins.open", counting):
            est3 = L.vram_estimate("cache-parts.basalt", size2)
        self.assertEqual(len(opens), 2)   # changed file -> read again
        self.assertEqual(est3[0], (size2 - 4 * 2**20) // 2**20 + L.VRAM_OVERHEAD_MIB)

    def test_basalt_vision_settings_rows(self):
        """30.12.: Basalt vision is always a selection list as the first row; the model file
        decides the choices (image part / none / unreadable). The config value may be a
        string or a GPU number - 0 is a number and means ON."""
        def rows(name, entry, tensors=None, arch="llama", broken=False):
            path = TMP / name
            if broken:
                self._basalt_pack(path, magic=b"XXXXMF")
            else:
                self._basalt_pack(path, tensors=tensors, arch=arch)
            self._basalt_entry_stub(path, entry)
            return L.basalt_model_settings(name)[0]
        imgs = {"w": {"bytes": 2**30}, "v.tower": {"bytes": 2**20}}
        nolo = {"w": {"bytes": 2**30}}
        # image part present: "dynamic" stays an option
        r = rows("vis-off.basalt", {"model": "vis-off.basalt", "vision": "off"}, tensors=imgs)
        self.assertEqual((r["current"], r["options"], r["apply"], r["effect"], r["to"]),
                         ("off", ["dynamic"], True, "images_choice_basalt", None))
        r = rows("vis-dyn.basalt", {"model": "vis-dyn.basalt", "vision": "dynamic"}, tensors=imgs)
        self.assertEqual((r["current"], r["options"]), ("dynamic", ["off"]))
        r = rows("vis-miss.basalt", {"model": "vis-miss.basalt"}, tensors=imgs)
        self.assertEqual((r["current"], r["options"], r["default"], r["apply"]),
                         ("not_set", ["dynamic", "off"], "off", True))
        r = rows("vis-gpu0.basalt", {"model": "vis-gpu0.basalt", "vision": 0}, tensors=imgs)
        self.assertEqual((r["current"], r["options"], r["apply"]), (0, ["dynamic", "off"], True))
        r = rows("vis-cpu.basalt", {"model": "vis-cpu.basalt", "vision": "cpu"}, tensors=imgs)
        self.assertEqual((r["current"], r["options"]), ("cpu", ["dynamic", "off"]))
        # no image part: never "dynamic"
        r = rows("vis-none.basalt", {"model": "vis-none.basalt", "vision": "off"}, tensors=nolo)
        self.assertEqual((r["current"], r["apply"], r["effect"], r["to"]), ("off", False, "no_images", None))
        r = rows("vis-none2.basalt", {"model": "vis-none2.basalt"}, tensors=nolo)
        self.assertEqual((r["current"], r["apply"], r["effect"]), ("off", False, "no_images"))
        r = rows("vis-none-on.basalt", {"model": "vis-none-on.basalt", "vision": "dynamic"}, tensors=nolo)
        self.assertEqual((r["current"], r["options"], r["apply"], r["effect"]),
                         ("dynamic", ["off"], True, "images_choice_basalt"))
        # unreadable file: info only, unless it is on (then only "off")
        r = rows("vis-broken.basalt", {"model": "vis-broken.basalt"}, broken=True)
        self.assertEqual((r["current"], r["apply"], r["effect"]), ("not_set", False, "info_only"))
        r = rows("vis-broken-on.basalt", {"model": "vis-broken-on.basalt", "vision": "dynamic"}, broken=True)
        self.assertEqual((r["current"], r["options"], r["apply"], r["effect"]),
                         ("dynamic", ["off"], True, "images_choice_basalt"))
        # not a plain .basalt name -> unknown, never raises
        self._basalt_entry_stub(TMP / "vis-dir.basalt", {"model": "vis-dir.basalt"})
        r = L.basalt_model_settings("dir/vis-dir.basalt")[0]
        self.assertEqual((r["current"], r["apply"], r["effect"]), ("not_set", False, "info_only"))

    def test_basalt_vision_apply_dynamic(self):
        """30.12.: "dynamic" is written only where the model file has the image part;
        refused otherwise, before anything is written. "off" stays accepted."""
        cfg = TMP / "basalt_config_vision.json"
        cfg.write_text(json.dumps({"models": [{"model": "models/vv.basalt", "alias": "V"},
                                              {"model": "models/plainvv.basalt", "alias": "P"}]}), encoding="utf-8")
        self._basalt_pack(TMP / "vv.basalt", tensors={"w": {"bytes": 2**30}, "v.tower": {"bytes": 2**20}})
        self._basalt_pack(TMP / "plainvv.basalt", tensors={"w": {"bytes": 2**30}})
        saved = (L.basalt_config_files, L.DRY_RUN, L.BASALT_ORIG_FILE, L.BASALT_MODELS)
        self.addCleanup(lambda: (setattr(L, "basalt_config_files", saved[0]),
                                 setattr(L, "DRY_RUN", saved[1]), setattr(L, "BASALT_ORIG_FILE", saved[2]),
                                 setattr(L, "BASALT_MODELS", saved[3])))
        L.basalt_config_files = lambda: [cfg]
        L.DRY_RUN = False
        L.BASALT_MODELS = TMP
        L.BASALT_ORIG_FILE = TMP / "basalt-original-vision.json"
        ent = lambda name: next(m for m in json.loads(cfg.read_text(encoding="utf-8"))["models"]
                                if m["model"].endswith(name))
        # refused without the image part: nothing written, no backup
        r = L.apply_basalt_config_changes("plainvv.basalt", {"vision": "dynamic"})
        self.assertFalse(r["ok"])
        self.assertEqual(L.tr(r["message"], "en"), "Vision dynamic needs a model file with an image part.")
        self.assertNotIn("vision", ent("plainvv.basalt"))
        self.assertFalse(any(p.name.startswith("basalt_config_vision.json.bak-") for p in TMP.iterdir()))
        # other values stay refused
        for bad in ("cpu", "gpu", 1, True, "", None):
            self.assertFalse(L.apply_basalt_config_changes("vv.basalt", {"vision": bad})["ok"], bad)
        self.assertNotIn("vision", ent("vv.basalt"))
        # accepted with the image part, written with a backup
        self.assertTrue(L.apply_basalt_config_changes("vv.basalt", {"vision": "dynamic"})["ok"])
        self.assertEqual(ent("vv.basalt")["vision"], "dynamic")
        self.assertTrue(any(p.name.startswith("basalt_config_vision.json.bak-") for p in TMP.iterdir()))
        # "off" is accepted everywhere, even without the image part
        self.assertTrue(L.apply_basalt_config_changes("plainvv.basalt", {"vision": "off"})["ok"])
        self.assertEqual(ent("plainvv.basalt")["vision"], "off")

    def test_strata_settings_rows(self):
        """30.12.: vision/parallel/kv/mtp are selection lists; the last used value stays in
        the list, "last" marks launch values; every option passes the start-script whitelist."""
        entry = {"id": "x", "family": "qwen", "model": "q2_0"}
        out = {s["key"]: s for s in L.strata_model_settings(entry, launch={})}
        self.assertEqual(out["vision"]["options"], ["on", "off"])
        self.assertEqual(out["parallel"]["options"], [1, 2, 3, 4])
        self.assertEqual(out["kv"]["options"], ["int8", "q4_0"])
        self.assertEqual(out["mtp"]["options"], ["on", "off"])
        for k in ("vision", "parallel", "kv", "mtp"):
            self.assertTrue(out[k]["apply"] and out[k]["to"] is None)
            self.assertEqual(out[k]["current"], "not_set")
            self.assertFalse(out[k]["last"])
        # launch values: shown as current, "last" true; unknown values are shown but not offered
        vals = {"vision": "gpu", "parallel": 3, "kv": "fp16", "mtp": "on", "context": "65536"}
        out = {s["key"]: s for s in L.strata_model_settings(entry, launch=vals)}
        self.assertEqual((out["vision"]["current"], out["vision"]["last"]), ("gpu", True))
        self.assertNotIn("gpu", out["vision"]["options"])
        self.assertEqual((out["parallel"]["current"], out["parallel"]["last"]), (3, True))
        self.assertIn(3, out["parallel"]["options"])
        self.assertEqual((out["kv"]["current"], out["kv"]["last"]), ("fp16", True))
        self.assertNotIn("fp16", out["kv"]["options"])
        self.assertEqual((out["mtp"]["current"], out["mtp"]["last"]), ("on", True))
        self.assertTrue(out["context"]["last"])
        # every offered value is accepted by the start-script whitelist (not "unknown option")
        saved = L.STRATA_START
        self.addCleanup(lambda: setattr(L, "STRATA_START", saved))
        L.STRATA_START = TMP / "strata-fehlt.cmd"
        for k, s in out.items():
            for v in list(s.get("options") or []) + ([s["to"]] if s.get("to") is not None else []):
                r = L._strata_start_script("x", {k: v})
                self.assertNotIn("Unbekannte Strata-Option", r["message"], f"{k}={v}")
                self.assertIn("Nicht gefunden", r["message"])   # whitelist passed, file missing


    def test_history(self):
        L.HIST.clear()
        row = L.hist_sample()
        self.assertEqual(row[1:], [55, 120.5, 40, 4000, 33])
        L.hist_save()
        L.HIST.clear()
        L.hist_load()
        self.assertEqual(len(L.HIST), 1)
        for _ in range(L.hist_max() + 5):
            L.hist_sample()
        self.assertEqual(len(L.HIST), L.hist_max())

    def test_model_compare_review_fixes(self):
        """31.12.: old speed tests appear, notes work for them, a failed write never breaks a start."""
        old = (L.SPEED_FILE.read_bytes() if L.SPEED_FILE.exists() else None,
               L.MODEL_COMPARE_FILE.read_bytes() if L.MODEL_COMPARE_FILE.exists() else None)

        def restore():
            for p, raw in zip((L.SPEED_FILE, L.MODEL_COMPARE_FILE), old):
                p.unlink(missing_ok=True) if raw is None else p.write_bytes(raw)
        self.addCleanup(restore)
        L.DATA_DIR.mkdir(parents=True, exist_ok=True)
        L.MODEL_COMPARE_FILE.unlink(missing_ok=True)
        L.SPEED_FILE.write_text(json.dumps([
            {"at": "a", "engine": "Basalt", "model": "Alt-1", "tok_s": 10, "ttft_ms": 5},
            {"at": "b", "engine": "Basalt", "model": "Alt-1", "tok_s": 20, "ttft_ms": 6, "approx": True}]), encoding="utf-8")
        row = L.model_compare_payload()[0]
        self.assertEqual((row["key"], row["tok_s"], row["ttft_ms"], row["approx"]), ("basalt|Alt-1", 20, 6, True))
        self.assertTrue(L.model_note_set({"key": "basalt|Alt-1", "note": "gut"})["ok"])
        rows = L.model_compare_payload()
        self.assertEqual([(r["note"], r["tok_s"]) for r in rows], [("gut", 20)])
        with unittest.mock.patch.dict(L._ENGINE_START, {"engine": "basalt", "model": "x", "t": 1.0}), \
                unittest.mock.patch.object(L, "_data_dict_write", side_effect=OSError("voll")):
            L.engine_load_record("basalt", "Alt-1")
        html = (Path(L.__file__).parent / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn("if (input === null) return;", html)   # cancel keeps the note

    def test_energy_counts_cpu_and_allowance(self):
        L.LONG.clear()
        self.addCleanup(L.LONG.clear)
        self.addCleanup(setattr, L, "POWER_BASE_W", L.POWER_BASE_W)
        self.addCleanup(L._LONG_PREV.pop, "cpu", None)
        L._LONG_PREV.pop("cpu", None)
        base = int(time.time()) // L.LONG_STEP * L.LONG_STEP - 3 * L.LONG_STEP
        old = [base - L.LONG_STEP, 50, 100, 20, 4000, 30, 50, 100, 20, 5.0, 20]          # stored before this feature
        L.LONG_FILE.write_text(json.dumps({"rows": [old]}), encoding="utf-8")
        L.long_load()
        self.assertEqual(L.LONG[0][9:], [5.0, 20, 0.0, 0.0])
        self.assertEqual((L.energy_payload()["scope"], L.energy_payload()["full_since"]), ("gpu", None))
        L.POWER_BASE_W = 0.0
        L._LONG_PREV["t"] = base - 30
        #  120 W GPU for 4 x 30 s = 4 Wh; CPU total 100.0 -> 100.5 -> reset -> 7.5
        for i, cpu in enumerate((100.0, 100.5, 7.0, 7.5)):
            L.long_add([base + i * 30, 50, 120, 20, 4000, 30], cpu)
        self.assertAlmostEqual(L.LONG[1][9], 4.0)
        self.assertAlmostEqual(L.LONG[1][11], 1.0)            # the reset adds nothing
        self.assertEqual(L.LONG[1][12], 0.0)
        e = L.energy_payload()
        self.assertEqual((e["scope"], e["full_since"], e["d7"]), ("cpu", base, 0.01))
        L.POWER_BASE_W = 60.0
        L.long_add([base + 120, None, None, None, None, 30], None)                       # no GPU, no CPU value
        self.assertAlmostEqual(L.LONG[1][12], 0.5)            # 60 W for 30 s
        L.long_add([base + 120 + 3600, 50, 120, 20, 4000, 30], 900.0)                    # standby: nothing is added
        self.assertEqual((L.LONG[2][9], L.LONG[2][11], L.LONG[2][12]), (0.0, 0.0, 0.0))
        self.assertEqual(L.energy_payload()["scope"], "pc")

    def test_long_history_and_energy(self):
        L.LONG.clear()
        self.addCleanup(L.LONG.clear)
        base = int(time.time()) // L.LONG_STEP * L.LONG_STEP - 2 * L.LONG_STEP
        L._LONG_PREV["t"] = base - 30
        for i, watt in enumerate((100, 200)):
            L.long_add([base + i * 30, 50 + i * 10, watt, 20, 4000, 30])
        self.assertEqual(len(L.LONG), 1)
        row = L.LONG[0]
        self.assertEqual((row[1], row[2], row[6], row[7], row[10]), (55, 150, 60, 200, 2))
        self.assertAlmostEqual(row[9], 300 * 30 / 3600)
        # a long gap (standby) opens a new row and adds no energy; missing GPU values are fine
        L.long_add([base + L.LONG_STEP, 50, 300, 20, 4000, 30])
        L.long_add([base + L.LONG_STEP + 30, None, None, None, None, 40])
        self.assertEqual((len(L.LONG), L.LONG[1][9], L.LONG[1][2], L.LONG[1][5]), (2, 0.0, 300, 35))
        L.long_save()
        L.LONG.clear()
        L.long_load()
        self.assertEqual(len(L.LONG), 2)
        e = L.energy_payload()
        self.assertEqual((e["d7"], e["since"], e["price_ct"]), (0.003, base, None))
        self.assertEqual(len(L.long_payload()["samples"][0]), 13)
        L.LONG_FILE.write_text('{"rows": [1, ["x"], null]}', encoding="utf-8")
        L.long_load()
        self.assertEqual(L.LONG, [])

    def test_limit_alerts(self):
        L._ALERTS.clear()
        self.addCleanup(L._ALERTS.clear)

        def m(ram, temp=50):
            return {"gpu": {"ok": True, "temp_c": temp, "used_mib": 4000, "total_mib": 16000}, "ram": {"pct": ram}}
        L.alerts_check(m(95), 1000)
        self.assertEqual(L.alerts_payload(), [])             # not long enough yet
        L.alerts_check(m(95), 1000 + L.ALERT_HOLD_S)
        self.assertEqual(L.alerts_payload(), [{"key": "ram", "value": 95, "limit": 92}])
        L.alerts_check(m(90), 1100)
        self.assertEqual(len(L.alerts_payload()), 1)         # just below the limit: stays
        L.alerts_check(m(80), 1130)
        self.assertEqual(L.alerts_payload(), [])
        L.alerts_check({"gpu": {"ok": False}, "ram": {}}, 1200)
        self.assertEqual(L.alerts_payload(), [])
        with unittest.mock.patch.dict(L.ALERT_LIMITS, {"ram": 0}):
            L.alerts_check(m(99), 2000)
            L.alerts_check(m(99), 3000)
            self.assertEqual(L.alerts_payload(), [])         # 0 = off

    def test_service_outages(self):
        for d in (L.OUTAGES, L._OUTAGE_PREV, L._SERVICE_ACT):
            d.clear()
            self.addCleanup(d.clear)
        t0 = time.time()
        on, off = {3000: [], 8888: []}, {8888: []}
        L.outages_check(off, t0)                             # first look: off is no outage
        L.outages_check(on, t0 + 60)
        L.outages_check({}, t0 + 90)                         # failed query is ignored
        self.assertEqual(L.OUTAGES, [])
        L.outages_check(off, t0 + 120)
        self.assertEqual([(e["id"], e["up"], e["dash"]) for e in L.OUTAGES], [("owui", None, False)])
        L.outages_check(on, t0 + 300)
        self.assertEqual(L.OUTAGES[0]["up"], int(t0 + 300))
        L.service_act_mark("owui_stop")
        L.outages_check(off, t0 + 60)
        self.assertTrue(L.OUTAGES[1]["dash"])
        L.outages_load()                                     # restart while the service is off
        self.assertEqual(len(L.OUTAGES), 2)
        L.outages_check(on, t0 + 400)
        self.assertEqual(L.OUTAGES[1]["up"], -1)             # came back unseen: end unknown
        self.assertEqual(L.history_payload()["outages"][0]["id"], "owui")

    def test_speed_history(self):
        for i in range(L.SPEED_KEEP + 3):
            L.speed_record({"at": "x", "engine": "Basalt", "model": "m", "tok_s": i, "tokens": 10, "ttft_ms": 5})
        h = L.speed_history()
        self.assertEqual(len(h), L.SPEED_KEEP)
        self.assertEqual(h[-1]["tok_s"], L.SPEED_KEEP + 2)

    def test_basalt_recommendation(self):
        models = [{"file": "a.basalt", "alias": "A", "est_mib": 4000},
                  {"file": "b.basalt", "alias": "B", "est_mib": 9000},
                  {"file": "c.basalt", "alias": "C", "est_mib": 12000}]
        r = L.basalt_recommendation(models, 10000, [{"model": "B", "tok_s": 42.5}])
        self.assertEqual((r["alias"], r["tok_s"]), ("B", 42.5))
        self.assertIsNone(r["held_model"])
        self.assertFalse(L.basalt_recommendation(models, 3000)["fits"])
        self.assertIsNone(L.basalt_recommendation(models, None))
        self.assertIsNone(L.basalt_recommendation([], 10000))
        # the model Basalt currently holds is passed through so the UI can explain it
        r2 = L.basalt_recommendation(models, 3000, held_model="C")
        self.assertFalse(r2["fits"])
        self.assertEqual(r2["held_model"], "C")
        self.assertEqual(L.basalt_recommendation(models, 10000, held_model="C")["held_model"], "C")

    def test_available_vram_and_recommendation(self):
        old_exclusive = L.ENGINE_EXCLUSIVE
        try:
            L.ENGINE_EXCLUSIVE = True
            self.assertEqual(L.available_vram_mib(1000, {"strata_holds": True}, {"strata": 2000}), 3000)
            self.assertEqual(L.available_vram_mib(1000, {"strata_holds": True}, {"strata": None}), 1000)
            self.assertEqual(L.available_vram_mib(1000, {"strata_holds": False}, {"strata": None},
                                                  [{"loaded": ["x"], "vram_mib": 500}]), 1500)
            # 28.12.: switching frees the held Basalt model too; unknown held VRAM -> None (no red)
            self.assertEqual(L.available_vram_mib(1000, {"basalt_holds": True, "strata_holds": True},
                                                  {"basalt": 4000, "strata": 2000}), 7000)
            self.assertEqual(L.available_vram_mib(1000, {"basalt_holds": True}, {"basalt": 4000, "strata": None}), 5000)
            self.assertIsNone(L.available_vram_mib(1000, {"basalt_holds": True}, {"basalt": None}))
            L.ENGINE_EXCLUSIVE = False
            self.assertEqual(L.available_vram_mib(1000, {"strata_holds": True}, {"strata": 2000}), 1000)
            self.assertEqual(L.available_vram_mib(1000, {"basalt_holds": True}, {"basalt": None}), 1000)  # lock off: plain free
        finally:
            L.ENGINE_EXCLUSIVE = old_exclusive
        models = [{"file": "a.basalt", "alias": "A", "est_mib": 4000},
                  {"file": "b.basalt", "alias": "B", "est_mib": 9000}]
        r = L.basalt_recommendation(models, 3000, available_mib=10000)
        self.assertEqual(r["alias"], "B")
        self.assertEqual((r["free_mib"], r["available_mib"]), (3000, 10000))

    def test_basalt_start_suggestions_and_apply(self):
        cfg = TMP / "basalt_config.json"
        cfg.write_text(json.dumps({"models": [{"model": "models/a.basalt", "alias": "A", "vision": "dynamic",
                                              "max-context": 131072, "max-running": 4, "kv": "int8"}]}), encoding="utf-8")
        old_m, old_ev, old_files, old_excl, old_dry = L.metrics, L.engine_vram_mib, L.basalt_config_files, L.ENGINE_EXCLUSIVE, L.DRY_RUN
        old_gh, old_em = L.gpu_holders, L.engines_models
        holders = {"basalt_holds": False, "strata_holds": False}
        try:
            L.metrics = lambda lang="de": {"gpu": {"ok": True, "total_mib": 16303, "used_mib": 15000}}
            L.engine_vram_mib = lambda: {"basalt": None, "strata": None}
            L.basalt_config_files = lambda: [cfg]
            L.gpu_holders = lambda: dict(holders)
            L.engines_models = lambda: []
            L.ENGINE_EXCLUSIVE = True
            L.DRY_RUN = False
            s = L.basalt_start_suggestions("a.basalt", 20000)
            self.assertEqual([x["key"] for x in s["suggestions"]], ["vision", "max-context", "max-running"])
            self.assertIsNone(L.basalt_start_suggestions("a.basalt", 1000))
            # 28.12.: switching frees the held Basalt VRAM too; unknown amount -> no suggestions
            holders["basalt_holds"] = True
            self.assertIsNone(L.basalt_start_suggestions("a.basalt", 20000))          # basalt VRAM unknown
            L.engine_vram_mib = lambda: {"basalt": 4000, "strata": None}
            self.assertIsNone(L.basalt_start_suggestions("a.basalt", 5000))           # 1303 + 4000 = 5303 fits
            self.assertEqual([x["key"] for x in L.basalt_start_suggestions("a.basalt", 6000)["suggestions"]],
                             ["vision", "max-context", "max-running"])
            holders["basalt_holds"] = False
            # 28.12.: booleans must not pass as numbers
            self.assertFalse(L.apply_basalt_config_changes("a.basalt", {"max-running": True})["ok"])
            self.assertFalse(L.apply_basalt_config_changes("a.basalt", {"max-context": True})["ok"])
            self.assertFalse(L.apply_basalt_config_changes("a.basalt", {"kv": "nvfp4"})["ok"])
            r = L.apply_basalt_config_changes("a.basalt", {"vision": "off", "max-context": 32768, "max-running": 1})
            self.assertTrue(r["ok"])
            self.assertEqual(json.loads(cfg.read_text(encoding="utf-8"))["models"][0]["vision"], "off")
            self.assertTrue(any(p.name.startswith("basalt_config.json.bak-") for p in TMP.iterdir()))
        finally:
            L.metrics, L.engine_vram_mib, L.basalt_config_files, L.ENGINE_EXCLUSIVE, L.DRY_RUN = old_m, old_ev, old_files, old_excl, old_dry
            L.gpu_holders, L.engines_models = old_gh, old_em

    def test_strata_settings_without_start_script(self):
        """28.12.: without a configured start script the levers would be silently ignored at
        start, so strata_settings_for shows them info-only (apply False)."""
        entry = {"id": "x", "family": "qwen", "model": "q2_0", "context": "128k"}
        saved = L.STRATA_START
        self.addCleanup(lambda: setattr(L, "STRATA_START", saved))
        L.STRATA_START = None
        out = L.strata_settings_for(entry, launch={})
        self.assertTrue(out)
        self.assertTrue(all(s["apply"] is False for s in out))
        L.STRATA_START = Path("C:/strata.cmd")
        out2 = L.strata_settings_for(entry, launch={})
        self.assertTrue(any(s["apply"] for s in out2))   # the context lever is tickable again

    def test_model_settings(self):
        cfg = TMP / "basalt_config.json"
        cfg.write_text(json.dumps({"models": [{"model": "models/a.basalt", "alias": "A", "vision": "dynamic",
                                              "max-context": 131072, "max-running": 4, "kv": "int8", "spec": 4}]}), encoding="utf-8")
        old = L.basalt_config_files
        try:
            L.basalt_config_files = lambda: [cfg]
            s = L.basalt_model_settings("a.basalt")
            self.assertEqual([x["key"] for x in s], ["vision", "max-context", "max-running", "reasoning-effort", "idle-unload", "kv", "spec"])
            self.assertEqual([x["apply"] for x in s], [True, True, True, True, True, False, False])
            self.assertEqual((s[3]["current"], s[3]["options"]), ("not_set", ["none", "low", "high", "max"]))
            self.assertEqual((s[4]["current"], s[4]["options"]), ("off", [900, 1800, 3600, 7200]))
        finally:
            L.basalt_config_files = old
        ss = L.strata_model_settings({"id": "x", "family": "qwen", "model": "q2_0", "context": "128k"},
                                     launch={})
        self.assertEqual([x["key"] for x in ss], ["context", "vision", "parallel", "kv", "mtp"])
        self.assertEqual(ss[0]["to"], "32k")
        self.assertEqual(ss[1]["current"], "not_set")  # no assumed default
        # actual launch values win over assumed defaults
        d = TMP / "launch"; d.mkdir(exist_ok=True)
        (d / "ultra-128k.json").write_text(json.dumps({"family": "nemochonk", "model_name": "nemochonk-ultra",
            "args": ["--ctx", "131072", "--parallel", "1", "--kv", "auto", "--vision-mode", "cpu"], "mtp": False}),
            encoding="utf-8")
        old = L.STRATA_LAUNCH
        try:
            L.STRATA_LAUNCH = d
            vals = L._strata_launch_values({"family": "nemochonk", "model": "Ultra"})
            self.assertEqual(vals["context"], "131072")
            self.assertEqual(vals["vision"], "cpu")
            got = {x["key"]: x for x in L.strata_model_settings({"id": "u", "family": "nemochonk", "model": "Ultra"}, vals)}
            self.assertEqual(got["context"]["current"], "128k")
            # 30.12.: every row is a selection list (apply True); the launch values carry "last"
            self.assertTrue(all(got[k]["apply"] and got[k]["last"] for k in ("vision", "parallel", "kv", "mtp")))
            self.assertEqual((got["parallel"]["current"], got["parallel"]["options"]), (1, [1, 2, 3, 4]))
            self.assertEqual(got["kv"]["current"], "auto")        # 'auto' is shown, not guessed
            self.assertNotIn("auto", got["kv"]["options"])
            self.assertEqual((got["vision"]["current"], got["vision"]["options"]), ("cpu", ["on", "off"]))
            self.assertEqual(got["mtp"]["current"], "off")
        finally:
            L.STRATA_LAUNCH = old

    def test_basalt_reasoning_effort(self):
        cfg = TMP / "basalt_effort.json"
        cfg.write_text(json.dumps({"models": [{"model": "models/Mistral-5-x.basalt"}, {"model": "models/Qwen-x.basalt"}]}),
                       encoding="utf-8")
        saved = (L.basalt_config_files, L.BASALT_ORIG_FILE, L.DRY_RUN)
        self.addCleanup(lambda: (setattr(L, "basalt_config_files", saved[0]),
                                 setattr(L, "BASALT_ORIG_FILE", saved[1]), setattr(L, "DRY_RUN", saved[2])))
        L.basalt_config_files = lambda: [cfg]
        L.BASALT_ORIG_FILE = TMP / "basalt-original-effort.json"
        L.DRY_RUN = False
        entries = lambda: json.loads(cfg.read_text(encoding="utf-8"))["models"]
        key = "reasoning-effort"
        # Mistral always thinks: "none" is neither offered nor accepted
        for bad in ("none", "x", "", 1, True, None, ["low"]):
            r = L.apply_basalt_config_changes("Mistral-5-x.basalt", {key: bad})
            self.assertFalse(r["ok"], bad)
            self.assertEqual(L.tr(r["message"], "en"), "Unknown thinking level.")
        self.assertTrue(L.apply_basalt_config_changes("Mistral-5-x.basalt", {key: "low"})["ok"])
        self.assertEqual(entries()[0][key], "low")
        self.assertNotIn(key, entries()[1])
        s = {x["key"]: x for x in L.basalt_model_settings("Mistral-5-x.basalt")}[key]
        self.assertEqual((s["current"], s["options"], s["default"]), ("low", ["high", "max"], "high"))
        self.assertEqual(L.basalt_effort_default("Qwen4-35B-A3B-NVFP4.basalt"), "high")
        self.assertIsNone(L.basalt_effort_default("Unknown.basalt"))      # never guess
        self.assertTrue(L.apply_basalt_config_changes("Qwen-x.basalt", {key: "none"})["ok"])
        self.assertTrue(L.act_basalt_reset("Mistral-5-x.basalt")["ok"])      # was not set -> key is gone again
        self.assertNotIn(key, entries()[0])
        self.assertEqual(entries()[1][key], "none")

    def test_basalt_idle_unload(self):
        """31.12.: "Bei Inaktivitaet entladen" writes idle-unload in seconds; "off" removes
        the key; a value outside the choices stays visible and survives other changes."""
        cfg = TMP / "basalt_idle.json"
        cfg.write_text(json.dumps({"models": [{"model": "models/i.basalt", "idle-unload": 1200,
                                               "max-context": 32768},
                                              {"model": "models/j.basalt"}]}), encoding="utf-8")
        saved = (L.basalt_config_files, L.BASALT_ORIG_FILE, L.DRY_RUN)
        self.addCleanup(lambda: (setattr(L, "basalt_config_files", saved[0]),
                                 setattr(L, "BASALT_ORIG_FILE", saved[1]), setattr(L, "DRY_RUN", saved[2])))
        L.basalt_config_files = lambda: [cfg]
        L.BASALT_ORIG_FILE = TMP / "basalt-original-idle.json"
        L.DRY_RUN = False
        entries = lambda: json.loads(cfg.read_text(encoding="utf-8"))["models"]
        key = "idle-unload"
        html = (Path(L.__file__).parent / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn('return nf(n / 60, n % 60 ? 1 : 0) + " min";', html)   # seconds are shown as minutes
        # an unlisted existing value is shown as the current value, not offered as a choice
        s = {x["key"]: x for x in L.basalt_model_settings("i.basalt")}[key]
        self.assertEqual((s["current"], s["options"]), (1200, ["off", 900, 1800, 3600, 7200]))
        # invalid values are rejected with a translated message and the file stays unchanged
        for bad in (True, "x", "", 0, 1200, 900.0, None, ["off"], -900):
            r = L.apply_basalt_config_changes("i.basalt", {key: bad})
            self.assertFalse(r["ok"], bad)
            self.assertEqual(L.tr(r["message"], "en"), "idle-unload must be off, 900, 1800, 3600 or 7200.")
        self.assertEqual(entries()[0][key], 1200)
        # each choice writes the right value; "off" removes the key again
        for v in L.BASALT_IDLE_UNLOAD:
            self.assertTrue(L.apply_basalt_config_changes("i.basalt", {key: v})["ok"])
            self.assertEqual(entries()[0][key], v)
        self.assertTrue(L.apply_basalt_config_changes("i.basalt", {key: "off"})["ok"])
        self.assertNotIn(key, entries()[0])
        # other keys and other model entries stay untouched
        self.assertEqual(entries()[0]["max-context"], 32768)
        self.assertNotIn(key, entries()[1])
        # not set means off, and "off" is not offered again then
        s = {x["key"]: x for x in L.basalt_model_settings("j.basalt")}[key]
        self.assertEqual((s["current"], s["options"]), ("off", [900, 1800, 3600, 7200]))
        # reset restores "was not set" (j) and the previous number 1200 (i, first value wins)
        self.assertTrue(L.apply_basalt_config_changes("j.basalt", {key: 1800})["ok"])
        self.assertTrue(L.act_basalt_reset("j.basalt")["ok"])
        self.assertNotIn(key, entries()[1])
        self.assertTrue(L.act_basalt_reset("i.basalt")["ok"])
        self.assertEqual(entries()[0][key], 1200)

    def test_basalt_originals_and_reset(self):
        cfg = TMP / "basalt_reset.json"
        cfg.write_text(json.dumps({"models": [{"model": "models/r.basalt", "vision": "dynamic",
                                              "max-context": 131072}]}), encoding="utf-8")
        saved = (L.basalt_config_files, L.BASALT_ORIG_FILE, L.DRY_RUN)
        self.addCleanup(lambda: (setattr(L, "basalt_config_files", saved[0]),
                                 setattr(L, "BASALT_ORIG_FILE", saved[1]), setattr(L, "DRY_RUN", saved[2])))
        L.basalt_config_files = lambda: [cfg]
        L.BASALT_ORIG_FILE = TMP / "basalt-original-test.json"
        L.DRY_RUN = False
        entry = lambda: json.loads(cfg.read_text(encoding="utf-8"))["models"][0]
        self.assertFalse(L.act_basalt_reset("r.basalt")["ok"])
        self.assertTrue(L.apply_basalt_config_changes("r.basalt", {"max-context": 65536, "vision": "off"})["ok"])
        self.assertTrue(L.apply_basalt_config_changes("r.basalt", {"max-context": 32768})["ok"])
        self.assertEqual({c["key"]: c["original"] for c in L.basalt_reset_values("r.basalt")},
                         {"vision": "dynamic", "max-context": 131072})   # the first value wins
        self.assertTrue(L.act_basalt_reset("r.basalt")["ok"])
        self.assertEqual((entry()["vision"], entry()["max-context"]), ("dynamic", 131072))
        self.assertEqual(L.basalt_reset_values("r.basalt"), [])
        self.assertFalse(L.role_allows("family", "basalt_reset"))

    def test_basalt_config_entry_pref_ordering(self):
        """28.12.: when several configs list one model, the file the Basalt start script
        actually reads wins over the stale default (_basalt_config_pref): a specific file
        whose '-' tokens all occur in the model file name comes first, of those the one
        with the most tokens wins, basalt_config.json is only the fallback."""
        d = Path(tempfile.mkdtemp(prefix="locaidash-cfgpref-", dir=str(TMP)))
        model = "qwen4-35b-a3b.basalt"

        def write(name, ctx):
            p = d / name
            p.write_text(json.dumps({"models": [{"model": "models/" + model, "alias": "Q",
                                                 "max-context": ctx}]}), encoding="utf-8")
            return p

        default = write("basalt_config.json", 4096)
        specific = write("basalt_config.qwen4.json", 8192)
        mistral = write("basalt_config.mistral-qwen4.json", 16384)
        longer = write("basalt_config.qwen4-35b.json", 32768)
        saved = L.basalt_config_files
        self.addCleanup(lambda: setattr(L, "basalt_config_files", saved))
        # the default is listed first, exactly like basalt_config_files() does
        L.basalt_config_files = lambda: [default, specific, mistral, longer]
        # qwen4-35b (2 matching tokens) beats qwen4 (1 token) and the stale default
        self.assertEqual(L.basalt_config_entry(model)[0], longer)
        # without the 2-token file: qwen4 beats mistral-qwen4 ("mistral" is not in the
        # model name, so that file drops behind the matching ones) and the default
        L.basalt_config_files = lambda: [default, specific, mistral]
        self.assertEqual(L.basalt_config_entry(model)[0], specific)
        # only the default lists this model (the specific one lists another) -> default
        (d / "basalt_config.json").write_text(json.dumps({"models": [
            {"model": "models/gemma-4b.basalt", "alias": "G", "max-context": 4096}]}), encoding="utf-8")
        L.basalt_config_files = lambda: [default, specific]
        path, entry = L.basalt_config_entry("gemma-4b.basalt")
        self.assertEqual(path, default)
        self.assertEqual(entry["max-context"], 4096)

    def test_basalt_config_change_and_context_use_specific_file(self):
        """28.12.: lever changes and the context size follow the same order: they land in /
        are read from the specific file the start script uses, not the stale default that
        happens to be listed first."""
        d = Path(tempfile.mkdtemp(prefix="locaidash-cfgspec-", dir=str(TMP)))
        model = "qwen4-35b-a3b.basalt"
        default = d / "basalt_config.json"
        specific = d / "basalt_config.qwen4.json"
        for p, ctx, mr in ((default, 4096, 4), (specific, 8192, 2)):
            p.write_text(json.dumps({"models": [{"model": "models/" + model, "alias": "Q",
                                                 "max-context": ctx, "max-running": mr}]}), encoding="utf-8")
        saved = (L.basalt_config_files, L.DRY_RUN, L.BASALT_ORIG_FILE)
        self.addCleanup(lambda: (setattr(L, "basalt_config_files", saved[0]),
                                 setattr(L, "DRY_RUN", saved[1]), setattr(L, "BASALT_ORIG_FILE", saved[2])))
        L.basalt_config_files = lambda: [default, specific]
        L.DRY_RUN = False
        L.BASALT_ORIG_FILE = d / "orig-test.json"
        # context size: the specific file wins over the stale default entry
        self.assertEqual(L.basalt_context("Q"), 8192)
        # the change lands in the specific file; the default stays untouched
        r = L.apply_basalt_config_changes(model, {"max-context": 16384})
        self.assertTrue(r["ok"], r)
        self.assertEqual(json.loads(specific.read_text(encoding="utf-8"))["models"][0]["max-context"], 16384)
        self.assertEqual(json.loads(default.read_text(encoding="utf-8"))["models"][0]["max-context"], 4096)
        self.assertTrue(any(p.name.startswith("basalt_config.qwen4.json.bak-") for p in d.iterdir()))
        self.assertFalse(any(p.name.startswith("basalt_config.json.bak-") for p in d.iterdir()))

    def test_basalt_measured_vram(self):
        saved = L.BASALT_VRAM_FILE
        self.addCleanup(lambda: setattr(L, "BASALT_VRAM_FILE", saved))
        L.BASALT_VRAM_FILE = TMP / "basalt-vram-test.json"
        L.basalt_vram_remember("a.basalt", 1000, 1100)      # noise
        L.basalt_vram_remember("b.basalt", None, 9000)
        L.basalt_vram_remember("c.basalt", 1000, 15000)
        self.assertEqual(L._data_dict(L.BASALT_VRAM_FILE), {"c.basalt": 14000})

    def test_strata_model_file_values(self):
        # Strata\install\strata-*.json holds the configured values; a real launch file
        # (rebuilt at every launch) wins, saved choices only fill gaps.
        d = TMP / "strata-install"; d.mkdir(exist_ok=True)
        (d / "strata-iq3_s.json").write_text(json.dumps({
            "model_name": "qwen3.8-flash-next-iq3_s",
            "args": ["--pack", "p", "--max-context", "131072", "--kv", "int8",
                     "--mtp", "mtp-rt", "--vision", "--vram-reserve-mib", "1536"]}), encoding="utf-8")
        (d / "strata-glimmer-gsq-rco-iq3_s.json").write_text(json.dumps({
            "model_name": "glimmer-gsq-rco-iq3_s",
            "args": ["--max-context", "65536", "--kv", "fp16"]}), encoding="utf-8")
        ld = TMP / "strata-launch-mfv"; ld.mkdir(exist_ok=True)
        q = {"family": "qwen", "model": "IQ3_S"}
        old_l, old_i = L.STRATA_LAUNCH, L.STRATA_LOG_DIR
        try:
            L.STRATA_LOG_DIR = d
            L.STRATA_LAUNCH = TMP / "strata-launch-mfv-empty"
            L.STRATA_LAUNCH.mkdir(exist_ok=True)
            # no launch file: the configured model file supplies the values
            vals = L._strata_launch_values(q)
            self.assertEqual((vals["context"], vals["kv"], vals["mtp"], vals["vision"]),
                             ("131072", "int8", "on", "on"))
            # a same-sized name from another family must not match
            self.assertEqual(L._strata_model_file_values(q)["context"], "131072")
            g = L._strata_model_file_values({"family": "glimmer", "model": "GSQ-RCO-IQ3_S"})
            self.assertEqual((g["context"], g["kv"]), ("65536", "fp16"))
            # a real launch file wins over the model file; gaps stay filled from it
            (ld / "iq3_s-128k.json").write_text(json.dumps(
                {"family": "qwen", "model_name": "qwen3.8-flash-next-iq3_s",
                 "args": ["--ctx", "32768", "--kv", "q4_0"]}), encoding="utf-8")
            L.STRATA_LAUNCH = ld
            vals = L._strata_launch_values(q)
            self.assertEqual((vals["context"], vals["kv"]), ("32768", "q4_0"))
            self.assertEqual(vals["mtp"], "on")
            # "ran before" stays tied to real launch files, not to the model file
            self.assertTrue(L._strata_launch_file_values(q))
            L.STRATA_LAUNCH = TMP / "strata-launch-mfv-empty"
            self.assertFalse(L._strata_launch_file_values(q))
            self.assertTrue(L._strata_launch_values(q))   # values still come from the model file
        finally:
            L.STRATA_LAUNCH, L.STRATA_LOG_DIR = old_l, old_i

    def test_strata_effort_options(self):
        # 29.12.: strata launch --effort is offered only for the families whose template
        # supports it (Qwen4, Hy4.1-Flash, NemoChonk, Muse Glimmer); everyone else gets ().
        self.assertEqual(L.STRATA_EFFORTS, ("off", "low", "high", "xhigh"))
        for fam in ("qwen4", "Qwen4-35B-A3B", "hy4", "Hy4.1-Flash", "nemochonk",
                    "NemoChonk", "glimmer", "muse-glimmer", "Muse-Glimmer"):
            self.assertEqual(L.strata_effort_options({"family": fam}), L.STRATA_EFFORTS, fam)
        self.assertEqual(L.strata_effort_options({"family": "qwen"}), ())   # Qwen3.8: no --effort
        self.assertEqual(L.strata_effort_options({"family": ""}), ())
        self.assertEqual(L.strata_effort_options({}), ())

    def test_strata_effort_values(self):
        # 29.12.: the top-level "effort" in launch and install files is read (lower case);
        # null, unknown and non-string values are ignored; the launch file still wins.
        d = TMP / "strata-install-eff"; d.mkdir(exist_ok=True)
        (d / "strata-q4.json").write_text(json.dumps(
            {"model_name": "qwen4-35b", "family": "qwen4", "effort": "Low"}), encoding="utf-8")
        ld = TMP / "strata-launch-eff"; ld.mkdir(exist_ok=True)
        lf = ld / "q4-1.json"
        q = {"family": "qwen4", "model": "35B"}
        old_l, old_i = L.STRATA_LAUNCH, L.STRATA_LOG_DIR
        try:
            L.STRATA_LOG_DIR = d
            L.STRATA_LAUNCH = TMP / "strata-launch-eff-empty"; L.STRATA_LAUNCH.mkdir(exist_ok=True)
            self.assertEqual(L._strata_model_file_values(q).get("effort"), "low")
            self.assertNotIn("effort", L._strata_launch_file_values(q))   # no launch file yet
            L.STRATA_LAUNCH = ld
            for bad in (None, "turbo", 5):        # null, unknown and non-string stay out
                lf.write_text(json.dumps({"family": "qwen4", "model_name": "qwen4-35b",
                                          "effort": bad}), encoding="utf-8")
                self.assertNotIn("effort", L._strata_launch_file_values(q))
            lf.write_text(json.dumps({"family": "qwen4", "model_name": "qwen4-35b",
                                      "effort": "XHIGH"}), encoding="utf-8")
            self.assertEqual(L._strata_launch_file_values(q)["effort"], "xhigh")
            self.assertEqual(L._strata_launch_values(q)["effort"], "xhigh")   # launch wins over install
            lf.write_text(json.dumps({"family": "qwen4", "model_name": "qwen4-35b"}), encoding="utf-8")
            self.assertEqual(L._strata_launch_values(q)["effort"], "low")    # install fills the gap
        finally:
            L.STRATA_LAUNCH, L.STRATA_LOG_DIR = old_l, old_i

    def test_strata_launch_file_without_family(self):
        """Strata writes no "family" into the launch file of Qwen4: the full model name decides."""
        ld = TMP / "strata-launch-nofam"
        ld.mkdir(exist_ok=True)
        self.addCleanup(setattr, L, "STRATA_LAUNCH", L.STRATA_LAUNCH)
        L.STRATA_LAUNCH = ld

        def put(**j):
            (ld / "a.json").write_text(json.dumps({"args": ["--kv", "int8", "x"], "effort": "low", **j}), encoding="utf-8")

        q4 = {"family": "qwen4-35b-a3b", "model": "UD-Q6_K_XL"}
        put(model_name="qwen4-35b-a3b-ud-q6_k_xl")
        self.assertEqual(L._strata_launch_file_values(q4), {"kv": "int8", "effort": "low"})
        self.assertEqual(L._strata_launch_file_values({"family": "glimmer", "model": "UD-Q6_K_XL"}), {})
        self.assertEqual(L._strata_launch_file_values({"family": "qwen", "model": "UD-Q6_K_XL"}), {})
        put(model_name="qwen3.8-flash-next-iq3_s")
        self.assertTrue(L._strata_launch_file_values({"family": "qwen", "model": "IQ3_S"}))
        self.assertEqual(L._strata_launch_file_values({"family": "qwen4-35b-a3b", "model": "IQ3_S"}), {})
        put(model_name="ud-q6_k_xl")                       # only the size: too vague without a family
        self.assertEqual(L._strata_launch_file_values(q4), {})
        put(model_name="qwen4-35b-a3b-ud-q6_k_xl", family="glimmer")   # a named family still decides
        self.assertEqual(L._strata_launch_file_values(q4), {})

    def test_strata_effort_settings_entry(self):
        # 29.12.: supported families get the Thinking entry last (default high, one-time
        # flag); unsupported families get nothing; without a start script it stays info-only.
        q4 = {"id": "q", "family": "Qwen4", "model": "35B", "context": ""}
        s = L.strata_model_settings(q4, launch={})
        self.assertEqual([x["key"] for x in s],
                         ["context", "vision", "parallel", "kv", "mtp", "reasoning-effort"])
        e = s[-1]
        self.assertEqual((e["current"], e["to"], e["apply"], e["default"], e["effect"]),
                         ("not_set", None, True, "high", "effort_choice"))
        self.assertEqual(e["options"], ["off", "low", "high", "xhigh"])
        e2 = L.strata_model_settings(q4, launch={"effort": "high"})[-1]
        self.assertEqual((e2["current"], e2["options"]), ("high", ["off", "low", "high", "xhigh"]))
        # Strata flags are one-time: the last used value must stay selectable, or the
        # remembered choice is lost at the next start
        c2 = L.strata_model_settings(q4, launch={"context": "65536"})[0]
        self.assertEqual((c2["current"], c2["to"], c2["options"]), ("64k", "32k", ["32k", "64k", "128k"]))
        no = L.strata_model_settings({"id": "x", "family": "qwen", "model": "q2_0"}, launch={})
        self.assertEqual([x["key"] for x in no][-1], "mtp")   # Qwen3.8: no Thinking entry
        saved = L.STRATA_START
        self.addCleanup(lambda: setattr(L, "STRATA_START", saved))
        L.STRATA_START = None
        self.assertFalse(L.strata_settings_for(q4, launch={})[-1]["apply"])

    def test_strata_model_est(self):
        # Hybrid (27.12.): single-file models (--model) are estimated from file size + overhead,
        # packs (--pack) have no single file to measure and stay neutral (None), and an explicit
        # config override (strata_models[].est_mib) always wins.
        d = TMP / "strata-install-est"; d.mkdir(exist_ok=True)
        model_file = TMP / "strata-est-model.gguf"
        model_file.write_bytes(b"x" * (3 * 2**20))   # exactly 3 MiB
        (d / "strata-glimmer-x.json").write_text(json.dumps(
            {"model_name": "glimmer-x", "args": ["--model", str(model_file), "--ctx", "4096"]}), encoding="utf-8")
        (d / "strata-pack-x.json").write_text(json.dumps(
            {"model_name": "pack-x", "args": ["--pack", str(TMP / "no-such-pack"), "--ctx", "4096"]}), encoding="utf-8")
        old_i = L.STRATA_LOG_DIR
        try:
            L.STRATA_LOG_DIR = d
            glim = {"family": "glimmer", "model": "X"}
            pack = {"family": "pack", "model": "X"}
            # single file -> size + overhead, source "size"
            self.assertEqual(L._strata_model_est(glim), (3 + L.VRAM_OVERHEAD_MIB, "size"))
            # pack -> no reliable signal, stays neutral
            self.assertEqual(L._strata_model_est(pack), (None, None))
            # config override wins (also for packs)
            self.assertEqual(L._strata_model_est(dict(pack, est_mib=8000)), (8000, "config"))
            # artifact kinds drive the decision
            self.assertEqual(L._strata_model_artifact(glim), (str(model_file), "file"))
            self.assertEqual(L._strata_model_artifact(pack)[1], "pack")
        finally:
            L.STRATA_LOG_DIR = old_i

    def test_basalt_start_passes_settings_to_act_basalt(self):
        # 28.12.: _basalt_start no longer writes the config itself - act_basalt applies the
        # checked levers right before the real start, so a refused start changes nothing.
        old_dry, old_act = L.DRY_RUN, L.act_basalt
        seen = {}
        try:
            L.DRY_RUN = False
            def fake_act(kind, model_file, config_changes=None):
                seen.update(kind=kind, model=model_file, changes=config_changes)
                return {"ok": True, "message": "started"}
            L.act_basalt = fake_act
            r = L._basalt_start({"model": "a.basalt", "config_apply": {"vision": "off"}})
            self.assertTrue(r["ok"])
            self.assertEqual(seen, {"kind": "start", "model": "a.basalt", "changes": {"vision": "off"}})
            r = L._basalt_start({"model": "a.basalt"})                 # no levers -> nothing to pass
            self.assertIsNone(seen["changes"])
            r = L._basalt_start({"config_apply": {"vision": "off"}})   # no model -> no levers
            self.assertIsNone(seen["changes"])
        finally:
            L.DRY_RUN, L.act_basalt = old_dry, old_act

    def test_speed_kinds_and_record(self):
        self.assertEqual(tuple(L.SPEED_KINDS), ("text", "chat", "json", "prefill"))
        L.speed_record({"at": "x", "engine": "Basalt", "model": "m", "kind": "json", "tok_s": 1, "tokens": 2, "ttft_ms": 3})
        self.assertEqual(L.speed_history()[-1]["kind"], "json")

    def test_backup(self):
        self.assertEqual(L.parse_backup_text("  Dauer: 10.5 Minuten\n  nichts fehlgeschlagen.\n\nFEHLER:\n"),
                         {"errors": 0, "minutes": "10.5"})
        self.assertEqual(L.parse_backup_text("  2 Fehler, siehe oben")["errors"], 2)
        self.assertIsNone(L.parse_backup_text("abgebrochen")["errors"])
        snap = TMP / "bk" / "2026-12-04_20-56"
        snap.mkdir(parents=True)
        (snap / "protokoll-2026-12-04_20-56.txt").write_text("nichts fehlgeschlagen.", encoding="utf-8")
        s = L.backup_last_snapshot()
        self.assertEqual((s["at"], s["errors"]), ("2026-12-04 20:56", 0))
        r = L.run_action("backup", {}, "test")
        self.assertTrue(r.get("dry_run"))
        self.assertIn("-NonInteractive", r["plan"][0])

    def test_backup_progress_parse(self):
        """28.12.: backup progress from the running run's log: the LAST well-formed
        '##P|done|total|label' line of the last 64 KB becomes the progress dict. Broken lines are
        ignored, total 0 -> None, done is capped to total, pct stays 0..99, the label is cut to
        80 chars and minutes counts whole minutes since the run started. The log name comes from
        the state file only and must be a plain file name; reading never raises."""
        saved_log = L.LOG_DIR
        try:
            d = TMP / "bkprog"
            d.mkdir(parents=True, exist_ok=True)
            L.LOG_DIR = d
            log = d / "backup-test.log"
            started = (datetime.now() - timedelta(minutes=12, seconds=30)).strftime("%d.%m.%Y %H:%M:%S")
            st = {"running": True, "pid": 1, "started": started, "log": "backup-test.log"}
            # no log file at all -> None
            self.assertIsNone(L.backup_progress(st))
            # last well-formed line wins; broken lines ignored; \r\n and a lone \r are handled;
            # a umlaut label survives decoding with errors="replace"
            log.write_bytes(("##P|100|200|start\r\n"
                             "keine Progress-Zeile\n"
                             "##P|6442450944|15279394816|projekte\r"
                             "##P|kaputt|Zeile\n"
                             "##P|50|300|   Modell  \n").encode("utf-8"))
            p = L.backup_progress(st)
            self.assertEqual((p["done"], p["total"], p["pct"]), (50, 300, 16))   # 50*100//300 = 16
            self.assertEqual(p["label"], "Modell")                               # stripped
            self.assertEqual(p["minutes"], 12)
            # done capped to total; pct never reaches 100
            log.write_text("##P|999|100|x\n##P|100|100|fertig\n", encoding="utf-8")
            p = L.backup_progress(st)
            self.assertEqual((p["done"], p["pct"]), (100, 99))
            # total 0 -> None
            log.write_text("##P|10|0|x\n", encoding="utf-8")
            self.assertIsNone(L.backup_progress(st))
            # label cut to 80 chars
            log.write_text("##P|1|2|" + "L" * 120 + "\n", encoding="utf-8")
            self.assertEqual(len(L.backup_progress(st)["label"]), 80)
            # only the last 64 KB are read: a progress line far before the tail is not found ...
            log.write_text("##P|1|2|alt\n" + "x" * 70000 + "\n", encoding="utf-8")
            self.assertIsNone(L.backup_progress(st))
            # ... but a line inside the tail is found in a big log
            log.write_text("y" * 70000 + "\n##P|7|10|heute\n", encoding="utf-8")
            self.assertEqual(L.backup_progress(st)["label"], "heute")
            # the log name comes from the state file only: no path characters, nothing exotic
            for bad in ("../evil.log", "sub/backup.log", "sub\\backup.log", "", None, 5):
                self.assertIsNone(L.backup_progress(dict(st, log=bad)))
            # broken start time -> minutes 0, no raise
            log.write_text("##P|5|10|x\n", encoding="utf-8")
            self.assertEqual(L.backup_progress(dict(st, started="kaputt"))["minutes"], 0)
            self.assertEqual(L.backup_progress(dict(st, started=None))["minutes"], 0)
        finally:
            L.LOG_DIR = saved_log

    def test_backup_status_progress(self):
        """backup_status: "progress" carries the parsed dict only while the backup runs and the
        log has a well-formed ##P line; scripts without such lines and finished runs get null."""
        saved = (L.LOG_DIR, L.processes, L.backup_state_load)
        try:
            d = TMP / "bkprog2"
            d.mkdir(parents=True, exist_ok=True)
            L.LOG_DIR = d
            (d / "backup-run.log").write_text("##P|43|100|projekte\n", encoding="utf-8")
            st = {"running": True, "pid": 4242,
                  "started": (datetime.now() - timedelta(minutes=3)).strftime("%d.%m.%Y %H:%M:%S"),
                  "log": "backup-run.log"}
            L.processes = lambda: [{"ProcessId": 4242}]
            L.backup_state_load = lambda: dict(st)
            s = L.backup_status()
            self.assertTrue(s["running"])
            self.assertEqual(s["progress"]["pct"], 43)
            # a script without ##P lines -> progress null, the rest as before
            L.backup_state_load = lambda: dict(st, log="ohne-progress.log")
            self.assertIsNone(L.backup_status()["progress"])
            # not running -> null even with a good log
            L.processes = lambda: []
            self.assertIsNone(L.backup_status()["progress"])
        finally:
            L.LOG_DIR, L.processes, L.backup_state_load = saved

    def test_backup_items_parse_and_filter(self):
        """Selectable backup (backup.selectable): "-Liste" output is parsed defensively - the last
        JSON line with an "items" list wins, only well-formed items survive, anything unusable -> None."""
        import subprocess as _sp
        saved = L.subprocess.run
        good1 = {"id": "config", "group": "System", "label": "Konfiguration", "bytes": 1024, "default": True}
        good2 = {"id": "basalt:qwen.basalt", "group": "Modelle", "label": "Qwen", "bytes": 0, "default": False}
        long_label = {"id": "projekte", "group": "Projekte", "label": "x" * 200, "bytes": 7, "default": True}
        bad = [
            {"id": "../evil", "group": "x", "label": "x", "bytes": 1, "default": True},        # id not allowed
            {"id": "basalt:" + "x" * 200, "group": "x", "label": "x", "bytes": 1, "default": True},  # id too long
            {"id": "tools", "group": "x", "label": 5, "bytes": 1, "default": True},            # label not str
            {"id": "tools", "group": "x", "label": "x", "bytes": True, "default": True},      # bytes bool
            {"id": "tools", "group": "x", "label": "x", "bytes": -1, "default": True},         # bytes negative
            {"id": "tools", "group": "x", "label": "x", "bytes": 1, "default": "ja"},          # default not bool
            "kein Objekt",                                                                     # not a dict
        ]
        payload = {"items": [good1] + bad + [good2, long_label], "free_bytes": 123456}
        text = "Starte Liste...\n" + json.dumps({"foo": 1}) + "\n" + json.dumps(payload) + "\nFertig.\n"
        try:
            def fake_run(cmd, **kw):
                self.assertEqual(cmd[-1], "-Liste")                       # only the listing, never a backup
                self.assertTrue(kw.get("capture_output"))
                self.assertEqual(kw.get("timeout"), 180)
                self.assertEqual(kw.get("stdin"), _sp.DEVNULL)
                return _sp.CompletedProcess(cmd, 0, stdout=text.encode("utf-8"), stderr=b"")
            L.subprocess.run = fake_run
            r = L.backup_items()
            self.assertEqual([it["id"] for it in r["items"]], ["config", "basalt:qwen.basalt", "projekte"])
            self.assertEqual(r["items"][2]["label"], "x" * 120)            # label cut to 120
            self.assertEqual(r["free_bytes"], 123456)
            # failure -> None: no JSON line at all, timeout, unusable free_bytes stays None
            L.subprocess.run = lambda cmd, **kw: _sp.CompletedProcess(cmd, 1, stdout=b"keine JSON-Zeile\n", stderr=b"")
            self.assertIsNone(L.backup_items())
            def fake_run_timeout(cmd, **kw):
                raise _sp.TimeoutExpired(cmd, 180)
            L.subprocess.run = fake_run_timeout
            self.assertIsNone(L.backup_items())
            L.subprocess.run = lambda cmd, **kw: _sp.CompletedProcess(
                cmd, 0, stdout=json.dumps({"items": [], "free_bytes": None}).encode("utf-8"), stderr=b"")
            self.assertEqual(L.backup_items(), {"items": [], "free_bytes": None})
            L.subprocess.run = lambda cmd, **kw: _sp.CompletedProcess(
                cmd, 0, stdout=json.dumps({"items": [], "free_bytes": "viel"}).encode("utf-8"), stderr=b"")
            self.assertIsNone(L.backup_items()["free_bytes"])
            # a JSON line without an "items" list does not count: an earlier valid line wins
            L.subprocess.run = lambda cmd, **kw: _sp.CompletedProcess(
                cmd, 0, stdout=(json.dumps(payload) + "\n" + json.dumps({"foo": 1})).encode("utf-8"), stderr=b"")
            self.assertEqual([it["id"] for it in L.backup_items()["items"]],
                             ["config", "basalt:qwen.basalt", "projekte"])
        finally:
            L.subprocess.run = saved

    def test_backup_items_shared(self):
        """The optional "shared" list (files another item also uses) passes through only with
        well-formed entries: k a non-empty str of at most 300 chars, b an int >= 0 and not bool,
        at most 200 entries per item; when no entry survives the key is omitted."""
        import subprocess as _sp
        saved = L.subprocess.run
        good = [{"k": "models\\models\\shared.gguf", "b": 49 * 1024 ** 3}, {"k": "x" * 300, "b": 0}]
        bad = [
            {"k": "", "b": 1},                # k empty
            {"k": "x" * 301, "b": 1},         # k too long
            {"k": 5, "b": 1},                 # k not str
            {"k": "a", "b": True},            # b bool
            {"k": "a", "b": -1},              # b negative
            {"k": "a", "b": 1.5},             # b not int
            {"k": "a"},                       # b missing
            "kein Objekt",                    # not a dict
        ]
        items = [
            {"id": "strata:q4a", "group": "Modelle", "label": "A", "bytes": 10, "default": False,
             "shared": good + bad},
            {"id": "strata:q4b", "group": "Modelle", "label": "B", "bytes": 10, "default": False,
             "shared": bad},                  # only invalid entries -> key omitted
            {"id": "config", "group": "System", "label": "C", "bytes": 1, "default": True},
            {"id": "tools", "group": "System", "label": "D", "bytes": 1, "default": True,
             "shared": "kein Liste"},         # not a list -> key omitted
            {"id": "strata:cap", "group": "Modelle", "label": "E", "bytes": 1, "default": False,
             "shared": [{"k": "k%d" % i, "b": i} for i in range(250)]},
        ]
        try:
            L.subprocess.run = lambda cmd, **kw: _sp.CompletedProcess(
                cmd, 0, stdout=json.dumps({"items": items, "free_bytes": None}).encode("utf-8"), stderr=b"")
            by_id = {it["id"]: it for it in L.backup_items()["items"]}
            self.assertEqual(by_id["strata:q4a"]["shared"], good)
            self.assertNotIn("shared", by_id["strata:q4b"])
            self.assertNotIn("shared", by_id["config"])
            self.assertNotIn("shared", by_id["tools"])
            self.assertEqual(len(by_id["strata:cap"]["shared"]), 200)
            self.assertEqual(by_id["strata:cap"]["shared"][-1], {"k": "k199", "b": 199})
        finally:
            L.subprocess.run = saved

    def test_backup_item_id_projekt_folder(self):
        """28.12.: the script now lists one "projekt:<folder>" item per project instead of the
        single id "projekte". Folder names may hold non-ASCII letters (umlauts) but never a
        comma, slash, backslash or quote; the plain "projekte" id stays valid."""
        ok = ["projekte", "projekt:Bücher", "projekt:Meine Dokumente", "projekt:Café",
              "projekt:a.b_c-d e", "projekt:" + "x" * 150]
        bad = ["projekt:", "projekt:" + "x" * 151, "projekt:a,b", "projekt:a/b",
               "projekt:a\\b", 'projekt:a"b', "projekt:a'b", "projekten", "xprojekt:y"]
        for i in ok:
            self.assertTrue(L._BACKUP_ITEM_ID_RE.match(i), i)
        for i in bad:
            self.assertIsNone(L._BACKUP_ITEM_ID_RE.match(i), i)
        # backup_items() keeps the well-formed project and filters the forbidden-id one out
        import subprocess as _sp
        saved = L.subprocess.run
        try:
            items = [{"id": "projekt:Bücher", "group": "projekte", "label": "Bücher",
                      "bytes": 5, "default": True},
                     {"id": "projekt:a,b", "group": "projekte", "label": "x",
                      "bytes": 1, "default": True}]
            L.subprocess.run = lambda cmd, **kw: _sp.CompletedProcess(
                cmd, 0, stdout=json.dumps({"items": items, "free_bytes": None}).encode("utf-8"),
                stderr=b"")
            self.assertEqual([it["id"] for it in L.backup_items()["items"]], ["projekt:Bücher"])
        finally:
            L.subprocess.run = saved

    def test_backup_selectable_act(self):
        """Selectable backup in act_backup: with backup.selectable on and a "backup_items" list the
        ids are checked against the script's "-Liste" answer and passed as -Auswahl id1,id2; the
        dry run shows that command. Empty, non-string or unknown ids are refused without starting
        anything. With selectable off the body key is ignored (old behaviour)."""
        saved = (L.BACKUP_SELECTABLE, L.DRY_RUN, L.backup_items)
        try:
            self.assertTrue(L.DRY_RUN)
            L.BACKUP_SELECTABLE = True
            L.backup_items = lambda: {"items": [{"id": "config"}, {"id": "projekte"}], "free_bytes": None}
            r = L.act_backup({"backup_items": ["config", "projekte"]})
            self.assertTrue(r.get("dry_run"))
            self.assertIn("-Auswahl", r["plan"][0])
            self.assertIn("config,projekte", r["plan"][0])
            # refused, nothing started: empty list, non-string, unknown id
            for body in ({"backup_items": []}, {"backup_items": [5]}, {"backup_items": ["config", "gibts_nicht"]}):
                r = L.act_backup(body)
                self.assertFalse(r["ok"], body)
            # the script's list could not be read -> also refused
            L.backup_items = lambda: None
            r = L.act_backup({"backup_items": ["config"]})
            self.assertFalse(r["ok"])
            self.assertIn("keine gueltige Liste", r["message"])
            # selectable off: backup_items ignored, command as before (no -Auswahl)
            L.BACKUP_SELECTABLE = False
            r = L.act_backup({"backup_items": ["config"]})
            self.assertTrue(r.get("dry_run"))
            self.assertNotIn("-Auswahl", r["plan"][0])
            # the refusal messages have English translations
            self.assertEqual(L.tr("Die Sicherungs-Auswahl ist leer.", "en"), "The backup selection is empty.")
            self.assertEqual(L.tr("Ungueltige Sicherungs-Auswahl.", "en"), "Invalid backup selection.")
            self.assertEqual(L.tr("Unbekannte Sicherungs-Auswahl.", "en"), "Unknown backup selection.")
        finally:
            L.BACKUP_SELECTABLE, L.DRY_RUN, L.backup_items = saved

    def test_backup_restore_cmd_and_modes(self):
        """28.12.: backup_restore opens the configured restore script in a new console window:
        correct command line (no -NonInteractive: the script is interactive), -Echt only for the
        real mode, unknown modes and a missing script are refused, dry run plans instead of
        starting, and the entry is invisible without a configured script."""
        saved = {k: getattr(L, k) for k in ("RESTORE_SCRIPT", "DRY_RUN")}
        try:
            # not configured (the test config has no backup.restore_script) -> refused + invisible
            self.assertFalse(L.backup_status()["restore_configured"])
            r = L.act_backup_restore({"mode": "dry"})
            self.assertFalse(r["ok"])
            self.assertEqual(L.tr(r["message"], "en"), "Restore script not configured or not found.")
            L.RESTORE_SCRIPT = TMP / "backup.ps1"   # exists in the test setup
            L.DRY_RUN = True
            self.assertTrue(L.backup_status()["restore_configured"])
            # dry run: plan only, nothing started; no -Echt, no -NonInteractive (interactive script)
            r = L.act_backup_restore({"mode": "dry"})
            self.assertTrue(r.get("dry_run"), r)
            cmd = r["plan"][0]
            self.assertIn("-File", cmd)
            self.assertIn(str(TMP / "backup.ps1"), cmd)
            self.assertNotIn("-Echt", cmd)
            self.assertNotIn("-NonInteractive", cmd)
            # real mode: -Echt appended
            r = L.act_backup_restore({"mode": "echt"})
            self.assertIn("-Echt", r["plan"][0])
            # unknown / missing mode -> refused, nothing started
            for body in ({"mode": "gal", "x": 1}, {"mode": 5}, {}, None):
                r = L.act_backup_restore(body)
                self.assertFalse(r["ok"], body)
            self.assertEqual(L.tr("Unbekannter Modus.", "en"), "Unknown mode.")
        finally:
            for k, v in saved.items():
                setattr(L, k, v)

    def test_backup_restore_spawns_new_console(self):
        """28.12.: the real start opens the script like _pc_spawn: powershell.exe -NoProfile
        -ExecutionPolicy Bypass -File <script> [-Echt], own visible console (CREATE_NEW_CONSOLE),
        cwd = the script's folder, no output capture, no waiting."""
        saved = {k: getattr(L, k) for k in ("RESTORE_SCRIPT", "DRY_RUN")}
        calls = []
        real_popen = L.subprocess.Popen
        try:
            (TMP / "restore-test.ps1").write_text("# test", encoding="utf-8")
            L.RESTORE_SCRIPT = TMP / "restore-test.ps1"
            L.DRY_RUN = False

            class FakeProc:
                pid = 4242

            def fake_popen(cmd, **kw):
                calls.append((list(cmd), kw))
                return FakeProc()

            L.subprocess.Popen = fake_popen
            r = L.act_backup_restore({"mode": "echt"})
            self.assertTrue(r["ok"], r)
            cmd, kw = calls[-1]
            self.assertEqual(cmd[:6], ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                       str(TMP / "restore-test.ps1")])
            self.assertEqual(cmd[6:], ["-Echt"])
            self.assertEqual(kw.get("creationflags"), L.NEW_CONSOLE)
            self.assertEqual(kw.get("cwd"), str(TMP))
            self.assertNotIn("stdout", kw)          # no capture: the window itself is the interface
            self.assertNotIn("stderr", kw)
            self.assertIn("4242", r["message"])
            r = L.act_backup_restore({"mode": "dry"})
            cmd, kw = calls[-1]
            self.assertEqual(len(cmd), 6)           # dry: no -Echt
        finally:
            L.subprocess.Popen = real_popen
            for k, v in saved.items():
                setattr(L, k, v)

    def test_backup_snapshot_failed_and_age(self):
        from datetime import datetime, timedelta
        base = TMP / "bk-snap-failed-age"
        old_dir = L.BACKUP_DIR
        try:
            # "failed": non-empty lines after the last "FEHLER:" line, at most 5, each at most 200 chars
            d1 = base / "c1" / datetime.now().strftime("%Y-%m-%d_%H-%M")
            d1.mkdir(parents=True)
            (d1 / "protokoll-x.txt").write_text(
                "2 Fehler, siehe oben\n\nFEHLER:\n" + "x" * 250 + "\nFehler 2\n\nFehler 3\nFehler 4\nFehler 5\nFehler 6\nFehler 7\n",
                encoding="utf-8")
            L.BACKUP_DIR = d1.parent
            s = L.backup_last_snapshot()
            self.assertEqual(s["errors"], 2)
            self.assertEqual(s["failed"], ["x" * 200, "Fehler 2", "Fehler 3", "Fehler 4", "Fehler 5"])
            self.assertEqual(s["age_days"], 0)
            # The last "FEHLER:" section wins; age_days comes from the folder name
            d2 = base / "c2" / (datetime.now() - timedelta(days=9, hours=1)).strftime("%Y-%m-%d_%H-%M")
            d2.mkdir(parents=True)
            (d2 / "protokoll-x.txt").write_text("FEHLER:\nAlter Fehler\nFEHLER:\nNeuer Fehler\n", encoding="utf-8")
            L.BACKUP_DIR = d2.parent
            s = L.backup_last_snapshot()
            self.assertEqual(s["failed"], ["Neuer Fehler"])
            self.assertEqual(s["age_days"], 9)
            # No "FEHLER:" section -> []; a future snapshot is clamped to 0
            d3 = base / "c3" / (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d_%H-%M")
            d3.mkdir(parents=True)
            (d3 / "protokoll-x.txt").write_text("nichts fehlgeschlagen.\n\nFEHLER:\n", encoding="utf-8")
            L.BACKUP_DIR = d3.parent
            s = L.backup_last_snapshot()
            self.assertEqual(s["errors"], 0)
            self.assertEqual(s["failed"], [])
            self.assertEqual(s["age_days"], 0)
        finally:
            L.BACKUP_DIR = old_dir

    def test_qr(self):
        g = L.qr_matrix("https://my-pc.lan:8097/pair?invite=" + "A" * 22)
        self.assertEqual(len(g), 33)  # version 4
        self.assertTrue(L.qr_svg("hello").startswith("<svg"))
        with self.assertRaises(ValueError):
            L.qr_matrix("x" * 400)

    def test_invites(self):
        tok, left = L.invite_current()
        self.assertGreater(left, 500)
        self.assertEqual(L.invite_current()[0], tok)
        self.assertTrue(L.invite_consume(tok))
        self.assertFalse(L.invite_consume(tok))          # single use
        self.assertNotEqual(L.invite_current()[0], tok)
        self.assertFalse(L.invite_consume("nope"))
        self.assertEqual(L.pair_host(), "my-pc.lan")

    def test_basalt_env_path(self):
        seen = {}
        sp, old_env = L.spawn_watched, dict(os.environ)
        L.spawn_watched = lambda cmd, cwd, log, env=None: seen.update(env=env, cmd=cmd) or 1
        try:
            os.environ.pop("PATH", None)
            os.environ["Path"] = "C:\\Windows"          # how Windows names it
            L.start_basalt_server("m.basalt")
            cmd1 = seen["cmd"]
            (TMP / "basalt").mkdir(exist_ok=True); L.BASALT_CONFIG.write_text("{}", encoding="utf-8")
            L.start_basalt_server("m.basalt")
            self.assertIn("--config", seen["cmd"]); self.assertNotIn("--model", seen["cmd"])   # Basalt 0.6: no --model with --config
            L.BASALT_CONFIG.unlink()
            self.assertIn("--model", cmd1)
        finally:
            L.spawn_watched = sp
            os.environ.clear(); os.environ.update(old_env)
        keys = [k for k in seen["env"] if k.upper() == "PATH"]
        self.assertEqual(len(keys), 1, keys)                  # one PATH key only
        self.assertTrue(seen["env"][keys[0]].endswith(";C:\\Windows"))
        self.assertTrue(seen["env"][keys[0]].startswith(str(L.BASALT_CUDA)))

    def test_start_basalt_server_uses_configured_port(self):
        # Der Start muss den konfigurierten Basalt-Port an basalt.exe weitergeben (als String),
        # nicht starr 8080. spawn_watched ist ein Stub: es startet wirklich nichts.
        seen = {}
        saved = {k: getattr(L, k) for k in ("spawn_watched", "BASALT_LAST_LOG")}
        old_port = L.PORTS["basalt"]
        L.spawn_watched = lambda cmd, cwd, log, env=None: seen.update(cmd=cmd) or 1
        try:
            L.PORTS["basalt"] = 18080
            L.BASALT_LAST_LOG = ["test.log"]
            L.start_basalt_server("m.basalt")
        finally:
            for k, v in saved.items():
                setattr(L, k, v)
            L.PORTS["basalt"] = old_port
        cmd = seen["cmd"]
        self.assertEqual(cmd[cmd.index("--port") + 1], "18080")

    def test_sources(self):
        self.assertFalse(L.sources_set_state({"order": ["basalt"], "enabled": {}})["ok"])
        order = ["opencode", "basalt", "strata", "owui", "searxng"]
        r = L.sources_set_state({"order": order, "enabled": {"searxng": False}})
        self.assertTrue(r["ok"], r)
        cfg = json.loads((TMP / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["sources"], {"order": order, "disabled": ["searxng"]})
        self.assertTrue(list(TMP.glob("config.json.bak-*")))
        self.assertFalse(L.source_enabled(L.action_source("searxng_restart")))
        self.assertFalse(L.source_enabled(L.action_source("searxng_start")))
        self.assertTrue(L.source_enabled(L.action_source("opencode_pc_start")))
        self.assertTrue(L.source_enabled(L.action_source("power_shutdown")))
        self.assertEqual((L.action_source("searxng_start"), L.action_source("opencode_pc_start")), ("searxng", "opencode"))
        # strict validation, no commands
        self.assertFalse(L.sources_edit({"id": "owui", "fields": {"command": "calc.exe"}})["ok"])
        self.assertFalse(L.sources_edit({"id": "owui", "fields": {"port": "3000; calc"}})["ok"])
        self.assertFalse(L.sources_edit({"id": "owui", "fields": {"port": 70000}})["ok"])
        self.assertFalse(L.sources_edit({"id": "owui", "fields": {"owui_dir": str(TMP / "missing")}})["ok"])
        self.assertFalse(L.sources_edit({"id": "owui", "fields": {"owui_dir": "relative\\dir"}})["ok"])
        self.assertFalse(L.sources_edit({"id": "evil", "fields": {}})["ok"])
        r = L.sources_edit({"id": "owui", "fields": {"owui_dir": str(TMP), "port": "3001"}})
        self.assertTrue(r["ok"], r)
        cfg = json.loads((TMP / "config.json").read_text(encoding="utf-8"))
        self.assertEqual((cfg["paths"]["owui_dir"], cfg["ports"]["owui"]), (str(TMP), 3001))
        self.assertEqual(cfg["password_file"], CFG["password_file"])   # rest of the file untouched

    def test_ui_hide(self):
        # strict validation against the fixed tab list (19.12.: steuerung/chat/history)
        self.assertFalse(L.ui_set_hide({"hide": ["evil"]})["ok"])
        self.assertFalse(L.ui_set_hide({"hide": "history"})["ok"])
        self.assertFalse(L.ui_set_hide({})["ok"])
        # valid: normalized to the fixed order, written to config.json, state and BOOT updated
        r = L.ui_set_hide({"hide": ["history", "steuerung", "history"]})
        self.assertTrue(r["ok"], r)
        self.assertEqual(L.UI_HIDE, ["steuerung", "history"])
        cfg = json.loads((TMP / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["ui"]["hide"], ["steuerung", "history"])
        self.assertIn('"ui_hide": ["steuerung", "history"]', L.main_page("n", "c", True, "127.0.0.1"))
        self.assertIn('"ui_hide": ["steuerung", "history"]', json.dumps(L.sources_payload(False)))
        # old tab names (engines/services, merged into "steuerung" on 19.12.) stay accepted
        self.assertEqual(L.UI_HIDE_ALIAS, {"engines": "steuerung", "services": "steuerung"})
        r = L.ui_set_hide({"hide": ["engines", "services"]})
        self.assertTrue(r["ok"], r)
        self.assertEqual(L.UI_HIDE, ["steuerung"])
        cfg = json.loads((TMP / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["ui"]["hide"], ["steuerung"])
        # the settings page has the "Bereiche" card with the three areas
        s = L.settings_page("de", "n", "c", True)
        self.assertIn('id="hidebox"', s)
        for k in ("set_hide_steuerung", "set_hide_chat", "set_hide_history"):
            self.assertIn(k, s)
        # the home page hides hidden tabs via BOOT.ui_hide (old names mapped); all hidden -> only the hero
        home = L.main_page("n", "c", True, "127.0.0.1")
        self.assertIn("new Set((BOOT.ui_hide", home)
        self.assertIn('if (!VISIBLE.length) document.querySelectorAll(".pane").forEach(p => p.hidden = true);', home)
        # empty list clears everything again
        self.assertTrue(L.ui_set_hide({"hide": []})["ok"])
        self.assertEqual(L.UI_HIDE, [])




    def test_settings_version_and_commit(self):
        from unittest import mock

        with mock.patch.object(L.subprocess, "run", side_effect=[
                mock.Mock(returncode=0, stdout="v1.2.3\n"),
                mock.Mock(returncode=0, stdout="abc123\n")]) as run:
            info = L.git_version_info()
        self.assertEqual(info, {"version": "v1.2.3", "commit": "abc123"})
        self.assertEqual(run.call_args_list[0].args[0][:2], ["git", "describe"])
        self.assertEqual(run.call_args_list[1].args[0], ["git", "rev-parse", "HEAD"])

        with mock.patch.object(L, "git_version_info", return_value=info):
            page = L.settings_page("de", "n", "c", True)
        self.assertIn('id="version-info"', page)
        self.assertIn("v1.2.3", page)
        self.assertIn("abc123", page)

        with mock.patch.object(L, "git_version_info", return_value={"version": "", "commit": ""}):
            page = L.settings_page("en", "n", "c", True)
        self.assertIn("unknown", page)
        with mock.patch.object(L.subprocess, "run", side_effect=OSError("no git")):
            self.assertEqual(L.git_version_info(), {"version": "", "commit": ""})

    def test_settings_sections(self):
        """The sources page is grouped into five collapsible sections (29.12.); only the
        layout changed, every id, the save request and the permission rules stay."""
        sec_ids = ["sec-engines", "sec-services", "sec-tiles", "sec-updates", "sec-view"]
        for lang, titles in (("de", ("KI-Engines", "Dienste", "Eigene Kacheln", "Updates und Version", "Ansicht")),
                             ("en", ("AI engines", "Services", "Custom tiles", "Updates and version", "View"))):
            s = L.settings_page(lang, "n", "c", True)
            pos = [s.index('id="%s"' % i) for i in sec_ids]
            self.assertEqual(pos, sorted(pos), lang)          # the five sections in order
            for i, title in zip(sec_ids, titles):
                self.assertIn('<details class="sec" id="%s"' % i, s)
                self.assertIn("<h2>%s</h2>" % title, s)
            self.assertIn('<details class="sec" id="sec-engines" open>', s)
            for i in sec_ids[1:]:
                self.assertNotIn('<details class="sec" id="%s" open>' % i, s)
            # every important id exactly once; the three lists replace the old single #list
            for eid in ("excl", "updChk", "updBasaltChk", "version-info", "hidebox", "msg",
                        "addf", "tilef", "sugg", "list-engines", "list-services", "list-tiles"):
                self.assertEqual(s.count('id="%s"' % eid), 1, (lang, eid))
            self.assertNotIn('id="list"', s)
            self.assertIn("aib_src_sec", s)                   # open/closed state per section
            # save button and message sit together in the sticky save bar
            self.assertIn("position:sticky", s)
            bar = s[s.index('class="savebar"'):s.index('class="btn" href="/"')]
            self.assertNotIn('id="save"', s)      # checkboxes and arrows save at once
            self.assertIn('id="msg" role="status"', bar)
            # saving still sends order and enabled of ALL sources in one request
            self.assertIn("post('/api/sources/state',b)", s)
            # no unreplaced None or {placeholder} left in the static HTML (style/script removed)
            static = re.sub(r"<style>.*?</style>", "", s, flags=re.S)
            static = re.sub(r"<script.*?</script>", "", static, flags=re.S)
            self.assertNotIn("None", static)
            self.assertNotRegex(static, r"\{[A-Za-z_]+\}")
        # not local: no add forms or suggestions, but the local-only hint stays above
        s = L.settings_page("de", "n", "c", False)
        self.assertNotIn('id="addf"', s)
        self.assertNotIn('id="tilef"', s)
        self.assertNotIn('id="sugg"', s)
        self.assertIn(L.T["de"]["set_local_only"], s)
        self.assertLess(s.index(L.T["de"]["set_local_only"]), s.index('id="sec-engines"'))
        self.assertIn('<details class="sec" id="sec-engines" open>', s)

    def test_settings_src_group_move(self):
        """srcGroup/srcMove (pure helpers in the page script): arrows move a source only
        inside its own group; D.sources stays the one global order array."""
        node = shutil.which("node")
        if node is None:
            self.skipTest("node not available")
        import subprocess
        page = L.settings_page("de", "n", "c", True)
        js = page[page.index("function srcGroup"):page.index("function msg(")]
        harness = js + r"""
function ids(l){return l.map(function(s){return s.id;}).join(",");}
var base=[{id:"t1",tile:true},{id:"basalt"},{id:"owui"},{id:"e1",custom:true},{id:"strata"},{id:"searxng"},{id:"t2",tile:true},{id:"opencode"}];
if(srcGroup({id:"t1",tile:true})!=="tiles")throw new Error("tile -> tiles");
if(srcGroup({id:"basalt"})!=="engines")throw new Error("basalt -> engines");
if(srcGroup({id:"strata"})!=="engines")throw new Error("strata -> engines");
if(srcGroup({id:"e1",custom:true})!=="engines")throw new Error("custom -> engines");
if(srcGroup({id:"owui"})!=="services")throw new Error("owui -> services");
// moving within a group swaps with the next/previous source OF THE SAME GROUP;
// the other groups keep their relative order (owui <-> searxng)
if(ids(srcMove(base,2,1))!=="t1,basalt,e1,strata,searxng,owui,t2,opencode")
  throw new Error("down within group: "+ids(srcMove(base,2,1)));
if(ids(srcMove(base,5,-1))!=="t1,basalt,searxng,owui,e1,strata,t2,opencode")
  throw new Error("up within group: "+ids(srcMove(base,5,-1)));
// first/last entry of a group does not move and returns the same array
if(srcMove(base,1,-1)!==base)throw new Error("first engine must not move");
if(srcMove(base,4,1)!==base)throw new Error("last engine must not move");
if(srcMove(base,0,-1)!==base)throw new Error("first tile must not move");
if(srcMove(base,6,1)!==base)throw new Error("last tile must not move");
// no entry is lost: same length, same ids (order inside every group may change)
var r=srcMove(base,2,1);
if(r.length!==base.length)throw new Error("length changed");
function key(l){return l.map(function(s){return s.id;}).sort().join(",");}
if(key(r)!==key(base))throw new Error("entries lost");
// the source objects are shared, so unsaved checkbox changes (s.enabled) survive
var obj = r[3];
obj.enabled = false;
if (!base.some(function(s){return s === obj && s.enabled === false;}))throw new Error("objects must be shared");
console.log("ok");
"""
        p = TMP / "src-move-test.js"
        p.write_text(harness, encoding="utf-8")
        r = subprocess.run([node, str(p)], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ok", r.stdout)

    def test_own_ips_and_pair_hint(self):
        self.assertTrue(L.ip_is_own("127.0.0.1"))
        self.assertTrue(L.ip_is_own("::1"))
        real = L.own_ips
        L.own_ips = lambda: {"192.168.1.10"}
        try:
            self.assertTrue(L.ip_is_own("192.168.1.10"))
            self.assertFalse(L.ip_is_own("192.168.1.11"))
            html = L.pair_page("de", "n", "csrf-token-value", True)
            self.assertIn("127.0.0.1:8097", html)
            self.assertIn("brauchst du keinen Code", html)
            self.assertIn("http://127.0.0.1:8097", html)
            en = L.pair_page("en", "n", "csrf-token-value", True)
            self.assertIn("you don't need a code", en)
            self.assertNotIn("brauchst du keinen Code", L.pair_page("de", "n", "c", False))
        finally:
            L.own_ips = real

    def test_home_checkbox_and_sources_toggle(self):
        html = L.main_page("n", "csrf", True, "127.0.0.1", "admin")
        self.assertIn('id="exLock"', html)
        self.assertIn("Mehrere Engines gleichzeitig erlauben", html)
        self.assertIn("set_ex_off_c", html)
        fam = L.main_page("n", "csrf", False, "192.168.1.20", "family")
        self.assertIn('id="exLock"', fam)
        self.assertIn('"role": "family"', fam)
        src_remote = L.settings_page("de", "n", "csrf", False)
        # exclusive checkbox must stay enabled for an admin on the phone; other edits stay local-only
        self.assertNotIn('id="excl" disabled', src_remote.replace(">", " "))
        self.assertIn('id="excl"', src_remote)

    def test_ca_link_on_home_visible_to_family(self):
        """Paired devices skip /pair, so the cert download must live on the dashboard for every role."""
        for role, local, host in (("admin", True, "127.0.0.1"), ("family", False, "192.168.1.20")):
            html = L.main_page("n", "csrf", local, host, role)
            self.assertIn('href="/ca.crt"', html, role)
            self.assertIn('id="caDl"', html, role)
            self.assertIn("Zertifikat herunterladen", html, role)
            # 19.12.: the install hint lives on the pair/devices pages now;
            # the dashboard only carries the download (menu item under "Geräte")
            # the cert block and its section are not admin-only; logs still are
            self.assertNotIn('id="sec-logs" data-admin', html)
            self.assertNotIn('id="caDl" data-admin', html)
            self.assertIn('id="logBox" data-admin="1"', html)
            # Sperre-Anzeige lebt seit 16.12. unter Engines (nicht admin-only); lastAction entfaellt
            self.assertIn('id="lockBar"', html)
            self.assertNotIn('id="lockBar" data-admin', html)
            self.assertIn('<details class="lock" id="lockBar" hidden><summary>', html)   # foldable, closed at first

    def test_width_and_size_controls(self):
        """31.12.: width and size of the dashboard, stored per device, also used by the other pages."""
        html = L.main_page("n", "csrf", True, "127.0.0.1", "admin")
        for x in ('id="sizeGrip"', 'body[data-width="custom"] .app', 'body[data-height="custom"] .rail',
                  'data-height-set="normal"', 'data-height-set="full"', 'body[data-height="full"] .rail',
                  'data-width-set="normal"', 'data-width-set="wide"', 'data-width-set="full"',
                  'id="zoomOut"', 'id="zoomVal"', 'id="zoomIn"', 'localStorage.getItem("aib_zoom")'):
            self.assertIn(x, html)
        for page in (html, L.settings_page("de", "n", "c", True)):
            self.assertIn("aib_width", page)
            self.assertIn('body[data-width="full"]', page)
            self.assertIn("window.innerWidth", page)          # limit: the menu stays reachable on a phone
        css = re.sub(r"/\*.*?\*/", "", html[html.index("<style"):html.index("</style>")], flags=re.S)
        for m in re.finditer(r"\d+d?v[hw]\b", css):           # viewport units do not shrink with zoom
            self.assertEqual(css[m.end():m.end() + 13], " / var(--z,1)", css[m.start() - 40:m.end() + 20])

    def test_home_uses_four_tabs(self):
        """19.12./31.12. layout: tabs (Steuerung, Chat, OpenCode, Benchmark, Verlauf+Protokoll) next to the left
        rail. Engines + Dienste merged into "steuerung"; the system block lives in the rail."""
        html = L.main_page("n", "csrf", True, "127.0.0.1", "admin")
        self.assertIn('class="tabs"', html)
        self.assertEqual(L.UI_TABS, ("steuerung", "chat", "opencode", "benchmark", "history"))
        self.assertIn("const TABS = " + json.dumps(list(L.UI_TABS)) + ";", html)   # same list on both sides
        for tab in L.UI_TABS:
            self.assertIn('data-tab="%s"' % tab, html, tab)
            self.assertIn('id="pane-%s"' % tab, html, tab)
        # the old four-tab names are gone from the tab row
        self.assertNotIn('data-tab="engines"', html)
        self.assertNotIn('data-tab="services"', html)
        self.assertNotIn('data-tab="overview"', html)
        self.assertNotIn('data-tab="logs"', html)
        # the last used tab is remembered; logs load lazily with the history tab
        self.assertIn('localStorage.setItem("aib_tab", id)', html)
        self.assertIn('if (id === "history" && !logsData) loadLogs();', html)
        # no accordion leftovers
        self.assertNotIn("details.sec", html)
        self.assertNotIn("aib_open_", html)
        # Protokoll box lives inside the merged history pane
        hist = html[html.index('id="pane-history"'):html.index('id="foot"')]
        self.assertIn('id="logBox" data-admin="1"', hist)
        # 31.12.: speed test and model comparison live on their own tab
        bench = html[html.index('id="pane-benchmark"'):html.index('id="pane-history"')]
        for x in ("gSpeed", "speedKind", "speedBtn", "spList", "mcBody"):
            self.assertIn('id="%s"' % x, bench, x)
            self.assertEqual(html.count('id="%s"' % x), 1, x)
        self.assertIn('id="outList"', hist)
        # 19.12.: certificate download moved into the gear menu (Topse),
        # as a plain menu item under "Geräte"
        self.assertNotIn('id="caDl"', hist)
        menu_start = html.index('id="gearMenu"')
        menu = html[menu_start:html.index('<script nonce=', menu_start)]
        self.assertIn('id="caDl"', menu)
        self.assertIn('href="/ca.crt"', menu)
        # 19.12.: the system block (AI Full Stop first) lives in the left rail
        # and stays visible on every tab (Topse 19.12.: the block must not
        # disappear on chat/history). 19.12. (2.): the block header folds it
        # (state per device, aib_sys_fold) and the backup moved into the gear
        # menu under the certificate item (Topse: "nur noch in den
        # Einstellungen")
        rail = html[html.index('id="rail"'):html.index("</aside>")]
        self.assertIn('id="railSys"', rail)
        self.assertIn('class="fs"', rail)
        self.assertNotIn('id="bkCard"', rail)
        self.assertIn('id="sysHead"', rail)
        self.assertIn('id="sysBody"', rail)
        self.assertIn('aib_sys_fold', html)
        self.assertIn('id="bkMenuBtn"', menu)
        self.assertLess(menu.index('id="caDl"'), menu.index('id="bkMenuBtn"'))
        # 19.12.: rechte Panne an der Unterkante der Leiste (kein springender
        # Abschluss) - --paneH (Leiste abueglich Tab-Leiste) per ResizeObserver
        self.assertIn("--paneH", html)
        self.assertIn("ResizeObserver", html)
        # 19.12. (2.): auch die Chat-Panne sitzt auf dieser festen Hoehe,
        # das Log scrollt innen (Vollbild-Knopf bleibt)
        self.assertRegex(html, r"#pane-chat\{height:var\(--paneH")
        self.assertNotIn("body.chat-mode .rail-sys{display:none}", html)
        # old tab values in localStorage / ?tab= links map onto "steuerung"
        self.assertIn('const TAB_ALIAS = {engines: "steuerung", services: "steuerung"};', html)
        self.assertNotIn('classList.toggle("chat-mode"', html)

    def test_fullstop_button_is_muted(self):
        ui = Path(__file__).resolve().parents[1] / "ui" / "index.html"
        css = ui.read_text(encoding="utf-8")
        import re
        block = re.search(r"\.fs\{[^}]+\}", css)
        self.assertIsNotNone(block)
        body = block.group(0)
        self.assertNotIn("linear-gradient", body)
        self.assertNotIn("#ff5a7a", body)
        self.assertNotIn("#fff", body)
        self.assertTrue("box-shadow:none" in body or "box-shadow" not in body)
        self.assertNotIn("animation", body)
        self.assertIn("background:#4a242c", body)
        self.assertIn("color:#f0d0d4", body)
        # text #f0d0d4 on #4a242c is WCAG AA (contrast ~9.3:1)
        self.assertIn(".fs:hover:not(:disabled)", css)

    def test_picker_reloads_when_held_model_changes(self):
        """The dropdown label '· geladen' must not go stale: renderS remembers which model is
        held (Basalt, Strata, other engines) and reloads /api/models when that changes. The key
        is only consumed after a successful load, so a failed fetch retries on the next poll."""
        ui = Path(__file__).resolve().parents[1] / "ui" / "index.html"
        html = ui.read_text(encoding="utf-8")
        self.assertIn("let mdlHoldKey = null;", html)
        self.assertIn("const holdKey = JSON.stringify([(sv.basalt || {}).model || null,", html)
        self.assertIn("(s.engines || []).map(e => (e.loaded || []).join(\"|\"))", html)
        self.assertIn("if (holdKey !== mdlHoldKey) { mdlUserPick = null; loadModels(holdKey); }", html)
        self.assertIn("async function loadModels(holdKey){ try { mdl = await api(\"/api/models\"); renderPicker(); if (typeof chatVisionUpdate === \"function\" && chatInited) chatVisionUpdate(); if (holdKey !== undefined) mdlHoldKey = holdKey; } catch(e) {} }", html)

    def test_picker_shows_loaded_model_first(self):
        """The loaded model must be visible without opening the picker: loaded entries sort to
        the top and are auto-selected; a manual pick stays until the held-model state changes."""
        ui = Path(__file__).resolve().parents[1] / "ui" / "index.html"
        html = ui.read_text(encoding="utf-8")
        # stable key per entry (engine + model), not the list position
        self.assertIn('key: "basalt|" + m.file', html)
        self.assertIn("key: e.id + \"|\" + m.id", html)
        self.assertIn("o.value = x.key;", html)
        # loaded models sort to the top
        self.assertIn("out.sort((a, b) => (b.loaded ? 1 : 0) - (a.loaded ? 1 : 0));", html)
        # auto-select the loaded model; manual pick survives until the held state changes
        self.assertIn("let mdlUserPick = null;", html)
        self.assertIn('mdlUserPick = $("pickSel").value; renderEst();', html)
        self.assertIn("if (mdlUserPick != null && keys.has(mdlUserPick)) want = mdlUserPick;", html)
        self.assertIn("const L = items.find(x => x.loaded); if (L) want = L.key;", html)
        # with nothing loaded the previous selection stays
        self.assertIn("else if (keys.has(prev)) want = prev;", html)

    def test_basalt_list_preselects_loaded_model(self):
        """28.12.: the Basalt list jumps to the loaded model only when it changes, so a manual
        pick survives the status rebuild."""
        html = (Path(__file__).resolve().parents[1] / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn('const run = b.loaded && bmo ? bmo.file : "";', html)
        self.assertIn('if (run !== (sel.dataset.run || "")) { sel.dataset.run = run; if (run) sel.value = run; }', html)
        self.assertIn('set_locked:"Gesperrt: Basalt läuft"', html)

    def test_basalt_list_rebuilds_on_content_change(self):
        """28.12.: the Basalt list is rebuilt when files or aliases change, not only when the
        count changes; the previous pick survives only if it still exists, otherwise the
        loaded model is preselected again."""
        html = (Path(__file__).resolve().parents[1] / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn("const listSame = sel.options.length === ms.length && ms.every((m, i) => sel.options[i].value === m.file && sel.options[i].textContent === m.alias);", html)
        self.assertIn("if (cur && ms.some(m => m.file === cur)) sel.value = cur;", html)
        self.assertIn("else if (b.loaded && bmo) sel.value = bmo.file;", html)

    def test_selectable_backup_dialog_ui(self):
        """28.12.: selectable backup (backup.selectable) opens a part list from the script's
        "-Liste" answer: checkboxes with sizes per group, a sum vs. free-space line (shared
        files count only once, red when over), a "Nicht dabei" line, the last choice in
        localStorage ("bkItems") and a confirm text carrying that line. The old options
        dialog stays untouched for selectable=false."""
        ui = Path(__file__).resolve().parents[1] / "ui" / "index.html"
        html = ui.read_text(encoding="utf-8")
        # the menu opens the part list only when the backup status says selectable
        self.assertIn('if (bkData && bkData.selectable) { bkSelOpen(); return; }', html)
        self.assertIn('api("/api/backup/items")', html)
        # Start stays disabled until the list loaded
        self.assertIn('$("bkDlgGo").disabled = true; bkSelItems = null;', html)
        # every new string lives in BOTH dictionaries (German with real umlauts + English)
        for k in ("bk_load", "bk_load_err", "bk_grp_basis", "bk_grp_basalt", "bk_grp_strata",
                  "bk_grp_extra", "bk_item_config", "bk_item_projekte", "bk_item_owui",
                  "bk_item_tools", "bk_item_wsl", "bk_new", "bk_sum", "bk_sum_nf", "bk_miss"):
            self.assertEqual(html.count(k + ":"), 2)
        self.assertIn('bk_miss:"Nicht dabei: {l}"', html)
        self.assertIn('bk_miss:"Not included: {l}"', html)
        # basis/extra labels are translated by id; model labels stay as they are
        self.assertIn('const bkLabel = it => { const k = "bk_item_" + it.id, s = t(k); return s === k ? it.label : s; };', html)
        # shared files count only once in the sum; over the free space goes red
        self.assertIn("if (e.n > 1) sum -= (e.n - 1) * e.b;", html)
        self.assertIn('sumEl.classList.toggle("bk-over", bkSelFree != null && sum > bkSelFree);', html)
        # the last choice is remembered in localStorage ("bkItems") and saved on Start
        self.assertIn('localStorage.getItem("bkItems")', html)
        self.assertIn('localStorage.setItem("bkItems"', html)
        # unseen ids are NEW -> unchecked and marked "neu"
        self.assertIn("ids.forEach(id => { if (!known.has(id)) bkSelNew.add(id); });", html)
        # confirm text includes the "Nicht dabei" line when parts are unchecked
        self.assertIn('if (miss.length) text += "\\n" + t("bk_miss", {l: miss.join(", ")});', html)
        # the run sends backup_items; the old dialog still sends backup_opts
        self.assertIn('bkRun({action: "backup", backup_items: ids});', html)
        self.assertIn('bkRun({action: "backup", backup_opts:', html)
        # the WSL hint (the distro must be stopped first) stays in the part list
        self.assertIn('$("bkSelWsl").hidden = !bkSelItems.some(i => i.id === "wsl");', html)
        # textContent/createElement only, no innerHTML with server data; the list scrolls on a phone
        self.assertIn("while (list.firstChild) list.removeChild(list.firstChild)", html)
        self.assertNotIn('bkSelList").innerHTML', html)
        self.assertIn(".bk-sel-list{max-height:calc(40vh / var(--z,1));overflow-y:auto}", html)

    def test_vision_select_texts_ui(self):
        """30.12.: image reading and the Strata rows are selection lists; every new string
        lives in BOTH dictionaries, the old checkbox-effect strings are gone, and the
        readable values ("last: off", "on (GPU n)") are wired into renderSettings and the
        config dialog."""
        html = (Path(__file__).resolve().parents[1] / "ui" / "index.html").read_text(encoding="utf-8")
        for k in ("set_vision", "set_images_choice_basalt", "set_images_choice", "set_no_images",
                  "set_parallel_choice", "set_kv_choice", "set_mtp_choice", "set_last",
                  "set_val_off", "set_val_on", "set_val_cpu", "set_val_gpu", "set_val_gpun",
                  "cfg_vision"):
            self.assertEqual(html.count(k + ":"), 2, k)
        # the German row reads "Bilder lesen" with real umlauts, the English "Read images"
        self.assertIn('set_vision:"Bilder lesen"', html)
        self.assertIn('set_vision:"Read images"', html)
        # the old checkbox-effect strings are no longer needed anywhere
        for k in ("set_vram_down_no_images", "set_kv_half_vram", "set_vram_down_slower",
                  "set_vram_down_ctx", "set_ctx_up_vram_up"):
            self.assertNotIn(k, html, k)
        # "last" values run through setVal; vision/mtp map off/on/dynamic/cpu/gpu/number
        self.assertIn('s.last ? t("set_last", {v: setVal(s.key, s.current)})', html)
        self.assertIn('if (typeof v === "number") return t("set_val_gpun", {n: v});', html)
        # the config dialog shows the readable old value: "Bilder lesen: ein (GPU) → aus"
        self.assertIn('{from: x.key === "vision" ? setVal("vision", x.from) : x.from}', html)

    def test_backup_projekt_group_ui(self):
        """28.12.: the script lists one "projekt:<folder>" item per project (group "projekte").
        The dialog shows them under their own heading (Projekte/Projects) like the other groups;
        a stored "projekte" selection still checks ALL projects, and a project the store never
        saw is checked when its "default" is true (new models stay unchecked)."""
        html = (Path(__file__).resolve().parents[1] / "ui" / "index.html").read_text(encoding="utf-8")
        # the new heading lives in BOTH dictionaries and joins the group map after "basis"
        self.assertEqual(html.count("bk_grp_projekte:"), 2)
        self.assertIn('bk_grp_projekte:"Projekte"', html)
        self.assertIn('bk_grp_projekte:"Projects"', html)
        self.assertIn('const bkGrpKeys = {basis: "bk_grp_basis", projekte: "bk_grp_projekte", basalt:', html)
        # stored legacy "projekte" -> every projekt:* item checked; a new project follows its
        # "default" (true from the script), so it starts checked while new models stay unchecked
        self.assertIn('const legacy = st.sel.includes("projekte");', html)
        self.assertIn('if (legacy || (bkSelNew.has(i.id) && i.default)) bkSelSel.add(i.id);', html)

    def test_backup_progress_ui(self):
        """28.12.: the backup card shows a progress bar while a backup runs: percent, a GB/label/
        minutes line (textContent only), a one-time msg() announcement when the run finishes and
        a single adaptive timer: 60 s as before, 3 s while running with the card visible, back
        to 60 s when the run finishes."""
        html = (Path(__file__).resolve().parents[1] / "ui" / "index.html").read_text(encoding="utf-8")
        # every new string lives in BOTH dictionaries (German with real umlauts + English)
        for k in ("bk_pct", "bk_prog", "bk_prog_nl", "bk_done_ok", "bk_done_err"):
            self.assertEqual(html.count(k + ":"), 2)
        self.assertIn('bk_prog:"{d} von {t} GB · {l} · seit {m} Min."', html)
        self.assertIn('bk_prog:"{d} of {t} GB · {l} · {m} min in"', html)
        self.assertIn('bk_prog_nl:"{d} von {t} GB · seit {m} Min."', html)
        self.assertIn('bk_done_ok:"Sicherung fertig, ohne Fehler"', html)
        self.assertIn('bk_done_ok:"Backup done, no errors"', html)
        self.assertIn('bk_done_err:"Sicherung fertig: {n} Fehler"', html)
        self.assertIn('bk_done_err:"Backup done: {n} errors"', html)
        # percent + bar + detail line from the progress dict, textContent/style only
        self.assertIn('id="bkProgPct"', html)
        self.assertIn('id="bkProgFill"', html)
        self.assertIn('id="bkProgLine"', html)
        self.assertIn('$("bkProgPct").textContent = t("bk_pct", {p: pr.pct});', html)
        self.assertIn('$("bkProgFill").style.width = pr.pct + "%";', html)
        self.assertIn('bkSize(pr.done)', html)
        self.assertIn('const pr = b.running ? b.progress : null;', html)
        self.assertNotIn('bkProg").innerHTML', html)
        # the finished run is announced once (running -> finished) with the existing msg()
        self.assertIn("if (bkWasRunning && !b.running && b.last_run && b.last_run.finished) {", html)
        self.assertIn('msg(t("bk_done_ok"), true);', html)
        self.assertIn('msg(t("bk_done_err", {n: b.last_run.errors}), false);', html)
        # one adaptive timer replaces the fixed 60 s interval: 3 s while running and the card
        # is visible, 60 s otherwise; every tick goes through loadBackup (no parallel timers)
        self.assertNotIn("setInterval(() => { if (!document.hidden) loadBackup(); }, 60000);", html)
        self.assertIn("function bkDelay(){ return (bkData && bkData.running && !document.hidden) ? (bkCardVisible() ? 3000 : 10000) : 60000; }", html)
        self.assertIn("function bkArm(){ clearTimeout(bkTimer); bkTimer = setTimeout(bkTick, bkDelay()); }", html)
        self.assertIn('async function bkTick(){ if (BOOT.role === "admin" && !document.hidden) await loadBackup(); else bkArm(); }', html)
        # the delay is recomputed on every status update, so the fast refresh stops when finished
        self.assertIn("catch(e) {} bkArm(); }", html)
        # opening the gear menu re-arms the timer (card becomes visible -> 3 s while running)
        self.assertIn("gearMenuEl.hidden = !gearMenuEl.hidden; gearPlace(); bkArm();", html)

    def test_backup_running_hides_previous_run_errors(self):
        """28.12.: while a backup runs, the PREVIOUS run's errors must not show: no result
        text on the "Last backup" line (date-only key bk_last_a) and no "Errors from the
        protocol" lines. Date, minutes and the age warning stay; after the run everything
        shows as before."""
        html = (Path(__file__).resolve().parents[1] / "ui" / "index.html").read_text(encoding="utf-8")
        # the new date-only string lives in BOTH dictionaries
        self.assertEqual(html.count("bk_last_a:"), 2)
        self.assertIn('bk_last_a:"Letzte Sicherung: {a}"', html)
        self.assertIn('bk_last_a:"Last backup: {a}"', html)
        # while running: date-only line instead of the previous snapshot's result text
        self.assertIn('lines.push((b.running ? t("bk_last_a", {a: ls.at}) : t("bk_last", {a: ls.at, r: res(ls.errors)}))', html)
        # while running: the previous run's error lines (header + » lines) are suppressed
        self.assertIn('if (fails.length && !b.running) { lines.push(t("bk_fails")); fails.forEach(x => lines.push("» " + x)); }', html)
        # not an error, so it stays while running
        self.assertIn('if ((ls.age_days ?? 0) >= 7) lines.push(t("bk_old", {n: ls.age_days}));', html)

    def test_restore_entry_hidden_unless_configured_and_local(self):
        """28.12.: the restore entry (backup.restore_script) only shows when a restore script is
        configured AND the page runs on the PC itself; the dialog offers exactly the two modes and
        every new string lives in both dictionaries."""
        html = (Path(__file__).resolve().parents[1] / "ui" / "index.html").read_text(encoding="utf-8")
        # the entry button starts hidden; renderBackup shows it only with restore_configured + BOOT.local
        self.assertIn('id="bkRestoreBtn" type="button" hidden', html)
        self.assertIn('$("bkRestoreBtn").hidden = !(b.restore_configured && BOOT.local);', html)
        # the dialog offers exactly the two modes; anything else never leaves the UI
        self.assertIn('id="bkResDry"', html)
        self.assertIn('id="bkResGo"', html)
        self.assertIn('bkRun({action: "backup_restore", mode: "dry"})', html)
        self.assertIn('bkRun({action: "backup_restore", mode: "echt"})', html)
        # every new string lives in BOTH dictionaries
        for k in ("bk_restore_btn", "bk_res_t", "bk_res_d", "bk_res_c1", "bk_res_c2", "bk_res_c3",
                  "bk_res_c4", "bk_res_c5", "bk_res_dry", "bk_res_go"):
            self.assertEqual(html.count(k + ":"), 2, k)
        self.assertIn('bk_res_dry:"Probelauf"', html)
        self.assertIn('bk_res_dry:"Dry run"', html)
        self.assertIn('bk_res_go:"Wiederherstellen"', html)
        self.assertIn('bk_res_go:"Restore"', html)

    def test_settings_note_once_and_nofit_marking(self):
        """27.12.: the info note must appear once per row (effect text OR suffix, never both),
        a model whose estimate predictably exceeds the VRAM gets the red 'nofit' state, and
        with the exclusive lock on while Basalt holds a model the Strata entries go red too."""
        ui = Path(__file__).resolve().parents[1] / "ui" / "index.html"
        html = ui.read_text(encoding="utf-8")
        for k in ("set_fit", "set_nofit", "set_locked", "set_loaded"):
            self.assertEqual(html.count(k + ":"), 2)          # both i18n dictionaries carry the key
        # info rows: no extra "(Nur zur Info)" when the effect text already says it
        self.assertIn('span.textContent = s.effect ? txt : txt + " (" + t("set_info") + ")"', html)
        # red state: CSS + the shared renderSettings wiring ('locked' shares the nofit look)
        self.assertIn(".settings.nofit{border-left:3px solid var(--red)", html)
        self.assertIn('box.classList.toggle("nofit", state === "nofit" || state === "locked")', html)
        # Strata (27.12.): the exclusive lock blocks the start while Basalt holds -> red wins;
        # otherwise ran_before is real evidence, else the estimate predicts fit/nofit.
        self.assertIn('const blocked = mdl && mdl.exclusive !== false && (mdl.holders || {}).basalt;', html)
        self.assertIn('if (blocked) state = "locked";', html)
        self.assertIn('else if (m && m.ran_before) state = "ran";', html)
        self.assertIn('else if (est && g.ok && available != null) state = (est <= available ? "fit" : "nofit");', html)
        self.assertIn('renderSettings($("strataSettings"), m ? m.settings : [], state, $("smodel").value,', html)
        self.assertIn('store: "strataOpts:" + m.id', html)
        # the #smodel dropdown shows red entries: lock-blocked or predictably too big
        self.assertIn('const blockedA = mdl && mdl.exclusive !== false && (mdl.holders || {}).basalt;', html)
        self.assertIn('o.style.color = (blockedA || (x && x.est_mib && gA.ok && avA != null && x.est_mib > avA)) ? "var(--red)" : "";', html)

    def test_loaded_model_stays_green_instead_of_nofit(self):
        """A currently loaded model must not be marked red by its VRAM estimate."""
        ui = Path(__file__).resolve().parents[1] / "ui" / "index.html"
        html = ui.read_text(encoding="utf-8")
        self.assertIn('if (it && it.loaded) state = "loaded";', html)
        self.assertIn('const bad = !it.loaded && e && avail != null && e > avail;', html)
        self.assertIn('const state = m && m.loaded ? "loaded" :', html)
        self.assertIn('m && m.ran_before ? "ran"', html)               # 28.12.: Basalt ran_before stays green
        self.assertIn('state === "fit" || state === "ran" || state === "loaded"', html)
        self.assertIn('if (!x.loaded && x.est != null', html)
        self.assertIn('(x && !x.loaded && !x.ran_before && x.est_mib', html)   # ...and the list hint skips it
        self.assertIn('set_loaded:"läuft gerade"', html)
        self.assertIn('set_loaded:"running now"', html)

    def test_updates_ver_tuple(self):
        """27.12.: version compare for the update check: leading v stripped, missing/non-numeric
        parts count as 0, so 'v0.2.44' > '0.2.43' and '1.0' < '1.0.1'; a missing file -> None."""
        self.assertEqual(L._ver_tuple("v0.2.44"), (0, 2, 44))
        self.assertGreater(L._ver_tuple("v0.2.44"), L._ver_tuple("0.2.43"))
        self.assertGreater(L._ver_tuple("0.11.1"), L._ver_tuple("0.11.0"))
        self.assertEqual(L._ver_tuple(""), (0,))
        self.assertLess(L._ver_tuple("1.0"), L._ver_tuple("1.0.1"))
        self.assertIsNone(L._exe_version(TMP / "does-not-exist.exe"))
        # 28.12.: _ver_gt zero-pads both sides, so 'v1.0.0' is NOT newer than local '1.0'
        self.assertFalse(L._ver_gt("v1.0.0", "1.0"))
        self.assertTrue(L._ver_gt("1.0.1", "1.0"))
        self.assertFalse(L._ver_gt("0.2.43", "v0.2.44"))
        self.assertTrue(L._ver_gt("v0.2.44", "0.2.43"))

    def test_updates_check_and_toggle(self):
        """27.12.: the background check compares the local version with the latest GitHub tag
        (User-Agent sent); with updates.enabled off nothing is sent; the toggle writes config.json
        (backup first) and flips the flag; a non-boolean value is rejected."""
        saved = {k: getattr(L, k) for k in ("http_get", "_exe_version", "UPDATES_ENABLED")}
        saved_engines = dict(L._UPDATES["engines"])
        saved_checked = L._UPDATES["checked_at"]

        def restore():
            for k, v in saved.items():
                setattr(L, k, v)
            L._UPDATES["engines"].clear()
            L._UPDATES["engines"].update(saved_engines)
            L._UPDATES["checked_at"] = saved_checked
            p = TMP / "config.json"
            c = json.loads(p.read_text(encoding="utf-8"))
            c.pop("updates", None)
            p.write_text(json.dumps(c), encoding="utf-8")
        self.addCleanup(restore)

        L._exe_version = lambda p: "0.1.0"
        calls = []

        def fake_http(url, *a, **k):
            calls.append((url, k.get("headers") or {}))
            return (200, '{"tag_name": "v0.11.1"}' if "jesdga95" in url else '{"tag_name": "v0.2.44"}')
        L.http_get = fake_http
        L.UPDATES_ENABLED = True
        L.updates_check(force=True)
        pay = L.updates_payload()
        self.assertEqual(pay["engines"]["basalt"]["local"], "0.1.0")
        self.assertEqual(pay["engines"]["basalt"]["latest"], "0.11.1")
        self.assertTrue(pay["engines"]["basalt"]["update"])
        self.assertTrue(pay["engines"]["strata"]["update"])
        self.assertEqual(len(calls), 2)
        self.assertTrue(all("api.github.com" in u for u, _ in calls))
        self.assertTrue(all(h.get("User-Agent") for _, h in calls))   # GitHub rejects requests without one
        # off: local versions are still read, but nothing is sent
        L.UPDATES_ENABLED = False
        calls.clear()
        L.updates_check()
        self.assertEqual(calls, [])
        self.assertEqual(L.updates_payload()["engines"]["strata"]["local"], "0.1.0")
        # 28.12.: a disabled check clears stale 'update available' flags (banner must not stay)
        pay = L.updates_payload()
        self.assertFalse(pay["engines"]["strata"]["update"])
        self.assertIsNone(pay["engines"]["strata"]["latest"])
        self.assertFalse(pay["engines"]["basalt"]["update"])
        # toggle: invalid value rejected; valid value lands in config.json
        self.assertFalse(L.updates_toggle({"enabled": "yes"})["ok"])
        L._UPDATES["engines"]["strata"]["update"] = True     # stale verdict before switching off
        r = L.updates_toggle({"enabled": False}, "test")
        self.assertTrue(r["ok"], r)
        self.assertFalse(L.UPDATES_ENABLED)
        self.assertFalse(L._UPDATES["engines"]["strata"]["update"])   # 28.12.: toggle off clears it too
        cfg = json.loads((TMP / "config.json").read_text(encoding="utf-8"))
        self.assertFalse(cfg["updates"]["enabled"])

    def test_strata_update_guard_when_running(self):
        """27.12.: while Strata runs, the update is refused with a message and no cmd is started.
        30.12.: dummy strata.cmd wie bei test_strata_update_refresh_without_force, damit der Test
        nicht von einer installierten Strata auf dem PC haengt."""
        dummy = TMP / "strata.cmd"
        dummy.write_text("", encoding="utf-8")
        saved = (L._x, L.strata_model, L.run)
        def restore():
            L._x, L.strata_model, L.run = saved
        self.addCleanup(restore)
        L._x = lambda p: dummy
        L.strata_model = lambda: {"serving": True, "app_running": True, "model": None}
        L.run = lambda *a, **k: (_ for _ in ()).throw(AssertionError("cmd must not run"))
        r = L.act_strata_update()
        self.assertFalse(r["ok"])
        self.assertIn("läuft", r["message"])

    def test_strata_update_guard_when_basalt_running(self):
        """27.12.: while Basalt runs, the Strata update is refused too (the update test-starts
        a model; with Basalt holding VRAM that test start can fail). 30.12.: dummy strata.cmd,
        damit der Test nicht von einer installierten Strata auf dem PC haengt."""
        dummy = TMP / "strata.cmd"
        dummy.write_text("", encoding="utf-8")
        saved = (L._x, L.strata_model, L.listeners, L.processes, L.run)
        def restore():
            L._x, L.strata_model, L.listeners, L.processes, L.run = saved
        self.addCleanup(restore)
        L._x = lambda p: dummy
        L.strata_model = lambda: {"serving": False, "app_running": False, "model": None}
        L.listeners = lambda: {8080}
        L.processes = lambda: []
        L.run = lambda *a, **k: (_ for _ in ()).throw(AssertionError("cmd must not run"))
        r = L.act_strata_update()
        self.assertFalse(r["ok"])
        self.assertIn("Basalt läuft", r["message"])

    def test_strata_update_refresh_without_force(self):
        """28.12.: after a successful update the versions are re-read WITHOUT force: with
        updates.enabled off no GitHub request may be sent (force would bypass the flag)."""
        dummy = TMP / "strata.cmd"
        dummy.write_text("", encoding="utf-8")
        saved = (L._x, L.strata_model, L.listeners, L.processes, L.run, L.updates_check)
        def restore():
            L._x, L.strata_model, L.listeners, L.processes, L.run, L.updates_check = saved
        self.addCleanup(restore)
        L._x = lambda p: dummy
        L.strata_model = lambda: {"serving": False, "app_running": False, "model": None}
        L.listeners = lambda: set()
        L.processes = lambda: []
        L.run = lambda *a, **k: (0, "ok")
        calls = []
        L.updates_check = lambda force=False: calls.append(force)
        r = L.act_strata_update()
        self.assertTrue(r["ok"], r)
        self.assertEqual(calls, [False])   # not forced -> respects updates.enabled

    def test_updates_ui_routes_and_settings(self):
        """27.12.: engine cards carry the version span + update rows (Strata button = action with
        confirm, Basalt = release page only); routes, action registration and the settings card exist."""
        ui = Path(__file__).resolve().parents[1] / "ui" / "index.html"
        html = ui.read_text(encoding="utf-8")
        for k in ("upd_avail", "upd_do", "upd_open", "upd_busy", "upd_busy_b", "c_upd_strata",
                  "upd_strata_info_btn", "upd_strata_info_t", "upd_strata_info"):
            self.assertEqual(html.count(k + ":"), 2)          # both i18n dictionaries carry the key
        for needle in ('id="basaltVer"', 'id="strataVer"', 'id="basaltUpdBtn"', 'id="strataUpdBtn"', 'id="strataUpdBusy"',
                       'id="strataUpdInfo"', 'id="strataUpdInfoDlg"', 'data-i18n="upd_strata_info"',
                       'data-act="strata_update" data-confirm="c_upd_strata"', "loadUpdates();"):
            self.assertIn(needle, html)
        # the update hint lives inside the engine title row, not as a separate row
        self.assertNotIn('<div class="upd-row"', html)
        self.assertIn('<span class="upd-row" id="basaltUpd"', html)
        self.assertIn('<span class="upd-row" id="strataUpd"', html)
        src = inspect.getsource(L)
        self.assertIn('elif path == "/api/updates":', src)
        self.assertIn('if path == "/api/updates/toggle":', src)
        self.assertIn(("updates", "enabled"), L._BOOL_FLAGS)
        self.assertIn("strata_update", L.ACTIONS)
        self.assertNotIn("strata_update", L.FAMILY_MODEL_ACTIONS)   # admin only
        self.assertNotIn("strata_update", L.DRY_AWARE)              # dry run: plan only, no update
        s = L.settings_page("de", "n", "c", True)
        self.assertIn('id="updChk"', s)
        self.assertIn("Update-Prüfung", s)   # card title rendered (the key itself stays server-side)

    def test_basalt_models_keep_last_known_on_helper_failure(self):
        """A helper timeout/crash must not silently empty the model list: basalt_models_list keeps
        the last successfully read list; only a valid answer without files is really empty."""
        orig = L.basalt_helper
        try:
            L.basalt_helper = lambda *a, **kw: (0, {"files": ["qwen.basalt", "gemma.basalt"]}, "")
            self.assertEqual([m["file"] for m in L.basalt_models_list()], ["qwen.basalt", "gemma.basalt"])
            L.basalt_helper = lambda *a, **kw: (-1, {}, "Zeitueberschreitung")  # timeout: no JSON
            self.assertEqual([m["file"] for m in L.basalt_models_list()], ["qwen.basalt", "gemma.basalt"])
            L.basalt_helper = lambda *a, **kw: (-2, {}, "boom")                 # crash: no JSON
            self.assertEqual([m["file"] for m in L.basalt_models_list()], ["qwen.basalt", "gemma.basalt"])
            L.basalt_helper = lambda *a, **kw: (0, {"files": []}, "")           # valid: really empty
            self.assertEqual(L.basalt_models_list(), [])
            L.basalt_helper = lambda *a, **kw: (-1, {}, "Zeitueberschreitung")
            self.assertEqual(L.basalt_models_list(), [])                        # empty stays empty
            L.basalt_helper = lambda *a, **kw: (0, {"files": ["new.basalt"]}, "")
            self.assertEqual([m["file"] for m in L.basalt_models_list()], ["new.basalt"])
        finally:
            L._BM_LAST_OK["list"] = []
            L.basalt_helper = orig

    def test_rag_toggle_wiring(self):
        """RAG checkbox (17.12.; Weg B 18.12.: moved from the action row into the
        gear menu's "Modi" block next to the two library switches): checked by
        default (old behaviour: every question searches), remembered globally
        (one setting, last used wins), always sent as req.rag so an uncheck also
        reaches the server. Hidden when RAG is not available, like the others."""
        ui = Path(__file__).resolve().parents[1] / "ui" / "index.html"
        html = ui.read_text(encoding="utf-8")
        menu = html[html.index('<div class="gear-menu" id="chatGearMenu"'):html.index('id="chatPrintTitle"')]
        modes = menu[menu.index('<div class="gear-modes">'):menu.index('<details class="gear-fold">')]
        # the switch sits in the modes block, right behind Autocomplete
        self.assertIn('<label class="chk gear-chk" id="chatRagRow"><input type="checkbox" id="chatRagOn" checked> '
                      '<span data-i18n="chat_rag_on">RAG</span></label>', modes)
        self.assertLess(modes.index('id="chatAcOn"'), modes.index('id="chatRagRow"'))
        # Websuche stays in the action row
        row = html[html.index('<div class="chat-actions-row">'):html.index('id="chatWebHint"')]
        self.assertIn('<label class="chk" id="chatWebRow"><input type="checkbox" id="chatWeb" checked> '
                      '<span data-i18n="chat_web">Websuche</span></label>', row)
        # global storage (17.12.): saved on change, restored with "on" as the
        # default; the old per-chat key is migrated once and dropped
        self.assertIn('chatLsSet("aib_chat_mode", {rag: $("chatRagOn").checked,', html)
        self.assertIn('const old = chatLsGet("aib_chat_modes", {});', html)
        self.assertIn('$("chatRagOn").checked = s.rag !== false;', html)
        # the send path always carries the flag (true AND false)
        self.assertIn('req.rag = $("chatRagOn").checked;', html)
        # hidden like the other RAG switches when the source is not available
        self.assertIn('if (!CHAT.rag) $("chatRagRow").hidden = true;', html)
        # both languages label it "RAG"
        self.assertIn('chat_rag_on:"RAG"', html)
        # server side: missing field keeps the old "always search" behaviour,
        # an explicit false skips the library search
        src = (Path(__file__).resolve().parents[1] / "locaidash.py").read_text(encoding="utf-8")
        self.assertIn('rag_on = bool(body.get("rag", True))', src)
        self.assertIn("if RAG_ON and (rag_on or rag_only) and not cont and u0 is not None:", src)

    def test_rag_settings_toggles(self):
        """RAG settings (18.12., Topse): 'Nur aus der Bibliothek antworten' (strict
        mode, Idee 27) and 'Antworten mit Quellenangabe' are gear toggles in the
        modes row (side by side, not stacked), default off, remembered globally,
        sent as req.rag_only / req.quellen. Strict mode forces the library search
        even when the quick RAG gate is off; both hide correctly when RAG is
        unavailable (Quellenangabe stays: web hits are citable too)."""
        ui = Path(__file__).resolve().parents[1] / "ui" / "index.html"
        html = ui.read_text(encoding="utf-8")
        menu = html[html.index('<div class="gear-menu" id="chatGearMenu"'):html.index('id="chatPrintTitle"')]
        # both toggles sit inside the modes row (same container as Folgefragen)
        modes = menu[menu.index('<div class="gear-modes">'):menu.index('<details class="gear-fold">')]
        self.assertIn('id="chatRagOnly"', modes)
        self.assertIn('id="chatQuellen"', modes)
        # global storage (17.12. pattern), default off
        self.assertIn('ragOnly: $("chatRagOnly").checked', html)
        self.assertIn('quellen: $("chatQuellen").checked', html)
        self.assertIn('$("chatRagOnly").checked = !!s.ragOnly;', html)
        self.assertIn('$("chatQuellen").checked = !!s.quellen;', html)
        # the send path carries both flags
        self.assertIn('if ($("chatRagOnly").checked) req.rag_only = true;', html)
        self.assertIn('if ($("chatQuellen").checked) req.quellen = true;', html)
        # strict mode hides without a library, citation stays visible
        self.assertIn('if (!CHAT.rag) $("chatRagOnlyRow").hidden = true;', html)
        # both languages label them
        self.assertIn('chat_rag_only:"Nur aus der Bibliothek antworten"', html)
        self.assertIn('chat_quellen:"Antworten mit Quellenangabe"', html)
        # server side: flags parsed, strict mode forces the search, prompts injected
        src = (Path(__file__).resolve().parents[1] / "locaidash.py").read_text(encoding="utf-8")
        self.assertIn('rag_only = bool(body.get("rag_only"))', src)
        self.assertIn('quellen = bool(body.get("quellen"))', src)
        self.assertIn("(rag_on or rag_only)", src)
        self.assertIn('msgs.append({"role": "system", "content": CHAT_RAG_ONLY_PROMPT})', src)
        self.assertIn('msgs.append({"role": "system", "content": CHAT_QUELLEN_PROMPT})', src)

    def test_gear_menu_groups(self):
        """Gear menu redesign (17.12., Topse; Weg B 18.12.): modes stay visible
        under a "Modi" heading, "Basis", "Verwalten" and "RAG" are collapsed
        <details> blocks that open on click, Drucken/Teilen stay at the bottom.
        "Basis" carries a small grey status line (temperature, prompt set) that
        the JS keeps current. The library dialog and the scan button moved out
        of "Verwalten" into their own "RAG" block."""
        ui = Path(__file__).resolve().parents[1] / "ui" / "index.html"
        html = ui.read_text(encoding="utf-8")
        menu = html[html.index('<div class="gear-menu" id="chatGearMenu"'):html.index('id="chatPrintTitle"')]
        # order: Modi heading + toggles, Basis, Verwalten, RAG, separator, print, share
        self.assertLess(menu.index('data-i18n="chat_gear_modes"'), menu.index('<details class="gear-fold">'))
        for mid in ("chatRecherche", "chatAusf", "chatCjk", "chatFolge", "chatRagOnly", "chatQuellen"):
            self.assertLess(menu.index('id="%s"' % mid), menu.index('<details class="gear-fold">'))
        self.assertLess(menu.index('data-i18n="chat_gear_basis"'), menu.index('data-i18n="chat_gear_manage"'))
        self.assertLess(menu.index('data-i18n="chat_gear_manage"'), menu.index('data-i18n="chat_gear_rag"'))
        self.assertLess(menu.index('data-i18n="chat_gear_rag"'), menu.index('<div class="sep"></div>'))
        self.assertLess(menu.index('<div class="sep"></div>'), menu.index('id="chatPrint"'))
        # all blocks start collapsed (no "open" attribute) and there are exactly three
        self.assertEqual(menu.count('<details class="gear-fold">'), 3)
        self.assertNotIn('<details class="gear-fold" open', menu)
        # Basis: prompt, temperature, sources, memory - in that order
        basis = menu[menu.index('data-i18n="chat_gear_basis"'):menu.index('data-i18n="chat_gear_manage"')]
        order = ["chat_sys", "chat_temp", "chat_src", "chat_mem_list"]
        for key in order:
            self.assertIn('data-i18n="%s"' % key, basis)
        for a, b in zip(order, order[1:]):
            self.assertLess(basis.index('data-i18n="%s"' % a), basis.index('data-i18n="%s"' % b))
        # Verwalten: folder, pin, search (the library moved to the RAG block, Weg B)
        mgmt = menu[menu.index('data-i18n="chat_gear_manage"'):menu.index('data-i18n="chat_gear_rag"')]
        order2 = ["chat_folder", "chat_pin", "chat_search"]
        for key in order2:
            self.assertIn('data-i18n="%s"' % key, mgmt)
        for a, b in zip(order2, order2[1:]):
            self.assertLess(mgmt.index('data-i18n="%s"' % a), mgmt.index('data-i18n="%s"' % b))
        # RAG block (Weg B, 18.12.): library dialog + "RAG aktualisieren" scan button
        ragblk = menu[menu.index('data-i18n="chat_gear_rag"'):menu.index('<div class="sep"></div>')]
        self.assertIn('id="chatRag"', ragblk)
        self.assertIn('id="chatRagScan"', ragblk)
        self.assertLess(ragblk.index('id="chatRag"'), ragblk.index('id="chatRagScan"'))
        # every old gear item still exists exactly once (nothing lost in the shuffle)
        for eid in ("chatSysT", "chatFolder", "chatSrc", "chatTemp", "chatMemList",
                    "chatSearch", "chatPin", "chatRag", "chatRagScan", "chatPrint", "chatShare"):
            self.assertEqual(menu.count('id="%s"' % eid), 1)
        # status line exists and the JS keeps it current (menu open, temp save, prompt edit)
        self.assertIn('id="chatGearStatus"', menu)
        self.assertIn("function chatGearStatusUpd()", html)
        self.assertIn("if (!g.hidden) { chatGearStatusUpd();", html)
        self.assertIn("chatGearSettings = r.settings || chatGearSettings;", html)
        # the standard-prompt save keeps the status line current too
        i = html.index('$("chatSysDef").addEventListener("change"')
        self.assertIn("chatGearStatusUpd()", html[i:i + 400])
        # both languages label the new groups
        for de in ('chat_gear_modes:"Modi"', 'chat_gear_basis:"Basis"',
                   'chat_gear_manage:"Verwalten"', 'chat_gear_rag:"RAG"',
                   'chat_gear_status_prompt:"Prompt gesetzt"'):
            self.assertIn(de, html)
        for en in ('chat_gear_modes:"Modes"', 'chat_gear_basis:"Basics"',
                   'chat_gear_manage:"Manage"', 'chat_gear_rag:"RAG"',
                   'chat_gear_status_prompt:"Prompt set"'):
            self.assertIn(en, html)



# ---- mock engines (standard library HTTP server on 127.0.0.1, random port). They answer the documented
# endpoints of each engine type so the real load/unload code paths run without touching real engines.
class BasaltStart(unittest.TestCase):
    """Offline tests for failed Basalt model starts. All service functions are stubbed."""

    ROOT = Path(__file__).resolve().parent.parent

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="basalt-start-", dir=TMP))
        (self.d / "m.basalt").write_text("x", encoding="utf-8")
        (self.d / "basalt.exe").write_text("", encoding="utf-8")
        (self.d / "basalt-model.py").write_text("", encoding="utf-8")
        names = (
            "BASALT_BIN", "BASALT_HELPER", "BASALT_MODELS", "ENGINE_EXCLUSIVE",
            "gpu_holders", "basalt_helper", "stop_basalt_tree",
            "start_basalt_server", "listeners",
            "basalt_config_files", "metrics", "act_strata", "wait_port", "DRY_RUN",
        )
        self.saved = {name: getattr(L, name) for name in names}
        L.BASALT_BIN = self.d / "basalt.exe"
        L.BASALT_HELPER = self.d / "basalt-model.py"
        L.BASALT_MODELS = self.d
        L.ENGINE_EXCLUSIVE = False
        L.gpu_holders = lambda: {
            "strata_procs": [], "strata_serving": False,
            "strata_holds": False, "basalt_holds": False,
        }
        L.listeners = lambda: {8080: []}
        self.service_calls = []

        def stop(*args, **kwargs):
            self.service_calls.append("stop")
            return "gestoppt"

        def start(*args, **kwargs):
            self.service_calls.append("start")
            return SimpleNamespace(pid=123, poll=lambda: None)

        L.stop_basalt_tree = stop
        L.start_basalt_server = start

    def tearDown(self):
        for name, value in self.saved.items():
            setattr(L, name, value)

    def test_basalt_ran_before_remembers_loaded_models(self):
        # 28.12.: Basalt kann Teile in den RAM auslagern. Ein Modell, das hier schon geladen war,
        # wird lokal gemerkt ("ran before") und im Payload markiert. Alles bleibt im
        # Temp-Verzeichnis (Test-Config), nie im echten Datenordner.
        self.assertTrue(str(L.BASALT_RAN_FILE).startswith(str(TMP)))
        ran_file = Path(tempfile.mkdtemp(prefix="basalt-ran-", dir=str(TMP))) / "basalt-ran.json"
        saved = {k: getattr(L, k) for k in ("http_get", "basalt_models_cached", "BASALT_RAN_FILE")}
        seen = {"model": "A"}

        def fake_http(url, *a, **k):
            if f":{L.PORTS['basalt']}/" in url:
                return 200, json.dumps({"loaded": True, "model": seen["model"]})
            return 0, ""

        L.BASALT_RAN_FILE = ran_file
        L.basalt_models_cached = lambda: [{"file": "a.basalt", "alias": "A"},
                                          {"file": "b.basalt", "alias": "B"}]
        L.http_get = fake_http
        try:
            self.assertEqual(L.basalt_ran_models(), [])          # fehlende Datei -> leere Liste
            ran_file.write_text("{broken", encoding="utf-8")
            self.assertEqual(L.basalt_ran_models(), [])          # kaputte Datei -> leere Liste
            p = L.models_payload()
            by_file = {m["file"]: m for m in p["basalt"]}
            self.assertTrue(by_file["a.basalt"]["loaded"])
            self.assertTrue(by_file["a.basalt"]["ran_before"])   # geladen gilt ab jetzt als "ran before"
            self.assertFalse(by_file["b.basalt"]["ran_before"])
            self.assertEqual(json.loads(ran_file.read_text(encoding="utf-8")), ["a.basalt"])
            # ein zweites geladenes Modell haengt an; ein bekannter Name wird nicht neu geschrieben
            seen["model"] = "B"
            p = L.models_payload()
            by_file = {m["file"]: m for m in p["basalt"]}
            self.assertTrue(by_file["b.basalt"]["loaded"])
            self.assertTrue(by_file["b.basalt"]["ran_before"])
            self.assertTrue(by_file["a.basalt"]["ran_before"])   # aus der Datei gemerkt
            self.assertEqual(json.loads(ran_file.read_text(encoding="utf-8")), ["a.basalt", "b.basalt"])
            stamp = ran_file.stat().st_mtime_ns
            L.models_payload()                                   # nichts neues -> kein Schreiben
            self.assertEqual(ran_file.stat().st_mtime_ns, stamp)
            self.assertFalse(ran_file.with_suffix(".tmp").exists())   # atomisch: keine Temp-Reste
        finally:
            for k, v in saved.items():
                setattr(L, k, v)

    def _config_start_env(self):
        """Shared env for the apply-on-start tests: a Basalt config with one entry (max-running 4)
        in the temp dir, exclusive lock on, Strata holding a model until it is stopped."""
        cfg = self.d / "basalt-config.json"
        cfg.write_text(json.dumps({"models": [{"model": "m.basalt", "alias": "A", "max-running": 4}]}), encoding="utf-8")
        state = {"strata_holds": True}
        L.ENGINE_EXCLUSIVE = True
        L.gpu_holders = lambda: {"strata_procs": (["x"] if state["strata_holds"] else []),
                                 "strata_serving": state["strata_holds"],
                                 "strata_holds": state["strata_holds"], "basalt_holds": False}
        L.basalt_config_files = lambda: [cfg]
        L.metrics = lambda lang="de": {"gpu": {"ok": True, "total_mib": 16303, "used_mib": 100}}
        L.DRY_RUN = False
        self.use_helper((0, self.selected(), ""), wait=(0, {"ok": True}, ""))

        def stop_strata(kind, model=None):
            state["strata_holds"] = False
            return {"ok": True, "message": "Strata gestoppt"}

        L.act_strata = stop_strata
        L.wait_port = lambda *a, **k: True
        return cfg

    def test_apply_on_start_waits_for_confirm_then_writes_once(self):
        # 28.12.: apply happens right before the real start. needs_confirm (not confirmed yet)
        # must leave the config alone; the confirmed start writes it exactly once.
        cfg = self._config_start_env()
        body = {"engine": "basalt", "model": "m.basalt", "config_decided": 1,
                "config_apply": {"max-running": 1}}
        r = L.act_model_start(body)                                   # Strata holds -> confirm first
        self.assertTrue(r.get("needs_confirm"), r)
        self.assertEqual(json.loads(cfg.read_text(encoding="utf-8"))["models"][0]["max-running"], 4)
        self.assertFalse([p for p in self.d.iterdir() if ".bak-" in p.name])
        body["unload_other"] = True
        r = L.act_model_start(body)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(json.loads(cfg.read_text(encoding="utf-8"))["models"][0]["max-running"], 1)
        self.assertEqual(len([p for p in self.d.iterdir() if ".bak-" in p.name]), 1)   # exactly one backup
        self.assertEqual(self.service_calls.count("start"), 1)

    def test_apply_on_start_dry_run_writes_nothing(self):
        cfg = self._config_start_env()
        L.DRY_RUN = True
        r = L.act_model_start({"engine": "basalt", "model": "m.basalt", "config_decided": 1,
                               "unload_other": True, "config_apply": {"max-running": 1}})
        self.assertTrue(r.get("dry_run"), r)
        self.assertEqual(json.loads(cfg.read_text(encoding="utf-8"))["models"][0]["max-running"], 4)
        self.assertFalse([p for p in self.d.iterdir() if ".bak-" in p.name])
        self.assertEqual(self.service_calls, [])

    def test_act_basalt_rejects_unknown_lever_before_start(self):
        # the whitelist check runs inside act_basalt before anything starts and before anything is written
        L.DRY_RUN = False   # the test config runs dry_run: apply would skip the whitelist otherwise
        self.use_helper((0, self.selected(), ""))
        r = L.act_basalt("start", "m.basalt", {"kv": "q4_0"})
        self.assertFalse(r["ok"])
        self.assertIn("Unbekannte Config-Aenderung", r["message"])
        self.assertEqual(self.service_calls, [])

    @staticmethod
    def selected(**changes):
        result = {
            "ok": True, "alias": "test", "path": "test.basalt",
            "already_loaded": False, "need_start": True, "need_switch": False,
        }
        result.update(changes)
        return result

    def use_helper(self, select, load=None, wait=None):
        responses = {"select": select}
        if load is not None:
            responses["load"] = load
        if wait is not None:
            responses["wait"] = wait
        L.basalt_helper = lambda *args, **kwargs: responses[args[0]]

    def test_running_server_refuses_other_model(self):
        # 29.12.: no in-place switch; no "load" response here, so a load call would raise KeyError
        for kind in ("start", "switch"):
            for loaded, de, en in (
                    ("Qwen-3.5", "Basalt laeuft noch mit Qwen-3.5. Bitte zuerst stoppen, dann test starten.",
                     "Basalt is still running with Qwen-3.5. Please stop it first, then start test."),
                    (None, "hat aber kein Modell geladen", "has no model loaded")):
                self.use_helper((0, self.selected(need_start=False, need_switch=True, loaded=loaded), ""))
                with unittest.mock.patch.object(L, "apply_basalt_config_changes") as apply:
                    result = L.act_basalt(kind, "m.basalt", {"kv": "q4_0"})
                apply.assert_not_called()      # a refused start never changes the config
                self.assertFalse(result["ok"])
                self.assertIn(de, result["message"])
                self.assertIn(en, L.tr(result["message"], "en"))
                self.assertEqual(self.service_calls, [])

    def test_failed_wait_returns_error(self):
        self.use_helper(
            (0, self.selected(), ""),
            wait=(1, {"ok": False}, ""),
        )
        result = L.act_basalt("start", "m.basalt")
        self.assertFalse(result["ok"])
        self.assertIn("Modell wurde nicht geladen", result["message"])
        self.assertEqual(self.service_calls, ["start"])

    def test_successful_wait_returns_success(self):
        self.use_helper(
            (0, self.selected(), ""),
            wait=(0, {"ok": True}, ""),
        )
        result = L.act_basalt("start", "m.basalt")
        self.assertTrue(result["ok"])
        self.assertEqual(self.service_calls, ["start"])

    def test_helper_requires_loaded_confirmation(self):
        spec = importlib.util.spec_from_file_location(
            "basalt_model_template_for_test",
            self.ROOT / "templates" / "basalt" / "basalt-model.py",
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.abort_if_strata = lambda need_gpu: None
        module.loaded_id = lambda: None
        module.ev = lambda *args, **kwargs: None
        output = []
        module.out_json = output.append
        args = SimpleNamespace(alias="test")

        module.post_load = lambda alias: (200, {})
        module.wait_loaded = lambda alias: (False, None)
        self.assertEqual(module.cmd_load(args), 3)
        self.assertFalse(output[-1]["ok"])

        output.clear()
        module.wait_loaded = lambda alias: (True, "test")
        self.assertEqual(module.cmd_load(args), 0)
        self.assertTrue(output[-1]["ok"])

        output.clear()
        module.post_load = lambda alias: (503, {})
        wait_calls = []

        def unexpected_wait(alias):
            wait_calls.append(alias)
            return True, "test"

        module.wait_loaded = unexpected_wait
        self.assertEqual(module.cmd_load(args), 3)
        self.assertFalse(output[-1]["ok"])
        self.assertEqual(wait_calls, [])


class Mock:
    def __init__(self, typ, models, loaded=()):
        self.typ, self.models, self.loaded, self.calls = typ, dict(models), list(loaded), []
        mock = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                d = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(d)))
                self.end_headers()
                self.wfile.write(d)

            def do_GET(self):
                mock.calls.append(("GET", self.path, None))
                self._send(*mock.get(self.path))

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"null")
                mock.calls.append(("POST", self.path, body))
                self._send(*mock.post(self.path, body))

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def get(self, p):
        t, M = self.typ, self.models
        if t == "ollama" and p == "/api/ps":
            return 200, {"models": [{"name": m, "size_vram": M[m]} for m in self.loaded]}
        if t == "ollama" and p == "/api/tags":
            return 200, {"models": [{"name": m, "size": s} for m, s in M.items()]}
        if t == "lmstudio" and p == "/api/v1/models":
            return 200, {"models": [{"key": m, "type": "llm", "size_bytes": s,
                                     "loaded_instances": [{"id": m}] if m in self.loaded else []} for m, s in M.items()]}
        if t == "llamaswap" and p == "/running":
            return 200, {"running": [{"model": m, "state": "ready"} for m in self.loaded]}
        if t in ("llamaswap", "openai") and p == "/v1/models":
            return 200, {"object": "list", "data": [{"id": m} for m in M]}
        return 404, {}

    def post(self, p, b):
        t = self.typ
        if t == "ollama" and p == "/api/generate":
            if b.get("keep_alive") == 0:
                self.loaded = [m for m in self.loaded if m != b["model"]]
            elif b["model"] in self.models:
                self.loaded = [b["model"]]
            else:
                return 404, {}
            return 200, {"done": True}
        if t == "lmstudio" and p == "/api/v1/models/load":
            self.loaded = [b["model"]]
            return 200, {"instance_id": b["model"], "status": "loaded"}
        if t == "lmstudio" and p == "/api/v1/models/unload":
            self.loaded = [m for m in self.loaded if m != b["instance_id"]]
            return 200, {"instance_id": b["instance_id"]}
        if t == "llamaswap" and p == "/v1/chat/completions":
            self.loaded = [b["model"]]
            return 200, {"choices": [{"message": {"content": "ok"}}]}
        if t == "llamaswap" and p == "/api/models/unload":
            self.loaded = []
            return 200, {"msg": "ok"}
        return 404, {}

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()


GIB = 2**30


class Engines(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ol = Mock("ollama", {"qwen3:8b": 5 * GIB, "huge:70b": 40 * GIB}, loaded=["qwen3:8b"])
        cls.lm = Mock("lmstudio", {"gemma-3-12b": 7 * GIB})
        cls.sw = Mock("llamaswap", {"coder": 0, "chat": 0})
        cls.oa = Mock("openai", {"served-model": 0})
        cls._gh = L.gpu_holders
        cls._st = L.act_strata, L.act_basalt
        L.gpu_holders = lambda: {"strata_procs": [], "strata_serving": False, "strata_holds": False, "basalt_holds": False}

        def never(*a, **k):
            raise AssertionError("must not start/stop Basalt or Strata in tests")
        L.act_strata = L.act_basalt = never
        # Do not touch a live Basalt/Strata on this machine (read-only health checks included).
        cls._http_get = L.http_get
        cls._strata_model = L.strata_model
        def http_get(url, *a, **k):
            u = str(url)
            if f":{L.PORTS['basalt']}" in u or f":{L.PORTS['strata']}" in u:
                return 0, b""
            return cls._http_get(url, *a, **k)
        L.http_get = http_get
        L.strata_model = lambda: {}
        L.ENGINES[:] = []
        L._order_fix()

    @classmethod
    def tearDownClass(cls):
        for m in (cls.ol, cls.lm, cls.sw, cls.oa):
            m.stop()
        L.gpu_holders = cls._gh
        L.act_strata, L.act_basalt = cls._st
        L.http_get = cls._http_get
        L.strata_model = cls._strata_model
        L.ENGINES[:] = []
        L._order_fix()
        L.DRY_RUN = True

    def setUp(self):
        L.DRY_RUN = True

    def add(self, typ, port, name=None):
        r = L.sources_engine({"op": "add", "type": typ, "name": name or typ, "base_url": f"http://127.0.0.1:{port}"})
        self.assertTrue(r["ok"], r)
        return r["id"]

    def test_1_validation(self):
        bad = [{"type": "shell", "name": "x", "base_url": "http://127.0.0.1:1"},
               {"type": "ollama", "name": "x", "base_url": "http://192.168.1.5:11434"},
               {"type": "ollama", "name": "x", "base_url": "https://127.0.0.1:11434"},
               {"type": "ollama", "name": "x", "base_url": "http://127.0.0.1:11434/api"},
               {"type": "ollama", "name": "x", "base_url": "http://127.0.0.1:70000"},
               {"type": "ollama", "name": "x", "base_url": f"http://127.0.0.1:{L.PORT}"},
               {"type": "ollama", "name": "<script>", "base_url": "http://127.0.0.1:11434"},
               {"type": "ollama", "name": "", "base_url": "http://127.0.0.1:11434"},
               {"type": "ollama", "name": "x", "base_url": "http://127.0.0.1:11434", "api_key_file": "relative.txt"},
               {"type": "ollama", "name": "x", "base_url": "http://127.0.0.1:11434", "command": "calc.exe",
                "api_key_file": str(TMP / "missing.txt")}]
        for b in bad:
            self.assertFalse(L.sources_engine({"op": "add", **b})["ok"], b)
        self.assertFalse(L.sources_engine({"op": "run"})["ok"])
        self.assertEqual(L.ENGINES, [])

    def test_2_add_probe_dry_run(self):
        oid = self.add("ollama", self.ol.port, "WSL Ollama")
        self.assertEqual(oid, "ollama-1")
        cfg = json.loads((TMP / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["engines"][0]["base_url"], f"http://127.0.0.1:{self.ol.port}")
        self.assertNotIn("command", json.dumps(cfg["engines"]))
        self.assertFalse(L.sources_engine({"op": "add", "type": "ollama", "name": "dup",
                                           "base_url": f"http://localhost:{self.ol.port}/"})["ok"])   # same port twice
        e = L.engine_by_id(oid)
        pr = L.engine_probe(e, full=True)
        self.assertTrue(pr["up"])
        self.assertEqual(pr["loaded"], ["qwen3:8b"])
        self.assertEqual({m["id"] for m in pr["models"]}, {"qwen3:8b", "huge:70b"})
        self.assertEqual(pr["vram_mib"], 5 * 1024)
        # dry run: plans only, nothing is sent
        n = len(self.ol.calls)
        r = L.act_engine_unload({"engine": oid})
        self.assertTrue(r["dry_run"])
        self.assertIn('"keep_alive": 0', r["message"])
        self.assertFalse([c for c in self.ol.calls[n:] if c[0] == "POST"])
        r = L.act_engine_load({"engine": oid, "model": "huge:70b", "unload_other": True})  # VRAM check warns only
        self.assertTrue(r["ok"] and r["dry_run"], r)
        self.assertIn("16303 MiB", r["warning"])
        self.assertIn("parts may run in RAM", L.tr(r["message"], "en"))
        self.assertFalse(L.act_engine_load({"engine": oid, "model": "nope"})["ok"])
        self.assertEqual(L.ENGINES[0]["id"], oid)
        self.assertIn(oid, L.sources_payload(True)["sources"][-1]["id"])
        self.assertTrue(any(x["id"] == oid for x in L.models_payload()["engines"]))

    def test_3_exclusive_real_paths_against_mocks(self):
        lid = self.add("lmstudio", self.lm.port)
        sid = self.add("llamaswap", self.sw.port)
        oid = "ollama-1"
        # LM Studio load while Ollama holds a model -> confirm first
        r = L.act_engine_load({"engine": lid, "model": "gemma-3-12b"})
        self.assertTrue(r.get("needs_confirm"), r)
        self.assertEqual(r["others"], ["WSL Ollama"])
        r = L.act_engine_load({"engine": lid, "model": "gemma-3-12b", "unload_other": True})
        self.assertTrue(r["dry_run"])
        self.assertIn("/api/v1/models/load", r["message"])
        self.assertEqual(self.ol.loaded, ["qwen3:8b"])      # still untouched
        # now the real code paths, only against the mocks
        L.DRY_RUN = False
        r = L.act_engine_load({"engine": lid, "model": "gemma-3-12b", "unload_other": True})
        self.assertTrue(r["ok"], r)
        self.assertEqual((self.ol.loaded, self.lm.loaded), ([], ["gemma-3-12b"]))
        self.assertIn(("POST", "/api/generate", {"model": "qwen3:8b", "keep_alive": 0}), self.ol.calls)
        r = L.act_engine_load({"engine": sid, "model": "coder", "unload_other": True})
        self.assertTrue(r["ok"], r)
        self.assertEqual((self.lm.loaded, self.sw.loaded), ([], ["coder"]))
        self.assertIn(("POST", "/api/v1/models/unload", {"instance_id": "gemma-3-12b"}), self.lm.calls)
        r = L.act_engine_load({"engine": oid, "model": "qwen3:8b", "unload_other": True})
        self.assertTrue(r["ok"], r)
        self.assertEqual((self.sw.loaded, self.ol.loaded), ([], ["qwen3:8b"]))
        self.assertIn(("POST", "/api/models/unload", None), self.sw.calls)
        self.assertIn(("POST", "/api/generate", {"model": "qwen3:8b", "prompt": "", "keep_alive": -1}), self.ol.calls)
        L.DRY_RUN = True
        r = L.speed_test()                                  # falls back to the user-added engine
        self.assertEqual((r.get("engine"), r.get("model"), r.get("dry_run")), ("WSL Ollama", "qwen3:8b", True), r)
        L.DRY_RUN = False
        r = L.act_engine_unload({"engine": oid})
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.ol.loaded, [])
        # an OpenAI-compatible server cannot be unloaded from here -> it blocks loads elsewhere
        aid = self.add("openai", self.oa.port)
        self.assertFalse(L.act_engine_load({"engine": aid, "model": "served-model"})["ok"])   # no load for this type
        r = L.act_engine_load({"engine": oid, "model": "qwen3:8b", "unload_other": True})
        self.assertFalse(r["ok"])
        self.assertIn("Gesperrt", r["message"])
        self.assertEqual(self.ol.loaded, [])
        self.assertIn("Locked", L.tr(r["message"], "en"))
        self.assertTrue(L.sources_engine({"op": "delete", "id": aid})["ok"])
        L.DRY_RUN = True

    def test_4_edit_delete_sources_state(self):
        ids = L.source_ids()
        self.assertIn("ollama-1", ids)
        order = list(reversed(ids))
        r = L.sources_set_state({"order": order, "enabled": {"ollama-1": False}})
        self.assertTrue(r["ok"], r)
        self.assertFalse(L.source_enabled("ollama-1"))
        self.assertNotIn("ollama-1", [e["id"] for e in L.engines_status()])
        self.assertFalse(L.sources_set_state({"order": order + ["evil"], "enabled": {}})["ok"])
        r = L.sources_engine({"op": "edit", "id": "ollama-1", "name": "Ollama (WSL)", "base_url": f"http://localhost:{self.ol.port}"})
        self.assertTrue(r["ok"], r)
        self.assertEqual(L.engine_by_id("ollama-1")["base_url"], f"http://localhost:{self.ol.port}")
        self.assertFalse(L.sources_engine({"op": "edit", "id": "ollama-1", "name": "x", "base_url": "http://example.com:80"})["ok"])
        for eid in [e["id"] for e in list(L.ENGINES)]:
            self.assertTrue(L.sources_engine({"op": "delete", "id": eid})["ok"])
        cfg = json.loads((TMP / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["engines"], [])
        self.assertNotIn("ollama-1", cfg["sources"]["order"])
        self.assertEqual(sorted(L.source_ids()), sorted(L.SOURCE_TYPES))
        self.assertTrue(len(list(TMP.glob("config.json.bak-*"))) >= 5)


    def test_5_exclusivity_switch(self):
        self.assertFalse(L.sources_exclusive({"exclusive": "no"})["ok"])
        self.assertTrue(L.ENGINE_EXCLUSIVE)
        oid, lid = self.add("ollama", self.ol.port), self.add("lmstudio", self.lm.port)
        self.ol.loaded, self.lm.loaded = ["qwen3:8b"], []
        r = L.sources_exclusive({"exclusive": False})
        self.assertTrue(r["ok"], r)
        cfg = json.loads((TMP / "config.json").read_text(encoding="utf-8"))
        self.assertIs(cfg["engine_exclusive"], False)
        self.assertFalse(L.models_payload()["exclusive"])
        # off: nothing is stopped or unloaded, both engines hold a model
        L.DRY_RUN = False
        r = L.act_engine_load({"engine": lid, "model": "gemma-3-12b"})
        self.assertTrue(r["ok"], r)
        self.assertNotIn("needs_confirm", r)
        self.assertEqual((self.ol.loaded, self.lm.loaded), (["qwen3:8b"], ["gemma-3-12b"]))
        self.assertIsNone(r["warning"])
        # VRAM check warns only (in use + estimate > total), never blocks
        met = L.metrics
        L.metrics = lambda lang="de": {"gpu": {"ok": True, "used_mib": 12000, "total_mib": 16303}, "ram": {}}
        try:
            self.lm.loaded = []
            r = L.act_engine_load({"engine": lid, "model": "gemma-3-12b"})
            self.assertTrue(r["ok"], r)
            self.assertIn("Warnung: VRAM knapp", r["message"])
            self.assertIn("Warning: VRAM tight", L.tr(r["message"], "en"))
            L.DRY_RUN = True
            r = L.act_engine_load({"engine": oid, "model": "huge:70b"})              # larger than the GPU: warns only
            self.assertTrue(r["ok"] and r.get("dry_run"), r)
            self.assertIn("Warnung: VRAM knapp", r["message"])
        finally:
            L.metrics = met
        # Basalt while Strata holds a model: no confirm, Strata is not stopped (dry run)
        L.DRY_RUN = True
        gh = L.gpu_holders
        L.gpu_holders = lambda: {"strata_procs": [], "strata_serving": True, "strata_holds": True, "basalt_holds": False}
        try:
            (L.BASALT_MODELS / "m.basalt").write_bytes(b"x" * 1024)
            r = L.act_model_start({"engine": "basalt", "model": "m.basalt"})
            self.assertTrue(r.get("dry_run"), r)
            self.assertNotIn("Strata wuerde gestoppt", r["message"])
            self.assertTrue(L.sources_exclusive({"exclusive": True})["ok"])
            self.assertTrue(L.act_model_start({"engine": "basalt", "model": "m.basalt"}).get("needs_confirm"))
        finally:
            L.gpu_holders = gh
        for eid in (oid, lid):
            L.sources_engine({"op": "delete", "id": eid})
        self.assertIs(json.loads((TMP / "config.json").read_text(encoding="utf-8"))["engine_exclusive"], True)


    def test_6_status_tiles(self):
        bad = [("http", "http://192.168.1.5:80/"), ("http", "https://127.0.0.1:443/"), ("http", "http://127.0.0.1/"),
               ("http", "http://127.0.0.1:80/../x"), ("http", "http://127.0.0.1:80/a b"), ("http", "http://evil.com@127.0.0.1:80/"),
               ("tcp", "10.0.0.1:22"), ("tcp", "127.0.0.1:99999"), ("service", "Spooler & calc"), ("service", "-x"),
               ("service", 'a"b'), ("process", "calc"), ("process", "a b.exe"), ("process", "x.exe;calc.exe"),
               ("shell", "calc.exe")]
        for typ, tgt in bad:
            self.assertFalse(L.sources_tile({"op": "add", "type": typ, "name": "x", "target": tgt})["ok"], (typ, tgt))
        self.assertFalse(L.sources_tile({"op": "add", "type": "tcp", "name": "x", "target": "1", "expect": "200"})["ok"])
        self.assertFalse(L.sources_tile({"op": "add", "type": "http", "name": "x", "target": f"http://127.0.0.1:{self.oa.port}/", "expect": "abc"})["ok"])
        self.assertEqual(L.TILES, [])
        r = L.sources_tile({"op": "add", "type": "http", "name": "Mock", "target": f"http://127.0.0.1:{self.oa.port}/v1/models"})
        self.assertTrue(r["ok"], r)
        h = r["id"]
        r = L.sources_tile({"op": "add", "type": "http", "name": "Mock 404", "target": f"http://localhost:{self.oa.port}/", "expect": "404"})
        h404 = r["id"]
        tcp = L.sources_tile({"op": "add", "type": "tcp", "name": "Port", "target": str(self.oa.port)})["id"]
        with socket.socket() as so:
            so.bind(("127.0.0.1", 0))
            free = so.getsockname()[1]
        closed = L.sources_tile({"op": "add", "type": "tcp", "name": "Closed", "target": f"127.0.0.1:{free}"})["id"]
        calls = []
        run = L.run
        L.run = lambda cmd, timeout=120, **k: (calls.append(cmd), (0, "STATE              : 4  RUNNING" if cmd[0] == "sc.exe" else '"ollama.exe","123"'))[1]
        try:
            svc = L.sources_tile({"op": "add", "type": "service", "name": "Spooler", "target": "Spooler"})["id"]
            prc = L.sources_tile({"op": "add", "type": "process", "name": "Ollama", "target": "ollama.exe"})["id"]
            st = {x["id"]: x for x in L.tiles_status()}
        finally:
            L.run = run
        self.assertEqual(st[h]["light"], "green")
        self.assertIsNotNone(st[h]["ms"])
        self.assertEqual(st[h404]["light"], "green")
        self.assertEqual(st[tcp]["light"], "green")
        self.assertEqual(st[closed]["light"], "off")
        self.assertEqual((st[svc]["light"], st[prc]["light"]), ("green", "green"))
        self.assertIn(["sc.exe", "query", "Spooler"], calls)          # argument list, no shell
        self.assertIn(["tasklist.exe", "/FI", "IMAGENAME eq ollama.exe", "/NH", "/FO", "CSV"], calls)
        cfg = json.loads((TMP / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(len(cfg["tiles"]), 6)
        self.assertNotIn("command", json.dumps(cfg["tiles"]))
        # admins can disable and reorder tiles like other sources
        ids = L.source_ids()
        self.assertTrue(L.sources_set_state({"order": list(reversed(ids)), "enabled": {closed: False}})["ok"])
        self.assertNotIn(closed, [x["id"] for x in L.tiles_status()])
        self.assertTrue(any(x.get("tile") for x in L.sources_payload(False)["sources"]))
        self.assertNotIn("fields", next(x for x in L.sources_payload(False)["sources"] if x.get("tile")))
        self.assertTrue(L.sources_tile({"op": "edit", "id": h, "name": "Renamed", "target": f"http://127.0.0.1:{self.oa.port}/"})["ok"])
        self.assertFalse(L.sources_tile({"op": "edit", "id": h, "name": "x", "target": "http://example.com:80/"})["ok"])
        for tid in [t["id"] for t in list(L.TILES)]:
            self.assertTrue(L.sources_tile({"op": "delete", "id": tid})["ok"])
        self.assertEqual(json.loads((TMP / "config.json").read_text(encoding="utf-8"))["tiles"], [])
        self.assertIn("Invalid service name", L.tr(L.sources_tile({"op": "add", "type": "service", "name": "x", "target": "a;b"})["message"], "en"))



class ExclusiveHttp(unittest.TestCase):
    """In-process HTTP tests: admin from a remote IP may toggle the lock, family gets 403."""

    @classmethod
    def setUpClass(cls):
        cls._nets = list(L.ALLOWED_NETS)
        L.ALLOWED_NETS.append(__import__("ipaddress").ip_network("192.168.0.0/16"))
        cls._own = L.own_ips
        L.own_ips = lambda: {"192.168.1.10"}

        class H(L.Handler):
            def client_ip(self):
                return (self.headers.get("X-Test-Client-IP") or super().client_ip()).strip()

        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        cls.srv.daemon_threads = True
        cls.port = cls.srv.server_address[1]
        cls.th = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.th.start()
        cls.host = f"127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        L.ALLOWED_NETS[:] = cls._nets
        L.own_ips = cls._own

    def setUp(self):
        L.ENGINE_EXCLUSIVE = True
        L.SESSIONS.clear()
        L.devices_save({"devices": []})
        self._ex = L.ENGINE_EXCLUSIVE

    def tearDown(self):
        L.ENGINE_EXCLUSIVE = True
        def mut(d):
            d["engine_exclusive"] = True
        try:
            L.config_write(mut)
        except Exception:
            pass

    def _dev(self, role, label, ip="192.168.1.20"):
        tok = secrets.token_urlsafe(32)
        dev_id = secrets.token_hex(6)
        L.devices_save({"devices": [{"id": dev_id, "label": label, "hash": L._sha(tok),
                                     "created": "x", "created_ip": ip, "last_seen": "", "last_seen_ts": 0,
                                     "last_ip": ip, "role": role}]})
        sess, s = L.session_new(False, dev_id)
        return tok, sess, s

    def _req(self, method, path, body=None, headers=None, ip="127.0.0.1"):
        h = {"Host": self.host, "X-Test-Client-IP": ip}
        h.update(headers or {})
        c = HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        return r.status, dict((k.lower(), v) for k, v in r.getheaders()), data

    def _post_ex(self, exclusive, tok, sess, csrf, ip, origin=None):
        import json as _json
        h = {"Content-Type": "application/json", "X-CSRF-Token": csrf,
             "Cookie": f"aib_device={tok}; aib_session={sess}"}
        if origin is not None:
            h["Origin"] = origin
        return self._req("POST", "/api/sources/exclusive", _json.dumps({"exclusive": exclusive}), h, ip)

    def test_family_remote_gets_403(self):
        import json as _json
        tok, sess, s = self._dev("family", "Tablet")
        st, hdr, data = self._post_ex(False, tok, sess, s["csrf"], "192.168.1.20",
                                      origin=f"http://{self.host}")
        self.assertEqual(st, 403, data)
        self.assertFalse(_json.loads(data).get("ok"))
        self.assertTrue(L.ENGINE_EXCLUSIVE)

    def test_family_start_strips_config_apply(self):
        # 28.12.: a family device may start models (when allowed) but must never rewrite the
        # Basalt config: the handler strips config_apply and sets config_decided before the action.
        import json as _json
        tok, sess, s = self._dev("family", "Tablet")
        d = Path(tempfile.mkdtemp(prefix="fam-start-", dir=str(TMP)))
        (d / "m.basalt").write_text("x", encoding="utf-8")
        cfg = d / "basalt-config.json"
        cfg.write_text(_json.dumps({"models": [{"model": "m.basalt", "alias": "A", "max-running": 4}]}), encoding="utf-8")
        # the strip helper itself: family loses the levers and the dialog, admin passes through
        b = {"action": "model_start", "config_apply": {"max-running": 1}}
        fb = L.action_body_for_role("model_start", b, "family")
        self.assertNotIn("config_apply", fb)
        self.assertEqual(fb["config_decided"], 1)
        self.assertEqual(L.action_body_for_role("model_start", b, "admin"), b)
        self.assertEqual(L.action_body_for_role("basalt_stop", b, "family"), b)   # not a model action -> untouched
        captured = {}
        saved = {k: getattr(L, k) for k in ("FAMILY_CAN_START_MODELS", "BASALT_MODELS", "basalt_config_files",
                                            "metrics", "gpu_holders", "act_basalt", "DRY_RUN", "ENGINE_EXCLUSIVE")}
        try:
            L.FAMILY_CAN_START_MODELS = True
            L.DRY_RUN = False          # the test config runs dry_run: do_load would be skipped otherwise
            L.ENGINE_EXCLUSIVE = False # no real engine probes on this machine
            L.BASALT_MODELS = d
            L.basalt_config_files = lambda: [cfg]
            L.metrics = lambda lang="de": {"gpu": {"ok": True, "total_mib": 16303, "used_mib": 100}}
            L.gpu_holders = lambda: {"strata_procs": [], "strata_serving": False,
                                     "strata_holds": False, "basalt_holds": False}

            def fake_act(kind, model_file, config_changes=None):
                captured["changes"] = config_changes
                return {"ok": True, "message": "gestartet"}

            L.act_basalt = fake_act
            body = {"action": "model_start", "engine": "basalt", "model": "m.basalt",
                    "config_apply": {"max-running": 1}}
            st, hdr, data = self._req("POST", "/api/action", _json.dumps(body),
                                      {"Content-Type": "application/json", "X-CSRF-Token": s["csrf"],
                                       "Origin": f"http://{self.host}",
                                       "Cookie": f"aib_device={tok}; aib_session={sess}"},
                                      "192.168.1.20")
            self.assertEqual(st, 200, data)
            self.assertTrue(_json.loads(data).get("ok"), data)
            self.assertIsNone(captured.get("changes", "missing"))    # stripped: act_basalt gets no levers
            self.assertEqual(_json.loads(cfg.read_text(encoding="utf-8"))["models"][0]["max-running"], 4)
            self.assertFalse([p for p in d.iterdir() if ".bak-" in p.name])
        finally:
            for k, v in saved.items():
                setattr(L, k, v)

    def test_admin_remote_ok_and_logs_name(self):
        import json as _json
        tok, sess, s = self._dev("admin", "Phone")
        st, hdr, data = self._post_ex(False, tok, sess, s["csrf"], "192.168.1.20",
                                      origin=f"http://{self.host}")
        self.assertEqual(st, 200, data)
        j = _json.loads(data)
        self.assertTrue(j["ok"], j)
        self.assertIs(j["exclusive"], False)
        self.assertFalse(L.ENGINE_EXCLUSIVE)
        log = (L.ACTION_LOG.read_text(encoding="utf-8") if L.ACTION_LOG.exists() else "")
        self.assertIn("Engine-Sperre aus von Phone", log)
        cfg = _json.loads((TMP / "config.json").read_text(encoding="utf-8"))
        self.assertIs(cfg["engine_exclusive"], False)
        # engine edits stay localhost-only
        st, hdr, data = self._req("POST", "/api/sources/engine",
                                  _json.dumps({"op": "add", "type": "ollama", "name": "x",
                                               "base_url": "http://127.0.0.1:11434"}),
                                  {"Content-Type": "application/json", "X-CSRF-Token": s["csrf"],
                                   "Origin": f"http://{self.host}",
                                   "Cookie": f"aib_device={tok}; aib_session={sess}"},
                                  "192.168.1.20")
        self.assertEqual(st, 403)
        # CSRF still required
        st, hdr, data = self._post_ex(True, tok, sess, "wrong-csrf-token-value-xxx", "192.168.1.20",
                                      origin=f"http://{self.host}")
        self.assertEqual(st, 403)
        self.assertFalse(L.ENGINE_EXCLUSIVE)  # unchanged by the bad CSRF
        # good request turns the lock back on
        st, hdr, data = self._post_ex(True, tok, sess, s["csrf"], "192.168.1.20",
                                      origin=f"http://{self.host}")
        self.assertEqual(st, 200)
        self.assertTrue(_json.loads(data)["ok"])
        self.assertTrue(L.ENGINE_EXCLUSIVE)

    def test_transcribe_admin_needs_setup(self):
        # the test config has no chat.whisper: the endpoint says so instead of failing obscurely
        import json as _json
        tok, sess, s = self._dev("admin", "Phone")
        h = {"Content-Type": "application/json", "X-CSRF-Token": s["csrf"],
             "Cookie": f"aib_device={tok}; aib_session={sess}"}
        st, hdr, data = self._req("POST", "/api/chat/transcribe", _json.dumps({"audio": "aGVsbG8="}), h,
                                  "192.168.1.20")
        self.assertEqual(st, 503, data)
        self.assertEqual(_json.loads(data).get("code"), "whisper_missing")

    def test_transcribe_family_blocked(self):
        # family devices: chat is off per device by default, and voice input is admin-only
        import json as _json
        tok, sess, s = self._dev("family", "Tablet")
        h = {"Content-Type": "application/json", "X-CSRF-Token": s["csrf"],
             "Cookie": f"aib_device={tok}; aib_session={sess}"}
        st, hdr, data = self._req("POST", "/api/chat/transcribe", _json.dumps({"audio": "aGVsbG8="}), h,
                                  "192.168.1.20")
        self.assertEqual(st, 403, data)

    def test_pair_page_hint_on_own_lan_ip(self):
        st, hdr, data = self._req("GET", "/pair", headers={"Accept-Language": "de"}, ip="192.168.1.10")
        self.assertEqual(st, 200, data[:200])
        html = data.decode()
        self.assertIn("127.0.0.1:8097", html)
        self.assertIn("brauchst du keinen Code", html)
        st, hdr, data = self._req("GET", "/pair", headers={"Accept-Language": "de"}, ip="192.168.1.30")
        self.assertEqual(st, 200)
        self.assertNotIn("brauchst du keinen Code", data.decode())

    def test_restore_action_local_only(self):
        """28.12.: backup_restore runs only from the PC itself: a family device gets 403 (role),
        an admin device on the LAN gets 403 (not loopback, same check as device approval), and
        loopback passes the gate (dry run in the test config: plan only, nothing opens)."""
        import json as _json
        body = _json.dumps({"action": "backup_restore", "mode": "dry"})
        # family device on the LAN -> 403 by role
        tok, sess, s = self._dev("family", "Tablet")
        st, hdr, data = self._req("POST", "/api/action", body,
                                  {"Content-Type": "application/json", "X-CSRF-Token": s["csrf"],
                                   "Cookie": f"aib_device={tok}; aib_session={sess}",
                                   "Origin": f"http://{self.host}"}, "192.168.1.20")
        self.assertEqual(st, 403, data)
        self.assertFalse(_json.loads(data).get("ok"))
        # admin device on the LAN -> 403: the PC itself only
        tok, sess, s = self._dev("admin", "Laptop")
        st, hdr, data = self._req("POST", "/api/action", body,
                                  {"Content-Type": "application/json", "X-CSRF-Token": s["csrf"],
                                   "Cookie": f"aib_device={tok}; aib_session={sess}",
                                   "Origin": f"http://{self.host}"}, "192.168.1.20")
        self.assertEqual(st, 403, data)
        r = _json.loads(data)
        self.assertFalse(r.get("ok"))
        self.assertIn("PC", r.get("message", ""))
        # loopback (the PC itself) -> gate passes; DRY_RUN in the test config so nothing opens
        saved = L.RESTORE_SCRIPT
        try:
            L.RESTORE_SCRIPT = TMP / "backup.ps1"
            sess, s = L.session_new(True, None)
            st, hdr, data = self._req("POST", "/api/action", body,
                                      {"Content-Type": "application/json", "X-CSRF-Token": s["csrf"],
                                       "Cookie": f"aib_session={sess}",
                                       "Origin": f"http://{self.host}"}, "127.0.0.1")
            self.assertEqual(st, 200, data)
            r = _json.loads(data)
            self.assertTrue(r.get("dry_run"), r)
            self.assertIn("backup_restore", r.get("message", ""))
        finally:
            L.RESTORE_SCRIPT = saved


class DeviceKeyAuth(unittest.TestCase):
    """End to end, in process: per-device random keys instead of the shared password for paired devices.
    Remote clients are simulated with the X-Test-Client-IP header; loopback is the PC itself."""
    PHONE, TABLET = "192.168.1.20", "192.168.1.21"

    @classmethod
    def setUpClass(cls):
        import ipaddress
        cls._nets = list(L.ALLOWED_NETS)
        L.ALLOWED_NETS.append(ipaddress.ip_network("192.168.0.0/16"))

        class H(L.Handler):
            def client_ip(self):
                return (self.headers.get("X-Test-Client-IP") or super().client_ip()).strip()

        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        cls.srv.daemon_threads = True
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.host = f"127.0.0.1:{cls.port}"
        cls.pw = (TMP / "pw.txt").read_text(encoding="utf-8").strip()   # never printed

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        L.ALLOWED_NETS[:] = cls._nets

    def setUp(self):
        L.devices_save({"devices": []})
        L.PENDING.clear()
        L.PAIR_REQ.clear()
        L.SESSIONS.clear()
        L.FAILS.clear()
        L.GLOBAL_FAILS.clear()
        self.bodies = []          # every response body, to prove the key never leaks

    # ---- tiny browser
    class Client:
        def __init__(self, t, ip):
            self.t, self.ip, self.jar, self.last_headers = t, ip, {}, []

        def req(self, method, path, body=None, headers=None, cookies=True):
            h = {"Host": self.t.host, "X-Test-Client-IP": self.ip}
            if cookies and self.jar:
                h["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.jar.items())
            h.update(headers or {})
            c = HTTPConnection("127.0.0.1", self.t.port, timeout=15)
            c.request(method, path, body=body, headers=h)
            r = c.getresponse()
            data = r.read()
            self.last_headers = r.getheaders()
            for k, v in self.last_headers:
                if k.lower() == "set-cookie":
                    name, val = v.split(";")[0].split("=", 1)
                    if val and "Max-Age=0" not in v:
                        self.jar[name] = val
                    else:
                        self.jar.pop(name, None)
            self.t.bodies.append(data)
            return r.status, dict((k.lower(), v) for k, v in self.last_headers), data

        def set_cookies(self):
            return [v for k, v in self.last_headers if k.lower() == "set-cookie"]

        def post_json(self, path, obj, csrf):
            return self.req("POST", path, json.dumps(obj), {"Content-Type": "application/json", "X-CSRF-Token": csrf,
                                                             "Origin": f"http://{self.t.host}"})

        def post_form(self, path, fields):
            from urllib.parse import urlencode
            return self.req("POST", path, urlencode(fields), {"Content-Type": "application/x-www-form-urlencoded",
                                                              "Origin": f"http://{self.t.host}"})

    def client(self, ip):
        return self.Client(self, ip)

    def pc_session(self):
        """The PC itself (loopback): password sign-in, returns (client, csrf)."""
        import re
        pc = self.client("127.0.0.1")
        pc.req("GET", "/login")
        st, _h, _d = pc.post_form("/login", {"lcsrf": pc.jar["aib_lcsrf"], "password": self.pw})
        self.assertEqual(st, 303)
        _s, _h, d = pc.req("GET", "/")
        return pc, json.loads(re.search(r"const BOOT = (\{.*?\});\n", d.decode()).group(1))["csrf"]

    def pair(self, ip, role="admin", label="Test", via_pending=None):
        """Phone requests access, the PC approves with a role, the phone picks up its key. Returns the phone client."""
        ph = self.client(ip)
        ph.req("GET", "/pair")
        st, _h, d = ph.req("POST", "/pair/request", headers={"X-Login-CSRF": ph.jar["aib_lcsrf"]})
        self.assertEqual(st, 200, d)
        pid = [k for k, v in L.PENDING.items() if v["ip"] == ip and v["status"] == "pending"][-1]
        pc, csrf = self.pc_session()
        pc.post_form("/devices/approve", {"csrf": csrf, "id": pid, "label": label, "role": role})
        return ph, pc, csrf

    def pickup(self, ph):
        old = L.TLS_ENABLED
        L.TLS_ENABLED = True          # the flags of a real HTTPS instance
        try:
            return ph.req("GET", "/pair/status")
        finally:
            L.TLS_ENABLED = old

    def role_of(self, ph):
        import re
        st, _h, d = ph.req("GET", "/")
        self.assertEqual(st, 200)
        return json.loads(re.search(r"const BOOT = (\{.*?\});\n", d.decode()).group(1))

    # ---- tests
    def test_pairing_key_pickup_once_and_cookie_flags(self):
        ph, pc, csrf = self.pair(self.PHONE, "admin", "Phone")
        st, h, d = self.pickup(ph)
        self.assertEqual((st, json.loads(d)["status"]), (200, "approved"))
        key = ph.jar["aib_device"]
        self.assertGreaterEqual(len(key), 43)                       # token_urlsafe(32)
        ck = [c for c in ph.set_cookies() if c.startswith("aib_device=")][0]
        for flag in ("HttpOnly", "Secure", "SameSite=Strict", f"Max-Age={365 * 86400}"):
            self.assertIn(flag, ck)
        # the key is not in the response body, not in the device store (hash only) and not in the log
        self.assertNotIn(key.encode(), d)
        store = L.DEVICE_STORE.read_text(encoding="utf-8")
        self.assertNotIn(key, store)
        self.assertIn(L._sha(key), store)
        # pickup cannot be repeated: the pending request is gone
        ph2 = self.client(self.PHONE)
        ph2.jar["aib_pair"] = "x"          # even with the old pair cookie value
        for jar in ({"aib_pair": ph.jar.get("aib_pair", "")}, {}):
            c2 = self.client(self.PHONE)
            c2.jar.update(jar)
            st, h, d = c2.req("GET", "/pair/status")
            self.assertNotIn("aib_device", c2.jar)
            self.assertNotEqual(json.loads(d)["status"], "approved")

    def test_pickup_is_bound_to_the_request_secret(self):
        ph, pc, csrf = self.pair(self.PHONE, "admin", "Phone")
        pid = [k for k, v in L.PENDING.items() if v["status"] == "approved"][-1]
        thief = self.client(self.TABLET)
        for forged in (f"{pid}.wrong-secret-value", f"{pid}.", "nodot", f"{'0' * 16}.{'a' * 43}"):
            thief.jar["aib_pair"] = forged
            st, h, d = thief.req("GET", "/pair/status")
            self.assertNotIn("aib_device", thief.jar, forged)
            self.assertNotEqual(json.loads(d)["status"], "approved")
        st, h, d = self.pickup(ph)                                  # the rightful phone still gets it
        self.assertEqual(json.loads(d)["status"], "approved")
        self.assertIn("aib_device", ph.jar)

    def test_key_signs_in_without_password_and_enforces_role(self):
        for role in ("admin", "family"):
            L.devices_save({"devices": []}); L.PENDING.clear(); L.SESSIONS.clear()
            ph, pc, csrf = self.pair(self.PHONE, role, role)
            self.pickup(ph)
            # not signed in yet: the app redirects to /login, which signs the device in by its key (no password)
            st, h, _d = ph.req("GET", "/")
            self.assertEqual((st, h["location"]), (303, "/login"))
            st, h, _d = ph.req("GET", "/login")
            self.assertEqual((st, h["location"]), (303, "/"))
            self.assertIn("aib_session", ph.jar)
            boot = self.role_of(ph)
            self.assertEqual(boot["role"], role)
            self.assertNotIn(ph.jar["aib_device"].encode(), b"".join(self.bodies))
            st, _h, _d = ph.post_json("/api/action", {"action": "power_shutdown"}, boot["csrf"])
            self.assertEqual(st, 200 if role == "admin" else 403)   # dry run: nothing is shut down
            st, _h, _d = ph.req("GET", "/api/logs")
            self.assertEqual(st, 200 if role == "admin" else 403)
            # nobody on a remote device reaches /devices or role changes, not even an admin
            st, _h, _d = ph.req("GET", "/devices")
            self.assertEqual(st, 403)
            dev_id = L.devices_load()["devices"][0]["id"]
            st, _h, _d = ph.post_form("/devices/role", {"csrf": boot["csrf"], "id": dev_id, "role": "admin"})
            self.assertEqual(st, 403)
            st, _h, _d = ph.post_form("/devices/approve", {"csrf": boot["csrf"], "id": "x", "role": "admin"})
            self.assertEqual(st, 403)
            self.assertEqual(L.device_role(L.devices_load()["devices"][0]), role)
            # CSRF is still required
            st, _h, _d = ph.req("POST", "/api/action", json.dumps({"action": "owui_restart"}), {"Content-Type": "application/json"})
            self.assertEqual(st, 403)

    def test_revoke_kills_access_immediately(self):
        ph, pc, csrf = self.pair(self.PHONE, "admin", "Phone")
        self.pickup(ph)
        ph.req("GET", "/login")
        self.assertEqual(self.role_of(ph)["role"], "admin")
        dev_id = L.devices_load()["devices"][0]["id"]
        pc.post_form("/devices/revoke", {"csrf": csrf, "id": dev_id})
        self.assertEqual(L.devices_load()["devices"], [])
        st, h, _d = ph.req("GET", "/")                               # the live session is dead too
        self.assertEqual((st, h["location"]), (303, "/pair"))
        st, _h, _d = ph.req("GET", "/api/status")
        self.assertEqual(st, 401)
        st, h, _d = ph.req("GET", "/login")                          # and the key no longer signs in
        self.assertEqual((st, h["location"]), (303, "/pair"))
        self.assertNotIn("aib_session", [k for k, v in ph.set_cookies()] )

    def test_wrong_or_forged_keys_are_rejected(self):
        ph, pc, csrf = self.pair(self.PHONE, "admin", "Phone")
        self.pickup(ph)
        key = ph.jar["aib_device"]
        stored = L.devices_load()["devices"][0]["hash"]
        forged = ["x" * 43, key[:-1] + ("A" if key[-1] != "A" else "B"), key[:40], key + "x", stored,
                  L._sha(key), secrets.token_urlsafe(32), "", "a" * 500]
        for f in forged:
            c = self.client(self.TABLET)
            c.jar["aib_device"] = f
            st, h, _d = c.req("GET", "/login")
            self.assertEqual((st, h.get("location")), (303, "/pair"), f[:8])
            self.assertNotIn("aib_session", c.jar)
            st, _h, _d = c.req("GET", "/api/status")
            self.assertEqual(st, 401)
            st, _h, _d = c.post_json("/api/action", {"action": "owui_restart"}, "x" * 32)
            self.assertEqual(st, 403)
        # a valid key only works with a session that belongs to the same device
        other, pc2, _c = self.pair(self.TABLET, "family", "Tablet")
        self.pickup(other)
        ph.req("GET", "/login")
        other.jar["aib_session"] = ph.jar["aib_session"]             # session of the phone, key of the tablet
        st, h, _d = other.req("GET", "/")
        self.assertEqual((st, h["location"]), (303, "/login"))

    def test_ip_change_within_allowed_nets_needs_no_new_pairing(self):
        ph, pc, csrf = self.pair(self.PHONE, "admin", "Phone")
        self.pickup(ph)
        key = ph.jar["aib_device"]
        ph.req("GET", "/login")                                   # key sign-in -> session
        self.assertIn("aib_session", ph.jar)
        sess = ph.jar["aib_session"]
        first = L.devices_load()["devices"][0]
        self.assertEqual(first["last_ip"], self.PHONE)

        # same key, same session, new IP inside the allowed network: the session stays valid,
        # last_ip follows, and nothing new is paired
        mv = self.client(self.TABLET)
        mv.jar["aib_device"] = key
        mv.jar["aib_session"] = sess
        st, _h, _d = mv.req("GET", "/")
        self.assertEqual(st, 200)
        store = L.devices_load()
        self.assertEqual(len(store["devices"]), 1)                # no second device, no pending approval
        self.assertFalse(L.PENDING)
        self.assertEqual(store["devices"][0]["id"], first["id"])
        self.assertEqual(store["devices"][0]["last_ip"], self.TABLET)

        # an IP outside the allowed networks: 403 from the gate, no session cookie, last_ip stays
        far = self.client("203.0.113.5")                          # TEST-NET-3, never allowed here
        far.jar["aib_device"] = key
        far.jar["aib_session"] = sess
        st, _h, _d = far.req("GET", "/")
        self.assertEqual(st, 403)
        self.assertNotIn("aib_session", [c.split("=")[0] for c in far.set_cookies()])
        store = L.devices_load()
        self.assertEqual(len(store["devices"]), 1)
        self.assertEqual(store["devices"][0]["last_ip"], self.TABLET)
        self.assertFalse(L.PENDING)

    def test_password_is_only_an_admin_fallback_and_never_raises_the_role(self):
        from urllib.parse import urlencode
        ad, pc, csrf = self.pair(self.PHONE, "admin", "Admin")
        self.pickup(ad)
        fam, pc2, _c = self.pair(self.TABLET, "family", "Familie")
        self.pickup(fam)
        # sign out -> no automatic key sign-in until the user signs in again
        ad.req("GET", "/login")
        boot = self.role_of(ad)
        st, h, _d = ad.post_json("/logout", {}, boot["csrf"])
        self.assertEqual(st, 200)
        self.assertIn("aib_noauto", ad.jar)
        st, h, d = ad.req("GET", "/login")
        self.assertEqual(st, 200)
        self.assertIn(b'type="password"', d)                         # admin: optional password field
        self.assertNotIn("aib_session", ad.jar)
        # admin: correct password works, wrong one fails
        st, h, _d = ad.post_form("/login", {"lcsrf": ad.jar["aib_lcsrf"], "password": "wrong-" + self.pw})
        self.assertEqual(st, 401)
        st, h, _d = ad.post_form("/login", {"lcsrf": ad.jar["aib_lcsrf"], "password": self.pw})
        self.assertEqual((st, h["location"]), (303, "/"))
        self.assertEqual(self.role_of(ad)["role"], "admin")
        # admin: empty password = key sign-in
        ad.req("POST", "/logout", json.dumps({}), {"Content-Type": "application/json", "X-CSRF-Token": self.role_of(ad)["csrf"]})
        ad.jar.pop("aib_session", None)
        ad.req("GET", "/login")
        st, h, _d = ad.post_form("/login", {"lcsrf": ad.jar["aib_lcsrf"], "password": ""})
        self.assertEqual((st, h["location"]), (303, "/"))
        # family: the page has no password field and a password login is refused, even with the right password
        fam.req("GET", "/login")                                     # auto sign-in
        fb = self.role_of(fam)
        fam.post_json("/logout", {}, fb["csrf"])
        st, _h, d = fam.req("GET", "/login")
        self.assertEqual(st, 200)
        self.assertNotIn(b'type="password"', d)
        st, _h, _d = fam.post_form("/login", {"lcsrf": fam.jar["aib_lcsrf"], "password": self.pw})
        self.assertEqual(st, 403)
        self.assertNotIn("aib_session", fam.jar)
        st, _h, _d = fam.post_form("/login", {"lcsrf": fam.jar["aib_lcsrf"], "password": ""})   # own key still works
        self.assertEqual(st, 303)
        self.assertEqual(self.role_of(fam)["role"], "family")
        roles = {d["label"]: L.device_role(d) for d in L.devices_load()["devices"]}
        self.assertEqual(roles, {"Admin": "admin", "Familie": "family"})
        # a device that is not paired cannot sign in with the password at all
        stranger = self.client("192.168.1.99")
        stranger.req("GET", "/login")
        st, _h, _d = stranger.post_form("/login", {"lcsrf": stranger.jar.get("aib_lcsrf", "x"), "password": self.pw})
        self.assertIn(st, (303, 403))
        self.assertNotIn("aib_session", stranger.jar)
        st, _h, _d = stranger.req("GET", "/api/status")
        self.assertEqual(st, 401)

    def test_pc_itself_still_needs_the_password(self):
        pc = self.client("127.0.0.1")
        st, h, d = pc.req("GET", "/login")
        self.assertEqual(st, 200)
        self.assertIn(b'type="password"', d)
        st, _h, _d = pc.post_form("/login", {"lcsrf": pc.jar["aib_lcsrf"], "password": ""})
        self.assertEqual(st, 401)
        self.assertNotIn("aib_session", pc.jar)
        self.pc_session()

    def test_old_devices_keep_working(self):
        old_key = secrets.token_urlsafe(32)                          # how v0.1/v0.2 issued keys
        L.devices_save({"devices": [{"id": "abc123", "label": "Altes Phone", "hash": L._sha(old_key), "created": "x",
                                     "created_ip": self.PHONE, "last_seen": "", "last_seen_ts": 0, "last_ip": self.PHONE}]})
        ph = self.client(self.PHONE)
        ph.jar["aib_device"] = old_key
        st, h, _d = ph.req("GET", "/login")
        self.assertEqual((st, h["location"]), (303, "/"))
        self.assertEqual(self.role_of(ph)["role"], "family")         # no role = least privilege
        short = secrets.token_urlsafe(22)                            # shorter than any issued key
        L.devices_save({"devices": [{"id": "s1", "label": "kurz", "hash": L._sha(short), "role": "admin"}]})
        c = self.client(self.PHONE)
        c.jar["aib_device"] = short
        st, h, _d = c.req("GET", "/login")
        self.assertEqual((st, h["location"]), (303, "/pair"))

    def test_pair_approve_rejects_missing_or_unknown_role(self):
        ph = self.client(self.PHONE)
        ph.req("GET", "/pair")
        st, _h, d = ph.req("POST", "/pair/request", headers={"X-Login-CSRF": ph.jar["aib_lcsrf"]})
        self.assertEqual(st, 200, d)
        pid = [k for k, v in L.PENDING.items()
               if v["ip"] == self.PHONE and v["status"] == "pending"][-1]
        pc, csrf = self.pc_session()
        for role in (None, "root"):
            fields = {"csrf": csrf, "id": pid, "label": "Test"}
            if role is not None:
                fields["role"] = role
            st, _h, d = pc.post_form("/devices/approve", fields)
            self.assertEqual(st, 400, d)
            self.assertEqual(json.loads(d)["code"], "invalid_role")
            self.assertEqual(L.devices_load()["devices"], [])
            self.assertEqual(L.PENDING[pid]["status"], "pending")
        st, _h, _d = pc.post_form(
            "/devices/approve", {"csrf": csrf, "id": pid, "label": "Test", "role": "family"})
        self.assertEqual(st, 303)
        self.assertEqual(L.PENDING[pid]["status"], "approved")
        self.assertEqual(len(L.devices_load()["devices"]), 1)
        self.assertEqual(L.device_role(L.devices_load()["devices"][0]), "family")

    def test_home_shows_ca_link_for_family_after_pairing(self):
        ph, _pc, _csrf = self.pair(self.PHONE, "family", "Familie")
        self.pickup(ph)
        st, h, _d = ph.req("GET", "/login")
        self.assertEqual(st, 303)
        st, _h, home = ph.req("GET", "/")
        self.assertEqual(st, 200)
        html = home.decode()
        self.assertIn('href="/ca.crt"', html)
        self.assertIn("Zertifikat herunterladen", html)
        self.assertIn('id="caDl"', html)
        self.assertNotIn('id="sec-logs" data-admin', html)
        self.assertIn('id="logBox" data-admin="1"', html)

    def test_no_key_or_password_in_the_log(self):
        ph, pc, csrf = self.pair(self.PHONE, "admin", "Phone")
        self.pickup(ph)
        ph.req("GET", "/login")
        ph.post_form("/login", {"lcsrf": ph.jar["aib_lcsrf"], "password": "wrong-" + self.pw})
        log = L.ACTION_LOG.read_text(encoding="utf-8")
        for secret in (ph.jar["aib_device"], ph.jar.get("aib_session", "-"), self.pw):
            self.assertNotIn(secret, log)
        self.assertIn("Anmeldung per Geraetekey", log)

    def sign_out_to_password_form(self, dev):
        """Paired device signs out (sets the no-auto cookie) and lands on the password form."""
        dev.req("GET", "/login")                                     # automatic key sign-in
        boot = self.role_of(dev)
        dev.post_json("/logout", {}, boot["csrf"])
        st, _h, d = dev.req("GET", "/login")
        self.assertEqual(st, 200)
        self.assertIn(b'type="password"', d)
        return boot

    def test_five_failed_logins_lock_the_ip_with_429(self):
        ad, pc, csrf = self.pair(self.PHONE, "admin", "Phone")
        self.pickup(ad)
        self.sign_out_to_password_form(ad)
        # one wrong attempt: 401 and it counts towards the per-IP counter
        st, _h, _d = ad.post_form("/login", {"lcsrf": ad.jar["aib_lcsrf"], "password": "wrong-" + self.pw})
        self.assertEqual(st, 401)
        self.assertEqual(len(L.FAILS[self.PHONE]), 1)
        # five within 900 s lock this IP: even the correct password only gets 429 + hint
        now = time.time()
        L.FAILS[self.PHONE] = [now - 100 + i for i in range(5)]
        for pw in ("wrong-" + self.pw, self.pw):
            st, _h, d = ad.post_form("/login", {"lcsrf": ad.jar["aib_lcsrf"], "password": pw})
            self.assertEqual(st, 429)
            body = d.decode("utf-8", "replace")
            self.assertTrue("Too many failed attempts" in body or "Zu viele Fehlversuche" in body, body[:200])
        # once the attempts age out of the 900 s window the correct password works again
        L.FAILS[self.PHONE] = [now - 901 + i for i in range(5)]
        st, h, _d = ad.post_form("/login", {"lcsrf": ad.jar["aib_lcsrf"], "password": self.pw})
        self.assertEqual((st, h["location"]), (303, "/"))

    def test_device_key_login_respects_lock_and_recovers(self):
        ph, _pc, _csrf = self.pair(self.PHONE, "admin", "Phone")
        self.pickup(ph)
        now = time.time()
        L.FAILS[self.PHONE] = [now - 10] * 5
        before = set(L.SESSIONS)

        # Automatischer Geräteschlüssel-Login: Sperre vor session_new().
        st, _h, d = ph.req("GET", "/login")
        self.assertEqual(st, 429, d)
        self.assertEqual(set(L.SESSIONS), before)
        self.assertNotIn("aib_session", ph.jar)
        self.assertTrue(b"Too many failed attempts" in d or b"Zu viele Fehlversuche" in d)

        # Formular-Login mit leerem Passwort benutzt denselben Geräteschlüsselpfad.
        st, _h, _d = ph.post_form("/login", {"lcsrf": ph.jar["aib_lcsrf"], "password": ""})
        self.assertEqual(st, 429)
        self.assertEqual(set(L.SESSIONS), before)
        self.assertNotIn("aib_session", ph.jar)

        # Nach Ablauf der Sperre darf der gültige Schlüssel wieder eine Sitzung erzeugen.
        L.FAILS[self.PHONE] = [time.time() - 1000] * 5
        st, h, _d = ph.req("GET", "/login")
        self.assertEqual((st, h.get("location")), (303, "/"))
        self.assertIn("aib_session", ph.jar)
        self.assertEqual(len(L.SESSIONS), len(before) + 1)

    def test_thirty_remote_fails_lock_every_remote_but_not_the_pc(self):
        ad, pc, csrf = self.pair(self.PHONE, "admin", "Phone")
        self.pickup(ad)
        self.sign_out_to_password_form(ad)
        # 30 failures from (simulated) other remote IPs in the window lock all remote logins ...
        L.GLOBAL_FAILS[:] = [time.time() - 10] * 30
        self.assertFalse(L.FAILS.get(self.PHONE))                  # ... this IP has no fails of its own
        # Auch der automatische Geräteschlüssel-Login darf unter der globalen Sperre
        # keine neue Sitzung erzeugen.
        ad.jar.pop("aib_noauto", None)
        ad.jar.pop("aib_session", None)
        before = set(L.SESSIONS)
        st, _h, _d = ad.req("GET", "/login")
        self.assertEqual(st, 429)
        self.assertEqual(set(L.SESSIONS), before)
        self.assertNotIn("aib_session", ad.jar)
        st, _h, _d = ad.post_form("/login", {"lcsrf": ad.jar["aib_lcsrf"], "password": "wrong-" + self.pw})
        self.assertEqual(st, 429)
        # ... while the PC itself (loopback) is not affected by the global counter
        pc2 = self.client("127.0.0.1")
        st, _h, _d = pc2.req("GET", "/login")
        self.assertEqual(st, 200)
        st, h, _d = pc2.post_form("/login", {"lcsrf": pc2.jar["aib_lcsrf"], "password": self.pw})
        self.assertEqual((st, h["location"]), (303, "/"))

    def test_family_gets_403_on_admin_only_endpoints(self):
        fam, pc, csrf = self.pair(self.TABLET, "family", "Familie")
        self.pickup(fam)
        fam.req("GET", "/login")                                     # key sign-in
        boot = self.role_of(fam)
        self.assertEqual(boot["role"], "family")
        # reading: settings page and backup status are admin-only
        st, _h, _d = fam.req("GET", "/settings")
        self.assertEqual(st, 403)
        st, _h, _d = fam.req("GET", "/api/backup")
        self.assertEqual(st, 403)
        st, _h, _d = fam.req("GET", "/api/backup/items")
        self.assertEqual(st, 403)
        # writing with a valid session CSRF still ends in 403 because of the role
        st, _h, d = fam.post_json("/api/ui/hide", {"hide": []}, boot["csrf"])
        self.assertEqual(st, 403)
        self.assertFalse(json.loads(d)["ok"])
        st, _h, d = fam.post_json("/api/speedtest", {}, boot["csrf"])  # family_can_speedtest is off by default
        self.assertEqual(st, 403)
        self.assertFalse(json.loads(d)["ok"])
        # positive control: the PC itself gets through on the cheap endpoints
        st, _h, _d = pc.req("GET", "/settings")
        self.assertEqual(st, 200)
        st, _h, _d = pc.req("GET", "/api/backup")
        self.assertEqual(st, 200)
        # selectable backup items: the admin device gets the script's part list as JSON
        saved = (L.BACKUP_SELECTABLE, L.backup_items)
        try:
            L.BACKUP_SELECTABLE = True
            L.backup_items = lambda: {"items": [{"id": "config", "group": "System",
                                                 "label": "Konfiguration", "bytes": 1, "default": True}],
                                      "free_bytes": 42}
            st, _h, d = pc.req("GET", "/api/backup/items")
            self.assertEqual(st, 200)
            pay = json.loads(d)
            self.assertTrue(pay["ok"])
            self.assertEqual(pay["items"][0]["id"], "config")
            self.assertEqual(pay["free_bytes"], 42)
        finally:
            L.BACKUP_SELECTABLE, L.backup_items = saved



    def test_devices_chat_form_value_is_strict(self):
        # T4/R11: nur fehlender Wert (aus) und exakt "1" (an) sind gueltig, alles andere ist 400
        dev_id = "dev-chat-strict"
        L.devices_save({"devices": [{"id": dev_id, "label": "Phone", "hash": "x",
                                     "created": "x", "created_ip": self.PHONE, "last_seen": "",
                                     "last_seen_ts": 0, "last_ip": self.PHONE,
                                     "role": "family", "chat": False}]})
        pc, csrf = self.pc_session()

        def chat_of():
            return L.devices_load()["devices"][0].get("chat")

        st, _h, _d = pc.post_form("/devices/chat", {"csrf": csrf, "id": dev_id})
        self.assertEqual(st, 303)                                   # fehlend = aus
        self.assertFalse(chat_of())
        st, _h, _d = pc.post_form("/devices/chat", {"csrf": csrf, "id": dev_id, "chat": "1"})
        self.assertEqual(st, 303)                                   # genau 1 = an
        self.assertTrue(chat_of())

        calls = []
        real_save = L.devices_save
        L.devices_save = lambda d: calls.append(d)
        try:
            for bad in ("0", "false", "ja", "2", "TRUE", "on"):
                st, _h, d = pc.post_form("/devices/chat", {"csrf": csrf, "id": dev_id, "chat": bad})
                self.assertEqual(st, 400, bad)
                self.assertFalse(json.loads(d)["ok"], bad)
        finally:
            L.devices_save = real_save
        self.assertEqual(calls, [])                                 # devices_save wurde nicht aufgerufen
        self.assertTrue(chat_of())                                  # gespeicherter Wert unverändert

    def test_api_action_only_accepts_json_objects(self):
        # T5/R14: listen, null und skalare JSON-Bodys -> 400 und keine Aktion laeuft;
        # ein gueltiges Objekt funktioniert weiter; ein unleserlicher Body behaelt
        # die alte kontrollierte Behandlung (leeres Objekt -> unbekannte Aktion -> 400).
        ph, pc, csrf = self.pair(self.PHONE, "admin", "Phone")
        self.pickup(ph)
        ph.req("GET", "/login")
        boot = self.role_of(ph)
        calls = []
        saved = L.run_action_ex
        L.run_action_ex = lambda name, body, client: calls.append(name) or {"ok": True, "message": "x"}
        try:
            for bad in ([1, 2], None, "text", 42, True):
                st, _h, d = ph.post_json("/api/action", bad, boot["csrf"])
                self.assertEqual(st, 400, repr(bad))
                self.assertFalse(json.loads(d)["ok"], repr(bad))
            self.assertEqual(calls, [])                             # keine Aktion ausgefuehrt
            st, _h, d = ph.req("POST", "/api/action", b"kaputt",
                               {"Content-Type": "application/json", "X-CSRF-Token": boot["csrf"],
                                "Origin": f"http://{self.host}"})
            self.assertEqual(st, 400)                               # unleserlich: alter Weg
            self.assertEqual(calls, [])
            st, _h, d = ph.post_json("/api/action", {"action": "power_shutdown"}, boot["csrf"])
            self.assertEqual(st, 200, d)
            self.assertEqual(calls, ["power_shutdown"])             # gueltiges Objekt wirkt weiter
        finally:
            L.run_action_ex = saved


class CaDownload(unittest.TestCase):
    """ /ca.crt serves only the public CA certificate, without login, never the private key. """
    PHONE = "192.168.1.30"
    CA = (
        b"-----BEGIN CERTIFICATE-----\n"
        b"MIIBLOCAidashTestCACertBytesOnlyXXXXXXXXXXXXXXXXXXXXXXXXXXXX\n"
        b"-----END CERTIFICATE-----\n"
    )
    KEY = (
        b"-----BEGIN PRIVATE KEY-----\n"
        b"MIIBLOCAidashTestPrivateKeyMustNeverBeServedYYYYYYYYYYYYYYYY\n"
        b"-----END PRIVATE KEY-----\n"
    )

    @classmethod
    def setUpClass(cls):
        import ipaddress
        cls._nets = list(L.ALLOWED_NETS)
        L.ALLOWED_NETS.append(ipaddress.ip_network("192.168.0.0/16"))
        cls.tls = TMP / "tls-ca-test"
        cls.tls.mkdir(exist_ok=True)
        cls.ca_path = cls.tls / "locaidash-ca.crt"
        cls.key_path = cls.tls / "locaidash-ca.key"
        cls.ca_path.write_bytes(cls.CA)
        cls.key_path.write_bytes(cls.KEY)
        cls._ca, cls._key = L.TLS_CA, L.TLS_KEY
        L.TLS_CA, L.TLS_KEY = cls.ca_path, cls.key_path

        class H(L.Handler):
            def client_ip(self):
                return (self.headers.get("X-Test-Client-IP") or super().client_ip()).strip()

        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        cls.srv.daemon_threads = True
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.host = f"127.0.0.1:{cls.port}"
        cls.pw = (TMP / "pw.txt").read_text(encoding="utf-8").strip()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        L.ALLOWED_NETS[:] = cls._nets
        L.TLS_CA, L.TLS_KEY = cls._ca, cls._key

    def setUp(self):
        L.TLS_CA, L.TLS_KEY = self.ca_path, self.key_path
        self.ca_path.write_bytes(self.CA)
        self.key_path.write_bytes(self.KEY)

    def req(self, path, ip="192.168.1.30", headers=None, lang="de"):
        h = {"Host": self.host, "X-Test-Client-IP": ip, "Accept-Language": lang}
        h.update(headers or {})
        c = HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request("GET", path, headers=h)
        r = c.getresponse()
        data = r.read()
        hdrs = dict((k.lower(), v) for k, v in r.getheaders())
        return r.status, hdrs, data

    def test_serves_exact_ca_bytes_never_the_key(self):
        st, h, data = self.req("/ca.crt")
        self.assertEqual(st, 200)
        self.assertEqual(data, self.CA)
        self.assertEqual(h.get("content-type"), "application/x-x509-ca-cert")
        self.assertIn("locaidash-ca.crt", h.get("content-disposition", ""))
        self.assertNotIn(self.KEY, data)
        self.assertNotIn(b"PRIVATE KEY", data)
        self.assertIn(b"BEGIN CERTIFICATE", data)
        # query string must not change the file
        st2, _h, data2 = self.req("/ca.crt?path=locaidash-ca.key")
        self.assertEqual((st2, data2), (200, self.CA))
        # other paths must not yield the key
        for path in ("/locaidash-ca.key", "/data/tls/locaidash-ca.key", "/ca.key",
                     "/ca.crt/../locaidash-ca.key"):
            _s, _h, body = self.req(path)
            self.assertNotIn(self.KEY, body, path)
            self.assertNotIn(b"PRIVATE KEY", body, path)

    def test_404_when_missing(self):
        missing = self.tls / "no-such-ca.crt"
        L.TLS_CA = missing
        st, _h, data = self.req("/ca.crt", lang="de")
        self.assertEqual(st, 404)
        self.assertIn("CA-Zertifikat nicht gefunden.", data.decode())
        self.assertNotIn(self.KEY, data)
        st, _h, data = self.req("/ca.crt", lang="en")
        self.assertEqual(st, 404)
        self.assertIn("CA certificate not found.", data.decode())

    def test_refuses_if_path_is_the_key(self):
        L.TLS_CA = self.key_path
        st, _h, data = self.req("/ca.crt")
        self.assertEqual(st, 404)
        self.assertNotIn(self.KEY, data)
        self.assertNotIn(b"PRIVATE KEY", data)

    def test_pair_and_devices_pages_have_the_button(self):
        st, _h, page = self.req("/pair")
        self.assertEqual(st, 200)
        html = page.decode()
        self.assertIn('href="/ca.crt"', html)
        self.assertIn("Zertifikat herunterladen", html)
        self.assertIn("CA-Zertifikat", html)
        # /devices needs a local login
        pc = HTTPConnection("127.0.0.1", self.port, timeout=15)
        def poke(method, path, body=None, headers=None, jar=None):
            h = {"Host": self.host, "X-Test-Client-IP": "127.0.0.1", "Accept-Language": "en"}
            if jar:
                h["Cookie"] = "; ".join(f"{k}={v}" for k, v in jar.items())
            h.update(headers or {})
            pc_ = HTTPConnection("127.0.0.1", self.port, timeout=15)
            pc_.request(method, path, body=body, headers=h)
            r = pc_.getresponse()
            data = r.read()
            jar = jar or {}
            for k, v in r.getheaders():
                if k.lower() == "set-cookie":
                    name, val = v.split(";")[0].split("=", 1)
                    if val and "Max-Age=0" not in v:
                        jar[name] = val
            return r.status, data, jar
        st, page, jar = poke("GET", "/login")
        from urllib.parse import urlencode
        st, _d, jar = poke("POST", "/login", urlencode({"lcsrf": jar["aib_lcsrf"], "password": self.pw}),
                           {"Content-Type": "application/x-www-form-urlencoded",
                            "Origin": f"http://{self.host}"}, jar)
        self.assertEqual(st, 303)
        st, page, jar = poke("GET", "/devices", jar=jar)
        self.assertEqual(st, 200)
        html = page.decode()
        self.assertIn('href="/ca.crt"', html)
        self.assertIn("Download certificate", html)
        self.assertIn("Certificate Trust Settings", html)

class OwuiStart(unittest.TestCase):
    """Dashboard button for Open WebUI: missing script, early crash, success. A tiny Python child plays the
    start script; no PowerShell, no Open WebUI is started."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="owui-", dir=TMP))
        self.start = self.d / "start-owui.ps1"
        self.stop = self.d / "stop-owui.ps1"
        self.saved = {k: getattr(L, k) for k in ("OWUI_START", "OWUI_STOP", "OWUI_DIR", "OWUI_START_TIMEOUT", "OWUI_POLL",
                                                 "listeners", "wait_port", "_owui_cmd", "spawn_watched", "ps_file",
                                                 "_oc_pc_model")}
        L.OWUI_DIR, L.OWUI_START, L.OWUI_STOP = self.d, self.start, self.stop
        L.OWUI_START_TIMEOUT, L.OWUI_POLL = 20, 0.05
        L.listeners = lambda: {}
        L._oc_pc_model = lambda: {"engine": "basalt", "name": "Test-Modell"}   # default: a model runs
        self.procs = []
        real = L.spawn_watched

        def spy(*a, **k):
            p = real(*a, **k)
            self.procs.append(p)
            return p
        L.spawn_watched = spy

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait()
        for k, v in self.saved.items():
            setattr(L, k, v)

    def child(self, code: str):
        self.start.write_text("# fake", encoding="utf-8")
        L._owui_cmd = lambda script: [sys.executable, "-c", code]

    def up_after_first_call(self):
        n = {"i": 0}

        def lis():
            n["i"] += 1
            return {} if n["i"] == 1 else {3000: [("127.0.0.1", 1)]}
        L.listeners = lis

    def test_missing_start_script_is_reported_at_once(self):
        L.spawn_watched = lambda *a, **k: self.fail("must not spawn without a script")
        t0 = time.time()
        r = L.act_owui("start")
        self.assertLess(time.time() - t0, 2)
        self.assertFalse(r["ok"])
        self.assertIn("nicht gefunden", r["message"])
        self.assertIn("templates/open-webui/start-owui.ps1", r["message"])
        self.assertIn("AGENTS.md", r["message"])
        self.assertIn("not found", L.tr(r["message"], "en"))
        self.assertNotIn("nicht gefunden", L.tr(r["message"], "en"))

    def test_restart_without_start_script_does_not_stop_running_webui(self):
        L.listeners = lambda: {3000: [("127.0.0.1", 1)]}
        self.stop.write_text("# fake", encoding="utf-8")
        L.ps_file = lambda *a, **k: self.fail("must not stop Open WebUI when it cannot be started again")
        r = L.act_owui("restart")
        self.assertFalse(r["ok"])
        self.assertIn("Startskript nicht gefunden", r["message"])

    def test_missing_stop_script(self):
        L.listeners = lambda: {3000: [("127.0.0.1", 1)]}
        r = L.act_owui("stop")
        self.assertFalse(r["ok"])
        self.assertIn("Stoppskript nicht gefunden", r["message"])
        self.assertIn("stop script not found", L.tr(r["message"], "en"))

    def test_already_running_and_not_running(self):
        L.listeners = lambda: {3000: [("127.0.0.1", 1)]}
        L.spawn_watched = lambda *a, **k: self.fail("already running: nothing to spawn")
        self.assertIn("laeuft bereits", L.act_owui("start")["message"])
        L.listeners = lambda: {}
        self.assertIn("laeuft nicht", L.act_owui("stop")["message"])

    def test_no_model_refuses_start_and_restart(self):
        # decision 16.12: Open WebUI needs a running model - start nothing, stop nothing
        L._oc_pc_model = lambda: None
        self.start.write_text("# fake", encoding="utf-8")
        L.spawn_watched = lambda *a, **k: self.fail("must not spawn without a running model")
        r = L.act_owui("start")
        self.assertFalse(r["ok"])
        self.assertEqual(r["message"], "Kein Modell laeuft - bitte zuerst ein Modell starten.")
        self.assertEqual(L.tr(r["message"], "en"), "No model is running - please start a model first.")
        # restart while running: refused before the stop
        L.listeners = lambda: {3000: [("127.0.0.1", 1)]}
        self.stop.write_text("# fake", encoding="utf-8")
        L.ps_file = lambda *a, **k: self.fail("must not stop Open WebUI without a running model")
        r = L.act_owui("restart")
        self.assertFalse(r["ok"])
        self.assertEqual(r["message"], "Kein Modell laeuft - bitte zuerst ein Modell starten.")

    def test_early_exit_returns_code_and_log_tail_at_once(self):
        self.child("import sys; print('boom on stdout'); sys.stderr.write('boom on stderr\\n'); sys.exit(7)")
        t0 = time.time()
        r = L.act_owui("start")
        self.assertLess(time.time() - t0, 15)             # not the 180 s timeout
        self.assertFalse(r["ok"])
        self.assertIn("mit Code 7", r["message"])
        self.assertIn("boom on stdout", r["message"])
        self.assertIn("boom on stderr", r["message"])
        self.assertIn("Log: logs/owui-start-", r["message"])
        self.assertIn("with code 7", L.tr(r["message"], "en"))
        logs = list(L.LOG_DIR.glob("owui-start-*.log"))
        self.assertTrue(logs and all(p.stat().st_size > 0 for p in logs))   # never a 0-byte log

    def test_exit_zero_but_port_closed(self):
        L.wait_port = lambda *a, **k: False
        self.child("print('quit quietly')")
        r = L.act_owui("start")
        self.assertFalse(r["ok"])
        self.assertIn("unvollstaendig", r["message"])
        self.assertIn("quit quietly", r["message"])

    def test_empty_output_still_has_header(self):
        L.wait_port = lambda *a, **k: False
        self.child("import sys; sys.exit(9)")
        r = L.act_owui("start")
        self.assertIn("mit Code 9", r["message"])
        self.assertIn("start:", r["message"])             # the header line written by spawn_watched

    def test_success_when_port_opens(self):
        self.up_after_first_call()
        self.child("import time; print('starting'); time.sleep(1.5)")
        r = L.act_owui("start")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["message"], "Open WebUI gestartet.")
        self.up_after_first_call()
        self.assertEqual(L.act_owui("restart")["message"], "Open WebUI neu gestartet.")

    def test_success_when_script_exits_zero_after_port_opened(self):
        self.up_after_first_call()
        self.child("print('ready')")
        self.assertTrue(L.act_owui("start")["ok"])

    def test_crash_right_after_port_opened(self):
        self.up_after_first_call()
        self.child("import sys, time; time.sleep(0.1); sys.exit(5)")
        L.OWUI_POLL = 0.5                                  # grace of 1 s after the port was seen
        r = L.act_owui("start")
        self.assertFalse(r["ok"])
        self.assertIn("mit Code 5", r["message"])

    def test_timeout_reports_log(self):
        L.OWUI_START_TIMEOUT = 1
        self.child("import time; print('still loading', flush=True); time.sleep(30)")
        r = L.act_owui("start")
        self.assertFalse(r["ok"])
        self.assertIn("nach 1 s nicht auf Port 3000", r["message"])
        self.assertIn("still loading", r["message"])
        self.assertIn("after 1 s", L.tr(r["message"], "en"))

    def test_child_env_has_no_python_vars(self):
        keep = {k: os.environ.get(k) for k in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV")}
        seen = {}
        real = L.spawn_watched
        L.spawn_watched = lambda cmd, cwd, log, env=None: seen.update(env=env) or real(cmd, cwd, log, env=env)
        os.environ.update(PYTHONHOME="C:\\junk", PYTHONPATH="C:\\junk", VIRTUAL_ENV="C:\\junk")
        try:
            self.child("import sys; sys.exit(2)")
            L.act_owui("start")
        finally:
            for k, v in keep.items():
                os.environ.pop(k, None)
                if v is not None:
                    os.environ[k] = v
        self.assertTrue(seen["env"])
        self.assertFalse([k for k in seen["env"] if k.upper() in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV")])
        self.assertEqual(L.clean_py_env({"pythonhome": "x", "Keep": "1"}), {"Keep": "1"})

    @unittest.skipUnless(os.name == "nt", "Windows process flags")
    def test_spawn_watched_uses_hidden_console_not_detached(self):
        seen = {}
        real = L.subprocess.Popen
        L.subprocess.Popen = lambda *a, **k: seen.update(k) or real(*a, **k)
        try:
            p = L.spawn_watched([sys.executable, "-c", "print('hello log')"], str(self.d), self.d / "x.log")
            p.wait()
        finally:
            L.subprocess.Popen = real
        self.assertTrue(seen["creationflags"] & L.NO_WINDOW)
        self.assertFalse(seen["creationflags"] & 0x00000008)    # DETACHED_PROCESS would leave PowerShell without a console
        self.assertIn("hello log", (self.d / "x.log").read_text(encoding="utf-8", errors="replace"))
        self.assertIn("start:", (self.d / "x.log").read_text(encoding="utf-8", errors="replace"))

    def test_settings_hint_when_start_script_missing(self):
        item = next(x for x in L.sources_payload(True)["sources"] if x["id"] == "owui")
        self.assertFalse(item["installed"])
        self.assertEqual(item["hint"], "owui")
        self.start.write_text("# fake", encoding="utf-8")
        item = next(x for x in L.sources_payload(True)["sources"] if x["id"] == "owui")
        self.assertTrue(item["installed"])
        self.assertNotIn("hint", item)
        page = L.settings_page("de", "n", "csrf", True)
        self.assertIn("templates/open-webui/", page)


class OwuiTemplates(unittest.TestCase):
    """The shipped Open WebUI templates and the AI-assistant install guide."""
    ROOT = Path(__file__).resolve().parents[1]
    TPL = ROOT / "templates" / "open-webui"

    def text(self, p: Path) -> str:
        return p.read_text(encoding="utf-8")

    def test_templates_are_neutral_and_non_interactive(self):
        for name in ("start-owui.ps1", "stop-owui.ps1"):
            s = self.text(self.TPL / name)
            for bad in ("Read-Host", "Write-Host", "C:\\Users", "Strata", "Basalt", "api_key", "Hand" + "y"):
                self.assertNotIn(bad, s, f"{name}: {bad}")
            self.assertFalse(re.findall(r"\b(?!127\.0\.0\.1\b|0\.0\.0\.0\b)\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", s), name)
            self.assertTrue(s.isascii(), name)
        s = self.text(self.TPL / "start-owui.ps1")
        for need in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "DATA_DIR", "-PassThru", "/health", "owui.pid",
                     "RedirectStandardOutput", "RedirectStandardError", "serve"):
            self.assertIn(need, s)
        st = self.text(self.TPL / "stop-owui.ps1")
        self.assertIn("owui.pid", st)
        self.assertIn("open[-_]webui", st)
        json.loads(self.text(self.TPL / "owui.config.example.json"))

    def test_agents_md_and_readme_sections(self):
        a = self.text(self.ROOT / "AGENTS.md")
        for need in ("config.example.json", "make-cert.ps1", "/ca.crt", "firewall-locaidash.ps1", "install-autostart.ps1",
                     "templates/open-webui", "Familie", "port-forward", "never print", "Back up"):
            self.assertIn(need, a, need)
        for readme in ("README.md", "README.de.md"):
            r = self.text(self.ROOT / readme)
            self.assertIn("AGENTS.md", r)
            self.assertIn("setup.md", r)
        for setup, head in (("docs/en/setup.md", "Install with an AI assistant"), ("docs/de/setup.md", "Installation mit KI-Assistent")):
            s = self.text(self.ROOT / setup)
            self.assertIn(head, s)
            self.assertIn("AGENTS.md", s)
            self.assertIn("templates/open-webui", s)
        self.assertIn("AGENTS.md", self.text(self.ROOT / "CHANGELOG.md").split("## [0.3.0]")[0])
        for p in (self.ROOT / "AGENTS.md", self.ROOT / "README.md", self.ROOT / "README.de.md", *self.TPL.glob("*")):
            self.assertNotIn("Hand" + "y", self.text(p), p.name)

class StrataRuntimeStatus(unittest.TestCase):
    """Offline tests for the Strata runtime record and the native-instance fallback."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="locaidash-strata-runtime-", dir=str(TMP)))
        self.runtime = self.dir / "runtime"
        self.instances = self.dir / "instances"
        self.profiles = self.dir / "profiles"
        for directory in (self.runtime, self.instances, self.profiles):
            directory.mkdir()
        names = ("STRATA_RUNTIME", "STRATA_INSTANCES", "STRATA_PROFILES", "PORTS",
                 "listeners", "processes", "http_get")
        for name in names:
            self.addCleanup(setattr, L, name, getattr(L, name))
        self.had_env = "STRATA_API_KEY" in os.environ
        self.old_env = os.environ.get("STRATA_API_KEY")
        self.addCleanup(self._restore_env)
        L.STRATA_RUNTIME = self.runtime
        L.STRATA_INSTANCES = self.instances
        L.STRATA_PROFILES = self.profiles
        L.PORTS = dict(L.PORTS)
        L.PORTS["strata"] = 8081
        L.processes = lambda: []
        os.environ.pop("STRATA_API_KEY", None)

    def _restore_env(self):
        if self.had_env:
            os.environ["STRATA_API_KEY"] = self.old_env
        else:
            os.environ.pop("STRATA_API_KEY", None)

    def _ready(self, key):
        profile = "launch-test"
        run = self.dir / "run.json"
        run.write_text(json.dumps({"api_key": key}), encoding="utf-8")
        (self.profiles / f"{profile}.json").write_text(
            json.dumps({"source_config": str(run)}), encoding="utf-8")
        ready = {"schema_version": 1, "instance_id": "runtime-instance", "bound_port": 8081,
                 "model_id": "runtime-model", "model_state": "ready"}
        path = self.runtime / f"{profile}-{'0' * 32}.ready.json"
        path.write_text(json.dumps(ready), encoding="utf-8")

    def _native(self, key="old-test-key"):
        (self.instances / "native.json").write_text(
            json.dumps({"port": 18500, "api_key": key}), encoding="utf-8")

    def _fake_http(self, port, model):
        calls = []

        def fake_http(url, *args, **kwargs):
            calls.append((url, kwargs.get("headers") or {}))
            if url == f"http://127.0.0.1:{port}/v1/models":
                return 200, json.dumps({"data": [{"id": model}]})
            return 0, ""

        L.http_get = fake_http
        return calls

    def test_runtime_ready_drives_status_endpoint_and_fingerprint(self):
        self._ready("runtime-test-key")
        self._native()
        L.listeners = lambda: {8081: [], 18500: []}
        calls = self._fake_http(8081, "runtime-model")
        st = L.strata_model()
        self.assertEqual(st["model"], "runtime-model")
        self.assertEqual(st["http"], 200)
        self.assertEqual(L._strata_endpoint(), (8081, "runtime-test-key"))
        self.assertEqual(L.strata_key_fp(), L.hashlib.sha256(b"runtime-test-key").hexdigest())
        self.assertEqual(calls[0][0], "http://127.0.0.1:8081/v1/models")
        self.assertEqual(calls[0][1]["Authorization"], "Bearer runtime-test-key")

    def test_runtime_ready_prefers_launch_environment_key(self):
        self._ready("config-test-key")
        os.environ["STRATA_API_KEY"] = "environment-test-key"
        L.listeners = lambda: {8081: []}
        calls = self._fake_http(8081, "runtime-model")
        L.strata_model()
        self.assertEqual(calls[0][1]["Authorization"], "Bearer environment-test-key")

    def test_native_instance_is_fallback(self):
        self._native()
        L.listeners = lambda: {18500: []}
        calls = self._fake_http(18500, "old-model")
        st = L.strata_model()
        self.assertEqual(st["model"], "old-model")
        self.assertEqual(L._strata_endpoint(), (18500, "old-test-key"))
        self.assertEqual(calls[0][1]["Authorization"], "Bearer old-test-key")

    def test_wait_accepts_the_runtime_fingerprint(self):
        self._ready("new-test-key")
        self._native("old-test-key")
        L.listeners = lambda: {8081: []}
        self._fake_http(8081, "new-model")
        old_fp = L.hashlib.sha256(b"old-test-key").hexdigest()
        saved_sleep = L.time.sleep
        L.time.sleep = lambda _seconds: self.fail("the new runtime fingerprint must not wait")
        self.addCleanup(setattr, L.time, "sleep", saved_sleep)
        result = L.wait_strata_api(timeout=1, require_new_fp=old_fp)
        self.assertEqual(result, {"ok": True, "model": "new-model"})


class StrataStart(unittest.TestCase):
    """Optional start script with model selection (plan T1/T2/T3): server-side whitelist against
    strata_models, the script call carries only configured values, dry run shows a plan, the
    payload lists the selection, the template and the dashboard wiring are checked as text.
    No real Strata, no PowerShell, no processes are started."""

    ROOT = Path(__file__).resolve().parents[1]

    def setUp(self):
        self.addCleanup(setattr, L, "STRATA_START", L.STRATA_START)
        self.addCleanup(setattr, L, "STRATA_MODELS", L.STRATA_MODELS)
        self.dir = Path(tempfile.mkdtemp(prefix="locaidash-strata-", dir=str(TMP)))
        self.script = self.dir / "Strata-start.ps1"
        self.script.write_text("# test", encoding="utf-8")
        L.STRATA_MODELS = [
            {"id": "m1", "label": "Modell eins", "family": "fam1", "model": "q4", "context": ""},
            {"id": "m2", "label": "Modell zwei", "family": "fam2", "model": "iq3_xxs", "context": "64k"},
        ]

    def _patch(self, code=0, out="ok", api=None):
        """Replace ps_file (records the call) and optionally wait_strata_api. Nothing runs."""
        calls = []

        def fake_ps(path, *args, timeout=180):
            calls.append((path, args))
            return code, out

        saved_ps = L.ps_file
        L.ps_file = fake_ps
        self.addCleanup(setattr, L, "ps_file", saved_ps)
        if api is not None:
            saved_api = L.wait_strata_api
            L.wait_strata_api = lambda timeout=720, require_new_fp=None: api
            self.addCleanup(setattr, L, "wait_strata_api", saved_api)
        return calls

    def test_unknown_or_missing_model_is_rejected_before_start(self):
        L.STRATA_START = self.script
        calls = self._patch()
        r = L.act_strata("start", None)
        self.assertFalse(r["ok"])
        self.assertIn("Unbekanntes Strata-Modell", r["message"])
        r = L.act_strata("start", "gibt-es-nicht")
        self.assertFalse(r["ok"])
        self.assertIn("m1, m2", r["message"])        # the configured IDs are shown
        self.assertEqual(calls, [])                  # no script call happened

    def test_missing_start_script_is_reported(self):
        L.STRATA_START = self.dir / "feHLT.ps1"
        calls = self._patch()
        r = L.act_strata("start", "m1")
        self.assertFalse(r["ok"])
        self.assertIn("Nicht gefunden", r["message"])
        self.assertEqual(calls, [])

    def test_start_passes_only_configured_values_to_the_script(self):
        L.STRATA_START = self.script
        calls = self._patch(0, "gestartet", api={"ok": True, "model": "iq3_xxs"})
        refreshed = []
        saved_ref = L.refresh_after_strata
        L.refresh_after_strata = lambda oc, ow: refreshed.append((oc, ow)) or "Hinweis"
        self.addCleanup(setattr, L, "refresh_after_strata", saved_ref)
        r = L.act_strata("start", "m2")
        self.assertTrue(r["ok"], r)
        self.assertIn("iq3_xxs", r["message"])
        self.assertEqual(refreshed, [(False, False)])   # the key/endpoint refresh still runs
        self.assertEqual(len(calls), 1)
        path, args = calls[0]
        self.assertEqual(path, self.script)
        self.assertEqual(list(args), ["-Family", "fam2", "-Model", "iq3_xxs", "-Context", "64k"])

    def test_start_without_context_omits_the_argument(self):
        L.STRATA_START = self.script
        calls = self._patch(0, "ok", api={"ok": True, "model": "q4"})
        r = L.act_strata("start", "m1")
        self.assertTrue(r["ok"], r)
        self.assertEqual(list(calls[0][1]), ["-Family", "fam1", "-Model", "q4"])

    def test_start_opts_reach_the_script_as_flags(self):
        """One-time settings flags: every whitelisted value is accepted and reaches the script
        as -Context/-Vision/-Parallel/-Kv/-Mtp; an opt context wins over the entry's context."""
        L.STRATA_START = self.script
        calls = self._patch(0, "ok", api={"ok": True, "model": "q4"})
        saved_ref = L.refresh_after_strata
        L.refresh_after_strata = lambda oc, ow: "Hinweis"
        self.addCleanup(setattr, L, "refresh_after_strata", saved_ref)
        allowed = {"context": ("32k", "64k", "128k", "256k"), "vision": ("off", "on", "gpu", "cpu"),
                   "parallel": (1, 2, 3, 4), "kv": ("int8", "q4_0"), "mtp": ("on", "off")}
        for key, values in allowed.items():
            for v in values:
                r = L.act_strata("start", "m1", {key: v})
                self.assertTrue(r["ok"], (key, v, r))
        self.assertEqual(len(calls), 16)                 # 4+4+4+2+2 starts, nothing else ran
        self.assertEqual(list(calls[-1][1]), ["-Family", "fam1", "-Model", "q4", "-Mtp", "off"])
        r = L.act_strata("start", "m1", {"context": "128k", "vision": "gpu", "parallel": 3,
                                         "kv": "int8", "mtp": "on"})
        self.assertTrue(r["ok"], r)
        self.assertEqual(list(calls[-1][1]),
                         ["-Family", "fam1", "-Model", "q4", "-Context", "128k", "-Vision", "gpu",
                          "-Parallel", "3", "-Kv", "int8", "-Mtp", "on"])
        r = L.act_strata("start", "m2", {"context": "256k"})   # the opt wins over the entry's 64k
        self.assertEqual(list(calls[-1][1]), ["-Family", "fam2", "-Model", "iq3_xxs", "-Context", "256k"])

    def test_unknown_start_option_is_refused_before_any_script_call(self):
        L.STRATA_START = self.script
        calls = self._patch(0, "ok", api={"ok": True, "model": "q4"})
        saved_ref = L.refresh_after_strata
        L.refresh_after_strata = lambda oc, ow: "Hinweis"
        self.addCleanup(setattr, L, "refresh_after_strata", saved_ref)
        for opts in ({"foo": "1"}, {"context": "8k"}, {"vision": "auto"}, {"parallel": 5},
                     {"parallel": "2"}, {"kv": "int4"}, {"mtp": "maybe"}):
            r = L.act_strata("start", "m1", opts)
            self.assertFalse(r["ok"], opts)
            self.assertIn("Unbekannte Strata-Option", r["message"])
            self.assertEqual(calls, [])                  # the whitelist runs before the script
        r = L.act_strata("start", "m1", {"kv": "int4"})
        self.assertIn("kv=int4", r["message"])           # the refused option is named
        r = L.act_strata("start", "m1", "kaputt")        # a non-dict opts means "no options"
        self.assertTrue(r["ok"], r)
        self.assertEqual(list(calls[-1][1]), ["-Family", "fam1", "-Model", "q4"])

    def test_start_effort_reaches_the_script_for_a_supported_family(self):
        """29.12.: -Effort is a one-time flag like the others and reaches the script only for
        families that support --effort; without the option the argument is omitted."""
        L.STRATA_MODELS = [{"id": "q4", "label": "Qwen4 35B", "family": "Qwen4", "model": "35b", "context": ""}]
        L.STRATA_START = self.script
        calls = self._patch(0, "ok", api={"ok": True, "model": "35b"})
        saved_ref = L.refresh_after_strata
        L.refresh_after_strata = lambda oc, ow: "Hinweis"
        self.addCleanup(setattr, L, "refresh_after_strata", saved_ref)
        for v in L.STRATA_EFFORTS:
            r = L.act_strata("start", "q4", {"reasoning-effort": v})
            self.assertTrue(r["ok"], (v, r))
        self.assertEqual(len(calls), 4)
        for (path, args), v in zip(calls, L.STRATA_EFFORTS):
            self.assertEqual(list(args), ["-Family", "Qwen4", "-Model", "35b", "-Effort", v])
        r = L.act_strata("start", "q4")
        self.assertTrue(r["ok"], r)
        self.assertEqual(list(calls[-1][1]), ["-Family", "Qwen4", "-Model", "35b"])

    def test_start_effort_refused_before_any_script_call(self):
        """29.12.: an unknown level stops at the whitelist, a family without --effort support
        is refused after the model lookup - in both cases nothing runs and the refusal is
        translated."""
        L.STRATA_START = self.script
        calls = self._patch(0, "ok", api={"ok": True, "model": "q4"})
        saved_ref = L.refresh_after_strata
        L.refresh_after_strata = lambda oc, ow: "Hinweis"
        self.addCleanup(setattr, L, "refresh_after_strata", saved_ref)
        r = L.act_strata("start", "m1", {"reasoning-effort": "turbo"})   # unknown level
        self.assertFalse(r["ok"])
        self.assertIn("Unbekannte Strata-Option", r["message"])
        self.assertEqual(calls, [])
        r = L.act_strata("start", "m1", {"reasoning-effort": "low"})     # fam1 does not support it
        self.assertFalse(r["ok"])
        self.assertIn("Nachdenken fuer dieses Modell nicht unterstuetzt", r["message"])
        self.assertEqual(calls, [])
        self.assertEqual(
            L.tr(r["message"], "en"),
            "Thinking is not supported for this model: this Strata family has no level 'low'.")

    def test_script_failure_reports_code_and_tail(self):
        L.STRATA_START = self.script
        self._patch(5, "zeile1\nzeile2\nFehler: Modell fehlt")
        r = L.act_strata("start", "m1")
        self.assertFalse(r["ok"])
        self.assertIn("Code 5", r["message"])
        self.assertIn("Fehler: Modell fehlt", r["message"])

    def test_api_timeout_after_script_still_reports_and_keeps_refresh(self):
        L.STRATA_START = self.script
        self._patch(0, "ok", api={"ok": False, "model": None})
        r = L.act_strata("start", "m1")
        self.assertTrue(r["ok"], r)                  # the script ran; the API is a separate check
        self.assertIn("12 Minuten", r["message"])

    def test_no_script_configured_keeps_the_desktop_path(self):
        L.STRATA_START = None
        desktop = self.dir / "strata-desktop.exe"
        desktop.write_text("", encoding="utf-8")
        saved_desktop = L.STRATA_DESKTOP
        L.STRATA_DESKTOP = desktop
        self.addCleanup(setattr, L, "STRATA_DESKTOP", saved_desktop)
        spawned = []

        class NS:
            def Popen(self, cmd, **kw):
                spawned.append(cmd)

        saved_sub = L.subprocess
        L.subprocess = NS()
        self.addCleanup(setattr, L, "subprocess", saved_sub)
        self._patch(api={"ok": True, "model": "q4"})
        r = L.act_strata("start")
        self.assertTrue(r["ok"], r)
        self.assertEqual(len(spawned), 1)
        self.assertIn("strata-desktop.exe", str(spawned[0][0]))

    def test_dry_run_plans_script_or_desktop_app(self):
        L.STRATA_START = None
        r = L.run_action("strata_start", {}, "test")
        self.assertTrue(r.get("dry_run"))
        self.assertIn("strata-desktop.exe", r["plan"][0])
        L.STRATA_START = self.script
        r = L.run_action("strata_start", {"model": "m2"}, "test")
        self.assertTrue(r.get("dry_run"))
        self.assertIn("Strata-start.ps1", r["plan"][0])
        self.assertIn('-Family "fam2"', r["plan"][0])
        self.assertIn('-Context "64k"', r["plan"][0])
        # an unknown model stays a plan (dry run never runs anything) and starts no process
        r = L.run_action("strata_start", {"model": "kaputt"}, "test")
        self.assertTrue(r.get("dry_run"))

    def test_models_payload_lists_configured_selection(self):
        L.STRATA_START = self.script
        p = L.models_payload()
        self.assertEqual([(m["id"], m["label"]) for m in p["strata"]["models"]],
                         [("m1", "Modell eins"), ("m2", "Modell zwei")])
        self.assertTrue(all(m["settings"] for m in p["strata"]["models"]))
        self.assertTrue(p["strata"]["start_script"])
        # no launch file -> no green "ran before" mark, even when values are known
        empty = Path(tempfile.mkdtemp(prefix="locaidash-launch-", dir=str(TMP)))
        saved_launch, saved_install = L.STRATA_LAUNCH, L.STRATA_LOG_DIR
        L.STRATA_LAUNCH, L.STRATA_LOG_DIR = empty, empty
        try:
            p = L.models_payload()
            self.assertFalse(any(m["ran_before"] for m in p["strata"]["models"]))
        finally:
            L.STRATA_LAUNCH, L.STRATA_LOG_DIR = saved_launch, saved_install
        L.STRATA_START = None
        p = L.models_payload()
        self.assertFalse(p["strata"]["start_script"])

    def test_models_payload_marks_only_the_running_model(self):
        """30.12.: "loaded" marks exactly the entry whose model Strata serves (http 200 with
        a served name); without http 200 no entry is loaded. strata_model is stubbed,
        nothing runs and no real Strata files are read."""
        L.STRATA_START = self.script
        saved_sm = L.strata_model
        self.addCleanup(setattr, L, "strata_model", saved_sm)
        served = {"serving": True, "app_running": True, "http": 200, "model": "fam1-q4"}
        L.strata_model = lambda: served
        p = L.models_payload()
        self.assertEqual({m["id"]: m["loaded"] for m in p["strata"]["models"]},
                         {"m1": True, "m2": False})
        served["http"] = 503                              # not 200 -> nothing is marked
        p = L.models_payload()
        self.assertFalse(any(m["loaded"] for m in p["strata"]["models"]))

    def test_running_state_texts_and_hints_exist_once(self):
        """30.12.: both new keys are in both i18n dictionaries, the two hint lines exist,
        and the disabled rules live only in startBtns() (one place)."""
        html = (self.ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        for k in ("btn_running", "run_hint"):
            self.assertEqual(html.count(k + ":"), 2, k)
        self.assertIn('id="bRunHint" hidden', html)
        self.assertIn('id="sRunHint" hidden', html)
        self.assertEqual(html.count(".disabled = eng ? true :"), 2)   # both inside startBtns()
        self.assertIn("function startBtns(){", html)

    def test_strata_start_stays_a_family_model_action(self):
        self.assertIn("strata_start", L.FAMILY_MODEL_ACTIONS)
        self.assertFalse(L.role_allows("family", "strata_start"))      # off by default

    def test_start_script_template_is_neutral_and_documented(self):
        """The shipped start template (T2), checked as text only - no PowerShell, no Strata:
        non-interactive, ASCII, SPDX note, the confirmed launch form, the config keys and the
        exit codes. --restart must never reach the launch call."""
        s = (self.ROOT / "templates" / "strata" / "Strata-start.ps1").read_text(encoding="utf-8")
        self.assertTrue(s.isascii())
        self.assertIn("SPDX-License-Identifier: AGPL-3.0-only", s)
        for bad in ("Read-Host", "Write-Host", "C:\\Users", "'--restart'", "Register-ScheduledTask",
                    "pip install", "New-Service", "Invoke-WebRequest"):
            self.assertNotIn(bad, s, bad)
        for need in ("launch", "--family", "--model", "--yes", "--no-tui", "--access", "'local'",
                     "strata_cmd", "profile", "min_model_gb", "timeout_sec", "Exit codes",
                     "$Family", "$Model", "$Context", "'--effort'", "-Effort", "$Effort"):
            self.assertIn(need, s, need)

    def test_dashboard_selection_follows_the_config(self):
        """The Strata card wiring (T3): the selection is hidden without a start script, filled
        only from /api/models (strata_models), the start button passes the chosen id, and with
        no configured model nothing is sent. Without a script the old texts stay."""
        html = (self.ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn('<select class="model-sel" id="smodel" aria-label="Strata model" hidden></select>', html)
        self.assertIn('data-act="strata_start" data-confirm="c_strata_start" data-smodel="1"', html)
        self.assertIn("function renderStrataSel(){", html)
        self.assertIn("sel.hidden = !st.start_script;", html)
        self.assertIn("o.value = m.id; o.textContent = m.label;", html)
        self.assertIn('if (btn.dataset.smodel) { body.model = $("smodel").value;', html)
        self.assertIn("body.strata_opts", html)
        self.assertIn("btn.dataset.noModels", html)
        # 30.12.: disabled-Regeln liegen jetzt in startBtns() (eine Stelle), inklusive
        # Update-Gate (urEng) und der neuen Regel "das gewaehlte Modell laeuft selbst"
        self.assertIn("function startBtns(){", html)
        self.assertIn("if (!sBtn.dataset.noModels) sBtn.disabled = eng ? true : (!!urEng || (ex && !!lk.basalt_holds) || runS);", html)
        for k in ("strata_pick_hint", "strata_no_models"):
            self.assertIn(k + ":", html)          # both i18n dictionaries carry the key
            self.assertEqual(html.count(k + ":"), 2)
        self.assertIn("Ein fehlendes Modell wird ggf. heruntergeladen.", html)
        self.assertIn("A missing model may be downloaded.", html)
        self.assertIn('t("strata_in_app")', html)   # the no-script fallback text stays


class StrataRunningId(unittest.TestCase):
    """strata_running_id() (30.12.): liefert nur eineindeutig den Eintrag, dessen Modell
    Strata gerade ausliefert - sonst None (nie raten). Die Regeln folgen
    _strata_launch_file_values. Reine Funktion: keine Dateien, keine Prozesse."""

    ENTRIES = [
        {"id": "q4k", "family": "qwen4-35b-a3b", "model": "UD-Q6_K_XL"},
        {"id": "fl", "family": "qwen", "model": "IQ3_S"},
        {"id": "oth", "family": "gemma", "model": "IT"},
    ]

    def test_family_model_id_and_case_variants_match(self):
        e = self.ENTRIES
        self.assertEqual(L.strata_running_id("qwen4-35b-a3b-ud-q6_k_xl", e), "q4k")
        self.assertEqual(L.strata_running_id("QWEN4-35B-A3B-UD-Q6-K-XL", e), "q4k")
        self.assertEqual(L.strata_running_id("qwen3.8-flash-next-iq3_s", e), "fl")
        self.assertEqual(L.strata_running_id("q4k", e), "q4k")          # id direct
        self.assertEqual(L.strata_running_id(" My_Id ", e + [{"id": "My_Id", "family": "x", "model": "y"}]),
                         "My_Id")                                        # id normalised

    def test_underscore_dash_and_suffix_variants(self):
        e = self.ENTRIES
        self.assertEqual(L.strata_running_id("qwen4-35b-a3b-ud_q6_k_xl", e), "q4k")
        self.assertEqual(L.strata_running_id("qwen4_35b_a3b-ud-q6-k-xl", e), "q4k")
        self.assertEqual(L.strata_running_id("qwen3.8-flash-next-iq3-s", e), "fl")

    def test_no_match_and_two_matches_are_none(self):
        self.assertIsNone(L.strata_running_id("llama-3-8b", self.ENTRIES))
        self.assertIsNone(L.strata_running_id("q4k", []))
        two = [{"id": "a", "family": "qwen", "model": "IQ3_S"},
               {"id": "b", "family": "QWEN", "model": "iq3_s"}]         # same name twice
        self.assertIsNone(L.strata_running_id("qwen-iq3-s", two))

    def test_empty_or_incomplete_never_matches_and_never_raises(self):
        e = self.ENTRIES
        self.assertIsNone(L.strata_running_id("", e))
        self.assertIsNone(L.strata_running_id(None, e))
        self.assertIsNone(L.strata_running_id("q4k", None))
        bad = [{"id": "x"}, {"family": "qwen"}, {"id": "y", "family": "", "model": "IQ3_S"}]
        self.assertIsNone(L.strata_running_id("qwen-iq3-s", bad))
        self.assertIsNone(L.strata_running_id("x", bad))

class EngineStartVisibility(unittest.TestCase):
    """29.12. (Engine-Start-Sichtbarkeit): der Serverzustand um den echten Engine-Start.
    Gesetzt wird er erst NACH allen Ablehnungspruefungen und immer wieder geleert (auch bei
    Fehlern und Ausnahmen), damit jede Geraete den Start auf der Engine-Karte sieht. Alle
    Helfer sind gestubt und werden zurueckgesetzt; nichts Echtes wird gestartet."""

    ROOT = Path(__file__).resolve().parents[1]
    IDLE = {"engine": "", "model": "", "elapsed": 0}

    def setUp(self):
        self._es_saved = dict(L._ENGINE_START)
        self.addCleanup(L._ENGINE_START.update, self._es_saved)

    def patch(self, name, value):
        self.addCleanup(setattr, L, name, getattr(L, name))
        setattr(L, name, value)

    def _basalt_env(self):
        d = Path(tempfile.mkdtemp(prefix="engine-start-", dir=TMP))
        (d / "m.basalt").write_text("x", encoding="utf-8")
        (d / "basalt.exe").write_text("", encoding="utf-8")
        (d / "basalt-model.py").write_text("", encoding="utf-8")
        self.d = d
        self.patch("BASALT_BIN", d / "basalt.exe")
        self.patch("BASALT_HELPER", d / "basalt-model.py")
        self.patch("BASALT_MODELS", d)
        self.patch("ENGINE_EXCLUSIVE", False)
        self.patch("gpu_holders", lambda: {"strata_procs": [], "strata_serving": False,
                                           "strata_holds": False, "basalt_holds": False})
        self.patch("listeners", lambda: {8080: []})
        self.patch("gpu_used_mib", lambda: 0)
        self.patch("basalt_vram_remember", lambda *a: None)
        self.patch("start_basalt_server", lambda *a, **k: SimpleNamespace(pid=123, poll=lambda: None))

    def test_basalt_start_sets_state_during_and_clears_after_success(self):
        self._basalt_env()
        seen = []

        def helper(*args, **kwargs):
            if args[0] == "select":
                seen.append(L.engine_start_state())     # Muss INNERHALB des Starts gesetzt sein
                return (0, {"ok": True, "alias": "test", "path": str(self.d / "m.basalt"),
                            "already_loaded": False, "need_start": True, "need_switch": False}, "")
            return (0, {"ok": True}, "")                # wait

        self.patch("basalt_helper", helper)
        r = L.act_basalt("start", "m.basalt")
        self.assertTrue(r["ok"], r)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["engine"], "basalt")
        self.assertEqual(seen[0]["model"], "m.basalt")
        self.assertIsInstance(seen[0]["elapsed"], int)
        self.assertGreaterEqual(seen[0]["elapsed"], 0)
        self.assertEqual(L.engine_start_state(), self.IDLE)

    def test_basalt_failed_start_clears_state(self):
        self._basalt_env()
        seen = []

        def helper(*args, **kwargs):
            if args[0] == "select":
                seen.append(L.engine_start_state())
                return (0, {"ok": True, "alias": "test", "path": str(self.d / "m.basalt"),
                            "already_loaded": False, "need_start": True, "need_switch": False}, "")
            return (1, {"ok": False}, "")               # wait: Modell nicht geladen

        self.patch("basalt_helper", helper)
        r = L.act_basalt("start", "m.basalt")
        self.assertFalse(r["ok"])
        self.assertIn("Modell wurde nicht geladen", r["message"])
        self.assertEqual(seen[0]["engine"], "basalt")   # waehrend des Starts sichtbar
        self.assertEqual(L.engine_start_state(), self.IDLE)

    def test_basalt_exception_clears_state(self):
        self._basalt_env()

        def helper(*args, **kwargs):
            raise RuntimeError("boom")

        self.patch("basalt_helper", helper)
        with self.assertRaises(RuntimeError):
            L.act_basalt("start", "m.basalt")
        self.assertEqual(L.engine_start_state(), self.IDLE)   # finally leert trotzdem

    def test_basalt_exclusive_refusal_never_sets_state(self):
        self._basalt_env()
        self.patch("ENGINE_EXCLUSIVE", True)
        self.patch("gpu_holders", lambda: {"strata_procs": ["strata.exe"], "strata_serving": False,
                                           "strata_holds": True, "basalt_holds": False})
        called = []
        self.patch("basalt_helper", lambda *a, **k: called.append(a) or (0, {}, ""))
        r = L.act_basalt("start", "m.basalt")
        self.assertFalse(r["ok"])
        self.assertIn("Gesperrt", r["message"])
        self.assertEqual(called, [])                     # die Pruefung laeuft vor engine_starting
        self.assertEqual(L.engine_start_state(), self.IDLE)

    def _strata_env(self):
        d = Path(tempfile.mkdtemp(prefix="engine-start-", dir=TMP))
        self.d = d
        self.patch("STRATA_MODELS", [{"id": "m1", "label": "Modell eins", "family": "fam1",
                                      "model": "q4", "context": ""}])
        self.patch("wait_strata_api", lambda timeout=720, require_new_fp=None: {"ok": True, "model": "q4"})
        self.patch("refresh_after_strata", lambda oc, ow: "Hinweis")
        self.patch("listeners", lambda: {})

    def test_strata_script_start_sets_state_during_and_clears(self):
        self._strata_env()
        script = self.d / "Strata-start.ps1"
        script.write_text("# test", encoding="utf-8")
        self.patch("STRATA_START", script)
        seen = []

        def fake_ps(path, *args, timeout=180):
            seen.append(L.engine_start_state())
            return (0, "ok")

        self.patch("ps_file", fake_ps)
        r = L.act_strata("start", "m1")
        self.assertTrue(r["ok"], r)
        self.assertEqual(seen[0]["engine"], "strata")
        self.assertEqual(seen[0]["model"], "m1")
        self.assertIsInstance(seen[0]["elapsed"], int)
        self.assertEqual(L.engine_start_state(), self.IDLE)

    def test_strata_script_failure_and_exception_clear_state(self):
        self._strata_env()
        script = self.d / "Strata-start.ps1"
        script.write_text("# test", encoding="utf-8")
        self.patch("STRATA_START", script)
        seen = []

        def fail_ps(path, *args, timeout=180):
            seen.append(L.engine_start_state())
            return (3, "Fehler")

        self.patch("ps_file", fail_ps)
        r = L.act_strata("start", "m1")
        self.assertFalse(r["ok"])
        self.assertIn("abgebrochen (Code 3)", r["message"])
        self.assertEqual(seen[0]["engine"], "strata")
        self.assertEqual(L.engine_start_state(), self.IDLE)

        def boom_ps(path, *args, timeout=180):
            seen.append(L.engine_start_state())
            raise OSError("boom")

        self.patch("ps_file", boom_ps)
        r = L.act_strata("start", "m1")                  # _strata_start_script faengt die Ausnahme
        self.assertFalse(r["ok"])
        self.assertIn("fehlgeschlagen", r["message"])
        self.assertEqual(seen[1]["engine"], "strata")
        self.assertEqual(L.engine_start_state(), self.IDLE)

    def test_strata_desktop_start_sets_state_during_and_clears(self):
        self._strata_env()
        exe = self.d / "strata-desktop.exe"
        exe.write_text("", encoding="utf-8")
        self.patch("STRATA_START", None)
        self.patch("STRATA_DESKTOP", exe)
        self.patch("strata_model", lambda: {})
        seen = []

        def popen(*a, **k):
            seen.append(L.engine_start_state())
            return SimpleNamespace()

        self.patch("subprocess", SimpleNamespace(Popen=popen))
        r = L.act_strata("start")
        self.assertTrue(r["ok"], r)
        self.assertEqual(seen[0]["engine"], "strata")
        self.assertEqual(seen[0]["model"], "")           # Desktop-Weg startet ohne Modellauswahl
        self.assertEqual(L.engine_start_state(), self.IDLE)

    def test_strata_missing_desktop_clears_state(self):
        self._strata_env()
        self.patch("STRATA_START", None)
        self.patch("STRATA_DESKTOP", self.d / "fehlt.exe")
        r = L.act_strata("start")
        self.assertFalse(r["ok"])
        self.assertIn("Nicht gefunden", r["message"])
        self.assertEqual(L.engine_start_state(), self.IDLE)

    def test_idle_shape_and_elapsed_is_non_negative_int(self):
        self.assertEqual(L.engine_start_state(), self.IDLE)
        with L.engine_starting("basalt", "m.basalt"):
            st = L.engine_start_state()
            self.assertEqual(st["engine"], "basalt")
            self.assertEqual(st["model"], "m.basalt")
            self.assertIsInstance(st["elapsed"], int)
            self.assertGreaterEqual(st["elapsed"], 0)
        self.assertEqual(L.engine_start_state(), self.IDLE)

    def test_ui_has_start_texts_and_rows_in_both_languages(self):
        html = (self.ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        for needle in ('starting:"startet …"',
                       'start_since:"Startet: {m} · seit {t}"',
                       'start_since0:"Startet · seit {t}"',
                       'strata_starting_holds:"Basalt ist gesperrt, solange Strata startet."',
                       'basalt_starting_holds:"Strata ist gesperrt, solange Basalt startet."'):
            self.assertEqual(html.count(needle), 1, needle)
        for needle in ('starting:"starting …"',
                       'start_since:"Starting: {m} · for {t}"',
                       'start_since0:"Starting · for {t}"',
                       'strata_starting_holds:"Basalt is locked while Strata is starting."',
                       'basalt_starting_holds:"Strata is locked while Basalt is starting."'):
            self.assertEqual(html.count(needle), 1, needle)
        for row in ("bStarting", "sStarting"):
            self.assertIn(f'id="{row}" hidden', html)     # no live region: the text changes every second
            self.assertIn(f'id="{row}Txt"', html)
        self.assertIn("if (es.t0 == null) es.t0 =", html)  # one base time per answer, so the clock runs between polls
        self.assertIn("startLocal = null; if (lastS) renderS(lastS)", html)   # also resets pills and lock bar
        self.assertIn('<span class="busy"></span>', html)          # Spinner gehoert zur Zeile
        self.assertIn("function renderStart(){", html)
        self.assertIn("function apiAction(body){", html)
        self.assertIn("txt.textContent = lbl ? t(\"start_since\"", html)   # nur textContent, nie innerHTML


class EngineStartHttp(unittest.TestCase):
    """29.12.: /api/status haengt engine_start als Live-Wert AN (Kopie); der gecachte
    Payload bleibt dauerhaft ohne Schluessel. Alles offline: Service-/Engine-Abfragen sind
    gestubt, die Sitzung wird direkt erzeugt, nichts Echtes gestartet."""

    @classmethod
    def setUpClass(cls):
        cls._saved = {name: getattr(L, name) for name in
                      ("service_status", "engines_status", "tiles_status", "basalt_models_cached",
                       "disk_status", "chat_access_get")}
        L.service_status = lambda: {
            "basalt": {"up": False, "model": None, "loaded": False, "loading": False},
            "strata": {"up": False, "model": None},
            "owui": {}, "opencode": {}, "opencode_desktop": {}, "opencode_pc": {}, "searxng": {}}
        L.engines_status = lambda: []
        L.tiles_status = lambda only_enabled=True: []
        L.basalt_models_cached = lambda: []
        L.disk_status = lambda: []
        L.chat_access_get = lambda: {}

        class H(L.Handler):
            def log_message(self, *a):
                pass

        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        cls.srv.daemon_threads = True
        cls.th = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.th.start()
        cls.tok, _s = L.session_new(True, None)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        for name, value in cls._saved.items():
            setattr(L, name, value)

    def _get(self):
        conn = HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
        try:
            conn.request("GET", "/api/status", headers={"Cookie": f"{L.COOKIE_SESSION}={self.tok}"})
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read())
        finally:
            conn.close()

    def test_status_response_has_engine_start_and_cache_stays_clean(self):
        L.status_invalidate()
        st, data = self._get()
        self.assertEqual(st, 200)
        self.assertEqual(data["engine_start"], {"engine": "", "model": "", "elapsed": 0})
        with L.engine_starting("basalt", "m.basalt"):
            L.status_invalidate()
            st, data = self._get()
            self.assertEqual(st, 200)
            es = data["engine_start"]
            self.assertEqual(es["engine"], "basalt")
            self.assertEqual(es["model"], "m.basalt")
            self.assertIsInstance(es["elapsed"], int)
            self.assertGreaterEqual(es["elapsed"], 0)
            self.assertNotIn("engine_start", L._ST["data"])   # der Cache wird nie angefasst
        L.status_invalidate()
        st, data = self._get()
        self.assertEqual(st, 200)
        self.assertEqual(data["engine_start"], {"engine": "", "model": "", "elapsed": 0})
        self.assertNotIn("engine_start", L._ST["data"])


class ModelCompare(unittest.TestCase):
    """31.12. (2a): Modellvergleich. Letzter Speed-Test pro Modell, Ladezeit nur bei echtem
    Start-Erfolg, Notiz-Validierung, kaputte/fehlende Datei -> leer. Alles offline, eigene
    Dateien in einem Test-Ordner."""

    @classmethod
    def setUpClass(cls):
        cls._saved = {n: getattr(L, n) for n in ("MODEL_COMPARE_FILE", "SPEED_FILE",
                                                 "basalt_models_cached", "strata_models_all")}
        cls.dir = TMP / "modelcompare-test"
        cls.dir.mkdir(exist_ok=True)
        L.MODEL_COMPARE_FILE = cls.dir / "model-compare.json"
        L.SPEED_FILE = cls.dir / "speedtests.json"
        L.basalt_models_cached = lambda: []      # keine VRAM-Schaetzung in diesen Tests
        L.strata_models_all = lambda: []

    @classmethod
    def tearDownClass(cls):
        for n, v in cls._saved.items():
            setattr(L, n, v)
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        for f in (L.MODEL_COMPARE_FILE, L.SPEED_FILE):
            try:
                f.unlink()
            except OSError:
                pass

    def test_missing_or_broken_file_is_empty(self):
        self.assertEqual(L.compare_load(), {})                       # fehlt: leer
        L.MODEL_COMPARE_FILE.write_text("{kein json", encoding="utf-8")
        self.assertEqual(L.compare_load(), {})                       # kaputt: leer
        L.compare_update("basalt|m", tok_s=1)                        # Schreiben trotz Kaputt klappt
        self.assertEqual(L.compare_load()["basalt|m"]["tok_s"], 1)

    def test_speed_record_keeps_latest_per_model(self):
        L.speed_record({"at": "1", "engine": "Basalt", "model": "m", "tok_s": 10, "tokens": 5, "ttft_ms": 100})
        L.speed_record({"at": "2", "engine": "basalt", "model": "m", "tok_s": 20, "tokens": 5,
                        "ttft_ms": 90, "approx": True})
        row = L.model_compare_payload()[0]
        self.assertEqual((row["key"], row["engine"], row["model"]), ("basalt|m", "basalt", "m"))
        self.assertEqual(row["tok_s"], 20)                           # nur der neueste Wert
        self.assertEqual(row["ttft_ms"], 90)
        self.assertTrue(row["approx"])
        self.assertEqual(row["at"], "2")
        self.assertEqual(len(L.model_compare_payload()), 1)          # eine Zeile pro Modell

    def test_payload_fills_gaps_from_speed_history(self):
        # Ein Eintrag mit Notiz, aber ohne Speed-Werte: tok_s/ttft kommen aus der Historie
        L.compare_update("strata|q4", note="test")
        L.speed_record({"at": "9", "engine": "Strata", "model": "q4", "tok_s": 7, "tokens": 3, "ttft_ms": 55})
        row = next(r for r in L.model_compare_payload() if r["key"] == "strata|q4")
        self.assertEqual((row["tok_s"], row["ttft_ms"], row["note"]), (7, 55, "test"))

    def test_load_time_only_after_successful_start(self):
        L.engine_load_record("basalt", "m")                          # ausserhalb: nichts
        self.assertEqual(L.compare_load(), {})
        with L.engine_starting("strata", "q4"):
            L.engine_load_record("basalt", "m")                      # falsche Engine: nichts
        self.assertEqual(L.compare_load(), {})
        with L.engine_starting("basalt", "m.basalt"):                # echter Erfolgszweig
            time.sleep(0.01)
            L.engine_load_record("basalt", "m.basalt")
        e = L.compare_load()["basalt|m.basalt"]
        self.assertGreaterEqual(e["load_s"], 0)
        self.assertNotIn("at", e)   # "at" is the time of the speed test, not of the start
        with L.engine_starting("basalt", "m.basalt"):                # zweiter Start aktualisiert
            L.engine_load_record("basalt", "m.basalt")
        self.assertIn("load_s", L.compare_load()["basalt|m.basalt"])

    def test_note_validation(self):
        L.compare_update("basalt|m", tok_s=1)
        r = L.model_note_set({"key": "basalt|m", "note": "  gut \n schnell  "})
        self.assertTrue(r["ok"])
        self.assertEqual(L.compare_load()["basalt|m"]["note"], "gut schnell")   # getrimmt, \n -> Leerzeichen
        r = L.model_note_set({"key": "basalt|m", "note": ""})
        self.assertTrue(r["ok"])                                      # leer entfernt die Notiz
        self.assertNotIn("note", L.compare_load()["basalt|m"])
        r = L.model_note_set({"key": "basalt|x", "note": "hi"})       # unbekanntes Modell
        self.assertFalse(r["ok"])
        r = L.model_note_set({"key": "basalt|m", "note": "x" * 201})  # zu lang
        self.assertFalse(r["ok"])
        self.assertIn("200", r["message"])
        r = L.model_note_set({"key": 5, "note": "x"})                 # falscher Typ
        self.assertFalse(r["ok"])


class ModelCompareHttp(unittest.TestCase):
    """31.12. (2a) HTTP: GET /api/modelcompare fuer jedes Geraet mit Sitzung;
    POST /api/modelcompare/note nur fuer Admins (Familie bekommt 403)."""

    @classmethod
    def setUpClass(cls):
        import ipaddress
        cls._saved = {n: getattr(L, n) for n in ("MODEL_COMPARE_FILE", "SPEED_FILE",
                                                 "basalt_models_cached", "strata_models_all")}
        cls._nets = list(L.ALLOWED_NETS)
        L.ALLOWED_NETS.append(ipaddress.ip_network("192.168.0.0/16"))
        cls._own = L.own_ips
        L.own_ips = lambda: {"192.168.1.10"}
        cls.dir = TMP / "modelcompare-http"
        cls.dir.mkdir(exist_ok=True)
        L.MODEL_COMPARE_FILE = cls.dir / "model-compare.json"
        L.SPEED_FILE = cls.dir / "speedtests.json"
        L.basalt_models_cached = lambda: []
        L.strata_models_all = lambda: []

        class H(L.Handler):
            def log_message(self, *a):
                pass

            def client_ip(self):
                return (self.headers.get("X-Test-Client-IP") or super().client_ip()).strip()

        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        cls.srv.daemon_threads = True
        cls.port = cls.srv.server_address[1]
        cls.th = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.th.start()
        cls.host = f"127.0.0.1:{cls.port}"
        cls._devs = L.devices_load()                                 # Geraeteliste wiederherstellen
        L.compare_update("basalt|m", tok_s=5, at="x")
        cls.tok, _s = L.session_new(True, None)                      # Admin-Sitzung (lokal)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        for n, v in cls._saved.items():
            setattr(L, n, v)
        L.ALLOWED_NETS[:] = cls._nets
        L.own_ips = cls._own
        L.devices_save(cls._devs)
        shutil.rmtree(cls.dir, ignore_errors=True)

    def _req(self, method, path, body=None, headers=None, ip="127.0.0.1"):
        h = {"Host": self.host, "X-Test-Client-IP": ip}
        h.update(headers or {})
        c = HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        return r.status, data

    def test_admin_gets_table(self):
        st, data = self._req("GET", "/api/modelcompare",
                             headers={"Cookie": f"{L.COOKIE_SESSION}={self.tok}"})
        self.assertEqual(st, 200, data)
        items = json.loads(data)["items"]
        self.assertEqual([r["key"] for r in items], ["basalt|m"])
        self.assertEqual(items[0]["tok_s"], 5)

    def test_admin_saves_note(self):
        h = {"Content-Type": "application/json", "X-CSRF-Token":
             L.SESSIONS[self.tok]["csrf"], "Cookie": f"{L.COOKIE_SESSION}={self.tok}"}
        st, data = self._req("POST", "/api/modelcompare/note",
                             json.dumps({"key": "basalt|m", "note": "schnell"}).encode(), h)
        self.assertEqual(st, 200, data)
        self.assertTrue(json.loads(data)["ok"])
        self.assertEqual(L.compare_load()["basalt|m"]["note"], "schnell")
        st, data = self._req("POST", "/api/modelcompare/note",
                             json.dumps({"key": "basalt|fehlend", "note": "x"}).encode(), h)
        self.assertEqual(st, 400, data)                              # unbekanntes Modell -> 400
        self.assertFalse(json.loads(data)["ok"])

    def test_family_cannot_write_note(self):
        tok = secrets.token_urlsafe(32)
        dev_id = secrets.token_hex(6)
        L.devices_save({"devices": [{"id": dev_id, "label": "Tablet", "hash": L._sha(tok),
                                     "created": "x", "created_ip": "192.168.1.20", "last_seen": "",
                                     "last_seen_ts": 0, "last_ip": "192.168.1.20", "role": "family"}]})
        sess, s = L.session_new(False, dev_id)
        h = {"Content-Type": "application/json", "X-CSRF-Token": s["csrf"],
             "Cookie": f"aib_device={tok}; aib_session={sess}"}
        st, data = self._req("POST", "/api/modelcompare/note",
                             json.dumps({"key": "basalt|m", "note": "hack"}).encode(), h,
                             ip="192.168.1.20")
        self.assertEqual(st, 403, data)
        self.assertFalse(json.loads(data)["ok"])
        self.assertNotEqual(L.compare_load()["basalt|m"].get("note"), "hack")   # nichts geschrieben


class OwnLinks(unittest.TestCase):
    """31.12. (3a): Eigene Links. URL-Validierung, anlegen/aendern/loeschen/sortieren,
    Familienfilter, Maximalzahl, kaputte Datei -> leer. Alles offline in einem Test-Ordner."""

    @classmethod
    def setUpClass(cls):
        cls._saved = L.OWN_LINKS_FILE
        cls.dir = TMP / "ownlinks-test"
        cls.dir.mkdir(exist_ok=True)
        L.OWN_LINKS_FILE = cls.dir / "links.json"

    @classmethod
    def tearDownClass(cls):
        L.OWN_LINKS_FILE = cls._saved
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        try:
            L.OWN_LINKS_FILE.unlink()
        except OSError:
            pass

    def test_url_validation(self):
        ok = L.own_links_url_ok
        self.assertTrue(ok("https://example.com/"))
        self.assertTrue(ok("http://127.0.0.1:3000/pfad?a=1#x"))
        self.assertTrue(ok("http://localhost/"))
        self.assertTrue(ok("https://[::1]:8080/x"))
        self.assertFalse(ok("https://[::1]:abc/x"))                 # ungueltiger Port hinter IPv6
        self.assertFalse(ok("https://[::1/x"))                      # Klammer nicht geschlossen
        self.assertFalse(ok("ftp://example.com/"))                   # falsches Schema
        self.assertFalse(ok("javascript:alert(1)"))
        self.assertFalse(ok("example.com"))                          # kein Schema
        self.assertFalse(ok("https://"))                             # kein Host
        self.assertFalse(ok("https:///pfad"))                        # kein Host
        self.assertFalse(ok("https://user:pass@example.com/"))       # Benutzerdaten
        self.assertFalse(ok("https://exa mple.com/"))                # Leerzeichen
        self.assertFalse(ok("https://example.com/\tx"))              # Tab
        self.assertFalse(ok("https://example.com/\x00"))             # Steuerzeichen
        self.assertFalse(ok("https://ex\\ample.com/"))               # Backslash
        self.assertFalse(ok("https://example.com" + "/x" * 300))     # mehr als 500 Zeichen
        self.assertFalse(ok("https://-example.com/"))                # Host beginnt mit -
        self.assertFalse(ok(None))
        self.assertFalse(ok(5))

    def test_add_edit_delete_order(self):
        r = L.own_links_set({"op": "add", "name": " Wiki ", "url": " https://wiki.example/ "})
        self.assertTrue(r["ok"], r)
        rows = L.own_links_load()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Wiki")                    # getrimmt
        self.assertEqual(rows[0]["url"], "https://wiki.example/")
        self.assertFalse(rows[0]["family"])                          # neu ist family aus
        self.assertTrue(rows[0]["id"])
        self.assertEqual(L.own_links_visible("family"), [])          # Familie sieht nichts
        r = L.own_links_set({"op": "edit", "id": rows[0]["id"], "name": "Wiki",
                             "url": "https://wiki.example/", "family": True})
        self.assertTrue(r["ok"], r)
        self.assertTrue(L.own_links_load()[0]["family"])
        self.assertEqual(len(L.own_links_visible("family")), 1)
        before = L.OWN_LINKS_FILE.read_text(encoding="utf-8")
        r = L.own_links_set({"op": "edit", "id": rows[0]["id"], "name": "Wiki",
                             "url": "https://wiki.example/", "family": True})
        self.assertTrue(r["ok"], r)
        self.assertEqual(L.OWN_LINKS_FILE.read_text(encoding="utf-8"), before)   # unveraendert: nichts geschrieben
        L.own_links_set({"op": "add", "name": "B", "url": "https://b.example/"})
        L.own_links_set({"op": "add", "name": "C", "url": "https://c.example/"})
        ids = [x["id"] for x in L.own_links_load()]
        r = L.own_links_set({"op": "order", "order": list(reversed(ids))})
        self.assertTrue(r["ok"], r)
        self.assertEqual([x["id"] for x in L.own_links_load()], list(reversed(ids)))
        self.assertFalse(L.own_links_set({"op": "order", "order": ids[:2]})["ok"])   # unvollstaendig
        self.assertFalse(L.own_links_set({"op": "order", "order": [1, None, {}]})["ok"])   # falsche Typen
        self.assertTrue(L.own_links_set({"op": "delete", "id": ids[0]})["ok"])
        self.assertFalse(L.own_links_set({"op": "delete", "id": "gibtsnicht"})["ok"])
        self.assertEqual(len(L.own_links_load()), 2)

    def test_add_validation_and_limit(self):
        self.assertFalse(L.own_links_set({"op": "add", "name": "", "url": "https://a.example/"})["ok"])
        self.assertFalse(L.own_links_set({"op": "add", "name": "x" * 41, "url": "https://a.example/"})["ok"])
        self.assertFalse(L.own_links_set({"op": "add", "name": "A", "url": "javascript:alert(1)"})["ok"])
        self.assertFalse(L.own_links_set({"op": "add", "name": "A", "url": "https://a.example/", "family": "ja"})["ok"])
        self.assertFalse(L.own_links_set({"op": "add", "name": 5, "url": "https://a.example/"})["ok"])
        self.assertFalse(L.own_links_set({"op": "waschbrett"} )["ok"])
        self.assertEqual(L.own_links_load(), [])                     # Fehler schreiben nichts
        for i in range(L.OWN_LINKS_MAX):
            self.assertTrue(L.own_links_set({"op": "add", "name": f"L{i}", "url": f"https://l{i}.example/"})["ok"])
        self.assertFalse(L.own_links_set({"op": "add", "name": "Zuviel", "url": "https://z.example/"})["ok"])
        self.assertEqual(len(L.own_links_load()), L.OWN_LINKS_MAX)

    def test_broken_file_is_empty(self):
        L.OWN_LINKS_FILE.write_text("{kaputt", encoding="utf-8")
        self.assertEqual(L.own_links_load(), [])
        self.assertEqual(L.own_links_visible("admin"), [])
        self.assertFalse(L.own_links_set({"op": "add", "name": "A", "url": "https://a.example/"})["ok"])
        self.assertEqual(L.OWN_LINKS_FILE.read_text(encoding="utf-8"), "{kaputt")   # never overwritten

    def test_hand_edited_bad_address_is_not_sent(self):
        L.OWN_LINKS_FILE.write_text(json.dumps({"links": [
            {"id": "a", "name": "A", "url": "javascript:alert(1)", "family": True}]}), encoding="utf-8")
        self.assertEqual(L.own_links_visible("admin"), [])
        self.assertEqual(L.own_links_visible("family"), [])

    def test_failed_write_is_reported(self):
        def fail(*_a):
            raise OSError("disk full")
        saved, L._data_dict_write = L._data_dict_write, fail
        self.addCleanup(setattr, L, "_data_dict_write", saved)
        self.assertFalse(L.own_links_set({"op": "add", "name": "A", "url": "https://a.example/"})["ok"])

    def test_sources_page_uses_link_texts(self):
        page = L.settings_page("de", "n", "c", False)
        self.assertIn("Link „{n}“ entfernen?", page)
        self.assertIn("Auch für Familie sichtbar", page)
        self.assertIn("M.set_links_del_c", page)


class OwnLinksHttp(unittest.TestCase):
    """31.12. (3a) HTTP: GET /api/links liefert Admins alles, Familie nur family=true;
    POST /api/links nur fuer Admins (Familie bekommt 403, nichts geschrieben)."""

    @classmethod
    def setUpClass(cls):
        import ipaddress
        cls._saved = dict(OWN_LINKS_FILE=L.OWN_LINKS_FILE)
        cls._nets = list(L.ALLOWED_NETS)
        L.ALLOWED_NETS.append(ipaddress.ip_network("192.168.0.0/16"))
        cls._own = L.own_ips
        L.own_ips = lambda: {"192.168.1.10"}
        cls.dir = TMP / "ownlinks-http"
        cls.dir.mkdir(exist_ok=True)
        L.OWN_LINKS_FILE = cls.dir / "links.json"

        class H(L.Handler):
            def log_message(self, *a):
                pass

            def client_ip(self):
                return (self.headers.get("X-Test-Client-IP") or super().client_ip()).strip()

        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        cls.srv.daemon_threads = True
        cls.port = cls.srv.server_address[1]
        cls.th = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.th.start()
        cls.host = f"127.0.0.1:{cls.port}"
        cls._devs = L.devices_load()                                 # Geraeteliste wiederherstellen
        L.own_links_set({"op": "add", "name": "Oeffentlich", "url": "https://open.example/"})
        L.own_links_set({"op": "add", "name": "Familie", "url": "https://fam.example/", "family": True})
        cls.tok, _s = L.session_new(True, None)                      # Admin-Sitzung (lokal)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        for n, v in cls._saved.items():
            setattr(L, n, v)
        L.ALLOWED_NETS[:] = cls._nets
        L.own_ips = cls._own
        L.devices_save(cls._devs)
        shutil.rmtree(cls.dir, ignore_errors=True)

    def _req(self, method, path, body=None, headers=None, ip="127.0.0.1"):
        h = {"Host": self.host, "X-Test-Client-IP": ip}
        h.update(headers or {})
        c = HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        return r.status, data

    def _family(self):
        tok = secrets.token_urlsafe(32)
        dev_id = secrets.token_hex(6)
        L.devices_save({"devices": [{"id": dev_id, "label": "Tablet", "hash": L._sha(tok),
                                     "created": "x", "created_ip": "192.168.1.20", "last_seen": "",
                                     "last_seen_ts": 0, "last_ip": "192.168.1.20", "role": "family"}]})
        sess, s = L.session_new(False, dev_id)
        return sess, tok, s

    def test_admin_gets_all(self):
        st, data = self._req("GET", "/api/links",
                             headers={"Cookie": f"{L.COOKIE_SESSION}={self.tok}"})
        self.assertEqual(st, 200, data)
        self.assertEqual([x["name"] for x in json.loads(data)["links"]], ["Oeffentlich", "Familie"])

    def test_family_gets_only_family_links(self):
        sess, tok, s = self._family()
        st, data = self._req("GET", "/api/links", ip="192.168.1.20",
                             headers={"Cookie": f"aib_device={tok}; {L.COOKIE_SESSION}={sess}"})
        self.assertEqual(st, 200, data)
        self.assertEqual([x["name"] for x in json.loads(data)["links"]], ["Familie"])

    def test_admin_writes_and_validation(self):
        h = {"Content-Type": "application/json", "X-CSRF-Token":
             L.SESSIONS[self.tok]["csrf"], "Cookie": f"{L.COOKIE_SESSION}={self.tok}"}
        st, data = self._req("POST", "/api/links",
                             json.dumps({"op": "add", "name": "Neu", "url": "https://neu.example/"}).encode(), h)
        self.assertEqual(st, 200, data)
        self.assertTrue(json.loads(data)["ok"])
        st, data = self._req("POST", "/api/links",
                             json.dumps({"op": "add", "name": "Schlecht", "url": "ftp://x.example/"}).encode(), h)
        self.assertEqual(st, 400, data)
        self.assertFalse(json.loads(data)["ok"])
        self.assertNotIn("Schlecht", [x["name"] for x in L.own_links_load()])

    def test_family_cannot_write(self):
        sess, tok, s = self._family()
        h = {"Content-Type": "application/json", "X-CSRF-Token": s["csrf"],
             "Cookie": f"aib_device={tok}; {L.COOKIE_SESSION}={sess}"}
        st, data = self._req("POST", "/api/links",
                             json.dumps({"op": "add", "name": "Hack", "url": "https://hack.example/"}).encode(), h,
                             ip="192.168.1.20")
        self.assertEqual(st, 403, data)
        self.assertNotIn("Hack", [x["name"] for x in L.own_links_load()])


class LiveLogsHttp(unittest.TestCase):
    """31.12. (3b) HTTP: GET /api/logs?label=... liefert nur das gewaehlte, bekannte
    Protokoll (nur Admin, Maskierung bleibt); unbekannte Labels und fehlende Dateien:
    404; ohne Label wie bisher die volle Liste; die anderen Dateien werden nicht gelesen."""

    @classmethod
    def setUpClass(cls):
        import ipaddress
        cls._saved = {n: getattr(L, n) for n in
                      ("ACTION_LOG", "BASALT_ROOT", "OWUI_DIR", "TOOLS", "STRATA_LOG_DIR")}
        cls._nets = list(L.ALLOWED_NETS)
        L.ALLOWED_NETS.append(ipaddress.ip_network("192.168.0.0/16"))
        cls._own = L.own_ips
        L.own_ips = lambda: {"192.168.1.10"}
        cls.dir = TMP / "livelogs-http"
        shutil.rmtree(cls.dir, ignore_errors=True)
        cls.dir.mkdir()
        L.ACTION_LOG = cls.dir / "action.log"
        L.BASALT_ROOT = cls.dir / "basalt"
        L.OWUI_DIR = cls.dir / "owui"
        L.TOOLS = cls.dir / "tools"
        L.STRATA_LOG_DIR = cls.dir / "strata-logs"
        for d in (L.BASALT_ROOT, L.TOOLS, L.STRATA_LOG_DIR):
            d.mkdir()
        L.ACTION_LOG.write_text("api_key=GEHEIM123\nzeile zwei\n", encoding="utf-8")
        (L.BASALT_ROOT / "basalt-server.log").write_text("basalt-zeile\n", encoding="utf-8")
        (L.STRATA_LOG_DIR / "strata.log").write_text("strata-zeile\n", encoding="utf-8")

        class H(L.Handler):
            def log_message(self, *a):
                pass

            def client_ip(self):
                return (self.headers.get("X-Test-Client-IP") or super().client_ip()).strip()

        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        cls.srv.daemon_threads = True
        cls.port = cls.srv.server_address[1]
        cls.th = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.th.start()
        cls.host = f"127.0.0.1:{cls.port}"
        cls._devs = L.devices_load()                                 # Geraeteliste wiederherstellen
        cls.tok, _s = L.session_new(True, None)                      # Admin-Sitzung (lokal)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        for n, v in cls._saved.items():
            setattr(L, n, v)
        L.ALLOWED_NETS[:] = cls._nets
        L.own_ips = cls._own
        L.devices_save(cls._devs)
        shutil.rmtree(cls.dir, ignore_errors=True)

    def _req(self, path, headers=None, ip="127.0.0.1"):
        h = {"Host": self.host, "X-Test-Client-IP": ip}
        h.update(headers or {})
        c = HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", path, headers=h)
        r = c.getresponse()
        data = r.read()
        return r.status, data

    def _admin(self):
        return {"Cookie": f"{L.COOKIE_SESSION}={self.tok}"}

    def _family(self):
        tok = secrets.token_urlsafe(32)
        dev_id = secrets.token_hex(6)
        L.devices_save({"devices": [{"id": dev_id, "label": "Tablet", "hash": L._sha(tok),
                                     "created": "x", "created_ip": "192.168.1.20", "last_seen": "",
                                     "last_seen_ts": 0, "last_ip": "192.168.1.20", "role": "family"}]})
        sess, s = L.session_new(False, dev_id)
        return sess, tok

    def test_single_known_label(self):
        st, data = self._req("/api/logs?label=locAIdash", self._admin())
        self.assertEqual(st, 200, data)
        self.assertEqual([x["label"] for x in json.loads(data)["logs"]], ["locAIdash"])
        st, data = self._req("/api/logs?label=Strata", self._admin())
        self.assertEqual(st, 200, data)
        self.assertEqual([x["label"] for x in json.loads(data)["logs"]], ["Strata"])
        self.assertIn("strata-zeile", json.loads(data)["logs"][0]["lines"])

    def test_unknown_label_returns_404(self):
        for label in ("Nope", "..%2F..%2Fetc%2Fpasswd", "locAIdash/extra", "x" * 300):
            st, data = self._req("/api/logs?label=" + label, self._admin())
            self.assertEqual(st, 404, (label, data))
            self.assertFalse(json.loads(data)["ok"])

    def test_known_label_without_file_returns_404(self):
        # "Open WebUI" ist ein bekanntes Label, aber es gibt keine Log-Datei: 404, kein Lesefehler
        st, data = self._req("/api/logs?label=Open%20WebUI", self._admin())
        self.assertEqual(st, 404, data)

    def test_no_label_returns_full_list(self):
        st, data = self._req("/api/logs", self._admin())
        self.assertEqual(st, 200, data)
        labels = [x["label"] for x in json.loads(data)["logs"]]
        for want in ("locAIdash", "Basalt (Server)", "Strata"):
            self.assertIn(want, labels)

    def test_masking_still_applied(self):
        st, data = self._req("/api/logs?label=locAIdash", self._admin())
        self.assertEqual(st, 200, data)
        self.assertNotIn("GEHEIM123", data.decode())
        self.assertIn("***", data.decode())
        st, data = self._req("/api/logs", self._admin())             # volle Liste maskiert likewise
        self.assertNotIn("GEHEIM123", data.decode())

    def test_other_files_not_read(self):
        calls = []
        orig = L.tail_file
        L.tail_file = lambda p, n=25: (calls.append(p), orig(p, n))[1]
        try:
            st, _d = self._req("/api/logs?label=locAIdash", self._admin())
            self.assertEqual(st, 200)
            self.assertEqual(calls, [L.ACTION_LOG])                  # nur die gewaehlte Datei
            calls.clear()
            st, _d = self._req("/api/logs?label=Strata", self._admin())
            self.assertEqual(st, 200)
            self.assertEqual(calls, [L.STRATA_LOG_DIR / "strata.log"])
        finally:
            L.tail_file = orig

    def test_family_forbidden(self):
        sess, tok = self._family()
        h = {"Cookie": f"aib_device={tok}; {L.COOKIE_SESSION}={sess}"}
        st, data = self._req("/api/logs?label=locAIdash", h, ip="192.168.1.20")
        self.assertEqual(st, 403, data)
        st, data = self._req("/api/logs", h, ip="192.168.1.20")
        self.assertEqual(st, 403, data)


class StrataDiscover(unittest.TestCase):
    """strata_models_all() (28.12.): konfigurierte Eintraege zuerst (sie gewinnen immer), danach
    die in Strata's eigenen Run-Configs und Tabellen gefundenen Modelle. setup.py / *_family.py
    werden NUR als Text gelesen - nichts wird importiert oder ausgefuehrt. Unbekannte Familie oder
    unsichere Gross-/Kleinschreibung wird uebersprungen, nie geraten. Alle Dateien sind temporaer;
    echte Strata-Dateien werden nicht angefasst."""

    SETUP_TEXT = (
        'FAMILIES = {\n'
        '    "qwen": {\n'
        '        "title": "Qwen",\n'
        '        "name": "qwenx",\n'
        '    },\n'
        '    "long": {\n'
        '        "title": "Long",\n'
        '        "name": "qwenx-long",\n'
        '    },\n'
        '    "noname": {\n'
        '        "title": "Ohne Name",\n'
        '    },\n'
        '}\n'
        'OWN_PATH_FAMILIES = {\n'
        '    "own": {\n'
        '        "title": "Own",\n'
        '        "name": "ownx",\n'
        '        "models": {\n'
        '            "Q4": {"label": "q4"},\n'
        '        },\n'
        '    },\n'
        '}\n'
        'MODELS = {\n'
        '    "IQ3_S": {"label": "iq3 s"},\n'
        '}\n'
        'ALIAS = {\n'
        '    "iq3_s": "GSQ-RCO-IQ3_S",\n'
        '}\n'
        'OUTSIDE = {"name": "not-a-family"}\n'
    )
    MODULE_TEXT = (
        'FAMILY = "famx"\n'
        'TITLE = "Fam X"\n'
        'BUILDS = ("Ultra", "Compact")\n'
    )

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="locaidash-disc-", dir=TMP))
        self.setup_py = self.d / "setup.py"
        self.setup_py.write_text(self.SETUP_TEXT, encoding="utf-8")
        ctl = self.d / "strata_control"
        ctl.mkdir()
        (ctl / "famx_family.py").write_text(self.MODULE_TEXT, encoding="utf-8")
        self.log_dir = self.d / "install"
        self.log_dir.mkdir()
        self.model_file = self.d / "model-x.strata"
        self.model_file.write_text("x", encoding="utf-8")
        saved = (L.STRATA_SETUP, L.STRATA_LOG_DIR, L.STRATA_MODELS, dict(L._STRATA_DISCOVER_CACHE))

        def restore():
            L.STRATA_SETUP, L.STRATA_LOG_DIR, L.STRATA_MODELS = saved[0], saved[1], saved[2]
            L._STRATA_DISCOVER_CACHE.clear()
            L._STRATA_DISCOVER_CACHE.update(saved[3])

        self.addCleanup(restore)
        L.STRATA_SETUP = self.setup_py
        L.STRATA_LOG_DIR = self.log_dir
        L.STRATA_MODELS = []

    def _run(self, tag, model_name, args):
        (self.log_dir / f"strata-{tag}.json").write_text(
            json.dumps({"model_name": model_name, "args": args}), encoding="utf-8")

    def test_discovered_models(self):
        args = ["--model", str(self.model_file)]
        self._run("famx-ultra", "famx-ultra", args)
        self._run("qwenx-iq3_s", "qwenx-iq3_s", args)
        self._run("qwenx-long-q4", "qwenx-long-q4", args)
        ms = {m["id"]: m for m in L.strata_models_all()}
        self.assertEqual(set(ms), {"famx-ultra", "qwenx-iq3_s", "qwenx-long-q4"})
        # Spezialfamilie: FAMILY/TITLE aus dem Modul, Modelloeschluessel nur aus dem Modultext
        self.assertEqual((ms["famx-ultra"]["label"], ms["famx-ultra"]["family"], ms["famx-ultra"]["model"]),
                         ("Fam X Ultra", "famx", "Ultra"))
        # "IQ3_S" und "iq3_s" existieren beide: der strukturierte Dict-Key loest die Schreibung
        self.assertEqual((ms["qwenx-iq3_s"]["label"], ms["qwenx-iq3_s"]["family"], ms["qwenx-iq3_s"]["model"]),
                         ("Qwen IQ3_S", "qwen", "IQ3_S"))
        # laengster Familienname gewinnt: "qwenx-long-", nicht "qwenx-" + "long-q4"
        self.assertEqual((ms["qwenx-long-q4"]["label"], ms["qwenx-long-q4"]["family"], ms["qwenx-long-q4"]["model"]),
                         ("Long Q4", "long", "Q4"))
        self.assertTrue(all(m["context"] == "" and m["est_mib"] is None for m in ms.values()))

    def test_skips_undetermined_or_missing(self):
        self._run("famx-fehlt", "famx-fehlt", ["--model", str(self.d / "gibt-es-nicht.strata")])  # Modelldatei fehlt
        self._run("gibt-es-nicht-foo", "gibt-es-nicht-foo", ["--model", str(self.model_file)])    # Familie unbekannt
        self._run("famx-ohne-flag", "famx-ultra", ["--kv", "int8"])                               # kein --model/--pack
        (self.log_dir / "strata-famx-compact.choices.json").write_text(
            json.dumps({"model_name": "famx-compact", "args": ["--model", str(self.model_file)]}),
            encoding="utf-8")                                                                     # choices sind keine Run-Config
        self.assertEqual(L.strata_models_all(), [])

    def test_all_model_pack_paths_must_exist(self):
        # Modelldatei da, Pack-Pfad fehlt -> die Config wird uebersprungen (alle Pfade muessen existieren)
        self._run("qwenx-beides", "qwenx-iq3_s",
                  ["--model", str(self.model_file), "--pack", str(self.d / "pack-fehlt")])
        self.assertEqual(L.strata_models_all(), [])

    def test_family_scope_is_module_only(self):
        # "IQ3_S" steht in setup.py (Scope qwen), aber nicht im famx-Modul -> wird uebersprungen
        self._run("famx-iq3_s", "famx-iq3_s", ["--model", str(self.model_file)])
        self.assertEqual(L.strata_models_all(), [])

    def test_configured_entries_win(self):
        self._run("famx-ultra", "famx-ultra", ["--model", str(self.model_file)])
        # gleiche Familie+Modell (andere Schreibung): der konfigurierte Eintrag gewinnt
        L.STRATA_MODELS = [{"id": "eigene", "label": "Eigen", "family": "FAMX", "model": "ultra"}]
        self.assertEqual([m["id"] for m in L.strata_models_all()], ["eigene"])
        # gleiche ID: Erkennung entfaellt, auch wenn Familie/Modell anders sind
        L.STRATA_MODELS = [{"id": "famx-ultra", "label": "Anderer", "family": "ander", "model": "x"}]
        self.assertEqual([m["id"] for m in L.strata_models_all()], ["famx-ultra"])

    def test_missing_setup_means_configured_only(self):
        self._run("famx-ultra", "famx-ultra", ["--model", str(self.model_file)])
        L.STRATA_SETUP = self.d / "fehlend.py"        # gesetzt aber fehlend -> kein Fallback
        L.STRATA_MODELS = [{"id": "m1", "label": "Eins", "family": "f", "model": "m"}]
        self.assertEqual([m["id"] for m in L.strata_models_all()], ["m1"])

    def test_autodetect_picks_the_newest_version_dir_numerically(self):
        ctl = self.d / "la" / "Strata" / "components" / "control"
        for ver, text in (("0.1.96", "x = 1\n"), ("0.1.100", self.SETUP_TEXT)):
            (ctl / ver).mkdir(parents=True)
            (ctl / ver / "setup.py").write_text(text, encoding="utf-8")
        famx_ctl = ctl / "0.1.100" / "strata_control"
        famx_ctl.mkdir()
        (famx_ctl / "famx_family.py").write_text(self.MODULE_TEXT, encoding="utf-8")
        self._run("famx-ultra", "famx-ultra", ["--model", str(self.model_file)])
        # lexikografisch waere "0.1.96" die letzte ("9" > "1"); numerisch muss 0.1.100 gewinnen
        L.STRATA_SETUP = None
        saved_env = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = str(self.d / "la")

        def restore_env():
            if saved_env is None:
                os.environ.pop("LOCALAPPDATA", None)
            else:
                os.environ["LOCALAPPDATA"] = saved_env

        self.addCleanup(restore_env)
        self.assertEqual([(m["id"], m["family"], m["model"]) for m in L.strata_models_all()],
                         [("famx-ultra", "famx", "Ultra")])

    def test_autodetect_empty_base_stays_empty(self):
        la = self.d / "leer"
        la.mkdir()
        self._run("famx-ultra", "famx-ultra", ["--model", str(self.model_file)])
        L.STRATA_SETUP = None
        saved_env = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = str(la)

        def restore_env():
            if saved_env is None:
                os.environ.pop("LOCALAPPDATA", None)
            else:
                os.environ["LOCALAPPDATA"] = saved_env

        self.addCleanup(restore_env)
        self.assertEqual(L.strata_models_all(), [])

class WindowsCore(unittest.TestCase):
    """Windows core scope: WSL module off by default, fail-fast buttons, neutral templates and example config."""
    ROOT = Path(__file__).resolve().parent.parent

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="core-", dir=TMP))
        self.saved = {k: getattr(L, k) for k in ("OC_START", "OC_STOP", "OC_PC_BASALT", "SEARX_START", "SEARX_STOP",
                                                 "STRATA_STOP", "listeners", "spawn_watched", "ps_file", "_script_cmd", "_pc_spawn",
                                                 "act_searxng", "log_action",
                                                 "OWUI_POLL", "LOG_DIR", "OC_PC_ROOT", "OC_PC_DEFAULT", "OC_PC_STATE", "_oc_pc_model",
                                                 "OC_DESKTOP", "OC_DESKTOP_LOGS", "_OC_PC_PROCS", "_OC_PC_STOP_WAIT",
                                                 "_OC_DESKTOP_STOP_WAIT", "_taskkill", "_pid_running", "oc_desktop_state",
                                                 "_oc_desktop_main_pid", "_oc_desktop_port")}
        L.OC_START, L.OC_STOP = self.d / "OpenCode-Server-start.ps1", self.d / "OpenCode-Server-stop.ps1"
        L.OC_PC_BASALT = self.d / "Basalt-opencode.ps1"
        L.SEARX_START, L.SEARX_STOP = self.d / "SearXNG-start.ps1", self.d / "SearXNG-stop.ps1"
        L.STRATA_STOP = self.d / "Strata-stop.ps1"
        L.OC_PC_ROOT, L.OC_PC_DEFAULT, L.OC_PC_STATE = None, "", self.d / "opencode-pc.json"
        L.OC_DESKTOP = self.d / "ai.opencode.desktop" / "OpenCode.exe"     # never the real app
        L.OC_DESKTOP_LOGS = self.d / "oc-desktop-logs"
        L._OC_PC_PROCS = []
        L.listeners = lambda: {}
        L.OWUI_POLL = 0.05
        L.LOG_DIR = self.d
        L.spawn_watched = lambda *a, **k: self.fail("must not spawn without a script")
        L.ps_file = lambda *a, **k: self.fail("must not run without a script")
        L._pc_spawn = lambda *a, **k: self.fail("must not spawn without a script")
        L._oc_pc_model = lambda: {"engine": "basalt", "name": "Qwen4-35B-A3B"}   # default: a model runs

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(L, k, v)

    def text(self, p):
        return Path(p).read_text(encoding="utf-8")

    def test_wsl_is_off_by_default(self):
        self.assertFalse(L.WSL_ENABLED)
        self.assertEqual(L.wsl_related_status(), {})
        self.assertEqual(L._wsl_run(["--list"]), (-2, ""))
        self.assertIn("WSL_ENABLED", inspect.getsource(L.act_stop_all))
        cfg = json.loads(self.text(self.ROOT / "config.example.json"))
        self.assertIs(cfg["wsl"]["enabled"], False)
        self.assertEqual(cfg["engines"], [])
        self.assertEqual(cfg["tiles"], [])

    def test_full_stop_confirm_text_only_mentions_wsl_when_enabled(self):
        ui = self.text(self.ROOT / "ui" / "index.html")
        self.assertIn("!BOOT.wsl", ui)
        # WSL shows up in the head strip (display only) now, not in overview rows (16.12.)
        self.assertEqual(ui.count('class="svc-item svc-wsl"'), 4)

    def test_svc_strip_reserves_full_grid_space(self):
        # 19.12.: die Quellen-Leiste faengt den Platz fuer das volle Raster
        # (4 Reihen) plus "+N weitere anzeigen" fest ein, damit der Block
        # darunter nicht nach unten wandert (Topse).
        ui = self.text(self.ROOT / "ui" / "index.html")
        self.assertRegex(ui, r"\.svc-strip\{[^}]*min-height:")

    def test_missing_scripts_fail_fast(self):
        for r, tpl in ((L.act_opencode("start"), "opencode"), (L.act_opencode("stop"), "opencode"),
                       (L.act_opencode_restart(), "opencode"), (L.act_searxng("start"), "searxng"),
                       (L.act_searxng("restart"), "searxng"), (L.act_strata("stop"), "strata")):
            self.assertFalse(r["ok"], r)
            self.assertIn("nicht gefunden", r["message"])
            self.assertIn(f"templates/{tpl}/", r["message"])
            self.assertIn("AGENTS.md", r["message"])
        L.listeners = lambda: {8888: [("127.0.0.1", 1)]}
        r = L.act_searxng("stop")
        self.assertFalse(r["ok"])
        self.assertIn("templates/searxng/", r["message"])

    def test_strata_stop_reports_only_what_happened(self):
        L.STRATA_STOP.write_text("# fake", encoding="utf-8")
        up = {"serving": True, "app_running": True, "model": "m1", "http": 200}
        empty = {"serving": True, "app_running": True, "model": None, "http": 200}
        stuck = {"serving": True, "app_running": True, "model": None, "http": 503}
        off = {"serving": False, "app_running": True, "model": None}
        noise = "Ollama und Odysseus wurden nicht angefasst."
        cases = ((up, off, 0, True, "Strata gestoppt, Modell m1 entladen.", "Strata stopped, model m1 unloaded."),
                 (up, empty, 0, True, "Strata gestoppt, Modell m1 entladen.", "Strata stopped, model m1 unloaded."),
                 (empty, off, 0, True, "es war kein Modell geladen", "no model was loaded"),
                 (off, off, 0, True, "nichts zu stoppen", "nothing to stop"),
                 (up, up, 0, False, "Modell m1 ist weiter geladen", "model m1 is still loaded"),
                 (up, stuck, 0, False, "der Stopp hat nicht gewirkt", "the stop had no effect"))
        with unittest.mock.patch.object(L, "STRATA_STOP_WAIT", 0):
            for before, after, code, ok, de, en in cases:
                L.ps_file = lambda *a, _c=code, **k: (_c, noise)
                with unittest.mock.patch.object(L, "strata_model", side_effect=[before, after]):
                    r = L.act_strata("stop")
                self.assertIs(r["ok"], ok, r)
                self.assertIn(de, r["message"])
                self.assertNotIn("Odysseus", r["message"])
                self.assertIn(en, L.tr(r["message"], "en"))
            L.ps_file = lambda *a, **k: (3, "strata.cmd not found")
            with unittest.mock.patch.object(L, "strata_model", side_effect=[off, off]):
                r = L.act_strata("stop")
            self.assertFalse(r["ok"])
            self.assertIn("(Code 3). strata.cmd not found", r["message"])

    def test_backup_progress_line_in_message_bar(self):
        ui = self.text(self.ROOT / "ui" / "index.html")
        self.assertIn('row.id = "msgLive"', ui)
        self.assertIn('msgLiveSet(!(b.configured && b.running) ? null', ui)
        self.assertIn('(bkCardVisible() ? 3000 : 10000) : 60000', ui)
        self.assertEqual(ui.count('bk_live:"'), 2)      # de + en

    def test_missing_script_message_is_translated(self):
        en = L.tr(L.act_opencode("start")["message"], "en")
        self.assertIn("script not found", en)

    def test_early_exit_shows_code_and_log(self):
        L.OC_START.write_text("# fake", encoding="utf-8")
        L._script_cmd = lambda script: [sys.executable, "-c", "import sys; print('boom-detail'); sys.exit(5)"]
        L.spawn_watched = self.saved["spawn_watched"]
        t0 = time.time()
        r = L.act_opencode("start")
        self.assertLess(time.time() - t0, 15)
        self.assertFalse(r["ok"])
        self.assertIn("Code 5", r["message"])
        self.assertIn("boom-detail", r["message"])

    def test_opencode_no_model_exit7_shows_clean_message(self):
        # The phone start script exits 7 when no model runs; the dashboard then shows the same
        # clean message as the OpenCode-PC row (not the generic "script died with code N").
        L.OC_START.write_text("# fake", encoding="utf-8")
        L._script_cmd = lambda script: [sys.executable, "-c",
                                        "import sys; print('ERROR (exit 7): no model is running'); sys.exit(7)"]
        L.spawn_watched = self.saved["spawn_watched"]
        r = L.act_opencode("start")
        self.assertFalse(r["ok"])
        self.assertIn("Kein Modell laeuft - bitte zuerst ein Modell starten.", r["message"])
        self.assertIn("No model is running - please start a model first.", L.tr(r["message"], "en"))

    def test_success_when_port_opens(self):
        L.SEARX_START.write_text("# fake", encoding="utf-8")
        L._script_cmd = lambda script: [sys.executable, "-c", "import time; time.sleep(3)"]
        L.spawn_watched = self.saved["spawn_watched"]
        n = {"i": 0}

        def lis():
            n["i"] += 1
            return {} if n["i"] < 3 else {8888: [("127.0.0.1", 1)]}
        L.listeners = lis
        r = L.act_searxng("restart")
        self.assertTrue(r["ok"], r)

    def test_searxng_start(self):
        L.listeners = lambda: {8888: [("127.0.0.1", 1)]}
        r = L.act_searxng("start")
        self.assertTrue(r["ok"])
        self.assertEqual(r["message"], "SearXNG laeuft bereits.")
        self.assertEqual(L.tr(r["message"], "en"), "SearXNG is already running.")
        # not running: start script runs, dashboard waits for port 8888
        L.SEARX_START.write_text("# fake", encoding="utf-8")
        L._script_cmd = lambda script: [sys.executable, "-c", "import time; time.sleep(3)"]
        L.spawn_watched = self.saved["spawn_watched"]
        n = {"i": 0}

        def lis():
            n["i"] += 1
            return {} if n["i"] < 3 else {8888: [("127.0.0.1", 1)]}
        L.listeners = lis
        r = L.act_searxng("start")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["message"], "SearXNG gestartet.")
        self.assertEqual(L.tr(r["message"], "en"), "SearXNG started.")

    def test_searxng_autostart_starts_only_when_needed(self):
        # decision 16.12: SearXNG starts by itself in the background when locAIdash starts
        calls, logged = [], []
        L.act_searxng = lambda kind: calls.append(kind) or {"ok": True, "message": "SearXNG gestartet."}
        L.log_action = logged.append
        L.listeners = lambda: {8888: [("127.0.0.1", 1)]}
        L._searxng_autostart()
        self.assertEqual(calls, [])                        # already running: nothing to do
        L.listeners = lambda: {}
        L._searxng_autostart()
        self.assertEqual(calls, ["start"])
        # a failed start only goes to the action log
        calls.clear()
        L.act_searxng = lambda kind: {"ok": False, "message": "SearXNG: Skript nicht gefunden."}
        L._searxng_autostart()
        self.assertEqual(calls, [])
        self.assertTrue(logged and "nicht gefunden" in logged[-1])
        # a crashing start never escapes into the server
        L.act_searxng = lambda kind: (_ for _ in ()).throw(OSError("boom"))
        L._searxng_autostart()
        self.assertTrue(logged and "boom" in logged[-1])

    def test_opencode_pc_start(self):
        spawned = []

        class FakePopen:                       # the dashboard tracks the window via the Popen
            pid = 4242

            def poll(self):
                return None

        L._pc_spawn = lambda *a: spawned.append(a) or FakePopen()
        r = L.act_opencode_pc("start")
        self.assertFalse(r["ok"])            # fail fast, but never point to templates/ (none exist)
        self.assertIn("nicht gefunden", r["message"])
        self.assertIn("Basalt-opencode.ps1", r["message"])
        self.assertNotIn("templates/", r["message"])
        self.assertEqual(spawned, [])
        for bad in ("stopx", "restart", None, ""):   # only "start" and "stop" exist on this row
            r = L.act_opencode_pc(bad)
            self.assertFalse(r["ok"])
            self.assertEqual(r["message"], "Ungueltige Eingabe.")
        # stop without a tracked window: nothing to close, reported as already off
        r = L.act_opencode_pc("stop")
        self.assertTrue(r["ok"])
        self.assertEqual(r["message"], "OpenCode-PC-Terminal war bereits aus.")
        self.assertEqual(L.tr(r["message"], "en"), "OpenCode PC terminal was already off.")
        # script present: fire-and-forget in a visible window, no port waiting, no -Projekt
        # (opencode_pc.projects_root not configured -> the script's folder dialog stays, as before);
        # engine+model come from the fresh model check (no engine pulldown on this row)
        (self.d / "Basalt-opencode.ps1").write_text("# fake", encoding="utf-8")
        r = L.act_opencode_pc("start")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["message"], "OpenCode-PC (Basalt) startet in einem neuen Fenster.")
        self.assertEqual(len(spawned), 1)
        self.assertEqual(spawned[0], (self.d / "Basalt-opencode.ps1", "-Engine", "basalt",
                                      "-Modell", "Qwen4-35B-A3B"))
        self.assertEqual(spawned[0][0].name, "Basalt-opencode.ps1")
        self.assertIn("OpenCode PC (Basalt) is starting in a new window.", L.tr(r["message"], "en"))
        self.assertEqual(len(L._OC_PC_PROCS), 1)                     # window is tracked for Stoppen
        # no model runs anywhere: refuse and start nothing (engine/model start stays with the rows)
        n = len(spawned)
        L._oc_pc_model = lambda: None
        r = L.act_opencode_pc("start")
        self.assertFalse(r["ok"])
        self.assertEqual(r["message"], "Kein Modell laeuft - bitte zuerst ein Modell starten.")
        self.assertIn("No model is running", L.tr(r["message"], "en"))
        self.assertEqual(len(spawned), n)
        # basalt still loading: -Engine without -Modell; strata engine is accepted too (automatik)
        L._oc_pc_model = lambda: {"engine": "basalt", "name": None}
        r = L.act_opencode_pc("start")
        self.assertTrue(r["ok"], r)
        self.assertEqual(spawned[-1], (self.d / "Basalt-opencode.ps1", "-Engine", "basalt"))
        L._oc_pc_model = lambda: {"engine": "strata", "name": "m1"}
        r = L.act_opencode_pc("start")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["message"], "OpenCode-PC (Strata) startet in einem neuen Fenster.")
        self.assertEqual(spawned[-1], (self.d / "Basalt-opencode.ps1", "-Engine", "strata", "-Modell", "m1"))
        en = L.tr("OpenCode-PC-Startskript nicht gefunden: Basalt-opencode.ps1 (erwartet in X). "
                  "Keine Vorlage vorhanden: das Skript muss im tools_dir liegen.", "en")
        self.assertIn("No template exists", en)

    def test_opencode_pc_stop(self):
        # Stoppen closes only the windows this dashboard started - and only those
        class FakePopen:
            def __init__(self, pid, dead=False):
                self.pid, self._dead = pid, dead

            def poll(self):
                return 0 if self._dead else None

        L._OC_PC_STOP_WAIT = 0.05
        killed = []
        L._taskkill = lambda pids, force=False, timeout=30: killed.append((pids, force)) or 0
        # already-dead windows are dropped, nothing killed
        L._OC_PC_PROCS[:] = [FakePopen(11, dead=True)]
        r = L.act_opencode_pc("stop")
        self.assertTrue(r["ok"])
        self.assertEqual(r["message"], "OpenCode-PC-Terminal war bereits aus.")
        self.assertEqual(killed, [])
        self.assertEqual(L._OC_PC_PROCS, [])
        # live window: force-kill the tree, wait until gone, report stopped
        p = FakePopen(22)
        L._OC_PC_PROCS[:] = [p]
        L._taskkill = lambda pids, force=False, timeout=30: (killed.append((pids, force)), setattr(p, "_dead", True))[0]
        r = L.act_opencode_pc("stop")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["message"], "OpenCode-PC-Terminal gestoppt.")
        self.assertEqual(L.tr(r["message"], "en"), "OpenCode PC terminal stopped.")
        self.assertEqual(killed, [([22], True)])
        self.assertEqual(L._OC_PC_PROCS, [])
        # a window that survives the kill: reported as failure, kept out of the list only when dead
        p2 = FakePopen(33)
        L._OC_PC_PROCS[:] = [p2]
        r = L.act_opencode_pc("stop")
        self.assertFalse(r["ok"])
        self.assertIn("liess sich nicht schliessen", r["message"])
        self.assertIn("PID 33", r["message"])
        self.assertEqual(L._OC_PC_PROCS, [p2])

    def test_opencode_desktop_state(self):
        # state is matched by executable path - the terminal CLI can also be named opencode.exe
        exe = str(L.OC_DESKTOP)
        procs = [{"ProcessId": 7, "Name": "OpenCode.exe", "ExecutablePath": exe.upper()},   # case-insensitive
                 {"ProcessId": 8, "Name": "opencode.exe", "ExecutablePath": r"C:\other\opencode.exe"}]
        st = L.oc_desktop_state(procs)
        self.assertTrue(st["up"])
        self.assertIsNone(st["port"])                       # no log folder yet
        self.assertFalse(L.oc_desktop_state(procs[1:])["up"])
        self.assertFalse(L.oc_desktop_state([])["up"])
        # port: the newest log folder wins (names sort like timestamps)
        newer = self.d / "oc-desktop-logs" / "2026-12-15T10-00-00"
        newer.mkdir(parents=True)
        (newer / "main.log").write_text("start\nurl: 'http://127.0.0.1:28894'\n", encoding="utf-8")
        older = self.d / "oc-desktop-logs" / "2026-12-14T10-00-00"
        older.mkdir()
        (older / "main.log").write_text("url: 'http://127.0.0.1:1111'\n", encoding="utf-8")
        self.assertEqual(L._oc_desktop_port(), 28894)
        # main pid: renderer/GPU children (--type=) never count, only the app itself
        real_procs = L.processes
        try:
            L.processes = lambda: [{"ProcessId": 9, "Name": "OpenCode.exe", "ExecutablePath": exe,
                                    "CommandLine": f'"{exe}" --type=renderer'},
                                   {"ProcessId": 5, "Name": "OpenCode.exe", "ExecutablePath": exe,
                                    "CommandLine": f'"{exe}"'}]
            self.assertEqual(L._oc_desktop_main_pid(), 5)
        finally:
            L.processes = real_procs

    def test_opencode_desktop(self):
        # guards: missing exe, already running, unknown kind - nothing is ever spawned here
        r = L.act_opencode_desktop("start")
        self.assertFalse(r["ok"])
        self.assertIn("Nicht gefunden", r["message"])
        L.oc_desktop_state = lambda procs=None: {"up": True, "port": 1234}
        r = L.act_opencode_desktop("start")
        self.assertTrue(r["ok"])
        self.assertEqual(r["message"], "OpenCode-Desktop laeuft bereits.")
        self.assertEqual(L.tr(r["message"], "en"), "OpenCode Desktop is already running.")
        self.assertEqual(L.act_opencode_desktop("x")["message"], "Ungueltige Eingabe.")
        # stop while off: reported as already off
        L.oc_desktop_state = lambda procs=None: {"up": False, "port": None}
        r = L.act_opencode_desktop("stop")
        self.assertTrue(r["ok"])
        self.assertEqual(r["message"], "OpenCode-Desktop war bereits aus.")
        self.assertEqual(L.tr(r["message"], "en"), "OpenCode Desktop was already off.")
        # stop while running: graceful taskkill first, main pid only
        L._OC_DESKTOP_STOP_WAIT = 0.05
        running = {"on": True}
        L.oc_desktop_state = lambda procs=None: {"up": running["on"], "port": 1234}
        L._oc_desktop_main_pid = lambda: 555
        L._pid_running = lambda pid: running["on"]
        killed = []
        L._taskkill = lambda pids, force=False, timeout=30: (killed.append((pids, force)), running.update(on=False))[0]
        r = L.act_opencode_desktop("stop")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["message"], "OpenCode-Desktop gestoppt.")
        self.assertEqual(L.tr(r["message"], "en"), "OpenCode Desktop stopped.")
        self.assertEqual(killed, [([555], False)])          # graceful first, no /F
        # graceful does not work -> forced kill
        killed.clear()
        running["on"] = True

        def kill2(pids, force=False, timeout=30):
            killed.append((pids, force))
            if force:
                running["on"] = False
            return 0
        L._taskkill = kill2
        r = L.act_opencode_desktop("stop")
        self.assertTrue(r["ok"], r)
        self.assertEqual([f for _p, f in killed], [False, True])
        # nothing works: reported as failure
        killed.clear()
        running["on"] = True
        L._taskkill = lambda pids, force=False, timeout=30: killed.append((pids, force)) or 0
        r = L.act_opencode_desktop("stop")
        self.assertFalse(r["ok"])
        self.assertIn("liess sich nicht stoppen", r["message"])
        self.assertIn("PID 555", r["message"])
        # start for real: Popen with the exe (patched - the real app is never touched)
        L.OC_DESKTOP.parent.mkdir(parents=True, exist_ok=True)
        L.OC_DESKTOP.write_bytes(b"")
        L.oc_desktop_state = lambda procs=None: {"up": False, "port": None}
        seen = {}
        real_popen = L.subprocess.Popen
        L.subprocess.Popen = lambda *a, **k: seen.update(cmd=a[0]) or object()
        try:
            r = L.act_opencode_desktop("start")
            self.assertTrue(r["ok"], r)
            self.assertEqual(r["message"], "OpenCode-Desktop startet.")
            self.assertEqual(L.tr(r["message"], "en"), "OpenCode Desktop is starting.")
            self.assertEqual(seen["cmd"], [str(L.OC_DESKTOP)])
            # with a project pulldown: the folder goes as start argument (best effort) and is remembered
            root = self.d / "projects"
            root.mkdir()
            (root / "newsapp").mkdir()
            L.OC_PC_ROOT = root
            r = L.act_opencode_desktop("start", "newsapp")
            self.assertTrue(r["ok"], r)
            self.assertEqual(r["message"], "OpenCode-Desktop startet (Projekt: newsapp).")
            self.assertIn("project: newsapp", L.tr(r["message"], "en"))
            self.assertEqual(seen["cmd"], [str(L.OC_DESKTOP), str(root / "newsapp")])
            self.assertEqual(L.oc_pc_default(), "newsapp")
            # unknown project: refused, nothing spawned
            seen.clear()
            self.assertFalse(L.act_opencode_desktop("start", "../x")["ok"])
            self.assertEqual(seen, {})
        finally:
            L.subprocess.Popen = real_popen

    def test_opencode_desktop_needs_a_running_model(self):
        # decision 16.12: the desktop app needs a model - no model, nothing spawns
        L.OC_DESKTOP.parent.mkdir(parents=True, exist_ok=True)
        L.OC_DESKTOP.write_bytes(b"")
        L.oc_desktop_state = lambda procs=None: {"up": False, "port": None}
        L._oc_pc_model = lambda: None
        real_popen = L.subprocess.Popen
        L.subprocess.Popen = lambda *a, **k: self.fail("must not spawn the desktop app without a model")
        try:
            r = L.act_opencode_desktop("start")
        finally:
            L.subprocess.Popen = real_popen
        self.assertFalse(r["ok"])
        self.assertEqual(r["message"], "Kein Modell laeuft - bitte zuerst ein Modell starten.")
        self.assertEqual(L.tr(r["message"], "en"), "No model is running - please start a model first.")

    def test_opencode_pc_project(self):
        spawned = []
        L._pc_spawn = lambda *a: spawned.append(a)
        (self.d / "Basalt-opencode.ps1").write_text("# fake", encoding="utf-8")
        root = self.d / "projects"
        root.mkdir()
        for name in ("newsapp", "locaidash-dev"):
            (root / name).mkdir()
        (root / "file.txt").write_text("x", encoding="utf-8")     # not a folder -> not a project
        L.OC_PC_ROOT = root
        self.assertEqual(L.oc_pc_projects(), ["locaidash-dev", "newsapp"])
        self.assertEqual(L.oc_pc_default(), "locaidash-dev")      # first folder, nothing remembered yet
        # start passes -Engine/-Modell (from the fresh model check) and -Projekt <folder> so the
        # script skips its folder dialog
        r = L.act_opencode_pc("start", "newsapp")
        self.assertTrue(r["ok"], r)
        self.assertEqual(spawned[-1], (self.d / "Basalt-opencode.ps1", "-Engine", "basalt",
                                       "-Modell", "Qwen4-35B-A3B", "-Projekt", str(root / "newsapp")))
        self.assertEqual(r["message"], "OpenCode-PC (Basalt) startet in einem neuen Fenster (Projekt: newsapp).")
        self.assertIn("project: newsapp", L.tr(r["message"], "en"))
        # the choice is remembered on this PC (phone and dashboard preselect the same project)
        self.assertEqual(L.oc_pc_default(), "newsapp")
        self.assertEqual(json.loads(L.OC_PC_STATE.read_text(encoding="utf-8")), {"project": "newsapp"})
        # empty project falls back to the preselection; dry-run plan shows -Engine/-Modell and -Projekt too
        r = L.act_opencode_pc("start", "")
        self.assertTrue(r["ok"], r)
        self.assertEqual(spawned[-1], (self.d / "Basalt-opencode.ps1", "-Engine", "basalt",
                                       "-Modell", "Qwen4-35B-A3B", "-Projekt", str(root / "newsapp")))
        plan = L.dry_plan("opencode_pc_start", {"project": "locaidash-dev"})
        self.assertEqual(len(plan), 1)
        self.assertIn("-Engine", plan[0])
        self.assertIn("-Modell", plan[0])
        self.assertIn("-Projekt", plan[0])
        self.assertIn("locaidash-dev", plan[0])
        # only real subfolders: no traversal, no unknown names, no paths - nothing is spawned
        n = len(spawned)
        for bad in ("../x", "..\\x", "nope", str(root / "newsapp"), "file.txt"):
            self.assertFalse(L.act_opencode_pc("start", bad)["ok"], bad)
        self.assertEqual(len(spawned), n)
        # config default_project wins over "first folder" while nothing was started yet
        L.OC_PC_STATE.unlink()
        L.OC_PC_DEFAULT = "newsapp"
        self.assertEqual(L.oc_pc_default(), "newsapp")
        # projects_root unset -> old behaviour: no -Projekt, the script's dialog stays
        L.OC_PC_ROOT = None
        self.assertEqual(L.oc_pc_projects(), [])
        self.assertEqual(L.oc_pc_default(), "")
        r = L.act_opencode_pc("start", "newsapp")
        self.assertTrue(r["ok"], r)
        self.assertEqual(spawned[-1], (self.d / "Basalt-opencode.ps1", "-Engine", "basalt",
                                       "-Modell", "Qwen4-35B-A3B"))
        self.assertEqual(r["message"], "OpenCode-PC (Basalt) startet in einem neuen Fenster.")

    def test_new_service_buttons_in_ui(self):
        ui = self.text(self.ROOT / "ui" / "index.html")
        self.assertIn('data-act="searxng_start"', ui)
        self.assertIn('id="rowOcDesk" data-admin="1"', ui)    # desktop-app row, admin only
        self.assertIn('id="rowOcPc" data-admin="1"', ui)      # terminal row, admin only
        self.assertIn('data-act="opencode_desktop_start"', ui)
        self.assertIn('data-act="opencode_desktop_stop"', ui)
        self.assertIn('data-act="opencode_pc_start"', ui)
        self.assertIn('data-act="opencode_pc_stop"', ui)
        self.assertNotIn("ocPcEngine", ui)                    # no engine pulldown: engine+model come from the running model
        self.assertNotIn("data-engine-sel", ui)
        self.assertIn('id="ocPcProject"', ui)                 # project pulldowns (filled from BOOT, hidden when unset)
        self.assertIn('id="ocDeskProject"', ui)
        self.assertIn('data-project-sel="ocPcProject"', ui)
        self.assertIn('data-project-sel="ocDeskProject"', ui)
        self.assertIn('data-dlg="ocDeskDlg"', ui)             # stop buttons ask with a warning dialog ...
        self.assertIn('data-dlg="ocTermDlg"', ui)
        self.assertIn('data-dlg="fsDlg"', ui)                 # AI Full Stop asks with the checkbox dialog
        self.assertNotIn('data-confirm="c_stop_all"', ui)
        # the sources map drives both: hiding the opencode source hides all three rows, and the
        # services-card reorder moves them as one group — stacked Desktop, Terminal, Phone
        self.assertIn('"rowOcDesk", "rowOcPc", "rowOc"', ui)
        self.assertNotIn('class="auto"', ui)                  # the Automatik chip is gone (Topse 15.12.)

    def test_basalt_preflight(self):
        saved = L.BASALT_BIN, L.BASALT_HELPER, L.BASALT_MODELS, L.gpu_holders
        L.BASALT_BIN, L.BASALT_HELPER, L.BASALT_MODELS = self.d / "nope.exe", self.d / "nope.py", self.d
        L.gpu_holders = lambda: {"basalt_holds": False, "strata_holds": False, "strata_procs": []}
        (self.d / "m.basalt").write_text("x")
        try:
            r = L.act_basalt("start", "m.basalt")
        finally:
            L.BASALT_BIN, L.BASALT_HELPER, L.BASALT_MODELS, L.gpu_holders = saved
        self.assertFalse(r["ok"])
        self.assertIn("basalt.exe nicht gefunden", r["message"])

    def test_new_templates_are_neutral(self):
        want = {"opencode": ["OpenCode-Server-start.ps1", "OpenCode-Server-stop.ps1", "opencode.config.example.json"],
                "searxng": ["SearXNG-start.ps1", "SearXNG-stop.ps1", "searxng.config.example.json"],
                "strata": ["Strata-stop.ps1"]}
        for sub, names in want.items():
            for n in names:
                t = self.text(self.ROOT / "templates" / sub / n)
                bad = ["Write-" + "Host", "Read-" + "Host", "Hand" + "y"]
                for env in ("USERNAME", "COMPUTERNAME"):
                    v = os.environ.get(env, "")
                    if len(v) >= 4:
                        bad.append(v)
                for ip in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", t):
                    if ip not in ("127.0.0.1", "0.0.0.0"):
                        bad.append(ip)
                for b in bad:
                    self.assertNotIn(b.lower(), t.lower(), n)
                if n.endswith(".json"):
                    json.loads(t)
                else:
                    self.assertIn("exit", t)
        st = self.text(self.ROOT / "templates" / "opencode" / "OpenCode-Server-start.ps1")
        self.assertIn("STRATA_API_KEY", st)
        self.assertIn("Mask", st)

    def test_docs_mention_scope(self):
        a = self.text(self.ROOT / "AGENTS.md")
        for need in ("detect", "templates/opencode", "templates/searxng", "templates/strata", "wsl.enabled"):
            self.assertIn(need, a, need)
        for setup in ("docs/en/setup.md", "docs/de/setup.md"):
            s = self.text(self.ROOT / setup)
            self.assertIn("wsl", s.lower())
            self.assertIn("templates/opencode", s)
        self.assertIn("wsl.enabled", self.text(self.ROOT / "CHANGELOG.md").split("## [0.3.0]")[0])
        for p in (self.ROOT / "AGENTS.md", self.ROOT / "README.md", self.ROOT / "README.de.md"):
            self.assertNotIn("Hand" + "y", self.text(p), p.name)


class PhoneLogin(unittest.TestCase):
    """One-tap phone login (act_opencode_phone_login, Idee Topse 15.12.): single-use link
    from the running phone server. Network and files are mocked - no real server, and the real
    password file is never read."""

    ROOT = Path(__file__).resolve().parent.parent

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="oclogin-", dir=TMP))
        self.saved = {k: getattr(L, k) for k in ("TOOLS", "OC_CFG", "listeners", "_oc_pair_code", "pair_host")}
        L.TOOLS = self.d
        L.OC_CFG = self.d / "opencode.config.json"
        L.listeners = lambda: {}
        L.pair_host = lambda: "192.168.9.9"
        self.calls = []

        def fake(host, pw):
            self.calls.append((host, pw))
            return 200, "PAIRCODE123"
        L._oc_pair_code = fake

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(L, k, v)

    def test_server_down_says_start_first(self):
        r = L.act_opencode_phone_login()
        self.assertFalse(r["ok"])
        self.assertEqual(r["message"], "OpenCode-Phone-Server laeuft nicht - bitte zuerst starten.")
        self.assertEqual(L.tr(r["message"], "en"), "The OpenCode Phone server is not running - please start it first.")

    def test_loopback_only_cannot_reach_from_phone(self):
        L.listeners = lambda: {4096: [("127.0.0.1", 1)]}
        r = L.act_opencode_phone_login()
        self.assertFalse(r["ok"])
        self.assertIn("nur auf diesem PC", r["message"])
        self.assertIn("only listens on this PC", L.tr(r["message"], "en"))

    def test_all_interfaces_uses_pair_host(self):
        L.listeners = lambda: {4096: [("0.0.0.0", 1)]}
        (self.d / "opencode-server.pw").write_text("P" * 32, encoding="utf-8")
        r = L.act_opencode_phone_login()
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.calls[-1][0], "192.168.9.9")
        self.assertEqual(r["url"], "http://192.168.9.9:4096/auth/connect/PAIRCODE123")

    def test_link_and_password_never_leaks(self):
        L.listeners = lambda: {4096: [("192.168.178.93", 8212)]}
        (self.d / "opencode-server.pw").write_text("Geheim" * 8, encoding="utf-8")
        r = L.act_opencode_phone_login()
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.calls[-1], ("192.168.178.93", "Geheim" * 8))   # host + password from the file
        self.assertEqual(r["url"], "http://192.168.178.93:4096/auth/connect/PAIRCODE123")
        self.assertEqual(r["message"], "Anmeldelink bereit - 5 Minuten gueltig, einmalig nutzbar.")
        self.assertIn("5 minutes", L.tr(r["message"], "en"))
        blob = json.dumps(r, ensure_ascii=False)
        self.assertNotIn("GeheimGeheim", blob)          # the password is nowhere in the response

    def test_password_file_from_config(self):
        L.listeners = lambda: {4096: [("10.0.0.5", 1)]}
        (self.d / "my.pw").write_text("Y" * 20, encoding="utf-8")
        L.OC_CFG.write_text(json.dumps({"password_file": "my.pw"}), encoding="utf-8")
        r = L.act_opencode_phone_login()
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.calls[-1], ("10.0.0.5", "Y" * 20))

    def test_missing_password_file(self):
        L.listeners = lambda: {4096: [("192.168.178.93", 1)]}
        r = L.act_opencode_phone_login()
        self.assertFalse(r["ok"])
        self.assertIn("Passwort-Datei nicht gefunden", r["message"])
        self.assertIn("Password file not found", L.tr(r["message"], "en"))

    def test_short_password_file(self):
        L.listeners = lambda: {4096: [("192.168.178.93", 1)]}
        (self.d / "opencode-server.pw").write_text("kurz", encoding="utf-8")
        r = L.act_opencode_phone_login()
        self.assertFalse(r["ok"])
        self.assertIn("leer oder zu kurz", r["message"])

    def test_401_says_restart(self):
        L.listeners = lambda: {4096: [("192.168.178.93", 1)]}
        (self.d / "opencode-server.pw").write_text("Z" * 32, encoding="utf-8")
        L._oc_pair_code = lambda host, pw: (401, "")
        r = L.act_opencode_phone_login()
        self.assertFalse(r["ok"])
        self.assertIn("neu starten", r["message"])
        self.assertIn("restart", L.tr(r["message"], "en"))

    def test_server_not_answering(self):
        L.listeners = lambda: {4096: [("192.168.178.93", 1)]}
        (self.d / "opencode-server.pw").write_text("W" * 32, encoding="utf-8")
        L._oc_pair_code = lambda host, pw: (0, "")
        r = L.act_opencode_phone_login()
        self.assertFalse(r["ok"])
        self.assertEqual(r["message"], "Phone-Server antwortet nicht.")
        self.assertEqual(L.tr(r["message"], "en"), "The phone server did not answer.")

    def test_registered_admin_only_with_dry_plan_and_ui_button(self):
        self.assertIn("opencode_phone_login", L.ACTIONS)
        self.assertNotIn("opencode_phone_login", L.FAMILY_MODEL_ACTIONS)   # family devices never see/run it
        self.assertFalse(L.role_allows("family", "opencode_phone_login"))
        self.assertTrue(L.role_allows("admin", "opencode_phone_login"))
        self.assertTrue(L.dry_plan("opencode_phone_login"))
        ui = (self.ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-act="opencode_phone_login"', ui)
        self.assertIn('id="ocLoginDlg"', ui)


class Memory(unittest.TestCase):
    """memory.json store + injection block (offline; data_dir is the temp dir from the top)."""

    def setUp(self):
        try:
            L.MEMORY_FILE.unlink()
        except OSError:
            pass

    def test_broken_file_is_empty(self):
        L.MEMORY_FILE.write_text("{junk", encoding="utf-8")
        self.assertEqual(L.memory_load(), [])
        self.assertEqual(L.memory_block(), "")

    def test_add_load_roundtrip(self):
        e = L.memory_add("  Wir nutzen Strata fuer alles.  ", "test_2026-12-13_00-00")
        entries = L.memory_load()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["text"], "Wir nutzen Strata fuer alles.")   # trimmed
        self.assertEqual(entries[0]["chat"], "test_2026-12-13_00-00")
        self.assertEqual(entries[0]["id"], e["id"])
        blk = L.memory_block()
        self.assertTrue(blk.startswith("Aus frueheren Gespraechen"))
        self.assertIn("- Wir nutzen Strata fuer alles.", blk)

    def test_entry_and_block_limits(self):
        for i in range(60):
            L.memory_add("Eintrag Nr. " + str(i) + " " + "x" * 380)
        entries = L.memory_load()
        self.assertLessEqual(len(entries), L.MEMORY_MAX_ENTRIES)
        self.assertTrue(entries[-1]["text"].startswith("Eintrag Nr. 59"))   # newest kept, oldest dropped
        self.assertTrue(all(len(e["text"]) <= L.MEMORY_ENTRY_MAX for e in entries))
        blk = L.memory_block()
        self.assertLessEqual(len(blk), L.MEMORY_BLOCK_MAX + 64)             # header on top of the budget
        self.assertIn("Eintrag Nr. 59", blk)
        self.assertNotIn("Eintrag Nr. 10 ", blk)                            # far too old to fit

    def test_family_block_chronological_and_garbage(self):
        self.assertEqual(L._memory_block_from([]), "")
        self.assertEqual(L._memory_block_from(None), "")
        fam = L._memory_block_from(["Erster Satz.", 42, "", "Zweiter Satz."])
        self.assertIn("- Erster Satz.", fam)
        self.assertIn("- Zweiter Satz.", fam)
        self.assertNotIn("42", fam)                                         # only real strings
        self.assertLess(fam.index("Erster Satz."), fam.index("Zweiter Satz."))

    def test_suggest_without_engine(self):
        saved = L.chat_engine_pick
        L.chat_engine_pick = lambda: (None, "", None, {})
        try:
            self.assertIsNone(L.chat_memory_suggest("Die Hauptstadt von Frankreich ist Paris."))
        finally:
            L.chat_engine_pick = saved


class Prompts(unittest.TestCase):
    """prompts.json collection (autocomplete, 18.12.; offline - data_dir is the temp dir
    from the top, like the Memory class above)."""

    def setUp(self):
        L.PROMPTS_FILE.parent.mkdir(parents=True, exist_ok=True)   # standalone: data dir may not exist
        try:
            L.PROMPTS_FILE.unlink()
        except OSError:
            pass

    def test_broken_file_is_empty(self):
        L.PROMPTS_FILE.write_text("{junk", encoding="utf-8")
        self.assertEqual(L.prompts_load(), [])

    def test_add_load_roundtrip(self):
        e = L.prompts_add("  Was ist Standby?  ")
        entries = L.prompts_load()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["text"], "Was ist Standby?")   # trimmed
        self.assertEqual(entries[0]["count"], 1)
        self.assertEqual(entries[0]["id"], e["id"])
        e2 = L.prompts_add("x" * (L.PROMPT_ENTRY_MAX + 100))
        self.assertEqual(len(e2["text"]), L.PROMPT_ENTRY_MAX)

    def test_add_empty_is_noop(self):
        self.assertIsNone(L.prompts_add("   "))
        self.assertEqual(L.prompts_load(), [])

    def test_same_text_bumps_count_not_duplicates(self):
        L.prompts_add("Wie starte ich Basalt?")
        e = L.prompts_add("Wie starte ich Basalt?")
        entries = L.prompts_load()
        self.assertEqual(len(entries), 1)
        self.assertEqual(e["count"], 2)

    def test_use_bumps_count(self):
        e = L.prompts_add("Frage A")
        self.assertIsNone(L.prompts_use("gib-mir-nicht"))
        L.prompts_use(e["id"])
        self.assertEqual(L.prompts_load()[0]["count"], 2)

    def test_update_and_delete(self):
        e = L.prompts_add("Alt")
        self.assertIsNone(L.prompts_update("gib-mir-nicht", "X"))
        self.assertIsNone(L.prompts_update(e["id"], "   "))
        up = L.prompts_update(e["id"], "  Neu  ")
        self.assertEqual(up["text"], "Neu")
        self.assertTrue(L.prompts_delete(e["id"]))
        self.assertFalse(L.prompts_delete(e["id"]))   # unknown id
        self.assertEqual(L.prompts_load(), [])

    def test_cap_drops_oldest(self):
        for i in range(L.PROMPTS_MAX + 5):
            L.prompts_add("Frage " + str(i))
        entries = L.prompts_load()
        self.assertLessEqual(len(entries), L.PROMPTS_MAX)
        self.assertEqual(entries[-1]["text"], "Frage " + str(L.PROMPTS_MAX + 4))   # newest kept
        self.assertNotIn("Frage 0", [e["text"] for e in entries])                   # oldest dropped


class ChatExtras(unittest.TestCase):
    """Gear-batch: chat settings, memory update/delete, full-text search, document
    extraction (txt/md/docx/pdf) and the web-search source post-filter (offline)."""

    def setUp(self):
        for p in (L.CHAT_SETTINGS_FILE, L.MEMORY_FILE):
            try:
                p.unlink()
            except OSError:
                pass

    def tearDown(self):
        for p in (L.CHAT_SETTINGS_FILE, L.MEMORY_FILE):
            try:
                p.unlink()
            except OSError:
                pass

    # ---- settings roundtrip ----
    def test_settings_roundtrip(self):
        r = L.chat_settings_set({"default_prompt": "  Keep it short.  ",
                                 "web_preferred": ["x.com", "", "  y.com  "],
                                 "web_excluded": ["z.com"],
                                 "bogus": "ignored"})
        self.assertEqual(r["default_prompt"], "Keep it short.")
        self.assertEqual(r["web_preferred"], ["x.com", "y.com"])
        self.assertEqual(r["web_excluded"], ["z.com"])
        self.assertNotIn("bogus", L.chat_settings_get())

    def test_settings_limits_and_broken_file(self):
        L.chat_settings_set({"default_prompt": "p" * 5000,
                             "web_preferred": ["d%02d.com" % i for i in range(25)]})
        st = L.chat_settings_get()
        self.assertEqual(len(st["default_prompt"]), 4000)
        self.assertEqual(len(st["web_preferred"]), 20)
        L.CHAT_SETTINGS_FILE.write_text("{junk", encoding="utf-8")
        self.assertEqual(L.chat_settings_get(),
                         {"default_prompt": "", "web_preferred": [], "web_excluded": [],
                          "temperature": None})

    # ---- temperature slider (13.12.) ----
    def test_chat_temperature_norm(self):
        self.assertEqual(L._chat_temp_norm(1.2), 1.2)
        self.assertEqual(L._chat_temp_norm(0), 0.0)
        self.assertEqual(L._chat_temp_norm(2.7), 1.5)     # clamped to the max
        self.assertEqual(L._chat_temp_norm(-3), 0.0)      # floored at greedy
        self.assertEqual(L._chat_temp_norm(0.30000000000000004), 0.3)
        self.assertIsNone(L._chat_temp_norm("abc"))       # not a number
        self.assertIsNone(L._chat_temp_norm(True))        # bool is no number here
        self.assertIsNone(L._chat_temp_norm(None))

    def test_chat_temperature_roundtrip(self):
        r = L.chat_settings_set({"temperature": 1.2})
        self.assertEqual(r["temperature"], 1.2)
        r = L.chat_settings_set({"temperature": 9})       # clamped on the way in
        self.assertEqual(r["temperature"], 1.5)
        r = L.chat_settings_set({"temperature": "x"})     # invalid: unset again
        self.assertIsNone(r["temperature"])
        self.assertNotIn("temperature",
                         json.loads(L.CHAT_SETTINGS_FILE.read_text(encoding="utf-8")))

    # ---- persistent chat access switches ----
    def test_chat_access_switches_roundtrip_and_preserve_settings(self):
        L.chat_settings_set({"default_prompt": "Keep this prompt"})
        expected = {"chat_off": True, "family_chat_off": True}
        self.assertEqual(L.chat_access_set(expected), expected)
        self.assertEqual(L.chat_access_get(), expected)
        self.assertEqual(L.chat_settings_get()["default_prompt"], "Keep this prompt")
        stored = json.loads(L.CHAT_SETTINGS_FILE.read_text(encoding="utf-8"))
        self.assertIs(stored["chat_off"], True)
        self.assertIs(stored["family_chat_off"], True)
        # Invalid values are ignored instead of accidentally unlocking or locking chat.
        self.assertEqual(L.chat_access_set({"chat_off": "yes"}), expected)
        self.assertEqual(L.chat_access_set({"chat_off": False, "family_chat_off": False}),
                         {"chat_off": False, "family_chat_off": False})

    def test_chat_access_roles_and_device_permission(self):
        admin = {"local": True}
        family = {"local": False, "device": {"role": "family", "chat": True}}
        no_chat = {"local": False, "device": {"role": "family", "chat": False}}
        L.chat_access_set({"chat_off": False, "family_chat_off": False})
        self.assertTrue(L.chat_allowed(admin))
        self.assertTrue(L.chat_allowed(family))
        self.assertFalse(L.chat_allowed(no_chat))
        L.chat_access_set({"family_chat_off": True})
        self.assertTrue(L.chat_allowed(admin))       # family lock leaves admin chats on
        self.assertFalse(L.chat_allowed(family))
        self.assertFalse(L.chat_allowed(no_chat))
        L.chat_access_set({"chat_off": True, "family_chat_off": False})
        self.assertFalse(L.chat_allowed(admin))      # global lock includes local admins
        self.assertFalse(L.chat_allowed(family))

    def test_chat_access_stop_active_run(self):
        with L.CHAT_RUN_LOCK:
            previous = L.CHAT_RUN

        def restore():
            with L.CHAT_RUN_LOCK:
                L.CHAT_RUN = previous
        self.addCleanup(restore)

        class Response:
            closed = False

            def close(self):
                self.closed = True

        event = threading.Event()
        response = Response()
        admin_run = {"event": event, "role": "admin", "active": True, "response": response}
        with L.CHAT_RUN_LOCK:
            L.CHAT_RUN = admin_run
        # A directly supplied snapshot may be stale. The saved state wins.
        L.chat_access_set({"chat_off": False, "family_chat_off": True})
        self.assertEqual(L.chat_stop_disabled_runs({"chat_off": True, "family_chat_off": False}), 0)
        self.assertFalse(event.is_set())
        L.chat_access_set({"chat_off": True, "family_chat_off": False})
        self.assertEqual(L.chat_stop_disabled_runs({"chat_off": False, "family_chat_off": True}), 1)
        self.assertTrue(event.is_set())
        self.assertTrue(response.closed)

        family_event = threading.Event()
        family_run = {"event": family_event, "role": "family", "active": True}
        with L.CHAT_RUN_LOCK:
            L.CHAT_RUN = family_run
        L.chat_access_set({"chat_off": False, "family_chat_off": True})
        self.assertEqual(L.chat_stop_disabled_runs(), 1)
        self.assertTrue(family_event.is_set())

    def test_chat_access_stop_finishing_run_blocks_final_done(self):
        with L.CHAT_RUN_LOCK:
            previous = L.CHAT_RUN

        def restore():
            with L.CHAT_RUN_LOCK:
                L.CHAT_RUN = previous
        self.addCleanup(restore)

        event = threading.Event()
        run = {"event": event, "role": "admin", "active": True, "finishing": True}
        with L.CHAT_RUN_LOCK:
            L.CHAT_RUN = run

        access, stopped = L.chat_access_update({"chat_off": True})
        self.assertEqual(access, {"chat_off": True, "family_chat_off": False})
        self.assertEqual(stopped, 1)
        self.assertTrue(event.is_set())
        self.assertFalse(L._chat_begin_final_done(run, lambda: False))
        self.assertEqual(L._chat_run_finish(run, True), "stopped")

    def test_chat_access_lock_blocks_later_final_save(self):
        event = threading.Event()
        run = {"event": event, "role": "admin", "active": True, "finishing": True}
        L.chat_access_set({"chat_off": True})  # saved without stopping, as another writer could do
        writes = []
        self.addCleanup(setattr, L, "chat_save", L.chat_save)
        L.chat_save = writes.append

        self.assertFalse(L._chat_save_run({"id": "locked_final_save", "messages": []}, run, lambda: False))
        self.assertEqual(writes, [])
        self.assertTrue(event.is_set())

    def test_chat_access_unlock_allows_final_done(self):
        event = threading.Event()
        run = {"event": event, "role": "admin", "active": True}
        L.chat_access_set({"chat_off": True})
        L.chat_access_set({"chat_off": False})

        self.assertTrue(L._chat_begin_final_done(run, lambda: False))
        self.assertTrue(run["finishing"])
        self.assertFalse(event.is_set())

    def test_chat_access_ui_controls_and_tab_lock(self):
        html = L.main_page("n", "csrf", True, "127.0.0.1", "admin")
        for token in ("chatAccessControls", "chatOffAll", "chatOffFamily", "chatAccessLocked",
                      "chatAccessApply", "chat_access_saved", "function chatAccessApply(access, force = false)",
                      "force || document.activeElement !== all", "chatAccessApply(CHAT.access || {}, true)",
                      "BOOT.chat.access_denied = true", "BOOT.chat.access_denied = false",
                      "const disabled = chatAccessLocked() || CHAT.enabled === false;"):
            self.assertIn(token, html)
        self.assertIn('data-tab="chat"', html)
        self.assertIn('b.dataset.tab === "chat" && chatAccessLocked()', html)
        apply = html.split("function chatAccessApply(", 1)[1].split("\nfunction ", 1)[0]
        self.assertNotIn("else if (chatInited)", apply)
        deny = html.split("function chatAccessDeny(){", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("access_denied", deny)
        self.assertIn("chatAccessApply(CHAT.access || {}, true)", deny)
        locked = html.split("function chatAccessLocked(){", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("access_denied", locked)

    def test_chat_stop_waits_for_server_confirmation(self):
        ui = Path(__file__).resolve().parents[1] / "ui" / "index.html"
        html = ui.read_text(encoding="utf-8")
        stop = html.split("async function chatStopRun(){", 1)[1].split("\n}", 1)[0]
        self.assertIn("const ctrl = chatCtrl;", stop)
        self.assertIn("if (chatStopPending && chatStopPending.ctrl === ctrl) return;", stop)
        self.assertIn("chatStopPending = {ctrl: ctrl, runId: ctrl.runId};", stop)
        self.assertIn("const r = await fetch(\"/api/chat/stop\"", stop)
        self.assertIn("body: JSON.stringify({run_id: ctrl.runId}),", stop)
        self.assertIn("if (!ok) { msg(t(\"err_conn\"), false); return; }", stop)
        self.assertIn("if (chatStopPending && chatStopPending.ctrl === ctrl) chatStopPending = null;", stop)
        self.assertIn("if (chatCtrl !== ctrl) return;", stop)
        self.assertIn("ctrl.abort();", stop)
        self.assertNotIn("chatCtrl.abort()", stop)
        self.assertLess(stop.index("const r = await fetch"), stop.rindex("ctrl.abort();"))

        send = html.split("async function chatSend(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("if (!ctrl.signal.aborted && !chatFam && !st.done && !st.err && st.cid) st.bg = true;", send)
        self.assertIn("else if (!ctrl.signal.aborted) msg(t(\"err_conn\"), false);", send)
        finish = html.split("async function chatFinish(", 1)[1].split("\n}", 1)[0]
        self.assertIn("if (st.bg || st.cut)", finish)
        self.assertIn("chatBgPoll(st, 0);", finish)

    # ---- memory update / delete ----
    def test_memory_update_delete(self):
        a = L.memory_add("Erster Eintrag.", "test_2026-12-13_10-00")
        b = L.memory_add("Zweiter Eintrag.", "test_2026-12-13_10-01")
        e = L.memory_update(a["id"], "  Neuer Text  ")
        self.assertIsNotNone(e)
        self.assertEqual(e["text"], "Neuer Text")
        self.assertEqual([x["text"] for x in L.memory_load()], ["Neuer Text", "Zweiter Eintrag."])
        self.assertIsNone(L.memory_update("does_not_exist", "x"))
        self.assertIsNone(L.memory_update(a["id"], "   "))
        self.assertTrue(L.memory_delete(b["id"]))
        self.assertFalse(L.memory_delete("does_not_exist"))
        self.assertEqual([x["id"] for x in L.memory_load()], [a["id"]])

    # ---- full-text search ----
    def _mk_chat(self, cid, updated, messages):
        d = L.CHAT_DIR / cid
        d.mkdir(parents=True, exist_ok=True)
        (d / "chat.json").write_text(json.dumps({"id": cid, "title": "T " + cid,
                                                 "updated": updated, "messages": messages}),
                                     encoding="utf-8")

    def test_chats_search(self):
        try:
            self._mk_chat("test_2026-12-13_10-00", "13.12.2026 10:00:00", [
                {"role": "user", "content": "Wie ist das Wetter in Berlin?"},
                {"role": "assistant", "content": "Das Wetter in Berlin ist sonnig."},
                {"role": "user", "content": "Danke!"},
            ])
            self._mk_chat("test_2026-12-13_09-00", "13.12.2026 09:00:00", [
                {"role": "user", "content": "Wetter in Wien?"},
                {"marker": True, "summary": "Alte Zusammenfassung ueber das Wetter."},
            ])
            self.assertEqual(L.chats_search("wetter")[:1][0]["id"], "test_2026-12-13_10-00")  # newest first
            self.assertEqual(len(L.chats_search("wetter")), 3)                                # marker skipped
            self.assertIn("Wetter in Berlin", L.chats_search("wetter")[0]["snippet"])
            self.assertEqual(L.chats_search("x"), [])                                        # too short
            self.assertEqual(L.chats_search(""), [])
            self.assertEqual(L.chats_search("gibt es nicht"), [])
        finally:
            for cid in ("test_2026-12-13_10-00", "test_2026-12-13_09-00"):
                try:
                    (L.CHAT_DIR / cid).joinpath("chat.json").unlink()
                    (L.CHAT_DIR / cid).rmdir()
                except OSError:
                    pass

    def test_chats_search_per_chat_cap(self):
        try:
            msgs = [{"role": "user", "content": "wetter " * 1} for _ in range(6)]
            self._mk_chat("test_2026-12-13_08-00", "13.12.2026 08:00:00", msgs)
            self.assertEqual(len(L.chats_search("wetter")), L.CHAT_SEARCH_PER_CHAT)
        finally:
            try:
                (L.CHAT_DIR / "test_2026-12-13_08-00" / "chat.json").unlink()
                (L.CHAT_DIR / "test_2026-12-13_08-00").rmdir()
            except OSError:
                pass

    # ---- autocomplete stage 2: question index over all chats (18.12.) ----
    def test_chat_ac_index(self):
        try:
            self._mk_chat("test_2026-12-13_10-00", "13.12.2026 10:00:00", [
                {"role": "user", "content": "Was ist Standby?"},
                {"role": "assistant", "content": "Was ist Standby?"},   # only user questions count
                {"role": "user", "content": "Was ist Standby?"},
                {"marker": True, "summary": "Was ist Standby?"},        # marker skipped
                {"role": "user", "content": "   "},                     # empty skipped
            ])
            self._mk_chat("test_2026-12-13_09-00", "13.12.2026 09:00:00", [
                {"role": "user", "content": "Was ist Standby?"},
                {"role": "user", "content": "Wie ist das Wetter?"},
            ])
            (L.CHAT_DIR / "test_2026-12-13_08-00").mkdir(parents=True, exist_ok=True)
            (L.CHAT_DIR / "test_2026-12-13_08-00" / "chat.json").write_text("{junk", encoding="utf-8")
            idx = L.chat_ac_index()
            # distinct, most used first, ties by text; broken chat skipped
            self.assertEqual(idx, [{"text": "Was ist Standby?", "count": 3},
                                   {"text": "Wie ist das Wetter?", "count": 1}])
            self.assertEqual(L.chat_ac_index(limit=1), [{"text": "Was ist Standby?", "count": 3}])
        finally:
            for cid in ("test_2026-12-13_10-00", "test_2026-12-13_09-00", "test_2026-12-13_08-00"):
                try:
                    (L.CHAT_DIR / cid).joinpath("chat.json").unlink()
                    (L.CHAT_DIR / cid).rmdir()
                except OSError:
                    pass

    # ---- document extraction ----
    def test_doc_txt_md_fallbacks(self):
        t, err = L.chat_doc_extract("notiz.txt", base64.b64encode("Hallo\r\nWelt".encode()).decode())
        self.assertEqual((t, err), ("Hallo\nWelt", None))
        t, err = L.chat_doc_extract("dok.md", base64.b64encode("**Fett** und _kursiv_".encode()).decode())
        self.assertEqual((t, err), ("**Fett** und _kursiv_", None))
        t, err = L.chat_doc_extract("umlaut.txt", base64.b64encode("Grüße".encode("cp1252")).decode())
        self.assertEqual((t, err), ("Grüße", None))   # cp1252 fallback

    def test_doc_docx(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("word/document.xml",
                       '<?xml version="1.0"?><w:document><w:body>'
                       '<w:p><w:r><w:t>Erster Absatz</w:t></w:r></w:p>'
                       '<w:p><w:r><w:t>Zweiter &amp; Absatz</w:t><w:tab/><w:t>mit Tab</w:t></w:r></w:p>'
                       '</w:body></w:document>')
        t, err = L.chat_doc_extract("d.docx", base64.b64encode(buf.getvalue()).decode())
        self.assertIsNone(err)
        self.assertEqual(t, "Erster Absatz\nZweiter & Absatz\tmit Tab")

    def test_doc_errors(self):
        self.assertEqual(L.chat_doc_extract("x.doc", "aGk="), ("", "bad_ext"))
        self.assertEqual(L.chat_doc_extract("x.txt", "!!!keine base64!!!"), ("", "unreadable"))
        self.assertEqual(L.chat_doc_extract("x.txt", ""), ("", "unreadable"))          # empty
        self.assertEqual(L.chat_doc_extract("x.txt", base64.b64encode(b"   \r\n ").decode()),
                         ("", "unreadable"))                                           # blank text
        saved = L.CHAT_DOC_MAX_BYTES
        try:
            L.CHAT_DOC_MAX_BYTES = 10
            self.assertEqual(L.chat_doc_extract("x.txt", base64.b64encode(b"x" * 11).decode()),
                             ("", "too_large"))
            # encoded-length gate: rejected before the decode (review 13.12.)
            self.assertEqual(L.chat_doc_extract("x.txt", "A" * (4 * ((10 + 2) // 3) + 9)),
                             ("", "too_large"))
        finally:
            L.CHAT_DOC_MAX_BYTES = saved
        saved = L.CHAT_DOC_MAX
        try:
            L.CHAT_DOC_MAX = 5
            t, err = L.chat_doc_extract("x.txt", base64.b64encode("Hallo Welt".encode()).decode())
            self.assertEqual((t, err), ("Hallo", None))                                  # capped
        finally:
            L.CHAT_DOC_MAX = saved

    def test_doc_pdf(self):
        def pdf_bytes(content: bytes, compress: bool = True) -> bytes:
            """A minimal one-page PDF with the given content stream."""
            stream = zlib.compress(content) if compress else content
            objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
                    b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                    b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>",
                    b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"]
            out = bytearray(b"%PDF-1.4\n")
            for i, o in enumerate(objs, 1):
                out += str(i).encode() + b" 0 obj\n" + o + b"\nendobj\n"
            out += b"trailer\n<< /Size 5 /Root 1 0 R >>\n"
            return bytes(out)

        content = (b"BT /F1 12 Tf 72 720 Td (Hello PDF) Tj ET\n"
                   b"BT 72 700 Td (Zweite \\374 Zeile) Tj ET\n"
                   b"BT [(TJ-Test) -200 ( hier)] TJ ET")
        t, err = L.chat_doc_extract("d.pdf", base64.b64encode(pdf_bytes(content)).decode())
        self.assertIsNone(err)
        self.assertEqual(t, "Hello PDF\nZweite ü Zeile\nTJ-Test hier")
        # an uncompressed content stream is read as well
        t, err = L.chat_doc_extract("u.pdf", base64.b64encode(pdf_bytes(b"BT (Uncomp) Tj ET",
                                                                        compress=False)).decode())
        self.assertEqual((t, err), ("Uncomp", None))
        # a scan (image only, no text layer) gets the clear "no_text" error
        t, err = L.chat_doc_extract("s.pdf", base64.b64encode(pdf_bytes(b"q 100 0 0 100 cm /Im0 Do Q")).decode())
        self.assertEqual((t, err), ("", "no_text"))

    def test_doc_scan_ocr_fallback(self):
        # 18.12., Stufe 1: ist OCR bereit, faellt ein Scan-PDF auf den OCR-Helfer
        # zurueck; ist er es nicht (oder erkennt er nichts), bleibt die bekannte
        # no_text-Meldung. Seam: _chat_scan_ocr (wie whisper/rag gemockt).
        saved_pdf, saved_ocr = L._pdf_text, L._chat_scan_ocr
        try:
            L._pdf_text = lambda raw: ""               # Scan: kein Textlayer
            L._chat_scan_ocr = lambda raw: "Erkannter Scan-Text."
            t, err = L.chat_doc_extract("s.pdf", base64.b64encode(b"x").decode())
            self.assertEqual((t, err), ("Erkannter Scan-Text.", None))
            L._chat_scan_ocr = lambda raw: ""          # OCR aus oder leer
            self.assertEqual(L.chat_doc_extract("s.pdf", base64.b64encode(b"x").decode()),
                             ("", "no_text"))
        finally:
            L._pdf_text, L._chat_scan_ocr = saved_pdf, saved_ocr

    def test_whisper_ready_and_script(self):
        # default test config: voice input is off
        self.assertFalse(L.whisper_ready())
        # with a configured, existing venv python + script it is ready
        saved = (L.WHISPER_ON, L._WH, L.WHISPER_PY, L.WHISPER_SCRIPT)
        try:
            py = TMP / "fake-python.exe"
            py.write_bytes(b"")
            L.WHISPER_ON = True
            L._WH = {"python_exe": str(py)}
            L.WHISPER_PY = py
            L.WHISPER_SCRIPT = Path(__file__).resolve().parents[1] / "templates" / "whisper" / "transcribe.py"
            self.assertTrue(L.whisper_ready())
        finally:
            L.WHISPER_ON, L._WH, L.WHISPER_PY, L.WHISPER_SCRIPT = saved
        # the shipped transcription script is valid Python
        src = (Path(__file__).resolve().parents[1] / "templates" / "whisper" / "transcribe.py").read_text(encoding="utf-8")
        compile(src, "transcribe.py", "exec")

    def test_ocr_ready_and_script(self):
        # default test config: OCR is off (18.12., Stufe 1)
        self.assertFalse(L.ocr_ready())
        # with a configured, existing venv python + script it is ready
        saved = (L.OCR_ON, L._OCR, L.OCR_PY, L.OCR_SCRIPT)
        try:
            py = TMP / "fake-python-ocr.exe"
            py.write_bytes(b"")
            L.OCR_ON = True
            L._OCR = {"python_exe": str(py)}
            L.OCR_PY = py
            self.assertTrue(L.ocr_ready())
            # a misconfigured directory must not pass as "ready" (is_file, wie Whisper)
            L.OCR_PY = TMP
            self.assertFalse(L.ocr_ready())
        finally:
            L.OCR_ON, L._OCR, L.OCR_PY, L.OCR_SCRIPT = saved
        # the shipped OCR helper is valid Python
        src = (Path(__file__).resolve().parents[1] / "templates" / "ocr" / "ocr.py").read_text(encoding="utf-8")
        compile(src, "ocr.py", "exec")

    def test_whisper_script_fallback(self):
        # regression 16.12.: _x("") resolved to APP_DIR and was truthy, so the "or" fallback
        # was silently swallowed — a whisper config WITHOUT a "script" key made the server
        # hand the app folder itself to the venv python ("can't find '__main__' module").
        cfg = json.loads((TMP / "config.json").read_text(encoding="utf-8"))
        cfg["chat"] = {"whisper": {"enabled": True, "python_exe": str(TMP / "no-such-python.exe")}}
        (TMP / "config-whisper.json").write_text(json.dumps(cfg), encoding="utf-8")
        try:
            os.environ["LOCAIDASH_CONFIG"] = str(TMP / "config-whisper.json")
            importlib.reload(L)
            self.assertEqual(L.WHISPER_SCRIPT,
                             Path(__file__).resolve().parents[1] / "templates" / "whisper" / "transcribe.py")
            self.assertFalse(L.whisper_ready())   # missing python -> not ready, clear 503 instead
        finally:
            os.environ["LOCAIDASH_CONFIG"] = str(TMP / "config.json")
            importlib.reload(L)
            # re-apply the stubs from the top of the file (the reload replaced them)
            L.listeners = lambda: {}
            L.processes = lambda: []
            L.gpu_holders = lambda: {"strata_procs": [], "strata_serving": False,
                                     "strata_holds": True, "basalt_holds": False}
            L.metrics = lambda lang="de": {"gpu": {"ok": True, "temp_c": 55, "power_w": 120.5,
                                                   "util_pct": 40, "used_mib": 4000, "total_mib": 16303},
                                           "ram": {"pct": 33, "total_gib": 64}}

    # ---- web-search source post-filter ----
    def test_host_helpers(self):
        self.assertEqual(L._chat_url_host("https://WWW.Example.com/a?b=1"), "www.example.com")
        self.assertEqual(L._chat_url_host("nicht eine url"), "")
        self.assertTrue(L._chat_host_match("www.x.com", "x.com"))
        self.assertTrue(L._chat_host_match("x.com", "x.com"))
        self.assertFalse(L._chat_host_match("ax.com", "x.com"))
        self.assertFalse(L._chat_host_match("", "x.com"))

    def test_websearch_source_filter(self):
        saved = L._searxng_search
        try:
            hits0 = [{"url": "https://x.com/a", "title": "A"},
                     {"url": "https://y.com/b", "title": "B"},
                     {"url": "https://www.x.com/c", "title": "C"},
                     {"url": "https://z.org/d", "title": "D"}]
            L._searxng_search = lambda q, extra: (list(hits0), None)
            L.chat_settings_set({"web_preferred": ["x.com"], "web_excluded": ["y.com"]})
            hits, err = L.chat_websearch("frage")
            self.assertIsNone(err)
            self.assertEqual([h["url"] for h in hits],
                             ["https://x.com/a", "https://www.x.com/c", "https://z.org/d"])  # excl gone, pref first
            L.chat_settings_set({"web_preferred": [], "web_excluded": ["x.com", "y.com", "z.org", "www.x.com"]})
            hits, err = L.chat_websearch("frage")
            self.assertEqual((hits, err), ([], "all_excluded"))
        finally:
            L._searxng_search = saved

    # ---- date hints + freshness + rename (Topse live test 13.12.) ----
    def test_chat_norm_date(self):
        from datetime import datetime, timedelta
        today = datetime.now().date()
        tdy = today.strftime("%d.%m.%Y")
        self.assertEqual(L._chat_norm_date("13.12.2026"), "13.12.2026")     # idempotent
        self.assertEqual(L._chat_norm_date("2026-02-27 12:34:24"), "27.02.2026")
        self.assertEqual(L._chat_norm_date("2026-02-30"), "")               # invalid ISO day
        self.assertEqual(L._chat_norm_date("heute"), tdy)
        self.assertEqual(L._chat_norm_date("Today"), tdy)
        self.assertEqual(L._chat_norm_date("yesterday"), (today - timedelta(days=1)).strftime("%d.%m.%Y"))
        self.assertEqual(L._chat_norm_date("vor 4 Stunden"), tdy)           # sub-day -> today
        self.assertEqual(L._chat_norm_date("vor 4 Tagen"), (today - timedelta(days=4)).strftime("%d.%m.%Y"))
        self.assertEqual(L._chat_norm_date("3 days ago"), (today - timedelta(days=3)).strftime("%d.%m.%Y"))
        self.assertEqual(L._chat_norm_date("vor 2 Wochen"), (today - timedelta(days=14)).strftime("%d.%m.%Y"))
        self.assertEqual(L._chat_norm_date(""), "")
        self.assertEqual(L._chat_norm_date(None), "")
        self.assertEqual(L._chat_norm_date("irgendein Murks"), "")          # no known unit
        self.assertEqual(L._chat_norm_date("5 Jahre"), "")                  # number+unit, no relative marker

    def test_chat_clean_sources_norm_date(self):
        from datetime import datetime, timedelta
        out = L._chat_clean_sources([{"url": "https://x.com/a", "title": "A", "date": "vor 3 Tagen"},
                                     {"url": "not a url", "title": "B"}])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["date"],
                         (datetime.now().date() - timedelta(days=3)).strftime("%d.%m.%Y"))

    def test_chat_clean_messages_time(self):
        # Zeitstempel der Nachrichten (17.12.): das Feld "time" uebersteht die Bereinigung
        out = L._chat_clean_messages([{"role": "user", "content": "hi",
                                       "time": "17.12.2026 22:15:45"}])
        self.assertEqual(out[0]["time"], "17.12.2026 22:15:45")
        out = L._chat_clean_messages([{"role": "assistant", "content": "da",
                                       "time": "17.12.2026 22:16:02"}])
        self.assertEqual(out[0]["time"], "17.12.2026 22:16:02")
        # ohne Zeit bleibt das Feld weg; Unsinn (keine Zeichenkette) wird verworfen
        out = L._chat_clean_messages([{"role": "user", "content": "hi"},
                                      {"role": "user", "content": "ho", "time": 42}])
        self.assertNotIn("time", out[0])
        self.assertNotIn("time", out[1])

    def test_chat_regen_pair(self):
        # "Neu generieren" (17.12., Punkt 2): die Suche nach der letzten Antwort + Frage
        msgs = [{"role": "user", "content": "frage 1", "time": "17.12.2026 20:00:00"},
                {"role": "assistant", "content": "antwort 1", "time": "17.12.2026 20:00:05"},
                {"role": "user", "content": "frage 2", "time": "17.12.2026 20:01:00"},
                {"role": "assistant", "content": "antwort 2", "time": "17.12.2026 20:01:09"}]
        self.assertEqual(L._chat_regen_pair({"messages": msgs}), (3, 2))
        # die Handler-Schritte: Antwort raus, Frage bleibt (mit Zeitstempel), Kontext davor
        ml = list(msgs)
        aidx, qidx = L._chat_regen_pair({"messages": ml})
        del ml[aidx]
        self.assertEqual(ml[qidx]["content"], "frage 2")
        self.assertEqual(ml[qidx]["time"], "17.12.2026 20:01:00")
        self.assertEqual([m["content"] for m in ml[:qidx]], ["frage 1", "antwort 1"])
        # leere Antworten zaehlen nicht; Marker (Rolle system) werden uebersprungen
        self.assertEqual(L._chat_regen_pair({"messages": [
            {"role": "system", "marker": True, "summary": "alt"},
            {"role": "user", "content": "frage"},
            {"role": "assistant", "content": "antwort"},
            {"role": "assistant", "content": "   "}]}), (2, 1))
        # nichts Regenerierbares: keine Antwort, einsame Frage, leere Chats
        self.assertEqual(L._chat_regen_pair({"messages": [
            {"role": "user", "content": "frage"}]}), (None, None))
        self.assertEqual(L._chat_regen_pair({"messages": [
            {"role": "assistant", "content": " einsame Antwort"}]}), (0, None))
        self.assertEqual(L._chat_regen_pair({"messages": []}), (None, None))
        self.assertEqual(L._chat_regen_pair(None), (None, None))

    def test_chat_speed(self):
        # tok/s (17.12.): ganze Antwort (inkl. Denk-Tokens) durch das komplette
        # Erzeugungsfenster - Zähler und Nenner decken dieselben Tokens ab
        t0 = 1000.0
        self.assertEqual(L._chat_speed(44, t0, t0 + 0.18), round(43 / 0.18, 1))
        self.assertEqual(L._chat_speed(3260, t0, t0 + 9.0), round(3259 / 9.0, 1))
        # nichts Messbares -> None
        self.assertIsNone(L._chat_speed(None, t0, t0 + 1))
        self.assertIsNone(L._chat_speed(1, t0, t0 + 1))
        self.assertIsNone(L._chat_speed(44, None, None))
        self.assertIsNone(L._chat_speed(44, t0, None))
        # winziges Fenster bleibt endlich (Schutz vor Division durch Null)
        self.assertIsNotNone(L._chat_speed(44, t0, t0))

    def test_chat_websearch_freshness(self):
        saved = L._searxng_search
        seen = []
        try:
            def fake(q, extra):
                seen.append((q, dict(extra)))
                return ([{"url": "https://x.com/a", "title": "A"}], None)
            L._searxng_search = fake
            L.chat_settings_set({"web_preferred": [], "web_excluded": []})
            # "heute" ist Frische-Wort, keine News-Kategorie mehr (Sonde 13.12.: Event-Fragen
            # bekam nur 2 Junk-Treffer statt 20 Event-Seiten). Das Datum reist mit der Anfrage.
            L.chat_websearch("Was ist heute in Berlin los?")
            q, extra = seen[-1]
            self.assertEqual(extra, {"time_range": "day"})
            self.assertRegex(q, r"\d{2}\.\d{2}\.\d{4}$")
            L.chat_websearch("Wer gewinnt diese Woche?")
            self.assertEqual(seen[-1][1], {"time_range": "week"})
            L.chat_websearch("Was ist Python?")
            self.assertEqual(seen[-1], ("Was ist Python?", {}))
            # echte News-Woerter suchen weiterhin in der News-Kategorie
            L.chat_websearch("News heute")
            self.assertEqual(seen[-1][1], {"categories": "news", "time_range": "day"})
        finally:
            L._searxng_search = saved

    def test_chat_rename(self):
        cid = "test_rename_2026-12-13_09-00"
        try:
            self._mk_chat(cid, "13.12.2026 09:00:00", [{"role": "user", "content": "hallo"}])
            c = L.chat_rename(cid, "  Neuer Name  ")
            self.assertIsNotNone(c)
            self.assertEqual(c["title"], "Neuer Name")
            self.assertEqual(L.chat_load(cid)["title"], "Neuer Name")       # stored
            self.assertEqual(len(L.chat_rename(cid, "x" * 100)["title"]), 80)   # cap
            self.assertIsNone(L.chat_rename(cid, "   "))                    # empty: no change
            self.assertEqual(L.chat_load(cid)["title"], "x" * 80)
            self.assertIsNone(L.chat_rename("gibts_nicht_2026-12-13_09-00", "X"))
        finally:
            d = L.CHAT_DIR / cid
            for f in ("chat.json", "chat.txt"):
                try:
                    (d / f).unlink()
                except OSError:
                    pass
            try:
                d.rmdir()
            except OSError:
                pass

    # ---- web-search judge (13.12.): the model decides whether to search ----
    def test_chat_judge_parse(self):
        self.assertIs(L._chat_judge_parse("YES"), True)
        self.assertIs(L._chat_judge_parse("Ja, das ist aktuell."), True)
        self.assertIs(L._chat_judge_parse("NO"), False)
        self.assertIs(L._chat_judge_parse("Nein."), False)
        self.assertIsNone(L._chat_judge_parse(None))
        self.assertIsNone(L._chat_judge_parse(""))
        self.assertIsNone(L._chat_judge_parse("vielleicht"))

    def test_chat_search_judge(self):
        saved = L._chat_model_call
        try:
            L._chat_model_call = lambda *a, **k: "YES"
            self.assertTrue(L.chat_search_judge("frage", "b", "m", {}))
            L._chat_model_call = lambda *a, **k: "NEIN"
            self.assertFalse(L.chat_search_judge("hi wer bist du", "b", "m", {}))
            L._chat_model_call = lambda *a, **k: None      # unclear -> search anyway
            self.assertTrue(L.chat_search_judge("frage", "b", "m", {}))
            self.assertFalse(L.chat_search_judge("   ", "b", "m", {}))   # empty: no call, no search
        finally:
            L._chat_model_call = saved

    def test_chat_identity_line(self):
        line = L._chat_identity_line("Basalt", "Qwen4-35B-A3B")
        self.assertEqual(line["role"], "system")
        self.assertIn("Qwen4-35B-A3B", line["content"])
        self.assertIn("Basalt", line["content"])

    def test_chat_title_suggest(self):
        saved = L._chat_model_call
        try:
            L._chat_model_call = lambda *a, **k: "Wetter in Berlin"
            self.assertEqual(L.chat_title_suggest("Wie ist das Wetter?", "b", "m", {}), "Wetter in Berlin")
            L._chat_model_call = lambda *a, **k: '"Titel mit quotes"\nzweite Zeile'   # first line, no quotes
            self.assertEqual(L.chat_title_suggest("frage", "b", "m", {}), "Titel mit quotes")
            L._chat_model_call = lambda *a, **k: "  viel   Whitespace   "
            self.assertEqual(L.chat_title_suggest("frage", "b", "m", {}), "viel Whitespace")
            L._chat_model_call = lambda *a, **k: "x" * 200
            self.assertEqual(len(L.chat_title_suggest("frage", "b", "m", {})), 80)   # hard cap
            L._chat_model_call = lambda *a, **k: None
            self.assertIsNone(L.chat_title_suggest("frage", "b", "m", {}))
            self.assertIsNone(L.chat_title_suggest("   ", "b", "m", {}))             # empty: no call
        finally:
            L._chat_model_call = saved

    # ---- multi-round search + article reads (13.12., Ideen 1+4) ----
    def test_chat_html_text(self):
        html = ("<html><head><title>T</title><style>body{}</style></head>"
                "<body><script>var x=1;</script><h1>Ueberschrift</h1><p>Text <b>wichtig</b></p>"
                "<div><p>Absatz zwei</p></div></body></html>")
        t = L._chat_html_text(html)
        self.assertIn("Ueberschrift", t)
        self.assertIn("Text wichtig", t)
        self.assertIn("Absatz zwei", t)
        self.assertNotIn("var x", t)          # script skipped
        self.assertNotIn("body{}", t)         # style skipped
        self.assertNotIn("<h1>", t)           # no markup left
        self.assertEqual(L._chat_html_text(""), "")

    def test_chat_search_followup(self):
        saved = L._chat_model_call
        try:
            L._chat_model_call = lambda *a, **k: '{"weiter": true, "frage": "Berlin Wetter heute"}'
            self.assertEqual(L._chat_search_followup("frage", [], "b", "m", {}), "Berlin Wetter heute")
            L._chat_model_call = lambda *a, **k: '{"weiter": false}'
            self.assertIsNone(L._chat_search_followup("frage", [], "b", "m", {}))
            L._chat_model_call = lambda *a, **k: "ich denke, weiter suchen ist sinnvoll"   # no JSON -> None
            self.assertIsNone(L._chat_search_followup("frage", [], "b", "m", {}))
            L._chat_model_call = lambda *a, **k: '{"weiter": true, "frage": "Frage"}'      # same query -> None
            self.assertIsNone(L._chat_search_followup("frage", [], "b", "m", {}))
            L._chat_model_call = lambda *a, **k: None
            self.assertIsNone(L._chat_search_followup("frage", [], "b", "m", {}))
        finally:
            L._chat_model_call = saved

    def test_chat_search_rounds(self):
        saved_s, saved_m, saved_f = L._searxng_search, L._chat_model_call, L._chat_fetch_articles
        saved_r = L.CHAT_SEARCH_MAX_ROUNDS
        try:
            L.CHAT_SEARCH_MAX_ROUNDS = 3
            calls = []

            def fake_search(q, extra):
                calls.append(q)
                if q == "frage":
                    return ([{"url": "https://a.example/a", "title": "A", "snippet": "s"}], None)
                return ([{"url": "https://a.example/a", "title": "A", "snippet": "s"},   # duplicate URL
                         {"url": "https://b.example/b", "title": "B", "snippet": "s2"}], None)

            followups = iter(["zweitfrage", None])     # round 2 happens, then stop
            L._searxng_search = fake_search

            def fake_model(*a, **k):
                q = next(followups)
                return None if q is None else '{"weiter": true, "frage": "%s"}' % q

            L._chat_model_call = fake_model
            tops = []

            def fake_fetch(hits, top=None):
                tops.append(top)
                return "VOLLTEXT"

            L._chat_fetch_articles = fake_fetch
            frames = []
            hits, err, articles = L.chat_search_rounds("frage", "b", "m", {}, "de", frames.append)
            self.assertIsNone(err)
            self.assertEqual([h["url"] for h in hits], ["https://a.example/a", "https://b.example/b"])  # deduped
            self.assertEqual(articles, "VOLLTEXT")
            self.assertEqual(calls, ["frage", "zweitfrage"])
            self.assertEqual(tops, [L.CHAT_ARTICLE_TOP])       # not current: normal depth
            stages = [f["text"] for f in frames if f["type"] == "progress"]
            self.assertEqual(stages.count("Suche im Web"), 2)
            self.assertEqual(stages.count("Artikel lesen"), 1)
            # no engine: only one round, no follow-up call
            calls.clear()
            L._chat_model_call = lambda *a, **k: self.fail("no follow-up without engine")
            hits, err, articles = L.chat_search_rounds("frage", "", "", {}, "de")
            self.assertEqual(calls, ["frage"])
            # current question: more full texts are read (Topse 13.12.: quality over speed)
            tops.clear()
            L._chat_model_call = lambda *a, **k: None      # iterator is spent; no follow-up round
            hits, err, articles = L.chat_search_rounds("Was ist heute in Berlin los?", "b", "m", {}, "de")
            self.assertEqual(tops, [L.CHAT_ARTICLE_TOP_FRESH])
        finally:
            L._searxng_search, L._chat_model_call, L._chat_fetch_articles = saved_s, saved_m, saved_f
            L.CHAT_SEARCH_MAX_ROUNDS = saved_r

    def test_chat_search_rounds_stops_between_article_pages(self):
        saved_s = L._searxng_search
        saved_p = L._chat_fetch_page_text
        stopped = threading.Event()
        calls = []
        hits = [
            {"url": "https://a.example/a", "title": "A", "snippet": "s"},
            {"url": "https://b.example/b", "title": "B", "snippet": "s"},
        ]

        def fake_search(q, extra):
            return hits, None

        def fake_page(url):
            calls.append(url)
            stopped.set()
            return "VOLLTEXT"

        L._searxng_search = fake_search
        L._chat_fetch_page_text = fake_page
        try:
            got_hits, err, articles = L.chat_search_rounds(
                "frage", "", "", {}, "de", stop_check=stopped.is_set)
            self.assertIsNone(err)
            self.assertEqual(calls, ["https://a.example/a"])
            self.assertEqual(articles, "")
            self.assertEqual([h["url"] for h in got_hits],
                             ["https://a.example/a", "https://b.example/b"])

            # Ein bereits gestoppter Lauf startet keinen Seitenabruf.
            calls.clear()
            self.assertEqual(L._chat_fetch_articles(hits, stop_check=stopped.is_set), "")
            self.assertEqual(calls, [])
        finally:
            L._searxng_search, L._chat_fetch_page_text = saved_s, saved_p

    def test_chat_search_junk_filter_and_social_sort(self):
        # 13.12.: hits without a title never reach the model; social networks sort
        # behind real pages (stable), so event pages stay in front
        saved_s, saved_f = L._searxng_search, L._chat_fetch_articles
        try:
            L._searxng_search = lambda q, extra: ([
                {"url": "https://instagram.com/p/1", "title": "Insta Post", "snippet": "s"},
                {"url": "https://x.com/a", "title": "   ", "snippet": "s"},      # title-less: junk
                {"url": "https://berlin.de/e", "title": "Events", "snippet": "s"},
            ], None)
            L._chat_fetch_articles = lambda hits, top=None: ""
            hits, err, articles = L.chat_search_rounds("frage", "", "", {}, "de")   # no engine: 1 round
            self.assertEqual([h["url"] for h in hits],
                             ["https://berlin.de/e", "https://instagram.com/p/1"])
            # deutsche Frage: Titel fast ohne lateinische Buchstaben sortieren hinten raus
            L._searxng_search = lambda q, extra: ([
                {"url": "https://ru.example/g", "title": "Русская грамматика", "snippet": "s"},
                {"url": "https://de.example/e", "title": "Events heute", "snippet": "s"},
            ], None)
            hits, err, articles = L.chat_search_rounds("Was ist heute los?", "", "", {}, "de")
            self.assertEqual([h["url"] for h in hits],
                             ["https://de.example/e", "https://ru.example/g"])
        finally:
            L._searxng_search, L._chat_fetch_articles = saved_s, saved_f

    def test_chat_search_rounds_deep(self):
        # "Recherche"-Schalter (13.12., Topse): tiefere Runden, Teilfragen-Prompt,
        # mehr Volltexte mit groesserem Zeichen-Budget
        saved_s, saved_m, saved_f = L._searxng_search, L._chat_model_call, L._chat_fetch_articles
        saved_r = L.CHAT_SEARCH_MAX_ROUNDS_DEEP
        try:
            L.CHAT_SEARCH_MAX_ROUNDS_DEEP = 2
            calls = []

            def fake_search(q, extra):
                calls.append(q)
                return ([{"url": f"https://d.example/{len(calls)}", "title": f"T{len(calls)}", "snippet": "s"}], None)

            prompts = []

            def fake_model(base, model, headers, messages, max_tokens, timeout=None):
                prompts.append(messages[0]["content"])
                return '{"weiter": true, "frage": "zweitfrage"}'

            tops, budgets = [], []

            def fake_fetch(hits, top=None, budget=None):
                tops.append(top); budgets.append(budget)
                return "VOLLTEXT"

            L._searxng_search = fake_search
            L._chat_model_call = fake_model
            L._chat_fetch_articles = fake_fetch
            hits, err, articles = L.chat_search_rounds("frage", "b", "m", {}, "de", deep=True)
            self.assertIsNone(err)
            self.assertEqual(calls, ["frage", "zweitfrage"])           # deep cap for the test
            self.assertIn("RECHERCHE-MODUS", prompts[0])               # deep follow-up prompt
            self.assertEqual(tops, [L.CHAT_ARTICLE_TOP_DEEP])
            self.assertEqual(budgets, [L.CHAT_ARTICLE_TOTAL_DEEP])
            self.assertEqual(articles, "VOLLTEXT")
            self.assertEqual(len(hits), 2)
        finally:
            L._searxng_search, L._chat_model_call, L._chat_fetch_articles = saved_s, saved_m, saved_f
            L.CHAT_SEARCH_MAX_ROUNDS_DEEP = saved_r

    def test_chat_verbose_toggle_constants(self):
        # "Ausfuehrlich" (13.12.): die Detail-Zeile hebt die Kurz-Regel auf;
        # das Familien-Limit waechst waehrend des Schalters
        self.assertIn("overrides", L.CHAT_VERBOSE_PROMPT)
        self.assertGreater(L.CHAT_FAMILY_VERBOSE_TOKENS, L.CHAT_FAMILY["max_answer_tokens"])

    def test_chat_german_like(self):
        self.assertTrue(L._chat_german_like("Was ist heute in Berlin los?"))
        self.assertTrue(L._chat_german_like("Zähl bis fünf"))       # umlauts settle it
        self.assertTrue(L._chat_german_like("kannst du mir bitte helfen"))
        self.assertFalse(L._chat_german_like("What is the weather in Berlin?"))
        self.assertFalse(L._chat_german_like("Hello"))
        self.assertFalse(L._chat_german_like(""))
        self.assertFalse(L._chat_german_like(None))

    def test_chat_cjk_on(self):
        # "CJK-Filter" (13.12.): rides along only for German-like questions; the last
        # user message decides, so "Weiter" continuations are covered as well.
        self.assertTrue(L._chat_cjk_on([{"role": "user", "content": "Was ist heute in Berlin los?"}]))
        self.assertTrue(L._chat_cjk_on([{"role": "system", "content": "x"},
                                        {"role": "user", "content": "Zähl bis fünf"},
                                        {"role": "assistant", "content": "Eins bis fuenf."}]))
        self.assertFalse(L._chat_cjk_on([{"role": "user", "content": "What is the weather in Berlin?"}]))
        self.assertFalse(L._chat_cjk_on([{"role": "user",
                                          "content": [{"type": "image_url", "image_url": {"url": "x"}}]}]))
        self.assertFalse(L._chat_cjk_on([]))
        self.assertFalse(L._chat_cjk_on(None))

    def test_chat_date_line(self):
        line = L._chat_date_line()
        self.assertEqual(line["role"], "system")
        self.assertIn(time.strftime("%d.%m.%Y"), line["content"])

    def test_chat_judge_context(self):
        # follow-ups inherit the parent question: the judge sees the last messages
        saved = L._chat_model_call
        seen = []
        try:
            def fake(base, model, headers, messages, max_tokens, timeout=None):
                seen.append(messages)
                return "YES"
            L._chat_model_call = fake
            self.assertTrue(L.chat_search_judge("und in Muenchen?", "b", "m", {},
                                                context="Du: Was ist heute in Berlin los?"))
            user = seen[-1][1]["content"]
            self.assertIn("Letzte Nachrichten:", user)
            self.assertIn("Berlin", user)
            self.assertTrue(L.chat_search_judge("hallo", "b", "m", {}))
            self.assertNotIn("Letzte Nachrichten:", seen[-1][1]["content"])
        finally:
            L._chat_model_call = saved

    # ---- review fixes 13.12. ----
    def test_settings_domain_normalisation(self):
        r = L.chat_settings_set({"web_preferred": ["https://X.com/pfad", ".y.com", " z.org:8080 ", "localhost", " hat leer "],
                                 "web_excluded": ["Http://A.B/c#anch"]})
        self.assertEqual(r["web_preferred"], ["x.com", "y.com", "z.org", "localhost"])
        self.assertEqual(r["web_excluded"], ["a.b"])
        L.CHAT_SETTINGS_FILE.write_text(json.dumps({"web_preferred": ["https://Q.DE/x"]}), encoding="utf-8")
        self.assertEqual(L.chat_settings_get()["web_preferred"], ["q.de"])   # get normalises hand-edited files too

    def test_chats_search_total_cap(self):
        ids = ["test_2026-12-13_07-%02d" % i for i in range(15)]
        try:
            for i, cid in enumerate(ids):
                self._mk_chat(cid, "13.12.2026 07:%02d:00" % i,
                              [{"role": "user", "content": "wetterfrage %d a" % j} for j in range(3)])
            self.assertEqual(len(L.chats_search("wetterfrage")), L.CHAT_SEARCH_MAX)   # 45 hits -> cap 40
        finally:
            for cid in ids:
                try:
                    (L.CHAT_DIR / cid / "chat.json").unlink()
                    (L.CHAT_DIR / cid).rmdir()
                except OSError:
                    pass

    def test_pick_prompt_priority(self):
        L.chat_settings_set({"default_prompt": ""})
        self.assertEqual(L._chat_pick_prompt(None), L.CHAT_DEFAULT_PROMPT)
        self.assertEqual(L._chat_pick_prompt({"system_prompt": "   "}), L.CHAT_DEFAULT_PROMPT)
        L.chat_settings_set({"default_prompt": "Persoell"})
        self.assertEqual(L._chat_pick_prompt(None), "Persoell")
        self.assertEqual(L._chat_pick_prompt({"system_prompt": " Chat  "}), "Chat")

    def test_doc_context_family_cap(self):
        data = base64.b64encode(("Wort " * 5000).encode()).decode()   # 25000 chars > CHAT_DOC_MAX
        pre = "Dokument-Anhang: d.txt\n"
        txt, err = L._chat_doc_context("d.txt", data, False)
        self.assertIsNone(err)
        self.assertTrue(txt.startswith(pre))
        self.assertEqual(len(txt), len(pre) + L.CHAT_DOC_MAX)
        saved = L.CHAT_FAMILY["doc_max_chars"]
        try:
            L.CHAT_FAMILY["doc_max_chars"] = 100
            txt, err = L._chat_doc_context("d.txt", data, True)
            self.assertIsNone(err)
            self.assertEqual(len(txt), len(pre) + 100)
            txt, err = L._chat_doc_context("d.txt", "", True)
            self.assertEqual((txt, err), ("", "unreadable"))
        finally:
            L.CHAT_FAMILY["doc_max_chars"] = saved

    def test_docx_broken_zip(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("sonstwas.txt", "kein Dokument-XML")
        t, err = L.chat_doc_extract("kaputt.docx", base64.b64encode(buf.getvalue()).decode())
        self.assertEqual((t, err), ("", "unreadable"))

    # ---- large documents: full-text cap, search, overview, chunk summary (13.12.) ----
    def test_doc_extract_full_cap(self):
        long = base64.b64encode(("x" * (L.CHAT_DOC_MAX + 500)).encode()).decode()
        t, err = L.chat_doc_extract("g.txt", long, cap=L._CHAT_DOC_FULL)
        self.assertIsNone(err)
        self.assertEqual(len(t), L.CHAT_DOC_MAX + 500)     # whole text, not the head cut

    def test_doc_flat_and_keywords(self):
        self.assertEqual(L._chat_doc_flat("Merksätze über Straße"), "merksatze uber strasse")
        kws = L._chat_doc_keywords("Was ist Merksatz C im Dokument?")
        self.assertIn("merksatz", kws)
        self.assertIn("merksa", kws)          # long words also searched by 6-char prefix
        self.assertIn("dokument", kws)
        self.assertNotIn("ist", kws)           # stopword stays out

    def test_doc_search_finds_needle_beyond_head(self):
        head_lines = ["Kopfzeile %d" % i for i in range(5)]
        lines = head_lines + ["", "Merksatz C: Der Daenser schlaeft nachts im Drybox.",
                              "Merksatz D: Ein Weiteres."]
        text = "\n".join(lines)
        head_len = len("\n".join(head_lines))
        block, hit = L._chat_doc_search("Was ist Merksatz C?", text, head_len)
        self.assertTrue(hit)
        self.assertIn("Der Daenser", block)
        self.assertIn("[Zeile 7]", block)       # original line number of the hit
        block, hit = L._chat_doc_search("Was ist Kopfzeile?", text, head_len)
        self.assertFalse(hit)                   # head region is not searched again

    def test_doc_search_no_keywords(self):
        block, hit = L._chat_doc_search("und der?", "irgendwo Merksatz C", 0)
        self.assertEqual((block, hit), ("", False))

    def test_doc_wants_overview(self):
        self.assertTrue(L._chat_doc_wants_overview("Fasse das Dokument zusammen"))
        self.assertTrue(L._chat_doc_wants_overview("Summarize the document"))
        self.assertFalse(L._chat_doc_wants_overview("Was ist Merksatz C?"))

    def test_doc_summarize_rest_chunks(self):
        saved_call, saved_chunks = L._chat_model_call, L.CHAT_DOC_SUMMARY_CHUNKS
        calls = []

        def fake_call(base, model, headers, messages, max_tokens, timeout=120):
            calls.append(messages[-1]["content"])
            return "Kurzfassung %d" % len(calls)

        rest = "\n".join("Zeile mit etwas Text %04d" % i for i in range(2000))   # ~52k chars
        try:
            L._chat_model_call = fake_call
            L.CHAT_DOC_SUMMARY_CHUNKS = 2
            sumtxt, covered = L._chat_doc_summarize_rest(rest, "http://x", "m", {})
            self.assertIsNotNone(sumtxt)
            self.assertEqual(len(calls), 2)         # chunk cap honoured, no merge call needed
            self.assertTrue(all(len(c) <= L.CHAT_SUMMARY_MAX_IN for c in calls))
            self.assertLessEqual(covered, len(rest))
            self.assertIn("Kurzfassung", sumtxt)
            calls.clear()
            L._chat_model_call = lambda *a, **kw: None     # everything fails -> None
            sumtxt, covered = L._chat_doc_summarize_rest(rest, "http://x", "m", {})
            self.assertIsNone(sumtxt)
            self.assertLessEqual(covered, len(rest))
        finally:
            L._chat_model_call = saved_call
            L.CHAT_DOC_SUMMARY_CHUNKS = saved_chunks


class ChatAttachments(unittest.TestCase):
    """Attachment archive (13.12., Topse): a chat's attachments stay in the chat folder
    (data/chats/<id>/attachments/) and later questions in the same chat find them again.
    Offline, with temp chat folders."""

    CID = "test_ablage_2026-12-13_10-00"

    def setUp(self):
        self.d = L.CHAT_DIR / self.CID
        self.d.mkdir(parents=True, exist_ok=True)
        (self.d / "chat.json").write_text(
            json.dumps({"id": self.CID, "title": "Ablage",
                        "updated": "13.12.2026 10:00:00", "messages": []}),
            encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_store_doc_and_image(self):
        doc = {"name": "notiz.txt",
               "data": base64.b64encode("Merksatz X: Die Eule fliegt nachts.".encode()).decode()}
        img = "data:image/png;base64," + base64.b64encode(b"png-bytes").decode()
        u0 = {"role": "user", "content": [
            {"type": "text", "text": "Was ist das?"},
            {"type": "image_url", "image_url": {"url": img}}]}
        stored = L.chat_store_attachments(self.CID, doc, u0)
        ad = self.d / "attachments"
        self.assertEqual(stored, ["01_notiz.txt", "02_bild.png"])
        self.assertEqual((ad / "01_notiz.txt").read_text(encoding="utf-8"),
                         "Merksatz X: Die Eule fliegt nachts.")
        # the search sidecar carries the extracted text next to the original
        self.assertEqual((ad / "text" / "01_notiz.txt").read_text(encoding="utf-8"),
                         "Merksatz X: Die Eule fliegt nachts.")
        self.assertEqual((ad / "02_bild.png").read_bytes(), b"png-bytes")
        # the next round continues the numbering
        stored2 = L.chat_store_attachments(
            self.CID, {"name": "zwei.md", "data": base64.b64encode("Zwei".encode()).decode()},
            None)
        self.assertEqual(stored2, ["03_zwei.md"])

    def test_store_unsafe_name(self):
        doc = {"name": "../../evil.txt",
               "data": base64.b64encode("boes".encode()).decode()}
        stored = L.chat_store_attachments(self.CID, doc, None)
        self.assertEqual(stored, ["01_evil.txt"])     # the slug stays inside the folder
        self.assertTrue((self.d / "attachments" / "01_evil.txt").exists())
        self.assertFalse((L.CHAT_DIR / "evil.txt").exists())

    def test_store_needs_chat_folder(self):
        self.assertEqual(
            L.chat_store_attachments("gibt_es_nicht_2026-12-13_10-00", None, None), [])
        self.assertEqual(L.chat_store_attachments("ungueltig!!", None, None), [])

    def test_blocks_small_doc_full(self):
        doc = {"name": "kurz.txt",
               "data": base64.b64encode("Kurz und nuetlich.".encode()).decode()}
        L.chat_store_attachments(self.CID, doc, None)
        blocks = L.chat_attach_blocks(self.CID, "Was steht da?")
        self.assertEqual(len(blocks), 2)               # content + honest marker
        self.assertIn("Chat-Anhang aus der Ablage: 01_kurz.txt", blocks[0]["content"])
        self.assertIn("Kurz und nuetlich.", blocks[0]["content"])
        self.assertIn("01_kurz.txt (vollstaendig im Kontext)", blocks[1]["content"])

    def test_blocks_big_doc_search(self):
        head_lines = ["Kopfzeile %04d" % i for i in range(10)]        # lines 1-10
        text = "\n".join(head_lines + ["", "Merksatz Z: Die Eule fliegt nachts."])
        saved = L.CHAT_DOC_MAX
        try:
            L.CHAT_DOC_MAX = 100                                       # force the search path
            doc = {"name": "gross.txt",
                   "data": base64.b64encode(text.encode()).decode()}
            L.chat_store_attachments(self.CID, doc, None)
            blocks = L.chat_attach_blocks(self.CID, "Was ist Merksatz Z?")
            self.assertEqual(len(blocks), 2)
            self.assertIn("Die Eule fliegt", blocks[0]["content"])
            self.assertIn("[Zeile 12]", blocks[0]["content"])          # original line number
            self.assertIn("Kopf + Suchtreffer im Kontext", blocks[1]["content"])
            # a question without a hit: the document is only named, never invented
            blocks = L.chat_attach_blocks(self.CID, "Und der Wetterbericht?")
            self.assertEqual(len(blocks), 1)                           # marker only
            self.assertIn("nur genannt, kein Suchtreffer", blocks[0]["content"])
        finally:
            L.CHAT_DOC_MAX = saved

    def test_blocks_multi_ask_first(self):
        # several documents stored and the question names none: ask first, search nothing
        L.chat_store_attachments(self.CID, {"name": "eins.txt",
                                            "data": base64.b64encode("Merksatz E.".encode()).decode()}, None)
        L.chat_store_attachments(self.CID, {"name": "zwei.txt",
                                            "data": base64.b64encode("Merksatz Z.".encode()).decode()}, None)
        blocks = L.chat_attach_blocks(self.CID, "Was steht im Text?")
        self.assertEqual(len(blocks), 1)                 # the ask marker only, no content
        self.assertIn("01_eins.txt", blocks[0]["content"])
        self.assertIn("02_zwei.txt", blocks[0]["content"])
        self.assertIn("frage den Nutzer", blocks[0]["content"])
        self.assertNotIn("Merksatz E.", blocks[0]["content"])

    def test_blocks_named_picks(self):
        # the question names one stored file: only that one goes into the context
        L.chat_store_attachments(self.CID, {"name": "eins.txt",
                                            "data": base64.b64encode("Merksatz E.".encode()).decode()}, None)
        L.chat_store_attachments(self.CID, {"name": "zwei.txt",
                                            "data": base64.b64encode("Merksatz Z.".encode()).decode()}, None)
        blocks = L.chat_attach_blocks(self.CID, "Was steht in zwei.txt?")
        self.assertEqual(len(blocks), 2)                 # content + marker
        self.assertIn("02_zwei.txt", blocks[0]["content"])
        self.assertIn("Merksatz Z.", blocks[0]["content"])
        self.assertNotIn("Merksatz E.", blocks[0]["content"])

    def test_blocks_ordinal_picks(self):
        # "die zweite" as the answer to the ask-first question picks the second file
        L.chat_store_attachments(self.CID, {"name": "alpha.txt",
                                            "data": base64.b64encode("Merksatz E.".encode()).decode()}, None)
        L.chat_store_attachments(self.CID, {"name": "beta.txt",
                                            "data": base64.b64encode("Merksatz Z.".encode()).decode()}, None)
        blocks = L.chat_attach_blocks(self.CID, "Und die zweite?")
        self.assertEqual(len(blocks), 2)                 # content + marker
        self.assertIn("02_beta.txt", blocks[0]["content"])
        self.assertIn("Merksatz Z.", blocks[0]["content"])

    def test_blocks_pick_uses_prior_question(self):
        # a bare pick ("im zweiten Text") carries no search intent: the previous
        # question drives the keyword search, so the topic asked for first still
        # finds its line - inflected ordinals count as picks too
        head_lines = ["Kopfzeile %04d" % i for i in range(10)]
        saved = L.CHAT_DOC_MAX
        try:
            L.CHAT_DOC_MAX = 100                               # force the search path
            for n, t in (("alpha.txt", "\n".join(head_lines + ["", "Merksatz A: Der Fuchs lauert."])),
                         ("beta.txt", "\n".join(head_lines + ["", "Merksatz Z: Die Eule fliegt nachts."]))):
                L.chat_store_attachments(self.CID, {"name": n,
                                                    "data": base64.b64encode(t.encode()).decode()}, None)
            blocks = L.chat_attach_blocks(self.CID, "Und im zweiten Text?",
                                          prior_question="Was ist Merksatz Z?")
            self.assertEqual(len(blocks), 2)
            self.assertIn("Die Eule fliegt", blocks[0]["content"])
            self.assertIn("[Zeile 12]", blocks[0]["content"])          # original line number
            self.assertIn("Kopf + Suchtreffer im Kontext", blocks[1]["content"])
        finally:
            L.CHAT_DOC_MAX = saved

    def test_blocks_pick_with_topic_uses_it(self):
        # a pick that also names the topic searches with that topic, not with the prior one
        head_lines = ["Kopfzeile %04d" % i for i in range(10)]
        saved = L.CHAT_DOC_MAX
        try:
            L.CHAT_DOC_MAX = 100
            for n, t in (("alpha.txt", "\n".join(head_lines + ["", "Merksatz A: Der Fuchs lauert."])),
                         ("beta.txt", "\n".join(head_lines + ["", "Merksatz Z: Die Eule fliegt nachts."]))):
                L.chat_store_attachments(self.CID, {"name": n,
                                                    "data": base64.b64encode(t.encode()).decode()}, None)
            blocks = L.chat_attach_blocks(self.CID, "Und die zweite mit dem Fuchs?",
                                          prior_question="Was ist Merksatz Z?")
            self.assertEqual(len(blocks), 2)
            self.assertNotIn("Die Eule", blocks[0]["content"])        # prior was NOT used
            self.assertIn("Kopf im Kontext, kein Suchtreffer", blocks[1]["content"])
        finally:
            L.CHAT_DOC_MAX = saved

    def test_attach_list(self):
        # the file picker lists what the folder holds: sorted names, images included
        L.chat_store_attachments(self.CID, {"name": "zwei.txt",
                                            "data": base64.b64encode("Zwei".encode()).decode()}, None)
        img = "data:image/png;base64," + base64.b64encode(b"png-bytes").decode()
        L.chat_store_attachments(self.CID, {"name": "eine.txt",
                                            "data": base64.b64encode("Eine".encode()).decode()},
                                 {"role": "user", "content": [
                                     {"type": "text", "text": "Was ist das?"},
                                     {"type": "image_url", "image_url": {"url": img}}]})
        self.assertEqual(L.chat_attach_list(self.CID),
                         ["01_zwei.txt", "02_eine.txt", "03_bild.png"])
        self.assertEqual(L.chat_attach_list("ungueltig!!"), [])

    def test_blocks_pick_wins(self):
        # the UI picker's pick (attach_pick) selects the document directly - no ask-first,
        # and a bare question searches with the previous question
        head_lines = ["Kopfzeile %04d" % i for i in range(10)]
        saved = L.CHAT_DOC_MAX
        try:
            L.CHAT_DOC_MAX = 100
            for n, t in (("alpha.txt", "\n".join(head_lines + ["", "Merksatz A: Der Fuchs lauert."])),
                         ("beta.txt", "\n".join(head_lines + ["", "Merksatz Z: Die Eule fliegt nachts."]))):
                L.chat_store_attachments(self.CID, {"name": n,
                                                    "data": base64.b64encode(t.encode()).decode()}, None)
            blocks = L.chat_attach_blocks(self.CID, "Und?", pick="01_alpha.txt",
                                          prior_question="Was steht ueber den Fuchs?")
            self.assertEqual(len(blocks), 2)
            self.assertIn("Der Fuchs lauert", blocks[0]["content"])
            self.assertIn("[Zeile 12]", blocks[0]["content"])
            self.assertIn("Kopf + Suchtreffer im Kontext", blocks[1]["content"])
            # an unknown pick changes nothing: the normal ask-first rule holds
            blocks = L.chat_attach_blocks(self.CID, "Und?", pick="gibt_nicht.txt")
            self.assertEqual(len(blocks), 1)
            self.assertIn("frage den Nutzer", blocks[0]["content"])
        finally:
            L.CHAT_DOC_MAX = saved

    def test_blocks_image_listed(self):
        img = "data:image/png;base64," + base64.b64encode(b"x").decode()
        u0 = {"role": "user",
              "content": [{"type": "image_url", "image_url": {"url": img}}]}
        L.chat_store_attachments(self.CID, None, u0)
        blocks = L.chat_attach_blocks(self.CID, "Was siehst du?")
        self.assertEqual(len(blocks), 1)               # marker only, bytes never re-sent
        self.assertIn("01_bild.png (Bild, nicht im Kontext)", blocks[0]["content"])

    def test_blocks_empty(self):
        self.assertEqual(L.chat_attach_blocks(self.CID, "frage"), [])
        self.assertEqual(L.chat_attach_blocks("ungueltig!!", "frage"), [])
        self.assertEqual(L.chat_attach_blocks(self.CID, "frage", stop_check=lambda: True), [])

    def test_blocks_stop_during_read(self):
        doc = {"name": "notiz.txt",
               "data": base64.b64encode(b"Merksatz X: Die Eule fliegt nachts.").decode()}
        L.chat_store_attachments(self.CID, doc, None)
        sidecar = self.d / "attachments" / "text" / "01_notiz.txt"
        stopped = threading.Event()
        original_read_text = Path.read_text
        self.addCleanup(setattr, Path, "read_text", original_read_text)

        def read_text(path, *args, **kwargs):
            text = original_read_text(path, *args, **kwargs)
            if path == sidecar:
                stopped.set()
            return text

        Path.read_text = read_text
        self.assertEqual(
            L.chat_attach_blocks(self.CID, "Was steht da?", stop_check=stopped.is_set), [])

    def test_blocks_stop_during_search(self):
        saved_max = L.CHAT_DOC_MAX
        self.addCleanup(setattr, L, "CHAT_DOC_MAX", saved_max)
        L.CHAT_DOC_MAX = 100
        text = "\n".join(["Kopfzeile %04d" % i for i in range(10)] +
                         ["", "Merksatz Z: Die Eule fliegt nachts."])
        doc = {"name": "gross.txt", "data": base64.b64encode(text.encode()).decode()}
        L.chat_store_attachments(self.CID, doc, None)
        stopped = threading.Event()
        calls = []
        original_search = L._chat_doc_search
        self.addCleanup(setattr, L, "_chat_doc_search", original_search)

        def search(question, text, head_len):
            calls.append(question)
            stopped.set()
            return original_search(question, text, head_len)

        L._chat_doc_search = search
        self.assertEqual(
            L.chat_attach_blocks(self.CID, "Was ist Merksatz Z?", stop_check=stopped.is_set), [])
        self.assertEqual(len(calls), 1)


class Rag(unittest.TestCase):
    """RAG foundation (plan slice T1, 16.12.): config defaults, the large-file limit and
    the shared sqlite database. Offline, standard library only, temp database file."""

    def test_rag_config_defaults_off(self):
        # the test config has no chat.rag: RAG is off by default, limit = contract 500 MB
        self.assertFalse(L.RAG_ON)
        self.assertEqual(L.RAG_MAX_UPLOAD_MB, 500)
        self.assertEqual(L.RAG_TIMEOUT, 1800)
        self.assertEqual(str(L.RAG_SCRIPT), str(L.APP_DIR / "templates" / "rag" / "rag.py"))

    def test_rag_max_upload_mb_clamp(self):
        # contract (Topse 16.12., raised to 500 on 19.12.): default 500, clamped to 1..500
        self.assertEqual(L._rag_max_upload_mb(500), 500)
        self.assertEqual(L._rag_max_upload_mb(100), 100)
        self.assertEqual(L._rag_max_upload_mb(0), 1)
        self.assertEqual(L._rag_max_upload_mb(-5), 1)
        self.assertEqual(L._rag_max_upload_mb(900), 500)
        self.assertEqual(L._rag_max_upload_mb("250"), 250)
        self.assertEqual(L._rag_max_upload_mb(None), 500)
        self.assertEqual(L._rag_max_upload_mb("kaputt"), 500)

    def test_rag_db_is_system_file_outside_rag_folder(self):
        # the database lives in data/ (a system file, rebuildable), never inside data/rag/
        self.assertEqual(L.RAG_DB, L.DATA_DIR / "rag.sqlite3")
        self.assertEqual(L.RAG_DIR, L.DATA_DIR / "rag")
        self.assertFalse(L.RAG_DB.is_relative_to(L.RAG_DIR))

    def test_rag_db_init_schema_cascade_and_idempotent(self):
        tmpdir = tempfile.mkdtemp(prefix="locaidash-rag-", dir=str(TMP))
        saved_db, saved_dir = L.RAG_DB, L.RAG_DIR
        L.RAG_DB = Path(tmpdir) / "rag.sqlite3"
        L.RAG_DIR = Path(tmpdir) / "rag"
        try:
            L.rag_db_init()
            self.assertTrue(L.RAG_DB.is_file())
            conn = L.rag_db_conn()
            try:
                tables = {r["name"] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")}
                self.assertTrue({"collections", "documents", "chunks"} <= tables)
                dcols = {r["name"] for r in conn.execute("PRAGMA table_info(documents)")}
                self.assertTrue({"status", "shared", "owner_chat", "collection_id", "error"} <= dcols)
                ccols = {r["name"] for r in conn.execute("PRAGMA table_info(chunks)")}
                self.assertTrue({"page", "ordinal", "text", "vec"} <= ccols)
                # chunks follow their document (ON DELETE CASCADE)
                conn.execute("INSERT INTO documents (name, path, kind, owner_chat)"
                             " VALUES ('d.pdf', 'p', 'chat', 'chat_eins')")
                did = conn.execute("SELECT id FROM documents WHERE name='d.pdf'").fetchone()["id"]
                conn.execute("INSERT INTO chunks (doc_id, page, ordinal, text, vec)"
                             " VALUES (?, 3, 0, 'x', x'00000000')", (did,))
                conn.commit()
                conn.execute("DELETE FROM documents WHERE id=?", (did,))
                conn.commit()
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0], 0)
                # a collection keeps its documents when it is deleted (SET NULL)
                conn.execute("INSERT INTO collections (name) VALUES ('Test')")
                cid = conn.execute("SELECT id FROM collections WHERE name='Test'").fetchone()["id"]
                conn.execute("INSERT INTO documents (name, path, kind, collection_id)"
                             " VALUES ('s.pdf', 'p2', 'collection', ?)", (cid,))
                sid = conn.execute("SELECT id FROM documents WHERE name='s.pdf'").fetchone()["id"]
                conn.execute("DELETE FROM collections WHERE id=?", (cid,))
                conn.commit()
                row = conn.execute("SELECT collection_id FROM documents WHERE id=?", (sid,)).fetchone()
                self.assertIsNone(row["collection_id"])
            finally:
                conn.close()
            # init is idempotent: the schema only uses IF NOT EXISTS
            L.rag_db_init()
        finally:
            L.RAG_DB, L.RAG_DIR = saved_db, saved_dir
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_rag_doc_safe_name(self):
        # upload names: path parts are stripped, trimmed, capped at 120 chars
        self.assertEqual(L.rag_doc_safe_name("../../gefaehrlich.pdf"), "gefaehrlich.pdf")
        self.assertEqual(L.rag_doc_safe_name("C:\\Users\\x\\d.pdf"), "d.pdf")
        self.assertEqual(L.rag_doc_safe_name("  d.pdf  "), "d.pdf")
        self.assertEqual(len(L.rag_doc_safe_name("a" * 300)), 120)
        self.assertEqual(L.rag_doc_safe_name(""), "")
        self.assertTrue(L.rag_doc_ext_ok("D.PDF"))
        self.assertTrue(L.rag_doc_ext_ok("x.md"))
        self.assertTrue(L.rag_doc_ext_ok("x.htm"))    # Idee 24: HTML-Seiten (GF eDoc)
        self.assertTrue(L.rag_doc_ext_ok("x.HTML"))
        self.assertTrue(L.rag_doc_ext_ok("foto.jpg"))   # Bilder: OCR macht sie durchsuchbar (18.12.)
        self.assertTrue(L.rag_doc_ext_ok("x.PNG"))
        self.assertFalse(L.rag_doc_ext_ok("x.tiff"))
        self.assertFalse(L.rag_doc_ext_ok("x.exe"))
        self.assertFalse(L.rag_doc_ext_ok(""))

    def test_rag_url_check(self):
        # Idee 24c: Link-Pruefung (SSRF-Schutz). Offline: nur literale IPs + localhost
        # (der kommt aus der Hosts-Datei) - echte DNS-Namen waeren nicht offline faehig.
        self.assertEqual(L.rag_url_check(""), ("", "empty"))
        self.assertEqual(L.rag_url_check("ftp://x.de/a"), ("", "scheme"))
        self.assertEqual(L.rag_url_check("file:///c:/x.htm"), ("", "scheme"))
        self.assertEqual(L.rag_url_check("javascript:alert(1)"), ("", "scheme"))
        self.assertEqual(L.rag_url_check("http://"), ("", "scheme"))
        self.assertEqual(L.rag_url_check("http://127.0.0.1/x"), ("", "private"))
        self.assertEqual(L.rag_url_check("http://192.168.1.5/"), ("", "private"))
        self.assertEqual(L.rag_url_check("http://10.20.30.40/"), ("", "private"))
        self.assertEqual(L.rag_url_check("http://172.16.0.1/"), ("", "private"))
        self.assertEqual(L.rag_url_check("http://169.254.1.1/"), ("", "private"))   # link-local
        self.assertEqual(L.rag_url_check("http://[::1]/"), ("", "private"))
        self.assertEqual(L.rag_url_check("http://localhost/x"), ("", "private"))
        self.assertEqual(L.rag_url_check("HTTP://8.8.8.8/x"), ("HTTP://8.8.8.8/x", ""))
        self.assertEqual(L.rag_url_check("https://93.184.216.34/a/b"), ("https://93.184.216.34/a/b", ""))

    def test_rag_url_name(self):
        # Dokumentname aus dem Link: letzter Pfadteil, sonst der Host, immer .html
        self.assertEqual(L.rag_url_name("https://x.de/anleitung/schleifen-bohren"), "schleifen-bohren.html")
        self.assertEqual(L.rag_url_name("https://x.de/page.htm"), "page.html")
        self.assertEqual(L.rag_url_name("https://x.de/"), "x.de.html")
        self.assertEqual(L.rag_url_name("https://x.de/a%20b"), "a_b.html")
        self.assertEqual(L.rag_url_name("https://x.de"), "x.de.html")
        self.assertTrue(L.rag_doc_ext_ok(L.rag_url_name("https://x.de/q?x=1")))

    def test_rag_url_fetch(self):
        # Idee 24c: Abruf mit selbst verfolgenden Weiterleitungen (jeder Hopf wird neu
        # geprueft) + Groessenlimit. Kein Netzwerk: der Opener ist ein Stub.
        import urllib.request as ur
        saved_bo, saved_mb = ur.build_opener, L.RAG_LINK_MAX_MB

        class Resp(io.BytesIO):
            headers = {}

        class Opener:
            def __init__(self, responses):
                self.responses = responses
                self.seen = []
            def open(self, req, timeout=None):
                self.seen.append(req.full_url)
                item = self.responses.pop(0)
                if isinstance(item, Exception):
                    raise item
                return item
        try:
            L.RAG_LINK_MAX_MB = 1
            # oeffentlich -> oeffentlich: der Rohtext kommt zurueck
            op = Opener([Resp(b"<html>hi</html>")])
            ur.build_opener = lambda handler=None: op
            self.assertEqual(L.rag_url_fetch("http://8.8.8.8/x"), b"<html>hi</html>")
            # Weiterleitung ins private Netz: zweiter Hopf wird blockiert (bad_url)
            op2 = Opener([L._RagRedirect("http://127.0.0.1/intern", 302)])
            ur.build_opener = lambda handler=None: op2
            with self.assertRaises(L.RagHelperError) as cm:
                L.rag_url_fetch("http://8.8.8.8/x")
            self.assertEqual((cm.exception.code, cm.exception.detail), ("bad_url", "private"))
            self.assertEqual(op2.seen, ["http://8.8.8.8/x"])     # ins private Netz kam es nicht
            # Weiterleitung ohne Ziel
            op3 = Opener([L._RagRedirect("", 302)])
            ur.build_opener = lambda handler=None: op3
            with self.assertRaises(L.RagHelperError) as cm3:
                L.rag_url_fetch("http://8.8.8.8/x")
            self.assertEqual(cm3.exception.code, "unreadable")
            # zu gross
            op4 = Opener([Resp(b"x" * (1024 * 1024 + 10))])
            ur.build_opener = lambda handler=None: op4
            with self.assertRaises(L.RagHelperError) as cm4:
                L.rag_url_fetch("http://8.8.8.8/big")
            self.assertEqual(cm4.exception.code, "too_large")
        finally:
            ur.build_opener = saved_bo
            L.RAG_LINK_MAX_MB = saved_mb

    def test_rag_safe_relpath(self):
        # Idee 23: den Unterordner-Pfad aus dem Browser bereinigen ('..' springt nie heraus)
        self.assertEqual(L._rag_safe_relpath("DOCPDF"), "DOCPDF")
        self.assertEqual(L._rag_safe_relpath("HELP/Error_messages/DE/Error_pages"),
                         "HELP/Error_messages/DE/Error_pages")
        self.assertEqual(L._rag_safe_relpath("a\\b\\c"), "a/b/c")            # Trenner beider Welten
        self.assertEqual(L._rag_safe_relpath("../../etc"), "etc")
        self.assertEqual(L._rag_safe_relpath("/abs/olut"), "abs/olut")
        self.assertEqual(L._rag_safe_relpath("a/./b"), "a/b")
        self.assertEqual(L._rag_safe_relpath(" Müller/Fotos "), "Müller/Fotos")
        self.assertEqual(L._rag_safe_relpath("a b!c"), "a_b_c")
        self.assertEqual(L._rag_safe_relpath(""), "")
        self.assertEqual(L._rag_safe_relpath("///"), "")
        self.assertEqual(L._rag_safe_relpath(".."), "")
        # Tiefenlimit: 8 Segmente, der Rest faellt weg
        deep = L._rag_safe_relpath("/".join("seg%d" % i for i in range(12)))
        self.assertEqual(len(deep.split("/")), 8)
        self.assertTrue(deep.endswith("seg7"))

    def test_rag_import_scan(self):
        # Weg B (Idee 23b, 18.12.): der Ordner-Scan am Server-PC. Nur erlaubte Endungen,
        # Unterordner werden zum relativen 'folder'-Pfad, versteckte Dateien ignored,
        # zu gross / zu tief / Limit-Treffer zaehlen als uebersprungen.
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a.pdf").write_bytes(b"123")
            (root / "b.txt").write_bytes(b"456")
            (root / "foto.jpg").write_bytes(b"x")            # Bild: OCR-Leser (18.12.)
            (root / "notes.ini").write_bytes(b"x")            # kein Dokument: uebersprungen
            (root / ".hidden.md").write_bytes(b"x")           # versteckt: wird ignoriert
            sub = root / "DE" / "Fehler"
            sub.mkdir(parents=True)
            (sub / "c.md").write_bytes(b"789")
            files, skipped = L.rag_import_scan(root, max_bytes=50)
            self.assertEqual(sorted(p.name for p, _r in files),
                             ["a.pdf", "b.txt", "c.md", "foto.jpg"])
            self.assertEqual(sorted(rel for _p, rel in files), ["", "", "", "DE/Fehler"])
            self.assertEqual(skipped, 1)                       # nur notes.ini
            # zu grosse Dateien zaehlen als uebersprungen
            _f, skipped2 = L.rag_import_scan(root, max_bytes=2)
            self.assertEqual(skipped2, 4)                      # a, b, c + notes.ini (foto.jpg: 1 Byte, passt)
            # Anzahl-Grenze: die ersten (sortiert) bleiben, der Rest als uebersprungen
            files3, skipped3 = L.rag_import_scan(root, max_bytes=50, max_files=2)
            self.assertEqual(len(files3), 2)
            self.assertEqual(skipped3, 3)                      # notes.ini + zwei Limit-Treffer
            # Tiefenlimit: tiefer als RAG_IMPORT_MAX_DEPTH zaehlt als uebersprungen
            deep = root
            for i in range(L.RAG_IMPORT_MAX_DEPTH + 1):
                deep = deep / ("s%d" % i)
            deep.mkdir(parents=True)
            (deep / "weit.txt").write_bytes(b"x")
            _f, skipped4 = L.rag_import_scan(root, max_bytes=50)
            self.assertEqual(skipped4, 2)                      # notes.ini + weit.txt

    def test_rag_import_wiring(self):
        # Weg B (Idee 23b + Scan-Knopf, 18.12.): "Vom PC-Pfad" im Bibliotheks-Dialog und
        # der Knopf "RAG aktualisieren" im Zahnrad-Block RAG. Pfad per Prompt, Scan
        # zweistufig: POST /api/rag/scan zaehlt nur, dann POST /api/rag/scan-import.
        ui = Path(__file__).resolve().parents[1] / "ui" / "index.html"
        html = ui.read_text(encoding="utf-8")
        self.assertIn('id="chatRagScan"', html)
        self.assertIn("chatRagScan()", html)
        self.assertIn('api("/api/rag/scan", {path: path})', html)
        self.assertIn('api("/api/rag/scan-import", body)', html)
        self.assertIn('chat_rag_scan:"RAG aktualisieren"', html)
        self.assertIn('chat_rag_scan:"Refresh RAG"', html)
        self.assertIn("chatRagImportPath()", html)
        self.assertIn('api("/api/rag/import", body)', html)
        self.assertIn('chat_rag_path:"Vom PC-Pfad"', html)
        self.assertIn('chat_rag_path:"From PC path"', html)
        src = (Path(__file__).resolve().parents[1] / "locaidash.py").read_text(encoding="utf-8")
        self.assertIn('if path == "/api/rag/import":', src)
        self.assertIn("def rag_import_ep(self, ctx: dict, lang: str, body: dict)", src)
        self.assertIn('if path in ("/api/rag/scan", "/api/rag/scan-import"):', src)
        self.assertIn("def rag_scan_ep(self, ctx: dict, lang: str, body: dict)", src)
        self.assertIn("def rag_scan_import_ep(self, ctx: dict, lang: str, body: dict)", src)
        self.assertIn("def rag_import_scan(root: Path, max_bytes: int", src)
        self.assertIn("RAG_IMPORT_MAX_FILES = 200", src)
        self.assertIn("os.walk(root, followlinks=False)", src)

    def test_rag_topics_list(self):
        # Weg B (18.12.): Themen sind die direkten Unterordner der Bibliothekswurzel -
        # sortiert nach Name (case-insensitive), versteckte Ordner und Dateien zaehlen nicht.
        tmpdir = tempfile.mkdtemp(prefix="locaidash-rag-topics-", dir=str(TMP))
        saved_lib = L.RAG_LIB_DIR
        self.addCleanup(setattr, L, "RAG_LIB_DIR", saved_lib)
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        L.RAG_LIB_DIR = Path(tmpdir) / "bibliothek"
        self.assertEqual(L.rag_topics_list(), [])                    # Wurzel fehlt noch
        (L.RAG_LIB_DIR / "Zota").mkdir(parents=True)
        (L.RAG_LIB_DIR / "alpha").mkdir()
        (L.RAG_LIB_DIR / ".hidden").mkdir()
        (L.RAG_LIB_DIR / "notiz.txt").write_text("x", encoding="utf-8")
        self.assertEqual(L.rag_topics_list(), ["alpha", "Zota"])

    def test_rag_library_folder_ready(self):
        # 19.12.: die Bibliothek liegt ab dem ersten Start bereit (im Explorer war
        # data/rag/bibliothek fehl, weil sie erst beim Import entstand). main() legt
        # den Ordner beim Start an; rag_db_init() stellt ihn fuer alle Zugriffe her.
        src = (Path(__file__).resolve().parents[1] / "locaidash.py").read_text(encoding="utf-8")
        self.assertEqual(src.count("RAG_LIB_DIR.mkdir(parents=True, exist_ok=True)"), 2)
        tmpdir = tempfile.mkdtemp(prefix="locaidash-rag-libdir-", dir=str(TMP))
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        self.addCleanup(setattr, L, "RAG_DB", L.RAG_DB)
        self.addCleanup(setattr, L, "RAG_LIB_DIR", L.RAG_LIB_DIR)
        L.RAG_DB = Path(tmpdir) / "rag.sqlite3"
        L.RAG_LIB_DIR = Path(tmpdir) / "rag" / "bibliothek"
        self.assertFalse(L.RAG_LIB_DIR.exists())
        L.rag_db_init()
        self.assertTrue(L.RAG_LIB_DIR.is_dir())
        self.assertEqual(L.rag_topics_list(), [])          # leer, aber vorhanden

    def test_rag_folder_migration(self):
        # Idee 23: eine aeltere Datenbank (ohne 'folder'-Spalte) bekommt die Spalte
        # automatisch nachgetragen - bestehende Zeilen bleiben mit '' brauchbar.
        tmpdir = tempfile.mkdtemp(prefix="locaidash-rag-mig-", dir=str(TMP))
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        saved_db, saved_dir = L.RAG_DB, L.RAG_DIR
        L.RAG_DB = Path(tmpdir) / "rag.sqlite3"
        L.RAG_DIR = Path(tmpdir) / "rag"
        try:
            import sqlite3
            conn = sqlite3.connect(str(L.RAG_DB))
            conn.executescript(
                "CREATE TABLE documents ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " name TEXT NOT NULL,"
                " path TEXT NOT NULL,"
                " kind TEXT NOT NULL DEFAULT 'chat',"
                " owner_chat TEXT NOT NULL DEFAULT '',"
                " collection_id INTEGER,"
                " size INTEGER NOT NULL DEFAULT 0,"
                " shared INTEGER NOT NULL DEFAULT 0,"
                " status TEXT NOT NULL DEFAULT 'queued',"
                " error TEXT NOT NULL DEFAULT '',"
                " created TEXT NOT NULL DEFAULT '',"
                " indexed TEXT NOT NULL DEFAULT '');"
                " INSERT INTO documents (name, path) VALUES ('alt.pdf', '/x/alt.pdf');")
            conn.commit()
            conn.close()
            L.rag_db_init()
            conn = sqlite3.connect(str(L.RAG_DB))
            try:
                cols = [r[1] for r in conn.execute("PRAGMA table_info(documents)")]
                row = conn.execute("SELECT folder FROM documents WHERE name='alt.pdf'").fetchone()
            finally:
                conn.close()
            self.assertIn("folder", cols)
            self.assertEqual(row[0], "")
            # und die zweite Init darf nichts kaputt machen (Idempotenz)
            L.rag_db_init()
        finally:
            L.RAG_DB, L.RAG_DIR = saved_db, saved_dir

    def test_chat_rename_keeps_library(self):
        # Weg B (18.12.): ein Chat-Umbenennen beruehrt die gemeinsame Bibliothek nicht -
        # Dateien bleiben, wo sie sind, die DB-Zeile (Pfad, Thema) bleibt unveraendert.
        self._rag_t6_setup()
        cid = L.chat_new("Alt", "frage")["id"]
        lib = L.RAG_LIB_DIR / "Notizen"
        lib.mkdir(parents=True, exist_ok=True)
        (lib / "1.pdf").write_bytes(b"1")
        conn = L.rag_db_conn()
        try:
            conn.execute("INSERT INTO documents (name, path, kind, folder)"
                         " VALUES ('1.pdf', ?, 'library', 'Notizen')", (str(lib / "1.pdf"),))
            conn.commit()
        finally:
            conn.close()
        out = L.chat_rename(cid, "Neu")
        self.assertEqual(out["title"], "Neu")
        docs = {d["name"]: d for d in L.rag_docs_list()}
        self.assertEqual(docs["1.pdf"]["path"], str(lib / "1.pdf"))
        self.assertEqual(docs["1.pdf"]["folder"], "Notizen")
        self.assertTrue((lib / "1.pdf").is_file())

    def test_rag_html_extract(self):
        # Idee 24: .htm/.html durch das ECHTE Hilfescript (nur Standardbibliothek).
        # Sichtbarer Text zaehlt: Skript/Style fliegen raus, Entities werden gelöst,
        # Block-Elemente werden zu Zeilenumbruechen.
        import contextlib
        import types
        spec = importlib.util.spec_from_file_location(
            "rag_helper_under_test",
            str(Path(__file__).resolve().parents[1] / "templates" / "rag" / "rag.py"))
        rh = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rh)
        tmpdir = tempfile.mkdtemp(prefix="locaidash-rag-html-", dir=str(TMP))
        try:
            src = Path(tmpdir) / "CNC_DE.htm"
            src.write_text(
                "<html><head><title>Fehler CNC</title>"
                "<script>var x = 1 &lt; 2;</script>"
                "<style>.a{color:red}</style></head>"
                "<body><nav>Start | Hilfe</nav>"
                "<h1>Fehler CNC</h1><p>Drahtriß &amp; Spulenfehler</p>"
                "<table><tr><td>E100</td><td>Draht gerissen</td></tr></table>"
                "</body></html>", encoding="utf-8")
            out = Path(tmpdir) / "out.json"
            buf = io.StringIO()
            ns = types.SimpleNamespace(src=str(src), out=str(out), max_bytes=0)
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                rc = rh.cmd_extract(ns)
            self.assertEqual(rc, 0)
            res = json.loads(buf.getvalue().strip().splitlines()[-1])
            self.assertTrue(res["ok"], res)
            pages = json.loads(out.read_text(encoding="utf-8"))["pages"]
            self.assertEqual(len(pages), 1)
            self.assertIsNone(pages[0]["page"])
            text = pages[0]["text"]
            self.assertIn("Fehler CNC", text)
            self.assertIn("Drahtriß & Spulenfehler", text)   # &amp; gelöst
            self.assertIn("E100", text)
            self.assertNotIn("color:red", text)              # Style raus
            self.assertNotIn("var x", text)                  # Skript raus
            # leerer HTML-Körper -> no_text (gleiches Verhalten wie bei Scans)
            empty = Path(tmpdir) / "leer.htm"
            empty.write_text("<html><body></body></html>", encoding="utf-8")
            buf2 = io.StringIO()
            ns2 = types.SimpleNamespace(src=str(empty), out=str(Path(tmpdir) / "o2.json"), max_bytes=0)
            with contextlib.redirect_stdout(buf2), contextlib.redirect_stderr(io.StringIO()):
                rc2 = rh.cmd_extract(ns2)
            self.assertEqual(rc2, 0)
            self.assertEqual(json.loads(buf2.getvalue().strip().splitlines()[-1])["error"], "no_text")
            # falscher Endung -> bad_ext
            bogus = Path(tmpdir) / "x.exe"
            bogus.write_bytes(b"MZ")
            buf3 = io.StringIO()
            ns3 = types.SimpleNamespace(src=str(bogus), out=str(Path(tmpdir) / "o3.json"), max_bytes=0)
            with contextlib.redirect_stdout(buf3), contextlib.redirect_stderr(io.StringIO()):
                rh.cmd_extract(ns3)
            self.assertEqual(json.loads(buf3.getvalue().strip().splitlines()[-1])["error"], "bad_ext")
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_rag_free_path(self):
        tmpdir = tempfile.mkdtemp(prefix="locaidash-rag-free-", dir=str(TMP))
        try:
            folder = Path(tmpdir)
            self.assertEqual(L._rag_free_path(folder, "d.pdf").name, "d.pdf")
            (folder / "d.pdf").write_bytes(b"x")
            self.assertEqual(L._rag_free_path(folder, "d.pdf").name, "d_1.pdf")
            (folder / "d_1.pdf").write_bytes(b"x")
            self.assertEqual(L._rag_free_path(folder, "d.pdf").name, "d_2.pdf")
            self.assertEqual(L._rag_free_path(folder, "ohne_ext").name, "ohne_ext")
            (folder / "ohne_ext").write_bytes(b"x")
            self.assertEqual(L._rag_free_path(folder, "ohne_ext").name, "ohne_ext_1")
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    # ---- slice T4: chunking + index pipeline (runner monkeypatched -> fixed vectors) ----------

    def test_rag_chunk(self):
        # pure function: pages -> chunks. Size cap, page marking, overlap, empty pages.
        # 1) short page -> one chunk, page kept
        c = L.rag_chunk([{"page": 1, "text": "Ein kurzer Satz."}], size=1000, overlap=0)
        self.assertEqual(c, [{"text": "Ein kurzer Satz.", "page": 1}])
        # 2) txt/md/docx: page None stays None (T5 cites without page then)
        c = L.rag_chunk([{"page": None, "text": "Ohne Seitenzahl."}], size=1000, overlap=0)
        self.assertEqual(c[0]["page"], None)
        # 3) empty/whitespace-only pages are skipped
        c = L.rag_chunk([{"page": 1, "text": "  \n "}, {"page": 2, "text": "Inhalt."}],
                        size=1000, overlap=0)
        self.assertEqual(len(c), 1)
        self.assertEqual(c[0]["page"], 2)
        # 4) hard cuts (no separators): exact slices incl. the overlap
        t = "".join(chr(97 + i % 26) for i in range(250))
        c = L.rag_chunk([{"page": 7, "text": t}], size=100, overlap=25)
        self.assertEqual([len(x["text"]) for x in c], [100, 100, 100])
        self.assertEqual(c[0]["text"], t[0:100])
        self.assertEqual(c[1]["text"], t[75:175])        # overlap 25 -> next start at 75
        self.assertEqual(c[2]["text"], t[150:250])
        self.assertTrue(all(x["page"] == 7 for x in c))
        # 5) sentence boundaries respected, size cap kept, whole text covered
        saetze = " ".join(f"Satz {i} zaehlt hier." for i in range(40))
        c = L.rag_chunk([{"page": None, "text": saetze}], size=120, overlap=0)
        self.assertTrue(c)
        for x in c:
            self.assertLessEqual(len(x["text"]), 120)
            self.assertTrue(x["text"].endswith("."), x["text"])
        joined = " ".join(x["text"] for x in c)
        self.assertIn("Satz 0 zaehlt hier.", joined)
        self.assertIn("Satz 39 zaehlt hier.", joined)
        # 6) junk size/overlap is clamped, never crashes
        c = L.rag_chunk([{"page": None, "text": t}], size=10, overlap=500)
        self.assertTrue(c)
        for x in c:
            self.assertLessEqual(len(x["text"]), 64)    # size clamps to >= 64

    def _rag_pipe_setup(self):
        """Temp RAG DB + folder for pipeline tests; restores on cleanup."""
        tmpdir = tempfile.mkdtemp(prefix="locaidash-rag-pipe-", dir=str(TMP))
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        saved_db, saved_dir = L.RAG_DB, L.RAG_DIR
        self.addCleanup(setattr, L, "RAG_DB", saved_db)
        self.addCleanup(setattr, L, "RAG_DIR", saved_dir)
        L.RAG_DB = Path(tmpdir) / "rag.sqlite3"
        L.RAG_DIR = Path(tmpdir) / "rag"
        L.rag_db_init()
        return tmpdir

    def _rag_doc_row(self, name="d.txt", content=b"x"):
        p = L.RAG_DIR / "chats" / "Test" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)
        conn = L.rag_db_conn()
        try:
            cur = conn.execute("INSERT INTO documents (name, path, kind, owner_chat)"
                               " VALUES (?,?, 'chat', 'c_test')", (name, str(p)))
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def _fake_runner(self, calls):
        """Stand-in for rag_helper_run: extract writes two pages, embed writes fixed
        float32 vectors (dim 4) in the helper's binary format."""
        def fake(args):
            args = [str(a) for a in args]
            calls.append(args)
            if args[0] == "extract":
                Path(args[4]).write_text(json.dumps(
                    {"pages": [{"page": 1, "text": "Erster Satz. Zweiter Satz."},
                               {"page": 2, "text": "Seite zwei hat Text."}]},
                    ensure_ascii=False), encoding="utf-8")
                return {"ok": True, "pages": 2}
            chunks = json.loads(Path(args[2]).read_text(encoding="utf-8"))["chunks"]
            with open(args[4], "wb") as f:
                f.write(struct.pack("<ii", len(chunks), 4))
                for i in range(len(chunks)):
                    f.write(struct.pack("<4f", float(i + 1), 0.5, 0.25, 0.125))
            return {"ok": True, "count": len(chunks), "dim": 4}
        return fake

    def test_rag_pipeline_ok(self):
        self._rag_pipe_setup()
        doc_id = self._rag_doc_row("buch.txt")
        calls = []
        saved = L.rag_helper_run
        L.rag_helper_run = self._fake_runner(calls)
        try:
            res = L.rag_index_run(doc_id)
        finally:
            L.rag_helper_run = saved
        self.assertTrue(res["ok"], res)
        # extract ran with the configured size limit
        self.assertEqual(calls[0][0], "extract")
        self.assertIn(str(L.RAG_MAX_UPLOAD_MB * 1024 * 1024), calls[0])
        # the row is ready: status, error cleared, indexed timestamp set
        d = L.rag_doc_status(doc_id)
        self.assertEqual(d["status"], "ready")
        self.assertEqual(d["error"], "")
        self.assertTrue(d["indexed"])
        # chunks: text + page + vec bytes match what the fake runner produced
        conn = L.rag_db_conn()
        try:
            rows = conn.execute("SELECT * FROM chunks WHERE doc_id=? ORDER BY ordinal",
                                (doc_id,)).fetchall()
        finally:
            conn.close()
        expect = L.rag_chunk([{"page": 1, "text": "Erster Satz. Zweiter Satz."},
                              {"page": 2, "text": "Seite zwei hat Text."}])
        self.assertEqual(len(rows), len(expect))
        for i, r in enumerate(rows):
            self.assertEqual(r["text"], expect[i]["text"])
            self.assertEqual(r["page"], expect[i]["page"])
            self.assertEqual(struct.unpack("<4f", bytes(r["vec"])),
                             (float(i + 1), 0.5, 0.25, 0.125))
        # temp files are cleaned up
        self.assertEqual(list((L.RAG_DIR / "tmp").glob("*")), [])

    def test_rag_pipeline_reindex_replaces_chunks(self):
        self._rag_pipe_setup()
        doc_id = self._rag_doc_row("buch.txt")
        saved = L.rag_helper_run
        L.rag_helper_run = self._fake_runner([])
        try:
            self.assertTrue(L.rag_index_run(doc_id)["ok"])
            self.assertTrue(L.rag_index_run(doc_id)["ok"])     # re-index
        finally:
            L.rag_helper_run = saved
        conn = L.rag_db_conn()
        try:
            n = conn.execute("SELECT COUNT(*) FROM chunks WHERE doc_id=?", (doc_id,)).fetchone()[0]
        finally:
            conn.close()
        expect = L.rag_chunk([{"page": 1, "text": "Erster Satz. Zweiter Satz."},
                              {"page": 2, "text": "Seite zwei hat Text."}])
        self.assertEqual(n, len(expect))                       # replaced, not doubled
        self.assertEqual(L.rag_doc_status(doc_id)["status"], "ready")

    def test_rag_pipeline_no_text(self):
        self._rag_pipe_setup()
        doc_id = self._rag_doc_row("scan.pdf")
        def fake(args):
            return {"ok": False, "error": "no_text", "detail": "Scan ohne Textlayer"}
        saved = L.rag_helper_run
        L.rag_helper_run = fake
        try:
            res = L.rag_index_run(doc_id)
        finally:
            L.rag_helper_run = saved
        self.assertEqual(res["code"], "no_text")
        self.assertIn("keinen Text", res["message"])
        d = L.rag_doc_status(doc_id)
        self.assertEqual(d["status"], "error")
        self.assertIn("keinen Text", d["error"])

    def _ocr_pipe_on(self):
        """Pretend OCR is ready (fake venv python) and seam ocr_pages_of; restores
        both on cleanup (18.12., Stufe 1)."""
        py = TMP / "fake-python-ocr-pipe.exe"
        py.write_bytes(b"")
        saved = (L.OCR_ON, L._OCR, L.OCR_PY, L.ocr_pages_of)
        self.addCleanup(setattr, L, "OCR_ON", saved[0])
        self.addCleanup(setattr, L, "_OCR", saved[1])
        self.addCleanup(setattr, L, "OCR_PY", saved[2])
        self.addCleanup(setattr, L, "ocr_pages_of", saved[3])
        L.OCR_ON = True
        L._OCR = {"python_exe": str(py)}
        L.OCR_PY = py

    def test_rag_pipeline_image_ocr(self):
        # 18.12.: a photo is the document itself - the OCR helper replaces extract
        self._rag_pipe_setup()
        doc_id = self._rag_doc_row("foto.jpg", content=b"\xff\xd8fake-jpeg")
        self._ocr_pipe_on()
        calls = []
        L.ocr_pages_of = lambda src: [{"page": None, "text": "Rechnung. Betrag 42 Euro."}]
        saved = L.rag_helper_run
        L.rag_helper_run = self._fake_runner(calls)
        try:
            res = L.rag_index_run(doc_id)
        finally:
            L.rag_helper_run = saved
        self.assertTrue(res["ok"], res)
        self.assertEqual(calls[0][0], "embed")                   # kein extract fuer Bilder
        self.assertEqual(L.rag_doc_status(doc_id)["status"], "ready")

    def test_rag_pipeline_image_ocr_off(self):
        # photo but OCR is not configured and no vision model -> clear error with README hint
        self._rag_pipe_setup()
        doc_id = self._rag_doc_row("foto.png")
        calls = []
        saved = L.rag_helper_run
        saved_vd = L._rag_vision_describe
        L.rag_helper_run = self._fake_runner(calls)
        L._rag_vision_describe = lambda src: ""                  # Stufe 2 aus
        try:
            res = L.rag_index_run(doc_id)
        finally:
            L.rag_helper_run = saved
            L._rag_vision_describe = saved_vd
        self.assertFalse(res["ok"])
        self.assertEqual(res["code"], "missing")
        self.assertIn("README", res["message"])
        self.assertEqual(calls, [])                              # kein Helfer-Lauf
        self.assertEqual(L.rag_doc_status(doc_id)["status"], "error")

    def test_rag_pipeline_scan_falls_back_to_ocr(self):
        # PDF without text layer + OCR ready -> OCR renders and reads the pages
        self._rag_pipe_setup()
        doc_id = self._rag_doc_row("scan.pdf", content=b"%PDF-fake")
        self._ocr_pipe_on()
        base = self._fake_runner([])
        def fake(args):
            args = [str(a) for a in args]
            if args[0] == "extract":
                return {"ok": False, "error": "no_text", "detail": "Scan ohne Textlayer"}
            return base(args)
        saved_run, saved_pages = L.rag_helper_run, L.ocr_pages_of
        L.rag_helper_run = fake
        L.ocr_pages_of = lambda src: [{"page": 1, "text": "Text aus dem Scan."}]
        try:
            res = L.rag_index_run(doc_id)
        finally:
            L.rag_helper_run, L.ocr_pages_of = saved_run, saved_pages
        self.assertTrue(res["ok"], res)
        self.assertEqual(L.rag_doc_status(doc_id)["status"], "ready")

    def test_rag_pipeline_image_ocr_no_text(self):
        # OCR found nothing and no vision model -> honest no_text error (OCR wording)
        self._rag_pipe_setup()
        doc_id = self._rag_doc_row("leer.jpg")
        self._ocr_pipe_on()
        saved_run, saved_pages, saved_vd = L.rag_helper_run, L.ocr_pages_of, L._rag_vision_describe
        L.rag_helper_run = self._fake_runner([])
        L.ocr_pages_of = lambda src: [{"page": None, "text": "   "}]
        L._rag_vision_describe = lambda src: ""                  # Stufe 2 aus
        try:
            res = L.rag_index_run(doc_id)
        finally:
            L.rag_helper_run, L.ocr_pages_of = saved_run, saved_pages
            L._rag_vision_describe = saved_vd
        self.assertFalse(res["ok"])
        self.assertEqual(res["code"], "no_text")
        self.assertIn("kein Text", res["message"])
        self.assertEqual(L.rag_doc_status(doc_id)["status"], "error")

    def test_rag_pipeline_image_vision_fallback(self):
        # 18.12., Stufe 2: OCR reads nothing from the photo, the loaded vision model
        # writes a short description -> the photo becomes searchable (ready)
        self._rag_pipe_setup()
        doc_id = self._rag_doc_row("foto.jpg")
        self._ocr_pipe_on()
        calls = []
        saved_run, saved_pages, saved_vd = L.rag_helper_run, L.ocr_pages_of, L._rag_vision_describe
        L.rag_helper_run = self._fake_runner(calls)
        L.ocr_pages_of = lambda src: [{"page": None, "text": "  "}]     # OCR: nichts
        L._rag_vision_describe = lambda src: "Ein Hund sitzt im Garten."
        try:
            res = L.rag_index_run(doc_id)
        finally:
            L.rag_helper_run, L.ocr_pages_of = saved_run, saved_pages
            L._rag_vision_describe = saved_vd
        self.assertTrue(res["ok"], res)
        self.assertEqual(L.rag_doc_status(doc_id)["status"], "ready")
        conn = L.rag_db_conn()
        try:
            texts = [r["text"] for r in conn.execute(
                "SELECT text FROM chunks WHERE doc_id=?", (doc_id,))]
        finally:
            conn.close()
        self.assertEqual(texts, ["Ein Hund sitzt im Garten."])          # page=None, durchsuchbar

    def test_rag_pipeline_image_vision_off_stays_no_text(self):
        # OCR ready but finds nothing and vision is unavailable -> no_text, no silent pass
        self._rag_pipe_setup()
        doc_id = self._rag_doc_row("leer.png")
        self._ocr_pipe_on()
        saved_run, saved_pages, saved_vd = L.rag_helper_run, L.ocr_pages_of, L._rag_vision_describe
        L.rag_helper_run = self._fake_runner([])
        L.ocr_pages_of = lambda src: []
        L._rag_vision_describe = lambda src: ""
        try:
            res = L.rag_index_run(doc_id)
        finally:
            L.rag_helper_run, L.ocr_pages_of = saved_run, saved_pages
            L._rag_vision_describe = saved_vd
        self.assertFalse(res["ok"])
        self.assertEqual(res["code"], "no_text")
        self.assertEqual(L.rag_doc_status(doc_id)["status"], "error")

    def test_rag_vision_pick_gating(self):
        # 18.12., Stufe 2: nur Basalt mit geladenem Modell UND "images": true darf;
        # alles andere (kein images-Feld, nichts geladen, health tot) bleibt sauber aus
        saved = L.http_get
        saved_key = L.BASALT_KEY
        self.addCleanup(setattr, L, "http_get", saved)
        self.addCleanup(setattr, L, "BASALT_KEY", saved_key)
        L.BASALT_KEY = TMP / "gibt-es-nicht.key"          # kein Schluessel -> keine Header
        try:
            L.http_get = lambda url, timeout=4: (
                200, json.dumps({"loaded": True, "model": "Qwen4", "images": True}))
            pick = L._rag_vision_pick()
            self.assertIsNotNone(pick)
            self.assertEqual(pick[1], "Qwen4")
            self.assertEqual(pick[2], {})
            L.http_get = lambda url, timeout=4: (
                200, json.dumps({"loaded": True, "model": "Qwen4"}))
            self.assertIsNone(L._rag_vision_pick())       # kein images-Feld -> aus
            L.http_get = lambda url, timeout=4: (200, json.dumps({"loaded": False}))
            self.assertIsNone(L._rag_vision_pick())       # nichts geladen -> aus
            def boom(url, timeout=4):
                raise OSError("down")
            L.http_get = boom
            self.assertIsNone(L._rag_vision_pick())       # health tot -> aus
        finally:
            L.http_get = saved

    def test_rag_vision_describe_seam(self):
        # Die Beschreibung schickt das Bild als Data-URL und liefert den Modell-Text;
        # jeder Fehler (kein Modell, falscher Typ, kaputter Aufruf) ergibt '' (wirft nie)
        saved_pick, saved_call = L._rag_vision_pick, L._chat_model_call
        self.addCleanup(setattr, L, "_rag_vision_pick", saved_pick)
        self.addCleanup(setattr, L, "_chat_model_call", saved_call)
        src = TMP / "foto-seam.jpg"
        src.write_bytes(b"\xff\xd8fake-jpeg")
        got = {}
        L._rag_vision_pick = lambda: ("http://x", "Qwen4", {})
        L._chat_model_call = lambda base, model, headers, messages, max_tokens, timeout=120: (
            got.update(messages=messages, mt=max_tokens) or "Beschreibung des Bildes.")
        self.assertEqual(L._rag_vision_describe(src), "Beschreibung des Bildes.")
        parts = got["messages"][1]["content"]
        self.assertEqual(parts[1]["type"], "image_url")
        self.assertTrue(parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        self.assertEqual(got["mt"], L._VISION_DESC_MAX_TOKENS)
        # unbekannter Bild-Typ -> '' ohne Aufruf
        other = TMP / "foto-seam.tiff"
        other.write_bytes(b"x")
        self.assertEqual(L._rag_vision_describe(other), "")
        # kein Vision-Modell geladen -> ''
        L._rag_vision_pick = lambda: None
        self.assertEqual(L._rag_vision_describe(src), "")
        # der Aufruf wirft -> '' (der Index-Pfad darf nie umfallen)
        L._rag_vision_pick = lambda: ("http://x", "Qwen4", {})
        def kaputt(*a, **k):
            raise RuntimeError("kaputt")
        L._chat_model_call = kaputt
        self.assertEqual(L._rag_vision_describe(src), "")

    def test_rag_pipeline_helper_missing(self):
        # helper script / venv python not ready -> clear error + README hint (plan T4)
        self._rag_pipe_setup()
        doc_id = self._rag_doc_row("d.txt")
        def fake(args):
            raise L.RagHelperError("missing", "venv-python fehlt")
        saved = L.rag_helper_run
        L.rag_helper_run = fake
        try:
            res = L.rag_index_run(doc_id)
        finally:
            L.rag_helper_run = saved
        self.assertEqual(res["code"], "missing")
        self.assertIn("README", res["message"])
        self.assertEqual(L.rag_doc_status(doc_id)["status"], "error")

    def test_rag_pipeline_file_missing(self):
        # the stored file vanished -> error without calling the runner at all
        self._rag_pipe_setup()
        doc_id = self._rag_doc_row("weg.txt")
        (L.RAG_DIR / "chats" / "Test" / "weg.txt").unlink()
        calls = []
        saved = L.rag_helper_run
        L.rag_helper_run = self._fake_runner(calls)
        try:
            res = L.rag_index_run(doc_id)
        finally:
            L.rag_helper_run = saved
        self.assertFalse(res["ok"])
        self.assertEqual(calls, [])
        d = L.rag_doc_status(doc_id)
        self.assertEqual(d["status"], "error")
        self.assertTrue(d["error"])

    def test_rag_read_vecs(self):
        tmpdir = tempfile.mkdtemp(prefix="locaidash-rag-vec-", dir=str(TMP))
        try:
            p = Path(tmpdir) / "v.bin"
            p.write_bytes(struct.pack("<ii", 2, 3) + struct.pack("<9f", *range(9)))
            dim, vecs = L.rag_read_vecs(p)
            self.assertEqual(dim, 3)
            self.assertEqual(len(vecs), 2)
            self.assertEqual(struct.unpack("<3f", vecs[0]), (0.0, 1.0, 2.0))
            self.assertEqual(struct.unpack("<3f", vecs[1]), (3.0, 4.0, 5.0))
            # truncated file -> clear error, no crash
            p.write_bytes(struct.pack("<ii", 2, 3) + b"\x00\x00")
            with self.assertRaises(L.RagHelperError):
                L.rag_read_vecs(p)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_rag_index_enqueue_starts_worker(self):
        # the enqueue seam hands the job to the daemon worker (plan T4: one doc per job)
        done = threading.Event()
        seen = []
        saved = L.rag_index_run
        def fake(doc_id):
            seen.append(doc_id)
            done.set()
            return {"ok": True}
        L.rag_index_run = fake
        try:
            L.rag_index_enqueue(42)
            self.assertTrue(done.wait(10), "worker hat den Job nicht uebernommen")
            self.assertEqual(seen, [42])
        finally:
            L.rag_index_run = saved

    # ---- slice T5: search scope + top-k + context block (fixed vectors, runner monkeypatched) --

    def _rag_seed(self, name, vecs, kind="chat", owner_chat="", collection_id=None,
                  shared=0, status="ready"):
        """One document row + its chunks: vecs = [(page, text, vec_bytes), ...]. Returns id."""
        conn = L.rag_db_conn()
        try:
            cur = conn.execute(
                "INSERT INTO documents (name, path, kind, owner_chat, collection_id,"
                " shared, status) VALUES (?, 'x', ?, ?, ?, ?, ?)",
                (name, kind, owner_chat, collection_id, shared, status))
            doc_id = cur.lastrowid
            for i, (page, text, v) in enumerate(vecs):
                conn.execute("INSERT INTO chunks (doc_id, page, ordinal, text, vec)"
                             " VALUES (?,?,?,?,?)", (doc_id, page, i, text, v))
            conn.commit()
            return doc_id
        finally:
            conn.close()

    @staticmethod
    def _v4(*vals):
        return struct.pack("<4f", *vals)

    def test_rag_scope_docs_admin_family_no_leak(self):
        # Weg B (18.12.): EINE gemeinsame Bibliothek fuer alle - admin sieht jedes fertige
        # Dokument (egal aus welchem Chat/Kontext es kam), familie nur die freigegebenen;
        # nicht fertige Zeilen zaehlen in keiner Richtung.
        self._rag_pipe_setup()
        a = self._rag_seed("a.txt", [], owner_chat="c1")                       # Altbestand, ungeteilt
        b = self._rag_seed("b.txt", [], owner_chat="c2")                       # anderer Chat
        c = self._rag_seed("c.txt", [], owner_chat="c1", shared=1)             # freigegeben
        d = self._rag_seed("d.pdf", [], kind="library")                        # Bibliothek
        e = self._rag_seed("e.pdf", [], kind="library", shared=1)              # Bibliothek, freigegeben
        f = self._rag_seed("f.txt", [], owner_chat="c1", status="error")       # nicht fertig
        self.assertEqual({x["id"] for x in L.rag_scope_docs("admin")}, {a, b, c, d, e})
        # family: nur das Freigegebene - niemals die ungeteilten Dokumente
        self.assertEqual({x["id"] for x in L.rag_scope_docs("family")}, {c, e})
        # jede andere Rolle faellt auf die familien-Regularien zurueck
        self.assertEqual({x["id"] for x in L.rag_scope_docs("gast")}, {c, e})

    def _rag_query_fake(self):
        """Stand-in for rag_helper_run's `query`: fixed unit question vector (1,0,0,0)."""
        def fake(args):
            args = [str(a) for a in args]
            self.assertEqual(args[0], "query")
            Path(args[4]).write_bytes(struct.pack("<ii", 1, 4) + self._v4(1.0, 0.0, 0.0, 0.0))
            return {"ok": True}
        return fake

    def test_rag_search_topk_order(self):
        # cosine (plain dot product, vectors normalized) decides the order; below the
        # floor a hit is noise; at most RAG_TOP_K hits; the temp vector file is removed
        self._rag_pipe_setup()
        a = self._rag_seed("a.txt", [(3, "Alpha", self._v4(1.0, 0.0, 0.0, 0.0))], owner_chat="c1")
        b = self._rag_seed("b.txt", [(None, "Beta", self._v4(0.5, 0.8660254, 0.0, 0.0))],
                           owner_chat="c1")
        self._rag_seed("c.txt", [(None, "Gamma", self._v4(0.0, 1.0, 0.0, 0.0))], owner_chat="c1")
        docs = L.rag_scope_docs("admin")
        saved_ready, saved_run = L.rag_helper_ready, L.rag_helper_run
        L.rag_helper_ready = lambda: True
        L.rag_helper_run = self._rag_query_fake()
        try:
            hits = L.rag_search("Was ist das?", docs)
        finally:
            L.rag_helper_ready, L.rag_helper_run = saved_ready, saved_run
        # c.txt (cosine 0.0) dropped below RAG_MIN_SCORE, a.txt first (1.0), b.txt second
        self.assertEqual([h["doc_id"] for h in hits], [a, b])
        self.assertAlmostEqual(hits[0]["score"], 1.0, places=3)
        self.assertAlmostEqual(hits[1]["score"], 0.5, places=3)
        self.assertEqual(hits[0]["text"], "Alpha")
        self.assertEqual(hits[0]["page"], 3)
        self.assertEqual(hits[0]["doc_name"], "a.txt")
        self.assertEqual(hits[0]["folder"], "")     # kein Themen-Ordner -> Bibliothek
        self.assertEqual(list((L.RAG_DIR / "tmp").glob("*")), [])   # temp cleaned up

    def test_rag_search_topk_cap(self):
        # more candidates than RAG_TOP_K: the best ones remain, scores never increase
        self._rag_pipe_setup()
        import math
        ids = []
        for i in range(L.RAG_TOP_K + 3):
            ang = (i + 1) * 0.05                      # cosine with (1,0,0,0) = cos(ang)
            v = self._v4(math.cos(ang), math.sin(ang), 0.0, 0.0)
            ids.append(self._rag_seed("d%d.txt" % i, [(1, "T%d" % i, v)], owner_chat="c1"))
        docs = L.rag_scope_docs("admin")
        saved_ready, saved_run = L.rag_helper_ready, L.rag_helper_run
        L.rag_helper_ready = lambda: True
        L.rag_helper_run = self._rag_query_fake()
        try:
            hits = L.rag_search("Frage", docs)
        finally:
            L.rag_helper_ready, L.rag_helper_run = saved_ready, saved_run
        self.assertEqual(len(hits), L.RAG_TOP_K)
        scores = [h["score"] for h in hits]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertEqual(hits[0]["doc_id"], ids[0])   # smallest angle wins

    def test_rag_search_helper_gates(self):
        # empty question / empty scope -> no search at all, not even a ready check
        self._rag_pipe_setup()
        self.assertEqual(L.rag_search("", [{"id": 1}]), [])
        self.assertEqual(L.rag_search("Frage", []), [])
        # not ready (test config has no venv python) -> clear RagHelperError
        with self.assertRaises(L.RagHelperError) as cm:
            L.rag_search("Frage", [{"id": 1, "name": "x", "kind": "chat", "owner_chat": "",
                                    "collection": "", "shared": False}])
        self.assertEqual(cm.exception.code, "missing")

    # ---- Stichwortsuche (Idee 25, 18.12.): exact words next to the cosine search ----

    def _rag_kw_search(self, question, docs):
        """rag_search against the fixed fake query vector (1,0,0,0)."""
        saved_ready, saved_run = L.rag_helper_ready, L.rag_helper_run
        L.rag_helper_ready = lambda: True
        L.rag_helper_run = self._rag_query_fake()
        try:
            return L.rag_search(question, docs)
        finally:
            L.rag_helper_ready, L.rag_helper_run = saved_ready, saved_run

    def test_rag_search_keyword_safety_net(self):
        # a Fachbegriff whose chunks the cosine search cannot rank (vectors orthogonal
        # to the query -> below the floor) still arrives via the keyword search
        self._rag_pipe_setup()
        self._rag_seed("handbuch.txt", [
            (None, "Der Antastzyklus beginnt nach dem Tasterdruck.", self._v4(0.0, 1.0, 0.0, 0.0)),
            (None, "Ein unrelated Text ueber Gartenarbeit.", self._v4(0.0, 0.0, 1.0, 0.0)),
        ], owner_chat="c1")
        docs = L.rag_scope_docs("admin")
        hits = self._rag_kw_search("Was ist ein Antastzyklus?", docs)
        self.assertEqual(len(hits), 1)   # filler words (was/ist/ein) match nothing
        self.assertIn("Antastzyklus", hits[0]["text"])
        self.assertEqual(hits[0]["doc_name"], "handbuch.txt")
        self.assertEqual(hits[0]["folder"], "")     # kein Themen-Ordner -> Bibliothek

    def test_rag_search_keyword_merge_dedup(self):
        # vector hits stay first; a chunk that is both a vector and a keyword hit counts
        # once; keyword-only hits follow with their rarity score
        self._rag_pipe_setup()
        a = self._rag_seed("a.txt", [(None, "Antastzyklus Ende.", self._v4(1.0, 0.0, 0.0, 0.0))],
                           owner_chat="c1")     # cosine 1.0 + keyword
        b = self._rag_seed("b.txt", [(None, "Antastzyklus Anfang.", self._v4(0.0, 1.0, 0.0, 0.0))],
                           owner_chat="c1")     # cosine 0.0, keyword only
        docs = L.rag_scope_docs("admin")
        hits = self._rag_kw_search("Antastzyklus?", docs)
        self.assertEqual([h["doc_id"] for h in hits], [a, b])
        self.assertAlmostEqual(hits[0]["score"], 1.0, places=3)     # cosine wins the slot
        self.assertAlmostEqual(hits[1]["score"], 0.5, places=3)     # 1 of 2 chunks contain it

    def test_rag_search_keyword_filler_drops(self):
        # a pure question-word question brings no keyword junk at all (German and English stopwords)
        self._rag_pipe_setup()
        self._rag_seed("a.txt", [(None, "Ein Text mit ist und der.", self._v4(0.0, 1.0, 0.0, 0.0))],
                       owner_chat="c1")
        self._rag_seed("b.txt", [(None, "Noch ein Text mit sind und das.", self._v4(0.0, 0.0, 1.0, 0.0))],
                       owner_chat="c1")
        self._rag_seed("c.txt", [(None, "Some text with the and of.", self._v4(0.0, 0.0, 0.0, 1.0))],
                       owner_chat="c1")
        docs = L.rag_scope_docs("admin")
        self.assertEqual(self._rag_kw_search("Was ist das?", docs), [])
        self.assertEqual(self._rag_kw_search("What are they?", docs), [])

    def test_rag_search_keyword_cap(self):
        # many exact matches: at most RAG_KW_MAX keyword-only hits follow the vector hits
        self._rag_pipe_setup()
        orth = self._v4(0.0, 1.0, 0.0, 0.0)
        self._rag_seed("viele.txt", [(None, "Antastzyklus %d." % i, orth)
                                     for i in range(L.RAG_KW_MAX + 2)], owner_chat="c1")
        docs = L.rag_scope_docs("admin")
        hits = self._rag_kw_search("Antastzyklus?", docs)
        self.assertEqual(len(hits), L.RAG_KW_MAX)
        self.assertTrue(all("Antastzyklus" in h["text"] for h in hits))

    def test_rag_context_block_format(self):
        # source line (Thema-Ordner oder Bibliothek, Dokument, Seite), ehrlicher Marker, Cap
        hits = [{"text": "Inhalt Alpha.", "page": 7, "doc_name": "Buch.pdf",
                 "folder": "Rezepte", "kind": "library", "score": 0.9, "doc_id": 1},
                {"text": "Zweiter.", "page": None, "doc_name": "n.txt",
                 "folder": "", "kind": "library", "score": 0.5, "doc_id": 2}]
        block = L._rag_context_block("Was steht drin?", hits)
        self.assertIn("Wissens-Treffer aus der lokalen Bibliothek zur Frage: Was steht drin?",
                      block)
        self.assertIn("1. [Thema: Rezepte] Buch.pdf, Seite 7:", block)
        self.assertIn("Inhalt Alpha.", block)
        self.assertIn("2. [Bibliothek] n.txt:", block)     # kein Ordner, keine Seite
        self.assertIn("[Nur diese Auszuege stehen im Kontext", block)
        # the cap holds even with huge chunks
        big = [{"text": "x" * 9000, "page": None, "doc_name": "g.pdf", "folder": "",
                "kind": "library", "score": 0.9, "doc_id": 3}]
        self.assertLessEqual(len(L._rag_context_block("Frage", big)), L.RAG_BLOCK_MAX)

    # ---- slice T6: rename/delete propagation + title uniqueness ----

    def _rag_t6_setup(self):
        """Temp RAG DB/folder + temp CHAT_DIR for rename/delete tests; restores on cleanup."""
        tmpdir = tempfile.mkdtemp(prefix="locaidash-rag-t6-", dir=str(TMP))
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        for attr, val in (("RAG_DB", Path(tmpdir) / "rag.sqlite3"),
                          ("RAG_DIR", Path(tmpdir) / "rag"),
                          ("RAG_LIB_DIR", Path(tmpdir) / "rag" / "bibliothek"),
                          ("CHAT_DIR", Path(tmpdir) / "chats")):
            self.addCleanup(setattr, L, attr, getattr(L, attr))
            setattr(L, attr, val)
        L.CHAT_DIR.mkdir(parents=True, exist_ok=True)
        L.rag_db_init()
        return tmpdir

    def _rag_t6_libdoc(self, name, content=b"x", folder=""):
        """One file in the shared library (Weg B) + its DB row. Returns the doc id."""
        base = L.RAG_LIB_DIR.joinpath(*folder.split("/")) if folder else L.RAG_LIB_DIR
        base.mkdir(parents=True, exist_ok=True)
        (base / name).write_bytes(content)
        conn = L.rag_db_conn()
        try:
            cur = conn.execute("INSERT INTO documents (name, path, kind, folder)"
                               " VALUES (?, ?, 'library', ?)",
                               (name, str(base / name), folder))
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def test_chat_rename_duplicate_blocked(self):
        # plan T6: duplicate titles blocked - case-insensitive, exact after strip;
        # the chat's own title never counts
        self._rag_t6_setup()
        a = L.chat_new("Rezepte", "frage")
        b = L.chat_new("Andere Sache", "frage")
        with self.assertRaises(L.ChatTitleTaken):
            L.chat_rename(b["id"], "  rezepte  ")
        with self.assertRaises(L.ChatTitleTaken):
            L.chat_rename(b["id"], "Rezepte")
        # own title (even re-typed with different spacing) is fine
        self.assertEqual(L.chat_rename(a["id"], "Rezepte")["title"], "Rezepte")
        # a free title goes through
        c = L.chat_rename(b["id"], "Neuer Titel")
        self.assertEqual(c["title"], "Neuer Titel")
        self.assertEqual(L.chat_load(b["id"])["title"], "Neuer Titel")

    def test_chat_rename_keeps_rag_folder(self):
        # Weg B (18.12.): die Bibliothek haengt an keinem Chat - ein Umbenennen laesst
        # Dateien und DB-Zeile in Ruhe, es gibt keinen Ordner mehr mitzuumbenennen.
        self._rag_t6_setup()
        cid = L.chat_new("Alt", "frage")["id"]
        doc_id = self._rag_t6_libdoc("buch.pdf", b"%PDF-1.4 fake", folder="Notizen")
        before = L.rag_doc_status(doc_id)
        out = L.chat_rename(cid, "Neu")
        self.assertEqual(out["title"], "Neu")
        after = L.rag_doc_status(doc_id)
        self.assertEqual(after["path"], before["path"])
        self.assertEqual(after["folder"], "Notizen")
        self.assertTrue((L.RAG_LIB_DIR / "Notizen" / "buch.pdf").is_file())

    def test_chat_rename_without_documents_is_noop(self):
        # no documents -> no folder to move, the rename still works
        self._rag_t6_setup()
        cid = L.chat_new("Ohne Doks", "frage")["id"]
        out = L.chat_rename(cid, "Mit Titel")
        self.assertEqual(out["title"], "Mit Titel")
        self.assertFalse((L.RAG_DIR / "chats").exists())              # nothing was created

    def test_chat_auto_title_collision_time_suffix(self):
        # plan T6: auto titles never block - a title another chat owns gets a time appended
        self._rag_t6_setup()
        a = L.chat_new("Rezepte", "frage")
        b = L.chat_new("", "")                                         # title-less until first answer
        self.assertFalse(b.get("title"))
        t = L.chat_auto_title(b["id"], "Was kocht man heute?", "Rezepte")
        self.assertRegex(t, r"^Rezepte \d{2}\.\d{2}\.\d{4} \d{2}:\d{2}$")
        # free suggestion passes through unchanged; question fallback too
        self.assertEqual(L.chat_auto_title(b["id"], "frage", "Freier Titel"), "Freier Titel")
        self.assertEqual(L.chat_auto_title(b["id"], "Eine sehr lange Frage?" * 8, None),
                         ("Eine sehr lange Frage?" * 8)[:60])
        # after storing the collision title, it counts for everyone but its own chat
        b["title"] = t
        L.chat_save(b)
        self.assertTrue(L.chat_title_taken(t, a["id"]))
        self.assertFalse(L.chat_title_taken(t, b["id"]))   # own title never counts

    def test_chat_delete_keeps_library(self):
        # Weg B (18.12.): das Loeschen eines Chats beruehrt die gemeinsame Bibliothek NIE -
        # Dateien und Zeilen bleiben; der Rest (zweiter Chat, Bibliothek) ist unangetastet.
        self._rag_t6_setup()
        a = L.chat_new("A", "frage")
        b = L.chat_new("B", "frage")
        doc_id = self._rag_t6_libdoc("buch.pdf", b"%PDF-1.4")
        conn = L.rag_db_conn()
        try:
            conn.execute("INSERT INTO chunks (doc_id, page, ordinal, text, vec)"
                         " VALUES (?, 1, 0, 'x', x'00000000')", (doc_id,))
            conn.commit()
        finally:
            conn.close()
        self.assertTrue(L.chat_delete(a["id"]))
        # chat gone, library untouched: file, row and chunks remain
        self.assertIsNone(L.chat_load(a["id"]))
        self.assertTrue((L.RAG_LIB_DIR / "buch.pdf").is_file())
        conn = L.rag_db_conn()
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0], 1)
        finally:
            conn.close()
        # chat B untouched; deleting a chat without library entries still works
        self.assertIsNotNone(L.chat_load(b["id"]))
        self.assertTrue(L.chat_delete(b["id"]))
        self.assertFalse(L.chat_delete("gibts_nicht_2026-12-16_20-00"))


class ManageHttp(unittest.TestCase):
    """Verwaltung + Hintergrund (18.12., Punkte 1 und 4): Bibliotheks-Dokumente löschen/
    umbenennen (Admin; Familie 403), /api/chat/bg und /api/chat/stop, und der
    Hintergrund-Lauf gegen einen echten (lokalen) Fake-Engine: ein verschwundener
    Admin-Client rechnet weiter und speichert, ein Familien-Lauf bricht ab, ein
    Stopp verwirft. Offline, Temp-DB + Temp-CHAT_DIR."""

    @classmethod
    def setUpClass(cls):
        cls._nets = list(L.ALLOWED_NETS)
        L.ALLOWED_NETS.append(__import__("ipaddress").ip_network("192.168.0.0/16"))
        cls._own = L.own_ips
        L.own_ips = lambda: {"192.168.1.10"}

        class H(L.Handler):
            def client_ip(self):
                return (self.headers.get("X-Test-Client-IP") or super().client_ip()).strip()

        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        cls.srv.daemon_threads = True
        cls.port = cls.srv.server_address[1]
        cls.th = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.th.start()
        cls.host = f"127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        L.ALLOWED_NETS[:] = cls._nets
        L.own_ips = cls._own

    def setUp(self):
        L.SESSIONS.clear()
        L.devices_save({"devices": []})
        self._tmp = tempfile.mkdtemp(prefix="locaidash-mgmt-", dir=str(TMP))
        self._saved = (L.RAG_DB, L.RAG_DIR, L.CHAT_DIR, L.CHAT_BG_JOB,
                       L.CHAT_RUN, L.chat_engine_pick, L.chat_title_suggest,
                       L.PROMPTS_FILE, L.CHAT_SETTINGS_FILE)
        L.RAG_DB = Path(self._tmp) / "rag.sqlite3"
        L.RAG_DIR = Path(self._tmp) / "rag"
        L.CHAT_DIR = Path(self._tmp) / "chats"
        L.CHAT_DIR.mkdir(parents=True, exist_ok=True)
        L.PROMPTS_FILE = Path(self._tmp) / "prompts.json"   # Autocomplete: per-test collection
        L.CHAT_SETTINGS_FILE = Path(self._tmp) / "chat-settings.json"
        L.rag_db_init()
        L.CHAT_BG_JOB = None
        with L.CHAT_RUN_LOCK:
            L.CHAT_RUN = None
        self._saved_enq = L.rag_index_enqueue
        L.rag_index_enqueue = lambda doc_id: None

    def tearDown(self):
        L.rag_index_enqueue = self._saved_enq
        (L.RAG_DB, L.RAG_DIR, L.CHAT_DIR) = self._saved[:3]
        L.CHAT_BG_JOB = self._saved[3]
        with L.CHAT_RUN_LOCK:
            L.CHAT_RUN = self._saved[4]
        L.chat_engine_pick, L.chat_title_suggest = self._saved[5], self._saved[6]
        L.PROMPTS_FILE = self._saved[7]
        L.CHAT_SETTINGS_FILE = self._saved[8]
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _dev(self, role, label, ip="192.168.1.20", chat=False):
        tok = secrets.token_urlsafe(32)
        dev_id = secrets.token_hex(6)
        store = L.devices_load()
        store["devices"].append(
            {"id": dev_id, "label": label, "hash": L._sha(tok),
             "created": "x", "created_ip": ip, "last_seen": "", "last_seen_ts": 0,
             "last_ip": ip, "role": role, "chat": chat})
        L.devices_save(store)
        sess, s = L.session_new(False, dev_id)
        return tok, sess, s

    def _req(self, method, path, body=None, headers=None, ip="192.168.1.20"):
        h = {"Host": self.host, "X-Test-Client-IP": ip}
        h.update(headers or {})
        c = HTTPConnection("127.0.0.1", self.port, timeout=20)
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    def _hdr(self, sess, s, tok=None):
        h = {"Content-Type": "application/octet-stream", "X-CSRF-Token": s["csrf"],
             "Origin": f"http://{self.host}"}
        h["Cookie"] = (f"aib_device={tok}; " if tok else "") + f"aib_session={sess}"
        return h

    def _post_json(self, path, obj, sess, s, tok=None, ip="192.168.1.20"):
        h = self._hdr(sess, s, tok)
        h["Content-Type"] = "application/json"
        return self._req("POST", path, json.dumps(obj), h, ip=ip)

    def _stop_current(self, sess, s, tok=None):
        """Stop the currently registered run by its unambiguous id."""
        with L.CHAT_RUN_LOCK:
            run = L.CHAT_RUN
            run_id = (run or {}).get("run_id") or "no-active-run"
        return self._post_json("/api/chat/stop", {"run_id": run_id}, sess, s, tok)

    # ---- Punkt 4: Bibliotheks-Verwaltung ----

    def _doc(self, name, folder_name="", content=b"x"):
        """One file under RAG_DIR (optionally in a subfolder) + its DB row."""
        folder = L.RAG_DIR / folder_name if folder_name else L.RAG_DIR
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(content)
        conn = L.rag_db_conn()
        try:
            cur = conn.execute("INSERT INTO documents (name, path, kind)"
                               " VALUES (?, ?, 'collection')", (name, str(folder / name)))
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def test_rag_doc_delete_admin_ok_family_403(self):
        did = self._doc("Handbuch.pdf", "ordner")
        conn = L.rag_db_conn()
        try:
            conn.execute("INSERT INTO chunks (doc_id, page, ordinal, text, vec)"
                         " VALUES (?, 1, 0, 'x', x'00000000')", (did,))
            conn.commit()
        finally:
            conn.close()
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")
        tok_f, sess_f, s_f = self._dev("family", "Phone")
        # family: 403, nothing changes
        st, data = self._post_json("/api/rag/docs/delete", {"doc": did}, sess_f, s_f, tok_f)
        self.assertEqual(st, 403, data)
        # admin: row + chunks (cascade) + file gone, the empty folder goes too
        st, data = self._post_json("/api/rag/docs/delete", {"doc": did}, sess_a, s_a, tok_a)
        self.assertEqual(st, 200, data)
        self.assertTrue(json.loads(data)["ok"])
        conn = L.rag_db_conn()
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0], 0)
        finally:
            conn.close()
        self.assertFalse((L.RAG_DIR / "ordner" / "Handbuch.pdf").exists())
        self.assertFalse((L.RAG_DIR / "ordner").exists())
        # unknown id and missing doc field both map to not_found (404), wie bei den Sammlungen
        st, data = self._post_json("/api/rag/docs/delete", {"doc": 999}, sess_a, s_a, tok_a)
        self.assertEqual(st, 404, data)
        st, data = self._post_json("/api/rag/docs/delete", {}, sess_a, s_a, tok_a)
        self.assertEqual(st, 404, data)
        self.assertEqual(json.loads(data)["code"], "not_found")

    def test_rag_doc_rename_admin_ok_family_403(self):
        did = self._doc("Alt.pdf")
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")
        tok_f, sess_f, s_f = self._dev("family", "Phone")
        st, data = self._post_json("/api/rag/docs/rename", {"doc": did, "name": ""},
                                   sess_a, s_a, tok_a)
        self.assertEqual(st, 400, data)
        self.assertEqual(json.loads(data)["code"], "empty_name")
        st, data = self._post_json("/api/rag/docs/rename", {"doc": did, "name": "Neu.pdf"},
                                   sess_f, s_f, tok_f)
        self.assertEqual(st, 403, data)
        st, data = self._post_json("/api/rag/docs/rename", {"doc": did, "name": "Neu.pdf"},
                                   sess_a, s_a, tok_a)
        self.assertEqual(st, 200, data)
        j = json.loads(data)
        self.assertTrue(j["ok"])
        self.assertEqual(j["name"], "Neu.pdf")
        conn = L.rag_db_conn()
        try:
            row = conn.execute("SELECT name FROM documents WHERE id=?", (did,)).fetchone()
            self.assertEqual(row["name"], "Neu.pdf")
        finally:
            conn.close()
        # the file on disk keeps its old name (only the display name changes)
        self.assertTrue((L.RAG_DIR / "Alt.pdf").is_file())
        st, data = self._post_json("/api/rag/docs/rename", {"doc": 999, "name": "X"},
                                   sess_a, s_a, tok_a)
        self.assertEqual(st, 404, data)

    # ---- Autocomplete: Prompt-Sammlung (18.12.) ----

    def test_prompts_get_admin_ok_family_403(self):
        L.prompts_add("Was ist Standby?")
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin", chat=True)
        tok_f, sess_f, s_f = self._dev("family", "Phone", chat=True)
        st, data = self._req("GET", "/api/chat/prompts", None, self._hdr(sess_a, s_a, tok_a))
        self.assertEqual(st, 200, data)
        j = json.loads(data)
        self.assertTrue(j["ok"])
        self.assertEqual([e["text"] for e in j["entries"]], ["Was ist Standby?"])
        st, data = self._req("GET", "/api/chat/prompts", None, self._hdr(sess_f, s_f, tok_f))
        self.assertEqual(st, 403, data)

    def test_prompts_crud_admin_ok_family_403(self):
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin", chat=True)
        tok_f, sess_f, s_f = self._dev("family", "Phone", chat=True)
        # save: admin ok (dedup + count), family 403, empty 400
        st, data = self._post_json("/api/chat/prompts-save", {"text": "  Frage A  "}, sess_a, s_a, tok_a)
        self.assertEqual(st, 200, data)
        e = json.loads(data)["entry"]
        self.assertEqual(e["text"], "Frage A")
        st, data = self._post_json("/api/chat/prompts-save", {"text": "Frage A"}, sess_a, s_a, tok_a)
        self.assertEqual(st, 200, data)
        self.assertEqual(json.loads(data)["entry"]["count"], 2)   # no duplicate, count bumped
        st, data = self._post_json("/api/chat/prompts-save", {"text": "Frage A"}, sess_f, s_f, tok_f)
        self.assertEqual(st, 403, data)
        st, data = self._post_json("/api/chat/prompts-save", {"text": "   "}, sess_a, s_a, tok_a)
        self.assertEqual(st, 400, data)
        self.assertEqual(len(L.prompts_load()), 1)
        # use: bump the count, unknown id 404
        st, data = self._post_json("/api/chat/prompts-use", {"id": e["id"]}, sess_a, s_a, tok_a)
        self.assertEqual(st, 200, data)
        self.assertEqual(json.loads(data)["entry"]["count"], 3)
        st, data = self._post_json("/api/chat/prompts-use", {"id": "ne"}, sess_a, s_a, tok_a)
        self.assertEqual(st, 404, data)
        # update: admin ok, unknown id 404
        st, data = self._post_json("/api/chat/prompts-update", {"id": e["id"], "text": "Neu"},
                                   sess_a, s_a, tok_a)
        self.assertEqual(st, 200, data)
        self.assertEqual(json.loads(data)["entry"]["text"], "Neu")
        st, data = self._post_json("/api/chat/prompts-update", {"id": "ne", "text": "X"},
                                   sess_a, s_a, tok_a)
        self.assertEqual(st, 404, data)
        # delete: admin ok once, unknown id 404
        st, data = self._post_json("/api/chat/prompts-delete", {"id": e["id"]}, sess_a, s_a, tok_a)
        self.assertEqual(st, 200, data)
        self.assertEqual(L.prompts_load(), [])
        st, data = self._post_json("/api/chat/prompts-delete", {"id": e["id"]}, sess_a, s_a, tok_a)
        self.assertEqual(st, 404, data)
        # family: every write is 403 (their collection lives in localStorage)
        st, data = self._post_json("/api/chat/prompts-use", {"id": e["id"]}, sess_f, s_f, tok_f)
        self.assertEqual(st, 403, data)

    # ---- Autocomplete Stufe 2: Fragen-Index ueber alle Chats (18.12.) ----

    def test_ac_questions_admin_ok_family_403(self):
        d = L.CHAT_DIR / "test_2026-12-18_20-00"
        d.mkdir(parents=True, exist_ok=True)
        (d / "chat.json").write_text(json.dumps(
            {"id": "test_2026-12-18_20-00",
             "messages": [{"role": "user", "content": "Was ist Standby?"},
                          {"role": "user", "content": "Was ist Standby?"},
                          {"role": "assistant", "content": "Was ist Standby?"}]},
            ensure_ascii=False), encoding="utf-8")
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin", chat=True)
        tok_f, sess_f, s_f = self._dev("family", "Phone", chat=True)
        st, data = self._req("GET", "/api/chat/ac-questions", None, self._hdr(sess_a, s_a, tok_a))
        self.assertEqual(st, 200, data)
        j = json.loads(data)
        self.assertTrue(j["ok"])
        self.assertEqual(j["items"], [{"text": "Was ist Standby?", "count": 2}])
        st, data = self._req("GET", "/api/chat/ac-questions", None, self._hdr(sess_f, s_f, tok_f))
        self.assertEqual(st, 403, data)

    # ---- Punkt 1: Hintergrund-Antworten ----

    def _fake_engine(self, chunks, pause=0.05, gate_after=99):
        """OpenAI-kompatibler SSE-Server. Ab Chunk index `gate_after` wartet er auf
        das Gate (der Test kann so den Client verschwunden lassen, bevor der Lauf
        weitergeht). `disconnects` zählt Write-Fehler; `closed_by_server` wird nach
        [DONE] gesetzt, wenn die Verbindung vom Gegenüber (locAIdash-Worker) schon
        beendet/abgebrochen ist - ein letztes Send kann auf Windows noch "ok"
        wirken, der geschlossene Socket zeigt sich aber beim empfangen."""
        eng = {"gate": threading.Event(), "disconnects": 0, "requests": 0,
               "closed_by_server": False}

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                eng["requests"] += 1
                n = int(self.headers.get("Content-Length") or 0)
                if n:
                    self.rfile.read(n)     # Request-Body verwerfen, sonst steht er im recv weg
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                try:
                    for i, ch in enumerate(chunks):
                        if i == gate_after:
                            eng["gate"].wait(10)
                        self.wfile.write(b"data: " + json.dumps(
                            {"choices": [{"delta": {"content": ch}}]}).encode("utf-8") + b"\n\n")
                        self.wfile.flush()
                        time.sleep(pause)
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                except Exception:
                    eng["disconnects"] += 1
                    return
                try:
                    self.connection.settimeout(3)
                    data = self.connection.recv(1)
                    eng["closed_by_server"] = data == b""     # FIN: der Worker hat geschlossen
                except TimeoutError:
                    pass                                      # Verbindung noch offen
                except OSError:
                    eng["closed_by_server"] = True            # RST: Gegenüber ist weg

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        def _stop():
            srv.shutdown()        # erst serve_forever beenden, dann den Socket schliessen
            srv.server_close()
        self.addCleanup(_stop)
        return eng, f"http://127.0.0.1:{srv.server_address[1]}"

    def _engine_mock(self, base):
        self.addCleanup(setattr, L, "chat_engine_pick", L.chat_engine_pick)
        L.chat_engine_pick = lambda: ("Strata", base, "m1", {})
        self.addCleanup(setattr, L, "chat_title_suggest", L.chat_title_suggest)
        L.chat_title_suggest = lambda *a, **k: "Testthema"

    def _send_sse(self, body, tok, sess, s):
        """POST /api/chat/send; liest Frames bis das erste Token kommt (oder Ende)."""
        c = HTTPConnection("127.0.0.1", self.port, timeout=20)
        h = self._hdr(sess, s, tok)
        h["Content-Type"] = "application/json"
        h["X-Test-Client-IP"] = "192.168.1.20"   # Geraete-Sessions sind non-local
        c.request("POST", "/api/chat/send", json.dumps(body), h)
        r = c.getresponse()
        buf = b""
        while b'"type": "token"' not in buf:
            part = r.read1(300)
            if not part:
                break
            buf += part
        return c, buf

    def _post_disconnected(self, body, tok, sess, s):
        """POST while send_sse_start is patched to fail before any response."""
        c = HTTPConnection("127.0.0.1", self.port, timeout=20)
        h = self._hdr(sess, s, tok)
        h["Content-Type"] = "application/json"
        h["X-Test-Client-IP"] = "192.168.1.20"
        c.request("POST", "/api/chat/send", json.dumps(body), h)
        try:
            c.getresponse()
        except (ConnectionError, HTTPException):
            pass
        else:
            self.fail("Der SSE-Startfehler hat keine geschlossene Verbindung ergeben")
        finally:
            c.close()

    def _job(self):
        with L.CHAT_BG_LOCK:
            return dict(L.CHAT_BG_JOB) if L.CHAT_BG_JOB else None

    def _job_settled(self, timeout=10.0):
        end = time.time() + timeout
        while time.time() < end:
            j = self._job()
            if j and j["status"] != "running":
                return j
            time.sleep(0.1)
        return self._job()

    def test_chat_bg_admin_only(self):
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")
        tok_f, sess_f, s_f = self._dev("family", "Phone")
        st, data = self._req("GET", "/api/chat/bg", headers=self._hdr(sess_a, s_a, tok_a))
        self.assertEqual(st, 200, data)
        self.assertIsNone(json.loads(data)["job"])
        L.CHAT_BG_JOB = {"chat_id": "c1", "question": "frage", "status": "running",
                         "started": 1.0, "finished": None, "tokens": None,
                         "finish": None, "error": None}
        st, data = self._req("GET", "/api/chat/bg", headers=self._hdr(sess_a, s_a, tok_a))
        self.assertEqual(st, 200, data)
        j = json.loads(data)["job"]
        self.assertEqual(j["chat_id"], "c1")
        self.assertEqual(j["status"], "running")
        st, data = self._req("GET", "/api/chat/bg", headers=self._hdr(sess_f, s_f, tok_f))
        self.assertEqual(st, 403, data)

    def test_chat_access_global_lock_and_reenable(self):
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin", chat=True)
        tok_f, sess_f, s_f = self._dev("family", "Phone", chat=True)
        chat = L.chat_new("Unverändert", "Frage")
        chat_file = L.CHAT_DIR / chat["id"] / "chat.json"
        original_chat = chat_file.read_bytes()
        event = threading.Event()
        run = {"event": event, "owner": s_a["device"], "role": "admin", "active": True}
        with L.CHAT_RUN_LOCK:
            L.CHAT_RUN = run

        st, data = self._post_json("/api/chat/access", {"chat_off": True}, sess_a, s_a, tok_a)
        self.assertEqual(st, 200, data)
        self.assertEqual(json.loads(data)["stopped"], 1)
        self.assertTrue(event.is_set())
        self.assertEqual(chat_file.read_bytes(), original_chat)  # locking never changes history

        st, data = self._req("GET", "/api/chats", headers=self._hdr(sess_a, s_a, tok_a))
        self.assertEqual(st, 403, data)
        self.assertEqual(json.loads(data)["code"], "chat_disabled")
        # The access endpoint remains available to an admin while the global lock is on.
        st, data = self._req("GET", "/api/chat/access", headers=self._hdr(sess_a, s_a, tok_a))
        self.assertEqual(st, 200, data)
        st, data = self._req("GET", "/api/chat/access", headers=self._hdr(sess_f, s_f, tok_f))
        self.assertEqual(st, 403, data)
        st, data = self._post_json("/api/chat/access", {"chat_off": False}, sess_a, s_a, tok_a)
        self.assertEqual(st, 200, data)
        st, data = self._req("GET", "/api/chats", headers=self._hdr(sess_a, s_a, tok_a))
        self.assertEqual(st, 200, data)
        self.assertEqual(chat_file.read_bytes(), original_chat)

    def test_family_access_switch_keeps_admin_chat_api(self):
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin", chat=True)
        tok_f, sess_f, s_f = self._dev("family", "Phone", chat=True)
        st, data = self._post_json("/api/chat/access", {"family_chat_off": True}, sess_a, s_a, tok_a)
        self.assertEqual(st, 200, data)
        # An empty web-search request is rejected before any external service is called.
        st, data = self._post_json("/api/chat/websearch", {}, sess_f, s_f, tok_f)
        self.assertEqual(st, 403, data)
        self.assertEqual(json.loads(data)["code"], "chat_disabled")
        st, data = self._post_json("/api/chat/websearch", {}, sess_a, s_a, tok_a)
        self.assertEqual(st, 400, data)              # admin chat API remains available
        st, data = self._post_json("/api/chat/access", {"family_chat_off": False}, sess_a, s_a, tok_a)
        self.assertEqual(st, 200, data)
        st, data = self._post_json("/api/chat/websearch", {}, sess_f, s_f, tok_f)
        self.assertEqual(st, 400, data)              # device chat permission still applies

    def test_device_role_change_and_revoke_stop_only_their_own_run(self):
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")
        tok_b, sess_b, s_b = self._dev("admin", "PC-Admin-2")

        class Response:
            closed = False

            def close(self):
                self.closed = True

        event = threading.Event()
        response = Response()
        run = {"event": event, "owner": s_a["device"], "role": "admin",
               "active": True, "run_id": "role-run", "response": response}
        with L.CHAT_RUN_LOCK:
            L.CHAT_RUN = run
        self.assertTrue(L.device_set_role(s_a["device"], "family"))
        self.assertTrue(event.is_set())
        self.assertTrue(response.closed)

        # Ein Rollenwechsel an einem anderen Geraet beendet dessen Lauf nicht.
        other_event = threading.Event()
        other_run = {"event": other_event, "owner": s_b["device"], "role": "admin",
                     "active": True, "run_id": "other-run"}
        with L.CHAT_RUN_LOCK:
            L.CHAT_RUN = other_run
        self.assertTrue(L.device_set_role(s_a["device"], "admin"))
        self.assertFalse(other_event.is_set())

        # Der Entzug beendet den Lauf des entfernten Geraets und schliesst dessen
        # Modellantwort. Die lokale Admin-Lauf-ID wird nie als Geraete-ID matched.
        revoke_event = threading.Event()
        revoke_response = Response()
        revoke_run = {"event": revoke_event, "owner": s_a["device"], "role": "admin",
                      "active": True, "run_id": "revoke-run", "response": revoke_response}
        with L.CHAT_RUN_LOCK:
            L.CHAT_RUN = revoke_run
        self.assertTrue(L.device_revoke(s_a["device"]))
        self.assertTrue(revoke_event.is_set())
        self.assertTrue(revoke_response.closed)
        self.assertNotIn(sess_a, L.SESSIONS)

        local_event = threading.Event()
        local_run = {"event": local_event, "owner": "local", "role": "admin",
                     "active": True, "run_id": "local-run"}
        with L.CHAT_RUN_LOCK:
            L.CHAT_RUN = local_run
        self.assertTrue(L.device_revoke(s_b["device"]))
        self.assertFalse(local_event.is_set())

    def test_sse_heartbeat_stops_before_done_and_stays_stopped(self):
        handler = object.__new__(L.Handler)
        handler.wfile = io.BytesIO()
        handler._sse_lock = threading.Lock()
        handler._sse_beat_stop = threading.Event()
        handler._sse_beat_stop.set()

        # done darf trotz gestopptem Herzschlag geschrieben werden. Ein spaeter
        # wartender Herzschlag darf danach keinen Frame mehr schreiben.
        handler.sse({"type": "done"})
        handler.sse({"type": "beat"})
        data = handler.wfile.getvalue().decode("utf-8")
        self.assertIn('"type": "done"', data)
        self.assertNotIn('"type": "beat"', data)

    def test_chat_stop_requires_own_running_run(self):
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin", chat=True)
        tok_b, sess_b, s_b = self._dev("admin", "PC-Admin-2")
        tok_f, sess_f, s_f = self._dev("family", "Phone", chat=False)

        # Ein leerer Stopp ist auch ohne laufenden Lauf ein Fehler, nicht ein
        # stillschweigend erlaubter Wildcard-Stopp.
        st, data = self._post_json("/api/chat/stop", {}, sess_a, s_a, tok_a)
        self.assertEqual(st, 400, data)
        self.assertEqual(json.loads(data)["code"], "run_id_required")
        st, data = self._post_json("/api/chat/stop", {}, sess_f, s_f, tok_f)
        self.assertEqual(st, 400, data)
        self.assertEqual(json.loads(data)["code"], "run_id_required")

        event = threading.Event()
        run = {"event": event, "owner": s_a["device"], "role": "admin",
               "active": True, "run_id": "test-run"}
        with L.CHAT_RUN_LOCK:
            L.CHAT_RUN = run

        st, data = self._post_json("/api/chat/stop", {}, sess_a, s_a, tok_a)
        self.assertEqual(st, 400, data)
        self.assertEqual(json.loads(data)["code"], "run_id_required")
        self.assertFalse(event.is_set())

        for tok, sess, s in ((tok_b, sess_b, s_b), (tok_f, sess_f, s_f)):
            st, data = self._stop_current(sess, s, tok)
            self.assertEqual(st, 403, data)
            self.assertEqual(json.loads(data)["code"], "chat_not_owner")
            self.assertFalse(event.is_set())

        # Ein Rollenwechsel während des Admin-Laufs nimmt dem Besitzer nicht
        # stillschweigend die Stopp-Berechtigung.
        store = L.devices_load()
        for dev in store["devices"]:
            if dev["id"] == s_a["device"]:
                dev["role"] = "family"
                dev.pop("chat", None)       # neu angelegtes Admin-Geraet hat kein Chat-Feld
        L.devices_save(store)
        st, data = self._stop_current(sess_a, s_a, tok_a)
        self.assertEqual(st, 403, data)
        self.assertEqual(json.loads(data)["code"], "chat_not_owner")
        self.assertFalse(event.is_set())

        for dev in store["devices"]:
            if dev["id"] == s_a["device"]:
                dev["role"] = "admin"
        L.devices_save(store)
        st, data = self._stop_current(sess_a, s_a, tok_a)
        self.assertEqual(st, 200, data)
        self.assertTrue(event.is_set())

        with L.CHAT_RUN_LOCK:
            run["active"] = False
            L.CHAT_RUN = None
        st, data = self._stop_current(sess_a, s_a, tok_a)
        self.assertEqual(st, 409, data)
        self.assertEqual(json.loads(data)["code"], "no_running_chat")

    def test_chat_stop_without_chat_permission_does_not_set_event(self):
        tok, sess, s = self._dev("family", "Phone", chat=False)
        event = threading.Event()
        run = {"event": event, "owner": s["device"], "role": "family",
               "active": True, "run_id": "test-run"}
        with L.CHAT_RUN_LOCK:
            L.CHAT_RUN = run

        st, data = self._stop_current(sess, s, tok)
        self.assertEqual(st, 403, data)
        self.assertEqual(json.loads(data)["code"], "chat_disabled")
        self.assertFalse(event.is_set())

    def test_chat_stop_closes_active_model_response(self):
        tok, sess, s = self._dev("admin", "PC-Admin")
        event = threading.Event()

        class Response:
            closed = False

            def close(self):
                self.closed = True

        response = Response()
        run = {"event": event, "owner": s["device"], "role": "admin", "active": True,
               "run_id": "test-run", "response": response}
        with L.CHAT_RUN_LOCK:
            L.CHAT_RUN = run

        st, data = self._stop_current(sess, s, tok)
        self.assertEqual(st, 200, data)
        self.assertTrue(event.is_set())
        self.assertTrue(response.closed)

    def test_stop_before_final_save_prevents_write(self):
        chat = {"id": "stop_before_final_save", "title": "T", "messages": []}
        event = threading.Event()
        run = {"event": event, "owner": "local", "role": "admin",
               "active": True, "run_id": "local-run"}
        with L.CHAT_RUN_LOCK:
            L.CHAT_RUN = run

        self.assertIsNone(L.chat_stop_request({"local": True}, run_id="local-run"))
        self.assertTrue(event.is_set())
        writes = []
        self.addCleanup(setattr, L, "chat_save", L.chat_save)
        L.chat_save = writes.append

        saved = L._chat_save_run(chat, run, lambda: event.is_set())
        self.assertFalse(saved)
        self.assertEqual(writes, [])

    def test_final_summary_save_finishes_before_stop(self):
        chat = L.chat_new("Summary race", "frage")
        chat["messages"] = [
            {"role": "user" if i % 2 == 0 else "assistant", "content": f"frage {i}"}
            for i in range(L.CHAT_KEEP_RECENT + 2)
        ]
        event = threading.Event()
        run = {"event": event, "owner": "local", "role": "admin",
               "active": True, "run_id": "local-run"}
        with L.CHAT_RUN_LOCK:
            L.CHAT_RUN = run

        entered = threading.Event()
        release = threading.Event()
        stop_started = threading.Event()
        stop_done = threading.Event()
        self.addCleanup(release.set)
        original_save = L.chat_save
        self.addCleanup(setattr, L, "chat_save", original_save)

        def blocked_save(c):
            entered.set()
            if not release.wait(10):
                raise TimeoutError("chat_save wurde nicht freigegeben")
            original_save(c)

        L.chat_save = blocked_save
        applied = []

        def apply():
            applied.append(L.chat_apply_summary(
                chat, "KURZZUSAMMENFASSUNG", run=run,
                stop_check=lambda: event.is_set()))

        save_thread = threading.Thread(target=apply, daemon=True)
        save_thread.start()
        self.assertTrue(entered.wait(5), "Das Zusammenfassungsspeichern wurde nicht erreicht")

        stop_result = []

        def stop():
            stop_started.set()
            stop_result.append(L.chat_stop_request({"local": True}, run_id="local-run"))
            stop_done.set()

        stop_thread = threading.Thread(target=stop, daemon=True)
        stop_thread.start()
        self.assertTrue(stop_started.wait(5))
        self.assertFalse(stop_done.wait(0.1),
                         "Der Stopp darf nicht während des Schreibens abschliessen")
        release.set()
        save_thread.join(10)
        stop_thread.join(10)
        self.assertFalse(save_thread.is_alive())
        self.assertFalse(stop_thread.is_alive())
        self.assertEqual(applied, [True])
        self.assertEqual(stop_result, ["no_running_chat"])
        self.assertFalse(event.is_set())
        stored = L.chat_load(chat["id"])
        self.assertTrue(stored["messages"][0]["marker"])

    def test_stop_during_web_judge_prevents_following_steps(self):
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        later_calls = []
        eng, base = self._fake_engine(["Unexpected "], pause=0.01)
        self._engine_mock(base)
        self.addCleanup(setattr, L, "chat_search_judge", L.chat_search_judge)
        self.addCleanup(setattr, L, "chat_search_rounds", L.chat_search_rounds)

        def judge(*args, **kwargs):
            entered.set()
            release.wait(10)
            return False

        def rounds(*args, **kwargs):
            later_calls.append("rounds")
            return [], None, []

        L.chat_search_judge = judge
        L.chat_search_rounds = rounds
        chat = L.chat_new("Stop preprocessing", "frage")
        L.chat_save(chat)
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")

        def run():
            c = HTTPConnection("127.0.0.1", self.port, timeout=20)
            h = self._hdr(sess_a, s_a, tok_a)
            h["Content-Type"] = "application/json"
            h["X-Test-Client-IP"] = "192.168.1.20"
            c.request("POST", "/api/chat/send", json.dumps(
                {"chat_id": chat["id"], "message": "Hi", "web_search": True, "rag": False}), h)
            c.getresponse().read()
            c.close()

        t = threading.Thread(target=run, daemon=True)
        t.start()
        self.assertTrue(entered.wait(5), "Die Websuche-Vorabfrage wurde nicht erreicht")
        try:
            st, data = self._stop_current(sess_a, s_a, tok_a)
            self.assertEqual(st, 200, data)
        finally:
            release.set()
        t.join(10)
        self.assertFalse(t.is_alive())
        job = self._job_settled()
        self.assertEqual(job["status"], "stopped", job)
        self.assertEqual(later_calls, [])
        self.assertEqual(eng["requests"], 0)
        self.assertEqual(L.chat_load(chat["id"])["messages"], [])

    def test_stop_during_web_judge_model_call_closes_response(self):
        self.addCleanup(setattr, L.urllib.request, "urlopen", L.urllib.request.urlopen)
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)

        class BlockingResponse:
            def __init__(self):
                self.closed = threading.Event()

            def read(self):
                entered.set()
                while not self.closed.wait(0.05):
                    if release.is_set():
                        return b'{"choices":[{"message":{"content":"NO"}}]}'
                raise OSError("closed")

            def close(self):
                self.closed.set()

        response = BlockingResponse()
        self.addCleanup(response.close)
        L.urllib.request.urlopen = lambda *args, **kwargs: response
        eng, base = self._fake_engine(["Unexpected "], pause=0.01)
        self._engine_mock(base)
        chat = L.chat_new("Stop judge model call", "frage")
        L.chat_save(chat)
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")
        finished = threading.Event()

        def run():
            try:
                c = HTTPConnection("127.0.0.1", self.port, timeout=20)
                h = self._hdr(sess_a, s_a, tok_a)
                h["Content-Type"] = "application/json"
                h["X-Test-Client-IP"] = "192.168.1.20"
                c.request("POST", "/api/chat/send", json.dumps(
                    {"chat_id": chat["id"], "message": "Hi", "web_search": True, "rag": False}), h)
                c.getresponse().read()
                c.close()
            finally:
                finished.set()

        t = threading.Thread(target=run, daemon=True)
        t.start()
        self.assertTrue(entered.wait(5), "Der Modell-Hilfsaufruf wurde nicht erreicht")
        st = data = None
        try:
            st, data = self._stop_current(sess_a, s_a, tok_a)
            self.assertEqual(st, 200, data)
            self.assertTrue(finished.wait(5),
                            "Der Lauf wartet noch auf den blockierten Hilfsaufruf")
        finally:
            release.set()
            response.close()
            t.join(10)
        self.assertFalse(t.is_alive())
        job = self._job_settled()
        self.assertEqual(job["status"], "stopped", job)
        self.assertEqual(eng["requests"], 0)
        self.assertEqual(L.chat_load(chat["id"])["messages"], [])

    def test_stop_during_title_model_call_discards_answer(self):
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        eng, base = self._fake_engine(["Antwort"], pause=0.01)
        self._engine_mock(base)
        chat = L.chat_new("Stop title", "frage")
        chat["title"] = ""
        L.chat_save(chat)
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")
        finished = threading.Event()

        def title(text, base, model, headers, *, run, stop_check):
            entered.set()
            while not stop_check():
                if release.wait(0.05):
                    break
            return "Zu spaet"

        L.chat_title_suggest = title

        def run_request():
            try:
                c = HTTPConnection("127.0.0.1", self.port, timeout=20)
                h = self._hdr(sess_a, s_a, tok_a)
                h["Content-Type"] = "application/json"
                h["X-Test-Client-IP"] = "192.168.1.20"
                c.request("POST", "/api/chat/send", json.dumps(
                    {"chat_id": chat["id"], "message": "Hi", "rag": False}), h)
                c.getresponse().read()
                c.close()
            finally:
                finished.set()

        t = threading.Thread(target=run_request, daemon=True)
        t.start()
        self.assertTrue(entered.wait(5), "Der Titelaufruf wurde nicht erreicht")
        try:
            st, data = self._stop_current(sess_a, s_a, tok_a)
            self.assertEqual(st, 200, data)
            self.assertTrue(finished.wait(5),
                            "Der Lauf wartet nach dem Stopp noch auf den Titelaufruf")
        finally:
            release.set()
            t.join(10)
        self.assertFalse(t.is_alive())
        job = self._job_settled()
        self.assertEqual(job["status"], "stopped", job)
        stored = L.chat_load(chat["id"])
        self.assertEqual(stored["messages"], [])
        self.assertEqual(stored["title"], "")

    def test_stop_during_document_extract_prevents_model_start(self):
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        eng, base = self._fake_engine(["Unexpected "], pause=0.01)
        self._engine_mock(base)
        self.addCleanup(setattr, L, "chat_doc_extract", L.chat_doc_extract)

        def extract(*args, **kwargs):
            entered.set()
            release.wait(10)
            return "Hallo", None

        L.chat_doc_extract = extract
        chat = L.chat_new("Stop document", "frage")
        L.chat_save(chat)
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")

        def run():
            c = HTTPConnection("127.0.0.1", self.port, timeout=20)
            h = self._hdr(sess_a, s_a, tok_a)
            h["Content-Type"] = "application/json"
            h["X-Test-Client-IP"] = "192.168.1.20"
            c.request("POST", "/api/chat/send", json.dumps(
                {"chat_id": chat["id"], "message": "Hi", "rag": False,
                 "doc": {"name": "note.txt",
                         "data": base64.b64encode(b"Hallo").decode()}}), h)
            c.getresponse().read()
            c.close()

        t = threading.Thread(target=run, daemon=True)
        t.start()
        self.assertTrue(entered.wait(5), "Die Dokumentvorverarbeitung wurde nicht erreicht")
        st = data = None
        try:
            st, data = self._stop_current(sess_a, s_a, tok_a)
        finally:
            release.set()
        t.join(10)
        self.assertFalse(t.is_alive())
        self.assertEqual(st, 200, data)
        job = self._job_settled()
        self.assertEqual(job["status"], "stopped", job)
        self.assertEqual(eng["requests"], 0)
        self.assertEqual(L.chat_load(chat["id"])["messages"], [])

    def test_stop_during_library_search_prevents_model_start(self):
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        eng, base = self._fake_engine(["Unexpected "], pause=0.01)
        self._engine_mock(base)
        self.addCleanup(setattr, L, "RAG_ON", L.RAG_ON)
        L.RAG_ON = True
        self.addCleanup(setattr, L, "rag_helper_ready", L.rag_helper_ready)
        self.addCleanup(setattr, L, "rag_scope_docs", L.rag_scope_docs)
        self.addCleanup(setattr, L, "rag_search", L.rag_search)

        def search(*args, **kwargs):
            entered.set()
            release.wait(10)
            return []

        L.rag_helper_ready = lambda: True
        L.rag_scope_docs = lambda role: []
        L.rag_search = search
        chat = L.chat_new("Stop library", "frage")
        L.chat_save(chat)
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")

        def run():
            c = HTTPConnection("127.0.0.1", self.port, timeout=20)
            h = self._hdr(sess_a, s_a, tok_a)
            h["Content-Type"] = "application/json"
            h["X-Test-Client-IP"] = "192.168.1.20"
            c.request("POST", "/api/chat/send", json.dumps(
                {"chat_id": chat["id"], "message": "Hi", "rag": True}), h)
            c.getresponse().read()
            c.close()

        t = threading.Thread(target=run, daemon=True)
        t.start()
        self.assertTrue(entered.wait(5), "Die Bibliothekssuche wurde nicht erreicht")
        st = data = None
        try:
            st, data = self._stop_current(sess_a, s_a, tok_a)
        finally:
            release.set()
        t.join(10)
        self.assertFalse(t.is_alive())
        self.assertEqual(st, 200, data)
        job = self._job_settled()
        self.assertEqual(job["status"], "stopped", job)
        self.assertEqual(eng["requests"], 0)
        self.assertEqual(L.chat_load(chat["id"])["messages"], [])

    def test_stop_during_engine_pick_prevents_model_start(self):
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        eng, base = self._fake_engine(["Unexpected "], pause=0.01)
        self._engine_mock(base)
        self.addCleanup(setattr, L, "chat_engine_pick", L.chat_engine_pick)

        def pick():
            entered.set()
            release.wait(10)
            return "Strata", base, "m1", {}

        L.chat_engine_pick = pick
        chat = L.chat_new("Stop engine pick", "frage")
        L.chat_save(chat)
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")

        def run():
            c = HTTPConnection("127.0.0.1", self.port, timeout=20)
            h = self._hdr(sess_a, s_a, tok_a)
            h["Content-Type"] = "application/json"
            h["X-Test-Client-IP"] = "192.168.1.20"
            c.request("POST", "/api/chat/send", json.dumps(
                {"chat_id": chat["id"], "message": "Hi", "rag": False}), h)
            c.getresponse().read()
            c.close()

        t = threading.Thread(target=run, daemon=True)
        t.start()
        self.assertTrue(entered.wait(5), "Die Modellauswahl wurde nicht erreicht")
        st = data = None
        try:
            st, data = self._stop_current(sess_a, s_a, tok_a)
        finally:
            release.set()
        t.join(10)
        self.assertFalse(t.is_alive())
        self.assertEqual(st, 200, data)
        job = self._job_settled()
        self.assertEqual(job["status"], "stopped", job)
        self.assertEqual(eng["requests"], 0)
        self.assertEqual(L.chat_load(chat["id"])["messages"], [])
        with L.CHAT_RUN_LOCK:
            self.assertIsNone(L.CHAT_RUN)
        self.assertTrue(L.CHAT_LOCK.acquire(blocking=False))
        L.CHAT_LOCK.release()

    def test_stop_during_model_open_finishes_before_response(self):
        entered = threading.Event()
        release = threading.Event()
        finished = threading.Event()
        self.addCleanup(release.set)

        class Response:
            def __init__(self):
                self.closed = threading.Event()

            def close(self):
                self.closed.set()

        response = Response()
        self.addCleanup(setattr, L.urllib.request, "urlopen", L.urllib.request.urlopen)

        def open_response(*args, **kwargs):
            entered.set()
            release.wait(10)
            return response

        L.urllib.request.urlopen = open_response
        self._engine_mock("http://model.test")
        chat = L.chat_new("Stop model open", "frage")
        L.chat_save(chat)
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")

        def run():
            try:
                c = HTTPConnection("127.0.0.1", self.port, timeout=20)
                h = self._hdr(sess_a, s_a, tok_a)
                h["Content-Type"] = "application/json"
                h["X-Test-Client-IP"] = "192.168.1.20"
                c.request("POST", "/api/chat/send", json.dumps(
                    {"chat_id": chat["id"], "message": "Hi", "rag": False}), h)
                c.getresponse().read()
                c.close()
            finally:
                finished.set()

        t = threading.Thread(target=run, daemon=True)
        t.start()
        self.assertTrue(entered.wait(5), "Das Warten auf die Modellantwort wurde nicht erreicht")
        st = data = None
        finished_before_release = False
        try:
            st, data = self._stop_current(sess_a, s_a, tok_a)
            self.assertEqual(st, 200, data)
            finished_before_release = finished.wait(3)
        finally:
            release.set()
            t.join(10)
        self.assertTrue(finished_before_release,
                        "Der Lauf wartet noch auf die blockierte Modellantwort")
        self.assertFalse(t.is_alive())
        self.assertTrue(response.closed.wait(5), "Die spaete Antwort wurde nicht geschlossen")
        job = self._job_settled()
        self.assertEqual(job["status"], "stopped", job)
        self.assertEqual(L.chat_load(chat["id"])["messages"], [])

    def test_model_open_error_releases_run_and_lock(self):
        self.addCleanup(setattr, L.urllib.request, "urlopen", L.urllib.request.urlopen)

        def open_response(*args, **kwargs):
            raise OSError("offline")

        L.urllib.request.urlopen = open_response
        self._engine_mock("http://model.test")
        chat = L.chat_new("Open error", "frage")
        L.chat_save(chat)
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")

        st, data = self._post_json("/api/chat/send",
                                   {"chat_id": chat["id"], "message": "Hi", "rag": False},
                                   sess_a, s_a, tok_a)
        self.assertEqual(st, 200, data)
        self.assertIn(b'"type": "error"', data)
        self.assertIn(b"OSError", data)
        job = self._job_settled()
        self.assertEqual(job["status"], "error", job)
        self.assertEqual(job["error"], "OSError", job)
        self.assertEqual(L.chat_load(chat["id"])["messages"], [])
        with L.CHAT_RUN_LOCK:
            self.assertIsNone(L.CHAT_RUN)
        self.assertTrue(L.CHAT_LOCK.acquire(blocking=False))
        L.CHAT_LOCK.release()

    def test_preprocessing_error_releases_run_and_lock(self):
        def release_test_lock():
            if L.CHAT_LOCK.locked():
                L.CHAT_LOCK.release()

        self.addCleanup(release_test_lock)
        self.addCleanup(setattr, L, "_chat_doc_search", L._chat_doc_search)

        def fail_search(*args):
            raise RuntimeError("kaputt")

        L._chat_doc_search = fail_search
        self._engine_mock("http://model.test")
        chat = L.chat_new("Preprocessing error", "frage")
        L.chat_save(chat)
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")
        doc = {"name": "note.txt", "data": base64.b64encode(b"Hallo").decode()}

        st, data = self._post_json("/api/chat/send",
                                   {"chat_id": chat["id"], "message": "Hi", "rag": False,
                                    "doc": doc}, sess_a, s_a, tok_a)
        self.assertEqual(st, 500, data)
        self.assertEqual(json.loads(data)["code"], "chat_error")
        self.assertIsNone(self._job())
        self.assertEqual(L.chat_load(chat["id"])["messages"], [])
        with L.CHAT_RUN_LOCK:
            self.assertIsNone(L.CHAT_RUN)
        self.assertTrue(L.CHAT_LOCK.acquire(blocking=False))
        L.CHAT_LOCK.release()

    def test_worker_start_error_releases_run_lock_and_finishes_job(self):
        def release_test_lock():
            if L.CHAT_LOCK.locked():
                L.CHAT_LOCK.release()

        self.addCleanup(release_test_lock)
        real_thread = L.threading.Thread
        self.addCleanup(setattr, L.threading, "Thread", real_thread)

        def thread_factory(*args, **kwargs):
            if kwargs.get("name") == "chat-run":
                raise RuntimeError("start")
            return real_thread(*args, **kwargs)

        L.threading.Thread = thread_factory
        self._engine_mock("http://model.test")
        chat = L.chat_new("Worker start error", "frage")
        L.chat_save(chat)
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")

        st, data = self._post_json("/api/chat/send",
                                   {"chat_id": chat["id"], "message": "Hi", "rag": False},
                                   sess_a, s_a, tok_a)
        self.assertEqual(st, 500, data)
        job = self._job()
        self.assertEqual(job["status"], "error", job)
        self.assertEqual(job["error"], "thread_start", job)
        self.assertIsNotNone(job["finished"], job)
        self.assertEqual(L.chat_load(chat["id"])["messages"], [])
        with L.CHAT_RUN_LOCK:
            self.assertIsNone(L.CHAT_RUN)
        self.assertTrue(L.CHAT_LOCK.acquire(blocking=False))
        L.CHAT_LOCK.release()

    def test_admin_run_survives_vanished_client(self):
        # Kern von Punkt 1: der Admin-Client verschwindet mitten im Lauf - der Worker
        # rechnet zu Ende und speichert, der Job ist ueber /api/chat/bg findbar.
        eng, base = self._fake_engine(["Alpha ", "Beta ", "Gamma"], pause=0.05, gate_after=1)
        self._engine_mock(base)
        chat = L.chat_new("BG Test", "frage")
        chat["title"] = ""        # ohne Titel: der Lauf soll den Modell-Vorschlag setzen
        L.chat_save(chat)
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")
        c, buf = self._send_sse({"chat_id": chat["id"], "message": "Hi"}, tok_a, sess_a, s_a)
        self.assertIn(b'"type": "token"', buf)          # die Antwort hatte schon gestartet
        c.close()                                        # der Client verschwindet
        eng["gate"].set()                                # der Engine geht es weiter
        job = self._job_settled()
        self.assertIsNotNone(job)
        self.assertEqual(job["status"], "done", job)    # Admin: der Lauf ueberlebt
        self.assertEqual(job["tokens"], 3)
        stored = L.chat_load(chat["id"])                 # ... und speichert die Antwort
        self.assertEqual([m["role"] for m in stored["messages"]], ["user", "assistant"])
        self.assertEqual(stored["messages"][1]["content"], "Alpha Beta Gamma")
        self.assertEqual(stored["title"], "Testthema")

    def test_family_run_aborts_with_client(self):
        # Familie speichert nichts serverseitig: verschwundener Client => Abbruch.
        # Der Worker muss die Upstream-Verbindung selbst beenden - das zeigt die
        # Engine daran, dass sie nach [DONE] eine geschlossene Verbindung sieht.
        eng, base = self._fake_engine(["Aa ", "Bb ", "Cc ", "Dd "], pause=0.15)
        self._engine_mock(base)
        tok_f, sess_f, s_f = self._dev("family", "Phone", chat=True)
        c, buf = self._send_sse({"messages": [], "message": "Hi"}, tok_f, sess_f, s_f)
        self.assertIn(b'"type": "token"', buf)
        c.close()
        end = time.time() + 8
        while time.time() < end and not eng["closed_by_server"]:
            time.sleep(0.1)
        self.assertTrue(eng["closed_by_server"],
                        "Familie-Lauf: der Worker muss die Upstream-Verbindung beenden")
        self.assertIsNone(self._job())                   # Familie: kein Hintergrund-Job

    def test_family_detach_closes_blocked_model_response(self):
        self.addCleanup(setattr, L.urllib.request, "urlopen", L.urllib.request.urlopen)
        self.addCleanup(setattr, L, "CHAT_BEAT_SECONDS", L.CHAT_BEAT_SECONDS)
        L.CHAT_BEAT_SECONDS = 0.05

        class BlockingResponse:
            def __init__(self):
                self.closed = threading.Event()
                self.release = threading.Event()
                self.waiting = threading.Event()
                self.first = True

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.close()

            def close(self):
                self.closed.set()

            def __iter__(self):
                return self

            def __next__(self):
                if self.first:
                    self.first = False
                    return b'data: {"choices": [{"delta": {"content": "Aa "}}]}\n\n'
                self.waiting.set()
                while not self.closed.is_set():
                    if self.release.wait(0.05):
                        raise StopIteration
                raise OSError("closed")

        response = BlockingResponse()
        self.addCleanup(response.release.set)
        L.urllib.request.urlopen = lambda *args, **kwargs: response
        self._engine_mock("http://model.test")
        tok_f, sess_f, s_f = self._dev("family", "Phone", chat=True)

        c, buf = self._send_sse({"messages": [], "message": "Hi"}, tok_f, sess_f, s_f)
        self.assertIn(b'"type": "token"', buf)
        self.assertTrue(response.waiting.wait(5), "Der Stream wurde nicht blockiert")
        c.close()
        self.assertTrue(response.closed.wait(5),
                        "Familie-Detach muss die blockierte Antwort schliessen")
        response.release.set()
        end = time.time() + 5
        while time.time() < end:
            with L.CHAT_RUN_LOCK:
                active = L.CHAT_RUN is not None
            if not active:
                break
            time.sleep(0.05)
        self.assertFalse(active, "Der Familien-Lauf wurde nicht beendet")

    def test_sse_start_error_family_detach_closes_response(self):
        self.addCleanup(setattr, L.urllib.request, "urlopen", L.urllib.request.urlopen)
        self.addCleanup(setattr, L.Handler, "send_sse_start", L.Handler.send_sse_start)

        class BlockingResponse:
            def __init__(self):
                self.first = True
                self.closed = threading.Event()
                self.waiting = threading.Event()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.close()

            def close(self):
                self.closed.set()

            def __iter__(self):
                return self

            def __next__(self):
                if self.first:
                    self.first = False
                    return b'data: {"choices": [{"delta": {"content": "Aa "}}]}\n\n'
                self.waiting.set()
                while not self.closed.wait(0.05):
                    pass
                raise OSError("closed")

        response = BlockingResponse()
        self.addCleanup(response.closed.set)
        L.urllib.request.urlopen = lambda *args, **kwargs: response
        self._engine_mock("http://model.test")
        tok_f, sess_f, s_f = self._dev("family", "Phone", chat=True)

        def fail_start(handler):
            response.waiting.wait(5)
            raise OSError("sse start")

        L.Handler.send_sse_start = fail_start
        self._post_disconnected({"messages": [], "message": "Hi"}, tok_f, sess_f, s_f)
        self.assertTrue(response.waiting.is_set(), "Der Modell-Stream wurde nicht blockiert")
        self.assertTrue(response.closed.wait(5),
                        "Familie-Detach muss die blockierte Antwort auch beim SSE-Startfehler schliessen")
        end = time.time() + 5
        active = True
        while time.time() < end:
            with L.CHAT_RUN_LOCK:
                active = L.CHAT_RUN is not None
            if not active:
                break
            time.sleep(0.05)
        self.assertFalse(active, "Der Familien-Lauf wurde nicht beendet")
        self.assertIsNone(self._job())

    def test_sse_start_error_admin_continues_in_background(self):
        _eng, base = self._fake_engine(["Alpha ", "Beta"], pause=0.01)
        self._engine_mock(base)
        chat = L.chat_new("SSE start error", "frage")
        L.chat_save(chat)
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")
        self.addCleanup(setattr, L.Handler, "send_sse_start", L.Handler.send_sse_start)

        def fail_start(handler):
            raise OSError("sse start")

        L.Handler.send_sse_start = fail_start
        self._post_disconnected({"chat_id": chat["id"], "message": "Hi"}, tok_a, sess_a, s_a)
        job = self._job_settled()
        self.assertIsNotNone(job)
        self.assertEqual(job["status"], "done", job)
        self.assertEqual(job["tokens"], 2, job)
        stored = L.chat_load(chat["id"])
        self.assertEqual([m["role"] for m in stored["messages"]], ["user", "assistant"])
        self.assertEqual(stored["messages"][1]["content"], "Alpha Beta")

    def test_stop_discards_the_run(self):
        # Echter Stopp (/api/chat/stop): der Lauf verwirft die Antwort, es wird
        # nichts gespeichert - wie vor Punkt 1, nur dass der Stopp jetzt serverseitig
        # markiert wird statt nur ueber den Abbruch des Clients zu laufen.
        eng, base = self._fake_engine(["Aa ", "Bb ", "Cc ", "Dd ", "Ee "], pause=0.3)
        self._engine_mock(base)
        chat = L.chat_new("Stop Test", "frage")
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")

        def run():
            c = HTTPConnection("127.0.0.1", self.port, timeout=20)
            h = self._hdr(sess_a, s_a, tok_a)
            h["Content-Type"] = "application/json"
            h["X-Test-Client-IP"] = "192.168.1.20"   # Geraete-Sessions sind non-local
            c.request("POST", "/api/chat/send",
                      json.dumps({"chat_id": chat["id"], "message": "Hi"}), h)
            c.getresponse().read()          # liest den Stream bis zum Ende
            c.close()

        t = threading.Thread(target=run, daemon=True)
        t.start()
        time.sleep(0.4)                     # der Lauf hat gestartet (Stop leer geloescht)
        st, data = self._stop_current(sess_a, s_a, tok_a)
        self.assertEqual(st, 200, data)
        job = self._job_settled()
        self.assertEqual(job["status"], "stopped", job)
        t.join(10)
        stored = L.chat_load(chat["id"])    # ein gestoppter Lauf speichert nichts
        self.assertEqual(stored["messages"], [])

        # Nach dem Ende ist kein Stopp mehr aktiv; der nächste Lauf bekommt
        # ein eigenes, zunächst ungesetztens Ereignis.
        st, data = self._stop_current(sess_a, s_a, tok_a)
        self.assertEqual(st, 409, data)
        self.assertEqual(json.loads(data)["code"], "no_running_chat")
        _next_eng, next_base = self._fake_engine(["Neu "], pause=0.01)
        self._engine_mock(next_base)
        next_chat = L.chat_new("Next Run", "frage")

        def run_next():
            c = HTTPConnection("127.0.0.1", self.port, timeout=20)
            h = self._hdr(sess_a, s_a, tok_a)
            h["Content-Type"] = "application/json"
            h["X-Test-Client-IP"] = "192.168.1.20"
            c.request("POST", "/api/chat/send",
                      json.dumps({"chat_id": next_chat["id"], "message": "Hi"}), h)
            c.getresponse().read()
            c.close()

        t_next = threading.Thread(target=run_next, daemon=True)
        t_next.start()
        end = time.time() + 10
        while time.time() < end:
            current = self._job()
            if current and current.get("chat_id") == next_chat["id"]:
                break
            time.sleep(0.05)
        next_job = self._job_settled()
        self.assertEqual(next_job["chat_id"], next_chat["id"])
        self.assertEqual(next_job["status"], "done", next_job)
        t_next.join(10)
        next_stored = L.chat_load(next_chat["id"])
        self.assertEqual(next_stored["messages"][-1]["content"], "Neu ")

    def test_chat_stop_with_run_id_rejects_stale_stop(self):
        tok, sess, s = self._dev("admin", "PC-Admin")
        event = threading.Event()
        run = {"event": event, "owner": s["device"], "role": "admin",
               "active": True, "run_id": "neu"}
        with L.CHAT_RUN_LOCK:
            L.CHAT_RUN = run

        st, data = self._post_json("/api/chat/stop", {"run_id": "alt"}, sess, s, tok)
        self.assertEqual(st, 409, data)
        self.assertEqual(json.loads(data)["code"], "stale_run")
        self.assertFalse(event.is_set())

        st, data = self._post_json("/api/chat/stop", {"run_id": "neu"}, sess, s, tok)
        self.assertEqual(st, 200, data)
        self.assertTrue(event.is_set())

    def test_chat_doc_extract_stop_skips_ocr_fallback(self):
        saved_pdf, saved_ocr = L._pdf_text, L._chat_scan_ocr
        self.addCleanup(setattr, L, "_pdf_text", saved_pdf)
        self.addCleanup(setattr, L, "_chat_scan_ocr", saved_ocr)
        stopped = threading.Event()
        ocr_calls = []
        payload = base64.b64encode(b"pdf").decode()

        def pdf_stop(raw):
            stopped.set()
            return ""

        L._pdf_text = pdf_stop
        L._chat_scan_ocr = lambda raw: ocr_calls.append("ocr") or "Text"
        text, err = L.chat_doc_extract("scan.pdf", payload, stop_check=stopped.is_set)
        self.assertEqual((text, err), ("", None))
        self.assertEqual(ocr_calls, [])

        # Auch ein Stopp waehrend OCR verwirft das spaete Ergebnis.
        stopped.clear()
        L._pdf_text = lambda raw: ""

        def ocr_stop(raw):
            ocr_calls.append("ocr")
            stopped.set()
            return "Text"

        L._chat_scan_ocr = ocr_stop
        text, err = L.chat_doc_extract("scan.pdf", payload, stop_check=stopped.is_set)
        self.assertEqual((text, err), ("", None))
        self.assertEqual(ocr_calls, ["ocr"])

    def test_chat_websearch_stop_skips_fallback(self):
        saved_search = L._searxng_search
        self.addCleanup(setattr, L, "_searxng_search", saved_search)
        stopped = threading.Event()
        calls = []

        def search(q, extra):
            calls.append(extra)
            stopped.set()
            return [], None

        L._searxng_search = search
        hits, _err = L.chat_websearch("heute", stop_check=stopped.is_set)
        self.assertEqual(hits, [])
        self.assertEqual(len(calls), 1)

    def test_rag_search_stop_skips_vector_read(self):
        saved_ready, saved_run = L.rag_helper_ready, L.rag_helper_run
        saved_read = L.rag_read_vecs
        self.addCleanup(setattr, L, "rag_helper_ready", saved_ready)
        self.addCleanup(setattr, L, "rag_helper_run", saved_run)
        self.addCleanup(setattr, L, "rag_read_vecs", saved_read)
        stopped = threading.Event()
        reads = []
        L.rag_helper_ready = lambda: True

        def run(_args):
            stopped.set()
            return {"ok": True}

        L.rag_helper_run = run
        L.rag_read_vecs = lambda path: reads.append(path) or (0, [])
        docs = [{"id": 1, "name": "d.txt"}]
        self.assertEqual(L.rag_search("frage", docs, stop_check=stopped.is_set), [])
        self.assertEqual(reads, [])

    def test_final_save_error_is_reported(self):
        _eng, base = self._fake_engine(["Antwort"], pause=0.01)
        self._engine_mock(base)
        chat = L.chat_new("Save error", "frage")
        L.chat_save(chat)
        tok, sess, s = self._dev("admin", "PC-Admin")
        original_save = L.chat_save
        self.addCleanup(setattr, L, "chat_save", original_save)

        def fail_save(_chat):
            raise OSError("save failed")

        L.chat_save = fail_save
        st, data = self._post_json("/api/chat/send",
                                   {"chat_id": chat["id"], "message": "Hi", "rag": False},
                                   sess, s, tok)
        self.assertEqual(st, 200, data)
        self.assertIn(b'"type": "error"', data)
        self.assertIn(b"OSError", data)
        self.assertNotIn(b'"type": "done"', data)
        job = self._job_settled()
        self.assertEqual(job["status"], "error", job)
        self.assertEqual(job["error"], "OSError", job)
        self.assertEqual(L.chat_load(chat["id"])["messages"], [])
        with L.CHAT_RUN_LOCK:
            self.assertIsNone(L.CHAT_RUN)
        self.assertTrue(L.CHAT_LOCK.acquire(blocking=False))
        L.CHAT_LOCK.release()

    def test_early_chat_validation_releases_run_lock(self):
        tok, sess, s = self._dev("admin", "PC-Admin")
        st, data = self._post_json("/api/chat/send", {"message": ""}, sess, s, tok)
        self.assertEqual(st, 400, data)
        self.assertIsNone(self._job())
        with L.CHAT_RUN_LOCK:
            self.assertIsNone(L.CHAT_RUN)
        self.assertTrue(L.CHAT_LOCK.acquire(blocking=False))
        L.CHAT_LOCK.release()

    def test_chat_stop_normalizes_long_run_id_like_send(self):
        tok, sess, s = self._dev("admin", "PC-Admin")
        original = "x" * 140
        normalized = original[:128]
        self.assertEqual(L._chat_normalize_run_id("  " + original + "  "), normalized)
        event = threading.Event()
        run = {"event": event, "owner": s["device"], "role": "admin",
               "active": True, "run_id": normalized}
        with L.CHAT_RUN_LOCK:
            L.CHAT_RUN = run

        st, data = self._post_json("/api/chat/stop", {"run_id": original}, sess, s, tok)
        self.assertEqual(st, 200, data)
        self.assertTrue(event.is_set())

    def test_stop_after_last_check_without_save_discards_run(self):
        # Eine leere Admin-Antwort hat keinen Speicherblock. Der Test pausiert
        # gerade nach der letzten Stopp-Pruefung und vor dem finalen done.
        _eng, base = self._fake_engine([""], pause=0.01)
        self._engine_mock(base)
        chat = L.chat_new("Late stop without save", "frage")
        L.chat_save(chat)
        tok, sess, s = self._dev("admin", "PC-Admin")
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        original_speed = L._chat_speed
        self.addCleanup(setattr, L, "_chat_speed", original_speed)

        def blocked_speed(*args):
            entered.set()
            if not release.wait(10):
                raise TimeoutError("speed check was not released")
            return original_speed(*args)

        L._chat_speed = blocked_speed
        result = {}

        def run():
            c = HTTPConnection("127.0.0.1", self.port, timeout=20)
            try:
                h = self._hdr(sess, s, tok)
                h["Content-Type"] = "application/json"
                h["X-Test-Client-IP"] = "192.168.1.20"
                c.request("POST", "/api/chat/send", json.dumps(
                    {"chat_id": chat["id"], "message": "Hi", "rag": False}), h)
                response = c.getresponse()
                result["data"] = response.read()
            except Exception as e:
                result["error"] = e
            finally:
                c.close()

        t = threading.Thread(target=run, daemon=True)
        t.start()
        self.assertTrue(entered.wait(5), "Der finale Lauf wurde nicht pausiert")
        st, data = self._stop_current(sess, s, tok)
        self.assertEqual(st, 200, data)
        release.set()
        t.join(10)
        self.assertFalse(t.is_alive())
        self.assertNotIn("error", result)
        job = self._job_settled()
        self.assertEqual(job["status"], "stopped", job)
        self.assertNotIn(b'"type": "done"', result.get("data", b""))
        self.assertEqual(L.chat_load(chat["id"])["messages"], [])

    def test_summary_save_error_is_reported(self):
        _eng, base = self._fake_engine(["Antwort"], pause=0.01)
        self._engine_mock(base)
        chat = L.chat_new("Summary save error", "frage")
        chat["messages"] = [
            {"role": "user" if i % 2 == 0 else "assistant", "content": f"frage {i}"}
            for i in range(34)
        ]
        L.chat_save(chat)
        self.addCleanup(setattr, L, "chat_summarize", L.chat_summarize)
        self.addCleanup(setattr, L, "chat_apply_summary", L.chat_apply_summary)
        L.chat_summarize = lambda *a, **k: "ZUSAMMENFASSUNG"

        def fail_apply(*a, **k):
            raise OSError("summary save failed")

        L.chat_apply_summary = fail_apply
        tok, sess, s = self._dev("admin", "PC-Admin")
        st, data = self._post_json("/api/chat/send",
                                   {"chat_id": chat["id"], "message": "Hi", "rag": False},
                                   sess, s, tok)
        self.assertEqual(st, 200, data)
        self.assertIn(b'"type": "error"', data)
        self.assertIn(b"OSError", data)
        self.assertNotIn(b'"type": "done"', data)
        job = self._job_settled()
        self.assertEqual(job["status"], "error", job)
        self.assertEqual(job["error"], "OSError", job)
        self.assertEqual(len(L.chat_load(chat["id"])["messages"]), 34)
        self.assertTrue(L.CHAT_LOCK.acquire(blocking=False))
        L.CHAT_LOCK.release()


class RagHttp(unittest.TestCase):
    """RAG endpoints over in-process HTTP (plan slice T3, 16.12.): admin upload /
    collections / share, family gets 403, the size limit answers 413 BEFORE the body
    is read. Offline, temp database + temp RAG folder."""

    @classmethod
    def setUpClass(cls):
        cls._nets = list(L.ALLOWED_NETS)
        L.ALLOWED_NETS.append(__import__("ipaddress").ip_network("192.168.0.0/16"))
        cls._own = L.own_ips
        L.own_ips = lambda: {"192.168.1.10"}

        class H(L.Handler):
            def client_ip(self):
                return (self.headers.get("X-Test-Client-IP") or super().client_ip()).strip()

        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        cls.srv.daemon_threads = True
        cls.port = cls.srv.server_address[1]
        cls.th = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.th.start()
        cls.host = f"127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        L.ALLOWED_NETS[:] = cls._nets
        L.own_ips = cls._own

    def setUp(self):
        L.SESSIONS.clear()
        L.devices_save({"devices": []})
        self._tmp = tempfile.mkdtemp(prefix="locaidash-rag-http-", dir=str(TMP))
        self._saved = (L.RAG_ON, L.RAG_DB, L.RAG_DIR, L.RAG_LIB_DIR, L.RAG_MAX_UPLOAD_MB)
        L.RAG_ON = True
        L.RAG_DB = Path(self._tmp) / "rag.sqlite3"
        L.RAG_DIR = Path(self._tmp) / "rag"
        L.RAG_LIB_DIR = L.RAG_DIR / "bibliothek"      # Weg B: alles landet hier, nie echt
        L.rag_db_init()
        # the upload queues the doc for the index worker; here we record the enqueue
        # synchronously so the tests stay deterministic (the real enqueue -> worker path
        # is covered by test_rag_index_enqueue_starts_worker)
        self._indexed = []
        self._saved_enq = L.rag_index_enqueue
        L.rag_index_enqueue = lambda doc_id: self._indexed.append(int(doc_id))

    def tearDown(self):
        L.rag_index_enqueue = self._saved_enq
        (L.RAG_ON, L.RAG_DB, L.RAG_DIR, L.RAG_LIB_DIR, L.RAG_MAX_UPLOAD_MB) = self._saved
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _dev(self, role, label, ip="192.168.1.20"):
        tok = secrets.token_urlsafe(32)
        dev_id = secrets.token_hex(6)
        store = L.devices_load()          # append: setUp cleared the store already, but a
        store["devices"].append(          # test may create several devices (admin + family)
            {"id": dev_id, "label": label, "hash": L._sha(tok),
             "created": "x", "created_ip": ip, "last_seen": "", "last_seen_ts": 0,
             "last_ip": ip, "role": role})
        L.devices_save(store)
        sess, s = L.session_new(False, dev_id)
        return tok, sess, s

    def _req(self, method, path, body=None, headers=None, ip="127.0.0.1"):
        h = {"Host": self.host, "X-Test-Client-IP": ip}
        h.update(headers or {})
        c = HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    def _hdr(self, sess, s, tok=None):
        h = {"Content-Type": "application/octet-stream", "X-CSRF-Token": s["csrf"],
             "Origin": f"http://{self.host}"}
        h["Cookie"] = (f"aib_device={tok}; " if tok else "") + f"aib_session={sess}"
        return h

    def _post_json(self, path, obj, sess, s, tok=None, ip="127.0.0.1"):
        h = self._hdr(sess, s, tok)
        h["Content-Type"] = "application/json"
        return self._req("POST", path, json.dumps(obj), h, ip=ip)

    def test_upload_admin_ok_family_403(self):
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")
        tok_f, sess_f, s_f = self._dev("family", "Phone")
        q = "/api/rag/upload?name=Handbuch.pdf"
        st, data = self._req("POST", q, b"%PDF-1.4 testinhalt", self._hdr(sess_a, s_a, tok_a), ip="192.168.1.20")
        self.assertEqual(st, 200, data)
        j = json.loads(data)
        self.assertTrue(j["ok"], j)
        self.assertGreaterEqual(j["doc_id"], 1)
        # the DB row: queued, kind library, right size, not shared
        conn = L.rag_db_conn()
        try:
            row = conn.execute("SELECT * FROM documents WHERE id=?", (j["doc_id"],)).fetchone()
        finally:
            conn.close()
        self.assertEqual(row["name"], "Handbuch.pdf")
        self.assertEqual(row["kind"], "library")
        self.assertEqual(row["folder"], "")
        self.assertEqual(row["size"], len(b"%PDF-1.4 testinhalt"))
        self.assertEqual(row["status"], "queued")
        self.assertFalse(row["shared"])
        # the upload queued the doc for the index worker (stubbed in setUp)
        self.assertIn(j["doc_id"], self._indexed)
        # the file landed in the library root (Weg B: no chat target anymore)
        self.assertTrue(Path(row["path"]).is_file())
        self.assertEqual(Path(row["path"]).parent, L.RAG_LIB_DIR)
        # family is refused
        st, data = self._req("POST", q, b"x", self._hdr(sess_f, s_f, tok_f), ip="192.168.1.20")
        self.assertEqual(st, 403, data)

    def test_upload_folder(self):
        # Weg B (18.12.): der 'folder'-Parameter ist ein Themen-Unterordner der
        # Bibliothek; gleicher Name in einem anderen Unterordner bleibt unangetastet,
        # Schrott wird flach.
        sess_l, s_l = L.session_new(True, None)
        hdr = self._hdr(sess_l, s_l)
        base = L.RAG_LIB_DIR
        st, data = self._req("POST", "/api/rag/upload?name=1.pdf&folder=DOCPDF/HELP",
                             b"1", hdr)
        self.assertEqual(st, 200, data)
        doc = L.rag_doc_status(json.loads(data)["doc_id"])
        self.assertEqual(doc["folder"], "DOCPDF/HELP")
        self.assertEqual(Path(doc["path"]), base / "DOCPDF" / "HELP" / "1.pdf")
        self.assertTrue(Path(doc["path"]).is_file())
        self.assertIn(doc["id"], self._indexed)
        # gleicher Name, gleicher Unterordner -> _1; gleicher Name, anderer Unterordner -> sauber
        st, data = self._req("POST", "/api/rag/upload?name=1.pdf&folder=DOCPDF/HELP",
                             b"2", hdr)
        self.assertEqual(st, 200, data)
        doc2 = L.rag_doc_status(json.loads(data)["doc_id"])
        self.assertEqual(Path(doc2["path"]), base / "DOCPDF" / "HELP" / "1_1.pdf")
        st, data = self._req("POST", "/api/rag/upload?name=1.pdf&folder=Anders",
                             b"3", hdr)
        self.assertEqual(st, 200, data)
        doc3 = L.rag_doc_status(json.loads(data)["doc_id"])
        self.assertEqual(Path(doc3["path"]), base / "Anders" / "1.pdf")
        # Schrott-Pfad wird flach statt Fehler: '..' springt nicht heraus
        st, data = self._req("POST", "/api/rag/upload?name=f.txt&folder=../../etc",
                             b"x", hdr)
        self.assertEqual(st, 200, data)
        doc4 = L.rag_doc_status(json.loads(data)["doc_id"])
        self.assertEqual(doc4["folder"], "etc")
        self.assertEqual(Path(doc4["path"]), base / "etc" / "f.txt")
        # ohne folder -> Bibliothekswurzel
        st, data = self._req("POST", "/api/rag/upload?name=wurzel.txt", b"y", hdr)
        self.assertEqual(st, 200, data)
        doc5 = L.rag_doc_status(json.loads(data)["doc_id"])
        self.assertEqual(doc5["folder"], "")
        self.assertEqual(Path(doc5["path"]).parent, base)

    def test_upload_too_large_413_before_read(self):
        sess_l, s_l = L.session_new(True, None)
        L.RAG_MAX_UPLOAD_MB = 1                                   # limit = 1 MB here
        q = "/api/rag/upload?name=gross.pdf"
        try:
            st, data = self._req("POST", q, b"x" * (1024 * 1024 + 10), self._hdr(sess_l, s_l))
        except (ConnectionAbortedError, ConnectionResetError):
            # Windows may RST instead of delivering the 413 when the server closes with
            # the (unread) body still in flight. The abort proves the same thing the 413
            # proves: the server rejected before reading the body (plan T3).
            st, data = None, b""
        if st is not None:
            self.assertEqual(st, 413, data)
            self.assertEqual(json.loads(data)["code"], "too_large")
        self.assertEqual(L.rag_docs_list(), [])                   # nothing was stored
        # exactly at the limit the upload goes through
        st, data = self._req("POST", q, b"x" * (1024 * 1024), self._hdr(sess_l, s_l))
        self.assertEqual(st, 200, data)
        self.assertEqual(len(L.rag_docs_list()), 1)

    def test_upload_name_handling(self):
        sess_l, s_l = L.session_new(True, None)
        hdr = self._hdr(sess_l, s_l)
        # path parts are stripped from the name
        st, data = self._req("POST", "/api/rag/upload?name=..%2F..%2Fgefaehrlich.pdf",
                             b"data", hdr)
        self.assertEqual(st, 200, data)
        self.assertEqual(L.rag_doc_status(json.loads(data)["doc_id"])["name"], "gefaehrlich.pdf")
        # bad extension / empty name
        st, data = self._req("POST", "/api/rag/upload?name=x.exe", b"MZ", hdr)
        self.assertEqual((st, json.loads(data)["code"]), (400, "bad_ext"))
        st, data = self._req("POST", "/api/rag/upload?name=", b"x", hdr)
        self.assertEqual((st, json.loads(data)["code"]), (400, "bad_ext"))
        # htm/html sind jetzt erlaubt (Idee 24): der Upload geht durch
        st, data = self._req("POST", "/api/rag/upload?name=CNC_DE.htm",
                             b"<html><body>E100</body></html>", hdr)
        self.assertEqual(st, 200, data)
        self.assertEqual(L.rag_doc_status(json.loads(data)["doc_id"])["name"], "CNC_DE.htm")
        # empty body
        st, data = self._req("POST", "/api/rag/upload?name=d.txt", b"", hdr)
        self.assertEqual((st, json.loads(data)["code"]), (400, "empty_body"))
        # RAG off -> refused with a clear code
        L.RAG_ON = False
        st, data = self._req("POST", "/api/rag/upload?name=d.txt", b"x", hdr)
        self.assertEqual((st, json.loads(data)["code"]), (403, "rag_off"))

    def test_link_admin_ok_family_403(self):
        # Idee 24c + Weg B (18.12.): /api/rag/link laedt eine oeffentliche Seite und legt
        # sie als .html in die GEMEINSAME Bibliothek; 'folder' waehlt ein Thema.
        tok_a, sess_a, s_a = self._dev("admin", "PC-Admin")
        tok_f, sess_f, s_f = self._dev("family", "Phone")
        saved = L.rag_url_fetch
        L.rag_url_fetch = lambda url: b"<html><body>Tutorial</body></html>"
        try:
            st, data = self._post_json("/api/rag/link",
                                       {"url": "https://example.com/tut/schleifen",
                                        "folder": "Anleitungen"}, sess_a, s_a, tok_a,
                                       ip="192.168.1.20")
            self.assertEqual(st, 200, data)
            j = json.loads(data)
            self.assertTrue(j["ok"], j)
            doc = L.rag_doc_status(j["doc_id"])
            self.assertEqual(doc["name"], "schleifen.html")     # Name vom letzten Pfadteil
            self.assertEqual(doc["status"], "queued")
            self.assertEqual(doc["kind"], "library")
            self.assertEqual(doc["folder"], "Anleitungen")
            self.assertIn(j["doc_id"], self._indexed)           # Index-Worker angeworfen
            self.assertEqual(Path(doc["path"]),
                             L.RAG_LIB_DIR / "Anleitungen" / "schleifen.html")
            self.assertTrue(Path(doc["path"]).is_file())
            self.assertEqual(Path(doc["path"]).read_bytes(), b"<html><body>Tutorial</body></html>")
            # family is refused
            st, data = self._post_json("/api/rag/link",
                                       {"url": "https://example.com/x"},
                                       sess_f, s_f, tok_f, ip="192.168.1.20")
            self.assertEqual(st, 403, data)
        finally:
            L.rag_url_fetch = saved

    def test_link_bad_url_and_errors(self):
        sess_l, s_l = L.session_new(True, None)
        saved = L.rag_url_fetch
        L.rag_url_fetch = lambda url: b"<html>x</html>"
        try:
            # nicht oeffentlich / falsches Schema -> 400 bad_url (es wird nicht abgerufen)
            for bad in ("ftp://x.de/a", "http://127.0.0.1/x", "http://192.168.0.5/", ""):
                st, data = self._post_json("/api/rag/link", {"url": bad}, sess_l, s_l)
                self.assertEqual((st, json.loads(data)["code"]), (400, "bad_url"), (bad, data))
            # Abruf-Fehler -> 502, zu gross -> 413; nichts wird gespeichert
            def boom(url):
                raise L.RagHelperError("unreadable", "HTTP 500")
            L.rag_url_fetch = boom
            st, data = self._post_json("/api/rag/link",
                                       {"url": "https://example.com/a"}, sess_l, s_l)
            self.assertEqual((st, json.loads(data)["code"]), (502, "fetch_failed"))
            def toolarge(url):
                raise L.RagHelperError("too_large", "> 10 MB")
            L.rag_url_fetch = toolarge
            st, data = self._post_json("/api/rag/link",
                                       {"url": "https://example.com/a"}, sess_l, s_l)
            self.assertEqual((st, json.loads(data)["code"]), (413, "too_large"))
            self.assertEqual(L.rag_docs_list(), [])
        finally:
            L.rag_url_fetch = saved

    def test_topics_endpoint(self):
        # Weg B (18.12.): statt Sammlungen gibt es Themen - die direkten Unterordner der
        # Bibliothekswurzel. Die alten Sammlungs-Routen sind weg (404).
        sess_l, s_l = L.session_new(True, None)
        hdr = self._hdr(sess_l, s_l)
        st, data = self._req("GET", "/api/rag/topics", headers=hdr)
        self.assertEqual((st, json.loads(data)["topics"]), (200, []))    # noch keine Themen
        (L.RAG_LIB_DIR / "Zota").mkdir(parents=True)
        (L.RAG_LIB_DIR / "alpha").mkdir()
        st, data = self._req("GET", "/api/rag/topics", headers=hdr)
        self.assertEqual(json.loads(data)["topics"], ["alpha", "Zota"])
        # die Sammlungs-Routen gibt es nicht mehr
        st, _data = self._req("GET", "/api/rag/collections", headers=hdr)
        self.assertEqual(st, 404)
        st, _data = self._post_json("/api/rag/collections", {"name": "x"}, sess_l, s_l)
        self.assertEqual(st, 404)

    def test_scan_two_step(self):
        # Weg B (18.12.): der Scan-Knopf laeuft zweistufig. POST /api/rag/scan zaehlt
        # nur (neu/geaendert/unveraendert), POST /api/rag/scan-import uebernimmt: neue
        # Dateien immer, geaenderte nur wenn 'changed' nicht false ist; 'changed: false'
        # laesst sie als 'declined' zaehlen. Eine geaenderte Datei ueberschreibt ihre
        # Bibliothekskopie an ihrer Stelle (gleiche Zeile, gleicher Pfad).
        sess_l, s_l = L.session_new(True, None)
        src = Path(self._tmp) / "quelle"
        (src / "Unter").mkdir(parents=True)
        (src / "a.txt").write_text("AAAA", encoding="utf-8")
        (src / "b.txt").write_text("BB", encoding="utf-8")
        # Schritt 1: alles neu
        st, data = self._post_json("/api/rag/scan", {"path": str(src)}, sess_l, s_l)
        self.assertEqual(st, 200, data)
        j = json.loads(data)
        self.assertEqual((j["total"], j["new"], j["changed"], j["unchanged"]),
                         (2, 2, 0, 0))
        # Schritt 2: uebernehmen - neue Dateien landen mit ihrer Unterordner-Struktur
        st, data = self._post_json("/api/rag/scan-import", {"path": str(src)}, sess_l, s_l)
        self.assertEqual(st, 200, data)
        j = json.loads(data)
        self.assertEqual((j["imported"], j["declined"], j["skipped"]), (2, 0, 0))
        docs = {d["name"]: d for d in L.rag_docs_list()}
        self.assertEqual(set(docs), {"a.txt", "b.txt"})
        self.assertEqual(docs["a.txt"]["folder"], "")
        self.assertTrue(Path(docs["a.txt"]["path"]).is_file())
        self.assertEqual(Path(docs["a.txt"]["path"]).read_text(encoding="utf-8"), "AAAA")
        # zweiter Scan ohne Aenderung: alles unveraendert, der Import ueberspringt alles
        st, data = self._post_json("/api/rag/scan", {"path": str(src)}, sess_l, s_l)
        j = json.loads(data)
        self.assertEqual((j["new"], j["changed"], j["unchanged"]), (0, 0, 2))
        st, data = self._post_json("/api/rag/scan-import", {"path": str(src)}, sess_l, s_l)
        j = json.loads(data)
        self.assertEqual((j["imported"], j["unchanged"]), (0, 2))
        # b.txt aendern (neue Groesse) und c.txt neu anlegen
        (src / "b.txt").write_text("BBB", encoding="utf-8")
        (src / "c.txt").write_text("CC", encoding="utf-8")
        st, data = self._post_json("/api/rag/scan", {"path": str(src)}, sess_l, s_l)
        j = json.loads(data)
        self.assertEqual((j["new"], j["changed"], j["unchanged"]), (1, 1, 1))
        # UI sagt "Nein" zu den geaenderten: b.txt zaehlt zu declined, c.txt kommt trotzdem
        st, data = self._post_json("/api/rag/scan-import",
                                   {"path": str(src), "changed": False}, sess_l, s_l)
        j = json.loads(data)
        self.assertEqual((j["imported"], j["declined"], j["unchanged"]), (1, 1, 1))
        self.assertEqual(sorted(d["name"] for d in L.rag_docs_list()),
                         ["a.txt", "b.txt", "c.txt"])
        # b.txt ist immer noch die ALTEN Inhalt (nicht neu eingelesen)
        doc_b = {d["name"]: d for d in L.rag_docs_list()}["b.txt"]
        self.assertEqual(Path(doc_b["path"]).read_text(encoding="utf-8"), "BB")
        # jetzt mit Ja: b.txt wird an seiner Stelle ueberschrieben, gleiche Zeile/Pfad
        path_b_before = doc_b["path"]
        st, data = self._post_json("/api/rag/scan-import",
                                   {"path": str(src)}, sess_l, s_l)
        j = json.loads(data)
        self.assertEqual((j["imported"], j["unchanged"]), (1, 2))      # nur b.txt neu
        doc_b2 = {d["name"]: d for d in L.rag_docs_list()}["b.txt"]
        self.assertEqual(doc_b2["path"], path_b_before)                # gleicher Pfad
        self.assertEqual(Path(doc_b2["path"]).read_text(encoding="utf-8"), "BBB")
        # dritter Scan: jetzt alles unveraendert
        st, data = self._post_json("/api/rag/scan", {"path": str(src)}, sess_l, s_l)
        self.assertEqual(json.loads(data)["unchanged"], 3)
        # Pfad-Fehler: leer oder nicht vorhanden -> 400 bad_path
        st, data = self._post_json("/api/rag/scan", {"path": ""}, sess_l, s_l)
        self.assertEqual((st, json.loads(data)["code"]), (400, "bad_path"))
        st, data = self._post_json("/api/rag/scan-import",
                                   {"path": str(Path(self._tmp) / "gibts_nicht")}, sess_l, s_l)
        self.assertEqual((st, json.loads(data)["code"]), (400, "bad_path"))

    def test_share_toggle_docs_list_and_status(self):
        # Weg B (18.12.): die Docs-Liste zeigt die EINE Bibliothek (kein Chat-Filter);
        # Freigabe-Umschalter und Status-Endpoint bleiben wie gehabt.
        sess_l, s_l = L.session_new(True, None)
        hdr = self._hdr(sess_l, s_l)
        st, data = self._req("POST", "/api/rag/upload?name=a.txt", b"a", hdr)
        doc_a = json.loads(data)["doc_id"]
        st, data = self._req("POST", "/api/rag/upload?name=b.txt", b"b", hdr)
        doc_b = json.loads(data)["doc_id"]
        # docs list: die ganze Bibliothek, aufsteigend nach id
        st, data = self._req("GET", "/api/rag/docs", headers=hdr)
        self.assertEqual([d["name"] for d in json.loads(data)["docs"]], ["a.txt", "b.txt"])
        # status endpoint
        st, data = self._req("GET", f"/api/rag/status?doc={doc_a}", headers=hdr)
        self.assertEqual(st, 200, data)
        d = json.loads(data)["doc"]
        self.assertEqual((d["id"], d["status"], d["shared"]), (doc_a, "queued", False))
        st, data = self._req("GET", "/api/rag/status?doc=kaputt", headers=hdr)
        self.assertEqual(st, 404)
        st, data = self._req("GET", "/api/rag/status?doc=999999", headers=hdr)
        self.assertEqual(st, 404)
        # share toggle: on, then off - persisted in the DB
        st, data = self._post_json("/api/rag/share", {"doc": doc_a, "shared": True}, sess_l, s_l)
        self.assertEqual((st, json.loads(data)["shared"]), (200, True))
        conn = L.rag_db_conn()
        try:
            self.assertEqual(conn.execute("SELECT shared FROM documents WHERE id=?",
                                          (doc_a,)).fetchone()[0], 1)
        finally:
            conn.close()
        st, data = self._post_json("/api/rag/share", {"doc": doc_a, "shared": False}, sess_l, s_l)
        self.assertEqual(st, 200, data)
        conn = L.rag_db_conn()
        try:
            self.assertEqual(conn.execute("SELECT shared FROM documents WHERE id=?",
                                          (doc_a,)).fetchone()[0], 0)
        finally:
            conn.close()
        st, data = self._post_json("/api/rag/share", {"doc": 999999, "shared": True}, sess_l, s_l)
        self.assertEqual(st, 404)
        st, data = self._post_json("/api/rag/share", {"shared": True}, sess_l, s_l)
        self.assertEqual(st, 404)
        # family is refused on every RAG read/write endpoint
        tok_f, sess_f, s_f = self._dev("family", "Phone")
        fh = self._hdr(sess_f, s_f, tok_f)
        for path in ("/api/rag/docs", "/api/rag/topics", "/api/rag/status?doc=1"):
            st, _data = self._req("GET", path, headers=fh, ip="192.168.1.20")
            self.assertEqual(st, 403, path)
        st, _data = self._req("POST", "/api/rag/share", json.dumps({"doc": doc_a, "shared": True}),
                              {**fh, "Content-Type": "application/json"}, ip="192.168.1.20")
        self.assertEqual(st, 403)

    def test_chat_save_drops_rag_scope(self):
        # Weg B (18.12.): es gibt keinen Chat-Scope mehr. Ein alter Client schickt
        # trotzdem 'rag_scope' - das Feld wird beim Speichern verworfen (Antwort und
        # Platte bleiben ohne Key).
        chat = L.chat_new("Scope", "frage")
        sess_l, s_l = L.session_new(True, None)
        cid = quote(chat["id"])
        st, data = self._post_json(f"/api/chats/{cid}/save",
                                   {"messages": [], "rag_scope": {"collections": [2]}},
                                   sess_l, s_l)
        self.assertEqual(st, 200, data)
        self.assertNotIn("rag_scope", json.loads(data)["chat"])
        st, data = self._post_json(f"/api/chats/{cid}/save", {"messages": []}, sess_l, s_l)
        self.assertEqual(st, 200, data)
        self.assertNotIn("rag_scope", json.loads(data)["chat"])
        self.assertNotIn("rag_scope", L.chat_load(chat["id"]))

    def test_chat_rename_title_taken_409(self):
        # plan T6: renaming to a title another chat owns answers 409 title_taken;
        # the chat's own title and a free title go through
        a = L.chat_new("Erster", "frage")
        b = L.chat_new("Zweiter", "frage")
        sess_l, s_l = L.session_new(True, None)
        st, data = self._post_json("/api/chats/%s/rename" % quote(b["id"]),
                                   {"title": "erster"}, sess_l, s_l)
        self.assertEqual(st, 409, data)
        self.assertEqual(json.loads(data)["code"], "title_taken")
        st, data = self._post_json("/api/chats/%s/rename" % quote(b["id"]),
                                   {"title": "Zweiter"}, sess_l, s_l)   # own title: fine
        self.assertEqual(st, 200, data)
        st, data = self._post_json("/api/chats/%s/rename" % quote(b["id"]),
                                   {"title": "Frei"}, sess_l, s_l)
        self.assertEqual(st, 200, data)
        self.assertEqual(json.loads(data)["chat"]["title"], "Frei")
        self.assertEqual(L.chat_load(b["id"])["title"], "Frei")

    def test_chat_delete_while_locked_is_409_busy(self):
        # plan T7 (R16): Loeschen nimmt dieselbe nicht blockierende Sperre wie Speichern
        # und Umbenennen. Halten ein Test-Worker die CHAT_LOCK, bleibt der Chat erhalten
        # (409 busy); nach Freigabe der Sperre geht das Loeschen durch.
        chat = L.chat_new("Sperre", "frage")
        sess_l, s_l = L.session_new(True, None)
        cid = quote(chat["id"])
        self.assertTrue(L.CHAT_LOCK.acquire(blocking=False))
        try:
            st, data = self._post_json(f"/api/chats/{cid}/delete", {}, sess_l, s_l)
            self.assertEqual(st, 409, data)
            self.assertEqual(json.loads(data)["code"], "busy")
            self.assertTrue(L.chat_load(chat["id"]))                # Chat unverändert
        finally:
            L.CHAT_LOCK.release()
        st, data = self._post_json(f"/api/chats/{cid}/delete", {}, sess_l, s_l)
        self.assertEqual(st, 200, data)
        self.assertFalse((L.CHAT_DIR / chat["id"]).exists())        # wirklich weg
        self.assertIsNone(L.chat_load(chat["id"]))
        # unbekannter Chat nach Freigabe der Sperre: weiterhin 404
        st, data = self._post_json("/api/chats/gibts_nicht_2026-12-21_00-00/delete", {}, sess_l, s_l)
        self.assertEqual(st, 404, data)


class ConfigFlags(unittest.TestCase):
    """plan T6 (R15): fail-closed config validation. Nur temporäre Testkonfigurationen -
    die echte config.json wird nie geoeffnet und kein Listener gestartet."""

    def _load(self, text):
        """Point CONFIG_FILE at a temp file with the given JSON text and load it."""
        saved = L.CONFIG_FILE
        self.addCleanup(setattr, L, "CONFIG_FILE", saved)
        d = Path(tempfile.mkdtemp(prefix="locaidash-cfg-", dir=str(TMP)))
        p = d / "config.json"
        p.write_text(text, encoding="utf-8")
        L.CONFIG_FILE = p
        return L.load_config()

    def test_valid_and_missing_flags_pass(self):
        # jedes Flag fehlt: die Konfiguration kommt unverändert zurück (Defaults später)
        self.assertEqual(self._load('{"port": 8098}'), {"port": 8098})
        # gültige Boolesche Werte bleiben unverändert, Abschnitte als Objekte
        cfg = {"dry_run": True, "searxng_autostart": False, "engine_exclusive": False,
               "tls": {"enabled": True}, "roles": {"family_can_speedtest": True},
               "wsl": {"enabled": True},
               "chat": {"whisper": {"enabled": True}, "ocr": {"enabled": False},
                        "rag": {"enabled": True}}}
        self.assertEqual(self._load(json.dumps(cfg)), cfg)
        # ein null-Abschnitt verhält sich wie ein fehlender (die "or {}"-Lesarten bleiben)
        out = self._load('{"tls": null, "wsl": null, "chat": {"whisper": null}}')
        self.assertIsNone(out["tls"])
        # strata_models: gültige Liste bleibt unverändert, null wie fehlend
        cfg2 = {"strata_models": [{"id": "a", "label": "x", "family": "f", "model": "m", "context": "64k"},
                                  {"id": "b", "label": "y", "family": "f", "model": "q4"}],
                "paths": {"strata_start": "C:\\Strata-start.ps1"}}
        self.assertEqual(self._load(json.dumps(cfg2)), cfg2)
        self.assertEqual(self._load('{"strata_models": [], "strata_models2": null}'),
                         {"strata_models": [], "strata_models2": None})

    def test_invalid_flag_types_abort_before_listener(self):
        cases = (
            ("dry_run", '{"dry_run": "false"}'),
            ("dry_run", '{"dry_run": 0}'),
            ("searxng_autostart", '{"searxng_autostart": "an"}'),
            ("engine_exclusive", '{"engine_exclusive": 1}'),
            ("tls.enabled", '{"tls": {"enabled": "true"}}'),
            ("roles.family_can_start_models", '{"roles": {"family_can_start_models": "ja"}}'),
            ("roles.family_can_speedtest", '{"roles": {"family_can_speedtest": 0}}'),
            ("chat.whisper.enabled", '{"chat": {"whisper": {"enabled": "false"}}}'),
            ("chat.ocr.enabled", '{"chat": {"ocr": {"enabled": []}}}'),
            ("chat.rag.enabled", '{"chat": {"rag": {"enabled": {}}}}'),
            ("wsl.enabled", '{"wsl": {"enabled": "wahr"}}'),
            ("backup.selectable", '{"backup": {"selectable": "ja"}}'),
            ("tls", '{"tls": "kaputt"}'),                 # Abschnitt muss ein Objekt sein
            ("chat.rag", '{"chat": {"rag": []}}'),
            ("strata_models", '{"strata_models": "kaputt"}'),
            ("strata_models[0]", '{"strata_models": ["text"]}'),
            ("strata_models[0].id", '{"strata_models": [{"id": "", "label": "x", "family": "f", "model": "m"}]}'),
            ("strata_models[0].model", '{"strata_models": [{"id": "a", "label": "x", "family": "f", "model": 7}]}'),
            ("strata_models", '{"strata_models": [{"id": "a", "label": "x", "family": "f", "model": "m"}, '
                              '{"id": "a", "label": "y", "family": "f2", "model": "m2"}]}'),   # doppelte ID
            ("strata_models[0].context", '{"strata_models": [{"id": "a", "label": "x", "family": "f", '
                                         '"model": "m", "context": true}]}'),
            ("strata_models[0].est_mib", '{"strata_models": [{"id": "a", "label": "x", "family": "f", '
                                         '"model": "m", "est_mib": "viel"}]}'),
            ("strata_models[0].est_mib", '{"strata_models": [{"id": "a", "label": "x", "family": "f", '
                                         '"model": "m", "est_mib": 0}]}'),
            ("paths.strata_start", '{"paths": {"strata_start": 5}}'),
            ("paths.strata_setup", '{"paths": {"strata_setup": 5}}'),
            ("", '[1, 2]'),                              # Wurzel muss ein Objekt sein
            ("", '"text"'),
        )
        for name, text in cases:
            with self.subTest(text=text):
                buf = io.StringIO()
                old = sys.stdout
                sys.stdout = buf
                try:
                    with self.assertRaises(SystemExit) as cm:
                        self._load(text)
                finally:
                    sys.stdout = old
                self.assertEqual(cm.exception.code, 1)
                msg = buf.getvalue()
                self.assertIn("ERROR", msg)
                if name:
                    self.assertIn(name, msg)              # klare Meldung nennt das Flag


class Standby(unittest.TestCase):
    """Standby mit Vorlaufzeit (Topse, 17.12.): Vorlauf, Abbrechen, Doppel-Klick-Schutz,
    Neustart/Fahrhrunterfahren bremsen einen geplanten Standby, shutdown.exe-Fehler wird
    ehrlich gemeldet, Dry-Run setzt keinen Countdown-Banner. Nie echtes Popen/shutdown."""

    def setUp(self):
        self.addCleanup(setattr, L, "STANDBY_DELAY", L.STANDBY_DELAY)
        self.addCleanup(setattr, L, "DRY_RUN", L.DRY_RUN)
        self.addCleanup(setattr, L, "run", L.run)
        # the real call would put the test PC to sleep: every test here gets a recorder instead
        self.addCleanup(setattr, L, "_suspend", L._suspend)
        self._real_suspend = L._suspend
        self.sleeps, self.slept = [], threading.Event()
        L._suspend = lambda: (self.sleeps.append(1), self.slept.set())
        old_power = L.STATE.get("power")
        self.addCleanup(lambda: L.STATE.__setitem__("power", old_power))
        L._standby_cancel.clear()
        L._standby_timer = None
        L._standby_gen = 0
        # wake + join a timer thread a failed test may have left behind
        self.addCleanup(self._reset_standby)

    def _reset_standby(self):
        L._standby_cancel.set()                    # woken thread logs "abgebrochen" and exits
        t = L._standby_timer
        if t is not None:
            t.join(timeout=3)
        L._standby_timer = None
        L._standby_gen = 0
        L._standby_cancel.clear()

    def test_double_click_starts_one_timer(self):
        r1 = L.act_power("standby")
        self.assertTrue(r1["ok"], r1)
        self.assertIn(str(L.STANDBY_DELAY), r1["message"])
        r2 = L.act_power("standby")
        self.assertFalse(r2["ok"])
        self.assertEqual(r2["message"], "Standby ist bereits geplant.")
        self.assertTrue(L._standby_pending())

    def test_cancel_stops_the_timer(self):
        L.act_power("standby")
        self.assertTrue(L._standby_pending())
        L.run = lambda cmd, **kw: (0, "")
        r = L.act_power("cancel")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["message"], "Geplanter Standby abgebrochen.")
        self.assertFalse(L._standby_pending())

    def test_restart_and_shutdown_abort_pending_standby(self):
        L.run = lambda cmd, **kw: (0, "")
        for kind in ("restart", "shutdown"):
            with self.subTest(kind=kind):
                L._standby_cancel.clear()
                L._standby_timer = None
                L.act_power("standby")
                self.assertTrue(L._standby_pending())
                r = L.act_power(kind)
                self.assertTrue(r["ok"], r)
                self.assertFalse(L._standby_pending())

    def test_shutdown_exe_failure_is_reported(self):
        L.run = lambda cmd, **kw: (1, "Zugriff verweigert")
        r = L.act_power("shutdown")
        self.assertFalse(r["ok"])
        self.assertEqual(r["message"], "Herunterfahren fehlgeschlagen (shutdown.exe).")
        r = L.act_power("restart")
        self.assertFalse(r["ok"])
        self.assertEqual(r["message"], "Neustart fehlgeschlagen (shutdown.exe).")

    def test_timer_sleeps_after_the_delay(self):
        L.STANDBY_DELAY = 0
        r = L.act_power("standby")
        self.assertTrue(r["ok"], r)
        self.assertTrue(self.slept.wait(5), "Der Standby-Thread hat nie gefeuert")
        L._standby_timer.join(timeout=5)
        self.assertEqual(len(self.sleeps), 1)

    def test_suspend_keeps_wake_events_enabled(self):
        # third flag = "disable all wake events": must be 0, or Wake-on-LAN cannot wake the PC
        calls, result = [], [1]

        class FakeDll:
            def RtlAdjustPrivilege(self, *a):
                return 0

            def SetSuspendState(self, *a):
                calls.append(a)
                return result[0]

        class FakeCtypes:
            c_ubyte = staticmethod(lambda: None)
            byref = staticmethod(lambda x: x)
            get_last_error = staticmethod(lambda: 5)
            WinDLL = staticmethod(lambda name, **kw: FakeDll())

        self.addCleanup(setattr, L, "ctypes", L.ctypes)
        L.ctypes = FakeCtypes
        self._real_suspend()
        self.assertEqual(calls, [(0, 0, 0)])
        result[0] = 0
        with self.assertRaises(OSError):
            self._real_suspend()

    def test_shutdown_and_restart_sign_in_again(self):
        # /sg and /g: Windows signs in and locks after the next start, so the autostart runs
        cmds = []
        L.run = lambda cmd, **kw: (cmds.append(cmd), (0, ""))[1]
        L.act_power("shutdown")
        L.act_power("restart")
        self.assertEqual([c[:2] for c in cmds], [["shutdown.exe", "/sg"], ["shutdown.exe", "/g"]])

    def test_run_action_ex_power_banner(self):
        # Dry-Run (Testkonfiguration) darf keinen Countdown-Banner setzen
        self.assertTrue(L.DRY_RUN)
        res = L.run_action_ex("power_standby", {}, "test")
        self.assertTrue(res.get("dry_run"), res)
        self.assertIsNone(L.STATE["power"])
        # echter Lauf: Banner mit Art "standby" bis zum Ablauf der Vorlaufzeit
        L.DRY_RUN = False
        try:
            res = L.run_action_ex("power_standby", {}, "test")
            self.assertTrue(res["ok"], res)
            self.assertEqual(L.STATE["power"]["kind"], "standby")
            self.assertGreater(L.STATE["power"]["until"], time.time())
            # Abbrechen loescht das Banner
            L.run = lambda cmd, **kw: (0, "")
            res = L.run_action_ex("power_cancel", {}, "test")
            self.assertTrue(res["ok"], res)
            self.assertIsNone(L.STATE["power"])
        finally:
            L.DRY_RUN = True

    def test_standby_status_is_logged(self):
        # Statuswechsel (Topse, 18.12.): "PC geht in Standby" wird geloggt,
        # bevor der Schlaf aufgerufen wird - danach laeuft der Prozess nicht mehr.
        lines = []
        self.addCleanup(setattr, L, "log_action", L.log_action)
        L.log_action = lines.append
        L.STANDBY_DELAY = 0
        r = L.act_power("standby")
        self.assertTrue(r["ok"], r)
        self.assertTrue(self.slept.wait(5), "Der Standby-Thread hat nie gefeuert")
        L._standby_timer.join(timeout=5)
        self.assertEqual(len(self.sleeps), 1)
        self.assertTrue(any("PC geht in Standby" in x for x in lines), lines)

    def test_wake_gap_is_logged(self):
        # Lange Luecke zwischen zwei hist_loop-Laeufen = PC war im Standby.
        # Protokolliert wird nur die Statusaenderung: Aufwachzeit + Dauer.
        lines = []
        self.addCleanup(setattr, L, "log_action", L.log_action)
        self.addCleanup(setattr, L, "HIST_INTERVAL", L.HIST_INTERVAL)
        L.log_action = lines.append
        L.HIST_INTERVAL = 30
        t = time.time()
        self.assertFalse(L._wake_gap_log(t, t + 60))          # unter der Schwelle: kein Log
        self.assertEqual(lines, [])
        self.assertTrue(L._wake_gap_log(t, t + 600))         # 10-Minuten-Luecke
        self.assertEqual(len(lines), 1)
        self.assertIn("PC hochgefahren", lines[0])
        self.assertIn("aufgewacht um", lines[0])
        self.assertIn("10 Min.", lines[0])


class Pwa(unittest.TestCase):
    """PWA-Verbesserungen (Topse, 18.12.): Manifest-Verknuepfungen, Installations-
    und Update-Hinweis, Tab-Sprung ueber /?tab=..., iPhone-Statusleiste. Reine
    Datei-Pruefungen, kein Server."""

    ROOT = Path(__file__).resolve().parents[1]

    def test_manifest_shortcuts(self):
        man = json.loads((self.ROOT / "ui" / "manifest.webmanifest").read_text(encoding="utf-8"))
        urls = {s.get("url") for s in man.get("shortcuts", [])}
        self.assertIn("/?tab=chat", urls)
        self.assertIn("/?tab=steuerung", urls)   # 19.12.: war vorher /?tab=engines
        self.assertIn("/?tab=history", urls)

    def test_ui_hooks(self):
        ui = (self.ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        for frag in ('id="installBanner"', 'id="installBtn"', 'id="installX"',
                     'id="swUpdate"', 'id="swUpdateBtn"', "beforeinstallprompt",
                     "URLSearchParams(location.search)", "updateViaCache",
                     "apple-mobile-web-app-status-bar-style", "safe-area-inset-top"):
            self.assertIn(frag, ui)

    def test_server_status_log_and_pwa_head(self):
        src = (self.ROOT / "locaidash.py").read_text(encoding="utf-8")
        self.assertIn("PC geht in Standby", src)
        self.assertIn("def _wake_gap_log(", src)
        self.assertIn("apple-mobile-web-app-status-bar-style", src)


class ChatAutoSummary(unittest.TestCase):
    """Auto-Zusammenfassung (Plan T3, bis 17.12. ungetestet): Kontextfenster,
    Trigger-Schwelle, Modellfrage mit Mock, Marker-Anwendung. Alles offline:
    Engine-Wahl und Modellaufruf sind ersetzt, CHAT_DIR ist temporaer."""

    def setUp(self):
        tmpdir = tempfile.mkdtemp(prefix="locaidash-chatsum-", dir=str(TMP))
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        self.addCleanup(setattr, L, "CHAT_DIR", L.CHAT_DIR)
        L.CHAT_DIR = Path(tmpdir) / "chats"
        L.CHAT_DIR.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _msgs(n, start=0):
        """n real messages, alternating user/assistant (even index = user)."""
        return [{"role": "user" if i % 2 == 0 else "assistant", "content": f"frage {i}"}
                for i in range(start, start + n)]

    # ---- context window ----
    def test_window_keeps_marker_and_recent(self):
        msgs = [{"role": "system", "marker": True, "summary": "Alte Zusammenfassung"}] + self._msgs(50)
        w = L._chat_window(msgs, max_messages=10, max_chars=100000)
        self.assertEqual(w[0]["role"], "system")
        self.assertIn("Alte Zusammenfassung", w[0]["content"])
        body = w[1:]
        self.assertLessEqual(len(body), 10)
        # last 10 of 50 start at index 40 (even -> user), so nothing is dropped as orphan
        self.assertEqual(body[0]["content"], "frage 40")

    def test_window_never_starts_with_assistant(self):
        w = L._chat_window(self._msgs(50), max_messages=5, max_chars=100000)
        # last 5 are indices 45..49 and start with an assistant reply -> dropped
        self.assertEqual(w[0]["content"], "frage 46")

    def test_window_char_budget_drops_from_front(self):
        msgs = [{"role": "user", "content": "x" * 100} for _ in range(10)]
        w = L._chat_window(msgs, max_messages=40, max_chars=250)
        self.assertEqual(len(w), 2)                       # 2 x 100 <= 250 < 3 x 100
        self.assertLessEqual(sum(len(L._chat_msg_text(m)) for m in w), 250)

    def test_window_caps_single_huge_message(self):
        msgs = [{"role": "user", "content": "y" * (L.CHAT_MSG_MAX_CHARS + 10000)}]
        w = L._chat_window(msgs)
        self.assertEqual(len(L._chat_msg_text(w[0])), L.CHAT_MSG_MAX_CHARS)

    # ---- trigger threshold ----
    def test_has_old(self):
        self.assertFalse(L.chat_has_old(self._msgs(L.CHAT_KEEP_RECENT)))
        self.assertTrue(L.chat_has_old(self._msgs(L.CHAT_KEEP_RECENT + 1)))
        # markers never count as real messages
        msgs = [{"role": "system", "marker": True, "summary": "s"}] + self._msgs(L.CHAT_KEEP_RECENT)
        self.assertFalse(L.chat_has_old(msgs))

    def test_auto_compact_threshold(self):
        # trigger in the chat stream: >= 85 % of the message window OR of the char budget
        by_msgs = L.CHAT_MAX_MESSAGES * L.CHAT_SUMMARY_AT
        by_chars = L.CHAT_MAX_CHARS * L.CHAT_SUMMARY_AT
        self.assertAlmostEqual(by_msgs, 34.0)
        self.assertAlmostEqual(by_chars, 40800.0)
        # 34 real messages trigger, 33 do not (same expression as the chat stream)
        self.assertTrue(len(self._msgs(34)) >= by_msgs)
        self.assertFalse(len(self._msgs(33)) >= by_msgs)
        # few messages, one huge page: the char rule triggers on its own
        few = [{"role": "user", "content": "x" * (int(by_chars) + 1)}]
        self.assertTrue(sum(len(L._chat_msg_text(m)) for m in few) >= by_chars)

    # ---- summarize (model mocked) ----
    def _mock_engine(self):
        self.addCleanup(setattr, L, "chat_engine_pick", L.chat_engine_pick)
        L.chat_engine_pick = lambda: ("Strata", "http://127.0.0.1:1", "m1", {})

    def _mock_model(self):
        calls = []

        def fake_call(base, model, headers, messages, max_tokens, **kw):
            calls.append(messages)
            return "KURZZUSAMMENFASSUNG"

        self.addCleanup(setattr, L, "_chat_model_call", L._chat_model_call)
        L._chat_model_call = fake_call
        return calls

    def test_summarize_needs_old_messages_and_engine(self):
        # few messages: nothing to summarize, the model must not even be asked
        calls = self._mock_model()
        self.addCleanup(setattr, L, "chat_engine_pick", L.chat_engine_pick)
        L.chat_engine_pick = lambda: ("Strata", "http://127.0.0.1:1", "m1", {})
        self.assertIsNone(L.chat_summarize(self._msgs(L.CHAT_KEEP_RECENT)))
        self.assertEqual(calls, [])
        # many messages but no engine loaded: None, no crash
        L.chat_engine_pick = lambda: (None, "", None, {})
        self.assertIsNone(L.chat_summarize(self._msgs(20)))
        self.assertEqual(calls, [])

    def test_summarize_asks_model_for_old_page(self):
        self._mock_engine()
        calls = self._mock_model()
        msgs = [{"role": "system", "marker": True, "summary": "alte Notiz"}] + self._msgs(12)
        self.assertEqual(L.chat_summarize(msgs), "KURZZUSAMMENFASSUNG")
        self.assertEqual(len(calls), 1)                   # short old page: one ask
        asked = calls[0]
        self.assertEqual(len(asked), 2)                   # system + user
        txt = asked[1]["content"]
        # only the old page (everything before the last 10 real messages), older
        # marker summaries included as a note
        self.assertIn("Zusammenfassung (aelterer Chat): alte Notiz", txt)
        self.assertIn("Nutzer: frage 0", txt)
        self.assertIn("Assistent: frage 1", txt)
        self.assertNotIn("frage 2", txt)                  # kept verbatim, not summarized

    def test_summarize_chunks_long_histories(self):
        self._mock_engine()
        self.addCleanup(setattr, L, "CHAT_SUMMARY_MAX_IN", L.CHAT_SUMMARY_MAX_IN)
        L.CHAT_SUMMARY_MAX_IN = 60                        # force chunking with short messages
        calls = []

        def fake_call(base, model, headers, messages, max_tokens, **kw):
            calls.append(messages[1]["content"])
            return "Teil" + str(len(calls))

        self.addCleanup(setattr, L, "_chat_model_call", L._chat_model_call)
        L._chat_model_call = fake_call
        msgs = [{"role": "user", "content": "wort " * 10} for _ in range(16)]
        out = L.chat_summarize(msgs)
        self.assertIsNotNone(out)
        self.assertGreater(len(calls), 1)                 # chunk asks, then one merge ask

    # ---- follow-up chips (18.12.) ----
    def test_followups_parse_cleans_model_output(self):
        out = ("1. Erkläre das Beispiel genauer?\n"
               "- Gib mir mehr Details\n"
               "* „Was passiert bei Fehlern?“\n"
               "\n"
               "erkläre das beispiel genauer?\n"     # duplicate (case-insensitive)
               "5. Und wie konfiguriere ich das?")
        self.assertEqual(L._chat_followups_parse(out),
                         ["Erkläre das Beispiel genauer?", "Gib mir mehr Details",
                          "Was passiert bei Fehlern?"])   # at most CHAT_FOLLOWUP_MAX

    def test_followups_parse_empty_and_cap(self):
        self.assertEqual(L._chat_followups_parse(None), [])
        self.assertEqual(L._chat_followups_parse(""), [])
        self.assertEqual(L._chat_followups_parse("  \n \n- \n"), [])
        got = L._chat_followups_parse("x" * 300)
        self.assertEqual(len(got), 1)
        self.assertEqual(len(got[0]), L.CHAT_CHIP_CHARS)

    def test_followups_needs_engine(self):
        # no engine loaded: the chips are sugar, just nothing comes back
        self.addCleanup(setattr, L, "chat_engine_pick", L.chat_engine_pick)
        L.chat_engine_pick = lambda: (None, None, None, {})
        self.assertEqual(L.chat_followups(self._msgs(4)), [])

    def test_followups_asks_model_and_cleans(self):
        self._mock_engine()
        calls = []

        def fake_call(base, model, headers, messages, max_tokens, **kw):
            calls.append(messages)
            return "- Frage eins?\n2. Frage zwei?\n"

        self.addCleanup(setattr, L, "_chat_model_call", L._chat_model_call)
        L._chat_model_call = fake_call
        msgs = [{"role": "user", "content": "Was ist RAG?"},
                {"role": "assistant", "content": "RAG sucht in der Bibliothek."}]
        self.assertEqual(L.chat_followups(msgs), ["Frage eins?", "Frage zwei?"])
        self.assertIn("Folgefragen", calls[0][0]["content"])    # system prompt
        self.assertIn("Was ist RAG?", calls[0][1]["content"])    # the conversation...
        self.assertIn("RAG sucht", calls[0][1]["content"])       # ...as context

    def test_followups_skips_markers_and_budget(self):
        self._mock_engine()
        cap = []

        def fake_call(base, model, headers, messages, max_tokens, **kw):
            cap.append(messages[1]["content"])
            return "Frage?"

        self.addCleanup(setattr, L, "_chat_model_call", L._chat_model_call)
        L._chat_model_call = fake_call
        msgs = [{"role": "system", "marker": True, "summary": "altseite"},
                {"role": "user", "content": "x" * 2000},
                {"role": "assistant", "content": "y" * 2000}] * 5
        self.assertEqual(L.chat_followups(msgs), ["Frage?"])
        self.assertLessEqual(len(cap[0]), L.CHAT_CHIP_MAX_IN)   # newest messages win
        self.assertNotIn("altseite", cap[0])                        # markers are not context

    # ---- apply marker ----
    def test_apply_summary_replaces_old_page(self):
        cid = "test_2026-12-17_10-00"
        chat = {"id": cid, "title": "T", "created": "17.12.2026 10:00", "updated": "",
                "system_prompt": "", "messages": self._msgs(12)}
        self.assertFalse(L.chat_apply_summary(chat, ""))          # no summary: nothing changed
        self.assertTrue(L.chat_apply_summary(chat, "ZUSAMMENFASSUNG"))
        self.assertEqual(len(chat["messages"]), 1 + L.CHAT_KEEP_RECENT)
        self.assertTrue(chat["messages"][0]["marker"])
        self.assertEqual(chat["messages"][0]["summary"], "ZUSAMMENFASSUNG")
        self.assertEqual(chat["messages"][1]["content"], "frage 2")   # last 10 kept verbatim
        # on disk (json + readable txt) and reloadable
        back = L.chat_load(cid)
        self.assertTrue(back["messages"][0]["marker"])
        self.assertTrue((L.CHAT_DIR / cid / "chat.txt").exists())
        # a second run has nothing old left
        self.assertFalse(L.chat_apply_summary(back, "nochmal"))

    def test_apply_summary_save_error_keeps_original_chat(self):
        chat = {"id": "test_summary_save_error", "title": "T", "messages": self._msgs(12)}
        before = json.dumps(chat["messages"], sort_keys=True)
        run = {"event": threading.Event()}
        self.addCleanup(setattr, L, "chat_save", L.chat_save)

        def fail_save(_chat):
            raise OSError("no save")

        L.chat_save = fail_save
        with self.assertRaises(OSError):
            L.chat_apply_summary(chat, "ZUSAMMENFASSUNG", run=run,
                                 stop_check=lambda: False)
        self.assertEqual(json.dumps(chat["messages"], sort_keys=True), before)
        self.assertFalse(run.get("finishing", False))


class BasaltStopOnlyOwn(unittest.TestCase):
    """29.12.: stop_basalt_tree beruehrt nur das basalt.exe aus basalt_root (nicht das von
    Basalt Desktop). Ein basalt.exe ohne lesbaren Pfad oder ausserhalb von basalt_root gilt
    als fremd und wird nie taskkillt; dann meldet act_basalt("stop") ok=False mit dem
    "ausserhalb"-Hinweis. Nie echte Prozesse: processes/run/wait_port sind gemockt."""

    def setUp(self):
        self.addCleanup(setattr, L, "BASALT_ROOT", L.BASALT_ROOT)
        self.addCleanup(setattr, L, "processes", L.processes)
        self.addCleanup(setattr, L, "run", L.run)
        self.addCleanup(setattr, L, "wait_port", L.wait_port)
        L.BASALT_ROOT = str(TMP / "own-basalt-root")

    def _mock(self, procs):
        """Replace processes/run/wait_port with recorders; nothing real is run."""
        self.killed = []
        self.port_calls = []
        L.processes = lambda: procs
        L.run = lambda cmd, **kw: (self.killed.append(cmd), (0, ""))[1]
        L.wait_port = lambda *a: (self.port_calls.append(a), True)[1]

    def test_foreign_basalt_is_never_killed(self):
        """exe ausserhalb von basalt_root: kein taskkill, Hinweis "ausserhalb", kein Port-Warten."""
        self._mock([{"ProcessId": 100, "Name": "basalt.exe",
                     "ExecutablePath": str(TMP / "basalt-desktop" / "basalt.exe"),
                     "ParentProcessId": 0}])
        msg = L.stop_basalt_tree()
        self.assertEqual(self.killed, [])
        self.assertTrue(msg.startswith(L.BASALT_EXTERNAL_MSG), msg)
        self.assertEqual(self.port_calls, [])

    def test_basalt_without_executable_path_is_never_killed(self):
        """Ohne ExecutablePath zaehlt ein Prozess als fremd und wird nie beendet."""
        self._mock([{"ProcessId": 101, "Name": "Basalt.exe",
                     "ParentProcessId": 0}])   # Name gross geschrieben: Vergleich ist case-insensitive
        msg = L.stop_basalt_tree()
        self.assertEqual(self.killed, [])
        self.assertTrue(msg.startswith(L.BASALT_EXTERNAL_MSG), msg)

    def test_own_basalt_is_stopped(self):
        """exe innerhalb von basalt_root: nur die Wurzel des eigenen Baums wird taskkillt."""
        exe = str(TMP / "own-basalt-root" / "bin" / "basalt.exe")
        self._mock([{"ProcessId": 200, "Name": "basalt.exe", "ExecutablePath": exe, "ParentProcessId": 0},
                    {"ProcessId": 201, "Name": "basalt.exe", "ExecutablePath": exe, "ParentProcessId": 200}])
        msg = L.stop_basalt_tree()
        self.assertEqual(len(self.killed), 1)                       # Kind haengt am Baum (/T)
        self.assertIn("200", self.killed[0])
        self.assertIn("/T", self.killed[0])
        self.assertIn("taskkill.exe", self.killed[0])
        self.assertTrue(msg.startswith("Basalt gestoppt"), msg)
        self.assertNotIn(L.BASALT_EXTERNAL_MSG, msg)
        self.assertEqual(self.port_calls, [(8080, False, 20)])      # ohne Fremdes wird der Port abgewartet

    def test_act_basalt_stop_reports_external(self):
        """Laeuft nur ein fremdes basalt.exe: act_basalt("stop") meldet ok=False und den Hinweis."""
        self._mock([{"ProcessId": 300, "Name": "basalt.exe",
                     "ExecutablePath": str(TMP / "anderswo" / "basalt.exe"),
                     "ParentProcessId": 0}])
        r = L.act_basalt("stop", None)
        self.assertFalse(r["ok"])
        self.assertIn(L.BASALT_EXTERNAL_MSG, r["message"])
        self.assertEqual(self.killed, [])


class BasaltUpdateDownload(unittest.TestCase):
    """29.12. (Basalt-Update, Abschnitt 1): basalt_update_download laedt nur von
    github.com/jesdga95/basalt, prueft Groesse und SHA-256 und entpackt nur sichere Eintraege.
    Kein echtes Netz (http_get und urlopen sind gemockt) und keine echten Downloads: die Zip-
    Dateien werden in Temp-Ordnern gebaut. Es wird nie installiert."""

    VERSION = "0.12.0"

    def setUp(self):
        self.addCleanup(setattr, L, "http_get", L.http_get)
        self.addCleanup(setattr, L.urllib.request, "urlopen", L.urllib.request.urlopen)

    def _stage(self) -> Path:
        d = Path(tempfile.mkdtemp(prefix="basalt-upd-"))
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        return d

    def _release(self, *, version=None, url=None, digest=None, size=None, name=None) -> dict:
        version = version or self.VERSION
        asset = {"name": name or f"basalt-v{version}-windows-x64.zip",
                 "browser_download_url": url or f"https://github.com/jesdga95/basalt/releases/download/v{version}/basalt-v{version}-windows-x64.zip"}
        if digest is not None:
            asset["digest"] = digest
        if size is not None:
            asset["size"] = size
        return {"tag_name": "v" + version, "assets": [asset]}

    def _serve(self, data: bytes | None, forbidden: bool = False) -> list:
        """Mock the download; forbidden=True makes any download attempt a test failure."""
        calls = []

        def fake_urlopen(req, *a, **kw):
            calls.append(req)
            if forbidden:
                raise AssertionError("must not download")

            class Resp:
                def __init__(self, buf):
                    self._buf = buf

                def read(self, n=-1):
                    return self._buf.read(n)

                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    return False

            return Resp(io.BytesIO(data))

        L.urllib.request.urlopen = fake_urlopen
        return calls

    def _zip(self, entries: dict[str, str]) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name, content in entries.items():
                zf.writestr(name, content)
        return buf.getvalue()

    def _mock_api(self, rel: dict) -> None:
        L.http_get = lambda *a, **k: (200, json.dumps(rel))

    def test_success(self):
        inner = f"basalt-v{self.VERSION}-windows-x64/"
        data = self._zip({inner + "bin/basalt.exe": "MZ", inner + "README.md": "hi", inner + "lib/x.dll": "y"})
        self._mock_api(self._release(digest="sha256:" + hashlib.sha256(data).hexdigest(), size=len(data)))
        calls = self._serve(data)
        st = self._stage()
        r = L.basalt_update_download(st)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["version"], self.VERSION)
        self.assertTrue((Path(r["root"]) / "bin" / "basalt.exe").is_file())
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].full_url.startswith("https://github.com/jesdga95/basalt/releases/download/"))

    def test_wrong_hash_aborts_and_removes_partial_file(self):
        data = self._zip({"basalt-v0.12.0-windows-x64/bin/basalt.exe": "MZ"})
        self._mock_api(self._release(digest="sha256:" + hashlib.sha256(b"falsch").hexdigest(), size=len(data)))
        self._serve(data)
        st = self._stage()
        r = L.basalt_update_download(st)
        self.assertFalse(r["ok"])
        self.assertIn("Pruefsumme", r["message"])
        self.assertEqual(list(st.iterdir()), [])   # nur die eigene Teildatei waer da: sie ist weg

    def test_missing_digest_is_refused_before_download(self):
        self._mock_api(self._release())   # kein digest-Feld
        calls = self._serve(None, forbidden=True)
        st = self._stage()
        r = L.basalt_update_download(st)
        self.assertFalse(r["ok"])
        self.assertIn("SHA-256", r["message"])
        self.assertEqual(calls, [])

    def test_foreign_download_url_is_refused_before_download(self):
        self._mock_api(self._release(url="https://evil.example/basalt.zip",
                                     digest="sha256:" + "0" * 64, size=1))
        calls = self._serve(None, forbidden=True)
        st = self._stage()
        r = L.basalt_update_download(st)
        self.assertFalse(r["ok"])
        self.assertIn("github.com/jesdga95/basalt", r["message"])
        self.assertEqual(calls, [])

    def test_path_traversal_entry_extracts_nothing(self):
        data = self._zip({"../escaped.txt": "x", "ok.txt": "y"})
        self._mock_api(self._release(digest="sha256:" + hashlib.sha256(data).hexdigest(), size=len(data)))
        self._serve(data)
        st = self._stage()
        r = L.basalt_update_download(st)
        self.assertFalse(r["ok"])
        self.assertIn("nicht erlaubt", r["message"])
        self.assertFalse((st / "extract").exists())     # nichts entpackt
        self.assertFalse((st / "escaped.txt").exists())

    def test_absolute_entry_extracts_nothing(self):
        data = self._zip({"C:/abs.txt": "x", "rel.txt": "y"})
        self._mock_api(self._release(digest="sha256:" + hashlib.sha256(data).hexdigest(), size=len(data)))
        self._serve(data)
        st = self._stage()
        r = L.basalt_update_download(st)
        self.assertFalse(r["ok"])
        self.assertIn("nicht erlaubt", r["message"])
        self.assertFalse((st / "extract").exists())

    def test_missing_bin_basalt_exe(self):
        data = self._zip({"basalt-v0.12.0-windows-x64/notes.txt": "x"})
        self._mock_api(self._release(digest="sha256:" + hashlib.sha256(data).hexdigest(), size=len(data)))
        self._serve(data)
        st = self._stage()
        r = L.basalt_update_download(st)
        self.assertFalse(r["ok"])
        self.assertIn("bin/basalt.exe", r["message"])


class BasaltUpdateInstall(unittest.TestCase):
    """29.12. (Basalt-Update, Abschnitt 2): basalt_update_install setzt den neuen Stand in ein
    temporäres TEST-basalt_root ein — nie in das echte. Gesichert wird vor dem Uebernehmen,
    bei Fehlern zurueckgestellt. Prozesse, Strata, run, _exe_version und shutil.which sind
    gemockt; es laeuft nichts echtes."""

    VERSION = "0.12.0"

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="basalt-inst-root-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / "bin").mkdir()
        (self.root / "bin" / "basalt.exe").write_bytes(b"OLD")
        for name in ("BASALT_ROOT", "BASALT_CUDA", "processes", "strata_model", "run", "_exe_version"):
            self.addCleanup(setattr, L, name, getattr(L, name))
        self.addCleanup(setattr, shutil, "which", shutil.which)
        L.BASALT_ROOT = self.root
        L.BASALT_CUDA = self.root / "cuda-libs"
        L.processes = lambda: []
        L.strata_model = lambda: {"serving": False, "app_running": False}
        self.runs = []
        self.run_fail = []   # Kommando-Teile; jeder Eintrag laesst den ersten Treffer scheitern
        L.run = self._fake_run

        def fake_exe_version(path):
            try:
                data = Path(path).read_bytes()
            except OSError:
                return None
            return {b"OLD": "0.11.0", b"NEW": self.VERSION}.get(data)

        L._exe_version = fake_exe_version
        shutil.which = lambda name: None   # Standard: kein uv vorhanden

    def _fake_run(self, cmd, timeout=120, env=None, cwd=None):
        self.runs.append((list(cmd), timeout, env, cwd))
        joined = " ".join(str(c) for c in cmd)
        for i, pat in enumerate(self.run_fail):
            if pat in joined:
                self.run_fail.pop(i)   # nur der erste Treffer scheitert, danach gelingt es
                return (1, "Fehler")
        return (0, "ok")

    def _new(self, files: dict[str, bytes]) -> Path:
        d = Path(tempfile.mkdtemp(prefix="basalt-inst-new-"))
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        for rel, data in files.items():
            p = d / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        return d

    def _snapshot(self) -> dict[str, bytes]:
        """Alle Dateien unterhalb von root (Sicherungsordner ausgenommen), als Pfad -> Inhalt."""
        out = {}
        for p in sorted(self.root.rglob("*")):
            if p.is_file() and not any(x.startswith("backup-v") for x in p.relative_to(self.root).parts):
                out[p.relative_to(self.root).as_posix()] = p.read_bytes()
        return out

    def _backups(self) -> list[Path]:
        return [p for p in self.root.iterdir() if p.is_dir() and p.name.startswith("backup-v")]

    def test_only_top_level_user_folders_are_protected(self):
        # 29.12.: serve/models/ is program code; it stayed old and broke every Basalt 0.12.0 request
        for rel in ("models/a.basalt", "Models/sub/x.txt", ".venv/x.py", "cuda-libs/a.dll", "backup-v1/bin/basalt.exe",
                    "basalt_config.json", "basalt_config.qwen4.json", "basalt-model.py", "last-model.txt"):
            self.assertTrue(L._basalt_update_protected(Path(rel)), rel)
        for rel in ("serve/models/qwen4.py", "docs/models/index.md", "serve/models/__init__.py", "bin/basalt.exe",
                    "docs/basalt_config.example.json", "uv.lock"):
            self.assertFalse(L._basalt_update_protected(Path(rel)), rel)

    def test_success_protected_untouched_extra_dll_kept(self):
        # Vorbestand: eigene Dateien und eine extra cublas-DLL, die nicht im Archiv steht
        (self.root / "models").mkdir()
        (self.root / "models" / "m.basalt").write_bytes(b"MODEL")
        (self.root / "basalt_config.json").write_bytes(b"CFG")
        (self.root / "basalt-model.py").write_bytes(b"HELPER")
        (self.root / "bin" / "cublas64_13.dll").write_bytes(b"DLL")
        before = self._snapshot()
        new = self._new({"bin/basalt.exe": b"NEW", "bin/other.exe": b"X",
                         "lib.txt": b"Y", "basalt_config.json": b'{"new": 1}',
                         "models/x.basalt": b"M", "basalt-model.py": b"new",
                         "cuda-libs/cuda.dll": b"C"})
        r = L.basalt_update_install(new, self.VERSION)
        self.assertTrue(r["ok"], r)
        self.assertFalse(r["rolled_back"])
        self.assertTrue(Path(r["backup"]).is_dir())
        after = self._snapshot()
        # Uebernommen wurde nur, was im Archiv stand und nicht geschuetzt ist
        self.assertEqual(after["bin/basalt.exe"], b"NEW")
        self.assertEqual(after["bin/other.exe"], b"X")
        self.assertEqual(after["lib.txt"], b"Y")
        # Geschuetzt bleibt unveraendert, Extra-Dateien bleiben erhalten
        self.assertEqual(after["basalt_config.json"], b"CFG")
        self.assertEqual(after["basalt-model.py"], b"HELPER")
        self.assertEqual(after["models/m.basalt"], b"MODEL")
        self.assertNotIn("models/x.basalt", after)
        self.assertNotIn("cuda-libs/cuda.dll", after)
        self.assertEqual(after["bin/cublas64_13.dll"], b"DLL")
        # Sicherung enthaelt die fruehere basalt.exe
        bak = self._backups()[0] / "bin" / "basalt.exe"
        self.assertEqual(bak.read_bytes(), b"OLD")
        # --help lief mit BASALT_CUDA vor PATH (gleicher Schluessel wie beim Serverstart)
        help_runs = [c for c in self.runs if c[0][-1] == "--help"]
        self.assertEqual(len(help_runs), 1)
        env = help_runs[0][2]
        path_key = next(k for k in env if k.upper() == "PATH")
        self.assertTrue(env[path_key].startswith(str(L.BASALT_CUDA)))

    def test_verify_failure_restores_original(self):
        before = self._snapshot()
        new = self._new({"bin/basalt.exe": b"NEW", "neu.txt": b"N"})
        r = L.basalt_update_install(new, "0.99.0")   # erwartete Version passt nicht
        self.assertFalse(r["ok"])
        self.assertIn("Version", r["message"])
        self.assertTrue(r["rolled_back"])
        self.assertEqual(self._snapshot(), before)   # exakt alter Zustand

    def test_write_error_midway_restores_original(self):
        (self.root / "blocked.txt").write_bytes(b"B")
        before = self._snapshot()
        new = self._new({"aaa.txt": b"1", "blocked.txt": b"x", "bbb.txt": b"2"})
        real_copy2 = shutil.copy2

        def flaky(src, dst, **kw):
            #nur beim Uebernehmen (Quelle aus dem neuen Ordner) scheitern, nicht bei der Sicherung
            if str(dst).endswith("blocked.txt") and "basalt-inst-new-" in str(src):
                raise OSError("gesperrt")
            return real_copy2(src, dst, **kw)

        self.addCleanup(setattr, shutil, "copy2", shutil.copy2)
        shutil.copy2 = flaky
        r = L.basalt_update_install(new, self.VERSION)
        self.assertFalse(r["ok"])
        self.assertTrue(r["rolled_back"])
        self.assertIn("Sicherung", r["message"])
        after = self._snapshot()
        self.assertEqual(after, before)   # aaa.txt wieder weg, blocked.txt unveraendert

    def test_refused_while_basalt_running(self):
        before = self._snapshot()
        L.processes = lambda: [{"ProcessId": 1, "Name": "basalt.exe",
                                "ExecutablePath": str(self.root / "bin" / "basalt.exe"),
                                "ParentProcessId": 0}]
        new = self._new({"bin/basalt.exe": b"NEW"})
        r = L.basalt_update_install(new, self.VERSION)
        self.assertFalse(r["ok"])
        self.assertIn("Basalt läuft", r["message"])
        self.assertEqual(self._snapshot(), before)
        self.assertEqual(self._backups(), [])   # nichts angelegt

    def test_refused_while_strata_running(self):
        before = self._snapshot()
        L.strata_model = lambda: {"serving": False, "app_running": True}
        new = self._new({"bin/basalt.exe": b"NEW"})
        r = L.basalt_update_install(new, self.VERSION)
        self.assertFalse(r["ok"])
        self.assertIn("Strata läuft", r["message"])
        self.assertEqual(self._snapshot(), before)
        self.assertEqual(self._backups(), [])

    def test_uv_needed_but_missing_changes_nothing(self):
        (self.root / "uv.lock").write_bytes(b"old")
        before = self._snapshot()
        new = self._new({"bin/basalt.exe": b"NEW", "uv.lock": b"new"})
        r = L.basalt_update_install(new, self.VERSION)   # shutil.which -> None (setUp)
        self.assertFalse(r["ok"])
        self.assertIn("uv", r["message"])
        self.assertEqual(self._snapshot(), before)
        self.assertEqual(self._backups(), [])
        self.assertEqual(self.runs, [])

    def test_uv_sync_failure_rolls_back(self):
        (self.root / "uv.lock").write_bytes(b"old")
        before = self._snapshot()
        shutil.which = lambda name: "C:/fake/uv.exe"
        self.run_fail.append("sync")   # der erste uv sync scheitert, der beim Zuruecksetzen gelingt
        new = self._new({"bin/basalt.exe": b"NEW", "uv.lock": b"new", "neu.txt": b"N"})
        r = L.basalt_update_install(new, self.VERSION)
        self.assertFalse(r["ok"])
        self.assertIn("uv sync", r["message"])
        self.assertTrue(r["rolled_back"])
        self.assertEqual(self._snapshot(), before)   # uv.lock und basalt.exe wieder alt, neu.txt weg
        syncs = [c for c in self.runs if "sync" in " ".join(str(x) for x in c[0])]
        self.assertEqual(len(syncs), 2)              # einmal fehlgeschlagen, einmal beim Zuruecksetzen


class BasaltUpdateAction(unittest.TestCase):
    """29.12. (Basalt-Update, Abschnitt 3): act_basalt_update (guenste Ablehnungen zuerst,
    atomarer gemeinsamer Antrag mit dem Strata-Update, Staging-Ordner immer entfernt,
    updates_check ohne Force), Start-Ablehnung waehrend eines laufenden Updates,
    Übersetzungen und UI-Texte. Kein echtes Netz, kein echtes Update: alles gemockt."""

    VERSION = "0.12.0"

    def setUp(self):
        saved = (L._UPDATE_RUN["engine"], L._UPDATE_RUN["step"])
        L._UPDATE_RUN.update(engine="", step="")
        def restore():
            L._UPDATE_RUN.update(engine=saved[0], step=saved[1])
        self.addCleanup(restore)
        for name in ("strata_model", "listeners", "processes", "basalt_update_download",
                     "basalt_update_install", "updates_check", "run", "_x", "stop_basalt_tree"):
            self.addCleanup(setattr, L, name, getattr(L, name))

    def _idle(self):
        """Keine Engine laeuft: die guensten Ablehnungen lassen durch."""
        L.strata_model = lambda: {"serving": False, "app_running": False, "model": None}
        L.listeners = lambda: set()
        L.processes = lambda: []

    def test_action_registered_admin_only(self):
        self.assertIn("basalt_update", L.ACTIONS)
        self.assertTrue(L.role_allows("admin", "basalt_update"))
        self.assertFalse(L.role_allows("family", "basalt_update"))   # nie fuer Familie
        self.assertNotIn("basalt_update", L.FAMILY_MODEL_ACTIONS)
        self.assertNotIn("basalt_update", L.DRY_AWARE)               # wie strata_update: genereller DRY-Plan

    def test_refused_while_basalt_running(self):
        self._idle()
        L.listeners = lambda: {8080}
        calls = []
        L.basalt_update_download = lambda *a, **k: calls.append(1)
        r = L.act_basalt_update()
        self.assertFalse(r["ok"])
        self.assertIn("Basalt läuft", r["message"])
        self.assertEqual(calls, [])                                   # nichts heruntergeladen
        self.assertEqual(L.update_running(), {"engine": "", "step": ""})

    def test_refused_while_strata_running(self):
        self._idle()
        L.strata_model = lambda: {"serving": True, "app_running": False, "model": None}
        calls = []
        L.basalt_update_download = lambda *a, **k: calls.append(1)
        r = L.act_basalt_update()
        self.assertFalse(r["ok"])
        self.assertIn("Strata läuft", r["message"])
        self.assertEqual(calls, [])
        self.assertEqual(L.update_running(), {"engine": "", "step": ""})

    def test_concurrent_update_refused_and_not_stolen(self):
        self._idle()
        L._UPDATE_RUN.update(engine="strata", step="Installation")
        calls = []
        L.basalt_update_download = lambda *a, **k: calls.append(1)
        r = L.act_basalt_update()
        self.assertFalse(r["ok"])
        self.assertIn("Strata", r["message"])
        self.assertEqual(calls, [])
        self.assertEqual(L._UPDATE_RUN["engine"], "strata")          # Antrag nicht uebernommen

    def test_success_flow_staging_removed_and_check_without_force(self):
        self._idle()
        seen = {}
        steps = []

        def fake_dl(staging):
            seen["staging"] = Path(staging)
            steps.append(L.update_running().get("step"))
            self.assertEqual(L.update_running()["engine"], "basalt")  # Antrag waehrend des Laufs gesetzt
            return {"ok": True, "message": "Basalt heruntergeladen.", "version": self.VERSION,
                    "root": str(seen["staging"])}

        L.basalt_update_download = fake_dl
        L.basalt_update_install = lambda root, version: {
            "ok": True, "message": f"Basalt {version} installiert.", "backup": None, "rolled_back": False}
        chk = []
        L.updates_check = lambda force=False: chk.append(force)
        r = L.act_basalt_update()
        self.assertTrue(r["ok"], r)
        self.assertEqual(chk, [False])                                # ohne Force: respektiert updates.enabled
        self.assertFalse(seen["staging"].exists())                    # Staging-Ordner immer entfernt
        self.assertEqual(steps[0], "Download")
        self.assertEqual(L.update_running(), {"engine": "", "step": ""})

    def test_install_failure_removes_staging_and_skips_check(self):
        self._idle()
        seen = {}

        def fake_dl(staging):
            seen["staging"] = Path(staging)
            return {"ok": True, "message": "x", "version": self.VERSION, "root": str(seen["staging"])}

        L.basalt_update_download = fake_dl
        L.basalt_update_install = lambda root, version: {
            "ok": False, "message": "kaputt.", "backup": None, "rolled_back": False}
        chk = []
        L.updates_check = lambda force=False: chk.append(force)
        r = L.act_basalt_update()
        self.assertFalse(r["ok"])
        self.assertEqual(chk, [])                                     # nach Fehler keine Pruefung
        self.assertFalse(seen["staging"].exists())
        self.assertEqual(L.update_running(), {"engine": "", "step": ""})

    def test_flag_cleared_after_exception(self):
        self._idle()

        def boom(staging):
            raise RuntimeError("boom")

        L.basalt_update_download = boom
        with self.assertRaises(RuntimeError):
            L.act_basalt_update()
        self.assertEqual(L.update_running(), {"engine": "", "step": ""})   # try/finally rueumt auf

    def test_start_refused_during_update_both_engines(self):
        self._idle()
        L._UPDATE_RUN.update(engine="basalt", step="Installation")
        L.run = lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not run"))
        r = L.act_basalt("start", "x.basalt")
        self.assertFalse(r["ok"])
        self.assertIn("Basalt-Update läuft", r["message"])
        r = L.act_strata("start")
        self.assertFalse(r["ok"])
        self.assertIn("Basalt-Update läuft", r["message"])
        # Stoppen bleibt auch waehrend des Updates erlaubt
        L.stop_basalt_tree = lambda: "Basalt gestoppt."
        r = L.act_basalt("stop", None)
        self.assertTrue(r["ok"])

    def test_update_state_helpers(self):
        self.assertEqual(L.update_running(), {"engine": "", "step": ""})
        self.assertIsNone(L._update_claim("basalt"))
        self.assertEqual(L.update_running(), {"engine": "basalt", "step": ""})
        self.assertIsNotNone(L._update_claim("strata"))               # zweiter Antrag: Ablehnung
        self.assertEqual(L.update_running()["engine"], "basalt")
        L._update_step("Installation")
        self.assertEqual(L.update_running()["step"], "Installation")
        self.assertIsNotNone(L._update_busy_message())
        L._update_release()
        self.assertEqual(L.update_running(), {"engine": "", "step": ""})
        self.assertIsNone(L._update_busy_message())
        self.assertIsNone(L._update_claim("strata"))                  # wieder frei
        L._update_release()

    def test_strata_update_claims_and_releases_shared_state(self):
        dummy = TMP / "strata-cmd-abschnitt3.cmd"
        dummy.write_text("", encoding="utf-8")
        self._idle()
        L._x = lambda p: dummy
        L.run = lambda *a, **k: (0, "ok")
        chk = []
        L.updates_check = lambda force=False: chk.append(force)
        r = L.act_strata_update()
        self.assertTrue(r["ok"], r)
        self.assertEqual(chk, [False])
        self.assertEqual(L.update_running(), {"engine": "", "step": ""})
        # laufendes Strata-Update blockiert den Basalt-Update-Antrag
        seen_step = {}

        def slow_run(*a, **k):
            seen_step.update(L.update_running())
            return (0, "ok")

        L.run = slow_run
        r = L.act_strata_update()
        self.assertTrue(r["ok"], r)
        self.assertEqual(seen_step["engine"], "strata")
        self.assertEqual(seen_step["step"], "Installation")

    def test_translations_new_messages(self):
        cases = [
            ("Basalt-Update läuft – bitte zuerst abwarten.",
             "Basalt update is running - please wait for it to finish."),
            ("Strata-Update läuft – bitte zuerst abwarten.",
             "Strata update is running - please wait for it to finish."),
            ("Der Staging-Ordner existiert nicht.", "The staging folder does not exist."),
            ("Der Staging-Ordner ist nicht leer.", "The staging folder is not empty."),
            ("GitHub hat mit Code 403 geantwortet.", "GitHub answered with code 403."),
            ("Die Versionsangabe der Veroeffentlichung ist ungueltig.", "The release version is invalid."),
            ("Keine Windows-Datei (basalt-v0.12.0-windows-x64.zip) im Release gefunden.",
             "No Windows file (basalt-v0.12.0-windows-x64.zip) found in the release."),
            ("Der Release-Eintrag hat keine gueltige SHA-256-Pruefsumme (digest).",
             "The release entry has no valid SHA-256 digest."),
            ("Die Download-URL kommt nicht von github.com/jesdga95/basalt.",
             "The download URL does not come from github.com/jesdga95/basalt."),
            ("Der Download ist abgebrochen (zu gross, Netzwerkfehler oder Zeitueberschreitung).",
             "The download was aborted (too large, network error or timeout)."),
            ("Dateigroesse passt nicht (10 von 20 Byte). Der Download wurde verworfen.",
             "File size does not match (10 of 20 bytes). The download was discarded."),
            ("Pruefsumme passt nicht. Der Download wurde verworfen.",
             "Checksum does not match. The download was discarded."),
            ("Das Archiv hat zu viele Eintraege.", "The archive has too many entries."),
            ("Das Archiv ist nach dem Entpacken zu gross.", "The archive is too large after extraction."),
            ("Der Eintrag '../evil' im Archiv ist nicht erlaubt. Es wurde nichts entpackt.",
             "Entry '../evil' in the archive is not allowed. Nothing was extracted."),
            ("Die Datei ist kein gueltiges Zip-Archiv.", "The file is not a valid zip archive."),
            ("Das Archiv konnte nicht entpackt werden.", "The archive could not be extracted."),
            ("Im Archiv wurde kein bin/basalt.exe gefunden.", "No bin/basalt.exe found in the archive."),
            ("Basalt 0.12.0 heruntergeladen und entpackt.", "Basalt 0.12.0 downloaded and extracted."),
            ("Basalt-Update-Download fehlgeschlagen (OSError).", "Basalt update download failed (OSError)."),
            ("Basalt wurde nicht in basalt_root gefunden (bin/basalt.exe fehlt). Es wurde nichts geaendert.",
             "Basalt was not found in basalt_root (bin/basalt.exe missing). Nothing was changed."),
            ("Der neue Basalt-Ordner konnte nicht gelesen werden. Es wurde nichts geaendert.",
             "The new Basalt folder could not be read. Nothing was changed."),
            ("Im neuen Stand sind keine installierbaren Dateien. Es wurde nichts geaendert.",
             "The new version has no installable files. Nothing was changed."),
            ("Der freie Speicher konnte nicht gelesen werden. Es wurde nichts geaendert.",
             "The free disk space could not be read. Nothing was changed."),
            ("Nicht genug Speicher frei (100 MB frei, mindestens 200 MB noetig). Es wurde nichts geaendert.",
             "Not enough free space (100 MB free, at least 200 MB needed). Nothing was changed."),
            ("uv.lock hat sich geaendert, aber uv wurde nicht gefunden. Es wurde nichts geaendert.",
             "uv.lock changed, but uv was not found. Nothing was changed."),
            ("lib/x.dll ist im Zielordner kein Datei-Update moeglich. Es wurde nichts geaendert.",
             "lib/x.dll cannot be updated as a file in the target folder. Nothing was changed."),
            ("Die Sicherung konnte nicht angelegt werden. Es wurde nichts geaendert.",
             "The backup could not be created. Nothing was changed."),
            ("uv sync nach dem Zuruecksetzen schlug fehl.", "uv sync after the rollback failed."),
            ("Rueckgaengig gemacht.", "Rolled back."),
            ("ACHTUNG: Zuruecksetzen unvollstaendig, bitte Sicherung von Hand zurueckkopieren.",
             "WARNING: rollback incomplete, please copy the backup back by hand."),
            ("Beim Uebernehmen ist ein Fehler aufgetreten (z. B. gesperrte Datei).",
             "An error occurred while copying (e.g. a locked file)."),
            ("uv sync ist fehlgeschlagen (Code 3).", "uv sync failed (code 3)."),
            ("Nach dem Update hat die Basalt-Version nicht den erwarteten Stand (0.11.0 statt 0.12.0).",
             "After the update, the Basalt version is not the expected one (0.11.0 instead of 0.12.0)."),
            ("basalt.exe --help endete mit Code 1.", "basalt.exe --help ended with code 1."),
            ("Unerwarteter Fehler beim Update (KeyError).", "Unexpected error during the update (KeyError)."),
            ("Basalt-Update-Installation fehlgeschlagen (OSError).",
             "Basalt update installation failed (OSError)."),
            ("Basalt 0.12.0 installiert. Sicherung: C:\\tmp\\backup-v0.11.0.",
             "Basalt 0.12.0 installed. Backup: C:\\tmp\\backup-v0.11.0."),
            ("Rueckgaengig gemacht. Sicherung: C:\\tmp\\b.",
             "Rolled back. Backup: C:\\tmp\\b."),
            # Schritt-Woerter fuer die UI (Download/Installation sind im Englischen gleich)
            ("Prüfung", "Check"),
            ("Download", "Download"),
            ("Installation", "Installation"),
        ]
        for de, en in cases:
            self.assertEqual(L.tr(de, "en"), en, de)
            self.assertEqual(L.tr(de, "de"), de)                      # Deutsch bleibt unveraendert

    def test_ui_strings_basalt_update(self):
        html = (Path(__file__).resolve().parents[1] / "ui" / "index.html").read_text(encoding="utf-8")
        for k in ("upd_running", "c_upd_basalt"):
            self.assertEqual(html.count(k + ":"), 2)                  # beide i18n-Woerterbuecher
        for needle in ('data-act="basalt_update" data-confirm="c_upd_basalt"', 'id="basaltUpdateBtn"',
                       'id="basaltUpdBusy"', 'id="strataUpdBusy"',
                       "s.update_running", "urEng", 'updRow("basaltUpd"'):
            self.assertIn(needle, html)
        # die Frage nennt die Sicherung
        self.assertIn("Sicherung angelegt", html)
        self.assertIn("A backup is made first", html)


class UpdatesControlSplit(unittest.TestCase):
    """29.12.: Strata Control wird separat von der Desktop-App geprueft (eigene Payload-Felder,
    Asset aus dem schon geladenen Release-JSON, kein zweiter Antrag); updates.basalt schaltet nur
    den Basalt-Teil ab (kein Antrag, Knopf weg, Aktion verweigert). dazu die Übersetzungen und
    der Reset ohne Config-Datei. Komplett offline: kein echtes Netz, keine Prozesse,
    LOCALAPPDATA wird pro Test in ein Temp-Verzeichnis gebogen."""

    def setUp(self):
        for name in ("http_get", "_exe_version", "UPDATES_ENABLED", "UPDATES_BASALT",
                     "basalt_update_download", "basalt_reset_values", "basalt_config_entry",
                     "threading"):
            self.addCleanup(setattr, L, name, getattr(L, name))
        saved_engines = json.loads(json.dumps(L._UPDATES["engines"]))   # tief, damit geaenderte
        saved_checked = L._UPDATES["checked_at"]                        # Inner dicts zurueck koennen

        def restore():
            L._UPDATES["engines"].clear()
            L._UPDATES["engines"].update(saved_engines)
            L._UPDATES["checked_at"] = saved_checked
            p = TMP / "config.json"
            try:
                c = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                return
            if isinstance(c, dict) and "updates" in c:
                c.pop("updates", None)
                p.write_text(json.dumps(c), encoding="utf-8")
        self.addCleanup(restore)

    def _la(self, tree=None):
        """LOCALAPPDATA in ein frisches Temp-Verzeichnis legen; optional den Control-Baum anlegen
        {versionsordner: hat-VERSION-Datei}. Gibt den Control-Pfad zurueck (oder None)."""
        d = Path(tempfile.mkdtemp(prefix="locaidash-la-", dir=str(TMP)))
        ctl = d / "Strata" / "components" / "control"
        for name, has_version in (tree or {}).items():
            (ctl / name).mkdir(parents=True)
            if has_version:
                (ctl / name / "VERSION").write_text(name, encoding="utf-8")
        saved = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = str(d)

        def restore():
            if saved is None:
                os.environ.pop("LOCALAPPDATA", None)
            else:
                os.environ["LOCALAPPDATA"] = saved
        self.addCleanup(restore)
        return ctl

    def test_control_local_detection(self):
        """nur Ordner mit Ziffern+Punkten und VERSION-Datei zaehlen; numerisch hoechste gewinnt;
        active.json zeigt auf die aktive Version, kaputte Zeiger fallen zurueck."""
        ctl = self._la({"0.1.96": True, "0.1.100": True, "latest": True,
                        "0.1.96-beta": False, "v0.1.97": True, "0.1": True})
        # "latest"/"v0.1.97"/"0.1.96-beta" passen nicht aufs Muster; ohne VERSION zählt der
        # Ordner nicht; numerisch: 0.1.100 > 0.1.96 > 0.1
        self.assertEqual(L._strata_control_local(), "0.1.100")
        # Zeiger gewinnt gegen den hoechsten Ordner
        (ctl / "active.json").write_text('{"version": "0.1.96", "folder": "0.1.96"}', encoding="utf-8")
        self.assertEqual(L._strata_control_local(), "0.1.96")
        # Zeiger auf eine Version ohne VERSION-Datei -> zurueck auf den hoechsten gueltigen
        (ctl / "active.json").write_text('{"version": "9.9.9", "folder": "9.9.9"}', encoding="utf-8")
        self.assertEqual(L._strata_control_local(), "0.1.100")
        # kaputtes JSON im Zeiger -> ebenfalls zurueck
        (ctl / "active.json").write_text("kaputt", encoding="utf-8")
        self.assertEqual(L._strata_control_local(), "0.1.100")

    def test_control_local_missing_folder(self):
        """kein Strata ueberhaupt -> None (die Desktop-App ist dann evtl. nicht installiert)."""
        self._la()
        self.assertIsNone(L._strata_control_local())

    def test_control_latest_from_assets(self):
        """neueste Control-Version aus den Assets des schon geladenen Release-JSON;
        fremde Namen, andere Architektur und nuichtige Eintraege werden ignoriert."""
        rel = {"assets": [
            {"name": "strata-control-0.1.96-windows-x86_64.zip"},
            {"name": "strata-control-0.1.100-windows-x86_64.zip"},
            {"name": "strata-control-latest-windows-x86_64.zip"},      # keine Ziffer -> ignoriert
            {"name": "strata-control-0.1.100-windows-arm64.zip"},      # falsche Architektur
            {"name": "strata-desktop-0.1.0.zip"},
            "noeintrag-kein-dict",
        ]}
        self.assertEqual(L._strata_control_latest(rel), "0.1.100")
        self.assertIsNone(L._strata_control_latest({"assets": [{"name": "strata-desktop-1.zip"}]}))
        self.assertIsNone(L._strata_control_latest({}))
        self.assertIsNone(L._strata_control_latest(None))

    def _engine(self, tag, assets, local, code=200):
        """_updates_check_engine("strata", ...) mit einem frisch erfundenen Release-JSON."""
        def fake(url, *a, **k):
            return (code, json.dumps({"tag_name": tag, "assets": assets}))
        L.http_get = fake
        L._updates_check_engine("strata", local)
        return L._UPDATES["engines"]["strata"]

    def test_payload_control_app_combinations(self):
        """control_update/app_update unabhaengig voneinander; ohne Control-Asset bleibt
        control_update null (die UI faellt dann auf das bisherige Verhalten zurueck)."""
        self._la({"0.1.96": True})
        # Control neuer, Desktop-App gleich alt -> nur Control-Update
        info = self._engine("v0.1.90", [{"name": "strata-control-0.1.97-windows-x86_64.zip"}], "0.1.90")
        self.assertEqual(info["control_local"], "0.1.96")
        self.assertEqual(info["control_latest"], "0.1.97")
        self.assertTrue(info["control_update"])
        self.assertFalse(info["app_update"])
        self.assertFalse(info["update"])
        # Control gleich alt, Desktop-App neuer -> nur App-Hinweis
        info = self._engine("v0.2.0", [{"name": "strata-control-0.1.96-windows-x86_64.zip"}], "0.1.90")
        self.assertFalse(info["control_update"])
        self.assertTrue(info["app_update"])
        self.assertTrue(info["update"])
        # beide gleich alt -> nichts zu tun
        info = self._engine("v0.1.90", [{"name": "strata-control-0.1.96-windows-x86_64.zip"}], "0.1.90")
        self.assertFalse(info["control_update"])
        self.assertFalse(info["app_update"])
        # Release ohne Control-Asset -> control_update null, altes Flag laeuft weiter
        info = self._engine("v0.2.0", [{"name": "strata-desktop-1.zip"}], "0.1.90")
        self.assertIsNone(info["control_update"])
        self.assertIsNone(info["control_latest"])
        self.assertTrue(info["update"])
        # Desktop-_exe fehlt, Control bekannt -> Control funktioniert trotzdem
        info = self._engine("v9.9.9", [{"name": "strata-control-0.1.97-windows-x86_64.zip"}], None)
        self.assertEqual(info["control_local"], "0.1.96")
        self.assertTrue(info["control_update"])
        self.assertFalse(info["app_update"])       # ohne lokale exe kein App-Urteil
        self.assertFalse(info["update"])
        # Control unbekannt (keine Ordner) -> control_update null
        ctl = self._la()
        info = self._engine("v0.2.0", [{"name": "strata-control-0.1.97-windows-x86_64.zip"}], "0.1.90")
        self.assertIsNone(info["control_local"])
        self.assertIsNone(info["control_update"])

    def test_check_skips_basalt_when_switch_off(self):
        """updates.basalt aus: kein Antrag fuer Basalt, Strata wird weiter geprueft,
        die lokale Basalt-Version bleibt sichtbar, ein alter Update-Hinweis faellt weg."""
        self._la()
        L._exe_version = lambda p: "0.1.0"
        calls = []

        def fake(url, *a, **k):
            calls.append(url)
            return (200, '{"tag_name": "v9.9.9", "assets": []}')
        L.http_get = fake
        L.UPDATES_ENABLED = True
        L.UPDATES_BASALT = False
        L._UPDATES["engines"]["basalt"] = {"local": "0.1.0", "latest": "8.0", "update": True, "url": None}
        L.updates_check(force=True)
        self.assertTrue(calls)
        self.assertTrue(all("jesdga95" not in u for u in calls))       # kein Basalt-Antrag
        self.assertTrue(any("Niko1221" in u for u in calls))           # Strata bleibt
        pay = L.updates_payload()
        self.assertFalse(pay["basalt"])
        self.assertEqual(pay["engines"]["basalt"]["local"], "0.1.0")   # Version bleibt sichtbar
        self.assertFalse(pay["engines"]["basalt"]["update"])           # alter Hinweis weg
        self.assertIsNone(pay["engines"]["basalt"]["latest"])

    def test_toggle_basalt(self):
        """Schalter an/aus: Typ wird geprueft, config.json bekommt updates.basalt,
        nur der Basalt-Hinweis faellt weg, Strata bleibt; Anschalten startet die Pruefung
        nur wenn updates.enabled an ist. {"enabled": bool} funktioniert wie bisher."""
        L.UPDATES_ENABLED = True
        L.UPDATES_BASALT = True
        self.assertFalse(L.updates_toggle({"basalt": "nein"})["ok"])
        self.assertFalse(L.updates_toggle({"basalt": 0})["ok"])
        self.assertFalse(L.updates_toggle({})["ok"])
        self.assertTrue(L.UPDATES_BASALT)                              # nichts verandert
        L._UPDATES["engines"]["basalt"] = {"local": "1", "latest": "2", "update": True, "url": None}
        L._UPDATES["engines"]["strata"] = {"local": "1", "latest": "2", "update": True,
                                           "control_update": True, "control_local": "1",
                                           "control_latest": "2", "app_update": True, "url": None}
        r = L.updates_toggle({"basalt": False}, "test")
        self.assertTrue(r["ok"], r)
        self.assertFalse(L.UPDATES_BASALT)
        self.assertFalse(L._UPDATES["engines"]["basalt"]["update"])    # nur Basalt laeuft leer
        self.assertTrue(L._UPDATES["engines"]["strata"]["update"])     # Strata unberuehrt
        self.assertTrue(L._UPDATES["engines"]["strata"]["control_update"])
        cfg = json.loads((TMP / "config.json").read_text(encoding="utf-8"))
        self.assertFalse(cfg["updates"]["basalt"])
        # Anschalten mit gemocktem Thread: Pruefung startet, weil updates.enabled an ist
        spawned = []

        class FakeThread:
            def __init__(self, target=None, kwargs=None, name=None, daemon=None):
                spawned.append((target, kwargs))

            def start(self):
                pass
        L.threading = SimpleNamespace(Thread=FakeThread)
        r = L.updates_toggle({"basalt": True}, "test")
        self.assertTrue(r["ok"], r)
        self.assertTrue(L.UPDATES_BASALT)
        self.assertEqual(len(spawned), 1)
        self.assertEqual(spawned[0][1], {"force": True})
        cfg = json.loads((TMP / "config.json").read_text(encoding="utf-8"))
        self.assertTrue(cfg["updates"]["basalt"])
        # Aus ohne Haupt-Pruefung: kein Thread
        L.UPDATES_ENABLED = False
        spawned.clear()
        r = L.updates_toggle({"basalt": True})
        self.assertTrue(r["ok"], r)
        self.assertEqual(spawned, [])
        # beide Schluessel in einem Aufruf; {"enabled": bool} allein bleibt gueltig
        L.UPDATES_ENABLED = True
        r = L.updates_toggle({"enabled": True, "basalt": False})
        self.assertTrue(r["ok"], r)
        self.assertTrue(L.UPDATES_ENABLED)
        self.assertFalse(L.UPDATES_BASALT)
        cfg = json.loads((TMP / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["updates"], {"enabled": True, "basalt": False})
        r = L.updates_toggle({"enabled": False})
        self.assertTrue(r["ok"], r)
        self.assertFalse(L.UPDATES_ENABLED)

    def test_basalt_update_refused_when_switch_off(self):
        """Aktion verweigert, bevor irgendetwas laeuft: kein Download, kein Antrag,
        und die Meldung ist uebersetzt."""
        L.UPDATES_BASALT = False
        calls = []
        L.basalt_update_download = lambda *a, **k: calls.append(1)
        r = L.act_basalt_update()
        self.assertFalse(r["ok"])
        self.assertIn("updates.basalt", r["message"])
        self.assertEqual(calls, [])
        self.assertEqual(L.update_running(), {"engine": "", "step": ""})
        self.assertEqual(
            L.tr("Basalt-Updates sind in der Konfiguration ausgeschaltet (updates.basalt).", "en"),
            "Basalt updates are switched off in the configuration (updates.basalt).")

    def test_translations_vram_and_config_paths(self):
        """die spezifischen Regeln greifen VOR der allgemeinen "Nicht gefunden: "-Regel:
        sonst bliebe der Config-Hinweis deutsch."""
        self.assertEqual(
            L.tr("Basalt: model.basalt braucht voraussichtlich etwa 1234 MiB VRAM, "
                 "frei sind 567 MiB. Vorschlaege zur Config vor dem Start.", "en"),
            "Basalt: model.basalt is expected to need about 1234 MiB VRAM, "
            "567 MiB free. Config suggestions before the start.")
        self.assertEqual(
            L.tr("Nicht gefunden: strata.cmd (Pfad 'strata_cmd' in config.json pruefen).", "en"),
            "Not found: strata.cmd (check the 'strata_cmd' path in config.json).")
        self.assertEqual(
            L.tr("Nicht gefunden: C:\\Strata-start.ps1 (Pfad 'strata_start' in config.json pruefen).", "en"),
            "Not found: C:\\Strata-start.ps1 (check the 'strata_start' path in config.json).")
        # Deutsch bleibt unveraendert
        de = "Nicht gefunden: strata.cmd (Pfad 'strata_cmd' in config.json pruefen)."
        self.assertEqual(L.tr(de, "de"), de)

    def test_basalt_reset_without_config_file(self):
        """gespeicherte Werte existieren, die Config-Datei ist aber weg: normale Fehlermeldung,
        keine AttributeError, nichts geschrieben."""
        L.basalt_reset_values = lambda m: [{"key": "vision", "current": "on", "original": "off"}]
        L.basalt_config_entry = lambda m: (None, None)
        r = L.act_basalt_reset("x.basalt")
        self.assertFalse(r["ok"])
        self.assertIn("nicht mehr gefunden", r["message"])
        self.assertEqual(
            L.tr("Die Basalt-Config fuer dieses Modell wurde nicht mehr gefunden. Es wurde nichts geaendert.", "en"),
            "The Basalt config for this model was no longer found. Nothing was changed.")

    def test_toggle_route_family_403(self):
        """der Toggle bleibt Admin-sache: die Route lehnt vor updates_toggle mit 403 ab."""
        src = inspect.getsource(L)
        i = src.index('if path == "/api/updates/toggle":')
        seg = src[i:i + 700]
        self.assertIn('ctx_role(ctx) != "admin"', seg)
        self.assertIn("403", seg)
        self.assertIn("updates_toggle(body, who)", seg)
        # Familien- und unbekannte Geraete sind "family", nur lokal ist "admin"
        self.assertEqual(L.ctx_role({"local": False, "device": {"role": "family"}}), "family")
        self.assertEqual(L.ctx_role({"local": False, "device": None}), "family")
        self.assertEqual(L.ctx_role({"local": True, "device": None}), "admin")

    def test_settings_payload_and_ui_needles(self):
        """Schalter in _BOOL_FLAGS (fail-closed), auf /settings (de+en) und im Payload;
        die UI hat die gemeinsame Entscheidung, den Hinweistext und den Admin-Gate am Reset."""
        self.assertIn(("updates", "basalt"), L._BOOL_FLAGS)
        s_de = L.settings_page("de", "n", "c", True)
        s_en = L.settings_page("en", "n", "c", True)
        for s in (s_de, s_en):
            self.assertIn('id="updBasaltChk"', s)
            self.assertIn('id="updChk"', s)
        self.assertIn("Basalt-Update anbieten", s_de)
        self.assertIn("nicht kompatibel mit der Basalt-Desktop-App", s_de)
        self.assertIn("Offer Basalt update", s_en)
        self.assertIn("does not make locAIdash compatible with the Basalt desktop app", s_en)
        pay = L.updates_payload()
        self.assertIsInstance(pay.get("basalt"), bool)
        html = (Path(__file__).resolve().parents[1] / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertEqual(html.count("upd_engine_app:"), 2)             # beide Woerterbuecher
        self.assertIn("Engine aktuell · Desktop-App: v{v} in der Strata-App aktualisieren", html)
        self.assertIn("Engine up to date · Desktop app: update to v{v} in the Strata app", html)
        self.assertIn("function updDecide(info)", html)                # gemeinsame Entscheidung
        self.assertIn('id="strataUpdNote"', html)                      # Hinweistext-Zeile
        self.assertIn("UPD.basalt === false", html)                    # Schalter versteckt die Zeile
        # Reset-Knopf steht unter einem Admin-Gate (direkt vor dem basalt_reset-Aufruf)
        i = html.index('action: "basalt_reset"')
        self.assertIn('BOOT.role === "admin"', html[max(0, i - 900):i])


class UpdatesRefreshLocal(unittest.TestCase):
    """30.12. (A14): lokale Auffrischung ohne Netz (updates_refresh_local, updates_daily_due,
    updates_loop) und der Fehler-Weg in _updates_check_engine (bekannter latest bleibt).
    Komplett offline: http_get, _exe_version, _strata_control_local und die Programmpfade sind
    gesetzt; die Signaturen nutzen echte Temp-Dateien mit verschiedenen Groessen (kein Timing)."""

    def setUp(self):
        for name in ("http_get", "_exe_version", "_strata_control_local", "BASALT_BIN",
                     "STRATA_DESKTOP", "UPDATES_ENABLED", "UPDATES_BASALT", "_updates_last_request",
                     "updates_check", "updates_daily_due", "time"):
            self.addCleanup(setattr, L, name, getattr(L, name))
        saved_engines = json.loads(json.dumps(L._UPDATES["engines"]))   # tief, wie in UpdatesControlSplit
        saved_checked = L._UPDATES["checked_at"]
        saved_sig = dict(L._UPDATES_SIG)

        def restore():
            L._UPDATES["engines"].clear()
            L._UPDATES["engines"].update(saved_engines)
            L._UPDATES["checked_at"] = saved_checked
            L._UPDATES_SIG.clear()
            L._UPDATES_SIG.update(saved_sig)
        self.addCleanup(restore)
        self.bin_b = TMP / "upd-refresh-basalt.exe"
        self.bin_s = TMP / "upd-refresh-strata.exe"
        self.bin_b.write_bytes(b"b" * 11)
        self.bin_s.write_bytes(b"s" * 22)
        L.BASALT_BIN = self.bin_b
        L.STRATA_DESKTOP = self.bin_s
        L._updates_last_request = None

    def _seed(self):
        """Beide Engines mit frischem Stand: lokal 1.0, latest 9.9, also Update-Hinweis."""
        L._UPDATES["engines"]["basalt"] = {"local": "1.0", "latest": "9.9", "update": True, "url": None}
        L._UPDATES["engines"]["strata"] = {"local": "1.0", "latest": "9.9", "update": True,
                                           "control_local": "1.0", "control_latest": "9.9",
                                           "control_update": True, "app_update": True, "url": None}

    def test_refresh_picks_up_changed_program_file(self):
        """Aendert sich die Programmdatei aussen dran: die lokale Version wird neu gelesen und
        der Hinweis rechnet sich aus dem gespeicherten latest neu - ohne jedes http_get."""
        self._seed()
        calls = []
        L.http_get = lambda *a, **k: calls.append(a)
        L._exe_version = lambda p: "9.9"
        L._strata_control_local = lambda: "9.9"
        L._UPDATES_SIG["basalt"] = (0, 1)   # bewusst ungleich der echten Datei
        L._UPDATES_SIG["strata"] = (0, 1)
        L.updates_refresh_local()
        self.assertEqual(calls, [])                              # keine einzelne Anfrage
        pay = L.updates_payload()["engines"]
        self.assertEqual(pay["basalt"]["local"], "9.9")
        self.assertFalse(pay["basalt"]["update"])               # latest 9.9 == lokal 9.9
        self.assertEqual(pay["strata"]["local"], "9.9")
        self.assertFalse(pay["strata"]["update"])
        self.assertFalse(pay["strata"]["app_update"])
        self.assertEqual(L._UPDATES_SIG["basalt"], L._updates_sig(self.bin_b))
        self.assertEqual(L._UPDATES_SIG["strata"], L._updates_sig(self.bin_s))

    def test_refresh_skips_unchanged_file(self):
        """Unveraenderte Signatur: _exe_version wird nicht erneut aufgerufen."""
        self._seed()
        reads = []
        L._exe_version = lambda p: reads.append(p) or "9.9"
        L._strata_control_local = lambda: "1.0"
        L._UPDATES_SIG["basalt"] = L._updates_sig(self.bin_b)
        L._UPDATES_SIG["strata"] = L._updates_sig(self.bin_s)
        L.updates_refresh_local()
        self.assertEqual(reads, [])
        pay = L.updates_payload()["engines"]
        self.assertEqual(pay["basalt"]["local"], "1.0")
        self.assertTrue(pay["basalt"]["update"])               # 9.9 > 1.0: Hinweis bleibt

    def test_refresh_unreadable_version_keeps_old(self):
        """Datei da, Version nicht lesbar (wird ersetzt): alter Stand bleibt, Signatur wird
        nicht uebernommen, das naechste Mal wird erneut gelesen."""
        self._seed()
        reads = []

        def fake_exe(p):
            reads.append(p)
            return None if len(reads) == 1 else "9.8"
        L._exe_version = fake_exe
        L._strata_control_local = lambda: "1.0"
        L._UPDATES_SIG["basalt"] = (0, 999)
        L._UPDATES_SIG["strata"] = L._updates_sig(self.bin_s)   # strata unveraendert
        L.updates_refresh_local()
        pay = L.updates_payload()["engines"]
        self.assertEqual(pay["basalt"]["local"], "1.0")
        self.assertEqual(L._UPDATES_SIG["basalt"], (0, 999))
        L.updates_refresh_local()                               # zweiter Versuch: jetzt lesbar
        self.assertEqual(len(reads), 2)
        self.assertEqual(L.updates_payload()["engines"]["basalt"]["local"], "9.8")
        self.assertNotEqual(L._UPDATES_SIG["basalt"], (0, 999))

    def test_refresh_control_change_alone(self):
        """Control kann sich ohne die Desktop-Exe aendern: control_update wird neu berechnet,
        die Programmdateien bleiben unangetastet (keine neue Version gelesen)."""
        L._UPDATES["engines"]["strata"] = {"local": "1.0", "latest": "2.0", "update": True,
                                           "control_local": "9.9", "control_latest": "9.9",
                                           "control_update": False, "app_update": False, "url": None}
        reads = []
        L._exe_version = lambda p: reads.append(p) or "1.0"
        L._strata_control_local = lambda: "1.0"
        L._UPDATES_SIG["basalt"] = L._updates_sig(self.bin_b)
        L._UPDATES_SIG["strata"] = L._updates_sig(self.bin_s)
        L.updates_refresh_local()
        self.assertEqual(reads, [])
        pay = L.updates_payload()["engines"]["strata"]
        self.assertEqual(pay["control_local"], "1.0")
        self.assertTrue(pay["control_update"])                 # 9.9 > 1.0
        self.assertTrue(pay["update"])                         # latest 2.0 > lokal 1.0 bleibt

    def test_refresh_no_hint_when_switches_off(self):
        """Ausgeschaltet darf kein Hinweis zurueckkommen: updates.enabled aus leert latest und
        control_latest, updates.basalt aus leert nur Basalt - auch nach der Auffrischung."""
        self._seed()
        calls = []
        L.http_get = lambda *a, **k: calls.append(a)
        L._exe_version = lambda p: "9.9"
        L._strata_control_local = lambda: "9.9"
        L._UPDATES_SIG["basalt"] = (0, 1)
        L._UPDATES_SIG["strata"] = (0, 1)
        L.UPDATES_ENABLED = False
        L.updates_check()                                      # Ausschalten leert die Flags
        L.updates_refresh_local()
        pay = L.updates_payload()["engines"]
        self.assertEqual(calls, [])
        self.assertFalse(pay["basalt"]["update"])
        self.assertFalse(pay["strata"]["update"])
        self.assertIsNone(pay["strata"]["control_update"])
        # nur Basalt aus: Strata-Hinweis bleibt, der Basalt-Hinweis kommt nicht zurueck
        L.UPDATES_ENABLED = True
        L.UPDATES_BASALT = False
        L._UPDATES["engines"]["basalt"] = {"local": "1.0", "latest": None, "update": False, "url": None}
        L._UPDATES["engines"]["strata"] = {"local": "1.0", "latest": "9.9", "update": True,
                                           "control_local": "9.9", "control_latest": "9.9",
                                           "control_update": False, "app_update": True, "url": None}
        L._UPDATES_SIG["basalt"] = (0, 1)
        L.updates_refresh_local()
        pay = L.updates_payload()["engines"]
        self.assertFalse(pay["basalt"]["update"])
        self.assertTrue(pay["strata"]["update"])

    def test_refresh_does_nothing_while_update_running(self):
        """Solange ein Engine-Update laeuft, passiert bei der Auffrischung nichts."""
        self._seed()
        L._exe_version = lambda p: "9.9"
        L._strata_control_local = lambda: "9.9"
        L._UPDATES_SIG["basalt"] = (0, 1)
        L._UPDATES_SIG["strata"] = (0, 1)
        self.assertIsNone(L._update_claim("basalt"))
        try:
            L.updates_refresh_local()
        finally:
            L._update_release()
        pay = L.updates_payload()["engines"]["basalt"]
        self.assertEqual(pay["local"], "1.0")
        self.assertEqual(L._UPDATES_SIG["basalt"], (0, 1))

    def test_late_answer_does_not_overwrite_refreshed_local(self):
        """Verspaetete GitHub-Antwort nach updates_refresh_local: neuere lokale Werte
        und die Urteile muessen erhalten bleiben, ohne echte Wartezeit."""
        self._seed()
        L._UPDATES_SIG["strata"] = L._updates_sig(self.bin_s)

        def slow_http(*a, **k):
            self.bin_s.write_bytes(b"s" * 33)
            L._exe_version = lambda p: "9.9"
            L._strata_control_local = lambda: "9.9"
            L.updates_refresh_local()
            return (200, json.dumps({"tag_name": "v0.1.90", "assets": [
                {"name": "strata-control-0.1.97-windows-x86_64.zip"}]}))

        L.http_get = slow_http
        L._exe_version = lambda p: "1.0"
        L._strata_control_local = lambda: "1.0"
        L._updates_check_engine("strata", "1.0")
        info = L._UPDATES["engines"]["strata"]
        self.assertEqual(info["local"], "9.9")
        self.assertEqual(info["control_local"], "9.9")
        self.assertEqual(info["latest"], "0.1.90")
        self.assertEqual(info["control_latest"], "0.1.97")
        self.assertFalse(info["update"])
        self.assertFalse(info["app_update"])
        self.assertFalse(info["control_update"])

    def test_updates_daily_due(self):
        """Faellig-Regeln: aus -> False; laeuft ein Update -> False; nie gestellt -> True;
        unter 24 h -> False; ueber 24 h -> True; Uhr zurueckgestellt -> True."""
        L.UPDATES_ENABLED = True
        L._updates_last_request = None
        self.assertTrue(L.updates_daily_due(now=1000.0))
        L._updates_last_request = 1000.0
        self.assertFalse(L.updates_daily_due(now=1000.0 + 23 * 3600))
        self.assertTrue(L.updates_daily_due(now=1000.0 + 24 * 3600))
        self.assertTrue(L.updates_daily_due(now=900.0))          # Uhr zurueckgestellt
        L.UPDATES_ENABLED = False
        L._updates_last_request = 1.0
        self.assertFalse(L.updates_daily_due(now=99999.0))
        L.UPDATES_ENABLED = True
        self.assertIsNone(L._update_claim("strata"))
        try:
            self.assertFalse(L.updates_daily_due(now=99999.0))
        finally:
            L._update_release()

    def test_failed_later_request_keeps_known_latest(self):
        """Ein fehlgeschlagener spaeterer Request (Code != 200, kaputtes JSON) laesst den
        bekannten latest/control_latest-Stand nicht verschwinden: der Hinweis bleibt."""
        L._exe_version = lambda p: "1.0"
        L._strata_control_local = lambda: "1.0"
        L.UPDATES_ENABLED = True
        L.http_get = lambda *a, **k: (200, '{"tag_name": "v2.0", "assets": '
                                       '[{"name": "strata-control-2.0-windows-x86_64.zip"}]}')
        L.updates_check(force=True)
        pay = L.updates_payload()["engines"]
        self.assertEqual(pay["basalt"]["latest"], "2.0")
        self.assertTrue(pay["basalt"]["update"])
        self.assertEqual(pay["strata"]["control_latest"], "2.0")
        self.assertTrue(pay["strata"]["control_update"])
        L.http_get = lambda *a, **k: (500, "")
        L.updates_check(force=True)
        pay = L.updates_payload()["engines"]
        self.assertEqual(pay["basalt"]["latest"], "2.0")          # bekannter Stand bleibt
        self.assertTrue(pay["basalt"]["update"])
        self.assertEqual(pay["strata"]["control_latest"], "2.0")
        self.assertTrue(pay["strata"]["control_update"])
        L.http_get = lambda *a, **k: (200, "kaputt")              # kaputtes JSON zaehlt auch
        L.updates_check(force=True)
        pay = L.updates_payload()["engines"]
        self.assertEqual(pay["basalt"]["latest"], "2.0")
        self.assertTrue(pay["basalt"]["update"])

    def test_updates_loop_checks_only_when_due(self):
        """updates_loop: genau EINE Pruefung beim Start; danach wird nur bei faelliger
        taeglicher Anfrage (updates_daily_due) erneut geprueft (ohne Force). Ein Fehler in
        der ersten Pruefung, in updates_daily_due() oder in einer spaeteren Pruefung
        beendet die Schleife nicht und lost keine zusaetzlichen Pruefungen aus."""
        def run(n_sleeps, daily, first_raises=False, check_raises_at=None):
            sleeps, checks = [], []

            class _Stop(BaseException):
                pass

            def fake_sleep(s):
                sleeps.append(s)
                if len(sleeps) >= n_sleeps:
                    raise _Stop()

            def fake_check(force=False):
                checks.append(force)
                if first_raises and len(checks) == 1:
                    raise RuntimeError("boom")
                if check_raises_at is not None and len(checks) == check_raises_at:
                    raise RuntimeError("boom")
            L.time = SimpleNamespace(time=time.time, monotonic=time.monotonic, sleep=fake_sleep)
            L.updates_check = fake_check
            L.updates_daily_due = daily
            try:
                L.updates_loop()
            except _Stop:
                pass
            return sleeps, checks

        # 5 Aufwachen, nie faellig -> insgesamt genau eine Pruefung (nur der Start-Check)
        sleeps, checks = run(5, lambda: False)
        self.assertEqual(sleeps, [600] * 5)
        self.assertEqual(checks, [False])
        # faellig bei genau einem Aufwachen -> insgesamt zwei Pruefungen
        seq = iter([False, False, True, False])
        sleeps, checks = run(4, lambda: next(seq, False))
        self.assertEqual(sleeps, [600] * 4)
        self.assertEqual(checks, [False, False])
        # erste Pruefung wirft, danach nie faellig -> genau eine Pruefung, Schleife laeuft weiter
        sleeps, checks = run(2, lambda: False, first_raises=True)
        self.assertEqual(sleeps, [600, 600])
        self.assertEqual(checks, [False])
        # updates_daily_due wirft bei einem Aufwachen -> ueberlebt, keine zusaetzliche Pruefung
        state = {"n": 0}

        def daily_boom():
            state["n"] += 1
            if state["n"] == 2:
                raise RuntimeError("boom")
            return False
        sleeps, checks = run(4, daily_boom)
        self.assertEqual(sleeps, [600] * 4)
        self.assertEqual(checks, [False])
        # eine faelligkeitsbasierte Pruefung wirft -> Schleife ueberlebt, kein dritter Check
        seq2 = iter([True, False])
        sleeps, checks = run(3, lambda: next(seq2, False), check_raises_at=2)
        self.assertEqual(sleeps, [600] * 3)
        self.assertEqual(checks, [False, False])

    def test_check_does_not_store_sig_when_version_unreadable(self):
        """Datei da, Version gerade nicht lesbar (sie wird ersetzt): updates_check speichert
        die Signatur nicht; updates_refresh_local liest beim naechsten Mal erneut."""
        self._seed()
        L._UPDATES_SIG["basalt"] = (0, 7)
        L._UPDATES_SIG["strata"] = (0, 7)
        calls = []
        L.http_get = lambda *a, **k: calls.append(a)
        L.UPDATES_ENABLED = False
        L._exe_version = lambda p: None              # Datei existiert, Version unlesbar
        L._strata_control_local = lambda: "1.0"
        L.updates_check()
        self.assertEqual(calls, [])
        self.assertEqual(L._UPDATES_SIG["basalt"], (0, 7))       # Signatur NICHT gespeichert
        self.assertEqual(L._UPDATES_SIG["strata"], (0, 7))
        self.assertEqual(L.updates_payload()["engines"]["basalt"]["local"], "1.0")   # alter Stand
        L._exe_version = lambda p: "9.9"              # jetzt lesbar
        L.updates_refresh_local()
        self.assertEqual(L.updates_payload()["engines"]["basalt"]["local"], "9.9")
        self.assertNotEqual(L._UPDATES_SIG["basalt"], (0, 7))


class MsgHelp(unittest.TestCase):
    """31.12. (3c): "Hilfe zu Meldungen" on the Sources page."""

    SRC = (Path(__file__).resolve().parents[1] / "locaidash.py").read_text(encoding="utf-8")

    def test_count_and_fields(self):
        self.assertTrue(12 <= len(L.MSG_HELP) <= 18, len(L.MSG_HELP))
        for e in L.MSG_HELP:
            self.assertEqual(set(e), {"de", "en"})
            for lang in ("de", "en"):
                self.assertEqual(set(e[lang]), {"msg", "meaning", "where", "what"})
                for k, v in e[lang].items():
                    self.assertIsInstance(v, str)
                    self.assertTrue(v.strip(), f"entry {e['de']['msg'][:30]!r} {lang}.{k} empty")

    def test_quoted_messages_exist_in_source(self):
        # The help block itself is cut out, otherwise every quote would find itself.
        # MSG_EN has regex parts, so its replacements are compared as text. "…" stands for {value}.
        a = self.SRC.index("MSG_HELP: list[dict] = [")
        src = self.SRC[:a] + self.SRC[self.SRC.index("\n]\n", a):]
        src += (Path(L.__file__).parent / "ui" / "index.html").read_text(encoding="utf-8")
        for e in L.MSG_HELP:
            for lang in ("de", "en"):
                rx = r"\{\w+\}".join(re.escape(x) for x in e[lang]["msg"].split("…"))
                self.assertRegex(src, rx, f"{lang}: {e[lang]['msg']!r}")
                self.assertNotIn("*", "".join(e[lang].values()))   # plain text, no Markdown

    def test_no_risky_advice(self):
        bad = ("0.0.0.0/0", "port weiterleiten", "port forwarding", "firewall deaktiv",
               "disable the firewall", "switch off the firewall", "firewall rule to any")
        for e in L.MSG_HELP:
            for lang in ("de", "en"):
                text = " ".join(e[lang].values()).lower()
                for b in bad:
                    self.assertNotIn(b, text)

    def test_page_has_help_section_both_languages(self):
        for lang in ("de", "en"):
            s = L.settings_page(lang, "n", "c", True)
            self.assertIn('id="sec-help"', s)
            self.assertIn('id="help-q"', s)
            self.assertIn('id="help-empty"', s)
            self.assertIn("var MH=", s)
            self.assertIn(L.MSG_HELP[0][lang]["msg"], s)   # entries reach the page as JSON

    def test_search_is_client_side_case_and_umlaut_safe(self):
        s = L.settings_page("de", "n", "c", True)
        a = s.index("function helpRender")
        b = s.index("addEventListener('input',helpRender)")
        seg = s[a:b]
        self.assertIn("helpNorm(", seg)              # upper/lower case, "läuft" also finds "laeuft"
        self.assertIn("help-empty", seg)             # short notice for an empty result
        self.assertNotIn("fetch(", seg)              # no request
        self.assertNotIn("post(", seg)
        self.assertNotIn("innerHTML+=", seg)         # text only via el() (textContent), never innerHTML


class DiskHealth(unittest.TestCase):
    """31.12. (3d): physische Festplatten via Get-PhysicalDisk. run() ist durch Beispiel-
    Ausgaben ersetzt, PowerShell startet nie. Unbekannt bleibt ein eigener Zustand: nie
    "in Ordnung" bei unbekanntem Wert, Fehlschlag oder vor dem ersten Ergebnis."""

    HEALTHY = [
        {"DeviceId": 0, "MediaType": "SSD", "HealthStatus": "Healthy", "OperationalStatus": "OK", "SizeGB": 953},
        {"DeviceId": 1, "MediaType": "SSD", "HealthStatus": "Healthy", "OperationalStatus": "OK", "SizeGB": 953},
        {"DeviceId": 2, "MediaType": "SSD", "HealthStatus": "Healthy", "OperationalStatus": "OK", "SizeGB": 953},
        {"DeviceId": 3, "MediaType": "SSD", "HealthStatus": "Healthy", "OperationalStatus": "OK", "SizeGB": 932},
    ]

    def setUp(self):
        self._saved = {n: getattr(L, n) for n in ("run", "log_action", "status_invalidate", "disk_health_refresh")}
        self.logs = []
        self.calls = []
        L.log_action = self.logs.append
        L.status_invalidate = lambda: None
        with L._DISK_HEALTH_DLOCK:
            L._DISK_HEALTH.update(ok=False, disks=[], t=None, last_try=0.0)
        L._DISK_PREV.clear()

    def tearDown(self):
        for n, v in self._saved.items():
            setattr(L, n, v)

    def _feed(self, payload, code=0):
        """run() als reine Stichprobe: liefert die uebergebene Ausgabe, zaehlt die Aufrufe."""
        text = payload if isinstance(payload, str) else json.dumps(payload)

        def fake(cmd, timeout=120, env=None, cwd=None):
            self.calls.append((list(cmd), timeout))
            return code, text
        L.run = fake

    def _refresh(self):
        L.disk_health_refresh()
        return L.phys_disks_payload()

    def test_healthy_first_result_is_not_logged(self):
        self._feed(self.HEALTHY)
        pd = self._refresh()
        self.assertTrue(pd["ok"])
        self.assertIsNotNone(pd["t"])
        self.assertEqual([d["state"] for d in pd["disks"]], ["ok"] * 4)
        self.assertEqual(pd["disks"][3]["size_gb"], 932)
        self.assertEqual(pd["disks"][3]["number"], 3)
        self.assertEqual(self.logs, [])                      # erste, gesunde Antwort: kein Eintrag
        self.assertEqual(self.calls[0][1], L.DISK_HEALTH_TIMEOUT_S)   # Timeout 30 s
        self.assertNotIn("Serial", " ".join(self.calls[0][0]))        # keine Seriennummern

    def test_states_warning_failure_unknown(self):
        rows = [
            {"DeviceId": 0, "MediaType": "SSD", "HealthStatus": "Warning", "OperationalStatus": "OK", "SizeGB": 100},
            {"DeviceId": 1, "MediaType": "SSD", "HealthStatus": "Unhealthy", "OperationalStatus": "OK", "SizeGB": 100},
            {"DeviceId": 2, "MediaType": "HDD", "HealthStatus": "Healthy", "OperationalStatus": "Lost Communication", "SizeGB": 100},
            {"DeviceId": 3, "MediaType": "SSD", "HealthStatus": "Healthy", "OperationalStatus": "Warning,Stressed", "SizeGB": 100},
            {"DeviceId": 4, "MediaType": "SSD", "HealthStatus": "Weird", "OperationalStatus": "Weird", "SizeGB": 100},
        ]
        self._feed(rows)
        pd = self._refresh()
        self.assertEqual([d["state"] for d in pd["disks"]], ["warn", "fail", "fail", "warn", "unknown"])

    def test_single_disk_arrives_as_json_object(self):
        self._feed({"DeviceId": 3, "MediaType": "SSD", "HealthStatus": "Healthy", "OperationalStatus": "OK", "SizeGB": 932})
        pd = self._refresh()
        self.assertTrue(pd["ok"])
        self.assertEqual(len(pd["disks"]), 1)
        self.assertEqual(pd["disks"][0]["state"], "ok")

    def test_broken_output_is_unknown_never_ok(self):
        self._feed(self.HEALTHY)
        self._refresh()
        self._feed("kein json {")
        pd = self._refresh()
        self.assertFalse(pd["ok"])
        self.assertEqual([d["state"] for d in pd["disks"]], ["unknown"] * 4)   # alter Zustand gilt nicht mehr
        self.assertEqual(self.logs, [])                                      # a failed query is no disk problem
        wait = L._DISK_HEALTH["last_try"] + L.DISK_HEALTH_INTERVAL_S - time.time()
        self.assertTrue(0 < wait <= L.DISK_HEALTH_RETRY_S, wait)             # asks again soon
        self._feed(self.HEALTHY)
        self.assertEqual([d["state"] for d in self._refresh()["disks"]], ["ok"] * 4)
        self.assertEqual(self.logs, [])

    def test_timeout_is_a_failed_query(self):
        self._feed(self.HEALTHY)
        self._refresh()
        self._feed("Zeitueberschreitung", code=-1)
        pd = self._refresh()
        self.assertFalse(pd["ok"])
        self.assertTrue(all(d["state"] == "unknown" for d in pd["disks"]))

    def test_broken_output_before_first_result(self):
        self._feed("kaputt")
        pd = self._refresh()
        self.assertFalse(pd["ok"])
        self.assertEqual(pd["disks"], [])
        self.assertEqual(self.logs, [])

    def test_log_once_per_change_per_disk(self):
        warn = [dict(d, HealthStatus="Warning" if d["DeviceId"] == 1 else "Healthy") for d in self.HEALTHY]
        bad = [dict(d, HealthStatus="Unhealthy" if d["DeviceId"] == 1 else "Healthy") for d in self.HEALTHY]
        self._feed(self.HEALTHY)
        self._refresh()
        self.assertEqual(self.logs, [])                          # gesund: nichts
        self._feed(warn)
        self._refresh()
        self._refresh()                                          # gleiche Abfrage: kein zweiter Eintrag
        self.assertEqual(self.logs, ["Festplatte 1 (SSD): Zustand Warnung."])
        self._feed(self.HEALTHY)
        self._refresh()
        self.assertEqual(len(self.logs), 1)                      # Rueckkehr ist kein "abweichender" Zustand
        self._feed(bad)
        self._refresh()
        self.assertEqual(self.logs, ["Festplatte 1 (SSD): Zustand Warnung.",
                                     "Festplatte 1 (SSD): Zustand Fehler."])

    def test_only_one_query_at_a_time(self):
        self._feed(self.HEALTHY)
        with L._DISK_HEALTH_LOCK:
            L.disk_health_refresh()                              # Sperr belegt: keine zweite Abfrage
        self.assertEqual(self.calls, [])

    def test_spawn_runs_at_start_and_every_six_hours(self):
        done = threading.Event()
        L.disk_health_refresh = lambda: done.set()
        L.disk_health_spawn()
        self.assertTrue(done.wait(5))
        done2 = threading.Event()
        L.disk_health_refresh = lambda: done2.set()
        L.disk_health_spawn()                                    # direkt danach: noch nicht faellig
        self.assertFalse(done2.wait(0.2))
        with L._DISK_HEALTH_DLOCK:
            L._DISK_HEALTH["last_try"] -= L.DISK_HEALTH_INTERVAL_S
        L.disk_health_spawn()
        self.assertTrue(done2.wait(5))

    def test_payload_and_status_never_run_the_query(self):
        def no_run(*a, **k):
            self.fail("Die Abfrage darf nicht in einem Status-Request laufen")
        L.run = no_run
        pd = L.phys_disks_payload()
        self.assertFalse(pd["ok"])
        self.assertEqual(pd["disks"], [])
        saved = {n: getattr(L, n) for n in ("service_status", "engines_status", "tiles_status",
                                            "basalt_models_cached", "disk_status", "chat_access_get",
                                            "update_running")}
        try:
            L.service_status = lambda: {"basalt": {"up": False, "model": None}, "strata": {"up": False}}
            L.engines_status = lambda: []
            L.tiles_status = lambda only_enabled=True: []
            L.basalt_models_cached = lambda: []
            L.disk_status = lambda: []
            L.chat_access_get = lambda: {}
            L.update_running = lambda: {}
            L.status_invalidate = self._saved["status_invalidate"]
            L.status_invalidate()
            p = L.status_payload(0)
        finally:
            for n, v in saved.items():
                setattr(L, n, v)
        self.assertIn("phys_disks", p)
        self.assertFalse(p["phys_disks"]["ok"])

    def test_ui_shows_physical_disks_with_own_states(self):
        html = (Path(L.__file__).parent / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn("const pd = s.phys_disks || {};", html)
        self.assertIn("sp.textContent = parts.join(\" · \")", html)   # nur textContent
        self.assertIn("ph_ok:\"in Ordnung\"", html)
        self.assertIn("ph_warn:\"Warnung\"", html)
        self.assertIn("ph_fail:\"Fehler\"", html)
        self.assertIn("ph_unknown:\"unbekannt\"", html)
        self.assertIn("ph_ok:\"OK\"", html)
        self.assertIn("ph_unknown:\"unknown\"", html)
        self.assertIn('sp.className = "ph-" + ', html)       # same names as the CSS classes below
        self.assertIn(".ph-fail{color:var(--red)}", html)
        self.assertIn(".ph-warn{color:var(--amber)}", html)


class OpenCodeTab(unittest.TestCase):
    """31.12.: OpenCode-Tab gegen einen falschen Phone-Server (nichts echt): Weiterleitung,
    Rollen-/CSRF-Pruefung, Geheimnis und Nachrichtentext bleiben lokal, UI-Schluessel da."""

    @classmethod
    def setUpClass(cls):
        import ipaddress
        from urllib.parse import urlsplit
        cls._saved = {n: getattr(L, n) for n in ("_OCT_BASE", "_OCT_SVC", "_OCT_NONCES", "DRY_RUN", "SOURCES_STATE",
                                                 "log_action", "_oc_server_pw_file", "_oct_base", "listeners",
                                                 "_oct_service_file", "OC_DESKTOP_CLI", "_oct_service_spawn", "_OCT_SVC_WAIT", "_OCT_NAMES")}
        cls._oct_base_fn = L._oct_base
        cls._listeners_fn = L.listeners
        cls._nets = list(L.ALLOWED_NETS)
        L.ALLOWED_NETS.append(ipaddress.ip_network("192.168.0.0/16"))
        cls._own = L.own_ips
        L.own_ips = lambda: {"192.168.1.10"}
        L._OCT_BASE = {"at": 0.0, "url": ""}
        L._OCT_NONCES = {}
        L.DRY_RUN = False        # die Test-Config startet mit dry_run; hier darf echt weitergeleitet werden
        cls.dir = TMP / "oct-fake"
        cls.dir.mkdir(exist_ok=True)
        cls.cred = secrets.token_urlsafe(24)
        cls.pwfile = TMP / "oct-pw.txt"
        cls.pwfile.write_text(cls.cred, encoding="utf-8")
        L._oc_server_pw_file = lambda: cls.pwfile
        cls.log_lines = []
        L.log_action = lambda s: cls.log_lines.append(s)
        cls.calls, cls.routes = [], []

        class Fake(BaseHTTPRequestHandler):     # der falsche Phone-Server
            def log_message(self, *a):
                pass

            def _do(self, method):
                u = urlsplit(self.path)
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                cls.calls.append((method, u.path + (("?" + u.query) if u.query else ""),
                                  body.decode("utf-8", "replace"),
                                  self.headers.get("Authorization") or ""))
                code, obj = 200, {"data": []}
                for frag, c, o in cls.routes:
                    if frag in u.path + (("?" + u.query) if u.query else ""):
                        code, obj = c, o
                        break
                raw = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                self._do("GET")

            def do_POST(self):
                self._do("POST")

        class H(L.Handler):                     # locAIdash selbst, Client-IP aus dem Test-Header
            def log_message(self, *a):
                pass

            def client_ip(self):
                return (self.headers.get("X-Test-Client-IP") or super().client_ip()).strip()

        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        cls.srv.daemon_threads = True
        cls.port = cls.srv.server_address[1]
        cls.th = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.th.start()
        cls.host = f"127.0.0.1:{cls.port}"
        cls.fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        cls.fake.daemon_threads = True
        cls.fport = cls.fake.server_address[1]
        cls.phost = f"http://127.0.0.1:{cls.fport}"
        cls.fth = threading.Thread(target=cls.fake.serve_forever, daemon=True)
        cls.fth.start()
        cls._devs = L.devices_load()
        cls.tok, _s = L.session_new(True, None)                      # Admin-Sitzung (lokal)
        cls.admin = {"Cookie": f"{L.COOKIE_SESSION}={cls.tok}",
                     "X-CSRF-Token": L.SESSIONS[cls.tok]["csrf"], "Content-Type": "application/json"}
        ftok = secrets.token_urlsafe(32)
        L.devices_save({"devices": [{"id": "octfam", "label": "Phone", "hash": L._sha(ftok),
                                     "created": "x", "created_ip": "192.168.1.20", "last_seen": "",
                                     "last_seen_ts": 0, "last_ip": "192.168.1.20", "role": "family"}]})
        fsess, fs = L.session_new(False, "octfam")
        cls.fam = {"Cookie": f"aib_device={ftok}; aib_session={fsess}", "Content-Type": "application/json",
                   "X-CSRF-Token": fs["csrf"]}
        cls.fip = "192.168.1.20"
        cls.SID = "ses_abc12345"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.fake.shutdown()
        cls.fake.server_close()
        for n, v in cls._saved.items():
            setattr(L, n, v)
        L.ALLOWED_NETS[:] = cls._nets
        L.own_ips = cls._own
        L.devices_save(cls._devs)

    def setUp(self):
        self.__class__.calls.clear()
        self.__class__.routes.clear()
        L._oct_base = self.__class__._oct_base_fn
        L._OCT_BASE.update(at=1 << 60, url=self.__class__.phost)
        L._oct_service_file = lambda: TMP / "opencode-service-fehlt.json"
        L._OCT_SVC.update(at=0.0, key=None, ok=False)
        L._OCT_SVC_WAIT = 1
        L._oct_service_spawn = lambda cmd: self.fail("real service start in a test")
        L.listeners = self.__class__._listeners_fn
        L.DRY_RUN = False
        L._OCT_NAMES.update(at=0.0, map=None)

    def _req(self, method, path, body=None, headers=None, ip="127.0.0.1"):
        h = {"Host": self.host, "X-Test-Client-IP": ip}
        h.update(headers or {})
        c = HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        return r.status, r.read()

    def _info(self):
        return {"data": {"id": self.SID, "title": "T", "time": {"updated": 5, "created": 1},
                         "model": {"id": "m1"}, "location": {"directory": str(self.dir)}}}

    def _svc(self, url, pid=4242, pw=None, name="oct-service-test.json"):
        reg = {"url": url, "pid": pid}
        if pw is not None:
            reg["password"] = pw
        p = TMP / name
        p.write_text(json.dumps(reg), encoding="utf-8")
        L._oct_service_file = lambda: p
        return p

    def test_service_registration(self):
        port = self.__class__.fport
        good = f"http://127.0.0.1:{port}"
        self._svc(good, 4242, "regpw")
        L.listeners = lambda: {port: [("127.0.0.1", 4242)]}
        reg = L._oct_service()
        self.assertEqual(reg["url"], good)
        self.assertEqual(reg["password"], "regpw")
        self._svc(good, 4242)                       # password fehlt: erlaubt, leer
        self.assertEqual(L._oct_service()["password"], "")
        self._svc(f"http://localhost:{port}/", 4242, "")   # localhost + "/" ist fein
        self.assertEqual(L._oct_service()["url"], f"http://localhost:{port}")
        p = TMP / "oct-service-test.json"
        p.write_text('{"url": "%s", "pid": 4242, "password": 5}' % good, encoding="utf-8")
        self.assertIsNone(L._oct_service())          # Passwort keine Zeichenkette
        p.write_text("{not json", encoding="utf-8")
        self.assertIsNone(L._oct_service())          # defektes JSON
        p.write_text("[1,2]", encoding="utf-8")
        self.assertIsNone(L._oct_service())          # keine Objekt-Registrierung
        bad = [("http://192.168.1.5:1234", 4242),        # fremder Rechner
               (f"https://127.0.0.1:{port}", 4242),      # kein einfaches HTTP
               (f"http://u:p@127.0.0.1:{port}", 4242),   # userinfo
               ("http://127.0.0.1", 4242),               # kein expliziter Port
               ("http://127.0.0.1:1234/x", 4242),        # Pfad
               ("http://127.0.0.1:1234?a=1", 4242),      # Abfrage
               ("http://127.0.0.1:1234#f", 4242)]        # Fragment
        for url, pid in bad:
            self._svc(url, pid, "x")
            self.assertIsNone(L._oct_service(), url)
        for pid in (True, False, -1, 0, "4242", 4242.0):
            self._svc(good, pid, "x")
            self.assertIsNone(L._oct_service(), repr(pid))
        self._svc(good, 4242, "x")
        L.listeners = lambda: {port: [("127.0.0.1", 999)]}
        self.assertIsNone(L._oct_service(fresh=True))          # anderer Prozess lauscht
        L.listeners = lambda: {}
        self.assertIsNone(L._oct_service(fresh=True))          # niemand lauscht
        L.listeners = self.__class__._listeners_fn

    def test_service_file_and_port_check(self):
        # OpenCode's own client: <XDG_STATE_HOME or ~/.local/state>/opencode/service.json
        self.assertEqual(L.OC_SERVICE_FILE.parts[-2:], ("opencode", "service.json"))
        if not os.environ.get("XDG_STATE_HOME"):
            self.assertEqual(L.OC_SERVICE_FILE, Path.home() / ".local" / "state" / "opencode" / "service.json")
        port, asked = self.__class__.fport, []
        self._svc(f"http://127.0.0.1:{port}", 4242, "regpw")
        L.listeners = lambda: asked.append(1) or {port: [("127.0.0.1", 4242)]}
        for _ in range(5):
            self.assertTrue(L._oct_service())
        self.assertEqual(len(asked), 1)               # netstat once in 10 s, not on every poll
        self._svc(f"http://127.0.0.1:{port}", 4243, "regpw")
        self.assertIsNone(L._oct_service())           # new registration: checked again at once
        self.assertEqual(len(asked), 2)

    def test_stale_service_uses_phone_with_its_own_credential(self):
        port = self.__class__.fport
        self.routes[:] = [("", 200, {"data": []})]
        self._svc(f"http://127.0.0.1:{port}", 4242, "regpw")
        L.listeners = lambda: {port: [("127.0.0.1", 999)]}      # port now belongs to another program
        st, d = self._req("GET", "/api/oc/state", headers=self.admin)
        self.assertEqual(json.loads(d)["via"], "phone")
        self.assertEqual({base64.b64decode(c[3][6:]).decode() for c in self.calls}, {"opencode:" + self.cred})

    def test_service_without_password_sends_no_sign_in(self):
        port = self.__class__.fport
        self.routes[:] = [("", 200, {"data": []})]
        self._svc(f"http://127.0.0.1:{port}", 4242)
        L.listeners = lambda: {port: [("127.0.0.1", 4242)]}
        self._req("GET", "/api/oc/state", headers=self.admin)
        self.assertEqual({c[3] for c in self.calls}, {""})

    def test_service_preferred(self):
        port = self.__class__.fport
        self.routes[:] = [("", 200, {"data": []})]
        self._svc(f"http://127.0.0.1:{port}", 4242, "regpw")
        L.listeners = lambda: {port: [("127.0.0.1", 4242)]}
        st, d = self._req("GET", "/api/oc/state", headers=self.admin)
        r = json.loads(d)
        self.assertEqual(st, 200, d)
        self.assertEqual(r["via"], "service")
        self.assertEqual(base64.b64decode(self.calls[0][3][6:]).decode(), "opencode:regpw")
        self.assertNotIn("regpw", d.decode())
        self.assertNotIn("127.0.0.1:" + str(port), d.decode())   # keine Adresse im Antworttext
        self.assertNotIn('"pid"', d.decode())

    def test_service_401_no_phone_retry(self):
        port = self.__class__.fport
        self.routes[:] = [("", 401, {"error": "x"})]
        self._svc(f"http://127.0.0.1:{port}", 4242, "regpw")
        L.listeners = lambda: {port: [("127.0.0.1", 4242)]}
        st, d = self._req("GET", "/api/oc/state", headers=self.admin)
        self.assertEqual(json.loads(d), {"ok": False, "code": "auth"})
        self.assertEqual(len(self.calls), 1)          # kein zweiter Versuch am Phone-Server

    def test_post_not_repeated(self):
        port = self.__class__.fport
        self.routes[:] = [("/prompt", 500, {"error": "x"})]
        self._svc(f"http://127.0.0.1:{port}", 4242, "regpw")
        L.listeners = lambda: {port: [("127.0.0.1", 4242)]}
        st, d = self._req("POST", "/api/oc/prompt", json.dumps(
            {"id": self.SID, "text": "x", "nonce": "p" * 16}).encode(), self.admin)
        self.assertEqual(json.loads(d), {"ok": False, "code": "failed"})
        self.assertEqual(len([c for c in self.calls if c[0] == "POST"]), 1)

    def test_service_start(self):
        act = json.dumps({"action": "opencode_service_start"}).encode()
        port = self.__class__.fport
        ran = []
        L._oct_service_spawn = ran.append
        # laeuft bereits: nichts wird gestartet
        self._svc(f"http://127.0.0.1:{port}", 4242, "regpw")
        L.listeners = lambda: {port: [("127.0.0.1", 4242)]}
        st, d = self._req("POST", "/api/action", act, self.admin)
        r = json.loads(d)
        self.assertEqual(st, 200, d)
        self.assertTrue(r["ok"])
        self.assertIn(r["message"], ("OpenCode-Dienst laeuft bereits.", "OpenCode service is already running."))
        self.assertEqual(ran, [])
        # CLI fehlt (Registrierung zuruecksetzen: sonst laeuft sie schon)
        L._oct_service_file = lambda: TMP / "opencode-service-fehlt.json"
        L.listeners = self.__class__._listeners_fn
        L.OC_DESKTOP_CLI = TMP / "oct-cli-fehlt" / "opencode-cli.exe"
        st, d = self._req("POST", "/api/action", act, self.admin)
        r = json.loads(d)
        self.assertFalse(r["ok"])
        self.assertTrue("Nicht gefunden" in r["message"] or "Not found" in r["message"], r["message"])
        self.assertIn("oct-cli-fehlt", r["message"])
        # Start ueber den falschten Runner: er schreibt die Dienstmeldung
        exe = TMP / "oct-cli" / "opencode-cli.exe"
        exe.parent.mkdir(exist_ok=True)
        exe.write_text("", encoding="utf-8")
        L.OC_DESKTOP_CLI = exe
        sf = TMP / "oct-service-start.json"
        L._oct_service_file = lambda: sf
        def fake_run(cmd):
            ran.append(cmd)
            sf.write_text(json.dumps({"url": f"http://127.0.0.1:{port}", "pid": 4242,
                                      "password": "regpw"}), encoding="utf-8")
            L.listeners = lambda: {port: [("127.0.0.1", 4242)]}
        L._oct_service_spawn = fake_run
        st, d = self._req("POST", "/api/action", act, self.admin)
        r = json.loads(d)
        self.assertTrue(r["ok"], d)
        self.assertIn(r["message"], ("OpenCode-Dienst gestartet.", "OpenCode service started."))
        self.assertEqual(ran[-1], [str(exe), "service", "start"])
        # Zeitueberschreitung: die Meldung kommt nie
        sf2 = TMP / "oct-service-never.json"
        L._oct_service_file = lambda: sf2
        st, d = self._req("POST", "/api/action", act, self.admin)
        r = json.loads(d)
        self.assertFalse(r["ok"])
        self.assertIn(r["message"], ("OpenCode-Dienst hat sich nicht gemeldet.", "OpenCode service did not report in."))
        self.assertEqual(len(ran), 2)
        # Trockendurchlauf zeigt den Plan, startet nichts
        L.DRY_RUN = True
        try:
            st, d = self._req("POST", "/api/action", act, self.admin)
            r = json.loads(d)
            self.assertTrue(r["dry_run"])
            self.assertIn("service", " ".join(r["plan"]))
        finally:
            L.DRY_RUN = False
        self.assertEqual(len(ran), 2)
        # Familie wird abgewiesen
        st, d = self._req("POST", "/api/action", act, self.fam, ip=self.fip)
        self.assertEqual(st, 403, d)
        self.assertEqual(len(ran), 2)

    def test_ui_fullscreen(self):
        html = L.UI_FILE.read_text(encoding="utf-8")
        self.assertIn('id="octFull"', html)
        self.assertIn("function octFullSet(on){", html)
        self.assertIn("function octFullToggle(){", html)
        self.assertIn('document.body.classList.toggle("chat-full", on);', html)
        self.assertIn('if (on === document.body.classList.contains("oct-full")) return;', html)
        self.assertIn("document.exitFullscreen()", html)
        self.assertIn("body.oct-full #pane-opencode{height:calc(calc(100dvh / var(--z,1)) - var(--msgH))}", html)
        self.assertIn('document.body.classList.contains("oct-full")) { octFullToggle(); return; }', html)
        self.assertIn('actRun("opencode_service_start"', html)
        for k in ("oct_via_service", "oct_via_phone", "oct_full", "oct_full_exit"):
            self.assertGreaterEqual(html.count(k + ":"), 2, k)      # DE- und EN-Tabelle

    def test_state(self):
        self.routes[:] = [("/api/session/active", 200, {"data": {self.SID: {}}}),
                          ("/api/project", 200, {"data": [{"canonical": str(self.dir)},
                                                          {"canonical": str(self.dir / "no")}]}),
                          ("/api/session?parentID", 200, {"data": [
                              {"id": self.SID, "title": "T", "time": {"updated": 7},
                               "model": {"id": "m"}, "location": {"directory": str(self.dir)}}]})]
        st, data = self._req("GET", "/api/oc/state", headers=self.admin)
        self.assertEqual(st, 200, data)
        r = json.loads(data)
        self.assertTrue(r["ok"])
        self.assertEqual([s["id"] for s in r["sessions"]], [self.SID])
        self.assertTrue(r["sessions"][0]["running"])
        self.assertEqual(r["dirs"], [str(self.dir)])          # nicht vorhandene Ordner fliegen raus
        self.assertEqual(base64.b64decode(self.calls[0][3][6:]).decode(), "opencode:" + self.cred)
        self.assertNotIn(self.cred, data.decode())

    def test_session(self):
        long_out, long_ask = "x" * 5000, "y" * 5000
        msgs = [{"type": "user", "id": "m1", "time": {"created": 1}, "text": "hi", "files": []},
                {"type": "assistant", "id": "m2", "time": {"created": 2}, "model": {"id": "m1"},
                 "content": [{"type": "text", "text": "ho"},
                             {"type": "reasoning", "text": "denk"},
                             {"type": "tool", "id": "t1", "name": "bash",
                              "state": {"status": "completed", "input": {"command": "ls"},
                                        "content": [{"text": long_out}]}}]}]
        self.routes[:] = [("/message", 200, {"data": msgs[::-1]}),      # neueste zuerst
                          ("/api/permission/request", 200, {"data": [
                              {"id": "pr_1", "sessionID": "ses_other99", "action": "edit",
                               "resources": ["/a"], "message": long_ask, "source": {"id": "t1"}}]}),
                          ("/api/form", 200, {"data": []}),
                          ("/api/session", 200, self._info())]
        st, data = self._req("GET", "/api/oc/session?id=" + self.SID, headers=self.admin)
        self.assertEqual(st, 200, data)
        r = json.loads(data)
        self.assertTrue(r["ok"])
        self.assertEqual([m["id"] for m in r["messages"]], ["m1", "m2"])   # aelteste zuerst
        self.assertIsNone(r["older"])
        parts = r["messages"][1]["parts"]
        self.assertEqual([p["t"] for p in parts], ["text", "reasoning", "tool"])
        self.assertLessEqual(len(parts[2]["output"]), 4002)                # Werkzeug-Ausgabe gekuerzt
        self.assertTrue(parts[2]["output"].endswith(" \u2026"))
        self.assertEqual(r["asks"][0]["message"], long_ask)                # Freigabe nie gekuerzt
        self.assertTrue(r["asks"][0]["other"])                             # Helfer-Sitzung
        sig = r["sig"]
        st, data = self._req("GET", "/api/oc/session?id=%s&sig=%s" % (self.SID, sig), headers=self.admin)
        self.assertTrue(json.loads(data).get("same"))

    def test_session_cursor(self):
        big = [{"type": "user", "id": "m%02d" % i, "time": {"created": i}, "text": "t", "files": []}
               for i in range(40)][::-1]
        self.routes[:] = [("/message", 200, {"data": big, "cursor": {"next": "cur1"}}),
                          ("/api/session", 200, self._info())]
        st, data = self._req("GET", "/api/oc/session?id=%s&cursor=cur1" % self.SID, headers=self.admin)
        r = json.loads(data)
        self.assertEqual(r["older"], "cur1")
        self.assertTrue(any("cursor=cur1" in c[1] for c in self.calls))
        self.assertNotIn("asks", r)                                        # Cursor-Seite: ohne Sitzung/Asks

    def test_prompt_nonce(self):
        self.routes[:] = [("", 200, {"data": {"id": "msg_z"}})]
        body = json.dumps({"id": self.SID, "text": "hallo", "nonce": "n" * 16}).encode()
        st, d1 = self._req("POST", "/api/oc/prompt", body, self.admin)
        st, d2 = self._req("POST", "/api/oc/prompt", body, self.admin)
        self.assertTrue(json.loads(d1)["ok"] and json.loads(d2)["ok"])
        posts = [c for c in self.calls if c[0] == "POST" and c[1].endswith("/prompt")]
        self.assertEqual(len(posts), 2)
        self.assertEqual(json.loads(posts[0][2])["id"], json.loads(posts[1][2])["id"])
        self.assertRegex(json.loads(posts[0][2])["id"], r"^msg_[0-9a-f]{12}[A-Za-z0-9]{14}$")
        n0 = len(self.calls)
        for bad in ({"id": self.SID, "text": "  ", "nonce": "x" * 16},
                    {"id": self.SID, "text": "z" * 30001, "nonce": "y" * 16},
                    {"id": self.SID, "text": "ok", "nonce": "../x"}):
            st, d = self._req("POST", "/api/oc/prompt", json.dumps(bad).encode(), self.admin)
            self.assertEqual(json.loads(d), {"ok": False, "code": "bad"})
        self.assertEqual(len(self.calls), n0)          # nichts an den Phone-Server

    def test_permission(self):
        self.routes[:] = [("", 200, {"data": {}})]
        for reply in ("once", "reject"):
            st, d = self._req("POST", "/api/oc/permission", json.dumps(
                {"session": self.SID, "id": "pr_abc12345", "reply": reply}).encode(), self.admin)
            self.assertTrue(json.loads(d)["ok"])
        got = [json.loads(c[2]) for c in self.calls if c[0] == "POST"]
        self.assertEqual(got, [{"decision": "once"}, {"decision": "reject"}])   # exact body: OpenCode refuses other fields
        self.assertIn("/permission/pr_abc12345/reply", self.calls[0][1])
        n0 = len(self.calls)
        st, d = self._req("POST", "/api/oc/permission", json.dumps(
            {"session": self.SID, "id": "pr_abc12345", "reply": "always"}).encode(), self.admin)
        self.assertEqual(json.loads(d)["code"], "bad")                    # "immer" gibt es hier nicht
        self.assertEqual(len(self.calls), n0)

    def test_new_and_form(self):
        self.routes[:] = [("/api/session/active", 200, {"data": {}}),
                          ("/api/project", 200, {"data": [{"canonical": str(self.dir)}]}),
                          ("/api/session?parentID", 200, {"data": []}),
                          ("", 200, {"data": {"id": "ses_new99999"}})]
        st, d = self._req("POST", "/api/oc/new", json.dumps({"dir": str(self.dir / "nope")}).encode(), self.admin)
        self.assertEqual(json.loads(d)["code"], "bad")
        self.assertFalse(any(c[0] == "POST" for c in self.calls))
        st, d = self._req("POST", "/api/oc/new", json.dumps({"dir": str(self.dir)}).encode(), self.admin)
        r = json.loads(d)
        self.assertTrue(r["ok"])
        self.assertEqual(r["id"], "ses_new99999")
        created = [c for c in self.calls if c[0] == "POST" and c[1] == "/api/session"]
        self.assertEqual(json.loads(created[0][2]), {"location": {"directory": str(self.dir)}})
        self.calls.clear()
        st, d = self._req("POST", "/api/oc/form", json.dumps(
            {"session": self.SID, "id": "fm_abc12345", "answer": {"q": "ja"}}).encode(), self.admin)
        self.assertTrue(json.loads(d)["ok"])
        self.assertEqual(json.loads(self.calls[0][2]), {"answer": {"q": "ja"}})
        self.assertIn("/form/fm_abc12345/reply", self.calls[0][1])
        n0 = len(self.calls)
        st, d = self._req("POST", "/api/oc/form", json.dumps(
            {"session": "../x", "id": "fm_abc12345", "answer": {}}).encode(), self.admin)
        self.assertEqual(json.loads(d)["code"], "bad")
        self.assertEqual(len(self.calls), n0)

    def test_family_403(self):
        for m, p in (("GET", "/api/oc/state"), ("GET", "/api/oc/session?id=" + self.SID),
                     ("POST", "/api/oc/prompt")):
            st, d = self._req(m, p, b"{}" if m == "POST" else None, self.fam, ip=self.fip)
            self.assertEqual(st, 403, d)
            self.assertFalse(json.loads(d)["ok"])
        self.assertEqual(self.calls, [])

    def test_csrf(self):
        h = dict(self.admin)
        del h["X-CSRF-Token"]
        st, d = self._req("POST", "/api/oc/prompt", b"{}", h)
        self.assertEqual(st, 403, d)
        self.assertFalse(self.calls)

    def test_disabled_source(self):
        old = L.SOURCES_STATE["disabled"]
        try:
            L.SOURCES_STATE["disabled"] = set(old) | {"opencode"}
            st, d = self._req("GET", "/api/oc/state", headers=self.admin)
            self.assertEqual(st, 403, d)
            self.assertFalse(json.loads(d)["ok"])
        finally:
            L.SOURCES_STATE["disabled"] = old
        self.assertFalse(self.calls)

    def test_secret_and_log(self):
        self.routes[:] = [("", 200, {"data": {"id": "msg_q"}})]
        bodies = []
        for m, p, b in (("GET", "/api/oc/state", None),
                        ("GET", "/api/oc/session?id=" + self.SID, None),
                        ("POST", "/api/oc/prompt", json.dumps(
                            {"id": self.SID, "text": "geheimerText", "nonce": "z" * 16}).encode())):
            st, d = self._req(m, p, b, self.admin)
            bodies.append(d)
        for d in bodies:
            self.assertNotIn(self.cred, d.decode("utf-8", "replace"))
        joined = "\n".join(self.log_lines)
        self.assertIn("OpenCode-Tab", joined)
        self.assertNotIn(self.cred, joined)
        self.assertNotIn("geheimerText", joined)

    def test_errors(self):
        self.routes[:] = [("", 401, {"error": "x"})]
        st, d = self._req("GET", "/api/oc/state", headers=self.admin)
        self.assertEqual(json.loads(d), {"ok": False, "code": "auth"})
        self.routes[:] = [("", 404, {"error": "x"})]
        st, d = self._req("GET", "/api/oc/session?id=" + self.SID, headers=self.admin)
        self.assertEqual(json.loads(d), {"ok": False, "code": "missing"})
        L._oct_base = lambda: (_ for _ in ()).throw(L.OctError("down"))
        st, d = self._req("GET", "/api/oc/state", headers=self.admin)
        self.assertEqual(json.loads(d), {"ok": False, "code": "down"})

    def test_dry_run(self):
        self.routes[:] = [("", 200, {"data": {"id": "msg_d"}})]
        L.DRY_RUN = True
        try:
            st, d = self._req("POST", "/api/oc/prompt", json.dumps(
                {"id": self.SID, "text": "x", "nonce": "d" * 16}).encode(), self.admin)
            self.assertEqual(json.loads(d), {"ok": True, "dry_run": True})
        finally:
            L.DRY_RUN = False
        self.assertFalse(any(c[0] == "POST" for c in self.calls))
        self.assertIn("[DRY-RUN]", "\n".join(self.log_lines))

    def _mroutes(self):
        # Der falsche Server: Sitzung mit Modell, zwei Provider, Modelle mit Geheimnissen und einem
        # ausgeschalteten. Die Dashboard-Antwort darf nur provider/provider_name/id/name/variants zeigen.
        info = {"data": {"id": self.SID, "title": "T", "time": {"updated": 5, "created": 1},
                         "model": {"id": "m1", "providerID": "basalt", "variant": "high"},
                         "location": {"directory": str(self.dir)}}}
        self.routes[:] = [("/api/session/" + self.SID, 200, info),
                          ("/api/provider", 200, {"data": [{"id": "basalt", "name": "Basalt (lokal)"},
                                                           {"id": "strata", "name": "Strata"}]}),
                          ("/api/model", 200, {"data": [
                              {"id": "m1", "providerID": "basalt", "name": "Modell Eins", "enabled": True,
                               "variants": [{"id": "high", "settings": {"k": "GEHEIM"}}],
                               "settings": {"tok": "GEHEIM"}, "compatibility": {"x": 1}, "package": "p"},
                              {"id": "m2", "providerID": "strata", "name": "Modell Zwei", "enabled": True},
                              {"id": "m3", "providerID": "basalt", "name": "Modell Drei", "enabled": False}]})]

    def test_models_list(self):
        from urllib.parse import quote
        self._mroutes()
        st, d = self._req("GET", "/api/oc/models?id=" + self.SID, headers=self.admin)
        self.assertEqual(st, 200, d)
        r = json.loads(d)
        self.assertTrue(r["ok"])
        self.assertEqual(r["via"], "phone")
        self.assertEqual(r["models"], [
            {"provider": "basalt", "provider_name": "Basalt (lokal)", "id": "m1",
             "name": "Modell Eins", "variants": ["high"]},
            {"provider": "strata", "provider_name": "Strata", "id": "m2",
             "name": "Modell Zwei", "variants": []}])          # m3 ist ausgeschaltet
        self.assertEqual(r["current"], {"provider": "basalt", "id": "m1", "variant": "high"})
        for bad in ("GEHEIM", "settings", "compatibility", "package", self.cred):
            self.assertNotIn(bad, d.decode("utf-8", "replace"))
        q = "location%5Bdirectory%5D=" + quote(str(self.dir), safe="")   # Ordner kommt aus der Sitzung
        self.assertTrue(any(c[1] == "/api/provider?" + q for c in self.calls))
        self.assertTrue(any(c[1] == "/api/model?" + q for c in self.calls))

    def test_model_post(self):
        self._mroutes()
        st, d = self._req("POST", "/api/oc/model", json.dumps(
            {"id": self.SID, "provider": "basalt", "model": "m1", "variant": "high"}).encode(), self.admin)
        self.assertEqual(json.loads(d), {"ok": True})
        posts = [c for c in self.calls if c[0] == "POST"]
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0][1], "/api/session/" + self.SID + "/model")
        self.assertEqual(json.loads(posts[0][2]),
                         {"model": {"id": "m1", "providerID": "basalt", "variant": "high"}})   # exakter Koerper
        self.assertIn("model m1", "\n".join(self.log_lines))
        self.assertNotIn("GEHEIM", "\n".join(self.log_lines))
        self.calls.clear()
        st, d = self._req("POST", "/api/oc/model", json.dumps(
            {"id": self.SID, "provider": "strata", "model": "m2", "variant": ""}).encode(), self.admin)
        self.assertEqual(json.loads(d), {"ok": True})
        self.assertEqual(json.loads(self.calls[-1][2]),
                         {"model": {"id": "m2", "providerID": "strata"}})      # ohne Variante: kein Variant-Schluessel
        n = len([c for c in self.calls if c[0] == "POST"])
        for bad in ({"provider": "x", "model": "m1"},                        # Provider unbekannt
                    {"provider": "basalt", "model": "nope"},                 # Modell unbekannt
                    {"provider": "basalt", "model": "m1", "variant": "turbo"},   # Variante gibt es nicht
                    {"provider": 5, "model": "m1"},                          # falscher Typ
                    {"provider": "basalt", "model": None},
                    {"provider": "basalt", "model": "m1", "variant": 7},
                    {"provider": "", "model": "m1"}):
            b = {"id": self.SID}
            b.update(bad)
            st, d = self._req("POST", "/api/oc/model", json.dumps(b).encode(), self.admin)
            self.assertEqual(json.loads(d), {"ok": False, "code": "bad"}, bad)
        self.assertEqual(len([c for c in self.calls if c[0] == "POST"]), n)   # kein Schreibaufruf
        st, d = self._req("POST", "/api/oc/model", json.dumps(
            {"id": "../x", "provider": "basalt", "model": "m1"}).encode(), self.admin)
        self.assertEqual(json.loads(d), {"ok": False, "code": "bad"})

    def test_model_access(self):
        self._mroutes()
        body = json.dumps({"id": self.SID, "provider": "basalt", "model": "m1", "variant": "high"}).encode()
        st, d = self._req("GET", "/api/oc/models?id=" + self.SID, headers=self.fam, ip=self.fip)
        self.assertEqual(st, 403, d)
        st, d = self._req("POST", "/api/oc/model", body, self.fam, ip=self.fip)
        self.assertEqual(st, 403, d)
        self.assertFalse(self.calls)
        h = dict(self.admin)
        del h["X-CSRF-Token"]
        st, d = self._req("POST", "/api/oc/model", body, h)
        self.assertEqual(st, 403, d)
        self.assertFalse(self.calls)
        L.DRY_RUN = True
        try:
            st, d = self._req("POST", "/api/oc/model", body, self.admin)
            self.assertEqual(json.loads(d), {"ok": True, "dry_run": True})
        finally:
            L.DRY_RUN = False
        self.assertFalse(any(c[0] == "POST" for c in self.calls))            # Trockendurchlauf schreibt nichts
        self.assertIn("[DRY-RUN]", "\n".join(self.log_lines))

    def test_row_model(self):
        sess = lambda model: [dict({"id": self.SID, "title": "T", "time": {"updated": 5},
                                    "location": {"directory": str(self.dir)}}, model=model)]
        self.routes[:] = [("/api/session/active", 200, {"data": {}}),
                          ("/api/project", 200, {"data": []}),
                          ("/api/session?parentID", 200, {"data": sess({"id": "m9", "providerID": "p1",
                                                                        "variant": "default"})}),
                          ("/api/model", 200, {"data": []})]
        st, d = self._req("GET", "/api/oc/state", headers=self.admin)
        row = json.loads(d)["sessions"][0]
        self.assertEqual((row["model"], row["provider"], row["variant"], row["model_name"]),
                         ("m9", "p1", "", "m9"))                             # "default" wird zu ""
        self.routes[2] = ("/api/session?parentID", 200, {"data": sess(None)})
        st, d = self._req("GET", "/api/oc/state", headers=self.admin)
        row = json.loads(d)["sessions"][0]
        self.assertEqual((row["model"], row["provider"], row["variant"], row["model_name"]),
                         ("", "", "", ""))                                   # ohne Modell: alles leer

    def test_model_names_cache(self):
        sess = [{"id": self.SID, "title": "T", "time": {"updated": 5},
                 "model": {"id": "m1", "providerID": "basalt"},
                 "location": {"directory": str(self.dir)}}]
        self.routes[:] = [("/api/session/active", 200, {"data": {}}),
                          ("/api/project", 200, {"data": []}),
                          ("/api/session?parentID", 200, {"data": sess}),
                          ("/api/model", 200, {"data": [{"id": "m1", "providerID": "basalt",
                                                         "name": "Schoen"}]})]
        st, d = self._req("GET", "/api/oc/state", headers=self.admin)
        self.assertEqual(json.loads(d)["sessions"][0]["model_name"], "Schoen")
        self._req("GET", "/api/oc/state", headers=self.admin)
        self.assertEqual(len([c for c in self.calls if c[1] == "/api/model"]), 1)   # Karte 60 s gecacht
        self.routes[3] = ("/api/model", 500, {"error": "x"})
        L._OCT_NAMES.update(at=0.0, map=None)                                 # Karte abgelaufen: ein Versuch
        st, d = self._req("GET", "/api/oc/state", headers=self.admin)
        r = json.loads(d)
        self.assertTrue(r["ok"])                                              # Fehler bricht state nicht
        self.assertEqual(r["sessions"][0]["model_name"], "m1")                # Fallback auf die id
        n = len([c for c in self.calls if c[1] == "/api/model"])
        self._req("GET", "/api/oc/state", headers=self.admin)
        self.assertEqual(len([c for c in self.calls if c[1] == "/api/model"]), n)   # Fehler ebenfalls gecacht

    def test_model_sig(self):
        self._mroutes()
        st, d = self._req("GET", "/api/oc/session?id=" + self.SID, headers=self.admin)
        r1 = json.loads(d)
        self.assertEqual(r1["session"]["model_name"], "Modell Eins")
        self.routes[0] = ("/api/session/" + self.SID, 200, {"data": {
            "id": self.SID, "title": "T", "time": {"updated": 5, "created": 1},
            "model": {"id": "m2", "providerID": "strata"},
            "location": {"directory": str(self.dir)}}})
        st, d = self._req("GET", "/api/oc/session?id=%s&sig=%s" % (self.SID, r1["sig"]), headers=self.admin)
        r2 = json.loads(d)
        self.assertNotEqual(r2["sig"], r1["sig"])                             # sig aendert sich mit dem Modell
        self.assertEqual(r2["session"]["model"], "m2")

    def test_ui_model(self):
        html = L.UI_FILE.read_text(encoding="utf-8")
        for i in ("octModel", "octModelBox", "octModelSel", "octVarSel", "octModelGo",
                  "octModelClose", "octModelHint"):
            self.assertIn('id="%s"' % i, html)
        for k in ("oct_model_default", "oct_var_std", "oct_lv_none", "oct_lv_low", "oct_lv_medium",
                  "oct_lv_high", "oct_lv_xhigh", "oct_lv_max", "oct_model_go", "oct_model_close",
                  "oct_model_done", "oct_model_hint", "oct_model_local", "oct_model_sel",
                  "oct_var_sel", "oct_model_load", "oct_model_pick"):
            self.assertGreaterEqual(html.count(k + ":"), 2, k)                # DE- und EN-Tabelle
        self.assertIn('"/api/oc/models?id="', html)
        self.assertIn("body.oct-full #octModelBox{flex:0 1 auto;min-height:0;overflow-y:auto}", html)
        self.assertIn(".oct-model{display:block;width:100%;", html)
        self.assertIn("s.model_name", html)                                    # Modell in den Listenzeilen
        # an unchanged poll has no session: touching r.session there would throw and stop the polling
        show = html[html.index("function octShow(r){"):html.index("function octDraw(){")]
        before = show[:show.index("if (!r.same) {")]
        self.assertIn("if (r.session) OCT.sess = r.session;", before)
        self.assertNotIn("r.session.", before)

    def test_cold_folder_model_list(self):
        # OpenCode returns an empty list for a folder it has just opened, and the full one shortly after
        self._mroutes()
        real, left = L._oct_call, [2]

        def cold(path, *a, **k):
            if path.startswith("/api/model") and left[0]:
                left[0] -= 1
                return {"data": []}
            return real(path, *a, **k)

        L._oct_call = cold
        self.addCleanup(setattr, L, "_oct_call", real)
        self.assertEqual([m["id"] for m in L.oct_models(self.SID)["models"]], ["m1", "m2"])
        left[0] = 1
        self.assertEqual(L._oct_model_names(), {})
        self.assertGreater(time.time() - L._OCT_NAMES["at"], 50)      # an empty list is not kept for 60 s
        L._OCT_NAMES["at"] -= 6
        self.assertEqual(L._oct_model_names()[("basalt", "m1")], "Modell Eins")
        L._oct_call = lambda path, *a, **k: {"data": []} if path.startswith("/api/model") else real(path, *a, **k)
        self.addCleanup(setattr, L, "_OCT_COLD_WAIT", L._OCT_COLD_WAIT)
        L._OCT_COLD_WAIT = 0
        self.assertEqual(L.oct_models(self.SID)["models"], [])         # really empty: ends, no endless loop

    def test_running_helpers(self):
        # only running helpers of this session, only title and model; nothing is asked when nobody else works
        kid = lambda i, parent: {"id": i, "parentID": parent, "title": "T" + i[-1], "model": {"id": "m1", "providerID": "x", "settings": {"k": "v"}}}
        calls, real = [], L._oct_call
        self.addCleanup(setattr, L, "_oct_call", real)

        def fake(path, *a, **k):
            calls.append(path)
            if path.startswith("/api/session?parentID=" + self.SID):
                return {"data": [kid("ses_helper1", self.SID), kid("ses_helper2", self.SID), kid("ses_helper3", "ses_other")]}
            return {"data": []}

        L._oct_call = fake
        self.assertEqual(L._oct_helpers(self.SID, {self.SID: {}}), [])
        self.assertEqual(calls, [])
        got = L._oct_helpers(self.SID, {"ses_helper1": {}, "ses_helper3": {}})
        self.assertEqual(got, [{"title": "T1", "model_name": "m1"}])

        def broken(path, *a, **k):
            raise L.OctError("failed")

        L._oct_call = broken
        self.assertEqual(L._oct_helpers(self.SID, {"ses_helper1": {}}), [])

    def test_status_line_and_growing_input(self):
        html = (Path(L.__file__).parent / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn("interactive-widget=resizes-content", html)       # the phone keyboard must not cover the input
        self.assertRegex(html, r"#octInput\{field-sizing:content")
        self.assertIn('id="octState"', html)
        for key in ("oct_st_ready", "oct_st_ask", "oct_st_think", "oct_st_write", "oct_st_tool", "oct_st_help"):
            self.assertEqual(html.count(key + ":\""), 2, key)

    def test_prompt_images(self):
        import base64
        self.routes[:] = [("", 200, {"data": {"id": "msg_z"}})]
        uri = lambda kind, raw: "data:image/%s;base64,%s" % (kind, base64.b64encode(raw).decode())
        png, big = b"\x89PNG\r\n\x1a\n" + b"x" * 20, b"\xff\xd8\xff" + b"x" * 990000

        def send(images, nonce):
            st, d = self._req("POST", "/api/oc/prompt", json.dumps(
                {"id": self.SID, "text": "hallo", "nonce": nonce, "images": images}).encode(), self.admin)
            return json.loads(d)

        self.assertTrue(send([uri("png", png)] + [uri("jpeg", big)] * 3, "i" * 16)["ok"])      # four large ones fit into the body limit
        sent = json.loads([c for c in self.calls if c[1].endswith("/prompt")][-1][2])
        self.assertEqual([f["name"] for f in sent["files"]], ["image-1.png", "image-2.jpeg", "image-3.jpeg", "image-4.jpeg"])
        self.assertEqual(set(sent["files"][0]), {"uri", "name"})
        n0 = len(self.calls)
        for i, bad in enumerate((["file:///C:/Windows/win.ini"], ["media:abc"], ["https://example.com/a.png"], [uri("svg+xml", b"<svg/>")],
                                 [uri("png", b"no image")], ["data:image/png;base64,%%%"], [uri("jpeg", big + b"x" * 20000)],
                                 [uri("png", png)] * 5, "text", [5])):
            self.assertEqual(send(bad, "bad-nonce-%06d" % i), {"ok": False, "code": "bad"}, i)
        self.assertEqual(len(self.calls), n0)          # nothing reaches OpenCode
        self.assertTrue(send([], "e" * 16)["ok"])
        self.assertNotIn("files", json.loads(self.calls[-1][2]))

    def test_same_answer_has_no_session(self):
        self._mroutes()
        st, d = self._req("GET", "/api/oc/session?id=" + self.SID, headers=self.admin)
        sig = json.loads(d)["sig"]
        st, d = self._req("GET", "/api/oc/session?id=%s&sig=%s" % (self.SID, sig), headers=self.admin)
        self.assertEqual(json.loads(d), {"ok": True, "same": True, "sig": sig})

    def test_ui_keys(self):
        html = L.UI_FILE.read_text(encoding="utf-8")
        used = set(re.findall(r'data-i18n(?:-ph|-aria)?="(oct_[a-z_]+)"', html))
        used |= {k for k in re.findall(r't\("(oct_[a-z_]+)"', html) if not k.endswith("_")}
        used |= {"oct_e_" + c for c in ("down", "auth", "missing", "bad", "failed")}
        used |= {"oct_n_" + n for n in ("synthetic", "compaction", "failed", "interrupted")}
        self.assertGreater(len(used), 25)
        for k in sorted(used):
            self.assertGreaterEqual(html.count(k + ":"), 2, k)      # DE- und EN-Tabelle
        self.assertGreaterEqual(html.count("tab_opencode:"), 2)
        self.assertIn('t === "opencode" && octOff()', html)         # Familie/aus: Tab wird ausgeblendet
        self.assertIn('data-tab="opencode"', html)
        show = html[html.index("function showTab(id){"):html.index('document.querySelectorAll(".tab").forEach(b => b.addEventListener("click"')]
        self.assertIn("\n  octWake();", show)                       # on every change: leaving the tab stops the polling
        self.assertIn("#octSess{flex:1 1 auto;min-height:0;display:flex", html)

if __name__ == "__main__":
    unittest.main(verbosity=2)
