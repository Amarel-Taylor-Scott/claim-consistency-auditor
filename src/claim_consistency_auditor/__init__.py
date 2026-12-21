"""Pure-stdlib deterministic epistemic claim consistency auditor."""

from .calibration import (
    build_hypergeometric_sample_plan,
    evaluate_analog_confidence_calibration,
    evaluate_calibration,
    evaluate_calibration_drift,
)
from .ci_reporters import render_junit_xml, render_sarif_210
from .computer_use_verifier import (
    detect_human_handoff_gate,
    scrub_screen_capture_os14,
    verify_computer_use_screen_claims,
)
from .contradiction_checker import check_contradictions
from .epistemic_ledger import build_epistemic_ledger, verify_ledger_chain
from .gates import (
    assert_no_disallowed_output_keys,
    check_no_em_dash,
    domain_agnostic_naming_gate,
    scan_python_ast_magic_literals,
    zero_hardcoded_values_ast_gate,
)
from .grid_runtime import (
    GridLedger,
    NodeGrid,
    NodeParameter,
    OperationCostLedger,
    ParameterBounds,
    load_taxonomy,
)
from .injection_quarantine import quarantine_untrusted_inputs
from .lineage_collapse import collapse_lineages, effective_counts_for_sources
from .linguistic_risk_triage import triage_linguistic_risk_cues
from .otel_bridge import (
    decompose_passage_to_atomic_claims,
    export_audit_report_to_otel_spans,
    extract_audit_bundle_from_otel_spans,
)
from .quote_span_verifier import verify_quote_spans
from .report_builder import run_claim_audit
from .schema import AuditInput, CitationSpan, ClaimRecord, SourceRecord

__version__ = "0.3.0"

__all__ = [
    "AuditInput",
    "CitationSpan",
    "ClaimRecord",
    "GridLedger",
    "NodeGrid",
    "NodeParameter",
    "OperationCostLedger",
    "ParameterBounds",
    "SourceRecord",
    "assert_no_disallowed_output_keys",
    "build_epistemic_ledger",
    "build_hypergeometric_sample_plan",
    "check_contradictions",
    "check_no_em_dash",
    "collapse_lineages",
    "decompose_passage_to_atomic_claims",
    "detect_human_handoff_gate",
    "domain_agnostic_naming_gate",
    "effective_counts_for_sources",
    "evaluate_analog_confidence_calibration",
    "evaluate_calibration",
    "evaluate_calibration_drift",
    "export_audit_report_to_otel_spans",
    "extract_audit_bundle_from_otel_spans",
    "load_taxonomy",
    "quarantine_untrusted_inputs",
    "render_junit_xml",
    "render_sarif_210",
    "run_claim_audit",
    "scan_python_ast_magic_literals",
    "scrub_screen_capture_os14",
    "triage_linguistic_risk_cues",
    "verify_computer_use_screen_claims",
    "verify_ledger_chain",
    "verify_quote_spans",
    "zero_hardcoded_values_ast_gate",
]
