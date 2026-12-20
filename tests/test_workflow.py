"""Unit tests for ebook_workflow inspector and verifier."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pymupdf

from ebook_workflow.inspector import inspect_epub, inspect_pdf, parse_zlibrary_filename
from ebook_workflow.postprocess import (
    _clean_inline_toc_xhtml,
    _clean_nav_xhtml,
    annotate_pdf_inline_toc_pages,
    clean_epub_postprocess,
    prepare_epub_for_pdf,
    rebuild_pdf_cover_page,
    strip_ereader_notices_from_epub,
)
from ebook_workflow.verifier import verify_conversion


def _create_sample_epub(path: Path) -> Path:
    container_xml = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>"""

    content_opf = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>测试电子书：红与黑</dc:title>
    <dc:creator>司汤达</dc:creator>
    <dc:language>zh-CN</dc:language>
    <dc:subject>法国文学</dc:subject>
    <dc:subject>经典名著</dc:subject>
  </metadata>
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch2" href="ch2.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine>
    <itemref idref="ch1"/>
    <itemref idref="ch2"/>
  </spine>
</package>"""

    nav_xhtml = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<body>
  <nav epub:type="toc">
    <ol>
      <li><a href="ch1.xhtml">第一章 小城</a></li>
      <li><a href="ch2.xhtml">第二章 市长</a></li>
    </ol>
  </nav>
</body>
</html>"""

    ch1 = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
<body>
  <h1 id="top">第一章 小城</h1>
  <p>维里埃尔小城可以算是弗朗什-孔泰最漂亮的城市之一。参见<a href="ch2.xhtml#sec2">第二章</a>和<a href="https://example.com">外部链接</a>。</p>
</body>
</html>"""

    ch2 = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
<body>
  <h1 id="sec2">第二章 市长</h1>
  <p>返回<a href="ch1.xhtml#top">第一章</a>继续阅读。</p>
</body>
</html>"""

    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", container_xml)
        zf.writestr("OEBPS/content.opf", content_opf)
        zf.writestr("OEBPS/nav.xhtml", nav_xhtml)
        zf.writestr("OEBPS/ch1.xhtml", ch1)
        zf.writestr("OEBPS/ch2.xhtml", ch2)
    return path


def _create_sample_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((72, 72), "Chapter 1: Introduction\nThis is selectable text for testing ebook workflow.")
    p2 = doc.new_page()
    p2.insert_text((72, 72), "Chapter 2: Details\nMore selectable text with internal and external links.")
    doc[0].insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(72, 90, 200, 110), "page": 1})
    doc[0].insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 120, 200, 140), "uri": "https://example.com"})
    doc.set_toc([[1, "Chapter 1: Introduction", 1], [1, "Chapter 2: Details", 2]])
    doc.set_metadata({
        "title": "Sample Test Book",
        "author": "Test Author",
        "keywords": "文学, 经典",
        "subject": "文学, 经典",
    })
    doc.save(str(path))
    doc.close()
    return path


def test_parse_zlibrary_filename():
    title, authors = parse_zlibrary_filename(Path("(NEW)红与黑 (司汤达) (Z-Library).epub"))
    assert title == "红与黑"
    assert authors == ["司汤达"]


def test_font_profile_and_extra_css():
    from ebook_workflow.config import PDF_PRESETS, build_extra_css, resolve_font_profile

    fp = resolve_font_profile("kaiti", body_font="FangSong")
    assert "FangSong" in fp.body_css_family
    assert fp.calibre_serif == "FangSong"
    css = build_extra_css(PDF_PRESETS["tablet"], fp)
    assert "FangSong" in css
    assert "Microsoft YaHei" in css
    assert "!important" in css


