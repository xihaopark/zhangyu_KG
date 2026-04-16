from __future__ import annotations

import json
from pathlib import Path

from pipeline.schema.canonical import CanonicalEdge, CanonicalNode, Evidence, SourceRef
from pipeline.normalize.ids import ncbi_gene_id, parse_wikipathways_set_name, stable_edge_id, wikipathways_id


def load_wikipathways(path: Path, cfg: dict) -> tuple[list[CanonicalNode], list[CanonicalEdge]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    species_map = cfg.get("species_to_tax_id") or {}
    nodes: dict[str, CanonicalNode] = {}
    edges: list[CanonicalEdge] = []

    for idx, row in enumerate(data):
        set_name = row["set_name"]
        desc = row.get("description") or ""
        wp, species_label = parse_wikipathways_set_name(set_name)
        if not wp:
            continue
        tax_id = species_map.get(species_label or "") if species_label else None

        pw_id = wikipathways_id(wp)
        rec_id = f"{wp}:{idx}"
        if pw_id not in nodes:
            nodes[pw_id] = CanonicalNode(
                id=pw_id,
                entity_type="pathway",
                tax_id=tax_id,
                name=set_name.split("%")[0] if "%" in set_name else wp,
                labels=["Pathway", "KGNode"],
                source_refs=[SourceRef("wikipathways", rec_id)],
                properties={
                    "wikipathways_id": wp,
                    "source_file": row.get("source_file"),
                    "description_url": desc,
                    "species_label": species_label,
                },
            )

        members = row.get("members") or []
        for g in members:
            gid = str(g).strip()
            gid_node = ncbi_gene_id(gid)
            if gid_node not in nodes:
                nodes[gid_node] = CanonicalNode(
                    id=gid_node,
                    entity_type="gene",
                    tax_id=tax_id,
                    name=None,
                    labels=["Gene", "KGNode"],
                    source_refs=[SourceRef("wikipathways", rec_id)],
                    properties={"entrez_gene_id": gid},
                )
            ev = Evidence(dataset="wikipathways", source_record_id=rec_id)
            eid = stable_edge_id(["member_of_pathway", gid_node, pw_id, rec_id])
            edges.append(
                CanonicalEdge(
                    id=eid,
                    subject_id=gid_node,
                    predicate="member_of_pathway",
                    object_id=pw_id,
                    tax_id=tax_id,
                    evidence=[ev],
                )
            )

    return list(nodes.values()), edges
