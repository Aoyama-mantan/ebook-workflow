"""Bidirectional EPUB <-> PDF conversion engine powered by Calibre CLI + PyMuPDF."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import pymupdf

from .config import (
    PDF_PRESETS,
    build_extra_css,
    find_calibre_binary,
    resolve_font_profile,
)
from .cover_designer import generate_wave_cover_png
from .inspector import EbookInspection, inspect_epub, inspect_pdf, parse_zlibrary_filename
from .postprocess import (
    annotate_pdf_inline_toc_pages,
    clean_epub_postprocess,
    detect_pdf_cover_page,
    extract_epub_cover_bytes,
    prepare_epub_for_pdf,
    rebuild_pdf_cover_page,
    strip_blank_pdf_pages,
)
from .verifier import VerificationReport, verify_conversion


@dataclass
class ConversionResult:
    source_path: str
    target_path: str
    direction: str
    status: str  # "success", "skipped_exists", "skipped_scanned", "failed"
    elapsed_seconds: float = 0.0
    message: str = ""
    verification: Optional[VerificationReport] = None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "target_path": self.target_path,
            "direction": self.direction,
            "status": self.status,
            "elapsed_seconds": round(self.elapsed_seconds, 2),
            "message": self.message,
            "warnings": self.warnings,
            "verification": self.verification.to_dict() if self.verification else None,
        }


def _calibre_env() -> dict[str, str]:
    """Return an isolated environment for Calibre CLI so config/cache stay portable."""
    env = dict(os.environ)
    runtime_root = Path(__file__).resolve().parent.parent / ".calibre_runtime"
    cfg_dir = runtime_root / "config"
    cache_dir = runtime_root / "cache"
    tmp_dir = runtime_root / "tmp"
    for d in (cfg_dir, cache_dir, tmp_dir):
        d.mkdir(parents=True, exist_ok=True)
    env.setdefault("CALIBRE_CONFIG_DIRECTORY", str(cfg_dir))
    env.setdefault("CALIBRE_CACHE_DIRECTORY", str(cache_dir))
    env.setdefault("CALIBRE_TEMP_DIR", str(tmp_dir))
    return env


def _require_ebook_convert() -> Path:
    binary = find_calibre_binary("ebook-convert")
    if not binary:
        raise RuntimeError(
            "未检测到 Calibre 的 ebook-convert。请先安装 Calibre：\n"
            "  winget install --id calibre.calibre -e\n"
            "或从 https://calibre-ebook.com/download_windows 下载安装。"
        )
    return binary


def _postprocess_pdf_metadata(
    pdf_path: Path,
    source_info: Optional[EbookInspection],
    source_path: Path,
) -> list[str]:
    """Ensure PDF metadata (title, author, subject, keywords/tags) is faithfully preserved."""
    warnings: list[str] = []
    fallback_title, fallback_authors = parse_zlibrary_filename(source_path)

    doc = pymupdf.open(str(pdf_path))
    try:
        meta = dict(doc.metadata or {})
        changed = False

        desired_title = (source_info.title if source_info and source_info.title else "") or meta.get("title") or fallback_title
        desired_authors = (
            ", ".join(source_info.authors)
            if source_info and source_info.authors
            else (meta.get("author") or ", ".join(fallback_authors))
        )
        desired_tags = source_info.tags if source_info and source_info.tags else []

        if desired_title and meta.get("title") != desired_title:
            meta["title"] = desired_title
            changed = True
        if desired_authors and meta.get("author") != desired_authors:
            meta["author"] = desired_authors
            changed = True
        if desired_tags:
            joined_tags = ", ".join(desired_tags)
            if meta.get("keywords") != joined_tags:
                meta["keywords"] = joined_tags
                changed = True
            if not meta.get("subject"):
                meta["subject"] = joined_tags
                changed = True

        if source_info and source_info.toc_count > 0 and len(doc.get_toc()) == 0:
            warnings.append("源 EPUB 包含目录，但生成的 PDF 未检测到侧边栏大纲，请检查源 EPUB 的 NCX/Nav 结构。")

        if changed:
            doc.set_metadata(meta)
            tmp_path = pdf_path.with_suffix(".tmp.pdf")
            doc.save(str(tmp_path), deflate=True, garbage=2)
            doc.close()
            os.replace(tmp_path, pdf_path)
            return warnings
    finally:
        if not doc.is_closed:
            doc.close()

    return warnings


def _postprocess_epub_metadata(
    epub_path: Path,
    source_info: EbookInspection,
    source_path: Path,
) -> list[str]:
    """Use Calibre's ebook-meta to guarantee title, authors, and dc:subject tags on output EPUB."""
    warnings: list[str] = []
    ebook_meta = find_calibre_binary("ebook-meta")
    if not ebook_meta:
        return warnings

    fallback_title, fallback_authors = parse_zlibrary_filename(source_path)
    title = source_info.title or fallback_title
    authors = " & ".join(source_info.authors) if source_info.authors else " & ".join(fallback_authors)
    tags = ",".join(source_info.tags) if source_info.tags else ""

    cmd = [str(ebook_meta), str(epub_path)]
    if title:
        cmd.extend(["--title", title])
    if authors:
        cmd.extend(["--authors", authors])
    if tags:
        cmd.extend(["--tags", tags])

    if len(cmd) > 2:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=_calibre_env())
        if proc.returncode != 0:
            warnings.append(f"ebook-meta 回填标签时返回非零状态: {proc.stderr.strip()[:200]}")
    return warnings


