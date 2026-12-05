#!/usr/bin/env python3
"""Audit filled notes: does the skeleton follow the paper, and can every note be
traced back to the exact block it cites?

Hard checks (exit 1):
  * notes_sections keeps the paper's detected section order (no invented or
    reordered sections);
  * every evidence item cites an existing block on the stated page, and its
    quote really is a substring of that block (whitespace-, ligature- and
    dash-insensitive), so "找得回" is machine-verified rather than asserted;
  * every paper_card field is either filled or explicitly marked unreported
    ({"text": "未报告", "reason": "..."}).

Soft checks (reported, exit 0):
  * a section slot with no content at all and no "未报告" marker;
  * a knowledge item whose key repeats with a different value (contradiction);
  * candidate claims that carry a numeric or limitation tag but were never used,
    which usually means the findings/limits section is thin.

Usage:
  python notes_check.py --skeleton notes_skeleton.json --notes notes.json \
      --parse parse.json --report notes_report.json
"""
from __future__ import annotations

import argparse
import json
import re

LIGATURE = re.compile(r"(?<=[A-Za-z])\s(fi|fl|ffi|ffl|ff)\s(?=[A-Za-z])")
CARD_FIELDS = ("research_question", "data", "method_conditions",
               "main_findings", "limitations")
UNREPORTED = ("未报告", "not reported", "unreported", "n/a", "na", "无")


