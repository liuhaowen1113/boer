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
    report = os.path.join(outdir, "build_report.json")
    if material:
        rt.run_script(run, HERE, "check", "latex_check.py", "--src", material,
                      "--outdir", outdir, "--report", report, check=False)
        if os.path.exists(report):
            rep = rt.read_json(report)
            run.data["verification"] = {"status": rep.get("status"), "build": rep.get("build")}
            run.data["primary_result"] = {"files": rep.get("files"),
                                          "build": rep.get("build"),
                                          "static_hard": rep.get("static_hard")}
            if rep.get("status") != "ok":
                run.data["status"] = "partial"
            if rep.get("build", {}).get("status") == "skipped_build":
                run.data["degradations"].append({"field": "build",
                                                 "detail": "环境无 TeX 引擎，编译未验证"})
                run.data["status"] = "partial"
    else:
        run.data["status"] = "partial"
        run.data["errors"].append({"step": "inventory", "error": "未找到 .tex 工程"})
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
