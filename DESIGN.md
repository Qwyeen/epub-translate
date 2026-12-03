# epub-translate 设计说明

这份文档记录管道**为什么是现在这个样子**。日常操作流程和翻译规范见 `CLAUDE.md`,
当前翻译进度见 `work/<slug>/progress.md`。

## 做什么

输入一本无 DRM 的英文 epub,产出两个文件:

1. `out/<书名>_zh.epub`:纯中文版,排版、CSS、图片、目录结构和原书一致
2. `out/<书名>_bilingual.epub`:段落级中英对照版,每段原文后紧跟译文

文件名默认取 slug,`meta.zh.json` 的 `filename` 可以改成给人看的名字。

翻译由 Claude Code 在会话中完成,不调 API。这一条决定了整个架构:
流程必须拆成三段,脚本负责提取和回填,中间的翻译是人机交互环节,以文件为交接界面。

```
extract.py   epub  →  work/<slug>/chapters/NNN.json      脚本
    ↓
翻译          NNN.json → NNN.zh.json                     会话内
    ↓
build.py     JSON + source.epub → out/*.epub             脚本
```

外加两道闸门:`check.py`(每章跑,结构校验)和 `consistency.py`(隔几章跑,全书术语)。

## 开发时用的规模

开发时用一本约 13 万词的小说做端到端测试:61 个章节文件(正文加前后置内容)、2536 个可翻译块、
392 个带页码锚点的块,最大的一章 165 块,需要拆两次翻。

真实世界的 epub 经常不合规:那本书的 `mimetype` **不是** zip 第一个条目,且所有条目都是 STORED 未压缩。
build 重新打包时顺带修好了这两点,**不要拿输出的 zip 布局去和源文件 diff**。

## 核心设计决定

### 只改需要改的文件

epub 当作 zip 处理,只改 XHTML、OPF、nav/NCX,其余文件从 `source.epub` 原样拷贝。
不用 ebooklib 重写整本书 —— 那样会丢 CSS 和元数据。

### 块定位逻辑只写一遍

翻译单位是块级元素(`p`、`h1`~`h6`、`li`、`blockquote`、`dt`、`dd`、`figcaption`、`td`、`th`),
每块一个稳定 ID,格式 `c001-s0042`。

定位逻辑放 `src/common.py`,extract 和 build 都从这里 import。两边一旦分叉,
`apply_chapter` 会抛 `block drift` 错误。**改动 `common.py` 的块定位或转义逻辑后必须重跑 extract**
—— 已有的 `NNN.json` 会失效。

### 内联标签直接保留,不做占位符替换

要求译文原样保留标签,`check.py` 校验标签多重集一致。

实测这本书里 `em`/`strong` **一个都没有**,用的是 `i`(475)和 `b`(47),另有 `span` 777 个。
实际清单:`i`、`b`、`em`、`strong`、`a`、`span`、`sup`、`sub`、`code`、`small`、`u`、`br`、`img`。

### 页码锚点抽出来,不交给模型保管

392 个块内部嵌着空的页码锚点:

```html
<span aria-label="page 9" id="page_9" role="doc-pagebreak"/>
```

`nav.xhtml` 里有 399 条 page-list 链接指向这些 id。丢一个就是一条断链(epubcheck 报错 +
阅读器「跳转到页」失效)。让模型在重写后的中文句子里原样保留自闭合锚点,失败率哪怕 2% 也是 7 条断链。

**做法**:extract 时把 `role="doc-pagebreak"` 的元素从 html 里摘掉,完整 HTML 存进记录的
`anchors` 字段;build 时重新插到块的**最前面**(对照版插在原文那一段的最前面,
因为原文是一对中的头)。语义上页边界移到了段首,可接受;
模型完全看不到这些锚点;`check.py` 只需比对 id 集合相等。

### 目录不能按文本匹配,走专用路径

两个原因:

1. 这本书的 `h1` 里没有真标题 —— 里面是装饰用的 `<img>` 加一个装罗马数字的 `<span>`(内容是 `I`),
   而目录里写的是 `Chapter I`。文本匹配匹配不到。
2. 用通用块遍历跑 `nav.xhtml` 会提出 471 个块,其中 399 个是 page-list 的 `<li>`,绝对不能动。

**做法**:按 `href` → spine 文件名建映射;只提取 `nav[epub:type="toc"]` 里的 `<a>` 文本,
写成单独的 `chapters/nav.json`;landmarks 和 page-list 原样不动。`toc.ncx` 按同一份译文同步。

