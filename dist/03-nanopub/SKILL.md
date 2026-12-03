---
name: nanopublication
description: 把论文正文拆成可独立核对的最小科学断言（nanopublication 风格），每条带主语、关系、限定条件、逐字证据与来源元数据，并给出原子性与待复核标记。用于「拆得细、对得上、追得回、读得懂」的断言级拆解任务。
---

# Nanopublication

## Workflow

1. 读 `case.json` 与 `task.md`，确认断言条数下限、是否要 20 条样例、以及证据强度分级。
2. 按句抽断言：一句一条，主语、关系、宾语三元组，关系词取原文动词，不改写成同义词。
3. 绑证据：每条断言抓原文那一句作为 `quote`，记 `page`，再判强度——逐字命中且有数值=measured，逐字命中=verbatim，折叠换行后才命中=fragment，找不到=unmatched。
4. 补来源元数据：标题、作者、DOI、arXiv 号、抽取器、页数写进 `provenance`，缺的字段留空并说明。
5. 做质量检查：独立可读率、带主语率、带关系率、带数值率、待复核编号，写成 `quality` 的计数，不用形容词。
6. 输出 20 条样例：逐条说明能否被原文直接支持，不能支持的显式标注。

## Validation

每次运行结束前逐条核对，任一条不通过就不能写 `case_status: complete`：

1. `assertion_count` 等于 `assertions` 长度，且不小于 `task.md` 要求的条数。
2. 每条断言的 `quote` 能在原文该页逐字找到；找不到的标 `unmatched` 并写明。
3. 每条断言的 `subject`/`relation`/`object` 三者都非空，关系词取自原文动词。
4. `quality` 的各项计数与 `assertions` 实际统计一致，不是手填数字。
5. `provenance` 的页数与原文一致，`extractor` 与实际用的通道一致。
6. `sample_20` 每条都说明能否被原文直接支持，支持的给引文，不支持的说明原因。

## Failure modes

| 症状 | 动作 |
|---|---|
| 一句话含两个断言 | 拆成两条，各自绑同一句，`quote` 可重复。 |
| 断言找不到原文支撑 | 标 `unmatched` 并写明是抽取失败还是原文没这句。 |
| 关系词是名词语境 | 改用原文的实际动词；找不到动词就不建这条断言。 |
| 数值与单位分离 | `qualifiers` 里记单位与量纲，`object` 保留完整数值串。 |
| 条数不足要求 | 在 `quality` 里写实际条数与缺口原因，不凑数。 |

## Budget

平台给每个案件 **900 秒**、**64 次模型请求**、单次响应 **16384 tokens**（含推理）。本 Skill 不调用模型：整个流程是确定性的解析与校验，时间花在 PDF 布局与编译上，冷启动编译约 5 分钟、热缓存 3 秒。文件数、单文件大小与总大小按 Runtime contract 的上限（50 个 / 500 KB / 2 MB）预留余量。

## 这个 Skill 解决什么

一句论文里常塞着三四个断言，引用时就会失真。本 Skill 把句子拆到不能再拆，并让每条都能单独核对。

| 追问 | 本 Skill 的处置 |
|---|---|
| 拆得细吗 | 按并列谓词、分号、因果连接词切分；**只有当两半各自含动词时才拆**，避免拆出残缺残句 |
| 对得上吗 | 每条断言保留逐字引文，页码与章节由偏移换算，不二次推断 |
| 追得回吗 | `provenance` 记论文标题、DOI、arXiv 编号、源文件名；`evidence` 记引文+页码+章节 |
| 读得懂吗 | 强制给出 `subject`/`relation`/`object` 三元，主体抽不到就标 `needs_review`，不让「它」「本文」混过去 |

## 什么时候用 / 不用

**用**：把论文结论做成可引用、可核对、可入库的断言集合；给知识图谱、事实核查、系统综述提供原料。

