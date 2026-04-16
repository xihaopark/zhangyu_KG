# 知识图谱（KG）建库 — 预备工作说明

本文档与 `DATABASES_OVERVIEW.md`、`slices_actual/manifest.tsv` 配套，面向**开始生成 KG 之前**的准备工作：每个数据源的**内容语义**、在本仓库中的**定位**、**关键字段 / 标识符**，以及**库与库之间的潜在关联方式**。完整原始文件若未放在本仓库，则以 `slices_actual/<数据集名>/` 下的抽样为准。

---

## 1. 全局约定（建议在建图前固定）

| 维度 | 建议 |
|------|------|
| **物种** | 为每条边或实体保留 `tax_id`（NCBI Taxonomy）；跨物种资源（STRING、WikiPathways GMT）必须按文件/集合区分物种，避免混接。 |
| **基因 / 蛋白** | 人类优先统一为 **NCBI Gene ID（Entrez）** 与 **HGNC 符号**；蛋白层可用 **UniProt** 作桥。STRING 使用 `species_id.protein_id`，需映射表。 |
| **化合物** | **HMDB**、**MiMeDB**、**CTD** 分别用 HMDB accession、`mime_id`、MESH/CHEBI 等；用 **InChIKey** 作跨库化学同一性优先键。 |
| **疾病** | 优先保留源库 ID：**MedDRA**（Disbiome）、**OMIM**（ClinVar 等）、自由文本名（HMDAD）需单独规范化。 |
| **通路** | **WikiPathways**：GMT 中 `WP####`；**Reactome**：StableIdentifier / 数据库内部 DB_ID。 |
| **文献** | **PMID** 作为跨库最强的弱关联边（证据边）。 |

### 1.1 规范化字段体系（Canonical fields，建 pipeline 时必守）

本节解决：**原始列名 / XML 属性各不相同**时，如何在 IR 与落库层使用**同一套字段名、类型与主键规则**，并保留溯源。

#### 设计原则

| 原则 | 说明 |
|------|------|
| **解析与规范分离** | Adapter 只负责读出「源字段」；**Normalize** 步骤统一写出「规范字段」。禁止在 materialize 层直接拼接各源原始列名。 |
| **标识符带命名空间** | 全局主键建议使用 **CURIE 风格** `namespace:local_id`（字符串），避免纯数字在不同源之间撞车。例：`ncbi_gene:6416`、`string:9606.ENSP000003xxx`（具体格式见下表）。 |
| **ID 一律规范化字符串** | Entrez、PMID、tax_id 在 JSON/SQL 中可能是数字，**进入 IR 时统一 `str()`**，并去掉前导零争议（PMID 不补零、Gene ID 不补零，与源一致）。 |
| **物种显式** | 任何基因/蛋白/通路成员边必须带 `tax_id`（字符串）；未知时用 `null` 并打 `tax_id_confidence: low`。 |
| **保留原始值** | 每个节点/边保留 `source_dataset`、`source_record_id`；需要调试时在 `properties_raw` 或 `source_payload` 中存一份**未改名的源字段子集**（可选，大字段可哈希或截断）。 |
| **可空与未知** | 规范字段缺失用 `null`，不用 `"-"`、`""`、`"N/A"` 混用；字符串 **trim**，基因符号 **不强行 upper**（按源或 HGNC 规则在映射层处理）。 |

#### 节点规范字段（建议最小集）

所有节点类型共享：

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | string | 图内唯一，建议等于 `entity_type:primary_key` 或哈希 |
| `entity_type` | enum | `gene`, `protein`, `pathway`, `metabolite`, `chemical`, `disease`, `taxon`, `variant`, `publication`, … |
| `tax_id` | string \| null | NCBI Taxonomy，**仅适用于生物实体**；化合物/部分疾病可为 null |
| `labels` | string[] | 兼容属性图多标签 |
| `source_refs` | object[] | `{ "dataset": "biogrid", "id": "103" }`，支持多源合并 |
| `name` | string \| null | 展示用主名称 |
| `synonyms` | string[] | 可选 |

