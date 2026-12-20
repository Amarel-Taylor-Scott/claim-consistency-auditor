"""Pure-stdlib SARIF 2.1.0 and JUnit XML CI reporters for claim consistency audit reports."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from typing import Any, Mapping

from .grid_runtime import NodeGrid, format_json

SARIF_SCHEMA_URI = "https://json.schemastore.org/sarif-2.1.0.json"
SARIF_VERSION = "2.1.0"
DEFAULT_TOOL_NAME = "claim-consistency-auditor"
DEFAULT_TOOL_VERSION = "0.2.0"
DEFAULT_SUITE_NAME = "claim-consistency-auditor"

_RULE_DESCRIPTIONS: dict[str, tuple[str, str]] = {
    "CCA-CONFLICT-DATE": (
        "error",
        "Claims in the same group report incompatible effective dates beyond tolerance.",
    ),
    "CCA-CONFLICT-NUMERIC_TOLERANCE": (
        "error",
        "Claims in the same group report numeric values exceeding configured tolerance.",
    ),
    "CCA-CONFLICT-POLARITY": (
        "error",
        "Claims in the same group assert opposing polarity.",
    ),
    "CCA-CONFLICT-SCOPE": (
        "error",
        "Claims in the same group declare conflicting scope qualifiers.",
    ),
    "CCA-LEDGER-INVALID": (
        "error",
        "Epistemic ledger hash-chain verification failed.",
    ),
    "CCA-QUARANTINE": (
        "error",
        "Untrusted input record was quarantined by injection screening.",
    ),
    "CCA-QUOTE-MISSING-SOURCE": (
        "error",
        "Citation references a source identifier missing from the audit bundle.",
    ),
    "CCA-QUOTE-NOT-FOUND": (
        "error",
        "Cited quote span could not be located in the referenced source text.",
    ),
    "CCA-QUOTE-TOO-SHORT": (
        "warning",
        "Cited quote span is shorter than the configured minimum match length.",
    ),
    "CCA-QUOTE-UNVERIFIED": (
        "warning",
        "Citation quote span did not satisfy verification requirements.",
    ),
    "CCA-SOURCE-FUTURE-DATED": (
        "warning",
        "Referenced source date lies after the configured reference date.",
    ),
    "CCA-SOURCE-STALE": (
        "warning",
        "Referenced source exceeds the configured staleness window.",
    ),
    "CCA-STEALTH-CHARS": (
        "warning",
        "Untrusted input contains zero-width or directional stealth characters.",
    ),
}


def _build_physical_location(
    uri: str,
    span_start: Any = None,
    span_end: Any = None,
    logical_name: str = "",
    logical_kind: str = "element",
) -> dict[str, Any]:
    physical: dict[str, Any] = {"artifactLocation": {"uri": uri}}
    if (
        isinstance(span_start, int)
        and not isinstance(span_start, bool)
        and isinstance(span_end, int)
        and not isinstance(span_end, bool)
        and span_start >= 0
        and span_end >= span_start
    ):
        physical["region"] = {
            "charOffset": span_start,
            "charLength": span_end - span_start,
        }
    location: dict[str, Any] = {"physicalLocation": physical}
    if logical_name:
        location["logicalLocations"] = [{"name": logical_name, "kind": logical_kind}]
    return location


def _contradiction_to_finding(item: Mapping[str, Any]) -> dict[str, Any]:
    conflict_type = str(item.get("conflict_type", "unknown")).strip() or "unknown"
    rule_id = f"CCA-CONFLICT-{conflict_type.upper()}"
    entity_id = str(item.get("entity_id", "")).strip()
    attr_key = str(item.get("attribute_key", "")).strip()
    left_id = str(item.get("left_claim_id", "")).strip()
    right_id = str(item.get("right_claim_id", "")).strip()
    details = item.get("details")
    detail_text = json.dumps(details, sort_keys=True, ensure_ascii=False) if details else ""

    parts = [f"Contradiction ({conflict_type})"]
    if entity_id or attr_key:
        parts.append(f"on {entity_id}.{attr_key}".strip("."))
    if left_id or right_id:
        parts.append(f"between {left_id} and {right_id}")
    message = " ".join(parts)
    if detail_text:
        message = f"{message}: {detail_text}"

    locations: list[dict[str, Any]] = []
    if left_id:
        locations.append(
            _build_physical_location(
                uri=f"claim:{left_id}",
                logical_name=f"{entity_id}.{attr_key}" if entity_id and attr_key else left_id,
                logical_kind="claim",
            )
        )
    elif entity_id:
        locations.append(
            _build_physical_location(
                uri=f"entity:{entity_id}",
                logical_name=entity_id,
                logical_kind="entity",
            )
        )
    if right_id and right_id != left_id:
        locations.append(
            _build_physical_location(
                uri=f"claim:{right_id}",
                logical_name=f"{entity_id}.{attr_key}" if entity_id and attr_key else right_id,
                logical_kind="claim",
            )
        )

    case_name = ":".join(
        segment
        for segment in (conflict_type, entity_id, attr_key, left_id, right_id)
        if segment
    ) or "conflict"
    return {
        "rule_id": rule_id,
        "level": "error",
        "message": message,
        "locations": locations,
        "section": "contradictions",
        "case_name": case_name,
        "short_description": _RULE_DESCRIPTIONS.get(
            rule_id, ("error", f"Structural contradiction detected ({conflict_type}).")
        )[1],
    }


def _quarantine_to_findings(item: Mapping[str, Any]) -> list[dict[str, Any]]:
    record_kind = str(item.get("record_kind", "")).strip() or "record"
    record_id = str(item.get("record_id", "")).strip()
    is_quarantined = bool(item.get("quarantined"))
    stealth_detected = bool(item.get("stealth_chars_detected"))
    locations = (
        [
            _build_physical_location(
                uri=f"{record_kind}:{record_id}",
                logical_name=record_id,
                logical_kind=record_kind,
            )
        ]
        if record_id
        else []
    )
    findings: list[dict[str, Any]] = []
    if is_quarantined:
        triggered = item.get("triggered_rules") or []
        if triggered:
            for rule in triggered:
                raw_rule_id = str(rule.get("rule_id", "")).strip()
                rule_id = (
                    f"CCA-QUARANTINE-{raw_rule_id}"
                    if raw_rule_id
                    else "CCA-QUARANTINE"
                )
                desc = str(rule.get("description", "Injection pattern triggered.")).strip()
                matched = str(rule.get("matched_text", "")).strip()
                surface = str(rule.get("surface", "")).strip()
                target_label = f"{record_kind} '{record_id}'" if record_id else record_kind
                msg = f"Quarantined {target_label}: {desc}"
                if surface:
                    msg = f"{msg} [surface={surface}]"
                if matched:
                    msg = f"{msg} matched={matched!r}"
                findings.append(
                    {
                        "rule_id": rule_id,
                        "level": "error",
                        "message": msg,
                        "locations": locations,
                        "section": "quarantine",
                        "case_name": f"{record_kind}:{record_id}:{raw_rule_id or 'quarantine'}",
                        "short_description": desc,
                    }
                )
        else:
            target_label = f"{record_kind} '{record_id}'" if record_id else record_kind
            findings.append(
                {
                    "rule_id": "CCA-QUARANTINE",
                    "level": "error",
                    "message": f"Quarantined {target_label} during untrusted input screening.",
                    "locations": locations,
                    "section": "quarantine",
                    "case_name": f"{record_kind}:{record_id or 'unknown'}",
                    "short_description": _RULE_DESCRIPTIONS["CCA-QUARANTINE"][1],
                }
            )
    elif stealth_detected:
        count = item.get("stealth_char_count", 0)
        target_label = f"{record_kind} '{record_id}'" if record_id else record_kind
        findings.append(
            {
                "rule_id": "CCA-STEALTH-CHARS",
                "level": "warning",
                "message": (
                    f"Stealth characters detected in {target_label} (count={count})."
                ),
                "locations": locations,
                "section": "quarantine",
                "case_name": f"{record_kind}:{record_id or 'unknown'}:stealth",
                "short_description": _RULE_DESCRIPTIONS["CCA-STEALTH-CHARS"][1],
            }
        )
    return findings


def _quote_failure_to_finding(item: Mapping[str, Any]) -> dict[str, Any]:
    claim_id = str(item.get("claim_id", "")).strip()
    source_id = str(item.get("source_id", "")).strip()
    citation_index = item.get("citation_index", 0)
    match_mode = str(item.get("match_mode", "")).strip()
    is_stale = bool(item.get("is_stale"))
    future_dated = bool(item.get("future_dated"))

    if match_mode == "missing_source":
        rule_id = "CCA-QUOTE-MISSING-SOURCE"
        level = "error"
        reason = "referenced source is missing"
    elif match_mode == "not_found":
        rule_id = "CCA-QUOTE-NOT-FOUND"
        level = "error"
        reason = "quote span was not found in source text"
    elif match_mode == "quote_too_short":
        rule_id = "CCA-QUOTE-TOO-SHORT"
        level = "warning"
        reason = "quote span is below minimum match length"
    elif future_dated:
        rule_id = "CCA-SOURCE-FUTURE-DATED"
        level = "warning"
        reason = f"source date {item.get('source_date', '')} is after reference date {item.get('as_of_date', '')}".strip()
    elif is_stale:
        rule_id = "CCA-SOURCE-STALE"
        level = "warning"
        reason = (
            f"source age {item.get('age_days')} days exceeds cutoff "
            f"{item.get('staleness_cutoff_days')} days"
        )
    else:
        rule_id = "CCA-QUOTE-UNVERIFIED"
        level = "warning"
        reason = f"quote verification failed (match_mode={match_mode or 'unknown'})"

    subject = f"claim '{claim_id}' citation [{citation_index}]" if claim_id else f"citation [{citation_index}]"
    if source_id:
        subject = f"{subject} -> source '{source_id}'"
    message = f"Quote discrepancy for {subject}: {reason}."

    locations: list[dict[str, Any]] = []
    if source_id:
        locations.append(
            _build_physical_location(
                uri=f"source:{source_id}",
                span_start=item.get("span_start"),
                span_end=item.get("span_end"),
                logical_name=claim_id or source_id,
                logical_kind="source",
            )
        )
    elif claim_id:
        locations.append(
            _build_physical_location(
                uri=f"claim:{claim_id}",
                logical_name=claim_id,
                logical_kind="claim",
            )
        )

    case_name = f"{claim_id or 'claim'}[{citation_index}]:{source_id or 'source'}"
    return {
        "rule_id": rule_id,
        "level": level,
        "message": message,
        "locations": locations,
        "section": "quote_verification",
        "case_name": case_name,
        "short_description": _RULE_DESCRIPTIONS[rule_id][1],
    }


def _collect_ledger_findings(audit_report: Mapping[str, Any]) -> list[dict[str, Any]]:
    ledger = audit_report.get("epistemic_ledger")
    if not isinstance(ledger, Mapping):
        return []
    verification = ledger.get("chain_verification")
    if not isinstance(verification, Mapping):
        return []
    if bool(verification.get("valid", True)):
        return []
    errors = verification.get("errors") or []
    if not errors:
        return [
            {
                "rule_id": "CCA-LEDGER-INVALID",
                "level": "error",
                "message": "Epistemic ledger hash-chain verification failed.",
                "locations": [],
                "section": "ledger",
                "case_name": "chain_integrity",
                "short_description": _RULE_DESCRIPTIONS["CCA-LEDGER-INVALID"][1],
            }
        ]
    return [
        {
            "rule_id": "CCA-LEDGER-INVALID",
            "level": "error",
            "message": f"Epistemic ledger invalid: {err}",
            "locations": [],
            "section": "ledger",
            "case_name": "chain_integrity",
            "short_description": _RULE_DESCRIPTIONS["CCA-LEDGER-INVALID"][1],
        }
        for err in errors
    ]


def _collect_ci_findings(audit_report: Mapping[str, Any]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for item in audit_report.get("contradictions") or ():
        if isinstance(item, Mapping):
            findings.append(_contradiction_to_finding(item))
    for item in audit_report.get("quarantine_results") or ():
        if isinstance(item, Mapping):
            findings.extend(_quarantine_to_findings(item))
    for item in audit_report.get("quote_verifications") or ():
        if isinstance(item, Mapping) and not bool(item.get("quote_verified", True)):
            findings.append(_quote_failure_to_finding(item))
    findings.extend(_collect_ledger_findings(audit_report))
    return findings


def render_sarif_210(
    audit_report: Mapping[str, Any],
    *,
    tool_name: str = DEFAULT_TOOL_NAME,
    tool_version: str = DEFAULT_TOOL_VERSION,
    indent: int | None = None,
) -> str:
    """Render an audit report as a valid SARIF 2.1.0 JSON document string."""
    findings = _collect_ci_findings(audit_report)
    rules_by_id: dict[str, dict[str, Any]] = {}
    for rule_id, (level, desc) in sorted(_RULE_DESCRIPTIONS.items()):
        rules_by_id[rule_id] = {
            "id": rule_id,
            "shortDescription": {"text": desc},
            "defaultConfiguration": {"level": level},
        }

    results: list[dict[str, Any]] = []
    for finding in findings:
        rule_id = str(finding["rule_id"])
        level = str(finding["level"])
        if rule_id not in rules_by_id:
            rules_by_id[rule_id] = {
                "id": rule_id,
                "shortDescription": {"text": str(finding["short_description"])},
                "defaultConfiguration": {"level": level},
            }
        result_entry: dict[str, Any] = {
            "ruleId": rule_id,
            "level": level,
            "message": {"text": str(finding["message"])},
        }
        locations = finding.get("locations") or []
        if locations:
            result_entry["locations"] = list(locations)
        results.append(result_entry)

    run_properties: dict[str, Any] = {}
    for key in (
        "epistemic_scope_notice",
        "intent_inference_prohibited",
        "human_review_required",
        "grid_regime",
        "report_sha256",
    ):
        if key in audit_report:
            run_properties[key] = audit_report[key]

    run_obj: dict[str, Any] = {
        "tool": {
            "driver": {
                "name": tool_name,
                "version": tool_version,
                "rules": [rules_by_id[key] for key in sorted(rules_by_id.keys())],
            }
        },
        "results": results,
    }
    if run_properties:
        run_obj["properties"] = run_properties

    sarif_doc: dict[str, Any] = {
        "$schema": SARIF_SCHEMA_URI,
        "version": SARIF_VERSION,
        "runs": [run_obj],
    }

    if indent is None:
        grid = NodeGrid.load_default()
        resolved_indent = int(grid.resolve_cell("default")["json_indent"])
    else:
        resolved_indent = int(indent)
    return format_json(sarif_doc, indent=resolved_indent)


def render_junit_xml(
    audit_report: Mapping[str, Any],
    *,
    suite_name: str = DEFAULT_SUITE_NAME,
) -> str:
    """Render an audit report as a valid XML-escaped JUnit XML document string."""
    suite = ET.Element("testsuite", attrib={"name": suite_name})
    total_tests = 0
    total_failures = 0

    def _add_case(
        section: str,
        name: str,
        failures: list[Mapping[str, Any]] | None = None,
    ) -> None:
        nonlocal total_tests, total_failures
        total_tests += 1
        case_el = ET.SubElement(
            suite,
            "testcase",
            attrib={"classname": f"{suite_name}.{section}", "name": name},
        )
        if failures:
            total_failures += 1
            first = failures[0]
            combined_msg = " | ".join(str(item["message"]) for item in failures)
            fail_el = ET.SubElement(
                case_el,
                "failure",
                attrib={
                    "type": str(first["rule_id"]),
                    "message": combined_msg,
                },
            )
            fail_el.text = "\n".join(
                f"[{str(item['level']).upper()}] {item['rule_id']}: {item['message']}"
                for item in failures
            )

    # 1. Ledger integrity testcase
    ledger_failures = _collect_ledger_findings(audit_report)
    _add_case("ledger", "chain_integrity", ledger_failures or None)

    # 2. Quote verification testcases
    for item in audit_report.get("quote_verifications") or ():
        if not isinstance(item, Mapping):
            continue
        claim_id = str(item.get("claim_id", "")).strip() or "claim"
        source_id = str(item.get("source_id", "")).strip() or "source"
        citation_index = item.get("citation_index", 0)
        case_name = f"{claim_id}[{citation_index}]:{source_id}"
        if bool(item.get("quote_verified", True)):
            _add_case("quote_verification", case_name, None)
        else:
            _add_case("quote_verification", case_name, [_quote_failure_to_finding(item)])

    # 3. Quarantine screening testcases
    for item in audit_report.get("quarantine_results") or ():
        if not isinstance(item, Mapping):
            continue
        record_kind = str(item.get("record_kind", "")).strip() or "record"
        record_id = str(item.get("record_id", "")).strip() or "unknown"
        q_findings = _quarantine_to_findings(item)
        _add_case("quarantine", f"{record_kind}:{record_id}", q_findings or None)

    # 4. Contradiction testcases
    raw_contradictions = [
        item for item in (audit_report.get("contradictions") or ()) if isinstance(item, Mapping)
    ]
    if not raw_contradictions:
        _add_case("contradictions", "structural_consistency", None)
    else:
        for item in raw_contradictions:
            c_finding = _contradiction_to_finding(item)
            _add_case("contradictions", str(c_finding["case_name"]), [c_finding])

    suite.set("tests", str(total_tests))
    suite.set("failures", str(total_failures))
    suite.set("errors", "0")

    root = ET.Element(
        "testsuites",
        attrib={
            "name": suite_name,
            "tests": str(total_tests),
            "failures": str(total_failures),
            "errors": "0",
        },
    )
    root.append(suite)
    return ET.tostring(root, encoding="unicode", xml_declaration=True)
