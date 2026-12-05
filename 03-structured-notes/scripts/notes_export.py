#!/usr/bin/env python3
"""Export reusable reading notes from a filled notes.json.

Outputs (default /app/output):
  notes.md        structured notes in the paper's own section order, every key
                  note carrying page/block/quote
  paper_card.json one record per field, ready to sit in a comparison table
  paper_card.csv  the same card as one CSV row (append across papers)
  index.json      searchable entries: term -> where it appears
  result_skeleton.json  result/evidence prefilled for result.json

Usage:
  python notes_export.py --skeleton notes_skeleton.json --notes notes.json \
      --report notes_report.json --outdir /app/output [--title "..."]
"""
from __future__ import annotations

import argparse
import csv
import json
import os

CARD_FIELDS = ("research_question", "data", "method_conditions",
               "main_findings", "limitations")
SLOT_LABELS = (("purpose", "目的"), ("method", "方法"), ("results", "结果"),
               ("conclusion", "结论"), ("limitations", "局限"))


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def fmt_evidence(evs):
    out = []
    for ev in evs or []:
        page = ev.get("page")
        block = ev.get("block")
        quote = (ev.get("quote") or "").strip()
        out.append(f"p.{page} · {block}  「{quote}」")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skeleton", required=True)
    ap.add_argument("--notes", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--title", default="")
    args = ap.parse_args()

    sk = load(args.skeleton)
    notes = load(args.notes)
    report = load(args.report)
    os.makedirs(args.outdir, exist_ok=True)
    title = args.title or (notes.get("title") or "Structured Reading Notes")

    # ---- notes.md ----------------------------------------------------------
    md = [f"# {title}", ""]
    md.append(f"- 章节数：{report['sections_in_paper']}（笔记覆盖 {report['sections_in_notes']}）")
    md.append(f"- 证据锚点：{report['anchors_verified']}/{report['evidence_anchors']} 通过回链校验")
    md.append(f"- 论文卡片：{report['card_fields_filled']}/{len(CARD_FIELDS)} 字段已填")
    md.append(f"- 校核状态：{report['status']}")
    md.append("")
    md.append("## 论文卡片")
    md.append("")
    card = notes.get("paper_card") or {}
    for field in CARD_FIELDS:
        entry = card.get(field) or {}
        text = (entry.get("text") or "（未填）").strip()
        md.append(f"**{field}**：{text}")
        for line in fmt_evidence(entry.get("evidence")):
            md.append(f"  - {line}")
        md.append("")
    md.append("## 分章笔记")
    md.append("")
    meta = {s["section_id"]: s for s in sk["structure"]["sections"]}
    for slot in notes.get("sections", []):
        sid = slot.get("section_id")
        m = meta.get(sid, {})
        label = f"{m.get('number','')} {m.get('title','')}".strip() or sid
        md.append(f"### {sid} · {label}  (p.{m.get('page','?')}, {m.get('kind','')})")
        md.append("")
        for key, cn in SLOT_LABELS:
            val = (slot.get(key) or "").strip()
            if val:
                md.append(f"- **{cn}**：{val}")
        if (slot.get("not_reported_reason") or "").strip():
            md.append(f"- **未报告**：{slot['not_reported_reason']}")
        for line in fmt_evidence(slot.get("evidence")):
            md.append(f"  - 依据 {line}")
        md.append("")
    kn = notes.get("knowledge") or []
    if kn:
        md.append("## 知识点")
        md.append("")
        md.append("| 条目 | 值 | 定位 |")
        md.append("|---|---|---|")
        for item in kn:
            ev = (item.get("evidence") or [{}])[0]
            md.append(f"| {item.get('key','')} | {item.get('value','')} "
                      f"| p.{ev.get('page','?')} {ev.get('block','')} |")
        md.append("")
    with open(os.path.join(args.outdir, "notes.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(md))

    # ---- paper_card.json / csv --------------------------------------------
    with open(os.path.join(args.outdir, "paper_card.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump({"title": title, "fields": card}, f, ensure_ascii=False, indent=1)
    with open(os.path.join(args.outdir, "paper_card.csv"), "w",
              encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["title"] + list(CARD_FIELDS))
        w.writerow([title] + [(card.get(k) or {}).get("text", "") for k in CARD_FIELDS])

    # ---- searchable index --------------------------------------------------
    index = {"by_block": {}, "by_tag": {}, "by_claim": {}}
    for claim in sk.get("claims", []):
        for tag in claim["tags"]:
            index["by_tag"].setdefault(tag, []).append(claim["claim_id"])
        index["by_claim"][claim["claim_id"]] = {
            "page": claim["page"], "block": claim["block"],
            "section_id": claim["section_id"], "text": claim["text"]}
    for slot in notes.get("sections", []):
        for ev in slot.get("evidence") or []:
            index["by_block"].setdefault(ev.get("block"), []).append(slot.get("section_id"))
    with open(os.path.join(args.outdir, "index.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump(index, f, ensure_ascii=False, indent=1)

    # ---- result skeleton ---------------------------------------------------
    evidence = []
    for field in CARD_FIELDS:
        for ev in (card.get(field) or {}).get("evidence") or []:
            evidence.append({"ref": f"paper_card.{field}", "page": ev.get("page"),
                             "block": ev.get("block"), "quote": (ev.get("quote") or "")[:180]})
    for slot in notes.get("sections", []):
        for ev in slot.get("evidence") or []:
            evidence.append({"ref": slot.get("section_id"), "page": ev.get("page"),
                             "block": ev.get("block"), "quote": (ev.get("quote") or "")[:180]})
    skeleton = {
        "status": report["status"],
        "result": {
            "sections": notes.get("sections", []),
            "section_structure": sk["structure"]["sections"],
            "paper_card": {k: (card.get(k) or {}).get("text", "") for k in CARD_FIELDS},
            "knowledge": notes.get("knowledge", []),
            "notes_md": os.path.join(args.outdir, "notes.md"),
            "index_json": os.path.join(args.outdir, "index.json"),
            "audit": {"status": report["status"],
                      "anchors_verified": report["anchors_verified"],
                      "anchors_total": report["evidence_anchors"]},
        },
        "evidence": evidence,
        "open_issues": report["hard_issues"] + report["soft_issues"],
    }
    with open(os.path.join(args.outdir, "result_skeleton.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump(skeleton, f, ensure_ascii=False, indent=1)

    print(f"wrote notes.md, paper_card.json/csv, index.json, result_skeleton.json -> {args.outdir}")
    print(f"evidence rows: {len(evidence)}")


if __name__ == "__main__":
    main()
