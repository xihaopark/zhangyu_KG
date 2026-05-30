from __future__ import annotations

import csv
import gzip
import json
from pathlib import Path
from typing import Generator

from pipeline.schema.canonical import CanonicalEdge, CanonicalNode, Evidence, SourceRef
from pipeline.normalize.ids import ncbi_gene_id, parse_biogrid_pmid, pubmed_id, stable_edge_id

BATCH_SIZE = 10_000


def _ordered_pair(left: str, right: str) -> tuple[str, str]:
    return (left, right) if left <= right else (right, left)


def _matches_target_gene(row: dict, target_genes: set[str] | None) -> bool:
    if target_genes is None:
        return True

    candidates = {
        str(row.get("Entrez Gene Interactor A", "")).strip().lower(),
        str(row.get("Entrez Gene Interactor B", "")).strip().lower(),
        str(row.get("Official Symbol Interactor A", "")).strip().lower(),
        str(row.get("Official Symbol Interactor B", "")).strip().lower(),
    }
    candidates.discard("")
    candidates.discard("-")
    return bool(candidates & target_genes)


def _row_to_records(
    row: dict, target_genes: set[str] | None = None
) -> tuple[list[CanonicalNode], list[CanonicalEdge]]:
    if not _matches_target_gene(row, target_genes):
        return [], []

    gid_a = str(row.get("Entrez Gene Interactor A", "")).strip()
    gid_b = str(row.get("Entrez Gene Interactor B", "")).strip()
    if not gid_a or not gid_b or gid_a == "-" or gid_b == "-":
        return [], []

    tax_a = str(row.get("Organism ID Interactor A", "")).strip() or None
    tax_b = str(row.get("Organism ID Interactor B", "")).strip() or None
    sym_a = row.get("Official Symbol Interactor A") or None
    sym_b = row.get("Official Symbol Interactor B") or None
    iid   = str(row.get("BioGRID Interaction ID", "")).strip()

    id_a = ncbi_gene_id(gid_a)
    id_b = ncbi_gene_id(gid_b)

    nodes = [
        CanonicalNode(
            id=id_a, entity_type="gene", tax_id=tax_a,
            name=sym_a if sym_a and sym_a != "-" else None,
            labels=["Gene", "KGNode"],
            source_refs=[SourceRef("biogrid", iid)],
            properties={"entrez_gene_id": gid_a},
        ),
        CanonicalNode(
            id=id_b, entity_type="gene", tax_id=tax_b,
            name=sym_b if sym_b and sym_b != "-" else None,
            labels=["Gene", "KGNode"],
            source_refs=[SourceRef("biogrid", iid)],
            properties={"entrez_gene_id": gid_b},
        ),
    ]

    pmid = parse_biogrid_pmid(row.get("Publication Source", "") or "")
    ev   = Evidence(
        dataset="biogrid", source_record_id=iid, pmid=pmid,
        extra={
            "experimental_system":      row.get("Experimental System"),
            "experimental_system_type": row.get("Experimental System Type"),
        },
    )
    tax_edge = tax_a if tax_a == tax_b else None
    edge_subject, edge_object = _ordered_pair(id_a, id_b)
    edges = [
        CanonicalEdge(
            id=stable_edge_id(["interacts_with", edge_subject, edge_object, iid, "biogrid"]),
            subject_id=edge_subject, predicate="interacts_with", object_id=edge_object,
            tax_id=tax_edge, evidence=[ev],
            properties={"biogrid_interaction_id": iid},
        )
    ]

    if pmid:
        pid = pubmed_id(pmid)
        nodes.append(CanonicalNode(
            id=pid, entity_type="publication", tax_id=None,
            name=f"PMID:{pmid}", labels=["Publication", "KGNode"],
            source_refs=[SourceRef("biogrid", iid)],
            properties={"pmid": pmid},
        ))
        edges += [
            CanonicalEdge(
                id=stable_edge_id(["literature_reference", id_a, pid, iid]),
                subject_id=id_a, predicate="literature_reference", object_id=pid,
                tax_id=None, evidence=[ev],
            ),
            CanonicalEdge(
                id=stable_edge_id(["literature_reference", id_b, pid, iid]),
                subject_id=id_b, predicate="literature_reference", object_id=pid,
                tax_id=None, evidence=[ev],
            ),
        ]

    return nodes, edges


def _stream_tab3(
    path: Path,
    target_genes: set[str] | None = None,
) -> Generator[tuple[list[CanonicalNode], list[CanonicalEdge]], None, None]:
    opener = gzip.open(path, "rt", encoding="utf-8") if path.suffix == ".gz" else path.open(encoding="utf-8")
    with opener as f:
        raw_header = f.readline().lstrip("#").rstrip("\n").split("\t")
        reader = csv.DictReader(f, fieldnames=raw_header, delimiter="\t")

        batch_nodes: list[CanonicalNode] = []
        batch_edges: list[CanonicalEdge] = []
        seen_ids: set[str] = set()

        for row in reader:
            nodes, edges = _row_to_records(row, target_genes)
            for n in nodes:
                if n.id not in seen_ids:
                    seen_ids.add(n.id)
                    batch_nodes.append(n)
            batch_edges.extend(edges)

            if len(batch_edges) >= BATCH_SIZE:
                yield batch_nodes, batch_edges
                batch_nodes, batch_edges = [], []
                seen_ids.clear()

        if batch_nodes or batch_edges:
            yield batch_nodes, batch_edges


def load_biogrid(
    path: Path, cfg: dict
) -> Generator[tuple[list[CanonicalNode], list[CanonicalEdge]], None, None]:
    fmt = cfg.get("format", "json_array")
    target_genes: set[str] | None = cfg.get("_target_genes")
    if target_genes is not None:
        print(f"[biogrid] gene filter: {len(target_genes):,} targets", flush=True)
    if fmt == "json_array":
        data = json.loads(path.read_text(encoding="utf-8"))
        nodes: dict[str, CanonicalNode] = {}
        edges: list[CanonicalEdge] = []
        for row in data:
            ns, es = _row_to_records(row, target_genes)
            for n in ns:
                if n.id not in nodes:
                    nodes[n.id] = n
            edges.extend(es)
        yield list(nodes.values()), edges
    else:
        yield from _stream_tab3(path, target_genes)
