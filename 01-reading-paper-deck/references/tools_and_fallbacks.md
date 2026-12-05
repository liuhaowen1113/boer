# 运行时工具与回退矩阵

评测运行时在系统提示中给 Agent 提供工具 schema；**调用前先读该工具自己的参数说明**，
本文件只说明「何时用、用什么回退、边界在哪」，不硬编码可能漂移的接口。

## 工具用途与回退

| 工具（资源名） | 用途 | 回退 / 备注 |
|---|---|---|
| `pdf-text-tool` | 提取 PDF 文字层（可指定页范围） | 首选；无文字层时转 OCR |
| `pdf-render-tool` | 把 PDF 页渲染成 PNG，供视觉核验与图表/扫描页处理 | 等价 `pdftoppm -r 150 -png` |
| `ocr-tool` | 扫描页/图片型表格文字识别 | 只对无文字层页或 `unreadable` 区域用；标注来源与置信度 |
| `office-renderer` | 把 pptx/docx 渲染成 PDF/PNG 预览 | 等价 `soffice --headless --convert-to pdf` |
| `latex-compiler` | 编译 .tex（当任务要求公式重排时） | 默认不启用；公式按 Unicode/LaTeX 记录即可 |
| `font-discovery` | 查可用 CJK/拉丁字体，避免 PPT 缺字 | 查到的中文字体名传给 `build_deck.py --cjk` |
| `scientific-python` | 运行脚本（parse/build/verify） | 本 Skill 脚本的运行入口 |
| `browser-automation` | 仅当需要用浏览器打开/截图网页材料时 | 一般不需要 |

## parse_pdf.py 后端选择

脚本按以下顺序自动降级，`meta.backend` 记录实际所用后端：

1. **PyMuPDF (fitz)**：逐 block 提取 + bbox + 字体/字号，分栏与阅读顺序；
2. **pdfplumber**：逐词合并成行块 + `find_tables()` 表格检测（表格更稳）；
3. **pdftotext -bbox-layout**：poppler 兜底，能给出 block bbox 与阅读顺序。

三种后端都失败时，脚本返回 `status: failed` 并在 `warnings` 说明原因；此时改用
`pdf-render-tool` 逐页渲染 + `ocr-tool` 识别，把结果按「## page N」格式写入文本后
用 `--ocr` 传给脚本重跑。

## 扫描件 / 无文字层流程

1. `parse_pdf.py` 输出 `meta.has_text_layer == false`；
2. `pdf-render-tool` 逐页渲染 150–200 dpi PNG；
3. `ocr-tool` 识别，写成 `## page N` 分段文本文件；
4. `parse_pdf.py --ocr ocr.txt ...` 重跑，把 OCR 文本并入对应页；
5. 在 result.json 的 `evidence.method` 与 `uncertainty` 标注 OCR 来源与置信度。

## 阅读顺序与分栏

- 脚本的 2 栏判定用 x 坐标中心空隙（gutter）启发式；通栏块（宽度 ≥ 0.6 页宽，
  如标题/摘要/跨栏图）排在分栏块之前。
- 该启发式对常规双栏论文正确，对三栏、混排、跨页续表可能不准：**必须**对照
  `pdf-render-tool` 的渲染页抽查，必要时在 `slide_plan.json` 或 result.json 里
  手工修正阅读顺序，并写 `change_log`。

## PPT 渲染与字体

- `build_deck.py` 默认 `--font Calibri --cjk "Microsoft YaHei"`；Linux 容器若无该
  字体，用 `font-discovery` 找到实际 CJK 字体（如 Noto Sans CJK SC）后改 `--cjk`。
- 渲染用 `office-renderer`（或 `soffice --headless --convert-to pdf --outdir <dir>
  deck.pptx`）；首几页转 PNG 放 `preview/`。
- 若渲染报缺字体/越界，回到 pptx 调整字号或换字体，不要降级成截图 PPT。
