"""Contract-field autofill.

The platform hands each case its own ``output_contract`` and does not publish
its shape, so a Skill that hard-codes field names silently ships half-empty
results when the schema differs. This module maps *any* requested field name
onto real material-derived content, so an unfamiliar schema still gets answers
instead of placeholders.

It is a lookup, not a guess: a name that matches nothing stays a placeholder
and is reported as not_reported.
"""

import re

_NORM = re.compile(r"[^a-z0-9]+")


def _norm(name):
    return _NORM.sub("", str(name or "").lower())


def _walk(obj, *keys):
    for key in keys:
        if isinstance(obj, dict) and key in obj:
            return obj[key]
    return None


def _pages_text(doc):
    return "\f".join(doc.get("pages") or [])


def _quote_rows(doc, limit=12):
    """Verbatim sentence-sized quotes, each with its page."""
    text = _pages_text(doc)
    sentences = re.split(r"(?<=[.!?])\s+", text)
    rows = []
    page_starts = [0]
    running = 0
    for page in doc.get("pages") or []:
        running += len(page) + 1
        page_starts.append(running)
    for sentence in sentences:
        body = " ".join(sentence.split())
        if len(body) < 60 or len(body) > 400:
            continue
        pos = text.find(body[:60])
        page = 1
        for idx, start in enumerate(page_starts):
            if pos >= start:
                page = idx + 1
            else:
                break
        rows.append({"quote": body, "page": page})
        if len(rows) >= limit:
            break
    return rows


def _citation_numbers(doc):
    """Distinct bracketed citation numbers appearing in the body text.

    Brackets also carry measurements ("shorter side randomly sampled in
    [256, 480]"), so numbers beyond the size of the reference list are excluded:
    a paper cannot cite source 480 when it lists 50.
    """
    text = _pages_text(doc)
    known = len(doc.get("references") or [])
    ceiling = known + 20 if known else 0
    seen = []
    for group in re.findall(r"\[(\d+(?:\s*[,\u2013-]\s*\d+)*)\]", text):
        for part in re.split(r"\s*,\s*", group):
            span = re.match(r"(\d+)\s*[\u2013-]\s*(\d+)", part)
            if span:
                low, high = int(span.group(1)), int(span.group(2))
                if 0 < high - low < 60:
                    seen.extend(range(low, high + 1))
                continue
            if part.strip().isdigit():
                seen.append(int(part))
    if ceiling:
        seen = [n for n in seen if 0 < n <= ceiling]
    return sorted(set(seen))


def _page_map(doc):
    rows = []
    for idx, page in enumerate(doc.get("pages") or [], 1):
        body = " ".join(page.split())
        rows.append({"page": idx,
                     "chars": len(page),
                     "words": len(page.split()),
                     "opening": body[:160]})
    return rows


def _summary(doc):
    """A summary built only from material: abstract, then section openings."""
    parts = []
    abstract = _walk(doc, "abstract") or {}
    if abstract.get("text"):
        parts.append(" ".join(abstract["text"].split())[:900])
    for item in (doc.get("sections") or [])[:6]:
        lead = " ".join((item.get("body") or "").split())[:220]
        if lead:
            parts.append("%s: %s" % (item["title"], lead))
    return " ".join(parts).strip() or None


def _plain_text(text):
    r"""A deliverable read as prose, whether it is Markdown or LaTeX source.

    A LaTeX source is not readable as-is: the reader meets \documentclass
    and \usepackage before anything the paper says, and the first 4000
    characters are preamble. So the document body is taken between
    \begin{document} and \end{document}, control sequences are dropped,
    and section titles are kept with their words. A Markdown deliverable
    passes through unchanged.
    """
    text = text or ""
    # A fenced block is quoted material, not the run speaking. It can carry a
    # `\\begin{document}` of its own and would then swallow the whole report as
    # if the report were LaTeX source.
    text = re.sub(r"(?ms)^\s*```.*?^\s*```\s*$", " ", text)
    if "\\begin{document}" in text:
        start = text.find("\\begin{document}") + len("\\begin{document}")
        end = text.find("\\end{document}")
        text = text[start:end] if end > start else text[start:]
        text = re.sub(r"\\[A-Za-z]+\*?(\[[^\]]*\])?(\{[^{}]*\})?", " ", text)
        text = text.replace("{", " ").replace("}", " ")
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("%"):
            continue
        # A Markdown table is a layout, and flattened onto one line it reads as
        # a run of pipes and numbers rather than as a sentence.
        if stripped.startswith("|") or re.match(r"^\|?[-: |]{4,}\|?$", stripped):
            continue
        lines.append(line)
    return " ".join(" ".join(lines).split())[:4000]


