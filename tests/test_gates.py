"""Mechanical Rule 01, Rule 02, Rule 03 (stdlib-only), and typography conformance tests."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

from claim_consistency_auditor.gates import (
    check_no_em_dash,
    domain_agnostic_naming_gate,
    scan_python_ast_magic_literals,
    zero_hardcoded_values_ast_gate,
)
from claim_consistency_auditor.grid_runtime import NodeGrid

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PACKAGE_ROOT / "src"
SKILL_FILE = Path("/home/username/.agents/skills/claim-consistency-auditor/SKILL.md")


def test_src_has_zero_hardcoded_numeric_magic_literals() -> None:
    grid = NodeGrid.load_default()
    violations = zero_hardcoded_values_ast_gate(SRC_DIR, grid.allowed_numeric_literals)
    assert violations == [], f"Unexpected magic literals: {violations}"


def test_ast_gate_detects_magic_literals_and_allows_identities() -> None:
    allowed = (0, 1, -1, 0.0, 1.0)
    clean_code = "a = 0\nb = 1\nc = -1\nd = 0.0\ne = 1.0\nf = True\ng = False\n"
    assert scan_python_ast_magic_literals(clean_code, allowed) == []

    bad_code = "x = 2\ny = 0.5\nz = -3\nw = int('ff', 16)\n"
    hits = scan_python_ast_magic_literals(bad_code, allowed)
    values = [item.value for item in hits]
    assert values == [2, 0.5, -3, 16]


def test_domain_agnostic_naming_gate_passes_package() -> None:
    grid = NodeGrid.load_default()
    violations = domain_agnostic_naming_gate(PACKAGE_ROOT, grid.forbidden_domain_tokens)
    assert violations == [], f"Unexpected naming violations: {violations}"


def test_domain_agnostic_naming_gate_catches_industry_terms(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "config").mkdir()
    (tmp_path / "src" / "healthcare_router.py").write_text(
        "class RealEstateProcessor:\n    pass\n\ndef score_mortgage_loan():\n    return 0\n",
        encoding="utf-8",
    )
    (tmp_path / "config" / "sample.json").write_text(
        '{"schema_id": "fintech_pipeline_v1"}',
        encoding="utf-8",
    )
    grid = NodeGrid.load_default()
    violations = domain_agnostic_naming_gate(tmp_path, grid.forbidden_domain_tokens)
    matched = {(v.kind, v.matched_token) for v in violations}
    assert ("filename", "healthcare") in matched
    assert ("ClassDef", "real_estate") in matched
    assert ("FunctionDef", "mortgage") in matched
    assert ("schema_id", "fintech") in matched


def test_src_uses_pure_python_stdlib_only() -> None:
    allowed_top_level = set(sys.stdlib_module_names) | {"claim_consistency_auditor"}
    external_imports: list[tuple[str, str]] = []
    for py_file in sorted(SRC_DIR.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", 1)[0]
                    if top not in allowed_top_level:
                        external_imports.append((str(py_file), alias.name))
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    continue
                if node.module:
                    top = node.module.split(".", 1)[0]
                    if top not in allowed_top_level:
                        external_imports.append((str(py_file), node.module))
    assert external_imports == [], f"Non-stdlib imports detected: {external_imports}"


def test_no_em_dashes_in_package_and_skill() -> None:
    targets: list[Path] = [
        PACKAGE_ROOT / "README.md",
        PACKAGE_ROOT / "pyproject.toml",
        PACKAGE_ROOT / "LICENSE",
    ]
    for folder in ("config", "src", "tests"):
        for path in sorted((PACKAGE_ROOT / folder).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                targets.append(path)
    if SKILL_FILE.is_file():
        targets.append(SKILL_FILE)

    offenders = [str(p) for p in targets if not check_no_em_dash(p.read_text(encoding="utf-8"))]
    assert offenders == [], f"Em dashes found in: {offenders}"
