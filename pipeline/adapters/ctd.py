from __future__ import annotations

import gzip
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO, Generator

from pipeline.normalize.ids import mesh_chemical_id, ncbi_gene_id, pubmed_id, stable_edge_id, text_metabolite_id
from pipeline.schema.canonical import CanonicalEdge, CanonicalNode, Evidence, SourceRef

BATCH_SIZE = 10_000


@contextmanager
def _open_xml(path: Path):
    if path.suffix == ".gz":
        with gzip.open(path, "rb") as f:
            yield f
    else:
        with path.open("rb") as f:
            yield f


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _direct_child(elem: ET.Element, name: str) -> ET.Element | None:
    for child in list(elem):
        if _local(child.tag) == name:
            return child
    return None


def _actor_id(actor: ET.Element) -> str:
    return (actor.attrib.get("id") or "").strip()


def _actor_text(actor: ET.Element) -> str:
    return (actor.text or "").strip()


def _gene_candidates(actor: ET.Element) -> set[str]:
    actor_id = _actor_id(actor)
    values = {_actor_text(actor).lower(), actor_id.lower()}
    if actor_id.upper().startswith("GENE:"):
        values.add(actor_id.split(":", 1)[1].lower())
    values.discard("")
    return values


def _chemical_candidates(actor: ET.Element) -> set[str]:
    actor_id = _actor_id(actor)
    values = {_actor_text(actor).lower(), actor_id.lower()}
    if ":" in actor_id:
        values.add(actor_id.split(":", 1)[1].lower())
    values.discard("")
    return values


def _passes_filter(
    chemicals: list[ET.Element],
    genes: list[ET.Element],
    target_genes: set[str] | None,
    target_metabolites: set[str] | None,
) -> bool:
    if target_genes is None and target_metabolites is None:
        return True

    gene_hit = bool(
        target_genes is not None
        and any(_gene_candidates(gene) & target_genes for gene in genes)
    )
    metabolite_hit = bool(
        target_metabolites is not None
        and any(_chemical_candidates(chemical) & target_metabolites for chemical in chemicals)
    )
    return gene_hit or metabolite_hit


def _chemical_node_id(actor: ET.Element) -> str:
    actor_id = _actor_id(actor)
    if actor_id.upper().startswith("MESH:"):
        return mesh_chemical_id(actor_id)
    return text_metabolite_id(_actor_text(actor) or actor_id or "unknown")


def _gene_node_id(actor: ET.Element) -> str | None:
    actor_id = _actor_id(actor)
    if actor_id.upper().startswith("GENE:"):
        try:
            return ncbi_gene_id(actor_id.split(":", 1)[1])
        except ValueError:
            return None
    return None


def _predicate_for_action(action_text: str | None, action_code: str | None) -> str:
    action = (action_text or "").lower()
    code = (action_code or "").lower()
    if "expression" in action or code == "exp":
        return "chemical_affects_gene_expression"
    if "methylation" in action or code == "myl":
        return "chemical_affects_gene_methylation"
    return "chemical_gene_interaction"


def _direction_for_action(action_text: str | None) -> str | None:
    action = (action_text or "").lower()
    if "decreased" in action or "decrease" in action:
        return "decreased"
    if "increased" in action or "increase" in action:
        return "increased"
    return None


