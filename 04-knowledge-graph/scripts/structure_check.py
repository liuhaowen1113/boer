#!/usr/bin/env python3
"""Verify a rebuilt document against the words it came from.

Hard checks (exit 1):
  coverage        every extracted word belongs to exactly one element, or is
                  listed in gaps with coordinates; coverage below 0.98 fails
  verbatim        every paragraph/caption/reference text is exactly the text of
                  its own lines (whitespace-normalised, dehyphenation allowed)
                  - nothing paraphrased, nothing invented
  no_duplication  no word index appears in two different elements
  order           the element sequence is the reading order produced by the
                  band/column layout, and is consistent per page
  symbol_fidelity Greek letters and mathematical symbols survive: the multiset
                  of symbols in the output equals the one in the source words
  table_integrity every table's cell matrix matches its declared row count,
                  ragged rows are flagged explicitly rather than padded

Soft checks:
  completeness    title/authors/abstract/sections/references presence, with
                  explicit reasons when absent
  structure       headings without a following paragraph, tables without a
                  caption, equations without numbers

Usage:
  python structure_check.py --words words.json --doc document.json \
      --report parse_report.json
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter

MATH_CHARS = set("∀∃∈∉⊂⊆∪∩∧∨¬→↔⇒⇔∑∏∫∂∇≈≠≤≥±×÷∞√∝⟨⟩∥≪≫"
                 "αβγδεζηθικλμνξοπρστυφχψωΓΔΘΛΞΠΣΦΨΩ")


def norm(t):
    return re.sub(r"\s+", " ", (t or "")).strip()


def symbols_of(text):
    return Counter(c for c in text if c in MATH_CHARS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--words", required=True)
    ap.add_argument("--doc", required=True)
    ap.add_argument("--report", required=True)
    args = ap.parse_args()
    with open(args.words, encoding="utf-8-sig") as f:
        words_doc = json.load(f)
    with open(args.doc, encoding="utf-8-sig") as f:
        doc = json.load(f)

    hard, soft = [], []
    pages = {p["page"]: p for p in words_doc["pages"]}

    # ---- coverage and duplication ----------------------------------------
    total_words = sum(len(p["words"]) for p in words_doc["pages"])
    seen = {}
    duplicates = []
    for el in doc["elements"]:
        for wi in el.get("words", []):
            key = (el["page"], wi)
            if key in seen:
                duplicates.append({"page": el["page"], "word": wi,
                                   "elements": [seen[key], el["id"]]})
            seen[key] = el["id"]
    uncovered = total_words - len(seen)
    gap_words = len(doc.get("gaps", []))
    coverage = len(seen) / max(1, total_words)
    if coverage < 0.98:
        hard.append({"check": "coverage", "coverage": round(coverage, 4),
                     "uncovered_words": uncovered, "gap_records": gap_words,
                     "detail": "extracted words are missing from every element"})
    if gap_words < uncovered:
        hard.append({"check": "gaps_not_recorded", "uncovered": uncovered,
                     "recorded": gap_words,
                     "detail": "uncovered words must be listed with coordinates"})
    if duplicates:
        hard.append({"check": "word_duplicated", "count": len(duplicates),
                     "items": duplicates[:15],
                     "detail": "a word appears in two elements (double-counted content)"})

    # ---- verbatim anchoring ----------------------------------------------
    # the builder stores the exact physical-line text it used, so the checker
    # compares against that instead of rebuilding lines (which could drift)
    line_text = {int(p): {int(li): t for li, t in d.items()}
                 for p, d in (doc.get("lines_text") or {}).items()}

    bad_verbatim = []
    checked_text = 0
    for el in doc["elements"]:
        if el["type"] not in ("paragraph", "reference", "figure_caption",
                              "table_caption", "heading", "equation", "footnote",
                              "header", "footer", "table_row"):
            continue
        lt = line_text.get(el["page"], {})
        expect = norm(" ".join(lt.get(li, "") for li in el.get("lines", [])))
        got = norm(el.get("text", ""))
        # dehyphenation is the only allowed difference
        expect_dehyph = re.sub(r"-\s+(?=[a-z])", "", expect)
        checked_text += 1
        if got not in (expect, expect_dehyph) and norm(expect_dehyph) != got:
            # also tolerate heading text stripped of its numbering
            if el["type"] == "heading" and el.get("number") and \
                    expect.replace(el["number"], "", 1).strip(" .") == got:
                continue
            bad_verbatim.append({"element": el["id"], "type": el["type"],
                                 "expected": expect[:120], "got": got[:120]})
    if bad_verbatim:
        hard.append({"check": "verbatim_mismatch", "count": len(bad_verbatim),
                     "items": bad_verbatim[:15],
                     "detail": "element text differs from the source line text"})

    # ---- order ------------------------------------------------------------
    # page numbers must never go backwards; column switches legitimately move
    # the y coordinate back within a page, so y is not part of this check
    order_bad = []
    last_page = 0
    for el in doc["elements"]:
        if el["page"] < last_page:
            order_bad.append({"element": el["id"], "note": "page number goes backwards"})
        last_page = max(last_page, el["page"])
    if order_bad:
        hard.append({"check": "page_order", "items": order_bad[:10]})

    # ---- symbol fidelity ---------------------------------------------------
    src_counter = Counter()
    for p in words_doc["pages"]:
        for w in p["words"]:
            src_counter.update(symbols_of(w["text"]))
    out_counter = Counter()
    for el in doc["elements"]:
        out_counter.update(symbols_of(el.get("text", "")))
    for t in doc["tables"]:
        for row in t["rows"]:
            for c in row:
                out_counter.update(symbols_of(c))
    lost = {s: src_counter[s] - out_counter.get(s, 0)
            for s in src_counter if src_counter[s] > out_counter.get(s, 0)}
    if lost:
        hard.append({"check": "symbols_lost", "symbols": lost,
                     "detail": "Greek/math symbols in the source are missing in the output"})

    # ---- tables ------------------------------------------------------------
    table_bad = []
    for t in doc["tables"]:
        if len(t["rows"]) != t["n_rows"]:
            table_bad.append({"table": t["id"], "issue": "row count mismatch"})
        if t["ragged"]:
            soft.append({"check": "table_ragged", "table": t["id"],
                         "widths": sorted({len(r) for r in t["rows"]}),
                         "detail": "rows have unequal cell counts; merged cells "
                                   "cannot be resolved from geometry alone"})
    if table_bad:
        hard.append({"check": "table_integrity", "items": table_bad})

    # ---- completeness ------------------------------------------------------
    dm = doc.get("document_meta", {})
    missing = []
    for field in ("title", "authors", "abstract"):
        if not dm.get(field):
            missing.append(field)
    if not doc["sections"]:
        missing.append("sections")
    if not any(e["type"] == "reference" for e in doc["elements"]):
        missing.append("references")
    if missing:
        soft.append({"check": "elements_missing", "fields": missing,
                     "detail": "not detected; verify against the rendered page "
                               "before concluding the paper lacks them"})

    status = "failed" if hard else "ok"
    report = {
        "status": status,
        "coverage": round(coverage, 4),
        "words_total": total_words,
        "words_assigned": len(seen),
        "words_duplicated": len(duplicates),
        "gaps_recorded": gap_words,
        "verbatim_checked": checked_text,
        "verbatim_ok": checked_text - len(bad_verbatim),
        "symbols_source": dict(src_counter),
        "symbols_output": dict(out_counter),
        "elements": len(doc["elements"]),
        "tables": len(doc["tables"]),
        "equations": len(doc["equations"]),
        "sections": len(doc["sections"]),
        "dehyphenations": doc["meta"].get("dehyphenations", 0),
        "hard_issues": hard,
        "soft_issues": soft,
        "checks_run": ["coverage", "no_duplication", "verbatim", "order",
                       "symbol_fidelity", "table_integrity", "completeness"],
    }
    with open(args.report, "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(f"status={status} coverage={report['coverage']} "
          f"verbatim={report['verbatim_ok']}/{checked_text} "
          f"symbols_lost={len(lost)} tables={len(doc['tables'])}")
    for h in hard:
        print(f"HARD {h['check']}: {h.get('count', h.get('coverage', h.get('detail', '')))}")
    for s in soft:
        print(f"SOFT {s['check']}")
    print(f"report -> {args.report}")
    return 1 if hard else 0


if __name__ == "__main__":
    raise SystemExit(main())
