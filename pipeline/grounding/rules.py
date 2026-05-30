from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENTITY_RULES = ROOT / "pipeline/config/entity_grounding_rules.yaml"
DEFAULT_RELATION_RULES = ROOT / "pipeline/config/relation_grounding_rules.yaml"

STATUS_GROUNDED = "grounded"
STATUS_AMBIGUOUS = "ambiguous"
STATUS_UNRESOLVED_ENTITY = "unresolved_entity"
STATUS_UNKNOWN_RELATION = "unknown_relation"
STATUS_DOMAIN_RANGE_VIOLATION = "domain_range_violation"


@dataclass(frozen=True)
class EntityGrounding:
    mention: str
    status: str
    canonical_id: str | None = None
    entity_type: str | None = None
    score: float = 0.0
    matched_by: str | None = None
    candidates: tuple[str, ...] = ()


@dataclass(frozen=True)
class RelationGrounding:
    phrase: str
    status: str
    canonical_predicate: str | None = None
    direction: str | None = None
    source_types: tuple[str, ...] = ()
    target_types: tuple[str, ...] = ()
    matched_phrase: str | None = None


@dataclass(frozen=True)
class GroundedCandidateEdge:
    source: EntityGrounding
    relation: RelationGrounding
    target: EntityGrounding
    status: str
    canonical_predicate: str | None = None
    direction: str | None = None
    confidence: float = 0.0
    evidence: dict[str, Any] = field(default_factory=dict)


def normalize_text(value: str | None) -> str:
    text = (value or "").strip().lower()
    text = text.replace("_", " ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def load_entity_rules(path: Path = DEFAULT_ENTITY_RULES) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def load_relation_rules(path: Path = DEFAULT_RELATION_RULES) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _alias_index(entity_rules: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    index: dict[str, list[dict[str, Any]]] = {}
    for record in entity_rules.get("seed_aliases", []):
        labels = [record.get("label", ""), *(record.get("aliases") or [])]
        for label in labels:
            key = normalize_text(str(label))
            if key:
                index.setdefault(key, []).append(record)
    return index


def ground_entity(
    mention: str,
    entity_rules: dict[str, Any] | None = None,
    allowed_types: set[str] | None = None,
) -> EntityGrounding:
    rules = entity_rules or load_entity_rules()
    key = normalize_text(mention)
    matches = _alias_index(rules).get(key, [])
    if allowed_types is not None:
        matches = [record for record in matches if record.get("entity_type") in allowed_types]

    if not matches:
        return EntityGrounding(mention=mention, status=STATUS_UNRESOLVED_ENTITY)
    canonical_ids = sorted({str(record["canonical_id"]) for record in matches})
    if len(canonical_ids) > 1:
        return EntityGrounding(
            mention=mention,
            status=STATUS_AMBIGUOUS,
            score=0.5,
            matched_by="seed_alias",
            candidates=tuple(canonical_ids),
        )
    record = matches[0]
    return EntityGrounding(
        mention=mention,
        status=STATUS_GROUNDED,
        canonical_id=str(record["canonical_id"]),
        entity_type=str(record["entity_type"]),
        score=1.0,
        matched_by="seed_alias",
        candidates=(str(record["canonical_id"]),),
    )


def ground_relation(
    phrase: str,
    relation_rules: dict[str, Any] | None = None,
) -> RelationGrounding:
    rules = relation_rules or load_relation_rules()
    normalized = normalize_text(phrase)
    for rule in rules.get("relations", []):
        for candidate in rule.get("phrases", []):
            normalized_candidate = normalize_text(str(candidate))
            if normalized_candidate and normalized_candidate in normalized:
                return RelationGrounding(
                    phrase=phrase,
                    status=STATUS_GROUNDED,
                    canonical_predicate=str(rule["canonical_predicate"]),
                    direction=rule.get("direction"),
                    source_types=tuple(rule.get("source_types") or ()),
                    target_types=tuple(rule.get("target_types") or ()),
                    matched_phrase=str(candidate),
                )
    return RelationGrounding(phrase=phrase, status=STATUS_UNKNOWN_RELATION)


def ground_candidate_edge(
    source_mention: str,
    relation_phrase: str,
    target_mention: str,
    evidence: dict[str, Any] | None = None,
    entity_rules: dict[str, Any] | None = None,
    relation_rules: dict[str, Any] | None = None,
) -> GroundedCandidateEdge:
    relation = ground_relation(relation_phrase, relation_rules)
    if relation.status != STATUS_GROUNDED:
        return GroundedCandidateEdge(
            source=ground_entity(source_mention, entity_rules),
            relation=relation,
            target=ground_entity(target_mention, entity_rules),
            status=STATUS_UNKNOWN_RELATION,
            evidence=evidence or {},
        )

    source = ground_entity(source_mention, entity_rules)
    target = ground_entity(target_mention, entity_rules)
    if source.status != STATUS_GROUNDED or target.status != STATUS_GROUNDED:
        return GroundedCandidateEdge(
            source=source,
            relation=relation,
            target=target,
            status=STATUS_UNRESOLVED_ENTITY,
            canonical_predicate=relation.canonical_predicate,
            direction=relation.direction,
            evidence=evidence or {},
        )

    if source.entity_type not in relation.source_types or target.entity_type not in relation.target_types:
        return GroundedCandidateEdge(
            source=source,
            relation=relation,
            target=target,
            status=STATUS_DOMAIN_RANGE_VIOLATION,
            canonical_predicate=relation.canonical_predicate,
            direction=relation.direction,
            evidence=evidence or {},
        )

    confidence = min(source.score, target.score)
    return GroundedCandidateEdge(
        source=source,
        relation=relation,
        target=target,
        status=STATUS_GROUNDED,
        canonical_predicate=relation.canonical_predicate,
        direction=relation.direction,
        confidence=confidence,
        evidence=evidence or {},
    )
