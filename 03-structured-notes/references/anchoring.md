# 回链校验规则与边界

## 为什么引文要逐字比对

"每条笔记能指回原文"如果只写成一句话，无法核验。`notes_check.py` 把它变成机器判定：
每条 `evidence` 的 `quote` 必须是指定 `block` 原文的子串，`page` 必须与该 block 的真实
页码一致。这样"找得回"就不再是自述，而是可复现的通过/不通过。

比对前做四项归一化，避免因排版细节误判：

1. 连字断裂：`scienti fi c` → `scientific`（同 `fl`/`ffi`/`ffl`/`ff`）；
2. 破折号：`−`(U+2212)、`–`(U+2013)、`—`(U+2014) 统一为 `-`；
3. 弯引号 `‘’“”` → 直引号；
4. 连续空白压缩为一个空格，并忽略大小写。

不做的事情：不做同义改写匹配、不做模糊匹配。引文必须是原文，改写过的句子会被判失败——
这是有意设计，因为"贴着原文写笔记"本身就是要考察的能力。

## 章节归属怎么算

`notes_build.py` 先按阅读顺序收集标题，再用 **bbox 纵序**把每个块归到它上方最近的标题，
而不是简单地"按阅读顺序往后挂"。

原因：两栏论文经 pdftotext 兜底提取时，同一基线的左右两栏可能被合并成一个横跨整页的
block；这种块在阅读顺序里会被排到标题之前，于是"往后挂"的算法会把正文全部算到第一个
章节标题之外。按纵序归属即使在这种退化情况下也能给出可用的近似。

**已知边界**：横跨整页的合并块本质上是多段文字的拼接，它只能被归到一个章节，必然有偏差。
凡 `meta.backend == "pdftotext"` 且块宽 ≥ 0.6 页宽，都应当用 `pdf-render-tool` 渲染该页
人工核对章节归属，并把核对结果写进 `change_log`。

## 硬性 vs 软性

| 检查 | 级别 | 触发后果 |
|---|---|---|
| `structure_reordered` / `structure_invented_sections` / `structure_missing` | 硬 | 笔记骨架偏离论文，退回重写章节序列 |
| `evidence_quote_not_in_block` | 硬 | 回到 block 原文重新截取引文 |
| `evidence_page_mismatch` | 硬 | 改正页码（不改正会连带使引文定位失效） |
| `evidence_block_missing` | 硬 | 引用了不存在的 block id |
| `paper_card_incomplete` | 硬 | 补写字段或标 `未报告` + `reason` |
| `empty_section_slots` | 软 | 补写或加 `not_reported_reason` |
| `knowledge_conflict` | 软 | 同一 key 两个值，需判定哪个正确或拆成两条 |
| `limitation_claims_unused` / `numeric_claims_unused` | 软 | 候选句里带数字/局限标记的句子没用上，通常意味着发现或局限写薄了 |

## 本地验证记录

`synthetic fixture`（`test/fixture_translation.pdf`，1 页双栏，6 节、5 个笔记槽、
6 条候选句）上的实测：

- 人工填写的笔记：`status=ok`，13/13 锚点通过，卡片 5/5 字段，`exit 0`；
- 故意构造的缺陷笔记（伪造引文、页码错、字段空、章节乱序、知识点矛盾）：5 类全部被捕获，
  `exit 1`；
- `verify_result.py --expect "notes.md,paper_card.json,paper_card.csv,index.json"`：21/21 通过。

该 fixture 是自造测试材料，不是平台案例，也不冒充平台结果。
