#!/usr/bin/env python3
"""Parse a manuscript and its bibliography into comparable records.

Manuscript side: every citation marker is located down to the sentence it sits
in, because "挂得对" is a question about which claim the marker supports, not
just whether a key exists somewhere in the text.

Bibliography side: BibTeX files and plain reference lists are both accepted;
each entry becomes a record with a normalized set of fields.

Usage:
  python cite_parse.py --manuscript draft.md --bib refs.bib --out cite_parsed.json
  python cite_parse.py --manuscript draft.md --reflist refs.txt --out cite_parsed.json
"""
from __future__ import annotations

import argparse
import json
import re

SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\u4e00-\u9fff])|(?<=[。！？])")

# ---- in-text citation forms ----------------------------------------------
CITE_FORMS = [
    ("latex", re.compile(r"\\cite[a-zA-Z]*\{([^}]+)\}")),
    ("pandoc", re.compile(r"\[@([^\]]+)\]")),
    ("numeric", re.compile(r"\[\s*(\d+(?:\s*[-–,]\s*\d+)*)\s*\]")),
    ("author_year", re.compile(r"\(([A-Z][A-Za-z\-]+(?:\s+et\s+al\.?)?),?\s*(\d{4})[a-z]?\)")),
]

# ---- BibTeX ---------------------------------------------------------------
BIB_ENTRY = re.compile(r"@(\w+)\s*\{\s*([^,\s]+)\s*,", re.I)
BIB_FIELD = re.compile(r"(\w+)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|\"[^\"]*\"|[^,\n]+)\s*,?", re.S)

REQUIRED = {
    "article": ["author", "title", "year", "journal"],
    "inproceedings": ["author", "title", "year", "booktitle"],
    "conference": ["author", "title", "year", "booktitle"],
    "book": ["author", "title", "year", "publisher"],
    "phdthesis": ["author", "title", "year", "school"],
    "mastersthesis": ["author", "title", "year", "school"],
    "techreport": ["author", "title", "year", "institution"],
    "misc": ["author", "title", "year"],
}


def clean(value):
    v = value.strip()
    if v.startswith("{") and v.endswith("}"):
        v = v[1:-1]
    if v.startswith('"') and v.endswith('"'):
        v = v[1:-1]
    v = re.sub(r"[{}]", "", v)
    return re.sub(r"\s+", " ", v).strip()


def parse_bib(text):
    entries = []
    for m in BIB_ENTRY.finditer(text):
        etype, key = m.group(1).lower(), m.group(2).strip()
        start = m.end()
        depth, pos = 1, start
        while pos < len(text) and depth > 0:
            if text[pos] == "{":
                depth += 1
            elif text[pos] == "}":
                depth -= 1
            pos += 1
        body = text[start:pos - 1]
        fields = {}
        for f in BIB_FIELD.finditer(body):
            fields[f.group(1).lower()] = clean(f.group(2))
        # nested braces in author lists can hide fields; fall back to a looser pass
        if len(fields) <= 1:
            for f in re.finditer(r"(\w+)\s*=\s*\{(.*?)\}\s*,?\s*\n", body, re.S):
                fields[f.group(1).lower()] = clean(f.group(2))
        entries.append({"key": key, "type": etype, "fields": fields})
    return entries


def parse_reflist(text):
    """Plain reference list: '[1] ...' or 'Author, A. (2020). Title.' lines."""
    entries = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        m = re.match(r"^\[(\d+)\]\s*(.+)$", s)
        if m:
            entries.append({"key": f"n{m.group(1)}", "type": "unknown",
                            "fields": {"raw": m.group(2)}, "number": int(m.group(1))})
            continue
        if re.match(r"^[A-Z][A-Za-z\-']+,?\s+[A-Z]\.", s) or re.search(r"\(\d{4}[a-z]?\)", s):
            year = re.search(r"\((\d{4})[a-z]?\)", s)
            entries.append({"key": f"r{len(entries)+1}", "type": "unknown",
                            "fields": {"raw": s, "year": year.group(1) if year else ""}})
    return entries


def citation_spans(text):
    """Every citation marker with the sentence it sits in."""
    sents = []
    offset = 0
    for line in text.split("\n"):
        if line.strip():
            local = 0
            for chunk in SENT_SPLIT.split(line):
                piece = chunk.strip()
                if not piece:
                    continue
                pos = line.find(piece, local)
                if pos < 0:
                    pos = local
                start = offset + pos
                sents.append({"sid": f"s{len(sents)+1}", "start": start,
                              "end": start + len(piece), "text": piece})
                local = pos + len(piece)
        offset += len(line) + 1
    spans = []
    for form, pat in CITE_FORMS:
        for m in pat.finditer(text):
            sid = None
            for i, s in enumerate(sents):
                if s["start"] <= m.start() < s["end"]:
                    sid = f"s{i+1}"
                    break
            keys = []
            if form == "latex":
                keys = [k.strip() for k in m.group(1).split(",") if k.strip()]
            elif form == "pandoc":
                keys = [k.strip().lstrip("@").split(";")[0] for k in m.group(1).split(";")]
            elif form == "numeric":
                raw = m.group(1)
                for part in re.split(r",", raw):
                    part = part.strip()
                    rng = re.match(r"^(\d+)\s*[-–]\s*(\d+)$", part)
                    if rng:
                        keys.extend(str(i) for i in range(int(rng.group(1)),
                                                         int(rng.group(2)) + 1))
                    elif part.isdigit():
                        keys.append(part)
            else:
                keys = [f"{m.group(1)}|{m.group(2)}"]
            spans.append({"form": form, "surface": m.group(0), "keys": keys,
                          "sid": sid, "char": m.start(),
                          "sentence": next((s["text"] for s in sents
                                            if s["start"] <= m.start() < s["end"]), "")})
    spans.sort(key=lambda x: x["char"])
    return spans, sents


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manuscript", required=True)
    ap.add_argument("--bib", default=None)
    ap.add_argument("--reflist", default=None)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    with open(args.manuscript, encoding="utf-8-sig") as f:
        manuscript = f.read()
    spans, sents = citation_spans(manuscript)

    entries = []
    source = None
    if args.bib:
        with open(args.bib, encoding="utf-8-sig") as f:
            entries = parse_bib(f.read())
        source = "bibtex"
    elif args.reflist:
        with open(args.reflist, encoding="utf-8-sig") as f:
            entries = parse_reflist(f.read())
        source = "reflist"

    doc = {
        "manuscript": {"chars": len(manuscript), "sentences": len(sents)},
        "sentences": sents,
        "citations": spans,
        "bibliography": {"source": source, "entries": entries},
        "required_fields": REQUIRED,
    }
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    print(f"{len(spans)} citation markers, {len(entries)} bibliography entries -> {args.out}")


if __name__ == "__main__":
    main()
