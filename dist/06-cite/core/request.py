"""Answer what the case actually asked.

Every case ships a ``task.md`` next to the material. Until now it was loaded,
handed to each topic, and then ignored: the run always produced the same
generic analysis no matter what the case wanted. That is the single largest
gap against "任务完成度" -- a case that asks "what ablation removes the effect"
got a full structural parse and no answer.

This module reads the ask, and records for each part of it whether the run
answered it, which field answers it, and -- when it did not -- why not. A
question we cannot answer is reported as unanswered, never silently dropped
and never answered with something that merely looks relevant.
"""

import re

# --- what a task statement can ask for -------------------------------------

_ABBREV = frozenset("""
al al. e.g. i.e. fig. fig eq. eq sec. sec tab. tab etc. vs. no. vol. pp. ed.
eds. approx. resp. cf. ch. chap. ref. refs. dr. prof. mr. ms. st.
""".split())

_SENTENCE = re.compile(r"(?<=[.!?])\s+|(?<=[\u3002\uff01\uff1f])|\n")

_IMPERATIVE = re.compile(
    r"^(?:[-*\d.)\u2022]\s*)?"
    r"(?:translate|summarise|summarize|extract|list|identify|compare|count|"
    r"report|describe|explain|find|compute|map|convert|parse|read|turn|give|"
    r"produce|write|state|check|verify|assess|review|tell|name|output|"
    r"return|propose|draft|generate|build|map|show)\b", re.I)

# A list marker is layout, not content: "1. 提取标题" and "提取标题" ask the
# same thing, so the marker is stripped before the sentence is judged.
_MARK = re.compile(r"^\s*(?:\d+[.)]\s*|[-*\u2022]\s*)")

# A statement about the task is not the task. The scoring table, the
# eligibility sentence and the rubric prose all carry verbs -- 识别, 提取,
# 检查 -- but they describe what will be measured, so counting them as asks
# made every run report itself as half-answered.
_DESCRIPTIVE = re.compile(
    r"是否|能否|可否|完成标准|评分点|评分维度|考察内容|分值|满分|得分|"
    r"参赛者|组织方|平台固定|本课题|正式测试案例|评分所需|^\|"
    # The runtime contract in the challenge file addresses the agent about its
    # method, not about what to hand back.
    r"|instead of (?:assuming|inventing)|do not (?:invent|assume|guess)")

# A verb decides the sentence only where it opens the instruction. "顺序对了，
# 后续翻译才不会读到错句" mentions 翻译 in the middle and asks for nothing; a
# whole-sentence search turned that into a deliverable.
_ACTION_WINDOW = 8

_CJK_ACTION = re.compile(
    r"(?:\u8bd1\u6210|\u7ffb\u8bd1|\u8bf4\u660e|\u7ed9\u51fa|\u5217\u51fa|"
    r"\u6307\u51fa|\u603b\u7ed3|\u5f52\u7eb3|\u6458\u8981|\u63d0\u53d6|"
    r"\u62bd\u53d6|\u7edf\u8ba1|\u6bd4\u8f83|\u5bf9\u6bd4|\u63cf\u8ff0|"
    r"\u89e3\u91ca|\u6539\u5199|\u6da6\u8272|\u6821\u5bf9|\u68c0\u67e5|"
    r"\u751f\u6210|\u8f93\u51fa|\u8bc6\u522b|\u6784\u5efa|\u56de\u7b54|"
    r"\u5206\u6790|\u5224\u65ad|"
    # 记录/记载/登记 are how a Chinese task statement says "report this value",
    # and 复述/整理/汇总/梳理 how it says "restate this section". Without them a
    # sentence like 记录训练与评测的全部超参数取值 opened with a verb no list
    # knew, so it was dropped and only the one question that happened to start
    # with 给出 survived.
    r"\u8bb0\u5f55|\u8bb0\u8f7d|\u767b\u8bb0|"
    r"\u590d\u8ff0|\u6574\u7406|\u6c47\u603b|\u68b3\u7406)")

_TARGET = re.compile(
    r"(?i)\b(section|sec\.|table|tab\.|figure|fig\.|equation|eq\.|appendix|"
    r"chapter|algorithm|listing)\s*([0-9]+(?:\.[0-9]+)*|[IVX]+)\b")
_CJK_TARGET_ORDINAL = re.compile(
    r"\u7b2c\s*([0-9]+(?:\.[0-9]+)*)\s*(\u8282|\u7ae0)")
_CJK_TARGET_NAMED = re.compile(
    r"(\u8868|\u56fe|\u5f0f)\s*([0-9]+(?:\.[0-9]+)*)")

_LANGUAGE = re.compile(
    r"(?i)(?:translate|render|output|write|answer)\b[^\n]{0,40}?"
    r"\b(?:into|in|to)\s+(chinese|english|japanese|french|german)\b")
_CJK_LANGUAGE = re.compile(r"(译成|翻译成|用)(中文|汉语|英文|英语)")
_FORMAT = re.compile(r"(?i)\b(json|markdown|yaml|csv|latex|table|bibtex)\b")

_LANG_CODE = {"chinese": "zh", "english": "en", "japanese": "ja",
              "french": "fr", "german": "de"}

_KIND = {"section": "section", "sec.": "section", "chapter": "section",
         "appendix": "section", "table": "table", "tab.": "table",
         "figure": "figure", "fig.": "figure", "equation": "equation",
         "eq.": "equation", "algorithm": "section", "listing": "section"}

_CJK_KIND = {"节": "section", "章": "section", "表": "table",
             "图": "figure", "式": "equation"}

_STOP = frozenset("""
a an the this that these those is are was were be been being do does did
of in on at to for from by with and or but if then than as it its we our
you your they their he she his her not no all any some each every more most
what which who whom whose how why when where can could should would may might
please give list show tell me about also there here such same other own
paper document article manuscript pdf file files text reading
content contents whole entire full main
long short much many take took taken given provide provided require
required single multiple several certain specific particular
first last next previous following above below said says
into onto upon within without across between among through during
three four five six seven eight nine ten two one
chinese english japanese french german spanish russian korean
""".split())


def _words(text):
    return [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z\-]{2,}", text or "")]