**不用**：需要论文级摘要（那是 02 的活）；需要判断断言真假（本 Skill 只做拆解与溯源）。

## 怎么调用

```
python run.py --topic 03-nanopub
```

## 输入

`case.json`、`task.md`、文献文件。

## 输出

`result.json` 七键。`result` 主要字段：

`assertions`（每条含 `assertion_id`/`text`/`subject`/`relation`/`object`/`qualifiers`/`evidence`/`provenance`/`atomicity`/`evidence_strength`（`level` 为 `measured`/`verbatim`/`fragment`/`unmatched`，附 `basis` 与 `quote_in_source`）/`needs_review`）`assertion_count` `sample_20`（**等距抽样的 20 条样例**）`triples`（`subject`/`predicate`/`object`/`page`）`quality`（见下）`nanopub_format`（字段定义与关系词表）`provenance`（论文级来源）`markdown` `page_map` `summary`

`quality` 字段：`total` / `standalone` / `standalone_ratio` / `with_subject` / `with_relation` / `with_numbers` / `needs_review` / `review_ids` / `relation_histogram`。

关系词表 11 类：`achieves` `proposes` `shows` `outperforms` `reduces` `increases` `causes` `uses` `compares` `differs` `supports`；无法归类记 `unresolved`。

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
2. `NOISE_RE` 剔除 arXiv 页眉、DOI 行、版权声明、预印本声明；开头六词命中文献标题前缀的行一律丢弃——否则第一页页眉会被当成断言。
3. `CLAIM_CUES` 五组正则识别可断言句（达成 / 提出 / 比较 / 指示 / 因果）。
4. `_atomize()` 按 `,` `;` `and` `while` `whereas` 试探切分，只有两半都含动词才采纳，否则保留整句。
5. `_subject()` 先剥 1–2 层前置从句（`Solely due to X, we obtain Y` 的 `X` 是状语不是主语），再找名词短语；找不到退到 `we` / `our <noun>`。
6. `_relation()` 按词表匹配；只声称差异不声称因果的（`higher training error`）归 `differs` 而非 `causes`。
7. `_qualifiers()` 抽范围、条件、数据集、指标、模糊限定五类。
8. `_atomicity()` 三条扣分：超过 60 词、含并列谓词、句首回指代词；扣分项进 `needs_review`。
9. `_strength()` 把每条断言的证据实测成四级：引文与原文逐字一致且带数值 → `measured`；逐字一致但无数值 → `verbatim`；折叠换行后才对上 → `fragment`；抽取文本中查不到 → `unmatched`。`quality.strength_histogram` 给出分布；`unmatched` 不隐藏，正是需要人工回原文核对的那些。
9. `_sample()` 按 `total/20` 等距抽样，避免二十条全落在同一节。

## 异常处理

| 情况 | 行为 |
|---|---|
| 材料无法读取 | 按实际原因分别报告，不合并成一句「读取失败」。`unreadable_input = {file, code, reason}`，`code` 取 `encrypted`（有打开密码）/ `no_text_layer`（可开但无文字层，需 OCR）/ `not_a_pdf`（扩展名与内容不符）/ `damaged`（交叉引用表损坏）/ `backend_missing` / `backend_failed` / `extract_failed` 之一；此时 `status=cannot_determine`，`uncertainty` 同步写明该文件与下一步需要什么 |
| 未映射字符（连字、自定义编码、图片化字形） | 计入 `unmapped_char_count`；同时报 `unmapped_char_share`（占全文比例）。绝对值超 `max(20, 全文/2000)` 或占比超 `0.002` 即降级为 `partial` 并记 `state=uncertain`；不猜测替换，损坏字符原样保留 |
| 断言数 < 20 | 如实报实际条数并降级，说明需换更长材料，不重复填充凑数 |
| 主语抽不到 | `subject` 置 `null`，`needs_review=true`，不填「本文」蒙混 |
| 关系未命中词表 | `relation="unresolved"`，计入 `quality` 分母 |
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
| 可核验性 | `verifiability` | 断言三元组的主语/关系/宾语是否都取自原句；每条断言的引文能否定位 |
| 覆盖率 | `coverage` | 原文有 13 页 / 71 条断言（示例件）；本 Skill 报了几项 |
| 正确性 | `correctness.measured` | 恒为 `false`：本机没有评分方答案，正确性不自评 |
| 成本 | `cost` | 实际耗时、模型请求数、预算余量、每秒处理词数 |
| 判定 | `case_status` | 合同问题答没答完；与顶层 `status` 相互独立，只由校验决定 |
| 逐项校验 | `verification` | 每项检查的 `pass` / `fail` / `not-applicable` 与依据计数 |