### 没有 nav.xhtml 的书从 NCX 提目录

EPUB 2 的书,以及 calibre 转出来的书,只有 `toc.ncx`,
没有 `nav.xhtml`。读者在阅读器侧边栏看到的目录就是它。`extract.py` 在 `nav_path` 为空时改从
`toc.ncx` 的 `navPoint` 提取,嵌套的 navPoint 一并收进来,条目 id 仍是 `nav-sNNNN`。

**两边的 href 必须先解析成 zip 路径再比对。** nav 里的 href 相对 `nav.xhtml` 所在目录,
NCX 里的 `content/@src` 相对 NCX 所在目录,而这两个位置在多数书里不同 ——
常见的情况是 nav 在 `<isbn>/xhtml/`,NCX 在根目录,直接比字符串一条都对不上
(这个 bug 一直存在,`toc.ncx` 从来没被真正翻译过)。`common.resolve_target` 负责解析,
并保留 fragment:calibre 转出来的书常有 `index_split_055.html#filepos1208380` 和 `#filepos1210067`
这样两条目录指向同一个文件,只有 fragment 能区分。匹配时先试完整 target,再退回裸文件名。

NCX 的 `docTitle` 跟着 OPF 主标题一起改,两边共用 `build.main_title`。

### 对照版不能一律插同类型兄弟节点

给 `<li>` 插一个兄弟 `<li>` 会让 `<ol>` 重新编号;给 `<td>` 插兄弟 `<td>` 会撑坏表格列数。
这本书有 468 个 `li`、135 个 `td`、26 个 `th`。

- `p`、`h1`~`h6`、`blockquote`、`dt`、`dd`、`figcaption`:在**前面**插同类型兄弟节点,`class="src"`
- `li`、`td`、`th`:在元素**内部**摆两个 `<p>`,原文那个带 `class="src"`,不动结构

原文在前、译文在后。译文块保留原书的 class 和 id(内部链接和 `aria-labelledby` 仍然落在译文上),
原文副本是新建的元素,只带 `class="src"`。

追加的 CSS:`.src { font-size: 0.85em; color: #666; margin-top: 1em; margin-bottom: 0.2em; }`
—— 上边距拉开相邻两对,下边距把原文和它的译文黏在一起。

### 装饰性 span 在提取时展平

`span.smallcaps` 的 CSS 是 `text-transform: uppercase; font-size: 0.8em` —— 把每个词的首字母
和其余部分分开排,是纯拉丁字母的排版手法。中文每个字一样大,没有对应概念。保留这些标签
会逼着译文为了凑标签数把句子切碎。全书 120 处。

判定依据是 CSS 而不是类名:

- 展平:`smallcaps`(纯装饰)
- 保留:`underline`(下划线)、`f1`(粗体)、`f2`(斜体)—— 都是表意的
- 保留:`heading_break` / `heading_break1` —— 装章节序号,属于标题版式结构

代价:对照版里的英文原文也会失去 small caps 效果,显示成普通大写。可以接受。

### 跳过清单

`cover.xhtml`、`copyright.xhtml` 默认不翻。出版社的营销页因书而异,用 `extract.py --skip` 传进去。

## 代码结构

```
src/
  common.py        394 行   块定位 + 锚点 + 成品命名(各脚本共用)
  extract.py       278 行   epub → work/<slug>/
  build.py         380 行   work/<slug>/ → out/
  check.py         275 行   对齐、标签、锚点、漏译、epub 过期
  consistency.py   369 行   全书术语一致性
tests/             1239 行  103 个用例
```

Python 3.11+,只依赖 `lxml`(测试用 pytest)。

### work 目录

```
work/<slug>/
  meta.json          slug、书名、作者、语言、OPF/nav/NCX 路径、每章文件名和段数
  meta.zh.json       中文书名和成品文件名(手写,可选)
  source.epub        原文件副本
  chapters/
    001.json         [{"id","tag","html","text","anchors"}]
    001.zh.json      [{"id","html"}]
    nav.json         [{"id","href","text"}]
    nav.zh.json      [{"id","text"}]
  glossary.md        术语表,格式 `English | 中文 | 备注`
  candidates.txt     大写词频,供建术语表时挑专名
  progress.md        每章状态和译注
```

### 记录格式

`chapters/NNN.json` 每项:

