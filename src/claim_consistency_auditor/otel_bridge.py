"""Pure-stdlib OpenTelemetry gen_ai.* / OTLP span bridge and deterministic atomic claim decomposer."""

from __future__ import annotations

import copy
import json
import re
from typing import Any, Iterable, Mapping, Sequence

from .gates import assert_no_disallowed_output_keys
from .grid_runtime import NodeGrid

CLAUSE_SPLIT_RE = re.compile(r"(?:[;\n]+|(?<=[.!?])\s+)")
BRACKET_CITE_RE = re.compile(r"\[(?P<sid>[A-Za-z0-9_.:-]+)\]")
QUOTED_SPAN_RE = re.compile(r'"(?P<quote>[^"]+)"')
ISO_DATE_RE = re.compile(r"\b(?P<iso>\d{4}-\d{2}-\d{2})\b")
NUMERIC_TOKEN_RE = re.compile(
    r"(?P<currency>\$)?\s*(?P<num>-?\d+(?:,\d{3})*(?:\.\d+)?)\s*(?P<unit>%|percent|pct|usd|days?|hours?|minutes?|ms|seconds?|units?|gb|mb|kb|kg|km)?\b",
    re.IGNORECASE,
)
WORD_TOKEN_RE = re.compile(r"[a-z0-9']+")


def decompose_passage_to_atomic_claims(
    passage: str,
    *,
    entity_id: str,
    grid: NodeGrid,
    cell: Mapping[str, Any],
    claim_id_prefix: str = "atomic_claim",
    attribute_key: str = "extracted_assertion",
    default_source_ids: Sequence[str] = (),
) -> list[dict[str, Any]]:
    """Deterministically split a multi-statement passage into structured atomic ClaimRecord dicts."""
    clean_entity = str(entity_id).strip()
    if not clean_entity:
        raise ValueError("entity_id must be non-empty for atomic claim decomposition")

    min_chars = int(cell["min_atomic_claim_chars"])
    max_claims = int(cell["max_atomic_claims_per_passage"])
    negation_set = set(grid.polarity_negation_terms)

    raw_clauses = [seg.strip() for seg in CLAUSE_SPLIT_RE.split(str(passage)) if seg and seg.strip()]
    claims: list[dict[str, Any]] = []

    for clause in raw_clauses:
        if len(clause) < min_chars:
            continue
        if len(claims) >= max_claims:
            break

        idx = len(claims) + 1
        inline_sources = [m.group("sid").strip() for m in BRACKET_CITE_RE.finditer(clause) if m.group("sid").strip()]
        source_ids = sorted(set(inline_sources) | {str(s).strip() for s in default_source_ids if str(s).strip()})

        quotes = [m.group("quote") for m in QUOTED_SPAN_RE.finditer(clause) if m.group("quote").strip()]
        citations: list[dict[str, str]] = []
        if quotes and source_ids:
            for q_idx, quote_txt in enumerate(quotes):
                target_sid = inline_sources[q_idx] if q_idx < len(inline_sources) else source_ids[0]
                citations.append({"source_id": target_sid, "quote": quote_txt})

        date_match = ISO_DATE_RE.search(clause)
        effective_date = date_match.group("iso") if date_match else ""

        clause_without_dates_or_cites = ISO_DATE_RE.sub(" ", BRACKET_CITE_RE.sub(" ", clause))
        num_match = NUMERIC_TOKEN_RE.search(clause_without_dates_or_cites)
        value_num: str | None = None
        unit_val = ""
        if num_match:
            value_num = num_match.group("num").replace(",", "")
            raw_unit = (num_match.group("unit") or "").strip().lower()
            has_currency = bool(num_match.group("currency"))
            if raw_unit == "%":
                unit_val = "percent"
            elif raw_unit:
                unit_val = raw_unit
            elif has_currency:
                unit_val = "usd"

        tokens = set(WORD_TOKEN_RE.findall(clause.lower()))
        polarity = "negative" if (tokens & negation_set) else "positive"

        record: dict[str, Any] = {
            "claim_id": f"{claim_id_prefix}_{idx}",
            "entity_id": clean_entity,
            "attribute_key": attribute_key,
            "text": clause,
            "polarity": polarity,
            "source_ids": source_ids,
            "citations": citations,
        }
        if value_num is not None:
            record["value_num"] = value_num
        if unit_val:
            record["unit"] = unit_val
        if effective_date:
            record["effective_date"] = effective_date
        claims.append(record)

    return claims


