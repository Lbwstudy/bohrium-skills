"""How strongly a sentence commits to its claim, on a five-point scale.

Polishing is allowed to move words, not to move the strength of the claim. A
sentence that says a mechanism "may contribute" is not improved by becoming one
that says it "contributes"; that is a different paper. Before this module the
checker looked at numbers, negation, comparison direction and named entities,
which catches a changed digit but not a quietly deleted ``may``.

The scale runs from L1 (categorical) to L5 (barely a claim). What matters for
conservation is not the average but the weakest link: a paragraph is only as
hedged as its most hedged sentence part. ``weakest()`` returns that level, and
an edit that raises it has strengthened the claim.
"""

import re

# Ordered strongest to weakest. Longest surfaces first inside each alternative
# so "remains to be seen" is not read as "remains".
L1 = re.compile(
    r"\b(?:always|never|must|conclusively|certainly|definitely|undoubtedly|"
    r"proves?|proved|proven|demonstrates?|demonstrated|establishes?|"
    r"established|guarantees?|guaranteed|entirely|completely|absolutely|"
    r"solely|unequivocally)\b", re.I)

L2 = re.compile(
    r"\b(?:shows?|showed|shown|indicates?|indicated|clearly|evidently|"
    r"substantially|considerably|significantly|markedly|largely|mainly|"
    r"primarily|notably)\b", re.I)

L3 = re.compile(
    r"\b(?:suggests?|suggested|likely|probably|generally|typically|usually|"
    r"often|commonly|tends?|tended|relatively|somewhat|fairly|rather|"
    r"frequently)\b|\bin general\b|\bin most cases\b", re.I)

L4 = re.compile(
    r"\b(?:may|might|could|possibly|potentially|appears?|appeared|seems?|"
    r"seemed|approximately|roughly|nearly|almost|occasionally|rarely|"
    r"seldom|some|several)\b|\bup to\b|\bat least\b|\bat most\b", re.I)

L5 = re.compile(
    r"\b(?:arguably|presumably|conceivably|perhaps|debatable|questionable|"
    r"unclear|uncertain|uncertainty|speculative)\b|"
    r"\bremains? to be seen\b|\bto some extent\b|\bmore or less\b|"
    r"\bin some cases\b|\bnot (?:yet )?established\b", re.I)

SCALE = ((5, L5), (4, L4), (3, L3), (2, L2), (1, L1))

# Plain-language labels, used in the markdown report and in rejection reasons.
LABELS = {
    0: "无显式限定",
    1: "L1 断言式",
    2: "L2 强主张",
    3: "L3 中等",
    4: "L4 弱主张",
    5: "L5 仅为推测",
}


def counts(text):
    """How many surface forms of each level the text carries."""
    out = {}
    for level, pattern in SCALE:
        found = pattern.findall(text or "")
        if found:
            out[level] = len(found)
    return out


def weakest(text):
    """The most hedged level present, or 0 when the text hedges nothing.

    Higher number = weaker claim. ``weakest`` is the axis that must not move
    upward: a sentence that gains a ``may`` now claims less than it did.
    """
    present = counts(text)
    return max(present) if present else 0


def strongest(text):
    """The least hedged level present, or 0 when there is no hedge at all."""
    present = counts(text)
    return min(present) if present else 0


def label(text):
    return LABELS.get(weakest(text), LABELS[0])


def surfaces(text):
    """The actual hedge words, so a rejection can quote them."""
    rows = []
    for level, pattern in SCALE:
        for match in pattern.finditer(text or ""):
            rows.append({"level": level, "surface": match.group(0)})
    return rows


def conserved(before, after):
    """Does the edited text keep the same weakest commitment?

    Both directions are refused. Raising the weakest level means the edit
    strengthened a hedged claim; lowering it means the edit added a hedge the
    author did not write. Either way the paper now says something it did not
    say, which is the failure the rubric calls "偷偷加强或削弱结论".
    """
    before_level = weakest(before)
    after_level = weakest(after)
    if before_level == after_level:
        return True, before_level, after_level
    if after_level > before_level:
        why = ("限定强度被削弱：最弱限定由 %s 变为 %s，作者没有写这一层保留"
               % (LABELS.get(before_level, "-"), LABELS.get(after_level, "-")))
    else:
        why = ("限定强度被加强：最弱限定由 %s 变为 %s，原文的保留被去掉了"
               % (LABELS.get(before_level, "-"), LABELS.get(after_level, "-")))
    return False, before_level, after_level, why
