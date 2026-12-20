"""Taxonomy-driven surface linguistic cue matcher for human verification triage.

Never computes lie scores, deception probabilities, intent inferences, or credibility scores.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from .grid_runtime import NodeGrid
from .schema import ClaimRecord, canonicalize_text


def _context_excerpt(text: str, start: int, end: int, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    window_start = max(0, start)
    window_end = min(len(text), max(end, window_start + max_chars))
    if window_end - window_start < max_chars and window_start > 0:
        window_start = max(0, window_end - max_chars)
    return text[window_start:window_end]


def triage_linguistic_risk_cues(
    claims: Iterable[ClaimRecord],
    grid: NodeGrid,
    taxonomy: Mapping[str, Any],
    cell: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Match declarative textual verification cues and return rule IDs, spans, and triage actions."""
    strip_stealth = bool(cell["strip_stealth_chars"])
    max_context = int(cell["max_cue_context_chars"])
    compiled_rules: list[tuple[Mapping[str, Any], re.Pattern[str]]] = [
        (rule, re.compile(str(rule["pattern"]), flags=re.IGNORECASE))
        for rule in taxonomy.get("rules", ())
    ]

    matches: list[dict[str, Any]] = []
    for claim in sorted(claims, key=lambda item: item.claim_id):
        canon_text = canonicalize_text(
            claim.text,
            grid=grid,
            strip_stealth=strip_stealth,
            lowercase=False,
        )
        for rule, pattern in compiled_rules:
            for found in pattern.finditer(canon_text):
                start, end = found.span()
                snippet = _context_excerpt(canon_text, start, end, max_chars=max_context)
                matches.append(
                    {
                        "claim_id": claim.claim_id,
                        "rule_id": str(rule["rule_id"]),
                        "category": str(rule["category"]),
                        "triage_action": str(rule["triage_action"]),
                        "matched_text": found.group(0),
                        "span_start": start,
                        "span_end": end,
                        "span_space": "normalized",
                        "context_excerpt": snippet,
                        "description": str(rule["description"]),
                        "non_diagnostic_note": str(rule["non_diagnostic_note"]),
                    }
                )
    return sorted(
        matches,
        key=lambda item: (item["claim_id"], item["span_start"], item["span_end"], item["rule_id"]),
    )
