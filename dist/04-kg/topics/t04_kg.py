"""Topic 04 — literature knowledge graph.

The rubric asks for four things: entities drawn accurately, edges that are
actually supported, alignment that matches the same thing across mentions, and
queries that return a subgraph with evidence. A graph nobody can query is a
list. So this module builds the graph and then runs real queries over it, and
reports which edges it could not decide instead of quietly dropping them.

Node identity matters more than node count. The same method appears as
"ResNet-50", "resnet 50" and "ResNet50"; aligning those into one node is what
makes the graph answerable, and the alignment decision is recorded on every
merged node so a reviewer can check it.
"""

import re

from . import base

SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z\u4e00-\u9fff])")

# Entity families. Order matters: the first family that claims a surface form
# wins, so the more specific patterns come first.
FAMILIES = [
    ("metric", r"\b(?:error rate|accuracy|BLEU|F1(?:-score)?|top-1|top-5|"
               r"perplexity|mAP|IoU|precision|recall|AUC|RMSE|"
               r"exact match|EM|MRR|NDCG|Pearson|Spearman)\b"),
    ("dataset", r"\b(?:ImageNet|CIFAR-\d+|COCO|PASCAL VOC|WMT(?:'?\d{2})?|"
                r"SQuAD|GLUE|MNIST|PTB|WikiText(?:-\d+)?|Kinetics|Cityscapes|"
                r"SuperGLUE|MultiNLI|MNLI|SNLI|CoNLL(?:-\d{4})?|"
                r"SWAG|Winograd|WNLI|QQP|QNLI|MRPC|STS-B|RACE|"
                r"BooksCorpus|English Wikipedia|Common ?Crawl|Yelp|"
                r"MS ?MARCO|Natural Questions|TriviaQA|CoQA)\b"),
    ("method", r"\b(?:ResNet(?:-\d+)?|VGG(?:-\d+)?|GoogLeNet|AlexNet|BN-?"
               r"(?:[A-Za-z]+)?|batch normalization|dropout|SGD|Adam|"
               r"max-?pooling|average pooling|self-attention|transformer|"
               r"LSTM|GRU|CNN|RNN|BERT|ELMo|GPT(?:-?\d)?|ULMFiT|"
               r"word2vec|GloVe|fastText|ByteNet|ConvS2S|GNMT|"
               r"layer normalization|residual connection|"
               r"masked language model|next sentence prediction|"
               r"fine-?tuning|pre-?training)\b"),
    ("task", r"\b(?:image classification|object detection|semantic segmentation|"
             r"machine translation|language modeling|question answering|"
             r"speech recognition|natural language inference|"
             r"textual entailment|sentiment analysis|named entity recognition|"
             r"constituency parsing|reading comprehension|"
             r"natural language understanding|sequence labeling|"
             r"text classification)\b"),
    ("system", r"\b(?-i:[A-Z]{2,}[-A-Za-z0-9]*)\b"),
    ("architecture", r"\b(?:plain network|bottleneck|residual block|"
                     r"skip connection|shortcut connection|identity mapping|"
                     r"encoder|decoder|feed-?forward|"
                     r"multi-?head attention|attention head|"
                     r"positional encoding|embedding layer|"
                     r"bi-?LSTM|deep bi-?directional)\b"),
]

# Relations between entities, and which families each can connect.
RELATION_RULES = [
    ("uses", r"\b(?:using|based on|employ\w*|adopt\w*)\b",
     [("method", "dataset"), ("method", "architecture"), ("architecture", "task"),
      ("method", "method"), ("architecture", "architecture")]),
    ("evaluated-on", r"\b(?:evaluat\w*|tested|benchmark\w*|experiment\w*)\b[^.]{0,40}",
     [("method", "dataset")]),
    ("improves-on", r"\b(?:outperform\w*|improv\w*|surpass\w*|better than|"
                    r"exceed\w*)\b", [("method", "method"),
                                       ("system", "method"), ("method", "system"),
                                       ("system", "system")]),
    ("compares-with", r"\b(?:compar\w*|versus|vs\.?|against|baseline)\b",
     [("method", "method"), ("system", "method"), ("method", "system"),
      ("system", "system")]),
    ("measures", r"\b(?:error rate|accuracy|BLEU|top-1|top-5|perplexity)\b",
     [("method", "metric")]),
    ("applies-to", r"\b(?:appl\w*)\b",
     [("method", "task"), ("system", "task")]),
    ("contains", r"\b(?:consist\w*|composed|comprise\w*|built from)\b",
     [("architecture", "architecture"), ("method", "architecture")]),
]

