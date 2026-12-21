"""Deterministic calibration metrics (Brier, log-loss, peer-family diversity) and hypergeometric sample planning."""

from __future__ import annotations

import math
from decimal import Decimal, localcontext
from fractions import Fraction
from typing import Any, Iterable, Mapping

from .grid_runtime import NodeGrid, canonical_json, sha256_hex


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


def _to_analog_confidence_0_100(
    rec: Mapping[str, Any],
    scale_max: Decimal,
) -> Decimal:
    if "confidence_0_100" in rec and rec["confidence_0_100"] is not None:
        raw = rec["confidence_0_100"]
        if isinstance(raw, bool):
            raise ValueError("confidence_0_100 must be numeric, not boolean")
        val = Decimal(str(raw))
        if val < Decimal(0) or val > scale_max:
            raise ValueError(f"confidence_0_100 must lie in [0, {scale_max}], got {val}")
        return val
    prob = _to_decimal(rec["probability"], "probability")
    return prob * scale_max


def evaluate_analog_confidence_calibration(
    records: Iterable[Mapping[str, Any]],
    grid: NodeGrid,
    cell: Mapping[str, Any],
    usable_floor_override: int | None = None,
) -> dict[str, Any]:
    """Evaluate continuous 0-100% analog confidence calibration against the 70% default usable floor."""
    a_cfg = grid.analog_scoring
    scale_max = Decimal(str(a_cfg["scale_max"]))
    digits = int(a_cfg["rounding_digits"])
    precision = int(cell["decimal_precision"])
    hex_length = int(cell["hash_hex_length"])

    effective_floor_int = (
        int(cell["usable_confidence_floor_0_100"])
        if usable_floor_override is None
        else int(grid.bounds.clamp("usable_confidence_floor_0_100", int(usable_floor_override)))
    )
    usable_floor = Decimal(effective_floor_int)

    ordered = sorted(records, key=lambda item: str(item.get("id", "")))
    normalized_for_base: list[dict[str, Any]] = []
    conf_values: list[Decimal] = []
    contention_values: list[Decimal] = []
    usable_outcomes: list[Decimal] = []
    below_floor_outcomes: list[Decimal] = []

    with localcontext() as ctx:
        ctx.prec = precision
        for idx, rec in enumerate(ordered):
            if bool(rec.get("abstained", False)):
                normalized_for_base.append(dict(rec))
                continue
            conf_0_100 = _to_analog_confidence_0_100(rec, scale_max=scale_max)
            prob = conf_0_100 / scale_max
            outcome = _to_outcome(rec["outcome"])
            conf_values.append(conf_0_100)

            if "contention_0_100" in rec and rec["contention_0_100"] is not None:
                raw_cont = rec["contention_0_100"]
                if isinstance(raw_cont, bool):
                    raise ValueError("contention_0_100 must be numeric, not boolean")
                cont_val = Decimal(str(raw_cont))
                if cont_val < Decimal(0) or cont_val > scale_max:
                    raise ValueError(f"contention_0_100 must lie in [0, {scale_max}], got {cont_val}")
                contention_values.append(cont_val)

            if conf_0_100 >= usable_floor:
                usable_outcomes.append(outcome)
            else:
                below_floor_outcomes.append(outcome)

            normalized_for_base.append(
                {
                    "id": str(rec.get("id") or f"rec_{idx}"),
                    "probability": str(prob),
                    "outcome": int(outcome),
                    "peer_family": str(rec.get("peer_family", "default_family")),
                }
            )

        base_eval = evaluate_calibration(normalized_for_base, grid=grid, cell=cell)
        eval_cnt = len(conf_values)
        mean_conf = (
            None
            if eval_cnt == 0
            else round(float(sum(conf_values) / Decimal(eval_cnt)), digits)
        )
        mean_cont = (
            None
            if not contention_values
            else round(float(sum(contention_values) / Decimal(len(contention_values))), digits)
        )
        usable_cnt = len(usable_outcomes)
        below_cnt = len(below_floor_outcomes)
        usable_acc = (
            None
            if usable_cnt == 0
            else round(float((sum(usable_outcomes) / Decimal(usable_cnt)) * scale_max), digits)
        )
        overall_acc = (
            None
            if eval_cnt == 0
            else round(
                float(((sum(usable_outcomes) + sum(below_floor_outcomes)) / Decimal(eval_cnt)) * scale_max),
                digits,
            )
        )
        cal_gap = (
            None
            if mean_conf is None or overall_acc is None
            else round(abs(mean_conf - overall_acc), digits)
        )

    payload: dict[str, Any] = {
        "schema_id": "claim_analog_calibration_report_v1",
        "epistemic_scope_notice": grid.epistemic_scope_notice,
        "intent_inference_prohibited": grid.intent_inference_prohibited,
        "human_review_required": grid.human_review_required,
        "scale_max": float(scale_max),
        "usable_confidence_floor_0_100": float(usable_floor),
        "calibration_status": base_eval["calibration_status"],
        "total_records": base_eval["total_records"],
        "evaluated_count": base_eval["evaluated_count"],
        "abstained_count": base_eval["abstained_count"],
        "usable_band_count": usable_cnt,
        "below_floor_retained_count": below_cnt,
        "mean_confidence_0_100": mean_conf,
        "mean_contention_0_100": mean_cont,
        "usable_band_accuracy_0_100": usable_acc,
        "overall_accuracy_0_100": overall_acc,
        "calibration_gap_0_100": cal_gap,
        "brier_score": base_eval["brier_score"],
        "brier_target_max": base_eval["brier_target_max"],
        "log_loss": base_eval["log_loss"],
        "distinct_peer_families": base_eval["distinct_peer_families"],
        "effective_peer_families": base_eval["effective_peer_families"],
        "simpson_diversity": base_eval["simpson_diversity"],
    }
    payload["calibration_sha256"] = sha256_hex(canonical_json(payload), hex_length=hex_length)
    return payload
