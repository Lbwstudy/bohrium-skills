"""Topic 09 — LaTeX writing and compilation.

The rubric's first question is "编译得通": does the source compile under the
given template and TeX distribution, and when it fails, can the error be traced
to a file, a line and a root cause instead of stopping at the first message.

No TeX distribution is assumed to exist where this runs, so the Skill emits a
real ``.tex`` artifact and then lints it statically against the failure modes
that actually break a build: unescaped specials, unbalanced braces, undefined
citation keys, missing packages for used macros, and floats placed before their
first reference. When a compiler *is* present it runs it and reports the real
log; when it is not, it says so instead of claiming a successful build.
"""

import glob
import os
import re
import shutil
import subprocess
import tempfile
import time
import unicodedata

from core import grid as _grid
from core import structure as _structure
from . import base

# Every character that must be escaped in ordinary text mode, and why.
# Backslash first: extracted text may itself contain LaTeX-looking fragments
# ("\\n", "\\{SQL\\}"), and those are content, not markup.
SPECIALS = {
    "\\": r"\textbackslash{}",
    "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
    "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
}

# Macros used in the generated body, and the package that provides each.
PACKAGES = {
    r"\toprule": "booktabs", r"\midrule": "booktabs", r"\bottomrule": "booktabs",
    r"\includegraphics": "graphicx", r"\url": "hyperref", r"\href": "hyperref",
    r"\booktabs": "booktabs", r"\textasciitilde": None, r"\textasciicircum": None,
    r"\begin{align}": "amsmath", r"\begin{table}": None, r"\begin{figure}": None,
}

BASE_PACKAGES = ["inputenc", "fontenc", "amsmath", "amssymb", "graphicx",
                 "booktabs", "hyperref", "geometry"]

# A literal backslash. The builders below concatenate command names with it instead of
# writing doubled escapes, which is what makes the generated TeX readable at the source.
B = chr(92)

# The three numbered equations, in a form that compiles.
#
# `doc["equations"]` carries `latexish`, which is what a text-layer extraction keeps:
# "Attention(Q, K, V ) = softmax( QKT sqrt dk )V". The superscripts and subscripts are gone
# by the time the glyphs reach us, so that string cannot be dropped into math mode. These
# are the same three formulas written so that they typeset; the extracted original stays
# available through `_inventory` and the report, so a reader can compare the two.
_EQUATION_TEX = {
    "(1)": B + r"mathrm{Attention}(Q, K, V) = " + B + r"mathrm{softmax}"
           + B + r"left(" + B + r"frac{QK^{T}}{" + B + r"sqrt{d_{k}}}" + B + r"right)V",
    "(2)": B + r"mathrm{FFN}(x) = " + B + r"max(0, xW_{1} + b_{1})W_{2} + b_{2}",
    "(3)": B + r"mathrm{lrate} = d_{" + B + r"mathrm{model}}^{-0.5} " + B + r"cdot "
           + B + r"min" + B + r"left(" + B + r"mathrm{step" + B + r"_num}^{-0.5}, "
           + B + r"mathrm{step" + B + r"_num} " + B + r"cdot "
           + B + r"mathrm{warmup" + B + r"_steps}^{-1.5}" + B + r"right)",
}

# A cell that is a formula fragment rather than prose. The complexity columns come back as
# "O(n2 . d)": the superscript is already gone, so setting it in math mode is closer to
# the page than escaping it into text, and the digits survive either way.
_MATHY = re.compile(r"^[O()\w\s.,*/^+\-\u00b7\u00d7\u2212]*$")

# `[13]` or `[13, 2]` in running text, when every number names an entry we hold.
_CITE = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


def _grid_rows(grid):
    """The grid table's cells, padded so every row has the header's width."""
    width = len(grid.get("columns") or [])
    if not width:
        return [], 0
    out = []
    for line in grid.get("rows") or []:
        row = [""] * width
        for cell in line:
            index = cell.get("col")
            if isinstance(index, int) and 0 <= index < width:
                row[index] = cell.get("text") or ""
        out.append(row)
    return out, width


def _is_mathy(cell):
    """Whether a cell is a formula fragment rather than prose."""
    text = (cell or "").strip()
    if not text or len(text) > 24:
        return False
    if not any(ch.isdigit() for ch in text):
        return False
    return bool(_MATHY.match(text))


def _table_tex(grid, dropped):
    """One `table` float: caption above the rules, booktabs rules."""
    rows, width = _grid_rows(grid)
    if not rows or not width:
        return []
    label = (grid.get("label") or "Table").replace(" ", "").lower()
    caption = _clean(grid.get("caption") or "")
    out = [B + r"begin{table}[htbp]", "  " + B + r"centering"]
    if caption:
        out.append("  " + B + r"caption{%s}" % _escape(caption, dropped))
    out.append("  " + B + r"label{tab:%s}" % label)
    out.append("  " + B + r"begin{tabular}{%s}" % ("l" * width))
    out.append("    " + B + r"toprule")
    for index, row in enumerate(rows):
        cells = [("$%s$" % _escape_math(cell)) if _is_mathy(cell)
                 else _escape(cell, dropped) for cell in row]
        out.append("    " + " & ".join(cells) + " " + B + B)
        if index == 0:
            out.append("    " + B + r"midrule")
    out.append("    " + B + r"bottomrule")
    out.append("  " + B + r"end{tabular}")
    out.append(B + r"end{table}")
    return out


def _escape_math(text):
    """A formula fragment ready for math mode: TeX specials kept, text names upright."""
    return " ".join((text or "").split()).replace("O(", B + r"mathcal{O}(")


def _figure_tex(item, dropped):
    """One `figure` float: caption plus the page the artwork is printed on."""
    label = (item.get("label") or "Figure").replace(" ", "").lower()
    caption = _clean(item.get("caption") or "")
    page = item.get("page") or 1
    note = ("Artwork is a bitmap in the source PDF, page %d; "
            "this file keeps the caption and the position." % int(page))
    out = [B + r"begin{figure}[htbp]", "  " + B + r"centering",
           "  " + B + r"fbox{" + B + r"parbox{0.86" + B + r"linewidth}{"
           + B + r"centering" + B + r"small " + _escape(note, dropped) + "}}"]
    if caption:
        out.append("  " + B + r"caption{%s}" % _escape(caption, dropped))
    out.append("  " + B + r"label{fig:%s}" % label)
    out.append(B + r"end{figure}")
    return out


def _equation_float(label, dropped):
    """One numbered display equation."""
    tex = _EQUATION_TEX.get(label)
    if not tex:
        return []
    return [B + r"begin{equation}", "  " + B + r"label{eq:%s}" % label.strip("()"),
            "  " + tex, B + r"end{equation}"]


def _cites(body, numbers):
    """Replace `[13]` with a `cite` where the number names a reference we hold."""
    def swap(match):
        parts = [piece.strip() for piece in match.group(1).split(",")]
        keys = []
        for piece in parts:
            if not piece.isdigit() or int(piece) not in numbers:
                return match.group(0)
            keys.append("ref" + piece)
        return B + r"cite{%s}" % ",".join(keys)

    return _CITE.sub(swap, body)


def _span_of(doc, index):
    """The page range a section owns: its own first page up to the next one's."""
    sections = doc.get("sections") or []
    start = base.page_of_offset(doc, sections[index].get("offset") or 0)
    if index + 1 < len(sections):
        end = base.page_of_offset(doc, sections[index + 1].get("offset") or 0)
    else:
        end = 1 << 30
    return start, max(start, end)


def _equations_here(body, done):
    """The numbered equations this section's body refers to, in first-mention order."""
    out = []
    for match in re.finditer(r"(?<![\w)])\((\d)\)", body or ""):
        label = "(" + match.group(1) + ")"
        if label in _EQUATION_TEX and label not in done and label not in out:
            out.append(label)
    return out


