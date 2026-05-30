from __future__ import annotations

import sqlite3
from pathlib import Path

from pipeline.schema.canonical import CanonicalEdge, CanonicalNode

_SCHEMA_TABLES = """
CREATE TABLE IF NOT EXISTS kg_meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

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
"""

_SCHEMA_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_edges_subject ON kg_edges(subject_id);
CREATE INDEX IF NOT EXISTS idx_edges_object ON kg_edges(object_id);
CREATE INDEX IF NOT EXISTS idx_edges_predicate ON kg_edges(predicate);
"""

SCHEMA = _SCHEMA_TABLES + _SCHEMA_INDEXES

_UPSERT_NODE = """
INSERT INTO kg_nodes
    (id, entity_type, tax_id, name, labels_json, source_refs_json, properties_json, source_dataset)
VALUES (?,?,?,?,?,?,?,?)
ON CONFLICT(id) DO UPDATE SET
    name    = CASE WHEN excluded.name    IS NOT NULL AND name    IS NULL THEN excluded.name    ELSE name    END,
    tax_id  = CASE WHEN excluded.tax_id  IS NOT NULL AND tax_id  IS NULL THEN excluded.tax_id  ELSE tax_id  END
"""

_INSERT_EDGE = """
INSERT OR IGNORE INTO kg_edges
    (id, subject_id, predicate, object_id, tax_id, negated, confidence, evidence_json, properties_json, source_dataset)
VALUES (?,?,?,?,?,?,?,?,?,?)
"""

# Faster variant for sources where nodes are immutable (no name/fields to backfill).
_INSERT_NODE_IGNORE = """
INSERT OR IGNORE INTO kg_nodes
    (id, entity_type, tax_id, name, labels_json, source_refs_json, properties_json, source_dataset)
VALUES (?,?,?,?,?,?,?,?)
"""

COMMIT_EVERY       = 200_000
COMMIT_EVERY_LARGE = 2_000_000   # used for high-volume sources like STRING


def open_incremental(
    path: Path, temp_dir: Path | None = None, resume: bool = False
) -> sqlite3.Connection:
    """Open (or create) the KG database.

    resume=True  → keep existing data; only skip sources already marked done.
    resume=False → wipe tables and start fresh.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False: the writer thread uses this connection exclusively
    # during bulk loads; the main thread holds it at all other times.
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")   # safe in WAL mode; skips per-commit fsync
    conn.execute("PRAGMA cache_size=-262144")   # 256 MB page cache
    conn.execute("PRAGMA mmap_size=4294967296") # 4 GB memory-mapped I/O
    conn.execute("PRAGMA temp_store=2")
    if temp_dir is not None:
        temp_dir.mkdir(parents=True, exist_ok=True)
        conn.execute(f"PRAGMA temp_store_directory='{temp_dir}'")
    if resume:
        # On resume the tables already exist; skip index creation — the STRING
        # fast path drops and rebuilds them anyway, so building them here would
        # be wasted work (and slow on multi-billion-row tables).
        conn.executescript(_SCHEMA_TABLES)
    else:
        conn.executescript(SCHEMA)
        conn.execute("DELETE FROM kg_nodes")
        conn.execute("DELETE FROM kg_edges")
        conn.execute("DELETE FROM kg_meta")
    conn.commit()
    return conn


def mark_source_done(conn: sqlite3.Connection, source: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO kg_meta (key, value) VALUES (?, 'done')",
        (f"source:{source}",),
    )
    conn.commit()


def mark_edge_indexes_pending(conn: sqlite3.Connection, source: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO kg_meta (key, value) VALUES (?, 'pending')",
        (f"edge_indexes:{source}",),
    )
    conn.commit()


def clear_edge_indexes_pending(conn: sqlite3.Connection, source: str) -> None:
    conn.execute(
        "DELETE FROM kg_meta WHERE key = ?",
        (f"edge_indexes:{source}",),
    )
    conn.commit()


def get_done_sources(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT key FROM kg_meta WHERE value = 'done'"
    ).fetchall()
    return {r[0].removeprefix("source:") for r in rows}


def get_pending_edge_indexes(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT key FROM kg_meta WHERE value = 'pending' AND key LIKE 'edge_indexes:%'"
    ).fetchall()
    return {r[0].removeprefix("edge_indexes:") for r in rows}


def drop_edge_indexes(conn: sqlite3.Connection) -> None:
    conn.execute("DROP INDEX IF EXISTS idx_edges_subject")
    conn.execute("DROP INDEX IF EXISTS idx_edges_object")
    conn.execute("DROP INDEX IF EXISTS idx_edges_predicate")
    conn.commit()


def rebuild_edge_indexes(conn: sqlite3.Connection) -> None:
    print("[sqlite] rebuilding edge indexes …", flush=True)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_edges_subject   ON kg_edges(subject_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_edges_object    ON kg_edges(object_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_edges_predicate ON kg_edges(predicate)")
    conn.commit()
    print("[sqlite] indexes ready", flush=True)


def upsert_raw_batch(
    conn: sqlite3.Connection,
    node_rows: list[tuple],
    edge_rows: list[tuple],
    ignore_nodes: bool = False,
) -> None:
    """Insert pre-formatted tuples directly — no dataclass overhead.

    ignore_nodes=True uses INSERT OR IGNORE for nodes (skip the ON CONFLICT UPDATE
    overhead when node fields are immutable, e.g. STRING proteins).
    """
    node_sql = _INSERT_NODE_IGNORE if ignore_nodes else _UPSERT_NODE
    conn.executemany(node_sql, node_rows)
    conn.executemany(_INSERT_EDGE, edge_rows)


def upsert_batch(
    conn: sqlite3.Connection,
    nodes: list[CanonicalNode],
    edges: list[CanonicalEdge],
    source_dataset: str = "merged",
) -> None:
    conn.executemany(_UPSERT_NODE, [(*n.to_row(), source_dataset) for n in nodes])
    conn.executemany(_INSERT_EDGE,  [(*e.to_row(), source_dataset) for e in edges])


def write_sqlite(
    path: Path,
    nodes: list[CanonicalNode],
    edges: list[CanonicalEdge],
    source_dataset: str = "merged",
) -> None:
    """Compatibility wrapper: write a pre-loaded list all at once."""
    conn = open_incremental(path)
    try:
        upsert_batch(conn, nodes, edges, source_dataset)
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
