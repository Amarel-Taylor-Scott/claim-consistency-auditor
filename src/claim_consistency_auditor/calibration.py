"""Deterministic calibration metrics (Brier, log-loss, peer-family diversity) and hypergeometric sample planning."""

from __future__ import annotations

import math
from decimal import Decimal, localcontext
from fractions import Fraction
from typing import Any, Iterable, Mapping

from .grid_runtime import NodeGrid, sha256_hex


def _to_decimal(raw: Any, field_name: str) -> Decimal:
    if isinstance(raw, bool):
        raise ValueError(f"{field_name} must be numeric, not boolean")
    dec = Decimal(str(raw))
    if dec < Decimal(0) or dec > Decimal(1):
        raise ValueError(f"{field_name} must lie in [0, 1], got {dec}")
    return dec


def _to_outcome(raw: Any) -> Decimal:
    if isinstance(raw, bool):
        return Decimal(1) if raw else Decimal(0)
    dec = Decimal(str(raw))
    if dec not in (Decimal(0), Decimal(1)):
        raise ValueError(f"outcome must be 0 or 1, got {raw!r}")
    return dec


def evaluate_calibration(
    records: Iterable[Mapping[str, Any]],
    grid: NodeGrid,
    cell: Mapping[str, Any],
) -> dict[str, Any]:
    """Compute Brier score, log-loss, abstention rate, and peer-family diversity."""
    eps = Decimal(str(cell["prob_clamp_epsilon"]))
    conf_floor = Decimal(str(cell["abstention_confidence_floor"]))
    brier_target = Decimal(str(cell["calibration_target_brier_max"]))
    min_families = int(cell["min_independent_families"])
    precision = int(cell["decimal_precision"])

    ordered = sorted(records, key=lambda item: str(item.get("id", "")))
    total_count = len(ordered)
    abstained_count = 0
    below_floor_count = 0
    brier_sum = Decimal(0)
    log_loss_sum = Decimal(0)
    family_counts: dict[str, int] = {}
    evaluated_count = 0

    with localcontext() as ctx:
        ctx.prec = precision
        one = Decimal(1)
        zero = Decimal(0)
        upper_clamp = one - eps

        for rec in ordered:
            if bool(rec.get("abstained", False)):
                abstained_count += 1
                continue
            prob = _to_decimal(rec["probability"], "probability")
            outcome = _to_outcome(rec["outcome"])
            confidence_margin = max(prob, one - prob)
            if confidence_margin < conf_floor:
                below_floor_count += 1

            diff = prob - outcome
            brier_sum += diff * diff

            clamped = prob
            if clamped < eps:
                clamped = eps
            elif clamped > upper_clamp:
                clamped = upper_clamp
            term = outcome * clamped.ln() + (one - outcome) * (one - clamped).ln()
            log_loss_sum += -term

            family = str(rec.get("peer_family", "default_family")).strip() or "default_family"
            family_counts[family] = family_counts.get(family, 0) + 1
            evaluated_count += 1

        if evaluated_count > 0:
            eval_dec = Decimal(evaluated_count)
            brier_score = brier_sum / eval_dec
            log_loss = log_loss_sum / eval_dec
            concentration = sum(
                (Decimal(cnt) / eval_dec) * (Decimal(cnt) / eval_dec)
                for cnt in family_counts.values()
            )
            effective_families = one / concentration if concentration > zero else zero
            simpson_diversity = one - concentration
        else:
            brier_score = None
            log_loss = None
            effective_families = zero
            simpson_diversity = zero

        abstention_rate = (
            Decimal(abstained_count) / Decimal(total_count) if total_count > 0 else zero
        )
        distinct_families = len(family_counts)

    if evaluated_count == 0:
        status = "insufficient_data"
    elif (
        brier_score is not None
        and brier_score <= brier_target
        and distinct_families >= min_families
    ):
        status = "within_target_thresholds"
    else:
        status = "needs_review"

    return {
        "schema_id": "claim_calibration_report_v1",
        "epistemic_scope_notice": grid.epistemic_scope_notice,
        "intent_inference_prohibited": grid.intent_inference_prohibited,
        "human_review_required": grid.human_review_required,
        "calibration_status": status,
        "total_records": total_count,
        "evaluated_count": evaluated_count,
        "abstained_count": abstained_count,
        "abstention_rate": str(abstention_rate),
        "below_confidence_floor_count": below_floor_count,
        "abstention_confidence_floor": str(conf_floor),
        "brier_score": None if brier_score is None else str(brier_score),
        "brier_target_max": str(brier_target),
        "log_loss": None if log_loss is None else str(log_loss),
        "prob_clamp_epsilon": str(eps),
        "distinct_peer_families": distinct_families,
        "min_independent_families": min_families,
        "effective_peer_families": str(effective_families),
        "simpson_diversity": str(simpson_diversity),
        "peer_family_counts": dict(sorted(family_counts.items())),
    }


