# Ebook Bidirectional Conversion Workflow (EPUB ⇄ PDF)

基于开源项目 **Calibre (`ebook-convert` / `ebook-meta`) + PyMuPDF + lxml** 构建的电子书双向转换与质量验收工作流，专为 `D:\文档\Zlibrary` 电子书库设计。

## 核心特性

- **保留可选文字**：EPUB → PDF 输出原生矢量文字层，可直接在 PDF 中复制、高亮、搜索。
- **保留目录书签（Outline / TOC）**：EPUB 的 NCX/Nav 目录自动转为 PDF 侧边栏大纲；PDF 原生书签转换为 EPUB 3 目录。
- **保留内部跳转与外部链接**：章节跳转、脚注跳转、URL 链接自动保留并纳入验收统计。
- **保留标签与元数据**：通过 `PyMuPDF` 与 `ebook-meta` 二次校验回填书名、作者、`dc:subject` / PDF `Keywords` 标签，确保标签不丢失。
- **扫描版 PDF 智能识别**：PDF → EPUB 前自动体检文字占比；遇到纯扫描/图片版自动跳过并提示使用 OCR（如 `pdf-craft` / `MinerU`），避免产出空壳 EPUB。
- **多排版预设与封面无损重建**：默认 `tablet`（B5 通用平板/电脑阅读版），支持切换 `a4`、`eink`；EPUB → PDF 自动按封面原图比例重建无边距封面页（`--cover-mode adaptive`，零裁切零白边，或 `--cover-mode fit` 等比居中+边缘色填充）。
- **PDF → EPUB 智能封面去重与目录清洗**：自动检测 PDF 首页是否为封面并去重（无封面 PDF 不伪造默认封面），自动清除 `nav.xhtml`/`toc.ncx` 中的零宽空行，并将正文中的 PDF 点线目录重构为对齐的流式跳转列表。
- **安全非破坏 & 自动规范重命名**：绝不覆盖源目录，默认自动按 `书名 作者.pdf` / `.epub` 规范重命名输出到目标目录（`--filename-style clean`，自动剔除站点域名、国籍框、角色后缀与营销文案，也可传 `--filename-style original` 保留原文件名），自动维护 `manifest.json`。

## 环境依赖与安装

1. 安装 [Calibre](https://calibre-ebook.com/download)（确保 `ebook-convert` 与 `ebook-meta` 可用，工作流会自动探测系统安装路径或本地 `vendor/calibre` 便携版）：
   ```powershell
   winget install --id calibre.calibre -e
   ```
2. 安装 Python 依赖（Python 3.10+）：
   ```powershell
   pip install -r requirements.txt
   ```

## 统一样式约定（Style Contract）

1. **全书结构顺序**：统一为 `封面 → 扉页（仅保留书名作者，无出版信息）→ 目录页 → 正文`。自动剔除版权页、CIP 在版编目、出版社/发行/定价等出版信息及 `<dc:publisher>` 元数据；若源 EPUB 把目录放在书末，转换前自动将目录移至封面之后；若无内嵌目录页，则自动从 `nav.xhtml`/`toc.ncx` 生成前置目录页。
2. **小王子样式目录与导航**：
   - 目录页顶部仅左对齐显示粗体标题「目录」（英文书为 `Table of Contents`），标题下方配一条贯通版心的黑色横线；
   - 目录项为蓝色可点击超链接（`#1a5fb4`，无下划线，预留右侧页码栏自动换行不截断），配蓝色细虚线引导与右对齐加粗蓝色页码；
   - PDF 保留完整侧边栏书签（`/Outlines`）；EPUB 同时生成 `nav.xhtml` + `toc.ncx` 确保全阅读器侧边栏兼容。
3. **字体与页面规格**：EPUB → PDF 默认 `tablet`（B5 尺寸）+ `editorial` 思源宋体出版风（英文 `Georgia` + 中文 `Noto Serif SC` 思源宋体正文，标题 `Microsoft YaHei` 微软雅黑，基础字号 `15`，行距 `1.65` 两端对齐）。支持随时通过 `--font-preset`（`editorial` / `yahei` / `noto-sans` / `songti` / `fangsong` / `kaiti`）、`--body-font`、`--heading-font` 和 `--font-size` 自定义任意单本书的字体与字号。
4. **杂音清洗**：EPUB → PDF 自动剔除流式阅读器提示（如调整字号/横屏提示）；PDF → EPUB 自动去重封面、清除零宽空行/跑马灯页眉/孤立罗马页码。
5. **统一封面风格（`--cover-style wave` 默认开启）**：默认采用**蒙德里安网格（`mondrian`）＋世界名画/莫兰迪撞色格块**，搭配 9 套按主题自动匹配的青色/莫兰迪/世界名画色板（`--cover-palette`：`vermilion`/`cobalt`/`cyan_lake`/`cerulean`/`vermeer`/`monet`/`morandi_rose`/`morandi_taupe`/`amber`），并支持切换 8 种几何线条图案（`--cover-motif`：`mondrian`/`wave`/`concentric`/`topo`/`prism`/`horizon`/`weave`/`constructivist`）与 5 种无出版社中外文版式（`--cover-layout`）。

## 常用命令

在 `d:\Projects\ebook-workflow` 目录下执行：

```powershell
# 1. 扫描书库分布（加 --inspect-pdfs 可体检 PDF 是文字版还是扫描版）
python run.py scan --inspect-pdfs

# 2. 单本 EPUB -> PDF（默认 tablet 平板阅读版 + editorial 字体 + 统一封面）
python run.py convert "D:\文档\Zlibrary\(NEW)红与黑 (司汤达) (Z-Library).epub" --to pdf

# 3. 指定封面线条、色板与中外排版（如需保留原书封面可用 --cover-style original）
python run.py convert "D:\文档\Zlibrary\某本书.epub" --to pdf --cover-motif prism --cover-palette vermeer --cover-layout vertical-classic

# 4. 按关键词批量 EPUB -> PDF（先试转前 5 本）
python run.py convert "D:\文档\Zlibrary" --to pdf --filter "红与黑" --limit 5

# 5. 切换 A4 打印版或墨水屏版，并附加末尾可点击目录页
python run.py convert "D:\文档\Zlibrary\某本书.epub" --to pdf --preset a4 --add-toc-page

# 6. 文字版 PDF -> EPUB 3（自动跳过扫描版）
python run.py convert "D:\文档\Zlibrary" --to epub --limit 10

# 7. 单独校验任意已转换文件的质量（文字/目录/跳转/标签）
python run.py verify "D:\文档\Zlibrary_Converted\PDF\某本书.pdf" --source "D:\文档\Zlibrary\某本书.epub"

# 8. 查看批量转换进度统计
python run.py status
```
