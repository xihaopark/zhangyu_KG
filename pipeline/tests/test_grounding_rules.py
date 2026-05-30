from __future__ import annotations

from pipeline.grounding import (
    STATUS_DOMAIN_RANGE_VIOLATION,
    STATUS_GROUNDED,
    STATUS_UNKNOWN_RELATION,
    STATUS_UNRESOLVED_ENTITY,
    ground_candidate_edge,
    ground_entity,
    ground_relation,
)


def test_seed_entity_grounding_uses_scaffold_ids():
    chemical = ground_entity("Vanadates")
    gene = ground_entity("MTMR8")

    assert chemical.status == STATUS_GROUNDED
    assert chemical.canonical_id == "mesh:D014638"
    assert chemical.entity_type == "chemical"
    assert gene.status == STATUS_GROUNDED
    assert gene.canonical_id == "ncbi_gene:55613"
    assert gene.entity_type == "gene"


def test_relation_grounding_maps_expression_direction():
    relation = ground_relation("results in decreased expression of")

    assert relation.status == STATUS_GROUNDED
    assert relation.canonical_predicate == "chemical_affects_gene_expression"
    assert relation.direction == "decreased"


def test_candidate_edge_can_fully_ground():
    edge = ground_candidate_edge("Vanadates", "results in decreased expression of", "MTMR8")

    assert edge.status == STATUS_GROUNDED
    assert edge.source.canonical_id == "mesh:D014638"
    assert edge.target.canonical_id == "ncbi_gene:55613"
    assert edge.canonical_predicate == "chemical_affects_gene_expression"
    assert edge.direction == "decreased"


def test_unknown_concept_stays_unresolved():
    edge = ground_candidate_edge("unknown compound xyz", "results in decreased expression of", "MTMR8")

    assert edge.status == STATUS_UNRESOLVED_ENTITY
    assert edge.source.status == STATUS_UNRESOLVED_ENTITY
    assert edge.canonical_predicate == "chemical_affects_gene_expression"


def test_unknown_relation_is_not_grounded():
    edge = ground_candidate_edge("Vanadates", "mysteriously transforms", "MTMR8")

    assert edge.status == STATUS_UNKNOWN_RELATION
    assert edge.relation.status == STATUS_UNKNOWN_RELATION


def test_domain_range_violation_is_flagged():
    edge = ground_candidate_edge("MTMR8", "results in decreased expression of", "Vanadates")

    assert edge.status == STATUS_DOMAIN_RANGE_VIOLATION
    assert edge.canonical_predicate == "chemical_affects_gene_expression"
