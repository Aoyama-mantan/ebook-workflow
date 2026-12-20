"""Inspect EPUB and PDF files for text selectability, TOC, links, and metadata/tags."""

from __future__ import annotations

import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pymupdf
from lxml import etree, html as lxml_html


@dataclass
class EbookInspection:
    path: str
    format: str  # "epub" or "pdf"
    file_size_bytes: int
    title: str = ""
    authors: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    language: str = ""
    publisher: str = ""
    page_or_chapter_count: int = 0
    toc_count: int = 0
    toc_sample: list[tuple[int, str]] = field(default_factory=list)
    internal_link_count: int = 0
    external_link_count: int = 0
    selectable_text_chars: int = 0
    selectable_text_ratio: float = 1.0  # fraction of sampled pages with selectable text
    pdf_type: str = "n/a"  # "text", "mixed", "scanned", or "n/a"
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "format": self.format,
            "file_size_bytes": self.file_size_bytes,
            "title": self.title,
            "authors": self.authors,
            "tags": self.tags,
            "language": self.language,
            "publisher": self.publisher,
            "page_or_chapter_count": self.page_or_chapter_count,
            "toc_count": self.toc_count,
            "toc_sample": self.toc_sample[:10],
            "internal_link_count": self.internal_link_count,
            "external_link_count": self.external_link_count,
            "selectable_text_chars": self.selectable_text_chars,
            "selectable_text_ratio": round(self.selectable_text_ratio, 3),
            "pdf_type": self.pdf_type,
            "warnings": self.warnings,
        }


def _split_tags(raw: str) -> list[str]:
    if not raw:
        return []
    parts = re.split(r"[,;，；、\n]+", raw)
    seen: set[str] = set()
    result: list[str] = []
    for part in parts:
        cleaned = part.strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            result.append(cleaned)
    return result


def parse_zlibrary_filename(path: Path) -> tuple[str, list[str]]:
    """Fallback title & author extraction from typical Z-Library filenames."""
    stem = path.stem
    stem = re.sub(r"^\(NEW\)\s*", "", stem, flags=re.IGNORECASE)
    stem = re.sub(r"[\s_]*\(Z-Library\)[\s_]*$", "", stem, flags=re.IGNORECASE)
    stem = re.sub(r"[\s_]*\(z-library\.sk.*?\)[\s_]*$", "", stem, flags=re.IGNORECASE)
    m = re.match(r"^(.*?)[\s_]*\(([^()]+)\)[\s_]*$", stem)
    if m:
        title = m.group(1).strip(" _")
        author_raw = m.group(2).strip(" _")
        authors = [a.strip() for a in re.split(r"[,;，；/&]+", author_raw) if a.strip() and a.strip().lower() != "etc."]
        return title, authors
    return stem.strip(" _"), []


