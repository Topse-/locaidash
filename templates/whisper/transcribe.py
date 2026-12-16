# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
r"""Local speech-to-text for locAIdash (templates/whisper/transcribe.py).

Runs inside its own faster-whisper venv — never inside the dashboard itself, which stays
standard-library only. The audio never leaves the PC.

Usage (one call per recording):
    <venv>\Scripts\python.exe transcribe.py --audio datei.webm [--model small]
                                            [--model-dir C:\whisper\models]
                                            [--language de]   (empty = auto-detect)
    <venv>\Scripts\python.exe transcribe.py --download-only --model small --model-dir ...

Prints exactly one JSON line on stdout:
    {"ok": true,  "text": "..."}
    {"ok": false, "error": "no_speech" | "failed", "detail": "..."}   (detail on stderr)

Setup once (PowerShell, Python 3.10-3.12):
    py -3.12 -m venv C:\whisper\.venv
    C:\whisper\.venv\Scripts\python.exe -m pip install faster-whisper
    C:\whisper\.venv\Scripts\python.exe <hier>\transcribe.py --download-only --model small --model-dir C:\whisper\models
Then in config.json:
    "chat": {"whisper": {"enabled": true,
                         "python_exe": "C:\\whisper\\.venv\\Scripts\\python.exe",
                         "model_dir": "C:\\whisper\\models",
                         "model_size": "small"}}
"""
import argparse
import json
import os
import sys

# The dashboard reads our output as UTF-8. Force that here instead of the Windows
# code page, so umlauts or hallucinated foreign words can never crash the print.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def _fail(error: str, detail: str = "") -> int:
    print(json.dumps({"ok": False, "error": error, "detail": detail[:300]}, ensure_ascii=False))
    if detail:
        print(detail[:500], file=sys.stderr)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Local Whisper transcription for locAIdash.")
    ap.add_argument("--audio", help="audio file to transcribe (webm/ogg/wav/mp4/...)")
    ap.add_argument("--model", default="small", help="model size or id (default: small)")
    ap.add_argument("--model-dir", default="", help="folder with the model files (created if needed)")
    ap.add_argument("--language", default="", help="force a language code (e.g. de); empty = auto")
    ap.add_argument("--download-only", action="store_true",
                    help="only download/verify the model, then exit")
    a = ap.parse_args()

    try:
        from faster_whisper import WhisperModel
        from faster_whisper.utils import download_model
    except ImportError:
        return _fail("failed", "faster-whisper ist in diesem Python nicht installiert "
                               "(pip install faster-whisper)")

    # compatibility: newer PyAV (av) dropped the "metadata_errors" argument that
    # faster-whisper passes to av.open() — drop it so older and newer av both work
    try:
        import av
        _av_open = av.open

        def _av_open_compat(*args, **kwargs):
            kwargs.pop("metadata_errors", None)
            return _av_open(*args, **kwargs)

        av.open = _av_open_compat
    except ImportError:
        pass

    model_dir = os.path.expanduser(os.path.expandvars(a.model_dir)) if a.model_dir else ""
    # a model folder with model.bin is used directly (offline); otherwise download it there
    have_local = bool(model_dir) and os.path.isfile(os.path.join(model_dir, "model.bin"))
    if have_local:
        ref = model_dir
    else:
        try:
            ref = download_model(a.model, output_dir=model_dir or None)
        except Exception as e:
            return _fail("failed", f"Modell-Download fehlgeschlagen: {e}")
    if a.download_only:
        print(json.dumps({"ok": True, "model": str(ref)}, ensure_ascii=False))
        return 0
    if not a.audio:
        return _fail("failed", "--audio fehlt")
    if not os.path.isfile(a.audio):
        return _fail("failed", f"Audiodatei nicht gefunden: {a.audio}")

    try:
        import onnxruntime  # noqa: F401  — only needed for the silence filter (vad_filter)
        vad = True
    except ImportError:
        vad = False
    try:
        wm = WhisperModel(ref, device="cpu", compute_type="int8",
                          download_root=model_dir or None)
        segments, info = wm.transcribe(a.audio, language=a.language or None, vad_filter=vad)
        text = " ".join(str(s.text).strip() for s in segments).strip()
    except Exception as e:
        return _fail("failed", f"Transkription fehlgeschlagen: {e}")

    if not text:
        return _fail("no_speech", "")
    print(json.dumps({"ok": True, "text": text}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
