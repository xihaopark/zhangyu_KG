from __future__ import annotations

import csv
import gzip
import json
from pathlib import Path
from typing import Generator

try:
    import isal.igzip_threaded as _igzip_threaded
    def _open_gz(path: Path):
        return _igzip_threaded.open(path, "rt", encoding="utf-8")
except ImportError:
    def _open_gz(path: Path):
        return gzip.open(path, "rt", encoding="utf-8")

from pipeline.schema.canonical import CanonicalEdge, CanonicalNode, Evidence, SourceRef
from pipeline.normalize.ids import stable_edge_id, string_protein_id

BATCH_SIZE     = 10_000
BATCH_SIZE_RAW = 100_000   # larger batches for the fast raw path

_SCORE_COLS = ("neighborhood", "fusion", "cooccurence", "coexpression",
               "experimental", "database", "textmining")

_LABELS_JSON = '["Protein","KGNode"]'
_PRED        = "protein_protein_association"
_DS          = "merged"


def _ordered_pair(left: str, right: str) -> tuple[str, str]:
    return (left, right) if left <= right else (right, left)


def _stream_tsv_raw(
    path: Path,
    sample_every_n: int = 1,
    min_score: int = 0,
    tax_ids: set[str] | None = None,
    target_protein_ids: set[str] | None = None,
    protein_to_name: dict[str, str] | None = None,
) -> Generator[tuple[list[tuple], list[tuple]], None, None]:
    """Fast path: bypass all dataclass/JSON overhead, yield raw SQLite tuples.

    Speedups vs the dataclass path:
    - csv.reader (indexed) instead of DictReader (per-row dict allocation)
    - pre-built f-string JSON instead of json.dumps on dataclass objects
    - 10× larger batch size → fewer generator yields and executemany calls
    - caller drops edge indexes before calling this and rebuilds after
    - no SHA-256 per edge: STRING pairs are unique by (p1, p2), so we use a
      direct string ID which is both faster and still collision-free
    - min_score early-exit skips the expensive work for low-confidence pairs

    target_protein_ids: raw STRING IDs (e.g. "511145.b0001") — keep edges
      where at least one protein is in this set.  None = no filter.
    protein_to_name: raw STRING ID → preferred gene name — populates the
      name column in kg_nodes when provided.
    """
    opener = _open_gz(path) if path.suffix == ".gz" else path.open(encoding="utf-8")
    scanned = accepted = 0
    with opener as f:
        reader  = csv.reader(f, delimiter=" ")
        header  = next(reader)
        col     = {h: i for i, h in enumerate(header)}

        c_p1  = col["protein1"];    c_p2  = col["protein2"]
        c_nb  = col["neighborhood"]; c_fu  = col["fusion"]
        c_oc  = col["cooccurence"];  c_cx  = col["coexpression"]
        c_ex  = col["experimental"]; c_db  = col["database"]
        c_tm  = col["textmining"];   c_cs  = col["combined_score"]

        node_rows: list[tuple] = []
        edge_rows: list[tuple] = []
        seen_ids:  set[str]    = set()
        idx = 0

        for parts in reader:
            if len(parts) <= c_cs:
                continue

            # Apply sampling and score filter as early as possible — before
            # any string allocation — so skipped rows are nearly free.
            if sample_every_n > 1 and idx % sample_every_n != 0:
                idx += 1
                continue

            score_int = int(parts[c_cs])
            if score_int < min_score:
                idx += 1
                continue

            p1  = parts[c_p1];  p2 = parts[c_p2]

            # Tax filter: check tax prefix before any further allocation.
            if tax_ids is not None:
                dot = p1.find(".")
                if dot == -1 or p1[:dot] not in tax_ids:
                    idx += 1
                    continue

            # Gene filter: keep edge only if ≥1 protein is in the target set.
            scanned += 1
            if target_protein_ids is not None:
                if p1 not in target_protein_ids and p2 not in target_protein_ids:
                    idx += 1
                    continue
            accepted += 1

            if scanned % 50_000_000 == 0:
                pct = accepted / scanned * 100 if scanned else 0
                print(
                    f"  [string] scanned {scanned:,}  kept {accepted:,} ({pct:.1f}%)",
                    flush=True,
                )

            p_left, p_right = _ordered_pair(p1, p2)
            id1 = f"string:{p_left}";  id2 = f"string:{p_right}"
            tax = p1[:p1.find(".")] if "." in p1 else None

            for pid, raw in ((id1, p_left), (id2, p_right)):
                if pid not in seen_ids:
                    seen_ids.add(pid)
                    name = protein_to_name.get(raw) if protein_to_name else None
                    source_refs_json = f'[{{"dataset":"string","id":"{raw}"}}]'
                    node_rows.append((
                        pid, "protein", tax, name,
                        _LABELS_JSON, source_refs_json,
                        f'{{"string_protein_id":"{raw}"}}',
                        _DS,
                    ))

            conf = score_int / 1000.0
            # Compact evidence: keep all sub-scores for provenance but use a
            # shorter key layout to reduce per-row string allocation cost.
            ev_json = (
                f'[{{"dataset":"string","source_record_id":"{p_left}|{p_right}",'
                f'"score":{conf},'
                f'"nb":{parts[c_nb]},"fu":{parts[c_fu]},'
                f'"oc":{parts[c_oc]},"cx":{parts[c_cx]},'
                f'"ex":{parts[c_ex]},"db":{parts[c_db]},'
                f'"tm":{parts[c_tm]}}}]'
            )
            edge_id = f"string:{p_left}:{p_right}"
            edge_rows.append((
                edge_id, id1, _PRED, id2, tax, 0, conf,
                ev_json,
                None,   # combined_score_raw redundant — already in ev_json as score
                _DS,
            ))
            idx += 1

            if len(edge_rows) >= BATCH_SIZE_RAW:
                yield node_rows, edge_rows
                node_rows, edge_rows = [], []
                seen_ids.clear()

        if node_rows or edge_rows:
            yield node_rows, edge_rows


