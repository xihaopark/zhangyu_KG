from __future__ import annotations

from pathlib import Path

import pytest

from pipeline.adapters.ctd import load_ctd
from pipeline.adapters.disbiome import load_disbiome
from pipeline.adapters.hmdad import load_hmdad
from pipeline.adapters.hmdb import load_hmdb

ROOT = Path(__file__).resolve().parents[2]
HMDB_SAMPLE = ROOT / "slices_actual/hmdb_metabolites.zip/hmdb_metabolites.xml.first_10_objects.xml"
CTD_SAMPLE = (
    ROOT
    / "slices_actual/CTD_chem_gene_ixns_structured.xml.gz/"
    "CTD_chem_gene_ixns_structured.xml.first_10_objects.xml"
)
HMDAD_SAMPLE = (
    ROOT
    / "slices_actual/HMDAD_data_download.txt/HMDAD_data_download.txt.first_10_records.json"
)
DISBIOME_SAMPLE = (
    ROOT
    / "slices_actual/disbiome_experiment.txt/disbiome_experiment.txt.first_10_objects.json"
)


def _collect(gen):
    nodes = {}
    edges = []
    for ns, es in gen:
        for node in ns:
            nodes.setdefault(node.id, node)
        edges.extend(es)
    return list(nodes.values()), edges


def test_hmdb_metabolite_filter_keeps_gene_associations():
    nodes, edges = _collect(
        load_hmdb(HMDB_SAMPLE, {"_target_metabolites": {"1-methylhistidine"}})
    )

    node_ids = {node.id for node in nodes}
    assert "hmdb:HMDB0000001" in node_ids
    assert "gene_symbol:cndp1" in node_ids
    assert any(
        edge.subject_id == "hmdb:HMDB0000001"
        and edge.object_id == "gene_symbol:cndp1"
        and edge.predicate == "metabolite_protein_association"
        and edge.properties["uniprot_id"] == "Q96KN2"
        and edge.evidence[0].extra["assertion_level"] == "protein_annotation"
        for edge in edges
    )


def test_hmdb_filters_by_metabolite_name():
    nodes, _edges = _collect(
        load_hmdb(
            HMDB_SAMPLE,
            {"_target_metabolites": {"1,3-diaminopropane"}},
        )
    )

    assert "hmdb:HMDB0000002" in {node.id for node in nodes}


def test_hmdb_rejects_multiple_filter_fields():
    with pytest.raises(ValueError, match="only one filter field"):
        list(load_hmdb(HMDB_SAMPLE, {"_target_genes": {"cndp1"}, "_target_metabolites": {"1-methylhistidine"}}))


def test_ctd_filters_by_metabolite_name():
    nodes, edges = _collect(
        load_ctd(CTD_SAMPLE, {"_target_metabolites": {"vanadates"}})
    )

    node_ids = {node.id for node in nodes}
    assert "mesh:D014638" in node_ids
    assert "ncbi_gene:55613" in node_ids
    assert any(
        edge.subject_id == "mesh:D014638"
        and edge.object_id == "ncbi_gene:55613"
        and edge.predicate == "chemical_affects_gene_expression"
        and edge.properties["action_direction"] == "decreased"
        and edge.evidence[0].pmid == "22714537"
        for edge in edges
    )
    assert "pubmed:22714537" in node_ids


def test_ctd_rejects_multiple_filter_fields():
    with pytest.raises(ValueError, match="only one filter field"):
        list(load_ctd(CTD_SAMPLE, {"_target_genes": {"mtmr8"}, "_target_metabolites": {"vanadates"}}))


def test_hmdad_optional_microbe_filter():
    nodes, edges = _collect(load_hmdad(HMDAD_SAMPLE, {"_target_microbes": {"collinsella aerofaciens"}}))

    assert "text_microbe:collinsella_aerofaciens" in {node.id for node in nodes}
    assoc = [edge for edge in edges if edge.predicate == "associated_with_disease"]
    assert len(assoc) == 1
    assert assoc[0].properties["association_direction"] == "increased"


def test_disbiome_optional_microbe_filter_accepts_taxid():
    nodes, edges = _collect(load_disbiome(DISBIOME_SAMPLE, {"_target_microbes": {"1591"}}))

    assert "ncbi_taxon:1591" in {node.id for node in nodes}
    assoc = [edge for edge in edges if edge.predicate == "associated_with_disease"]
    assert len(assoc) == 1
    assert assoc[0].properties["association_direction"] == "increased"
    assert assoc[0].properties["publication_id"] == 1
