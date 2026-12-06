---
name: paper-translation-qc
description: >
  把科研论文 PDF 翻译成中文（或其他目标语言），并保证四件事可核对：术语全篇一致、
  段落与原文逐段对齐不漏不重、双语对照可定位回页码与区块、数字/单位/公式/引文编号
  原样保留。用于文献翻译、双语对照阅读、术语表整理、译文校核等任务。不适合把译文
  当作摘要改写，或只翻译摘要而不要求回指原文的场景。
---

# 论文翻译与译文校核

把一份论文 PDF 翻成目标语言，并交付三类可核对产物：**逐段对齐的译文**、
**双语对照稿**、**术语表**；每条译文都能指回原文页码与区块。

本 Skill 的重心不在"译得多漂亮"，而在**译得住**：机器可查的项目（数字、公式、
引文、术语、段落覆盖）全部由脚本判定，模型只负责语言本身。

## 单命令执行（推荐）

```
python <skill_root>/scripts/run.py all --case /input/case.json --outdir /app/output
```

自动完成全部步骤；任一步失败都会记录并继续，**result.json 一定落盘**。
模型内容：分批译文写到工作目录 `translation.json` 后重跑同一命令；缺省时以骨架+缺口清单交付 partial。
`python <skill_root>/scripts/run.py selftest` 做无材料冒烟与降级验证。
下方分步流程供需要人工干预时使用。

## 环境事实（不可猜测）

- 输入：`/input/case.json`（含 `case_id`、材料路径、`output_contract`、目标语言等约束）
  与 `/input/task.md`。
- 工作目录 `/app/work`；交付目录 `/app/output`；本 Skill 位于 `/skills/weekly-skill`，
  脚本用绝对路径 `/skills/weekly-skill/scripts/...` 调用（路径不同时以 SKILL.md 所在目录为准）。
- 预算：64 次模型请求 / 900 秒 / 单次响应 16384 tokens。脚本承担全部机械劳动。
- 原文 PDF 是唯一事实依据；材料标签（领域、主题）不可当事实。

## 端到端流程

### 0. 建立契约
读 `/input/case.json` 和 `/input/task.md`，记下：`case_id`；`output_contract` 的**每个字段名**
（result.json 顶层必须原名出现）；材料 PDF 路径；目标语言（默认中文）；是否要求双语对照、
术语表、字数上限等附加约束。

### 1. 确定性提取（词级底座，先解决串栏）
```
python /skills/weekly-skill/scripts/pdf_words.py --pdf <PDF> --out /app/work/words.json
python /skills/weekly-skill/scripts/structure_build.py --words /app/work/words.json \
  --out /app/work/document.json
python /skills/weekly-skill/scripts/structure_to_parse.py --doc /app/work/document.json \
  --out /app/work/parse.json
```
词级提取后重建物理行：左右栏同基线的伪整行会被拆开（宽间隙右缘投票 + 两阶段拆分），
跨栏行切分水平带、带内先左栏后右栏。**译文质量的前提是源文不串栏**——不要用按块拼接的
文本直接翻译。可选再跑 `structure_check.py` 生成覆盖率/逐字/符号保真校验，报告一并交付。

### 2. 切分翻译单元
```
python /skills/weekly-skill/scripts/translate_prep.py \
  --parse /app/work/parse.json --out /app/work/units.json
```
得到 `units`（每条 = 一个段落/标题/题注，带 `unit_id`、`page`、`block_id`、`priority`）、
`glossary`（重复出现的候选术语）、以及 `stats.text_fixes`（脚本自动修掉的提取瑕疵）。

同时完成三件规范化，修复记录写进 `stats.text_fixes`，并在 result.json 的 `change_log` 复述：
- 连字断裂（`scienti fi c` → `scientific`）；
- 行末断词（上块以 `-` 结尾且下块小写开头时合并）；
- 噪声块（单字符残片）丢弃。

### 3. 定术语（先定后译）
读 `units.json` 的 `glossary`，删掉明显不是术语的项（如参考文献里的会议名），
为每条选定**唯一译名**，写入 `translation.json` 的 `glossary`。目标语言里惯用英文原形的
（如 `BERT`、`CRISPR`）就保留原形并在术语表标注。

### 4. 分批翻译（预算纪律的关键）
按 `priority` 分批：`high`（标题/摘要/题注）→ `medium`（正文）→ `low`（参考文献，通常不译）。

- 每批把若干 `unit_id` + `source_text` 一起给模型，要求返回 `{unit_id: 译文}` 的 JSON；
- 单批建议 6–10 个单元、总字符 ≤ 4000，避免超长响应被截断；
- 每批译完立刻写入 `translation.json` 并落盘，**不要攒到最后**；
- 预算将尽而正文未译完时：保留已译部分，把未译单元写进 result.json 的 `uncertainty`，
  `status` 记 `partial`，并在 `result.translation` 里写清覆盖率。

`translation.json` 结构：

```json
{
  "target_language": "zh",
  "glossary": [{"source_term": "graph neural network", "target_term": "图神经网络"}],
  "translations": {"u3-p5-b4": "……译文……"}
}
```

### 5. 机器校核（必须全绿再交付）
```
python /skills/weekly-skill/scripts/translate_check.py \
  --units /app/work/units.json --translation /app/work/translation.json \
  --report /app/output/translate_report.json
```
硬性检查（不过就 `exit 1`，必须修）：单元覆盖与重复、未知 `unit_id`、
数字/引文 `[n]`/公式 `$...$`/DOI/URL 是否原样保留、有无 `TODO` 之类占位符、
长正文是否原样未译。软性检查（报告但不阻断）：术语不一致、译文/原文长度比异常。
**校核报告直接写进交付目录**，让评审可以复核。

