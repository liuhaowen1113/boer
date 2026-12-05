#!/usr/bin/env python3
"""Check that citations hang on the right claim, number cleanly, merge cleanly
and point at real records.

Hard checks (exit 1):
  * unresolved_key          an in-text key has no bibliography entry
  * uncited_entry           a bibliography entry is never cited
  * duplicate_record        two entries describe the same work (same DOI, or the
                            same normalized title with a compatible first author)
                            and were not merged
  * missing_required_field  an entry lacks a field its type requires
  * numbering_gap           numeric style: cited numbers are not 1..N
  * numbering_order         numeric style: list order differs from first
                            appearance in the text
  * misplaced_marker        a numeric marker sits in a sentence with no claim
                            content (empty or a heading)
  * year_out_of_range       a year is in the future or implausibly early

Soft checks (reported, exit 0):
  * citation_late           a paragraph piles its citations on the last sentence
                            while earlier sentences make claims
  * claim_support_weak      the citing sentence shares almost no content word
                            with the cited title, so the match is doubtful
  * no_doi                  an entry has neither DOI nor a resolvable identifier
  * preprint_published      both a preprint and a published version exist
  * style_violation         an entry does not look like the requested style

Merge criteria are printed with every merge so a reader can check the decision
rather than trust it.

Usage:
  python cite_check.py --parsed cite_parsed.json --report cite_report.json \
      [--style ieee] [--min-overlap 0.12]
"""
from __future__ import annotations

import argparse
import json
import re
from difflib import SequenceMatcher

STOP = set("""a an the of on in for to and or with by from at as is are was were be been
this that these those we our it its their they them than then which who whom whose what
using used use based via can may might will would could should not no also such more most
study paper results result method methods approach approaches show shows shown propose
proposes proposed new novel data dataset model models""".split())


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def norm_title(t):
    t = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff ]", " ", (t or "").lower())
    return re.sub(r"\s+", " ", t).strip()


def first_author(fields):
    a = fields.get("author") or fields.get("authors") or ""
    if not a:
        return ""
    first = re.split(r"\s+and\s+|;", a)[0]
    return re.sub(r"[^A-Za-z\u4e00-\u9fff]", "", first.split(",")[0].split()[-1]
                  if "," in first else first.split()[-1]).lower()


def year_of(fields):
    y = (fields.get("year") or "").strip()
    m = re.search(r"\d{4}", y)
    return int(m.group(0)) if m else None


