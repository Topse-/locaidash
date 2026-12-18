# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse
r"""Local OCR helper for locAIdash (templates/ocr/ocr.py).

Runs inside its own venv - never inside the dashboard itself, which stays
standard-library only. Everything stays on this PC: images are read here
(RapidOCR + PP-OCRv6 models on the CPU, a few hundred MB peak), the GPU stays
free and nothing is sent anywhere; the pip install is the only internet step.

Communication runs over files (no big pipes) plus exactly one JSON line on
stdout:
    {"ok": true,  ...}
    {"ok": false, "error": "bad_ext|too_large|unreadable|no_text|failed", "detail": "..."}

Subcommands:
    ocr --in FILE --out OUT.json [--model-dir DIR] [--lang L] [--max-bytes N]
        FILE (.pdf or .jpg/.jpeg/.png/.webp/.bmp/.gif) -> OUT.json:
        {"pages": [{"page": N|null, "text": "..."}]}
        PDF: jede Seite wird gerendert (pypdfium2) und erkannt, Seitennummern
        ab 1. Bilder: page = null. Eine kaputte Seite kostet nur diesen Seiten-
        Text, nicht das ganze Dokument.
    check [--model-dir DIR] [--lang L]
        Engine einmal aufbauen und ein kleines Testbild erkennen (Smoke-Test).

Setup einmalig (PowerShell, Python 3.10-3.12):
    py -3.12 -m venv C:\ocr\.venv
    C:\ocr\.venv\Scripts\python.exe -m pip install rapidocr onnxruntime pypdfium2 pillow
    C:\ocr\.venv\Scripts\python.exe <hier>\ocr.py check
Dann in config.json:
    "chat": {"ocr": {"enabled": true,
                     "python_exe": "C:\\ocr\\.venv\\Scripts\\python.exe",
                     "model_dir": "C:\\ocr\\models",
                     "lang": "de",
                     "max_bytes": 100000000,
                     "timeout_s": 300}}
"""
import argparse
import json
import os
import sys
import tempfile

IMG_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif")
PDF_EXTS = (".pdf",)
DEFAULT_MAX_BYTES = 100_000_000     # 100 MB, wie das RAG-Upload-Limit
PDF_RENDER_SCALE = 2.0              # ~144 DPI: Erkennungsquote gegen Geschwindigkeit


def _fail(code: str, detail: str = "") -> None:
    """One JSON line on stdout, then exit - the only output channel."""
    print(json.dumps({"ok": False, "error": code, "detail": str(detail)[:300]},
                     ensure_ascii=False))
    sys.exit(1)


def _find_models(model_dir: str):
    """(det, rec, cls) ONNX files inside model_dir, by filename hint. None when the
    dir is missing or a kind is absent - RapidOCR then uses its own download cache."""
    out = [None, None, None]
    try:
        names = os.listdir(model_dir or "")
    except OSError:
        return out
    for n in names:
        low = n.lower()
        if not low.endswith(".onnx"):
            continue
        slot = 0 if "det" in low else 1 if "rec" in low else 2 if "cls" in low else None
        if slot is not None and out[slot] is None:
            out[slot] = os.path.join(model_dir, n)
    return out


def _make_engine(model_dir: str, lang: str):
    try:
        from rapidocr import RapidOCR
    except ImportError:
        _fail("failed", "rapidocr fehlt im venv: pip install rapidocr onnxruntime")
    params = {}
    det, rec, cls = _find_models(model_dir)
    if det:
        params["Det.model_path"] = det
    if rec:
        params["Rec.model_path"] = rec
    if cls:
        params["Cls.model_path"] = cls
    if lang:
        params["Rec.lang_type"] = lang     # PP-OCRv6: any supported lang code (de, en, fr, ...)
    try:
        return RapidOCR(params=params or None)
    except Exception as e:
        _fail("failed", f"Engine nicht baubar: {e}")


def _texts_from(res) -> list:
    """Recognised lines from whatever RapidOCR returned: a result object with
    .txts, or (older shapes) a tuple/list of [box, (text, score)] items."""
    if isinstance(res, tuple) and res and not hasattr(res, "txts"):
        res = res[0]
    txts = getattr(res, "txts", None)
    if txts is not None:
        return [str(t) for t in txts if str(t).strip()]
    out = []
    if isinstance(res, (list, tuple)):
        for item in res:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                pair = item[1]
                if isinstance(pair, (list, tuple)) and pair:
                    t = str(pair[0]).strip()
                    if t:
                        out.append(t)
            elif isinstance(item, str) and item.strip():
                out.append(item.strip())
    return out


