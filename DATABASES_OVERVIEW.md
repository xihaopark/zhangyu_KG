# Databases in this folder: inventory, formats, and parsing guidance

This document summarizes what is currently downloaded in this workspace, what format each dataset uses, and how to parse it using official guidance when available.

## 1) What is downloaded

Top-level data files currently present:

- BIOGRID-ALL-5.0.255.tab3.zip
- brenda_2026_1.txt.tar.gz
- ClinVarVCVRelease_00-latest.xml.gz
- CTD_chem_gene_ixns_structured.xml.gz
- disbiome_experiment.txt
- gk_current.sql.gz
- HMDAD_data_download.txt
- hmdb_metabolites.zip
- JGI_IMG_IUIG_download.zip
- mimedb_metabolites_v2.xml.gz
- pmidMIF30.zip
- reactome.graphdb.dump
- STRING_protein.links.detailed.v12.0.txt.gz
- Supplementary files.zip
- VMH_Recon3D_301.zip
- NCBI_Genomes/ (large RefSeq genome collection)
- wikipathways/ (organism-specific GMT files)

Notes from direct inspection:

- `disbiome_experiment.txt` is a single very large JSON array (one line).
- `HMDAD_data_download.txt` is tab-delimited text with header columns (`Disease`, `Microbe`, `Position`, `Evidence`, `PMID`).
- `BIOGRID-ALL-5.0.255.tab3.zip` contains one `*.tab3.txt` file.
- `pmidMIF30.zip` contains many XML files with PSI-MI XML 3.0 namespace (`http://psi.hupo.org/mi/mif300`).
- `hmdb_metabolites.zip` contains `hmdb_metabolites.xml`.
- `VMH_Recon3D_301.zip` contains MATLAB model files (`Recon3D_301.mat`, `Recon3DModel_301.mat`).
- `reactome.graphdb.dump` starts with Zstandard magic bytes (`28 B5 2F FD`), i.e., a compressed graph dump artifact.
- `JGI_IMG_IUIG_download.zip` could not be listed with built-in .NET ZIP reader (reported as split/spanned/unsupported), so treat as potentially incomplete or multipart.

## 2) Format + parsing guidance

