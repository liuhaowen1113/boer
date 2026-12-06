# 参考文献与引用管理：交付前核对与失败模式

## 交付前核对清单

- [ ] cite_check 无未解析标记、无未合并重复条目
- [ ] references/citations 契约字段由 cite_format 顶层直接给出最终内容
- [ ] references.md/bib、citation_map.csv、cite_report.json 在交付目录

## 本题特有失败模式

- 契约字段必须装格式化条目与编号映射，不是内部键顺序（本次回归的教训）；
- 缺字段条目标记不完整，不补造 DOI/页码。

## 本项目真实发生过的失败模式

1. **YAML frontmatter 因 BOM 失效（02–05、07 首次重提全部预检失败）**
   诱因：PowerShell 5.1 `Set-Content -Encoding UTF8` 写入带 BOM，预检解析不到 `---`。
   处置：SKILL.md 与 GITHUB_URL.txt 一律用 UTF-8 **无 BOM** 写出；提交前检查首三字节
   不得为 `EF BB BF`。
2. **块级提取串栏（01 旧版、02 旧版）**：pdftotext 默认输出把同一基线的左右栏并成一行，
   下游翻译/笔记/图谱全部建立在错位文本上。处置：一律走词级底座，不直接用块文本。
3. **契约字段被通用映射填成空泛结构（07 重做降分）**：finalize 的字段名启发式把
   `references` 填成了键顺序而非格式化条目。处置：导出器在 result_draft 顶层直接写
   契约字段的最终内容，finalize 只做兜底。
4. **模型手写大 JSON 超时/截断**：notes/graph/nanopubs 的全文手写是超时高发点。
   处置：初稿由脚本生成、模型只做审校；任何"先保存再改进"都优于最后一次性写出。

## 效率与对照记录（使用增益的证据）

result.json 的 `efficiency` 字段由模型如实填写：
`{"model_calls": <实际模型请求数>, "script_runs": <脚本调用数>, "checks_caught": <硬校验拦截数>}`。
不得填写未发生的调用数。脚本侧产物（校验报告、对照表）随交付物一并给出，供独立复核。

