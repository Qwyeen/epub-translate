"""Turn an epub into a per-chapter translation workspace.

Usage:
    python src/extract.py path/to/book.epub --slug mybook
"""

from __future__ import annotations

import argparse
import collections
import json
import logging
import posixpath
import re
import shutil
from pathlib import Path

import common

logger = logging.getLogger(__name__)

#: Boilerplate pages that carry no book content. Publisher-specific marketing
#: pages vary from book to book; pass them with ``--skip``.
SKIP_BASENAMES = frozenset({"cover.xhtml", "copyright.xhtml"})

_WORD = re.compile(r"[A-Za-z][A-Za-z'-]+")
_CAPITALIZED = re.compile(r"\b([A-Z][a-z]{2,})\b")


def block_id(chapter_index: int, seq: int) -> str:
    """Build a stable block identifier, e.g. ``c001-s0042``."""
    return f"c{chapter_index:03d}-s{seq:04d}"


def extract_chapter(source: str | bytes, chapter_index: int) -> list[dict]:
    """Extract translation records from one XHTML document.

    Decorative spans are flattened and page-break anchors are lifted out before any HTML reaches a record, so the
    translator sees only markup that a translation can meaningfully carry.

    Args:
        source: Raw XHTML markup of the document.
        chapter_index: 1-based position used to build block ids.

    Returns:
        One record per translatable block, in document order, each with
        ``id``, ``tag``, ``html``, ``text`` and ``anchors``.
    """
    root = common.parse_xhtml(source)

    records = []
    for seq, block in enumerate(common.find_blocks(root), start=1):
        common.flatten_decorative(block)
        anchors = common.strip_anchors(block)
        text = "".join(block.itertext()).strip()
        if not text:
            continue
        records.append(
            {
                "id": block_id(chapter_index, seq),
                "tag": common.local_name(block),
                "html": common.inner_html(block).strip(),
                "text": " ".join(text.split()),
                "anchors": anchors,
            }
        )
    return records


def extract_nav(source: str | bytes) -> list[dict]:
    """Extract table-of-contents entries from an EPUB 3 nav document.

    Only ``nav[epub:type="toc"]`` is read. The page-list holds hundreds of
    links to page anchors and must survive untouched, and landmarks are
    reader-facing labels, not book content.

    Args:
        source: Raw XHTML markup of the nav document.

    Returns:
        One record per TOC link with ``id``, ``href`` and ``text``.
    """
    root = common.parse_xhtml(source)

    entries = []
    for nav in root.iter(f"{{{common.XHTML_NS}}}nav"):
        if nav.get(f"{{{common.EPUB_NS}}}type") != "toc":
            continue
        for seq, link in enumerate(nav.iter(f"{{{common.XHTML_NS}}}a"), start=1):
            text = " ".join("".join(link.itertext()).split())
            if not text:
                continue
            entries.append(
                {
                    "id": f"nav-s{seq:04d}",
                    "href": (link.get("href") or "").split("#", 1)[0],
                    "text": text,
                }
            )
    return entries


def extract_ncx(source: str | bytes) -> list[dict]:
    """Extract table-of-contents entries from an EPUB 2 NCX document.

    Books that predate EPUB 3, and calibre conversions of them, carry no
    ``nav.xhtml``. Their only reader-facing table of contents is the NCX, so
    without this fallback a reader's sidebar would stay in English.

    Unlike :func:`extract_nav`, the href keeps its fragment: sibling entries
    often point into the same document and the fragment is what tells them
    apart.

    Args:
        source: Raw XML of the NCX document.

    Returns:
        One record per navPoint with ``id``, ``href`` and ``text``, in
        document order. Nested navPoints are included.
    """
    root = common.parse_xhtml(source)

    entries = []
    for seq, point in enumerate(root.iter(f"{{{common.NCX_NS}}}navPoint"), start=1):
        label = point.find(f"{{{common.NCX_NS}}}navLabel/{{{common.NCX_NS}}}text")
        content = point.find(f"{{{common.NCX_NS}}}content")
        if label is None or content is None:
            continue
        text = " ".join("".join(label.itertext()).split())
        if not text:
            continue
        entries.append({"id": f"nav-s{seq:04d}", "href": content.get("src") or "", "text": text})
    return entries


def _candidate_terms(records_by_chapter: dict[str, list[dict]]) -> list[tuple[str, int]]:
    """Rank capitalized words by frequency as glossary candidates."""
    counts: collections.Counter[str] = collections.Counter()
    for records in records_by_chapter.values():
        for record in records:
            for match in _CAPITALIZED.findall(record["text"]):
                counts[match] += 1
    return counts.most_common()


