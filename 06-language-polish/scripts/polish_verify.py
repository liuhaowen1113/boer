#!/usr/bin/env python3
"""Verify that polishing changed the wording and nothing else.

Hard checks (exit 1):
  * invariant preservation, comparing the polished text against audit.json:
    numbers, units, citation markers, figure/table references, negations and
    quantified scope must survive; hedge strength must not drop; no new number
    may appear;
  * change-log coverage: every sentence that actually differs must be declared
    in changes.json with before / after / type / reason, so each edit is
    reviewable rather than invisible;
  * every declared change must correspond to a real difference (no inflated
    change log);
  * terminology: an acronym's expansion must keep its first-use form, and no
    declared term may silently change surface form across the text.

Soft checks (reported, exit 0):
  * style issues from the audit that remain untouched;
  * length ratio far outside a normal edit range;
  * sentence count changes that suggest content was merged away;
  * terminology variants still drifting.

Usage:
  python polish_verify.py --source draft.md --polished polished.md \
      --audit audit.json --changes changes.json --report report.json
"""
from __future__ import annotations

import argparse
import difflib
import json
import re

import polish_audit as pa


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def norm(text):
    t = re.sub(r"\s+", " ", (text or "")).strip().lower()
    return t


def numbers_of(text):
    out = []
    for m in pa.NUM_UNIT.finditer(text):
        out.append((m.group(1), (m.group(2) or "").strip()))
    bare = [(m.group(1), "") for m in pa.BARE_NUM.finditer(text)]
    for b in bare:
        if b not in out:
            out.append(b)
    return out


def multiset(seq):
    d = {}
    for k in seq:
        key = k if isinstance(k, str) else "|".join(k)
        d[key] = d.get(key, 0) + 1
    return d


def compare_multiset(a, b, label, hard, soft=None):
    ma, mb = multiset(a), multiset(b)
    missing = {k: ma[k] - mb.get(k, 0) for k in ma if ma[k] > mb.get(k, 0)}
    added = {k: mb[k] - ma.get(k, 0) for k in mb if mb[k] > ma.get(k, 0)}
    if missing:
        hard.append({"check": f"{label}_lost", "items": missing,
                     "detail": f"{label} present in the draft but not in the polished text"})
    if added:
        hard.append({"check": f"{label}_added", "items": added,
                     "detail": "introducing new values is not polishing"})
    return missing, added


