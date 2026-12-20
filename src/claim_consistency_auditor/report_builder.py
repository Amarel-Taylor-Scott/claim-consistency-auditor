"""Audit pipeline orchestration and receipt-bearing report assembly."""

from __future__ import annotations

from typing import Any, Mapping

from .contradiction_checker import check_contradictions
from .epistemic_ledger import build_epistemic_ledger
from .gates import assert_no_disallowed_output_keys
from .grid_runtime import NodeGrid, canonical_json, load_taxonomy, sha256_hex
from .injection_quarantine import quarantine_untrusted_inputs
from .lineage_collapse import collapse_lineages
from .linguistic_risk_triage import triage_linguistic_risk_cues
from .quote_span_verifier import verify_quote_spans
from .schema import AuditInput


def run_claim_audit(
    raw_input: Mapping[str, Any],
    grid: NodeGrid | None = None,
    taxonomy: Mapping[str, Any] | None = None,
    regime: str = "default",
    overrides: Mapping[str, Any] | None = None,
    as_of_date: str = "",
) -> dict[str, Any]:
    """Execute the full deterministic claim consistency audit and return a receipted report."""
    active_grid = grid if grid is not None else NodeGrid.load_default()
    active_taxonomy = taxonomy if taxonomy is not None else load_taxonomy()
    cell = active_grid.resolve_cell(regime=regime, overrides=overrides)
    hex_length = int(cell["hash_hex_length"])

    audit_input = AuditInput.from_dict(raw_input)
    effective_as_of = as_of_date or audit_input.as_of_date

    lineage_report = collapse_lineages(audit_input.sources, grid=active_grid, cell=cell)
    quarantine_results = quarantine_untrusted_inputs(
        audit_input.claims,
        audit_input.sources,
        grid=active_grid,
        cell=cell,
    )
    quarantined_claim_ids = {
        str(item["record_id"])
        for item in quarantine_results
        if bool(item.get("quarantined")) and item.get("record_kind") == "claim"
    }
    clean_claims = [
        claim for claim in audit_input.claims if claim.claim_id not in quarantined_claim_ids
    ]
    quote_verifications = verify_quote_spans(
        audit_input.claims,
        audit_input.sources,
        grid=active_grid,
        cell=cell,
        as_of_date_str=effective_as_of,
    )
    contradictions = check_contradictions(clean_claims, grid=active_grid, cell=cell)
    risk_cues = triage_linguistic_risk_cues(
        clean_claims,
        grid=active_grid,
        taxonomy=active_taxonomy,
        cell=cell,
    )
    ledger = build_epistemic_ledger(
        claims=audit_input.claims,
        lineage_report=lineage_report,
        quote_verifications=quote_verifications,
        contradictions=contradictions,
        quarantine_results=quarantine_results,
        grid=active_grid,
        cell=cell,
        timestamp_utc=audit_input.timestamp_utc,
    )

    status_counts = {status: 0 for status in active_grid.allowed_statuses}
    for entry in ledger["entries"]:
        status_counts[entry["status"]] = status_counts.get(entry["status"], 0) + 1

    report: dict[str, Any] = {
        "schema_id": "claim_consistency_audit_report_v1",
        "epistemic_scope_notice": active_grid.epistemic_scope_notice,
        "intent_inference_prohibited": active_grid.intent_inference_prohibited,
        "human_review_required": active_grid.human_review_required,
        "anti_pseudoscience_contract": {
            "polygraph_or_physiological_scoring": False,
            "micro_expression_analysis": False,
            "pronoun_based_lie_detection": False,
            "individual_credibility_scoring": False,
            "intent_inference": False,
            "deception_probability_estimation": False,
        },
        "grid_schema_id": active_grid.schema_id,
        "grid_generation": active_grid.generation,
        "grid_regime": regime,
        "grid_cell_hash": active_grid.cell_hash(cell),
        "taxonomy_schema_id": str(active_taxonomy.get("schema_id", "")),
        "as_of_date": effective_as_of,
        "summary": {
            "total_claims": len(audit_input.claims),
            "total_sources": lineage_report["total_sources"],
            "n_eff_sources": lineage_report["n_eff"],
            "independent_family_count": lineage_report["independent_family_count"],
            "status_counts": status_counts,
            "quote_verification_count": len(quote_verifications),
            "verified_quote_count": sum(1 for item in quote_verifications if bool(item["quote_verified"])),
            "stale_quote_count": sum(1 for item in quote_verifications if bool(item["is_stale"])),
            "contradiction_count": len(contradictions),
            "linguistic_cue_count": len(risk_cues),
            "quarantined_record_count": sum(1 for item in quarantine_results if bool(item["quarantined"])),
            "ledger_valid": bool(ledger["chain_verification"]["valid"]),
        },
        "lineage_collapse": lineage_report,
        "quote_verifications": quote_verifications,
        "contradictions": contradictions,
        "linguistic_risk_cues": risk_cues,
        "quarantine_results": quarantine_results,
        "epistemic_ledger": ledger,
    }

    assert_no_disallowed_output_keys(report, active_grid.disallowed_output_keys)
    report["report_sha256"] = sha256_hex(canonical_json(report), hex_length=hex_length)
    return report
