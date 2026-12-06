---
name: paper-knowledge-graph
description: >
  从论文抽取科研实体（方法、数据集、指标、结论、局限、被引作品）与有证据支持的关系，
  处理缩写与全称的别名归一，并为每个节点和每条边绑定可回查的页码＋区块＋原文片段，
  最后导出可读图谱（JSON、Mermaid、CSV）并用真实查询演示可检索性。用于文献知识图谱
  构建、实体关系抽取、来源绑定与图谱查询。不适合只做关键词列表、或允许按常识补全论文
  未出现概念的场景。
---

# 文献知识图谱构建

从一篇论文建出**可验证的图**：每个节点、每条边都带原文锚点；关系类型与方向受固定
词表约束；别名与全称由脚本给出合并指向；交付前用真实查询证明"查得到、回得去"。

## 单命令执行（推荐）

```
python <skill_root>/scripts/run.py all --case /input/case.json --outdir /app/output
```

自动完成全部步骤；任一步失败都会记录并继续，**result.json 一定落盘**。
全流程由脚本完成，模型只需审阅校验报告与不确定性项。
`python <skill_root>/scripts/run.py selftest` 做无材料冒烟与降级验证。
下方分步流程供需要人工干预时使用。

## 环境事实（不可猜测）

- 输入：`/input/case.json`（含 `case_id`、材料路径、`output_contract`、主题范围等约束）
  与 `/input/task.md`；工作目录 `/app/work`，交付目录 `/app/output`。
- 本 Skill 位于 `/skills/weekly-skill`，脚本用绝对路径调用；路径不同时以 SKILL.md 所在目录为准。
- 预算：64 次模型请求 / 900 秒 / 单次响应 16384 tokens。
- 原文 PDF 是唯一事实依据。**不得**把常识、领域先验或"通常如此"的关系写进图里。

## 端到端流程

### 0. 建立契约
读 `case.json` 与 `task.md`：`case_id`；`output_contract` 的每个字段名（result.json 顶层原名出现）；
材料路径；主题范围；是否要求最少查询数、指定实体类型或增量更新。

### 1. 确定性提取
```
python /skills/weekly-skill/scripts/pdf_words.py --pdf <PDF> --out /app/work/words.json
python /skills/weekly-skill/scripts/structure_build.py --words /app/work/words.json --out /app/work/document.json
python /skills/weekly-skill/scripts/structure_to_parse.py --doc /app/work/document.json --out /app/work/parse.json
```

### 2. 抽取候选实体、别名与证据池
```
python /skills/weekly-skill/scripts/graph_build.py \
  --parse /app/work/parse.json --out /app/work/graph_seed.json
```
产出：
- `metadata`：题名/作者/年份/DOI 候选，各自带首页锚点；
- `candidates`：**论文里真实出现**的候选实体，按 method/dataset/metric/finding/limitation/
  cited_work 分类，每条带 `first_page`/`first_block`/`evidence_quote`；
  缩写候选带 `merge_into`，指向应被合并进的全称节点；
- `aliases`：`Full Name (ABC)` 与 `ABC (Full Name)` 两种定义式；
- `claim_pool`：句子级证据池，标注可支撑的关系类型（uses/evaluated_on/reports/
  better_than/supports/contradicts/limitation）；
- `relation_vocabulary`：允许的关系类型、元数与是否对称；
- `anchor_index`：`block_id → {page, chars}`。

候选只是**线索**，不是图。图由模型依据 `claim_pool` 里的原句建立。

### 3. 自动组装初稿，再修剪（模型不做大部头写作）
```
python /skills/weekly-skill/scripts/graph_draft.py \
  --seed /app/work/graph_seed.json --parse /app/work/parse.json \
  --out /app/work/graph.json
```
`graph_draft.py` 直接产出**可通过全部硬校验的初稿**：候选实体成节点（缩写按
`merge_into` 并入全称节点的 `aliases`）、证据跨度成边（只有句内词形能同时确定主宾语
才建边，否则不建）、并自动生成 3 条带证据的查询。模型的职责：
1. 删除弱边/错边（尤其 `cooccurrence` 级别与主宾语顺序可疑的比较边）；
2. 把查询的答案改写成通顺中文，保留数值与 `undetermined`（如未报告显著性）；
3. 对孤立节点与未使用候选给出保留或删除的理由。

