from __future__ import annotations

from pipeline.audit_schema import ROOT, SAMPLES, _collect, _prefix, _schema_values


def test_sample_adapter_outputs_are_registered_in_schema():
    predicates = _schema_values(ROOT / "pipeline/schema/predicates.yaml", "predicates")
    prefixes = _schema_values(ROOT / "pipeline/schema/id_prefixes.yaml", "prefixes")

    missing_predicates = {}
    missing_prefixes = {}
    missing_provenance = {}

    for source, (loader, path, cfg) in SAMPLES.items():
        nodes, edges = _collect(loader, path, cfg)
        source_missing_prefixes = sorted({_prefix(node.id) for node in nodes} - prefixes)
        source_missing_predicates = sorted({edge.predicate for edge in edges} - predicates)
        source_missing_provenance = [
            edge.id
            for edge in edges
            if any(not ev.dataset or not ev.source_record_id for ev in edge.evidence)
        ]

        if source_missing_prefixes:
            missing_prefixes[source] = source_missing_prefixes
        if source_missing_predicates:
            missing_predicates[source] = source_missing_predicates
        if source_missing_provenance:
            missing_provenance[source] = source_missing_provenance[:5]

    assert missing_prefixes == {}
    assert missing_predicates == {}
    assert missing_provenance == {}
