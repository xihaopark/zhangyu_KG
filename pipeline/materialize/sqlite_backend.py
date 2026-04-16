from __future__ import annotations

import sqlite3
from pathlib import Path

from pipeline.schema.canonical import CanonicalEdge, CanonicalNode


SCHEMA = """
CREATE TABLE IF NOT EXISTS kg_nodes (
    id TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,
    tax_id TEXT,
    name TEXT,
    labels_json TEXT,
    source_refs_json TEXT,
    properties_json TEXT,
    source_dataset TEXT
);

CREATE TABLE IF NOT EXISTS kg_edges (
    id TEXT PRIMARY KEY,
    subject_id TEXT NOT NULL,
    predicate TEXT NOT NULL,
    object_id TEXT NOT NULL,
    tax_id TEXT,
    negated INTEGER NOT NULL DEFAULT 0,
    confidence REAL,
    evidence_json TEXT,
    properties_json TEXT,
    source_dataset TEXT
);

CREATE INDEX IF NOT EXISTS idx_edges_subject ON kg_edges(subject_id);
CREATE INDEX IF NOT EXISTS idx_edges_object ON kg_edges(object_id);
CREATE INDEX IF NOT EXISTS idx_edges_predicate ON kg_edges(predicate);
"""


def write_sqlite(
    path: Path,
    nodes: list[CanonicalNode],
    edges: list[CanonicalEdge],
    source_dataset: str = "merged",
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(SCHEMA)
        conn.execute("DELETE FROM kg_nodes WHERE source_dataset = ?", (source_dataset,))
        conn.execute("DELETE FROM kg_edges WHERE source_dataset = ?", (source_dataset,))
        for n in nodes:
            conn.execute(
                """INSERT OR REPLACE INTO kg_nodes
                (id, entity_type, tax_id, name, labels_json, source_refs_json, properties_json, source_dataset)
                VALUES (?,?,?,?,?,?,?,?)""",
                (*n.to_row(), source_dataset),
            )
        for e in edges:
            conn.execute(
                """INSERT OR REPLACE INTO kg_edges
                (id, subject_id, predicate, object_id, tax_id, negated, confidence, evidence_json, properties_json, source_dataset)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (*e.to_row(), source_dataset),
            )
        conn.commit()
    finally:
        conn.close()


def stats(path: Path) -> tuple[int, int]:
    conn = sqlite3.connect(path)
    try:
        n = conn.execute("SELECT COUNT(*) FROM kg_nodes").fetchone()[0]
        e = conn.execute("SELECT COUNT(*) FROM kg_edges").fetchone()[0]
        return int(n), int(e)
    finally:
        conn.close()
