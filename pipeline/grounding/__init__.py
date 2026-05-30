"""Grounding utilities for paper-derived candidate KG edges."""

from pipeline.grounding.rules import (
    STATUS_AMBIGUOUS,
    STATUS_DOMAIN_RANGE_VIOLATION,
    STATUS_GROUNDED,
    STATUS_UNKNOWN_RELATION,
    STATUS_UNRESOLVED_ENTITY,
    EntityGrounding,
    GroundedCandidateEdge,
    RelationGrounding,
    ground_candidate_edge,
    ground_entity,
    ground_relation,
    load_entity_rules,
    load_relation_rules,
)

__all__ = [
    "STATUS_AMBIGUOUS",
    "STATUS_DOMAIN_RANGE_VIOLATION",
    "STATUS_GROUNDED",
    "STATUS_UNKNOWN_RELATION",
    "STATUS_UNRESOLVED_ENTITY",
    "EntityGrounding",
    "GroundedCandidateEdge",
    "RelationGrounding",
    "ground_candidate_edge",
    "ground_entity",
    "ground_relation",
    "load_entity_rules",
    "load_relation_rules",
]
