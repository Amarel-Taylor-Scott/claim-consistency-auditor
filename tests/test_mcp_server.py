"""Tests for the zero-dependency stdio JSON-RPC 2.0 MCP server."""

from __future__ import annotations

import io
import json

from claim_consistency_auditor.grid_runtime import NodeGrid, load_taxonomy
from claim_consistency_auditor.mcp_server import handle_rpc_message, serve_stdio


def test_mcp_initialize_list_and_sample_plan_roundtrip() -> None:
    grid = NodeGrid.load_default()
    taxonomy = load_taxonomy()

    init_resp = handle_rpc_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, grid, taxonomy)
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["name"] == "claim-consistency-auditor"

    notif = handle_rpc_message({"jsonrpc": "2.0", "method": "notifications/initialized"}, grid, taxonomy)
    assert notif is None

    tools_resp = handle_rpc_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, grid, taxonomy)
    assert tools_resp is not None
    names = {t["name"] for t in tools_resp["result"]["tools"]}
    assert names == {
        "audit_claim_bundle",
        "verify_epistemic_ledger",
        "evaluate_calibration",
        "hypergeometric_sample_plan",
        "evaluate_analog_calibration",
        "verify_screen_claims",
    }

    call_resp = handle_rpc_message(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "hypergeometric_sample_plan", "arguments": {"population_size": 100}},
        },
        grid,
        taxonomy,
    )
    assert call_resp is not None
    assert call_resp["result"]["isError"] is False
    structured = call_resp["result"]["structuredContent"]
    assert structured["intent_inference_prohibited"] is True
    assert structured["sample_size"] > 0


def test_mcp_stdio_handles_parse_error_and_unknown_tool() -> None:
    grid = NodeGrid.load_default()
    taxonomy = load_taxonomy()
    inp = io.StringIO(
        "{not-json}\n"
        + json.dumps({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "missing_tool"}})
        + "\n"
    )
    out = io.StringIO()
    assert serve_stdio(grid, taxonomy, stdin=inp, stdout=out) == 0
    lines = [json.loads(ln) for ln in out.getvalue().splitlines()]
    assert len(lines) == 2
    assert lines[0]["error"]["code"] == -32700
    assert lines[1]["error"]["code"] == -32602
