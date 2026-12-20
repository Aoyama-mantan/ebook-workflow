"""Automated quality verification for converted EPUB and PDF files."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .inspector import EbookInspection, inspect_file


@dataclass
class VerificationReport:
    source_path: str
    target_path: str
    direction: str
    text_selectable_ok: bool
    toc_preserved_ok: bool
    links_preserved_ok: bool
    metadata_preserved_ok: bool
    grade: str  # "PASS", "WARN", "FAIL"
    summary_lines: list[str] = field(default_factory=list)
    source_info: Optional[EbookInspection] = None
    target_info: Optional[EbookInspection] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "target_path": self.target_path,
            "direction": self.direction,
            "text_selectable_ok": self.text_selectable_ok,
            "toc_preserved_ok": self.toc_preserved_ok,
            "links_preserved_ok": self.links_preserved_ok,
            "metadata_preserved_ok": self.metadata_preserved_ok,
            "grade": self.grade,
            "summary_lines": self.summary_lines,
            "source_info": self.source_info.to_dict() if self.source_info else None,
            "target_info": self.target_info.to_dict() if self.target_info else None,
        }


def verify_conversion(
    target_path: Path | str,
    source_path: Optional[Path | str] = None,
    source_info: Optional[EbookInspection] = None,
) -> VerificationReport:
    """Verify selectable text, TOC bookmarks, hyperlinks, and tags/metadata on the converted file."""
    tgt = Path(target_path)
    tgt_info = inspect_file(tgt)

    src_info = source_info
    if src_info is None and source_path is not None:
        src = Path(source_path)
        if src.suffix.lower() in (".epub", ".pdf") and src.exists():
            src_info = inspect_file(src)

    src_ext = Path(source_path).suffix.lower().lstrip(".") if source_path else "unknown"
    tgt_ext = tgt.suffix.lower().lstrip(".")
    direction = f"{src_ext}2{tgt_ext}"

    lines: list[str] = []

    # 1. Selectable text check
    if tgt_info.format == "pdf":
        text_ok = tgt_info.selectable_text_chars > 0 and tgt_info.selectable_text_ratio >= 0.5
        lines.append(
            f"[{'OK' if text_ok else 'FAIL'}] 可选文字: 抽样字符 {tgt_info.selectable_text_chars:,}，"
            f"含可选文字页比例 {tgt_info.selectable_text_ratio * 100:.0f}% ({tgt_info.pdf_type})"
        )
    else:
        text_ok = tgt_info.selectable_text_chars > 0
        lines.append(
            f"[{'OK' if text_ok else 'FAIL'}] 正文文字: 抽样章节提取字符 {tgt_info.selectable_text_chars:,}"
        )

    # 2. TOC / Outline check
    if src_info is not None and src_info.toc_count > 0:
        toc_ok = tgt_info.toc_count > 0
        lines.append(
            f"[{'OK' if toc_ok else 'WARN'}] 目录书签: 源文件 {src_info.toc_count} 项 -> 目标文件 {tgt_info.toc_count} 项"
        )
    else:
        toc_ok = True
        lines.append(f"[INFO] 目录书签: 目标文件 {tgt_info.toc_count} 项")

    # 3. Links / Jumps check
    src_links = (src_info.internal_link_count + src_info.external_link_count) if src_info else 0
    tgt_links = tgt_info.internal_link_count + tgt_info.external_link_count
    if src_info is not None and src_links > 0:
        links_ok = tgt_links > 0
        lines.append(
            f"[{'OK' if links_ok else 'WARN'}] 跳转链接: 源文件 {src_info.internal_link_count} 内部/{src_info.external_link_count} 外部 "
            f"-> 目标文件 {tgt_info.internal_link_count} 内部/{tgt_info.external_link_count} 外部"
        )
    else:
        links_ok = True
        lines.append(
            f"[INFO] 跳转链接: 目标文件 {tgt_info.internal_link_count} 内部/{tgt_info.external_link_count} 外部"
        )

    # 4. Metadata & Tags check
    meta_ok = bool(tgt_info.title)
    if src_info is not None and src_info.tags:
        preserved_tags = {t.lower() for t in tgt_info.tags}
        expected_tags = {t.lower() for t in src_info.tags}
        matched = len(expected_tags & preserved_tags)
        meta_ok = meta_ok and matched > 0
        lines.append(
            f"[{'OK' if meta_ok else 'WARN'}] 标签元数据: 书名='{tgt_info.title}', "
            f"作者={tgt_info.authors}, 标签保留 {matched}/{len(expected_tags)} ({tgt_info.tags[:6]})"
        )
    else:
        lines.append(
            f"[{'OK' if meta_ok else 'WARN'}] 标签元数据: 书名='{tgt_info.title}', "
            f"作者={tgt_info.authors}, 标签={tgt_info.tags[:6]}"
        )

    if not text_ok:
        grade = "FAIL"
    elif toc_ok and links_ok and meta_ok:
        grade = "PASS"
    else:
        grade = "WARN"

    return VerificationReport(
        source_path=str(source_path) if source_path else "",
        target_path=str(tgt),
        direction=direction,
        text_selectable_ok=text_ok,
        toc_preserved_ok=toc_ok,
        links_preserved_ok=links_ok,
        metadata_preserved_ok=meta_ok,
        grade=grade,
        summary_lines=lines,
        source_info=src_info,
        target_info=tgt_info,
    )
