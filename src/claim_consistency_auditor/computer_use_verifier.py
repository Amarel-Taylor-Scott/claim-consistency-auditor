"""Zero-API Computer-Use screen-claim verification and OS-14 scrubbing helpers."""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from .gates import assert_no_disallowed_output_keys
from .grid_runtime import NodeGrid, canonical_json, load_taxonomy, sha256_hex
from .report_builder import run_claim_audit


def scrub_screen_capture_os14(
    text: str,
    grid: NodeGrid,
) -> tuple[str, dict[str, int], int]:
    """Deterministically scrub credentials, URL query secrets, and PII patterns via OS-14 rules."""
    cu_cfg = dict(grid._raw.get("computer_use_verification", {}))
    placeholders = dict(cu_cfg.get("redaction_placeholders", {}))
    patterns = list(cu_cfg.get("secret_patterns", ()))
    max_chars = int(cu_cfg["max_capture_chars"])

    bounded = str(text)[:max_chars]
    counts: dict[str, int] = {}
    total = 0

    for entry in patterns:
        rule_id = str(entry["rule_id"])
        kind = str(entry["kind"])
        pattern = str(entry["pattern"])
        placeholder = str(placeholders[kind])
        compiled = re.compile(pattern)

        if kind == "query":
            bounded, hits = compiled.subn(lambda match: f"{match.group(1)}{placeholder}", bounded)
        else:
            bounded, hits = compiled.subn(placeholder, bounded)

        if hits > 0:
            counts[rule_id] = hits
            total += hits

    return bounded, counts, total


def detect_human_handoff_gate(
    window_title: str,
    url: str,
    screen_text: str,
    grid: NodeGrid,
) -> dict[str, Any]:
    """Fail-closed detector for login, SSO, MFA/2FA, CAPTCHA, or Turnstile gates."""
    cu_cfg = dict(grid._raw.get("computer_use_verification", {}))
    markers = [str(m).lower() for m in cu_cfg.get("auth_or_challenge_markers", ())]
    combined = f"{window_title}\n{url}\n{screen_text}".lower()

    matched = sorted({marker for marker in markers if marker in combined})
    return {
        "handoff_required": bool(matched),
        "reason": "human_handoff_required" if matched else "clear",
        "matched_markers": matched,
    }


def _extract_som_markers(text: str, grid: NodeGrid) -> list[int]:
    cu_cfg = dict(grid._raw.get("computer_use_verification", {}))
    som_re = re.compile(str(cu_cfg["som_marker_regex"]))
    found = {int(match.group(1)) for match in som_re.finditer(text)}
    return sorted(found)


def _clamp_analog(value: float, scale_max: float) -> float:
    if value < 0.0:
        return 0.0
    if value > scale_max:
        return scale_max
    return value


