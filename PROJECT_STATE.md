# Scaffold-Grounded Paper KG: Project State

## Research framing

The project is not trying to turn paper extraction output directly into a final
biomedical KG. The intended workflow is:

1. Build a structured-database **Reference Scaffold KG**.
2. Keep paper extraction results as a noisy, high-recall **Candidate Paper KG**.
3. Ground candidate concepts and relations against the scaffold to create a
   validated **Grounded Paper KG**.

The key research question is whether database-derived biomedical structure can
improve concept alignment, relation normalization, and evidence trustworthiness
for paper-derived KG construction.

## Data layers

| Layer | Prefix / artifact convention | Current role |
|---|---|---|
| Reference Scaffold KG | `reference_*` | Curated/semi-curated structure from BioGRID, STRING, WikiPathways, HMDB, CTD, HMDAD, and Disbiome. |
| Candidate Paper KG | `paper_candidate_*` | Existing `outputs/kg_*`, GraphRAG, and AutoKG outputs. These are noisy extraction candidates. |
| Grounded Paper KG | `grounded_*` | Future output after candidate entities and relations pass grounding and validation. |

Paper candidate edges must not be inserted directly into the reference scaffold.
Unresolved concepts stay in candidate/review status until grounding rules or
manual review can map them to canonical IDs.

## Current state

Completed:

- Paper extraction artifacts exist under `outputs/` for LLM KG Maker,
  GraphRAG, and AutoKG variants.
- The structured scaffold pipeline has sample-level adapters and schema checks
  for BioGRID, STRING, WikiPathways, HMDB, CTD, HMDAD, and Disbiome.
- Canonical predicates and ID prefixes are registered in schema YAML.

Partially complete:

- Reference scaffold construction is ready for sample-level checks, but the
  repository does not currently contain a generated SQLite scaffold database.
- Some scaffold nodes still use placeholder identifiers, such as
  `gene_symbol:*`, `text_disease:*`, and `text_microbe:*`.

Not complete:

- Full concept grounding from paper mentions to scaffold IDs.
- Relation phrase normalization from paper text to controlled predicates.
- Confidence fusion across database evidence and paper evidence.
- A manually curated gold set for grounding evaluation.

## Immediate next phase

The current phase is **Grounding/Alignment preparation**, without rerunning
paper extraction or full database builds.

Implemented preparation artifacts:

- `pipeline/config/entity_grounding_rules.yaml`
- `pipeline/config/relation_grounding_rules.yaml`
- `pipeline/grounding/`
- `pipeline/analyze_grounding_readiness.py`

The readiness script is read-only. It scans existing candidate CSVs and reports
relation vocabulary size, simple rule coverage, entity seed matches, and current
candidate status distribution.

## Evaluation target

Create a first manual gold set of 50 representative candidate edges. Each row
should annotate:

- source mention correctness
- target mention correctness
- source canonical grounding
- target canonical grounding
- relation grounding
- evidence support

The first evaluation metrics should be entity grounding precision, relation
grounding precision, and fully grounded edge precision.
