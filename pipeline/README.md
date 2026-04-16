# KG 构建流水线

## 依赖

```bash
cd /path/to/zhangyu_KG
pip install -r requirements.txt
```

## 使用本地 sample（默认）

配置见 `config/sources.yaml`（路径相对于仓库根目录）。

```bash
export PYTHONPATH=.
python pipeline/run_build.py --sqlite output/kg_staging.db
```

生成 SQLite：`kg_nodes`、`kg_edges` 表；列为规范字段（见 `KG_PREPARATION.md` §1.1）。

## Neo4j

1. 本地启动 Neo4j 5.x，设置密码。
2. 环境变量（推荐）：

```bash
export NEO4J_URI=neo4j://127.0.0.1:7687
export NEO4J_USER=neo4j
export NEO4J_PASSWORD=yourpassword
export PYTHONPATH=.
python pipeline/run_build.py --sqlite output/kg_staging.db --neo4j
```

节点标签：`KGNode`，属性含 `entity_type`、`tax_id`、`name`、`props`（JSON 字符串）等。关系类型：`REL`，属性 `predicate`、`evidence`（JSON）等。

## 全量数据

将 `config/sources.yaml` 中各 `path` 改为完整下载文件路径；各 adapter 接口保持不变，在 loader 内改为流式解析即可（后续迭代）。