**类型特有主键（写入 `primary_ids` 或拆成独立列）**：

| entity_type | 主键字段（规范名） | CURIE / 格式约定 |
|---------------|-------------------|-------------------|
| `gene` | `ncbi_gene_id` | `ncbi_gene:<id>` |
| `protein` | `protein_id` | 优先 `uniprot:<AC>`；STRING 原生用 `string:<taxid>.<locus>` |
| `pathway` | `pathway_id` | `wikipathways:WP####` 或 `reactome:R-HSA-####`（按选定源） |
| `metabolite` | `metabolite_id` | `hmdb:HMDB#######` 或 `mimedb:<mime_id>` |
| `chemical` | `chemical_id` | `mesh:<Dxxxxxx>`（CTD）等 |
| `disease` | `disease_id` | `meddra:<id>` / `mondo:…` / `omim:…`；**仅文本时**用 `text:<normalized_slug>` 占位 |
| `taxon` | `tax_id` | `ncbi_taxon:<id>` |
| `variant` | `variant_id` | `clinvar:VCV########`（示例） |
| `publication` | `pmid` | `pubmed:<pmid>` |

#### 边规范字段（建议最小集）

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | string | 边唯一（可哈希 source+subject+predicate+object+evidence） |
| `subject_id` | string | 节点 `id` |
| `predicate` | string | **受控词表**，如 `interacts_with`, `member_of_pathway`, `associated_with_disease`, `chemical_affects_gene_expression`（建议维护 `predicates.yaml`） |
| `object_id` | string | 节点 `id` |
| `tax_id` | string \| null | 该断言适用的物种；无则 null |
| `negated` | bool | 否定断言（若源支持） |
| `confidence` | float \| null | 统一 0–1；STRING 等整数分先 `/1000` 再入库 |
| `evidence` | object[] | 每条含 `dataset`, `source_record_id`, `pmid?`, `score?`, `method?` |

#### 源字段 → 规范字段（示例映射）

| 数据源 | 源字段（示意） | 规范字段 / 行为 |
|--------|----------------|-----------------|
| BioGRID | `Entrez Gene Interactor A` | `subject_id` → `ncbi_gene:<A>`（配 `Organism ID` → `tax_id`） |
| BioGRID | `Publication Source` `PUBMED:9006895` | 解析为 `evidence[].pmid` |
| STRING | `protein1`, `protein2`, `combined_score` | `subject_id`/`object_id` 用 `string:…`；`confidence` = score/1000 |
| WikiPathways | `members[]` | 每条 `member_of_pathway`，object=`ncbi_gene:<id>`，`tax_id` 从 GMT 文件名/集合解析 |
| CTD | `GENE:55613`, `MESH:D014638` | `chemical_affects_gene`；`mesh:…` + `ncbi_gene:…` |
| ClinVar | `Gene/@GeneID`, `Accession` | `variant` 节点 + `variant_associated_with_gene` |
| HMDB | `accession` | `metabolite_id` = `hmdb:<accession>` |
| MiMeDB | `mime_id`, `hmdb_id` | 主节点 `mimedb:…`；`hmdb_id` 非空则加 `same_as` 或 `xref` 边 |
| HMDAD | `Disease`, `Microbe`, `PMID` | 疾病/微生物先 `text:` 或名称节点；**规范化阶段**再接本体 ID |
| Disbiome | `meddra_id`, `organism_ncbi_id` | `meddra:…`、`ncbi_taxon:…` |

#### 校验规则（阶段 E 可自动化）

- `predicate` 必须在受控列表中；新增谓词需走版本化评审。
- 同一对 `(subject,predicate,object,tax_id)` 多源合并时，**合并 `evidence` 数组**，不覆盖分数。
- 所有对外查询接口只暴露**规范字段**；原始列名仅出现在 debug 导出。

---

