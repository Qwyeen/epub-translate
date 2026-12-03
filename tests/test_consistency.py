"""Tests for whole-book terminology consistency checks."""
import consistency

GLOSSARY = """# 术语表

格式:`English | 中文 | 备注`

## 人名

| English | 中文 | 备注 |
|---|---|---|
| Horvath | 霍瓦特 | |
| Jacek Horvath | 雅采克·霍瓦特 | 正式场合用全名 |
| Gemma | 杰玛 | |
"""


def _record(block_id, text):
    return {"id": block_id, "tag": "p", "html": text, "text": text, "anchors": []}


def _kinds(findings):
    return {f.kind for f in findings}


def test_parse_glossary_reads_table_rows():
    terms = consistency.parse_glossary(GLOSSARY)

    assert [(t.english, t.chinese) for t in terms] == [
        ("Horvath", "霍瓦特"),
        ("Jacek Horvath", "雅采克·霍瓦特"),
        ("Gemma", "杰玛"),
    ]


def test_parse_glossary_skips_headers_and_prose():
    terms = consistency.parse_glossary(GLOSSARY)

    assert all(t.english not in ("English", "---") for t in terms)


def test_missing_chinese_rendering_is_reported_as_drift():
    terms = consistency.parse_glossary(GLOSSARY)
    findings = consistency.check_terms(
        [_record("c1-s1", "Horvath said nothing.")],
        {"c1-s1": "荷瓦斯什么也没说。"},
        terms,
    )

    assert "drift" in _kinds(findings)
    assert findings[0].term == "Horvath"


def test_correct_rendering_passes():
    terms = consistency.parse_glossary(GLOSSARY)
    findings = consistency.check_terms(
        [_record("c1-s1", "Horvath said nothing.")],
        {"c1-s1": "霍瓦特什么也没说。"},
        terms,
    )

    assert findings == []


def test_full_name_satisfies_the_short_form_too():
    """'雅采克·霍瓦特' contains '霍瓦特', so the short entry must not fire."""
    terms = consistency.parse_glossary(GLOSSARY)
    findings = consistency.check_terms(
        [_record("c1-s1", "Jacek Horvath arrived.")],
        {"c1-s1": "雅采克·霍瓦特到了。"},
        terms,
    )

    assert findings == []


def test_latin_name_left_in_the_translation_is_reported():
    terms = consistency.parse_glossary(GLOSSARY)
    findings = consistency.check_terms(
        [_record("c1-s1", "Horvath said nothing.")],
        {"c1-s1": "Horvath 什么也没说。"},
        terms,
    )

    assert "untranslated" in _kinds(findings)


def test_term_inside_a_longer_word_does_not_match():
    terms = consistency.parse_glossary(GLOSSARY)
    findings = consistency.check_terms(
        [_record("c1-s1", "The Gemmalogist arrived.")],
        {"c1-s1": "那位宝石学家到了。"},
        terms,
    )

    assert findings == []


def test_sentence_initial_capitals_are_not_treated_as_names():
    counts = consistency.unregistered_names(
        [_record("c1-s1", "She waited. But nothing came. There was silence.")],
        terms=[],
        threshold=1,
    )

    assert counts == []


def test_midsentence_capitals_above_threshold_are_reported():
    records = [_record(f"c1-s{i}", "the man called Trenchard waited") for i in range(5)]

    names = consistency.unregistered_names(records, terms=[], threshold=5)

    assert [n.term for n in names] == ["Trenchard"]


def test_names_already_in_the_glossary_are_not_reported():
    terms = consistency.parse_glossary(GLOSSARY)
    records = [_record(f"c1-s{i}", "the man called Horvath waited") for i in range(5)]

    assert consistency.unregistered_names(records, terms, threshold=5) == []


def test_one_english_mapped_to_two_chinese_is_a_conflict():
    terms = consistency.parse_glossary(
        "| English | 中文 | 备注 |\n|---|---|---|\n| Jack | 杰克 | |\n| Jack | 杰克逊 | |\n"
    )

    findings = consistency.glossary_conflicts(terms)

    assert "glossary-conflict" in _kinds(findings)


def test_two_english_mapped_to_one_chinese_is_a_conflict():
    terms = consistency.parse_glossary(
        "| English | 中文 | 备注 |\n|---|---|---|\n| Jack | 杰克 | |\n| Jacek | 杰克 | |\n"
    )

    findings = consistency.glossary_conflicts(terms)

    assert "glossary-conflict" in _kinds(findings)


def test_clean_glossary_has_no_conflicts():
    assert consistency.glossary_conflicts(consistency.parse_glossary(GLOSSARY)) == []


def _workspace(tmp_path, source_text, translated_html, glossary=GLOSSARY):
    """A minimal workspace holding one translated chapter."""
    import json

    root = tmp_path / "work" / "s"
    (root / "chapters").mkdir(parents=True)
    (root / "glossary.md").write_text(glossary, encoding="utf-8")
    (root / "meta.json").write_text(
        json.dumps({"slug": "s", "chapters": [{"name": "001", "src": "a.xhtml", "blocks": 1, "words": 3}]}),
        encoding="utf-8",
    )
    (root / "chapters" / "001.json").write_text(
        json.dumps([_record("c001-s0001", source_text)], ensure_ascii=False), encoding="utf-8"
    )
    (root / "chapters" / "001.zh.json").write_text(
        json.dumps([{"id": "c001-s0001", "html": translated_html}], ensure_ascii=False),
        encoding="utf-8",
    )
    return tmp_path / "work"


