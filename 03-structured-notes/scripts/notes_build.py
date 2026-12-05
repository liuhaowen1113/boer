#!/usr/bin/env python3
"""Build a structured-reading skeleton that follows the paper's own structure.

Consumes parse.json and emits notes_skeleton.json:

  sections       the paper's own heading order (never a generic template),
                 each with section_id / level / number / title / page / block
  slots          one note slot per section (purpose / method / results /
                 conclusion / limitations), empty and waiting to be filled
  paper_card     fixed fields for cross-paper comparison, each with evidence[]
  claims         candidate sentences worth keeping: numeric results, hedged
                 conclusions, and explicit limitation markers, each already
                 anchored to page + block
  anchor_index   block_id -> {page, section_id, chars} so a quote can be checked
  abbreviations  acronym -> first expansion seen in the text

Every anchor produced here is verifiable: notes_check.py later requires each
note's quote to be an actual substring of the cited block.

Usage:
  python notes_build.py --parse parse.json --out notes_skeleton.json
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict

LIGATURE = re.compile(r"(?<=[A-Za-z])\s(fi|fl|ffi|ffl|ff)\s(?=[A-Za-z])")
NUM_HEAD = re.compile(r"^\s*(\d+(?:\.\d+)*)\s*[.)]?\s+(\S.*)$")
HEADSET = {
    "abstract": "abstract", "introduction": "introduction", "background": "background",
    "related work": "related_work", "method": "method", "methods": "method",
    "methodology": "method", "approach": "method", "experiment": "experiment",
    "experiments": "experiment", "results": "results", "result": "results",
    "discussion": "discussion", "conclusion": "conclusion", "conclusions": "conclusion",
    "limitations": "limitations", "references": "references",
    "摘要": "abstract", "引言": "introduction", "方法": "method", "实验": "experiment",
    "结果": "results", "讨论": "discussion", "结论": "conclusion", "参考文献": "references",
}

# sentences that carry a keepable fact
NUMERIC = re.compile(r"\d")
HEDGE = re.compile(
    r"\b(may|might|could|suggest|suggests|indicate|indicates|appear|appears|likely|"
    r"possible|possibly|presumably|we assume|assumed|under the assumption)\b", re.I)
LIMIT = re.compile(
    r"\b(limitation|limitations|limited to|only|however|caveat|remains? unclear|"
    r"not clear|future work|do not|does not|cannot|failed to|small sample|"
    r"single[- ](?:site|centre|center)|synthetic)\b", re.I)
SENT_SPLIT = re.compile(r"(?<=[.!?。！？])\s+")
ABBREV = re.compile(r"\b([A-Z][A-Za-z0-9\-]{1,10})\s*\(([A-Z]{2,10})\)")


def normalize(text):
    return LIGATURE.sub(lambda m: m.group(1), text or "")


def clean_key(text):
    """Whitespace-insensitive comparison key for quote matching."""
    t = normalize(text)
    t = t.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    t = re.sub(r"[\u2018\u2019]", "'", t)
    t = re.sub(r"[\u201c\u201d]", '"', t)
    return re.sub(r"\s+", " ", t).strip().lower()


def heading_kind(title):
    low = re.sub(r"[^a-z\u4e00-\u9fff ]", "", title.lower()).strip()
    if low in HEADSET:
        return HEADSET[low]
    for k, v in HEADSET.items():
        if len(k) > 4 and low.startswith(k):
            return v
    return "other"


def build(parse):
    meta = parse.get("document_meta") or {}
    skip_headings = {meta.get("title_element"), meta.get("authors_element")}
    blocks = {}
    for page in parse.get("pages", []):
        for b in page.get("blocks", []):
            blocks[b["id"]] = {"page": page["page"], "block": b}

    sections = []
    for page in parse.get("pages", []):
        pno = page["page"]
        order = page.get("reading_order") or [b["id"] for b in page.get("blocks", [])]
        for bid in order:
            rec = blocks.get(bid)
            if not rec:
                continue
            b = rec["block"]
            text = normalize((b.get("text") or "").strip())
            if not text:
                continue
            if b.get("type") == "heading" and bid not in skip_headings:
                m = NUM_HEAD.match(text)
                number = m.group(1) if m else ""
                title = m.group(2) if m else text
                sections.append({
                    "section_id": f"s{len(sections)+1}",
                    "level": (number.count(".") + 1) if number else 1,
                    "number": number,
                    "title": title.strip(),
                    "kind": heading_kind(title),
                    "page": pno,
                    "block": bid,
                    "y": (b.get("bbox") or [0, 0, 0, 0])[1],
                })

    if not sections:  # no headings detected: fall back to one section per page
        for page in parse.get("pages", []):
            sections.append({
                "section_id": f"s{len(sections)+1}", "level": 1, "number": "",
                "title": f"page {page['page']}", "kind": "other",
                "page": page["page"], "block": (page.get("blocks") or [{}])[0].get("id", ""),
                "y": 0.0,
            })

    # Assign every block to the latest heading at or above it on the same page.
    # Reading order alone is not enough: a block whose bbox spans the whole page
    # (typical of a merged two-column extraction) would otherwise land outside
    # any section.
    headings_by_page = defaultdict(list)
    for s in sections:
        headings_by_page[s["page"]].append((s["y"], s["section_id"]))
    for pno in headings_by_page:
        headings_by_page[pno].sort()

    block_to_section = {}
    for bid, rec in blocks.items():
        b = rec["block"]
        if b.get("type") == "heading":
            for s in sections:
                if s["block"] == bid:
                    block_to_section[bid] = s["section_id"]
                    break
            continue
        y = (b.get("bbox") or [0, 0, 0, 0])[1]
        sid = None
        for hy, hid in headings_by_page.get(rec["page"], []):
            if hy <= y + 2:
                sid = hid
            else:
                break
        if sid:
            block_to_section[bid] = sid

    slots = []
    for s in sections:
        if s["kind"] == "references":
            continue
        slots.append({
            "section_id": s["section_id"],
            "kind": s["kind"],
            "purpose": "",
            "method": "",
            "results": "",
            "conclusion": "",
            "limitations": "",
            "evidence": [],
        })

    claims = []
    abbreviations = {}
    for page in parse.get("pages", []):
        pno = page["page"]
        order = page.get("reading_order") or [b["id"] for b in page.get("blocks", [])]
        for bid in order:
            rec = blocks.get(bid)
            if not rec:
                continue
            b = rec["block"]
            text = normalize((b.get("text") or "").strip())
            if not text or b.get("type") not in ("body", "heading", "caption", "math"):
                continue
            for m in ABBREV.finditer(text):
                abbreviations.setdefault(m.group(2), m.group(1))
            for sent in SENT_SPLIT.split(text):
                sent = sent.strip()
                if len(sent) < 30:
                    continue
                tags = []
                if NUMERIC.search(sent):
                    tags.append("numeric")
                if HEDGE.search(sent):
                    tags.append("hedged")
                if LIMIT.search(sent):
                    tags.append("limitation")
                if not tags:
                    continue
                claims.append({
                    "claim_id": f"c{len(claims)+1}",
                    "section_id": block_to_section.get(bid),
                    "page": pno,
                    "block": bid,
                    "tags": tags,
                    "text": sent[:400],
                })

    anchor_index = {
        bid: {"page": rec["page"],
              "section_id": block_to_section.get(bid),
              "chars": len(normalize((rec["block"].get("text") or "")))}
        for bid, rec in blocks.items()
    }

    return {
        "source": {
            "pages": len(parse.get("pages", [])),
            "backend": (parse.get("meta") or {}).get("backend"),
            "has_text_layer": (parse.get("meta") or {}).get("has_text_layer", True),
        },
        "structure": {
            "sections": [{k: v for k, v in s.items() if k not in ("blocks", "y")} for s in sections],
            "order": [s["section_id"] for s in sections],
            "block_to_section": block_to_section,
        },
        "slots": slots,
        "paper_card": {
            "research_question": {"text": "", "evidence": []},
            "data": {"text": "", "evidence": []},
            "method_conditions": {"text": "", "evidence": []},
            "main_findings": {"text": "", "evidence": []},
            "limitations": {"text": "", "evidence": []},
        },
        "claims": claims,
        "abbreviations": abbreviations,
        "anchor_index": anchor_index,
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
    kinds = Counter(s["kind"] for s in doc["structure"]["sections"])
    print(f"{len(doc['structure']['sections'])} sections, {len(doc['slots'])} note slots, "
          f"{len(doc['claims'])} candidate claims, {len(doc['abbreviations'])} abbreviations")
    print("section kinds:", dict(kinds))
    print(f"-> {args.out}")


if __name__ == "__main__":
    main()
