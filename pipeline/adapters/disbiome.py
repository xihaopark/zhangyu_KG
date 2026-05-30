from __future__ import annotations

import json
from pathlib import Path
from typing import Generator

from pipeline.schema.canonical import CanonicalEdge, CanonicalNode, Evidence, SourceRef
from pipeline.normalize.ids import meddra_id, ncbi_taxon_id, stable_edge_id, text_microbe_id


def _association_direction(label: str | None) -> str | None:
    value = (label or "").strip().lower()
    if value in {"increase", "increased", "elevated"}:
        return "increased"
    if value in {"decrease", "decreased", "reduced"}:
        return "decreased"
    return None


def _microbe_matches(
    org_name: str, org_tax: int | str | None, target_microbes: set[str] | None
) -> bool:
    if target_microbes is None:
        return True
    candidates = {org_name.strip().lower()}
    if org_tax is not None:
        try:
            candidates.add(str(int(org_tax)).lower())
        except (TypeError, ValueError):
            candidates.add(str(org_tax).strip().lower())
    candidates.discard("")
    return bool(candidates & target_microbes)


def _parse_records(
    data, target_microbes: set[str] | None = None
) -> tuple[list[CanonicalNode], list[CanonicalEdge]]:
    nodes: dict[str, CanonicalNode] = {}
    edges: list[CanonicalEdge] = []

    for row in data:
        exp_id   = str(row.get("experiment_id", ""))
        dname    = (row.get("disease_name") or "").strip()
        mid_raw  = row.get("meddra_id")
        org_name = (row.get("organism_name") or "").strip()
        org_tax  = row.get("organism_ncbi_id")
        qual     = row.get("qualitative_outcome")
        method   = row.get("method_name")
        sample   = row.get("sample_name")
        direction = _association_direction(qual)

        if mid_raw is None:
            continue
        if not _microbe_matches(org_name, org_tax, target_microbes):
            continue
        did = meddra_id(mid_raw)
        if did not in nodes:
            nodes[did] = CanonicalNode(
                id=did, entity_type="disease", tax_id=None,
                name=dname or None, labels=["Disease", "KGNode"],
                source_refs=[SourceRef("disbiome", exp_id)],
                properties={"meddra_id": int(mid_raw), "disease_name": dname},
            )

        if org_tax is not None:
            tid = ncbi_taxon_id(int(org_tax))
            if tid not in nodes:
                nodes[tid] = CanonicalNode(
                    id=tid, entity_type="taxon", tax_id=str(int(org_tax)),
                    name=org_name or None, labels=["Taxon", "KGNode"],
                    source_refs=[SourceRef("disbiome", exp_id)],
                    properties={"ncbi_taxon_id": int(org_tax), "organism_name": org_name},
                )
        else:
            tid = text_microbe_id(org_name or "unknown")
            if tid not in nodes:
                nodes[tid] = CanonicalNode(
                    id=tid, entity_type="taxon", tax_id=None,
                    name=org_name or None, labels=["Taxon", "KGNode"],
                    source_refs=[SourceRef("disbiome", exp_id)],
                    properties={"raw_label": org_name, "unresolved_ncbi_taxon": True},
                )

        ev  = Evidence(
            dataset="disbiome", source_record_id=exp_id, method=method,
            extra={
                "qualitative_outcome": qual,
                "association_direction": direction,
                "sample_name": sample,
                "host_type": row.get("host_type"),
                "publication_id": row.get("publication_id"),
            },
        )
        eid      = stable_edge_id(["associated_with_disease", tid, did, exp_id, "disbiome"])
        host_tax = "9606" if row.get("host_type") == "Human" else None
        edges.append(CanonicalEdge(
            id=eid, subject_id=tid, predicate="associated_with_disease",
            object_id=did, tax_id=host_tax, evidence=[ev],
            properties={
                "qualitative_outcome": qual,
                "association_direction": direction,
                "sample_name": sample,
                "host_type": row.get("host_type"),
                "publication_id": row.get("publication_id"),
            },
        ))

    return list(nodes.values()), edges


def load_disbiome(
    path: Path, cfg: dict
) -> Generator[tuple[list[CanonicalNode], list[CanonicalEdge]], None, None]:
    target_microbes: set[str] | None = cfg.get("_target_microbes")
    if target_microbes is not None:
        print(f"[disbiome] microbe filter: {len(target_microbes):,} targets", flush=True)
    data = json.loads(path.read_text(encoding="utf-8"))
    yield _parse_records(data, target_microbes)
