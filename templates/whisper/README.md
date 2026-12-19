# Voice input (Whisper) — Template

The chat gets a microphone button: record, transcribe **locally**, the text
lands in the input field. Never cloud — the audio file never leaves the PC.

Requirements: Python 3.10–3.12 (e.g. `py -3.12`) and internet **only** for the
one-time model download. The dashboard itself stays package-free.

German: [README.de.md](README.de.md)

## Setup (once, PowerShell)

```powershell
# 1. own Python environment (the dashboard stays untouched)
py -3.12 -m venv C:\whisper\.venv
C:\whisper\.venv\Scripts\python.exe -m pip install faster-whisper

# 2. load the speech model (once, ~470 MB for "small"; "base" is ~140 MB and
#    faster but clearly worse for German)
C:\whisper\.venv\Scripts\python.exe <path>\templates\whisper\transcribe.py `
    --download-only --model small --model-dir C:\whisper\models
```

## config.json

```json
"chat": {
  "whisper": {
    "enabled": true,
    "python_exe": "C:\\whisper\\.venv\\Scripts\\python.exe",
    "model_dir": "C:\\whisper\\models",
    "model_size": "small",
    "language": ""
  }
}
```

- `script`: optional, otherwise `templates\whisper\transcribe.py` from the
  locAIdash folder is used.
- `language`: `"de"` forces German; empty lets the model detect the language.
- `timeout_s` (default 180) and `max_bytes` (default 3,000,000) are optional.

## Test

```powershell
# with your own recording:
C:\whisper\.venv\Scripts\python.exe <path>\templates\whisper\transcribe.py --audio test.webm --model-dir C:\whisper\models
```

Expected: one line `{"ok": true, "text": "..."}`.

Runs on the CPU (no VRAM needed). The first recording after start takes a
moment (it loads the model); after that it is faster.