"""Canonical node/edge models (aligned with KG_PREPARATION.md §1.1)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


@dataclass
class SourceRef:
    dataset: str
    id: str

    def to_dict(self) -> dict[str, Any]:
        return {"dataset": self.dataset, "id": self.id}


@dataclass
class Evidence:
    dataset: str
    source_record_id: str
    pmid: str | None = None
    score: float | None = None
    method: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "dataset": self.dataset,
            "source_record_id": self.source_record_id,
        }
        if self.pmid is not None:
            d["pmid"] = self.pmid
        if self.score is not None:
            d["score"] = self.score
        if self.method is not None:
            d["method"] = self.method
        if self.extra:
            d["extra"] = self.extra
        return d


@dataclass
class CanonicalNode:
    id: str
    entity_type: str
    tax_id: str | None = None
    name: str | None = None
    labels: list[str] = field(default_factory=list)
    source_refs: list[SourceRef] = field(default_factory=list)
    properties: dict[str, Any] = field(default_factory=dict)

    def to_row(self) -> tuple[Any, ...]:
        return (
            self.id,
            self.entity_type,
            self.tax_id,
            self.name,
            json.dumps(self.labels, ensure_ascii=False),
            json.dumps([r.to_dict() for r in self.source_refs], ensure_ascii=False),
            json.dumps(self.properties, ensure_ascii=False),
        )


@dataclass
class CanonicalEdge:
    id: str
    subject_id: str
    predicate: str
    object_id: str
    tax_id: str | None = None
    negated: bool = False
    confidence: float | None = None
    evidence: list[Evidence] = field(default_factory=list)
    properties: dict[str, Any] = field(default_factory=dict)

    def to_row(self) -> tuple[Any, ...]:
        return (
            self.id,
            self.subject_id,
            self.predicate,
            self.object_id,
            self.tax_id,
            1 if self.negated else 0,
            self.confidence,
            json.dumps([e.to_dict() for e in self.evidence], ensure_ascii=False),
            json.dumps(self.properties, ensure_ascii=False),
        )
