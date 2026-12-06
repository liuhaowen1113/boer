# 受控关系词表（Nanopublication）

断言的 `predicate` 只能取本表值；自由造词使关系判定无法复核。

| predicate | 含义 | 主语 → 宾语 | 证据要求 |
|---|---|---|---|
| `better_than` | 有方向比较（优于/高于） | 方法 → 方法 | 原句含比较词且两端点名；显著性未报告须写 uncertainty |
| `reports_value` | 报告指标取值 | 方法/模型 → 数值+指标 | 原句同时含主语与数值 |
| `uses_method` | 使用某方法 | this work → 方法 | 原句含 we train/use/propose 等 |
| `trained_on` | 训练数据 | 方法 → 数据集 | 原句含 trained on |
| `evaluated_on` | 评估数据 | 方法 → 数据集 | 原句含 evaluated/tested on |
| `limits` | 适用边界 | this work → 失效场景 | 原句为限制陈述，不得套话 |
| `supports` | 支持已有结论 | 引文 → 结论/方法 | 原句含 support/consistent with |
| `contradicts` | 与已有结论冲突 | 引文/方法 → 结论/方法 | 原句含 contradict/inconsistent |
| `cites` | 引用关系 | this work → 引文 | 引文标记出现 |
| `related_to` | 仅相关（弱） | 任意 → 任意 | **不得作为独立断言交付**，进 pending_review |

规则：词表外关系一律进 `pending_review`；`related_to` 与仅共现的句对不构成断言。
