"""Meaning-preservation checks shared by the polishing rules.

An edit is only worth offering if it cannot change what the sentence claims.
What carries a claim: the numbers, whether it is negated, which direction a
comparison points, which named things it is about, which sources it cites,
which figures and equations it points at, whether a relation is causal or only
correlational, and how hard the sentence commits in the first place. This
module compares those between the original and the edited sentence and returns
a verdict per axis, so a rejected edit can say exactly which axis it would have
broken.

The axes are separate on purpose. A checker that only looks at numbers passes
an edit that deletes "may"; a checker that only looks at wording passes an edit
that turns "associated with" into "causes". Each axis here is something a
reviewer would send the paper back over.
"""

import difflib
import re

from . import t05_levels as levels

NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
# Contracted forms carry a negation of their own; without them, expanding
# "doesn't" to "does not" reads as a new negation and the edit is rejected.
NEGATION = re.compile(r"\b(?:not|no|never|none|neither|nor|without|cannot|"
                      r"can't|don't|doesn't|didn't|isn't|aren't|wasn't|weren't|"
                      r"won't|wouldn't|shouldn't|couldn't|hasn't|haven't|hadn't|"
                      r"fail(?:s|ed)?|unable)\b", re.I)
COMPARATIVE = re.compile(r"\b(?:higher|lower|more|less|better|worse|greater|"
                         r"smaller|larger|faster|slower|increase[sd]?|"
                         r"decrease[sd]?|improve[sd]?|reduce[sd]?|"
                         r"outperform[sd]?|exceed[sd]?)\b", re.I)
NAMED = re.compile(r"\b(?:[A-Z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*)\b")

# A citation marker, including the collapsed and ranged forms that journals use:
# [12], [3,4], [3-5], [3–5].
CITATION = re.compile(r"\[\s*\d+(?:\s*[,;\-\u2013]\s*\d+)*\s*\]")
# A pointer to a float or a numbered division. Normalised so "Figure 3",
# "Fig. 3" and "fig 3" compare equal - the style is the editor's business, the
# target is not. Section numbers keep their dotted tail: "Section 3.1" and
# "Section 3.2" are different targets, and collapsing both to "sec 3" would let
# an editor retarget a cross-reference without this check noticing.
POINTER = re.compile(r"\b(Fig(?:ure)?|Tab(?:le)?|Eq(?:uation)?|Sec(?:tion)?|"
                     r"Algorithm|Appendix|Alg)\.?\s*(\d+(?:\.\d+)*[a-z]?)", re.I)
POINTER_KIND = {"fig": "fig", "figure": "fig", "tab": "tab", "table": "tab",
                "eq": "eq", "equation": "eq", "sec": "sec",
                "section": "sec", "algorithm": "alg", "alg": "alg",
                "appendix": "app"}

# Causal and correlational connectives are listed apart. Swapping one for the
# other is the single most consequential "polish" an editor can make: it turns
# an observed association into a claimed mechanism.
CAUSAL = re.compile(r"\b(?:caus(?:e|es|ed|ing)|leads? to|led to|results? in|"
                    r"resulted in|due to|because|therefore|thus|hence|"
                    r"consequently|gives? rise to|drives?|driven by|"
                    r"attributable to|as a result)\b", re.I)
CORRELATIONAL = re.compile(r"\b(?:correlat(?:e|es|ed|ion|ions|ional)|"
                           r"associat(?:e|es|ed|ion|ions)|relat(?:e|es|ed|ion|"
                           r"ions)|linked to|co-?occur(?:s|red|rence)?|"
                           r"coincides? with|tends? to co-vary)\b", re.I)

# Below this similarity the edit is a rewrite wearing an edit's clothes. The
# rubric asks for minimal edits; a sentence rebuilt from scratch cannot be
# audited against the original by a reviewer, which is the point of the exercise.
MIN_REWRITE_RATIO = 0.55


def numbers(sentence):
    """Numeric values, with citation markers removed first.

    Without the masking, ``[3-5]`` reads as the values 3 and 5, so rewriting it
    as ``[3,4,5]`` - the same three sources - looks like a changed number. The
    citation axis already covers which sources are cited; this axis is about
    measurements.
    """
    return NUMBER.findall(CITATION.sub(" ", sentence or ""))


