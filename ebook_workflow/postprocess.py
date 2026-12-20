"""Post-processing fixes for EPUB <-> PDF covers, dual NCX/Nav TOC, and TOC layout."""

from __future__ import annotations

import io
import os
import posixpath
import re
import zipfile
from pathlib import Path
from typing import Any, Optional

import pymupdf
from lxml import etree
from PIL import Image

ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff\u00ad]+")
DOTTED_TOC_RE = re.compile(r"^\s*(.+?)\s*[\.·…•。]{4,}\s*(\d+|[ivxlcdm]+)?\s*$", re.IGNORECASE)
ROMAN_PAGE_NUM_RE = re.compile(r"^[ivxlcdm]{1,7}$", re.IGNORECASE)
TOC_HEADING_KEYWORDS = {"table of contents", "contents", "目录", "目 录", "目次"}
EREADER_NOTICE_PATTERNS = [
    re.compile(r"adjusting\s+(?:your\s+|the\s+)?(?:type|font)\s+size\s+may\s+(?:change|affect)\s+line\s+breaks", re.IGNORECASE),
    re.compile(r"landscape\s+mode\s+may\s+help\s+to\s+preserve\s+line\s+breaks", re.IGNORECASE),
    re.compile(r"for\s+(?:the\s+)?best\s+reading\s+experience.*?(?:font\s+size|landscape|portrait|e-?reader)", re.IGNORECASE),
    re.compile(r"(?:layout|formatting)\s+of\s+this\s+(?:ebook|e-book|digital\s+edition)\s+depends\s+on\s+your\s+(?:device|e-?reader|font)", re.IGNORECASE),
]
FRONTMATTER_BEFORE_TOC_KWS = ("titlepage", "扉页")
PUBLICATION_PAGE_FILENAME_KWS = (
    "copyright", "colophon", "cip", "imprint", "banquan", "credit",
    "版权", "出版", "制作信息", "制作团队",
)
PUBLICATION_STRONG_MARKERS = (
    "版权信息",
    "版权页",
    "图书版权",
    "版权与免责",
    "图书在版编目",
    "cip数据核字",
    "library of congress cataloging",
    "all rights reserved",
    "copyright notice",
    "版权所有",
    "版权声明",
    "侵权必究",
    "未经许可不得",
    "书名原文",
    "品牌方",
    "出品方",
    "出品人",
    "产品经理",
    "营销经理",
    "策划编辑",
    "特约编辑",
    "文字编辑",
    "责任编辑",
    "总编辑",
    "监制",
    "kindle电子书",
    "电子书制作",
    "数字制作",
    "出版发行",
    "发行方",
    "封面设计",
    "装帧设计",
    "责任印制",
    "印制",
    "经销",
    "开本",
    "印张",
    "字数",
    "版次",
    "印次",
    "定价",
    "isbn",
    "printed in the",
    "printed in china",
    "first published",
    "published by",
    "copyright ©",
    "z-lib",
    "zlib",
    "1lib",
    "更多电子书",
    "微信公众号",
    "关注这个微信号",
    "公众号名称",
    "公众号id",
    "微信号：",
    "微信号:",
    "找书和看书",
    "电子书分享",
    "制作信息",
    "※制作者※",
    "图源：",
    "录入：",
    "扫图：",
    "轻之国度",
    "仅供个人学习",
    "禁作商业用途",
    "禁止用于商业",
    "读累了记得休息",
    "百万电子书",
    "免费下载",
    "elib.cc",
    "epubw.com",
    "扫一扫",
    "测测在",
)
BODY_PROSE_GUARD_RE = re.compile(
    r"(?:^|\s)(?:第[一二三四五六七八九十百0-9]+[章节回部篇]|chapter\s+\d+|序言|前言|引言|导言|译序|译者序|后记|preface|introduction|prologue|epilogue)\b",
    re.IGNORECASE,
)
PUBLICATION_LINE_PATTERNS = [
    re.compile(r"图书在版编目|cip\s*数据核字|library\s+of\s+congress\s+cataloging", re.IGNORECASE),
    re.compile(r"(?:^|\b)isbn[\s:：\-]*[0-9xX\-]{9,}", re.IGNORECASE),
    re.compile(r"^(?:版权信息|版权页|图书版权|版权所有|版权声明|侵权必究|all\s+rights\s+reserved)", re.IGNORECASE),
    re.compile(r"^(?:出版发行|出版社|发行|发行方|品牌方|出品方|出品人|监制|策划编辑|特约编辑|文字编辑|产品经理|营销经理|制作团队|电子书制作|印刷|印制|经销|装帧设计|封面设计|责任编辑|责任校对|责任印制|版次|印次|开本|印张|字数|定价|书号|书名原文)\s*[：:|]", re.IGNORECASE),
    re.compile(r"^(?:published\s+by|first\s+published|printed\s+in|copyright\s*©|©\s*\d{4})", re.IGNORECASE),
    re.compile(r"^[\u4e00-\u9fffA-Za-z0-9·\s]{1,24}(?:出版社|出版公司|印书馆|出版集团)(?:出版|发行)?$"),
    re.compile(r"^[\u4e00-\u9fffA-Za-z0-9·\s]{2,18}\s*出品$"),
    re.compile(r"(?:z-?lib|1lib|电子书下载|更多免费电子书|关注公众号|扫码下载)", re.IGNORECASE),
]
CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")

TOC_ITEM_CSS = (
    "\n/* ebook-workflow clean unified Little-Prince-style TOC styling */\n"
    "div.ebook-toc-wrap { max-width: 38em; margin: 1em auto; padding: 0 0.5em; }\n"
    "h2.ebook-toc-heading { text-align: left; margin: 0.2em 0 0.9em; padding-bottom: 0.35em; font-size: 1.55em; font-weight: bold; color: #111827; border-bottom: 1.5px solid #111827; break-after: avoid; page-break-after: avoid; }\n"
    "p.ebook-toc-item { margin: 0.24em 0; padding: 0; text-indent: 0; text-align: left; line-height: 1.44; break-inside: avoid; page-break-inside: avoid; }\n"
    "p.ebook-toc-item a { display: flex; justify-content: space-between; align-items: baseline; gap: 0.8em; width: 100%; color: #1a5fb4; text-decoration: none; border-bottom: 1px dotted #9ab3d5; padding-bottom: 0.14em; }\n"
    "p.ebook-toc-item span.ebook-toc-title { flex: 1 1 auto; text-align: left; }\n"
    "p.ebook-toc-item span.ebook-toc-page { flex: 0 0 auto; color: #1a5fb4; font-size: 0.92em; font-weight: 600; }\n"
)


def _clean_text(s: str) -> str:
    s = ZERO_WIDTH_RE.sub("", s or "")
    return re.sub(r"\s+", " ", s).strip()


def _is_ereader_notice(text: str) -> bool:
    if not text or len(text) > 350:
        return False
    return any(pat.search(text) for pat in EREADER_NOTICE_PATTERNS)


def _is_publication_line(text: str) -> bool:
    if not text or len(text) > 260:
        return False
    return any(pat.search(text) for pat in PUBLICATION_LINE_PATTERNS)


def _strip_publication_paragraphs_from_root(root: etree._Element) -> int:
    removed = 0
    for el in list(root.xpath("//*[local-name()='p' or local-name()='div' or local-name()='li']")):
        if el.xpath(".//*[local-name()='p' or local-name()='div' or local-name()='li']"):
            continue
        txt = _clean_text("".join(el.itertext()))
        if not _is_publication_line(txt):
            continue
        parent = el.getparent()
        if parent is not None:
            parent.remove(el)
            removed += 1
    return removed


def _is_publication_info_page(raw_bytes: bytes, file_href: str) -> bool:
    """Detect pure copyright / CIP / colophon / brand-imprint / production-credit pages safely."""
    base_lower = posixpath.basename(file_href).lower()
    if "titlepage" in base_lower or "cover" in base_lower:
        return False
    parser = etree.XMLParser(recover=True, remove_blank_text=False)
    root = etree.fromstring(raw_bytes, parser=parser)
    if root is None:
        return False
    links = root.xpath("//*[local-name()='body']//*[local-name()='a'][@href]")
    if len(links) >= 4:
        return False
    text = _clean_text("".join(root.xpath("//*[local-name()='body']//text()")))
    if not text or len(text) > 2200:
        return False
    if len(text) > 500 and BODY_PROSE_GUARD_RE.search(text[:300]):
        return False
    lower = text.lower()
    if len(text) <= 2200 and not BODY_PROSE_GUARD_RE.search(text[:200]) and re.match(
        r"^(?:未知\s+)?(?:版权信息|版权页|图书版权|版权说明|版权声明|制作信息|※\s*制作者\s*※|制作者与logo|copyright(?:\s+page)?)\b",
        text,
        re.IGNORECASE,
    ):
        return True
    if len(text) <= 1000 and any(
        ad in lower
        for ad in (
            "关注这个微信号", "公众号名称", "公众号id", "如果你不知道读什么书",
            "轻之国度", "仅供个人学习", "禁作商业用途", "禁止用于商业",
            "※制作者※", "制作者与logo",
            "读累了记得休息", "百万电子书", "elib.cc", "epubw.com", "扫一扫",
            "官方微博", "官方微信", "豆瓣小站", "更多好书",
        )
    ):
        return True
    if len(text) <= 220 and re.search(r"(?:^|\s)[\u4e00-\u9fffA-Za-z0-9·]{2,18}\s*出品(?:\s|$)", text):
        return True
    role_hits = len(
        re.findall(
            r"(?:产品经理|装帧设计|封面设计|监制|营销经理|出品人|策划编辑|责任编辑|电子书制作|kindle电子书|品牌方|出品方)",
            lower,
        )
    )
    if len(text) <= 650 and role_hits >= 2:
        return True
    if (
        len(text) <= 240
        and not BODY_PROSE_GUARD_RE.search(text)
        and re.search(r"(?:出版社|出版公司|印书馆|出版集团|品牌方|出品方)", text)
        and re.search(r"(?:作者|译者|著|译)", text)
    ):
        return True
    hits = sum(1 for kw in PUBLICATION_STRONG_MARKERS if kw in lower)
    fn_hit = any(kw in base_lower for kw in PUBLICATION_PAGE_FILENAME_KWS)
    if fn_hit and hits >= 1:
        return True
    if hits >= 2:
        return True
    if hits >= 1 and len(text) <= 450 and any(
        strong in lower
        for strong in (
            "图书在版编目", "cip数据核字", "isbn", "library of congress cataloging",
            "all rights reserved", "版权所有", "版权信息", "版权页", "品牌方", "出品人",
        )
    ):
        return True
    return False


