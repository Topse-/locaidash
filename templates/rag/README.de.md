# Wissens-Bibliothek (RAG) — Vorlage

Große Dokumente können an den Chat angehängt und per Frage durchsucht werden. Die
Bibliothek akzeptiert PDF-, TXT-, MD-, DOCX-, HTM- und HTML-Dateien. Angehängte
Dokumente werden **komplett lokal** verarbeitet und verlassen den PC nicht. Beim
Import eines öffentlichen Links wird die Seite dagegen vom Internet geladen. Die
Einbettung läuft auf der **CPU** (die GPU bleibt frei).

Voraussetzungen: Python 3.10–3.12 (z. B. `py -3.12`) und Internet **nur** für den
einmaligen Modell-Download (~1.1 GB, `multilingual-e5-base`, MIT). Das Dashboard
selbst bleibt paketfrei.

## Einrichtung (einmalig, PowerShell)

```powershell
# 1. eigene Python-Umgebung (das Dashboard bleibt unberührt)
py -3.12 -m venv C:\rag\.venv
C:\rag\.venv\Scripts\python.exe -m pip install fastembed pypdf

# 2. Modell laden + Smoke-Test (einmal, lädt das Modell nach C:\rag\models)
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

- `max_upload_mb`: Limit für große Dokumente bei Bibliotheks-Importen und Uploads.
  Es geht bis zu **500** (wirksam 1–500; höhere oder ungültige Werte werden gekappt).
- `timeout_s`: Zeitlimit pro Dokument während der Indexierung (Standard 1800).
- Die Bibliothek bleibt aus, sofern nicht beide Einstellungen `enabled: true` und
  ein gültiger `python_exe` vorhanden sind. Der Chat lehnt große Dateien dann mit
  dem bisher bekannten Limit ab.

## Befehle (meist nur durch das Dashboard genutzt)

| Befehl | Eingabe | Ausgabe |
| --- | --- | --- |
| `extract --in DATEI --out SEITEN.json [--max-bytes N]` | .pdf/.txt/.md/.docx/.htm/.html | `{"pages": [{"page": null, "text": "..."}]}` |
| `embed --in CHUNKS.json --out VEC.bin --model-dir D` | `{"chunks": [{"text": "..."}]}` | Vektordatei (Kopf: Anzahl + Dimension, dann float32) |
| `query --question FRAGE --out VEC.bin --model-dir D` | eine Frage | eine Vektordatei (gleiche Form) |
| `check --model-dir D` | — | Modell laden und Downloads prüfen |

PDF-Seiten sind ab 1 nummeriert; andere Formate verwenden `page: null`.

Fehler kommen als `{"ok": false, "error": "bad_ext|too_large|unreadable|no_text|failed"}`
zurück. `no_text` heißt: das Dokument hat keine Textschicht (z. B. ein Scan) — es gibt
keine OCR-Erkennung; das Dashboard meldet das klar.

Die E5-Modell-Konvention verlangt die Präfixe `"passage: "` (Dokumente) und
`"query: "` (Frage) — das Skript setzt sie automatisch.

## Lizenzen (alle Abhängigkeiten, nichts wird mit ausgeliefert)

- `fastembed`: Apache-2.0 · `ONNX Runtime` (wird von fastembed mitinstalliert): MIT
- `pypdf`: BSD-3-Clause
- `multilingual-e5-base` (intfloat, Hugging Face): MIT — wird einmalig nach
  `model_dir` geladen und nicht mit dem Projekt ausgeliefert

Der Haupt-Lizenz-Eintrag steht in [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md).
