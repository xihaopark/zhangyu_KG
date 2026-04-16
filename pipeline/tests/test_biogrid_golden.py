"""Golden-style check: BioGRID first record -> expected predicate and CURIE ids."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pipeline.adapters.biogrid import load_biogrid


ROOT = Path(__file__).resolve().parents[2]
SAMPLE = (
    ROOT
    / "slices_actual/BIOGRID-ALL-5.0.255.tab3.zip/BIOGRID-ALL-5.0.255.tab3.txt.first_10_records.json"
)


def test_biogrid_first_interaction_ids():
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    first = data[0]
    assert first["Entrez Gene Interactor A"] == "6416"
    assert first["Entrez Gene Interactor B"] == "2318"

    nodes, edges = load_biogrid(SAMPLE, {})
    ids = {n.id for n in nodes}
    assert "ncbi_gene:6416" in ids
    assert "ncbi_gene:2318" in ids

    interacts = [e for e in edges if e.predicate == "interacts_with"]
    assert any(e.subject_id == "ncbi_gene:6416" and e.object_id == "ncbi_gene:2318" for e in interacts)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
