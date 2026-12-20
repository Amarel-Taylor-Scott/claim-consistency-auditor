"""Mechanical conformance gates: zero hardcoded numeric literals, domain-agnostic naming, and anti-pseudoscience output checks."""

from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

EM_DASH_CHAR = "\u2014"


@dataclass(frozen=True)
class NumericLiteralViolation:
    path: str
    lineno: int
    col_offset: int
    value: Any


@dataclass(frozen=True)
class NamingViolation:
    path: str
    symbol: str
    matched_token: str
    kind: str


def _matches_allowed_literal(value: Any, allowed: tuple[Any, ...]) -> bool:
    for item in allowed:
        if type(item) is type(value) and item == value:
            return True
    return False


def scan_python_ast_magic_literals(
    source_text: str,
    allowed_literals: Iterable[Any],
    path_label: str = "<memory>",
) -> list[NumericLiteralViolation]:
    """Inspect Python AST and report any numeric literal outside allowed identities."""
    allowed = tuple(allowed_literals)
    tree = ast.parse(source_text, filename=path_label)
    violations: list[NumericLiteralViolation] = []
    handled_operand_ids: set[int] = set()

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.UnaryOp)
            and isinstance(node.op, ast.USub)
            and isinstance(node.operand, ast.Constant)
            and isinstance(node.operand.value, (int, float, complex))
            and not isinstance(node.operand.value, bool)
        ):
            signed_value = -node.operand.value
            handled_operand_ids.add(id(node.operand))
            if not _matches_allowed_literal(signed_value, allowed):
                violations.append(
                    NumericLiteralViolation(
                        path=path_label,
                        lineno=node.lineno,
                        col_offset=node.col_offset,
                        value=signed_value,
                    )
                )

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and id(node) not in handled_operand_ids
            and isinstance(node.value, (int, float, complex))
            and not isinstance(node.value, bool)
        ):
            if not _matches_allowed_literal(node.value, allowed):
                violations.append(
                    NumericLiteralViolation(
                        path=path_label,
                        lineno=node.lineno,
                        col_offset=node.col_offset,
                        value=node.value,
                    )
                )

    return sorted(violations, key=lambda item: (item.path, item.lineno, item.col_offset))


def zero_hardcoded_values_ast_gate(
    src_dir: str | Path,
    allowed_literals: Iterable[Any],
) -> list[NumericLiteralViolation]:
    """Scan every Python source file in src_dir for disallowed numeric literals."""
    root = Path(src_dir)
    all_violations: list[NumericLiteralViolation] = []
    for py_file in sorted(root.rglob("*.py")):
        source_text = py_file.read_text(encoding="utf-8")
        all_violations.extend(
            scan_python_ast_magic_literals(
                source_text=source_text,
                allowed_literals=allowed_literals,
                path_label=str(py_file),
            )
        )
    return all_violations


def _normalize_identifier_tokens(symbol: str) -> tuple[str, set[str]]:
    snake = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", symbol).replace("-", "_").lower()
    parts = {part for part in re.split(r"[^a-z0-9]+", snake) if part}
    return snake, parts


def _find_forbidden_token(symbol: str, forbidden_tokens: tuple[str, ...]) -> str | None:
    snake, parts = _normalize_identifier_tokens(symbol)
    for token in forbidden_tokens:
        if "_" in token:
            if token in snake:
                return token
        elif token in parts:
            return token
    return None


def domain_agnostic_naming_gate(
    package_root: str | Path,
    forbidden_tokens: Iterable[str],
) -> list[NamingViolation]:
    """Check filenames, JSON schema IDs, and Python AST class/function names for vertical coupling."""
    root = Path(package_root)
    tokens = tuple(str(tok).lower() for tok in forbidden_tokens)
    violations: list[NamingViolation] = []

    for subdir_name in ("config", "src", "tests"):
        subdir = root / subdir_name
        if not subdir.is_dir():
            continue
        for entry in sorted(subdir.rglob("*")):
            if not entry.is_file() or "__pycache__" in entry.parts:
                continue
            matched = _find_forbidden_token(entry.stem, tokens)
            if matched is not None:
                violations.append(
                    NamingViolation(
                        path=str(entry),
                        symbol=entry.name,
                        matched_token=matched,
                        kind="filename",
                    )
                )
            if entry.suffix == ".json":
                payload = json.loads(entry.read_text(encoding="utf-8"))
                if isinstance(payload, dict) and "schema_id" in payload:
                    schema_id = str(payload["schema_id"])
                    schema_match = _find_forbidden_token(schema_id, tokens)
                    if schema_match is not None:
                        violations.append(
                            NamingViolation(
                                path=str(entry),
                                symbol=schema_id,
                                matched_token=schema_match,
                                kind="schema_id",
                            )
                        )
            elif entry.suffix == ".py":
                tree = ast.parse(entry.read_text(encoding="utf-8"), filename=str(entry))
                for node in ast.walk(tree):
                    if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                        ast_match = _find_forbidden_token(node.name, tokens)
                        if ast_match is not None:
                            violations.append(
                                NamingViolation(
                                    path=str(entry),
                                    symbol=node.name,
                                    matched_token=ast_match,
                                    kind=type(node).__name__,
                                )
                            )

    return sorted(violations, key=lambda item: (item.path, item.kind, item.symbol))


def find_disallowed_output_keys(
    payload: Any,
    disallowed_keys: Iterable[str],
    prefix: str = "$",
) -> list[str]:
    """Recursively return JSON paths containing banned pseudoscience output keys."""
    banned = {str(k).lower() for k in disallowed_keys}
    hits: list[str] = []
    if isinstance(payload, Mapping):
        for key, value in payload.items():
            key_str = str(key)
            current_path = f"{prefix}.{key_str}"
            if key_str.lower() in banned:
                hits.append(current_path)
            hits.extend(find_disallowed_output_keys(value, banned, prefix=current_path))
    elif isinstance(payload, (list, tuple)):
        for idx, item in enumerate(payload):
            hits.extend(find_disallowed_output_keys(item, banned, prefix=f"{prefix}[{idx}]"))
    return hits


def assert_no_disallowed_output_keys(payload: Any, disallowed_keys: Iterable[str]) -> None:
    """Fail closed if any disallowed pseudoscience key appears anywhere in output data."""
    hits = find_disallowed_output_keys(payload, disallowed_keys)
    if hits:
        raise ValueError(f"Disallowed pseudoscience output keys detected: {hits}")


def check_no_em_dash(text: str) -> bool:
    """Return True when text contains no em dash character."""
    return EM_DASH_CHAR not in text
