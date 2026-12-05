#!/usr/bin/env python3
"""Split paper statements into atomic, evidence-bound assertion candidates.

Consumes parse.json and emits np_seed.json. The point is granularity: a
paragraph that says several things becomes several candidates, each of which a
reader could accept or reject on its own, and each carrying the *smallest*
span of source text that supports it.

For every candidate:
  asp_id           stable id
  page / block     provenance anchor
  evidence_quote   the minimal supporting fragment (the clause itself)
  source_sentence  the full sentence it came from, for context
  conditions       scope that must travel with the assertion
                   ("on WikiRet", "under 30 epochs", "in this study")
  subject_hint / predicate_hint / object_hint   a starting point, not final
  predicate_reason which surface pattern produced the hint
  atomicity        1.0 = single clause, lower when a conjunction survived

Usage:
  python np_prep.py --parse parse.json --out np_seed.json
"""
from __future__ import annotations

import argparse
import json
import re

LIGATURE = re.compile(r"(?<=[A-Za-z])\s(fi|fl|ffi|ffl|ff)\s(?=[A-Za-z])")
SENT = re.compile(r"(?<=[.!?。！？])\s+")
CLAUSE_SPLIT = re.compile(
    r"\s*(?:;\s+|,\s*(?:but|while|whereas|and|so)\s+|\s+(?:while|whereas|but)\s+"
    r"|\s+and\s+(?=(?:we|it|the|our|this|a|an)\b)"
    r"|\s+and\s+(?=-?\d))", re.I)
# scope markers that must stay attached to the assertion instead of being merged
CONDITION = re.compile(
    r"\b(?:on|in|for|under|with|at|using|within|across)\s+"
    r"((?:the\s+)?[A-Za-z0-9@\-]+(?:[ ][A-Za-z0-9@\-]+){0,3})"
    r"(?=[,.;]|\s+(?:we|which|that|while|and|but|so|for|with|to)\b|$)", re.I)
NUM = re.compile(r"-?\d+(?:[.,]\d+)?")

PREDICATES = [
    ("better_than", re.compile(r"\b(outperform\w*|better than|higher than|lower than|"
                               r"surpass\w*|exceed\w*|improv\w* over)\b", re.I)),
    ("worse_than", re.compile(r"\b(worse than|underperform\w*|below)\b", re.I)),
    ("evaluated_on", re.compile(r"\b(evaluat\w+|test\w*|benchmark\w*)\b.*\b(on|over)\b", re.I)),
    ("trained_on", re.compile(r"\b(train\w*|fine-?tun\w*)\b.*\b(on)\b", re.I)),
    ("reports_value", re.compile(r"\b(reach\w*|achiev\w*|obtain\w*|report\w*|yield\w*)\b", re.I)),
    ("uses_method", re.compile(r"\b(use[sd]?|using|employs?|adopts?|appl(?:y|ies|ied))\b", re.I)),
    ("supports", re.compile(r"\b(support\w*|consistent with|in line with|confirm\w*)\b", re.I)),
    ("contradicts", re.compile(r"\b(contradict\w*|inconsistent with|conflict\w*)\b", re.I)),
    ("limits", re.compile(r"\b(cannot|may not|do not|does not|limited to|only|"
                          r"remains? unclear|not transfer\w*)\b", re.I)),
]

STOP_SUBJECT = {"it", "this", "these", "those", "they", "we", "our"}


def normalize(text):
    return LIGATURE.sub(lambda m: m.group(1), text or "")


def split_atomic(sentence):
    """Split one sentence into clauses that can be judged one by one."""
    parts = [p.strip() for p in CLAUSE_SPLIT.split(sentence) if p and p.strip()]
    out = []
    for p in parts:
        # a comma list of parallel findings also deserves splitting
        if p.count(",") >= 1 and len(p) > 160:
            sub = [s.strip() for s in p.split(",") if len(s.strip()) > 25]
            out.extend(sub if len(sub) > 1 else [p])
        else:
            out.append(p)
    # a fragment shorter than 18 chars is only noise when it also carries no
    # measurement; "0.85 for BERT" is a real assertion and must survive
    return [p for p in out if len(p) >= 18 or (len(p) >= 8 and NUM.search(p))]


def guess_predicate(text):
    for name, pat in PREDICATES:
        if pat.search(text):
            return name, pat.search(text).group(0)
    return "related_to", ""