def inspect_pdf(path: Path | str, max_sample_pages: int = 30) -> EbookInspection:
    """Inspect a PDF for text selectability, TOC outline, links, and metadata/tags."""
    p = Path(path)
    info = EbookInspection(
        path=str(p),
        format="pdf",
        file_size_bytes=p.stat().st_size if p.exists() else 0,
    )
    doc = pymupdf.open(str(p))
    try:
        page_count = len(doc)
        info.page_or_chapter_count = page_count

        meta = doc.metadata or {}
        info.title = (meta.get("title") or "").strip()
        author_str = (meta.get("author") or "").strip()
        info.authors = [a.strip() for a in re.split(r"[,;，；]+", author_str) if a.strip()] if author_str else []
        keywords = _split_tags(meta.get("keywords") or "")
        subject = _split_tags(meta.get("subject") or "")
        combined_tags: list[str] = []
        seen_tags: set[str] = set()
        for t in keywords + subject:
            if t.lower() not in seen_tags:
                seen_tags.add(t.lower())
                combined_tags.append(t)
        info.tags = combined_tags

        toc = doc.get_toc(simple=True)
        info.toc_count = len(toc)
        info.toc_sample = [(lvl, title) for lvl, title, _ in toc[:15]]

        if page_count == 0:
            info.pdf_type = "empty"
            info.selectable_text_ratio = 0.0
            return info

        # Sample pages evenly for text selectability; scan all pages for links if <= 300 pages
        if page_count <= max_sample_pages:
            sample_indices = list(range(page_count))
        else:
            step = page_count / max_sample_pages
            sample_indices = sorted({min(page_count - 1, int(i * step)) for i in range(max_sample_pages)})

        pages_with_text = 0
        total_chars = 0
        for idx in sample_indices:
            txt = doc[idx].get_text("text").strip()
            chars = len(txt)
            total_chars += chars
            if chars >= 25:
                pages_with_text += 1

        info.selectable_text_chars = total_chars
        info.selectable_text_ratio = pages_with_text / len(sample_indices)
        if info.selectable_text_ratio >= 0.7:
            info.pdf_type = "text"
        elif info.selectable_text_ratio >= 0.2:
            info.pdf_type = "mixed"
        else:
            info.pdf_type = "scanned"
            info.warnings.append("PDF 疑似为扫描/图片版，可选文字比例极低，直接转 EPUB 建议先经过 OCR（如 pdf-craft / MinerU）。")

        link_indices = range(page_count) if page_count <= 5000 else sample_indices
        internal_links = 0
        external_links = 0
        for idx in link_indices:
            for link in doc[idx].get_links():
                kind = link.get("kind")
                if kind in (pymupdf.LINK_GOTO, pymupdf.LINK_NAMED):
                    internal_links += 1
                elif kind == pymupdf.LINK_URI or link.get("uri"):
                    external_links += 1
        info.internal_link_count = internal_links
        info.external_link_count = external_links
    finally:
        doc.close()

    return info


def _parse_ncx_toc(zf: zipfile.ZipFile, ncx_path: str) -> list[tuple[int, str]]:
    items: list[tuple[int, str]] = []
    try:
        root = etree.fromstring(zf.read(ncx_path))
    except Exception:
        return items

    def walk(node: etree._Element, level: int) -> None:
        for child in node:
            if not isinstance(child.tag, str):
                continue
            tag = etree.QName(child).localname
            if tag == "navPoint":
                label = "".join(child.xpath("./*[local-name()='navLabel']/*[local-name()='text']/text()")).strip()
                if label:
                    items.append((level, label))
                walk(child, level + 1)

    nav_maps = root.xpath("//*[local-name()='navMap']")
    if nav_maps:
        walk(nav_maps[0], 1)
    return items


def _parse_nav_toc(zf: zipfile.ZipFile, nav_path: str) -> list[tuple[int, str]]:
    items: list[tuple[int, str]] = []
    try:
        doc = lxml_html.fromstring(zf.read(nav_path))
    except Exception:
        return items

    navs = doc.xpath("//nav[contains(@*[local-name()='type'], 'toc')] | //nav")
    if not navs:
        return items

    def walk_list(ol_elem: Any, level: int) -> None:
        for li in ol_elem.xpath("./li"):
            a_texts = li.xpath("./a//text() | ./span//text()")
            label = " ".join(t.strip() for t in a_texts if t.strip()).strip()
            if label:
                items.append((level, label))
            for sub_ol in li.xpath("./ol | ./ul"):
                walk_list(sub_ol, level + 1)

    for ol in navs[0].xpath(".//ol | .//ul"):
        walk_list(ol, 1)
        break
    return items


