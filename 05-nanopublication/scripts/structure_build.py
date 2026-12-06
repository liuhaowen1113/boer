#!/usr/bin/env python3
"""Rebuild document structure from word-level extraction.

Pipeline (all deterministic, no model calls):
  words -> lines -> column/gutter detection -> horizontal bands split by
  full-width lines -> reading order (band by band, left column then right)
  -> typed elements (title, authors, abstract, headings, paragraphs, tables,
  equations, figure captions, references, footnotes, headers/footers)

Every element keeps the ids of the lines and words it was built from, so the
checker can prove verbatim fidelity and full coverage afterwards.

Output document.json:
  meta        file / pages / backend / body_line_height / dehyphenations
  elements    ordered list; each: id, type, page, bbox, text (or structured
              payload), lines [line ids], words [word indices on that page]
  sections    heading tree with numbering and level
  tables      id, page, caption, columns, rows, cells, ragged flags
  equations   id, page, number, text, symbols
  gaps        words that no element claimed (should be empty)
  status      ok | partial

Usage:
  python structure_build.py --words words.json --out document.json
"""
from __future__ import annotations

import argparse
import json
import re
from statistics import median

MATH_CHARS = set("∀∃∈∉⊂⊆∪∩∧∨¬→↔⇒⇔∑∏∫∂∇≈≠≤≥±×÷∞√∝⟨⟩∥≪≫"
                 "αβγδεζηθικλμνξοπρστυφχψωΓΔΘΛΞΠΣΦΨΩ")
GREEK_RE = re.compile(r"[α-ωΑ-Ω]")
NUM_HEAD = re.compile(r"^\s*\(?(\d+(?:\.\d+)*)\)?[.\s]+(\S.{0,140})$")
ROMAN_HEAD = re.compile(r"^\s*([IVX]{1,5})[.\s]+(\S.{0,140})$")
SECTION_NAMES = re.compile(
    r"^(abstract|introduction|related\s+work|background|methods?|methodology|"
    r"materials?(\s+and\s+methods?)?|experiments?|results?|discussion|"
    r"conclusions?|limitations|acknowledg\w*|references|bibliography|"
    r"appendix|supplement\w*|摘要|引言|相关工作|方法|实验|结果|讨论|结论|"
    r"参考文献|致谢|附录)\s*[.:：]?\s*$", re.I)
CAPTION = re.compile(r"^(fig(?:ure)?\.?|table)\s*(\d+)\s*[.:：]\s*(.*)$", re.I)
CAPTION_ZH = re.compile(r"^(图|表)\s*(\d+)\s*[.:：]\s*(.*)$")
EQ_NUMBER = re.compile(r"\((\d{1,3})\)\s*$")
REF_ITEM = re.compile(r"^\s*\[?(\d{1,3})\]?[.\s]\s*(\S.*)$")


# --------------------------------------------------------------------------
# lines
# --------------------------------------------------------------------------
def build_lines(words, y_tol):
    """Cluster words into physical lines by vertical centre."""
    if not words:
        return []
    items = sorted(enumerate(words), key=lambda iw: ((iw[1]["y0"] + iw[1]["y1"]) / 2,
                                                     iw[1]["x0"]))
    lines = []
    cur = None
    for idx, w in items:
        cy = (w["y0"] + w["y1"]) / 2
        if cur is None or abs(cy - cur["cy"]) > y_tol:
            if cur is not None:
                lines.append(cur)
            cur = {"cy": cy, "items": [(idx, w)]}
        else:
            cur["items"].append((idx, w))
            n = len(cur["items"])
            cur["cy"] = (cur["cy"] * (n - 1) + cy) / n
    if cur is not None:
        lines.append(cur)

    out = []
    for ln in lines:
        its = sorted(ln["items"], key=lambda iw: iw[1]["x0"])
        ws = [w for _i, w in its]
        size = median([w["y1"] - w["y0"] for w in ws])
        out.append({
            "word_idx": [i for i, _w in its],
            "words": ws,
            "x0": min(w["x0"] for w in ws), "x1": max(w["x1"] for w in ws),
            "y0": min(w["y0"] for w in ws), "y1": max(w["y1"] for w in ws),
            "size": size,
            "text": join_words(ws),
        })
    out.sort(key=lambda l: (l["y0"], l["x0"]))
    for i, l in enumerate(out):
        l["line_id"] = i
    return out


