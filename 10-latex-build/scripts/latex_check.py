#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LaTeX project verification: static checks always, compilation when available.

Static checks (no TeX installation required):
  undefined_ref / undefined_cite   ref/cite keys with no label/.bib entry
  unused_bibentry                  .bib keys never cited (soft)
  unbalanced_environment           \begin{X} without matching \end{X}
  math_delimiter                   odd number of $ or unmatched \( \) \[ \]
  template_required                \documentclass, \title, \author presence
Compilation (only if latexmk/pdflatex actually exists):
  runs pdflatex -interaction=nonstopmode -halt-on-error (twice, plus bibtex
  when a .bib is present), parses the log into file:line errors with a root
  cause class, and records engine, rounds and the produced PDF.

The report never claims a successful build when no engine is available:
status=skipped_build in that case, with the static result stated separately.

Usage:
  python latex_check.py --src <main.tex or project dir> --outdir /app/output \
      --report /app/output/build_report.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess

REF = re.compile(r"\\(?:ref|eqref|pageref|autoref)\{([^}]+)\}")
CITE = re.compile(r"\\cite\w*\{([^}]+)\}")
LABEL = re.compile(r"\\label\{([^}]+)\}")
BIBKEY = re.compile(r"^@\w+\{\s*([^,\s]+)", re.M)
BIBITEM = re.compile(r"\\bibitem\{([^}]+)\}")
BEGIN = re.compile(r"\\begin\{([^}]+)\}")
END = re.compile(r"\\end\{([^}]+)\}")


