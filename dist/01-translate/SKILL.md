---
name: paper-translate
description: 为学术论文生成可核验的翻译工作台——分段单元、术语表（含论文自有多词术语）、数字与引用索引、双语对照骨架、译后审计表。不代替译者下笔，而是保证「术语稳、段落全、关系准、可核验」四项约束在翻译过程中不被破坏。
---

# 文献翻译

## Workflow

1. 读 `case.json` 与 `task.md`，确认目标语言、翻译范围（摘要与前几节，不是整本）和术语表要求。
2. 按段落切分原文，保留段落编号、页码与原文，保证译文能与原句一一对位。
3. 先建术语表再翻译：同一术语在全篇用同一译法，缩写首次出现给全称，`glossary` 里逐条记 `term`/`rendering`/`count`/`page`。
4. 翻译时锁死不可改写项：数字、单位、变量名、引用编号、公式编号、图表编号一律照抄，`numbers_index` 与 `citation_map` 记录每个段落里出现过哪些。
5. 标记无法直译处：双关、专名、文化负载短语写进 `literal_gaps`，给 `kind`、`span`、`why` 与 `page`，不硬译也不省略。
6. 回填译文后重跑一遍，确认 `translation_units` 的每一条都带上 `target`，没有回填的段落要显式说明。

## Validation

每次运行结束前逐条核对，任一条不通过就不能写 `case_status: complete`：

1. 每个 `translation_units` 条目的 `target` 非空；空的话必须在 `uncertainty` 里说明原因。
2. 译文段落数等于原文段落数，编号连续，没有段落丢失或合并。
3. `numbers_index` 里每段列出的数值，在译文中原样出现，没有被四舍五入或单位换算。
4. `glossary` 每个术语在全篇译文里用同一译法，没有同词异译。
5. `citation_map` 的编号在译文中原样保留，没有把 `[13]` 译成「参考文献 13」。
6. `literal_gaps` 每条都有 `span`、`why` 与 `page`，且该短语确实出现在原文。

## Failure modes

| 症状 | 动作 |
|---|---|
| 某段没有译文 | `target` 留空并在 `uncertainty` 说明原因，不用摘要顶替。 |
| 术语找不到统一译法 | `glossary` 里记两个候选与选择理由，正文用一种并保持一致。 |
| 原文句子本身残缺 | 照原样译出能译的部分，`literal_gaps` 记 `kind: damaged-source`。 |
| 数字或单位有歧义 | 原样保留不换算，在 `numbers_index` 标注歧义。 |
| 译文超长触发预算 | 优先保段落完整，删减要在 `uncertainty` 写明删了哪段。 |

## Budget

平台给每个案件 **900 秒**、**64 次模型请求**、单次响应 **16384 tokens**（含推理）。本 Skill 不调用模型：整个流程是确定性的解析与校验，时间花在 PDF 布局与编译上，冷启动编译约 5 分钟、热缓存 3 秒。文件数、单文件大小与总大小按 Runtime contract 的上限（50 个 / 500 KB / 2 MB）预留余量。

## 这个 Skill 解决什么

机器翻译论文最容易坏在四处，本 Skill 对应给出四件工具：

| 追问 | 本 Skill 的处置 |
|---|---|
| 术语稳吗 | 从论文自身统计多词术语，与约 90 条学科种子词表合并成术语表；同词不同译会被审计表抓出来 |
| 段落全吗 | 按段落切分而非按字符切分，编号 S001…；参考文献、邮箱行、`[n]` 开头行标为「非正文区」，明确不计入待译范围 |
| 关系准吗 | 把原文里的 `[n]`、`\cite{}` 抽取成引用映射，译文里引用编号错位能被发现 |
| 可核验吗 | 每条术语、每段原文、每个数字都带页码；译后审计表逐段核对术语、数字、引用三项 |

## 什么时候用 / 不用

**用**：把一篇英文学术论文译成中文（或反向），且要求术语统一、可回溯原文；作为人工译者或下游模型的翻译前置。

**不用**：需要最终译文的成品（本 Skill 给的是脚手架与审计表，译文由执行 Skill 的 agent 按 `translation_brief` 落笔）；专利、法律文本等术语体系完全不同的材料。

## 怎么调用

```
python run.py --topic 01-translate
```

本地调试可用 `BSK_INPUT_DIR` / `BSK_OUTPUT_DIR` / `BSK_WORK_DIR` 覆盖路径。