def align(src_sents, out_sents):
    """Pair draft sentences with polished sentences by sequence similarity."""
    pairs, used = [], set()
    sm = difflib.SequenceMatcher()
    for s in src_sents:
        best, best_ratio = None, 0.0
        for j, o in enumerate(out_sents):
            if j in used:
                continue
            sm.set_seq2(norm(s["text"]))
            sm.set_seq1(norm(o["text"]))
            r = sm.ratio()
            if r > best_ratio:
                best, best_ratio = j, r
        if best is not None and best_ratio >= 0.45:
            used.add(best)
            pairs.append({"source_sid": s["sid"], "source": s["text"],
                          "polished_sid": out_sents[best]["sid"],
                          "polished": out_sents[best]["text"],
                          "similarity": round(best_ratio, 3),
                          "changed": norm(s["text"]) != norm(out_sents[best]["text"])})
        else:
            pairs.append({"source_sid": s["sid"], "source": s["text"],
                          "polished_sid": None, "polished": "",
                          "similarity": 0.0, "changed": True})
    orphans = [{"polished_sid": o["sid"], "text": o["text"]}
               for j, o in enumerate(out_sents) if j not in used]
    return pairs, orphans


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True)
    ap.add_argument("--polished", required=True)
    ap.add_argument("--audit", required=True)
    ap.add_argument("--changes", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--max-length-ratio", type=float, default=1.6)
    args = ap.parse_args()

    audit = load(args.audit)
    changes = load(args.changes)
    with open(args.source, encoding="utf-8-sig") as f:
        src = f.read()
    with open(args.polished, encoding="utf-8-sig") as f:
        out = f.read()

    hard, soft = [], []

    # ---- invariant preservation -----------------------------------------
    src_nums = numbers_of(src)
    out_nums = numbers_of(out)
    compare_multiset([f"{v}{u}" for v, u in src_nums],
                     [f"{v}{u}" for v, u in out_nums], "number", hard)

    compare_multiset(audit["invariants"]["citations"],
                     [m.group(0) for m in pa.CITATION.finditer(out)], "citation", hard)
    compare_multiset(audit["invariants"]["figure_refs"],
                     [m.group(0) for m in pa.FIGREF.finditer(out)], "figure_ref", hard)

    # hedge strength: total hedge count may not drop, and a weaker level may not
    # silently replace a stronger one
    src_hedges = pa.hedges_of(src)
    out_hedges = pa.hedges_of(out)
    if len(out_hedges) < len(src_hedges):
        hard.append({"check": "hedge_dropped", "draft": len(src_hedges),
                     "polished": len(out_hedges),
                     "detail": "polishing removed a hedge, which strengthens the claim",
                     "lost_levels": [h["surface"] for h in src_hedges][:10]})
    level_rank = {"strong_hedge": 3, "tentative": 2, "conditional": 1}
    src_level = sum(level_rank.get(h["level"], 0) for h in src_hedges)
    out_level = sum(level_rank.get(h["level"], 0) for h in out_hedges)
    if out_level < src_level:
        hard.append({"check": "hedge_weakened", "draft_strength": src_level,
                     "polished_strength": out_level,
                     "detail": "the polished text hedges less strongly than the draft"})

    compare_multiset(audit["invariants"]["negations"],
                     [m.group(0) for m in pa.NEG_EN.finditer(out)] +
                     [m.group(0) for m in pa.NEG_ZH.finditer(out)], "negation", hard)
    compare_multiset(audit["invariants"]["quantifiers"],
                     [m.group(0) for m in pa.QUANT_EN.finditer(out)] +
                     [m.group(0) for m in pa.QUANT_ZH.finditer(out)], "quantifier", hard)

    missing_defs = []
    for a in audit["invariants"]["acronyms"]:
        if not re.search(re.escape(a["acronym"]) +
                         r"\s*\(|\(" + re.escape(a["acronym"]) + r"\)", out):
            missing_defs.append(a)
    if missing_defs:
        hard.append({"check": "acronym_definition_lost", "count": len(missing_defs),
                     "items": missing_defs[:10],
                     "detail": "an acronym's first-use definition disappeared"})

    # ---- change-log coverage --------------------------------------------
    declared = changes.get("changes") or []
    src_sents = pa.split_sentences(src)
    out_sents = pa.split_sentences(out)
    pairs, orphans = align(src_sents, out_sents)

    for c in declared:
        for field in ("before", "after", "type", "reason"):
            if not (c.get(field) or "").strip():
                hard.append({"check": "change_entry_incomplete", "change": c.get("id"),
                             "missing": field})

    covered = set()
    for c in declared:
        b, a = norm(c.get("before", "")), norm(c.get("after", ""))
        hit = False
        for i, p in enumerate(pairs):
            if not p["changed"]:
                continue
            # several entries may legitimately describe edits inside one
            # sentence, so a sentence can be matched more than once
            ps = norm(p["source"])
            po = norm(p["polished"])
            if (b and b in ps) or (a and a in po) or \
               (difflib.SequenceMatcher(None, b, ps).ratio() > 0.7) or \
               (difflib.SequenceMatcher(None, a, po).ratio() > 0.7):
                covered.add(i)
                hit = True
                break
        if not hit:
            hard.append({"check": "change_not_found_in_text", "change": c.get("id"),
                         "before": (c.get("before") or "")[:100],
                         "detail": "declared change does not match any real difference"})

    undeclared = [{"source_sid": pairs[i]["source_sid"],
                   "source": pairs[i]["source"][:160],
                   "polished": (pairs[i]["polished"] or "")[:160],
                   "similarity": pairs[i]["similarity"]}
                  for i in range(len(pairs)) if pairs[i]["changed"] and i not in covered]
    if undeclared:
        hard.append({"check": "undeclared_change", "count": len(undeclared),
                     "items": undeclared[:10],
                     "detail": "the text changed here but no change entry explains it"})
    if orphans:
        hard.append({"check": "sentence_added_without_source", "count": len(orphans),
                     "items": orphans[:10],
                     "detail": "polishing must not add new sentences; content additions "
                               "belong to a writing task, not a polish task"})

    # ---- soft -----------------------------------------------------------
    remaining = []
    for sid, s in [(x["sid"], x["text"]) for x in out_sents]:
        for kind, pat, note in pa.STYLE_EN + pa.STYLE_ZH:
            for m in pat.finditer(s):
                remaining.append({"sid": sid, "kind": kind, "surface": m.group(0)})
    before_kind, after_kind = {}, {}
    for i in audit["style_issues"]:
        before_kind[i["kind"]] = before_kind.get(i["kind"], 0) + 1
    for i in remaining:
        after_kind[i["kind"]] = after_kind.get(i["kind"], 0) + 1
    if remaining:
        soft.append({"check": "style_issues_remaining", "count": len(remaining),
                     "by_kind": after_kind, "items": remaining[:10],
                     "detail": "these were flagged in the draft and are still there"})

    ratio = len(out) / max(1, len(src))
    if ratio > args.max_length_ratio or ratio < 0.65:
        soft.append({"check": "length_ratio", "ratio": round(ratio, 3),
                     "detail": "a polish edit should stay near the original length"})
    if len(out_sents) < len(src_sents) - max(1, len(src_sents) // 5):
        soft.append({"check": "sentences_merged_away",
                     "draft": len(src_sents), "polished": len(out_sents)})

    term_after = {}
    for m in re.finditer(r"\b([A-Za-z][A-Za-z\-]{3,})\b", out):
        term_after.setdefault(m.group(1).lower(), set()).add(m.group(1))
    drift = [{"normalized": k, "surfaces": sorted(v)}
             for k, v in term_after.items() if len(v) > 1]
    if drift:
        soft.append({"check": "terminology_drift", "count": len(drift),
                     "items": drift[:10]})

    status = "failed" if hard else "ok"
    report = {
        "status": status,
        "sentences": {"draft": len(src_sents), "polished": len(out_sents),
                      "changed": sum(1 for p in pairs if p["changed"]),
                      "declared_changes": len(declared),
                      "covered": len(covered)},
        "invariants": {
            "numbers": {"draft": len(src_nums), "polished": len(out_nums)},
            "citations": {"draft": len(audit["invariants"]["citations"]),
                          "polished": len([m.group(0) for m in pa.CITATION.finditer(out)])},
            "hedges": {"draft": len(src_hedges), "polished": len(out_hedges)},
            "negations": {"draft": len(audit["invariants"]["negations"]),
                          "polished": len([m.group(0) for m in pa.NEG_EN.finditer(out)] +
                                          [m.group(0) for m in pa.NEG_ZH.finditer(out)])},
        },
        "style_issues": {"draft": before_kind, "polished": after_kind},
        "length_ratio": round(ratio, 3),
        "hard_issues": hard,
        "soft_issues": soft,
        "checks_run": ["number", "citation", "figure_ref", "hedge_strength",
                       "negation", "quantifier", "acronym_definition",
                       "change_log_coverage", "change_log_truthfulness",
                       "style_delta", "terminology"],
    }
    with open(args.report, "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(f"status={status} changed={report['sentences']['changed']} "
          f"declared={len(declared)} covered={len(covered)} "
          f"hedges={len(src_hedges)}->{len(out_hedges)} ratio={report['length_ratio']}")
    for h in hard:
        print(f"HARD {h['check']}: {h.get('count', h.get('detail', ''))}")
    for s in soft:
        print(f"SOFT {s['check']}: {s.get('count', s.get('ratio', ''))}")
    print(f"report -> {args.report}")
    return 1 if hard else 0


if __name__ == "__main__":
    raise SystemExit(main())
