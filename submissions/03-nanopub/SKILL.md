---
name: zzu-evidence-nanopublication
description: Convert source-grounded scientific statements into atomic, provenance-linked nanopublication data. Use for claim decomposition, evidence binding, and machine-readable knowledge units.
---

# Nanopublication

## 用途与调用

本 Skill 从论文和题面指定材料中生成可复核的科研断言单元，重点是断言拆分、最小充分证据、位置锚点、来源元数据和可解析导出。接到 Nanopublication 生成、断言提取/核验、证据绑定或结构化导出任务时调用。原始证据只来自 `/input` 中真实材料；读取 `/input/task.md` 的定义、格式和范围以及 `/input/case.json` 的 `case_id` 与完整 `output_contract`。

查看 `environment/resources.yaml` 确认运行时工具与版本。论文 PDF 需按可用解析/渲染/OCR 能力核验。临时文件放 `/app/work`，最终结果放 `/app/output`。

## 断言与证据流程

1. 识别材料边界、论文版本和任务要求。提取可由原文支持的陈述，区分作者本人的结果、引述他人结果、背景知识和本文推论。仅转述的研究结论注明其二手属性。
2. 将复合句拆成单一、可独立判断的断言；保留主体、谓词/关系、客体、条件、比较对象、方向、时间/范围及否定/不确定语气。不得把相关写成因果，也不得去掉总体或适用条件。
3. 为每个断言寻找最小充分证据片段。逐字摘录原文，记录文件/论文标识、章节、段落、页码以及表/图/公式位置。区分直接证据、作者解释与间接推论；证据不足时保留断言为未验证或不输出事实断言。
4. 提取来源字段（题名、作者、年份、版本、DOI/其他 ID）并逐字段引用实际来源。缺值标 `null` 并写缺失原因，不从搜索摘要或常识补齐。证据强度和置信度说明依据，不提供伪精确概率。
5. 生成符合题目要求的机器可读单元。若 `task.md` 未指定序列化格式，采用 Nanopublication 的 head、assertion、provenance、publication-info 命名图结构及稳定关联 ID，JSON-LD context 使用实际采用的词汇；自定义谓词需清楚命名。只有实际使用对应规范/验证器校验后，才声明通过标准验证。稳定本地 ID 可从确定性内容生成，但不得冒充 DOI 或数据库 ID。
6. 校验 JSON/JSON-LD 可解析、ID 唯一、每条断言都有证据和来源关系、每个引文片段能在原文定位。按 `output_contract` 写入结果，保留全部契约字段与 `case_id`。运行失败、无来源、冲突、证据间接和待人工确认分别报告。

只输出题面和运行时契约要求的文件与字段，不添加 README、额外章节、无关元数据或预制案例答案。`result.json` 仅包含原 `output_contract` 字段和平台要求的 `case_id`，不扩展契约字段。若题面要求可编辑 Office、幻灯片或图表文件，使用环境声明的渲染工具生成真实 PDF/PNG 预览供检查；没有渲染工具或渲染失败时如实报告，不伪造预览。

## 核对清单

- `/app/output/result.json`：保留所有原始 `output_contract` 字段及 `case_id`；结果、状态、来源和不确定性符合事实。
- 断言单元：每条仅含一个可判断主张，主体/关系方向、客体、条件与语气忠实于原文。
- 证据：含最小充分原文片段、来源、位置和证据类型；片段确实支持对应断言。
- 来源元数据：字段逐项可追溯；缺失明确表示为未知；标识符不伪造。
- 机器可读导出：遵从 `task.md` 指定模式；JSON 可解析，必需节点和关系引用有效，无未被任务要求的字段。

## 最小调用示例

以下为**虚构调用及 Nanopublication JSON-LD 输出示意**，文本不代表正式案例结论或测试结果。

```text
输入：demo.pdf 中虚构陈述 “Object A showed result B under condition C.”
调用：将陈述拆为原子断言并绑定原文位置、来源元数据与证据置信依据
示意输出：
```