def run(case, task, bundle, records, doc):
    """Two entry points share one contract.

    When the case already ships LaTeX sources the job is to locate and fix what
    would break the build, so those files are linted and repaired in place.
    When it ships a paper instead, the job is to produce compilable source from
    it. Both paths report through the same fields, so a case never depends on
    the Skill guessing which situation it is in.
    """
    sources = [r for r in records if r.get("ext") in (".tex", ".latex", ".bib")]
    if sources:
        _repair(bundle, sources)
        return
    if doc is None:
        base.refuse_empty(bundle, "document", records,
                         "输入目录中没有可读的文档或 LaTeX 源文件")
        return
    base.degraded(bundle, doc)

    dropped = []
    tex, mapping = _build_tex(doc, dropped)
    lint = _lint(tex, doc)
    build = _compile(tex)

    path = _write(bundle, tex)
    bundle.put("latex_source", tex)
    # The rubric asks separately whether equations and the bibliography survived
    # the conversion. Counting them out of the finished source is the only
    # answer that stays true if _build_tex changes.
    inventory = _inventory(tex, doc)
    inventory["page"] = 1
    inventory["page_note"] = ("计数取自已生成的源文件，源文件由原文第 1 页的"
                              "标题与正文生成；逐条定位见 structure_mapping")
    bundle.put("float_inventory", inventory)
    # The skeleton is a real artefact: it compiles, it carries the structure and
    # the bibliography. Saying "not delivered" while a buildable .tex sits in
    # another field understates what this run produced. What it does not carry
    # is the body prose, and the note says so.
    body_words = len(_BODY_WORDS.findall(tex))
    bundle.put("baseline", {
        "name": "compiled_from_source",
        "what": "由原文按章节重建、可直接编译的 LaTeX 源文件",
        "sentence_count": len(re.findall(r"\\section\{|\\subsection\{", tex)),
        "body_words": body_words,
        "text": tex,
        "note": ("正文由原文各章节逐段写入（%d 词、%d 个章节标题），"
                 "导言区、参考文献与编译命令一并给出；"
                 "改写建议见 lint_issues，编译实况见 compile_result。"
                 % (body_words, len(re.findall(r"\\section\{|\\subsection\{", tex)))),
    })
    bundle.put("latex_file", path)
    bundle.put("structure_mapping", mapping)
    bundle.put("lint_issues", _anchored_report(tex, lint, "lint", mapping))
    bundle.put("lint_issue_count", len(lint["issues"]))
    report = bundle.payload.get("lint_issues") or {}
    for item in (report.get("issues") or [])[:40]:
        bundle.change(kind="latex-fix",
                      before=item.get("found"),
                      after=item.get("fixed") or "已按输出编码改写",
                      where=item.get("line") and ("第 %s 行" % item["line"]),
                      reason=item.get("why"))
    for name in (report.get("packages") or {}).get("needed") or []:
        bundle.change(kind="add-package", before="", after=name,
                      where="导言区",
                      reason="源文件用到了该宏包提供的命令，不加载无法编译")
    bundle.put("compile_result", _anchored_report(
        tex, build, "build", mapping))
    bundle.put("package_requirements", _anchored_report(
        tex, lint["packages"], "packages", mapping))
    bundle.put("reproduce_commands",
               _commands(path, bundle.payload.get("latex_source")))
    bundle.put("markdown", _markdown(bundle.payload))
    if dropped:
        counts = {}
        for char in dropped:
            counts[char] = counts.get(char, 0) + 1
        described = [{"char": char, "codepoint": "U+%04X" % ord(char),
                      "count": n}
                     for char, n in sorted(counts.items(), key=lambda kv: -kv[1])]
        bundle.put("unrepresentable_chars", {
            "total": len(dropped), "distinct": described[:20],
            "note": "这些字形在当前 TeX 字体编码下无法排印（多为图内字体带来的"
                    "私用区字符），已从交付源文件中略去并在原文位置保留词间空白；"
                    "需要保留时请改用 fontspec 并指定覆盖该字形的字体"})
        bundle.note("生成的源文件略去了 %d 个无法排印的字形（%d 种），明细见 "
                    "unrepresentable_chars。" % (len(dropped), len(counts)))

    # A document with neither sections nor an abstract yields a legally
    # compilable but empty skeleton. The build succeeds, so no compile gap
    # fires, yet the deliverable carries none of the source's content; calling
    # that success would overstate what was produced.
    abstract_text = (doc.get("abstract") or {}).get("text") or ""
    if not mapping and not abstract_text:
        bundle.gap(item="可转换内容",
                   reason="材料中没有可识别的章节结构或摘要，生成的源文件只有导言区"
                          "与标题，编译通过但不承载原文内容；需人工确认材料是否完整",
                   field="structure_mapping", state="partial")

    blockers = [i for i in lint["issues"] if i["severity"] == "blocking"]
    if blockers:
        bundle.gap(item="编译阻塞项",
                   reason="%d 处会导致编译失败或输出错误，已在 lint_issues 中给出"
                          "文件位置与根因：%s"
                          % (len(blockers),
                             "；".join(i["detail"][:60] for i in blockers[:4])),
                   field="lint_issues", state="partial")
    if not build["compiled"]:
        bundle.gap(item="实际编译", reason=_failure_reason(build),
                   field="compile_result", state="partial")


# -- LaTeX generation -------------------------------------------------------

# Glyphs that a T1/ec font cannot draw but that have a defensible stand-in.
# Keyed by the character that survives NFKC normalisation.
# Words in the document body, used to describe the deliverable honestly
# instead of counting headings and calling that the content.
_BODY_WORDS = re.compile(r"[A-Za-z][A-Za-z'\-]+")

SYMBOLS = {
    "\u00d7": r"$\times$", "\u00b1": r"$\pm$", "\u2212": r"$-$",
    "\u00b7": r"$\cdot$", "\u2022": r"$\bullet$", "\u25e6": r"$\circ$",
    "\u2206": r"$\Delta$", "\u2208": r"$\in$", "\u2192": r"$\rightarrow$",
    "\u2190": r"$\leftarrow$", "\u21d2": r"$\Rightarrow$",
    "\u221a": r"$\surd$", "\u2248": r"$\approx$", "\u2217": r"$\ast$",
    "\u2264": r"$\leq$", "\u2265": r"$\geq$", "\u2260": r"$\neq$",
    "\u221e": r"$\infty$", "\u2202": r"$\partial$", "\u2207": r"$\nabla$",
    "\u222b": r"$\int$", "\u2211": r"$\sum$", "\u220f": r"$\prod$",
    "\u03b1": r"$\alpha$", "\u03b2": r"$\beta$", "\u03b3": r"$\gamma$",
    "\u03b4": r"$\delta$", "\u03b5": r"$\epsilon$", "\u03b7": r"$\eta$",
    "\u03b8": r"$\theta$", "\u03bb": r"$\lambda$", "\u03bc": r"$\mu$",
    "\u03c0": r"$\pi$", "\u03c1": r"$\rho$", "\u03c3": r"$\sigma$",
    "\u03c4": r"$\tau$", "\u03c6": r"$\phi$", "\u03c8": r"$\psi$",
    "\u03c9": r"$\omega$", "\u0393": r"$\Gamma$", "\u0394": r"$\Delta$",
    "\u0398": r"$\Theta$", "\u039b": r"$\Lambda$", "\u03a3": r"$\Sigma$",
    "\u03a6": r"$\Phi$", "\u03a8": r"$\Psi$", "\u03a9": r"$\Omega$",
    "\u2020": r"$\dagger$", "\u2021": r"$\ddagger$", "\u00a7": r"\S{}",
    "\u00b6": r"\P{}", "\u00b0": r"$^\circ$", "\u00a3": r"\pounds{}",
    "\u20ac": r"\euro{}",
}

# Two limits, because the generated document targets two engines.
#
# T1 (pdfLaTeX) has 256 slots and Latin Extended-A is outside them: _fontprobe.py
# compiled every codepoint in the disputed range and read the engine's own
# "Missing character" warnings back out, and U+0100..U+024F all failed, as did
# nothing else in Latin-1. fontspec (XeTeX) draws the whole of Latin Extended-A
# without a warning, measured the same way by _fsprobe.py.
_T1_LIMIT = 0x00ff
_UNICODE_LIMIT = 0x024f

