---
name: pdf-structure-parser
description: >
  把科研 PDF 解析成可复核的结构化文档：逐词提取后重建物理行、用栏缘投票识别双栏并
  拆开同基线的左右栏行，按跨栏行切分水平带还原阅读顺序，再识别章节层级、表格行列
  与单元格、公式及编号、图表题注、参考文献、脚注与页眉页脚。所有元素带页码+bbox 锚点，
  并做词级覆盖率、逐字一致、符号保真、无重复计数的机器校验。用于文献文档解析、多栏
  阅读顺序修正、表格结构提取、公式保真与结构化输出。不适合只需要一段通篇摘要的场景。
---

# 科研 PDF 结构化解析

**脚本完成全部主结果，模型只做复核与异常处置。** 解析产物不是"一段像全文的文本"，
而是带锚点的元素序列 + 全文 Markdown + 表格结构 + 机器校验报告。

## 单命令执行（推荐）

```
python <skill_root>/scripts/run.py all --case /input/case.json --outdir /app/output
```

自动完成全部步骤；任一步失败都会记录并继续，**result.json 一定落盘**。
全流程由脚本完成，模型只需审阅校验报告与不确定性项。
`python <skill_root>/scripts/run.py selftest` 做无材料冒烟与降级验证。
下方分步流程供需要人工干预时使用。

## 环境事实（不可猜测）

- 输入：`/input/case.json`（含 `case_id`、PDF 路径、`output_contract`）与 `/input/task.md`；
  工作目录 `/app/work`，交付目录 `/app/output`。
- 本 Skill 位于 `/skills/weekly-skill`，脚本用绝对路径调用。
- 后端优先级：PyMuPDF（容器 scientific-python 通常有）→ `pdftotext -bbox-layout`（poppler）。
  两条路径产出同一 `words.json` 结构，下游完全一致。
- 预算：64 次模型请求 / 900 秒。本流程**零模型调用即可出主结果**，模型调用应 ≤3 次。

## 端到端流程（按顺序执行）

### 0. 建立契约
读 `case.json`：记 `case_id`、PDF 实际路径、`output_contract` 的字段名。不要从文件名猜内容。

### 1. 词级提取
```
python /skills/weekly-skill/scripts/pdf_words.py --pdf <PDF> --out /app/work/words.json
```
每个词一条记录 `{x0,y0,x1,y1,text}`。无文字层的页会标 `has_text_layer=false`——走第 6 步的
OCR 分支，**不要猜内容**。

### 2. 版面重建
```
python /skills/weekly-skill/scripts/structure_build.py --words /app/work/words.json \
  --out /app/work/document.json
```
- 行重组：按词垂直中心聚类成物理行；
- **串栏拆分**：左右栏同一基线的行会先被并成伪整行，脚本用"宽间隙右缘投票"定位右栏左缘，
  两阶段把伪整行拆回左右两行（正文行先拆、据此学习栏边界，再拆短标题行）；
- 表格先在未拆分行上预检测，表行按行号豁免拆分，列分隔位置不一致即终止表体；
- 阅读顺序：跨栏行（题名、摘要、跨栏表格）把页面切成水平带，**带内先左栏后右栏**；
- 元素类型：title/authors/abstract/heading(层级)/paragraph/table(单元格)/equation(编号+符号)/
  figure_caption/reference/footnote/header/footer；每个元素带页码、bbox、行号与词索引。

### 3. 机器校验（必须 status=ok）
```
python /skills/weekly-skill/scripts/structure_check.py --words /app/work/words.json \
  --doc /app/work/document.json --report /app/work/parse_report.json
```
硬校验（失败即 `exit 1`，需回到第 2 步排查）：词覆盖率 ≥0.98 且未覆盖词全部带坐标登记、
元素文本与原文行**逐字一致**（仅允许断字还原）、无词被两个元素重复计入、页码不回退、
希腊字母与数学符号多重集一致、表格行数一致。
软提示：题名/作者/摘要/章节/参考文献缺失、表格行宽不齐（合并单元格无法仅凭几何判定）。

### 4. 导出交付物（全部进 /app/output）
```
python /skills/weekly-skill/scripts/structure_export.py --doc /app/work/document.json \
  --report /app/work/parse_report.json --outdir /app/output
cp /app/work/document.json /app/work/parse_report.json /app/output/
```
- `document.md`：阅读顺序全文，标题层级、Markdown 表格、公式原样+编号、题注、参考文献；
  每个元素附 `<!-- 元素id · 页码 -->` 锚点注释；页眉页脚脚注单独归类，未归类词如实列出；