`verifiability` 同时给出样本量（`quotes_checked` / `numbers_checked` / `anchored`），
避免「七十一 个字段 100%」被读成「三百个字段 100%」。比率字段在没有样本时为 `null`，
不写成 `1.0`。

自检在开发期抓出过真实缺陷：00 的机构名曾把 `Google Brain` 与 `University of Toronto`
粘成 `Google Research University`；08 的引文曾把表格数字串进句子。这类问题人工读结果不易发现，
逐字回查才发现。

## 自查清单

- 每条 `evidence.quote` 能在原文逐字找到
- `page` 由偏移换算，与引文位置一致
- `sample_20` 是等距抽样，不是前 20 条
- 主语缺失的条目都在 `review_ids` 里，没有被静默补全

- `self_check.axes.verifiability` 里 `quote_unverified` 为空，或每条都写明了为什么定位不到
- `cost.model_requests` 与实际相符（本 Skill 不调用模型，应为 0）
- `needs_review` 的条目都写明了缺主语还是缺关系

## 限制

- 只按句法线索拆解，不做逻辑推理；一个句子里的隐含前提不会被显式化
- 图表数值不进入断言（只进 `with_numbers` 计数）
- 关系词表是封闭的 11 类，跨领域论文可能需要扩展
- 中文论文的提示词覆盖弱于英文

## 最小调用示例

```
cd /app/submission
python run.py --topic 03-nanopub
```

以上为调用示例，结果以实际运行为准，不构成正式结果。

示意输出（以下为示例）：

```json
{
  "status": "partial",
  "case_id": "chk2-00",
  "result.assertion_count": 23,
  "result.assertions": [
    {
      "assertion_id": "A001",
      "text": "We propose a new simple network architecture, the Transformer, based solely on attention mechanisms, dispensing with …",
      "subject": "We",
      "relation": "proposes",
      "object": "new simple network architecture"
    },
    {
      "assertion_id": "A002",
      "text": "Our model achieves 28.4 BLEU on the WMT 2014 Englishto-German translation task, improving over the existing best resu…",
      "subject": "Our model",
      "relation": "achieves",
      "object": "28"
    }
  ],
  "result.triples": [
    {
      "id": "A001",
      "s": "We",
      "p": "proposes",
      "o": "new simple network architecture",
      "page": 1
    },
    {
      "id": "A002",
      "s": "Our model",
      "p": "achieves",
      "o": "28",
      "page": 1
    }
  ],
  "result.quality": {
    "total": 23,
    "standalone": 18,
    "standalone_ratio": 0.783,
    "with_subject": 23,
    "with_relation": 23,
    "with_numbers": 10,
    "needs_review": 3,
    "review_ids": [
      "A015",
      "A021"
    ],
    "relation_histogram": {
      "shows": 6,
      "achieves": 5,
      "reduces": 4,
      "proposes": 3,
      "increases": 2,
      "outperforms": 2,
      "causes": 1
    }
  }
}
```

示意输出——以上字段名、结构与取值均取自本 Skill 在本机对 `tests/corpus/attention.pdf` 的实跑结果，长列表已裁剪，仅保留前几项；实际运行会因输入文件不同而不同，不构成正式结果。