def evaluate_calibration_drift(
    baseline_records: Iterable[Mapping[str, Any]],
    candidate_records: Iterable[Mapping[str, Any]],
    grid: NodeGrid,
    cell: Mapping[str, Any],
) -> dict[str, Any]:
    """Compare baseline vs candidate calibration windows using exact Decimal drift thresholds."""
    base_eval = evaluate_calibration(baseline_records, grid=grid, cell=cell)
    cand_eval = evaluate_calibration(candidate_records, grid=grid, cell=cell)

    brier_max_delta = Decimal(str(cell["brier_drift_max_delta"]))
    logloss_max_delta = Decimal(str(cell["log_loss_drift_max_delta"]))
    abstain_max_delta = Decimal(str(cell["abstention_drift_max_delta"]))
    precision = int(cell["decimal_precision"])

    if base_eval["evaluated_count"] == 0 or cand_eval["evaluated_count"] == 0:
        return {
            "schema_id": "claim_calibration_drift_report_v1",
            "epistemic_scope_notice": grid.epistemic_scope_notice,
            "intent_inference_prohibited": grid.intent_inference_prohibited,
            "human_review_required": grid.human_review_required,
            "drift_status": "insufficient_data",
            "drift_detected": False,
            "triggered_drift_axes": [],
            "brier_delta": None,
            "log_loss_delta": None,
            "abstention_rate_delta": None,
            "effective_peer_families_delta": None,
            "baseline": base_eval,
            "candidate": cand_eval,
        }

    triggered: list[str] = []
    with localcontext() as ctx:
        ctx.prec = precision
        brier_delta = Decimal(str(cand_eval["brier_score"])) - Decimal(str(base_eval["brier_score"]))
        log_loss_delta = Decimal(str(cand_eval["log_loss"])) - Decimal(str(base_eval["log_loss"]))
        abstain_delta = Decimal(str(cand_eval["abstention_rate"])) - Decimal(str(base_eval["abstention_rate"]))
        eff_fam_delta = Decimal(str(cand_eval["effective_peer_families"])) - Decimal(
            str(base_eval["effective_peer_families"])
        )

        if brier_delta > brier_max_delta:
            triggered.append("brier_score_degradation")
        if log_loss_delta > logloss_max_delta:
            triggered.append("log_loss_degradation")
        if abs(abstain_delta) > abstain_max_delta:
            triggered.append("abstention_rate_shift")
        if int(cand_eval["distinct_peer_families"]) < int(cell["min_independent_families"]):
            triggered.append("peer_family_diversity_below_minimum")

    drift_detected = len(triggered) > 0
    return {
        "schema_id": "claim_calibration_drift_report_v1",
        "epistemic_scope_notice": grid.epistemic_scope_notice,
        "intent_inference_prohibited": grid.intent_inference_prohibited,
        "human_review_required": grid.human_review_required,
        "drift_status": "drift_alert" if drift_detected else "stable",
        "drift_detected": drift_detected,
        "triggered_drift_axes": triggered,
        "thresholds": {
            "brier_drift_max_delta": str(brier_max_delta),
            "log_loss_drift_max_delta": str(logloss_max_delta),
            "abstention_drift_max_delta": str(abstain_max_delta),
            "min_independent_families": int(cell["min_independent_families"]),
        },
        "brier_delta": str(brier_delta),
        "log_loss_delta": str(log_loss_delta),
        "abstention_rate_delta": str(abstain_delta),
        "effective_peer_families_delta": str(eff_fam_delta),
        "baseline": base_eval,
        "candidate": cand_eval,
    }


