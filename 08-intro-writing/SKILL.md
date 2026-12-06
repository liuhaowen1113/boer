---
name: intro-related-work-writer
description: >
  依据科研材料撰写引言与相关工作：先由脚本从材料中提取事实底稿包（数字多重集、参考文献
  元数据、候选论断、章节结构），模型按"研究背景→分组比较的相关工作→由文献缺口推出的研究
  空白→与证据绑定的贡献条目"成稿，再由脚本硬校验引用可解析、无材料外数字、贡献有证据、
  不以空泛句开场，并输出引用-论断映射与贡献-证据对照表。用于论文引言起草、相关工作按路线
  分组、研究空白推导、贡献核对。不适合没有材料凭空生成综述的场景。
---

# 引言与相关工作写作

脚本负责"事实从哪来、写得对不对"，模型负责"怎么写得好"。**成稿中的每个数字、每条引用、
每条贡献都能回指材料**，这是本 Skill 与通用写作的根本区别。

## 单命令执行（推荐）

```
python <skill_root>/scripts/run.py all --case /input/case.json --outdir /app/output
```

自动完成全部步骤；任一步失败都会记录并继续，**result.json 一定落盘**。
模型内容：引言成稿写到工作目录 `introduction.md` 后重跑同一命令；缺省时交付四段骨架并标 partial。
`python <skill_root>/scripts/run.py selftest` 做无材料冒烟与降级验证。
下方分步流程供需要人工干预时使用。

## 环境事实

- 输入 `/input/case.json`（`case_id`、材料路径、`output_contract`）与 `/input/task.md`；
  工作目录 `/app/work`，交付目录 `/app/output`；脚本在 `/skills/weekly-skill/scripts/`。
- 预算 64 请求 / 900 秒。本流程模型调用 ≤4 次：读底稿包、成稿、按硬校验修订、核对软提示。

## 流程

### 0. 建立契约
读 case.json：契约字段、材料路径、语言与文体（中英引言、期刊/学位论文）、引用格式要求。

### 1. 生成事实底稿包
```
python /skills/weekly-skill/scripts/intro_prepare.py --material <材料文件或目录> \
  --out /app/work/facts.json
```
材料为 PDF 时自动走词级解析底座（双栏拆分、阅读顺序）；为 md/txt/json 或目录时直接读取。
得到 `numbers`（材料全部数字表面及出现次数）、`references`（编号/原文条目/年份）、
`claims`（带数值/比较/局限标记的候选句）、`sections`。`empty_material=true` 时停止成稿，
`status: partial` 并说明材料不足。

### 2. 成稿（模型的主要工作，写 /app/work/introduction.md）

四个动作必须齐全且互相承接：

1. **研究背景**：从领域脉络与具体技术约束切入，回答"为什么是现在、为什么是这个具体问题"。
   禁止以"近年来……受到广泛关注"开场（硬校验会判失败）。
2. **相关工作**：按问题设定/方法路线/评价方式**分组**，每组一个小标题；同组内在同一维度
   比较取舍（精确率换召回、精度换成本），不逐篇摘要拼接。转述必须贴合材料表述，
   他人工作的局限不得夸大。
3. **研究空白**：从已引文献的共同限制/未覆盖场景/冲突结论推出，段落内必须带引用；
   紧接着说明本文工作对应哪个缺口。
4. **贡献**：编号列表，每条都能落到材料中的方法名或数值；不写材料没有的结果；
   适用范围与局限照实写，不扩大。

引用用材料的编号 `[n]`；材料里没有的文献不得引用，也不得新造编号。

### 3. 硬校验（必须 status=ok）
```
python /skills/weekly-skill/scripts/intro_check.py --facts /app/work/facts.json \
  --draft /app/work/introduction.md --report /app/output/intro_report.json
```
- `sections_missing`：四动作缺任一项；
- `citation_unresolved`：引用了材料参考文献表外的编号；
- `number_not_in_source`：成稿数字未在材料出现（新造结果的最常见形式）；
- `contribution_unbound`：贡献条目与材料无共享方法名/数值/中文关键短语；
- `vague_opening`：空泛重要性开场。
软提示：参考文献未被引用、空白段无引用、相关工作未分组。逐项消除硬错后重跑。

### 4. 导出与自动组装
```
python /skills/weekly-skill/scripts/intro_export.py --facts /app/work/facts.json \
  --draft /app/work/introduction.md --report /app/output/intro_report.json --outdir /app/output
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --draft /app/output/result_draft.json --outdir /app/output
python /skills/weekly-skill/scripts/verify_result.py --outputs /app/output --case /input/case.json \
  --expect "introduction.md,citation_map.md,contribution_evidence.md,intro_report.json"
```
交付：`introduction.md` 成稿、`citation_map.md`（每条引用 → 所支撑论断 → 文献条目与年份）、
`contribution_evidence.md`（每条贡献 → 材料证据句 → 绑定状态）、`intro_report.json` 校验报告。

## 异常处置

| 情形 | 处置 |
|---|---|
| 材料为空或过短 | `empty_material=true`，`status: partial`，写明需要哪些材料，不编造 |
| 材料无参考文献表 | `known` 为空时引用校验自动放宽；在 uncertainty 注明"引用覆盖无法核对"，只用材料提到的作者-年份表述 |
| 材料无数字结果 | 贡献只写方法与设计，不写性能数值；贡献绑定改走术语/中文短语证据 |
| 目标期刊格式未知 | 采用通用 IMRaD 引言结构与作者指定引用格式，不杜撰期刊模板 |
| 中英文切换 | 校验规则双语；术语保留材料原形 |
| 空白缺乏依据 | 明确写"现有材料不足以支撑该空白"并列为人工确认项，不硬写 |

## 本地验证记录（自造夹具，非平台结果）

`test/material.md` + `test/introduction.md`：3 条参考文献、GraphDistill 示例。
正向：四动作齐全、3/3 引用解析、全部数字在材料内、贡献绑定、分组识别，status=ok。
负向：插入空泛开头、材料外的 `5.7 points`、未定义引用 `[9]`，四类硬错全部捕获。

## 最小调用示例（示意，非正式案例结果）

```text
python /skills/weekly-skill/scripts/intro_prepare.py --material /input/notes.md --out /app/work/facts.json
# 模型按四动作成稿 -> /app/work/introduction.md
python /skills/weekly-skill/scripts/intro_check.py --facts /app/work/facts.json \
  --draft /app/work/introduction.md --report /app/output/intro_report.json
python /skills/weekly-skill/scripts/intro_export.py --facts /app/work/facts.json \
  --draft /app/work/introduction.md --report /app/output/intro_report.json --outdir /app/output
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --draft /app/output/result_draft.json --outdir /app/output
```

示意输出（节选）：`result.status="success"`，`result.citations_used=["[1]","[2]","[3]"]`，
`citation_map.md` 中每条引用对应一句成稿论断与一条材料文献条目。
