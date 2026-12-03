"""Tests for turning epub documents into per-chapter translation records."""
from pathlib import Path

import common
import extract
from conftest import CH01, NAV


def test_extract_chapter_records_every_translatable_block():
    records = extract.extract_chapter(CH01, chapter_index=1)

    assert [r["tag"] for r in records] == ["h1", "p", "p", "li", "td", "td"]


def test_extract_chapter_ids_are_stable_across_runs():
    first = extract.extract_chapter(CH01, chapter_index=1)
    second = extract.extract_chapter(CH01, chapter_index=1)

    assert [r["id"] for r in first] == [r["id"] for r in second]
    assert first[0]["id"] == "c001-s0001"


def test_extract_chapter_keeps_inline_tags_in_html():
    records = extract.extract_chapter(CH01, chapter_index=1)

    assert records[1]["html"] == "First <i>italic</i> paragraph."


def test_extract_chapter_moves_page_anchors_out_of_html():
    records = extract.extract_chapter(CH01, chapter_index=1)
    second_para = records[2]

    assert second_para["html"] == "Second paragraph."
    assert 'id="page_2"' in second_para["anchors"][0]


def test_extract_chapter_provides_plain_text_alongside_html():
    records = extract.extract_chapter(CH01, chapter_index=1)

    assert records[1]["text"] == "First italic paragraph."


def test_extract_nav_takes_toc_entries_only_not_the_page_list():
    entries = extract.extract_nav(NAV)

    assert [e["text"] for e in entries] == ["Chapter One", "Chapter Two"]
    assert [e["href"] for e in entries] == ["ch01.xhtml", "ch02.xhtml"]


def test_extract_writes_a_workspace(sample_epub: Path, tmp_path: Path):
    work = tmp_path / "work"

    extract.run(sample_epub, slug="sample", work_root=work)

    root = work / "sample"
    assert (root / "meta.json").is_file()
    assert (root / "source.epub").is_file()
    assert (root / "chapters" / "001.json").is_file()
    assert (root / "chapters" / "nav.json").is_file()
    assert (root / "glossary.md").is_file()
    assert (root / "progress.md").is_file()
    assert (root / "candidates.txt").is_file()


SMALLCAPS_CHAPTER = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<html xmlns="http://www.w3.org/1999/xhtml"><body>'
    '<h2 class="h2">F<span class="smallcaps">ROM THE</span> J<span class="smallcaps">OURNAL</span></h2>'
    '<p>Keep <span class="underline">this</span> one.</p>'
    "</body></html>"
)


def test_extract_flattens_decorative_smallcaps_spans():
    """Small caps is Latin typography with no Chinese equivalent.

    Keeping the tags would force the translator to chop a Chinese sentence into
    fragments just to have somewhere to put them.
    """
    records = extract.extract_chapter(SMALLCAPS_CHAPTER, chapter_index=1)

    assert records[0]["html"] == "FROM THE JOURNAL"


def test_extract_still_keeps_emphasis_spans():
    records = extract.extract_chapter(SMALLCAPS_CHAPTER, chapter_index=1)

    assert records[1]["html"] == 'Keep <span class="underline">this</span> one.'


_NCX_ONLY = """<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
<docTitle><text>The Test Book</text></docTitle>
<navMap>
<navPoint id="n1" playOrder="1"><navLabel><text>Chapter One</text></navLabel>
<content src="ch01.xhtml"/></navPoint>
<navPoint id="n2" playOrder="2"><navLabel><text>Chapter Two</text></navLabel>
<content src="ch02.xhtml#part2"/>
<navPoint id="n3" playOrder="3"><navLabel><text>A Subsection</text></navLabel>
<content src="ch02.xhtml#sub"/></navPoint></navPoint>
</navMap></ncx>"""


def test_extract_ncx_reads_nested_navpoints_and_keeps_fragments():
    entries = extract.extract_ncx(_NCX_ONLY)

    assert [e["text"] for e in entries] == ["Chapter One", "Chapter Two", "A Subsection"]
    # Two entries share a file; only the fragment tells them apart.
    assert [e["href"] for e in entries] == ["ch01.xhtml", "ch02.xhtml#part2", "ch02.xhtml#sub"]
    assert len({e["id"] for e in entries}) == 3


def test_run_leaves_extra_skipped_pages_out_of_the_workspace(sample_epub: Path, tmp_path: Path):
    import json

    root = extract.run(sample_epub, slug="sample", work_root=tmp_path, skip=frozenset({"ch02.xhtml"}))

    meta = json.loads((root / "meta.json").read_text(encoding="utf-8"))
    assert [c["src"] for c in meta["chapters"]] == ["ch01.xhtml"]
