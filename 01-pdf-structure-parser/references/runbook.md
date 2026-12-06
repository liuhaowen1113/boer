# 科研 PDF 结构化解析：交付前核对与失败模式

## 交付前核对清单

- [ ] structure_check status=ok（覆盖率≥0.98、逐字一致、无重复计词、符号保真）
- [ ] document.md / tables.md / anchors.json / parse_report.json 全部在交付目录
- [ ] 无文字层页、三栏、跨页表等不确定性已写入 result.json 的 uncertainty
- [ ] result.json 由 finalize_result 组装，契约字段与 case_id 齐全

## 本题特有的边界验证（自造夹具）

- 双栏主夹具：覆盖 100%、逐字 30/30、表格 3×3、章节 5 级；
- 三栏夹具：产出 third-column 不确定性提示，不静默并栏；
- 纯图夹具：status=partial，标明需 OCR，不猜内容；
- 跨页表夹具：两页分别成表并注明可能为续表。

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

