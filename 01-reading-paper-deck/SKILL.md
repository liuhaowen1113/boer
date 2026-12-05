---
name: paper-deck-parser
description: >
  解析科研论文 PDF 并产出可复核的结构化结果与可编辑学术 PPT。用于文献/论文 PDF 的
  文字提取、多栏阅读顺序修正、章节层级、表格行列、公式与特殊字符、图表题注、
  参考文献、扫描件 OCR 等结构化解析，以及把论文组织成带页级证据映射、演讲备注
  与真实渲染预览的可编辑演示文稿。不适合对已解析文本的纯问答，或仅微调一份
  现成 PPT 的场景。
---

# 论文解析与可编辑学术 PPT 生成

把一份科研论文 PDF 解析成「可逐条回到原文」的结构化结果，并同步产出一份可编辑的
学术演示文稿（PPT），每页保留页级证据映射、演讲备注与真实渲染预览。

## 环境事实（不可猜测）

- 输入：`/input/case.json`（含 `case_id`、材料路径、`output_contract`、任务约束）与 `/input/task.md`。
- 工作目录：`/app/work`；最终产物目录：`/app/output`。
- 本 Skill 安装目录：`/skills/weekly-skill`。脚本在 `<skill>/scripts/` 下，调用时用绝对路径
  `/skills/weekly-skill/scripts/...`；若路径不同，以本 SKILL.md 所在目录为准解析相对路径。
- 运行预算：64 次模型请求、900 秒、每次响应含推理 16384 tokens。脚本是省 token 的
  主力，一次脚本调用替代多次模型往返。
- 原始 PDF 是唯一事实依据。材料标签（领域、主题）不可当事实；读实际文件。

## 端到端流程（按序执行）

### 0. 建立契约
读 `/input/case.json` 与 `/input/task.md`，记下：
1. `case_id`；
2. `output_contract` 里要求的所有字段名（result.json 必须原样包含每个字段）；
3. 材料 PDF 的路径；
4. 任务是否要求回答问题、翻译、提取或知识结构化（按题面要求答，不擅自扩缩范围）。

### 1. 定位并核验 PDF
- 用 `file`/文件头确认是 PDF（魔数 `%PDF`），确认存在、可读、非空。
- 记录页数、是否加密（加密→进入异常处理，不暴力破解）。

### 2. 确定性提取
```
python /skills/weekly-skill/scripts/parse_pdf.py --pdf <PDF路径> --out /app/work/parse.json
```
脚本自动按 PyMuPDF → pdfplumber → pdftotext 顺序选择后端，输出逐页 block（含 bbox、
字体、字号）、分栏与阅读顺序、标题层级、表格、以及「读不出」的区域。
- 若 `meta.has_text_layer == false`（扫描件）：用 `pdf-render-tool` 逐页渲染，用 `ocr-tool`
  识别，把 OCR 文本写回后重跑或手工并入；OCR 结果必须标注来源与置信度。
- 公式/希腊字母/上下标：优先保留原文 Unicode 与原始字形文本；能判明 LaTeX 时补 LaTeX，
  否则如实标「符号未能还原」，不得用近义字符猜测补齐。

### 3. 对照渲染页核验（核得回）
- 用 `pdf-render-tool`（或 `pdftoppm`）渲染关键页为 PNG，抽查：
  - 多栏是否串栏、错行；跨栏/跨页是否错序；
  - 表格行列与单元格归属是否正确；
  - 图表题注是否贴在对应图/表上；页眉页脚是否被误并入正文。
- 修正 parse.json 后重新生成，或在最终结果里记录修正（写进 `change_log`）。

### 4. 生成可编辑学术 PPT
先确定分页方案（默认按章节切页：封面、摘要、背景/动机、方法、结果、关键表格、
关键图、讨论、结论、参考文献；可依据题面任务增删），然后：
```
python /skills/weekly-skill/scripts/build_deck.py \
  --parse /app/work/parse.json --plan /app/work/slide_plan.json \
  --out /app/output/deck.pptx
```
硬性规则：
- 16:9；正文用真实文本框、表格用真实表格单元格——**可编辑**，绝不把文字栅格成图片；
- 每页正文只放「可回到原文」的要点，不整段照抄；
- 每页底部放来源页脚（如 `来源: p.3, p.5 · block p3-b2`）；
- 每页演讲备注（notes）写完整讲稿 + 该页证据映射 + 关键原文引文（带页码/区块）；
- 中文字体缺失时用 `font-discovery` 找到可用的 CJK 字体，把字体名写入脚本参数或
  脚本内 `--font`；找不到时保留默认字体并在 result.json 记录。

