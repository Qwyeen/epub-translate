# epub-translate

英文 epub 翻译成中文,产出纯中文版和中英对照版。设计说明见 `DESIGN.md`,进度见 `work/<slug>/progress.md`。

## 翻译规范

- 目标读者是中文母语者,译文要自然流畅,不要翻译腔。忠实原意优先于字面对应。
- 严格按段翻译:一个 id 对应一个译文,不合并相邻段,不拆分长段,不增删段落。
- 内联 HTML 标签(`i`、`b`、`a`、`span`、`sup`、`code` 等)原样保留,只翻译标签之间的文本。
  标签的数量和嵌套关系必须和原文一致。
- **不要写 `role="doc-pagebreak"` 的元素**。页码锚点已经由 extract 摘走,build 会自动放回。
- **不要写 `class="smallcaps"` 的 span**。这是拉丁字母的小型大写排版,中文没有对应概念,
  extract 已经展平。`underline` / `f1` / `f2` 是表意的,必须原样保留。
- 术语以 `work/<slug>/glossary.md` 为准。翻译前必读;遇到表里没有的人名、地名、专有概念,
  先加进去再使用,格式为 `English | 中文 | 备注`。
- 人名默认音译,已有通行译名的用通行译名。书名、作品名用书名号。
- 引号用中文引号“”,省略号用……,破折号不要用,改用逗号、句号或括号。
- 标题(`h1`~`h6`)译文简洁,不加多余的词。
- 代码块、URL、数学公式、专有缩写(API、GPU 等)保持原样。
- 不确定的地方按最合理的理解翻译,并在 `progress.md` 该章下面留一行备注,不要在译文里加译者注。

## 输出格式

`chapters/NNN.zh.json` 是一个数组,每项 `{"id": "...", "html": "..."}`,
id 和顺序与 `NNN.json` 完全一致。

`chapters/nav.zh.json` 每项 `{"id": "...", "text": "..."}`,目录标题用纯文本。

`meta.zh.json` 放中文书名和成品文件名,
`{"title": "...", "subtitle": "...", "filename": "..."}`,三个字段都可选。
build 会把主标题写成「中文书名 (原书名)」,副标题直接替换;没有这个文件就保留英文书名。
`filename` 决定 `out/` 里的文件叫什么(`<filename>_zh.epub`),不填就用 slug ——
slug 是命令行用的短名,成品文件是给人看的,两者不必相同。

## 每章流程

1. 读 `glossary.md` 和 `chapters/NNN.json`
2. 翻译,写 `chapters/NNN.zh.json`
3. 更新 `glossary.md` 和 `progress.md`
4. 跑 `.venv/bin/python src/check.py --slug <slug> --chapter NNN`,有报错就修
5. **翻译只写 JSON,不生成 epub。** 必须再跑一次 `build.py` 才能读到中文书。
   check.py 会在输出末尾提醒哪个 epub 过期了。

段数超过 150 的章分两次翻。

**每翻几章跑一次** `consistency.py`:它查的是 `check.py` 管不到的东西 ——
同一个名字在不同章节译法不一致、专名漏登记、术语表自相矛盾。
报出来的「未登记专名」是建议,不是错误,自己判断哪些该进术语表。

## 命令

```bash
.venv/bin/python src/extract.py Data/xxx.epub --slug mybook
.venv/bin/python src/consistency.py --slug mybook   # 全书术语一致性,隔几章跑一次
.venv/bin/python src/check.py  --slug mybook --chapter 006
.venv/bin/python src/check.py  --slug mybook --chapter nav   # 目录标题
.venv/bin/python src/build.py  --slug mybook --mode zh
.venv/bin/python src/build.py  --slug mybook --mode bilingual
.venv/bin/python -m pytest tests/ -q
```

## 代码约定

- Python 3.11+,只依赖 lxml(测试用 pytest)
- 块元素定位逻辑只写一遍,放 `src/common.py`,extract 和 build 都从这里 import。
  两边一旦分叉,`apply_chapter` 会抛 `block drift` 错误。
- 不要用 ebooklib 重写整本 epub,只改需要改的文件,其余从 `source.epub` 原样拷贝
- 改动 `common.py` 的块定位或转义逻辑后,必须重跑 extract —— 已有的 `NNN.json` 会失效