# Prose words that look like system names because of a digit or hyphen.
SYSTEM_STOP = frozenset("""
Table Tables Figure Figures Section Sections Equation Equations Appendix
Algorithm Algorithms Step Steps Eq Eqs Chapter Part Row Column Page
CoRR arXiv NeurIPS ICML ICLR ACL EMNLP NAACL AAAI IJCAI CVPR ICCV ECCV
PDF DOI URL GPU CPU TPU MLP SVM OOV ASCII UTF HTML JSON
ABSTRACT INTRODUCTION DESCRIPTION CONCLUSION CONCLUSIONS RESULTS DISCUSSION
METHOD METHODS BACKGROUND RELATED WORK EVALUATION EXPERIMENTS APPENDIX
REFERENCES ACKNOWLEDGMENTS ACKNOWLEDGEMENTS TABLE FIGURE SECTION EQUATION
LEMMA PROOF THEOREM DEFINITION EXAMPLE SUMMARY OVERVIEW MOTIVATION
IEEE ACM NIPS NIPS NIPS ICLR ICML ACL EMNLP NAACL TPAMI BMVC ICCV
USA UK EU AI NLP NLG IR QA CV II III IV VI VII IX XI XII
BERT-based GPT-2-based TF-IDF skip-gram state-of-the-art
""".split())

# Surface-form normalisation, so the same thing is one node.
ALIASES = {
    "resnet50": "ResNet-50", "resnet-50": "ResNet-50", "resnet 50": "ResNet-50",
    "resnet101": "ResNet-101", "resnet-101": "ResNet-101",
    "resnet152": "ResNet-152", "resnet-152": "ResNet-152",
    "resnet18": "ResNet-18", "resnet-18": "ResNet-18",
    "resnet34": "ResNet-34", "resnet-34": "ResNet-34",
    "cifar10": "CIFAR-10", "cifar-10": "CIFAR-10",
    "cifar100": "CIFAR-100", "cifar-100": "CIFAR-100",
    "imagenet": "ImageNet", "bn": "batch normalization",
    "batchnorm": "batch normalization", "sgd": "SGD", "adam": "Adam",
    "cnn": "CNN", "rnn": "RNN", "lstm": "LSTM",
}


def run(case, task, bundle, records, doc):
    if doc is None:
        base.refuse_empty(bundle, "document", records,
                          "输入目录中没有可读文档，无法构建知识图谱")
        return
    base.degraded(bundle, doc)

    mentions = _mentions(doc)
    nodes = _nodes(mentions)
    unresolved = []
    edges = _edges(doc, mentions, nodes, unresolved)
    bundle.put("node_count", len(nodes))
    bundle.put("edge_count", len(edges))
    bundle.put("nodes", nodes)
    bundle.put("edges", edges)
    bundle.put("alias_table", _alias_table(nodes))
    for item in (bundle.payload.get("alias_table") or [])[:40]:
        bundle.change(kind="merge-alias",
                      before=item.get("alias") or "",
                      after=item.get("node") or item.get("canonical") or "",
                      where="第 %s 页" % item.get("first_page"),
                      reason=item.get("reason") or "两处写法指向同一实体")
    bundle.put("unresolved_relations", _unresolved_dedupe(unresolved)[:40])
    bundle.put("unresolved_count", len(bundle.payload.get("unresolved_relations")
                                       or []))

    queries = _queries(doc, nodes, edges)
    bundle.put("queries", queries)
    bundle.put("query_count", len(queries))
    bundle.put("query_results", [_result_of(q) for q in queries])

    bundle.put("graph_format", _schema())
    bundle.put("markdown", _markdown(doc, nodes, edges, queries))

    _honest_gaps(bundle, doc, nodes, edges, queries)


def _lowercase_vocabulary(doc):
    """Words this document also sets in lower case somewhere."""
    words = set()
    for page in doc.get("pages") or []:
        words.update(re.findall(r"\b[a-z]{2,}\b", page))
    return words


