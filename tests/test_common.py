"""Tests for block location and anchor handling."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import common

def _doc(body_inner: str):
    return common.parse_xhtml(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml"><body>'
        f"{body_inner}</body></html>"
    )


PAGE_ANCHOR = '<span aria-label="page 9" id="page_9" role="doc-pagebreak"/>'


def test_find_blocks_returns_outermost_block_only():
    root = _doc("<ul><li><p>Nested text.</p></li></ul>")

    tags = [common.local_name(el) for el in common.find_blocks(root)]

    assert tags == ["li"]


def test_find_blocks_skips_blocks_without_text():
    root = _doc('<p><img src="ornament.jpg"/></p><p>  </p><p>Real.</p>')

    blocks = list(common.find_blocks(root))

    assert len(blocks) == 1
    assert "".join(blocks[0].itertext()).strip() == "Real."


def test_find_blocks_is_in_document_order():
    root = _doc("<h1>Title</h1><p>One.</p><blockquote>Two.</blockquote>")

    tags = [common.local_name(el) for el in common.find_blocks(root)]

    assert tags == ["h1", "p", "blockquote"]


def test_strip_anchors_removes_pagebreaks_and_returns_their_markup():
    root = _doc(f"<p>Before {PAGE_ANCHOR}after.</p>")
    block = next(iter(common.find_blocks(root)))

    anchors = common.strip_anchors(block)

    assert len(anchors) == 1
    assert 'id="page_9"' in anchors[0]
    assert "doc-pagebreak" not in common.serialize(block)


def test_strip_anchors_preserves_surrounding_text():
    root = _doc(f"<p>Before {PAGE_ANCHOR}after.</p>")
    block = next(iter(common.find_blocks(root)))

    common.strip_anchors(block)

    assert "".join(block.itertext()) == "Before after."


def test_inner_html_keeps_inline_tags_but_drops_the_block_tag():
    root = _doc('<p class="indentf">a <i>b</i> c</p>')
    block = next(iter(common.find_blocks(root)))

    assert common.inner_html(block) == "a <i>b</i> c"


def test_inner_html_escapes_bare_ampersands_in_text():
    root = _doc("<p>Smith &amp; Jones went <i>away</i> &amp; stayed.</p>")
    block = common.find_blocks(root)[0]

    assert common.inner_html(block) == "Smith &amp; Jones went <i>away</i> &amp; stayed."


def test_inner_html_escapes_angle_brackets_in_text():
    root = _doc("<p>a &lt; b</p>")
    block = common.find_blocks(root)[0]

    assert common.inner_html(block) == "a &lt; b"


def test_flatten_decorative_unwraps_smallcaps_keeping_text():
    root = _doc('<h2>F<span class="smallcaps">ROM THE</span> J<span class="smallcaps">OURNAL</span></h2>')
    block = common.find_blocks(root)[0]

    assert common.flatten_decorative(block) == 2
    assert common.inner_html(block) == "FROM THE JOURNAL"


def test_flatten_decorative_keeps_meaningful_spans():
    root = _doc('<p>a <span class="underline">b</span> <span class="f1">c</span> <span class="f2">d</span></p>')
    block = common.find_blocks(root)[0]

    assert common.flatten_decorative(block) == 0
    assert common.inner_html(block) == (
        'a <span class="underline">b</span> <span class="f1">c</span> <span class="f2">d</span>'
    )


def test_flatten_decorative_keeps_unclassed_spans():
    root = _doc("<p>a <span>b</span> c</p>")
    block = common.find_blocks(root)[0]

    assert common.flatten_decorative(block) == 0


def test_flatten_decorative_preserves_nested_markup_inside_smallcaps():
    root = _doc('<p>A<span class="smallcaps">B <i>C</i> D</span>E</p>')
    block = common.find_blocks(root)[0]

    common.flatten_decorative(block)

    assert common.inner_html(block) == "AB <i>C</i> DE"
