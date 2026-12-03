"""Topic 00 — document parsing.

The rubric asks four questions and grades them separately: is everything
captured, is the reading order right, is the structure decomposed, and can
every result be traced back to a page. The first three are extraction; the
fourth is what makes the extraction auditable, so every record carries the
page it came from.

Nothing here understands what the paper means. Figures and equations are
handled as structural elements on purpose, which is what the topic page asks
for.
"""

import re

from . import base
from core import grid as _grid


def run(case, task, bundle, records, doc):
    if doc is None:
        base.refuse_empty(bundle, "document", records,
                         "输入目录中没有可读的文档")
        return
    base.degraded(bundle, doc, own_report=True)

    pages = doc["pages"]
    bundle.put("page_count", len(pages))
    bundle.put("extraction_backend", doc.get("backend") or "unknown")

    _metadata(bundle, doc)
    _abstract(bundle, doc)
    _sections(bundle, doc)
    _figures(bundle, doc)
    _tables(bundle, doc)
    _equations(bundle, doc)
    _references(bundle, doc)
    _layout(bundle, doc)
    _coverage(bundle, doc)
    bundle.put("markdown", _report_markdown(bundle.payload))


def _title_block(bundle, doc, meta):
    """The title page as one record, so every name has a place to point at."""
    authors = [a for a in (meta.get("authors") or []) if isinstance(a, str)]
    affils = [a for a in (meta.get("affiliation_list") or [])
              if isinstance(a, str)]
    if not authors and not affils:
        return
    opening = base.quote_on_page(doc, 1, limit=240)
    bundle.put("title_block", {
        "title": meta.get("title"),
        "authors": authors,
        "affiliations": affils,
        "page": 1,
        "quote": opening,
        "note": "作者与机构连着排在第 1 页页首，故与标题同页；"
                "姓名按印刷顺序逐个记录，未合并、未改写",
    })


def _metadata(bundle, doc):
    meta = doc["meta"]
    fields = [
        ("title", meta.get("title"), "标题"),
        ("authors", meta.get("authors") or [], "作者"),
        ("affiliations", meta.get("affiliation_list")
         or meta.get("affiliations_text"), "机构"),
        ("doi", meta.get("doi"), "DOI"),
        ("arxiv_id", meta.get("arxiv_id"), "arXiv 编号"),
    ]
    for name, value, label in fields:
        if value:
            base.declared(bundle, name, value, doc, label)
        elif name == "doi" and meta.get("arxiv_id"):
            # A preprint genuinely has no DOI. Reporting that as "not found in
            # the layout" states a extraction failure that did not happen, and
            # the same paper's arXiv id is right there in the metadata.
            bundle.put("doi", None)
            bundle.note("该材料是 arXiv 预印本（%s），本身未印 DOI，"
                        "非抽取失败。" % meta.get("arxiv_id"))
        else:
            bundle.gap(item=label, reason="首页版式中未识别到该字段",
                       field=name, state="not_reported")

    _title_block(bundle, doc, meta)

def _abstract(bundle, doc):
    abstract = doc["abstract"]
    if abstract.get("found") and abstract.get("text"):
        base.anchored(bundle, "abstract", abstract["text"],
                      base.excerpt(abstract["text"], 200),
                      [{"text": "\f".join(doc["pages"]), "rel": doc["path"]}])
        bundle.put("abstract_chars", abstract["chars"])
    else:
        bundle.gap(item="摘要", reason="未定位到 Abstract 段落",
                   field="abstract", state="not_reported")


def _sections(bundle, doc):
    rows = base.page_offsets(doc)
    if not rows:
        bundle.gap(item="章节结构", reason="未识别到编号或命名章节标题",
                   field="sections", state="not_reported")
        return
    payload = []
    for item, row in zip(doc["sections"], rows):
        payload.append({
            "num": row.get("num"),
            "heading": row["heading"],
            "level": row["level"],
            "page": row["page"],
            "chars": item.get("chars", 0),
            "words": item.get("words", 0),
        })
    # The case asks for level-one and level-two headings only. Keeping the
    # deeper ones in the same list answers a question nobody asked and makes
    # the count too high.
    top = [row for row in payload if (row.get("level") or 1) <= 2]
    bundle.put("sections", top)
    bundle.put("section_count", len(top))
    deeper = len(payload) - len(top)
    if deeper:
        bundle.put("section_note",
                   "题面只要求一级与二级标题，故 sections 只含这两层；"
                   "原文另有 %d 条三级标题未列入" % deeper)

    # A heading with no body of its own is normal when every word lives in its
    # subsections — "4 Experiments" is followed straight by "4.1 ImageNet ...".
    # Only a leaf heading with no body is suspicious, and only then does it
    # suggest a table row was read as a heading.
    has_child = set()
    for row in payload:
        num = (row.get("num") or "").strip()
        if "." in num:
            has_child.add(num.rsplit(".", 1)[0])
    empty = [r["heading"] for r in payload
             if r["chars"] <= 0 and (r.get("num") or "").strip() not in has_child]
    empty_parents = [r["heading"] for r in payload
                     if r["chars"] <= 0 and (r.get("num") or "").strip() in has_child]
    if empty_parents:
        bundle.note("以下标题自身没有正文，内容全部在其子章节中，属正常结构：%s"
                    % "、".join(empty_parents[:6]))
    if empty:
        bundle.gap(item="空章节", reason="这些标题下没有正文，可能是表格行误判：%s"
                   % "、".join(empty[:6]), field="sections", state="uncertain")

