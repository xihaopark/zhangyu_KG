#!/usr/bin/env python3
"""
Estimate what fraction of STRING edges involve genes from the pathogenic CSV.

Two-level analysis on a 1%-sample of the 190 GB STRING file:
  Organism level  – taxid of STRING protein matches a CSV microbe
  Gene level      – protein's preferred_name matches a CSV gene symbol

How it works:
  1. Parse CSV → unique gene names + microbe species names
  2. Query NCBI Taxonomy API to get taxids for each species name
  3. For each resolved taxid, download STRING's small per-organism
     protein.info file (~1-10 MB each) from stringdb-downloads.org
     and build a protein_id → gene_name lookup
  4. Stream every 100th row of the STRING links file (~1.9 GB read)
  5. Report match rates and extrapolate to full 2.37 B edges

Runtime: ~10-20 min (mostly taxid API calls + 1% STRING scan).
"""

from __future__ import annotations

import csv
import gzip
import json
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

# ── Paths ────────────────────────────────────────────────────────────────────
CSV_PATH    = Path("G:/bio_data_collection/Extract_evi/final_cleaned_csv"
                   "/Pathogenic_gse_1768469198_fixed_fixed.csv")
STRING_PATH = Path("H:/Bio data/Databases/STRING_protein.links.detailed.v12.0.txt.gz")
CACHE_DIR   = Path("H:/Bio data/Databases/_string_info_cache")

SAMPLE_EVERY = 100          # keep 1 in 100 rows → 1% sample
MIN_SCORE    = 500          # only count edges we'd actually keep
NCBI_DELAY   = 0.35         # seconds between Entrez calls (~3/sec rate limit)

ENTREZ_BASE  = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
STRING_INFO  = ("https://stringdb-downloads.org/download/"
                "protein.info.v12.0/{taxid}.protein.info.v12.0.txt.gz")

# ── Step 1: parse CSV ─────────────────────────────────────────────────────────
def read_csv_entities(path: Path) -> tuple[set[str], list[str]]:
    genes:   set[str]  = set()
    microbes: set[str] = set()
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            for g in (row.get("gene") or "").split(";"):
                g = g.strip()
                if g:
                    genes.add(g.lower())
            for m in (row.get("microbe") or "").split(";"):
                m = m.strip()
                if m:
                    microbes.add(m)
    return genes, sorted(microbes)


# ── Step 2: NCBI Taxonomy lookups ────────────────────────────────────────────
def _entrez_get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=15) as r:
        return json.loads(r.read())


def get_taxids(species_names: list[str]) -> dict[str, str]:
    """Map species name → NCBI taxid (string). Skips names that don't resolve."""
    result: dict[str, str] = {}
    total = len(species_names)
    for i, name in enumerate(species_names):
        try:
            term    = urllib.parse.quote(f'"{name}"[ORGN]')
            url     = f"{ENTREZ_BASE}esearch.fcgi?db=taxonomy&term={term}&retmode=json&retmax=1"
            data    = _entrez_get(url)
            ids     = data.get("esearchresult", {}).get("idlist", [])
            if ids:
                result[name] = ids[0]
        except Exception:
            pass
        if (i + 1) % 100 == 0 or (i + 1) == total:
            found = len(result)
            print(f"  taxid lookup: {i+1}/{total} queried  {found} resolved", flush=True)
        time.sleep(NCBI_DELAY)
    return result


