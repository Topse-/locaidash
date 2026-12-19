# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
r"""Local RAG helper for locAIdash (templates/rag/rag.py).

Runs inside its own venv — never inside the dashboard itself, which stays
standard-library only. Everything stays on this PC: documents are read here, the
embeddings are computed on the CPU (multilingual-e5-base, MIT, ~1.1 GB) and
nothing is sent anywhere except the one-time model download. The GPU stays free.

Communication runs over files (no big pipes) plus exactly one JSON line on
stdout:
    {"ok": true,  ...}
    {"ok": false, "error": "bad_ext|too_large|unreadable|no_text|failed", "detail": "..."}

Subcommands:
    extract --in FILE --out OUT.json [--max-bytes N]
        FILE (.pdf/.txt/.md/.docx/.htm/.html) -> OUT.json:
        {"pages": [{"page": N|null, "text": "..."}]}
        PDF pages are numbered from 1; docx/txt/md/htm/html have page = null
        (no page info). HTML keeps the visible text: script/style content is
        dropped, block elements become line breaks.
    embed --in CHUNKS.json --out VEC.bin --model-dir DIR
        CHUNKS.json: {"chunks": [{"text": "..."}]} -> VEC.bin: header struct "<ii"
        (count, dim), then count*dim normalized float32 values (little endian).
        Each chunk is embedded with the "passage: " prefix (E5 convention).
    query --question FRAGE --out VEC.bin --model-dir DIR
        The question gets the "query: " prefix; VEC.bin has the same format, count = 1.
    check --model-dir DIR
        Download/load the model once and embed one short text (smoke test).

Setup once (PowerShell, Python 3.10-3.12):
    py -3.12 -m venv C:\rag\.venv
    C:\rag\.venv\Scripts\python.exe -m pip install fastembed pypdf
    C:\rag\.venv\Scripts\python.exe <hier>\rag.py check --model-dir C:\rag\models
Then in config.json:
    "chat": {"rag": {"enabled": true,
                     "python_exe": "C:\\rag\\.venv\\Scripts\\python.exe",
                     "model_dir": "C:\\rag\\models",
                     "max_upload_mb": 500,
                     "timeout_s": 1800}}
"""
import argparse
import html
import html.parser
import json
import os
import re
import struct
import sys
import zipfile

MODEL = "intfloat/multilingual-e5-base"
DIM = 768

# The dashboard reads our output as UTF-8. Force that here instead of the Windows
# code page, so umlauts in documents can never crash the print.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def _fail(error: str, detail: str = "") -> int:
    print(json.dumps({"ok": False, "error": error, "detail": detail[:300]}, ensure_ascii=False))
    if detail:
        print(detail[:500], file=sys.stderr)
    return 0


def _expand(p: str) -> str:
    return os.path.expanduser(os.path.expandvars(str(p))) if p else ""


def _read_text_bytes(raw: bytes) -> str:
    """utf-8 first (a leading BOM is stripped; GF-Dateien haben oft eins),
    cp1252 as fallback (same rule as the dashboard's small attachments)."""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _extract_pdf(path: str, max_bytes: int):
    try:
        from pypdf import PdfReader
    except ImportError:
        return None, _fail("failed", "pypdf ist in diesem Python nicht installiert "
                                    "(pip install pypdf)")
    try:
        reader = PdfReader(path)
        pages = []
        for i, page in enumerate(reader.pages):
            try:
                text = page.extract_text() or ""
            except Exception:
                text = ""          # one broken page must not kill the whole document
            pages.append({"page": i + 1, "text": text})
    except Exception as e:
        return None, _fail("unreadable", f"PDF konnte nicht gelesen werden: {e}")
    return pages, None


def _extract_docx(path: str, max_bytes: int):
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", errors="replace")
    except Exception as e:
        return None, _fail("unreadable", f"DOCX konnte nicht gelesen werden: {e}")
    xml = re.sub(r"</w:p>", "\n", xml)                 # paragraph breaks
    text = html.unescape(re.sub(r"<[^>]+>", "", xml))  # drop the remaining markup
    pages = [{"page": None, "text": text}]
    return pages, None


# HTML -> Text (17.12., Idee 24): die GF-eDoc-Seiten (Fehlermeldungen, Handbuch-Blatt)
# sind reine HTML-Dateien. Der sichtbare Text zaehlt, das Markup nicht: Skripte/Styles
# fliegen raus, Block-Elemente werden zu Zeilenumbruechen, Entities loest der Parser.
_HTML_SKIP = {"script", "style", "noscript", "template"}
_HTML_BLOCK = {"p", "div", "br", "hr", "tr", "li", "ul", "ol", "table", "thead", "tbody",
               "tfoot", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "aside",
               "header", "footer", "nav", "main", "pre", "blockquote", "dl", "dd", "dt",
               "figure", "figcaption", "form", "fieldset", "address", "details", "summary"}


