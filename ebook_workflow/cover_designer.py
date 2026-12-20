"""Generative unified book cover designer (Yilin-style layered waves + vertical serif typography)."""

from __future__ import annotations

import hashlib
import html
import math
import os
import re
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import pymupdf
from lxml import html as lxml_html
from PIL import Image, ImageChops

from .config import find_calibre_binary
from .inspector import parse_zlibrary_filename

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
PUNCT_ONLY_RE = re.compile(r"^[\s\.,;:!?，。；：！？、·…—\-（）()《》“”\"']+$")
SPAM_META_RE = re.compile(
    r"(?:公众号|微信|加群|找不到|电子书|掌上书苑|书屋|z-?lib|1lib|免费|下载|分享|资源|二维码|关注|【.*?】)",
    re.IGNORECASE,
)
SPAM_AUTHOR_RE = re.compile(
    r"(?:公众号|微信|加群|找不到|电子书|掌上书苑|z-?lib|1lib|免费|下载|二维码|关注)",
    re.IGNORECASE,
)

COUNTRY_ABBR_MAP: dict[str, str] = {
    "美国": "美", "美": "美", "USA": "美", "US": "美",
    "日本": "日", "日": "日",
    "法国": "法", "法": "法",
    "英国": "英", "英": "英",
    "德国": "德", "德": "德",
    "俄罗斯": "俄", "俄国": "俄", "苏联": "俄", "俄": "俄",
    "白俄罗斯": "白俄", "白俄": "白俄",
    "匈牙利": "匈", "匈": "匈",
    "奥地利": "奥", "奥": "奥",
    "意大利": "意", "意": "意",
    "西班牙": "西", "西": "西",
    "波兰": "波", "波": "波",
    "挪威": "挪", "挪": "挪",
    "捷克": "捷", "捷": "捷",
    "韩国": "韩", "韩": "韩",
    "以色列": "以", "以": "以",
    "加拿大": "加", "加": "加",
    "澳大利亚": "澳", "澳": "澳",
    "阿根廷": "阿", "阿": "阿",
    "哥伦比亚": "哥", "哥": "哥",
    "巴西": "巴", "巴": "巴",
    "葡萄牙": "葡", "葡": "葡",
    "爱尔兰": "爱", "爱": "爱",
    "瑞士": "瑞", "瑞": "瑞",
    "瑞典": "瑞典",
    "丹麦": "丹", "丹": "丹",
    "荷兰": "荷", "荷": "荷",
    "土耳其": "土", "土": "土",
    "印度": "印", "印": "印",
    "智利": "智", "智": "智",
    "叙利亚": "叙", "叙": "叙",
    "古希腊": "古希腊", "希腊": "希腊",
    "中国": "中", "中": "中",
}

AUTHOR_COUNTRY_MAP: dict[str, str] = {
    "菲利普·迪克": "美", "菲利普迪克": "美",
    "大江健三郎": "日", "原研哉": "日", "井上靖": "日", "小川洋子": "日",
    "三秋缒": "日", "村上春树": "日", "太宰治": "日", "三岛由纪夫": "日",
    "夏目漱石": "日", "川端康成": "日", "中岛敦": "日", "谷川俊太郎": "日",
    "司汤达": "法", "阿尔贝·加缪": "法", "加缪": "法", "古斯塔夫·福楼拜": "法",
    "福楼拜": "法", "安托万·德·圣-埃克苏佩里": "法", "圣-埃克苏佩里": "法",
    "圣埃克苏佩里": "法", "帕特里克·莫迪亚诺": "法",
    "斯韦特兰娜·阿列克谢耶维奇": "白俄", "阿列克谢耶维奇": "白俄",
    "弗雷德里克·布鲁克斯": "美", "托马斯·品钦": "美", "皮特·沃克": "美",
    "巴塞尔·范德考克": "美", "范德考克": "美", "约翰·斯坦贝克": "美", "斯坦贝克": "美",
    "欧文·D·亚隆": "美", "亚隆": "美", "露易丝·格丽克": "美", "格丽克": "美",
    "克拉斯诺霍尔卡伊·拉斯洛": "匈", "克拉斯诺霍尔卡伊•拉斯洛": "匈", "拉斯洛": "匈",
    "修昔底德": "古希腊",
    "埃特加·凯雷特": "以",
    "布莱希特": "德", "埃里希·玛丽亚·雷马克": "德", "雷马克": "德",
    "托马斯·曼": "德", "赫尔曼·黑塞": "德", "黑塞": "德", "君特·格拉斯": "德",
    "菲利普·拉金": "英", "拉金": "英", "威廉·戈尔丁": "英", "毛姆": "英",
    "阿兰·德波顿": "英", "乔治·奥威尔": "英",
    "奥尔罕·帕慕克": "土",
    "陀思妥耶夫斯基": "俄",
    "卡夫卡": "奥",
    "加西亚·马尔克斯": "哥", "马尔克斯": "哥",
    "米兰·昆德拉": "捷",
    "辛波斯卡": "波",
    "约恩·福瑟": "挪",
    "埃莱娜·费兰特": "意",
    "弗雷德里克·巴克曼": "瑞典",
    "若泽·毛罗·德瓦斯康塞洛斯": "巴", "若泽•毛罗•德瓦斯康塞洛斯": "巴",
    "宫泽贤治": "日",
    "罗伯特·瓦尔泽": "瑞", "瓦尔泽": "瑞",
    "以赛亚·伯林": "英", "伯林": "英",
    "安德烈·纪德": "法", "纪德": "法",
    "芥川龙之介": "日",
}

NATIVE_AUTHOR_MAP: dict[str, str] = {
    "菲利普·迪克": "Philip K. Dick",
    "菲利普迪克": "Philip K. Dick",
    "大江健三郎": "大江 健三郎",
    "原研哉": "原 研哉",
    "司汤达": "Stendhal",
    "斯韦特兰娜·阿列克谢耶维奇": "Светлана Алексиевич",
    "阿列克谢耶维奇": "Светлана Алексиевич",
    "弗雷德里克·布鲁克斯": "Frederick P. Brooks, Jr.",
    "克拉斯诺霍尔卡伊·拉斯洛": "Krasznahorkai László",
    "克拉斯诺霍尔卡伊•拉斯洛": "Krasznahorkai László",
    "拉斯洛": "Krasznahorkai László",
    "修昔底德": "Θουκυδίδης",
    "阿尔贝·加缪": "Albert Camus",
    "加缪": "Albert Camus",
    "古斯塔夫·福楼拜": "Gustave Flaubert",
    "福楼拜": "Gustave Flaubert",
    "安托万·德·圣-埃克苏佩里": "Antoine de Saint-Exupéry",
    "圣-埃克苏佩里": "Antoine de Saint-Exupéry",
    "圣埃克苏佩里": "Antoine de Saint-Exupéry",
    "托马斯·品钦": "Thomas Pynchon",
    "井上靖": "井上 靖",
    "小川洋子": "小川 洋子",
    "残雪": "残雪",
    "张爱玲": "張愛玲",
    "埃特加·凯雷特": "אתגר קרת",
    "皮特·沃克": "Pete Walker",
    "布莱希特": "Bertolt Brecht",
    "巴塞尔·范德考克": "Bessel van der Kolk",
    "范德考克": "Bessel van der Kolk",
    "埃里希·玛丽亚·雷马克": "Erich Maria Remarque",
    "雷马克": "Erich Maria Remarque",
    "菲利普·拉金": "Philip Larkin",
    "拉金": "Philip Larkin",
    "约翰·斯坦贝克": "John Steinbeck",
    "斯坦贝克": "John Steinbeck",
    "奥尔罕·帕慕克": "Orhan Pamuk",
    "威廉·戈尔丁": "William Golding",
    "毛姆": "W. Somerset Maugham",
    "三秋缒": "三秋 縋",
    "托马斯·曼": "Thomas Mann",
    "赫尔曼·黑塞": "Hermann Hesse",
    "黑塞": "Hermann Hesse",
    "陀思妥耶夫斯基": "Фёдор Достоевский",
    "卡夫卡": "Franz Kafka",
    "加西亚·马尔克斯": "Gabriel García Márquez",
    "马尔克斯": "Gabriel García Márquez",
    "米兰·昆德拉": "Milan Kundera",
    "村上春树": "村上 春樹",
    "太宰治": "太宰 治",
    "三岛由纪夫": "三島 由紀夫",
    "夏目漱石": "夏目 漱石",
    "川端康成": "川端 康成",
    "阿兰·德波顿": "Alain de Botton",
    "辛波斯卡": "Wisława Szymborska",
    "君特·格拉斯": "Günter Grass",
    "约恩·福瑟": "Jon Fosse",
    "埃莱娜·费兰特": "Elena Ferrante",
    "帕特里克·莫迪亚诺": "Patrick Modiano",
    "弗雷德里克·巴克曼": "Fredrik Backman",
    "乔治·奥威尔": "George Orwell",
    "欧文·D·亚隆": "Irvin D. Yalom",
    "亚隆": "Irvin D. Yalom",
    "中岛敦": "中島 敦",
    "若泽·毛罗·德瓦斯康塞洛斯": "José Mauro de Vasconcelos",
    "若泽•毛罗•德瓦斯康塞洛斯": "José Mauro de Vasconcelos",
    "露易丝·格丽克": "Louise Glück",
    "格丽克": "Louise Glück",
    "宫泽贤治": "宮沢 賢治",
    "罗伯特·瓦尔泽": "Robert Walser",
    "瓦尔泽": "Robert Walser",
    "以赛亚·伯林": "Isaiah Berlin",
    "安德烈·纪德": "André Gide",
    "纪德": "André Gide",
    "芥川龙之介": "芥川 龍之介",
}

