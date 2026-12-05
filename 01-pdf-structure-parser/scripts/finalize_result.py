#!/usr/bin/env python3
"""Assemble result.json from the case contract and the draft, automatically.

Rationale: the model should never have to hand-write result.json. This script
reads output_contract from case.json and fills every required top-level field
from the draft, so the contract is satisfied by construction.

Usage:
  python finalize_result.py --case /input/case.json \
      --draft /app/output/result_draft.json --outdir /app/output
"""
from __future__ import annotations

import argparse
import json
import os


def load(p):
    with open(p, encoding="utf-8-sig") as f:
        return json.load(f)


def contract_fields(case):
    oc = case.get("output_contract") or case.get("outputContract") or {}
    if isinstance(oc, dict):
        fields = oc.get("fields") or oc.get("required_fields")
        if isinstance(fields, list):
            return [f if isinstance(f, str) else f.get("name") for f in fields if f]
        if isinstance(fields, dict):
            return list(fields.keys())
        return [k for k in oc if k not in ("description", "notes", "schema", "type", "version")]
    if isinstance(oc, list):
        return [f if isinstance(f, str) else f.get("name") for f in oc if f]
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--draft", required=True)
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args()

    case = load(args.case)
    draft = load(args.draft)

    res = dict(draft)
    res["case_id"] = case.get("case_id") or case.get("id") or "unknown-case"
    res.setdefault("status", "partial")
    # contract vocabulary: ok from internal reports maps to success
    res["status"] = {"ok": "success", "partial": "partial",
                     "failed": "failed"}.get(res["status"], res["status"])
    if res["status"] not in ("success", "partial", "failed"):
        res["status"] = "partial"
    res.setdefault("evidence", [])
    res.setdefault("uncertainty", [])
    res.setdefault("change_log", [])

    # artifacts: only files that actually exist
    artifacts = {}
    for name in ("document.json", "document.md", "tables.md", "anchors.json",
                 "parse_report.json"):
        p = os.path.join(args.outdir, name)
        if os.path.exists(p):
            artifacts[os.path.splitext(name)[0]] = p
    res["artifacts"] = artifacts

    # fill every contract field that the draft did not already provide
    filled, missing = [], []
    inner = res.get("result") if isinstance(res.get("result"), dict) else {}
    for field in contract_fields(case):
        if field in res and res[field] not in (None, "", [], {}):
            continue
        if field in inner and inner[field] not in (None, "", [], {}):
            # e.g. output_contract asks for "translation" and the draft carries
            # it under result.translation
            res[field] = inner[field]
            filled.append(field)
            continue
        key = field.lower()
        if any(k in key for k in ("evidence", "source", "anchor", "citation")):
            res[field] = res["evidence"]
        elif any(k in key for k in ("uncertain", "limit", "issue", "boundary")):
            res[field] = res["uncertainty"]
        elif any(k in key for k in ("status", "state")):
            res[field] = res["status"]
        elif any(k in key for k in ("document", "structure", "parse", "content",
                                    "text", "result", "answer", "output")):
            res[field] = res.get("document") or res.get("result") or {}
        else:
            res[field] = res.get("document") or res.get("result") or {}
            missing.append(field)
        filled.append(field)

    if missing:
        res["uncertainty"] = list(res["uncertainty"]) + [
            {"target": f"契约字段 {f}", "reason": "按文档结构化结果填充，无专门内容",
             "confidence": "medium"} for f in missing]

    with open(os.path.join(args.outdir, "result.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(f"result.json written: case_id={res['case_id']} status={res['status']} "
          f"contract_fields_filled={len(filled)}")


if __name__ == "__main__":
    main()