def negation_count(sentence):
    return len(NEGATION.findall(sentence))


def comparatives(sentence):
    return [m.group(0).lower() for m in COMPARATIVE.finditer(sentence)]


def named_terms(sentence, ignore=None):
    """Capitalised tokens, minus the stop list of ordinary sentence openers."""
    out = []
    for match in NAMED.finditer(sentence):
        token = match.group(0)
        if ignore and token in ignore:
            continue
        out.append(token)
    return out


def _entity_set(sentence):
    """Named entities, ignoring the capitalisation grammar forces.

    The first word of a sentence is capitalised whether or not it names
    anything, so treating it as an entity makes every edit that changes the
    opening word - "In order to test" becoming "To test" - look like it swapped
    a proper noun. A lead token still counts when the capitals are the token's
    own: all caps (BERT), an internal capital (RoBERTa), or a digit (GPT-4).
    """
    first = re.match(r"\s*(\S+)", sentence or "")
    lead = first.group(1).rstrip(",.;:") if first else ""
    lead_is_intrinsic = bool(lead) and (
        (lead.isupper() and len(lead) >= 2)
        or re.search(r"[\d\-]", lead)
        or any(ch.isupper() for ch in lead[1:]))
    out = set()
    for token in named_terms(sentence, STOPWORD_HEADS):
        if token == lead and not lead_is_intrinsic:
            continue
        out.add(token.lower())
    return out


def citations(sentence):
    """Citation markers as sets of individual numbers.

    ``[3-5]`` expands to 3, 4, 5 because the axis being tested is which sources
    the sentence points at, not how the pointer was typeset.
    """
    out = set()
    for match in CITATION.finditer(sentence):
        body = match.group(0)[1:-1]
        for part in re.split(r"[,;]", body):
            part = part.strip()
            if not part:
                continue
            ranged = re.match(r"^(\d+)\s*[\-\u2013]\s*(\d+)$", part)
            if ranged:
                low, high = int(ranged.group(1)), int(ranged.group(2))
                if 0 < high - low <= 64:
                    out.update(range(low, high + 1))
                    continue
            if part.isdigit():
                out.add(int(part))
    return out


def pointers(sentence):
    """Figure/table/equation targets as (kind, number), style-independent."""
    out = set()
    for match in POINTER.finditer(sentence):
        kind = POINTER_KIND.get(match.group(1).lower())
        if kind:
            out.add((kind, match.group(2).lower()))
    return out


def causal_terms(sentence):
    return sorted({m.group(0).lower() for m in CAUSAL.finditer(sentence)})


def correlational_terms(sentence):
    return sorted({m.group(0).lower() for m in CORRELATIONAL.finditer(sentence)})


def rewrite_ratio(before, after, span=None):
    """How much of the original survives, 0..1.

    SequenceMatcher is a character-level ratio; it is deliberately crude. The
    question it answers is "could a reviewer line these two sentences up and see
    what changed", not "is this good prose".

    When the rule declares the exact span it substitutes, that span is removed
    from both sides before measuring. Otherwise a legitimate one-phrase edit in
    a short sentence scores low simply because the sentence is short: turning
    "make use of" into "use" removes eleven of thirty characters and reads as a
    forty-eight percent rewrite, which it is not.
    """
    if not before or not after:
        return 0.0
    if span:
        original, replacement = span
        if original:
            before = before.replace(original, " ", 1)
            after = after.replace(replacement, " ", 1) if replacement else after
            return difflib.SequenceMatcher(None, before, after).ratio()
    return difflib.SequenceMatcher(None, before, after).ratio()


STOPWORD_HEADS = {
    "The", "This", "These", "Those", "We", "Our", "It", "Its", "A", "An",
    "In", "On", "For", "With", "As", "However", "Therefore", "Thus", "While",
    "Although", "Because", "Since", "If", "When", "Table", "Figure", "Fig",
    "Section", "Equation", "Notably", "Moreover", "Furthermore", "Finally",
    "First", "Second", "Third", "Such", "Both", "Each", "All", "Some", "Many",
}


