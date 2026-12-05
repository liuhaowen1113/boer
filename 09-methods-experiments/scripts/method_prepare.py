#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mine scattered experiment material into a structured fact pack.

Walks the material (directory or single file), classifies each file
(config / log / code / notes / data description), and extracts with exact
file:line provenance:
  parameters       key = value / key: value / --flag value assignments
  results          log lines with a metric name and a number
  datasets         dataset / split / preprocessing statements
  environment      seed, cuda, framework and python version statements
  commands         runnable python/bash/conda command lines
  steps            numbered or imperative procedure lines from notes
  numbers          every numeric surface (drafts may not add new ones)

Usage:
  python method_prepare.py --material <dir-or-file> --out facts.json
"""
from __future__ import annotations

import argparse
import json
import os
import re

NUM = re.compile(r"\b\d+(?:\.\d+)?\s*(?:%|points?|epochs?|ms|s|mg|µg|mM|K|M|GB|MB|×|x)?\b")
ASSIGN = re.compile(r"^\s*(?:--)?([A-Za-z_][\w\-.]{1,40})\s*(?:=|:)\s*"
                    r"([\"\']?[\w\-./+]+[\"\']?)\s*(?:#.*)?$")
FLAG = re.compile(r"^\s*--([A-Za-z_][\w\-]{1,40})\s+([\w\-./+]+)\s*$")
RESULT = re.compile(r"\b(accuracy|acc|f1|nDCG@?\d*|recall|precision|loss|auc|bleu|"
                    r"rouge|mrr|rmse|mae)\b\D{0,12}(\d+\.\d+)", re.I)
DATASET = re.compile(r"\b(dataset|corpus|split|train/val|test set|preprocess\w*|"
                     r"数据集|划分|预处理)\b", re.I)
ENV = re.compile(r"\b(seed|cuda|cudnn|torch|tensorflow|pytorch|python\s*\d|"
                 r"numpy|gpu|cpu|随机种子|环境)\b", re.I)
COMMAND = re.compile(r"^\s*(?:python[\w.]*|bash|sh|conda|pip|torchrun|accelerate)\s+\S")
STEP = re.compile(r"^\s*(?:\d+[.)]|step\s*\d+|第[一二三四五六]步|[-*]\s+(?:first|then|next|"
                  r"run|load|train|evaluate|preprocess|compute))", re.I)

KIND = {
    ".json": "config", ".yaml": "config", ".yml": "config", ".ini": "config",
    ".cfg": "config", ".toml": "config", ".log": "log", ".out": "log",
    ".py": "code", ".sh": "code", ".ipynb": "code",
    ".md": "notes", ".txt": "notes", ".csv": "data",
}


def scan_file(path, rel, pack):
    kind = KIND.get(os.path.splitext(rel)[1].lower(), "notes")
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            lines = f.readlines()
    except OSError as exc:
        pack["unreadable"].append({"file": rel, "reason": str(exc)})
        return
    pack["files"].append({"file": rel, "kind": kind, "lines": len(lines)})
    for i, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or len(line) > 500:
            continue
        loc = {"file": rel, "line": i}
        pack["source_lines"].append(f"{rel}:{i}: {line}")
        for m in NUM.finditer(line):
            s = m.group(0).strip()
            pack["numbers"][s] = pack["numbers"].get(s, 0) + 1
        m = ASSIGN.match(line) or FLAG.match(line)
        if m and kind in ("config", "code", "notes"):
            pack["parameters"].append({"name": m.group(1), "value": m.group(2).strip("\"'"),
                                       **loc})
        for rm in RESULT.finditer(line):
            pack["results"].append({"metric": rm.group(1), "value": rm.group(2),
                                    "text": line[:200], **loc})
        if DATASET.search(line):
            pack["datasets"].append({"text": line[:220], **loc})
        if ENV.search(line):
            pack["environment"].append({"text": line[:220], **loc})
        if COMMAND.match(line):
            pack["commands"].append({"command": line[:220], **loc})
        if STEP.match(line) and kind in ("notes", "code"):
            pack["steps"].append({"text": line[:220], **loc})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--material", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    pack = {"files": [], "parameters": [], "results": [], "datasets": [],
            "environment": [], "commands": [], "steps": [], "numbers": {},
            "source_lines": [], "unreadable": []}
    if os.path.isdir(args.material):
        for root, _dirs, names in os.walk(args.material):
            for name in sorted(names):
                p = os.path.join(root, name)
                rel = os.path.relpath(p, args.material)
                scan_file(p, rel, pack)
    else:
        scan_file(args.material, os.path.basename(args.material), pack)
    pack["empty_material"] = not pack["source_lines"]
    pack["missing_reproducibility"] = [k for k in ("seed", "command", "environment")
                                       if not any(k in (e.get("text", "") + e.get("command", "")).lower()
                                                  for e in pack["environment"] + pack["commands"])]
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(pack, f, ensure_ascii=False, indent=1)
    print(f"facts: files={len(pack['files'])} params={len(pack['parameters'])} "
          f"results={len(pack['results'])} datasets={len(pack['datasets'])} "
          f"env={len(pack['environment'])} commands={len(pack['commands'])} "
          f"steps={len(pack['steps'])} numbers={len(pack['numbers'])} -> {args.out}")


if __name__ == "__main__":
    main()