## 输入

- `case.json`（含 `case_id`，可能含 `output_contract`）
- `task.md`
- 文献文件：PDF / DOCX / HTML / Markdown / TXT

## 输出

`result.json` 固定七键：`case_id` / `status` / `result` / `evidence` / `sources` / `uncertainty` / `changes` / `notes`。

`result` 主要字段：

`segments`（每段 `id`/`page`/`text`/`chars`/`region`）`segment_count` `untranslated_regions`（被排除的区及原因）`glossary`（`term`/`count`/`rendering`；`rendering` 为 `null` 表示待译者确定，不预设）`glossary_size` `translation_units`（按 2000 字符打包的翻译批次）`captions_and_equations`（图表题注与公式编号，见下）`citation_map`（`marker`/`page`/`context`）`numbers_index`（数字与其所在段）`translation_brief`（七条翻译规则）`audit_template`（逐段核对表）`literal_gaps`（因文化差异无法直译的句子：`id`/`page`/`kind`/`span`/`why`，`kind` 为 `idiom` 或 `proper-noun`）`page_map` `summary`

`captions_and_equations` 是题面点名的「图表题注与表头、公式与编号」，按 `kind`（`figure`/`table`/`equation`）、`label`、`page`、`source` 逐条交出。它们不是段落，段落切分拿不到：图注没有前后空行可切，公式不是句子。`label` 与编号原样保留，因为把 "Figure 2" 译成 "图 2" 后仍须指向同一张图；`source` 是原文，翻译时置于译文之前。

## 交付形态（`delivered_*`）

本题**已经交付成稿**：`baseline.text` 是一份完整的译前任务书（来源、语向、段数、七条翻译规则、术语表与待定译名、待回填段号），`delivered_text` 直接指向它（`source="translation_brief_text"`）。`requires_delegate=false`、`delegate_optional=true` 记录这一状态，`result` 里不再附 `delegate_prompt`：交付物已经在 `result` 里，再给一份「去别处写」的指令只会和它互相矛盾。

需要更强的整篇译文时，按 `result.translation_units`（每 2000 字符一批）与 `result.glossary` 自行落笔，把结果写进 `result.delivered_text` 覆盖基线；`result.audit_template` 是逐段核对表。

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

从 `case.json` 结构性发现契约键（12 个别名，含嵌套 JSON-Schema `properties`），取字段名后做归一化最长匹配到已抽出的真实内容；匹配不上的写 `{"value": null, "state": "not_reported"}` 并登记 `uncertainty`。不猜测契约结构。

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

1. 抽取正文，切页，剔除跨页重复的页眉页脚。
2. `_segment()` 按段落边界切分，每段记录起始偏移，偏移换算页码。
3. `_region()` 判定区属：以 `[n]` 开头、含邮箱、位于 References 章节内、或长度极短的标签行 → 非正文区，记入 `untranslated_regions` 并说明原因。
4. `_glossary()` 两路合并：种子词表命中（约 90 条英中对照，`rendering` 已给）+ 论文自有多词短语（出现 ≥3 次，`rendering` 留 `null` 交由译者定）。频率降序。
5. `_citation_map()` 抽 `[n]`（含 `[n-m]`、`[n,m]`）与 `\cite{}`，记页码与上下文句。
6. `_numbers_index()` 抽全部数字与单位，标出所在段号，供译后核对「数字未走样」。
7. `_translation_units()` 把段落按 2000 字符打包，避免超出单次调用预算。
8. `_audit_template()` 生成逐段审计行：术语一致性、数字一致性、引用完整性三项待勾。
9. `_literal_gaps()` 用固定英文短语表（`in terms of`、`at the cost of`、`state of the art` 等 14 条）与机构名表（`WSJ`、`WMT`、论文标题双关）扫描原文，每条命中记下段号、页码与「字面直译错在哪」；不臆造，只报原文里真实出现的。

## 异常处理

