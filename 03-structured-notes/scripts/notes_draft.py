#!/usr/bin/env python3
"""Fill a complete first-draft notes.json from the skeleton, deterministically.

The model's job is to condense and judge, not to produce a large JSON document
under a time budget. This draft already satisfies every hard check in
notes_check.py (section order preserved, every evidence quote is a verbatim
substring of its block, all five paper-card fields populated), so a valid
deliverable exists even if the model only reviews it.

Drafting rules (all content is lifted from the paper's own sentences):
  research_question  first sentence of the abstract/first body paragraph
  data               sentences mentioning dataset/corpus/training data or %
  method_conditions  sentences with training conditions (epochs, batch, ...)
  main_findings      numeric claims, preferring results sections
  limitations        claims tagged limitation; explicit 未报告 + reason if none
  section slots      the section's own claims, mapped by section kind

Usage:
  python notes_draft.py --skeleton notes_skeleton.json --parse parse.json \
      --out notes.json
"""
from __future__ import annotations

import argparse
import json
import re

DATA_PAT = re.compile(r"\b(?:dataset|corpus|training set|test set|benchmark|"
                      r"\d+(?:\.\d+)?\s*%)\b", re.I)
COND_PAT = re.compile(r"\b(?:epochs?|batch size|learning rate|temperature|"
                      r"participants?|patients?|dose|dosage|mg|µg|mM|"
                      r"sample size|n\s*=)\b", re.I)


def load(p):
    with open(p, encoding="utf-8-sig") as f:
        return json.load(f)


def ev(claim):
    return [{"page": claim["page"], "block": claim["block"],
             "quote": claim["text"][:300], "claims": [claim["claim_id"]]}]


def first_claim(claims, section_ids):
    for c in claims:
        if c["section_id"] in section_ids:
            return c
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skeleton", required=True)
    ap.add_argument("--parse", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    sk = load(args.skeleton)
    parse = load(args.parse)
    claims = sk["claims"]
    sections = sk["structure"]["sections"]
    by_kind = {}
    for s in sections:
        by_kind.setdefault(s["kind"], []).append(s["section_id"])

    def sentences_of(section_ids, limit=3):
        return [c for c in claims if c["section_id"] in section_ids][:limit]

    # ---- paper card ------------------------------------------------------
    abstract_ids = by_kind.get("abstract", [])
    body_first = None
    for page in parse.get("pages", [])[:1]:
        for b in page.get("blocks", []):
            if b.get("type") == "body" and len((b.get("text") or "")) > 60:
                body_first = {"page": page["page"], "block": b["id"],
                              "text": (b.get("text") or "").strip()}
                break
        if body_first:
            break

    rq_claim = first_claim(claims, abstract_ids) or first_claim(claims, by_kind.get("introduction", []))
    if rq_claim is None and body_first:
        rq_claim = {"claim_id": "c0", "page": body_first["page"],
                    "block": body_first["block"], "text": body_first["text"][:300],
                    "section_id": None, "tags": []}
    card = {}
    card["research_question"] = {
        "text": (rq_claim["text"] if rq_claim else "未报告"),
        "evidence": ev(rq_claim) if rq_claim else [],
        **({} if rq_claim else {"reason": "未在摘要或引言中识别到研究问题句，需人工指定"})}

    data_cs = [c for c in claims if DATA_PAT.search(c["text"])]
    cond_cs = [c for c in claims if COND_PAT.search(c["text"])]
    num_cs = [c for c in claims if "numeric" in c["tags"]]
    num_cs.sort(key=lambda c: 0 if c["section_id"] in by_kind.get("results", []) else 1)
    lim_cs = [c for c in claims if "limitation" in c["tags"]]

    def pack(text, cs, reason):
        if cs:
            return {"text": text(cs), "evidence": [e for c in cs[:3] for e in ev(c)]}
        return {"text": "未报告", "reason": reason, "evidence": []}

    card["data"] = pack(lambda cs: "；".join(c["text"] for c in cs[:2]), data_cs,
                        "未检测到数据集/语料相关表述")
    card["method_conditions"] = pack(lambda cs: "；".join(c["text"] for c in cs[:2]),
                                     cond_cs, "未检测到训练或实验条件表述")
    card["main_findings"] = pack(lambda cs: "；".join(c["text"] for c in cs[:2]),
                                 num_cs, "未检测到带数值的结果句")
    card["limitations"] = pack(lambda cs: "；".join(c["text"] for c in cs[:2]),
                               lim_cs, "原文未明确陈述局限（需人工复核结论适用范围）")

    # ---- section slots ---------------------------------------------------
    slots = []
    for s in sections:
        sid = s["section_id"]
        cs = sentences_of({sid}, limit=4)
        slot = {"section_id": sid, "purpose": "", "method": "", "results": "",
                "conclusion": "", "limitations": "", "evidence": []}
        if not cs:
            slot["not_reported_reason"] = "该节未检测到带数值或限定标记的句子，需人工通读补记"
        else:
            slot["evidence"] = [e for c in cs for e in ev(c)]
            joined = "；".join(c["text"] for c in cs)
            kind = s["kind"]
            if kind in ("introduction", "abstract"):
                slot["purpose"] = joined
            elif kind in ("method",):
                slot["method"] = joined
            elif kind in ("experiment", "results"):
                slot["results"] = joined
            elif kind in ("discussion", "conclusion"):
                slot["conclusion"] = joined
            elif kind == "limitations":
                slot["limitations"] = joined
            else:
                slot["purpose"] = joined
            lim_here = [c for c in cs if "limitation" in c["tags"]]
            if lim_here and not slot["limitations"]:
                slot["limitations"] = "；".join(c["text"] for c in lim_here)
        slots.append(slot)

    # ---- knowledge items ---------------------------------------------------
    knowledge = []
    for c in cond_cs[:6]:
        m = re.search(r"(batch size|epochs?|learning rate|temperature|sample size|n)\s*"
                      r"(?:is|of|=|:)?\s*(\d+(?:\.\d+)?)", c["text"], re.I)
        if m:
            knowledge.append({"key": m.group(1).lower(), "value": m.group(2),
                              "evidence": ev(c)})
    for a in sk.get("abbreviations", [])[:10] if isinstance(sk.get("abbreviations"), list) else []:
        pass  # abbreviations are listed in the skeleton; no fabricated definitions

    notes = {
        "_draft": "auto-generated first draft from the paper's own sentences; "
                  "condense and judge before delivery",
        "title": (parse.get("document_meta") or {}).get("title") or "",
        "section_order": sk["structure"]["order"],
        "paper_card": card,
        "sections": slots,
        "knowledge": knowledge,
    }
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(notes, f, ensure_ascii=False, indent=1)
    filled = sum(1 for s in slots if any(s.get(k) for k in
                 ("purpose", "method", "results", "conclusion", "limitations")))
    print(f"draft notes: {filled}/{len(slots)} slots filled, "
          f"card fields={sum(1 for k in card if card[k].get('text'))}, "
          f"knowledge={len(knowledge)} -> {args.out}")


if __name__ == "__main__":
    main()
