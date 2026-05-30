#!/usr/bin/env python3
"""Row-level recovery from corrupted SQLite DB via rowid-based batching.

Reads source DB in rowid-order batches, skips any corrupted batch ranges,
and writes a clean destination DB. Secondary indexes are built at the end
(much faster than maintaining them per-insert on 1.76B rows).
"""

from __future__ import annotations

import sqlite3
import sys
import time
from pathlib import Path

SRC = "h:/zhangyu_KG/output/kg_staging_full.db"
DST = "i:/kg_staging_recovered.db"
BATCH = 500_000       # rows per SELECT batch
COMMIT_EVERY = 5_000_000  # commit frequency (rows)

_TABLES = """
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

_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_edges_subject   ON kg_edges(subject_id);
CREATE INDEX IF NOT EXISTS idx_edges_object    ON kg_edges(object_id);
CREATE INDEX IF NOT EXISTS idx_edges_predicate ON kg_edges(predicate);
"""


def open_src() -> sqlite3.Connection:
    conn = sqlite3.connect(SRC)
    conn.execute("PRAGMA mmap_size=4294967296")
    conn.execute("PRAGMA cache_size=-262144")
    conn.execute("PRAGMA temp_store=2")
    return conn


def open_dst() -> sqlite3.Connection:
    conn = sqlite3.connect(DST, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-524288")   # 512 MB
    conn.execute("PRAGMA mmap_size=4294967296")
    conn.execute("PRAGMA temp_store=2")
    conn.execute("PRAGMA page_size=4096")
    return conn


def copy_table(
    src: sqlite3.Connection,
    dst: sqlite3.Connection,
    table: str,
    columns: list[str],
    max_rowid: int,
) -> int:
    col_list = "rowid, " + ", ".join(columns)
    placeholders = ", ".join(["?"] * len(columns))
    insert_sql = (
        f"INSERT OR IGNORE INTO {table} ({', '.join(columns)}) VALUES ({placeholders})"
    )

    total = 0
    errors = 0
    last_rowid = 0
    t0 = time.monotonic()
    pending = 0

    print(f"\nCopying {table} (max rowid {max_rowid:,})…", flush=True)

    while last_rowid < max_rowid:
        try:
            rows = src.execute(
                f"SELECT {col_list} FROM {table} WHERE rowid > ? ORDER BY rowid LIMIT ?",
                (last_rowid, BATCH),
            ).fetchall()
        except sqlite3.DatabaseError as exc:
            errors += 1
            print(
                f"  READ ERROR at rowid {last_rowid}: {exc} — skipping {BATCH:,} rows",
                flush=True,
            )
            last_rowid += BATCH
            continue

        if not rows:
            break

        last_rowid = rows[-1][0]
        data = [r[1:] for r in rows]  # strip rowid prefix

        try:
            dst.executemany(insert_sql, data)
            total += len(rows)
            pending += len(rows)
        except sqlite3.DatabaseError as exc:
            errors += 1
            print(f"  INSERT ERROR at rowid {last_rowid}: {exc}", flush=True)
            continue

        if pending >= COMMIT_EVERY:
            dst.commit()
            pending = 0
            elapsed = time.monotonic() - t0
            rate = total / elapsed if elapsed > 0 else 0
            pct = last_rowid / max_rowid * 100
            print(
                f"  {total:,} rows  rowid={last_rowid:,} ({pct:.1f}%)"
                f"  {elapsed / 3600:.2f}h  {rate:,.0f} rows/sec",
                flush=True,
            )

    dst.commit()
    elapsed = time.monotonic() - t0
    rate = total / elapsed if elapsed > 0 else 0
    print(
        f"Done {table}: {total:,} rows  {elapsed / 3600:.2f}h"
        f"  {rate:,.0f} rows/sec  {errors} read-errors",
        flush=True,
    )
    return total


def main() -> None:
    print(f"Source: {SRC}", flush=True)
    print(f"Dest:   {DST}", flush=True)

    src = open_src()
    dst = open_dst()

    # Create tables without secondary indexes (add at end for speed)
    dst.executescript(_TABLES)
    dst.commit()

    # Copy kg_meta (tiny — copy all rows, string marker already absent)
    print("\nCopying kg_meta…", flush=True)
    try:
        meta_rows = src.execute("SELECT key, value FROM kg_meta").fetchall()
        dst.executemany(
            "INSERT OR IGNORE INTO kg_meta (key, value) VALUES (?,?)", meta_rows
        )
        dst.commit()
        print(f"  {len(meta_rows)} rows: {meta_rows}", flush=True)
    except sqlite3.DatabaseError as exc:
        print(f"  kg_meta failed: {exc}", flush=True)

    # Get max rowids
    max_nodes = src.execute("SELECT max(rowid) FROM kg_nodes").fetchone()[0] or 0
    max_edges = src.execute("SELECT max(rowid) FROM kg_edges").fetchone()[0] or 0
    print(f"\nMax rowids: nodes={max_nodes:,}  edges={max_edges:,}", flush=True)

    t_total = time.monotonic()

    n_nodes = copy_table(
        src, dst, "kg_nodes",
        ["id", "entity_type", "tax_id", "name",
         "labels_json", "source_refs_json", "properties_json", "source_dataset"],
        max_nodes,
    )

    n_edges = copy_table(
        src, dst, "kg_edges",
        ["id", "subject_id", "predicate", "object_id", "tax_id",
         "negated", "confidence", "evidence_json", "properties_json", "source_dataset"],
        max_edges,
    )

    # Build secondary indexes after all data is in
    print("\nBuilding secondary indexes (idx_edges_subject/object/predicate)…", flush=True)
    t_idx = time.monotonic()
    dst.executescript(_INDEXES)
    dst.commit()
    print(f"Indexes built in {(time.monotonic() - t_idx) / 3600:.2f}h", flush=True)

    src.close()
    dst.close()

    elapsed = time.monotonic() - t_total
    print(
        f"\nRecovery complete: {n_nodes:,} nodes  {n_edges:,} edges"
        f"  total {elapsed / 3600:.2f}h",
        flush=True,
    )


if __name__ == "__main__":
    main()
