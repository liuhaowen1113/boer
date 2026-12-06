---
name: nanopublication-builder
description: >
  把论文里的结论拆成单一可判断真假的断言，为每条断言绑定最小证据片段与原文位置，
  并输出 assertion/provenance/pubinfo 三图结构的 nanopublication（TriG、JSON-LD、N-Triples），
  标识由断言内容哈希决定、可被下游重新计算校验。用于 nanopublication 生成、断言拆解、
  证据绑定、来源元数据与结构化导出。不适合把整段结论塞进一个字段、或无法给出原文位置的场景。
---

# Nanopublication 构建

一段结论 → 若干条**各自可判断真假**的断言；每条断言 → **最小充分证据片段**＋页码区块；
每条记录 → 完整的"论文—作者—年份—版本—许可"链路；导出 → 下游程序可直接解析的三图结构。

## 单命令执行（推荐）

```
python <skill_root>/scripts/run.py all --case /input/case.json --outdir /app/output
```

自动完成全部步骤；任一步失败都会记录并继续，**result.json 一定落盘**。
全流程由脚本完成，模型只需审阅校验报告与不确定性项。
`python <skill_root>/scripts/run.py selftest` 做无材料冒烟与降级验证。
下方分步流程供需要人工干预时使用。

## 环境事实（不可猜测）

- 输入：`/input/case.json`（含 `case_id`、材料路径、`output_contract`）与 `/input/task.md`；
  工作目录 `/app/work`，交付目录 `/app/output`。
- 本 Skill 位于 `/skills/weekly-skill`，脚本用绝对路径调用；路径不同时以 SKILL.md 所在目录为准。
- 预算：64 次模型请求 / 900 秒 / 单次响应 16384 tokens。
- 原文 PDF 是唯一事实依据；作者、年份、版本、许可若材料未给出，写"未报告"，不猜。

## 端到端流程

### 0. 建立契约
读 `case.json` 与 `task.md`：`case_id`；`output_contract` 每个字段名（result.json 顶层原名出现）；
材料路径；是否指定序列化形态、最少断言数、是否要求去重或版本对齐。

### 1. 确定性提取
```
python /skills/weekly-skill/scripts/pdf_words.py --pdf <PDF> --out /app/work/words.json
python /skills/weekly-skill/scripts/structure_build.py --words /app/work/words.json --out /app/work/document.json
python /skills/weekly-skill/scripts/structure_to_parse.py --doc /app/work/document.json --out /app/work/parse.json
```

### 2. 拆断言（粒度是本任务的核心）
```
python /skills/weekly-skill/scripts/np_prep.py --parse /app/work/parse.json --out /app/work/np_seed.json
```
每个候选带：`asp_id`、`page`、`block`、`evidence_quote`（**最小片段**，即该从句本身）、
`source_sentence`（上下文）、`conditions`（必须随断言一起保留的适用范围，如 `on WikiRet`、
`under 30 epochs`）、`predicate_hint` 与判定理由、`atomicity`。

拆解规则（脚本已实现，模型需复核）：分号、`while/whereas/but`、以及**并列的两个测量值**
（`0.87 for the GNN and 0.85 for BERT` → 两条）都会拆开；条件短语在系动词或并列处截断，
避免把测量值当条件。

### 3. 自动初稿 + 审订（写 `/app/work/nanopubs.json`）
```
python /skills/weekly-skill/scripts/np_draft.py --seed /app/work/np_seed.json \
  --parse /app/work/parse.json --out /app/work/nanopubs.json
```
`np_draft.py` 只对**主宾由原句词形确定**的候选生成断言（better_than / reports_value /
uses_method / trained_on / evaluated_on / limits），其余进 `pending_review` 并注明理由——
不确定的关系不编造。模型职责：审订断言、把 `pending_review` 中确实可判定的补齐、
保持 `pending_review` 不进入断言集。结构如下：

