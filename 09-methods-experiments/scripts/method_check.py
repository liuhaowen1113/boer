#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Hard checks for a methods/experiments chapter against the mined fact pack.

Hard checks (exit 1):
  elements_missing      any of the six required elements absent: procedure,
                        experimental setup, parameter table, dataset+splits,
                        baselines/controls, reproducibility+limitations
  number_not_in_source  a numeric surface in the chapter never occurs in the
                        material (no values may be invented for fluency)
  param_without_source  a parameter-table row lacks a file:line source or an
                        explicit 未报告/待确认 marker
  result_unsourced      a metric claim in the prose has no matching mined
                        result value

Soft checks:
  gaps_unmarked         reproducibility items missing from the material but not
                        acknowledged in the chapter
  steps_unordered       procedure section shows no ordered step structure

Usage:
  python method_check.py --facts facts.json --draft chapter.md --report report.json
"""
from __future__ import annotations

import argparse
import json
import re

NUM = re.compile(r"\b\d+(?:\.\d+)?\s*(?:%|points?|epochs?|ms|s|mg|µg|mM|K|M|GB|MB|×|x)?\b")
ELEMENTS = {
    "procedure": re.compile(r"(方法步骤|实验步骤|procedure|pipeline|步骤|#{1,4}.*方法)", re.I),
    "setup": re.compile(r"(实验设置|实验环境|setup|implementation details|训练配置|硬件|软件版本)", re.I),
    "parameters": re.compile(r"(参数表|hyperparameter|参数|batch size|learning rate|epochs)", re.I),
    "dataset": re.compile(r"(数据集|划分|dataset|split|预处理|preprocess)", re.I),
    "baselines": re.compile(r"(基线|对照|baseline|compared with|与.*比较)", re.I),
    "reproducibility": re.compile(r"(复现|reproducib|随机种子|seed|限制|limitation|失效)", re.I),
}
GAP_MARK = re.compile(r"未报告|未提供|待确认|待作者确认|not reported|to be confirmed", re.I)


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

    missing = [k for k, pat in ELEMENTS.items() if not pat.search(draft)]
    if missing:
        hard.append({"check": "elements_missing", "missing": missing})

    # file:line provenance markers are locators, not scientific numbers
    scan_text = re.sub(r"[\w\-./]+\.(?:json|ya?ml|ini|cfg|toml|log|py|sh|md|txt|csv)"
                       r":\d+(?:-\d+)?", " ", draft)

    for m in NUM.finditer(scan_text):
        surface = m.group(0).strip()
        if surface and surface not in facts.get("numbers", {}):
            hard.append({"check": "number_not_in_source", "surface": surface,
                         "context": draft[max(0, m.start() - 50):m.end() + 30].strip()[:130]})

    # parameter table rows: | name | value | ... | must carry file:line or a gap mark
    for line in draft.splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or set(cells[0]) <= set("-: "):
            continue
        if cells[0] in ("参数", "名称", "name", "parameter", "指标", "metric"):
            continue
        joined = " ".join(cells)
        if re.search(r"[A-Za-z_][\w\-]*", cells[0]) and NUM.search(joined):
            if not re.search(r"[\w\-./]+\.(?:json|ya?ml|ini|cfg|toml|log|py|sh|md|txt):\d+", joined) \
                    and not GAP_MARK.search(joined):
                hard.append({"check": "param_without_source", "row": joined[:150],
                             "detail": "参数行缺 file:line 来源或缺口标注"})

    # metric claims must match a mined result value
    mined_values = {r["value"] for r in facts.get("results", [])}
    for m in re.finditer(r"\b(?:accuracy|acc|f1|nDCG@?\d*|recall|precision|auc|bleu|"
                         r"rouge|mrr|rmse|mae)\b\D{0,15}(\d+\.\d+)", draft, re.I):
        if mined_values and m.group(1) not in mined_values:
            hard.append({"check": "result_unsourced", "value": m.group(1),
                         "context": draft[max(0, m.start() - 40):m.end() + 20].strip()[:120]})

    for item in facts.get("missing_reproducibility", []):
        if not GAP_MARK.search(draft):
            soft.append({"check": "gaps_unmarked",
                         "detail": f"材料缺 {item}，成稿未见缺口标注"})
            break
    proc = ELEMENTS["procedure"].search(draft)
    if proc and not re.search(r"(?:^|\n)\s*(?:\d+[.)]|step\s*\d+|第[一二三四五六]步)",
                              draft[proc.start():proc.start() + 2000], re.I):
        soft.append({"check": "steps_unordered",
                     "detail": "方法步骤未见有序编号，多步操作不应压成一句"})

    report = {"status": "failed" if hard else "ok",
              "hard_issues": hard, "soft_issues": soft,
              "elements_present": [k for k in ELEMENTS if k not in missing],
              "parameters_mined": len(facts.get("parameters", [])),
              "results_mined": len(facts.get("results", []))}
    with open(args.report, "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(f"status={report['status']} elements={len(report['elements_present'])}/6 "
          f"hard={len(hard)} soft={len(soft)}")
    for h in hard[:8]:
        print("HARD", h["check"], str(h)[:140])
    for s in soft[:6]:
        print("SOFT", s["check"])
    raise SystemExit(1 if hard else 0)


if __name__ == "__main__":
    main()