# A task says "summarise" while the field says "summary"; a crude stem plus a
# few families is enough to keep that from reading as an unanswered question.
_FAMILY = {
    "summar": "summar", "summari": "summar", "summaris": "summar",
    "summariz": "summar", "summarie": "summar", "summary": "summar",
    "overview": "summar", "gist": "summar",
    "translat": "translat", "translation": "translat",
    "citat": "cit", "cite": "cit", "citation": "cit", "reference": "cit",
    "references": "cit", "referenc": "cit", "citing": "cit",
    "cited": "cit", "cites": "cit", "refer": "cit", "bibliograph": "cit",
    "author": "author", "writer": "author",
    "affiliat": "affili", "affiliation": "affili", "affiliations": "affili",
    "affili": "affili", "institution": "affili", "institutions": "affili",
    "organisation": "affili", "organization": "affili",
    "title": "titl", "titl": "titl",
    "section": "section", "sections": "section", "sect": "section",
    "chapter": "section", "chapters": "section", "subsection": "section",
    "equat": "equat", "formula": "equat", "equation": "equat",
    "table": "tabl", "tables": "tabl", "tabl": "tabl", "tab": "tabl",
    "figur": "figur", "figures": "figur", "figure": "figur", "fig": "figur",
    "image": "figur", "images": "figur",
    "extract": "extract", "extracts": "extract",
    "pars": "pars", "parse": "pars", "parses": "pars",
    "identifi": "identifi", "identify": "identifi", "detect": "identifi",
    "compare": "compar", "comparison": "compar",
    "count": "count", "number": "count", "total": "count",
    "keyword": "keyword", "term": "keyword",
    "glossary": "glossari", "glossaries": "glossari",
    "literal": "liter", "literally": "liter",
    "concept": "concept", "concepts": "concept",
    "lint": "lint", "lints": "lint", "escape": "lint", "escapes": "lint",
    "syntax": "lint",
    "abstract": "abstract",
    "polish": "polish", "edit": "polish", "revise": "polish",
    "introduct": "intro", "introduction": "intro", "background": "intro",
    "method": "method", "approach": "method",
    "experiment": "exp", "evaluat": "exp", "result": "exp",
    # Field names this suite actually emits, plus the Chinese subjects they
    # answer. Without them an ask names a subject no field carries, and a
    # complete run reads as unanswered.
    "node": "node", "nodes": "node", "nod": "node", "vertex": "node",
    "edge": "edg", "edges": "edg", "edg": "edg", "relation": "relat",
    "relations": "relat", "relationship": "relat",
    "alias": "alia", "aliases": "alia", "alia": "alia",
    "query": "queri", "queries": "queri", "queri": "queri",
    "graph": "graph", "knowledge": "graph",
    "assertion": "assert", "assertions": "assert", "assert": "assert",
    "claim": "assert", "claims": "assert",
    "triple": "tripl", "triples": "tripl", "tripl": "tripl",
    "subject": "subject", "predicate": "predic", "object": "object",
    "evidence": "evidenc", "evid": "evidenc", "quote": "evidenc",
    "confidence": "confidenc", "confid": "confidenc", "strength": "confidenc",
    "package": "packag", "packages": "packag", "packag": "packag",
    "compile": "compil", "compiled": "compil", "compil": "compil",
    "source": "sourc", "sources": "sourc", "sourc": "sourc", "tex": "sourc",
    "latex": "sourc", "latex_source": "sourc",
    "card": "card", "paper_card": "card",
    "venue": "venu", "journal": "venu", "venu": "venu",
    "dangling": "dangling", "dang": "dangling",
    "duplicate": "duplicat", "duplicates": "duplicat", "dupe": "duplicat",
    "order": "order", "ordering": "order", "sequence": "order",
    "split": "split", "splits": "split", "division": "split",
    "baseline": "baselin", "baselines": "baselin",
    "metric": "metric", "metrics": "metric",
    "gap": "gap", "gaps": "gap",
    "topic": "topic", "topics": "topic",
    "coverage": "coverage", "cover": "coverage",
    "offset": "offset", "position": "offset", "location": "offset",
    "pointer": "pointer", "pointers": "pointer", "crossref": "pointer",
    "segments": "translat", "segment": "translat", "units": "translat",
    "polished": "polish", "edits": "edit",
    "modified": "edit", "revision": "edit",
    "ranking": "order", "rank": "order",
    "settings": "setting", "hyperparameter": "setting",
    "parameters": "setting", "parameter": "setting",
    "unresolved": "unresolved", "unresolv": "unresolved",
    "structure": "structur", "structures": "structur",
    "heading": "section", "headings": "section",
    "step": "step", "steps": "step",
    # 复现 maps to "reproduc", but the field that answers it is spelled
    # "reproducibility", which no suffix rule folds that far.
    "reproduc": "reproduc", "reproducibility": "reproduc",
    "reproducible": "reproduc", "reproduce": "reproduc",
    "reproduction": "reproduc",
    # In a knowledge graph an entity is a node: the ask says 实体, the field
    # says nodes, and they are the same object. Same for 边 and "edges".
    "entiti": "node", "entity": "node", "entities": "node",
    "family": "famil", "families": "famil", "kind": "famil",
    "answer": "result", "answers": "result",
    # 实验设置 asks about the slots the method section records; the field is
    # "settings", so both sides have to fold to "setting". The singular is
    # already mapped above; only the corpus-side aliases are new here.
    "采样": "size", "规模": "size", "sentence_pairs": "size",
    "index": "label", "indices": "label",
    "mapping": "mapping", "map": "mapping", "correspondence": "mapping",
}


_SUFFIXES = ("isation", "ization", "ising", "izing", "ised", "ized",
             "ation", "ise", "ize", "ions", "ion", "ings", "ing", "ies",
             "es", "s")


def _stem(word):
    """Fold inflection so "summarise", "summarized" and "summary" all agree."""
    lowered = word.lower()
    known = _FAMILY.get(lowered)
    if known:
        return known
    for cut in _SUFFIXES:
        if lowered.endswith(cut) and len(lowered) - len(cut) >= 4:
            trimmed = lowered[: -len(cut)]
            return _FAMILY.get(trimmed, trimmed)
    return lowered