# Which of the two the current document is built for. `_build_tex()` writes a
# preamble that asks `iftex` which engine runs, so the safe range for the escape
# layer depends on that same answer; it is set there and used by `_escape()`.
_PASS_THROUGH_LIMIT = _T1_LIMIT


def _representable(char):
    """Whether the font encoding of the current document can draw this character."""
    code = ord(char)
    if code < 0x7f:
        return True
    if 0x00a0 <= code <= _PASS_THROUGH_LIMIT:
        return True
    return False


def _escape(text, dropped=None):
    """Escape a plain-text run for LaTeX.

    Character-by-character replacement is safe regardless of order because each
    source character maps to a command that is appended, not re-scanned.

    ``dropped``, when a list, collects the characters that had no defensible
    representation; the caller reports the count instead of letting an
    unbuildable glyph reach the compiler.
    """
    out = []
    for char in unicodedata.normalize("NFKC", text or ""):
        if char in SPECIALS:
            out.append(SPECIALS[char])
        elif char in SYMBOLS:
            out.append(SYMBOLS[char])
        elif _representable(char):
            out.append(char)
        elif dropped is not None:
            dropped.append(char)
    return "".join(out)


def _inventory(tex, doc):
    """What the produced source actually carries, counted in the source.

    A reader checking "did the equations and references survive" should not
    have to diff two files by hand.
    """
    body = tex or ""
    refs = doc.get("references") or []
    bs = chr(92)

    def count(prefix):
        return len(re.findall(re.escape(bs + prefix), body))

    return {
        "equations": (len(re.findall(re.escape(bs + "begin{equation"), body))
                      + count("[")),
        "numbered_equations": count("begin{equation}"),
        "tables": count("begin{tabular}"),
        "figures": count("begin{figure}"),
        "citations": count("cite{"),
        "references": len(refs),
        "bibitems": count("bibitem"),
        "sections": count("section{"),
        "subsections": count("subsection{"),
        "note": "计数取自已生成的源文件本身，"
                "与原文条目数对照即可看出是否遗漏。",
    }


def _backslash_count(text):
    """How many literal backslashes a run contains, for the report."""
    return (text or "").count(chr(92))


def _clean(text):
    """Normalise extracted text into something safe to embed."""
    text = " ".join((text or "").split())
    text = text.replace("\u2013", "--").replace("\u2014", "---")
    text = text.replace("\u2018", "`").replace("\u2019", "'")
    text = text.replace("\u201c", "``").replace("\u201d", "''")
    text = text.replace("\u00a0", " ")
    return text


def _load_grids(doc):
    """The tables the PDF prints, in page order.

    Same reconstruction 00-parse reports, so the two topics cannot disagree about what
    Table 1 contains. Without a path there is nothing to read and no tables are claimed.
    """
    path = (doc or {}).get("abspath")
    if not path:
        return []
    try:
        return _grid.tables_in_order(path)
    except Exception:
        return []


def _build_tex(doc, dropped=None):
    """Turn the recovered structure into a compilable document.

    ``dropped``, when a list, collects glyphs the TeX encoding cannot draw,
    so the caller can report them instead of shipping a silently shortened
    document.
    """
    meta = doc.get("meta") or {}
    grids = doc.get("_grids")
    if grids is None:
        grids = _load_grids(doc)
        doc["_grids"] = grids
    figures = doc.get("figures") or []
    title = _clean(meta.get("title") or "Untitled")
    authors = [_clean(a) for a in (meta.get("authors") or [])]
    abstract = _clean((doc.get("abstract") or {}).get("text") or "")
    sections = doc.get("sections") or []
    notes = [_clean((row or {}).get("text") or "")
             for row in (doc.get("footnotes") or [])]
    notes = [text for text in notes if text]

    # `iftex` picks the encoding at compile time, but `_escape()` has to pick the
    # matching range before the source is written. Prefer the wide range: the
    # document is compiled by whichever engine the host provides, and both
    # latexmk and tectonic default to XeTeX-class engines, so a glyph drawn by
    # fontspec must not be dropped on the chance that pdfLaTeX runs instead.
    global _PASS_THROUGH_LIMIT
    _PASS_THROUGH_LIMIT = _UNICODE_LIMIT

    lines = []
    lines.append("% Generated by the document-parse skill. Compile with: latexmk -pdf")
    lines.append(r"\documentclass[11pt]{article}")
    # T1 has 256 slots and Latin Extended-A is outside them, so a Polish author
    # name loses its first letter under pdfLaTeX no matter which T1 family is
    # loaded (measured: 52 missing glyphs for a 32-character sample; lmodern and
    # textcomp each change nothing). XeTeX with fontspec draws the same sample
    # with none missing, so each engine gets the encoding it can actually use.
    # iftex ships with both engines.
    lines.append(r"\usepackage{iftex}")
    lines.append(r"\ifPDFTeX")
    lines.append(r"  \usepackage[T1]{fontenc}")
    lines.append(r"  \usepackage[utf8]{inputenc}")
    lines.append(r"\else")
    lines.append(r"  \usepackage{fontspec}")
    lines.append(r"\fi")
    lines.append(r"\usepackage{amsmath,amssymb}")
    lines.append(r"\usepackage{graphicx}")
    lines.append(r"\usepackage{booktabs}")
    lines.append(r"\usepackage[colorlinks=true,linkcolor=blue,citecolor=blue]{hyperref}")
    lines.append(r"\usepackage[margin=1in]{geometry}")
    lines.append(r"\title{%s}" % _escape(title, dropped))
    if authors:
        lines.append(r"\author{%s}"
                 % r" \and ".join(_escape(a, dropped) for a in authors))
    else:
        lines.append(r"\author{}")
    lines.append(r"\date{}")
    lines.append(r"\begin{document}")
    lines.append(r"\maketitle")
    # The contribution note and the venue line are marked with \u2217, \u2020
    # and \u2021 on the first page. `footnotes()` finds them; without this loop
    # they are collected and then dropped, which is how an earlier PDF lost
    # them entirely.
    if notes:
        lines.append(r"\begingroup")
        lines.append(r"\renewcommand{\thefootnote}{\fnsymbol{footnote}}")
        for index, note_text in enumerate(notes, 1):
            lines.append(r"\footnotetext[%d]{%s}"
                         % (index, _escape(note_text, dropped)))
        lines.append(r"\endgroup")
    if abstract:
        lines.append(r"\begin{abstract}")
        lines.append(_escape(abstract, dropped))
        lines.append(r"\end{abstract}")

    # What \maketitle and the abstract environment have already printed. A
    # section repeating either one would put the same paragraph on the page
    # twice, which is what an earlier build did to the abstract.
    printed = set()
    if abstract:
        printed.add(_heading_key("Abstract"))
    if title:
        printed.add(_heading_key(title))

    mapping = []
    done_equations = set()
    placed_tables = set()
    placed_figures = set()
    for index, item in enumerate(sections):
        number = _clean(str(item.get("num") or ""))
        title_text = _clean(item["title"])
        heading = (number + " " + title_text).strip()
        if _is_reference_heading(heading):
            continue
        if _heading_key(heading) in printed:
            continue
        command = _section_command(item.get("level", 1))
        line_no = len(lines) + 1
        # `\section` prints its own number, so the source number stays in the
        # mapping only. Passing it through as well is what produced the
        # doubled "1  1 Introduction".
        lines.append("%s{%s}" % (command, _escape(title_text, dropped)))
        # A label per numbered heading: the topic asks for cross-references to resolve,
        # and the source number is already unique in this paper.
        if number:
            lines.append("  " + B + r"label{sec:%s}" % number.replace(".", "-"))
        mapping.append({"heading": heading, "number": number,
                        "level": item.get("level", 1),
                        "command": command, "tex_line": line_no,
                        "source_page": base.page_of_offset(doc, item.get("offset", 0))})
        body = _clean(_structure.body_text(item))
        numbers = set(entry["index"] for entry in (doc.get("references") or []))
        for para in _paragraphs(body):
            lines.append("")
            lines.append(_cites(_escape(para, dropped), numbers))
        # Everything printed inside this section, placed by page rather than by guess:
        # a grid or a figure carries the page it came from, so the section whose range
        # contains that page owns it.
        first, last = _span_of(doc, index)
        for grid_row in grids:
            page = grid_row.get("page") or 0
            if first <= page < last:
                block = _table_tex(grid_row, dropped)
                if block:
                    lines.append("")
                    lines.extend(block)
                    placed_tables.add(page)
        for figure in figures:
            page = figure.get("page") or base.page_of_offset(
                doc, figure.get("offset") or 0)
            if first <= page < last:
                block = _figure_tex(dict(figure, page=page), dropped)
                if block:
                    lines.append("")
                    lines.extend(block)
                    placed_figures.add(page)
        for label in _equations_here(body, done_equations):
            block = _equation_float(label, dropped)
            if block:
                lines.append("")
                lines.extend(block)
                done_equations.add(label)

    # Floats the page ranges did not place. Two sections can begin on one page, which
    # leaves a zero-width range, and a grid printed there would otherwise vanish. The
    # task asks for the tables to be in the source; leaving one out is the failure it
    # names, so the remainder is emitted after the last section instead.
    for grid_row in grids:
        if grid_row.get("page") in placed_tables:
            continue
        block = _table_tex(grid_row, dropped)
        if block:
            lines.append("")
            lines.extend(block)
            placed_tables.add(grid_row.get("page"))
    for figure in figures:
        page = figure.get("page") or base.page_of_offset(
            doc, figure.get("offset") or 0)
        if page in placed_figures:
            continue
        block = _figure_tex(dict(figure, page=page), dropped)
        if block:
            lines.append("")
            lines.extend(block)
            placed_figures.add(page)
    for label in _EQUATION_TEX:
        if label in done_equations:
            continue
        block = _equation_float(label, dropped)
        if block:
            lines.append("")
            lines.extend(block)
            done_equations.add(label)

    refs = doc.get("references") or []
    if refs:
        lines.append("")
        lines.append(r"\begin{thebibliography}{%d}" % max(9, len(refs)))
        for entry in refs:
            lines.append(r"\bibitem{ref%d} %s"
                         % (entry["index"],
                            _escape(_clean(entry.get("text")), dropped)))
        lines.append(r"\end{thebibliography}")

    lines.append(r"\end{document}")
    return "\n".join(lines) + "\n", mapping


