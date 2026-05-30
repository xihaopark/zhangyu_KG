#!/usr/bin/env python3
"""Build a filtered KG from gene, metabolite, and microbe targets in a CSV.

Differences from run_build.py:
  - Reads gene, metabolite, and microbe names from the pathogenic CSV
  - Loads STRING protein.info cache to map protein IDs → gene names
  - STRING: only edges where ≥1 protein is a CSV gene AND combined_score ≥ 400
  - BioGRID: only rows where ≥1 interactor matches a CSV gene (input ≥ 1 GiB by default)
  - HMDB/CTD: only records matching CSV metabolites (input ≥ 1 GiB by default)
  - STRING: always gene- and score-filtered (large links file)
  - Sources whose input file/dir is below --min-filter-input-gib load in full (no CSV filter)
  - STRING nodes are populated with actual gene names (name column is no longer NULL)
  - Small microbe sources (HMDAD, Disbiome) run unfiltered by default; pass
    --filter-microbes to restrict them to CSV microbes (also obeys size gate unless --always-csv-filter)
  - Always builds fresh (no --resume); output is a new small DB
"""

from __future__ import annotations

import argparse
import csv
import gzip
import os
import queue as _queue
import sys
import tempfile
import threading as _threading
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import yaml

if sys.platform == "win32":
    import ctypes
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001 | 0x00000040)
    print("[sys] sleep prevention enabled", flush=True)

from pipeline.adapters import biogrid, ctd, disbiome, hmdad, hmdb, string_, wikipathways
from pipeline.materialize.sqlite_backend import (
    COMMIT_EVERY,
    COMMIT_EVERY_LARGE,
    drop_edge_indexes,
    mark_edge_indexes_pending,
    clear_edge_indexes_pending,
    mark_source_done,
    open_incremental,
    rebuild_edge_indexes,
    upsert_batch,
    upsert_raw_batch,
)

DEFAULT_TEMP = Path(os.environ.get(
    "KG_TMPDIR",
    "/media/james/data/zhangyu_KG_output/tmp",
))

# CSV-based filtering applies only when the source input is at least this large (except STRING).
_ONE_GIB = 1024 ** 3

SOURCE_FILTER_FIELDS = {
    "biogrid": "gene",
    "ctd": "metabolite",
    "hmdb": "metabolite",
    "string": "gene",
}


def configure_temp_dir(temp_dir: Path) -> Path:
    temp_dir.mkdir(parents=True, exist_ok=True)
    os.environ["TEMP"] = os.environ["TMP"] = os.environ["TMPDIR"] = str(temp_dir)
    tempfile.tempdir = str(temp_dir)
    return temp_dir


LOADERS = {
    "biogrid":      biogrid.load_biogrid,
    "ctd":          ctd.load_ctd,
    "wikipathways": wikipathways.load_wikipathways,
    "hmdb":         hmdb.load_hmdb,
    "string":       string_.load_string,
    "hmdad":        hmdad.load_hmdad,
    "disbiome":     disbiome.load_disbiome,
}

# ── CSV entity + protein loading ──────────────────────────────────────────────


@dataclass
class CsvEntities:
    genes: set[str]
    metabolites: set[str]
    microbes: set[str]


def _split_entity_field(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in value.split(";") if part.strip()]


def source_input_bytes(path: Path) -> int:
    """On-disk size of a source path: file size, or sum of file sizes under a directory."""
    if path.is_file():
        return path.stat().st_size
    if path.is_dir():
        total = 0
        for child in path.rglob("*"):
            if child.is_file():
                total += child.stat().st_size
        return total
    return 0


