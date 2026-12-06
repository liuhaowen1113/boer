---
name: paper-structured-notes
description: >
  把一篇论文读成可复核、可复用的结构化笔记：笔记骨架照论文自己的章节与论证顺序，
  论文卡片固定记录研究问题/数据/方法条件/主要发现/局限，每条关键笔记都必须能指回
  原文页码与区块，且引文必须是所引区块里真实出现的文字。用于文献精读笔记、论文卡片、
  知识点提取、跨论文对比表的整理。不适合只要一段通篇摘要、或不需要回指原文的场景。
---

# 文献总结与结构化笔记

输出四件东西：**照论文自身结构组织的分章笔记**、**统一字段的论文卡片**、
**可检索的知识点索引**、以及一份**回链校验报告**——每条笔记的引文都在脚本里
逐字核对过是否真的出现在所引区块中。

## 单命令执行（推荐）

```
python <skill_root>/scripts/run.py all --case /input/case.json --outdir /app/output
```

自动完成全部步骤；任一步失败都会记录并继续，**result.json 一定落盘**。
全流程由脚本完成，模型只需审阅校验报告与不确定性项。
`python <skill_root>/scripts/run.py selftest` 做无材料冒烟与降级验证。
下方分步流程供需要人工干预时使用。

## 环境事实（不可猜测）

- 输入：`/input/case.json`（含 `case_id`、材料路径、`output_contract`、是否要求对比等约束）
  与 `/input/task.md`；工作目录 `/app/work`，交付目录 `/app/output`。
- 本 Skill 位于 `/skills/weekly-skill`，脚本用绝对路径调用；路径不同时以 SKILL.md 所在目录为准。
- 预算：64 次模型请求 / 900 秒 / 单次响应 16384 tokens。
- 原文 PDF 是唯一事实依据；材料标签不可当事实。

## 端到端流程

### 0. 建立契约
读 `case.json` 与 `task.md`：记下 `case_id`、`output_contract` 的**每个字段名**（result.json
顶层原名出现）、材料路径、是否需要跨论文对比或指定字段。

### 1. 确定性提取（词级底座，先解决串栏）
```
python /skills/weekly-skill/scripts/pdf_words.py --pdf <PDF> --out /app/work/words.json
python /skills/weekly-skill/scripts/structure_build.py --words /app/work/words.json \
  --out /app/work/document.json
python /skills/weekly-skill/scripts/structure_to_parse.py --doc /app/work/document.json \
  --out /app/work/parse.json
```
左右栏同基线的伪整行会被拆开，跨栏行切分水平带、带内先左栏后右栏，题名/作者不进入章节序列。

### 2. 建笔记骨架（照论文结构，不用通用模板）
```
python /skills/weekly-skill/scripts/notes_build.py \
  --parse /app/work/parse.json --out /app/work/notes_skeleton.json
```
产出：
- `structure.sections`：论文自身标题序列（`section_id`/`level`/`number`/`title`/`kind`/`page`/`block`），
  `kind` 由脚本归一到 introduction/method/results/discussion/conclusion/references 等；
- `slots`：每节一个待填笔记槽（purpose/method/results/conclusion/limitations）；
- `paper_card`：五个固定字段的空壳；
- `claims`：候选句子，已带 `numeric`/`hedged`/`limitation` 标签与页码区块——填"主要发现"与
  "局限"时优先从这些里挑，不要自己另找；
- `anchor_index`：`block_id → {page, section_id, chars}`。

**不要改 `structure.order`，不要新增论文里不存在的章节。** 骨架跟着论文走，不是套模板。

