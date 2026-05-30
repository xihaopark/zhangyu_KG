from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_all_predicates_have_domain_range_and_biolink_mapping():
    data = yaml.safe_load((ROOT / "pipeline/schema/predicates.yaml").read_text(encoding="utf-8"))
    missing = {}
    for name, cfg in (data.get("predicates") or {}).items():
        absent = [
            key
            for key in ("domain", "range", "biolink_predicate")
            if not cfg.get(key)
        ]
        if absent:
            missing[name] = absent

    assert missing == {}


def test_entity_grounding_prefixes_are_registered():
    prefixes_data = yaml.safe_load((ROOT / "pipeline/schema/id_prefixes.yaml").read_text(encoding="utf-8"))
    registered = set((prefixes_data.get("prefixes") or {}).values())
    rules = yaml.safe_load((ROOT / "pipeline/config/entity_grounding_rules.yaml").read_text(encoding="utf-8"))

    missing = {}
    for entity_type, cfg in (rules.get("entity_types") or {}).items():
        referenced = set(cfg.get("target_prefix_priority") or [])
        referenced.update(cfg.get("xref_prefixes") or [])
        unresolved = cfg.get("unresolved_prefix")
        if unresolved:
            referenced.add(unresolved)
        absent = sorted(referenced - registered)
        if absent:
            missing[entity_type] = absent

    assert missing == {}


def test_candidate_status_enum_is_complete():
    rules = yaml.safe_load((ROOT / "pipeline/config/entity_grounding_rules.yaml").read_text(encoding="utf-8"))
    assert set(rules.get("candidate_status") or {}) == {
        "grounded",
        "ambiguous",
        "unresolved_entity",
        "unknown_relation",
        "domain_range_violation",
    }
