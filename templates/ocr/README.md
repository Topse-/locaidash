# Texterkennung (OCR) — Template

Gescannte PDFs und Fotos (jpg, png, webp, bmp, gif) werden durchsuchbarer Text —
**komplett lokal**. Die Bilder verlassen den PC nie; die Erkennung läuft auf der
**CPU** (RapidOCR + PP-OCRv5-Modelle, ONNX Runtime), die GPU bleibt frei. Das
Dashboard selbst bleibt paketfrei: der Helfer läuft in einer eigenen venv als
kurzer Unterprozess und ist danach sofort wieder weg.

Voraussetzungen: Python 3.10–3.12 (z. B. `py -3.12`) und Internet **nur** für den
einmaligen Modell-Download (~20 MB, PP-OCRv5 mobile, Apache-2.0).

## Einrichtung (einmalig, PowerShell)

```powershell
# 1. eigene Python-Umgebung (das Dashboard bleibt unberuehrt)
py -3.12 -m venv C:\ocr\.venv
C:\ocr\.venv\Scripts\python.exe -m pip install rapidocr onnxruntime pypdfium2 pillow

# 2. Smoke-Test (einmal; laedt die Modelle beim ersten Lauf automatisch)
C:\ocr\.venv\Scripts\python.exe <pfad>\templates\ocr\ocr.py check
```

Erwartet beim Smoke-Test eine Zeile `{"ok": true, "text": "OCR Smoke-Test 12345"}`
(kann leicht abweichen — entscheidend ist, dass die Engine laeuft).

## config.json

```json
"chat": {
  "ocr": {
    "enabled": true,
    "python_exe": "C:\\ocr\\.venv\\Scripts\\python.exe",
    "model_dir": "C:\\ocr\\models",
    "lang": "latin",
    "max_bytes": 100000000,
    "timeout_s": 300
  }
}
```

- `lang`: `"latin"` = PP-OCRv5-Latein-Modell (Deutsch, Englisch, ...). Der
  Schnellstart-Standard `"ch"` ist fuer Chinesisch/Englisch abgestimmt — fuer
  deutsche Scans `"latin"` lassen.
- `model_dir`: optional. Liegen hier ONNX-Dateien (det/rec/cls), werden sie
  benutzt; sonst nimmt RapidOCR seinen eigenen Download-Cache.
- `max_bytes`: Dateilimit (Standard 100 MB, wie das RAG-Upload-Limit).
- `timeout_s`: Zeitlimit pro Datei (Standard 300 Sekunden).
- Ohne `enabled: true` und ohne `python_exe` bleibt OCR aus: gescannte PDFs
  meldet der Chat wie bisher mit "kein Text". Fotos in der Bibliothek sind
  trotzdem durchsuchbar, wenn auf dem PC ein bildfähiges Modell geladen ist
  (letzte Zuflucht, siehe unten).

## Wofür das Dashboard ihn nutzt

- **Chat**: ein gescanntes PDF (ohne Textlayer) wird per OCR gelesen statt
  abgelehnt — wenn OCR eingerichtet ist.
- **Bibliothek**: Fotos (jpg, jpeg, png, webp, bmp, gif) werden als Dokumente
  angenommen und per OCR indexiert; gescannte PDFs fallen auf OCR zurueck,
  wenn der Textlayer leer ist.
- **Letzte Zuflucht (Vision)**: Findet die OCR in einem Bild keinen Text — oder
  ist OCR nicht eingerichtet — schreibt das gerade geladene bildfähige Modell
  eine kurze Beschreibung, damit das Bild durchsuchbar bleibt. Streng gated:
  nur wenn Basalt in `/health` `images: true` meldet; ohne Signal bleibt es
  bei der klaren Meldung. Das Bild verlässt dabei den PC nicht.

## Befehle (meist nur durch das Dashboard genutzt)

| Befehl | Eingabe | Ausgabe |
| --- | --- | --- |
| `ocr --in DATEI --out SEITEN.json [--model-dir D] [--lang L] [--max-bytes N]` | .pdf oder Bild | `{"pages": [{"page": 1 oder null, "text": "..."}]}` |
| `check [--model-dir D] [--lang L]` | — | Engine aufbauen + Testbild erkennen |

Fehler kommen als `{"ok": false, "error": "bad_ext|too_large|unreadable|no_text|failed"}`
zurueck. Eine kaputte PDF-Seite kostet nur diesen Seiten-Text, nicht das ganze
Dokument.

## Lizenzen (alles dependency, nichts wird mit ausgeliefert)

- `rapidocr`: Apache-2.0 · PP-OCRv5-Modelle (PaddlePaddle-Team): Apache-2.0
- `onnxruntime`: MIT
- `pypdfium2` (PDF-Rendern, PDFium-Bindung): Apache-2.0 (PDFium selbst: BSD-3)
- `pillow` (Bild-Verarbeitung): MIT-CMU (MIT-artig)

Der Haupt-Lizenz-Eintrag kommt in `THIRD_PARTY_NOTICES.md`.