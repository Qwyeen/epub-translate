"""Shared XHTML parsing and block-location logic.

Both extract.py and build.py import block location from here so that the two
sides of the round trip can never drift apart.
"""

from __future__ import annotations

import json
import logging
import posixpath
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote
from xml.sax.saxutils import escape

from lxml import etree

logger = logging.getLogger(__name__)

XHTML_NS = "http://www.w3.org/1999/xhtml"
EPUB_NS = "http://www.idpf.org/2007/ops"

def local_name(el: etree._Element) -> str | None:
    """Return the namespace-stripped tag name, or None for comments/PIs."""
    if not isinstance(el.tag, str):
        return None
    return etree.QName(el).localname


def parse_xhtml(source: str | bytes) -> etree._Element:
    """Parse an XHTML document into an element tree root.

    Args:
        source: Raw XHTML markup, as text or bytes.

    Returns:
        The root element of the parsed document.

    Raises:
        etree.XMLSyntaxError: When the markup is not well-formed XML.
    """
    if isinstance(source, str):
        source = source.encode("utf-8")
    parser = etree.XMLParser(resolve_entities=False, recover=False)
    return etree.fromstring(source, parser)


def serialize(root: etree._Element) -> str:
    """Serialize an element tree back to an XHTML string."""
    return etree.tostring(root, encoding="unicode")


#: Block-level elements treated as translation units.
BLOCK_TAGS = frozenset(
    {
        "p", "h1", "h2", "h3", "h4", "h5", "h6",
        "li", "blockquote", "dt", "dd", "figcaption", "td", "th",
    }
)

#: Inline elements expected to survive translation unchanged.
INLINE_TAGS = frozenset(
    {"i", "b", "em", "strong", "a", "span", "sup", "sub", "code", "small", "u", "br", "img"}
)

#: Namespaces declared on the document root that lxml re-emits on every
#: serialized fragment. Stripping them keeps inner HTML readable for the
#: translator; content markup inside a body never declares its own.
_INHERITED_NS = re.compile(
    r'\s+xmlns(?::[\w.-]+)?="(?:%s)"'
    % "|".join(re.escape(ns) for ns in (XHTML_NS, EPUB_NS))
)


def _fragment(el: etree._Element) -> str:
    """Serialize an element without the namespace declarations it inherited."""
    markup = etree.tostring(el, encoding="unicode", with_tail=False)
    return _INHERITED_NS.sub("", markup)


def _remove_keeping_tail(el: etree._Element) -> None:
    """Remove an element, merging its tail text into the preceding text node."""
    parent = el.getparent()
    if parent is None:
        return
    tail = el.tail or ""
    previous = el.getprevious()
    if previous is not None:
        previous.tail = (previous.tail or "") + tail
    else:
        parent.text = (parent.text or "") + tail
    el.tail = None
    parent.remove(el)


def find_blocks(root: etree._Element) -> list[etree._Element]:
    """Return outermost block elements that carry translatable text.

    A block nested inside another block (``p`` inside ``li``) is skipped so each
    run of text is claimed exactly once. Blocks whose text is empty or
    whitespace-only -- ornament images, spacer paragraphs -- are skipped too.

    The result is a list, not a generator, on purpose: every caller mutates the
    blocks it gets back, and mutating the tree mid-traversal derails lxml's
    iterator and silently truncates the walk.

    Args:
        root: Root element of a parsed XHTML document.

    Returns:
        Block elements in document order.
    """
    blocks = []
    for el in root.iter():
        if local_name(el) not in BLOCK_TAGS:
            continue
        if any(local_name(a) in BLOCK_TAGS for a in el.iterancestors()):
            continue
        if not "".join(el.itertext()).strip():
            continue
        blocks.append(el)
    return blocks


def strip_anchors(block: etree._Element) -> list[str]:
    """Remove page-break anchors from a block, returning their markup.

    Page-break anchors are empty spans targeted by the nav document's
    ``page-list``. Translation must never see them: a model rewriting the
    sentence around a self-closing tag will eventually drop one, and each loss
    is a dangling nav reference. build.py reinserts them at the block's head.

    Args:
        block: Block element to clean. Mutated in place.

    Returns:
        Serialized markup of each removed anchor, in document order.
    """
    anchors: list[str] = []
    for el in list(block.iter()):
        if el is block or el.get("role") != "doc-pagebreak":
            continue
        anchors.append(_fragment(el).strip())
        _remove_keeping_tail(el)
    return anchors