def _row_to_records(row: dict, source_record_id: str) -> tuple[list[CanonicalNode], list[CanonicalEdge]]:
    p1 = str(row.get("protein1", "")).strip()
    p2 = str(row.get("protein2", "")).strip()
    if not p1 or not p2:
        return [], []

    p_left, p_right = _ordered_pair(p1, p2)
    id1 = string_protein_id(p_left)
    id2 = string_protein_id(p_right)
    tax = p_left.split(".", 1)[0] if "." in p_left else None
    nodes = [
        CanonicalNode(
            id=id1, entity_type="protein", tax_id=tax, name=None,
            labels=["Protein", "KGNode"],
            source_refs=[SourceRef("string", p_left)],
            properties={"string_protein_id": p_left},
        ),
        CanonicalNode(
            id=id2, entity_type="protein", tax_id=tax, name=None,
            labels=["Protein", "KGNode"],
            source_refs=[SourceRef("string", p_right)],
            properties={"string_protein_id": p_right},
        ),
    ]

    score = row.get("combined_score")
    conf = None
    if score is not None and str(score).strip():
        try:
            conf = int(str(score)) / 1000.0
        except ValueError:
            pass
    ev = Evidence(
        dataset="string",
        source_record_id=source_record_id,
        score=conf,
        extra={k: row[k] for k in row if k not in ("protein1", "protein2", "combined_score")},
    )
    edge = CanonicalEdge(
        id=stable_edge_id(["protein_protein_association", id1, id2, "string"]),
        subject_id=id1,
        predicate="protein_protein_association",
        object_id=id2,
        tax_id=tax,
        confidence=conf,
        evidence=[ev],
        properties={"combined_score_raw": str(score) if score is not None else None},
    )
    return nodes, [edge]


