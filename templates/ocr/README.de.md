# Texterkennung (OCR) — Vorlage

Gescannte PDFs und Fotos (jpg, jpeg, png, webp, bmp, gif) werden durchsuchbarer Text —
**komplett lokal**. Die Bilder verlassen den PC nie; die Erkennung läuft auf der
**CPU** (RapidOCR + PP-OCRv6-Modelle, ONNX Runtime), die GPU bleibt frei. Das
Dashboard selbst bleibt paketfrei: der Helfer läuft in einer eigenen venv als
kurzer Unterprozess und ist danach sofort wieder weg.

Voraussetzungen: Python 3.10–3.12 (z. B. `py -3.12`; fehlt der Befehl, zeigt
`py --list` die installierten Versionen an) und Internet **nur** für den
pip-Installationsschritt — die PP-OCRv6-Modelle (~30 MB, Apache-2.0) sind im
RapidOCR-Paket enthalten und werden nicht extra heruntergeladen.

## Einrichtung (einmalig, PowerShell)

```powershell
# 1. eigene Python-Umgebung (das Dashboard bleibt unberührt)
py -3.12 -m venv C:\ocr\.venv
C:\ocr\.venv\Scripts\python.exe -m pip install rapidocr onnxruntime pypdfium2 pillow

# 2. Smoke-Test (einmal; die Modelle sind im Paket enthalten)
C:\ocr\.venv\Scripts\python.exe <pfad>\templates\ocr\ocr.py check
```

Erwartet beim Smoke-Test eine Zeile `{"ok": true, "text": "OCR Smoke-Test 12345"}`
(kann leicht abweichen — entscheidend ist, dass die Engine läuft).

## config.json

```json
"chat": {
  "ocr": {
    "enabled": true,
    "python_exe": "C:\\ocr\\.venv\\Scripts\\python.exe",
    "model_dir": "C:\\ocr\\models",
    "lang": "de",
    "max_bytes": 100000000,
    "timeout_s": 300
  }
}
```

- `lang`: Sprachcode für PP-OCRv6, z. B. `"de"` (Standard), `"en"`, `"fr"`.
  Alle unterstützten Codes nutzen dasselbe mehrsprachige Modell — für
  Deutsch/Englisch reicht der Standard. Den früheren Wert `"latin"`
  (PP-OCRv5) kennt PP-OCRv6 nicht mehr.
- `model_dir`: optional. Liegen hier ONNX-Dateien (det/rec/cls), werden sie
  benutzt; sonst nimmt RapidOCR seinen eigenen Download-Cache.
- `max_bytes`: Dateilimit für Fotos (Standard 100 MB, unabhängig vom
  Dokumenten-Limit der Bibliothek).
- `timeout_s`: Zeitlimit pro Datei (Standard 300 Sekunden).
- OCR bleibt aus, sofern nicht beide Einstellungen `enabled: true` und ein
  gültiger `python_exe` vorhanden sind: gescannte PDFs meldet der Chat wie bisher
  mit "kein Text". Fotos in der Bibliothek sind trotzdem durchsuchbar, wenn auf
  dem PC ein bildfähiges Modell geladen ist (letzte Zuflucht, siehe unten).

## Wofür das Dashboard ihn nutzt

- **Chat**: ein gescanntes PDF (ohne Textschicht) wird per OCR gelesen statt
  abgelehnt — wenn OCR eingerichtet ist.
- **Bibliothek**: Fotos (jpg, jpeg, png, webp, bmp, gif) werden als Dokumente
  angenommen und per OCR indexiert; gescannte PDFs fallen auf OCR zurück,
  wenn die Textschicht leer ist.
- **Letzte Zuflucht (Vision)**: Findet die OCR in einem Bild keinen Text — oder
  ist OCR nicht eingerichtet — schreibt das gerade geladene bildfähige Modell
  eine kurze Beschreibung, damit das Bild durchsuchbar bleibt. Streng begrenzt:
  nur wenn Basalt in `/health` `images: true` meldet; ohne Signal bleibt es
  bei der klaren Meldung. Das Bild verlässt dabei den PC nicht.

## Befehle (meist nur durch das Dashboard genutzt)

| Befehl | Eingabe | Ausgabe |
| --- | --- | --- |
| `ocr --in DATEI --out SEITEN.json [--model-dir D] [--lang L] [--max-bytes N]` | .pdf/.jpg/.jpeg/.png/.webp/.bmp/.gif | `{"pages": [{"page": null, "text": "..."}]}` |
| `check [--model-dir D] [--lang L]` | — | Engine aufbauen und Testbild erkennen |

PDF-Seiten sind ab 1 nummeriert; Bilder verwenden `page: null`.

Fehler kommen als `{"ok": false, "error": "bad_ext|too_large|unreadable|no_text|failed"}`
zurück. Eine kaputte PDF-Seite kostet nur diesen Seiten-Text, nicht das ganze
Dokument.

## Lizenzen (alle Abhängigkeiten, nichts wird mit ausgeliefert)

- `rapidocr`: Apache-2.0 · PP-OCRv6-Modelle (PaddlePaddle-Team): Apache-2.0
- `onnxruntime`: MIT
- `pypdfium2` (PDF-Rendern, PDFium-Bindung): Apache-2.0 (PDFium selbst: BSD-3)
- `pillow` (Bild-Verarbeitung): MIT-CMU (MIT-artig)
- Hilfsbibliotheken von RapidOCR (u. a. `opencv-python-headless`, `shapely`,
  `pyclipper`, `omegaconf`): Apache-2.0 / BSD-3 / MIT

Der Haupt-Lizenz-Eintrag steht in [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md).