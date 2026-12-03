"""Tests for reading the epub package: OPF discovery, spine order, metadata."""
from pathlib import Path

import common


def test_load_epub_finds_opf_via_container(sample_epub: Path):
    book = common.load_epub(sample_epub)

    assert book.opf_path == "content.opf"


def test_load_epub_reads_metadata(sample_epub: Path):
    book = common.load_epub(sample_epub)

    assert book.title == "The Test Book"
    assert book.creator == "A Writer"
    assert book.language == "en"


def test_load_epub_resolves_spine_to_hrefs_in_order(sample_epub: Path):
    book = common.load_epub(sample_epub)

    assert book.spine == ["cover.xhtml", "ch01.xhtml", "ch02.xhtml"]


def test_load_epub_locates_nav_and_ncx(sample_epub: Path):
    book = common.load_epub(sample_epub)

    assert book.nav_path == "nav.xhtml"
    assert book.ncx_path == "toc.ncx"


def test_load_epub_keeps_every_file_verbatim(sample_epub: Path):
    book = common.load_epub(sample_epub)

    assert book.files["style.css"] == b"body { margin: 1em; }\n"
    assert "ch01.xhtml" in book.files