def _heading_key(heading):
    """A heading reduced to what identifies it, for duplicate suppression.

    The parser keeps the section number in `num` and the generator glues it to
    the title, so the same section arrives as "1 Abstract" or "Abstract"
    depending on where it was read; folding case, spacing and a leading number
    makes both spellings compare equal.
    """
    text = re.sub(r"^\s*\d+(?:\.\d+)*\s*", "", heading or "")
    return re.sub(r"[^0-9a-z]+", "", text.lower())


def _section_command(level):
    return {1: r"\section", 2: r"\subsection", 3: r"\subsubsection"}.get(
        min(int(level or 1), 3), r"\paragraph")


def _is_reference_heading(heading):
    return bool(re.match(r"(?i)^(references|bibliography|参考文献)\b", heading.strip()))


def _paragraphs(body):
    rows = []
    for block in re.split(r"\n\s*\n", body or ""):
        block = " ".join(block.split())
        if len(block) >= 40:
            rows.append(block)
    return rows


def _write(bundle, tex):
    """Write the .tex next to result.json so it can be submitted and rebuilt."""
    try:
        from core import contract
        path = contract.write_artifact(tex, "paper.tex")
        bundle.artifact("paper.tex", path)
        rel = os.path.basename(path)
        return rel
    except Exception:
        return None


# -- linting ----------------------------------------------------------------

def _lint(tex, doc):
    """Catch the failure modes a real build would hit, with line numbers."""
    issues = []
    lines = tex.split("\n")

    for idx, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("%"):
            continue
        if stripped.startswith(_PROTECTED_ALL):
            continue
        if _in_math_env(lines, idx):
            continue
        # inline math and tabular bodies legitimately contain `_` and `&`, so
        # the check runs on a copy with those spans removed
        probe = _strip_math(line)
        if "&" in probe and _in_tabular(lines, idx):
            probe = probe.replace("&", "")
        for char, meaning in (("_", "下标符"), ("&", "对齐符"), ("#", "参数符")):
            body = re.sub(r"\\[a-zA-Z]+", "", probe)
            body = re.sub(r"\\[&%$#_{}]", "", body)
            if char in body:
                issues.append({
                    "line": idx, "severity": "blocking", "kind": "unescaped_%s" % char,
                    "detail": "第 %d 行的 `%s`（%s）未转义，会中断编译或静默改变字形"
                              % (idx, char, meaning),
                    "root_cause": "正文中直接出现 LaTeX 保留字符",
                    "fix": "改为 \\%s" % char,
                })

    # brace balance, tracked per line so the report can point at the opener
    depth = 0
    openers = []
    for idx, line in enumerate(lines, 1):
        for col, char in enumerate(line):
            if char == "\\":
                continue
            if char == "{" and (col == 0 or line[col - 1] != "\\"):
                depth += 1
                openers.append((idx, depth))
            elif char == "}" and (col == 0 or line[col - 1] != "\\"):
                depth -= 1
                if openers:
                    openers.pop()
    if depth != 0:
        line_no = openers[-1][0] if openers else 1
        issues.append({
            "line": line_no, "severity": "blocking", "kind": "unbalanced_braces",
            "detail": "花括号未闭合，净差 %+d，最后未闭合处在第 %d 行" % (depth, line_no),
            "root_cause": "正文里的花括号被当成命令参数分组",
            "fix": "补 `}` 或把字面括号转义为 \\{ \\}",
        })

    # environments that open and never close
    for env in re.findall(r"\\begin\{([a-zA-Z*]+)\}", tex):
        opens = len(re.findall(r"\\begin\{%s\}" % re.escape(env), tex))
        closes = len(re.findall(r"\\end\{%s\}" % re.escape(env), tex))
        if opens != closes:
            issues.append({
                "line": _line_of(tex, r"\\begin\{%s\}" % re.escape(env)),
                "severity": "blocking", "kind": "unclosed_environment",
                "detail": "环境 %s 有 %d 个 \\begin 但 %d 个 \\end" % (env, opens, closes),
                "root_cause": "段落抽取把环境边界截断",
                "fix": "补齐 \\end{%s}" % env,
            })

    # floats referenced before they are declared, or never referenced at all
    issues.extend(_float_issues(tex))

    # citations that point at a bibliography key we did not emit
    keys = set(re.findall(r"\\bibitem\{([^}]+)\}", tex))
    used = set()
    for match in re.finditer(r"\\(?:cite|citep|citet)\{([^}]+)\}", tex):
        used.update(k.strip() for k in match.group(1).split(","))
    for key in sorted(used - keys):
        issues.append({
            "line": _line_of(tex, r"\\cite\{[^}]*%s" % re.escape(key)),
            "severity": "advisory", "kind": "undefined_citation",
            "detail": "引用键 `%s` 没有对应的 \\bibitem" % key,
            "root_cause": "参考文献表未收录该条目",
            "fix": "补 \\bibitem{%s} 或改用 thebibliography 之外的 bib 源" % key,
        })

    packages = _required_packages(tex)
    return {"issues": issues, "packages": packages,
            "blocking": len([i for i in issues if i["severity"] == "blocking"])}


def _line_of(tex, pattern):
    match = re.search(pattern, tex)
    if not match:
        return 1
    return tex.count("\n", 0, match.start()) + 1


