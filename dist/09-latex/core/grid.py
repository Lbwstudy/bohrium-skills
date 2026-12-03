"""Rebuild a table's rows and cells from the page's own text coordinates.

The plain-text chain flattens a table into runs of lines, so only the caption
survives: "Table 1" with no rows, no columns and no cell ownership. The rubric
asks which cell holds what.

The layout backend keeps one line object per visual cell, each with its own
left edge, so a table can be rebuilt without guessing: lines that share a
baseline form a row, and the left edges that recur across rows are the
columns. A cell that spans several columns (a merged header) is kept at the
column it starts in and reports how many it covers, rather than being split
into words the source never separated.
"""

import re

_CAPTION = re.compile(r"^\s*Table\s+(\d+[a-z]?)\s*[:.]", re.IGNORECASE)
_HEADING = re.compile(r"^\s*\d+(?:\.\d+)*\s+[A-Z]")
_ROW_TOLERANCE = 0.62     # of the line's own font size
_COLUMN_TOLERANCE = 15.0  # points; below this two left edges are one column
_MAX_ROWS = 120


def _size(line):
    value = getattr(line, "size", None)
    return float(value) if isinstance(value, (int, float)) and value else 10.0


def _text(line):
    return re.sub(r"\s+", " ", getattr(line, "text", "") or "").strip()


# Gap between glyph origins, as a fraction of the font size, above which the
# source began a new cell. Measured on this corpus: word spaces sit at 0.4-1.03
# and cell gutters at 1.55 and above, so the boundary is the empty band between.
_CELL_GAP = 1.3


def _aligned(line):
    """Each glyph paired with its offset in the line's own text.

    A glyph names one character of the line, so walking the text once recovers
    where in the string that character sits -- including the spaces, which are
    not glyphs of their own but belong between the cells.
    """
    glyphs = list(getattr(line, "glyphs", None) or [])
    text = _text(line)
    out = []
    cursor = 0
    for glyph in glyphs:
        char = getattr(glyph, "text", "") or ""
        if not char:
            continue
        found = text.find(char, cursor)
        if found < 0:
            found = cursor
        out.append((glyph, found, len(char)))
        cursor = found + len(char)
    return text, out


def _pieces(line):
    """The cells this line holds, as slices of its own text.

    A line object is a baseline, not a cell: every cell of a header row shares
    the baseline, so four headers arrive as one string. The spacing between
    glyph origins is what still marks the boundaries, and slicing the original
    text keeps the spacing inside each cell exactly as printed.
    """
    text = _text(line)
    if not text:
        return []
    _, aligned = _aligned(line)
    if len(aligned) < 2:
        return [{"text": text, "x0": getattr(line, "x0", 0.0)}]
    size = _size(line)
    groups = [[aligned[0]]]
    for previous, current in zip(aligned, aligned[1:]):
        gap = getattr(current[0], "x", 0.0) - getattr(previous[0], "x", 0.0)
        if gap > _CELL_GAP * size:
            groups.append([current])
        else:
            groups[-1].append(current)
    if len(groups) < 2:
        return [{"text": text, "x0": getattr(line, "x0", 0.0)}]
    out = []
    for group in groups:
        first = group[0][1]
        last = group[-1]
        cell = text[first:last[1] + last[2]].strip()
        if cell:
            out.append({"text": cell, "x0": getattr(group[0][0], "x", 0.0)})
    return out


def _rows(lines):
    """Group lines that share a baseline into one visual row."""
    ordered = sorted(lines, key=lambda ln: (-getattr(ln, "y", 0.0),
                                            getattr(ln, "x0", 0.0)))
    rows = []
    for line in ordered:
        y = getattr(line, "y", 0.0)
        if rows and abs(rows[-1]["y"] - y) <= _ROW_TOLERANCE * _size(line):
            rows[-1]["lines"].append(line)
        else:
            rows.append({"y": y, "lines": [line]})
    return rows


def _columns(edges):
    """Left edges that recur across rows, pooled into column positions."""
    pooled = []
    for edge in sorted(edges):
        if pooled and edge - pooled[-1] <= _COLUMN_TOLERANCE:
            continue
        pooled.append(edge)
    return pooled


