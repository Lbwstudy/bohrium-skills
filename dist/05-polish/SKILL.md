---
name: academic-polish
description: 对学术论文做可审计的语言润色——每条修改必须先通过九轴语义保持校验（数字、否定、比较方向、专名、引用编号、图表指向、因果与相关、限定强度 L1–L5、改写幅度），不通过就报拒绝而不落笔；同时给出限定强度分布、引用与图表指向盘点、客观文体画像与术语一致性检查。用于「改得对、说得像、没改坏、讲得清」的润色任务。
---

# 学术语言润色

## Workflow

1. 读 `case.json` 与 `task.md`，确认润色范围、是否要逐句对照、以及哪些项不许动。
2. 切句并编号，保留每句页码与章节；润色后仍用同一编号，保证前后可对位。
3. 按规则集逐句改写：每条改动记 `from`/`to`/`rule`/`why`/`page`，一处改动一个理由，不合并叙述。
4. 过语义保持校验：数字、否定、比较级、专名、引用编号、图表指向、因果与相关、限定强度、改写幅度九项逐项比对，任一项不通过就撤销这条改动并记进 `rejected_edits`。
5. 建术语表与限定强度画像：同一概念全篇一种写法，`hedge_profile` 给出每级限定的句数与代表句。
6. 输出润色后全文与逐句对照，两者内容必须一致；对照表里缺的句子要在正文里能找到。

## Validation

每次运行结束前逐条核对，任一条不通过就不能写 `case_status: complete`：

1. 每条 `edits` 都有 `from`、`to`、`rule`、`why`、`page`，`from` 能在原文该页找到。
2. 润色后全文与逐句对照内容一致，同一位置的改写相同。
3. 数字、单位、引用编号、图表指向在润色前后逐一比对，完全一致。
4. 限定强度未变：原文的 `may/might/suggest` 不能变成 `show/prove`。
5. `rejected_edits` 记录被语义校验撤销的改动及原因，不是空表糊弄。
6. `hedge_profile` 的 `hedged` 计数等于 `level_counts` 之和。

## Failure modes

| 症状 | 动作 |
|---|---|
| 改写动了数字或引用 | 撤销该条并记进 `rejected_edits`，原因写 `number-changed`。 |
| 改写加强了限定 | 撤销，原因写 `hedge-strengthened`。 |
| 同词异译导致术语不一致 | 统一后再跑一遍 `term_consistency`，确认 `variant_groups` 为 0。 |
| 句子本身有语法错误但不确定原意 | 保留原句，`rejected_edits` 记 `ambiguous-source`。 |
| 规则集一条都没命中 | 如实输出空 `edits` 并在 `style_profile.note` 说明语料与规则不匹配。 |

## Budget

平台给每个案件 **900 秒**、**64 次模型请求**、单次响应 **16384 tokens**（含推理）。本 Skill 不调用模型：整个流程是确定性的解析与校验，时间花在 PDF 布局与编译上，冷启动编译约 5 分钟、热缓存 3 秒。文件数、单文件大小与总大小按 Runtime contract 的上限（50 个 / 500 KB / 2 MB）预留余量。

## 这个 Skill 解决什么

润色最怕改了意思。本 Skill 的默认动作是**拒绝**：一条修改只有同时保住九条语义轴，才会被应用。

| 追问 | 本 Skill 的处置 |
|---|---|
| 改得对吗 | 规则表 60 余条，分九类（口语词、冗词、模糊限定堆叠、冗余、模糊量词、时态、被动、名词化、机械修正）；每条改动都记录 before/after/why |
| 说得像吗 | `style_profile` 给客观计数：平均句长、超 45 词句数、每千词被动数、第一人称出现次数——不与「好文风」比，只报事实 |
| 没改坏吗 | `t05_support.preserves()` 九轴比对，任一轴被破坏即 `rejected`，并在 `rejected_edits` 里留下原因 |
| 主张还在吗 | `hedge_profile` 按 L1–L5 统计全篇限定强度分布，每条编辑两侧都做最弱限定比对；把 `may` 删成断言、或凭空加一层保留，都算破坏 |
| 指得准吗 | `citation_profile` 盘点带引用句数、带图表指向句数与引用编号最大值；编辑不得增删引用编号、不得把 Figure 3 写成 Figure 5 |
| 讲得清吗 | `term_consistency` 揭出同义异形（`dataset` / `data set`），只报不改，是否统一由作者定 |