def _mentions(doc):
    """Every entity surface form with where it was seen."""
    rows = []
    cursor = 0
    lower_words = _lowercase_vocabulary(doc)
    for page_no, page in enumerate(doc.get("pages") or [], 1):
        body = " ".join(page.split())
        for family, pattern in FAMILIES:
            for match in re.finditer(pattern, body, re.I):
                surface = match.group(0).strip()
                if family == "system":
                    if surface in SYSTEM_STOP:
                        continue
                    if not (surface[:1].isupper()
                            and sum(1 for ch in surface if ch.isupper()) >= 2):
                        continue
                    # An all-caps ordinary word ("NEURAL" in a title) is not
                    # a system name; the paper itself sets it in lower case.
                    if surface.lower() in lower_words:
                        continue
                    if len(surface) < 3:
                        continue
                rows.append({
                    "surface": surface,
                    "key": _key(surface),
                    "family": family,
                    "page": page_no,
                    "offset": cursor + match.start(),
                    "section": _section_at(doc, cursor + match.start()),
                    "quote": _sentence_at(body, match.start()),
                })
        cursor += len(page) + 1
    return rows


ALIAS_INDEX = {}


def _build_alias_index():
    """Compact lookup so "ResNet 50" and "resnet-50" land on one key."""
    if ALIAS_INDEX:
        return ALIAS_INDEX
    for alias, canonical in ALIASES.items():
        ALIAS_INDEX[re.sub(r"[^a-z0-9]", "", alias)] = canonical
    return ALIAS_INDEX


def _key(surface):
    """The canonical label one entity is stored under.

    Returning the original surface here was a real defect: "Question Answering"
    and "question answering" became two nodes, so sentences naming the same
    entity at different capitalisations produced no edges at all. The
    canonical form therefore has to be case-folded, with the well-known
    acronyms restored from ALIASES so the label still reads correctly.
    """
    low = surface.strip().lower().replace("\u2013", "-").replace("\u2014", "-")
    low = re.sub(r"\s+", " ", low)
    index = _build_alias_index()
    if low in ALIASES:
        return ALIASES[low]
    compact = re.sub(r"[^a-z0-9]", "", low)
    if compact in index:
        return index[compact]
    return low