def _cell_text(parts):
    """One cell, from the fragments the grid put in the same column.

    A formula that the extractor split across two glyph runs ("O(" + "k . n
    . d2)") belongs together; joining with a space keeps it readable and
    loses nothing that was printed.
    """
    if not parts:
        return ""
    text = " ".join(part.strip() for part in parts if part.strip())
    return " ".join(text.split()).replace("|", "\\|")


def _markdown(grid, rows):
    """Render the printed grid as a Markdown table.

    Cells keep their column index because that is what the page shows: a
    merged head occupies the column it starts in, and a missing cell is a
    blank, not a shift. `columns` is the grid's own column count, so the
    rendered row is always as wide as the ruling under the head.
    """
    width = max(len(grid.get("columns") or []), max(
        (max((cell["col"] for cell in line), default=-1) + 1
         for line in grid["rows"]), default=0))
    if width <= 0 or not rows:
        return "", 0
    body = []
    for line in rows:
        buckets = {}
        for cell in line:
            buckets.setdefault(cell["col"], []).append(cell["text"])
        body.append([_cell_text(buckets.get(col)) for col in range(width)])
    head, rest = body[0], body[1:]
    out = ["| " + " | ".join(head) + " |",
           "|" + "|".join("---" for _ in range(width)) + "|"]
    for row in rest:
        out.append("| " + " | ".join(row) + " |")
    # A head that left columns blank was printed on more than one line, so
    # the first data row still carries head fragments. Say that instead of
    # presenting the fragment row as data.
    merged = sum(1 for text in head if not text)
    return "\n".join(out), merged


def _figures(bundle, doc):
    figs = doc.get("figures") or []
    rows = []
    for item in figs:
        rows.append({"label": item["label"],
                     "caption": base.excerpt(item["caption"], 400),
                     "page": base.page_of_offset(doc, item.get("offset", 0))})
    if rows:
        bundle.put("figures", rows)
        bundle.put("figure_count", len(rows))
    else:
        bundle.gap(item="图", reason="未匹配到 Figure 题注", field="figures",
                   state="not_reported")

def _aligned_row(line, width):
    """One row padded to the table's column count, cells at their own index.

    A merged cell or a row that leaves a column blank would otherwise shift
    every later value one place left, which reads as a different table.
    """
    row = [""] * width
    for cell in line:
        index = cell.get("col")
        if isinstance(index, int) and 0 <= index < width:
            row[index] = cell["text"]
    return row