# ── Step 3: STRING protein.info per organism ──────────────────────────────────
def load_protein_info(taxid: str, cache_dir: Path) -> dict[str, str]:
    """Return {string_protein_id: preferred_gene_name_lower} for one taxid.

    Downloads and caches the per-organism file if not already present.
    Returns {} if STRING doesn't have data for this taxid.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    local = cache_dir / f"{taxid}.protein.info.v12.0.txt.gz"

    if not local.exists():
        url = STRING_INFO.format(taxid=taxid)
        try:
            urllib.request.urlretrieve(url, local)
        except Exception as exc:
            # 404 = organism not in STRING
            if local.exists():
                local.unlink()
            return {}

    mapping: dict[str, str] = {}
    try:
        with gzip.open(local, "rt", encoding="utf-8") as f:
            next(f)   # skip header line
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= 2:
                    # columns: string_protein_id  preferred_name  protein_size  annotation
                    mapping[parts[0]] = parts[1].lower()
    except Exception:
        pass
    return mapping


# ── Step 4: scan STRING sample ────────────────────────────────────────────────
def scan_string_sample(
    path: Path,
    target_taxids: set[str],
    target_proteins: set[str],   # protein IDs whose gene is in CSV
    sample_every: int,
    min_score: int,
) -> dict:
    """Stream every `sample_every`-th row, count taxid and gene matches."""
    try:
        import isal.igzip as _ig
        opener = lambda p: _ig.open(p, "rt", encoding="utf-8")
    except ImportError:
        opener = lambda p: gzip.open(p, "rt", encoding="utf-8")

    total = taxid_any = gene_any = gene_both = 0
    taxid_counts: Counter = Counter()

    t0 = time.monotonic()
    with opener(path) as f:
        reader  = csv.reader(f, delimiter=" ")
        header  = next(reader)
        col     = {h: i for i, h in enumerate(header)}
        c_p1    = col["protein1"];   c_p2 = col["protein2"]
        c_cs    = col["combined_score"]

        for raw_idx, parts in enumerate(reader):
            if raw_idx % sample_every != 0:
                continue
            if len(parts) <= c_cs:
                continue
            if int(parts[c_cs]) < min_score:
                continue

            total += 1
            p1, p2 = parts[c_p1], parts[c_p2]
            t1, t2 = p1.split(".")[0], p2.split(".")[0]

            taxid_counts[t1] += 1

            t_match = (t1 in target_taxids) or (t2 in target_taxids)
            g1      = p1 in target_proteins
            g2      = p2 in target_proteins

            if t_match:
                taxid_any += 1
            if g1 or g2:
                gene_any += 1
            if g1 and g2:
                gene_both += 1

            if total % 200_000 == 0:
                elapsed = time.monotonic() - t0
                print(f"  sampled {total:,} rows  {elapsed/60:.1f} min", flush=True)

    return {
        "sampled":     total,
        "taxid_any":   taxid_any,
        "gene_any":    gene_any,
        "gene_both":   gene_both,
        "taxid_counts": taxid_counts,
    }


# ── Main ──────────────────────────────────────────────────────────────────────
def main() -> None:
    # 1. Parse CSV
    print("Reading CSV…", flush=True)
    csv_genes, microbe_names = read_csv_entities(CSV_PATH)
    print(f"  {len(csv_genes):,} unique gene names  |  {len(microbe_names):,} unique microbe names")

    # 2. Resolve taxids
    print(f"\nQuerying NCBI Taxonomy for {len(microbe_names):,} microbe names…", flush=True)
    taxid_map  = get_taxids(microbe_names)           # name → taxid str
    target_taxids = set(taxid_map.values())
    print(f"  resolved {len(target_taxids):,} unique taxids from {len(taxid_map):,} species names")
    # Show a few examples
    for name, tid in list(taxid_map.items())[:5]:
        print(f"    {name!r} → {tid}")

    # 3. Download protein.info per taxid and build gene-level lookup
    print(f"\nDownloading STRING protein.info for {len(target_taxids):,} organisms…", flush=True)
    protein_to_gene: dict[str, str] = {}   # string_protein_id → gene_name_lower
    found_in_string = 0
    for i, taxid in enumerate(sorted(target_taxids)):
        info = load_protein_info(taxid, CACHE_DIR)
        if info:
            protein_to_gene.update(info)
            found_in_string += 1
        if (i + 1) % 20 == 0 or (i + 1) == len(target_taxids):
            print(f"  {i+1}/{len(target_taxids)} taxids  |  {found_in_string} found in STRING  "
                  f"| {len(protein_to_gene):,} proteins loaded", flush=True)

    # Build the set of protein IDs whose gene name matches the CSV
    target_proteins = {
        pid
        for pid, gene in protein_to_gene.items()
        if gene in csv_genes
    }
    print(f"\nTarget proteins (gene in CSV): {len(target_proteins):,}")
    print(f"Total proteins across target organisms: {len(protein_to_gene):,}")
    if protein_to_gene:
        pct_gene = len(target_proteins) / len(protein_to_gene) * 100
        print(f"Gene match rate within target orgs: {pct_gene:.1f}%")

    # 4. Scan STRING sample
    print(f"\nScanning STRING (every {SAMPLE_EVERY}th row, score≥{MIN_SCORE})…", flush=True)
    print(f"  File: {STRING_PATH}", flush=True)
    stats = scan_string_sample(
        STRING_PATH, target_taxids, target_proteins,
        SAMPLE_EVERY, MIN_SCORE,
    )

    # 5. Report
    s   = stats["sampled"]
    ta  = stats["taxid_any"]
    ga  = stats["gene_any"]
    gb  = stats["gene_both"]

    print("\n" + "=" * 60)
    print("RESULTS (1% sample, extrapolated to full dataset)")
    print("=" * 60)
    print(f"Sampled rows (score≥{MIN_SCORE}): {s:,}")
    print()
    print("Organism-level (taxid in CSV microbe list):")
    print(f"  At least one protein from target org:  {ta:,} / {s:,}  = {ta/s*100:.2f}%")
    print()
    print("Gene-level (protein's preferred_name in CSV gene list):")
    print(f"  At least one protein is a CSV gene:    {ga:,} / {s:,}  = {ga/s*100:.2f}%")
    print(f"  Both proteins are CSV genes:            {gb:,} / {s:,}  = {gb/s*100:.2f}%")
    print()

    # Extrapolate to full 2.37B edge DB
    full_edges = 2_376_923_315
    print(f"Extrapolated to full DB ({full_edges:,} edges):")
    if s > 0:
        print(f"  Organism-level (≥1 match): ~{int(ta/s*full_edges):,} edges")
        print(f"  Gene-level (≥1 match):     ~{int(ga/s*full_edges):,} edges")
        print(f"  Gene-level (both match):   ~{int(gb/s*full_edges):,} edges")

    print()
    print("Top taxids in sampled STRING data:")
    for taxid, cnt in stats["taxid_counts"].most_common(10):
        in_csv = "✓" if taxid in target_taxids else " "
        print(f"  [{in_csv}] taxid {taxid:>8}  {cnt:>8,} sampled rows")

    print()
    print(f"Organisms found in STRING: {found_in_string} / {len(target_taxids)}")
    print(f"Protein info cached at: {CACHE_DIR}")


if __name__ == "__main__":
    main()
