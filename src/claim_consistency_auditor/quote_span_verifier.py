"""Exact and normalized quote span verification with source staleness cutoff enforcement."""

from __future__ import annotations

from datetime import date
from typing import Any, Iterable, Mapping

from .grid_runtime import NodeGrid, sha256_hex
from .schema import ClaimRecord, SourceRecord, canonicalize_text


def parse_iso_date(raw_value: str) -> date | None:
    """Parse an ISO date or timestamp prefix into a calendar date without fixed slice lengths."""
    cleaned = raw_value.strip()
    if not cleaned:
        return None
    date_part = cleaned.split("T", 1)[0].split(" ", 1)[0]
    try:
        return date.fromisoformat(date_part)
    except ValueError:
        return None


def _evaluate_staleness(
    source: SourceRecord,
    as_of_date: date | None,
    max_age_days: int,
) -> dict[str, Any]:
    raw_source_date = source.published_at or source.retrieved_at
    parsed_source_date = parse_iso_date(raw_source_date)
    if parsed_source_date is None:
        return {
            "date_status": "undated",
            "source_date": "",
            "as_of_date": as_of_date.isoformat() if as_of_date else "",
            "age_days": None,
            "staleness_cutoff_days": max_age_days,
            "is_stale": False,
            "future_dated": False,
        }
    if as_of_date is None:
        return {
            "date_status": "reference_date_absent",
            "source_date": parsed_source_date.isoformat(),
            "as_of_date": "",
            "age_days": None,
            "staleness_cutoff_days": max_age_days,
            "is_stale": False,
            "future_dated": False,
        }
    age_days = (as_of_date - parsed_source_date).days
    future_dated = age_days < 0
    is_stale = age_days > max_age_days
    if future_dated:
        date_status = "future_dated"
    elif is_stale:
        date_status = "stale"
    else:
        date_status = "fresh"
    return {
        "date_status": date_status,
        "source_date": parsed_source_date.isoformat(),
        "as_of_date": as_of_date.isoformat(),
        "age_days": age_days,
        "staleness_cutoff_days": max_age_days,
        "is_stale": is_stale,
        "future_dated": future_dated,
    }


def verify_quote_spans(
    claims: Iterable[ClaimRecord],
    sources: Iterable[SourceRecord],
    grid: NodeGrid,
    cell: Mapping[str, Any],
    as_of_date_str: str = "",
) -> list[dict[str, Any]]:
    """Verify every citation quote span against its referenced source text and staleness window."""
    source_map = {src.source_id: src for src in sources}
    strip_stealth = bool(cell["strip_stealth_chars"])
    min_chars = int(cell["quote_min_match_chars"])
    max_age_days = int(cell["source_staleness_max_days"])
    hex_length = int(cell["hash_hex_length"])
    as_of_date = parse_iso_date(as_of_date_str)

    results: list[dict[str, Any]] = []
    for claim in sorted(claims, key=lambda item: item.claim_id):
        for idx, citation in enumerate(claim.citations):
            quote = citation.quote
            source = source_map.get(citation.source_id)
            quote_sha = sha256_hex(quote, hex_length=hex_length)
            if source is None:
                results.append(
                    {
                        "claim_id": claim.claim_id,
                        "citation_index": idx,
                        "source_id": citation.source_id,
                        "quote_sha256": quote_sha,
                        "source_sha256": "",
                        "text_matched": False,
                        "match_mode": "missing_source",
                        "span_space": "none",
                        "span_start": None,
                        "span_end": None,
                        "too_short": False,
                        "date_status": "missing_source",
                        "source_date": "",
                        "as_of_date": as_of_date.isoformat() if as_of_date else "",
                        "age_days": None,
                        "staleness_cutoff_days": max_age_days,
                        "is_stale": False,
                        "future_dated": False,
                        "quote_verified": False,
                    }
                )
                continue

            source_sha = sha256_hex(source.text, hex_length=hex_length)
            canon_quote = canonicalize_text(quote, grid=grid, strip_stealth=strip_stealth)
            canon_source = canonicalize_text(source.text, grid=grid, strip_stealth=strip_stealth)
            staleness = _evaluate_staleness(source, as_of_date=as_of_date, max_age_days=max_age_days)

            too_short = len(canon_quote) < min_chars
            match_mode = "not_found"
            span_space = "none"
            span_start: int | None = None
            span_end: int | None = None

            if not too_short and quote:
                exact_pos = source.text.find(quote)
                if exact_pos >= 0:
                    match_mode = "exact"
                    span_space = "raw"
                    span_start = exact_pos
                    span_end = exact_pos + len(quote)
                else:
                    norm_pos = canon_source.find(canon_quote)
                    if norm_pos >= 0:
                        match_mode = "normalized"
                        span_space = "normalized"
                        span_start = norm_pos
                        span_end = norm_pos + len(canon_quote)
            elif too_short:
                match_mode = "quote_too_short"

            text_matched = match_mode in ("exact", "normalized")
            quote_verified = (
                text_matched
                and not bool(staleness["is_stale"])
                and not bool(staleness["future_dated"])
            )
            results.append(
                {
                    "claim_id": claim.claim_id,
                    "citation_index": idx,
                    "source_id": citation.source_id,
                    "quote_sha256": quote_sha,
                    "source_sha256": source_sha,
                    "text_matched": text_matched,
                    "match_mode": match_mode,
                    "span_space": span_space,
                    "span_start": span_start,
                    "span_end": span_end,
                    "too_short": too_short,
                    **staleness,
                    "quote_verified": quote_verified,
                }
            )
    return results
