#!/usr/bin/env python3
"""Word-level PDF extraction with bounding boxes.

Everything downstream (column detection, reading order, table cells, verbatim
anchoring) needs words, not pre-merged text blocks, so this layer keeps one
record per word:

  {x0, y0, x1, y1, text}   coordinates in pt, top-left origin

Backends, in priority order:
  1. PyMuPDF (fitz)  page.get_text("words")  - preferred when available
  2. pdftotext -bbox-layout (poppler)        - zero-dependency fallback

Output words.json:
  meta:  {file, pages, backend, has_text_layer, encrypted}
  pages: [{page, width, height, words: [...]}]
  status: ok | partial | failed
  warnings: [...]

A page with no words is recorded honestly (has_text_layer=False) so the caller
can route it to OCR instead of guessing content.

Usage:
  python pdf_words.py --pdf paper.pdf --out words.json [--pages 1-3,5]
"""
from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

CID_RE = re.compile(r"\(cid:\s*\d+\)")
REPLACEMENT_RE = re.compile(r"[\ufffd\ufffe\uffff]")


def _try_import(module):
    try:
        return __import__(module)
    except Exception:
        return None


fitz = _try_import("fitz")


def extract_fitz(pdf_path, pages_filter):
    doc = fitz.open(str(pdf_path))
    meta = {"pages": doc.page_count, "backend": "pymupdf",
            "has_text_layer": True,
            "encrypted": bool(doc.needs_pass or doc.is_encrypted)}
    pages, warnings = [], []
    for pno in range(doc.page_count):
        if pages_filter and pno + 1 not in pages_filter:
            continue
        page = doc[pno]
        words = []
        for w in page.get_text("words"):
            x0, y0, x1, y1, text = w[0], w[1], w[2], w[3], w[4]
            if not text.strip():
                continue
            if CID_RE.search(text) or REPLACEMENT_RE.search(text):
                warnings.append(f"page {pno+1}: undecodable glyph in {text[:30]!r}")
            words.append({"x0": round(x0, 2), "y0": round(y0, 2),
                          "x1": round(x1, 2), "y1": round(y1, 2), "text": text})
        if not words:
            meta["has_text_layer"] = False
        pages.append({"page": pno + 1, "width": page.rect.width,
                      "height": page.rect.height, "words": words})
    return meta, pages, warnings


def extract_pdftotext(pdf_path, pages_filter):
    exe = shutil.which("pdftotext")
    if not exe:
        raise RuntimeError("pdftotext not found")
    out = subprocess.run([exe, "-bbox-layout", "-enc", "UTF-8",
                          str(pdf_path), "-"],
                         capture_output=True, text=True,
                         encoding="utf-8", errors="replace")
    if out.returncode != 0:
        raise RuntimeError(f"pdftotext failed: {out.stderr[:200]}")
    raw = out.stdout
    meta = {"backend": "pdftotext", "has_text_layer": True, "encrypted": False}
    pages, warnings = [], []
    page_re = re.compile(r'<page width="([\d.]+)" height="([\d.]+)">(.*?)</page>', re.S)
    word_re = re.compile(
        r'<word xMin="([\d.\-]+)" yMin="([\d.\-]+)" xMax="([\d.\-]+)" yMax="([\d.\-]+)">(.*?)</word>',
        re.S)
    pno = 0
    for m in page_re.finditer(raw):
        pno += 1
        if pages_filter and pno not in pages_filter:
            continue
        w, h, body = float(m.group(1)), float(m.group(2)), m.group(3)
        words = []
        for wm in word_re.finditer(body):
            x0, y0, x1, y1 = (float(wm.group(i)) for i in range(1, 5))
            text = html.unescape(wm.group(5))
            if not text.strip():
                continue
            if CID_RE.search(text) or REPLACEMENT_RE.search(text):
                warnings.append(f"page {pno}: undecodable glyph in {text[:30]!r}")
            words.append({"x0": round(x0, 2), "y0": round(y0, 2),
                          "x1": round(x1, 2), "y1": round(y1, 2), "text": text})
        if not words:
            meta["has_text_layer"] = False
        pages.append({"page": pno, "width": w, "height": h, "words": words})
    meta["pages"] = pno
    return meta, pages, warnings


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--pages", default=None)
    ap.add_argument("--backend", default="auto", choices=["auto", "fitz", "pdftotext"])
    args = ap.parse_args()

    pages_filter = None
    if args.pages:
        pages_filter = set()
        for part in args.pages.split(","):
            part = part.strip()
            if "-" in part:
                a, b = part.split("-", 1)
                pages_filter.update(range(int(a), int(b) + 1))
            elif part:
                pages_filter.add(int(part))

    result = {"meta": {"file": str(args.pdf)}, "pages": [],
              "status": "failed", "warnings": []}
    pdf_path = Path(args.pdf)
    if not pdf_path.exists():
        result["warnings"].append(f"file not found: {args.pdf}")
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1),
                                  encoding="utf-8")
        return 1

    try:
        if args.backend == "fitz" or (args.backend == "auto" and fitz is not None):
            if fitz is None:
                raise RuntimeError("fitz backend requested but PyMuPDF is not installed")
            meta, pages, warnings = extract_fitz(pdf_path, pages_filter)
        else:
            meta, pages, warnings = extract_pdftotext(pdf_path, pages_filter)
        result["meta"].update(meta)
        result["pages"] = pages
        result["warnings"] = warnings
        result["status"] = "partial" if meta.get("encrypted") else (
            "ok" if pages else "failed")
        if not pages:
            result["warnings"].append("no pages extracted")
    except Exception as exc:
        result["warnings"].append(f"{type(exc).__name__}: {exc}")
        if args.backend == "auto" and fitz is not None:
            try:
                meta, pages, warnings = extract_pdftotext(pdf_path, pages_filter)
                result["meta"].update(meta)
                result["pages"] = pages
                result["warnings"].extend(warnings)
                result["status"] = "partial"
            except Exception as exc2:
                result["warnings"].append(f"pdftotext fallback also failed: {exc2}")

    total_words = sum(len(p["words"]) for p in result["pages"])
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    print(f"backend={result['meta'].get('backend')} pages={len(result['pages'])} "
          f"words={total_words} status={result['status']} -> {args.out}")
    return 0 if result["status"] in ("ok", "partial") else 1


if __name__ == "__main__":
    sys.exit(main())
