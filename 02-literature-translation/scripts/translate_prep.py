#!/usr/bin/env python3
"""Build translation work units, a glossary, and a protected-token inventory.

Consumes parse.json (from parse_pdf.py) and emits units.json: paragraph-level
segments with page/block provenance, a priority for budget-limited translation,
candidate domain terms for the glossary, and the tokens that must survive
translation verbatim (numbers, units, formulas, citations, figure/table refs).

Usage:
  python translate_prep.py --parse /app/work/parse.json --out /app/work/units.json
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict

# ---- segmentation -----------------------------------------------------------

MAX_UNIT_CHARS = 1200
SENT_END = re.compile(r"(?<=[.!?。！？])\s+")

# Extraction artefacts that would otherwise be translated literally.
# 1) ligature glyphs (fi/fl/ffi/ffl/ff) arrive as a separate token inside a word
LIGATURE_SPLIT = re.compile(r"(?<=[A-Za-z])\s(fi|fl|ffi|ffl|ff)\s(?=[A-Za-z])")
LIGATURE_TOKEN = re.compile(r"(?<=[A-Za-z])(fi|fl|ffi|ffl|ff)(?=[A-Za-z])")
# 2) a word broken at a line end keeps its hyphen in the extracted block
LINE_BREAK_HYPHEN = re.compile(r"(?<=[a-z])-$")


def normalize_text(text):
    """Repair ligature artefacts; return (clean_text, list_of_fixes)."""
    fixes = []
    fixed = LIGATURE_SPLIT.sub(lambda m: m.group(1), text)
    if fixed != text:
        fixes.append("ligature_space_joined")
        text = fixed
    return text, fixes

# Blocks that carry the paper's skeleton get translated first when budget is tight.
PRIORITY_HEADING = "high"
PRIORITY_CAPTION = "high"
PRIORITY_BODY = "medium"
PRIORITY_REFERENCE = "low"

REF_HEADING = re.compile(
    r"^\s*(references?|bibliography|literature cited|参考文献)\s*$", re.I)
# a real caption label is followed by punctuation; "Table 1 reports ..." is body
# text that merely mentions a table, so the loose form also needs a short block
CAPTION_STRICT = re.compile(
    r"^\s*(Fig(?:ure)?|Tab(?:le)?|Scheme|Chart)\.?\s*[0-9IVX]+\s*[:.|]", re.I)
CAPTION_LOOSE = re.compile(
    r"^\s*(Fig(?:ure)?|Tab(?:le)?|Scheme|Chart)\.?\s*[0-9IVX]+\b", re.I)
CAPTION_MAX_LOOSE_CHARS = 260


def is_caption(text):
    if CAPTION_STRICT.match(text):
        return True
    return bool(CAPTION_LOOSE.match(text)) and len(text) <= CAPTION_MAX_LOOSE_CHARS

# ---- protected tokens -------------------------------------------------------

# order matters: try the most specific patterns first
TOKEN_PATTERNS = [
    ("doi", re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b")),
    ("url", re.compile(r"https?://\S+")),
    ("citation_numeric", re.compile(r"\[[0-9]+(?:[-,–]\s*[0-9]+)*\]")),
    ("citation_author", re.compile(r"\([A-Z][A-Za-z\-']+(?:\s+et\s+al\.?)?,?\s*(?:19|20)\d{2}[a-z]?\)")),
    ("figure_ref", re.compile(r"\b(?:Figs?|Figures?|Tables?|Eqs?|Equations?|Secs?|Sections?|Schemes?)\.?\s*[0-9]+[A-Za-z]?\b")),
    ("formula", re.compile(r"\$[^$]{1,200}\$")),
    ("greek_var", re.compile(r"\b(?:alpha|beta|gamma|delta|epsilon|theta|lambda|mu|sigma|tau|phi|omega)\b")),
    ("number_unit", re.compile(
        r"\b\d+(?:[.,]\d+)?\s?(?:%|‰|±|×|~|≈)?\s?"
        r"(?:mg|kg|g|μg|ng|mL|L|μL|mm|cm|m|km|nm|μm|ms|s|min|h|d|K|°C|"
        r"Pa|kPa|MPa|GPa|Hz|kHz|MHz|GHz|V|mV|A|mA|W|kW|J|kJ|cal|kcal|"
        r"mol|mmol|μmol|M|mM|μM|nM|Da|kDa|bp|kb|rpm|g/L|mg/L|wt%|vol%)\b")),
    ("plain_number", re.compile(r"\b\d+(?:[.,]\d+)*\b")),
    ("acronym", re.compile(r"\b[A-Z]{2,}[A-Za-z0-9\-]*\b")),
]


def protected_tokens(text):
    """Return [(kind, token)] for spans that must be preserved verbatim."""
    found = []
    taken = []  # (start, end) already claimed by a more specific pattern
    for kind, pat in TOKEN_PATTERNS:
        for m in pat.finditer(text):
            s, e = m.span()
            if any(s < te and ts < e for ts, te in taken):
                continue
            taken.append((s, e))
            found.append((kind, m.group(0)))
    return sorted(found)


# ---- glossary candidates ----------------------------------------------------

STOP_TERMS = set("""
the of and in on for with to from by as at is are was were be been being this that these those
we our it its their they them than then thus therefore however moreover furthermore which where when
图 表 式 第 章 节
""".split())

TERM_PATTERNS = [
    ("acronym", re.compile(r"\b[A-Z]{2,6}\b")),
    ("multiword", re.compile(r"\b(?:[A-Z][a-z]{2,}|[a-z]{3,})(?:\s+(?:of|for|in|and|with)?\s*(?:[A-Z][a-z]{2,}|[a-z]{3,})){1,2}\b")),
    ("hyphenated", re.compile(r"\b[a-z]{3,}(?:-[a-z]{3,}){1,2}\b")),
]


def glossary_candidates(units):
    """Score repeated technical terms; return top candidates with first location."""
    counts = Counter()
    first = {}
    kind_of = {}
    for u in units:
        text = u["source_text"]
        for kind, pat in TERM_PATTERNS:
            for m in pat.finditer(text):
                term = m.group(0).strip()
                low = term.lower()
                if low in STOP_TERMS or len(term) < 3:
                    continue
                if term.isdigit():
                    continue
                counts[low] += 1
                if low not in first:
                    first[low] = {"page": u["page"], "block": u["block_id"],
                                  "unit_id": u["unit_id"], "surface": term}
                    kind_of[low] = kind
    out = []
    for low, n in counts.most_common(120):
        if n < 2 and kind_of.get(low) != "acronym":
            continue
        loc = first[low]
        out.append({
            "source_term": loc["surface"],
            "key": low,
            "kind": kind_of.get(low, "term"),
            "count": n,
            "first_page": loc["page"],
            "first_block": loc["block"],
            "target_term": "",
        })
    return out


# ---- unit construction ------------------------------------------------------

def split_block(text):
    """Split an over-long block at sentence ends, keeping every character."""
    text = text.strip()
    if len(text) <= MAX_UNIT_CHARS:
        return [text] if text else []
    parts, buf = [], ""
    for sent in SENT_END.split(text):
        if not sent:
            continue
        if buf and len(buf) + len(sent) > MAX_UNIT_CHARS:
            parts.append(buf.strip())
            buf = sent
        else:
            buf = (buf + " " + sent) if buf else sent
    if buf.strip():
        parts.append(buf.strip())
    return parts


def build_units(parse):
    units = []
    fixes = Counter()
    in_references = False
    for page in parse.get("pages", []):
        pno = page["page"]
        blocks = {b["id"]: b for b in page.get("blocks", [])}
        order = page.get("reading_order") or [b["id"] for b in page.get("blocks", [])]
        pending = []  # (bid, bbox, text, btype) already normalised
        for bid in order:
            b = blocks.get(bid)
            if not b:
                continue
            text = (b.get("text") or "").strip()
            if not text:
                continue
            btype = b.get("type", "body")
            if btype in ("footer", "header") and len(text) < 120:
                continue
            if len(re.sub(r"\W", "", text)) < 2 and not any(ch.isdigit() for ch in text):
                fixes["noise_block_dropped"] += 1
                continue
            text, fx = normalize_text(text)
            for f in fx:
                fixes[f] += 1
            # a word broken at a line end: join before it becomes two units
            if (pending and pending[-1][2].endswith("-")
                    and text[:1].islower() and btype == pending[-1][3]):
                pbid, pbbox, ptext, ptype = pending[-1]
                pending[-1] = (pbid, pbbox, ptext[:-1] + text, ptype)
                fixes["line_break_word_joined"] += 1
                continue
            pending.append((bid, b.get("bbox"), text, btype))

        for bid, bbox, text, btype in pending:
            if REF_HEADING.match(text):
                in_references = True
                priority = PRIORITY_HEADING
            elif is_caption(text):
                priority = PRIORITY_CAPTION
            elif btype == "heading":
                priority = PRIORITY_HEADING
            elif in_references:
                priority = PRIORITY_REFERENCE
            else:
                priority = PRIORITY_BODY

            for k, piece in enumerate(split_block(text)):
                uid = f"u{pno}-{bid}" + (f"-{k+1}" if k else "")
                kind = btype
                if in_references and priority == PRIORITY_REFERENCE:
                    kind = "reference"
                units.append({
                    "unit_id": uid,
                    "page": pno,
                    "block_id": bid,
                    "kind": kind,
                    "priority": priority,
                    "source_text": piece,
                    "bbox": bbox,
                    "do_not_translate": kind == "reference",
                })
    return units, fixes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parse", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    with open(args.parse, encoding="utf-8-sig") as f:
        parse = json.load(f)
    units, fixes = build_units(parse)
    for u in units:
        u.pop("protected", None)  # recomputed by the checker from source text

    prio = Counter(u["priority"] for u in units)
    out = {
        "source": {
            "parse": args.parse,
            "pages": len(parse.get("pages", [])),
            "backend": (parse.get("meta") or {}).get("backend"),
            "has_text_layer": (parse.get("meta") or {}).get("has_text_layer", True),
        },
        "stats": {
            "units": len(units),
            "chars": sum(len(u["source_text"]) for u in units),
            "by_priority": dict(prio),
            "text_fixes": dict(fixes),
        },
        "units": units,
        "glossary": glossary_candidates(units),
    }
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"{len(units)} units, {out['stats']['chars']} chars, "
          f"{len(out['glossary'])} glossary candidates -> {args.out}")
    print("priority:", dict(prio))
    if fixes:
        print("text fixes:", dict(fixes))


if __name__ == "__main__":
    main()