NATIVE_TITLE_MAP: dict[str, str] = {
    "仿生人会梦见电子羊吗？": "Do Androids Dream of Electric Sheep?",
    "个人的体验": "個人的な体験",
    "红与黑": "Le Rouge et le Noir",
    "二手时间": "Время секонд хэнд",
    "人月神话": "The Mythical Man-Month",
    "伯罗奔尼撒战争史": "Ἱστορίαι",
    "反抗的忧郁": "Az ellenállás melankóliája",
    "撒旦探戈": "Sátántangó",
    "小王子": "Le Petit Prince",
    "万有引力之虹": "Gravity's Rainbow",
    "设计中的设计": "デザインのデザイン",
    "身体从未忘记": "The Body Keeps the Score",
    "西线无战事": "Im Westen nichts Neues",
    "高窗": "High Windows",
    "人鼠之间": "Of Mice and Men",
    "伊斯坦布尔": "İstanbul",
    "蝇王": "Lord of the Flies",
    "面纱": "The Painted Veil",
    "三日间的幸福": "三日間の幸福",
    "魔山": "Der Zauberberg",
    "一个叫欧维的男人决定去死": "En man som heter Ove",
    "二十亿光年的孤独": "二十億光年の孤独",
    "三部曲": "Trilogien",
    "仁慈的关系": "Kegyelmi Viszonyok",
    "存在主义心理治疗": "Existential Psychotherapy",
    "山月记": "山月記",
    "我亲爱的甜橙树": "O Meu Pé de Laranja Lima",
    "我身上有个不可战胜的夏天": "L'Été",
    "月光的合金": "The Wild Iris",
    "春天与阿修罗": "春と修羅",
    "浪漫主义的根源": "The Roots of Romanticism",
    "窄门": "La Porte étroite",
    "罗生门": "羅生門",
}

_SITE_DOMAIN_RE = re.compile(r"\b[A-Za-z0-9\-]+\.(?:com|cc|cn|net|org|sk|io|me|tv|info|xyz)\b", re.IGNORECASE)


def format_japanese_bracket_author(authors: list[str], extra_frontmatter_author: str = "") -> str:
    """Format author as 「国名简写」作者名 (Japanese corner brackets, no '—— 著')."""
    raw_list = [a.strip() for a in authors if a and a.strip() and a.strip().lower() != "unknown" and not SPAM_AUTHOR_RE.search(a)]
    if not raw_list and extra_frontmatter_author:
        raw_list = [extra_frontmatter_author.strip()]
    if not raw_list:
        return ""

    formatted: list[str] = []
    for raw in raw_list:
        # Strip pirate/ebook website domain tokens like ePUBw.COM, elib.cc
        cleaned = _SITE_DOMAIN_RE.sub("", raw).strip(" ,，;；/、")
        if not cleaned:
            continue
        # Remove trailing "(Thucydides)" or "[fuleidelike]" transliteration noise and trailing "著/编/译"
        cleaned = re.sub(r"\s*[（(][A-Za-zÀ-ÿ\s.\-·•]+[)）]\s*$", "", cleaned).strip()
        cleaned = re.sub(r"[著编撰译]+\s*$", "", cleaned).strip()
        m = re.match(r"^\s*[【\[（(]([^】\]）)]+)[】\]）)]\s*(.+)$", cleaned)
        if m:
            country_raw = m.group(1).strip()
            name = re.sub(r"[著编撰译]+\s*$", "", m.group(2).strip()).strip()
            abbr = COUNTRY_ABBR_MAP.get(country_raw, country_raw)
            formatted.append(f"「{abbr}」{name}")
        else:
            # Check if extra_frontmatter_author carries the country for this author (e.g. "（日）大江健三郎" vs "大江健三郎 王中忱")
            if extra_frontmatter_author:
                m2 = re.match(r"^\s*[【\[（(]([^】\]）)]+)[】\]）)]\s*(.+)$", extra_frontmatter_author.strip())
                if m2:
                    fm_country = m2.group(1).strip()
                    fm_name = re.sub(r"[著编撰译]+\s*$", "", m2.group(2).strip()).strip()
                    if fm_name and (fm_name in cleaned or cleaned in fm_name):
                        abbr = COUNTRY_ABBR_MAP.get(fm_country, fm_country)
                        formatted.append(f"「{abbr}」{fm_name}")
                        continue
            # Fallback to AUTHOR_COUNTRY_MAP when neither OPF/filename nor frontmatter carries nationality
            if not cleaned.startswith("「"):
                inferred_country = ""
                for key in sorted(AUTHOR_COUNTRY_MAP.keys(), key=len, reverse=True):
                    if key in cleaned:
                        inferred_country = AUTHOR_COUNTRY_MAP[key]
                        break
                if inferred_country:
                    formatted.append(f"「{inferred_country}」{cleaned}")
                    continue
            formatted.append(cleaned)
    return " / ".join(formatted)


def _extract_frontmatter_native_info(source_path: Optional[Path]) -> dict[str, str]:
    """Extract author nationality, original title, and native author from frontmatter/copyright pages."""
    info = {"author_with_country": "", "native_title": "", "native_author": ""}
    if source_path is None or not source_path.exists():
        return info

    texts: list[str] = []
    ext = source_path.suffix.lower()
    try:
        if ext == ".epub":
            utf8_parser = lxml_html.HTMLParser(encoding="utf-8")
            with zipfile.ZipFile(source_path, "r") as zf:
                all_html = [n for n in zf.namelist() if n.lower().endswith((".html", ".xhtml", ".htm"))]
                html_files = sorted(
                    all_html,
                    key=lambda n: (0 if any(k in n.lower() for k in ("copy", "cip", "title", "info", "preface", "front")) else 1, n),
                )[:10]
                for hf in html_files:
                    raw = zf.read(hf).decode("utf-8", errors="replace")
                    txt = lxml_html.fromstring(raw.encode("utf-8"), parser=utf8_parser).text_content()
                    if any(k in txt for k in ("Copyright", "版权", "书名原文", "©", "CIP", "作者", "著")):
                        texts.append(txt)
        elif ext == ".pdf":
            doc = pymupdf.open(str(source_path))
            try:
                for i in range(min(5, len(doc))):
                    texts.append(doc[i].get_text("text"))
            finally:
                doc.close()
    except Exception:
        return info

    combined = "\n".join(texts)
    country_alts = "|".join(sorted((re.escape(k) for k in COUNTRY_ABBR_MAP.keys()), key=len, reverse=True))
    auth_country_re = re.compile(rf"([【\[（(](?:{country_alts})[】\]）)]\s*[^\s/；;，,。：:（()）]{{1,18}})")
    for line in [l.strip() for l in combined.splitlines() if l.strip()]:
        if not info["author_with_country"] and len(line) <= 80:
            m_auth = auth_country_re.search(line)
            if m_auth:
                cand_auth = m_auth.group(1).strip()
                name_part = re.sub(r"^[【\[（(][^】\]）)]+[】\]）)]\s*", "", cand_auth)
                if 1 <= len(name_part) <= 18 and not any(p in name_part for p in ("或", "的", "是", "在", "了", "与", "和", "为", "中世纪")):
                    info["author_with_country"] = cand_auth

        if not info["native_title"]:
            m_orig = re.search(r"(?:书名原文|原书名|Original\s*Title)\s*[:：]\s*(.+)$", line, re.IGNORECASE)
            if m_orig and not CJK_RE.search(m_orig.group(1)):
                info["native_title"] = m_orig.group(1).strip()
            elif (
                re.search(r"^[A-ZÀ-ÿА-ЯЁ][^|]{3,70}$", line)
                and not CJK_RE.search(line)
                and not _SITE_DOMAIN_RE.search(line)
                and "@" not in line
                and not re.search(r"ISBN|CIP|HTTP|WWW|UNKNOWN|HONG YU|ALL RIGHTS RESERVED|E-?MAIL|TEL[:：]|FAX[:：]", line, re.IGNORECASE)
            ):
                low = line.strip().lower()
                if low not in {
                    "cover", "title", "title page", "titlepage", "contents", "table of contents",
                    "copyright", "preface", "foreword", "introduction", "dedication", "epilogue",
                    "guide", "landmarks", "toc", "navigation", "frontmatter", "backmatter",
                    "index", "summary", "about",
                } and not any(
                    bad in low
                    for bad in (
                        "copyright", "edition", "reserved", "chapter ", "part ",
                        "reprinted", "permission", "published", "publisher", "press",
                        "harper", "penguin", "random house", "university", "inc.", "ltd.",
                    )
                ):
                    if any(c.islower() for c in line) or line.isupper():
                        info["native_title"] = line.strip()

        if not info["native_author"]:
            m_copy = re.search(r"(?:Copyright\s*)?©\s*\d{4}\s*(?:by\s+)?([A-Za-zÀ-ÿА-ЯЁа-яё][A-Za-zÀ-ÿА-ЯЁа-яё\s.\-']+)", line, re.IGNORECASE)
            if m_copy:
                cand = re.sub(r"\s+(?:All\s+rights|This\s+edition).*$", "", m_copy.group(1), flags=re.IGNORECASE).strip(" .,")
                cand_low = cand.lower()
                if 3 <= len(cand) <= 50 and not any(
                    pub in cand_low for pub in ("press", "publishing", "publisher", "books", "ltd", "inc", "group", "company", "house")
                ):
                    info["native_author"] = cand
    return info


