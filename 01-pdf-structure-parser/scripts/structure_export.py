#!/usr/bin/env python3
"""Export the rebuilt document for review and downstream use.

Outputs (default /app/output):
  document.md    full text in reading order with per-element anchors as HTML
                 comments (page + element id + bbox), tables as Markdown,
                 equations verbatim with their numbers, references, footnotes,
                 and headers/footers listed separately at the end
  tables.md      every table with its cell matrix and raggedness flag
  anchors.json   element id -> {page, bbox, type, text preview}, the lookup
                 table for "核得回"
  result_draft.json  prefilled status/evidence/uncertainty/change_log for
                 finalize_result.py

Usage:
  python structure_export.py --doc document.json --report parse_report.json \
      --outdir /app/output [--title "..."]
"""
from __future__ import annotations

import argparse
import json
import os


def load(p):
    with open(p, encoding="utf-8-sig") as f:
        return json.load(f)


def md_table(tab):
    rows = tab["rows"]
    if not rows:
        return []
    ncols = max(len(r) for r in rows)
    out = []
    header = rows[0] + [""] * (ncols - len(rows[0]))
    out.append("| " + " | ".join(header) + " |")
    out.append("|" + "|".join(["---"] * ncols) + "|")
    for r in rows[1:]:
        out.append("| " + " | ".join(r + [""] * (ncols - len(r))) + " |")
    if tab["ragged"]:
        out.append(f"> 行宽不一致（可能存在合并单元格，几何无法判定）："
                   f"列数 {tab['n_cols']}，已按原样保留。")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--doc", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--title", default="")
    args = ap.parse_args()
    doc = load(args.doc)
    report = load(args.report)
    os.makedirs(args.outdir, exist_ok=True)

    tables_by_id = {t["id"]: t for t in doc["tables"]}
    title = args.title or (doc["document_meta"].get("title") or "Parsed document")

    md = [f"# {title}", ""]
    dm = doc["document_meta"]
    if dm.get("authors"):
        md.append(f"**Authors**: {dm['authors']}")
        md.append("")
    md.append(f"- 解析后端：{doc['meta'].get('backend')}；页数：{doc['meta'].get('pages')}")
    md.append(f"- 校验：{report['status']}；词覆盖率 {report['coverage']}；"
              f"逐字一致 {report['verbatim_ok']}/{report['verbatim_checked']}；"
              f"表格 {report['tables']}；公式 {report['equations']}；"
              f"断字还原 {report['dehyphenations']} 处")
    md.append("")
    if dm.get("abstract"):
        md.append("## Abstract")
        md.append("")
        md.append(dm["abstract"])
        md.append("")

    anchors = {}
    back_matter = []
    for el in doc["elements"]:
        anchors[el["id"]] = {"page": el["page"], "type": el["type"],
                             "bbox": [round(v, 1) for v in el["bbox"]],
                             "text": (el.get("text") or "")[:120]}
        if el["type"] in ("header", "footer", "footnote"):
            back_matter.append(f"- [{el['type']} p.{el['page']} {el['id']}] {el['text']}")
            continue
        if el["type"] == "table_row":
            continue  # rendered with its table
        if el["type"] == "heading":
            num = f"{el['number']} " if el.get("number") else ""
            level = min(6, (el.get("level") or 1) + 1)
            md.append(f"{'#' * level} {num}{el['text']}  <!-- {el['id']} · p.{el['page']} -->")
            md.append("")
            continue
        if el["type"] in ("table_caption",):
            md.append(f"**{el['text']}**  <!-- {el['id']} · p.{el['page']} -->")
            md.append("")
            tab = tables_by_id.get(el.get("table"))
            if tab:
                md.extend(md_table(tab))
                md.append("")
            continue
        if el["type"] == "figure_caption":
            md.append(f"*{el['text']}*  <!-- {el['id']} · p.{el['page']} -->")
            md.append("")
            continue
        if el["type"] == "equation":
            num = f"  ({el['number']})" if el.get("number") else ""
            md.append(f"> {el['text']}{num}  <!-- {el['id']} · p.{el['page']} -->")
            md.append("")
            continue
        if el["type"] == "reference":
            md.append(f"- {el['text']}  <!-- {el['id']} · p.{el['page']} -->")
            continue
        md.append(f"{el.get('text','')}  <!-- {el['id']} · p.{el['page']} -->")
        md.append("")

    if back_matter:
        md.append("## 页眉 / 页脚 / 脚注（单独归类，不混入正文）")
        md.append("")
        md.extend(back_matter)
        md.append("")
    if doc.get("gaps"):
        md.append("## 未能归类的词（如实列出，未猜测补齐）")
        md.append("")
        for g in doc["gaps"][:40]:
            md.append(f"- p.{g['page']} {g['bbox']}: `{g['word']}`")
        md.append("")

    with open(os.path.join(args.outdir, "document.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write("\n".join(md))

    tm = ["# 表格结构", ""]
    for t in doc["tables"]:
        tm.append(f"## {t['id']} · p.{t['page']} · {t['caption']}")
        tm.append("")
        tm.extend(md_table(t))
        tm.append("")
        tm.append(f"- 行×列：{t['n_rows']}×{t['n_cols']}；单元格 {len(t['cells'])} 个，"
                  f"均带 bbox；合并单元格：{t['merged_cells']}")
        tm.append("")
    if not doc["tables"]:
        tm.append("（未检测到表格；若原文含图片型表格，见 result.json 的 uncertainty）")
    with open(os.path.join(args.outdir, "tables.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write("\n".join(tm))

    with open(os.path.join(args.outdir, "anchors.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump(anchors, f, ensure_ascii=False, indent=1)

    # ---- result draft ------------------------------------------------------
    evidence = []
    for el in doc["elements"]:
        if el["type"] in ("heading", "equation", "table_caption", "figure_caption"):
            evidence.append({"element": el["id"], "page": el["page"],
                             "bbox": el["bbox"], "quote": (el.get("text") or "")[:180]})
    for el in doc["elements"]:
        if el["type"] == "paragraph":
            evidence.append({"element": el["id"], "page": el["page"],
                             "bbox": el["bbox"], "quote": (el.get("text") or "")[:180]})
    uncertainty = list(doc.get("uncertainty") or [])
    if doc["gaps"]:
        uncertainty.append({"target": "未归类词",
                            "reason": f"{len(doc['gaps'])} 个词未能归入任何元素，坐标见 document.md 附录",
                            "confidence": "high"})
    if not doc["meta"].get("has_text_layer", True):
        uncertainty.append({"target": "文字层",
                            "reason": "部分页面无文字层，需要 OCR；未对无文字层页面做内容猜测",
                            "confidence": "high"})
    for t in doc["tables"]:
        if t["ragged"]:
            uncertainty.append({"target": f"表格 {t['id']} 的合并单元格",
                                "reason": "行宽不一致，合并关系不能仅凭文字几何判定",
                                "confidence": "high"})
    status = "success" if report["status"] == "ok" and doc.get("status") == "ok" else "partial"
    draft = {
        "status": status,
        "document": {
            "title": dm.get("title"), "authors": dm.get("authors"),
            "pages": doc["meta"].get("pages"),
            "sections": doc["sections"],
            "tables": [{"id": t["id"], "page": t["page"], "caption": t["caption"],
                        "rows": t["n_rows"], "cols": t["n_cols"]} for t in doc["tables"]],
            "equations": [{"id": e["id"], "page": e["page"], "number": e["number"],
                           "text": e["text"]} for e in doc["equations"]],
            "files": {"document_json": "document.json", "document_md": "document.md",
                      "tables_md": "tables.md", "anchors_json": "anchors.json"},
        },
        "result": {"audit": report["status"], "coverage": report["coverage"],
                   "verbatim_ok": report["verbatim_ok"],
                   "verbatim_checked": report["verbatim_checked"],
                   "symbols_source": sum(report["symbols_source"].values()),
                   "symbols_output": sum(report["symbols_output"].values())},
        "evidence": evidence,
        "uncertainty": uncertainty,
        "change_log": [
            {"step": "extract", "action": "word_level",
             "note": f"backend={doc['meta'].get('backend')}，逐词提取并保留 bbox"},
            {"step": "layout", "action": "bands_and_columns",
             "note": "跨栏行切分水平带，带内先左栏后右栏，避免串栏"},
            {"step": "text", "action": "dehyphenation",
             "note": f"行尾断字还原 {report['dehyphenations']} 处"},
        ],
    }
    with open(os.path.join(args.outdir, "result_draft.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump(draft, f, ensure_ascii=False, indent=1)

    print(f"wrote document.md, tables.md, anchors.json, result_draft.json -> {args.outdir}")


if __name__ == "__main__":
    main()
