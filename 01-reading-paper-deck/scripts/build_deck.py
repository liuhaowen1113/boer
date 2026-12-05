#!/usr/bin/env python3
"""Build an editable 16:9 academic PPTX from a parsed paper + slide plan.

Inputs:
  --parse parse.json   (output of parse_pdf.py)
  --plan  slide_plan.json  (optional; auto-generated if absent)
  --out   deck.pptx
  --font  latin_font     (default Calibri)
  --cjk   east_asian_font (default Microsoft YaHei)

The deck uses real text frames and real table cells (editable), puts the
source pages in a footer on every content slide, and writes the full
evidence (page + block + verbatim quote) into the speaker notes.

Exits non-zero if python-pptx is unavailable, after writing the plan JSON so
the caller can build the deck through the harness Office tool instead.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _block_quotes(parse, pg_nums, limit=6):
    """Page + block + verbatim quote evidence for the given pages."""
    blocks_by_page = {p["page"]: p.get("blocks", []) for p in parse.get("pages", [])}
    quotes = []
    for pg in sorted(set(pg_nums)):
        for b in blocks_by_page.get(pg, []):
            t = (b.get("text") or "").strip()
            if t and b.get("type") in ("body", "heading", "caption", "math"):
                quotes.append((pg, b.get("id"), t[:180]))
    return quotes[:limit]


def _enrich_plan(plan, parse):
    """Fill each slide's speaker notes with page-level evidence mapping."""
    for s in plan.get("slides", []):
        pg_nums = [int(p) for p in s.get("pages", []) if str(p).isdigit()]
        quotes = _block_quotes(parse, pg_nums)
        evidence = ("证据映射:\n" + "\n".join(
            f"p.{pg} [{bid}] {txt}" for pg, bid, txt in quotes)) if quotes else ""
        notes = (s.get("notes") or "").strip()
        if evidence:
            notes = (notes + "\n\n" + evidence) if notes else evidence
        s["notes"] = notes
    return plan


def _auto_plan(parse):
    meta = parse.get("meta", {})
    pages = parse.get("pages", [])
    sections = parse.get("sections", [])
    tables = parse.get("tables", [])
    by_page = {p["page"]: p for p in pages}
    blocks_by_page = {p["page"]: p.get("blocks", []) for p in pages}

    def first_text(blocks, types=("body", "heading", "math")):
        for b in blocks:
            if b.get("type") in types and b.get("text", "").strip():
                return b["text"].strip()
        return ""

    plan = {"title": "Parsed Paper", "slides": []}
    # paper metadata: title/authors = top non-footer blocks of page 1, in reading order
    p1 = pages[0] if pages else {}
    p1_blocks = {b["id"]: b for b in p1.get("blocks", [])}
    order = p1.get("reading_order", []) or [b["id"] for b in p1.get("blocks", [])]
    title, authors = "", ""
    for bid in order:
        b = p1_blocks.get(bid)
        if not b:
            continue
        t = (b.get("text") or "").strip()
        if not t or b.get("type") == "footer":
            continue
        if not title:
            title = t
        elif not authors and len(t) < 200:
            authors = t
        if title and authors:
            break
    if not title:
        title = first_text(p1.get("blocks", []))
    plan["title"] = title[:160]
    plan["slides"].append({
        "kind": "title", "title": title[:160],
        "subtitle": authors[:200], "pages": [1]})
    # abstract slide from page 1 body
    abstract = ""
    for b in p1.get("blocks", []):
        if b.get("type") == "body" and len(b["text"]) > 300:
            abstract = b["text"]
            break
    if abstract:
        plan["slides"].append({
            "kind": "content", "title": "摘要 / Abstract",
            "bullets": [_sentence_clip(abstract, 2)],
            "pages": [1], "notes": abstract[:1500]})
    # one slide per top-level section
    top = [s for s in sections if s.get("level") == 1] or sections
    for s in top[:12]:
        pg = s.get("page", 1)
        blks = blocks_by_page.get(pg, [])
        # pull a short excerpt from that section's page
        excerpt = first_text(blks)
        plan["slides"].append({
            "kind": "content",
            "title": (s.get("number") + " " if s.get("number") else "") +
                     (s.get("title") or "Section"),
            "bullets": [excerpt[:300]] if excerpt else ["（待补充要点）"],
            "pages": [pg]})
    # tables
    for t in tables[:8]:
        plan["slides"].append({
            "kind": "table", "title": t.get("id", "Table"),
            "table_id": t.get("id"), "pages": [t.get("page", 1)]})
    # references: last page blocks
    if pages:
        last = pages[-1]["page"]
        plan["slides"].append({
            "kind": "content", "title": "参考文献 / References",
            "bullets": ["详见原文参考文献页"],
            "pages": [last]})
    return plan


