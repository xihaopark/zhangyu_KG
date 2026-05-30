from __future__ import annotations

import gzip
import zipfile
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO, Generator

from pipeline.normalize.ids import (
    gene_symbol_id,
    hmdb_metabolite_id,
    stable_edge_id,
    text_metabolite_id,
)
from pipeline.schema.canonical import CanonicalEdge, CanonicalNode, Evidence, SourceRef

BATCH_SIZE = 2_000


@contextmanager
def _open_xml(path: Path):
    if path.suffix == ".gz":
        with gzip.open(path, "rb") as f:
            yield f
    elif path.suffix == ".zip":
        with zipfile.ZipFile(path) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".xml")]
            if not names:
                raise FileNotFoundError(f"No XML member found in {path}")
            with zf.open(names[0]) as f:
                yield f
    else:
        with path.open("rb") as f:
            yield f


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _children(elem: ET.Element, name: str) -> list[ET.Element]:
    return [child for child in list(elem) if _local(child.tag) == name]


def _first_text(elem: ET.Element, name: str) -> str | None:
    for child in list(elem):
        if _local(child.tag) == name and child.text:
            text = child.text.strip()
            return text or None
    return None


def _nested_texts(elem: ET.Element, parent_name: str, child_name: str) -> list[str]:
    values: list[str] = []
    for parent in _children(elem, parent_name):
        for child in _children(parent, child_name):
            if child.text and child.text.strip():
                values.append(child.text.strip())
    return values


def _protein_associations(elem: ET.Element) -> list[dict[str, str]]:
    proteins: list[dict[str, str]] = []
    for parent in _children(elem, "protein_associations"):
        for protein in _children(parent, "protein"):
            record = {
                "protein_accession": _first_text(protein, "protein_accession") or "",
                "name": _first_text(protein, "name") or "",
                "uniprot_id": _first_text(protein, "uniprot_id") or "",
                "gene_name": _first_text(protein, "gene_name") or "",
                "protein_type": _first_text(protein, "protein_type") or "",
            }
            if record["gene_name"] or record["uniprot_id"]:
                proteins.append(record)
    return proteins


def _candidate_metabolite_terms(
    accession: str | None,
    name: str | None,
    synonyms: list[str],
    secondary_accessions: list[str],
    inchikey: str | None,
) -> set[str]:
    terms = {v.lower() for v in [accession, name, inchikey] if v}
    terms.update(v.lower() for v in synonyms if v)
    terms.update(v.lower() for v in secondary_accessions if v)
    return terms


def _passes_filter(
    metabolite_terms: set[str],
    proteins: list[dict[str, str]],
    target_genes: set[str] | None,
    target_metabolites: set[str] | None,
) -> bool:
    if target_genes is None and target_metabolites is None:
        return True

    metabolite_hit = bool(target_metabolites is not None and metabolite_terms & target_metabolites)
    gene_hit = False
    if target_genes is not None:
        gene_hit = any((protein.get("gene_name") or "").lower() in target_genes for protein in proteins)
    return metabolite_hit or gene_hit