```json
{
  "@context": {
    "np": "http://www.nanopub.org/nschema#",
    "prov": "http://www.w3.org/ns/prov#",
    "dct": "http://purl.org/dc/terms/",
    "ex": "urn:example:vocab:"
  },
  "@graph": [
    {"@id": "urn:example:nanopub-1#head", "@graph": [{"@id": "urn:example:nanopub-1", "@type": "np:Nanopublication", "np:hasAssertion": {"@id": "urn:example:nanopub-1#assertion"}, "np:hasProvenance": {"@id": "urn:example:nanopub-1#provenance"}, "np:hasPublicationInfo": {"@id": "urn:example:nanopub-1#publication-info"}}]},
    {"@id": "urn:example:nanopub-1#assertion", "@graph": [{"@id": "urn:example:entity-A", "ex:hasResult": {"@id": "urn:example:result-B"}, "ex:underCondition": "C"}]},
    {"@id": "urn:example:nanopub-1#provenance", "@graph": [
      {"@id": "urn:example:nanopub-1#assertion", "prov:wasDerivedFrom": {"@id": "urn:example:source-1"}, "ex:evidenceQuote": "Object A showed result B under condition C.", "ex:sourceLocation": "demo.pdf, p. 1, paragraph 1", "ex:confidenceBasis": "原句明确陈述对象、条件与结果。"},
      {"@id": "urn:example:source-1", "dct:title": "虚构示例题名"}
    ]},
    {"@id": "urn:example:nanopub-1#publication-info", "@graph": [{"@id": "urn:example:nanopub-1", "dct:identifier": "urn:example:nanopub-1"}]}
  ]
}
```

该 JSON-LD 展示命名图、断言和来源关联；正式内容只能来自运行时真实来源。若题面要求不同格式，以题面为准。

以下 20 条虚构断言样例供检查粒度与边界。行号是虚构来源 Demo 的段落 ID。每行原句就是对应证据，括号字段为生效条件或证据状态。实际案例的来源、引文、标识符和条件须由运行时材料确定。

| 段落 | 示例证据原句 | 对应断言（主体 / 关系 / 客体） |
| --- | --- | --- |
| D01 | 模拟器 A 使用固定步长。 | A / 使用 / 固定步长 |
| D02 | 模拟器 A 在短任务中启用缓存。 | A / 启用 / 缓存（短任务） |
| D03 | 方案 B 未启用缓存。 | B / 启用 / 缓存（否定） |
| D04 | 在同一图上，A 的耗时低于 B。 | A / 耗时低于 / B（同一图） |
| D05 | A 在批量为 8 时耗时 4 ms。 | A / 耗时 / 4 ms（批量 8） |
| D06 | 没有报告批量为 16 时的耗时。 | 批量 16 的耗时 / 报告状态 / 未报告 |
| D07 | A 的内存与 B 的内存没有显著差异。 | A 与 B / 内存差异检验 / 未见显著差异 |
| D08 | 时延与队列长度呈正相关。 | 时延 / 正相关 / 队列长度 |
| D09 | 作者推测缓存可能解释差异。 | 缓存 / 可能解释 / 差异（作者推测） |
| D10 | 作者引用文献 C，称它使用队列 D。 | C / 使用 / D（二手转述） |
| D11 | 本文将弹性缓存简称为 EC。 | EC / 是本文简称 / 弹性缓存 |
| D12 | 在低负载下，EC 减少重试次数。 | EC / 减少 / 重试次数（低负载） |
| D13 | 当网络断开，客户端转入离线模式。 | 客户端 / 转入 / 离线模式（网络断开） |
| D14 | 首轮实验的均值为 3.2 s。 | 首轮实验 / 均值 / 3.2 s |
| D15 | 第二轮只统计完成的任务。 | 第二轮 / 统计范围 / 已完成任务 |
| D16 | 样例集 E 不含长序列。 | E / 含有 / 长序列（否定） |
| D17 | 测试只覆盖单节点环境。 | 测试 / 覆盖范围 / 单节点环境 |
| D18 | 表中方案 B 的重试次数为 2。 | B / 重试次数 / 2（表中） |
| D19 | 正文称方案 B 的重试次数为 3。 | B / 重试次数 / 3（正文，与 D18 冲突） |
| D20 | 首轮平均耗时的置信区间为 2.0–3.0 ms。 | 首轮平均耗时 / 置信区间 / 2.0–3.0 ms |
