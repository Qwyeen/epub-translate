"""Whole-book terminology consistency checks.

check.py guards one chapter's structure. This guards the whole book's word
choice: it is the drift that appears only across chapters, when a later
session renders a name differently from an earlier one.

Usage:
    python src/consistency.py --slug mybook
"""

from __future__ import annotations

import argparse
import collections
import json
import logging
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

#: A capitalized word this often, mid-sentence, is probably a proper noun.
DEFAULT_THRESHOLD = 5

#: Characters of translation shown alongside a finding.
CONTEXT_CHARS = 34

_TABLE_ROW = re.compile(r"^\|(.+)\|\s*$")
_SEPARATOR = re.compile(r"^[\s|:-]+$")
_NAME = re.compile(r"\b([A-Z][a-z]{2,})\b")
_SENTENCE_END = re.compile(r"[.!?…][\"'”’)]*\s+$")
#: A capital right after an opening quote, dash or bracket starts an
#: utterance, not a name. Dialogue-heavy prose is full of these.
_UTTERANCE_START = re.compile(r"[\"'“‘(（\[—–-]\s*$")
#: Quote characters differ between the glossary and nested dialogue.
_QUOTES = str.maketrans("", "", "\"'“”‘’")
_TAG = re.compile(r"<[^>]+>")
_LOWERCASE_WORD = re.compile(r"\b([a-z]{3,})\b")


@dataclass(frozen=True)
class Term:
    """One glossary entry.

    Attributes:
        english: Source term as it appears in the book.
        chinese: Agreed rendering.
        note: Free-text guidance from the glossary's third column.
    """

    english: str
    chinese: str
    note: str = ""


@dataclass(frozen=True)
class Finding:
    """One consistency problem.

    Attributes:
        kind: ``drift``, ``untranslated``, ``unregistered`` or ``glossary-conflict``.
        term: Term the finding is about.
        detail: Human-readable explanation.
        block_id: Block the problem was seen in, when it belongs to one.
        context: Short excerpt of the translation, for eyeballing false positives.
    """

    kind: str
    term: str
    detail: str
    block_id: str = ""
    context: str = ""


def parse_glossary(source: str) -> list[Term]:
    """Read glossary entries out of the markdown tables in a glossary file.

    Args:
        source: Full text of ``glossary.md``.

    Returns:
        Every entry found, in file order. Header and separator rows are skipped.
    """
    terms: list[Term] = []
    for line in source.splitlines():
        match = _TABLE_ROW.match(line.strip())
        if not match or _SEPARATOR.match(line.strip()):
            continue
        cells = [cell.strip() for cell in match.group(1).split("|")]
        if len(cells) < 2 or not cells[0] or not cells[1]:
            continue
        if cells[0].lower() == "english":
            continue
        terms.append(Term(cells[0], cells[1], cells[2] if len(cells) > 2 else ""))
    return terms


def renderings(term: Term) -> list[str]:
    """Split a glossary rendering into its alternatives.

    ``警长 / 中士`` means "choose by context", so any one of them is correct.
    """
    return [part.strip() for part in term.chinese.split("/") if part.strip()]


def _normalize(text: str) -> str:
    """Drop quote characters so nested dialogue matches the glossary's style."""
    return text.translate(_QUOTES)


def _prose(html: str) -> str:
    """Strip inline tags so a rendering split by markup still matches.

    A translation may wrap part of a term, as in
    ``《<span class="underline">纽约商业周刊</span>》``. The glossary records the
    prose, not the markup, so compare against the tag-free text.
    """
    return _TAG.sub("", html)


def _mentions(text: str, term: str) -> bool:
    """Whether a term appears in text as a whole word, not inside a longer one."""
    return re.search(rf"(?<![A-Za-z]){re.escape(term)}(?![A-Za-z])", text) is not None


