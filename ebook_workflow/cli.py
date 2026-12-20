"""Command-line interface for the bidirectional EPUB <-> PDF workflow."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import (
    DEFAULT_OUTPUT_DIR,
    DEFAULT_SOURCE_DIR,
    FONT_PRESETS,
    MANIFEST_FILENAME,
    PDF_PRESETS,
    SUPPORTED_EBOOK_EXTS,
    SUPPORTED_PDF_EXTS,
    find_calibre_binary,
)
from .cover_designer import COVER_MOTIFS, TITLE_LAYOUTS, WAVE_PALETTES, format_clean_book_filename
from .converter import ConversionResult, convert_epub_to_pdf, convert_pdf_to_epub
from .inspector import inspect_file
from .verifier import verify_conversion


def _load_manifest(output_dir: Path) -> dict[str, Any]:
    manifest_path = output_dir / MANIFEST_FILENAME
    if manifest_path.is_file():
        try:
            return json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"updated_at": "", "records": {}}


def _save_manifest(output_dir: Path, manifest: dict[str, Any]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest["updated_at"] = datetime.now().isoformat(timespec="seconds")
    (output_dir / MANIFEST_FILENAME).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _print_result(res: ConversionResult) -> None:
    icon = {"success": "[OK]", "skipped_exists": "[SKIP]", "skipped_scanned": "[SCAN]", "failed": "[FAIL]"}.get(
        res.status, "[INFO]"
    )
    print(f"\n{icon} {Path(res.source_path).name}")
    print(f"    方向: {res.direction} | 耗时: {res.elapsed_seconds:.1f}s | {res.message}")
    print(f"    输出: {res.target_path}")
    for w in res.warnings:
        print(f"    警告: {w}")
    if res.verification:
        print(f"    验收等级: {res.verification.grade}")
        for line in res.verification.summary_lines:
            print(f"      {line}")


def cmd_scan(args: argparse.Namespace) -> int:
    src = Path(args.source)
    if not src.exists():
        print(f"路径不存在: {src}", file=sys.stderr)
        return 1

    files = [p for p in src.rglob("*") if p.is_file()]
    ext_counts = Counter(p.suffix.lower() for p in files)
    print(f"目录: {src}")
    print(f"文件总数: {len(files)}")
    for ext, count in ext_counts.most_common():
        print(f"  {ext or '(无后缀)':8s}: {count}")

    calibre = find_calibre_binary("ebook-convert")
    print(f"\nCalibre ebook-convert: {calibre if calibre else '未检测到'}")

    if args.inspect_pdfs:
        pdfs = [p for p in files if p.suffix.lower() == ".pdf"][: args.limit]
        print(f"\n抽样体检 {len(pdfs)} 本 PDF:")
        for pdf in pdfs:
            try:
                info = inspect_file(pdf)
                print(
                    f"  - {pdf.name[:55]:55s} | {info.pdf_type:7s} | "
                    f"页数:{info.page_or_chapter_count:4d} | 目录:{info.toc_count:3d} | "
                    f"链接:{info.internal_link_count}+{info.external_link_count}"
                )
            except Exception as exc:
                print(f"  - {pdf.name[:55]:55s} | 读取失败: {exc}")
    return 0


def cmd_convert(args: argparse.Namespace) -> int:
    input_path = Path(args.input)
    output_dir = Path(args.output)
    manifest = _load_manifest(output_dir)

    if not input_path.exists():
        print(f"输入路径不存在: {input_path}", file=sys.stderr)
        return 1

    # Gather target files
    if input_path.is_file():
        candidates = [input_path]
    else:
        candidates = sorted(p for p in input_path.rglob("*") if p.is_file())

    target_fmt = args.to.lower()
    allowed_src_exts = SUPPORTED_EBOOK_EXTS if target_fmt == "pdf" else SUPPORTED_PDF_EXTS
    selected: list[Path] = []
    for p in candidates:
        if p.suffix.lower() not in allowed_src_exts:
            continue
        if args.filter and args.filter.lower() not in p.name.lower():
            continue
        selected.append(p)

    if args.limit and args.limit > 0:
        selected = selected[: args.limit]

    if not selected:
        print("没有匹配到可转换的电子书文件。")
        return 0

    print(f"准备转换 {len(selected)} 本书 -> 目标格式: {target_fmt.upper()} (预设: {args.preset})")
    sub_dir = output_dir / target_fmt.upper()
    counts = Counter()
    used_dsts: set[Path] = set()
    filename_style = getattr(args, "filename_style", "clean")

    for idx, src in enumerate(selected, 1):
        print(f"\n[{idx}/{len(selected)}] 正在处理: {src.name}")
        target_parent = (sub_dir / src.parent.relative_to(input_path)) if input_path.is_dir() else sub_dir
        if filename_style == "clean":
            try:
                src_meta = inspect_file(src)
                out_name = format_clean_book_filename(
                    src_meta.title,
                    src_meta.authors,
                    source_path=src,
                    ext=target_fmt,
                )
            except Exception:
                out_name = format_clean_book_filename(source_path=src, ext=target_fmt)
        else:
            out_name = f"{src.stem}.{target_fmt}"

        dst = target_parent / out_name
        suffix_num = 2
        while dst in used_dsts:
            p_out = Path(out_name)
            dst = target_parent / f"{p_out.stem} ({suffix_num}){p_out.suffix}"
            suffix_num += 1
        used_dsts.add(dst)

        if target_fmt == "pdf":
            res = convert_epub_to_pdf(
                src,
                dst,
                preset=args.preset,
                cover_mode=args.cover_mode,
                cover_style=args.cover_style,
                cover_palette=args.cover_palette,
                cover_motif=args.cover_motif,
                cover_layout=args.cover_layout,
                font_preset=args.font_preset,
                body_font=args.body_font or None,
                heading_font=args.heading_font or None,
                font_size=args.font_size if args.font_size > 0 else None,
                add_toc_page=args.add_toc_page,
                overwrite=args.overwrite,
                verify=not args.no_verify,
            )
        else:
            res = convert_pdf_to_epub(
                src,
                dst,
                cover_style=args.cover_style,
                cover_palette=args.cover_palette,
                cover_motif=args.cover_motif,
                cover_layout=args.cover_layout,
                overwrite=args.overwrite,
                force_scanned=args.force_scanned,
                verify=not args.no_verify,
            )

        _print_result(res)
        counts[res.status] += 1
        manifest["records"][str(src)] = res.to_dict()
        _save_manifest(output_dir, manifest)

    print("\n================ 批量转换汇总 ================")
    for status, cnt in counts.items():
        print(f"  {status:16s}: {cnt}")
    print(f"  清单已保存至: {output_dir / MANIFEST_FILENAME}")
    return 0 if counts["failed"] == 0 else 2


def cmd_verify(args: argparse.Namespace) -> int:
    report = verify_conversion(args.target, source_path=args.source)
    print(f"文件: {report.target_path}")
    print(f"验收等级: {report.grade}")
    for line in report.summary_lines:
        print(f"  {line}")
    return 0 if report.grade != "FAIL" else 1


def cmd_status(args: argparse.Namespace) -> int:
    output_dir = Path(args.output)
    manifest = _load_manifest(output_dir)
    records = manifest.get("records", {})
    print(f"输出目录: {output_dir}")
    print(f"最后更新: {manifest.get('updated_at') or '尚无记录'}")
    print(f"总记录数: {len(records)}")
    counts = Counter(r.get("status", "unknown") for r in records.values())
    for status, cnt in counts.items():
        print(f"  {status:16s}: {cnt}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ebook-workflow",
        description="Zlibrary 电子书 EPUB <-> PDF 双向转换与质量验收工作流",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="扫描书库目录并统计格式分布")
    p_scan.add_argument("--source", default=str(DEFAULT_SOURCE_DIR), help="书库目录")
    p_scan.add_argument("--inspect-pdfs", action="store_true", help="抽样检测 PDF 是文字版还是扫描版")
    p_scan.add_argument("--limit", type=int, default=20, help="抽样体检 PDF 数量上限")
    p_scan.set_defaults(func=cmd_scan)

    p_conv = sub.add_parser("convert", help="执行单本或批量 EPUB <-> PDF 转换")
    p_conv.add_argument("input", nargs="?", default=str(DEFAULT_SOURCE_DIR), help="源文件路径或目录")
    p_conv.add_argument("--to", choices=["pdf", "epub"], required=True, help="目标格式")
    p_conv.add_argument("--output", default=str(DEFAULT_OUTPUT_DIR), help="输出根目录（不覆盖原文件）")
    p_conv.add_argument(
        "--preset",
        choices=list(PDF_PRESETS.keys()),
        default="tablet",
        help="EPUB->PDF 排版预设（默认 tablet）",
    )
    p_conv.add_argument(
        "--cover-mode",
        choices=["adaptive", "fit", "none"],
        default="adaptive",
        help="EPUB->PDF 封面处理模式：adaptive（自适应原图比例零裁切零白边，默认）、fit（等比居中无裁切+边缘色填充）、none（不重建）",
    )
    p_conv.add_argument(
        "--cover-style",
        choices=["wave", "original"],
        default="wave",
        help="封面样式：wave（统一流体叠浪+竖排思源宋体系列封面，默认）、original（保留原书封面）",
    )
    p_conv.add_argument(
        "--cover-palette",
        choices=["auto", *WAVE_PALETTES.keys()],
        default="auto",
        help="wave 封面配色：auto（按书名主题自动匹配名画/莫兰迪/青色系，默认）或指定 "
        + "/".join(WAVE_PALETTES.keys()),
    )
    p_conv.add_argument(
        "--cover-motif",
        choices=["auto", *COVER_MOTIFS],
        default="auto",
        help="纯色封面线条图案：auto（默认蒙德里安网格+名画/莫兰迪格块配色）、mondrian/wave/concentric/topo/prism/horizon/weave/constructivist",
    )
    p_conv.add_argument(
        "--cover-layout",
        choices=["auto", *TITLE_LAYOUTS],
        default="auto",
        help="书名与作者排版：auto（中文竖排/外文横排自适应）、vertical-classic/vertical-left/editorial-top/center-plaque/foreign-split",
    )
    p_conv.add_argument(
        "--font-preset",
        choices=list(FONT_PRESETS.keys()),
        default="editorial",
        help="EPUB->PDF 字体预设：editorial（思源宋体出版风，默认）、yahei（微软雅黑）、noto-sans（思源黑体）、songti（华文宋体）、fangsong（仿宋）、kaiti（楷体）",
    )
    p_conv.add_argument(
        "--body-font",
        default="",
        help="自定义正文字体名（覆盖 --font-preset），如 \"KaiTi\"、\"Noto Serif SC\"",
    )
    p_conv.add_argument(
        "--heading-font",
        default="",
        help="自定义标题字体名，如 \"Microsoft YaHei\"、\"Noto Sans SC\"",
    )
    p_conv.add_argument(
        "--font-size",
        type=int,
        default=0,
        help="自定义基础字号（像素值，默认随 preset：tablet=15, a4=13, eink=16）",
    )
    p_conv.add_argument(
        "--filename-style",
        choices=["clean", "original"],
        default="clean",
        help="输出文件名格式：clean（自动重命名为「书名 作者」，默认）、original（保留原文件名）",
    )
    p_conv.add_argument("--filter", default="", help="仅转换文件名包含该关键词的书籍")
    p_conv.add_argument("--limit", type=int, default=0, help="最多转换前 N 本（0 表示不限）")
    p_conv.add_argument("--add-toc-page", action="store_true", help="在 PDF 末尾额外附加可点击目录页")
    p_conv.add_argument("--overwrite", action="store_true", help="覆盖已存在的目标文件")
    p_conv.add_argument("--force-scanned", action="store_true", help="强制转换扫描版 PDF（不跳过）")
    p_conv.add_argument("--no-verify", action="store_true", help="跳过转换后的自动质量验收")
    p_conv.set_defaults(func=cmd_convert)

    p_ver = sub.add_parser("verify", help="校验转换后的文件质量（文字/目录/跳转/标签）")
    p_ver.add_argument("target", help="待校验的 PDF 或 EPUB 文件")
    p_ver.add_argument("--source", default=None, help="可选：原始文件，用于前后对比")
    p_ver.set_defaults(func=cmd_verify)

    p_stat = sub.add_parser("status", help="查看批量转换进度清单")
    p_stat.add_argument("--output", default=str(DEFAULT_OUTPUT_DIR), help="输出根目录")
    p_stat.set_defaults(func=cmd_status)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