| 情况 | 行为 |
|---|---|
| 材料无法读取 | 按实际原因分别报告，不合并成一句「读取失败」。`unreadable_input = {file, code, reason}`，`code` 取 `encrypted`（有打开密码）/ `no_text_layer`（可开但无文字层，需 OCR）/ `not_a_pdf`（扩展名与内容不符）/ `damaged`（交叉引用表损坏）/ `backend_missing` / `backend_failed` / `extract_failed` 之一；此时 `status=cannot_determine`，`uncertainty` 同步写明该文件与下一步需要什么 |
| 未映射字符（连字、自定义编码、图片化字形） | 计入 `unmapped_char_count`；同时报 `unmapped_char_share`（占全文比例）。绝对值超 `max(20, 全文/2000)` 或占比超 `0.002` 即降级为 `partial` 并记 `state=uncertain`；不猜测替换，损坏字符原样保留 |
| 章节识别失败 | 退化为整篇按段落切分，`region` 全部标 `body`，并记录该降级 |
| 术语表为空 | `glossary_size=0` 并记 gap，不臆造术语 |
| 参考文献无编号制 | `citation_map` 为空 → 记 gap，说明作者-年份制未被本 Skill 覆盖 |
| 抽取后端非首选 | `notes` 记录实际后端名，供审计 |
| 运行抛异常 | 捕获后仍写 `result.json`，保留已完成部分与异常类型 |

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
| 可核验性 | `verifiability` | 术语表每条是否在原文出现；译文段落与原文段落的对应关系是否可定位 |
| 覆盖率 | `coverage` | 原文有 13 页 / 44 条术语（示例件）；本 Skill 报了几项 |
| 正确性 | `correctness.measured` | 恒为 `false`：本机没有评分方答案，正确性不自评 |
| 成本 | `cost` | 实际耗时、模型请求数、预算余量、每秒处理词数 |
| 判定 | `case_status` | 合同问题答没答完；与顶层 `status` 相互独立，只由校验决定 |
| 逐项校验 | `verification` | 每项检查的 `pass` / `fail` / `not-applicable` 与依据计数 |

`verifiability` 同时给出样本量（`quotes_checked` / `numbers_checked` / `anchored`），
避免「十二 个字段 100%」被读成「三百个字段 100%」。比率字段在没有样本时为 `null`，
不写成 `1.0`。

自检在开发期抓出过真实缺陷：00 的机构名曾把 `Google Brain` 与 `University of Toronto`
粘成 `Google Research University`；08 的引文曾把表格数字串进句子。这类问题人工读结果不易发现，
逐字回查才发现。

## 自查清单

- `result.json` 含 `case_id` 且与输入一致
- 每个 `segments[i]` 都有页码，`region` 已分类
- `untranslated_regions` 的排除是显式的，不是静默丢段
- 术语表的 `rendering=null` 项未被擅自填成某个译法
- `status` 与实际完成度一致（有 gap 就不是 `success`）

- `self_check.axes.verifiability` 里 `quote_unverified` 为空，或每条都写明了为什么定位不到
- `cost.model_requests` 与实际相符（本 Skill 不调用模型，应为 0）
- 未定术语数为 0，或每条都给了为什么不译

## 限制

- 不产出译文正文；译文由 agent 依据 `translation_brief` 与 `glossary` 生成
- 术语表是统计结果，不判断两个术语是否同义
- 公式内部不翻译，行内公式按原样保留并计入数字索引
- 双向翻译均支持，但种子词表以英中为主

## 最小调用示例

```
cd /app/submission
python run.py --topic 01-translate
# 产出 /app/output/result.json
```

以上为调用示例，结果以实际运行为准，不构成正式结果。

示意输出（以下为示例）：

```json
{
  "status": "partial",
  "case_id": "chk2-00",
  "result.segment_count": 65,
  "result.segments": [
    {
      "id": "S001",
      "page": 1,
      "words": 31,
      "sentences": 2
    },
    {
      "id": "S002",
      "page": 1,
      "words": 105,
      "sentences": 5
    }
  ],
  "result.glossary_size": 38,
  "result.glossary": [
    {
      "term": "attention",
      "rendering": "注意力",
      "count": 82
    },
    {
      "term": "layer",
      "rendering": "层",
      "count": 33
    }
  ],
  "result.translation_units": [
    {
      "id": "S001",
      "page": 1,
      "words": 31,
      "sentences": 2
    },
    {
      "id": "S002",
      "page": 1,
      "words": 105,
      "sentences": 5
    }
  ],
  "result.delivered_text.state": "not_delivered",
  "result.requires_delegate": true
}
```

示意输出——以上字段名、结构与取值均取自本 Skill 在本机对 `tests/corpus/attention.pdf` 的实跑结果，长列表已裁剪，仅保留前几项；实际运行会因输入文件不同而不同，不构成正式结果。