### 5. 渲染真实预览
- 用 `office-renderer`（或 `soffice --headless --convert-to pdf`）把 `deck.pptx` 渲染为
  `/app/output/deck.pdf`，再转出首几页 PNG 到 `/app/output/preview/`。
- 预览用于证明 PPT 真实可渲染：检查字体缺字、表格溢出、文字越界；有越界就回改 PPT。

### 6. 写 result.json
在 `/app/output/result.json` 写结构化结果，要求：
- 顶层**原样包含** case.json 中 `output_contract` 的每个字段 + `case_id`；
- 另含标准字段（详见 `references/output_contract.md`）：`status`、`result`、`evidence`、
  `uncertainty`、`change_log`、`artifacts`；
- `status` 取值：`success` / `partial` / `failed`，并写清原因；部分完成必须说明哪些未完成；
- 关键结论必须带页码+区块+原文引文；「未报告/无法判断/材料冲突」分别如实标注，
  不得写成事实；
- 用 Python `json.dump(..., ensure_ascii=False)` + `encoding="utf-8"` 写文件（无 BOM），
  不要用会加 BOM 的工具写入。

### 7. 自查与收尾
```
python /skills/weekly-skill/scripts/verify_outputs.py --outputs /app/output --parse /app/work/parse.json
```
逐项修 FAIL。**尽早保存诚实的部分成果**：result.json 和 deck.pptx 边做边落盘，
不要在最后一刻才写；预算紧张时优先保证 result.json 完整 + deck.pptx 存在 + 至少
一张预览图，再迭代完善。

## 四个质量关（每条结果过一遍）

- **提得全**：标题/作者/单位/摘要/正文/图表题注/脚注/参考文献逐项提取；页眉页脚
  与正文分离；解码失败的 block 标 `unreadable` 而非静默丢弃。
- **排得对**：按分栏+纵坐标重排阅读顺序；通栏块（标题/摘要/跨栏图）先于分栏块；
  跨页续接标明。
- **拆得清**：章节编号层级保留；表格还原成行列（Markdown/HTML）；公式保留
  Unicode/LaTeX 与公式编号。
- **核得回**：每个结论带 `page`（1 起始）+ `block_id` 或 `bbox`；读不出的如实标原因。

## 异常处理（决策表）

| 情形 | 识别 | 处置 |
|---|---|---|
| 加密 PDF | 打开需口令 | `status: partial`，写明「需口令」，不暴力破解 |
| 无文字层扫描件 | `has_text_layer=false` | 渲染 + OCR，标注 OCR 来源与置信度 |
| 图片型表格 | 表格区无文字但有图像 | 裁剪渲染后 OCR，或如实标「图片表格未结构化」 |
| 乱码/`(cid:N)`/`\ufffd` | 字形无法解码 | block 标 `unreadable`，该区域走 OCR，不猜测 |
| 页码错乱 | 版式页码 ≠ 物理页序 | 按物理页序输出，另记 label→physical 映射 |
| 多栏误判 | 分栏与渲染不符 | 调整栏沟阈值或手动指定栏界，记入 change_log |

## 预算纪律

- 脚本一次调用完成大量机械工作；不要把整篇 PDF 文本塞进上下文——读 parse.json 的
  摘要字段，只在核验/修正时看局部。
- 优先顺序：result.json 完整 > deck.pptx 存在 > 预览图 > 更多章节细化。
- 模型请求只花在：读题、核验渲染页、修正结构、写 result.json 与备注。

## 最小调用示例（示意，非正式案例结果）

输入：`/input/paper.pdf`（假设为双栏论文，10 页）。

```text
python /skills/weekly-skill/scripts/parse_pdf.py --pdf /input/paper.pdf --out /app/work/parse.json
python /skills/weekly-skill/scripts/build_deck.py --parse /app/work/parse.json --out /app/output/deck.pptx
soffice --headless --convert-to pdf --outdir /app/output /app/output/deck.pptx
python /skills/weekly-skill/scripts/verify_outputs.py --outputs /app/output --parse /app/work/parse.json
```

示意输出（节选，已标明为示例）：

```json
{
  "case_id": "example-case",
  "status": "success",
  "result": {
    "paper": {"title": "示例论文标题", "authors": ["A. Example"], "pages": 10},
    "sections": [{"level": 1, "number": "1", "title": "Introduction", "page": 1}],
    "tables": [{"id": "T1", "caption": "示例表格", "page": 4, "rows": [["x","y"],["1","2"]]}]
  },
  "evidence": [{"ref": "T1", "page": 4, "block": "p4-b3", "quote": "示例表格标题"}],
  "uncertainty": [],
  "change_log": [{"step": "parse", "action": "extract", "note": "示例"}]
}
```

> 上例输出为接口示意，不冒充任何正式案例答案。