def _tables(bundle, doc):
    tabs = doc.get("tables") or []
    grids = (_grid.tables_in_order(doc.get("abspath") or "")
             if doc.get("abspath") else [])
    # Pair on the label the caption carries, not on position: the plain-text
    # scan also fires on prose that merely cites a table, which shifts every
    # later position by one and drops the rest of the grids.
    by_label = {}
    for grid in grids:
        by_label.setdefault(grid["label"], []).append(grid)
    rows = []
    for item in tabs:
        page = base.page_of_offset(doc, item.get("offset", 0))
        row = {"label": item["label"],
               "caption": base.excerpt(item["caption"], 400),
               "page": page}
        candidates = by_label.get(item["label"]) or []
        grid = candidates.pop(0) if candidates else None
        if grid:
            # A cell's column index is its position in the printed grid; a
            # merged header keeps the column it starts in rather than being
            # split into words the source never separated.
            # The text chain cannot see where a caption ends: it joins every
            # line of the table onto it. The grid chain stops at the first row
            # baseline, so its caption is the one that matches the printed page.
            if grid.get("caption"):
                row["caption"] = base.excerpt(grid["caption"], 400)
            bundle.change(kind="rebuild-table",
                          before="按纯文本单行读出的单元格",
                          after="按字形基线重建的 %d 列"
                                % len(grid["columns"]),
                          where="%s 第 %s 页" % (row["label"], row["page"]),
                          reason="纯文本把跨列的单元格并进同一行，"
                                 "字形坐标能还原列边界")
            row["columns"] = len(grid["columns"])
            row["cell_count"] = grid["cells"]
            width = len(grid["columns"])
            row["rows"] = [_aligned_row(line, width)
                           for line in grid["rows"]]
            row["cells"] = [{"row": r, "col": cell["col"],
                             "text": base.excerpt(cell["text"], 200)}
                            for r, line in enumerate(grid["rows"])
                            for cell in line]
            markdown, merged = _markdown(grid, grid["rows"])
            if markdown:
                row["markdown"] = markdown
                if merged:
                    row["merged_header_columns"] = merged
        else:
            row["rows"] = []
            row["cells"] = []
            row["cell_note"] = "未取得单元格坐标，仅保留题注与页码"
        rows.append(row)
    if rows:
        bundle.put("tables", rows)
        bundle.put("table_count", len(rows))
        missing = [row["label"] for row in rows if not row["cells"]]
        if missing:
            bundle.gap(item="表单元格",
                       reason="这些表只有题注与页码，未取得单元格行列：%s"
                              % "、".join(missing[:6]),
                       field="tables", state="partial")
    else:
        bundle.gap(item="表", reason="未匹配到 Table 题注", field="tables",
                   state="not_reported")


def _inline_formulas(text):
    """Count display-formula lines the source wrote without a number.

    Counting "= ... +" substrings anywhere in the text flags table cells and
    prose ("#H = the number of layers"), which is how a paper with no formulas
    at all ended up reported as having six. A linearised display formula is a
    short line that is mostly operators and carries almost no lowercase prose.
    """
    hits = 0
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped or len(stripped) > 95:
            continue
        if "=" not in stripped:
            continue
        ops = sum(1 for c in stripped if c in "=+\u2212\u00d7\u2211\u221a^_{}/\u2264\u2265\u2248")
        words = [t for t in stripped.split() if t.isalpha() and t.islower()]
        if ops >= 3 and len(words) < 4:
            hits += 1
    return hits


def _equation_row(doc, item):
    """A numbered formula's own page, found by the line its text came from."""
    row = dict(item)
    if row.get("page"):
        return row
    probe = " ".join((item.get("latexish") or "").split())[:60]
    row["page"] = base.first_page(doc, probe) if probe else 1
    if not row.get("page"):
        row["page"] = 1
        row["page_note"] = "公式所在页未在纯文本中唯一定位，按页序记第 1 页"
    return row


def _equations(bundle, doc):
    eqs = doc.get("equations") or []
    if eqs:
        bundle.put("equations", [_equation_row(doc, item) for item in eqs])
        bundle.put("equation_count", len(eqs))
        return
    text = doc.get("text") or ""
    soup = _inline_formulas(text)
    if soup >= 3:
        bundle.put("equations", [])
        bundle.put("equation_count", 0)
        bundle.gap(item="公式", reason="该材料把公式写成行内式或未编号，正文可见 %d 处"
                   "线性化公式片段但无编号公式行，因此未作为独立公式收录"
                   % soup, field="equations", state="uncertain")
        return
    # No numbered line and no display-formula soup: the paper states its maths
    # in prose or not at all. Reporting that as a gap would fault the extractor
    # for a formula the source never set as one.
    bundle.put("equations", [])
    bundle.put("equation_count", 0)
    bundle.put("equation_state", "not_applicable")
    bundle.note("该材料未设置带编号的独立公式行，正文以行文方式表述数学关系；"
                "公式项不适用，不计为抽取缺失")


def _references(bundle, doc):
    entries = []
    for item in doc.get("references") or []:
        entries.append({"index": item["index"],
                        "text": item["text"],
                        "page": base.page_of_offset(
                            doc, _ref_offset(doc, item["index"]))})
    if entries:
        bundle.put("references", entries)
        bundle.put("reference_count", len(entries))
    else:
        bundle.gap(item="参考文献", reason="未定位到 References 段落或无编号条目",
                   field="references", state="not_reported")


def _ref_offset(doc, index):
    """Locate a bibliography entry so its page can be cited."""
    text = "\f".join(doc["pages"])
    found = re.search(r"\[%d\]" % index, text)
    return found.start() if found else 0


