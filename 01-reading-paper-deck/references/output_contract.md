# 输出契约（result.json 与产物）

## 顶层结构

`/app/output/result.json` 必须同时满足两类要求：

1. **原样包含** `/input/case.json` 里 `output_contract` 声明的每个字段（字段名、层级与
   类型照抄），不得改名、合并或省略；其中要求的答案/结构化字段填到对应位置。
2. **额外包含** `case_id` 与下列标准字段。

```json
{
  "case_id": "<case.json 中的 case_id>",
  "status": "success | partial | failed",
  "input": {
    "task": "<任务简述>",
    "material": "<材料 PDF 路径>",
    "pages": 10,
    "has_text_layer": true
  },
  "result": {
    "paper": {"title": "", "authors": [], "affiliations": [], "abstract": "",
              "journal": "", "doi": ""},
    "sections": [{"level": 1, "number": "1", "title": "", "page": 1, "block": "p1-b4"}],
    "tables": [{"id": "T1", "caption": "", "page": 4, "block": "p4-b3",
                "header": [], "rows": [], "markdown": ""}],
    "figures": [{"id": "F1", "caption": "", "page": 2, "block": "p2-b1", "bbox": [0,0,0,0]}],
    "formulas": [{"id": "Eq1", "latex": "", "raw": "", "page": 3, "block": "p3-b2"}],
    "references": [{"index": 1, "text": "", "page": 9}],
    "answers": [{"question": "", "answer": "",
                 "evidence": [{"page": 2, "block": "p2-b3", "quote": ""}]}]
  },
  "evidence": [{"ref": "T1", "page": 4, "block": "p4-b3", "bbox": [0,0,0,0],
                "quote": "原文片段", "method": "text_layer | ocr"}],
  "uncertainty": [{"target": "fig.2 数值", "reason": "扫描页 OCR 置信度低",
                   "confidence": "low"}],
  "change_log": [{"step": "parse", "action": "column_fix", "note": "", "time": ""}],
  "artifacts": {
    "deck_pptx": "/app/output/deck.pptx",
    "deck_pdf": "/app/output/deck.pdf",
    "previews": ["/app/output/preview/slide-1.png"],
    "parse_json": "/app/work/parse.json"
  }
}
```

## 字段规则

- `status`：全部完成用 `success`；完成部分但有缺口用 `partial`（必须在
  `uncertainty` 或 `change_log` 说明缺口）；无法产出可用结果用 `failed`。
- `evidence`：关键结论逐条给出 `page`（1 起始）、`block`（parse.json 里的 block id）
  或 `bbox`（pt 坐标），并带 `quote` 原文片段；`method` 说明来自文字层还是 OCR。
- `uncertainty`：三件事必须如实写——**未报告**（材料没写）、**无法判断**
  （写了但读不出/有歧义）、**材料冲突**（多处说法不一致，列出各处位置）。绝不把
  这三类写成事实。
- `change_log`：记录对脚本原始输出的修正（如手动改分栏、补 OCR、调阅读顺序），
  让复核者可追溯。

## 可编辑产物与预览

- `deck.pptx`：可编辑（真实文本框/表格），16:9。
- `deck.pdf`：由 pptx 真实渲染的 PDF 预览。
- `preview/*.png`：deck 前若干页渲染图，证明真实可渲染、无缺字/越界。
- 产物为二进制，独立于 result.json 是否合法而被保留；先落盘再精修。

## 最小通过标准（自查清单）

1. result.json 是合法 JSON；
2. 含 `case_id`、`status`、`result`、`evidence`、`uncertainty`、`change_log`；
3. `status` 取值合法且与内容一致；
4. `output_contract` 字段齐全；
5. deck.pptx 存在；
6. deck.pdf 或 preview PNG 至少其一存在；
7. 关键结论可回到页码/区块。
