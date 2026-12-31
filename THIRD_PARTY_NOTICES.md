# Third-party notices

This project contains no third-party source code, icons or CDN assets. One
third-party font is bundled, see *Jost* below.
Checked before the first release (2026-12-05), re-checked 2026-12-31: `ui/index.html` has no external
script, stylesheet, font, image or URL references (it only calls its own server
with relative paths), and `locaidash.py` imports only Python standard-library
modules (`__future__`, `array`, `base64`, `concurrent.futures`, `contextlib`, `ctypes`,
`datetime`, `hashlib`, `hmac`, `html`, `html.parser`, `http`, `io`, `ipaddress`,
`json`, `os`, `pathlib`, `queue`, `re`, `secrets`, `shutil`, `socket`, `sqlite3`,
`ssl`, `struct`, `subprocess`, `sys`, `tempfile`, `threading`, `time`, `urllib`,
`zipfile`, `zlib`). Outbound HTTP stays local for the dashboard's own work:
status probes, model calls and the SearXNG query go to `127.0.0.1` or the LAN
address a service listens on. Internet access is limited to the user-triggered
content downloads below and the optional update check (at startup, then about once a day). With
`updates.enabled` (default `true`), the check requests the latest release metadata
for Basalt and Strata from GitHub in the background; it sends no chat, library,
device or settings data. The following content downloads happen only when the
user triggers them:

1. **Web search** (chat toggle *Websuche*, `POST /api/chat/send`): the loaded
   model first judges whether the question needs current information; when it
   does, `chat_search_rounds` reads the top hits in full — `_chat_fetch_articles`
   via `_chat_fetch_page_text` download the hit pages (http/https HTML/text
   only, no PDFs, size/timeout/character caps). The *Recherche* gear toggle
   only raises the caps (8 full texts and 24,000 characters instead of 3–5 and
   12,000).
2. **Fetch link** (library panel *Link laden*, admin only, `POST /api/rag/link`):
   downloads the one entered page via `rag_url_fetch`. Every URL and every
   redirect target passes `rag_url_check`, which accepts http/https only and
   rejects hosts resolving to private, loopback or link-local addresses (SSRF
   guard).
3. **Strata update** (Strata card *Update* button, admin only, `strata_update`):
   runs Strata's own `strata update` for Engine and Control, which downloads
   the new version from the internet; refused while Strata or Basalt is running.
4. **Basalt update** (Basalt card *Update* button, admin only, `basalt_update`):
   only when the admin confirms it, reads the latest release metadata from
   `api.github.com/repos/jesdga95/basalt` and downloads the official Windows
   x64 release archive from `github.com/jesdga95/basalt` (size and SHA-256
   checksum are checked) into a fresh staging folder that is removed
   afterwards. The archive is only unpacked into the user's own Basalt
   installation (`basalt_root`, with a backup of every overwritten file);
   locAIdash does not redistribute Basalt. Basalt is MIT licensed (Copyright
   (c) 2026 Jesús Gulfo). If `uv.lock` changed, the update runs `uv sync`,
   which may download Python packages from PyPI into the Basalt `.venv`;
   refused while Basalt or Strata runs or while another update runs.
5. **Strata model download** (optional start script `templates/strata/Strata-start.ps1`):
   launches Strata with `strata launch --yes`, which lets Strata download a
   missing model from the internet; the dashboard's start button warns about it.

**Jost** (`ui/fonts/*.woff2`): Copyright 2020 The Jost Project Authors
(<https://github.com/indestructible-type/Jost>), designed by Owen Earl. Licensed
under the SIL Open Font License 1.1 (SPDX: `OFL-1.1`); the full text ships in
[ui/fonts/OFL.txt](ui/fonts/OFL.txt). The files are Latin woff2 subsets (weights
300, 400, 400 italic, 500 and 700), served by `locaidash.py`; no font is fetched
from a CDN at runtime. The font files stay under the OFL and are not covered by
this project's AGPL-3.0-only license. The upstream license names no Reserved Font
Name. The other font choices in the gear menu (System, Roboto, Segoe UI, Arial,
Georgia, Cambria, Consolas, Trebuchet MS, Verdana, Calibri) are not bundled; they
use fonts already installed on the device.

The interface drawings (ring logo, arrows, copy icon) are original inline SVG and
CSS made for this project.

The badges in `docs/badges/` are original SVG files created for this project.

It uses only the Python standard library at runtime (PSF License; nothing is
redistributed). `make-cert.ps1` calls the `openssl` binary shipped with Git for
Windows (not redistributed here).

Optional integrations talk to separately installed programs over local HTTP or
the command line; none are bundled:
Basalt (MIT), Strata (MIT), Open WebUI (own license with branding clause),
SearXNG, OpenCode, NVIDIA `nvidia-smi`.

The optional voice-input feature (`templates/whisper/`) transcribes with the
OpenAI Whisper speech-recognition model (MIT) via faster-whisper (MIT) and
CTranslate2 (MIT); audio decoding uses PyAV (BSD-3-Clause), whose binary
wheels bundle FFmpeg libraries (mostly LGPL). None of these are redistributed
by this project: users install them themselves into a local virtual
environment, the model file is downloaded by the user, and no audio ever
leaves the machine. The project's own license (AGPL-3.0-only) is unaffected —
these permissive licenses may be combined with it.

The optional library feature (`templates/rag/`) indexes large documents with
fastembed (Apache-2.0) using the multilingual-e5-base embedding model (MIT);
it pulls in ONNX Runtime (MIT), tokenizers (Apache-2.0), huggingface-hub
(Apache-2.0) and numpy (BSD-3-Clause, whose wheels also carry small
components under MIT/BSD-0/Zlib/CC0), and PDF text extraction uses pypdf
(BSD-3-Clause). None of these are redistributed by this project: users
install them themselves into a local virtual environment, the model file is
downloaded by the user, embedding runs on the CPU, and no document ever
leaves the machine. The project's own license (AGPL-3.0-only) is unaffected —
these permissive licenses may be combined with it.

The optional OCR feature (`templates/ocr/`) reads photos and scanned PDFs with
RapidOCR (Apache-2.0) using the PP-OCRv6 models (Apache-2.0, bundled with the
RapidOCR package) via ONNX Runtime (MIT); the RapidOCR stack additionally
pulls in OpenCV headless (Apache-2.0), Shapely (BSD-3-Clause), pyclipper
(MIT), OmegaConf (MIT) and NumPy (BSD-3-Clause); PDF pages are rendered with
pypdfium2 (Apache-2.0, binding PDFium, BSD-3) and images are handled with
Pillow (MIT-CMU). None of these are redistributed by this project: users
install them themselves into a local virtual environment, recognition runs
on the CPU, and no image ever leaves the machine. The project's own license
(AGPL-3.0-only) is unaffected — these permissive licenses may be combined
with it.

All product names are trademarks of their respective owners. This project is
not affiliated with or endorsed by them.

The logo in docs/logo.jpg was created with an AI image generator (Grok);
see the README.
