"""Tests for translation quality gates."""
import json

import check


def _record(block_id, html, tag="p", anchors=None):
    return {"id": block_id, "tag": tag, "html": html, "text": html, "anchors": anchors or []}


def _kinds(issues):
    return {i.kind for i in issues}


def test_missing_translation_is_reported():
    issues = check.check_chapter([_record("c001-s0001", "Hello.")], [])

    assert "missing" in _kinds(issues)


def test_extra_translation_id_is_reported():
    issues = check.check_chapter(
        [_record("c001-s0001", "Hello.")],
        [{"id": "c001-s0001", "html": "你好。"}, {"id": "c001-s0009", "html": "多余。"}],
    )

    assert "unknown-id" in _kinds(issues)


def test_out_of_order_translation_is_reported():
    issues = check.check_chapter(
        [_record("c001-s0001", "One."), _record("c001-s0002", "Two.")],
        [{"id": "c001-s0002", "html": "二。"}, {"id": "c001-s0001", "html": "一。"}],
    )

    assert "order" in _kinds(issues)


def test_dropped_inline_tag_is_reported():
    issues = check.check_chapter(
        [_record("c001-s0001", "A <i>word</i> here.")],
        [{"id": "c001-s0001", "html": "这里有一个词。"}],
    )

    assert "inline-tags" in _kinds(issues)


def test_matching_inline_tags_pass():
    issues = check.check_chapter(
        [_record("c001-s0001", "A <i>word</i> here.")],
        [{"id": "c001-s0001", "html": "这里有一个<i>词</i>。"}],
    )

    assert _kinds(issues) == set()


def test_untranslated_english_is_reported():
    issues = check.check_chapter(
        [_record("c001-s0001", "A whole sentence left alone.")],
        [{"id": "c001-s0001", "html": "A whole sentence left alone."}],
    )

    assert "low-chinese" in _kinds(issues)


def test_truncated_translation_is_reported():
    long_english = " ".join(["word"] * 60)
    issues = check.check_chapter(
        [_record("c001-s0001", long_english)],
        [{"id": "c001-s0001", "html": "太短。"}],
    )

    assert "length" in _kinds(issues)


def test_unparseable_translation_html_is_reported():
    issues = check.check_chapter(
        [_record("c001-s0001", "Fine.")],
        [{"id": "c001-s0001", "html": "坏了 <i>没闭合"}],
    )

    assert "malformed" in _kinds(issues)


def test_translator_reintroducing_a_page_anchor_is_reported():
    issues = check.check_chapter(
        [_record("c001-s0001", "Fine.")],
        [{"id": "c001-s0001", "html": '好的<span role="doc-pagebreak" id="page_9"/>。'}],
    )

    assert "stray-anchor" in _kinds(issues)


def test_clean_chapter_reports_nothing():
    issues = check.check_chapter(
        [_record("c001-s0001", "A short sentence about a house.")],
        [{"id": "c001-s0001", "html": "一句关于房子的短句子。"}],
    )

    assert issues == []


