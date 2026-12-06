#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the fact pack for introduction / related-work writing.

Reads the case material (Markdown/text/JSON notes, or a PDF via the word-level
base) and produces facts.json:
  source_text     normalised material text (the only legitimate fact source)
  numbers         every number+unit surface in the material (the draft may not
                  introduce numbers outside this multiset, except its own years
                  of citation which must also appear here)
  references      bibliography entries with author/year/venue surfaces
  claims          sentences carrying numbers, comparisons or limitations
  method_terms    recurring technical noun phrases (for related-work grouping)
  sections        material's own headings, if any

Nothing here is written by the model; every item keeps its location.

Usage:
  python intro_prepare.py --material <file-or-dir> --out facts.json
  python intro_prepare.py --material paper.pdf --out facts.json   # uses the base
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

NUM = re.compile(r"\b\d+(?:\.\d+)?\s*(?:%|points?|epochs?|ms|s|mg|µg|mM|K|M|"
                 r"GB|MB|×|x)?\b")
REF_LINE = re.compile(r"^\s*(?:\[(\d+)\]|(\d+)[.)])\s+(.{15,400})$")
YEAR = re.compile(r"\b(19|20)\d{2}\b")
CLAIM = re.compile(r"\b(?:we|our|propose|show|achieve|outperform|improve|"
                   r"however|limitation|fails?|cannot|only|state-of-the-art|"
                   r"sota|accuracy|f1|nDCG|显著|本文|提出|证明|局限)\b", re.I)
VAGUE = re.compile(r"近年来|受到广泛关注|in recent years|has attracted", re.I)


def read_material(path):
    """Return (text, origin_note). PDFs go through the word-level base."""
    if os.path.isdir(path):
        parts = []
        for name in sorted(os.listdir(path)):
            if name.lower().endswith((".md", ".txt", ".json")):
                with open(os.path.join(path, name), encoding="utf-8-sig") as f:
                    parts.append(f"\n\n## file: {name}\n" + f.read())
        return "".join(parts), "directory"
    low = path.lower()
    if low.endswith((".md", ".txt", ".json")):
        with open(path, encoding="utf-8-sig") as f:
            return f.read(), "text"
    if low.endswith(".pdf"):
        here = os.path.dirname(os.path.abspath(__file__))
        work = os.path.join(os.path.dirname(os.path.abspath(path)), "_intro_words")
        os.makedirs(work, exist_ok=True)
        words = os.path.join(work, "words.json")
        doc = os.path.join(work, "document.json")
        subprocess.run([sys.executable, os.path.join(here, "pdf_words.py"),
                        "--pdf", path, "--out", words], check=True)
        subprocess.run([sys.executable, os.path.join(here, "structure_build.py"),
                        "--words", words, "--out", doc], check=True)
        d = json.load(open(doc, encoding="utf-8-sig"))
        text = "\n".join(e.get("text", "") for e in d["elements"])
        return text, "pdf+structure"
    raise SystemExit(f"unsupported material type: {path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--material", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    text, origin = read_material(args.material)

    numbers = {}
    for m in NUM.finditer(text):
        surface = m.group(0).strip()
        numbers[surface] = numbers.get(surface, 0) + 1

    references = []
    for line in text.splitlines():
        m = REF_LINE.match(line.strip())
        if m and YEAR.search(line):
            num = m.group(1) or m.group(2)
            body = m.group(3).strip()
            references.append({"key": f"[{num}]", "raw": body,
                               "year": (YEAR.search(body) or [None])[0]
                               if YEAR.search(body) else None})

    sentences = re.split(r"(?<=[.!?。！？])\s+", text)
    claims = []
    for i, s in enumerate(sentences):
        s = s.strip()
        if len(s) < 25 or len(s) > 600:
            continue
        if CLAIM.search(s) or NUM.search(s):
            claims.append({"sid": f"m{i+1}", "text": s,
                           "has_number": bool(NUM.search(s)),
                           "is_limitation": bool(re.search(
                               r"however|limitation|fails?|cannot|only|局限|不足", s, re.I)),
                           "is_vague_opening": bool(VAGUE.search(s))})

    headings = [ln.strip() for ln in text.splitlines()
                if re.match(r"^#{1,4}\s+\S", ln.strip())]

    facts = {
        "origin": origin,
        "material_chars": len(text),
        "source_text": text,
        "numbers": numbers,
        "references": references,
        "claims": claims,
        "method_terms": [],
        "sections": headings,
        "empty_material": len(text.strip()) < 200,
    }
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(facts, f, ensure_ascii=False, indent=1)
    print(f"facts: {len(text)} chars, {len(numbers)} distinct numbers, "
          f"{len(references)} references, {len(claims)} claims -> {args.out}")


if __name__ == "__main__":
    main()
