#!/usr/bin/env python3
"""Read-only readiness report for paper candidate KG grounding.

The script scans candidate node/edge CSVs already present under outputs/ and
estimates how much of the current paper-derived graph is immediately mappable
by the lightweight grounding rules. It does not write files or modify outputs.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.grounding import (
    STATUS_DOMAIN_RANGE_VIOLATION,
    STATUS_GROUNDED,
    STATUS_UNKNOWN_RELATION,
    STATUS_UNRESOLVED_ENTITY,
    ground_candidate_edge,
    ground_entity,
    ground_relation,
    load_entity_rules,
    load_relation_rules,
)

DEFAULT_EDGE_FILES = [
    ROOT / "outputs/kg_edges.csv",
    ROOT / "outputs/kg_edges_mar.csv",
    ROOT / "outputs/kg_edges_plant.csv",
]
DEFAULT_NODE_FILES = [
    ROOT / "outputs/kg_nodes.csv",
    ROOT / "outputs/kg_nodes_mar.csv",
    ROOT / "outputs/kg_nodes_plant.csv",
]


def _iter_csv(path: Path):
    with path.open(encoding="utf-8", newline="") as handle:
        yield from csv.DictReader(handle)


def _pct(count: int, total: int) -> float:
    return round(count / total * 100, 3) if total else 0.0


def _edge_report(edge_files: list[Path], limit: int | None) -> dict[str, Any]:
    entity_rules = load_entity_rules()
    relation_rules = load_relation_rules()
    relation_vocab: Counter[str] = Counter()
    status_counts: Counter[str] = Counter()
    relation_status_counts: Counter[str] = Counter()
    source_grounded = target_grounded = 0
    total = 0
    examples: dict[str, list[dict[str, str]]] = {
        STATUS_GROUNDED: [],
        STATUS_UNRESOLVED_ENTITY: [],
        STATUS_UNKNOWN_RELATION: [],
        STATUS_DOMAIN_RANGE_VIOLATION: [],
    }

    for path in edge_files:
        if not path.exists():
            continue
        for row in _iter_csv(path):
            if limit is not None and total >= limit:
                break
            total += 1
            relation = row.get("relation") or ""
            source = row.get("source") or ""
            target = row.get("target") or ""
            relation_vocab[relation] += 1

            relation_grounding = ground_relation(relation, relation_rules)
            relation_status_counts[relation_grounding.status] += 1
            source_entity = ground_entity(source, entity_rules)
            target_entity = ground_entity(target, entity_rules)
            source_grounded += int(source_entity.status == STATUS_GROUNDED)
            target_grounded += int(target_entity.status == STATUS_GROUNDED)

            edge = ground_candidate_edge(
                source,
                relation,
                target,
                evidence={
                    "document_id": row.get("document_id"),
                    "chunk_id": row.get("chunk_id"),
                    "evidence": row.get("evidence"),
                },
                entity_rules=entity_rules,
                relation_rules=relation_rules,
            )
            status_counts[edge.status] += 1
            if len(examples.setdefault(edge.status, [])) < 5:
                examples[edge.status].append(
                    {
                        "source": source,
                        "relation": relation,
                        "target": target,
                        "document_id": row.get("document_id") or "",
                    }
                )
        if limit is not None and total >= limit:
            break

    return {
        "candidate_edges_scanned": total,
        "unique_relation_phrases": len(relation_vocab),
        "top_relation_phrases": relation_vocab.most_common(25),
        "relation_mapping": dict(relation_status_counts),
        "edge_status": dict(status_counts),
        "source_entity_grounded_pct": _pct(source_grounded, total),
        "target_entity_grounded_pct": _pct(target_grounded, total),
        "fully_grounded_edge_pct": _pct(status_counts[STATUS_GROUNDED], total),
        "examples": examples,
    }


def _node_report(node_files: list[Path], limit: int | None) -> dict[str, Any]:
    entity_rules = load_entity_rules()
    type_counts: Counter[str] = Counter()
    status_counts: Counter[str] = Counter()
    total = 0

    for path in node_files:
        if not path.exists():
            continue
        for row in _iter_csv(path):
            if limit is not None and total >= limit:
                break
            total += 1
            type_counts[row.get("type") or ""] += 1
            status_counts[ground_entity(row.get("label") or "", entity_rules).status] += 1
        if limit is not None and total >= limit:
            break

    return {
        "candidate_nodes_scanned": total,
        "candidate_node_types": dict(type_counts.most_common(25)),
        "entity_grounding_status": dict(status_counts),
        "entity_grounded_pct": _pct(status_counts[STATUS_GROUNDED], total),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze candidate paper KG readiness for scaffold grounding")
    parser.add_argument("--edge-csv", type=Path, action="append", dest="edge_csvs")
    parser.add_argument("--node-csv", type=Path, action="append", dest="node_csvs")
    parser.add_argument("--limit", type=int, help="Optional maximum rows to scan from each candidate layer")
    args = parser.parse_args()

    edge_files = args.edge_csvs or DEFAULT_EDGE_FILES
    node_files = args.node_csvs or DEFAULT_NODE_FILES
    report = {
        "layer": "paper_candidate",
        "mode": "read_only_grounding_readiness",
        "edge_files": [str(path) for path in edge_files if path.exists()],
        "node_files": [str(path) for path in node_files if path.exists()],
        "nodes": _node_report(node_files, args.limit),
        "edges": _edge_report(edge_files, args.limit),
    }
    print(json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
