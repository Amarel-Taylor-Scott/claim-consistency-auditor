"""Command-line interface for claim-consistency-auditor."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from .calibration import (
    build_hypergeometric_sample_plan,
    evaluate_analog_confidence_calibration,
    evaluate_calibration,
    evaluate_calibration_drift,
)
from .ci_reporters import render_junit_xml, render_sarif_210
from .computer_use_verifier import verify_computer_use_screen_claims
from .epistemic_ledger import verify_ledger_chain
from .gates import assert_no_disallowed_output_keys
from .grid_runtime import NodeGrid, format_json, load_taxonomy
from .mcp_server import serve_stdio
from .otel_bridge import (
    export_audit_report_to_otel_spans,
    extract_audit_bundle_from_otel_spans,
)
from .report_builder import run_claim_audit


def _read_json_bounded(path: str | Path, max_bytes: int) -> Any:
    target = Path(path)
    size = target.stat().st_size
    if size > max_bytes:
        raise ValueError(f"Input file exceeds configured max_input_bytes ({size} > {max_bytes})")
    return json.loads(target.read_text(encoding="utf-8"))


def _emit_text(rendered: str, output_path: str | None = None) -> None:
    content = rendered if rendered.endswith("\n") else rendered + "\n"
    if output_path:
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    else:
        sys.stdout.write(content)


def _emit_json(payload: Any, indent: int, output_path: str | None = None) -> None:
    _emit_text(format_json(payload, indent=indent), output_path=output_path)


def _cmd_audit(args: argparse.Namespace) -> int:
    grid = NodeGrid.load_default(args.grid)
    taxonomy = load_taxonomy(args.taxonomy)
    cell = grid.resolve_cell(regime=args.regime)
    raw_input = _read_json_bounded(args.input, max_bytes=int(cell["max_input_bytes"]))
    report = run_claim_audit(
        raw_input=raw_input,
        grid=grid,
        taxonomy=taxonomy,
        regime=args.regime,
        as_of_date=args.as_of or "",
    )
    output_format = str(getattr(args, "format", "json"))
    if output_format == "sarif":
        rendered = render_sarif_210(report, indent=int(cell["json_indent"]))
        _emit_text(rendered, output_path=args.output)
    elif output_format == "junit":
        rendered = render_junit_xml(report)
        _emit_text(rendered, output_path=args.output)
    elif output_format == "otel":
        otel_env = export_audit_report_to_otel_spans(report, grid=grid)
        _emit_json(otel_env, indent=int(cell["json_indent"]), output_path=args.output)
    else:
        _emit_json(report, indent=int(cell["json_indent"]), output_path=args.output)
    return 0


def _cmd_audit_otel(args: argparse.Namespace) -> int:
    grid = NodeGrid.load_default(args.grid)
    taxonomy = load_taxonomy(args.taxonomy)
    cell = grid.resolve_cell(regime=args.regime)
    raw_trace = _read_json_bounded(args.input, max_bytes=int(cell["max_input_bytes"]))
    bundle = extract_audit_bundle_from_otel_spans(
        raw_trace,
        grid=grid,
        cell=cell,
        default_entity_id=args.entity_id,
        default_attribute_key=args.attribute_key,
    )
    report = run_claim_audit(
        raw_input=bundle,
        grid=grid,
        taxonomy=taxonomy,
        regime=args.regime,
        as_of_date=args.as_of or "",
    )
    output_format = str(getattr(args, "format", "json"))
    if output_format == "sarif":
        _emit_text(render_sarif_210(report, indent=int(cell["json_indent"])), output_path=args.output)
    elif output_format == "junit":
        _emit_text(render_junit_xml(report), output_path=args.output)
    elif output_format == "otel":
        otel_env = export_audit_report_to_otel_spans(report, grid=grid)
        _emit_json(otel_env, indent=int(cell["json_indent"]), output_path=args.output)
    else:
        _emit_json(report, indent=int(cell["json_indent"]), output_path=args.output)
    return 0


def _cmd_calibration_drift(args: argparse.Namespace) -> int:
    grid = NodeGrid.load_default(args.grid)
    cell = grid.resolve_cell(regime=args.regime)
    raw_base = _read_json_bounded(args.baseline, max_bytes=int(cell["max_input_bytes"]))
    raw_cand = _read_json_bounded(args.candidate, max_bytes=int(cell["max_input_bytes"]))
    base_records = raw_base["records"] if isinstance(raw_base, dict) else raw_base
    cand_records = raw_cand["records"] if isinstance(raw_cand, dict) else raw_cand
    result = evaluate_calibration_drift(base_records, cand_records, grid=grid, cell=cell)
    assert_no_disallowed_output_keys(result, grid.disallowed_output_keys)
    _emit_json(result, indent=int(cell["json_indent"]), output_path=args.output)
    if args.fail_on_drift and bool(result["drift_detected"]):
        return 1
    return 0


def _cmd_verify_ledger(args: argparse.Namespace) -> int:
    grid = NodeGrid.load_default(args.grid)
    cell = grid.resolve_cell(regime=args.regime)
    raw = _read_json_bounded(args.input, max_bytes=int(cell["max_input_bytes"]))
    if isinstance(raw, list):
        entries = raw
    elif isinstance(raw, dict) and "epistemic_ledger" in raw:
        entries = raw["epistemic_ledger"]["entries"]
    elif isinstance(raw, dict) and "entries" in raw:
        entries = raw["entries"]
    else:
        raise ValueError("Input must be a ledger entry list, {entries: [...]}, or an audit report")

    result = verify_ledger_chain(entries, grid=grid, cell=cell)
    payload = {
        "schema_id": "claim_ledger_verification_v1",
        "epistemic_scope_notice": grid.epistemic_scope_notice,
        "intent_inference_prohibited": grid.intent_inference_prohibited,
        "human_review_required": grid.human_review_required,
        **result,
    }
    assert_no_disallowed_output_keys(payload, grid.disallowed_output_keys)
    _emit_json(payload, indent=int(cell["json_indent"]), output_path=args.output)
    return 0 if bool(result["valid"]) else 1


def _cmd_calibrate(args: argparse.Namespace) -> int:
    grid = NodeGrid.load_default(args.grid)
    cell = grid.resolve_cell(regime=args.regime)
    raw = _read_json_bounded(args.input, max_bytes=int(cell["max_input_bytes"]))
    records = raw["records"] if isinstance(raw, dict) else raw
    result = evaluate_calibration(records, grid=grid, cell=cell)
    assert_no_disallowed_output_keys(result, grid.disallowed_output_keys)
    _emit_json(result, indent=int(cell["json_indent"]), output_path=args.output)
    return 0


def _cmd_calibrate_analog(args: argparse.Namespace) -> int:
    grid = NodeGrid.load_default(args.grid)
    overrides = (
        {"usable_confidence_floor_0_100": int(args.usable_floor)}
        if args.usable_floor is not None
        else None
    )
    cell = grid.resolve_cell(regime=args.regime, overrides=overrides)
    raw = _read_json_bounded(args.input, max_bytes=int(cell["max_input_bytes"]))
    records = raw["records"] if isinstance(raw, dict) else raw
    result = evaluate_analog_confidence_calibration(
        records,
        grid=grid,
        cell=cell,
        usable_floor_override=args.usable_floor,
    )
    assert_no_disallowed_output_keys(result, grid.disallowed_output_keys)
    _emit_json(result, indent=int(cell["json_indent"]), output_path=args.output)
    return 0


def _cmd_verify_screen_claims(args: argparse.Namespace) -> int:
    grid = NodeGrid.load_default(args.grid)
    taxonomy = load_taxonomy(args.taxonomy)
    overrides = (
        {"usable_confidence_floor_0_100": int(args.usable_floor)}
        if args.usable_floor is not None
        else None
    )
    cell = grid.resolve_cell(regime=args.regime, overrides=overrides)
    raw = _read_json_bounded(args.input, max_bytes=int(cell["max_input_bytes"]))
    result = verify_computer_use_screen_claims(
        screen_payload=raw,
        grid=grid,
        taxonomy=taxonomy,
        regime=args.regime,
        overrides=overrides,
        as_of_date=args.as_of or "",
    )
    _emit_json(result, indent=int(cell["json_indent"]), output_path=args.output)
    return 0 if result["status"] != "halted" else 1


def _cmd_sample_plan(args: argparse.Namespace) -> int:
    grid = NodeGrid.load_default(args.grid)
    cell = grid.resolve_cell(regime=args.regime)
    record_ids: list[str] | None = None
    population_size = args.population
    if args.records:
        raw_records = _read_json_bounded(args.records, max_bytes=int(cell["max_input_bytes"]))
        if isinstance(raw_records, dict):
            raw_list = raw_records.get("record_ids", raw_records.get("records", []))
        else:
            raw_list = raw_records
        record_ids = [
            str(item["id"]) if isinstance(item, dict) and "id" in item else str(item)
            for item in raw_list
        ]
        if population_size is None:
            population_size = len(record_ids)
    if population_size is None:
        population_size = int(cell["sample_default_batch_size"])

    result = build_hypergeometric_sample_plan(
        population_size=population_size,
        grid=grid,
        cell=cell,
        confidence_level=args.confidence,
        max_error_rate=args.max_error_rate,
        assumed_defect_count=args.defect_count,
        record_ids=record_ids,
        seed=args.seed or "",
    )
    assert_no_disallowed_output_keys(result, grid.disallowed_output_keys)
    _emit_json(result, indent=int(cell["json_indent"]), output_path=args.output)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="claim-consistency-auditor",
        description=(
            "Deterministic epistemic claim consistency, lineage collapse, quote span verification, "
            "contradiction detection, and calibration auditor. Human review required."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    audit_p = sub.add_parser("audit", help="Run full consistency audit on a JSON claim/source bundle.")
    audit_p.add_argument("--input", required=True, help="Path to input JSON bundle.")
    audit_p.add_argument("--output", help="Optional path to write JSON report.")
    audit_p.add_argument("--regime", default="default", help="Grid regime name.")
    audit_p.add_argument("--grid", help="Optional path to claim_audit_grid.json.")
    audit_p.add_argument("--taxonomy", help="Optional path to risk_signal_taxonomy.json.")
    audit_p.add_argument("--as-of", dest="as_of", help="Reference ISO date (YYYY-MM-DD) for staleness.")
    audit_p.add_argument(
        "--format",
        choices=("json", "sarif", "junit", "otel"),
        default="json",
        help="Output report format (default: json).",
    )
    audit_p.set_defaults(handler=_cmd_audit)

    verify_p = sub.add_parser("verify-ledger", help="Verify SHA-256 chain integrity of an epistemic ledger.")
    verify_p.add_argument("--input", required=True, help="Path to report or ledger JSON.")
    verify_p.add_argument("--output", help="Optional path to write verification JSON.")
    verify_p.add_argument("--regime", default="default", help="Grid regime name.")
    verify_p.add_argument("--grid", help="Optional path to claim_audit_grid.json.")
    verify_p.set_defaults(handler=_cmd_verify_ledger)

    cal_p = sub.add_parser("calibrate", help="Compute Brier score, log-loss, and peer-family diversity.")
    cal_p.add_argument("--input", required=True, help="Path to calibration records JSON.")
    cal_p.add_argument("--output", help="Optional path to write calibration JSON.")
    cal_p.add_argument("--regime", default="default", help="Grid regime name.")
    cal_p.add_argument("--grid", help="Optional path to claim_audit_grid.json.")
    cal_p.set_defaults(handler=_cmd_calibrate)

    samp_p = sub.add_parser("sample-plan", help="Compute exact hypergeometric spot-check sample plan.")
    samp_p.add_argument("--population", type=int, help="Population size N.")
    samp_p.add_argument("--confidence", type=float, help="Target confidence level in (0, 1).")
    samp_p.add_argument("--max-error-rate", dest="max_error_rate", type=float, help="Tolerable error rate.")
    samp_p.add_argument("--defect-count", dest="defect_count", type=int, help="Explicit assumed defect count.")
    samp_p.add_argument("--records", help="Optional JSON file with record IDs for deterministic draw.")
    samp_p.add_argument("--seed", default="", help="Deterministic hash seed for record selection.")
    samp_p.add_argument("--output", help="Optional path to write sample plan JSON.")
    samp_p.add_argument("--regime", default="default", help="Grid regime name.")
    samp_p.add_argument("--grid", help="Optional path to claim_audit_grid.json.")
    samp_p.set_defaults(handler=_cmd_sample_plan)

    mcp_p = sub.add_parser("serve-mcp", help="Run zero-dependency stdio JSON-RPC 2.0 MCP server.")
    mcp_p.add_argument("--grid", help="Optional path to claim_audit_grid.json.")
    mcp_p.add_argument("--taxonomy", help="Optional path to risk_signal_taxonomy.json.")
    mcp_p.set_defaults(handler=_cmd_serve_mcp)

    otel_p = sub.add_parser("audit-otel", help="Extract claims and sources from OpenTelemetry/OTLP spans and run audit.")
    otel_p.add_argument("--input", required=True, help="Path to OTLP or span list JSON file.")
    otel_p.add_argument("--output", help="Optional path to write audit output.")
    otel_p.add_argument("--entity-id", dest="entity_id", default="trace_subject", help="Default entity ID when omitted.")
    otel_p.add_argument("--attribute-key", dest="attribute_key", default="reported_metric", help="Default attribute key.")
    otel_p.add_argument("--regime", default="default", help="Grid regime name.")
    otel_p.add_argument("--grid", help="Optional path to claim_audit_grid.json.")
    otel_p.add_argument("--taxonomy", help="Optional path to risk_signal_taxonomy.json.")
    otel_p.add_argument("--as-of", dest="as_of", help="Reference ISO date (YYYY-MM-DD) for staleness.")
    otel_p.add_argument("--format", choices=("json", "sarif", "junit", "otel"), default="json", help="Output format.")
    otel_p.set_defaults(handler=_cmd_audit_otel)

    drift_p = sub.add_parser("calibration-drift", help="Compare baseline vs candidate calibration windows for Brier/log-loss drift.")
    drift_p.add_argument("--baseline", required=True, help="Baseline calibration records JSON.")
    drift_p.add_argument("--candidate", required=True, help="Candidate calibration records JSON.")
    drift_p.add_argument("--output", help="Optional path to write drift report JSON.")
    drift_p.add_argument("--regime", default="default", help="Grid regime name.")
    drift_p.add_argument("--grid", help="Optional path to claim_audit_grid.json.")
    drift_p.add_argument("--fail-on-drift", action="store_true", help="Exit 1 when drift_detected is true.")
    drift_p.set_defaults(handler=_cmd_calibration_drift)

    cal_analog_p = sub.add_parser(
        "calibrate-analog",
        help="Evaluate continuous 0-100 analog confidence calibration against the 70/100 default usable floor.",
    )
    cal_analog_p.add_argument("--input", required=True, help="Path to 0-100 analog calibration records JSON.")
    cal_analog_p.add_argument("--output", help="Optional path to write analog calibration report JSON.")
    cal_analog_p.add_argument("--regime", default="default", help="Grid regime name.")
    cal_analog_p.add_argument("--usable-floor", dest="usable_floor", type=int, help="Usable confidence floor (0-100).")
    cal_analog_p.add_argument("--grid", help="Optional path to claim_audit_grid.json.")
    cal_analog_p.set_defaults(handler=_cmd_calibrate_analog)

    cu_p = sub.add_parser(
        "verify-screen-claims",
        help="Audit Computer-Use screen claims with OS-14 scrubbing, fail-closed handoff gates, and 0-100 analog calibration.",
    )
    cu_p.add_argument("--input", required=True, help="Path to Computer-Use screen payload JSON.")
    cu_p.add_argument("--output", help="Optional path to write screen-claim receipt JSON.")
    cu_p.add_argument("--regime", default="default", help="Grid regime name.")
    cu_p.add_argument("--usable-floor", dest="usable_floor", type=int, help="Usable confidence floor (0-100).")
    cu_p.add_argument("--as-of", dest="as_of", help="Reference ISO date (YYYY-MM-DD) for staleness.")
    cu_p.add_argument("--grid", help="Optional path to claim_audit_grid.json.")
    cu_p.add_argument("--taxonomy", help="Optional path to risk_signal_taxonomy.json.")
    cu_p.set_defaults(handler=_cmd_verify_screen_claims)

    return parser


def _cmd_serve_mcp(args: argparse.Namespace) -> int:
    grid = NodeGrid.load_default(args.grid)
    taxonomy = load_taxonomy(args.taxonomy)
    return serve_stdio(grid, taxonomy)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
