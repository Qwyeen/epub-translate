"""Rebuild a translated epub from a workspace.

Usage:
    python src/build.py --slug mybook --mode zh
    python src/build.py --slug mybook --mode bilingual
"""

from __future__ import annotations

import argparse
import json
import logging
import zipfile
from pathlib import Path

from lxml import etree

import common

logger = logging.getLogger(__name__)

MODES = ("zh", "bilingual")

SRC_CSS = (
    "\n/* epub-translate: original text in bilingual mode */\n"
    ".src { font-size: 0.85em; color: #666; margin-top: 1em; margin-bottom: 0.2em; }\n"
)

#: Blocks whose structural parent counts children. A sibling copy would
#: renumber a list or add a column, so both languages go inside instead.
NEST_SOURCE_INSIDE = frozenset({"li", "td", "th"})


def _q(tag: str) -> str:
    return f"{{{common.XHTML_NS}}}{tag}"


def set_inner_html(block: etree._Element, html: str, anchors: list[str]) -> None:
    """Replace a block's contents with translated HTML, restoring page anchors.

    Anchors go at the head of the block: a page boundary that fell mid-sentence
    moves to the paragraph start, which keeps the nav target alive without
    asking a translator to carry a self-closing tag through a rewrite.

    Args:
        block: Block element to fill. Mutated in place.
        html: Inner HTML of the translation.
        anchors: Serialized page-break anchors lifted out during extraction.
    """
    for child in list(block):
        block.remove(child)
    fragment = common.parse_fragment("".join(anchors) + html)
    block.text = fragment.text
    for child in fragment:
        block.append(child)


def add_source_copy(block: etree._Element, html: str, anchors: list[str]) -> None:
    """Put the original text ahead of its translation for the bilingual edition.

    The source leads and the translation follows, so the page anchors ride on
    the source copy: it is the head of the pair, and a nav page-list link must
    land on the pair rather than between its two languages.

    Args:
        block: Translated block, already filled. Mutated in place.
        html: Inner HTML of the original text.
        anchors: Serialized page-break anchors lifted out during extraction.
    """
    tag = common.local_name(block)
    fragment = common.parse_fragment("".join(anchors) + html)
    if tag in NEST_SOURCE_INSIDE:
        translation = etree.Element(_q("p"))
        translation.text = block.text
        for child in list(block):
            translation.append(child)
        block.text = None
        holder = etree.SubElement(block, _q("p"))
        block.append(translation)
    else:
        holder = etree.Element(_q(tag))
        block.addprevious(holder)
        holder.tail = block.tail
    holder.set("class", "src")
    holder.text = fragment.text
    for child in fragment:
        holder.append(child)


def apply_chapter(source: str | bytes, records: list[dict], translations: dict[str, str], mode: str) -> bytes:
    """Rewrite one XHTML document with its translations.

    Args:
        source: Raw XHTML of the original document.
        records: Extraction records for this document, in order.
        translations: Block id to translated inner HTML.
        mode: ``zh`` or ``bilingual``.

    Returns:
        Serialized XHTML bytes.

    Raises:
        ValueError: When the document no longer yields the recorded block count,
            which would mean extract and build disagree about block location.
    """
    root = common.parse_xhtml(source)
    blocks = common.find_blocks(root)
    if len(blocks) != len(records):
        raise ValueError(f"block drift: document has {len(blocks)}, workspace recorded {len(records)}")

    for block, record in zip(blocks, records):
        translated = translations.get(record["id"])
        if translated is None:
            # No translation yet: leave the block exactly as it is, anchors and
            # all. Lifting its anchors out here would drop them for good and
            # leave the nav page-list pointing at nothing.
            continue
        if mode == "bilingual":
            # Anchors move to the source copy, which now heads the pair.
            set_inner_html(block, translated, [])
            add_source_copy(block, record["html"], record["anchors"])
        else:
            set_inner_html(block, translated, record["anchors"])
    return serialize_document(root)


def serialize_document(root: etree._Element) -> bytes:
    """Serialize a document, keeping its XML declaration and doctype."""
    doctype = root.getroottree().docinfo.doctype or None
    return etree.tostring(root, encoding="utf-8", xml_declaration=True, doctype=doctype)