def _excerpt(html: str) -> str:
    """A short, tag-free slice of a translation, for the report."""
    plain = " ".join(_TAG.sub("", html).split())
    return plain[:CONTEXT_CHARS] + ("…" if len(plain) > CONTEXT_CHARS else "")


def check_terms(
    records: list[dict], translations: dict[str, str], terms: list[Term]
) -> list[Finding]:
    """Verify each glossary term is rendered as agreed wherever it appears.

    Args:
        records: Extraction records, which carry the English source text.
        translations: Block id to translated HTML.
        terms: Glossary entries.

    Returns:
        One finding per block where a term's agreed rendering is absent.
    """
    findings: list[Finding] = []
    for record in records:
        translated = translations.get(record["id"])
        if translated is None:
            continue
        for term in terms:
            if not _mentions(record["text"], term.english):
                continue
            haystack = _normalize(_prose(translated))
            if any(_normalize(option) in haystack for option in renderings(term)):
                continue
            if _mentions(_prose(translated), term.english):
                findings.append(
                    Finding(
                        "untranslated",
                        term.english,
                        f"left in Latin script; expected {term.chinese}",
                        record["id"],
                        _excerpt(translated),
                    )
                )
            else:
                findings.append(
                    Finding(
                        "drift",
                        term.english,
                        f"expected {term.chinese}, not found",
                        record["id"],
                        _excerpt(translated),
                    )
                )
    return findings


def unregistered_names(
    records: list[dict], terms: list[Term], threshold: int = DEFAULT_THRESHOLD
) -> list[Finding]:
    """Find likely proper nouns that no glossary entry covers.

    Two filters, both stoplist-free. Only mid-sentence capitals count, since a
    capital opening a sentence or a line of dialogue is just grammar. And a word
    the book also writes in lowercase somewhere is a common noun, not a name:
    "street" appears lowercase, "Kaye" never does.

    Args:
        records: Extraction records to scan.
        terms: Glossary entries, whose words are considered already covered.
        threshold: Minimum mid-sentence occurrences before reporting.

    Returns:
        Findings ordered by frequency, most frequent first.
    """
    known = {word for term in terms for word in re.findall(r"[A-Za-z]+", term.english)}
    seen_lowercase: set[str] = set()
    counts: collections.Counter[str] = collections.Counter()
    for record in records:
        text = record["text"]
        seen_lowercase.update(_LOWERCASE_WORD.findall(text))
        for match in _NAME.finditer(text):
            before = text[: match.start()]
            if not before.strip():
                continue
            if _SENTENCE_END.search(before) or _UTTERANCE_START.search(before):
                continue
            counts[match.group(1)] += 1

    return [
        Finding("unregistered", name, f"appears {count} times mid-sentence, not in the glossary")
        for name, count in counts.most_common()
        if count >= threshold and name not in known and name.lower() not in seen_lowercase
    ]


def glossary_conflicts(terms: list[Term]) -> list[Finding]:
    """Find glossary entries that contradict each other.

    Args:
        terms: Glossary entries.

    Returns:
        A finding per English term with two renderings, and per Chinese
        rendering shared by two English terms.
    """
    findings: list[Finding] = []
    by_english: dict[str, set[str]] = collections.defaultdict(set)
    by_chinese: dict[str, set[str]] = collections.defaultdict(set)
    for term in terms:
        by_english[term.english].add(term.chinese)
        by_chinese[term.chinese].add(term.english)

    for english, renderings in by_english.items():
        if len(renderings) > 1:
            findings.append(
                Finding("glossary-conflict", english, f"mapped to {sorted(renderings)}")
            )
    for chinese, sources in by_chinese.items():
        if len(sources) > 1:
            findings.append(
                Finding("glossary-conflict", chinese, f"used for {sorted(sources)}")
            )
    return findings


