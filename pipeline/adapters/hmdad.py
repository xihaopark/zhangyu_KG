from __future__ import annotations

import json
from pathlib import Path

from pipeline.schema.canonical import CanonicalEdge, CanonicalNode, Evidence, SourceRef
from pipeline.normalize.ids import pubmed_id, stable_edge_id, text_disease_id, text_microbe_id


def load_hmdad(path: Path, cfg: dict) -> tuple[list[CanonicalNode], list[CanonicalEdge]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    nodes: dict[str, CanonicalNode] = {}
    edges: list[CanonicalEdge] = []

    for idx, row in enumerate(data):
        disease = (row.get("Disease") or "").strip()
        microbe = (row.get("Microbe") or "").strip()
        pmid_raw = str(row.get("PMID") or "").strip()
        pos = row.get("Position")
        ev_lab = row.get("Evidence")

        did = text_disease_id(disease)
        mid = text_microbe_id(microbe)
        rec_id = f"hmdad:{idx}"

        if did not in nodes:
            nodes[did] = CanonicalNode(
                id=did,
                entity_type="disease",
                tax_id=None,
                name=disease,
                labels=["Disease", "KGNode"],
                source_refs=[SourceRef("hmdad", rec_id)],
                properties={"raw_label": disease},
            )
        if mid not in nodes:
            nodes[mid] = CanonicalNode(
                id=mid,
                entity_type="taxon",
                tax_id=None,
                name=microbe,
                labels=["Taxon", "KGNode"],
                source_refs=[SourceRef("hmdad", rec_id)],
                properties={"raw_label": microbe, "rank_hint": "genus_or_species"},
            )

        ev = Evidence(
            dataset="hmdad",
            source_record_id=rec_id,
            pmid=pmid_raw if pmid_raw else None,
            extra={"position": pos, "evidence_label": ev_lab},
        )
        eid = stable_edge_id(["associated_with_disease", mid, did, rec_id])
        edges.append(
            CanonicalEdge(
                id=eid,
                subject_id=mid,
                predicate="associated_with_disease",
                object_id=did,
                tax_id=None,
                evidence=[ev],
                properties={"position": pos, "evidence": ev_lab},
            )
        )

        if pmid_raw:
            pid = pubmed_id(pmid_raw)
            if pid not in nodes:
                nodes[pid] = CanonicalNode(
                    id=pid,
                    entity_type="publication",
                    tax_id=None,
                    name=f"PMID:{pmid_raw}",
                    labels=["Publication", "KGNode"],
                    source_refs=[SourceRef("hmdad", rec_id)],
                    properties={"pmid": pmid_raw},
                )
            edges.append(
                CanonicalEdge(
                    id=stable_edge_id(["literature_reference", eid, pid]),
                    subject_id=mid,
                    predicate="literature_reference",
                    object_id=pid,
                    tax_id=None,
                    evidence=[ev],
                )
            )

    return list(nodes.values()), edges