预算受限时加 `--allow-partial`：缺译记为缺口而非失败，但 `status` 必须写 `partial`。

### 6. 生成交付物
```
python /skills/weekly-skill/scripts/build_bilingual.py \
  --units /app/work/units.json --translation /app/work/translation.json \
  --report /app/output/translate_report.json --outdir /app/output
```
产出 `bilingual.md`（逐段：`unit_id` + 原文 + 译文）、`bilingual.html`（自包含双语对照表，
可直接截图/打印，不依赖外部资源）、`glossary.md`、`result_skeleton.json`。

### 7. 自动组装 result.json 并自查（不要手写）
```
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --draft /app/output/result_skeleton.json --outdir /app/output
python /skills/weekly-skill/scripts/verify_result.py \
  --outputs /app/output --case /input/case.json --units /app/work/units.json \
  --expect "bilingual.md,bilingual.html,glossary.md,translate_report.json"
```
`finalize_result.py` 自动填满 `output_contract` 的每个字段（含 `translation`、`glossary`
这类从 `result` 内层取值的字段）+ `case_id`/`status`/`evidence`/`uncertainty`/
`change_log`/`artifacts`。逐项修 FAIL。

## 四道质量关

- **术语一致**：同一源术语全篇只有一个译名；术语表列出现次数与首次位置。惯用英文原形
  的术语保留原形，不强行意译。
- **分段对齐**：每个段落单元恰好一条译文，不合并、不拆分、不漏段；段落序号与
  `unit_id` 一一对应。
- **双语对照**：`bilingual.md` / `bilingual.html` 按页分组，左侧原文右侧译文，
  每行带 `unit_id`（含页码与区块），可从译文直接跳回原文位置。
- **译文核对**：数字、单位、公式符号、引文编号、图表编号不改写、不省略；符号无法还原时
  如实标注，不猜。

## 异常处理（决策表）

| 情形 | 识别 | 处置 |
|---|---|---|
| 加密 PDF | 打开需口令 | `status: partial`，写明「需口令」，不暴力破解 |
| 无文字层扫描件 | `meta.has_text_layer=false` | `pdf-render-tool` 渲染 + `ocr-tool` 识别，OCR 文本按 `## page N` 写回后重跑；证据标 `method: ocr` |
| 两栏被合并成整行 | 单块 bbox 横跨整页宽度、文本含跨栏拼接 | 词级底座已自动拆分；仍异常时用 `pdf-render-tool` 核对并记 `change_log` |
| 连字/断词残缺 | `stats.text_fixes` 有计数 | 已在脚本内修；若仍有残缺，标 `uncertainty` |
| 公式渲染成碎片 | 提取到 `∑ ( y i − y i ̂ )` 之类 | 保留原样并标注「符号未能完整还原」，不补写 |
| 参考文献 | 章节标题为 References | 默认不译（`do_not_translate`），保留原文条目 |
| 预算不足 | 未译单元 > 0 | `status: partial`，写清覆盖率与未译范围，交付已译部分 |

## 预算纪律

- 脚本一次调用完成切分、术语候选、校核、成品生成；不要把整篇 PDF 读进上下文。
- 模型请求只花在：读题、定术语、分批翻译、处理校核报错。
- 优先顺序：`result.json` 合规 > 校核全绿 > 双语成品 > 更多段落细化。

## 最小调用示例（示意，非正式案例结果）

输入：`/input/paper.pdf`（英文双栏论文，8 页，目标语言中文）。

```text
python /skills/weekly-skill/scripts/pdf_words.py --pdf /input/paper.pdf --out /app/work/words.json
python /skills/weekly-skill/scripts/structure_build.py --words /app/work/words.json --out /app/work/document.json
python /skills/weekly-skill/scripts/structure_to_parse.py --doc /app/work/document.json --out /app/work/parse.json
python /skills/weekly-skill/scripts/translate_prep.py --parse /app/work/parse.json --out /app/work/units.json
# 模型：定术语 + 分批翻译，写入 /app/work/translation.json
python /skills/weekly-skill/scripts/translate_check.py --units /app/work/units.json \
  --translation /app/work/translation.json --report /app/output/translate_report.json
python /skills/weekly-skill/scripts/build_bilingual.py --units /app/work/units.json \
  --translation /app/work/translation.json --report /app/output/translate_report.json --outdir /app/output
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --draft /app/output/result_skeleton.json --outdir /app/output
python /skills/weekly-skill/scripts/verify_result.py --outputs /app/output --case /input/case.json --expect "bilingual.md,bilingual.html,glossary.md,translate_report.json"
```

示意输出（节选，已标明为示例）：

```json
{
  "case_id": "example-case",
  "status": "success",
  "translation": {"coverage": 1.0, "units_translated": 186, "units_to_translate": 186},
  "glossary": [{"source_term": "graph neural network", "target_term": "图神经网络", "page": 2}],
  "evidence": [{"ref": "u2-p3-b4", "page": 2, "block": "p3-b4", "quote": "……原文片段……"}],
  "uncertainty": [],
  "change_log": [{"step": "prep", "action": "text_fixes", "note": "ligature_space_joined: 3"}]
}
```

> 上例为接口示意，不冒充任何正式案例答案。
