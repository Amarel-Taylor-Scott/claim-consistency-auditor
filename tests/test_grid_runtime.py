"""Tests for NodeGrid, ParameterBounds, GridLedger, OperationCostLedger, and boundary expansion."""

from __future__ import annotations

import pytest

from claim_consistency_auditor.grid_runtime import (
    GridLedger,
    NodeGrid,
    OperationCostLedger,
)


def test_node_grid_loads_regimes_and_clamps_bounds() -> None:
    grid = NodeGrid.load_default()
    assert grid.generation == 1
    strict_cell = grid.resolve_cell("strict_verification")
    assert strict_cell["min_independent_families"] == 3
    assert strict_cell["min_effective_sources"] == 3

    clamped = grid.resolve_cell("default", overrides={"shingle_word_width": 999, "date_tolerance_days": -5})
    assert clamped["shingle_word_width"] == grid.axes["shingle_word_width"].high
    assert clamped["date_tolerance_days"] == grid.axes["date_tolerance_days"].low

    with pytest.raises(ValueError, match="effective_sources_covers_families"):
        grid.resolve_cell(
            "default",
            overrides={"min_effective_sources": 1, "min_independent_families": 4},
        )


def test_node_grid_boundary_auto_expansion() -> None:
    grid = NodeGrid.load_default()
    old_high = grid.axes["source_staleness_max_days"].high
    expanded = grid.expand_boundary("source_staleness_max_days", "high")
    assert expanded.generation == grid.generation + 1
    assert expanded.axes["source_staleness_max_days"].high > old_high

    old_max_choice = max(grid.axes["sample_max_error_rate"].choices)
    expanded_choice = grid.expand_boundary("sample_max_error_rate", "high")
    assert max(expanded_choice.axes["sample_max_error_rate"].choices) > old_max_choice


def test_grid_ledger_blocks_unverified_promotion() -> None:
    grid = NodeGrid.load_default()
    ledger = GridLedger(grid)
    with pytest.raises(ValueError, match="Initial lifecycle state"):
        ledger.record("cell_a", "promoted")

    for state in (
        "represented",
        "applicable",
        "proposed",
        "dispatched",
        "evaluated",
    ):
        ledger.record("cell_a", state)

    assert not ledger.is_promoted("cell_a")
    with pytest.raises(ValueError, match="Invalid lifecycle transition"):
        ledger.record("cell_a", "promoted")

    ledger.record("cell_a", "verified", evidence={"brier": "0.10"})
    ledger.record("cell_a", "promoted")
    assert ledger.is_promoted("cell_a")
    assert len(ledger.history("cell_a")) == len(grid.ledger_lifecycle_states)


def test_operation_cost_ledger_selects_lowest_cost_verified_regime() -> None:
    cost_ledger = OperationCostLedger()
    cost_ledger.record("sig_alpha", "strict_verification", cost_units=10, sample_count=2, verified=True)
    cost_ledger.record("sig_alpha", "high_throughput_triage", cost_units=4, sample_count=2, verified=True)
    cost_ledger.record("sig_alpha", "default", cost_units=1, sample_count=10, verified=False)
    assert cost_ledger.recommend_regime("sig_alpha") == "high_throughput_triage"
    assert cost_ledger.recommend_regime("sig_unknown", fallback="default") == "default"
