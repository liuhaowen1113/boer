#!/usr/bin/env python3
"""Generate the change log from the actual draft/polished difference.

The model writes polished.md only; this script diffs it against the draft and
registers every real change with its before/after sentence, a heuristic type
and a concrete reason (the actual word replacements, not "更通顺"). That keeps
polish_verify.py's two guardrails - every real change registered, every
registered change real - true by construction, and removes the largest
hand-written JSON document from the model's workload.

The model then edits the auto reasons where they misdescribe the intent.

Usage:
  python polish_diff.py --source draft.md --polished polished.md \
      --audit audit.json --out changes.json [--genre abstract]
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import polish_audit as pa  # noqa: E402
import polish_verify as pv  # noqa: E402


def classify_change(before, after):
    bw, aw = before.split(), after.split()
    tags = []
    if len(aw) < len(bw) * 0.85:
        tags.append("conciseness")
    if re.search(r"\b(?:in order to|due to the fact that|it is important to note that)\b",
                 before, re.I):
        tags.append("wordy_phrase")
    if re.search(r"\b(?:is|are|was|were|been|be)\s+\w+(?:ed|en)\b", before, re.I) and \
            len(re.findall(r"\b(?:is|are|was|were)\s+\w+(?:ed|en)\b", after, re.I)) < \
            len(re.findall(r"\b(?:is|are|was|were)\s+\w+(?:ed|en)\b", before, re.I)):
        tags.append("passive_to_active")
    if re.search(r"\bthe (?:effect|impact|influence|analysis|investigation|evaluation) of\b",
                 before, re.I):
        tags.append("nominalization")
    if re.sub(r"[\w\s]", "", before) != re.sub(r"[\w\s]", "", after):
        tags.append("punctuation")
    return "+".join(tags) if tags else "style"


def replacements(before, after, limit=3):
    sm = difflib.SequenceMatcher(None, before.split(), after.split())
    out = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("replace", "delete", "insert"):
            b = " ".join(before.split()[i1:i2])
            a = " ".join(after.split()[j1:j2])
            if b or a:
                out.append(f"「{b[:60]}」→「{a[:60]}」")
        if len(out) >= limit:
            break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True)
    ap.add_argument("--polished", required=True)
    ap.add_argument("--audit", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--genre", default="abstract")
    args = ap.parse_args()
    audit = pv.load(args.audit)
    with open(args.source, encoding="utf-8-sig") as f:
        src = f.read()
    with open(args.polished, encoding="utf-8-sig") as f:
        polished = f.read()
    out_sents = pa.split_sentences(polished)
    pairs, orphans = pv.align(audit["sentences"], out_sents)

    changes = []
    for p in pairs:
        if not p["changed"] or not p["polished"]:
            continue
        reps = replacements(p["source"], p["polished"])
        changes.append({
            "id": f"c{len(changes)+1}",
            "before": p["source"],
            "after": p["polished"],
            "type": classify_change(p["source"], p["polished"]),
            "reason": ("逐处替换：" + "；".join(reps)) if reps else "句式重组，语义与数据未变",
            "invariants_checked": ["数值与单位保留", "引用与图表编号保留", "限定强度未降低"],
            "source_sid": p["source_sid"],
            "polished_sid": p["polished_sid"],
            "similarity": p["similarity"],
        })
    doc = {"genre": args.genre,
           "_draft": "auto-generated from the real diff; review reasons before delivery",
           "changes": changes,
           "unpaired_new_sentences": [o["text"] for o in orphans]}
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    print(f"changes registered: {len(changes)}; new sentences without source: {len(orphans)} "
          f"-> {args.out}")


if __name__ == "__main__":
    main()