## 2. 数据源一览（边类型 × 本仓库位置）

| 数据源 | 主要 KG 边类型（语义） | `slices_actual` 下目录 | 抽样状态 |
|--------|------------------------|-------------------------|----------|
| STRING | 蛋白–蛋白（多证据通道） | `STRING_protein.links.detailed.v12.0.txt.gz/` | ok |
| BioGRID | 基因/蛋白–基因/蛋白（实验相互作用） | `BIOGRID-ALL-5.0.255.tab3.zip/` | ok |
| pmidMIF30 (MINT 等) | 分子相互作用（PSI-MI XML） | `pmidMIF30.zip/samples/` | ok |
| WikiPathways | 通路–基因（成员关系） | `wikipathways/` | ok |
| Reactome | 通路/反应/分子事件（关系型或图） | `gk_current.sql.gz/`, `reactome.graphdb.dump/` | ok |
| CTD | 化学物–基因（表达等） | `CTD_chem_gene_ixns_structured.xml.gz/` | ok |
| ClinVar | 变异–基因–疾病（临床意义） | `ClinVarVCVRelease_00-latest.xml.gz/` | ok |
| HMDB | 代谢物实体 + 性质/分类 | `hmdb_metabolites.zip/` | ok |
| MiMeDB | 微生物相关代谢物 | `mimedb_metabolites_v2.xml.gz/` | ok |
| BRENDA | 酶–反应/底物（酶学） | `brenda_2026_1.txt.tar.gz/` | ok |
| VMH Recon3D | 代谢网络（矩阵/反应） | `VMH_Recon3D_301.zip/samples/` | ok |
| HMDAD | 微生物（名）–疾病 | `HMDAD_data_download.txt/` | ok |
| Disbiome | 微生物–疾病/样本（实验粒度） | `disbiome_experiment.txt/` | ok |
| NCBI Genomes | 基因组/注释（序列层） | `NCBI_Genomes/genomes/` | ok |
| Supplementary | 混合（依文件扩展名） | `Supplementary_files.zip/samples/` | ok |
| JGI IMG | 微生物基因组/功能（若可用） | `JGI_IMG_IUIG_download.zip/` | **warning：ZIP 无法解析** |

### 2.1 内容输入 vs 桥接 / 规范化查询

下面区分两类用途（同一真实数据库在不同流水线阶段可兼有多种角色）：

| 角色 | 含义 | 典型用法 |
|------|------|----------|
| **A. 内容输入（Content）** | 作为 **KG 的一手断言来源**：直接生成实体与关系边，承载生物学/医学语义。 | 解析 → Normalize → 入图；统计「来自某库的边数」。 |
| **B. 桥接 / 规范化查询（Bridge / Lookup）** | 作为 **ID、符号、本体对齐与查询解析** 的支撑：减少跨源同义异名，不（或弱）作为「领域事实」的主来源。 | 离线映射表、resolver API、SPARQL/REST 查 synonym；**不入图或仅入轻量 `Xref` 边**。 |

#### A. 本项目中以「内容输入」为主的数据源

这些在 `slices_actual` / 计划全量中 **应走完整 Extract→Normalize→Materialize**，产出规范节点/边：

| 数据源 | 主要产出（概念上） |
|--------|-------------------|
| STRING | 蛋白–蛋白关联边 + 通道分 |
| BioGRID / pmidMIF30 | 分子相互作用边 + 实验/文献证据 |
| WikiPathways | 通路–成员（基因） |
| Reactome | 通路/反应/分子事件（SQL 或图 dump） |
| CTD | 化学物–基因（及关系类型文本） |
| ClinVar | 变异、基因、临床断言 |
| HMDB / MiMeDB | 代谢物节点及属性、部分关联 |
| BRENDA | 酶–反应/底物等（解析规则较重） |
| VMH Recon3D | 代谢反应网络（矩阵/反应列表） |
| HMDAD / Disbiome | 微生物–疾病及相关实验粒度信息 |
| NCBI Genomes | 组装、注释、序列层实体（按产品选子集） |
| Supplementary | 依论文补充材料单独定 schema |
| JGI IMG | 微生物基因组/功能（数据就绪后） |