# Structural lists worth naming in a summary, as (payload key, label, the
# sub-key holding the list -- None when the value is already the list). Only a
# key this run actually populated contributes, so nothing is invented for a
# topic that does not produce it.
_STRUCTURAL = (
    ("structure_mapping", "章节对照", None),
    ("package_requirements", "所需宏包", ("needed",)),
    ("lint_issues", "静态检查问题", ("issues",)),
    ("edits", "修改", None),
    ("queries", "查询", None),
    ("unresolved_relations", "无法判定的关系", None),
    ("renumber_map", "重编号条目", None),
    ("gap_statements", "研究空白", ("statements",)),
    ("background_moves", "背景推进", ("moves",)),
    ("contributions", "贡献", ("statements",)),
    ("notes", "笔记", None),
    ("assertions", "断言", None),
    ("segments", "段落", None),
    ("sections", "章节", None),
    ("references", "文献条目", None),
    ("tables", "表", None),
    ("figures", "图", None),
    ("nodes", "节点", None),
    ("edges", "边", None),
)


# Where a reader should look for the full answer, per field this Skill writes.
_WHERE = (
    ("markdown", "markdown"),
    ("delivered_text", "delivered_text"),
    ("polished_text", "polished_text"),
    ("outline_markdown", "outline_markdown"),
    ("latex_source", "latex_source"),
    ("renumbered_text", "renumbered_text"),
    ("notes", "notes"),
    ("assertions", "assertions"),
    ("segments", "segments"),
    ("sections", "sections"),
    ("tables", "tables"),
    ("figures", "figures"),
    ("equations", "equations"),
    ("references", "references"),
    ("nodes", "nodes"),
    ("edges", "edges"),
)


# Long enough to show what was written, short enough not to repeat the field
# the summary points at.
_QUOTE_LIMIT = 700


def _delivered_summary(payload, doc=None):
    """What this run produced, in the terms the case asked for.

    The contract names `summary` and nothing else, and a document-shaped table
    answers that name with the paper's own abstract -- handing the reader the
    input again instead of the answer. So the summary reports the run: the
    counts it measured, the field that holds each part of the answer, and the
    opening of the prose it wrote when that prose is its own.
    """
    if not payload:
        return None

    counts = []
    for key in sorted(payload):
        value = payload[key]
        if not key.endswith("count") or not isinstance(value, int) or value <= 0:
            continue
        label = key[: -len("count")].rstrip("_") or key
        counts.append("%s %d" % (label, value))
    seen = set()
    for key in payload:
        if not key.endswith("count"):
            continue
        base = key[: -len("count")].rstrip("_")
        seen.add(base)
        seen.add(base + "s")
    if "assertions" in payload and "sample_20" in payload:
        seen.add("sample_20")
    if "note_count" in payload:
        seen.add("notes")
    for key, label, path in _STRUCTURAL:
        if key in seen:
            continue
        value = payload.get(key)
        for step in path or ():
            value = value.get(step) if isinstance(value, dict) else None
        if isinstance(value, list) and value:
            counts.append("%s %d" % (label, len(value)))

    parts = []
    if counts:
        parts.append("本次产出：" + "、".join(counts) + "。")

    where = []
    for key, name in _WHERE:
        value = payload.get(key)
        if isinstance(value, dict):
            value = value.get("value")
        if isinstance(value, (list, dict, str)) and value:
            where.append(name)
    if where:
        parts.append("完整内容见字段：" + "、".join(where[:8]) + "。")

    prose = _own_prose(payload, doc)
    if prose:
        parts.append(prose[:_QUOTE_LIMIT])
        if len(prose) > _QUOTE_LIMIT:
            parts.append("（节选，全文见上方字段。）")
    elif doc:
        shape = _input_summary(doc)
        if shape:
            parts.append(shape)
    if len(parts) <= 1 and doc:
        shape = _input_summary(doc)
        if shape:
            parts.append(shape)
    return "\n".join(parts).strip() or None


