"""Round-trip tests: workspace back into a valid epub."""
import json
import zipfile
from pathlib import Path

import build
import common


def _open(path: Path) -> zipfile.ZipFile:
    return zipfile.ZipFile(path)


def test_build_writes_an_epub(identity_workspace: Path, tmp_path: Path):
    out = build.run("sample", mode="zh", work_root=identity_workspace, out_root=tmp_path / "out")

    assert out.is_file()
    assert zipfile.is_zipfile(out)


def test_built_epub_puts_mimetype_first_and_uncompressed(identity_workspace: Path, tmp_path: Path):
    out = build.run("sample", mode="zh", work_root=identity_workspace, out_root=tmp_path / "out")

    with _open(out) as z:
        first = z.infolist()[0]
    assert first.filename == "mimetype"
    assert first.compress_type == zipfile.ZIP_STORED


def test_identity_roundtrip_preserves_paragraph_text(identity_workspace: Path, tmp_path: Path):
    out = build.run("sample", mode="zh", work_root=identity_workspace, out_root=tmp_path / "out")

    with _open(out) as z:
        page = z.read("ch01.xhtml").decode("utf-8")
    assert "First <i>italic</i> paragraph." in page
    assert "A list <b>item</b>." in page


def test_build_restores_page_anchors(identity_workspace: Path, tmp_path: Path):
    out = build.run("sample", mode="zh", work_root=identity_workspace, out_root=tmp_path / "out")

    with _open(out) as z:
        page = z.read("ch01.xhtml").decode("utf-8")
    assert 'id="page_2"' in page
    assert "Second paragraph." in page


def test_zh_mode_sets_language_and_title(identity_workspace: Path, tmp_path: Path):
    out = build.run("sample", mode="zh", work_root=identity_workspace, out_root=tmp_path / "out")

    with _open(out) as z:
        opf = z.read("content.opf").decode("utf-8")
    assert "<dc:language>zh</dc:language>" in opf
    assert "The Test Book" in opf


def test_bilingual_mode_adds_source_sibling_for_paragraphs(identity_workspace: Path, tmp_path: Path):
    out = build.run("sample", mode="bilingual", work_root=identity_workspace, out_root=tmp_path / "out")

    with _open(out) as z:
        page = z.read("ch01.xhtml").decode("utf-8")
    assert page.count('class="src"') >= 1
    assert page.count("First <i>italic</i> paragraph.") == 2


def test_bilingual_mode_nests_source_inside_list_items(identity_workspace: Path, tmp_path: Path):
    out = build.run("sample", mode="bilingual", work_root=identity_workspace, out_root=tmp_path / "out")

    with _open(out) as z:
        root = common.parse_xhtml(z.read("ch01.xhtml"))
    items = [el for el in root.iter() if common.local_name(el) == "li"]
    cells = [el for el in root.iter() if common.local_name(el) == "td"]
    assert len(items) == 1, "a sibling li would renumber the list"
    assert len(cells) == 2, "a sibling td would break the table"
    assert any(common.local_name(c) == "p" for c in items[0])


def test_bilingual_mode_injects_the_src_stylesheet(identity_workspace: Path, tmp_path: Path):
    out = build.run("sample", mode="bilingual", work_root=identity_workspace, out_root=tmp_path / "out")

    with _open(out) as z:
        css = z.read("style.css").decode("utf-8")
    assert ".src" in css


def test_untranslated_blocks_keep_their_page_anchors(identity_workspace: Path, tmp_path: Path):
    """Partial translation is the normal state; anchors must survive it.

    apply_chapter lifted anchors out of every block but only put them back on
    blocks it had a translation for, so anchors on not-yet-translated blocks
    were dropped and their nav page-list targets went dangling.
    """
    import json

    chapter = identity_workspace / "sample" / "chapters" / "001.zh.json"
    translations = json.loads(chapter.read_text(encoding="utf-8"))
    # Drop the translation for the block carrying the page anchor.
    kept = [t for t in translations if t["id"] != "c001-s0003"]
    chapter.write_text(json.dumps(kept, ensure_ascii=False), encoding="utf-8")

    out = build.run("sample", mode="zh", work_root=identity_workspace, out_root=tmp_path / "out")

    with _open(out) as z:
        page = z.read("ch01.xhtml").decode("utf-8")
    assert 'id="page_2"' in page