#### B. 桥接 / 规范化查询（通常需单独准备或以外部服务为主）

以下多数 **不在** 你当前 `DATABASES_OVERVIEW` 清单里作为「与 STRING 同级的一行下载」，但建 KG 时 **应规划为映射层**；与 A 类关系是 **查询/对齐** 而非「再灌一套 BioGRID」：

| 资源 | 作用 | 备注 |
|------|------|------|
| **NCBI Gene（Entrez）** | 基因 ID 与符号、aliases、**tax_id** 权威对齐 | 内容库（如 BioGRID）已带 Gene ID 时，Gene 仍常作 **规范化枢纽** |
| **NCBI Taxonomy** | `tax_id`、学名、层级 | STRING/WikiPathways 物种解析、Disbiome `organism_ncbi_id` 校验 |
| **UniProt** | 蛋白 Accession、Gene 交叉引用 | STRING `protein` ↔ Entrez/Reactome **核心桥梁** |
| **HGNC** | 人类基因符号与 Entrez 映射 | 人类通路/变异展示名统一 |
| **Ensembl** | 基因/转录本 ID | Reactome、PSI-MI 里常见 |
| **MeSH** | CTD 中化学/疾病 ID 语义 | CTD 条目是内容；MeSH 本体常用于 **标签规范化** |
| **MedDRA / ICD / MONDO 等** | 疾病编码归一 | Disbiome 有 MedDRA；HMDAD 多为文本 → **映射查询层** |
| **OMIM** | 基因–疾病编号 | ClinVar 字段中出现；可作 **xref** |
| **ChEBI / PubChem** | 化合物 ID | HMDB/CTD 化学交叉引用 |
| **PubMed** | 文献节点与证据边 | 多源 PMID：建议 **Publication 为内容节点**，但 **PubMed 元数据抓取**属查询/富化层 |

#### 混合与实现建议

1. **同一库可兼有两种角色**：例如 **HMDB** 既产生代谢物 **内容节点**，其 XML 里的外部 ID 字段又驱动 **桥接边**（`xref_to_hmdb`, `same_inchikey`）。实现上：**内容**走主 pipeline；**xref** 可第二批任务从同一文件派生。  
2. **Reactome** 以 **内容** 为主；若你只取其中 `ReferenceEntity` 做 ID 字典而不导入反应，则退化为 **桥接**——需在项目里显式二选一或分层导入。  
3. **Pipeline 配置**：建议在 `sources.yaml` 中为每个源增加 `role: [content] | [bridge] | [content, bridge]`，桥接专用表（如本地 `gene_idmap.tsv`）单独登记为 `role: [bridge]`，避免与内容源混统计。  
4. **查询接口**：对外 SPARQL/Cypher **只暴露规范字段**；桥接解析（「这个字符串是哪个 Gene？」）放在 **应用层或独立 Resolver 服务**，不替代内容边的语义。

---

## 3. 分库说明：内容、定位、字段与库间联系

### 3.1 STRING（蛋白–蛋白）

- **内容**：蛋白质对之间的综合打分及子通道（邻域、融合、共现、共表达、实验、数据库、文本挖掘等）。
- **定位**：`slices_actual/STRING_protein.links.detailed.v12.0.txt.gz/*.json`（文本抽样）；完整文件为 gzip 表。
- **关键字段（抽样）**：`protein1`, `protein2`, `neighborhood`, `fusion`, `cooccurence`, `coexpression`, `experimental`, `database`, `textmining`, `combined_score`（多为 0–1000 整数刻度）。
- **库间联系**：`protein1/2` = `tax_id.string_locus_tag` 形式，需映射到 **UniProt / NCBI 基因** 才能与 BioGRID、Reactome、WikiPathways 对齐；**PMID** 不直接在本文件中，可通过其他库补证据边。

