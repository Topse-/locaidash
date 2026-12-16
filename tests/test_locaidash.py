# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
"""Offline unit tests (standard library only). Nothing is started, stopped or sent:
platform helpers are replaced with stubs and dry_run is on.
Run:  python -m unittest discover -s tests -v"""
import importlib
import inspect
import base64
import io
import json
import os
import re
import secrets
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
import zipfile
import zlib
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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

    def test_roles(self):
        self.assertTrue(L.role_allows("admin", "power_shutdown"))
        for a in ("power_shutdown", "backup", "owui_restart", "stop_all", "basalt_start", "model_start",
                  "searxng_start", "opencode_pc_start", "opencode_pc_stop", "opencode_desktop_start",
                  "opencode_desktop_stop", "speedtest"):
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
                         "power_shutdown", "strata_stop", "stop_all"):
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

    def test_router(self):
        ok = ["http://192.168.1.1", "http://fritz.box", "https://fritz.box/", "http://10.0.0.1:8080/admin",
              "http://172.20.1.1", "http://router.lan", "http://gw.home", "http://box.local", "http://speedport.ip",
              "http://router"]
        bad = ["ftp://192.168.1.1", "http://8.8.8.8", "http://172.32.0.1", "http://127.0.0.1", "http://localhost",
               "http://example.com", "http://evil.com/fritz.box", "http://fritz.box.evil.com", "javascript:alert(1)",
               "http://192.168.1.1:99999", "http://192.168.1.1/a b", "http://user@192.168.1.1", "http://[::1]/",
               "http://192.168.1.1/../x", "http://999.1.1.1", "http://0x7f000001"]
        for u in ok:
            self.assertIsNone(L.validate_router_url(u)[1], u)
        for u in bad:
            self.assertIsNotNone(L.validate_router_url(u)[1], u)
        # migration from links.fritzbox; nothing set = no link
        self.assertEqual(L._router_from_cfg({"links": {"fritzbox": "http://fritz.box"}}), {"label": "Fritzbox", "url": "http://fritz.box"})
        self.assertIsNone(L._router_from_cfg({}))
        self.assertIsNone(L._router_from_cfg({"router": {"label": "", "url": ""}, "links": {"fritzbox": "http://fritz.box"}}))
        self.assertIsNone(L._router_from_cfg({"links": {"fritzbox": "http://example.com"}}))
        self.assertFalse(L.sources_router({"label": "R", "url": "http://example.com"})["ok"])
        self.assertFalse(L.sources_router({"label": "<b>", "url": "http://192.168.1.1"})["ok"])
        r = L.sources_router({"label": "Speedport", "url": "http://192.168.2.1"})
        self.assertTrue(r["ok"], r)
        self.assertEqual(json.loads((TMP / "config.json").read_text(encoding="utf-8"))["router"], {"label": "Speedport", "url": "http://192.168.2.1"})
        self.assertIn('"router": {"label": "Speedport"', L.main_page("n", "c", True, "127.0.0.1"))
        self.assertTrue(L.sources_router({"label": "", "url": ""})["ok"])
        self.assertIsNone(L.ROUTER)
        self.assertIn('"router": null', L.main_page("n", "c", True, "127.0.0.1"))
        self.assertIn("Router address must be", L.tr(L.sources_router({"url": "http://1.1.1.1"})["message"], "en"))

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
        # strict validation against the fixed tab list
        self.assertFalse(L.ui_set_hide({"hide": ["evil"]})["ok"])
        self.assertFalse(L.ui_set_hide({"hide": "logs"})["ok"])
        self.assertFalse(L.ui_set_hide({})["ok"])
        # valid: normalized to the fixed order, written to config.json, state and BOOT updated
        r = L.ui_set_hide({"hide": ["logs", "overview", "logs"]})
        self.assertTrue(r["ok"], r)
        self.assertEqual(L.UI_HIDE, ["overview", "logs"])
        cfg = json.loads((TMP / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["ui"]["hide"], ["overview", "logs"])
        self.assertIn('"ui_hide": ["overview", "logs"]', L.main_page("n", "c", True, "127.0.0.1"))
        self.assertIn('"ui_hide": ["overview", "logs"]', json.dumps(L.sources_payload(False)))
        # the settings page has the "Bereiche" card with all five areas
        s = L.settings_page("de", "n", "c", True)
        self.assertIn('id="hidebox"', s)
        for k in ("set_hide_overview", "set_hide_engines", "set_hide_services", "set_hide_history", "set_hide_logs"):
            self.assertIn(k, s)
        # the home page hides hidden tabs via BOOT.ui_hide; all hidden -> only the hero
        home = L.main_page("n", "c", True, "127.0.0.1")
        self.assertIn("new Set(BOOT.ui_hide", home)
        self.assertIn('if (!VISIBLE.length) document.querySelectorAll(".pane").forEach(p => p.hidden = true);', home)
        # empty list clears everything again
        self.assertTrue(L.ui_set_hide({"hide": []})["ok"])
        self.assertEqual(L.UI_HIDE, [])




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
        self.assertIn("disabled", src_remote)  # router fields still locked when not local

    def test_ca_link_on_home_visible_to_family(self):
        """Paired devices skip /pair, so the cert download must live on the dashboard for every role."""
        for role, local, host in (("admin", True, "127.0.0.1"), ("family", False, "192.168.1.20")):
            html = L.main_page("n", "csrf", local, host, role)
            self.assertIn('href="/ca.crt"', html, role)
            self.assertIn('id="caDl"', html, role)
            self.assertIn("Zertifikat herunterladen", html, role)
            self.assertIn("CA-Zertifikat", html, role)
            # the cert block and its section are not admin-only; logs still are
            self.assertNotIn('id="sec-logs" data-admin', html)
            self.assertNotIn('id="caDl" data-admin', html)
            self.assertIn('id="logBox" data-admin="1"', html)
            self.assertIn('id="lastAction" data-admin="1"', html)

    def test_home_uses_tabs_with_five_panes(self):
        """Variant B: the hero stays above a tab bar; five panes replace the old accordion."""
        html = L.main_page("n", "csrf", True, "127.0.0.1", "admin")
        self.assertIn('class="tabs"', html)
        for tab in ("overview", "engines", "services", "history", "logs"):
            self.assertIn('data-tab="%s"' % tab, html, tab)
            self.assertIn('id="pane-%s"' % tab, html, tab)
        # the last used tab is remembered; logs load lazily the first time the pane opens
        self.assertIn('localStorage.setItem("aib_tab", id)', html)
        self.assertIn('if (id === "logs" && !logsData) loadLogs();', html)
        # no accordion leftovers
        self.assertNotIn("details.sec", html)
        self.assertNotIn("aib_open_", html)
        # placement: lock state + last action in Übersicht, log box + certificate in Protokoll
        overview = html[html.index('id="pane-overview"'):html.index('id="pane-engines"')]
        self.assertIn('id="lockState"', overview)
        self.assertIn('id="lastAction" data-admin="1"', overview)
        self.assertIn('id="stGrid"', overview)
        logs_pane = html[html.index('id="pane-logs"'):]
        self.assertIn('id="logBox" data-admin="1"', logs_pane)
        self.assertIn('id="caDl"', logs_pane)

    def test_fullstop_button_is_muted(self):
        ui = Path(__file__).resolve().parents[1] / "ui" / "index.html"
        css = ui.read_text(encoding="utf-8")
        import re
        block = re.search(r"\.fullstop\{[^}]+\}", css)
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
        self.assertIn(".fullstop:hover:not(:disabled)", css)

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



# ---- mock engines (standard library HTTP server on 127.0.0.1, random port). They answer the documented
# endpoints of each engine type so the real load/unload code paths run without touching real engines.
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
        self.assertEqual(self.role_of(ph)["role"], "admin")          # no role = admin, as before
        short = secrets.token_urlsafe(22)                            # shorter than any issued key
        L.devices_save({"devices": [{"id": "s1", "label": "kurz", "hash": L._sha(short), "role": "admin"}]})
        c = self.client(self.PHONE)
        c.jar["aib_device"] = short
        st, h, _d = c.req("GET", "/login")
        self.assertEqual((st, h["location"]), (303, "/pair"))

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

    def test_thirty_remote_fails_lock_every_remote_but_not_the_pc(self):
        ad, pc, csrf = self.pair(self.PHONE, "admin", "Phone")
        self.pickup(ad)
        self.sign_out_to_password_form(ad)
        # 30 failures from (simulated) other remote IPs in the window lock all remote logins ...
        L.GLOBAL_FAILS[:] = [time.time() - 10] * 30
        self.assertEqual(L.FAILS.get(self.PHONE), None)              # ... this IP has no fails of its own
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
                                                 "listeners", "wait_port", "_owui_cmd", "spawn_watched", "ps_file")}
        L.OWUI_DIR, L.OWUI_START, L.OWUI_STOP = self.d, self.start, self.stop
        L.OWUI_START_TIMEOUT, L.OWUI_POLL = 20, 0.05
        L.listeners = lambda: {}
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
        for readme, head in (("README.md", "Install with an AI assistant"), ("README.de.md", "Installation mit KI-Assistent")):
            r = self.text(self.ROOT / readme)
            self.assertIn(head, r)
            self.assertIn("AGENTS.md", r)
            self.assertIn("templates/open-webui", r)
        self.assertIn("AGENTS.md", self.text(self.ROOT / "CHANGELOG.md").split("## [0.3.0]")[0])
        for p in (self.ROOT / "AGENTS.md", self.ROOT / "README.md", self.ROOT / "README.de.md", *self.TPL.glob("*")):
            self.assertNotIn("Hand" + "y", self.text(p), p.name)

class WindowsCore(unittest.TestCase):
    """Windows core scope: WSL module off by default, fail-fast buttons, neutral templates and example config."""
    ROOT = Path(__file__).resolve().parent.parent

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="core-", dir=TMP))
        self.saved = {k: getattr(L, k) for k in ("OC_START", "OC_STOP", "OC_PC_BASALT", "SEARX_START", "SEARX_STOP",
                                                 "STRATA_STOP", "listeners", "spawn_watched", "ps_file", "_script_cmd", "_pc_spawn",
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
        self.assertEqual(ui.count('class="st wslrow"'), 4)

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
        for readme in ("README.md", "README.de.md"):
            r = self.text(self.ROOT / readme)
            self.assertIn("wsl", r.lower())
            self.assertIn("templates/opencode", r)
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
