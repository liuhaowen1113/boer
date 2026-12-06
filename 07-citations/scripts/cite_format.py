#!/usr/bin/env python3
"""Render a checked bibliography into a target style, keeping the numbering that
the text uses.

Outputs (default /app/output):
  references.md          the list in the target style, numbered in citation
                         order (numeric styles) or alphabetically (APA)
  references.bib         a normalized BibTeX file with the merged records
  citation_map.csv       marker -> key -> list number -> the sentence it sits on
  merge_log.md           every merge decision with its basis
  result_skeleton.json   result/evidence prefilled for result.json

Styles: ieee (numbered, [1]), apa (author-year, alphabetical), gbt7714
(numbered with type markers such as [J]/[C]/[M]).

Usage:
  python cite_format.py --parsed cite_parsed.json --report cite_report.json \
      --style ieee --outdir /app/output [--title "..."]
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re

TYPE_MARK = {"article": "[J]", "inproceedings": "[C]", "conference": "[C]",
             "book": "[M]", "phdthesis": "[D]", "mastersthesis": "[D]",
             "techreport": "[R]", "misc": "[Z]"}


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def authors_list(fields):
    a = fields.get("author") or fields.get("authors") or ""
    a = re.sub(r"\s+and\s+", ";", a)
    parts = [p.strip() for p in a.split(";") if p.strip()]
    out = []
    for p in parts:
        if "," in p:
            last, first = [x.strip() for x in p.split(",", 1)]
            out.append((last, first))
        else:
            toks = p.split()
            out.append((toks[-1], " ".join(toks[:-1])) if toks else (p, ""))
    return out


def initials(first):
    out = []
    for tok in re.split(r"[\s.\-]+", first or ""):
        if tok:
            out.append(tok[0].upper() + ".")
    return " ".join(out)


def fix_pages(v):
    return (v or "").replace("--", "\u2013")


def fmt_ieee(e, n):
    f = e["fields"]
    au = authors_list(f)
    names = ", ".join(f"{initials(fn)} {ln}" for ln, fn in au[:6])
    if len(au) > 6:
        names += ", et al."
    bits = [f"{names}," if names else ""]
    bits.append(f"“{f.get('title','')},”")
    if f.get("journal"):
        bits.append(f"*{f['journal']}*,")
    elif f.get("booktitle"):
        bits.append(f"in *{f['booktitle']}*,")
    if f.get("volume"):
        bits.append(f"vol. {f['volume']},")
    if f.get("number"):
        bits.append(f"no. {f['number']},")
    if f.get("pages"):
        bits.append(f"pp. {fix_pages(f['pages'])},")
    bits.append(f"{f.get('year','')}.")
    if f.get("doi"):
        bits.append(f"doi: {f['doi']}.")
    return f"[{n}] " + " ".join(b for b in bits if b).strip()


def fmt_apa(e, _n):
    f = e["fields"]
    au = authors_list(f)
    names = ", ".join(f"{ln}, {initials(fn)}" for ln, fn in au)
    year = f.get("year", "n.d.")
    title = f.get("title", "")
    venue = f.get("journal") or f.get("booktitle") or f.get("publisher") or ""
    tail = ""
    if f.get("volume"):
        tail = f"*{f['volume']}*"
        if f.get("number"):
            tail += f"({f['number']})"
        if f.get("pages"):
            tail += f", {fix_pages(f['pages'])}"
    parts = [f"{names} ({year})." if names else f"({year}).", f"{title}."]
    if venue:
        parts.append(f"*{venue}*.")
    if tail:
        parts.append(tail + ".")
    if f.get("doi"):
        parts.append(f"https://doi.org/{f['doi']}")
    return " ".join(parts)


def fmt_gbt(e, n):
    f = e["fields"]
    au = authors_list(f)
    names = ", ".join(f"{ln} {initials(fn).replace(' ', '').rstrip('.')}"
                      for ln, fn in au[:3])
    if len(au) > 3:
        names += ", 等"
    mark = TYPE_MARK.get(e["type"], "[Z]")
    venue = f.get("journal") or f.get("booktitle") or f.get("publisher") or ""
    bits = [f"{names}.", f"{f.get('title','')}{mark}."]
    if venue:
        bits.append(f"{venue},")
    if f.get("year"):
        bits.append(f"{f['year']},")
    tail = ""
    if f.get("volume"):
        tail = f"{f['volume']}"
        if f.get("number"):
            tail += f"({f['number']})"
    if f.get("pages"):
        tail += f": {fix_pages(f['pages'])}" if tail else fix_pages(f["pages"])
    if tail:
        bits.append(tail + ".")
    if f.get("doi"):
        bits.append(f"DOI: {f['doi']}.")
    return f"[{n}] " + " ".join(b for b in bits if b).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parsed", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--style", default="ieee", choices=["ieee", "apa", "gbt7714"])
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--title", default="References")
    args = ap.parse_args()

    doc = load(args.parsed)
    report = load(args.report)
    entries = {e["key"]: e for e in doc["bibliography"]["entries"]}
    spans = doc["citations"]

    order, seen = [], set()
    for s in spans:
        for k in s["keys"]:
            if k not in seen:
                seen.add(k)
                if k in entries:
                    order.append(k)

    os.makedirs(args.outdir, exist_ok=True)
    fmt = {"ieee": fmt_ieee, "apa": fmt_apa, "gbt7714": fmt_gbt}[args.style]
    if args.style == "apa":
        order = sorted(order, key=lambda k: (entries[k]["fields"].get("author", "").lower(),
                                             entries[k]["fields"].get("year", "")))
    lines, numbered = [], {}
    for i, k in enumerate(order, start=1):
        numbered[k] = i
        lines.append(fmt(entries[k], i))

    md = [f"# {args.title}", ""]
    md.append(f"- 样式：{args.style}；条目：{len(order)}（库内共 {len(entries)} 条）")
    md.append(f"- 校核状态：{report['status']}")
    md.append("")
    md.extend(f"{ln}\n" for ln in lines)
    with open(os.path.join(args.outdir, "references.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write("\n".join(md))

    with open(os.path.join(args.outdir, "references.bib"), "w",
              encoding="utf-8", newline="\n") as f:
        for k in order:
            e = entries[k]
            f.write(f"@{e['type']}{{{k},\n")
            for fld, val in e["fields"].items():
                if fld == "raw":
                    continue
                f.write(f"  {fld} = {{{val}}},\n")
            f.write("}\n\n")

    with open(os.path.join(args.outdir, "citation_map.csv"), "w",
              encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["sid", "marker", "keys", "list_number", "sentence"])
        for s in spans:
            nums = ";".join(str(numbered.get(k, "")) for k in s["keys"])
            w.writerow([s["sid"], s["surface"], ";".join(s["keys"]), nums,
                        (s.get("sentence") or "")[:200]])

    ml = ["# 合并记录", ""]
    if report.get("merges"):
        ml.append("| 条目 A | 条目 B | 判定依据 | 题名 |")
        ml.append("|---|---|---|---|")
        for m in report["merges"]:
            ml.append(f"| {m['a']} | {m['b']} | {m['reason']} | "
                      f"{m['titles'][0]} / {m['titles'][1]} |")
    else:
        ml.append("（未发现重复条目）")
    ml.append("")
    with open(os.path.join(args.outdir, "merge_log.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write("\n".join(ml))

    evidence = [{"ref": s["sid"], "marker": s["surface"], "keys": s["keys"],
                 "sentence": (s.get("sentence") or "")[:180],
                 "page": 1, "quote": (s.get("sentence") or s["surface"])[:180]} for s in spans]
    skeleton = {
        "status": report["status"],
        # contract-facing fields are written at the top level with their final
        # content, so result.json never depends on generic field-name mapping
        "references": lines,
        "citations": numbered,
        "reference_list": lines,
        "citation_order": order,
        "result": {"style": args.style, "references": lines,
                   "reference_list": lines,
                   "citation_order": order,
                   "numbering": numbered,
                   "audit": {"status": report["status"],
                             "markers": report["citations"]["markers"],
                             "entries": report["bibliography"]["entries"],
                             "merges": len(report.get("merges") or [])},
                   "files": {k: os.path.join(args.outdir, v) for k, v in {
                       "references_md": "references.md",
                       "references_bib": "references.bib",
                       "citation_map_csv": "citation_map.csv",
                       "merge_log_md": "merge_log.md"}.items()}},
        "evidence": evidence,
        "open_issues": report["hard_issues"] + report["soft_issues"],
    }
    with open(os.path.join(args.outdir, "result_skeleton.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump(skeleton, f, ensure_ascii=False, indent=1)

    print(f"rendered {len(order)} references in {args.style} -> {args.outdir}")


if __name__ == "__main__":
    main()