def _resolve_native_top_left(
    clean_title: str,
    subtitle: str,
    authors: list[str],
    front_info: dict[str, str],
    top_author_override: str = "",
    top_sub_override: str = "",
) -> tuple[str, str]:
    """Resolve top-left foreign/original-language author and title based on author's native language."""
    if top_author_override or top_sub_override:
        return top_author_override.strip(), top_sub_override.strip()

    # Clean author name without country tag or website domain spam for lookup
    plain_authors = []
    for a in authors:
        if not a or a.lower() == "unknown":
            continue
        a_clean = _SITE_DOMAIN_RE.sub("", a).strip(" ,，;；/、")
        a_clean = re.sub(r"[著编撰译]+\s*$", "", re.sub(r"^\s*[【\[（(][^】\]）)]+[】\]）)]\s*", "", a_clean)).strip()
        if a_clean:
            plain_authors.append(a_clean)
    sorted_author_map = sorted(NATIVE_AUTHOR_MAP.items(), key=lambda kv: len(kv[0]), reverse=True)
    native_author = ""
    for pa in plain_authors:
        if pa in NATIVE_AUTHOR_MAP:
            native_author = NATIVE_AUTHOR_MAP[pa]
            break
        for k, v in sorted_author_map:
            if k in pa:
                native_author = v
                break
        if native_author:
            break
        # Extract parenthetical Latin/foreign name like "罗伯特·瓦尔泽 (Robert Walser)"
        m_paren_en = re.search(r"[（(]([A-Za-zÀ-ÿА-ЯЁа-яё][A-Za-zÀ-ÿА-ЯЁа-яё\s.\-']{2,45})[)）]", pa)
        if m_paren_en and not CJK_RE.search(m_paren_en.group(1)):
            native_author = m_paren_en.group(1).strip()
            break

    if not native_author and front_info.get("native_author"):
        native_author = front_info["native_author"]
    if not native_author and plain_authors:
        # Keep non-Chinese author directly if already native script
        if not CJK_RE.search(plain_authors[0]):
            native_author = plain_authors[0]
        else:
            native_author = plain_authors[0]

    # Prefer curated native title (e.g. Japanese/Russian/French/Greek) over English translation when original isn't English
    native_sub = NATIVE_TITLE_MAP.get(clean_title, "")
    if not native_sub:
        for k, v in NATIVE_TITLE_MAP.items():
            if k in clean_title:
                native_sub = v
                break
    if not native_sub:
        native_sub = subtitle or front_info.get("native_title", "")
    # For non-CJK books, don't repeat the main title itself as a redundant subtitle
    if not CJK_RE.search(clean_title) and native_sub and clean_title.lower() in native_sub.lower():
        native_sub = subtitle or ""

    return native_author, native_sub


@dataclass(frozen=True)
class WavePalette:
    name: str
    bg_top: str
    bg_bottom: str
    wave1: str
    wave2: str
    wave3: str
    wave4: str
    orb: str
    dot_light: str
    dot_warm: str
    text_main: str


WAVE_PALETTES: dict[str, WavePalette] = {
    "vermilion": WavePalette(
        name="vermilion",
        bg_top="#c92a1d",
        bg_bottom="#9e1c11",
        wave1="#df5832",
        wave2="#ea8b5c",
        wave3="#c83722",
        wave4="#b02216",
        orb="#d81111",
        dot_light="#fbe7cf",
        dot_warm="#df6644",
        text_main="#fffdf8",
    ),
    "cobalt": WavePalette(
        name="cobalt",
        bg_top="#153e75",
        bg_bottom="#0d264a",
        wave1="#1f5aa6",
        wave2="#5b93d6",
        wave3="#1a4d8f",
        wave4="#123463",
        orb="#2563eb",
        dot_light="#dbeafe",
        dot_warm="#60a5fa",
        text_main="#f8fbff",
    ),
    "cyan_lake": WavePalette(
        name="cyan_lake",
        bg_top="#154e63",
        bg_bottom="#0b2f3d",
        wave1="#1b6e8a",
        wave2="#56a9be",
        wave3="#175c75",
        wave4="#103d4f",
        orb="#0ea5e9",
        dot_light="#e0f7fa",
        dot_warm="#67e8f9",
        text_main="#f6fcfe",
    ),
    "cerulean": WavePalette(
        name="cerulean",
        bg_top="#214e63",
        bg_bottom="#133140",
        wave1="#2f6d87",
        wave2="#75acc2",
        wave3="#285b73",
        wave4="#1a3e4f",
        orb="#3b8ea5",
        dot_light="#e6f4f8",
        dot_warm="#93c5d6",
        text_main="#f7fbfd",
    ),
    "vermeer": WavePalette(
        name="vermeer",
        bg_top="#1a335e",
        bg_bottom="#0e1f3d",
        wave1="#284e87",
        wave2="#3e72b8",
        wave3="#203f70",
        wave4="#13294d",
        orb="#d4a23f",
        dot_light="#f5ead0",
        dot_warm="#e2c478",
        text_main="#fcfaf5",
    ),
    "monet": WavePalette(
        name="monet",
        bg_top="#2e2959",
        bg_bottom="#1b183a",
        wave1="#484087",
        wave2="#8b83c7",
        wave3="#3a3370",
        wave4="#241f4a",
        orb="#6b62bd",
        dot_light="#ebe8fc",
        dot_warm="#b8b2e8",
        text_main="#faf9ff",
    ),
    "morandi_rose": WavePalette(
        name="morandi_rose",
        bg_top="#6b3f44",
        bg_bottom="#4a292d",
        wave1="#8c565c",
        wave2="#c48f8e",
        wave3="#78474d",
        wave4="#593337",
        orb="#a85c60",
        dot_light="#f7eae8",
        dot_warm="#deb6b4",
        text_main="#fdf8f7",
    ),
    "morandi_taupe": WavePalette(
        name="morandi_taupe",
        bg_top="#3d3732",
        bg_bottom="#25211e",
        wave1="#574f48",
        wave2="#968a7e",
        wave3="#48413b",
        wave4="#302b27",
        orb="#b08968",
        dot_light="#ede8e1",
        dot_warm="#c2b6a8",
        text_main="#fbf9f6",
    ),
    "amber": WavePalette(
        name="amber",
        bg_top="#a85212",
        bg_bottom="#73300b",
        wave1="#cc711f",
        wave2="#e6a64c",
        wave3="#b85c16",
        wave4="#8a3f0e",
        orb="#d96b18",
        dot_light="#fef3d6",
        dot_warm="#f2c478",
        text_main="#fffdf7",
    ),
}

# Ordered genre/theme rules: (theme_key, palette_name, keywords)
THEME_PALETTE_RULES: list[tuple[str, str, tuple[str, ...]]] = [
    (
        "tech",
        "cobalt",
        (
            "python", "算法", "人月神话", "mythical man-month", "编程", "代码", "架构",
            "软件工程", "数据结构", "机器学习", "深度学习", "人工智能", "linux", "zdc:dnwl",
        ),
    ),
    (
        "science",
        "cyan_lake",
        (
            "neuroscience", "brain", "ptsd", "心理", "精神", "脑科学", "生物学", "物理",
            "医学", "科普", "数学", "进化", "演化", "神经", "surviving to thriving",
        ),
    ),
    (
        "scifi",
        "monet",
        (
            "仿生人", "电子羊", "androids", "科幻", "三体", "物语", "爱玛侬", "药师少女",
            "迷宫饭", "神话生物", "奇幻", "推理", "沙丘", "philip k. dick",
        ),
    ),
    (
        "history",
        "morandi_taupe",
        (
            "战争史", "历史", "纪实", "二手时间", "secondhand time", "毛泽东选集", "20世纪",
            "辛弃疾", "新传", "传记", "回忆录", "伯罗奔尼撒", "阿列克谢耶维奇", "史记",
        ),
    ),
    (
        "philosophy",
        "vermeer",
        (
            "哲学", "存在", "美学", "导论", "introduction to literatu", "加缪", "camus",
            "反抗", "忧郁", "批判", "思想", "伦理", "形而上学", "尼采", "康德",
        ),
    ),
    (
        "travel_art",
        "amber",
        (
            "lonely planet", "孤独星球", "旅行", "摄影", "画集", "art collection", "设定资料",
            "哆啦a梦", "漫画", "小王子", "little prince", "petit prince",
        ),
    ),
    (
        "essay",
        "cerulean",
        (
            "随笔", "散文", "笔记", "书信", "日记", "料理", "孤独", "个人的体验",
            "personal matter", "小川洋子", "生活",
        ),
    ),
    (
        "poetry_women",
        "morandi_rose",
        (
            "张爱玲", "诗集", "poems", "brecht", "残雪", "女性", "爱", "玫瑰", "温柔",
        ),
    ),
    (
        "literature",
        "vermilion",
        (
            "红与黑", "rouge et le noir", "福楼拜", "井上靖", "小说", "名著", "文学",
            "凯雷特", "万有引力", "品钦", "司汤达", "亨利·詹姆斯", "管家", "撒旦探戈",
        ),
    ),
]


def _calibre_env() -> dict[str, str]:
    env = dict(os.environ)
    runtime_root = Path(__file__).resolve().parent.parent / ".calibre_runtime"
    for key, sub in (
        ("CALIBRE_CONFIG_DIRECTORY", "config"),
        ("CALIBRE_CACHE_DIRECTORY", "cache"),
        ("CALIBRE_TEMP_DIR", "tmp"),
    ):
        d = runtime_root / sub
        d.mkdir(parents=True, exist_ok=True)
        env.setdefault(key, str(d))
    return env


PROMO_BLURB_RE = re.compile(
    r"(?:必读|代表作|推荐|译者|新译|新版|全集|套装|经典|纪念版|诺贝尔|作者|导读|果麦|译林|理想国|上海译文|z-?library|1lib|共\d+|册|卷|出版)",
    re.IGNORECASE,
)