def _is_landmarks_nav_page(raw_bytes: bytes) -> bool:
    """Detect hidden EPUB3 landmarks nav pages included in spine that render as blank pages in PDF."""
    parser = etree.XMLParser(recover=True, remove_blank_text=False)
    root = etree.fromstring(raw_bytes, parser=parser)
    if root is None:
        return False
    nav_landmarks = root.xpath("//*[local-name()='nav'][contains(@type, 'landmarks') or @id='landmarks']")
    text = _clean_text("".join(root.xpath("//*[local-name()='body']//text()")))
    links = root.xpath("//*[local-name()='body']//*[local-name()='a']")
    if nav_landmarks and len(text) <= 180 and len(links) <= 4:
        return True
    if len(text) <= 120 and len(links) <= 4 and "landmarks" in text.lower() and (
        "table of contents" in text.lower() or "封面" in text or "目录" in text
    ):
        return True
    return False


def _is_frontmatter_titlepage_plate(raw_bytes: bytes, file_href: str) -> bool:
    """Detect publisher titlepage image / '扉页' plates in early spine slots (keeps cover/titlepage.xhtml)."""
    base_l = posixpath.basename(file_href).lower()
    if "cover" in base_l or base_l.startswith("titlepage"):
        return False
    parser = etree.XMLParser(recover=True, remove_blank_text=False)
    root = etree.fromstring(raw_bytes, parser=parser)
    if root is None:
        return False
    img_cnt = len(root.xpath("//*[local-name()='img' or local-name()='image']"))
    if img_cnt < 1:
        return False
    txt_only = _clean_text("".join(root.xpath("//*[local-name()='body']//text()")))
    alts = {(el.get("alt") or "").strip().lower() for el in root.xpath("//*[local-name()='img']")}
    if "titlepage" in alts and len(txt_only) <= 20:
        return True
    if txt_only.lower() in {"", "扉页", "titlepage", "title page", "half title", "版权", "版权页"}:
        return True
    return False


def _strip_opf_publisher(opf_root: etree._Element) -> int:
    removed = 0
    for pub_el in list(opf_root.xpath("//*[local-name()='metadata']/*[local-name()='publisher']")):
        parent = pub_el.getparent()
        if parent is not None:
            parent.remove(pub_el)
            removed += 1
    return removed


def _prune_removed_targets_from_nav_ncx(
    entries: dict[str, bytes],
    opf_root: etree._Element,
    opf_dir: str,
    removed_zip_hrefs: set[str],
) -> None:
    if not removed_zip_hrefs:
        return
    parser = etree.XMLParser(recover=True, remove_blank_text=False)
    for item in opf_root.xpath("//*[local-name()='manifest']/*[local-name()='item']"):
        href = item.get("href", "")
        media = item.get("media-type", "")
        props = (item.get("properties") or "").split()
        full = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else posixpath.normpath(href)
        if full not in entries:
            continue
        fdir = posixpath.dirname(full)
        if "nav" in props:
            root = etree.fromstring(entries[full], parser=parser)
            if root is not None:
                changed = False
                for li in list(root.xpath("//*[local-name()='nav']//*[local-name()='li']")):
                    a_els = li.xpath("./*[local-name()='a'][@href]")
                    if not a_els:
                        continue
                    p = (a_els[0].get("href") or "").split("#")[0].strip()
                    resolved = posixpath.normpath(posixpath.join(fdir, p)) if fdir else posixpath.normpath(p)
                    if resolved in removed_zip_hrefs and not li.xpath("./*[local-name()='ol' or local-name()='ul']/*[local-name()='li']"):
                        par = li.getparent()
                        if par is not None:
                            par.remove(li)
                            changed = True
                if changed:
                    entries[full] = etree.tostring(root, encoding="utf-8", xml_declaration=True)
        elif media == "application/x-dtbncx+xml":
            root = etree.fromstring(entries[full], parser=parser)
            if root is not None:
                changed = False
                for np in list(root.xpath("//*[local-name()='navPoint']")):
                    srcs = np.xpath("./*[local-name()='content']/@src")
                    if not srcs:
                        continue
                    p = srcs[0].split("#")[0].strip()
                    resolved = posixpath.normpath(posixpath.join(fdir, p)) if fdir else posixpath.normpath(p)
                    if resolved in removed_zip_hrefs and not np.xpath("./*[local-name()='navPoint']"):
                        par = np.getparent()
                        if par is not None:
                            par.remove(np)
                            changed = True
                if changed:
                    entries[full] = etree.tostring(root, encoding="utf-8", xml_declaration=True)


def _strip_notices_from_root(root: etree._Element) -> int:
    removed = 0
    for el in list(root.xpath("//*[local-name()='p' or local-name()='div']")):
        if el.xpath(".//*[local-name()='p' or local-name()='div']"):
            continue
        txt = _clean_text("".join(el.itertext()))
        if not _is_ereader_notice(txt):
            continue
        parent = el.getparent()
        if parent is None:
            continue
        prev = el.getprevious()
        if prev is not None:
            prev_cls = (prev.get("class") or "").lower()
            prev_txt = _clean_text("".join(prev.itertext()))
            if not prev_txt and ("pagebreak" in prev_cls or "break" in prev_cls):
                parent.remove(prev)
        parent.remove(el)
        removed += 1
    return removed


def _detect_inline_toc_candidate(
    raw_bytes: bytes,
    file_href: str,
    spine_hrefs: set[str],
    all_names: set[str],
) -> tuple[bool, str, list[tuple[str, str, int]]]:
    """Detect whether an EPUB XHTML file is primarily an inline Table of Contents page.

    Returns (is_toc, heading_text, [(label, resolved_href_from_zip_root, level), ...]).
    """
    parser = etree.XMLParser(recover=True, remove_blank_text=False)
    root = etree.fromstring(raw_bytes, parser=parser)
    if root is None:
        return False, "", []

    file_dir = posixpath.dirname(file_href)
    links = root.xpath("//*[local-name()='body']//*[local-name()='a'][@href]")
    if len(links) < 4:
        return False, "", []

    body_text = _clean_text("".join(root.xpath("//*[local-name()='body']//text()")))
    link_text_len = sum(len(_clean_text("".join(a.itertext()))) for a in links)

    heading_els = root.xpath(
        "//*[local-name()='body']//*["
        "local-name()='h1' or local-name()='h2' or local-name()='h3' or local-name()='h4' "
        "or local-name()='p' or (local-name()='div' and not(.//*[local-name()='a']))"
        "]"
    )
    first_heading = _clean_text("".join(heading_els[0].itertext())) if heading_els else ""
    has_toc_kw = (
        first_heading.lower() in TOC_HEADING_KEYWORDS
        or "toc" in posixpath.basename(file_href).lower()
        or "contents" in posixpath.basename(file_href).lower()
    )

    # Require links to make up the bulk of the non-heading page text so prose chapters aren't misclassified
    effective_len = max(1, len(body_text) - (len(first_heading) if has_toc_kw else 0))
    if not body_text or link_text_len / effective_len < 0.55:
        return False, "", []
    if not has_toc_kw and len(links) < 6:
        return False, "", []

    items: list[tuple[str, str, int]] = []
    distinct_targets: set[str] = set()
    for a in links:
        label = _clean_text("".join(a.itertext()))
        href = (a.get("href") or "").strip()
        if not label or not href:
            continue
        path_part, hash_sep, frag = href.partition("#")
        resolved = posixpath.normpath(posixpath.join(file_dir, path_part)) if (path_part and file_dir) else (posixpath.normpath(path_part) if path_part else file_href)
        if resolved in spine_hrefs:
            distinct_targets.add(resolved)
        # Keep level from ancestor class if present (e.g. sgc-toc-level1 -> 2, level2 -> 3)
        lvl = 1
        anc = a.getparent()
        while anc is not None:
            cls = (anc.get("class") or "").lower()
            if "level2" in cls or "sub2" in cls:
                lvl = max(lvl, 3)
                break
            if "level1" in cls or "sub1" in cls or "calibre_7" in cls:
                lvl = max(lvl, 2)
                break
            anc = anc.getparent()

        # Repair dead cover links like OPS/coverpage.html if titlepage exists
        if resolved not in all_names:
            if "cover" in resolved.lower():
                cover_candidates = [n for n in spine_hrefs if "titlepage" in n.lower() or "cover" in n.lower()]
                if cover_candidates:
                    resolved = cover_candidates[0]
                    frag = ""
                    hash_sep = ""
                else:
                    continue
            else:
                continue

        target_href = f"{resolved}{hash_sep}{frag}" if hash_sep else resolved
        items.append((label, target_href, lvl))

    distinct_hrefs = {tgt for _, tgt, _ in items}
    if len(items) < 4 or (len(distinct_targets) < 3 and not (has_toc_kw and len(distinct_hrefs) >= 3)):
        return False, "", []
    return True, first_heading, items


def _format_toc_bookmeta(book_title: str, book_author: str, is_cjk: bool) -> str:
    clean_t = _clean_text(book_title)
    clean_a = _clean_text(book_author)
    # Strip trailing spam/country tags lightly while keeping clean author name
    clean_a = re.sub(r"^\s*[【\[（(][^】\]）)]+[】\]）)]\s*", "", clean_a).strip()
    if not clean_t:
        return ""
    if clean_a and clean_a.lower() != "unknown":
        return f"{clean_t} · {clean_a}" if is_cjk else f"{clean_t}, by {clean_a}"
    return clean_t


