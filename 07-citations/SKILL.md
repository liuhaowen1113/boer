---
name: citation-manager
description: >
  管理学术稿件中的引用：把正文标记定位到它真正支撑的那句话，核对每条标记与文末条目
  一一对应、编号连续且按首次出现排序，识别同一文献的重复条目并给出可解释的合并判据，
  按 IEEE / APA / GB/T 7714—2015 输出规范化文献表与归一化 Bibcode。用于参考文献整理、
  引用编号重排、文献去重、格式转换与来源一致性检查。不适用于需要联网核验 DOI 解析、
  或要改写正文论证的场景。
---

# 参考文献与引用管理

四件事：**挂得对**（标记落在支撑它的句子上）、**编得顺**（编号连续且与列表同步）、
**收得净**（重复条目合并并说明依据）、**对得上**（标记与条目一一对应、字段完整）。

## 单命令执行（推荐）

```
python <skill_root>/scripts/run.py all --case /input/case.json --outdir /app/output
```

自动完成全部步骤；任一步失败都会记录并继续，**result.json 一定落盘**。
全流程由脚本完成，模型只需审阅校验报告与不确定性项。
`python <skill_root>/scripts/run.py selftest` 做无材料冒烟与降级验证。
下方分步流程供需要人工干预时使用。

## 环境事实（不可猜测）

- 输入：`/input/case.json`（含 `case_id`、稿件路径、目标样式等）与 `/input/task.md`；
  工作目录 `/app/work`，交付目录 `/app/output`。
- 本 Skill 位于 `/skills/weekly-skill`，脚本用绝对路径调用；路径不同时以 SKILL.md 所在目录为准。
- 预算：64 次模型请求 / 900 秒 / 单次响应 16384 tokens。
- 本 Skill **不联网**：DOI 真实性需人工或外部检索核验，脚本只做格式与完整性检查，
  这一点必须写进 `uncertainty`，不得声称已核验。

## 端到端流程

### 0. 建立契约
读 `case.json` 与 `task.md`：`case_id`；稿件与文献库路径；**目标样式**（ieee / apa /
gbt7714）；引用形式（`\cite{}`、`[@key]`、`[1]`、`(Author, 2020)`）；是否需要合并同名不同文。

### 1. 解析
```
python /skills/weekly-skill/scripts/cite_parse.py --manuscript /app/work/draft.md \
  --bib /app/work/refs.bib --out /app/work/cite_parsed.json
# 或纯文本文献表：  --reflist /app/work/refs.txt
```
产出：每个引用标记的 `sid`（所在句）、`surface`、`keys`、`form`；条目记录（`key`/`type`/`fields`）；
`required_fields`（按文献类型的必备字段表）。

### 2. 校核（必须 status=ok）
```
python /skills/weekly-skill/scripts/cite_check.py --parsed /app/work/cite_parsed.json \
  --report /app/output/cite_report.json --style ieee
```
硬性（不过就 `exit 1`）：
- `unresolved_key`：正文有、文献表无；
- `uncited_entry`：文献表有、正文从不引用；
- `duplicate_record`：同 DOI，或题名相似度 ≥0.92 且第一作者一致、年份相差 ≤1 —— 必须合并；
- `missing_required_field`：按类型缺必备字段（article 需 author/title/year/journal 等）；
- `numbering_gap`：顺序编码制编号不连续；
- `numbering_order`：列表顺序与首次出现顺序不一致；
- `misplaced_marker`：标记落在空句或纯标题上；
- `year_out_of_range`：年份为未来或早于 1800。

软性提示：`citation_late`（一句堆多个引用而前文论断无引用）、`claim_support_weak`
（论断与被引题名词汇重叠过低，可能张冠李戴）、`no_doi`、`preprint_present`、`style_violation`。

### 3. 合并与补字段（模型的主要工作）
对 `duplicate_record`，判断保留哪条、合并哪些字段，并把依据写进 `merges`；
对 `missing_required_field`，只能从稿件或文献库已有信息补，**不得凭常识编造卷期页**，
补不到就在 `uncertainty` 写明"字段缺失，未补"。
对 `claim_support_weak`，逐条判断该文献是否真的支持该句：支持则保留，不支持则换引或
把句子降调（换引须同步更新文献表）。

### 4. 输出规范化文献表
```
python /skills/weekly-skill/scripts/cite_format.py --parsed /app/work/cite_parsed.json \
  --report /app/output/cite_report.json --style ieee --outdir /app/output \
  --title "<稿件标题>"
```
产出 `references.md`（按样式编号的文献表）、`references.bib`（归一化 Bibcode）、
`citation_map.csv`（标记 → 条目 → 列表序号 → 所在句）、`merge_log.md`（合并依据）。

