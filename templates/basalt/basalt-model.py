# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
# This program is free software under the GNU Affero General Public License v3 (see LICENSE); WITHOUT ANY WARRANTY.#
"""Shared model selection and loading for Basalt.

Neutral helper for the locAIdash Basalt buttons and for your own scripts.
Copy it into your Basalt folder (paths.basalt_root) as basalt-model.py.
The script uses its own folder as root, so no path editing is needed.

Human text goes to stderr, machine JSON goes to stdout (one JSON object per line).

Subcommands and exit codes:
  status                              0
  select [--file F] [--default] [--auto-if-one]   0 = chosen, 1 = missing/cancelled
  load --alias A                      0 = loaded or already loaded, 2 = blocked by Strata, 3 = load failed
  wait --alias A [--timeout N]        0 = loaded, 1 = timeout
  ensure-opencode --id ID [--ctx N]   0 = ok, 1 = not ok
  check-strata [--allow]              0 = ok, 2 = blocked
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

# --- Settings (adjust to your setup) ------------------------------------------
ROOT = Path(__file__).resolve().parent   # your Basalt folder (the script lives there)
MODELS_DIR = ROOT / "models"
CONFIG = ROOT / "basalt_config.json"
LAST_FILE = ROOT / "last-model.txt"
OPENCODE_JSONC = Path(os.path.expandvars(r"%USERPROFILE%\.config\opencode\opencode.jsonc"))
def _env_port() -> int:
    """Basalt server port. locAIdash sets LOCAIDASH_BASALT_PORT (decimal integer
    1..65535); missing, empty or invalid falls back to 8080, never raises."""
    raw = str(os.environ.get("LOCAIDASH_BASALT_PORT") or "").strip()
    if raw.isdigit():
        try:
            port = int(raw)
        except ValueError:      # absurdly long digit string (int conversion limit)
            port = 0
        if 1 <= port <= 65535:
            return port
    return 8080


PORT = _env_port()
BASE = f"http://127.0.0.1:{PORT}"
DEFAULT_CTX = 32768
DEFAULT_OUT = 8192
# Values a new entry in the config gets when a model file is registered:
DEFAULT_ENTRY = {
    "gpu": "0",
    "max-context": DEFAULT_CTX,
    "kv": "fp8",
    "vision": "dynamic",
}

# Multi-config support: Basalt 0.7 `basalt serve --config X` only switches between
# models listed in exactly that config. Models that need their own flags or context
# therefore get their own config file (e.g. basalt_config.<name>.json). Map a
# lowercase substring of the model file name to such a config here. Empty list =
# every model lives in the default config above. Example:
# EXTRA_CONFIGS = [
#     {
#         "match": "qwen4-35b-a3b",               # substring of the file name
#         "config": "basalt_config.qwen4.json",   # relative to ROOT, or absolute
#         "entry": {"gpu": "0", "max-context": 131072, "kv": "nvfp4",
#                   "max-running": 1, "vision": "dynamic"},
#         "flags": ["--drafter", "dflash2"],      # extra CLI flags for the server
#     },
# ]
EXTRA_CONFIGS = []
def extra_config_for(filename: str) -> dict | None:
    low = str(filename or "").lower()
    for c in EXTRA_CONFIGS:
        m = str(c.get("match", "")).lower()
        if m and m in low:
            return c
    return None


def config_path_for(filename: str) -> Path:
    c = extra_config_for(filename)
    if c:
        p = Path(str(c.get("config") or ""))
        if p.is_absolute():
            return p
        return ROOT / p
    return CONFIG


def entry_defaults(filename: str) -> dict:
    c = extra_config_for(filename)
    if c and c.get("entry"):
        return dict(c["entry"])
    return dict(DEFAULT_ENTRY)


def extra_flags(filename: str) -> list[str]:
    c = extra_config_for(filename)
    return list(c.get("flags") or []) if c else []


# Human text -> stderr, machine JSON -> stdout
def ev(*a, **k):
    k.setdefault("file", sys.stderr)
    print(*a, **k)


def out_json(obj):
    print(json.dumps(obj, ensure_ascii=False), flush=True)


def backup(path: Path) -> Path | None:
    path = Path(path)
    if not path.exists():
        return None
    ts = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    dest = path.with_name(path.name + f".bak-{ts}")
    if dest.exists():
        return dest
    shutil.copy2(path, dest)
    ev(f"Backup: {dest}")
    return dest


def nvidia_used_mib() -> int | None:
    try:
        p = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=8, errors="replace",
        )
        if p.returncode != 0:
            return None
        return int(p.stdout.strip().splitlines()[0].split()[0].replace(",", ".").split(".")[0])
    except Exception:
        return None


def task_running(*names: str) -> list[str]:
    found = []
    for name in names:
        try:
            p = subprocess.run(
                ["tasklist", "/FI", f"IMAGENAME eq {name}", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, timeout=8, errors="replace",
            )
            text = (p.stdout or "").strip()
            if text and "INFO:" not in text and name.lower() in text.lower():
                found.append(name)
        except Exception:
            pass
    return found


def strata_running() -> list[str]:
    return task_running("strata.exe", "strata-desktop.exe", "strata-vision.exe")


def basalt_running() -> bool:
    return bool(task_running("basalt.exe"))


def http_json(method: str, url: str, body=None, timeout=30):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(raw) if raw else {}
        except Exception:
            parsed = {"error": raw[:500]}
        return e.code, parsed
    except Exception as e:
        return 0, {"error": str(e)}


def health():
    code, data = http_json("GET", f"{BASE}/health", timeout=5)
    return data if code == 200 else None


def v1_models():
    code, data = http_json("GET", f"{BASE}/v1/models", timeout=8)
    if code != 200:
        return []
    items = data.get("data") or data.get("models") or []
    return items if isinstance(items, list) else []


def loaded_id() -> str | None:
    h = health()
    if h and h.get("loaded") and h.get("model"):
        return str(h["model"])
    for m in v1_models():
        st = m.get("status")
        val = st.get("value") if isinstance(st, dict) else st
        if val == "loaded" or (h and h.get("loaded")):
            return str(m.get("id") or "")
        if m.get("id"):
            return str(m["id"])
    return None


def list_files() -> list[Path]:
    if not MODELS_DIR.is_dir():
        return []
    return sorted(MODELS_DIR.glob("*.basalt"), key=lambda p: p.name.lower())
def load_config(path: Path | None = None) -> dict:
    path = Path(path) if path else CONFIG
    if not path.exists():
        return {
            "version": 2,
            "models": [],
            "engine": {"vram-reserve-mib": 700},
            "server": {"host": "127.0.0.1", "port": PORT},
        }
    return json.loads(path.read_text(encoding="utf-8"))


def save_config(cfg: dict, path: Path | None = None) -> None:
    path = Path(path) if path else CONFIG
    backup(path)
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def last_filename() -> str | None:
    if LAST_FILE.exists():
        name = LAST_FILE.read_text(encoding="utf-8").strip()
        if name and (MODELS_DIR / name).exists():
            return name
    return None


def remember(filename: str) -> None:
    LAST_FILE.write_text(filename.strip() + "\n", encoding="utf-8")


def pretty_alias(filename: str) -> str:
    stem = Path(filename).stem
    for suffix in (
        "-it-NVFP4-F8", "-it-NVFP4-DQ6_K", "-it-F8", "-NVFP4-F8",
        "-NVFP4-DQ6_K", "-NVFP4", "-DQ6_K", "-F8",
    ):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    return stem


def entry_for_file(cfg: dict, filename: str) -> dict | None:
    rel = f"models/{filename}".replace("\\", "/")
    for e in cfg.get("models") or []:
        if str(e.get("model", "")).replace("\\", "/") == rel:
            return e
    return None


def alias_for_file(cfg: dict, filename: str) -> str:
    e = entry_for_file(cfg, filename)
    if e and e.get("alias"):
        return str(e["alias"])
    return pretty_alias(filename)


def alias_for(filename: str) -> str:
    """Alias from the config that belongs to this model."""
    return alias_for_file(load_config(config_path_for(filename)), filename)


def default_index(files: list[Path], cfg: dict) -> int:
    current = loaded_id()
    if current:
        for i, f in enumerate(files):
            if alias_for(f.name) == current:
                return i
    last = last_filename()
    if last:
        for i, f in enumerate(files):
            if f.name == last:
                return i
    first = str((cfg.get("models") or [{}])[0].get("model", "")).replace("\\", "/")
    if first:
        for i, f in enumerate(files):
            if f"models/{f.name}" == first:
                return i
    return 0


def menu(files: list[Path], cfg: dict, auto_if_one: bool) -> Path | None:
    if not files:
        ev(f"No .basalt model found in {MODELS_DIR}.")
        return None
    if auto_if_one and len(files) == 1:
        ev(f"Found one model: {files[0].name}")
        return files[0]
    current = loaded_id()
    dflt = default_index(files, cfg)
    ev("Which model should be loaded?")
    ev("")
    for i, f in enumerate(files, 1):
        alias = alias_for(f.name)
        gib = f.stat().st_size / (1024 ** 3)
        marks = []
        if alias == current:
            marks.append("currently loaded")
        if i - 1 == dflt:
            marks.append("default")
        tag = f"  [{', '.join(marks)}]" if marks else ""
        ev(f"  {i}) {alias}  ({f.name}, {gib:.1f} GiB){tag}")
    ev("")
    ev(f"Enter a number, press Enter for default ({dflt + 1}), q to cancel.")
    try:
        raw = input("> ").strip()
    except EOFError:
        raw = ""
    if raw.lower() in {"q", "quit", "n", "nein"}:
        return None
    if raw == "":
        return files[dflt]
    if raw.isdigit() and 1 <= int(raw) <= len(files):
        return files[int(raw) - 1]
    ev(f"Invalid choice: {raw}")
    return None


def prepare(filename: str, prefer: bool = True) -> dict:
    cfg_path = config_path_for(filename)
    cfg = load_config(cfg_path)
    models = list(cfg.get("models") or [])
    by_rel = {str(e.get("model", "")).replace("\\", "/"): e for e in models}
    changed = False
    for f in list_files():
        if config_path_for(f.name) != cfg_path:
            continue  # models with their own config are not written into this file
        rel = f"models/{f.name}"
        if rel not in by_rel:
            entry = {"alias": pretty_alias(f.name), "model": rel, **entry_defaults(f.name)}
            models.append(entry)
            by_rel[rel] = entry
            changed = True
            ev(f"Config: registered {f.name} as {entry['alias']} in {cfg_path.name}.")
    rel = f"models/{filename}"
    if prefer:
        chosen = [e for e in models if str(e.get("model", "")).replace("\\", "/") == rel]
        others = [e for e in models if str(e.get("model", "")).replace("\\", "/") != rel]
        if chosen:
            new_models = chosen + others
            if [str(e.get("model")) for e in new_models] != [str(e.get("model")) for e in models]:
                models = new_models
                changed = True
    if changed:
        cfg["models"] = models
        save_config(cfg, cfg_path)
    else:
        cfg["models"] = models
    remember(filename)
    entry = entry_for_file(cfg, filename) or {}
    return {
        "file": filename,
        "alias": entry.get("alias") or pretty_alias(filename),
        "ctx": int(entry.get("max-context") or entry_defaults(filename).get("max-context") or DEFAULT_CTX),
        "config": str(cfg_path),
        "flags": extra_flags(filename),
        "changed": changed,
    }
def wait_loaded(alias: str, timeout: int = 300) -> tuple[bool, str | None]:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        h = health()
        mid = None
        if h:
            if h.get("loading"):
                ev(f"  loading: {h.get('percent') or '?'} %")
            if h.get("loaded") and h.get("model"):
                mid = str(h["model"])
        if not mid:
            mid = loaded_id()
        last = mid
        if mid and mid == alias and h and h.get("loaded") and not h.get("loading"):
            return True, mid
        if mid and alias is None and h and h.get("loaded"):
            return True, mid
        time.sleep(2)
    return False, last


def post_load(alias: str) -> tuple[int, dict]:
    return http_json("POST", f"{BASE}/v1/load", {"model": alias}, timeout=180)


def abort_if_strata(need_gpu: bool) -> dict | None:
    names = strata_running()
    if not names:
        return None
    if not need_gpu:
        return None
    msg = (
        "Strata is still running and probably holds the GPU memory "
        f"({', '.join(names)}). Unload the model in Strata and quit Strata first. "
        "Basalt and Strata cannot load a model at the same time."
    )
    ev(msg)
    return {"ok": False, "error": "strata", "message": msg, "strata": names}


def cmd_status(_):
    h = health()
    files = [f.name for f in list_files()]
    out_json({
        "basalt_running": basalt_running(),
        "health": h,
        "loaded": loaded_id(),
        "files": files,
        "last": last_filename(),
        "strata": strata_running(),
        "vram_mib": nvidia_used_mib(),
    })
    return 0


def cmd_select(args):
    cfg = load_config()
    files = list_files()
    if args.file:
        path = Path(args.file)
        if not path.suffix:
            path = MODELS_DIR / (args.file if args.file.endswith(".basalt") else args.file + ".basalt")
        elif not path.is_absolute():
            path = MODELS_DIR / path.name
        if not path.exists():
            ev(f"Model file missing: {path}")
            out_json({"ok": False, "error": "missing_file"})
            return 1
        chosen = path
    elif args.default or not sys.stdin.isatty():
        if not files:
            ev(f"No .basalt model found in {MODELS_DIR}.")
            out_json({"ok": False, "error": "no_models"})
            return 1
        chosen = files[default_index(files, cfg)]
        ev(f"Default choice: {chosen.name}")
    else:
        chosen = menu(files, cfg, auto_if_one=args.auto_if_one)
        if chosen is None:
            out_json({"ok": False, "error": "cancelled"})
            return 1
    info = prepare(chosen.name, prefer=True)
    current = loaded_id()
    running = bool(health() or basalt_running())
    already = bool(current and current == info["alias"])
    out_json({
        "ok": True,
        "file": chosen.name,
        "path": str(MODELS_DIR / chosen.name),
        "alias": info["alias"],
        "ctx": info["ctx"],
        "config": info["config"],
        "flags": info["flags"],
        "basalt_running": running,
        "loaded": current,
        "already_loaded": already,
        "need_start": not running,
        "need_switch": running and not already,
        "strata": strata_running(),
    })
    return 0


def cmd_load(args):
    alias = args.alias
    block = abort_if_strata(need_gpu=True)
    if block:
        out_json(block)
        return 2
    current = loaded_id()
    if current == alias:
        ev(f"Model {alias} is already loaded.")
        out_json({"ok": True, "alias": alias, "status": "already"})
        return 0
    ev(f"Switching to {alias} (POST /v1/load) ...")
    code, data = post_load(alias)
    if code == 200:
        ok, mid = wait_loaded(alias)
        if ok:
            ev(f"OK  {mid} is loaded.")
            out_json({"ok": True, "alias": mid or alias, "status": "loaded"})
            return 0
    ev(f"Load reply {code}: {json.dumps(data, ensure_ascii=False)[:400]}")
    out_json({"ok": False, "error": "load_failed", "http": code, "body": data, "need_restart": True})
    return 3
def cmd_wait(args):
    ev(f"Waiting until {args.alias} is loaded ...")
    ok, mid = wait_loaded(args.alias, timeout=args.timeout)
    out_json({"ok": ok, "alias": mid, "wanted": args.alias})
    return 0 if ok else 1


def ensure_opencode(model_id: str, ctx: int) -> dict:
    if not OPENCODE_JSONC.exists():
        return {"ok": False, "error": "missing_jsonc"}
    text = OPENCODE_JSONC.read_text(encoding="utf-8")
    key = f'"{model_id}":'
    # Only treat as present if it appears after the "basalt" provider models block.
    idx = text.find('"basalt"')
    if idx < 0:
        return {"ok": False, "error": "no_basalt_provider"}
    models_idx = text.find('"models"', idx)
    if models_idx < 0:
        return {"ok": False, "error": "no_basalt_models"}
    brace = text.find("{", models_idx)
    # find matching closing brace of models object
    depth = 0
    end = None
    for i, ch in enumerate(text[brace:], brace):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = i
                break
    if end is None:
        return {"ok": False, "error": "unclosed_models"}
    block = text[brace : end + 1]
    if key in block:
        return {"ok": True, "changed": False, "id": model_id}
    name = model_id.replace("-", " ") + " (Basalt)"
    line = f'        "{model_id}": {{ "name": "{name}", "limit": {{ "context": {ctx}, "output": {DEFAULT_OUT} }} }}'
    inner = text[brace + 1 : end].rstrip()
    if inner.strip():
        if not inner.rstrip().endswith(","):
            # last entry has no trailing comma; add one before new entry
            inner = inner.rstrip()
            insert = inner + ",\n" + line + "\n"
        else:
            insert = inner + "\n" + line + "\n"
    else:
        insert = "\n" + line + "\n"
    new_text = text[: brace + 1] + insert + text[end:]
    backup(OPENCODE_JSONC)
    OPENCODE_JSONC.write_text(new_text, encoding="utf-8")
    ev(f"OpenCode config: registered {model_id} under provider basalt.")
    return {"ok": True, "changed": True, "id": model_id}


def cmd_ensure_opencode(args):
    result = ensure_opencode(args.id, args.ctx or DEFAULT_CTX)
    out_json(result)
    return 0 if result.get("ok") else 1


def cmd_check_strata(args):
    names = strata_running()
    need = not args.allow
    block = abort_if_strata(need_gpu=need and bool(names))
    if block:
        out_json(block)
        return 2
    out_json({"ok": True, "strata": names})
    return 0


def main():
    if hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8")
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("status")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("select")
    s.add_argument("--file")
    s.add_argument("--default", action="store_true")
    s.add_argument("--auto-if-one", action="store_true")
    s.set_defaults(func=cmd_select)

    s = sub.add_parser("load")
    s.add_argument("--alias", required=True)
    s.set_defaults(func=cmd_load)

    s = sub.add_parser("wait")
    s.add_argument("--alias", required=True)
    s.add_argument("--timeout", type=int, default=300)
    s.set_defaults(func=cmd_wait)

    s = sub.add_parser("ensure-opencode")
    s.add_argument("--id", required=True)
    s.add_argument("--ctx", type=int, default=DEFAULT_CTX)
    s.set_defaults(func=cmd_ensure_opencode)

    s = sub.add_parser("check-strata")
    s.add_argument("--allow", action="store_true")
    s.set_defaults(func=cmd_check_strata)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main() or 0)