def _build_pdf_friendly_toc_xhtml(
    heading: str,
    items: list[tuple[str, str, int]],
    toc_href: str,
    is_cjk: bool,
    sans_font: str = "Microsoft YaHei",
    book_title: str = "",
    book_author: str = "",
) -> bytes:
    """Build a clean, wrap-friendly inline TOC XHTML page for EPUB -> PDF (left '目录' heading + black underline rule)."""
    toc_dir = posixpath.dirname(toc_href)
    title_str = "目录" if is_cjk else "Table of Contents"

    ns = "http://www.w3.org/1999/xhtml"
    html_el = etree.Element(f"{{{ns}}}html", nsmap={None: ns})
    head = etree.SubElement(html_el, f"{{{ns}}}head")
    etree.SubElement(head, f"{{{ns}}}title").text = title_str
    etree.SubElement(head, f"{{{ns}}}meta", attrib={"http-equiv": "Content-Type", "content": "text/html; charset=utf-8"})
    style = etree.SubElement(head, f"{{{ns}}}style", type="text/css")
    style.text = (
        f"body {{ margin: 0; padding: 0; font-family: '{sans_font}', sans-serif; }}\n"
        f"h2.uf-toc-title {{ text-align: left; font-family: '{sans_font}', sans-serif; font-size: 1.55em; font-weight: bold; margin: 0 0 0.9em; padding-bottom: 0.35em; color: #111827; border-bottom: 1.5pt solid #111827; }}\n"
        "div.uf-toc-list { width: 100%; }\n"
        "p.uf-toc-item { margin: 0.34em 0; padding-right: 3.6em; line-height: 1.44; text-align: left; white-space: normal; word-wrap: break-word; overflow-wrap: anywhere; }\n"
        "p.uf-toc-lvl1 { padding-left: 0; font-weight: bold; font-size: 1.00em; margin-top: 0.50em; }\n"
        "p.uf-toc-lvl2 { padding-left: 1.3em; font-weight: normal; font-size: 0.94em; }\n"
        "p.uf-toc-lvl3 { padding-left: 2.6em; font-weight: normal; font-size: 0.90em; }\n"
        "p.uf-toc-item a { color: #1a5fb4 !important; text-decoration: none !important; }\n"
    )

    body = etree.SubElement(html_el, f"{{{ns}}}body")
    h2 = etree.SubElement(body, f"{{{ns}}}h2")
    h2.set("class", "uf-toc-title")
    h2.text = title_str

    wrap = etree.SubElement(body, f"{{{ns}}}div")
    wrap.set("class", "uf-toc-list")
    for label, target_full, lvl in items:
        path_part, hash_sep, frag = target_full.partition("#")
        rel_path = posixpath.relpath(path_part, toc_dir) if toc_dir else path_part
        rel_href = f"{rel_path}{hash_sep}{frag}" if hash_sep else rel_path
        p = etree.SubElement(wrap, f"{{{ns}}}p")
        lvl_clamped = min(3, max(1, lvl))
        p.set("class", f"uf-toc-item uf-toc-lvl{lvl_clamped}")
        a = etree.SubElement(p, f"{{{ns}}}a", href=rel_href)
        a.text = label

    return etree.tostring(html_el, encoding="utf-8", xml_declaration=True, pretty_print=True)


def _extract_toc_items_from_nav_or_ncx(
    entries: dict[str, bytes],
    opf_root: etree._Element,
    opf_dir: str,
) -> list[tuple[str, str, int]]:
    """Fallback TOC extraction from nav.xhtml or toc.ncx, returning [(label, zip_href, level)]."""
    nav_href: Optional[str] = None
    ncx_href: Optional[str] = None
    for item in opf_root.xpath("//*[local-name()='manifest']/*[local-name()='item']"):
        href = item.get("href", "")
        media = item.get("media-type", "")
        props = item.get("properties", "").split()
        full = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else posixpath.normpath(href)
        if "nav" in props:
            nav_href = full
        if media == "application/x-dtbncx+xml":
            ncx_href = full

    parser = etree.XMLParser(recover=True, remove_blank_text=False)
    items: list[tuple[str, str, int]] = []

    if nav_href and nav_href in entries:
        nav_dir = posixpath.dirname(nav_href)
        root = etree.fromstring(entries[nav_href], parser=parser)
        if root is not None:
            toc_navs = root.xpath("//*[local-name()='nav'][@*[local-name()='type']='toc' or @role='doc-toc'] | //*[local-name()='nav']")
            if toc_navs:
                def walk_ol(ol_el: etree._Element, lvl: int) -> None:
                    for li in ol_el.xpath("./*[local-name()='li']"):
                        a_els = li.xpath("./*[local-name()='a'][@href]")
                        if a_els:
                            lbl = _clean_text("".join(a_els[0].itertext()))
                            href = (a_els[0].get("href") or "").strip()
                            if lbl and href:
                                p, sep, f = href.partition("#")
                                full_p = posixpath.normpath(posixpath.join(nav_dir, p)) if nav_dir else posixpath.normpath(p)
                                items.append((lbl, f"{full_p}{sep}{f}" if sep else full_p, lvl))
                        for sub in li.xpath("./*[local-name()='ol' or local-name()='ul']"):
                            walk_ol(sub, lvl + 1)
                for ol in toc_navs[0].xpath("./*[local-name()='ol' or local-name()='ul']"):
                    walk_ol(ol, 1)
        if items:
            return items

    if ncx_href and ncx_href in entries:
        ncx_dir = posixpath.dirname(ncx_href)
        root = etree.fromstring(entries[ncx_href], parser=parser)
        if root is not None:
            def walk_np(parent_el: etree._Element, lvl: int) -> None:
                for np in parent_el.xpath("./*[local-name()='navPoint']"):
                    lbl = _clean_text("".join(np.xpath("./*[local-name()='navLabel']/*[local-name()='text']/text()")))
                    srcs = np.xpath("./*[local-name()='content']/@src")
                    if lbl and srcs:
                        p, sep, f = srcs[0].strip().partition("#")
                        full_p = posixpath.normpath(posixpath.join(ncx_dir, p)) if ncx_dir else posixpath.normpath(p)
                        items.append((lbl, f"{full_p}{sep}{f}" if sep else full_p, lvl))
                    walk_np(np, lvl + 1)
            for nm in root.xpath("//*[local-name()='navMap']"):
                walk_np(nm, 1)

    return items


