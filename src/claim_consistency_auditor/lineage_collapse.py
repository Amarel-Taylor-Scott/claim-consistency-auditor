"""Deterministic lineage collapse and shingle clustering yielding effective independent source counts."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Iterable, Mapping

from .grid_runtime import NodeGrid, sha256_hex
from .schema import SourceRecord, canonicalize_text, tokenize_normalized


class _DisjointSet:
    """Deterministic union-find structure preferring lexicographically smallest root."""

    def __init__(self, items: Iterable[str]) -> None:
        self._parent = {item: item for item in items}

    def find(self, item: str) -> str:
        root = item
        while self._parent[root] != root:
            root = self._parent[root]
        curr = item
        while self._parent[curr] != root:
            nxt = self._parent[curr]
            self._parent[curr] = root
            curr = nxt
        return root

    def union(self, left: str, right: str) -> None:
        root_left = self.find(left)
        root_right = self.find(right)
        if root_left == root_right:
            return
        if root_left < root_right:
            self._parent[root_right] = root_left
        else:
            self._parent[root_left] = root_right


def build_word_shingles(
    tokens: list[str],
    width: int,
    min_tokens: int,
) -> frozenset[tuple[str, ...]]:
    """Build deterministic word shingle sets from normalized tokens."""
    token_count = len(tokens)
    if token_count < min_tokens:
        return frozenset()
    if token_count < width:
        return frozenset({tuple(tokens)})
    end_limit = token_count - width + 1
    return frozenset(tuple(tokens[idx : idx + width]) for idx in range(end_limit))


def jaccard_similarity(left: frozenset[Any], right: frozenset[Any]) -> Decimal:
    """Compute exact Decimal Jaccard similarity between two sets."""
    if not left and not right:
        return Decimal(0)
    union_size = len(left | right)
    if union_size == 0:
        return Decimal(0)
    inter_size = len(left & right)
    return Decimal(inter_size) / Decimal(union_size)


def _resolve_root_origin(
    source_id: str,
    source_map: Mapping[str, SourceRecord],
    origin_to_source: Mapping[str, str],
) -> str:
    """Follow upstream_id pointers transitively without cycling."""
    visited: set[str] = set()
    current = source_id
    while current not in visited and current in source_map:
        visited.add(current)
        upstream = source_map[current].upstream_id
        if not upstream:
            break
        if upstream in source_map:
            current = upstream
            continue
        if upstream in origin_to_source:
            current = origin_to_source[upstream]
            continue
        return upstream
    if current in source_map:
        return source_map[current].origin_id or current
    return current


def collapse_lineages(
    sources: Iterable[SourceRecord],
    grid: NodeGrid,
    cell: Mapping[str, Any],
) -> dict[str, Any]:
    """Cluster duplicate, syndicated, or upstream-linked sources into independent lineages."""
    ordered = sorted(sources, key=lambda item: item.source_id)
    total_sources = len(ordered)
    if total_sources == 0:
        return {
            "total_sources": 0,
            "n_eff": 0,
            "duplicate_ratio": str(Decimal(0)),
            "raw_peer_family_count": 0,
            "independent_family_count": 0,
            "clusters": [],
            "source_to_cluster": {},
            "cluster_peer_family": {},
        }

    strip_stealth = bool(cell["strip_stealth_chars"])
    shingle_width = int(cell["shingle_word_width"])
    min_tokens = int(cell["min_normalized_tokens_for_shingle"])
    jaccard_threshold = Decimal(str(cell["lineage_jaccard_threshold"]))
    hex_length = int(cell["hash_hex_length"])

    source_map = {src.source_id: src for src in ordered}
    origin_to_source: dict[str, str] = {}
    for src in ordered:
        if src.origin_id:
            norm_origin = canonicalize_text(src.origin_id, grid=grid, strip_stealth=strip_stealth)
            if norm_origin and norm_origin not in origin_to_source:
                origin_to_source[norm_origin] = src.source_id

    norm_texts: dict[str, str] = {}
    text_hashes: dict[str, str] = {}
    shingles: dict[str, frozenset[tuple[str, ...]]] = {}
    norm_origins: dict[str, str] = {}

    for src in ordered:
        canon_text = canonicalize_text(src.text, grid=grid, strip_stealth=strip_stealth)
        norm_texts[src.source_id] = canon_text
        text_hashes[src.source_id] = (
            sha256_hex(canon_text, hex_length=hex_length) if canon_text else ""
        )
        tokens = tokenize_normalized(src.text, grid=grid, strip_stealth=strip_stealth)
        shingles[src.source_id] = build_word_shingles(tokens, width=shingle_width, min_tokens=min_tokens)
        norm_origins[src.source_id] = canonicalize_text(
            src.origin_id, grid=grid, strip_stealth=strip_stealth
        )

    dsu = _DisjointSet(src.source_id for src in ordered)
    pair_reasons: dict[str, set[str]] = {src.source_id: set() for src in ordered}

    def _merge(left_id: str, right_id: str, reason: str) -> None:
        dsu.union(left_id, right_id)
        pair_reasons[left_id].add(reason)
        pair_reasons[right_id].add(reason)

    # Upstream links
    for src in ordered:
        if not src.upstream_id:
            continue
        upstream_norm = canonicalize_text(src.upstream_id, grid=grid, strip_stealth=strip_stealth)
        if src.upstream_id in source_map:
            _merge(src.source_id, src.upstream_id, "upstream_lineage_link")
        elif upstream_norm in origin_to_source:
            _merge(src.source_id, origin_to_source[upstream_norm], "upstream_lineage_link")

    # Pairwise origin, exact canonical hash, and shingle Jaccard checks
    root_origin_map = {
        src.source_id: canonicalize_text(
            _resolve_root_origin(src.source_id, source_map, origin_to_source),
            grid=grid,
            strip_stealth=strip_stealth,
        )
        for src in ordered
    }
    for idx in range(total_sources):
        left = ordered[idx]
        left_id = left.source_id
        for jdx in range(idx + 1, total_sources):
            right = ordered[jdx]
            right_id = right.source_id
            if norm_origins[left_id] and norm_origins[left_id] == norm_origins[right_id]:
                _merge(left_id, right_id, "shared_origin_id")
            elif root_origin_map[left_id] and root_origin_map[left_id] == root_origin_map[right_id]:
                _merge(left_id, right_id, "upstream_lineage_link")
            if text_hashes[left_id] and text_hashes[left_id] == text_hashes[right_id]:
                _merge(left_id, right_id, "exact_text_hash")
            else:
                sim = jaccard_similarity(shingles[left_id], shingles[right_id])
                if shingles[left_id] and shingles[right_id] and sim >= jaccard_threshold:
                    _merge(left_id, right_id, "shingle_jaccard")

    grouped: dict[str, list[SourceRecord]] = {}
    for src in ordered:
        root = dsu.find(src.source_id)
        grouped.setdefault(root, []).append(src)

    clusters: list[dict[str, Any]] = []
    source_to_cluster: dict[str, str] = {}
    cluster_peer_family: dict[str, str] = {}
    independent_families: set[str] = set()
    raw_families = {src.peer_family for src in ordered}

    for root in sorted(grouped.keys()):
        members = sorted(grouped[root], key=lambda item: item.source_id)
        member_ids = [m.source_id for m in members]
        cluster_id = f"lin_{sha256_hex('|'.join(member_ids), hex_length=hex_length)}"
        no_upstream = [m for m in members if not m.upstream_id]
        anchor = no_upstream[0] if no_upstream else members[0]
        canonical_origin = anchor.origin_id or anchor.source_id
        canonical_family = anchor.peer_family
        independent_families.add(canonical_family)
        reasons = sorted(set().union(*(pair_reasons[mid] for mid in member_ids)))
        all_member_families = sorted({m.peer_family for m in members})
        for mid in member_ids:
            source_to_cluster[mid] = cluster_id
        cluster_peer_family[cluster_id] = canonical_family
        clusters.append(
            {
                "cluster_id": cluster_id,
                "canonical_origin": canonical_origin,
                "canonical_peer_family": canonical_family,
                "member_peer_families": all_member_families,
                "member_source_ids": member_ids,
                "cluster_size": len(member_ids),
                "collapse_reasons": reasons,
            }
        )

    n_eff = len(clusters)
    duplicate_ratio = Decimal(total_sources - n_eff) / Decimal(total_sources)
    return {
        "total_sources": total_sources,
        "n_eff": n_eff,
        "duplicate_ratio": str(duplicate_ratio),
        "raw_peer_family_count": len(raw_families),
        "independent_family_count": len(independent_families),
        "clusters": sorted(clusters, key=lambda c: c["cluster_id"]),
        "source_to_cluster": source_to_cluster,
        "cluster_peer_family": cluster_peer_family,
    }


def effective_counts_for_sources(
    source_ids: Iterable[str],
    lineage_report: Mapping[str, Any],
) -> tuple[int, int]:
    """Return (n_eff, independent_family_count) for a specific subset of source IDs."""
    source_to_cluster = lineage_report["source_to_cluster"]
    cluster_peer_family = lineage_report["cluster_peer_family"]
    clusters = {source_to_cluster[sid] for sid in source_ids if sid in source_to_cluster}
    families = {cluster_peer_family[cid] for cid in clusters if cid in cluster_peer_family}
    return len(clusters), len(families)