def join_words(ws):
    """Join words left to right, inserting a space where the glyph gap says so."""
    if not ws:
        return ""
    heights = [w["y1"] - w["y0"] for w in ws]
    h = median(heights) if heights else 10
    parts = [ws[0]["text"]]
    for prev, w in zip(ws, ws[1:]):
        gap = w["x0"] - prev["x1"]
        if gap > 0.12 * h or (gap > -0.05 * h and needs_space(prev["text"], w["text"])):
            parts.append(" ")
        parts.append(w["text"])
    return "".join(parts)


def needs_space(a, b):
    """Words that abut but must stay separate (Latin/CJK boundaries etc.)."""
    if not a or not b:
        return False
    if a[-1].isalnum() and b[0].isalnum():
        # pdftotext usually splits at real spaces; abutting alnum pairs are
        # almost always one word, so do not split by default
        return False
    return False


def norm_line(text):
    return re.sub(r"\s+", " ", (text or "")).strip().lower()


# --------------------------------------------------------------------------
# columns and reading order
# --------------------------------------------------------------------------
def detect_columns(lines, page_w):
    """Return (columns, gutter). A gutter must be a real vertical whitespace
    channel: many rows end left of it and many rows start right of it."""
    mid = page_w / 2
    left = [l for l in lines if l["x1"] < mid + 0.03 * page_w]
    right = [l for l in lines if l["x0"] > mid - 0.03 * page_w]
    if len(left) >= 3 and len(right) >= 3:
        gutter_left = max(l["x1"] for l in left)
        gutter_right = min(l["x0"] for l in right)
        if gutter_right - gutter_left > 6:
            return 2, (gutter_left + gutter_right) / 2
    return 1, mid


def gutter_from_words(words, page_w):
    return None  # superseded by gutter_votes below


def gutter_votes(lines, page_w):
    """Locate the right column's left edge by voting with wide-gap positions.

    The x0 of the first word after a wide intra-line gap is nearly constant
    for a text column (every line starts at the same column edge), whereas
    the gap centre drifts with the length of the preceding text. Voting on
    that x0 therefore isolates the column edge even when table columns and
    short heading lines produce competing gaps.
    """
    xs = []
    for l in lines:
        ws = l["words"]
        for prev, w in zip(ws, ws[1:]):
            if w["x0"] - prev["x1"] > 15 and 0.35 * page_w < w["x0"] < 0.70 * page_w:
                xs.append(w["x0"])
    if len(xs) < 3:
        return None
    buckets = {}
    for x in xs:
        buckets[round(x / 10)] = buckets.get(round(x / 10), 0) + 1
    best = max(buckets, key=buckets.get)
    if buckets[best] < 2:
        return None
    sel = [x for x in xs if round(x / 10) == best]
    return median(sel)


def split_merged_lines(lines, gutter, page_w, right_edge=None, skip_ids=frozenset()):
    """Split pseudo-lines that hold one left-column and one right-column line.

    Lines in skip_ids (pre-detected table rows) are left untouched: their
    cells legitimately extend into the right column's x range.
    """
    if gutter is None:
        return lines

    def split_once(lines, predicate):
        out = []
        for l in lines:
            ws = l["words"]
            cut = None
            if l.get("orig_id") not in skip_ids:
                for i in range(1, len(ws)):
                    prev, w = ws[i - 1], ws[i]
                    if prev["x1"] < gutter < w["x0"] and predicate(prev, w):
                        cut = i
                        break
            if cut is None:
                out.append(l)
            else:
                for part in (ws[:cut], ws[cut:]):
                    out.append({"words": part, "word_idx": [],
                                "orig_id": l.get("orig_id"),
                                "x0": part[0]["x0"], "x1": part[-1]["x1"],
                                "y0": l["y0"], "y1": l["y1"],
                                "size": l["size"], "text": join_words(part)})
        return out

    stage1 = split_once(lines, lambda p, w: 6 < (w["x0"] - p["x1"]) < 60)
    left_x1 = sorted(l["x1"] for l in stage1
                     if l["x1"] < gutter and l["x0"] < gutter - 20)
    if left_x1:
        lx = left_x1[min(len(left_x1) - 1, int(0.75 * len(left_x1)))] + 25
        rx = (right_edge if right_edge is not None else gutter + 25) - 25
        stage2 = split_once(stage1, lambda p, w: p["x1"] <= lx and w["x0"] >= rx)
    else:
        stage2 = stage1

    stage2.sort(key=lambda l: (l["y0"], l["x0"]))
    for i, l in enumerate(stage2):
        l["word_idx"] = [w.get("idx") for w in l["words"] if w.get("idx") is not None]
        l["line_id"] = i
    return stage2