### 3. 自动生成初稿，再做凝练（模型不做大部头写作）
```
python /skills/weekly-skill/scripts/notes_draft.py \
  --skeleton /app/work/notes_skeleton.json --parse /app/work/parse.json \
  --out /app/work/notes.json
```
`notes_draft.py` 用论文自己的句子填出**完整初稿**：研究问题、数据、方法条件、主要发现、
局限五个字段，各节笔记槽，以及数值型知识点；所有引文都是原文子串，**初稿即可通过
第 4 步全部硬校验**。模型的职责只剩：
1. 把各字段的原文句凝练成准确的中文笔记（保留数值、条件与限定强度，不得扩大结论）；
2. 对初稿标 `未报告` 的字段，确认原文确实未报告后再保留，并写清 `reason`；
3. 对 `possibly_under_split` 等软提示补记漏掉的要点。

即使模型不再改动，初稿也是合规交付物；不要在时间不足时重写整份 JSON。

```json
{
  "title": "论文标题",
  "section_order": ["s1", "s2", "s3"],
  "paper_card": {
    "research_question": {"text": "……", "evidence": [
      {"page": 2, "block": "p2-b5", "quote": "原文片段", "claims": ["c3"]}]},
    "data": {"text": "……", "evidence": []},
    "method_conditions": {"text": "……", "evidence": []},
    "main_findings": {"text": "……", "evidence": []},
    "limitations": {"text": "……", "evidence": []}
  },
  "sections": [
    {"section_id": "s1", "purpose": "……", "method": "", "results": "",
     "conclusion": "", "limitations": "",
     "evidence": [{"page": 2, "block": "p2-b5", "quote": "原文片段", "claims": ["c1"]}]}
  ],
  "knowledge": [
    {"key": "batch size", "value": "64",
     "evidence": [{"page": 4, "block": "p4-b2", "quote": "the batch size is 64"}]}
  ]
}
```

硬性要求：
- `quote` 必须**逐字取自**所引 `block` 的原文（脚本会做去空白、去连字断裂、统一破折号的
  子串比对），不能改写、不能拼接两块、不能凭印象写；
- `page` 必须与该 block 的真实页码一致；
- 论文卡片每个字段要么填写，要么写 `"text": "未报告"` 并在同级加 `"reason": "材料未给出…"`；
- 某节确实无可写内容时，写 `"not_reported_reason": "…"`，不要留空。

### 4. 回链校验（必须 status=ok）
```
python /skills/weekly-skill/scripts/notes_check.py \
  --skeleton /app/work/notes_skeleton.json --notes /app/work/notes.json \
  --parse /app/work/parse.json --report /app/output/notes_report.json
```
硬性（不过就 `exit 1`）：章节顺序与论文一致、不虚构章节、每条引文真的在所引区块内、
页码一致、论文卡片无空缺字段。

软性（报告但不阻断）：空节槽、知识点自相矛盾、带 `limitation`/`numeric` 标签的候选句
未被使用（通常意味着"局限"或"主要发现"写薄了）。

### 5. 生成交付物
```
python /skills/weekly-skill/scripts/notes_export.py \
  --skeleton /app/work/notes_skeleton.json --notes /app/work/notes.json \
  --report /app/output/notes_report.json --outdir /app/output --title "<论文标题>"
```
产出 `notes.md`（分章笔记 + 每条依据的页码区块引文）、`paper_card.json`/`paper_card.csv`
（一行一篇，可直接拼成跨论文对比表）、`index.json`（按区块/标签/候选句检索）。

### 6. 自动组装 result.json 并自查（不要手写）
```
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --draft /app/output/result_skeleton.json --outdir /app/output
python /skills/weekly-skill/scripts/verify_result.py --outputs /app/output \
  --case /input/case.json --expect "notes.md,paper_card.json,index.json,notes_report.json"
```
`finalize_result.py` 自动填满契约字段（`sections`/`paper_card`/`knowledge` 取自导出结果）
+ `case_id`/`status`/`evidence`/`uncertainty`/`change_log`/`artifacts`。

## 四道质量关

- **对得上**：笔记章节序列 = 论文标题序列（`structure.order` 原样保留）；不套通用摘要模板，
  保留节与节之间的承接（如"方法"里引用"引言"提出的假设）。