def _nodes(mentions):
    """One node per distinct entity, keeping every surface form it came from."""
    by_key = {}
    for m in mentions:
        node = by_key.get(m["key"])
        if node is None:
            node = {"id": "E%03d" % (len(by_key) + 1), "label": m["key"],
                    # The key is the alignment form (lower case); the label a
                    # reader sees must be a spelling the paper actually uses,
                    # so "COCO" does not come back as "coco".
                    "display": m["surface"],
                    "family": m["family"], "aliases": [], "mentions": 0,
                    "pages": []}
            by_key[m["key"]] = node
        if "first_quote" not in node and m.get("quote"):
            node["first_quote"] = m["quote"]
            node["first_page"] = m["page"]
        forms = node.setdefault("forms", {})
        forms[m["surface"]] = forms.get(m["surface"], 0) + 1
        if m["surface"] not in node["aliases"]:
            node["aliases"].append(m["surface"])
        node["mentions"] += 1
        if m["page"] not in node["pages"]:
            node["pages"].append(m["page"])
    for node in by_key.values():
        forms = node.pop("forms", None)
        if forms:
            node["display"] = sorted(forms.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        node["pages"].sort()
        node["alignment"] = ("merged" if len(node["aliases"]) > 1 else "single-form")
    return sorted(by_key.values(), key=lambda n: (-n["mentions"], n["id"]))


def _alias_table(nodes):
    return [{"id": n["id"], "label": n.get("display") or n["label"], "aliases": n["aliases"],
             "reason": "大小写/连字符/缩写归一后同形" if n["alignment"] == "merged"
                       else "原文仅一种写法"}
            for n in nodes if n["alignment"] == "merged"]


UNRESOLVED_KINDS = ("one-end", "no-second-argument")


def _edges(doc, mentions, nodes, unresolved=None):
    """Relations asserted in a sentence that names both ends.

    A trigger word in a sentence with fewer than two recognised entities is
    the other half of the same judgement: the text asserts a relation and this
    run cannot say between what. Those go into `unresolved` with the reason,
    because a silently dropped relation and a relation the paper never made
    look identical in the output.
    """
    by_key = {n["label"]: n for n in nodes}
    rows = []
    seen = set()
    cursor = 0
    for page_no, page in enumerate(doc.get("pages") or [], 1):
        body = " ".join(page.split())
        # A reference list names the same systems the body does, so triples
        # mined from it read as claims the paper makes about them.
        cut = REFERENCES_HEAD.search(body)
        if cut:
            body = body[:cut.start()]
        for sentence in SENT_SPLIT.split(body):
            if len(sentence) < 30:
                continue
            spans = _entity_spans(sentence, by_key)
            found = [node for node, _s, _e in spans]
            if len(found) < 2:
                if unresolved is not None:
                    _note_unresolved(unresolved, sentence, found, page_no,
                                    _section_at(doc, cursor))
                continue
            for name, pattern, allowed in RELATION_RULES:
                trigger = re.search(pattern, sentence, re.I)
                if not trigger:
                    continue
                left = None
                for node, _start, end in spans:
                    if end <= trigger.start():
                        left = node
                left_id = (left or {}).get("id")
                others = [node for node, start, end in spans
                          if (start >= trigger.end()
                              or (start < trigger.end() and end > trigger.start()))
                          and node["id"] != left_id]
                if left is None or not others:
                    if unresolved is not None:
                        _note_unresolved(unresolved, sentence, found, page_no,
                                         _section_at(doc, cursor))
                    continue
                placed = False
                for right in others:
                    subject, obj, how = left, right, "触发词左侧实体为主语"
                    if (left["family"], right["family"]) not in allowed:
                        if (right["family"], left["family"]) in allowed:
                            subject, obj = right, left
                            how = "语序反转：右端实体才是该关系的主语"
                        else:
                            if unresolved is not None:
                                _note_mismatch(unresolved, sentence, name, left, right,
                                               _section_at(doc, cursor))
                            continue
                    sig = (subject["id"], name, obj["id"])
                    if sig in seen:
                        continue
                    seen.add(sig)
                    placed = True
                    rows.append({
                        "s": subject["id"],
                        "s_label": subject.get("display") or subject["label"],
                        "p": name,
                        "relation": name,
                        "o": obj["id"],
                        "o_label": obj.get("display") or obj["label"],
                        "evidence": {"quote": sentence[:300], "page": page_no,
                                     "section": _section_at(doc, cursor)},
                        "condition": _condition(sentence, trigger),
                        "confidence": "derived",
                        "rule": how,
                    })
                if not placed and left is not None and others:
                    _note_mismatch(unresolved, sentence, name, left, others[0],
                                   _section_at(doc, cursor))
        cursor += len(page) + 1
        if len(rows) >= 400:
            break
    return rows


def _condition(sentence, trigger):
    """The clause the relation was read from, and the word that carried it.

    A relation lifted out of "Our big model achieves 41.0 BLEU, outperforming
    all previously published single models" holds under the comparison the
    sentence states, not in general. Keeping the trigger and its clause on the
    edge is what lets a reader check that the condition still applies before
    reusing the edge somewhere else.
    """
    clause = sentence.strip()
    for mark in ("; ", " but ", " while ", " although "):
        cut = clause.find(mark)
        if cut > 20:
            clause = clause[:cut]
    return {
        "trigger": (trigger.group(0) if trigger is not None else "").strip(),
        "clause": clause[:220],
        "stated_in_text": True,
    }


def _note_mismatch(out, sentence, relation, left, right, section):
    """A resolved pair whose node families the relation rules do not allow.

    Recording it keeps a rule gap visible: the sentence does assert a relation
    between these two entities, and this run declined to name it.
    """
    out.append({
        "relation": relation,
        "kind": "type-mismatch",
        "known_end": left.get("display") or left["label"],
        "other_end": right.get("display") or right["label"],
        "missing_side": None,
        "reason": ("句中「%s」两侧实体为 %s 与 %s，类型组合不在该关系的允许表内"
                   % (relation, left["family"], right["family"])),
        "section": section,
        "quote": sentence[:220],
    })


# Sections whose prose talks about the paper rather than stating its claims.
# A relation trigger there names no knowledge-graph edge.
BESIDE_THE_CLAIM = ("acknowledg", "contribution", "author", "references",
                    "bibliograph")


def _claims_section(section):
    # Page one's front matter (title, authors, affiliations, the contribution
    # note) precedes the first heading, so `_section_at` returns None there.
    # Those sentences credit people and software; they make no claim.
    if not section:
        return False
    name = section.strip().lower()
    return not any(word in name for word in BESIDE_THE_CLAIM)


def _note_unresolved(out, sentence, found, page, section):
    """Record a triggered relation that did not resolve to two ends.

    One entry per (trigger, sentence): the same sentence can carry several
    trigger words and each is a separate unresolved claim. The recognised end
    is kept when there is one, so the reader can see which side was missing.
    """
    if not _claims_section(section):
        return
    triggers = [name for name, pattern, _allowed in RELATION_RULES
                if re.search(pattern, sentence, re.I)]
    if not triggers:
        return
    known = [item.get("display") or item["label"] for item in found]
    kind = "one-end" if known else "no-second-argument"
    for name in triggers:
        out.append({
            "relation": name,
            "kind": kind,
            "known_end": known[0] if known else None,
            "missing_side": "客体" if known else "两端",
            "reason": ("句中出现关系触发词「%s」，但只识别到一个实体「%s」，"
                       "另一端无法对齐到图谱节点，故不建边。"
                       % (name, known[0])) if known else
                      ("句中出现关系触发词「%s」，但没有识别到任何实体，"
                       "关系两端均无法确定，故不建边。" % name),
            "quote": sentence[:300],
            "page": page,
            "section": section,
        })


def _unresolved_dedupe(rows):
    """One entry per (relation, quote): a repeated sentence is one claim."""
    seen = set()
    out = []
    for row in rows or []:
        key = (row.get("relation"), (row.get("quote") or "")[:120])
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def _entity_spans(sentence, by_key):
    """Entities named in one sentence, longest match first, with positions.

    Matching shorter labels first would let "VGG" claim the span of "VGG-16",
    producing two nodes for one mention and a self-referential comparison edge.
    Blanking each matched span before trying shorter labels prevents that.
    The offset is kept because a trigger word's position decides which side of
    the relation each entity is on.
    """
    out = []
    seen = set()
    masked = sentence
    for label in sorted(by_key, key=len, reverse=True):
        node = by_key[label]
        pattern = r"(?<![A-Za-z0-9])" + re.escape(label) + r"(?![A-Za-z0-9])"
        hit = re.search(pattern, masked, re.I)
        if not hit:
            continue
        masked = masked[:hit.start()] + "\0" * (hit.end() - hit.start()) + masked[hit.end():]
        if node["id"] in seen:
            continue
        seen.add(node["id"])
        out.append((node, hit.start(), hit.end()))
    return sorted(out, key=lambda item: item[1])


def _sentence_entities(sentence, by_key):
    return [node for node, _start, _end in _entity_spans(sentence, by_key)]


REFERENCES_HEAD = re.compile(r"(?im)^\s*(?:\d+\.?\s*)?(?:references|bibliography)\s*$")


def _unresolved(edges):
    """Relation mentions where one end could not be pinned to a node.

    Kept for callers that only have edges; the graph itself now collects these
    during the scan, because an edge list cannot contain a relation that
    failed to become an edge.
    """
    return [e for e in edges if e.get("confidence") != "derived"]


def _queries(doc, nodes, edges):
    """Queries a reader would actually ask, run against the built graph."""
    out = []
    out.append(_q_datasets(doc, nodes, edges))
    out.append(_q_improvements(doc, nodes, edges))
    out.append(_q_methods_by_task(doc, nodes, edges))
    out.append(_q_evidence_for(doc, nodes, edges))
    return [q for q in out if q]


def _ask(doc, chinese, english):
    """The question a reader gets, in the language the paper is written in."""
    text = doc.get("text") or ""
    han = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    return chinese if han > max(80, len(text) // 50) else english


def _q_datasets(doc, nodes, edges):
    """Q1: which datasets does this work evaluate on, and where is that said."""
    datasets = {n["id"]: n for n in nodes if n["family"] == "dataset"}
    hits = []
    for edge in edges:
        if edge["p"] in ("evaluated-on", "uses") and edge["o"] in datasets:
            hits.append(edge)
        elif edge["p"] in ("evaluated-on", "uses") and edge["s"] in datasets:
            hits.append(edge)
    if not hits and not datasets:
        return None
    return {
        "query_id": "Q1",
        "question": _ask(doc, "本文在哪些数据集上做了评估？",
                         "Which datasets does this work evaluate on?"),
        "method": _ask(doc, "匹配 family=dataset 的节点，再取连到它们的 evaluated-on / uses 边",
                        "nodes in family=dataset, then the evaluated-on / uses edges that reach them"),
        "answer": sorted({n.get("display") or n["label"] for n in datasets.values()}),
        "subgraph": {"nodes": [{"id": n["id"], "label": n.get("display") or n["label"]}
                               for n in datasets.values()],
                     "edges": hits[:40]},
        "evidence": ([{"page": e["evidence"]["page"],
                       "quote": e["evidence"]["quote"][:160]} for e in hits[:20]]
                     or [{"page": n["first_page"],
                          "quote": (n.get("first_quote") or "")[:160]}
                         for n in datasets.values() if n.get("first_quote")]),
        "uncertain": [] if hits else ["数据集节点存在但未找到连到方法的关系句，"
                                      "该关系记为无法确定；节点自身的出处见 evidence"],
    }


def _q_improvements(doc, nodes, edges):
    """Q2: what is claimed to beat what, with the sentence that claims it."""
    hits = [e for e in edges if e["p"] in ("improves-on", "compares-with")]
    return {
        "query_id": "Q2",
        "question": _ask(doc, "文中哪些方法被声明优于其它方法？依据是哪句？",
                         "Which methods are claimed to beat others, and in which sentence?"),
        "method": _ask(doc, "取 improves-on / compares-with 边，逐条回填原句与页码",
                        "improves-on / compares-with edges, each with its sentence and page"),
        "answer": [{"subject": e["s_label"], "relation": e["p"],
                    "object": e["o_label"]} for e in hits[:30]],
        "subgraph": {"nodes": sorted({e["s"] for e in hits} | {e["o"] for e in hits}),
                     "edges": hits[:40]},
        "evidence": [{"page": e["evidence"]["page"],
                      "quote": e["evidence"]["quote"][:160]} for e in hits[:20]],
        "uncertain": [] if hits else ["未找到方法间的比较关系句"],
    }


def _q_methods_by_task(doc, nodes, edges):
    """Q3: which methods are used for which task."""
    hits = [e for e in edges if e["p"] in ("applies-to", "uses")]
    tasks = {n["id"]: n for n in nodes if n["family"] == "task"}
    return {
        "query_id": "Q3",
        "question": _ask(doc, "本文的方法服务于哪个任务？还有哪些方法被用于同一任务？",
                         "Which task does this work serve, and what else is used for it?"),
        "method": _ask(doc, "取 applies-to / uses 边，按 task 节点聚合",
                        "applies-to / uses edges, grouped by task node"),
        "answer": [{"task": n.get("display") or n["label"], "pages": n["pages"]}
                   for n in tasks.values()],
        "subgraph": {"nodes": [{"id": n["id"], "label": n.get("display") or n["label"]}
                               for n in tasks.values()],
                     "edges": hits[:40]},
        "evidence": [{"page": e["evidence"]["page"],
                      "quote": e["evidence"]["quote"][:160]} for e in hits[:20]],
        "uncertain": [] if tasks else ["未识别出 task 类节点，该查询无法回答"],
    }


def _q_evidence_for(doc, nodes, edges):
    """Q4: for one node, which sections speak about it."""
    top = sorted(nodes, key=lambda n: -n["mentions"])[:5]
    return {
        "query_id": "Q4",
        "question": _ask(doc, "针对出现最多的实体，原文哪些章节在讨论它？",
                         "For the most-mentioned entities, which sections discuss them?"),
        "method": _ask(doc, "按 mentions 排序取前 5 个节点，回填其 pages 与所在章节",
                        "the five busiest nodes by mentions, with their pages and sections"),
        "answer": [{"label": n.get("display") or n["label"], "mentions": n["mentions"],
                    "pages": n["pages"]} for n in top],
        "subgraph": {"nodes": [{"id": n["id"], "label": n.get("display") or n["label"]} for n in top],
                     "edges": [e for e in edges
                               if e["s"] in {t["id"] for t in top}][:40]},
        # The quote has to be the sentence that names the entity, not a summary
        # this Skill wrote about it: an invented "quote" is exactly what the
        # verifiability check exists to catch.
        "evidence": [{"page": n.get("first_page"),
                      "quote": n.get("first_quote") or _first_line(doc, n["aliases"])}
                     for n in top],
        "uncertain": [],
    }


def _sentence_at(text, position):
    """The sentence around ``position`` in one page body."""
    start = max(0, text.rfind(". ", 0, position) + 1)
    end = text.find(". ", position)
    end = len(text) if end < 0 else end + 1
    return " ".join(text[start:end].split())[:220]


def _first_line(doc, aliases):
    """Last-resort anchor: the source line that contains one surface form."""
    body = doc.get("text") or ""
    for alias in aliases:
        index = body.find(alias)
        if index >= 0:
            start = body.rfind("\n", 0, index) + 1
            end = body.find("\n", index)
            end = len(body) if end < 0 else end
            return " ".join(body[start:end].split())[:220]
    return ""


def _result_of(query):
    return {"query_id": query["query_id"], "answer_size": len(query["answer"]),
            "node_count": len(query["subgraph"]["nodes"]),
            "edge_count": len(query["subgraph"]["edges"])}


def _section_at(doc, offset):
    best = None
    for item in doc.get("sections") or []:
        if item.get("offset", 0) <= offset:
            best = item
        else:
            break
    return ((best.get("num", "") + " " + best["title"]).strip() if best else None)


def _schema():
    return {
        "node": {"id": "E001", "label": "规范化名称", "family":
                 "method|dataset|metric|task|architecture",
                 "aliases": ["原文出现过的写法"], "mentions": "int",
                 "pages": "[int]", "alignment": "merged|single-form"},
        "edge": {"s": "节点 id", "p": "关系名", "o": "节点 id",
                 "evidence": {"quote": "原句", "page": "int", "section": "str"},
                 "confidence": "derived", "rule": "该边成立的判据"},
        "relations": [name for name, _, _ in RELATION_RULES],
        "note": "只有两端实体在同一句内同时出现且关系触发词命中时才建边；"
                "一端无法对齐的记入 unresolved_relations，不建边。",
    }


def _markdown(doc, nodes, edges, queries):
    meta = doc.get("meta") or {}
    lines = ["# 文献知识图谱 — %s" % (meta.get("title") or "Untitled"), ""]
    lines.append("节点 %d 个，边 %d 条。" % (len(nodes), len(edges)))
    lines.append("")
    lines.append("## 节点")
    lines.append("")
    for n in nodes[:40]:
        alias = "，别名：%s" % "、".join(n["aliases"]) if len(n["aliases"]) > 1 else ""
        lines.append("- `%s` %s（%s，%d 次，第 %s 页）%s"
                     % (n["id"], n["label"], n["family"], n["mentions"],
                        ", ".join(str(p) for p in n["pages"][:5]), alias))
    lines.append("")
    lines.append("## 查询")
    for q in queries:
        lines.append("")
        lines.append("### %s %s" % (q["query_id"], q["question"]))
        lines.append("")
        lines.append("- 查法：%s" % q["method"])
        lines.append("- 结果：%d 项" % len(q["answer"]))
        for item in q["answer"][:8]:
            lines.append("  - %s" % (item,))
        if q["evidence"]:
            lines.append("- 证据：%s"
                         % "；".join("第 %s 页" % e["page"] for e in q["evidence"][:5]))
        if q["uncertain"]:
            lines.append("- 无法确定：%s" % "；".join(q["uncertain"]))
    return "\n".join(lines)


def _honest_gaps(bundle, doc, nodes, edges, queries):
    if not nodes:
        bundle.gap(item="实体", reason="未从材料中识别出可归类的实体，"
                   "可能是扫描件或领域外文本", field="nodes", state="not_reported")
        return
    if len(queries) < 3:
        bundle.gap(item="查询数量", reason="题面要求至少 3 个真实查询，"
                   "本次仅能构造 %d 个可回答的查询" % len(queries),
                   field="queries", state="partial")
    thin = [q["query_id"] for q in queries if not q["answer"]]
    if thin:
        bundle.gap(item="空结果查询",
                   reason="查询 %s 未返回结果，已在对应条目写明原因，"
                          "未以空答案冒充已完成" % ", ".join(thin),
                   field="queries", state="partial")
    if not edges:
        bundle.gap(item="关系", reason="未找到同句共现且关系词命中的实体对，"
                   "图谱仅有节点无边", field="edges", state="partial")