def build_bands(lines, columns, gutter, page_w):
    """Split the page into horizontal bands at full-width lines, then read
    each band left column first. This is what keeps a two-column page with a
    spanning title/abstract/table in the original order."""
    spanning, normal = [], []
    for l in lines:
        if columns == 2 and l["x0"] < gutter - 8 and l["x1"] > gutter + 8:
            spanning.append(l)
        else:
            normal.append(l)
    # a leading band holds everything above the first spanning line; each
    # spanning line then opens the band of content that follows it
    bands = [{"y": float("-inf"), "spanning": [], "left": [], "right": []}]
    for sp in sorted(spanning, key=lambda l: l["y0"]):
        bands.append({"y": sp["y0"], "spanning": [sp], "left": [], "right": []})

    def band_for(y):
        idx = 0
        for i, b in enumerate(bands):
            if y >= b["y"] - 0.5:
                idx = i
            else:
                break
        return idx

    for l in normal:
        b = bands[band_for(l["y0"])]
        if columns == 2 and (l["x0"] + l["x1"]) / 2 > gutter:
            b["right"].append(l)
        else:
            b["left"].append(l)
    ordered = []
    for b in bands:
        for l in sorted(b["spanning"], key=lambda l: l["y0"]):
            ordered.append((l, "span"))
        for l in sorted(b["left"], key=lambda l: l["y0"]):
            ordered.append((l, "left" if columns == 2 else "full"))
        for l in sorted(b["right"], key=lambda l: l["y0"]):
            ordered.append((l, "right"))
    return ordered


# --------------------------------------------------------------------------
# element classification
# --------------------------------------------------------------------------
def classify(line, ctx):
    t = line["text"].strip()
    if not t:
        return "blank"
    if ctx["is_header_zone"](line):
        return "header"
    if ctx["is_footer_zone"](line):
        return "footer"
    m = CAPTION.match(t) or CAPTION_ZH.match(t)
    if m:
        return "caption"
    if looks_numeric_heading(t) or ROMAN_HEAD.match(t):
        return "heading"
    if SECTION_NAMES.match(t):
        return "heading"
    if ctx.get("page") == 1 and line["y0"] < 0.06 * ctx["page_h"] \
            and line["size"] >= ctx["body_size"] * 1.08 and len(t) < 200 \
            and not t.endswith("."):
        # the paper's own title: large text at the very top of page 1; the
        # y ceiling keeps the author line below it out of this branch
        return "heading"
    if line["size"] >= ctx["body_size"] * 1.15 and len(t) < 160 \
            and not t.endswith("."):
        return "heading"
    if line["size"] <= ctx["body_size"] * 0.8 and ctx["is_footer_zone"](line, loose=True):
        return "footnote"
    if EQ_NUMBER.search(t) and (any(c in MATH_CHARS for c in t) or "=" in t):
        return "equation"
    math_ratio = sum(1 for c in t if c in MATH_CHARS) / max(1, len(t))
    if math_ratio > 0.08 and len(t) < 200:
        return "equation"
    return "body"


def heading_level(text, size, body_size):
    m = NUM_HEAD.match(text)
    if m:
        return m.group(1).count(".") + 1, m.group(1), m.group(2).strip()
    m = ROMAN_HEAD.match(text)
    if m:
        return 1, m.group(1), m.group(2).strip()
    return 1, None, text.strip().rstrip(".:：")


def looks_numeric_heading(text):
    """'1 Introduction' and '1.1 Motivation' are headings; '0.91 recall ...'
    and '0.66' are measurements and must never become sections."""
    m = NUM_HEAD.match(text)
    if not m:
        return False
    number, title = m.group(1), m.group(2).strip()
    if number.split(".")[0] == "0":
        return False
    if len(number) > 7:
        return False
    if not re.search(r"[A-Za-z\u4e00-\u9fff]", title):
        return False
    if title.endswith("."):
        return False
    return True


