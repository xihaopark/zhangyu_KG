# Biomedical KG build (scaffold-grounded paper KG)

This repository is organized around a three-layer research workflow:

1. **Reference Scaffold KG**: structured biomedical databases provide canonical
   entities, identifiers, controlled predicates, and curated/semi-curated
   evidence.
2. **Candidate Paper KG**: paper extraction outputs under `outputs/` are noisy,
   high-recall candidate concepts and relations.
3. **Grounded Paper KG**: a future alignment layer maps paper candidates to the
   scaffold and validates relation semantics before they can be used as grounded
   facts.

`outputs/kg_*.csv`, GraphRAG outputs, and AutoKG outputs are candidate-layer
artifacts. They are not a curated biomedical KG and should not be merged into
the reference scaffold without grounding and validation. See `PROJECT_STATE.md`
for the current research status.

This repository contains a filtered build path for a biomedical knowledge graph. The filtered entrypoint, `pipeline/run_build_filtered.py`, starts from a target CSV of genes, metabolites, and microbes; filters the source databases against those targets; and materializes a compact SQLite knowledge graph for local development.

The filtered build writes SQLite only. If you want the broader, resumable pipeline or Neo4j export, use `pipeline/run_build.py` instead.

---

## What the filtered build uses

The filtered pipeline reads three entity lists from the CSV:

- `gene` targets for STRING and BioGRID
- `metabolite` targets for HMDB and CTD
- `microbe` targets for HMDAD and Disbiome when microbe filtering is enabled

STRING protein names are resolved through the cached `protein.info` files so the build can keep only STRING proteins whose preferred names match the CSV gene set.

The current source set is:

- BioGRID
- WikiPathways
- STRING
- HMDAD
- Disbiome
- HMDB
- CTD

---

## How each source contributes to the graph

| Source | Filter behavior in `run_build_filtered.py` | Nodes added | Edges added |
|--------|--------------------------------------------|-------------|-------------|
| BioGRID | Keep only interaction rows where either interactor matches a CSV gene by Entrez ID or official symbol. | Gene, Publication | `interacts_with`, `literature_reference` |
| WikiPathways | Loaded as-is; no CSV filter is applied. | Pathway, Gene | `member_of_pathway` |
| STRING | Always filtered. Keep rows with `combined_score >= --min-score` and at least one protein whose preferred name matches a CSV gene through the STRING cache. | Protein | `protein_protein_association` |
| HMDAD | Loaded unfiltered by default because it is treated as a small source. Use `--filter-microbes` to restrict to CSV microbes, and `--always-csv-filter` to force CSV filtering even below the size threshold. | Disease, Taxon, Publication | `associated_with_disease`, `literature_reference` |
| Disbiome | Same microbe behavior as HMDAD. | Disease, Taxon | `associated_with_disease` |
| HMDB | Keep only metabolite records whose candidate names/accessions match the CSV metabolite set. | Metabolite, Gene | `metabolite_protein_association` |
| CTD | Keep only chemical-gene records connected to CSV metabolites. | Chemical, Gene, Publication | `chemical_affects_gene_expression`, `chemical_affects_gene_methylation`, `chemical_gene_interaction`, `literature_reference` |

Notes:

- The size gate for CSV filtering is controlled by `--min-filter-input-gib` and defaults to 1.0 GiB.
- STRING is always filtered, regardless of source size.
- HMDAD and Disbiome are only microbe-filtered when the source is large enough for CSV filtering, unless you pass `--always-csv-filter`.

---

## How to run the filtered build

The script has author-specific defaults for the CSV, STRING cache, and output paths, so it is better to pass your own values explicitly.

PowerShell example:

```powershell
pip install -r requirements.txt
$env:PYTHONPATH = "."
python pipeline/run_build_filtered.py `
	--csv "G:\path\to\your_targets.csv" `
	--info-cache "H:\path\to\_string_info_cache" `
	--sqlite "output/kg_filtered.db" `
	--tmp-dir "output/_tmp" `
```

Useful flags:

- `--min-score 400` changes the STRING confidence threshold.
- `--filter-microbes` enables CSV-based filtering for HMDAD and Disbiome. (Optional)
- `--always-csv-filter` applies CSV filtering to every source, even if the source input is smaller than the size gate.
- `--min-filter-input-gib 1.0` adjusts the size threshold for deciding whether CSV filtering is applied.

The output is a fresh SQLite file containing `kg_nodes` and `kg_edges`. The filtered entrypoint always starts from a new database; it does not resume an earlier run.

---

## Repository layout

| Path | Role |
|------|------|
| `DATABASES_OVERVIEW.md` | Format inventory and parsing recommendations |
| `KG_PREPARATION.md` | Canonical field rules, content vs bridge, cross-database links |
| `KG_PIPELINE_PLAN.md` | Phased rollout |
| `PROJECT_STATE.md` | Research framing, layer definitions, and current lifecycle state |
| `RESEARCH_PLAN.md` | English research plan for student work packages and evaluation |
| `slices_actual/` | Sample data and manifests |
| `pipeline/` | Config, adapters, materialization, tests |

## Grounding readiness

The grounding preparation layer is read-only and does not rerun extraction:

```bash
export PYTHONPATH=.
python pipeline/analyze_grounding_readiness.py --limit 1000
python pipeline/sample_grounding_gold_candidates.py --limit 50 > grounding_gold_set_review.csv
```

Rules live in `pipeline/config/entity_grounding_rules.yaml` and
`pipeline/config/relation_grounding_rules.yaml`.

## License / upstream data

Individual databases retain their own licenses and citation requirements; this repository only redistributes small samples for development. Use official download sites for full dumps and comply with each resource’s terms.
