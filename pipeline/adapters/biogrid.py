from __future__ import annotations

import json
from pathlib import Path

from pipeline.schema.canonical import CanonicalEdge, CanonicalNode, Evidence, SourceRef
from pipeline.normalize.ids import ncbi_gene_id, parse_biogrid_pmid, pubmed_id, stable_edge_id


def load_biogrid(path: Path, cfg: dict) -> tuple[list[CanonicalNode], list[CanonicalEdge]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    nodes: dict[str, CanonicalNode] = {}
    edges: list[CanonicalEdge] = []

    for row in data:
        gid_a = str(row["Entrez Gene Interactor A"]).strip()
        gid_b = str(row["Entrez Gene Interactor B"]).strip()
        tax_a = str(row.get("Organism ID Interactor A", "")).strip() or None
        tax_b = str(row.get("Organism ID Interactor B", "")).strip() or None
        sym_a = row.get("Official Symbol Interactor A") or None
        sym_b = row.get("Official Symbol Interactor B") or None
        iid = str(row["BioGRID Interaction ID"])

        id_a = ncbi_gene_id(gid_a)
        id_b = ncbi_gene_id(gid_b)
        if id_a not in nodes:
            nodes[id_a] = CanonicalNode(
                id=id_a,
                entity_type="gene",
                tax_id=tax_a,
                name=sym_a if sym_a and sym_a != "-" else None,
                labels=["Gene", "KGNode"],
                source_refs=[SourceRef("biogrid", iid)],
                properties={"entrez_gene_id": gid_a},
            )
        if id_b not in nodes:
            nodes[id_b] = CanonicalNode(
                id=id_b,
                entity_type="gene",
                tax_id=tax_b,
                name=sym_b if sym_b and sym_b != "-" else None,
                labels=["Gene", "KGNode"],
                source_refs=[SourceRef("biogrid", iid)],
                properties={"entrez_gene_id": gid_b},
            )

        pmid = parse_biogrid_pmid(row.get("Publication Source", "") or "")
        ev = Evidence(
            dataset="biogrid",
            source_record_id=iid,
            pmid=pmid,
            extra={
                "experimental_system": row.get("Experimental System"),
                "experimental_system_type": row.get("Experimental System Type"),
            },
        )
        tax_edge = tax_a if tax_a == tax_b else None
        eid = stable_edge_id(["interacts_with", id_a, id_b, iid, "biogrid"])
        edges.append(
            CanonicalEdge(
                id=eid,
                subject_id=id_a,
                predicate="interacts_with",
                object_id=id_b,
                tax_id=tax_edge,
                evidence=[ev],
                properties={"biogrid_interaction_id": iid},
            )
        )
        if pmid:
            pid = pubmed_id(pmid)
            if pid not in nodes:
                nodes[pid] = CanonicalNode(
                    id=pid,
                    entity_type="publication",
                    tax_id=None,
                    name=f"PMID:{pmid}",
                    labels=["Publication", "KGNode"],
                    source_refs=[SourceRef("biogrid", iid)],
                    properties={"pmid": pmid},
                )
            edges.append(
                CanonicalEdge(
                    id=stable_edge_id(["literature_reference", id_a, pid, iid]),
                    subject_id=id_a,
                    predicate="literature_reference",
                    object_id=pid,
                    tax_id=None,
                    evidence=[ev],
                )
            )
            edges.append(
                CanonicalEdge(
                    id=stable_edge_id(["literature_reference", id_b, pid, iid]),
                    subject_id=id_b,
                    predicate="literature_reference",
                    object_id=pid,
                    tax_id=None,
                    evidence=[ev],
                )
            )

    return list(nodes.values()), edges