def test_cover_designer_helpers():
    from ebook_workflow.cover_designer import (
        COVER_MOTIFS,
        TITLE_LAYOUTS,
        WAVE_PALETTES,
        _build_wave_cover_html,
        _clean_book_title_and_subtitle,
        _pick_motif,
        _pick_palette,
        _pick_title_layout,
        _resolve_native_top_left,
        _split_vertical_cjk_columns,
        classify_book_palette,
        format_japanese_bracket_author,
    )

    t, sub = _clean_book_title_and_subtitle("(NEW)反抗的忧郁 = Az Ellenállás Melankóliája (Z-Library)")
    assert t == "反抗的忧郁"
    assert sub == "Az Ellenállás Melankóliája"

    cols = _split_vertical_cjk_columns("仿生人会梦见电子羊吗？")
    assert "".join(cols) == "仿生人会梦见电子羊吗？"
    assert len(cols) == 3
    assert cols[-1] != "？"
    assert _split_vertical_cjk_columns("红与黑") == ["红与黑"]
    assert _split_vertical_cjk_columns("个人的体验") == ["个人的体验"]
    assert _split_vertical_cjk_columns("伯罗奔尼撒战争史") == ["伯罗奔尼撒", "战争史"]

    assert format_japanese_bracket_author(["【美】菲利普·迪克"]) == "「美」菲利普·迪克"
    assert format_japanese_bracket_author(["（美国）菲利普·迪克"]) == "「美」菲利普·迪克"
    assert format_japanese_bracket_author(["(法) 司汤达"]) == "「法」司汤达"
    assert format_japanese_bracket_author(["（白俄）阿列克谢耶维奇"]) == "「白俄」阿列克谢耶维奇"

    na, ns = _resolve_native_top_left("个人的体验", "", ["（日）大江健三郎"], {})
    assert na == "大江 健三郎"
    assert ns == "個人的な体験"
    na2, ns2 = _resolve_native_top_left("二手时间", "", ["（白俄）阿列克谢耶维奇"], {})
    assert na2 == "Светлана Алексиевич"
    assert ns2 == "Время секонд хэнд"
    na3, ns3 = _resolve_native_top_left("反抗的忧郁", "", ["[匈] 拉斯洛"], {})
    assert na3 == "Krasznahorkai László"
    assert ns3 == "Az ellenállás melankóliája"

    assert "constructivist" in COVER_MOTIFS
    assert "mondrian" in COVER_MOTIFS
    assert _pick_motif("any", "auto") == "mondrian"
    assert _pick_motif("any", "constructivist") == "constructivist"
    assert _pick_motif("any", "mondrian") == "mondrian"
    mondrian_html = _build_wave_cover_html(
        "仿生人会梦见电子羊吗？", "", ["【美】菲利普·迪克"],
        publisher="", tags=[], palette=_pick_palette("仿生人会梦见电子羊吗？", "monet"),
        motif="mondrian", title_layout="vertical-classic",
    )
    assert "#9b7a93" in mondrian_html and "#a6a0cf" in mondrian_html
    assert set(TITLE_LAYOUTS) >= {"vertical-classic", "vertical-left", "editorial-top", "center-plaque", "foreign-split"}

    # Real-world batch title/author/native cleaning regressions
    t_west, _ = _clean_book_title_and_subtitle("西线无战事（《悉达多》等诺贝尔文学奖得主推荐，百余年长销不衰的反战经典）(果麦经典)")
    assert t_west == "西线无战事"
    t_body, sub_body = _clean_book_title_and_subtitle(
        "身体从未忘记：心理创伤疗愈中的大脑、心智和身体 = The_Body_Keeps_the_Score_Brain,_Mind,_and_Body_in_the_Healing_of_Trauma"
    )
    assert t_body == "身体从未忘记"
    assert "Body Keeps the Score" in sub_body or "Body_Keeps_the_Score" in sub_body
    assert format_japanese_bracket_author(["[德] 埃里希·玛丽亚·雷马克著"]) == "「德」埃里希·玛丽亚·雷马克"
    assert format_japanese_bracket_author(["欧文·D·亚隆"]) == "「美」欧文·D·亚隆"
    assert format_japanese_bracket_author(["弗雷德里克·巴克曼"]) == "「瑞典」弗雷德里克·巴克曼"
    assert format_japanese_bracket_author(["三秋缒"]) == "「日」三秋缒"
    na_hw, ns_hw = _resolve_native_top_left("高窗", "", ["菲利普·拉金"], {})
    assert na_hw == "Philip Larkin"
    assert ns_hw == "High Windows"
    assert _pick_title_layout("The Little Prince", "auto") in {"foreign-split", "editorial-top", "center-plaque"}
    assert _pick_title_layout("人月神话", "auto") == "vertical-classic"

    # Publisher must not appear in generated cover HTML, and Japanese brackets must appear
    html_out = _build_wave_cover_html(
        "仿生人会梦见电子羊吗？", "", ["【美】菲利普·迪克"],
        publisher="译林出版社", tags=[], palette=_pick_palette("仿生人会梦见电子羊吗？", "vermilion"),
        motif="wave", title_layout="vertical-classic",
    )
    assert "译林出版社" not in html_out
    assert '「美」菲利普<span class="v-dot">・</span>迪克' in html_out
    assert "Do Androids Dream of Electric Sheep?" in html_out
    assert '<div class="top-rule"></div>' in html_out

    assert {"cyan_lake", "cerulean", "vermeer", "monet", "morandi_rose", "morandi_taupe"} <= set(WAVE_PALETTES)
    assert classify_book_palette("人月神话")[1] == "cobalt"
    assert classify_book_palette("仿生人会梦见电子羊吗？")[1] == "monet"
    assert classify_book_palette("NEUROSCIENCE. EXPLORING THE BRAIN")[1] == "cyan_lake"
    assert classify_book_palette("二手时间")[1] == "morandi_taupe"
    assert classify_book_palette("The Little Prince")[1] == "amber"
    assert classify_book_palette("个人的体验")[1] == "cerulean"
    assert classify_book_palette("红与黑")[1] == "vermilion"
    assert classify_book_palette("反抗的忧郁")[1] == "vermeer"
    assert classify_book_palette("张爱玲合集")[1] == "morandi_rose"


