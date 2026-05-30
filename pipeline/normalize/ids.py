from __future__ import annotations

import hashlib
import re


def slug_text(s: str, max_len: int = 120) -> str:
    s = s.strip().lower()
    s = re.sub(r"[^a-z0-9]+", "_", s)
    s = s.strip("_")
    return s[:max_len] if s else "unknown"


def ncbi_gene_id(gene_id: str | int) -> str:
    return f"ncbi_gene:{int(gene_id)}"


def gene_symbol_id(symbol: str) -> str:
    return f"gene_symbol:{slug_text(symbol)}"


def string_protein_id(protein: str) -> str:
    return f"string:{protein}"


def hmdb_metabolite_id(accession: str) -> str:
    return f"hmdb:{accession.strip().upper()}"


def mesh_chemical_id(mesh_id: str) -> str:
    mesh = mesh_id.strip()
    if mesh.upper().startswith("MESH:"):
        mesh = mesh.split(":", 1)[1]
    return f"mesh:{mesh.upper()}"


def text_metabolite_id(name: str) -> str:
    return f"text_metabolite:{slug_text(name)}"


def wikipathways_id(wp_code: str) -> str:
    # wp_code like WP1221
    return f"wikipathways:{wp_code.upper()}"


def text_disease_id(name: str) -> str:
    return f"text_disease:{slug_text(name)}"


def text_microbe_id(name: str) -> str:
    return f"text_microbe:{slug_text(name)}"


def meddra_id(mid: str | int) -> str:
    return f"meddra:{int(mid)}"


def ncbi_taxon_id(tax: str | int) -> str:
    return f"ncbi_taxon:{int(tax)}"


def pubmed_id(pmid: str | int) -> str:
    p = str(pmid).strip()
    if p.upper().startswith("PUBMED:"):
        p = p.split(":", 1)[1].strip()
    return f"pubmed:{p}"


def stable_edge_id(parts: list[str]) -> str:
    h = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]
    return f"edge:{h}"


def parse_wikipathways_set_name(set_name: str) -> tuple[str | None, str | None]:
    """Return (wp_code, species_label) from GMT set_name."""
    # e.g. Heme biosynthesis%WikiPathways_20260310%WP1221%Anopheles gambiae
    parts = set_name.split("%")
    m = re.search(r"(WP\d+)", set_name, re.I)
    wp = m.group(1).upper() if m else None
    species = parts[-1].strip() if len(parts) >= 1 else None
    return wp, species or None


def parse_biogrid_pmid(publication_source: str) -> str | None:
    s = publication_source.strip()
    if s.upper().startswith("PUBMED:"):
        return s.split(":", 1)[1].strip()
    return None