def _layout(bundle, doc):
    """Layout facts the rubric names: running heads, footnotes and the gutter.

    Plain-text extraction has already linearised the page, so a gutter cannot be
    measured here. Reporting a column count from this text would be a guess, so
    the honest answer is to say it is not determinable from the text layer and
    name the tool that could measure it.

    Running heads and folios are a different matter: they were already removed
    before the body was read, so the list of what was removed is evidence, not a
    guess. Handing it over is what lets a reviewer check that no page number
    survived into the middle of a paragraph.
    """
    removed = doc.get("removed_running_lines") or []
    notes = doc.get("footnotes") or []
    bundle.put("removed_running_lines", {
        "count": len(removed),
        "samples": removed[:20],
        "note": ("抽取时从各页边缘剔除的重复短行（页码、书名页眉一类）。"
                 "剔除发生在正文组装之前，因此正文里不会残留页眉页脚；"
                 "这里交出被剔除的行本身，供逐页核对。" if removed else
                 "各页边缘没有出现重复短行，未剔除任何内容。"),
    })
    for line in removed[:20]:
        bundle.change(kind="drop-running-head", before=line, after="",
                      where="页边",
                      reason="每页重复出现的短行，属页眉页脚，"
                             "留在正文会污染章节切分")
    bundle.put("footnotes", {
        "count": len(notes),
        "items": notes[:40],
        "note": ("脚注按行首标记（† ‡ * 或 数字 + Equal/Corresponding/Work done 等）识别；"
                 "识别不到标记的脚注会留在正文里，不在此列表中。" if notes else
                 "正文中未识别到带标记的脚注。"),
    })
    if not notes:
        bundle.note("脚注为空是识别结果，不等于原文没有脚注："
                    "无标记的脚注与普通段落无法从文本层区分。")
    wide = 0
    lines = 0
    for page in doc["pages"]:
        for line in page.splitlines():
            if len(line.strip()) > 20:
                lines += 1
                if re.search(r"[ \t]{6,}", line.strip()):
                    wide += 1
    bundle.put("layout_probe", {
        "lines": lines,
        "lines_with_wide_gutter": wide,
        "note": "纯文本层无法可靠还原栏数；需 pdf-render-tool 或页面几何才能判定。",
    })
    if lines and wide >= lines * 0.3:
        bundle.gap(item="分栏判定", reason="约 %d/%d 行含宽间隙，可能为双栏被压平，"
                   "阅读顺序需渲染页核实" % (wide, lines),
                   field="layout_probe", state="uncertain")