# Report-shaped fields: this Skill's own account of what it did. Rewritten
# deliverables are deliberately absent -- a polish or renumbering deliverable
# opens with the paper's own front matter, so quoting it would answer `summary`
# with the input the reader already supplied.
_PROSE = (
    "markdown",
    "outline_markdown",
    "notes_markdown",
)

_ECHO = 120


def _own_prose(payload, doc=None):
    """The run's own account, or '' when the only candidate is the input echoed.

    A polish or LaTeX deliverable is the paper rewritten, so its opening is the
    paper's opening -- including the licence block above the title. Quoting
    that answers `summary` with text the reader already supplied, which is the
    fault this function exists to avoid.
    """
    haystack = _input_haystack(doc)
    for key in _PROSE:
        value = payload.get(key)
        if isinstance(value, dict):
            value = value.get("value")
        if not isinstance(value, str) or not value:
            continue
        prose = _plain_text(value)
        if not prose:
            continue
        head = _norm(prose[:_ECHO])
        if haystack and len(head) >= _ECHO and head in haystack[:4000]:
            continue
        return prose
    return ""


def _norm(text):
    """Collapse whitespace and drop the hyphenation the extractor added."""
    flat = " ".join(text.split())
    return flat.replace("- ", "").lower()


def _input_haystack(doc):
    """Everything this run read, normalised once for the echo test."""
    if not doc:
        return ""
    chunks = []
    abstract = (doc.get("abstract") or {}).get("text") or ""
    if abstract:
        chunks.append(abstract)
    for item in doc.get("sections") or []:
        body = item.get("body") or ""
        if body:
            chunks.append(body)
    return _norm(" ".join(chunks))


def _input_summary(doc):
    """The document this run read, and the structure it recovered from it."""
    meta = doc.get("meta") or {}
    title = " ".join((meta.get("title") or "").split())
    bits = []
    for key, label in (("sections", "章节"), ("figures", "图"),
                       ("tables", "表"), ("equations", "公式"),
                       ("references", "参考文献")):
        rows = doc.get(key) or []
        if rows:
            bits.append("%s %d" % (label, len(rows)))
    if not bits:
        return None
    name = "《%s》" % title if title else "输入文档"
    return "已解析%s：%s。" % (name, "、".join(bits))


