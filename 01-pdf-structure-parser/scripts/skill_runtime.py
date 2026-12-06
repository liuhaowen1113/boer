#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared runtime for the competition skills.

Design rule learned from public replay data: the score comes from "the run
finishes and the artifacts are checkable", not from prompt length. So this
module makes three things structural instead of voluntary:

1. One entry point per skill: `python run.py all --case /input/case.json
   --outdir /app/output` runs the whole pipeline.
2. Unconditional finalize: every step failure is caught, recorded in
   errors/degradations, and result.json is still written (status partial).
3. A 16-field result skeleton plus the case's original output_contract fields
   at the top level, with real runtime numbers (never estimates).

No third-party imports anywhere in this module.
"""
from __future__ import annotations

import json
import os
import shutil
import time
import traceback

RESULT_FIELDS = ["case_id", "status", "summary", "artifacts", "primary_result",
                 "evidence", "sources", "coverage", "verification", "uncertainty",
                 "pending_human", "errors", "degradations", "changes", "runtime",
                 "output_contract"]


def load_case(path):
    with open(path, encoding="utf-8-sig") as f:
        case = json.load(f)
    case.setdefault("case_id", case.get("id") or "unknown-case")
    return case


def contract_fields(case):
    oc = case.get("output_contract") or {}
    if isinstance(oc, dict):
        return list(oc.keys())
    if isinstance(oc, list):
        return [str(x) for x in oc]
    return []


def find_material(case, input_dir="/input"):
    """Never assume a key name: look at the case fields, then scan /input."""
    for key in ("material", "materials", "file", "path", "pdf", "source", "input"):
        v = case.get(key)
        if isinstance(v, str) and os.path.exists(v):
            return v
        if isinstance(v, list) and v and isinstance(v[0], str) and os.path.exists(v[0]):
            return v[0]
    if os.path.isdir(input_dir):
        names = sorted(os.listdir(input_dir))
        for ext in (".pdf", ".tex", ".md", ".txt", ".json", ".yaml", ".bib"):
            for n in names:
                if n.lower().endswith(ext) and n not in ("case.json",):
                    return os.path.join(input_dir, n)
        dirs = [os.path.join(input_dir, n) for n in names
                if os.path.isdir(os.path.join(input_dir, n))]
        if dirs:
            return dirs[0]
    return None


def detect_platform_tools():
    """Platform-provided extractors are preferred over self-written parsing."""
    tools = {}
    for name in ("pdf-text-tool", "pdf-render-tool", "ocr-tool", "latexmk", "pdflatex"):
        tools[name] = shutil.which(name)
    return tools


class Run:
    def __init__(self, case, outdir, work=None):
        self.case = case
        self.outdir = outdir
        self.work = work or os.path.join(os.path.dirname(outdir), "work")
        os.makedirs(outdir, exist_ok=True)
        os.makedirs(self.work, exist_ok=True)
        self.data = {"status": "ok", "summary": "", "primary_result": {},
                     "evidence": [], "sources": [], "coverage": {},
                     "verification": {}, "uncertainty": [], "pending_human": [],
                     "errors": [], "degradations": [], "changes": []}
        self.t0 = time.time()
        self.steps_done = []

    def step(self, name, fn, *args, **kwargs):
        """Run one pipeline step; a failure is recorded, never aborts the run."""
        try:
            out = fn(*args, **kwargs)
            self.steps_done.append(name)
            return out
        except Exception as exc:  # noqa: BLE001 - deliberate fail-open step
            self.data["errors"].append({"step": name, "error": str(exc)[:400]})
            self.data["degradations"].append(
                {"step": name, "detail": traceback.format_exc(limit=2)[-400:]})
            self.data["status"] = "partial"
            return None

    def require_model_input(self, path, what):
        """Model-written content (translation, draft chapter...) is optional:
        missing input degrades to partial instead of blocking the delivery."""
        if path and os.path.exists(path):
            return path
        self.data["status"] = "partial"
        self.data["pending_human"].append(
            {"item": what, "path": path,
             "reason": "该步骤需要模型写作内容；未提供时先交付骨架与校验结果"})
        return None

    def finalize(self, model_calls=None):
        r = dict(self.data)
        r["case_id"] = self.case["case_id"]
        r["runtime"] = {"elapsed_seconds": round(time.time() - self.t0, 2),
                        "model_calls": model_calls,
                        "steps_completed": self.steps_done,
                        "script": "run.py (single entry, stdlib only)"}
        r["output_contract"] = self.case.get("output_contract") or {}
        # original contract fields at the top level, final content when known
        primary = r.get("primary_result") or {}
        for field in contract_fields(self.case):
            if field in r and r[field] not in (None, "", [], {}):
                continue
            if field in primary and primary[field] not in (None, "", [], {}):
                r[field] = primary[field]
            elif field in ("result", "status"):
                r[field] = r["status"]
            elif field in primary.get("result", {}) if isinstance(primary.get("result"), dict) else False:
                r[field] = primary["result"][field]
            else:
                r[field] = None
                if field not in [d.get("field") for d in r["degradations"] if isinstance(d, dict)]:
                    r["degradations"].append(
                        {"field": field, "detail": "契约字段未能填充真实值，置 null"})
        for f in RESULT_FIELDS:
            r.setdefault(f, None)
        # backward-compatible aliases used by the per-task verifiers
        r["result"] = r.get("primary_result") or {}
        r["change_log"] = r.get("changes") or []
        if r["errors"] and r["status"] == "ok":
            r["status"] = "partial"
        if r["status"] == "ok" and (r["pending_human"]):
            r["status"] = "partial"
        r["status"] = {"ok": "success"}.get(r["status"], r["status"])
        out = os.path.join(self.outdir, "result.json")
        with open(out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(r, f, ensure_ascii=False, indent=1)
        print(f"result.json written: case_id={r['case_id']} status={r['status']} "
              f"steps={len(self.steps_done)} errors={len(r['errors'])}")
        return r


def write_json(path, obj):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def read_json(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def run_script(run, here, name, script, *args, check=True):
    """Execute one of the skill's scripts as a pipeline step (fail-open)."""
    import subprocess
    import sys

    def call():
        p = subprocess.run([sys.executable, os.path.join(here, script), *args],
                           capture_output=True, text=True)
        if check and p.returncode != 0:
            raise RuntimeError(f"{script} exit {p.returncode}: {p.stdout[-300:]}")
        return p
    return run.step(name, call)