TWO_TITLE_OPF = b"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:title id="t1">The Lighthouse Keeper</dc:title>
<meta property="title-type" refines="#t1">main</meta>
<dc:title id="t2">A Winter Journal</dc:title>
<meta property="title-type" refines="#t2">subtitle</meta>
<dc:language>en</dc:language>
</metadata>
</package>
"""


def test_chinese_title_keeps_the_original_in_parentheses():
    titles = {"title": "守灯人", "subtitle": "冬日手记"}

    opf = build._update_opf(TWO_TITLE_OPF, "zh", titles).decode("utf-8")

    assert "守灯人 (The Lighthouse Keeper)" in opf
    assert "冬日手记" in opf
    assert "A Winter Journal" not in opf


def test_bilingual_edition_marker_follows_the_original_title():
    titles = {"title": "守灯人"}

    opf = build._update_opf(TWO_TITLE_OPF, "bilingual", titles).decode("utf-8")

    assert "守灯人 (The Lighthouse Keeper) [中英对照]" in opf


def test_subtitle_is_left_alone_when_only_a_main_title_is_given():
    """A book may have a Chinese title chosen before its subtitle."""
    opf = build._update_opf(TWO_TITLE_OPF, "zh", {"title": "守灯人"}).decode("utf-8")

    assert "A Winter Journal" in opf


def test_missing_meta_zh_leaves_the_english_title(identity_workspace: Path, tmp_path: Path):
    """Building a book whose Chinese title has not been chosen still works."""
    assert not (identity_workspace / "sample" / "meta.zh.json").exists()

    out = build.run("sample", mode="zh", work_root=identity_workspace, out_root=tmp_path / "out")

    with _open(out) as z:
        opf = z.read("content.opf").decode("utf-8")
    assert "<dc:title>The Test Book</dc:title>" in opf


def test_output_is_named_after_the_slug_by_default(identity_workspace: Path, tmp_path: Path):
    out = build.run("sample", mode="zh", work_root=identity_workspace, out_root=tmp_path / "out")

    assert out.name == "sample_zh.epub"


def test_meta_zh_can_rename_the_finished_file(identity_workspace: Path, tmp_path: Path):
    """The slug stays a short command-line handle; the file ships under a title."""
    (identity_workspace / "sample" / "meta.zh.json").write_text(
        json.dumps({"filename": "The_Test_Book"}), encoding="utf-8"
    )

    out = build.run("sample", mode="bilingual", work_root=identity_workspace, out_root=tmp_path / "out")

    assert out.name == "The_Test_Book_bilingual.epub"
    assert out.is_file()


def test_a_filename_cannot_escape_the_output_directory(identity_workspace: Path, tmp_path: Path):
    (identity_workspace / "sample" / "meta.zh.json").write_text(
        json.dumps({"filename": "../escaped"}), encoding="utf-8"
    )

    out = build.run("sample", mode="zh", work_root=identity_workspace, out_root=tmp_path / "out")

    assert out.parent == tmp_path / "out"
    assert out.name == "escaped_zh.epub"


_PAIR_DOC = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head><body>\n'
    '<p><span aria-label="page 2" id="page_2" role="doc-pagebreak"/>Original text.</p>\n'
    "<ul><li>Original <b>item</b>.</li></ul>\n"
    "</body></html>"
)

_PAIR_RECORDS = [
    {
        "id": "c001-s0001",
        "tag": "p",
        "html": "Original text.",
        "text": "Original text.",
        "anchors": ['<span aria-label="page 2" id="page_2" role="doc-pagebreak"/>'],
    },
    {
        "id": "c001-s0002",
        "tag": "li",
        "html": "Original <b>item</b>.",
        "text": "Original item.",
        "anchors": [],
    },
]

_PAIR_TRANSLATIONS = {"c001-s0001": "译文一。", "c001-s0002": "译文<b>二</b>。"}


def _pair_page() -> str:
    return build.apply_chapter(_PAIR_DOC, _PAIR_RECORDS, _PAIR_TRANSLATIONS, "bilingual").decode("utf-8")


def test_bilingual_mode_puts_the_original_before_the_translation():
    page = _pair_page()

    assert page.index("Original text.") < page.index("译文一。")
    assert page.index("Original <b>item</b>.") < page.index("译文<b>二</b>。")


def test_bilingual_mode_keeps_page_anchors_at_the_head_of_the_pair():
    page = _pair_page()

    assert page.count('id="page_2"') == 1
    assert page.index('id="page_2"') < page.index("Original text.")


def test_bilingual_mode_keeps_both_languages_inside_a_list_item():
    root = common.parse_xhtml(_pair_page())

    items = [el for el in root.iter() if common.local_name(el) == "li"]
    assert len(items) == 1, "a sibling li would renumber the list"
    paragraphs = [c for c in items[0] if common.local_name(c) == "p"]
    assert len(paragraphs) == 2
    assert paragraphs[0].get("class") == "src"
    assert paragraphs[1].get("class") is None


_NCX = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
    "<navMap>\n"
    '<navPoint id="n1"><navLabel><text>Acknowledgments</text></navLabel>'
    '<content src="back.xhtml#ack"/></navPoint>\n'
    '<navPoint id="n2"><navLabel><text>Notes</text></navLabel>'
    '<content src="back.xhtml#notes"/></navPoint>\n'
    "</navMap></ncx>"
).encode("utf-8")


def test_ncx_entries_sharing_a_file_keep_separate_titles():
    """Two navPoints in one document must not collapse onto one title."""
    entries = [
        {"id": "nav-s0001", "href": "back.xhtml#ack", "text": "Acknowledgments"},
        {"id": "nav-s0002", "href": "back.xhtml#notes", "text": "Notes"},
    ]
    titles = {"nav-s0001": "致谢", "nav-s0002": "注释"}

    out = build._translate_ncx(_NCX, entries, titles, "toc.ncx", "toc.ncx").decode("utf-8")

    assert "<text>致谢</text>" in out
    assert "<text>注释</text>" in out


def test_ncx_still_matches_nav_entries_that_dropped_their_fragment():
    entries = [{"id": "nav-s0001", "href": "back.xhtml", "text": "Acknowledgments"}]

    out = build._translate_ncx(_NCX, entries, {"nav-s0001": "致谢"}, "toc.ncx", "toc.ncx")

    assert "<text>致谢</text>" in out.decode("utf-8")


_NESTED_NCX = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
    '<navMap><navPoint id="n1"><navLabel><text>Chapter One</text></navLabel>'
    '<content src="book/xhtml/ch01.xhtml"/></navPoint></navMap></ncx>'
).encode("utf-8")


def test_ncx_matches_a_nav_document_from_another_directory():
    """The real book keeps nav.xhtml deep in the tree and toc.ncx at the root."""
    entries = [{"id": "nav-s0001", "href": "ch01.xhtml", "text": "Chapter One"}]

    out = build._translate_ncx(
        _NESTED_NCX, entries, {"nav-s0001": "第一章"}, "book/xhtml/nav.xhtml", "toc.ncx"
    ).decode("utf-8")

    assert "<text>第一章</text>" in out


def test_ncx_doctitle_follows_the_translated_book_title():
    out = build._translate_ncx(
        _NCX_WITH_TITLE, [], {}, "toc.ncx", "toc.ncx", "灯塔 (The Lighthouse)"
    ).decode("utf-8")

    assert "<text>灯塔 (The Lighthouse)</text>" in out


_NCX_WITH_TITLE = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
    "<docTitle><text>The Lighthouse</text></docTitle>\n"
    "<navMap/></ncx>"
).encode("utf-8")


def test_main_title_keeps_the_original_when_no_chinese_title_is_on_file():
    assert build.main_title("A Book", {}, "zh") == "A Book"
    assert build.main_title("A Book", {}, "bilingual") == "A Book [中英对照]"
    assert build.main_title("A Book", {"title": "一本书"}, "zh") == "一本书 (A Book)"
