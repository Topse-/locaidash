# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
"""Offline unit tests (standard library only). Nothing is started, stopped or sent:
platform helpers are replaced with stubs and dry_run is on.
Run:  python -m unittest discover -s tests -v"""
import importlib
import json
import os
import secrets
import sys
import tempfile
import unittest
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="locaidash-test-"))
(TMP / "pw.txt").write_text(secrets.token_urlsafe(24), encoding="utf-8")
(TMP / "basalt" / "models").mkdir(parents=True)
CFG = {"port": 8097, "bind": "127.0.0.1", "password_file": str(TMP / "pw.txt"),
       "data_dir": str(TMP / "data"), "log_dir": str(TMP / "logs"), "dry_run": True,
       "allowed_hosts": ["127.0.0.1", "localhost", "my-pc.lan"],
       "paths": {"basalt_root": str(TMP / "basalt"), "tools_dir": str(TMP)},
       "backup": {"script": str(TMP / "backup.ps1"), "target_dir": str(TMP / "bk")},
       "roles": {"family_can_start_models": False}}
(TMP / "config.json").write_text(json.dumps(CFG), encoding="utf-8")
(TMP / "backup.ps1").write_text("# test", encoding="utf-8")
os.environ["LOCAIDASH_CONFIG"] = str(TMP / "config.json")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
L = importlib.import_module("locaidash")

# stubs: no netstat/CIM/nvidia-smi/powershell
L.listeners = lambda: {}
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

    def test_roles(self):
        self.assertTrue(L.role_allows("admin", "power_shutdown"))
        for a in ("power_shutdown", "backup", "owui_restart", "stop_all", "basalt_start", "model_start", "speedtest"):
            self.assertFalse(L.role_allows("family", a), a)
        L.FAMILY_CAN_START_MODELS = True
        try:
            self.assertTrue(L.role_allows("family", "model_start"))
            self.assertFalse(L.role_allows("family", "basalt_stop"))
        finally:
            L.FAMILY_CAN_START_MODELS = False
        self.assertEqual(L.device_role({}), "admin")              # devices from v0.1.0
        self.assertEqual(L.device_role({"role": "family"}), "family")
        self.assertEqual(L.device_role({"role": "root"}), "family")  # unknown -> least privilege
        self.assertEqual(L.ctx_role({"local": True, "device": None}), "admin")

    def test_dry_run_actions(self):
        for name in ("owui_restart", "searxng_restart", "opencode_restart", "power_shutdown", "strata_stop", "stop_all"):
            r = L.run_action(name, {}, "test")
            self.assertTrue(r.get("dry_run"), name)
            self.assertIn("DRY-RUN", r["message"])
        r = L.run_action("owui_restart", {}, "test")
        self.assertEqual(len(r["plan"]), 2)
        self.assertIn("-File", r["plan"][1])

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

    def test_speed_history(self):
        for i in range(L.SPEED_KEEP + 3):
            L.speed_record({"at": "x", "engine": "Basalt", "model": "m", "tok_s": i, "tokens": 10, "ttft_ms": 5})
        h = L.speed_history()
        self.assertEqual(len(h), L.SPEED_KEEP)
        self.assertEqual(h[-1]["tok_s"], L.SPEED_KEEP + 2)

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

    def test_sources(self):
        self.assertFalse(L.sources_set_state({"order": ["basalt"], "enabled": {}})["ok"])
        order = ["opencode", "basalt", "strata", "owui", "searxng"]
        r = L.sources_set_state({"order": order, "enabled": {"searxng": False}})
        self.assertTrue(r["ok"], r)
        cfg = json.loads((TMP / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["sources"], {"order": order, "disabled": ["searxng"]})
        self.assertTrue(list(TMP.glob("config.json.bak-*")))
        self.assertFalse(L.source_enabled(L.action_source("searxng_restart")))
        self.assertTrue(L.source_enabled(L.action_source("power_shutdown")))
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