```json
{
  "id": "c001-s0042",
  "tag": "p",
  "html": "内部 HTML,已摘除页码锚点、已展平 smallcaps",
  "text": "纯文本,供阅读",
  "anchors": ["<span aria-label=\"page 9\" id=\"page_9\" role=\"doc-pagebreak\"/>"]
}
```

`chapters/NNN.zh.json` 每项 `{"id": "...", "html": "..."}`,id 和顺序与来源完全一致。

## 各脚本行为

### extract.py

1. 解压到内存,读 `META-INF/container.xml` 找到 OPF 路径
2. 解析 OPF,拿 `dc:title`、`dc:creator`、`dc:language`、manifest 和 spine 顺序
3. 按 spine 顺序遍历 XHTML;跳过清单里的文件;`nav.xhtml` 走专用路径
5. 遍历块级元素,跳过:空文本、只有图片、纯数字或页码、已嵌套在另一个待翻块里的元素(只取最外层)
6. `strip_anchors()` 摘出页码锚点
7. 写 `chapters/NNN.json` 和 `meta.json`,原 epub 复制到 `source.epub`
8. 初始化 `progress.md`、空 `glossary.md`、`candidates.txt`
9. 打印统计

重复运行结果逐字节一致。

### build.py

1. 从 `source.epub` 读所有文件
2. 对每个 spine 里的 XHTML:解析后用 `common.py` 同一套逻辑定位块
   - `zh` 模式:锚点 + 译文 HTML 替换块内部内容
   - `bilingual` 模式:替换后按上面的规则把原文插到译文**前面**,`class="src"`,锚点跟着原文走
3. 追加 `.src` CSS
4. 改 OPF:`dc:language` → `zh`;主 `dc:title` → 「中文书名 (原书名)」,副标题直接替换;
   bilingual 模式再加 `[中英对照]`。多个 `dc:title` 靠 `<meta property="title-type">` 区分,
   不靠文档顺序。没有 `meta.zh.json` 就保留英文书名
5. `nav.xhtml` 的 toc 部分和 `toc.ncx` 用 `nav.zh.json` 替换,两边的 href 先解析成 zip 路径再匹配;
   `toc.ncx` 的 `docTitle` 同步改成中文书名;landmarks 和 page-list 不动
6. 打包:`mimetype` 第一个且 STORED,其余 DEFLATED;文件名取 `meta.zh.json` 的
   `filename`,没有就用 slug。`check.py` 的过期提醒按同一个名字找成品,所以规则
   放在 `common.py` 里,两边共用
7. 没有 `.zh.json` 的章节保留英文原样

### check.py(每章)

- 每个 `NNN.json` 的 ID 在 `NNN.zh.json` 里都有对应,反之亦然
- 内联标签多重集一致(原文两个 `<i>`,译文也必须两个)
- 锚点 id 集合一致
- 译文中文字符占比低于阈值的段落标出来(漏译 / 原样抄回)
- 译文与原文长度比例异常的段落标出来(可能截断)
- **过期提醒**:`out/` 里比最新 `.zh.json` 旧的 epub 会被标出来并给出重建命令

最后一条很要紧:翻译只写 JSON,不重建就读不到中文,而症状看起来和「翻译失败」一模一样。

### consistency.py(隔几章)

`check.py` 是结构闸门,对译文质量没有意见。`consistency.py` 管跨章节的用词漂移 ——
长时间批量翻译真正会出的问题。四类检查:

1. **用词漂移**:原文出现术语 T、术语表规定译作 C,但该段译文里没有 C
2. **专名没翻**:译文里还留着拉丁字母的 T
3. **未登记专名**:高频大写词不在术语表里(建议,不影响退出码)
4. **术语表自相矛盾**:一个英文两个中文,或两个英文撞同一个中文

退出码:漂移/未翻/矛盾 → 1。

术语表里 `警长 / 中士` 这种斜杠写法按「任选其一」处理。这个机制同时用来消解误报 ——
比如某个机构名在第三人称叙述里译作「学院」,在第一人称叙述里译作「本院」,两个都对。

对于既是行话又是常用词的条目(比如 `victim`,或者和常用词同形的人名),英文键写成
`victim〔行话〕` 这种形式,使其不参与逐段核对,只作文档保留。这是有意关掉的检查,
备注里写明了原因。

## 明确不做

- 脚注、图片 alt、复杂表格结构:只翻上面列的块级元素,其余原样保留
- 内联标签占位符方案:直接保留标签,出问题再上
- API 模式:预留 `src/translate_api.py` 位置,不实现
- 固定版式(fixed-layout)epub