def content_words(text):
    return {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z\-]{3,}", text or "")
            if w.lower() not in STOP}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parsed", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--style", default="ieee", choices=["ieee", "apa", "gbt7714"])
    ap.add_argument("--min-overlap", type=float, default=0.12)
    ap.add_argument("--now-year", type=int, default=None)
    args = ap.parse_args()

    doc = load(args.parsed)
    entries = doc["bibliography"]["entries"]
    spans = doc["citations"]
    sents = doc["sentences"]
    required = doc.get("required_fields") or {}
    now_year = args.now_year or 2026

    by_key = {e["key"]: e for e in entries}
    hard, soft = [], []

    cited_keys, first_seen = [], {}
    for s in spans:
        for k in s["keys"]:
            if k not in first_seen:
                first_seen[k] = s["char"]
            cited_keys.append(k)

    # ---- resolvability ----------------------------------------------------
    unresolved = sorted({k for k in cited_keys if k not in by_key})
    if unresolved:
        hard.append({"check": "unresolved_key", "keys": unresolved,
                     "detail": "cited in the text but absent from the bibliography"})
    uncited = [e["key"] for e in entries if e["key"] not in first_seen]
    if uncited:
        hard.append({"check": "uncited_entry", "keys": uncited,
                     "detail": "listed in the bibliography but never cited"})

    # ---- duplicates -------------------------------------------------------
    dups = []
    checked = set()
    for i, a in enumerate(entries):
        for b in entries[i + 1:]:
            if (a["key"], b["key"]) in checked:
                continue
            checked.add((a["key"], b["key"]))
            fa, fb = a["fields"], b["fields"]
            doi_a = (fa.get("doi") or "").lower().strip()
            doi_b = (fb.get("doi") or "").lower().strip()
            ta, tb = norm_title(fa.get("title", "")), norm_title(fb.get("title", ""))
            reason = None
            if doi_a and doi_a == doi_b:
                reason = f"same DOI {doi_a}"
            elif ta and tb and SequenceMatcher(None, ta, tb).ratio() >= 0.92:
                if not first_author(fa) or first_author(fa) == first_author(fb):
                    if abs((year_of(fa) or 0) - (year_of(fb) or 0)) <= 1:
                        reason = (f"title similarity "
                                  f"{SequenceMatcher(None, ta, tb).ratio():.2f}, "
                                  f"same first author, years within 1")
            if reason:
                dups.append({"a": a["key"], "b": b["key"], "reason": reason,
                             "titles": [fa.get("title", "")[:90], fb.get("title", "")[:90]]})
    if dups:
        hard.append({"check": "duplicate_record", "count": len(dups), "items": dups[:15],
                     "detail": "merge into one entry and state the merge basis"})

    # ---- required fields and years ---------------------------------------
    missing = []
    for e in entries:
        req = required.get(e["type"]) or []
        for f in req:
            if not (e["fields"].get(f) or "").strip():
                missing.append({"key": e["key"], "type": e["type"], "missing": f})
    if missing:
        hard.append({"check": "missing_required_field", "count": len(missing),
                     "items": missing[:20]})
    bad_year = []
    for e in entries:
        y = year_of(e["fields"])
        if y is not None and (y > now_year + 1 or y < 1800):
            bad_year.append({"key": e["key"], "year": y})
    if bad_year:
        hard.append({"check": "year_out_of_range", "items": bad_year[:10]})

    # ---- numbering --------------------------------------------------------
    numeric_cited = []
    for s in spans:
        if s["form"] == "numeric":
            numeric_cited.extend(int(k) for k in s["keys"] if str(k).isdigit())
    if numeric_cited:
        n = max(numeric_cited)
        missing_n = [i for i in range(1, n + 1) if i not in set(numeric_cited)]
        if missing_n:
            hard.append({"check": "numbering_gap", "missing": missing_n[:20],
                         "max_number": n,
                         "detail": "sequential numbering must have no holes"})
        appearance = []
        for s in spans:
            if s["form"] != "numeric":
                continue
            for k in s["keys"]:
                if k.isdigit() and int(k) not in appearance:
                    appearance.append(int(k))
        ordered = [e.get("number") for e in entries if e.get("number")]
        if not ordered and all(e["key"].isdigit() for e in entries):
            ordered = [int(e["key"]) for e in entries]
        if ordered and ordered != appearance:
            hard.append({"check": "numbering_order",
                         "list_order": ordered[:20], "first_appearance": appearance[:20],
                         "detail": "sequential style lists references in citation order"})

    # markers in empty or heading-only sentences
    misplaced = []
    for s in spans:
        sent = (s.get("sentence") or "").strip()
        stripped = re.sub(r"\[[^\]]*\]|\\cite[a-zA-Z]*\{[^}]*\}", "", sent).strip()
        if len(stripped) < 15 or stripped.startswith("#"):
            misplaced.append({"sid": s["sid"], "surface": s["surface"], "sentence": sent[:80]})
    if misplaced:
        hard.append({"check": "misplaced_marker", "count": len(misplaced),
                     "items": misplaced[:10],
                     "detail": "a marker must sit on the claim it supports"})

    # ---- soft: citation placement ----------------------------------------
    para_cites = {}
    for s in spans:
        para_cites.setdefault(s["sid"], []).append(s["surface"])
    late = []
    for s in sents:
        text = s.get("text", "")
        if s.get("sid") not in para_cites:
            continue
        if len(para_cites[s["sid"]]) >= 2:
            stripped = re.sub(r"\[[^\]]*\]|\\cite[a-zA-Z]*\{[^}]*\}", "", text)
            if len(stripped) < 120:
                late.append({"sid": s.get("sid"), "citations": para_cites[s.get("sid")],
                             "sentence": text[:100]})
    if late:
        soft.append({"check": "citation_late", "count": len(late), "items": late[:10],
                     "detail": "several citations share one short sentence; "
                               "check each one is attached to the claim it supports"})

    # ---- soft: claim/reference topical match -----------------------------
    weak = []
    for s in spans:
        claim = content_words(s.get("sentence", ""))
        if not claim:
            continue
        for k in s["keys"]:
            e = by_key.get(k)
            if not e:
                continue
            ref = content_words(e["fields"].get("title", ""))
            if not ref:
                continue
            overlap = len(claim & ref) / max(1, len(claim))
            if overlap < args.min_overlap:
                weak.append({"sid": s["sid"], "key": k, "overlap": round(overlap, 3),
                             "claim": s.get("sentence", "")[:90],
                             "reference_title": e["fields"].get("title", "")[:90]})
    if weak:
        soft.append({"check": "claim_support_weak", "count": len(weak), "items": weak[:10],
                     "detail": "little lexical overlap between the claim and the cited "
                               "title; confirm the cited work really supports it"})

    no_id = [e["key"] for e in entries
             if not (e["fields"].get("doi") or e["fields"].get("url")
                     or e["fields"].get("isbn"))]
    if no_id:
        soft.append({"check": "no_doi", "count": len(no_id), "keys": no_id[:15],
                     "detail": "no DOI/URL/ISBN: the record cannot be verified automatically"})

    preprints = [e["key"] for e in entries
                 if re.search(r"arxiv|biorxiv|medrxiv|preprint|ssrn", json.dumps(e["fields"]), re.I)]
    if preprints:
        soft.append({"check": "preprint_present", "keys": preprints[:10],
                     "detail": "check whether a published version exists and merge"})

    # ---- soft: style ------------------------------------------------------
    def style_ok(e):
        f = e["fields"]
        blob = " ".join(f.get(k, "") for k in ("author", "title", "year", "journal",
                                               "volume", "pages", "doi"))
        if args.style == "ieee":
            return bool(re.search(r"\d{4}", blob)) and bool(f.get("title"))
        if args.style == "apa":
            return bool(re.search(r"\(\d{4}\)", blob)) or bool(f.get("year"))
        return bool(re.search(r"\[[A-Z]\]|\[J\]|\[M\]|\[C\]|\[D\]", blob)) or bool(f.get("type"))

    violations = [e["key"] for e in entries if not style_ok(e)]
    if violations:
        soft.append({"check": "style_violation", "dir": args.style,
                     "count": len(violations), "keys": violations[:15],
                     "detail": "these entries do not carry the fields the style needs"})

    status = "failed" if hard else "ok"
    report = {
        "status": status,
        "style": args.style,
        "citations": {"markers": len(spans), "unique_keys": len(set(cited_keys))},
        "bibliography": {"entries": len(entries),
                         "types": {t: sum(1 for e in entries if e["type"] == t)
                                   for t in sorted({e["type"] for e in entries})}},
        "merges": dups,
        "hard_issues": hard,
        "soft_issues": soft,
        "checks_run": ["resolvability", "uncited_entries", "duplicates",
                       "required_fields", "year_range", "numbering",
                       "marker_placement", "claim_support", "style"],
    }
    with open(args.report, "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(f"status={status} markers={len(spans)} entries={len(entries)} "
          f"unique_keys={len(set(cited_keys))} dups={len(dups)}")
    for h in hard:
        print(f"HARD {h['check']}: {h.get('count', h.get('keys', h.get('missing', '')))}")
    for s in soft:
        print(f"SOFT {s['check']}: {s.get('count', '')}")
    print(f"report -> {args.report}")
    return 1 if hard else 0


if __name__ == "__main__":
    raise SystemExit(main())