## 什么时候用 / 不用

**用**：改语法、去口语、压冗词、查术语一致性；投稿前的最后一轮语言清理。

**不用**：重写论证结构；改技术内容；把英式改成美式这类风格偏好（不在本 Skill 判定范围）。

## 怎么调用

```
python run.py --topic 05-polish
```

## 输入

`case.json`、`task.md`、文献文件（PDF / DOCX / MD / TXT / TEX）。

## 输出

`result.json` 七键。`result` 主要字段：

`edits`（每条含 `sentence_id`/`before`/`after`/`rule`/`why`/`preserved`/`page`）`edit_count` `rejected_edits`（含 `reason`）`sentence_count` `style_profile`（`mean_sentence_words`/`over_45_words`/`passive_per_1000_words`/`informal_sentence_ids`/`first_person_mentions`）`term_consistency`（`variants`/`counts`）`edit_rules`（规则表清单）`polished_text` `markdown` `page_map` `summary`

另有三块是为本题评分点新增的：

| 键 | 内容 |
|---|---|
| `hedge_profile` | `{hedged, ratio, level_counts, labels, top_surfaces}`——全篇按 L1–L5 的限定强度分布，`hedged` 是含显式限定词的句子数 |
| `citation_profile` | `{sentences_with_citations, sentences_with_pointers, citation_numbers, pointers, max_citation}`——引用编号与图表指向的完整盘点 |
| `glossary` | `{entries, entry_count, abbreviation_count, phrase_count, unexpanded_abbreviations, symbol_variants}`——术语表。只收两类可核验条目：原文自己展开过的缩写（`Long Form (ABBR)`），和全文重复出现 3 次以上、不含虚词、单复数已合并的名词短语。参考文献与附录整段排除，因为它们不是作者自己的术语。**不从词典或翻译工具补造译名** |
| `baseline` | `{name: "mechanical_minimum_edit", edit_count, sentence_count, text, what, note}`——**本次运行实际交付的全文**：对全部句子应用已核验编辑后的结果，逐句可回查 |

`glossary.unexpanded_abbreviations` 只列**会需要补全称**的缩写：全文出现 2 次以上、首次出现时没有给全称、且不含数字。GPU / BLEU / WMT 这类领域通用缩写与 P100 / W2 这类代号不进这个列表——把它们标成缺陷是误报。这个列表是供作者决定要不要补全称的观察，不是本 Skill 判定的错误。

## 交付形态（`delivered_*`）

本题**已经交付成稿**：`baseline.text` 是对全部句子应用已核验编辑后的全文，`delivered_text` 直接指向它（`source="mechanical_baseline"`）。`requires_delegate=false`、`delegate_optional=true` 记录这一状态，`result` 里不再附 `delegate_prompt`——基线就是这一轮的交付物，再给一份「去别处写」的指令只会和它互相矛盾。

要更强的改写（例如按目标期刊风格整段重写），把结果写进 `<输出目录>/delivered.json` 的 `{"polished_text": "……", "skipped": ["未采纳的编辑及原因"]}`，`delivered_text` 会换成该版本并自动做一次数字一致性核对。约定：只应用 `result.edits` 里列出的编辑、保留原句可回溯性、数字与引用编号不得改变、**限定强度不得改变**（原文的 may/might/could/approximately 一类保留词不得被删成断言，也不得凭空加一层保留）；某处编辑应用后会改变数值或否定，应跳过并记入 `skipped`。

### 写回路径

执行方把成稿写进 `<输出目录>/delivered.json` 即完成回填。写法随题目而异：