class _HtmlText(html.parser.HTMLParser):
    """Sammelt den sichtbaren Text einer HTML-Seite (convert_charrefs loest &amp; & co)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in _HTML_SKIP:
            self._skip += 1
        elif tag in _HTML_BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in _HTML_SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag in _HTML_BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _extract_html(path: str, max_bytes: int):
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        return None, _fail("unreadable", f"Datei nicht lesbar: {e}")
    p = _HtmlText()
    try:
        p.feed(_read_text_bytes(raw))
        p.close()
    except Exception as e:
        return None, _fail("unreadable", f"HTML konnte nicht gelesen werden: {e}")
    text = "".join(p.parts).replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t\u00a0]+", " ", text)      # Lauf von Leern -> ein Leer
    text = re.sub(r" *\n *", "\n", text)           # keine Leer um den Umbruch
    text = re.sub(r"\n{3,}", "\n\n", text)         # hoestens eine Leerzeile
    return [{"page": None, "text": text.strip()}], None


def _extract_plain(path: str, max_bytes: int):
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        return None, _fail("unreadable", f"Datei nicht lesbar: {e}")
    return [{"page": None, "text": _read_text_bytes(raw)}], None


def cmd_extract(a) -> int:
    src = _expand(a.src)
    if not os.path.isfile(src):
        return _fail("unreadable", f"Datei nicht gefunden: {src}")
    ext = os.path.splitext(src)[1].lower()
    if ext not in (".pdf", ".txt", ".md", ".docx", ".htm", ".html"):
        return _fail("bad_ext", f"Nicht unterstützt: {ext} "
                                "(erlaubt: .pdf .txt .md .docx .htm .html)")
    size = os.path.getsize(src)
    if a.max_bytes and size > a.max_bytes:
        return _fail("too_large", f"{size} Bytes > Limit {a.max_bytes} Bytes")
    if ext == ".pdf":
        pages, err = _extract_pdf(src, a.max_bytes)
    elif ext == ".docx":
        pages, err = _extract_docx(src, a.max_bytes)
    elif ext in (".htm", ".html"):
        pages, err = _extract_html(src, a.max_bytes)
    else:
        pages, err = _extract_plain(src, a.max_bytes)
    if err is not None:
        return err
    if not any((p["text"] or "").strip() for p in pages):
        # e.g. a scan without a text layer — the dashboard reports this clearly (no OCR)
        return _fail("no_text", "Das Dokument enthaelt keinen Text (Scan ohne Textlayer?).")
    out = _expand(a.out)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"pages": pages}, f, ensure_ascii=False)
    chars = sum(len(p["text"] or "") for p in pages)
    print(json.dumps({"ok": True, "pages": len(pages), "chars": chars}, ensure_ascii=False))
    return 0


def _get_model(model_dir: str):
    """fastembed with multilingual-e5-base registered as a custom model (its official
    custom-model path; the model itself is MIT and downloaded once into model_dir)."""
    try:
        from fastembed import TextEmbedding
        from fastembed.common.model_description import ModelSource, PoolingType
    except ImportError:
        return None, _fail("failed", "fastembed ist in diesem Python nicht installiert "
                                     "(pip install fastembed)")
    try:
        TextEmbedding.add_custom_model(
            model=MODEL,
            pooling=PoolingType.MEAN,
            normalization=True,
            sources=ModelSource(hf=MODEL),
            dim=DIM,
            model_file="onnx/model.onnx",
        )
        model = TextEmbedding(model_name=MODEL, cache_dir=model_dir or None)
    except Exception as e:
        return None, _fail("failed", f"Modell konnte nicht geladen werden: {e}")
    return model, None


def _write_vecs(path: str, vecs, dim: int) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as f:
        f.write(struct.pack("<ii", len(vecs), dim))
        for v in vecs:
            f.write(v.astype("<f4", copy=False).tobytes())


def _embed_texts(model, texts, prefix: str, out_path: str) -> int:
    try:
        vecs = list(model.embed([prefix + t for t in texts]))
    except Exception as e:
        return _fail("failed", f"Einbetten fehlgeschlagen: {e}")
    dim = vecs[0].shape[0] if vecs else DIM
    _write_vecs(out_path, vecs, dim)
    print(json.dumps({"ok": True, "count": len(vecs), "dim": dim}, ensure_ascii=False))
    return 0


def cmd_embed(a) -> int:
    try:
        with open(_expand(a.src), encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        return _fail("unreadable", f"Chunk-Datei nicht lesbar: {e}")
    texts = [str(c.get("text") or "") for c in (data.get("chunks") or [])]
    model, err = _get_model(_expand(a.model_dir))
    if err is not None:
        return err
    return _embed_texts(model, texts, "passage: ", _expand(a.out))


def cmd_query(a) -> int:
    q = (a.question or "").strip()
    if not q:
        return _fail("failed", "--question fehlt")
    model, err = _get_model(_expand(a.model_dir))
    if err is not None:
        return err
    return _embed_texts(model, [q], "query: ", _expand(a.out))


def cmd_check(a) -> int:
    model, err = _get_model(_expand(a.model_dir))
    if err is not None:
        return err
    return _embed_texts(model, ["Smoke-Test"], "passage: ", os.devnull)


def main() -> int:
    ap = argparse.ArgumentParser(description="Local RAG helper for locAIdash.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("extract", help="document -> pages JSON")
    p.add_argument("--in", dest="src", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--max-bytes", type=int, default=0, help="0 = no limit (the dashboard passes its limit)")
    p = sub.add_parser("embed", help="chunks JSON -> float32 vectors")
    p.add_argument("--in", dest="src", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--model-dir", default="")
    p = sub.add_parser("query", help="question -> float32 vector")
    p.add_argument("--question", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--model-dir", default="")
    p = sub.add_parser("check", help="download/load the model once (smoke test)")
    p.add_argument("--model-dir", default="")
    a = ap.parse_args()
    if a.cmd == "extract":
        return cmd_extract(a)
    if a.cmd == "embed":
        return cmd_embed(a)
    if a.cmd == "query":
        return cmd_query(a)
    return cmd_check(a)


if __name__ == "__main__":
    sys.exit(main())
