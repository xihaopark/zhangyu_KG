# Metabolic KG — 构建流水线计划（初版）

目标：先搭好**端到端可跑通**的 KG 生成流水线骨架，再用仓库内 **`slices_actual/` 示例数据** 做第一批接入与验证；全量数据在流水线稳定后按源逐步放大。

**关联文档**：`DATABASES_OVERVIEW.md`（格式与解析）、`KG_PREPARATION.md`（**§1.1 规范化字段**、**§2.1 内容输入 vs 桥接/规范化**、分库细节）、`slices_actual/manifest.tsv`（抽样清单）。

---

## 1. 流水线总览（五段）

| 阶段 | 名称 | 产出 |
|------|------|------|
| A | **配置与清单** | 数据源注册表（路径、格式、启用开关、优先级） |
| B | **解析（Extract）** | 各源 → **源生 IR**（保留原始字段名/列名，便于单测对照官方文档） |
| C | **规范化（Normalize）** | **唯一允许写「规范字段」的步骤**：全局 ID（CURIE）、`tax_id`、受控 `predicate`、证据对象、置信度归一化；见 `KG_PREPARATION.md` §1.1 |
| D | **构图（Materialize）** | 仅消费**规范后**节点/边，写入图存储或导出文件 |
| E | **校验与观测** | 规范字段非空率、`predicate` 合法性、统计、与 `manifest` 对照 |

**要点**：**规范化字段是跨源一致性的核心**——Adapter 不得把各库异名列直接写入最终图；必须经过 **C** 层映射与校验。实现上 **B→C→D 可插拔**：每个数据源一个 adapter（B），共享 **normalize 管线**（C）与 **materialize**（D）。

---

## 2. 规范化字段（着重：与阶段 0 同步冻结）

以下内容与 `KG_PREPARATION.md` §1.1 **一致**，此处强调**工程落地顺序**：

1. **先于任何 adapter 实现**，在仓库中固定：
   - `schema/canonical_node.json` / `canonical_edge.json`（或 Pydantic）：规范节点/边字段；
   - `schema/predicates.yaml`：`predicate` 枚举、人类可读说明、是否可对称、默认是否需 `tax_id`；
   - `schema/id_prefixes.yaml`：`ncbi_gene`, `string`, `mesh`, `hmdb`, `meddra`, `pubmed` 等前缀规则。
2. **Extract 层输出**：建议仍用与源接近的字段名，但包一层 `RawRecord { dataset, record_type, payload }`，避免与规范字段混淆。
3. **Normalize 层职责清单**（必须实现为可单测函数）：
   - 所有 ID → **字符串 + CURIE**（`ncbi_gene:6416` 等）；
   - PMID、tax_id、Gene ID **去类型化**（`str()`）；
   - STRING `combined_score` → `confidence` ∈ [0,1]（÷1000）；
   - 疾病仅文本 → `text:<slug>` 占位节点 + 后续 `xref`；
   - 合并多源同一对实体时 **append `evidence[]`**，不丢分数字段。
4. **Materialize 层**：只读规范结构；若发现非规范字段名，视为 pipeline bug。

**阶段 0 交付物**在原有 IR 基础上，**必须增加**：`predicates.yaml` + 至少一条从 BioGRID 源字段到规范边的 **golden test**（输入一行 / 一条 JSON → 期望 `subject_id`/`predicate`/`object_id`/`evidence`）。

---

## 3. 阶段划分与时间顺序

### 阶段 0：约定、规范字段与 IR（1 个迭代）

- 固定 **实体类型枚举** 与 **本文档第 2 节**、`KG_PREPARATION.md` **§1.1** 中的规范节点/边字段。
- 固定 **IR 双层结构**：
  - **RawRecord**（Extract）：保留源字段名；
  - **CanonicalNode / CanonicalEdge**（Normalize 输出）：仅规范字段。
- 在仓库中增加 **`pipeline/`**（或 `kg/`）目录，包含：
  - `config/sources.yaml`：数据源 → `slices_actual` 路径映射。
  - `schema/predicates.yaml`、`schema/id_prefixes.yaml`。
  - `schema/canonical_*.json` 或 Pydantic：`CanonicalNode` / `CanonicalEdge`。
- **交付物**：能从空配置跑通「零边」的 `run.py`；**加一条 BioGRID → 规范边的 golden test**。

### 阶段 1：骨架流水线 + 仅示例 JSON/XML（优先低依赖源）

用 **已是 JSON 或小块 XML 的抽样** 先打通 B→E，避免一开始处理 gzip 全量。

