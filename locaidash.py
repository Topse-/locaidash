# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
# This program is free software under the GNU Affero General Public License v3 (see LICENSE); WITHOUT ANY WARRANTY.
"""locAIdash - a small, self-hosted control panel for a local AI PC (home network only).

Python standard library only. Only built-in actions, never arbitrary commands.
All personal paths, ports and addresses live in config.json (see config.example.json).
Secrets (password file, device store) are kept outside the code.

License: AGPL-3.0-only (see LICENSE).
"""
from __future__ import annotations

import array
import base64
import contextlib
import ctypes
import hashlib
import hmac
import html as htmlmod
import ipaddress
import io
import json
import os
import queue
import re
import secrets
import ssl
import shutil
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
import zlib
from datetime import datetime, timedelta
from html.parser import HTMLParser
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlencode, urljoin, urlsplit

APP_DIR = Path(__file__).resolve().parent
CONFIG_FILE = Path(os.environ.get("LOCAIDASH_CONFIG") or (APP_DIR / "config.json"))


def _x(p: str) -> Path:
    """Expand %VARS% / ~ and make relative paths relative to the app folder."""
    q = Path(os.path.expanduser(os.path.expandvars(str(p))))
    return q if q.is_absolute() else (APP_DIR / q)


# plan T6 (R15): these boolean config flags fail closed - they must be real JSON
# true/false (or absent, then the default at each read applies). Text/number values
# ("false", 0, 1, ...) are never converted, startup stops with a clear message.
_BOOL_FLAGS = (
    ("searxng_autostart",),
    ("tls", "enabled"),
    ("dry_run",),
    ("roles", "family_can_start_models"),
    ("roles", "family_can_speedtest"),
    ("chat", "whisper", "enabled"),
    ("chat", "ocr", "enabled"),
    ("chat", "rag", "enabled"),
    ("engine_exclusive",),
    ("wsl", "enabled"),
    ("updates", "enabled"),
    ("updates", "basalt"),
    ("backup", "selectable"),
)


def _strata_models_problem(cfg) -> str:
    """'' when 'strata_models' is absent, null, or a list of well-formed entries with unique
    IDs; otherwise a clear message. Fail-closed in load_config() like the boolean flags."""
    paths = cfg.get("paths")
    if isinstance(paths, dict):
        for pk in ("strata_start", "strata_setup"):
            if paths.get(pk) is not None and not isinstance(paths[pk], str):
                return f"config.json: 'paths.{pk}' must be a string"
    ms = cfg.get("strata_models")
    if ms is None:
        return ""
    if not isinstance(ms, list):
        return "config.json: 'strata_models' must be a list"
    seen = set()
    for i, m in enumerate(ms):
        if not isinstance(m, dict):
            return f"config.json: 'strata_models[{i}]' must be an object"
        for key in ("id", "label", "family", "model"):
            if not isinstance(m.get(key), str) or not m[key].strip():
                return f"config.json: 'strata_models[{i}].{key}' must be a non-empty string"
        if m["id"] in seen:
            return f"config.json: duplicate id '{m['id']}' in 'strata_models'"
        seen.add(m["id"])
        ctx = m.get("context")
        if ctx is not None and (isinstance(ctx, bool) or not isinstance(ctx, (str, int))):
            return f"config.json: 'strata_models[{i}].context' must be a string or number"
        est = m.get("est_mib")
        if est is not None and (isinstance(est, bool) or not isinstance(est, (int, float)) or est <= 0):
            return f"config.json: 'strata_models[{i}].est_mib' must be a positive number"
    return ""


def _config_problem(cfg) -> str:
    """'' when the config has object shape and every boolean flag is a real bool or
    absent; otherwise a clear message naming the offending key. Checked in
    load_config(), before any global flag is read and before the listener opens."""
    if not isinstance(cfg, dict):
        return "config.json must contain a JSON object"
    problem = _strata_models_problem(cfg)
    if problem:
        return problem
    for path in _BOOL_FLAGS:
        name = ".".join(path)
        node, skip = cfg, False
        for depth, key in enumerate(path[:-1]):
            if not isinstance(node, dict):
                return f"config.json: '{'.'.join(path[:depth])}' must be an object"
            node = node.get(key)
            if node is None:            # absent or null section: defaults apply (as before)
                skip = True
                break
        if skip:
            continue
        if not isinstance(node, dict):
            return f"config.json: '{'.'.join(path[:-1])}' must be an object"
        if path[-1] in node and not isinstance(node[path[-1]], bool):
            return f"config.json: '{name}' must be true or false"
    return ""


def load_config() -> dict:
    if not CONFIG_FILE.exists():
        print(f"ERROR: {CONFIG_FILE} not found. Copy config.example.json to config.json and adjust it.")
        sys.exit(1)
    cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig"))
    problem = _config_problem(cfg)
    if problem:
        print(f"ERROR: {CONFIG_FILE}: {problem}")
        sys.exit(1)
    return cfg


CFG = load_config()
_P = CFG.get("paths", {})

PORT = int(CFG.get("port", 8098))
BIND = str(CFG.get("bind", "0.0.0.0"))
DATA_DIR = _x(CFG.get("data_dir", "data"))
LOG_DIR = _x(CFG.get("log_dir", "logs"))
ACTION_LOG = LOG_DIR / "locaidash-actions.log"
DEVICE_STORE = DATA_DIR / "devices.json"
PW_FILE = _x(CFG["password_file"])
TOOLS = _x(_P.get("tools_dir", ""))

BASALT_ROOT = _x(_P.get("basalt_root", r"C:\basalt"))
BASALT_HELPER = BASALT_ROOT / "basalt-model.py"
BASALT_BIN = BASALT_ROOT / "bin" / "basalt.exe"
BASALT_CONFIG = BASALT_ROOT / "basalt_config.json"


def basalt_config_files() -> list:
    """Alle Basalt-Configs (basalt_config.json + basalt_config.<name>.json).

    Ab Basalt 0.7 kann ein Server nur Modelle der Config wechseln, mit der er gestartet
    wurde. Modelle mit eigenen Flags (z. B. Qwen4-35B-A3B) liegen deshalb in einer eigenen
    Datei; Dashboard und Hilfsprogramm lesen alle, damit Auswahl und Kontextgroesse stimmen.
    """
    files = [BASALT_CONFIG]
    for p in sorted(BASALT_ROOT.glob("basalt_config.*.json")):
        if p not in files:
            files.append(p)
    return [p for p in files if p.exists()]


def _basalt_config_pref(model_file: str, files: list | None = None) -> list:
    """basalt_config_files() ordered by which file the Basalt start script reads for a model.

    A specific basalt_config.<name>.json whose '-'-separated tokens all occur in the
    lowercased model file name wins (most tokens first); failing that the other specific
    files keep their sorted order; basalt_config.json is the last fallback. basalt_config_entry
    and basalt_context share this so settings are shown and written to the file the server
    actually starts with, not the first one that happens to list the model."""
    files = basalt_config_files() if files is None else files
    low = str(model_file or "").lower()
    prefix, suffix = "basalt_config.", ".json"

    def rank(p: Path):
        name = p.name
        if name == "basalt_config.json":
            return (2, 0)                       # default config: last
        if name.startswith(prefix) and name.endswith(suffix):
            toks = [t for t in name[len(prefix):-len(suffix)].split("-") if t]
            if toks and all(t.lower() in low for t in toks):
                return (0, -len(toks))          # every token matches: most tokens first
        return (1, 0)                           # other specific file: keep sorted order

    return sorted(files, key=rank)              # stable: equal ranks keep the given order


BASALT_CUDA = BASALT_ROOT / "cuda-libs"
BASALT_MODELS = _x(_P["basalt_models_dir"]) if _P.get("basalt_models_dir") else BASALT_ROOT / "models"
BASALT_KEY = BASALT_ROOT / "basalt-api.key"

STRATA_DESKTOP = _x(_P.get("strata_desktop", r"%LOCALAPPDATA%\Programs\Strata\strata-desktop.exe"))
STRATA_STOP = TOOLS / "Strata-stop.ps1"
STRATA_INSTANCES = _x(_P.get("strata_instances", r"%USERPROFILE%\.strata\data\native-instances"))
STRATA_LOG_DIR = _x(_P.get("strata_log_dir", r"%LOCALAPPDATA%\Strata\install"))
# Optional start script (paths.strata_start): when set, Strata starts through this script with the
# model chosen in the Strata dropdown. Without it, the Strata app (strata-desktop.exe) starts as before.
# The selection is the configured list (strata_models) plus the models found in Strata's own run
# configs and tables (strata_models_all below); configured entries always win.
_strata_start_p = str(_P.get("strata_start") or "").strip()
STRATA_START = _x(_strata_start_p) if _strata_start_p else None
# Optional override for where Strata's setup.py is read from (paths.strata_setup): when set, model
# discovery uses that file only (no fallback); otherwise the newest version directory under
# %LOCALAPPDATA%\Strata\components\control is auto-detected. setup.py is read as TEXT only.
_strata_setup_p = str(_P.get("strata_setup") or "").strip()
STRATA_SETUP = _x(_strata_setup_p) if _strata_setup_p else None


def _strata_models_cfg() -> list[dict]:
    """The explicitly configured Strata models (strata_models). load_config() already rejects
    malformed entries with a clear message; this only normalises the valid ones."""
    out = []
    for m in CFG.get("strata_models") or []:
        if not isinstance(m, dict):
            continue
        est_raw = m.get("est_mib")
        try:
            est_mib = int(est_raw) if est_raw is not None else None
        except (TypeError, ValueError):
            est_mib = None
        entry = {"id": str(m.get("id") or "").strip(), "label": str(m.get("label") or "").strip(),
                 "family": str(m.get("family") or "").strip(), "model": str(m.get("model") or "").strip(),
                 "context": "" if m.get("context") is None else str(m.get("context")).strip(),
                 "est_mib": est_mib}
        if entry["id"] and entry["family"] and entry["model"]:
            out.append(entry)
    return out


STRATA_MODELS = _strata_models_cfg()


# --- Strata model discovery (28.12.): ---------------------------------------------
# Besides the configured strata_models, the start selection also lists the models Strata itself
# knows about: every run config in Strata\install (strata-<tag>.json) whose family and model key
# resolve unambiguously against Strata's own tables. Those tables (setup.py and
# strata_control\*_family.py) are read as TEXT only - regex, never imported, never executed, and
# no Strata program is started. A run config is skipped when its family or the exact casing of
# its model key stays undetermined: discovery never guesses. Configured entries always win (same
# family+model case-insensitively, or the same id); discovery results are cached for a few seconds.
_STRATA_DISCOVER_TTL = 5.0
_STRATA_DISCOVER_CACHE: dict = {"key": None, "ts": 0.0, "models": []}


def _strata_setup_path():
    r"""Where Strata's setup.py is: paths.strata_setup when configured (that file only, no
    fallback), else the newest version directory under %LOCALAPPDATA%\Strata\components\control.
    None when nothing is there - discovery then stays empty and the selection is the configured
    list, exactly as before."""
    if STRATA_SETUP is not None:
        return STRATA_SETUP if STRATA_SETUP.is_file() else None
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "Strata" / "components" / "control"
    try:
        dirs = [d for d in base.iterdir() if d.is_dir()]
    except OSError:
        return None

    def _ver(d):
        try:
            return tuple(int(part) for part in d.name.split("."))
        except ValueError:
            return (0,)

    best = max(dirs, key=_ver, default=None)
    cand = best / "setup.py" if best is not None else None
    return cand if cand is not None and cand.is_file() else None


def _strata_fam_block(text: str, name: str) -> str:
    """The setup.py block `NAME = { ... }` (up to the closing brace at column 0), '' when absent."""
    m = re.search(rf"^{name} = \{{", text, re.M)
    if not m:
        return ""
    end = re.search(r"^\}", text[m.end():], re.M)
    return text[m.start():m.end() + end.end()] if end else ""


def _strata_fam_entries(block: str) -> dict:
    """{family key: (title, name)} from a FAMILIES-style block: entries open at 4-space indent
    with `"key": {`; title and name are the first quoted values inside the entry's slice (up to
    the next entry or the block end). An entry without a name cannot match a run config later,
    so it is skipped."""
    out = {}
    starts = list(re.finditer(r'^ {4}"([^"]+)": \{', block, re.M))
    for i, m in enumerate(starts):
        chunk = block[m.start():(starts[i + 1].start() if i + 1 < len(starts) else len(block))]
        nm = re.search(r'"name": "([^"]*)"', chunk)
        if not nm or not nm.group(1):
            continue
        tm = re.search(r'"title": "([^"]*)"', chunk)
        out[m.group(1)] = (tm.group(1) if tm and tm.group(1) else m.group(1), nm.group(1))
    return out


def _strata_quoted(text: str) -> set:
    """Every single- and double-quoted string of a source text: the model keys (with their
    casings) live there. The values are only compared, never interpreted."""
    out = set()
    for m in re.finditer(r'"([^"\n]*)"|\'([^\'\n]*)\'', text):
        out.add(m.group(1) if m.group(1) is not None else m.group(2))
    return out


def _strata_model_exact(remainder: str, quoted: set, text: str):
    """The model key with its exact casing for a lowercased remainder: the quoted strings of the
    family's scope that equal the remainder case-insensitively (FULL strings). None when nothing
    matches or the casing stays ambiguous - a structured dict key (`"KEY":` followed by `{`, `(`
    or `[`) breaks the tie when it is the only candidate; otherwise discovery never guesses."""
    hits = {q for q in quoted if q and q.lower() == remainder.lower()}
    if len(hits) == 1:
        return next(iter(hits))
    if not hits:
        return None
    structured = {q for q in hits
                  if re.search(r"[\"']" + re.escape(q) + r"[\"']\s*:\s*[{(\[]", text)}
    return next(iter(structured)) if len(structured) == 1 else None


def _strata_run_configs() -> list:
    r"""(tag, model_name) of every readable Strata run config (Strata\install\strata-*.json,
    .choices files skipped), newest first. A config counts only when it names at least one
    --model/--pack path and ALL of them exist; when one is missing the model is not really
    there, so the config is skipped."""
    out = []
    for path, j in _strata_json_newest(STRATA_LOG_DIR, "strata-*.json",
                                       accept=lambda p: not p.stem.endswith(".choices")):
        stem = path.stem
        if not stem.startswith("strata-"):
            continue
        name = str(j.get("model_name") or j.get("model") or "").strip()
        if not name:
            continue
        args = j.get("args") or []
        paths = [str(args[i + 1]) for i, a in enumerate(args[:-1]) if a in ("--model", "--pack")]
        if not paths or not all(Path(p).exists() for p in paths):
            continue
        out.append((stem[len("strata-"):], name))
    return out


def _strata_discover() -> list:
    """The discovered Strata models (see the block comment above). [] when setup.py, the family
    modules or the run configs are missing/unreadable - the selection is then exactly the
    configured list."""
    setup_path = _strata_setup_path()
    if setup_path is None:
        return []
    try:
        setup_text = setup_path.read_text(encoding="utf-8-sig")
    except Exception:
        return []
    # family name (lower) -> (family key, title, scope text). Regular families take key/title/name
    # from setup.py's FAMILIES / OWN_PATH_FAMILIES (scope: the whole setup.py); special families
    # take FAMILY/TITLE from their own strata_control module (scope: that module only, so keys of
    # one family never leak into another).
    fams = {}
    for block_name in ("FAMILIES", "OWN_PATH_FAMILIES"):
        for key, (title, name) in _strata_fam_entries(_strata_fam_block(setup_text, block_name)).items():
            fams[name.lower()] = (key, title, setup_text)
    try:
        mods = sorted((setup_path.parent / "strata_control").glob("*_family.py"))
    except OSError:
        mods = []
    for mp in mods:
        try:
            mtext = mp.read_text(encoding="utf-8-sig")
        except Exception:
            continue
        fm = re.search(r'^FAMILY = "([^"]+)"', mtext, re.M)
        if not fm or not fm.group(1):
            continue
        tm = re.search(r'^TITLE = "([^"]*)"', mtext, re.M)
        fams[fm.group(1).lower()] = (fm.group(1), tm.group(1) if tm and tm.group(1) else fm.group(1), mtext)
    quoted_cache = {}
    out = []
    for tag, name in _strata_run_configs():
        low = name.lower()
        best = None
        for fname, info in fams.items():
            # longest family name wins: "qwenx-long-" must match before "qwenx-"
            if low.startswith(fname + "-") and (best is None or len(fname) > len(best[0])):
                best = (fname, info)
        if best is None:
            continue                        # unknown family: never guess
        fname, (key, title, scope) = best
        qid = id(scope)
        if qid not in quoted_cache:
            quoted_cache[qid] = _strata_quoted(scope)
        model = _strata_model_exact(low[len(fname) + 1:], quoted_cache[qid], scope)
        if model is None:
            continue                        # model key unknown or its casing ambiguous: skip
        out.append({"id": tag, "label": f"{title} {model}", "family": key, "model": model,
                    "context": "", "est_mib": None})
    return out


def strata_models_all() -> list:
    """The Strata start selection: the configured entries (STRATA_MODELS) first - they always
    win - plus the models discovered in Strata's run configs and tables. Every former
    STRATA_MODELS user goes through here, so newly discovered models show up without a restart.
    The configured list is read at call time; discovery is cached for _STRATA_DISCOVER_TTL
    seconds and a discovery failure falls back to the configured list."""
    key = (str(STRATA_LOG_DIR), str(STRATA_SETUP))
    now = time.time()
    if _STRATA_DISCOVER_CACHE["key"] != key or now - _STRATA_DISCOVER_CACHE["ts"] > _STRATA_DISCOVER_TTL:
        try:
            _STRATA_DISCOVER_CACHE["models"] = _strata_discover()
        except Exception:
            _STRATA_DISCOVER_CACHE["models"] = []
        _STRATA_DISCOVER_CACHE["key"] = key
        _STRATA_DISCOVER_CACHE["ts"] = now
    out = list(STRATA_MODELS)
    ids = {m["id"] for m in out}
    taken = {(str(m.get("family", "")).lower(), str(m.get("model", "")).lower()) for m in out}
    for m in _STRATA_DISCOVER_CACHE["models"]:
        if m["id"] in ids or (m["family"].lower(), m["model"].lower()) in taken:
            continue
        out.append(m)
        ids.add(m["id"])
        taken.add((m["family"].lower(), m["model"].lower()))
    return out


def strata_model_entry(model_id) -> dict | None:
    """The entry for a model ID (configured or discovered), or None. This is the server-side
    whitelist check."""
    mid = str(model_id or "").strip()
    return next((m for m in strata_models_all() if m["id"] == mid), None)

OWUI_DIR = _x(_P.get("owui_dir", r"C:\open-webui"))
OWUI_START = OWUI_DIR / "start-owui.ps1"
OWUI_STOP = OWUI_DIR / "stop-owui.ps1"
OC_START = TOOLS / "OpenCode-Server-start.ps1"
OC_STOP = TOOLS / "OpenCode-Server-stop.ps1"
OC_PC_BASALT = TOOLS / "Basalt-opencode.ps1"
OC_CFG = TOOLS / "opencode.config.json"   # the config the phone start script reads (password_file etc.)
# OpenCode desktop app (paths.opencode_desktop): the app uses its own configuration (engine/model),
# the dashboard only starts/stops it. Its log folder reports the (random) service port per app start.
OC_DESKTOP = _x(_P.get("opencode_desktop", r"%LOCALAPPDATA%\Programs\ai.opencode.desktop\OpenCode.exe"))
OC_DESKTOP_LOGS = Path(os.path.expandvars(r"%APPDATA%\ai.opencode.desktop\logs"))
OC_DESKTOP_CLI = OC_DESKTOP.parent / "opencode-cli.exe"   # CLI shipped with the desktop app (service start)
# where the OpenCode background service registers itself (same rule as OpenCode's own client)
OC_SERVICE_FILE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "opencode" / "service.json"
# OpenCode PC project pulldown (optional): projects_root = folder with one subfolder per project;
# only real subfolders are ever offered (never arbitrary paths). default_project preselects; the
# last started project is remembered in data/opencode-pc.json so phone and PC show the same choice.
_OC_PC = CFG.get("opencode_pc") or {}
OC_PC_ROOT = _x(_OC_PC.get("projects_root", "")) if str(_OC_PC.get("projects_root", "")).strip() else None
OC_PC_DEFAULT = str(_OC_PC.get("default_project", "")).strip()
OC_PC_STATE = DATA_DIR / "opencode-pc.json"
SEARX_START = TOOLS / "SearXNG-start.ps1"
SEARX_STOP = TOOLS / "SearXNG-stop.ps1"
PY = Path(sys.executable).with_name("python.exe")

PORTS = {"basalt": 8080, "strata": 18500, "owui": 3000, "opencode": 4096, "searxng": 8888}
PORTS.update({k: int(v) for k, v in (CFG.get("ports") or {}).items() if k in PORTS})

ALLOWED_NETS = [ipaddress.ip_network(n) for n in CFG.get("allowed_networks", ["127.0.0.0/8", "::1/128"])]
ALLOWED_HOSTS = {h.lower() for h in CFG.get("allowed_hosts", [])}
LINKS = CFG.get("links", {})
CFG_WSL_DISTRO = str((CFG.get("wsl") or {}).get("distro_preferred", "Ubuntu-24.04"))
CFG_ODYSSEUS_PROJECT = str((CFG.get("wsl") or {}).get("odysseus_project", "odysseus"))
# WSL is an optional module (off by default): without wsl.enabled there are no wsl.exe/docker calls,
# no WSL status rows and no "wsl --shutdown" in AI Full Stop.
WSL_ENABLED = (CFG.get("wsl") or {}).get("enabled", False) is True
# Engine update check (27.12.): on by default; the settings page (/settings, admin) can switch it off
# via "updates": {"enabled": false}. When on, a background thread compares the local Basalt/Strata
# version with the latest GitHub release at start and then about once a day while locAIdash
# runs (see updates_check / updates_loop below).
UPDATES_ENABLED = (CFG.get("updates") or {}).get("enabled", True) is not False
# 29.12.: updates.basalt - only literal false switches the Basalt update function off (no GitHub
# request for Basalt, no hint/button; the local version stays visible). For users who update
# Basalt through the Basalt desktop app: this does NOT make locAIdash compatible with that app,
# it only hides the update function. Strata is not affected.
UPDATES_BASALT = (CFG.get("updates") or {}).get("basalt", True) is not False
# Dashboard areas (home tabs) that can be hidden via "ui": {"hide": [...] } in config.json.
# Fixed list; managed server-wide via the "Bereiche" card on the sources page (/settings, admin).
# 19.12.: "engines" and "services" merged into "steuerung"; UI_HIDE_ALIAS keeps old
# config values working (they map onto the merged tab).
UI_TABS = ("steuerung", "chat", "opencode", "benchmark", "history")
UI_HIDE_ALIAS = {"engines": "steuerung", "services": "steuerung"}
UI_HIDE = [t for t in UI_TABS if t in {UI_HIDE_ALIAS.get(h, h) for h in ((CFG.get("ui") or {}).get("hide") or []) if isinstance(h, str)}]
SEARXNG_RESUME_TASK = str(CFG.get("searxng_resume_task", "") or "").strip()
# SearXNG starts by itself when locAIdash starts (decision 16.12.): chat web search and tiles
# expect it to run. The chat tab's ensure and the standby resume task stay as they are.
SEARXNG_AUTOSTART = bool(CFG.get("searxng_autostart", True))
VRAM_WARN_MIB = int(CFG.get("vram_warn_mib", 2048))
_TLS = CFG.get("tls") or {}
TLS_ENABLED = bool(_TLS.get("enabled", False))
TLS_CERT = _x(_TLS.get("cert", "data/tls/locaidash.crt"))
TLS_KEY = _x(_TLS.get("key", "data/tls/locaidash.key"))
# Public CA only (download at /ca.crt). Never the private key; path comes from the config, not the request.
TLS_CA = _x(_TLS.get("ca", "data/tls/locaidash-ca.crt"))
SCHEME = "https" if TLS_ENABLED else "http"
SPEED = CFG.get("speedtest") or {}
# dry_run: never start/stop anything, only report what would happen (for tests and demos)
DRY_RUN = bool(CFG.get("dry_run", False))
# roles: paired devices are "admin" or "family"; localhost is always admin
ROLES_CFG = CFG.get("roles") or {}
FAMILY_CAN_START_MODELS = bool(ROLES_CFG.get("family_can_start_models", False))
FAMILY_CAN_SPEEDTEST = bool(ROLES_CFG.get("family_can_speedtest", False))
# Chat tab: local chat with the model that is currently loaded (never a cloud service).
# vision_models: model ids that may receive an image. searxng_url: local SearXNG for web search
# (loopback only). family: fixed system prompt + hard limits for family devices (no server storage).
CHAT_CFG = CFG.get("chat") or {}
CHAT_VISION = [str(m) for m in (CHAT_CFG.get("vision_models") or [])]
def _searxng_url_cfg() -> str:
    """chat.searxng_url must stay on loopback: web search is local-only (plan T4)."""
    default = f"http://127.0.0.1:{PORTS['searxng']}"
    u = str(CHAT_CFG.get("searxng_url") or "").strip()
    if not u:
        return default
    try:
        p = urlsplit(u)
        if p.scheme in ("http", "https") and (p.hostname or "").lower() in ("127.0.0.1", "localhost", "::1"):
            return u
    except ValueError:
        pass
    return default


CHAT_SEARXNG_URL = _searxng_url_cfg()
_FAM = CHAT_CFG.get("family") or {}
CHAT_FAMILY = {
    "system_prompt": str(_FAM.get("system_prompt")
                         or "Du bist ein hilfsbereiter Assistent fuer die Familie. Antworte kurz und in einfacher Sprache."),
    "max_answer_tokens": max(64, int(_FAM.get("max_answer_tokens", 400))),
    "max_message_chars": max(80, int(_FAM.get("max_message_chars", 500))),
    "context_messages": max(2, int(_FAM.get("context_messages", 10))),
    # a document attachment must not exceed the family context limits (review 13.12.)
    "doc_max_chars": max(200, int(_FAM.get("doc_max_chars", 2000))),
}
# voice input (16.12.): local speech-to-text with faster-whisper in its own venv — never a
# cloud service, the audio never leaves the PC. The dashboard stays stdlib-only: the
# transcription runs as a subprocess (templates/whisper/transcribe.py). Off until configured.
_WH = CHAT_CFG.get("whisper") or {}
WHISPER_ON = bool(_WH.get("enabled", False))
# _x("") would resolve to APP_DIR itself (an empty path becomes "." -> the app folder) and,
# being truthy, would swallow the "or" fallback — so expand only non-empty values
_wh_py = str(_WH.get("python_exe") or "").strip()
_wh_script = str(_WH.get("script") or "").strip()
_wh_models = str(_WH.get("model_dir") or "").strip()
WHISPER_PY = _x(_wh_py) if _wh_py else Path("")
WHISPER_SCRIPT = _x(_wh_script) if _wh_script else (APP_DIR / "templates" / "whisper" / "transcribe.py")
WHISPER_MODELS = _x(_wh_models) if _wh_models else Path("")
WHISPER_MODEL = str(_WH.get("model_size") or "small")
WHISPER_LANG = str(_WH.get("language") or "")          # "" = let Whisper detect the language
WHISPER_TIMEOUT = max(15, int(_WH.get("timeout_s", 180)))
WHISPER_MAX_BYTES = max(65536, int(_WH.get("max_bytes", 3_000_000)))   # under CHAT_BODY_MAX


def whisper_ready() -> bool:
    """Voice input is usable when it is enabled and the venv python + script exist
    (is_file: a misconfigured directory must not pass as "ready")."""
    return (WHISPER_ON and bool(str(_WH.get("python_exe") or "").strip())
            and WHISPER_PY.is_file() and WHISPER_SCRIPT.is_file())


# OCR (18.12., Stufe 1): gescannte PDFs und Fotos werden durchsuchbarer Text — ueber einen
# kurzen CPU-Subprozess (RapidOCR in eigener venv, templates/ocr/ocr.py). Nichts bleibt
# dauerhaft im Speicher, die GPU bleibt frei. Aus bis konfiguriert. Gleiche Pfad-Regel wie
# bei Whisper: _x("") nur, wenn der Wert nicht leer ist (Regression 16.12.).
_OCR = CHAT_CFG.get("ocr") or {}
OCR_ON = bool(_OCR.get("enabled", False))
_ocr_py = str(_OCR.get("python_exe") or "").strip()
OCR_PY = _x(_ocr_py) if _ocr_py else Path("")
_ocr_models = str(_OCR.get("model_dir") or "").strip()
OCR_MODELS = _x(_ocr_models) if _ocr_models else Path("")
OCR_SCRIPT = APP_DIR / "templates" / "ocr" / "ocr.py"
OCR_LANG = str(_OCR.get("lang") or "de")        # PP-OCRv6-Sprachcode (de, en, fr, ...); alle Codes nutzen dasselbe mehrsprachige Modell
try:
    OCR_TIMEOUT = max(30, int(_OCR.get("timeout_s", 300)))
except (TypeError, ValueError):
    OCR_TIMEOUT = 300
try:
    OCR_MAX_BYTES = max(262144, int(_OCR.get("max_bytes", 100_000_000)))
except (TypeError, ValueError):
    OCR_MAX_BYTES = 100_000_000
# Bild-Endungen, die die Bibliothek zusaetzlich zu den Dokumenten annimmt (18.12., Topse):
# OCR ist gebaut, damit genau diese Fotos durchsuchbar werden.
OCR_IMG_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif")


def ocr_ready() -> bool:
    """OCR is usable when it is enabled and the venv python + helper script exist
    (is_file: a misconfigured directory must not pass as "ready")."""
    return (OCR_ON and bool(str(_OCR.get("python_exe") or "").strip())
            and OCR_PY.is_file() and OCR_SCRIPT.is_file())


class OcrHelperError(RuntimeError):
    """The OCR helper failed or is not ready. .code is one of: missing | timeout |
    bad_ext | too_large | unreadable | no_text | failed | bad_output."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


_OCR_ERROR_TEXTS = {
    "missing": "OCR ist nicht bereit. Bitte templates/ocr/README.md folgen "
               "(Python-venv einrichten und den Pfad in config.json pruefen).",
    "no_text": "Im Bild wurde kein Text erkannt.",
    "unreadable": "Die Datei konnte nicht gelesen werden.",
    "too_large": "Die Datei ist groesser als das OCR-Limit.",
    "bad_ext": "Der Datei-Typ wird fuer die Texterkennung nicht unterstuetzt.",
    "failed": "Texterkennung fehlgeschlagen.",
    "bad_output": "Unerwartete Antwort vom OCR-Hilfescript.",
}


def _ocr_error_text(e: OcrHelperError) -> str:
    if e.code == "timeout":
        return (f"Die Texterkennung hat laenger als {OCR_TIMEOUT} Sekunden gedauert "
                f"und wurde abgebrochen.")
    base = _OCR_ERROR_TEXTS.get(e.code, "Texterkennung fehlgeschlagen.")
    detail = (e.detail or "").strip()
    if detail and e.code in ("unreadable", "failed", "bad_output"):
        return f"{base} ({detail[:200]})"
    return base


def ocr_helper_run(args: list) -> dict:
    """Run the OCR helper (templates/ocr/ocr.py) with the configured venv python — a short
    CPU subprocess (NO_WINDOW like everywhere else) — and return its single JSON line from
    stdout. The seam tests monkeypatch this."""
    if not OCR_SCRIPT.is_file():
        raise OcrHelperError("missing", f"Hilfescript fehlt: {OCR_SCRIPT}")
    if not str(OCR_PY) or not OCR_PY.is_file():
        raise OcrHelperError("missing", f"venv-python fehlt: {OCR_PY}")
    cmd = [str(OCR_PY), str(OCR_SCRIPT)] + [str(a) for a in args]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=OCR_TIMEOUT,
                           creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise OcrHelperError("timeout", f"OCR lief laenger als {OCR_TIMEOUT}s")
    except OSError as e:
        raise OcrHelperError("failed", f"OCR-Prozess nicht startbar: {e}")
    line = ""
    for ln in reversed((p.stdout or b"").decode("utf-8", "replace").splitlines()):
        if ln.strip().startswith("{"):
            line = ln
            break
    if not line:
        raise OcrHelperError("bad_output", f"Keine JSON-Antwort (Exit {p.returncode})")
    try:
        res = json.loads(line)
    except ValueError:
        raise OcrHelperError("bad_output", "Antwort war kein JSON")
    if not isinstance(res, dict):
        raise OcrHelperError("bad_output", "Antwort war kein Objekt")
    return res


def ocr_pages_of(src: Path) -> list:
    """Run the OCR helper on one file (image or PDF) and return its page texts as
    [{"page": N|null, "text": "..."}] — the same shape rag.py produces, so rag_chunk can
    consume it directly. Raises OcrHelperError; the temp output is always removed."""
    tmpdir = DATA_DIR / "tmp"
    tmpdir.mkdir(parents=True, exist_ok=True)
    fd, out = tempfile.mkstemp(prefix="locaidash-ocr-", suffix=".json", dir=str(tmpdir))
    os.close(fd)
    args = ["ocr", "--in", str(src), "--out", out, "--max-bytes", OCR_MAX_BYTES]
    if str(OCR_MODELS):
        args += ["--model-dir", str(OCR_MODELS)]
    if OCR_LANG:
        args += ["--lang", OCR_LANG]
    try:
        res = ocr_helper_run(args)
        if not res.get("ok"):
            raise OcrHelperError(str(res.get("error") or "failed"),
                                 str(res.get("detail") or ""))
        return json.loads(Path(out).read_text(encoding="utf-8")).get("pages") or []
    finally:
        try:
            os.unlink(out)
        except OSError:
            pass


# RAG / "Bibliothek" (16.12.): large documents (> the small-attachment limit) are indexed
# completely locally: text -> chunks -> embeddings (multilingual-e5-base on the CPU, in its
# own venv via templates/rag/rag.py) -> one shared sqlite file. Nothing leaves the PC and the
# GPU stays untouched. Off until configured. The database is a system file in data/ (NOT in the
# RAG folder) and can always be rebuilt from the files in the RAG folder.
_RAG = CHAT_CFG.get("rag") or {}


def _rag_max_upload_mb(v) -> int:
    """Large-file limit: default 500 MB, clamped to 1..500 MB (plan contract Topse 16.12., raised 19.12.)."""
    try:
        n = int(v)
    except (TypeError, ValueError):
        n = 500
    return max(1, min(500, n))


def _rag_timeout_s(v) -> int:
    """Helper timeout: default 1800 s, floor 60 s; a broken config value falls back to
    the default instead of crashing the whole start-up (same rule as max_upload_mb)."""
    try:
        n = int(v)
    except (TypeError, ValueError):
        n = 1800
    return max(60, n)


RAG_ON = bool(_RAG.get("enabled", False))
_rag_py = str(_RAG.get("python_exe") or "").strip()
RAG_PY = _x(_rag_py) if _rag_py else Path("")
_rag_models = str(_RAG.get("model_dir") or "").strip()
RAG_MODELS = _x(_rag_models) if _rag_models else Path("")
RAG_SCRIPT = APP_DIR / "templates" / "rag" / "rag.py"
RAG_MAX_UPLOAD_MB = _rag_max_upload_mb(_RAG.get("max_upload_mb"))
RAG_TIMEOUT = _rag_timeout_s(_RAG.get("timeout_s"))
# Link-Abruf fuer die Bibliothek (Idee 24c, 17.12.): feste Grenzen, keine Config-Schrauben
RAG_LINK_TIMEOUT = 20          # Sekunden pro Netzwerk-Schritt (Verbindung + Lesen)
RAG_LINK_MAX_MB = 10           #hoechstens eine Seite pro Link
RAG_LINK_MAX_REDIRECT = 3      #Weiterleitungen werden selbst verfolgt und neu geprueft
# Pfad-Import fuer die Bibliothek (Weg B / Idee 23b, 18.12.): feste Grenzen wie bei den Links.
# Der Admin gibt einen Ordnerpfad vom PC ein; der Server durchlaeuft ihn selbst, es wird
# nichts hochgeladen. Pro Datei zaehlt das upload-Limit (max_upload_mb), dazu diese Grenzen.
RAG_IMPORT_MAX_FILES = 200     #hoechstens so viele Dokumente pro Import
RAG_IMPORT_MAX_DEPTH = 8       #Unterordner-Tiefe unter dem gewaehlten Wurzelordner
RAG_DIR = DATA_DIR / "rag"
# Weg B (18.12.): EINE gemeinsame Bibliothek fuer alle Chats. Jeder Chat durchsucht sie
# ganz; Unterordner sind Themen, keine Chat-Zugehoerigkeit mehr.
RAG_LIB_DIR = RAG_DIR / "bibliothek"
RAG_DB = DATA_DIR / "rag.sqlite3"

RAG_DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS collections (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    name    TEXT NOT NULL UNIQUE,
    created TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS documents (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    path          TEXT NOT NULL,
    kind          TEXT NOT NULL DEFAULT 'library',    -- 'library' (Weg B); 'chat'/'collection' = Altbestand
    owner_chat    TEXT NOT NULL DEFAULT '',          -- leer seit Weg B (nur Altbestand)
    collection_id INTEGER REFERENCES collections(id) ON DELETE SET NULL,   -- seit Weg B ungenutzt
    folder        TEXT NOT NULL DEFAULT '',          -- Thema-Unterordner in der Bibliothek (Weg B)
    size          INTEGER NOT NULL DEFAULT 0,
    source        TEXT NOT NULL DEFAULT '',          -- Ursprungs-Pfad vom Scan (leer bei Upload/Link)
    source_mtime  REAL NOT NULL DEFAULT 0,           -- Aenderungszeit der Quelle (Scan erkennt Aenderungen)
    shared        INTEGER NOT NULL DEFAULT 0,        -- 1 = released for everyone (family may search it)
    status        TEXT NOT NULL DEFAULT 'queued',    -- queued | indexing | ready | error
    error         TEXT NOT NULL DEFAULT '',
    created       TEXT NOT NULL DEFAULT (datetime('now')),
    indexed       TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS chunks (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id  INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page    INTEGER,                                 -- NULL = no page info (docx/txt/md)
    ordinal INTEGER NOT NULL,                        -- order inside the document
    text    TEXT NOT NULL,
    vec     BLOB NOT NULL                            -- normalized float32, little endian
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);
CREATE INDEX IF NOT EXISTS idx_docs_chat ON documents(owner_chat);
CREATE INDEX IF NOT EXISTS idx_docs_collection ON documents(collection_id);
"""


def rag_db_conn():
    """One connection per operation (plan decision 7); foreign keys must be on for the cascade."""
    conn = sqlite3.connect(str(RAG_DB), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def rag_db_init() -> None:
    """Create the RAG database if needed. Idempotent: the schema uses IF NOT EXISTS, and
    an older database gets the columns that newer releases expect added afterwards
    (Idee 23, 17.12.: 'folder'; Weg B, 18.12.: 'source'/'source_mtime' for the library
    scan). Older leftover columns (e.g. 'mtime') stay untouched - SQLite keeps them.
    Weg B (19.12.): ausserdem liegt der Bibliotheks-Ordner ab jetzt bereit."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    RAG_LIB_DIR.mkdir(parents=True, exist_ok=True)
    conn = rag_db_conn()
    try:
        conn.executescript(RAG_DB_SCHEMA)
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(documents)")}
        if "folder" not in cols:
            conn.execute("ALTER TABLE documents ADD COLUMN folder TEXT NOT NULL DEFAULT ''")
        if "source" not in cols:
            conn.execute("ALTER TABLE documents ADD COLUMN source TEXT NOT NULL DEFAULT ''")
        if "source_mtime" not in cols:
            conn.execute("ALTER TABLE documents ADD COLUMN source_mtime REAL NOT NULL DEFAULT 0")
        conn.commit()
    finally:
        conn.close()


# --- RAG endpoints (plan slice T3, 16.12.): Weg B (18.12.) - EINE Bibliothek fuer alle Chats ----
RAG_DOC_EXTS = (".pdf", ".txt", ".md", ".docx", ".htm", ".html") + OCR_IMG_EXTS
# htm/html: sichtbarer Text wie txt (Idee 24, 17.12.); Bilder: OCR macht sie durchsuchbar (18.12.)


def rag_doc_safe_name(name: str) -> str:
    """Filesystem-safe document name: basename only (no path parts), stripped, max 120 chars."""
    n = str(name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    return n[:120]


def rag_doc_ext_ok(name: str) -> bool:
    return name.lower().endswith(RAG_DOC_EXTS)


def _rag_safe_relpath(rel: str) -> str:
    """Sanitize a relative subfolder for whole-folder imports (Idee 23, 17.12.): any number
    of path segments, never '..' (cannot climb out of the target folder), no absolute parts,
    every segment filesystem-safe. '' when nothing usable is left. Depth is capped at 8
    segments, each segment at 60 chars, the whole path at 200."""
    out: list[str] = []
    for p in str(rel or "").replace("\\", "/").split("/"):
        p = p.strip()
        if not p or p == ".":
            continue
        if p == "..":
            continue                              # springt nie aus dem Zielordner heraus
        p = re.sub(r"[^\w.-]+", "_", p).strip("._")[:60]
        if p:
            out.append(p)
    return "/".join(out[:8])[:200]


def rag_import_scan(root: Path, max_bytes: int, max_files: int = RAG_IMPORT_MAX_FILES):
    """Weg B folder scan (Idee 23b, 18.12.): laeuft einen Ordner vom Server-PC durch und
    sammelt die Dokumente, die in die Bibliothek duerfen. Regeln: nur erlaubte Endungen
    (rag_doc_ext_ok), versteckte Dateien/Ordner werden uebersprungen, symlinks werden nie
    gefolgt, Dateien groesser als max_bytes oder tiefer als RAG_IMPORT_MAX_DEPTH zaehlen
    als uebersprungen. Der Unterordner unter root wird zum relativen 'folder'-Pfad der
    Datei (gleiche Form wie beim Weg-A-Ordner-Upload). Deterministische Reihenfolge
    (sortiert nach Pfad); mehr als max_files Treffer: die ersten max_files (sortiert)
    bleiben, der Rest zaehlt als uebersprungen. Gibt (files, skipped) zurueck, files ist
    eine Liste aus (Path, rel_folder)."""
    root = Path(root)
    files: list[tuple[Path, str]] = []
    skipped = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        try:
            depth = len(Path(dirpath).relative_to(root).parts)
        except ValueError:
            continue
        for fn in sorted(filenames):
            if fn.startswith("."):
                continue
            p = Path(dirpath) / fn
            if not rag_doc_ext_ok(fn):
                skipped += 1
                continue
            if depth > RAG_IMPORT_MAX_DEPTH:
                skipped += 1
                continue
            try:
                if p.is_symlink() or not p.is_file() or p.stat().st_size > max_bytes:
                    skipped += 1
                    continue
            except OSError:
                skipped += 1
                continue
            rel = _rag_safe_relpath(str(Path(dirpath).relative_to(root)))
            files.append((p, rel))
    files.sort(key=lambda t: str(t[0]).lower())
    if len(files) > max_files:
        skipped += len(files) - max_files
        files = files[:max_files]
    return files, skipped


# --- RAG link fetch (Idee 24c, 17.12.): eine oeffentliche Seite -> .html-Dokument ----------------
_RAG_URL_ERRORS = {
    "empty":   "Bitte einen Link eingeben.",
    "scheme":  "Nur http- oder https-Links sind erlaubt.",
    "private": "Interne oder lokale Adressen sind hier blockiert.",
    "resolve": "Diese Adresse liess sich nicht erreichen.",
}


def _rag_ip_public(ip) -> bool:
    return not (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_unspecified or ip.is_multicast or ip.is_reserved)


def rag_url_check(url: str):
    """Validate a library link: http/https only, real host, and the host must not point to a
    private/loopback/link-local address (SSRF guard - the dashboard fetches public pages only,
    never the router, the PC itself or the home network). Returns (url, "") on success or
    ("", code); code is a key of _RAG_URL_ERRORS. Hostnames are resolved and EVERY answer is
    checked (localhost lands on 127.0.0.1); runs again on every redirect target."""
    u = str(url or "").strip()
    if not u:
        return "", "empty"
    try:
        parts = urlsplit(u)
        scheme = parts.scheme.lower()
        host = (parts.hostname or "").strip("[]")
        if scheme not in ("http", "https") or not host:
            return "", "scheme"
        try:
            if not _rag_ip_public(ipaddress.ip_address(host)):
                return "", "private"
            return u, ""
        except ValueError:
            pass                                    # hostname: resolve below
        port = parts.port or (443 if scheme == "https" else 80)
        try:
            infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
        except (OSError, socket.gaierror):
            return "", "resolve"
        for info in infos:
            try:
                ip = ipaddress.ip_address(info[4][0])
            except ValueError:
                continue
            if not _rag_ip_public(ip):
                return "", "private"
        return u, ""
    except ValueError:
        return "", "scheme"


def rag_url_name(url: str) -> str:
    """Document name from a link: last path segment (de-urlencoded), else the host, else
    'link'; filesystem-safe and always ending in .html (the extractor reads .htm/.html)."""
    parts = urlsplit(url)
    segs = [p for p in parts.path.split("/") if p]
    base = unquote(segs[-1]) if segs else ""
    stem = base[:base.rfind(".")] if base.lower().endswith((".htm", ".html")) else base
    stem = re.sub(r"[^\w.-]+", "_", stem).strip("._-")[:100]
    return (stem or parts.hostname or "link") + ".html"


class _RagRedirect(Exception):
    """A 3xx answer while fetching a link; rag_url_fetch follows it itself (re-checks)."""

    def __init__(self, location: str, code: int):
        super().__init__(f"{code} -> {location}")
        self.location = location
        self.code = code


class _RagNoRedirect(urllib.request.HTTPRedirectHandler):
    """Turn 3xx into _RagRedirect so every redirect target passes rag_url_check again."""

    def http_error_301(self, req, fp, code, msg, headers):
        raise _RagRedirect(headers.get("Location") or "", code)

    http_error_302 = http_error_303 = http_error_307 = http_error_301
    if hasattr(urllib.request.HTTPRedirectHandler, "http_error_308"):
        http_error_308 = http_error_301


def rag_url_fetch(url: str) -> bytes:
    """Download one page for the library (Idee 24c). Every hop (start + redirects, at most
    RAG_LINK_MAX_REDIRECT) passes rag_url_check; the body is capped at RAG_LINK_MAX_MB.
    Raises RagHelperError with code 'bad_url' (detail = check code), 'too_large' or
    'unreadable'. The raw bytes are stored as .html; rag.py decodes and extracts them."""
    cur = url
    opener = urllib.request.build_opener(_RagNoRedirect())
    for _hop in range(RAG_LINK_MAX_REDIRECT + 1):
        clean, err = rag_url_check(cur)
        if err:
            raise RagHelperError("bad_url", err)
        req = urllib.request.Request(clean, headers={"User-Agent": "locaidash-rag/1.0"})
        try:
            with opener.open(req, timeout=RAG_LINK_TIMEOUT) as resp:
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if ctype and not any(k in ctype for k in ("html", "xml", "plain", "text")):
                    raise RagHelperError("unreadable", "Content-Type: " + ctype[:60])
                buf = io.BytesIO()
                limit = RAG_LINK_MAX_MB * 1024 * 1024
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    buf.write(chunk)
                    if buf.tell() > limit:
                        raise RagHelperError("too_large", f"> {RAG_LINK_MAX_MB} MB")
        except _RagRedirect as r:
            if not r.location:
                raise RagHelperError("unreadable", "Weiterleitung ohne Ziel")
            cur = urljoin(cur, r.location)
            continue
        except urllib.error.HTTPError as e:
            raise RagHelperError("unreadable", f"HTTP {e.code}")
        except (urllib.error.URLError, OSError) as e:
            raise RagHelperError("unreadable", str(getattr(e, "reason", e))[:120])
        return buf.getvalue()
    raise RagHelperError("unreadable", f"mehr als {RAG_LINK_MAX_REDIRECT} Weiterleitungen")


def _rag_free_path(folder: Path, name: str) -> Path:
    """First free file name inside the folder: 'd.pdf' -> 'd.pdf', then 'd_1.pdf', 'd_2.pdf', ...
    The name is claimed with O_EXCL, so two uploads racing for the same name cannot both
    write to one file. The claim leaves an empty file behind; the caller overwrites it
    immediately (and a failed write must never be indexed as a document)."""
    stem, dot, ext = name.rpartition(".")
    n = 0
    while True:
        if n == 0:
            cand = folder / name
        elif dot:
            cand = folder / (stem + "_" + str(n) + "." + ext)
        else:
            cand = folder / (name + "_" + str(n))
        try:
            fd = os.open(cand, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            n += 1
            continue
        os.close(fd)
        return cand


def _rag_doc_dict(r) -> dict:
    return {"id": r["id"], "name": r["name"], "path": r["path"], "kind": r["kind"],
            "owner_chat": r["owner_chat"], "collection_id": r["collection_id"],
            "folder": r["folder"] if "folder" in r.keys() else "",   # Idee 23
            "size": r["size"], "shared": bool(r["shared"]), "status": r["status"],
            "error": r["error"], "created": r["created"], "indexed": r["indexed"]}


def rag_doc_status(doc_id: int) -> dict | None:
    """One document row as a dict, None when missing (GET /api/rag/status)."""
    rag_db_init()
    conn = rag_db_conn()
    try:
        r = conn.execute("SELECT * FROM documents WHERE id=?", (int(doc_id),)).fetchone()
        return _rag_doc_dict(r) if r else None
    finally:
        conn.close()


def rag_docs_list() -> list[dict]:
    """All document rows of the library (GET /api/rag/docs). Weg B (18.12.): keine
    Chat- oder Sammlungs-Filter mehr - das Panel zeigt die EINE gemeinsame Bibliothek."""
    rag_db_init()
    conn = rag_db_conn()
    try:
        return [_rag_doc_dict(r)
                for r in conn.execute("SELECT * FROM documents ORDER BY id").fetchall()]
    finally:
        conn.close()


def rag_topics_list() -> list[str]:
    """The theme subfolders of the library (Weg B, 18.12.): die direkten Unterordner von
    data/rag/bibliothek (eine Ebene; tiefere Pfade aus Ordner-Importen bleiben, wie sie
    sind). Leerer Ordner oder Fehler => einfach keine Themen."""
    out: list[str] = []
    try:
        for p in sorted(RAG_LIB_DIR.iterdir(), key=lambda x: x.name.lower()):
            if p.is_dir() and not p.name.startswith("."):
                out.append(p.name)
    except OSError:
        pass
    return out


def rag_doc_set_shared(doc_id: int, shared: bool) -> dict:
    """Release toggle (plan option B): shared documents may be searched by family devices."""
    rag_db_init()
    conn = rag_db_conn()
    try:
        if not conn.execute("SELECT id FROM documents WHERE id=?", (int(doc_id),)).fetchone():
            return {"ok": False, "code": "not_found", "message": "Dokument nicht gefunden."}
        conn.execute("UPDATE documents SET shared=? WHERE id=?", (1 if shared else 0, int(doc_id)))
        conn.commit()
        return {"ok": True, "shared": bool(shared)}
    finally:
        conn.close()


def rag_doc_delete(doc_id: int) -> dict:
    """Delete ONE document (18.12., Punkt 4 "Aufräumen"): the row (its chunks cascade via
    foreign keys) and the file on disk. A parent folder under data/rag that became empty is
    removed too. Best effort on the file: a leftover file must never block the row delete."""
    rag_db_init()
    conn = rag_db_conn()
    try:
        r = conn.execute("SELECT path FROM documents WHERE id=?", (int(doc_id),)).fetchone()
        if not r:
            return {"ok": False, "code": "not_found", "message": "Dokument nicht gefunden."}
        conn.execute("DELETE FROM documents WHERE id=?", (int(doc_id),))
        conn.commit()
    finally:
        conn.close()
    p = str(r["path"] or "")
    if p:
        try:
            f = Path(p)
            if f.is_file():
                f.unlink()
                base = RAG_DIR.resolve()
                d = f.parent.resolve()
                while d != base and d.is_dir() and not any(d.iterdir()):
                    d.rmdir()
                    d = d.parent
        except Exception:
            pass
    return {"ok": True}


def rag_doc_rename(doc_id: int, name) -> dict:
    """Rename a document's display name (18.12., Punkt 4). Only the DB name changes - the
    file on disk keeps its name - so chat citations show the new name. Same name rules as
    the upload (filesystem-safe basename, max 120 chars); no extension check, because the
    display name does not have to carry one."""
    name = rag_doc_safe_name(name)
    if not name:
        return {"ok": False, "code": "empty_name", "message": "Leerer Dokument-Name."}
    rag_db_init()
    conn = rag_db_conn()
    try:
        if not conn.execute("SELECT id FROM documents WHERE id=?", (int(doc_id),)).fetchone():
            return {"ok": False, "code": "not_found", "message": "Dokument nicht gefunden."}
        conn.execute("UPDATE documents SET name=? WHERE id=?", (name, int(doc_id)))
        conn.commit()
        return {"ok": True, "name": name}
    finally:
        conn.close()


def rag_index_enqueue(doc_id: int) -> None:
    """Queue a document for indexing. Starts the daemon worker on first use (plan T4):
    one job = one document; the worker calls rag_index_run, which owns all error
    handling. Tests monkeypatch rag_helper_run and/or call rag_index_run directly."""
    global _RAG_QUEUE, _RAG_WORKER
    with _RAG_WORKER_LOCK:
        if _RAG_QUEUE is None or _RAG_WORKER is None or not _RAG_WORKER.is_alive():
            _RAG_QUEUE = queue.Queue()
            _RAG_WORKER = threading.Thread(target=_rag_worker_loop, args=(_RAG_QUEUE,),
                                           name="rag-index", daemon=True)
            _RAG_WORKER.start()
        _RAG_QUEUE.put(int(doc_id))


# --- RAG index pipeline (plan slice T4, 16.12.): extract -> chunk -> embed -> store ------------
RAG_CHUNK_SIZE = 1200       # max chars per chunk (e5-base: 512 tokens; German ~4 chars/token)
RAG_CHUNK_OVERLAP = 150     # chars carried into the next chunk of the same page
_RAG_CUT_WINDOW = 200       # how far back a chunk boundary may move to find a clean cut
_RAG_QUEUE: "queue.Queue | None" = None
_RAG_WORKER_LOCK = threading.Lock()
_RAG_WORKER: threading.Thread | None = None


class RagHelperError(RuntimeError):
    """The helper script failed or is not ready. .code is one of: missing | timeout |
    bad_ext | too_large | unreadable | no_text | failed | bad_output | bad_url."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


def rag_helper_ready() -> bool:
    """venv python + helper script present (config: chat.rag.python_exe)."""
    return bool(str(RAG_PY)) and RAG_PY.is_file() and RAG_SCRIPT.is_file()


def rag_helper_run(args: list) -> dict:
    """Run the helper script (templates/rag/rag.py) with the configured venv python and
    return its single JSON line from stdout. The seam tests monkeypatch (fixed vectors)."""
    if not RAG_SCRIPT.is_file():
        raise RagHelperError("missing", f"Hilfescript fehlt: {RAG_SCRIPT}")
    if not str(RAG_PY) or not RAG_PY.is_file():
        raise RagHelperError("missing", f"venv-python fehlt: {RAG_PY}")
    cmd = [str(RAG_PY), str(RAG_SCRIPT)] + [str(a) for a in args]
    try:
        # NO_WINDOW: locAIdash laeuft kopflos (pythonw); ohne das Flag blendet jeder
        # Aufruf ein Konsolenfenster auf (17.12.: 39 Dokumente = 78 Fenster).
        p = subprocess.run(cmd, capture_output=True, timeout=RAG_TIMEOUT, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise RagHelperError("timeout", f"Hilfescript lief laenger als {RAG_TIMEOUT}s")
    except OSError as e:
        raise RagHelperError("failed", f"Hilfescript nicht startbar: {e}")
    line = ""
    for ln in reversed((p.stdout or b"").decode("utf-8", "replace").splitlines()):
        if ln.strip().startswith("{"):
            line = ln
            break
    if not line:
        raise RagHelperError("bad_output", f"Keine JSON-Antwort (Exit {p.returncode})")
    try:
        res = json.loads(line)
    except ValueError:
        raise RagHelperError("bad_output", "Antwort war kein JSON")
    if not isinstance(res, dict):
        raise RagHelperError("bad_output", "Antwort war kein Objekt")
    return res


def rag_read_vecs(path) -> tuple[int, list[bytes]]:
    """Read the helper's float32-LE binary (header struct '<ii' = count, dim) into one
    bytes object per vector — the exact bytes that go into chunks.vec."""
    raw = Path(path).read_bytes()
    if len(raw) < 8:
        raise RagHelperError("bad_output", "Vektor-Datei zu kurz")
    count, dim = struct.unpack("<ii", raw[:8])
    if count < 0 or dim <= 0 or len(raw) < 8 + count * dim * 4:
        raise RagHelperError("bad_output", "Vektor-Datei unvollstaendig")
    return dim, [raw[8 + i * dim * 4: 8 + (i + 1) * dim * 4] for i in range(count)]


def _rag_cut(text: str, end: int) -> int:
    """Best chunk boundary at or before `end` (within _RAG_CUT_WINDOW chars back):
    paragraph break > sentence end > whitespace; otherwise a hard cut at `end`."""
    lo = max(0, end - _RAG_CUT_WINDOW)
    seg = text[lo:end]
    for sep in ("\n\n", ". ", "! ", "? ", "; ", "\n", " "):
        i = seg.rfind(sep)
        if i >= 0:
            return lo + i + len(sep)
    return end


def rag_chunk(pages, size: int = RAG_CHUNK_SIZE, overlap: int = RAG_CHUNK_OVERLAP) -> list[dict]:
    """Pure function: extracted pages -> chunks for embedding.
    Input: [{"page": int|None, "text": str}, ...] (the helper script's extract format).
    Output: [{"text": str, "page": int|None}, ...] in document order. Chunks are at most
    `size` chars; boundaries prefer paragraph/sentence ends; `overlap` chars carry into
    the next chunk of the same page. page=None (txt/md/docx) stays None: the search
    (T5) then cites without a page number."""
    size = max(64, int(size))
    overlap = max(0, min(int(overlap), size - 1))
    out: list[dict] = []
    for p in pages or []:
        if not isinstance(p, dict):
            continue
        text = str(p.get("text") or "").strip()
        page = p.get("page")
        try:
            page = int(page) if page is not None else None
        except (TypeError, ValueError):
            page = None
        n = len(text)
        start = 0
        while start < n:
            end = min(start + size, n)
            cut = _rag_cut(text, end) if end < n else end
            if cut <= start:
                cut = end                     # never make no progress
            piece = text[start:cut].strip()
            if piece:
                out.append({"text": piece, "page": page})
            if cut >= n:
                break
            start = max(cut - overlap, start + 1)
    return out


_RAG_ERROR_TEXTS = {
    "missing": "RAG-Hilfescript ist nicht bereit. Bitte templates/rag/README.md folgen "
               "(Python-venv einrichten und den Pfad in config.json pruefen).",
    "no_text": "Das Dokument enthaelt keinen Text (z. B. ein Scan ohne Textlayer). "
               "Ohne OCR kann locAIdash das nicht lesen.",
    "unreadable": "Die Datei konnte nicht gelesen werden.",
    "too_large": "Die Datei ist grosser als das Limit.",
    "bad_ext": "Der Datei-Typ wird nicht unterstuetzt.",
    "failed": "Indexierung fehlgeschlagen.",
    "bad_output": "Unerwartete Antwort vom Hilfescript.",
}


def _rag_error_text(e: RagHelperError) -> str:
    if e.code == "timeout":
        return f"Die Indexierung hat laenger als {RAG_TIMEOUT} Sekunden gedauert und wurde abgebrochen."
    base = _RAG_ERROR_TEXTS.get(e.code, "Indexierung fehlgeschlagen.")
    detail = (e.detail or "").strip()
    if detail and e.code in ("unreadable", "failed", "bad_output"):
        return f"{base} ({detail[:200]})"
    return base


def _rag_set_status(doc_id: int, status: str, error: str = "") -> None:
    rag_db_init()
    conn = rag_db_conn()
    try:
        conn.execute("UPDATE documents SET status=?, error=? WHERE id=?",
                     (status, error, int(doc_id)))
        conn.commit()
    finally:
        conn.close()


# --- Stufe 2 (18.12.): Vision-Ersatz fuer Bilder ohne Text ------------------------------------
# OCR (Stufe 1) liest den "Text" eines Bildes. Manche Fotos/Abbildungen haben keinen
# Text (oder OCR ist nicht eingerichtet). Dann schreibt - als letzte Zuflucht - das
# gerade geladene Vision-Modell eine kurze Beschreibung, damit das Bild durchsuchbar
# bleibt. Streng gated: nur Basalt meldet Vision im /health ("images": true); andere
# Engines bleiben sauber "aus". Nie Cloud, nie dauerhaft im Speicher, wirft nie.

_VISION_DESC_SYSTEM = (
    "Du schreibst kurze, sachliche Bildbeschreibungen fuer einen lokalen Suchindex. "
    "Beschreibe in ein bis zwei Saetzen, was zu sehen ist: Hauptmotiv, Umgebung, "
    "Gegenstaende und eventuell lesbaren Text. Sei konkret und neutral, ohne "
    "Kommentar und ohne Einleitung. Antworte nur auf Deutsch.")
_VISION_DESC_MAX_TOKENS = 500
_VISION_DESC_TIMEOUT = 60
_VISION_DESC_MAX_BYTES = 10_000_000     # base64-Sicherheitsgrenze pro Vision-Aufruf
_VISION_MIME_BY_EXT = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                       ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp"}


def _rag_vision_pick() -> tuple | None:
    """(base, model, headers) nur wenn das gerade geladene Basalt-Modell Bilder lesen
    kann, sonst None. Basalt ist die einzige Engine, die Vision im /health meldet;
    ohne Signal bleibt Stufe 2 aus (conservative, kein ueberraschender Aufruf)."""
    try:
        code, body = http_get(f"http://127.0.0.1:{PORTS['basalt']}/health", timeout=3)
        b = json.loads(body) if code == 200 else {}
    except Exception:
        return None
    if not (b.get("loaded") and b.get("model") and b.get("images")):
        return None
    headers = {}
    if BASALT_KEY.exists():
        headers["Authorization"] = "Bearer " + BASALT_KEY.read_text(encoding="utf-8-sig").strip()
    return f"http://127.0.0.1:{PORTS['basalt']}", str(b["model"]), headers


def _rag_vision_describe(src: Path) -> str:
    """Letzte Zuflucht fuer ein Bild, das OCR nicht lesen konnte (Stufe 2): das
    geladene Vision-Modell fragt eine kurze, sachliche Beschreibung ab, damit auch
    ein Bild ohne Text durchsuchbar bleibt. '' wenn kein Vision-Modell geladen ist,
    die Datei unlesbar/zu gross ist oder der Aufruf fehlschlaegt - der Aufrufer
    behaelt dann die bekannte no_text-Meldung. Seam-Tests monkeypatchen das hier."""
    pick = _rag_vision_pick()
    if not pick:
        return ""
    base, model, headers = pick
    mime = _VISION_MIME_BY_EXT.get(src.suffix.lower())
    if not mime:
        return ""
    try:
        raw = src.read_bytes()
    except OSError:
        return ""
    if not raw or len(raw) > _VISION_DESC_MAX_BYTES:
        return ""
    url = "data:%s;base64,%s" % (mime, base64.b64encode(raw).decode("ascii"))
    messages = [
        {"role": "system", "content": _VISION_DESC_SYSTEM},
        {"role": "user", "content": [
            {"type": "text", "text": "Beschreibe dieses Bild fuer die Suche."},
            {"type": "image_url", "image_url": {"url": url}},
        ]},
    ]
    try:
        out = _chat_model_call(base, model, headers, messages,
                               max_tokens=_VISION_DESC_MAX_TOKENS,
                               timeout=_VISION_DESC_TIMEOUT)
    except Exception:
        return ""
    return (out or "").strip()


def _rag_image_pages(src: Path) -> list:
    """Durchsuchbarer Seiten-Text fuer EIN Foto (Stufe 1 + Stufe 2). OCR zuerst
    (guenstig, schnell, wörtlich). Erst wenn OCR nicht bereit ist oder keinen Text
    findet, schreibt das geladene Vision-Modell als letzte Zuflucht eine
    Beschreibung - so bleibt auch ein Bild ohne Text durchsuchbar. Wirft
    OcrHelperError, wenn beides keinen Text liefert ('missing' wenn OCR nicht
    eingerichtet ist, sonst 'no_text')."""
    ocr_ok = ocr_ready()
    pages: list = []
    if ocr_ok:
        try:
            pages = ocr_pages_of(src)
        except OcrHelperError as e:
            if e.code != "no_text":
                raise                      # harter Fehler (unreadable/failed/...): nicht verdecken
            pages = []                     # kein Text -> Vision koennte helfen
    if rag_chunk(pages):
        return pages
    desc = _rag_vision_describe(src)       # letzte Zuflucht, nur wenn noetig
    if desc:
        log_action(f"rag_index: {src.name} ohne Text - Vision-Beschreibung genutzt")
        return [{"page": None, "text": desc}]
    if not ocr_ok:
        raise OcrHelperError("missing")
    raise OcrHelperError("no_text")


def rag_index_run(doc_id: int) -> dict:
    """Index ONE document: extract -> chunk -> embed -> store (plan T4). Runs in the
    daemon worker, but is a plain function so tests can call it synchronously with a
    monkeypatched rag_helper_run. Owns the status lifecycle: indexing -> ready | error.
    Re-indexing replaces the old chunks (DELETE first)."""
    doc = rag_doc_status(doc_id)
    if doc is None:
        return {"ok": False, "code": "not_found", "message": "Dokument nicht gefunden."}
    rag_db_init()
    tmp = RAG_DIR / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    src = Path(str(doc["path"]))
    pages_json = tmp / f"doc-{doc_id}-pages.json"
    chunks_json = tmp / f"doc-{doc_id}-chunks.json"
    vec_bin = tmp / f"doc-{doc_id}-vec.bin"
    _rag_set_status(doc_id, "indexing")
    try:
        if not src.is_file():
            raise RagHelperError("unreadable", "Die Datei fehlt im RAG-Ordner.")
        # 1) extract (helper script; RAG_TIMEOUT applies per call). Photos (jpg/png/...) have
        # no text layer at all - there the OCR helper is the extractor (18.12.). Scanned
        # PDFs (empty text layer) fall back to OCR as well, when it is configured.
        src_ext = src.suffix.lower()
        if src_ext in OCR_IMG_EXTS:
            pages = _rag_image_pages(src)     # OCR zuerst, Vision als letzte Zuflucht (Stufe 2)
        else:
            res = rag_helper_run(["extract", "--in", str(src), "--out", str(pages_json),
                                  "--max-bytes", RAG_MAX_UPLOAD_MB * 1024 * 1024])
            if not res.get("ok"):
                code = str(res.get("error") or "failed")
                if code == "no_text" and ocr_ready():
                    pages = ocr_pages_of(src)     # Scan: OCR rendert und liest die Seiten
                else:
                    raise RagHelperError(code, str(res.get("detail") or ""))
            else:
                pages = json.loads(pages_json.read_text(encoding="utf-8")).get("pages") or []
        # 2) chunk (pure function)
        chunks = rag_chunk(pages)
        if not chunks:
            if src_ext in OCR_IMG_EXTS:
                raise OcrHelperError("no_text")
            raise RagHelperError("no_text", "Im Dokument war nach dem Chunken kein Text mehr.")
        # 3) embed (helper script; model dir optional -> helper uses its default cache)
        chunks_json.write_text(json.dumps({"chunks": [{"text": c["text"]} for c in chunks]},
                                          ensure_ascii=False), encoding="utf-8")
        embed_args = ["embed", "--in", str(chunks_json), "--out", str(vec_bin)]
        if str(RAG_MODELS):
            embed_args += ["--model-dir", str(RAG_MODELS)]
        res = rag_helper_run(embed_args)
        if not res.get("ok"):
            raise RagHelperError(str(res.get("error") or "failed"), str(res.get("detail") or ""))
        dim, vecs = rag_read_vecs(vec_bin)
        if len(vecs) != len(chunks):
            raise RagHelperError("bad_output",
                                 f"Vektor-Anzahl {len(vecs)} passt nicht zu {len(chunks)} Chunks.")
        # 4) store: replace old chunks (re-index), mark the row ready
        conn = rag_db_conn()
        try:
            conn.execute("DELETE FROM chunks WHERE doc_id=?", (doc_id,))
            for i, (c, v) in enumerate(zip(chunks, vecs)):
                conn.execute("INSERT INTO chunks (doc_id, page, ordinal, text, vec)"
                             " VALUES (?,?,?,?,?)", (doc_id, c["page"], i, c["text"], v))
            conn.execute("UPDATE documents SET status='ready', error='', indexed=? WHERE id=?",
                         (now_str(), doc_id))
            conn.commit()
        finally:
            conn.close()
        log_action(f"rag_index: {doc['name']} bereit ({len(chunks)} Chunks, {dim} Dim)")
        return {"ok": True, "chunks": len(chunks), "dim": dim}
    except OcrHelperError as e:
        msg = _ocr_error_text(e)
        _rag_set_status(doc_id, "error", msg)
        log_action(f"rag_index: {doc['name']} OCR-Fehler ({e.code})")
        return {"ok": False, "code": e.code, "message": msg}
    except RagHelperError as e:
        msg = _rag_error_text(e)
        _rag_set_status(doc_id, "error", msg)
        log_action(f"rag_index: {doc['name']} Fehler ({e.code})")
        return {"ok": False, "code": e.code, "message": msg}
    except Exception as e:
        msg = "Unerwarteter Fehler bei der Indexierung."
        _rag_set_status(doc_id, "error", msg)
        log_action(f"rag_index: {doc['name']} unerwarteter Fehler: {e}")
        return {"ok": False, "code": "failed", "message": msg}
    finally:
        for f in (pages_json, chunks_json, vec_bin):
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass


def _rag_worker_loop(q: "queue.Queue") -> None:
    while True:
        doc_id = q.get()
        try:
            rag_index_run(doc_id)
        except Exception as e:
            # Safety net only: rag_index_run owns its errors. This catches failures before
            # or outside that handling (e.g. a broken database), so a document never stays
            # "queued"/"indexing" forever. The worker itself must stay alive.
            try:
                d = rag_doc_status(doc_id)
                if d is not None and d.get("status") in ("queued", "indexing"):
                    _rag_set_status(doc_id, "error", "Unerwarteter Fehler bei der Indexierung.")
                log_action(f"rag_index: unerwarteter Fehler (doc {doc_id}): {e}")
            except Exception:
                pass
        finally:
            q.task_done()


# --- RAG search (plan slice T5, 16.12.): question -> vector -> cosine -> top-k --------------
RAG_TOP_K = 6            # hits that go into the "Wissens-Treffer" context block
# Baseline (measured 16.12. with e5-small, live probe): unrelated short German texts
# already score ~0.7, relevant ones ~0.86-0.95. A high absolute floor would silently
# drop real paraphrases, so the floor only filters junk; ranking + top-k do the rest,
# and the context block's honest source lines let the model weigh the hits.
# 17.12.: the helper switched to multilingual-e5-base (768 dim); the floor stays.
RAG_MIN_SCORE = 0.35
RAG_BLOCK_MAX = 6000     # hard cap (chars) for the whole context block
# Stichwortsuche (Idee 25, 18.12.): exact-word safety net next to the cosine search.
# A token is a word of at least RAG_KW_TOKEN_MIN characters (casefolded); German and
# English filler words (_RAG_KW_STOP) never count. A chunk scores the sum of
# 1/(chunks containing the token) over its matched tokens, so rare terms ("Antastzyklus",
# error codes) dominate and ubiquitous words rank low on their own.
RAG_KW_TOKEN_MIN = 3     # shortest token that counts as a keyword
RAG_KW_MAX = 4           # keyword-only hits added after the vector hits
_RAG_KW_STOP = frozenset("""
aber alle allem allen aller alles als also am an auch auf aus bei bin bist da damit
dann das dem den der des denn deren dessen die dies diese doch du durch ein eine
einem einen einer eines er es euch euer eure für gab gibt hab habe haben hat hatte
hier hin ich ihr ihre ihrem ihren ihrer ihres im in immer ist ja jede jedem jeden
jeder jedes jener jenes jetzt kann kein keine keinem keinen keiner man mehr mein
meine meinem meinen meiner meines mich mir dich dir muss musste nach noch nur ob
oder sein sind seine seinem seinen seiner seines selbst schon so seid sonsten um
und uns unser unsere unserem unseren unserer unseres unter vom von vor war waren
warst wann was wen wer welche welchen welcher welches werde werden wie will wir
wird wo woher wohin warum wozu zu zum zur zwar über
about above after again against all almost also although always among another any
anybody anyone anything are around away back became because been before being below
between both call came can cannot come could did does doing down due during each
either else enough even ever every everything find first for found further get give
go going gone got had has have her here hers herself him himself his how however if
into its itself just keep kept know known last later least let like long look made
make might more most much must my myself need never new nor nothing now off often
only or other out over own part per perhaps put quite rather really right said say
second see seem seen she should since some something still such sure take tell than
their them themselves there therefore these they thing think those through thus
together too toward turn under upon use used using very want was were what whatever
when whenever where whether which while who whom whose why will with within without
would yes yet your yours yourself
""".split())


def rag_scope_docs(role: str) -> list[dict]:
    """Candidate documents for one search (Weg B, 18.12.): EINE gemeinsame Bibliothek
    fuer alle Chats - jede Suche deckt die ganze Bibliothek ab, es gibt keinen
    Chat-Scope mehr.
    - admin: jedes fertige Dokument (die Bibliothek gehoert dem Admin).
    - familie: nur Dokumente, die fuer alle freigegeben sind (shared=1)."""
    rag_db_init()
    conn = rag_db_conn()
    try:
        if role == "admin":
            rows = conn.execute(
                "SELECT id, name, kind, folder, shared FROM documents"
                " WHERE status='ready' ORDER BY id").fetchall()
        else:
            rows = conn.execute(
                "SELECT id, name, kind, folder, shared FROM documents"
                " WHERE status='ready' AND shared=1 ORDER BY id").fetchall()
    finally:
        conn.close()
    return [{"id": r["id"], "name": r["name"], "kind": r["kind"],
             "folder": str(r["folder"] or ""), "shared": bool(r["shared"])}
            for r in rows]


def _rag_kw_hits(question: str, rows) -> list[dict]:
    """Keyword safety net (Idee 25, 18.12.): exact-word match over the SAME chunk rows
    the vector search already loaded - no second database pass, no new dependency.
    Tokens: casefolded words of at least RAG_KW_TOKEN_MIN characters; German and
    English filler words (_RAG_KW_STOP) never count. A chunk scores the sum of 1/(chunks containing
    the token) over its matched tokens, so rare terms ("Antastzyklus", error codes)
    dominate and ubiquitous words rank low on their own. Returns up to RAG_KW_MAX
    (score, row) pairs, rarest match first, deterministic tie-break."""
    toks = sorted(set(re.findall(r"\w{%d,}" % RAG_KW_TOKEN_MIN, str(question or "").casefold())))
    toks = [t for t in toks if t not in _RAG_KW_STOP]
    if not toks or not rows:
        return []
    low = [str(r["text"]).casefold() for r in rows]
    docfreq = {t: 0 for t in toks}
    for tx in low:
        for t in toks:
            if t in tx:
                docfreq[t] += 1
    out = []
    for r, tx in zip(rows, low):
        score = 0.0
        for t in toks:
            if t in tx:
                score += 1.0 / docfreq[t]
        if score > 0:
            out.append((score, r))
    out.sort(key=lambda p: (-p[0], p[1]["doc_id"], p[1]["ordinal"]))
    return out[:RAG_KW_MAX]


def rag_search(question: str, docs: list[dict], stop_check=None) -> list[dict]:
    """One search (plan T5): the question goes through the helper script's `query`
    (prefix "query: ", same float32 binary as embed, count=1). Cosine against every
    chunk of the candidate documents - the vectors are normalized, so the cosine is
    the plain dot product over float32-LE bytes (array module). Hits below
    RAG_MIN_SCORE drop out, the best RAG_TOP_K remain. Stichwortsuche (Idee 25,
    18.12.): on the same rows, an exact-word match (_rag_kw_hits) follows as a safety
    net for technical terms and error codes - its hits that the cosine search missed
    are appended (up to RAG_KW_MAX). Every hit carries its source
    (Thema-Ordner, Dokument, Seite) for the context block. Raises
    RagHelperError when the helper is not ready or fails; the caller decides what a
    search failure means (chat_send stays silent, the index worker reports).
    An optional stop_check prevents further search steps after a chat stop."""
    def stopped():
        return bool(stop_check and stop_check())

    q = str(question or "").strip()
    if not q or not docs or stopped():
        return []
    if not rag_helper_ready():
        raise RagHelperError("missing", "venv-python oder Hilfescript fehlt")
    if stopped():
        return []
    tmp = RAG_DIR / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    qbin = tmp / ("qvec-" + secrets.token_hex(8) + ".bin")
    try:
        args = ["query", "--question", q[:2000], "--out", str(qbin)]
        if str(RAG_MODELS):
            args += ["--model-dir", str(RAG_MODELS)]
        if stopped():
            return []
        res = rag_helper_run(args)
        if stopped():
            return []
        if not res.get("ok"):
            raise RagHelperError(str(res.get("error") or "failed"),
                                 str(res.get("detail") or ""))
        _dim, vecs = rag_read_vecs(qbin)
        if stopped():
            return []
        if len(vecs) != 1:
            raise RagHelperError("bad_output", "Query-Vektor fehlt")
        qv = array.array("f")
        qv.frombytes(vecs[0])
        ids = [int(d["id"]) for d in docs]
        src = {int(d["id"]): d for d in docs}
        rag_db_init()
        if stopped():
            return []
        conn = rag_db_conn()
        try:
            if stopped():
                return []
            rows = conn.execute(
                "SELECT doc_id, page, ordinal, text, vec FROM chunks"
                " WHERE doc_id IN (%s)" % ",".join("?" * len(ids)), ids).fetchall()
        finally:
            conn.close()
        if stopped():
            return []
        scored = []
        for r in rows:
            if stopped():
                return []
            cv = array.array("f")
            cv.frombytes(bytes(r["vec"]))
            if len(cv) != len(qv):
                continue                            # defensive: dimension mismatch
            score = sum(x * y for x, y in zip(qv, cv))
            if score >= RAG_MIN_SCORE:
                scored.append((score, r["doc_id"], r["ordinal"], r))
        if stopped():
            return []
        scored.sort(key=lambda t: (-t[0], t[1], t[2]))   # deterministic tie-break
        top = scored[:RAG_TOP_K]
        out = [{"text": r["text"], "page": r["page"], "score": round(score, 4),
                "doc_id": doc_id, "doc_name": src[doc_id]["name"],
                "folder": src[doc_id].get("folder") or ""}
               for score, doc_id, _ord, r in top]
        # Stichwortsuche (Idee 25, 18.12.): exact-word hits the cosine search missed
        # follow the vector hits - the safety net for Fachbegriffe and error codes.
        if stopped():
            return []
        kw_hits = _rag_kw_hits(q, rows)
        if stopped():
            return []
        seen = {(doc_id, _ord) for _s, doc_id, _ord, _r in top}
        for score, r in kw_hits:
            if (r["doc_id"], r["ordinal"]) in seen:
                continue
            seen.add((r["doc_id"], r["ordinal"]))
            d = src[r["doc_id"]]
            out.append({"text": r["text"], "page": r["page"], "score": round(score, 4),
                        "doc_id": r["doc_id"], "doc_name": d["name"],
                        "folder": d.get("folder") or ""})
        return [] if stopped() else out
    finally:
        try:
            qbin.unlink(missing_ok=True)
        except OSError:
            pass


def _rag_source_label(d: dict) -> str:
    """Honest source line for a hit (Weg B): the theme subfolder it came from, or the
    library itself when the document sits in the root."""
    if d.get("folder"):
        return "Thema: " + str(d["folder"])
    return "Bibliothek"


def _rag_context_block(question: str, hits: list[dict]) -> str:
    """The "Wissens-Treffer" context block (plan T5): numbered hits, each with a source
    line (Thema-Ordner, Dokument, Seite) and the chunk text, plus an honest
    marker that only these excerpts are in the context. Capped at RAG_BLOCK_MAX."""
    lines = ["Wissens-Treffer aus der lokalen Bibliothek zur Frage: "
             + str(question or "")[:200]]
    for i, h in enumerate(hits, 1):
        loc = str(h.get("doc_name") or "")
        if h.get("page"):
            loc += ", Seite %d" % int(h["page"])
        lines.append("%d. [%s] %s:" % (i, _rag_source_label(h), loc))
        lines.append(str(h.get("text") or ""))
    lines.append("[Nur diese Auszuege stehen im Kontext; der Rest der Dokumente liegt nicht vor.]")
    return "\n".join(lines)[:RAG_BLOCK_MAX]


# history graphs: nvidia-smi + RAM sampled into a ring buffer (persisted in data/)
HIST_CFG = CFG.get("history") or {}
HIST_INTERVAL = max(10, int(HIST_CFG.get("interval_s", 30)))
HIST_HOURS = max(1, min(48, int(HIST_CFG.get("hours", 6))))


def _cfg_num(cfg: dict, key: str, default: float) -> float:
    """A number >= 0 from the config; anything else falls back to the default."""
    v = cfg.get(key, default)
    ok = isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e6
    return float(v) if ok else float(default)


# electricity price in ct per kWh; 0 = show kWh only
POWER_PRICE_CT = _cfg_num(HIST_CFG, "price_ct_kwh", 0)
# fixed allowance in watts for everything that is not measured (board, RAM, drives, fans, power supply)
POWER_BASE_W = min(1000.0, _cfg_num(HIST_CFG, "base_w", 0))
# limit warnings on the dashboard; a limit of 0 switches that warning off
ALERT_CFG = CFG.get("alerts") if isinstance(CFG.get("alerts"), dict) else {}
ALERT_LIMITS = {"ram": _cfg_num(ALERT_CFG, "ram_pct", 92), "vram": _cfg_num(ALERT_CFG, "vram_pct", 97),
                "temp": _cfg_num(ALERT_CFG, "gpu_temp_c", 85)}
ALERT_HOLD_S = _cfg_num(ALERT_CFG, "hold_s", 60)
# model picker: VRAM estimate = model file size + overhead (KV cache, CUDA context), overridable per model
VRAM_OVERHEAD_MIB = int(CFG.get("vram_overhead_mib", 1500))
# Only one engine holds a model at a time (default). Admins can switch it off on the home screen
# or the Sources page (any device, including a phone); then nothing is stopped/unloaded before a load,
# the VRAM check only warns.
ENGINE_EXCLUSIVE = CFG.get("engine_exclusive", True) is not False
VRAM_ESTIMATES = {str(k): int(v) for k, v in (CFG.get("vram_estimates_mib") or {}).items()}
# backup: runs ONE predefined script with predefined arguments from the config (nothing from the request)
BACKUP_CFG = CFG.get("backup") or {}
BACKUP_SCRIPT = _x(BACKUP_CFG["script"]) if BACKUP_CFG.get("script") else None
BACKUP_ARGS = [str(a) for a in (BACKUP_CFG.get("args") or [])]
# Optional restore (backup.restore_script, 28.12.): the user's own interactive restore script.
# locAIdash never restores by itself - it only opens the script in a new visible console window
# (act_backup_restore). Admin role AND the PC itself only; the check lives in /api/action.
# Empty/unset = the restore entry stays invisible in the UI.
RESTORE_SCRIPT = _x(BACKUP_CFG["restore_script"]) if BACKUP_CFG.get("restore_script") else None
BACKUP_DIR = _x(BACKUP_CFG["target_dir"]) if BACKUP_CFG.get("target_dir") else None
# Optional: map the backup dialog's three checkboxes onto the backup script's own switches.
# Keys: "basalt_all" (checked = all Basalt models), "qwen_skip" (unchecked = skip the Qwen
# models), "wsl" (checked = include WSL). Only switches listed here are ever passed to the
# script. Without this block the button just runs the script with the fixed args as before.
_opts = BACKUP_CFG.get("options")
BACKUP_OPTIONS = {str(k): str(v) for k, v in _opts.items()} if isinstance(_opts, dict) else {}
# Optional selectable backup (backup.selectable, default false): the script answers "-Liste" with
# one JSON line of backup parts and backs up only the chosen parts via "-Auswahl id1,id2". With
# the setting off the button behaves exactly as before and a "backup_items" body is ignored.
BACKUP_SELECTABLE = BACKUP_CFG.get("selectable") is True
# QR pairing: host name the phone uses to reach this PC (default: first non-local allowed host)
PAIR_HOST = str(CFG.get("pair_host") or "").strip().lower()

SESSION_TTL = int(CFG.get("session_hours", 12)) * 3600
DEVICE_TTL = 365 * 86400
SESSIONS: dict[str, dict] = {}
FAILS: dict[str, list[float]] = {}
GLOBAL_FAILS: list[float] = []
LOCK = threading.Lock()
ACTION_LOCK = threading.Lock()
LAST_ACTION: dict = {"text": "", "at": ""}

NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW
DETACHED = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
NEW_CONSOLE = 0x00000010  # CREATE_NEW_CONSOLE: the child gets its own visible window


DASH_START_EPOCH = time.time()  # process start (not Windows boot uptime)


def now_str() -> str:
    return datetime.now().strftime("%d.%m.%Y %H:%M:%S")


def log_action(msg: str) -> None:
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with ACTION_LOG.open("a", encoding="utf-8") as f:
            f.write(f"{now_str()}  {msg}\n")
    except Exception:
        pass


def open_bind_warning() -> str | None:
    """Warning text when the Host-header check is off: allowed_hosts empty while
    binding beyond loopback. Returns None when there is nothing to warn about."""
    if ALLOWED_HOSTS:
        return None
    try:
        if ipaddress.ip_address(BIND).is_loopback:
            return None
    except ValueError:
        pass  # hostname or unusual value: treat as non-loopback and warn
    return ("WARN: allowed_hosts is empty and the server binds to '" + BIND +
            "' - the Host-header check (DNS-rebinding protection) is disabled. "
            "Set allowed_hosts in config.json to the addresses/names you use.")


def read_password() -> str:
    return PW_FILE.read_text(encoding="utf-8-sig").strip()


def norm_ip(addr: str):
    ip = ipaddress.ip_address(addr)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip


def ip_allowed(addr: str) -> bool:
    try:
        ip = norm_ip(addr)
    except ValueError:
        return False
    return any(ip in net for net in ALLOWED_NETS)


def ip_is_local(addr: str) -> bool:
    try:
        return norm_ip(addr).is_loopback
    except ValueError:
        return False


def own_ips() -> set[str]:
    """Non-loopback addresses of this PC (interface names + numeric allowed_hosts). No outbound connections."""
    found: set[str] = set()
    names = []
    try:
        names.append(socket.gethostname())
    except Exception:
        pass
    for name in names:
        try:
            for res in socket.getaddrinfo(name, None):
                try:
                    ip = norm_ip(res[4][0])
                except Exception:
                    continue
                if not (ip.is_loopback or ip.is_unspecified or ip.is_multicast):
                    found.add(str(ip))
        except Exception:
            pass
    for h in ALLOWED_HOSTS:
        try:
            ip = norm_ip(h)
        except ValueError:
            continue
        if not ip.is_loopback:
            found.add(str(ip))
    return found


def ip_is_own(addr: str) -> bool:
    """True if addr is this PC (loopback or one of its own LAN/VPN addresses)."""
    try:
        ip = str(norm_ip(addr))
    except ValueError:
        return False
    if ip_is_local(addr):
        return True
    return ip in own_ips()


# ================================================================ reused from the original dashboard
# ---------------------------------------------------------------- helpers
def run(cmd: list[str], timeout: int = 120, env: dict | None = None, cwd: str | None = None) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, env=env, cwd=cwd,
                           creationflags=NO_WINDOW)
        out = (p.stdout or b"").decode("utf-8", "replace") + (p.stderr or b"").decode("utf-8", "replace")
        return p.returncode, out
    except subprocess.TimeoutExpired:
        return -1, "Zeitueberschreitung"
    except Exception as e:
        return -2, str(e)


def spawn_hidden(cmd: list[str], cwd: str, log_path: Path, env: dict | None = None) -> int:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    f = open(log_path, "ab")
    try:
        p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                             creationflags=NO_WINDOW | DETACHED, close_fds=True)
        return p.pid
    finally:
        f.close()


# Python-specific variables of the dashboard itself must not leak into child programs (venv confusion).
PY_ENV_STRIP = ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "PYTHONSTARTUP")


def clean_py_env(env: dict | None = None) -> dict:
    """Copy of the environment (default: ours) without the dashboard's own Python variables."""
    e = dict(os.environ if env is None else env)
    for k in list(e):
        if k.upper() in PY_ENV_STRIP:
            del e[k]
    return e


def spawn_watched(cmd: list[str], cwd: str, log_path: Path, env: dict | None = None) -> subprocess.Popen:
    """Like spawn_hidden, but returns the Popen so the caller can see whether the child dies early.
    The child gets a HIDDEN console (CREATE_NO_WINDOW), not DETACHED_PROCESS: PowerShell scripts that
    write to the host would fail without any console. stdout/stderr go to log_path (a header line is
    written first, so the file is never empty). The child is not killed when we return."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    f = open(log_path, "ab")
    try:
        f.write(f"[{datetime.now().strftime('%H:%M:%S')}] start: {' '.join(cmd)}\n".encode("utf-8", "replace"))
        f.flush()
        flags = (NO_WINDOW | 0x00000200) if os.name == "nt" else 0   # + CREATE_NEW_PROCESS_GROUP
        return subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                creationflags=flags, close_fds=True)
    finally:
        f.close()


def ps_file(path: Path, *args: str, timeout: int = 180) -> tuple[int, str]:
    return run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path), *args], timeout=timeout)


def _pc_spawn(script: Path, *args: str) -> subprocess.Popen:
    """Fire-and-forget for interactive scripts (e.g. OpenCode on the PC): the child gets its own
    visible console window (CREATE_NEW_CONSOLE) and blocks until the user closes it. No waiting,
    no log redirection - the window itself is the interface. The Popen is returned so the caller
    can track the window (the Stoppen button closes only windows this dashboard started)."""
    return subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *args],
                            cwd=str(script.parent), creationflags=NEW_CONSOLE)


def listeners() -> dict[int, list[tuple[str, int]]]:
    # Status-Wort ist sprachabhaengig/OEM-kodiert ("ABHOEREN"); lauschende Sockets erkennt man an Remote 0.0.0.0:0 / [::]:0
    code, out = run(["netstat", "-ano", "-p", "tcp"], timeout=15)
    res: dict[int, list[tuple[str, int]]] = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0].upper() == "TCP" and parts[2] in ("0.0.0.0:0", "[::]:0"):
            local = parts[1]
            try:
                addr, port = local.rsplit(":", 1)
                pid = int(parts[4])
            except ValueError:
                continue
            res.setdefault(int(port), []).append((addr.strip("[]"), pid))
    return res


def probe_host(port: int, lis: dict[int, list[tuple[str, int]]]) -> str:
    """Address to health-probe a service on: loopback when the port listens on loopback or on all
    interfaces, otherwise the first real listen address. Some services (OpenCode Phone) only bind
    the LAN IP - probing 127.0.0.1 there would be a false 'not answering'."""
    addrs = [a for a, _ in lis.get(port, []) if a not in ("0.0.0.0", "::")]
    if any(a in ("127.0.0.1", "::1") for a in addrs):
        return "127.0.0.1"
    return addrs[0] if addrs else "127.0.0.1"


def processes() -> list[dict]:
    code, out = run(["powershell.exe", "-NoProfile", "-Command",
                     "Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name,ExecutablePath,CommandLine | ConvertTo-Json -Compress"],
                    timeout=30)
    try:
        data = json.loads(out)
    except Exception:
        return []
    if isinstance(data, dict):
        data = [data]
    return data or []


def http_get(url: str, timeout: float = 4, headers: dict | None = None) -> tuple[int, str]:
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception:
        return 0, ""


def basalt_helper(*args: str, timeout: int = 240) -> tuple[int, dict, str]:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["LOCAIDASH_BASALT_PORT"] = str(PORTS["basalt"])
    code, out = run([str(PY), str(BASALT_HELPER), *args], timeout=timeout, env=env, cwd=str(BASALT_ROOT))
    obj = {}
    for line in out.splitlines():
        t = line.strip()
        if t.startswith("{"):
            try:
                obj = json.loads(t)
            except Exception:
                pass
    return code, obj, out


# ---------------------------------------------------------------- GPU lock
def gpu_holders() -> dict:
    procs = processes()
    strata = sorted({p.get("Name") for p in procs if str(p.get("Name", "")).lower().startswith("strata")})
    lis = listeners()
    strata_serving = PORTS["strata"] in lis
    basalt = any(str(p.get("Name", "")).lower() == "basalt.exe" for p in procs) or PORTS["basalt"] in lis
    return {"strata_procs": strata, "strata_serving": strata_serving,
            "strata_holds": bool(strata) or strata_serving, "basalt_holds": basalt}



def ram_status() -> dict:
    import ctypes

    class MS(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    m = MS()
    m.dwLength = ctypes.sizeof(MS)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return {"total_gib": round(m.ullTotalPhys / 2**30, 1),
            "used_gib": round((m.ullTotalPhys - m.ullAvailPhys) / 2**30, 1),
            "pct": int(m.dwMemoryLoad)}


def _fixed_drive_roots() -> list[str]:
    """Fixed drive roots present on this PC (C:, D:, F:, ...), via Win32 GetLogicalDrives."""
    try:
        import ctypes
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        roots = []
        for i in range(26):
            if mask & (1 << i):
                root = chr(ord("A") + i) + ":\\"
                # DRIVE_FIXED = 3: skip removable, network and CD/DVD drives
                if ctypes.windll.kernel32.GetDriveTypeW(root, 0) == 3:
                    roots.append(root)
        return roots
    except Exception:
        return ["C:\\", "D:\\"]


def disk_status() -> list[dict]:
    out = []
    for d in _fixed_drive_roots():
        try:
            u = shutil.disk_usage(d)
            if u.total > 0:
                out.append({"drive": d[0], "free_gib": round(u.free / 2**30, 1), "total_gib": round(u.total / 2**30, 1)})
        except Exception:
            pass
    return out


# 31.12. (3d): Zustand der physischen Festplatten via Get-PhysicalDisk (ohne Administratorrechte).
# Die Abfrage dauert Sekunden und laeuft deshalb NUR in einem eigenen Daemon-Thread (hist_loop
# startet sie beim Start und alle 6 Stunden); status_payload liest nur das gecachte Ergebnis.
# Unbekannt ist ein eigener Zustand: ein nicht erkannter Wert, eine fehlgeschlagene Abfrage und
# der Zustand vor dem ersten Ergebnis werden nie als "in Ordnung" gezeigt. Seriennummern werden nicht
# gewaehlt und nie gespeichert. Verschleiß/Temperatur/Fehler (Get-StorageReliabilityCounter)
# brauchen Administratorrechte und werden bewusst nicht abgefragt.
DISK_HEALTH_INTERVAL_S = 6 * 3600
DISK_HEALTH_RETRY_S = 15 * 60          # after a failed query, so "unknown" does not stay for six hours
DISK_HEALTH_TIMEOUT_S = 30
# Enum-Felder als Text casten ("$($_.Feld)"), OperationalStatus kann eine Liste sein (Join mit ",").
DISK_HEALTH_CMD = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                   "Get-PhysicalDisk | ForEach-Object { [pscustomobject]@{ DeviceId = $_.DeviceId; "
                   "MediaType = \"$($_.MediaType)\"; HealthStatus = \"$($_.HealthStatus)\"; "
                   "OperationalStatus = \"$($_.OperationalStatus -join ',')\"; "
                   "SizeGB = [math]::Round($_.Size / 1GB) } } | ConvertTo-Json -Compress"]
_DISK_HEALTH_LOCK = threading.Lock()   # laeuft waehrend der ganzen Abfrage: nur eine gleichzeitig
_DISK_HEALTH_DLOCK = threading.Lock()  # kurz fuer Datenzugriffe
_DISK_HEALTH: dict = {"ok": False, "disks": [], "t": None, "last_try": 0.0}
_DISK_PREV: dict = {}                  # Schluessel -> letzter gemeldeter Zustand (nur fuer das Protokoll)

_DISK_OP_WARN = {"warning", "stressed", "degraded"}
_DISK_OP_FAIL = {"failed", "lost communication"}
_DISK_STATE_WORD = {"warn": "Warnung", "fail": "Fehler", "unknown": "unbekannt"}


def _disk_state(health: str, op: str) -> str:
    """Nur erkannte Werte bekommen einen Zustand; alles andere ist unbekannt (nie ok)."""
    parts = [p.strip() for p in str(op or "").split(",") if p.strip()]
    if health == "healthy" and parts == ["ok"]:
        return "ok"
    if health == "unhealthy" or any(p in _DISK_OP_FAIL for p in parts):
        return "fail"
    if health == "warning" or any(p in _DISK_OP_WARN for p in parts):
        return "warn"
    return "unknown"


def disk_health_parse(text: str) -> list[dict] | None:
    """ConvertTo-Json-Ausgabe in eine Liste pro Festplatte; None wenn unbrauchbar.
    Ein einzelnes Festplatten-Objekt kommt als JSON-Objekt (nicht als Liste) an."""
    try:
        j = json.loads(text)
    except Exception:
        return None
    rows = j if isinstance(j, list) else [j]
    out = []
    for r in rows:
        if not isinstance(r, dict):
            return None
        try:
            num = int(r.get("DeviceId"))
        except (TypeError, ValueError):
            num = None
        try:
            size = int(r.get("SizeGB"))
            if size < 0:
                size = None
        except (TypeError, ValueError):
            size = None
        media = str(r.get("MediaType") or "").strip().lower()
        health = str(r.get("HealthStatus") or "").strip().lower()
        op = str(r.get("OperationalStatus") or "").strip().lower()
        out.append({"number": num, "media": media, "health": health, "op": op,
                    "size_gb": size, "state": _disk_state(health, op)})
    return out


def _disk_health_log(disks: list[dict]) -> None:
    """Ein Protokolleintrag je Festplatte und Änderung, nicht je Abfrage: nur wenn der Zustand
    wechselt und nicht ok ist. Das erste Ergebnis ist bei einer gesunden Festplatte nie
    protokolliert; eine gesunde Rückkehr ebenfalls nicht."""
    msgs, keep = [], {}
    with _DISK_HEALTH_DLOCK:
        for i, d in enumerate(disks):
            key = d["number"] if d["number"] is not None else i
            keep[key] = True
            prev = _DISK_PREV.get(key)
            _DISK_PREV[key] = d["state"]
            if d["state"] != "ok" and d["state"] != prev:
                msgs.append(f"Festplatte {key} ({d['media'].upper() or 'unbekannt'}): "
                            f"Zustand {_DISK_STATE_WORD[d['state']]}.")
        for k in [k for k in _DISK_PREV if k not in keep]:
            del _DISK_PREV[k]
    for m in msgs:
        log_action(m)


def disk_health_refresh() -> None:
    """Eine Abfrage im aufrufenden Thread (Hintergrund). Nur eine gleichzeitig (Sperr-Versuch).
    Bei Fehlschlag gilt die letzte Festplatten-Liste als unbekannt, nie als alter Zustand aktuell."""
    if not _DISK_HEALTH_LOCK.acquire(blocking=False):
        return
    try:
        code, out = run(DISK_HEALTH_CMD, timeout=DISK_HEALTH_TIMEOUT_S)
        disks = disk_health_parse(out) if code == 0 else None
        with _DISK_HEALTH_DLOCK:
            if disks is not None:
                _DISK_HEALTH.update(ok=True, disks=disks, t=time.time())
            else:
                _DISK_HEALTH["ok"] = False
                _DISK_HEALTH["disks"] = [{**d, "state": "unknown"} for d in _DISK_HEALTH["disks"]]
                _DISK_HEALTH["last_try"] = time.time() - DISK_HEALTH_INTERVAL_S + DISK_HEALTH_RETRY_S
        if disks is not None:      # a failed query says nothing about the disks: no log entry
            _disk_health_log(disks)
        status_invalidate()
    except Exception:
        pass
    finally:
        _DISK_HEALTH_LOCK.release()


def disk_health_spawn() -> None:
    """Beim Start und alle 6 Stunden; nicht öfter und niemals zwei Abfragen gleichzeitig."""
    with _DISK_HEALTH_DLOCK:
        if time.time() - _DISK_HEALTH["last_try"] < DISK_HEALTH_INTERVAL_S:
            return
        _DISK_HEALTH["last_try"] = time.time()
    threading.Thread(target=disk_health_refresh, name="disk-health", daemon=True).start()


def phys_disks_payload() -> dict:
    """Das gecachte Hintergrund-Ergebnis für /api/status; startet niemals selbst eine Abfrage."""
    with _DISK_HEALTH_DLOCK:
        return {"ok": bool(_DISK_HEALTH["ok"]), "t": _DISK_HEALTH["t"],
                "disks": [dict(d) for d in _DISK_HEALTH["disks"]]}


def uptime_str() -> str:
    import ctypes
    ms = ctypes.windll.kernel32.GetTickCount64()
    s = int(ms // 1000)
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m = s // 60
    return f"{d} Tage {h} Std {m} Min" if d else f"{h} Std {m} Min"


STRATA_RUNTIME = _x(_P.get("strata_runtime", r"%LOCALAPPDATA%\Strata\runtime"))
STRATA_PROFILES = _x(_P.get("strata_profiles", r"%APPDATA%\Strata\profiles"))
STRATA_LAUNCH = _x(_P.get("strata_launch", r"%LOCALAPPDATA%\Strata\launch"))


def _strata_key(value) -> str | None:
    """Return the first key Strata accepts. It stays internal and is never logged."""
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        values = value
    elif isinstance(value, str):
        values = value.split(",")
    else:
        return None
    for item in values:
        key = str(item).strip()
        if key and key.lower() != "none":
            return key
    return None


def _strata_ready_key(path: Path, ready: dict) -> str | None:
    """A ready file has no key: use the launch environment or its private run config."""
    env_key = os.environ.get("STRATA_API_KEY")
    if env_key:
        return _strata_key(env_key)
    profile = ready.get("profile")
    if not isinstance(profile, str) or not profile:
        match = re.match(r"^(.*)-[0-9a-f]{32}\.ready\.json$", path.name)
        profile = match.group(1) if match else ""
    if not profile:
        return None
    try:
        profile_json = json.loads((STRATA_PROFILES / f"{profile}.json").read_text(encoding="utf-8-sig"))
        source = profile_json.get("source_config")
        if not isinstance(source, str) or not source.strip():
            return None
        source_path = Path(os.path.expanduser(os.path.expandvars(source)))
        run_config = json.loads(source_path.read_text(encoding="utf-8-sig"))
        return _strata_key(run_config.get("api_key")) if isinstance(run_config, dict) else None
    except Exception:
        return None


def _strata_records() -> list[dict]:
    """Runtime records first, then native instances; keys stay internal and are never returned."""
    records = []
    for directory, pattern, is_ready in (
            (STRATA_RUNTIME, "*.ready.json", True),
            (STRATA_INSTANCES, "*.json", False)):
        try:
            files = sorted(directory.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
        except Exception:
            continue
        for path in files:
            try:
                j = json.loads(path.read_text(encoding="utf-8-sig"))
                if not isinstance(j, dict):
                    continue
                if is_ready:
                    if j.get("schema_version") != 1 or not j.get("instance_id"):
                        continue
                    port = j.get("bound_port")
                    key = _strata_ready_key(path, j)
                else:
                    port = j.get("port")
                    key = _strata_key(j.get("api_key"))
                if type(port) is not int or not 1 <= port <= 65535:
                    continue
                records.append({"port": port, "key": key, "ready": is_ready})
            except Exception:
                continue
    return records


def _strata_current_record(lis=None) -> dict:
    """Choose the live endpoint, preferring the configured port and runtime records.
    A ready file is only a hint; strata_model still verifies the endpoint over HTTP.
    """
    records = _strata_records()
    lis = listeners() if lis is None else lis
    if PORTS["strata"] in lis:
        for record in records:
            if record["port"] == PORTS["strata"]:
                return record
        return {"port": PORTS["strata"], "key": _strata_key(os.environ.get("STRATA_API_KEY"))}
    for record in records:
        if record["port"] in lis:
            return record
    if records:
        return records[0]
    return {"port": PORTS["strata"], "key": _strata_key(os.environ.get("STRATA_API_KEY"))}


def strata_model() -> dict:
    lis = listeners()
    record = _strata_current_record(lis)
    port = record.get("port") or PORTS["strata"]
    if port not in lis:
        procs = processes()
        app = any(str(p.get("Name", "")).lower().startswith("strata") for p in procs)
        return {"serving": False, "app_running": app, "model": None}
    # Port + key are only used internally, never returned to clients.
    key = record.get("key")
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    code, body = http_get(f"http://127.0.0.1:{port}/v1/models", headers=headers)
    model = None
    if code == 200:
        try:
            data = json.loads(body).get("data") or []
            if data:
                model = data[0].get("id")
        except Exception:
            pass
    return {"serving": True, "app_running": True, "model": model, "http": code}


# Last successfully read Basalt model list: a helper timeout/crash must not silently turn
# into "no models" (picker and Basalt dropdown would empty until the page is reloaded).
_BM_LAST_OK: dict = {"list": []}


def basalt_models_list() -> list[dict]:
    code, st, _ = basalt_helper("status", timeout=30)
    if not st:  # helper delivered no parseable JSON (timeout/crash): keep the last known list
        return _BM_LAST_OK["list"]
    files = st.get("files") or []
    aliases = {}
    try:
        for cfg_file in basalt_config_files():
            cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
            for e in cfg.get("models") or []:
                rel = str(e.get("model", "")).replace("\\", "/")
                aliases[rel.split("/")[-1]] = e.get("alias")
    except Exception:
        pass
    _BM_LAST_OK["list"] = [{"file": f, "alias": aliases.get(f) or f} for f in files]
    return _BM_LAST_OK["list"]



# ---------------------------------------------------------------- WSL / Odysseus / Ollama (read-only status)
# wsl --list startet keine Distro. docker/ollama in WSL nur abfragen, wenn bereits Running.
_WSL_LOCK = threading.Lock()
_WSL_CACHE: dict = {"t": 0.0, "list": None, "docker": None}
WSL_CACHE_TTL = 20
WSL_DISTRO_PREFERRED = CFG_WSL_DISTRO
ODYSSEUS_PROJECT = CFG_ODYSSEUS_PROJECT


def _decode_wsl(raw: bytes) -> str:
    if not raw:
        return ""
    if raw.startswith(b"\xff\xfe"):
        return raw.decode("utf-16-le", "replace")
    if raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16-be", "replace")
    if len(raw) >= 4 and raw[1] == 0 and raw[3] == 0:
        return raw.decode("utf-16-le", "replace")
    return raw.decode("utf-8", "replace")


def _wsl_run(args: list[str], timeout: int = 15) -> tuple[int, str]:
    if not WSL_ENABLED:
        return -2, ""
    try:
        p = subprocess.run(["wsl.exe", *args], capture_output=True, timeout=timeout,
                           creationflags=NO_WINDOW)
        return p.returncode, _decode_wsl((p.stdout or b"") + (p.stderr or b""))
    except FileNotFoundError:
        return -2, ""
    except subprocess.TimeoutExpired:
        return -1, "Zeitueberschreitung"
    except Exception as e:
        return -3, type(e).__name__


def _parse_wsl_list(text: str) -> list[dict]:
    rows = []
    known = ("running", "stopped", "starting", "converting", "busy", "paused")
    for line in text.replace("\x00", "").splitlines():
        s = line.strip()
        if not s:
            continue
        default = s.startswith("*")
        s = s.lstrip("*").strip()
        low = s.lower()
        if low.startswith("name") or "windows subsystem" in low or "verteilung" in low:
            continue
        parts = s.split()
        if len(parts) >= 3 and parts[-1].isdigit() and parts[-2].lower() in known:
            rows.append({"name": " ".join(parts[:-2]), "state": parts[-2], "default": default})
        elif len(parts) >= 2 and parts[-1].lower() in known:
            rows.append({"name": " ".join(parts[:-1]), "state": parts[-1], "default": default})
    return rows


def _wsl_list_fresh() -> dict:
    code, out = _wsl_run(["--list", "--verbose"], timeout=15)
    if code == -2:
        return {"ok": False, "missing": True, "distros": []}
    distros = _parse_wsl_list(out)
    return {"ok": code == 0, "missing": False, "distros": distros}


def wsl_cache_clear() -> None:
    with _WSL_LOCK:
        _WSL_CACHE["t"] = 0.0
        _WSL_CACHE["list"] = None
        _WSL_CACHE["docker"] = None


def wsl_running_distros() -> list[str]:
    info = _wsl_list_fresh()
    return [d["name"] for d in info["distros"] if str(d.get("state", "")).lower() == "running"]


def _cached_wsl_list() -> dict:
    now = time.time()
    with _WSL_LOCK:
        if _WSL_CACHE["list"] is not None and now - _WSL_CACHE["t"] < WSL_CACHE_TTL:
            return _WSL_CACHE["list"]
    info = _wsl_list_fresh()
    with _WSL_LOCK:
        _WSL_CACHE["t"] = now
        _WSL_CACHE["list"] = info
        if not any(str(d.get("state", "")).lower() == "running" for d in info["distros"]):
            _WSL_CACHE["docker"] = None
    return info


def _docker_ps_odysseus(distro: str) -> dict[str, str]:
    """service -> status, only when distro is already Running."""
    fmt = '{{.Names}}\t{{.Status}}\t{{.Label "com.docker.compose.service"}}'
    code, out = _wsl_run(
        ["-d", distro, "--", "docker", "ps",
         "--filter", f"label=com.docker.compose.project={ODYSSEUS_PROJECT}",
         "--format", fmt],
        timeout=8,
    )
    found: dict[str, str] = {}
    if code != 0:
        return found
    for line in out.replace("\x00", "").splitlines():
        parts = [p.strip() for p in line.split("\t")]
        if not parts or not parts[0] or parts[0].lower().startswith("error"):
            continue
        name = parts[0]
        status = parts[1] if len(parts) > 1 else ""
        svc = parts[2] if len(parts) > 2 else ""
        if not svc or svc.startswith("com.docker"):
            n = name
            if n.startswith(ODYSSEUS_PROJECT + "-"):
                n = n[len(ODYSSEUS_PROJECT) + 1:]
            bits = n.rsplit("-", 1)
            svc = bits[0] if len(bits) == 2 and bits[1].isdigit() else n
        found[svc.lower()] = status
    return found


def _cached_docker_ps(running: list[str]) -> dict[str, str]:
    now = time.time()
    with _WSL_LOCK:
        dck = _WSL_CACHE.get("docker")
        if dck is not None and now - dck.get("t", 0) < WSL_CACHE_TTL:
            return dck.get("services") or {}
    distro = WSL_DISTRO_PREFERRED if WSL_DISTRO_PREFERRED in running else running[0]
    services = _docker_ps_odysseus(distro)
    with _WSL_LOCK:
        _WSL_CACHE["docker"] = {"t": now, "services": services}
    return services


def _container_up(status: str) -> bool:
    s = (status or "").lower()
    if not s:
        return False
    if s.startswith("up") or "(running)" in s or s == "running":
        return True
    return False


def _ollama_status() -> dict:
    if 11434 not in listeners():
        return {"up": False, "detail": ""}
    code, body = http_get("http://127.0.0.1:11434/api/ps", timeout=2)
    if code != 200:
        return {"up": True, "detail": ""}
    try:
        data = json.loads(body)
    except Exception:
        return {"up": True, "detail": ""}
    names = []
    for m in data.get("models") or []:
        if not isinstance(m, dict):
            continue
        n = m.get("name") or m.get("model")
        if n:
            names.append(str(n))
    if names:
        detail = "geladen: " + ", ".join(names)
        if len(detail) > 180:
            detail = detail[:177] + "..."
        return {"up": True, "detail": detail}
    return {"up": True, "detail": "kein Modell geladen"}


def _svc_note(up: bool, label: str) -> str:
    return f"{label} an" if up else f"{label} aus"


def wsl_related_status() -> dict:
    if not WSL_ENABLED:
        return {}
    info = _cached_wsl_list()
    running = [d["name"] for d in info["distros"] if str(d.get("state", "")).lower() == "running"]
    if info.get("missing"):
        wsl_row = {"up": False, "detail": "wsl.exe nicht gefunden"}
    elif running:
        wsl_row = {"up": True, "detail": ", ".join(running)}
    else:
        wsl_row = {"up": False, "detail": ""}

    off = "aus (WSL gestoppt)"
    if not running:
        return {
            "wsl": wsl_row,
            "odysseus": {"up": False, "detail": off},
            "wsl_searxng": {"up": False, "detail": off},
            "wsl_ollama": {"up": False, "detail": off},
        }

    services = _cached_docker_ps(running)
    chroma_up = _container_up(services.get("chromadb", ""))
    ntfy_up = _container_up(services.get("ntfy", ""))
    searx_up = _container_up(services.get("searxng", ""))
    # Odysseus-App laeuft ausserhalb von Compose (uvicorn/tmux, Port 7000).
    app_up = 7000 in listeners()
    if not chroma_up and 8100 in listeners():
        chroma_up = True
    if not ntfy_up and 8091 in listeners():
        ntfy_up = True
    ody_up = app_up or chroma_up or ntfy_up
    ody_detail = ", ".join([
        _svc_note(app_up, "App"),
        _svc_note(chroma_up, "chromadb"),
        _svc_note(ntfy_up, "ntfy"),
    ])
    searx_detail = ""
    if not services and not (app_up or chroma_up or ntfy_up or searx_up):
        ody_detail = "Docker-Projekt nicht aktiv"
        searx_detail = ""
    return {
        "wsl": wsl_row,
        "odysseus": {"up": ody_up, "detail": ody_detail},
        "wsl_searxng": {"up": searx_up, "detail": searx_detail},
        "wsl_ollama": _ollama_status(),
    }


def traffic_light(port_up: bool, http_code: int, auth_ok: bool = False) -> str:
    """green = port listening and HTTP answers, amber = port listening but HTTP fails, off = not running.
    auth_ok: a 401/403 also counts as a healthy answer (service protected by its own password)."""
    if not port_up:
        return "off"
    if 200 <= http_code < 400 or (auth_ok and http_code in (401, 403)):
        return "green"
    return "amber"


def service_status() -> dict:
    lis = listeners()
    procs = processes()
    names = [str(p.get("Name", "")).lower() for p in procs]

    def up(port):
        return port in lis

    b_port = PORTS["basalt"]
    b_code, b_health = http_get(f"http://{probe_host(b_port, lis)}:{b_port}/health")
    b = {}
    try:
        b = json.loads(b_health) if b_code == 200 else {}
    except Exception:
        b = {}
    st = strata_model()
    ocd = oc_desktop_state(procs)
    owui_code, _ = http_get(f"http://{probe_host(3000, lis)}:3000/health", timeout=4) if up(3000) else (0, "")
    sx_code, _ = http_get(f"http://{probe_host(8888, lis)}:8888/", timeout=4) if up(8888) else (0, "")
    oc_code, _ = http_get(f"http://{probe_host(4096, lis)}:4096/", timeout=4) if up(4096) else (0, "")
    return {
        "basalt": {"up": up(b_port) or "basalt.exe" in names, "port": up(b_port), "external": basalt_external(procs),
                   "model": b.get("model") if b.get("loaded") else None,
                   "loaded": bool(b.get("loaded")), "config_model": b.get("model") or None,
                   "loading": bool(b.get("loading"))},
        "strata": {"up": st["serving"] or st["app_running"], "port": st["serving"], "model": st.get("model")},
        "owui": {"up": up(3000), "http": owui_code, "light": traffic_light(up(3000), owui_code)},
        "opencode": {"up": up(4096), "http": oc_code, "light": traffic_light(up(4096), oc_code, auth_ok=True)},
        "opencode_desktop": ocd,
        # terminal row LED: only the windows this dashboard started (in-memory, never foreign ones)
        "opencode_pc": {"up": any(_oc_pc_alive(p) for p in _OC_PC_PROCS)},
        "searxng": {"up": up(8888), "http": sx_code, "light": traffic_light(up(8888), sx_code)},
        **wsl_related_status(),
    }



# ---------------------------------------------------------------- log tails
SECRET_RE = re.compile(r"(?i)(bearer\s+|(?:api[_-]?key|password|passwort|secret|token)[\"'\s:=]+)([^\s\"',;]+)")


def tail_file(path: Path, n: int = 25) -> list[str]:
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 20000))
            data = f.read().decode("utf-8", "replace")
    except Exception as e:
        return [f"(nicht lesbar: {e})"]
    lines = data.splitlines()[-n:]
    return [SECRET_RE.sub(lambda m: m.group(1) + "***", ln)[:400] for ln in lines]


def newest(folder: Path, pattern: str) -> Path | None:
    try:
        files = sorted(folder.glob(pattern), key=lambda p: p.stat().st_mtime)
        return files[-1] if files else None
    except Exception:
        return None




def log_sources() -> list[tuple[str, Path | None]]:
    """Alle bekannten Protokolle als (Label, Pfad). Die WAHL geht im UI nur ueber das
    Label, nie ueber einen Pfad aus der Anfrage (31.12., 3b)."""
    engine = newest(Path(os.path.expandvars(r"%USERPROFILE%\.cache\basalt")), "*/engine.log")
    return [
        ("locAIdash", ACTION_LOG),
        ("Basalt (Server)", BASALT_ROOT / "basalt-server.log"),
        ("Basalt (Engine)", engine),
        ("Open WebUI", newest(OWUI_DIR / "logs", "*.log")),
        ("OpenCode Phone", TOOLS / "opencode-server.log"),
        ("SearXNG", newest(TOOLS / "searxng" / "logs", "searxng-*.err.log")),
        ("SearXNG nach Ruhemodus", TOOLS / "searxng" / "logs" / "resume-restart.log"),
        ("Strata", newest(STRATA_LOG_DIR, "*.log")),
    ]


def _log_item(label: str, p: Path | None) -> dict | None:
    try:
        if p and p.exists() and p.stat().st_size > 0:
            return {"label": label,
                    "mtime": datetime.fromtimestamp(p.stat().st_mtime).strftime("%d.%m.%Y %H:%M"),
                    "lines": tail_file(p, 30)}
    except Exception:
        pass
    return None


def logs_payload() -> dict:
    items = []
    for label, p in log_sources():
        it = _log_item(label, p)
        if it:
            items.append(it)
    return {"logs": items}


def log_single(label: str) -> dict | None:
    """31.12. (3b): nur das Protokoll mit einem bekannten Label; die anderen
    Dateien werden nicht gelesen. Unbekannte Labels: None."""
    for lab, p in log_sources():
        if lab == label:
            return _log_item(lab, p)
    return None


# ================================================================ locAIdash additions
# ---------------------------------------------------------------- live metrics (cheap, cached)
_MET_LOCK = threading.Lock()
_MET: dict = {"t": 0.0, "data": None}
_CPU_PREV: dict = {"idle": 0, "total": 0}
STATE: dict = {"stop_all_at": 0.0, "power": None, "speed": None}


class _FT(ctypes.Structure):
    _fields_ = [("lo", ctypes.c_ulong), ("hi", ctypes.c_ulong)]


def _ft(v: _FT) -> int:
    return (v.hi << 32) | v.lo


def cpu_pct() -> int | None:
    """CPU load since the previous call (GetSystemTimes). First call returns None."""
    try:
        idle, kern, user = _FT(), _FT(), _FT()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):
            return None
        i, total = _ft(idle), _ft(kern) + _ft(user)  # kernel time includes idle time
        prev_i, prev_t = _CPU_PREV["idle"], _CPU_PREV["total"]
        _CPU_PREV.update(idle=i, total=total)
        if prev_t == 0 or total - prev_t <= 0:
            return None
        return max(0, min(100, round(100 * (1 - (i - prev_i) / (total - prev_t)))))
    except Exception:
        return None


def gpu_metrics() -> dict:
    code, out = run(["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu,"
                     "power.draw,power.limit", "--format=csv,noheader,nounits"], timeout=10)
    if code != 0 or not out.strip():
        return {"ok": False}
    parts = [x.strip() for x in out.strip().splitlines()[0].split(",")]

    def num(s):
        try:
            return float(s)
        except Exception:
            return None
    try:
        return {"ok": True, "name": parts[0], "used_mib": int(num(parts[1])), "total_mib": int(num(parts[2])),
                "util_pct": int(num(parts[3]) or 0), "temp_c": int(num(parts[4]) or 0),
                "power_w": num(parts[5]), "power_limit_w": num(parts[6])}
    except Exception:
        return {"ok": False}


# ---------------------------------------------------------------- history ring buffer
HIST_FILE = DATA_DIR / "metrics-ring.json"
_HIST_LOCK = threading.Lock()
HIST: list[list] = []   # [epoch, temp_c, power_w, util_pct, vram_used_mib, ram_pct]
HIST_META = {"vram_total_mib": None, "ram_total_gib": None}


def hist_max() -> int:
    return HIST_HOURS * 3600 // HIST_INTERVAL


def hist_load() -> None:
    try:
        d = json.loads(HIST_FILE.read_text(encoding="utf-8"))
        cutoff = time.time() - HIST_HOURS * 3600
        rows = [r for r in d.get("samples", []) if isinstance(r, list) and len(r) == 6 and r[0] >= cutoff]
        with _HIST_LOCK:
            HIST[:] = rows[-hist_max():]
            HIST_META.update({k: d.get(k) for k in HIST_META})
    except Exception:
        pass
    long_load()
    outages_load()


# ---------------------------------------------------------------- long history + energy (31.12.)
# One row per 10 minutes for 31 days. The first six columns match HIST, so the same charts can
# draw both. Energy is the measured GPU power times the time between two samples; longer gaps
# (standby, locAIdash not running) are not counted.
LONG_FILE = DATA_DIR / "metrics-long.json"
LONG_STEP = 600
LONG_DAYS = 31
# [epoch, temp, power_w, util, vram_mib, ram_pct, temp_max, power_max, util_max, wh, samples, cpu_wh, base_wh]
LONG: list[list] = []
_LONG_PREV = {"t": 0.0}


def long_load() -> None:
    d = _data_dict(LONG_FILE)
    cutoff = time.time() - LONG_DAYS * 86400
    rows = d.get("rows") if isinstance(d.get("rows"), list) else []
    rows = [r + [0.0, 0.0] if isinstance(r, list) and len(r) == 11 else r for r in rows]   # before CPU + allowance
    rows = [r for r in rows if isinstance(r, list) and len(r) == 13
            and all(v is None or isinstance(v, (int, float)) for v in r)
            and r[0] is not None and r[0] >= cutoff and r[9] is not None and r[10]
            and r[11] is not None and r[12] is not None]
    with _HIST_LOCK:
        LONG[:] = rows


def _long_rows() -> list[list]:
    """Rounded copy; call with _HIST_LOCK held."""
    return [[round(v, 2) if isinstance(v, float) else v for v in r] for r in LONG]


def long_save() -> None:
    with _HIST_LOCK:
        d = {"step_s": LONG_STEP, "rows": _long_rows()}
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = LONG_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, LONG_FILE)
    except Exception:
        pass


class _PdhRaw(ctypes.Structure):
    _fields_ = [("status", ctypes.c_uint32), ("time", ctypes.c_uint32 * 2), ("first", ctypes.c_int64),
                ("second", ctypes.c_int64), ("multi", ctypes.c_uint32)]


_CPU_PDH: dict = {}


def cpu_energy_wh() -> float | None:
    """Running energy total of the CPU package in Wh, or None. Windows counter "Energy Meter"
    (picowatt hours), readable without administrator rights; not every PC has it."""
    try:
        if not _CPU_PDH:
            pdh, vp = ctypes.WinDLL("pdh"), ctypes.c_void_p
            pdh.PdhOpenQueryW.argtypes = [ctypes.c_wchar_p, ctypes.c_size_t, ctypes.POINTER(vp)]
            pdh.PdhAddEnglishCounterW.argtypes = [vp, ctypes.c_wchar_p, ctypes.c_size_t, ctypes.POINTER(vp)]
            pdh.PdhCollectQueryData.argtypes = pdh.PdhCloseQuery.argtypes = [vp]
            pdh.PdhGetRawCounterValue.argtypes = [vp, vp, ctypes.POINTER(_PdhRaw)]
            query, counter = vp(), vp()
            if pdh.PdhOpenQueryW(None, 0, ctypes.byref(query)):
                return None
            if pdh.PdhAddEnglishCounterW(query, r"\Energy Meter(RAPL_Package0_PKG)\Energy", 0, ctypes.byref(counter)):
                pdh.PdhCloseQuery(query)
                return None
            _CPU_PDH.update(pdh=pdh, query=query, counter=counter)
        raw, pdh = _PdhRaw(), _CPU_PDH["pdh"]
        if (pdh.PdhCollectQueryData(_CPU_PDH["query"])
                or pdh.PdhGetRawCounterValue(_CPU_PDH["counter"], None, ctypes.byref(raw)) or raw.status > 1):
            return None
        return raw.first / 1e12
    except Exception:
        return None


def long_add(row: list, cpu_total: float | None = None) -> None:
    """Merge one HIST row into its 10-minute row; call with _HIST_LOCK held.
    cpu_total = running CPU energy total in Wh (None = not available)."""
    now = row[0]
    dt = now - _LONG_PREV["t"]
    _LONG_PREV["t"] = now
    counted = 0 < dt <= HIST_INTERVAL * 3      # a longer gap is standby or a restart
    wh = row[2] * dt / 3600 if row[2] is not None and counted else 0.0
    base_wh = POWER_BASE_W * dt / 3600 if counted else 0.0
    cpu_prev, _LONG_PREV["cpu"] = _LONG_PREV.get("cpu"), cpu_total
    cpu_wh = 0.0
    if counted and cpu_total is not None and cpu_prev is not None:
        diff = cpu_total - cpu_prev
        cpu_wh = diff if 0 <= diff <= 1000 * dt / 3600 else 0.0      # counter reset or nonsense: skip
    start = now - now % LONG_STEP
    if not LONG or LONG[-1][0] != start:
        LONG.append([start, *row[1:6], row[1], row[2], row[3], wh, 1, cpu_wh, base_wh])
        cutoff = now - LONG_DAYS * 86400
        while LONG and LONG[0][0] < cutoff:
            del LONG[0]
        return
    cur = LONG[-1]
    n = cur[10] + 1
    for i in range(1, 6):
        if row[i] is not None:
            cur[i] = row[i] if cur[i] is None else cur[i] + (row[i] - cur[i]) / n
    for i in (1, 2, 3):
        if row[i] is not None:
            cur[i + 5] = row[i] if cur[i + 5] is None else max(cur[i + 5], row[i])
    cur[9] += wh
    cur[10] = n
    cur[11] += cpu_wh
    cur[12] += base_wh


def long_payload() -> dict:
    with _HIST_LOCK:
        return {"interval_s": LONG_STEP, "now": int(time.time()), "samples": _long_rows(), **HIST_META}


def energy_payload() -> dict:
    """kWh for today, 7 and 30 days: GPU and CPU measured, plus the fixed allowance.
    scope says what is included; full_since = when CPU or allowance joined the GPU values."""
    now = time.time()
    midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    with _HIST_LOCK:
        rows = [(r[0], r[9] + r[11] + r[12]) for r in LONG]
        cpu = any(r[11] for r in LONG)
        full = next((r[0] for r in LONG if r[11] or r[12]), None)

    def kwh(since: float) -> float:
        return round(sum(w for t, w in rows if t >= since) / 1000, 3)
    return {"today": kwh(midnight), "d7": kwh(now - 7 * 86400), "d30": kwh(now - 30 * 86400),
            "since": rows[0][0] if rows else None, "price_ct": POWER_PRICE_CT or None,
            "scope": "pc" if POWER_BASE_W else "cpu" if cpu else "gpu",
            "full_since": full if full and full != rows[0][0] else None}


# ---------------------------------------------------------------- limit warnings (31.12.)
# A warning appears once a value stayed at its limit for ALERT_HOLD_S and disappears when it
# falls 3 below the limit, so a value right at the limit does not flicker.
_ALERTS: dict[str, dict] = {}
_ALERT_LOG = {"ram": ("RAM", "%"), "vram": ("VRAM", "%"), "temp": ("GPU-Temperatur", "Grad C")}


def alerts_check(m: dict, now: float | None = None) -> None:
    now = time.time() if now is None else now
    g, r = m.get("gpu") or {}, m.get("ram") or {}
    ok = bool(g.get("ok"))
    vals = {"ram": r.get("pct"), "temp": g.get("temp_c") if ok else None,
            "vram": 100 * g["used_mib"] / g["total_mib"] if ok and g.get("total_mib") else None}
    for key, limit in ALERT_LIMITS.items():
        v, a = vals[key], _ALERTS.get(key)
        if not limit or v is None or v < limit - (3 if a and a["on"] else 0):
            _ALERTS.pop(key, None)
            continue
        if a is None:
            a = _ALERTS[key] = {"t": now, "on": False}
        a["value"] = round(v)
        if not a["on"] and now - a["t"] >= ALERT_HOLD_S:
            a["on"] = True
            name, unit = _ALERT_LOG[key]
            log_action(f"Warnung: {name} bei {a['value']} {unit} (Grenze {limit:g}).")


def alerts_payload() -> list[dict]:
    return [{"key": k, "value": a["value"], "limit": ALERT_LIMITS[k]} for k, a in list(_ALERTS.items()) if a["on"]]


# ---------------------------------------------------------------- service outages (31.12.)
# Once a minute the listening ports are compared with the previous check. Only a change from
# "on" to "off" is stored. "dash" = locAIdash itself acted on that service shortly before.
# Strata is not covered: its port is not fixed.
OUTAGE_FILE = DATA_DIR / "service-outages.json"
OUTAGE_KEEP = 200
OUTAGES: list[dict] = []          # {id, down, up (None = still off, -1 = end unknown), dash}
_OUTAGE_PREV: dict[str, bool] = {}
_SERVICE_ACT: dict[str, float] = {}

# 31.12. (2a, Modellvergleich): eine kleine Tabelle pro Modell fuer den Modellvergleich auf dem
# Verlauf-Tab. Gespeichert in data/model-compare.json: {"models": {"<engine>|<model>": {tok_s,
# ttft_ms, approx, at, load_s, note}}}. Nur lokale Werte, nichts verlaesst den PC.
MODEL_COMPARE_FILE = DATA_DIR / "model-compare.json"
COMPARE_KEEP = 100
_MODEL_COMPARE_LOCK = threading.Lock()


def outage_ports() -> dict[str, int]:
    return {"basalt": PORTS["basalt"], "owui": 3000, "searxng": 8888, "opencode": 4096}


def service_act_mark(action: str) -> None:
    """Remember that locAIdash is acting on a service, so its stop is not shown as an outage."""
    if action == "stop_all" or action.startswith("power_"):
        ids = list(outage_ports())
    elif action in ("model_start", "engine_load", "engine_unload"):
        ids = ["basalt"]
    else:
        ids = [i for i in outage_ports() if action in (f"{i}_start", f"{i}_stop", f"{i}_restart",
                                                       f"{i}_switch", f"{i}_reset", f"{i}_update")]
    for i in ids:
        _SERVICE_ACT[i] = time.time()


def outages_load() -> None:
    rows = _data_dict(OUTAGE_FILE).get("events")
    cutoff = time.time() - 30 * 86400
    good = [e for e in (rows if isinstance(rows, list) else [])
            if isinstance(e, dict) and e.get("id") in outage_ports()
            and isinstance(e.get("down"), (int, float)) and e["down"] >= cutoff
            and (e.get("up") is None or isinstance(e.get("up"), (int, float)))]
    with _HIST_LOCK:
        OUTAGES[:] = good[-OUTAGE_KEEP:]
        _OUTAGE_PREV.clear()


def outages_check(lis: dict, now: float | None = None) -> None:
    if not lis:
        return   # the port query failed; an empty list is never a real state
    now = time.time() if now is None else now
    changed = False
    with _HIST_LOCK:
        for sid, port in outage_ports().items():
            up, prev = port in lis, _OUTAGE_PREV.get(sid)
            _OUTAGE_PREV[sid] = up
            still_off = next((e for e in reversed(OUTAGES) if e["id"] == sid and e["up"] is None), None)
            if up and still_off:
                still_off["up"] = -1 if prev is None else int(now)
                changed = True
            elif prev and not up:
                OUTAGES.append({"id": sid, "down": int(now), "up": None,
                                "dash": now - _SERVICE_ACT.get(sid, 0) < 180})
                del OUTAGES[:-OUTAGE_KEEP]
                changed = True
        data = {"events": [dict(e) for e in OUTAGES]}
    if changed:
        _data_dict_write(OUTAGE_FILE, data)


def outages_payload() -> list[dict]:
    with _HIST_LOCK:
        return [dict(e) for e in reversed(OUTAGES[-20:])]


# ---------------------------------------------------------------- Modellvergleich (31.12., 2a)
def _compare_key(engine, model) -> str:
    """Der Schluessel einer Zeile: "<engine>|<model>", Engine klein geschrieben."""
    return f"{str(engine or '').lower()}|{str(model or '')}"


def compare_load() -> dict:
    """Die gespeicherte Tabelle (data/model-compare.json). Fehlt sie oder ist sie kaputt -> {}."""
    m = _data_dict(MODEL_COMPARE_FILE).get("models")
    return m if isinstance(m, dict) else {}


def compare_update(key: str, **fields) -> None:
    """Ein Eintrag anlegen oder erweitern; None-Werte lassen Vorhandenes stehen.
    Hoechstens COMPARE_KEEP Eintraege (Einfuege-Reihenfolge, atomic ueber _data_dict_write)."""
    with _MODEL_COMPARE_LOCK:
        models = compare_load()
        entry = models.get(key)
        entry = dict(entry) if isinstance(entry, dict) else {}
        for k, v in fields.items():
            if v is not None:
                entry[k] = v
        models[key] = entry
        if len(models) > COMPARE_KEEP:
            drop = set(list(models)[:len(models) - COMPARE_KEEP])
            models = {k: v for k, v in models.items() if k not in drop}
        _data_dict_write(MODEL_COMPARE_FILE, {"models": models})


def engine_load_record(engine: str, model: str) -> None:
    """31.12. (2a): Ladezeit eines Starts festhalten, der wirklich ein Modell geladen hat.
    Wird nur im Erfolgszweig der Start-Code aufgerufen (nie bei Ablehnung, Fehler oder
    Dry-Run); misst seit engine_starting() den Start begann."""
    with ENGINE_START_LOCK:
        eng, t = _ENGINE_START["engine"], _ENGINE_START["t"]
    if eng != engine or not t:
        return
    try:
        compare_update(_compare_key(engine, model), load_s=round(max(0.0, time.monotonic() - t), 1))
    except OSError as e:
        # the model is loaded; a failed write must not turn the start into an error
        log_action(f"Modellvergleich: Ladezeit nicht gespeichert ({e}).")


def _compare_vram_mib(engine: str, model: str) -> int | None:
    """Vorhandene VRAM-Schaetzung fuer ein bekanntes Modell (die UI kennzeichnet sie als
    Schaetzung); unbekannte Namen -> None, nie erfinden."""
    mdl = str(model or "").lower()
    if not mdl:
        return None
    if engine == "basalt":
        for m in basalt_models_cached():
            if mdl in (str(m.get("file", "")).lower(), str(m.get("alias", "")).lower()):
                try:
                    size = (BASALT_MODELS / m["file"]).stat().st_size
                except OSError:
                    size = 0
                est, _src = vram_estimate(m["file"], size)
                return est
    elif engine == "strata":
        for m in strata_models_all():
            if mdl in (str(m.get("id", "")).lower(), str(m.get("label", "")).lower()):
                est, _src = _strata_model_est(m)
                return est
    return None


def _compare_last_tests() -> dict[str, dict]:
    """Latest stored speed test per table key (tests from before the table existed count too)."""
    return {_compare_key(x.get("engine"), x.get("model")): x for x in speed_history()
            if isinstance(x, dict) and x.get("model")}


def model_compare_payload() -> list[dict]:
    """Die Tabelle fuer GET /api/modelcompare: gespeicherte Eintraege, Luecken aus der
    Speed-Historie gefuellt, VRAM-Schaetzung fuer bekannte Modelle. Fehlende Werte bleiben
    None (die UI zeigt dann einen Gedankenstrich)."""
    last = _compare_last_tests()
    stored = {k: e for k, e in compare_load().items() if isinstance(e, dict)}
    rows = []
    for key in list(stored) + [k for k in last if k not in stored]:
        e = stored.get(key, {})
        eng, _, mdl = str(key).partition("|")
        row = {"key": key, "engine": eng, "model": mdl, "tok_s": e.get("tok_s"),
               "ttft_ms": e.get("ttft_ms"), "approx": bool(e.get("approx")), "at": e.get("at") or "",
               "load_s": e.get("load_s"), "note": e.get("note") or ""}
        h = last.get(key)
        if row["tok_s"] is None and h:   # all values of one test belong together
            row.update(tok_s=h.get("tok_s"), ttft_ms=h.get("ttft_ms"), approx=bool(h.get("approx")),
                       at=str(h.get("at") or ""))
        row["est_mib"] = _compare_vram_mib(eng, mdl)
        rows.append(row)
    rows.sort(key=lambda r: (r["model"].lower(), r["engine"]))
    return rows


def model_note_set(body: dict) -> dict:
    """31.12. (2a): Notiz pro Modellzeile, nur fuer Admins (Rolle + CSRF prueft der Handler).
    Text: String, getrimmt, Zeilenumbrueche werden Leerzeichen, hoechstens 200 Zeichen;
    der Schluessel muss in der Tabelle existieren. Leere Notiz entfernt die vorhandene."""
    key, note = body.get("key"), body.get("note")
    if not isinstance(key, str) or not isinstance(note, str):
        return {"ok": False, "message": "Ungueltige Eingabe."}
    key, note = key.strip(), re.sub(r"\s+", " ", note).strip()
    if len(note) > 200:
        return {"ok": False, "message": "Notiz ist zu lang (max. 200 Zeichen)."}
    with _MODEL_COMPARE_LOCK:
        models = compare_load()
        entry = models.get(key)
        if not isinstance(entry, dict):
            if key not in _compare_last_tests():
                return {"ok": False, "message": "Unbekanntes Modell."}
            entry = {}
        entry = dict(entry)
        if note:
            entry["note"] = note
        else:
            entry.pop("note", None)
        models[key] = entry
        _data_dict_write(MODEL_COMPARE_FILE, {"models": models})
    return {"ok": True, "message": "Notiz gespeichert."}


# ---------------------------------------------------------------- Eigene Links (31.12., 3a)
# Lesezeichen des Nutzers, gespeichert in data/links.json: {"links": [{id, name, url, family}]}.
# Verwaltung nur durch Admins auf der Quellen-Seite; das Dashboard zeigt sie auf dem
# Steuerung-Tab. Geraete der Familie erhalten nur Eintraege mit family=true (Serverfilter).
# Die Adressen werden nie abgerufen - sie gehen nur an den Browser zurueck.
OWN_LINKS_FILE = DATA_DIR / "links.json"
OWN_LINKS_MAX = 20
_OWN_LINKS_LOCK = threading.Lock()


def own_links_load() -> list[dict]:
    """Die gespeicherten Links (data/links.json). Fehlt die Datei oder ist sie kaputt -> []."""
    rows = _data_dict(OWN_LINKS_FILE).get("links")
    out = []
    for e in rows if isinstance(rows, list) else []:
        if (isinstance(e, dict) and isinstance(e.get("id"), str) and e["id"]
                and isinstance(e.get("name"), str) and isinstance(e.get("url"), str)):
            out.append({"id": e["id"], "name": e["name"][:40], "url": e["url"],
                        "family": bool(e.get("family"))})
    return out


def own_links_file_ok() -> bool:
    """False if links.json exists but cannot be read as a link list: then nothing may overwrite it."""
    if not OWN_LINKS_FILE.exists():
        return True
    return isinstance(_data_dict(OWN_LINKS_FILE).get("links"), list)


def own_links_visible(role: str) -> list[dict]:
    """Was GET /api/links zurueckgibt: Admins alles, Familie nur family=true. Eine von Hand
    eingetragene ungueltige Adresse geht nie an den Browser."""
    rows = [r for r in own_links_load() if own_links_url_ok(r["url"])]
    return rows if role == "admin" else [r for r in rows if r["family"]]


def own_links_url_ok(u) -> bool:
    """http(s):// mit Host, max. 500 Zeichen, ohne Benutzerdaten, ohne Leerzeichen oder
    Steuerzeichen, ohne Backslashes. Alles andere wird abgelehnt."""
    if not isinstance(u, str) or not (8 <= len(u) <= 500):
        return False
    low = u.lower()
    if low.startswith("https://"):
        rest = u[8:]
    elif low.startswith("http://"):
        rest = u[7:]
    else:
        return False
    if "\\" in u or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in u):
        return False
    hostport = rest.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    if not hostport or "@" in hostport:
        return False
    if hostport.startswith("["):                       # IPv6 in eckigen Klammern
        end = hostport.find("]")
        if end < 0 or not re.fullmatch(r"[0-9A-Fa-f:.]+", hostport[1:end]):
            return False
        after = hostport[end + 1:]                     # optional :Port hinter der Klammer
        return (not after) or (after[0] == ":" and after[1:].isdigit())
    host = hostport.split(":", 1)[0]
    if ":" in hostport and not hostport[len(host) + 1:].isdigit():
        return False
    return bool(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.\-_]*[A-Za-z0-9])?", host))


def own_links_set(body: dict) -> dict:
    """31.12. (3a): Links anlegen, aendern, loeschen und sortieren; nur Admins schreiben
    (Rolle + CSRF prueft der Handler). Bei Erfolg wird atomar geschrieben, bei einem
    Fehler bleibt die Datei unveraendert. Eine echte Aenderung ist Pflicht: unveraenderte
    Bearbeitungen schreiben nichts."""
    op = body.get("op")
    with _OWN_LINKS_LOCK:
        if not own_links_file_ok():
            return {"ok": False, "message": "Die Link-Datei ist nicht lesbar. Es wurde nichts geaendert."}
        rows = own_links_load()
        if op == "add":
            name, url, family = body.get("name"), body.get("url"), body.get("family", False)
            if not isinstance(name, str) or not isinstance(url, str) or not isinstance(family, bool):
                return {"ok": False, "message": "Ungueltige Eingabe."}
            name, url = name.strip(), url.strip()
            if not (1 <= len(name) <= 40):
                return {"ok": False, "message": "Name muss 1 bis 40 Zeichen lang sein."}
            if not own_links_url_ok(url):
                return {"ok": False, "message": "Link braucht http:// oder https:// mit Host, max. 500 Zeichen, ohne Leerzeichen und ohne Benutzerdaten."}
            if len(rows) >= OWN_LINKS_MAX:
                return {"ok": False, "message": "Maximal 20 Links."}
            rows.append({"id": secrets.token_hex(6), "name": name, "url": url, "family": family})
        elif op in ("edit", "delete"):
            link = next((r for r in rows if r["id"] == body.get("id")), None)
            if link is None:
                return {"ok": False, "message": "Unbekannter Link."}
            if op == "delete":
                rows.remove(link)
            else:
                name, url, family = body.get("name"), body.get("url"), body.get("family")
                if not isinstance(name, str) or not isinstance(url, str) or not isinstance(family, bool):
                    return {"ok": False, "message": "Ungueltige Eingabe."}
                name, url = name.strip(), url.strip()
                if not (1 <= len(name) <= 40):
                    return {"ok": False, "message": "Name muss 1 bis 40 Zeichen lang sein."}
                if not own_links_url_ok(url):
                    return {"ok": False, "message": "Link braucht http:// oder https:// mit Host, max. 500 Zeichen, ohne Leerzeichen und ohne Benutzerdaten."}
                if (name, url, family) == (link["name"], link["url"], link["family"]):
                    return {"ok": True, "message": "Links gespeichert."}   # unveraendert -> nichts schreiben
                link.update(name=name, url=url, family=family)
        elif op == "order":
            order = body.get("order")
            if (not isinstance(order, list) or len(order) != len(rows)
                    or not all(isinstance(i, str) for i in order)
                    or sorted(order) != sorted(r["id"] for r in rows)):
                return {"ok": False, "message": "Ungueltige Eingabe."}
            pos = {i: k for k, i in enumerate(order)}
            rows.sort(key=lambda r: pos[r["id"]])
        else:
            return {"ok": False, "message": "Ungueltige Eingabe."}
        try:
            _data_dict_write(OWN_LINKS_FILE, {"links": rows})
        except OSError:
            return {"ok": False, "message": "Links konnten nicht gespeichert werden."}
    return {"ok": True, "message": "Links gespeichert."}


def hist_save() -> None:
    with _HIST_LOCK:
        d = {"interval_s": HIST_INTERVAL, "samples": list(HIST), **HIST_META}
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = HIST_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, HIST_FILE)
    except Exception:
        pass


def hist_sample(m: dict | None = None) -> list | None:
    """Add one sample from the metrics dict (read-only nvidia-smi / RAM query)."""
    m = m or metrics()
    g, r = m.get("gpu") or {}, m.get("ram") or {}
    if not g.get("ok") and not r:
        return None
    row = [int(time.time()),
           g.get("temp_c") if g.get("ok") else None,
           round(g["power_w"], 1) if g.get("ok") and g.get("power_w") is not None else None,
           g.get("util_pct") if g.get("ok") else None,
           g.get("used_mib") if g.get("ok") else None,
           r.get("pct")]
    cpu_total = cpu_energy_wh()
    with _HIST_LOCK:
        HIST.append(row)
        del HIST[:-hist_max()]
        long_add(row, cpu_total)
        if g.get("ok"):
            HIST_META["vram_total_mib"] = g.get("total_mib")
        if r.get("total_gib"):
            HIST_META["ram_total_gib"] = r.get("total_gib")
    return row


def _wake_gap_log(last: float, now: float) -> bool:
    """Statuswechsel ins Protokoll (Topse, 18.12.): eine lange Luecke zwischen zwei
    hist_loop-Laeufen heisst, der PC war im Standby (oder angehalten). Protokolliert
    wird nur die Statusaenderung - Aufwachzeit und Dauer im Standby. Kein Banner,
    kein Push: der PC kann im Standby nichts senden, das Phone liest die Logs nach."""
    gap = now - last
    if gap <= HIST_INTERVAL * 3:
        return False
    mins = int(gap // 60)
    upto = datetime.now().strftime("%H:%M:%S")
    if mins >= 1:
        log_action(f"PC hochgefahren: aufgewacht um {upto} ({mins} Min. im Standby).")
    else:
        log_action(f"PC hochgefahren: aufgewacht um {upto}.")
    return True


def hist_loop() -> None:
    n = 0
    last = time.time()
    while True:
        try:
            if _wake_gap_log(last, time.time()):
                _OUTAGE_PREV.clear()   # after standby: take a new first look, no outage
            m = metrics()
            hist_sample(m)
            alerts_check(m)
            n += 1
            if n % 2 == 0:
                outages_check(listeners())
            disk_health_spawn()   # 3d: eigene Daemon-Threads, nie in diesem Loop selbst (sekundenlang)
            if n % 10 == 0:
                hist_save()
                long_save()
        except Exception:
            pass
        last = time.time()
        time.sleep(HIST_INTERVAL)


def history_payload() -> dict:
    extra = {"energy": energy_payload(), "outages": outages_payload()}
    with _HIST_LOCK:
        return {"interval_s": HIST_INTERVAL, "hours": HIST_HOURS, "now": int(time.time()),
                "samples": list(HIST), **HIST_META, **extra}


def metrics(lang: str = "de") -> dict:
    now = time.time()
    with _MET_LOCK:
        # Cached values still get the live fields below, otherwise the banners would flicker
        # as soon as two devices ask within two seconds.
        data = _MET["data"]
        if data is None or now - _MET["t"] >= 2.0:
            data = {"time": now_str(), "gpu": gpu_metrics(), "ram": ram_status(), "cpu_pct": cpu_pct()}
            _MET.update(t=now, data=data)
        gpu = data["gpu"]
    out = dict(data)
    warn = False
    if STATE["stop_all_at"] and now - STATE["stop_all_at"] < 1800 and gpu.get("ok"):
        warn = gpu["used_mib"] > VRAM_WARN_MIB
    out["vram_warn"] = warn
    out["alerts"] = alerts_payload()
    p = STATE["power"]
    if p and p["until"] > now:
        out["power"] = {"kind": p["kind"], "left": int(p["until"] - now)}
    else:
        STATE["power"] = None
        out["power"] = None
    out["speed"] = STATE["speed"]
    out["busy"] = ACTION_LOCK.locked() or SPEED_LOCK.locked()
    out["last_action"] = {"text": tr(LAST_ACTION["text"], lang), "at": LAST_ACTION["at"]}
    return out


# ---------------------------------------------------------------- status (heavier, cached)
_ST_LOCK = threading.Lock()
_ST: dict = {"t": 0.0, "data": None}
_BM: dict = {"t": 0.0, "list": []}


def basalt_models_cached() -> list[dict]:
    if time.time() - _BM["t"] > 60 or not _BM["list"]:
        try:
            _BM["list"] = basalt_models_list()
        except Exception:
            _BM["list"] = []
        _BM["t"] = time.time()
    return _BM["list"]


# Basalt "ran before" (28.12.): Basalt can offload parts of a model to RAM, so a model that ran
# here before is real evidence it works, even when the VRAM estimate says "does not fit".
BASALT_RAN_FILE = DATA_DIR / "basalt-ran.json"
_BASALT_RAN_LOCK = threading.Lock()


def basalt_ran_models() -> list[str]:
    """Basalt model files seen loaded before (data/basalt-ran.json). Missing or broken -> []."""
    try:
        d = json.loads(BASALT_RAN_FILE.read_text(encoding="utf-8"))
        return [x for x in d if isinstance(x, str)] if isinstance(d, list) else []
    except Exception:
        return []


def basalt_ran_add(file: str) -> None:
    """Remember a Basalt model file seen loaded (nothing leaves the PC). Writes atomically via a
    temp file and only when the name is new."""
    if not file:
        return
    with _BASALT_RAN_LOCK:
        cur = basalt_ran_models()
        if file in cur:
            return
        cur.append(file)
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = BASALT_RAN_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(cur, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, BASALT_RAN_FILE)


BASALT_ORIG_FILE = DATA_DIR / "basalt-original.json"
BASALT_VRAM_FILE = DATA_DIR / "basalt-vram.json"
BASALT_LEVERS = ("vision", "max-context", "max-running", "reasoning-effort", "idle-unload")
# 29.12.: thinking level for requests that name none (Basalt 0.4.1+). A level sent by the client wins.
BASALT_EFFORTS = ("none", "low", "high", "max")
# 31.12.: seconds of inactivity after which Basalt unloads the model (Basalt 0.12.0
# "idle-unload"); a missing key means off. The server and its port stay up.
BASALT_IDLE_UNLOAD = (900, 1800, 3600, 7200)


def basalt_effort_options(model_file: str) -> tuple:
    """Levels offered for one model. Mistral 5 and Muse Glimmer always think: Basalt renders
    "none" as "low" there, so "none" is not offered instead of promising something wrong."""
    name = str(model_file or "").lower()
    return BASALT_EFFORTS[1:] if "mistral" in name or "glimmer" in name else BASALT_EFFORTS


def basalt_effort_default(model_file: str) -> str | None:
    """The level Basalt uses when none is set, as documented in docs/models/ of Basalt 0.12.0
    (Mistral 5 and Qwen4: high). None = not documented, then nothing is claimed."""
    name = str(model_file or "").lower()
    return "high" if "mistral-5" in name or "qwen4" in name else None


def _data_dict(path: Path) -> dict:
    """A small local JSON object from data/. Missing or broken -> {}."""
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _data_dict_write(path: Path, d: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def basalt_context(alias: str | None) -> int | None:
    files = basalt_config_files()
    hits = []                        # (cfg_file, entry) of every matching entry, in list order
    model_file = ""
    for cfg_file in files:
        try:
            cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
        except Exception:
            continue
        models = cfg.get("models") or []
        if isinstance(models, dict):
            models = [models]
        for e in models:
            if not alias or e.get("alias") == alias:
                hits.append((cfg_file, e))
                if not model_file:
                    model_file = str(e.get("model", "")).replace("\\", "/").split("/")[-1]
    if not hits:
        return None
    if alias:
        # Same order as basalt_config_entry: the config the start script reads for this model
        # file comes first, so a stale default entry cannot win the context size.
        order = _basalt_config_pref(model_file, files)
        hits.sort(key=lambda h: order.index(h[0]))
    for _cfg, e in hits:
        v = e.get("max-context") or e.get("max_context") or e.get("context")
        if v:
            return int(v)
    return None


def status_payload(max_age: float = 8.0) -> dict:
    with _ST_LOCK:
        if _ST["data"] is not None and time.time() - _ST["t"] < max_age:
            return _ST["data"]
        sv = service_status()
        holders = gpu_holders()
        model = None
        if sv["basalt"].get("model"):
            model = {"engine": "Basalt", "name": sv["basalt"]["model"], "ctx": basalt_context(sv["basalt"]["model"])}
        elif sv["strata"].get("model"):
            model = {"engine": "Strata", "name": sv["strata"]["model"], "ctx": None}
        elif sv["basalt"].get("loading"):
            model = {"engine": "Basalt", "name": None, "ctx": None, "loading": True}
        engines = engines_status()
        if model is None:
            held = next((x for x in engines if x["loaded"]), None)
            if held:
                model = {"engine": held["name"], "name": held["loaded"][0], "ctx": None}
        data = {"time": now_str(), "services": sv, "lock": holders, "exclusive": ENGINE_EXCLUSIVE, "model": model, "engines": engines,
                "tiles": tiles_status(),
                "basalt_models": basalt_models_cached(), "disks": disk_status(), "uptime": uptime_str(),
                "phys_disks": phys_disks_payload(),
                "started_at": int(DASH_START_EPOCH),
                "chat_access": chat_access_get(), "update_running": update_running()}
        _ST.update(t=time.time(), data=data)
        return data


def status_invalidate() -> None:
    with _ST_LOCK:
        _ST["t"] = 0.0


# ---------------------------------------------------------------- engine updates (27.12.)
# The locally installed Basalt/Strata version is read from the exe's Windows version info
# (ctypes, standard library only). A background thread at start compares it with the latest
# GitHub release (one HTTPS request per repo, ~5 s limit); on any error nothing is shown.
# Switchable on the settings page (updates.enabled in config.json, admin only).
UPDATES_REPOS = {"basalt": "jesdga95/basalt", "strata": "Niko1221/Strata"}
UPDATES_LOCK = threading.Lock()
_UPDATES: dict = {"checked_at": None, "engines": {}}   # engine id -> {local, latest, update, url}
# 30.12. (A14): UPDATES_CHECK_LOCK laeuft waehrend einer ganzen Pruefung (updates_check haelt
# bis zum Ende); updates_refresh_local nimmt sie nur versuchsweise und tut dann nichts, damit
# nichts mitten in eine Pruefung hinein schreibt. UPDATES_LOCK bleibt fuer kurze Datenzugriffe.
# _UPDATES_SIG merkt pro Engine (mtime_ns, size) der Programmdatei;
# _updates_last_request ist die Zeit (time.time()) des letzten wirklich gestellten Requests.
UPDATES_CHECK_LOCK = threading.Lock()
_UPDATES_SIG: dict = {"basalt": None, "strata": None}
_updates_last_request: float | None = None
UPDATES_INTERVAL_S = 24 * 3600   # taegliche GitHub-Anfrage; die Schleife wacht alle 600 s (updates_loop)

# 29.12. (Basalt-Update, Abschnitt 3): gemeinsamer Zustand "Update laeuft" fuer Basalt und
# Strata. Es laeuft immer nur EIN Update (atomarer Antrag); solange eins laeuft, wird kein
# Engine-Start und kein zweites Update angenommen. Der Schritt ist ein kurzes deutsches Wort
# fuer die UI. Die Helfer leeren den Status-Cache, damit das Pollen schnell genug sieht.
UPDATE_RUN_LOCK = threading.Lock()
_UPDATE_RUN: dict = {"engine": "", "step": ""}   # engine id ("basalt"/"strata") + aktueller Schritt


def _update_busy_name(eng: str) -> str:
    return "Basalt" if eng == "basalt" else "Strata"


def _update_busy_message() -> str | None:
    """Ablehnungsmeldung, solange ein Update laeuft; sonst None."""
    with UPDATE_RUN_LOCK:
        eng = _UPDATE_RUN["engine"]
    return f"{_update_busy_name(eng)}-Update läuft – bitte zuerst abwarten." if eng else None


def _update_claim(engine: str) -> str | None:
    """Update-Platz atomar beanstanden: None = beanstandet, sonst die Ablehnungsmeldung
    (ein zweites Update wird immer abgelehnt, solange eins laeuft)."""
    with UPDATE_RUN_LOCK:
        if _UPDATE_RUN["engine"]:
            msg = f"{_update_busy_name(_UPDATE_RUN['engine'])}-Update läuft – bitte zuerst abwarten."
        else:
            _UPDATE_RUN.update(engine=engine, step="")
            msg = None
    if msg is None:
        status_invalidate()
    return msg


def _update_step(step: str) -> None:
    with UPDATE_RUN_LOCK:
        _UPDATE_RUN["step"] = step
    status_invalidate()


def _update_release() -> None:
    with UPDATE_RUN_LOCK:
        _UPDATE_RUN.update(engine="", step="")
    status_invalidate()


def update_running() -> dict:
    with UPDATE_RUN_LOCK:
        return dict(_UPDATE_RUN)


# 29.12. (Engine-Start-Sichtbarkeit): Zustand "Engine-Start laeuft", damit alle Geraete ihn auf
# der Engine-Karte sehen: Modellname + seit wann. Er wird nur um den echten Start gesetzt (nach
# allen Ablehnungspruefungen) und immer wieder geleert; die UI haengt ihn live an /api/status.
ENGINE_START_LOCK = threading.Lock()
_ENGINE_START: dict = {"engine": "", "model": "", "t": 0.0}


@contextlib.contextmanager
def engine_starting(engine: str, model: str = ""):
    """Setzt den Start-Zustand waehrend des echten Engine-Starts; leert ihn immer wieder."""
    with ENGINE_START_LOCK:
        _ENGINE_START.update(engine=engine, model=model or "", t=time.monotonic())
    status_invalidate()
    try:
        yield
    finally:
        with ENGINE_START_LOCK:
            _ENGINE_START.update(engine="", model="", t=0.0)
        status_invalidate()


def engine_start_state() -> dict:
    """Aktueller Start-Zustand fuer die API; elapsed serverseitig in Sekunden (int)."""
    with ENGINE_START_LOCK:
        eng, model, t = _ENGINE_START["engine"], _ENGINE_START["model"], _ENGINE_START["t"]
    if not eng:
        return {"engine": "", "model": "", "elapsed": 0}
    return {"engine": eng, "model": model, "elapsed": max(0, int(time.monotonic() - t))}


def _exe_version(path) -> str | None:
    """Windows file version (ProductVersion, else FileVersion) from an exe's version info; None on
    any problem. Read-only, standard library only (ctypes into version.dll)."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        p = str(path)
        if not os.path.exists(p):
            return None
        ver = ctypes.WinDLL("version")
        size = ver.GetFileVersionInfoSizeW(p, None)
        if not size:
            return None
        buf = ctypes.create_unicode_buffer(size)
        if not ver.GetFileVersionInfoW(p, 0, size, buf):
            return None
        ptr = ctypes.c_void_p()
        ln = ctypes.c_uint()
        if not ver.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(ptr), ctypes.byref(ln)):
            return None
        words = (ctypes.c_char * ln.value).from_address(ptr.value)
        for i in range(0, ln.value - 1, 4):
            lang = int.from_bytes(bytes(words[i:i + 2]), "little")
            cp = int.from_bytes(bytes(words[i + 2:i + 4]), "little")
            for key in ("ProductVersion", "FileVersion"):
                sub = f"\\StringFileInfo\\{lang:04x}{cp:04x}\\{key}"
                ptr2 = ctypes.c_void_p()
                ln2 = ctypes.c_uint()
                if ver.VerQueryValueW(buf, sub, ctypes.byref(ptr2), ctypes.byref(ln2)):
                    s = ctypes.wstring_at(ptr2, ln2.value).split("\x00")[0].strip()
                    if s:
                        return s
        return None
    except Exception:
        return None


def _ver_tuple(v):
    """'0.2.44' / 'v0.2.44' -> (0, 2, 44); a non-numeric part counts as 0. Only for comparing."""
    parts = []
    for chunk in str(v or "").lstrip("vV").replace("-", ".").split("."):
        num = ""
        for ch in chunk:
            if ch.isdigit():
                num += ch
            else:
                break
        parts.append(int(num) if num else 0)
    return tuple(parts) or (0,)


def _ver_gt(a, b) -> bool:
    """True when version string a is newer than b. Both tuples are zero-padded to equal
    length first (28.12.), so local '1.0' vs tag 'v1.0.0' is equal, not an update."""
    ta, tb = _ver_tuple(a), _ver_tuple(b)
    n = max(len(ta), len(tb))
    return ta + (0,) * (n - len(ta)) > tb + (0,) * (n - len(tb))


# 29.12.: Strata Control is versioned separately from the desktop app. Installed versions live
# in %LOCALAPPDATA%\Strata\components\control\<version>\ (folder name digits+dots only, with a
# VERSION file); the Strata app writes a version pointer (active.json). Read-only, per call, so
# tests can patch LOCALAPPDATA like the StrataDiscover tests do.
_CTRL_VER_RE = re.compile(r"^\d+(?:\.\d+)*$")


def _strata_control_local() -> str | None:
    """Locally installed Strata Control version, or None when nothing valid is there (e.g. no
    desktop app). The active.json pointer wins when it is usable; otherwise the highest valid
    version folder. Never raises."""
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "Strata" / "components" / "control"
    try:
        active = json.loads((base / "active.json").read_text(encoding="utf-8-sig"))
        v = str(active.get("version") or "").strip() if isinstance(active, dict) else ""
        if v and _CTRL_VER_RE.match(v) and (base / v / "VERSION").is_file():
            return v
    except Exception:
        pass
    try:
        names = [d.name for d in base.iterdir() if d.is_dir()
                 and _CTRL_VER_RE.match(d.name) and (d / "VERSION").is_file()]
    except OSError:
        return None
    return max(names, key=_ver_tuple) if names else None


def _strata_control_latest(rel) -> str | None:
    """Newest Control version in an already-fetched GitHub release JSON: the asset
    'strata-control-<version>-windows-x86_64.zip'. No extra network request."""
    best = None
    for a in (rel or {}).get("assets") or []:
        if not isinstance(a, dict):
            continue
        m = re.fullmatch(r"strata-control-(.+)-windows-x86_64\.zip", str(a.get("name") or ""))
        if m and _CTRL_VER_RE.match(m.group(1)):
            if best is None or _ver_gt(m.group(1), best):
                best = m.group(1)
    return best


def _updates_sig(path):
    """30.12. (A14): (mtime_ns, size) einer Programmdatei als Signatur fuer den lokalen
    Aenderungsschutz; None wenn die Datei fehlt. Günstig, nur zum Vergleichen."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _updates_recompute(info: dict) -> None:
    """30.12. (A14): die Urteile einer Engine aus den bereits gespeicherten Werten neu
    berechnen - dieselben Regeln wie eine frische Pruefung: update (bei Strata zusaetzlich
    app_update) aus 'latest' gegen 'local', control_update aus 'control_latest' gegen
    'control_local' (None, solange eine Seite unbekannt). Ohne 'latest' gibt es keinen
    Update-Hinweis."""
    newer = bool(info.get("latest") and info.get("local") and _ver_gt(info["latest"], info["local"]))
    info["update"] = newer
    if "app_update" in info:
        info["app_update"] = newer
    if "control_latest" in info:
        cl, ctl = info["control_latest"], info.get("control_local")
        info["control_update"] = (None if cl is None or ctl is None else _ver_gt(cl, ctl))


def _updates_clear_flags(engine: str | None = None) -> None:
    """28.12.: no check ran (or the check is off): drop stale 'update available' results so
    the banner does not keep showing an old verdict. 29.12.: engine limits it to one engine
    (updates.basalt off clears only the Basalt verdict). 30.12.: auch control_latest wird
    geleert, damit eine spaetere lokale Auffrischung keinen Hinweis zurueckbringt."""
    with UPDATES_LOCK:
        for eid, info in _UPDATES["engines"].items():
            if engine is not None and eid != engine:
                continue
            info["latest"] = None
            info["update"] = False
            if eid == "strata":
                # 29.12.: auch das Control-/App-Fazit ist ein alter Hinweis und muss weg, sonst
                # bleibt nach dem Abschalten eine Zeile stehen. control_local darf bleiben.
                info["control_latest"] = None
                info["control_update"] = None
                info["app_update"] = False


def updates_check(force: bool = False) -> None:
    """Read the local versions; if enabled (or force), also compare with GitHub in background threads.
    Runs detached at start, after the toggle and about once a day from updates_loop; never raises.
    When disabled (and not forced) no request is sent and stale update flags are cleared (28.12.).
    29.12.: updates.basalt off skips the Basalt request (the local version is still read, the
    stale Basalt verdict is cleared). 30.12.: the whole run holds UPDATES_CHECK_LOCK and records
    the file signatures BEFORE reading the versions; the request time is remembered whatever the
    result is (updates_daily_due)."""
    global _updates_last_request
    with UPDATES_CHECK_LOCK:
        sig = {"basalt": _updates_sig(BASALT_BIN), "strata": _updates_sig(STRATA_DESKTOP)}
        local = {"basalt": _exe_version(BASALT_BIN), "strata": _exe_version(STRATA_DESKTOP)}
        with UPDATES_LOCK:
            for eid in ("basalt", "strata"):
                if local[eid] is None and sig[eid] is not None:
                    # 30.12.: Datei da, Version gerade nicht lesbar (sie wird ersetzt): Signatur
                    # und alter Stand bleiben, updates_refresh_local versucht es erneut
                    local[eid] = (_UPDATES["engines"].get(eid) or {}).get("local")
                    continue
                _UPDATES_SIG[eid] = sig[eid]
                _UPDATES["engines"].setdefault(eid, {})["local"] = local[eid]
            _UPDATES["checked_at"] = now_str()
        if not (UPDATES_ENABLED or force):
            _updates_clear_flags()
            return
        if not UPDATES_BASALT:
            with UPDATES_LOCK:
                _UPDATES["engines"]["basalt"] = {"local": local["basalt"], "latest": None,
                                                 "update": False, "url": None}
        eids = [eid for eid in UPDATES_REPOS if eid != "basalt" or UPDATES_BASALT]
        threads = [threading.Thread(target=_updates_check_engine, args=(eid, local.get(eid)), daemon=True)
                   for eid in eids]
        _updates_last_request = time.time()   # egal wie das Ergebnis ausfaellt
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=8)


def _updates_check_engine(eid: str, local) -> None:
    repo = UPDATES_REPOS.get(eid)
    with UPDATES_LOCK:
        start = dict(_UPDATES["engines"].get(eid) or {})   # Stand vor der Anfrage (A17)
    info = {"local": local, "latest": None, "update": False, "url": None}
    if eid == "strata":
        # 29.12.: Control is checked separately from the desktop app (asset in the same release
        # JSON, no extra request). control_update stays None while it is unknown.
        info["control_local"] = _strata_control_local()
        info["control_latest"] = None
        info["control_update"] = None
        info["app_update"] = False
    if repo:
        info["url"] = f"https://github.com/{repo}/releases"
        code, body = http_get(f"https://api.github.com/repos/{repo}/releases/latest", timeout=5,
                              headers={"User-Agent": "locAIdash", "Accept": "application/vnd.github+json"})
        ok = False
        if code == 200:
            try:
                rel = json.loads(body)
            except Exception:
                rel = {}
            if not isinstance(rel, dict):
                rel = {}
            tag = str(rel.get("tag_name") or "")
            if tag:
                ok = True
                info["latest"] = tag.lstrip("vV")
                if eid == "strata":
                    info["control_latest"] = _strata_control_latest(rel)
        if not ok:
            # 30.12.: die Anfrage ist fehlgeschlagen (einmal offline, kaputtes JSON, kein Tag):
            # die sonst bekannten letzten Versionen behalten, damit ein vorhandener Hinweis
            # nicht wegen eines einmaligen Fehlers verschwindet.
            with UPDATES_LOCK:
                prev = dict(_UPDATES["engines"].get(eid) or {})
            info["latest"] = prev.get("latest")
            if eid == "strata":
                info["control_latest"] = prev.get("control_latest")
    with UPDATES_LOCK:
        # 30.12. (A17): kam die Antwort erst nach dem join-Timeout, kann updates_refresh_local
        # inzwischen neuere lokale Werte gelesen haben. Was sich seit dem Start geaendert hat,
        # bleibt stehen; die Urteile werden im selben Lock daraus berechnet.
        now = _UPDATES["engines"].get(eid) or {}
        for key in ("local", "control_local"):
            if key in info and now.get(key) != start.get(key):
                info[key] = now.get(key)
        if repo:
            _updates_recompute(info)
        _UPDATES["engines"][eid] = info


def updates_payload() -> dict:
    with UPDATES_LOCK:
        return {"enabled": UPDATES_ENABLED, "basalt": UPDATES_BASALT,
                "checked_at": _UPDATES["checked_at"],
                "engines": {k: dict(v) for k, v in _UPDATES["engines"].items()}}


def updates_refresh_local() -> None:
    """30.12. (A14): lokale Auffrischung OHNE Netzwerk-Request. GET /api/updates ruft sie
    vor dem Senden des Payloads auf: Aendert sich die Signatur (mtime_ns, size) einer
    Programmdatei - zum Beispiel ein Update ausserhalb von locAIdash in der Strata-Desktop-
    App -, wird die Version mit _exe_version neu gelesen. Ist die Datei zwar da, die Version
    aber nicht lesbar (sie wird gerade ersetzt), bleiben die alten Werte stehen und die
    Signatur wird nicht uebernommen, damit das naechste Mal erneut probiert wird. Bei Strata
    wird zusaetzlich immer _strata_control_local() neu gelesen (Control kann sich ohne die
    Desktop-Exe aendern). Danach werden die Urteile aus den gespeicherten
    'latest'/'control_latest' neu berechnet (_updates_recompute). Laeuft ein Engine-Update
    oder eine Pruefung, kommt sofort zurueck; wirft nie."""
    try:
        if update_running()["engine"]:
            return
        if not UPDATES_CHECK_LOCK.acquire(blocking=False):
            return
        try:
            for eid in ("basalt", "strata"):
                path = BASALT_BIN if eid == "basalt" else STRATA_DESKTOP
                sig = _updates_sig(path)
                changed = False
                with UPDATES_LOCK:
                    old_sig = _UPDATES_SIG.get(eid)
                if sig != old_sig:
                    ver = _exe_version(path)
                    if sig is not None and ver is None:
                        pass   # Datei wird ersetzt: alten Stand behalten, Signatur nicht uebernehmen
                    else:
                        with UPDATES_LOCK:
                            _UPDATES["engines"].setdefault(eid, {})["local"] = ver
                            _UPDATES_SIG[eid] = sig
                        changed = True
                if eid == "strata":
                    ctl = _strata_control_local()
                    with UPDATES_LOCK:
                        _UPDATES["engines"].setdefault(eid, {})["control_local"] = ctl
                    changed = True
                if changed:
                    with UPDATES_LOCK:
                        _updates_recompute(_UPDATES["engines"][eid])
        finally:
            UPDATES_CHECK_LOCK.release()
    except Exception:
        pass


def updates_daily_due(now: float | None = None) -> bool:
    """30.12. (A14): ist die taegliche GitHub-Anfrage faellig? False wenn updates.enabled aus
    ist oder ein Engine-Update laeuft; True wenn noch nie eine Anfrage gestellt wurde, wenn
    mindestens 24 Stunden vergangen sind oder wenn die Uhr zurueckgestellt wurde."""
    if not UPDATES_ENABLED:
        return False
    if update_running()["engine"]:
        return False
    now = time.time() if now is None else now
    last = _updates_last_request
    return last is None or now - last >= UPDATES_INTERVAL_S or now < last


def updates_loop() -> None:
    """30.12. (A14): laeuft als Daemon-Thread (main): genau EINE Pruefung beim Start, dann
    fuer immer alle 600 Sekunden aufwachen und nur pruefen, wenn der taegliche Request
    faellig ist (updates_daily_due) - ohne Force. Ein Fehler in der ersten Pruefung, in
    updates_daily_due() oder in einer spaeteren Pruefung beendet die Schleife nicht und
    loest keine zusaetzlichen Pruefungen aus."""
    try:
        updates_check()
    except Exception:
        pass
    while True:
        try:
            time.sleep(600)
            if updates_daily_due():
                updates_check()
        except Exception:
            pass


def updates_toggle(body: dict, who: str = "") -> dict:
    """Admin (any device): switch the engine update check on or off (config.json backup before the
    write). 29.12.: "basalt" switches only the Basalt part (updates.basalt); {"enabled": bool}
    keeps working as before. Non-boolean values are rejected; a switch-on starts a fresh check
    when the main check is enabled."""
    global UPDATES_ENABLED, UPDATES_BASALT
    v = body.get("enabled")
    b = body.get("basalt")
    if v is None and b is None:
        return {"ok": False, "message": "Ungueltige Eingabe."}
    if v is not None and not isinstance(v, bool):
        return {"ok": False, "message": "Ungueltige Eingabe."}
    if b is not None and not isinstance(b, bool):
        return {"ok": False, "message": "Ungueltige Eingabe."}

    def mut(d):
        u = d.get("updates")
        if not isinstance(u, dict):
            u = {}
            d["updates"] = u
        if v is not None:
            u["enabled"] = v
        if b is not None:
            u["basalt"] = b
    bak = config_write(mut)
    if v is not None:
        UPDATES_ENABLED = v
    if b is not None:
        UPDATES_BASALT = b
    suffix = f" von {who}" if who else ""
    if v is not None and b is not None:
        log_action(f"Update-Pruefung {'an' if v else 'aus'} und Basalt-Update {'an' if b else 'aus'}{suffix}")
    elif b is not None:
        log_action(f"Basalt-Update {'an' if b else 'aus'}{suffix}")
    else:
        log_action(f"Update-Pruefung {'an' if v else 'aus'}{suffix}")
    if v is False:
        _updates_clear_flags()   # 28.12.: switched off -> the banner must not keep an old verdict
    if b is False:
        _updates_clear_flags("basalt")   # 29.12.: only the Basalt verdict is stale now
    if (v is True or b is True) and UPDATES_ENABLED:
        threading.Thread(target=updates_check, kwargs={"force": True}, name="updates-check", daemon=True).start()
    return {"ok": True, "enabled": UPDATES_ENABLED, "basalt": UPDATES_BASALT,
            "message": f"Gespeichert. Sicherung: {bak}"}


# ---------------------------------------------------------------- Basalt-Update, Abschnitt 1 (29.12.)
# Nur Laden, Pruefen und Entpacken: das neueste Basalt-Release-Zip von GitHub in einen frischen
# leeren Staging-Ordner laden, SHA-256 ueberpruefen und sicher entpacken. Nichts wird hier
# installiert und ein vorhandenes basalt_root wird nicht angefasst (das faengt Abschnitt 2).
BASALT_UPDATE_REPO = "jesdga95/basalt"
BASALT_UPDATE_DL_PREFIX = "https://github.com/jesdga95/basalt/releases/download/"
BASALT_UPDATE_MAX_ZIP = 1024 ** 3                 # harte Obergrenze fuer den Download (1 GB)
BASALT_UPDATE_MAX_UNCOMPRESSED = 4 * 1024 ** 3    # Obergrenze nach dem Entpacken (4 GB)
BASALT_UPDATE_MAX_ENTRIES = 5000
BASALT_UPDATE_CHUNK = 262144


def _basalt_update_bad_entry(name: str, target_res: str) -> bool:
    """True wenn ein Zip-Eintrag nicht entpackt werden darf: absoluter Pfad, Laufwerksbuchstabe,
    '..' im Namen oder der Zielpfad liegt ausserhalb des Entpack-Zielordners."""
    if not name or ".." in name:
        return True
    if name.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", name):
        return True
    full = os.path.realpath(os.path.join(target_res, name))
    return not (full == target_res or full.startswith(target_res + os.sep))


def basalt_update_download(staging_dir) -> dict:
    """29.12. (Basalt-Update, Abschnitt 1): das neueste Basalt-Zip herunterladen, Pruefsumme
    pruefen und sicher in den Staging-Ordner entpacken. Der Ordner muss frisch und leer sein.
    Bei abweichender Groesse oder Pruefsumme wird nur die selbst angelegte Teildatei geloescht.
    Es wird nie etwas installiert und nie eine Ausnahme an den Aufrufer weitergereicht.
    Rueckgabe: {ok, message, version, root} mit root = Ordner mit bin/basalt.exe."""
    staging = Path(staging_dir)

    def fail(msg: str) -> dict:
        return {"ok": False, "message": msg, "version": None, "root": None}

    try:
        if not staging.is_dir():
            return fail("Der Staging-Ordner existiert nicht.")
        if any(staging.iterdir()):
            return fail("Der Staging-Ordner ist nicht leer.")
        code, body = http_get(f"https://api.github.com/repos/{BASALT_UPDATE_REPO}/releases/latest",
                              timeout=10, headers={"User-Agent": "locAIdash",
                                                   "Accept": "application/vnd.github+json"})
        if code != 200:
            return fail(f"GitHub hat mit Code {code} geantwortet.")
        rel = json.loads(body)
        version = str(rel.get("tag_name") or "").lstrip("vV")
        if not re.fullmatch(r"\d+(?:\.\d+)*", version):
            return fail("Die Versionsangabe der Veroeffentlichung ist ungueltig.")
        asset = next((a for a in (rel.get("assets") or []) if isinstance(a, dict)
                      and a.get("name") == f"basalt-v{version}-windows-x64.zip"), None)
        if not asset:
            return fail(f"Keine Windows-Datei (basalt-v{version}-windows-x64.zip) im Release gefunden.")
        digest = str(asset.get("digest") or "")
        if not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest):
            return fail("Der Release-Eintrag hat keine gueltige SHA-256-Pruefsumme (digest).")
        url = str(asset.get("browser_download_url") or "")
        if not url.startswith(BASALT_UPDATE_DL_PREFIX):
            return fail("Die Download-URL kommt nicht von github.com/jesdga95/basalt.")
        limit = BASALT_UPDATE_MAX_ZIP
        try:
            declared = int(asset.get("size"))
            if declared > 0:
                limit = min(limit, declared)
        except (TypeError, ValueError):
            declared = 0
        # Download als Strom mit Limit; SHA-256 laeuft mit. Bei jedem Abbruch bleibt von der
        # Teildatei nichts zurueck (sie wurde vom leeren Ordner aus nur von uns angelegt).
        zip_path = staging / f"basalt-v{version}-windows-x64.zip"
        sha, total = hashlib.sha256(), 0
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "locAIdash"})
            with urllib.request.urlopen(req, timeout=60) as r, open(zip_path, "wb") as f:
                while True:
                    chunk = r.read(BASALT_UPDATE_CHUNK)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > limit:
                        raise ValueError("zu gross")
                    sha.update(chunk)
                    f.write(chunk)
        except Exception:
            zip_path.unlink(missing_ok=True)
            return fail("Der Download ist abgebrochen (zu gross, Netzwerkfehler oder Zeitueberschreitung).")
        if declared and total != declared:
            zip_path.unlink(missing_ok=True)
            return fail(f"Dateigroesse passt nicht ({total} von {declared} Byte). Der Download wurde verworfen.")
        if sha.hexdigest() != digest.split(":", 1)[1].lower():
            zip_path.unlink(missing_ok=True)
            return fail("Pruefsumme passt nicht. Der Download wurde verworfen.")
        # Erst alle Eintraege pruefen, dann etwas entpacken: ein boeser Eintrag lässt alles platzen.
        target = staging / "extract"
        try:
            with zipfile.ZipFile(zip_path) as zf:
                infos = zf.infolist()
                if len(infos) > BASALT_UPDATE_MAX_ENTRIES:
                    return fail("Das Archiv hat zu viele Eintraege.")
                if sum(i.file_size for i in infos) > BASALT_UPDATE_MAX_UNCOMPRESSED:
                    return fail("Das Archiv ist nach dem Entpacken zu gross.")
                target_res = os.path.realpath(str(target))
                for i in infos:
                    if (i.external_attr >> 16) & 0o170000 == 0o120000 or _basalt_update_bad_entry(i.filename, target_res):
                        return fail(f"Der Eintrag {i.filename!r} im Archiv ist nicht erlaubt. Es wurde nichts entpackt.")
                target.mkdir()
                for i in infos:
                    zf.extract(i, target)
        except zipfile.BadZipFile:
            return fail("Die Datei ist kein gueltiges Zip-Archiv.")
        except Exception:
            return fail("Das Archiv konnte nicht entpackt werden.")
        # Ein oberster Ordner basalt-v<version>-windows-x64 ist moeglich; root ist der Ordner mit bin/basalt.exe.
        root = next((p for p in [target, *(q for q in sorted(target.iterdir()) if q.is_dir())]
                     if (p / "bin" / "basalt.exe").is_file()), None)
        if not root:
            return fail("Im Archiv wurde kein bin/basalt.exe gefunden.")
        return {"ok": True, "message": f"Basalt {version} heruntergeladen und entpackt.",
                "version": version, "root": str(root)}
    except Exception as e:
        return fail(f"Basalt-Update-Download fehlgeschlagen ({type(e).__name__}).")


# ---------------------------------------------------------------- Basalt-Update, Abschnitt 2 (29.12.)
# Einsetzen der aus Abschnitt 1 geladenen Dateien in basalt_root: vorher sichert locAIdash jede
# ueberschriebene Datei, danach wird der neue Stand geprueft (Version + --help, ohne Modell).
# Bei jedem Fehler nach dem ersten Schreiben: alles zuruecksetzen, eigene Dateien loeschen und
# ggf. uv sync erneut laufen lassen. Eigene Dateien (Konfiguration, Modelle, .venv, CUDA,
# basalt-model.py) werden nie ueberschrieben; unbekannte Dateien (z. B. cublas-DLLs) nie geloescht.
BASALT_UPDATE_PROTECTED_DIRS = ("models", ".venv", "cuda-libs")
BASALT_UPDATE_PROTECTED_FILES = ("basalt-model.py", "last-model.txt")
BASALT_UPDATE_SYNC_TIMEOUT = 1800


def _basalt_update_protected(rel: Path) -> bool:
    """True fuer Dateien, die locAIdash nie ueberschreibt (case-insensitive): Konfiguration,
    Helfer und alles unter models/, .venv/, cuda-libs/ oder backup-*/. Gilt nur direkt in
    basalt_root: serve/models/ und docs/models/ gehoeren zum Programm und muessen mit
    (29.12.: blieben sie alt, brach Basalt 0.12.0 jede Anfrage ab)."""
    parts = [x.lower() for x in rel.parts]
    if len(parts) > 1:
        return parts[0] in BASALT_UPDATE_PROTECTED_DIRS or parts[0].startswith("backup-")
    name = parts[0]
    if name in BASALT_UPDATE_PROTECTED_FILES:
        return True
    return name.startswith("basalt_config") and name.endswith(".json")


def basalt_update_install(new_root, version) -> dict:
    """29.12. (Basalt-Update, Abschnitt 2): die Dateien aus dem neuen Stand in basalt_root
    einsetzen. Vor dem ersten Schreiben wird jede ueberschriebene Datei nach
    backup-v<alt>-<Zeitstempel> gesichert; geaendertes uv.lock loest ein uv sync aus (nur wenn
    uv vorhanden ist, sonst wird schon vorher abgelehnt). Geprueft wird die neue Version und
    basalt.exe --help (kein Modell wird geladen). Schlägt danach etwas fehl, werden alle
    gesicherten Dateien zurueckgestellt und nur diese Lauf neu angelegte Dateien geloescht.
    Es wird nie eine Ausnahme an den Aufrufer weitergereicht.
    Rueckgabe: {ok, message, backup, rolled_back}."""
    root = Path(BASALT_ROOT)
    bin_basalt = root / "bin" / "basalt.exe"

    def fail(msg: str, backup=None, rolled_back: bool = False) -> dict:
        return {"ok": False, "message": msg, "backup": str(backup) if backup else None, "rolled_back": rolled_back}

    try:
        # ---- Pruefungen, bevor irgendetwas geaendert wird
        if not bin_basalt.is_file():
            return fail("Basalt wurde nicht in basalt_root gefunden (bin/basalt.exe fehlt). Es wurde nichts geaendert.")
        if any(str(p.get("Name", "")).lower() == "basalt.exe" and _is_own_basalt(p) for p in processes()):
            return fail("Basalt läuft – bitte zuerst beenden, dann aktualisieren.")
        st = strata_model()
        if st.get("serving") or st.get("app_running"):
            return fail("Strata läuft – bitte zuerst beenden, dann aktualisieren.")
        new_root = Path(new_root)
        try:
            new_files = {p.relative_to(new_root): p for p in sorted(new_root.rglob("*")) if p.is_file()}
        except Exception:
            return fail("Der neue Basalt-Ordner konnte nicht gelesen werden. Es wurde nichts geaendert.")
        install = {rel: src for rel, src in new_files.items() if not _basalt_update_protected(rel)}
        if not install:
            return fail("Im neuen Stand sind keine installierbaren Dateien. Es wurde nichts geaendert.")
        need_size = sum(src.stat().st_size for src in install.values())
        try:
            free = shutil.disk_usage(str(root)).free
        except OSError:
            return fail("Der freie Speicher konnte nicht gelesen werden. Es wurde nichts geaendert.")
        if free < 2 * need_size:
            return fail(f"Nicht genug Speicher frei ({free // (1024 ** 2)} MB frei, mindestens "
                        f"{(2 * need_size) // (1024 ** 2)} MB noetig). Es wurde nichts geaendert.")
        # uv sync ist noetig, wenn sich uv.lock aendert; ohne uv wird schon vorher abgelehnt.
        uv_needed, uv_path = False, None
        uv_lock_new, uv_lock_old = new_root / "uv.lock", root / "uv.lock"
        if uv_lock_new.is_file():
            try:
                uv_needed = uv_lock_new.read_bytes() != uv_lock_old.read_bytes()
            except OSError:
                uv_needed = True
            if uv_needed and not (uv_path := shutil.which("uv")):
                return fail("uv.lock hat sich geaendert, aber uv wurde nicht gefunden. Es wurde nichts geaendert.")
        # ---- Sicherung aller Dateien, die ueberschrieben werden
        old_version = _exe_version(bin_basalt) or "unbekannt"
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = root / f"backup-v{old_version}-{stamp}"
        backed_up: list[tuple[Path, Path]] = []   # (Sicherungsdatei, Zielpfad)
        added: list[Path] = []                    # Ziele, die es vorher nicht gab
        try:
            for rel, src in install.items():
                target = root / rel
                if target.exists() and not target.is_file():
                    shutil.rmtree(backup, ignore_errors=True)
                    return fail(f"{rel} ist im Zielordner kein Datei-Update moeglich. Es wurde nichts geaendert.")
                if target.is_file():
                    bak = backup / rel
                    bak.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target, bak)
                    backed_up.append((bak, target))
                else:
                    added.append(target)
        except Exception:
            shutil.rmtree(backup, ignore_errors=True)
            return fail("Die Sicherung konnte nicht angelegt werden. Es wurde nichts geaendert.")
        uv_synced = False

        def rollback() -> tuple[bool, str]:
            """Alles Zurueckstellen, das diese Lauf neu angelegt hat loeschen, uv sync wiederholen."""
            ok, note = True, ""
            for bak, target in backed_up:
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(bak, target)
                except Exception:
                    ok = False
            for target in added:
                try:
                    target.unlink(missing_ok=True)
                except Exception:
                    ok = False
            if uv_synced and uv_path:
                code, _out = run([uv_path, "sync"], cwd=str(root), timeout=BASALT_UPDATE_SYNC_TIMEOUT)
                if code != 0:
                    ok = False
                    note = "uv sync nach dem Zuruecksetzen schlug fehl."
            return ok, note

        def abort(msg: str) -> dict:
            ok, note = rollback()
            state = "Rueckgaengig gemacht." if ok else "ACHTUNG: Zuruecksetzen unvollstaendig, bitte Sicherung von Hand zurueckkopieren."
            return fail(" ".join(x for x in (msg, note, state, f"Sicherung: {backup}.") if x),
                        backup=backup, rolled_back=ok)

        try:
            # ---- Uebernehmen: nur die Dateien aus dem neuen Stand, nichts loeschen
            try:
                for rel, src in install.items():
                    target = root / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, target)
            except Exception:
                return abort("Beim Uebernehmen ist ein Fehler aufgetreten (z. B. gesperrte Datei).")
            # ---- uv sync, wenn sich uv.lock geaendert hat
            if uv_needed:
                code, out = run([uv_path, "sync"], cwd=str(root), timeout=BASALT_UPDATE_SYNC_TIMEOUT)
                uv_synced = True
                if code != 0:
                    tail = " ".join(out.strip().splitlines()[-3:])[:300]
                    return abort(f"uv sync ist fehlgeschlagen (Code {code}). {tail}")
            # ---- Pruefung: Version passt und basalt.exe --help endet mit 0 (kein Modell)
            new_ver = _exe_version(bin_basalt)
            if not new_ver or _ver_gt(new_ver, str(version)) or _ver_gt(str(version), new_ver):
                return abort(f"Nach dem Update hat die Basalt-Version nicht den erwarteten Stand "
                             f"({new_ver or 'keine Angabe'} statt {version}).")
            env = dict(os.environ)
            key = next((k for k in env if k.upper() == "PATH"), "Path")
            env[key] = str(BASALT_CUDA) + ";" + env.get(key, "")
            code, out = run([str(bin_basalt), "--help"], timeout=60, env=env, cwd=str(root))
            if code != 0:
                tail = " ".join(out.strip().splitlines()[-3:])[:300]
                return abort(f"basalt.exe --help endete mit Code {code}. {tail}")
        except Exception as e:
            return abort(f"Unerwarteter Fehler beim Update ({type(e).__name__}).")
        return {"ok": True, "message": f"Basalt {version} installiert. Sicherung: {backup}.",
                "backup": str(backup), "rolled_back": False}
    except Exception as e:
        return fail(f"Basalt-Update-Installation fehlgeschlagen ({type(e).__name__}).")


def act_basalt_update() -> dict:
    """29.12. (Basalt-Update, Abschnitt 3): der komplette Lauf - erst die guensten Ablehnungen
    (updates.basalt aus, Engines laufen, ein anderes Update laeuft), dann Download in einen frischen
    Staging-Ordner, Installation mit Sicherung + Pruefung, danach die Versions-Pruefung ohne Force.
    Der Staging-Ordner wird immer wieder entfernt (nur dieser). Der gemeinsame Update-Zustand wird
    atomar beanstandet und mit try/finally immer freigegeben."""
    if not UPDATES_BASALT:
        # 29.12.: updates.basalt aus - ablehnen, bevor irgendetwas laeuft (kein Antrag, kein Ordner)
        return {"ok": False, "message": "Basalt-Updates sind in der Konfiguration ausgeschaltet (updates.basalt)."}
    st = strata_model()
    if st.get("serving") or st.get("app_running"):
        return {"ok": False, "message": "Strata läuft – bitte zuerst beenden, dann aktualisieren."}
    if PORTS["basalt"] in listeners() or "basalt.exe" in [str(p.get("Name", "")).lower() for p in processes()]:
        return {"ok": False, "message": "Basalt läuft – bitte zuerst beenden, dann aktualisieren."}
    busy = _update_claim("basalt")
    if busy:
        return {"ok": False, "message": busy}
    staging = None
    try:
        _update_step("Download")
        staging = Path(tempfile.mkdtemp(prefix="locaidash-basalt-update-"))
        dl = basalt_update_download(staging)
        if not dl.get("ok"):
            return dl
        _update_step("Installation")
        res = basalt_update_install(dl["root"], dl["version"])
        if not res.get("ok"):
            return res
        _update_step("Prüfung")
        updates_check()   # ohne Force: respektiert updates.enabled (wie beim Strata-Update)
        return {"ok": True, "message": res.get("message") or f"Basalt {dl['version']} installiert."}
    finally:
        if staging:
            shutil.rmtree(staging, ignore_errors=True)
        _update_release()


def act_strata_update() -> dict:
    """Run Strata's own 'strata update' for Engine and Control.

    The desktop app is updated separately in the Strata app.
    """
    cmd = _x(_P.get("strata_cmd", r"%LOCALAPPDATA%\Strata\terminal\current\bin\strata.cmd"))
    if not cmd.exists():
        return {"ok": False, "message": f"Nicht gefunden: {cmd} (Pfad 'strata_cmd' in config.json pruefen)."}
    st = strata_model()
    if st.get("serving") or st.get("app_running"):
        return {"ok": False, "message": "Strata läuft – bitte zuerst beenden, dann aktualisieren."}
    # Das Update testet den neuen Engine-Start mit einem Modell: bei vollem VRAM (Basalt laeuft)
    # koennte der Teststart scheitern, deshalb auch hier verweigern.
    if PORTS["basalt"] in listeners() or "basalt.exe" in [str(p.get("Name", "")).lower() for p in processes()]:
        return {"ok": False, "message": "Basalt läuft – bitte zuerst beenden, dann aktualisieren."}
    busy = _update_claim("strata")   # 29.12.: nur EIN Update zur Zeit (gemeinsam mit Basalt)
    if busy:
        return {"ok": False, "message": busy}
    try:
        _update_step("Installation")
        code, out = run(["cmd.exe", "/c", str(cmd), "update"], timeout=600)
        tail = " ".join(out.strip().splitlines()[-5:])[:500]
        if code != 0:
            return {"ok": False, "message": f"Strata-Update abgebrochen (Code {code}). {tail}"}
        # 28.12.: refresh without force - with updates.enabled off no request may be sent; the
        # plain call re-reads the local versions and clears stale update flags in that case.
        _update_step("Prüfung")
        updates_check()
        return {"ok": True, "message": "Strata-Update abgeschlossen." + (f" {tail}" if tail else "")}
    finally:
        _update_release()


# ---------------------------------------------------------------- speed test
SPEED_LOCK = threading.Lock()


def _strata_endpoint() -> tuple[int, str | None]:
    """Use the same runtime record and native-instance fallback as strata_model()."""
    record = _strata_current_record()
    return int(record.get("port") or PORTS["strata"]), record.get("key")


SPEED_FILE = DATA_DIR / "speedtests.json"
SPEED_KEEP = 50
_SPEED_FILE_LOCK = threading.Lock()


def speed_history() -> list[dict]:
    try:
        d = json.loads(SPEED_FILE.read_text(encoding="utf-8"))
        return [x for x in d if isinstance(x, dict)] if isinstance(d, list) else []
    except Exception:
        return []


def speed_record(res: dict) -> None:
    """Keep the last SPEED_KEEP results locally in data/speedtests.json (nothing leaves the PC)."""
    entry = {k: res.get(k) for k in ("at", "engine", "model", "kind", "tok_s", "tokens", "ttft_ms", "approx")}
    entry["ts"] = int(time.time())
    with _SPEED_FILE_LOCK:
        h = speed_history()
        h.append(entry)
        h = h[-SPEED_KEEP:]
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = SPEED_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(h, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, SPEED_FILE)
        # 31.12. (2a): der letzte Speed-Test pro Modell steht auch in der Vergleichstabelle
        compare_update(_compare_key(entry["engine"], entry["model"]), tok_s=entry.get("tok_s"),
                       ttft_ms=entry.get("ttft_ms"), approx=bool(entry.get("approx")), at=entry.get("at"))


# Benchmark kinds (27.12.): one user-triggered probe per call, fixed prompts only.
# "text" uses the configured speedtest prompt; "prefill" sends an assistant prefill.
SPEED_PROMPTS = {
    "chat": "Answer briefly in German: What is 7 + 8, and name one colour?",
    "json": 'Return only a JSON object with keys "answer" (a short sentence) and "number" (the number 42). No other text.',
    "prefill": "Continue the sentence.",
}
SPEED_KINDS = ("text", "chat", "json", "prefill")


def speed_test(kind: str = "text") -> dict:
    kind = kind if kind in SPEED_KINDS else "text"
    if not SPEED_LOCK.acquire(blocking=False):
        return {"ok": False, "message": "busy"}
    try:
        code, body = http_get(f"http://127.0.0.1:{PORTS['basalt']}/health", timeout=3)
        b = {}
        try:
            b = json.loads(body) if code == 200 else {}
        except Exception:
            b = {}
        headers = {"Content-Type": "application/json"}
        if b.get("loaded") and b.get("model"):
            engine, base, model = "Basalt", f"http://127.0.0.1:{PORTS['basalt']}", b["model"]
            if BASALT_KEY.exists():
                headers["Authorization"] = "Bearer " + BASALT_KEY.read_text(encoding="utf-8-sig").strip()
        else:
            st = strata_model()
            if st.get("model"):
                port, key = _strata_endpoint()
                engine, base, model = "Strata", f"http://127.0.0.1:{port}", st["model"]
                if key:
                    headers["Authorization"] = f"Bearer {key}"
            else:   # user-added engines: all types serve the OpenAI-compatible /v1 chat endpoint
                held = next(((e, pr) for e in ENGINES if source_enabled(e["id"])
                             for pr in [engine_probe(e)] if pr["loaded"]), None)
                if not held:
                    return {"ok": False, "message": "no_engine"}
                e, pr = held
                engine, base, model = e["name"], e["base_url"], pr["loaded"][0]
                headers.update(_engine_headers(e))
        if DRY_RUN:
            return {"ok": True, "dry_run": True, "engine": engine, "model": model, "kind": kind,
                    "message": f"DRY-RUN: Speed-Test ({kind}) gegen {engine} ({model}) wuerde jetzt laufen. Nichts gesendet."}
        if kind == "prefill":
            messages = [{"role": "user", "content": SPEED_PROMPTS["prefill"]},
                        {"role": "assistant", "content": "The capital of France is"}]
        else:
            prompt = SPEED_PROMPTS.get(kind) or SPEED.get(
                "prompt", "Write about 150 words about the history of the bicycle. No lists.")
            messages = [{"role": "user", "content": prompt}]
        payload = {
            "model": model, "stream": True, "temperature": 0,
            "max_tokens": int(SPEED.get("max_tokens", 256)),
            "stream_options": {"include_usage": True},
            "messages": messages,
        }
        req = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(payload).encode("utf-8"),
                                     headers=headers, method="POST")
        t0 = time.time()
        first = last = None
        chunks = 0
        usage_tokens = None
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                for raw in r:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        obj = json.loads(data)
                    except Exception:
                        continue
                    if obj.get("usage") and obj["usage"].get("completion_tokens"):
                        usage_tokens = int(obj["usage"]["completion_tokens"])
                    for ch in obj.get("choices") or []:
                        d = ch.get("delta") or {}
                        if d.get("content") or d.get("reasoning_content") or d.get("reasoning"):
                            chunks += 1
                            last = time.time()
                            if first is None:
                                first = last
        except urllib.error.HTTPError as e:
            return {"ok": False, "message": f"HTTP {e.code}"}
        except Exception as e:
            return {"ok": False, "message": type(e).__name__}
        if first is None or last is None:
            return {"ok": False, "message": "no_tokens"}
        tokens = usage_tokens or chunks
        gen = max(last - first, 1e-3)
        tok_s = round((tokens - 1) / gen, 1) if tokens > 1 else None
        res = {"ok": True, "engine": engine, "model": model, "kind": kind, "tok_s": tok_s, "tokens": tokens,
               "ttft_ms": int((first - t0) * 1000), "approx": usage_tokens is None, "at": now_str()}
        STATE["speed"] = res
        speed_record(res)
        log_action(f"Speed-Test {engine} {model}: {tok_s} tok/s ({tokens} Tokens)")
        return res
    finally:
        SPEED_LOCK.release()


def run_action_ex(name: str, body: dict, client: str) -> dict:
    """Wraps the original run_action() and keeps the extra UI state (VRAM warning, power countdown)."""
    if name in ("basalt_start", "basalt_switch", "strata_start"):
        # Ein absichtlich gestartetes Modell fuellt den VRAM mit: das Warnfenster
        # fuer "VRAM nach Full Stop noch belegt" hier schon schliessen. Schliesst
        # es erst nach dem Laden, blendet das Banner waehrend des Ladens faelschlich.
        STATE["stop_all_at"] = 0.0
        with _MET_LOCK:
            _MET["t"] = 0.0
    service_act_mark(name)
    res = run_action(name, body, client)
    service_act_mark(name)
    if name == "stop_all":
        STATE["stop_all_at"] = time.time()
        with _MET_LOCK:
            _MET["t"] = 0.0
    elif name in ("power_restart", "power_shutdown") and res.get("ok") and not res.get("dry_run"):
        STATE["power"] = {"kind": name.split("_")[1], "until": time.time() + 30}
    elif name == "power_standby" and res.get("ok") and not res.get("dry_run"):
        STATE["power"] = {"kind": "standby", "until": time.time() + STANDBY_DELAY}
    elif name == "power_cancel" and res.get("ok"):
        STATE["power"] = None
    status_invalidate()
    return res


# ---------------------------------------------------------------- device pairing + sessions
_DEV_LOCK = threading.Lock()
PENDING: dict[str, dict] = {}
PAIR_TTL = 600
PAIR_REQ: dict[str, list[float]] = {}


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def devices_load() -> dict:
    try:
        d = json.loads(DEVICE_STORE.read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("devices"), list):
            return d
    except Exception:
        pass
    return {"devices": []}


def devices_save(d: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = DEVICE_STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, DEVICE_STORE)


# Device key = secrets.token_urlsafe(32) = 43 characters; only a sha256 hash is stored. Shorter values are never valid.
DEVICE_KEY_LEN = 43


def device_by_token(token: str | None, ip: str) -> dict | None:
    if not token or len(token) < DEVICE_KEY_LEN or len(token) > 128:
        return None
    h = _sha(token)
    with _DEV_LOCK:
        d = devices_load()
        for dev in d["devices"]:
            if hmac.compare_digest(dev.get("hash", ""), h):
                now = time.time()
                if now - float(dev.get("last_seen_ts") or 0) > 600 or dev.get("last_ip") != ip:
                    dev["last_seen_ts"] = now
                    dev["last_seen"] = now_str()
                    dev["last_ip"] = ip
                    devices_save(d)
                return dev
    return None


def ua_label(ua: str) -> str:
    u = ua or ""
    os_ = ("iPhone" if "iPhone" in u else "iPad" if "iPad" in u else "Android" if "Android" in u else
           "Windows" if "Windows" in u else "Mac" if "Mac OS" in u else "Linux" if "Linux" in u else "Gerät")
    br = ("Edge" if "Edg/" in u else "Firefox" if "Firefox" in u else "Chrome" if "Chrome" in u else
          "Safari" if "Safari" in u else "Browser")
    return f"{os_} · {br}"


def pair_cleanup() -> None:
    now = time.time()
    for k in [k for k, v in PENDING.items() if now - v["created"] > PAIR_TTL]:
        PENDING.pop(k, None)


def pair_request(ip: str, ua: str, via: str = "") -> tuple[dict | None, str | None]:
    now = time.time()
    with _DEV_LOCK:
        pair_cleanup()
        hist = [t for t in PAIR_REQ.get(ip, []) if now - t < 3600]
        if len(hist) >= 10 or len(PENDING) >= 20 or sum(1 for v in PENDING.values() if v["ip"] == ip) >= 3:
            return None, None
        hist.append(now)
        PAIR_REQ[ip] = hist
        pid = secrets.token_hex(8)
        secret = secrets.token_urlsafe(32)
        code = f"{secrets.randbelow(1000000):06d}"
        PENDING[pid] = {"code": code, "ip": ip, "ua": (ua or "")[:200], "label": ua_label(ua), "created": now,
                        "secret": _sha(secret), "status": "pending", "token": None, "via": via}
    log_action(f"Geraete-Anfrage von {ip} ({ua_label(ua)}), Code {code}{' via QR' if via else ''}")
    return {"code": code}, f"{pid}.{secret}"


# one-time QR invites: valid 10 minutes, single use; scanning only creates a pending request,
# which must still be approved directly at the PC (/devices is localhost-only)
INVITE_TTL = 600
INVITES: dict[str, float] = {}       # sha256(token) -> created
_INVITE_CUR: dict = {"token": None, "created": 0.0}


def invite_current() -> tuple[str, int]:
    """Current invite token for the localhost /devices page (new one when expired/used)."""
    now = time.time()
    with _DEV_LOCK:
        for k in [k for k, v in INVITES.items() if now - v > INVITE_TTL]:
            INVITES.pop(k, None)
        tok = _INVITE_CUR["token"]
        if not tok or _sha(tok) not in INVITES:
            tok = secrets.token_urlsafe(16)
            INVITES[_sha(tok)] = now
            _INVITE_CUR.update(token=tok, created=now)
        left = int(INVITE_TTL - (now - INVITES[_sha(tok)]))
    return tok, max(0, left)


def invite_consume(tok: str) -> bool:
    if not tok or len(tok) > 64:
        return False
    h = _sha(tok)
    with _DEV_LOCK:
        created = INVITES.pop(h, None)
        if _INVITE_CUR["token"] and _sha(_INVITE_CUR["token"]) == h:
            _INVITE_CUR.update(token=None, created=0.0)
    return created is not None and time.time() - created <= INVITE_TTL


def pair_host() -> str:
    if PAIR_HOST:
        return PAIR_HOST
    for h in [str(x).lower() for x in CFG.get("allowed_hosts", [])]:
        if h not in ("localhost", "127.0.0.1", "::1"):
            return h
    return ""


def pair_lookup(cookie_val: str | None) -> tuple[str | None, dict | None]:
    if not cookie_val or "." not in cookie_val:
        return None, None
    pid, secret = cookie_val.split(".", 1)
    with _DEV_LOCK:
        pair_cleanup()
        p = PENDING.get(pid)
        if p and hmac.compare_digest(p["secret"], _sha(secret)):
            return pid, p
    return None, None


def pair_approve(pid: str, label: str, role: str = "") -> bool:
    if role not in ROLES:
        return False
    with _DEV_LOCK:
        pair_cleanup()
        p = PENDING.get(pid)
        if not p or p["status"] != "pending":
            return False
        token = secrets.token_urlsafe(32)
        d = devices_load()
        # strip CR/LF from the admin-typed label so it cannot forge log lines
        safe_label = (label or "").replace("\r", " ").replace("\n", " ")
        dev = {"id": secrets.token_hex(6), "label": (safe_label.strip() or p["label"])[:60], "hash": _sha(token),
               "created": now_str(), "created_ip": p["ip"], "last_seen": "", "last_seen_ts": 0, "last_ip": p["ip"],
               "role": role}
        d["devices"].append(dev)
        devices_save(d)
        p["status"] = "approved"
        p["token"] = token
    log_action(f"Geraet freigegeben: {dev['label']} ({p['ip']}), Rolle {dev['role']}")
    return True


def pair_reject(pid: str) -> None:
    with _DEV_LOCK:
        p = PENDING.get(pid)
        if p:
            p["status"] = "rejected"
            p["token"] = None
    log_action("Geraete-Anfrage abgelehnt")


ROLES = ("admin", "family")
# actions a family device may run when family_can_start_models is on (never stop/shutdown/restart)
FAMILY_MODEL_ACTIONS = {"basalt_start", "strata_start", "model_start", "engine_load"}


def device_role(dev: dict | None) -> str:
    """Devices without a role (paired before v0.2.0) get the least-privilege role."""
    r = (dev or {}).get("role") or "family"
    return r if r in ROLES else "family"


def ctx_role(ctx: dict) -> str:
    return "admin" if ctx["local"] else device_role(ctx.get("device"))


def _device_context_valid_locked(ctx: dict) -> bool:
    """Check the device snapshot again while _DEV_LOCK is held.

    A request can pass the gate just before a role change or revoke.  Registration
    must not resurrect that request with the old role or with a revoked device.
    """
    if ctx["local"]:
        return True
    old = ctx.get("device") or {}
    current = next((d for d in devices_load()["devices"] if d.get("id") == old.get("id")), None)
    if current is None or device_role(current) != device_role(old):
        return False
    # Admin devices always have chat.  For family devices a changed permission
    # also invalidates a request that was in flight during the gate check.
    return device_role(current) == "admin" or bool(current.get("chat")) == bool(old.get("chat"))


def role_allows(role: str, what: str) -> bool:
    """Server-side permission check. what = action name, "speedtest" or "backup"."""
    if role == "admin":
        return True
    if what == "speedtest":
        return FAMILY_CAN_SPEEDTEST
    return FAMILY_CAN_START_MODELS and what in FAMILY_MODEL_ACTIONS


def action_body_for_role(name: str, body: dict, role: str) -> dict:
    """28.12.: a family device may start models but must never rewrite config files: drop
    config_apply and mark the config as decided, so the start runs without config changes
    and without the config dialog. Admin bodies pass through untouched."""
    if role == "admin" or name not in FAMILY_MODEL_ACTIONS:
        return body
    body = dict(body)
    body.pop("config_apply", None)
    body["config_decided"] = 1
    return body


def device_set_role(dev_id: str, role: str) -> bool:
    if role not in ROLES:
        return False
    response = None
    # The same lock order as chat registration: device lock, then run lock.
    # A role change invalidates both an already running run and an in-flight
    # request that has not registered its run yet.
    with _DEV_LOCK, CHAT_RUN_LOCK:
        d = devices_load()
        hit = [x for x in d["devices"] if x.get("id") == dev_id]
        if not hit:
            return False
        changed = hit[0].get("role") != role
        hit[0]["role"] = role
        devices_save(d)
        if changed:
            response = _chat_stop_device_run_locked(dev_id)
    _chat_close_run_response(response)
    log_action(f"Geraete-Rolle geaendert: {hit[0].get('label')} -> {role}")
    return True


def device_set_chat(dev_id: str, allowed: bool) -> bool:
    """Per-device chat permission for family devices (field 'chat', default off).
    Admin devices always have chat, the flag only matters for family."""
    with _DEV_LOCK:
        d = devices_load()
        hit = [x for x in d["devices"] if x.get("id") == dev_id]
        if not hit:
            return False
        hit[0]["chat"] = bool(allowed)
        devices_save(d)
    log_action(f"Chat-Freigabe {hit[0].get('label') or dev_id}: {'an' if allowed else 'aus'}")
    return True


def device_revoke(dev_id: str) -> bool:
    response = None
    with _DEV_LOCK, CHAT_RUN_LOCK:
        d = devices_load()
        before = len(d["devices"])
        gone = [x for x in d["devices"] if x.get("id") == dev_id]
        d["devices"] = [x for x in d["devices"] if x.get("id") != dev_id]
        if len(d["devices"]) == before:
            return False
        devices_save(d)
        response = _chat_stop_device_run_locked(dev_id)
    _chat_close_run_response(response)
    with LOCK:
        for k in [k for k, s in SESSIONS.items() if s.get("device") == dev_id]:
            SESSIONS.pop(k, None)
    log_action(f"Geraet gesperrt: {gone[0].get('label') if gone else dev_id}")
    return True


def login_locked(ip: str, local: bool) -> int:
    """Seconds until login is allowed again (0 = allowed)."""
    now = time.time()
    with LOCK:
        fails = [t for t in FAILS.get(ip, []) if now - t < 900]
        FAILS[ip] = fails
        GLOBAL_FAILS[:] = [t for t in GLOBAL_FAILS if now - t < 900]
        if len(fails) >= 5:
            return int(900 - (now - fails[-5])) + 1
        if not local and len(GLOBAL_FAILS) >= 30:
            return int(900 - (now - GLOBAL_FAILS[-30])) + 1
    return 0


def login_fail(ip: str, local: bool) -> None:
    with LOCK:
        FAILS.setdefault(ip, []).append(time.time())
        if not local:
            GLOBAL_FAILS.append(time.time())


def session_new(local: bool, device: str | None) -> tuple[str, dict]:
    token = secrets.token_urlsafe(32)
    s = {"exp": time.time() + SESSION_TTL, "csrf": secrets.token_urlsafe(24), "local": local, "device": device}
    with LOCK:
        now = time.time()
        for k in [k for k, v in SESSIONS.items() if v["exp"] < now]:
            SESSIONS.pop(k, None)
        SESSIONS[token] = s
    return token, s


# ---------------------------------------------------------------- actions
def set_last(text: str) -> None:
    LAST_ACTION["text"] = text
    LAST_ACTION["at"] = now_str()
    log_action(text)


def wait_port(port: int, want_up: bool, timeout: int) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if (port in listeners()) == want_up:
            return True
        time.sleep(1)
    return (port in listeners()) == want_up


BASALT_EXTERNAL_MSG = "Basalt läuft außerhalb von locAIdash"


def _is_own_basalt(p: dict) -> bool:
    """True when the process exe lies inside basalt_root. An unreadable path counts as foreign,
    so locAIdash never stops a process it cannot attribute to its own install."""
    exe = str(p.get("ExecutablePath") or "")
    if not exe:
        return False
    norm = lambda x: os.path.normcase(os.path.realpath(x))
    return norm(exe).startswith(norm(str(BASALT_ROOT)).rstrip(os.sep) + os.sep)


def basalt_external(procs: list[dict]) -> bool:
    return any(str(p.get("Name", "")).lower() == "basalt.exe" and not _is_own_basalt(p) for p in procs)


def stop_basalt_tree() -> str:
    """Stop only the basalt.exe processes of basalt_root (e.g. not the one of Basalt Desktop)."""
    procs = processes()
    by_pid = {int(p["ProcessId"]): p for p in procs if p.get("ProcessId") is not None}
    basalt_pids = {pid for pid, p in by_pid.items()
                   if str(p.get("Name", "")).lower() == "basalt.exe" and _is_own_basalt(p)}
    external = basalt_external(procs)
    if not basalt_pids:
        return f"{BASALT_EXTERNAL_MSG}. Es wurde nichts beendet." if external else "Basalt laeuft nicht."
    # obersten Basalt-Prozess finden (dessen Eltern kein Basalt-Baumteil ist)
    def in_tree(pid):
        seen = 0
        while pid in by_pid and seen < 20:
            if pid in basalt_pids:
                return True
            pid = int(by_pid[pid].get("ParentProcessId") or 0)
            seen += 1
        return False
    roots = []
    for pid in basalt_pids:
        parent = int(by_pid[pid].get("ParentProcessId") or 0)
        if not in_tree(parent) or parent == pid:
            roots.append(pid)
    msgs = []
    for r in roots or list(basalt_pids):
        code, out = run(["taskkill.exe", "/PID", str(r), "/T", "/F"], timeout=30)
        msgs.append(f"PID {r}: {'beendet' if code == 0 else 'Fehler ' + str(code)}")
    done = "Basalt gestoppt (" + ", ".join(msgs) + ")."
    if external:   # the other server may keep the Basalt port, so do not wait for it
        return f"{done} {BASALT_EXTERNAL_MSG} weiter."
    wait_port(PORTS["basalt"], False, 20)
    return done


BASALT_LAST_LOG = ["basalt-start.log"]


def start_basalt_server(model_path: str, config_path: str | None = None, extra_flags: list[str] | None = None) -> subprocess.Popen:
    env = dict(os.environ)
    # Windows names the variable "Path": update that key (a second "PATH" key makes the process
    # block ambiguous and basalt.exe then misses its CUDA DLLs and dies without any output)
    key = next((k for k in env if k.upper() == "PATH"), "Path")
    env[key] = str(BASALT_CUDA) + ";" + env.get(key, "")
    # Basalt 0.6.x refuses --model together with --config ("--model is not supported when using a config
    # file"): the model comes from the config, whose first entry the model helper has just set.
    args = [str(BASALT_BIN), "serve", "--host", "127.0.0.1", "--port", str(PORTS["basalt"])]
    cfg_file = Path(config_path) if config_path else BASALT_CONFIG
    args += ["--config", str(cfg_file)] if cfg_file.exists() else ["--model", model_path]
    for f in (extra_flags or []):
        if f:
            args.append(str(f))
    if BASALT_KEY.exists():
        args += ["--api-key-file", str(BASALT_KEY)]
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    BASALT_LAST_LOG[0] = f"basalt-start-{stamp}.log"
    return spawn_watched(args, str(BASALT_ROOT), LOG_DIR / BASALT_LAST_LOG[0], env=env)


def act_basalt(kind: str, model_file: str | None, config_changes: dict | None = None) -> dict:
    holders = gpu_holders()
    if kind == "stop":
        msg = stop_basalt_tree()
        return {"ok": not msg.startswith(BASALT_EXTERNAL_MSG), "message": msg}
    busy = _update_busy_message()   # 29.12.: kein Start/Wechsel, solange ein Update laeuft
    if busy:
        return {"ok": False, "message": busy}
    if not model_file:
        return {"ok": False, "message": "Kein Modell ausgewaehlt."}
    names = {p.name for p in BASALT_MODELS.glob("*.basalt")}
    if model_file not in names:
        return {"ok": False, "message": "Unbekanntes Modell."}
    blk = custom_block_message("basalt") if ENGINE_EXCLUSIVE else None
    if blk:
        return {"ok": False, "message": blk}
    if ENGINE_EXCLUSIVE and holders["strata_holds"]:
        who = ", ".join(holders["strata_procs"]) or "Port 18500"
        return {"ok": False, "message": f"Gesperrt: Strata laeuft ({who}). Basalt und Strata duerfen nicht gleichzeitig "
                                        "ein Modell halten (16 GB VRAM). Zuerst Strata stoppen."}
    if not BASALT_BIN.is_file():
        return {"ok": False, "message": f"Basalt: basalt.exe nicht gefunden: {BASALT_BIN}. basalt_root in config.json pruefen (siehe AGENTS.md)."}
    if not BASALT_HELPER.is_file():
        return {"ok": False, "message": f"Basalt: Hilfsskript basalt-model.py nicht gefunden: {BASALT_HELPER}. "
                                        "Es gehoert nicht zu locAIdash und muss im basalt_root liegen (siehe AGENTS.md)."}
    with engine_starting("basalt", model_file):   # 29.12.: alle Pruefungen oben laufen vorher
        return _basalt_start_checked(model_file, config_changes)


def _basalt_start_checked(model_file: str, config_changes: dict | None) -> dict:
    """29.12.: der echte Startteil (Auswahl, Config, Start, Warten), unveraendert aus
    act_basalt ausgelagert. Laeuft nur innerhalb von engine_starting(), damit alle
    Geraete den Start auf der Engine-Karte sehen."""
    code, sel, raw = basalt_helper("select", "--file", model_file, timeout=60)
    if code != 0 or not sel.get("ok"):
        return {"ok": False, "message": f"Modellauswahl fehlgeschlagen (Code {code})."}
    alias = sel.get("alias")
    model_path = sel.get("path")
    if sel.get("already_loaded") and not sel.get("need_start"):
        return {"ok": True, "message": f"Basalt laeuft bereits mit {alias}."}
    if sel.get("need_switch"):
        # 29.12. (Topse): kein Wechsel im laufenden Server mehr (404 bei anderer Config-Datei,
        # Basalt 0.12.0 laedt nach dem Entladen evtl. nichts mehr). Nie selbst stoppen.
        current = sel.get("loaded")
        if current:
            return {"ok": False, "message": f"Basalt laeuft noch mit {current}. Bitte zuerst stoppen, dann {alias} starten."}
        return {"ok": False, "message": "Basalt laeuft bereits, hat aber kein Modell geladen. Falls es gerade laedt, bitte "
                                        "warten, sonst zuerst stoppen und dann neu starten."}
    if config_changes:
        # 28.12.: apply only after every check (lock, binary, helper, select) and right before
        # the model really starts/loads - a cancelled or refused start must not change the config
        applied = apply_basalt_config_changes(model_file, config_changes)
        if not applied.get("ok"):
            return applied
    if ENGINE_EXCLUSIVE and gpu_holders()["strata_holds"]:
        return {"ok": False, "message": "Gesperrt: Strata laeuft inzwischen. Basalt nicht gestartet."}
    vram_before = gpu_used_mib()
    proc = start_basalt_server(model_path, sel.get("config"), sel.get("flags"))
    pid = proc.pid
    deadline = time.time() + 180
    ok = False
    while time.time() < deadline:
        if PORTS["basalt"] in listeners():
            ok = True
            break
        rc = proc.poll()
        if rc is not None:
            return _owui_fail(f"Basalt-Start abgebrochen: basalt.exe endete nach wenigen Sekunden mit Code {rc}.", LOG_DIR / BASALT_LAST_LOG[0])
        time.sleep(1.0)
    if ok:
        code, w, raw = basalt_helper("wait", "--alias", alias, "--timeout", "240", timeout=300)
        if code == 0 and w.get("ok") is True:
            basalt_vram_remember(model_file, vram_before, gpu_used_mib())
            engine_load_record("basalt", alias or model_file)   # 31.12. (2a): nur bei echtem Erfolg
            return {"ok": True, "message": f"Basalt gestartet, Modell {alias} geladen (PID {pid})."}
        return {"ok": False, "message": "Basalt: Modell wurde nicht geladen. Der Startversuch wurde beendet."}
    return {"ok": False, "message": f"Basalt lauscht nach 180 s nicht auf Port {PORTS['basalt']} (PID {pid}). Log in {LOG_DIR} pruefen."}


# ---------------------------------------------------------------- model picker (read-only listing)


_BASALT_PACK_HDR = struct.Struct("<8sIIQBB6s32s")       # magic, version, n sections, file bytes, part, extra, pad, pack id
_BASALT_PACK_SEC = struct.Struct("<64sQQ32sB15s")       # name, offset, bytes, sha256, part, padding
_BASALT_PACK_MAX_META = 64 * 2**20
_BASALT_PACK_CACHE: dict[tuple[str, int, int], dict] = {}   # (path, mtime_ns, size) -> parts, failures cached too
_BASALT_PACK_LOCK = threading.Lock()


def _basalt_pack_parts(path) -> dict:
    """Bytes of the .basalt parts that the GPU does not load with certain settings:
    the drafter tensors ("dflash.*") with spec 0 and the vision tower ("v.*") with
    vision off. Read-only (header + meta section only), never raises; on any problem
    it returns zeros, so the estimate falls back to the whole file size."""
    empty = {"dflash": 0, "vision": 0, "arch": ""}
    try:
        size = os.path.getsize(path)
        key = (str(path), os.stat(path).st_mtime_ns, size)
    except OSError:
        return empty
    with _BASALT_PACK_LOCK:
        cached = _BASALT_PACK_CACHE.get(key)
    if cached is not None:
        return dict(cached)
    res = empty
    try:
        with open(path, "rb") as f:
            hdr = f.read(64)
            if len(hdr) < 64:
                raise ValueError("short header")
            magic, version, n, _file_bytes, _part, extra_parts, _pad, _pack_id = _BASALT_PACK_HDR.unpack(hdr)
            if magic != b"BASALTMF" or version not in (2, 3) or extra_parts or n > 511:
                raise ValueError("bad pack header")
            table = f.read(128 * n)
            if len(table) < 128 * n:
                raise ValueError("short section table")
            meta, mmproj = None, 0
            for i in range(n):
                name, off, nbytes, _sha, _m_part, _m_pad = _BASALT_PACK_SEC.unpack_from(table, 128 * i)
                name = name.rstrip(b"\0")
                if name == b"meta" and meta is None:
                    meta = (off, nbytes)
                elif name == b"vision/mmproj":      # some packs (Qwen4) keep the tower in its own section
                    mmproj = nbytes
            if meta is None:
                raise ValueError("no meta section")
            meta_off, meta_len = meta
            if meta_len > _BASALT_PACK_MAX_META or meta_off < 64 or meta_off + meta_len > size:
                raise ValueError("meta section outside the file")
            f.seek(meta_off)
            raw = f.read(meta_len)
            if len(raw) < meta_len:
                raise ValueError("short meta section")
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("meta is not an object")
        arch = data.get("arch")
        if arch is not None and not isinstance(arch, str):
            raise ValueError("bad arch")
        tensors = data.get("tensors")
        if not isinstance(tensors, dict):
            raise ValueError("bad tensors")
        dflash = vision = 0
        for tname, tinfo in tensors.items():
            if not isinstance(tname, str) or not isinstance(tinfo, dict):
                raise ValueError("bad tensor entry")
            if "bytes" not in tinfo:
                continue
            b = tinfo["bytes"]
            if isinstance(b, bool) or not isinstance(b, int) or b < 0:
                raise ValueError("bad tensor size")
            if tname.startswith("dflash."):
                dflash += b
            elif tname.startswith("v."):
                vision += b
        vision = vision or mmproj
        if dflash + vision > size:
            raise ValueError("part sizes larger than the file")
        res = {"dflash": dflash, "vision": vision, "arch": arch or ""}
    except Exception:
        res = empty
    with _BASALT_PACK_LOCK:
        for k in [k for k in _BASALT_PACK_CACHE if k[0] == key[0]]:
            del _BASALT_PACK_CACHE[k]
        _BASALT_PACK_CACHE[key] = res
    return dict(res)


def _basalt_unused_bytes(name: str) -> int:
    """Bytes inside name.basalt that the saved config keeps off the GPU: the drafter
    with spec 0 (a missing spec means the engine default, which loads it) and the
    vision tower with vision off, or vision dynamic on a glimmer arch (Basalt
    documents the tower in host RAM for that model only). Without a config entry or
    without a matching setting the file is not read at all. Never raises."""
    try:
        if not name.endswith(".basalt") or "/" in name or "\\" in name:
            return 0
        _, entry = basalt_config_entry(name)     # (config file, entry) - not the model file
        if not isinstance(entry, dict):
            return 0
        spec = entry.get("spec")
        spec_zero = isinstance(spec, int) and not isinstance(spec, bool) and spec == 0
        vision = entry.get("vision")
        vision_off = vision == "off"
        vision_dynamic = vision == "dynamic"
        if not (spec_zero or vision_off or vision_dynamic):
            return 0
        parts = _basalt_pack_parts(BASALT_MODELS / name)
        total = parts["dflash"] if spec_zero else 0
        if vision_off or (vision_dynamic and "glimmer" in parts["arch"].lower()):
            total += parts["vision"]
        return total
    except Exception:
        return 0


def _basalt_vision_parts(model_file: str) -> str:
    """Does the model file carry the vision tower? "images" (v.* bytes present), "none"
    (readable pack, arch known, no v.* bytes) or "unknown" (unreadable file, not a plain
    *.basalt name). Same name rule as _basalt_unused_bytes; never raises."""
    try:
        name = str(model_file)
        if not name.endswith(".basalt") or "/" in name or "\\" in name:
            return "unknown"
        parts = _basalt_pack_parts(BASALT_MODELS / name)
        if parts["vision"] > 0:
            return "images"
        return "none" if parts["arch"] else "unknown"
    except Exception:
        return "unknown"


def vram_estimate(name: str, size_bytes: int) -> tuple[int, str]:
    if name in VRAM_ESTIMATES:
        return VRAM_ESTIMATES[name], "config"
    if size_bytes > 0 and name.endswith(".basalt") and "/" not in name and "\\" not in name:
        # parts the settings keep off the GPU (drafter/vision) are not counted (29.12.)
        size_bytes = max(0, size_bytes - _basalt_unused_bytes(name))
    return int(size_bytes / 2**20) + VRAM_OVERHEAD_MIB, "size"


def engine_vram_mib() -> dict:
    """VRAM per engine from nvidia-smi compute apps (read-only). WDDM drivers often report N/A -> None."""
    code, out = run(["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory",
                     "--format=csv,noheader,nounits"], timeout=10)
    res = {"basalt": None, "strata": None}
    if code != 0:
        return res
    for line in out.strip().splitlines():
        parts = [x.strip() for x in line.split(",")]
        if len(parts) < 3:
            continue
        name = parts[1].replace("\\", "/").split("/")[-1].lower()
        try:
            mib = int(float(parts[2]))
        except ValueError:
            continue
        key = "basalt" if name.startswith("basalt") else "strata" if name.startswith("strata") else None
        if key:
            res[key] = (res[key] or 0) + mib
    return res


def basalt_config_entry(model_file: str) -> tuple[Path | None, dict | None]:
    """The Basalt config file + entry for a model file (matched by file name), or (None, None).
    When several configs list the model, the file the start script uses wins (_basalt_config_pref)."""
    for cfg_file in _basalt_config_pref(model_file):
        try:
            cfg = json.loads(cfg_file.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        for e in cfg.get("models") or []:
            if str(e.get("model", "")).replace("\\", "/").split("/")[-1] == model_file:
                return cfg_file, e
    return None, None


def basalt_start_suggestions(model_file: str, est_mib: int, holders: dict | None = None) -> dict | None:
    """Risky-start suggestions (27.12.): when the VRAM estimate exceeds the available VRAM
    (free now, plus what an exclusive unload/switch frees - the same calculation as
    available_vram_mib(), 28.12.), propose the three safe levers only: vision off,
    max-context 32768, max-running 1. No claim that the new estimate fits - the KV
    bytes per token are not known here. holders: the gpu_holders() snapshot the calling
    request already took (act_model_start); None queries fresh."""
    g = (metrics().get("gpu") or {})
    total, used = g.get("total_mib"), g.get("used_mib")
    if not g.get("ok") or not total or used is None or not est_mib:
        return None
    free = total - used
    # 28.12.: identical to the UI number, so dialog and list agree on when levers are offered
    avail = available_vram_mib(free, gpu_holders() if holders is None else holders,
                               engine_vram_mib(), engines_models()) if ENGINE_EXCLUSIVE else free
    if avail is None:
        return None    # held Basalt VRAM unknown: no fit judgement -> no suggestions
    if est_mib <= avail:
        return None
    cfg_path, entry = basalt_config_entry(model_file)
    if not entry:
        return None
    sugg = []
    if entry.get("vision") not in (None, "off"):
        sugg.append({"key": "vision", "from": entry.get("vision"), "to": "off"})
    try:
        ctx = int(entry.get("max-context") or 0)
    except (TypeError, ValueError):
        ctx = 0
    if ctx > 32768:
        sugg.append({"key": "max-context", "from": ctx, "to": 32768})
    try:
        mr = int(entry.get("max-running") or 0)
    except (TypeError, ValueError):
        mr = 0
    if mr > 1:
        sugg.append({"key": "max-running", "from": mr, "to": 1})
    if not sugg:
        return None
    return {"est_mib": est_mib, "free_mib": free, "config": str(cfg_path), "suggestions": sugg}


def gpu_used_mib() -> int | None:
    """Used VRAM of the first GPU right now (uncached), or None."""
    code, out = run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], timeout=10)
    try:
        return int(float(out.strip().splitlines()[0])) if code == 0 else None
    except (ValueError, IndexError):
        return None


def basalt_vram_remember(model_file: str, before: int | None, after: int | None) -> None:
    """Keep what the last fresh start really took (total VRAM after minus before; WDDM drivers
    report no per-process value). Small or negative differences are noise and are ignored."""
    if before is None or after is None or after - before < 512:
        return
    try:
        d = _data_dict(BASALT_VRAM_FILE)
        d[model_file] = after - before
        _data_dict_write(BASALT_VRAM_FILE, d)
    except OSError:
        pass    # a display value only - never fail a successful start


def basalt_reset_values(model_file: str) -> list[dict]:
    """Levers that differ from the values saved before the first dashboard change."""
    orig = _data_dict(BASALT_ORIG_FILE).get(model_file)
    _, entry = basalt_config_entry(model_file)
    if not isinstance(orig, dict) or not entry:
        return []
    return [{"key": k, "current": entry.get(k), "original": orig[k]}
            for k in BASALT_LEVERS if k in orig and entry.get(k) != orig[k]]


def _basalt_write_entry(cfg_path: Path, model_file: str, change) -> Path:
    """Back up the config file, run change(entry) on the model entry and write atomically."""
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    dest = cfg_path.with_name(cfg_path.name + ".bak-" + datetime.now().strftime("%Y-%m-%d_%H%M%S"))
    if not dest.exists():
        shutil.copy2(cfg_path, dest)
    for e in cfg.get("models") or []:
        if str(e.get("model", "")).replace("\\", "/").split("/")[-1] == model_file:
            change(e)
    tmp = cfg_path.with_name(cfg_path.name + ".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, cfg_path)
    return dest


def act_basalt_reset(model_file: str) -> dict:
    """Write the original values of one model back (admin only: not a family action)."""
    changed = basalt_reset_values(str(model_file or ""))
    if not changed:
        return {"ok": False, "message": "Keine urspruenglichen Werte gespeichert."}
    cfg_path, _ = basalt_config_entry(model_file)
    if cfg_path is None:
        # 29.12.: die Config mit dem Modell ist weg (umbenannt/ geloescht) - keine AttributeError,
        # sondern eine normale Fehlermeldung; es wird nichts geschrieben.
        return {"ok": False, "message": "Die Basalt-Config fuer dieses Modell wurde nicht mehr gefunden. Es wurde nichts geaendert."}

    def restore(e):
        for c in changed:
            if c["original"] is None:
                e.pop(c["key"], None)
            else:
                e[c["key"]] = c["original"]

    try:
        _basalt_write_entry(cfg_path, model_file, restore)
    except OSError as ex:
        return {"ok": False, "message": f"Config konnte nicht geschrieben werden ({ex})."}
    return {"ok": True, "message": "Basalt: urspruengliche Werte wiederhergestellt. Sie gelten beim naechsten Start."}


def apply_basalt_config_changes(model_file: str, changes: dict) -> dict:
    """Apply only the whitelisted levers to one model entry, with a timestamped
    backup of the config file first. Unknown keys/values are rejected; nothing starts
    if the write fails. Skipped in dry_run."""
    if DRY_RUN:
        return {"ok": True, "dry_run": True, "changed": sorted(changes)}
    allowed = {"vision": ("off", "dynamic"), "max-context": None, "max-running": None,
               "reasoning-effort": None, "idle-unload": None}
    for k, v in changes.items():
        if k not in allowed:
            return {"ok": False, "message": f"Unbekannte Config-Aenderung: {k}"}
        if k == "vision" and v not in ("off", "dynamic"):
            return {"ok": False, "message": "Vision darf nur auf off oder dynamic gesetzt werden."}
        # 30.12.: dynamic only where the file carries the image part - refused before any write
        if k == "vision" and v == "dynamic" and _basalt_vision_parts(model_file) != "images":
            return {"ok": False, "message": "Vision dynamic braucht eine Modelldatei mit Bild-Teil."}
        if k == "reasoning-effort" and v not in basalt_effort_options(model_file):
            return {"ok": False, "message": "Unbekannte Stufe fuer das Nachdenken."}
        # 31.12.: "off" removes the key again; numbers must be whole and one of the four choices
        if k == "idle-unload" and v != "off" and not (type(v) is int and v in BASALT_IDLE_UNLOAD):
            return {"ok": False, "message": "idle-unload muss aus oder 900, 1800, 3600 oder 7200 sein."}
        # 28.12.: type(v) is int, not isinstance(v, int) - booleans must not pass as numbers
        if k in ("max-context", "max-running") and type(v) is not int:
            return {"ok": False, "message": f"{k} muss eine ganze Zahl sein."}
    if "max-context" in changes and not (1024 <= changes["max-context"] <= 262144):
        return {"ok": False, "message": "max-context ausserhalb 1024..262144."}
    if "max-running" in changes and not (1 <= changes["max-running"] <= 16):
        return {"ok": False, "message": "max-running ausserhalb 1..16."}
    cfg_path, entry = basalt_config_entry(model_file)
    if not cfg_path or not entry:
        return {"ok": False, "message": "Modell-Eintrag in keiner Basalt-Config gefunden."}
    try:
        store = _data_dict(BASALT_ORIG_FILE)
        orig = store.setdefault(model_file, {})
        for k in changes:
            orig.setdefault(k, entry.get(k))    # only the very first value counts
        _data_dict_write(BASALT_ORIG_FILE, store)    # before the config: no change without a way back

        def apply(e):
            for k, v in changes.items():
                if k == "idle-unload" and v == "off":
                    e.pop(k, None)    # "off" removes the key again
                else:
                    e[k] = v

        dest = _basalt_write_entry(cfg_path, model_file, apply)
    except OSError as ex:
        return {"ok": False, "message": f"Config konnte nicht geschrieben werden ({ex})."}
    return {"ok": True, "changed": sorted(changes), "backup": str(dest)}


def basalt_model_settings(model_file: str) -> list[dict]:
    """Model-specific settings point (27.12.): current Basalt entry values plus the safe
    levers only. kv/spec are shown for information, never applied here."""
    _, entry = basalt_config_entry(model_file)
    if not entry:
        return []
    out = []
    # 30.12.: vision is always a selection list (never a hidden checkbox): the model file
    # decides which choices are safe ("images" = the file carries the image part; an
    # unreadable file or a file without it never offers "dynamic"). The value may be a
    # string ("dynamic"/"cpu"/"off") or a GPU number - 0 is a number and means ON.
    parts = _basalt_vision_parts(model_file)
    vision = entry.get("vision")
    if parts == "images":
        row = {"key": "vision", "current": "not_set" if vision is None else vision,
               "to": None, "apply": True,
               "options": [v for v in ("dynamic", "off") if v != vision],
               "effect": "images_choice_basalt"}
        if vision is None:
            row["default"] = "off"          # Basalt's default when the key is missing
        out.append(row)
    elif not (vision is None or vision == "off"):   # on: only "off" is safe, never "dynamic"
        out.append({"key": "vision", "current": vision, "to": None, "apply": True,
                    "options": ["off"], "effect": "images_choice_basalt"})
    elif parts == "none":
        out.append({"key": "vision", "current": "off", "to": None, "apply": False,
                    "effect": "no_images"})
    else:                                        # unreadable file: info only
        out.append({"key": "vision", "current": "not_set" if vision is None else vision,
                    "to": None, "apply": False, "effect": "info_only"})
    try:
        ctx = int(entry.get("max-context") or 0)
    except (TypeError, ValueError):
        ctx = 0
    if ctx:
        out.append({"key": "max-context", "current": ctx, "to": 32768, "apply": True,
                    "options": [v for v in (32768, 65536, 131072) if v != ctx], "effect": "ctx_choice"})
    try:
        mr = int(entry.get("max-running") or 0)
    except (TypeError, ValueError):
        mr = 0
    if mr > 1:
        out.append({"key": "max-running", "current": mr, "to": 1, "apply": True,
                    "effect": "vram_down_parallel"})
    effort = entry.get("reasoning-effort")
    out.append({"key": "reasoning-effort", "current": effort or "not_set", "to": None, "apply": True,
                "options": [v for v in basalt_effort_options(model_file) if v != effort],
                "default": basalt_effort_default(model_file), "effect": "effort_choice"})
    # 31.12.: unload after idle time; a missing key is Basalt's off, so "off" is the current
    # value then and is not offered again. A value outside the four choices stays visible.
    idle = entry.get("idle-unload")
    idle_opts = (["off"] if idle is not None else []) + list(BASALT_IDLE_UNLOAD)
    out.append({"key": "idle-unload", "current": "off" if idle is None else idle, "to": None, "apply": True,
                "options": [v for v in idle_opts if v != idle], "effect": "idle_choice"})
    if entry.get("kv"):
        out.append({"key": "kv", "current": entry.get("kv"), "to": None, "apply": False,
                    "effect": "info_only"})
    if entry.get("spec") is not None:
        out.append({"key": "spec", "current": entry.get("spec"), "to": None, "apply": False,
                    "effect": "info_only"})
    return out


def _strata_norm(s) -> str:
    """Name normalization shared by the Strata readers: trim, lower, underscore -> dash."""
    return str(s or "").strip().lower().replace("_", "-")


def strata_running_id(served, entries) -> str | None:
    """The id of the entry whose model Strata serves right now, or None when zero or several
    entries match (never guess). Served names come from the API (for example
    "qwen4-35b-a3b-ud-q6_k_xl"); the match rules mirror _strata_launch_file_values: the full
    name, the family-less "qwen" prefix, or the normalised entry id. An empty served name or
    an entry without family/model never matches and never raises."""
    sv = _strata_norm(served)
    if not sv:
        return None
    hit = None
    for e in entries or []:
        fam, mod = _strata_norm(e.get("family")), _strata_norm(e.get("model"))
        if not fam or not mod:
            continue                        # incomplete entry: never match, never raise
        if (sv == fam + "-" + mod or sv == _strata_norm(e.get("id"))
                or (fam == "qwen" and sv.startswith("qwen3.8-") and sv.endswith("-" + mod))):
            if hit is not None:
                return None                 # several matches: no safe answer
            hit = e.get("id")
    return hit


# 29.12.: thinking level for one Strata start (strata launch --effort, default high). Per the
# help text only these families offer a choice; low and xhigh work only where the template
# supports them, other families (e.g. qwen / Qwen3.8) get no entry at all.
STRATA_EFFORTS = ("off", "low", "high", "xhigh")


def strata_effort_options(entry: dict) -> tuple:
    """The --effort levels offered for one Strata model entry: STRATA_EFFORTS for the families
    that support the flag (Qwen4, Hy4.1-Flash, NemoChonk, Muse Glimmer), () for everyone else."""
    fam = _strata_norm(entry.get("family"))
    return STRATA_EFFORTS if fam.startswith(("qwen4", "hy4", "nemochonk", "glimmer", "muse-glimmer")) else ()


def _strata_json_newest(directory, pattern: str, accept=None):
    """Yield (path, json) for the readable dict files in `directory` matching `pattern`,
    newest first. Shared listing/sort/read logic of the Strata readers; each caller keeps
    its own match rule and stops at the first hit (the newest match is enough). accept(path),
    when given, runs before the file is read (e.g. to skip .choices.json without reading it)."""
    try:
        files = sorted(directory.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
    except Exception:
        return
    for path in files:
        if accept is not None and not accept(path):
            continue
        try:
            j = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        if isinstance(j, dict):
            yield path, j


def _strata_install_match(entry: dict) -> dict | None:
    """The newest Strata install file (Strata\\install\\strata-*.json) whose model_name matches
    the entry's model/family, or None. Shared by the value and the artifact readers below."""
    fam, mod = _strata_norm(entry.get("family")), _strata_norm(entry.get("model"))
    if not mod:
        return None
    for _, j in _strata_json_newest(STRATA_LOG_DIR, "strata-*.json"):
        name = _strata_norm(j.get("model_name") or j.get("model") or "")
        file_fam = _strata_norm(j.get("family") or "")
        if not (name == mod or name.endswith("-" + mod)):
            continue
        if fam and not (name.startswith(fam) or file_fam == fam):
            continue
        return j   # newest matching model file is enough
    return None


def _strata_model_file_values(entry: dict) -> dict:
    """Configured values from the Strata model file (Strata\\install\\strata-*.json).

    Only values actually present in the file are returned. The file is matched by
    family and model name; an unrelated file with a similar size name is skipped.
    """
    j = _strata_install_match(entry)
    if not j:
        return {}
    found = {}
    args = j.get("args") or []
    for i, a in enumerate(args):
        if i + 1 >= len(args):
            if a == "--vision":
                found.setdefault("vision", "on")
            continue
        v = str(args[i + 1])
        if a in ("--ctx", "--max-context"):
            found.setdefault("context", v)
        elif a == "--kv":
            found.setdefault("kv", v.lower())
        elif a == "--parallel":
            found.setdefault("parallel", v)
        elif a == "--vision-mode":
            found.setdefault("vision", v.lower())
        elif a == "--vision":
            found.setdefault("vision", "on")
        elif a == "--mtp":
            lv = v.strip().lower()
            found.setdefault("mtp", "off" if lv in ("off", "false", "0") else "on")
    if "mtp" not in found:
        if j.get("qwen4_mtp"):
            found["mtp"] = "on"
        elif j.get("qwen4_mtp") is False:
            found["mtp"] = "off"
    ev = j.get("effort")    # 29.12.: top-level "effort", lower case; null/unknown stay out
    if isinstance(ev, str) and ev.strip().lower() in STRATA_EFFORTS:
        found.setdefault("effort", ev.strip().lower())
    return found


def _strata_model_artifact(entry: dict) -> tuple[str | None, str | None]:
    """(path, kind) of the model artifact the matching Strata install file launches: 'file' for
    --model <path>, 'pack' for --pack <dir>; (None, None) when not found. Only a single file can be
    sized; a pack has no one file to measure."""
    j = _strata_install_match(entry)
    if not j:
        return None, None
    for field in ("args", "args_written"):
        arr = j.get(field)
        if not isinstance(arr, list):
            continue
        for i, a in enumerate(arr):
            if a in ("--model", "--pack") and i + 1 < len(arr):
                return str(arr[i + 1]), ("file" if a == "--model" else "pack")
    return None, None


def _strata_model_est(entry: dict) -> tuple[int | None, str | None]:
    """VRAM estimate for a Strata model (27.12. hybrid decision):
    1. explicit config override (strata_models[].est_mib)         -> source 'config'
    2. single-file model (--model <file>) -> file size + overhead -> source 'size'
    3. pack model (--pack) or unresolvable   -> (None, None): no reliable signal, so the
       dashboard stays neutral instead of guessing (Strata offloads MoE experts to RAM)."""
    cfg = entry.get("est_mib")
    if cfg:
        return int(cfg), "config"
    path, kind = _strata_model_artifact(entry)
    if kind == "file" and path:
        try:
            size = Path(path).stat().st_size
        except OSError:
            return None, None
        if size:
            return int(size / 2**20) + VRAM_OVERHEAD_MIB, "size"
    return None, None


def _strata_launch_file_values(entry: dict) -> dict:
    """Values from the newest real launch file (Strata\\launch, not .choices.json).

    Strata rebuilds these files at every launch, so their existence proves that the
    model ran before with the recorded args.
    """
    fam, mod = _strata_norm(entry.get("family")), _strata_norm(entry.get("model"))
    if not fam or not mod:
        return {}
    found = {}
    for path, j in _strata_json_newest(STRATA_LAUNCH, "*.json",
                                       accept=lambda p: not p.name.endswith(".choices.json")):
        mn = _strata_norm(j.get("model_name"))
        file_fam = _strata_norm(j.get("family"))
        if file_fam:
            if file_fam != fam:
                continue
        elif mn != fam + "-" + mod and not (fam == "qwen" and mn.startswith("qwen3.8-")):
            continue    # Qwen files name no family: only the full model name counts (29.12.)
        if not (mn.endswith("-" + mod) or mn == mod or _strata_norm(j.get("model")) == mod):
            continue
        args = j.get("args") or []
        for i, a in enumerate(args[:-1]):
            if a == "--ctx":
                found.setdefault("context", args[i + 1])
            elif a == "--parallel":
                found.setdefault("parallel", args[i + 1])
            elif a == "--kv":
                found.setdefault("kv", str(args[i + 1]).lower())
            elif a == "--vision-mode":
                found.setdefault("vision", str(args[i + 1]).lower())
        if "mtp" in j:
            found.setdefault("mtp", "on" if j.get("mtp") else "off")
        ev = j.get("effort")    # 29.12.: top-level "effort", lower case; null/unknown stay out
        if isinstance(ev, str) and ev.strip().lower() in STRATA_EFFORTS:
            found.setdefault("effort", ev.strip().lower())
        break  # newest real launch file for this model is enough
    return found


def _strata_launch_values(entry: dict, launch_files: dict | None = None) -> dict:
    """Shown values for this model (read-only).

    Precedence: newest real launch file, then the configured model file
    (Strata\\install\\strata-*.json), then the saved choices. Only values actually
    written are returned; a missing value stays 'not set'. The start script does
    not persist flags by itself. launch_files: the _strata_launch_file_values(entry)
    result the caller already has (models_payload reuses it for "ran before"); it is
    copied here and never mutated.
    """
    found = dict(launch_files) if launch_files is not None else _strata_launch_file_values(entry)
    for k, v in _strata_model_file_values(entry).items():   # configured model file
        found.setdefault(k, v)

    fam, mod = _strata_norm(entry.get("family")), _strata_norm(entry.get("model"))
    if not fam or not mod:
        return found
    for _, j in _strata_json_newest(STRATA_LAUNCH, "*.choices.json"):   # saved choices only fill gaps
        if _strata_norm(j.get("family")) != fam or _strata_norm(j.get("model")) != mod:
            continue
        if j.get("context"):
            found.setdefault("context", j["context"])
        if j.get("vision") and "vision" not in found:
            found["vision"] = str(j["vision"]).lower()
    return found


def _ctx_label(v) -> str:
    try:
        n = int(v)
    except (TypeError, ValueError):
        return str(v or "").strip()
    return {32768: "32k", 65536: "64k", 131072: "128k", 262144: "256k"}.get(n, str(n))


def strata_model_settings(entry: dict, launch: dict | None = None) -> list[dict]:
    """Model-specific settings point for Strata (27.12.): launch flags for this start only.
    Current values come from the last launch/configured values when present, else from
    the configured context, else 'not set' - no assumed defaults are shown."""
    if launch is None:
        launch = _strata_launch_values(entry)
    out = []
    ctx = launch.get("context") or entry.get("context") or ""
    ctx_label = _ctx_label(ctx) if ctx else ""
    # Flags apply to one start only, so the last used value stays in the lists: without it a
    # remembered choice would silently be dropped at the next start (29.12.).
    choices = ["32k", "64k", "128k"]
    out.append({"key": "context", "current": ctx_label or "not_set",
                "to": next(v for v in choices if v != ctx_label), "apply": True,
                "options": choices, "last": bool(launch.get("context")), "effect": "ctx_choice"})
    # 30.12.: vision/parallel/kv/mtp are always selection lists like reasoning-effort.
    # "last": True marks a current value that came from the launch values (not the
    # configured context), so the UI can show it as "last: off".
    vision = launch.get("vision") or ""
    out.append({"key": "vision", "current": vision or "not_set", "to": None, "apply": True,
                "options": ["on", "off"], "last": bool(vision), "effect": "images_choice"})
    try:
        par = int(launch.get("parallel") or 0)
    except (TypeError, ValueError):
        par = 0
    out.append({"key": "parallel", "current": par if par > 0 else "not_set", "to": None, "apply": True,
                "options": [1, 2, 3, 4], "last": par > 0, "effect": "parallel_choice"})
    kv = str(launch.get("kv") or "").lower()
    out.append({"key": "kv", "current": kv or "not_set", "to": None, "apply": True,
                "options": ["int8", "q4_0"], "last": bool(kv), "effect": "kv_choice"})
    mtp = launch.get("mtp") or ""
    out.append({"key": "mtp", "current": mtp or "not_set", "to": None, "apply": True,
                "options": ["on", "off"], "last": bool(mtp), "effect": "mtp_choice"})
    options = strata_effort_options(entry)    # 29.12.: last, and only for families that support it
    if options:
        effort = launch.get("effort") or ""
        out.append({"key": "reasoning-effort", "current": effort or "not_set", "to": None, "apply": True,
                    "options": list(options), "default": "high", "last": bool(effort),
                    "effect": "effort_choice"})
    return out


def strata_settings_for(entry: dict, launch: dict | None = None) -> list[dict]:
    """strata_model_settings for the payload. Without a configured start script (STRATA_START)
    the levers would be silently ignored at start (28.12.), so they are shown info-only."""
    out = strata_model_settings(entry, launch)
    if STRATA_START is None:
        out = [dict(s, apply=False) for s in out]
    return out


def available_vram_mib(free_mib: int | None, holders: dict, per_engine: dict,
                       engines: list[dict] | None = None) -> int | None:
    """VRAM available to Basalt after the exclusive unload of other engines.

    Only known VRAM values are added. If another engine holds a model but its VRAM
    is unknown, the current free value is kept instead of guessing. Basalt is the
    target: switching frees the held Basalt model too, so its VRAM counts as well
    (28.12.); if that amount is unknown the fit cannot be judged -> None (no red).
    """
    if free_mib is None or not ENGINE_EXCLUSIVE:
        return free_mib
    released = 0
    if holders.get("basalt_holds"):
        if per_engine.get("basalt") is None:
            return None
        released += per_engine["basalt"]
    if holders.get("strata_holds") and per_engine.get("strata") is not None:
        released += per_engine["strata"]
    for engine in engines or []:
        if engine.get("loaded") and engine.get("vram_mib") is not None:
            released += engine["vram_mib"]
    return free_mib + released


def basalt_recommendation(models: list[dict], free_mib: int | None, history: list[dict] | None = None,
                          available_mib: int | None = None, held_model: str | None = None) -> dict | None:
    """Read-only pick: the largest Basalt model whose VRAM estimate fits the available VRAM.
    Returns None without a usable GPU reading or without models; fits=False when none fits.
    tok_s is the latest measured value for that model, if any. held_model is the model Basalt
    currently holds (if any), so the UI can explain why little memory is free."""
    available = free_mib if available_mib is None else available_mib
    if not available or not models:
        return None
    fits = [m for m in models if m.get("est_mib") and m["est_mib"] <= available]
    if not fits:
        return {"fits": False, "free_mib": free_mib, "available_mib": available, "held_model": held_model,
                "file": None, "alias": None, "est_mib": None, "tok_s": None}
    best = max(fits, key=lambda m: m["est_mib"])
    tok_s = None
    for entry in reversed(history or []):
        if entry.get("model") in (best.get("alias"), best.get("file")) and entry.get("tok_s") is not None:
            tok_s = entry["tok_s"]
            break
    return {"fits": True, "free_mib": free_mib, "available_mib": available, "held_model": held_model,
            "file": best.get("file"), "alias": best.get("alias"),
            "est_mib": best.get("est_mib"), "tok_s": tok_s}


def models_payload() -> dict:
    g = metrics().get("gpu") or {}
    holders = gpu_holders()
    total, used = g.get("total_mib"), g.get("used_mib")
    per = engine_vram_mib()
    sv_b = {}
    try:
        code, body = http_get(f"http://127.0.0.1:{PORTS['basalt']}/health", timeout=3)
        sv_b = json.loads(body) if code == 200 else {}
    except Exception:
        sv_b = {}
    loaded = sv_b.get("model") if sv_b.get("loaded") else None
    ran = set(basalt_ran_models())
    basalt = []
    for m in basalt_models_cached():
        try:
            size = (BASALT_MODELS / m["file"]).stat().st_size
        except OSError:
            size = 0
        est, src = vram_estimate(m["file"], size)
        is_loaded = bool(loaded and loaded == m["alias"])
        if is_loaded:                       # seen loaded -> remember it as "ran before"
            basalt_ran_add(m["file"])
            ran.add(m["file"])
        basalt.append({"file": m["file"], "alias": m["alias"], "size_gib": round(size / 2**30, 1),
                       "measured_mib": _data_dict(BASALT_VRAM_FILE).get(m["file"]),
                       "reset": basalt_reset_values(m["file"]),
                       "est_mib": est, "est_source": src, "loaded": is_loaded,
                       "ran_before": m["file"] in ran,
                       "settings": basalt_model_settings(m["file"])})
    st = strata_model()
    free_mib = (total - used) if g.get("ok") and total is not None and used is not None else None
    engines = engines_models()
    available_mib = available_vram_mib(free_mib, holders, per, engines)
    st_list = strata_models_all()   # 30.12.: one list for the entries and the running match
    # "loaded" marks the one entry whose model Strata serves right now: the served name is
    # matched against family/model/id; several or no matches stay unloaded (never guess).
    served = st.get("model") if st.get("http") == 200 else None
    loaded_id = strata_running_id(served, st_list) if served else None
    st_models = []
    for m in st_list:
        # "ran before" stays tied to real launch files; shown values may also come
        # from the configured model file (Strata\install) or the saved choices.
        # One launch-dir scan per model: the file values feed both ran_before and the
        # shown values (_strata_launch_values reuses them via launch_files).
        lfv = _strata_launch_file_values(m)
        est, est_src = _strata_model_est(m)
        st_models.append({"id": m["id"], "label": m["label"], "context": m.get("context", ""),
                          "loaded": m["id"] == loaded_id,
                          "ran_before": bool(lfv),
                          "est_mib": est, "est_source": est_src,
                          "settings": strata_settings_for(m, _strata_launch_values(m, lfv))})
    return {"gpu": {"ok": bool(g.get("ok")), "total_mib": total, "used_mib": used,
                    "free_mib": free_mib, "available_mib": available_mib},
            "basalt_recommendation": basalt_recommendation(basalt, free_mib, speed_history(), available_mib,
                                                           held_model=loaded),
            "holders": {"basalt": holders["basalt_holds"], "strata": holders["strata_holds"]},
            "exclusive": ENGINE_EXCLUSIVE,
            "engine_vram_mib": per,
            "basalt": basalt,
            # Strata: current model (read-only) + the explicitly configured start selection
            "strata": {"current": st.get("model"), "models": st_models,
                       "start_script": STRATA_START is not None},
            "overhead_mib": VRAM_OVERHEAD_MIB,
            "engines": engines}


def engines_models() -> list[dict]:
    out = []
    for e in engines_ordered():
        if not source_enabled(e["id"]):
            continue
        pr = engine_probe(e, full=True)
        models = []
        for m in pr["models"]:
            est, src = vram_estimate(m["id"], m["size"]) if m["size"] else (None, None)
            models.append({"id": m["id"], "size_gib": round(m["size"] / 2**30, 1) if m["size"] else None,
                           "est_mib": est, "est_source": src, "loaded": m["id"] in pr["loaded"]})
        out.append({"id": e["id"], "name": e["name"], "type": e["type"], "up": pr["up"], "loaded": pr["loaded"],
                    "vram_mib": pr["vram_mib"], "caps": pr["caps"], "models": models})
    return out


def vram_over(model: str, size_bytes: int) -> str | None:
    """Warn (never block) when the estimate exceeds the whole GPU memory. Engines such as Basalt can
    offload parts of a model to system RAM, so a large model may still work, only slower."""
    if not ENGINE_EXCLUSIVE or (not size_bytes and model not in VRAM_ESTIMATES):
        return None    # lock off: load_shared() warns with the VRAM in use included
    est, _ = vram_estimate(model, size_bytes)
    total = (metrics().get("gpu") or {}).get("total_mib")
    if est and total and est > total:
        return f"Warnung: {model} braucht etwa {est} MiB VRAM, die GPU hat {total} MiB (Teile laufen evtl. im RAM, langsamer)."
    return None


def _with_warning(r: dict, warn: str | None) -> dict:
    if warn:
        r["warning"] = warn
        r["message"] = warn + "\n" + (r.get("message") or "")
    return r


def act_model_start(body: dict) -> dict:
    """One-tap Basalt model start. Only one engine holds a model at a time: every other engine
    that holds one is stopped/unloaded first through its official mechanism, but only after the
    user confirmed it (unload_other). Strata models cannot be chosen from here: Strata loads models
    only through its own app (no CLI, no unofficial API), so "start Strata" just launches the app."""
    engine = str(body.get("engine") or "basalt").lower()
    model = str(body.get("model") or "")
    if engine != "basalt":
        return {"ok": False, "message": "Unbekanntes Modell."}
    names = {p.name for p in BASALT_MODELS.glob("*.basalt")}
    if model not in names:
        return {"ok": False, "message": "Unbekanntes Modell."}
    size = (BASALT_MODELS / model).stat().st_size
    # Ein Snapshot pro Request: bis hier aendert sich nichts am GPU-Zustand, deshalb genuegt
    # ein gpu_holders()-Aufruf. Die Safety-Checks im do_load-Lambda und in act_basalt
    # (nach dem Stoppen anderer Engines bzw. nach dem Config-Select) fragen weiter frisch ab.
    holders = gpu_holders()
    kind = "switch" if holders["basalt_holds"] else "start"
    est = vram_estimate(model, size)[0]
    if not body.get("config_decided") and not holders["basalt_holds"]:
        sugg = basalt_start_suggestions(model, est, holders)
        if sugg:
            return {"ok": False, "needs_config": True, "suggestions": sugg,
                    "message": f"Basalt: {model} braucht voraussichtlich etwa {est} MiB VRAM, frei sind {sugg['free_mib']} MiB. "
                               "Vorschlaege zur Config vor dem Start."}
    changes = body.get("config_apply")
    if not (isinstance(changes, dict) and changes):
        changes = None
    # 28.12.: the levers go to act_basalt (applied right before the real start), so a
    # needs_confirm answer or a refused start never changes the config
    return _with_warning(load_exclusive("basalt", "Basalt", bool(body.get("unload_other")),
                                        [f"Basalt wuerde gestartet: Modell {model} ({kind})"],
                                        lambda: act_basalt("switch" if gpu_holders()["basalt_holds"] else "start", model, changes),
                                        est_mib=est), vram_over(model, size))


# ---------------------------------------------------------------- user-added engines (v0.3, experimental)
# Fixed engine types. Each type uses only the documented API of that engine; there are no command
# fields. Base URLs are restricted to http://127.0.0.1:<port> or http://localhost:<port>.
ENGINE_TYPES = {
    "ollama": {"name": "Ollama", "default_port": 11434, "can_list": True, "can_load": True, "can_unload": True},
    "llamaswap": {"name": "llama-swap", "default_port": 8080, "can_list": True, "can_load": True, "can_unload": True},
    "lmstudio": {"name": "LM Studio", "default_port": 1234, "can_list": True, "can_load": True, "can_unload": True},
    "llamacpp": {"name": "llama.cpp server", "default_port": 8080, "can_list": True, "can_load": False, "can_unload": False},
    "openai": {"name": "OpenAI-compatible", "default_port": 8000, "can_list": True, "can_load": False, "can_unload": False},
}
ENGINE_MAX = 10
_BASE_URL_RE = re.compile(r"^http://(127\.0\.0\.1|localhost):(\d{1,5})/?$")
_ENGINE_ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,23}$")
OLLAMA_KEEP_ALIVE = -1     # keep a loaded model until it is unloaded from here (documented: negative = forever)


def _engines_from_cfg(cfg: dict) -> list[dict]:
    out = []
    for e in (cfg.get("engines") or [])[:ENGINE_MAX]:
        if not isinstance(e, dict):
            continue
        if e.get("type") in ENGINE_TYPES and _ENGINE_ID_RE.match(str(e.get("id") or "")) \
                and _BASE_URL_RE.match(str(e.get("base_url") or "")):
            out.append({"id": e["id"], "type": e["type"], "name": str(e.get("name") or ENGINE_TYPES[e["type"]]["name"])[:40],
                        "base_url": str(e["base_url"]).rstrip("/"), "api_key_file": str(e.get("api_key_file") or "")})
    return out


ENGINES: list[dict] = _engines_from_cfg(CFG)


# ---------------------------------------------------------------- custom status tiles (v0.3, experimental)
# Display only: fixed read-only check types, no restart buttons, no command fields. Every value is strictly
# validated; the checks run with short timeouts and never leave 127.0.0.1/localhost.
TILE_TYPES = {"http": "HTTP", "tcp": "TCP port", "service": "Windows service", "process": "Process"}
TILE_MAX = 20
_TILE_ID_RE = re.compile(r"^tile-\d{1,3}$")
_TILE_URL_RE = re.compile(r"^http://(127\.0\.0\.1|localhost):(\d{1,5})(/[A-Za-z0-9._~%/?=&+-]*)?$")
_TILE_TCP_RE = re.compile(r"^(?:(127\.0\.0\.1|localhost):)?(\d{1,5})$")
_TILE_SVC_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}$")
_TILE_EXE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,75}\.exe$", re.IGNORECASE)


def tile_target_check(typ: str, target: str) -> tuple[str | None, str | None]:
    """Validate and normalise the target of a tile. Returns (target, error)."""
    v = str(target or "").strip()
    if typ == "http":
        v = v[:-1] if v.endswith("/") and v.count("/") == 3 else v
        m = _TILE_URL_RE.match(v)
        if not m or len(v) > 200 or ".." in v:
            return None, "Adresse muss http://127.0.0.1:<Port>/Pfad oder http://localhost:<Port>/Pfad sein."
        port_s = m.group(2)
    elif typ == "tcp":
        m = _TILE_TCP_RE.match(v)
        if not m:
            return None, "Port muss 127.0.0.1:<Port>, localhost:<Port> oder nur die Portnummer sein."
        port_s = m.group(2)
        v = f"{m.group(1) or '127.0.0.1'}:{int(port_s)}"
    elif typ == "service":
        if not _TILE_SVC_RE.match(v):
            return None, "Ungueltiger Dienstname (erlaubt: Buchstaben, Ziffern, _ . -)."
        return v, None
    elif typ == "process":
        if not _TILE_EXE_RE.match(v):
            return None, "Ungueltiger Programmname (z. B. ollama.exe; erlaubt: Buchstaben, Ziffern, _ . -)."
        return v, None
    else:
        return None, "Unbekannter Kachel-Typ."
    n = int(port_s)
    if not 1 <= n <= 65535 or port_s != str(n):
        return None, "Port muss eine Zahl zwischen 1 und 65535 sein."
    return v, None


def _tiles_from_cfg(cfg: dict) -> list[dict]:
    out = []
    for t in (cfg.get("tiles") or [])[:TILE_MAX]:
        if not isinstance(t, dict) or t.get("type") not in TILE_TYPES or not _TILE_ID_RE.match(str(t.get("id") or "")):
            continue
        tgt, err = tile_target_check(t["type"], t.get("target"))
        if err:
            continue
        exp = t.get("expect")
        exp = exp if isinstance(exp, int) and not isinstance(exp, bool) and 100 <= exp <= 599 else None
        out.append({"id": t["id"], "type": t["type"], "name": str(t.get("name") or tgt)[:40], "target": tgt,
                    "expect": exp if t["type"] == "http" else None})
    return out


TILES: list[dict] = _tiles_from_cfg(CFG)


def tile_by_id(tid: str) -> dict | None:
    return next((t for t in TILES if t["id"] == tid), None)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):   # a tile never follows a redirect (it could leave localhost)
        return None


_TILE_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def tile_check(t: dict) -> dict:
    """Read-only check of one tile: light (green/amber/off), response time in ms, short detail."""
    res = {"id": t["id"], "name": t["name"], "type": t["type"], "light": "off", "ms": None, "detail": ""}
    t0 = time.perf_counter()
    typ, tgt = t["type"], t["target"]
    if typ == "http":
        code = 0
        try:
            with _TILE_OPENER.open(urllib.request.Request(tgt, method="GET"), timeout=3) as r:
                code = r.status
                r.read(65536)
        except urllib.error.HTTPError as ex:
            code = ex.code
        except Exception:
            code = 0
        if code:
            res["ms"] = round((time.perf_counter() - t0) * 1000)
            res["light"] = ("green" if code == t["expect"] else "amber") if t.get("expect") else traffic_light(True, code)
            res["detail"] = f"HTTP {code}"
    elif typ == "tcp":
        host, port = tgt.rsplit(":", 1)
        try:
            with socket.create_connection((host, int(port)), timeout=2):
                res["ms"] = round((time.perf_counter() - t0) * 1000)
                res["light"] = "green"
        except OSError:
            pass
    elif typ == "service":
        code, out = run(["sc.exe", "query", tgt], timeout=5)
        m = re.search(r"STATE\s*:\s*\d+\s+([A-Z_]+)", out or "")
        state = m.group(1) if m else ""
        res["ms"] = round((time.perf_counter() - t0) * 1000)
        res["light"] = "green" if state == "RUNNING" else "amber" if state.endswith("_PENDING") else "off"
        res["detail"] = state or ("nicht gefunden" if code == 1060 else "unbekannt")
    elif typ == "process":
        code, out = run(["tasklist.exe", "/FI", f"IMAGENAME eq {tgt}", "/NH", "/FO", "CSV"], timeout=5)
        res["ms"] = round((time.perf_counter() - t0) * 1000)
        res["light"] = "green" if f'"{tgt.lower()}"' in (out or "").lower() else "off"
    return res


def tiles_status(only_enabled: bool = True) -> list[dict]:
    order = SOURCES_STATE["order"] if "SOURCES_STATE" in globals() else []
    ts = sorted(TILES, key=lambda t: order.index(t["id"]) if t["id"] in order else 999)
    if only_enabled:
        ts = [t for t in ts if source_enabled(t["id"])]
    if not ts:
        return []
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(8, len(ts))) as ex:
        return list(ex.map(tile_check, ts))


def engine_by_id(eid: str) -> dict | None:
    return next((e for e in ENGINES if e["id"] == eid), None)


def _engine_headers(e: dict) -> dict:
    h = {"Content-Type": "application/json"}
    if e.get("api_key_file"):
        try:
            key = _x(e["api_key_file"]).read_text(encoding="utf-8-sig").strip()
            if key:
                h["Authorization"] = f"Bearer {key}"
        except OSError:
            pass
    return h


def engine_http(e: dict, method: str, path: str, body: dict | None = None, timeout: float = 4) -> tuple[int, dict | list | None]:
    """JSON request to an engine on 127.0.0.1/localhost (never anywhere else)."""
    url = e["base_url"] + path
    if not _BASE_URL_RE.match(e["base_url"] + "/"):
        return 0, None
    data = json.dumps(body).encode("utf-8") if body is not None else (b"" if method == "POST" else None)
    req = urllib.request.Request(url, data=data, headers=_engine_headers(e), method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            code = r.status
    except urllib.error.HTTPError as ex:
        return ex.code, None
    except Exception:
        return 0, None
    try:
        return code, json.loads(raw) if raw.strip() else {}
    except Exception:
        return code, {}


def engine_plan(e: dict, op: str, model: str | None = None, loaded: list[str] | None = None) -> list[tuple[str, str, dict | None]]:
    """The documented requests an operation sends: (method, path, body)."""
    t = e["type"]
    if t == "ollama":
        if op == "load":
            return [("POST", "/api/generate", {"model": model, "prompt": "", "keep_alive": OLLAMA_KEEP_ALIVE})]
        if op == "unload":
            return [("POST", "/api/generate", {"model": m, "keep_alive": 0}) for m in (loaded or [])]
    if t == "llamaswap":
        if op == "load":   # llama-swap loads a model on demand when a request names it
            return [("POST", "/v1/chat/completions", {"model": model, "max_tokens": 1,
                                                       "messages": [{"role": "user", "content": "ping"}]})]
        if op == "unload":
            return [("POST", "/api/models/unload", None)]
    if t == "lmstudio":
        if op == "load":
            return [("POST", "/api/v1/models/load", {"model": model})]
        if op == "unload":
            return [("POST", "/api/v1/models/unload", {"instance_id": i}) for i in (loaded or [])]
    return []


def plan_text(e: dict, plan: list) -> list[str]:
    return [f"{m} {e['base_url']}{p}" + (f" {json.dumps(b, ensure_ascii=False)}" if b is not None else "") for m, p, b in plan]


def engine_probe(e: dict, full: bool = False) -> dict:
    """Read-only status: reachable, loaded models, available models (GET requests only)."""
    t = e["type"]
    res = {"id": e["id"], "type": t, "name": e["name"], "base_url": e["base_url"], "up": False,
           "loaded": [], "models": [], "vram_mib": None, "caps": {k: v for k, v in ENGINE_TYPES[t].items() if k.startswith("can_")}}
    if t == "ollama":
        code, ps = engine_http(e, "GET", "/api/ps", timeout=3)
        if code != 200 or not isinstance(ps, dict):
            return res
        res["up"] = True
        res["loaded"] = [m.get("name") for m in ps.get("models") or [] if m.get("name")]
        vr = [int(m.get("size_vram") or 0) for m in ps.get("models") or []]
        res["vram_mib"] = sum(vr) // 2**20 if vr else 0
        if full:
            code, tags = engine_http(e, "GET", "/api/tags", timeout=4)
            if code == 200 and isinstance(tags, dict):
                res["models"] = [{"id": m.get("name"), "size": int(m.get("size") or 0)} for m in tags.get("models") or [] if m.get("name")]
    elif t == "lmstudio":
        code, d = engine_http(e, "GET", "/api/v1/models", timeout=4)
        if code != 200 or not isinstance(d, dict):
            return res
        res["up"] = True
        for m in d.get("models") or []:
            if m.get("type") not in (None, "llm"):
                continue
            res["models"].append({"id": m.get("key"), "size": int(m.get("size_bytes") or 0)})
            for inst in m.get("loaded_instances") or []:
                if inst.get("id"):
                    res["loaded"].append(inst["id"])
        if not full:
            res["models"] = []
    elif t == "llamaswap":
        code, run_ = engine_http(e, "GET", "/running", timeout=3)
        if code != 200 or not isinstance(run_, dict):
            return res
        res["up"] = True
        res["loaded"] = [r.get("model") for r in run_.get("running") or []
                         if r.get("model") and str(r.get("state", "ready")) in ("ready", "starting")]
        if full:
            code, mods = engine_http(e, "GET", "/v1/models", timeout=4)
            if code == 200 and isinstance(mods, dict):
                res["models"] = [{"id": m.get("id"), "size": 0} for m in mods.get("data") or [] if m.get("id")]
    else:   # llamacpp, openai: the served model(s) from /v1/models
        code, mods = engine_http(e, "GET", "/v1/models", timeout=3)
        if code != 200 or not isinstance(mods, dict):
            return res
        res["up"] = True
        ids = [m.get("id") for m in mods.get("data") or [] if m.get("id")]
        res["loaded"] = ids[:1]
        if full:
            res["models"] = [{"id": i, "size": 0} for i in ids]
    return res


def engine_unload(e: dict, loaded: list[str] | None = None) -> dict:
    if not ENGINE_TYPES[e["type"]]["can_unload"]:
        return {"ok": False, "message": f"{e['name']}: Entladen wird von diesem Typ nicht unterstuetzt. Bitte dort selbst beenden."}
    if loaded is None:
        loaded = engine_probe(e)["loaded"]
    plan = engine_plan(e, "unload", loaded=loaded)
    if not plan:
        return {"ok": True, "message": f"{e['name']}: kein Modell geladen."}
    if DRY_RUN:
        return {"ok": True, "dry_run": True, "plan": plan_text(e, plan),
                "message": f"DRY-RUN: {e['name']} wuerde entladen." + "".join("\n> " + x for x in plan_text(e, plan))}
    for m, p, b in plan:
        code, _ = engine_http(e, m, p, b, timeout=60)
        if code not in (200, 204):
            return {"ok": False, "message": f"{e['name']}: Entladen fehlgeschlagen (HTTP {code})."}
    return {"ok": True, "message": f"{e['name']}: Modell entladen."}


def engine_load_one(e: dict, model: str) -> dict:
    if not ENGINE_TYPES[e["type"]]["can_load"]:
        return {"ok": False, "message": f"{e['name']}: Laden wird von diesem Typ nicht unterstuetzt."}
    plan = engine_plan(e, "load", model=model)
    if DRY_RUN:
        return {"ok": True, "dry_run": True, "plan": plan_text(e, plan),
                "message": f"DRY-RUN: {e['name']} wuerde Modell {model} laden." + "".join("\n> " + x for x in plan_text(e, plan))}
    for m, p, b in plan:
        code, _ = engine_http(e, m, p, b, timeout=600)
        if code != 200:
            return {"ok": False, "message": f"{e['name']}: Laden fehlgeschlagen (HTTP {code})."}
    return {"ok": True, "message": f"{e['name']}: Modell {model} geladen."}


def act_engine_unload(body: dict) -> dict:
    e = engine_by_id(str(body.get("engine") or ""))
    if not e:
        return {"ok": False, "message": "Unbekannte Engine."}
    return engine_unload(e)


def engines_ordered() -> list[dict]:
    order = SOURCES_STATE["order"] if "SOURCES_STATE" in globals() else []
    return sorted(ENGINES, key=lambda e: order.index(e["id"]) if e["id"] in order else 999)


def engines_status() -> list[dict]:
    return [engine_probe(e) for e in engines_ordered() if source_enabled(e["id"])]


# ---------------------------------------------------------------- chat (local chat with the loaded model)
# Admin chats are stored server-side in data/chats/<id>/chat.json (data/ is git-ignored and never
# leaves the PC). Family chats are never stored here - the family device keeps them in its own
# localStorage. Only one chat stream runs at a time (CHAT_LOCK, no queue -> "busy" hint).
CHAT_LOCK = threading.Lock()
# Background answers (18.12., Chat-Punkt 1): the model run lives in a worker thread, detached
# from the HTTP connection. A client that vanishes mid-run (phone locked, Wi-Fi dropped) no
# longer kills an admin answer - the worker computes to the end and saves it to the chat file.
# CHAT_BG_JOB mirrors the latest run (status/question/tokens) so the UI can reattach via
# /api/chat/bg. CHAT_RUN describes the one active run and owns its stop event, owner and role.
CHAT_BG_LOCK = threading.Lock()
CHAT_BG_JOB: dict | None = None
CHAT_RUN_LOCK = threading.Lock()
CHAT_RUN: dict | None = None


class _ChatStopped(Exception):
    """Internes Signal fuer einen bereits gesetzten laufbezogenen Stopp."""


CHAT_DIR = DATA_DIR / "chats"
CHAT_MAX_MESSAGES = 40            # admin window: last N messages sent to the model
CHAT_MAX_CHARS = 48000            # admin window: character budget for the same history
CHAT_SUMMARY_AT = 0.85            # auto-compact once this fraction of the window is used
CHAT_KEEP_RECENT = 10             # messages kept verbatim when compacting
CHAT_BODY_MAX = 4 * 1024 * 1024   # chat/send body limit (base64 image for vision models)
CHAT_MSG_MAX_CHARS = 20000        # per-message cap when storing/loading admin chats
CHAT_SUMMARY_PROMPT = ("Fasse die folgenden Chat-Nachrichten zusammen (unter 200 Woerter). "
                       "Behalte Fakten, Namen, Zahlen und Entscheidungen bei. "
                       "Antworte nur mit der Zusammenfassung, keine Einleitung.")
CHAT_SUMMARY_MAX_IN = 16000       # characters of old history sent to the model in one go
CHAT_SUMMARY_MAX_OUT = 600        # tokens for a summary request
CHAT_SUMMARY_SHORT_PROMPT = ("Fasse die folgende Chat-Nachricht in ein bis zwei kurzen Saetzen zusammen. "
                             "Behalte wichtige Fakten, Namen und Zahlen bei. "
                             "Antworte nur mit der Zusammenfassung, keine Einleitung.")
CHAT_SUMMARY_SHORT_OUT = 150      # tokens for the per-message summary
# short chat title for a new chat (Strata-style, 13.12.): the model names the topic in
# 3-6 words after the first answer; the truncated first message stays the fallback.
CHAT_TITLE_PROMPT = ("Schlage einen kurzen Titel fuer dieses Chat-Thema vor: 3 bis 6 Woerter, "
                     "in der Sprache der Frage, ohne Anfuehrungszeichen, ohne Einleitung. "
                     "Antworte nur mit dem Titel.")
CHAT_TITLE_MAX_IN = 2000          # characters of the first question sent for titling
CHAT_TITLE_MAX_OUT = 128          # headroom like the judge: reasoning models think first
CHAT_TITLE_TIMEOUT = 20
# Folgefragen-Chips (18.12.): after a finished answer the model suggests 2-3 short follow-up
# questions; the client shows them as clickable chips under the answer (gear-menu toggle).
# Named CHAT_CHIP_* on purpose: CHAT_FOLLOWUP_* already belongs to the web-search judge.
CHAT_CHIP_PROMPT = ("Schlage nach der letzten Assistenten-Antwort 2 bis 3 kurze Folgefragen vor, "
                    "die der Nutzer als naechstes stellen koennte. Eine Frage pro Zeile, ohne "
                    "Nummerierung, ohne Aufzaehlungszeichen, ohne Anfuehrungszeichen, in der "
                    "Sprache des Gespraechs. Antworte nur mit den Fragen, keine Einleitung.")
CHAT_CHIP_MAX_IN = 6000           # characters of recent history sent for the questions
CHAT_CHIP_OUT = 200               # tokens for 2-3 short questions
CHAT_CHIP_TIMEOUT = 60
CHAT_CHIP_MAX = 3                 # chips shown at most
CHAT_CHIP_CHARS = 120             # hard cap per chip
# "Weiter" (13.12.): a long answer cut mid-sentence (finish_reason=length) can be continued;
# the model gets this hidden instruction instead of a user message.
CHAT_CONTINUE_PROMPT = ("Deine letzte Antwort wurde mitten im Text abgeschnitten. Setze sie nahtlos "
                        "fort: wiederhole keinen bereits geschriebenen Text, kein Vorwort, keine "
                        "Zusammenfassung — beginne direkt mit dem nächsten Wort.")
# multi-round web search + reading article full texts (13.12., Ideen 1+4): after the first
# round the model may ask for up to CHAT_SEARCH_MAX_ROUNDS rounds in total (bounded, each
# round needs a concretely different query); then the top hits are read in full so answers
# can quote real article text instead of snippets. CHAT_BEAT_SECONDS is the heartbeat
# interval of a running answer (Idee 2) so idle phones do not drop the connection.
CHAT_SEARCH_MAX_ROUNDS = 3         # search rounds in total, first one included
CHAT_SEARCH_HITS_CAP = 15          # merged hits passed to the model after dedup (13.12.: was 8)
# "Recherche" gear toggle (13.12., Topse): this chat digs deeper — more rounds, more
# merged hits, more full texts, and the follow-up prompt always pushes sub-questions.
CHAT_SEARCH_MAX_ROUNDS_DEEP = 5
CHAT_SEARCH_HITS_CAP_DEEP = 30
CHAT_ARTICLE_TOP_DEEP = 8
CHAT_ARTICLE_TOTAL_DEEP = 24000    # research mode fits more full text (default 12000)
CHAT_FOLLOWUP_PROMPT = ("Du entscheidest, ob die Frage eine weitere Websuche braucht. Du bekommst "
                        "die Frage und die bisherigen Treffer. Antworte NUR mit JSON, ohne Erklaerung: "
                        '{"weiter": true, "frage": "NEUE SUCHANFRAGE"} oder {"weiter": false}. '
                        '"weiter" ist true nur, wenn die bisherigen Treffer die Frage klar nicht '
                        'beantworten und eine konkret andere Suchanfrage (max. 120 Zeichen, keine '
                        'Umformulierung derselben Frage) neue Informationen bringen kann. '
                        'Die Suchanfrage muss in der Sprache der Frage stehen (deutsche Frage -> '
                        'deutsche Suchanfrage). Zerlege aktuelle Fragen bei Bedarf in Teilfragen '
                        '(z. B. Konzerte, Ausstellungen, Feiern getrennt suchen).')
# deep variant for "Recherche" mode: split the question into sub-questions and keep
# searching until every sub-question has its own hit round
CHAT_FOLLOWUP_PROMPT_DEEP = CHAT_FOLLOWUP_PROMPT + (
    ' RECHERCHE-MODUS: Die Frage soll gruendlich beantwortet werden. Zerlege sie '
    'sicherheitshalber in Teilfragen und liefere pro offener Teilfrage eine eigene '
    'Suchanfrage. "weiter" ist true, solange noch Teilfragen offen sind.')
# "Ausfuehrlich" gear toggle (13.12., Topse): depth + structure instead of the bundled
# short-and-clear rule. Family: the hard answer cap rises while the toggle is on.
CHAT_VERBOSE_PROMPT = ("The user switched on 'detailed mode' for this answer. This overrides "
                       "the 'keep answers short' rule: answer in depth and with structure — "
                       "explain context and reasoning, give concrete details and examples, "
                       "use clear sections or lists when that helps. Stay factual and never "
                       "pad with empty filler sentences.")
CHAT_FAMILY_VERBOSE_TOKENS = 1500
# RAG-Einstellungen (18.12., Topse): two more gear toggles in the modes row.
# "Nur aus der Bibliothek antworten" (Idee 27) is the strict mode for manual/work
# questions; "Antworten mit Quellenangabe" makes the model cite document + page.
# Both are instructions only: they ride along as system messages, the honest
# source lines already sit in the Wissens-Treffer block itself.
CHAT_RAG_ONLY_PROMPT = ("Strenger Bibliotheks-Modus: Antworte auf diese Frage nur auf Basis "
                        "der 'Wissens-Treffer' im Kontext. Kein Weltwissen, kein Raten. "
                        "Wenn die Treffer die Frage nicht beantworten oder keine Treffer da "
                        "sind, sag ehrlich, dass die lokale Bibliothek keine passende "
                        "Information hat.")
CHAT_QUELLEN_PROMPT = ("Quellenangabe: Belege wichtige Fakten mit den Kontext-Auszuegen "
                       "(Wissens-Treffer, Websuche). Haenge die Treffer-Nummer in eckige "
                       "Klammern an die Aussage (z. B. [2]); bei Bibliothekstreffern nenne "
                       "zusaetzlich das Dokument und die Seite. Erfinde keine Quellen.")
CHAT_FOLLOWUP_MAX_OUT = 200        # tokens for the follow-up decision (reasoning headroom)
CHAT_FOLLOWUP_TIMEOUT = 20
CHAT_ARTICLE_TOP = 3               # hits whose full text is read after the search
CHAT_ARTICLE_TOP_FRESH = 5         # current questions get more full texts read (Topse 13.12.:
                                   # quality over speed — event pages carry the real details)
CHAT_ARTICLE_CHARS = 4000          # characters per article
CHAT_ARTICLE_TOTAL = 12000         # characters for all articles together
CHAT_FETCH_TIMEOUT = 6             # seconds per page download
CHAT_FETCH_MAX_BYTES = 1500000     # download cap per page
CHAT_BEAT_SECONDS = 15             # heartbeat interval during a running answer (Idee 2)
# memory ("Gedaechtnis"): short entries distilled from single AI answers, stored in data/memory.json
# and injected into admin chats (family sends bring their own entries from localStorage) as a small
# "Aus frueheren Gespraechen" system block.
CHAT_MEMORY_PROMPT = ("Fasse die folgende KI-Antwort als Memory-Notiz zusammen: ein bis zwei kurze Saetze auf Deutsch. "
                      "Nur die wichtigste Entscheidung, Tatsache oder Vorliebe. "
                      "Antworte nur mit der Notiz, keine Einleitung. "
                      "Wenn nichts Merkbares enthalten ist, antworte genau mit: KEIN_EINTRAG")
CHAT_MEMORY_OUT = 150             # tokens for the memory suggestion
MEMORY_FILE = DATA_DIR / "memory.json"
MEMORY_MAX_ENTRIES = 40           # storage cap: the oldest entries are dropped
MEMORY_ENTRY_MAX = 400            # characters per entry (one or two sentences)
MEMORY_BLOCK_MAX = 4000           # character budget of the injected block
# Prompt-Sammlung (Autocomplete, 18.12.): Fragen, die das Chat-Eingabefeld beim Tippen
# vorschlaegt. Admin: data/prompts.json, alle Admin-Geraete synchronisieren sich darueber;
# Familien-Geraete fuehren ihre Sammlung im Browser-localStorage (nie auf dem Server).
PROMPTS_FILE = DATA_DIR / "prompts.json"
PROMPTS_MAX = 60                  # storage cap: the oldest entries are dropped
PROMPT_ENTRY_MAX = 300            # characters per entry (one question)
# gear-menu chat settings (personal, stored in data/chat-settings.json - not config.json):
# personal standard prompt for new chats + web-search source lists.
CHAT_SETTINGS_FILE = DATA_DIR / "chat-settings.json"
_CHAT_SETTINGS_LOCK = threading.Lock()
# temperature slider bounds (13.12.): Qwen4's official thinking-mode setting is 1.0;
# capped at 1.5 so the slider stays sensible, floor 0.0 = greedy
_CHAT_TEMP_MIN, _CHAT_TEMP_MAX = 0.0, 1.5


def _chat_temp_norm(v):
    """Normalise a requested temperature to a float within [0.0, 1.5], or None when
    unset/invalid. bool is not a number here (isinstance(True, int) would pass)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return round(max(_CHAT_TEMP_MIN, min(_CHAT_TEMP_MAX, float(v))), 2)
CHAT_DEFAULT_PROMPT = (           # bundled standard: general and language-neutral, English in code
    # rules 1+5 sharpened after the live test (Topse 13.12.): small models leak English
    # tokens into German answers and spend the answer analysing weak search hits.
    "You are a helpful local assistant. Follow these rules:\n"
    "1. Answer in the language the user writes in — and stay strictly in that language: "
    "never mix another language into your sentences (no English words inside a German "
    "answer, and vice versa).\n"
    "2. Keep answers short and clear. Simple language is fine, but do not overdo it: "
    "use proper technical terms where they fit.\n"
    "3. Stay fact-based. Never invent facts, names, numbers, dates or sources. Only state "
    "a date when it is given in the provided sources.\n"
    "4. If you do not know something, say so clearly instead of guessing.\n"
    "5. With weak or old search results: answer first from what is reliable, then mention "
    "the weak sources in one short line — do not spend the answer analysing them.\n"
    "6. When you use web-search hits, cite them by their number in the text, like [1] or "
    "[2], so the reader can check the source in the list below your answer.")
# prompt priority for admin chats: chat prompt > personal standard > bundled standard
# document attachments (txt/md/docx/pdf): text goes into the context as a system block
CHAT_DOC_EXTS = (".txt", ".md", ".docx", ".pdf")
CHAT_DOC_MAX_BYTES = 2_500_000    # upload cap, same as images (base64 stays under CHAT_BODY_MAX)
CHAT_DOC_MAX = 12000              # characters of extracted document text used as context
# large documents (13.12., Topse's stress test): the head stays verbatim, the remainder is
# covered by a free keyword search plus - when the question asks for the gist or the search
# finds nothing - a bounded chunk summary (map-reduce) of the remainder.
CHAT_DOC_SEARCH_MAX = 4000        # character budget for search-hit excerpts from the remainder
CHAT_DOC_SUMMARY_CHUNKS = 6       # max chunk-summary calls for the remainder (x CHAT_SUMMARY_MAX_IN)
_CHAT_DOC_FULL = -1               # chat_doc_extract cap sentinel: read the whole document
_CHAT_DOC_OVERVIEW = ("zusammenfass", "zusammenfassung", "uebersicht", "ueberblick", "worum geht",
                      "inhalt", "inhalte", "thema", "themen", "fasse", "resume", "referat",
                      "summary", "summarize", "overview", "gist", "recap")   # flat forms
CHAT_DOC_SUMMARY_PROMPT = ("Fasse den folgenden Auszug eines Dokuments kompakt zusammen. "
                           "Behalte alle konkreten Fakten bei: Namen, Zahlen, Farben, Tiere, Orte und "
                           "ganze Saetze, die als Merksatz oder Kernaussage markiert sind. "
                           "Antworte nur mit der Zusammenfassung, keine Einleitung.")
# attachment archive (13.12., Topse): a chat's attachments stay in the chat folder
# (data/chats/<id>/attachments/) and later questions in the same chat can find them
# again. Documents get an extracted-text sidecar in attachments/text/ for the search,
# images are stored as original files (named in the marker, their bytes are never
# re-sent). Admin chats only - family chats live in the browser, nothing is stored.
CHAT_ATTACH_DOCS_MAX = 6           # stored documents consulted per follow-up question
CHAT_ATTACH_IMG_MAX = 8_000_000    # safety cap for one stored image (bytes)
_CHAT_IMG_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
_CHAT_IMG_EXT_BY_MIME = {"jpeg": "jpg", "png": "png", "gif": "gif",
                         "webp": "webp", "bmp": "bmp"}
# full-text search over old chats (gear menu): simple substring search, admin side
CHAT_SEARCH_MAX = 40              # total matches returned
CHAT_SEARCH_PER_CHAT = 3          # matches shown per chat
CHAT_SEARCH_SNIPPET = 140         # characters of context around the match
# autocomplete stage 2 (18.12.): index of the user's own questions over ALL admin chats
CHAT_AC_MAX = 200                 # distinct questions returned (most used first)


def chat_slug(text: str) -> str:
    """Short filesystem-safe label from a prompt (prefix of the folder name)."""
    t = re.sub(r"\s+", "_", str(text or ""))
    t = re.sub(r"[^\w.-]", "", t)        # word chars (umlauts included), dots and hyphens only
    return t[:40].strip("._") or "chat"


def chat_id_ok(cid: str) -> bool:
    """True for readable ids (prompt_shortform_date_time) and old random hex ids (existing chats)."""
    if not cid or len(cid) > 80:
        return False
    if len(cid) <= 32 and all(c in "0123456789abcdef" for c in cid):
        return True
    return bool(re.fullmatch(r"[\w.-]{1,48}_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}(?:_\w{1,8})?", cid))


def _chat_path(cid: str) -> Path:
    return CHAT_DIR / cid / "chat.json"


def _chat_msg_text(m: dict) -> str:
    """Plain text of a stored message (string content or vision content parts)."""
    c = m.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return " ".join(str(p.get("text") or "") for p in c if isinstance(p, dict) and p.get("type") == "text")
    return str(m.get("summary") or "") if m.get("marker") else ""


def _chat_clean_sources(src) -> list[dict]:
    """Validate the web-search source list of an assistant message (top 8, http(s) only).
    Used for client-sent messages, messages loaded from disk and the SSE event."""
    out = []
    if not isinstance(src, list):
        return out
    for s in src[:8]:
        if not isinstance(s, dict):
            continue
        u = str(s.get("url") or "")[:500]
        if not u.startswith(("http://", "https://")):
            continue
        out.append({"title": str(s.get("title") or "")[:200], "url": u,
                    "date": _chat_norm_date(s.get("date"))})
    return out


# Date hints from SearXNG are raw engine strings: relative ("vor 4 Tagen", "3 days ago"),
# ISO timestamps ("2026-02-27 12:34:24") or empty. The chat shows them in the source list
# and in the model context, so they are normalised to absolute dates here (Topse 13.12.:
# "vor 4 Tagen" alone is meaningless; a real date is a must). Unparseable hints become "".
_CHAT_DATE_UNITS = {"tag": 1, "tage": 1, "tagen": 1, "stunde": 0, "stunden": 0, "std": 0,
                    "minute": 0, "minuten": 0, "min": 0, "woche": 7, "wochen": 7,
                    "monat": 30, "monate": 30, "monaten": 30, "jahr": 365, "jahren": 365,
                    "day": 1, "days": 1, "hour": 0, "hours": 0, "hr": 0, "hrs": 0,
                    "minutes": 0, "mins": 0, "week": 7, "weeks": 7,
                    "month": 30, "months": 30, "year": 365, "years": 365}


def _chat_norm_date(raw) -> str:
    """Normalise one date hint to DD.MM.YYYY ('' when there is none). Idempotent: an
    already-normalised string passes through unchanged."""
    s = re.sub(r"\s+", " ", str(raw or "").strip())
    if not s:
        return ""
    if re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", s):
        return s
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)          # ISO timestamp -> date part
    if m:
        try:
            datetime.strptime(m.group(0), "%Y-%m-%d")
        except ValueError:
            return ""
        return f"{m.group(3)}.{m.group(2)}.{m.group(1)}"
    low = s.lower()
    today = datetime.now().date()
    if "heute" in low or "today" in low:
        d = today
    elif "gestern" in low or "yesterday" in low:
        d = today - timedelta(days=1)
    else:
        # "vor 4 Tagen" / "4 days ago": number + known unit, but only with a relative marker
        m = re.search(r"(\d{1,5})\s*(\w+)", low)
        if not m or m.group(2) not in _CHAT_DATE_UNITS:
            return ""
        if "ago" not in low and not low.startswith("vor"):
            return ""
        d = today - timedelta(days=_CHAT_DATE_UNITS[m.group(2)] * int(m.group(1)))
    return d.strftime("%d.%m.%Y")


def _chat_clean_messages(msgs, cap=CHAT_MSG_MAX_CHARS) -> list:
    """Validate/limit messages coming from a client. Unknown shapes are dropped.
    `cap` truncates each message's text; None keeps the full text (used when loading
    stored chats, so a long answer is never silently cut on disk or in the UI)."""
    out = []
    if not isinstance(msgs, list):
        return out
    for m in msgs[-200:]:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        if role == "system" and m.get("marker"):
            s = str(m.get("summary") or "")[:4000]
            if s:
                out.append({"role": "system", "marker": True, "summary": s})
            continue
        if role not in ("user", "assistant"):
            continue
        content = m.get("content")
        if isinstance(content, str):
            content = content[:cap] if cap is not None else content
        elif isinstance(content, list):
            parts = []
            for p in content[:8]:
                if not isinstance(p, dict):
                    continue
                if p.get("type") == "text" and isinstance(p.get("text"), str):
                    parts.append({"type": "text",
                                  "text": p["text"][:cap] if cap is not None else p["text"]})
                elif p.get("type") == "image_url" and isinstance(p.get("image_url"), dict):
                    u = str(p["image_url"].get("url") or "")
                    if u.startswith("data:image/") and len(u) <= CHAT_BODY_MAX:
                        parts.append({"type": "image_url", "image_url": {"url": u}})
            if not parts:
                continue
            content = parts
        else:
            continue
        cleaned = {"role": role, "content": content}
        tm = m.get("time")
        if isinstance(tm, str) and tm:
            cleaned["time"] = tm[:40]      # message timestamp (17.12.), display only
        if role == "assistant":
            src = _chat_clean_sources(m.get("sources"))
            if src:
                cleaned["sources"] = src
        out.append(cleaned)
    return out


def _chat_upd_key(x: dict) -> datetime:
    """Sort key for chats_list: now_str() strings are not lexicographically sortable."""
    try:
        return datetime.strptime(str(x.get("updated") or ""), "%d.%m.%Y %H:%M:%S")
    except ValueError:
        return datetime.min


def chats_list() -> list[dict]:
    """Admin: metadata of all stored chats, newest first (never the message contents).
    Empty chats are skipped: they are only created lazily with the first message."""
    out = []
    try:
        entries = list(CHAT_DIR.iterdir())
    except OSError:
        return out
    for d in entries:
        try:
            if not d.is_dir() or not chat_id_ok(d.name):
                continue
            c = json.loads((d / "chat.json").read_text(encoding="utf-8"))
            if not isinstance(c, dict):
                continue
            msgs = c.get("messages") or []
            if not isinstance(msgs, list) or not msgs:
                continue
            out.append({"id": d.name, "title": str(c.get("title") or "")[:80],
                        "updated": str(c.get("updated") or ""), "count": len(msgs)})
        except Exception:
            continue
    out.sort(key=_chat_upd_key, reverse=True)
    return out[:100]


def chats_search(q: str, limit: int = CHAT_SEARCH_MAX) -> list[dict]:
    """Full-text search over all stored admin chats (gear menu). Plain case-insensitive
    substring match over the message texts - no embedding/RAG. Newest chats first, up to
    CHAT_SEARCH_PER_CHAT matches per chat and CHAT_SEARCH_MAX in total. Read-only."""
    q = (q or "").strip().lower()
    if len(q) < 2:
        return []
    out: list[dict] = []
    try:
        entries = list(CHAT_DIR.iterdir())
    except OSError:
        return out
    rows: list[tuple[dict, Path]] = []
    for d in entries:
        try:
            if not d.is_dir() or not chat_id_ok(d.name):
                continue
            c = json.loads((d / "chat.json").read_text(encoding="utf-8"))
            if not isinstance(c, dict):
                continue
            rows.append((c, d))
        except Exception:
            continue
    rows.sort(key=lambda r: _chat_upd_key(r[0]), reverse=True)
    for c, d in rows:
        if len(out) >= limit:
            break
        title = str(c.get("title") or "")[:80]
        updated = str(c.get("updated") or "")
        per = 0
        for m in (c.get("messages") or []):
            if per >= CHAT_SEARCH_PER_CHAT or len(out) >= limit:
                break
            if not isinstance(m, dict) or m.get("marker"):
                continue
            text = _chat_msg_text(m)
            low = text.lower()
            ix = low.find(q)
            if ix < 0:
                continue
            per += 1
            # snippet centred on the match, with a marker so the client can highlight it
            s = max(0, ix - CHAT_SEARCH_SNIPPET // 2)
            e = min(len(text), s + CHAT_SEARCH_SNIPPET)
            snip = ("…" if s > 0 else "") + text[s:e].replace("\n", " ") + ("…" if e < len(text) else "")
            out.append({"id": d.name, "title": title, "updated": updated,
                        "role": "user" if m.get("role") == "user" else "assistant",
                        "snippet": snip})
    return out


def chat_ac_index(limit: int = CHAT_AC_MAX) -> list[dict]:
    """Autocomplete stage 2 (18.12.): the user's own questions across ALL stored admin
    chats - what the suggestion menu offered from the open chat in stage 1, now drawn from
    every chat. Distinct texts only, most used first (count = how often the exact question
    occurs). Read-only, plain substring source - no embedding/RAG."""
    counts: dict[str, int] = {}
    try:
        entries = list(CHAT_DIR.iterdir())
    except OSError:
        return []
    for d in entries:
        try:
            if not d.is_dir() or not chat_id_ok(d.name):
                continue
            c = json.loads((d / "chat.json").read_text(encoding="utf-8"))
            if not isinstance(c, dict):
                continue
            for m in (c.get("messages") or []):
                if not isinstance(m, dict) or m.get("marker") or m.get("role") != "user":
                    continue
                tx = _chat_msg_text(m).strip()
                if tx:
                    counts[tx] = counts.get(tx, 0) + 1
        except Exception:
            continue
    return [{"text": tx, "count": n}
            for tx, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]]


def chat_load(cid: str) -> dict | None:
    if not chat_id_ok(cid):
        return None
    try:
        c = json.loads(_chat_path(cid).read_text(encoding="utf-8"))
        if isinstance(c, dict) and isinstance(c.get("messages"), list):
            c["id"] = cid
            # cap=None: stored messages keep their full length (display + read-modify-write
            # must not silently truncate a long answer; the model context caps separately)
            c["messages"] = _chat_clean_messages(c["messages"], cap=None)
            return c
    except Exception:
        pass
    return None


def chat_txt(c: dict) -> str:
    """Human-readable text version of a chat (chat.txt next to chat.json, folder view)."""
    lines = ["# " + (str(c.get("title") or "").strip() or "Chat")]
    sp = str(c.get("system_prompt") or "").strip()
    if sp:
        lines += ["", "System-Prompt:", sp]
    for m in c.get("messages") or []:
        if not isinstance(m, dict):
            continue
        if m.get("marker"):
            lines += ["", "---", "Zusammenfassung:", str(m.get("summary") or "").strip()]
            continue
        role = m.get("role")
        who = "Du" if role == "user" else ("KI" if role == "assistant" else str(role or "?"))
        content = m.get("content")
        if isinstance(content, list):
            parts = []
            for p in content:
                if isinstance(p, dict):
                    parts.append("[Bild]" if p.get("type") == "image_url" else str(p.get("text") or ""))
                elif p:
                    parts.append(str(p))
            content = " ".join(parts)
        lines += ["", who + ":", str(content or "").strip()]
    return "\n".join(lines).rstrip("\n") + "\n"


def chat_save(c: dict) -> None:
    """Atomic write, same pattern as devices_save/speed_record."""
    cid = str(c.get("id") or "")
    if not chat_id_ok(cid):
        raise ValueError("bad chat id")
    d = CHAT_DIR / cid
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "chat.json.tmp"
    tmp.write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, d / "chat.json")
    try:                                          # readable copy for the folder view; never blocks the save
        (d / "chat.txt").write_text(chat_txt(c), encoding="utf-8")
    except OSError:
        pass


def _chat_run_access_locked(run: dict, access: dict | None = None) -> bool:
    """Whether the persistent switches disable this run's role.

    The caller normally holds CHAT_RUN_LOCK. Reading the saved state again there
    prevents a stale access snapshot from letting a finishing run save afterwards.
    """
    a = chat_access_get() if access is None else access
    if a.get("chat_off") is True:
        return True
    return (run.get("role") or "family") != "admin" and a.get("family_chat_off") is True


def _chat_run_stop_requested(run: dict, stop_check) -> bool:
    """Check both the run event and the current persistent lock under CHAT_RUN_LOCK."""
    if stop_check and stop_check():
        return True
    if _chat_run_access_locked(run):
        run["event"].set()
        return True
    return False


def _chat_save_run(c: dict, run: dict, stop_check) -> bool:
    """Save the final answer without racing a stop or an access change.

    The stop request, access update and this final write use CHAT_RUN_LOCK. If the
    stop or lock wins, no write starts. If the write wins, the access update still
    sets the event for a ``finishing`` run, so the later done confirmation is blocked.
    """
    with CHAT_RUN_LOCK:
        if _chat_run_stop_requested(run, stop_check):
            return False
        run["finishing"] = True
        try:
            chat_save(c)
        except Exception:
            run["finishing"] = False
            raise
        return True


def _chat_begin_final_done(run: dict, stop_check) -> bool:
    """Make a successful, still enabled finish win the race with a late stop."""
    with CHAT_RUN_LOCK:
        if _chat_run_stop_requested(run, stop_check):
            return False
        run["finishing"] = True
        return True


def chat_txt_refresh() -> None:
    """Write chat.txt for older chats that have none yet (runs once at startup)."""
    try:
        entries = list(CHAT_DIR.iterdir())
    except OSError:
        return
    for d in entries:
        try:
            if not d.is_dir() or not chat_id_ok(d.name) or (d / "chat.txt").exists():
                continue
            cj = d / "chat.json"
            if not cj.exists():
                continue
            c = json.loads(cj.read_text(encoding="utf-8"))
            if isinstance(c, dict):
                (d / "chat.txt").write_text(chat_txt(c), encoding="utf-8")
        except Exception:
            continue


def chat_folder_migrate() -> None:
    """Rename old random-id folders to readable names: prompt short form + date (once at startup).
    Only the 'id' field inside chat.json changes; the content stays untouched."""
    try:
        entries = list(CHAT_DIR.iterdir())
    except OSError:
        return
    for d in entries:
        try:
            if not d.is_dir() or not chat_id_ok(d.name):
                continue
            if not (len(d.name) <= 32 and all(c in "0123456789abcdef" for c in d.name)):
                continue                    # already a readable name
            cj = d / "chat.json"
            if not cj.exists():
                continue
            c = json.loads(cj.read_text(encoding="utf-8"))
            if not isinstance(c, dict):
                continue
            src = str(c.get("title") or "").strip()
            if not src:
                for m in c.get("messages") or []:
                    if isinstance(m, dict) and m.get("role") == "user":
                        src = _chat_msg_text(m).strip()
                        break
            ts = datetime.now().strftime("%Y-%m-%d_%H-%M")
            try:
                ts = datetime.strptime(str(c.get("created") or "")[:16],
                                       "%d.%m.%Y %H:%M").strftime("%Y-%m-%d_%H-%M")
            except ValueError:
                pass
            base = chat_slug(src)
            new = base + "_" + ts
            while (CHAT_DIR / new).exists():
                new = base + "_" + ts + "_" + secrets.token_hex(2)
            d.rename(CHAT_DIR / new)
            c["id"] = new
            chat_save(c)
        except Exception:
            continue


def chat_folder_open() -> bool:
    """Open the chats folder in the PC's file explorer; True when it could be started."""
    try:
        CHAT_DIR.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["explorer.exe", str(CHAT_DIR)])
        return True
    except Exception:
        return False


chat_folder_migrate()
chat_txt_refresh()


def chat_new(title: str = "", first: str = "") -> dict:
    """New chat. Id/folder name: short form of the first prompt + date_time (readable in Explorer)."""
    base = chat_slug(first or title)
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M")
    cid = base + "_" + ts
    while (CHAT_DIR / cid).exists():     # same prompt in the same minute: short suffix
        cid = base + "_" + ts + "_" + secrets.token_hex(2)
    c = {"id": cid, "title": (title or "").strip()[:80], "created": now_str(),
         "updated": now_str(), "system_prompt": "", "messages": []}
    chat_save(c)
    return c


class ChatTitleTaken(Exception):
    """Another chat already carries the requested title (plan T6: rename blocks it)."""


def chat_title_taken(title: str, cid: str) -> bool:
    """True when ANOTHER chat already carries this title: case-insensitive, exact after
    strip (plan T6). The chat's own title never counts - keeping or re-confirming its
    name is not a conflict."""
    t = str(title or "").strip().casefold()
    if not t:
        return False
    try:
        entries = list(CHAT_DIR.iterdir())
    except OSError:
        return False
    for d in entries:
        try:
            if not d.is_dir() or not chat_id_ok(d.name) or d.name == cid:
                continue
            c = json.loads((d / "chat.json").read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(c, dict) and str(c.get("title") or "").strip().casefold() == t:
            return True
    return False


def chat_auto_title(cid: str, question: str, suggested) -> str:
    """Title for a chat the model just answered for the first time (plan T6): the model's
    suggestion, else the truncated question, else "Chat". When another chat already owns
    the title a time is appended - auto titles never block, they only stay unique."""
    t = (str(suggested or "").strip() or str(question or "").strip()[:60] or "Chat")[:80]
    if chat_title_taken(t, cid):
        t = (t + " " + datetime.now().strftime("%d.%m.%Y %H:%M"))[:80]
    return t


def chat_delete(cid: str) -> bool:
    if not chat_id_ok(cid) or not _chat_path(cid).exists():
        return False
    try:
        _chat_path(cid).unlink()
        shutil.rmtree(CHAT_DIR / cid)   # the folder also holds chat.txt (and possibly a .tmp)
    except OSError:
        return False
    # Weg B (18.12.): das Loeschen eines Chats beruehrt die gemeinsame Bibliothek NIE -
    # ihre Dateien und Zeilen gehoeren nicht zum Chat.
    return True


def chat_rename(cid: str, title) -> dict | None:
    """Rename an admin chat (Topse 13.12.: pencil at the top). Title only — the id and
    the folder name stay, they are storage keys. None when the chat is missing or the
    title is empty; raises ChatTitleTaken when another chat already carries the title
    (plan T6: duplicates blocked right here, case-insensitive after strip). The auto
    LLM title only ever fills an empty title (chat_send), so a manually chosen name can
    never be overwritten afterwards. Weg B (18.12.): die Bibliothek haengt an keinem
    Chat, es gibt keinen Ordner mehr mitzuumbenennen."""
    c = chat_load(cid)
    title = str(title or "").strip()[:80]
    if c is None or not title:
        return None
    if chat_title_taken(title, cid):
        raise ChatTitleTaken(title)
    c["title"] = title
    c["updated"] = now_str()
    chat_save(c)
    return c


def chat_access_locked(ctx: dict) -> bool:
    """The persistent admin switches take precedence over the per-device chat flag.
    The global switch also covers the local PC and every network admin."""
    access = chat_access_get()
    if access["chat_off"]:
        return True
    return ctx_role(ctx) != "admin" and access["family_chat_off"]


def chat_request_locked(path: str, ctx: dict) -> bool:
    """Block chat APIs while a persistent lock is active. Access management and stop
    remain available so an admin can re-enable the chat or stop a remaining run."""
    if path in ("/api/chat/access", "/api/chat/stop"):
        return False
    if not (path == "/api/chats" or path.startswith("/api/chats/") or path.startswith("/api/chat/")):
        return False
    return chat_access_locked(ctx)


def chat_device_allowed(ctx: dict) -> bool:
    """The device permission without the two persistent admin switches."""
    if ctx_role(ctx) == "admin":
        return True
    return bool((ctx.get("device") or {}).get("chat"))


def chat_allowed(ctx: dict) -> bool:
    """Chat access: the persistent locks first, then admin devices always and family
    devices only with the per-device 'chat' flag (default off, set on /devices)."""
    if chat_access_locked(ctx):
        return False
    return chat_device_allowed(ctx)


def _chat_owner(ctx: dict) -> str:
    return "local" if ctx["local"] else str((ctx.get("device") or {}).get("id") or "")


def _chat_normalize_run_id(value) -> str | None:
    """Use the same trimmed, bounded run id on send and stop."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value[:128] if value else None


def chat_stop_request(ctx: dict, run_id: str | None = None) -> str | None:
    """Stop only the caller's active run with its exact, normalized run id.

    A missing id is never a wildcard: a delayed or generic stop must not hit a
    different run (or the next run) merely because it belongs to the same owner.
    """
    if run_id is None:
        return "run_id_required"
    run_id = _chat_normalize_run_id(run_id)
    if run_id is None:
        return "bad_run_id"
    owner = _chat_owner(ctx)
    role = ctx_role(ctx)
    with CHAT_RUN_LOCK:
        run = CHAT_RUN
        if not run or not run.get("active"):
            return "no_running_chat"
        if run.get("owner") != owner or run.get("role") != role:
            return "chat_not_owner"
        if run.get("run_id") != run_id:
            return "stale_run"
        locked = chat_access_locked(ctx)
        if not chat_device_allowed(ctx) and not locked:
            return "chat_disabled"
        if run.get("finishing") and not locked:
            # Without a persistent lock, the final write already owns the run. A
            # later stop must not claim that a stored answer was discarded.
            return "no_running_chat"
        # A persistent lock may stop even a finishing run: its final done and any
        # later save must observe the event set here.
        run["event"].set()
        response = run.get("response")
    if response is not None:
        try:
            response.close()
        except Exception:
            pass
    return None


def _chat_stop_disabled_run(access: dict) -> tuple[int, object]:
    """Return the stop count and response while CHAT_RUN_LOCK is held."""
    stop_admin = bool(access.get("chat_off"))
    stop_family = stop_admin or bool(access.get("family_chat_off"))
    run = CHAT_RUN
    if not run or not run.get("active"):
        return 0, None
    role = run.get("role") or "family"
    if role == "admin" and not stop_admin:
        return 0, None
    if role != "admin" and not stop_family:
        return 0, None
    run["event"].set()
    return 1, run.get("response")


def _chat_close_run_response(response) -> None:
    if response is not None:
        try:
            response.close()
        except Exception:
            pass


def _chat_stop_device_run_locked(dev_id: str):
    """Mark only this device's active run stopped; CHAT_RUN_LOCK is held.

    The returned response is closed by the caller after releasing both locks.
    Local admin runs have owner 'local' and therefore are never matched here.
    """
    run = CHAT_RUN
    if not run or not run.get("active") or run.get("owner") != dev_id:
        return None
    run["event"].set()
    return run.get("response")


def chat_stop_disabled_runs(access: dict | None = None) -> int:
    """Stop the active run when the saved access state disables its role.

    The optional snapshot is kept for older callers but deliberately not trusted:
    a stale or directly supplied value must not override the current saved state.
    This is an administrative lock, not an owner stop request.
    """
    with CHAT_RUN_LOCK:
        stopped, response = _chat_stop_disabled_run(chat_access_get())
    _chat_close_run_response(response)
    return stopped


def chat_access_update(body: dict) -> tuple[dict, int]:
    """Persist access and stop affected runs as one serialized operation.

    The run lock also covers the settings write. A final chat save therefore
    either finishes before this operation or observes the stop event afterwards;
    it can never write after a lock has become visible.
    """
    with CHAT_RUN_LOCK:
        access = chat_access_set(body)
        stopped, response = _chat_stop_disabled_run(access)
    _chat_close_run_response(response)
    return access, stopped


def _chat_run_finish(run: dict, stopped: bool) -> str:
    global CHAT_RUN
    with CHAT_RUN_LOCK:
        if _chat_run_access_locked(run):
            run["event"].set()
        run["active"] = False
        if CHAT_RUN is run:
            CHAT_RUN = None
        return "done" if not stopped else ("stopped" if run["event"].is_set() else "error")


def chat_engine_pick() -> tuple[str | None, str, str | None, dict]:
    """The chat target is the model that is loaded right now - same order and key handling as
    speed_test(): Basalt -> Strata -> user engines. Returns (engine, base_url, model, headers);
    engine is None when nothing is loaded. API keys stay server-side and are never returned."""
    code, body = http_get(f"http://127.0.0.1:{PORTS['basalt']}/health", timeout=3)
    try:
        b = json.loads(body) if code == 200 else {}
    except Exception:
        b = {}
    if b.get("loaded") and b.get("model"):
        headers = {}
        if BASALT_KEY.exists():
            headers["Authorization"] = "Bearer " + BASALT_KEY.read_text(encoding="utf-8-sig").strip()
        return "Basalt", f"http://127.0.0.1:{PORTS['basalt']}", str(b["model"]), headers
    st = strata_model()
    if st.get("model"):
        port, key = _strata_endpoint()
        return "Strata", f"http://127.0.0.1:{port}", str(st["model"]), ({"Authorization": f"Bearer {key}"} if key else {})
    held = next(((e, pr) for e in ENGINES if source_enabled(e["id"])
                 for pr in [engine_probe(e)] if pr["loaded"]), None)
    if held:
        e, pr = held
        return e["name"], e["base_url"], str(pr["loaded"][0]), _engine_headers(e)
    return None, "", None, {}


def _chat_cap_msg(m: dict, cap: int) -> dict:
    """Copy of a message with its text capped at `cap` chars - for the model context only.
    The stored message is never mutated, so the full answer stays on disk and in the UI
    (a single huge answer must not empty the context window)."""
    c = m.get("content")
    if isinstance(c, str):
        out = dict(m)
        out["content"] = c[:cap]
        return out
    if isinstance(c, list):
        parts = []
        for p in c:
            if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str):
                parts.append({"type": "text", "text": p["text"][:cap]})
            else:
                parts.append(p)
        out = dict(m)
        out["content"] = parts
        return out
    return m


def _chat_window(msgs: list, max_messages: int = CHAT_MAX_MESSAGES, max_chars: int = CHAT_MAX_CHARS) -> list:
    """Admin context window: leading summary markers stay, then the last max_messages
    messages within the character budget. Never starts with an orphan assistant reply.
    Each message is capped at CHAT_MSG_MAX_CHARS so one huge answer cannot empty the window."""
    # markers go upstream as plain system notes (OpenAI contract: every message needs content)
    head = [{"role": "system", "content": s} for s in
            (str(m.get("summary") or "").strip()[:4000] for m in msgs if m.get("marker")) if s]
    body = [m for m in msgs if not m.get("marker")][-max_messages:]
    body = [_chat_cap_msg(m, CHAT_MSG_MAX_CHARS) for m in body]
    while body and sum(len(_chat_msg_text(m)) for m in body) > max_chars:
        body = body[1:]
    if body and body[0].get("role") == "assistant":
        body = body[1:]
    return head + body


def chat_has_old(msgs: list) -> bool:
    """True when there are more than CHAT_KEEP_RECENT real messages (something to summarize)."""
    return sum(1 for m in msgs if not m.get("marker")) > CHAT_KEEP_RECENT


def _chat_regen_pair(chat):
    """"Neu generieren" (17.12., Punkt 2): Index der letzten nicht-leeren Assistant-
    Antwort und der Frage davor — oder (None, None), wenn es nichts zu regenerieren
    gibt. Frage und Antwort muessen paarweise da sein: eine einsame Frage ohne
    Antwort laesst nichts neu werden."""
    ml = (chat or {}).get("messages") or []
    aidx = qidx = None
    for i in range(len(ml) - 1, -1, -1):
        if ml[i].get("role") == "assistant" and str(ml[i].get("content") or "").strip():
            aidx = i
            break
    if aidx is not None:
        for i in range(aidx - 1, -1, -1):
            if ml[i].get("role") == "user":
                qidx = i
                break
    return aidx, qidx


def _chat_speed(tokens, start, last):
    """tok/s for a finished chat round (17.12.): numerator and denominator cover the
    SAME tokens - the whole completion (thinking chunks included, the way Basalt
    counts them in completion_tokens) over the whole generation window (first
    generated chunk .. last answer chunk). Same convention as the engine's own
    eval rate. None when there is nothing measurable."""
    if not tokens or tokens <= 1 or start is None or last is None:
        return None
    return round((tokens - 1) / max(last - start, 1e-3), 1)


# News-intent hints for chat_websearch: when the question contains one of these
# (case-insensitive substring), the search tries SearXNG's news category first —
# for plain "top news" queries search engines rank portal homepages far too high.
# The list is deliberately narrow (live probe 13.12.): event questions ("heute",
# "was ist los", "aktuell") must NOT go into the news category — there the news
# index returned 2 junk hits instead of 20 good event pages. Freshness words only
# set time_range (below). An empty news search falls back to the plain one.
_CHAT_NEWS_HINTS = ("news", "nachricht", "schlagzeil", "eilmeldung", "headlin", "breaking")
# Freshness hints (Topse 13.12.: old hits for "heute in Berlin"): current questions
# also get SearXNG's time_range, so the engines only rank recent pages. Day-level
# first; the week-level list catches "diese Woche"/"latest"-style questions.
_CHAT_FRESH_DAY = ("heute", "today")
_CHAT_FRESH_WEEK = ("diese woche", "this week", "aktuell", "neuest", "latest", "current")


def _searxng_search(q: str, extra: dict) -> tuple[list[dict], str | None]:
    """One SearXNG JSON search (top-10 results, error key). Helper of chat_websearch.
    The cap was top-5 until 13.12.; the live probe showed SearXNG has 20 good hits
    for event questions, so more of them reach the model now (Topse: quality over
    speed). Snippets grew 400 -> 600 characters for the same reason."""
    params = {"q": q, "format": "json"}
    params.update(extra)
    url = CHAT_SEARXNG_URL.rstrip("/") + "/search?" + urlencode(params)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "locaidash-chat"})
        with urllib.request.urlopen(req, timeout=6) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        return [], "json_disabled" if e.code in (403, 501) else "unavailable"
    except Exception:
        return [], "unavailable"
    results = []
    try:
        for item in (data.get("results") or [])[:10]:
            if not isinstance(item, dict):
                continue
            u = str(item.get("url") or "")
            if not u.startswith(("http://", "https://")):
                continue
            # pubdate/publishedDate: the engine's freshness hint, normalised to DD.MM.YYYY
            # ("" when the hint is empty or unparseable) so list and model context agree.
            results.append({"title": str(item.get("title") or "")[:200], "url": u[:500],
                            "snippet": str(item.get("content") or "")[:600],
                            "date": _chat_norm_date(item.get("pubdate") or item.get("publishedDate"))})
    except Exception:
        pass
    if not results:
        return [], "empty"
    return results, None


def _chat_url_host(url: str) -> str:
    """Lowercase hostname of a result URL ('' when it cannot be parsed)."""
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _chat_host_match(host: str, domain: str) -> bool:
    """True when host is the domain itself or a subdomain of it (www.x.com matches x.com)."""
    return bool(host) and bool(domain) and (host == domain or host.endswith("." + domain))


# Social networks: usable, but no event page or article — they sort behind real pages
# in the merged search results (13.12., junk idea 5). Instagram showed up for a
# plain "was ist heute in Berlin los?" question.
_CHAT_SOCIAL = ("instagram.com", "facebook.com", "tiktok.com", "x.com", "twitter.com",
                "threads.net", "pinterest.com", "pinterest.de", "youtube.com",
                "reddit.com", "linkedin.com", "quora.com")


def _chat_is_social(url: str) -> bool:
    h = _chat_url_host(url)
    return any(_chat_host_match(h, d) for d in _CHAT_SOCIAL)


def _chat_fresh_range(query: str) -> str | None:
    """"day"/"week" when the question asks for something current, else None. Shared by
    chat_websearch (time_range) and chat_search_rounds (deeper article reads)."""
    ql = (query or "").lower()
    if any(h in ql for h in _CHAT_FRESH_DAY):
        return "day"
    if any(h in ql for h in _CHAT_FRESH_WEEK):
        return "week"
    return None


def chat_websearch(query: str, stop_check=None) -> tuple[list[dict], str | None]:
    """Local SearXNG JSON API on loopback (plan T4). SearXNG must have the json format
    enabled, otherwise it answers 403/501. Returns (top-10 results, error key); the error
    key is one of None, "no_query", "unavailable", "json_disabled", "empty", "all_excluded".
    News-style questions search with categories=news first (real articles instead of
    portal homepages); when that stays empty the plain search runs as a fallback.
    Current questions ("heute", "diese Woche", …) also get SearXNG's time_range so
    stale pages drop out, and today's date travels in the query itself (live probe
    D 13.12.: the portals for events rarely carry pubdate). The gear's source lists
    post-filter the hits: excluded domains never reach the model, preferred domains
    are moved to the front (the rest stays behind them). An optional stop_check
    prevents the fallback search after a chat stop."""
    def stopped():
        return bool(stop_check and stop_check())

    q = (query or "").strip()
    if not q:
        return [], "no_query"
    if stopped():
        return [], None
    ql = q.lower()
    extra = {"categories": "news"} if any(h in ql for h in _CHAT_NEWS_HINTS) else {}
    fr = _chat_fresh_range(q)
    if fr:
        extra["time_range"] = fr
    if extra.get("time_range"):
        # live probe D 13.12.: today's date in the query makes the engines return
        # exactly today's events ("Veranstaltungen Berlin 13.12.2026" -> 20 precise
        # hits). These portals rarely carry pubdate, so the date travels in the query.
        q = q + " " + time.strftime("%d.%m.%Y")
    hits, err = _searxng_search(q, extra)
    if stopped():
        return hits, err
    if extra and not hits:
        hits, err = _searxng_search(q, {})
        if stopped():
            return hits, err
    if stopped():
        return hits, err
    st = chat_settings_get()
    pref, excl = st["web_preferred"], st["web_excluded"]
    if hits and (pref or excl):
        kept = [r for r in hits
                if not any(_chat_host_match(_chat_url_host(r.get("url", "")), d) for d in excl)]
        if pref:   # stable sort: preferred sources first, the rest stays behind them
            kept.sort(key=lambda r: 0 if any(_chat_host_match(_chat_url_host(r.get("url", "")), d)
                                             for d in pref) else 1)
        if not kept:
            return [], "all_excluded"
        hits = kept
    return ([], None) if stopped() else (hits, err)


# --- Artikel nachlesen (13.12., Idee 1): der Volltext der Suchtreffer als Modell-Kontext.
# Nur Stdlib: urllib fuer den Download, HTMLParser fuer die Textextraktion.
class _ChatTextExtractor(HTMLParser):
    """Sammelt den lesbaren Text aus HTML: Script/Style und aehnliches wird uebersprungen,
    Block-Elemente erzeugen Zeilenumbrueche."""
    _SKIP = {"script", "style", "noscript", "template", "head", "svg"}
    _BLOCK = {"p", "div", "br", "li", "ul", "ol", "tr", "table", "section", "article",
              "header", "footer", "main", "aside", "blockquote",
              "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip += 1
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.parts.append(data)


def _chat_html_text(html: str) -> str:
    """Lesbarer Text aus einem HTML-Dokument ('' bei Parse-Fehler): Whitespace kollabiert,
    leere Zeilen entfallen."""
    try:
        p = _ChatTextExtractor()
        p.feed(html)
        p.close()
    except Exception:
        return ""
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(p.parts))
    return "\n".join(ln.strip() for ln in text.splitlines() if ln.strip())


def _chat_fetch_page_text(url: str) -> str:
    """Laedt eine Seite herunter und gibt ihren lesbaren Text zurueck (Idee 1). '' bei
    Fehlern oder nicht-HTML/text. Limits: Download-Groesse, Zeichen pro Artikel, Timeout."""
    u = url.lower().split("?")[0]
    if not url.lower().startswith(("http://", "https://")) or u.endswith(".pdf"):
        return ""
    req = urllib.request.Request(url, headers={"User-Agent": "locaidash-chat",
                                               "Accept": "text/html,application/xhtml+xml,text/plain;q=0.8,*/*;q=0.5"})
    try:
        with urllib.request.urlopen(req, timeout=CHAT_FETCH_TIMEOUT) as r:
            ctype = (r.headers.get("Content-Type") or "").lower()
            if ctype and "html" not in ctype and "plain" not in ctype and "xml" not in ctype:
                return ""
            raw = r.read(CHAT_FETCH_MAX_BYTES)
    except Exception:
        return ""
    return _chat_html_text(raw.decode("utf-8", "replace"))[:CHAT_ARTICLE_CHARS]


def _chat_fetch_articles(hits: list[dict], top: int = CHAT_ARTICLE_TOP,
                         budget: int = CHAT_ARTICLE_TOTAL, stop_check=None) -> str:
    """Volltexte der Top-'top'-Treffer als ein Kontextblock ('' wenn nichts
    lesbar ist). Jeder Artikel mit Quellenzeile, klar voneinander getrennt.
    'budget' ist die Gesamtzeichen-Grenze (Recherche-Modus: groesser).
    Bei einem gestoppten Lauf wird kein weiterer Seitenabruf gestartet."""
    parts: list[str] = []
    total = 0
    for h in hits[:top]:
        if stop_check and stop_check():
            return ""
        t = _chat_fetch_page_text(h.get("url", ""))
        if stop_check and stop_check():
            return ""
        if not t:
            continue
        part = f"=== {h.get('title') or h.get('url')} ({h.get('url')}) ===\n{t}"
        parts.append(part)
        total += len(part)
        if total >= budget:
            break
    return "\n\n".join(parts)[:budget]


def _chat_search_followup(query: str, hits: list[dict], base: str, model: str,
                          headers: dict, deep: bool = False, run: dict | None = None,
                          stop_check=None) -> str | None:
    """Idee 4 (begrenzt): Das Modell entscheidet, ob eine weitere Suchrunde sinnvoll ist
    und mit welcher Frage. Neue Suchanfrage oder None, wenn kein Follow-up kommt.
    'deep' (Recherche-Schalter): mehr Treffer als Kontext + Teilfragen-Prompt."""
    lines = "\n".join(f"- {h.get('title') or ''}: {str(h.get('snippet') or '')[:120]}"
                      for h in hits[:12 if deep else 8]) or "-"
    model_kw = {"run": run, "stop_check": stop_check} if run is not None else {}
    out = _chat_model_call(base, model, headers,
                           [{"role": "system", "content": CHAT_FOLLOWUP_PROMPT_DEEP if deep else CHAT_FOLLOWUP_PROMPT},
                            {"role": "user", "content": f"Frage: {query[:500]}\nBisherige Treffer:\n{lines}"}],
                           CHAT_FOLLOWUP_MAX_OUT, timeout=CHAT_FOLLOWUP_TIMEOUT, **model_kw)
    if not out or (stop_check and stop_check()):
        return None
    if not re.search(r'"weiter"\s*:\s*(?:true|wahr|yes|ja)\b', out, re.I):
        return None
    m = re.search(r'"frage"\s*:\s*"([^"]{3,160})"', out)
    if not m:
        return None
    nq = m.group(1).strip()
    if not nq or nq.casefold() == (query or "").casefold():
        return None
    return nq


def chat_search_rounds(query: str, base: str, model: str, headers: dict, lang: str,
                       emit=None, deep: bool = False, run: dict | None = None,
                       stop_check=None) -> tuple[list[dict], str | None, str]:
    """Mehrrundige Websuche (13.12., Ideen 1+4). Runde 1 laeuft mit der Frage; danach darf
    das Modell bis CHAT_SEARCH_MAX_ROUNDS Runden Gesamtheit verlangen, jeweils mit einer
    konkret anderen Suchanfrage. Treffer werden ueber URL dedupliziert zusammengefuehrt
    (Cap CHAT_SEARCH_HITS_CAP). Danach werden die Top-Treffer vollstaendig gelesen (Idee 1).
    'deep' (Recherche-Schalter, Topse 13.12.): bis CHAT_SEARCH_MAX_ROUNDS_DEEP Runden,
    Cap CHAT_SEARCH_HITS_CAP_DEEP, CHAT_ARTICLE_TOP_DEEP Volltexte mit groesserem Budget.
    emit(obj) schickt Progress-Frames oder None. Gibt (Treffer, Fehlercode der letzten
    Runde, Artikel-Block) zurueck."""
    max_r = CHAT_SEARCH_MAX_ROUNDS_DEEP if deep else CHAT_SEARCH_MAX_ROUNDS
    cap = CHAT_SEARCH_HITS_CAP_DEEP if deep else CHAT_SEARCH_HITS_CAP
    hits_all: list[dict] = []
    seen: set = set()
    seen_t: set = set()   # title+domain key: the same page under a second URL stays out
    werr: str | None = None
    fresh = False         # any round asked for something current -> more full texts read
    q = query
    for rnd in range(1, max_r + 1):
        if stop_check and stop_check():
            return hits_all[:cap], werr, ""
        if emit:
            emit({"type": "progress", "text": tr("Suche im Web", lang)})
        fresh = fresh or bool(_chat_fresh_range(q))
        search_kw = {"stop_check": stop_check} if stop_check is not None else {}
        hits, werr = chat_websearch(q, **search_kw)
        if stop_check and stop_check():
            return hits_all[:cap], werr, ""
        for h in hits:
            u = h.get("url")
            if not u or u in seen:
                continue
            # junk filter (13.12.): hits without a title are never a usable source
            if not str(h.get("title") or "").strip():
                continue
            # live probe 13.12.: rausgegangen.de twice with the same title, different URL
            tk = _chat_url_host(u) + "|" + re.sub(r"\W+", " ", (h.get("title") or "").lower()).strip()[:80]
            if tk in seen_t:
                continue
            seen.add(u)
            seen_t.add(tk)
            hits_all.append(h)
        if rnd >= max_r or not base or not model:
            break
        if stop_check and stop_check():
            return hits_all[:cap], werr, ""
        nq = _chat_search_followup(q, hits_all, base, model, headers, deep=deep,
                                   run=run, stop_check=stop_check)
        if stop_check and stop_check():
            return hits_all[:cap], werr, ""
        if not nq:
            break
        q = nq
    # junk ranking (13.12., Idee 5): social networks sort behind real pages, and for
    # German questions hits with almost-only non-Latin titles go to the back too —
    # both stable, so the order inside each group stays as the engines ranked it
    de_q = _chat_german_like(query)

    def _junk_rank(h: dict) -> int:
        r = 0
        if _chat_is_social(h.get("url", "")):
            r += 1
        if de_q:
            letters = [c for c in str(h.get("title") or "") if c.isalpha()]
            latin = sum(1 for c in letters if re.match(r"[a-zäöüß]", c.lower()))
            if letters and latin / len(letters) < 0.5:
                r += 1
        return r

    if stop_check and stop_check():
        return hits_all[:cap], werr, ""
    hits_all.sort(key=_junk_rank)
    articles = ""
    if hits_all:
        if emit:
            emit({"type": "progress", "text": tr("Artikel lesen", lang)})
        fetch_kw = {"stop_check": stop_check} if stop_check is not None else {}
        if deep:
            articles = _chat_fetch_articles(hits_all, top=CHAT_ARTICLE_TOP_DEEP,
                                            budget=CHAT_ARTICLE_TOTAL_DEEP, **fetch_kw)
        else:
            articles = _chat_fetch_articles(hits_all,
                                            top=CHAT_ARTICLE_TOP_FRESH if fresh else CHAT_ARTICLE_TOP,
                                            **fetch_kw)
    return hits_all[:cap], werr, articles


def _chat_model_call(base: str, model: str, headers: dict, messages: list, max_tokens: int,
                     timeout: float = 120, run: dict | None = None, stop_check=None) -> str | None:
    """One non-streaming completion against the already-picked engine. None on any error
    (the caller decides how to report it). Keys stay server-side. With a registered run,
    the request can be cancelled and its response is closed by the stop endpoint."""
    payload = {"model": model, "stream": False, "max_tokens": max_tokens, "messages": messages}
    req = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(payload).encode("utf-8"),
                                 headers={**headers, "Content-Type": "application/json"}, method="POST")
    if run is None:
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                obj = json.loads(r.read().decode("utf-8", "replace"))
            return str(obj["choices"][0]["message"].get("content") or "").strip() or None
        except Exception:
            return None

    cancelled = threading.Event()
    result_q: "queue.Queue" = queue.Queue()

    def _stopped() -> bool:
        try:
            return (cancelled.is_set() or run["event"].is_set()
                    or bool(stop_check and stop_check()))
        except Exception:
            return True

    def _close_response(response) -> None:
        if response is None:
            return
        try:
            response.close()
        except Exception:
            pass

    def _request():
        response = None
        try:
            response = urllib.request.urlopen(req, timeout=timeout)
            with CHAT_RUN_LOCK:
                close = _stopped()
                if not close:
                    run["response"] = response
            if close:
                _close_response(response)
                return
            raw = response.read()
            obj = json.loads(raw.decode("utf-8", "replace"))
            value = str(obj["choices"][0]["message"].get("content") or "").strip() or None
            with CHAT_RUN_LOCK:
                if run.get("response") is response:
                    run["response"] = None
            if not _stopped():
                result_q.put(("ok", value))
        except Exception:
            with CHAT_RUN_LOCK:
                if response is not None and run.get("response") is response:
                    run["response"] = None
            if not _stopped():
                result_q.put(("error", None))
        finally:
            _close_response(response)

    threading.Thread(target=_request, daemon=True, name="chat-model-helper").start()
    while True:
        if _stopped():
            cancelled.set()
            with CHAT_RUN_LOCK:
                response = run.get("response")
            _close_response(response)
            return None
        try:
            kind, value = result_q.get(timeout=0.1)
            break
        except queue.Empty:
            continue
    if _stopped():
        cancelled.set()
        with CHAT_RUN_LOCK:
            response = run.get("response")
        _close_response(response)
        return None
    return value if kind == "ok" else None


# Does the question need a web search at all? (13.12.) The loaded model judges:
# one short YES/NO call before the answer, like the built-in search of other
# chat apps. Greetings, small talk and pure knowledge questions skip the search
# silently; only questions that need current information trigger it.
_CHAT_JUDGE_SYSTEM = (
    "You decide whether a question needs current information from the web. "
    "Answer YES when the question asks about things that change over time or are "
    "newer than your training data: news, prices, weather, schedules, releases, "
    "current events, or anything the user marks as recent. "
    "Answer NO for greetings, small talk, questions about you, general knowledge, "
    "math, translation, writing or coding help that does not depend on current "
    "events. The user message may carry the last conversation messages: a short "
    "follow-up ('and in Munich?', 'what else?') needs current info when the "
    "parent question did. Answer with exactly one word: YES or NO.")
# Reasoning models burn tokens on hidden thinking before the visible YES/NO —
# with a tiny budget the content stays empty and every judge call would fall
# back to searching (live test 13.12.). 128 leaves headroom, costs ~0.3 s.
_CHAT_JUDGE_MAX_TOKENS = 128
_CHAT_JUDGE_TIMEOUT = 15
_CHAT_JUDGE_YES = {"yes", "ja", "j", "y", "true"}
_CHAT_JUDGE_NO = {"no", "nein", "n", "false"}


def _chat_judge_parse(text: str | None) -> bool | None:
    """YES/NO from the judge's first word; None when the answer is unclear."""
    if not text:
        return None
    words = re.findall(r"[a-z]+", text.lower())
    if not words:
        return None
    if words[0] in _CHAT_JUDGE_YES:
        return True
    if words[0] in _CHAT_JUDGE_NO:
        return False
    return None


def chat_search_judge(query: str, base: str, model: str, headers: dict, context: str = "",
                      run: dict | None = None, stop_check=None) -> bool:
    """True when the question needs current information. The model decides from the
    question plus (optionally) the last conversation messages — a short follow-up
    inherits the current-info need of the parent question (13.12.); on any failure
    (unclear answer, timeout, engine error) the search runs anyway — the
    conservative old behaviour."""
    q = (query or "").strip()[:500]
    if not q:
        return False
    ctx = (context or "").strip()[:800]
    model_kw = {"run": run, "stop_check": stop_check} if run is not None else {}
    verdict = _chat_judge_parse(_chat_model_call(
        base, model, headers,
        [{"role": "system", "content": _CHAT_JUDGE_SYSTEM},
         {"role": "user", "content": (f"Letzte Nachrichten:\n{ctx}\n\n" if ctx else "") + q}],
        max_tokens=_CHAT_JUDGE_MAX_TOKENS, timeout=_CHAT_JUDGE_TIMEOUT, **model_kw))
    if stop_check and stop_check():
        return False
    return True if verdict is None else verdict


def _chat_date_line() -> dict:
    """Runtime fact: today's date. In the live test the model answered 'mir ist heute
    Datum nicht bekannt' — the context never told it. Weekday name stays English
    (locale-independent %A in C locale); the numeric date is unambiguous."""
    return {"role": "system", "content": "Today is " + time.strftime("%A, %d.%m.%Y") + "."}


# Cheap "did the user write German?" heuristic for one extra system line (Topse 13.12.:
# small models leaked English tokens into German answers despite prompt rule 1). German
# umlauts/ß settle it; otherwise two or more German function words in at least a quarter
# of the tokens. English questions stay unaffected, they keep prompt rule 1 only.
_DE_MARKERS = ("ä", "ö", "ü", "ß")
_DE_STOP = frozenset(("der", "die", "das", "und", "ist", "war", "nicht", "ein", "eine",
                      "mit", "auf", "für", "ich", "du", "wir", "ihr", "sie", "es", "was",
                      "wer", "wie", "wo", "wann", "heute", "morgen", "gestern", "bitte",
                      "danke", "auch", "noch", "schon", "nur", "aber", "oder", "wenn",
                      "dass", "weil", "kann", "muss", "soll", "hat", "haben", "sein",
                      "zeit", "tag", "jahr", "hallo"))


def _chat_german_like(text: str) -> bool:
    t = (text or "").lower()
    if any(m in t for m in _DE_MARKERS):
        return True
    words = re.findall(r"[a-zäöüß]+", t)
    if len(words) < 3:
        return False
    hits = sum(1 for w in words if w in _DE_STOP)
    return hits >= 2 and hits / len(words) >= 0.25


def _chat_cjk_on(msgs: list) -> bool:
    """Whether the CJK filter applies to this request (13.12., Topse): the question -
    the last user message, so "Weiter" continuations count too - must read German.
    A genuinely Chinese question keeps its Chinese answer."""
    q = ""
    for m in reversed(msgs or []):
        if m.get("role") == "user":
            q = _chat_msg_text(m)
            break
    return _chat_german_like(q)


def _chat_identity_line(engine: str, model: str) -> dict:
    """Runtime fact appended to every chat (admin + family): which engine/model is
    answering right now. The prompt never tells the model its own name, so rule 4
    ("say when you don't know") made it deny knowing which model it is (13.12.)."""
    return {"role": "system",
            "content": "Runtime note: you are answering through locAIdash. The active model "
                       f"is {model}, served by the engine {engine}. Use this when asked which "
                       "model or engine you are."}


def chat_summarize(msgs: list, run: dict | None = None, stop_check=None) -> str | None:
    """Summarize the old page of a chat (plan T3): everything before the last
    CHAT_KEEP_RECENT real messages, older marker summaries included. Very long
    histories are summarized in bounded chunks and the chunk summaries are
    merged. None when there is nothing to summarize or the model fails."""
    idx = [i for i, m in enumerate(msgs) if not m.get("marker")]
    if len(idx) <= CHAT_KEEP_RECENT:
        return None
    old = msgs[:idx[-CHAT_KEEP_RECENT]]

    def lines(ms):
        out = []
        for m in ms:
            t = _chat_msg_text(m).strip()
            if not t:
                continue
            if m.get("marker"):
                out.append("Zusammenfassung (aelterer Chat): " + t)
            else:
                out.append(("Nutzer" if m.get("role") == "user" else "Assistent") + ": " + t)
        return "\n".join(out)

    text = lines(old)
    if not text or (stop_check and stop_check()):
        return None
    engine, base, model, headers = chat_engine_pick()
    if not base or not model or (stop_check and stop_check()):
        return None
    sys_msg = {"role": "system", "content": CHAT_SUMMARY_PROMPT}
    model_kw = {"run": run, "stop_check": stop_check} if run is not None else {}

    def ask(txt: str) -> str | None:
        if stop_check and stop_check():
            return None
        out = _chat_model_call(base, model, headers,
                               [sys_msg, {"role": "user", "content": txt}],
                               CHAT_SUMMARY_MAX_OUT, **model_kw)
        if stop_check and stop_check():
            return None
        return out

    if len(text) <= CHAT_SUMMARY_MAX_IN:
        return ask(text)
    # bounded chunks at message boundaries, then merge the chunk summaries
    chunks, cur, cur_len = [], [], 0
    for m in old:
        t = len(_chat_msg_text(m))
        if cur and cur_len + t > CHAT_SUMMARY_MAX_IN:
            chunks.append(cur)
            cur, cur_len = [], 0
        cur.append(m)
        cur_len += t
    if cur:
        chunks.append(cur)
    parts = []
    for chunk in chunks:
        if stop_check and stop_check():
            return None
        part = ask(lines(chunk))
        if stop_check and stop_check():
            return None
        if part:
            parts.append(part)
    if not parts:
        return None
    merged = "\n".join("- " + p for p in parts)
    if len(merged) <= CHAT_SUMMARY_MAX_IN:
        return ask(merged)
    if stop_check and stop_check():
        return None
    return merged[:4000]


def chat_sum_short(text: str) -> str | None:
    """One- or two-sentence summary of a single message (the button under an AI
    answer). None when no engine is loaded or the model fails."""
    engine, base, model, headers = chat_engine_pick()
    if not base or not model:
        return None
    sys_msg = {"role": "system", "content": CHAT_SUMMARY_SHORT_PROMPT}
    out = _chat_model_call(base, model, headers,
                           [sys_msg, {"role": "user", "content": text[:CHAT_SUMMARY_MAX_IN]}],
                           CHAT_SUMMARY_SHORT_OUT)
    return out[:1000] if out else None


def _chat_followups_parse(out: str | None) -> list[str]:
    """Clean the model output into question chips: one question per line, strip bullets,
    numbering and surrounding quotes, drop empties and duplicates (case-insensitive),
    cap the count and the length of each chip."""
    qs = []
    for ln in (out or "").splitlines():
        s = ln.strip()
        s = re.sub(r"^(?:[-*•]|\d+[.)])\s*", "", s).strip()
        s = s.strip("\"'“”„‟‘’").strip()
        if s:
            qs.append(s[:CHAT_CHIP_CHARS])
    seen: set[str] = set()
    uniq: list[str] = []
    for s in qs:
        k = s.casefold()
        if k not in seen:
            seen.add(k)
            uniq.append(s)
    return uniq[:CHAT_CHIP_MAX]


def chat_followups(msgs: list) -> list[str]:
    """2-3 follow-up question suggestions for the recent chat (chips under the finished
    answer, 18.12.). The last few real messages are the context. [] when no engine is
    loaded, the model fails or nothing parses - the chips are sugar, never an error."""
    engine, base, model, headers = chat_engine_pick()
    if not base or not model:
        return []
    parts: list[str] = []
    total = 0
    for m in reversed([m for m in msgs if not m.get("marker")][-8:]):
        t = _chat_msg_text(m).strip()[:1500]
        if not t:
            continue
        line = ("Nutzer: " if m.get("role") == "user" else "Assistent: ") + t
        if total + len(line) + 2 > CHAT_CHIP_MAX_IN and parts:
            break                       # budget: the newest messages win
        parts.append(line)
        total += len(line) + 2
    if not parts:
        return []
    parts.reverse()
    out = _chat_model_call(base, model, headers,
                           [{"role": "system", "content": CHAT_CHIP_PROMPT},
                            {"role": "user", "content": "\n\n".join(parts)}],
                           CHAT_CHIP_OUT, timeout=CHAT_CHIP_TIMEOUT)
    return _chat_followups_parse(out)


def chat_title_suggest(text: str, base: str, model: str, headers: dict,
                       run: dict | None = None, stop_check=None) -> str | None:
    """A short 3-6 word topic title for a new chat (13.12., Strata-style). None when no
    engine is loaded or the model fails; the caller falls back to the first message."""
    t = (text or "").strip()[:CHAT_TITLE_MAX_IN]
    if not t or (stop_check and stop_check()):
        return None
    model_kw = {"run": run, "stop_check": stop_check} if run is not None else {}
    out = _chat_model_call(base, model, headers,
                           [{"role": "system", "content": CHAT_TITLE_PROMPT},
                            {"role": "user", "content": t}],
                           CHAT_TITLE_MAX_OUT, timeout=CHAT_TITLE_TIMEOUT, **model_kw)
    if not out or (stop_check and stop_check()):
        return None
    # first line only, strip surrounding quotes, collapse whitespace, hard cap
    title = re.sub(r"\s+", " ", out.strip().splitlines()[0].strip().strip("\"'“”‘’")).strip()[:80]
    return title or None


def chat_apply_summary(c: dict, summary: str, run: dict | None = None,
                       stop_check=None) -> bool:
    """Replace the summarized old page with one marker message (plan T3) and save.
    Returns True when the chat changed. A registered run also makes the final
    write stop-aware; direct callers keep the original behavior. The caller's
    dictionary changes only after a successful save, so a failed save cannot
    leave an unpersisted compaction behind."""
    if not summary or not chat_has_old(c.get("messages") or []):
        return False
    idx = [i for i, m in enumerate(c["messages"]) if not m.get("marker")]
    cut = idx[-CHAT_KEEP_RECENT]
    updated = dict(c)
    updated["messages"] = ([{"role": "system", "marker": True, "summary": summary[:4000]}]
                           + c["messages"][cut:])
    updated["updated"] = now_str()
    if run is None:
        chat_save(updated)
    elif not _chat_save_run(updated, run, stop_check):
        return False
    c.clear()
    c.update(updated)
    return True


# ---------------------------------------------------------------- memory ("Gedaechtnis")
def _memory_block_from(texts) -> str:
    """"Aus frueheren Gespraechen" system block from plain entry texts: the newest entries that
    fit the character budget, returned in chronological order. "" when nothing fits."""
    picked: list[str] = []
    budget = MEMORY_BLOCK_MAX
    for t in reversed([x.strip()[:MEMORY_ENTRY_MAX]
                       for x in (texts if isinstance(texts, list) else [])
                       if isinstance(x, str) and x.strip()][-MEMORY_MAX_ENTRIES:]):
        if budget - len(t) - 2 < 32:      # keep room for the header and at least one entry
            break
        picked.append(t)
        budget -= len(t) + 2
    if not picked:
        return ""
    picked.reverse()
    return "Aus frueheren Gespraechen (Memory):\n" + "\n".join("- " + t for t in picked)


def memory_load() -> list[dict]:
    """Memory entries from data/memory.json (admin side only, never leaves the PC).
    A broken or missing file simply means an empty memory."""
    try:
        d = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []
    out = []
    if isinstance(d, dict):
        for e in (d.get("entries") or [])[-MEMORY_MAX_ENTRIES:]:
            if not isinstance(e, dict):
                continue
            t = str(e.get("text") or "").strip()[:MEMORY_ENTRY_MAX]
            if not t:
                continue
            out.append({"id": str(e.get("id") or "")[:16], "datum": str(e.get("datum") or "")[:20],
                        "text": t, "chat": str(e.get("chat") or "")[:80]})
    return out


def memory_save(entries: list[dict]) -> None:
    try:
        MEMORY_FILE.write_text(json.dumps({"entries": entries[-MEMORY_MAX_ENTRIES:]},
                                          ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def memory_add(text: str, chat_id: str = "") -> dict:
    """One new entry (the "Memory" button under an AI answer). Once MEMORY_MAX_ENTRIES is
    reached, the oldest entries are dropped."""
    e = {"id": secrets.token_hex(4), "datum": now_str(),
         "text": str(text).strip()[:MEMORY_ENTRY_MAX], "chat": str(chat_id or "")[:80]}
    entries = memory_load()
    entries.append(e)
    memory_save(entries)
    return e


def memory_update(entry_id: str, text: str) -> dict | None:
    """Edit one entry by id (gear memory list). None when the id is unknown or the text empty."""
    text = str(text).strip()[:MEMORY_ENTRY_MAX]
    if not entry_id or not text:
        return None
    entries = memory_load()
    for e in entries:
        if e.get("id") == entry_id:
            e["text"] = text
            memory_save(entries)
            return e
    return None


def memory_delete(entry_id: str) -> bool:
    """Remove one entry by id (gear memory list). False when the id is unknown."""
    entries = memory_load()
    kept = [e for e in entries if e.get("id") != entry_id]
    if len(kept) == len(entries):
        return False
    memory_save(kept)
    return True


def memory_block() -> str:
    """The injection block for admin chats ("" when the memory is empty)."""
    return _memory_block_from([e.get("text", "") for e in memory_load()])


def chat_memory_suggest(text: str) -> str | None:
    """One or two sentences to remember from a single AI answer (the "Memory" button).
    None when no engine is loaded, the model fails, or it finds nothing worth remembering."""
    engine, base, model, headers = chat_engine_pick()
    if not base or not model:
        return None
    out = _chat_model_call(base, model, headers,
                           [{"role": "system", "content": CHAT_MEMORY_PROMPT},
                            {"role": "user", "content": text[:CHAT_SUMMARY_MAX_IN]}],
                           CHAT_MEMORY_OUT)
    out = (out or "").strip()
    if not out or out.upper().startswith("KEIN_EINTRAG"):
        return None
    return out[:MEMORY_ENTRY_MAX]


# ---------------------------------------------------------------- prompt collection (autocomplete)
def prompts_load() -> list[dict]:
    """Collection entries from data/prompts.json (admin side only, never leaves the PC).
    A broken or missing file simply means an empty collection."""
    try:
        d = json.loads(PROMPTS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []
    out = []
    if isinstance(d, dict):
        for e in (d.get("entries") or [])[-PROMPTS_MAX:]:
            if not isinstance(e, dict):
                continue
            t = str(e.get("text") or "").strip()[:PROMPT_ENTRY_MAX]
            if not t:
                continue
            try:
                count = max(0, int(e.get("count") or 0))
            except (TypeError, ValueError):
                count = 0
            out.append({"id": str(e.get("id") or "")[:16], "text": t, "count": count})
    return out


def prompts_save(entries: list[dict]) -> None:
    try:
        PROMPTS_FILE.parent.mkdir(parents=True, exist_ok=True)   # data dir may not exist yet (tests)
        PROMPTS_FILE.write_text(json.dumps({"entries": entries[-PROMPTS_MAX:]},
                                          ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def prompts_add(text: str) -> dict | None:
    """One new prompt (the star on a question or the "new" row in the dropdown). The same
    text is never stored twice: an identical entry only gets its use count bumped."""
    text = str(text).strip()[:PROMPT_ENTRY_MAX]
    if not text:
        return None
    entries = prompts_load()
    for e in entries:
        if e["text"] == text:
            e["count"] += 1
            prompts_save(entries)
            return e
    e = {"id": secrets.token_hex(4), "text": text, "count": 1}
    entries.append(e)
    prompts_save(entries)
    return e


def prompts_use(entry_id: str) -> dict | None:
    """One pick from the dropdown: bump the use count (the order follows frequency)."""
    entries = prompts_load()
    for e in entries:
        if e.get("id") == entry_id:
            e["count"] += 1
            prompts_save(entries)
            return e
    return None


def prompts_update(entry_id: str, text: str) -> dict | None:
    """Edit one prompt by id. None when the id is unknown or the text empty."""
    text = str(text).strip()[:PROMPT_ENTRY_MAX]
    if not entry_id or not text:
        return None
    entries = prompts_load()
    for e in entries:
        if e.get("id") == entry_id:
            e["text"] = text
            prompts_save(entries)
            return e
    return None


def prompts_delete(entry_id: str) -> bool:
    """Remove one prompt by id. False when the id is unknown."""
    entries = prompts_load()
    kept = [e for e in entries if e.get("id") != entry_id]
    if len(kept) == len(entries):
        return False
    prompts_save(kept)
    return True


# ---------------------------------------------------------------- chat gear settings + documents
def _chat_domain_clean(x) -> str:
    """Normalise one source-list entry to a bare lowercase hostname (review 13.12.):
    'https://X.com/pfad' -> 'x.com', '.y.com' -> 'y.com', 'z.org:8080' -> 'z.org'.
    '' when nothing usable remains - such entries are dropped instead of silently
    never matching a search result."""
    s = str(x or "").strip().lower()
    s = re.sub(r"^[a-z][a-z0-9+.-]*://", "", s)          # scheme
    for sep in ("/", "?", "#", ":"):
        s = s.split(sep, 1)[0]                            # path, query, fragment, port
    s = s.strip().strip(".")
    return "" if (not s or " " in s) else s


def _chat_settings_read() -> dict:
    """Read the existing settings file without creating a chat or a new storage area."""
    try:
        d = json.loads(CHAT_SETTINGS_FILE.read_text(encoding="utf-8"))
    except Exception:
        d = {}
    return d if isinstance(d, dict) else {}


def _chat_settings_write(d: dict) -> None:
    CHAT_SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)   # data dir may not exist yet (tests)
    tmp = CHAT_SETTINGS_FILE.with_name(CHAT_SETTINGS_FILE.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, CHAT_SETTINGS_FILE)


def _chat_settings_normalized(d: dict) -> dict:
    return {"default_prompt": str(d.get("default_prompt") or "").strip()[:4000],
            "web_preferred": [c for c in (_chat_domain_clean(x) for x in (d.get("web_preferred") or [])) if c][:20],
            "web_excluded": [c for c in (_chat_domain_clean(x) for x in (d.get("web_excluded") or [])) if c][:20],
            "temperature": _chat_temp_norm(d.get("temperature"))}


def chat_settings_get() -> dict:
    """The gear's chat settings (personal standard prompt + web-search source lists) from
    data/chat-settings.json. A missing/broken file simply means the defaults (all empty)."""
    with _CHAT_SETTINGS_LOCK:
        d = _chat_settings_read()
    return _chat_settings_normalized(d)


def chat_settings_set(body: dict) -> dict:
    """Write the gear settings (admin). Only the known keys are stored; unknown keys
    are ignored. Source lists are normalised to bare hostnames (review 13.12.);
    the temperature is clamped to [0.0, 1.5] (13.12.). Returns the fresh settings."""
    with _CHAT_SETTINGS_LOCK:
        d = _chat_settings_read()
        if "default_prompt" in body:
            d["default_prompt"] = str(body.get("default_prompt") or "").strip()[:4000]
        if "web_preferred" in body:
            v = body.get("web_preferred")
            d["web_preferred"] = [c for c in (_chat_domain_clean(x) for x in (v if isinstance(v, list) else [])) if c][:20]
        if "web_excluded" in body:
            v = body.get("web_excluded")
            d["web_excluded"] = [c for c in (_chat_domain_clean(x) for x in (v if isinstance(v, list) else [])) if c][:20]
        if "temperature" in body:
            tv = _chat_temp_norm(body.get("temperature"))
            if tv is None:
                d.pop("temperature", None)   # invalid/unset: back to the model's own default
            else:
                d["temperature"] = tv
        try:
            _chat_settings_write(d)
        except OSError:
            pass
        result = _chat_settings_normalized(d)
    return result


def chat_access_get() -> dict:
    """The two persistent admin switches. They live beside the existing gear settings,
    not in a chat directory; missing or damaged values simply mean 'chat on'."""
    with _CHAT_SETTINGS_LOCK:
        d = _chat_settings_read()
    return {"chat_off": d.get("chat_off") is True,
            "family_chat_off": d.get("family_chat_off") is True}


def chat_access_set(body: dict) -> dict:
    """Persist only boolean access switches. Invalid values are ignored, so a malformed
    request cannot accidentally leave the chat disabled."""
    with _CHAT_SETTINGS_LOCK:
        d = _chat_settings_read()
        for key in ("chat_off", "family_chat_off"):
            if key in body and isinstance(body.get(key), bool):
                d[key] = body[key]
        _chat_settings_write(d)
        result = {"chat_off": d.get("chat_off") is True,
                  "family_chat_off": d.get("family_chat_off") is True}
    return result


def _chat_pick_prompt(chat: dict | None) -> str:
    """Prompt priority (review 13.12., extracted for tests): chat prompt > personal
    standard (gear, data/chat-settings.json) > bundled standard."""
    sp = str((chat or {}).get("system_prompt") or "").strip()
    if not sp:
        sp = chat_settings_get()["default_prompt"]
    if not sp:
        sp = CHAT_DEFAULT_PROMPT
    return sp


def _chat_scan_ocr(raw: bytes) -> str:
    """OCR fallback for a scanned PDF in the chat (18.12., Stufe 1): write the PDF to a
    temp file, run the OCR helper (templates/ocr/), join the page texts. '' when OCR is
    off, fails or finds nothing — the caller then keeps the plain 'no_text' error. The
    seam tests monkeypatch this."""
    if not ocr_ready():
        return ""
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix="locaidash-scan-", suffix=".pdf")
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        pages = ocr_pages_of(Path(tmp))
        text = "\n".join(str(p.get("text") or "") for p in pages).strip()
        if text:
            log_action(f"chat_ocr: Scan gelesen ({len(text)} Zeichen)")
        return text
    except Exception as e:
        log_action(f"chat_ocr: fehlgeschlagen ({e})")
        return ""
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def chat_doc_extract(name: str, data_b64: str, cap: int | None = None,
                     stop_check=None) -> tuple[str, str | None]:
    """Text of an attached document (txt/md/docx/pdf) for the chat context. docx is unzipped
    and its word/document.xml reduced to plain text, pdf is read with _pdf_text (both stdlib
    only). Returns (text, error); the error is one of None, "bad_ext", "too_large",
    "unreadable", "no_text" (a pdf without a text layer, e.g. a scan). Text is capped at
    CHAT_DOC_MAX; cap=_CHAT_DOC_FULL (-1) returns the whole text (the large-document caller
    budgets it). An optional stop_check prevents further extraction steps after a chat stop."""
    def stopped():
        return bool(stop_check and stop_check())

    if stopped():
        return "", None
    ext = os.path.splitext(str(name or ""))[1].lower()
    if ext not in CHAT_DOC_EXTS:
        return "", "bad_ext"
    data_b64 = str(data_b64 or "")
    # encoded length first, so an oversized upload is rejected before any decode work
    # (base64 of CHAT_DOC_MAX_BYTES needs about 4/3 of that many characters)
    if len(data_b64) > 4 * ((CHAT_DOC_MAX_BYTES + 2) // 3) + 8:
        return "", "too_large"
    try:
        raw = base64.b64decode(data_b64, validate=True)
    except Exception:
        return "", "unreadable"
    if len(raw) > CHAT_DOC_MAX_BYTES:
        return "", "too_large"
    if not raw:
        return "", "unreadable"
    if stopped():
        return "", None
    if ext == ".docx":
        text = _docx_text(raw)
    elif ext == ".pdf":
        text = _pdf_text(raw)
        if stopped():
            return "", None
        if not text.strip():
            # no text layer at all: a scan/photo pdf. With OCR configured the helper
            # renders and reads it (18.12., Stufe 1); otherwise the phone can attach a
            # picture instead — the model reads images.
            text = _chat_scan_ocr(raw)
            if stopped():
                return "", None
            if not text.strip():
                return "", "no_text"
    else:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            try:
                text = raw.decode("cp1252")   # common Windows fallback for txt
            except Exception:
                return "", "unreadable"
    if stopped():
        return "", None
    text = re.sub(r"\r\n?", "\n", text).strip()
    if not text:
        return "", "unreadable"
    if cap is None:                      # read at call time so tests can monkeypatch
        cap = CHAT_DOC_MAX
    if cap >= 0:                         # _CHAT_DOC_FULL (-1) keeps the whole text
        text = text[:cap]
    return text, None


def _docx_text(raw: bytes) -> str:
    """Plain text from a .docx zip: the paragraphs of word/document.xml, tab/line aware.
    Returns '' when the zip or the XML cannot be read."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
    except Exception:
        return ""
    # paragraph breaks -> newlines; tabs -> a space; then strip every remaining tag
    xml = xml.replace("</w:p>", "\n").replace("<w:tab/>", "\t").replace("<w:br/>", "\n")
    text = re.sub(r"<[^>]+>", "", xml)
    text = (text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
                .replace("&quot;", '"').replace("&apos;", "'"))
    lines = [ln.strip() for ln in text.split("\n")]
    return "\n".join(ln for ln in lines if ln)


def _pdf_text(raw: bytes) -> str:
    """Plain text from a simple PDF, stdlib only (no PDF library): every stream object is
    scanned, Flate streams are decompressed, and inside the BT...ET blocks the text-showing
    operators (Tj, TJ, ') are read. Works for text PDFs (Word exports, downloads); a scanned
    PDF has no text layer and yields '' (the caller turns that into a clear message)."""
    pieces: list[str] = []
    for m in re.finditer(rb"(?<!end)stream\r\n|(?<!end)stream\r|(?<!end)stream\n", raw):
        start = m.end()
        end = raw.find(b"endstream", start)
        if end < 0:
            continue
        data = raw[start:end]
        if data.endswith(b"\r\n"):
            data = data[:-2]
        elif data[-1:] in (b"\n", b"\r"):
            data = data[:-1]
        try:
            data = zlib.decompress(data)
        except Exception:
            if b"BT" not in data:
                continue            # neither compressed text nor a text block: skip (e.g. images)
        for blk in re.findall(rb"BT(.*?)ET", data, re.S):
            pieces.append("\n")            # every text block starts on a new line
            pieces.extend(_pdf_block_text(blk))
    text = "".join(pieces)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text.strip()


def _pdf_block_text(blk: bytes) -> list[str]:
    """One BT...ET block as text pieces: the strings of Tj/'/" and of TJ arrays in order;
    a position change (Td/TD/T*) becomes a line break."""
    out: list[str] = []
    pat = re.compile(rb"\(((?:\\.|[^\\()])*)\)|\[((?:[^\]\\]|\\.)*)\]\s*TJ|\bT\*|\bTd\b|\bTD\b", re.S)
    for m in pat.finditer(blk):
        if m.group(1) is not None:
            out.append(_pdf_str(m.group(1)))
        elif m.group(2) is not None:
            # TJ array: join its strings (the kerning numbers between them are ignored)
            out.append("".join(_pdf_str(s) for s in re.findall(rb"\(((?:\\.|[^\\()])*)\)", m.group(2), re.S)))
        else:
            out.append("\n")
    return out


def _pdf_str(bs: bytes) -> str:
    """Decode one PDF string: backslash escapes (\\(\\) \\ddd octal, line continuation),
    then UTF-16 with BOM or cp1252 (latin-1 as fallback)."""
    out = bytearray()
    i, n = 0, len(bs)
    while i < n:
        c = bs[i]
        if c == 0x5C and i + 1 < n:                     # backslash
            d = bs[i + 1]
            if d in b"nrtbf":
                out.append({0x6E: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12}[d])
                i += 2
            elif d in b"()\\":
                out.append(d)
                i += 2
            elif 0x30 <= d <= 0x37:                     # octal \ddd (up to three digits)
                j = i + 1
                while j < n and j < i + 4 and 0x30 <= bs[j] <= 0x37:
                    j += 1
                out.append(int(bs[i + 1:j], 8) & 0xFF)
                i = j
            elif d == 0x0A:                             # line continuation
                i += 2
            else:
                out.append(d)
                i += 2
        else:
            out.append(c)
            i += 1
    b = bytes(out)
    if b[:2] == b"\xfe\xff":
        return b[2:].decode("utf-16-be", "replace")
    if b[:2] == b"\xff\xfe":
        return b[2:].decode("utf-16-le", "replace")
    try:
        return b.decode("cp1252")
    except UnicodeDecodeError:
        return b.decode("latin-1")


def _chat_doc_context(dname: str, data_b64, family: bool, stop_check=None) -> tuple[str, str | None]:
    """Document attachment as the system-block text 'Dokument-Anhang: <name>' + extracted
    content ('' when nothing usable). Family: capped at CHAT_FAMILY['doc_max_chars'] so an
    attachment cannot exceed the family context limits (review 13.12.). Errors pass through
    from chat_doc_extract. An optional stop_check stops the remaining context work."""
    def stopped():
        return bool(stop_check and stop_check())

    if stopped():
        return "", None
    extract_kw = {"stop_check": stop_check} if stop_check is not None else {}
    dtext, derr = chat_doc_extract(dname, data_b64, **extract_kw)
    if stopped():
        return "", None
    if derr or not dtext:
        return "", derr
    if family:
        dtext = dtext[:CHAT_FAMILY["doc_max_chars"]]
    return "Dokument-Anhang: " + dname + "\n" + dtext, None


# --- large documents: head + search hits + chunk summary (13.12.) ---
_CHAT_DOC_STOP = _DE_STOP | frozenset(("the", "and", "was", "were", "for", "you", "are",
                                       "that", "this", "with", "from", "what", "when",
                                       "where", "who", "why", "how", "can", "could",
                                       "would", "should", "about", "into", "please"))
# words of a bare document pick ("die zweite", "der erste text"): a follow-up question
# made only of these carries no search intent, the previous question does (13.12.)
_CHAT_PICK_WORDS = frozenset(("erste", "erster", "erstes", "zweite", "zweiter", "zweites",
                              "dritte", "dritter", "drittes", "vierte", "vierter",
                              "fuenfte", "fuenfter", "sechste", "sechster", "siebente",
                              "siebenter", "achte", "achter", "letzte", "letzter",
                              "letztes", "text", "datei", "dateien", "dokument",
                              "dokumente", "file", "files", "txt", "chat", "ordner",
                              "anhang", "anhangs"))


def _chat_doc_flat(s: str) -> str:
    """Lowercase, diacritic-free form for keyword matching: "Merksaetze" then finds the
    "Merksätze" lines and vice versa."""
    return (s.replace("ä", "a").replace("ö", "o").replace("ü", "u").replace("Ä", "a")
             .replace("Ö", "o").replace("Ü", "u").replace("ß", "ss").lower())


def _chat_doc_keywords(question: str) -> list:
    """Search keywords of a question: words of 3+ chars, stopwords out, long words also as a
    6-char prefix so plural forms ("Merksaetze") still find the singular lines."""
    out = []
    for w in re.findall(r"[a-z0-9]{3,}", _chat_doc_flat(question or "")):
        if w in _CHAT_DOC_STOP:
            continue
        out.append(w)
        if len(w) >= 7:
            out.append(w[:6])
    return out


def _chat_doc_search(question: str, text: str, head_len: int) -> tuple:
    """Free keyword search in the part of a document beyond the head (13.12.): lines starting
    at/after head_len are scored by keyword hits, the best ones go into a block with their
    original line numbers, capped at CHAT_DOC_SEARCH_MAX chars. Returns (block, any_hit)."""
    kws = _chat_doc_keywords(question)
    if not kws or not text:
        return "", False
    scored, off = [], 0
    for i, ln in enumerate(text.split("\n")):
        if off >= head_len:
            low = _chat_doc_flat(ln)
            s = sum(low.count(k) for k in kws)
            if s:
                scored.append((s, i + 1, ln.strip()))
        off += len(ln) + 1
    if not scored:
        return "", False
    scored.sort(key=lambda t: (-t[0], t[1]))
    parts, used = [], 0
    for _s, no, ln in scored:
        seg = "[Zeile %d] %s" % (no, ln)
        if used + len(seg) > CHAT_DOC_SEARCH_MAX:
            continue                      # a smaller hit may still fit
        parts.append(seg)
        used += len(seg) + 1
        if used >= CHAT_DOC_SEARCH_MAX:
            break
    if not parts:
        return "", False
    head = "Suchtreffer aus dem uebrigen Dokument (Zeilen der Original-Datei):"
    return head + "\n" + "\n".join(parts), True


def _chat_doc_wants_overview(question: str) -> bool:
    """True when the question asks for the gist of the document (13.12.): then the remainder
    gets the chunk summary even when the keyword search found hits."""
    q = _chat_doc_flat(question or "")
    return any(w in q for w in _CHAT_DOC_OVERVIEW)


def _chat_doc_summarize_rest(rest: str, base: str, model: str, headers: dict,
                             run: dict | None = None, stop_check=None) -> tuple:
    """Chunk summary of a document remainder (13.12., the map-reduce idea): bounded chunks at
    CHAT_SUMMARY_MAX_IN (long lines hard-split), at most CHAT_DOC_SUMMARY_CHUNKS calls, merged
    into one summary. Returns (summary_or_None, chars_covered_of_rest)."""
    units = []
    for ln in rest.split("\n"):
        while len(ln) > CHAT_SUMMARY_MAX_IN:
            units.append(ln[:CHAT_SUMMARY_MAX_IN])
            ln = ln[CHAT_SUMMARY_MAX_IN:]
        units.append(ln)
    chunks, cur = [], ""
    for u in units:
        if cur and len(cur) + len(u) + 1 > CHAT_SUMMARY_MAX_IN:
            chunks.append(cur)
            cur = ""
            if len(chunks) >= CHAT_DOC_SUMMARY_CHUNKS:
                break
        cur += u + "\n"
    if cur and len(chunks) < CHAT_DOC_SUMMARY_CHUNKS:
        chunks.append(cur)
    covered = sum(len(c) for c in chunks)
    sys_msg = {"role": "system", "content": CHAT_DOC_SUMMARY_PROMPT}

    model_kw = {"run": run, "stop_check": stop_check} if run is not None else {}

    def ask(txt: str):
        return _chat_model_call(base, model, headers,
                                [sys_msg, {"role": "user", "content": txt}], CHAT_SUMMARY_MAX_OUT,
                                **model_kw)

    parts = []
    for chunk in chunks:
        if stop_check and stop_check():
            return None, covered
        part = ask(chunk)
        if stop_check and stop_check():
            return None, covered
        if part:
            parts.append(part)
    if not parts:
        return None, covered
    merged = "\n".join("- " + p for p in parts)
    if len(merged) > CHAT_SUMMARY_MAX_IN:
        if stop_check and stop_check():
            return None, covered
        m2 = ask(merged)
        if stop_check and stop_check():
            return None, covered
        if m2:
            merged = m2
    return merged, covered


# ------------------------------------------------- attachment archive (13.12., Topse)
def _chat_attach_dir(cid: str) -> Path:
    """The chat's attachment folder: data/chats/<id>/attachments/ (chat_delete's rmtree
    removes it together with the chat)."""
    return CHAT_DIR / cid / "attachments"


def _chat_attach_next_no(d: Path) -> int:
    """Next free NN_ prefix: one above the highest number already in the folder."""
    hi = 0
    try:
        for p in d.iterdir():
            m = re.match(r"(\d+)_", p.name)
            if m:
                hi = max(hi, int(m.group(1)))
    except OSError:
        pass
    return hi + 1


def chat_store_attachments(cid: str, doc, u0) -> list:
    """Keep this round's attachments in the chat folder so a later question in the same
    chat finds them again (Idee "Verlauf-Ablage"). Documents (txt/md/docx/pdf) go in as the
    original file plus an extracted-text sidecar in attachments/text/ that the search on
    follow-up questions uses; images go in as the original file. Best effort: a storage
    problem never breaks the chat. Returns the list of stored file names."""
    if not chat_id_ok(cid) or not _chat_path(cid).exists():
        return []
    d = _chat_attach_dir(cid)
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        return []
    stored: list = []
    no = _chat_attach_next_no(d)
    if isinstance(doc, dict):
        dname = str(doc.get("name") or "")
        ext = os.path.splitext(dname)[1].lower()
        if ext in CHAT_DOC_EXTS:
            stem = "%02d_%s" % (no, chat_slug(os.path.splitext(dname)[0]))
            try:
                raw = base64.b64decode(str(doc.get("data") or ""), validate=True)
                if 0 < len(raw) <= CHAT_DOC_MAX_BYTES:
                    (d / (stem + ext)).write_bytes(raw)
                    stored.append(stem + ext)
                    txt, derr = chat_doc_extract(dname, str(doc.get("data") or ""),
                                                 cap=_CHAT_DOC_FULL)
                    if not derr and txt.strip():
                        td = d / "text"
                        td.mkdir(exist_ok=True)
                        (td / (stem + ".txt")).write_text(txt, encoding="utf-8")
            except Exception:
                pass
            no += 1
    if isinstance(u0, dict) and isinstance(u0.get("content"), list):
        for p in u0["content"]:
            if not isinstance(p, dict) or p.get("type") != "image_url":
                continue
            u = str((p.get("image_url") or {}).get("url") or "")
            m = re.match(r"data:image/([a-z0-9]+);base64,", u)
            if not m:
                continue
            ext = _CHAT_IMG_EXT_BY_MIME.get(m.group(1), "bin")
            try:
                raw = base64.b64decode(u.split(",", 1)[1], validate=True)
            except Exception:
                continue
            if not raw or len(raw) > CHAT_ATTACH_IMG_MAX:
                continue
            stem = "%02d_bild.%s" % (no, ext)
            try:
                (d / stem).write_bytes(raw)
                stored.append(stem)
            except OSError:
                pass
            no += 1
    return stored


def _chat_attach_names(d: Path) -> dict:
    """Map the NN prefix ("01", "02", ...) -> original file name for the files in the
    attachment folder (the sidecar in text/ carries the same NN prefix)."""
    out = {}
    try:
        for p in d.iterdir():
            if p.is_file():
                m = re.match(r"(\d+)_", p.name)
                if m:
                    out[m.group(1)] = p.name
    except OSError:
        pass
    return out


def chat_attach_list(cid: str) -> list:
    """Display names of what the chat's attachment folder holds (13.12.): sorted original
    file names, images included - drives the file picker next to the chat input."""
    if not chat_id_ok(cid):
        return []
    try:
        names = _chat_attach_names(_chat_attach_dir(cid))
    except Exception:
        return []
    return sorted(names.values())


def chat_attach_blocks(cid: str, question: str, prior_question: str = "",
                       pick: str = "", stop_check=None) -> list:
    """System blocks for the attachment archive on a follow-up question.
    Rules (13.12., Topse): if the question names one of the stored files, only that
    one goes into the context (small in full, big head + keyword hits, big without a
    hit still with its head because the user asked for it explicitly); if the folder
    holds several documents and the question names none, NOTHING is searched - the
    marker makes the model ask first which one is meant; with a single stored document
    the keyword search runs as before (small in full, big head + hits, no hit -> named
    only). A bare pick ("die zweite", "der erste text") carries no search intent: when
    prior_question is given, the document is searched with that earlier question
    instead. Images are only named, their bytes are never re-sent. Returns [] when the
    folder holds nothing or the run was stopped while reading/searching it."""
    def stopped() -> bool:
        try:
            return bool(stop_check and stop_check())
        except Exception:
            return True

    if stopped() or not chat_id_ok(cid):
        return []
    d = _chat_attach_dir(cid)
    try:
        sidecars = sorted((d / "text").iterdir())
    except OSError:
        sidecars = []
    names = _chat_attach_names(d)
    if stopped() or (not sidecars and not names):
        return []
    docs: list = []                       # (name, text), at most CHAT_ATTACH_DOCS_MAX
    for p in sidecars:
        if stopped():
            return []
        if not p.name.endswith(".txt") or len(docs) >= CHAT_ATTACH_DOCS_MAX:
            continue
        stem = p.name[:-4]                       # "01_notiz" of "01_notiz.txt"
        nn = stem.split("_", 1)[0]               # "01" - matches the original file's prefix
        try:
            text = p.read_text(encoding="utf-8")
        except OSError:
            continue
        if not text.strip():
            continue
        if stopped():
            return []
        docs.append((names.get(nn, stem + ".txt"), text))

    def block(name: str, text: str, force_head: bool, q: str):
        """(content block or None, status label) for one stored document."""
        if stopped():
            return None, ""
        if len(text) <= CHAT_DOC_MAX:
            return ({"role": "system",
                     "content": "Chat-Anhang aus der Ablage: %s\n%s" % (name, text)},
                    "%s (vollstaendig im Kontext)" % name)
        head = text[:CHAT_DOC_MAX]
        if stopped():
            return None, ""
        sblock, hit = _chat_doc_search(q, text, len(head))
        if stopped():
            return None, ""
        if hit:
            return ({"role": "system",
                     "content": ("Chat-Anhang aus der Ablage: %s\nKopf (wörtlich):\n%s\n%s"
                                 % (name, head, sblock))},
                    "%s (Kopf + Suchtreffer im Kontext)" % name)
        if force_head:
            return ({"role": "system",
                     "content": "Chat-Anhang aus der Ablage: %s\nKopf (wörtlich):\n%s"
                                % (name, head)},
                    "%s (Kopf im Kontext, kein Suchtreffer)" % name)
        return None, "%s (nur genannt, kein Suchtreffer)" % name

    # the question names one of the stored files (or an ordinal like "die zweite")?
    # then only that one is consulted
    qflat = _chat_doc_flat(question)
    chosen = None
    for name, text in docs:
        bare = os.path.splitext(name.lower())[0]          # "01_notiz"
        bare_nn = bare.split("_", 1)[1] if "_" in bare else bare   # "notiz"
        if (_chat_doc_flat(name.lower()) in qflat
                or _chat_doc_flat(bare) in qflat
                or _chat_doc_flat(bare_nn) in qflat):
            chosen = (name, text)
            break
    if chosen is None:
        ordn = {"erste": 0, "erster": 0, "erstes": 0, "erstem": 0, "ersten": 0,
                "zweite": 1, "zweiter": 1, "zweites": 1, "zweitem": 1, "zweiten": 1,
                "dritte": 2, "dritter": 2, "drittes": 2, "drittem": 2, "dritten": 2,
                "vierte": 3, "vierter": 3, "viertes": 3, "viertem": 3, "vierten": 3,
                "fuenfte": 4, "fuenfter": 4, "fuenftes": 4, "fuenften": 4,
                "sechste": 5, "sechster": 5, "sechstes": 5, "sechsten": 5,
                "siebente": 6, "siebenter": 6, "siebentes": 6, "siebenten": 6,
                "achte": 7, "achter": 7, "achtes": 7, "achten": 7}
        for w in re.split(r"[^a-z]+", qflat):
            if w in ("letzte", "letzter", "letztes"):
                chosen = docs[-1]
                break
            if w in ordn and ordn[w] < len(docs):
                chosen = docs[ordn[w]]
                break

    # a bare pick ("die zweite", "der erste text") carries no search intent of its
    # own: search with the previous question instead, so the topic asked for first
    # still finds its lines (13.12.). A pick that also names the topic keeps it.
    # An explicit picker pick (UI file selector, 13.12.) wins over everything.
    search_q = question
    if pick:
        for name, text in docs:
            if name == pick:
                chosen = (name, text)
                break
    if prior_question and (chosen is not None or len(docs) == 1):
        def pickish(w: str) -> bool:
            # exact, as a prefix ("dokume" of "dokument") or as an inflected form
            # that grows from a base word ("ersten" from "erste")
            return (w in _CHAT_PICK_WORDS
                    or any(s.startswith(w) or w.startswith(s) for s in _CHAT_PICK_WORDS))
        kws = [w for w in _chat_doc_keywords(question) if not pickish(w)]
        if not kws:
            search_q = prior_question

    if stopped():
        return []
    out: list = []
    listed: list = []
    ask_first = False
    if chosen is not None:
        blk, label = block(chosen[0], chosen[1], True, search_q)
        out.append(blk)
        listed.append(label)
    elif len(docs) >= 2:
        # several documents stored and the question names none: ask first, search nothing
        ask_first = True
        listed.append("mehrere Dokumente gespeichert: " + ", ".join(n for n, _ in docs))
    elif docs:
        blk, label = block(docs[0][0], docs[0][1], False, search_q)
        if blk is not None:
            out.append(blk)
        listed.append(label)
    for fname in sorted(names.values()):
        if os.path.splitext(fname)[1].lower() in _CHAT_IMG_EXTS:
            listed.append("%s (Bild, nicht im Kontext)" % fname)
    if listed:
        tail = (". Suche und beantworte nichts daraus, frage den Nutzer zuerst, "
                "welches Dokument gemeint ist.") if ask_first else ""
        out.append({"role": "system",
                    "content": "[Ablage im Chat-Ordner: " + "; ".join(listed) + tail + "]"})
    if stopped():
        return []
    return out


# ---------------------------------------------------------------- exclusivity across all engines
def other_holders(exclude: str, include_builtin: bool = True) -> list[dict]:
    """Every engine except `exclude` that currently holds a model (read-only checks)."""
    out = []
    if include_builtin:
        h = gpu_holders()
        if exclude != "basalt" and h["basalt_holds"]:
            out.append({"id": "basalt", "name": "Basalt", "can_unload": True, "loaded": []})
        if exclude != "strata" and h["strata_holds"]:
            out.append({"id": "strata", "name": "Strata", "can_unload": True, "loaded": []})
    for e in ENGINES:          # disabled engines may still hold VRAM, so all are checked
        if e["id"] == exclude:
            continue
        pr = engine_probe(e)
        if pr["loaded"]:
            out.append({"id": e["id"], "name": e["name"], "can_unload": ENGINE_TYPES[e["type"]]["can_unload"],
                        "loaded": pr["loaded"], "engine": e})
    return out


def free_holder(h: dict) -> dict:
    if h["id"] == "basalt":
        return act_basalt("stop", None)
    if h["id"] == "strata":
        r = act_strata("stop")
        wait_port(PORTS["strata"], False, 60)
        return r
    return engine_unload(h["engine"], h["loaded"])


def vram_warning(est_mib: int | None) -> str | None:
    """Exclusivity off: warn (never block) when the VRAM in use plus the new model's estimate exceeds the GPU."""
    g = metrics().get("gpu") or {}
    used, total = g.get("used_mib"), g.get("total_mib")
    if est_mib and used is not None and total and used + est_mib > total:
        return (f"Warnung: VRAM knapp: belegt {used} MiB + geschaetzt {est_mib} MiB = {used + est_mib} MiB "
                f"von {total} MiB.")
    return None


def load_shared(load_steps: list[str], do_load, est_mib: int | None) -> dict:
    """Exclusivity switched off: load without stopping/unloading any other engine."""
    warn = vram_warning(est_mib)
    head = [warn] if warn else []
    if DRY_RUN:
        steps = head + load_steps
        return {"ok": True, "dry_run": True, "plan": steps, "warning": warn, "message": "DRY-RUN: " + "\n".join(steps)}
    r = do_load()
    return {"ok": bool(r.get("ok")), "warning": warn, "message": "\n".join(x for x in head + [r.get("message", "")] if x)}


def load_exclusive(eid: str, label: str, confirmed: bool, load_steps: list[str], do_load, est_mib: int | None = None) -> dict:
    if not ENGINE_EXCLUSIVE:
        return load_shared(load_steps, do_load, est_mib)
    holders = other_holders(eid)
    blockers = [h["name"] for h in holders if not h["can_unload"]]
    if blockers:
        return {"ok": False, "message": f"Gesperrt: {', '.join(blockers)} haelt ein Modell und kann von hier nicht "
                                        "entladen werden. Bitte dort beenden."}
    names = [h["name"] for h in holders]
    if holders and not confirmed:
        return {"ok": False, "needs_confirm": True, "others": names, "other": ", ".join(names),
                "message": f"Zuerst {', '.join(names)} stoppen, dann {label} starten. Bitte bestaetigen."}
    if DRY_RUN:
        steps = []
        for h in holders:
            if h.get("engine"):
                steps += [f"{h['name']} wuerde entladen"] + ["> " + x for x in plan_text(h["engine"], engine_plan(h["engine"], "unload", loaded=h["loaded"]))]
            else:
                steps.append(f"{h['name']} wuerde gestoppt")
        steps += load_steps
        return {"ok": True, "dry_run": True, "plan": steps, "message": "DRY-RUN: " + "\n".join(steps)}
    lines = []
    for h in holders:
        r = free_holder(h)
        lines.append(r.get("message", ""))
        if not r.get("ok", True) and not r.get("dry_run"):
            return {"ok": False, "message": "\n".join(lines)}
    left = other_holders(eid)
    if left:
        return {"ok": False, "message": "\n".join(lines + [f"{', '.join(x['name'] for x in left)}: Stopp fehlgeschlagen."])}
    r = do_load()
    lines.append(r.get("message", ""))
    return {"ok": bool(r.get("ok")), "message": "\n".join(x for x in lines if x)}


def act_engine_load(body: dict) -> dict:
    eid = str(body.get("engine") or "")
    if eid == "basalt":
        return act_model_start(body)
    e = engine_by_id(eid)
    model = str(body.get("model") or "")
    if not e or not model:
        return {"ok": False, "message": "Unbekannte Engine."}
    if not ENGINE_TYPES[e["type"]]["can_load"]:
        return {"ok": False, "message": f"{e['name']}: Laden wird von diesem Typ nicht unterstuetzt."}
    pr = engine_probe(e, full=True)
    if not pr["up"]:
        return {"ok": False, "message": f"{e['name']} ist nicht erreichbar."}
    if model not in {m["id"] for m in pr["models"]}:
        return {"ok": False, "message": "Unbekanntes Modell."}
    size = next((m["size"] for m in pr["models"] if m["id"] == model), 0)
    est = vram_estimate(model, size)[0] if (size or model in VRAM_ESTIMATES) else None
    if model in pr["loaded"] and len(pr["loaded"]) == 1:
        return {"ok": True, "message": f"{e['name']}: Modell {model} ist bereits geladen."}
    steps = [f"{e['name']} wuerde Modell {model} laden"] + ["> " + x for x in plan_text(e, engine_plan(e, "load", model=model))]
    others_here = [m for m in pr["loaded"] if m != model]

    def do():
        if ENGINE_EXCLUSIVE and others_here and ENGINE_TYPES[e["type"]]["can_unload"]:
            engine_unload(e, others_here)
        return engine_load_one(e, model)
    return _with_warning(load_exclusive(e["id"], e["name"], bool(body.get("unload_other")), steps, do, est),
                         vram_over(model, size))


def custom_block_message(exclude: str) -> str | None:
    hs = other_holders(exclude, include_builtin=False)
    if not hs:
        return None
    return f"Gesperrt: {', '.join(h['name'] for h in hs)} haelt ein Modell. Zuerst dort entladen."


# ---------------------------------------------------------------- backup
BACKUP_STATE = DATA_DIR / "backup-state.json"
_BACKUP_LOCK = threading.Lock()
_BK_SNAP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}$")


def parse_backup_text(text: str) -> dict:
    """Result from the backup script output/protocol: 'nichts fehlgeschlagen.' or 'N Fehler, siehe oben'."""
    m_err = re.search(r"(\d+)\s+Fehler, siehe oben", text or "")
    dur = re.search(r"Dauer:\s*([\d.,]+)\s*Minuten", text or "")
    if "nichts fehlgeschlagen" in (text or ""):
        errors = 0
    elif m_err:
        errors = int(m_err.group(1))
    else:
        errors = None
    return {"errors": errors, "minutes": dur.group(1) if dur else None}


def backup_state_load() -> dict:
    try:
        d = json.loads(BACKUP_STATE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def backup_state_save(d: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = BACKUP_STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, BACKUP_STATE)


def _bk_failed_lines(text: str) -> list[str]:
    """Error texts from the protocol section after the last 'FEHLER:' line: at most 5, each at most 200 chars."""
    lines = (text or "").splitlines()
    idx = -1
    for i, ln in enumerate(lines):
        if ln.strip() == "FEHLER:":
            idx = i
    if idx < 0:
        return []
    out = []
    for ln in lines[idx + 1:]:
        s = ln.strip()
        if s:
            out.append(s[:200])
            if len(out) >= 5:
                break
    return out


def backup_last_snapshot() -> dict | None:
    """Newest snapshot folder (YYYY-MM-DD_HH-mm) in the backup target with its protocol file (read-only).
    Adds 'failed' (error lines from the protocol) and 'age_days' (full days between snapshot and now)."""
    if not BACKUP_DIR or not BACKUP_DIR.is_dir():
        return None
    try:
        snaps = sorted((p for p in BACKUP_DIR.iterdir() if p.is_dir() and _BK_SNAP_RE.match(p.name)),
                       key=lambda p: p.name, reverse=True)
    except OSError:
        return None
    for s in snaps[:5]:
        logs = sorted(s.glob("protokoll-*.txt"))
        if not logs:
            continue
        try:
            text = logs[-1].read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        r = parse_backup_text(text)
        d, t = s.name.split("_")
        at = f"{d} {t.replace('-', ':')}"
        try:
            age = max(0, (datetime.now() - datetime.strptime(at, "%Y-%m-%d %H:%M")).days)
        except ValueError:
            age = 0
        return {"at": at, "folder": s.name, "failed": _bk_failed_lines(text), "age_days": age, **r}
    return None


# Progress protocol of the backup script (28.12.): a line "##P|<doneBytes>|<totalBytes>|<label>"
# on stdout (which lands in the run log) reports how far the copy is. Only the tail of the log is
# read; scripts without these lines simply never produce a progress dict.
_BK_PROGRESS_RE = re.compile(r"^##P\|(\d+)\|(\d+)\|(.*)$")
_BK_LOG_TAIL = 64 * 1024  # last 64 KB of the log: enough for the last progress line


def backup_progress(st: dict) -> dict | None:
    """Progress of a running backup: the LAST well-formed '##P|done|total|label' line of the
    run's log. The log name comes from the state file only and must be a plain file name (no
    path characters). Only the last 64 KB are read; the bytes are decoded with errors="replace"
    (PowerShell may write other encodings) and splitlines() handles '\r'. None when there is no
    well-formed line or its total is 0; done is clamped to [0, total], pct to 0..99, the label
    to 80 chars; minutes = whole minutes since the run started. Never raises."""
    try:
        name = st.get("log")
        # plain file name only: no path characters, no ":" (NTFS streams on Windows)
        if not isinstance(name, str) or not name or "/" in name or "\\" in name or ":" in name \
                or name in (".", ".."):
            return None
        logf = LOG_DIR / name
        size = logf.stat().st_size
        with logf.open("rb") as fh:
            if size > _BK_LOG_TAIL:
                fh.seek(size - _BK_LOG_TAIL)
            data = fh.read()
        text = data.decode("utf-8", errors="replace")
        found = None
        for line in text.splitlines():
            m = _BK_PROGRESS_RE.match(line.strip())
            if m:
                found = m
        if not found:
            return None
        done, total = int(found.group(1)), int(found.group(2))
        if total <= 0:
            return None
        done = max(0, min(done, total))
        minutes = 0
        try:
            started = datetime.strptime(str(st.get("started") or ""), "%d.%m.%Y %H:%M:%S")
            minutes = max(0, int((datetime.now() - started).total_seconds() // 60))
        except ValueError:
            minutes = 0
        return {"done": done, "total": total, "pct": min(99, done * 100 // total),
                "label": found.group(3).strip()[:80], "minutes": minutes}
    except Exception:
        return None


def backup_status() -> dict:
    st = backup_state_load()
    running = bool(st.get("running")) and bool(st.get("pid")) and _pid_alive(int(st["pid"]))
    return {"configured": bool(BACKUP_SCRIPT and BACKUP_SCRIPT.exists()), "running": running,
            "progress": backup_progress(st) if running else None,
            "options": bool(BACKUP_OPTIONS), "selectable": BACKUP_SELECTABLE,
            "restore_configured": bool(RESTORE_SCRIPT and RESTORE_SCRIPT.exists()),
            "last_run": {k: st.get(k) for k in ("started", "finished", "exit_code", "errors", "minutes", "result")}
            if st.get("started") else None,
            "last_snapshot": backup_last_snapshot(), "dry_run": DRY_RUN}


def backup_cmd(extra: list[str] | None = None) -> list[str]:
    # -NonInteractive: the script ends with Read-Host; without a console that call fails harmlessly
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
            "-File", str(BACKUP_SCRIPT), *(BACKUP_ARGS + list(extra or []))]


# Selectable backup: the ids a user's script may list with "-Liste". Anything else is filtered out.
_BACKUP_ITEM_ID_RE = re.compile(r"^(config|projekte|owui|tools|wsl|(basalt|strata):[A-Za-z0-9._ -]{1,150}|projekt:[^,\\/\"']{1,150})$")


def backup_items() -> dict | None:
    """Parts of a selectable backup, read from the script's own "-Liste" answer. Runs the script
    with -Liste (read-only, no window, 180 s, stdin DEVNULL) and takes the last stdout line that
    parses as a JSON object with an "items" list. Returns {"items": [...], "free_bytes": int|None}
    keeping only well-formed items (id matches the pattern, label/group str, bytes int >= 0 and
    not bool, default bool; label cut to 120 chars). An item's optional "shared" list (files
    another item also uses, as {"k": path, "b": bytes}) passes through only with well-formed
    entries: k a non-empty str of at most 300 chars, b an int >= 0 and not bool, at most 200
    entries; the key is omitted when no entry survives. None when the script fails or answers
    something unusable. Never raises."""
    if not BACKUP_SCRIPT or not BACKUP_SCRIPT.exists():
        return None
    try:
        p = subprocess.run(backup_cmd(["-Liste"]), capture_output=True, timeout=180,
                           stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except Exception:
        return None
    out = (p.stdout or b"").decode("utf-8", "replace")
    data = None
    for line in reversed(out.splitlines()):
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
    if data is None:
        return None
    items = []
    for it in data["items"]:
        if not isinstance(it, dict):
            continue
        iid = it.get("id")
        if not isinstance(iid, str) or not _BACKUP_ITEM_ID_RE.match(iid):
            continue
        label, group = it.get("label"), it.get("group")
        if not isinstance(label, str) or not isinstance(group, str):
            continue
        size = it.get("bytes")
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            continue
        default = it.get("default")
        if not isinstance(default, bool):
            continue
        item = {"id": iid, "group": group, "label": label[:120], "bytes": size, "default": default}
        # "shared" (Dateien, die auch ein anderes Item benutzt) nur gueltig durchlassen:
        # k nicht-leerer str bis 300 Zeichen, b int >= 0 ohne bool, hoechstens 200 Eintraege.
        raw_shared = it.get("shared")
        shared = []
        if isinstance(raw_shared, list):
            for s in raw_shared:
                if len(shared) >= 200:
                    break
                if not isinstance(s, dict):
                    continue
                k, b = s.get("k"), s.get("b")
                if not isinstance(k, str) or not k or len(k) > 300:
                    continue
                if isinstance(b, bool) or not isinstance(b, int) or b < 0:
                    continue
                shared.append({"k": k, "b": b})
        if shared:
            item["shared"] = shared
        items.append(item)
    free = data.get("free_bytes")
    if isinstance(free, bool) or not isinstance(free, int):
        free = None
    return {"items": items, "free_bytes": free}


def _backup_watch(proc: subprocess.Popen, logf: Path, fh) -> None:
    code = proc.wait()
    try:
        fh.close()
    except Exception:
        pass
    try:
        text = logf.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    r = parse_backup_text(text)
    if r["errors"] == 0:
        result = "Sicherung fertig: nichts fehlgeschlagen"
    elif r["errors"]:
        result = f"Sicherung fertig: {r['errors']} Fehler"
    else:
        result = f"Sicherung beendet (Code {code})"
    with _BACKUP_LOCK:
        st = backup_state_load()
        st.update(running=False, finished=now_str(), exit_code=code, errors=r["errors"], minutes=r["minutes"], result=result)
        backup_state_save(st)
    log_action(result)


def act_backup(body: dict | None = None) -> dict:
    if not BACKUP_SCRIPT or not BACKUP_SCRIPT.exists():
        return {"ok": False, "message": "Sicherungsskript nicht konfiguriert oder nicht gefunden."}
    # Per-run selection from the UI dialog. Only switches listed in backup.options
    # (config) are passed to the script; everything else in the body is ignored.
    opts = (body or {}).get("backup_opts")
    picked = (body or {}).get("backup_items")
    extra: list[str] = []
    if BACKUP_SELECTABLE and isinstance(picked, list):
        # Selectable backup: the request only names ids from the script's own "-Liste" answer.
        # The list is read again here (read-only) so a stale or forged id never reaches the
        # script. With backup.selectable off this branch is skipped and "backup_items" is ignored.
        if not picked:
            return {"ok": False, "message": "Die Sicherungs-Auswahl ist leer."}
        if any(not isinstance(i, str) for i in picked):
            return {"ok": False, "message": "Ungueltige Sicherungs-Auswahl."}
        listing = backup_items()
        if listing is None:
            return {"ok": False, "message": "Sicherungsskript hat keine gueltige Liste geliefert."}
        known = {it["id"] for it in listing["items"]}
        if any(i not in known for i in picked):
            return {"ok": False, "message": "Unbekannte Sicherungs-Auswahl."}
        extra = ["-Auswahl", ",".join(picked)]
    elif BACKUP_OPTIONS and isinstance(opts, dict):
        if opts.get("basalt_all") and BACKUP_OPTIONS.get("basalt_all"):
            extra.append(BACKUP_OPTIONS["basalt_all"])
        if not opts.get("qwen", True) and BACKUP_OPTIONS.get("qwen_skip"):
            extra.append(BACKUP_OPTIONS["qwen_skip"])
        if opts.get("wsl") and BACKUP_OPTIONS.get("wsl"):
            extra.append(BACKUP_OPTIONS["wsl"])
    with _BACKUP_LOCK:
        st = backup_state_load()
        if st.get("running") and st.get("pid") and _pid_alive(int(st["pid"])):
            return {"ok": False, "message": "Eine Sicherung laeuft bereits."}
        cmd = backup_cmd(extra)
        if DRY_RUN:
            return {"ok": True, "dry_run": True, "plan": [subprocess.list2cmdline(cmd)],
                    "message": "DRY-RUN: Aktion backup wuerde jetzt ausgefuehrt. Nichts wurde geaendert.\n> "
                               + subprocess.list2cmdline(cmd)}
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        logf = LOG_DIR / f"backup-{datetime.now().strftime('%Y-%m-%d_%H%M%S')}.log"
        fh = logf.open("wb")
        proc = subprocess.Popen(cmd, cwd=str(BACKUP_SCRIPT.parent), stdin=subprocess.DEVNULL, stdout=fh,
                                stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        backup_state_save({"running": True, "pid": proc.pid, "started": now_str(), "log": logf.name})
    threading.Thread(target=_backup_watch, args=(proc, logf, fh), name="backup", daemon=True).start()
    return {"ok": True, "message": f"Sicherung gestartet (PID {proc.pid}). Das kann lange dauern."}


def act_backup_restore(body: dict | None = None) -> dict:
    """28.12.: opens the user's own restore script (backup.restore_script) in a new visible console
    window - like _pc_spawn: CREATE_NEW_CONSOLE, no output capture, no waiting; the window survives
    stopping locAIdash. The script is interactive (it lists the parts and asks for confirmation and
    the password itself), so the only argument added is -Echt for the real restore. Admin role AND
    loopback are enforced in the /api/action handler (same check as device approval)."""
    if not RESTORE_SCRIPT or not RESTORE_SCRIPT.exists():
        return {"ok": False, "message": "Wiederherstellungs-Skript nicht konfiguriert oder nicht gefunden."}
    mode = str((body or {}).get("mode") or "")
    if mode not in ("dry", "echt"):
        return {"ok": False, "message": "Unbekannter Modus."}
    cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(RESTORE_SCRIPT)]
    if mode == "echt":
        cmd.append("-Echt")
    if DRY_RUN:
        return {"ok": True, "dry_run": True, "plan": [subprocess.list2cmdline(cmd)],
                "message": f"DRY-RUN: Aktion backup_restore wuerde jetzt ausgefuehrt. Nichts wurde geaendert.\n> "
                           + subprocess.list2cmdline(cmd)}
    log_action(f"backup_restore ({mode}) oeffnet das Wiederherstellungsfenster")
    proc = subprocess.Popen(cmd, cwd=str(RESTORE_SCRIPT.parent), creationflags=NEW_CONSOLE)
    return {"ok": True, "message": f"Wiederherstellung ({mode}) in eigenem Fenster gestartet (PID {proc.pid})."}


def _pid_alive(pid: int) -> bool:
    try:
        return any(int(p.get("ProcessId") or 0) == pid for p in processes())
    except Exception:
        return False


def strata_key_fp() -> str:
    """SHA-256 des aktuellen Runtime- oder Reserve-Schluessels, niemals der Schluessel selbst."""
    try:
        key = _strata_current_record().get("key")
        if not key:
            return ""
        return hashlib.sha256(key.encode("utf-8")).hexdigest()
    except Exception:
        return ""


def wait_strata_api(timeout: int = 720, require_new_fp: str | None = None) -> dict:
    """Wartet, bis /v1/models mit dem aktuellen Schluessel ein Modell liefert. Loggt den Schluessel nie."""
    end = time.time() + timeout
    while time.time() < end:
        st = strata_model()
        if st.get("model") and st.get("http") == 200:
            fp = strata_key_fp()
            if require_new_fp and fp and fp == require_new_fp:
                time.sleep(2)
                continue
            return {"ok": True, "model": st["model"]}
        time.sleep(2)
    return {"ok": False, "model": None}


def refresh_after_strata(restart_oc: bool, restart_owui: bool) -> str:
    oc_ok = owui_ok = None
    if restart_oc:
        act_opencode("stop")
        oc_ok = bool(act_opencode("start").get("ok"))
    if restart_owui:
        owui_ok = bool(act_owui("restart").get("ok"))
    if restart_oc and restart_owui and oc_ok and owui_ok:
        return "OpenCode Phone und Open WebUI mit neuem Key neu gestartet"
    bits = []
    if restart_oc:
        bits.append("OpenCode Phone mit neuem Key neu gestartet" if oc_ok else
                    "OpenCode Phone konnte nicht neu gestartet werden")
    if restart_owui:
        bits.append("Open WebUI mit neuem Key neu gestartet" if owui_ok else
                    "Open WebUI konnte nicht neu gestartet werden")
    if not bits:
        return "OpenCode Phone und Open WebUI liefen nicht, nichts neu gestartet"
    return "; ".join(bits)


def _strata_start_script(model: str | None, opts: dict | None = None) -> dict:
    """Start through the configured optional start script. Only values from the configured
    whitelist (strata_models) reach the script; the script forwards them to strata.cmd.
    opts are one-time launch flags from the settings point, whitelisted here.
    The key/endpoint refresh after a successful start stays the same as on the desktop path."""
    opts = opts if isinstance(opts, dict) else {}
    allowed = {"context": ("32k", "64k", "128k", "256k"), "vision": ("off", "on", "gpu", "cpu"),
               "parallel": (1, 2, 3, 4), "kv": ("int8", "q4_0"), "mtp": ("on", "off"),
               "reasoning-effort": STRATA_EFFORTS}
    for k, v in opts.items():
        if k not in allowed or v not in allowed[k]:
            return {"ok": False, "message": f"Unbekannte Strata-Option: {k}={v}"}
    if not STRATA_START.is_file():
        return {"ok": False, "message": f"Nicht gefunden: {STRATA_START} (Pfad 'strata_start' in config.json pruefen)."}
    entry = strata_model_entry(model)
    if entry is None:
        avail = ", ".join(m["id"] for m in strata_models_all()) or "keine"
        return {"ok": False, "message": f"Unbekanntes Strata-Modell '{model or '-'}'. "
                                        f"Verfuegbare Modelle (strata_models in config.json + erkannt): {avail}."}
    eff = opts.get("reasoning-effort")    # 29.12.: the family must support the level, before anything starts
    if eff is not None and eff not in strata_effort_options(entry):
        return {"ok": False, "message": f"Nachdenken fuer dieses Modell nicht unterstuetzt: "
                                        f"diese Strata-Familie kennt keine Stufe '{eff}'."}
    oc_was_up = PORTS["opencode"] in listeners()
    owui_was_up = PORTS["owui"] in listeners()
    args = ["-Family", entry["family"], "-Model", entry["model"]]
    if opts.get("context"):
        args += ["-Context", opts["context"]]
    elif entry["context"]:
        args += ["-Context", entry["context"]]
    if opts.get("vision"):
        args += ["-Vision", opts["vision"]]
    if opts.get("parallel") is not None:
        args += ["-Parallel", str(opts["parallel"])]
    if opts.get("kv"):
        args += ["-Kv", opts["kv"]]
    if opts.get("mtp"):
        args += ["-Mtp", opts["mtp"]]
    if opts.get("reasoning-effort"):
        args += ["-Effort", opts["reasoning-effort"]]
    try:
        code, out = ps_file(STRATA_START, *args, timeout=900)
    except Exception as e:
        return {"ok": False, "message": f"Strata-Start fehlgeschlagen: {e}"}
    if code != 0:
        tail = " ".join(out.strip().splitlines()[-3:])[:400]
        return {"ok": False, "message": f"Strata-Start abgebrochen (Code {code}). {tail}"}
    waited = wait_strata_api(timeout=720)
    if not waited["ok"]:
        return {"ok": True, "message": "Strata-Startskript ausgerefuehrt, aber die API hat innerhalb von 12 Minuten "
                                       "nicht mit einem geladenen Modell geantwortet. Logs des Startskripts pruefen."}
    engine_load_record("strata", waited["model"])   # 31.12. (2a): nur wenn die API das Modell bestaetigt
    prefix = f"Strata gestartet, Modell {waited['model']} geladen"
    note = refresh_after_strata(oc_was_up, owui_was_up)
    return {"ok": True, "message": prefix + "; " + note + "."}


def _strata_start_desktop() -> dict:
    """29.12.: Desktop-App-Weg, unveraendert aus act_strata ausgelagert. Laeuft nur
    innerhalb von engine_starting(), damit alle Geraete den Start auf der
    Engine-Karte sehen."""
    if not STRATA_DESKTOP.exists():
        return {"ok": False, "message": f"Nicht gefunden: {STRATA_DESKTOP}"}
    oc_was_up = PORTS["opencode"] in listeners()
    owui_was_up = PORTS["owui"] in listeners()
    already = strata_model()
    if already.get("model") and already.get("http") == 200:
        subprocess.Popen([str(STRATA_DESKTOP)], cwd=str(STRATA_DESKTOP.parent), close_fds=True)
        return {"ok": True, "message": f"Strata laeuft bereits mit {already['model']}. "
                                       "OpenCode Phone und Open WebUI bleiben unveraendert."}
    subprocess.Popen([str(STRATA_DESKTOP)], cwd=str(STRATA_DESKTOP.parent), close_fds=True)
    waited = wait_strata_api(timeout=720)
    if not waited["ok"]:
        return {"ok": True, "message": "Strata-App gestartet, aber die API hat innerhalb von 12 Minuten nicht "
                                       "mit einem geladenen Modell geantwortet. Modell in der Strata-App laden, "
                                       "dann OpenCode Phone und Open WebUI bei Bedarf selbst neu starten."}
    engine_load_record("strata", waited["model"])   # 31.12. (2a): nur wenn die API das Modell bestaetigt
    prefix = f"Strata gestartet, Modell {waited['model']} geladen"
    note = refresh_after_strata(oc_was_up, owui_was_up)
    return {"ok": True, "message": prefix + "; " + note + "."}


def act_strata(kind: str, model: str | None = None, opts: dict | None = None) -> dict:
    if kind == "start":
        busy = _update_busy_message()   # 29.12.: kein Start, solange ein Update laeuft
        if busy:
            return {"ok": False, "message": busy}
        if ENGINE_EXCLUSIVE and gpu_holders()["basalt_holds"]:
            return {"ok": False, "message": "Gesperrt: Basalt laeuft. Strata und Basalt duerfen nicht gleichzeitig ein "
                                            "Modell halten (16 GB VRAM). Zuerst Basalt stoppen."}
        blk = custom_block_message("strata") if ENGINE_EXCLUSIVE else None
        if blk:
            return {"ok": False, "message": blk}
        if STRATA_START is not None:
            with engine_starting("strata", model or ""):   # 29.12.: Pruefungen oben laufen vorher
                return _strata_start_script(model, opts)
        with engine_starting("strata", ""):
            return _strata_start_desktop()
    if not STRATA_STOP.is_file():
        return _missing_script("Strata", STRATA_STOP, "strata")
    # 29.12.: nur melden, was wirklich passiert ist. Der Zustand wird vorher und nachher
    # selbst abgefragt; die Skriptausgabe erscheint nur noch bei einem Fehler.
    before = strata_model()
    code, out = ps_file(STRATA_STOP, timeout=200)
    after = strata_model()
    end = time.time() + STRATA_STOP_WAIT
    while _strata_still_up(after) and time.time() < end:
        time.sleep(1)
        after = strata_model()
    tail = " ".join(out.strip().splitlines()[-3:])[:400]
    if code != 0:
        return {"ok": False, "message": f"Strata-Stopp fehlgeschlagen (Code {code}). {tail}".strip()}
    if after.get("model"):
        return {"ok": False, "message": f"Strata laeuft noch, Modell {after['model']} ist weiter geladen."}
    if _strata_still_up(after):
        return {"ok": False, "message": "Strata laeuft noch, der Stopp hat nicht gewirkt."}
    if before.get("model"):
        return {"ok": True, "message": f"Strata gestoppt, Modell {before['model']} entladen."}
    if before.get("serving"):
        return {"ok": True, "message": "Strata gestoppt, es war kein Modell geladen."}
    return {"ok": True, "message": "Strata: kein geladenes Modell gefunden, nichts zu stoppen."}


STRATA_STOP_WAIT = 20   # seconds to wait for the API to go away after the stop script (tests shorten it)


def _strata_still_up(st: dict) -> bool:
    """True while Strata still holds a model or its API answers without a readable model list."""
    return bool(st.get("model")) or bool(st.get("serving") and st.get("http") != 200)


OWUI_START_TIMEOUT = 180   # seconds the dashboard waits for port 3000 (tests shorten it)
OWUI_POLL = 1.0
OWUI_MISSING_START = ("Open WebUI-Startskript nicht gefunden (start-owui.ps1 im Ordner owui_dir). "
                      "Vorlage: templates/open-webui/start-owui.ps1 aus dem locAIdash-Ordner dorthin kopieren (siehe AGENTS.md).")
OWUI_MISSING_STOP = ("Open WebUI-Stoppskript nicht gefunden (stop-owui.ps1 im Ordner owui_dir). "
                     "Vorlage: templates/open-webui/stop-owui.ps1 aus dem locAIdash-Ordner dorthin kopieren (siehe AGENTS.md).")


def _owui_cmd(script: Path) -> list[str]:
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)]


_script_cmd = _owui_cmd


def _owui_log_tail(path: Path, n: int = 20) -> str:
    lines = [ln.replace("\x00", "").rstrip() for ln in tail_file(path, n)]
    lines = [ln for ln in lines if ln.strip()]
    return "\n".join(lines) if lines else "(Log leer)"


def _owui_fail(head: str, logp: Path) -> dict:
    return {"ok": False, "message": f"{head}\nLog: logs/{logp.name}\n{_owui_log_tail(logp)}"}


def _script_watch(proc: subprocess.Popen, logp: Path, name: str, port: int, word: str, timeout: float,
                  no_model_rc: int = 0) -> dict:
    """Wait for the port, but notice at once if the start script dies (exit code + log tail).
    no_model_rc: the script's exit code for "no model is running" - shown as the same clean
    message the OpenCode-PC row gives (0 = no such code)."""
    t0 = time.time()
    end = t0 + timeout
    while True:
        rc = proc.poll()
        up = port in listeners()
        if rc is not None:
            if rc == 0 and (up or wait_port(port, True, 5)):
                return {"ok": True, "message": f"{name} {word}."}
            if rc == 0:
                return _owui_fail(f"{name}-Start unvollstaendig: Das Startskript endete mit Code 0, aber Port {port} ist nicht offen.", logp)
            if no_model_rc and rc == no_model_rc:
                return _owui_fail("Kein Modell laeuft - bitte zuerst ein Modell starten.", logp)
            return _owui_fail(f"{name}-Start abgebrochen: Das Startskript endete nach {int(time.time() - t0)} s mit Code {rc}.", logp)
        if up:
            time.sleep(min(2.0, OWUI_POLL * 2))   # short grace: a script that fails right after the port opened
            rc = proc.poll()
            if rc not in (None, 0):
                return _owui_fail(f"{name}-Start abgebrochen: Das Startskript endete nach {int(time.time() - t0)} s mit Code {rc}.", logp)
            return {"ok": True, "message": f"{name} {word}."}
        if time.time() >= end:
            return _owui_fail(f"{name} lauscht nach {int(timeout)} s nicht auf Port {port}.", logp)
        time.sleep(OWUI_POLL)


def _owui_watch(proc: subprocess.Popen, logp: Path, word: str) -> dict:
    return _script_watch(proc, logp, "Open WebUI", 3000, word, OWUI_START_TIMEOUT)


def _missing_script(label: str, script: Path, tpl: str) -> dict:
    return {"ok": False, "message": f"{label}: Skript nicht gefunden: {script.name} (erwartet in {script.parent}). "
                                    f"Vorlage: templates/{tpl}/ aus dem locAIdash-Ordner dorthin kopieren (siehe AGENTS.md)."}


def _start_script(label: str, script: Path, tpl: str, port: int, slug: str, word: str, timeout: float = 90,
                  no_model_rc: int = 0) -> dict:
    if not script.is_file():
        return _missing_script(label, script, tpl)
    logp = LOG_DIR / f"{slug}-start-{datetime.now().strftime('%Y-%m-%d_%H%M%S')}.log"
    try:
        proc = spawn_watched(_script_cmd(script), str(script.parent), logp, env=clean_py_env())
    except OSError as e:
        return {"ok": False, "message": f"{label}-Start fehlgeschlagen: {e}"}
    return _script_watch(proc, logp, label, port, word, timeout, no_model_rc=no_model_rc)


def act_owui(kind: str) -> dict:
    lis = listeners()
    if kind == "stop":
        if 3000 not in lis:
            return {"ok": True, "message": "Open WebUI laeuft nicht."}
        if not OWUI_STOP.is_file():
            return {"ok": False, "message": OWUI_MISSING_STOP}
        ps_file(OWUI_STOP, timeout=60)
        ok = wait_port(3000, False, 30)
        return {"ok": ok, "message": "Open WebUI gestoppt." if ok else "Open WebUI lauscht noch auf Port 3000."}
    if kind == "start" and 3000 in lis:
        return {"ok": True, "message": "Open WebUI laeuft bereits."}
    if not OWUI_START.is_file():            # check first: never stop a running Open WebUI that we cannot start again
        return {"ok": False, "message": OWUI_MISSING_START}
    if not _oc_pc_model():                  # Open WebUI needs a running model (decision 16.12.)
        return {"ok": False, "message": "Kein Modell laeuft - bitte zuerst ein Modell starten."}
    if kind == "restart" and 3000 in lis:
        if not OWUI_STOP.is_file():
            return {"ok": False, "message": OWUI_MISSING_STOP}
        ps_file(OWUI_STOP, timeout=60)
        if not wait_port(3000, False, 30):
            return {"ok": False, "message": "Open WebUI lauscht nach dem Stopp noch auf Port 3000."}
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    logp = LOG_DIR / f"owui-start-{stamp}.log"
    try:
        proc = spawn_watched(_owui_cmd(OWUI_START), str(OWUI_DIR), logp, env=clean_py_env())
    except OSError as e:
        return {"ok": False, "message": f"Open WebUI-Start fehlgeschlagen: {e}"}
    return _owui_watch(proc, logp, "neu gestartet" if kind == "restart" else "gestartet")


def act_opencode(kind: str) -> dict:
    if kind == "start":
        if 4096 in listeners():
            return {"ok": True, "message": "OpenCode-Phone-Server laeuft bereits."}
        return _start_script("OpenCode-Phone-Server", OC_START, "opencode", 4096, "opencode", "gestartet", 90, no_model_rc=7)
    if not OC_STOP.is_file():
        return _missing_script("OpenCode-Phone-Server", OC_STOP, "opencode")
    code, out = ps_file(OC_STOP, timeout=60)
    ok = 4096 not in listeners()
    return {"ok": ok, "message": "OpenCode-Phone-Server gestoppt." if ok else f"Port 4096 lauscht noch (Code {code})."}


def act_opencode_restart() -> dict:
    if not OC_START.is_file():            # check first: never stop a server we cannot start again
        return _missing_script("OpenCode-Phone-Server", OC_START, "opencode")
    if 4096 in listeners():
        if not OC_STOP.is_file():
            return _missing_script("OpenCode-Phone-Server", OC_STOP, "opencode")
        ps_file(OC_STOP, timeout=60)
        wait_port(4096, False, 30)
    return _start_script("OpenCode-Phone-Server", OC_START, "opencode", 4096, "opencode", "neu gestartet", 90, no_model_rc=7)


def _oc_server_pw_file() -> Path:
    """The password file the phone start script uses: 'password_file' from opencode.config.json
    (relative paths resolve against tools_dir), default 'opencode-server.pw'. Same lookup as the
    script. Its content is only ever used in memory - never logged or printed."""
    try:
        cfg = json.loads(OC_CFG.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, AttributeError):
        cfg = {}
    rel = cfg.get("password_file") if isinstance(cfg, dict) else None
    p = Path(os.path.expandvars(str(rel) if rel else "opencode-server.pw"))
    return p if p.is_absolute() else TOOLS / p


def _oc_pair_code(host: str, pw: str) -> tuple[int, str]:
    """POST /api/pair on the running phone server (Basic Auth, user 'opencode', password from the
    password file). Returns (status, code); the code is '' when the server refused or did not
    answer. The password stays in memory - it is never logged."""
    cred = base64.b64encode(("opencode:" + pw).encode()).decode()
    req = urllib.request.Request(f"http://{host}:{PORTS['opencode']}/api/pair", data=b"", method="POST",
                                 headers={"Authorization": "Basic " + cred, "Content-Length": "0",
                                          "User-Agent": "locaidash"})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            body = json.loads(r.read().decode("utf-8", "replace"))
            return r.status, str((body or {}).get("code") or "")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception:
        return 0, ""


def act_opencode_phone_login() -> dict:
    """One-tap phone login (Idee Topse, 15.12.): the dashboard creates a single-use link on the
    running phone server (POST /api/pair, Basic Auth from the password file) and shows it as a QR
    code. On the phone: tap the link - the server sets its session cookie (400 days) and the user
    is signed in, no password typing. On the PC: scan the QR code with the phone. The link is
    valid 5 minutes and works once; password and code are never logged."""
    lis = listeners()
    if PORTS["opencode"] not in lis:
        return {"ok": False, "message": "OpenCode-Phone-Server laeuft nicht - bitte zuerst starten."}
    addrs = [a for a, _ in lis.get(PORTS["opencode"], [])]
    lan = [a for a in addrs if a not in ("127.0.0.1", "::1", "0.0.0.0", "::")]
    if lan:
        host = lan[0]                       # the address the server really listens on (phone can reach it)
    elif any(a in ("0.0.0.0", "::") for a in addrs):
        host = pair_host()                  # binds everywhere: use the host the phone uses for this PC
    else:
        return {"ok": False, "message": "Der Phone-Server lauscht nur auf diesem PC - von einem Phone nicht erreichbar."}
    if not host:
        return {"ok": False, "message": "Keine LAN-Adresse fuer den Link gefunden (allowed_hosts pruefen)."}
    pw_file = _oc_server_pw_file()
    try:
        pw = pw_file.read_text(encoding="utf-8-sig").strip()
    except OSError:
        return {"ok": False, "message": f"Passwort-Datei nicht gefunden: {pw_file.name} (erwartet in {pw_file.parent})."}
    if len(pw) < 16:
        return {"ok": False, "message": "Passwort-Datei ist leer oder zu kurz."}
    status, code = _oc_pair_code(host, pw)
    if status == 401:
        return {"ok": False, "message": "Der Phone-Server nimmt das Passwort aus der Datei nicht an. Bitte OpenCode Phone neu starten."}
    if not code:
        return {"ok": False, "message": f"Phone-Server lehnt den Link ab (Code {status})." if status
                else "Phone-Server antwortet nicht."}
    url = f"http://{host}:{PORTS['opencode']}/auth/connect/{code}"
    return {"ok": True, "url": url, 
            "message": "Anmeldelink bereit - 5 Minuten gueltig, einmalig nutzbar."}


def oc_pc_projects() -> list[str]:
    """Subfolder names under opencode_pc.projects_root (sorted, no dot-folders). Empty when the
    config entry is missing: the row then starts without -Projekt like before (folder dialog)."""
    if not OC_PC_ROOT or not OC_PC_ROOT.is_dir():
        return []
    try:
        return sorted(d.name for d in OC_PC_ROOT.iterdir() if d.is_dir() and not d.name.startswith("."))
    except OSError:
        return []


def oc_pc_default() -> str:
    """Preselection: last project started on this PC, else config default_project, else first folder."""
    projects = oc_pc_projects()
    if not projects:
        return ""
    try:
        last = str(json.loads(OC_PC_STATE.read_text(encoding="utf-8")).get("project", ""))
    except (OSError, ValueError, AttributeError):
        last = ""
    return last if last in projects else (OC_PC_DEFAULT if OC_PC_DEFAULT in projects else projects[0])


def _oc_pc_remember(project: str) -> None:
    """Remember the last started project on this PC (data/opencode-pc.json) so phone and PC
    dashboard preselect the same one."""
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        OC_PC_STATE.write_text(json.dumps({"project": project}), encoding="utf-8")
    except OSError:
        pass


def _oc_pc_model() -> dict | None:
    """Fresh check (no 8 s cache) whether a model runs anywhere, same order as the status card:
    Basalt health model, Strata instance model, Basalt loading, first configured engine with a
    loaded model. Returns {"engine": <engine id>, "name": <model name or None>}, None if nothing
    runs. Shared by the model-requiring services (OpenCode PC/Phone, Open WebUI, OpenCode
    Desktop): they only check this - starting engines/models stays with the engine rows."""
    sv = service_status()
    if sv["basalt"].get("model"):
        return {"engine": "basalt", "name": sv["basalt"]["model"]}
    if sv["strata"].get("model"):
        return {"engine": "strata", "name": sv["strata"]["model"]}
    if sv["basalt"].get("loading"):
        return {"engine": "basalt", "name": None}
    held = next((x for x in engines_status() if x["loaded"]), None)
    if held:
        return {"engine": held["id"], "name": held["loaded"][0]}
    return None


def act_opencode_pc(kind: str, project: str | None = None) -> dict:
    """OpenCode PC - Terminal row: the user's own interactive script in a visible window. Engine
    and model come from a fresh check (_oc_pc_model: Basalt first, then Strata) - the row has no
    engine pulldown. Before starting it checks that a model runs; if none does it says so and
    starts nothing (engine/model start stays with the engine rows). With opencode_pc.projects_root
    set, the project pulldown passes -Projekt <folder> so the script skips its folder dialog
    (startable from the phone). The dashboard keeps the Popen of the window it started, so
    "stop" closes only its own windows - never a terminal the user opened by hand."""
    if kind == "stop":
        return _oc_pc_stop()
    if kind != "start":
        return {"ok": False, "message": "Ungueltige Eingabe."}
    script = OC_PC_BASALT
    if not script.is_file():
        return {"ok": False, "message": f"OpenCode-PC-Startskript nicht gefunden: {script.name} (erwartet in {script.parent}). "
                                        f"Keine Vorlage vorhanden: das Skript muss im tools_dir liegen."}
    m = _oc_pc_model()
    if not m:
        return {"ok": False, "message": "Kein Modell laeuft - bitte zuerst ein Modell starten."}
    disp = str(m.get("engine") or "").capitalize()
    args: list[str] = ["-Engine", m["engine"]]
    if m.get("name"):
        args += ["-Modell", m["name"]]
    proj = ""
    projects = oc_pc_projects()
    if projects:
        proj = str(project or "").strip() or oc_pc_default()
        if proj not in projects:            # only real subfolders of projects_root, never arbitrary paths
            return {"ok": False, "message": "Ungueltige Eingabe."}
        args += ["-Projekt", str(OC_PC_ROOT / proj)]
    try:
        proc = _pc_spawn(script, *args)
    except OSError as e:
        return {"ok": False, "message": f"OpenCode-PC ({disp})-Start fehlgeschlagen: {e}"}
    if proc is not None and getattr(proc, "pid", None):
        _OC_PC_PROCS.append(proc)
    if proj:
        _oc_pc_remember(proj)
        return {"ok": True, "message": f"OpenCode-PC ({disp}) startet in einem neuen Fenster (Projekt: {proj})."}
    return {"ok": True, "message": f"OpenCode-PC ({disp}) startet in einem neuen Fenster."}


# Terminal windows this dashboard started (Popen of the visible console): only those are ever
# closed by the Stoppen button. In-memory on purpose - after a dashboard restart the old windows
# are unknown again and the button says "war bereits aus" instead of closing something foreign.
_OC_PC_PROCS: list = []


def _oc_pc_alive(p) -> bool:
    try:
        return p is not None and p.poll() is None
    except Exception:
        return False


def _oc_pc_stop() -> dict:
    """Close the terminal window(s) this dashboard started. The OpenCode session inside ends with
    the window (the UI asks first). Console trees need taskkill /T /F; dead Popen objects are
    dropped from the list."""
    procs = [p for p in _OC_PC_PROCS if _oc_pc_alive(p)]
    _OC_PC_PROCS[:] = procs
    if not procs:
        return {"ok": True, "message": "OpenCode-PC-Terminal war bereits aus."}
    _taskkill([p.pid for p in procs], force=True)
    deadline = time.time() + _OC_PC_STOP_WAIT
    while time.time() < deadline and any(_oc_pc_alive(p) for p in procs):
        time.sleep(0.2)
    left = [p for p in procs if _oc_pc_alive(p)]
    if left:
        return {"ok": False, "message": f"OpenCode-PC-Terminal liess sich nicht schliessen (PID {left[0].pid})."}
    _OC_PC_PROCS[:] = [p for p in _OC_PC_PROCS if _oc_pc_alive(p)]   # drop the closed windows
    return {"ok": True, "message": "OpenCode-PC-Terminal gestoppt."}


_OC_PC_STOP_WAIT = 5.0          # seconds to wait for the killed trees to disappear (tests shorten it)
_OC_DESKTOP_STOP_WAIT = 5.0     # seconds between the graceful stop attempt and the forced one


def _taskkill(pids: list[int], force: bool = False, timeout: int = 30) -> int:
    args = ["taskkill.exe", "/PID", ",".join(str(p) for p in pids), "/T"]
    if force:
        args.append("/F")
    code, _out = run(args, timeout=timeout)
    return code


def _pid_running(pid: int) -> bool:
    try:
        return any(int(p.get("ProcessId") or 0) == pid for p in processes())
    except Exception:
        return False


def oc_desktop_state(procs: list[dict] | None = None) -> dict:
    """Is the OpenCode desktop app running, and which service port does its newest log report?
    Matched by executable path - the terminal CLI may also be named opencode.exe, the name alone
    is not enough. The service port is random per app start, loopback-only, and read from the app
    log: after an app update the log format may change, then the port stays None (the LED still
    shows the app as running)."""
    if procs is None:
        procs = processes()
    exe = str(OC_DESKTOP).casefold()
    hits = [p for p in procs if str(p.get("ExecutablePath") or "").casefold() == exe]
    return {"up": bool(hits), "port": _oc_desktop_port() if hits else None}


def _oc_desktop_port() -> int | None:
    try:
        dirs = sorted((d for d in OC_DESKTOP_LOGS.iterdir() if d.is_dir()), key=lambda d: d.name)
        if not dirs:
            return None
        text = (dirs[-1] / "main.log").read_text(encoding="utf-8", errors="replace")[-20000:]
    except OSError:
        return None
    hits = re.findall(r"url: 'http://127\.0\.0\.1:(\d{2,5})'", text)
    return int(hits[-1]) if hits else None


def _oc_desktop_main_pid() -> int | None:
    """PID of the app's main process (renderer/GPU children carry --type= in their command line)."""
    exe = str(OC_DESKTOP).casefold()
    hits = [p for p in processes() if str(p.get("ExecutablePath") or "").casefold() == exe]
    mains = [p for p in hits if "--type=" not in str(p.get("CommandLine") or "")]
    pool = mains or hits
    if not pool:
        return None
    try:
        return min(int(p.get("ProcessId") or 0) for p in pool) or None
    except (TypeError, ValueError):
        return None


def act_opencode_desktop(kind: str, project: str | None = None) -> dict:
    """OpenCode PC - Desktop row: start/stop the OpenCode desktop app. The app uses its own
    configuration (like a double click today); the project pulldown is passed as a start argument
    (best effort - the app may ignore it, especially when it already runs). Stopping the app ends
    running assistant sessions inside it - the UI asks first, and AI Full Stop leaves the desktop
    checkbox unchecked by default."""
    if kind == "stop":
        return _oc_desktop_stop()
    if kind != "start":
        return {"ok": False, "message": "Ungueltige Eingabe."}
    if oc_desktop_state()["up"]:
        return {"ok": True, "message": "OpenCode-Desktop laeuft bereits."}
    if not OC_DESKTOP.is_file():
        return {"ok": False, "message": f"Nicht gefunden: {OC_DESKTOP}"}
    if not _oc_pc_model():                  # the desktop app needs a running model (decision 16.12.)
        return {"ok": False, "message": "Kein Modell laeuft - bitte zuerst ein Modell starten."}
    args: list[str] = []
    projects = oc_pc_projects()
    if projects:
        proj = str(project or "").strip() or oc_pc_default()
        if proj not in projects:            # only real subfolders of projects_root, never arbitrary paths
            return {"ok": False, "message": "Ungueltige Eingabe."}
        args = [str(OC_PC_ROOT / proj)]
        _oc_pc_remember(proj)
    try:
        subprocess.Popen([str(OC_DESKTOP), *args], cwd=str(OC_DESKTOP.parent), close_fds=True)
    except OSError as e:
        return {"ok": False, "message": f"OpenCode-Desktop-Start fehlgeschlagen: {e}"}
    if args:
        return {"ok": True, "message": f"OpenCode-Desktop startet (Projekt: {Path(args[0]).name})."}
    return {"ok": True, "message": "OpenCode-Desktop startet."}


_OCT_SVC_WAIT = 20   # seconds act_opencode_service_start waits for the service registration


def _oct_service_spawn(cmd: list[str]) -> None:
    """Not run(): the service would inherit the output pipes and run() would wait for them."""
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=NO_WINDOW, close_fds=True)


def act_opencode_service_start() -> dict:
    """Start the OpenCode background service with the CLI that ships with the desktop app
    (opencode-cli.exe service start: no shell, hidden window) and wait until the registration
    is valid. Already running: nothing is started. Raw CLI output never reaches message or log."""
    if _oct_service(fresh=True):
        return {"ok": True, "message": "OpenCode-Dienst laeuft bereits."}
    if not OC_DESKTOP_CLI.is_file():
        return {"ok": False, "message": f"Nicht gefunden: {OC_DESKTOP_CLI}"}
    try:
        _oct_service_spawn([str(OC_DESKTOP_CLI), "service", "start"])
    except OSError:
        return {"ok": False, "message": "OpenCode-Dienst hat sich nicht gemeldet."}
    end = time.time() + _OCT_SVC_WAIT
    while time.time() < end:
        if _oct_service(fresh=True):
            return {"ok": True, "message": "OpenCode-Dienst gestartet."}
        time.sleep(0.5)
    return {"ok": False, "message": "OpenCode-Dienst hat sich nicht gemeldet."}


def _oc_desktop_stop() -> dict:
    if not oc_desktop_state()["up"]:
        return {"ok": True, "message": "OpenCode-Desktop war bereits aus."}
    pid = _oc_desktop_main_pid()
    if not pid:
        return {"ok": True, "message": "OpenCode-Desktop war bereits aus."}   # quit between the two checks
    _taskkill([pid])                        # graceful first: WM_CLOSE lets the app clean up
    deadline = time.time() + _OC_DESKTOP_STOP_WAIT
    while time.time() < deadline and _pid_running(pid):
        time.sleep(0.25)
    if _pid_running(pid):
        _taskkill([pid], force=True)
        time.sleep(0.5)
    if _pid_running(pid):
        return {"ok": False, "message": f"OpenCode-Desktop liess sich nicht stoppen (PID {pid})."}
    return {"ok": True, "message": "OpenCode-Desktop gestoppt."}


def act_searxng(kind: str = "restart") -> dict:
    if kind == "start":
        if 8888 in listeners():
            return {"ok": True, "message": "SearXNG laeuft bereits."}
        return _start_script("SearXNG", SEARX_START, "searxng", 8888, "searxng", "gestartet", 90)
    if kind == "stop":
        if 8888 not in listeners():
            return {"ok": True, "message": "SearXNG laeuft nicht."}
        if not SEARX_STOP.is_file():
            return _missing_script("SearXNG", SEARX_STOP, "searxng")
        ps_file(SEARX_STOP, timeout=60)
        ok = wait_port(8888, False, 20)
        return {"ok": ok, "message": "SearXNG gestoppt." if ok else "SearXNG lauscht noch auf Port 8888."}
    if not SEARX_START.is_file():         # check first: never stop a running SearXNG that we cannot start again
        return _missing_script("SearXNG", SEARX_START, "searxng")
    if 8888 in listeners():
        if not SEARX_STOP.is_file():
            return _missing_script("SearXNG", SEARX_STOP, "searxng")
        ps_file(SEARX_STOP, timeout=60)
        wait_port(8888, False, 20)
    return _start_script("SearXNG", SEARX_START, "searxng", 8888, "searxng", "neu gestartet", 90)


def chat_searxng_status() -> dict:
    """Is the local SearXNG up, and is its start script there? Cheap port check (no HTTP
    probe): drives the chat tab's web-search hint and the auto-start on tab selection."""
    return {"running": PORTS["searxng"] in listeners(),
            "script_missing": not SEARX_START.is_file()}


def chat_searxng_ensure() -> dict:
    """Chat tab selected with web search on: start SearXNG in the background when it is not
    running (once per browser session - the client throttles the call via sessionStorage).
    Starting a service stays an admin action; dry_run only reports."""
    st = chat_searxng_status()
    if st["running"]:
        return {"ok": True, "starting": False, **st}
    if st["script_missing"]:
        return {"ok": False, "starting": False, "code": "script_missing", **st}
    if DRY_RUN:
        return {"ok": True, "starting": False, "dry_run": True, **st}
    threading.Thread(target=act_searxng, args=("start",), daemon=True).start()
    return {"ok": True, "starting": True, **st}


def _searxng_autostart() -> None:
    """Background start of SearXNG when locAIdash starts (decision 16.12.). Never blocks the
    server; a missing script or a failed start only goes to the action log."""
    try:
        if PORTS["searxng"] in listeners():
            return
        res = act_searxng("start")
        if not res.get("ok"):
            log_action("SearXNG-Autostart: " + " ".join(str(res.get("message") or "fehlgeschlagen").split())[:300])
    except Exception as e:
        log_action(f"SearXNG-Autostart fehlgeschlagen: {e}")


# Standby mit Vorlaufzeit (Topse, 17.12.): Ein Standby direkt vom Phone reisst den PC
# sofort wieder hoch, weil das Phone-Dashboard weiter fragt. Deshalb: 30 s Vorlauf -
# in dieser Zeit kann das Dashboard geschlossen werden, "Abbrechen" stoppt den
# geplanten Standby. Lock + Zähler (Review 17.12.): zwei schnelle Klicks starten
# niemals einen zweiten Timer, und ein ueberholter Thread verwirft sich selbst.
STANDBY_DELAY = 30
_standby_lock = threading.Lock()
_standby_cancel = threading.Event()
_standby_timer: threading.Thread | None = None
_standby_gen = 0


def _standby_pending() -> bool:
    with _standby_lock:
        return _standby_timer is not None and _standby_timer.is_alive() and not _standby_cancel.is_set()


def _standby_abort() -> None:
    """Cancel a pending standby (Abbrechen, Neustart, Herunterfahren): ein geplanter
    Standby darf nach einer anderen Power-Aktion niemals noch ausfuehren."""
    with _standby_lock:
        _standby_cancel.set()


def _suspend() -> None:
    """S3 standby through the Windows function itself. Not via rundll32: it does not pass the
    three flags on, so Windows can get "disable all wake events" and ignores Wake-on-LAN."""
    ctypes.WinDLL("ntdll").RtlAdjustPrivilege(19, 1, 0, ctypes.byref(ctypes.c_ubyte()))   # SeShutdownPrivilege
    dll = ctypes.WinDLL("powrprof", use_last_error=True)
    if not dll.SetSuspendState(0, 0, 0):         # no hibernate, no force, wake events stay enabled
        raise OSError(f"SetSuspendState: Windows-Fehler {ctypes.get_last_error()}")


def _standby_run(gen: int) -> None:
    if _standby_cancel.wait(STANDBY_DELAY):
        log_action("Standby abgebrochen (Vorlaufzeit).")
        return
    with _standby_lock:
        if gen != _standby_gen or _standby_cancel.is_set():
            return                      # eine neuere Power-Aktion hat uebernommen
    # S3-Standby (Ruhezustand ist auf diesem PC deaktiviert)
    # Statuswechsel ins Protokoll (Topse, 18.12.) - VOR dem Schlafen schreiben,
    # danach laeuft der Prozess nicht mehr. Das Phone findet den Eintrag in den Logs.
    log_action(f"PC geht in Standby (nach {STANDBY_DELAY} s Vorlauf).")
    try:
        _suspend()                      # kehrt erst nach dem Aufwachen zurueck
    except Exception as e:
        log_action(f"Standby fehlgeschlagen: {e}")
        return


def act_power(kind: str) -> dict:
    global _standby_timer, _standby_gen
    if kind == "standby":
        with _standby_lock:
            if _standby_timer is not None and _standby_timer.is_alive() and not _standby_cancel.is_set():
                return {"ok": False, "message": "Standby ist bereits geplant."}
            _standby_cancel.clear()
            _standby_gen += 1
            gen = _standby_gen
            _standby_timer = threading.Thread(target=_standby_run, args=(gen,), daemon=True)
            _standby_timer.start()
        return {"ok": True, "message": f"Standby in {STANDBY_DELAY} Sekunden. Dashboard schliessen oder 'Abbrechen' tippen."}
    if kind == "restart":
        _standby_abort()                # ein geplanter Standby darf nach dem Neustart nicht mehr feuern
        # /g und /sg statt /r und /s: Windows meldet danach wieder an und sperrt, sonst startet
        # der Autostart nicht und das Dashboard fehlt nach Wake-on-LAN (31.12.)
        code, out = run(["shutdown.exe", "/g", "/t", "30", "/c", "Dashboard: Neustart in 30 Sekunden"], timeout=15)
        if code != 0:
            return {"ok": False, "message": "Neustart fehlgeschlagen (shutdown.exe)."}
        return {"ok": True, "message": "Neustart in 30 Sekunden. Abbrechen mit 'Abbrechen (shutdown /a)'."}
    if kind == "shutdown":
        _standby_abort()
        code, out = run(["shutdown.exe", "/sg", "/t", "30", "/c", "Dashboard: Herunterfahren in 30 Sekunden"], timeout=15)
        if code != 0:
            return {"ok": False, "message": "Herunterfahren fehlgeschlagen (shutdown.exe)."}
        return {"ok": True, "message": "Herunterfahren in 30 Sekunden. Abbrechen mit 'Abbrechen (shutdown /a)'."}
    if kind == "cancel":
        had_standby = _standby_pending()
        _standby_abort()
        code, out = run(["shutdown.exe", "/a"], timeout=15)
        if had_standby:
            return {"ok": True, "message": "Geplanter Standby abgebrochen."}
        return {"ok": code == 0, "message": "Geplanter Neustart/Herunterfahren abgebrochen." if code == 0
                else "Nichts abzubrechen."}
    return {"ok": False, "message": "Unbekannte Aktion."}



def act_stop_all(desktop: bool = False, engines: bool = True, web: bool = True, phone: bool = True) -> dict:
    """Gaming-Modus: alle AI-Dienste stoppen, die der UI-Dialog angekreuzt hat. Das Dashboard
    bleibt an. Die Desktop-App ist opt-in (desktop=False): ihr Stopp beendet laufende
    Assistenten-Sessions in der App - der Dialog hat sie deshalb standardmäßig abgewählt."""
    lines: list[str] = []
    ok = True

    if engines:
        if service_status()["basalt"]["up"]:
            r = act_basalt("stop", None)
            if r.get("ok"):
                lines.append("Basalt: gestoppt")
            else:
                ok = False
                lines.append("Basalt: Stopp fehlgeschlagen. " + (r.get("message") or ""))
        else:
            lines.append("Basalt: war bereits aus")

        st = strata_model()
        if st.get("serving") or st.get("app_running"):
            r = act_strata("stop")
            if r.get("ok"):
                lines.append("Strata: gestoppt")
            else:
                ok = False
                lines.append("Strata: Stopp fehlgeschlagen. " + (r.get("message") or ""))
        else:
            lines.append("Strata: war bereits aus")

    if phone:
        if 4096 in listeners():
            r = act_opencode("stop")
            if r.get("ok"):
                lines.append("OpenCode Phone: gestoppt")
            else:
                ok = False
                lines.append("OpenCode Phone: Stopp fehlgeschlagen. " + (r.get("message") or ""))
        else:
            lines.append("OpenCode Phone: war bereits aus")

    if web:
        if 3000 in listeners():
            r = act_owui("stop")
            if r.get("ok"):
                lines.append("Open WebUI: gestoppt")
            else:
                ok = False
                lines.append("Open WebUI: Stopp fehlgeschlagen. " + (r.get("message") or ""))
        else:
            lines.append("Open WebUI: war bereits aus")

        if 8888 in listeners():
            r = act_searxng("stop")
            if r.get("ok"):
                lines.append("SearXNG: gestoppt")
            else:
                ok = False
                lines.append("SearXNG: Stopp fehlgeschlagen. " + (r.get("message") or ""))
        else:
            lines.append("SearXNG: war bereits aus")

    if desktop:
        if oc_desktop_state()["up"]:
            r = act_opencode_desktop("stop")
            if r.get("ok"):
                lines.append("OpenCode-Desktop: gestoppt")
            else:
                ok = False
                lines.append("OpenCode-Desktop: Stopp fehlgeschlagen. " + (r.get("message") or ""))
        else:
            lines.append("OpenCode-Desktop: war bereits aus")

    distros = wsl_running_distros() if WSL_ENABLED else []
    if not WSL_ENABLED:
        pass
    elif distros:
        code, _out = _wsl_run(["--shutdown"], timeout=60)
        left = wsl_running_distros()
        wsl_cache_clear()
        if code == 0 and not left:
            lines.append("WSL: gestoppt (" + ", ".join(distros) + ")")
        else:
            ok = False
            still = ", ".join(left) if left else "unbekannt"
            lines.append("WSL: Stopp unvollstaendig (noch aktiv: " + still + ")")
    else:
        wsl_cache_clear()
        lines.append("WSL: war bereits aus")

    lines.append("Das Dashboard bleibt an.")
    if SEARXNG_RESUME_TASK:
        lines.append(f'Hinweis: Die geplante Aufgabe "{SEARXNG_RESUME_TASK}" startet SearXNG nach einem Standby wieder.')
    return {"ok": ok, "message": "\n".join(lines)}


def _basalt_start(body: dict) -> dict:
    """Basalt card start: hand the checked settings-point levers (same whitelist as act_model_start)
    to act_basalt, which applies them right before the model really starts (28.12.: a refused
    start must not change the config). No dialog: the card already shows current -> suggestion."""
    changes = body.get("config_apply")
    if not (isinstance(changes, dict) and changes and body.get("model")):
        changes = None
    return act_basalt("start", body.get("model"), changes)


ACTIONS = {
    "basalt_start": _basalt_start,
    "basalt_switch": lambda b: act_basalt("switch", b.get("model")),
    "basalt_stop": lambda b: act_basalt("stop", None),
    "basalt_reset": lambda b: act_basalt_reset(b.get("model")),
    "strata_start": lambda b: act_strata("start", b.get("model"), b.get("strata_opts") if isinstance(b.get("strata_opts"), dict) else None),
    "strata_stop": lambda b: act_strata("stop"),
    "strata_update": lambda b: act_strata_update(),
    "basalt_update": lambda b: act_basalt_update(),
    "owui_start": lambda b: act_owui("start"),
    "owui_restart": lambda b: act_owui("restart"),
    "owui_stop": lambda b: act_owui("stop"),
    "opencode_start": lambda b: act_opencode("start"),
    "opencode_stop": lambda b: act_opencode("stop"),
    "opencode_restart": lambda b: act_opencode_restart(),
    "opencode_phone_login": lambda b: act_opencode_phone_login(),
    "opencode_pc_start": lambda b: act_opencode_pc("start", b.get("project")),
    "opencode_pc_stop": lambda b: act_opencode_pc("stop"),
    "opencode_desktop_start": lambda b: act_opencode_desktop("start", b.get("project")),
    "opencode_desktop_stop": lambda b: act_opencode_desktop("stop"),
    "opencode_service_start": lambda b: act_opencode_service_start(),
    "searxng_start": lambda b: act_searxng("start"),
    "searxng_restart": lambda b: act_searxng("restart"),
    "searxng_stop": lambda b: act_searxng("stop"),
    "stop_all": lambda b: act_stop_all(desktop=bool(b.get("desktop")), engines=bool(b.get("engines", True)),
                                       web=bool(b.get("web", True)), phone=bool(b.get("phone", True))),
    "model_start": act_model_start,
    "backup": lambda b: act_backup(b),
    "backup_restore": lambda b: act_backup_restore(b),
    "engine_unload": act_engine_unload,
    "engine_load": act_engine_load,
    "power_standby": lambda b: act_power("standby"),
    "power_restart": lambda b: act_power("restart"),
    "power_shutdown": lambda b: act_power("shutdown"),
    "power_cancel": lambda b: act_power("cancel"),
}


def _ps_cmd(path: Path) -> str:
    return f'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "{path}"'


def _oc_pc_plan(body: dict) -> list[str]:
    """Dry-run plan for the OpenCode PC row: -Engine/-Modell come from a fresh model check
    (the button refuses when no model runs), -Projekt is added when a project pulldown exists."""
    cmd = _ps_cmd(OC_PC_BASALT)
    m = _oc_pc_model()
    if m:
        cmd += f' -Engine "{m["engine"]}"'
        if m.get("name"):
            cmd += f' -Modell "{m["name"]}"'
    projects = oc_pc_projects()
    if projects:
        proj = str(body.get("project") or "").strip() or oc_pc_default()
        if proj in projects:
            cmd += f' -Projekt "{OC_PC_ROOT / proj}"'
    return [cmd]


def _oc_desktop_plan(body: dict) -> list[str]:
    """Dry-run plan for the OpenCode desktop row: the app exe, plus the project folder as start
    argument when a project pulldown exists (the app may ignore it - it uses its own config)."""
    cmd = f'"{OC_DESKTOP}"'
    projects = oc_pc_projects()
    if projects:
        proj = str(body.get("project") or "").strip() or oc_pc_default()
        if proj in projects:
            cmd += f' "{OC_PC_ROOT / proj}"'
    return [cmd]


def _strata_start_plan(body: dict) -> list[str]:
    """Dry-run plan for the Strata row: the optional start script with the configured model,
    or the Strata app exe when no script is configured. Nothing secret is shown."""
    if STRATA_START is None:
        return [f'"{STRATA_DESKTOP}"', "Ohne Startskript: die Strata-App startet ohne Modellauswahl"]
    cmd = _ps_cmd(STRATA_START)
    entry = strata_model_entry(body.get("model"))
    if entry:
        cmd += f' -Family "{entry["family"]}" -Model "{entry["model"]}"'
        if entry["context"]:
            cmd += f' -Context "{entry["context"]}"'
    return [cmd, "Das Skript ruft 'strata launch --family ... --model ... --yes --no-tui --access local' auf; "
                 "ein noch fehlendes Modell wird dabei ggf. heruntergeladen."]


def dry_plan(name: str, body: dict | None = None) -> list[str]:
    """The predefined commands an action runs (shown in dry-run mode; nothing is executed)."""
    body = body or {}
    plans = {
        "owui_start": [_ps_cmd(OWUI_START)],
        "owui_stop": [_ps_cmd(OWUI_STOP)],
        "owui_restart": [_ps_cmd(OWUI_STOP), _ps_cmd(OWUI_START)],
        "opencode_start": [_ps_cmd(OC_START)],
        "opencode_stop": [_ps_cmd(OC_STOP)],
        "opencode_restart": [_ps_cmd(OC_STOP), _ps_cmd(OC_START)],
        "opencode_phone_login": ["POST /api/pair auf den laufenden Phone-Server (Basic Auth aus der Passwort-Datei)",
                                 "Dashboard zeigt Einmal-Link + QR-Code (5 Minuten gueltig, einmalig)"],
        "opencode_pc_start": _oc_pc_plan(body),
        "opencode_pc_stop": ["taskkill.exe /PID <eigenes Terminal-Fenster> /T /F"],
        "opencode_desktop_start": _oc_desktop_plan(body),
        "opencode_desktop_stop": ["taskkill.exe /PID <OpenCode.exe> /T (erst normal, dann /F)"],
        "opencode_service_start": [f'"{OC_DESKTOP_CLI}" service start',
                                   "Wartet bis zu ~20 s, bis die Dienstmeldung (service.json) gueltig ist"],
        "searxng_start": [_ps_cmd(SEARX_START)],
        "searxng_stop": [_ps_cmd(SEARX_STOP)],
        "searxng_restart": [_ps_cmd(SEARX_STOP), _ps_cmd(SEARX_START)],
        "strata_start": _strata_start_plan(body),
        "strata_stop": [_ps_cmd(STRATA_STOP)],
        "power_standby": [f"Standby in {STANDBY_DELAY} s (Vorlauf, abbrechbar)",
                          "SetSuspendState(0, 0, 0)"],
        "power_restart": ["shutdown.exe /g /t 30"],
        "power_shutdown": ["shutdown.exe /sg /t 30"],
        "power_cancel": ["shutdown.exe /a"],
    }
    return plans.get(name, [])


# actions that handle DRY_RUN themselves (they report a detailed plan)
DRY_AWARE: set[str] = {"model_start", "backup", "backup_restore", "engine_load", "engine_unload"}


def run_action(name: str, body: dict, client: str) -> dict:
    if not ACTION_LOCK.acquire(blocking=False):
        # Ablehnungen werden mitgeloggt: sonst hinterlaesst ein Klick, der
        # abgelehnt wurde (weil schon eine Aktion laeuft), keine Spur im Log.
        log_action(f"Aktion {name} von {client} abgelehnt: es laeuft bereits eine Aktion")
        return {"ok": False, "message": "Es laeuft bereits eine Aktion. Bitte warten."}
    try:
        log_action(f"Aktion {name} von {client} model={body.get('model') or '-'}{' (DRY-RUN)' if DRY_RUN else ''}")
        if DRY_RUN and name not in DRY_AWARE:
            plan = dry_plan(name, body)
            res = {"ok": True, "dry_run": True, "plan": plan,
                   "message": f"DRY-RUN: Aktion {name} wuerde jetzt ausgefuehrt. Nichts wurde geaendert."
                              + ("".join("\n> " + c for c in plan))}
        else:
            res = ACTIONS[name](body)
    except Exception as e:
        res = {"ok": False, "message": f"Fehler: {e}"}
    finally:
        ACTION_LOCK.release()
    set_last(f"{name}: {res.get('message')}")
    return res




# ---------------------------------------------------------------- backend messages DE -> EN
# Action messages are written in German (as in the action log) and translated on output.
# Regex fragments, applied in order; dynamic parts (model names, codes, PIDs) are kept.
MSG_EN: list[tuple[str, str]] = [
    (r"Es laeuft bereits eine Aktion\. Bitte warten\.", "Another action is running. Please wait."),
    (r"DRY-RUN: Aktion (\S+) wuerde jetzt ausgefuehrt\. Nichts wurde geaendert\.",
     r"DRY-RUN: action \1 would run now. Nothing was changed."),
    (r"DRY-RUN: Speed-Test \((\S+)\) gegen (\S+) \((.*?)\) wuerde jetzt laufen\. Nichts gesendet\.",
     r"DRY-RUN: speed test (\1) against \2 (\3) would run now. Nothing was sent."),
    (r"DRY-RUN: ", "DRY-RUN: "),
    (r"Nur fuer Admin-Geraete\.", "Admin devices only."),
    (r"Quelle ist ausgeschaltet\.", "This source is disabled."),
    (r"Nur direkt am PC \(127\.0\.0\.1\)\.", "Only directly at the PC (127.0.0.1)."),
    (r"Ungueltige Eingabe\.", "Invalid input."),
    (r"Unbekannte Quelle\.", "Unknown source."),
    (r"Ungueltiger Pfad\.", "Invalid path."),
    (r"Pfad muss absolut sein\.", "Path must be absolute."),
    (r"Ordner nicht gefunden: ", "Folder not found: "),
    (r"Passwort-Datei nicht gefunden: (.+) \(erwartet in (.+?)\)\.", r"Password file not found: \1 (expected in \2)."),
    (r"Datei nicht gefunden: ", "File not found: "),
    (r"Port muss eine Zahl zwischen 1 und 65535 sein\.", "Port must be a number between 1 and 65535."),
    (r"Port muss eine Zahl sein\.", "Port must be a number."),
    (r"Port wird von locAIdash selbst benutzt\.", "Port is used by locAIdash itself."),
    (r"Gespeichert\. Sicherung: (.+?)\. Wirksam nach Neustart von locAIdash\.", r"Saved. Backup: \1. Takes effect after restarting locAIdash."),
    (r"Gespeichert\. Sicherung: ", "Saved. Backup: "),
    (r"Unbekannte Aktion\.", "Unknown action."),
    (r"Fehler: ", "Error: "),
    (r"Kein Modell ausgewaehlt\.", "No model selected."),
    (r"Unbekanntes Modell\.", "Unknown model."),
    (r"Gesperrt: Strata laeuft \((.*?)\)\. Basalt und Strata duerfen nicht gleichzeitig ein Modell halten \(16 GB VRAM\)\. Zuerst Strata stoppen\.",
     r"Locked: Strata is running (\1). Basalt and Strata must not hold a model at the same time (16 GB VRAM). Stop Strata first."),
    (r"Gesperrt: Basalt laeuft\. Strata und Basalt duerfen nicht gleichzeitig ein Modell halten \(16 GB VRAM\)\. Zuerst Basalt stoppen\.",
     "Locked: Basalt is running. Strata and Basalt must not hold a model at the same time (16 GB VRAM). Stop Basalt first."),
    (r"Modellauswahl fehlgeschlagen \(Code (-?\d+)\)\.", r"Model selection failed (code \1)."),
    (r"Basalt laeuft bereits mit (.+?)\.", r"Basalt is already running with \1."),
    (r"Unbekannte Stufe fuer das Nachdenken\.", "Unknown thinking level."),
    (r"idle-unload muss aus oder 900, 1800, 3600 oder 7200 sein\.",
     "idle-unload must be off, 900, 1800, 3600 or 7200."),
    (r"Basalt laeuft noch mit (.+?)\. Bitte zuerst stoppen, dann (.+?) starten\.",
     r"Basalt is still running with \1. Please stop it first, then start \2."),
    (r"Basalt laeuft bereits, hat aber kein Modell geladen\. Falls es gerade laedt, bitte warten, sonst zuerst stoppen und dann neu starten\.",
     "Basalt is already running but has no model loaded. If it is still loading, please wait; otherwise stop it first, then start it again."),
    (r"Gesperrt durch Strata\.", "Locked by Strata."),
    (r"Gesperrt: Strata laeuft inzwischen\. Basalt nicht gestartet\.", "Locked: Strata is running now. Basalt was not started."),
    (r"Basalt gestartet, Modell (.+?) geladen \(PID (\d+)\)\.", r"Basalt started, model \1 loaded (PID \2)."),
    (r"Basalt laeuft \(PID (\d+)\), Modell (.+?) wird noch geladen\.", r"Basalt is running (PID \1), model \2 is still loading."),
    (r"Basalt lauscht nach 180 s nicht auf Port (\d+) \(PID (\d+)\)\. Log in (.+?) pruefen\.",
     r"Basalt is not listening on port \1 after 180 s (PID \2). Check the log in \3."),
    (r"Basalt laeuft nicht\.", "Basalt is not running."),
    (r"Basalt gestoppt \(", "Basalt stopped ("),
    (r"PID (\d+): beendet", r"PID \1: terminated"),
    (r"PID (\d+): Fehler", r"PID \1: error"),
    (r"OpenCode Phone und Open WebUI mit neuem Key neu gestartet", "OpenCode Phone and Open WebUI restarted with the new key"),
    (r"OpenCode Phone mit neuem Key neu gestartet", "OpenCode Phone restarted with the new key"),
    (r"OpenCode Phone konnte nicht neu gestartet werden", "OpenCode Phone could not be restarted"),
    (r"Open WebUI mit neuem Key neu gestartet", "Open WebUI restarted with the new key"),
    (r"Open WebUI konnte nicht neu gestartet werden", "Open WebUI could not be restarted"),
    (r"OpenCode Phone und Open WebUI liefen nicht, nichts neu gestartet", "OpenCode Phone and Open WebUI were not running, nothing restarted"),
    # 29.12.: die spezifischen Regeln muessen vor der allgemeinen "Nicht gefunden: "-Regel stehen
    (r"Basalt: (.+?) braucht voraussichtlich etwa (\d+) MiB VRAM, frei sind (\d+) MiB\. "
     r"Vorschlaege zur Config vor dem Start\.",
     r"Basalt: \1 is expected to need about \2 MiB VRAM, \3 MiB free. Config suggestions before the start."),
    (r"Nicht gefunden: (.+?) \(Pfad 'strata_cmd' in config\.json pruefen\)\.",
     r"Not found: \1 (check the 'strata_cmd' path in config.json)."),
    (r"Nicht gefunden: (.+?) \(Pfad 'strata_start' in config\.json pruefen\)\.",
     r"Not found: \1 (check the 'strata_start' path in config.json)."),
    (r"Basalt-Updates sind in der Konfiguration ausgeschaltet \(updates\.basalt\)\.",
     "Basalt updates are switched off in the configuration (updates.basalt)."),
    (r"Die Basalt-Config fuer dieses Modell wurde nicht mehr gefunden\. Es wurde nichts geaendert\.",
     "The Basalt config for this model was no longer found. Nothing was changed."),
    (r"Nicht gefunden: ", "Not found: "),
    (r"Strata laeuft bereits mit (.+?)\. OpenCode Phone und Open WebUI bleiben unveraendert\.",
     r"Strata is already running with \1. OpenCode Phone and Open WebUI stay unchanged."),
    (r"Strata-App gestartet, aber die API hat innerhalb von 12 Minuten nicht mit einem geladenen Modell geantwortet\. "
     r"Modell in der Strata-App laden, dann OpenCode Phone und Open WebUI bei Bedarf selbst neu starten\.",
     "Strata app started, but the API did not answer with a loaded model within 12 minutes. Load a model in the "
     "Strata app, then restart OpenCode Phone and Open WebUI yourself if needed."),
    (r"Strata gestartet, Modell (.+?) geladen", r"Strata started, model \1 loaded"),
    (r"Strata-Stopp fehlgeschlagen \(Code (-?\d+)\)\.", r"Strata stop failed (code \1)."),
    (r"Strata laeuft noch, Modell (.+?) ist weiter geladen\.", r"Strata is still running, model \1 is still loaded."),
    (r"Strata laeuft noch, der Stopp hat nicht gewirkt\.", "Strata is still running, the stop had no effect."),
    (r"Strata gestoppt, Modell (.+?) entladen\.", r"Strata stopped, model \1 unloaded."),
    (r"Strata gestoppt, es war kein Modell geladen\.", "Strata stopped, no model was loaded."),
    (r"Strata: kein geladenes Modell gefunden, nichts zu stoppen\.", "Strata: no loaded model found, nothing to stop."),
    (r"Strata läuft – bitte zuerst beenden, dann aktualisieren\.", "Strata is running - please stop it first, then update."),
    (r"Basalt läuft – bitte zuerst beenden, dann aktualisieren\.", "Basalt is running - please stop it first, then update."),
    (r"Strata-Update abgebrochen \(Code (-?\d+)\)\.", r"Strata update aborted (code \1)."),
    (r"Strata-Update abgeschlossen\.", "Strata update finished."),
    # 29.12. (Basalt-Update, Abschnitt 3): Ablehnung, solange ein Update laeuft; der Schritt
    # wird als eigenes Wort aus dem Status uebersetzt (Download/Installation sind gleich).
    (r"(Basalt|Strata)-Update läuft – bitte zuerst abwarten\.", r"\1 update is running - please wait for it to finish."),
    (r"^Prüfung$", "Check"),
    # 29.12. (Basalt-Update, Abschnitt 1: laden/pruefen/entpacken)
    (r"Der Staging-Ordner existiert nicht\.", "The staging folder does not exist."),
    (r"Der Staging-Ordner ist nicht leer\.", "The staging folder is not empty."),
    (r"GitHub hat mit Code (\d+) geantwortet\.", r"GitHub answered with code \1."),
    (r"Die Versionsangabe der Veroeffentlichung ist ungueltig\.", "The release version is invalid."),
    (r"Keine Windows-Datei \(([^)]+)\) im Release gefunden\.", r"No Windows file (\1) found in the release."),
    (r"Der Release-Eintrag hat keine gueltige SHA-256-Pruefsumme \(digest\)\.", "The release entry has no valid SHA-256 digest."),
    (r"Die Download-URL kommt nicht von github\.com/jesdga95/basalt\.", "The download URL does not come from github.com/jesdga95/basalt."),
    (r"Der Download ist abgebrochen \(zu gross, Netzwerkfehler oder Zeitueberschreitung\)\.", "The download was aborted (too large, network error or timeout)."),
    (r"Dateigroesse passt nicht \((\d+) von (\d+) Byte\)\. Der Download wurde verworfen\.", r"File size does not match (\1 of \2 bytes). The download was discarded."),
    (r"Pruefsumme passt nicht\. Der Download wurde verworfen\.", "Checksum does not match. The download was discarded."),
    (r"Das Archiv hat zu viele Eintraege\.", "The archive has too many entries."),
    (r"Das Archiv ist nach dem Entpacken zu gross\.", "The archive is too large after extraction."),
    (r"Der Eintrag (.+?) im Archiv ist nicht erlaubt\. Es wurde nichts entpackt\.", r"Entry \1 in the archive is not allowed. Nothing was extracted."),
    (r"Die Datei ist kein gueltiges Zip-Archiv\.", "The file is not a valid zip archive."),
    (r"Das Archiv konnte nicht entpackt werden\.", "The archive could not be extracted."),
    (r"Im Archiv wurde kein bin/basalt\.exe gefunden\.", "No bin/basalt.exe found in the archive."),
    (r"Basalt ([\d.]+) heruntergeladen und entpackt\.", r"Basalt \1 downloaded and extracted."),
    (r"Basalt-Update-Download fehlgeschlagen \(([^)]+)\)\.", r"Basalt update download failed (\1)."),
    # 29.12. (Basalt-Update, Abschnitt 2: installieren/pruefen/zuruecknehmen)
    (r"Basalt wurde nicht in basalt_root gefunden \(bin/basalt\.exe fehlt\)\. Es wurde nichts geaendert\.", "Basalt was not found in basalt_root (bin/basalt.exe missing). Nothing was changed."),
    (r"Der neue Basalt-Ordner konnte nicht gelesen werden\. Es wurde nichts geaendert\.", "The new Basalt folder could not be read. Nothing was changed."),
    (r"Im neuen Stand sind keine installierbaren Dateien\. Es wurde nichts geaendert\.", "The new version has no installable files. Nothing was changed."),
    (r"Der freie Speicher konnte nicht gelesen werden\. Es wurde nichts geaendert\.", "The free disk space could not be read. Nothing was changed."),
    (r"Nicht genug Speicher frei \((\d+) MB frei, mindestens (\d+) MB noetig\)\. Es wurde nichts geaendert\.", r"Not enough free space (\1 MB free, at least \2 MB needed). Nothing was changed."),
    (r"uv\.lock hat sich geaendert, aber uv wurde nicht gefunden\. Es wurde nichts geaendert\.", "uv.lock changed, but uv was not found. Nothing was changed."),
    (r"(.+?) ist im Zielordner kein Datei-Update moeglich\. Es wurde nichts geaendert\.", r"\1 cannot be updated as a file in the target folder. Nothing was changed."),
    (r"Die Sicherung konnte nicht angelegt werden\. Es wurde nichts geaendert\.", "The backup could not be created. Nothing was changed."),
    (r"uv sync nach dem Zuruecksetzen schlug fehl\.", "uv sync after the rollback failed."),
    (r"Rueckgaengig gemacht\.", "Rolled back."),
    (r"ACHTUNG: Zuruecksetzen unvollstaendig, bitte Sicherung von Hand zurueckkopieren\.", "WARNING: rollback incomplete, please copy the backup back by hand."),
    (r"Beim Uebernehmen ist ein Fehler aufgetreten \(z\. B\. gesperrte Datei\)\.", "An error occurred while copying (e.g. a locked file)."),
    (r"uv sync ist fehlgeschlagen \(Code (-?\d+)\)\.", r"uv sync failed (code \1)."),
    (r"Nach dem Update hat die Basalt-Version nicht den erwarteten Stand \((.+?) statt (.+?)\)\.", r"After the update, the Basalt version is not the expected one (\1 instead of \2)."),
    (r"basalt\.exe --help endete mit Code (-?\d+)\.", r"basalt.exe --help ended with code \1."),
    (r"Unerwarteter Fehler beim Update \(([^)]+)\)\.", r"Unexpected error during the update (\1)."),
    (r"Basalt-Update-Installation fehlgeschlagen \(([^)]+)\)\.", r"Basalt update installation failed (\1)."),
    (r"Basalt ([\d.]+) installiert\.", r"Basalt \1 installed."),
    # allgemein: Pfad-Angabe der Sicherung (nach den "Gespeichert. Sicherung:"-Eintraegen oben)
    (r"Sicherung: (.+)\.", r"Backup: \1."),
    (r"Unbekannte Strata-Option: (\S+)", r"Unknown Strata option: \1"),
    (r"Nachdenken fuer dieses Modell nicht unterstuetzt: diese Strata-Familie kennt keine Stufe '(.+?)'\.",
     r"Thinking is not supported for this model: this Strata family has no level '\1'."),
    (r"Unbekannte Config-Aenderung: (\S+)", r"Unknown config change: \1"),
    (r"Vision darf nur auf off oder dynamic gesetzt werden\.", "Vision can only be set to off or dynamic."),
    (r"Vision dynamic braucht eine Modelldatei mit Bild-Teil\.", "Vision dynamic needs a model file with an image part."),
    (r"(max-context|max-running) muss eine ganze Zahl sein\.", r"\1 must be a whole number."),
    (r"max-context ausserhalb 1024\.\.262144\.", "max-context outside 1024..262144."),
    (r"Keine urspruenglichen Werte gespeichert\.", "No original values saved."),
    (r"Basalt: urspruengliche Werte wiederhergestellt\. Sie gelten beim naechsten Start\.",
     "Basalt: original values restored. They apply at the next start."),
    (r"max-running ausserhalb 1\.\.16\.", "max-running outside 1..16."),
    (r"Modell-Eintrag in keiner Basalt-Config gefunden\.", "Model entry not found in any Basalt config."),
    (r"Config konnte nicht geschrieben werden \((.+?)\)\.", r"Config could not be written (\1)."),
    (r"Strata-App gestartet\. Das Modell waehlt die Strata-App selbst \(zuletzt: (.+?)\)\.",
     r"Strata app started. The Strata app picks the model itself (last: \1)."),
    (r"Open WebUI laeuft nicht\.", "Open WebUI is not running."),
    (r"Open WebUI gestoppt\.", "Open WebUI stopped."),
    (r"Open WebUI lauscht noch auf Port 3000\.", "Open WebUI is still listening on port 3000."),
    (r"Open WebUI laeuft bereits\.", "Open WebUI is already running."),
    (r"Open WebUI neu gestartet\.", "Open WebUI restarted."),
    (r"Open WebUI gestartet\.", "Open WebUI started."),
    (r"Open WebUI lauscht nach (\d+) s nicht auf Port 3000\.", r"Open WebUI is not listening on port 3000 after \1 s."),
    (r"Open WebUI lauscht nach dem Stopp noch auf Port 3000\.", "Open WebUI is still listening on port 3000 after the stop."),
    (r"Open WebUI-Startskript nicht gefunden \(start-owui\.ps1 im Ordner owui_dir\)\. Vorlage: templates/open-webui/start-owui\.ps1 aus dem locAIdash-Ordner dorthin kopieren \(siehe AGENTS\.md\)\.",
     "Open WebUI start script not found (start-owui.ps1 in the owui_dir folder). Template: copy templates/open-webui/start-owui.ps1 from the locAIdash folder there (see AGENTS.md)."),
    (r"Open WebUI-Stoppskript nicht gefunden \(stop-owui\.ps1 im Ordner owui_dir\)\. Vorlage: templates/open-webui/stop-owui\.ps1 aus dem locAIdash-Ordner dorthin kopieren \(siehe AGENTS\.md\)\.",
     "Open WebUI stop script not found (stop-owui.ps1 in the owui_dir folder). Template: copy templates/open-webui/stop-owui.ps1 from the locAIdash folder there (see AGENTS.md)."),
    (r"Open WebUI-Start abgebrochen: Das Startskript endete nach (\d+) s mit Code (-?\d+)\.",
     r"Open WebUI start aborted: the start script ended after \1 s with code \2."),
    (r"Open WebUI-Start unvollstaendig: Das Startskript endete mit Code 0, aber Port 3000 ist nicht offen\.",
     "Open WebUI start incomplete: the start script ended with code 0, but port 3000 is not open."),
    (r"Open WebUI-Start fehlgeschlagen: (.+)", r"Open WebUI start failed: \1"),
    (r"^\(Log leer\)$", "(log empty)"),
    (r"OpenCode-Phone-Server laeuft bereits\.", "OpenCode Phone server is already running."),
    (r"OpenCode-Phone-Server neu gestartet\.", "OpenCode Phone server restarted."),
    (r"OpenCode-Phone-Server gestartet\.", "OpenCode Phone server started."),
    (r"OpenCode-Phone-Server gestoppt\.", "OpenCode Phone server stopped."),
    (r"OpenCode-Phone-Server laeuft nicht - bitte zuerst starten\.", "The OpenCode Phone server is not running - please start it first."),
    (r"Der Phone-Server lauscht nur auf diesem PC - von einem Phone nicht erreichbar\.", "The phone server only listens on this PC - a phone cannot reach it."),
    (r"Keine LAN-Adresse fuer den Link gefunden \(allowed_hosts pruefen\)\.", "No LAN address found for the link (check allowed_hosts)."),
    (r"Passwort-Datei ist leer oder zu kurz\.", "The password file is empty or too short."),
    (r"Der Phone-Server nimmt das Passwort aus der Datei nicht an\. Bitte OpenCode Phone neu starten\.", "The phone server does not accept the password from the file. Please restart OpenCode Phone."),
    (r"Phone-Server lehnt den Link ab \(Code (-?\d+)\)\.", r"The phone server refused the link (code \1)."),
    (r"Phone-Server antwortet nicht\.", "The phone server did not answer."),
    (r"Anmeldelink bereit - 5 Minuten gueltig, einmalig nutzbar\.", "Login link ready - valid for 5 minutes, single use."),
    (r"Start fehlgeschlagen \(Code (-?\d+)\)\.", r"Start failed (code \1)."),
    (r"Port 4096 lauscht noch \(Code (-?\d+)\)\.", r"Port 4096 is still listening (code \1)."),
    (r"OpenCode-PC \((\w+)\) startet in einem neuen Fenster\.", r"OpenCode PC (\1) is starting in a new window."),
    (r"OpenCode-PC \((\w+)\) startet in einem neuen Fenster \(Projekt: (.+)\)\.",
     r"OpenCode PC (\1) is starting in a new window (project: \2)."),
    (r"Kein Modell laeuft - bitte zuerst ein Modell starten\.", "No model is running - please start a model first."),
    (r"OpenCode-PC-Startskript nicht gefunden: (\S+) \(erwartet in (.+?)\)\. Keine Vorlage vorhanden: das Skript muss im tools_dir liegen\.",
     r"OpenCode PC start script not found: \1 (expected in \2). No template exists: the script must be in tools_dir."),
    (r"OpenCode-PC-Terminal war bereits aus\.", "OpenCode PC terminal was already off."),
    (r"OpenCode-PC-Terminal gestoppt\.", "OpenCode PC terminal stopped."),
    (r"OpenCode-PC-Terminal liess sich nicht schliessen \(PID (\d+)\)\.", r"OpenCode PC terminal could not be closed (PID \1)."),
    (r"OpenCode-Desktop laeuft bereits\.", "OpenCode Desktop is already running."),
    (r"OpenCode-Dienst laeuft bereits\.", "OpenCode service is already running."),
    (r"OpenCode-Dienst gestartet\.", "OpenCode service started."),
    (r"OpenCode-Dienst hat sich nicht gemeldet\.", "OpenCode service did not report in."),
    (r"OpenCode-Desktop startet \(Projekt: (.+)\)\.", r"OpenCode Desktop is starting (project: \1)."),
    (r"OpenCode-Desktop startet\.", "OpenCode Desktop is starting."),
    (r"OpenCode-Desktop gestoppt\.", "OpenCode Desktop stopped."),
    (r"OpenCode-Desktop war bereits aus\.", "OpenCode Desktop was already off."),
    (r"OpenCode-Desktop liess sich nicht stoppen \(PID (\d+)\)\.", r"OpenCode Desktop could not be stopped (PID \1)."),
    (r"SearXNG laeuft nicht\.", "SearXNG is not running."),
    (r"SearXNG laeuft bereits\.", "SearXNG is already running."),
    (r"SearXNG gestartet\.", "SearXNG started."),
    (r"SearXNG gestoppt\.", "SearXNG stopped."),
    (r"SearXNG lauscht noch auf Port 8888\.", "SearXNG is still listening on port 8888."),
    (r"SearXNG neu gestartet\.", "SearXNG restarted."),
    (r"SearXNG antwortet nach 90 s nicht auf Port 8888\.", "SearXNG does not answer on port 8888 after 90 s."),
    (r"Standby in (\d+) Sekunden\. Dashboard schliessen oder 'Abbrechen' tippen\.",
      r"Sleep in \1 seconds. Close the dashboard or tap 'Cancel'."),
    (r"Standby ist bereits geplant\.", "Sleep is already scheduled."),
    (r"Geplanter Standby abgebrochen\.", "Scheduled sleep cancelled."),
    (r"Neustart in 30 Sekunden\. Abbrechen mit 'Abbrechen \(shutdown /a\)'\.", "Restart in 30 seconds. Cancel with 'Cancel (shutdown /a)'."),
    (r"Herunterfahren in 30 Sekunden\. Abbrechen mit 'Abbrechen \(shutdown /a\)'\.", "Shutdown in 30 seconds. Cancel with 'Cancel (shutdown /a)'."),
    (r"Geplanter Neustart/Herunterfahren abgebrochen\.", "Scheduled restart/shutdown cancelled."),
    (r"Nichts abzubrechen\.", "Nothing to cancel."),
    (r"Neustart fehlgeschlagen \(shutdown\.exe\)\.", "Restart failed (shutdown.exe)."),
    (r"Herunterfahren fehlgeschlagen \(shutdown\.exe\)\.", "Shutdown failed (shutdown.exe)."),
    (r"Standby fehlgeschlagen: ", "Sleep failed: "),
    (r": Stopp fehlgeschlagen\. ", ": stop failed. "),
    (r": war bereits aus", ": was already off"),
    (r"WSL: Stopp unvollstaendig \(noch aktiv: (.*?)\)", r"WSL: stop incomplete (still active: \1)"),
    (r"noch aktiv", "still active"),
    (r"unbekannt", "unknown"),
    (r": gestoppt", ": stopped"),
    (r"Das Dashboard bleibt an\.", "The dashboard stays on."),
    (r'Hinweis: Die geplante Aufgabe "(.+?)" startet SearXNG nach einem Standby wieder\.',
     r'Note: the scheduled task "\1" starts SearXNG again after sleep.'),
    (r"(.+?)-Start abgebrochen: Das Startskript endete nach (\d+) s mit Code (-?\d+)\.",
     r"\1 start aborted: the start script ended after \2 s with code \3."),
    (r"(.+?)-Start unvollstaendig: Das Startskript endete mit Code 0, aber Port (\d+) ist nicht offen\.",
     r"\1 start incomplete: the start script ended with code 0, but port \2 is not open."),
    (r"(.+?)-Start fehlgeschlagen: (.+)", r"\1 start failed: \2"),
    (r"^(.+?): Skript nicht gefunden: (\S+) \(erwartet in (.+?)\)\. Vorlage: templates/(\w+)/ aus dem locAIdash-Ordner dorthin kopieren \(siehe AGENTS\.md\)\.",
     r"\1: script not found: \2 (expected in \3). Template: copy templates/\4/ from the locAIdash folder there (see AGENTS.md)."),
    (r"(\S+) lauscht nach (\d+) s nicht auf Port (\d+)\.", r"\1 is not listening on port \3 after \2 s."),
    (r"Basalt läuft außerhalb von locAIdash\. Es wurde nichts beendet\.",
     "Basalt is running outside of locAIdash. Nothing was stopped."),
    (r"Basalt läuft außerhalb von locAIdash weiter\.", "Basalt outside of locAIdash keeps running."),
    (r"Basalt: basalt\.exe nicht gefunden: (.+?)\. basalt_root in config\.json pruefen \(siehe AGENTS\.md\)\.",
     r"Basalt: basalt.exe not found: \1. Check basalt_root in config.json (see AGENTS.md)."),
    (r"Basalt: Hilfsskript basalt-model\.py nicht gefunden: (.+?)\. Es gehoert nicht zu locAIdash und muss im basalt_root liegen \(siehe AGENTS\.md\)\.",
     r"Basalt: helper script basalt-model.py not found: \1. It is not part of locAIdash and must be in basalt_root (see AGENTS.md)."),
    (r"Basalt-Start abgebrochen: basalt\.exe endete nach wenigen Sekunden mit Code (-?\d+)\.",
     r"Basalt start aborted: basalt.exe ended after a few seconds with code \1."),
    (r"Sicherung gestartet \(PID (\d+)\)\. Das kann lange dauern\.", r"Backup started (PID \1). This can take a long time."),
    (r"Eine Sicherung laeuft bereits\.", "A backup is already running."),
    (r"Sicherungsskript nicht konfiguriert oder nicht gefunden\.", "Backup script not configured or not found."),
    (r"Wiederherstellungs-Skript nicht konfiguriert oder nicht gefunden\.", "Restore script not configured or not found."),
    (r"Unbekannter Modus\.", "Unknown mode."),
    (r"Wiederherstellung \((\S+)\) in eigenem Fenster gestartet \(PID (\d+)\)\.", r"Restore (\1) started in its own window (PID \2)."),
    (r"Sicherung fertig: nichts fehlgeschlagen", "Backup finished: nothing failed"),
    (r"Sicherung fertig: (\d+) Fehler", r"Backup finished: \1 errors"),
    (r"Sicherung beendet \(Code (-?\d+)\)", r"Backup ended (code \1)"),
    (r"Sicherungsauswahl ist nicht konfiguriert\.", "Backup selection is not configured."),
    (r"Sicherungsskript hat keine gueltige Liste geliefert\.", "Backup script did not return a valid list."),
    (r"Die Sicherungs-Auswahl ist leer\.", "The backup selection is empty."),
    (r"Ungueltige Sicherungs-Auswahl\.", "Invalid backup selection."),
    (r"Unbekannte Sicherungs-Auswahl\.", "Unknown backup selection."),
    (r"DRY-RUN: Aktion backup", "DRY-RUN: action backup"),
    (r"Zuerst (.+?) stoppen, dann (.+?) starten\. Bitte bestaetigen\.", r"First stop \1, then start \2. Please confirm."),
    (r"Gesperrt: (.+?) haelt ein Modell und kann von hier nicht entladen werden\. Bitte dort beenden\.",
     r"Locked: \1 holds a model and cannot be unloaded from here. Please stop it there."),
    (r"Gesperrt: (.+?) haelt ein Modell\. Zuerst dort entladen\.", r"Locked: \1 holds a model. Unload it there first."),
    (r"(.+?): Entladen wird von diesem Typ nicht unterstuetzt\. Bitte dort selbst beenden\.", r"\1: this type cannot unload models. Please stop it there."),
    (r"(.+?): Laden wird von diesem Typ nicht unterstuetzt\.", r"\1: this type cannot load models."),
    (r"(.+?): kein Modell geladen\.", r"\1: no model loaded."),
    (r"(.+?): Entladen fehlgeschlagen \(HTTP (\d+)\)\.", r"\1: unloading failed (HTTP \2)."),
    (r"(.+?): Laden fehlgeschlagen \(HTTP (\d+)\)\.", r"\1: loading failed (HTTP \2)."),
    (r"(.+?): Modell entladen\.", r"\1: model unloaded."),
    (r"(.+?): Modell (.+?) ist bereits geladen\.", r"\1: model \2 is already loaded."),
    (r"(.+?): Modell (.+?) geladen\.", r"\1: model \2 loaded."),
    (r"(.+?) wuerde Modell (.+?) laden", r"\1 would load model \2"),
    (r"DRY-RUN: (.+?) wuerde entladen\.", r"DRY-RUN: \1 would be unloaded."),
    (r"^(.+?) wuerde entladen$", r"\1 would be unloaded"),
    (r"(.+?) ist nicht erreichbar\.", r"\1 is not reachable."),
    (r"Unbekannte Engine\.", "Unknown engine."),
    (r"Unbekannter Engine-Typ\.", "Unknown engine type."),
    (r"Unbekannter Kachel-Typ\.", "Unknown tile type."),
    (r"Unbekannte Kachel\.", "Unknown tile."),
    (r"Zu viele Kacheln\.", "Too many tiles."),
    (r"Adresse muss http://127\.0\.0\.1:<Port>/Pfad oder http://localhost:<Port>/Pfad sein\.", "Address must be http://127.0.0.1:<port>/path or http://localhost:<port>/path."),
    (r"Port muss 127\.0\.0\.1:<Port>, localhost:<Port> oder nur die Portnummer sein\.", "Port must be 127.0.0.1:<port>, localhost:<port> or just the port number."),
    (r"Ungueltiger Dienstname \(erlaubt: Buchstaben, Ziffern, _ \. -\)\.", "Invalid service name (allowed: letters, digits, _ . -)."),
    (r"Ungueltiger Programmname \(z\. B\. ollama\.exe; erlaubt: Buchstaben, Ziffern, _ \. -\)\.", "Invalid program name (e.g. ollama.exe; allowed: letters, digits, _ . -)."),
    (r"Erwarteter Status muss eine Zahl zwischen 100 und 599 sein\.", "Expected status must be a number between 100 and 599."),
    (r"Warnung: VRAM knapp: belegt (\d+) MiB \+ geschaetzt (\d+) MiB = (\d+) MiB von (\d+) MiB\.",
     r"Warning: VRAM tight: \1 MiB in use + \2 MiB estimated = \3 MiB of \4 MiB."),
    (r"Warnung: (.+?) braucht etwa (\d+) MiB VRAM, die GPU hat (\d+) MiB \(Teile laufen evtl\. im RAM, langsamer\)\.",
     r"Warning: \1 needs about \2 MiB VRAM, the GPU has \3 MiB (parts may run in RAM, slower)."),
    (r"Zu viele Engines\.", "Too many engines."),
    (r"Ungueltiger Name\.", "Invalid name."),
    (r"Adresse muss http://127\.0\.0\.1:<Port> oder http://localhost:<Port> sein\.", "Address must be http://127.0.0.1:<port> or http://localhost:<port>."),
    (r"Diese Adresse ist schon eingetragen\.", "This address is already configured."),
    (r"Basalt wuerde gestartet: Modell (.+?) \((start|switch)\)", r"Basalt would be started: model \1 (\2)"),
    (r"(\w+): Stopp fehlgeschlagen\.", r"\1: stop failed."),
    (r"Chat ist auf diesem Geraet nicht freigegeben\.", "Chat is not enabled on this device."),
    (r"Belegt: erst die laufende Antwort abwarten oder stoppen\.", "Busy: wait for or stop the running answer first."),
    (r"Kein Modell geladen\.", "No model loaded."),
    (r"Leere Nachricht\.", "Empty message."),
    (r"Es gibt keine Antwort fortzusetzen\.", "There is no answer to continue."),
    (r"Es gibt keine Antwort zum Neu-generieren\.", "There is no answer to regenerate."),
    (r"Nichts zusammenzufassen\.", "Nothing to summarize."),
    (r"Nachricht nicht gefunden\.", "Message not found."),
    (r"Zusammenfassung fehlgeschlagen\.", "Summarizing failed."),
    (r"Kein Text zum Merken\.", "No text to remember."),
    (r"Leerer Memory-Text\.", "Empty memory text."),
    (r"Nur der Admin kann Memory speichern\.", "Only the admin can save memory."),
    (r"Frage fehlt\.", "No question given."),
    (r"Websuche nicht verfuegbar: SearXNG antwortet nicht\.", "Web search unavailable: SearXNG is not answering."),
    (r"Websuche braucht das json-Format in SearXNG \(in der SearXNG-Config aktivieren\)\.",
     "Web search needs the json format enabled in SearXNG (activate it in the SearXNG config)."),
    (r"Websuche brachte keine Treffer\.", "Web search returned no results."),
    (r"Alle Suchtreffer waren ausgeschlossen\.", "All search hits were excluded."),
    (r"Spracherkennung ist nicht eingerichtet\.", "Speech recognition is not set up."),
    (r"Aufnahme zu gross\.", "Recording too large."),
    (r"Kein Text verstanden\.", "No speech understood."),
    (r"Umschreiben fehlgeschlagen\.", "Transcription failed."),
    (r"Umschreiben hat zu gedauert\.", "Transcription took too long."),
    (r"Pruefe Frage", "Checking question"),
    (r"Bibliothek durchsucht", "Searching the library"),
    (r"Diesen Titel hat bereits ein anderer Chat\.", "Another chat already uses this title."),
    (r"Suche im Web", "Searching the web"),
    (r"Artikel lesen", "Reading articles"),
    (r"Dokument wird zusammengefasst", "Summarizing the document"),
    (r"Antwort schreiben", "Writing the answer"),
    (r"Dokument-Typ nicht unterstuetzt \(erlaubt: txt, md, docx, pdf\)\.", "Unsupported document type (allowed: txt, md, docx, pdf)."),
    (r"PDF enthaelt keinen Text \(vielleicht ein Scan\)\. Bitte als Foto anhaengen - das Modell kann Bilder lesen\.",
     "The PDF contains no text (maybe a scan). Please attach it as a photo - the model can read images."),
    (r"Dokument zu gross \(max\. 2,5 MB\)\.", "Document too large (max. 2.5 MB)."),
    (r"Dokument konnte nicht gelesen werden\.", "The document could not be read."),
    # Bibliothek/RAG (16.12.): Panelsprache + Upload-Meldungen (die Endpunkte wrappen tr())
    (r"Dokument nicht gefunden\.", "Document not found."),
    (r"Die Bibliothek ist nicht eingerichtet \(config: chat\.rag\)\.", "The library is not set up (config: chat.rag)."),
    (r"Leerer Upload\.", "Empty upload."),
    (r"Datei liess sich nicht speichern\.", "The file could not be saved."),
    # zweite Variante der Typ-Meldung: die Upload-Endpunkte listen die Endungen in
    # RAG_DOC_EXTS-Reihenfolge (pdf zuerst), der kleine Anhang txt zuerst
    (r"Dokument-Typ nicht unterstuetzt \(erlaubt: pdf, txt, md, docx, htm, html, jpg, png, webp, bmp, gif\)\.", "Unsupported document type (allowed: pdf, txt, md, docx, htm, html, jpg, png, webp, bmp, gif)."),
    # Link-Abruf fuer die Bibliothek (Idee 24c, 17.12.)
    (r"Bitte einen Link eingeben\.", "Please enter a link."),
    (r"Nur http- oder https-Links sind erlaubt\.", "Only http or https links are allowed."),
    (r"Interne oder lokale Adressen sind hier blockiert\.", "Internal or local addresses are blocked here."),
    (r"Diese Adresse liess sich nicht erreichen\.", "This address could not be reached."),
    (r"Seite liess sich nicht laden\.", "The page could not be loaded."),
    (r"Seite zu gross \(max\. (\d+) MB\)\.", r"Page too large (max. \1 MB)."),
    # grosses Dokument (Bibliothek): max. {RAG_MAX_UPLOAD_MB} MB ist dynamisch -> Ziffer halten
    (r"Dokument zu gross \(max\. (\d+) MB\)\.", r"Document too large (max. \1 MB)."),
    (r"Nur der Admin kann die Chat-Einstellungen aendern\.", "Only the admin can change the chat settings."),
    (r"Nur der Admin kann Memory aendern\.", "Only the admin can edit memory."),
    (r"Nur der Admin kann Memory loeschen\.", "Only the admin can delete memory."),
    (r"Memory-Eintrag nicht gefunden\.", "Memory entry not found."),
    # Prompt-Sammlung (Autocomplete, 18.12.)
    (r"Leerer Sammlungs-Text\.", "Empty collection text."),
    (r"Nur der Admin kann die Sammlung aendern\.", "Only the admin can edit the collection."),
    (r"Sammlungs-Eintrag nicht gefunden\.", "Collection entry not found."),
    (r"Nur der Admin kann SearXNG starten\.", "Only the admin can start SearXNG."),
    (r"SearXNG-Startskript nicht gefunden\.", "SearXNG start script not found."),
    (r"SearXNG startet im Hintergrund\.", "SearXNG is starting in the background."),
    (r"Ordner liess sich nicht oeffnen\.", "Folder could not be opened."),
    (r"Zuerst ", "First "),
    (r" stoppen, dann ", " stop, then "),
    (r"wuerde gestoppt", "would be stopped"),
    (r"wuerde gestartet", "would be started"),
    (r"Modell", "model"),
    # Modellvergleich (31.12., 2a)
    (r"Notiz gespeichert\.", "Note saved."),
    (r"Notiz ist zu lang \(max\. 200 Zeichen\)\.", "Note is too long (max. 200 characters)."),
    # Eigene Links (31.12., 3a)
    (r"Name muss 1 bis 40 Zeichen lang sein\.", "Name must be 1 to 40 characters long."),
    (r"Link braucht http:// oder https:// mit Host, max\. 500 Zeichen, ohne Leerzeichen und ohne Benutzerdaten\.",
     "Link needs http:// or https:// with a host, max. 500 characters, without spaces and without user data."),
    (r"Maximal 20 Links\.", "Maximum 20 links."),
    (r"Unbekannter Link\.", "Unknown link."),
    (r"Links gespeichert\.", "Links saved."),
    (r"Links konnten nicht gespeichert werden\.", "Links could not be saved."),
    (r"Die Link-Datei ist nicht lesbar\. Es wurde nichts geaendert\.",
     "The links file cannot be read. Nothing was changed."),
]
_MSG_EN_RE = [(re.compile(a), b) for a, b in MSG_EN]


def tr(text: str, lang: str) -> str:
    """Translate a German action message for the UI. German stays unchanged."""
    if lang != "en" or not text:
        return text
    out = []
    for line in str(text).split("\n"):
        for rx, rep in _MSG_EN_RE:
            line = rx.sub(rep, line)
        out.append(line)
    return "\n".join(out)


# 31.12. (3c): "Hilfe zu Meldungen" on the Sources page. Each msg is a fixed part of a message
# that really exists here or in ui/index.html ("…" stands for a value); the explanations only
# state causes and steps the code or the docs show. Rendered client-side with textContent.
MSG_HELP: list[dict] = [
    {"de": {"msg": "Gesperrt: Basalt laeuft.",
            "meaning": "Die Sperre ist an: nur eine Engine darf ein Modell im VRAM halten. Basalt hält gerade eines, deshalb startet Strata nicht.",
            "where": "Knopf „Starten“ auf der Strata-Karte auf der Hauptseite.",
            "what": "Zuerst Basalt stoppen („Stoppen“), dann Strata starten."},
     "en": {"msg": "Locked: Basalt is running.",
            "meaning": "The lock is on: only one engine may hold a model in the VRAM. Basalt holds one right now, so Strata does not start.",
            "where": "The “Start” button on the Strata card on the home page.",
            "what": "Stop Basalt first (“Stop”), then start Strata."}},
    {"de": {"msg": "Basalt laeuft noch mit",
            "meaning": "Basalt läuft schon und hält ein anderes Modell. Ein Wechsel im laufenden Betrieb ist bewusst abgeschaltet.",
            "where": "Start eines Basalt-Modells auf der Hauptseite.",
            "what": "Basalt stoppen („Stoppen“), dann das gewünschte Modell starten."},
     "en": {"msg": "Basalt is still running with",
            "meaning": "Basalt is already running and holds a different model. Switching while it runs is deliberately switched off.",
            "where": "Starting a Basalt model on the home page.",
            "what": "Stop Basalt (“Stop”), then start the model you want."}},
    {"de": {"msg": "Basalt lauscht nach 180 s nicht auf Port",
            "meaning": "basalt.exe wurde gestartet, aber der Port hat sich innerhalb von 180 Sekunden nicht geöffnet.",
            "where": "Start eines Basalt-Modells auf der Hauptseite.",
            "what": "Das Log im Log-Ordner prüfen; der Pfad steht in der Meldung."},
     "en": {"msg": "is not listening on port",
            "meaning": "basalt.exe was started, but the port did not open within 180 seconds.",
            "where": "Starting a Basalt model on the home page.",
            "what": "Check the log in the log folder; the message contains the path."}},
    {"de": {"msg": "Open WebUI-Startskript nicht gefunden",
            "meaning": "Im Open-WebUI-Ordner fehlt das Startskript start-owui.ps1.",
            "where": "Startknopf für Open WebUI.",
            "what": "Vorlage templates/open-webui/start-owui.ps1 aus dem locAIdash-Ordner in den Open-WebUI-Ordner kopieren (siehe AGENTS.md)."},
     "en": {"msg": "Open WebUI start script not found",
            "meaning": "The start script start-owui.ps1 is missing in the Open WebUI folder.",
            "where": "The start button for Open WebUI.",
            "what": "Copy the template templates/open-webui/start-owui.ps1 from the locAIdash folder into the Open WebUI folder (see AGENTS.md)."}},
    {"de": {"msg": "Hilfsskript basalt-model.py nicht gefunden",
            "meaning": "Im Basalt-Ordner fehlt das Hilfsskript basalt-model.py. Es gehört nicht zu locAIdash.",
            "where": "Start eines Basalt-Modells auf der Hauptseite.",
            "what": "basalt-model.py in den Basalt-Ordner (basalt_root) legen; eine neutrale Vorlage liegt in templates/basalt."},
     "en": {"msg": "helper script basalt-model.py not found",
            "meaning": "The helper script basalt-model.py is missing from the Basalt folder. It is not part of locAIdash.",
            "where": "Starting a Basalt model on the home page.",
            "what": "Put basalt-model.py into the Basalt folder (basalt_root); a neutral template is in templates/basalt."}},
    {"de": {"msg": "Warnung: VRAM knapp: belegt",
            "meaning": "Nur eine Warnung, der Start läuft weiter: belegter VRAM plus Schätzung des Modells sind mehr als die GPU hat. Erscheint nur, wenn die Sperre aus ist.",
            "where": "Laden eines Modells, wenn die Sperre (nur eine Engine hält ein Modell) ausgeschaltet ist.",
            "what": "Andere Modelle entladen oder ein kleineres Modell laden; sonst kann es langsam werden."},
     "en": {"msg": "Warning: VRAM tight:",
            "meaning": "Only a warning, the load continues: VRAM in use plus the model estimate exceed the GPU. Shown only when the lock is off.",
            "where": "Loading a model while the lock (only one engine holds a model) is off.",
            "what": "Unload other models or load a smaller one; otherwise it may get slow."}},
    {"de": {"msg": "MiB VRAM, die GPU hat",
            "meaning": "Nur eine Warnung: die Schätzung des Modells ist größer als der gesamte VRAM der GPU. Teile können im RAM laufen, dann wird es langsamer.",
            "where": "Start eines großen Modells, wenn die Sperre an ist.",
            "what": "Ein kleineres Modell oder eine kleinere Quantisierung wählen."},
     "en": {"msg": "MiB VRAM, the GPU has",
            "meaning": "Only a warning: the model estimate is larger than the whole VRAM of the GPU. Parts may run in RAM, then it gets slower.",
            "where": "Starting a large model while the lock is on.",
            "what": "Choose a smaller model or a smaller quantization."}},
    {"de": {"msg": "DRY-RUN: Speed-Test",
            "meaning": "dry_run ist in config.json an: es wird nichts gesendet und nichts gemessen.",
            "where": "Knopf „Speed-Test“ im Tab „Benchmark“.",
            "what": "Für einen echten Test \"dry_run\" in config.json auf false setzen und locAIdash neu starten."},
     "en": {"msg": "DRY-RUN: speed test",
            "meaning": "dry_run is on in config.json: nothing is sent and nothing is measured.",
            "where": "The “Speed test” button on the “Benchmark” tab.",
            "what": "For a real test set \"dry_run\" to false in config.json and restart locAIdash."}},
    {"de": {"msg": "Sicherungsskript nicht konfiguriert oder nicht gefunden.",
            "meaning": "In config.json ist backup.script nicht gesetzt, oder das Skript fehlt.",
            "where": "Knopf „Sicherung starten“.",
            "what": "backup.script in config.json auf das Sicherungsskript setzen."},
     "en": {"msg": "Backup script not configured or not found.",
            "meaning": "backup.script is not set in config.json, or the script is missing.",
            "where": "The “Start backup” button.",
            "what": "Set backup.script in config.json to your backup script."}},
    {"de": {"msg": "bitte zuerst beenden, dann aktualisieren.",
            "meaning": "Die Engine läuft noch; ein Update im laufenden Betrieb ist abgeschaltet.",
            "where": "Update-Knopf für Basalt oder Strata.",
            "what": "Die Engine zuerst stoppen („Stoppen“), dann das Update starten."},
     "en": {"msg": "please stop it first, then update.",
            "meaning": "The engine is still running; updating while it runs is switched off.",
            "where": "The update button for Basalt or Strata.",
            "what": "Stop the engine first (“Stop”), then run the update."}},
    {"de": {"msg": "bitte zuerst abwarten.",
            "meaning": "Es läuft bereits ein Update (zur Zeit immer nur eines); ein zweites Update und Engine-Starts werden abgelehnt.",
            "where": "Jeder Engine-Start oder ein zweites Update, solange ein Update läuft.",
            "what": "Warten, bis das laufende Update fertig ist."},
     "en": {"msg": "please wait for it to finish.",
            "meaning": "An update is already running (always only one at a time); a second update and engine starts are refused.",
            "where": "Any engine start or a second update while an update runs.",
            "what": "Wait until the running update finishes."}},
    {"de": {"msg": "Zu viele Fehlversuche.",
            "meaning": "Es gab zu viele falsche Passworteingaben; die Anmeldung ist für kurze Zeit gesperrt.",
            "where": "Anmeldeseite (Passwort-Eingabe).",
            "what": "Die angezeigten Minuten abwarten und es dann noch einmal versuchen."},
     "en": {"msg": "Too many failed attempts.",
            "meaning": "There were too many wrong password entries; sign-in is locked for a short time.",
            "where": "The sign-in page (password entry).",
            "what": "Wait the minutes shown, then try again."}},
    {"de": {"msg": "Falsches Passwort.",
            "meaning": "Das eingegebene Passwort stimmt nicht mit dem in der Passwort-Datei überein.",
            "where": "Anmeldeseite (Passwort-Eingabe).",
            "what": "Die Passwort-Datei aus password_file in config.json selbst öffnen und die Eingabe prüfen."},
     "en": {"msg": "Wrong password.",
            "meaning": "The entered password does not match the password in the password file.",
            "where": "The sign-in page (password entry).",
            "what": "Open the password file from password_file in config.json yourself and check the entry."}},
    {"de": {"msg": "Nur direkt am PC (127.0.0.1).",
            "meaning": "Diese Aktion ist nur vom PC selbst aus erlaubt, nicht von einem anderen Gerät im Netzwerk.",
            "where": "Zum Beispiel Quellen bearbeiten, Sicherung wiederherstellen oder den Chat-Ordner öffnen.",
            "what": "Die Aktion direkt am PC ausführen."},
     "en": {"msg": "Only directly at the PC (127.0.0.1).",
            "meaning": "This action is only allowed from the PC itself, not from another device on the network.",
            "where": "For example editing sources, restoring a backup or opening the chat folder.",
            "what": "Run the action directly on the PC."}},
    {"de": {"msg": "Der Phone-Server lauscht nur auf diesem PC",
            "meaning": "Der OpenCode-Server lauscht nur auf 127.0.0.1 bzw. ::1; von einem Phone im Netzwerk kann er so nicht erreicht werden.",
            "where": "Knopf „Am Phone anmelden“ (OpenCode-Karte).",
            "what": "Das Startskript in tools_dir prüfen: der Server muss auf einer LAN-Adresse dieses PCs lauschen, nicht nur auf 127.0.0.1."},
     "en": {"msg": "The phone server only listens on this PC",
            "meaning": "The OpenCode server only listens on 127.0.0.1 or ::1; a phone on the network cannot reach it this way.",
            "where": "The “Sign in on phone” button (OpenCode card).",
            "what": "Check the start script in tools_dir: the server must listen on a LAN address of this PC, not only on 127.0.0.1."}},
    {"de": {"msg": "VRAM zu … % belegt (Grenze … %).",
            "meaning": "Der Speicher der Grafikkarte liegt seit einiger Zeit über der Grenze. Solche Warnungen gibt es auch für den Arbeitsspeicher und die GPU-Temperatur.",
            "where": "Warnung oben im Dashboard. Sie verschwindet von selbst, wenn der Wert wieder sinkt.",
            "what": "Ein nicht benötigtes Modell stoppen oder ein kleineres wählen. Die Grenzen stehen in config.json unter alerts."},
     "en": {"msg": "VRAM is … % full (limit … %).",
            "meaning": "The memory of the graphics card has been above its limit for a while. The same kind of warning exists for RAM and GPU temperature.",
            "where": "Warning at the top of the dashboard. It disappears by itself when the value drops again.",
            "what": "Stop a model you do not need or choose a smaller one. The limits are in config.json under alerts."}},
    {"de": {"msg": "…: aus seit …",
            "meaning": "Der Dienst lief und antwortet seit dieser Zeit nicht mehr auf seinem Port. „nicht über locAIdash“ heißt: locAIdash hat ihn kurz davor weder gestartet noch gestoppt.",
            "where": "Liste „Dienste-Ausfälle“ im Tab „Verlauf + Protokoll“. Geprüft wird einmal pro Minute; Strata ist nicht dabei.",
            "what": "War das nicht gewollt: im selben Tab das Protokoll des Dienstes ansehen und ihn dann neu starten."},
     "en": {"msg": "…: off since …",
            "meaning": "The service was running and has not answered on its port since that time. “not via locAIdash” means that locAIdash neither started nor stopped it shortly before.",
            "where": "The “Service outages” list on the “History + Logs” tab. It is checked once a minute; Strata is not included.",
            "what": "If this was not intended: look at the log of the service on the same tab, then start it again."}},
    {"de": {"msg": "Verbindung fehlgeschlagen.",
            "meaning": "Der Browser hat von locAIdash keine brauchbare Antwort bekommen.",
            "where": "Überall im Dashboard, zum Beispiel wenn der PC schläft oder locAIdash gerade neu startet.",
            "what": "Prüfen, ob der PC an ist, locAIdash läuft und das Phone im Heimnetz oder VPN ist. Dann die Seite neu laden."},
     "en": {"msg": "Connection failed.",
            "meaning": "The browser did not get a usable answer from locAIdash.",
            "where": "Anywhere in the dashboard, for example while the PC sleeps or locAIdash restarts.",
            "what": "Check that the PC is on, locAIdash is running and the phone is on the home network or VPN. Then reload the page."}},
]


# ---------------------------------------------------------------- sources (settings page)
# Known source types. Start/stop always use the predefined templates in this file; the settings
# page can only change paths/ports (validated) and which sources are shown in which order.
SOURCE_TYPES = {
    "basalt": {"name": "Basalt", "port": "basalt",
               "fields": {"basalt_root": "dir", "basalt_models_dir": "dir"}},
    "strata": {"name": "Strata", "port": "strata",
               "fields": {"strata_desktop": "file", "strata_instances": "dir", "strata_start": "file"}},
    "owui": {"name": "Open WebUI", "port": "owui", "fields": {"owui_dir": "dir"}},
    "searxng": {"name": "SearXNG", "port": "searxng", "fields": {"tools_dir": "dir"}},
    "opencode": {"name": "OpenCode", "port": "opencode", "fields": {"tools_dir": "dir"}},
}
_SRC_CFG = CFG.get("sources") or {}
def source_ids() -> list[str]:
    return list(SOURCE_TYPES) + [e["id"] for e in ENGINES] + [t["id"] for t in TILES]


SOURCES_STATE = {
    "order": [s for s in (_SRC_CFG.get("order") or []) if s in source_ids()],
    "disabled": {s for s in (_SRC_CFG.get("disabled") or []) if s in source_ids()},
}


def _order_fix() -> None:
    ids = source_ids()
    SOURCES_STATE["order"] = [s for s in SOURCES_STATE["order"] if s in ids] + \
        [s for s in ids if s not in SOURCES_STATE["order"]]
    SOURCES_STATE["disabled"] = {s for s in SOURCES_STATE["disabled"] if s in ids}


_order_fix()
_CFG_WRITE_LOCK = threading.Lock()
ACTION_SOURCE = {"basalt": "basalt", "model": "basalt", "strata": "strata", "owui": "owui",
                 "searxng": "searxng", "opencode": "opencode"}


def action_source(name: str) -> str | None:
    return ACTION_SOURCE.get(name.split("_", 1)[0])


def source_enabled(sid: str | None) -> bool:
    return sid is None or sid not in SOURCES_STATE["disabled"]


def _source_marker(sid: str) -> Path | None:
    """File whose existence means 'installed' (read-only check)."""
    return {"basalt": BASALT_BIN, "strata": STRATA_DESKTOP, "owui": OWUI_START,
            "searxng": SEARX_START, "opencode": OC_START}.get(sid)


def sources_payload(local: bool) -> dict:
    lis = listeners()
    out = []
    tstat = {x["id"]: x for x in tiles_status(only_enabled=False)}
    for sid in SOURCES_STATE["order"]:
        tl = tile_by_id(sid)
        if tl:
            ck = tstat.get(sid) or {}
            item = {"id": sid, "name": tl["name"], "tile": True, "type": tl["type"], "type_name": TILE_TYPES[tl["type"]],
                    "enabled": sid not in SOURCES_STATE["disabled"], "light": ck.get("light", "off"), "ms": ck.get("ms")}
            if local:
                item["fields"] = {"name": tl["name"], "target": tl["target"],
                                  "expect": "" if tl["expect"] is None else str(tl["expect"])}
            out.append(item)
            continue
        e = engine_by_id(sid)
        if e:
            pr = engine_probe(e)
            port = int(_BASE_URL_RE.match(e["base_url"] + "/").group(2))
            item = {"id": sid, "name": e["name"], "custom": True, "type": e["type"],
                    "type_name": ENGINE_TYPES[e["type"]]["name"], "enabled": sid not in SOURCES_STATE["disabled"],
                    "installed": pr["up"], "port": port, "port_up": pr["up"], "loaded": pr["loaded"]}
            if local:
                item["fields"] = {"name": e["name"], "base_url": e["base_url"], "api_key_file": e["api_key_file"]}
            out.append(item)
            continue
        st = SOURCE_TYPES[sid]
        mk = _source_marker(sid)
        port = PORTS[st["port"]]
        item = {"id": sid, "name": st["name"], "enabled": sid not in SOURCES_STATE["disabled"],
                "installed": bool(mk and mk.exists()), "port": port, "port_up": port in lis}
        if sid == "owui" and not item["installed"]:
            item["hint"] = "owui"          # UI: where to get the start script (templates/open-webui/)
        if local:   # paths only for the PC itself
            item["fields"] = {k: str(_P.get(k) or "") for k in st["fields"]}
            item["field_kinds"] = st["fields"]
        out.append(item)
    res = {"sources": out, "local": local, "restart_needed": bool(_SRC_RESTART["needed"]), "exclusive": ENGINE_EXCLUSIVE,
           "ui_hide": list(UI_HIDE)}
    if local:
        res["engine_types"] = [{"type": k, "name": v["name"], "default_port": v["default_port"],
                                "can_load": v["can_load"]} for k, v in ENGINE_TYPES.items()]
        res["suggestions"] = engine_suggestions()
        res["tile_types"] = [{"type": k, "name": v} for k, v in TILE_TYPES.items()]
    return res


def engine_suggestions() -> list[dict]:
    """Auto-detect engines on their default ports (read-only GET requests on 127.0.0.1)."""
    used = {e["base_url"] for e in ENGINES}
    out = []
    for typ, path, port in (("ollama", "/api/tags", 11434), ("lmstudio", "/api/v1/models", 1234)):
        url = f"http://127.0.0.1:{port}"
        if url in used or port == PORT:
            continue
        code, _ = engine_http({"base_url": url, "api_key_file": ""}, "GET", path, timeout=2)
        if code == 200:
            out.append({"type": typ, "name": ENGINE_TYPES[typ]["name"], "base_url": url})
    return out


_NAME_RE = re.compile(r'^[^\x00-\x1f<>"&]{1,40}$')


def validate_engine(body: dict, current_id: str | None = None) -> tuple[dict | None, str | None]:
    name = str(body.get("name") or "").strip()
    url = str(body.get("base_url") or "").strip().rstrip("/")
    if not _NAME_RE.match(name):
        return None, "Ungueltiger Name."
    m = _BASE_URL_RE.match(url + "/")
    if not m:
        return None, "Adresse muss http://127.0.0.1:<Port> oder http://localhost:<Port> sein."
    port, err = validate_port(m.group(2))
    if err:
        return None, err
    if any(_BASE_URL_RE.match(e["base_url"] + "/").group(2) == m.group(2) and e["id"] != current_id for e in ENGINES):
        return None, "Diese Adresse ist schon eingetragen."
    key, err = validate_path(body.get("api_key_file") or "", "file")
    if err:
        return None, err
    return {"name": name, "base_url": url, "api_key_file": key or ""}, None


def validate_tile(typ: str, body: dict) -> tuple[dict | None, str | None]:
    name = str(body.get("name") or "").strip()
    if not _NAME_RE.match(name):
        return None, "Ungueltiger Name."
    tgt, err = tile_target_check(typ, body.get("target"))
    if err:
        return None, err
    exp = str(body.get("expect") if body.get("expect") is not None else "").strip()
    if exp and (typ != "http" or not exp.isdigit() or not 100 <= int(exp) <= 599):
        return None, "Erwarteter Status muss eine Zahl zwischen 100 und 599 sein."
    return {"name": name, "target": tgt, "expect": int(exp) if exp else None}, None


def sources_tile(body: dict) -> dict:
    """Localhost only: add, edit or remove a custom status tile (display only, fixed check types)."""
    op = body.get("op")
    if op == "add":
        typ = body.get("type")
        if typ not in TILE_TYPES:
            return {"ok": False, "message": "Unbekannter Kachel-Typ."}
        if len(TILES) >= TILE_MAX:
            return {"ok": False, "message": "Zu viele Kacheln."}
        v, err = validate_tile(typ, body)
        if err:
            return {"ok": False, "message": err}
        n = 1
        while tile_by_id(f"tile-{n}"):
            n += 1
        new = {"id": f"tile-{n}", "type": typ, **v}
    elif op in ("edit", "delete"):
        cur = tile_by_id(str(body.get("id") or ""))
        if not cur:
            return {"ok": False, "message": "Unbekannte Kachel."}
        if op == "edit":
            v, err = validate_tile(cur["type"], body)
            if err:
                return {"ok": False, "message": err}
            new = {**cur, **v}
    else:
        return {"ok": False, "message": "Ungueltige Eingabe."}

    def clean(t):
        d = {k: t[k] for k in ("id", "type", "name", "target")}
        if t.get("expect"):
            d["expect"] = t["expect"]
        return d

    def mut(d):
        lst = [x for x in (d.get("tiles") or []) if isinstance(x, dict)]
        if op == "add":
            lst.append(clean(new))
        elif op == "edit":
            lst = [clean(new) if x.get("id") == new["id"] else x for x in lst]
        else:
            lst = [x for x in lst if x.get("id") != cur["id"]]
            src = d.get("sources") or {}
            if src:
                src["order"] = [s for s in src.get("order") or [] if s != cur["id"]]
                src["disabled"] = [s for s in src.get("disabled") or [] if s != cur["id"]]
        d["tiles"] = lst
    bak = config_write(mut)
    TILES[:] = _tiles_from_cfg(json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig")))
    _order_fix()
    status_invalidate()
    tid = new["id"] if op != "delete" else cur["id"]
    log_action(f"Kachel {op}: {tid}")
    return {"ok": True, "id": tid, "message": f"Gespeichert. Sicherung: {bak}"}


def sources_exclusive(body: dict, who: str = "") -> dict:
    """Admin (any device): switch the one-engine rule on or off (config.json backup before the write)."""
    global ENGINE_EXCLUSIVE
    v = body.get("exclusive")
    if not isinstance(v, bool):
        return {"ok": False, "message": "Ungueltige Eingabe."}

    def mut(d):
        d["engine_exclusive"] = v
    bak = config_write(mut)
    ENGINE_EXCLUSIVE = v
    status_invalidate()
    suffix = f" von {who}" if who else ""
    log_action(f"Engine-Sperre {'an' if v else 'aus'}{suffix}")
    return {"ok": True, "exclusive": v, "message": f"Gespeichert. Sicherung: {bak}"}


def sources_engine(body: dict) -> dict:
    """Localhost only: add, edit or delete a user-added engine. Fixed types, no commands."""
    op = body.get("op")
    if op == "add":
        typ = body.get("type")
        if typ not in ENGINE_TYPES:
            return {"ok": False, "message": "Unbekannter Engine-Typ."}
        if len(ENGINES) >= ENGINE_MAX:
            return {"ok": False, "message": "Zu viele Engines."}
        v, err = validate_engine(body)
        if err:
            return {"ok": False, "message": err}
        n = 1
        while engine_by_id(f"{typ}-{n}"):
            n += 1
        new = {"id": f"{typ}-{n}", "type": typ, **v}
    elif op in ("edit", "delete"):
        cur = engine_by_id(str(body.get("id") or ""))
        if not cur:
            return {"ok": False, "message": "Unbekannte Engine."}
        if op == "edit":
            v, err = validate_engine(body, cur["id"])
            if err:
                return {"ok": False, "message": err}
            new = {**cur, **v}
    else:
        return {"ok": False, "message": "Ungueltige Eingabe."}

    def mut(d):
        lst = [x for x in (d.get("engines") or []) if isinstance(x, dict)]
        if op == "add":
            lst.append({k: new[k] for k in ("id", "type", "name", "base_url", "api_key_file") if new[k] or k != "api_key_file"})
        elif op == "edit":
            for x in lst:
                if x.get("id") == new["id"]:
                    x.update({k: new[k] for k in ("name", "base_url")})
                    if new["api_key_file"]:
                        x["api_key_file"] = new["api_key_file"]
                    else:
                        x.pop("api_key_file", None)
        else:
            lst = [x for x in lst if x.get("id") != cur["id"]]
            src = d.get("sources") or {}
            if src:
                src["order"] = [s for s in src.get("order") or [] if s != cur["id"]]
                src["disabled"] = [s for s in src.get("disabled") or [] if s != cur["id"]]
        d["engines"] = lst
    bak = config_write(mut)
    ENGINES[:] = _engines_from_cfg(json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig")))
    _order_fix()
    status_invalidate()
    eid = new["id"] if op != "delete" else cur["id"]
    log_action(f"Engine {op}: {eid}")
    return {"ok": True, "id": eid, "message": f"Gespeichert. Sicherung: {bak}"}


_SRC_RESTART = {"needed": False}
_BAD_CHARS = re.compile(r'[\x00-\x1f"<>|*?]')


def validate_path(value: str, kind: str) -> tuple[str | None, str | None]:
    v = str(value or "").strip()
    if not v:
        return "", None          # empty = use the default
    if len(v) > 260 or _BAD_CHARS.search(v):
        return None, "Ungueltiger Pfad."
    if not Path(os.path.expanduser(os.path.expandvars(v))).is_absolute():
        return None, "Pfad muss absolut sein."
    p = _x(v)
    if kind == "dir" and not p.is_dir():
        return None, f"Ordner nicht gefunden: {v}"
    if kind == "file" and not p.is_file():
        return None, f"Datei nicht gefunden: {v}"
    return v, None


def validate_port(value) -> tuple[int | None, str | None]:
    if isinstance(value, bool):
        return None, "Port muss eine Zahl sein."
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return None, "Port muss eine Zahl sein."
    if not 1 <= n <= 65535 or str(value).strip() != str(n):
        return None, "Port muss eine Zahl zwischen 1 und 65535 sein."
    if n == PORT:
        return None, "Port wird von locAIdash selbst benutzt."
    return n, None


def config_write(mutate) -> str:
    """Read config.json, apply mutate(dict), keep a timestamped backup, write it back (pretty JSON)."""
    with _CFG_WRITE_LOCK:
        raw = CONFIG_FILE.read_text(encoding="utf-8-sig")
        data = json.loads(raw)
        mutate(data)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        bak = CONFIG_FILE.with_name(f"{CONFIG_FILE.name}.bak-{stamp}")
        n = 1
        while bak.exists():
            bak = CONFIG_FILE.with_name(f"{CONFIG_FILE.name}.bak-{stamp}-{n}")
            n += 1
        bak.write_text(raw, encoding="utf-8")
        tmp = CONFIG_FILE.with_name(CONFIG_FILE.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, CONFIG_FILE)
    return bak.name


def sources_set_state(body: dict) -> dict:
    """Admin (also from the phone): enable/disable and order. Nothing else."""
    order = body.get("order")
    enabled = body.get("enabled")
    ids = source_ids()
    if not isinstance(order, list) or sorted(map(str, order)) != sorted(ids) or not isinstance(enabled, dict):
        return {"ok": False, "message": "Ungueltige Eingabe."}
    if any(k not in ids or not isinstance(v, bool) for k, v in enabled.items()):
        return {"ok": False, "message": "Ungueltige Eingabe."}
    disabled = sorted(k for k in ids if enabled.get(k) is False)

    def mut(d):
        d["sources"] = {**(d.get("sources") or {}), "order": list(order), "disabled": disabled}
    bak = config_write(mut)
    SOURCES_STATE["order"] = list(order)
    SOURCES_STATE["disabled"] = set(disabled)
    log_action(f"Quellen geaendert: Reihenfolge {order}, aus {disabled}")
    return {"ok": True, "message": f"Gespeichert. Sicherung: {bak}"}


def ui_set_hide(body: dict) -> dict:
    """Admin: which dashboard areas (tabs) are hidden on the home page. Strictly validated against UI_TABS."""
    hide = body.get("hide")
    if not isinstance(hide, list):
        return {"ok": False, "message": "Ungueltige Eingabe."}
    # old tab names (engines/services) map onto the merged "steuerung" tab (19.12.)
    hide = [UI_HIDE_ALIAS.get(h, h) if isinstance(h, str) else h for h in hide]
    if any(h not in UI_TABS for h in hide):
        return {"ok": False, "message": "Ungueltige Eingabe."}
    hide = [t for t in UI_TABS if t in set(hide)]

    def mut(d):
        d["ui"] = {**(d.get("ui") or {}), "hide": hide}
    bak = config_write(mut)
    UI_HIDE[:] = hide
    log_action(f"Bereiche geaendert: ausgeblendet {hide if hide else 'nichts'}")
    return {"ok": True, "message": f"Gespeichert. Sicherung: {bak}"}


def sources_edit(body: dict) -> dict:
    """Localhost only: paths and port of one known source. Strictly validated, no commands."""
    sid = body.get("id")
    if sid not in SOURCE_TYPES:
        return {"ok": False, "message": "Unbekannte Quelle."}
    st = SOURCE_TYPES[sid]
    fields = body.get("fields") or {}
    if not isinstance(fields, dict) or any(k not in st["fields"] and k != "port" for k in fields):
        return {"ok": False, "message": "Ungueltige Eingabe."}
    new_paths, new_port = {}, None
    for k, kind in st["fields"].items():
        if k in fields:
            v, err = validate_path(fields[k], kind)
            if err:
                return {"ok": False, "message": err}
            new_paths[k] = v
    if "port" in fields:
        new_port, err = validate_port(fields["port"])
        if err:
            return {"ok": False, "message": err}

    def mut(d):
        p = d.setdefault("paths", {})
        for k, v in new_paths.items():
            if v:
                p[k] = v
            else:
                p.pop(k, None)
        if new_port is not None:
            d.setdefault("ports", {})[st["port"]] = new_port
    bak = config_write(mut)
    _SRC_RESTART["needed"] = True
    log_action(f"Quelle {sid} bearbeitet: Felder {sorted(new_paths)}{' + Port' if new_port else ''}")
    return {"ok": True, "message": f"Gespeichert. Sicherung: {bak}. Wirksam nach Neustart von locAIdash."}


# ---------------------------------------------------------------- QR code (pure Python, no dependency)
# Minimal QR encoder: byte mode, error correction L/M, versions 1-10, automatic mask choice.
# Written for locAIdash (AGPL-3.0-only); follows the public QR code specification (ISO/IEC 18004).
_QR_EC = {  # version: {level: (ec codewords per block, [(blocks, data codewords per block), ...])}
    1: {"L": (7, [(1, 19)]), "M": (10, [(1, 16)])},
    2: {"L": (10, [(1, 34)]), "M": (16, [(1, 28)])},
    3: {"L": (15, [(1, 55)]), "M": (26, [(1, 44)])},
    4: {"L": (20, [(1, 80)]), "M": (18, [(2, 32)])},
    5: {"L": (26, [(1, 108)]), "M": (24, [(2, 43)])},
    6: {"L": (18, [(2, 68)]), "M": (16, [(4, 27)])},
    7: {"L": (20, [(2, 78)]), "M": (18, [(4, 31)])},
    8: {"L": (24, [(2, 97)]), "M": (22, [(2, 38), (2, 39)])},
    9: {"L": (30, [(2, 116)]), "M": (22, [(3, 36), (2, 37)])},
    10: {"L": (18, [(2, 68), (2, 69)]), "M": (26, [(4, 43), (1, 44)])},
}
_QR_ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34],
             7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50]}
_QR_REMAINDER = {1: 0, 2: 7, 3: 7, 4: 7, 5: 7, 6: 7, 7: 0, 8: 0, 9: 0, 10: 0}

_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_gx = 1
for _gi in range(255):
    _GF_EXP[_gi] = _gx
    _GF_LOG[_gx] = _gi
    _gx <<= 1
    if _gx & 0x100:
        _gx ^= 0x11D
for _gi in range(255, 512):
    _GF_EXP[_gi] = _GF_EXP[_gi - 255]
del _gx, _gi


def _gf_mul(a: int, b: int) -> int:
    return 0 if a == 0 or b == 0 else _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_ec(data: list[int], n: int) -> list[int]:
    gen = [1]
    for i in range(n):
        nxt = [0] * (len(gen) + 1)
        for j, c in enumerate(gen):
            nxt[j] ^= c
            nxt[j + 1] ^= _gf_mul(c, _GF_EXP[i])
        gen = nxt
    rem = [0] * n
    for d in data:
        f = d ^ rem[0]
        rem = rem[1:] + [0]
        for j in range(n):
            rem[j] ^= _gf_mul(gen[j + 1], f)
    return rem


def _bch(value: int, poly: int, bits: int) -> int:
    v = value << bits
    plen = poly.bit_length()
    while v.bit_length() >= plen:
        v ^= poly << (v.bit_length() - plen)
    return (value << bits) | v


def qr_matrix(text: str, level: str = "M") -> list[list[bool]]:
    data = text.encode("utf-8")
    for ver in range(1, 11):
        ec_n, groups = _QR_EC[ver][level]
        cap = sum(b * d for b, d in groups)
        cbits = 8 if ver < 10 else 16
        if 4 + cbits + 8 * len(data) <= cap * 8:
            break
    else:
        raise ValueError("text too long for QR versions 1-10")
    # data bits
    bits: list[int] = []

    def put(v, n):
        bits.extend((v >> (n - 1 - i)) & 1 for i in range(n))
    put(0b0100, 4)
    put(len(data), cbits)
    for byte in data:
        put(byte, 8)
    put(0, min(4, cap * 8 - len(bits)))
    while len(bits) % 8:
        bits.append(0)
    cw = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = [0xEC, 0x11]
    while len(cw) < cap:
        cw.append(pad[(len(cw) - len(bits) // 8) % 2])
    # blocks + interleave
    blocks, ecs, pos = [], [], 0
    for nb, nd in groups:
        for _ in range(nb):
            blk = cw[pos:pos + nd]
            pos += nd
            blocks.append(blk)
            ecs.append(_rs_ec(blk, ec_n))
    final = []
    for i in range(max(len(b) for b in blocks)):
        final.extend(b[i] for b in blocks if i < len(b))
    for i in range(ec_n):
        final.extend(e[i] for e in ecs)
    stream = [(c >> (7 - i)) & 1 for c in final for i in range(8)] + [0] * _QR_REMAINDER[ver]
    # function patterns
    size = ver * 4 + 17
    m = [[False] * size for _ in range(size)]
    fn = [[False] * size for _ in range(size)]

    def setf(r, c, v):
        m[r][c] = v
        fn[r][c] = True
    for (r0, c0) in ((0, 0), (0, size - 7), (size - 7, 0)):
        for r in range(-1, 8):
            for c in range(-1, 8):
                rr, cc = r0 + r, c0 + c
                if 0 <= rr < size and 0 <= cc < size:
                    inside = 0 <= r <= 6 and 0 <= c <= 6
                    v = inside and (r in (0, 6) or c in (0, 6) or (2 <= r <= 4 and 2 <= c <= 4))
                    setf(rr, cc, v)
    for i in range(8, size - 8):
        setf(6, i, i % 2 == 0)
        setf(i, 6, i % 2 == 0)
    al = _QR_ALIGN[ver]
    for r in al:
        for c in al:
            if (r == al[0] and c in (al[0], al[-1])) or (r == al[-1] and c == al[0]):
                continue  # these would overlap the finder patterns
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    setf(r + dr, c + dc, max(abs(dr), abs(dc)) != 1)
    setf(size - 8, 8, True)  # dark module
    # reserve format + version areas
    for i in range(9):
        if not fn[8][i]:
            setf(8, i, False)
        if not fn[i][8]:
            setf(i, 8, False)
    for i in range(8):
        setf(8, size - 1 - i, False)
        setf(size - 1 - i, 8, False)
    if ver >= 7:
        vinfo = _bch(ver, 0x1F25, 12)
        for i in range(18):
            b = bool((vinfo >> i) & 1)
            setf(size - 11 + i % 3, i // 3, b)
            setf(i // 3, size - 11 + i % 3, b)
    # place data (zigzag)
    idx = 0
    c = size - 1
    while c > 0:
        if c == 6:
            c -= 1
        for k in range(size):
            r = size - 1 - k if ((c + 1) // 2) % 2 == 0 else k
            for cc in (c, c - 1):
                if not fn[r][cc]:
                    m[r][cc] = bool(stream[idx]) if idx < len(stream) else False
                    idx += 1
        c -= 2
    masks = [lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0,
             lambda r, c: (r + c) % 3 == 0, lambda r, c: (r // 2 + c // 3) % 2 == 0,
             lambda r, c: (r * c) % 2 + (r * c) % 3 == 0, lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
             lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0]
    ecl = {"L": 1, "M": 0}[level]

    def build(mask):
        g = [row[:] for row in m]
        f = masks[mask]
        for r in range(size):
            for cc in range(size):
                if not fn[r][cc] and f(r, cc):
                    g[r][cc] = not g[r][cc]
        fmt = _bch((ecl << 3) | mask, 0x537, 10) ^ 0x5412
        for i in range(15):
            b = bool((fmt >> i) & 1)
            # around the top-left finder
            if i < 6:
                g[i][8] = b
            elif i < 8:
                g[i + 1][8] = b
            else:
                g[8][14 - i if i > 8 else 7] = b
            # second copy
            if i < 8:
                g[8][size - 1 - i] = b
            else:
                g[size - 15 + i][8] = b
        g[size - 8][8] = True
        return g

    def penalty(g):
        p = 0
        for lines in (g, list(map(list, zip(*g)))):
            for row in lines:
                run, prev = 0, None
                for v in row:
                    if v == prev:
                        run += 1
                    else:
                        if run >= 5:
                            p += run - 2
                        run, prev = 1, v
                if run >= 5:
                    p += run - 2
                s = "".join("1" if v else "0" for v in row)
                p += 40 * (s.count("10111010000") + s.count("00001011101"))
        for r in range(size - 1):
            for cc in range(size - 1):
                if g[r][cc] == g[r + 1][cc] == g[r][cc + 1] == g[r + 1][cc + 1]:
                    p += 3
        dark = sum(v for row in g for v in row)
        p += abs(dark * 20 - size * size * 10) // (size * size) * 10
        return p
    return min((build(k) for k in range(8)), key=penalty)


def qr_svg(text: str, scale: int = 6, border: int = 4) -> str:
    g = qr_matrix(text)
    n = len(g)
    path = "".join(f"M{c + border},{r + border}h1v1h-1z" for r in range(n) for c in range(n) if g[r][c])
    s = n + 2 * border
    return (f'<svg class="qr" viewBox="0 0 {s} {s}" width="{s * scale}" height="{s * scale}" '
            f'shape-rendering="crispEdges" role="img" aria-label="QR"><rect width="{s}" height="{s}" fill="#fff"/>'
            f'<path d="{path}" fill="#000"/></svg>')


# ================================================================ HTML
T = {
    "de": {
        "login_title": "Anmelden", "password": "Passwort", "login_btn": "Anmelden",
        "login_dev": "Dieses Gerät ist gekoppelt und hat einen eigenen Schlüssel. Du brauchst kein Passwort.",
        "login_pw_admin": "Admin-Passwort (nur als Ersatz, optional)",
        "err_pw_admin": "Passwort-Anmeldung ist nur für Admin-Geräte möglich.",
        "err_pw": "Falsches Passwort.", "err_lock": "Zu viele Fehlversuche. Bitte in {s} Minuten erneut versuchen.",
        "err_csrf": "Sitzung abgelaufen, bitte Seite neu laden.",
        "pair_title": "Neues Gerät", "pair_intro": "Dieses Gerät ist noch nicht freigegeben. Neue Geräte werden "
        "einmalig direkt am PC freigegeben.",
        "pair_btn": "Zugang anfragen", "pair_code": "Dein Code", "pair_wait": "Öffne am PC {scheme}://127.0.0.1:{port}/devices, "
        "melde dich an und gib das Gerät mit diesem Code frei. Diese Seite wartet automatisch.",
        "pair_ok": "Freigegeben! Du wirst angemeldet …", "pair_rej": "Anfrage abgelehnt.",
        "pair_exp": "Anfrage abgelaufen. Bitte neu anfragen.", "pair_limit": "Zu viele Anfragen. Bitte später erneut versuchen.",
        "dev_title": "Geräte", "dev_pending": "Wartende Anfragen", "dev_none_p": "Keine wartenden Anfragen.",
        "dev_approved": "Freigegebene Geräte", "dev_none_a": "Noch keine Geräte freigegeben.",
        "dev_approve": "Freigeben", "dev_reject": "Ablehnen", "dev_revoke": "Sperren", "dev_label": "Name (optional)", "dev_role": "Rolle", "role_admin": "Admin",
        "role_family": "Familie", "dev_setrole": "Rolle setzen", "dev_viaqr": "via QR", "dev_chat": "Chat erlauben", "dev_chat_apply": "Übernehmen",
        "only_admin": "Nur für Admin-Geräte.", "set_title": "Quellen", "set_hint": "Gefundene Quellen an- und ausschalten und die Reihenfolge ändern. Pfade und Ports lassen sich nur direkt am PC (127.0.0.1) ändern.",
        "set_found": "gefunden", "set_missing": "nicht gefunden",
        "set_hint_owui": "start-owui.ps1 fehlt im Open-WebUI-Ordner: Vorlage aus templates/open-webui/ kopieren (siehe AGENTS.md)", "set_port_up": "Port {p} offen", "set_port_down": "Port {p} zu",
        "set_on": "anzeigen", "set_up": "nach oben", "set_down": "nach unten", "set_save": "Speichern", "set_edit": "Pfade und Port (nur am PC)",
        "set_local_only": "Pfade und Ports bearbeiten: locAIdash direkt am PC unter 127.0.0.1 öffnen.", "set_restart": "Geänderte Pfade/Ports werden nach einem Neustart von locAIdash aktiv.",
        "set_empty": "leer = Standard", "set_shared": "gemeinsam für SearXNG, OpenCode und Strata-Stopp",
        "set_exp": "Experimentell: Das Hinzufügen weiterer Quellen, KI-Engines (Ollama, llama.cpp/llama-swap, LM Studio, OpenAI-kompatibel) und eigener Status-Kacheln ist noch nicht ausreichend getestet.",
        "set_tile_t": "Status-Kachel hinzufügen (nur am PC, nur Anzeige)", "set_tile": "Status-Kachel", "set_target": "Ziel",
        "set_expect": "Erwarteter HTTP-Status (optional)", "set_tile_hint": "Nur Anzeige: Ampel und Antwortzeit. Kein Neustart, keine Befehle.",
        "tt_http": "HTTP (http://127.0.0.1:<Port>/Pfad)", "tt_tcp": "TCP-Port (127.0.0.1:<Port>)", "tt_service": "Windows-Dienst (Dienstname)", "tt_process": "Programm (z. B. ollama.exe)",
        "set_eng_t": "KI-Engine hinzufügen (nur am PC)", "set_type": "Typ", "set_name": "Name", "set_url": "Adresse (http://127.0.0.1:<Port>)",
        "set_key": "API-Key-Datei (optional, absoluter Pfad)", "set_add": "Hinzufügen", "set_del": "Entfernen", "set_del_c": "Engine „{n}“ entfernen?",
        "set_sugg": "Automatisch gefunden:", "set_take": "Übernehmen", "set_eng_edit": "Name, Adresse, Key-Datei (nur am PC)", "set_engine": "KI-Engine",
        "set_reach": "erreichbar", "set_unreach": "nicht erreichbar", "set_noload": "nur Status, Modell und Geschwindigkeitstest",
        "set_ex_t": "Nur eine Engine hält ein Modell", "set_ex_on": "Sperre an (empfohlen)",
        "set_ex_hint": "Aus: Vor dem Laden wird keine andere Engine gestoppt oder entladen; mehrere Engines können gleichzeitig Modelle halten. Die VRAM-Prüfung warnt dann nur. Nur für Rechner mit genug VRAM. Admins können die Sperre auch auf dem Hauptbildschirm und am Phone umschalten.",
        "set_upd_t": "Update-Prüfung", "set_upd_on": "Prüfen, ob neue Versionen verfügbar sind",
        "set_upd_hint": "Beim Start wird GitHub einmal nach neuen Basalt- und Strata-Versionen gefragt. Kommt kein Ergebnis durch (z. B. kein Netz), erscheint nichts. Die Prüfung läuft im Hintergrund und verändert nichts.",
        "set_upd_basalt": "Basalt-Update anbieten",
        "set_upd_basalt_hint": "Aus: keine Basalt-Update-Prüfung und kein Basalt-Update-Knopf; die installierte Version bleibt sichtbar. Das verbirgt nur die Update-Funktion – es macht locAIdash nicht kompatibel mit der Basalt-Desktop-App.",
        "pair_on_pc": "Du bist am PC? Öffne {scheme}://127.0.0.1:{port}, dort brauchst du keinen Code.",
        "set_ex_off_c": "Sperre wirklich ausschalten? Mehrere Modelle gleichzeitig können den VRAM überlaufen lassen.",
        "set_hide_hint": "Häkchen = Bereich wird auf der Hauptseite ausgeblendet (gilt für alle Geräte, sofort). Die linke Leiste mit Modell, Tempo und AI Full Stop sowie die Meldungen bleiben immer sichtbar.",
        "set_sec_engines": "KI-Engines", "set_sec_services": "Dienste", "set_sec_tiles": "Eigene Kacheln",
        "set_sec_updates": "Updates und Version", "set_sec_view": "Ansicht", "set_tiles_empty": "Noch keine eigenen Kacheln.",
        "set_sec_links": "Eigene Links",
        "set_links_hint": "Diese Links erscheinen auf dem Steuerung-Tab des Dashboards. Geräte der Familie sehen nur Einträge, die für die Familie freigegeben sind. Der Server ruft die Links nie selbst ab.",
        "set_links_empty": "Noch keine eigenen Links.", "set_links_add": "Link anlegen",
        "set_links_family": "Auch für Familie sichtbar", "set_links_edit": "Link bearbeiten",
        "set_links_url": "Adresse (http:// oder https://)", "set_links_del_c": "Link „{n}“ entfernen?",
        "set_sec_help": "Hilfe zu Meldungen",
        "set_help_hint": "Typische Meldungen: Bedeutung, woher sie kommen und was zu tun ist. Die Suche durchsucht alle Einträge direkt im Browser.",
        "set_help_search": "Suchen …", "set_help_empty": "Keine Einträge gefunden.",
        "set_help_meaning": "Bedeutung:", "set_help_where": "Wo:", "set_help_what": "Was tun:",
        "set_hide_steuerung": "Steuerung", "set_hide_chat": "Chat", "set_hide_opencode": "OpenCode", "set_hide_benchmark": "Benchmark",
        "set_hide_history": "Verlauf + Protokoll",
        "qr_title": "Per QR-Code koppeln", "qr_hint": "Mit der Phone-Kamera scannen (Phone im Heimnetz/VPN). Danach erscheint die Anfrage unten und muss hier freigegeben werden.",
        "qr_ttl": "Einmal-Code, gültig noch ca. {m} min. Nach dem Scannen wird ein neuer erzeugt.",
        "qr_nohost": "Für den QR-Code fehlt ein Hostname: pair_host oder allowed_hosts in der Konfiguration setzen.",
        "ca_btn": "Zertifikat herunterladen",
        "ca_missing": "CA-Zertifikat nicht gefunden.",
        "ca_hint": "Einmal auf jedem Gerät als CA-Zertifikat installieren. Die Datei ist öffentlich; der private Schlüssel bleibt auf dem PC. Android: Einstellungen → Sicherheit → Zertifikat installieren → CA-Zertifikat (die genaue Bezeichnung hängt vom Hersteller ab). iPhone: das Profil installieren und danach unter Allgemein → Info → Vertrauensstellungen für Zertifikate das volle Vertrauen aktivieren.",
        "dev_code": "Code", "dev_ip": "IP", "dev_since": "seit", "dev_created": "Freigegeben", "dev_seen": "Zuletzt",
        "dev_hint": "Nur am PC selbst (127.0.0.1) sichtbar. Vergleiche den Code mit dem Code auf dem Gerät.",
        "back": "Zurück zu locAIdash", "refresh": "Aktualisieren", "only_local": "Nur direkt am PC möglich.",
    },
    "en": {
        "login_title": "Sign in", "password": "Password", "login_btn": "Sign in",
        "login_dev": "This device is paired and has its own key. You do not need a password.",
        "login_pw_admin": "Admin password (fallback only, optional)",
        "err_pw_admin": "Password sign-in is only possible for admin devices.",
        "err_pw": "Wrong password.", "err_lock": "Too many failed attempts. Please try again in {s} minutes.",
        "err_csrf": "Session expired, please reload the page.",
        "pair_title": "New device", "pair_intro": "This device is not approved yet. New devices must be approved "
        "once, directly at the PC.",
        "pair_btn": "Request access", "pair_code": "Your code", "pair_wait": "On the PC open {scheme}://127.0.0.1:{port}/devices, "
        "sign in and approve the device with this code. This page waits automatically.",
        "pair_ok": "Approved! Signing you in …", "pair_rej": "Request rejected.",
        "pair_exp": "Request expired. Please request again.", "pair_limit": "Too many requests. Please try again later.",
        "dev_title": "Devices", "dev_pending": "Pending requests", "dev_none_p": "No pending requests.",
        "dev_approved": "Approved devices", "dev_none_a": "No devices approved yet.",
        "dev_approve": "Approve", "dev_reject": "Reject", "dev_revoke": "Revoke", "dev_label": "Name (optional)", "dev_role": "Role", "role_admin": "Admin",
        "role_family": "Family", "dev_setrole": "Set role", "dev_viaqr": "via QR", "dev_chat": "Allow chat", "dev_chat_apply": "Apply",
        "only_admin": "Admin devices only.", "set_title": "Sources", "set_hint": "Turn detected sources on or off and change their order. Paths and ports can only be changed directly at the PC (127.0.0.1).",
        "set_found": "found", "set_missing": "not found",
        "set_hint_owui": "start-owui.ps1 is missing in the Open WebUI folder: copy the template from templates/open-webui/ (see AGENTS.md)", "set_port_up": "port {p} open", "set_port_down": "port {p} closed",
        "set_on": "show", "set_up": "up", "set_down": "down", "set_save": "Save", "set_edit": "Paths and port (PC only)",
        "set_local_only": "To edit paths and ports, open locAIdash directly on the PC at 127.0.0.1.", "set_restart": "Changed paths/ports take effect after restarting locAIdash.",
        "set_empty": "empty = default", "set_shared": "shared by SearXNG, OpenCode and Strata stop",
        "set_exp": "Experimental: adding further sources, AI engines (Ollama, llama.cpp/llama-swap, LM Studio, OpenAI-compatible) and custom status tiles is not yet sufficiently tested.",
        "set_tile_t": "Add status tile (PC only, display only)", "set_tile": "Status tile", "set_target": "Target",
        "set_expect": "Expected HTTP status (optional)", "set_tile_hint": "Display only: traffic light and response time. No restart, no commands.",
        "tt_http": "HTTP (http://127.0.0.1:<port>/path)", "tt_tcp": "TCP port (127.0.0.1:<port>)", "tt_service": "Windows service (service name)", "tt_process": "Process (e.g. ollama.exe)",
        "set_eng_t": "Add AI engine (PC only)", "set_type": "Type", "set_name": "Name", "set_url": "Address (http://127.0.0.1:<port>)",
        "set_key": "API key file (optional, absolute path)", "set_add": "Add", "set_del": "Remove", "set_del_c": "Remove engine “{n}”?",
        "set_sugg": "Detected automatically:", "set_take": "Use", "set_eng_edit": "Name, address, key file (PC only)", "set_engine": "AI engine",
        "set_reach": "reachable", "set_unreach": "not reachable", "set_noload": "status, model and speed test only",
        "set_ex_t": "Only one engine holds a model", "set_ex_on": "Lock on (recommended)",
        "set_ex_hint": "Off: no other engine is stopped or unloaded before a load; several engines can hold models at the same time. The VRAM check then only warns. Only for machines with enough VRAM. Admins can also switch the lock on the home screen and from a phone.",
        "set_upd_t": "Update check", "set_upd_on": "Check whether new versions are available",
        "set_upd_hint": "At start, GitHub is asked once for new Basalt and Strata versions. If no result comes through (e.g. no network), nothing is shown. The check runs in the background and changes nothing.",
        "set_upd_basalt": "Offer Basalt update",
        "set_upd_basalt_hint": "Off: no Basalt update check and no Basalt update button; the installed version stays visible. This only hides the update function – it does not make locAIdash compatible with the Basalt desktop app.",
        "pair_on_pc": "You're on the PC? Open {scheme}://127.0.0.1:{port} — you don't need a code there.",
        "set_ex_off_c": "Really switch the lock off? Several models at once can overflow the VRAM.",
        "set_hide_hint": "Checked = area is hidden on the home page (applies to all devices, immediately). The left rail with model, speed and AI Full Stop, and the messages, always stay visible.",
        "set_sec_engines": "AI engines", "set_sec_services": "Services", "set_sec_tiles": "Custom tiles",
        "set_sec_updates": "Updates and version", "set_sec_view": "View", "set_tiles_empty": "No custom tiles yet.",
        "set_sec_links": "Own links",
        "set_links_hint": "These links appear on the dashboard's Controls tab. Family devices only see entries marked \"for family\". The server never fetches the links itself.",
        "set_links_empty": "No own links yet.", "set_links_add": "Add link",
        "set_links_family": "Also visible to family", "set_links_edit": "Edit link",
        "set_links_url": "Address (http:// or https://)", "set_links_del_c": "Remove link “{n}”?",
        "set_sec_help": "Help for messages",
        "set_help_hint": "Typical messages: what they mean, where they come from and what to do. The search looks through all entries directly in the browser.",
        "set_help_search": "Search …", "set_help_empty": "No entries found.",
        "set_help_meaning": "Meaning:", "set_help_where": "Where:", "set_help_what": "What to do:",
        "set_hide_steuerung": "Controls", "set_hide_chat": "Chat", "set_hide_opencode": "OpenCode", "set_hide_benchmark": "Benchmark",
        "set_hide_history": "History + Logs",
        "qr_title": "Pair with a QR code", "qr_hint": "Scan with the phone camera (phone on your home network/VPN). The request then shows up below and must be approved here.",
        "qr_ttl": "One-time code, valid for about {m} more min. A new one is created after scanning.",
        "qr_nohost": "The QR code needs a host name: set pair_host or allowed_hosts in the config.",
        "ca_btn": "Download certificate",
        "ca_missing": "CA certificate not found.",
        "ca_hint": "Install it once on each device as a CA certificate. The certificate is public; the private key stays on the PC. Android: Settings → Security → install certificate → CA certificate (the exact wording depends on the vendor). iPhone: install the profile, then enable full trust under General → About → Certificate Trust Settings.",
        "dev_code": "Code", "dev_ip": "IP", "dev_since": "since", "dev_created": "Approved", "dev_seen": "Last seen",
        "dev_hint": "Only visible at the PC itself (127.0.0.1). Compare the code with the code shown on the device.",
        "back": "Back to locAIdash", "refresh": "Refresh", "only_local": "Only possible directly at the PC.",
    },
}

# Look of the login, pairing, devices and sources pages (26.12.): same tokens as ui/index.html,
# the theme (colour, shape, font) follows the choice stored by the dashboard (THEME_JS).
BASE_CSS = """@font-face{font-family:"Jost";font-weight:400;font-display:swap;src:url("/fonts/jost-400.woff2") format("woff2")}
@font-face{font-family:"Jost";font-weight:500;font-display:swap;src:url("/fonts/jost-500.woff2") format("woff2")}
:root{--bg:#090b0d;--card:#12161a;--inner:#171d23;--btn:#1f262d;--line:rgba(154,164,173,.14);--line2:rgba(255,255,255,.07);--text:#e6eaee;--muted:#9aa4ad;
--acc:#ff7a3d;--acc-rgb:255,122,61;--amber:#f2662b;--green:#a3b84b;--red-rgb:217,58,91;--r:4px;--ri:4px}
body[data-palette="neon"]{--bg:#030509;--card:#0a0f16;--inner:#0f161f;--btn:#16202b;--line:rgba(0,229,255,.16);--line2:rgba(255,255,255,.09);--text:#e8fbff;--muted:#77879c;
--acc:#00e5ff;--acc-rgb:0,229,255;--amber:#ffc400;--green:#00ff9c;--red-rgb:255,46,99}
body[data-shape="round"]{--r:14px;--ri:10px}
*{box-sizing:border-box;margin:0;padding:0}
html{color-scheme:dark;scrollbar-color:#2c3641 transparent;background:#090b0d}
body{min-height:100vh;background:var(--bg);color:var(--text);font-family:"Jost",system-ui,-apple-system,"Segoe UI",sans-serif;font-size:15px;line-height:1.45}
[hidden]{display:none!important}
.wrap{max-width:420px;margin:0 auto;padding:12vh 16px 24px}
.wide{max-width:900px;margin:8px auto 16px;padding:0 20px 20px;border:1px solid var(--line);border-radius:var(--r);background:var(--card)}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--r);padding:20px;margin-bottom:14px}
.wide .card{border:0;border-top:1px solid var(--line);border-radius:0;background:none;padding:20px 0;margin:0}
.wide .card>:first-child{margin-top:0}
.wide>h1+p{margin-bottom:18px}
h1{font-size:20px;font-weight:500}h2{font-size:16px;font-weight:500;margin-bottom:10px}
p{color:var(--muted);font-size:14px;margin:8px 0}
input,select{border-radius:var(--ri);border:1px solid var(--line2);background:var(--btn);color:var(--text);font:inherit}
input{width:100%;min-height:44px;font-size:16px;padding:0 12px;margin-top:14px}
input[type=checkbox]{accent-color:color-mix(in srgb,var(--acc) 55%,#24323c)}
input::placeholder{color:var(--muted);opacity:.7}
button,.btn{display:inline-flex;align-items:center;justify-content:center;min-height:40px;padding:0 14px;border-radius:var(--ri);border:1px solid var(--line2);
background:var(--btn);color:var(--text);font:inherit;font-size:14px;font-weight:500;text-decoration:none;cursor:pointer}
button:disabled{opacity:.35;cursor:default}
button:hover:not(:disabled),.btn:hover{border-color:rgba(var(--acc-rgb),.35)}
.primary{width:100%;margin-top:14px;border-color:rgba(var(--acc-rgb),.45)}.primary:hover:not(:disabled){background:rgba(var(--acc-rgb),.12)}
.red:hover:not(:disabled),.red:focus-visible{background:rgba(var(--red-rgb),.12);color:#ff8fa0;border-color:rgba(var(--red-rgb),.35)}
.green{border-color:rgba(var(--acc-rgb),.35)}
.err{color:#ff8fa0;margin-top:12px;min-height:1em}.ok{color:var(--green)}
.warn{border:1px solid var(--line);border-left:3px solid var(--amber);border-radius:var(--ri);padding:8px 12px;margin:0 0 20px}
.top{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:16px}
.wide .top{margin:0 0 20px;padding:12px 0;border-bottom:1px solid var(--line)}
.brand{display:inline-flex;align-items:center;gap:10px;font-size:20px;font-weight:500;color:var(--text);text-decoration:none}.brand svg{width:28px;height:28px}
.lang{min-height:34px;padding:0 10px;font-size:13px;background:none;color:var(--muted)}
.code{font-family:ui-monospace,Consolas,monospace;font-size:42px;font-weight:500;letter-spacing:.2em;color:var(--acc);text-align:center;margin:12px 0}
.row{display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:12px 0;border-top:1px solid var(--line2)}
.row:first-of-type{border-top:0}.row .grow{flex:1;min-width:180px}.row small{display:block;color:var(--muted);font-size:12.5px}
.row input:not([type=checkbox]){margin:0;min-height:40px;width:180px;font-size:14px}.row form{display:inline-flex;align-items:center;gap:8px;flex-wrap:wrap}
.row select{min-height:40px;padding:0 10px;font-size:14px}
.row label{display:inline-flex;align-items:center;gap:8px;font-size:14px;color:var(--muted)}
.role{font-size:12px;color:var(--muted);border:1px solid var(--line);border-radius:999px;padding:1px 8px;margin-left:8px}
.qrwrap{display:flex;gap:16px;align-items:center;flex-wrap:wrap}.qrwrap svg{border-radius:var(--ri);flex:none;max-width:100%;height:auto}
.qrwrap div{flex:1;min-width:220px}
.chk{display:inline-flex;align-items:center;gap:8px;font-size:14px;color:var(--text)}
.chk input,.row label input,.row input[type=checkbox]{width:16px;height:16px;min-height:0;margin:0;flex:none}
@media (min-width:1100px){body[data-width="wide"] .wide{max-width:1300px}body[data-width="full"] .wide{max-width:none;margin:8px 14px 16px}}
@media (max-width:600px){.wide{margin:8px;padding:0 14px 14px}.row .grow{min-width:100%}.row .mono+.grow{min-width:0}}
#hidebox{display:flex;flex-wrap:wrap;gap:8px 20px}
.edit{display:flex;flex-wrap:wrap;gap:10px;align-items:flex-end;padding:4px 0 14px;width:100%}.edit small{width:100%;color:var(--muted);font-size:12.5px}
.edit label{display:flex;flex-direction:column;font-size:12.5px;color:var(--muted);flex:1;min-width:200px}
.edit input,.edit select{margin-top:4px;min-height:40px;font-size:14px;padding:0 10px}
.fold>summary{display:inline-flex;align-items:center;gap:6px;padding:0 0 12px;font-size:13px;color:var(--muted);cursor:pointer;list-style:none}
.fold>summary::-webkit-details-marker{display:none}.fold>summary:hover{color:var(--text)}
.fold>summary::before{content:"\\25B8";transition:transform .15s}.fold[open]>summary::before{transform:rotate(90deg)}
details.sec{border:0;border-top:1px solid var(--line);border-radius:0;background:none;padding:0;margin:0}
details.sec>summary{display:flex;align-items:center;gap:8px;min-height:44px;cursor:pointer;list-style:none}
details.sec>summary::-webkit-details-marker{display:none}
details.sec>summary::before{content:"\\25B8";transition:transform .15s;color:var(--muted)}
details.sec[open]>summary::before{transform:rotate(90deg)}
details.sec>summary:hover::before{color:var(--text)}
details.sec>summary h2{margin:0}
details.sec[open]{padding-bottom:14px}
details.sec>h2,#addcard h2{font-size:14px;color:var(--muted);margin:18px 0 8px}
#version-info{margin-top:18px}
.savebar{position:sticky;bottom:0;z-index:5;background:var(--card);margin-top:16px}
.savebar #msg{margin-top:0;min-height:0}
.savebar #msg:not(:empty){border-top:1px solid var(--line);padding:12px 0}
code{font-family:ui-monospace,Consolas,monospace;font-size:13px;word-break:break-all}
#version-info p{font-size:13px;margin:0}#version-info strong{font-weight:400}
.mono{font-family:ui-monospace,Consolas,monospace;font-weight:500;color:var(--acc);letter-spacing:.12em;font-size:20px}
a{color:var(--acc)}button:focus-visible,select:focus-visible,input:focus-visible,a:focus-visible,summary:focus-visible{outline:2px solid rgba(var(--acc-rgb),.45);outline-offset:2px}"""

# colour, shape and font as chosen in the dashboard's gear menu (this browser's localStorage)
THEME_JS = """(function(){try{var g=function(k){return localStorage.getItem(k)},b=document.body,
F={system:'system-ui,sans-serif',roboto:'Roboto,system-ui,sans-serif',segoe:'"Segoe UI",system-ui,sans-serif',arial:'Arial,sans-serif',georgia:'Georgia,serif',
cambria:'Cambria,Georgia,serif',consolas:'Consolas,"Lucida Console",monospace',trebuchet:'"Trebuchet MS",sans-serif',verdana:'Verdana,sans-serif',calibri:'Calibri,sans-serif'};
b.dataset.palette=g('aib_pal')==='neon'?'neon':'ember';b.dataset.shape=g('aib_shape')==='round'?'round':'sharp';
var f=F[g('aib_font')];if(f)b.style.fontFamily=f;
var w=g('aib_width');b.dataset.width=w==='wide'||w==='full'?w:'normal';
var S=function(){var z=Math.round(+g('aib_zoom')||100);
document.documentElement.style.zoom=Math.min(Math.max(z,70),200,Math.max(100,Math.floor(window.innerWidth/33)*10))/100;};
S();window.addEventListener('resize',S);}catch(e){}})();"""

LOGO_SVG = ('<svg viewBox="0 0 34 34" aria-hidden="true" fill="none" stroke="var(--acc)" stroke-width="2" stroke-linecap="round">'
            '<circle cx="17" cy="17" r="15" stroke-dasharray="70 100" transform="rotate(-90 17 17)"/>'
            '<circle cx="17" cy="17" r="9" stroke-dasharray="40 100" transform="rotate(-90 17 17)"/></svg>')

LANG_JS = """document.querySelectorAll('[data-lang]').forEach(function(b){b.addEventListener('click',function(){
var l=b.getAttribute('data-lang');try{localStorage.setItem('aib_lang',l)}catch(e){}
document.cookie='aib_lang='+l+'; Path=/; Max-Age=31536000; SameSite=Strict';location.reload();});});"""


def page_shell(lang: str, title: str, body: str, nonce: str, script: str = "", wide: bool = False) -> str:
    other = "en" if lang == "de" else "de"
    brand = (f'<a class="brand" href="/">{LOGO_SVG}locAIdash</a>' if wide else f'<span class="brand">{LOGO_SVG}locAIdash</span>')
    return (f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="no-referrer">'
            f'<title>locAIdash · {htmlmod.escape(title)}</title>{PWA_HEAD}<style>{BASE_CSS}</style></head><body><script nonce="{nonce}">{THEME_JS}</script>'
            f'<div class="wrap{" wide" if wide else ""}"><div class="top">{brand}'
            f'<button class="lang" type="button" data-lang="{other}">{"English" if other == "en" else "Deutsch"}</button></div>{body}</div>'
            f'<script nonce="{nonce}">{LANG_JS}{script}</script></body></html>')


def login_mode(ctx: dict) -> str:
    """local = the PC itself (password); admin / family = paired device (own key; password only as admin fallback)."""
    if ctx["local"] or ctx.get("device") is None:
        return "local"
    return "admin" if device_role(ctx["device"]) == "admin" else "family"


def ca_cert_bytes() -> bytes | None:
    """Return the public CA certificate bytes, or None if missing or not a certificate.

    The path is fixed (tls.ca / data/tls/locaidash-ca.crt). The private key is never returned,
    even if the config points at it by mistake.
    """
    try:
        path = TLS_CA.resolve()
    except OSError:
        return None
    try:
        if path == TLS_KEY.resolve():
            return None
    except OSError:
        pass
    if path.suffix.lower() == ".key":
        return None
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if not data or b"BEGIN CERTIFICATE" not in data or b"PRIVATE KEY" in data:
        return None
    return data


def ca_download_card(lang: str) -> str:
    t = T[lang]
    return (f'<div class="card"><p>{t["ca_hint"]}</p>'
            f'<a class="btn" href="/ca.crt">{t["ca_btn"]}</a></div>')


def login_page(lang: str, nonce: str, lcsrf: str, err: str = "", mode: str = "local") -> str:
    t = T[lang]
    if mode == "local":
        field = (f'<input type="password" name="password" placeholder="{t["password"]}" '
                 f'autocomplete="current-password" autofocus required>')
    else:
        field = f'<p>{t["login_dev"]}</p>'
        if mode == "admin":
            field += (f'<input type="password" name="password" placeholder="{t["login_pw_admin"]}" '
                      f'autocomplete="current-password">')
    body = (f'<form class="card" method="post" action="/login"><h1>{t["login_title"]}</h1>'
            f'<input type="hidden" name="lcsrf" value="{lcsrf}">{field}'
            f'<button class="primary" type="submit">{t["login_btn"]}</button><div class="err">{htmlmod.escape(err)}</div></form>')
    return page_shell(lang, t["login_title"], body, nonce)


def pair_page(lang: str, nonce: str, lcsrf: str, own_lan: bool = False) -> str:
    t = T[lang]
    # scheme is only http/https, port is an int from the config
    hint = (f'<p class="ok">{t["pair_on_pc"].format(scheme=SCHEME, port=PORT)}</p>' if own_lan else "")
    body = (f'<div class="card"><h1>{t["pair_title"]}</h1>{hint}<p>{t["pair_intro"]}</p>'
            f'<div id="step1"><button class="primary" id="req" type="button">{t["pair_btn"]}</button></div>'
            f'<div id="step2" hidden><h2 style="margin-top:16px">{t["pair_code"]}</h2><div class="code" id="code">------</div>'
            f'<p>{t["pair_wait"].format(port=PORT, scheme=SCHEME)}</p></div><div class="err" id="msg"></div></div>'
            f'{ca_download_card(lang)}')
    msgs = json.dumps({k: t[k] for k in ("pair_ok", "pair_rej", "pair_exp", "pair_limit")}, ensure_ascii=False)
    script = ("var M=" + msgs.replace("</", "<\\/") + ",LC=" + json.dumps(lcsrf) + ",timer=null;"
              "function show(c){document.getElementById('step1').hidden=true;document.getElementById('step2').hidden=false;"
              "document.getElementById('code').textContent=c;if(!timer)timer=setInterval(poll,3000);}"
              "function msg(t,ok){var m=document.getElementById('msg');m.textContent=t;m.className=ok?'ok':'err';}"
              "async function poll(){try{var r=await fetch('/pair/status',{cache:'no-store'});var j=await r.json();"
              "if(j.status==='pending'){show(j.code);}else if(j.status==='approved'){clearInterval(timer);msg(M.pair_ok,true);"
              "setTimeout(function(){location.href='/login'},800);}else if(j.status==='rejected'){clearInterval(timer);timer=null;"
              "msg(M.pair_rej);document.getElementById('step1').hidden=false;}else if(j.status==='expired'&&timer){clearInterval(timer);"
              "timer=null;msg(M.pair_exp);document.getElementById('step1').hidden=false;}}catch(e){}}"
              "document.getElementById('req').addEventListener('click',async function(){msg('');"
              "var r=await fetch('/pair/request',{method:'POST',headers:{'X-Login-CSRF':LC}});"
              "if(r.status===429){msg(M.pair_limit);return;}var j=await r.json();if(j.code)show(j.code);});poll();")
    return page_shell(lang, t["pair_title"], body, nonce, script)


def devices_page(lang: str, nonce: str, csrf: str) -> str:
    t = T[lang]
    e = htmlmod.escape
    with _DEV_LOCK:
        pair_cleanup()
        pend = [(k, dict(v)) for k, v in PENDING.items() if v["status"] == "pending"]
        devs = devices_load()["devices"]
    now = time.time()

    def role_sel(cur: str) -> str:
        opts = "".join(f'<option value="{r}"{" selected" if r == cur else ""}>{t["role_" + r]}</option>' for r in ROLES)
        return f'<select name="role" aria-label="{t["dev_role"]}">{opts}</select>'

    def chat_form(d: dict) -> str:
        # chat permission per family device (default off); admin devices always have chat
        if device_role(d) == "admin":
            return ""
        # no inline JS (CSP: script-src nonce only, no unsafe-inline) -> explicit submit button
        return (f'<form method="post" action="/devices/chat"><input type="hidden" name="csrf" value="{csrf}">'
                f'<input type="hidden" name="id" value="{e(d.get("id", ""))}">'
                f'<label><input type="checkbox" name="chat" value="1"{" checked" if d.get("chat") else ""}> {t["dev_chat"]}</label>'
                f'<button type="submit">{t["dev_chat_apply"]}</button></form>')

    rows_p = "".join(
        f'<div class="row"><span class="mono">{e(p["code"])}</span><div class="grow">{e(p["label"])}'
        f'{"<span class=role>" + t["dev_viaqr"] + "</span>" if p.get("via") else ""}'
        f'<small>{t["dev_ip"]} {e(p["ip"])} · {t["dev_since"]} {int((now - p["created"]) // 60)} min</small></div>'
        f'<form method="post" action="/devices/approve"><input type="hidden" name="csrf" value="{csrf}">'
        f'<input type="hidden" name="id" value="{e(k)}"><input name="label" maxlength="60" placeholder="{t["dev_label"]}">'
        f'{role_sel("admin")}<button class="green" type="submit">{t["dev_approve"]}</button></form>'
        f'<form method="post" action="/devices/reject"><input type="hidden" name="csrf" value="{csrf}">'
        f'<input type="hidden" name="id" value="{e(k)}"><button class="red" type="submit">{t["dev_reject"]}</button></form></div>'
        for k, p in pend) or f'<p>{t["dev_none_p"]}</p>'
    rows_a = "".join(
        f'<div class="row"><div class="grow">{e(d.get("label", ""))}<span class="role">{t["role_" + device_role(d)]}</span><small>{t["dev_created"]}: {e(d.get("created", ""))} · '
        f'{t["dev_seen"]}: {e(d.get("last_seen") or "-")} · {t["dev_ip"]} {e(d.get("last_ip") or "-")}</small></div>'
        f'<form method="post" action="/devices/role"><input type="hidden" name="csrf" value="{csrf}">'
        f'<input type="hidden" name="id" value="{e(d.get("id", ""))}">{role_sel(device_role(d))}'
        f'<button type="submit">{t["dev_setrole"]}</button></form>'
        f'{chat_form(d)}'
        f'<form method="post" action="/devices/revoke"><input type="hidden" name="csrf" value="{csrf}">'
        f'<input type="hidden" name="id" value="{e(d.get("id", ""))}"><button class="red" type="submit">{t["dev_revoke"]}</button></form></div>'
        for d in devs) or f'<p>{t["dev_none_a"]}</p>'
    host = pair_host()
    if host:
        tok, left = invite_current()
        url = f"{SCHEME}://{host}:{PORT}/pair?invite={tok}"
        qr_card = (f'<div class="card qrcard"><h2>{t["qr_title"]}</h2><div class="qrwrap">{qr_svg(url, 5)}<div>'
                   f'<p>{t["qr_hint"]}</p><p class="mono" style="font-size:12px;letter-spacing:0;word-break:break-all">{e(url)}</p>'
                   f'<p>{t["qr_ttl"].format(m=max(1, left // 60))}</p></div></div></div>')
    else:
        qr_card = f'<div class="card"><h2>{t["qr_title"]}</h2><p>{t["qr_nohost"]}</p></div>'
    body = (f'<h1 style="margin-bottom:6px">{t["dev_title"]}</h1><p>{t["dev_hint"]}</p>{qr_card}'
            f'{ca_download_card(lang)}'
            f'<div class="card"><h2>{t["dev_pending"]}</h2>{rows_p}</div>'
            f'<div class="card"><h2>{t["dev_approved"]}</h2>{rows_a}</div>'
            f'<a class="btn" href="/">{t["back"]}</a> <a class="btn" href="/devices">{t["refresh"]}</a>')
    script = ("var n=" + str(len(pend)) + ";setInterval(async function(){if(document.activeElement&&"
              "document.activeElement.tagName==='INPUT')return;try{var r=await fetch('/api/pending-count',{cache:'no-store'});"
              "var j=await r.json();if(j.count!==n)location.reload();}catch(e){}},4000);")
    return page_shell(lang, t["dev_title"], body, nonce, script, wide=True)


def git_version_info() -> dict[str, str]:
    """Read the repository version and commit without showing Git errors."""
    def git_text(args: list[str]) -> str:
        try:
            p = subprocess.run(
                ["git", *args], cwd=APP_DIR, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=5,
                creationflags=NO_WINDOW if os.name == "nt" else 0)
        except (OSError, subprocess.SubprocessError):
            return ""
        return p.stdout.strip() if p.returncode == 0 else ""

    return {
        "version": git_text(["describe", "--tags", "--always", "--dirty"]),
        "commit": git_text(["rev-parse", "HEAD"]),
    }


def settings_page(lang: str, nonce: str, csrf: str, local: bool) -> str:
    t = T[lang]
    info = git_version_info()
    unknown = "unbekannt" if lang == "de" else "unknown"
    version = htmlmod.escape(info["version"] or unknown)
    commit = htmlmod.escape(info["commit"] or unknown)
    keys = ("set_found", "set_missing", "set_hint_owui", "set_port_up", "set_port_down", "set_on", "set_up", "set_down",
            "set_save", "set_edit", "set_restart", "set_empty", "set_shared", "set_type", "set_name", "set_url",
            "set_key", "set_add", "set_del", "set_del_c", "set_sugg", "set_take", "set_eng_edit", "set_engine",
            "set_reach", "set_unreach", "set_noload", "set_ex_off_c", "set_tile", "set_target", "set_expect",
            "set_hide_hint", "set_hide_steuerung",
            "set_hide_chat", "set_hide_opencode", "set_hide_benchmark", "set_hide_history", "tt_http", "tt_tcp", "tt_service", "tt_process",
            "set_sec_links", "set_links_hint", "set_links_empty", "set_links_add", "set_links_family",
            "set_links_edit", "set_links_url", "set_links_del_c",
            "set_sec_help", "set_help_hint", "set_help_search", "set_help_empty",
            "set_help_meaning", "set_help_where", "set_help_what")
    msgs = json.dumps({k: t[k] for k in keys}, ensure_ascii=False).replace("</", "<\\/")
    # 31.12. (3c): help entries for the current language, escaped like msgs.
    help_json = json.dumps([{k: e[lang][k] for k in ("msg", "meaning", "where", "what")}
                            for e in MSG_HELP], ensure_ascii=False).replace("</", "<\\/")
    # 29.12.: the page is grouped into collapsible sections (state per section in
    # localStorage "aib_src_sec"); the message bar stays visible at the bottom while scrolling.
    # Checkboxes and arrows save at once, only the forms with typed values have a save button.
    body = (f'<h1 style="margin-bottom:6px">{t["set_title"]}</h1><p>{t["set_hint"]}</p>'
            f'<p id="exp" class="warn">{t["set_exp"]}</p>'
            + (f'<p>{t["set_local_only"]}</p>' if not local else '')
            + f'<details class="sec" id="sec-engines" open><summary><h2>{t["set_sec_engines"]}</h2></summary>'
            + f'<div id="list-engines"></div>'
            + f'<h2>{t["set_ex_t"]}</h2><label class="chk"><input type="checkbox" id="excl">'
            + f' {t["set_ex_on"]}</label><p>{t["set_ex_hint"]}</p>'
            + (f'<div id="addcard"><h2>{t["set_eng_t"]}</h2><div id="sugg"></div>'
               f'<form class="edit" id="addf"></form></div>' if local else '')
            + '</details>'
            + f'<details class="sec" id="sec-services"><summary><h2>{t["set_sec_services"]}</h2></summary>'
            + f'<div id="list-services"></div></details>'
            + f'<details class="sec" id="sec-tiles"><summary><h2>{t["set_sec_tiles"]}</h2></summary>'
            + f'<div id="list-tiles"></div><p id="tiles-empty" hidden>{t["set_tiles_empty"]}</p>'
            + (f'<h2>{t["set_tile_t"]}</h2><p>{t["set_tile_hint"]}</p>'
               f'<form class="edit" id="tilef"></form>' if local else '')
            + '</details>'
            + f'<details class="sec" id="sec-links"><summary><h2>{t["set_sec_links"]}</h2></summary>'
            + f'<p>{t["set_links_hint"]}</p><div id="list-links"></div>'
            + f'<p id="links-empty" hidden>{t["set_links_empty"]}</p>'
            + f'<h2>{t["set_links_add"]}</h2><form class="edit" id="linkf"></form></details>'
            + f'<details class="sec" id="sec-updates"><summary><h2>{t["set_sec_updates"]}</h2></summary>'
            + f'<h2>{t["set_upd_t"]}</h2><label class="chk"><input type="checkbox" id="updChk">'
            + f' {t["set_upd_on"]}</label><p>{t["set_upd_hint"]}</p>'
            + f'<label class="chk"><input type="checkbox" id="updBasaltChk">'
            + f' {t["set_upd_basalt"]}</label><p>{t["set_upd_basalt_hint"]}</p>'
            + f'<div id="version-info"><p><strong>Version (Git):</strong> <code>{version}</code><br>'
            + f'<strong>Commit:</strong> <code>{commit}</code></p></div></details>'
            + f'<details class="sec" id="sec-view"><summary><h2>{t["set_sec_view"]}</h2></summary>'
            + f'<p>{t["set_hide_hint"]}</p><div id="hidebox"></div></details>'
            + f'<details class="sec" id="sec-help"><summary><h2>{t["set_sec_help"]}</h2></summary>'
            + f'<p>{t["set_help_hint"]}</p>'
            + f'<input id="help-q" type="search" placeholder="{t["set_help_search"]}" aria-label="{t["set_help_search"]}" maxlength="60">'
            + f'<div id="list-help"></div><p id="help-empty" hidden>{t["set_help_empty"]}</p></details>'
            + f'<div class="savebar"><div class="err" id="msg" role="status"></div></div>'
            + f'<a class="btn" href="/">{t["back"]}</a>')
    script = ("var M=" + msgs + ",CS=" + json.dumps(csrf) + ",D=null;"
              "function el(tag,cls,txt){var e=document.createElement(tag);if(cls)e.className=cls;if(txt!=null)e.textContent=txt;return e;}"
              "function fm(s,o){for(var k in o)s=s.replace('{'+k+'}',o[k]);return s;}"
              "function srcGroup(s){return s.tile?'tiles':(s.custom||s.id==='basalt'||s.id==='strata')?'engines':'services';}"
              "function srcMove(list,i,dir){var g=srcGroup(list[i]),j=-1,k;for(k=0;k<list.length;k++){if(k===i||srcGroup(list[k])!==g)continue;if(dir<0&&k<i)j=k;else if(dir>0&&k>i&&j<0)j=k;}if(j<0)return list;var out=list.slice();out.splice(j,0,out.splice(i,1)[0]);return out;}"
              "var MT=null;function msg(t,ok){var m=document.getElementById('msg');m.textContent=t||'';m.className=ok?'ok':'err';clearTimeout(MT);"
              "if(ok&&t&&t.indexOf(M.set_restart)<0)MT=setTimeout(function(){if(D&&D.restart_needed)msg(M.set_restart,true);else msg('');},5000);}"
              "async function post(u,b){var r=await fetch(u,{method:'POST',keepalive:true,cache:'no-store',headers:{'Content-Type':'application/json','X-CSRF-Token':CS},body:JSON.stringify(b)});return r.json();}"
              "function load(){return fetch('/api/sources',{cache:'no-store'}).then(function(r){return r.json();}).then(function(j){D=j;srcSnap();render();renderAdd();document.getElementById('excl').checked=j.exclusive!==false;"
              "renderHide(j.ui_hide||[]);return j;});}"
              "document.getElementById('excl').addEventListener('change',async function(){var x=this,v=x.checked;"
              "if(!v&&!confirm(M.set_ex_off_c)){x.checked=true;return;}"
              "try{var j=await post('/api/sources/exclusive',{exclusive:v});msg(j.message,j.ok);if(!j.ok)x.checked=!v;}catch(e){x.checked=!v;msg('error');}});"
              "document.getElementById('updChk').addEventListener('change',async function(){var c=this;"
              "try{var j=await post('/api/updates/toggle',{enabled:c.checked});msg(j.message,j.ok);if(!j.ok)c.checked=!c.checked;}catch(e){c.checked=!c.checked;msg('error');}});"
              "document.getElementById('updBasaltChk').addEventListener('change',async function(){var c=this;"
              "try{var j=await post('/api/updates/toggle',{basalt:c.checked});msg(j.message,j.ok);if(!j.ok)c.checked=!c.checked;}catch(e){c.checked=!c.checked;msg('error');}});"
              "fetch('/api/updates',{cache:'no-store'}).then(function(r){return r.json();}).then(function(j){var c=document.getElementById('updChk');if(c)c.checked=!!j.enabled;var b=document.getElementById('updBasaltChk');if(b)b.checked=j.basalt!==false;}).catch(function(){});"
              "var HT=[['steuerung','set_hide_steuerung'],['chat','set_hide_chat'],['opencode','set_hide_opencode'],['benchmark','set_hide_benchmark'],['history','set_hide_history']];"
              "function renderHide(h){var HB=document.getElementById('hidebox');HB.innerHTML='';"
              "HT.forEach(function(p){var lab=el('label','chk');var cb=el('input');cb.type='checkbox';cb.checked=h.indexOf(p[0])>=0;cb.dataset.tab=p[0];"
              "cb.addEventListener('change',async function(){var hs=[];Array.prototype.forEach.call(HB.querySelectorAll('input'),function(x){if(x.checked)hs.push(x.dataset.tab);});"
              "try{var r=await post('/api/ui/hide',{hide:hs});msg(r.message,r.ok);}catch(e){msg('error');}});"
              "lab.appendChild(cb);lab.appendChild(document.createTextNode(' '+M[p[1]]));HB.appendChild(lab);});}"
              "function inp(f,name,label,val,ph){var w=el('label',null,label);var i=el('input');i.name=name;i.value=val||'';if(ph)i.placeholder=ph;i.maxLength=260;w.appendChild(i);f.appendChild(w);return i;}"
              "function engForm(s){var f=el('form','edit');f.appendChild(el('small',null,M.set_eng_edit));"
              "inp(f,'name',M.set_name,s.fields.name);inp(f,'base_url',M.set_url,s.fields.base_url);inp(f,'api_key_file',M.set_key,s.fields.api_key_file,M.set_empty);"
              "var sb=el('button','green',M.set_save);sb.type='submit';f.appendChild(sb);"
              "var db=el('button','red',M.set_del);db.type='button';f.appendChild(db);"
              "db.addEventListener('click',async function(){if(!confirm(fm(M.set_del_c,{n:s.name})))return;try{var j=await post('/api/sources/engine',{op:'delete',id:s.id});msg(j.message,j.ok);if(j.ok)load();}catch(e){msg('error');}});"
              "f.addEventListener('submit',async function(ev){ev.preventDefault();var b={op:'edit',id:s.id};Array.prototype.forEach.call(f.querySelectorAll('input'),function(x){b[x.name]=x.value;});"
              "try{var j=await post('/api/sources/engine',b);msg(j.message,j.ok);if(j.ok)load();}catch(e){msg('error');}});return f;}"
              "var PH={http:'http://127.0.0.1:3000/',tcp:'127.0.0.1:5432',service:'Spooler',process:'ollama.exe'};"
              "function tileForm(s){var f=el('form','edit');f.appendChild(el('small',null,M.set_tile+' · '+s.type_name));"
              "inp(f,'name',M.set_name,s.fields.name);inp(f,'target',M.set_target,s.fields.target,PH[s.type]);if(s.type==='http')inp(f,'expect',M.set_expect,s.fields.expect);"
              "var sb=el('button','green',M.set_save);sb.type='submit';f.appendChild(sb);var db=el('button','red',M.set_del);db.type='button';f.appendChild(db);"
              "db.addEventListener('click',async function(){if(!confirm(fm(M.set_del_c,{n:s.name})))return;try{var j=await post('/api/sources/tile',{op:'delete',id:s.id});msg(j.message,j.ok);if(j.ok)load();}catch(e){msg('error');}});"
              "f.addEventListener('submit',async function(ev){ev.preventDefault();var b={op:'edit',id:s.id};Array.prototype.forEach.call(f.querySelectorAll('input'),function(x){b[x.name]=x.value;});"
              "try{var j=await post('/api/sources/tile',b);msg(j.message,j.ok);if(j.ok)load();}catch(e){msg('error');}});return f;}"
              "function renderTileAdd(){var f=document.getElementById('tilef');if(!f||!D.tile_types)return;f.innerHTML='';"
              "var tw=el('label',null,M.set_type);var ts=el('select');ts.name='type';D.tile_types.forEach(function(x){var o=el('option',null,M['tt_'+x.type]);o.value=x.type;ts.appendChild(o);});tw.appendChild(ts);f.appendChild(tw);"
              "inp(f,'name',M.set_name,'');var ti=inp(f,'target',M.set_target,'');var ew=el('label',null,M.set_expect);var ei=el('input');ei.name='expect';ei.inputMode='numeric';ei.maxLength=3;ew.appendChild(ei);f.appendChild(ew);"
              "function ph(){ti.placeholder=PH[ts.value];ew.hidden=ts.value!=='http';if(ew.hidden)ei.value='';}ts.addEventListener('change',ph);ph();"
              "var sb=el('button','green',M.set_add);sb.type='submit';f.appendChild(sb);"
              "f.onsubmit=async function(ev){ev.preventDefault();var b={op:'add'};Array.prototype.forEach.call(f.querySelectorAll('input,select'),function(x){b[x.name]=x.value;});"
              "try{var j=await post('/api/sources/tile',b);msg(j.message,j.ok);if(j.ok)load();}catch(e){msg('error');}};}"
              "function renderAdd(){renderTileAdd();var f=document.getElementById('addf');if(!f||!D.engine_types)return;f.innerHTML='';"
              "var tw=el('label',null,M.set_type);var ts=el('select');ts.name='type';D.engine_types.forEach(function(x){var o=el('option',null,x.name+(x.can_load?'':' ('+M.set_noload+')'));o.value=x.type;ts.appendChild(o);});tw.appendChild(ts);f.appendChild(tw);"
              "var ni=inp(f,'name',M.set_name,'');var ui=inp(f,'base_url',M.set_url,'');inp(f,'api_key_file',M.set_key,'',M.set_empty);"
              "function dflt(){var x=D.engine_types.filter(function(y){return y.type===ts.value;})[0];ui.placeholder='http://127.0.0.1:'+x.default_port;ni.placeholder=x.name;}ts.addEventListener('change',dflt);dflt();"
              "var sb=el('button','green',M.set_add);sb.type='submit';f.appendChild(sb);"
              "f.onsubmit=async function(ev){ev.preventDefault();var b={op:'add'};Array.prototype.forEach.call(f.querySelectorAll('input,select'),function(x){b[x.name]=x.value;});"
              "if(!b.name)b.name=ni.placeholder;if(!b.base_url)b.base_url=ui.placeholder;"
              "try{var j=await post('/api/sources/engine',b);msg(j.message,j.ok);if(j.ok)load();}catch(e){msg('error');}};"
              "var S=document.getElementById('sugg');S.innerHTML='';if(D.suggestions&&D.suggestions.length){S.appendChild(el('small',null,M.set_sugg));"
              "D.suggestions.forEach(function(g){var r=el('div','row');r.appendChild(el('div','grow',g.name+' · '+g.base_url));var b=el('button',null,M.set_take);b.type='button';"
              "b.addEventListener('click',function(){ts.value=g.type;dflt();ni.value=g.name;ui.value=g.base_url;});r.appendChild(b);S.appendChild(r);});}}"
              "function fold(f){var h=f.querySelector('small'),d=el('details','fold');d.appendChild(el('summary',null,h.textContent));h.remove();d.appendChild(f);return d;}"
              "function render(){var LB={engines:document.getElementById('list-engines'),services:document.getElementById('list-services'),tiles:document.getElementById('list-tiles')};"
              "for(var g0 in LB)LB[g0].innerHTML='';var cnt={engines:0,services:0,tiles:0};"
              "D.sources.forEach(function(s,i){var gr=srcGroup(s);cnt[gr]++;var L=LB[gr];var r=el('div','row');var g=el('div','grow',s.name);"
              "g.appendChild(el('small',null,s.tile?(M.set_tile+' · '+M['tt_'+s.type].split(' (')[0]+' · '+(s.light==='green'?M.set_reach:s.light==='amber'?'?':M.set_unreach)+(s.ms!=null?' · '+s.ms+' ms':'')):s.custom?(M.set_engine+' · '+s.type_name+' · '+(s.port_up?M.set_reach:M.set_unreach)+' · '+s.port):((s.installed?M.set_found:M.set_missing)+' · '+fm(s.port_up?M.set_port_up:M.set_port_down,{p:s.port})+(s.hint&&M['set_hint_'+s.hint]?' · '+M['set_hint_'+s.hint]:''))));"
              "var lab=el('label','chk');var cb=el('input');cb.type='checkbox';cb.checked=s.enabled;cb.addEventListener('change',function(){s.enabled=cb.checked;srcSave();});"
              "lab.appendChild(cb);lab.appendChild(document.createTextNode(' '+M.set_on));"
              "var up=el('button',null,'↑');up.type='button';up.title=M.set_up;up.disabled=srcMove(D.sources,i,-1)===D.sources;up.addEventListener('click',function(){D.sources=srcMove(D.sources,i,-1);render();srcSave();});"
              "var dn=el('button',null,'↓');dn.type='button';dn.title=M.set_down;dn.disabled=srcMove(D.sources,i,1)===D.sources;dn.addEventListener('click',function(){D.sources=srcMove(D.sources,i,1);render();srcSave();});"
              "r.appendChild(g);r.appendChild(lab);r.appendChild(up);r.appendChild(dn);L.appendChild(r);"
              "if(s.fields&&s.custom){L.appendChild(fold(engForm(s)));return;}"
              "if(s.fields&&s.tile){L.appendChild(fold(tileForm(s)));return;}"
              "if(s.fields){var f=el('form','edit');f.appendChild(el('small',null,M.set_edit));"
              "Object.keys(s.fields).forEach(function(k){var w=el('label',null,k+(k==='tools_dir'?' ('+M.set_shared+')':''));var inp=el('input');inp.name=k;inp.value=s.fields[k];inp.placeholder=M.set_empty;inp.maxLength=260;w.appendChild(inp);f.appendChild(w);});"
              "var pw=el('label',null,'port');var pi=el('input');pi.name='port';pi.inputMode='numeric';pi.value=s.port;pi.maxLength=5;pw.appendChild(pi);f.appendChild(pw);"
              "var sb=el('button','green',M.set_save);sb.type='submit';f.appendChild(sb);"
              "f.addEventListener('submit',async function(ev){ev.preventDefault();var fl={};Array.prototype.forEach.call(f.querySelectorAll('input'),function(x){fl[x.name]=x.value;});"
              "try{var j=await post('/api/sources/edit',{id:s.id,fields:fl});if(j.ok)D.restart_needed=true;msg(j.message+(j.ok?' '+M.set_restart:''),j.ok);}catch(e){msg('error');}});"
              "L.appendChild(fold(f));}});document.getElementById('tiles-empty').hidden=cnt.tiles>0;}"
              # 29.12.: save at once. Quick clicks are collected for 0.6 s (every save writes a config backup),
              # requests run one after another; on an error the last saved state comes back.
              "var SOK=null,ST=null,SQ=Promise.resolve();"
              "function srcState(){var en={};D.sources.forEach(function(s){en[s.id]=!!s.enabled;});return {order:D.sources.map(function(s){return s.id;}),enabled:en};}"
              "function srcSnap(){SOK=srcState();}"
              "function srcUndo(){D.sources.sort(function(a,b){return SOK.order.indexOf(a.id)-SOK.order.indexOf(b.id);});D.sources.forEach(function(s){s.enabled=!!SOK.enabled[s.id];});render();}"
              "function srcSave(){clearTimeout(ST);ST=setTimeout(srcFlush,600);}"
              "function srcFlush(){if(ST===null)return SQ;clearTimeout(ST);ST=null;SQ=SQ.then(async function(){var b=srcState();"
              "try{var j=await post('/api/sources/state',b);msg(j.message,j.ok);if(j.ok)SOK=b;else srcUndo();}catch(e){msg('error');srcUndo();}});return SQ;}"
              "window.addEventListener('pagehide',srcFlush);"
              "(function(){var st={};try{st=JSON.parse(localStorage.getItem('aib_src_sec'))||{};}catch(e){}"
              "document.querySelectorAll('details.sec').forEach(function(d){if(Object.prototype.hasOwnProperty.call(st,d.id))d.open=!!st[d.id];"
              "d.addEventListener('toggle',function(){st[d.id]=d.open;try{localStorage.setItem('aib_src_sec',JSON.stringify(st));}catch(e){}});});})();"
              # 31.12. (3a): Eigene Links - Liste, Anlegen, Bearbeiten, Loeschen, Sortieren
              "var LL=[];"
              "function linksRender(){var L=document.getElementById('list-links');L.innerHTML='';LL.forEach(function(s,i){var r=el('div','row');var g=el('div','grow',s.name);g.appendChild(el('small',null,s.url+(s.family?' · '+M.set_links_family:'')));r.appendChild(g);"
              "var up=el('button',null,'↑');up.type='button';up.title=M.set_up;up.disabled=i===0;up.addEventListener('click',function(){LL.splice(i-1,0,LL.splice(i,1)[0]);linksRender();linksOrder();});"
              "var dn=el('button',null,'↓');dn.type='button';dn.title=M.set_down;dn.disabled=i===LL.length-1;dn.addEventListener('click',function(){LL.splice(i+1,0,LL.splice(i,1)[0]);linksRender();linksOrder();});"
              "var ed=el('button',null,'✎');ed.type='button';ed.title=M.set_links_edit;ed.addEventListener('click',function(){linksEdit(s,r);});"
              "var db=el('button','red',M.set_del);db.type='button';db.addEventListener('click',async function(){if(!confirm(fm(M.set_links_del_c,{n:s.name})))return;try{var j=await post('/api/links',{op:'delete',id:s.id});msg(j.message,j.ok);if(j.ok)linksLoad();}catch(e){msg('error');}});"
              "r.appendChild(up);r.appendChild(dn);r.appendChild(ed);r.appendChild(db);L.appendChild(r);});document.getElementById('links-empty').hidden=LL.length>0;}"
              "function linksFields(f,s){var ni=inp(f,'name',M.set_name,s?s.name:'');ni.maxLength=40;var ui=inp(f,'url',M.set_links_url,s?s.url:'','https://');ui.maxLength=500;"
              "var w=el('label','chk');var c=el('input');c.type='checkbox';c.name='family';c.checked=!!(s&&s.family);w.appendChild(c);w.appendChild(document.createTextNode(' '+M.set_links_family));f.appendChild(w);return c;}"
              "function linksEdit(s,r){var o=document.getElementById('linkEdit'),same=o&&o.previousSibling===r;if(o)o.remove();if(same)return;var f=el('form','edit');f.appendChild(el('small',null,M.set_links_edit+' · '+s.name));var c=linksFields(f,s);var sb=el('button','green',M.set_save);sb.type='submit';f.appendChild(sb);"
              "f.addEventListener('submit',async function(ev){ev.preventDefault();var b={op:'edit',id:s.id,family:c.checked,name:f.querySelector('[name=name]').value,url:f.querySelector('[name=url]').value};"
              "try{var j=await post('/api/links',b);msg(j.message,j.ok);if(j.ok)linksLoad();}catch(e){msg('error');}});"
              "var d=fold(f);d.id='linkEdit';d.open=true;r.after(d);}"
              "function renderLinkAdd(){var f=document.getElementById('linkf');if(!f)return;f.innerHTML='';var c=linksFields(f,null);var sb=el('button','green',M.set_add);sb.type='submit';f.appendChild(sb);"
              "f.onsubmit=async function(ev){ev.preventDefault();var b={op:'add',family:c.checked,name:f.querySelector('[name=name]').value,url:f.querySelector('[name=url]').value};"
              "try{var j=await post('/api/links',b);msg(j.message,j.ok);if(j.ok)linksLoad();}catch(e){msg('error');}};}"
              "var LQ=Promise.resolve();function linksOrder(){var o=LL.map(function(x){return x.id;});LQ=LQ.then(function(){return post('/api/links',{op:'order',order:o});}).then(function(j){msg(j.message,j.ok);if(!j.ok)linksLoad();}).catch(function(){msg('error');});}"
              "function linksLoad(){return fetch('/api/links',{cache:'no-store'}).then(function(r){return r.json();}).then(function(j){LL=(j&&j.links)||[];linksRender();});}"
              "renderLinkAdd();linksLoad();"
              # 31.12. (3c): Hilfe zu Meldungen - clientseitige Suche, kein Request, kein innerHTML.
              "var MH=" + help_json + ";"
              "function helpNorm(s){return s.toLowerCase().replace(/ä/g,'ae').replace(/ö/g,'oe').replace(/ü/g,'ue').replace(/ß/g,'ss');}"
              "function helpRender(){var q=helpNorm((document.getElementById('help-q').value||'').trim());"
              "var L=document.getElementById('list-help');L.innerHTML='';var n=0;"
              "MH.forEach(function(e){var hay=helpNorm(e.msg+' '+e.meaning+' '+e.where+' '+e.what);"
              "if(q&&hay.indexOf(q)<0)return;n++;"
              "var d=el('div','row');var g=el('div','grow');"
              "g.appendChild(el('strong',null,e.msg));g.appendChild(el('small',null,M.set_help_meaning+' '+e.meaning));"
              "g.appendChild(el('small',null,M.set_help_where+' '+e.where));g.appendChild(el('small',null,M.set_help_what+' '+e.what));"
              "d.appendChild(g);L.appendChild(d);});document.getElementById('help-empty').hidden=n>0;}"
              "document.getElementById('help-q').addEventListener('input',helpRender);helpRender();"
              "load().then(function(j){if(j.restart_needed)msg(M.set_restart,true);});")
    return page_shell(lang, t["set_title"], body, nonce, script, wide=True)


UI_FILE = APP_DIR / "ui" / "index.html"
# PWA files: static, contain nothing personal, served before pairing/login (browsers fetch the
# manifest and icons without cookies). The service worker caches only these files.
_UI = APP_DIR / "ui"
STATIC_FILES = {
    "/manifest.webmanifest": (_UI / "manifest.webmanifest", "application/manifest+json", "no-cache"),
    "/sw.js": (_UI / "sw.js", "text/javascript; charset=utf-8", "no-cache"),
    "/offline.html": (_UI / "offline.html", "text/html; charset=utf-8", "no-cache"),
    "/icons/icon-192.png": (_UI / "icons" / "icon-192.png", "image/png", "max-age=86400"),
    "/icons/icon-512.png": (_UI / "icons" / "icon-512.png", "image/png", "max-age=86400"),
    "/icons/maskable-512.png": (_UI / "icons" / "maskable-512.png", "image/png", "max-age=86400"),
    "/icons/apple-touch-icon.png": (_UI / "icons" / "apple-touch-icon.png", "image/png", "max-age=86400"),
    "/fonts/jost-300.woff2": (_UI / "fonts" / "jost-300.woff2", "font/woff2", "max-age=86400"),
    "/fonts/jost-400.woff2": (_UI / "fonts" / "jost-400.woff2", "font/woff2", "max-age=86400"),
    "/fonts/jost-400-italic.woff2": (_UI / "fonts" / "jost-400-italic.woff2", "font/woff2", "max-age=86400"),
    "/fonts/jost-500.woff2": (_UI / "fonts" / "jost-500.woff2", "font/woff2", "max-age=86400"),
    "/fonts/jost-700.woff2": (_UI / "fonts" / "jost-700.woff2", "font/woff2", "max-age=86400"),
}
PWA_HEAD = ('<link rel="manifest" href="/manifest.webmanifest"><meta name="theme-color" content="#07090d">'
            '<link rel="icon" href="/icons/icon-192.png"><link rel="apple-touch-icon" href="/icons/apple-touch-icon.png">'
            '<meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-capable" content="yes">'
            '<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">')


def main_page(nonce: str, csrf: str, local: bool, host: str, role: str = "admin", chat_on: bool = True,
              device_chat_on: bool | None = None) -> str:
    allowed = [a for a in list(ACTIONS) + ["speedtest"] if role_allows(role, a)]
    access = chat_access_get()
    device_enabled = chat_on if device_chat_on is None else device_chat_on
    boot = {"csrf": csrf, "local": local, "host": host, "role": role, "allowed": allowed, "dry_run": DRY_RUN,
            "sources": {"order": SOURCES_STATE["order"], "disabled": sorted(SOURCES_STATE["disabled"])},
            "links": {"openwebui": LINKS.get("openwebui", "")}, "wsl": WSL_ENABLED,
            "ui_hide": list(UI_HIDE), "ocpc_projects": oc_pc_projects(), "ocpc_project": oc_pc_default(),
            # chat tab config (plan T5): only non-sensitive limits/prompts, no keys
            "chat": {"enabled": chat_on, "device_enabled": device_enabled, "access": access, "vision_models": CHAT_VISION,
                     # voice input (16.12.): the mic button only shows for a ready local setup
                     "whisper": whisper_ready() and role == "admin",
                     # knowledge library (plan T7): upload + "Bibliothek" panel are admin-only;
                     # family keeps the old "too large" rejection for big documents
                     "rag": RAG_ON and role == "admin",
                     "family": {k: CHAT_FAMILY[k] for k in ("max_answer_tokens", "max_message_chars", "context_messages")},
                     # row visibility follows the source being enabled; the web-search hint
                     # uses the live /api/chat/searxng status (including script_missing)
                     "searxng_on": "searxng" not in SOURCES_STATE["disabled"]}}
    js = json.dumps(boot, ensure_ascii=False).replace("</", "<\\/")
    return UI_FILE.read_text(encoding="utf-8").replace("__NONCE__", nonce).replace("__BOOT__", js)


# ---------------------------------------------------------------- OpenCode tab (31.12.)
# Admin devices work with OpenCode sessions through locAIdash: the browser only talks to locAIdash,
# locAIdash talks to the OpenCode background service on this PC (reserve: the phone server). Only the calls below exist, there is no
# generic pass-through. The server credential stays in this process: never logged, never sent out.
_OCT_ID = re.compile(r"[a-z]{2,6}_[A-Za-z0-9]{8,64}")
_OCT_PAGE = 40          # messages per page
_OCT_CLIP = 4000        # tool input/output shown per step (approval requests are never shortened)
_OCT_TEXT_MAX = 30000   # characters per message sent
_OCT_IMG_MAX, _OCT_IMG_BYTES = 4, 1_000_000     # images per message, bytes per image (the browser shrinks larger ones)
_OCT_BODY_MAX = 6_000_000                       # request body of a message: four images in base64 plus the text
_OCT_IMG_MAGIC = {"png": b"\x89PNG\r\n\x1a\n", "jpeg": b"\xff\xd8\xff", "webp": b"RIFF", "gif": b"GIF8"}
_OCT_LOCK = threading.Lock()
_OCT_BASE = {"at": 0.0, "url": ""}
_OCT_SVC = {"at": 0.0, "key": None, "ok": False}   # last port check of the service (url + pid), never the credential
_OCT_NONCES: dict[str, str] = {}
_OCT_LAST = threading.local()                   # .via = "service" | "phone" of this request's last _oct_call
_OCT_NAMES = {"at": 0.0, "map": None}           # (providerID, model id) -> friendly name, cached 60 s; None = never loaded
_OCT_NAMES_LOCK = threading.Lock()
_OCT_COLD_WAIT = 4.0                            # seconds to wait for the model list of a folder OpenCode just opened


class OctError(Exception):
    """code = down | auth | missing | bad | failed (the UI has the texts)"""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _oct_service_file() -> Path:
    return OC_SERVICE_FILE


def _oct_service(fresh: bool = False) -> dict | None:
    """The background-service registration, fully validated: plain HTTP on loopback with an
    explicit port, and a pid that really listens there. Anything else (broken file, foreign
    host, https, userinfo, query/fragment, bad pid, port not listened by that pid) gives
    None - never an exception, and the registration content is never logged. The file is read
    every time, the port check (netstat) is reused for 10 s unless fresh is set."""
    try:
        reg = json.loads(_oct_service_file().read_text(encoding="utf-8-sig"))
        if not isinstance(reg, dict):
            return None
        url, pid, pw = reg.get("url"), reg.get("pid"), reg.get("password")
        if not isinstance(url, str) or isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            return None
        if pw is not None and not isinstance(pw, str):
            return None
        p = urlsplit(url)
        if p.scheme != "http" or (p.hostname or "").lower() not in ("127.0.0.1", "localhost", "::1"):
            return None
        if p.username is not None or p.password is not None or p.query or p.fragment:
            return None
        if p.path not in ("", "/") or p.port is None:
            return None
        now, key = time.time(), (url, pid)
        if fresh or _OCT_SVC["key"] != key or now - _OCT_SVC["at"] > 10:
            _OCT_SVC.update(at=now, key=key, ok=any(lp == pid for _a, lp in listeners().get(p.port, [])))
        if not _OCT_SVC["ok"]:
            return None
        return {"url": f"http://{p.netloc}", "password": pw or ""}
    except Exception:
        return None


def _oct_base() -> str:
    now = time.time()
    if not _OCT_BASE["url"] or now - _OCT_BASE["at"] > 10:     # netstat is too slow for every poll
        port, lis = PORTS["opencode"], listeners()
        _OCT_BASE.update(at=now, url=f"http://{probe_host(port, lis)}:{port}" if port in lis else "")
    if not _OCT_BASE["url"]:
        raise OctError("down")
    return _OCT_BASE["url"]


def _oct_server() -> tuple[str, str, str]:
    """(url, kind, credential) of the server to use: the background service first, the phone
    server as reserve. Address and credential always belong to the same server."""
    reg = _oct_service()
    if reg:
        return reg["url"], "service", reg["password"]
    return _oct_base(), "phone", ""


def _oct_call(path: str, body: dict | None = None, timeout: float = 15):
    url, kind, cred = _oct_server()
    _OCT_LAST.via = kind
    head = {"Content-Type": "application/json"}
    if kind == "phone":
        try:
            cred = _oc_server_pw_file().read_text(encoding="utf-8-sig").strip()
        except OSError:
            raise OctError("auth") from None
    if cred:
        head["Authorization"] = "Basic " + base64.b64encode(("opencode:" + cred).encode("utf-8")).decode("ascii")
    req = urllib.request.Request(url + path, headers=head, data=None if body is None else json.dumps(body).encode("utf-8"))
    try:
        with _TILE_OPENER.open(req, timeout=timeout) as r:     # no proxy, no redirects
            raw = r.read()
        return json.loads(raw) if raw.strip() else None
    except urllib.error.HTTPError as e:
        e.close()
        raise OctError({400: "bad", 401: "auth", 403: "auth", 404: "missing"}.get(e.code, "failed")) from None
    except (urllib.error.URLError, OSError):
        _OCT_BASE["url"] = ""
        _OCT_SVC.update(at=0.0)
        raise OctError("down") from None
    except ValueError:
        raise OctError("failed") from None


def _oct_data(res) -> list:
    d = res.get("data") if isinstance(res, dict) else res
    return [x for x in d if isinstance(x, dict)] if isinstance(d, list) else []


def _oct_id(v) -> str:
    if not isinstance(v, str) or not _OCT_ID.fullmatch(v):
        raise OctError("bad")
    return v


def _oct_clip(v, n: int = _OCT_CLIP) -> str:
    s = v if isinstance(v, str) else "" if v is None else json.dumps(v, ensure_ascii=False, indent=1)
    return s if len(s) <= n else s[:n] + " …"


def _oct_tool(p: dict) -> dict:
    st = p.get("state") if isinstance(p.get("state"), dict) else {}
    inp, head = st.get("input"), ""
    if isinstance(inp, dict):
        head = next((inp[k] for k in ("command", "filePath", "path", "pattern", "query", "url", "description", "code", "prompt")
                     if isinstance(inp.get(k), str) and inp[k].strip()), "")
    out = "\n".join(c["text"] for c in st.get("content") or [] if isinstance(c, dict) and isinstance(c.get("text"), str)) \
        if isinstance(st.get("content"), list) else ""
    err = st.get("error")
    if err:
        out = (str(err.get("message") or "") if isinstance(err, dict) else str(err)) + ("\n" + out if out else "")
    return {"t": "tool", "id": str(p.get("id") or ""), "name": str(p.get("name") or ""), "status": str(st.get("status") or ""),
            "head": _oct_clip(" ".join(head.split()), 200), "input": _oct_clip(inp), "output": _oct_clip(out)}


def _oct_msg(m: dict) -> dict | None:
    """One OpenCode message in the short form the browser needs; None = nothing to show."""
    kind, out = m.get("type"), {"id": str(m.get("id") or ""), "at": (m.get("time") or {}).get("created")}
    err = m.get("error")
    if isinstance(err, dict) and err.get("message"):
        out["error"] = _oct_clip(str(err["message"]))
    if kind == "user":
        return {**out, "kind": "user", "text": str(m.get("text") or ""), "files": len(m.get("files") or [])}
    if kind == "assistant":
        parts = []
        for p in m.get("content") or []:
            if not isinstance(p, dict):
                continue
            if p.get("type") in ("text", "reasoning") and str(p.get("text") or "").strip():
                parts.append({"t": p["type"], "text": str(p["text"])})
            elif p.get("type") == "tool":
                parts.append(_oct_tool(p))
        return {**out, "kind": "assistant", "model": str((m.get("model") or {}).get("id") or ""), "parts": parts}
    if kind == "shell":
        o = m.get("output")
        return {**out, "kind": "assistant", "model": "", "parts": [
            {"t": "tool", "id": "", "name": "shell", "status": str(m.get("status") or ""),
             "head": _oct_clip(str(m.get("command") or ""), 200), "input": _oct_clip(m.get("command")),
             "output": _oct_clip(o.get("text") if isinstance(o, dict) and "text" in o else o)}]}
    if kind == "synthetic":
        return {**out, "kind": "note", "note": "synthetic", "text": _oct_clip(str(m.get("text") or ""))}
    if kind == "compaction":
        return {**out, "kind": "note", "note": "compaction", "text": _oct_clip(str(m.get("summary") or ""))}
    if kind == "idle" and m.get("outcome") in ("failed", "interrupted"):
        return {**out, "kind": "note", "note": m["outcome"], "text": ""}
    return None


def _oct_model_names() -> dict:
    """(providerID, model id) -> friendly name from the server's global model list, cached 60 s.
    Any error keeps the old map (or {}) and is cached for the same time, so a failing server is
    not hit again on every poll. Only id/providerID/name are read - nothing else leaves."""
    now = time.time()
    with _OCT_NAMES_LOCK:
        if _OCT_NAMES["map"] is not None and now - _OCT_NAMES["at"] <= 60:
            return _OCT_NAMES["map"]
        old = _OCT_NAMES["map"]
    try:
        m = {}
        for x in _oct_data(_oct_call("/api/model")):
            pid, mid, name = x.get("providerID"), x.get("id"), x.get("name")
            if isinstance(pid, str) and isinstance(mid, str) and isinstance(name, str):
                m[(pid, mid)] = name
        cold = not m                                  # a server that just started answers with an empty list first
        m = m or old or {}
    except OctError:
        cold, m = False, old or {}
    with _OCT_NAMES_LOCK:
        _OCT_NAMES.update(at=time.time() - (55 if cold else 0), map=m)      # empty: ask again after 5 s
    return m


def oct_models(sid: str) -> dict:
    """The enabled models of this session's folder (the folder comes from the server, never from
    the client). Server order inside a provider, providers in order of first appearance. Only
    id/name/variants leave - the model's other fields (settings, compatibility, ...) stay here."""
    sid = _oct_id(sid)
    info = (_oct_call(f"/api/session/{sid}") or {}).get("data")
    info = info if isinstance(info, dict) else {}
    loc = info.get("location")
    folder = str(loc.get("directory") or "") if isinstance(loc, dict) else ""
    q = ("?" + "location%5Bdirectory%5D=" + quote(folder, safe="")) if folder else ""
    pnames = {}
    for p in _oct_data(_oct_call("/api/provider" + q)):
        if isinstance(p.get("id"), str) and isinstance(p.get("name"), str):
            pnames[p["id"]] = p["name"]
    # the first request for a folder only wakes it up and returns an empty list
    end = time.time() + _OCT_COLD_WAIT
    while not (raw := _oct_data(_oct_call("/api/model" + q))) and time.time() < end:
        time.sleep(0.3)
    models = []
    for m in raw:
        if not m.get("enabled"):
            continue
        pid, mid = m.get("providerID"), m.get("id")
        if not isinstance(pid, str) or not isinstance(mid, str):
            continue
        models.append({"provider": pid, "provider_name": pnames.get(pid, pid), "id": mid,
                       "name": str(m.get("name") or mid),
                       "variants": [str(v["id"]) for v in m.get("variants") or []
                                    if isinstance(v, dict) and isinstance(v.get("id"), str)]})
    mdl = info.get("model")
    mdl = mdl if isinstance(mdl, dict) else {}
    mid = str(mdl.get("id") or "")
    cur = None
    if mid:
        var = str(mdl.get("variant") or "")
        cur = {"provider": str(mdl.get("providerID") or ""), "id": mid, "variant": "" if var == "default" else var}
    return {"ok": True, "via": _OCT_LAST.via, "models": models, "current": cur}


def _oct_session_row(s: dict, active: dict) -> dict:
    t = s.get("time") or {}
    mdl = s.get("model") if isinstance(s.get("model"), dict) else {}
    mid, pid = str(mdl.get("id") or ""), str(mdl.get("providerID") or "")
    var = str(mdl.get("variant") or "")
    names = _oct_model_names()
    return {"id": s.get("id"), "title": str(s.get("title") or ""),
            "dir": str((s.get("location") or {}).get("directory") or ""),
            "updated": t.get("updated") or t.get("created"), "running": s.get("id") in active,
            "model": mid, "provider": pid if mid else "", "variant": "" if var == "default" else var,
            "model_name": (names.get((pid, mid)) or mid) if mid else ""}


def _oct_active() -> dict:
    d = (_oct_call("/api/session/active") or {}).get("data")
    return d if isinstance(d, dict) else {}


def _oct_helpers(sid: str, active: dict) -> list[dict]:
    """Running helper sessions of this session: title and model only. Asked only when something
    else than this session is active; a failure just means no helper line."""
    if not set(active) - {sid}:
        return []
    try:
        rows = _oct_data(_oct_call(f"/api/session?parentID={sid}&archived=false&limit=50"))
    except OctError:
        return []
    return [{"title": r["title"], "model_name": r["model_name"]}
            for r in (_oct_session_row(s, active) for s in rows if s.get("parentID") == sid) if r["running"]]


def oct_state() -> dict:
    """Sessions (without helper sessions) and the project folders a new session may use."""
    act = _oct_active()
    rows = [_oct_session_row(s, act) for s in _oct_data(_oct_call("/api/session?parentID=null&archived=false&limit=50"))]
    dirs, seen = [], set()
    for d in [r["dir"] for r in rows] + [str(p.get("canonical") or "") for p in _oct_data(_oct_call("/api/project"))]:
        key = os.path.normcase(os.path.normpath(d)) if d else ""
        if key and key not in seen and Path(d).parent != Path(d) and os.path.isdir(d):
            seen.add(key)
            dirs.append(d)
    return {"ok": True, "sessions": rows, "dirs": dirs, "via": _OCT_LAST.via}


def oct_session(sid: str, cursor: str = "", sig: str = "") -> dict:
    sid = _oct_id(sid)
    info = (_oct_call(f"/api/session/{sid}") or {}).get("data") or {}
    q = "cursor=" + quote(cursor, safe="") if cursor else "order=desc"
    page = _oct_call(f"/api/session/{sid}/message?limit={_OCT_PAGE}&{q}") or {}
    raw = _oct_data(page)[::-1]                                  # newest first -> oldest first
    res = {"ok": True, "messages": [x for x in map(_oct_msg, raw) if x],
           "older": (page.get("cursor") or {}).get("next") if len(raw) >= _OCT_PAGE else None}
    res["via"] = _OCT_LAST.via
    if cursor:
        return res
    act = _oct_active()
    row = _oct_session_row({**info, "id": sid}, act)
    loc = "location%5Bdirectory%5D=" + quote(row["dir"], safe="")
    inputs = {p.get("id"): (p.get("state") or {}).get("input") for m in raw if m.get("type") == "assistant"
              for p in m.get("content") or [] if isinstance(p, dict) and p.get("type") == "tool"}
    # approvals and questions of the whole folder: helper sessions ask under their own id
    asks = [{"id": a.get("id"), "session": a.get("sessionID"), "other": a.get("sessionID") != sid,
             "action": str(a.get("action") or ""), "resources": [str(x) for x in a.get("resources") or []],
             "message": str(a.get("message") or ""), "meta": a.get("metadata") or None,
             "input": inputs.get((a.get("source") or {}).get("id"))}
            for a in _oct_data(_oct_call("/api/permission/request?" + loc))]
    forms = [{"id": f.get("id"), "session": f.get("sessionID"), "other": f.get("sessionID") != sid,
              "title": str(f.get("title") or ""), "fields": f.get("fields") or []}
             for f in _oct_data(_oct_call("/api/form?" + loc))]
    res.update(session=row, asks=asks, forms=forms, helpers=_oct_helpers(sid, act))
    new = hashlib.sha256(json.dumps(res, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:24]
    return {"ok": True, "same": True, "sig": new} if sig == new else {**res, "sig": new}


def _oct_msg_id(nonce) -> str:
    """The same nonce always gives the same message id, so a repeated send is not delivered twice."""
    if not isinstance(nonce, str) or not re.fullmatch(r"[A-Za-z0-9-]{8,64}", nonce):
        raise OctError("bad")
    with _OCT_LOCK:
        if nonce not in _OCT_NONCES:
            while len(_OCT_NONCES) >= 200:
                _OCT_NONCES.pop(next(iter(_OCT_NONCES)))
            abc = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
            stamp = (int(time.time() * 1000) * 4096 + 1) & 0xFFFFFFFFFFFF    # OpenCode ids sort by time
            _OCT_NONCES[nonce] = f"msg_{stamp:012x}" + "".join(secrets.choice(abc) for _ in range(14))
        return _OCT_NONCES[nonce]


def _oct_images(v) -> list[dict]:
    """Attached images as OpenCode files. Only real image data is let through: OpenCode would also
    accept file: addresses and read them from the PC, so anything but a data: image is refused."""
    if v is None:
        return []
    if not isinstance(v, list) or len(v) > _OCT_IMG_MAX:
        raise OctError("bad")
    out = []
    for i, uri in enumerate(v, 1):
        m = re.match(r"data:image/(png|jpeg|webp|gif);base64,", uri) if isinstance(uri, str) else None
        if not m or len(uri) > _OCT_IMG_BYTES * 4 // 3 + 100:
            raise OctError("bad")
        try:
            raw = base64.b64decode(uri[m.end():], validate=True)
        except ValueError:
            raise OctError("bad") from None
        if len(raw) > _OCT_IMG_BYTES or not raw.startswith(_OCT_IMG_MAGIC[m[1]]):
            raise OctError("bad")
        out.append({"uri": uri, "name": f"image-{i}.{m[1]}"})
    return out


def oct_post(what: str, body: dict, ip: str) -> dict:
    """The writing calls. The action log gets the kind and the session, never the content."""
    if what == "new":
        d = body.get("dir")
        if not isinstance(d, str) or d not in oct_state()["dirs"]:
            raise OctError("bad")
        path, data, sid = "/api/session", {"location": {"directory": d}}, ""
    elif what in ("prompt", "stop"):
        sid = _oct_id(body.get("id"))
        path, data = f"/api/session/{sid}/interrupt", {}
        if what == "prompt":
            text = body.get("text")
            if not isinstance(text, str) or not text.strip() or len(text) > _OCT_TEXT_MAX:
                raise OctError("bad")
            path, data = f"/api/session/{sid}/prompt", {"id": _oct_msg_id(body.get("nonce")), "text": text}
            pics = _oct_images(body.get("images"))
            if pics:
                data["files"] = pics
    elif what == "permission":
        sid, rid = _oct_id(body.get("session")), _oct_id(body.get("id"))
        if body.get("reply") not in ("once", "reject"):          # "always" is deliberately not offered here
            raise OctError("bad")
        path, data = f"/api/session/{sid}/permission/{rid}/reply", {"decision": body["reply"]}
    elif what == "form":
        sid, rid, ans = _oct_id(body.get("session")), _oct_id(body.get("id")), body.get("answer")
        if not isinstance(ans, dict) or len(ans) > 50 or not all(
                isinstance(v, (str, int, float, bool)) or (isinstance(v, list) and all(isinstance(x, str) for x in v))
                for v in ans.values()):
            raise OctError("bad")
        path, data = f"/api/session/{sid}/form/{rid}/reply", {"answer": ans}
    elif what == "model":
        sid = _oct_id(body.get("id"))
        prov, mid, var = body.get("provider"), body.get("model"), body.get("variant", "")
        if (not isinstance(prov, str) or not 0 < len(prov) <= 128 or not isinstance(mid, str)
                or not 0 < len(mid) <= 256 or not isinstance(var, str) or len(var) > 64):
            raise OctError("bad")
        found = next((m for m in oct_models(sid)["models"] if m["provider"] == prov and m["id"] == mid), None)
        if found is None or (var and var not in found["variants"]):
            raise OctError("bad")                      # nothing is written for a model this folder does not offer
        data = {"model": {"id": mid, "providerID": prov}}
        if var:
            data["model"]["variant"] = var
        path = f"/api/session/{sid}/model"
    else:
        raise OctError("bad")
    extra = f" {mid}" if what == "model" else f" {body['reply']}" if what == "permission" else ""
    log_action(f"OpenCode-Tab: {what}{extra} von {ip}"
               + (f" (Sitzung {sid[-6:]})" if sid else "") + (" [DRY-RUN]" if DRY_RUN else ""))
    if DRY_RUN:
        return {"ok": True, "dry_run": True}
    res = _oct_call(path, data, timeout=30)
    return {"ok": True, "id": ((res or {}).get("data") or {}).get("id")} if what == "new" else {"ok": True}


# ---------------------------------------------------------------- HTTP
COOKIE_SESSION, COOKIE_DEVICE, COOKIE_PAIR, COOKIE_LCSRF = "aib_session", "aib_device", "aib_pair", "aib_lcsrf"
COOKIE_NOAUTO = "aib_noauto"   # set by "Sign out": no automatic key sign-in until the user signs in again


class Handler(BaseHTTPRequestHandler):
    server_version = "locAIdash"
    sys_version = ""
    timeout = 60

    def handle(self):
        try:
            super().handle()
        except (ssl.SSLError, ConnectionError, TimeoutError, OSError):
            pass  # failed TLS handshake (e.g. plain http on the https port) or dropped connection

    def log_message(self, fmt, *args):
        pass

    # ------------------------------------------------ helpers
    def client_ip(self) -> str:
        return self.client_address[0]

    def cookie(self, name: str) -> str | None:
        raw = self.headers.get("Cookie")
        if not raw:
            return None
        c = cookies.SimpleCookie()
        try:
            c.load(raw)
        except Exception:
            return None
        m = c.get(name)
        return m.value if m else None

    def lang(self) -> str:
        v = self.cookie("aib_lang")
        if v in ("de", "en"):
            return v
        al = (self.headers.get("Accept-Language") or "").strip().lower()
        return "de" if al.startswith("de") else "en"

    def _sec_headers(self, nonce: str | None = None) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; " + (f"script-src 'nonce-{nonce}'; " if nonce else "") +
                         "style-src 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'; "
                         "manifest-src 'self'; worker-src 'self'; "
                         "form-action 'self'; frame-ancestors 'none'; base-uri 'none'")

    def send_html(self, code: int, html: str, nonce: str | None = None, set_cookies: list[str] | None = None) -> None:
        data = html.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self._sec_headers(nonce)
        for c in set_cookies or []:
            self.send_header("Set-Cookie", c)
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, code: int, obj: dict, set_cookies: list[str] | None = None) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self._sec_headers()
        for c in set_cookies or []:
            self.send_header("Set-Cookie", c)
        self.end_headers()
        self.wfile.write(data)

    # ------------------------------------------------ chat (SSE)
    def send_sse_start(self) -> None:
        """Start an SSE response. No Content-Length: the stream ends when this handler
        returns and the connection closes (protocol is HTTP/1.0, so close_connection is
        always True and the browser sees a clean end-of-stream). Proven in the spike.
        The lock serializes wfile writes: the heartbeat thread (Idee 2) writes alongside
        the main loop."""
        self._sse_lock = threading.Lock()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()

    def sse(self, obj: dict) -> None:
        data = ("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8")
        lock = getattr(self, "_sse_lock", None)
        beat_stop = getattr(self, "_sse_beat_stop", None) if obj.get("type") == "beat" else None
        if lock is not None:
            with lock:
                # Recheck under the same lock as done: a heartbeat that was already
                # waiting for the socket can then never write after the done frame.
                if beat_stop is not None and beat_stop.is_set():
                    return
                self.wfile.write(data)
        else:
            if beat_stop is not None and beat_stop.is_set():
                return
            self.wfile.write(data)

    def _sse_beats_start(self, on_error=None) -> None:
        """Heartbeat (13.12., Idee 2): a {"type": "beat"} frame every CHAT_BEAT_SECONDS
        while the answer runs, so a phone that waits through long thinking or slow page
        downloads does not drop the connection. The daemon thread ends on the stop event
        (set before done or when the stream ends) or when a write fails (client gone)."""
        self._sse_beat_stop = threading.Event()
        stop = self._sse_beat_stop

        def loop():
            while not stop.wait(CHAT_BEAT_SECONDS):
                try:
                    self.sse({"type": "beat"})
                except Exception:
                    if on_error is not None:
                        on_error()
                    return

        threading.Thread(target=loop, daemon=True, name="chat-beat").start()

    def chat_send(self, body: dict, ctx: dict, lang: str) -> None:
        """Register the run before any context work and always clean up early exits."""
        global CHAT_RUN
        if not chat_allowed(ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        if not CHAT_LOCK.acquire(blocking=False):
            self.send_json(409, {"ok": False, "code": "busy",
                                 "message": tr("Belegt: erst die laufende Antwort abwarten oder stoppen.", lang)})
            return
        requested_id = body.get("run_id") if isinstance(body, dict) else None
        run_id = _chat_normalize_run_id(requested_id) or secrets.token_hex(16)
        run = {"event": threading.Event(), "owner": _chat_owner(ctx), "role": ctx_role(ctx),
               "active": True, "run_id": run_id}
        with _DEV_LOCK, CHAT_RUN_LOCK:
            # The access setter writes the switch before taking CHAT_RUN_LOCK. Checking
            # here closes the race between the first check and run registration. The
            # device check also closes the gate/revoke and gate/role-change races.
            # Keep the device lock outside the run lock, as in device_set_role/revoke.
            registered = chat_allowed(ctx) and _device_context_valid_locked(ctx)
            if registered:
                CHAT_RUN = run
        if not registered:
            CHAT_LOCK.release()
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        try:
            self._chat_send_registered(body, ctx, lang, run)
        except Exception:
            # Before the worker owns the run, report preparation failures and leave
            # neither CHAT_RUN nor CHAT_LOCK behind. After handoff the worker owns both.
            if not run.get("handoff"):
                try:
                    self.send_json(500, {"ok": False, "code": "chat_error",
                                         "message": tr("Der Chat-Lauf konnte nicht vorbereitet werden.", lang)})
                except Exception:
                    pass
        finally:
            if not run.get("handoff") and not run.get("cleaned"):
                run["cleaned"] = True
                _chat_run_finish(run, True)
                CHAT_LOCK.release()

    def _chat_send_registered(self, body: dict, ctx: dict, lang: str, run: dict) -> None:
        """POST /api/chat/send: SSE relay of the loaded model's answer (spike pattern).
        Admin: history comes from data/chats/<id>/chat.json and the answer is appended
        there after a clean run. Family: the client sends its own context (localStorage),
        the fixed system prompt and the hard limits apply, nothing is stored server-side.
        The run lives in a worker thread (18.12., Chat-Punkt 1): a client that vanishes
        mid-stream no longer aborts an admin answer - it computes to the end, is saved and
        the UI reattaches via /api/chat/bg. Stop = /api/chat/stop -> the upstream
        connection closes -> the engine aborts and nothing is saved. A vanished client
        is not a stop: admin runs continue in background, family runs abort."""
        global CHAT_BG_JOB, CHAT_RUN
        if not chat_allowed(ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return

        def abort_registration() -> None:
            # The outer wrapper also calls this path; make repeated early exits harmless.
            if run.get("cleaned"):
                return
            run["cleaned"] = True
            _chat_run_finish(run, True)
            CHAT_LOCK.release()

        def preparation_error() -> None:
            abort_registration()
            self.send_json(500, {"ok": False, "code": "chat_error",
                                 "message": tr("Der Chat-Lauf konnte nicht vorbereitet werden.", lang)})

        role = ctx_role(ctx)
        family = role != "admin"
        # "Weiter" (13.12.): continue the last answer that was cut mid-sentence
        # (finish_reason=length). No new user message — the model gets the stored
        # answer plus CHAT_CONTINUE_PROMPT and the new text merges into it.
        cont = bool(body.get("continue"))
        # "Neu generieren" (17.12., Punkt 2): regenerate the last answer — the question
        # stays, only the answer is new. Admin: the server drops the old answer from
        # the chat file. Family handles it locally (it re-sends the question as a
        # normal send), so the flag never applies there.
        regen = bool(body.get("regenerate")) and not cont and not family
        # gear toggles (13.12., Topse): "Recherche" digs deeper in the web search,
        # "Ausfuehrlich" asks the model for a detailed, structured answer
        deep = bool(body.get("recherche"))
        verbose = bool(body.get("ausfuehrlich"))
        # "CJK-Filter" (13.12., Topse): Basalt's per-request script_filter "ban-cjk"
        # hard-bans CJK/Hangul tokens in the answer (Basalt >= 0.7.2, PR #1940); older
        # engines ignore the unknown field. Gated by _chat_cjk_on at the payload.
        cjk = bool(body.get("cjk_filter"))
        # "RAG" (17.12., Topse): per-chat toggle for the library search (action
        # row, next to Websuche). The checkbox defaults to checked and is sent
        # with every message, so unchecking it skips the search; clients that
        # never send the field keep the old behaviour (every question searches).
        rag_on = bool(body.get("rag", True))
        # RAG-Einstellungen (18.12., Topse): strict library mode ("Nur aus der
        # Bibliothek antworten", Idee 27) + source citation, both gear toggles
        # in the modes row. Strict mode also forces the search even when the
        # quick RAG gate is off - the toggle would otherwise lie about itself.
        rag_only = bool(body.get("rag_only"))
        quellen = bool(body.get("quellen"))
        u0 = None
        cid = ""      # admin chat id (set in the admin branch below; "" for family/new chats)
        la = None   # admin: the last assistant message being continued
        if not cont and not regen:
            user = _chat_clean_messages([{"role": "user", "content": body.get("message")}])
            if not user:
                self.send_json(400, {"ok": False, "message": tr("Leere Nachricht.", lang)})
                return
            u0 = user[0]
            u0["time"] = now_str()         # timestamp of the user message (17.12.)
            has_text = isinstance(u0["content"], str) and bool(u0["content"].strip())
            has_img = isinstance(u0["content"], list) and any(p.get("type") == "image_url" for p in u0["content"])
            if not has_text and not has_img:
                self.send_json(400, {"ok": False, "message": tr("Leere Nachricht.", lang)})
                return
        chat = None
        msgs: list = []
        if family:
            prompt = CHAT_FAMILY["system_prompt"]
            if prompt:
                msgs.append({"role": "system", "content": prompt})
            fblock = _memory_block_from(body.get("memory"))   # family memory lives in localStorage
            if fblock:
                msgs.append({"role": "system", "content": fblock})
            lim = CHAT_FAMILY["max_message_chars"]

            def _fam_cap(m: dict) -> dict:
                # markers become a plain system note; every text part respects the family limit
                if m.get("marker"):
                    return {"role": "system", "content": str(m.get("summary") or "")[:4000]}
                if isinstance(m["content"], str):
                    m["content"] = m["content"][:lim]
                elif isinstance(m["content"], list):
                    m["content"] = [(p if p.get("type") == "image_url"
                                     else {"type": "text", "text": str(p.get("text") or "")[:lim]})
                                    for p in m["content"]]
                return m

            for m in _chat_clean_messages(body.get("messages"))[-CHAT_FAMILY["context_messages"]:]:
                msgs.append(_fam_cap(m))
            if u0 is not None:
                _fam_cap(u0)   # the current question respects the same per-message limit
        else:
            cid = str(body.get("chat_id") or "")
            if cid:
                chat = chat_load(cid)
                if chat is None:
                    self.send_json(404, {"ok": False, "message": "not_found"})
                    abort_registration()
                    return
            regen_src = None   # regen: the context window gets everything BEFORE the question
            if regen:
                aidx, qidx = _chat_regen_pair(chat)
                if aidx is None or qidx is None:
                    self.send_json(400, {"ok": False, "code": "nothing_to_regenerate",
                                         "message": tr("Es gibt keine Antwort zum Neu-generieren.", lang)})
                    abort_registration()
                    return
                ml = chat["messages"]
                del ml[aidx]              # the old answer is out of the chat file
                u0 = ml[qidx]             # the question stays in the file (keeps its timestamp)
                regen_src = ml[:qidx]     # qidx < aidx, so the deletion above shifts nothing here
            sp = _chat_pick_prompt(chat)   # chat prompt > personal standard (gear) > bundled standard
            if sp:
                msgs.append({"role": "system", "content": sp})
            mem = memory_block()   # "Aus frueheren Gespraechen" from data/memory.json (new chats too)
            if mem:
                msgs.append({"role": "system", "content": mem})
            if chat:
                msgs.extend(_chat_window(regen_src if regen else (chat.get("messages") or [])))
            if cont:
                # the window must end with an assistant answer that can be continued
                if chat:
                    for m in reversed(chat.get("messages") or []):
                        if m.get("role") == "assistant" and str(m.get("content") or "").strip():
                            la = m
                            break
                if la is None:
                    self.send_json(400, {"ok": False, "code": "nothing_to_continue",
                                         "message": tr("Es gibt keine Antwort fortzusetzen.", lang)})
                    abort_registration()
                    return
        try:
            engine, base, model, headers = chat_engine_pick()
        except Exception:
            preparation_error()
            return
        if not base or not model:
            abort_registration()
            self.send_json(503, {"ok": False, "code": "no_model",
                                 "message": tr("Kein Modell geladen.", lang)})
            return

        # document attachment (txt/md/docx/pdf): extracted text goes in as a system block right
        # before the question. Not stored in the chat file - context for this one answer.
        # Family: the block is capped (CHAT_FAMILY doc_max_chars) so uploads cannot exceed
        # the family context limits (review 13.12.).
        doc = body.get("doc")
        pre_stop_check = lambda: run["event"].is_set()
        doc_big = None    # admin: (dname, head, search_block, rest, want_summary)
        if isinstance(doc, dict) and not run["event"].is_set():
            dname = str(doc.get("name") or "")[:120]
            derr_msg = {"bad_ext": "Dokument-Typ nicht unterstuetzt (erlaubt: txt, md, docx, pdf).",
                        "too_large": "Dokument zu gross (max. 2,5 MB).",
                        "unreadable": "Dokument konnte nicht gelesen werden.",
                        "no_text": "PDF enthaelt keinen Text (vielleicht ein Scan). "
                                   "Bitte als Foto anhaengen - das Modell kann Bilder lesen."}
            if family:
                try:
                    dblock, derr = _chat_doc_context(dname, doc.get("data"), family,
                                                     stop_check=pre_stop_check)
                except Exception:
                    preparation_error()
                    return
                if run["event"].is_set():
                    dblock, derr = "", None
                if derr:
                    abort_registration()
                    self.send_json(400, {"ok": False, "code": derr,
                                         "message": tr(derr_msg.get(derr, derr_msg["unreadable"]), lang)})
                    return
                if dblock:
                    msgs.append({"role": "system", "content": dblock})
            else:
                q = _chat_msg_text(u0) if u0 else ""
                try:
                    dtext, derr = chat_doc_extract(dname, doc.get("data"), cap=_CHAT_DOC_FULL,
                                                   stop_check=pre_stop_check)
                except Exception:
                    preparation_error()
                    return
                if run["event"].is_set():
                    dtext, derr = "", None
                if derr:
                    abort_registration()
                    self.send_json(400, {"ok": False, "code": derr,
                                         "message": tr(derr_msg.get(derr, derr_msg["unreadable"]), lang)})
                    return
                if dtext and not run["event"].is_set():
                    try:
                        head = dtext[:CHAT_DOC_MAX]
                        rest = dtext[CHAT_DOC_MAX:]
                        sblock, hit = _chat_doc_search(q, dtext, len(head))
                        if run["event"].is_set():
                            doc_big = None
                        else:
                            doc_big = (dname, head, sblock, rest,
                                       bool(rest) and (not hit or _chat_doc_wants_overview(q)))
                    except Exception:
                        preparation_error()
                        return

        # attachment archive (13.12., Topse): a follow-up question without a fresh
        # attachment can still reach what the chat folder holds - stored documents get
        # the same keyword search (small ones in full), one honest marker names
        # everything in the folder, images included. Skipped when this round brings
        # its own document (the fresh pipeline dominates) and for "Weiter".
        stored_msgs: list = []
        if not run["event"].is_set() and not family and not cont and cid and doc_big is None:
            try:
                # the previous user question (from the stored history, the current
                # round is not in it yet) gives a bare pick its search intent;
                # attach_pick is the UI's file selector and wins over name/ordinal
                prior_q = ""
                for m in reversed(chat.get("messages") or []):
                    if m.get("role") == "user" and str(m.get("content") or "").strip():
                        prior_q = _chat_msg_text(m)
                        break
                stored_msgs = chat_attach_blocks(cid, _chat_msg_text(u0) if u0 else "",
                                                 prior_q,
                                                 pick=str(body.get("attach_pick") or "")[:200],
                                                 stop_check=pre_stop_check)
                if run["event"].is_set():
                    stored_msgs = []
            except Exception:
                stored_msgs = []

        # Background machinery (18.12., Chat-Punkt 1): the run below lives in `_run` and the
        # worker thread; its events flow through a queue to this handler, which forwards them
        # to the SSE connection. A client that vanishes mid-run sets `detach`: an admin run
        # then keeps computing and saves the full answer (the UI reattaches via /api/chat/bg),
        # a family run aborts - nothing is stored server-side there anyway. CHAT_RUN owns
        # a fresh stop event, its owner and its starting role. The Stopp button posts
        # /api/chat/stop BEFORE aborting, so "user stopped" (discard) stays distinguishable
        # from "client vanished" (admin: go on).
        q: "queue.Queue" = queue.Queue()
        detach = threading.Event()
        job = None
        if not family and chat is not None:
            job = {"chat_id": cid, "question": (_chat_msg_text(u0) if u0 is not None else "")[:200],
                   "status": "running", "started": time.time(), "finished": None,
                   "tokens": None, "finish": None, "error": None}
            with CHAT_BG_LOCK:
                CHAT_BG_JOB = job

        def bg_set(**kw):
            if job is None:
                return
            with CHAT_BG_LOCK:
                job.update(kw)

        def emit(obj: dict) -> None:
            q.put(obj)

        def _run():
            def _stop_requested():
                return run["event"].is_set() or (detach.is_set() and family)

            def _stop_result():
                return {"stopped": True, "err": None, "tokens": None, "finish": None}

            if _stop_requested():
                return _stop_result()
            # identity + question go in only after the engine is known (the identity
            # line names the active model); the web-search block below inserts its
            # hits right before the question again.
            # judge context (13.12.): the last conversation messages, so a short
            # follow-up ("und in Muenchen?") inherits the parent question's need for
            # current information. Built before identity/date lines go in.
            judge_ctx = ""
            if not cont:
                _hist = [m for m in msgs if m.get("role") in ("user", "assistant")]
                judge_ctx = "\n".join(("Du: " if m["role"] == "user" else "Assistent: ")
                                      + _chat_msg_text(m)[:200] for m in _hist[-4:])
            msgs.append(_chat_identity_line(engine, model))
            msgs.append(_chat_date_line())   # the model answered "Datum nicht bekannt" without it
            if u0 is not None and _chat_german_like(_chat_msg_text(u0)):
                # rule 1 alone leaked English tokens into German answers (live test 13.12.)
                msgs.append({"role": "system", "content": "Antworte auf Deutsch."})
            if verbose:
                # "Ausfuehrlich": overrides the short-and-clear rule of the standard prompt
                msgs.append({"role": "system", "content": CHAT_VERBOSE_PROMPT})
            if rag_only and not cont:
                # strict library mode (18.12.): only the Wissens-Treffer may answer
                msgs.append({"role": "system", "content": CHAT_RAG_ONLY_PROMPT})
            if quellen and not cont:
                # "Antworten mit Quellenangabe" (18.12.): cite doc + page from the hits
                msgs.append({"role": "system", "content": CHAT_QUELLEN_PROMPT})
            if cont:
                msgs.append({"role": "system", "content": CHAT_CONTINUE_PROMPT})
            else:
                msgs.append(u0)
            t_start = time.time()
            first = last = None
            first_any = None   # first chunk of any kind (thinking counts, 17.12.)
            usage_tokens = None
            chunks = 0
            answer: list[str] = []

            emit({"type": "meta", "engine": engine, "model": model, "run_id": run["run_id"],
                  "t_start": int(t_start * 1000)})
            # large admin document (13.12.): head verbatim + search hits from the remainder
            # + chunk summary of the remainder when the question asks for the gist or the
            # search found nothing. An honest marker tells the model exactly what is visible
            # so it never claims more (or less) than it got.
            if doc_big:
                dname, head, sblock, rest, want = doc_big
                sumtxt, covered = None, 0
                if want:
                    if _stop_requested():
                        return _stop_result()
                    emit({"type": "progress", "text": tr("Dokument wird zusammengefasst", lang)})
                    sumtxt, covered = _chat_doc_summarize_rest(
                        rest, base, model, headers, run=run, stop_check=_stop_requested)
                    if _stop_requested():
                        return _stop_result()
                msgs.insert(-1, {"role": "system", "content": "Dokument-Anhang: " + dname + "\n" + head})
                if sblock:
                    msgs.insert(-1, {"role": "system", "content": sblock})
                if sumtxt:
                    msgs.insert(-1, {"role": "system",
                                     "content": "Zusammenfassung des uebrigen Dokuments:\n" + sumtxt})
                total = len(head) + len(rest)
                if rest:
                    mk = ("[Dokument-Anhang %s: %d Zeichen insgesamt. Sichtbar: Kopf (%d)"
                          % (dname, total, len(head)))
                    if sblock:
                        mk += ", Suchtreffer (%d)" % len(sblock)
                    if sumtxt:
                        mk += ", Zusammenfassung von %d von %d Zeichen des Rests" % (covered, len(rest))
                    else:
                        mk += "; der Rest (%d Zeichen) liegt nicht im Kontext" % len(rest)
                    mk += "]"
                else:
                    mk = "[Dokument-Anhang %s: vollstaendig im Kontext (%d Zeichen)]" % (dname, total)
                msgs.insert(-1, {"role": "system", "content": mk})
            # attachment archive (13.12.): stored documents from earlier rounds and the
            # honest marker line go in right before the question, same slot as doc_big.
            for sm in stored_msgs:
                msgs.insert(-1, sm)
            # RAG / "Bibliothek" (plan T5, 16.12.; Weg B, 18.12.): EINE gemeinsame
            # Bibliothek fuer alle Chats - die Suche deckt sie ganz (admin) bzw. den
            # freigegebenen Teil (familie). Die Treffer kommen als Kontextblock direkt
            # vor die Frage. Jeder Fehler bleibt fuer die Antwort leise: die
            # Bibliothek ist eine Verstaerkung, der Chat darf nie von ihr abhaengen.
            if _stop_requested():
                return _stop_result()
            if RAG_ON and (rag_on or rag_only) and not cont and u0 is not None:
                try:
                    q_rag = _chat_msg_text(u0).strip()
                    if q_rag and rag_helper_ready():
                        if _stop_requested():
                            return _stop_result()
                        emit({"type": "progress", "text": tr("Bibliothek durchsucht", lang)})
                        scope = rag_scope_docs("family" if family else "admin")
                        if _stop_requested():
                            return _stop_result()
                        search_kw = {"stop_check": _stop_requested}
                        hits = rag_search(q_rag, scope, **search_kw)
                        if _stop_requested():
                            return _stop_result()
                        if hits:
                            msgs.insert(-1, {"role": "system",
                                             "content": _rag_context_block(q_rag, hits)})
                        emit({"type": "rag", "hits": len(hits)})
                except RagHelperError as e:
                    emit({"type": "rag", "hits": 0, "message": _rag_error_text(e)})
                except Exception:
                    pass
            # web search (plan T4): the model first judges whether the question needs
            # current information at all — greetings and small talk skip the search
            # silently. When it does, chat_search_rounds (Ideen 1+4) searches up to
            # CHAT_SEARCH_MAX_ROUNDS rounds and reads the top hits in full. The hits +
            # full texts become context blocks right before the user question; a
            # "websearch" SSE event tells the client the hit count, no hits, or the
            # clear SearXNG error message.
            ws_info = None
            if body.get("web_search") and not cont:
                query = _chat_msg_text(u0).strip()
                if query:
                    if _stop_requested():
                        return _stop_result()
                    emit({"type": "progress", "text": tr("Pruefe Frage", lang)})
                    needs_search = chat_search_judge(
                        query, base, model, headers, context=judge_ctx,
                        run=run, stop_check=_stop_requested)
                    if _stop_requested():
                        return _stop_result()
                    if needs_search:
                        ws_info = chat_search_rounds(
                            query, base, model, headers, lang, emit, deep=deep,
                            run=run, stop_check=_stop_requested)
                        if _stop_requested():
                            return _stop_result()
                        hits, werr, articles = ws_info
                        if hits:
                            block = "Websuche (lokal) zur Frage: " + query[:200] + "\n" + "\n".join(
                                f"{i}. {r['title']} - {r['url']}" + (f" ({r['date']})" if r.get("date") else "")
                                + (f"\n   {r['snippet']}" if r["snippet"] else "")
                                for i, r in enumerate(hits, 1))
                            msgs.insert(-1, {"role": "system", "content": block[:4000]})
                            if articles:
                                msgs.insert(-1, {"role": "system",
                                                 "content": "Volltexte der Suchtreffer:\n" + articles})
                        if hits:
                            emit({"type": "websearch", "hits": len(hits),
                                      "sources": _chat_clean_sources(hits)})
                        elif werr == "unavailable":
                            emit({"type": "websearch", "hits": 0,
                                      "message": tr("Websuche nicht verfuegbar: SearXNG antwortet nicht.", lang)})
                        elif werr == "json_disabled":
                            emit({"type": "websearch", "hits": 0,
                                      "message": tr("Websuche braucht das json-Format in SearXNG "
                                                    "(in der SearXNG-Config aktivieren).", lang)})
                        elif werr == "all_excluded":
                            emit({"type": "websearch", "hits": 0,
                                      "message": tr("Alle Suchtreffer waren ausgeschlossen.", lang)})
                        else:
                            emit({"type": "websearch", "hits": 0,
                                      "message": tr("Websuche brachte keine Treffer.", lang)})
            if _stop_requested():
                return _stop_result()
            payload = {"model": model, "stream": True, "stream_options": {"include_usage": True},
                       "messages": msgs}
            if family:
                payload["max_tokens"] = (CHAT_FAMILY_VERBOSE_TOKENS if verbose
                                         else CHAT_FAMILY["max_answer_tokens"])
            else:
                # the gear's temperature slider (0.0-1.5); unset -> the model's own default
                temp = chat_settings_get()["temperature"]
                if temp is not None:
                    payload["temperature"] = temp
            # CJK-Filter (13.12.): Basalt bans CJK/Hangul tokens per request, but only
            # for German-like questions - a genuine Chinese question keeps its answer.
            if cjk and _chat_cjk_on(msgs):
                payload["script_filter"] = "ban-cjk"
            req = urllib.request.Request(base + "/v1/chat/completions",
                                         data=json.dumps(payload).encode("utf-8"),
                                         headers={**headers, "Content-Type": "application/json"},
                                         method="POST")
            emit({"type": "progress", "text": tr("Antwort schreiben", lang)})
            t_model = time.time()   # ttft stays a pure model stat: judge + search time out
            stopped = False
            err_msg = None          # error text for the background job (18.12., Punkt 1)
            finish = None           # "length" when the answer hit max_tokens -> "Weiter" offers
            r = None
            open_cancel = threading.Event()
            open_q: "queue.Queue" = queue.Queue()

            # urlopen can wait for headers longer than the stop event. Open in a
            # daemon thread and let this worker wait in short intervals instead.
            def _open_response():
                try:
                    response = urllib.request.urlopen(req, timeout=300)
                except Exception as e:
                    with CHAT_RUN_LOCK:
                        if not open_cancel.is_set():
                            open_q.put(("error", e))
                    return
                with CHAT_RUN_LOCK:
                    if (open_cancel.is_set() or run["event"].is_set()
                            or (detach.is_set() and family)):
                        close = True
                    else:
                        open_q.put(("response", response))
                        close = False
                if close:
                    try:
                        response.close()
                    except Exception:
                        pass

            def _cancel_open():
                with CHAT_RUN_LOCK:
                    open_cancel.set()
                    pending = []
                    while True:
                        try:
                            pending.append(open_q.get_nowait())
                        except queue.Empty:
                            break
                for kind, value in pending:
                    if kind == "response":
                        try:
                            value.close()
                        except Exception:
                            pass

            try:
                if run["event"].is_set():
                    raise _ChatStopped()
                threading.Thread(target=_open_response, daemon=True,
                                 name="chat-open").start()
                while True:
                    if run["event"].is_set() or (detach.is_set() and family):
                        _cancel_open()
                        raise _ChatStopped()
                    try:
                        kind, value = open_q.get(timeout=0.1)
                        break
                    except queue.Empty:
                        continue
                if kind == "error":
                    raise value
                r = value
                with CHAT_RUN_LOCK:
                    if (run["event"].is_set() or (detach.is_set() and family)
                            or open_cancel.is_set()):
                        try:
                            r.close()
                        except Exception:
                            pass
                        raise _ChatStopped()
                    run["response"] = r
                with r:
                    for raw in r:
                        # 18.12., Chat-Punkt 1: ein echter Stopp (Stopp-Knopf ->
                        # /api/chat/stop) verwirft den Lauf; ein verschwundener Client
                        # (detach) bricht nur Familien-Laeufe ab - Admin-Laeufe rechnen
                        # weiter und speichern im Hintergrund.
                        if run["event"].is_set() or (detach.is_set() and family):
                            stopped = True
                            break
                        line = raw.decode("utf-8", "replace").strip()
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            obj = json.loads(data)
                        except Exception:
                            continue
                        if obj.get("usage") and obj["usage"].get("completion_tokens"):
                            usage_tokens = int(obj["usage"]["completion_tokens"]) or None
                        for ch in obj.get("choices") or []:
                            if ch.get("finish_reason"):
                                finish = ch["finish_reason"]
                            d = ch.get("delta") or {}
                            rt = d.get("reasoning_content") or d.get("reasoning")
                            if rt:
                                chunks += 1                     # thinking is tokens too (17.12.)
                                if first_any is None:
                                    first_any = time.time()
                                emit({"type": "reasoning", "text": rt})
                            if d.get("content"):
                                chunks += 1
                                last = time.time()
                                if first is None:
                                    first = last
                                if first_any is None:
                                    first_any = last
                                answer.append(d["content"])
                                emit({"type": "token", "text": d["content"]})
            except _ChatStopped:
                stopped = True
            except Exception as e:
                # the upstream connection failed (engine down, HTTP error, ...): the run is
                # stopped and nothing is saved. A vanished CLIENT no longer lands here -
                # the worker never writes to the socket (18.12., Chat-Punkt 1).
                stopped = True
                if run["event"].is_set():
                    err_msg = None       # explicit stop: closing the response is expected
                else:
                    err_msg = type(e).__name__
                    if isinstance(e, urllib.error.HTTPError):
                        err_msg += f" (HTTP {e.code})"
                    emit({"type": "error", "message": err_msg})
            finally:
                _cancel_open()
                with CHAT_RUN_LOCK:
                    if r is not None and run.get("response") is r:
                        run["response"] = None
            text = "".join(answer)
            tokens = usage_tokens if usage_tokens is not None else (chunks or None)
            if not stopped and _stop_requested():
                stopped = True   # Stopp kam mit dem letzten Chunk: verwerfen, nicht speichern
            if not stopped:
                # 17.12.: the speed covers the whole completion - thinking chunks are
                # counted in the tokens AND in the window (first generated chunk ..
                # last answer chunk), so numerator and denominator match
                gen_start = first_any if first_any is not None else first
                tok_s = _chat_speed(tokens, gen_start, last)
                # admin: append user + answer to the chat file (clean runs only)
                if chat is not None and text:
                    if _stop_requested():
                        return _stop_result()
                    if cont:
                        # seamless merge into the continued answer: the cut happened
                        # mid-sentence/mid-word, so no separator between the parts
                        la["content"] = str(la.get("content") or "") + text
                        la["time"] = now_str()   # the continuation just happened (17.12.)
                    else:
                        if not regen:
                            chat["messages"].append(u0)   # regen: the question is already in the file
                        am = {"role": "assistant", "content": text, "time": now_str()}
                        if ws_info and ws_info[0]:
                            am["sources"] = _chat_clean_sources(ws_info[0])
                        chat["messages"].append(am)
                    chat["updated"] = now_str()
                    if not cont and not chat.get("title"):
                        # model-named topic first (Strata-style), truncated question as
                        # fallback; a title another chat owns gets a time appended (plan T6)
                        if _stop_requested():
                            return _stop_result()
                        suggested = chat_title_suggest(
                            _chat_msg_text(u0), base, model, headers,
                            run=run, stop_check=_stop_requested)
                        if _stop_requested():
                            return _stop_result()
                        chat["title"] = chat_auto_title(
                            cid, _chat_msg_text(u0), suggested)
                    # auto-compact at ~85 % of the window, then send a marker event (plan T3)
                    if _stop_requested():
                        return _stop_result()
                    saved = False
                    real = [m for m in chat["messages"] if not m.get("marker")]
                    if (len(real) >= CHAT_MAX_MESSAGES * CHAT_SUMMARY_AT
                            or sum(len(_chat_msg_text(m)) for m in real) >= CHAT_MAX_CHARS * CHAT_SUMMARY_AT):
                        try:
                            if _stop_requested():
                                return _stop_result()
                            summary = chat_summarize(
                                chat["messages"], run=run, stop_check=_stop_requested)
                        except Exception:
                            # Summary generation is optional. A normal final save can
                            # still finish when this enrichment fails.
                            if _stop_requested():
                                return _stop_result()
                            summary = None
                        if _stop_requested():
                            return _stop_result()
                        if summary:
                            try:
                                if chat_apply_summary(
                                        chat, summary, run=run, stop_check=_stop_requested):
                                    saved = True
                                    emit({"type": "marker", "summary": summary[:4000]})
                            except Exception as e:
                                # A compaction write failure is a real run failure. Do
                                # not hide it and then report a successful final save.
                                if _stop_requested():
                                    return _stop_result()
                                err_msg = type(e).__name__
                                emit({"type": "error", "message": err_msg})
                                return {"stopped": True, "err": err_msg,
                                        "tokens": tokens, "finish": finish}
                    if not saved and _stop_requested():
                        return _stop_result()
                    if not saved:
                        try:
                            saved = _chat_save_run(chat, run, _stop_requested)
                        except Exception as e:
                            if _stop_requested():
                                return _stop_result()
                            err_msg = type(e).__name__
                            emit({"type": "error", "message": err_msg})
                            return {"stopped": True, "err": err_msg,
                                    "tokens": tokens, "finish": finish}
                        if not saved and _stop_requested():
                            return _stop_result()
                    if not cont:
                        # attachment archive (13.12.): this round's attachments go into
                        # the chat folder, so later questions in the same chat find them
                        # again (chat_attach_blocks). Best effort - a storage problem
                        # never breaks the chat.
                        try:
                            chat_store_attachments(cid, doc, u0)
                        except Exception:
                            pass
                # The successful final save happens before this confirmation. A save
                # error returned above therefore can never be shown as a finished run.
                # Also gate runs without a server-side save (family or empty answer),
                # so an accepted stop can never be followed by a successful done.
                if not _chat_begin_final_done(run, _stop_requested):
                    return _stop_result()
                emit({"type": "done", "tokens": tokens, "tok_s": tok_s,
                      "approx": usage_tokens is None, "engine": engine, "model": model,
                      "finish": finish,
                      "ttft_ms": int((first - t_model) * 1000) if first is not None else None})
            return {"stopped": stopped, "err": err_msg, "tokens": tokens, "finish": finish}

        def worker():
            res = None
            try:
                res = _run()
            except Exception as e:
                # a crash inside the run must never leave the job "running" nor leak the lock
                res = {"stopped": True, "err": type(e).__name__, "tokens": None, "finish": None}
            stopped = bool((res or {}).get("stopped"))
            status = _chat_run_finish(run, stopped)
            bg_set(status=status,
                   finished=time.time(),
                   tokens=(res or {}).get("tokens"),
                   finish=(res or {}).get("finish"),
                   error=(res or {}).get("err"))
            CHAT_LOCK.release()
            q.put({"__end__": True})

        try:
            worker_thread = threading.Thread(target=worker, daemon=True, name="chat-run")
            # Set handoff before start: even an instantly finishing worker must not
            # race the outer cleanup and release CHAT_LOCK twice.
            run["handoff"] = True
            worker_thread.start()
        except Exception:
            run["handoff"] = False
            abort_registration()
            bg_set(status="error", error="thread_start", finished=time.time())
            self.send_json(500, {"ok": False,
                                 "message": tr("Der Chat-Lauf konnte nicht starten.", lang)})
            return
        # SSE starts here (13.12.): frames and heartbeats flow while the judge, the search
        # and the article reads still work - the phone stays connected (Idee 2) and the
        # user sees what happens (Idee 3). 18.12., Chat-Punkt 1: the frames come from the
        # worker's queue, so a vanished client no longer kills the run.
        detached = False

        def _client_detached():
            nonlocal detached
            detached = True
            detach.set()
            beat_stop = getattr(self, "_sse_beat_stop", None)
            if beat_stop is not None:
                beat_stop.set()
            if family:
                # A blocked response iterator cannot see the detach event until another
                # chunk arrives. Close it here so a vanished family client really aborts.
                with CHAT_RUN_LOCK:
                    response = run.get("response")
                if response is not None:
                    try:
                        response.close()
                    except Exception:
                        pass

        try:
            self.send_sse_start()
            self._sse_beats_start(_client_detached)
        except Exception:
            # The worker is already running. A stream start failure is a vanished
            # client: family runs abort, admin runs continue in the background.
            _client_detached()
            return
        while True:
            obj = q.get()
            if obj.get("__end__"):
                break
            if detached:
                continue      # client gone: drain the queue while the worker runs on
            if obj.get("type") == "done":
                # Stop the heartbeat before done, not after the queue has drained.
                # sse() rechecks this event under the socket lock as well.
                beat_stop = getattr(self, "_sse_beat_stop", None)
                if beat_stop is not None:
                    beat_stop.set()
            try:
                self.sse(obj)
            except Exception:
                # 18.12., Chat-Punkt 1: the client vanished mid-stream (phone locked,
                # Wi-Fi dropped). Admin: the worker keeps computing and saves; family:
                # `detach` aborts the upstream run (nothing is stored server-side).
                _client_detached()
        self._sse_beat_stop.set()   # no heartbeats during done/save/title (Idee 2)

    def chat_summarize_ep(self, body: dict, ctx: dict, lang: str) -> None:
        """POST /api/chat/summarize (plan T3): the manual "summarize" button. Admin: the
        server-side chat is summarized and saved. Family: the client-sent context is
        summarized and only the text is returned (the client stores it in localStorage)."""
        if not chat_allowed(ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        family = ctx_role(ctx) != "admin"
        chat = None
        cid = ""
        if family:
            msgs = _chat_clean_messages(body.get("messages"))
        else:
            cid = str(body.get("chat_id") or "")
            chat = chat_load(cid) if cid else None
            if not chat:
                self.send_json(404, {"ok": False, "message": "not_found"})
                return
            msgs = chat.get("messages") or []
        if not chat_has_old(msgs):
            self.send_json(400, {"ok": False, "message": tr("Nichts zusammenzufassen.", lang)})
            return
        if not CHAT_LOCK.acquire(blocking=False):
            self.send_json(409, {"ok": False, "code": "busy",
                                 "message": tr("Belegt: erst die laufende Antwort abwarten oder stoppen.", lang)})
            return
        try:
            summary = chat_summarize(msgs)
        finally:
            CHAT_LOCK.release()
        if not summary:
            self.send_json(502, {"ok": False, "message": tr("Zusammenfassung fehlgeschlagen.", lang)})
            return
        if family:
            self.send_json(200, {"ok": True, "summary": summary[:4000], "saved": False})
            return
        try:
            chat_apply_summary(chat, summary)
        except Exception:
            self.send_json(500, {"ok": False, "message": tr("Zusammenfassung fehlgeschlagen.", lang)})
            return
        self.send_json(200, {"ok": True, "summary": summary[:4000], "saved": True, "chat": chat})

    def chat_sum_msg_ep(self, body: dict, ctx: dict, lang: str) -> None:
        """POST /api/chat/sum-msg: a one/two-sentence summary of a single assistant
        message (the button under the answer). Admin: stored as sum_short on the
        message (never part of the model context). Family: client-sent text, the
        summary is only returned (the client keeps it in localStorage)."""
        if not chat_allowed(ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        family = ctx_role(ctx) != "admin"
        chat = None
        idx = -1
        if family:
            text = str(body.get("text") or "")[:CHAT_MSG_MAX_CHARS]
        else:
            cid = str(body.get("chat_id") or "")
            chat = chat_load(cid) if cid else None
            if not chat:
                self.send_json(404, {"ok": False, "message": "not_found"})
                return
            try:
                idx = int(body.get("index"))
            except (TypeError, ValueError):
                idx = -1
            msgs = chat.get("messages") or []
            if not 0 <= idx < len(msgs):
                self.send_json(400, {"ok": False, "message": tr("Nachricht nicht gefunden.", lang)})
                return
            m = msgs[idx]
            if m.get("role") != "assistant" or m.get("marker"):
                self.send_json(400, {"ok": False, "message": tr("Nachricht nicht gefunden.", lang)})
                return
            text = _chat_msg_text(m)
        if not text.strip():
            self.send_json(400, {"ok": False, "message": tr("Nichts zusammenzufassen.", lang)})
            return
        if not CHAT_LOCK.acquire(blocking=False):
            self.send_json(409, {"ok": False, "code": "busy",
                                 "message": tr("Belegt: erst die laufende Antwort abwarten oder stoppen.", lang)})
            return
        try:
            summary = chat_sum_short(text)
        finally:
            CHAT_LOCK.release()
        if not summary:
            self.send_json(502, {"ok": False, "message": tr("Zusammenfassung fehlgeschlagen.", lang)})
            return
        if family:
            self.send_json(200, {"ok": True, "summary": summary[:1000], "saved": False})
            return
        chat["messages"][idx]["sum_short"] = summary[:1000]
        chat["updated"] = now_str()
        chat_save(chat)
        self.send_json(200, {"ok": True, "summary": summary[:1000], "saved": True})

    def chat_followups_ep(self, body: dict, ctx: dict, lang: str) -> None:
        """POST /api/chat/followups: 2-3 follow-up questions shown as chips under the last
        answer (gear-menu toggle, 18.12.). Admin: the context comes from the stored chat.
        Family: the client sends the recent messages. Sugar, not an action: no engine or
        model trouble simply returns an empty list."""
        if not chat_allowed(ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        family = ctx_role(ctx) != "admin"
        if family:
            msgs = _chat_clean_messages(body.get("messages"))
        else:
            cid = str(body.get("chat_id") or "")
            chat = chat_load(cid) if cid else None
            if not chat:
                self.send_json(404, {"ok": False, "message": "not_found"})
                return
            msgs = chat.get("messages") or []
        if not CHAT_LOCK.acquire(blocking=False):
            self.send_json(409, {"ok": False, "code": "busy",
                                 "message": tr("Belegt: erst die laufende Antwort abwarten oder stoppen.", lang)})
            return
        try:
            followups = chat_followups(msgs)
        finally:
            CHAT_LOCK.release()
        self.send_json(200, {"ok": True, "followups": followups})

    def chat_mem_suggest_ep(self, body: dict, ctx: dict, lang: str) -> None:
        """POST /api/chat/memory-suggest: the "Memory" button under an AI answer. The model
        distils the message into one or two sentences to remember. Nothing is stored here -
        the client shows the suggestion; saving goes through /api/chat/memory-save (admin) or
        stays in localStorage (family). No model or nothing worth remembering: an empty
        suggestion, the client then lets the user write the entry themselves."""
        if not chat_allowed(ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        family = ctx_role(ctx) != "admin"
        if family:
            text = str(body.get("text") or "")[:CHAT_SUMMARY_MAX_IN]
        else:
            cid = str(body.get("chat_id") or "")
            chat = chat_load(cid) if cid else None
            if not chat:
                self.send_json(404, {"ok": False, "message": "not_found"})
                return
            try:
                idx = int(body.get("index"))
            except (TypeError, ValueError):
                idx = -1
            msgs = chat.get("messages") or []
            if not 0 <= idx < len(msgs):
                self.send_json(400, {"ok": False, "message": tr("Nachricht nicht gefunden.", lang)})
                return
            m = msgs[idx]
            if m.get("role") != "assistant" or m.get("marker"):
                self.send_json(400, {"ok": False, "message": tr("Nachricht nicht gefunden.", lang)})
                return
            text = _chat_msg_text(m)
        if not text.strip():
            self.send_json(400, {"ok": False, "message": tr("Kein Text zum Merken.", lang)})
            return
        if not CHAT_LOCK.acquire(blocking=False):
            self.send_json(409, {"ok": False, "code": "busy",
                                 "message": tr("Belegt: erst die laufende Antwort abwarten oder stoppen.", lang)})
            return
        try:
            suggestion = chat_memory_suggest(text)
        finally:
            CHAT_LOCK.release()
        self.send_json(200, {"ok": True, "suggestion": suggestion or ""})

    def chat_mem_save_ep(self, body: dict, ctx: dict, lang: str) -> None:
        """POST /api/chat/memory-save (admin only): one entry into data/memory.json, with the
        chat id as its source. Family devices keep their entries in localStorage and never
        call this."""
        if not chat_allowed(ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        if ctx_role(ctx) != "admin":
            self.send_json(403, {"ok": False, "message": tr("Nur der Admin kann Memory speichern.", lang)})
            return
        text = str(body.get("text") or "").strip()[:MEMORY_ENTRY_MAX]
        if not text:
            self.send_json(400, {"ok": False, "message": tr("Leerer Memory-Text.", lang)})
            return
        cid = str(body.get("chat_id") or "")
        entry = memory_add(text, cid if chat_id_ok(cid) else "")
        self.send_json(200, {"ok": True, "entry": entry})

    def chat_websearch_ep(self, body: dict, ctx: dict, lang: str) -> None:
        """POST /api/chat/websearch (plan T4): the local SearXNG JSON API relay for the
        chat's web-search switch. Errors and empty results are reported clearly."""
        if not chat_allowed(ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        q = str(body.get("q") or body.get("query") or "")[:300]
        if not q.strip():
            self.send_json(400, {"ok": False, "message": tr("Frage fehlt.", lang)})
            return
        hits, err = chat_websearch(q)
        if err == "unavailable":
            self.send_json(502, {"ok": False,
                                 "message": tr("Websuche nicht verfuegbar: SearXNG antwortet nicht.", lang)})
            return
        if err == "json_disabled":
            self.send_json(502, {"ok": False,
                                 "message": tr("Websuche braucht das json-Format in SearXNG "
                                               "(in der SearXNG-Config aktivieren).", lang)})
            return
        if err == "all_excluded":
            self.send_json(200, {"ok": False,
                                 "message": tr("Alle Suchtreffer waren ausgeschlossen.", lang)})
            return
        if not hits:
            self.send_json(200, {"ok": False, "message": tr("Websuche brachte keine Treffer.", lang)})
            return
        self.send_json(200, {"ok": True, "results": hits})

    def chat_transcribe_ep(self, body: dict, ctx: dict, lang: str) -> None:
        """POST /api/chat/transcribe (admin only): local speech-to-text (16.12.). The Phone
        records with MediaRecorder and sends the audio as base64; a subprocess runs the
        configured faster-whisper venv (templates/whisper/transcribe.py). Local only: the
        audio file is written to a temp file, transcribed, and deleted right after."""
        if not chat_allowed(ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        if ctx_role(ctx) != "admin":
            self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
            return
        if not whisper_ready():
            self.send_json(503, {"ok": False, "code": "whisper_missing",
                                 "message": tr("Spracherkennung ist nicht eingerichtet.", lang)})
            return
        audio = str(body.get("audio") or "")
        # encoded length first, so an oversized upload is rejected before any decode work
        if len(audio) > 4 * ((WHISPER_MAX_BYTES + 2) // 3) + 8:
            self.send_json(400, {"ok": False, "code": "too_large",
                                 "message": tr("Aufnahme zu gross.", lang)})
            return
        try:
            raw = base64.b64decode(audio, validate=True)
        except Exception:
            raw = b""
        if not raw or len(raw) > WHISPER_MAX_BYTES:
            self.send_json(400, {"ok": False, "code": "too_large",
                                 "message": tr("Aufnahme zu gross.", lang)})
            return
        ext = re.sub(r"[^a-z0-9]", "", str(body.get("ext") or "").lower())[:5] or "webm"
        tmp = None
        try:
            fd, tmp = tempfile.mkstemp(prefix="locaidash-voice-", suffix="." + ext)
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
            cmd = [str(WHISPER_PY), str(WHISPER_SCRIPT), "--audio", tmp, "--model", WHISPER_MODEL]
            if _wh_models:
                cmd += ["--model-dir", str(WHISPER_MODELS)]
            if WHISPER_LANG:
                cmd += ["--language", WHISPER_LANG]
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=WHISPER_TIMEOUT, creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            log_action(f"chat_transcribe: Zeitueberschreitung nach {WHISPER_TIMEOUT}s")
            self.send_json(504, {"ok": False, "code": "timeout",
                                 "message": tr("Umschreiben hat zu gedauert.", lang)})
            return
        except OSError as e:
            log_action(f"chat_transcribe: Whisper-Prozess nicht startbar: {e}")
            self.send_json(500, {"ok": False, "code": "failed",
                                 "message": tr("Umschreiben fehlgeschlagen.", lang)})
            return
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        try:
            res = json.loads((r.stdout or "").strip().splitlines()[-1])
        except Exception:
            res = {}
        if res.get("ok"):
            text = str(res.get("text") or "").strip()
            log_action(f"chat_transcribe: ok ({len(text)} Zeichen)")
            self.send_json(200, {"ok": True, "text": text})
            return
        code = str(res.get("error") or "failed")
        if code not in ("no_speech", "failed"):
            code = "failed"
        # stderr of the subprocess (one line) — without this the failure stays blind
        err_tail = " ".join(str(r.stderr or "").split())[-400:]
        log_action(f"chat_transcribe: {code} (Exit {r.returncode}) {err_tail}".rstrip())
        self.send_json(500, {"ok": False, "code": code,
                             "message": tr({"no_speech": "Kein Text verstanden.",
                                            "failed": "Umschreiben fehlgeschlagen."}[code], lang)})

    def rag_upload_ep(self, ctx: dict, lang: str, body_raw: bytes) -> None:
        """POST /api/rag/upload?name=<urlencoded>&folder=<thema> (admin only): the raw
        document body. Weg B (18.12.): EACH upload lands in the ONE shared library
        (data/rag/bibliothek); the optional 'folder' is a theme subfolder (created on
        demand). One DB row as 'queued', then the index worker seam (T4)."""
        if not RAG_ON:
            self.send_json(403, {"ok": False, "code": "rag_off",
                                 "message": tr("Die Bibliothek ist nicht eingerichtet (config: chat.rag).", lang)})
            return
        q = parse_qs(urlsplit(self.path).query)
        name = rag_doc_safe_name((q.get("name") or [""])[0])
        if not name or not rag_doc_ext_ok(name):
            self.send_json(400, {"ok": False, "code": "bad_ext",
                                 "message": tr("Dokument-Typ nicht unterstuetzt (erlaubt: pdf, txt, md, docx, htm, html, jpg, png, webp, bmp, gif).", lang)})
            return
        # Themen-Unterordner (Weg B): optional, sanitisiert - ein unpassender Pfad wird
        # zu '' (Bibliothekswurzel) statt zu einem Fehler
        folder_rel = _rag_safe_relpath((q.get("folder") or [""])[0])
        limit = RAG_MAX_UPLOAD_MB * 1024 * 1024
        if not body_raw:
            self.send_json(400, {"ok": False, "code": "empty_body",
                                 "message": tr("Leerer Upload.", lang)})
            return
        if len(body_raw) > limit:
            # defensive: do_POST rejected an oversized Content-Length before reading already
            self.close_connection = True
            self.send_json(413, {"ok": False, "code": "too_large",
                                 "message": tr(f"Dokument zu gross (max. {RAG_MAX_UPLOAD_MB} MB).", lang)})
            return
        try:
            base_dir = RAG_LIB_DIR
            if folder_rel:                          # Themen-Unterordner anlegen
                base_dir = RAG_LIB_DIR.joinpath(*folder_rel.split("/"))
            base_dir.mkdir(parents=True, exist_ok=True)
            dest = _rag_free_path(base_dir, name)
            dest.write_bytes(body_raw)
        except OSError:
            log_action(f"rag_upload: schreiben fehlgeschlagen ({name})")
            self.send_json(500, {"ok": False, "code": "write_failed",
                                 "message": tr("Datei liess sich nicht speichern.", lang)})
            return
        rag_db_init()
        conn = rag_db_conn()
        try:
            cur = conn.execute(
                "INSERT INTO documents (name, path, kind, folder, size, status)"
                " VALUES (?,?,'library',?,?,'queued')",
                (name, str(dest), folder_rel, len(body_raw)))
            conn.commit()
            doc_id = cur.lastrowid
        finally:
            conn.close()
        log_action(f"rag_upload: {name} queued ({len(body_raw)} Bytes)")
        rag_index_enqueue(doc_id)
        self.send_json(200, {"ok": True, "doc_id": doc_id})

    def rag_import_ep(self, ctx: dict, lang: str, body: dict) -> None:
        """POST /api/rag/import (admin only, small JSON body {path, folder}): Weg B
        (Idee 23b, 18.12.) - ein Ordnerpfad vom Server-PC wird hier durchlaufen und jedes
        erlaubte Dokument wird in die EINE gemeinsame Bibliothek kopiert; die
        Unterordner-Struktur bleibt erhalten, das optionale 'folder' ist ein Themen-
        Unterordner. Es wird nichts durch den Browser hochgeladen: die Dateien bleiben
        am PC. Jede Kopie merkt sich ihre Quelle (source + source_mtime), damit ein
        spaeterer Bibliotheks-Scan weiss, was unveraendert ist. Grenzen: nur erlaubte
        Endungen, Pro-Datei-Limit (max_upload_mb), RAG_IMPORT_MAX_FILES Stueck, keine
        symlinks. Antwort: {ok, imported, skipped, failed, doc_ids} - die UI pollt die
        Dokument-Status."""
        if not RAG_ON:
            self.send_json(403, {"ok": False, "code": "rag_off",
                                 "message": tr("Die Bibliothek ist nicht eingerichtet (config: chat.rag).", lang)})
            return
        raw = str(body.get("path") or "").strip()
        if not raw:
            self.send_json(400, {"ok": False, "code": "bad_path",
                                 "message": tr("Bitte einen Ordnerpfad angeben.", lang)})
            return
        try:
            src = Path(raw).expanduser().resolve()
        except (OSError, ValueError):
            src = None
        if src is None or not src.is_dir():
            self.send_json(400, {"ok": False, "code": "bad_path",
                                 "message": tr("Ordner nicht gefunden.", lang)})
            return
        thema = _rag_safe_relpath(str(body.get("folder") or ""))
        files, skipped = rag_import_scan(src, RAG_MAX_UPLOAD_MB * 1024 * 1024)
        imported = failed = 0
        doc_ids: list[int] = []
        rag_db_init()
        conn = rag_db_conn()
        try:
            for p, rel in files:
                try:
                    base_dir = RAG_LIB_DIR.joinpath(*thema.split("/")) if thema else RAG_LIB_DIR
                    if rel:                          # Unterordner-Struktur aus dem Scan
                        base_dir = base_dir.joinpath(*rel.split("/"))
                    base_dir.mkdir(parents=True, exist_ok=True)
                    name = rag_doc_safe_name(p.name)
                    dest = _rag_free_path(base_dir, name)
                    shutil.copyfile(p, dest)
                    size = dest.stat().st_size
                    st = p.stat()
                    folder_rel = _rag_safe_relpath((thema + "/" + rel) if thema else rel)
                except OSError:
                    failed += 1
                    continue
                cur = conn.execute(
                    "INSERT INTO documents (name, path, kind, folder, size, source, source_mtime, status)"
                    " VALUES (?,?,'library',?,?,?,?, 'queued')",
                    (name, str(dest), folder_rel, size, str(p), st.st_mtime))
                doc_ids.append(cur.lastrowid)
                imported += 1
            conn.commit()
        finally:
            conn.close()
        for doc_id in doc_ids:
            rag_index_enqueue(doc_id)
        log_action(f"rag_import: {imported} uebernommen, {skipped} uebersprungen, "
                   f"{failed} fehlgeschlagen ({src})")
        self.send_json(200, {"ok": True, "imported": imported, "skipped": skipped,
                             "failed": failed, "doc_ids": doc_ids})

    def rag_link_ep(self, ctx: dict, lang: str, body: dict) -> None:
        """POST /api/rag/link (admin only, small JSON body {url, folder}): download ONE
        public page and store it as an .html document in the ONE shared library (Weg B,
        18.12.); the optional 'folder' is a theme subfolder. The index worker extracts
        the visible text with the HTML extractor in rag.py."""
        if not RAG_ON:
            self.send_json(403, {"ok": False, "code": "rag_off",
                                 "message": tr("Die Bibliothek ist nicht eingerichtet (config: chat.rag).", lang)})
            return
        clean, err = rag_url_check(str(body.get("url") or ""))
        if err:
            self.send_json(400, {"ok": False, "code": "bad_url",
                                 "message": tr(_RAG_URL_ERRORS[err], lang)})
            return
        thema = _rag_safe_relpath(str(body.get("folder") or ""))
        try:
            data = rag_url_fetch(clean)
        except RagHelperError as e:
            if e.code == "bad_url":
                self.send_json(400, {"ok": False, "code": "bad_url",
                                     "message": tr(_RAG_URL_ERRORS.get(e.detail, e.detail), lang)})
            elif e.code == "too_large":
                self.send_json(413, {"ok": False, "code": "too_large",
                                     "message": tr(f"Seite zu gross (max. {RAG_LINK_MAX_MB} MB).", lang)})
            else:
                self.send_json(502, {"ok": False, "code": "fetch_failed",
                                     "message": tr("Seite liess sich nicht laden.", lang)})
            return
        name = rag_doc_safe_name(rag_url_name(clean))
        if not rag_doc_ext_ok(name):
            name = (name[:115].rstrip(".") + ".html")[:120]
        try:
            base_dir = RAG_LIB_DIR
            if thema:
                base_dir = base_dir.joinpath(*thema.split("/"))
            base_dir.mkdir(parents=True, exist_ok=True)
            dest = _rag_free_path(base_dir, name)
            dest.write_bytes(data)
        except OSError:
            log_action(f"rag_link: schreiben fehlgeschlagen ({name})")
            self.send_json(500, {"ok": False, "code": "write_failed",
                                 "message": tr("Datei liess sich nicht speichern.", lang)})
            return
        rag_db_init()
        conn = rag_db_conn()
        try:
            cur = conn.execute(
                "INSERT INTO documents (name, path, kind, folder, size, status)"
                " VALUES (?,?,'library',?,?,'queued')",
                (name, str(dest), thema, len(data)))
            conn.commit()
            doc_id = cur.lastrowid
        finally:
            conn.close()
        log_action(f"rag_link: {name} queued ({len(data)} Bytes)")
        rag_index_enqueue(doc_id)
        self.send_json(200, {"ok": True, "doc_id": doc_id})

    def rag_scan_ep(self, ctx: dict, lang: str, body: dict) -> None:
        """POST /api/rag/scan (admin only, small JSON body {path}): der Scan-Knopf des
        Bibliotheks-Blocks (Weg B, 18.12.) - vergleicht einen Ordner vom PC mit der
        Bibliothek, OHNE etwas zu kopieren. Ein Dokument gilt als unveraendert, wenn die
        Bibliothek seinen Quelle-Pfad kennt und Groesse und Aenderungszeit noch passen;
        andere Groesse oder eine neuere Zeit macht es zu 'geaendert' (die UI fragt
        einmal fuer den ganzen Stapel); eine unbekannte Quelle ist 'neu' (gleicher Name
        in einem anderen Ordner ist einfach eine andere Datei, nie eine Frage).
        Antwort: {ok, total, new, changed, unchanged, skipped}."""
        if not RAG_ON:
            self.send_json(403, {"ok": False, "code": "rag_off",
                                 "message": tr("Die Bibliothek ist nicht eingerichtet (config: chat.rag).", lang)})
            return
        raw = str(body.get("path") or "").strip()
        if not raw:
            self.send_json(400, {"ok": False, "code": "bad_path",
                                 "message": tr("Bitte einen Ordnerpfad angeben.", lang)})
            return
        try:
            src = Path(raw).expanduser().resolve()
        except (OSError, ValueError):
            src = None
        if src is None or not src.is_dir():
            self.send_json(400, {"ok": False, "code": "bad_path",
                                 "message": tr("Ordner nicht gefunden.", lang)})
            return
        files, skipped = rag_import_scan(src, RAG_MAX_UPLOAD_MB * 1024 * 1024)
        rag_db_init()
        conn = rag_db_conn()
        try:
            known = {str(r["source"]): (int(r["size"]), float(r["source_mtime"] or 0))
                     for r in conn.execute(
                         "SELECT source, size, source_mtime FROM documents"
                         " WHERE source<>''").fetchall()}
        finally:
            conn.close()
        new = changed = unchanged = 0
        for p, _rel in files:
            try:
                st = p.stat()
            except OSError:
                skipped += 1
                continue
            old = known.get(str(p))
            if old is None:
                new += 1
            elif old[0] != st.st_size or abs(old[1] - st.st_mtime) > 0.001:
                changed += 1
            else:
                unchanged += 1
        self.send_json(200, {"ok": True, "total": len(files), "new": new,
                             "changed": changed, "unchanged": unchanged,
                             "skipped": skipped})

    def rag_scan_import_ep(self, ctx: dict, lang: str, body: dict) -> None:
        """POST /api/rag/scan-import (admin only, small JSON body {path, folder, changed}):
        die zweite Haelfte des Scan-Knopfs - kopiert jede neue Datei und (wenn 'changed'
        nicht false ist) jede geaenderte Datei des Ordners in die Bibliothek und stellt
        sie zum Indexieren an; unveraenderte Dateien werden still uebersprungen. Neue
        Dateien landen immer ohne Rueckfrage in der Bibliothek; 'changed: false' laesst
        die UI-Entscheidung "Nein" zu den geaenderten Dateien zu - sie zaehlen dann zu
        'declined'. Eine geaenderte Datei ueberschreibt ihre Bibliothekskopie an ihrer
        Stelle (gleiche Zeile, gleicher Pfad); eine neue Datei landet unter der
        Bibliothekswurzel (oder im gewaehlten Themen-Ordner) mit ihrer Scan-Unterordner-
        Struktur. Antwort: {ok, imported, unchanged, declined, skipped, failed, doc_ids}
        - die UI zeigt den Fortschritt wie beim Stapel-Upload."""
        if not RAG_ON:
            self.send_json(403, {"ok": False, "code": "rag_off",
                                 "message": tr("Die Bibliothek ist nicht eingerichtet (config: chat.rag).", lang)})
            return
        raw = str(body.get("path") or "").strip()
        if not raw:
            self.send_json(400, {"ok": False, "code": "bad_path",
                                 "message": tr("Bitte einen Ordnerpfad angeben.", lang)})
            return
        try:
            src = Path(raw).expanduser().resolve()
        except (OSError, ValueError):
            src = None
        if src is None or not src.is_dir():
            self.send_json(400, {"ok": False, "code": "bad_path",
                                 "message": tr("Ordner nicht gefunden.", lang)})
            return
        thema = _rag_safe_relpath(str(body.get("folder") or ""))
        # 'changed: false' = die UI-Entscheidung "Nein" zu den geaenderten Dateien.
        changed_ok = body.get("changed") is not False
        files, skipped = rag_import_scan(src, RAG_MAX_UPLOAD_MB * 1024 * 1024)
        imported = unchanged = declined = failed = 0
        doc_ids: list[int] = []
        rag_db_init()
        conn = rag_db_conn()
        try:
            for p, rel in files:
                try:
                    st = p.stat()
                except OSError:
                    failed += 1
                    continue
                row = conn.execute(
                    "SELECT id, path, size, source_mtime FROM documents WHERE source=?",
                    (str(p),)).fetchone()
                if (row is not None and int(row["size"]) == st.st_size
                        and abs(float(row["source_mtime"] or 0) - st.st_mtime) <= 0.001):
                    unchanged += 1
                    continue
                if row is not None and not changed_ok:
                    declined += 1      # bekannt, aber geaendert - und die UI hat "Nein" gesagt
                    continue
                try:
                    if row is not None:
                        # geaendert: die Bibliothekskopie an ihrer Stelle ueberschreiben,
                        # die Zeile bleibt dieselbe (der Worker ersetzt die Index-Chunks)
                        dest = Path(str(row["path"]))
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(p, dest)
                        size = dest.stat().st_size
                        doc_id = int(row["id"])
                        conn.execute(
                            "UPDATE documents SET size=?, source_mtime=?,"
                            " status='queued', error='' WHERE id=?",
                            (size, st.st_mtime, doc_id))
                    else:
                        base_dir = RAG_LIB_DIR
                        if thema:
                            base_dir = base_dir.joinpath(*thema.split("/"))
                        if rel:
                            base_dir = base_dir.joinpath(*rel.split("/"))
                        base_dir.mkdir(parents=True, exist_ok=True)
                        name = rag_doc_safe_name(p.name)
                        dest = _rag_free_path(base_dir, name)
                        shutil.copyfile(p, dest)
                        size = dest.stat().st_size
                        folder_rel = _rag_safe_relpath((thema + "/" + rel) if thema else rel)
                        cur = conn.execute(
                            "INSERT INTO documents (name, path, kind, folder, size, source, source_mtime, status)"
                            " VALUES (?,?,'library',?,?,?,?, 'queued')",
                            (name, str(dest), folder_rel, size, str(p), st.st_mtime))
                        doc_id = int(cur.lastrowid)
                except OSError:
                    failed += 1
                    continue
                doc_ids.append(doc_id)
                imported += 1
            conn.commit()
        finally:
            conn.close()
        for doc_id in doc_ids:
            rag_index_enqueue(doc_id)
        log_action(f"rag_scan: {imported} uebernommen, {unchanged} unveraendert, "
                   f"{declined} abgelehnt, {skipped} uebersprungen, {failed} fehlgeschlagen ({src})")
        self.send_json(200, {"ok": True, "imported": imported, "unchanged": unchanged,
                             "declined": declined, "skipped": skipped,
                             "failed": failed, "doc_ids": doc_ids})

    def chat_access_ep(self, body: dict, ctx: dict, lang: str, update: bool = False) -> None:
        """GET/POST /api/chat/access: the two persistent admin switches. This endpoint
        deliberately does not require chat_allowed: a locked admin must be able to turn
        the global switch back on. Family devices never get access to it."""
        if ctx_role(ctx) != "admin":
            self.send_json(403, {"ok": False, "message": tr("Nur der Admin kann die Chat-Sperre aendern.", lang)})
            return
        if not update:
            self.send_json(200, {"ok": True, "access": chat_access_get()})
            return
        try:
            access, stopped = chat_access_update(body)
        except OSError:
            self.send_json(500, {"ok": False, "code": "settings_write_failed",
                                 "message": tr("Die Chat-Einstellung konnte nicht gespeichert werden.", lang)})
            return
        status_invalidate()
        self.send_json(200, {"ok": True, "access": access, "stopped": stopped})

    def chat_settings_ep(self, body: dict, ctx: dict, lang: str) -> None:
        """POST /api/chat/settings (admin only): the gear's chat settings (personal standard
        prompt + web-search source lists). Unknown keys are ignored; the fresh settings come
        back so the client can show what is stored."""
        if not chat_allowed(ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        if ctx_role(ctx) != "admin":
            self.send_json(403, {"ok": False, "message": tr("Nur der Admin kann die Chat-Einstellungen aendern.", lang)})
            return
        self.send_json(200, {"ok": True, "settings": chat_settings_set(body)})

    def chat_mem_update_ep(self, body: dict, ctx: dict, lang: str) -> None:
        """POST /api/chat/memory-update (admin only): edit one entry in data/memory.json."""
        if not chat_allowed(ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        if ctx_role(ctx) != "admin":
            self.send_json(403, {"ok": False, "message": tr("Nur der Admin kann Memory aendern.", lang)})
            return
        entry = memory_update(str(body.get("id") or ""), str(body.get("text") or ""))
        if entry is None:
            self.send_json(404, {"ok": False, "message": tr("Memory-Eintrag nicht gefunden.", lang)})
            return
        self.send_json(200, {"ok": True, "entry": entry})

    def chat_mem_delete_ep(self, body: dict, ctx: dict, lang: str) -> None:
        """POST /api/chat/memory-delete (admin only): remove one entry from data/memory.json."""
        if not chat_allowed(ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        if ctx_role(ctx) != "admin":
            self.send_json(403, {"ok": False, "message": tr("Nur der Admin kann Memory loeschen.", lang)})
            return
        if not memory_delete(str(body.get("id") or "")):
            self.send_json(404, {"ok": False, "message": tr("Memory-Eintrag nicht gefunden.", lang)})
            return
        self.send_json(200, {"ok": True})

    def chat_prompts_save_ep(self, body: dict, ctx: dict, lang: str) -> None:
        """POST /api/chat/prompts-save (admin only): one prompt into data/prompts.json.
        Family devices keep their collection in localStorage and never call this."""
        if not chat_allowed(ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        if ctx_role(ctx) != "admin":
            self.send_json(403, {"ok": False, "message": tr("Nur der Admin kann die Sammlung aendern.", lang)})
            return
        text = str(body.get("text") or "").strip()[:PROMPT_ENTRY_MAX]
        if not text:
            self.send_json(400, {"ok": False, "message": tr("Leerer Sammlungs-Text.", lang)})
            return
        e = prompts_add(text)
        self.send_json(200, {"ok": True, "entry": e})

    def chat_prompts_use_ep(self, body: dict, ctx: dict, lang: str) -> None:
        """POST /api/chat/prompts-use (admin only): bump one entry's use count (the
        dropdown's order follows frequency)."""
        if not chat_allowed(ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        if ctx_role(ctx) != "admin":
            self.send_json(403, {"ok": False, "message": tr("Nur der Admin kann die Sammlung aendern.", lang)})
            return
        e = prompts_use(str(body.get("id") or ""))
        if not e:
            self.send_json(404, {"ok": False, "message": tr("Sammlungs-Eintrag nicht gefunden.", lang)})
            return
        self.send_json(200, {"ok": True, "entry": e})

    def chat_prompts_update_ep(self, body: dict, ctx: dict, lang: str) -> None:
        """POST /api/chat/prompts-update (admin only): edit one prompt in data/prompts.json."""
        if not chat_allowed(ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        if ctx_role(ctx) != "admin":
            self.send_json(403, {"ok": False, "message": tr("Nur der Admin kann die Sammlung aendern.", lang)})
            return
        entry = prompts_update(str(body.get("id") or ""), str(body.get("text") or ""))
        if entry is None:
            self.send_json(404, {"ok": False, "message": tr("Sammlungs-Eintrag nicht gefunden.", lang)})
            return
        self.send_json(200, {"ok": True, "entry": entry})

    def chat_prompts_delete_ep(self, body: dict, ctx: dict, lang: str) -> None:
        """POST /api/chat/prompts-delete (admin only): remove one prompt from data/prompts.json."""
        if not chat_allowed(ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        if ctx_role(ctx) != "admin":
            self.send_json(403, {"ok": False, "message": tr("Nur der Admin kann die Sammlung aendern.", lang)})
            return
        if not prompts_delete(str(body.get("id") or "")):
            self.send_json(404, {"ok": False, "message": tr("Sammlungs-Eintrag nicht gefunden.", lang)})
            return
        self.send_json(200, {"ok": True})

    def chat_searxng_ep(self, body: dict, ctx: dict, lang: str, ensure: bool = False) -> None:
        """GET /api/chat/searxng: is the local SearXNG up (drives the chat tab's web-search
        hint). POST /api/chat/searxng-ensure (admin only): start it in the background when
        the chat tab is selected with web search on. Missing start script: clear hint."""
        if not chat_allowed(ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        if ensure:
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": tr("Nur der Admin kann SearXNG starten.", lang)})
                return
            r = chat_searxng_ensure()
            if r.get("code") == "script_missing":
                r["message"] = tr("SearXNG-Startskript nicht gefunden.", lang)
            elif r.get("starting"):
                r["message"] = tr("SearXNG startet im Hintergrund.", lang)
            self.send_json(200, r)
            return
        self.send_json(200, {"ok": True, **chat_searxng_status()})

    def redirect(self, where: str, set_cookies: list[str] | None = None) -> None:
        self.send_response(303)
        self.send_header("Location", where)
        self._sec_headers()
        for c in set_cookies or []:
            self.send_header("Set-Cookie", c)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def send_ca(self, lang: str) -> None:
        data = ca_cert_bytes()
        if data is None:
            self.send_html(404, T[lang]["ca_missing"])
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/x-x509-ca-cert")
        self.send_header("Content-Disposition", 'attachment; filename="locaidash-ca.crt"')
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def send_static(self, path: str) -> None:
        fpath, ctype, cache = STATIC_FILES[path]
        try:
            data = fpath.read_bytes()
        except OSError:
            self.send_json(404, {"ok": False})
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        if path == "/sw.js":
            self.send_header("Service-Worker-Allowed", "/")
        self.end_headers()
        self.wfile.write(data)

    def read_body(self, limit: int = 65536) -> bytes:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        return self.rfile.read(min(n, limit)) if n > 0 else b""

    @staticmethod
    def mk_cookie(name: str, value: str, max_age: int) -> str:
        sec = "; Secure" if TLS_ENABLED else ""
        return f"{name}={value}; HttpOnly; SameSite=Strict; Path=/; Max-Age={max_age}{sec}"

    def lcsrf(self) -> tuple[str, list[str]]:
        v = self.cookie(COOKIE_LCSRF)
        if v and len(v) >= 20:
            return v, []
        v = secrets.token_urlsafe(24)
        return v, [self.mk_cookie(COOKIE_LCSRF, v, 3600)]

    def lcsrf_ok(self, supplied: str) -> bool:
        v = self.cookie(COOKIE_LCSRF) or ""
        return bool(v) and bool(supplied) and hmac.compare_digest(v.encode(), supplied.encode())

    # ------------------------------------------------ access gate
    def gate(self) -> dict | None:
        ip = self.client_ip()
        if not ip_allowed(ip):
            log_action(f"Abgelehnt: fremde IP {ip}")
            self.send_html(403, "Forbidden: home network / VPN only.")
            return None
        host = (self.headers.get("Host") or "").strip().lower()
        hostname = urlsplit("//" + host).hostname or ""
        if ALLOWED_HOSTS and hostname not in ALLOWED_HOSTS:
            self.send_html(421, "Misdirected request (unknown Host).")
            return None
        if self.command == "POST":
            origin = self.headers.get("Origin")
            if origin and origin != "null" and urlsplit(origin).netloc.lower() != host:
                self.send_json(403, {"ok": False, "message": "Bad origin."})
                return None
        local = ip_is_local(ip)
        device = None if local else device_by_token(self.cookie(COOKIE_DEVICE), ip)
        return {"ip": ip, "local": local, "device": device, "host": host}

    def session(self, ctx: dict) -> dict | None:
        tok = self.cookie(COOKIE_SESSION)
        if not tok:
            return None
        with LOCK:
            s = SESSIONS.get(tok)
            if not s or s["exp"] < time.time():
                SESSIONS.pop(tok, None)
                return None
        if s["local"] != ctx["local"]:
            return None
        if not ctx["local"] and (not ctx["device"] or s["device"] != ctx["device"]["id"]):
            return None
        return s

    # ------------------------------------------------ GET
    def do_GET(self):
        ctx = self.gate()
        if not ctx:
            return
        path = urlsplit(self.path).path
        lang = self.lang()
        if path in STATIC_FILES:
            self.send_static(path)
            return
        if path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path == "/ca.crt":
            self.send_ca(lang)
            return
        paired = ctx["local"] or ctx["device"] is not None
        if path == "/pair":
            if paired:
                self.redirect("/login")
                return
            inv = (parse_qs(urlsplit(self.path).query or "").get("invite") or [""])[0]
            if inv:
                if invite_consume(inv):
                    res, cval = pair_request(ctx["ip"], self.headers.get("User-Agent") or "", via="QR")
                    if res:
                        self.redirect("/pair", [self.mk_cookie(COOKIE_PAIR, cval, PAIR_TTL)])
                        return
                else:
                    log_action(f"QR-Einladung ungueltig/abgelaufen von {ctx['ip']}")
                self.redirect("/pair")
                return
            nonce = secrets.token_urlsafe(16)
            lc, ck = self.lcsrf()
            self.send_html(200, pair_page(lang, nonce, lc, ip_is_own(ctx["ip"]) and not ip_is_local(ctx["ip"])), nonce, ck)
            return
        if path == "/pair/status":
            if paired:
                self.send_json(200, {"status": "approved"})
                return
            pid, p = pair_lookup(self.cookie(COOKIE_PAIR))
            if not p:
                self.send_json(200, {"status": "expired" if self.cookie(COOKIE_PAIR) else "none"})
                return
            if p["status"] == "approved" and p.get("token"):
                token = p["token"]
                with _DEV_LOCK:
                    PENDING.pop(pid, None)
                self.send_json(200, {"status": "approved"},
                               [self.mk_cookie(COOKIE_DEVICE, token, DEVICE_TTL), self.mk_cookie(COOKIE_PAIR, "", 0)])
                return
            if p["status"] == "rejected":
                with _DEV_LOCK:
                    PENDING.pop(pid, None)
                self.send_json(200, {"status": "rejected"}, [self.mk_cookie(COOKIE_PAIR, "", 0)])
                return
            self.send_json(200, {"status": "pending", "code": p["code"]})
            return
        if not paired:
            if path.startswith("/api/"):
                self.send_json(401, {"ok": False, "pair": True})
            else:
                self.redirect("/pair")
            return
        if path == "/login":
            if not ctx["local"] and ctx["device"] is not None:
                if self.session(ctx):
                    self.redirect("/")
                    return
                if not self.cookie(COOKIE_NOAUTO):
                    # paired device: its own random key (cookie) is the credential, no password
                    wait = login_locked(ctx["ip"], False)
                    if wait:
                        nonce = secrets.token_urlsafe(16)
                        lc, ck = self.lcsrf()
                        self.send_html(429, login_page(
                            lang, nonce, lc, T[lang]["err_lock"].format(s=max(1, wait // 60)),
                            mode=login_mode(ctx)), nonce, ck)
                        return
                    token, _s = session_new(False, ctx["device"]["id"])
                    log_action(f"Anmeldung per Geraetekey von {ctx['ip']} ({ctx['device'].get('label', '')})")
                    self.redirect("/", [self.mk_cookie(COOKIE_SESSION, token, SESSION_TTL)])
                    return
            nonce = secrets.token_urlsafe(16)
            lc, ck = self.lcsrf()
            self.send_html(200, login_page(lang, nonce, lc, mode=login_mode(ctx)), nonce, ck)
            return
        s = self.session(ctx)
        if not s:
            if path.startswith("/api/"):
                self.send_json(401, {"ok": False, "login": True})
            else:
                self.redirect("/login")
            return
        if chat_request_locked(path, ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        if path == "/":
            nonce = secrets.token_urlsafe(16)
            self.send_html(200, main_page(nonce, s["csrf"], ctx["local"], ctx["host"], ctx_role(ctx), chat_allowed(ctx),
                                          chat_device_allowed(ctx)), nonce)
        elif path == "/api/metrics":
            self.send_json(200, metrics(lang))
        elif path == "/api/history":
            self.send_json(200, history_payload())
        elif path == "/api/historylong":
            self.send_json(200, long_payload())
        elif path in ("/settings", "/api/sources"):
            if ctx_role(ctx) != "admin":
                self.send_html(403, T[lang]["only_admin"]) if path == "/settings" else self.send_json(403, {"ok": False})
                return
            local = ctx["local"] and s["local"]
            if path == "/settings":
                nonce = secrets.token_urlsafe(16)
                self.send_html(200, settings_page(lang, nonce, s["csrf"], local), nonce)
            else:
                self.send_json(200, sources_payload(local))
        elif path == "/api/backup":
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False})
                return
            self.send_json(200, backup_status())
        elif path == "/api/backup/items":
            # selectable backup: the script's part list for the picker (admin only)
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            if not BACKUP_SELECTABLE or not (BACKUP_SCRIPT and BACKUP_SCRIPT.exists()):
                self.send_json(200, {"ok": False, "message": tr("Sicherungsauswahl ist nicht konfiguriert.", lang)})
                return
            listing = backup_items()
            if listing is None:
                self.send_json(200, {"ok": False,
                                     "message": tr("Sicherungsskript hat keine gueltige Liste geliefert.", lang)})
            else:
                self.send_json(200, {"ok": True, "items": listing["items"], "free_bytes": listing["free_bytes"]})
        elif path == "/api/oc/state":
            # 31.12.: OpenCode tab; admin devices only, source must be enabled
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            if not source_enabled("opencode"):
                self.send_json(403, {"ok": False, "message": tr("Quelle ist ausgeschaltet.", lang)})
                return
            try:
                self.send_json(200, oct_state())
            except OctError as e:
                self.send_json(200, {"ok": False, "code": e.code})
        elif path == "/api/oc/session":
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            if not source_enabled("opencode"):
                self.send_json(403, {"ok": False, "message": tr("Quelle ist ausgeschaltet.", lang)})
                return
            q = parse_qs(urlsplit(self.path).query)
            try:
                self.send_json(200, oct_session((q.get("id") or [""])[0],
                                                (q.get("cursor") or [""])[0], (q.get("sig") or [""])[0]))
            except OctError as e:
                self.send_json(200, {"ok": False, "code": e.code})
        elif path == "/api/oc/models":
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            if not source_enabled("opencode"):
                self.send_json(403, {"ok": False, "message": tr("Quelle ist ausgeschaltet.", lang)})
                return
            q = parse_qs(urlsplit(self.path).query)
            try:
                self.send_json(200, oct_models((q.get("id") or [""])[0]))
            except OctError as e:
                self.send_json(200, {"ok": False, "code": e.code})
        elif path == "/api/models":
            self.send_json(200, models_payload())
        elif path == "/api/updates":
            updates_refresh_local()   # 30.12.: lokale Aenderung aussen dran zuerst einlesen
            self.send_json(200, updates_payload())
        elif path == "/api/speedhistory":
            self.send_json(200, {"items": speed_history()})
        elif path == "/api/modelcompare":
            # 31.12. (2a): Modellvergleich-Tabelle; lesen darf jedes Geraet mit Sitzung
            self.send_json(200, {"items": model_compare_payload()})
        elif path == "/api/links":
            # 31.12. (3a): Eigene Links; Familie bekommt nur family=true (Serverfilter)
            self.send_json(200, {"ok": True, "links": own_links_visible(ctx_role(ctx))})
        elif path == "/api/chat/memory":
            # memory list (admin only; family entries live in the device's localStorage)
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": "admin_only"})
                return
            self.send_json(200, {"ok": True, "entries": memory_load()})
        elif path == "/api/chat/prompts":
            # prompt collection (admin only; family entries live in the device's localStorage)
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": "admin_only"})
                return
            self.send_json(200, {"ok": True, "entries": prompts_load()})
        elif path == "/api/chat/ac-questions":
            # autocomplete stage 2: the user's own questions across all admin chats (read-only)
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": "admin_only"})
                return
            self.send_json(200, {"ok": True, "items": chat_ac_index()})
        elif path == "/api/chat/access":
            self.chat_access_ep({}, ctx, lang)
        elif path == "/api/chat/settings":
            # gear chat settings (admin only; personal standard prompt + source lists)
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": "admin_only"})
                return
            self.send_json(200, {"ok": True, "settings": chat_settings_get()})
        elif path == "/api/chat/bg":
            # background run status (18.12., Chat-Punkt 1; admin only): the UI reattaches to
            # a run whose SSE connection died (phone locked, Wi-Fi dropped) and reloads the
            # chat once the job settles
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": "admin_only"})
                return
            with CHAT_BG_LOCK:
                job = dict(CHAT_BG_JOB) if CHAT_BG_JOB else None
            self.send_json(200, {"ok": True, "job": job})
        elif path == "/api/chat/searxng":
            # live SearXNG status for the chat tab's web-search hint (read-only, any role)
            self.chat_searxng_ep({}, ctx, lang)
        elif path == "/api/chats" or path.startswith("/api/chats/"):
            # admin chat storage (family chats live in the device's localStorage, never here)
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": "admin_only"})
                return
            if path == "/api/chats":
                self.send_json(200, {"ok": True, "chats": chats_list()})
                return
            if path == "/api/chats/search":
                # full-text search over old chats (gear menu); q comes from the query string,
                # capped like the web-search query (review 13.12.)
                q = (parse_qs(urlsplit(self.path).query).get("q") or [""])[0][:200]
                self.send_json(200, {"ok": True, "results": chats_search(q)})
                return
            cid = unquote(urlsplit(self.path).path[len("/api/chats/"):])
            c = chat_load(cid)
            if not c:
                self.send_json(404, {"ok": False, "message": "not_found"})
                return
            self.send_json(200, {"ok": True, "chat": c,
                                 "attachments": chat_attach_list(cid)})
        elif path in ("/api/rag/status", "/api/rag/docs", "/api/rag/topics"):
            # knowledge library reads (admin only; the family filter comes with the search, T5)
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            q = parse_qs(urlsplit(self.path).query)
            if path == "/api/rag/status":
                try:
                    doc_id = int((q.get("doc") or [""])[0])
                except ValueError:
                    doc_id = -1
                d = rag_doc_status(doc_id)
                if d is None:
                    self.send_json(404, {"ok": False, "message": "not_found"})
                else:
                    self.send_json(200, {"ok": True, "doc": d})
            elif path == "/api/rag/topics":
                # Weg B (18.12.): die Themen-Unterordner der Bibliothek fuer Upload und Scan
                self.send_json(200, {"ok": True, "topics": rag_topics_list()})
            else:
                self.send_json(200, {"ok": True, "docs": rag_docs_list()})
        elif path == "/api/status":
            fresh = "fresh=1" in (urlsplit(self.path).query or "")
            p = status_payload(2.0 if fresh else 8.0)
            ur = p.get("update_running") or {}
            if ur.get("step"):   # 29.12.: Schritt ist serverseitig deutsch; Kopie, der Cache bleibt
                p = dict(p)
                p["update_running"] = {**ur, "step": tr(ur["step"], lang)}
            p = dict(p)   # 29.12.: engine_start ist ein Live-Wert, nie im Cache-Payload
            p["engine_start"] = engine_start_state()
            self.send_json(200, p)
        elif path == "/api/logs":
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False})
                return
            # 31.12. (3b): ?label= liefert nur das gewaehlte, bekannte Protokoll;
            # ohne Label bleibt es der volle Ueberblick wie bisher.
            label = (parse_qs(urlsplit(self.path).query).get("label") or [""])[0][:200]
            if label:
                it = log_single(label)
                if it is None:
                    self.send_json(404, {"ok": False, "message": "not_found"})
                    return
                self.send_json(200, {"logs": [it]})
            else:
                self.send_json(200, logs_payload())
        elif path in ("/devices", "/api/pending-count"):
            if not ctx["local"]:
                self.send_html(403, T[lang]["only_local"])
                return
            if path == "/devices":
                nonce = secrets.token_urlsafe(16)
                self.send_html(200, devices_page(lang, nonce, s["csrf"]), nonce)
            else:
                with _DEV_LOCK:
                    pair_cleanup()
                    n = sum(1 for v in PENDING.values() if v["status"] == "pending")
                self.send_json(200, {"count": n})
        else:
            self.send_json(404, {"ok": False})

    # ------------------------------------------------ POST
    def do_POST(self):
        ctx = self.gate()
        if not ctx:
            return
        path = urlsplit(self.path).path
        lang = self.lang()
        paired = ctx["local"] or ctx["device"] is not None
        if path == "/pair/request":
            if paired:
                self.send_json(400, {"ok": False})
                return
            if not self.lcsrf_ok(self.headers.get("X-Login-CSRF") or ""):
                self.send_json(403, {"ok": False, "message": "csrf"})
                return
            res, cval = pair_request(ctx["ip"], self.headers.get("User-Agent") or "")
            if not res:
                self.send_json(429, {"ok": False})
                return
            self.send_json(200, res, [self.mk_cookie(COOKIE_PAIR, cval, PAIR_TTL)])
            return
        if not paired:
            self.send_json(403, {"ok": False, "pair": True})
            return
        if path == "/login":
            self.handle_login(ctx, lang)
            return
        s = self.session(ctx)
        if not s:
            self.send_json(401, {"ok": False, "login": True})
            return
        # chat bodies can carry a base64 image (vision models); RAG uploads carry a raw
        # large document (config limit, checked BEFORE reading); everything else stays small
        if path == "/api/rag/upload":
            _rag_limit = RAG_MAX_UPLOAD_MB * 1024 * 1024
            try:
                _clen = int(self.headers.get("Content-Length") or -1)
            except ValueError:
                _clen = -1
            if _clen > _rag_limit:
                # size check before reading (plan T3): reject without buffering the body;
                # close the connection so the unread bytes cannot desynchronise it
                self.close_connection = True
                self.send_json(413, {"ok": False, "code": "too_large",
                                     "message": tr(f"Dokument zu gross (max. {RAG_MAX_UPLOAD_MB} MB).", lang)})
                return
            _body_limit = _rag_limit
        elif path.startswith("/api/chat"):
            _body_limit = CHAT_BODY_MAX
        elif path == "/api/oc/prompt":
            _body_limit = _OCT_BODY_MAX
        else:
            _body_limit = 65536
        body_raw = self.read_body(_body_limit)
        ctype = (self.headers.get("Content-Type") or "").lower()
        form = parse_qs(body_raw.decode("utf-8", "replace")) if "application/x-www-form-urlencoded" in ctype else {}
        supplied = self.headers.get("X-CSRF-Token") or (form.get("csrf") or [""])[0]
        if not hmac.compare_digest(supplied.encode(), s["csrf"].encode()):
            self.send_json(403, {"ok": False, "message": "Ungueltiges CSRF-Token / invalid CSRF token."})
            return
        if chat_request_locked(path, ctx):
            self.send_json(403, {"ok": False, "code": "chat_disabled",
                                 "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
            return
        if path == "/logout":
            tok = self.cookie(COOKIE_SESSION)
            with LOCK:
                SESSIONS.pop(tok or "", None)
            ck = [self.mk_cookie(COOKIE_SESSION, "", 0)]
            if not ctx["local"]:
                ck.append(self.mk_cookie(COOKIE_NOAUTO, "1", SESSION_TTL))
            self.send_json(200, {"ok": True}, ck)
            return
        if path == "/api/action":
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                # plan T5 (R14): only real JSON objects. Lists, null and scalar values
                # are rejected here - no action runs and nothing is logged for them.
                self.send_json(400, {"ok": False, "message": "Ungueltiges JSON: Objekt erwartet."})
                return
            name = str(body.get("action") or "")
            if name not in ACTIONS:
                self.send_json(400, {"ok": False, "message": "Unbekannte Aktion."})
                return
            src = str(body.get("engine") or "") if name.startswith("engine_") else action_source(name)
            if not source_enabled(src or None):
                self.send_json(403, {"ok": False, "message": tr("Quelle ist ausgeschaltet.", lang)})
                return
            if not role_allows(ctx_role(ctx), name):
                log_action(f"Abgelehnt: Aktion {name} von {ctx['ip']} (Rolle {ctx_role(ctx)})")
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            if name == "backup_restore" and not ctx["local"]:
                # 28.12.: restore only from the PC itself (same loopback check as device approval):
                # not even an admin device on the LAN may open the interactive restore window.
                log_action(f"Abgelehnt: backup_restore von {ctx['ip']} (nicht localhost)")
                self.send_json(403, {"ok": False, "message": tr("Nur direkt am PC (127.0.0.1).", lang)})
                return
            body = action_body_for_role(name, body, ctx_role(ctx))   # 28.12.: family never rewrites configs
            res = dict(run_action_ex(name, body, ctx["ip"]))
            res["message"] = tr(str(res.get("message") or ""), lang)
            self.send_json(200, res)
            return
        if path in ("/api/sources/state", "/api/sources/edit", "/api/sources/engine", "/api/sources/exclusive", "/api/sources/tile"):
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            if path in ("/api/sources/edit", "/api/sources/engine", "/api/sources/tile"):
                if not (ctx["local"] and s["local"]):
                    log_action(f"Abgelehnt: Quellen bearbeiten von {ctx['ip']} (nicht localhost)")
                    self.send_json(403, {"ok": False, "message": tr("Nur direkt am PC (127.0.0.1).", lang)})
                    return
                res = (sources_edit if path == "/api/sources/edit" else
                       sources_engine if path == "/api/sources/engine" else
                       sources_tile)(body)
            elif path == "/api/sources/exclusive":
                who = "localhost" if ctx["local"] else (ctx.get("device") or {}).get("label") or ctx["ip"]
                res = sources_exclusive(body, who)
            else:
                res = sources_set_state(body)
            res["message"] = tr(res.get("message", ""), lang)
            self.send_json(200 if res.get("ok") else 400, res)
            return
        if path == "/api/ui/hide":
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            res = ui_set_hide(body)
            res["message"] = tr(res.get("message", ""), lang)
            self.send_json(200 if res.get("ok") else 400, res)
            return
        if path == "/api/updates/toggle":
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            who = "localhost" if ctx["local"] else (ctx.get("device") or {}).get("label") or ctx["ip"]
            res = updates_toggle(body, who)
            res["message"] = tr(res.get("message", ""), lang)
            self.send_json(200 if res.get("ok") else 400, res)
            return
        if path == "/api/speedtest":
            if not role_allows(ctx_role(ctx), "speedtest"):
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            try:
                _body = json.loads(body_raw or b"{}")
            except Exception:
                _body = {}
            res = dict(speed_test(str(_body.get("kind") or "text") if isinstance(_body, dict) else "text"))
            if res.get("dry_run"):
                res["message"] = tr(res["message"], lang)
            self.send_json(200, res)
            return
        if path == "/api/modelcompare/note":
            # 31.12. (2a): Notiz per Modell; nur Admins schreiben (CSRF ist oben global geprueft)
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            res = model_note_set(body)
            res["message"] = tr(res.get("message", ""), lang)
            self.send_json(200 if res.get("ok") else 400, res)
            return
        if path == "/api/links":
            # 31.12. (3a): Links verwalten; nur Admins schreiben (CSRF ist oben global geprueft)
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            res = own_links_set(body)
            res["message"] = tr(res.get("message", ""), lang)
            self.send_json(200 if res.get("ok") else 400, res)
            return
        if path.startswith("/api/oc/"):
            # 31.12.: OpenCode tab actions; admin only (CSRF is checked globally above)
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            if not source_enabled("opencode"):
                self.send_json(403, {"ok": False, "message": tr("Quelle ist ausgeschaltet.", lang)})
                return
            what = urlsplit(self.path).path.rsplit("/", 1)[-1]
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            try:
                self.send_json(200, oct_post(what, body, ctx["ip"]))
            except OctError as e:
                self.send_json(200, {"ok": False, "code": e.code})
            return
        if path == "/api/chat/send":
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            self.chat_send(body, ctx, lang)
            return
        if path == "/api/chat/stop":
            # 18.12., Chat-Punkt 1: the Stopp button marks the run BEFORE it aborts the SSE
            # connection, so the worker can tell "user stopped" (discard, no save) from
            # "client vanished" (admin: keep computing and save in the background).
            # A run id prevents a delayed request for an older run from stopping a new one.
            try:
                stop_body = json.loads(body_raw or b"{}")
            except Exception:
                stop_body = {}
            if not isinstance(stop_body, dict):
                stop_body = {}
            if "run_id" not in stop_body:
                self.send_json(400, {"ok": False, "code": "run_id_required"})
                return
            run_id = _chat_normalize_run_id(stop_body.get("run_id"))
            if run_id is None:
                self.send_json(400, {"ok": False, "code": "bad_run_id"})
                return
            reason = chat_stop_request(ctx, run_id=run_id)
            if reason in ("run_id_required", "bad_run_id"):
                self.send_json(400, {"ok": False, "code": reason})
                return
            if reason in ("no_running_chat", "stale_run"):
                self.send_json(409, {"ok": False, "code": reason})
                return
            if reason == "chat_disabled":
                self.send_json(403, {"ok": False, "code": reason,
                                     "message": tr("Chat ist auf diesem Geraet nicht freigegeben.", lang)})
                return
            if reason == "chat_not_owner":
                self.send_json(403, {"ok": False, "code": reason})
                return
            self.send_json(200, {"ok": True})
            return
        if path == "/api/chat/transcribe":
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            self.chat_transcribe_ep(body, ctx, lang)
            return
        if path == "/api/chat/summarize":
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            self.chat_summarize_ep(body, ctx, lang)
            return
        if path == "/api/chat/sum-msg":
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            self.chat_sum_msg_ep(body, ctx, lang)
            return
        if path == "/api/chat/followups":
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            self.chat_followups_ep(body, ctx, lang)
            return
        if path == "/api/chat/memory-suggest":
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            self.chat_mem_suggest_ep(body, ctx, lang)
            return
        if path == "/api/chat/memory-save":
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            self.chat_mem_save_ep(body, ctx, lang)
            return
        if path == "/api/chat/memory-update":
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            self.chat_mem_update_ep(body, ctx, lang)
            return
        if path == "/api/chat/memory-delete":
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            self.chat_mem_delete_ep(body, ctx, lang)
            return
        if path == "/api/chat/prompts-save":
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            self.chat_prompts_save_ep(body, ctx, lang)
            return
        if path == "/api/chat/prompts-use":
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            self.chat_prompts_use_ep(body, ctx, lang)
            return
        if path == "/api/chat/prompts-update":
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            self.chat_prompts_update_ep(body, ctx, lang)
            return
        if path == "/api/chat/prompts-delete":
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            self.chat_prompts_delete_ep(body, ctx, lang)
            return
        if path == "/api/chat/access":
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            self.chat_access_ep(body, ctx, lang, update=True)
            return
        if path == "/api/chat/settings":
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            self.chat_settings_ep(body, ctx, lang)
            return
        if path == "/api/chat/searxng-ensure":
            # chat tab selected with web search on: start SearXNG in the background (admin)
            self.chat_searxng_ep({}, ctx, lang, ensure=True)
            return
        if path == "/api/chat/websearch":
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            self.chat_websearch_ep(body, ctx, lang)
            return
        if path == "/api/chats" or path.startswith("/api/chats/"):
            # admin chat storage (family chats live in the device's localStorage, never here)
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            if path == "/api/chats/open-folder":
                # convenience button: open the chats folder in the PC's explorer (PC itself only)
                if not (ctx["local"] and s["local"]):
                    self.send_json(403, {"ok": False, "message": tr("Nur direkt am PC (127.0.0.1).", lang)})
                    return
                if chat_folder_open():
                    self.send_json(200, {"ok": True})
                else:
                    self.send_json(500, {"ok": False, "message": tr("Ordner liess sich nicht oeffnen.", lang)})
                return
            if path == "/api/chats":
                self.send_json(200, {"ok": True, "chat": chat_new(str(body.get("title") or ""), str(body.get("first") or "")[:200])})
                return
            rest = path[len("/api/chats/"):]
            cid, _, op = rest.rpartition("/")
            cid = unquote(cid)
            if op == "save" and cid:
                # same lock as chat/send: never overwrite a chat a running stream is appending to
                if not CHAT_LOCK.acquire(blocking=False):
                    self.send_json(409, {"ok": False, "code": "busy",
                                         "message": tr("Belegt: erst die laufende Antwort abwarten oder stoppen.", lang)})
                    return
                try:
                    c = chat_load(cid)
                    if not c:
                        self.send_json(404, {"ok": False, "message": "not_found"})
                        return
                    msgs = _chat_clean_messages(body.get("messages"))
                    c["messages"] = msgs
                    title = str(body.get("title") or "").strip()[:80]
                    if title:
                        c["title"] = title
                    elif not c.get("title"):
                        c["title"] = (_chat_msg_text(msgs[0]).strip()[:60] if msgs else "") or "Chat"
                    c["system_prompt"] = str(body.get("system_prompt") or "")[:4000]
                    # Weg B (18.12.): der Chat-Scope entfaellt - die gemeinsame
                    # Bibliothek wird immer ganz durchsucht. Ein alter rag_scope-
                    # Schluessel darf stillschweigend raus.
                    c.pop("rag_scope", None)
                    c["updated"] = now_str()
                    try:
                        chat_save(c)
                    except Exception:
                        self.send_json(500, {"ok": False, "message": "save_failed"})
                        return
                    self.send_json(200, {"ok": True, "chat": c})
                finally:
                    CHAT_LOCK.release()
                return
            if op == "rename" and cid:
                # rename at the top of the chat (Topse 13.12.): same lock as save, so a
                # running answer cannot race the rename
                if not str(body.get("title") or "").strip():
                    self.send_json(400, {"ok": False, "code": "empty_title"})
                    return
                if not CHAT_LOCK.acquire(blocking=False):
                    self.send_json(409, {"ok": False, "code": "busy",
                                         "message": tr("Belegt: erst die laufende Antwort abwarten oder stoppen.", lang)})
                    return
                try:
                    c = chat_rename(cid, body.get("title"))
                except ChatTitleTaken:
                    # plan T6: duplicate titles blocked right here (Topse: sofort abblocken)
                    self.send_json(409, {"ok": False, "code": "title_taken",
                                         "message": tr("Diesen Titel hat bereits ein anderer Chat.", lang)})
                    return
                finally:
                    CHAT_LOCK.release()
                if c is None:
                    self.send_json(404, {"ok": False, "message": "not_found"})
                    return
                self.send_json(200, {"ok": True, "chat": c})
                return
            if op == "delete" and cid:
                # plan T7 (R16): same non-blocking lock as save/rename - a chat that a
                # running stream is appending to must not be deleted (or rewritten).
                if not CHAT_LOCK.acquire(blocking=False):
                    self.send_json(409, {"ok": False, "code": "busy",
                                         "message": tr("Belegt: erst die laufende Antwort abwarten oder stoppen.", lang)})
                    return
                try:
                    deleted = chat_delete(cid)
                finally:
                    CHAT_LOCK.release()
                if not deleted:
                    self.send_json(404, {"ok": False, "message": "not_found"})
                    return
                self.send_json(200, {"ok": True})
                return
            self.send_json(404, {"ok": False, "message": "not_found"})
            return
        if path == "/api/rag/upload":
            # large documents (plan T3): raw body, admin only; the size check ran in do_POST
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            self.rag_upload_ep(ctx, lang, body_raw)
            return
        if path == "/api/rag/link":
            # one public page -> library document (Idee 24c): admin only, small JSON body
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            self.rag_link_ep(ctx, lang, body)
            return
        if path == "/api/rag/import":
            # Weg B folder import (Idee 23b, 18.12.): admin only, small JSON body
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            self.rag_import_ep(ctx, lang, body)
            return
        if path in ("/api/rag/scan", "/api/rag/scan-import"):
            # Weg B scan button (18.12.): compare a PC folder with the library, then
            # copy the new/changed files in - admin only, small JSON bodies
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            if path == "/api/rag/scan":
                self.rag_scan_ep(ctx, lang, body)
            else:
                self.rag_scan_import_ep(ctx, lang, body)
            return
        if path in ("/api/rag/share", "/api/rag/docs/delete", "/api/rag/docs/rename"):
            if ctx_role(ctx) != "admin":
                self.send_json(403, {"ok": False, "message": tr("Nur fuer Admin-Geraete.", lang)})
                return
            try:
                body = json.loads(body_raw or b"{}")
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            if path == "/api/rag/docs/delete":
                # 18.12., Punkt 4: ein einzelnes Dokument löschen (Zeile + Datei + Index-Chunks)
                try:
                    res = rag_doc_delete(int(body.get("doc")))
                except (TypeError, ValueError):
                    res = {"ok": False, "code": "not_found", "message": "Dokument nicht gefunden."}
            elif path == "/api/rag/docs/rename":
                try:
                    res = rag_doc_rename(int(body.get("doc")), body.get("name"))
                except (TypeError, ValueError):
                    res = {"ok": False, "code": "not_found", "message": "Dokument nicht gefunden."}
            else:   # /api/rag/share: release toggle (plan option B)
                try:
                    res = rag_doc_set_shared(int(body.get("doc")), bool(body.get("shared")))
                except (TypeError, ValueError):
                    res = {"ok": False, "code": "not_found", "message": "Dokument nicht gefunden."}
            res["message"] = tr(str(res.get("message") or ""), lang)
            self.send_json(200 if res.get("ok") else (404 if res.get("code") == "not_found" else 400), res)
            return
        if path.startswith("/devices/"):
            if not ctx["local"] or not s["local"]:
                self.send_html(403, T[lang]["only_local"])
                return
            item = (form.get("id") or [""])[0]
            if path == "/devices/approve":
                role = (form.get("role") or [""])[0]
                if role not in ROLES:
                    self.send_json(400, {"ok": False, "code": "invalid_role"})
                    return
                pair_approve(item, (form.get("label") or [""])[0], role)
            elif path == "/devices/role":
                device_set_role(item, (form.get("role") or [""])[0])
            elif path == "/devices/chat":
                raw = (form.get("chat") or [""])[0]
                if raw not in ("", "1"):
                    self.send_json(400, {"ok": False, "code": "invalid_chat"})
                    return
                device_set_chat(item, raw == "1")
            elif path == "/devices/reject":
                pair_reject(item)
            elif path == "/devices/revoke":
                device_revoke(item)
            self.redirect("/devices")
            return
        self.send_json(404, {"ok": False})

    def handle_login(self, ctx: dict, lang: str):
        ip, local = ctx["ip"], ctx["local"]
        nonce = secrets.token_urlsafe(16)
        body = self.read_body().decode("utf-8", "replace")
        form = parse_qs(body)
        lc, ck = self.lcsrf()
        mode = login_mode(ctx)
        if not self.lcsrf_ok((form.get("lcsrf") or [""])[0]):
            self.send_html(403, login_page(lang, nonce, lc, T[lang]["err_csrf"], mode), nonce, ck)
            return
        pw = (form.get("password") or [""])[0]
        if not local:
            dev = ctx["device"]
            if not pw:
                # sign in with this device's own key (already checked by the gate); role comes from the device record
                wait = login_locked(ip, local)
                if wait:
                    self.send_html(429, login_page(
                        lang, nonce, lc, T[lang]["err_lock"].format(s=max(1, wait // 60)), mode), nonce, ck)
                    return
                token, _s = session_new(False, dev["id"])
                log_action(f"Anmeldung per Geraetekey von {ip} ({dev.get('label', '')})")
                self.redirect("/", [self.mk_cookie(COOKIE_SESSION, token, SESSION_TTL), self.mk_cookie(COOKIE_NOAUTO, "", 0)])
                return
            if device_role(dev) != "admin":
                log_action(f"Abgelehnt: Passwort-Anmeldung von {ip} (Geraet ohne Admin-Rolle)")
                self.send_html(403, login_page(lang, nonce, lc, T[lang]["err_pw_admin"], mode), nonce, ck)
                return
        wait = login_locked(ip, local)
        if wait:
            self.send_html(429, login_page(lang, nonce, lc, T[lang]["err_lock"].format(s=max(1, wait // 60)), mode), nonce, ck)
            return
        try:
            real = read_password()
        except Exception:
            real = ""
        if real and hmac.compare_digest(pw.encode("utf-8"), real.encode("utf-8")):
            with LOCK:
                FAILS.pop(ip, None)
            token, _s = session_new(local, None if local else ctx["device"]["id"])
            who = "localhost" if local else ctx["device"].get("label", "")
            log_action(f"Anmeldung OK von {ip} ({who})")
            self.redirect("/", [self.mk_cookie(COOKIE_SESSION, token, SESSION_TTL), self.mk_cookie(COOKIE_NOAUTO, "", 0)])
        else:
            login_fail(ip, local)
            log_action(f"Anmeldung fehlgeschlagen von {ip}")
            time.sleep(1)
            self.send_html(401, login_page(lang, nonce, lc, T[lang]["err_pw"], mode), nonce, ck)


def main() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    RAG_LIB_DIR.mkdir(parents=True, exist_ok=True)   # Weg B (19.12.): data/rag/bibliothek gibt es ab dem ersten Start
    if not PW_FILE.exists() or len(read_password()) < 16:
        print("ERROR: password file missing or shorter than 16 characters.")
        sys.exit(1)
    cpu_pct()  # prime CPU counters
    hist_load()
    threading.Thread(target=hist_loop, name="history", daemon=True).start()
    class _Srv(ThreadingHTTPServer):
        def handle_error(self, request, client_address):
            pass

    _w = open_bind_warning()
    if _w:
        log_action(_w)
        try:
            print(_w)
        except Exception:
            pass
    srv = _Srv((BIND, PORT), Handler)
    srv.daemon_threads = True
    if TLS_ENABLED:
        if not (TLS_CERT.exists() and TLS_KEY.exists()):
            print(f"ERROR: tls.enabled but certificate/key missing ({TLS_CERT}). Run make-cert.ps1.")
            log_action("FEHLER: TLS aktiv, Zertifikat/Schluessel fehlt - Start abgebrochen")
            sys.exit(1)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(str(TLS_CERT), str(TLS_KEY))
        # handshake is done lazily in the per-connection thread, so a stalled client cannot block accept()
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True, do_handshake_on_connect=False)
    log_action(f"locAIdash gestartet auf {BIND}:{PORT} ({SCHEME})")
    if SEARXNG_AUTOSTART and not DRY_RUN:
        threading.Thread(target=_searxng_autostart, name="searxng-autostart", daemon=True).start()
    # Engine update check (27.12., 30.12.): read local versions + (if enabled) compare with GitHub,
    # detached; updates_loop repeats the request about once a day while locAIdash runs.
    threading.Thread(target=updates_loop, name="updates-check", daemon=True).start()
    srv.serve_forever()


if __name__ == "__main__":
    main()