### 3.2 BioGRID（基因–基因等相互作用）

- **内容**：实验支持的二元相互作用，TAB3 宽表。
- **定位**：`slices_actual/BIOGRID-ALL-5.0.255.tab3.zip/*.json`。
- **关键字段**：`Entrez Gene Interactor A/B`, `Official Symbol Interactor A/B`, `Organism ID Interactor A/B`, `Experimental System`, `Publication Source`（含 PUBMED:…）, `SWISS-PROT/REFSEQ Accessions` 等（见 JSON 全列名）。
- **库间联系**：**Entrez Gene ID** 与 STRING（经映射）、WikiPathways（GMT 基因 ID 依物种而定）、Reactome（基因产物）均可对接；文献用 **PubMed**。

### 3.3 pmidMIF30 / PSI-MI 3.0（MINT 等）

- **内容**：标准化分子相互作用，条目内含 **interactor**、**experiment**、数据库交叉引用。
- **定位**：`slices_actual/pmidMIF30.zip/samples/*.xml`。
- **关键结构**：`entrySet/entry`；`interactor` 带 `xref`（`db`=`uniprot`/`ensembl`/…）；`experimentList`；引用 **pubmed**。
- **库间联系**：与 **BioGRID/IntAct** 同属 MI 生态，可用 **UniProt/Ensembl** 与 STRING、Reactome 桥接；**PMID** 直连文献图。

### 3.4 WikiPathways（通路–基因）

- **内容**：按物种的 GMT：通路名、URL、基因 ID 列表。
- **定位**：`slices_actual/wikipathways/wikipathways.first_10_pathway_records.json`。
- **关键字段**：`source_file`, `set_name`（内含 `WP####` 与物种）, `description`（通路页面 URL）, `members`（**该物种 Entrez 基因 ID** 数字串，见抽样）。
- **库间联系**：`WP####` 可与 Reactome 通过 **通路名称/基因集合重叠** 或外部映射表对齐；成员基因与 BioGRID/STRING/Reactome 通过 **Entrez**（物种一致前提下）。

### 3.5 Reactome（通路级知识）

- **内容**：**`gk_current.sql.gz`**：MySQL 转储，表如 `Pathway`, `Reaction`, `PhysicalEntity`, `ReferenceEntity` 等（需查 Reactome  schema 文档）。**`reactome.graphdb.dump`**：Neo4j 类图备份（Zstd），用于图原生加载。
- **定位**：`slices_actual/gk_current.sql.gz/`, `slices_actual/reactome.graphdb.dump/`。
- **关键字段**：以 **DB_ID** 为主键的关联表；基因/蛋白侧多挂 **UniProt/Ensembl/Entrez**（以实际表为准）。
- **库间联系**：与 WikiPathways、STRING（蛋白）、BioGRID 通过 **基因/UniProt**；与 **ClinVar** 可通过 **通路–基因–变异** 间接关联（需业务层定义）。

### 3.6 CTD（化学物–基因）

- **内容**：结构化 XML，单条记录为 **ixn**，化学物与基因在物种背景下关联。
- **定位**：`slices_actual/CTD_chem_gene_ixns_structured.xml.gz/*.xml`。
- **关键字段**：`ixn/@id`；`taxon/@id`；`reference/@pmid`；`actor type="chemical" id="MESH:..."`；`actor type="gene" id="GENE:entrez"`；`axn` 文本描述关系（如 expression）。
- **库间联系**：**MESH** 可与 HMDB 等疾病/暴露本体链衔接；**GENE:Entrez** 与 BioGRID/STRING/Reactome；**PMID** 文献边。

### 3.7 ClinVar（变异–基因–临床）