def clean_key(text):
    t = LIGATURE.sub(lambda m: m.group(1), text or "")
    t = t.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    t = re.sub(r"[\u2018\u2019]", "'", t)
    t = re.sub(r"[\u201c\u201d]", '"', t)
    return re.sub(r"\s+", " ", t).strip().lower()


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skeleton", required=True)
    ap.add_argument("--notes", required=True)
    ap.add_argument("--parse", required=True)
    ap.add_argument("--report", required=True)
    args = ap.parse_args()

    sk = load(args.skeleton)
    notes = load(args.notes)
    parse = load(args.parse)

    block_text = {}
    block_page = {}
    for page in parse.get("pages", []):
        for b in page.get("blocks", []):
            block_text[b["id"]] = clean_key(b.get("text") or "")
            block_page[b["id"]] = page["page"]

    hard, soft = [], []
    order_ref = sk["structure"]["order"]
    sections_meta = {s["section_id"]: s for s in sk["structure"]["sections"]}

    # ---- 1. structure fidelity -------------------------------------------
    got = notes.get("section_order") or [s.get("section_id") for s in notes.get("sections", [])]
    if not got:
        hard.append({"check": "structure_missing", "detail": "notes.json has no section_order"})
    else:
        if got != order_ref[:len(got)] and got != order_ref:
            hard.append({"check": "structure_reordered",
                         "detail": "notes section order differs from the paper's detected order",
                         "expected": order_ref, "got": got})
        unknown = [s for s in got if s not in sections_meta]
        if unknown:
            hard.append({"check": "structure_invented_sections", "sections": unknown,
                         "detail": "section ids not present in the paper"})
        missing = [s for s in order_ref if s not in got]
        if missing:
            soft.append({"check": "structure_incomplete",
                         "sections": missing[:20],
                         "detail": "some detected sections have no note entry"})

    # ---- 2. evidence anchors ---------------------------------------------
    anchors = 0
    bad_quote, bad_page, bad_block = [], [], []
    for where, items in collect_evidence(notes):
        for ev in items:
            anchors += 1
            bid = ev.get("block")
            page = ev.get("page")
            quote = ev.get("quote") or ""
            if bid not in block_text:
                bad_block.append({"where": where, "block": bid})
                continue
            if page is not None and int(page) != block_page.get(bid):
                bad_page.append({"where": where, "block": bid,
                                 "declared": page, "actual": block_page.get(bid)})
            key = clean_key(quote)
            if not key or key not in block_text[bid]:
                bad_quote.append({"where": where, "block": bid, "quote": quote[:120]})
    if bad_block:
        hard.append({"check": "evidence_block_missing", "count": len(bad_block),
                     "items": bad_block[:20],
                     "detail": "cited block id does not exist in parse.json"})
    if bad_page:
        hard.append({"check": "evidence_page_mismatch", "count": len(bad_page),
                     "items": bad_page[:20],
                     "detail": "declared page does not match the block's real page"})
    if bad_quote:
        hard.append({"check": "evidence_quote_not_in_block", "count": len(bad_quote),
                     "items": bad_quote[:20],
                     "detail": "quote is not a substring of the cited block"})

    # ---- 3. paper card completeness --------------------------------------
    card = notes.get("paper_card") or {}
    thin = []
    for field in CARD_FIELDS:
        entry = card.get(field) or {}
        text = (entry.get("text") or "").strip()
        if not text:
            thin.append({"field": field, "issue": "empty"})
        elif text.lower().strip("。. ") in UNREPORTED and not (entry.get("reason") or "").strip():
            thin.append({"field": field, "issue": "marked unreported without reason"})
        if text and not (entry.get("evidence") or []):
            soft.append({"check": "card_field_without_evidence", "field": field})
    if thin:
        hard.append({"check": "paper_card_incomplete", "count": len(thin),
                     "items": thin,
                     "detail": "fill the field or mark 未报告 with a reason"})

    # ---- 4. section slots ------------------------------------------------
    empty_slots, unreported_slots = [], 0
    for slot in notes.get("sections", []):
        filled = [k for k in ("purpose", "method", "results", "conclusion", "limitations")
                  if (slot.get(k) or "").strip()]
        if not filled:
            if (slot.get("not_reported_reason") or "").strip():
                unreported_slots += 1
            else:
                empty_slots.append(slot.get("section_id"))
    if empty_slots:
        soft.append({"check": "empty_section_slots", "sections": empty_slots[:20],
                     "detail": "sections with no note fields and no 未报告 reason"})

    # ---- 5. contradictions and reuse -------------------------------------
    seen = {}
    for item in notes.get("knowledge", []) or []:
        key = (item.get("key") or "").strip().lower()
        val = (item.get("value") or "").strip()
        if not key:
            continue
        if key in seen and seen[key] != val:
            soft.append({"check": "knowledge_conflict", "key": item.get("key"),
                         "values": [seen[key], val]})
        else:
            seen[key] = val

    used_ids = set()
    for where, items in collect_evidence(notes):
        for ev in items:
            for cid in ev.get("claims") or []:
                used_ids.add(cid)
    numeric_unused = [c["claim_id"] for c in sk["claims"]
                      if "numeric" in c["tags"] and c["claim_id"] not in used_ids]
    limit_unused = [c["claim_id"] for c in sk["claims"]
                    if "limitation" in c["tags"] and c["claim_id"] not in used_ids]
    if limit_unused:
        soft.append({"check": "limitation_claims_unused", "count": len(limit_unused),
                     "claims": limit_unused[:15],
                     "detail": "sentences flagged as limitations were not used in the notes"})
    if numeric_unused:
        soft.append({"check": "numeric_claims_unused", "count": len(numeric_unused),
                     "claims": numeric_unused[:15],
                     "detail": "sentences carrying numbers were not used in the notes"})

    status = "failed" if hard else "ok"
    report = {
        "status": status,
        "sections_in_paper": len(order_ref),
        "sections_in_notes": len(got),
        "evidence_anchors": anchors,
        "anchors_verified": anchors - len(bad_quote) - len(bad_block) - len(bad_page),
        "card_fields_filled": sum(1 for f in CARD_FIELDS
                                  if (card.get(f) or {}).get("text")),
        "hard_issues": hard,
        "soft_issues": soft,
        "checks_run": ["structure_fidelity", "evidence_anchor", "paper_card",
                       "section_slots", "knowledge_conflict", "claim_reuse"],
    }
    with open(args.report, "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(f"status={status} anchors={report['anchors_verified']}/{anchors} "
          f"card_filled={report['card_fields_filled']}/{len(CARD_FIELDS)}")
    for h in hard:
        print(f"HARD {h['check']}: {h.get('count', h.get('detail', ''))}")
    for s in soft:
        print(f"SOFT {s['check']}")
    print(f"report -> {args.report}")
    return 1 if hard else 0


def collect_evidence(notes):
    """Yield (location, [evidence dicts]) for every anchor in the notes."""
    card = notes.get("paper_card") or {}
    for field in CARD_FIELDS:
        entry = card.get(field) or {}
        if entry.get("evidence"):
            yield f"paper_card.{field}", entry["evidence"]
    for slot in notes.get("sections", []):
        if slot.get("evidence"):
            yield f"{slot.get('section_id')}.evidence", slot["evidence"]
    for item in notes.get("knowledge", []) or []:
        if item.get("evidence"):
            yield f"knowledge.{item.get('key')}", item["evidence"]


if __name__ == "__main__":
    raise SystemExit(main())