| Dataset | Local file(s) | Detected format | Official guidance | Recommended parsing approach |
|---|---|---|---|---|
| NCBI Genomes (RefSeq assemblies) | `NCBI_Genomes/`, especially `GCF_latest/assembly_summary_refseq.txt` and per-assembly `*_genomic.*`, `*_feature_table.*` | Mixed: tab-delimited metadata, FASTA/FAA/FNA, GFF3, GTF, GenBank flatfile, AGP-related files | NCBI README files already downloaded: `NCBI_Genomes/all/README.txt`, `README_assembly_structure.txt`; assembly summary columns: https://ftp.ncbi.nlm.nih.gov/genomes/README_assembly_summary.txt ; NCBI GFF3 conventions: https://ftp.ncbi.nlm.nih.gov/genomes/README_GFF3.txt | Use tab parser for `assembly_summary_refseq.txt`; for sequence files use FASTA parsers (BioPython/seqkit); for GFF3 use `gffutils` or `pandas` + careful attribute parsing; for large files stream-decompress (`gzip`) instead of full load. |
| WikiPathways gene sets | `wikipathways/*.gmt` | GMT (tab-delimited gene set format) | WikiPathways download page confirms organism-specific GMT: https://wikipathways.org/download.html ; GSEA format docs (GMT/GMX): https://docs.gsea-msigdb.org/GSEA/Data_Formats/ | Parse each line as: `set_name`, `description/url`, then variable-length gene list. Treat as tab-separated, not CSV. |
| Reactome graph + SQL | `reactome.graphdb.dump`, `gk_current.sql.gz` | Graph DB dump + MySQL SQL dump | Reactome downloads page lists both files and points to graph DB setup docs: https://reactome.org/download-data | For `gk_current.sql.gz`: import into MySQL/MariaDB. For `reactome.graphdb.dump`: restore with Neo4j/Reactome graph DB instructions in Reactome Developer Guide (match version before loading). |
| CTD (Comparative Toxicogenomics Database) | `CTD_chem_gene_ixns_structured.xml.gz` | Structured XML | CTD downloads explicitly list this file and corresponding XSD: https://ctdbase.org/downloads/ | Validate against CTD XSD when possible; parse with streaming XML parser (`lxml.etree.iterparse`) for memory efficiency. |
| ClinVar VCV | `ClinVarVCVRelease_00-latest.xml.gz` | XML; root `ClinVarVariationRelease` with schema reference | Schema location is declared in-file: `http://ftp.ncbi.nlm.nih.gov/pub/clinvar/xsd_public/ClinVar_VCV_2.6.xsd` | Use streaming XML parsing (`iterparse`) and version-aware schema validation where needed. |
| BioGRID interactions | `BIOGRID-ALL-5.0.255.tab3.zip` | TAB3 tab-delimited interaction table | BioGRID TAB 3.0 spec: https://wiki.thebiogrid.org/doku.php/biogrid_tab_version_3.0 | Unzip and parse as TSV. Skip/strip the first header line beginning with `#`. Keep all TAB3 columns as strings initially; normalize IDs later. |
| STRING protein links | `STRING_protein.links.detailed.v12.0.txt.gz` | Space-delimited text with per-channel scores + `combined_score` | STRING download page (file description) and FAQ (score interpretation): https://string-db.org/cgi/download and https://string-db.org/help/faq/ | Parse as whitespace-delimited table. Important: STRING scores are scaled integers (typically score x 1000), so divide by 1000 if you need 0-1 probabilities. |
| HMDB metabolites | `hmdb_metabolites.zip` -> `hmdb_metabolites.xml` | XML | HMDB download portal: https://hmdb.ca/downloads | Stream XML parsing is recommended (very large XML). Build record-wise extraction (metabolite-by-metabolite) instead of DOM loading whole file. |
| MiMeDB metabolites | `mimedb_metabolites_v2.xml.gz` | XML | (No local schema/docs found in this folder) | Parse as XML with robust null-safe field extraction; keep a versioned parser since element names can evolve. |
| MINT / PSI-MI interaction XML bundle | `pmidMIF30.zip` | PSI-MI XML 3.0 (`entrySet`) | PSI-MI 3.0 XSD (declared in file): https://raw.githubusercontent.com/HUPO-PSI/miXML/master/3.0/src/MIF300.xsd | Parse with namespace-aware XML parser. Validate against MIF300 XSD if strict ingestion is required. |
| BRENDA export | `brenda_2026_1.txt.tar.gz` | Tar-gzipped flat text export | BRENDA download area (general): https://www.brenda-enzymes.org/ | Decompress and parse as flat-file sections/records. Keep parser rule-based (field tags/section delimiters) rather than positional. |
| Virtual Metabolic Human (Recon3D) | `VMH_Recon3D_301.zip` | MATLAB `.mat` model files | VMH/Recon3D project pages (source-specific) | Use MATLAB, or Python `scipy.io.loadmat` / COBRApy-compatible loaders depending on matrix structure. |
| Disbiome export | `disbiome_experiment.txt` | Single-line JSON array of experiment objects | Disbiome platform/API documentation (external) | Use a streaming JSON parser (`ijson`) because file is one huge line (~5.9 MB JSON string in this snapshot). |
| HMDAD export | `HMDAD_data_download.txt` | Tab-delimited table | HMDAD resource pages/publication | Parse as TSV with header; normalize disease and microbe names; treat `PMID` as string to preserve missing/format edge cases. |
| Supplemental package | `Supplementary files.zip` | Mixed formats (`.txt`, `.net`, `.xlsx`, `.tif`) | Paper/journal supplement metadata | Parse each by extension: text as TSV/TXT, `.net` as Pajek network format, `.xlsx` via spreadsheet reader, images as binary assets only. |
| JGI IMG IUIG package | `JGI_IMG_IUIG_download.zip` | ZIP archive, but appears split/spanned or incompatible with built-in ZIP reader | JGI IMG download/export docs | First verify file integrity and whether multipart segments (`.z01`, `.z02`, etc.) are missing. Use 7-Zip or JGI-recommended method before parsing contents. |

## 3) Practical parser recommendations for this folder

- Prefer streaming parsers for very large compressed files: ClinVar XML, CTD XML, STRING links, NCBI genome files.
- Keep identifiers as strings on ingest (TaxID, GeneID, accessions, PMID), then cast selectively.
- For compressed text (`.gz`, `.tar.gz`, `.zip`), parse from streams where possible to avoid temporary multi-hundred-GB expansions.
- For NCBI assemblies, rely on `assembly_summary_refseq.txt` + `ftp_path` as the authoritative index, not directory name parsing alone.
- For WikiPathways GMT, treat column 2 as a description/URL field and columns 3+ as gene members.

## 4) Suggested minimal ingestion order

1. NCBI `assembly_summary_refseq.txt` (index)
2. WikiPathways GMT files
3. BioGRID TAB3 and STRING detailed links
4. CTD/ClinVar XML streams
5. Reactome SQL/graph dump restore in dedicated DB environments
6. Remaining niche/supplemental packages (BRENDA, VMH, JGI, supplemental zip)