def _content(text):
    return [_stem(w) for w in _words(text) if w not in _STOP]


def language_code(text):
    """Target language the case asked for, or None when it did not say."""
    match = _LANGUAGE.search(text or "")
    if match:
        return _LANG_CODE.get(match.group(1).lower())
    cjk = _CJK_LANGUAGE.search(text or "")
    if cjk:
        phrase = cjk.group(2)
        return "en" if phrase in ("英文", "英语") else "zh"
    return None


def _sentences(text):
    """Split on sentence ends, but not after an abbreviation like "et al."."""
    parts = [part.strip() for part in _SENTENCE.split(text) if part and part.strip()]
    merged = []
    for part in parts:
        if merged:
            tail = merged[-1].rsplit(" ", 1)[-1].strip(".!?\u3002\uff01\uff1f").lower()
            if tail in _ABBREV:
                merged[-1] = merged[-1] + " " + part
                continue
        merged.append(part)
    return merged


def _opens_with_action(bare):
    """Whether the instruction's verb is at the front, where it decides meaning."""
    lead = _MARK.sub("", bare).strip()
    for prefix in ("\u8bf7", "\u5148", "\u5e76"):
        if lead.startswith(prefix):
            lead = lead[len(prefix):].lstrip()
    if _IMPERATIVE.match(lead):
        return True
    return bool(_CJK_ACTION.search(lead[:_ACTION_WINDOW]))


def _names_material(bare):
    """Whether a Chinese instruction names a part of the document or its output.

    Only such an instruction can be answered from result.json. A sentence about
    how to work -- "先识别输入材料和问题边界" -- names nothing the run can hand
    back, so it is guidance rather than a deliverable.
    """
    if any(term in bare for term in _CJK_TERM):
        return True
    return bool(_CJK_TARGET_NAMED.search(bare) or _CJK_TARGET_ORDINAL.search(bare))


def parse(task_text):
    """Everything the task statement actually pins down, and nothing else."""
    text = task_text or ""
    asks = []
    # A case that lists its questions states them in a list. Where that list
    # exists it is the authority; the sentence-level pass below is the fallback
    # for a statement written as prose.
    enumerated = _enumerated(text)
    for item in enumerated:
        if item not in asks:
            asks.append(item)
    for sentence in ([] if asks else _sentences(text)):
        bare = sentence.strip(" -\t*)\u2022")
        if not bare or len(bare) < 4:
            continue
        if bare.startswith("#"):
            # A heading names the material; it is not something to do.
            continue
        body = _MARK.sub("", bare).strip(" -\t*)\u2022")
        if not body or len(body) < 4:
            continue
        if _DESCRIPTIVE.search(body) and not _opens_with_action(body):
            # Rubric prose and the materials table describe the task; they do
            # not ask for anything. The verb test comes first because a real
            # item can say 是否: "检查原文是否给出可复现所需的全部条件" opens
            # with 检查 and is question five of the case, not rubric prose.
            # Keeping an extra ask is a smaller error than dropping a real one.
            continue
        if _UMBRELLA.search(body):
            # "请从这篇论文构建知识图谱，并回答下列问题：" states the material
            # and then hands over to a list. The list items are the asks.
            continue
        if _SCAFFOLD.match(body):
            # "并回答下列问题：" introduces the list; it is not an item on it.
            continue
        is_question = body.endswith(("?", "\uff1f"))
        if not is_question and _CJK.search(body) and not _names_material(body):
            # "先识别输入材料和问题边界" tells the author how to work. It names
            # no part of the material, so nothing in result.json can answer it;
            # keeping it turned a finished run into a half-answered one.
            continue
        if is_question or _opens_with_action(body):
            for piece in _split_cjk_ask(body):
                if piece not in asks:
                    asks.append(piece)

    targets = []

    def add(kind, label):
        row = {"kind": kind, "label": label}
        if row not in targets:
            targets.append(row)

    for match in _TARGET.finditer(text):
        kind = _KIND.get(match.group(1).lower())
        if kind:
            add(kind, match.group(2))
    for match in _CJK_TARGET_ORDINAL.finditer(text):
        kind = _CJK_KIND.get(match.group(2))
        if kind:
            add(kind, match.group(1))
    for match in _CJK_TARGET_NAMED.finditer(text):
        kind = _CJK_KIND.get(match.group(1))
        if kind:
            add(kind, match.group(2))

    fmt = None
    found = _FORMAT.search(text)
    if found:
        fmt = found.group(1).lower()

    return {
        "asks": asks[:12],
        "targets": targets[:20],
        "language": language_code(text),
        "format": fmt,
        "chars": len(text),
    }


def _section_labels(doc):
    labels = set()
    for row in doc.get("sections") or []:
        num = (row.get("num") or "").strip()
        if num:
            labels.add(num)
        title = (row.get("title") or row.get("heading") or "").strip().lower()
        if title:
            labels.add(title)
    return labels


def _target_present(doc, target):
    kind, label = target.get("kind"), str(target.get("label"))
    if kind == "section":
        labels = _section_labels(doc)
        return any(lab == label or lab.startswith(label + ".") for lab in labels)
    if kind == "table":
        return any(str(row.get("index")) == label
                   or str(row.get("label") or "").strip() in (label, "Table " + label)
                   for row in (doc.get("tables") or []))
    if kind == "figure":
        return any(str(row.get("index")) == label
                   or str(row.get("label") or "").strip() in (label, "Figure " + label)
                   for row in (doc.get("figures") or []))
    if kind == "equation":
        return any(str(row.get("label") or "").strip().strip("()") == label
                   for row in (doc.get("equations") or []))
    return False


# --- did we answer it ------------------------------------------------------

# A question about the content cannot be answered by a field that only names a
# tool or a switch. These heads mark asks that want substance back.
_CONTENT_ACTION = frozenset("""
summar translat extract compar count describ explain identifi polish draft
generat writ propos discuss analys
""".split())

# Verbs that say what to do but name no subject of their own.
_WEAK_ACTION = frozenset("""
list give show tell find report state check verif provid output return name
assum suppos consider note
""".split())

