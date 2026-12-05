#!/usr/bin/env python3
"""Render the bilingual deliverable and a result.json skeleton.

Outputs (default /app/output):
  bilingual.md    paragraph-aligned bilingual text with page/block provenance
  bilingual.html  self-contained side-by-side page (printable, no assets)
  glossary.md     source term -> target term, with first occurrence
  result_skeleton.json  result/evidence structure prefilled from the audit

The skeleton is a starting point for the agent's result.json, not a substitute:
status, uncertainty and the full output_contract fields still have to be filled
honestly from the actual run.

Usage:
  python build_bilingual.py --units units.json --translation translation.json \
      --report report.json --outdir /app/output
"""
from __future__ import annotations

import argparse
import html
import json
import os

PRIORITY_TAG = {"high": "核心", "medium": "正文", "low": "参考"}


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--units", required=True)
    ap.add_argument("--translation", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--title", default="")
    args = ap.parse_args()

    units_doc = load(args.units)
    units = units_doc["units"]
    tr = load(args.translation)
    translations = tr.get("translations") or {}
    glossary = tr.get("glossary") or units_doc.get("glossary") or []
    report = load(args.report)

    os.makedirs(args.outdir, exist_ok=True)
    title = args.title or "Bilingual Translation"

    # ---- markdown ----------------------------------------------------------
    md = [f"# {title}", "",
          f"- 源页数：{units_doc['source'].get('pages')}",
          f"- 段落单元：{len(units)}（待译 {report['units_to_translate']}，"
          f"已译 {report['units_translated']}）",
          f"- 覆盖率：{report['coverage']}",
          f"- 状态：{report['status']}", ""]
    if report["hard_issues"] or report["soft_issues"]:
        md.append("## 校验发现")
        md.append("")
        for issue in report["hard_issues"]:
            md.append(f"- **HARD · {issue['check']}**：{issue.get('detail', '')}"
                      f"（{issue.get('count', len(issue.get('units', [])))} 处）")
        for issue in report["soft_issues"]:
            md.append(f"- SOFT · {issue['check']}：{issue.get('detail', '')}"
                      f"（{issue.get('count', 0)} 处）")
        md.append("")

    current_page = None
    for u in units:
        if u["page"] != current_page:
            current_page = u["page"]
            md += ["", f"## p.{current_page}", ""]
        tgt = (translations.get(u["unit_id"]) or "").strip()
        tag = PRIORITY_TAG.get(u["priority"], u["priority"])
        md.append(f"**[{u['unit_id']} · {tag} · {u['kind']}]**")
        md.append("")
        md.append(f"> {u['source_text']}")
        md.append("")
        md.append(tgt if tgt else "_（未译：见校验报告）_")
        md.append("")
    with open(os.path.join(args.outdir, "bilingual.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write("\n".join(md))

    # ---- html --------------------------------------------------------------
    rows = []
    current_page = None
    for u in units:
        if u["page"] != current_page:
            current_page = u["page"]
            rows.append(f'<tr class="pagebreak"><td colspan="3">p.{current_page}</td></tr>')
        tgt = (translations.get(u["unit_id"]) or "").strip()
        body = html.escape(tgt) if tgt else '<span class="missing">（未译）</span>'
        rows.append(
            "<tr>"
            f'<td class="meta">{html.escape(u["unit_id"])}<br>{html.escape(u["kind"])}</td>'
            f'<td class="src">{html.escape(u["source_text"])}</td>'
            f'<td class="tgt">{body}</td>'
            "</tr>")

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>{html.escape(title)}</title>
<style>
 body{{font-family:"Noto Sans CJK SC","Microsoft YaHei",system-ui,sans-serif;
       margin:0;padding:24px;color:#1c2733;background:#fff}}
 h1{{font-size:22px;margin:0 0 8px}}
 .summary{{color:#4a5b6e;font-size:13px;margin-bottom:16px}}
 table{{border-collapse:collapse;width:100%;table-layout:fixed}}
 th,td{{border:1px solid #d8e0e8;padding:8px 10px;vertical-align:top;font-size:13px;
        line-height:1.6}}
 th{{background:#eef3f8;text-align:left;position:sticky;top:0}}
 td.meta{{width:110px;color:#6b7d8f;font-size:11px;font-family:ui-monospace,monospace}}
 td.src{{width:44%;color:#3d4d5c}}
 td.tgt{{width:44%}}
 tr.pagebreak td{{background:#f6f9fc;font-weight:600;color:#2d6ca2}}
 .missing{{color:#b02a37}}
 @media print{{thead{{display:table-header-group}}}}
</style></head><body>
<h1>{html.escape(title)}</h1>
<div class="summary">段落单元 {len(units)} · 已译 {report['units_translated']} ·
覆盖率 {report['coverage']} · 状态 {report['status']}</div>
<table><thead><tr><th>定位</th><th>原文</th><th>译文</th></tr></thead>
<tbody>
{chr(10).join(rows)}
</tbody></table></body></html>
"""
    with open(os.path.join(args.outdir, "bilingual.html"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write(doc)

    # ---- glossary ----------------------------------------------------------
    g = ["# 术语表", "",
         "| 源术语 | 译名 | 类型 | 出现 | 首次位置 |",
         "|---|---|---|---|---|"]
    for item in glossary:
        target = (item.get("target_term") or "").strip() or "_待定_"
        g.append(f"| {item.get('source_term','')} | {target} | {item.get('kind','')} "
                 f"| {item.get('count','')} | p.{item.get('first_page','')} "
                 f"{item.get('first_block','')} |")
    with open(os.path.join(args.outdir, "glossary.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write("\n".join(g) + "\n")

    # ---- result skeleton ---------------------------------------------------
    evidence = []
    for u in units:
        if u.get("do_not_translate"):
            continue
        tgt = (translations.get(u["unit_id"]) or "").strip()
        evidence.append({
            "ref": u["unit_id"],
            "page": u["page"],
            "block": u["block_id"],
            "quote": u["source_text"][:180],
            "translated": bool(tgt),
        })
    skeleton = {
        "status": report["status"],
        "result": {
            "translation": {
                "source": units_doc["source"],
                "coverage": report["coverage"],
                "units_translated": report["units_translated"],
                "units_to_translate": report["units_to_translate"],
                "bilingual_md": os.path.join(args.outdir, "bilingual.md"),
                "bilingual_html": os.path.join(args.outdir, "bilingual.html"),
                "glossary_md": os.path.join(args.outdir, "glossary.md"),
            },
            "glossary": [
                {"source_term": i.get("source_term"), "target_term": i.get("target_term"),
                 "page": i.get("first_page")}
                for i in glossary if (i.get("target_term") or "").strip()
            ],
        },
        "evidence": evidence,
        "checks": report["checks_run"],
        "open_issues": report["hard_issues"] + report["soft_issues"],
    }
    path = os.path.join(args.outdir, "result_skeleton.json")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(skeleton, f, ensure_ascii=False, indent=1)

    print(f"wrote bilingual.md, bilingual.html, glossary.md, result_skeleton.json -> {args.outdir}")
    print(f"evidence rows: {len(evidence)}")


if __name__ == "__main__":
    main()