def _ocr_image(engine, path: str) -> str:
    try:
        res = engine(path)
    except Exception as e:
        raise RuntimeError(f"Erkennung fehlgeschlagen: {e}")
    return "\n".join(_texts_from(res))


def cmd_ocr(args) -> None:
    src = str(args.in_path or "")
    ext = os.path.splitext(src)[1].lower()
    if ext not in IMG_EXTS + PDF_EXTS:
        _fail("bad_ext", f"Nicht unterstuetzt: {ext or '(keine Endung)'}")
    if not os.path.isfile(src):
        _fail("unreadable", "Datei nicht gefunden.")
    try:
        size = os.path.getsize(src)
    except OSError:
        _fail("unreadable", "Dateigroesse unlesbar.")
    if size > args.max_bytes:
        _fail("too_large", f"{size} Bytes ueberschreiten das Limit {args.max_bytes}")
    engine = _make_engine(args.model_dir or "", args.lang or "")
    pages = []
    if ext == ".pdf":
        try:
            import pypdfium2 as pdfium
        except ImportError:
            _fail("failed", "pypdfium2 fehlt im venv: pip install pypdfium2")
        try:
            pdf = pdfium.PdfDocument(src)
        except Exception as e:
            _fail("unreadable", f"PDF nicht lesbar: {e}")
        for i in range(len(pdf)):
            text = ""
            tmp_png = None
            try:
                bitmap = pdf[i].render(scale=PDF_RENDER_SCALE)
                img = bitmap.to_pil()
                fd, tmp_png = tempfile.mkstemp(prefix="locaidash-ocr-", suffix=".png")
                os.close(fd)
                img.save(tmp_png)
                text = _ocr_image(engine, tmp_png)
            except Exception as e:
                # eine kaputte Seite kostet nur diese Seite, nicht das Dokument
                print(f"# Seite {i + 1}: {e}", file=sys.stderr)
            finally:
                if tmp_png:
                    try:
                        os.unlink(tmp_png)
                    except OSError:
                        pass
            pages.append({"page": i + 1, "text": text.strip()})
    else:
        try:
            text = _ocr_image(engine, src)
        except RuntimeError as e:
            _fail("failed", str(e))
        pages.append({"page": None, "text": text.strip()})
    if not any(p["text"] for p in pages):
        _fail("no_text", "Im Dokument wurde kein Text erkannt.")
    try:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump({"pages": pages}, f, ensure_ascii=False)
    except OSError as e:
        _fail("failed", f"Ausgabe nicht schreibbar: {e}")
    print(json.dumps({"ok": True, "pages": len(pages)}, ensure_ascii=False))


def cmd_check(args) -> None:
    engine = _make_engine(args.model_dir or "", args.lang or "")
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        _fail("failed", "pillow fehlt im venv: pip install pillow")
    try:
        font = ImageFont.load_default(size=42)
    except TypeError:
        font = ImageFont.load_default()      # aelteres Pillow: kleine Standardschrift
    img = Image.new("RGB", (620, 120), "white")
    ImageDraw.Draw(img).text((20, 30), "OCR Smoke-Test 12345", fill="black", font=font)
    fd, tmp_png = tempfile.mkstemp(prefix="locaidash-ocr-check-", suffix=".png")
    os.close(fd)
    try:
        img.save(tmp_png)
        text = _ocr_image(engine, tmp_png)
    except RuntimeError as e:
        _fail("failed", str(e))
    finally:
        try:
            os.unlink(tmp_png)
        except OSError:
            pass
    print(json.dumps({"ok": True, "text": text.strip()}, ensure_ascii=False))


def main() -> None:
    ap = argparse.ArgumentParser(description="locAIdash OCR helper")
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("ocr")
    o.add_argument("--in", dest="in_path", required=True)
    o.add_argument("--out", required=True)
    o.add_argument("--model-dir", default="")
    o.add_argument("--lang", default="de")
    o.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    o.set_defaults(fn=cmd_ocr)
    c = sub.add_parser("check")
    c.add_argument("--model-dir", default="")
    c.add_argument("--lang", default="de")
    c.set_defaults(fn=cmd_check)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()