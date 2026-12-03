# epub-translate

Turn an English EPUB into two Chinese editions: a **Chinese-only** edition and a **paragraph-interleaved bilingual** edition. Both keep the original book's CSS, images, table of contents, and page-list anchors, so they open in any e-reader like the original.

I designed the pipeline around an LLM agent as one component: the agent translates, and deterministic Python scripts on both sides decide what it sees and check everything it writes before it reaches the book. The design question here is that split: what the model is trusted with, what it is not, and how the code catches the model's mistakes.

## Architecture

```
book.epub
   │
   ▼
extract.py   script   blocks get stable ids, page anchors lifted out
   │                  → work/<slug>/chapters/NNN.json
   ▼
agent        Claude   one chapter per pass, rules in CLAUDE.md
   │   ▲              → NNN.zh.json, glossary.md, progress.md
   │   │
   │   └── check.py after every chapter (structure)
   │       consistency.py every few chapters (terminology)
   ▼
build.py     script   translations put back into the original files
                      → out/<name>_zh.epub, out/<name>_bilingual.epub
```

The agent and the scripts hand off through files, never through a live API call. That choice drives the rest of the design:

- **The agent only sees what it can safely change.** `extract.py` splits each chapter into block-level units (`p`, `h1`–`h6`, `li`, `td`, …) with stable ids like `c001-s0042`. Page-break anchors are lifted out before the agent sees the text, and `build.py` puts them back. Decorative `span.smallcaps` markup, which has no meaning in Chinese typography, is flattened. The agent never holds markup that it could silently drop.
- **Block location is written once.** `extract.py` and `build.py` both import it from `common.py`. If the two sides ever disagree, `build` raises a `block drift` error instead of writing a corrupted book.
- **Every chapter passes a structural gate.** `check.py` verifies that ids match one to one, that the multiset of inline tags is the same in source and translation (two `<i>` in, two `<i>` out), that anchor ids are preserved, and it flags blocks that look untranslated or truncated by their CJK ratio and length ratio. It also warns when a built EPUB is older than the newest translation, because "I translated it but the book is still English" looks exactly like a failure.
- **Long runs get a terminology gate.** `consistency.py` catches the drift that appears after hours of batch translation: a glossary term rendered two different ways, a name left in Latin script, frequent capitalized words that never made it into the glossary, and a glossary that contradicts itself.
- **The agent's operating manual is a file.** [`CLAUDE.md`](CLAUDE.md) holds the translation rules (one id in, one id out; keep inline tags; glossary first; no translator's notes in the text) and the per-chapter loop: read the glossary, translate, update the glossary and `progress.md`, run `check.py`, fix, and move on. Chapters over 150 blocks are split into two passes to keep each turn within a reliable working size.

The full design rationale, including the bugs that shaped it, is in [`DESIGN.md`](DESIGN.md) (in Chinese).

## Example

[`examples/jekyll/`](examples/jekyll/) runs the pipeline on *The Strange Case of Dr. Jekyll and Mr. Hyde* (Standard Ebooks edition, public domain). Chapter 1 and the table of contents are translated; the other chapters stay in English, which is how a book looks partway through.

- [`Jekyll_and_Hyde_bilingual.epub`](examples/jekyll/Jekyll_and_Hyde_bilingual.epub) and [`Jekyll_and_Hyde_zh.epub`](examples/jekyll/Jekyll_and_Hyde_zh.epub): the two built editions
- [`workspace/`](examples/jekyll/workspace/): what the agent was given (`003.json`) and what it returned (`003.zh.json`), plus the glossary and the Chinese title

Both gates pass on this chapter: `check.py` confirms 29 of 29 blocks with matching inline markup (every `<abbr>` around "Mr." survives as `<abbr>` around 先生), and `consistency.py` reports no drift against the 15-entry glossary.

![Bilingual edition, chapter 1](examples/jekyll/bilingual-preview.png)

## Usage

Requires Python 3.11+ and `lxml`.

```bash
pip install -r requirements.txt

python src/extract.py path/to/book.epub --slug mybook    # → work/mybook/
# translate work/mybook/chapters/NNN.json → NNN.zh.json with the agent, following CLAUDE.md
python src/check.py --slug mybook --chapter 001          # per chapter
python src/consistency.py --slug mybook                  # every few chapters
python src/build.py --slug mybook --mode zh              # → out/mybook_zh.epub
python src/build.py --slug mybook --mode bilingual       # → out/mybook_bilingual.epub

python -m pytest tests -q
```

Optional `work/<slug>/meta.zh.json` sets the Chinese title and the output file name:

```json
{"title": "化身博士", "filename": "Jekyll_and_Hyde"}
```

## Tests

103 tests run against a small synthetic EPUB built in `tests/conftest.py`, so the suite is fast and contains no book text. They cover identity round trips (source → extract → build with the source as its own "translation" must reproduce the source), anchor survival on partially translated chapters, EPUB 2 books that only have an NCX table of contents, title rewriting in the OPF, and every check in both gates.

## Scope

Only DRM-free EPUBs that you have the right to translate. The tool does not remove DRM. Fixed-layout EPUBs, footnote structures, and image alt text are out of scope; see the end of `DESIGN.md`.

## License

MIT
