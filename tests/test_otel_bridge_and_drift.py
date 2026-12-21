"""Tests for OpenTelemetry gen_ai.* / OTLP span bridge, atomic claim decomposer, and calibration drift."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from claim_consistency_auditor import (
    NodeGrid,
    decompose_passage_to_atomic_claims,
    evaluate_calibration_drift,
    export_audit_report_to_otel_spans,
    extract_audit_bundle_from_otel_spans,
    load_taxonomy,
    run_claim_audit,
)
from claim_consistency_auditor.cli import main as cli_main


def test_atomic_claim_decomposer_extracts_citations_numbers_dates_and_polarity() -> None:
    grid = NodeGrid.load_default()
    cell = grid.resolve_cell()
    passage = (
        '[SRC-A] Effective 2026-11-15, dispatch charges "$149 upfront" for emergency calls; '
        '[SRC-B] Effective 2026-11-15, dispatch does not charge $89 for emergency calls.'
    )
    claims = decompose_passage_to_atomic_claims(
        passage,
        entity_id="service_unit_alpha",
        grid=grid,
        cell=cell,
        attribute_key="dispatch_fee",
    )
    assert len(claims) == 2
    assert claims[0]["source_ids"] == ["SRC-A"]
    assert claims[0]["value_num"] == "149"
    assert claims[0]["unit"] == "usd"
    assert claims[0]["effective_date"] == "2026-11-15"
    assert claims[0]["polarity"] == "positive"
    assert claims[0]["citations"] == [{"source_id": "SRC-A", "quote": "$149 upfront"}]

    assert claims[1]["source_ids"] == ["SRC-B"]
    assert claims[1]["value_num"] == "89"
    assert claims[1]["polarity"] == "negative"


def test_otlp_spans_to_audit_report_and_otlp_export() -> None:
    grid = NodeGrid.load_default()
    taxonomy = load_taxonomy()
    cell = grid.resolve_cell()

    otlp_payload = {
        "resourceSpans": [
            {
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                "spanId": "ret_1",
                                "name": "rag.retrieve",
                                "attributes": [
                                    {
                                        "key": "retrieval.documents",
                                        "value": {
                                            "stringValue": json.dumps(
                                                [
                                                    {
                                                        "source_id": "DOC-1",
                                                        "text": "Controller memo states service charge is $149 upfront for emergency dispatch.",
                                                        "peer_family": "ledger_family",
                                                        "published_at": "2026-12-01",
                                                    },
                                                    {
                                                        "source_id": "DOC-2",
                                                        "text": "Archived promo card states service charge is $89 for seasonal visits.",
                                                        "peer_family": "promo_family",
                                                        "published_at": "2026-10-01",
                                                    },
                                                ]
                                            )
                                        },
                                    }
                                ],
                            },
                            {
                                "spanId": "gen_1",
                                "name": "gen_ai.chat",
                                "attributes": [
                                    {"key": "gen_ai.entity_id", "value": {"stringValue": "org_alpha"}},
                                    {"key": "gen_ai.attribute_key", "value": {"stringValue": "service_charge"}},
                                    {
                                        "key": "gen_ai.completion",
                                        "value": {
                                            "stringValue": (
                                                '[DOC-1] Memo states "service charge is $149 upfront" ($149); '
                                                '[DOC-2] Promo states "service charge is $89" ($89).'
                                            )
                                        },
                                    },
                                ],
                            },
                        ]
                    }
                ]
            }
        ]
    }

    bundle = extract_audit_bundle_from_otel_spans(otlp_payload, grid=grid, cell=cell)
    assert len(bundle["sources"]) == 2
    assert len(bundle["claims"]) == 2

    report = run_claim_audit(raw_input=bundle, grid=grid, taxonomy=taxonomy, as_of_date="2026-12-20")
    assert report["summary"]["total_claims"] == 2
    assert report["summary"]["contradiction_count"] >= 1

    exported = export_audit_report_to_otel_spans(report, grid=grid, trace_id="t-100")
    assert exported["schema_id"] == "claim_audit_otlp_export_v1"
    spans_out = exported["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert len(spans_out) == 3
    assert spans_out[0]["name"] == "gen_ai.claim_consistency_audit"


def test_calibration_drift_stable_vs_alert_and_cli(tmp_path: Path) -> None:
    grid = NodeGrid.load_default()
    cell = grid.resolve_cell()

    baseline = [
        {"id": "r1", "probability": "0.90", "outcome": 1, "peer_family": "fam_a"},
        {"id": "r2", "probability": "0.10", "outcome": 0, "peer_family": "fam_b"},
        {"id": "r3", "probability": "0.85", "outcome": 1, "peer_family": "fam_c"},
    ]
    stable_cand = [
        {"id": "c1", "probability": "0.88", "outcome": 1, "peer_family": "fam_a"},
        {"id": "c2", "probability": "0.12", "outcome": 0, "peer_family": "fam_b"},
        {"id": "c3", "probability": "0.84", "outcome": 1, "peer_family": "fam_c"},
    ]
    degraded_cand = [
        {"id": "d1", "probability": "0.92", "outcome": 0, "peer_family": "fam_a"},
        {"id": "d2", "probability": "0.15", "outcome": 1, "peer_family": "fam_a"},
    ]

    stable_res = evaluate_calibration_drift(baseline, stable_cand, grid=grid, cell=cell)
    assert stable_res["drift_status"] == "stable"
    assert stable_res["drift_detected"] is False

    alert_res = evaluate_calibration_drift(baseline, degraded_cand, grid=grid, cell=cell)
    assert alert_res["drift_status"] == "drift_alert"
    assert alert_res["drift_detected"] is True
    assert "brier_score_degradation" in alert_res["triggered_drift_axes"]
    assert "peer_family_diversity_below_minimum" in alert_res["triggered_drift_axes"]

    base_p = tmp_path / "base.json"
    deg_p = tmp_path / "deg.json"
    out_p = tmp_path / "drift.json"
    base_p.write_text(json.dumps({"records": baseline}), encoding="utf-8")
    deg_p.write_text(json.dumps({"records": degraded_cand}), encoding="utf-8")

    rc = cli_main(["calibration-drift", "--baseline", str(base_p), "--candidate", str(deg_p), "--fail-on-drift", "--output", str(out_p)])
    assert rc == 1
    written = json.loads(out_p.read_text(encoding="utf-8"))
    assert written["drift_detected"] is True
