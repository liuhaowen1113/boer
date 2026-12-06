# 去重与合并规则

## 断言去重

以 `(subject 归一, predicate, object 归一)` 为键去重，保留首条并在 change_log 记录被合并的
`np_ref`。归一 = 小写 + 去多余空白 + 缩写映射到全称（仅当有原文定义式）。

## 主体归一

- `GNN` 与 `graph neural network`：仅当原文出现 `graph neural network (GNN)` 或
  `GNN (graph neural network)` 定义式才合并，否则保持两个主体并标 pending_review。
- 同名不同物（如两个不同的 BERT 变体）不得合并；年份/任务/来源用于区分。
- 作者自述与他人转述分开：同一结论的两个来源各自保留证据，不合并为一条。

## 计数纪律

去重不改变证据计数：`summary.candidates` 保留挖掘时的原始候选数，
`assertions` 为去重后断言数，`pending_review` 单列。三者永不互相覆盖，
使评审可以独立复算"挖了多少、断言了多少、挂起了多少"。