### 5. 自动组装 result.json 并自查（不要手写）
```
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --draft /app/output/result_skeleton.json --outdir /app/output
```
- 顶层原名包含 `output_contract` 每个字段 + `case_id`；另含 `status`/`result`/`evidence`/
  `uncertainty`/`change_log`/`artifacts`；
- `evidence` 用 `sid`/`marker`/`keys`/`sentence`（引用任务的证据是"标记落在哪句"）；
- `uncertainty` 必须写明未联网核验 DOI；
- `json.dump(..., ensure_ascii=False)` + `encoding="utf-8"`（无 BOM）。

```
python /skills/weekly-skill/scripts/verify_result.py --outputs /app/output \
  --case /input/case.json --expect "references.md,references.bib,citation_map.csv" \
  --evidence-mode citation
```

## 四道质量关

- **挂得对**：标记贴在提出论断的那句，而不是段落末尾或图表注附近；一句多引时确认每条各
  支持哪一部分；`citation_map.csv` 就是逐句对照表。
- **编得顺**：增删调序后编号连续、正文标记与列表序号一致；顺序编码制按首次出现排序，
  著者—出版年制按字母序；交叉引用与上标样式全篇统一。
- **收得净**：同 DOI、同题名同作者的条目必须合并；预印本与正式版并存时说明保留哪条；
  合并判据写进 `merge_log.md`，可被他人复核；同名作者的**不同**文献不得误合。
- **对得上**：每条标记都有条目、每条条目都被引用；元数据字段完整；论断与被引文献主题相符
  （`claim_support_weak` 必须逐条处理，不能忽略）。

## 异常处理（决策表）

| 情形 | 识别 | 处置 |
|---|---|---|
| 稿件里有 `[?]` 或 `\cite{}` 空键 | `unresolved_key` | 补键或删标记，不得留空 |
| 文献表条目无 DOI | `no_doi` | 保留但在 `uncertainty` 说明无法自动核验 |
| 同一文献中英文两条 | 题名不同但 DOI 相同 | 合并为一条，`merge_log` 记明语言版本取舍 |
| 预印本与正式版并存 | 一条含 arXiv、一条含期刊 | 保留正式版并把预印本作为 `note` 附注 |
| 编号与列表错位 | `numbering_order` | 按首次出现重排列表，不要改正文顺序 |
| 论断与文献不符 | `claim_support_weak` | 换引或降调句子；换引后重跑校核 |
| 缺卷期页 | `missing_required_field` | 只在有据可查时补，否则标注缺失 |
| 预算不足 | 未处理完 | 先保"标记↔条目一一对应 + 编号连续"，其余列进 `uncertainty` |

## 预算纪律

- 脚本承担解析、定位、去重、编号、格式化；模型只做"合并判断、缺失字段处置、论断匹配判断"。
- 不要通读文献全文：先看 `claim_support_weak` 列表里的少数条目，再决定是否换引。
- 优先顺序：`result.json` 合规 > 校核 status=ok > 编号与一一对应 > 样式完美。

## 最小调用示例（示意，非正式案例结果）

```text
python /skills/weekly-skill/scripts/cite_parse.py --manuscript /app/work/draft.md \
  --bib /app/work/refs.bib --out /app/work/cite_parsed.json
python /skills/weekly-skill/scripts/cite_check.py --parsed /app/work/cite_parsed.json \
  --report /app/output/cite_report.json --style ieee
python /skills/weekly-skill/scripts/cite_format.py --parsed /app/work/cite_parsed.json \
  --report /app/output/cite_report.json --style ieee --outdir /app/output
python /skills/weekly-skill/scripts/verify_result.py --outputs /app/output \
  --case /input/case.json --expect "references.md,references.bib,citation_map.csv" \
  --evidence-mode citation
```

示意输出（节选，已标明为示例）：

```json
{
  "case_id": "example-case",
  "status": "success",
  "result": {"audit": "ok", "markers": 24, "entries": 20, "merges": 2,
             "files": {"references_md": "/app/output/references.md"}},
  "evidence": [{"ref": "s7", "marker": "\\cite{li2021}", "keys": ["li2021"],
                "sentence": "……该句……"}],
  "uncertainty": [{"target": "DOI 真实性", "reason": "未联网核验", "confidence": "high"}]
}
```

> 上例为接口示意，不冒充任何正式案例答案。
