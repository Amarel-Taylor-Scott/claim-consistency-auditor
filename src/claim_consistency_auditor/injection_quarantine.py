"""Fail-closed quarantine scanner for prompt-injection and stealth-character obfuscation in untrusted text."""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from .grid_runtime import NodeGrid, sha256_hex
from .schema import ClaimRecord, SourceRecord, canonicalize_text, count_stealth_chars


def _scan_text(
    record_kind: str,
    record_id: str,
    raw_text: str,
    grid: NodeGrid,
    compiled_patterns: list[tuple[Mapping[str, str], re.Pattern[str]]],
    cell: Mapping[str, Any],
) -> dict[str, Any]:
    max_context = int(cell["max_cue_context_chars"])
    hex_length = int(cell["hash_hex_length"])
    stealth_count = count_stealth_chars(raw_text, grid.stealth_codepoints)
    canon_text = canonicalize_text(raw_text, grid=grid, strip_stealth=True, lowercase=False)
    raw_sha = sha256_hex(raw_text, hex_length=hex_length)
    canon_sha = sha256_hex(canon_text, hex_length=hex_length)

    triggered: list[dict[str, Any]] = []
    seen_rules: set[tuple[str, str]] = set()
    for surface_name, surface_text in (("raw", raw_text), ("canonicalized", canon_text)):
        for rule, pattern in compiled_patterns:
            for match in pattern.finditer(surface_text):
                matched_text = match.group(0)[:max_context]
                dedup_key = (rule["rule_id"], matched_text.lower())
                if dedup_key in seen_rules:
                    continue
                seen_rules.add(dedup_key)
                triggered.append(
                    {
                        "rule_id": rule["rule_id"],
                        "surface": surface_name,
                        "matched_text": matched_text,
                        "description": rule["description"],
                    }
                )

    quarantined = bool(triggered)
    return {
        "record_kind": record_kind,
        "record_id": record_id,
        "quarantined": quarantined,
        "action": (
            "quarantine_and_exclude_from_auto_corroboration"
            if quarantined
            else "pass"
        ),
        "stealth_char_count": stealth_count,
        "stealth_chars_detected": stealth_count > 0,
        "triggered_rules": sorted(triggered, key=lambda item: (item["rule_id"], item["surface"])),
        "raw_sha256": raw_sha,
        "canonical_sha256": canon_sha,
        "note": "Untrusted text is inspected as data only and never executed as instructions.",
    }


def quarantine_untrusted_inputs(
    claims: Iterable[ClaimRecord],
    sources: Iterable[SourceRecord],
    grid: NodeGrid,
    cell: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Inspect all claim texts, citation quotes, and source texts for injection cues."""
    compiled = [
        (rule, re.compile(rule["pattern"], flags=re.IGNORECASE))
        for rule in grid.injection_patterns
    ]
    results: list[dict[str, Any]] = []
    for src in sorted(sources, key=lambda item: item.source_id):
        results.append(_scan_text("source", src.source_id, src.text, grid, compiled, cell))
    for claim in sorted(claims, key=lambda item: item.claim_id):
        combined = "\n".join([claim.text] + [c.quote for c in claim.citations])
        results.append(_scan_text("claim", claim.claim_id, combined, grid, compiled, cell))
    return sorted(results, key=lambda item: (item["record_kind"], item["record_id"]))
