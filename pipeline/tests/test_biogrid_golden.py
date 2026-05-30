"""Golden-style check: BioGRID first record -> expected predicate and CURIE ids."""

from __future__ import annotations

import json
from pathlib import Path

from pipeline.adapters.biogrid import _row_to_records, load_biogrid


ROOT = Path(__file__).resolve().parents[2]
SAMPLE = (
    ROOT
    / "slices_actual/BIOGRID-ALL-5.0.255.tab3.zip/BIOGRID-ALL-5.0.255.tab3.txt.first_10_records.json"
)


def _collect(gen):
    nodes = {}
    edges = []
    for ns, es in gen:
        for node in ns:
            nodes.setdefault(node.id, node)
        edges.extend(es)
    return list(nodes.values()), edges


def test_biogrid_first_interaction_ids():
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    first = data[0]
    assert first["Entrez Gene Interactor A"] == "6416"
    assert first["Entrez Gene Interactor B"] == "2318"

    nodes, edges = _collect(load_biogrid(SAMPLE, {}))
    ids = {n.id for n in nodes}
    assert "ncbi_gene:6416" in ids
    assert "ncbi_gene:2318" in ids

    interacts = [e for e in edges if e.predicate == "interacts_with"]
    assert any(e.subject_id == "ncbi_gene:2318" and e.object_id == "ncbi_gene:6416" for e in interacts)


def test_biogrid_gene_filter_keeps_target_rows():
    nodes, edges = _collect(load_biogrid(SAMPLE, {"_target_genes": {"6416"}}))

    assert "ncbi_gene:6416" in {node.id for node in nodes}
    assert any("ncbi_gene:6416" in {edge.subject_id, edge.object_id} for edge in edges)


def test_biogrid_symmetric_interaction_uses_canonical_edge_id():
    first = json.loads(SAMPLE.read_text(encoding="utf-8"))[0]
    reversed_row = dict(first)
    reversed_row["Entrez Gene Interactor A"] = first["Entrez Gene Interactor B"]
    reversed_row["Entrez Gene Interactor B"] = first["Entrez Gene Interactor A"]
    reversed_row["Official Symbol Interactor A"] = first["Official Symbol Interactor B"]
    reversed_row["Official Symbol Interactor B"] = first["Official Symbol Interactor A"]
    reversed_row["Organism ID Interactor A"] = first["Organism ID Interactor B"]
    reversed_row["Organism ID Interactor B"] = first["Organism ID Interactor A"]

    _nodes_a, edges_a = _row_to_records(first)
    _nodes_b, edges_b = _row_to_records(reversed_row)
    assert edges_a[0].id == edges_b[0].id
    assert edges_a[0].subject_id == edges_b[0].subject_id
    assert edges_a[0].object_id == edges_b[0].object_id
