"""Anti-pseudoscience negative assertions and taxonomy-driven linguistic risk triage tests."""

from __future__ import annotations

import pytest

from claim_consistency_auditor.gates import (
    assert_no_disallowed_output_keys,
    find_disallowed_output_keys,
)
from claim_consistency_auditor.grid_runtime import NodeGrid, load_taxonomy
from claim_consistency_auditor.linguistic_risk_triage import triage_linguistic_risk_cues
from claim_consistency_auditor.report_builder import run_claim_audit
from claim_consistency_auditor.schema import ClaimRecord


def test_taxonomy_contract_is_explicitly_non_diagnostic() -> None:
    taxonomy = load_taxonomy()
    contract = taxonomy["non_diagnostic_contract"]
    assert contract["is_lie_detector"] is False
    assert contract["estimates_deception_probability"] is False
    assert contract["infers_speaker_intent"] is False
    assert contract["scores_individual_credibility"] is False
    assert contract["uses_pronoun_deception_heuristics"] is False


def test_triage_returns_rule_ids_and_spans_without_pronoun_lie_heuristics() -> None:
    grid = NodeGrid.load_default()
    taxonomy = load_taxonomy()
    cell = grid.resolve_cell("default")
    claims = [
        ClaimRecord(
            claim_id="clm_pronouns",
            entity_id="ent_1",
            text="I think we checked my log entries and they matched our recorded value of 42 units.",
        ),
        ClaimRecord(
            claim_id="clm_cues",
            entity_id="ent_1",
            text="Experts say the process always completes recently and mistakes were made.",
        ),
    ]
    cues = triage_linguistic_risk_cues(claims, grid=grid, taxonomy=taxonomy, cell=cell)
    assert [c for c in cues if c["claim_id"] == "clm_pronouns"] == []

    cue_ids = {c["rule_id"] for c in cues if c["claim_id"] == "clm_cues"}
    assert "SIG_UNATTRIBUTED_CONSENSUS" in cue_ids
    assert "SIG_UNQUANTIFIED_ABSOLUTE" in cue_ids
    assert "SIG_TEMPORAL_AMBIGUITY" in cue_ids
    assert "SIG_ACTOR_OMISSION" in cue_ids

    for item in cues:
        assert isinstance(item["span_start"], int)
        assert isinstance(item["span_end"], int)
        assert item["span_end"] > item["span_start"]
        assert "non_diagnostic_note" in item
        assert find_disallowed_output_keys(item, grid.disallowed_output_keys) == []


def test_report_mandates_scope_flags_and_blocks_disallowed_keys() -> None:
    grid = NodeGrid.load_default()
    report = run_claim_audit(
        {
            "as_of_date": "2026-12-20",
            "sources": [
                {
                    "source_id": "s1",
                    "published_at": "2026-12-10",
                    "text": "Experts say the process always finishes on time.",
                }
            ],
            "claims": [
                {
                    "claim_id": "c1",
                    "entity_id": "e1",
                    "text": "Experts say the process always finishes on time.",
                    "citations": [{"source_id": "s1", "quote": "process always finishes on time"}],
                }
            ],
        },
        grid=grid,
    )
    assert report["intent_inference_prohibited"] is True
    assert report["human_review_required"] is True
    assert "does NOT perform" in report["epistemic_scope_notice"]
    assert all(flag is False for flag in report["anti_pseudoscience_contract"].values())
    assert find_disallowed_output_keys(report, grid.disallowed_output_keys) == []

    with pytest.raises(ValueError, match="Disallowed pseudoscience output keys"):
        assert_no_disallowed_output_keys({"nested": {"lie_score": 0.9}}, grid.disallowed_output_keys)