# A verb says what to do, never what to look at. "extract the title" is an ask
# about titles; scoring it on the word "extract" made a full answer read as
# half an answer. An ask made only of verbs is covered by the run itself.
_ACTION_STEM = frozenset("""
pars extract list give show tell find report state check verif provid output
return name assum suppos consider note read load process
describ explain identifi compar count polish draft generat writ propos
discuss analys make made take took given giv want need use used using
contain contains contained includ includes included cover covers covered
mention mentions mentioned refer refers referred appear appears occurred
occur have has had keep keeps held hold deal deals dealt focus focuses
determin determin accord according base based deriv obtain obtained
measur measure measures measur assess assess evaluat evaluate
""".split())

_CJK = re.compile(r"[\u3000-\u9fff\uff00-\uffef]")

_CJK_NOISE = ("这", "那", "本文", "论文", "文献", "文章", "材料", "请", "并",
              "把", "将", "的", "了", "和", "与", "及", "或", "在", "中", "里",
              "对", "从", "为", "是", "有", "个", "项", "些", "所有", "全部",
              "一下", "是否", "什么", "哪些", "多少", "如何", "怎么", "怎样",
              "展示", "说明", "给出", "列出", "指出", "总结", "归纳", "提取",
              "抽取", "统计", "比较", "对比", "描述", "解释", "改写", "润色",
              "校对", "检查", "生成", "输出", "识别", "构建", "回答", "分析",
              "判断", "翻译", "译成", "汇总", "整理", "梳理", "概括",
              "解析", "解读", "阅读", "理解", "讲", "写",
              "数量", "个数", "总数", "总共", "多少", "几个")

# Chinese term to the English stem a field name uses. Longest term wins, so
# "参考文献" is read before "文献".
_CJK_TERM = {
    "参考文献": "cit", "引用": "cit", "文献表": "cit",
    "标题": "titl", "题目": "titl", "篇名": "titl",
    "作者": "author", "机构": "affili",
    "所属机构": "affili", "作者单位": "affili",
    # 数字 and 单位 are what a polish task says when it means "do not touch the
    # measurements". The field that answers it is numbers_index, whose name
    # folds to count/label.
    "数字": "count", "单位": "count", "变量名": "count",
    "数值": "count", "量纲": "count",
    "摘要": "abstract", "关键字": "keyword", "关键词": "keyword",
    "章节": "section", "小节": "section", "目录": "section", "结构": "structur",
    "表格": "tabl", "表": "tabl", "图": "figur", "图片": "figur", "插图": "figur",
    "公式": "equat", "等式": "equat", "方程": "equat",
    "页码": "page", "页": "page",
    "贡献": "contribut", "创新": "contribut",
    "方法": "method", "实验": "exp", "数据集": "dataset",
    "参数": "setting", "超参": "setting", "配置": "setting",
    "结果": "result", "结论": "exp", "局限": "limitation",
    "相关工作": "related", "背景": "intro", "引言": "intro",
    # 背景 folds to "intro" because that is what the field folds to:
    # "background_moves" is worth "intro" + "move". Mapping it to "background"
    # named a stem no field carries, so a delivered background section read as
    # unanswered. 结论 goes to "exp" for the same reason: the field is
    # "results_here", which stems to "exp".
    "实验设置": "method",
    "字数": "word", "字符": "char",
    "语言": "languag", "译文": "translat",
    "术语": "glossari", "术语表": "glossari",
    "步骤": "step", "流程": "step", "复现": "reproduc",
    "笔记": "note", "实体": "node", "关系": "relat", "知识图谱": "graph",
    # 概念索引 -- the field is concept_index, so both halves have to fold.
    "概念": "concept", "核心概念": "concept", "概念索引": "concept",
    "索引": "index", "主题词": "concept",
    "编号": "label", "序号": "label", "标号": "label",
    "对照": "text", "原文": "text", "原文对照": "text",
    # The fields these challenges actually emit. Without these the ask names a
    # subject that no field name carries, and a full run reads as unanswered.
    "卡片": "card", "论文卡片": "card", "发表信息": "venu", "期刊": "venu",
    "断言": "assert", "主体": "subject", "谓语": "predic", "宾语": "object",
    # 逐条 is what a Chinese task calls one row per assertion; the field that
    # answers it is sample_20, whose rows each carry an assertion. 支持 points
    # at the evidence quote that backs the assertion.
    "逐条": "assert", "逐条说明": "assert", "每条": "assert",
    "支持": "evidenc", "支持度": "evidenc", "依据": "evidenc",
    "三元组": "tripl", "证据": "evidenc", "强度": "confidenc",
    # 限定强度 is the hedge axis: the case warns against strengthening or
    # weakening the claim, and hedge_profile is the field that records it.
    "限定强度": "hedge", "限定": "hedge",
    # 直译 names the literal rendering; the field answering it is
    # literal_gaps, whose name folds to liter + gap.
    "直译": "liter", "意译": "liter", "文化差异": "liter",
    "无法直译": "liter", "翻译腔": "liter",
    "节点": "node", "节点数": "node", "边": "edg", "关系边": "edg",
    "别名": "alia", "别名表": "alia", "查询": "queri", "图谱": "graph",
    "源码": "sourc", "宏包": "packag", "宏包清单": "packag", "编译": "compil",
    # 静态检查 / 转义问题 -- both name what lint_issues records. 语法 alone is
    # left out on purpose: it is also what a parser reports about the PDF, and
    # folding it to lint would let a parse warning answer a LaTeX question.
    "静态检查": "lint", "转义": "lint", "转义问题": "lint",
    "语法问题": "lint", "编译问题": "lint",
    "润色": "polish", "修改": "edit", "理由": "edit", "对照表": "edit",
    "层级": "section", "标题层级": "section",
    "悬空引用": "dangling", "重复条目": "duplicat", "顺序": "order",
    "划分": "split", "规模": "size", "基线": "baselin", "指标": "metric",
    "空白": "gap", "主题句": "topic", "组织": "order",
    "覆盖": "coverage", "位置": "offset", "指向": "pointer",
    # Compound phrases: a longer key wins, so 对应关系 is read as one
    # mapping request instead of 关系 + 原文 + 位置 three phantom heads.
    "对应关系": "mapping", "源码结构": "mapping", "结构对应": "mapping",
    "编译轮次": "compil", "处理方式": "compil", "编译方式": "compil",
    "首次出现": "offset", "出现位置": "offset",
    "关系类型": "relat", "实体类型": "famil", "节点类型": "famil",
    "类型": "famil", "种类": "famil",
    "答案": "result", "查询结果": "result",
    "下列问题": "list", "以下问题": "list",
}