def _load(slug: str, work_root: str | Path) -> tuple[list[Term], list[dict], dict[str, str]]:
    """Read the glossary, every source record, and every available translation."""
    root = Path(work_root) / slug
    glossary_path = root / "glossary.md"
    terms = parse_glossary(glossary_path.read_text(encoding="utf-8")) if glossary_path.is_file() else []

    meta = json.loads((root / "meta.json").read_text(encoding="utf-8"))
    records: list[dict] = []
    translations: dict[str, str] = {}
    for chapter in meta["chapters"]:
        name = chapter["name"]
        source_path = root / "chapters" / f"{name}.json"
        if not source_path.is_file():
            continue
        records.extend(json.loads(source_path.read_text(encoding="utf-8")))
        zh_path = root / "chapters" / f"{name}.zh.json"
        if zh_path.is_file():
            translations.update(
                {item["id"]: item["html"] for item in json.loads(zh_path.read_text(encoding="utf-8"))}
            )
    return terms, records, translations


def run(
    slug: str,
    work_root: str | Path = "work",
    threshold: int = DEFAULT_THRESHOLD,
    report: bool = True,
) -> list[Finding]:
    """Run every consistency check over a workspace and print a grouped report.

    Args:
        slug: Workspace name.
        work_root: Directory holding per-book workspaces.
        threshold: Minimum occurrences before an unregistered name is reported.
        report: Whether to print. Set False to use the findings programmatically.

    Returns:
        Every finding, conflicts first, then drift, then unregistered names.
    """
    terms, records, translations = _load(slug, work_root)
    conflicts = glossary_conflicts(terms)
    drift = check_terms(records, translations, terms)
    unregistered = unregistered_names(records, terms, threshold)

    if report:
        _report(terms, records, translations, conflicts, drift, unregistered)
    return conflicts + drift + unregistered


def _report(
    terms: list[Term],
    records: list[dict],
    translations: dict[str, str],
    conflicts: list[Finding],
    drift: list[Finding],
    unregistered: list[Finding],
) -> None:
    """Print findings grouped by term, so one bad name is one entry."""
    print(f"术语 {len(terms)} 条 | 已翻译 {len(translations)} 段 / 共 {len(records)} 段\n")

    if conflicts:
        print("术语表自相矛盾:")
        for finding in conflicts:
            print(f"  {finding.term}  {finding.detail}")
        print()

    if drift:
        by_term: dict[str, list[Finding]] = collections.defaultdict(list)
        for finding in drift:
            by_term[finding.term].append(finding)
        expected = collections.Counter(
            term.english
            for record in records
            if record["id"] in translations
            for term in terms
            if _mentions(record["text"], term.english)
        )
        rendering = {term.english: term.chinese for term in terms}
        print("用词漂移:")
        for name, items in sorted(by_term.items(), key=lambda kv: -len(kv[1])):
            print(f"\n  {name} → {rendering.get(name, '?')}")
            print(f"    应出现在 {expected[name]} 段,其中 {len(items)} 段没有:")
            for finding in items[:8]:
                mark = "  ← 没翻" if finding.kind == "untranslated" else ""
                print(f"      {finding.block_id}   {finding.context}{mark}")
            if len(items) > 8:
                print(f"      … 另有 {len(items) - 8} 段")
        print()

    if unregistered:
        print("未登记的高频专名:")
        line = "  " + "   ".join(
            f"{f.term} ({f.detail.split()[1]})" for f in unregistered[:12]
        )
        print(line)
        if len(unregistered) > 12:
            print(f"  … 另有 {len(unregistered) - 12} 个")
        print()

    if not (conflicts or drift or unregistered):
        print("一致性检查通过,没有发现问题。")


def main() -> None:
    parser = argparse.ArgumentParser(description="Check terminology consistency across a book.")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--work-root", default="work")
    parser.add_argument(
        "--threshold", type=int, default=DEFAULT_THRESHOLD, help="occurrences before flagging a name"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    findings = run(args.slug, args.work_root, args.threshold)
    actionable = [f for f in findings if f.kind != "unregistered"]
    sys.exit(1 if actionable else 0)


if __name__ == "__main__":
    main()
