"""Quality gates for a translated chapter.

Usage:
    python src/check.py --slug mybook --chapter 001
    python src/check.py --slug mybook --chapter nav     # the TOC titles
    python src/check.py --slug mybook            # every translated chapter
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from lxml import etree

import common

logger = logging.getLogger(__name__)

#: Below this share of CJK characters a translation is probably English left in place.
MIN_CJK_RATIO = 0.3

#: Length checks are noisy on short blocks, so they start here.
LENGTH_CHECK_MIN_WORDS = 20

#: Plausible band for CJK characters per English word.
MIN_CHARS_PER_WORD = 0.25
MAX_CHARS_PER_WORD = 4.0

_CJK = re.compile(r"[一-鿿㐀-䶿]")
_LATIN = re.compile(r"[A-Za-z]")
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]+")
_TAG = re.compile(r"<[^>]+>")

#: Name of the TOC "chapter", whose entries are titles rather than blocks.
NAV = "nav"


@dataclass(frozen=True)
class Issue:
    """One problem found in a translation.

    Attributes:
        id: Block id the problem belongs to, or the chapter name.
        kind: Short machine-readable category.
        detail: Human-readable explanation.
    """

    id: str
    kind: str
    detail: str


def _inline_counts(html: str) -> Counter[str]:
    """Count inline elements by name, ignoring attributes and nesting."""
    counts: Counter[str] = Counter()
    for tag in re.findall(r"<\s*([A-Za-z][\w-]*)", html):
        name = tag.lower()
        if name in common.INLINE_TAGS:
            counts[name] += 1
    return counts


def _cjk_ratio(text: str) -> float:
    """Share of CJK characters among the letters in a string."""
    cjk = len(_CJK.findall(text))
    latin = len(_LATIN.findall(text))
    return cjk / (cjk + latin) if cjk + latin else 1.0


def check_chapter(records: list[dict], translations: list[dict]) -> list[Issue]:
    """Compare a chapter's extraction records against its translation.

    Args:
        records: Records from ``chapters/NNN.json``.
        translations: Records from ``chapters/NNN.zh.json``.

    Returns:
        Every issue found, in block order.
    """
    by_id = {t["id"]: t.get("html", "") for t in translations}
    issues = _check_ids([r["id"] for r in records], [t["id"] for t in translations])

    for record in records:
        block_id = record["id"]
        translated = by_id.get(block_id)
        if translated is None:
            continue
        issues.extend(_check_block(record, translated))
    return issues


def check_nav(entries: list[dict], translations: list[dict]) -> list[Issue]:
    """Compare the TOC entries against their translated titles.

    Nav entries are plain-text titles, not block records: build writes them into
    the nav document and NCX as text, so there is no markup to compare.

    Args:
        entries: Entries from ``chapters/nav.json``.
        translations: Entries from ``chapters/nav.zh.json``.

    Returns:
        Every issue found, in entry order.
    """
    by_id = {t["id"]: t.get("text", "") for t in translations}
    issues = _check_ids([e["id"] for e in entries], [t["id"] for t in translations])

    for entry in entries:
        title = by_id.get(entry["id"])
        if title is None:
            continue
        if not title.strip():
            issues.append(Issue(entry["id"], "empty", "translated title is empty"))
            continue
        if _TAG.search(title):
            issues.append(Issue(entry["id"], "markup", "title must be plain text, not HTML"))
        if len(_LATIN.findall(entry["text"])) >= 3 and _cjk_ratio(title) < MIN_CJK_RATIO:
            issues.append(Issue(entry["id"], "low-chinese", f"only {_cjk_ratio(title):.0%} of letters are CJK"))
    return issues


def _check_ids(source_ids: list[str], translated_ids: list[str]) -> list[Issue]:
    """Report missing, unknown and reordered ids between a source and its translation."""
    issues: list[Issue] = []
    known, done = set(source_ids), set(translated_ids)
    issues.extend(Issue(i, "missing", "no translation for this block") for i in source_ids if i not in done)
    issues.extend(Issue(i, "unknown-id", "id is not in the source chapter") for i in translated_ids if i not in known)

    shared = [i for i in translated_ids if i in known]
    if shared != [i for i in source_ids if i in done]:
        issues.append(Issue(shared[0] if shared else "-", "order", "translation order differs from source"))
    return issues


def _check_block(record: dict, translated: str) -> list[Issue]:
    """Run the per-block gates for one translated block."""
    block_id = record["id"]
    issues: list[Issue] = []

    try:
        common.parse_fragment(translated)
    except etree.XMLSyntaxError as exc:
        return [Issue(block_id, "malformed", f"translation is not well-formed XML: {exc.msg}")]

    if "doc-pagebreak" in translated:
        issues.append(Issue(block_id, "stray-anchor", "translation reintroduced a page anchor"))

    want, got = _inline_counts(record["html"]), _inline_counts(translated)
    if want != got:
        diff = {tag: (want.get(tag, 0), got.get(tag, 0)) for tag in set(want) | set(got) if want.get(tag) != got.get(tag)}
        issues.append(Issue(block_id, "inline-tags", f"inline tag counts differ (source, translation): {diff}"))

    plain = _TAG.sub("", translated)
    source_words = len(_WORD.findall(record["text"]))
    if len(_LATIN.findall(record["text"])) >= 3 and _cjk_ratio(plain) < MIN_CJK_RATIO:
        issues.append(Issue(block_id, "low-chinese", f"only {_cjk_ratio(plain):.0%} of letters are CJK"))

    if source_words >= LENGTH_CHECK_MIN_WORDS:
        chars = len(_CJK.findall(plain))
        per_word = chars / source_words
        if not MIN_CHARS_PER_WORD <= per_word <= MAX_CHARS_PER_WORD:
            issues.append(
                Issue(block_id, "length", f"{chars} CJK chars for {source_words} words ({per_word:.2f}/word)")
            )
    return issues


def stale_editions(
    slug: str, work_root: str | Path = "work", out_root: str | Path = "out"
) -> list[Path]:
    """Return built epubs that are older than the newest translation.

    Translating writes JSON; only build.py turns that into a readable book. An
    edition left unbuilt looks exactly like a translation that silently failed,
    so it is worth saying out loud.

    Args:
        slug: Workspace name.
        work_root: Directory holding per-book workspaces.
        out_root: Directory holding built editions.

    Returns:
        Paths of stale editions, oldest first. Empty when nothing is built yet
        or nothing has been translated.
    """
    chapters_dir = Path(work_root) / slug / "chapters"
    translations = list(chapters_dir.glob("*.zh.json"))
    if not translations:
        return []
    newest = max(path.stat().st_mtime for path in translations)
    name = common.output_name(common.load_zh_meta(chapters_dir.parent), slug)
    editions = sorted(Path(out_root).glob(f"{name}_*.epub"))
    return [e for e in editions if e.stat().st_mtime < newest]


def run(
    slug: str,
    chapter: str | None = None,
    work_root: str | Path = "work",
    out_root: str | Path = "out",
) -> list[Issue]:
    """Check one chapter or every translated chapter in a workspace.

    Args:
        slug: Workspace name.
        chapter: Chapter name such as ``001``; all translated chapters if None.
        work_root: Directory holding per-book workspaces.
        out_root: Directory holding built editions, checked for staleness.

    Returns:
        Every issue found across the checked chapters.
    """
    chapters_dir = Path(work_root) / slug / "chapters"
    if chapter:
        names = [chapter]
    else:
        names = sorted(p.name[:-8] for p in chapters_dir.glob("[0-9]*.zh.json"))
        if (chapters_dir / f"{NAV}.zh.json").is_file():
            names.append(NAV)

    all_issues: list[Issue] = []
    for name in names:
        zh_path = chapters_dir / f"{name}.zh.json"
        if not zh_path.is_file():
            print(f"{name}: no translation yet")
            continue
        records = json.loads((chapters_dir / f"{name}.json").read_text(encoding="utf-8"))
        translations = json.loads(zh_path.read_text(encoding="utf-8"))
        checker = check_nav if name == NAV else check_chapter
        issues = checker(records, translations)
        all_issues.extend(issues)
        status = "OK" if not issues else f"{len(issues)} issue(s)"
        unit = "entries" if name == NAV else "blocks"
        print(f"{name}: {len(records)} {unit} — {status}")
        for issue in issues[:20]:
            print(f"    {issue.id}  [{issue.kind}]  {issue.detail}")
        if len(issues) > 20:
            print(f"    ... and {len(issues) - 20} more")

    for edition in stale_editions(slug, work_root, out_root):
        print(f"\nSTALE: {edition} is older than your translations.")
        print(f"       Rebuild it:  python src/build.py --slug {slug} --mode {_mode_of(edition)}")
    return all_issues


def _mode_of(edition: Path) -> str:
    """Recover the build mode from an edition filename.

    The stem is ``<output name>_<mode>``, and the output name comes from
    ``meta.zh.json`` rather than the slug, so slicing by the slug's length
    lands mid-word. The mode is the last underscore-separated segment.
    """
    return edition.stem.rsplit("_", 1)[-1] or "zh"


def main() -> None:
    parser = argparse.ArgumentParser(description="Check translated chapters.")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--chapter", default=None, help="chapter name, e.g. 001, or nav for the TOC")
    parser.add_argument("--work-root", default="work")
    parser.add_argument("--out-root", default="out")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    sys.exit(1 if run(args.slug, args.chapter, args.work_root, args.out_root) else 0)


if __name__ == "__main__":
    main()
