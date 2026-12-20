"""Tests for lineage collapse, syndicated copy deduplication (10 copies -> n_eff=1), and perturbations."""

from __future__ import annotations

import random

from claim_consistency_auditor.grid_runtime import NodeGrid
from claim_consistency_auditor.lineage_collapse import collapse_lineages
from claim_consistency_auditor.schema import SourceRecord


def test_ten_syndicated_copies_collapse_to_n_eff_one() -> None:
    grid = NodeGrid.load_default()
    cell = grid.resolve_cell("default")
    base_text = "System telemetry recorded a steady throughput of 420 units per hour during the maintenance window."
    sources = [
        SourceRecord(
            source_id="src_origin",
            origin_id="wire_origin_001",
            upstream_id="",
            peer_family="family_origin",
            text=base_text,
        )
    ]
    for idx in range(1, 10):
        sources.append(
            SourceRecord(
                source_id=f"src_copy_{idx:02d}",
                origin_id="" if idx % 2 == 0 else "wire_origin_001",
                upstream_id="src_origin" if idx == 1 else f"src_copy_{idx - 1:02d}",
                peer_family=f"family_repost_{idx}",
                text=base_text,
            )
        )

    assert len(sources) == 10
    report = collapse_lineages(sources, grid=grid, cell=cell)
    assert report["total_sources"] == 10
    assert report["n_eff"] == 1
    assert report["raw_peer_family_count"] == 10
    assert report["independent_family_count"] == 1
    assert report["clusters"][0]["cluster_size"] == 10
    assert report["clusters"][0]["canonical_peer_family"] == "family_origin"


def test_shingle_near_duplicates_and_stealth_perturbation_collapse() -> None:
    grid = NodeGrid.load_default()
    cell = grid.resolve_cell("default")
    src_a = SourceRecord(
        source_id="s1",
        peer_family="fam_a",
        text="Measurement batch alpha reached 120 units after calibration finished on schedule.",
    )
    # Insert stealth zero-width chars, fullwidth digits, and altered casing.
    src_b = SourceRecord(
        source_id="s2",
        peer_family="fam_b",
        text="Measurement\u200b batch ALPHA reached \uff11\uff12\uff10 units after calibration finished on schedule!",
    )
    src_c = SourceRecord(
        source_id="s3",
        peer_family="fam_c",
        text="Independent verification observed elevated thermal variance across secondary sensor nodes.",
    )

    report = collapse_lineages([src_a, src_b, src_c], grid=grid, cell=cell)
    assert report["total_sources"] == 3
    assert report["n_eff"] == 2
    assert report["independent_family_count"] == 2


def test_lineage_collapse_is_order_invariant() -> None:
    grid = NodeGrid.load_default()
    cell = grid.resolve_cell("default")
    sources = [
        SourceRecord(source_id="a", text="Alpha record shows stable output metrics across nodes."),
        SourceRecord(source_id="b", origin_id="a", text="Alpha record shows stable output metrics across nodes."),
        SourceRecord(source_id="c", text="Gamma archive documents separate power cycling behavior."),
    ]
    baseline = collapse_lineages(sources, grid=grid, cell=cell)
    shuffled = list(sources)
    random.Random(42).shuffle(shuffled)
    reordered = collapse_lineages(shuffled, grid=grid, cell=cell)
    assert baseline == reordered