def _clean_book_title_and_subtitle(raw_title: str, source_path: Optional[Path] = None) -> tuple[str, str]:
    """Extract clean display title and optional foreign/original-language subtitle."""
    t = (raw_title or "").strip()
    if (not t or t.lower() in {"unknown", "未知", "untitled", "none"}) and source_path is not None:
        t, _ = parse_zlibrary_filename(source_path)

    t = re.sub(r"^\(NEW\)\s*", "", t, flags=re.IGNORECASE)
    t = re.sub(r"[\s_]*\(Z-Library\)[\s_]*$", "", t, flags=re.IGNORECASE)
    t = re.sub(r"[\s_]*\(z-library\.sk.*?\)[\s_]*$", "", t, flags=re.IGNORECASE)

    subtitle = ""
    # Split "中文标题 = English Title" or "中文_=_English_Title"
    if " = " in t or "_=_" in t:
        left, right = re.split(r"\s*=\s*|_=_\s*", t, maxsplit=1)
        t = left.strip()
        right_clean = right.replace("_", " ").strip()
        if ":" in right_clean and len(right_clean) > 36:
            right_clean = right_clean.split(":", 1)[0].strip()
        if not CJK_RE.search(right_clean):
            subtitle = right_clean
    else:
        # Iteratively strip trailing parentheticals; keep only concise non-CJK original-title parentheticals
        for _ in range(3):
            m_cn = re.match(r"^(.*?)[\s_]*（([^（）]{2,})）[\s_]*$", t)
            m_en = re.match(r"^(.*?)[\s_]*\(([^()]{2,})\)[\s_]*$", t)
            m = m_cn or m_en
            if not m:
                break
            inner = m.group(2).replace("_", " ").strip()
            t = m.group(1).strip(" _")
            if (
                not subtitle
                and not PROMO_BLURB_RE.search(inner)
                and not _SITE_DOMAIN_RE.search(inner)
                and not CJK_RE.search(inner)
                and len(inner) <= 60
            ):
                subtitle = inner

    # Strip promotional brackets like 【...】 and verbose CJK subtitle after colon
    t = re.sub(r"【.*?】", "", t).strip(" _-")
    if CJK_RE.search(t) and ("：" in t or ":" in t):
        prefix = re.split(r"[：:]", t, maxsplit=1)[0].strip()
        if len(prefix) >= 2:
            t = prefix

    # Recover foreign subtitle from Zlibrary filename if OPF title didn't carry it
    if not subtitle and source_path is not None and ("_=_" in source_path.stem or " = " in source_path.stem):
        _, right = re.split(r"_=_\s*|\s*=\s*", source_path.stem, maxsplit=1)
        right = re.sub(r"\s*_\([^)]*\).*$", "", right)
        right = re.sub(r"\s*\([^)]*\).*$", "", right).replace("_", " ").strip()
        if ":" in right and len(right) > 36:
            right = right.split(":", 1)[0].strip()
        if right and not CJK_RE.search(right):
            subtitle = right

    return t or "Untitled", subtitle


_INVALID_FILENAME_CHARS_RE = re.compile(r'[\\/:*?"<>|\r\n\t]+')


def _clean_filename_author(raw_author: str) -> str:
    s = _SITE_DOMAIN_RE.sub("", raw_author or "").strip(" ,，;；/、")
    if not s:
        return ""
    # Strip leading [美], 【德】, （日）, (英), 「美」 nationality tags
    s = re.sub(r"^\s*(?:[【\[（(「][^】\]）)」]{1,12}[】\]）)」]\s*)+", "", s).strip()
    # Strip trailing transliteration parentheses like "(Thucydides)"
    s = re.sub(r"\s*[（(][A-Za-zÀ-ÿ\s.\-·•]+[)）]\s*$", "", s).strip()
    # Strip trailing role suffixes like "著", "编著", "译"
    s = re.sub(r"\s*(?:等|编著|主编|编|著|撰|译)+\s*$", "", s).strip()
    # Replace middle spaces with dot/space normalization & strip invalid filename chars
    s = _INVALID_FILENAME_CHARS_RE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip(" .")


def format_clean_book_filename(
    title: str = "",
    authors: Optional[list[str]] = None,
    source_path: Optional[Path] = None,
    ext: str = "pdf",
) -> str:
    """Build a standardized '<书名> <作者>.<ext>' filename safe for Windows/macOS/Linux."""
    fb_title, fb_authors = ("", [])
    if source_path is not None:
        fb_title, fb_authors = parse_zlibrary_filename(source_path)

    raw_title = (title or "").strip()
    if raw_title.lower() in {"unknown", "未知", "untitled", "none"}:
        raw_title = ""
    raw_title = raw_title or fb_title or (source_path.stem if source_path else "Untitled")
    clean_title, _ = _clean_book_title_and_subtitle(raw_title, source_path=source_path)
    if (not clean_title or clean_title == "Untitled") and fb_title:
        clean_title, _ = _clean_book_title_and_subtitle(fb_title, source_path=source_path)
    clean_title = _INVALID_FILENAME_CHARS_RE.sub(" ", clean_title or "Untitled")
    clean_title = re.sub(r"\s+", " ", clean_title).strip(" ._") or "Untitled"

    valid_authors = [a for a in (authors or []) if a and a.strip().lower() not in {"unknown", "未知", "none"}]
    raw_authors = valid_authors or fb_authors
    cleaned_authors: list[str] = []
    seen_lower: set[str] = set()
    for a in raw_authors:
        for part in re.split(r"[/;；、,&]+", a or ""):
            ca = _clean_filename_author(part)
            if ca and ca.lower() not in seen_lower:
                seen_lower.add(ca.lower())
                cleaned_authors.append(ca)

    if len(cleaned_authors) == 0:
        author_part = ""
    elif len(cleaned_authors) <= 2:
        author_part = "、".join(cleaned_authors)
    else:
        author_part = f"{cleaned_authors[0]} 等"

    stem = f"{clean_title} {author_part}".strip() if author_part else clean_title
    if len(stem) > 120:
        stem = stem[:120].rstrip(" .")
    clean_ext = ext.lstrip(".").lower() or "pdf"
    return f"{stem}.{clean_ext}"


KNOWN_PHRASE_SPLITS: dict[str, list[str]] = {
    "仿生人会梦见电子羊吗？": ["仿生人", "会梦见", "电子羊吗？"],
    "伯罗奔尼撒战争史": ["伯罗奔尼撒", "战争史"],
    "万有引力之虹": ["万有引力", "之虹"],
    "追忆似水年华": ["追忆", "似水年华"],
    "月亮与六便士": ["月亮", "与六便士"],
    "不能承受的生命之轻": ["不能承受的", "生命之轻"],
    "身体从未忘记": ["身体", "从未忘记"],
    "一个叫欧维的男人决定去死": ["一个叫", "欧维的男人", "决定去死"],
    "我身上有个不可战胜的夏天": ["我身上有个", "不可战胜的", "夏天"],
    "百年孤独": ["百年孤独"],
    "红与黑": ["红与黑"],
}


