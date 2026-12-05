#!/usr/bin/env python3
"""Audit a filled translation against the source units.

Hard checks (exit 1):
  * every unit that is not do_not_translate has a non-empty translation;
  * no unknown/duplicated unit ids;
  * protected spans survive: digits, citations, formulas, DOIs, URLs;
  * no placeholder or untranslated-copy text.

Soft checks (reported, exit 0):
  * terminology consistency against the glossary's chosen target terms;
  * target/source length ratio outliers, which usually mean omission or bloat.

--allow-partial turns missing units into a reported gap instead of a failure,
which is how a budget-limited run stays honest.

Usage:
  python translate_check.py --units units.json --translation translation.json \
      --report report.json [--allow-partial]
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter

DIGITS = re.compile(r"\d+(?:[.,]\d+)*")
CITATION = re.compile(r"\[[0-9]+(?:[-,–]\s*[0-9]+)*\]")
FORMULA = re.compile(r"\$[^$]{1,200}\$")
DOI = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b")
URL = re.compile(r"https?://\S+")
PLACEHOLDER = re.compile(r"(TODO|TBD|FIXME|待译|待翻译|XXX+|\?\?\?|\[待补\])", re.I)
CJK = re.compile(r"[\u4e00-\u9fff]")


def norm_digits(text):
    return Counter(re.sub(r"[,\s]", "", d) for d in DIGITS.findall(text))


def spans(text):
    return {
        "citation": Counter(CITATION.findall(text)),
        "formula": Counter(FORMULA.findall(text)),
        "doi": Counter(DOI.findall(text)),
        "url": Counter(URL.findall(text)),
    }


def non_space_len(text):
    return len(re.sub(r"\s", "", text))


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--units", required=True)
    ap.add_argument("--translation", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--allow-partial", action="store_true")
    ap.add_argument("--min-ratio", type=float, default=0.12)
    ap.add_argument("--max-ratio", type=float, default=2.6)
    args = ap.parse_args()

    units_doc = load(args.units)
    units = units_doc["units"]
    tr = load(args.translation)
    translations = tr.get("translations") or {}
    glossary = tr.get("glossary") or units_doc.get("glossary") or []

    by_id = {u["unit_id"]: u for u in units}
    hard, soft = [], []
    missing, extra = [], []

    for uid in translations:
        if uid not in by_id:
            extra.append(uid)
    if extra:
        hard.append({"check": "unknown_unit_id", "units": sorted(extra)[:20],
                     "detail": f"{len(extra)} translated ids are not in units.json"})

    checked = 0
    token_issues, ratio_issues, placeholder_issues, copy_issues = [], [], [], []
    translated_units = []

    for u in units:
        uid = u["unit_id"]
        src = u["source_text"]
        tgt = (translations.get(uid) or "").strip()

        if not tgt:
            if u.get("do_not_translate"):
                continue
            missing.append(uid)
            continue
        checked += 1
        translated_units.append(u)

        if PLACEHOLDER.search(tgt):
            placeholder_issues.append({"unit_id": uid, "page": u["page"],
                                       "match": PLACEHOLDER.search(tgt).group(0)})

        # a long body paragraph returned unchanged means it was never translated
        if (not u.get("do_not_translate") and u["kind"] in ("body", "heading")
                and tgt == src and non_space_len(src) > 40):
            copy_issues.append({"unit_id": uid, "page": u["page"], "chars": len(src)})

        sd, td = norm_digits(src), norm_digits(tgt)
        lost = sd - td
        if lost:
            token_issues.append({"unit_id": uid, "page": u["page"],
                                 "kind": "digits", "lost": sorted(lost)[:10]})
        ss, ts = spans(src), spans(tgt)
        for kind in ("citation", "formula", "doi", "url"):
            gone = ss[kind] - ts[kind]
            if gone:
                token_issues.append({"unit_id": uid, "page": u["page"],
                                     "kind": kind, "lost": sorted(gone)[:10]})

        if u["kind"] in ("body", "heading", "caption"):
            ls, lt = non_space_len(src), non_space_len(tgt)
            if ls >= 30:
                ratio = lt / ls
                if ratio < args.min_ratio or ratio > args.max_ratio:
                    ratio_issues.append({"unit_id": uid, "page": u["page"],
                                         "ratio": round(ratio, 3),
                                         "src_chars": ls, "tgt_chars": lt})

    if missing:
        payload = {"check": "missing_units", "count": len(missing),
                   "units": missing[:30],
                   "detail": "units with no translation; translate them or declare a partial run"}
        (soft if args.allow_partial else hard).append(payload)

    if token_issues:
        hard.append({"check": "protected_span_lost", "count": len(token_issues),
                     "items": token_issues[:25],
                     "detail": "numbers/citations/formulas/DOIs/URLs must survive translation"})
    if placeholder_issues:
        hard.append({"check": "placeholder_text", "count": len(placeholder_issues),
                     "items": placeholder_issues[:25]})
    if copy_issues:
        hard.append({"check": "untranslated_copy", "count": len(copy_issues),
                     "items": copy_issues[:25],
                     "detail": "target equals source for a long body paragraph"})

    # terminology consistency: every unit whose source carries a glossary term
    # should use the agreed target term for it
    term_rows = []
    for g in glossary:
        target = (g.get("target_term") or "").strip()
        src_term = g.get("source_term") or ""
        if not target or not src_term:
            continue
        key = re.escape(src_term)
        pat = re.compile(rf"(?<![A-Za-z]){key}(?![A-Za-z])", re.I)
        hits = [u for u in translated_units if pat.search(u["source_text"])]
        if not hits:
            continue
        ok = [u for u in hits if target in (translations.get(u["unit_id"]) or "")]
        term_rows.append({
            "source_term": src_term, "target_term": target,
            "occurrences": len(hits), "consistent": len(ok),
            "violations": [u["unit_id"] for u in hits if u not in ok][:10],
        })
    bad_terms = [r for r in term_rows if r["consistent"] < r["occurrences"]]
    if bad_terms:
        soft.append({"check": "term_inconsistency", "count": len(bad_terms),
                     "items": bad_terms[:20],
                     "detail": "same source term rendered with a different target term"})
    if ratio_issues:
        soft.append({"check": "length_ratio_outlier", "count": len(ratio_issues),
                     "items": ratio_issues[:20]})

    total_to_translate = sum(1 for u in units if not u.get("do_not_translate"))
    coverage = round(checked / total_to_translate, 4) if total_to_translate else 1.0
    status = "failed" if hard else ("partial" if missing else "ok")

    report = {
        "status": status,
        "coverage": coverage,
        "units_total": len(units),
        "units_to_translate": total_to_translate,
        "units_translated": checked,
        "do_not_translate": len(units) - total_to_translate,
        "glossary_terms": len([g for g in glossary if (g.get("target_term") or "").strip()]),
        "hard_issues": hard,
        "soft_issues": soft,
        "checks_run": [
            "unit_coverage", "protected_spans", "placeholders",
            "untranslated_copy", "term_consistency", "length_ratio",
        ],
    }
    with open(args.report, "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    print(f"status={status} coverage={coverage} translated={checked}/{total_to_translate}")
    for h in hard:
        print(f"HARD {h['check']}: {h.get('count', len(h.get('units', [])))}")
    for s in soft:
        print(f"SOFT {s['check']}: {s.get('count', 0)}")
    print(f"report -> {args.report}")
    return 1 if hard else 0


if __name__ == "__main__":
    raise SystemExit(main())