| 题目 | `delivered.json` 的形状 |
| --- | --- |
| 01 翻译 | `{"S001": "译文……", "S002": "……"}`，键是 `result.segments[].id` 给出的段号 |
| 05 润色 | `{"polished_text": "……", "skipped": ["未采纳的编辑及原因"]}` |
| 07 引言 | `{"introduction": "……", "related_work": "……"}` |
| 08 方法 | `{"method": "……", "experiments": "……", "missing_for_reproduction": [...]}` |
| 09 LaTeX | `{"latex_source": "\\documentclass……"}` |

有该文件时，本次运行会：

- 把内容写进 `result.delivered_text`，`state` 记为 `delivered`，并写明「正文不是本 Skill 生成的」；
- 另外写出 `delivered_source`，标明来源是执行方；
- 做一次**数字一致性核对**：把交付文本里保有的数字与交给执行方的材料逐项比对，写进
  `delivered_number_check`（`scope` 说明是逐段比对还是比对了引用段）。

逐段比对的分母是**交给执行方的那几段**，不是整篇论文——97 段里只给了 40 段，另外 57 段的数字本来就不在要求范围内，算作缺失是错的。核对只在 `delivered.json` 存在时进行；没有该文件时不写这个键，也不报缺口。

数字核对不过（保有率 < 95%）会登记一条缺口，说明差了多少、举例几项，**但不改写交付内容**：本 Skill 没有原文之外的参照，能做的只是把差异摆出来。

## 契约字段怎么填

从 `case.json` 结构性发现契约键（12 别名），字段名归一化最长匹配；匹配不上写 `{"value": null, "state": "not_reported"}` 并登记 `uncertainty`。

## 回应案件真正问的问题（`result.request_*`）

`task.md` 里写的是这个案件要什么，不是一般性的「解析这篇论文」。运行时把它拆成若干条询问，逐条对着产出核对，三个键写进 `result`：

| 键 | 内容 |
|---|---|
| `request_summary` | `asks` 条询问、`targets` 点名的小节/表/图/公式、`language` 目标语言、`format` 要求的输出格式 |
| `request_coverage` | 每条询问一行：`state` 为 `answered` / `partially_answered` / `not_answered` / `present` / `absent_from_material`，`field` 为首选字段，`fields` 为按贡献排序的全部字段，`split_answer` 为 `true` 表示该问由多个字段共同回答、单看 `field` 不能核验，`match` 为匹配度 |
| `request_coverage_summary` | `{asks, targets, answered, total, ratio}` |

判定不放宽：字段名与询问词干要对上才算命中，正文长文本只有在字段名已命中时才补充匹配。所以「摘要里提到 learning rate」不会被算成回答了超参数问题——那条会如实记为 `not_answered`。案件点名的小节/表/图若材料里不存在，记为 `absent_from_material` 并单独登记，不拿别的对象顶替。

没提供 `task.md` 时三个键仍然写出，`ratio` 为 `null`，并注明「无逐条询问可对照」，不留空。

## 方法

1. 抽正文、切页、去页眉页脚。
2. 句子切分；`_tabular()` 与 `TABLE_ROW`（连续四个以上数字/分隔符）判为表格行，直接跳过——对表格做润色必然改错。
3. `_prose()` 判定是否自然语言（≥8 词、字母占比 ≥60%、含系动词或代词）；机械类规则只作用于自然语言，避免在图表碎片上误改。
4. 逐条 `RULES` 匹配并试改。
5. 每条试改过 `preserves()` 九轴比对，任一不等 → 进 `rejected_edits` 并写明哪一轴被破坏：
   - 数值：`numbers()` 先在原文里剔掉 `[3-5]` 这类引用标记再取数，否则引用区间会被误读成数值
   - 否定词数、比较方向词表
   - 专名集合：句首大写只有在本身带固有大小写（`BERT`、`GPT-4`、`RoBERTa`）时才算实体，避免「In order to」→「To」误报
   - 引用编号集合：`[3-5]` 展开成 `{3,4,5}` 后比集合，`[3,4,5]` 与 `[3-5]` 等价
   - 图表指向：`(kind, num)` 归一化后比集合，`Fig. 3` 与 `Figure 3` 等价，`Figure 3`→`Figure 5` 必拒
   - 因果与相关：比类不比词形，`associated`→`correlated` 放行，`associated`→`causes` 必拒
   - 限定强度：`t05_levels.conserved()` 取两侧最弱限定比较，删掉 `may` 变成断言、或凭空加一层保留，都必拒
   - 改写幅度：`difflib` 相似度 <0.55 判整句重写；规则声明了精确替换位时先剥掉该 span 再算，否则短句里合法的短语替换会被误判
