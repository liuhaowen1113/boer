#!/usr/bin/env python3
"""Inventory what polishing is not allowed to break, before any rewrite.

Reads a source text and records:

  invariants        everything that must survive verbatim in meaning
                    - numbers and their units
                    - citation markers ([1], [2-4], (Smith, 2020))
                    - figure/table references (Fig. 2, Table 1, 图 3, 表 2)
                    - hedges, each tagged with the strength it carries
                    - negations and quantifiers
                    - acronyms and their first-use expansions
  style_issues      an enumerable list of things worth fixing, with position,
                    so the polished text can be compared against it
  terminology       surface forms of recurring technical tokens, grouped by
                    normalized form, to expose drift across sections
  sentences         numbered sentences, the unit the change log refers to

Language: Chinese and English are both handled; the patterns are listed
explicitly rather than guessed.

Usage:
  python polish_audit.py --text draft.md --out audit.json [--genre paper]
"""
from __future__ import annotations

import argparse
import json
import re

# ---- sentence splitting (both languages) ---------------------------------
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\u4e00-\u9fff])|(?<=[。！？])")

# ---- invariants -----------------------------------------------------------
NUM_UNIT = re.compile(
    r"(?<![\w.])(-?\d+(?:[.,]\d+)?)\s*"
    r"(%|℃|°C|K|ms|s|min|h|hr|km|m|cm|mm|nm|kg|g|mg|µg|L|mL|µL|M|mM|µM|nM|"
    r"mol|mmol|Hz|kHz|MHz|GHz|V|mV|A|mA|W|kW|J|kJ|Pa|kPa|MPa|bar|"
    r"GB|MB|KB|TB|bp|kbp|Da|kDa|rpm|×|x)(?![A-Za-z])")
BARE_NUM = re.compile(r"(?<![\w.])(-?\d+(?:[.,]\d+)?)(?![\w])")
CITATION = re.compile(
    r"\[\s*\d+(?:\s*[-–,]\s*\d+)*\s*\]"          # [1] [2-4] [1, 3]
    r"|\([A-Z][A-Za-z\-]+(?:\s+et\s+al\.?)?,?\s*\d{4}[a-z]?\)"  # (Smith, 2020)
    r"|\\cite\{[^}]+\}")                          # LaTeX
FIGREF = re.compile(
    r"\b(?:Fig(?:ure)?s?\.?|Tab(?:le)?s?\.?|Eq(?:uation)?s?\.?|Sec(?:tion)?s?\.?|"
    r"Appendix)\s*\(?\d+[a-zA-Z]?\)?|图\s*\d+|表\s*\d+|式\s*\(\d+\)|第\s*\d+\s*节")
HEDGE_EN = {
    "strong_hedge": r"\b(?:may|might|could|would appear|appears? to|seems? to|"
                    r"suggests?|suggesting|indicates?|is likely|are likely|"
                    r"presumably|plausibly)\b",
    "tentative": r"\b(?:possibly|potentially|perhaps|arguably|in part|partly|"
                 r"to some extent|broadly|roughly|approximately|about|"
                 r"on the order of)\b",
    "conditional": r"\b(?:if|unless|provided that|assuming|under the assumption)\b",
}
HEDGE_ZH = {
    "strong_hedge": r"(?:可能|或许|也许|似乎|看起来|提示|表明|暗示|大致上?|估计|"
                    r"有可能|或可|倾向于)",
    "tentative": r"(?:约|大约|左右|一定程度上|某种程度上|总体而言|初步)",
    "conditional": r"(?:若|如果|假如|倘若|在.{0,8}条件下)",
}
NEG_EN = re.compile(r"\b(?:not|no|never|none|neither|nor|cannot|can't|doesn't|"
                    r"isn't|aren't|wasn't|weren't|without)\b", re.I)
NEG_ZH = re.compile(r"(?:不|未|无|非|没有|不能|无法|并非|尚未)")
QUANT_EN = re.compile(r"\b(?:all|every|each|most|many|some|few|several|none|"
                      r"both|either|any|only)\b", re.I)
QUANT_ZH = re.compile(r"(?:全部|所有|每个|大多数|多数|许多|部分|少数|若干|仅|只|任何一个)")
ACRONYM = re.compile(r"\b([A-Z][A-Za-z0-9\-]*(?:\s+[A-Za-z][A-Za-z0-9\-]*){0,5})\s*\(([A-Z]{2,10})\)")

