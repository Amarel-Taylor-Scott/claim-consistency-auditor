"""Tests for numeric-tolerance, date, polarity, and scope contradiction checks."""

from __future__ import annotations

from claim_consistency_auditor.contradiction_checker import check_contradictions
from claim_consistency_auditor.grid_runtime import NodeGrid
from claim_consistency_auditor.schema import ClaimRecord


def test_numeric_tolerance_pass_and_conflict() -> None:
    grid = NodeGrid.load_default()
    cell = grid.resolve_cell("default")  # rel_tol=0.01, abs_tol=0.01
    claims = [
        ClaimRecord(
            claim_id="c1",
            entity_id="node_a",
            attribute_key="throughput",
            value_num="100.0",
            unit="units",
            text="Throughput is 100.0 units.",
        ),
        ClaimRecord(
            claim_id="c2",
            entity_id="node_a",
            attribute_key="throughput",
            value_num="100.5",
            unit="units",
            text="Throughput is 100.5 units.",
        ),
        ClaimRecord(
            claim_id="c3",
            entity_id="node_a",
            attribute_key="throughput",
            value_num="112.0",
            unit="units",
            text="Throughput is 112.0 units.",
        ),
    ]
    conflicts = check_contradictions(claims, grid=grid, cell=cell)
    pairs = {(item["conflict_type"], item["left_claim_id"], item["right_claim_id"]) for item in conflicts}
    assert ("numeric_tolerance", "c1", "c2") not in pairs
    assert ("numeric_tolerance", "c1", "c3") in pairs
    assert ("numeric_tolerance", "c2", "c3") in pairs


def test_date_polarity_and_scope_conflicts() -> None:
    grid = NodeGrid.load_default()
    cell = grid.resolve_cell("default")
    claims = [
        ClaimRecord(
            claim_id="d1",
            entity_id="artifact_x",
            attribute_key="release_date",
            effective_date="2026-10-01",
            text="Artifact X completed on 2026-10-01.",
        ),
        ClaimRecord(
            claim_id="d2",
            entity_id="artifact_x",
            attribute_key="release_date",
            effective_date="2026-10-15",
            text="Artifact X completed on 2026-10-15.",
        ),
        ClaimRecord(
            claim_id="p1",
            entity_id="artifact_y",
            attribute_key="check_passed",
            text="Artifact Y passed the integrity check.",
        ),
        ClaimRecord(
            claim_id="p2",
            entity_id="artifact_y",
            attribute_key="check_passed",
            text="Artifact Y did not pass the integrity check.",
        ),
        ClaimRecord(
            claim_id="s1",
            entity_id="artifact_z",
            attribute_key="failure_rate",
            value_num="2.0",
            unit="percent",
            scope={"temporal": "monthly", "population": "cohort"},
            text="Monthly cohort failure rate is 2.0 percent.",
        ),
        ClaimRecord(
            claim_id="s2",
            entity_id="artifact_z",
            attribute_key="failure_rate",
            value_num="2.0",
            unit="percent",
            scope={"temporal": "annual", "population": "cohort"},
            text="Annual cohort failure rate is 2.0 percent.",
        ),
    ]
    conflicts = check_contradictions(claims, grid=grid, cell=cell)
    by_type = {item["conflict_type"] for item in conflicts}
    assert by_type == {"date", "polarity", "scope"}

    reversed_conflicts = check_contradictions(list(reversed(claims)), grid=grid, cell=cell)
    assert conflicts == reversed_conflicts