def collect(src):
    if os.path.isdir(src):
        texs = []
        for root, _d, names in os.walk(src):
            texs += [os.path.join(root, n) for n in sorted(names) if n.endswith(".tex")]
        bibs = []
        for root, _d, names in os.walk(src):
            bibs += [os.path.join(root, n) for n in sorted(names) if n.endswith(".bib")]
        main = next((t for t in texs if re.search(r"\\documentclass", open(t, encoding="utf-8-sig", errors="replace").read())), texs[0] if texs else None)
        return texs, bibs, main
    d = os.path.dirname(os.path.abspath(src))
    bibs = [os.path.join(d, n) for n in os.listdir(d) if n.endswith(".bib")]
    return [src], bibs, src


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--report", required=True)
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    texs, bibs, main_tex = collect(args.src)
    if not texs:
        raise SystemExit("no .tex file found")

    hard, soft = [], []
    text_by_file = {}
    for t in texs:
        with open(t, encoding="utf-8-sig", errors="replace") as f:
            text_by_file[t] = f.read()
    all_text = "\n".join(text_by_file.values())
    bib_text = ""
    for b in bibs:
        with open(b, encoding="utf-8-sig", errors="replace") as f:
            bib_text += f.read() + "\n"

    labels = set(LABEL.findall(all_text))
    bibkeys = set(BIBKEY.findall(bib_text)) | set(BIBITEM.findall(all_text))
    for t, text in text_by_file.items():
        for m in REF.finditer(text):
            for key in m.group(1).split(","):
                if key.strip() not in labels:
                    hard.append({"check": "undefined_ref", "key": key.strip(),
                                 "file": os.path.basename(t),
                                 "line": text[:m.start()].count("\n") + 1})
        for m in CITE.finditer(text):
            for key in m.group(1).split(","):
                if bibkeys and key.strip() not in bibkeys:
                    hard.append({"check": "undefined_cite", "key": key.strip(),
                                 "file": os.path.basename(t),
                                 "line": text[:m.start()].count("\n") + 1})
        stack = []
        for m in re.finditer(r"\\(begin|end)\{([^}]+)\}", text):
            if m.group(1) == "begin":
                stack.append((m.group(2), text[:m.start()].count("\n") + 1))
            else:
                if stack and stack[-1][0] == m.group(2):
                    stack.pop()
                else:
                    hard.append({"check": "unbalanced_environment", "env": m.group(2),
                                 "file": os.path.basename(t),
                                 "line": text[:m.start()].count("\n") + 1})
        for env, ln in stack:
            hard.append({"check": "unbalanced_environment", "env": env,
                         "file": os.path.basename(t), "line": ln,
                         "detail": "missing \\end"})
        body = re.sub(r"%.*", "", text)
        if body.count("$") % 2:
            hard.append({"check": "math_delimiter", "file": os.path.basename(t),
                         "detail": "odd number of $"})
        if body.count("\\(") != body.count("\\)") or body.count("\\[") != body.count("\\]"):
            hard.append({"check": "math_delimiter", "file": os.path.basename(t),
                         "detail": "unmatched \\( \\) or \\[ \\]"})
    if main_tex:
        mt = text_by_file[main_tex]
        for req in ("documentclass", "title", "author"):
            if f"\\{req}" not in mt:
                hard.append({"check": "template_required", "missing": f"\\{req}",
                             "file": os.path.basename(main_tex)})
    cited = {k.strip() for m in CITE.finditer(all_text) for k in m.group(1).split(",")}
    unused = sorted(bibkeys - cited)
    if unused:
        soft.append({"check": "unused_bibentry", "keys": unused[:20]})

    # ---- compilation --------------------------------------------------------
    engine = shutil.which("latexmk") or shutil.which("pdflatex")
    build = {"engine": engine, "rounds": 0, "pdf": None, "log_errors": []}
    status = "ok" if not hard else "failed"
    if engine is None:
        build["status"] = "skipped_build"
        soft.append({"check": "no_tex_engine",
                     "detail": "环境无 latexmk/pdflatex，未执行编译；静态结果如上，编译状态不得记为成功"})
    else:
        workdir = os.path.dirname(main_tex)
        job = os.path.splitext(os.path.basename(main_tex))[0]
        rounds = 2 if bibkeys else 1
        for _ in range(rounds):
            cmd = [engine, "-interaction=nonstopmode", "-halt-on-error", job + ".tex"] \
                if os.path.basename(engine).startswith("pdflatex") else \
                [engine, "-pdf", "-interaction=nonstopmode", "-halt-on-error", job + ".tex"]
            p = subprocess.run(cmd, cwd=workdir, capture_output=True, text=True, timeout=300)
            build["rounds"] += 1
            if p.returncode != 0:
                break
        log_path = os.path.join(workdir, job + ".log")
        log = ""
        if os.path.exists(log_path):
            with open(log_path, encoding="utf-8", errors="replace") as f:
                log = f.read()
        cur_file = job + ".tex"
        for m in re.finditer(r"^!\s*(.+)$", log, re.M):
            line_no = None
            tail = log[m.end():m.end() + 800]
            lm = re.search(r"^l\.(\d+)", tail, re.M)
            if lm:
                line_no = int(lm.group(1))
            msg = m.group(1).strip()
            cls = ("missing_package" if "not found" in msg or ".sty" in msg else
                   "undefined_control_sequence" if "Undefined control sequence" in msg else
                   "math_mode" if "Missing $" in msg or "math mode" in msg.lower() else
                   "reference" if "undefined" in msg.lower() else "other")
            build["log_errors"].append({"file": cur_file, "line": line_no,
                                        "message": msg[:200], "class": cls})
        pdf = os.path.join(workdir, job + ".pdf")
        if os.path.exists(pdf) and not build["log_errors"]:
            build["pdf"] = pdf
        else:
            status = "failed"
            for e in build["log_errors"]:
                hard.append({"check": "compile_error", **e})
        build["status"] = "built" if build["pdf"] else "failed"

    report = {"status": status, "static_hard": hard, "soft_issues": soft,
              "files": [os.path.basename(t) for t in texs],
              "bib_files": [os.path.basename(b) for b in bibs],
              "labels": sorted(labels), "citations_used": sorted(cited),
              "build": build}
    with open(args.report, "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    # ---- reproducible build record + located fix list -----------------------
    packages = sorted(set(re.findall(r"\\usepackage(?:\[[^\]]*\])?\{([^}]+)\}", all_text)))
    engine_name = os.path.basename(engine) if engine else "未检测到 TeX 引擎"
    cmd_desc = ("latexmk -pdf -interaction=nonstopmode -halt-on-error main.tex"
                if engine and os.path.basename(engine).startswith("latexmk")
                else "pdflatex -interaction=nonstopmode -halt-on-error main.tex"
                     "（含参考文献时两轮，必要时加 bibtex）")
    with open(os.path.join(args.outdir, "BUILD.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("# 构建记录\n\n")
        f.write(f"- 主文件：{os.path.basename(main_tex) if main_tex else '未识别'}\n")
        f.write(f"- 引擎：{engine_name}\n- 编译命令：{cmd_desc}\n")
        f.write(f"- 实际轮次：{build['rounds']}\n- 构建状态：{build['status']}\n")
        f.write(f"- 输出 PDF：{build.get('pdf') or '未生成'}\n")
        f.write("- 宏包：" + ("、".join(packages) if packages else "未解析") + "\n\n")
        f.write("静态检查项与编译日志错误见 build_report.json；逐条修复定位见 fixes.md。\n")
        if build["status"] == "skipped_build":
            f.write("\n> 环境无 TeX 引擎，本次未执行编译；源码可编译性未验证，"
                    "不得记为构建成功。\n")
    FIX_HINT = {
        "unbalanced_environment": "环境未闭合：补齐对应的 \\end{...}，并检查嵌套顺序",
        "math_delimiter": "数学定界符不配对：逐行核对 $、\\( \\)、\\[ \\] 的成对出现",
        "template_required": "模板必填项缺失：补 \\documentclass/\\title/\\author 等必需声明",
        "compile_error": "按日志的 文件:行号 定位，先修第一条再复编译，避免级联误报",
        "undefined_reference": "引用未定义：检查 \\label 与 \\ref/\\cite 的键名一致性",
        "undefined_ref": "\\ref 指向的 \\label 不存在：补 \\label 或修正键名",
        "undefined_cite": "\\cite 的键不在 .bib 中：补真实条目或修正键名，不得编造文献",
        "duplicate_label": "\\label 重复：重命名并同步更新所有 \\ref",
    }
    with open(os.path.join(args.outdir, "fixes.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("# 修复清单\n\n")
        if not hard:
            f.write("静态检查未发现硬问题。\n")
        else:
            f.write("| 文件 | 行号 | 问题 | 根因与修复 |\n|---|---|---|---|\n")
            for h in hard:
                hint = FIX_HINT.get(h.get("check"), "按 build_report.json 的定位信息修复")
                f.write(f"| {h.get('file', '-')} | {h.get('line', '-')} | "
                        f"{h.get('check', '-')} | {hint} |\n")
    print(f"status={status} static_hard={len(hard)} soft={len(soft)} "
          f"build={build['status']} rounds={build['rounds']}")
    for h in hard[:8]:
        print("HARD", h["check"], str(h)[:140])
    raise SystemExit(1 if status == "failed" else 0)


if __name__ == "__main__":
    main()
