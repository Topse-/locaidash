# Wissens-Bibliothek (RAG) — Template

Große Dokumente (PDF, txt, md, docx) können an den Chat angehängt und per Frage
durchsucht werden — **komplett lokal**. Nie Cloud — das Dokument verlässt den PC
nicht. Die Einbettung läuft auf der **CPU** (die GPU bleibt frei).

Voraussetzungen: Python 3.10–3.12 (z. B. `py -3.12`) und Internet **nur** für den
einmaligen Modell-Download (~1.1 GB, `multilingual-e5-base`, MIT). Das Dashboard
selbst bleibt paketfrei.

## Einrichtung (einmalig, PowerShell)

```powershell
# 1. eigene Python-Umgebung (das Dashboard bleibt unberuehrt)
py -3.12 -m venv C:\rag\.venv
C:\rag\.venv\Scripts\python.exe -m pip install fastembed pypdf

# 2. Modell laden + Smoke-Test (einmal, laedt das Modell nach C:\rag\models)
C:\rag\.venv\Scripts\python.exe <pfad>\templates\rag\rag.py check --model-dir C:\rag\models
```

Erwartet beim Smoke-Test: eine Zeile `{"ok": true, "count": 1, "dim": 768}`.

## config.json

```json
"chat": {
  "rag": {
    "enabled": true,
    "python_exe": "C:\\rag\\.venv\\Scripts\\python.exe",
    "model_dir": "C:\\rag\\models",
    "max_upload_mb": 500,
    "timeout_s": 1800
  }
}
```

- `max_upload_mb`: Limit fuer große Dateien im Chat-Upload. Es geht bis zu **500**
  (wirksam 1–500; höhere oder ungültige Werte werden gekappt).
- `timeout_s`: Zeitlimit pro Dokument waehrend der Indexierung (Standard 1800).
- Ohne `enabled: true` und ohne `python_exe` bleibt die Bibliothik aus; der Chat
  lehnt große Dateien dann mit dem bisher bekannten Limit ab.

## Befehle (meist nur durch das Dashboard genutzt)

| Befehl | Eingabe | Ausgabe |
| --- | --- | --- |
| `extract --in DATEI --out SEITEN.json [--max-bytes N]` | .pdf/.txt/.md/.docx | `{"pages": [{"page": 1 oder null, "text": "..."}]}` |
| `embed --in CHUNKS.json --out VEC.bin --model-dir D` | `{"chunks": [{"text": "..."}]}` | Vektordatei (Kopf: Anzahl + Dimension, dann float32) |
| `query --question FRAGE --out VEC.bin --model-dir D` | eine Frage | eine Vektordatei (gleiche Form) |
| `check --model-dir D` | — | Modell laden/Downloads pruefen |

Fehler kommen als `{"ok": false, "error": "bad_ext|too_large|unreadable|no_text|failed"}`
zurück. `no_text` heißt: das Dokument hat keinen Textlayer (z. B. ein Scan) — es gibt
kein OCR, das Dashboard meldet das klar.

Die E5-Modell-Konvention verlangt die Präfixe `"passage: "` (Dokumente) und
`"query: "` (Frage) — das Script setzt sie automatisch.

## Lizenzen (alles dependency, nichts wird mit ausgeliefert)

- `fastembed`: Apache-2.0 · `ONNX Runtime` (zieht fastembed): MIT
- `pypdf`: BSD-3-Clause
- `multilingual-e5-base` (intfloat, Hugging Face): MIT — wird einmalig nach
  `model_dir` geladen, liegt nicht im Repository

Der Haupt-Lizenz-Eintrag kommt in `THIRD_PARTY_NOTICES.md` (Schnitt 8 des Plans).
