---
name: latex-build-repair
description: >
  LaTeX 稿件的校验、编译与修复闭环：无论环境是否有 TeX 发行版都先做静态校验（ref/cite 键
  与 label/bib 对齐、环境配对、数学定界符、模板必填项），有 latexmk/pdflatex 时执行多轮编译
  并把日志解析成 file:line + 根因分类的错误表；模型按报告修复源码并重跑直到通过，无引擎时
  诚实降级为 partial 而不是声称编译成功。用于 LaTeX 写作、模板迁移、编译错误定位与可重复构建。
---

# LaTeX 写作与编译

交付物是**可继续编辑的 .tex 源码 + 可复核的构建记录**，不是一段不可编译的片段或截图。

## 单命令执行（推荐）

```
python <skill_root>/scripts/run.py all --case /input/case.json --outdir /app/output
```

自动完成全部步骤；任一步失败都会记录并继续，**result.json 一定落盘**。
全流程由脚本完成，模型只需审阅校验报告与不确定性项。
`python <skill_root>/scripts/run.py selftest` 做无材料冒烟与降级验证。
下方分步流程供需要人工干预时使用。

## 环境事实

- 输入 `/input/case.json` 与 `/input/task.md`；材料通常为 .tex 工程（可能含 .cls/.sty/.bib）。
  工作目录 `/app/work`，交付目录 `/app/output`，脚本在 `/skills/weekly-skill/scripts/`。
- 预算 64 请求 / 900 秒；每轮"修复→重跑校验"算一次迭代，控制在 5 轮内。
- 平台预检拒绝 `.xml`/`.rels` 资源；本 Skill 只提交 `.md/.py/.txt`，不携带 TeX 模板二进制。

## 流程

### 0. 建立契约
读 case.json：契约字段、工程路径、指定模板与 TeX 发行版、要求的编译轮次与产物。

### 1. 校验（静态 + 编译）
```
python /skills/weekly-skill/scripts/latex_check.py --src <工程目录或主 tex> \
  --outdir /app/output --report /app/output/build_report.json
```
- **静态（任何环境都跑）**：`undefined_ref`、`undefined_cite`（精确到文件与行号）、
  `unbalanced_environment`（含缺失 `\end` 的位置）、`math_delimiter`（`$` 奇偶、`\(\)`/`\[\]` 配对）、
  `template_required`（`\documentclass`/`\title`/`\author`）、未使用 bib 条目（软）。
- **编译（仅当引擎真实存在）**：pdflatex/latexmk 多轮（有 bib 时两轮以上），
  日志解析为 `{file, line, message, class}`，根因分类 missing_package /
  undefined_control_sequence / math_mode / reference / other；记录引擎路径、轮次与 PDF。
- **无引擎**：`build.status=skipped_build`，报告注明"未执行编译"，总状态不得记为编译成功。

### 2. 修复（模型的主要工作）
按报告逐项修复，遵守：
- 未定义 `\ref`：补真正的 `\label` 或修正键名；不得用"??"或手填编号冒充；
- 未定义 `\cite`：补真实 bib 条目（作者/年份/标题来自材料）或改引已有键；不得编造文献；
- 环境不配对：先修最内层缺失的 `\end`，级联报错会随之消失；
- 数学定界符：补 `$` 或把行内公式改为 `\(...\)`；公式含义不得改；
- 缺宏包：在导言区补 `\usepackage`，注意加载顺序（hyperref 最后）；
- 模板必填项：按模板要求填 `\title`/`\author`/`\affil`，内容来自材料。

每处修复写入 `change_log`（文件、行号、根因、改法），然后**重跑第 1 步**直到 status=ok。

### 3. 导出与自动组装
把最终 .tex/.bib（以及编译成功时的 PDF）复制进 `/app/output`，保留工程目录结构。
```
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --draft /app/output/result_draft.json --outdir /app/output
python /skills/weekly-skill/scripts/verify_result.py --outputs /app/output --case /input/case.json \
  --expect "build_report.json"
```
`result_draft.json` 由模型依据最终 build_report 生成：`result` 含源码文件清单、PDF 路径
（若编译成功）、静态与编译状态、修复条数；`evidence` 为各修复的文件:行号与原因。
无引擎时 `status: partial`，`uncertainty` 写明"编译未在本环境验证"。

## 异常处置

| 情形 | 处置 |
|---|---|
| 无 TeX 引擎 | 静态校验照常，`build.status=skipped_build`，总状态 partial，不声称编译成功 |
| 缺宏包/字体且无法安装 | 记录缺失名称，提供最小替代方案或标注需人工安装，不伪造编译通过 |
| 模板 .cls 缺失 | 在 uncertainty 注明"指定模板未提供"，用 article 类完成结构校验并明确标注 |
| 报错级联 | 只修根因（通常是最内层环境/第一个 `!`），重跑而非逐条硬改 |
| 权限不足写不了工程 | 在 /app/work 复制工程后修改，原工程不动 |
| 参考文献样式未知 | 用 plain/作者指定样式，不杜撰期刊 bst |

## 本地验证记录（自造夹具，非平台结果）

`test/proj_ok`（完整 article + 公式 + 三线表 + bib）：静态 0 硬错，软提示未使用条目。
`test/proj_bad`（未定义 ref/cite、删 `\end{table}`、数学 `$` 不配对）：
undefined_ref / undefined_cite / unbalanced_environment 均精确定位到行。
**编译分支未在本地验证**（本机无 TeX 引擎），脚本在引擎缺失时走 skipped_build 降级路径；
该路径已验证，真实编译行为以运行环境为准。

## 最小调用示例（示意，非正式案例结果）

```text
python /skills/weekly-skill/scripts/latex_check.py --src /input/manuscript/ \
  --outdir /app/output --report /app/output/build_report.json
# 模型按 report 修复 -> 重跑 latex_check 直到 status=ok
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --draft /app/output/result_draft.json --outdir /app/output
```

示意输出（节选）：

```json
{
  "status": "success",
  "build": {"engine": "pdflatex", "rounds": 2, "pdf": "main.pdf", "status": "built"},
  "evidence": [{"file": "main.tex", "line": 42, "fix": "补 \\label{eq:loss} 使 \\ref 可解析"}]
}
```