#: Span classes that carry Latin typography with no Chinese equivalent.
#: ``smallcaps`` is ``text-transform: uppercase; font-size: 0.8em`` -- it splits
#: a word's first letter from its remainder, which cannot survive translation
#: into a script whose characters are all one size. Emphasis classes
#: (underline, bold, italic) are meaning-bearing and are deliberately absent.
DECORATIVE_SPAN_CLASSES = frozenset({"smallcaps"})


def _unwrap(el: etree._Element) -> None:
    """Replace an element with its own contents, preserving surrounding text."""
    parent = el.getparent()
    if parent is None:
        return
    index = parent.index(el)
    text, tail, children = el.text or "", el.tail or "", list(el)
    parent.remove(el)
    for offset, child in enumerate(children):
        parent.insert(index + offset, child)

    if children:
        children[-1].tail = (children[-1].tail or "") + tail
        trailing = text
    else:
        trailing = text + tail
    if index == 0:
        parent.text = (parent.text or "") + trailing
    else:
        previous = parent[index - 1]
        previous.tail = (previous.tail or "") + trailing


def flatten_decorative(block: etree._Element) -> int:
    """Unwrap purely decorative spans, keeping their text and inner markup.

    Args:
        block: Block element to clean. Mutated in place.

    Returns:
        Number of spans unwrapped.
    """
    targets = [
        el
        for el in list(block.iter())
        if el is not block
        and local_name(el) == "span"
        and (el.get("class") or "") in DECORATIVE_SPAN_CLASSES
    ]
    for el in targets:
        _unwrap(el)
    return len(targets)


def parse_fragment(html: str) -> etree._Element:
    """Parse a fragment of inner HTML into a namespaced wrapper element.

    Args:
        html: Inner HTML, without a surrounding block tag.

    Returns:
        A wrapper element whose text and children are the parsed fragment.

    Raises:
        etree.XMLSyntaxError: When the fragment is not well-formed.
    """
    return parse_xhtml(f'<w xmlns="{XHTML_NS}" xmlns:epub="{EPUB_NS}">{html}</w>')


def inner_html(block: etree._Element) -> str:
    """Return a block's inner HTML: its text and children, without its own tag.

    Text and tail values come out of lxml unescaped, so they are escaped here.
    Skipping that lets a literal ``&`` in the prose through verbatim, and the
    stored fragment then fails to parse on the way back in.
    """
    parts = [escape(block.text or "")]
    parts.extend(_fragment(child) + escape(child.tail or "") for child in block)
    return "".join(parts)


def load_zh_meta(work_dir: str | Path) -> dict:
    """Read a workspace's hand-written Chinese metadata, if it has any.

    ``meta.zh.json`` holds the few choices a translator makes once per book --
    the Chinese title, the name to publish under. It is written by hand, so
    unlike ``meta.json`` it survives re-running extract.

    Args:
        work_dir: The ``work/<slug>/`` directory.

    Returns:
        The parsed object, or an empty dict when the file is absent.
    """
    path = Path(work_dir) / "meta.zh.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def output_name(zh_meta: dict, slug: str) -> str:
    """Base name of the finished editions, as in ``<name>_zh.epub``.

    The slug is a workspace handle: short, lowercase, typed on every command
    line. The delivered epub sits in a library beside other books, so
    ``meta.zh.json`` may set a ``filename`` to ship under instead. build writes
    it and check looks for it, so the rule lives here rather than in either.

    Any directory part is dropped, so the field cannot write outside ``out/``.
    """
    name = str(zh_meta.get("filename") or "").strip()
    return Path(name).name or slug


OPF_NS = "http://www.idpf.org/2007/opf"
DC_NS = "http://purl.org/dc/elements/1.1/"
CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"
NCX_NS = "http://www.daisy.org/z3986/2005/ncx/"

