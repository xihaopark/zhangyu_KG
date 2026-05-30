#!/usr/bin/env python3
"""Sample paper candidate edges for manual grounding gold-set annotation.

The script is read-only with respect to project artifacts. It writes a CSV
template to stdout so the caller can redirect it to a review file when desired.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EDGE_FILES = [
    ROOT / "outputs/kg_edges.csv",
    ROOT / "outputs/kg_edges_mar.csv",
    ROOT / "outputs/kg_edges_plant.csv",
]

FIELDNAMES = [
    "source_file",
    "document_id",
    "chunk_id",
    "source",
    "relation",
    "target",
    "evidence",
    "source_mention_correct",
    "target_mention_correct",
    "source_canonical_id",
    "target_canonical_id",
    "relation_canonical_predicate",
    "relation_direction",
    "evidence_supports_relation",
    "review_notes",
]


def _iter_rows(paths: list[Path]):
    for path in paths:
        if not path.exists():
            continue
        with path.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                yield path.name, row


def sample_rows(paths: list[Path], limit: int) -> list[dict[str, str]]:
    by_relation: dict[str, list[tuple[str, dict[str, str]]]] = defaultdict(list)
    for source_file, row in _iter_rows(paths):
        relation = (row.get("relation") or "").strip()
        if relation:
            by_relation[relation].append((source_file, row))

    selected: list[dict[str, str]] = []
    for relation, rows in sorted(by_relation.items(), key=lambda item: (-len(item[1]), item[0].lower())):
        if len(selected) >= limit:
            break
        source_file, row = rows[0]
        selected.append(
            {
                "source_file": source_file,
                "document_id": row.get("document_id", ""),
                "chunk_id": row.get("chunk_id", ""),
                "source": row.get("source", ""),
                "relation": relation,
                "target": row.get("target", ""),
                "evidence": row.get("evidence", ""),
                "source_mention_correct": "",
                "target_mention_correct": "",
                "source_canonical_id": "",
                "target_canonical_id": "",
                "relation_canonical_predicate": "",
                "relation_direction": "",
                "evidence_supports_relation": "",
                "review_notes": "",
            }
        )
    return selected


def main() -> None:
    parser = argparse.ArgumentParser(description="Print a manual grounding gold-set CSV template")
    parser.add_argument("--edge-csv", type=Path, action="append", dest="edge_csvs")
    parser.add_argument("--limit", type=int, default=50)
    args = parser.parse_args()

    paths = args.edge_csvs or DEFAULT_EDGE_FILES
    writer = csv.DictWriter(sys.stdout, fieldnames=FIELDNAMES)
    writer.writeheader()
    writer.writerows(sample_rows(paths, args.limit))


if __name__ == "__main__":
    main()