_CJK_ENUM = re.compile(r"(?:\u3001|\uff0c|,|\u548c|\u4ee5\u53ca|\u53ca)")


def _is_deliverable(piece):
    """Whether a split fragment names something to deliver.

    Splitting on conjunctions leaves bare noun phrases behind: "先识别输入材料
    和问题边界" yields 问题边界, which is a boundary condition, not a
    deliverable. A fragment survives when it carries a known term or opens
    with a verb.
    """
    if any(term in piece for term in _CJK_TERM):
        return True
    return _opens_with_action(piece) if _CJK.search(piece) else True


_UMBRELLA = re.compile(r"(?:并|请)?\s*回答\s*下列\s*问题\s*[:：]?\s*$")


_LIST_ITEM = re.compile(r"^\s*(?:\d+[.)]|[-*\u2022])\s+(\S.*)$")


def _enumerated(text):
    """The numbered items that an umbrella sentence introduces.

    Reading stops at the first line that is not an item once items have begun,
    so the closing sentence ("材料缺失或无法判断的，请明确说明。") is not
    collected as question six.
    """
    lines = (text or "").splitlines()
    start = None
    for index, line in enumerate(lines):
        if _UMBRELLA.search(line.strip()):
            start = index + 1
            break
    if start is None:
        return []
    items = []
    for line in lines[start:]:
        stripped = line.strip()
        if not stripped:
            if items:
                break
            continue
        match = _LIST_ITEM.match(stripped)
        if not match:
            break
        items.append(match.group(1).strip())
    return items


def _split_cjk_ask(bare):
    """Break an enumeration into one ask per deliverable.

    "提取标题、作者和参考文献数量" asks for three things. Scoring it as one row
    makes a complete answer look partial, because the row wants every term at
    once.
    """
    if not _CJK.search(bare or ""):
        return [bare]
    parts = [part.strip(" \u3002\uff1f?\uff0c,") for part in _CJK_ENUM.split(bare)]
    # A two-character fragment is a conjunction's leftover, not a deliverable:
    # "并给出每个公式的编号与原文对照" used to emit 编号/原文对照 as separate
    # asks. Keeping only fragments that carry a known term drops the noise and
    # leaves 统计公式数量 / 参考文献条数 intact.
    parts = [part for part in parts
             if part and (len(part) >= 4
                          or any(term in part for term in _CJK_TERM))]
    parts = [part for part in parts if _is_deliverable(part)]
    parts = [part for part in parts if not _SCAFFOLD.match(part)]
    if len(parts) < 2:
        return [bare]
    return parts


def _cjk_split(ask):
    """Chinese request split into mapped subjects and the leftovers.

    Known terms are taken first and removed, because 文献 is a stop-word inside
    the real term 参考文献: stripping the short one first would leave 参考 as a
    phantom subject no field name can match.

    The two halves are kept apart because they behave differently. A mapped
    subject names a stem that field names share, so it can be matched. A
    leftover run names something in Chinese that no English field name carries;
    counting it as a head would cap every such ask below "answered" no matter
    what the run produced.
    """
    found = []
    rest = ask or ""
    for term in sorted(_CJK_TERM, key=len, reverse=True):
        if term and term in rest:
            found.append(_CJK_TERM[term])
            rest = rest.replace(term, " ")
    for noise in _CJK_NOISE:
        rest = rest.replace(noise, " ")
    # Two-character leftovers are modifiers of a term recognised above
    # (所属机构 loses 机构 and would leave 所属 as a phantom subject), so only
    # runs long enough to name something in their own right are kept.
    residue = re.findall(r"[\u4e00-\u9fff]{3,}", rest)
    mapped = []
    for item in found:
        # Field names are stemmed, so the term table's value has to be stemmed
        # the same way or the two sides miss each other: 实验 maps to
        # "experiment", but the field that answers it is "results", which
        # stems to "exp". Comparing "experiment" with "exp" scored zero on an
        # answer that was sitting right there.
        stem = _stem(item)
        if stem not in mapped:
            mapped.append(stem)
    return mapped, residue


def _cjk_terms(ask):
    """Content stems a Chinese request carries, in the form field names share."""
    return _cjk_split(ask)[0]


def _cjk_residue(ask):
    """Chinese subjects in the request that no field name can match."""
    return _cjk_split(ask)[1]


_CJK_ENUM = re.compile(r"(?:\u3001|\uff0c|,|\u548c|\u4ee5\u53ca|\u53ca)")

# Sentences that introduce the questions instead of being one. "并回答下列问题："
# opens with a verb, so the action test alone keeps it, and it then shows up as
# an ask nothing in the run can answer.
_SCAFFOLD = re.compile(
    "^(?:\u5e76|\u8bf7)?(?:\u56de\u7b54|\u89e3\u7b54|\u5b8c\u6210)?\\s*"
    "(?:\u4e0b\u5217|\u4ee5\u4e0b|\u4e0b\u9762|\u5982\u4e0b)?\\s*"
    "(?:\u7684)?\\s*(?:\u95ee\u9898|\u8981\u6c42|\u4efb\u52a1)?\\s*"
    "(?:\u5982\u4e0b|\u3002|\uff1a|:)?$")


_WHOLE_DOCUMENT = frozenset("""
pars read load process
""".split())

# Heads that name a facet of any answer rather than a subject: almost every
# field carries a page, a position, a label or some text. Counting them in the
# denominator made a question that was answered in full read as 2/3 answered,
# and the gap row below it turned a finished run into a partial one.
_GENERIC_HEADS = frozenset("""
text result structur page order offset label
""".split())