def prepare_epub_for_pdf(
    src_epub: Path,
    staged_epub: Path,
    sans_font: str = "Microsoft YaHei",
) -> dict[str, int]:
    """Enforce the unified EPUB -> PDF style contract on a staged copy before Calibre conversion:
      1. Strip e-reader-only notices and publication/copyright/CIP/publisher info.
      2. Ensure inline Table of Contents is placed in the front (Cover -> Titlepage -> TOC -> Body),
         unifying front/back TOCs into Little-Prince style (book+author header, centered heading, wrap-safe blue links).
    Returns stats dict; if nothing changed, staged_epub is not written.
    """
    stats = {
        "notices_stripped": 0,
        "pub_removed": 0,
        "toc_relocated": 0,
        "toc_normalized": 0,
        "toc_generated": 0,
    }
    parser = etree.XMLParser(recover=True, remove_blank_text=False)

    with zipfile.ZipFile(src_epub, "r") as zin:
        names = zin.namelist()
        name_set = set(names)
        infos = {info.filename: info for info in zin.infolist()}
        entries = {n: zin.read(n) for n in names}

    # Step 1: strip e-reader-only notices
    for name in names:
        if not name.lower().endswith((".xhtml", ".html", ".htm")) or infos[name].file_size > 150_000:
            continue
        probe = entries[name].decode("utf-8", errors="replace").lower()
        if any(kw in probe for kw in ("line breaks", "landscape mode", "reading experience", "digital edition")):
            root = etree.fromstring(entries[name], parser=parser)
            if root is not None:
                cnt = _strip_notices_from_root(root)
                if cnt > 0:
                    entries[name] = etree.tostring(root, encoding="utf-8", xml_declaration=True)
                    stats["notices_stripped"] += cnt

    # Step 2: strip publication/copyright info and unify inline TOC in spine
    if "META-INF/container.xml" in entries:
        container = etree.fromstring(entries["META-INF/container.xml"], parser=parser)
        rootfiles = container.xpath("//*[local-name()='rootfile']/@full-path") if container is not None else []
        if rootfiles and rootfiles[0] in entries:
            opf_path = rootfiles[0]
            opf_dir = posixpath.dirname(opf_path)
            opf_root = etree.fromstring(entries[opf_path], parser=parser)
            manifest_el = opf_root.xpath("//*[local-name()='manifest']")[0]
            spine_el = opf_root.xpath("//*[local-name()='spine']")[0]

            if _strip_opf_publisher(opf_root):
                stats["pub_removed"] += 1

            manifest: dict[str, tuple[str, str]] = {}
            for item in manifest_el.xpath("./*[local-name()='item']"):
                iid = item.get("id", "")
                href = item.get("href", "")
                media = item.get("media-type", "")
                full = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else posixpath.normpath(href)
                manifest[iid] = (full, media)

            spine_refs = list(spine_el.xpath("./*[local-name()='itemref']"))
            spine_hrefs = {manifest[r.get("idref", "")][0] for r in spine_refs if r.get("idref", "") in manifest}

            title_txt = _clean_text("".join(opf_root.xpath("//*[local-name()='metadata']/*[local-name()='title']/text()")))
            author_txt = _clean_text(" / ".join(
                _clean_text(a) for a in opf_root.xpath("//*[local-name()='metadata']/*[local-name()='creator']/text()") if _clean_text(a)
            ))
            lang_txt = "".join(opf_root.xpath("//*[local-name()='metadata']/*[local-name()='language']/text()")).lower()
            is_cjk = lang_txt.startswith("zh") or bool(CJK_CHAR_RE.search(title_txt))

            # Remove pure publication/copyright/CIP/landmarks/titlepage plates and strip standalone publication lines
            removed_pub_hrefs: set[str] = set()
            total_spine = len(spine_refs)
            for idx, ref in enumerate(list(spine_refs)):
                iid = ref.get("idref", "")
                if iid not in manifest:
                    continue
                full_href, media = manifest[iid]
                if "html" not in media or full_href not in entries:
                    continue
                is_edge_page = idx < 16 or idx >= max(0, total_spine - 6)
                if not is_edge_page:
                    continue
                if _is_landmarks_nav_page(entries[full_href]):
                    spine_el.remove(ref)
                    removed_pub_hrefs.add(full_href)
                    stats["pub_removed"] += 1
                    continue
                if _is_publication_info_page(entries[full_href], full_href):
                    spine_el.remove(ref)
                    removed_pub_hrefs.add(full_href)
                    stats["pub_removed"] += 1
                    continue
                if idx == 0 and "cover" in posixpath.basename(full_href).lower():
                    root_cov = etree.fromstring(entries[full_href], parser=parser)
                    if root_cov is not None:
                        cov_imgs = len(root_cov.xpath("//*[local-name()='img' or local-name()='image']"))
                        cov_txt = _clean_text("".join(root_cov.xpath("//*[local-name()='body']//text()")))
                        if cov_imgs >= 1 and len(cov_txt) <= 20:
                            spine_el.remove(ref)
                            removed_pub_hrefs.add(full_href)
                            stats["pub_removed"] += 1
                            continue
                if idx < 5 and _is_frontmatter_titlepage_plate(entries[full_href], full_href):
                    spine_el.remove(ref)
                    removed_pub_hrefs.add(full_href)
                    stats["pub_removed"] += 1
                    continue
                # Remove trailing pure-image QR/promo gallery page right at the very end when an ad/pub page was already stripped
                if idx >= max(1, total_spine - 2) and removed_pub_hrefs:
                    root_tail = etree.fromstring(entries[full_href], parser=parser)
                    if root_tail is not None:
                        t_imgs = len(root_tail.xpath("//*[local-name()='img' or local-name()='image']"))
                        t_txt = _clean_text("".join(root_tail.xpath("//*[local-name()='body']//text()")))
                        if t_imgs >= 2 and len(t_txt) <= 4:
                            spine_el.remove(ref)
                            removed_pub_hrefs.add(full_href)
                            stats["pub_removed"] += 1
                            continue
                root = etree.fromstring(entries[full_href], parser=parser)
                if root is not None:
                    p_cnt = _strip_publication_paragraphs_from_root(root)
                    if p_cnt > 0:
                        entries[full_href] = etree.tostring(root, encoding="utf-8", xml_declaration=True)
                        stats["pub_removed"] += p_cnt

            if removed_pub_hrefs:
                _prune_removed_targets_from_nav_ncx(entries, opf_root, opf_dir, removed_pub_hrefs)
                spine_refs = list(spine_el.xpath("./*[local-name()='itemref']"))
                spine_hrefs = {manifest[r.get("idref", "")][0] for r in spine_refs if r.get("idref", "") in manifest}

            toc_positions: list[tuple[int, etree._Element, str, str, list[tuple[str, str, int]]]] = []
            for idx, ref in enumerate(spine_refs):
                iid = ref.get("idref", "")
                if iid not in manifest:
                    continue
                full_href, media = manifest[iid]
                if "html" not in media or full_href not in entries:
                    continue
                is_toc, heading, items = _detect_inline_toc_candidate(entries[full_href], full_href, spine_hrefs, name_set)
                if is_toc:
                    items = [
                        (lbl, tgt, lvl)
                        for lbl, tgt, lvl in items
                        if tgt.partition("#")[0] not in removed_pub_hrefs
                        and _clean_text(lbl).lower() not in {"版权信息", "版权页", "版权声明", "copyright"}
                        and not (tgt.partition("#")[0] == full_href and _clean_text(lbl).lower() in TOC_HEADING_KEYWORDS)
                    ]
                    if items:
                        toc_positions.append((idx, ref, full_href, heading, items))

            # Fallback: merge split-per-row TOC pages (e.g. part0000_split_000..008 where each page has 1-3 TOC links)
            if not toc_positions:
                i = 0
                while i < min(len(spine_refs), 20):
                    iid = spine_refs[i].get("idref", "")
                    if iid not in manifest:
                        i += 1
                        continue
                    fh, media = manifest[iid]
                    if "html" not in media or fh not in entries:
                        i += 1
                        continue
                    r0 = etree.fromstring(entries[fh], parser=parser)
                    if r0 is None:
                        i += 1
                        continue
                    txt0 = _clean_text("".join(r0.xpath("//*[local-name()='body']//text()")))
                    links0 = r0.xpath("//*[local-name()='body']//*[local-name()='a'][@href]")
                    if len(links0) in (1, 2, 3) and len(txt0) <= 100 and any(kw in txt0.lower() for kw in ("目录", "contents")):
                        run_items: list[tuple[str, str, int]] = []
                        run_refs: list[etree._Element] = []
                        j = i
                        while j < len(spine_refs):
                            jid = spine_refs[j].get("idref", "")
                            if jid not in manifest:
                                break
                            jfh, jmedia = manifest[jid]
                            if "html" not in jmedia or jfh not in entries:
                                break
                            rj = etree.fromstring(entries[jfh], parser=parser)
                            if rj is None:
                                break
                            jtxt = _clean_text("".join(rj.xpath("//*[local-name()='body']//text()")))
                            jlinks = rj.xpath("//*[local-name()='body']//*[local-name()='a'][@href]")
                            if not (1 <= len(jlinks) <= 3) or len(jtxt) > 100:
                                break
                            jdir = posixpath.dirname(jfh)
                            for a in jlinks:
                                lbl = _clean_text("".join(a.itertext()))
                                href = (a.get("href") or "").strip()
                                if not lbl or not href:
                                    continue
                                pp, hs, frag = href.partition("#")
                                res = posixpath.normpath(posixpath.join(jdir, pp)) if (pp and jdir) else (posixpath.normpath(pp) if pp else jfh)
                                if res not in removed_pub_hrefs and res in spine_hrefs and lbl.lower() not in {"版权信息", "版权页", "版权声明", "copyright", "扉页"}:
                                    run_items.append((lbl, f"{res}{hs}{frag}" if hs else res, 1))
                            run_refs.append(spine_refs[j])
                            j += 1
                        if len(run_refs) >= 4 and len(run_items) >= 3:
                            toc_positions.append((i, run_refs[0], fh, "目录" if is_cjk else "Table of Contents", run_items))
                            for extra_r in run_refs[1:]:
                                toc_positions.append((-1, extra_r, "", "", []))
                            break
                    i += 1

            # Determine insertion slot right after Cover / clean Titlepage (no copyright page left)
            insert_idx = 0
            for idx, ref in enumerate(spine_refs[:4]):
                iid = ref.get("idref", "")
                if iid not in manifest:
                    continue
                full_href, _ = manifest[iid]
                base_lower = posixpath.basename(full_href).lower()
                is_cover_or_front = (
                    "titlepage" in base_lower
                    or "cover" in base_lower
                    or any(kw in base_lower for kw in FRONTMATTER_BEFORE_TOC_KWS)
                )
                if is_cover_or_front:
                    insert_idx = idx + 1
                else:
                    break

            if toc_positions:
                first_idx, first_ref, first_href, first_heading, first_items = toc_positions[0]
                all_items: list[tuple[str, str, int]] = []
                seen_toc_keys: set[tuple[str, str]] = set()
                seen_toc_labels: set[str] = set()
                for lbl, tgt, lvl in first_items:
                    key = (_clean_text(lbl).lower(), tgt)
                    if key not in seen_toc_keys:
                        seen_toc_keys.add(key)
                        seen_toc_labels.add(_clean_text(lbl).lower())
                        all_items.append((lbl, tgt, lvl))
                prev_idx = first_idx
                for cur_idx, _, _, _, its in toc_positions[1:]:
                    # Merge only contiguous multi-page TOCs; skip duplicate full TOCs elsewhere in spine
                    if cur_idx == prev_idx + 1:
                        overlap = sum(1 for lbl, _, _ in its if _clean_text(lbl).lower() in seen_toc_labels)
                        if its and overlap / len(its) < 0.4:
                            for lbl, tgt, lvl in its:
                                key = (_clean_text(lbl).lower(), tgt)
                                if key not in seen_toc_keys:
                                    seen_toc_keys.add(key)
                                    seen_toc_labels.add(_clean_text(lbl).lower())
                                    all_items.append((lbl, tgt, lvl))
                            prev_idx = cur_idx
                entries[first_href] = _build_pdf_friendly_toc_xhtml(
                    first_heading,
                    all_items,
                    first_href,
                    is_cjk=is_cjk,
                    sans_font=sans_font,
                    book_title=title_txt,
                    book_author=author_txt,
                )
                for _, extra_ref, _, _, _ in toc_positions[1:]:
                    spine_el.remove(extra_ref)
                # Ensure Calibre never pushes a linear="no" front TOC to the back of the PDF
                first_ref.attrib.pop("linear", None)
                was_at_back = first_idx > insert_idx and first_idx >= max(2, len(spine_refs) // 2)
                if was_at_back:
                    spine_el.remove(first_ref)
                    spine_el.insert(min(insert_idx, len(list(spine_el))), first_ref)
                    stats["toc_relocated"] = 1
                else:
                    stats["toc_normalized"] = 1
                entries[opf_path] = etree.tostring(opf_root, encoding="utf-8", xml_declaration=True, pretty_print=True)
            else:
                # No inline TOC exists anywhere in spine -> generate one from nav.xhtml / toc.ncx
                nav_items = _extract_toc_items_from_nav_or_ncx(entries, opf_root, opf_dir)
                if len(nav_items) >= 3:
                    nav_is_cjk = is_cjk or bool(CJK_CHAR_RE.search("".join(lbl for lbl, _, _ in nav_items[:12])))
                    toc_zip_href = posixpath.join(opf_dir, "ebook_workflow_toc.xhtml") if opf_dir else "ebook_workflow_toc.xhtml"
                    entries[toc_zip_href] = _build_pdf_friendly_toc_xhtml(
                        "目录" if nav_is_cjk else "Table of Contents",
                        nav_items,
                        toc_zip_href,
                        is_cjk=nav_is_cjk,
                        sans_font=sans_font,
                        book_title=title_txt,
                        book_author=author_txt,
                    )
                    opf_ns = etree.QName(manifest_el).namespace
                    item_tag = f"{{{opf_ns}}}item" if opf_ns else "item"
                    ref_tag = f"{{{opf_ns}}}itemref" if opf_ns else "itemref"
                    rel_to_opf = posixpath.relpath(toc_zip_href, opf_dir) if opf_dir else toc_zip_href
                    new_id = "ebook_workflow_toc"
                    etree.SubElement(manifest_el, item_tag, id=new_id, href=rel_to_opf, attrib={"media-type": "application/xhtml+xml"})
                    new_ref = etree.Element(ref_tag, idref=new_id)
                    spine_el.insert(min(insert_idx, len(list(spine_el))), new_ref)
                    entries[opf_path] = etree.tostring(opf_root, encoding="utf-8", xml_declaration=True, pretty_print=True)
                    stats["toc_generated"] = 1
            if stats["pub_removed"] and opf_path in entries:
                entries[opf_path] = etree.tostring(opf_root, encoding="utf-8", xml_declaration=True, pretty_print=True)

    if not any(stats.values()):
        return stats

    staged_epub.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(staged_epub, "w") as zout:
        if "mimetype" in entries:
            zout.writestr("mimetype", entries["mimetype"], compress_type=zipfile.ZIP_STORED)
        for name, data in entries.items():
            if name == "mimetype":
                continue
            compress_type = infos[name].compress_type if name in infos else zipfile.ZIP_DEFLATED
            zout.writestr(name, data, compress_type=compress_type)

    return stats


def strip_ereader_notices_from_epub(src_epub: Path, staged_epub: Path) -> int:
    """Backward-compatible wrapper: strip notices only (for unit tests)."""
    res = prepare_epub_for_pdf(src_epub, staged_epub)
    return res["notices_stripped"]


def extract_epub_cover_bytes(epub_path: Path) -> Optional[bytes]:
    """Extract the lossless original cover image bytes from an EPUB."""
    try:
        with zipfile.ZipFile(epub_path, "r") as zf:
            names = set(zf.namelist())
            if "META-INF/container.xml" not in names:
                return None
            container = etree.fromstring(zf.read("META-INF/container.xml"))
            rootfiles = container.xpath("//*[local-name()='rootfile']/@full-path")
            if not rootfiles:
                return None
            opf_path = rootfiles[0]
            opf_dir = posixpath.dirname(opf_path)
            opf = etree.fromstring(zf.read(opf_path))

            cover_href: Optional[str] = None
            manifest_by_id: dict[str, tuple[str, str]] = {}
            for item in opf.xpath("//*[local-name()='manifest']/*[local-name()='item']"):
                item_id = item.get("id", "")
                href = item.get("href", "")
                media = item.get("media-type", "")
                props = item.get("properties", "").split()
                full_href = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else posixpath.normpath(href)
                manifest_by_id[item_id] = (full_href, media)
                if "cover-image" in props and media.startswith("image/"):
                    cover_href = full_href

            if not cover_href:
                meta_covers = opf.xpath("//*[local-name()='metadata']/*[local-name()='meta'][@name='cover']/@content")
                if meta_covers and meta_covers[0] in manifest_by_id:
                    href, media = manifest_by_id[meta_covers[0]]
                    if media.startswith("image/"):
                        cover_href = href

            if not cover_href:
                for full_href, media in manifest_by_id.values():
                    if media.startswith("image/") and "cover" in posixpath.basename(full_href).lower():
                        cover_href = full_href
                        break

            if cover_href and cover_href in names:
                return zf.read(cover_href)
    except Exception:
        return None
    return None


def _sample_edge_color(img: Image.Image) -> tuple[float, float, float]:
    """Compute normalized RGB (0..1) average color along the image border."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    samples = []
    step_x = max(1, w // 20)
    step_y = max(1, h // 20)
    for x in range(0, w, step_x):
        samples.append(rgb.getpixel((x, 0)))
        samples.append(rgb.getpixel((x, h - 1)))
    for y in range(0, h, step_y):
        samples.append(rgb.getpixel((0, y)))
        samples.append(rgb.getpixel((w - 1, y)))
    if not samples:
        return (1.0, 1.0, 1.0)
    r = sum(p[0] for p in samples) / len(samples) / 255.0
    g = sum(p[1] for p in samples) / len(samples) / 255.0
    b = sum(p[2] for p in samples) / len(samples) / 255.0
    return (r, g, b)


def rebuild_pdf_cover_page(
    pdf_path: Path,
    cover_bytes: bytes,
    cover_mode: str = "adaptive",
    insert_if_missing: bool = False,
) -> bool:
    """Rebuild PDF Page 0 using the original (or generated) cover image with zero cropping."""
    if cover_mode == "none" or not cover_bytes:
        return False

    with Image.open(io.BytesIO(cover_bytes)) as im:
        img_w, img_h = im.size
        edge_color = _sample_edge_color(im) if cover_mode == "fit" else (1.0, 1.0, 1.0)

    if img_w <= 0 or img_h <= 0:
        return False

    doc = pymupdf.open(str(pdf_path))
    try:
        if len(doc) == 0:
            return False

        pg0 = doc[0]
        pg0_text = _clean_text(pg0.get_text("text"))
        pg0_is_cover = len(pg0.get_images()) > 0 and len(pg0_text) <= 60
        if not pg0_is_cover and not insert_if_missing:
            return False

        toc = doc.get_toc(simple=False)
        meta = dict(doc.metadata or {})

        ref_rect = (doc[1].rect if len(doc) > 1 else pg0.rect) if pg0_is_cover else pg0.rect
        if cover_mode == "adaptive":
            page_w = ref_rect.width
            page_h = round(page_w * (img_h / img_w), 2)
            new_pg = doc.new_page(pno=0, width=page_w, height=page_h)
            new_pg.insert_image(pymupdf.Rect(0, 0, page_w, page_h), stream=cover_bytes, keep_proportion=False)
        else:
            page_w, page_h = ref_rect.width, ref_rect.height
            new_pg = doc.new_page(pno=0, width=page_w, height=page_h)
            new_pg.draw_rect(pymupdf.Rect(0, 0, page_w, page_h), color=None, fill=edge_color)
            scale = min(page_w / img_w, page_h / img_h)
            draw_w = img_w * scale
            draw_h = img_h * scale
            x0 = (page_w - draw_w) / 2.0
            y0 = (page_h - draw_h) / 2.0
            new_pg.insert_image(
                pymupdf.Rect(x0, y0, x0 + draw_w, y0 + draw_h),
                stream=cover_bytes,
                keep_proportion=True,
            )

        if pg0_is_cover:
            doc.delete_page(1)
        elif toc:
            # Inserted a new cover page at index 0: shift outline targets by +1
            shifted_toc = []
            for item in toc:
                lvl, title, pno = item[0], item[1], item[2]
                extra = dict(item[3]) if len(item) > 3 and isinstance(item[3], dict) else {}
                if "page" in extra and isinstance(extra["page"], int):
                    extra["page"] += 1
                shifted_toc.append([lvl, title, pno + 1, extra] if extra else [lvl, title, pno + 1])
            toc = shifted_toc

        if toc:
            doc.set_toc(toc)
        if meta:
            doc.set_metadata(meta)

        tmp_path = pdf_path.with_suffix(".covertmp.pdf")
        doc.save(str(tmp_path), deflate=True, garbage=2)
        doc.close()
        os.replace(tmp_path, pdf_path)
        return True
    finally:
        if not doc.is_closed:
            doc.close()


def strip_blank_pdf_pages(pdf_path: Path, max_front_scan: int = 8) -> int:
    """Remove blank spacer/overflow PDF pages (keeping Page 0 cover) and shift bookmarks/internal links."""
    doc = pymupdf.open(str(pdf_path))
    try:
        total = len(doc)
        if total <= 2:
            return 0

        blank_pages: list[int] = []
        pg0_has_cover = len(doc[0].get_images()) > 0 and len(_clean_text(doc[0].get_text("text"))) <= 60
        scan_indices = sorted(set(range(1, min(total, max_front_scan))) | set(range(max(1, total - 2), total)))
        for pno in scan_indices:
            pg = doc[pno]
            raw_txt = _clean_text(pg.get_text("text"))
            no_num = re.sub(r"^\d+$", "", raw_txt).strip()
            imgs = pg.get_images()
            if len(imgs) > 0:
                # Detect duplicate full-page original cover right after unified cover at Page 0
                if pno == 1 and pg0_has_cover and len(imgs) == 1 and not no_num:
                    pg_area = max(1.0, pg.rect.width * pg.rect.height)
                    img_area = sum(
                        max(0.0, (b[2] - b[0]) * (b[3] - b[1]))
                        for info in pg.get_image_info(xrefs=True)
                        for b in ([info.get("bbox")] if info.get("bbox") else [])
                    )
                    if img_area / pg_area >= 0.45:
                        blank_pages.append(pno)
                continue
            if not no_num and len(pg.get_drawings()) <= 4:
                blank_pages.append(pno)

        if not blank_pages:
            return 0

        blank_set = set(blank_pages)
        # Build old 0-based page -> new 0-based page mapping
        remap: dict[int, int] = {}
        new_idx = 0
        for old_idx in range(total):
            if old_idx in blank_set:
                continue
            remap[old_idx] = new_idx
            new_idx += 1

        def _map_old_page(old_p0: int) -> int:
            if old_p0 in remap:
                return remap[old_p0]
            for probe in range(old_p0 + 1, total):
                if probe in remap:
                    return remap[probe]
            return max(0, new_idx - 1)

        # Shift internal goto links BEFORE deleting pages
        for pno in range(total):
            if pno in blank_set:
                continue
            pg = doc[pno]
            for lnk in pg.get_links():
                if lnk.get("kind") == pymupdf.LINK_GOTO and lnk.get("page", -1) >= 0:
                    target_p0 = _map_old_page(lnk["page"])
                    if target_p0 != lnk["page"]:
                        new_lnk = dict(lnk)
                        new_lnk["page"] = target_p0
                        pg.delete_link(lnk)
                        pg.insert_link(new_lnk)

        toc = doc.get_toc(simple=False)
        shifted_toc = []
        for item in toc:
            lvl, title, pno_1b = item[0], item[1], item[2]
            new_p1b = _map_old_page(max(0, pno_1b - 1)) + 1
            extra = dict(item[3]) if len(item) > 3 and isinstance(item[3], dict) else {}
            if "page" in extra and isinstance(extra["page"], int):
                extra["page"] = max(0, new_p1b - 1)
            shifted_toc.append([lvl, title, new_p1b, extra] if extra else [lvl, title, new_p1b])

        meta = dict(doc.metadata or {})
        for pno in sorted(blank_pages, reverse=True):
            doc.delete_page(pno)

        if shifted_toc:
            doc.set_toc(shifted_toc)
        if meta:
            doc.set_metadata(meta)

        tmp_path = pdf_path.with_suffix(".blanktmp.pdf")
        doc.save(str(tmp_path), deflate=True, garbage=2)
        doc.close()
        os.replace(tmp_path, pdf_path)
        return len(blank_pages)
    finally:
        if not doc.is_closed:
            doc.close()


def annotate_pdf_inline_toc_pages(pdf_path: Path, max_scan_pages: int = 20) -> int:
    """Add subtle dotted leaders and right-aligned target page numbers to inline PDF TOC pages
    that have clickable internal links without visible page numbers.

    Returns the number of TOC entries annotated.
    """
    doc = pymupdf.open(str(pdf_path))
    annotated = 0
    repaired_cover_links = 0
    try:
        scan_limit = min(len(doc), max_scan_pages)
        for pno in range(scan_limit):
            pg = doc[pno]
            for lnk in pg.get_links():
                uri = lnk.get("uri") or ""
                if lnk.get("kind") == pymupdf.LINK_URI and "clbr://internal.invalid/" in uri and (
                    "titlepage" in uri.lower() or "cover" in uri.lower()
                ):
                    new_lnk = dict(lnk)
                    new_lnk["kind"] = pymupdf.LINK_GOTO
                    new_lnk["page"] = 0
                    new_lnk["to"] = pymupdf.Point(0, 0)
                    new_lnk.pop("uri", None)
                    pg.delete_link(lnk)
                    pg.insert_link(new_lnk)
                    repaired_cover_links += 1

            goto_links = [
                lnk for lnk in pg.get_links()
                if lnk.get("kind") == pymupdf.LINK_GOTO and lnk.get("page", -1) >= 0 and lnk.get("from")
            ]
            if len(goto_links) < 5:
                continue

            # Ensure links look like a vertical TOC (diverse target pages, mostly distinct y-rows)
            distinct_targets = {lnk["page"] for lnk in goto_links}
            if len(distinct_targets) < 4:
                continue

            pg_text = _clean_text(pg.get_text("text")).lower()
            has_toc_kw = any(kw in pg_text for kw in ("目录", "目 录", "contents", "table of contents", "目次"))
            if not has_toc_kw and len(goto_links) < 8:
                continue

            right_edge = pg.rect.width - (46.0 if pg.rect.width > 550.0 else 36.0)
            # Check if page numbers are already present near the right edge of link rows
            existing_right_nums = 0
            for lnk in goto_links[:10]:
                r = lnk["from"]
                right_band = pymupdf.Rect(max(r.x1 + 6.0, right_edge - 60.0), r.y0 - 2.0, pg.rect.width - 10.0, r.y1 + 2.0)
                band_txt = pg.get_text("text", clip=right_band).strip()
                if re.search(r"\d+$", band_txt):
                    existing_right_nums += 1
            if existing_right_nums >= 3:
                continue

            # Group multi-line wrapped links for the same TOC entry so dotted leader + page number land on the last line
            raw_rows = [
                lnk for lnk in sorted(goto_links, key=lambda l: (l["from"].y0, l["from"].x0))
                if lnk["from"].height <= 28.0
            ]
            entries_for_page: list[dict[str, Any]] = []
            for lnk in raw_rows:
                r = lnk["from"]
                cy = (r.y0 + r.y1) / 2.0
                if entries_for_page:
                    prev = entries_for_page[-1]
                    prev_r = prev["from"]
                    if abs(cy - ((prev_r.y0 + prev_r.y1) / 2.0)) < 5.0:
                        continue
                    if lnk["page"] == prev["page"] and 0 <= (r.y0 - prev_r.y1) < max(22.0, prev_r.height * 1.9):
                        entries_for_page[-1] = lnk
                        continue
                entries_for_page.append(lnk)

            for lnk in entries_for_page:
                r = lnk["from"]
                # Skip if there is already text to the right on the same row
                right_check = pymupdf.Rect(r.x1 + 8.0, r.y0 + 1.0, pg.rect.width - 10.0, r.y1 - 1.0)
                if pg.get_text("text", clip=right_check).strip():
                    continue

                target_label = str(lnk["page"] + 1)
                fontsize = min(10.5, max(8.0, r.height * 0.74))
                num_w = pymupdf.get_text_length(target_label, fontname="hebo", fontsize=fontsize)
                num_x = right_edge - num_w
                if r.x1 > num_x - 3.0:
                    continue

                baseline_y = r.y1 - max(1.5, r.height * 0.2)

                leader_start = r.x1 + 4.0
                leader_end = num_x - 4.0
                if leader_end - leader_start > 8.0:
                    pg.draw_line(
                        pymupdf.Point(leader_start, baseline_y - 1.5),
                        pymupdf.Point(leader_end, baseline_y - 1.5),
                        color=(0.24, 0.48, 0.78),
                        width=0.65,
                        dashes="[1 2.4] 0",
                    )

                pg.insert_text(
                    pymupdf.Point(num_x, baseline_y),
                    target_label,
                    fontname="hebo",
                    fontsize=fontsize,
                    color=(0.10, 0.37, 0.71),
                )
                annotated += 1

        if annotated > 0 or repaired_cover_links > 0:
            tmp_path = pdf_path.with_suffix(".tocnum.pdf")
            doc.save(str(tmp_path), deflate=True, garbage=2)
            doc.close()
            os.replace(tmp_path, pdf_path)
        return annotated
    finally:
        if not doc.is_closed:
            doc.close()


def detect_pdf_cover_page(pdf_path: Path, output_image_path: Path) -> bool:
    """Detect if PDF Page 0 is a cover page; if so, render it cleanly to output_image_path."""
    doc = pymupdf.open(str(pdf_path))
    try:
        if len(doc) == 0:
            return False
        pg0 = doc[0]
        text_len = len(_clean_text(pg0.get_text("text")))
        images = pg0.get_images()
        if not images:
            return False

        page_area = max(1.0, pg0.rect.width * pg0.rect.height)
        img_area = 0.0
        for info in pg0.get_image_info(xrefs=True):
            bbox = info.get("bbox")
            if bbox:
                img_area += max(0.0, (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]))
        area_ratio = img_area / page_area

        is_cover = (area_ratio >= 0.25 and text_len < 200) or (len(images) >= 1 and text_len < 120)
        if not is_cover:
            return False

        pix = pg0.get_pixmap(dpi=180, alpha=False)
        output_image_path.parent.mkdir(parents=True, exist_ok=True)
        pix.save(str(output_image_path))
        return True
    finally:
        doc.close()


def _clean_nav_xhtml(
    raw_bytes: bytes,
    toc_page_href: Optional[str] = None,
) -> tuple[bytes, int, list[dict[str, Any]]]:
    """Remove empty/zero-width TOC items, ensure id='toc', and return hierarchical TOC tree."""
    removed = 0
    parser = etree.XMLParser(recover=True, remove_blank_text=False)
    root = etree.fromstring(raw_bytes, parser=parser)
    if root is None:
        return raw_bytes, 0, []

    toc_navs = root.xpath("//*[local-name()='nav'][@*[local-name()='type']='toc' or @role='doc-toc']")
    if not toc_navs:
        toc_navs = root.xpath("//*[local-name()='nav']")
    if not toc_navs:
        return raw_bytes, 0, []

    toc_nav = toc_navs[0]
    if not toc_nav.get("id"):
        toc_nav.set("id", "toc")

    for li in list(toc_nav.xpath(".//*[local-name()='li']")):
        anchors = li.xpath("./*[local-name()='a'] | ./*[local-name()='span']")
        if not anchors:
            continue
        label_elem = anchors[0]
        cleaned = _clean_text("".join(label_elem.itertext()))
        if not cleaned:
            parent = li.getparent()
            if parent is not None:
                sub_items = li.xpath("./*[local-name()='ol' or local-name()='ul']/*[local-name()='li']")
                idx = list(parent).index(li)
                for sub in reversed(sub_items):
                    parent.insert(idx, sub)
                parent.remove(li)
                removed += 1
        else:
            if len(label_elem) == 0 and label_elem.text != cleaned:
                label_elem.text = cleaned
            if toc_page_href and cleaned.lower() in TOC_HEADING_KEYWORDS and label_elem.tag.endswith("a"):
                label_elem.set("href", toc_page_href)

    def extract_ol(ol_elem: etree._Element) -> list[dict[str, Any]]:
        nodes: list[dict[str, Any]] = []
        for li in ol_elem.xpath("./*[local-name()='li']"):
            a_list = li.xpath("./*[local-name()='a']")
            if not a_list:
                continue
            label = _clean_text("".join(a_list[0].itertext()))
            href = (a_list[0].get("href") or "").strip()
            if not label or not href:
                continue
            children: list[dict[str, Any]] = []
            for sub_ol in li.xpath("./*[local-name()='ol' or local-name()='ul']"):
                children.extend(extract_ol(sub_ol))
            nodes.append({"label": label, "href": href, "children": children})
        return nodes

    tree: list[dict[str, Any]] = []
    for ol in toc_nav.xpath("./*[local-name()='ol' or local-name()='ul']"):
        tree.extend(extract_ol(ol))

    out = etree.tostring(root, encoding="utf-8", xml_declaration=True)
    return out, removed, tree


def _clean_toc_ncx(raw_bytes: bytes) -> tuple[bytes, int]:
    """Remove empty / zero-width-only navPoints from EPUB 2 toc.ncx."""
    removed = 0
    parser = etree.XMLParser(recover=True, remove_blank_text=False)
    root = etree.fromstring(raw_bytes, parser=parser)
    if root is None:
        return raw_bytes, 0

    for np in list(root.xpath("//*[local-name()='navPoint']")):
        text_nodes = np.xpath("./*[local-name()='navLabel']/*[local-name()='text']")
        if not text_nodes:
            continue
        cleaned = _clean_text("".join(text_nodes[0].itertext()))
        if not cleaned:
            parent = np.getparent()
            if parent is not None:
                child_nps = np.xpath("./*[local-name()='navPoint']")
                idx = list(parent).index(np)
                for child in reversed(child_nps):
                    parent.insert(idx, child)
                parent.remove(np)
                removed += 1
        else:
            if text_nodes[0].text != cleaned:
                text_nodes[0].text = cleaned

    out = etree.tostring(root, encoding="utf-8", xml_declaration=True)
    return out, removed


def _build_ncx_bytes(
    tree: list[dict[str, Any]],
    title: str,
    uid: str,
    nav_dir: str,
    ncx_dir: str,
) -> bytes:
    """Build a valid EPUB 2 toc.ncx XML document from the parsed nav.xhtml tree."""
    ncx_ns = "http://www.daisy.org/z3986/2005/ncx/"
    root = etree.Element(f"{{{ncx_ns}}}ncx", nsmap={None: ncx_ns}, version="2005-1")

    def max_depth(nodes: list[dict[str, Any]], cur: int = 1) -> int:
        if not nodes:
            return cur - 1
        return max(max_depth(n["children"], cur + 1) for n in nodes)

    depth = max(1, max_depth(tree))
    head = etree.SubElement(root, f"{{{ncx_ns}}}head")
    etree.SubElement(head, f"{{{ncx_ns}}}meta", name="dtb:uid", content=uid or "ebook-workflow-uid")
    etree.SubElement(head, f"{{{ncx_ns}}}meta", name="dtb:depth", content=str(depth))
    etree.SubElement(head, f"{{{ncx_ns}}}meta", name="dtb:totalPageCount", content="0")
    etree.SubElement(head, f"{{{ncx_ns}}}meta", name="dtb:maxPageNumber", content="0")

    doc_title = etree.SubElement(root, f"{{{ncx_ns}}}docTitle")
    etree.SubElement(doc_title, f"{{{ncx_ns}}}text").text = title or "Table of Contents"

    nav_map = etree.SubElement(root, f"{{{ncx_ns}}}navMap")
    play_counter = [0]

    def resolve_href(href: str) -> str:
        path_part, hash_sep, frag = href.partition("#")
        full = posixpath.normpath(posixpath.join(nav_dir, path_part)) if nav_dir else posixpath.normpath(path_part)
        rel = posixpath.relpath(full, ncx_dir) if ncx_dir else full
        return f"{rel}{hash_sep}{frag}" if hash_sep else rel

    def add_points(parent_el: etree._Element, nodes: list[dict[str, Any]]) -> None:
        for node in nodes:
            play_counter[0] += 1
            idx = play_counter[0]
            np = etree.SubElement(
                parent_el,
                f"{{{ncx_ns}}}navPoint",
                id=f"navPoint-{idx}",
                playOrder=str(idx),
            )
            lbl = etree.SubElement(np, f"{{{ncx_ns}}}navLabel")
            etree.SubElement(lbl, f"{{{ncx_ns}}}text").text = node["label"]
            etree.SubElement(np, f"{{{ncx_ns}}}content", src=resolve_href(node["href"]))
            if node["children"]:
                add_points(np, node["children"])

    add_points(nav_map, tree)
    return etree.tostring(root, encoding="utf-8", xml_declaration=True, pretty_print=True)


def _extract_inline_toc_items(raw_bytes: bytes) -> tuple[bool, str, list[tuple[str, str, str]]]:
    """Detect whether an XHTML file is a PDF-converted inline TOC page and extract (title, href, page_num)."""
    parser = etree.XMLParser(recover=True, remove_blank_text=False)
    root = etree.fromstring(raw_bytes, parser=parser)
    if root is None:
        return False, "", []

    headings = root.xpath("//*[local-name()='h1' or local-name()='h2' or local-name()='h3']")
    heading_text = _clean_text("".join(headings[0].itertext())) if headings else ""

    items: list[tuple[str, str, str]] = []
    dotted_hits = 0
    total_links = 0
    for p in root.xpath("//*[local-name()='p']"):
        links = p.xpath(".//*[local-name()='a']")
        if len(links) != 1:
            continue
        total_links += 1
        href = (links[0].get("href") or "").strip()
        full_text = _clean_text("".join(p.itertext()))
        m = DOTTED_TOC_RE.match(full_text)
        if m:
            dotted_hits += 1
            title = _clean_text(m.group(1))
            page_num = (m.group(2) or "").strip()
            if title and href:
                items.append((title, href, page_num))
        elif heading_text.lower() in TOC_HEADING_KEYWORDS:
            title = _clean_text("".join(links[0].itertext()))
            if title and href:
                items.append((title, href, ""))

    is_toc_page = bool(items) and (
        dotted_hits >= 2 or (heading_text.lower() in TOC_HEADING_KEYWORDS and total_links >= 1)
    )
    return is_toc_page, heading_text, items


def _build_unified_toc_xhtml(
    template_bytes: bytes,
    heading_text: str,
    items: list[tuple[str, str, str]],
    book_title: str = "",
    book_author: str = "",
    is_cjk: Optional[bool] = None,
) -> bytes:
    """Rebuild an XHTML page into a Little-Prince-style clean, non-wrapping unified Table of Contents."""
    parser = etree.XMLParser(recover=True, remove_blank_text=False)
    root = etree.fromstring(template_bytes, parser=parser)
    bodies = root.xpath("//*[local-name()='body']")
    if not bodies:
        return template_bytes
    body = bodies[0]
    ns = etree.QName(body).namespace
    tag = (lambda local: f"{{{ns}}}{local}") if ns else (lambda local: local)

    for child in list(body):
        body.remove(child)
    body.text = None

    wrap = etree.SubElement(body, tag("div"))
    wrap.set("class", "ebook-toc-wrap")
    cjk_flag = bool(CJK_CHAR_RE.search((book_title or "") + (heading_text or ""))) if is_cjk is None else is_cjk

    h2 = etree.SubElement(wrap, tag("h2"))
    h2.set("class", "ebook-toc-heading")
    h2.text = "目录" if cjk_flag else "Table of Contents"

    for title, href, page_num in items:
        p = etree.SubElement(wrap, tag("p"))
        p.set("class", "ebook-toc-item")
        a = etree.SubElement(p, tag("a"))
        a.set("href", href)
        sp_title = etree.SubElement(a, tag("span"))
        sp_title.set("class", "ebook-toc-title")
        sp_title.text = title
        if page_num:
            sp_page = etree.SubElement(a, tag("span"))
            sp_page.set("class", "ebook-toc-page")
            sp_page.text = page_num

    return etree.tostring(root, encoding="utf-8", xml_declaration=True, pretty_print=True)


def _is_stray_header_only_page(raw_bytes: bytes, book_title: str) -> bool:
    """Detect frontmatter pages that contain only a PDF running header or Roman page number."""
    parser = etree.XMLParser(recover=True, remove_blank_text=False)
    root = etree.fromstring(raw_bytes, parser=parser)
    if root is None:
        return False
    if root.xpath("//*[local-name()='img' or local-name()='image' or local-name()='svg' or local-name()='a']"):
        return False
    text = _clean_text("".join(root.xpath("//*[local-name()='body']//text()")))
    if not text:
        return True
    if ROMAN_PAGE_NUM_RE.match(text):
        return True
    if book_title:
        norm_text = re.sub(r"[\s\-−—_,.:;]+", "", text).lower()
        norm_title = re.sub(r"[\s\-−—_,.:;]+", "", book_title).lower()
        if norm_text and norm_text == norm_title:
            return True
    return False


def _clean_inline_toc_xhtml(raw_bytes: bytes) -> tuple[bytes, int]:
    """Single-page inline TOC normalizer (kept for unit tests and non-merged fallback)."""
    is_toc, heading, items = _extract_inline_toc_items(raw_bytes)
    if not is_toc or not items:
        return raw_bytes, 0
    return _build_unified_toc_xhtml(raw_bytes, heading, items), len(items)


def clean_epub_postprocess(
    epub_path: Path,
    remove_redundant_cover_page: bool = False,
) -> dict[str, int]:
    """Post-process an EPUB: deduplicate covers, strip publication info, merge inline TOC pages, clean nav, and emit toc.ncx."""
    stats = {
        "nav_removed": 0,
        "ncx_removed": 0,
        "ncx_generated": 0,
        "inline_toc_fixed": 0,
        "toc_pages_merged": 0,
        "stray_header_pages_removed": 0,
        "duplicate_cover_removed": 0,
        "pub_removed": 0,
    }
    tmp_path = epub_path.with_suffix(".cleantmp.epub")

    with zipfile.ZipFile(epub_path, "r") as zin:
        entries = {name: zin.read(name) for name in zin.namelist()}
        infos = {info.filename: info for info in zin.infolist()}

    if "META-INF/container.xml" not in entries:
        return stats

    container = etree.fromstring(entries["META-INF/container.xml"])
    rootfiles = container.xpath("//*[local-name()='rootfile']/@full-path")
    if not rootfiles:
        return stats
    opf_path = rootfiles[0]
    opf_dir = posixpath.dirname(opf_path)
    opf_parser = etree.XMLParser(recover=True, remove_blank_text=False)
    opf_root = etree.fromstring(entries[opf_path], parser=opf_parser)

    title_nodes = opf_root.xpath("//*[local-name()='metadata']/*[local-name()='title']/text()")
    book_title = _clean_text(title_nodes[0]) if title_nodes else ""
    book_author = _clean_text(" / ".join(
        _clean_text(a) for a in opf_root.xpath("//*[local-name()='metadata']/*[local-name()='creator']/text()") if _clean_text(a)
    ))
    lang_txt = "".join(opf_root.xpath("//*[local-name()='metadata']/*[local-name()='language']/text()")).lower()
    is_cjk = lang_txt.startswith("zh") or bool(CJK_CHAR_RE.search(book_title))

    if _strip_opf_publisher(opf_root):
        stats["pub_removed"] += 1

    uid_id = opf_root.get("unique-identifier", "")
    uid_nodes = (
        opf_root.xpath(f"//*[local-name()='metadata']/*[local-name()='identifier'][@id='{uid_id}']/text()")
        if uid_id
        else []
    )
    if not uid_nodes:
        uid_nodes = opf_root.xpath("//*[local-name()='metadata']/*[local-name()='identifier']/text()")
    book_uid = _clean_text(uid_nodes[0]) if uid_nodes else "ebook-workflow-uid"

    manifest: dict[str, tuple[str, str, str]] = {}
    nav_hrefs: list[str] = []
    ncx_hrefs: list[str] = []
    css_hrefs: list[str] = []
    manifest_el = opf_root.xpath("//*[local-name()='manifest']")[0]
    spine_el = opf_root.xpath("//*[local-name()='spine']")[0]

    for item in manifest_el.xpath("./*[local-name()='item']"):
        iid = item.get("id", "")
        href = item.get("href", "")
        media = item.get("media-type", "")
        props = item.get("properties", "")
        full_href = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else posixpath.normpath(href)
        manifest[iid] = (full_href, media, props)
        if "nav" in props.split():
            nav_hrefs.append(full_href)
        if media == "application/x-dtbncx+xml":
            ncx_hrefs.append(full_href)
        if media == "text/css":
            css_hrefs.append(full_href)

    # 1. Optionally deduplicate redundant PDF Page 1 cover in spine
    spine_elems = list(spine_el.xpath("./*[local-name()='itemref']"))
    if remove_redundant_cover_page and len(spine_elems) >= 2:
        for itemref in spine_elems[:2]:
            idref = itemref.get("idref", "")
            if idref not in manifest:
                continue
            full_href, media, _ = manifest[idref]
            if "titlepage" in full_href.lower() or "cover" in full_href.lower():
                continue
            if full_href in entries and "html" in media:
                doc = etree.fromstring(entries[full_href], parser=opf_parser)
                if doc is not None:
                    imgs = doc.xpath("//*[local-name()='img' or local-name()='image']")
                    text_len = len(_clean_text("".join(doc.xpath("//*[local-name()='body']//text()"))))
                    if len(imgs) <= 1 and text_len <= 140:
                        spine_el.remove(itemref)
                        stats["duplicate_cover_removed"] += 1
            break

    # 2. Remove stray header-only and pure publication/copyright front/backmatter pages
    spine_elems = list(spine_el.xpath("./*[local-name()='itemref']"))
    removed_pub_hrefs: set[str] = set()
    total_spine_len = len(spine_elems)
    checked = 0
    for idx, itemref in enumerate(spine_elems):
        idref = itemref.get("idref", "")
        if idref not in manifest:
            continue
        full_href, media, _ = manifest[idref]
        if "titlepage" in full_href.lower() or "cover" in full_href.lower() or full_href not in entries or "html" not in media:
            continue
        if idx < 6:
            checked += 1
            if checked <= 4 and _is_stray_header_only_page(entries[full_href], book_title):
                spine_el.remove(itemref)
                removed_pub_hrefs.add(full_href)
                stats["stray_header_pages_removed"] += 1
                continue
        if idx < 10 or idx >= max(0, total_spine_len - 5):
            if _is_landmarks_nav_page(entries[full_href]) or _is_publication_info_page(entries[full_href], full_href):
                spine_el.remove(itemref)
                removed_pub_hrefs.add(full_href)
                stats["pub_removed"] += 1
                continue
            doc_p = etree.fromstring(entries[full_href], parser=opf_parser)
            if doc_p is not None:
                p_cnt = _strip_publication_paragraphs_from_root(doc_p)
                if p_cnt > 0:
                    entries[full_href] = etree.tostring(doc_p, encoding="utf-8", xml_declaration=True)
                    stats["pub_removed"] += p_cnt

    if removed_pub_hrefs:
        _prune_removed_targets_from_nav_ncx(entries, opf_root, opf_dir, removed_pub_hrefs)

    # 3. Merge consecutive inline TOC pages (e.g., index_split_002 + index_split_003) into one clean TOC page
    spine_elems = list(spine_el.xpath("./*[local-name()='itemref']"))
    primary_toc_href: Optional[str] = None
    primary_toc_heading = "目录" if is_cjk else "Table of Contents"
    merged_toc_items: list[tuple[str, str, str]] = []
    toc_run_itemrefs: list[etree._Element] = []

    for itemref in spine_elems[:10]:
        idref = itemref.get("idref", "")
        if idref not in manifest:
            continue
        full_href, media, _ = manifest[idref]
        if full_href in nav_hrefs or "titlepage" in full_href.lower() or full_href not in entries or "html" not in media:
            if toc_run_itemrefs:
                break
            continue
        is_toc, heading, items = _extract_inline_toc_items(entries[full_href])
        if is_toc:
            if removed_pub_hrefs:
                items = [
                    (t, h, p)
                    for t, h, p in items
                    if _clean_text(t).lower() not in {"版权信息", "版权页", "版权声明", "copyright"}
                ]
            if primary_toc_href is None:
                primary_toc_href = full_href
                if heading:
                    primary_toc_heading = heading
            merged_toc_items.extend(items)
            toc_run_itemrefs.append(itemref)
        elif toc_run_itemrefs:
            break

    if primary_toc_href and merged_toc_items:
        entries[primary_toc_href] = _build_unified_toc_xhtml(
            entries[primary_toc_href],
            primary_toc_heading,
            merged_toc_items,
            book_title=book_title,
            book_author=book_author,
            is_cjk=is_cjk,
        )
        stats["inline_toc_fixed"] = len(merged_toc_items)
        for extra_ref in toc_run_itemrefs[1:]:
            spine_el.remove(extra_ref)
            stats["toc_pages_merged"] += 1

    # Inject clean TOC CSS into ALL stylesheet files (ensuring page_styles.css and stylesheet.css both work)
    if stats["inline_toc_fixed"] > 0 and css_hrefs:
        for css_target in css_hrefs:
            if css_target in entries:
                css_str = entries[css_target].decode("utf-8", errors="replace")
                if "div.ebook-toc-wrap" not in css_str:
                    entries[css_target] = (css_str + TOC_ITEM_CSS).encode("utf-8")

    # 4. Clean nav.xhtml, fix Table of Contents href, and generate toc.ncx if missing
    nav_tree: list[dict[str, Any]] = []
    nav_dir = opf_dir
    for nh in nav_hrefs:
        if nh in entries:
            nav_dir = posixpath.dirname(nh)
            rel_toc_href: Optional[str] = None
            if primary_toc_href:
                rel_toc_href = posixpath.relpath(primary_toc_href, nav_dir) if nav_dir else primary_toc_href
            entries[nh], cnt, parsed_tree = _clean_nav_xhtml(entries[nh], toc_page_href=rel_toc_href)
            stats["nav_removed"] += cnt
            if parsed_tree and not nav_tree:
                nav_tree = parsed_tree

    for ncx in ncx_hrefs:
        if ncx in entries:
            entries[ncx], cnt = _clean_toc_ncx(entries[ncx])
            stats["ncx_removed"] += cnt

    if not ncx_hrefs and nav_tree:
        ncx_full_path = posixpath.join(opf_dir, "toc.ncx") if opf_dir else "toc.ncx"
        ncx_dir = posixpath.dirname(ncx_full_path)
        entries[ncx_full_path] = _build_ncx_bytes(nav_tree, book_title, book_uid, nav_dir, ncx_dir)

        opf_ns = etree.QName(manifest_el).namespace
        item_tag = f"{{{opf_ns}}}item" if opf_ns else "item"
        ncx_rel_to_opf = posixpath.relpath(ncx_full_path, opf_dir) if opf_dir else ncx_full_path
        ncx_item = etree.SubElement(manifest_el, item_tag)
        ncx_item.set("id", "ncx")
        ncx_item.set("href", ncx_rel_to_opf)
        ncx_item.set("media-type", "application/x-dtbncx+xml")
        spine_el.set("toc", "ncx")
        stats["ncx_generated"] = 1

    entries[opf_path] = etree.tostring(opf_root, encoding="utf-8", xml_declaration=True, pretty_print=True)

    with zipfile.ZipFile(tmp_path, "w") as zout:
        if "mimetype" in entries:
            zout.writestr("mimetype", entries["mimetype"], compress_type=zipfile.ZIP_STORED)
        for name, data in entries.items():
            if name == "mimetype":
                continue
            compress_type = infos[name].compress_type if name in infos else zipfile.ZIP_DEFLATED
            zout.writestr(name, data, compress_type=compress_type)

    os.replace(tmp_path, epub_path)
    return stats