def build_hypergeometric_sample_plan(
    population_size: int,
    grid: NodeGrid,
    cell: Mapping[str, Any],
    confidence_level: Decimal | float | None = None,
    max_error_rate: Decimal | float | None = None,
    assumed_defect_count: int | None = None,
    record_ids: Iterable[str] | None = None,
    seed: str = "",
) -> dict[str, Any]:
    """Compute exact zero-acceptance hypergeometric spot-check sample size."""
    if population_size < 0:
        raise ValueError("population_size must be non-negative")

    conf_dec = (
        _to_decimal(cell["sample_confidence_level"], "confidence_level")
        if confidence_level is None
        else _to_decimal(confidence_level, "confidence_level")
    )
    err_dec = (
        _to_decimal(cell["sample_max_error_rate"], "max_error_rate")
        if max_error_rate is None
        else _to_decimal(max_error_rate, "max_error_rate")
    )

    if population_size == 0:
        return {
            "schema_id": "claim_sample_plan_v1",
            "epistemic_scope_notice": grid.epistemic_scope_notice,
            "intent_inference_prohibited": grid.intent_inference_prohibited,
            "human_review_required": grid.human_review_required,
            "sampling_method": "hypergeometric_zero_acceptance",
            "population_size": 0,
            "assumed_defect_count": 0,
            "confidence_level": str(conf_dec),
            "max_error_rate": str(err_dec),
            "sample_size": 0,
            "zero_defect_probability": "1",
            "selected_record_ids": [],
        }

    if assumed_defect_count is not None:
        if assumed_defect_count < 0 or assumed_defect_count > population_size:
            raise ValueError("assumed_defect_count must lie in [0, population_size]")
        defects = assumed_defect_count
    else:
        defects = max(1, int(math.ceil(Decimal(population_size) * err_dec)))
        defects = min(defects, population_size)

    target_fail_prob = Fraction(1) - Fraction(conf_dec)
    sample_size = population_size
    achieved_zero_prob = Fraction(0)

    if defects == 0:
        sample_size = population_size
        achieved_zero_prob = Fraction(1)
    else:
        for candidate in range(1, population_size + 1):
            denom = math.comb(population_size, candidate)
            numer = math.comb(population_size - defects, candidate)
            zero_prob = Fraction(numer, denom)
            if zero_prob <= target_fail_prob:
                sample_size = candidate
                achieved_zero_prob = zero_prob
                break

    precision = int(cell["decimal_precision"])
    with localcontext() as ctx:
        ctx.prec = precision
        prob_str = str(Decimal(achieved_zero_prob.numerator) / Decimal(achieved_zero_prob.denominator))

    selected_ids: list[str] = []
    if record_ids is not None:
        unique_ids = sorted({str(rid) for rid in record_ids})
        ranked = sorted(unique_ids, key=lambda rid: (sha256_hex(f"{seed}:{rid}"), rid))
        selected_ids = sorted(ranked[:sample_size])

    return {
        "schema_id": "claim_sample_plan_v1",
        "epistemic_scope_notice": grid.epistemic_scope_notice,
        "intent_inference_prohibited": grid.intent_inference_prohibited,
        "human_review_required": grid.human_review_required,
        "sampling_method": "hypergeometric_zero_acceptance",
        "population_size": population_size,
        "assumed_defect_count": defects,
        "confidence_level": str(conf_dec),
        "max_error_rate": str(err_dec),
        "sample_size": sample_size,
        "zero_defect_probability": prob_str,
        "selected_record_ids": selected_ids,
    }
