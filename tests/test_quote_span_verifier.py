"""Tests for exact and normalized quote span verification and staleness cutoffs."""

from __future__ import annotations

from claim_consistency_auditor.grid_runtime import NodeGrid
from claim_consistency_auditor.quote_span_verifier import verify_quote_spans
from claim_consistency_auditor.schema import CitationSpan, ClaimRecord, SourceRecord


def test_exact_and_normalized_quote_matches() -> None:
    grid = NodeGrid.load_default()
    cell = grid.resolve_cell("default")
    sources = [
        SourceRecord(
            source_id="src_1",
            published_at="2026-12-01",
            text="Observed latency dropped to 42 ms across every shard after indexing.",
        ),
        SourceRecord(
            source_id="src_2",
            published_at="2026-12-10",
            text="Error\u200b rate  remained at \uff10.\uff12 percent during peak load.",
        ),
    ]
    claims = [
        ClaimRecord(
            claim_id="clm_exact",
            entity_id="svc_a",
            text="Latency dropped to 42 ms.",
            citations=(CitationSpan(source_id="src_1", quote="latency dropped to 42 ms"),),
        ),
        ClaimRecord(
            claim_id="clm_norm",
            entity_id="svc_a",
            text="Error rate stayed at 0.2 percent.",
            citations=(CitationSpan(source_id="src_2", quote="error rate remained at 0.2 percent"),),
        ),
    ]
    results = verify_quote_spans(claims, sources, grid=grid, cell=cell, as_of_date_str="2026-12-20")
    by_id = {item["claim_id"]: item for item in results}

    assert by_id["clm_exact"]["match_mode"] == "exact"
    assert by_id["clm_exact"]["span_space"] == "raw"
    assert by_id["clm_exact"]["quote_verified"] is True

    assert by_id["clm_norm"]["match_mode"] == "normalized"
    assert by_id["clm_norm"]["span_space"] == "normalized"
    assert by_id["clm_norm"]["quote_verified"] is True


def test_staleness_future_missing_and_too_short_fail_verification() -> None:
    grid = NodeGrid.load_default()
    cell = grid.resolve_cell("default")
    sources = [
        SourceRecord(
            source_id="src_stale",
            published_at="2025-01-01",
            text="Archived measurement value remained 95 units in the prior cycle.",
        ),
        SourceRecord(
            source_id="src_future",
            published_at="2027-06-01",
            text="Projected artifact note specifies 110 units after release.",
        ),
    ]
    claims = [
        ClaimRecord(
            claim_id="clm_stale",
            entity_id="ent_1",
            text="Stale claim.",
            citations=(CitationSpan(source_id="src_stale", quote="measurement value remained 95 units"),),
        ),
        ClaimRecord(
            claim_id="clm_future",
            entity_id="ent_1",
            text="Future claim.",
            citations=(CitationSpan(source_id="src_future", quote="specifies 110 units after release"),),
        ),
        ClaimRecord(
            claim_id="clm_missing",
            entity_id="ent_1",
            text="Missing source claim.",
            citations=(CitationSpan(source_id="src_missing", quote="missing source quote span"),),
        ),
        ClaimRecord(
            claim_id="clm_short",
            entity_id="ent_1",
            text="Short quote claim.",
            citations=(CitationSpan(source_id="src_stale", quote="95"),),
        ),
    ]
    results = verify_quote_spans(claims, sources, grid=grid, cell=cell, as_of_date_str="2026-12-20")
    by_id = {item["claim_id"]: item for item in results}

    assert by_id["clm_stale"]["text_matched"] is True
    assert by_id["clm_stale"]["is_stale"] is True
    assert by_id["clm_stale"]["quote_verified"] is False

    assert by_id["clm_future"]["future_dated"] is True
    assert by_id["clm_future"]["quote_verified"] is False

    assert by_id["clm_missing"]["match_mode"] == "missing_source"
    assert by_id["clm_missing"]["quote_verified"] is False

    assert by_id["clm_short"]["match_mode"] == "quote_too_short"
    assert by_id["clm_short"]["too_short"] is True
    assert by_id["clm_short"]["quote_verified"] is False