def _split_vertical_cjk_columns(title: str) -> list[str]:
    """Split a Chinese title into semantically natural vertical columns (1-5 chars stay 1 column)."""
    clean = re.sub(r"\s+", "", title)
    if len(clean) >= 4 and clean.startswith("《") and clean.endswith("》"):
        clean = clean[1:-1]

    if clean in KNOWN_PHRASE_SPLITS:
        return list(KNOWN_PHRASE_SPLITS[clean])

    # Explicit punctuation split
    for sep in ("：", "——", "—", "，", "、"):
        if sep in clean:
            parts = [p for p in clean.split(sep) if p]
            if len(parts) >= 2 and all(len(p) <= 7 for p in parts):
                return parts

    n = len(clean)
    if n <= 5:
        return [clean]

    # Try semantic split at natural Chinese particles / boundaries for 6..12 chars
    if 6 <= n <= 10:
        # Prefer splitting after '的'/'之' if balanced, or before '与'/'和'/'战争史'/'日记'/'故事'
        best_idx = -1
        for m in re.finditer(r"(?<=[的之])|(?=[与和会是在])|(?=(?:战争史|小说集|全集|作品集|回忆录|笔记))", clean):
            pos = m.start()
            if 2 <= pos <= n - 2:
                if best_idx == -1 or abs(pos - n / 2) < abs(best_idx - n / 2):
                    best_idx = pos
        if best_idx != -1:
            cols = [clean[:best_idx], clean[best_idx:]]
        else:
            mid = math.ceil(n / 2)
            cols = [clean[:mid], clean[mid:]]
    elif n <= 14:
        c1 = max(2, n // 3)
        rem = n - c1
        c2 = rem // 2
        cols = [clean[:c1], clean[c1 : c1 + c2], clean[c1 + c2 :]]
    else:
        trimmed = clean[:16]
        chunk = math.ceil(len(trimmed) / 4)
        cols = [trimmed[i : i + chunk] for i in range(0, len(trimmed), chunk)]

    fixed: list[str] = []
    for col in cols:
        if not col:
            continue
        if fixed and PUNCT_ONLY_RE.match(col):
            fixed[-1] += col
        else:
            fixed.append(col)
    return fixed or [clean]


def classify_book_palette(
    title: str,
    subtitle: str = "",
    authors: Optional[list[str]] = None,
    tags: Optional[list[str]] = None,
    source_path: Optional[Path] = None,
) -> tuple[str, str]:
    """Classify a book into (theme_name, palette_name) based on title, tags, authors, and filename."""
    haystack_parts = [
        title or "",
        subtitle or "",
        " ".join(authors or []),
        " ".join(tags or []),
        source_path.name if source_path else "",
    ]
    haystack = " ".join(haystack_parts).lower()
    for theme, palette_name, keywords in THEME_PALETTE_RULES:
        if any(kw in haystack for kw in keywords):
            return theme, palette_name
    keys = list(WAVE_PALETTES.keys())
    digest = hashlib.md5((title or "book").encode("utf-8")).digest()
    return "general", keys[digest[0] % len(keys)]


def _pick_palette(
    title: str,
    palette_name: str = "auto",
    subtitle: str = "",
    authors: Optional[list[str]] = None,
    tags: Optional[list[str]] = None,
    source_path: Optional[Path] = None,
) -> WavePalette:
    if palette_name != "auto" and palette_name in WAVE_PALETTES:
        return WAVE_PALETTES[palette_name]
    _, matched_palette = classify_book_palette(
        title=title,
        subtitle=subtitle,
        authors=authors,
        tags=tags,
        source_path=source_path,
    )
    return WAVE_PALETTES[matched_palette]


COVER_MOTIFS = (
    "wave",
    "concentric",
    "topo",
    "prism",
    "horizon",
    "weave",
    "constructivist",
    "mondrian",
)

TITLE_LAYOUTS = (
    "vertical-classic",
    "vertical-left",
    "editorial-top",
    "center-plaque",
    "foreign-split",
)


def _pick_motif(title: str, motif_name: str = "auto") -> str:
    if motif_name != "auto" and motif_name in COVER_MOTIFS:
        return motif_name
    return "mondrian"


def _pick_title_layout(title: str, layout_name: str = "auto") -> str:
    is_cjk = bool(CJK_RE.search(title))
    if layout_name != "auto" and layout_name in TITLE_LAYOUTS:
        # Pure foreign books fall back from CJK vertical-only styles only if explicitly vertical? Keep user choice,
        # but when 'auto', choose CJK-friendly vs foreign-friendly layouts automatically.
        return layout_name
    if not is_cjk:
        foreign_pool = ("foreign-split", "editorial-top", "center-plaque")
        digest = hashlib.md5(title.encode("utf-8")).digest()
        return foreign_pool[digest[5] % len(foreign_pool)]
    return "vertical-classic"


# Museum / Famous-Painting & Morandi multi-tone block palettes for Mondrian cells.
# Keys: (c_tr, c_ml_top, c_mm_top, c_mr_top, c_ml_mid, c_ml_bot, c_core, c_c2_top, c_c2_bot, c_mr_bot, c_bl)
# Keeps top-left (0..450, 0..210) and bottom-right (165..700, 520..994) deep and calm for white typography.
MONDRIAN_CELL_PALETTES: dict[str, dict[str, str]] = {
    "vermeer": {
        "c_tr": "#162d54",
        "c_ml_top": "#2b4f82",
        "c_mm_top": "#4c6e85",
        "c_mr_top": "#1d3d6b",
        "c_ml_mid": "#695843",
        "c_ml_bot": "#3c5a80",
        "c_core": "#c89b44",      # Vermeer pearl ochre turban
        "c_c2_top": "#244370",
        "c_c2_bot": "#d6ccb4",    # Pearl ivory
        "c_mr_bot": "#32588c",
        "c_bl": "#152b4f",
    },
    "monet": {
        "c_tr": "#241f4a",
        "c_ml_top": "#3e4e7a",
        "c_mm_top": "#665f9c",
        "c_mr_top": "#2e3c63",
        "c_ml_mid": "#526a82",
        "c_ml_bot": "#423a73",
        "c_core": "#9b7a93",      # Waterlily dusty rose
        "c_c2_top": "#352f63",
        "c_c2_bot": "#a6a0cf",    # Mist lavender
        "c_mr_bot": "#4b5a8c",
        "c_bl": "#211d42",
    },
    "morandi_rose": {
        "c_tr": "#4f2d32",
        "c_ml_top": "#7c575c",
        "c_mm_top": "#a19488",    # Morandi warm stone grey
        "c_mr_top": "#5e3d42",
        "c_ml_mid": "#647573",    # Morandi dusty celadon
        "c_ml_bot": "#876165",
        "c_core": "#c49687",      # Morandi terracotta blush
        "c_c2_top": "#664348",
        "c_c2_bot": "#d1c5ba",    # Chalk plaster
        "c_mr_bot": "#7a5358",
        "c_bl": "#47282c",
    },
    "morandi_taupe": {
        "c_tr": "#2b2622",
        "c_ml_top": "#595048",
        "c_mm_top": "#8c8276",    # Morandi linen grey
        "c_mr_top": "#3b3530",
        "c_ml_mid": "#5c6b6e",    # Morandi slate mist
        "c_ml_bot": "#6e5c52",
        "c_core": "#b08968",      # Terracotta clay
        "c_c2_top": "#453e38",
        "c_c2_bot": "#c9bfb2",    # Warm chalk
        "c_mr_bot": "#524941",
        "c_bl": "#26211e",
    },
    "cyan_lake": {
        "c_tr": "#103b4a",
        "c_ml_top": "#216178",
        "c_mm_top": "#5a97ab",    # Lake cyan mist
        "c_mr_top": "#184c5e",
        "c_ml_mid": "#5c7a7c",
        "c_ml_bot": "#2d6f85",
        "c_core": "#bd9f7b",      # Warm sandstone contrast
        "c_c2_top": "#1f5366",
        "c_c2_bot": "#9bc4cf",    # Pale mineral cyan
        "c_mr_bot": "#296980",
        "c_bl": "#0f3340",
    },
    "cerulean": {
        "c_tr": "#18394a",
        "c_ml_top": "#2d6178",
        "c_mm_top": "#6d9eb3",    # Song celadon blue
        "c_mr_top": "#1f495e",
        "c_ml_mid": "#857c75",    # Morandi warm ash
        "c_ml_bot": "#386b82",
        "c_core": "#b8c7ce",      # Moon-white porcelain
        "c_c2_top": "#285369",
        "c_c2_bot": "#9c8b8f",    # Muted plum-grey
        "c_mr_bot": "#36677d",
        "c_bl": "#153240",
    },
    "cobalt": {
        "c_tr": "#102d57",
        "c_ml_top": "#245594",
        "c_mm_top": "#5482ba",    # Starry Night sky blue
        "c_mr_top": "#193f75",
        "c_ml_mid": "#4a6c82",
        "c_ml_bot": "#2b60a3",
        "c_core": "#cfa14e",      # Starry Night muted gold
        "c_c2_top": "#1c4882",
        "c_c2_bot": "#9ab7db",    # Soft periwinkle
        "c_mr_bot": "#295c9e",
        "c_bl": "#0e274a",
    },
    "vermilion": {
        "c_tr": "#8c1b12",
        "c_ml_top": "#b53626",
        "c_mm_top": "#cf7e59",    # Muted terracotta apricot
        "c_mr_top": "#992017",
        "c_ml_mid": "#354d6e",    # Matisse Prussian contrast
        "c_ml_bot": "#bf4734",
        "c_core": "#d1984d",      # Warm ochre gold
        "c_c2_top": "#a3271c",
        "c_c2_bot": "#dfd0bc",    # Warm parchment
        "c_mr_bot": "#ad3728",
        "c_bl": "#7a160e",
    },
    "amber": {
        "c_tr": "#6b2e0c",
        "c_ml_top": "#9e4d17",
        "c_mm_top": "#d49c4c",    # Sunflower wheat ochre
        "c_mr_top": "#7d370e",
        "c_ml_mid": "#3f5b73",    # Van Gogh slate-blue contrast
        "c_ml_bot": "#b35c1e",
        "c_core": "#6e6547",      # Morandi olive bronze
        "c_c2_top": "#874012",
        "c_c2_bot": "#ded0b4",    # Warm linen cream
        "c_mr_bot": "#9c521b",
        "c_bl": "#5c2609",
    },
}


def _render_motif_svg(motif: str, palette: WavePalette, seed: bytes) -> str:
    dy1 = (seed[0] % 41) - 20
    dy2 = (seed[1] % 41) - 20
    orb_x = 335 + (seed[2] % 45)
    orb_y = 390 + (seed[3] % 40)

    if motif == "concentric":
        cx = 230 + (seed[5] % 40)
        cy = 385 + (seed[6] % 40)
        return f"""
    <circle cx="{cx}" cy="{cy}" r="390" fill="{palette.wave1}" fill-opacity="0.28"/>
    <circle cx="{cx+15}" cy="{cy-10}" r="275" fill="{palette.wave2}" fill-opacity="0.24"/>
    <circle cx="{cx}" cy="{cy}" r="460" fill="none" stroke="{palette.dot_light}" stroke-opacity="0.34" stroke-width="2.2"/>
    <circle cx="{cx}" cy="{cy}" r="390" fill="none" stroke="{palette.dot_light}" stroke-opacity="0.45" stroke-width="1.8"/>
    <circle cx="{cx+15}" cy="{cy-10}" r="320" fill="none" stroke="{palette.dot_light}" stroke-opacity="0.28" stroke-width="1.4" stroke-dasharray="10 8"/>
    <circle cx="{cx+15}" cy="{cy-10}" r="250" fill="none" stroke="{palette.dot_light}" stroke-opacity="0.52" stroke-width="2"/>
    <circle cx="{cx+15}" cy="{cy-10}" r="180" fill="none" stroke="{palette.wave2}" stroke-opacity="0.7" stroke-width="1.6"/>
    <circle cx="{cx+15}" cy="{cy-10}" r="24" fill="{palette.orb}"/>
    <circle cx="{cx+255}" cy="{cy-82}" r="9" fill="{palette.dot_light}" fill-opacity="0.82"/>
    <circle cx="{cx-125}" cy="{cy+202}" r="6" fill="{palette.dot_light}" fill-opacity="0.55"/>"""

    if motif == "topo":
        parts = [f'<path d="M-40,480 C150,430 280,290 460,310 C590,324 660,240 740,210 L740,994 L-40,994 Z" fill="{palette.wave4}" fill-opacity="0.52"/>']
        for i in range(9):
            y = 180 + i * 44
            amp = 45 + (i % 3) * 18
            sw = 3.0 if i == 4 else 1.5
            op = 0.78 if i == 4 else round(0.28 + (i % 4) * 0.1, 2)
            parts.append(
                f'<path d="M-40,{y+80+dy1} C140,{y-amp+dy2} 310,{y+amp+35+dy1} 490,{y-20+dy2} C600,{y-55} 670,{y+25} 740,{y-10}" '
                f'fill="none" stroke="{palette.dot_light}" stroke-opacity="{op}" stroke-width="{sw}"/>'
            )
        parts.append(f'<circle cx="348" cy="{382+dy2}" r="14" fill="{palette.orb}" stroke="{palette.dot_light}" stroke-opacity="0.85" stroke-width="2.5"/>')
        return "\n    ".join(parts)

    if motif == "prism":
        return f"""
    <polygon points="-20,{110+dy1} 740,0 740,430 -20,690" fill="{palette.wave1}" fill-opacity="0.45"/>
    <polygon points="140,0 740,0 740,280 280,{580+dy2} -20,380" fill="{palette.wave2}" fill-opacity="0.28"/>
    <polygon points="-20,{680+dy1} 740,380 740,994 -20,994" fill="{palette.wave4}" fill-opacity="0.65"/>"""

    if motif == "horizon":
        parts = [
            f'<rect x="0" y="540" width="700" height="454" fill="{palette.wave4}" fill-opacity="0.6"/>',
            f'<circle cx="350" cy="390" r="64" fill="{palette.wave2}" fill-opacity="0.88"/>',
            f'<circle cx="350" cy="390" r="40" fill="{palette.orb}" fill-opacity="0.92"/>',
        ]
        gaps = [0, 14, 30, 48, 68, 92, 120, 152, 190, 234]
        for idx, dy in enumerate(gaps):
            y = 442 + dy
            op = round(max(0.18, 0.72 - idx * 0.055), 3)
            sw = 2.6 if idx == 0 else 1.5
            parts.append(
                f'<line x1="48" y1="{y}" x2="652" y2="{y}" stroke="{palette.dot_light}" stroke-opacity="{op}" stroke-width="{sw}"/>'
            )
        return "\n    ".join(parts)

    if motif == "weave":
        parts = [f'<path d="M-40,560 Q350,360 740,520 L740,994 L-40,994 Z" fill="{palette.wave4}" fill-opacity="0.68"/>']
        for i in range(15):
            t = i / 14.0
            x1 = -20
            y1 = round(160 + t * 440, 1)
            x2 = round(120 + t * 600, 1)
            y2 = round(590 - t * 430, 1)
            parts.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{palette.dot_light}" stroke-opacity="0.34" stroke-width="1.35"/>')
        for i in range(11):
            t = i / 10.0
            parts.append(
                f'<path d="M-20,{round(300+t*220,1)} Q{round(300+t*80,1)},{round(180+t*150,1)} 720,{round(260+t*180,1)}" '
                f'fill="none" stroke="{palette.wave2}" stroke-opacity="0.45" stroke-width="1.5"/>'
            )
        parts.append(f'<circle cx="330" cy="390" r="16" fill="{palette.orb}"/>')
        return "\n    ".join(parts)

    if motif == "constructivist":
        # Russian Avant-Garde Constructivism: dynamic diagonal wedge, geometric beams, bold circle + split arc
        return f"""
    <polygon points="-40,{590+dy1} 740,150 740,285 -40,{725+dy1}" fill="{palette.wave1}" fill-opacity="0.62"/>
    <polygon points="-40,{725+dy1} 740,285 740,994 -40,994" fill="{palette.wave4}" fill-opacity="0.58"/>
    <polygon points="150,0 245,0 595,994 500,994" fill="{palette.wave2}" fill-opacity="0.30"/>
    <circle cx="355" cy="{375+dy1}" r="118" fill="{palette.wave2}" fill-opacity="0.48"/>
    <path d="M 355,{257+dy1} A 118,118 0 0,1 355,{493+dy1} Z" fill="{palette.orb}" fill-opacity="0.88"/>
    <polygon points="75,{555+dy1} 235,{465+dy1} 175,{600+dy1}" fill="{palette.dot_light}" fill-opacity="0.65"/>
    <line x1="-40" y1="{590+dy1}" x2="740" y2="150" stroke="{palette.dot_light}" stroke-opacity="0.72" stroke-width="2.6"/>
    <line x1="120" y1="0" x2="545" y2="994" stroke="{palette.dot_light}" stroke-opacity="0.45" stroke-width="1.8"/>
    <rect x="470" y="{210+dy2}" width="92" height="10" transform="rotate(-29 470 {210+dy2})" fill="{palette.dot_light}" fill-opacity="0.78"/>"""

    if motif == "mondrian":
        # De Stijl / Mondrian Neoplasticism with curated World-Painting & Morandi cell pigments
        mc = MONDRIAN_CELL_PALETTES.get(palette.name)
        if mc:
            c_tr = mc["c_tr"]
            c_ml_top = mc["c_ml_top"]
            c_mm_top = mc["c_mm_top"]
            c_mr_top = mc["c_mr_top"]
            c_ml_mid = mc["c_ml_mid"]
            c_ml_bot = mc["c_ml_bot"]
            c_core = mc["c_core"]
            c_c2_top = mc["c_c2_top"]
            c_c2_bot = mc["c_c2_bot"]
            c_mr_bot = mc["c_mr_bot"]
            c_bl = mc["c_bl"]
        else:
            c_tr = c_mr_top = c_bl = palette.wave4
            c_ml_top = c_ml_bot = c_mr_bot = palette.wave1
            c_mm_top = c_c2_bot = palette.wave2
            c_ml_mid = c_c2_top = palette.wave3
            c_core = palette.orb
        return f"""
    <rect x="450" y="0" width="250" height="210" fill="{c_tr}" fill-opacity="0.72"/>
    <rect x="0" y="210" width="165" height="135" fill="{c_ml_top}" fill-opacity="0.88"/>
    <rect x="165" y="210" width="285" height="135" fill="{c_mm_top}" fill-opacity="0.88"/>
    <rect x="450" y="210" width="250" height="135" fill="{c_mr_top}" fill-opacity="0.82"/>
    <rect x="0" y="345" width="165" height="100" fill="{c_ml_mid}" fill-opacity="0.90"/>
    <rect x="0" y="445" width="165" height="75" fill="{c_ml_bot}" fill-opacity="0.88"/>
    <rect x="165" y="345" width="150" height="175" fill="{c_core}" fill-opacity="0.94"/>
    <rect x="315" y="345" width="135" height="100" fill="{c_c2_top}" fill-opacity="0.86"/>
    <rect x="315" y="445" width="135" height="75" fill="{c_c2_bot}" fill-opacity="0.92"/>
    <rect x="450" y="345" width="250" height="175" fill="{c_mr_bot}" fill-opacity="0.84"/>
    <rect x="0" y="520" width="165" height="474" fill="{c_bl}" fill-opacity="0.74"/>
    <rect x="165" y="520" width="535" height="474" fill="{palette.wave4}" fill-opacity="0.52"/>
    <line x1="0" y1="210" x2="700" y2="210" stroke="{palette.dot_light}" stroke-opacity="0.78" stroke-width="3.2"/>
    <line x1="0" y1="345" x2="700" y2="345" stroke="{palette.dot_light}" stroke-opacity="0.70" stroke-width="2.4"/>
    <line x1="0" y1="445" x2="450" y2="445" stroke="{palette.dot_light}" stroke-opacity="0.62" stroke-width="2.2"/>
    <line x1="0" y1="520" x2="700" y2="520" stroke="{palette.dot_light}" stroke-opacity="0.82" stroke-width="3.6"/>
    <line x1="165" y1="210" x2="165" y2="994" stroke="{palette.dot_light}" stroke-opacity="0.74" stroke-width="3.0"/>
    <line x1="315" y1="345" x2="315" y2="520" stroke="{palette.dot_light}" stroke-opacity="0.70" stroke-width="2.4"/>
    <line x1="450" y1="0" x2="450" y2="520" stroke="{palette.dot_light}" stroke-opacity="0.78" stroke-width="3.2"/>"""

    # Default: "wave"
    dots_svg = []
    dot_coords = [
        (165, 225, 6, palette.dot_warm, 0.55),
        (248, 305, 5, palette.dot_warm, 0.45),
        (112, 412, 6, palette.dot_warm, 0.50),
        (292, 260, 6, palette.dot_warm, 0.45),
        (485, 182, 6, palette.dot_light, 0.60),
        (428, 418, 7, palette.dot_light, 0.62),
        (518, 448, 8, palette.dot_light, 0.55),
        (590, 410, 6, palette.dot_light, 0.45),
        (372, 295, 5, palette.dot_light, 0.40),
        (215, 495, 5, palette.dot_warm, 0.45),
        (295, 588, 5, palette.dot_warm, 0.35),
    ]
    for cx, cy, r, col, op in dot_coords:
        jx = cx + ((seed[(cx + cy) % 16] % 19) - 9)
        jy = cy + ((seed[(cx * 3 + cy) % 16] % 19) - 9)
        dots_svg.append(f'<circle cx="{jx}" cy="{jy}" r="{r}" fill="{col}" fill-opacity="{op}"/>')
    dots_markup = "\n    ".join(dots_svg)
    return f"""
    <path d="M-40,{175+dy1} C120,{245+dy1} 220,{85+dy2} 420,{118+dy1} C560,138 640,30 740,0 L740,994 L-40,994 Z" fill="{palette.wave1}" fill-opacity="0.58"/>
    <path d="M-40,{420+dy2} C160,{340+dy1} 240,{140+dy2} 480,{140+dy1} C600,140 670,220 740,190 L740,994 L-40,994 Z" fill="{palette.wave2}" fill-opacity="0.48"/>
    <path d="M-40,{620+dy1} C110,{560+dy2} 220,{580+dy1} 370,{420+dy2} C510,270 610,330 740,260 L740,994 L-40,994 Z" fill="{palette.wave3}" fill-opacity="0.62"/>
    <path d="M-40,{760+dy2} C150,700 320,{620+dy1} 520,{560+dy2} C630,525 690,560 740,540 L740,994 L-40,994 Z" fill="{palette.wave4}" fill-opacity="0.88"/>
    <circle cx="{orb_x}" cy="{orb_y}" r="24" fill="{palette.orb}"/>
    {dots_markup}"""


def _filter_clean_tags(tags: list[str]) -> list[str]:
    return [t.strip() for t in tags if t and t.strip() and not SPAM_META_RE.search(t)]


def _filter_clean_publisher(publisher: str) -> str:
    p = (publisher or "").strip()
    if not p or SPAM_META_RE.search(p):
        return ""
    return p


def _build_title_author_blocks(
    title: str,
    subtitle: str,
    authors: list[str],
    tags: list[str],
    palette: WavePalette,
    title_layout: str,
    front_info: Optional[dict[str, str]] = None,
    top_author_override: str = "",
    top_sub_override: str = "",
) -> tuple[str, str]:
    """Return (layout_css, layout_html) for one of 5 title/author designs with NO publisher info.
    Uses 「国名简写」作者名 format and author's native language in the top-left corner.
    """
    is_cjk = bool(CJK_RE.search(title))
    fi = front_info or {}
    author_bracketed = format_japanese_bracket_author(authors, extra_frontmatter_author=fi.get("author_with_country", ""))
    native_author, native_sub = _resolve_native_top_left(
        clean_title=title,
        subtitle=subtitle,
        authors=authors,
        front_info=fi,
        top_author_override=top_author_override,
        top_sub_override=top_sub_override,
    )
    author_top = native_author or author_bracketed or "Classic Edition"
    # Japanese/CJK native top-left looks cleaner upright than faux-italicized
    top_is_cjk_or_kana = bool(re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", author_top + native_sub))
    top_font_style = "normal" if top_is_cjk_or_kana else "italic"

    # Pre-split CJK vertical columns when needed
    if is_cjk:
        cols = _split_vertical_cjk_columns(title)
        max_col_len = max(len(c) for c in cols)
        vert_pt = 48 if (max_col_len <= 4 and len(cols) <= 2) else (44 if (max_col_len <= 5 and len(cols) <= 3) else 34)
        vert_inner = "<br/>".join(html.escape(c) for c in cols)
        horiz_pt = 38 if len(title) <= 10 else (30 if len(title) <= 20 else 24)
    else:
        cols = [title]
        max_col_len = len(title)
        vert_pt = 28
        vert_inner = html.escape(title)
        horiz_pt = 38 if len(title) <= 18 else (30 if len(title) <= 36 else 24)

    esc_title = html.escape(title)
    esc_author_top = html.escape(author_top)
    esc_sub = html.escape(native_sub)
    raw_byline = author_bracketed or author_top
    esc_byline = html.escape(raw_byline)
    esc_byline_vert = re.sub(r"[·•‧・]", '<span class="v-dot">・</span>', esc_byline)
    author_len = max(1, len(raw_byline))
    if is_cjk:
        # Scale author font so shorter names stay prominent (~20.5pt) while long names fit cleanly within ~90% of title column height
        max_fit_pt = (0.90 * max_col_len * vert_pt) / (author_len * 1.08)
        vert_author_pt = round(max(13.5, min(20.5, max_fit_pt)), 1)
    else:
        vert_author_pt = 18.5 if author_len <= 8 else 16.0

    if title_layout == "vertical-left" and is_cjk:
        css = f"""
.vl-group {{
  position: absolute; left: 40pt; top: 44pt; z-index: 5;
  writing-mode: vertical-rl; text-orientation: mixed;
}}
.vl-author-col {{
  color: rgba(255, 253, 248, 0.90);
  font-family: "Noto Serif SC", "Source Han Serif CN", "STSong", serif;
  font-size: {vert_author_pt}pt; letter-spacing: 0.07em; line-height: 1.25;
  padding-top: 2pt; margin-right: 18pt; text-align: start;
}}
.v-dot {{ display: inline-block; padding: 0.14em 0; text-align: center; }}
.vl-title {{
  color: {palette.text_main}; font-family: "Noto Serif SC", "Source Han Serif CN", "STSong", serif;
  font-size: {vert_pt}pt; font-weight: 500; letter-spacing: 0.05em; line-height: 1.18;
  text-shadow: 0 1pt 4pt rgba(0,0,0,0.14);
  text-align: start;
}}
.vl-meta {{
  position: absolute; right: 38pt; bottom: 40pt; z-index: 5; text-align: right;
  color: {palette.text_main}; font-family: "Georgia", "Noto Serif SC", "Times New Roman", serif;
}}
.vl-author-native {{ font-size: 15.5pt; font-style: {top_font_style}; opacity: 0.95; }}
.vl-sub {{ font-size: 12.5pt; font-style: {top_font_style}; opacity: 0.85; margin-top: 6pt; max-width: 280pt; }}
.vl-rule {{ width: 32pt; height: 1pt; background: rgba(255,253,248,0.65); margin: 10pt 0 8pt auto; }}
"""
        sub_html = f'<div class="vl-sub">{esc_sub}</div>' if esc_sub else ""
        block = f"""
  <div class="vl-group">
    <div class="vl-title">{vert_inner}</div>
    <div class="vl-author-col">{esc_byline_vert}</div>
  </div>
  <div class="vl-meta">
    <div class="vl-rule"></div>
    <div class="vl-author-native">{esc_author_top}</div>
    {sub_html}
  </div>"""
        return css, block

    if title_layout == "editorial-top":
        title_font = '"Noto Serif SC", "Source Han Serif CN", serif' if is_cjk else '"Georgia", "Noto Serif SC", serif'
        css = f"""
.et-box {{
  position: absolute; top: 40pt; left: 38pt; right: 56pt; z-index: 5;
  color: {palette.text_main};
}}
.et-title {{
  font-family: {title_font}; font-size: {horiz_pt}pt; font-weight: 700; line-height: 1.24;
  text-shadow: 0 1pt 4pt rgba(0,0,0,0.14);
}}
.et-sub {{
  font-family: "Georgia", "Noto Serif SC", "Times New Roman", serif; font-style: {top_font_style};
  font-size: 13.5pt; opacity: 0.88; margin-top: 8pt; line-height: 1.38; max-width: 310pt;
}}
.et-rule {{ width: 42pt; height: 1.5pt; background: rgba(255,253,248,0.82); margin: 12pt 0 10pt; }}
.et-author {{
  font-family: "Georgia", "Noto Serif SC", "Times New Roman", serif; font-size: 14.5pt; letter-spacing: 0.05em;
  opacity: 0.92;
}}
"""
        sub_html = f'<div class="et-sub">{esc_sub}</div>' if esc_sub else ""
        block = f"""
  <div class="et-box">
    <div class="et-title">{esc_title}</div>
    {sub_html}
    <div class="et-rule"></div>
    <div class="et-author">{esc_byline}</div>
  </div>"""
        return css, block

    if title_layout == "center-plaque":
        title_font = '"Noto Serif SC", "Source Han Serif CN", serif' if is_cjk else '"Georgia", "Noto Serif SC", serif'
        css = f"""
.cp-box {{
  position: absolute; left: 46pt; right: 46pt; bottom: 68pt; z-index: 5;
  text-align: center; color: {palette.text_main};
}}
.cp-title {{
  font-family: {title_font}; font-size: {horiz_pt}pt; font-weight: 600;
  letter-spacing: {"0.12em" if is_cjk else "0.02em"}; line-height: 1.28;
  text-shadow: 0 1pt 6pt rgba(0,0,0,0.18);
}}
.cp-sub {{
  font-family: "Georgia", "Noto Serif SC", "Times New Roman", serif; font-style: {top_font_style};
  font-size: 13pt; opacity: 0.88; margin-top: 7pt;
}}
.cp-rule {{ width: 32pt; height: 1.2pt; background: rgba(255,253,248,0.82); margin: 12pt auto 10pt; }}
.cp-author {{
  font-family: "Georgia", "Noto Serif SC", "Times New Roman", serif; font-size: 14pt;
  letter-spacing: 0.06em; opacity: 0.94;
}}
"""
        sub_html = f'<div class="cp-sub">{esc_sub}</div>' if esc_sub else ""
        block = f"""
  <div class="cp-box">
    <div class="cp-title">{esc_title}</div>
    {sub_html}
    <div class="cp-rule"></div>
    <div class="cp-author">{esc_byline}</div>
  </div>"""
        return css, block

    if title_layout == "foreign-split" or not is_cjk:
        sub_line = f'<div class="fs-sub">{esc_sub}</div>' if esc_sub else ""
        css = f"""
.fs-top {{
  position: absolute; top: 40pt; left: 38pt; right: 38pt; z-index: 5;
  color: {palette.text_main}; font-family: "Georgia", "Noto Serif SC", "Times New Roman", serif;
}}
.fs-author-wrap {{ display: inline-block; max-width: 100%; }}
.fs-author {{
  font-size: 15.5pt; letter-spacing: 0.14em; text-transform: uppercase; opacity: 0.94;
}}
.fs-rule {{ width: 100%; height: 1.5pt; background: rgba(255,253,248,0.88); margin-top: 10pt; }}
.fs-bottom {{
  position: absolute; left: 38pt; right: 38pt; bottom: 48pt; z-index: 5;
  color: {palette.text_main}; text-align: left;
}}
.fs-title {{
  font-family: "Georgia", "Noto Serif SC", serif; font-size: {horiz_pt}pt; font-weight: 700;
  line-height: 1.22; text-shadow: 0 1pt 4pt rgba(0,0,0,0.16);
}}
.fs-sub {{
  font-family: "Georgia", "Noto Serif SC", "Times New Roman", serif; font-style: {top_font_style};
  font-size: 13.5pt; opacity: 0.88; margin-top: 8pt; line-height: 1.38;
}}
"""
        block = f"""
  <div class="fs-top">
    <div class="fs-author-wrap">
      <div class="fs-author">{esc_author_top}</div>
      <div class="fs-rule"></div>
    </div>
  </div>
  <div class="fs-bottom">
    <div class="fs-title">{esc_title}</div>
    {sub_line}
  </div>"""
        return css, block

    # Default: "vertical-classic" (top-left: native title on top, native author tightly below; bottom-right: tight vertical columns, left author top-aligned with title)
    css = f"""
.top-left {{
  position: absolute; top: 36pt; left: 38pt; z-index: 5;
  color: {palette.text_main};
  font-family: "Georgia", "Noto Serif SC", "Times New Roman", serif;
  font-style: {top_font_style};
}}
.top-title {{ font-size: 24pt; line-height: 1.20; opacity: 0.96; max-width: 245pt; margin-bottom: 2pt; }}
.top-author-wrap {{ display: inline-block; max-width: 280pt; }}
.top-author {{ font-size: 18.5pt; line-height: 1.18; opacity: 0.92; {"white-space: nowrap;" if len(author_top) <= 28 else ""} }}
.top-rule {{ width: 100%; height: 2pt; background: rgba(255,253,248,0.88); margin-top: 8pt; }}
.vc-group {{
  position: absolute; right: 44pt; bottom: 42pt; z-index: 5;
  writing-mode: vertical-rl; text-orientation: mixed;
}}
.vert-title {{
  color: {palette.text_main};
  font-family: "Noto Serif SC", "Source Han Serif CN", "STSong", "SimSun", serif;
  font-size: {vert_pt}pt; font-weight: 500; letter-spacing: 0.05em; line-height: 1.18;
  text-shadow: 0 1pt 4pt rgba(0,0,0,0.12);
  text-align: start;
}}
.vc-author-col {{
  color: rgba(255, 253, 248, 0.92);
  font-family: "Noto Serif SC", "Source Han Serif CN", "STSong", serif;
  font-size: {vert_author_pt}pt; letter-spacing: 0.05em; line-height: 1.25;
  margin-right: 20pt; padding-top: 2pt; text-align: start;
}}
.v-dot {{ display: inline-block; padding: 0.14em 0; text-align: center; }}
"""
    if esc_sub:
        top_html = f"""
  <div class="top-left">
    <div class="top-title">{esc_sub}</div>
    <div class="top-author-wrap">
      <div class="top-author">{esc_author_top}</div>
      <div class="top-rule"></div>
    </div>
  </div>"""
    else:
        top_html = f"""
  <div class="top-left">
    <div class="top-author-wrap">
      <div class="top-title" style="margin-bottom: 0;">{esc_author_top}</div>
      <div class="top-rule"></div>
    </div>
  </div>"""
    author_col_html = f'<div class="vc-author-col">{esc_byline_vert}</div>' if esc_byline_vert else ""
    block = f"""{top_html}
  <div class="vc-group">
    <div class="vert-title">{vert_inner}</div>
    {author_col_html}
  </div>"""
    return css, block


def _scale_hex_color(hex_color: str, factor: float) -> str:
    h = hex_color.lstrip("#")
    if len(h) == 6:
        r = max(0, min(255, int(int(h[0:2], 16) * factor)))
        g = max(0, min(255, int(int(h[2:4], 16) * factor)))
        b = max(0, min(255, int(int(h[4:6], 16) * factor)))
        return f"#{r:02x}{g:02x}{b:02x}"
    return "#888888"


def _render_prism_beams_css_and_html(motif: str, palette: WavePalette, seed: bytes) -> tuple[str, str]:
    """Render tapered screen-blended light beams for prism motif (zero grey artifacts in QtWebEngine PDF)."""
    if motif != "prism":
        return "", ""
    dy1 = (seed[0] % 41) - 20
    c_full = palette.dot_light
    c_mid = _scale_hex_color(c_full, 0.34)
    c_sub = _scale_hex_color(c_full, 0.30)
    c_cross_hi = _scale_hex_color(c_full, 0.45)
    c_cross_lo = _scale_hex_color(c_full, 0.28)
    c_halo1 = _scale_hex_color(c_full, 0.08)
    c_halo2 = _scale_hex_color(c_full, 0.05)

    angle = math.degrees(math.atan2(-(310 + dy1), 760))
    mid_x = -1.0 + 1.02 * (360.0 / 700.0 * 100.0)
    mid_y_main = -1.0 + 1.02 * ((535.0 + dy1 / 2.0) / 994.0 * 100.0)
    mid_y_sub = -1.0 + 1.02 * ((375.0 + dy1 / 2.0) / 994.0 * 100.0)

    beam_css = f"""
.prism-beam-halo1 {{
  position: absolute; left: {mid_x:.2f}%; top: {mid_y_main:.2f}%; width: 118%; height: 14pt; z-index: 2;
  transform: translate(-50%, -100%) rotate({angle:.2f}deg);
  mix-blend-mode: screen;
  background: linear-gradient(90deg, #000000 0%, {c_halo1} 50%, #000000 100%);
}}
.prism-beam-halo2 {{
  position: absolute; left: {mid_x:.2f}%; top: {mid_y_main:.2f}%; width: 118%; height: 34pt; z-index: 2;
  transform: translate(-50%, -100%) rotate({angle:.2f}deg);
  mix-blend-mode: screen;
  background: linear-gradient(90deg, #000000 0%, {c_halo2} 50%, #000000 100%);
}}
.prism-beam-main {{
  position: absolute; left: {mid_x:.2f}%; top: {mid_y_main:.2f}%; width: 118%; height: 2.0pt; z-index: 2;
  transform: translate(-50%, -50%) rotate({angle:.2f}deg);
  mix-blend-mode: screen;
  background: linear-gradient(90deg, #000000 0%, {c_mid} 18%, {c_full} 48%, {c_mid} 82%, #000000 100%);
}}
.prism-beam-sub {{
  position: absolute; left: {mid_x:.2f}%; top: {mid_y_sub:.2f}%; width: 112%; height: 1.2pt; z-index: 2;
  transform: translate(-50%, -50%) rotate({angle:.2f}deg);
  mix-blend-mode: screen;
  background: linear-gradient(90deg, #000000 0%, {c_sub} 28%, {c_sub} 65%, #000000 100%);
}}
.prism-beam-cross {{
  position: absolute; left: 38.5%; top: 48%; width: 1.4pt; height: 68%; z-index: 2;
  transform: translate(-50%, -50%) rotate(-10.8deg);
  mix-blend-mode: screen;
  background: linear-gradient(180deg, #000000 0%, #000000 18%, {c_cross_hi} 40%, {c_cross_lo} 65%, #000000 88%, #000000 100%);
}}"""
    beam_html = """
  <div class="prism-beam-halo2"></div>
  <div class="prism-beam-halo1"></div>
  <div class="prism-beam-main"></div>
  <div class="prism-beam-sub"></div>
  <div class="prism-beam-cross"></div>"""
    return beam_css, beam_html


def _build_wave_cover_html(
    title: str,
    subtitle: str,
    authors: list[str],
    publisher: str,
    tags: list[str],
    palette: WavePalette,
    motif: str = "wave",
    title_layout: str = "vertical-classic",
    front_info: Optional[dict[str, str]] = None,
    top_author_override: str = "",
    top_sub_override: str = "",
) -> str:
    seed = hashlib.sha256(title.encode("utf-8")).digest()
    motif_svg = _render_motif_svg(motif, palette, seed)
    beam_css, beam_html = _render_prism_beams_css_and_html(motif, palette, seed)
    layout_css, layout_html = _build_title_author_blocks(
        title=title,
        subtitle=subtitle,
        authors=authors,
        tags=tags,
        palette=palette,
        title_layout=title_layout,
        front_info=front_info,
        top_author_override=top_author_override,
        top_sub_override=top_sub_override,
    )

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8"/>
<style>
@page {{ margin: 0; size: 176mm 250mm; }}
html, body {{
  margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden;
  background: {palette.bg_top};
}}
.canvas {{
  position: relative; width: 100%; height: 100%; overflow: hidden;
  background: linear-gradient(155deg, {palette.bg_top} 0%, {palette.wave4} 60%, {palette.bg_bottom} 100%);
}}
svg.waves {{
  position: absolute; left: -1%; top: -1%; width: 102%; height: 102%;
}}
.spine-shadow {{
  position: absolute; left: 0; top: 0; bottom: 0; width: 10pt; z-index: 4;
  background: linear-gradient(90deg, rgba(0,0,0,0.16) 0%, rgba(0,0,0,0) 100%);
}}
{beam_css}
{layout_css}
</style>
</head>
<body>
<div class="canvas">
  <svg class="waves" viewBox="0 0 700 994" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg">
    {motif_svg}
  </svg>
  {beam_html}
  <div class="spine-shadow"></div>
  {layout_html}
</div>
</body>
</html>"""


def _apply_paper_grain(img: Image.Image, strength: float = 0.055) -> Image.Image:
    """Apply subtle risograph/matte paper grain texture using Pillow."""
    w, h = img.size
    noise = Image.effect_noise((w, h), 18.0).convert("RGB")
    return ImageChops.blend(img.convert("RGB"), noise, strength)


def generate_wave_cover_png(
    output_png_path: Path,
    title: str,
    authors: Optional[list[str]] = None,
    publisher: str = "",
    tags: Optional[list[str]] = None,
    source_path: Optional[Path] = None,
    palette_name: str = "auto",
    motif_name: str = "auto",
    layout_name: str = "auto",
    top_author_override: str = "",
    top_sub_override: str = "",
) -> Path:
    """Render a high-resolution (1400x1988, exact 176:250 B5) unified series cover PNG."""
    ec = find_calibre_binary("ebook-convert")
    if not ec:
        raise RuntimeError("生成封面需要 Calibre ebook-convert。")

    clean_title, subtitle = _clean_book_title_and_subtitle(title, source_path=source_path)
    front_info = _extract_frontmatter_native_info(source_path)
    palette = _pick_palette(
        clean_title,
        palette_name=palette_name,
        subtitle=subtitle,
        authors=authors,
        tags=tags,
        source_path=source_path,
    )
    motif = _pick_motif(clean_title, motif_name=motif_name)
    title_layout = _pick_title_layout(clean_title, layout_name=layout_name)
    cover_html = _build_wave_cover_html(
        title=clean_title,
        subtitle=subtitle,
        authors=authors or [],
        publisher=publisher,
        tags=tags or [],
        palette=palette,
        motif=motif,
        title_layout=title_layout,
        front_info=front_info,
        top_author_override=top_author_override,
        top_sub_override=top_sub_override,
    )

    staging_base = Path(__file__).resolve().parent.parent / ".calibre_runtime" / "staging"
    staging_base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(staging_base)) as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        html_path = tmp_dir / "cover.html"
        pdf_path = tmp_dir / "cover.pdf"
        html_path.write_text(cover_html, encoding="utf-8")

        subprocess.run(
            [
                str(ec),
                str(html_path),
                str(pdf_path),
                "--disable-font-rescaling",
                "--custom-size", "176x250",
                "--unit", "millimeter",
                "--pdf-page-margin-left", "0",
                "--pdf-page-margin-right", "0",
                "--pdf-page-margin-top", "0",
                "--pdf-page-margin-bottom", "0",
            ],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=_calibre_env(),
        )

        doc = pymupdf.open(str(pdf_path))
        try:
            # Render at 206 DPI and trim 16px edge bleed to eliminate any Qt/PDF sub-pixel white border
            pix = doc[0].get_pixmap(dpi=206, alpha=False)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            if img.width > 40 and img.height > 40:
                img = img.crop((16, 16, img.width - 16, img.height - 16))
            img = img.resize((1400, 1988), Image.Resampling.LANCZOS)
            img = _apply_paper_grain(img, strength=0.05)
            output_png_path.parent.mkdir(parents=True, exist_ok=True)
            img.save(str(output_png_path), format="PNG", optimize=True)
        finally:
            doc.close()

    return output_png_path
