"""Tests covering all 5 epistemic ledger statuses, SHA-256 chain integrity, and tamper detection."""

from __future__ import annotations

import copy

from claim_consistency_auditor.epistemic_ledger import verify_ledger_chain
from claim_consistency_auditor.grid_runtime import NodeGrid
from claim_consistency_auditor.report_builder import run_claim_audit


def _build_five_status_bundle() -> dict:
    return {
        "as_of_date": "2026-12-20",
        "timestamp_utc": "2026-12-20T00:00:00Z",
        "sources": [
            {
                "source_id": "s_alpha",
                "origin_id": "orig_alpha",
                "peer_family": "family_a",
                "published_at": "2026-12-10",
                "text": "Node alpha processed 100 units with zero dropped packets.",
            },
            {
                "source_id": "s_beta",
                "origin_id": "orig_beta",
                "peer_family": "family_b",
                "published_at": "2026-12-11",
                "text": "Independent telemetry confirmed node alpha handled one hundred units cleanly.",
            },
            {
                "source_id": "s_single",
                "origin_id": "orig_single",
                "peer_family": "family_c",
                "published_at": "2026-12-12",
                "text": "Single archive entry reports storage headroom at 45 percent.",
            },
            {
                "source_id": "s_stale",
                "origin_id": "orig_stale",
                "peer_family": "family_d",
                "published_at": "2024-01-01",
                "text": "Older report recorded disk throughput of 88 units per second.",
            },
        ],
        "claims": [
            {
                "claim_id": "c_corroborated",
                "entity_id": "ent_1",
                "text": "Node alpha processed 100 units.",
                "citations": [
                    {"source_id": "s_alpha", "quote": "Node alpha processed 100 units"},
                    {"source_id": "s_beta", "quote": "node alpha handled one hundred units"},
                ],
            },
            {
                "claim_id": "c_span_only",
                "entity_id": "ent_2",
                "text": "Storage headroom stood at 45 percent.",
                "citations": [
                    {"source_id": "s_single", "quote": "storage headroom at 45 percent"},
                ],
            },
            {
                "claim_id": "c_uncorroborated",
                "entity_id": "ent_3",
                "text": "Disk throughput measured 88 units per second.",
                "citations": [
                    {"source_id": "s_stale", "quote": "disk throughput of 88 units per second"},
                ],
            },
            {
                "claim_id": "c_conflict_left",
                "entity_id": "ent_4",
                "attribute_key": "error_count",
                "value_num": "5",
                "unit": "count",
                "text": "Error count was 5.",
                "source_ids": ["s_alpha"],
            },
            {
                "claim_id": "c_conflict_right",
                "entity_id": "ent_4",
                "attribute_key": "error_count",
                "value_num": "20",
                "unit": "count",
                "text": "Error count was 20.",
                "source_ids": ["s_beta"],
            },
            {
                "claim_id": "c_abstain",
                "entity_id": "ent_5",
                "text": "Unsourced statement with no references.",
            },
        ],
    }


def test_ledger_exercises_all_five_statuses_and_is_deterministic() -> None:
    bundle = _build_five_status_bundle()
    report_a = run_claim_audit(bundle)
    report_b = run_claim_audit(bundle)
    assert report_a == report_b

    statuses = {entry["claim_id"]: entry["status"] for entry in report_a["epistemic_ledger"]["entries"]}
    assert statuses["c_corroborated"] == "corroborated_independent"
    assert statuses["c_span_only"] == "verified_by_span"
    assert statuses["c_uncorroborated"] == "single_lineage_uncorroborated"
    assert statuses["c_conflict_left"] == "contested_conflict"
    assert statuses["c_conflict_right"] == "contested_conflict"
    assert statuses["c_abstain"] == "insufficient_evidence_abstain"
    assert report_a["epistemic_ledger"]["chain_verification"]["valid"] is True


def test_ledger_chain_detects_tampering() -> None:
    grid = NodeGrid.load_default()
    report = run_claim_audit(_build_five_status_bundle(), grid=grid)
    tampered = copy.deepcopy(report["epistemic_ledger"]["entries"])
    tampered[0]["status"] = "verified_by_span"
    check = verify_ledger_chain(tampered, grid=grid)
    assert check["valid"] is False
    assert check["errors"]


def test_ledger_entries_include_dual_channel_analog_profiles() -> None:
    report = run_claim_audit(_build_five_status_bundle())
    by_id = {e["claim_id"]: e["analog_profile"] for e in report["epistemic_ledger"]["entries"]}
    assert by_id["c_corroborated"]["support_strength_0_100"] > by_id["c_span_only"]["support_strength_0_100"]
    assert by_id["c_corroborated"]["tension_index_0_100"] == 0.0
    assert by_id["c_conflict_left"]["refutation_strength_0_100"] > 0.0
    assert by_id["c_conflict_left"]["tension_index_0_100"] > 0.0
    assert by_id["c_abstain"]["support_strength_0_100"] == 0.0
    assert by_id["c_abstain"]["tension_index_0_100"] == 0.0
    assert by_id["c_abstain"]["source_independence_0_100"] is None
    assert by_id["c_uncorroborated"]["refutation_strength_0_100"] > 0.0
    assert report["epistemic_ledger"]["analog_summary"]["mean_confidence_0_100"] is not None
