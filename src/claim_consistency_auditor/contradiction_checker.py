"""Deterministic contradiction checks across numeric tolerance, date, polarity, and scope dimensions."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any, Iterable, Mapping

from .grid_runtime import NodeGrid
from .quote_span_verifier import parse_iso_date
from .schema import ClaimRecord, canonicalize_text, tokenize_normalized

ISO_DATE_RE = re.compile(r"\b[0-9]+-[0-9]+-[0-9]+\b")
NUMBER_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])[-+]?[0-9]+(?:,[0-9]+)*(?:\.[0-9]+)?(?![A-Za-z0-9_])")


def _parse_decimal_value(raw: str) -> Decimal | None:
    cleaned = raw.replace(",", "").strip()
    if not cleaned:
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def _extract_numeric_and_unit(
    claim: ClaimRecord,
    grid: NodeGrid,
    strip_stealth: bool,
) -> tuple[Decimal | None, str]:
    unit = claim.unit.strip().lower()
    if claim.value_num is not None:
        canon_val = canonicalize_text(claim.value_num, grid=grid, strip_stealth=strip_stealth)
        parsed = _parse_decimal_value(canon_val)
        return parsed, unit

    canon_text = canonicalize_text(claim.text, grid=grid, strip_stealth=strip_stealth)
    without_dates = ISO_DATE_RE.sub(" ", canon_text)
    matches = NUMBER_TOKEN_RE.findall(without_dates)
    if len(matches) != 1:
        return None, unit
    parsed = _parse_decimal_value(matches[0])
    if not unit:
        tokens = set(tokenize_normalized(without_dates, grid=grid, strip_stealth=strip_stealth))
        unit_candidates = sorted(tokens & set(grid.scope_qualifiers.get("unit", ())))
        if len(unit_candidates) == 1:
            unit = unit_candidates[0]
        elif "%" in canon_text:
            unit = "percent"
    return parsed, unit


def _extract_date(claim: ClaimRecord, grid: NodeGrid, strip_stealth: bool) -> date | None:
    if claim.effective_date:
        return parse_iso_date(claim.effective_date)
    canon_text = canonicalize_text(claim.text, grid=grid, strip_stealth=strip_stealth)
    matches = ISO_DATE_RE.findall(canon_text)
    if len(matches) == 1:
        return parse_iso_date(matches[0])
    return None


def _extract_polarity(claim: ClaimRecord, grid: NodeGrid, strip_stealth: bool) -> tuple[str, str]:
    if claim.polarity in ("affirmative", "negative"):
        return claim.polarity, f"explicit:{claim.polarity}"
    tokens = tokenize_normalized(claim.text, grid=grid, strip_stealth=strip_stealth)
    negations = set(grid.polarity_negation_terms)
    for token in tokens:
        if token in negations:
            return "negative", f"cue:{token}"
    return "affirmative", "default:no_negation_cue"


def _extract_scope_profile(
    claim: ClaimRecord,
    grid: NodeGrid,
    strip_stealth: bool,
) -> dict[str, str]:
    profile = {k.lower(): v.lower() for k, v in claim.scope.items() if v}
    if claim.unit and "unit" not in profile:
        profile["unit"] = claim.unit.lower()
    tokens = set(tokenize_normalized(claim.text, grid=grid, strip_stealth=strip_stealth))
    for dimension, markers in grid.scope_qualifiers.items():
        if dimension in profile:
            continue
        matched = sorted(tokens & set(markers))
        if len(matched) == 1:
            profile[dimension] = matched[0]
    return profile


def _group_key(claim: ClaimRecord, grid: NodeGrid, strip_stealth: bool) -> tuple[str, str] | None:
    entity_norm = canonicalize_text(claim.entity_id, grid=grid, strip_stealth=strip_stealth)
    attr_norm = canonicalize_text(claim.attribute_key, grid=grid, strip_stealth=strip_stealth)
    if not attr_norm:
        group_raw = str(claim.metadata.get("claim_group_id", "")).strip()
        attr_norm = canonicalize_text(group_raw, grid=grid, strip_stealth=strip_stealth)
    if not entity_norm or not attr_norm:
        return None
    return (entity_norm, attr_norm)


def check_contradictions(
    claims: Iterable[ClaimRecord],
    grid: NodeGrid,
    cell: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Detect deterministic numeric, date, polarity, and scope conflicts within claim groups."""
    strip_stealth = bool(cell["strip_stealth_chars"])
    rel_tol = Decimal(str(cell["numeric_rel_tolerance"]))
    abs_tol = Decimal(str(cell["numeric_abs_tolerance"]))
    date_tol_days = int(cell["date_tolerance_days"])
    check_dates = bool(cell["check_date_conflicts"])
    check_polarity = bool(cell["check_polarity_conflicts"])
    check_scope = bool(cell["check_scope_conflicts"])
    precision = int(cell["decimal_precision"])

    groups: dict[tuple[str, str], list[ClaimRecord]] = {}
    for claim in sorted(claims, key=lambda item: item.claim_id):
        key = _group_key(claim, grid=grid, strip_stealth=strip_stealth)
        if key is not None:
            groups.setdefault(key, []).append(claim)

    conflicts: list[dict[str, Any]] = []
    with localcontext() as ctx:
        ctx.prec = precision
        for key in sorted(groups.keys()):
            members = sorted(groups[key], key=lambda item: item.claim_id)
            entity_norm, attr_norm = key
            member_count = len(members)
            for idx in range(member_count):
                left = members[idx]
                left_num, left_unit = _extract_numeric_and_unit(left, grid=grid, strip_stealth=strip_stealth)
                left_date = _extract_date(left, grid=grid, strip_stealth=strip_stealth)
                left_pol, left_pol_cue = _extract_polarity(left, grid=grid, strip_stealth=strip_stealth)
                left_scope = _extract_scope_profile(left, grid=grid, strip_stealth=strip_stealth)

                for jdx in range(idx + 1, member_count):
                    right = members[jdx]
                    right_num, right_unit = _extract_numeric_and_unit(right, grid=grid, strip_stealth=strip_stealth)
                    right_date = _extract_date(right, grid=grid, strip_stealth=strip_stealth)
                    right_pol, right_pol_cue = _extract_polarity(right, grid=grid, strip_stealth=strip_stealth)
                    right_scope = _extract_scope_profile(right, grid=grid, strip_stealth=strip_stealth)

                    scope_diffs: dict[str, dict[str, str]] = {}
                    if check_scope:
                        shared_dims = sorted(set(left_scope.keys()) & set(right_scope.keys()))
                        for dim in shared_dims:
                            if left_scope[dim] != right_scope[dim]:
                                scope_diffs[dim] = {
                                    "left": left_scope[dim],
                                    "right": right_scope[dim],
                                }
                        if scope_diffs:
                            conflicts.append(
                                {
                                    "conflict_type": "scope",
                                    "entity_id": entity_norm,
                                    "attribute_key": attr_norm,
                                    "left_claim_id": left.claim_id,
                                    "right_claim_id": right.claim_id,
                                    "details": {"differing_dimensions": scope_diffs},
                                }
                            )

                    units_compatible = (not left_unit and not right_unit) or (left_unit == right_unit)
                    numeric_conflict_found = False
                    if left_num is not None and right_num is not None and units_compatible:
                        delta = abs(left_num - right_num)
                        scale = max(abs(left_num), abs(right_num))
                        allowed = max(abs_tol, rel_tol * scale)
                        if delta > allowed:
                            numeric_conflict_found = True
                            conflicts.append(
                                {
                                    "conflict_type": "numeric_tolerance",
                                    "entity_id": entity_norm,
                                    "attribute_key": attr_norm,
                                    "left_claim_id": left.claim_id,
                                    "right_claim_id": right.claim_id,
                                    "details": {
                                        "left_value": str(left_num),
                                        "right_value": str(right_num),
                                        "unit": left_unit or right_unit,
                                        "delta": str(delta),
                                        "allowed_tolerance": str(allowed),
                                        "rel_tolerance": str(rel_tol),
                                        "abs_tolerance": str(abs_tol),
                                    },
                                }
                            )

                    if check_dates and left_date is not None and right_date is not None:
                        delta_days = abs((left_date - right_date).days)
                        if delta_days > date_tol_days:
                            conflicts.append(
                                {
                                    "conflict_type": "date",
                                    "entity_id": entity_norm,
                                    "attribute_key": attr_norm,
                                    "left_claim_id": left.claim_id,
                                    "right_claim_id": right.claim_id,
                                    "details": {
                                        "left_date": left_date.isoformat(),
                                        "right_date": right_date.isoformat(),
                                        "delta_days": delta_days,
                                        "allowed_days": date_tol_days,
                                    },
                                }
                            )

                    if (
                        check_polarity
                        and not numeric_conflict_found
                        and not scope_diffs
                        and left_pol != right_pol
                    ):
                        conflicts.append(
                            {
                                "conflict_type": "polarity",
                                "entity_id": entity_norm,
                                "attribute_key": attr_norm,
                                "left_claim_id": left.claim_id,
                                "right_claim_id": right.claim_id,
                                "details": {
                                    "left_polarity": left_pol,
                                    "left_cue": left_pol_cue,
                                    "right_polarity": right_pol,
                                    "right_cue": right_pol_cue,
                                },
                            }
                        )

    return sorted(
        conflicts,
        key=lambda item: (
            item["entity_id"],
            item["attribute_key"],
            item["left_claim_id"],
            item["right_claim_id"],
            item["conflict_type"],
        ),
    )