def preserves(before, after, span=None):
    """Compare every claim-bearing axis between two versions of a sentence.

    ``span`` is ``(original, replacement)`` when the caller knows exactly what it
    substituted; it only affects the amplitude measurement, never the semantics.
    """
    n_before = sorted(numbers(before))
    n_after = sorted(numbers(after))
    numbers_ok = n_before == n_after

    neg_before = negation_count(before)
    neg_after = negation_count(after)
    negation_ok = neg_before == neg_after

    c_before = sorted(comparatives(before))
    c_after = sorted(comparatives(after))
    comparison_ok = c_before == c_after

    e_before = _entity_set(before)
    e_after = _entity_set(after)
    entities_ok = e_before == e_after

    cit_before = citations(before)
    cit_after = citations(after)
    citations_ok = cit_before == cit_after

    pt_before = pointers(before)
    pt_after = pointers(after)
    pointers_ok = pt_before == pt_after

    # Compared as classes, not as word forms. Swapping "associated" for
    # "correlated" is a wording change inside the correlational class and must
    # pass; turning "associated" into "causes" moves the sentence between
    # classes and must not, in either direction.
    cause_before = causal_terms(before)
    cause_after = causal_terms(after)
    corr_before = correlational_terms(before)
    corr_after = correlational_terms(after)
    relation_ok = (bool(cause_before) == bool(cause_after)
                   and bool(corr_before) == bool(corr_after))

    hedge = levels.conserved(before, after)
    hedge_ok, hedge_before, hedge_after = hedge[0], hedge[1], hedge[2]
    hedge_why = hedge[3] if len(hedge) > 3 else ""

    ratio = rewrite_ratio(before, after, span)
    rewrite_ok = ratio >= MIN_REWRITE_RATIO

    preserved = (numbers_ok and negation_ok and comparison_ok and entities_ok
                 and citations_ok and pointers_ok and relation_ok
                 and hedge_ok and rewrite_ok)

    reasons = []
    if not numbers_ok:
        reasons.append("数值由 %s 变为 %s" % (n_before, n_after))
    if not negation_ok:
        reasons.append("否定数量由 %d 变为 %d" % (neg_before, neg_after))
    if not comparison_ok:
        reasons.append("比较词由 %s 变为 %s" % (c_before, c_after))
    if not entities_ok:
        lost = sorted(e_before - e_after)
        gained = sorted(e_after - e_before)
        reasons.append("专名变化：丢失 %s，新增 %s" % (lost, gained))
    if not citations_ok:
        lost = sorted(cit_before - cit_after)
        gained = sorted(cit_after - cit_before)
        reasons.append("引用编号变化：丢失 %s，新增 %s" % (lost, gained))
    if not pointers_ok:
        lost = sorted("%s %s" % pair for pair in pt_before - pt_after)
        gained = sorted("%s %s" % pair for pair in pt_after - pt_before)
        reasons.append("图表公式指向变化：丢失 %s，新增 %s" % (lost, gained))
    if not relation_ok:
        reasons.append("因果与相关被互换：因果 %s→%s，相关 %s→%s"
                       % (cause_before, cause_after, corr_before, corr_after))
    if not hedge_ok:
        reasons.append(hedge_why)
    if not rewrite_ok:
        reasons.append("改写幅度过大：仅保留原文 %.0f%%，低于 %.0f%% 的最小编辑要求"
                       % (ratio * 100, MIN_REWRITE_RATIO * 100))

    return {
        "preserved": preserved,
        "numbers_preserved": numbers_ok,
        "negation_preserved": negation_ok,
        "comparison_preserved": comparison_ok,
        "entities_preserved": entities_ok,
        "citations_preserved": citations_ok,
        "pointers_preserved": pointers_ok,
        "relation_preserved": relation_ok,
        "hedge_preserved": hedge_ok,
        "hedge_before": hedge_before,
        "hedge_after": hedge_after,
        "hedge_label_before": levels.LABELS.get(hedge_before, "-"),
        "hedge_label_after": levels.LABELS.get(hedge_after, "-"),
        "rewrite_ratio": round(ratio, 4),
        "reason": "；".join(reasons) if reasons else
                  "数值、否定、比较、专名、引用、图表指向、因果相关与限定强度均未变化",
    }