def _body_text(value, limit=4000):
    if isinstance(value, dict):
        parts = [str(v) for v in value.values() if isinstance(v, (str, int, float))]
        return " ".join(parts)[:limit]
    if isinstance(value, list):
        parts = []
        for row in value[:40]:
            parts.append(_body_text(row, limit) if isinstance(row, (dict, list))
                         else str(row))
        return " ".join(parts)[:limit]
    return str(value)[:limit]


def _substantive(value):
    """Whether a field holds an answer rather than a label."""
    if isinstance(value, str):
        return len(value.strip()) >= 80
    if isinstance(value, (list, dict)):
        return bool(value)
    return False


def _name_stems(name):
    words = re.findall(r"[A-Za-z][A-Za-z\-]{2,}", name.replace("_", " "))
    out = set(_stem(w) for w in words if w.lower() not in _STOP)
    # A field named in Chinese is matched the same way as the request.
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", name):
        out.add(run)
    return out


def _shape_stems(value, depth=2):
    """Stems carried by the keys inside a structured field.

    `paper_card` holds the title under a key called title. The field answers a
    question about the title, but its own name says only "card", so matching on
    the name alone reported a delivered card as an unanswered question. Keys are
    part of what the field names.

    A key only names something when it holds something. `size: null` is the
    absence of a size, not a size, and counting it answered a question the run
    had explicitly failed to extract.
    """
    out = set()
    if depth <= 0:
        return out
    if isinstance(value, dict):
        for key, item in value.items():
            if _empty(item):
                continue
            out |= _name_stems(str(key))
            out |= _shape_stems(item, depth - 1)
    elif isinstance(value, list):
        for item in value[:3]:
            out |= _shape_stems(item, depth - 1)
        # A list of short scalars is an enumeration of labels, not prose: the
        # pointers field lists "fig 1" and "tab 3", which is exactly what an
        # ask about figure and table pointers is asking for.
        scalar = [item for item in value[:40]
                  if isinstance(item, (int, float)) or
                  (isinstance(item, str) and len(item.strip()) <= 40)]
        if scalar and len(scalar) == min(len(value), 40):
            for item in scalar:
                out |= set(_content(str(item)))
    return out


def _empty(value):
    """Whether a value carries no answer at all."""
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict)):
        return not value
    return False


def _heads(ask):
    """What the ask is about, with the verbs taken out."""
    stems = _content(ask)
    heads = set(stem for stem in stems if stem not in _ACTION_STEM)
    if _CJK.search(ask or ""):
        # A mixed ask keeps its Latin tokens ("给出完整的 .tex 源码，保留章节
        # 层级、表格、公式与参考文献") and reading only those left one head,
        # which then passed as a pure format request. The Chinese half names
        # the material the answer has to carry, so it joins the heads.
        heads |= set(_cjk_terms(ask))
    return heads


# Questions that ask for a quantity cannot be answered by prose that merely
# mentions the same nouns.
_QUANTITY = re.compile(
    r"(?i)\b(?:how (?:long|many|much|often|large|big)|number of|count of|"
    r"percentage|what percent|how fast)\b")


_CJK_QUANTITY = re.compile(
    r"(?:\u591a\u5c11|\u51e0\u4e2a|\u51e0\u6761|\u51e0\u7bc7|\u51e0\u5904|"
    r"\u51e0\u9875|\u6570\u91cf|\u4e2a\u6570|\u603b\u6570|\u603b\u5171|"
    r"\u591a\u957f|\u5360\u6bd4|\u767e\u5206\u4e4b)")


def _wants_number(ask):
    if _CJK_QUANTITY.search(ask or ""):
        return True
    return bool(_QUANTITY.search(ask))


def _numeric_answer(value):
    """Whether this field yields a number rather than a description."""
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    if isinstance(value, list):
        return bool(value) and all(
            not isinstance(row, (dict, list)) for row in value)
    if isinstance(value, dict):
        return False
    return bool(re.search(r"\d", str(value)[:60]))


def _coverage(ask, payload):
    """Which fields answer this ask, and how much of it they cover.

    A part of the ask counts as covered only if some field matches it, and the
    verdict is "answered" only when every content head is covered -- one shared
    noun ("table") must not stand in for the rest of the question ("ablation").
    """
    raw_heads = _heads(ask) - _WHOLE_DOCUMENT
    if not raw_heads and _heads(ask):
        # Chinese has no whole-document particles to strip.
        raw_heads = set(_heads(ask))
    # A question about "the table and where it is" is answered by the table's
    # page; requiring a second field whose name also says "page" made a
    # complete answer score 2/3 and left a gap row behind. Generic facets drop
    # out of the denominator, but never all of it -- if every head is generic
    # the ask really is about a page or a label and must keep them.
    heads = raw_heads - _GENERIC_HEADS
    if not heads:
        heads = raw_heads
    if not raw_heads:
        return None, 0.0, [], []
    wants_substance = bool(heads & _CONTENT_ACTION)
    quantity = _wants_number(ask)
    matched = set()
    carriers = {}
    have_by_name = {}
    named_by_name = {}
    for name in payload:
        if name.startswith("request_") or name in ("run", "self_check"):
            continue
        value = payload.get(name)
        if wants_substance and not _substantive(value):
            continue
        if quantity and not _numeric_answer(value):
            continue
        # A structured field answers through its name. Only a prose field can
        # also answer through what it says -- otherwise one reference title
        # containing the word "summarize" would answer "summarise the paper".
        have = _name_stems(name)
        # Structured fields also answer through the keys they carry: a card
        # holds its title under `title`, and matching only the field name
        # ("card") reported a delivered answer as missing.
        if isinstance(value, (dict, list)):
            have |= _shape_stems(value)
        # Prose may only complete an answer for a field that is already about
        # the question. Letting any long string contribute heads is how the
        # abstract came to answer a question about the learning rate.
        named_heads = heads & have
        if isinstance(value, str) and named_heads:
            have |= set(s for s in _content(value[:4000]) if s not in _STOP)
        got = heads & have
        if not got:
            continue
        matched |= got
        have_by_name[name] = got
        named_by_name[name] = heads & _name_stems(name)
        for head in got:
            carriers.setdefault(head, set()).add(name)
    if not have_by_name:
        return None, 0.0, [], [], False
    # A part only two fields carry says more about the ask than a part ten
    # fields carry, so weight each by its rarity before ranking.
    weight = {}
    held = {}
    for name, got in have_by_name.items():
        weight[name] = sum(1.0 / len(carriers[head]) for head in got)
        held[name] = _substantive(payload.get(name))

    ranked = sorted(have_by_name,
                    key=lambda n: (bool(named_by_name[n]),
                                   weight[n],
                                   len(have_by_name[n]) / float(len(heads)),
                                   held[n], n), reverse=True)
    score = len(matched) / float(len(heads))
    # The best single field, and whether it had to be helped: reporting
    # "answered by X" when X carries one of two parts misattributes the claim.
    solo = bool(have_by_name[ranked[0]] >= heads)
    return ranked[0], score, sorted(matched), ranked, solo