def _unwrap_otlp_value(raw_val: Any) -> Any:
    if not isinstance(raw_val, Mapping):
        return copy.deepcopy(raw_val)
    if "stringValue" in raw_val:
        return str(raw_val["stringValue"])
    if "boolValue" in raw_val:
        return bool(raw_val["boolValue"])
    if "intValue" in raw_val:
        val = raw_val["intValue"]
        return int(val) if isinstance(val, (int, str)) else val
    if "doubleValue" in raw_val:
        return float(raw_val["doubleValue"])
    if "arrayValue" in raw_val and isinstance(raw_val["arrayValue"], Mapping):
        arr = raw_val["arrayValue"].get("values", [])
        if isinstance(arr, list):
            return [_unwrap_otlp_value(v) for v in arr]
    if "kvlistValue" in raw_val and isinstance(raw_val["kvlistValue"], Mapping):
        kvs = raw_val["kvlistValue"].get("values", [])
        if isinstance(kvs, list):
            out: dict[str, Any] = {}
            for entry in kvs:
                if isinstance(entry, Mapping) and "key" in entry:
                    out[str(entry["key"])] = _unwrap_otlp_value(entry.get("value"))
            return out
    return copy.deepcopy(dict(raw_val))


def _normalize_otel_attrs(raw_attrs: Any) -> dict[str, Any]:
    if raw_attrs is None:
        return {}
    if isinstance(raw_attrs, Mapping):
        return {str(k): copy.deepcopy(raw_attrs[k]) for k in sorted(raw_attrs.keys())}
    if isinstance(raw_attrs, list):
        out: dict[str, Any] = {}
        for item in raw_attrs:
            if isinstance(item, Mapping) and "key" in item:
                out[str(item["key"])] = _unwrap_otlp_value(item.get("value"))
        return {k: out[k] for k in sorted(out.keys())}
    raise ValueError("OpenTelemetry span attributes must be a mapping or OTLP key-value list")


def _extract_spans(trace_payload: Any) -> list[Mapping[str, Any]]:
    if isinstance(trace_payload, list):
        raw_list = trace_payload
    elif isinstance(trace_payload, Mapping):
        if "spans" in trace_payload and isinstance(trace_payload["spans"], list):
            raw_list = trace_payload["spans"]
        elif "resourceSpans" in trace_payload and isinstance(trace_payload["resourceSpans"], list):
            raw_list = []
            for res_item in trace_payload["resourceSpans"]:
                if not isinstance(res_item, Mapping):
                    continue
                scopes = res_item.get("scopeSpans")
                if not isinstance(scopes, list):
                    scopes = res_item.get("instrumentationLibrarySpans", [])
                if not isinstance(scopes, list):
                    continue
                for sc in scopes:
                    if isinstance(sc, Mapping) and isinstance(sc.get("spans"), list):
                        raw_list.extend(sc["spans"])
        else:
            raise ValueError("Trace payload must contain 'spans' or OTLP 'resourceSpans'")
    else:
        raise ValueError("Trace payload must be a span list or OTLP JSON object")

    spans: list[Mapping[str, Any]] = []
    for sp in raw_list:
        if not isinstance(sp, Mapping):
            raise ValueError("Every span entry must be a JSON object")
        spans.append(sp)
    return spans