def _record_to_graph(
    elem: ET.Element,
    target_genes: set[str] | None,
    target_metabolites: set[str] | None,
) -> tuple[list[CanonicalNode], list[CanonicalEdge]]:
    accession = _first_text(elem, "accession")
    name = _first_text(elem, "name")
    if not accession and not name:
        return [], []

    synonyms = _nested_texts(elem, "synonyms", "synonym")
    secondary_accessions = _nested_texts(elem, "secondary_accessions", "accession")
    inchikey = _first_text(elem, "inchikey")
    proteins = _protein_associations(elem)
    metabolite_terms = _candidate_metabolite_terms(
        accession, name, synonyms, secondary_accessions, inchikey
    )
    if not _passes_filter(metabolite_terms, proteins, target_genes, target_metabolites):
        return [], []

    rec_id = accession or (name or "unknown")
    metabolite_id = hmdb_metabolite_id(accession) if accession else text_metabolite_id(name or "unknown")
    source_ref = SourceRef("hmdb", rec_id)
    metabolite = CanonicalNode(
        id=metabolite_id,
        entity_type="metabolite",
        tax_id=None,
        name=name,
        labels=["Metabolite", "KGNode"],
        source_refs=[source_ref],
        properties={
            "hmdb_accession": accession,
            "secondary_accessions": secondary_accessions,
            "synonyms": synonyms[:25],
            "chemical_formula": _first_text(elem, "chemical_formula"),
            "inchikey": inchikey,
            "inchi": _first_text(elem, "inchi"),
            "smiles": _first_text(elem, "smiles"),
            "status": _first_text(elem, "status"),
        },
    )

    nodes: dict[str, CanonicalNode] = {metabolite.id: metabolite}
    edges: list[CanonicalEdge] = []
    for protein in proteins:
        gene_name = protein.get("gene_name") or ""
        if not gene_name:
            continue
        if target_genes is not None and gene_name.lower() not in target_genes and not (metabolite_terms & (target_metabolites or set())):
            continue

        gene_id = gene_symbol_id(gene_name)
        if gene_id not in nodes:
            nodes[gene_id] = CanonicalNode(
                id=gene_id,
                entity_type="gene",
                tax_id="9606",
                name=gene_name,
                labels=["Gene", "KGNode"],
                source_refs=[source_ref],
                properties={"gene_symbol": gene_name, "uniprot_id": protein.get("uniprot_id") or None},
            )

        ev = Evidence(
            dataset="hmdb",
            source_record_id=rec_id,
            extra={
                "protein_accession": protein.get("protein_accession") or None,
                "protein_name": protein.get("name") or None,
                "uniprot_id": protein.get("uniprot_id") or None,
                "gene_symbol": gene_name,
                "protein_type": protein.get("protein_type") or None,
                "assertion_level": "protein_annotation",
            },
        )
        edges.append(
            CanonicalEdge(
                id=stable_edge_id(["metabolite_protein_association", metabolite_id, gene_id, rec_id, "hmdb"]),
                subject_id=metabolite_id,
                predicate="metabolite_protein_association",
                object_id=gene_id,
                tax_id="9606",
                evidence=[ev],
                properties={
                    "assertion_level": "protein_annotation",
                    "uniprot_id": protein.get("uniprot_id") or None,
                    "gene_symbol": gene_name,
                },
            )
        )

    return list(nodes.values()), edges


def _stream_records(
    fh: BinaryIO,
    target_genes: set[str] | None,
    target_metabolites: set[str] | None,
) -> Generator[tuple[list[CanonicalNode], list[CanonicalEdge]], None, None]:
    batch_nodes: dict[str, CanonicalNode] = {}
    batch_edges: list[CanonicalEdge] = []
    for _event, elem in ET.iterparse(fh, events=("end",)):
        if _local(elem.tag) != "metabolite":
            continue

        nodes, edges = _record_to_graph(elem, target_genes, target_metabolites)
        for node in nodes:
            batch_nodes.setdefault(node.id, node)
        batch_edges.extend(edges)
        elem.clear()

        if len(batch_nodes) + len(batch_edges) >= BATCH_SIZE:
            yield list(batch_nodes.values()), batch_edges
            batch_nodes, batch_edges = {}, []

    if batch_nodes or batch_edges:
        yield list(batch_nodes.values()), batch_edges


def load_hmdb(
    path: Path, cfg: dict
) -> Generator[tuple[list[CanonicalNode], list[CanonicalEdge]], None, None]:
    target_genes: set[str] | None = cfg.get("_target_genes")
    target_metabolites: set[str] | None = cfg.get("_target_metabolites")
    if target_genes is not None and target_metabolites is not None:
        raise ValueError("HMDB accepts only one filter field at a time")
    if target_genes is not None or target_metabolites is not None:
        field = "gene" if target_genes is not None else "metabolite"
        count = len(target_genes or target_metabolites or set())
        print(
            f"[hmdb] {field} filter: {count:,} targets",
            flush=True,
        )
    with _open_xml(path) as f:
        yield from _stream_records(f, target_genes, target_metabolites)
