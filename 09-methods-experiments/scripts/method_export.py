#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Export the methods/experiments package: chapter, sourced parameter table,
gap/clarification list, reproducibility checklist and result_draft.json.

Usage:
  python method_export.py --facts facts.json --draft chapter.md \
      --report report.json --outdir /app/output
"""
from __future__ import annotations

import argparse
import json
import os


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts", required=True)
    ap.add_argument("--draft", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    facts = json.load(open(args.facts, encoding="utf-8-sig"))
    report = json.load(open(args.report, encoding="utf-8-sig"))
    with open(args.draft, encoding="utf-8-sig") as f:
        chapter = f.read()
    with open(os.path.join(args.outdir, "chapter.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write(chapter)

    # sourced parameter table
    pt = ["# 参数溯源表", "", "| 参数 | 取值 | 来源（文件:行号） |", "|---|---|---|"]
    for p in facts.get("parameters", []):
        pt.append(f"| {p['name']} | {p['value']} | {p['file']}:{p['line']} |")
    with open(os.path.join(args.outdir, "parameters.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write("\n".join(pt) + "\n")

    # reproducibility checklist from the material itself
    rc = ["# 复现清单", "", "| 项目 | 材料中的内容 | 来源 |", "|---|---|---|"]
    for e in facts.get("environment", []):
        rc.append(f"| 环境/种子 | {e['text'][:100]} | {e['file']}:{e['line']} |")
    for c in facts.get("commands", []):
        rc.append(f"| 运行命令 | `{c['command'][:120]}` | {c['file']}:{c['line']} |")
    for item in facts.get("missing_reproducibility", []):
        rc.append(f"| {item} | 材料未提供，需作者确认 | — |")
    with open(os.path.join(args.outdir, "reproducibility.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write("\n".join(rc) + "\n")

    # clarification list: what the author still has to answer
    gaps = ["# 缺口与追问清单", ""]
    for item in facts.get("missing_reproducibility", []):
        gaps.append(f"- 材料未提供 **{item}**：请补充或确认标注为未报告。")
    for h in report["hard_issues"]:
        gaps.append(f"- 硬校验 {h['check']}：{json.dumps(h, ensure_ascii=False)[:160]}")
    for s in report["soft_issues"]:
        gaps.append(f"- 提示 {s['check']}：{s.get('detail', '')}")
    if len(gaps) == 2:
        gaps.append("- 无；六要素与来源校验均通过。")
    with open(os.path.join(args.outdir, "clarifications.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write("\n".join(gaps) + "\n")

    evidence = [{"ref": f"{p['file']}:{p['line']}", "quote": f"{p['name']} = {p['value']}",
                 "page": 1} for p in facts.get("parameters", [])]
    evidence += [{"ref": f"{r['file']}:{r['line']}", "quote": r["text"][:160], "page": 1}
                 for r in facts.get("results", [])]
    draft_out = {
        "status": report["status"],
        "result": {
            "chapter_md": os.path.join(args.outdir, "chapter.md"),
            "parameters_md": os.path.join(args.outdir, "parameters.md"),
            "reproducibility_md": os.path.join(args.outdir, "reproducibility.md"),
            "clarifications_md": os.path.join(args.outdir, "clarifications.md"),
            "elements_present": report["elements_present"],
            "audit": report["status"],
        },
        "evidence": evidence,
        "open_issues": report["hard_issues"] + report["soft_issues"],
    }
    with open(os.path.join(args.outdir, "result_draft.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump(draft_out, f, ensure_ascii=False, indent=1)
    print(f"wrote chapter.md, parameters.md, reproducibility.md, clarifications.md, "
          f"result_draft.json -> {args.outdir}")


if __name__ == "__main__":
    main()