def run(
    epub_path: str | Path,
    slug: str,
    work_root: str | Path = "work",
    skip: frozenset[str] = frozenset(),
) -> Path:
    """Extract an epub into ``work_root/slug/``.

    Args:
        epub_path: Path to the source epub.
        slug: Short workspace name.
        work_root: Directory holding per-book workspaces.
        skip: Extra document basenames to leave untranslated, on top of
            ``SKIP_BASENAMES``.

    Returns:
        Path to the created workspace.
    """
    book = common.load_epub(epub_path)
    root = Path(work_root) / slug
    chapters_dir = root / "chapters"
    chapters_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(book.path, root / "source.epub")

    chapter_meta: list[dict] = []
    records_by_chapter: dict[str, list[dict]] = {}
    index = 0
    for zip_path in book.spine:
        base = posixpath.basename(zip_path)
        if base in SKIP_BASENAMES or base in skip or zip_path == book.nav_path:
            logger.info("skipping %s", zip_path)
            continue
        index += 1
        records = extract_chapter(book.read_text(zip_path), index)
        name = f"{index:03d}"
        (chapters_dir / f"{name}.json").write_text(
            json.dumps(records, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
        records_by_chapter[name] = records
        chapter_meta.append(
            {
                "name": name,
                "src": zip_path,
                "blocks": len(records),
                "words": sum(len(_WORD.findall(r["text"])) for r in records),
            }
        )

    if book.nav_path:
        nav_entries = extract_nav(book.read_text(book.nav_path))
    elif book.ncx_path:
        nav_entries = extract_ncx(book.read_text(book.ncx_path))
    else:
        nav_entries = []
    (chapters_dir / "nav.json").write_text(
        json.dumps(nav_entries, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )

    (root / "meta.json").write_text(
        json.dumps(
            {
                "slug": slug,
                "title": book.title,
                "creator": book.creator,
                "language": book.language,
                "opf_path": book.opf_path,
                "nav_path": book.nav_path,
                "ncx_path": book.ncx_path,
                "chapters": chapter_meta,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    _write_if_absent(root / "glossary.md", _glossary_stub(book.title))
    _write_if_absent(root / "progress.md", _progress_stub(chapter_meta))
    (root / "candidates.txt").write_text(
        "".join(f"{count:>5}  {term}\n" for term, count in _candidate_terms(records_by_chapter)),
        encoding="utf-8",
    )

    _report(book, chapter_meta, nav_entries)
    return root


def _write_if_absent(path: Path, content: str) -> None:
    """Write a scaffold file only when it does not already exist."""
    if not path.exists():
        path.write_text(content, encoding="utf-8")


def _glossary_stub(title: str) -> str:
    return f"# 术语表 — {title}\n\n格式:`English | 中文 | 备注`\n\n"


def _progress_stub(chapter_meta: list[dict]) -> str:
    lines = ["# 进度\n", "\n| 章 | 来源 | 段数 | 状态 | 备注 |", "|---|---|---|---|---|"]
    lines += [f"| {c['name']} | {c['src']} | {c['blocks']} | todo | |" for c in chapter_meta]
    lines.append("| nav | 目录 | - | todo | |")
    return "\n".join(lines) + "\n"


def _report(book: common.Epub, chapter_meta: list[dict], nav_entries: list[dict]) -> None:
    """Print extraction statistics, largest chapters first."""
    blocks = sum(c["blocks"] for c in chapter_meta)
    words = sum(c["words"] for c in chapter_meta)
    print(f"{book.title} — {book.creator}")
    print(f"chapters {len(chapter_meta)}  blocks {blocks}  words {words}  nav entries {len(nav_entries)}")
    print(f"\n{'chapter':<9}{'source':<34}{'blocks':>8}{'words':>9}")
    for chapter in sorted(chapter_meta, key=lambda c: -c["blocks"]):
        print(f"{chapter['name']:<9}{chapter['src']:<34}{chapter['blocks']:>8}{chapter['words']:>9}")
        if chapter["blocks"] > 150:
            print(f"{'':<9}^ over 150 blocks; translate in two passes")


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract an epub into a translation workspace.")
    parser.add_argument("epub", help="path to the source epub")
    parser.add_argument("--slug", required=True, help="workspace name")
    parser.add_argument("--work-root", default="work", help="workspace parent directory")
    parser.add_argument(
        "--skip", nargs="*", default=[], help="extra document basenames to leave untranslated"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    run(args.epub, args.slug, args.work_root, frozenset(args.skip))


if __name__ == "__main__":
    main()
