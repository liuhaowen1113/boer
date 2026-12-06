---
name: academic-polish-guard
description: >
  中英文学术文本润色，并且守住润色不该动的东西：先登记原稿中的数值、单位、引用编号、
  图表指向、限定词强度、否定与量词范围、缩写定义，改写后逐项比对；每一处实际发生的
  差异都必须有「原文/改文/类型/理由」的登记，未登记的改动与登记了但没发生的改动都会
  被判失败。用于论文、摘要、学位论文、基金申请书、审稿回复的语言润色与术语统一。
  不适用于需要改写内容、补实验、重写论证的场景。
---

# 学术语言润色（带语义保持守卫）

润色的失败方式通常不是改得不够，而是**改坏了**：限定词消失、数值被顺手改掉、引用编号
错位、术语全篇漂移。本 Skill 把"不许动的东西"先登记成不变量，再把每一处改动登记成可
复核的条目，两条都过才交付。

## 单命令执行（推荐）

```
python <skill_root>/scripts/run.py all --case /input/case.json --outdir /app/output
```

自动完成全部步骤；任一步失败都会记录并继续，**result.json 一定落盘**。
模型内容：润色全文写到工作目录 `polished.md` 后重跑同一命令；缺省时交付原稿与不变量审计并标 partial。
`python <skill_root>/scripts/run.py selftest` 做无材料冒烟与降级验证。
下方分步流程供需要人工干预时使用。

## 环境事实（不可猜测）

- 输入：`/input/case.json`（含 `case_id`、材料路径、`output_contract`、目标文体等）与
  `/input/task.md`；工作目录 `/app/work`，交付目录 `/app/output`。
- 本 Skill 位于 `/skills/weekly-skill`，脚本用绝对路径调用；路径不同时以 SKILL.md 所在目录为准。
- 预算：64 次模型请求 / 900 秒 / 单次响应 16384 tokens。
- 原文是唯一事实依据；润色不得引入原文没有的内容、数据或结论。

## 端到端流程

### 0. 建立契约
读 `case.json` 与 `task.md`：`case_id`；`output_contract` 每个字段名；材料路径；
**目标文体**（期刊论文 / 摘要 / 学位论文 / 基金申请 / 审稿回复 / 中文论文）——文体决定
语域，不同文体不能套同一套改法。

### 1. 登记不变量（改之前先做）
```
python /skills/weekly-skill/scripts/polish_audit.py --text /app/work/draft.md \
  --out /app/work/audit.json --genre abstract
```
产出：
- `invariants`：数值+单位、引用标记（`[1]`、`(Smith, 2020)`、`\cite{}`）、图表指向
  （`Fig. 2`/`表 1`）、限定词（按 strong_hedge/tentative/conditional 分级）、否定、量词、缩写定义；
- `style_issues`：可枚举的问题清单（冗赘短语、名词化、被动密集、there-be、空泛开头、
  绝对化表述、搭配错误、直译腔），带句号定位；
- `terminology`：同一术语的大小写/拼写变体；
- `sentences`：编号句子——改动登记以句为单位。

### 2. 改写（模型的主要工作）
输出 `/app/work/polished.md`（纯正文，不含说明），然后**用脚本生成变更登记**：
```
python /skills/weekly-skill/scripts/polish_diff.py --source /app/work/draft.md \
  --polished /app/work/polished.md --audit /app/work/audit.json \
  --out /app/work/changes.json --genre abstract
```
`polish_diff.py` 逐句对齐真实差异，自动登记 before/after/type/reason（含具体替换词对），
"改动必须登记、登记必须真实"由构造保证。模型只需审订 reason 是否准确表达了修改意图。
登记结构：

```json
{
  "genre": "abstract",
  "changes": [
    {"id": "c1",
     "before": "In order to investigate the effect of X on Y, we do an experiment with Z.",
     "after": "To examine how X affects Y, we ran an experiment with Z.",
     "type": "wordy_phrase+collocation",
     "reason": "「In order to」压缩为「To」；「do an experiment」搭配不成立，改为「ran an experiment」；名词化「the effect of…on…」改为动词。实验对象与数据集未改动。",
     "invariants_checked": ["缩写首次定义保留", "数据集名保留"]}
  ]
}
```

硬性要求：
- **只改语言，不改内容**：不增删事实、不换数据、不改因果与相关性的区别、不动否定范围；
- **限定强度不降**：原文 `may/suggest/indicate/可能/提示` 不能改成 `will/prove/证明`；
  可以加强（`proves` → `suggests` 是降调，允许且鼓励）；
- **数值、单位、引用编号、图表编号原样保留**，措辞可变、符号不可变；
- **一处改动一条登记**：同一句里改了两处语言问题，可写两条，`before`/`after` 写该处上下文；
- `reason` 必须说明"改掉了什么错误/为什么更符合文体"，不能只写"更通顺"。

### 3. 守卫校验（必须 status=ok）
```
python /skills/weekly-skill/scripts/polish_verify.py --source /app/work/draft.md \
  --polished /app/work/polished.md --audit /app/work/audit.json \
  --changes /app/work/changes.json --report /app/output/polish_report.json
```
硬性（不过就 `exit 1`）：
- 数值/单位、引用、图表指向、否定、量词的多重集必须一致（丢一个、加一个都判失败）；
- 限定词数量不得减少、总强度不得降低；
- 缩写首次定义不得消失；
- **实际改动必须被登记**：逐句对齐后凡是文本有差异的句子，都要有对应登记；
- **登记必须真实**：找不到对应差异的登记条目判失败（防止凑数）；
- 不得新增原文没有的句子。

