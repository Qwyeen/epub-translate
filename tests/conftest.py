"""Synthetic epub fixtures.

The pipeline is exercised against a hand-built minimal epub rather than the
real test book, so the suite stays fast and carries no book content.
"""
import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

CONTAINER = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="content.opf"
 media-type="application/oebps-package+xml"/></rootfiles></container>"""

OPF = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="uid">urn:isbn:1</dc:identifier>
<dc:title>The Test Book</dc:title>
<dc:creator>A Writer</dc:creator>
<dc:language>en</dc:language>
</metadata>
<manifest>
<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
<item id="c1" href="ch01.xhtml" media-type="application/xhtml+xml"/>
<item id="c2" href="ch02.xhtml" media-type="application/xhtml+xml"/>
<item id="cov" href="cover.xhtml" media-type="application/xhtml+xml"/>
<item id="css" href="style.css" media-type="text/css"/>
</manifest>
<spine toc="ncx">
<itemref idref="cov"/>
<itemref idref="c1"/>
<itemref idref="c2"/>
</spine>
</package>"""

CH01 = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><title>One</title><link rel="stylesheet" href="style.css"/></head><body>
<h1 id="c1hd">Chapter One</h1>
<p class="indentf">First <i>italic</i> paragraph.</p>
<p><span aria-label="page 2" id="page_2" role="doc-pagebreak"/>Second paragraph.</p>
<ul><li>A list <b>item</b>.</li></ul>
<table><tr><td>Cell one.</td><td>Cell two.</td></tr></table>
<p><img src="ornament.jpg" alt=""/></p>
</body></html>"""

CH02 = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><title>Two</title></head><body>
<h1>Chapter Two</h1>
<p>Only paragraph.</p>
</body></html>"""

NAV = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><title>Nav</title></head><body>
<nav epub:type="toc"><ol>
<li><a href="ch01.xhtml">Chapter One</a></li>
<li><a href="ch02.xhtml">Chapter Two</a></li>
</ol></nav>
<nav epub:type="page-list" hidden=""><ol>
<li><a href="ch01.xhtml#page_2">2</a></li>
</ol></nav>
</body></html>"""

COVER = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Cover</title></head><body>
<p><img src="cover.jpg" alt=""/></p>
</body></html>"""

NCX = """<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
<docTitle><text>The Test Book</text></docTitle>
<navMap>
<navPoint id="n1" playOrder="1"><navLabel><text>Chapter One</text></navLabel>
<content src="ch01.xhtml"/></navPoint>
<navPoint id="n2" playOrder="2"><navLabel><text>Chapter Two</text></navLabel>
<content src="ch02.xhtml"/></navPoint>
</navMap></ncx>"""


@pytest.fixture
def sample_epub(tmp_path: Path) -> Path:
    """A minimal but structurally realistic epub."""
    path = tmp_path / "sample.epub"
    # Deliberately malformed, as real-world epubs often are: mimetype is not the first entry.
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        z.writestr("content.opf", OPF)
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("cover.xhtml", COVER)
        z.writestr("ch01.xhtml", CH01)
        z.writestr("ch02.xhtml", CH02)
        z.writestr("nav.xhtml", NAV)
        z.writestr("toc.ncx", NCX)
        z.writestr("style.css", "body { margin: 1em; }\n")
        z.writestr("mimetype", "application/epub+zip")
    return path


@pytest.fixture
def identity_workspace(sample_epub: Path, tmp_path: Path):
    """A workspace whose 'translations' are the originals.

    Round-tripping the source through the full pipeline isolates structural
    faults from translation faults: anything that differs is the tooling.
    """
    import extract

    work_root = tmp_path / "work"
    root = extract.run(sample_epub, slug="sample", work_root=work_root)
    for chapter in sorted((root / "chapters").glob("[0-9]*.json")):
        records = json.loads(chapter.read_text(encoding="utf-8"))
        translated = [{"id": r["id"], "html": r["html"]} for r in records]
        chapter.with_suffix(".zh.json").write_text(
            json.dumps(translated, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    nav = json.loads((root / "chapters" / "nav.json").read_text(encoding="utf-8"))
    (root / "chapters" / "nav.zh.json").write_text(
        json.dumps([{"id": e["id"], "text": e["text"]} for e in nav], ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    return work_root