```json
{
  "nanopubs": [
    {
      "np_ref": "np1-better-than",
      "assertion": [
        {"subject": "graph neural network", "predicate": "better_than", "object": "BERT",
         "conditions": ["on WikiRet"],
         "strength": "direct",
         "evidence": [{"page": 1, "block": "p1-b12",
                       "quote": "The GNN outperforms BERT by 2.1 points on WikiRet"}]}
      ],
      "provenance": {"source": "doi:10.xxxx/yyy",
                     "title": "论文标题",
                     "authors": ["A. Example", "B. Coauthor"],
                     "year": 2026, "version": "v1"},
      "pubinfo": {"license": "https://creativecommons.org/licenses/by/4.0/",
                  "created": "2026-12-06", "creator": "<你的标识>", "version": "v1"}
    }
  ]
}
```

硬性规则：
- **一条断言只放一个三元组**；`object` 里不得再出现 `and`/`;`/`，` 把两个发现捆在一起；
- `evidence.quote` 必须逐字取自所引 `block`（脚本做去空白、去连字断裂、统一破折号后的子串比对）；
  片段要**最小充分**：够判断这条断言真假即可，不要整段照抄；
- `conditions` 记录适用范围（数据集、条件、口径），原文有限定就必须带上；
- `provenance` 五个字段齐全：`source`/`title`/`authors`/`year`/`version`；`source` 优先 DOI，
  其次 arXiv/URL；材料给不出就写 `"unreported"` 并在 `uncertainty` 说明；
- `pubinfo` 三个字段齐全：`license`/`created`（ISO 日期）/`creator`；
- 同一断言不得重复出现两条（脚本按断言内容去重）。

### 4. 渲染三图（确定性标识）
```
python /skills/weekly-skill/scripts/np_render.py --nanopubs /app/work/nanopubs.json \
  --parse /app/work/parse.json --outdir /app/output
```
产出 `nanopubs.trig`（命名图 + 前缀）、`nanopubs.jsonld`、`nanopubs.nt`、`manifest.json`。

标识方案（人为约定，**不冒充已注册的 nanopub**）：
- `urn:nanopub:<sha256-24>`：由断言内容哈希得出，改动断言即可被察觉；
- `urn:nanopub:<hash>:assertion | :provenance | :pubinfo`：三个子图；
- `urn:paper-entity:<slug>`、`urn:relation:<name>`：本地词表。

### 5. 校核（必须 status=ok）
```
python /skills/weekly-skill/scripts/np_check.py --nanopubs /app/work/nanopubs.json \
  --parse /app/work/parse.json --trig /app/output/nanopubs.trig \
  --report /app/output/np_report.json
```
两层：
- 文档层（硬）：三图齐全、provenance 五字段、pubinfo 三字段、证据逐字可回查、对象不再捆复合发现、
  断言不重复；
- 序列化层（硬）：每个 nanopub 四个命名图（head + 三部件）齐全且互相指到、IRI 合法、
  **重算哈希等于文件里写的标识**、TriG 语句行可被解析。
软性：断言数少于证据跨句数（可能拆得不够细）、`related_to` 这类未定关系、原文有限定但未记录条件。

### 6. 自动组装 result.json 并自查
```
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --draft /app/output/result_draft.json --outdir /app/output
```
（`result_draft.json` 由模型依据 `nanopubs.json` 与 `np_report.json` 生成：`result` 内含
`nanopublications` 与 `pending_review`，`evidence` 为各断言证据的汇总；契约字段由 finalize 自动填满。）
- 顶层原名包含 `output_contract` 每个字段 + `case_id`；另含 `status`/`result`/`evidence`/
  `uncertainty`/`change_log`/`artifacts`；
- `json.dump(..., ensure_ascii=False)` + `encoding="utf-8"`（无 BOM）。

```
python /skills/weekly-skill/scripts/verify_result.py --outputs /app/output \
  --case /input/case.json --expect "nanopubs.trig,nanopubs.jsonld,nanopubs.nt,manifest.json"
```

## 四道质量关

- **拆得细**：每条断言单独可接受或拒绝；并列发现、并列测量值、因果+结果混写的句子必须拆开；
  条件与限定随断言走，不倒进断言主体。
- **对得上**：证据是**最小充分**片段——能判断这条断言真假的最短原文，并指到页码与区块；
  间接推论要标 `strength: inferred` 并在 `uncertainty` 说明，不当作直接证据。