def _stream_tsv(
    path: Path,
    cfg: dict,
) -> Generator[tuple[list[CanonicalNode], list[CanonicalEdge]], None, None]:
    opener = _open_gz(path) if path.suffix == ".gz" else path.open(encoding="utf-8")
    min_score = int(cfg.get("min_score", 0))
    raw_tax = cfg.get("tax_ids")
    tax_ids: set[str] | None = set(str(t) for t in raw_tax) if raw_tax else None
    target_protein_ids: set[str] | None = cfg.get("_target_protein_ids")

    with opener as f:
        reader = csv.DictReader(f, delimiter=" ")
        batch_nodes: dict[str, CanonicalNode] = {}
        batch_edges: list[CanonicalEdge] = []
        for idx, row in enumerate(reader):
            try:
                score_int = int(str(row.get("combined_score") or "0"))
            except ValueError:
                score_int = 0
            if score_int < min_score:
                continue

            p1 = str(row.get("protein1", "")).strip()
            p2 = str(row.get("protein2", "")).strip()
            if tax_ids is not None:
                tax = p1.split(".", 1)[0] if "." in p1 else None
                if tax not in tax_ids:
                    continue
            if target_protein_ids is not None and p1 not in target_protein_ids and p2 not in target_protein_ids:
                continue

            nodes, edges = _row_to_records(row, f"{p1}|{p2}" if p1 and p2 else str(idx))
            for node in nodes:
                batch_nodes.setdefault(node.id, node)
            batch_edges.extend(edges)
            if len(batch_edges) >= BATCH_SIZE:
                yield list(batch_nodes.values()), batch_edges
                batch_nodes, batch_edges = {}, []

        if batch_nodes or batch_edges:
            yield list(batch_nodes.values()), batch_edges


def load_string_raw(path: Path, cfg: dict) -> Generator[tuple[list[tuple], list[tuple]], None, None]:
    """Raw-tuple generator for the native STRING format (non-JSON). Use with upsert_raw_batch."""
    frac = float(cfg.get("sample_fraction", 1.0))
    sample_every_n = max(1, round(1.0 / frac)) if frac < 1.0 else 1
    min_score = int(cfg.get("min_score", 0))
    raw_tax = cfg.get("tax_ids")
    tax_ids: set[str] | None = set(str(t) for t in raw_tax) if raw_tax else None
    target_protein_ids: set[str] | None = cfg.get("_target_protein_ids")
    protein_to_name: dict[str, str] | None = cfg.get("_protein_to_name")

    if sample_every_n > 1:
        print(f"[string] sampling 1-in-{sample_every_n} rows (~{frac*100:.0f}%)", flush=True)
    if min_score > 0:
        print(f"[string] min_score filter: combined_score >= {min_score}", flush=True)
    if tax_ids:
        print(f"[string] tax_id filter: {sorted(tax_ids)}", flush=True)
    if target_protein_ids is not None:
        print(f"[string] gene filter: {len(target_protein_ids):,} target proteins", flush=True)
    yield from _stream_tsv_raw(
        path,
        sample_every_n=sample_every_n,
        min_score=min_score,
        tax_ids=tax_ids,
        target_protein_ids=target_protein_ids,
        protein_to_name=protein_to_name,
    )


def load_string(
    path: Path, cfg: dict
) -> Generator[tuple[list[CanonicalNode], list[CanonicalEdge]], None, None]:
    fmt = cfg.get("format", "json_array")
    if fmt == "json_array":
        data = json.loads(path.read_text(encoding="utf-8"))
        nodes: dict[str, CanonicalNode] = {}
        edges: list[CanonicalEdge] = []
        for idx, row in enumerate(data):
            ns, es = _row_to_records(row, str(idx))
            for node in ns:
                nodes.setdefault(node.id, node)
            edges.extend(es)
        yield list(nodes.values()), edges
    else:
        yield from _stream_tsv(path, cfg)