def _translate_nav(source: bytes, entries: list[dict], titles: dict[str, str]) -> bytes:
    """Replace TOC link text; leave landmarks and the page-list untouched."""
    root = common.parse_xhtml(source)
    for nav in root.iter(_q("nav")):
        if nav.get(f"{{{common.EPUB_NS}}}type") != "toc":
            continue
        links = [a for a in nav.iter(_q("a")) if "".join(a.itertext()).strip()]
        for link, entry in zip(links, entries):
            replacement = titles.get(entry["id"])
            if not replacement:
                continue
            for child in list(link):
                link.remove(child)
            link.text = replacement
    return serialize_document(root)


def _translate_ncx(
    source: bytes,
    entries: list[dict],
    titles: dict[str, str],
    entry_base: str,
    ncx_path: str,
    book_title: str | None = None,
) -> bytes:
    """Mirror the translated TOC into the NCX, matched by target document.

    Both sides are resolved to zip paths first. Comparing the hrefs as written
    fails on any book whose nav document and NCX sit in different directories,
    which is most of them.

    Entries taken from a nav document have had their fragment stripped, while
    entries taken from the NCX keep it. Trying the full target first and the
    bare document second serves both, and keeps two entries pointing into the
    same document from collapsing onto one title.

    Args:
        source: Raw XML of the NCX.
        entries: Extraction records for the TOC, from ``nav.json``.
        titles: Entry id to translated title.
        entry_base: Zip path the entries' hrefs are relative to.
        ncx_path: Zip path of the NCX itself.
        book_title: Replacement for ``docTitle``, which some readers show above
            the sidebar. Left alone when ``None``.

    Returns:
        Serialized NCX bytes.
    """
    by_target: dict[str, str] = {}
    for entry in entries:
        title = titles.get(entry["id"])
        if not title:
            continue
        target = common.resolve_target(entry_base, entry["href"])
        by_target.setdefault(target, title)
        by_target.setdefault(target.split("#", 1)[0], title)
    root = common.parse_xhtml(source)
    if book_title:
        doc_title = root.find(f"{{{common.NCX_NS}}}docTitle/{{{common.NCX_NS}}}text")
        if doc_title is not None:
            doc_title.text = book_title
    for point in root.iter(f"{{{common.NCX_NS}}}navPoint"):
        content = point.find(f"{{{common.NCX_NS}}}content")
        label = point.find(f"{{{common.NCX_NS}}}navLabel/{{{common.NCX_NS}}}text")
        if content is None or label is None:
            continue
        target = common.resolve_target(ncx_path, content.get("src") or "")
        replacement = by_target.get(target) or by_target.get(target.split("#", 1)[0])
        if replacement:
            label.text = replacement
    return serialize_document(root)


def _title_types(root) -> dict[str, str]:
    """Map each dc:title id to its declared title-type, if it has one.

    EPUB 3 books often carry several ``dc:title`` elements -- a main title and
    a subtitle -- told apart by a ``<meta property="title-type" refines="#id">``
    sibling rather than by document order.
    """
    types = {}
    for meta in root.iter(f"{{{common.OPF_NS}}}meta"):
        if meta.get("property") != "title-type":
            continue
        refines = (meta.get("refines") or "").lstrip("#")
        if refines and meta.text:
            types[refines] = meta.text.strip()
    return types


def main_title(original: str, titles: dict[str, str], mode: str) -> str:
    """Render the book's main title in the reader's language.

    Args:
        original: The title as the source book states it.
        titles: Fields from ``meta.zh.json``; ``title`` may be absent.
        mode: ``zh`` or ``bilingual``; the latter adds an edition marker.

    Returns:
        ``中文书名 (original)`` when a Chinese title is on file, otherwise the
        original, with the bilingual marker appended in that mode.
    """
    suffix = " [中英对照]" if mode == "bilingual" else ""
    if titles.get("title"):
        return f"{titles['title']} ({original}){suffix}"
    return f"{original}{suffix}"


def _update_opf(source: bytes, mode: str, titles: dict[str, str]) -> bytes:
    """Set the language to Chinese and rewrite the title in the reader's language.

    Args:
        source: The original OPF bytes.
        mode: ``zh`` or ``bilingual``; the latter adds an edition marker.
        titles: Fields from ``meta.zh.json``. ``title`` replaces the main title
            as ``中文书名 (original)``; ``subtitle`` replaces a subtitle outright.
            Any field left out leaves the corresponding element untouched, so a
            book whose Chinese title has not been chosen still builds.

    Returns:
        The rewritten OPF bytes.
    """
    root = common.parse_xhtml(source)
    language = root.find(f".//{{{common.DC_NS}}}language")
    if language is not None:
        language.text = "zh"

    types = _title_types(root)
    nodes = root.findall(f".//{{{common.DC_NS}}}title")
    for index, node in enumerate(nodes):
        kind = types.get(node.get("id") or "", "main" if index == 0 else "")
        original = (node.text or "").strip()
        if kind == "subtitle":
            if titles.get("subtitle"):
                node.text = titles["subtitle"]
        elif kind == "main":
            node.text = main_title(original, titles, mode)
    return serialize_document(root)