def conditions_of(text):
    """Scope phrases ("on WikiRet", "under 30 epochs") that must travel with the
    assertion. A fragment that runs into a copula is cut before it, because what
    follows is the measurement itself, not a condition on it."""
    tail_stop = {"is", "are", "was", "were", "of", "in", "and", "or", "that",
                 "which", "with", "for", "to", "the", "a", "an"}
    conds = []
    for m in CONDITION.finditer(text):
        frag = f" {m.group(1).strip()} "
        # a copula or a conjunction ends the scope phrase and starts the claim
        for stop in (" is ", " are ", " was ", " were ", " and ", " or "):
            if stop in frag:
                frag = frag.split(stop)[0] + " "
        words = frag.split()
        while words and words[-1].lower() in tail_stop:
            words.pop()
        frag = " ".join(words)
        if len(frag) >= 3 and frag.lower() not in STOP_SUBJECT:
            conds.append(f"{m.group(0).split()[0]} {frag}")
    return conds[:4]


def guess_terms(text):
    """Cheap subject/object hints: leading noun phrase, trailing measured value."""
    subj = ""
    m = re.match(r"^(?:The|Our|A|An|This|These)?\s*([A-Za-z][A-Za-z0-9@\- ]{2,45}?)"
                 r"\s+(?:is|are|was|were|reaches?|outperforms?|uses?|trains?|"
                 r"evaluat\w*|achiev\w*|report\w*|yields?)\b", text, re.I)
    if m:
        subj = m.group(1).strip()
    obj = ""
    vals = NUM.findall(text)
    if vals:
        obj = vals[0]
    return subj, obj


def build(parse):
    blocks = {}
    for page in parse.get("pages", []):
        for b in page.get("blocks", []):
            blocks[b["id"]] = (page["page"], b)

    out = []
    for page in parse.get("pages", []):
        pno = page["page"]
        order = page.get("reading_order") or [b["id"] for b in page.get("blocks", [])]
        for bid in order:
            rec = blocks.get(bid)
            if not rec:
                continue
            b = rec[1]
            if b.get("type") not in ("body", "heading", "caption", "math"):
                continue
            text = normalize((b.get("text") or "").strip())
            if not text:
                continue
            for sentence in SENT.split(text):
                sentence = sentence.strip()
                if len(sentence) < 25:
                    continue
                clauses = split_atomic(sentence)
                for clause in clauses:
                    pred, why = guess_predicate(clause)
                    subj, obj = guess_terms(clause)
                    conds = [c for c in conditions_of(clause) if c not in conditions_of(sentence) or True]
                    atomicity = 1.0 if len(clauses) == 1 or clause is not clauses else 0.8
                    out.append({
                        "asp_id": f"asp{len(out)+1}",
                        "page": pno,
                        "block": bid,
                        "evidence_quote": clause[:300],
                        "source_sentence": sentence[:400],
                        "conditions": conditions_of(sentence),
                        "subject_hint": subj,
                        "predicate_hint": pred,
                        "predicate_reason": why,
                        "object_hint": obj,
                        "atomicity": 1.0 if len(clauses) == 1 else 0.9,
                    })

    return {
        "source": {
            "pages": len(parse.get("pages", [])),
            "backend": (parse.get("meta") or {}).get("backend"),
            "has_text_layer": (parse.get("meta") or {}).get("has_text_layer", True),
        },
        "predicate_vocabulary": [n for n, _p in PREDICATES],
        "summary": {
            "candidates": len(out),
            "multi_clause_sentences": sum(1 for a in out if a["atomicity"] < 1.0),
        },
        "candidates": out,
        "anchor_index": {bid: {"page": rec[0], "chars": len(normalize(rec[1].get("text") or ""))}
                         for bid, rec in blocks.items()},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parse", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    with open(args.parse, encoding="utf-8-sig") as f:
        parse = json.load(f)
    doc = build(parse)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    print(f"{doc['summary']['candidates']} atomic assertion candidates -> {args.out}")
    by_pred = {}
    for c in doc["candidates"]:
        by_pred[c["predicate_hint"]] = by_pred.get(c["predicate_hint"], 0) + 1
    print("predicate hints:", dict(sorted(by_pred.items(), key=lambda kv: -kv[1])))


if __name__ == "__main__":
    main()