def extract_audit_bundle_from_otel_spans(
    trace_payload: Any,
    *,
    grid: NodeGrid,
    cell: Mapping[str, Any],
    default_entity_id: str = "trace_subject",
    default_attribute_key: str = "reported_metric",
) -> dict[str, Any]:
    """Extract a claim-consistency-auditor {sources, claims} bundle from OpenTelemetry gen_ai.* / OTLP spans."""
    spans = _extract_spans(trace_payload)
    max_spans = int(cell["max_imported_otel_spans"])
    if len(spans) > max_spans:
        raise ValueError(f"Span count {len(spans)} exceeds max_imported_otel_spans ({max_spans})")

    sources_by_id: dict[str, dict[str, Any]] = {}
    claims: list[dict[str, Any]] = []

    for idx, sp in enumerate(spans):
        attrs = _normalize_otel_attrs(sp.get("attributes"))
        span_id = str(sp.get("spanId", sp.get("span_id", f"span_{idx + 1}"))).strip() or f"span_{idx + 1}"

        # 1. Extract embedded retrieval documents JSON or explicit source.* / gen_ai.tool.output attributes
        docs_raw = attrs.get("retrieval.documents", attrs.get("gen_ai.retrieval.documents"))
        if isinstance(docs_raw, str) and docs_raw.strip().startswith("["):
            docs_parsed = json.loads(docs_raw)
        elif isinstance(docs_raw, list):
            docs_parsed = docs_raw
        else:
            docs_parsed = []

        for d_idx, doc in enumerate(docs_parsed):
            if isinstance(doc, Mapping):
                sid = str(doc.get("source_id", doc.get("id", f"{span_id}_doc_{d_idx + 1}"))).strip()
                txt = str(doc.get("text", doc.get("content", "")))
                if sid and txt:
                    sources_by_id[sid] = {
                        "source_id": sid,
                        "text": txt,
                        "origin_id": str(doc.get("origin_id", "")),
                        "peer_family": str(doc.get("peer_family", "default_family")) or "default_family",
                        "published_at": str(doc.get("published_at", "")),
                    }

        explicit_sid = str(attrs.get("source.id", attrs.get("gen_ai.tool.call.id", ""))).strip()
        explicit_stext = str(attrs.get("source.text", attrs.get("gen_ai.tool.output", "")))
        if explicit_sid and explicit_stext:
            sources_by_id[explicit_sid] = {
                "source_id": explicit_sid,
                "text": explicit_stext,
                "origin_id": str(attrs.get("source.origin_id", "")),
                "peer_family": str(attrs.get("source.peer_family", attrs.get("gen_ai.system", "default_family"))) or "default_family",
                "published_at": str(attrs.get("source.published_at", "")),
            }

        # 2. Extract explicit structured claim.* attributes or decompose gen_ai.completion / gen_ai.response.text
        entity_id = str(attrs.get("claim.entity_id", attrs.get("gen_ai.entity_id", default_entity_id))).strip() or default_entity_id
        attr_key = str(attrs.get("claim.attribute_key", attrs.get("gen_ai.attribute_key", default_attribute_key))).strip() or default_attribute_key

        if "claim.text" in attrs:
            cid = str(attrs.get("claim.id", f"otel_claim_{idx + 1}")).strip()
            raw_sids = attrs.get("claim.source_ids", [])
            if isinstance(raw_sids, str):
                sids = [s.strip() for s in raw_sids.split(",") if s.strip()]
            elif isinstance(raw_sids, list):
                sids = [str(s).strip() for s in raw_sids if str(s).strip()]
            else:
                sids = []
            quote_txt = str(attrs.get("claim.quote", ""))
            cites = [{"source_id": sids[0], "quote": quote_txt}] if (quote_txt and sids) else []
            claim_obj: dict[str, Any] = {
                "claim_id": cid,
                "entity_id": entity_id,
                "attribute_key": attr_key,
                "text": str(attrs["claim.text"]),
                "source_ids": sids,
                "citations": cites,
            }
            if "claim.value_num" in attrs and attrs["claim.value_num"] is not None:
                claim_obj["value_num"] = str(attrs["claim.value_num"])
            if "claim.unit" in attrs:
                claim_obj["unit"] = str(attrs["claim.unit"])
            if "claim.polarity" in attrs:
                claim_obj["polarity"] = str(attrs["claim.polarity"])
            if "claim.effective_date" in attrs:
                claim_obj["effective_date"] = str(attrs["claim.effective_date"])
            claims.append(claim_obj)
        else:
            completion_txt = str(
                attrs.get(
                    "gen_ai.completion",
                    attrs.get("gen_ai.response.text", attrs.get("gen_ai.output.messages", "")),
                )
            ).strip()
            if completion_txt:
                known_sids = sorted(sources_by_id.keys())
                decomposed = decompose_passage_to_atomic_claims(
                    completion_txt,
                    entity_id=entity_id,
                    grid=grid,
                    cell=cell,
                    claim_id_prefix=f"{span_id}_c",
                    attribute_key=attr_key,
                    default_source_ids=known_sids if len(known_sids) == 1 else (),
                )
                claims.extend(decomposed)

    return {
        "sources": [sources_by_id[k] for k in sorted(sources_by_id.keys())],
        "claims": claims,
    }


