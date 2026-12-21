"""Pure-stdlib stdio JSON-RPC 2.0 MCP server for claim-consistency-auditor."""

from __future__ import annotations

import json
import sys
from typing import Any, Mapping, Sequence, TextIO

from .calibration import (
    build_hypergeometric_sample_plan,
    evaluate_analog_confidence_calibration,
    evaluate_calibration,
)
from .computer_use_verifier import verify_computer_use_screen_claims
from .epistemic_ledger import verify_ledger_chain
from .gates import assert_no_disallowed_output_keys
from .grid_runtime import NodeGrid, format_json, load_taxonomy
from .report_builder import run_claim_audit


def build_tool_definitions() -> list[dict[str, Any]]:
    """Return MCP tool schemas for deterministic epistemic verification."""
    return [
        {
            "name": "audit_claim_bundle",
            "description": (
                "Audit a claim/source JSON bundle for quote-span grounding, syndicated lineage collapse (n_eff), "
                "temporal/numeric/polarity/scope contradictions, stealth-codepoint injection quarantine, and SHA-256 ledger integrity. "
                "No lie scores or intent inference."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "bundle": {"type": "object"},
                    "regime": {"type": "string"},
                    "as_of_date": {"type": "string"},
                },
                "required": ["bundle"],
            },
        },
        {
            "name": "verify_epistemic_ledger",
            "description": "Verify the SHA-256 chain integrity of an epistemic ledger or audit report.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "entries": {"type": "array", "items": {"type": "object"}},
                    "regime": {"type": "string"},
                },
                "required": ["entries"],
            },
        },
        {
            "name": "evaluate_calibration",
            "description": "Compute exact Decimal Brier score, clamped log-loss, abstention rate, and Simpson peer-family diversity.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "records": {"type": "array", "items": {"type": "object"}},
                    "regime": {"type": "string"},
                },
                "required": ["records"],
            },
        },
        {
            "name": "hypergeometric_sample_plan",
            "description": "Compute an exact zero-acceptance hypergeometric spot-check sample size and deterministic draw.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "population_size": {"type": "integer"},
                    "confidence_level": {"type": "number"},
                    "max_error_rate": {"type": "number"},
                    "assumed_defect_count": {"type": "integer"},
                    "seed": {"type": "string"},
                    "regime": {"type": "string"},
                },
                "required": ["population_size"],
            },
        },
        {
            "name": "evaluate_analog_calibration",
            "description": "Evaluate continuous 0-100% analog confidence calibration against the 70% default usable floor with SHA-256 receipt.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "records": {"type": "array", "items": {"type": "object"}},
                    "usable_confidence_floor_0_100": {"type": "integer"},
                    "regime": {"type": "string"},
                },
                "required": ["records"],
            },
        },
        {
            "name": "verify_screen_claims",
            "description": "Audit Computer-Use screen claims with OS-14 secret scrubbing, fail-closed human-handoff gates, and 0-100% pre-click confidence receipts.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "screen_payload": {"type": "object"},
                    "regime": {"type": "string"},
                    "as_of_date": {"type": "string"},
                },
                "required": ["screen_payload"],
            },
        },
    ]


class _UnknownToolError(Exception):
    """Raised only when an MCP tools/call references an unregistered tool name."""


