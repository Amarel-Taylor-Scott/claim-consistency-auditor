"""Append-only SHA-256 hash-chained epistemic status ledger across the five permitted statuses."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Mapping

from .grid_runtime import NodeGrid, canonical_json, sha256_hex
from .lineage_collapse import effective_counts_for_sources
from .schema import ClaimRecord


def _compute_entry_hash(entry_without_hash: Mapping[str, Any], hex_length: int) -> str:
    return sha256_hex(canonical_json(dict(entry_without_hash)), hex_length=hex_length)


def _genesis_for_length(grid: NodeGrid, hex_length: int) -> str:
    return grid.genesis_hash_char * hex_length


def _parse_optional_confidence(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    try:
        return Decimal(str(raw).strip())
    except InvalidOperation:
        return None


def _resolve_claim_status(
    claim: ClaimRecord,
    n_eff: int,
    independent_families: int,
    verified_quote_count: int,
    stale_quote_count: int,
    has_conflict: bool,
    quarantined_claim: bool,
    quarantined_source_ids: set[str],
    cell: Mapping[str, Any],
) -> tuple[str, list[str]]:
    strict_quarantine = bool(cell["strict_quarantine_block"])
    min_eff = int(cell["min_effective_sources"])
    min_families = int(cell["min_independent_families"])
    conf_floor = Decimal(str(cell["abstention_confidence_floor"]))

    reasons: list[str] = []
    if strict_quarantine and quarantined_claim:
        return "insufficient_evidence_abstain", ["quarantined_injection_in_claim"]

    if strict_quarantine and any(sid in quarantined_source_ids for sid in claim.source_ids):
        return "insufficient_evidence_abstain", ["quarantined_injection_in_source"]

    confidence_val = _parse_optional_confidence(claim.confidence)
    if confidence_val is not None and confidence_val < conf_floor:
        return "insufficient_evidence_abstain", ["below_abstention_confidence_floor"]

    if has_conflict:
        return "contested_conflict", ["contradiction_detected"]

    if n_eff == 0:
        return "insufficient_evidence_abstain", ["no_linked_sources"]

    if verified_quote_count > 0 and n_eff >= min_eff and independent_families >= min_families:
        reasons.append("verified_non_stale_span_and_independent_lineages")
        return "corroborated_independent", reasons

    if verified_quote_count > 0:
        if n_eff == 1:
            reasons.append("verified_non_stale_span_single_lineage")
        else:
            reasons.append("verified_span_below_independence_threshold")
        return "verified_by_span", reasons

    if stale_quote_count > 0:
        reasons.append("supporting_quotes_stale_or_future_dated")
    else:
        reasons.append("source_linked_without_verified_span")
    return "single_lineage_uncorroborated", reasons


def build_epistemic_ledger(
    claims: Iterable[ClaimRecord],
    lineage_report: Mapping[str, Any],
    quote_verifications: Iterable[Mapping[str, Any]],
    contradictions: Iterable[Mapping[str, Any]],
    quarantine_results: Iterable[Mapping[str, Any]],
    grid: NodeGrid,
    cell: Mapping[str, Any],
    timestamp_utc: str = "",
) -> dict[str, Any]:
    """Classify each claim into one of five epistemic statuses and chain entries with SHA-256."""
    hex_length = int(cell["hash_hex_length"])
    ledger_version = int(cell["ledger_version"])
    allowed_statuses = set(grid.allowed_statuses)

    quotes_by_claim: dict[str, list[Mapping[str, Any]]] = {}
    for qv in quote_verifications:
        quotes_by_claim.setdefault(str(qv["claim_id"]), []).append(qv)

    conflict_claim_ids: set[str] = set()
    for conflict in contradictions:
        conflict_claim_ids.add(str(conflict["left_claim_id"]))
        conflict_claim_ids.add(str(conflict["right_claim_id"]))

    quarantined_claims: set[str] = set()
    quarantined_sources: set[str] = set()
    for qr in quarantine_results:
        if bool(qr["quarantined"]):
            if qr["record_kind"] == "claim":
                quarantined_claims.add(str(qr["record_id"]))
            elif qr["record_kind"] == "source":
                quarantined_sources.add(str(qr["record_id"]))

    prev_hash = _genesis_for_length(grid, hex_length=hex_length)
    entries: list[dict[str, Any]] = []

    for seq, claim in enumerate(sorted(claims, key=lambda item: item.claim_id)):
        claim_quotes = quotes_by_claim.get(claim.claim_id, [])
        verified_quote_count = sum(1 for qv in claim_quotes if bool(qv["quote_verified"]))
        stale_quote_count = sum(
            1 for qv in claim_quotes if bool(qv["is_stale"]) or bool(qv["future_dated"])
        )
        verified_source_ids = [
            str(qv["source_id"])
            for qv in claim_quotes
            if bool(qv.get("quote_verified"))
            and str(qv.get("source_id") or "") not in quarantined_sources
        ]
        if verified_quote_count > 0:
            n_eff, indep_families = effective_counts_for_sources(verified_source_ids, lineage_report)
        else:
            n_eff, indep_families = effective_counts_for_sources(claim.source_ids, lineage_report)
        status, reasons = _resolve_claim_status(
            claim=claim,
            n_eff=n_eff,
            independent_families=indep_families,
            verified_quote_count=verified_quote_count,
            stale_quote_count=stale_quote_count,
            has_conflict=claim.claim_id in conflict_claim_ids,
            quarantined_claim=claim.claim_id in quarantined_claims,
            quarantined_source_ids=quarantined_sources,
            cell=cell,
        )
        if status not in allowed_statuses:
            raise ValueError(f"Resolved status '{status}' not in allowed statuses")

        body: dict[str, Any] = {
            "ledger_version": ledger_version,
            "seq": seq,
            "prev_hash": prev_hash,
            "claim_id": claim.claim_id,
            "entity_id": claim.entity_id,
            "status": status,
            "reasons": sorted(reasons),
            "n_eff": n_eff,
            "independent_families": indep_families,
            "verified_quote_count": verified_quote_count,
            "evidence_refs": sorted(claim.source_ids),
            "timestamp_utc": timestamp_utc,
        }
        entry_hash = _compute_entry_hash(body, hex_length=hex_length)
        full_entry = {**body, "entry_hash": entry_hash}
        entries.append(full_entry)
        prev_hash = entry_hash

    verification = verify_ledger_chain(entries, grid=grid, cell=cell)
    return {
        "ledger_version": ledger_version,
        "hash_hex_length": hex_length,
        "genesis_hash": _genesis_for_length(grid, hex_length=hex_length),
        "head_hash": prev_hash,
        "entry_count": len(entries),
        "entries": entries,
        "chain_verification": verification,
    }


def verify_ledger_chain(
    entries: Iterable[Mapping[str, Any]],
    grid: NodeGrid,
    cell: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Verify sequence continuity, status membership, previous links, and SHA-256 hashes."""
    resolved_cell = cell if cell is not None else grid.resolve_cell("default")
    hex_length = int(resolved_cell["hash_hex_length"])
    allowed_statuses = set(grid.allowed_statuses)
    expected_prev = _genesis_for_length(grid, hex_length=hex_length)
    entry_list = list(entries)
    errors: list[str] = []

    if entry_list:
        first_hash = str(entry_list[0].get("entry_hash", ""))
        if first_hash and len(first_hash) != hex_length:
            # Infer length strictly from configured choice set if ledger used another valid choice.
            hash_choices = grid.axes["hash_hex_length"].choices
            if len(first_hash) in hash_choices:
                hex_length = len(first_hash)
                expected_prev = _genesis_for_length(grid, hex_length=hex_length)

    for idx, entry in enumerate(entry_list):
        seq = entry.get("seq")
        if seq != idx:
            errors.append(f"Sequence mismatch at index {idx}: found seq={seq!r}")
        prev_hash = str(entry.get("prev_hash", ""))
        if prev_hash != expected_prev:
            errors.append(
                f"prev_hash mismatch at seq={idx}: expected {expected_prev}, found {prev_hash}"
            )
        status = str(entry.get("status", ""))
        if status not in allowed_statuses:
            errors.append(f"Invalid epistemic status at seq={idx}: {status!r}")
        recorded_hash = str(entry.get("entry_hash", ""))
        body = {k: v for k, v in entry.items() if k != "entry_hash"}
        recomputed = _compute_entry_hash(body, hex_length=hex_length)
        if recorded_hash != recomputed:
            errors.append(
                f"entry_hash mismatch at seq={idx}: recorded {recorded_hash}, recomputed {recomputed}"
            )
        expected_prev = recorded_hash

    return {
        "valid": len(errors) == 0,
        "entry_count": len(entry_list),
        "head_hash": expected_prev,
        "errors": errors,
    }