def test_inspect_epub_and_pdf(tmp_path: Path):
    epub_path = _create_sample_epub(tmp_path / "book.epub")
    epub_info = inspect_epub(epub_path)
    assert epub_info.title == "测试电子书：红与黑"
    assert epub_info.authors == ["司汤达"]
    assert "法国文学" in epub_info.tags
    assert epub_info.toc_count == 2
    assert epub_info.internal_link_count == 2
    assert epub_info.external_link_count == 1
    assert epub_info.selectable_text_chars > 20

    pdf_path = _create_sample_pdf(tmp_path / "book.pdf")
    pdf_info = inspect_pdf(pdf_path)
    assert pdf_info.title == "Sample Test Book"
    assert pdf_info.toc_count == 2
    assert pdf_info.internal_link_count == 1
    assert pdf_info.external_link_count == 1
    assert pdf_info.pdf_type == "text"
    assert "文学" in pdf_info.tags

    report = verify_conversion(pdf_path, source_path=epub_path)
    assert report.text_selectable_ok is True
    assert report.toc_preserved_ok is True
    assert report.links_preserved_ok is True


def test_postprocess_nav_and_inline_toc_and_pdf_cover(tmp_path: Path):
    import io
    from PIL import Image

    dirty_nav = (
        b'<?xml version="1.0" encoding="utf-8"?>'
        b'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><body>'
        b'<nav epub:type="toc"><ol>'
        b'<li><a href="c1.html">Table of Contents</a></li>'
        b'<li><a href="c2.html">\xe2\x80\x8b</a></li>'
        b'<li><a href="c2.html">  Chapter 1  </a></li>'
        b'</ol></nav></body></html>'
    )
    cleaned_nav, removed, nav_tree = _clean_nav_xhtml(dirty_nav, toc_page_href="toc_page.html")
    assert removed == 1
    assert b"\xe2\x80\x8b" not in cleaned_nav
    assert b">Chapter 1<" in cleaned_nav
    assert b'href="toc_page.html"' in cleaned_nav
    assert len(nav_tree) == 2

    dirty_toc = (
        b'<?xml version="1.0" encoding="utf-8"?>'
        b'<html xmlns="http://www.w3.org/1999/xhtml"><body>'
        b'<h2>Table of Contents</h2>'
        b'<p class="calibre1"><a href="c1.html#p1"><b>The Little Prince............1</b></a></p>'
        b'<p class="calibre9"><a href="c2.html#p2"><b> Chapter 1 ..................2</b></a></p>'
        b'</body></html>'
    )
    cleaned_toc, fixed = _clean_inline_toc_xhtml(dirty_toc)
    assert fixed == 2
    assert b"............" not in cleaned_toc
    assert b'class="ebook-toc-item"' in cleaned_toc
    assert b">The Little Prince<" in cleaned_toc
    assert b">Chapter 1<" in cleaned_toc
    assert b">1<" in cleaned_toc
    assert b">2<" in cleaned_toc

    # Test clean_epub_postprocess generates toc.ncx and spine toc="ncx"
    epub_path = _create_sample_epub(tmp_path / "ncx_test.epub")
    stats = clean_epub_postprocess(epub_path)
    assert stats["ncx_generated"] == 1
    with zipfile.ZipFile(epub_path) as zf:
        assert "OEBPS/toc.ncx" in zf.namelist()
        assert b'toc="ncx"' in zf.read("OEBPS/content.opf")
        assert b"navPoint-1" in zf.read("OEBPS/toc.ncx")

    # Test strip_ereader_notices_from_epub removes publisher e-reader disclaimer + preceding pagebreak
    notice_src = tmp_path / "with_notice.epub"
    with zipfile.ZipFile(notice_src, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr(
            "title.xhtml",
            '<html xmlns="http://www.w3.org/1999/xhtml"><body>'
            '<p>Title Page</p><p class="pagebreak"/>'
            '<p class="noindent">Adjusting type size may change line breaks. Landscape mode may help to preserve line breaks.</p>'
            '</body></html>',
        )
    notice_staged = tmp_path / "cleaned_notice.epub"
    removed_notices = strip_ereader_notices_from_epub(notice_src, notice_staged)
    assert removed_notices == 1
    with zipfile.ZipFile(notice_staged) as zf:
        cleaned_title = zf.read("title.xhtml")
        assert b"Adjusting type size" not in cleaned_title
        assert b"pagebreak" not in cleaned_title
        assert b"Title Page" in cleaned_title

    # Test annotate_pdf_inline_toc_pages adds target page numbers to inline TOC PDF page
    toc_pdf = tmp_path / "toc_annot.pdf"
    tdoc = pymupdf.open()
    tdoc.new_page(width=500, height=700)
    for idx in range(5):
        tp = tdoc.new_page(width=500, height=700)
        tp.insert_text((72, 72), f"Chapter {idx+1}")
    tp0 = tdoc[0]
    tp0.insert_text((200, 60), "Table of Contents", fontsize=16)
    for idx in range(5):
        y0 = 100 + idx * 24
        tp0.insert_text((50, y0 + 12), f"Chapter {idx+1}", fontsize=11)
        tp0.insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(50, y0, 140, y0 + 16), "page": idx + 1})
    tdoc.save(str(toc_pdf))
    tdoc.close()
    cnt = annotate_pdf_inline_toc_pages(toc_pdf)
    assert cnt == 5
    tdoc2 = pymupdf.open(str(toc_pdf))
    p0_txt = tdoc2[0].get_text("text")
    assert "2" in p0_txt and "6" in p0_txt
    tdoc2.close()

    # Test prepare_epub_for_pdf relocates end-of-book TOC to front right after cover
    back_toc_epub = tmp_path / "back_toc.epub"
    with zipfile.ZipFile(back_toc_epub, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        zf.writestr(
            "content.opf",
            '<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/opf" version="2.0">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>测试书籍</dc:title><dc:language>zh</dc:language></metadata>'
            '<manifest>'
            '<item id="cov" href="titlepage.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="c2" href="c2.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="c3" href="c3.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="c4" href="c4.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="c5" href="c5.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="tocp" href="toc_end.xhtml" media-type="application/xhtml+xml"/>'
            '</manifest>'
            '<spine><itemref idref="cov"/><itemref idref="c1"/><itemref idref="c2"/><itemref idref="c3"/><itemref idref="c4"/><itemref idref="c5"/><itemref idref="tocp"/></spine></package>',
        )
        zf.writestr("titlepage.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml"><body>Cover</body></html>')
        for i in range(1, 6):
            zf.writestr(f"c{i}.xhtml", f'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>Chapter {i} content</p></body></html>')
        zf.writestr(
            "toc_end.xhtml",
            '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>Table of Contents</p>'
            '<p><a href="c1.xhtml">第一章</a></p><p><a href="c2.xhtml">第二章</a></p>'
            '<p><a href="c3.xhtml">第三章</a></p><p><a href="c4.xhtml">第四章</a></p></body></html>',
        )
    relocated_epub = tmp_path / "relocated.epub"
    prep = prepare_epub_for_pdf(back_toc_epub, relocated_epub)
    assert prep["toc_relocated"] == 1
    with zipfile.ZipFile(relocated_epub) as zf:
        from lxml import etree as _et
        opf = _et.fromstring(zf.read("content.opf"))
        spine_ids = [el.get("idref") for el in opf.xpath("//*[local-name()='spine']/*[local-name()='itemref']")]
        assert spine_ids[:3] == ["cov", "tocp", "c1"]
        assert ">目录<".encode("utf-8") in zf.read("toc_end.xhtml")

    # Test adaptive PDF cover rebuild preserves TOC and sets exact cover aspect ratio
    buf = io.BytesIO()
    Image.new("RGB", (600, 800), color=(40, 80, 120)).save(buf, format="JPEG")
    cover_bytes = buf.getvalue()

    pdf_path = tmp_path / "cover_test.pdf"
    doc = pymupdf.open()
    p0 = doc.new_page(width=500, height=700)
    p0.insert_image(pymupdf.Rect(0, 20, 500, 680), stream=cover_bytes)
    p1 = doc.new_page(width=500, height=700)
    p1.insert_text((72, 72), "Body page 1")
    doc.set_toc([[1, "Body", 2]])
    doc.save(str(pdf_path))
    doc.close()

    rebuilt = rebuild_pdf_cover_page(pdf_path, cover_bytes, cover_mode="adaptive")
    assert rebuilt is True
    doc2 = pymupdf.open(str(pdf_path))
    assert abs(doc2[0].rect.width - 500.0) < 0.1
    assert abs(doc2[0].rect.height - (500.0 * 800 / 600)) < 0.5
    assert len(doc2.get_toc()) == 1
    doc2.close()

    # Test publication/copyright stripping + Little-Prince-style front TOC normalization
    pub_epub = tmp_path / "with_pub.epub"
    with zipfile.ZipFile(pub_epub, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        zf.writestr(
            "content.opf",
            '<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/opf" version="2.0">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:title>小王子</dc:title><dc:creator>圣埃克苏佩里</dc:creator>'
            '<dc:publisher>某某出版社</dc:publisher><dc:language>zh</dc:language></metadata>'
            '<manifest>'
            '<item id="cov" href="titlepage.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="cop" href="copyright.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="tocp" href="toc.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="c2" href="c2.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="c3" href="c3.xhtml" media-type="application/xhtml+xml"/>'
            '</manifest>'
            '<spine><itemref idref="cov"/><itemref idref="cop"/><itemref idref="tocp"/><itemref idref="c1"/><itemref idref="c2"/><itemref idref="c3"/></spine></package>',
        )
        zf.writestr(
            "titlepage.xhtml",
            '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>小王子</p><p>某某出版社</p></body></html>',
        )
        zf.writestr(
            "copyright.xhtml",
            '<html xmlns="http://www.w3.org/1999/xhtml"><body>'
            '<p>图书在版编目（CIP）数据</p><p>ISBN 978-7-0000-0000-0</p><p>责任编辑：张三 版权所有 侵权必究</p>'
            '</body></html>',
        )
        zf.writestr(
            "toc.xhtml",
            '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>目录</p>'
            '<p><a href="c1.xhtml">第一章</a></p><p><a href="c2.xhtml">第二章</a></p>'
            '<p><a href="c3.xhtml">第三章</a></p><p><a href="c1.xhtml#s2">第一节</a></p></body></html>',
        )
        for i in range(1, 4):
            zf.writestr(f"c{i}.xhtml", f'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>正文内容 {i}</p></body></html>')

    cleaned_pub_epub = tmp_path / "cleaned_pub.epub"
    pstats = prepare_epub_for_pdf(pub_epub, cleaned_pub_epub)
    assert pstats["pub_removed"] >= 2
    assert pstats["toc_normalized"] == 1
    with zipfile.ZipFile(cleaned_pub_epub) as zf:
        from lxml import etree as _et
        opf_b = zf.read("content.opf")
        assert b"publisher" not in opf_b.lower()
        opf = _et.fromstring(opf_b)
        spine_ids = [el.get("idref") for el in opf.xpath("//*[local-name()='spine']/*[local-name()='itemref']")]
        assert spine_ids == ["cov", "tocp", "c1", "c2", "c3"]
        assert "某某出版社".encode("utf-8") not in zf.read("titlepage.xhtml")
        toc_b = zf.read("toc.xhtml")
        assert ">目录<".encode("utf-8") in toc_b
        assert b"text-align: left" in toc_b
        assert b"border-bottom: 1.5pt solid #111827" in toc_b
        assert b"uf-toc-bookmeta" not in toc_b

    # Test expanded copyright/brand/production-credit/landmarks stripping + blank PDF page removal + auto-rename
    from ebook_workflow.postprocess import _is_frontmatter_titlepage_plate, _is_landmarks_nav_page, _is_publication_info_page, strip_blank_pdf_pages
    from ebook_workflow.cover_designer import format_clean_book_filename

    assert _is_frontmatter_titlepage_plate(
        '<html><body><h1 hidden="hidden">扉页</h1><div><img alt="titlepage" src="../images/00001.jpeg"/></div></body></html>'.encode("utf-8"),
        "text/part0002.html",
    )
    assert _is_frontmatter_titlepage_plate(
        '<html><body><div><img alt="" src="../Images/image00504.jpeg"/></div></body></html>'.encode("utf-8"),
        "OEBPS/Text/part0002.xhtml",
    )

    assert _is_publication_info_page(
        '<html><body><h2>版权信息</h2><p>人鼠之间</p><p>作者：（美）约翰·斯坦贝克</p><p>品牌方：九久读书人</p></body></html>'.encode("utf-8"),
        "OEBPS/Text/part0000.xhtml",
    )
    assert _is_publication_info_page(
        '<html><body><p>果麦文化 出品</p></body></html>'.encode("utf-8"),
        "text/part0004.html",
    )
    assert _is_publication_info_page(
        '<html><body><p>产品经理 | 殷梦奇</p><p>装帧设计 | 付禹霖</p><p>监制 | 马伯贤</p><p>出品人 | 吴畏</p></body></html>'.encode("utf-8"),
        "text/part0019.html",
    )
    assert _is_landmarks_nav_page(
        '<html><body><nav id="landmarks" type="landmarks"><h1>Landmarks</h1><a href="toc.html">Table of Contents</a></nav></body></html>'.encode("utf-8")
    )
    from ebook_workflow.postprocess import _detect_inline_toc_candidate
    sigil_toc = (
        '<html><body><div class="sgc-toc-title">目录</div>'
        '<div><a href="c1.xhtml">人鼠之间</a></div>'
        '<div><a href="c2.xhtml">附录</a></div>'
        '<div><a href="c2.xhtml#a1">授奖词</a></div>'
        '<div><a href="c2.xhtml#a2">演说</a></div>'
        '<div><a href="c2.xhtml#a3">年表</a></div></body></html>'
    ).encode("utf-8")
    is_sigil_toc, sigil_hd, sigil_items = _detect_inline_toc_candidate(
        sigil_toc, "OEBPS/Text/part0001.xhtml", {"OEBPS/Text/c1.xhtml", "OEBPS/Text/c2.xhtml"},
        {"OEBPS/Text/part0001.xhtml", "OEBPS/Text/c1.xhtml", "OEBPS/Text/c2.xhtml"},
    )
    assert is_sigil_toc and sigil_hd == "目录" and len(sigil_items) == 5

    # Regression tests for WeChat spam, fan-sub credits, NCX XML comments, ' = ' filename subtitle & Ove split
    assert _is_publication_info_page(
        '<html><body><p>如果你不知道读什么书，就关注这个微信号。</p><p>公众号名称：幸福的味道</p></body></html>'.encode("utf-8"),
        "text/part0150.html",
    )
    assert _is_publication_info_page(
        '<html><body><p>制作信息</p><p>作者：三秋缒</p><p>图源：linpop</p><p>轻之国度</p></body></html>'.encode("utf-8"),
        "OEBPS/Text/message.xhtml",
    )
    assert _is_publication_info_page(
        '<html><body><p>※制作者※</p><p>Ludwika、</p></body></html>'.encode("utf-8"),
        "OEBPS/Text/logo.xhtml",
    )
    from ebook_workflow.inspector import _parse_ncx_toc
    ncx_zip = tmp_path / "ncx_comment.epub"
    with zipfile.ZipFile(ncx_zip, "w") as zf:
        zf.writestr(
            "toc.ncx",
            '<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/">'
            '<navMap><!-- comment --><navPoint id="n1"><navLabel><text>Ch1</text></navLabel>'
            '<content src="c1.xhtml"/><!-- nested comment --></navPoint></navMap></ncx>',
        )
    with zipfile.ZipFile(ncx_zip, "r") as zf:
        assert _parse_ncx_toc(zf, "toc.ncx") == [(1, "Ch1")]

    from ebook_workflow.cover_designer import _clean_book_title_and_subtitle, _split_vertical_cjk_columns
    tm, subm = _clean_book_title_and_subtitle(
        "仁慈的关系（神秘的欧洲反乌托邦艺术家）",
        source_path=Path("仁慈的关系 = Kegyelmi Viszonyok ( etc.) (Z-Library).epub"),
    )
    assert tm == "仁慈的关系" and subm == "Kegyelmi Viszonyok"
    assert _split_vertical_cjk_columns("一个叫欧维的男人决定去死") == ["一个叫", "欧维的男人", "决定去死"]
    assert _split_vertical_cjk_columns("我身上有个不可战胜的夏天") == ["我身上有个", "不可战胜的", "夏天"]

    # Batch 4 regressions: website domain spam in author/title + QR/site ad tail pages
    assert format_clean_book_filename("春天与阿修罗", ["【日】宫泽贤治", "ePUBw.COM"], ext="pdf") == "春天与阿修罗 宫泽贤治.pdf"
    assert format_clean_book_filename("浪漫主义的根源(elib.cc)", ["[英国]以赛亚·伯林 elib.cc"], ext="pdf") == "浪漫主义的根源 以赛亚·伯林.pdf"
    assert format_clean_book_filename(
        "Unknown", ["Unknown"],
        source_path=Path("美国反对美国_（America_against_America）_(王沪宁)_(Z-Library).epub"),
        ext="pdf",
    ) == "美国反对美国 王沪宁.pdf"
    assert _is_publication_info_page(
        '<html><body><p>读累了记得休息一会哦~</p><p>网站：https://elib.cc</p><p>百万电子书免费下载</p></body></html>'.encode("utf-8"),
        "text/part0099.html",
    )
    assert _is_publication_info_page(
        '<html><body><p>扫一扫</p><p>测测在经典文学的平行时空里，你是哪一个角色？</p></body></html>'.encode("utf-8"),
        "text/part0098.html",
    )

    assert format_clean_book_filename(
        "西线无战事（《悉达多》译者姜乙2021新译作）(果麦经典)",
        ["[德] 埃里希·玛丽亚·雷马克著"],
        ext="pdf",
    ) == "西线无战事 埃里希·玛丽亚·雷马克.pdf"
    assert format_clean_book_filename(
        "身体从未忘记：心理创伤疗愈中的大脑、心智和身体",
        ["【美】巴塞尔·范德考克"],
        ext="pdf",
    ) == "身体从未忘记 巴塞尔·范德考克.pdf"
    assert format_clean_book_filename(
        "设计中的设计",
        ["[日] 原研哉"],
        ext="pdf",
    ) == "设计中的设计 原研哉.pdf"

    blank_pdf = tmp_path / "blank_test.pdf"
    bdoc = pymupdf.open()
    bdoc.new_page(width=400, height=600)  # Page 0 cover placeholder
    b1 = bdoc.new_page(width=400, height=600)  # Blank page with bare running page number
    b1.insert_text((200, 580), "1")
    b2 = bdoc.new_page(width=400, height=600)  # Real body page
    b2.insert_text((40, 60), "Chapter 1 Real Content")
    bdoc.set_toc([[1, "Chapter 1", 3]])
    bdoc.save(str(blank_pdf))
    bdoc.close()
    assert strip_blank_pdf_pages(blank_pdf) == 1
    bdoc2 = pymupdf.open(str(blank_pdf))
    assert len(bdoc2) == 2
    assert bdoc2.get_toc()[0][2] == 2
    bdoc2.close()
