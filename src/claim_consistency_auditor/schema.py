"""Universal domain-agnostic data records and deterministic text canonicalization."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

from .grid_runtime import NodeGrid

WHITESPACE_RE = re.compile(r"\s+")
TOKEN_RE = re.compile(r"[a-z0-9]+(?:'[a-z0-9]+)?")


def count_stealth_chars(text: str, stealth_codepoints: Iterable[str]) -> int:
    """Count occurrences of configured zero-width or directional stealth characters."""
    stealth_set = set(stealth_codepoints)
    return sum(1 for ch in text if ch in stealth_set)


def strip_control_and_stealth(
    text: str,
    stealth_codepoints: Iterable[str],
    allowed_control_chars: Iterable[str],
    strip_stealth: bool = True,
) -> str:
    """Remove disallowed control characters and optionally invisible stealth codepoints."""
    stealth_set = set(stealth_codepoints) if strip_stealth else set()
    allowed_ctrl = set(allowed_control_chars)
    kept: list[str] = []
    for ch in text:
        if ch in stealth_set:
            continue
        if unicodedata.category(ch).startswith("C") and ch not in allowed_ctrl:
            continue
        kept.append(ch)
    return "".join(kept)


def canonicalize_text(
    text: str,
    grid: NodeGrid,
    strip_stealth: bool = True,
    lowercase: bool = True,
) -> str:
    """Apply NFKC normalization, stealth/control stripping, and whitespace collapsing."""
    normalized = unicodedata.normalize("NFKC", text)
    cleaned = strip_control_and_stealth(
        normalized,
        stealth_codepoints=grid.stealth_codepoints,
        allowed_control_chars=grid.allowed_control_chars,
        strip_stealth=strip_stealth,
    )
    collapsed = WHITESPACE_RE.sub(" ", cleaned).strip()
    return collapsed.lower() if lowercase else collapsed


def tokenize_normalized(text: str, grid: NodeGrid, strip_stealth: bool = True) -> list[str]:
    """Extract lowercase alphanumeric word tokens from canonicalized text."""
    canon = canonicalize_text(text, grid=grid, strip_stealth=strip_stealth, lowercase=True)
    return TOKEN_RE.findall(canon)


@dataclass(frozen=True)
class SourceRecord:
    """Universal representation of an input source artifact."""

    source_id: str
    text: str
    origin_id: str = ""
    upstream_id: str = ""
    peer_family: str = "default_family"
    published_at: str = ""
    retrieved_at: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "SourceRecord":
        source_id = str(raw["source_id"]).strip()
        if not source_id:
            raise ValueError("source_id must be non-empty")
        return cls(
            source_id=source_id,
            text=str(raw.get("text", "")),
            origin_id=str(raw.get("origin_id", "")).strip(),
            upstream_id=str(raw.get("upstream_id", "")).strip(),
            peer_family=str(raw.get("peer_family", "default_family")).strip() or "default_family",
            published_at=str(raw.get("published_at", "")).strip(),
            retrieved_at=str(raw.get("retrieved_at", "")).strip(),
            metadata=dict(raw.get("metadata", {})),
        )


@dataclass(frozen=True)
class CitationSpan:
    """Reference from a claim to a quoted span within a source artifact."""

    source_id: str
    quote: str

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "CitationSpan":
        return cls(
            source_id=str(raw["source_id"]).strip(),
            quote=str(raw.get("quote", "")),
        )


@dataclass(frozen=True)
class ClaimRecord:
    """Universal assertion record bound to an entity, optional attribute, and citations."""

    claim_id: str
    entity_id: str
    text: str
    attribute_key: str = ""
    value_num: str | None = None
    unit: str = ""
    effective_date: str = ""
    polarity: str = ""
    scope: dict[str, str] = field(default_factory=dict)
    citations: tuple[CitationSpan, ...] = ()
    source_ids: tuple[str, ...] = ()
    confidence: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "ClaimRecord":
        claim_id = str(raw["claim_id"]).strip()
        entity_id = str(raw["entity_id"]).strip()
        if not claim_id or not entity_id:
            raise ValueError("claim_id and entity_id must be non-empty")
        raw_citations = raw.get("citations", ())
        citations = tuple(CitationSpan.from_dict(item) for item in raw_citations)
        explicit_sources = [str(sid).strip() for sid in raw.get("source_ids", ()) if str(sid).strip()]
        cited_sources = [c.source_id for c in citations if c.source_id]
        merged_sources = tuple(sorted(set(explicit_sources) | set(cited_sources)))
        raw_val = raw.get("value_num")
        raw_conf = raw.get("confidence")
        return cls(
            claim_id=claim_id,
            entity_id=entity_id,
            text=str(raw.get("text", "")),
            attribute_key=str(raw.get("attribute_key", "")).strip(),
            value_num=None if raw_val is None else str(raw_val),
            unit=str(raw.get("unit", "")).strip().lower(),
            effective_date=str(raw.get("effective_date", "")).strip(),
            polarity=str(raw.get("polarity", "")).strip().lower(),
            scope={str(k).strip().lower(): str(v).strip().lower() for k, v in raw.get("scope", {}).items()},
            citations=citations,
            source_ids=merged_sources,
            confidence=None if raw_conf is None else str(raw_conf),
            metadata=dict(raw.get("metadata", {})),
        )


@dataclass(frozen=True)
class AuditInput:
    """Validated bundle passed to the audit pipeline."""

    claims: tuple[ClaimRecord, ...]
    sources: tuple[SourceRecord, ...]
    as_of_date: str = ""
    timestamp_utc: str = ""
    workload_signature: str = "default"

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "AuditInput":
        sources = tuple(
            sorted(
                (SourceRecord.from_dict(item) for item in raw.get("sources", ())),
                key=lambda s: s.source_id,
            )
        )
        claims = tuple(
            sorted(
                (ClaimRecord.from_dict(item) for item in raw.get("claims", ())),
                key=lambda c: c.claim_id,
            )
        )
        return cls(
            claims=claims,
            sources=sources,
            as_of_date=str(raw.get("as_of_date", "")).strip(),
            timestamp_utc=str(raw.get("timestamp_utc", "")).strip(),
            workload_signature=str(raw.get("workload_signature", "default")).strip() or "default",
        )
