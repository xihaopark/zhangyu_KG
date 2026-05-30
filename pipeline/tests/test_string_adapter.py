from __future__ import annotations

from pathlib import Path

from pipeline.adapters.string_ import load_string


def _collect(gen):
    nodes = {}
    edges = []
    for ns, es in gen:
        for node in ns:
            nodes.setdefault(node.id, node)
        edges.extend(es)
    return list(nodes.values()), edges


def test_string_tsv_path_streams_without_missing_function(tmp_path: Path):
    path = tmp_path / "string.tsv"
    path.write_text(
        "protein1 protein2 neighborhood fusion cooccurence coexpression experimental database textmining combined_score\n"
        "9606.ENSPB 9606.ENSPA 0 0 0 0 900 0 0 900\n",
        encoding="utf-8",
    )

    nodes, edges = _collect(load_string(path, {"format": "string_tsv", "min_score": 400}))

    assert {node.id for node in nodes} == {"string:9606.ENSPA", "string:9606.ENSPB"}
    assert len(edges) == 1
    assert edges[0].predicate == "protein_protein_association"
    assert edges[0].subject_id == "string:9606.ENSPA"
    assert edges[0].object_id == "string:9606.ENSPB"
    assert edges[0].confidence == 0.9
    assert edges[0].evidence[0].dataset == "string"
    assert edges[0].evidence[0].source_record_id == "9606.ENSPB|9606.ENSPA"


def test_string_reversed_pairs_share_canonical_edge_id(tmp_path: Path):
    path = tmp_path / "string.tsv"
    path.write_text(
        "protein1 protein2 neighborhood fusion cooccurence coexpression experimental database textmining combined_score\n"
        "9606.ENSPB 9606.ENSPA 0 0 0 0 900 0 0 900\n"
        "9606.ENSPA 9606.ENSPB 0 0 0 0 900 0 0 900\n",
        encoding="utf-8",
    )

    _nodes, edges = _collect(load_string(path, {"format": "string_tsv"}))

    assert len({edge.id for edge in edges}) == 1