- **留得住**：研究问题、数据、方法条件（人数/剂量/轮次/温度/口径等前提）、主要发现、局限
  五项齐全；结论成立的前提条件单独写进 `method_conditions` 或 `limitations`。
- **找得回**：每条笔记带 `page` + `block` + 原文引文，且引文经脚本子串校验通过；
  锚点粒度到区块，不用"第 3 节"这类笼统出处。
- **用得上**：`paper_card.csv` 可直接追加成对比表；`index.json` 支持按区块和标签检索；
  知识点用 `key`/`value` 成对存放，便于下次阅读时比对冲突。

## 异常处理（决策表）

| 情形 | 识别 | 处置 |
|---|---|---|
| 加密 PDF | 需口令 | `status: partial`，写明需口令 |
| 无文字层扫描件 | `has_text_layer=false` | 渲染 + OCR 后重跑；证据标 `method: ocr` |
| 章节标题识别不到 | `sections` 为空或只有 1 节 | 脚本回退为"每页一节"；此时在 `change_log` 记明，并在笔记里改用段落级锚点 |
| 两栏被合并 | 块宽 ≥ 0.6 页宽、文本跨栏拼接 | 用 `pdf-render-tool` 核对；`notes_build` 已按 bbox 纵序分节，仍需人工确认归属 |
| 引文校验不过 | 报告 `evidence_quote_not_in_block` | 回到该 block 原文重新截取，**不要改写引文去迁就笔记** |
| 字段确实没有 | 材料未报告 | 写 `"未报告"` + `reason`，不得留空或编造 |
| 预算不足 | 未填满 | 先保 `paper_card` 五字段 + 摘要/结论两节，其余写 `not_reported_reason`，`status: partial` |

## 预算纪律

- 脚本承担提取、分节、候选句、校验、导出；模型只做"读并写笔记"与"处理校验报错"。
- 不要整篇读进上下文：先看 `claims`（已按标签筛过）和 `structure`，再按节读需要的块。
- 优先顺序：`result.json` 合规 > 校验 status=ok > 卡片五字段 > 分章笔记逐节细化。

## 最小调用示例（示意，非正式案例结果）

```text
python /skills/weekly-skill/scripts/pdf_words.py --pdf /input/paper.pdf --out /app/work/words.json
python /skills/weekly-skill/scripts/structure_build.py --words /app/work/words.json --out /app/work/document.json
python /skills/weekly-skill/scripts/structure_to_parse.py --doc /app/work/document.json --out /app/work/parse.json
python /skills/weekly-skill/scripts/notes_build.py --parse /app/work/parse.json --out /app/work/notes_skeleton.json
# 脚本生成初稿，模型只做凝练：
python /skills/weekly-skill/scripts/notes_draft.py --skeleton /app/work/notes_skeleton.json --parse /app/work/parse.json --out /app/work/notes.json
python /skills/weekly-skill/scripts/notes_check.py --skeleton /app/work/notes_skeleton.json \
  --notes /app/work/notes.json --parse /app/work/parse.json --report /app/work/notes_report.json
python /skills/weekly-skill/scripts/notes_export.py --skeleton /app/work/notes_skeleton.json \
  --notes /app/work/notes.json --report /app/work/notes_report.json --outdir /app/output
python /skills/weekly-skill/scripts/verify_result.py --outputs /app/output --case /input/case.json \
  --expect "notes.md,paper_card.json,index.json"
```

示意输出（节选，已标明为示例）：

```json
{
  "case_id": "example-case",
  "status": "success",
  "paper_card": {"research_question": "……", "data": "……",
                 "method_conditions": "……", "main_findings": "……", "limitations": "……"},
  "result": {"audit": "ok", "anchors_verified": 42, "anchors_total": 42},
  "evidence": [{"ref": "paper_card.main_findings", "page": 6, "block": "p6-b3", "quote": "……"}],
  "uncertainty": [],
  "change_log": [{"step": "build", "action": "section_assignment", "note": "……"}]
}
```

> 上例为接口示意，不冒充任何正式案例答案。
