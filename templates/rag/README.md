# Knowledge library (RAG) — Template

Large documents (PDF, txt, md, docx) can be attached to the chat and searched by
question — **fully local**. Never cloud — the document never leaves the PC.
Embedding runs on the **CPU** (the GPU stays free).

Requirements: Python 3.10–3.12 (e.g. `py -3.12`) and internet **only** for the
one-time model download (~1.1 GB, `multilingual-e5-base`, MIT). The dashboard
itself stays package-free.

German: [README.de.md](README.de.md)

## Setup (once, PowerShell)

```powershell
# 1. own Python environment (the dashboard stays untouched)
py -3.12 -m venv C:\rag\.venv
C:\rag\.venv\Scripts\python.exe -m pip install fastembed pypdf

# 2. load the model + smoke test (once; downloads the model to C:\rag\models)
C:\rag\.venv\Scripts\python.exe <path>\templates\rag\rag.py check --model-dir C:\rag\models
```

Expected from the smoke test: one line `{"ok": true, "count": 1, "dim": 768}`.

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

- `max_upload_mb`: limit for large files in chat uploads. Up to **500**
  (effective 1–500; higher or invalid values are capped).
- `timeout_s`: time limit per document while indexing (default 1800).
- Without `enabled: true` and without `python_exe` the library stays off; the
  chat then rejects large files with the familiar size limit.

## Commands (mostly used by the dashboard only)

| Command | Input | Output |
| --- | --- | --- |
| `extract --in FILE --out PAGES.json [--max-bytes N]` | .pdf/.txt/.md/.docx | `{"pages": [{"page": 1 or null, "text": "..."}]}` |
| `embed --in CHUNKS.json --out VEC.bin --model-dir D` | `{"chunks": [{"text": "..."}]}` | vector file (header: count + dimension, then float32) |
| `query --question QUESTION --out VEC.bin --model-dir D` | one question | one vector file (same shape) |
| `check --model-dir D` | — | load/check the model and its downloads |

Errors come back as `{"ok": false, "error": "bad_ext|too_large|unreadable|no_text|failed"}`.
`no_text` means: the document has no text layer (e.g. a scan) — there is no OCR
here, and the dashboard reports that clearly.

The E5 model convention requires the prefixes `"passage: "` (documents) and
`"query: "` (question) — the script sets them automatically.

## Licenses (all dependencies, nothing is redistributed)

- `fastembed`: Apache-2.0 · `ONNX Runtime` (pulled in by fastembed): MIT
- `pypdf`: BSD-3-Clause
- `multilingual-e5-base` (intfloat, Hugging Face): MIT — downloaded once to
  `model_dir`, not part of the repository

The main license entry lives in `THIRD_PARTY_NOTICES.md`.