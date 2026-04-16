from __future__ import annotations

import json
from pathlib import Path

from pipeline.schema.canonical import CanonicalEdge, CanonicalNode, Evidence, SourceRef
from pipeline.normalize.ids import stable_edge_id, string_protein_id


def load_string(path: Path, cfg: dict) -> tuple[list[CanonicalNode], list[CanonicalEdge]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    nodes: dict[str, CanonicalNode] = {}
    edges: list[CanonicalEdge] = []

    for idx, row in enumerate(data):
        p1 = row["protein1"]
        p2 = row["protein2"]
        id1 = string_protein_id(p1)
        id2 = string_protein_id(p2)
        tax = p1.split(".", 1)[0] if "." in p1 else None

        if id1 not in nodes:
            nodes[id1] = CanonicalNode(
                id=id1,
                entity_type="protein",
                tax_id=tax,
                name=None,
                labels=["Protein", "KGNode"],
                source_refs=[SourceRef("string", f"{idx}")],
                properties={"string_protein_id": p1},
            )
        if id2 not in nodes:
            nodes[id2] = CanonicalNode(
                id=id2,
                entity_type="protein",
                tax_id=tax,
                name=None,
                labels=["Protein", "KGNode"],
                source_refs=[SourceRef("string", f"{idx}")],
                properties={"string_protein_id": p2},
            )

        score = row.get("combined_score")
        conf = None
        if score is not None and str(score).strip() != "":
            try:
                conf = int(str(score)) / 1000.0
            except ValueError:
                pass

        ev = Evidence(
            dataset="string",
            source_record_id=str(idx),
            score=conf,
            extra={k: row[k] for k in row if k not in ("protein1", "protein2", "combined_score")},
        )
        eid = stable_edge_id(["protein_protein_association", id1, id2, str(idx), "string"])
        edges.append(
            CanonicalEdge(
                id=eid,
                subject_id=id1,
                predicate="protein_protein_association",
                object_id=id2,
                tax_id=tax,
                confidence=conf,
                evidence=[ev],
                properties={"combined_score_raw": str(score) if score is not None else None},
            )
        )

    return list(nodes.values()), edges