# --------------------------------------------------------------------------
# tables
# --------------------------------------------------------------------------
def split_cells(line, min_gap):
    """Split a line into cell groups at large horizontal gaps."""
    ws = line["words"]
    if not ws:
        return []
    groups = [[ws[0]]]
    for prev, w in zip(ws, ws[1:]):
        if w["x0"] - prev["x1"] >= min_gap:
            groups.append([w])
        else:
            groups[-1].append(w)
    cells = []
    for g in groups:
        cells.append({"text": join_words(g),
                      "x0": g[0]["x0"], "x1": g[-1]["x1"]})
    return cells


def try_table(lines, caption_line, page, table_id):
    """Collect the aligned multi-column rows just below a table caption.

    Rows must share the caption row's column separations: a later line whose
    wide gaps sit at different x positions is body text, not another row.
    """
    rows = []
    gap_signature = None
    for l in lines:
        if l["y0"] <= caption_line["y0"]:
            continue
        if l["y0"] - caption_line["y1"] > 260:
            break
        cells = split_cells(l, min_gap=max(6, l["size"] * 0.9))
        if len(cells) < 2:
            if rows:
                break
            continue
        gaps = [round(c["x0"], 0) for c in cells[1:]]
        if gap_signature is None:
            gap_signature = gaps
        elif not any(abs(g - s) <= 45 for g in gaps for s in gap_signature):
            break
        rows.append({"line": l, "cells": cells})
        if len(rows) >= 40:
            break
    if len(rows) < 2:
        return None
    widths = [len(r["cells"]) for r in rows]
    ncols = max(set(widths), key=widths.count)
    if ncols < 2:
        return None
    cells_out = []
    for ri, r in enumerate(rows):
        for ci, c in enumerate(r["cells"]):
            cells_out.append({"row": ri, "col": ci, "text": c["text"],
                              "bbox": [c["x0"], r["line"]["y0"], c["x1"], r["line"]["y1"]]})
    matrix = [[c["text"] for c in r["cells"]] for r in rows]
    ragged = any(len(r) != ncols for r in matrix)
    return {"id": table_id, "page": page,
            "caption": caption_line["text"],
            "caption_line": caption_line["line_id"],
            "lines": [r["line"]["line_id"] for r in rows],
            "n_rows": len(matrix), "n_cols": ncols,
            "rows": matrix, "cells": cells_out, "ragged": ragged,
            "merged_cells": "not determined from text geometry alone"}


