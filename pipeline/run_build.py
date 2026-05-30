#!/usr/bin/env python3
"""Build KG from configured sources: SQLite (always) + optional Neo4j."""

from __future__ import annotations

import argparse
import queue as _queue
import sys
import threading as _threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Redirect all temp I/O to the output drive so nothing spills onto C:.
import os, tempfile
_TEMP = ROOT / "output" / "_tmp"
_TEMP.mkdir(parents=True, exist_ok=True)
os.environ["TEMP"] = os.environ["TMP"] = os.environ["TMPDIR"] = str(_TEMP)
tempfile.tempdir = str(_TEMP)

import yaml

# Prevent Windows from sleeping while the pipeline runs.
# SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED)
# is reset automatically when the process exits.
if sys.platform == "win32":
    import ctypes
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001 | 0x00000040)
    print("[sys] sleep prevention enabled (SetThreadExecutionState)", flush=True)

from pipeline.adapters import biogrid, ctd, disbiome, hmdad, hmdb, string_, wikipathways
from pipeline.materialize.neo4j_backend import neo4j_config_from_env, write_neo4j
from pipeline.materialize.sqlite_backend import (
    COMMIT_EVERY,
    COMMIT_EVERY_LARGE,
    clear_edge_indexes_pending,
    drop_edge_indexes,
    get_done_sources,
    get_pending_edge_indexes,
    mark_source_done,
    mark_edge_indexes_pending,
    open_incremental,
    rebuild_edge_indexes,
    stats,
    upsert_batch,
    upsert_raw_batch,
)

LOADERS = {
    "biogrid":      biogrid.load_biogrid,
    "wikipathways": wikipathways.load_wikipathways,
    "string":       string_.load_string,
    "hmdad":        hmdad.load_hmdad,
    "disbiome":     disbiome.load_disbiome,
    "hmdb":         hmdb.load_hmdb,
    "ctd":          ctd.load_ctd,
}


