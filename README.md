# Biomedical KG build (metabolic focus)

This repository documents a multi-database ingestion plan for a property-graph knowledge base, ships **curated file slices** for development, and includes a **Python pipeline** that maps several sources into a **canonical node/edge model** and materializes **SQLite** and optionally **Neo4j**.

---

## Status

**Done so far**

- **Reference notes**: `DATABASES_OVERVIEW.md` (formats, parsing hints, ingestion order), `KG_PREPARATION.md` (canonical IDs, content vs bridge resources, per-source semantics), `KG_PIPELINE_PLAN.md` (pipeline phases).
- **Sample payloads** under `slices_actual/` (small extracts or directory layouts mirroring upstream archives; see `slices_actual/manifest.tsv`).
- **Import pipeline** (`pipeline/`): reads configured paths, emits merged **canonical** nodes and edges, writes `output/kg_staging.db` (default) by SQLite, and can push the same graph to Neo4j (`--neo4j`). **Currently wired sources**: BioGRID TAB3 sample JSON, WikiPathways GMT-derived JSON, STRING detailed links sample JSON, HMDAD TSV-derived JSON, Disbiome experiment JSON. Other datasets listed in the overview (e.g. CTD XML, ClinVar, HMDB, Reactome dumps) are present as slices or described in docs but **not yet connected** to the importer—extend `pipeline/adapters/` and `pipeline/config/sources.yaml` to include them.

**Moving to full production data**

1. Point `pipeline/config/sources.yaml` `path` entries at your **full** downloaded files (same logical formats as upstream).
2. Replace in-memory / whole-file reads in each adapter with **streaming** where needed (`gzip`, XML `iterparse`, line-based TSV) so memory stays bounded.
3. Add **bridge** tables or services (UniProt, NCBI Gene/Taxonomy, disease ontologies) if you need stable joins across STRING protein IDs, free-text disease labels, etc.; the canonical layer is designed for that split (`KG_PREPARATION.md` §1.1, §2.1).
4. For Reactome, choose one primary artifact (SQL bundle vs graph dump) and align versions before loading at scale.

**Quick run (samples)**

```bash
pip install -r requirements.txt
export PYTHONPATH=.
python pipeline/run_build.py --sqlite output/kg_staging.db
# Neo4j: set NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD, then add --neo4j
```

Details: `pipeline/README.md`.

---

## Data sources: use in this repo and graph role

Below describes **what the build uses today** (first subsection) and **what the repository also holds or plans** (second subsection). Edge `predicate` values are the controlled strings in `pipeline/schema/predicates.yaml`.

### Implemented in the current importer

| Source | Files used | Fields taken into the canonical layer | Graph pattern |
|--------|------------|----------------------------------------|----------------|
| **BioGRID** | TAB3 JSON slice | Entrez gene IDs A/B, organism tax IDs, official symbols, interaction ID, experimental system (+ type), publication `PUBMED:*` | `Gene` nodes (`ncbi_gene:*`); `interacts_with` between genes; optional `literature_reference` to `Publication` (`pubmed:*`); evidence JSON holds system types and PMID. |
| **WikiPathways** | GMT-derived JSON | `set_name` (pathway title + `%`-separated WP id + species label), `description` URL, `members[]` Entrez IDs, `source_file` | `Pathway` (`wikipathways:WP…`), `Gene` members; `member_of_pathway` gene → pathway; optional `tax_id` via `species_to_tax_id` in config. |
| **STRING** | detailed links JSON slice | `protein1`/`protein2` (`taxid.locus`), channel scores, `combined_score` | `Protein` (`string:…`); `protein_protein_association` with `confidence = combined_score/1000`; per-channel values in evidence `extra`. |
| **HMDAD** | TSV-derived JSON | `Disease`, `Microbe`, `Position`, `Evidence`, `PMID` | `text_disease:*` and `text_microbe:*` nodes (string-normalized slugs); `associated_with_disease` microbe → disease; `literature_reference` to `pubmed:*` when PMID present. |
| **Disbiome** | experiment JSON slice | `meddra_id`, `disease_name`, `organism_ncbi_id` / `organism_name`, `qualitative_outcome`, `method_name`, `sample_name`, `host_type`, `experiment_id` | `Disease` (`meddra:*`), `Taxon` (`ncbi_taxon:*` or text fallback); `associated_with_disease` taxon → disease; host human sets edge `tax_id` when applicable. |