# --------------------------------------------------------------------------
# main build
# --------------------------------------------------------------------------
def third_column_vote(lines, page_w, chosen, skip_ids=frozenset()):
    """A second strong gutter vote away from the chosen one indicates three
    columns; we flag it instead of silently folding the third column in.
    Table rows are excluded: their cell gaps are not column gutters."""
    buckets = {}
    for l in lines:
        if l.get("orig_id") in skip_ids:
            continue
        ws = l["words"]
        for prev, w in zip(ws, ws[1:]):
            gap = w["x0"] - prev["x1"]
            if gap > 15 and 0.20 * page_w < w["x0"] < 0.90 * page_w:
                if chosen is not None and abs(w["x0"] - chosen) < 20:
                    continue
                buckets[int(w["x0"] // 10)] = buckets.get(int(w["x0"] // 10), 0) + 1
    strong = {b: n for b, n in buckets.items() if n >= 2}
    return (min(strong, key=strong.get) * 10 + 5) if strong else None


def build(words_doc):
    elements = []
    tables = []
    equations = []
    gaps = []
    dehyphenations = 0
    sections = []
    stats = {"pages": [], "body_line_height": None}

    all_sizes = []
    for p in words_doc["pages"]:
        for w in p["words"]:
            all_sizes.append(w["y1"] - w["y0"])
    body_size = median(all_sizes) if all_sizes else 10.0
    stats["body_line_height"] = round(body_size, 2)

    # pass 1: lines per page, gutter detection and merged-line splitting
    page_layout = {}
    edge_line_pages = {}
    for p in words_doc["pages"]:
        pno, pw, ph = p["page"], p["width"], p["height"]
        words = p["words"]
        for i, w in enumerate(words):
            w["idx"] = i
        lines = build_lines(words, y_tol=body_size * 0.55)
        for l in lines:
            l["orig_id"] = l["line_id"]
        # pre-detect tables on the un-split lines, so their rows can be
        # exempted from column splitting by exact line id (not by a broad
        # y-range that would also protect the body text after the table)
        pre_tables = {}
        for l in lines:
            if re.match(r"^(table|表)\s*\d+\s*[.:：]", l["text"], re.I):
                tab = try_table(lines, l, pno, f"T{pno}-{len(pre_tables)+1}")
                if tab:
                    pre_tables[l["orig_id"]] = tab
        skip_rows = {lid for tab in pre_tables.values() for lid in tab["lines"]}
        right_edge = gutter_votes(lines, pw)
        gutter = (right_edge - 5) if right_edge is not None else None
        if gutter is not None:
            lines = split_merged_lines(lines, gutter, pw, right_edge=right_edge,
                                       skip_ids=skip_rows)
        columns = 2 if gutter is not None else 1
        page_layout[pno] = (lines, columns, gutter if gutter is not None else pw / 2, pre_tables)
        for l in lines:
            if l["y0"] < 0.075 * ph or l["y0"] > 0.93 * ph:
                edge_line_pages.setdefault(norm_line(l["text"]), set()).add(pno)
    repeated_lines = {t for t, ps in edge_line_pages.items() if len(ps) >= 2}

    eid = 0
    prev_body_line = None  # for cross-page continuation detection

    for p in words_doc["pages"]:
        pno, pw, ph = p["page"], p["width"], p["height"]
        words = p["words"]
        lines, columns, gutter, pre_tables = page_layout[pno]
        stats["pages"].append({"page": pno, "columns": columns,
                               "gutter": round(gutter, 1), "lines": len(lines),
                               "width": pw, "height": ph,
                               "possible_third_column": third_column_vote(lines, pw, right_edge, skip_rows) is not None})
        ordered = build_bands(lines, columns, gutter, pw)

        claimed = set()

        def is_header_zone(l):
            return l["y1"] < 0.075 * ph and (
                norm_line(l["text"]) in repeated_lines or l["y1"] < 0.045 * ph)

        def is_footer_zone(l, loose=False):
            limit = 0.90 if loose else 0.935
            return l["y0"] > limit * ph and (
                norm_line(l["text"]) in repeated_lines
                or re.fullmatch(r"\d{1,4}", l["text"].strip()) is not None
                or l["y0"] > 0.965 * ph)

        ctx = {"body_size": body_size, "is_header_zone": is_header_zone,
               "is_footer_zone": is_footer_zone, "page": pno, "page_h": ph}

        typed = []
        for l, col in ordered:
            t = classify(l, ctx)
            typed.append({"line": l, "col": col, "type": t})
            claimed.update(l["word_idx"])

        # register the pre-detected tables and map their rows by original id
        table_line_map = {}
        caption_table = {}
        for cap_id, tab in pre_tables.items():
            tables.append(tab)
            caption_table[cap_id] = tab["id"]
            for lid in tab["lines"]:
                table_line_map[lid] = tab["id"]

        # ---------- element assembly in reading order ----------
        paragraph = None
        in_references = False

        def flush():
            nonlocal paragraph, eid
            if paragraph is not None:
                txt = "\n".join(x["line"]["text"] for x in paragraph["lines"])
                paragraph["text"] = txt
                paragraph["lines"] = [x["line"]["line_id"] for x in paragraph["lines"]]
                paragraph["id"] = f"p{pno}-e{eid}"
                eid += 1
                elements.append(paragraph)
                paragraph = None

        for item in typed:
            l, t, col = item["line"], item["type"], item["col"]
            if l.get("orig_id") in table_line_map:
                flush()
                el = {"page": pno, "bbox": [l["x0"], l["y0"], l["x1"], l["y1"]],
                      "lines": [l["line_id"]], "words": l["word_idx"], "column": col,
                      "id": f"p{pno}-e{eid}", "type": "table_row",
                      "table": table_line_map[l.get("orig_id")], "text": l["text"]}
                eid += 1
                elements.append(el)
                continue
            base = {"page": pno, "bbox": [l["x0"], l["y0"], l["x1"], l["y1"]],
                    "lines": [l["line_id"]], "words": l["word_idx"], "column": col}
            if t in ("header", "footer", "footnote"):
                flush()
                el = dict(base)
                el.update({"id": f"p{pno}-e{eid}", "type": t, "text": l["text"]})
                eid += 1
                elements.append(el)
                continue
            if t == "blank":
                continue
            if t == "heading":
                flush()
                level, number, title = heading_level(l["text"], l["size"], body_size)
                el = dict(base)
                el.update({"id": f"p{pno}-e{eid}", "type": "heading",
                           "level": level, "number": number, "text": title,
                           "font_size": round(l["size"], 2)})
                eid += 1
                elements.append(el)
                if not (pno == 1 and l["y0"] < 0.12 * ph and number is None):
                    sections.append({"level": level, "number": number, "title": title,
                                     "page": pno, "element": el["id"]})
                in_references = bool(re.match(r"^(references|bibliography|参考文献)$",
                                              title.strip(), re.I))
                continue
            if t == "caption":
                flush()
                el = dict(base)
                el.update({"id": f"p{pno}-e{eid}", "type": "figure_caption",
                           "text": l["text"]})
                item["table_id"] = caption_table.get(l.get("orig_id"))
                if item.get("table_id"):
                    el["type"] = "table_caption"
                    el["table"] = item["table_id"]
                eid += 1
                elements.append(el)
                continue
            if t == "equation":
                flush()
                num = EQ_NUMBER.search(l["text"])
                symbols = sorted({c for c in l["text"] if c in MATH_CHARS})
                el = dict(base)
                el.update({"id": f"p{pno}-e{eid}", "type": "equation",
                           "number": num.group(1) if num else None,
                           "text": l["text"], "symbols": symbols})
                eid += 1
                elements.append(el)
                equations.append({"id": el["id"], "page": pno,
                                  "number": el["number"], "text": el["text"],
                                  "symbols": symbols, "bbox": el["bbox"]})
                continue
            # body / references
            if in_references and REF_ITEM.match(l["text"]):
                flush()
                el = dict(base)
                el.update({"id": f"p{pno}-e{eid}", "type": "reference",
                           "text": l["text"]})
                eid += 1
                elements.append(el)
                continue
            if paragraph is None:
                paragraph = dict(base)
                paragraph.update({"type": "reference" if in_references else "paragraph",
                                  "lines": [], "words": [], "text": ""})
                paragraph["lines"] = [item]
                paragraph["words"] = list(l["word_idx"])
                paragraph["bbox"] = [l["x0"], l["y0"], l["x1"], l["y1"]]
            else:
                prev_l = paragraph["lines"][-1]["line"]
                gap = l["y0"] - prev_l["y1"]
                new_indent = l["x0"] - paragraph["lines"][0]["line"]["x0"] > 1.6 * body_size
                same_col = col == paragraph["column"]
                if paragraph["column"] == "span" and col == "left" \
                        and abs(l["x0"] - prev_l["x0"]) < 8:
                    # a full-width paragraph's last line is short and lands
                    # left of the gutter; it still belongs to the paragraph
                    same_col = True
                if gap > 1.7 * body_size or new_indent or not same_col:
                    flush()
                    paragraph = dict(base)
                    paragraph.update({"type": "reference" if in_references else "paragraph",
                                      "lines": [item], "words": list(l["word_idx"]),
                                      "text": ""})
                else:
                    paragraph["lines"].append(item)
                    paragraph["words"].extend(l["word_idx"])
                    paragraph["bbox"][2] = max(paragraph["bbox"][2], l["x1"])
                    paragraph["bbox"][3] = l["y1"]
            prev_body_line = l
        flush()

        # words nobody claimed: honest gaps, never silently dropped
        for i, w in enumerate(words):
            if i not in claimed:
                gaps.append({"page": pno, "word": w["text"],
                             "bbox": [w["x0"], w["y0"], w["x1"], w["y1"]]})

    # dehyphenate across line breaks inside paragraphs
    for el in elements:
        if el["type"] not in ("paragraph", "reference"):
            continue
        if "text" in el and re.search(r"-\n[a-z]", el["text"]):
            el["text"] = re.sub(r"-\n([a-z])", r"\1", el["text"])
            dehyphenations += 1
        if "text" in el:
            el["text"] = re.sub(r"\n", " ", el["text"]).strip()

    # metadata from page 1
    meta = extract_metadata(elements)

    # honest degradation: record what this parse could not establish
    uncertainties = []
    total_words = sum(len(p["words"]) for p in words_doc["pages"])
    for p in words_doc["pages"]:
        if not p["words"]:
            uncertainties.append({"target": f"page {p['page']}",
                                  "reason": "该页无文字层（扫描件或纯图），未识别，需 OCR",
                                  "confidence": "high"})
    for sp in stats["pages"]:
        if sp.get("possible_third_column"):
            uncertainties.append({"target": f"page {sp['page']}",
                                  "reason": "检测到第三个栏缘投票，版式可能为三栏；"
                                            "第三栏内容可能并入右栏，阅读顺序需人工复核",
                                  "confidence": "medium"})
    cap_pages = {}
    for t in tables:
        m = re.match(r"^(table|表)\s*(\d+)", (t.get("caption") or ""), re.I)
        if m:
            cap_pages.setdefault(m.group(2), set()).add(t["page"])
    for num, pgs in cap_pages.items():
        if len(pgs) > 1:
            uncertainties.append({"target": f"Table {num}",
                                  "reason": f"同一表号出现在第 {sorted(pgs)} 页，"
                                            "可能为跨页续表，已分别成表，需人工确认是否合并",
                                  "confidence": "medium"})
    status = "ok"
    if total_words == 0 or uncertainties and total_words == 0:
        status = "partial"
    elif any(u["reason"].startswith("该页无文字层") for u in uncertainties):
        status = "partial"

    return {
        "meta": {**words_doc["meta"], "body_line_height": stats["body_line_height"],
                 "dehyphenations": dehyphenations},
        "document_meta": meta,
        "elements": elements,
        "sections": sections,
        "tables": tables,
        "equations": equations,
        "gaps": gaps,
        "uncertainty": uncertainties,
        "lines_text": {pno: {l["line_id"]: l["text"] for l in lines}
                       for pno, (lines, _c, _g, _t) in page_layout.items()},
        "layout_stats": stats,
        "status": status,
    }


def extract_metadata(elements):
    meta = {"title": None, "authors": None, "abstract": None, "keywords": None}
    p1 = sorted([e for e in elements if e["page"] == 1
                 and e["type"] not in ("header", "footer", "footnote")],
                key=lambda e: e["bbox"][1])
    # title: the topmost substantial text on page 1 that is not a section name
    for e in p1:
        if e["type"] in ("paragraph", "heading") and len(e.get("text", "")) > 8 \
                and not SECTION_NAMES.match(e["text"]):
            meta["title"] = e["text"]
            meta["title_element"] = e["id"]
            break
    title_id = meta.get("title_element")
    title_idx = next((i for i, e in enumerate(elements) if e["id"] == title_id), None)
    if title_idx is not None:
        for e in elements[title_idx + 1:]:
            if e["page"] != 1:
                break
            if e["type"] == "heading" and SECTION_NAMES.match(e["text"]):
                break
            if e["type"] in ("paragraph", "heading") and len(e["text"]) < 300 \
                    and re.search(r"@|\b(and|,)\b", e["text"]):
                meta["authors"] = e["text"]
                meta["authors_element"] = e["id"]
                break
    for i, e in enumerate(elements):
        if e["type"] == "heading" and re.match(r"^(abstract|摘要)$", e["text"], re.I):
            for nxt in elements[i + 1:]:
                if nxt["type"] == "paragraph":
                    meta["abstract"] = nxt["text"]
                    meta["abstract_element"] = nxt["id"]
                    break
                if nxt["type"] == "heading":
                    break
            break
    for e in elements:
        if e["type"] == "paragraph" and re.match(r"^(keywords?|关键词)\s*[:：]", e["text"], re.I):
            meta["keywords"] = e["text"]
            break
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--words", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    with open(args.words, encoding="utf-8-sig") as f:
        words_doc = json.load(f)
    doc = build(words_doc)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    counts = {}
    for e in doc["elements"]:
        counts[e["type"]] = counts.get(e["type"], 0) + 1
    print(f"elements={len(doc['elements'])} {counts}")
    print(f"tables={len(doc['tables'])} equations={len(doc['equations'])} "
          f"sections={len(doc['sections'])} gaps={len(doc['gaps'])}")
    print(f"-> {args.out}")


if __name__ == "__main__":
    main()