| 优先级 | 数据源 | 示例路径 | 说明 |
|--------|--------|----------|------|
| P0 | BioGRID | `.../BIOGRID-ALL-5.0.255.tab3.zip/*.json` | 列已结构化，直接映射 `Gene-Gene` 边 + PMID |
| P0 | STRING | `.../STRING_*.json` | 蛋白对 + 多通道分数字段 |
| P0 | WikiPathways | `.../wikipathways.first_10_pathway_records.json` | 通路–基因 + WP id |
| P0 | HMDAD | `.../HMDAD_data_download.txt/*.json` | 微生物–疾病 + PMID |
| P0 | Disbiome | `.../disbiome_experiment.txt/*.json` | 实验粒度 + tax / MedDRA |
| P1 | CTD | `.../CTD_*.first_10_objects.xml` | 流式 XML 试跑（小文件可 DOM） |
| P1 | ClinVar | `.../ClinVar*.first_10_objects.xml` | 变异–基因 |
| P1 | HMDB | `.../hmdb_metabolites.xml.first_10_objects.xml` | 代谢物节点 |
| P1 | MiMeDB | `.../mimedb_*.first_10_objects.xml` | 行字段 → Metabolite |
| P2 | pmidMIF30 | `.../pmidMIF30.zip/samples/*.xml` | PSI-MI 解析器单独测 |
| P2 | BRENDA | `.../brenda_*.first_10_entries.txt` | 块解析规则 |
| P2 | Reactome SQL | `gk_current.sql.gz/*.sql` | 仅解析 `INSERT INTO` 表名列表或极小样本，确认表选择 |
| P3 | VMH `.mat` | `VMH_Recon3D_301.zip/samples/` | 探测 `loadmat` 结构后再建模 |
| P3 | NCBI Genomes | `NCBI_Genomes/genomes/...` | 先 **assembly 元数据** 或单 GFF 抽样，不展开全基因组 |
| — | JGI | `JGI_IMG_IUIG_download.zip/note.txt` | **跳过**，待原始包可用 |

**交付物**：一键命令生成「示例 KG」（节点/边数量可查），README 中写明命令与预期规模。

### 阶段 2：映射表与跨库边（在 Normalize 层完成）

- 在 **规范字段已冻结** 的前提下，实现 **最小映射层**（SQLite/表）：
  - Entrez 基因 ID 字符串化、物种从 `Organism ID` / `source_file` 继承 → 写入每条边的 `tax_id`。
  - STRING：`string:<tax>.<locus>` 节点 ID；`interacts_with` + `confidence`；不强制连到 UniProt（避免阻塞）。
  - 疾病：HMDAD 自由文本 vs Disbiome `meddra_id` — 规范层两种都允许：`disease_id` 分别为 `text:…` 与 `meddra:…`；用 `same_as` / `xref`（若策略允许）后续再接本体。
- **交付物**：统计报告（每数据集节点/边数、**规范字段完整率**、`predicate` 未知计数、孤立节点比例、跨源共享 PMID 数）。

### 阶段 3：全量接入策略（流水线不变，换输入）

- 将 `sources.yaml` 中路径指向**真实下载文件**，解析器改为 **流式**（gzip/XML iterparse/ijson）。
- 按 `DATABASES_OVERVIEW.md` 第 4 节建议顺序：**assembly 索引 / WikiPathways → BioGRID+STRING → CTD/ClinVar → Reactome → 其余**。
- **交付物**：分源开关、分源日志、失败重试与跳过策略（如 JGI）。

### 阶段 4：生产化（可选）

- 增量更新、版本戳、图谱 diff、简单 SPARQL/Cypher 回归测试集。

---

## 4. 目录与命令建议（待你落地时创建）

```
zhangyu_KG/
  pipeline/
    config/sources.yaml      # 示例路径指向 slices_actual
    schema/
      canonical_node.py      # CanonicalNode（仅规范字段）
      canonical_edge.py      # CanonicalEdge
      predicates.yaml        # 受控 predicate
      id_prefixes.yaml       # CURIE 前缀
    adapters/                # Extract → RawRecord
    normalize/               # RawRecord → Canonical*（字段规范化核心）
    materialize/             # 只接受 Canonical*；写 Neo4j / SQLite / RDF
    tests/
      golden/                # 源样例 → 规范边 JSON
    run_build.py             # 入口
  slices_actual/             # 现有示例，不改
  KG_PREPARATION.md          # §1.1 规范化字段权威说明
  KG_PIPELINE_PLAN.md        # 本文档
```

**最小验收（阶段 1 结束）**：`python pipeline/run_build.py --profile slices` 成功，且输出中至少包含 BioGRID + WikiPathways + 一条 HMDAD/Disbiome 边。

---

## 5. 风险与依赖（计划中显式记录）

| 项目 | 处理 |
|------|------|
| Reactome 全量 | SQL 极大；示例阶段只认表结构，全量用官方导入流程或子集导出 |
| `reactome.graphdb.dump` | 与 SQL 二选一作主源，避免双份语义冲突 |
| 疾病对齐 | 示例阶段保留原始字符串与源 ID，不强行合并 |
| JGI | 未就绪前 pipeline 中 `enabled: false` |

---

## 6. 下一步行动（可直接照做）

1. 新建 `schema/predicates.yaml`、`id_prefixes.yaml` 与 `CanonicalNode`/`CanonicalEdge` 定义（对齐 `KG_PREPARATION.md` §1.1）。  
2. 新建 `pipeline/` 与 `config/sources.yaml`，把所有 `slices_actual` 示例路径登记进去。  
3. 实现 **normalize** 核心函数 + **BioGRID golden test**，再实现 **BioGRID + WikiPathways** 两个 adapter（仅输出 RawRecord → 经 normalize）。  
4. 实现 **materialize** 到易查格式（推荐：SQLite + `nodes`/`edges` 表，列名=**规范字段名**）。  
5. 按上表 P0→P1 顺序逐个加 adapter；每加一个跑一次构建与 **规范字段校验**。  
6. 全量数据就绪后，只改 Extract（流式）与配置，**不重写规范层**。

---

*本计划与 `KG_PREPARATION.md` §1.1 规范字段一致；图数据库（如 Neo4j）仅在 materialize 层适配，**规范字段名不应随存储而变**。*