`graph.json` 结构如下（初稿已按此生成，供修改时参考）：

```json
{
  "nodes": [
    {"id": "method:gnn", "type": "method", "label": "graph neural network",
     "aliases": ["GNN"],
     "evidence": [{"page": 1, "block": "p1-b2",
                   "quote": "We evaluate a graph neural network (GNN) for retrieval on WikiRet."}]}
  ],
  "edges": [
    {"id": "e5", "type": "better_than", "subject": "method:gnn", "object": "method:bert",
     "evidence_strength": "direct",
     "evidence": [{"page": 1, "block": "p1-b12",
                   "quote": "The GNN outperforms BERT by 2.1 points on WikiRet"}]}
  ],
  "queries": [
    {"question": "GNN 与 BERT 在 nDCG@10 上谁更好？",
     "answer_text": "GNN 0.412 高于 BERT 0.398，文中另述高出 2.1 个点。",
     "answer_nodes": ["method:gnn", "method:bert", "metric:ndcg10"],
     "supporting_edges": ["e5"], "undetermined": "未报告显著性检验"}
  ]
}
```

硬性规则：
- `type` 只能取 `paper/method/dataset/metric/task/finding/limitation/cited_work/author/concept`；
- 关系类型只能取 `graph_seed.json` 的 `relation_vocabulary`；非对称关系不得双向都断言；
- 缩写与全称**合并成一个节点**：`label` 用全称，`aliases` 放缩写；不要建两个节点，
  也不要把两个不同对象并成一个；
- 只有 `claim_pool` 里能支撑该关系类型的原句才可建边；仅共现就断言关系的，标
  `"evidence_strength": "cooccurrence"` 并在 `undetermined` 说明；
- `quote` 必须逐字取自所引 `block`（脚本做去空白/去连字/统一破折号后的子串比对）；
- 节点要连上边（孤立节点会被提示删除或说明理由）。

### 4. 图校核（必须 status=ok）
```
python /skills/weekly-skill/scripts/graph_check.py --graph /app/work/graph.json \
  --seed /app/work/graph_seed.json --parse /app/work/parse.json \
  --report /app/output/graph_report.json
```
硬性（不过就 `exit 1`）：schema 完整性、边端点存在、无自环、无重复 id、每条证据的
页码与引文可回查、关系类型合法且方向不冲突、无重复标签、别名不与别的节点标签撞车、
查询数 ≥ 3 且每个答案都有节点与支撑。

### 5. 导出可读图谱
```
python /skills/weekly-skill/scripts/graph_export.py --graph /app/work/graph.json \
  --seed /app/work/graph_seed.json --report /app/output/graph_report.json \
  --outdir /app/output --title "<论文标题>"
```
产出 `graph.json`（含审计）、`graph.mmd`（Mermaid，GitHub 直接渲染）、`nodes.csv`/
`edges.csv`（可并入更大图谱）、`queries.md`（查询 + 支撑证据 + 无法确定项）。

### 6. 自动组装 result.json 并自查（不要手写）
```
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --draft /app/output/result_skeleton.json --outdir /app/output
python /skills/weekly-skill/scripts/verify_result.py --outputs /app/output \
  --case /input/case.json --expect "graph.json,graph.mmd,nodes.csv,edges.csv,queries.md,graph_report.json"
```
`finalize_result.py` 自动填满契约字段（`nodes`/`edges`/`queries` 取自导出结果）
+ `case_id`/`status`/`evidence`/`uncertainty`/`change_log`/`artifacts`；
`unresolved`/`undetermined` 要写清"未报告"与"无法判断"两类。

## 四道质量关