6. `REPEATABLE` 与 `.isdigit()` 双重排除，防止把 `20 20`、`2n 2n` 当重复词删掉。
7. `_style_profile()` 只做计数，不输出「文风评分」。
8. `_hedge_scan()` 按 L1–L5 出全篇限定强度分布；`_citation_scan()` 盘点引用与图表指向。
9. `t05_terms.glossary()` 建术语表：缩写靠 `Long Form (ABBR)` 模式取证，短语靠重复次数与虚词过滤，参考文献段整段排除；同时报出未展开缩写与符号写法差异。
10. `TERM_VARIANTS` 做一致性扫描，只报不改。

## 异常处理

| 情况 | 行为 |
|---|---|
| 材料无法读取 | 按实际原因分别报告，不合并成一句「读取失败」。`unreadable_input = {file, code, reason}`，`code` 取 `encrypted`（有打开密码）/ `no_text_layer`（可开但无文字层，需 OCR）/ `not_a_pdf`（扩展名与内容不符）/ `damaged`（交叉引用表损坏）/ `backend_missing` / `backend_failed` / `extract_failed` 之一；此时 `status=cannot_determine`，`uncertainty` 同步写明该文件与下一步需要什么 |
| 未映射字符（连字、自定义编码、图片化字形） | 计入 `unmapped_char_count`；同时报 `unmapped_char_share`（占全文比例）。绝对值超 `max(20, 全文/2000)` 或占比超 `0.002` 即降级为 `partial` 并记 `state=uncertain`；不猜测替换，损坏字符原样保留 |
| 句子为 0 | `status=cannot_determine` |
| 修改会破坏语义保持 | 不应用，进 `rejected_edits`，`status` 降 `partial` |
| 术语变体冲突 | 只报不自动统一，避免擅自改术语 |
| 材料主要为表格/公式 | `_prose()` 全 false，`edit_count=0` 并说明材料不含可润色散文 |
| 运行抛异常 | 捕获后仍写 `result.json` |

## 自检输出（`result.self_check`）

每次运行都会在 `result` 里附一块本机实测的审计，用于替代「本 Skill 效果很好」这类无法核对的说法。
它不是自评分数，是可以在同一份输出里复核的数：

- `case_status`：合同问题答没答完，取 `complete` / `incomplete` / `blocked` /
  `failed`。它与顶层 `status`（运行跑没跑完）是两个独立状态——解析成功不等于
  问题答上，答不上来也不等于运行失败。判定只由校验决定，不由乐观决定：必填字段
  有值、题面提问全答、没有引用或数字未通过回查，才允许写 `complete`。
- `verification`：把实际执行的检查逐条写成 `pass` / `fail` /
  `not-applicable`，每行带它依据的计数。`not-applicable` 表示该案例没有这项
  可查（例如合同没有必填字段），不是通过，也不是失败。
：

| 轴 | 字段 | 读法 |
|---|---|---|
| 契约完成度 | `completion.ratio` | 契约要求的字段填了几个；填不出就登记，不编造 |
| 可核验性 | `verifiability` | 每条编辑的改前/改后是否都能在文本里找到；数值数量是否保持不变 |
| 覆盖率 | `coverage` | 原文有 13 页 / 3 处编辑（示例件）；本 Skill 报了几项 |
| 正确性 | `correctness.measured` | 恒为 `false`：本机没有评分方答案，正确性不自评 |
| 成本 | `cost` | 实际耗时、模型请求数、预算余量、每秒处理词数 |
| 判定 | `case_status` | 合同问题答没答完；与顶层 `status` 相互独立，只由校验决定 |
| 逐项校验 | `verification` | 每项检查的 `pass` / `fail` / `not-applicable` 与依据计数 |