def _call_tool(
    name: str,
    arguments: Mapping[str, Any],
    grid: NodeGrid,
    taxonomy: Mapping[str, Any],
) -> dict[str, Any]:
    regime = str(arguments.get("regime") or "default")
    cell = grid.resolve_cell(regime=regime)
    if name == "audit_claim_bundle":
        bundle = arguments.get("bundle")
        if not isinstance(bundle, Mapping):
            raise ValueError("bundle must be an object")
        return run_claim_audit(
            raw_input=dict(bundle),
            grid=grid,
            taxonomy=taxonomy,
            regime=regime,
            as_of_date=str(arguments.get("as_of_date") or ""),
        )
    if name == "verify_epistemic_ledger":
        entries = arguments.get("entries")
        if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
            raise ValueError("entries must be an array")
        res = verify_ledger_chain(list(entries), grid=grid, cell=cell)
        out = {
            "schema_id": "claim_ledger_verification_v1",
            "epistemic_scope_notice": grid.epistemic_scope_notice,
            "intent_inference_prohibited": grid.intent_inference_prohibited,
            "human_review_required": grid.human_review_required,
            **res,
        }
        assert_no_disallowed_output_keys(out, grid.disallowed_output_keys)
        return out
    if name == "evaluate_calibration":
        records = arguments.get("records")
        if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
            raise ValueError("records must be an array")
        res = evaluate_calibration(list(records), grid=grid, cell=cell)
        assert_no_disallowed_output_keys(res, grid.disallowed_output_keys)
        return res
    if name == "hypergeometric_sample_plan":
        pop = arguments.get("population_size")
        if not isinstance(pop, int) or isinstance(pop, bool):
            raise ValueError("population_size must be an integer")
        res = build_hypergeometric_sample_plan(
            population_size=pop,
            grid=grid,
            cell=cell,
            confidence_level=arguments.get("confidence_level"),
            max_error_rate=arguments.get("max_error_rate"),
            assumed_defect_count=arguments.get("assumed_defect_count"),
            seed=str(arguments.get("seed") or ""),
        )
        assert_no_disallowed_output_keys(res, grid.disallowed_output_keys)
        return res
    if name == "evaluate_analog_calibration":
        records = arguments.get("records")
        if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
            raise ValueError("records must be an array")
        raw_floor = arguments.get("usable_confidence_floor_0_100")
        floor_override = None if raw_floor is None else int(raw_floor)
        res = evaluate_analog_confidence_calibration(
            list(records),
            grid=grid,
            cell=cell,
            usable_floor_override=floor_override,
        )
        assert_no_disallowed_output_keys(res, grid.disallowed_output_keys)
        return res
    if name == "verify_screen_claims":
        payload = arguments.get("screen_payload")
        if not isinstance(payload, Mapping):
            raise ValueError("screen_payload must be an object")
        return verify_computer_use_screen_claims(
            screen_payload=dict(payload),
            grid=grid,
            taxonomy=taxonomy,
            regime=regime,
            as_of_date=str(arguments.get("as_of_date") or ""),
        )
    raise _UnknownToolError(name)


def handle_rpc_message(
    msg: Any,
    grid: NodeGrid,
    taxonomy: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 MCP message and return response dict (or None for notifications)."""
    proto = dict(grid._raw.get("mcp_protocol", {}))
    jrpc = str(proto["jsonrpc_version"])
    if not isinstance(msg, Mapping):
        return {"jsonrpc": jrpc, "id": None, "error": {"code": int(proto["err_invalid_request"]), "message": "Invalid request"}}

    req_id = msg.get("id")
    method = str(msg.get("method") or "")
    params = msg.get("params") if isinstance(msg.get("params"), Mapping) else {}

    if method.startswith("notifications/") or req_id is None and method in ("initialized",):
        return None

    if method == "initialize":
        return {
            "jsonrpc": jrpc,
            "id": req_id,
            "result": {
                "protocolVersion": str(proto["protocol_version"]),
                "capabilities": {"tools": {}},
                "serverInfo": {
                    "name": str(proto["server_name"]),
                    "version": str(proto["server_version"]),
                },
            },
        }
    if method == "ping":
        return {"jsonrpc": jrpc, "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": jrpc, "id": req_id, "result": {"tools": build_tool_definitions()}}
    if method == "tools/call":
        tname = str(params.get("name") or "")
        args = params.get("arguments") if isinstance(params.get("arguments"), Mapping) else {}
        try:
            payload = _call_tool(tname, args, grid, taxonomy)
            return {
                "jsonrpc": jrpc,
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": format_json(payload, indent=0)}],
                    "structuredContent": payload,
                    "isError": False,
                },
            }
        except _UnknownToolError:
            return {"jsonrpc": jrpc, "id": req_id, "error": {"code": int(proto["err_invalid_params"]), "message": f"Unknown tool: {tname}"}}
        except Exception as exc:
            return {
                "jsonrpc": jrpc,
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                },
            }
    return {"jsonrpc": jrpc, "id": req_id, "error": {"code": int(proto["err_method_not_found"]), "message": f"Method not found: {method}"}}


def serve_stdio(
    grid: NodeGrid,
    taxonomy: Mapping[str, Any],
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
) -> int:
    """Serve newline-delimited JSON-RPC 2.0 MCP requests over stdio."""
    in_stream = stdin or sys.stdin
    out_stream = stdout or sys.stdout
    proto = dict(grid._raw.get("mcp_protocol", {}))
    jrpc = str(proto["jsonrpc_version"])
    err_parse = int(proto["err_parse"])

    for line in in_stream:
        raw = line.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            resp: dict[str, Any] | None = {"jsonrpc": jrpc, "id": None, "error": {"code": err_parse, "message": "Parse error"}}
        else:
            resp = handle_rpc_message(msg, grid, taxonomy)
        if resp is not None:
            out_stream.write(json.dumps(resp, separators=(",", ":")) + "\n")
            out_stream.flush()
    return 0