def _column_of(edge, columns):
    best, best_gap = 0, None
    for index, column in enumerate(columns):
        gap = abs(edge - column)
        if best_gap is None or gap < best_gap:
            best, best_gap = index, gap
    return best


def _solo_lines(page_lines):
    """Baselines that carry exactly one line of text.

    A wrapped caption puts one line per baseline; a table row puts several,
    because each cell is its own line object. That difference is what separates
    "the caption continues" from "the table starts", and it does not depend on
    the caption's punctuation or on how wide the gutter happens to be.
    """
    counts = {}
    for line in page_lines:
        key = round(getattr(line, "y", 0.0), 1)
        counts[key] = counts.get(key, 0) + 1
    return counts


def _caption_end(page_lines, start_index):
    """Index just past the caption's own wrapped lines.

    A caption can wrap to three or four lines before the table starts, and the
    gap after it is several times the gap between rows. Measuring that gap with
    the row tolerance ended the region inside the caption, which is why Table 3
    came back with a caption and no cells.
    """
    head = page_lines[start_index]
    size = _size(head)
    counts = _solo_lines(page_lines)
    index = start_index
    while index + 1 < len(page_lines) and index - start_index < 8:
        here = page_lines[index]
        nxt = page_lines[index + 1]
        same_size = abs(_size(nxt) - size) <= 0.6
        close = abs(getattr(nxt, "y", 0.0) - getattr(here, "y", 0.0)) <= 2.2 * size
        alone = counts.get(round(getattr(nxt, "y", 0.0), 1), 1) == 1
        if same_size and close and alone:
            index += 1
            continue
        break
    return index + 1


def _region(page_lines, start_index):
    """Lines that belong to the table under this caption."""
    body_start = _caption_end(page_lines, start_index)
    head = page_lines[start_index]
    size = _size(head)
    # Between the caption and the first row the gap is a layout choice, not a
    # row break, so it gets its own, looser limit. Every later row uses the
    # tight one.
    first_limit = max(9.0 * size, 72.0)
    gap_limit = max(3.0 * size, 24.0)
    out = []
    previous_y = getattr(page_lines[body_start - 1], "y", 0.0)
    for position, line in enumerate(page_lines[body_start:body_start + _MAX_ROWS]):
        y = getattr(line, "y", 0.0)
        limit = first_limit if not out else gap_limit
        if previous_y - y > limit:
            break
        if _size(line) > size * 1.12:
            break
        if _HEADING.match(_text(line)):
            break
        out.append(line)
        previous_y = y
    return out


def _grid(region_lines):
    """Rows of cells for one table region, or None when it is not a table.

    A header cell that covers several columns stays one cell and reports how
    many columns it covers: the source merged them, so splitting the text would
    invent a boundary the document never had.
    """
    rows = _rows(region_lines)
    # The caption wraps over one or more full-width lines before the table
    # starts; those lines are prose, not rows. The table begins at the first
    # row that holds more than one cell.
    while rows and len(rows[0]["lines"]) < 2:
        rows.pop(0)
    if len(rows) < 2:
        return None
    edges = [round(getattr(line, "x0", 0.0), 1)
             for row in rows for line in row["lines"]]
    columns = _columns(edges)
    if len(columns) < 2:
        return None
    built = []
    for row in rows:
        cells = []
        for line in row["lines"]:
            for piece in _pieces(line):
                start = _column_of(round(piece["x0"], 1), columns)
                cells.append({"text": piece["text"], "col": start})
        cells.sort(key=lambda cell: cell["col"])
        if cells:
            built.append(cells)
    built = _fold_header(built)
    if len(built) < 2:
        return None
    built, columns = _drop_empty(built, columns)
    return {"columns": columns, "rows": built}


def _drop_empty(rows, columns):
    """Remove columns with no value in any data row, and re-seat the header."""
    if len(rows) < 2:
        return rows, columns
    used = set()
    for row in rows[1:]:
        for cell in row:
            if cell["text"].strip():
                used.add(cell["col"])
    keep = [index for index in range(len(columns)) if index in used]
    if not keep or len(keep) == len(columns):
        return rows, columns
    if len(rows[0]) != len(keep):
        # The header cannot be placed on the surviving columns without moving
        # a word to a column it was not printed over, so leave the grid alone.
        return rows, columns
    remap = {old: new for new, old in enumerate(keep)}
    out = []
    for position, row in enumerate(rows):
        cells = [{"text": cell["text"], "col": remap[cell["col"]]}
                 for cell in row if cell["col"] in remap]
        if position == 0:
            # The header is placed by the order it prints in, not by its own
            # left edges: those sit slightly left of the values beneath them,
            # which is what put a header over a column the data never fills.
            ordered = sorted(row, key=lambda cell: cell["col"])
            cells = [{"text": cell["text"], "col": index}
                     for index, cell in enumerate(ordered)]
        out.append(cells)
    return out, [columns[index] for index in keep]


