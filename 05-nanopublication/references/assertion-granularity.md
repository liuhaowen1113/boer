# 断言粒度、证据最小性与标识可校验

## 为什么标识由内容哈希决定

nanopublication 的常见失败方式是"标识与内容脱钩"：断言改过、标识没改，下游照旧引用。
本 Skill 把标识定为断言内容的哈希：

```
urn:nanopub:<sha256-24 of canonical assertion triples>
```

`np_check.py` 从渲染出的 TriG 里把断言三元组读回来、重新规范化、重算哈希，与文件里写的
标识比对。不一样就报 `identifier_hash_mismatch` 并判失败。这样有两个副作用，都是想要的：

1. 手改 TriG 一定被发现；
2. 同一断言重复生成得到同一标识，天然去重（实测：重复一条断言后 `unique_assertions` 从
   6 降为 5，同时因为两个 nanopub 落到同一组图 IRI 而触发 `graph_count` 报错）。

**不冒充**已注册的 nanopub：不使用 `w3id.org/np/...` 这类真实服务前缀，本地方案统一用
`urn:` 词表，并在 `manifest.json` 里写明 `identifier_scheme`。

## 断言"细"到什么程度

判据是**能否单独被接受或拒绝**。以下必须拆：

| 原文 | 拆法 |
|---|---|
| `Accuracy is 0.87 for the GNN and 0.85 for BERT.` | 两条：GNN 0.87；BERT 0.85 |
| `The GNN outperforms BERT by 2.1 points on WikiRet, our main finding.` | 一条比较断言，`on WikiRet` 进 conditions，`our main finding` 不进断言 |
| `We train a GNN with distillation from BERT on WikiRet.` | 一条训练断言；蒸馏来源若另有句子支撑，再单独建一条 |
| `Our evaluation covers a single dataset, so results may not transfer.` | 两条：覆盖单一数据集；作者称不可迁移（后者是作者判断，标 `strength: reported`） |

不该拆的情形：主谓宾被从句修饰但只表达一个可判断内容（`The model uses 30 epochs, a batch
size of 64` 是一条关于超参数的断言，不是一个半）。

## 证据"最小充分"的操作口径

- 能判断该断言真假的最短连续原文；
- 不得跨块拼接（拼接后无法逐字回查）；
- 比较类断言要包含比较双方与差值所在的句子；
- 条件类断言要包含限定语（否则断言范围被悄悄放大）；
- 报告类断言要包含指标名与数值。

`np_check.py` 不直接判断"是否最小"，它做的是可机器判定的部分：**必须逐字出现在所引块内**。
最小性由 SKILL.md 的口径约束、由 `possibly_under_split` 软性提示（证据跨句数多于断言数时告警）。

## 序列化层为什么也要查

只查 JSON 会漏掉一类错：JSON 对、渲染错。因此第二层直接读渲染后的 TriG：

- 每个 nanopub 必须恰好四个命名图（head + assertion + provenance + pubinfo），且 head 指向三个部件；
- 断言图里的三元组数不少于声明数；
- 所有 IRI 必须是合法的绝对 IRI（允许任意 scheme，不限于 http/urn——`doi:` 也合法）；
- 语句行以 `.`/`;`/`{` 结尾，且谓词要么是 `<IRI>` 要么是已声明前缀；
- 花括号成对。

## 已知边界

- 内置的 TriG 检查面向本 Skill 的渲染输出（子集），不是通用 TriG 解析器；需要完整 RDF
  生态时再引入 rdflib，但校本 Skill 不需要额外依赖即可运行。
- 两栏论文经 pdftotext 兜底提取时，同一基线的左右栏可能被合并，导致从句跨栏拼接；
  凡 `meta.backend == "pdftotext"` 且块宽 ≥ 0.6 页宽，都要渲染该页核对后再截取引文。
- `np_prep.py` 的拆分是规则式的（分号、转折词、并列测量值），遇到省略主语的连续从句
  可能过度拆分；建记录时以"能否单独判断真假"为准人工合并。

## 本地验证记录

`synthetic fixture`（`test/fixture_graph.pdf`，单栏 1 页）：

- 拆断言：16 条候选，并列测量值正确拆成 `0.87 for the GNN` / `0.85 for BERT`，
  条件短语截断为 `on the held-out split` / `for the GNN`；
- 5 条 nanopublication：`status=ok`，5/5 证据对齐，5 条唯一断言，`exit 0`；
- 注入缺陷：缺 provenance 字段、缺 pubinfo 字段、伪造引文、对象捆复合发现、重复断言、
  空断言、篡改 TriG —— 全部捕获，`exit 1`；
- `verify_result.py --expect "nanopubs.trig,nanopubs.jsonld,nanopubs.nt,manifest.json"`：20/20 通过。

该 fixture 是自造测试材料，不是平台案例，也不冒充平台结果。
