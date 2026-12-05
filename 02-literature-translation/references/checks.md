# 校核规则与已知边界

## translate_check.py 判什么

| 检查 | 级别 | 判据 | 典型触发 |
|---|---|---|---|
| `unit_coverage` | 硬 | 每个非 `do_not_translate` 单元都有非空译文 | 漏译整段 |
| `unknown_unit_id` | 硬 | 译文里的 id 必须存在于 units.json | 手工拼错 id |
| `protected_span_lost` | 硬 | 数字（含小数/千分位）、`[n]`/`[n-m]` 引文、`$...$` 公式、DOI、URL 原样保留 | 12.5% 译成 12%、丢掉 [2-3] |
| `placeholder_text` | 硬 | 不含 TODO/TBD/待译/XXX/??? | 交付前忘记替换 |
| `untranslated_copy` | 硬 | 长正文（>40 字符）译文不得与原文完全相同 | 整段未译 |
| `term_inconsistency` | 软 | 术语表中已定译名的术语，在其每次出现处都应使用同一译名 | 同一术语两种译法 |
| `length_ratio_outlier` | 软 | 非空白字符数比值落在 [0.12, 2.6] | 漏译半句或扩写 |

软性问题不阻断交付，但必须在 result.json 的 `uncertainty` 或 `result` 中说明处理方式。

## 数字判定的归一化

比较前会去掉数字中的逗号与空格，因此 `1,000` 与 `1 000` 视为同一数字；`12.5` 与 `12` 不同。
中文全角数字仍需写成半角才可匹配。

## 提取后端的边界

`parse_pdf.py` 按 PyMuPDF → pdfplumber → pdftotext 顺序降级，实际后端记在
`parse.json` 的 `meta.backend`：

- **PyMuPDF / pdfplumber**：block 按栏切分，bbox 可靠，分栏与阅读顺序可直接使用。
- **pdftotext（兜底）**：同一基线上的左右两栏文字可能被合成一个 block，表现为
  bbox 横跨整页宽度、文本出现跨栏拼接。此时必须用 `pdf-render-tool` 渲染该页对照，
  按 bbox 手工切分单元，并把处理写进 `change_log`。

这是已知限制，不是偶发失败：凡是 `meta.backend == "pdftotext"` 且某块宽度 ≥ 0.6 页宽，
都应当对照渲染页确认。

## 术语表的口径

- 候选术语由「缩写 / 重复多词短语 / 连字符复合词」三条规则召回，只做**候选**；
  最终译名由模型决定，脚本不猜。
- 参考文献里出现的会议名、期刊名会被误召回（如 `Test Conf`），应在写入
  `translation.json` 的 `glossary` 前删除，或直接把译名设为原文。
- 目标语言惯用英文原形的术语（`BERT`、`CRISPR`、`scRNA-seq`）保留原形，
  术语表两列相同即可。

## 本地验证记录

`synthetic fixture`（本仓库 `test/fixture_translation.pdf`，1 页双栏、10 个单元、
3 个候选术语）上的实测结果：

- 故意有缺陷的译文：捕获 `unknown_unit_id` / `missing_units` / `protected_span_lost` ×3 /
  `placeholder_text` / `term_inconsistency` ×2 / `length_ratio_outlier`，退出码 1；
- 修正后的译文：`status=ok`、`coverage=1.0`、退出码 0；
- `verify_result.py` 对该次运行 20/20 通过。

该 fixture 是自造的测试材料，不是平台案例，也不冒充平台结果。