- `document.json`：完整结构化文档（含每词索引，供下游逐字复核）；
- `tables.md`：表格行列与单元格 bbox、行宽不齐标记；
- `anchors.json`：元素 id → 页码/bbox/文本预览；
- `parse_report.json`：校验报告，随交付物一起给评审。

### 5. 自动组装 result.json 并复核
```
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --draft /app/output/result_draft.json --outdir /app/output
python /skills/weekly-skill/scripts/verify_result.py --outputs /app/output \
  --case /input/case.json --expect "document.md,tables.md,anchors.json,parse_report.json"
```
`finalize_result.py` 从 `case.json` 的 `output_contract` 自动填满所有契约字段 +
`case_id`/`status`/`evidence`/`uncertainty`/`change_log`/`artifacts`。**不要手写 result.json。**

### 6. 异常分支（决策表）

| 情形 | 识别 | 处置 |
|---|---|---|
| 加密 PDF | `meta.encrypted=true` | `status: partial`，写明需口令，已提取部分照常交付 |
| 无文字层扫描件 | `has_text_layer=false` | 用容器 `pdf-render-tool` 渲染 + `ocr-tool` 识别后再跑本流程；OCR 不可用则该页在 `uncertainty` 标注"无文字层，未识别"，不猜内容 |
| 乱码字体 | 警告 `undecodable glyph` | 该行进 `unreadable`，标原因；不靠上下文补字 |
| 三栏及以上 | 栏缘投票只识别主双栏 | 多余栏会并入右栏，`uncertainty` 标注版式超出当前能力 |
| 表格行宽不齐 | 报告 `table_ragged` | 原样保留并在 `uncertainty` 写明合并单元格未判定 |
| 图片型表格/公式 | 区域无文字 | 记为不可读区域，标注页码位置，不编造内容 |
| 页码错乱 | 页脚页码与物理页序不一致 | 以物理页序为准，页脚文本原样保留并注明 |

### 7. 模型该做什么（≤3 次调用）
1. 读 `parse_report.json`，确认 status=ok；若失败，按报告回到对应步骤；
2. 对软提示逐项判定：是真的缺失还是检测漏了，写进 `uncertainty`；
3. 需要时用 `pdf-render-tool` 渲染 1–2 页核对双栏拆分与表格归属（**不要通读全文**）。

禁止：手写或"润色"解析文本（verbatim 校验会判失败）、凭领域知识补齐未识别内容、
把 `uncertainty` 留空当完成。

## 本地验证记录（自造夹具，非平台结果）

`test/fixture_twocol.pdf`：2 页双栏，含跨栏题名/摘要/表格、1 与 1.1 层级、公式 (1)（希腊字母）、
图题注、脚注、页眉页脚、断字、参考文献。
实测：词覆盖 100%、逐字一致 30/30、符号零丢失、表格 3×3 单元格正确、章节 5 级、
阅读顺序左栏→右栏正确；篡改文本/删元素/重复计词三类缺陷均被校验捕获。
边界夹具：三栏（给出 third-column 不确定性，不静默并栏）、纯图扫描件（status=partial，
标注需 OCR）、跨页表格（分别成表并注明可能为续表）。
方法细节与已知边界见 `references/layout-method.md`，交付核对与真实失败模式见
`references/runbook.md`。

## 最小调用示例（示意，非正式案例结果）

```text
python /skills/weekly-skill/scripts/pdf_words.py --pdf /input/paper.pdf --out /app/work/words.json
python /skills/weekly-skill/scripts/structure_build.py --words /app/work/words.json --out /app/work/document.json
python /skills/weekly-skill/scripts/structure_check.py --words /app/work/words.json \
  --doc /app/work/document.json --report /app/work/parse_report.json
python /skills/weekly-skill/scripts/structure_export.py --doc /app/work/document.json \
  --report /app/work/parse_report.json --outdir /app/output
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --draft /app/output/result_draft.json --outdir /app/output
```

示意输出（节选，已标明为示例）：

```json
{
  "case_id": "example-case",
  "status": "success",
  "document": {"title": "……", "pages": 12, "tables": [{"id": "T4-1", "rows": 6, "cols": 4}]},
  "result": {"audit": "ok", "coverage": 0.998, "verbatim_ok": 812, "verbatim_checked": 812},
  "evidence": [{"element": "p4-e9", "page": 4, "bbox": [48, 220, 280, 260], "quote": "……原文……"}],
  "uncertainty": [{"target": "表 T4-1 合并单元格", "reason": "行宽不齐，几何无法判定", "confidence": "high"}]
}
```