def _sentence_clip(text, n):
    text = text.strip()
    parts = text.split(". ")
    return ". ".join(parts[:n])[:400]


def _set_font(run, latin, cjk):
    run.font.name = latin
    try:
        from pptx.oxml.ns import qn
        rPr = run._r.get_or_add_rPr()
        ea = rPr.find(qn("a:ea"))
        if ea is None:
            ea = rPr.makeelement(qn("a:ea"), {})
            rPr.append(ea)
        ea.set("typeface", cjk)
    except Exception:
        pass


def _footer(slide, pages, latin, cjk):
    tb = slide.shapes.add_textbox(12.2, 6.9, 0.9, 0.4)
    tf = tb.text_frame
    tf.text = "来源: " + ", ".join(f"p.{p}" for p in sorted(set(pages)))
    p = tf.paragraphs[0]
    p.font.size = 9
    _set_font(p.runs[0] if p.runs else p.add_run(), latin, cjk)


def _notes(slide, text):
    try:
        slide.notes_slide.notes_text_frame.text = text
    except Exception:
        pass


def build(parse, plan, out, latin, cjk):
    from pptx import Presentation
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]
    DARK = RGBColor(0x1F, 0x3B, 0x57)
    GREY = RGBColor(0x59, 0x5F, 0x66)

    pages = parse.get("pages", [])
    blocks_by_page = {p["page"]: p.get("blocks", []) for p in pages}

    def block_texts_for(pg_nums, limit=6):
        quotes = []
        for pg in sorted(set(pg_nums)):
            for b in blocks_by_page.get(pg, []):
                t = (b.get("text") or "").strip()
                if t and b.get("type") in ("body", "heading", "caption", "math"):
                    quotes.append((pg, b.get("id"), t[:180]))
        return quotes[:limit]

    for i, s in enumerate(plan.get("slides", [])):
        kind = s.get("kind", "content")
        slide = prs.slides.add_slide(blank)
        title = s.get("title") or ""
        pg_nums = [int(p) for p in s.get("pages", []) if str(p).isdigit()]
        if kind == "title":
            tb = slide.shapes.add_textbox(Inches(0.8), Inches(2.2),
                                          Inches(11.7), Inches(1.6))
            tf = tb.text_frame
            tf.text = title
            r = tf.paragraphs[0].runs[0]
            r.font.size = Pt(40); r.font.bold = True; r.font.color.rgb = DARK
            _set_font(r, latin, cjk)
            if s.get("subtitle"):
                tb2 = slide.shapes.add_textbox(Inches(0.8), Inches(4.0),
                                               Inches(11.7), Inches(1.2))
                tf2 = tb2.text_frame
                tf2.text = s["subtitle"]
                r2 = tf2.paragraphs[0].runs[0]
                r2.font.size = Pt(18); r2.font.color.rgb = GREY
                _set_font(r2, latin, cjk)
            _notes(slide, s.get("notes", ""))
            continue
        # content / table / section header
        hb = slide.shapes.add_textbox(Inches(0.6), Inches(0.4),
                                      Inches(12.1), Inches(1.0))
        hf = hb.text_frame
        hf.text = title
        hr = hf.paragraphs[0].runs[0]
        hr.font.size = Pt(28); hr.font.bold = True; hr.font.color.rgb = DARK
        _set_font(hr, latin, cjk)
        if kind == "table":
            table_id = s.get("table_id")
            table = next((t for t in parse.get("tables", [])
                          if t.get("id") == table_id), None)
            if table:
                rows = [r for r in ([table.get("header", [])] +
                                    table.get("rows", [])) if r]
                n_rows = min(len(rows), 8)
                n_cols = max(len(r) for r in rows[:n_rows]) if rows else 2
                if n_rows > 0 and n_cols > 0:
                    gt = slide.shapes.add_table(n_rows, n_cols,
                                                Inches(0.6), Inches(1.5),
                                                Inches(12.1), Inches(4.8)).table
                    for ri, row in enumerate(rows[:n_rows]):
                        for ci in range(n_cols):
                            cell = gt.cell(ri, ci)
                            cell.text = str(row[ci]) if ci < len(row) else ""
                            for p in cell.text_frame.paragraphs:
                                for run in p.runs:
                                    run.font.size = Pt(12)
                                    _set_font(run, latin, cjk)
            notes = s.get("notes") or (
                f"表格 {table_id} · 来源页码: " +
                ", ".join(f"p.{p}" for p in pg_nums))
        else:
            bb = slide.shapes.add_textbox(Inches(0.6), Inches(1.5),
                                          Inches(12.1), Inches(5.2))
            btf = bb.text_frame
            btf.word_wrap = True
            bullets = s.get("bullets") or []
            if not bullets:
                bullets = ["（待补充要点）"]
            first = True
            for btxt in bullets:
                p = btf.paragraphs[0] if first else btf.add_paragraph()
                first = False
                p.text = ("• " + btxt) if btxt else ""
                p.level = 0
                for run in p.runs:
                    run.font.size = Pt(18)
                    _set_font(run, latin, cjk)
            notes = s.get("notes") or ""
        if kind != "table":
            notes = notes or ""
        quotes = block_texts_for(pg_nums)
        if quotes and not notes:
            notes = "证据映射:\n" + "\n".join(
                f"p.{pg} [{bid}] {txt}" for pg, bid, txt in quotes)
        elif quotes:
            notes = notes + "\n\n证据映射:\n" + "\n".join(
                f"p.{pg} [{bid}] {txt}" for pg, bid, txt in quotes)
        _notes(slide, notes)
        _footer(slide, pg_nums or s.get("pages", [1]), latin, cjk)
    prs.save(out)
    return len(plan.get("slides", []))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parse", required=True)
    ap.add_argument("--plan", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--font", default="Calibri")
    ap.add_argument("--cjk", default="Microsoft YaHei")
    args = ap.parse_args()

    parse = load_json(args.parse)
    plan_path = Path(args.plan) if args.plan else None
    plan = load_json(args.plan) if plan_path and plan_path.exists() else None
    if plan is None:
        plan = _auto_plan(parse)
        if plan_path:
            plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=1),
                                 encoding="utf-8")
            print(f"auto plan written to {plan_path}; edit and re-run to refine")
    plan = _enrich_plan(plan, parse)

    try:
        import pptx  # noqa: F401
    except Exception as e:
        # stdlib OOXML fallback: still produce an editable, notes-bearing .pptx
        import pptx_stdlib
        try:
            n = pptx_stdlib.build(plan, args.out, args.cjk)
            print(f"wrote {args.out} with {n} slides "
                  f"(stdlib OOXML fallback; python-pptx unavailable: {e})")
            return 0
        except Exception as e2:
            if plan_path is None and args.plan:
                Path(args.plan).write_text(
                    json.dumps(plan, ensure_ascii=False, indent=1),
                    encoding="utf-8")
            print(f"ERROR: python-pptx unavailable ({e}) and stdlib fallback "
                  f"failed ({e2}); slide plan saved", file=sys.stderr)
            return 2

    n = build(parse, plan, args.out, args.font, args.cjk)
    print(f"wrote {args.out} with {n} slides")
    return 0


if __name__ == "__main__":
    sys.exit(main())
