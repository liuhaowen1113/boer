#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Single entry point for the PDF structure skill.

  python run.py all --case /input/case.json --outdir /app/output [--pdf x.pdf]
  python run.py selftest

The pipeline always ends with a written result.json. A failing check degrades
the status to partial and is recorded, instead of aborting the delivery.
Platform-provided extractors are probed and recorded; the word-level pipeline
remains the deterministic path and cross-check.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import skill_runtime as rt  # noqa: E402


def sh(run, name, script, *args, check=True):
    def call():
        p = subprocess.run([sys.executable, os.path.join(HERE, script), *args],
                           capture_output=True, text=True)
        if check and p.returncode != 0:
            raise RuntimeError(f"{script} exit {p.returncode}: {p.stdout[-300:]}")
        return p
    return run.step(name, call)


def pipeline(case_path, outdir, pdf=None, model_calls=None):
    case = rt.load_case(case_path)
    run = rt.Run(case, outdir)
    run.data["sources"] = [{"name": "platform_tools",
                            "available": {k: bool(v) for k, v in
                                          rt.detect_platform_tools().items()}}]
    material = pdf or rt.find_material(case)
    if not material:
        run.data["status"] = "partial"
        run.data["errors"].append({"step": "inventory", "error": "未找到输入 PDF"})
        return run.finalize(model_calls)
    words = os.path.join(run.work, "words.json")
    doc = os.path.join(run.work, "document.json")
    report = os.path.join(outdir, "parse_report.json")
    sh(run, "extract_words", "pdf_words.py", "--pdf", material, "--out", words)
    sh(run, "rebuild_layout", "structure_build.py", "--words", words, "--out", doc)
    sh(run, "verify", "structure_check.py", "--words", words, "--doc", doc,
       "--report", report, check=False)
    rep = None
    if os.path.exists(report):
        rep = rt.read_json(report)
        run.data["verification"] = {"status": rep.get("status"),
                                    "coverage": rep.get("coverage"),
                                    "verbatim": f"{rep.get('verbatim_ok')}/{rep.get('verbatim_checked')}",
                                    "symbols_lost": rep.get("symbols_lost"),
                                    "hard_issues": rep.get("hard_issues") or []}
        run.data["coverage"] = {"word_coverage": rep.get("coverage")}
        if rep.get("status") != "ok":
            run.data["status"] = "partial"
    if os.path.exists(doc) and rep:
        sh(run, "export", "structure_export.py", "--doc", doc, "--report", report,
           "--outdir", outdir)
        draft_path = os.path.join(outdir, "result_draft.json")
        if os.path.exists(draft_path):
            draft = rt.read_json(draft_path)
            for field in rt.contract_fields(case):
                if field in draft:
                    run.data[field] = draft[field]
            run.data["primary_result"] = draft.get("result", {})
            run.data["evidence"] = draft.get("evidence", [])
            run.data["uncertainty"] = draft.get("uncertainty", [])
            run.data["changes"] = draft.get("change_log", [])
            run.data["summary"] = f"elements={draft.get('result', {}).get('elements')} " \
                                  f"tables={draft.get('result', {}).get('tables')}"
            if draft.get("status") != "success":
                run.data["status"] = "partial"
    run.data["artifacts"] = [{"path": os.path.join(outdir, n), "kind": "deliverable"}
                             for n in ("document.md", "document.json", "tables.md",
                                       "anchors.json", "parse_report.json")
                             if os.path.exists(os.path.join(outdir, n))]
    return run.finalize(model_calls)


def selftest():
    """Negative paths, fully self-contained (no fixture files needed)."""
    import copy
    import structure_build as sb
    words = {"meta": {"file": "selftest", "pages": 1, "backend": "selftest",
                      "has_text_layer": True, "encrypted": False},
             "pages": [{"page": 1, "width": 600, "height": 800, "words": []}]}
    head = "1 Introduction"
    body = "We evaluate a graph neural network on WikiRet and report 0.94 accuracy ."
    idx = 0
    for y, text in ((100.0, head), (140.0, body)):
        for tok in text.split():
            words["pages"][0]["words"].append(
                {"x0": 40 + idx * 20, "x1": 58 + idx * 20, "y0": y, "y1": y + 10,
                 "text": tok, "idx": idx})
            idx += 1
    doc = sb.build(words)
    work = os.path.join(os.getcwd(), "work")
    os.makedirs(work, exist_ok=True)
    wpath = os.path.join(work, "st_words.json")
    rt.write_json(wpath, words)

    def run_check(document, tag):
        dpath = os.path.join(work, f"st_{tag}.json")
        rt.write_json(dpath, document)
        rep = os.path.join(work, f"st_{tag}_report.json")
        subprocess.run([sys.executable, os.path.join(HERE, "structure_check.py"),
                        "--words", wpath, "--doc", dpath, "--report", rep],
                       capture_output=True)
        return rt.read_json(rep) if os.path.exists(rep) else {}

    results = []
    r1 = run_check(doc, "clean")
    results.append(("clean_parse_ok", r1.get("status") == "ok"))
    bad = copy.deepcopy(doc)
    for el in bad["elements"]:
        if el["type"] == "paragraph" and el.get("text"):
            el["text"] = "invented content not in the source"
            break
    r2 = run_check(bad, "tampered")
    results.append(("tampered_text_rejected", r2.get("status") == "failed"))
    bad2 = copy.deepcopy(doc)
    bad2["elements"] = bad2["elements"][:1]
    r3 = run_check(bad2, "deleted")
    results.append(("deleted_element_rejected", r3.get("status") == "failed"))
    for name, ok in results:
        print(("PASS " if ok else "FAIL ") + name)
    return 0 if all(ok for _n, ok in results) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["all", "selftest"])
    ap.add_argument("--case")
    ap.add_argument("--outdir")
    ap.add_argument("--pdf")
    ap.add_argument("--model-calls", type=int)
    args = ap.parse_args()
    if args.command == "selftest":
        raise SystemExit(selftest())
    pipeline(args.case, args.outdir, args.pdf, args.model_calls)


if __name__ == "__main__":
    main()