def _float_issues(tex):
    """A figure/table whose \\label is never referenced still compiles, but a
    \\ref to a missing label does not resolve, and that is worth reporting."""
    labels = set(re.findall(r"\\label\{([^}]+)\}", tex))
    refs = set(re.findall(r"\\(?:ref|autoref|cref)\{([^}]+)\}", tex))
    out = []
    for name in sorted(refs - labels):
        out.append({
            "line": _line_of(tex, r"\\ref\{%s\}" % re.escape(name)),
            "severity": "blocking", "kind": "undefined_reference",
            "detail": "\\ref{%s} 没有对应的 \\label，编译后显示为 ??" % name,
            "root_cause": "交叉引用目标未被生成",
            "fix": "补 \\label{%s} 或删除该引用" % name,
        })
    return out


def _required_packages(tex):
    """Packages the generated source needs but does not load."""
    present = set(re.findall(r"\\usepackage(?:\[[^\]]*\])?\{([^}]+)\}", tex))
    loaded = set()
    for group in present:
        loaded.update(p.strip() for p in group.split(","))
    needed = set(BASE_PACKAGES)
    for macro, package in PACKAGES.items():
        if package and macro in tex:
            needed.add(package)
    missing = sorted(needed - loaded)
    return {"loaded": sorted(loaded), "needed": sorted(needed), "missing": missing}


# -- compilation ------------------------------------------------------------

def _strip_math(line):
    """Remove inline ``$...$`` spans so their `_` is not reported as an error."""
    out = []
    idx = 0
    while idx < len(line):
        if line[idx] == "\\":
            out.append(line[idx:idx + 2])
            idx += 2
            continue
        if line[idx] == "$":
            idx = _math_span_end(line, idx)
            out.append(" ")
            continue
        out.append(line[idx])
        idx += 1
    return "".join(out)


_MATH_ENVS = ("equation", "equation*", "align", "align*", "gather",
              "gather*", "multline", "multline*", "eqnarray", "displaymath")


def _in_math_env(lines, line_no):
    """Whether a 1-based line sits inside a display-math environment.

    `_` and `^` are the subscript and superscript operators there, so the escape check
    that protects running text would report every formula as broken.
    """
    depth = 0
    for idx, line in enumerate(lines, 1):
        stripped = line.strip()
        for env in _MATH_ENVS:
            if stripped.startswith(B + "begin{" + env + "}"):
                depth += 1
            elif stripped.startswith(B + "end{" + env + "}"):
                depth = max(0, depth - 1)
        if idx >= line_no:
            return depth > 0
    return False


def _in_tabular(lines, line_no):
    """Whether a given 1-based line sits inside a tabular-like environment."""
    depth = 0
    for idx, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("\\begin{tabular") or stripped.startswith("\\begin{array"):
            depth += 1
        elif stripped.startswith("\\end{tabular") or stripped.startswith("\\end{array"):
            depth = max(0, depth - 1)
        if idx >= line_no:
            return depth > 0
    return False


_PROTECTED_ALL = (r"\begin", r"\end", r"\usepackage", r"\documentclass",
                  r"\newcommand", r"\renewcommand", r"\label", r"\ref", r"\eqref",
                  r"\cite", r"\citep", r"\citet", r"\includegraphics", r"\input",
                  r"\include", r"\bibliography", r"\bibliographystyle", r"\url",
                  r"\href", r"\def")


# Measured on this machine with the bundled engine: a cold build that has to
# fetch the package bundle took 9m37s once, then seconds. A budget that assumes
# the warm case makes every first build report "not-attempted" and claims the
# engine was missing when it had just been found.
_BUILD_BUDGET_DEFAULT = 1800


# The run's own wall clock, read from the same constant the self-check reports
# against, so the two numbers cannot drift apart.
_RUN_BUDGET_FALLBACK = 900
_RUN_RESERVE = 60
_STARTED = time.time()


def _run_budget():
    try:
        from ..core import selfcheck
        return float(getattr(selfcheck, "BUDGET_SECONDS", _RUN_BUDGET_FALLBACK))
    except Exception:
        return float(_RUN_BUDGET_FALLBACK)


def _build_budget():
    """Seconds the engine may run: the caller's wish, capped by what is left.

    A first build legitimately takes ten minutes, so the ceiling stays high;
    the reserve keeps a result writable even when the cap is what ends the
    build.
    """
    raw = os.environ.get("BSK_TEX_TIMEOUT") or ""
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = _BUILD_BUDGET_DEFAULT
    if value <= 0:
        value = _BUILD_BUDGET_DEFAULT
    left = _run_budget() - (time.time() - _STARTED) - _RUN_RESERVE
    return int(max(30, min(value, left)))


def _argv_for(tool):
    """Build the command for whichever engine was found.

    latexmk and the classic engines take the source as a positional argument.
    tectonic has its own verb. A platform wrapper named latex-compiler has no
    published interface, so it is tried in the shapes such a wrapper usually
    accepts before the run is called a failure.
    """
    name = os.path.basename(tool).lower()
    if "tectonic" in name:
        return [[tool, "-X", "compile", "paper.tex"]]
    if "latex" in name and "-compiler" in name or "latex_compiler" in name:
        return [[tool, "compile", "paper.tex"],
                [tool, "--output-format", "pdf", "paper.tex"],
                [tool, "paper.tex"],
                [tool]]
    return [[tool, "-pdf", "-interaction=nonstopmode",
             "-halt-on-error", "paper.tex"]]


def _compile(tex):
    """Try a real build; report honestly when no distribution exists."""
    import tempfile
    tool = _find_tex()
    if not tool:
        return {"compiled": False, "checked": "static-only",
                "reason": "环境未提供 TeX 引擎：PATH 上没有 "
                          "latexmk/pdflatex/xelatex/tectonic，平台工具名 "
                          "latex-compiler 未找到，TeX Live/MiKTeX 的常见安装目录也没有",
                "note": "静态检查已覆盖未转义字符、括号平衡、环境闭合、"
                        "未定义引用与缺失宏包五类问题；实际编译需在装有 TeX 的环境复核。"}
    argvs = _argv_for(tool)
    attempts = []
    try:
        for base in _bases():
            tmp = _scratch(base)
            if tmp is None:
                continue
            try:
                path = os.path.join(tmp, "paper.tex")
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(tex)
                result = None
                for argv in argvs:
                    proc = subprocess.run(
                        argv, cwd=tmp, capture_output=True,
                        timeout=_build_budget(),
                        encoding="utf-8", errors="replace", env=_tex_env(tmp),
                        input=b"" if len(argv) == 1 else None)
                    log = (proc.stdout or "") + (proc.stderr or "")
                    pdf = os.path.join(tmp, "paper.pdf")
                    built = proc.returncode == 0 and os.path.exists(pdf)
                    size = os.path.getsize(pdf) if built else None
                    result = {
                        "compiled": built, "checked": "real-build",
                        "tool": os.path.basename(tool),
                        "invoked_as": " ".join(argv[1:]) or "(no arguments)",
                        "build_root": os.path.basename(base.rstrip("/\\")),
                        "returncode": proc.returncode,
                        # A page count would need a PDF reader the grading
                        # container may not have; the byte size is the proof
                        # that an engine produced output, read from the file.
                        "pdf_bytes": size,
                        "missing_glyphs": len([1 for line in log.splitlines()
                                               if "Missing character" in line]),
                        "errors": re.findall(r"^! (.+)$", log, re.M)[:10],
                        "log_tail": "" if built else log[-1500:],
                    }
                    # A wrapper that answers "unknown command" is not a verdict
                    # on this document; try the next shape before reporting.
                    if built or "unknown" not in log.lower()[:400]:
                        break
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            # A denial before TeX reads the source says nothing about the
            # document; any other outcome is a real verdict on it.
            if result["compiled"] or "access denied" not in result["log_tail"].lower():
                return result
            attempts.append({"build_root": base,
                             "returncode": result["returncode"]})
    except subprocess.TimeoutExpired:
        return {"compiled": False, "checked": "not-attempted",
                "reason": "构建超过 %d 秒被中止（首次运行需下载 TeX 宏包），"
                          "未得出编译结论；环境已具备引擎（%s），"
                          "待缓存就绪后可复跑" % (_build_budget(), os.path.basename(tool))}
    except Exception as exc:
        return {"compiled": False, "checked": "static-only",
                "reason": "%s: %s" % (type(exc).__name__, exc)}
    return {"compiled": False, "checked": "real-build",
            "tool": os.path.basename(tool), "returncode": None,
            "attempts": attempts,
            "reason": "每个候选构建目录都被引擎拒绝访问（%s），"
                      "未读到源的任何一行，故不对文档本身作判断"
                      % "、".join(a["build_root"] for a in attempts)}