- **追得回**：断言 → 证据（页码/区块/原文）→ 论文（DOI/URL）→ 作者 → 年份 → 版本 → 许可，
  链路上任何一环缺失都要显式写"未报告"。
- **读得懂**：字段名与序列化形态固定；TriG 能被标准解析器加载；标识可由内容重算；
  同一断言重复生成会得到同一标识，便于去重。

## 异常处理（决策表）

| 情形 | 识别 | 处置 |
|---|---|---|
| 加密 PDF | 需口令 | `status: partial`，写明需口令 |
| 无文字层扫描件 | `has_text_layer=false` | 渲染 + OCR 后重跑；证据标 `method: ocr` |
| 作者/年份缺失 | 首页无作者行或无年份 | 写 `"unreported"` + `uncertainty` 说明，不猜 |
| 只有转述无直接证据 | 句子形如 "prior work shows…" | 建断言但标 `strength: reported`，并在 provenance 注明转述来源 |
| 断言过宽 | 对象里含"all/most/always"等无支撑量词 | 收窄到原文实际范围，或标 `conditions` 限定 |
| 复合句难拆 | 一句里多个并列发现 | 逐项拆成多条断言；拆不干净的标 `atomicity` 低并说明 |
| 哈希不一致 | 报告 `identifier_hash_mismatch` | 重新渲染，**不要手改 TriG 里的标识** |
| 预算不足 | 断言未拆完 | 先保证 ≥3 条高质量断言 + 完整三图，其余列进 `uncertainty` |

## 预算纪律

- 脚本承担拆分、渲染、两层校核；模型只做"判断哪条断言成立、片段是否最小充分"。
- 先读 `np_seed.json` 的候选与 `conditions`，再回原文核对少数关键句，不要通读全文。
- 优先顺序：`result.json` 合规 > 校核 status=ok > 三图完整 > 断言数量扩张。

## 最小调用示例（示意，非正式案例结果）

```text
python /skills/weekly-skill/scripts/pdf_words.py --pdf /input/paper.pdf --out /app/work/words.json
python /skills/weekly-skill/scripts/structure_build.py --words /app/work/words.json --out /app/work/document.json
python /skills/weekly-skill/scripts/structure_to_parse.py --doc /app/work/document.json --out /app/work/parse.json
python /skills/weekly-skill/scripts/np_prep.py --parse /app/work/parse.json --out /app/work/np_seed.json
python /skills/weekly-skill/scripts/np_draft.py --seed /app/work/np_seed.json --parse /app/work/parse.json --out /app/work/nanopubs.json
# 模型：审订断言与 pending_review
python /skills/weekly-skill/scripts/np_render.py --nanopubs /app/work/nanopubs.json \
  --parse /app/work/parse.json --outdir /app/output
python /skills/weekly-skill/scripts/np_check.py --nanopubs /app/work/nanopubs.json \
  --parse /app/work/parse.json --trig /app/output/nanopubs.trig --report /app/work/np_report.json
python /skills/weekly-skill/scripts/verify_result.py --outputs /app/output --case /input/case.json \
  --expect "nanopubs.trig,nanopubs.jsonld,nanopubs.nt,manifest.json"
```

示意输出（节选，已标明为示例）：

```json
{
  "case_id": "example-case",
  "status": "success",
  "nanopublications": [{"nanopub_id": "urn:nanopub:0123456789abcdef01234567",
                        "assertions": 1, "source": "doi:10.xxxx/yyy", "license": "CC-BY-4.0"}],
  "result": {"audit": "ok", "nanopubs": 8, "assertions": 12,
             "evidence_aligned": 12, "evidence_anchors": 12, "unique_assertions": 12},
  "evidence": [{"ref": "np1", "assertion": "gnn better_than bert", "page": 6,
                "block": "p6-b2", "quote": "……原文……"}],
  "uncertainty": [{"target": "统计显著性", "reason": "材料未报告", "confidence": "high"}],
  "change_log": [{"step": "prep", "action": "atomic_split", "note": "并列测量值拆为两条断言"}]
}
```

> 上例为接口示意，不冒充任何正式案例答案。
