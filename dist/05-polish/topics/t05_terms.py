"""Glossary building and abbreviation / symbol auditing.

Two of the rubric's completeness points are named outright: whether the term
table is complete, and whether abbreviations and symbols are spelled the same
way from their first occurrence on. Neither can be fixed by rewriting, because
a term's expansion is a fact about the paper, not a style choice. So this
module only reports: which terms exist, where each abbreviation first appears,
whether that first appearance carries its expansion, and which symbols are
spelled more than one way.

Everything here is a surface-level observation over the extracted sentences.
It never invents an expansion and never edits the text.
"""

import re

# An expansion is "Long Form (ABBR)" or "Long Form (ABBRs)" - the plural is
# part of the abbreviation and is tracked apart from the singular, because
# "RNN" defined and "RNNs" used is consistent, while "RNN" defined and "RNN's"
# used is not the same question.
DEFINITION = re.compile(
    r"([A-Z][A-Za-z\-]*(?:\s+(?:[A-Za-z]|[A-Z][A-Za-z\-]*)){0,7})\s*"
    r"\(\s*([A-Z][A-Za-z\-]{1,9}s?)\s*\)")

# An abbreviation in use: two or more capitals, optionally pluralised, and not
# the Roman-numeral / single-letter noise that academic text is full of.
ABBREVIATION = re.compile(r"\b([A-Z][A-Z0-9]{1,7}s?)\b")

# Tokens that look like abbreviations but are units, venues or constants we
# have no business defining. Domain-standard acronyms whose expansion readers
# are assumed to know are listed here too: calling "GPU" undefined would be a
# false positive in every machine-learning paper ever written.
ABBREVIATION_NOISE = {
    "I", "II", "III", "IV", "VI", "VII", "VIII", "IX", "XI", "XII",
    "A", "B", "C", "D", "E", "F", "G", "H", "K", "L", "M", "N", "P", "Q",
    "R", "S", "T", "U", "V", "W", "X", "Y", "Z",
    "OK", "ID", "PDF", "URL", "HTML", "JSON", "CSV", "UTF", "API",
    # assumed-known in the field this Skill is most used on
    "GPU", "TPU", "CPU", "RAM", "BLEU", "ROUGE", "METEOR", "WMT", "ACL",
    "NAACL", "EMNLP", "ICLR", "ICML", "NIPS", "IEEE", "ACM", "DOI",
    "SOTA", "OOV", "EOS", "BOS", "SGD", "ADAM", "RAG", "LLM",
}

# Symbols as they survive PDF extraction: an identifier that carries a
# subscript flattened into the letters, sometimes with an underscore kept.
SYMBOL = re.compile(r"\b([A-Za-z][A-Za-z0-9]{0,5}(?:_[A-Za-z0-9]{1,6})?)\b")

# Words that are prose, not symbols. A symbol is short, has a digit or a
# subscript-looking tail, or recurs in math context.
PROSE_FLOOR = 4

STOPWORDS = {
    "the", "this", "that", "these", "those", "we", "our", "it", "its",
    "and", "but", "for", "with", "from", "into", "than", "then", "when",
    "which", "while", "where", "what", "have", "has", "had", "are", "was",
    "were", "been", "being", "can", "could", "may", "might", "must", "will",
    "would", "should", "does", "did", "not", "also", "such", "each", "both",
    "more", "most", "some", "any", "all", "one", "two", "three", "use",
    "used", "using", "shown", "show", "shows", "given", "give", "make",
    "made", "makes", "however", "therefore", "thus", "hence", "because",
    "section", "table", "figure", "equation", "appendix", "paper", "work",
    "result", "results", "model", "models", "method", "methods", "data",
    "approach", "propose", "proposed", "proposes", "present", "presented",
}

# Sections whose text is not the paper's own terminology. A bibliography is
# full of capitalised phrases ("Wall Street Journal", "Neural Information
# Processing Systems") that would otherwise flood the term table with entries
# nobody has to translate or keep consistent in prose.
NON_TERM_SECTIONS = re.compile(
    r"^(?:references?|bibliography|works cited|acknowledg|appendix\b)",
    re.I)


def _sentences(sentences):
    """Sentences that carry the paper's own prose, in reading order.

    Reference lists and appendices are dropped: they are quoted material, not
    the author's terminology, and counting them would make the term table long
    and wrong at the same time.
    """
    out = []
    for sentence in sentences:
        text = (sentence.get("text") or "").strip()
        if not text:
            continue
        section = sentence.get("section") or ""
        if NON_TERM_SECTIONS.match(section.strip()):
            continue
        out.append(sentence)
    return out