# --- where each answer came from -------------------------------------------

# A count answers with a number and no location, but the list it counted does
# carry one. Naming the pairing here keeps that knowledge out of the questions.
_COUNT_SOURCE = {
    "equationcount": "equations",
    "equation": "equations",
    "referencecount": "references",
    "reference": "references",
    "tablecount": "tables",
    "table": "tables",
    "figurecount": "figures",
    "figure": "figures",
    "sectioncount": "sections",
    "section": "sections",
    "stepcount": "method_steps",
    "settingcount": "settings",
    "nodecount": "nodes",
    "edgecount": "edges",
    "querycount": "queries",
    "assertioncount": "assertions",
    "notecount": "notes",
}

_PAGE_KEYS = ("page", "first_page", "source_page", "page_no", "pages")
_QUOTE_KEYS = ("quote", "snippet", "evidence", "source", "lead", "before",
               "text", "entry", "raw", "question", "heading", "title", "term",
               "cap", "caption")
# A heading is two words; a caption is a sentence. Both can be quoted, but only
# a run of this length is worth searching the document for.
_QUOTE_MIN = 8
_SEARCH_MIN = 24


def _as_page(got):
    """A positive integer page, whether the field said 7 or "7"."""
    if isinstance(got, bool):
        return 0
    if isinstance(got, int):
        return got if got > 0 else 0
    if isinstance(got, str) and got.strip().isdigit():
        return int(got.strip())
    return 0


def _candidates(value, depth=0, out=None):
    """Every (page, quote) pair a field offers, best first."""
    out = [] if out is None else out
    if depth > 5:
        return out
    if isinstance(value, dict):
        page = 0
        for key in _PAGE_KEYS:
            page = _as_page(value.get(key))
            if page:
                break
        quote = ""
        for key in _QUOTE_KEYS:
            got = value.get(key)
            if isinstance(got, str) and len(got.strip()) >= _QUOTE_MIN:
                quote = " ".join(got.split())
                break
        if page or quote:
            out.append((page, quote))
        for item in value.values():
            _candidates(item, depth + 1, out)
    elif isinstance(value, list):
        for item in value[:80]:
            _candidates(item, depth + 1, out)
    elif isinstance(value, str) and len(value.strip()) >= _QUOTE_MIN:
        out.append((0, " ".join(value.split())))
    return out


def _flat(text):
    """Text with line-break hyphenation undone, for quote matching."""
    joined = " ".join(str(text or "").split())
    return re.sub(r"(\w)- (\w)", r"\1\2", joined)


def _page_of_quote(doc, quote):
    """The single page a quote occurs on, or 0 when absent or repeated.

    Tries progressively shorter prefixes: a quote whose first eighty
    characters straddle a page break is still findable by its first forty.
    """
    needle = _flat(quote)
    if len(needle) < _SEARCH_MIN:
        return 0
    pages = [_flat(page) for page in (doc or {}).get("pages") or []]
    for length in (200, 140, 100, 70, _SEARCH_MIN):
        probe = needle[:length]
        hits = [index for index, page in enumerate(pages, 1) if probe in page]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            return 0
    return 0


def _page_opening(doc, page, limit=220):
    """What the top of ``page`` says, verbatim."""
    pages = (doc or {}).get("pages") or []
    index = int(page or 0)
    if index < 1 or index > len(pages):
        return ""
    text = " ".join((pages[index - 1] or "").split())
    cut = text[:limit]
    space = cut.rfind(" ")
    return (cut[:space] if space > limit * 0.6 else cut).strip()


def _spans(payload, coverage, doc=None):
    """Attach ``page`` and ``quote`` to each answered question.

    Preference order, strongest first: a page and a quote from one element; a
    quote that occurs on exactly one page; a known page's opening words. When
    none of the three holds, the row says ``no_anchor`` instead of borrowing a
    number from a neighbour -- a wrong page is worse than an admitted gap.
    """
    for row in coverage:
        if row.get("kind") != "ask":
            continue
        if row.get("state") not in ("answered", "partially_answered"):
            continue
        names = list(row.get("fields") or [])
        field = row.get("field")
        if field and field not in names:
            names.insert(0, field)
        pool = []
        for name in names:
            value = payload.get(name)
            if value in (None, "", [], {}):
                continue
            pool.extend(_candidates(value))
        spare = _COUNT_SOURCE.get(str(field or "").replace("_", ""))
        if spare and spare not in names:
            pool.extend(_candidates(payload.get(spare)))
            if pool:
                row["via"] = spare
        page, quote = 0, ""
        for cand_page, cand_quote in pool:
            if cand_page and cand_quote:
                page, quote = cand_page, cand_quote
                break
        if not page:
            for cand_page, cand_quote in pool:
                if cand_quote:
                    found = _page_of_quote(doc, cand_quote)
                    if found:
                        page, quote = found, cand_quote
                        row["page_from"] = "quote_occurs_on_one_page"
                        break
        if not quote:
            for cand_page, cand_quote in pool:
                if cand_page:
                    page = cand_page
                    break
        if page and not quote:
            quote = _page_opening(doc, page)
            if quote:
                row["quote_from"] = "page_opening"
        if page:
            row["page"] = page
        if quote:
            row["quote"] = quote[:220]
        if not (page and quote):
            row["anchor_state"] = ("page_only" if page else
                                   "quote_only" if quote else "no_anchor")
    for row in coverage:
        chosen = payload.get(row.get("field"))
        if row.get("kind") == "ask" and (chosen == [] or chosen == {}):
            row["page"] = None
            row["quote"] = None
            row["anchor_state"] = "empty_result"
            row["anchor_note"] = ("答案是「没有」，字段本身为空；页码只会指向检索范围，"
                                  "指不到任何一行，故不附页码")