软性提示：原稿被标出的问题仍有残留、篇幅比偏离、句数大幅减少、术语仍不统一。

### 4. 导出并自动组装 result.json
```
python /skills/weekly-skill/scripts/polish_export.py --source /app/work/draft.md \
  --polished /app/work/polished.md --audit /app/work/audit.json \
  --changes /app/work/changes.json --report /app/output/polish_report.json \
  --outdir /app/output --title "<稿件标题>"
```
产出 `polished.md`（正文 + 修改清单表）、`changes.csv`（可并入审稿台账）、
`terminology.md`（缩写与术语口径）、`compare.md`（逐句对照与相似度）。

### 5. 自动组装 result.json 并自查（不要手写）
```
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --draft /app/output/result_skeleton.json --outdir /app/output
python /skills/weekly-skill/scripts/verify_result.py --outputs /app/output \
  --case /input/case.json --expect "polished.md,changes.csv,compare.md,polish_report.json" \
  --evidence-mode text
```
`finalize_result.py` 自动填满契约字段（`polished_text`/`changes` 取自导出结果）
+ `case_id`/`status`/`evidence`/`uncertainty`/`change_log`/`artifacts`。
`evidence` 用 `before`/`after`/`type`/`quote`（润色任务的"证据"是改动本身）。

## 四道质量关

- **改得对**：真改掉语法/搭配/标点/用词错误。把"discuss about"改成"discusses regarding"
  只是换了个错法——`style_issues` 的 before/after 对比会显示是否真的减少。
- **说得像**：符合目标文体语域；术语全篇统一（`terminology.md` 列出原稿的变体，润色后应归一）；
  缩写首次出现写「全称 (缩写)」，其后统一用缩写。
- **没改坏**：数值、单位、引用、图表指向、否定范围、量词范围、限定强度全部守恒；
  因果不写成相关，相关不写成因果。
- **讲得清**：每处改动有原文、改文、类型、理由；改动总量与实际差异一一对应，不多不少。

## 异常处理（决策表）

| 情形 | 识别 | 处置 |
|---|---|---|
| 无文字输入（图片/扫描） | 材料不可读 | `status: partial`，说明需要可复制文本 |
| 原文本身有事实错误 | 数值自相矛盾 | **不改事实**，在 `uncertainty` 标出，交由作者处理 |
| 需要改结论强度 | 原文 `proves` 但证据不足 | 可降调为 `suggests`（增强限定），并登记 |
| 引用编号需重排 | 增删引用 | 润色不重排引用；如需增删，改为写作任务 |
| 术语有多种合理写法 | 领域内并用 | 择一并全篇统一，在 `terminology.md` 记明选择 |
| 守卫报 `undeclared_change` | 有改动没登记 | 补登记；若改动无必要则回退该处 |
| 守卫报 `change_not_found_in_text` | 登记了没发生的改动 | 删除该条，不要为了凑条数保留 |
| 预算不足 | 未润完 | 先保证已改部分全部登记且守卫通过，其余在 `uncertainty` 说明未覆盖范围 |

## 预算纪律

- 脚本承担不变量登记、逐句对齐、守卫校验与导出；模型只做"判断怎么改、写理由"。
- 不要通读全文反复重写：先看 `style_issues` 定位，逐句改，改完立刻跑守卫。
- 优先顺序：`result.json` 合规 > 守卫 status=ok > 不变量守恒 > 风格问题清零。

## 最小调用示例（示意，非正式案例结果）

```text
python /skills/weekly-skill/scripts/polish_audit.py --text /app/work/draft.md \
  --out /app/work/audit.json --genre abstract
# 模型：改写成 /app/work/polished.md，并登记 /app/work/changes.json
python /skills/weekly-skill/scripts/polish_verify.py --source /app/work/draft.md \
  --polished /app/work/polished.md --audit /app/work/audit.json \
  --changes /app/work/changes.json --report /app/output/polish_report.json
python /skills/weekly-skill/scripts/polish_export.py --source /app/work/draft.md \
  --polished /app/work/polished.md --audit /app/work/audit.json \
  --changes /app/work/changes.json --report /app/output/polish_report.json --outdir /app/output
python /skills/weekly-skill/scripts/verify_result.py --outputs /app/output \
  --case /input/case.json --expect "polished.md,changes.csv,compare.md" --evidence-mode text
```

示意输出（节选，已标明为示例）：

```json
{
  "case_id": "example-case",
  "status": "success",
  "polished_text": "……润色后正文……",
  "changes": [{"id": "c1", "before": "……", "after": "……",
               "type": "wordy_phrase", "reason": "……"}],
  "result": {"audit": "ok", "changed_sentences": 4, "declared_changes": 4,
             "invariants": {"numbers": {"draft": 8, "polished": 8},
                            "citations": {"draft": 3, "polished": 3},
                            "hedges": {"draft": 2, "polished": 2}}},
  "evidence": [{"ref": "c1", "before": "……", "after": "……", "type": "wordy_phrase"}],
  "uncertainty": [{"target": "统计显著性表述", "reason": "原文未给检验方法", "confidence": "high"}]
}
```

> 上例为接口示意，不冒充任何正式案例答案。