def load_csv_entities(csv_path: Path) -> CsvEntities:
    """Return lowercase entity targets from the pathogenic CSV."""
    entities = CsvEntities(genes=set(), metabolites=set(), microbes=set())
    with open(csv_path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            for gene in _split_entity_field(row.get("gene")):
                entities.genes.add(gene.lower())
            for metabolite in _split_entity_field(row.get("metabolite")):
                entities.metabolites.add(metabolite.lower())
            for microbe in _split_entity_field(row.get("microbe")):
                entities.microbes.add(microbe.lower())
    return entities


def _filtered_source_config(
    name: str,
    scfg: dict,
    path: Path,
    entities: CsvEntities,
    target_protein_ids: set[str],
    protein_to_name: dict[str, str],
    min_score: int,
    filter_microbes: bool,
    min_filter_bytes: int,
    always_csv_filter: bool,
) -> dict:
    """Inject transient filters without mutating the parsed YAML config."""
    cfg = dict(scfg)
    nbytes = source_input_bytes(path)
    apply_csv = always_csv_filter or name == "string" or nbytes >= min_filter_bytes

    if nbytes > 0 and name != "string" and not apply_csv:
        print(
            f"[size-filter] {name}: input {nbytes / _ONE_GIB:.2f} GiB "
            f"< {min_filter_bytes / _ONE_GIB:.2f} GiB → load unfiltered",
            flush=True,
        )

    filter_field = SOURCE_FILTER_FIELDS.get(name)

    if apply_csv:
        if filter_field == "gene":
            cfg["_target_genes"] = entities.genes
        elif filter_field == "metabolite":
            cfg["_target_metabolites"] = entities.metabolites

    if apply_csv and name in {"hmdad", "disbiome"} and (filter_microbes or cfg.get("filter_microbes")):
        cfg["_target_microbes"] = entities.microbes
    if name == "string":
        cfg["min_score"] = min_score
        cfg["_target_protein_ids"] = target_protein_ids
        cfg["_protein_to_name"] = protein_to_name

    return cfg


def load_target_proteins(
    cache_dir: Path, csv_genes: set[str]
) -> tuple[set[str], dict[str, str]]:
    """Walk the STRING protein.info cache and return:
      target_protein_ids  – raw STRING IDs (e.g. "511145.b0001") whose
                            preferred_name is in csv_genes
      protein_to_name     – raw STRING ID → preferred_name (for all cached proteins)

    The cache is produced by estimate_string_coverage.py; download it first if
    the directory is empty.
    """
    if not cache_dir.exists() or not any(cache_dir.iterdir()):
        raise FileNotFoundError(
            f"Protein info cache not found or empty: {cache_dir}\n"
            "Run pipeline/estimate_string_coverage.py first to populate it."
        )

    target_ids:     set[str]       = set()
    protein_to_name: dict[str, str] = {}
    n_files = 0

    for gz_file in cache_dir.glob("*.protein.info.v12.0.txt.gz"):
        n_files += 1
        try:
            with gzip.open(gz_file, "rt", encoding="utf-8") as f:
                next(f)   # skip header
                for line in f:
                    parts = line.rstrip("\n").split("\t")
                    if len(parts) < 2:
                        continue
                    pid   = parts[0]          # e.g. "511145.b0001"
                    name  = parts[1].lower()  # preferred_name
                    protein_to_name[pid] = name
                    if name in csv_genes:
                        target_ids.add(pid)
        except Exception:
            pass   # skip corrupt cache files

    print(
        f"[gene-filter] {n_files} organisms  "
        f"{len(protein_to_name):,} total proteins  "
        f"{len(target_ids):,} match CSV genes",
        flush=True,
    )
    return target_ids, protein_to_name


# ── Threaded writer (same as run_build.py) ────────────────────────────────────

def _stream_to_db_threaded(
    gen, conn, commit_threshold, ignore_nodes=False, progress_source=""
) -> tuple[int, int]:
    q: _queue.Queue = _queue.Queue(maxsize=8)
    total = [0, 0]
    exc_holder: list = [None]
    t0 = time.monotonic()

    def _writer() -> None:
        pending = 0
        last_report = time.monotonic()
        try:
            while True:
                item = q.get()
                if item is None:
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
                if now - last_report >= 300:
                    elapsed_h = (now - t0) / 3600
                    rate = total[1] / (now - t0) if now > t0 else 0
                    label = f"[{progress_source}] " if progress_source else ""
                    print(
                        f"  {label}{total[1]:,} edges  "
                        f"{elapsed_h:.1f}h elapsed  {rate:,.0f} edges/sec",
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
        q.put(None)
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


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    ap = argparse.ArgumentParser(
        description="Build filtered KG (CSV genes/metabolites/microbes, STRING score ≥ 400)"
    )
    ap.add_argument("--config", type=Path,
                    default=ROOT / "pipeline" / "config" / "sources.yaml")
    ap.add_argument("--sqlite", type=Path,
                    default=Path(os.environ.get(
                        "KG_SQLITE",
                        "/media/james/data/zhangyu_KG_output/kg_filtered.db",
                    )))
    ap.add_argument("--tmp-dir", type=Path,
                    default=DEFAULT_TEMP,
                    help="Directory for SQLite/Python temp files")
    ap.add_argument("--csv", type=Path,
                    default=Path("G:/bio_data_collection/Extract_evi"
                                 "/final_cleaned_csv"
                                 "/Pathogenic_gse_1768469198_fixed_fixed.csv"))
    ap.add_argument("--info-cache", type=Path,
                    default=Path("H:/Bio data/Databases/_string_info_cache"))
    ap.add_argument("--min-score", type=int, default=400,
                    help="STRING combined_score threshold (default 400)")
    ap.add_argument("--filter-microbes", action="store_true",
                    help="Restrict HMDAD/Disbiome to CSV microbe names/taxids")
    ap.add_argument(
        "--min-filter-input-gib",
        type=float,
        default=1.0,
        help="Apply CSV-based filters only if source input (file or directory) is ≥ this many GiB; STRING is always filtered",
    )
    ap.add_argument(
        "--always-csv-filter",
        action="store_true",
        help="Apply CSV filters to every source regardless of input size",
    )
    args = ap.parse_args()
    temp_dir = configure_temp_dir(args.tmp_dir)

    # 1. Load entity targets from CSV
    print(f"[entity-filter] loading entities from {args.csv}", flush=True)
    entities = load_csv_entities(args.csv)
    print(
        f"[entity-filter] {len(entities.genes):,} genes  "
        f"{len(entities.metabolites):,} metabolites  "
        f"{len(entities.microbes):,} microbes",
        flush=True,
    )

    # 2. Build target protein ID sets from info cache
    print(f"[gene-filter] loading protein.info cache from {args.info_cache}", flush=True)
    target_protein_ids, protein_to_name = load_target_proteins(args.info_cache, entities.genes)

    # 3. Open fresh DB
    cfg = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    conn = open_incremental(args.sqlite, temp_dir=temp_dir, resume=False)

    min_filter_bytes = max(0, int(args.min_filter_input_gib * _ONE_GIB))

    try:
        for name, scfg in cfg.get("sources", {}).items():
            if not scfg.get("enabled", True):
                continue
            rel = scfg.get("path")
            if not rel:
                continue
            path = Path(rel) if Path(rel).is_absolute() else ROOT / rel
            if not path.exists():
                print(f"[skip] {name}: missing {path}", file=sys.stderr, flush=True)
                continue
            scfg = _filtered_source_config(
                name,
                scfg,
                path,
                entities,
                target_protein_ids,
                protein_to_name,
                args.min_score,
                args.filter_microbes,
                min_filter_bytes,
                args.always_csv_filter,
            )
            loader = LOADERS.get(name)
            if not loader:
                print(f"[skip] {name}: no loader", file=sys.stderr, flush=True)
                continue

            total_n = total_e = 0
            use_raw = (
                name == "string"
                and scfg.get("format", "json_array") != "json_array"
            )
            commit_threshold = COMMIT_EVERY_LARGE if use_raw else COMMIT_EVERY

            if use_raw:
                drop_edge_indexes(conn)
                gen = string_.load_string_raw(path, scfg)
                total_n, total_e = _stream_to_db_threaded(
                    gen, conn, commit_threshold,
                    ignore_nodes=True, progress_source=name,
                )
                mark_edge_indexes_pending(conn, name)
                rebuild_edge_indexes(conn)
                clear_edge_indexes_pending(conn, name)
            else:
                gen = loader(path, scfg)
                for nodes_batch, edges_batch in gen:
                    upsert_batch(conn, nodes_batch, edges_batch)
                    total_n += len(nodes_batch)
                    total_e += len(edges_batch)
                    if (total_n + total_e) % COMMIT_EVERY == 0:
                        conn.commit()
                conn.commit()

            mark_source_done(conn, name)
            print(f"[ok] {name}: {total_n} nodes, {total_e} edges", flush=True)

    finally:
        conn.commit()
        conn.close()

    from pipeline.materialize.sqlite_backend import stats
    n, e = stats(args.sqlite)
    print(f"\n[sqlite] {args.sqlite}")
    print(f"         nodes={n:,}  edges={e:,}")


if __name__ == "__main__":
    main()