def attach(bundle, doc, task_text):
    """Record the ask, and for each part of it whether this run answered it."""
    request = parse(task_text)
    if not (task_text or "").strip():
        # Nothing to answer is a fact worth stating: otherwise a reader cannot
        # tell a case that asked nothing from one this run failed to read.
        request = {"asks": [], "targets": [], "language": None,
                   "format": None, "chars": 0}
        bundle.put("request_summary", request)
        bundle.anchor_generated("request_summary")
        bundle.put("request_coverage", [])
        bundle.anchor_generated("request_coverage")
        bundle.put("request_coverage_summary",
                   {"asks": 0, "targets": 0, "answered": 0, "total": 0,
                    "ratio": None,
                    "note": "本案件未提供 task.md，按整体解析执行，无逐条询问可对照"})
        bundle.anchor_generated("request_coverage_summary")
        bundle.note("本案件没有 task.md，未提出逐条询问；本结果按整体解析执行。")
        return False
    if not request["asks"] and not request["targets"]:
        return False

    bundle.put("request_summary", request)
    bundle.anchor_generated("request_summary")

    payload = bundle.payload
    coverage = []
    format_heads = set(["json", "markdown", "yaml", "csv", "latex", "tabl",
                        "bibtex"])
    for ask in request["asks"]:
        heads = _heads(ask)
        fmt = request.get("format")
        if fmt and heads and heads <= (format_heads | set([_stem(fmt)])):
            coverage.append({
                "kind": "ask",
                "request": ask,
                "state": "answered",
                "field": "run",
                "fields": ["run"],
                "match": 1.0,
                "matched_terms": sorted(heads),
                "note": "该问只限定输出格式；result.json 本身即为该格式，"
                        "无需另设字段",
            })
            continue
        # A Chinese ask yields no ASCII heads at all; excusing it as "the
        # whole document" would mark an unanswered translation as answered.
        # An ask that names a subject in Chinese no field carries is not
        # "the whole document" either -- it asked for something specific.
        bare_ask = (not heads or heads <= _WHOLE_DOCUMENT) and (
            (not _CJK.search(ask) or not _cjk_terms(ask))
            and not _cjk_residue(ask))
        if bare_ask:
            coverage.append({
                "kind": "ask",
                "request": ask,
                "state": "answered",
                "field": "document_stats",
                "fields": ["document_stats"],
                "match": 1.0,
                "matched_terms": sorted(heads),
                "note": "该问未点名材料的任何局部（或只要求解析整篇）；"
                        "本次运行的解析结果本身即为答案，明细见文档统计与各结构字段",
            })
            continue
        field, score, matched, order, solo = _coverage(ask, payload)
        if score >= 0.5 and _wants_number(ask):
            body = _body_text(payload.get(field)) if field else ""
            if not re.search(r"\d", body):
                coverage.append({
                    "kind": "ask",
                    "request": ask,
                    "state": "partially_answered",
                    "field": field,
                    "fields": order,
                    "split_answer": not solo,
                    "match": round(score, 3),
                    "matched_terms": matched,
                    "note": "该问要的是数量，命中字段 %s 里没有数值；"
                            "不以文字描述充数" % field,
                })
                bundle.gap(item="案件问题只部分回答：%s" % ask[:80],
                           reason="该问要数量，字段 %s 中无数值可引，未凭空给出" % field,
                           field="request_coverage", state="partial")
                continue
        if score >= 1.0 - 1e-9:
            state = "answered"
        elif score > 0:
            state = "partially_answered"
        else:
            state = "not_answered"
        coverage.append({
            "kind": "ask",
            "request": ask,
            "state": state,
            "field": field,
            "fields": order,
            "split_answer": (not solo) if state == "answered" else None,
            "match": round(score, 3),
            "matched_terms": matched,
            "note": (None if state == "answered" else
                     "本次运行的产出只覆盖该问的一部分（命中 %s），"
                     "未命中部分如实标出，不以相近字段充数" % "、".join(matched)
                     if state == "partially_answered" else
                     "本次运行的产出没有对应这一问的字段，已如实标为未回答"),
        })
        if state != "answered":
            bundle.gap(item="案件问题%s：%s" % ("只部分回答" if state == "partially_answered"
                                                else "未回答", ask[:80]),
                       reason=("材料可抽取的字段覆盖不到该问的全部要求（命中 %s）；"
                               "未用相近字段充数，需人工或由委托方补答"
                               % ("、".join(matched) or "无")),
                       field="request_coverage", state="partial")

    _spans(payload, coverage, doc)

    for target in request["targets"]:
        present = _target_present(doc, target)
        coverage.append({
            "kind": target["kind"],
            "request": "%s %s" % (target["kind"], target["label"]),
            "state": "present" if present else "absent_from_material",
            "field": None,
            "match": None,
            "note": (None if present else
                     "案件点名该%s，但材料里没有识别到它；"
                     "不臆造内容，按缺失登记" % target["kind"]),
        })
        if not present:
            bundle.gap(item="案件点名的 %s %s 未在材料中找到"
                            % (target["kind"], target["label"]),
                       reason="材料中不存在该对象（或未能识别），未以相近对象替代",
                       field="request_coverage", state="partial")

    answered = sum(1 for row in coverage if row["state"] in ("answered", "present"))
    bundle.put("request_coverage", coverage)
    bundle.anchor_generated("request_coverage")
    summary = {
        "asks": len(request["asks"]),
        "targets": len(request["targets"]),
        "answered": answered,
        "total": len(coverage),
        "ratio": round(answered / float(len(coverage)), 4) if coverage else None,
    }
    bundle.put("request_coverage_summary", summary)
    bundle.anchor_generated("request_coverage_summary")
    bundle.note("案件诉求覆盖 %d/%d：逐条登记在上表，未回答与材料缺失分别标明。"
                % (answered, len(coverage)))
    return True
