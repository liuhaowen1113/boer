#!/usr/bin/env python3
"""Export the polished text together with everything needed to review it.

Outputs (default /app/output):
  polished.md       the polished text, followed by a change table
                    (原文 / 改文 / 类型 / 理由) so every edit is reviewable
  changes.csv       the same table as data, one row per edit
  terminology.md    the terminology table the polish committed to
  compare.md        side-by-side draft vs polished, sentence by sentence,
                    with the similarity each pair reached
  result_skeleton.json  result/evidence prefilled for result.json

Usage:
  python polish_export.py --source draft.md --polished polished.md \
      --audit audit.json --changes changes.json --report report.json \
      --outdir /app/output [--title "..."]
"""
from __future__ import annotations

import argparse
import csv
import json
import os

import polish_audit as pa
import polish_verify as pv


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True)
    ap.add_argument("--polished", required=True)
    ap.add_argument("--audit", required=True)
    ap.add_argument("--changes", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--title", default="")
    args = ap.parse_args()

    audit = load(args.audit)
    changes = load(args.changes)
    report = load(args.report)
    with open(args.source, encoding="utf-8-sig") as f:
        src = f.read()
    with open(args.polished, encoding="utf-8-sig") as f:
        out = f.read()
    os.makedirs(args.outdir, exist_ok=True)
    title = args.title or "Academic language polish"
    entries = changes.get("changes") or []

    # ---- polished.md -------------------------------------------------------
    md = [f"# {title}", ""]
    md.append(f"- 校核状态：{report['status']}")
    md.append(f"- 改动句数：{report['sentences']['changed']}（登记 {report['sentences']['declared_changes']} 条，"
              f"覆盖 {report['sentences']['covered']} 处）")
    inv = report["invariants"]
    md.append(f"- 数值：{inv['numbers']['draft']} → {inv['numbers']['polished']}；"
              f"引用：{inv['citations']['draft']} → {inv['citations']['polished']}；"
              f"限定词：{inv['hedges']['draft']} → {inv['hedges']['polished']}；"
              f"否定：{inv['negations']['draft']} → {inv['negations']['polished']}")
    md.append(f"- 篇幅比：{report['length_ratio']}")
    md.append("")
    md.append("## 润色后正文")
    md.append("")
    md.append(out.strip())
    md.append("")
    md.append("## 修改清单")
    md.append("")
    md.append("| # | 原文 | 改文 | 类型 | 理由 |")
    md.append("|---|---|---|---|---|")
    for e in entries:
        md.append(f"| {e.get('id','')} | {e.get('before','')} | {e.get('after','')} "
                  f"| {e.get('type','')} | {e.get('reason','')} |")
    md.append("")
    with open(os.path.join(args.outdir, "polished.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write("\n".join(md))

    # ---- changes.csv -------------------------------------------------------
    with open(os.path.join(args.outdir, "changes.csv"), "w",
              encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "before", "after", "type", "reason", "invariants_checked"])
        for e in entries:
            w.writerow([e.get("id", ""), e.get("before", ""), e.get("after", ""),
                        e.get("type", ""), e.get("reason", ""),
                        ";".join(e.get("invariants_checked") or [])])

    # ---- terminology.md ----------------------------------------------------
    term_md = [f"# 术语与缩写在本次润色中的口径", ""]
    term_md.append("## 缩写首次出现形式")
    term_md.append("")
    if audit["invariants"]["acronyms"]:
        term_md.append("| 全称 | 缩写 | 处理 |")
        term_md.append("|---|---|---|")
        for a in audit["invariants"]["acronyms"]:
            term_md.append(f"| {a['expansion']} | {a['acronym']} | 首次出现处保留「全称 (缩写)」 |")
    else:
        term_md.append("（原文未定义缩写）")
    term_md.append("")
    term_md.append("## 原文中的大小写/拼写变体（润色后应统一）")
    term_md.append("")
    if audit.get("terminology"):
        term_md.append("| 归一形式 | 原文出现的写法 |")
        term_md.append("|---|---|")
        for t in audit["terminology"]:
            term_md.append(f"| {t['normalized']} | {'; '.join(t['surfaces'])} |")
    else:
        term_md.append("（原文未出现同一术语的多种写法）")
    term_md.append("")
    with open(os.path.join(args.outdir, "terminology.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write("\n".join(term_md))

    # ---- compare.md --------------------------------------------------------
    pairs, orphans = pv.align(pa.split_sentences(src), pa.split_sentences(out))
    cmp_md = [f"# 逐句对照", "", "| 原文 | 改文 | 相似度 | 是否改动 |", "|---|---|---|---|"]
    for p in pairs:
        mark = "改动" if p["changed"] else "未动"
        cmp_md.append(f"| {p['source']} | {p['polished'] or '（缺失）'} "
                      f"| {p['similarity']} | {mark} |")
    for o in orphans:
        cmp_md.append(f"| （无对应原文） | {o['text']} | — | 新增 |")
    cmp_md.append("")
    with open(os.path.join(args.outdir, "compare.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write("\n".join(cmp_md))

    # ---- result skeleton ---------------------------------------------------
    evidence = [{"ref": e.get("id"), "before": e.get("before", "")[:180],
                 "after": e.get("after", "")[:180], "type": e.get("type", ""),
                 "page": 1, "quote": e.get("before", "")[:180]}
                for e in entries]
    skeleton = {
        "status": report["status"],
        "result": {
            "polished_text": out.strip(),
            "changes": entries,
            "audit": {"status": report["status"],
                      "numbers": report["invariants"]["numbers"],
                      "citations": report["invariants"]["citations"],
                      "hedges": report["invariants"]["hedges"],
                      "negations": report["invariants"]["negations"],
                      "length_ratio": report["length_ratio"]},
            "files": {k: os.path.join(args.outdir, v) for k, v in {
                "polished_md": "polished.md", "changes_csv": "changes.csv",
                "terminology_md": "terminology.md", "compare_md": "compare.md"}.items()},
        },
        "evidence": evidence,
        "open_issues": report["hard_issues"] + report["soft_issues"],
    }
    with open(os.path.join(args.outdir, "result_skeleton.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump(skeleton, f, ensure_ascii=False, indent=1)

    print(f"wrote polished.md, changes.csv, terminology.md, compare.md, "
          f"result_skeleton.json -> {args.outdir}")
    print(f"change entries: {len(entries)}, sentences compared: {len(pairs)}")


if __name__ == "__main__":
    main()
