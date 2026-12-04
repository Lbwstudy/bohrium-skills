---
name: zzu-evidence-literature-graph
description: Build a queryable literature knowledge graph with source-grounded entities, directed relations, aliases, and evidence anchors. Use for research graph extraction or updates.
---

# 文献知识图谱构建

## 用途与调用

本 Skill 把实际论文集合转成可查询、可回查的实体—关系图谱。接到实体/关系抽取、别名归一、图谱构建/增量更新或图谱问答任务时调用。以 `/input/task.md` 的本体、范围、查询问题和输出格式为准；不得由领域常识补充论文未提及的节点或边。

先读取 `/input` 中每一份实际材料、`/input/task.md` 和 `/input/case.json`，记录论文版本及 `case_id`，按 `output_contract` 保留输出字段。工具与版本以 `environment/resources.yaml` 为准。将临时图谱和处理中间数据放 `/app/work`，契约要求的最终文件与完整结果 JSON 放 `/app/output`。

## 图谱工作流

1. 读取 `corpus-manifest.json` 的两条独立论文记录，逐篇核对 DOI、作者、来源哈希标记和许可。使用 `material.json` 找段落，再回到 `primary-material.json` 或 `secondary-material.json` 验证段落归属。根 DOI、题名、作者只属于第一篇。同一篇的不同文件形式共享一个来源。行内符号有歧义时回看 `secondary-publisher.xml`，将图像、附件或底层数据的缺失标为未知。
2. 为实体分配来源内稳定 ID。建立别名表，先做大小写/空格/标点等保守规范化。缩写、译名、简称或预印本与正式版只有在上下文/标识符能证明同一时合并，记录规范名、别名、合并依据及来源。证据不足的同名实体分开并标冲突。
3. 识别每篇的材料/对象、方法、任务、数据集、指标或结论。每条边按本体记录方向、条件和证据类型。跟踪跨篇候选的合并依据与不合并原因。通用概念可在证据充分时对齐，样本、模型实例、数据集和结果按论文与实际条件区分。作者陈述、二手转述、推测和实证均分别标记。
4. 每个实质节点及边使用独立论文 `source_id`、组织方 JATS `paragraph_id` 和可逐字回查的短引，附必要的条件和证据强度。使用 `(source_id, paragraph_id)` 组合定位，段落编号相同也不能跨篇混用。题面这批输入没有 PDF 页码。将未报告与源内或跨源冲突分别保留。
5. 在 `/app/work/graph.json` 写暂存图谱，四组记录为 `sources`、`evidence`、`nodes`、`edges`，各组均有唯一字符串 `id`。证据项写 `source_id`、`paragraph_id`、`quote`；节点和边的 `evidence` 写证据 ID 列表；边含 `subject`、`predicate`、`object`。在 `/app/work/queries.json` 写至少三条从实际材料出发的不同查询，每条含 `id`、`question`、`filters`。过滤可用 `subject`、`predicate`、`object`、`source_id`，同条条件同时匹配。优先覆盖题面查询并跨两篇取证，确实无匹配时写未确定。多跳查询拆成相邻边查询，在中间节点上求交后复核证据。
6. 用平台的 Python 3 调用随包 `query_graph.py`，只需标准库，无额外安装。Agent 加载到 `/skills/weekly-skill` 时运行 `python3 /skills/weekly-skill/query_graph.py /app/work/graph.json /app/work/queries.json /app/work/query-results.json`。脚本核验两源覆盖和引用关系，返回匹配的节点、边及证据 ID。逐条核实短引确在材料中，选回原图节点和证据记录组成结果子图，再按题面指定模式输出。
7. 按 `output_contract` 导出 `/app/output/result.json` 及所需图谱文件。仅在实际契约要求时另交查询文件；否则在相应契约字段展示已执行查询、子图与证据。脚本报错时先修图谱 ID 或查询条件，材料仍不足则保留局限并如实标记状态。增量任务保留已有 ID 和来源证据。

只输出题面和运行时契约要求的文件与字段，不添加 README、额外章节、无关图谱或预制案例答案。`result.json` 仅包含原 `output_contract` 字段和平台要求的 `case_id`，不扩展契约字段。若题面要求可编辑 Office、幻灯片或图表文件，使用环境声明的渲染工具生成真实 PDF/PNG 预览供检查；没有渲染工具或渲染失败时如实报告，不伪造预览。

## 核对清单

- `/app/output/result.json`：所有契约字段和 `case_id` 齐全，包含状态、证据来源与未决项。
- 图谱节点：两篇独立来源均有证据支持的节点；每个节点和边可用来源 ID、JATS 段落 ID 与短引回查。
- 图谱边：谓词、方向、条件和证据相符；每条边可回查，不以共现冒充支持关系。
- 实体对齐：每个别名合并有记录与依据；歧义未合并或显式标记。
- 查询结果：题目要求的问题均回答；至少三项真实查询及证据子图可复核，证据不足明确返回未知。
- 文件与序列化：满足题面格式，JSON 可解析，引用 ID 存在，所有输出路径有效。

## 最小调用示例

下例为**虚构调用与图谱输出示意**，仅说明节点、边及证据的关联，不是固定案例结果。

```text
输入：虚构论文 A 的 JATS 段落 p1 写「本研究使用方法 M。」；论文 B 的 p1 写「本研究测量指标 N。」
调用：分别绑定两处证据，构建边 e1（A uses M）及 e2（B measures N），调用 query_graph.py
示意输出：uses → e1 与 A:p1，measures → e2 与 B:p1，contradicts → undetermined
```

```json
[
  {"id":"q1","question":"论文 A 使用什么方法？","filters":{"predicate":"uses","source_id":"A"}},
  {"id":"q2","question":"论文 B 使用什么指标？","filters":{"predicate":"measures","source_id":"B"}},
  {"id":"q3","question":"是否存在矛盾证据？","filters":{"predicate":"contradicts"}}
]
```

若任务契约指定其他字段或格式，以实际契约为准；该示例不构成可提交的正式数据。