def _keywords(doc):
    """High-frequency content words, a deterministic stand-in for a keyword list."""
    text = _pages_text(doc).lower()
    words = re.findall(r"[a-z][a-z-]{3,}", text)
    stop = {"that", "this", "with", "from", "have", "were", "which", "their",
            "there", "these", "those", "been", "they", "when", "also", "than",
            "such", "more", "most", "some", "into", "each", "both", "over",
            "however", "therefore", "using", "used", "based", "show", "shows"}
    counts = {}
    for word in words:
        if word in stop:
            continue
        counts[word] = counts.get(word, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [w for w, n in ranked[:20] if n >= 3]


def _section_rows(doc):
    rows = []
    for item in doc.get("sections") or []:
        rows.append({"heading": (item.get("num", "") + " " + item["title"]).strip(),
                     "level": item.get("level", 1),
                     "chars": item.get("chars", 0),
                     "words": item.get("words", 0)})
    return rows


def _figure_rows(doc):
    return [{"label": f["label"], "caption": " ".join(f["caption"].split())[:400]}
            for f in (doc.get("figures") or [])]


def _table_rows(doc):
    return [{"label": t["label"], "caption": " ".join(t["caption"].split())[:400]}
            for t in (doc.get("tables") or [])]


def _reference_rows(doc):
    """Bibliography entries as structure.recover names them.

    recover() returns them under "references"; reading "reference_entries"
    silently yielded an empty list, so every field built from the bibliography
    came back empty and the contract field reference_count was never answered.
    """
    return doc.get("references") or doc.get("reference_entries") or []


def candidates(doc, records, payload=None):
    """Every field name this Skill can answer, and the material behind it.

    ``payload`` is what the topic already produced. When it is given, a name the
    contract asks for is answered from the deliverable first -- see
    ``_delivered_summary`` for why the abstract is the wrong answer to `summary`.
    """
    if not doc:
        return {}
    meta = doc.get("meta") or {}
    text = _pages_text(doc)
    table = {
        "title": meta.get("title"),
        "documenttitle": meta.get("title"),
        "papertitle": meta.get("title"),
        "authors": meta.get("authors") or [],
        "author": meta.get("authors") or [],
        "affiliations": meta.get("affiliations_text"),
        "affiliation": meta.get("affiliations_text"),
        "doi": meta.get("doi"),
        "arxivid": meta.get("arxiv_id"),
        "arxiv": meta.get("arxiv_id"),
        "abstract": _walk(doc, "abstract", "text"),
        "abstracttext": _walk(doc, "abstract", "text"),
        "summary": _delivered_summary(payload, doc) or _summary(doc),
        "sections": _section_rows(doc),
        "section": _section_rows(doc),
        "outline": _section_rows(doc),
        "sectioncount": len(doc.get("sections") or []),
        "figures": _figure_rows(doc),
        "figure": _figure_rows(doc),
        "figurecount": len(doc.get("figures") or []),
        "tables": _table_rows(doc),
        "table": _table_rows(doc),
        "tablecount": len(doc.get("tables") or []),
        "equations": doc.get("equations") or [],
        "equationcount": len(doc.get("equations") or []),
        "references": _reference_rows(doc),
        "referencecount": len(_reference_rows(doc)),
        "bibliography": _reference_rows(doc),
        "citation": _citation_numbers(doc),
        "quotes": _quote_rows(doc),
        "quote": _quote_rows(doc),
        "evidence": _quote_rows(doc),
        "citations": _quote_rows(doc),
        "pagemap": _page_map(doc),
        "pages": _page_map(doc),
        "pagecount": len(doc.get("pages") or []),
        "text": text,
        "fulltext": text,
        "content": text,
        "markdown": text,
        "plaintext": text,
        "keywords": _keywords(doc),
        "keyword": _keywords(doc),
        "status": "success",
        "backend": doc.get("backend"),
        "extractionbackend": doc.get("backend"),
        "source": doc.get("path"),
        "sourcefile": doc.get("path"),
        "filename": doc.get("path"),
    }
    return {key: value for key, value in table.items() if value not in (None, "", [], 0)}


_QUANTIFIER = re.compile(r"(?:count|counts|number|num|total|size|length)$")


def _lookup(key, table):
    """Exact match, else the longest candidate contained in or containing key."""
    if key in table:
        return key, table[key]
    best = None
    for name, value in table.items():
        if name and (name in key or key in name):
            if best is None or len(name) > len(best[0]):
                best = (name, value)
    return best if best else (None, None)


def resolve(field, table):
    """Find the best candidate for a requested field name.

    Count-shaped names are answered by measuring the named thing: `citation_count`
    resolves `citation` (through the substring rule) and reports its length,
    instead of falling through to a placeholder. Measurement is not a guess:
    only values already present in the table are counted.
    """
    key = _norm(field)
    if not key:
        return None

    # A count-shaped name must be measured before the substring rule gets a
    # chance: "citationcount" contains "citation", so a plain lookup would hand
    # back the whole list where the contract asked for a number.
    stripped = _QUANTIFIER.sub("", key)
    if stripped and stripped != key:
        name, value = _lookup(stripped, table)
        if value is not None and hasattr(value, "__len__") and not isinstance(value, (int, float)):
            return len(value)

    name, value = _lookup(key, table)
    return value if name is not None else None
