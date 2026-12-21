# Text recognition (OCR) — Template

Scanned PDFs and photos (jpg, jpeg, png, webp, bmp, gif) become searchable text —
**fully local**. The images never leave the PC; recognition runs on the
**CPU** (RapidOCR + PP-OCRv6 models, ONNX Runtime), the GPU stays free. The
dashboard itself stays package-free: the helper runs in its own venv as a
short-lived subprocess and is gone right after.

Requirements: Python 3.10–3.12 (e.g. `py -3.12`; if the command is missing,
`py --list` shows the installed versions) and internet **only** for the pip
install step — the PP-OCRv6 models (~30 MB, Apache-2.0) ship inside the
RapidOCR package and are not downloaded separately.

German: [README.de.md](README.de.md)

## Setup (once, PowerShell)

```powershell
# 1. own Python environment (the dashboard stays untouched)
py -3.12 -m venv C:\ocr\.venv
C:\ocr\.venv\Scripts\python.exe -m pip install rapidocr onnxruntime pypdfium2 pillow

# 2. smoke test (once; the models ship inside the package)
C:\ocr\.venv\Scripts\python.exe <path>\templates\ocr\ocr.py check
```

Expected from the smoke test: one line `{"ok": true, "text": "OCR Smoke-Test 12345"}`
(may vary slightly — what matters is that the engine runs).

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

- `lang`: language code for PP-OCRv6, e.g. `"de"` (default), `"en"`, `"fr"`.
  All supported codes use the same multilingual model — the default is enough
  for German/English. The former value `"latin"` (PP-OCRv5) is no longer
  known to PP-OCRv6.
- `model_dir`: optional. If ONNX files (det/rec/cls) are here, they are used;
  otherwise RapidOCR uses its own download cache.
- `max_bytes`: file limit for photos (default 100 MB, independent of the
  library's document limit).
- `timeout_s`: time limit per file (default 300 seconds).
- OCR stays off unless both `enabled: true` and a valid `python_exe` are set:
  the chat reports scanned PDFs as "no text" like before. Photos in the library
  are still searchable when a vision-capable model is loaded on the PC (last
  resort, see below).

## What the dashboard uses it for

- **Chat**: a scanned PDF (without text layer) is read via OCR instead of
  being rejected — when OCR is set up.
- **Library**: photos (jpg, jpeg, png, webp, bmp, gif) are accepted as
  documents and indexed via OCR; scanned PDFs fall back to OCR when the text
  layer is empty.
- **Last resort (vision)**: when OCR finds no text in an image — or OCR is
  not set up — the currently loaded vision-capable model writes a short
  description so the image stays searchable. Strictly limited: only when Basalt
  reports `images: true` in `/health`; without that signal the clear message
  stays. The image never leaves the PC.

## Commands (mostly used by the dashboard only)

| Command | Input | Output |
| --- | --- | --- |
| `ocr --in FILE --out PAGES.json [--model-dir D] [--lang L] [--max-bytes N]` | .pdf/.jpg/.jpeg/.png/.webp/.bmp/.gif | `{"pages": [{"page": null, "text": "..."}]}` |
| `check [--model-dir D] [--lang L]` | — | build the engine + recognize a test image |

PDF pages are numbered from 1; images use `page: null`.

Errors come back as `{"ok": false, "error": "bad_ext|too_large|unreadable|no_text|failed"}`.
A broken PDF page only costs that page's text, not the whole document.

## Licenses (all dependencies, nothing is redistributed)

- `rapidocr`: Apache-2.0 · PP-OCRv6 models (PaddlePaddle team): Apache-2.0
- `onnxruntime`: MIT
- `pypdfium2` (PDF rendering, PDFium binding): Apache-2.0 (PDFium itself: BSD-3)
- `pillow` (image processing): MIT-CMU (MIT-like)
- RapidOCR helper libraries (incl. `opencv-python-headless`, `shapely`,
  `pyclipper`, `omegaconf`): Apache-2.0 / BSD-3 / MIT

The main license entry lives in [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md).