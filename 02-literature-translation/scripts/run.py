#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Single entry point. `run.py all` always writes result.json; `selftest`
checks the empty-material path end to end. Stdlib only."""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import skill_runtime as rt


def pipeline(case_path, outdir, model_calls=None):
    case = rt.load_case(case_path)
    run = rt.Run(case, outdir)
    w = run.work
    material = rt.find_material(case)
    run.data["sources"] = [{"name": "platform_tools",
                            "available": {k: bool(v) for k, v in
                                          rt.detect_platform_tools().items()}}]
    words, doc, parse = (os.path.join(w, n) for n in
                         ("words.json", "document.json", "parse.json"))
    if material and material.lower().endswith(".pdf"):
        rt.run_script(run, HERE, "extract", "pdf_words.py", "--pdf", material, "--out", words)
        rt.run_script(run, HERE, "layout", "structure_build.py", "--words", words, "--out", doc)
        rt.run_script(run, HERE, "adapt", "structure_to_parse.py", "--doc", doc, "--out", parse)
    elif material and os.path.isfile(material):
        text = open(material, encoding="utf-8-sig", errors="replace").read()
        rt.write_json(parse, {"meta": {"file": material, "pages": 1, "has_text_layer": True},
                              "pages": [{"page": 1, "columns": 1, "reading_order": ["p1-e0"],
                                         "blocks": [{"id": "p1-e0", "type": "body",
                                                     "text": text, "bbox": [0, 0, 0, 0]}]}],
                              "sections": [], "tables": [], "document_meta": {}})
    else:
        run.data["status"] = "partial"
        run.data["errors"].append({"step": "inventory", "error": "未找到输入材料"})
    units = os.path.join(w, "units.json")
    if os.path.exists(parse):
        rt.run_script(run, HERE, "units", "translate_prep.py", "--parse", parse, "--out", units)
    tr = os.path.join(w, "translation.json")
    if not os.path.exists(tr):
        run.require_model_input(tr, "分批译文 translation.json（术语表 + 逐段译文）")
        rt.write_json(tr, {"target_language": "zh", "glossary": [], "translations": {}})
    report = os.path.join(outdir, "translate_report.json")
    if os.path.exists(units):
        rt.run_script(run, HERE, "check", "translate_check.py", "--units", units,
                      "--translation", tr, "--report", report, "--allow-partial", check=False)
        rep = rt.read_json(report)
        run.data["verification"] = {"status": rep.get("status"), "coverage": rep.get("coverage")}
        run.data["coverage"] = {"units": rep.get("coverage")}
        if rep.get("coverage") == 1.0 and not rep.get("hard_issues"):
            pass
        else:
            run.data["status"] = "partial"
        rt.run_script(run, HERE, "export", "build_bilingual.py", "--units", units,
                      "--translation", tr, "--report", report, "--outdir", outdir, check=False)
    sk = os.path.join(outdir, "result_skeleton.json")
    if os.path.exists(sk):
        draft = rt.read_json(sk)
        for field in rt.contract_fields(case):
            if field in draft:
                run.data[field] = draft[field]
        run.data["primary_result"] = draft.get("result", {})
        run.data["evidence"] = draft.get("evidence", [])
        run.data["uncertainty"] = draft.get("uncertainty", []) or draft.get("open_issues", [])
        run.data["changes"] = draft.get("change_log", [])
        if draft.get("status") not in ("success", "ok"):
            run.data["status"] = "partial"
    run.data["artifacts"] = [{"path": os.path.join(outdir, n), "kind": "deliverable"}
                             for n in sorted(os.listdir(outdir)) if n != "result.json"]

    return run.finalize(model_calls)


def selftest():
    td = os.path.join(os.getcwd(), 'work', 'selftest')
    os.makedirs(td, exist_ok=True)
    if True:
        case = os.path.join(td, "case.json")
        rt.write_json(case, {"case_id": "selftest", "output_contract": {}})
        out = os.path.join(td, "out")
        pipeline(case, out)
        p = os.path.join(out, "result.json")
        results = [("result_json_always_written", os.path.exists(p))]
        if os.path.exists(p):
            r = rt.read_json(p)
            results.append(("honest_status", r["status"] in ("success", "partial", "failed")))
            results.append(("case_id_preserved", r["case_id"] == "selftest"))
    for name, ok in results:
        print(("PASS " if ok else "FAIL ") + name)
    return 0 if all(ok for _n, ok in results) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["all", "selftest"])
    ap.add_argument("--case")
    ap.add_argument("--outdir")
    ap.add_argument("--model-calls", type=int)
    args = ap.parse_args()
    if args.command == "selftest":
        raise SystemExit(selftest())
    pipeline(args.case, args.outdir, args.model_calls)


if __name__ == "__main__":
    main()