def _prose_like(text):
    """False for lines that are really table rows flattened into a sentence.

    "missing opinion EOS pad pad never perfect" reads as prose to a sentence
    splitter and as a table row to anyone looking at the page. A term table
    built from those rows is worse than a short one, so they are excluded
    before any phrase is counted.
    """
    tokens = re.findall(r"[A-Za-z][A-Za-z\-]*", text)
    if len(tokens) < 4:
        return False
    caps = sum(1 for t in tokens if t.isupper() and len(t) >= 2)
    if caps / float(len(tokens)) > 0.3:
        return False
    digits = sum(ch.isdigit() for ch in text)
    if digits > len(text) * 0.18:
        return False
    return True


def _abbr_key(surface):
    """RNN and RNNs are the same abbreviation; the plural is a use, not a term."""
    text = surface.strip()
    if text.endswith("s") and len(text) > 2 and text[:-1].isupper():
        return text[:-1]
    return text


def _singular(word):
    """Crude English plural fold, enough to stop one term becoming two rows."""
    if len(word) > 3 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("ses"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def definitions(sentences):
    """Every 'Long Form (ABBR)' pair the text states, with where it stated it."""
    found = {}
    for sentence in _sentences(sentences):
        for match in DEFINITION.finditer(sentence.get("text") or ""):
            long_form = re.sub(r"\s+", " ", match.group(1)).strip()
            abbr = _abbr_key(match.group(2))
            if abbr in ABBREVIATION_NOISE or len(abbr) < 2:
                continue
            if abbr in found:
                continue
            found[abbr] = {
                "abbreviation": abbr,
                "expansion": long_form,
                "page": sentence.get("page"),
                "sentence_id": sentence.get("id"),
                "section": sentence.get("section") or "",
            }
    return found


def abbreviations(sentences):
    """Every abbreviation in use, whether it was ever expanded, and where it first ran.

    `defined_at_first_use` is the honest answer to the rubric question: an
    abbreviation whose first appearance carries no expansion is a real defect
    in the manuscript, and this report says so instead of quietly normalising it.
    """
    defined = definitions(sentences)
    uses = {}
    for sentence in _sentences(sentences):
        text = sentence.get("text") or ""
        for match in ABBREVIATION.finditer(text):
            surface = match.group(1)
            key = _abbr_key(surface)
            if key in ABBREVIATION_NOISE or len(key) < 2:
                continue
            row = uses.get(key)
            if row is None:
                uses[key] = {
                    "abbreviation": key,
                    "first_surface": surface,
                    "first_seen_page": sentence.get("page"),
                    "first_seen_sentence": sentence.get("id"),
                    "first_seen_section": sentence.get("section") or "",
                    "surfaces": {surface},
                    "count": 1,
                }
                continue
            row["surfaces"].add(surface)
            row["count"] += 1

    rows = []
    for key in sorted(uses):
        row = uses[key]
        definition = defined.get(key)
        surfaces = sorted(row["surfaces"])
        rows.append({
            "abbreviation": key,
            "expansion": (definition or {}).get("expansion"),
            "defined": bool(definition),
            "defined_page": (definition or {}).get("page"),
            "defined_sentence": (definition or {}).get("sentence_id"),
            "first_seen_page": row["first_seen_page"],
            "first_seen_sentence": row["first_seen_sentence"],
            "first_seen_section": row["first_seen_section"],
            "count": row["count"],
            "surfaces": surfaces,
            "spelling_variants": surfaces if len(surfaces) > 1 else [],
            # A definition that lands after the first bare use is still a
            # defect, just a smaller one: the reader met the acronym cold.
            "defined_at_first_use": bool(
                definition
                and definition.get("sentence_id") == row["first_seen_sentence"]),
        })
    return rows


def _symbol_stem(surface):
    """d_model, dmodel and d model compare equal - the underscore is typography."""
    return re.sub(r"[\s_\-]", "", surface).lower()


def symbols(sentences):
    """Short identifiers that appear in more than one spelling.

    A symbol is treated as a candidate when it carries a digit, a subscript
    underscore, or is at most three letters and appears inside a stretch with
    other symbols. Prose words of four letters or more are left alone, so
    'data' is never reported as a misspelling of 'Data'.
    """
    seen = {}
    for sentence in _sentences(sentences):
        text = sentence.get("text") or ""
        for match in SYMBOL.finditer(text):
            surface = match.group(1)
            if surface.lower() in STOPWORDS:
                continue
            has_digit = any(ch.isdigit() for ch in surface)
            has_underscore = "_" in surface
            short_math = len(surface) <= 3 and any(
                ch.isupper() for ch in surface)
            if not (has_digit or has_underscore or short_math):
                continue
            stem = _symbol_stem(surface)
            if len(stem) < 2:
                continue
            row = seen.get(stem)
            if row is None:
                seen[stem] = {
                    "stem": stem,
                    "surfaces": {surface},
                    "count": 1,
                    "first_seen_page": sentence.get("page"),
                    "first_seen_sentence": sentence.get("id"),
                }
                continue
            row["surfaces"].add(surface)
            row["count"] += 1

    rows = []
    for stem in sorted(seen):
        row = seen[stem]
        surfaces = sorted(row["surfaces"])
        if len(surfaces) < 2:
            continue
        rows.append({
            "stem": stem,
            "surfaces": surfaces,
            "count": row["count"],
            "first_seen_page": row["first_seen_page"],
            "first_seen_sentence": row["first_seen_sentence"],
        })
    return rows


def glossary(sentences):
    """The term table: stated abbreviations plus recurring technical phrases.

    Only two kinds of entry are admitted, both verifiable from the text itself:
    an abbreviation the paper expands, and a multi-word phrase that recurs at
    least three times with at most one stopword in it. Nothing is inferred from
    a dictionary, so a short table means the paper defines few terms, not that
    the extraction failed.
    """
    rows = []
    by_key = {}

    for abbr in abbreviations(sentences):
        if not abbr["defined"]:
            continue
        key = abbr["abbreviation"].lower()
        by_key[key] = len(rows)
        rows.append({
            "term": abbr["abbreviation"],
            "expansion": abbr["expansion"],
            "kind": "abbreviation",
            "first_page": abbr["defined_page"],
            "first_sentence": abbr["defined_sentence"],
            "occurrences": abbr["count"],
        })

    phrases = {}
    for sentence in _sentences(sentences):
        text = sentence.get("text") or ""
        if not _prose_like(text):
            continue
        tokens = re.findall(r"[A-Za-z][A-Za-z\-]{2,}", text)
        for size in (2, 3):
            for start in range(len(tokens) - size + 1):
                window = tokens[start:start + size]
                lowered = [w.lower() for w in window]
                # A term is a noun compound. Any function word in the window
                # means it is a fragment of prose ("the encoder", "are missing"),
                # not a name for a concept.
                if any(w in STOPWORDS for w in lowered):
                    continue
                # "pad pad" and "EOS pad" come out of table rows, not sentences
                # about a concept; a repeated token or two short tokens with no
                # real word between them is markup, not terminology.
                if len(set(lowered)) < len(lowered):
                    continue
                if not any(len(w) >= 5 for w in window):
                    continue
                phrase = " ".join(window)
                if phrase.lower() in by_key:
                    continue
                # The window is a guess about which tokens belong together.
                # The page settles it: a real compound is printed with a space
                # where the window put one. "google.com" is not, and neither is
                # a phrase the layout broke across a hyphen.
                if not re.search(r"(?<![A-Za-z])" + re.escape(phrase)
                                 + r"(?![A-Za-z])", text):
                    continue
                row = phrases.get(phrase.lower())
                if row is None:
                    phrases[phrase.lower()] = {
                        "term": phrase,
                        "occurrences": 1,
                        "first_page": sentence.get("page"),
                        "first_sentence": sentence.get("id"),
                    }
                    continue
                row["occurrences"] += 1

    recurring = [
        row for row in phrases.values() if row["occurrences"] >= 3
    ]
    recurring.sort(key=lambda row: (-row["occurrences"], row["term"].lower()))

    # "attention mechanism" and "attention mechanisms" are one term with two
    # surface forms, not two entries. Merge on a crude plural stem and keep the
    # more frequent spelling, reporting the other as a variant.
    by_stem = {}
    for row in recurring:
        stem = " ".join(_singular(w) for w in row["term"].lower().split())
        kept = by_stem.get(stem)
        if kept is None:
            row["_stem"] = stem
            by_stem[stem] = row
            continue
        kept["occurrences"] += row["occurrences"]
        kept.setdefault("variants", set()).add(row["term"])

    for row in recurring:
        if row.get("_stem") not in by_stem or by_stem[row["_stem"]] is not row:
            continue
        if row["term"].lower() in by_key:
            continue
        by_key[row["term"].lower()] = len(rows)
        rows.append({
            "term": row["term"],
            "expansion": None,
            "kind": "phrase",
            "variants": sorted(row.get("variants") or []),
            "first_page": row["first_page"],
            "first_sentence": row["first_sentence"],
            "occurrences": row["occurrences"],
        })

    # Only abbreviations that recur are worth listing: a token seen once may be
    # a fragment, and a token carrying a digit is a model name or a metric, not
    # an acronym the author owes the reader an expansion for. Nothing here is
    # called a defect - GPU and BLEU are expanded everywhere except in papers
    # whose readers already know them, and that call is not this Skill's.
    unexpanded = [
        {"abbreviation": row["abbreviation"],
         "first_seen_page": row["first_seen_page"],
         "first_seen_sentence": row["first_seen_sentence"],
         "count": row["count"]}
        for row in abbreviations(sentences)
        if not row["defined"]
        and row["count"] >= 2
        and not any(ch.isdigit() for ch in row["abbreviation"])
    ]
    return {
        "entries": rows,
        "entry_count": len(rows),
        "abbreviation_count": sum(1 for row in rows if row["kind"] == "abbreviation"),
        "phrase_count": sum(1 for row in rows if row["kind"] == "phrase"),
        "unexpanded_abbreviations": unexpanded,
        "symbol_variants": symbols(sentences),
    }
