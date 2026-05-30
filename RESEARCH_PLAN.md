# Research Plan: Scaffold-Grounded Paper KG

## 1. Core Idea

We already extracted many concepts and relations from biomedical papers. The problem is that these paper-derived outputs are noisy: concepts are duplicated, names are inconsistent, relations are uncontrolled, and many edges are uncertain.

The project should not treat paper extraction output as the final KG. Instead:

1. Build a **Reference Scaffold KG** from structured biomedical databases.
2. Keep paper extraction output as a noisy **Candidate Paper KG**.
3. Ground candidate paper concepts and relations against the scaffold to produce a **Grounded Paper KG**.

Research question:

> Can structured biomedical databases help align paper concepts, normalize relations, and improve the reliability of paper-derived biomedical KGs?

## 2. What We Have Done

### Paper extraction layer

We already have candidate paper KG outputs under `outputs/`:

- `kg_nodes*.csv`, `kg_edges*.csv`
- GraphRAG outputs
- AutoKG outputs
- PDF text manifests

These are useful raw materials, but they are **candidate outputs**, not curated KG facts.

### Reference scaffold layer

We reviewed and repaired the structured KG pipeline for:

- BioGRID
- STRING
- WikiPathways
- HMDB
- CTD
- HMDAD
- Disbiome

Recent code changes:

- Added missing HMDB and CTD support to the main build path.
- Fixed STRING TSV loading.
- Added controlled predicates and ID prefixes.
- Added domain/range metadata for predicates.
- Made BioGRID and STRING symmetric edges canonical.
- Refined CTD relations into expression/methylation/fallback predicates.
- Changed HMDB relation to the more conservative `metabolite_protein_association`.
- Preserved microbe-disease direction/context for HMDAD and Disbiome.
- Added schema audit and tests.

Current validation:

- `pipeline/audit_schema.py --strict` passes.
- `pytest pipeline/tests` passes.

### Grounding preparation layer

We added the first grounding preparation files:

- `pipeline/config/entity_grounding_rules.yaml`
- `pipeline/config/relation_grounding_rules.yaml`
- `pipeline/grounding/`
- `pipeline/analyze_grounding_readiness.py`
- `pipeline/sample_grounding_gold_candidates.py`

These are not the final grounding system. They are a starting point for students to extend.

## 3. Current Status

We are now at the start of the **Grounding and Alignment** phase.

What is ready:

- Candidate paper KG exists.
- Reference scaffold scripts exist at sample-level quality.
- Basic schema and grounding rules exist.

What is not ready:

- Full scaffold database has not been generated here.
- Paper mentions are not yet reliably grounded to canonical IDs.
- Paper relation phrases are not yet fully mapped to controlled predicates.
- No manually reviewed gold set exists yet.
- No confidence fusion or final Grounded Paper KG exists yet.

## 4. What Zhangyu Should Do Next

### Step 1: Produce a grounding readiness report

Run:

```bash
export PYTHONPATH=.
python pipeline/analyze_grounding_readiness.py --limit 10000
```

Goal:

- Count frequent paper relation phrases.
- Estimate how many candidate entities can currently be grounded.
- Identify the largest gaps in entity aliases and relation rules.

Deliverable:

- A short report with top missing entity aliases and top unmapped relation phrases.

### Step 2: Create a manual gold set

Run:

```bash
python pipeline/sample_grounding_gold_candidates.py --limit 50 > grounding_gold_set_review.csv
```

Then manually annotate each row:

- Is the source mention correct?
- Is the target mention correct?
- What is the correct source canonical ID?
- What is the correct target canonical ID?
- What is the correct relation predicate?
- Does the evidence support the relation?

Deliverable:

- `grounding_gold_set_review.csv` with 50 manually reviewed candidate edges.

### Step 3: Expand entity grounding

Use the scaffold databases to expand aliases for:

- genes/proteins: symbol, Entrez, UniProt, STRING
- chemicals/metabolites: HMDB, MeSH, InChIKey, synonyms
- microbes: NCBI Taxonomy and text names
- diseases: MedDRA and text disease names
- pathways: WikiPathways IDs and pathway names

Deliverable:

- Improved entity grounding rules or alias tables.
- Examples of grounded, ambiguous, and unresolved entities.

### Step 4: Expand relation grounding

Start from frequent paper relations such as:

- `regulates`
- `involved in`
- `affects`
- `expression`
- `binds`
- `associated with`
- `upregulates`
- `downregulates`

Map them into controlled predicates when possible. If the relation is too vague, keep it as unresolved or review-needed.

Deliverable:

- Updated relation grounding rules.
- Mapping coverage report.

### Step 5: Build a small grounded subset

Apply the improved rules to a small subset of paper candidate edges.

Each output edge should contain:

- original source mention
- original relation phrase
- original target mention
- canonical source ID
- canonical predicate
- canonical target ID
- status
- evidence text
- document/chunk provenance

Deliverable:

- A small `grounded_edges` table for manual inspection.

### Step 6: Evaluate

Use the 50-edge gold set to compute:

- entity grounding precision
- relation grounding precision
- fully grounded edge precision
- unresolved entity rate
- unknown relation rate
- domain/range violation rate

Deliverable:

- Evaluation summary comparing raw paper extraction vs scaffold-grounded output.

## 5. Student Work Split

Suggested division:

- Student A: scaffold coverage and identifier mapping
- Student B: paper candidate relation/entity statistics
- Student C: entity grounding rules and alias tables
- Student D: relation grounding and domain/range validation
- Student E: gold set annotation, evaluation, and case studies

Each student should produce a short written report plus reproducible scripts or notebooks.

## 6. Expected Output of the Next Phase

By the end of the next phase, we should have:

- a grounding readiness report
- a 50-edge manually annotated gold set
- expanded entity grounding rules
- expanded relation grounding rules
- a small grounded paper KG subset
- first precision/coverage numbers

This is enough to decide whether the scaffold-grounding approach is working and what needs to be improved before scaling up.