def verify_computer_use_screen_claims(
    screen_payload: Mapping[str, Any],
    grid: NodeGrid | None = None,
    taxonomy: Mapping[str, Any] | None = None,
    regime: str = "default",
    overrides: Mapping[str, Any] | None = None,
    as_of_date: str = "",
) -> dict[str, Any]:
    """Audit Computer-Use screen claims with OS-14 scrubbing, fail-closed gates, and 0-100 analog calibration."""
    active_grid = grid if grid is not None else NodeGrid.load_default()
    active_taxonomy = taxonomy if taxonomy is not None else load_taxonomy()

    effective_overrides = dict(overrides or {})
    if "usable_confidence_floor_0_100" in screen_payload and "usable_confidence_floor_0_100" not in effective_overrides:
        effective_overrides["usable_confidence_floor_0_100"] = int(screen_payload["usable_confidence_floor_0_100"])

    cell = active_grid.resolve_cell(regime=regime, overrides=effective_overrides)
    hex_length = int(cell["hash_hex_length"])
    usable_floor = float(cell["usable_confidence_floor_0_100"])

    a_cfg = active_grid.analog_scoring
    scale_max = float(a_cfg["scale_max"])
    digits = int(a_cfg["rounding_digits"])
    cu_cfg = dict(active_grid._raw.get("computer_use_verification", {}))
    min_fencing = int(cu_cfg["min_fencing_token"])

    capture_id = str(screen_payload.get("capture_id") or "cu_capture_default").strip()
    source_ref = str(screen_payload.get("source_ref") or f"urn:computer-use:{capture_id}").strip()
    window_title = str(screen_payload.get("window_title") or "")
    url = str(screen_payload.get("url") or "")
    raw_screen_text = str(screen_payload.get("screen_text") or "")
    target_som_id = str(screen_payload.get("target_som_id") or "")
    proposed_action = str(screen_payload.get("proposed_action") or "")
    paused = bool(screen_payload.get("paused", False))
    raw_token = screen_payload.get("fencing_token", min_fencing)
    fencing_token = -1 if isinstance(raw_token, bool) or not isinstance(raw_token, int) else int(raw_token)
    effective_as_of = as_of_date or str(screen_payload.get("as_of_date") or "")
    published_at = str(screen_payload.get("captured_at") or effective_as_of)

    scrubbed_url, url_redactions, url_redaction_total = scrub_screen_capture_os14(url, active_grid)
    scrubbed_title, title_redactions, title_redaction_total = scrub_screen_capture_os14(window_title, active_grid)
    scrubbed_screen, screen_redactions, screen_redaction_total = scrub_screen_capture_os14(raw_screen_text, active_grid)
    scrubbed_action, action_redactions, action_redaction_total = scrub_screen_capture_os14(proposed_action, active_grid)

    redaction_counts: dict[str, int] = {}
    for bucket in (url_redactions, title_redactions, screen_redactions, action_redactions):
        for key, count in bucket.items():
            redaction_counts[key] = redaction_counts.get(key, 0) + count
    total_redactions = url_redaction_total + title_redaction_total + screen_redaction_total + action_redaction_total

    som_markers = _extract_som_markers(f"{scrubbed_screen}\n{target_som_id}", active_grid)
    handoff = detect_human_handoff_gate(scrubbed_title, scrubbed_url, scrubbed_screen, active_grid)

    halt_reason = ""
    if paused:
        halt_reason = "profile_paused"
    elif fencing_token < min_fencing:
        halt_reason = "stale_fencing_token"
    elif bool(handoff["handoff_required"]):
        halt_reason = "human_handoff_required"

    if halt_reason:
        halted_payload: dict[str, Any] = {
            "schema_id": "computer_use_screen_claim_receipt_v1",
            "epistemic_scope_notice": active_grid.epistemic_scope_notice,
            "intent_inference_prohibited": active_grid.intent_inference_prohibited,
            "human_review_required": active_grid.human_review_required,
            "capture_id": capture_id,
            "source_ref": source_ref,
            "fencing_token": fencing_token,
            "status": "halted",
            "halt_reason": halt_reason,
            "handoff_gate": handoff,
            "target_som_id": target_som_id,
            "som_markers_detected": som_markers,
            "proposed_action_scrubbed": scrubbed_action,
            "os14_redaction_summary": {
                "os14_scrubbed": True,
                "total_redactions": total_redactions,
                "rule_counts": redaction_counts,
            },
            "screen_verification_profile": {
                "scale_max": scale_max,
                "confidence_0_100": 0.0,
                "signal_strength_0_100": 0.0,
                "contention_0_100": scale_max,
                "freshness_0_100": 0.0,
                "usable_confidence_floor_0_100": usable_floor,
                "confidence_margin_vs_floor": round(0.0 - usable_floor, digits),
                "meets_usable_confidence_floor": False,
                "pre_click_recommendation": "halt_for_operator_handoff",
            },
            "audit_summary": None,
        }
        assert_no_disallowed_output_keys(halted_payload, active_grid.disallowed_output_keys)
        halted_payload["receipt_sha256"] = sha256_hex(canonical_json(halted_payload), hex_length=hex_length)
        return halted_payload

    screen_source_id = f"src_screen_{capture_id}"
    sources: list[dict[str, Any]] = [
        {
            "source_id": screen_source_id,
            "origin_id": source_ref,
            "peer_family": "computer_use_screen",
            "published_at": published_at,
            "text": scrubbed_screen,
        }
    ]
    extra_sources = screen_payload.get("corroborating_sources", ())
    if isinstance(extra_sources, Sequence) and not isinstance(extra_sources, (str, bytes)):
        for raw_src in extra_sources:
            if isinstance(raw_src, Mapping):
                clean_src_text, extra_counts, extra_total = scrub_screen_capture_os14(
                    str(raw_src.get("text") or ""),
                    active_grid,
                )
                for key, count in extra_counts.items():
                    redaction_counts[key] = redaction_counts.get(key, 0) + count
                total_redactions += extra_total
                src_copy = dict(raw_src)
                src_copy["text"] = clean_src_text
                sources.append(src_copy)

    claims: list[dict[str, Any]] = []
    raw_claims = screen_payload.get("claims", ())
    if isinstance(raw_claims, Sequence) and not isinstance(raw_claims, (str, bytes)):
        for idx, raw_claim in enumerate(raw_claims):
            if not isinstance(raw_claim, Mapping):
                continue
            clean_claim_text, claim_counts, claim_total = scrub_screen_capture_os14(
                str(raw_claim.get("text") or ""),
                active_grid,
            )
            for key, count in claim_counts.items():
                redaction_counts[key] = redaction_counts.get(key, 0) + count
            total_redactions += claim_total

            claim_copy = dict(raw_claim)
            claim_copy.setdefault("claim_id", f"{capture_id}_claim_{idx}")
            claim_copy.setdefault("entity_id", capture_id)
            claim_copy["text"] = clean_claim_text

            cleaned_citations: list[dict[str, Any]] = []
            for raw_cit in claim_copy.get("citations", ()):
                if isinstance(raw_cit, Mapping):
                    cit_quote, q_counts, q_total = scrub_screen_capture_os14(
                        str(raw_cit.get("quote") or ""),
                        active_grid,
                    )
                    for key, count in q_counts.items():
                        redaction_counts[key] = redaction_counts.get(key, 0) + count
                    total_redactions += q_total
                    cit_copy = dict(raw_cit)
                    cit_copy.setdefault("source_id", screen_source_id)
                    cit_copy["quote"] = cit_quote
                    cleaned_citations.append(cit_copy)
            claim_copy["citations"] = cleaned_citations

            if not claim_copy.get("source_ids"):
                inferred_ids = [str(c["source_id"]) for c in cleaned_citations if c.get("source_id")]
                claim_copy["source_ids"] = sorted(set(inferred_ids or [screen_source_id]))
            claims.append(claim_copy)

    bundle = {
        "as_of_date": effective_as_of,
        "timestamp_utc": str(screen_payload.get("timestamp_utc") or ""),
        "sources": sources,
        "claims": claims,
    }
    report = run_claim_audit(
        raw_input=bundle,
        grid=active_grid,
        taxonomy=active_taxonomy,
        regime=regime,
        overrides=effective_overrides,
        as_of_date=effective_as_of,
    )

    summary = report["summary"]
    ledger_analog = report["epistemic_ledger"]["analog_summary"]
    total_claims = int(summary["total_claims"])
    verified_quotes = int(summary["verified_quote_count"])
    stale_quotes = int(summary["stale_quote_count"])
    contradictions = int(summary["contradiction_count"])
    quarantined = int(summary["quarantined_record_count"])
    n_eff = int(summary["n_eff_sources"])
    min_eff = int(cell["min_effective_sources"])

    w_quote = float(cu_cfg["signal_weight_quote_verified"])
    w_lineage = float(cu_cfg["signal_weight_lineage"])
    w_fresh = float(cu_cfg["signal_weight_freshness"])
    w_os14 = float(cu_cfg["signal_weight_os14_clean"])
    p_inj = float(cu_cfg["hazard_penalty_injection"])
    p_con = float(cu_cfg["hazard_penalty_contradiction"])
    p_sec = float(cu_cfg["hazard_penalty_secret_detected"])
    p_stale = float(cu_cfg["hazard_penalty_stale"])
    fresh_floor = float(a_cfg["freshness_decay_floor_0_100"])

    quote_ratio = 0.0 if total_claims == 0 else min(1.0, float(verified_quotes) / float(total_claims))
    lineage_ratio = 0.0 if min_eff <= 0 else min(1.0, float(n_eff) / float(min_eff))
    freshness_0_100 = scale_max if stale_quotes == 0 else max(fresh_floor, scale_max - (float(stale_quotes) * p_stale))
    os14_clean_ratio = 1.0 if total_redactions == 0 else 0.0

    signal_strength = (
        (w_quote * quote_ratio)
        + (w_lineage * lineage_ratio)
        + (w_fresh * (freshness_0_100 / scale_max))
        + (w_os14 * os14_clean_ratio)
    )
    signal_strength = _clamp_analog(signal_strength, scale_max)

    ledger_mean_conf = (
        0.0
        if ledger_analog["mean_confidence_0_100"] is None
        else float(ledger_analog["mean_confidence_0_100"])
    )
    ledger_mean_tension = (
        0.0
        if ledger_analog["mean_tension_0_100"] is None
        else float(ledger_analog["mean_tension_0_100"])
    )

    hazard_penalty = (
        (float(quarantined) * p_inj)
        + (float(contradictions) * p_con)
        + (p_sec if total_redactions > 0 else 0.0)
        + (float(stale_quotes) * p_stale)
    )
    contention_0_100 = _clamp_analog(max(ledger_mean_tension, hazard_penalty), scale_max)

    if quarantined > 0 or total_claims == 0:
        confidence_0_100 = 0.0
    else:
        combined_base = max(signal_strength, ledger_mean_conf)
        confidence_0_100 = _clamp_analog(combined_base - (hazard_penalty * float(a_cfg["tension_confidence_penalty"])), scale_max)

    conf_rounded = round(confidence_0_100, digits)
    margin = round(confidence_0_100 - usable_floor, digits)
    meets_floor = bool(confidence_0_100 >= usable_floor and quarantined == 0 and contradictions == 0)
    recommendation = "proceed_with_jcs_receipt" if meets_floor else "operator_confirmation_required"

    result: dict[str, Any] = {
        "schema_id": "computer_use_screen_claim_receipt_v1",
        "epistemic_scope_notice": active_grid.epistemic_scope_notice,
        "intent_inference_prohibited": active_grid.intent_inference_prohibited,
        "human_review_required": active_grid.human_review_required,
        "capture_id": capture_id,
        "source_ref": source_ref,
        "fencing_token": fencing_token,
        "status": "evaluated",
        "halt_reason": "",
        "handoff_gate": handoff,
        "target_som_id": target_som_id,
        "som_markers_detected": som_markers,
        "proposed_action_scrubbed": scrubbed_action,
        "os14_redaction_summary": {
            "os14_scrubbed": True,
            "total_redactions": total_redactions,
            "rule_counts": redaction_counts,
        },
        "screen_verification_profile": {
            "scale_max": scale_max,
            "confidence_0_100": conf_rounded,
            "signal_strength_0_100": round(signal_strength, digits),
            "contention_0_100": round(contention_0_100, digits),
            "freshness_0_100": round(freshness_0_100, digits),
            "usable_confidence_floor_0_100": usable_floor,
            "confidence_margin_vs_floor": margin,
            "meets_usable_confidence_floor": meets_floor,
            "pre_click_recommendation": recommendation,
        },
        "audit_summary": summary,
        "audit_report_sha256": report["report_sha256"],
        "epistemic_ledger_analog_summary": ledger_analog,
    }
    assert_no_disallowed_output_keys(result, active_grid.disallowed_output_keys)
    result["receipt_sha256"] = sha256_hex(canonical_json(result), hex_length=hex_length)
    return result
