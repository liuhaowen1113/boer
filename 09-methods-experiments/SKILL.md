---
name: methods-experiments-writer
description: >
  把散落的实验记录、配置文件、日志和代码整理成可复现的方法与实验章节：脚本逐行挖掘参数
  （名称/取值/file:line 来源）、日志结果、数据集与划分、环境种子、运行命令与步骤候选，
  模型据此写六要素章节（步骤、设置、参数、数据集、对照、复现与限制），脚本再硬校验六要素
  齐全、无材料外数字、参数表逐行有来源、指标值与日志对齐，并输出参数溯源表、复现清单与
  缺口追问清单。用于实验章节补写、参数核对、可复现性检查。不适合材料为空时凭空生成实验。
---

# 方法与实验章节写作

核心原则：**每个参数都有 file:line 来源，每个指标都能对回日志，每个缺口都被点名。**
脚本做挖掘与校验，模型做组织与行文，不为段落顺畅补任何数值。

## 单命令执行（推荐）

```
python <skill_root>/scripts/run.py all --case /input/case.json --outdir /app/output
```

自动完成全部步骤；任一步失败都会记录并继续，**result.json 一定落盘**。
模型内容：六要素成稿写到工作目录 `chapter.md` 后重跑同一命令；缺省时交付要素骨架并标 partial。
`python <skill_root>/scripts/run.py selftest` 做无材料冒烟与降级验证。
下方分步流程供需要人工干预时使用。

## 环境事实

- 输入 `/input/case.json` 与 `/input/task.md`；材料可能是目录（配置/日志/代码/笔记混合）。
  工作目录 `/app/work`，交付目录 `/app/output`，脚本在 `/skills/weekly-skill/scripts/`。
- 预算 64 请求 / 900 秒；模型调用 ≤4 次（读底稿、成稿、修硬错、确认追问清单）。

## 流程

### 0. 建立契约
读 case.json：契约字段、材料路径、文体与语言、是否要求参数表/复现清单。

### 1. 挖掘事实底稿包
```
python /skills/weekly-skill/scripts/method_prepare.py --material <材料目录或文件> \
  --out /app/work/facts.json
```
产出（全部带 `file:line`）：`parameters`（`key = value`/`key: value`/`--flag value`）、
`results`（指标名+数值的日志行）、`datasets`、`environment`（seed/cuda/框架版本）、
`commands`、`steps`、`numbers`（材料全部数字表面）、`missing_reproducibility`
（seed/command/environment 中材料缺哪些）。材料不可读的文件列入 `unreadable`，不跳过不掩饰。

### 2. 成稿（写 /app/work/chapter.md）

六要素齐全，且**条件不串台**：

1. **方法步骤**：有序编号，每步写输入、操作、输出与判断条件；多步操作不得压成一句。
2. **实验设置**：训练/验证/测试分开写；硬件、软件版本、随机种子、重复次数各归其位。
3. **参数表**：Markdown 表格，`| 参数 | 取值 | 来源 |`，来源填 `文件:行号`；
   材料没有的参数写 `未报告，待作者确认`，不得填"常用默认值"。
4. **数据集与划分**：名称、版本、规模、预处理、划分比例与随机方式、各子集用途；
   版本不明就写"版本未报告"。
5. **对照实验**：基线及其版本、是否同预算同划分、评价指标与统计方式；比较结论只写
   日志里有的数值。
6. **复现与限制**：复现命令/环境/种子/数据获取方式；限制写到具体失效场景
   （"仅在单数据集评估，跨域未验证"），不写"存在一定局限"式套话。

### 3. 硬校验（必须 status=ok）
```
python /skills/weekly-skill/scripts/method_check.py --facts /app/work/facts.json \
  --draft /app/work/chapter.md --report /app/output/method_report.json
```
- `elements_missing`：六要素缺项；
- `number_not_in_source`：成稿数字未在材料出现（file:line 定位符已排除在外）；
- `param_without_source`：参数表行缺 file:line 来源且未标缺口；
- `result_unsourced`：正文指标值与任何日志结果对不上。
软提示：材料缺的复现项未在成稿标注、步骤无有序结构。逐项消除硬错后重跑。

### 4. 导出与自动组装
```
python /skills/weekly-skill/scripts/method_export.py --facts /app/work/facts.json \
  --draft /app/work/chapter.md --report /app/output/method_report.json --outdir /app/output
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --draft /app/output/result_draft.json --outdir /app/output
python /skills/weekly-skill/scripts/verify_result.py --outputs /app/output --case /input/case.json \
  --expect "chapter.md,parameters.md,reproducibility.md,clarifications.md,method_report.json"
```
交付：`chapter.md` 成稿、`parameters.md` 参数溯源表、`reproducibility.md` 复现清单
（含材料缺项）、`clarifications.md` 缺口与追问清单、`method_report.json` 校验报告。

## 异常处置

| 情形 | 处置 |
|---|---|
| 材料目录为空 | `empty_material=true`，`status: partial`，列出需要的材料类型 |
| 配置与日志数值冲突 | 两个值都列出并标注冲突文件行号，交作者裁定，不擅自取其一 |
| 参数无来源 | 标"未报告，待作者确认"，进追问清单 |
| 数据集版本不明 | 写"版本未报告"，不用常见版本顶替 |
| 文件不可读/权限不足 | 列入 `unreadable`，成稿注明覆盖范围，status 视缺失程度定 partial |
| 无运行命令 | 复现清单标缺，不编造命令 |

## 本地验证记录（自造夹具，非平台结果）

`test/material/`：config.yaml（6 参数）、train.log（4 条结果）、run.sh、notes.md（步骤/环境/基线）。
正向：六要素齐全、参数全部带 file:line、指标与日志一致，status=ok，verify 18/18。
负向：加入无来源参数 `weight_decay 0.01`、把 accuracy 改为材料外的 0.97，
`number_not_in_source`/`param_without_source`/`result_unsourced` 全部捕获。

## 最小调用示例（示意，非正式案例结果）

```text
python /skills/weekly-skill/scripts/method_prepare.py --material /input/experiment/ --out /app/work/facts.json
# 模型按六要素成稿 -> /app/work/chapter.md
python /skills/weekly-skill/scripts/method_check.py --facts /app/work/facts.json \
  --draft /app/work/chapter.md --report /app/output/method_report.json
python /skills/weekly-skill/scripts/method_export.py --facts /app/work/facts.json \
  --draft /app/work/chapter.md --report /app/output/method_report.json --outdir /app/output
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --draft /app/output/result_draft.json --outdir /app/output
```

示意输出（节选）：`result.elements_present` 含全部六项；`parameters.md` 每行如
`| batch_size | 64 | config.yaml:3 |`；`clarifications.md` 列出材料未提供的复现项。
