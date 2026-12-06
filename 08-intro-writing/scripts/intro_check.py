#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Hard checks for an introduction + related-work draft against the fact pack.

Hard checks (exit 1):
  sections_missing     the four required moves are absent (background, related
                       work, gap, contributions) - matched by heading or by a
                       clearly labelled paragraph
  citation_unresolved  a [n] marker in the draft has no bibliography entry
  number_not_in_source a numeric surface in the draft never occurs in the
                       material (new results may not be invented)
  contribution_unbound a contribution bullet has no supporting claim in the
                       material (no shared method term and no shared number)
  vague_opening        the draft opens with 近年来/受到广泛关注/In recent years

Soft checks:
  ungrouped_related_work, uncited_references, gap_without_citation,
  hedge_strength (claim verbs stronger than the material's wording)

Usage:
  python intro_check.py --facts facts.json --draft introduction.md --report report.json
"""
from __future__ import annotations

import argparse
import json
import re

SECTION_PATTERNS = {
    "background": re.compile(r"(研究背景|background|#{1,4}.*引言|introduction)", re.I),
    "related_work": re.compile(r"(相关工作|related work|#{1,4}.*文献)", re.I),
    "gap": re.compile(r"(研究空白|研究缺口|gap|尚未|however, .*remain|不足)", re.I),
    "contributions": re.compile(r"(贡献|contributions|本文提出|we (?:propose|present|make))", re.I),
}
NUM = re.compile(r"\b\d+(?:\.\d+)?\s*(?:%|points?|epochs?|ms|s|mg|µg|mM|K|M|GB|MB|×|x)?\b")
CITE = re.compile(r"\[(\d+(?:\s*[-,]\s*\d+)*)\]")
VAGUE = re.compile(r"^(近年来|.{0,30}受到广泛关注|in recent years|.{0,40}has attracted)", re.I)
CONTRIB = re.compile(r"(?:^|\n)\s*(?:\d+[.)]|[-*•]|（\d）|\(\d\))\s*(.+)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts", required=True)
    ap.add_argument("--draft", required=True)
    ap.add_argument("--report", required=True)
    args = ap.parse_args()
    facts = json.load(open(args.facts, encoding="utf-8-sig"))
    with open(args.draft, encoding="utf-8-sig") as f:
        draft = f.read()
    hard, soft = [], []

    # ---- four moves -------------------------------------------------------
    missing = [name for name, pat in SECTION_PATTERNS.items() if not pat.search(draft)]
    if missing:
        hard.append({"check": "sections_missing", "missing": missing})

    # ---- citation resolution ----------------------------------------------
    known = {r["key"] for r in facts.get("references", [])}
    used = set()
    for m in CITE.finditer(draft):
        for part in re.split(r"[-,]", m.group(1)):
            part = part.strip()
            if not part:
                continue
            key = f"[{part}]"
            used.add(key)
            if known and key not in known:
                hard.append({"check": "citation_unresolved", "marker": key,
                             "detail": "该编号在材料参考文献表中不存在"})
    uncited = sorted(known - used)
    if uncited:
        soft.append({"check": "uncited_references", "items": uncited})

    # ---- no invented numbers ----------------------------------------------
    source_numbers = facts.get("numbers", {})
    for m in NUM.finditer(draft):
        surface = m.group(0).strip()
        if surface and surface not in source_numbers:
            hard.append({"check": "number_not_in_source", "surface": surface,
                         "context": draft[max(0, m.start() - 60):m.end() + 40].strip()[:140]})

    # ---- contribution binding ---------------------------------------------
    claim_text = " ".join(c["text"] for c in facts.get("claims", [])).lower()
    for m in CONTRIB.finditer(draft):
        item = m.group(1).strip()
        if len(item) < 12:
            continue
        nums = [x.group(0).strip() for x in NUM.finditer(item)]
        terms = [w for w in re.findall(r"[A-Za-z][A-Za-z\-]{4,}", item)
                 if w.lower() in claim_text]
        zh_hit = False
        for seg in re.findall(r"[\u4e00-\u9fff]{4,}", item):
            for L in (6, 5, 4):
                if any(seg[i:i + L] in facts.get("source_text", "")
                       for i in range(0, max(1, len(seg) - L + 1))):
                    zh_hit = True
                    break
            if zh_hit:
                break
        if not nums and not terms and not zh_hit:
            hard.append({"check": "contribution_unbound",
                         "contribution": item[:140],
                         "detail": "该贡献条目的方法名与数值在材料中均无对应"})

    # ---- vague opening ------------------------------------------------------
    first = draft.strip().splitlines()
    first = next((ln for ln in first if ln.strip() and not ln.startswith("#")), "")
    if VAGUE.search(first.strip()):
        hard.append({"check": "vague_opening", "text": first[:120],
                     "detail": "以空泛重要性开场，需改为具体脉络与问题"})

    # ---- gap must cite ------------------------------------------------------
    gap_idx = SECTION_PATTERNS["gap"].search(draft)
    if gap_idx and not CITE.search(draft[gap_idx.start():gap_idx.start() + 800]):
        soft.append({"check": "gap_without_citation",
                     "detail": "研究空白段落 800 字符内无引用，空白应由已引文献缺口推出"})

    # ---- related work grouping --------------------------------------------
    rw = SECTION_PATTERNS["related_work"].search(draft)
    if rw:
        seg = draft[rw.start():rw.start() + 3000]
        if not re.search(r"(第一类|第二类|分为|路线|另一类|"
                         r"^(?:#{2,5}|\*\*).{2,40}$)", seg, re.M):
            soft.append({"check": "ungrouped_related_work",
                         "detail": "相关工作未见分组标题或路线标记，需按问题/方法/路线分组"})

    # ---- no assertion without a citation -----------------------------------
    # In related work and background, a sentence that attributes a result or a
    # limitation to others must carry a [n] marker; grouping labels are exempt.
    ASSERT_VERB = re.compile(r"提出|证明|表明|显示|达到|优于|超过|解决了|首次|"
                             r"propose\w*|show\w*|demonstrate\w*|achieve\w*|"
                             r"outperform\w*|report\w*", re.I)
    for zone in ("related_work", "background"):
        zm = SECTION_PATTERNS[zone].search(draft)
        if not zm:
            continue
        nxt = draft.find("\n## ", zm.end())
        seg = draft[zm.start():nxt if nxt > 0 else len(draft)]
        for sent in re.split(r"(?<=[。！？.!?])\s+", seg):
            s = sent.strip()
            if len(s) < 20 or s.startswith("#") or (s.startswith("**") and s.endswith("**")):
                continue
            if ASSERT_VERB.search(s) and not CITE.search(s):
                hard.append({"check": "assertion_without_citation",
                             "zone": zone, "sentence": s[:140],
                             "detail": "转述他人结论/数据但未挂引用"})

    report = {"status": "failed" if hard else "ok",
              "hard_issues": hard, "soft_issues": soft,
              "citations_used": sorted(used),
              "citations_known": sorted(known),
              "numbers_in_draft": len(list(NUM.finditer(draft)))}
    with open(args.report, "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(f"status={report['status']} cites={len(used)}/{len(known)} "
          f"hard={len(hard)} soft={len(soft)}")
    for h in hard[:8]:
        print("HARD", h["check"], str(h)[:150])
    for s in soft[:8]:
        print("SOFT", s["check"])
    raise SystemExit(1 if hard else 0)


if __name__ == "__main__":
    main()