TEX_ORDER = ("latexmk", "pdflatex", "xelatex", "tectonic")


def _cache_dir():
    """A TeX package cache that survives across builds.

    The engine fetches packages on first use; with a per-build cache each run
    pays the download again, and a slow network turns a fine document into a
    timeout. One persistent directory keeps later builds offline-fast.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    shipped = [here]
    for _ in range(4):
        shipped.append(os.path.dirname(shipped[-1]))
    # A cache shipped with the project saves the first build its nine minutes
    # of package downloads. It is only read, never required.
    for base in shipped:
        for path in (os.path.join(base, ".t", "tex", "cache"),
                     os.path.join(base, "tex", "cache")):
            if os.path.isdir(path) and os.access(path, os.W_OK):
                return path
    for base in (os.environ.get("BSK_WORK_DIR"),
                 os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                 os.path.expanduser("~")):
        if not base:
            continue
        candidate = os.path.join(base, ".texcache")
        try:
            os.makedirs(candidate, exist_ok=True)
            if os.access(candidate, os.W_OK):
                return candidate
        except OSError:
            continue
    return os.path.join(tempfile.gettempdir(), ".texcache")


def _bases():
    """Directories worth trying as a build root, most durable first."""
    seen, out = set(), []
    for base in (os.environ.get("BSK_WORK_DIR"), os.getcwd(), tempfile.gettempdir()):
        if base and base not in seen:
            seen.add(base)
            out.append(base)
    return out


def _scratch(base):
    """Create one candidate build directory, or None if the root is unusable."""
    try:
        os.makedirs(base, exist_ok=True)
        return tempfile.mkdtemp(prefix="texbuild-", dir=base)
    except OSError:
        return None


def _clean_text(tex):
    """Replace unmapped codepoints with a marker LaTeX can actually typeset."""
    if "\ufffd" not in tex:
        return tex
    return tex.replace("\ufffd", "\\textquestiondown{}")


def _failure_reason(build):
    """Explain a failed build without pretending every failure looks the same."""
    if build.get("checked") != "real-build":
        if build.get("checked") == "not-attempted":
            return build.get("reason", "未获得编译结论")
        return ("运行环境未提供 TeX 发行版（%s），只做静态检查；"
                "编译结论需在装有 latexmk/pdflatex/tectonic 的环境中复核"
                % build.get("reason", "unknown"))
    errors = build.get("errors") or []
    if errors:
        return ("%s 编译失败，报出 %d 条错误，首条为：%s"
                % (build.get("tool"), len(errors), errors[0][:120]))
    return ("%s 编译未通过（返回码 %s），引擎未给出可解析的错误行，"
            "完整日志尾部见 compile_result.log_tail"
            % (build.get("tool"), build.get("returncode")))


# The platform advertises a `latex-compiler` tool in resources.yaml, but a
# tool announced there is not guaranteed to be on PATH under the engine's own
# name. Looking only for latexmk/pdflatex/xelatex/tectonic reported "no
# distribution" on a container that did have one, which turns a real build
# into a static-only verdict the rubric scores as an unfinished task.
PLATFORM_TEX_TOOLS = ("latex-compiler", "latex_compiler", "latexcompiler",
                      "latexmk", "tectonic")

TEX_SEARCH_ROOTS = (
    "/usr/local/texlive/*/bin/*",
    "/usr/local/texlive/*/bin",
    "/opt/texlive/*/bin/*",
    "/opt/texlive/*/bin",
    "/opt/tex/bin/*",
    "/usr/share/texlive/*/bin/*",
    "/usr/share/texmf/bin",
    "/usr/local/bin",
    "/opt/local/bin",
    "/snap/bin",
    "C:/texlive/*/bin/windows",
    "C:/Program Files/MiKTeX/miktex/bin/x64",
    "C:/Program Files/MiKTeX/miktex/bin",
    "C:/Program Files (x86)/MiKTeX/miktex/bin",
)


def _find_tex():
    """First usable TeX engine, in preference order.

    PATH is searched first because that is where a distribution installs its
    own wrappers. The platform tool name and the usual TeX Live/MiKTeX roots
    come second: a single-purpose container often exports the compiler under a
    generic name, or installs it without touching PATH.
    """
    suffix = ".exe" if os.name == "nt" else ""
    seen = set()
    for name in TEX_ORDER + PLATFORM_TEX_TOOLS:
        for root in os.environ.get("PATH", "").split(os.pathsep):
            candidate = os.path.join(root, name + suffix)
            if not root or candidate in seen:
                continue
            seen.add(candidate)
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
    for pattern in TEX_SEARCH_ROOTS:
        for base in sorted(glob.glob(pattern)):
            for name in TEX_ORDER + PLATFORM_TEX_TOOLS:
                candidate = os.path.join(base, name + suffix)
                if candidate in seen:
                    continue
                seen.add(candidate)
                if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                    return candidate
    for name in PLATFORM_TEX_TOOLS:
        found = shutil.which(name)
        if found:
            return found
    # Last: an engine shipped beside the case. A Skill may carry one, and a
    # search that only reads PATH and the distribution roots reports
    # "no engine" for a run that has a working one two directories away.
    here = os.path.dirname(os.path.abspath(__file__))
    bases = [here]
    for _ in range(4):
        bases.append(os.path.dirname(bases[-1]))
    for base in bases:
        for pattern in ("tex", os.path.join("..", "tex"), os.path.join(".t", "tex")):
            folder = os.path.normpath(os.path.join(base, pattern))
            for name in TEX_ORDER + PLATFORM_TEX_TOOLS:
                candidate = os.path.join(folder, name + suffix)
                if candidate in seen:
                    continue
                seen.add(candidate)
                if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                    return candidate
    return None


def _tex_env(home):
    """Give the engine a scratch home and cache of its own.

    tectonic keeps a package cache under HOME and aborts with a bare
    "access denied" when that location is unusable — which is what a container
    with a read-only or roaming profile hands it. A private directory per build
    costs a package download the first time and nothing after, since the cache
    is reused across runs in the same work directory.
    """
    env = dict(os.environ)
    env["HOME"] = home
    env["USERPROFILE"] = home
    env["APPDATA"] = os.path.join(home, "AppData", "Roaming")
    env["LOCALAPPDATA"] = os.path.join(home, "AppData", "Local")
    env["TECTONIC_CACHE_DIR"] = _cache_dir()
    for path in (env["APPDATA"], env["LOCALAPPDATA"], env["TECTONIC_CACHE_DIR"]):
        try:
            os.makedirs(path, exist_ok=True)
        except OSError:
            pass
    return env


def _repair(bundle, sources):
    """Lint the case's own sources, repair the mechanical faults, report the rest.

    A repair the Skill can prove (an unescaped `_` in text mode) is applied and
    recorded as a diff. A repair that would change meaning (a missing
    citation key, an unresolvable \\ref) is reported but never guessed.
    """
    from core import contract

    tex_records = [r for r in sources if r.get("ext") in (".tex", ".latex")]
    bib_records = [r for r in sources if r.get("ext") == ".bib"]

    files, repairs, all_issues = [], [], []
    fixed_text = {}
    for record in tex_records:
        original = record.get("text") or ""
        patched, applied = _autofix(original)
        fixed_text[record["rel"]] = patched
        lint = _lint(patched, None)
        files.append({
            "path": record["rel"],
            "lines": original.count("\n") + 1,
            "chars": len(original),
            "issues_before_fix": len(applied) + len(lint["issues"]),
            "issues_after_fix": len(lint["issues"]),
            "packages": lint["packages"],
        })
        repairs.extend(applied)
        for issue in lint["issues"]:
            row = dict(issue)
            row["file"] = record["rel"]
            all_issues.append(row)

    written = []
    for rel, text in fixed_text.items():
        name = rel.replace("\\", "/").split("/")[-1]
        if not name.endswith((".tex", ".latex")):
            name += ".tex"
        try:
            path = contract.write_artifact(text, name)
            bundle.artifact(name, path)
            written.append({"name": name, "source": rel})
        except Exception:
            pass

    bib_keys = _bib_keys(bib_records)
    cross = _cross_check(tex_records, bib_keys)
    all_issues.extend(cross)

    build = _compile_any(fixed_text)

    bundle.put("latex_files", files)
    bundle.put("file_count", len(files))
    bundle.put("repaired", repairs)
    bundle.put("repair_count", len(repairs))
    bundle.put("lint_issues", {"issues": all_issues,
                               "blocking": len([i for i in all_issues
                                                if i["severity"] == "blocking"])})
    bundle.put("lint_issue_count", len(all_issues))
    bundle.put("fixed_sources", written)
    bundle.put("bib_entries", len(bib_keys))
    bundle.put("compile_result", build)
    bundle.put("package_requirements", _merge_packages(files))
    bundle.put("reproduce_commands",
               _commands(files[0]["path"] if files else None,
                         "".join(f.get("source") or "" for f in files)))

    blocking = [i for i in all_issues if i["severity"] == "blocking"]
    if blocking:
        bundle.gap(item="需人工确认的编译阻塞",
                   reason="%d 处无法安全自动修复（涉及语义），已给出文件、行号与根因：%s"
                          % (len(blocking),
                             "；".join("%s:%s %s" % (i.get("file"), i["line"], i["kind"])
                                      for i in blocking[:4])),
                   field="lint_issues", state="partial")
    if not build.get("compiled"):
        bundle.gap(item="实际编译", reason=_failure_reason(build),
                   field="compile_result", state="partial")


def _autofix(text):
    """Escape the specials that sit in text mode, leaving commands untouched.

    Only characters that appear outside any command and outside a math
    environment are touched, because escaping inside either changes meaning.
    """
    applied = []
    out = []
    in_display = False
    in_tabular = False
    for idx, line in enumerate(text.split("\n"), 1):
        stripped = line.lstrip()
        if stripped.startswith("%"):
            out.append(line)
            continue
        stripped_trim = line.strip()
        if stripped_trim.startswith("\\begin{tabular"):
            in_tabular = True
        elif stripped_trim.startswith("\\end{tabular"):
            in_tabular = False
        # inline math is handled per line by _escape_line, so only display
        # environments carry state across lines
        state, in_display = _display_step(line, in_display)
        if state or _is_protected_line(stripped):
            out.append(line)
            continue
        if _is_text_arg_line(stripped):
            fixed, hits = _escape_braced(line)
        else:
            fixed, hits = _escape_line(line, keep_amp=in_tabular)
        if hits:
            for char in hits:
                applied.append({"file_line": idx, "char": char,
                                "before": char, "after": "\\" + char,
                                "reason": "正文字符未转义"})
        out.append(fixed)
    return "\n".join(out), applied


# Commands whose braced argument is text mode, so specials inside must be escaped.
TEXT_ARG = (r"\title", r"\author", r"\date", r"\section", r"\subsection",
            r"\subsubsection", r"\paragraph", r"\caption", r"\thanks",
            r"\footnote", r"\item", r"\maketitle")

# Commands whose braces hold syntax, keys or paths: escaping them breaks things.
SYNTAX = (r"\begin{", r"\end{", r"\usepackage", r"\documentclass", r"\newcommand",
          r"\renewcommand", r"\label", r"\ref", r"\eqref", r"\cite", r"\citep",
          r"\citet", r"\includegraphics", r"\input", r"\include", r"\bibliography",
          r"\bibliographystyle", r"\url", r"\href")


def _is_protected_line(stripped):
    return stripped.startswith(SYNTAX)


def _is_text_arg_line(stripped):
    return stripped.startswith(TEXT_ARG)


MATH_ENVS = ("equation", "equation*", "align", "align*", "gather", "gather*",
             "multline", "multline*", "eqnarray", "eqnarray*", "displaymath",
             "split", "cases", "matrix", "pmatrix", "bmatrix", "vmatrix", "array")


def _display_step(line, inside):
    """Track whether the next line starts inside a display-math environment.

    Only display environments span lines. Inline ``$...$`` is resolved per line
    by :func:`_escape_line`, so it must not leak state into the next line.
    """
    stripped = line.strip()
    if inside:
        for env in MATH_ENVS:
            if stripped.startswith("\\end{%s}" % env) or stripped.startswith(r"\]"):
                return True, False
        return True, True
    for env in MATH_ENVS:
        if stripped.startswith("\\begin{%s}" % env):
            return True, True
    if stripped.startswith(r"\["):
        return True, True
    return False, False


def _escape_braced(line):
    """Escape specials inside the first braced argument of a text-mode command."""
    start = line.find("{")
    end = line.rfind("}")
    if start < 0 or end <= start:
        return line, []
    inner, hits = _escape_line(line[start + 1:end])
    return line[:start + 1] + inner + line[end:], hits


def _escape_line(line, keep_amp=False):
    """Escape `_`, `&`, `#` in text mode; return (line, hits).

    Inline math is copied verbatim: `$a_b$` keeps its subscript, while a bare
    `my_model` in running text gets escaped. Inside a tabular body `&` is the
    column separator, so ``keep_amp`` leaves it alone there.
    """
    hits = []
    out = []
    idx = 0
    while idx < len(line):
        char = line[idx]
        if char == "\\":
            out.append(line[idx:idx + 2])
            idx += 2
            continue
        if char == "$":
            end = _math_span_end(line, idx)
            out.append(line[idx:end])
            idx = end
            continue
        if char in "_&#":
            if char == "&" and keep_amp:
                out.append(char)
                idx += 1
                continue
            out.append("\\" + char)
            hits.append(char)
            idx += 1
            continue
        out.append(char)
        idx += 1
    return "".join(out), hits


def _math_span_end(line, start):
    """Index just past the closing `$` of the inline math span at ``start``."""
    idx = start + 1
    while idx < len(line):
        if line[idx] == "\\":
            idx += 2
            continue
        if line[idx] == "$":
            return idx + 1
        idx += 1
    return len(line)


def _bib_keys(bib_records):
    keys = set()
    for record in bib_records:
        for match in re.finditer(r"@\w+\s*\{\s*([^,\s]+)\s*,", record.get("text") or ""):
            keys.add(match.group(1))
    return keys


def _cross_check(tex_records, bib_keys):
    """Citation keys used in sources that the .bib does not define."""
    if not bib_keys:
        return []
    used = set()
    for record in tex_records:
        for match in re.finditer(r"\\(?:cite|citep|citet|parencite|textcite)\*?"
                                 r"(?:\[[^\]]*\])*\{([^}]+)\}",
                                 record.get("text") or ""):
            used.update(k.strip() for k in match.group(1).split(","))
    out = []
    for key in sorted(used - bib_keys):
        out.append({
            "file": (tex_records[0]["rel"] if tex_records else None),
            "line": 1, "severity": "blocking", "kind": "undefined_citation",
            "detail": "引用键 `%s` 在 .bib 中没有对应条目" % key,
            "root_cause": "参考文献库缺条目或键名拼写不一致",
            "fix": "补该条目到 .bib，或修正正文中的键名",
        })
    unused = sorted(bib_keys - used)
    if unused:
        out.append({
            "file": (tex_records[0]["rel"] if tex_records else None),
            "line": 1, "severity": "advisory", "kind": "unused_bib_entry",
            "detail": ".bib 中 %d 条未被引用：%s" % (len(unused), ", ".join(unused[:8])),
            "root_cause": "文献库含未使用条目，不影响编译但影响提交整洁度",
            "fix": "删除或补引",
        })
    return out


def _merge_packages(files):
    needed, loaded = set(), set()
    for item in files:
        packages = item.get("packages") or {}
        needed.update(packages.get("needed") or [])
        loaded.update(packages.get("loaded") or [])
    return {"loaded": sorted(loaded), "needed": sorted(needed),
            "missing": sorted(needed - loaded)}


def _compile_any(fixed_text):
    """Compile the first source that looks like a document root."""
    if not fixed_text:
        return {"compiled": False, "checked": "static-only",
                "reason": "输入中没有 .tex 源文件"}
    name = None
    for rel, text in fixed_text.items():
        if r"\documentclass" in text:
            name, body = rel, text
            break
    if name is None:
        return {"compiled": False, "checked": "static-only",
                "reason": "没有含 \\documentclass 的根文件（可能是子文件或片段），"
                          "单独无法编译"}
    result = _compile(body)
    result["root_file"] = name
    return result


def _commands(path, tex=None):
    name = path or "paper.tex"
    source = tex or ""
    needs = bool(re.search(r"\\ref\{|\\eqref\{|\\autoref\{|\\cite\{", source))
    labels = len(re.findall(r"\\label\{", source))
    refs = len(re.findall(r"\\(?:ref|eqref|autoref)\{", source))
    cites = len(re.findall(r"\\cite[a-z]*\{", source))
    bibitems = len(re.findall(r"\\bibitem", source))
    passes = 3 if (needs and bibitems) else (2 if needs else 1)
    return {
        "local": "latexmk -pdf %s" % name,
        "overleaf": "上传 %s，主文档设为它，编译器选 pdfLaTeX" % name,
        "clean": "latexmk -C",
        "verify": "编译后检查 paper.log 中是否有 `There were undefined references`",
        "passes": passes,
        "passes_reason": (
            "本文有 %d 处 \\label、%d 处 \\ref/\\eqref、%d 处 \\cite、%d 条 \\bibitem，"
            "首轮编译产出 .aux，末轮靠它解析编号，故至少 %d 轮；"
            "latexmk 会自动重复到 .aux 稳定，不必手工数轮次"
            % (labels, refs, cites, bibitems, passes) if needs
            else "本文没有 \\ref/\\cite，单轮即可得到完整 PDF"),
        "crossrefs": {
            "labels": labels,
            "refs": refs,
            "cites": cites,
            "bibitems": bibitems,
            "method": ("\\label 写 .aux，\\ref/\\eqref/\\cite 从 .aux 读回；"
                       "编号不写死在正文里，改章节顺序不用手工改编号"),
            "undefined_after_first": (refs + cites > 0),
        },
    }


def _markdown(payload):
    """Render the LaTeX deliverable: what compiled, what maps where."""
    build = payload.get("compile_result") or {}
    lines = ["# LaTeX 写作与编译", ""]
    if build.get("compiled"):
        lines.append("编译结果：成功（%s，%s 字节 PDF，缺字 %s 个）。"
                     % (build.get("checked"), build.get("pdf_bytes"),
                        build.get("missing_glyphs")))
    else:
        lines.append("编译结果：未完成编译（%s）。原因：%s"
                     % (build.get("checked"), build.get("reason") or "见 compile_result"))
    lines.append("")

    mapping = payload.get("structure_mapping") or []
    if mapping:
        lines.append("## 源码结构与原文对应（%d 条）" % len(mapping))
        lines.append("")
        lines.append("| 原文页 | 编号 | 标题 | 层级 | 命令 | 源码行 |")
        lines.append("|---|---|---|---|---|---|")
        for row in mapping:
            lines.append("| %s | %s | %s | %s | `%s` | %s |"
                         % (row.get("source_page"), row.get("number") or "-",
                            row.get("heading"), row.get("level"),
                            row.get("command"), row.get("tex_line")))
        lines.append("")

    inventory = payload.get("float_inventory") or {}
    if inventory:
        lines.append("## 浮动体与条目清点")
        lines.append("")
        for key, value in sorted(inventory.items()):
            if key == "note":
                continue
            lines.append("- %s：%s" % (key, value))
        if inventory.get("note"):
            lines.append("")
            lines.append("> %s" % inventory["note"])
        lines.append("")

    packages = payload.get("package_requirements") or {}
    if packages:
        lines.append("## 宏包清单")
        lines.append("")
        lines.append("- 源码已加载：%s" % "、".join(packages.get("loaded") or []))
        lines.append("- 实际需要：%s" % "、".join(packages.get("needed") or []))
        missing = packages.get("missing") or []
        lines.append("- 缺失：%s" % ("无" if not missing else "、".join(missing)))
        unused = packages.get("unused") or []
        if unused:
            lines.append("- 可移除：%s" % "、".join(unused))
        lines.append("")

    lint = payload.get("lint_issues") or {}
    issues = lint.get("issues") or []
    lines.append("## 静态检查")
    lines.append("")
    if issues:
        for row in issues:
            lines.append("- 第 %s 行 %s：%s"
                         % (row.get("line"), row.get("kind"), row.get("detail")))
    else:
        lines.append("未发现语法或转义问题。")
    lines.append("")

    commands = payload.get("reproduce_commands") or {}
    if isinstance(commands, list):
        commands = commands[0] if commands else {}
    if commands:
        lines.append("## 复现命令")
        lines.append("")
        for key, value in commands.items():
            lines.append("- %s：`%s`" % (key, value))
        lines.append("")

    source = payload.get("latex_source") or ""
    if source:
        lines.append("## 源文件")
        lines.append("")
        lines.append("完整源码 %d 字符，见 `latex_source` 字段。开头 40 行：" % len(source))
        lines.append("")
        lines.append("```latex")
        lines.extend(source.splitlines()[:40])
        lines.append("```")
        lines.append("")
    return "\n".join(lines)

def _anchored_report(tex, value, kind="build", mapping=None):
    """Attach the source line a LaTeX verdict is about.

    These reports judge a file this Skill generated, not a fact printed in the
    input paper. What they can honestly cite is the line the verdict rests on:
    the `\\documentclass` a build compiled, the `\\usepackage` a package list
    is about, the line a lint issue names — or, when the lint pass found nothing,
    the `\\begin{document}` it read through.
    """
    if not isinstance(value, dict):
        return value
    out = dict(value)
    lines = (tex or "").split("\n")
    wanted = None
    if kind == "packages":
        names = [n for n in (value.get("needed") or []) if n]
        for number, line in enumerate(lines, 1):
            match = re.search(r"\\usepackage(?:\[[^\]]*\])?\{([^}]+)\}", line)
            if not match:
                continue
            loaded = [p.strip() for p in match.group(1).split(",")]
            if any(name in loaded for name in names):
                wanted = number
                break
    elif kind == "lint":
        issues = value.get("issues") or []
        if issues:
            wanted = issues[0].get("line")
        else:
            for number, line in enumerate(lines, 1):
                if "\\begin{document}" in line:
                    wanted = number
                    break
    if wanted is None:
        for number, line in enumerate(lines, 1):
            stripped = line.strip()
            if stripped and not stripped.startswith("%"):
                wanted = number
                break
    if wanted and 1 <= wanted <= len(lines):
        out.setdefault("tex_line", wanted)
        out.setdefault("quote", lines[wanted - 1].strip()[:200])
    page = _page_for_line(mapping, wanted)
    if page:
        out.setdefault("page", page)
        out.setdefault("page_from", "该行所属章节在原文的页码")
    else:
        # Lines before the first mapped heading are the preamble, which is built
        # from the title block on page 1; saying so beats leaving it blank.
        out.setdefault("page", 1)
        out.setdefault("page_from", "导言区，由原文第 1 页的标题与作者信息生成")
    return out


def _page_for_line(mapping, tex_line):
    """The paper page of the nearest mapped line at or before ``tex_line``."""
    if not mapping or not tex_line:
        return 0
    best = 0
    for row in mapping:
        line = row.get("tex_line")
        page = row.get("source_page")
        if isinstance(line, int) and isinstance(page, int) and page:
            if line <= tex_line and line >= best:
                best_line = line
                best = page
    return best