# ---- enumerable style issues ---------------------------------------------
STYLE_EN = [
    ("wordy_phrase", re.compile(
        r"\b(?:in order to|due to the fact that|it is important to note that|"
        r"a large number of|in the event that|for the purpose of|"
        r"with regard to|in terms of|on the basis of|it should be noted that|"
        r"as a matter of fact|at the present time|in recent years)\b", re.I),
     "用词冗赘，可压缩"),
    ("nominalization", re.compile(
        r"\b(?:the (?:implementation|utilization|application|assessment|evaluation|"
        r"investigation|examination|consideration|determination) of)\b", re.I),
     "名词化过重，宜改动词"),
    ("passive_density", re.compile(r"\b(?:was|were|is|are|been|being)\s+\w+(?:ed|en)\b", re.I),
     "被动语态密集，注意施动者是否丢失"),
    ("there_is", re.compile(r"\b(?:there is|there are|there were|there has been)\b", re.I),
     "there-be 句式通常可改写为实义主句"),
    ("empty_opener", re.compile(
        r"^(?:It is (?:well )?known that|It can be seen that|As we all know,?|"
        r"Nowadays,?|With the (?:rapid )?development of)", re.I),
     "空泛开头，宜直接给信息"),
    ("overclaim", re.compile(
        r"\b(?:prove[sd]?|undoubtedly|clearly|obviously|of course|"
        r"novel|first time|unprecedented|revolutionary|significantly better)\b", re.I),
     "绝对化/宣传化表述，需降调或有数据支撑"),
    ("collocation", re.compile(
        r"\b(?:do (?:a|an) (?:experiment|analysis|research)|make a research|"
        r"conduct an experiment of|perform a conclusion|discuss about)\b", re.I),
     "搭配错误"),
]
STYLE_ZH = [
    ("wordy_phrase", re.compile(r"(?:进行了.{0,6}的研究|对.{0,8}进行了分析|"
                                r"起到了.{0,6}的作用|具有.{0,6}的意义)"),
     "冗余动词短语，可压缩"),
    ("noun_pile", re.compile(r"的的|性地|化性|进行着"), "堆叠修饰"),
    ("overclaim", re.compile(r"(?:充分证明|毫无疑问|众所周知|首次|填补空白|"
                             r"重大突破|显著优于)"), "绝对化/宣传化表述"),
    ("empty_opener", re.compile(r"^(?:随着.{0,20}的(?:发展|进步)|近年来)"), "空泛开头"),
    ("literal_translation", re.compile(
        r"(?:在.{0,10}方面|就.{0,10}而言|通过.{0,10}的方式|"
        r"作为.{0,10}的结果|被认为是)"), "直译腔，宜按目标语重组信息"),
]


def split_sentences(text):
    out = []
    for para in text.split("\n"):
        if not para.strip():
            continue
        for s in SENT_SPLIT.split(para):
            s = s.strip()
            if s:
                out.append({"sid": f"s{len(out)+1}", "text": s})
    return out


def hedges_of(text):
    found = []
    for level, pat in HEDGE_EN.items():
        for m in re.finditer(pat, text, re.I):
            found.append({"surface": m.group(0), "level": level, "lang": "en"})
    for level, pat in HEDGE_ZH.items():
        for m in re.finditer(pat, text):
            found.append({"surface": m.group(0), "level": level, "lang": "zh"})
    return found


def build(text, genre):
    sents = split_sentences(text)

    nums = []
    for m in NUM_UNIT.finditer(text):
        nums.append({"value": m.group(1), "unit": (m.group(2) or "").strip(),
                     "surface": m.group(0).strip()})
    for m in BARE_NUM.finditer(text):
        if not any(n["value"] == m.group(1) and n["unit"] == "" for n in nums):
            nums.append({"value": m.group(1), "unit": "", "surface": m.group(1)})

    cites = [m.group(0) for m in CITATION.finditer(text)]
    figrefs = [m.group(0) for m in FIGREF.finditer(text)]
    hedges = hedges_of(text)
    negs = [m.group(0) for m in NEG_EN.finditer(text)] + \
           [m.group(0) for m in NEG_ZH.finditer(text)]
    quants = [m.group(0) for m in QUANT_EN.finditer(text)] + \
             [m.group(0) for m in QUANT_ZH.finditer(text)]
    acronyms = [{"expansion": m.group(1).strip(), "acronym": m.group(2)}
                for m in ACRONYM.finditer(text)]

    issues = []
    for sid, s in [(x["sid"], x["text"]) for x in sents]:
        for kind, pat, note in STYLE_EN + STYLE_ZH:
            for m in pat.finditer(s):
                issues.append({"sid": sid, "kind": kind, "surface": m.group(0),
                               "note": note})

    term_map = {}
    for m in re.finditer(r"\b([A-Za-z][A-Za-z\-]{3,})\b", text):
        tok = m.group(1)
        if tok.lower() in {"that", "this", "with", "from", "which", "their",
                           "there", "these", "those", "have", "were", "been"}:
            continue
        term_map.setdefault(tok.lower(), set()).add(tok)
    terminology = [{"normalized": k, "surfaces": sorted(v)}
                   for k, v in sorted(term_map.items()) if len(v) > 1]

    return {
        "genre": genre,
        "sentences": sents,
        "invariants": {
            "numbers": nums,
            "citations": cites,
            "figure_refs": figrefs,
            "hedges": hedges,
            "negations": negs,
            "quantifiers": quants,
            "acronyms": acronyms,
        },
        "style_issues": issues,
        "terminology": terminology,
        "counts": {
            "sentences": len(sents),
            "numbers": len(nums),
            "citations": len(cites),
            "figure_refs": len(figrefs),
            "hedges": len(hedges),
            "negations": len(negs),
            "quantifiers": len(quants),
            "style_issues": len(issues),
        },
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--genre", default="paper",
                    choices=["paper", "abstract", "thesis", "grant", "rebuttal", "zh-paper"])
    args = ap.parse_args()
    with open(args.text, encoding="utf-8-sig") as f:
        text = f.read()
    doc = build(text, args.genre)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    c = doc["counts"]
    print(f"sentences={c['sentences']} numbers={c['numbers']} citations={c['citations']} "
          f"figrefs={c['figure_refs']} hedges={c['hedges']} style_issues={c['style_issues']}")
    by_kind = {}
    for i in doc["style_issues"]:
        by_kind[i["kind"]] = by_kind.get(i["kind"], 0) + 1
    print("issue kinds:", dict(sorted(by_kind.items(), key=lambda kv: -kv[1])))
    print(f"-> {args.out}")


if __name__ == "__main__":
    main()