def test_run_reports_drift_across_the_workspace(tmp_path):
    work = _workspace(tmp_path, "Horvath said nothing.", "荷瓦斯什么也没说。")

    findings = consistency.run("s", work_root=work)

    assert "drift" in _kinds(findings)


def test_run_is_quiet_on_a_consistent_workspace(tmp_path):
    work = _workspace(tmp_path, "Horvath said nothing.", "霍瓦特什么也没说。")

    assert consistency.run("s", work_root=work) == []


def test_run_skips_chapters_that_have_no_translation(tmp_path):
    import json

    work = _workspace(tmp_path, "Horvath said nothing.", "霍瓦特什么也没说。")
    (work / "s" / "chapters" / "002.json").write_text(
        json.dumps([_record("c002-s0001", "Horvath waited.")], ensure_ascii=False), encoding="utf-8"
    )
    meta = json.loads((work / "s" / "meta.json").read_text(encoding="utf-8"))
    meta["chapters"].append({"name": "002", "src": "b.xhtml", "blocks": 1, "words": 2})
    (work / "s" / "meta.json").write_text(json.dumps(meta), encoding="utf-8")

    assert consistency.run("s", work_root=work) == []


ALT_GLOSSARY = (
    "| English | 中文 | 备注 |\n|---|---|---|\n"
    "| Sergeant | 警长 / 中士 | 按语境选 |\n"
    "| Wanderlust | “漫游癖” | 古龙水名 |\n"
)


def test_either_alternative_rendering_satisfies_a_slash_entry():
    """'警长 / 中士' means pick one by context, not a literal string."""
    terms = consistency.parse_glossary(ALT_GLOSSARY)
    findings = consistency.check_terms(
        [_record("c1-s1", "The Sergeant nodded.")], {"c1-s1": "警长点了点头。"}, terms
    )

    assert findings == []


def test_the_other_alternative_also_satisfies_it():
    terms = consistency.parse_glossary(ALT_GLOSSARY)
    findings = consistency.check_terms(
        [_record("c1-s1", "The Sergeant nodded.")], {"c1-s1": "中士点了点头。"}, terms
    )

    assert findings == []


def test_neither_alternative_is_still_drift():
    terms = consistency.parse_glossary(ALT_GLOSSARY)
    findings = consistency.check_terms(
        [_record("c1-s1", "The Sergeant nodded.")], {"c1-s1": "警司点了点头。"}, terms
    )

    assert "drift" in _kinds(findings)


def test_quote_style_does_not_affect_matching():
    """Nested dialogue uses ‘’ where the glossary wrote “”."""
    terms = consistency.parse_glossary(ALT_GLOSSARY)
    findings = consistency.check_terms(
        [_record("c1-s1", "He wore Wanderlust.")], {"c1-s1": "他用的是‘漫游癖’。"}, terms
    )

    assert findings == []


def test_capital_after_an_opening_quote_is_not_a_name():
    records = [
        _record(f"c1-s{i}", "他说,“You should go.” and left") for i in range(10)
    ]

    assert consistency.unregistered_names(records, terms=[], threshold=3) == []


def test_capital_after_a_dash_is_not_a_name():
    records = [_record(f"c1-s{i}", "he paused — Well, perhaps") for i in range(10)]

    assert consistency.unregistered_names(records, terms=[], threshold=3) == []


def test_a_real_name_in_dialogue_is_still_found():
    records = [_record(f"c1-s{i}", '“I saw Trenchard there.”') for i in range(10)]

    assert [f.term for f in consistency.unregistered_names(records, [], threshold=3)] == ["Trenchard"]


def test_word_that_also_appears_lowercase_is_not_a_name():
    """'Street' is a common noun the book also writes as 'street'."""
    records = [_record(f"c1-s{i}", "he crossed the Street again") for i in range(6)]
    records.append(_record("c1-s99", "a quiet street at dusk"))

    assert consistency.unregistered_names(records, terms=[], threshold=5) == []


def test_word_never_seen_lowercase_is_a_name():
    records = [_record(f"c1-s{i}", "he greeted Kaye again") for i in range(6)]
    records.append(_record("c1-s99", "a quiet street at dusk"))

    assert [f.term for f in consistency.unregistered_names(records, [], threshold=5)] == ["Kaye"]


def test_rendering_split_by_inline_markup_is_not_drift():
    """A term wrapped in tags mid-phrase still counts as correctly rendered."""
    terms = consistency.parse_glossary(GLOSSARY)
    findings = consistency.check_terms(
        [_record("c1-s1", "Horvath said nothing.")],
        {"c1-s1": '《<span class="underline">霍瓦特</span>》什么也没说。'},
        terms,
    )

    assert findings == []


def test_untranslated_term_inside_markup_is_still_reported():
    """Stripping tags must not hide a name left in Latin script."""
    terms = consistency.parse_glossary(GLOSSARY)
    findings = consistency.check_terms(
        [_record("c1-s1", "Horvath said nothing.")],
        {"c1-s1": '<i>Horvath</i> 什么也没说。'},
        terms,
    )

    assert _kinds(findings) == {"untranslated"}