- **内容**：VCV 发布 XML，`VariationArchive` 为记录单元。
- **定位**：`slices_actual/ClinVarVCVRelease_00-latest.xml.gz/*.xml`。
- **关键字段**：`Accession`（如 VCV…）, `VariationID`, `Gene/@GeneID`, `@Symbol`, `@HGNC_ID`, **OMIM**, 基因组 **GRCh37/38** 坐标与 **HGVS**。
- **库间联系**：**GeneID/HGNC** → 其他基因中心库；**OMIM** → 疾病本体；与 **HMDB/代谢** 无直接键，需经 **基因/疾病** 间接关联。

### 3.8 HMDB（代谢物）

- **内容**：大 XML，`<metabolite>` 为记录。
- **定位**：`slices_actual/hmdb_metabolites.zip/hmdb_metabolites.xml.first_10_objects.xml`。
- **关键字段**：`accession`（HMDB#######）, `name`, `chemical_formula`, `smiles`, `inchikey`, `cas_registry_number`，以及疾病/蛋白关联子树（完整文件中更丰富）。
- **库间联系**：**InChIKey** 对齐 MiMeDB、CTD 化学物质；**疾病关联**可与 ClinVar/HMDAD/Disbiome 在 **疾病节点规范化** 后连接。

### 3.9 MiMeDB（微生物代谢物）

- **内容**：类表 XML，`<row><field name="...">`。
- **定位**：`slices_actual/mimedb_metabolites_v2.xml.gz/*.xml`。
- **关键字段**：`mime_id`, `name`, `moldb_*`, `hmdb_id`, `vmh_id`, `microbe_relations` 等。
- **库间联系**：`hmdb_id` → HMDB；`vmh_id` → VMH/Recon3D；InChIKey → 通用化学键。

### 3.10 BRENDA（酶与反应）

- **内容**：分段文本，酶 EC、反应式、底物、文献等（非简单单表）。
- **定位**：`slices_actual/brenda_2026_1.txt.tar.gz/brenda_2026_1.txt.first_10_entries.txt`。
- **关键字段**：块标签如 `RECOMMENDED_NAME`, `REACTION`, `SUBSTRATE`, `PRODUCT`, `REFERENCE` 等（需按 BRENDA 导出规则解析）。
- **库间联系**：**EC 号** 与 Reactome/VMH 反应；底物/产物名称或链接到 **HMDB/ChEBI**（需映射）。

### 3.11 VMH / Recon3D（通量代谢模型）

- **内容**：MATLAB `.mat`（代谢物、反应、化学计量矩阵等）。
- **定位**：`slices_actual/VMH_Recon3D_301.zip/samples/`。
- **关键字段**：依 `loadmat` 后变量名（如 `mets`, `rxns`, `S`）— 建图前需一次探测性加载。
- **库间联系**：代谢物 ID 常与 **HMDB/VMH ID** 对齐；与 MiMeDB 的 `vmh_id` 可对接。

### 3.12 HMDAD（微生物–疾病）

- **内容**：制表符文本，列固定。
- **定位**：`slices_actual/HMDAD_data_download.txt/*.json`。
- **关键字段**：`Disease`, `Microbe`, `Position`, `Evidence`, `PMID`。
- **库间联系**：微生物名 → **NCBI Taxonomy**（模糊名需消歧）；疾病名 → **MedDRA/DOID/ICD**（需规范化）；**PMID** 与 CTD/BioGRID 等共享文献层。

### 3.13 Disbiome（实验粒度微生物–疾病）

- **内容**：单行大 JSON 数组，对象描述实验与结局。
- **定位**：`slices_actual/disbiome_experiment.txt/*.json`。
- **关键字段（抽样）**：`experiment_id`, `disease_name`, `meddra_id`, `organism_name`, `organism_ncbi_id`, `qualitative_outcome`, `method_name`, `sample_name`, `host_type`, `publication_id` 等。
- **库间联系**：**organism_ncbi_id** 与 NCBI/IMG；**meddra_id** 与 HMDAD/临床侧；与 HMDAD 主题重叠，实体对齐需谨慎（一个偏实验，一个偏汇总）。