def _stream_to_db_threaded(
    gen,
    conn,
    commit_threshold: int,
    ignore_nodes: bool = False,
    progress_source: str = "",
) -> tuple[int, int]:
    """Consume a batch generator on the calling thread while a background
    thread concurrently writes each batch to SQLite.

    gzip decompression and SQLite C extensions both release the GIL, so the
    reader and writer genuinely run in parallel: the writer inserts the
    previous batch while the reader decompresses the next block.

    Returns (total_nodes, total_edges).
    """
    # Bounded queue: limits peak memory and provides backpressure so the
    # reader doesn't race too far ahead of the writer.
    q: _queue.Queue = _queue.Queue(maxsize=8)
    total = [0, 0]   # [nodes, edges] — written only by writer thread
    exc_holder: list = [None]
    t0 = time.monotonic()

    def _writer() -> None:
        pending = 0
        last_report = time.monotonic()
        try:
            while True:
                item = q.get()
                if item is None:          # sentinel → flush and exit
                    conn.commit()
                    return
                nb, eb = item
                upsert_raw_batch(conn, nb, eb, ignore_nodes=ignore_nodes)
                total[0] += len(nb)
                total[1] += len(eb)
                pending   += len(nb) + len(eb)
                if pending >= commit_threshold:
                    conn.commit()
                    pending = 0

                now = time.monotonic()
                if now - last_report >= 300:   # progress every 5 minutes
                    elapsed_h = (now - t0) / 3600
                    rate = total[1] / (now - t0) if now > t0 else 0
                    label = f"[{progress_source}] " if progress_source else ""
                    print(
                        f"  {label}{total[1]:,} edges  "
                        f"{elapsed_h:.1f}h elapsed  "
                        f"{rate:,.0f} edges/sec",
                        flush=True,
                    )
                    last_report = now
        except Exception as exc:
            exc_holder[0] = exc

    t = _threading.Thread(target=_writer, daemon=True)
    t.start()
    try:
        for batch in gen:
            q.put(batch)
    finally:
        q.put(None)   # always send sentinel even if generator raised
        t.join()

    if exc_holder[0] is not None:
        raise exc_holder[0]

    elapsed = time.monotonic() - t0
    rate = total[1] / elapsed if elapsed > 0 else 0
    print(
        f"  [{progress_source}] done: {total[1]:,} edges in "
        f"{elapsed/3600:.2f}h  ({rate:,.0f} edges/sec)",
        flush=True,
    )
    return total[0], total[1]


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Build KG from slices or full data (see config/sources.yaml)"
    )
    ap.add_argument(
        "--config",
        type=Path,
        default=ROOT / "pipeline" / "config" / "sources.yaml",
    )
    ap.add_argument("--sqlite", type=Path, default=None)
    ap.add_argument(
        "--resume",
        action="store_true",
        help="Continue an interrupted run: keep existing data, skip completed sources, "
             "re-run any source not yet marked done (INSERT OR IGNORE handles dedup).",
    )
    ap.add_argument("--neo4j", action="store_true")
    ap.add_argument("--neo4j-uri", default=None)
    ap.add_argument("--neo4j-user", default=None)
    ap.add_argument("--neo4j-password", default=None)
    args = ap.parse_args()

    cfg = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    sqlite_path = args.sqlite or (
        ROOT / cfg.get("sqlite", {}).get("default_path", "output/kg_staging.db")
    )

    conn = open_incremental(sqlite_path, temp_dir=_TEMP, resume=args.resume)
    try:
        done = get_done_sources(conn) if args.resume else set()
        pending_edge_indexes = get_pending_edge_indexes(conn) if args.resume else set()
        if done:
            print(f"[resume] already complete: {', '.join(sorted(done))}", flush=True)
        if pending_edge_indexes:
            print(
                f"[resume] edge indexes pending: {', '.join(sorted(pending_edge_indexes))}",
                flush=True,
            )

        pending = 0
        for name, scfg in cfg.get("sources", {}).items():
            if not scfg.get("enabled", True):
                continue
            if name in done:
                print(f"[skip/done] {name}", flush=True)
                continue
            rel = scfg.get("path")
            if not rel:
                continue
            path = Path(rel) if Path(rel).is_absolute() else ROOT / rel
            if not path.exists():
                print(f"[skip] {name}: missing {path}", file=sys.stderr, flush=True)
                continue
            loader = LOADERS.get(name)
            if not loader:
                print(f"[skip] {name}: no loader", file=sys.stderr, flush=True)
                continue

            total_n = total_e = 0
            use_raw = (name == "string" and scfg.get("format", "json_array") != "json_array")
            commit_threshold = COMMIT_EVERY_LARGE if use_raw else COMMIT_EVERY

            if use_raw and name in pending_edge_indexes:
                rebuild_edge_indexes(conn)
                clear_edge_indexes_pending(conn, name)
                mark_source_done(conn, name)
                print(f"[ok] {name}: edge indexes rebuilt", flush=True)
                continue

            if use_raw:
                # STRING fast path: threaded reader+writer so gzip decompression
                # and SQLite inserts overlap on separate cores.
                drop_edge_indexes(conn)
                gen = string_.load_string_raw(path, scfg)
                total_n, total_e = _stream_to_db_threaded(
                    gen, conn, commit_threshold,
                    ignore_nodes=True, progress_source=name,
                )
                pending = 0
                mark_edge_indexes_pending(conn, name)
                rebuild_edge_indexes(conn)
                clear_edge_indexes_pending(conn, name)
            else:
                gen = loader(path, scfg)
                for nodes_batch, edges_batch in gen:
                    upsert_batch(conn, nodes_batch, edges_batch)
                    total_n  += len(nodes_batch)
                    total_e  += len(edges_batch)
                    pending  += len(nodes_batch) + len(edges_batch)
                    if pending >= commit_threshold:
                        conn.commit()
                        pending = 0
                conn.commit()
                pending = 0

            mark_source_done(conn, name)
            print(f"[ok] {name}: {total_n} nodes, {total_e} edges", flush=True)

    finally:
        conn.commit()
        conn.close()

    n, e = stats(sqlite_path)
    print(f"[sqlite] {sqlite_path}  nodes={n} edges={e}")

    if args.neo4j:
        neo = cfg.get("neo4j", {})
        uri      = args.neo4j_uri      or neo.get("uri")
        user     = args.neo4j_user     or neo.get("user")
        password = args.neo4j_password or neo.get("password")
        uri, user, password = neo4j_config_from_env(uri, user, password)
        import sqlite3
        neo_conn = sqlite3.connect(sqlite_path)
        try:
            nodes_rows = neo_conn.execute("SELECT * FROM kg_nodes").fetchall()
            edges_rows = neo_conn.execute("SELECT * FROM kg_edges").fetchall()
        finally:
            neo_conn.close()
        write_neo4j(uri, user, password, nodes_rows, edges_rows)
        print(f"[neo4j] loaded into {uri}")


if __name__ == "__main__":
    main()