def _record_to_graph(
    elem: ET.Element,
    target_genes: set[str] | None,
    target_metabolites: set[str] | None,
) -> tuple[list[CanonicalNode], list[CanonicalEdge]]:
    rec_id = elem.attrib.get("id") or "unknown"
    actors = [actor for actor in elem.iter() if _local(actor.tag) == "actor"]
    chemicals = [actor for actor in actors if actor.attrib.get("type") == "chemical"]
    genes = [actor for actor in actors if actor.attrib.get("type") == "gene"]
    if not chemicals or not genes:
        return [], []
    if not _passes_filter(chemicals, genes, target_genes, target_metabolites):
        return [], []

    taxon = _direct_child(elem, "taxon")
    tax_id = taxon.attrib.get("id") if taxon is not None else None
    reference = _direct_child(elem, "reference")
    pmid = reference.attrib.get("pmid") if reference is not None else None
    axn = _direct_child(elem, "axn")
    action_text = (axn.text or "").strip() if axn is not None else None
    action_code = axn.attrib.get("code") if axn is not None else None
    predicate = _predicate_for_action(action_text, action_code)
    action_direction = _direction_for_action(action_text)
    source_ref = SourceRef("ctd", rec_id)

    nodes: dict[str, CanonicalNode] = {}
    edges: list[CanonicalEdge] = []
    if pmid:
        pid = pubmed_id(pmid)
        nodes[pid] = CanonicalNode(
            id=pid,
            entity_type="publication",
            tax_id=None,
            name=f"PMID:{pmid}",
            labels=["Publication", "KGNode"],
            source_refs=[source_ref],
            properties={"pmid": pmid},
        )
    for chemical in chemicals:
        chemical_id = _chemical_node_id(chemical)
        if chemical_id not in nodes:
            nodes[chemical_id] = CanonicalNode(
                id=chemical_id,
                entity_type="chemical",
                tax_id=None,
                name=_actor_text(chemical) or None,
                labels=["Chemical", "KGNode"],
                source_refs=[source_ref],
                properties={"ctd_actor_id": _actor_id(chemical) or None},
            )

        for gene in genes:
            gene_id = _gene_node_id(gene)
            if gene_id is None:
                continue
            gene_name = _actor_text(gene) or None
            if gene_id not in nodes:
                nodes[gene_id] = CanonicalNode(
                    id=gene_id,
                    entity_type="gene",
                    tax_id=tax_id,
                    name=gene_name,
                    labels=["Gene", "KGNode"],
                    source_refs=[source_ref],
                    properties={
                        "entrez_gene_id": _actor_id(gene).split(":", 1)[1],
                        "gene_symbol": gene_name,
                    },
                )

            ev = Evidence(
                dataset="ctd",
                source_record_id=rec_id,
                pmid=pmid,
                method=action_code,
                extra={
                    "action": action_text,
                    "action_direction": action_direction,
                    "source_predicate": "chemical_gene_interaction",
                    "degreecode": axn.attrib.get("degreecode") if axn is not None else None,
                    "gene_form": gene.attrib.get("form"),
                    "chemical_form": chemical.attrib.get("form"),
                },
            )
            edges.append(
                CanonicalEdge(
                    id=stable_edge_id(
                        [predicate, chemical_id, gene_id, rec_id, "ctd"]
                    ),
                    subject_id=chemical_id,
                    predicate=predicate,
                    object_id=gene_id,
                    tax_id=tax_id,
                    evidence=[ev],
                    properties={
                        "action": action_text,
                        "action_direction": action_direction,
                        "source_predicate": "chemical_gene_interaction",
                    },
                )
            )
            if pmid:
                pid = pubmed_id(pmid)
                edges.append(
                    CanonicalEdge(
                        id=stable_edge_id(["literature_reference", chemical_id, pid, rec_id]),
                        subject_id=chemical_id,
                        predicate="literature_reference",
                        object_id=pid,
                        tax_id=None,
                        evidence=[ev],
                    )
                )
                edges.append(
                    CanonicalEdge(
                        id=stable_edge_id(["literature_reference", gene_id, pid, rec_id]),
                        subject_id=gene_id,
                        predicate="literature_reference",
                        object_id=pid,
                        tax_id=None,
                        evidence=[ev],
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
        if _local(elem.tag) != "ixn":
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


def load_ctd(
    path: Path, cfg: dict
) -> Generator[tuple[list[CanonicalNode], list[CanonicalEdge]], None, None]:
    target_genes: set[str] | None = cfg.get("_target_genes")
    target_metabolites: set[str] | None = cfg.get("_target_metabolites")
    if target_genes is not None and target_metabolites is not None:
        raise ValueError("CTD accepts only one filter field at a time")
    if target_genes is not None or target_metabolites is not None:
        field = "gene" if target_genes is not None else "metabolite"
        count = len(target_genes or target_metabolites or set())
        print(
            f"[ctd] {field} filter: {count:,} targets",
            flush=True,
        )
    with _open_xml(path) as f:
        yield from _stream_records(f, target_genes, target_metabolites)
