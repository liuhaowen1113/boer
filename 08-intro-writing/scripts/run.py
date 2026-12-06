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
    facts = os.path.join(w, "facts.json")
    draft = os.path.join(w, "introduction.md")
    report = os.path.join(outdir, "intro_report.json")
    if material:
        rt.run_script(run, HERE, "prepare", "intro_prepare.py", "--material", material,
                      "--out", facts)
    else:
        run.data["status"] = "partial"
        run.data["errors"].append({"step": "inventory", "error": "未找到素材"})
    if not os.path.exists(draft):
        run.require_model_input(draft, "引言成稿 introduction.md（背景/相关工作/空白/贡献）")
        rt.write_json(os.path.join(w, "placeholder.json"), {})
        with open(draft, "w", encoding="utf-8", newline="\n") as f:
            f.write("# 引言（骨架，待模型成稿）\n\n## 研究背景\n待补\n\n## 相关工作\n待补\n"
                    "\n## 研究空白\n待补\n\n## 贡献\n1. 待补\n")
    if os.path.exists(facts):
        rt.run_script(run, HERE, "check", "intro_check.py", "--facts", facts,
                      "--draft", draft, "--report", report, check=False)
        rep = rt.read_json(report)
        run.data["verification"] = {"status": rep.get("status"),
                                    "citations": rep.get("citations_used")}
        if rep.get("status") != "ok":
            run.data["status"] = "partial"
        rt.run_script(run, HERE, "export", "intro_export.py", "--facts", facts,
                      "--draft", draft, "--report", report, "--outdir", outdir, check=False)
    sk = os.path.join(outdir, "result_draft.json")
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