_MEASURED = re.compile(r"\d")


def _fold_header(rows):
    """Combine the leading header baselines into one row, keyed by column.

    A wide header wraps: its cells sit on two or three baselines, and each
    later baseline continues only the columns it reaches. The data starts at
    the first row holding a measured value, so the rows before it are header
    and are merged by column.
    """
    if len(rows) < 2:
        return rows
    stop = None
    for index, row in enumerate(rows):
        if any(_MEASURED.search(cell["text"]) for cell in row):
            stop = index
            break
    if not stop:
        return rows

    header = {}
    for row in rows[:stop]:
        for cell in row:
            col = cell["col"]
            if col in header:
                header[col] = (header[col] + " " + cell["text"]).strip()
            else:
                header[col] = cell["text"]
    merged = [{"text": text, "col": col} for col, text in header.items()]
    merged.sort(key=lambda cell: cell["col"])
    return [merged] + rows[stop:]


def page_tables(pages):
    """Every caption that could be turned into a grid, keyed by (page, label).

    Values carry the rows, the column count and the cell count, so a caller can
    state cell ownership instead of only quoting the caption.
    """
    found = {}
    for index, page in enumerate(pages or [], 1):
        lines = list(getattr(page, "lines", None)
                     or getattr(page, "text_lines", None) or [])
        if not lines:
            continue
        for position, line in enumerate(lines):
            caption = _text(line)
            match = _CAPTION.match(caption)
            if not match:
                continue
            grid = _grid(_region(lines, position))
            if not grid:
                continue
            label = "Table " + match.group(1)
            key = (index, label)
            if key in found:
                continue
            grid["label"] = label
            grid["page"] = index
            grid["caption"] = _caption_text(lines, position)
            grid["cells"] = sum(len(row) for row in grid["rows"])
            found[key] = grid
    return found


def _caption_text(lines, start):
    """The caption as printed, joined across the lines it wraps over.

    A caption ends where the first grid row begins: the row that holds more
    than one cell is the table itself, not more prose.
    """
    parts = []
    window = lines[start:start + 8]
    for offset, line in enumerate(window):
        text = _text(line)
        if not text:
            break
        if parts and len(getattr(line, "lines", []) or []) > 1:
            break
        if _starts_row(line, window[offset + 1:offset + 2]):
            # The next baseline is this one repeated: together they form a
            # table row, so this line is the row's first cell, not prose.
            break
        parts.append(text)
        if _CAPTION.match(text) and parts[:-1]:
            # A second "Table N:" means the previous caption ended.
            parts.pop()
            break
    return " ".join(parts)[:400]


def _starts_row(line, following):
    """True when another cell shares this line's baseline."""
    if not following:
        return False
    nxt = following[0]
    if abs(getattr(nxt, "y", 0.0) - getattr(line, "y", 0.0)) > 1.0:
        return False
    return abs(_size(nxt) - _size(line)) <= 1.2


def tables_in_order(path):
    """Layout-derived tables in document order, or an empty list.

    The text chain and the layout backend can disagree on how many pages a PDF
    has (the text splits on form feeds, which a reflowed figure can move), so a
    caller must pair these with the plain-text table list by position rather
    than by page number.
    """
    found = tables_for(path)
    if not found:
        return []
    return [found[key] for key in sorted(found)]


def tables_for(path):
    """Layout-derived tables for one PDF, or an empty map when unavailable."""
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError:
        return {}
    if not data:
        return {}
    try:
        import pdfcore  # type: ignore
    except Exception:
        try:
            from . import pdfcore  # type: ignore
        except Exception:
            return {}
    try:
        return page_tables(pdfcore.extract_layout(data))
    except Exception:
        return {}
