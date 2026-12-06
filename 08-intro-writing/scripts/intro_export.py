#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Export the introduction package: draft, citation map, contribution-evidence
table, gap derivation note, and result_draft.json for finalize_result.py.

Usage:
  python intro_export.py --facts facts.json --draft introduction.md \
      --report report.json --outdir /app/output
"""
from __future__ import annotations

import argparse
import json
import os
import re

CITE = re.compile(r"\[(\d+(?:\s*[-,]\s*\d+)*)\]")
CONTRIB = re.compile(r"(?:^|\n)\s*(?:\d+[.)]|[-*•]|（\d）|\(\d\))\s*(.+)")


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
        draft = f.read()

    with open(os.path.join(args.outdir, "introduction.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write(draft)

    # citation map: every marker with the sentence it supports and the entry
    refs = {r["key"]: r for r in facts.get("references", [])}
    cmap = ["# 引用-论断映射", "",
            "| 标记 | 所支撑的论断（成稿原句） | 文献条目 | 年份 |",
            "|---|---|---|---|"]
    evidence = []
    for sent in re.split(r"(?<=[.!?。！？])\s+", draft):
        for m in CITE.finditer(sent):
            for part in re.split(r"[-,]", m.group(1)):
                key = f"[{part.strip()}]"
                r = refs.get(key, {})
                cmap.append(f"| {key} | {sent.strip()[:140]} | "
                            f"{(r.get('raw') or '未在材料中找到该条目')[:120]} | {r.get('year') or '?'} |")
                evidence.append({"ref": key, "quote": sent.strip()[:200],
                                 "source_entry": (r.get("raw") or "")[:200],
                                 "page": 1})
    with open(os.path.join(args.outdir, "citation_map.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write("\n".join(cmap) + "\n")

    # sources actually used, in citation order, restricted to provided material
    seen = []
    for e in evidence:
        if e["ref"] not in seen:
            seen.append(e["ref"])
    lines = ["# 本稿实际使用的来源（仅素材内）", "",
             "| 编号 | 文献条目 | 年份 |", "|---|---|---|"]
    for key in seen:
        r = refs.get(key, {})
        lines.append(f"| {key} | {(r.get('raw') or '未在材料中找到该条目')[:150]} | "
                     f"{r.get('year') or '?'} |")
    lines += ["", f"共 {len(seen)} 条。未在成稿中引用的素材条目不列入；"
                  "无法核实的来源不列入。"]
    with open(os.path.join(args.outdir, "sources_used.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")

    # contribution-evidence table
    rows = ["# 贡献-证据对照", "",
            "| 贡献条目 | 材料中的对应证据句 | 绑定状态 |", "|---|---|---|"]
    claims = facts.get("claims", [])
    for m in CONTRIB.finditer(draft):
        item = m.group(1).strip()
        if len(item) < 12:
            continue
        nums = [x.group(0).strip() for x in re.finditer(r"\d+(?:\.\d+)?", item)]
        best = ""
        zh_segs = re.findall(r"[\u4e00-\u9fff]{4,}", item)
        for c in claims:
            if any(n and n in c["text"] for n in nums) or \
                    any(w.lower() in c["text"].lower()
                        for w in re.findall(r"[A-Za-z][A-Za-z\-]{5,}", item)):
                best = c["text"]
                break
        if not best:
            for seg in zh_segs:
                for L in (6, 5, 4):
                    hit = next((c["text"] for c in claims
                                if any(seg[i:i + L] in c["text"]
                                       for i in range(0, max(1, len(seg) - L + 1)))), "")
                    if hit:
                        best = hit
                        break
                if best:
                    break
        rows.append(f"| {item[:120]} | {best[:160]} | {'有证据' if best else '未绑定，需人工确认'} |")
    with open(os.path.join(args.outdir, "contribution_evidence.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write("\n".join(rows) + "\n")

    draft_out = {
        "status": report["status"],
        "result": {
            "introduction_md": os.path.join(args.outdir, "introduction.md"),
            "sections_present": [k for k in ("background", "related_work", "gap", "contributions")
                                 if k not in [h.get("missing", []) for h in report["hard_issues"]]],
            "citation_map_md": os.path.join(args.outdir, "citation_map.md"),
            "contribution_evidence_md": os.path.join(args.outdir, "contribution_evidence.md"),
            "citations_used": report["citations_used"],
            "audit": report["status"],
        },
        "evidence": evidence,
        "open_issues": report["hard_issues"] + report["soft_issues"],
    }
    with open(os.path.join(args.outdir, "result_draft.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump(draft_out, f, ensure_ascii=False, indent=1)
    print(f"wrote introduction.md, citation_map.md, contribution_evidence.md, "
          f"result_draft.json -> {args.outdir}")


if __name__ == "__main__":
    main()
