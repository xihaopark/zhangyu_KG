#!/usr/bin/env python3
"""Build KG from configured sources: SQLite (always) + optional Neo4j."""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import yaml

from pipeline.adapters import biogrid, disbiome, hmdad, string_, wikipathways
from pipeline.materialize.neo4j_backend import neo4j_config_from_env, write_neo4j
from pipeline.materialize.sqlite_backend import stats, write_sqlite
from pipeline.schema.canonical import CanonicalNode

LOADERS = {
    "biogrid": biogrid.load_biogrid,
    "wikipathways": wikipathways.load_wikipathways,
    "string": string_.load_string,
    "hmdad": hmdad.load_hmdad,
    "disbiome": disbiome.load_disbiome,
}


def merge_nodes(nodes_list: list[CanonicalNode]) -> list[CanonicalNode]:
    by_id: dict[str, CanonicalNode] = {}
    for n in nodes_list:
        if n.id not in by_id:
            by_id[n.id] = n
            continue
        o = by_id[n.id]
        o.source_refs.extend(n.source_refs)
        if not o.name and n.name:
            o.name = n.name
        if not o.tax_id and n.tax_id:
            o.tax_id = n.tax_id
        for k, v in n.properties.items():
            if k not in o.properties:
                o.properties[k] = v
    return list(by_id.values())


def dedupe_edges(edges: list) -> list:
    by_id = {e.id: e for e in edges}
    return list(by_id.values())


def main() -> None:
    ap = argparse.ArgumentParser(description="Build KG from slices or full data (see config/sources.yaml)")
    ap.add_argument(
        "--config",
        type=Path,
        default=ROOT / "pipeline" / "config" / "sources.yaml",
        help="Path to sources.yaml",
    )
    ap.add_argument(
        "--sqlite",
        type=Path,
        default=None,
        help="SQLite output path (default: config sqlite.default_path under repo root)",
    )
    ap.add_argument("--neo4j", action="store_true", help="Also write to Neo4j (bolt)")
    ap.add_argument("--neo4j-uri", default=None)
    ap.add_argument("--neo4j-user", default=None)
    ap.add_argument("--neo4j-password", default=None)
    args = ap.parse_args()

    cfg = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    sqlite_path = args.sqlite or (ROOT / cfg.get("sqlite", {}).get("default_path", "output/kg_staging.db"))

    all_nodes: list[CanonicalNode] = []
    all_edges = []
    counts = defaultdict(int)

    for name, scfg in cfg.get("sources", {}).items():
        if not scfg.get("enabled", True):
            continue
        rel = scfg.get("path")
        if not rel:
            continue
        path = ROOT / rel
        if not path.exists():
            print(f"[skip] {name}: missing file {path}", file=sys.stderr)
            continue
        loader = LOADERS.get(name)
        if not loader:
            print(f"[skip] {name}: no loader", file=sys.stderr)
            continue
        nodes, edges = loader(path, scfg)
        all_nodes.extend(nodes)
        all_edges.extend(edges)
        counts[name] = len(nodes) + len(edges)
        print(f"[ok] {name}: {len(nodes)} nodes, {len(edges)} edges")

    nodes_m = merge_nodes(all_nodes)
    edges_m = dedupe_edges(all_edges)

    write_sqlite(sqlite_path, nodes_m, edges_m, source_dataset="merged")
    n, e = stats(sqlite_path)
    print(f"[sqlite] {sqlite_path}  nodes={n} edges={e}")

    if args.neo4j:
        neo = cfg.get("neo4j", {})
        uri = args.neo4j_uri or neo.get("uri")
        user = args.neo4j_user or neo.get("user")
        password = args.neo4j_password or neo.get("password")
        uri, user, password = neo4j_config_from_env(uri, user, password)
        write_neo4j(uri, user, password, nodes_m, edges_m)
        print(f"[neo4j] loaded into {uri}")


if __name__ == "__main__":
    main()
