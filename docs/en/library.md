# Library (local RAG)

The library is an **admin-only, optional** document store with local search
(RAG). It complements the chat's attachments (2.5 MB cap): everything bigger —
and whole folders — lives here, and chat questions search it automatically.
See the [Chat](chat.md) page for the chat side.

Related pages: [Chat](chat.md) · [Setup](setup.md) · [Configuration](configuration.md)

## Large documents: upload and PC path

Documents over the 2.5 MB attachment cap (`.txt`, `.md`, `.docx`, `.pdf`,
`.htm`, `.html`) are no longer rejected when the library is enabled — they
upload to it instead, with progress and a status chip (waiting → indexing →
ready; default limit 100 MB per document). A *From PC path* button (admin only)
imports a whole folder instead of uploading: type a folder on the PC, the
server walks it and copies the allowed documents itself — subfolders are kept,
symlinks and hidden files are ignored, at most 200 files per import. Documents
can be renamed and deleted in the library; renaming only changes the display
name in the database, the file on disk keeps its name.

## Photos and scans: OCR

The library also accepts photos — `.jpg`, `.jpeg`, `.png`, `.webp`, `.bmp` and
`.gif` — and makes them searchable: an optional OCR helper reads them on the
**CPU** (RapidOCR + PP-OCRv6 models, own venv; set up once:
`templates/ocr/README.md`, then `chat.ocr` in `config.json`). The same applies
to scanned PDFs: when a PDF has no text layer, indexing falls back to OCR.
Without OCR the entry stays with a clear message („OCR ist nicht bereit") —
the file is then not searchable. Never cloud: the images never leave the PC
and the GPU stays free.

If OCR finds no text in a photo (or OCR is not set up) and a **vision-capable
model** is loaded on the PC (Basalt reports `images` in `/health`), that model
writes a short, factual description as a last resort — so photos without text
stay searchable too. The description is indexed like ordinary text (the usual
approach in other RAG systems as well). Without a vision-capable model the
clear message stays. Never cloud: the image never leaves the PC.

## Fetch link (admin only) — one page from the internet

A *Fetch link* (*Link laden*) field in the library panel downloads **one web
page from the public internet** into the library and indexes it like an upload.
This is the second of exactly two features that load content from the internet
(the first is the web-search full text in the [chat](chat.md)). Public
http/https addresses only: the host must resolve to a public address and every
redirect target is re-checked (`rag_url_check` rejects private, loopback and
link-local addresses — an SSRF guard); the download itself runs via
`rag_url_fetch` with a size cap. New endpoint `POST /api/rag/link`.

## Search: vector search plus a keyword safety net

Indexing is fully local — own venv, embedding model on the CPU (the GPU stays
free), stored in `data/rag.sqlite3` — and chat questions search the library
automatically; every hit travels into the context with an honest source line
(collection or chat folder, document, page). A question now also matches the
chunks **word for word** (18.12.): a safety net for technical terms and error
codes the embedding model ranks poorly („Antastzyklus"). German and English
filler words never count; rare words dominate the ranking. Keyword hits the
vector search missed are appended after it (at most four), each with the same
honest source line. No new dependency: it runs over the chunk rows the vector
search already loaded. The chat's modes *Answer only from the library* and
*Cite sources* (see [Chat](chat.md)) steer how strictly every question is
answered from the library.

## Family devices

Family devices only see documents explicitly released for everyone (the
per-document sharing switch in the gear menu's *Library* entry).

## Setup (once)

`templates/rag/README.md` (own venv + one-time model download ~1.1 GB — the
only internet use during setup; afterwards the library stays local), then
`chat.rag` in `config.json`; off by default. For searchable photos and scans
set up `templates/ocr/README.md` as well (own venv; the models ship with the
RapidOCR package) and configure `chat.ocr` — also off by default. All components are installed
separately by the user under permissive licenses (MIT / Apache / BSD); nothing
is bundled — see [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md).