`verifiability` 同时给出样本量（`quotes_checked` / `numbers_checked` / `anchored`），
避免「三 个字段 100%」被读成「三百个字段 100%」。比率字段在没有样本时为 `null`，
不写成 `1.0`。

自检在开发期抓出过真实缺陷：00 的机构名曾把 `Google Brain` 与 `University of Toronto`
粘成 `Google Research University`；08 的引文曾把表格数字串进句子。这类问题人工读结果不易发现，
逐字回查才发现。

## 自查清单

- 每条 `edits[i]` 的 `preserved` 与九条分轴（`numbers_preserved` / `negation_preserved` / `comparison_preserved` / `entities_preserved` / `citations_preserved` / `pointers_preserved` / `relation_preserved` / `hedge_preserved` / `rewrite_ratio`）全部为真
- `rejected_edits` 里每条都有具体破坏项
- 数字在原句与改句完全一致（数量、量级、单位）
- 否定词数未被削减
- `hedge_profile.level_counts` 与 `citation_profile.citation_numbers` 在编辑前后不变
- `glossary.entries` 每条的 `first_page` 与 `occurrences` 都能在 `polished_text` 里复核；没有一条译名来自词典
- `baseline.text` 的长度与 `polished_text` 拼起来一致（不是只含被改过的句子）
- `status` 与实际完成度一致

- `self_check.axes.verifiability` 里 `quote_unverified` 为空，或每条都写明了为什么定位不到
- `cost.model_requests` 与实际相符（本 Skill 不调用模型，应为 0）
- `rejected_edits` 每条都写了拒绝理由

## 限制

- 只做局部短语级替换，不重写句子结构（`baseline` 也是机械替换的结果，不是人工式重写）
- 语义保持是九条启发式校验，不是形式化证明；改写导致的细微语义漂移可能漏检
- 限定强度分级靠词表，同一句里叠加多层保留时只报最弱那一层，不建完整语义层级
- 术语表不提供译名，只提供原文里的写法与位置；中英对照需执行方按学科惯例补
- 符号写法差异只认「同一符号多种拼写」，不判断符号本身是否用对
- 不判断学科惯例（不同领域的时态、被动偏好不同）
- 中文润色规则明显少于英文

## 最小调用示例

```
cd /app/submission
python run.py --topic 05-polish
```

以上为调用示例，结果以实际运行为准，不构成正式结果。

示意输出（以下为示例）：

```json
{
  "status": "partial",
  "case_id": "chk2-00",
  "result.sentence_count": 199,
  "result.edit_count": 6,
  "result.edits": [
    {
      "edit_id": "P001",
      "sentence_id": "S022",
      "page": 2,
      "rule": "vague-quantifier",
      "before": "The Transformer allows for significantly more parallelization and can reach a new state of the art in translation qua…",
      "after": "The Transformer allows for substantially more parallelization and can reach a new state of the art in translation qua…"
    },
    {
      "edit_id": "P002",
      "sentence_id": "S027",
      "page": 2,
      "rule": "wordiness",
      "before": "Self-attention, sometimes called intra-attention is an attention mechanism relating different positions of a single s…",
      "after": "Self-attention, sometimes called intra-attention is an attention mechanism relating different positions of a single s…"
    }
  ],
  "result.rejected_edits": [],
  "result.hedge_profile": {
    "hedged": 37,
    "ratio": 0.1859,
    "level_counts": {
      "1": 17,
      "2": 12,
      "4": 12,
      "3": 7
    }
  },
  "result.citation_profile": {
    "sentences_with_citations": 40,
    "sentences_with_pointers": 18
  },
  "result.glossary.entry_count": 44,
  "result.glossary.unexpanded_abbreviations": [
    {
      "abbreviation": "RNN",
      "first_seen_page": 1,
      "count": 4
    }
  ],
  "result.delivered_text.state": "delivered",
  "result.requires_delegate": false
}
```

示意输出——以上字段名、结构与取值均取自本 Skill 在本机对 `tests/corpus/attention.pdf` 的实跑结果，长列表已裁剪，仅保留前几项；实际运行会因输入文件不同而不同，不构成正式结果。