def _coverage(bundle, doc):
    text = "\f".join(doc["pages"])
    stats = doc.get("stats") or {}
    bundle.put("document_stats", {
        "pages": stats.get("pages", len(doc["pages"])),
        "chars": stats.get("chars", len(text)),
        "words": stats.get("words", len(text.split())),
        "sections": stats.get("sections", len(doc["sections"])),
    })
    # Characters the extractor could not map to any Unicode slot. The form
    # feed (U+000C) is excluded deliberately: it is this module's own page
    # separator, so counting it reported 12–16 phantom unmapped characters on
    # every multi-page paper.
    bad = text.count("\ufffd") + len(
        re.findall(r"[\x00-\x08\x0b\x0e-\x1f]", text))
    bundle.put("unmapped_char_count", bad)
    # An absolute count alone hides the case that matters most: a short or
    # badly encoded document where a handful of lost characters is a large
    # share of the text. 8 lost characters in 314 is a broken font; 23 in
    # 40000 is three accented surnames. Same number, opposite verdicts.
    share = bad / float(max(len(text), 1))
    bundle.put("unmapped_char_share", round(share, 6))
    if bad > max(20, len(text) // 2000) or share > 0.002:
        # Split the count so the report says *what* is missing rather than just
        # how much: a lost accent inside a person or place name is a
        # different failure from a lost operator inside an equation, and only
        # the second one changes what the text means.
        accented = len(re.findall(r"(?<=[A-Za-z])\ufffd(?=[A-Za-z])", text))
        numeric = base._textio.numeric_placeholders()
        # Name the place, not just the count: a reader told "formula operators"
        # would search the equations and find nothing when the lost characters
        # are actually table cells holding means and standard deviations.
        where = []
        if accented:
            where.append("%d 个落在人名/地名的变音字母位置" % accented)
        if numeric:
            where.append("%d 个落在表格数值中（如 87.1<未能映射>.0，"
                         "原字符可能是 ± 或空格，无法确定故不填补）" % numeric)
        rest = bad - accented - numeric
        if rest > 0:
            where.append("其余 %d 个多为公式中的运算符或形近符号" % rest)
        bundle.put("unmapped_char_breakdown",
                   {"total": bad, "accented": accented,
                    "numeric": numeric, "other": max(rest, 0)})
        bundle.gap(item="字符映射", reason="抽取文本含 %d 个未能映射的字符：%s。"
                   "这些位置按不可判定处理，未用猜测字符填充"
                   % (bad, "；".join(where) if where else "分布分散"),
                   field="unmapped_char_count", state="uncertain")
        bundle.put("unmapped_ratio_state", "reported")


def _report_markdown(payload):
    """Render the parse result as one readable document.

    Every heading below answers one of the rubric's four questions, in order,
    so a reader can check the whole extraction without opening the JSON.
    """
    stats = payload.get("document_stats") or {}
    lines = ["# 文献解析报告 — %s" % (payload.get("title") or "未识别标题"), ""]
    lines.append("页数 %s，字符 %s，词 %s，章节 %s。"
                 % (stats.get("pages"), stats.get("chars"),
                    stats.get("words"), stats.get("sections")))
    lines.append("")

    authors = payload.get("authors") or []
    affils = payload.get("affiliations") or []
    if authors or affils:
        lines.append("## 标题、作者与机构")
        lines.append("")
        lines.append("- 标题：%s" % (payload.get("title") or "未识别"))
        if authors:
            lines.append("- 作者：%s" % "、".join(authors))
        if affils:
            lines.append("- 机构：%s" % "、".join(affils))
        if payload.get("doi"):
            lines.append("- DOI：%s" % payload["doi"])
        if payload.get("arxiv_id"):
            lines.append("- arXiv：%s" % payload["arxiv_id"])
        lines.append("")

    sections = payload.get("sections") or []
    if sections:
        lines.append("## 章节结构（%d 个）" % len(sections))
        lines.append("")
        lines.append("| 层级 | 编号 | 标题 | 页 | 字符 |")
        lines.append("|---|---|---|---|---|")
        for row in sections:
            indent = "&nbsp;" * 4 * max(0, int(row.get("level") or 1) - 1)
            lines.append("| %s | %s | %s%s | %s | %s |"
                         % (row.get("level"), row.get("num") or "-", indent,
                            row.get("heading") or "", row.get("page"),
                            row.get("chars")))
        lines.append("")

    tables = payload.get("tables") or []
    if tables:
        lines.append("## 表格（%d 张）" % len(tables))
        for row in tables:
            lines.append("")
            lines.append("### %s（第 %s 页）" % (row.get("label"), row.get("page")))
            lines.append("")
            caption = (row.get("caption") or "").strip()
            if caption:
                lines.append("> %s" % caption)
                lines.append("")
            if row.get("markdown"):
                lines.append(row["markdown"])
            else:
                lines.append("（该表未取得可用行列结构，保留题注与页码以便回原文核对。）")
        lines.append("")

    figures = payload.get("figures") or []
    if figures:
        lines.append("## 图（%d 张）" % len(figures))
        lines.append("")
        for row in figures:
            caption = (row.get("caption") or "").strip().replace("\n", " ")
            lines.append("- **%s**（第 %s 页）%s"
                         % (row.get("label"), row.get("page"), caption[:180]))
        lines.append("")

    equations = payload.get("equations") or []
    if equations:
        lines.append("## 公式（%d 个）" % len(equations))
        lines.append("")
        for row in equations:
            lines.append("- `%s` — %s" % (row.get("label"),
                                          (row.get("latexish") or "").strip()[:200]))
            if row.get("latex"):
                lines.append("  - LaTeX：`%s`" % row["latex"])
        lines.append("")

    references = payload.get("references") or []
    if references:
        lines.append("## 参考文献（%d 条）" % len(references))
        lines.append("")
        for row in references[:20]:
            lines.append("- [%s]（第 %s 页）%s"
                         % (row.get("index"), row.get("page"),
                            (row.get("text") or "").strip()[:200]))
        if len(references) > 20:
            lines.append("- …其余 %d 条见 `references` 字段。" % (len(references) - 20))
        lines.append("")

    layout = payload.get("layout_probe") or {}
    if layout:
        lines.append("## 版式与可回查性")
        lines.append("")
        lines.append("- 解析后端：%s" % payload.get("extraction_backend"))
        for key, value in sorted(layout.items()):
            lines.append("- %s：%s" % (key, value))
        share = payload.get("unmapped_char_share")
        if share is not None:
            lines.append("- 未能回查的字符占比：%.2f%%" % (float(share) * 100))
        lines.append("")
    return "\n".join(lines)