def convert_epub_to_pdf(
    source_path: Path | str,
    target_path: Path | str,
    preset: str = "tablet",
    cover_mode: str = "adaptive",
    cover_style: str = "wave",
    cover_palette: str = "auto",
    cover_motif: str = "auto",
    cover_layout: str = "auto",
    font_preset: str = "editorial",
    body_font: Optional[str] = None,
    heading_font: Optional[str] = None,
    font_size: Optional[int] = None,
    add_toc_page: bool = False,
    overwrite: bool = False,
    verify: bool = True,
) -> ConversionResult:
    """Convert EPUB (or MOBI/AZW3) to PDF preserving selectable text, TOC outline, links, and tags."""
    src = Path(source_path)
    dst = Path(target_path)
    direction = f"{src.suffix.lower().lstrip('.')}2pdf"

    if dst.exists() and not overwrite:
        return ConversionResult(
            source_path=str(src),
            target_path=str(dst),
            direction=direction,
            status="skipped_exists",
            message="目标文件已存在（使用 --overwrite 可覆盖）",
        )

    ebook_convert = _require_ebook_convert()
    layout = PDF_PRESETS.get(preset, PDF_PRESETS["tablet"])
    font_profile = resolve_font_profile(font_preset=font_preset, body_font=body_font, heading_font=heading_font)
    effective_font_size = font_size if (font_size is not None and font_size > 0) else layout.default_font_size

    src_info: Optional[EbookInspection] = None
    if src.suffix.lower() == ".epub":
        try:
            src_info = inspect_epub(src)
        except Exception:
            src_info = None

    dst.parent.mkdir(parents=True, exist_ok=True)
    staging_dir = Path(__file__).resolve().parent.parent / ".calibre_runtime" / "staging"
    staging_dir.mkdir(parents=True, exist_ok=True)
    run_id = uuid.uuid4().hex
    staged_dst = staging_dir / f"{run_id}.pdf"
    staged_input_epub = staging_dir / f"{run_id}_clean_src.epub"
    staged_cover_png = staging_dir / f"{run_id}_wave_cover.png"
    prep_stats = {
        "notices_stripped": 0,
        "pub_removed": 0,
        "toc_relocated": 0,
        "toc_normalized": 0,
        "toc_generated": 0,
    }
    convert_src = src
    if src.suffix.lower() == ".epub":
        prep_stats = prepare_epub_for_pdf(src, staged_input_epub, sans_font=font_profile.calibre_sans)
        if any(prep_stats.values()) and staged_input_epub.exists():
            convert_src = staged_input_epub
    start = time.perf_counter()

    css_text = build_extra_css(layout, font_profile=font_profile)
    with tempfile.NamedTemporaryFile("w", suffix=".css", encoding="utf-8", delete=False) as css_file:
        css_file.write(css_text)
        css_path = Path(css_file.name)

    try:
        cmd = [
            str(ebook_convert),
            str(convert_src),
            str(staged_dst),
            "--pdf-default-font-size", str(effective_font_size),
            "--pdf-mono-font-size", str(layout.mono_font_size),
            "--pdf-page-margin-top", str(layout.margin_top),
            "--pdf-page-margin-bottom", str(layout.margin_bottom),
            "--pdf-page-margin-left", str(layout.margin_left),
            "--pdf-page-margin-right", str(layout.margin_right),
            "--pdf-serif-family", font_profile.calibre_serif,
            "--pdf-sans-family", font_profile.calibre_sans,
            "--pdf-standard-font", font_profile.standard_font,
            "--preserve-cover-aspect-ratio",
            "--pdf-page-numbers",
            "--extra-css", str(css_path),
        ]
        if layout.custom_size:
            cmd.extend(["--custom-size", layout.custom_size, "--unit", layout.unit])
        elif layout.paper_size:
            cmd.extend(["--paper-size", layout.paper_size])
        if add_toc_page:
            cmd.append("--pdf-add-toc")

        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=_calibre_env())
        elapsed = time.perf_counter() - start

        if proc.returncode != 0 or not staged_dst.exists():
            err_tail = (proc.stderr or proc.stdout or "").strip()[-500:]
            return ConversionResult(
                source_path=str(src),
                target_path=str(dst),
                direction=direction,
                status="failed",
                elapsed_seconds=elapsed,
                message=f"ebook-convert 失败 (exit={proc.returncode}): {err_tail}",
            )

        cover_rebuilt = False
        if cover_style == "wave" and cover_mode != "none":
            fb_title, fb_authors = parse_zlibrary_filename(src)
            src_title_clean = (src_info.title if src_info and src_info.title else "").strip()
            if src_title_clean.lower() in {"unknown", "未知", "none"}:
                src_title_clean = ""
            src_authors_clean = [
                a for a in (src_info.authors if src_info and src_info.authors else [])
                if a and a.strip().lower() not in {"unknown", "未知", "none"}
            ]
            cov_title = src_title_clean or fb_title
            cov_authors = src_authors_clean or fb_authors
            cov_pub = src_info.publisher if src_info else ""
            cov_tags = src_info.tags if src_info else []
            generate_wave_cover_png(
                staged_cover_png,
                title=cov_title,
                authors=cov_authors,
                publisher=cov_pub,
                tags=cov_tags,
                source_path=src,
                palette_name=cover_palette,
                motif_name=cover_motif,
                layout_name=cover_layout,
            )
            cover_rebuilt = rebuild_pdf_cover_page(
                staged_dst,
                staged_cover_png.read_bytes(),
                cover_mode=cover_mode,
                insert_if_missing=True,
            )
        elif src.suffix.lower() == ".epub" and cover_mode != "none":
            cover_bytes = extract_epub_cover_bytes(src)
            if cover_bytes:
                cover_rebuilt = rebuild_pdf_cover_page(staged_dst, cover_bytes, cover_mode=cover_mode)

        blank_stripped = strip_blank_pdf_pages(staged_dst)
        toc_annotated = annotate_pdf_inline_toc_pages(staged_dst)
        warnings = _postprocess_pdf_metadata(staged_dst, src_info, src)
        shutil.copy2(staged_dst, dst)
        report = verify_conversion(dst, source_path=src, source_info=src_info) if verify else None
        if cover_rebuilt and cover_style == "wave":
            cover_note = f"，已生成统一波浪封面({cover_palette})"
        elif cover_rebuilt:
            cover_note = f"，封面已无损重建({cover_mode})"
        else:
            cover_note = ""
        notice_note = f"，已过滤阅读器提示 {prep_stats['notices_stripped']} 条" if prep_stats["notices_stripped"] else ""
        pub_count = prep_stats.get("pub_removed", 0) + blank_stripped
        pub_note = f"，已删去出版/空白页 {pub_count} 处" if pub_count else ""
        if prep_stats["toc_relocated"]:
            toc_pos_note = "，已将目录前置并统一小王子样式"
        elif prep_stats.get("toc_normalized"):
            toc_pos_note = "，已统一小王子样式目录"
        elif prep_stats["toc_generated"]:
            toc_pos_note = "，已生成小王子样式前置目录页"
        else:
            toc_pos_note = ""
        toc_note = f"，目录页码补全 {toc_annotated} 项" if toc_annotated else ""
        return ConversionResult(
            source_path=str(src),
            target_path=str(dst),
            direction=direction,
            status="success",
            elapsed_seconds=elapsed,
            message=f"转换成功（预设: {layout.name}{cover_note}{notice_note}{pub_note}{toc_pos_note}{toc_note}）",
            verification=report,
            warnings=warnings,
        )
    finally:
        css_path.unlink(missing_ok=True)
        staged_dst.unlink(missing_ok=True)
        staged_input_epub.unlink(missing_ok=True)
        staged_cover_png.unlink(missing_ok=True)


