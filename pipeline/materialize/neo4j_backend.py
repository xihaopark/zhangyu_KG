from __future__ import annotations

import json
import os
from typing import Any

from pipeline.schema.canonical import CanonicalEdge, CanonicalNode

try:
    from neo4j import GraphDatabase
except ImportError:
    GraphDatabase = None  # type: ignore


CONSTRAINT_CYPHER = """
CREATE CONSTRAINT kgnode_id_unique IF NOT EXISTS
FOR (n:KGNode) REQUIRE n.id IS UNIQUE
"""


def _props(n: CanonicalNode) -> dict[str, Any]:
    return {
        "entity_type": n.entity_type,
        "tax_id": n.tax_id,
        "name": n.name,
        "labels_extra": json.dumps(n.labels, ensure_ascii=False),
        "source_refs": json.dumps([r.to_dict() for r in n.source_refs], ensure_ascii=False),
        "props": json.dumps(n.properties, ensure_ascii=False),
    }


def _edge_props(e: CanonicalEdge) -> dict[str, Any]:
    return {
        "predicate": e.predicate,
        "tax_id": e.tax_id,
        "negated": e.negated,
        "confidence": e.confidence,
        "evidence": json.dumps([x.to_dict() for x in e.evidence], ensure_ascii=False),
        "props": json.dumps(e.properties, ensure_ascii=False),
    }


def write_neo4j(
    uri: str,
    user: str,
    password: str,
    nodes: list[CanonicalNode],
    edges: list[CanonicalEdge],
    batch_size: int = 500,
) -> None:
    if GraphDatabase is None:
        raise RuntimeError("neo4j driver not installed; pip install neo4j")

    driver = GraphDatabase.driver(uri, auth=(user, password))
    try:
        with driver.session() as session:
            session.run(CONSTRAINT_CYPHER)
            for i in range(0, len(nodes), batch_size):
                batch = nodes[i : i + batch_size]
                session.run(
                    """
                    UNWIND $rows AS row
                    MERGE (n:KGNode {id: row.id})
                    SET n.entity_type = row.entity_type,
                        n.tax_id = row.tax_id,
                        n.name = row.name,
                        n.labels_extra = row.labels_extra,
                        n.source_refs = row.source_refs,
                        n.props = row.props
                    """,
                    rows=[{"id": n.id, **_props(n)} for n in batch],
                )
            for i in range(0, len(edges), batch_size):
                batch = edges[i : i + batch_size]
                session.run(
                    """
                    UNWIND $rows AS row
                    MATCH (s:KGNode {id: row.subject_id})
                    MATCH (o:KGNode {id: row.object_id})
                    MERGE (s)-[r:REL {id: row.id}]->(o)
                    SET r.predicate = row.predicate,
                        r.tax_id = row.tax_id,
                        r.negated = row.negated,
                        r.confidence = row.confidence,
                        r.evidence = row.evidence,
                        r.props = row.props
                    """,
                    rows=[
                        {
                            "id": e.id,
                            "subject_id": e.subject_id,
                            "object_id": e.object_id,
                            **_edge_props(e),
                        }
                        for e in batch
                    ],
                )
    finally:
        driver.close()


def neo4j_config_from_env(default_uri: str, default_user: str, default_password: str) -> tuple[str, str, str]:
    return (
        os.environ.get("NEO4J_URI", default_uri),
        os.environ.get("NEO4J_USER", default_user),
        os.environ.get("NEO4J_PASSWORD", default_password),
    )
