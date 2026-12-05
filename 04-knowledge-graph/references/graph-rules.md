# 图谱校验规则与别名口径

## 校验项

| 检查 | 级别 | 判据 |
|---|---|---|
| `node_schema` / `edge_schema` | 硬 | 节点需 id/type/label/evidence；边需 id/type/subject/object/evidence；type 在允许集合内 |
| `duplicate_node_id` / `duplicate_node_label` | 硬 | id 唯一；归一化标签唯一（两个节点不能自称同一对象） |
| `alias_collides_with_other_node` | 硬 | 某节点的 alias 不得等于另一节点的 label——这是"错误合并"的典型来源 |
| `dangling_edge_endpoint` / `self_loop` | 硬 | 边端点必须存在；不允许自指 |
| `evidence_anchor` | 硬 | 每条证据的 block 存在、page 与 block 真实页码一致、quote 是该 block 的子串 |
| `relation_direction` | 硬 | 非对称关系不得双向都断言；对称关系不得重复成环 |
| `query_support` | 硬 | 查询 ≥ 3（可配），每个 answer_nodes 存在且有边或证据支撑 |
| `isolated_nodes` | 软 | 无边节点，通常是从未被使用的候选 |
| `cooccurrence_evidence` | 软 | 仅凭共现断言的边，需在 `undetermined` 说明 |

## 引文比对的口径

比对前做四项归一化：连字断裂（`scienti fi c` → `scientific`）、破折号统一为 `-`、
弯引号转直引号、连续空白压缩并忽略大小写。之后要求 `quote` 是 block 文本的**连续子串**。

不做模糊匹配、不做同义匹配。理由是：允许模糊匹配就等于允许模型"大致引用"，而
"回得去"要证明的正是逐字可查。改写过的句子必须回到 block 取原句。

## 别名归一的口径

优先级：**全称作 label，缩写进 aliases**。`graph_build.py` 从两种定义式召回：

- `Full Name (ABC)`；
- `ABC (Full Name)`。

召回后会裁掉定义句的引导词（`We evaluate a` / `Prior work compares` 之类），
避免把句子主语当成术语（早期版本会产出 `GNN ← "We evaluate a graph neural network"`）。

若缩写与全称都成为候选，缩写候选带 `merge_into: <全称>`，建图时应合并为一个节点。
若论文从未给出全称（只出现 `GNN`），保留缩写为 label、`aliases` 留空，并在
`uncertainty` 写明"材料未给出全称"——**不要凭领域常识补一个全称**。

同名不同物（如两篇论文各有一个 `BERT`）用限定后缀区分 id，不合并，并在 `change_log` 记明。

## 已知边界

- `graph_build.py` 的候选召回是**上下文规则**（数据集介词、指标词表、缩写模式），
  目标是高召回、可解释，不是高精度；候选不等于图，最终取舍由建图步骤决定。
- 两栏论文经 pdftotext 兜底提取时，同一基线的左右栏可能被合并成整行块，导致一句话里
  混入另一栏的文字。凡 `meta.backend == "pdftotext"` 且块宽 ≥ 0.6 页宽，都要用
  `pdf-render-tool` 渲染该页核对后再引用。
- Mermaid 图在节点超过约 40 个时会变得不可读；此时以 `nodes.csv`/`edges.csv` 为主，
  Mermaid 只画核心子图。

## 本地验证记录

`synthetic fixture`（`test/fixture_graph.pdf`，单栏 1 页，含 2 处缩写定义、1 个数据集、
2 个指标、1 条比较结论、1 条局限、3 条引用）：

- 候选召回：10 条（method 4 / dataset 1 / metric 2 / cited_work 3），2 组别名，
  且正确给出 `merge_into` 指向；
- 人工建图 10 节点 9 边 3 查询：`status=ok`，19/19 锚点通过，`exit 0`；
- 注入 7 类缺陷（重复标签、别名撞车、悬空端点、伪造引文、双向断言、自环、查询不足）：
  全部被捕获，`exit 1`；
- `verify_result.py --expect "graph.json,graph.mmd,nodes.csv,edges.csv,queries.md"`：23/23 通过。

该 fixture 是自造测试材料，不是平台案例，也不冒充平台结果。