- **抽得准**：节点对应该论文里真实出现的科研对象，且锚点落在提到它的区块；
  不把常识概念、句中主语、泛指词建成节点。
- **连得对**：关系类型与方向与原文一致；"优于/高于"是有方向比较，不能反写；
  综述性转述（"prior work compares…"）不等于本文的直接证据，需降级或标注来源。
- **对得齐**：缩写与全称合并为同一节点并用 `aliases` 记录；大小写、连字符差异归一；
  同名不同物必须分开，脚本的 `duplicate_label` / `alias_collides_with_other_node` 会拦住错并。
- **查得到、回得去**：至少 3 个真实查询，答案落到具体节点与边；每个节点与边都能给出
  页码 + 区块 + 原文片段；无法确定的关系显式写出。

## 异常处理（决策表）

| 情形 | 识别 | 处置 |
|---|---|---|
| 加密 PDF | 需口令 | `status: partial`，写明需口令 |
| 无文字层扫描件 | `has_text_layer=false` | 渲染 + OCR 后重跑；证据标 `method: ocr` |
| 缩写无定义 | 全文只有 `GNN` 无全称 | 保留 `GNN` 为 label，`aliases` 留空，在 `uncertainty` 注明未给全称 |
| 同名不同物 | 两个节点归一标签相同但指不同对象 | 用限定词区分 id（如 `method:gnn@paper1`），不合并；在 `change_log` 记明 |
| 只有共现证据 | 关系类型需要比较/因果，但原文只是并列 | 标 `evidence_strength: cooccurrence`，写进 `undetermined` |
| 引文校验不过 | `evidence_anchor` 报错 | 回原 block 重新截取引文，不改写引文迁就结论 |
| 查询无法回答 | 图里缺少必要节点 | 如实写 `undetermined`，不要为凑答案补造节点 |
| 预算不足 | 图未建完 | 先保证 ≥3 查询 + 核心 method/dataset/metric/finding，其余类型留空并说明 |

## 预算纪律

- 脚本承担提取、候选召回、别名解析、校核与导出；模型只在建图与处理报错上花请求。
- 建图时先读 `claim_pool`（已按关系类型标注），再挑需要的块核对原文，不要通读全文。
- 优先顺序：`result.json` 合规 > 校核 status=ok > 3 个查询 > 节点/边数量扩张。

## 最小调用示例（示意，非正式案例结果）

```text
python /skills/weekly-skill/scripts/parse_pdf.py --pdf /input/paper.pdf --out /app/work/parse.json
python /skills/weekly-skill/scripts/graph_build.py --parse /app/work/parse.json --out /app/work/graph_seed.json
# 模型：依据 claim_pool 建 /app/work/graph.json
python /skills/weekly-skill/scripts/graph_check.py --graph /app/work/graph.json \
  --seed /app/work/graph_seed.json --parse /app/work/parse.json --report /app/work/graph_report.json
python /skills/weekly-skill/scripts/graph_export.py --graph /app/work/graph.json \
  --seed /app/work/graph_seed.json --report /app/work/graph_report.json --outdir /app/output
python /skills/weekly-skill/scripts/verify_result.py --outputs /app/output --case /input/case.json \
  --expect "graph.json,graph.mmd,nodes.csv,edges.csv,queries.md"
```

示意输出（节选，已标明为示例）：

```json
{
  "case_id": "example-case",
  "status": "success",
  "graph": {"nodes": 18, "edges": 24, "queries": 3,
            "relation_types": {"uses_method": 6, "better_than": 2}},
  "result": {"audit": "ok", "evidence_verified": 42, "evidence_anchors": 42},
  "evidence": [{"ref": "method:gnn", "page": 2, "block": "p2-b4", "quote": "……原文……"}],
  "uncertainty": [{"target": "dataset 规模", "reason": "材料未报告", "confidence": "high"}],
  "change_log": [{"step": "build", "action": "alias_merge", "note": "GNN -> graph neural network"}]
}
```

> 上例为接口示意，不冒充任何正式案例答案。