def convert_pdf_to_epub(
    source_path: Path | str,
    target_path: Path | str,
    cover_style: str = "wave",
    cover_palette: str = "auto",
    cover_motif: str = "auto",
    cover_layout: str = "auto",
    overwrite: bool = False,
    force_scanned: bool = False,
    verify: bool = True,
) -> ConversionResult:
    """Convert a text-based PDF to EPUB 3 preserving TOC, links, text, and metadata/tags."""
    src = Path(source_path)
    dst = Path(target_path)
    direction = "pdf2epub"

    if dst.exists() and not overwrite:
        return ConversionResult(
            source_path=str(src),
            target_path=str(dst),
            direction=direction,
            status="skipped_exists",
            message="目标文件已存在（使用 --overwrite 可覆盖）",
        )

    ebook_convert = _require_ebook_convert()
    src_info = inspect_pdf(src)

    if src_info.pdf_type == "scanned" and not force_scanned:
        return ConversionResult(
            source_path=str(src),
            target_path=str(dst),
            direction=direction,
            status="skipped_scanned",
            message="检测到该 PDF 为扫描/图片版（无可选文字层），已跳过。建议先用 pdf-craft / MinerU 做 OCR，或加 --force-scanned 强制转换。",
            warnings=list(src_info.warnings),
        )

    dst.parent.mkdir(parents=True, exist_ok=True)
    staging_dir = Path(__file__).resolve().parent.parent / ".calibre_runtime" / "staging"
    staging_dir.mkdir(parents=True, exist_ok=True)
    run_id = uuid.uuid4().hex
    staged_dst = staging_dir / f"{run_id}.epub"
    extracted_cover = staging_dir / f"{run_id}_cover.png"

    has_cover_page = detect_pdf_cover_page(src, extracted_cover)

    fallback_title, fallback_authors = parse_zlibrary_filename(src)
    title = src_info.title or fallback_title
    authors_list = src_info.authors or fallback_authors
    authors = " & ".join(authors_list)
    tags = ",".join(src_info.tags) if src_info.tags else ""

    use_generated_cover = cover_style == "wave"
    if use_generated_cover:
        generate_wave_cover_png(
            extracted_cover,
            title=title,
            authors=authors_list,
            publisher=src_info.publisher,
            tags=src_info.tags,
            source_path=src,
            palette_name=cover_palette,
            motif_name=cover_motif,
            layout_name=cover_layout,
        )

    cmd = [
        str(ebook_convert),
        str(src),
        str(staged_dst),
        "--epub-version", "3",
        "--enable-heuristics",
        "--unwrap-factor", "0.45",
        "--preserve-cover-aspect-ratio",
    ]
    if (use_generated_cover or has_cover_page) and extracted_cover.exists():
        cmd.extend(["--cover", str(extracted_cover)])
        if has_cover_page:
            cmd.append("--remove-first-image")
    else:
        cmd.append("--no-default-epub-cover")

    if title:
        cmd.extend(["--title", title])
    if authors:
        cmd.extend(["--authors", authors])
    if tags:
        cmd.extend(["--tags", tags])

    start = time.perf_counter()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=_calibre_env())
        elapsed = time.perf_counter() - start

        if proc.returncode != 0 or not staged_dst.exists():
            err_tail = (proc.stderr or proc.stdout or "").strip()[-500:]
            return ConversionResult(
                source_path=str(src),
                target_path=str(dst),
                direction=direction,
                status="failed",
                elapsed_seconds=elapsed,
                message=f"ebook-convert 失败 (exit={proc.returncode}): {err_tail}",
            )

        warnings = list(src_info.warnings)
        warnings.extend(_postprocess_epub_metadata(staged_dst, src_info, src))
        clean_stats = clean_epub_postprocess(staged_dst, remove_redundant_cover_page=has_cover_page)
        shutil.copy2(staged_dst, dst)
        report = verify_conversion(dst, source_path=src, source_info=src_info) if verify else None
        details = []
        if clean_stats["duplicate_cover_removed"]:
            details.append("封面已去重")
        elif not has_cover_page:
            details.append("未生成冗余封面")
        if clean_stats["nav_removed"] or clean_stats["ncx_removed"]:
            details.append(f"清理空目录项 {clean_stats['nav_removed']}/{clean_stats['ncx_removed']}")
        if clean_stats["ncx_generated"]:
            details.append("已生成双兼容 toc.ncx")
        if clean_stats.get("pub_removed"):
            details.append(f"已删去出版信息 {clean_stats['pub_removed']} 处")
        if clean_stats["inline_toc_fixed"]:
            details.append(f"统一小王子样式目录 {clean_stats['inline_toc_fixed']} 项")
        detail_str = "，".join(details)
        msg = f"转换成功（EPUB 3{('，' + detail_str) if detail_str else ''}）"
        return ConversionResult(
            source_path=str(src),
            target_path=str(dst),
            direction=direction,
            status="success",
            elapsed_seconds=elapsed,
            message=msg,
            verification=report,
            warnings=warnings,
        )
    finally:
        staged_dst.unlink(missing_ok=True)
        extracted_cover.unlink(missing_ok=True)