def _touch(path, when):
    """Create a file with a fixed modification time."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x", encoding="utf-8")
    import os

    os.utime(path, (when, when))


def test_edition_older_than_a_translation_is_reported_stale(tmp_path):
    _touch(tmp_path / "work" / "s" / "chapters" / "006.zh.json", when=2000)
    _touch(tmp_path / "out" / "s_zh.epub", when=1000)

    stale = check.stale_editions("s", work_root=tmp_path / "work", out_root=tmp_path / "out")

    assert [p.name for p in stale] == ["s_zh.epub"]


def test_edition_newer_than_every_translation_is_not_stale(tmp_path):
    _touch(tmp_path / "work" / "s" / "chapters" / "006.zh.json", when=1000)
    _touch(tmp_path / "out" / "s_zh.epub", when=2000)

    assert check.stale_editions("s", work_root=tmp_path / "work", out_root=tmp_path / "out") == []


def test_only_the_stale_edition_is_reported(tmp_path):
    _touch(tmp_path / "work" / "s" / "chapters" / "006.zh.json", when=2000)
    _touch(tmp_path / "out" / "s_zh.epub", when=1000)
    _touch(tmp_path / "out" / "s_bilingual.epub", when=3000)

    stale = check.stale_editions("s", work_root=tmp_path / "work", out_root=tmp_path / "out")

    assert [p.name for p in stale] == ["s_zh.epub"]


def test_no_built_edition_is_not_reported_stale(tmp_path):
    _touch(tmp_path / "work" / "s" / "chapters" / "006.zh.json", when=2000)

    assert check.stale_editions("s", work_root=tmp_path / "work", out_root=tmp_path / "out") == []


def test_no_translations_means_nothing_is_stale(tmp_path):
    _touch(tmp_path / "out" / "s_zh.epub", when=1000)

    assert check.stale_editions("s", work_root=tmp_path / "work", out_root=tmp_path / "out") == []


def test_stale_hint_names_the_mode_not_a_slice_of_the_filename():
    """The output name comes from meta.zh.json, so it need not start with the slug."""
    from pathlib import Path

    assert check._mode_of(Path("out/The_Lighthouse_bilingual.epub")) == "bilingual"
    assert check._mode_of(Path("out/The_Lighthouse_zh.epub")) == "zh"
    assert check._mode_of(Path("out/sample_zh.epub")) == "zh"


def _nav(entry_id, text):
    return {"id": entry_id, "href": "ch01.xhtml", "text": text}


def _write_workspace(root, nav, nav_zh):
    chapters = root / "work" / "s" / "chapters"
    chapters.mkdir(parents=True)
    (chapters / "nav.json").write_text(json.dumps(nav), encoding="utf-8")
    (chapters / "nav.zh.json").write_text(json.dumps(nav_zh, ensure_ascii=False), encoding="utf-8")


def test_clean_nav_reports_nothing():
    issues = check.check_nav([_nav("nav-s0001", "Chapter One")], [{"id": "nav-s0001", "text": "第一章"}])

    assert issues == []


def test_missing_nav_entry_is_reported():
    issues = check.check_nav([_nav("nav-s0001", "One"), _nav("nav-s0002", "Two")], [{"id": "nav-s0001", "text": "一"}])

    assert "missing" in _kinds(issues)


def test_out_of_order_nav_is_reported():
    issues = check.check_nav(
        [_nav("nav-s0001", "One"), _nav("nav-s0002", "Two")],
        [{"id": "nav-s0002", "text": "二"}, {"id": "nav-s0001", "text": "一"}],
    )

    assert "order" in _kinds(issues)


def test_empty_nav_title_is_reported():
    issues = check.check_nav([_nav("nav-s0001", "One")], [{"id": "nav-s0001", "text": "  "}])

    assert "empty" in _kinds(issues)


def test_markup_in_nav_title_is_reported():
    """Nav titles are written into the TOC as plain text, so tags would show up literally."""
    issues = check.check_nav([_nav("nav-s0001", "One")], [{"id": "nav-s0001", "text": "<i>第一章</i>"}])

    assert "markup" in _kinds(issues)


def test_untranslated_nav_title_is_reported():
    issues = check.check_nav([_nav("nav-s0001", "Acknowledgments")], [{"id": "nav-s0001", "text": "Acknowledgments"}])

    assert "low-chinese" in _kinds(issues)


def test_run_checks_nav_by_name(tmp_path):
    _write_workspace(tmp_path, [_nav("nav-s0001", "Contents")], [{"id": "nav-s0001", "text": "目录"}])

    issues = check.run("s", "nav", work_root=tmp_path / "work", out_root=tmp_path / "out")

    assert issues == []


def test_run_without_chapter_includes_nav(tmp_path):
    _write_workspace(tmp_path, [_nav("nav-s0001", "Contents")], [{"id": "nav-s0001", "text": "Contents"}])

    issues = check.run("s", work_root=tmp_path / "work", out_root=tmp_path / "out")

    assert "low-chinese" in _kinds(issues)