### 3.14 NCBI Genomes（序列与注释）

- **内容**：RefSeq 组装目录，`*.fna.gz`, `*.gff.gz`, `feature_table.txt.gz` 等；完整项目常含 **`assembly_summary_refseq.txt`** 作索引（若你同步了 `all/` 目录则在完整数据集中）。
- **定位**：`slices_actual/NCBI_Genomes/genomes/<GCF_...>/`。
- **关键字段**：组装 **GCF_***、**taxid**（在 assembly summary 或目录元数据中）、基因 **locus_tag/protein_id** 与 GFF 属性。
- **库间联系**：**taxid** 与 Disbiome/HMDAD 微生物；**蛋白 ID** 与 STRING 的 prokaryote 命名；**基因位置** 与 ClinVar（仅当同一参考基因组协调时）。

### 3.15 Supplementary files（混合）

- **内容**：期刊补充材料（`.txt`, `.net`, `.xlsx`, `.tif` 等），需按文件单独定 schema。
- **定位**：`slices_actual/Supplementary_files.zip/samples/`。
- **库间联系**：依具体论文定义，通常作为 **额外证据边** 或 **子网络** 接入。

### 3.16 JGI IMG

- **状态**：当前抽样仅 `note.txt`，ZIP 无法读取；建 KG 前应重新获取完整包或校验分卷。
- **预期联系**：**基因组/基因** 与 NCBI、代谢与 Recon/通路。

---

## 4. 库间关联示意（概念层）

```mermaid
flowchart LR
  subgraph ids [标识符枢纽]
    Entrez[Entrez Gene]
    UniProt[UniProt]
    Tax[NCBI Taxonomy]
    InChI[InChIKey]
    MeSH[MeSH / MESH]
    MedDRA[MedDRA]
  end

  STRING --> UniProt
  BioGRID --> Entrez
  WikiPathways --> Entrez
  Reactome --> UniProt
  CTD --> Entrez
  CTD --> MeSH
  ClinVar --> Entrez
  HMDB --> InChI
  MiMeDB --> HMDB
  MiMeDB --> VMH
  Disbiome --> Tax
  Disbiome --> MedDRA
  HMDAD --> Tax
```

---

## 5. 建议的落地任务清单（解析与对齐）

1. **先冻结「规范字段」与 `predicates.yaml`**（见 §1.1），再写各源 JSON Schema；源 schema 中注明 `maps_to` 指向规范字段。
2. **为每个数据源写一份机器可读 schema**（JSON Schema 或 Avro）：至少包含主键、外键、物种、时间戳、证据类型。
3. **建立 ID 映射服务或表**：Entrez ↔ UniProt（按物种）、STRING protein id ↔ UniProt、疾病名 ↔ MedDRA/OMIM（分层策略）。
4. **区分边类型**：物理相互作用、统计关联、 curated 通路归属、临床断言、文献共现，避免语义混为同一种边（映射到不同 `predicate`，禁止混用）。
5. **Reactome**：选定 **SQL 导入** 或 **图 dump 还原** 其一为主，另一作校验，避免双份不一致。
6. **大文件**：ClinVar、CTD、STRING、HMDB 全量解析采用 **流式**（见 `DATABASES_OVERVIEW.md`）。
7. **JGI**：未解决前，KG 中可暂留占位节点或从 NCBI 替代覆盖同源物种。

---

## 6. 文档与代码索引

| 资源 | 路径 |
|------|------|
| 格式与解析总览 | `DATABASES_OVERVIEW.md` |
| KG 生成流水线计划（阶段、示例优先级、目录建议） | `KG_PIPELINE_PLAN.md` |
| 抽样清单 | `slices_actual/manifest.tsv` |
| 数据源选型（访问方式等） | `Database KG.docx` |

---

*生成说明：本文档基于当前仓库内抽样与 `DATABASES_OVERVIEW.md` 整理；全量文件中的字段可能更多，以官方规范与全量解析为准。*
