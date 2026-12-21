# Sprach-Eingabe (Whisper) — Vorlage

Der Chat bekommt einen Mikrofon-Knopf: aufnehmen, **lokal** umschreiben, der Text steht
im Eingabefeld. Niemals in der Cloud — die Audiodatei verlässt den PC nicht.

Voraussetzungen: Python 3.10–3.12 (z. B. `py -3.12`) und Internet **nur** für den
einmaligen Modell-Download. Das Dashboard selbst bleibt paketfrei.

## Einrichtung (einmalig, PowerShell)

```powershell
# 1. eigene Python-Umgebung (das Dashboard bleibt unberührt)
py -3.12 -m venv C:\whisper\.venv
C:\whisper\.venv\Scripts\python.exe -m pip install faster-whisper

# 2. Sprachmodell laden (einmal, ~470 MB für "small"; "base" ~140 MB ist schneller
#    aber bei Deutsch deutlich schlechter)
C:\whisper\.venv\Scripts\python.exe <pfad>\templates\whisper\transcribe.py `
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

- `script`: optional, sonst gilt `templates\whisper\transcribe.py` aus dem locAIdash-Ordner.
- `language`: `"de"` erzwingt Deutsch; leer lässt das Modell die Sprache erkennen.
- `timeout_s` (Standard 180) und `max_bytes` (Standard 3.000.000) sind optional.

## Test

```powershell
# mit einer eigenen Aufnahme:
C:\whisper\.venv\Scripts\python.exe <pfad>\templates\whisper\transcribe.py --audio test.webm --model-dir C:\whisper\models
```

Erwartet: eine Zeile `{"ok": true, "text": "..."}`.

Läuft auf der CPU (kein VRAM nötig). Die erste Aufnahme nach dem Start dauert etwas
(lädt das Modell); danach geht es schneller.