def _otlp_kv(key: str, val: Any) -> dict[str, Any]:
    if isinstance(val, bool):
        return {"key": key, "value": {"boolValue": val}}
    if isinstance(val, int):
        return {"key": key, "value": {"intValue": val}}
    if isinstance(val, float):
        return {"key": key, "value": {"doubleValue": val}}
    return {"key": key, "value": {"stringValue": str(val)}}


def export_audit_report_to_otel_spans(
    report: Mapping[str, Any],
    *,
    grid: NodeGrid,
    trace_id: str = "claim-audit-trace",
) -> dict[str, Any]:
    """Export a deterministic claim-consistency-auditor report into an OTLP resourceSpans JSON envelope."""
    summary = report.get("summary", {}) if isinstance(report.get("summary"), Mapping) else {}
    ledger_block = report.get("epistemic_ledger", {}) if isinstance(report.get("epistemic_ledger"), Mapping) else {}
    entries: Iterable[Mapping[str, Any]] = ledger_block.get("entries", []) if isinstance(ledger_block.get("entries"), list) else []

    root_span_id = "audit_root_0"
    otel_spans: list[dict[str, Any]] = [
        {
            "traceId": trace_id,
            "spanId": root_span_id,
            "name": "gen_ai.claim_consistency_audit",
            "kind": "INTERNAL",
            "attributes": [
                _otlp_kv("gen_ai.audit.schema_id", report.get("schema_id", "")),
                _otlp_kv("gen_ai.audit.intent_inference_prohibited", bool(grid.intent_inference_prohibited)),
                _otlp_kv("gen_ai.audit.human_review_required", bool(grid.human_review_required)),
                _otlp_kv("gen_ai.audit.total_claims", int(summary.get("total_claims", 0))),
                _otlp_kv("gen_ai.audit.contradiction_count", int(summary.get("contradiction_count", 0))),
                _otlp_kv("gen_ai.audit.quarantined_count", int(summary.get("quarantined_count", 0))),
            ],
        }
    ]

    for idx, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            continue
        analog = entry.get("analog_profile", {}) if isinstance(entry.get("analog_profile"), Mapping) else {}
        attrs = [
            _otlp_kv("gen_ai.claim.id", entry.get("claim_id", "")),
            _otlp_kv("gen_ai.claim.status", entry.get("status", "")),
            _otlp_kv("gen_ai.claim.effective_sources", int(entry.get("effective_source_count", 0))),
            _otlp_kv("gen_ai.claim.entry_hash", entry.get("entry_hash", "")),
        ]
        for a_key in ("confidence_score", "support_strength", "refutation_strength", "epistemic_tension"):
            if a_key in analog and isinstance(analog[a_key], (int, float)) and not isinstance(analog[a_key], bool):
                attrs.append(_otlp_kv(f"gen_ai.claim.analog.{a_key}", float(analog[a_key])))
        otel_spans.append(
            {
                "traceId": trace_id,
                "spanId": f"claim_entry_{idx + 1}",
                "parentSpanId": root_span_id,
                "name": "gen_ai.claim_ledger_evaluation",
                "kind": "INTERNAL",
                "attributes": attrs,
            }
        )

    envelope = {
        "schema_id": "claim_audit_otlp_export_v1",
        "epistemic_scope_notice": grid.epistemic_scope_notice,
        "intent_inference_prohibited": grid.intent_inference_prohibited,
        "human_review_required": grid.human_review_required,
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        _otlp_kv("service.name", "claim-consistency-auditor"),
                    ]
                },
                "scopeSpans": [
                    {
                        "scope": {"name": "claim_consistency_auditor.otel_bridge"},
                        "spans": otel_spans,
                    }
                ],
            }
        ],
    }
    assert_no_disallowed_output_keys(envelope, grid.disallowed_output_keys)
    return envelope
