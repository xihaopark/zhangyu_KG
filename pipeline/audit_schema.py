#!/usr/bin/env python3
"""Audit adapter sample outputs against the local canonical schema.

This script is intentionally read-only: it loads small sample slices through
the adapters, summarizes their node/edge shapes, and reports predicates or ID
prefixes that are not registered in pipeline/schema/*.yaml.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Callable, Generator

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import yaml

from pipeline.adapters.biogrid import load_biogrid
from pipeline.adapters.ctd import load_ctd
from pipeline.adapters.disbiome import load_disbiome
from pipeline.adapters.hmdad import load_hmdad
from pipeline.adapters.hmdb import load_hmdb
from pipeline.adapters.string_ import load_string
from pipeline.adapters.wikipathways import load_wikipathways
from pipeline.schema.canonical import CanonicalEdge, CanonicalNode

Loader = Callable[[Path, dict], Generator[tuple[list[CanonicalNode], list[CanonicalEdge]], None, None]]

SAMPLES: dict[str, tuple[Loader, Path, dict]] = {
    "biogrid": (
        load_biogrid,
        ROOT / "slices_actual/BIOGRID-ALL-5.0.255.tab3.zip/BIOGRID-ALL-5.0.255.tab3.txt.first_10_records.json",
        {},
    ),
    "wikipathways": (
        load_wikipathways,
        ROOT / "slices_actual/wikipathways/wikipathways.first_10_pathway_records.json",
        {"species_to_tax_id": {"Anopheles gambiae": "7165"}},
    ),
    "string": (
        load_string,
        ROOT / "slices_actual/STRING_protein.links.detailed.v12.0.txt.gz/STRING_protein.links.detailed.v12.0.txt.first_10_records.json",
        {},
    ),
    "hmdad": (
        load_hmdad,
        ROOT / "slices_actual/HMDAD_data_download.txt/HMDAD_data_download.txt.first_10_records.json",
        {},
    ),
    "disbiome": (
        load_disbiome,
        ROOT / "slices_actual/disbiome_experiment.txt/disbiome_experiment.txt.first_10_objects.json",
        {},
    ),
    "hmdb": (
        load_hmdb,
        ROOT / "slices_actual/hmdb_metabolites.zip/hmdb_metabolites.xml.first_10_objects.xml",
        {},
    ),
    "ctd": (
        load_ctd,
        ROOT / "slices_actual/CTD_chem_gene_ixns_structured.xml.gz/CTD_chem_gene_ixns_structured.xml.first_10_objects.xml",
        {},
    ),
}


def _schema_values(path: Path, key: str) -> set[str]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    values = data.get(key) or {}
    if key == "prefixes":
        return {str(value) for value in values.values()}
    return set(values)


def _collect(loader: Loader, path: Path, cfg: dict) -> tuple[list[CanonicalNode], list[CanonicalEdge]]:
    nodes: dict[str, CanonicalNode] = {}
    edges: list[CanonicalEdge] = []
    for node_batch, edge_batch in loader(path, cfg):
        for node in node_batch:
            nodes.setdefault(node.id, node)
        edges.extend(edge_batch)
    return list(nodes.values()), edges


def _prefix(node_id: str) -> str:
    return node_id.split(":", 1)[0] if ":" in node_id else ""


def _edge_has_provenance(edge: CanonicalEdge) -> bool:
    return all(ev.dataset and ev.source_record_id for ev in edge.evidence)


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit sample adapter outputs against schema YAML")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if schema/provenance issues are found")
    args = parser.parse_args()

    predicates = _schema_values(ROOT / "pipeline/schema/predicates.yaml", "predicates")
    prefixes = _schema_values(ROOT / "pipeline/schema/id_prefixes.yaml", "prefixes")

    problems: list[str] = []
    report: dict[str, object] = {}
    for source, (loader, path, cfg) in SAMPLES.items():
        nodes, edges = _collect(loader, path, cfg)
        source_prefixes = Counter(_prefix(node.id) for node in nodes)
        source_predicates = Counter(edge.predicate for edge in edges)
        missing_prefixes = sorted(prefix for prefix in source_prefixes if prefix not in prefixes)
        missing_predicates = sorted(predicate for predicate in source_predicates if predicate not in predicates)
        edges_missing_provenance = sum(1 for edge in edges if not _edge_has_provenance(edge))

        if missing_prefixes:
            problems.append(f"{source}: unregistered prefixes {missing_prefixes}")
        if missing_predicates:
            problems.append(f"{source}: unregistered predicates {missing_predicates}")
        if edges_missing_provenance:
            problems.append(f"{source}: {edges_missing_provenance} edges missing evidence provenance")

        report[source] = {
            "nodes": len(nodes),
            "edges": len(edges),
            "node_types": dict(Counter(node.entity_type for node in nodes)),
            "prefixes": dict(source_prefixes),
            "predicates": dict(source_predicates),
            "node_name_nulls": sum(1 for node in nodes if node.name is None),
            "edge_tax_nulls": sum(1 for edge in edges if edge.tax_id is None),
            "edges_missing_provenance": edges_missing_provenance,
            "missing_prefixes": missing_prefixes,
            "missing_predicates": missing_predicates,
        }

    print(json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True))
    if problems:
        print("\nSchema audit issues:", file=sys.stderr)
        for problem in problems:
            print(f"- {problem}", file=sys.stderr)
        if args.strict:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
