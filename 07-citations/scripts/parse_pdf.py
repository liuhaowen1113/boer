#!/usr/bin/env python3
"""Deterministic PDF -> structured JSON extractor.

Backend priority: PyMuPDF (fitz) -> pdfplumber -> pdftotext (poppler).
Always writes valid JSON, even on failure, with an honest "status".

Output schema (top-level):
  meta: {file, pages, backend, has_text_layer, encrypted, page_size}
  pages: [{page, width, height, columns, blocks: [...], reading_order: [...],
           unreadable: [...]}]
  tables: [{id, page, bbox, header, rows}]
  sections: [{level, number, title, page, block}]
  status: "ok" | "partial" | "failed"
  warnings: [str]

Every block carries: id, bbox [x0,y0,x1,y1] (pt, top-left origin), text,
type (title|heading|body|caption|footer|header|table|figure|math|other),
font, size.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

MATH_GLYPHS = set(
    "∀∃∈∉⊂⊆∪∩∧∨¬→↔⇒⇔∑∏∫∂∇≈≠≤≥±×÷∞√∝⟨⟩∥≪≫"
    "αβγδεζηθικλμνξοπρστυφχψωΓΔΘΛΞΠΣΦΨΩ"
)
CID_RE = re.compile(r"\(cid:\s*\d+\)")
REPLACEMENT_RE = re.compile(r"[\ufffd\ufffe\uffff]")


def _try_import(module: str):
    try:
        return __import__(module)
    except Exception:
        return None


fitz = _try_import("fitz")
pdfplumber = _try_import("pdfplumber")


SECTION_RE = re.compile(
    r"^(Abstract|Introduction|Methods?|Methodology|Materials?|Results?|"
    r"Discussion|Conclusions?|References|Acknowledgements?|Background|"
    r"Related\s+Work|Future\s+Work|Appendix|摘要|引言|方法|材料|结果|讨论|"
    r"结论|参考文献|致谢|附录|背景)\s*[.:]?$", re.I)
NUM_HEAD_RE = re.compile(r"^\s*\(?(\d+(?:\.\d+)*)\)?[\.\s]+(.{0,160})$")
CAPTION_RE = re.compile(r"^(?:Fig(?:ure)?\.?|Table)\s*\d+\s*[.:]", re.I)
CAPTION_ZH_RE = re.compile(r"^(?:图|表)\s*\d+\s*[.:：]")


def _heading_info(t: str, size, body_size, is_bold):
    """Return (level, number, title) if t looks like a heading, else None."""
    if len(t) > 160:
        return None
    m = NUM_HEAD_RE.match(t)
    if m:
        num, title = m.group(1), m.group(2).strip()
        if title and re.match(r"^[A-Z0-9\u4e00-\u9fff]", title):
            return (num.count(".") + 1, num, title)
    m2 = SECTION_RE.match(t)
    if m2:
        return (1, None, t.rstrip(".:："))
    if (body_size and size and size >= body_size + 0.5) or (is_bold and len(t) < 160):
        return (1, None, t)
    return None


def classify_block(text: str, bbox, page_w: float, page_h: float,
                   font: str, size: float, is_bold: bool, body_size: float):
    x0, y0, x1, y1 = bbox
    h = y1 - y0
    t = text.strip()
    if not t:
        return "figure" if h > 20 else "other"
    if y0 < 0.08 * page_h:
        return "header"
    if y0 > 0.90 * page_h:
        return "footer"
    if CAPTION_RE.match(t) or CAPTION_ZH_RE.match(t):
        return "caption"
    if _heading_info(t, size, body_size, is_bold):
        return "heading"
    if any(ch in MATH_GLYPHS for ch in t) and len(t) < 400:
        return "math"
    return "body"


def _detect_columns(blocks, page_w: float):
    """Heuristic 2-column detection: clear left/right extents around a gutter."""
    mid = page_w / 2
    left_x1, right_x0 = [], []
    for b in blocks:
        x0, x1 = b["bbox"][0], b["bbox"][2]
        if x1 - x0 > 0.7 * page_w:
            continue  # full-width spanning block
        cx = (x0 + x1) / 2
        if 0.45 * page_w < cx < 0.55 * page_w:
            continue  # horizontally centered narrow block (title/authors/page no.)
        if cx < mid:
            left_x1.append(x1)
        else:
            right_x0.append(x0)
    if len(left_x1) >= 3 and len(right_x0) >= 3:
        return 2, (max(left_x1) + min(right_x0)) / 2
    return 1, None


def reading_order(blocks, columns: int, gutter, page_w: float):
    headers = [b for b in blocks if b["type"] == "header"]
    footers = [b for b in blocks if b["type"] == "footer"]
    mid = [b for b in blocks if b["type"] not in ("header", "footer")]
    order = [b["id"] for b in sorted(headers, key=lambda b: b["bbox"][1])]

    def mid_key(b):
        x0, y0, x1, _ = b["bbox"]
        if x1 - x0 >= 0.6 * page_w:
            return (0, 0, y0)  # full-width spanning block first
        if columns < 2:
            return (1, 0, y0)
        col = 0 if (x0 + x1) / 2 < gutter else 1
        return (1, col, y0)

    order += [b["id"] for b in sorted(mid, key=mid_key)]
    order += [b["id"] for b in sorted(footers, key=lambda b: b["bbox"][1])]
    return order


def _clean(text: str) -> str:
    text = text.replace("\u00ad", "")  # soft hyphen
    return text


def _extract_fitz(pdf_path: Path, pages_filter, ocr_map):
    doc = fitz.open(str(pdf_path))
    meta = {
        "pages": doc.page_count,
        "backend": "pymupdf",
        "has_text_layer": True,
        "encrypted": bool(doc.needs_pass or doc.is_encrypted),
    }
    pages = []
    tables = []
    sections = []
    warnings = []
    doc_sizes = []
    for pno in range(doc.page_count):
        page = doc[pno]
        page_w, page_h = page.rect.width, page.rect.height
        doc_sizes.append((page_w, page_h))
    body_size = None
    # two-pass: gather font sizes for median
    size_bucket = []
    for pno in range(doc.page_count):
        if pages_filter and pno + 1 not in pages_filter:
            continue
        d = doc[pno].get_text("dict")
        for blk in d.get("blocks", []):
            if blk.get("type") != 0:
                continue
            for line in blk.get("lines", []):
                for sp in line.get("spans", []):
                    if sp.get("size"):
                        size_bucket.append(sp["size"])
    if size_bucket:
        size_bucket.sort()
        body_size = size_bucket[len(size_bucket) // 2]

    for pno in range(doc.page_count):
        if pages_filter and pno + 1 not in pages_filter:
            continue
        page = doc[pno]
        page_w, page_h = page.rect.width, page.rect.height
        d = page.get_text("dict")
        blocks = []
        unreadable = []
        bid = 0
        for blk in d.get("blocks", []):
            bbox = list(blk.get("bbox", [0, 0, 0, 0]))
            if blk.get("type") == 1:  # image
                blocks.append({
                    "id": f"p{pno+1}-b{bid}", "bbox": bbox, "text": "",
                    "type": "figure", "font": None, "size": None})
                bid += 1
                continue
            parts = []
            font = None
            size = None
            bold = False
            bad = False
            for line in blk.get("lines", []):
                for sp in line.get("spans", []):
                    sp_text = sp.get("text", "")
                    if CID_RE.search(sp_text) or REPLACEMENT_RE.search(sp_text):
                        bad = True
                    parts.append(sp_text)
                    if sp.get("font"):
                        font = sp["font"]
                    if sp.get("size"):
                        size = sp["size"]
                    if sp.get("flags", 0) & 16:  # bold
                        bold = True
            text = _clean("".join(parts))
            if bad:
                unreadable.append({
                    "bbox": bbox, "reason": "glyph_decode_failure",
                    "text": text[:200]})
            if not text.strip():
                continue
            btype = classify_block(text, bbox, page_w, page_h, font, size,
                                   bold, body_size)
            blocks.append({
                "id": f"p{pno+1}-b{bid}", "bbox": bbox, "text": text,
                "type": btype, "font": font, "size": size})
            if btype == "heading":
                info = _heading_info(text, size, body_size, bold)
                if info:
                    level, num, title = info
                    sections.append({
                        "level": level, "number": num,
                        "title": title, "page": pno + 1,
                        "block": f"p{pno+1}-b{bid}"})
            bid += 1
        # OCR merge for scanned pages with no text
        if ocr_map and pno + 1 in ocr_map:
            ocr_text = ocr_map[pno + 1]
            if not any(b["type"] in ("body", "heading") for b in blocks):
                blocks.append({
                    "id": f"p{pno+1}-b{bid}", "bbox": [0, 0, page_w, page_h],
                    "text": ocr_text, "type": "body",
                    "font": "ocr", "size": None})
                bid += 1
                warnings.append(f"page {pno+1}: text from OCR")
        columns, gutter = _detect_columns(blocks, page_w)
        order = reading_order(blocks, columns, gutter, page_w)
        has_text = any(b["type"] in ("body", "heading", "caption", "math")
                       for b in blocks)
        if not has_text and not ocr_map:
            meta["has_text_layer"] = False
        pages.append({
            "page": pno + 1, "width": page_w, "height": page_h,
            "columns": columns, "blocks": blocks,
            "reading_order": order, "unreadable": unreadable})
    if meta["encrypted"]:
        warnings.append("PDF is encrypted; extraction may be incomplete")
    return meta, pages, tables, sections, warnings


def _extract_pdfplumber(pdf_path: Path, pages_filter, ocr_map):
    with pdfplumber.open(str(pdf_path)) as pdf:
        meta = {
            "pages": len(pdf.pages), "backend": "pdfplumber",
            "has_text_layer": True, "encrypted": False,
        }
        pages = []
        tables = []
        sections = []
        warnings = []
        sizes = []
        for p in pdf.pages:
            for ch in p.chars:
                if ch.get("size"):
                    sizes.append(ch["size"])
        body_size = sorted(sizes)[len(sizes) // 2] if sizes else None
        for pno, page in enumerate(pdf.pages):
            if pages_filter and pno + 1 not in pages_filter:
                continue
            page_w, page_h = page.width, page.height
            blocks = []
            unreadable = []
            bid = 0
            for bbox, text in _pdfplumber_blocks(page):
                if CID_RE.search(text) or REPLACEMENT_RE.search(text):
                    unreadable.append({"bbox": list(bbox),
                                       "reason": "glyph_decode_failure",
                                       "text": text[:200]})
                if not text.strip():
                    continue
                btype = classify_block(text, list(bbox), page_w, page_h,
                                       None, None, False, body_size)
                blocks.append({
                    "id": f"p{pno+1}-b{bid}", "bbox": list(bbox),
                    "text": text, "type": btype, "font": None, "size": None})
                if btype == "heading":
                    info = _heading_info(text, None, body_size, False)
                    if info:
                        level, num, title = info
                        sections.append({"level": level, "number": num,
                                         "title": title, "page": pno + 1,
                                         "block": f"p{pno+1}-b{bid}"})
                bid += 1
            if ocr_map and pno + 1 in ocr_map and not blocks:
                blocks.append({"id": f"p{pno+1}-b{bid}",
                               "bbox": [0, 0, page_w, page_h],
                               "text": ocr_map[pno + 1], "type": "body",
                               "font": "ocr", "size": None})
                warnings.append(f"page {pno+1}: text from OCR")
            try:
                for t in page.find_tables():
                    if t.bbox and t.extract():
                        tables.append({
                            "id": f"T{pno+1}-{len(tables)+1}", "page": pno + 1,
                            "bbox": list(t.bbox), "header": t.extract()[0] if t.extract() else [],
                            "rows": t.extract()[1:] if len(t.extract()) > 1 else []})
            except Exception as e:
                warnings.append(f"page {pno+1} table detect: {e}")
            columns, gutter = _detect_columns(blocks, page_w)
            order = reading_order(blocks, columns, gutter, page_w)
            if not any(b["type"] in ("body", "heading", "caption") for b in blocks) \
                    and not ocr_map:
                meta["has_text_layer"] = False
            pages.append({"page": pno + 1, "width": page_w, "height": page_h,
                          "columns": columns, "blocks": blocks,
                          "reading_order": order, "unreadable": unreadable})
    return meta, pages, tables, sections, warnings


def _pdfplumber_blocks(page):
    """Merge pdfplumber words into line-blocks by y-band and column."""
    words = page.extract_words(use_text_flow=False, keep_blank_chars=False,
                               extra_attrs=["size"])
    if not words:
        return []
    # sort top-to-bottom then left-to-right
    words = sorted(words, key=lambda w: (round(w["top"], 1), w["x0"]))
    blocks = []
    cur = None
    for w in words:
        if cur is None or (w["top"] - cur["top"] > 3.0) or \
                (w["x0"] < cur["x0"] - 1.0 and w["top"] - cur["top"] > 2.0):
            if cur is not None:
                blocks.append(cur)
            cur = {"top": w["top"], "x0": w["x0"], "x1": w["x1"],
                   "bottom": w["bottom"], "text": w["text"]}
        else:
            cur["text"] += (" " if w["x0"] > cur["x1"] else "") + w["text"]
            cur["x1"] = max(cur["x1"], w["x1"])
            cur["bottom"] = max(cur["bottom"], w["bottom"])
    if cur is not None:
        blocks.append(cur)
    return [([b["x0"], b["top"], b["x1"], b["bottom"]], b["text"])
            for b in blocks]


def _extract_pdftotext(pdf_path: Path, pages_filter, ocr_map):
    exe = shutil.which("pdftotext")
    if not exe:
        raise RuntimeError("pdftotext not found")
    # decode explicitly: the ambient locale may be GBK/ASCII and would raise on
    # non-ASCII glyphs (curly quotes, Greek letters, CJK) in the extracted text
    out = subprocess.run([exe, "-bbox-layout", "-enc", "UTF-8",
                          str(pdf_path), "-"],
                         capture_output=True, text=True,
                         encoding="utf-8", errors="replace")
    if out.returncode != 0:
        raise RuntimeError(f"pdftotext failed: {out.stderr[:200]}")
    raw = out.stdout
    meta = {"backend": "pdftotext", "has_text_layer": True, "encrypted": False}
    pages = []
    sections = []
    warnings = []
    page_re = re.compile(r'<page width="([\d.]+)" height="([\d.]+)">(.*?)</page>',
                         re.S)
    block_re = re.compile(
        r'<block xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</block>',
        re.S)
    size_bucket = []
    for m in page_re.finditer(raw):
        _, _, body = m.groups()
        for b in block_re.finditer(body):
            size_bucket.append(10)
    body_size = 10.0
    pno = 0
    for m in page_re.finditer(raw):
        pno += 1
        if pages_filter and pno not in pages_filter:
            continue
        w, h, body = float(m.group(1)), float(m.group(2)), m.group(3)
        blocks = []
        bid = 0
        for b in block_re.finditer(body):
            x0, y0, x1, y1 = map(float, b.groups()[:4])
            text = html.unescape(b.group(5)).strip()
            text = re.sub(r"<[^>]+>", " ", text)
            text = re.sub(r"\s+", " ", text)
            if not text:
                continue
            btype = classify_block(text, [x0, y0, x1, y1], w, h,
                                   None, 10.0, False, body_size)
            blocks.append({"id": f"p{pno}-b{bid}", "bbox": [x0, y0, x1, y1],
                           "text": text, "type": btype, "font": None,
                           "size": None})
            if btype == "heading":
                info = _heading_info(text, 10.0, body_size, False)
                if info:
                    level, num, title = info
                    sections.append({"level": level, "number": num,
                                     "title": title, "page": pno,
                                     "block": f"p{pno}-b{bid}"})
            bid += 1
        if not blocks:
            meta["has_text_layer"] = False
        columns, gutter = _detect_columns(blocks, w)
        order = reading_order(blocks, columns, gutter, w)
        pages.append({"page": pno, "width": w, "height": h,
                      "columns": columns, "blocks": blocks,
                      "reading_order": order, "unreadable": []})
    meta["pages"] = pno
    return meta, pages, [], sections, warnings


def _load_ocr(path: str | None):
    if not path:
        return {}
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    out = {}
    cur = None
    for line in text.splitlines():
        m = re.match(r"^\s*#+\s*page\s+(\d+)", line, re.I)
        if m:
            cur = int(m.group(1))
            out[cur] = []
        elif cur is not None:
            out[cur].append(line)
    return {k: "\n".join(v) for k, v in out.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--pages", default=None,
                    help="comma/range list, 1-based, e.g. 1-3,5")
    ap.add_argument("--ocr", default=None,
                    help="optional OCR text file with '## page N' markers")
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

    ocr_map = _load_ocr(args.ocr)
    result = {"meta": {"file": str(args.pdf)}, "pages": [], "tables": [],
              "sections": [], "status": "failed", "warnings": []}
    pdf_path = Path(args.pdf)
    if not pdf_path.exists():
        result["status"] = "failed"
        result["warnings"].append(f"file not found: {args.pdf}")
        _emit(result, args.out)
        return 1

    try:
        if fitz is not None:
            meta, pages, tables, sections, warnings = _extract_fitz(
                pdf_path, pages_filter, ocr_map)
        elif pdfplumber is not None:
            meta, pages, tables, sections, warnings = _extract_pdfplumber(
                pdf_path, pages_filter, ocr_map)
        else:
            meta, pages, tables, sections, warnings = _extract_pdftotext(
                pdf_path, pages_filter, ocr_map)
        result["meta"].update(meta)
        result["pages"] = pages
        result["tables"] = tables
        result["sections"] = sections
        result["warnings"] = warnings
        if not pages:
            result["status"] = "failed"
            result["warnings"].append("no pages extracted")
        elif meta.get("encrypted"):
            result["status"] = "partial"
        else:
            result["status"] = "ok"
    except Exception as e:
        result["status"] = "failed"
        result["warnings"].append(f"{type(e).__name__}: {e}")
        # last-resort: plain pdftotext if a backend raised
        try:
            meta, pages, tables, sections, warnings = _extract_pdftotext(
                pdf_path, pages_filter, ocr_map)
            result["meta"].update(meta)
            result["pages"] = pages
            result["tables"] = tables
            result["sections"] = sections
            result["warnings"].extend(warnings)
            result["status"] = "partial"
        except Exception as e2:
            result["warnings"].append(f"pdftotext fallback also failed: {e2}")

    _emit(result, args.out)
    return 0 if result["status"] in ("ok", "partial") else 1


def _emit(result, out):
    data = json.dumps(result, ensure_ascii=False, indent=1)
    if out:
        Path(out).write_text(data, encoding="utf-8")
        print(f"wrote {out} (status={result['status']}, "
              f"pages={len(result['pages'])})")
    else:
        print(data)


if __name__ == "__main__":
    sys.exit(main())
