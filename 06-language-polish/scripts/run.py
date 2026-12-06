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
    if not material:
        run.data["errors"].append({"step": "inventory", "error": "未找到原稿"})
        run.data["status"] = "partial"
        return run.finalize(model_calls)
    audit = os.path.join(w, "audit.json")
    polished = os.path.join(w, "polished.md")
    changes = os.path.join(w, "changes.json")
    report = os.path.join(outdir, "polish_report.json")
    rt.run_script(run, HERE, "audit", "polish_audit.py", "--text", material, "--out", audit)
    if not os.path.exists(polished):
        run.require_model_input(polished, "润色稿 polished.md（模型按文体改写全文）")
        import shutil as _sh
        _sh.copyfile(material, polished)
    rt.run_script(run, HERE, "diff", "polish_diff.py", "--source", material,
                  "--polished", polished, "--audit", audit, "--out", changes, check=False)
    rt.run_script(run, HERE, "verify", "polish_verify.py", "--source", material,
                  "--polished", polished, "--audit", audit, "--changes", changes,
                  "--report", report, check=False)
    if os.path.exists(report):
        rep = rt.read_json(report)
        run.data["verification"] = {"status": rep.get("status"),
                                    "invariants": rep.get("invariants")}
        if rep.get("status") != "ok":
            run.data["status"] = "partial"
    rt.run_script(run, HERE, "export", "polish_export.py", "--source", material,
                  "--polished", polished, "--audit", audit, "--changes", changes,
                  "--report", report, "--outdir", outdir, check=False)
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