def inspect_epub(path: Path | str, max_sample_chapters: int = 40) -> EbookInspection:
    """Inspect an EPUB directly via ZIP + lxml for metadata, tags, TOC, links, and text."""
    p = Path(path)
    info = EbookInspection(
        path=str(p),
        format="epub",
        file_size_bytes=p.stat().st_size if p.exists() else 0,
    )
    with zipfile.ZipFile(p, "r") as zf:
        names = set(zf.namelist())
        if "META-INF/container.xml" not in names:
            info.warnings.append("EPUB 缺少 META-INF/container.xml")
            return info

        container_root = etree.fromstring(zf.read("META-INF/container.xml"))
        rootfiles = container_root.xpath("//*[local-name()='rootfile']/@full-path")
        if not rootfiles:
            info.warnings.append("EPUB container.xml 中未找到 OPF 路径")
            return info

        opf_path = rootfiles[0]
        opf_dir = posixpath.dirname(opf_path)
        opf_root = etree.fromstring(zf.read(opf_path))

        # Metadata
        titles = opf_root.xpath("//*[local-name()='metadata']/*[local-name()='title']/text()")
        info.title = titles[0].strip() if titles else ""
        info.authors = [
            a.strip()
            for a in opf_root.xpath("//*[local-name()='metadata']/*[local-name()='creator']/text()")
            if a.strip()
        ]
        raw_subjects = opf_root.xpath("//*[local-name()='metadata']/*[local-name()='subject']/text()")
        tags: list[str] = []
        seen_tags: set[str] = set()
        for subj in raw_subjects:
            for t in _split_tags(subj):
                if t.lower() not in seen_tags:
                    seen_tags.add(t.lower())
                    tags.append(t)
        info.tags = tags
        langs = opf_root.xpath("//*[local-name()='metadata']/*[local-name()='language']/text()")
        info.language = langs[0].strip() if langs else ""
        pubs = opf_root.xpath("//*[local-name()='metadata']/*[local-name()='publisher']/text()")
        info.publisher = pubs[0].strip() if pubs else ""

        # Manifest mapping
        manifest: dict[str, tuple[str, str, str]] = {}
        nav_href: str | None = None
        ncx_href: str | None = None
        for item in opf_root.xpath("//*[local-name()='manifest']/*[local-name()='item']"):
            item_id = item.get("id", "")
            href = item.get("href", "")
            media_type = item.get("media-type", "")
            props = item.get("properties", "")
            full_href = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else posixpath.normpath(href)
            manifest[item_id] = (full_href, media_type, props)
            if "nav" in props.split():
                nav_href = full_href
            if media_type == "application/x-dtbncx+xml":
                ncx_href = full_href

        # TOC
        toc_items: list[tuple[int, str]] = []
        if nav_href and nav_href in names:
            toc_items = _parse_nav_toc(zf, nav_href)
        if not toc_items and ncx_href and ncx_href in names:
            toc_items = _parse_ncx_toc(zf, ncx_href)
        info.toc_count = len(toc_items)
        info.toc_sample = toc_items[:15]

        # Spine chapters & links
        spine_ids = opf_root.xpath("//*[local-name()='spine']/*[local-name()='itemref']/@idref")
        info.page_or_chapter_count = len(spine_ids)
        sample_ids = spine_ids[:max_sample_chapters]
        total_chars = 0
        internal_links = 0
        external_links = 0
        for sid in sample_ids:
            if sid not in manifest:
                continue
            full_href, media_type, _ = manifest[sid]
            if full_href not in names or "html" not in media_type:
                continue
            try:
                raw_bytes = zf.read(full_href)
                doc = lxml_html.fromstring(raw_bytes)
                text = doc.text_content()
                total_chars += len(re.sub(r"\s+", "", text))
                for href in doc.xpath("//a/@href"):
                    href = href.strip()
                    if not href:
                        continue
                    parsed = urlparse(href)
                    if parsed.scheme in ("http", "https", "mailto"):
                        external_links += 1
                    else:
                        internal_links += 1
            except Exception:
                continue

        info.selectable_text_chars = total_chars
        info.internal_link_count = internal_links
        info.external_link_count = external_links

    return info


def inspect_file(path: Path | str) -> EbookInspection:
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".pdf":
        return inspect_pdf(p)
    if ext == ".epub":
        return inspect_epub(p)
    raise ValueError(f"Unsupported file format for inspection: {ext}")