@dataclass
class Epub:
    """An epub unpacked into memory, with its package document parsed.

    Attributes:
        path: Source file the package was read from.
        files: Every zip entry, keyed by zip-root path, with bytes verbatim.
        opf_path: Zip-root path of the package document.
        spine: Zip-root paths of the reading-order documents, in order.
        manifest: Manifest item id to zip-root path.
        title: ``dc:title``, or an empty string when absent.
        creator: ``dc:creator``, or an empty string when absent.
        language: ``dc:language``, or an empty string when absent.
        nav_path: Zip-root path of the EPUB 3 nav document, if any.
        ncx_path: Zip-root path of the NCX document, if any.
    """

    path: Path
    files: dict[str, bytes]
    opf_path: str
    spine: list[str]
    manifest: dict[str, str]
    title: str
    creator: str
    language: str
    nav_path: str | None
    ncx_path: str | None

    def read_text(self, zip_path: str) -> str:
        """Decode one entry as UTF-8 text."""
        return self.files[zip_path].decode("utf-8")


def _resolve(base: str, href: str) -> str:
    """Resolve an href relative to the directory holding ``base``."""
    href = unquote(href.split("#", 1)[0])
    base_dir = posixpath.dirname(base)
    return posixpath.normpath(posixpath.join(base_dir, href)) if base_dir else href


def resolve_target(base: str, href: str) -> str:
    """Resolve an href to ``zip/path#fragment`` relative to ``base``.

    The nav document and the NCX sit in different directories in most books,
    so their hrefs only line up once both are resolved to zip paths. The
    fragment is kept because two entries often point into the same document
    and it is the only thing telling them apart.

    Args:
        base: Zip path of the document the href was read from.
        href: Href as written, with or without a fragment.

    Returns:
        The resolved zip path, with ``#fragment`` appended when there was one.
    """
    path, _, fragment = href.partition("#")
    resolved = _resolve(base, path)
    return f"{resolved}#{fragment}" if fragment else resolved


def load_epub(path: str | Path) -> Epub:
    """Read an epub into memory and parse its package document.

    Args:
        path: Path to a non-DRM epub file.

    Returns:
        The parsed package.

    Raises:
        ValueError: When the container or package document is missing or invalid.
    """
    path = Path(path)
    with zipfile.ZipFile(path) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}

    if "META-INF/container.xml" not in files:
        raise ValueError(f"{path.name}: no META-INF/container.xml; not an epub")
    container = parse_xhtml(files["META-INF/container.xml"])
    rootfile = container.find(f".//{{{CONTAINER_NS}}}rootfile")
    if rootfile is None or not rootfile.get("full-path"):
        raise ValueError(f"{path.name}: container.xml names no rootfile")
    opf_path = rootfile.get("full-path")

    if opf_path not in files:
        raise ValueError(f"{path.name}: package document {opf_path} missing from archive")
    opf = parse_xhtml(files[opf_path])

    def meta(tag: str) -> str:
        node = opf.find(f".//{{{DC_NS}}}{tag}")
        return (node.text or "").strip() if node is not None else ""

    manifest: dict[str, str] = {}
    nav_path: str | None = None
    ncx_id: str | None = None
    for item in opf.iterfind(f".//{{{OPF_NS}}}manifest/{{{OPF_NS}}}item"):
        item_id, href = item.get("id"), item.get("href")
        if not item_id or not href:
            continue
        resolved = _resolve(opf_path, href)
        manifest[item_id] = resolved
        if "nav" in (item.get("properties") or "").split():
            nav_path = resolved
        if item.get("media-type") == "application/x-dtbncx+xml":
            ncx_id = item_id

    spine_node = opf.find(f".//{{{OPF_NS}}}spine")
    spine = [
        manifest[ref.get("idref")]
        for ref in (spine_node.iterfind(f"{{{OPF_NS}}}itemref") if spine_node is not None else [])
        if ref.get("idref") in manifest
    ]
    if spine_node is not None and spine_node.get("toc") in manifest:
        ncx_id = spine_node.get("toc")

    return Epub(
        path=path,
        files=files,
        opf_path=opf_path,
        spine=spine,
        manifest=manifest,
        title=meta("title"),
        creator=meta("creator"),
        language=meta("language"),
        nav_path=nav_path,
        ncx_path=manifest.get(ncx_id) if ncx_id else None,
    )
