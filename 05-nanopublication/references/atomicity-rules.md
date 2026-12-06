# 断言粒度与最小充分证据

## 原子性

1. 一条断言只含一个三元组（subject/predicate/object）。
2. 原句含 `and`/`;`/`，` 连接两个独立发现时必须拆开：
   "A achieves 0.9 and B fails on C" → 两条断言。
3. 宾语不得再含并列结构；发现并列即拆分，不整段塞入。
4. 条件（on WikiRet、at 37 C、for 30 epochs）进 `conditions`，不揉进宾语。

## 最小充分证据

- `evidence.quote` 是**能独立判定该断言真假**的最小原句片段：
  含主语、关系词、宾语与关键数值即可，不整段照抄。
- quote 必须逐字取自所引区块（脚本做去空白/去连字/统一破折号后的子串比对）；
  跨句拼接、回译、补省略都会判失败。
- 页码与区块必须真实；无页码材料不给页码，用区块锚点。

## 反例（必须被 np_check 拦截）

- 同一断言两个 `np_ref`（重复 id）；
- quote 不在所引 block；
- provenance 缺 source/title/authors/year/version 任一项；
- pubinfo 缺 license/created/creator 任一项，或 created 非 ISO 日期；
- source 为本地路径（非法 IRI）。
