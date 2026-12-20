"""Configuration, Calibre binary discovery, typography presets, and font profiles."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

DEFAULT_SOURCE_DIR = Path(r"D:\文档\Zlibrary")
DEFAULT_OUTPUT_DIR = Path(r"D:\文档\Zlibrary_Converted")
MANIFEST_FILENAME = "manifest.json"

SUPPORTED_EBOOK_EXTS = {".epub", ".mobi", ".azw3"}
SUPPORTED_PDF_EXTS = {".pdf"}


@dataclass(frozen=True)
class PdfLayoutPreset:
    name: str
    description: str
    paper_size: Optional[str] = None
    custom_size: Optional[str] = None  # e.g., "176x250"
    unit: str = "millimeter"
    default_font_size: int = 15
    mono_font_size: int = 12
    margin_top: float = 40.0
    margin_bottom: float = 40.0
    margin_left: float = 36.0
    margin_right: float = 36.0
    line_height: float = 1.65


@dataclass(frozen=True)
class FontProfile:
    name: str
    description: str
    body_css_family: str
    heading_css_family: str
    calibre_serif: str
    calibre_sans: str
    standard_font: str = "serif"


PDF_PRESETS: dict[str, PdfLayoutPreset] = {
    "tablet": PdfLayoutPreset(
        name="tablet",
        description="通用平板/电脑阅读版（B5 尺寸，舒适字号与行距，兼顾阅读与标注）",
        custom_size="176x250",
        unit="millimeter",
        default_font_size=15,
        mono_font_size=12,
        margin_top=40.0,
        margin_bottom=40.0,
        margin_left=36.0,
        margin_right=36.0,
        line_height=1.65,
    ),
    "a4": PdfLayoutPreset(
        name="a4",
        description="标准 A4 打印版（适合打印或大屏阅读）",
        paper_size="a4",
        default_font_size=13,
        mono_font_size=11,
        margin_top=54.0,
        margin_bottom=54.0,
        margin_left=50.0,
        margin_right=50.0,
        line_height=1.6,
    ),
    "eink": PdfLayoutPreset(
        name="eink",
        description="墨水屏阅读器版（紧凑边距、较大字号）",
        custom_size="140x187",
        unit="millimeter",
        default_font_size=16,
        mono_font_size=12,
        margin_top=22.0,
        margin_bottom=22.0,
        margin_left=20.0,
        margin_right=20.0,
        line_height=1.55,
    ),
}


FONT_PRESETS: dict[str, FontProfile] = {
    "editorial": FontProfile(
        name="editorial",
        description="思源宋体出版风（Georgia + Noto Serif SC 正文，微软雅黑标题）",
        body_css_family='"Georgia", "Noto Serif SC", "Source Han Serif CN", "STSong", "SimSun", serif',
        heading_css_family='"Microsoft YaHei", "Noto Sans SC", "Source Han Sans CN", sans-serif',
        calibre_serif="Noto Serif SC",
        calibre_sans="Microsoft YaHei",
        standard_font="serif",
    ),
    "yahei": FontProfile(
        name="yahei",
        description="现代无衬线风（Calibri + 微软雅黑，屏幕锐利清晰）",
        body_css_family='"Calibri", "Microsoft YaHei", "Noto Sans SC", sans-serif',
        heading_css_family='"Microsoft YaHei", "Noto Sans SC", sans-serif',
        calibre_serif="Noto Serif SC",
        calibre_sans="Microsoft YaHei",
        standard_font="sans",
    ),
    "noto-sans": FontProfile(
        name="noto-sans",
        description="思源黑体现代风（Calibri + Noto Sans SC）",
        body_css_family='"Calibri", "Noto Sans SC", "Microsoft YaHei", sans-serif',
        heading_css_family='"Noto Sans SC", "Microsoft YaHei", sans-serif',
        calibre_serif="Noto Serif SC",
        calibre_sans="Noto Sans SC",
        standard_font="sans",
    ),
    "songti": FontProfile(
        name="songti",
        description="传统华文宋体（Georgia + 华文宋体/宋体）",
        body_css_family='"Georgia", "STSong", "SimSun", serif',
        heading_css_family='"Microsoft YaHei", "Noto Sans SC", sans-serif',
        calibre_serif="STSong",
        calibre_sans="Microsoft YaHei",
        standard_font="serif",
    ),
    "fangsong": FontProfile(
        name="fangsong",
        description="仿宋印刷风（Georgia + 仿宋）",
        body_css_family='"Georgia", "FangSong", "STFangsong", serif',
        heading_css_family='"Microsoft YaHei", "Noto Sans SC", sans-serif',
        calibre_serif="FangSong",
        calibre_sans="Microsoft YaHei",
        standard_font="serif",
    ),
    "kaiti": FontProfile(
        name="kaiti",
        description="温润楷体风（Georgia + 楷体，适合文学散文）",
        body_css_family='"Georgia", "KaiTi", "STKaiti", serif',
        heading_css_family='"Microsoft YaHei", "Noto Sans SC", sans-serif',
        calibre_serif="KaiTi",
        calibre_sans="Microsoft YaHei",
        standard_font="serif",
    ),
}


def find_calibre_binary(binary_name: str = "ebook-convert") -> Optional[Path]:
    """Locate a Calibre CLI executable on Windows or PATH."""
    found = shutil.which(binary_name)
    if found:
        return Path(found)

    exe_name = f"{binary_name}.exe" if os.name == "nt" and not binary_name.endswith(".exe") else binary_name
    project_root = Path(__file__).resolve().parent.parent
    candidate_dirs = [
        project_root / "vendor" / "calibre" / "PFiles64" / "Calibre2",
        project_root / "vendor" / "calibre" / "PFiles" / "Calibre2",
        project_root / "vendor" / "calibre" / "Calibre2",
        project_root / "vendor" / "calibre",
        project_root / "vendor" / "calibre" / "ProgramFiles64Folder" / "Calibre2",
        Path(r"C:\Program Files\Calibre2"),
        Path(r"D:\Program Files\Calibre2"),
        Path(r"C:\Program Files (x86)\Calibre2"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Calibre2",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Calibre2",
    ]
    for directory in candidate_dirs:
        candidate = directory / exe_name
        if candidate.is_file():
            return candidate
    vendor_dir = project_root / "vendor" / "calibre"
    if vendor_dir.is_dir():
        for match in vendor_dir.rglob(exe_name):
            if match.is_file():
                return match
    return None


def detect_cjk_fonts() -> tuple[str, str]:
    """Return (serif_family, sans_family) suitable for Chinese/English rendering on Windows."""
    fonts_dirs = [
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts",
    ]
    serif_candidates = [
        ("Noto Serif SC", ["NotoSerifSC-VF.ttf", "NotoSerifCJKsc-Regular.otf"]),
        ("Source Han Serif CN", ["SourceHanSerifCN-Regular.otf", "SourceHanSerifSC-Regular.otf"]),
        ("STSong", ["STSONG.TTF"]),
        ("SimSun", ["simsun.ttc", "simsunb.ttf"]),
        ("FangSong", ["simfang.ttf"]),
    ]
    sans_candidates = [
        ("Microsoft YaHei", ["msyh.ttc", "msyh.ttf"]),
        ("Noto Sans SC", ["NotoSansSC-VF.ttf"]),
        ("Source Han Sans CN", ["SourceHanSansCN-Regular.otf"]),
        ("SimHei", ["simhei.ttf"]),
    ]

    def exists_any(filenames: list[str]) -> bool:
        return any((d / f).exists() for d in fonts_dirs if d.is_dir() for f in filenames)

    serif = "SimSun"
    for family, files in serif_candidates:
        if exists_any(files):
            serif = family
            break

    sans = "Microsoft YaHei"
    for family, files in sans_candidates:
        if exists_any(files):
            sans = family
            break

    return serif, sans


def resolve_font_profile(
    font_preset: str = "editorial",
    body_font: Optional[str] = None,
    heading_font: Optional[str] = None,
) -> FontProfile:
    """Resolve the active FontProfile, applying optional custom body/heading font overrides."""
    base = FONT_PRESETS.get(font_preset, FONT_PRESETS["editorial"])
    detected_serif, detected_sans = detect_cjk_fonts()

    # Keep editorial preset aligned with actually installed serif font if Noto Serif SC is missing
    body_stack = base.body_css_family
    calibre_serif = base.calibre_serif
    if font_preset == "editorial" and detected_serif != "Noto Serif SC":
        calibre_serif = detected_serif
        body_stack = f'"Georgia", "{detected_serif}", "SimSun", serif'

    heading_stack = base.heading_css_family
    calibre_sans = base.calibre_sans or detected_sans

    if body_font:
        clean_body = body_font.strip().strip('"').strip("'")
        body_stack = f'"{clean_body}", {body_stack}'
        calibre_serif = clean_body

    if heading_font:
        clean_head = heading_font.strip().strip('"').strip("'")
        heading_stack = f'"{clean_head}", {heading_stack}'
        calibre_sans = clean_head

    return FontProfile(
        name=base.name,
        description=base.description,
        body_css_family=body_stack,
        heading_css_family=heading_stack,
        calibre_serif=calibre_serif,
        calibre_sans=calibre_sans,
        standard_font=base.standard_font,
    )


def build_extra_css(
    preset: PdfLayoutPreset,
    font_profile: Optional[FontProfile] = None,
) -> str:
    """Build clean typography CSS injected during EPUB -> PDF conversion."""
    fp = font_profile or resolve_font_profile()
    return (
        f"body {{ font-family: {fp.body_css_family} !important; line-height: {preset.line_height}; text-align: justify; }}\n"
        f"p, li, blockquote, dd, dt, td, th {{ font-family: {fp.body_css_family} !important; }}\n"
        "p span:not(code):not(kbd):not(samp):not(tt) { font-family: inherit !important; }\n"
        "p { margin-top: 0.35em; margin-bottom: 0.45em; }\n"
        f"h1, h2, h3, h4, h1 *, h2 *, h3 *, h4 * {{ font-family: {fp.heading_css_family} !important; page-break-after: avoid; break-after: avoid; }}\n"
        'pre, code, kbd, samp, tt, pre *, code * { font-family: "Consolas", "Courier New", monospace !important; }\n'
        "img, svg { max-width: 100%; height: auto; }\n"
        "a, a:link, a:visited, a * { color: #1a5fb4 !important; text-decoration: none !important; }\n"
        "[class*='toc'], [id*='toc'] { line-height: 1.42 !important; }\n"
    )
