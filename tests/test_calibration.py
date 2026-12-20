"""Tests for Brier score, log-loss, abstention, peer-family diversity, and hypergeometric sample planning."""

from __future__ import annotations

import math
from decimal import Decimal
from fractions import Fraction

from claim_consistency_auditor.calibration import (
    build_hypergeometric_sample_plan,
    evaluate_calibration,
)
from claim_consistency_auditor.grid_runtime import NodeGrid


def test_calibration_brier_logloss_abstention_and_diversity() -> None:
    grid = NodeGrid.load_default()
    cell = grid.resolve_cell("default")
    records = [
        {"id": "r1", "probability": 0.8, "outcome": 1, "peer_family": "fam_a"},
        {"id": "r2", "probability": 0.2, "outcome": 0, "peer_family": "fam_b"},
        {"id": "r3", "probability": 0.6, "outcome": 1, "peer_family": "fam_a"},
        {"id": "r4", "probability": 0.5, "outcome": 0, "peer_family": "fam_c", "abstained": True},
    ]
    result = evaluate_calibration(records, grid=grid, cell=cell)
    assert result["total_records"] == 4
    assert result["evaluated_count"] == 3
    assert result["abstained_count"] == 1
    assert Decimal(result["abstention_rate"]) == Decimal("0.25")
    assert result["below_confidence_floor_count"] == 1
    assert result["distinct_peer_families"] == 2
    assert result["calibration_status"] == "within_target_thresholds"
    expected_brier = (Decimal("0.04") + Decimal("0.04") + Decimal("0.16")) / Decimal(3)
    assert abs(Decimal(result["brier_score"]) - expected_brier) < Decimal("1e-12")
    assert Decimal(result["log_loss"]) > Decimal(0)
    assert result["intent_inference_prohibited"] is True
    assert result["human_review_required"] is True


def test_calibration_clamps_extreme_probabilities_for_logloss() -> None:
    grid = NodeGrid.load_default()
    cell = grid.resolve_cell("default")
    records = [
        {"id": "r1", "probability": 0.0, "outcome": 1, "peer_family": "fam_a"},
        {"id": "r2", "probability": 1.0, "outcome": 0, "peer_family": "fam_b"},
    ]
    result = evaluate_calibration(records, grid=grid, cell=cell)
    assert Decimal(result["brier_score"]) == Decimal(1)
    assert Decimal(result["log_loss"]) > Decimal(0)
    assert result["calibration_status"] == "needs_review"


def test_hypergeometric_sample_plan_is_exact_and_deterministic() -> None:
    grid = NodeGrid.load_default()
    cell = grid.resolve_cell("default")
    population = 200
    conf = 0.95
    err = 0.05
    ids = [f"rec_{idx:03d}" for idx in range(population)]

    plan_a = build_hypergeometric_sample_plan(
        population_size=population,
        grid=grid,
        cell=cell,
        confidence_level=conf,
        max_error_rate=err,
        record_ids=ids,
        seed="seed-1",
    )
    plan_b = build_hypergeometric_sample_plan(
        population_size=population,
        grid=grid,
        cell=cell,
        confidence_level=conf,
        max_error_rate=err,
        record_ids=list(reversed(ids)),
        seed="seed-1",
    )
    assert plan_a == plan_b

    n = plan_a["sample_size"]
    d = plan_a["assumed_defect_count"]
    assert d == 10
    p_at_n = Fraction(math.comb(population - d, n), math.comb(population, n))
    p_at_prev = Fraction(math.comb(population - d, n - 1), math.comb(population, n - 1))
    assert p_at_n <= Fraction(Decimal("0.05"))
    assert p_at_prev > Fraction(Decimal("0.05"))
    assert len(plan_a["selected_record_ids"]) == n