def _load_workspace(root: Path) -> tuple[dict, dict[str, list[dict]], dict[str, dict[str, str]]]:
    """Read meta, extraction records and available translations."""
    meta = json.loads((root / "meta.json").read_text(encoding="utf-8"))
    records, translations = {}, {}
    for chapter in meta["chapters"]:
        name = chapter["name"]
        records[name] = json.loads((root / "chapters" / f"{name}.json").read_text(encoding="utf-8"))
        zh_path = root / "chapters" / f"{name}.zh.json"
        if zh_path.is_file():
            translations[name] = {
                item["id"]: item["html"]
                for item in json.loads(zh_path.read_text(encoding="utf-8"))
            }
        else:
            logger.info("chapter %s has no translation; keeping the original", name)
            translations[name] = {}
    return meta, records, translations


def run(slug: str, mode: str, work_root: str | Path = "work", out_root: str | Path = "out") -> Path:
    """Build a translated epub from a workspace.

    Args:
        slug: Workspace name.
        mode: ``zh`` for the Chinese edition, ``bilingual`` for facing text.
        work_root: Directory holding per-book workspaces.
        out_root: Directory to write the finished epub into.

    Returns:
        Path to the written epub.

    Raises:
        ValueError: When ``mode`` is unknown.
    """
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; expected one of {MODES}")

    root = Path(work_root) / slug
    meta, records, translations = _load_workspace(root)
    book = common.load_epub(root / "source.epub")
    files = dict(book.files)

    for chapter in meta["chapters"]:
        name, src = chapter["name"], chapter["src"]
        files[src] = apply_chapter(files[src], records[name], translations[name], mode)

    nav_entries = json.loads((root / "chapters" / "nav.json").read_text(encoding="utf-8"))
    zh_meta = common.load_zh_meta(root)
    if not zh_meta:
        logger.info("no meta.zh.json; keeping the original title and the slug")

    zh_nav_path = root / "chapters" / "nav.zh.json"
    titles = (
        {item["id"]: item["text"] for item in json.loads(zh_nav_path.read_text(encoding="utf-8"))}
        if zh_nav_path.is_file()
        else {}
    )
    if meta.get("nav_path"):
        files[meta["nav_path"]] = _translate_nav(files[meta["nav_path"]], nav_entries, titles)
    if meta.get("ncx_path"):
        files[meta["ncx_path"]] = _translate_ncx(
            files[meta["ncx_path"]],
            nav_entries,
            titles,
            meta.get("nav_path") or meta["ncx_path"],
            meta["ncx_path"],
            main_title(meta.get("title") or "", zh_meta, mode),
        )

    for name, item in book.manifest.items():
        if item.endswith(".css") and item in files:
            files[item] = files[item] + SRC_CSS.encode("utf-8")

    files[meta["opf_path"]] = _update_opf(files[meta["opf_path"]], mode, zh_meta)

    out_dir = Path(out_root)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{common.output_name(zh_meta, slug)}_{mode}.epub"
    _write_epub(out_path, files)
    print(f"wrote {out_path} ({out_path.stat().st_size / 1_048_576:.1f} MB)")
    return out_path


def _write_epub(path: Path, files: dict[str, bytes]) -> None:
    """Write a spec-conformant epub: mimetype first and stored, the rest deflated."""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED
        )
        for name, payload in files.items():
            if name == "mimetype" or name.endswith("/"):
                continue
            archive.writestr(name, payload, compress_type=zipfile.ZIP_DEFLATED)


def main() -> None:
    parser = argparse.ArgumentParser(description="Rebuild a translated epub from a workspace.")
    parser.add_argument("--slug", required=True, help="workspace name")
    parser.add_argument("--mode", required=True, choices=MODES)
    parser.add_argument("--work-root", default="work")
    parser.add_argument("--out-root", default="out")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    run(args.slug, args.mode, args.work_root, args.out_root)


if __name__ == "__main__":
    main()