### Present in-repo but not in the default import path

These appear in `DATABASES_OVERVIEW.md` and/or `slices_actual/` and inform schema design; adapters are **to be added** for a full KG:

| Source | Typical role in a merged KG |
|--------|------------------------------|
| **CTD** (chem–gene XML) | Chemical (`MESH:…`) vs gene (`GENE:entrez`); predicate text in `axn`; PMID on record. |
| **ClinVar** (VCV XML) | `VariationArchive` → variant, gene, HGVS, assembly coordinates; OMIM cross-refs where present. |
| **HMDB** / **MiMeDB** | Metabolite nodes; InChIKey and cross-IDs for chemistry bridges. |
| **BRENDA** | Enzyme/reaction-oriented facts; section-based flat file. |
| **PSI-MI** (e.g. pmidMIF30) | Interactor xrefs (UniProt, etc.), experiments, PMID. |
| **Reactome** | Pathway/reaction graph from SQL or official graph dump; stable internal IDs + external xrefs. |
| **VMH / Recon3D** | Stoichiometric model; metabolite/reaction IDs aligned with VMH/HMDB where possible. |
| **NCBI Genomes** | Assembly and annotation products; ties genes to `tax_id` and locus structure. |
| **Supplementary** archives | Paper-specific; format-per-file. |
| **JGI IMG** | Microbial genomes; current slice notes a broken/incomplete ZIP—verify upstream before use. |

---

## Graph structure (analysis)

**Conceptual model.** Entities are normalized to **CURIE-like** string IDs (`ncbi_gene:…`, `string:…`, `wikipathways:WP…`, `meddra:…`, `pubmed:…`, etc.). Each fact carries **provenance**: dataset id, source record id, and optional PMID, scores, or method fields in an **evidence** blob—not a second parallel ontology inside the same node label set.

**SQLite export.** Tables `kg_nodes` and `kg_edges` store one row per node/edge; JSON columns hold labels, source refs, properties, and serialized evidence arrays. This is suitable for auditing, diffing, and feeding non-Neo4j tooling.

**Neo4j export.** All entities use label **`KGNode`** with `entity_type` (and related scalar fields) distinguishing gene, protein, pathway, disease, taxon, publication. Relationships use type **`REL`** with a **`predicate`** property (string from the controlled list). This keeps one mechanical import path while remaining queryable (`MATCH (a:KGNode)-[r:REL]->(b:KGNode) WHERE r.predicate = ...`). A production deployment may split labels (`:Gene`, `:Pathway`, …) once import is stable.

**Design constraints worth knowing**

- **Species**: gene/pathway edges should be interpreted in the taxon context provided (`tax_id` on nodes or edges); STRING and multi-species GMT require care when joining to human-centric clinical data.
- **Disease**: HMDAD uses **text slugs**; Disbiome uses **MedDRA IDs**—they do not merge automatically; bridge to a single ontology is an explicit later step.
- **Protein vs gene**: STRING operates at **protein** identifiers; BioGRID/WikiPathways in this build are **gene-centric**—UniProt or gene–protein mapping is required for tight integration.

---

## Layout

| Path | Role |
|------|------|
| `DATABASES_OVERVIEW.md` | Format inventory and parsing recommendations |
| `KG_PREPARATION.md` | Canonical field rules, content vs bridge, cross-database links |
| `KG_PIPELINE_PLAN.md` | Phased rollout |
| `slices_actual/` | Sample data and manifests |
| `pipeline/` | Config, adapters, materialization, tests |

## License / upstream data

Individual databases retain their own licenses and citation requirements; this repository only redistributes small **samples** for development. Use official download sites for full dumps and comply with each resource’s terms.
