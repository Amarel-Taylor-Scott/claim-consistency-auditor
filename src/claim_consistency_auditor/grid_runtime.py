"""Configuration Settings Grid runtime with bounds clamping, ledger lifecycle, and regime selection."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping

DEFAULT_GRID_FILENAME = "claim_audit_grid.json"
DEFAULT_TAXONOMY_FILENAME = "risk_signal_taxonomy.json"
CONFIG_DIR_ENV_VAR = "CLAIM_AUDIT_CONFIG_DIR"


def canonical_json(payload: Any) -> str:
    """Serialize data deterministically with sorted keys and compact separators."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def format_json(payload: Any, indent: int) -> str:
    """Serialize data deterministically for human-readable output using grid indent."""
    if indent <= 0:
        return json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return json.dumps(payload, sort_keys=True, indent=indent, ensure_ascii=False)


def sha256_hex(text: str, hex_length: int | None = None) -> str:
    """Compute SHA-256 hex digest of UTF-8 text, optionally truncated to grid length."""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if hex_length is None:
        return digest
    return digest[:hex_length]


def resolve_config_dir(explicit_dir: str | Path | None = None) -> Path:
    """Locate the package config directory without hardcoded directory depth indices."""
    if explicit_dir is not None:
        candidate = Path(explicit_dir).expanduser().resolve()
        if (candidate / DEFAULT_GRID_FILENAME).is_file():
            return candidate
        raise FileNotFoundError(f"Config grid not found in explicit directory: {candidate}")

    env_dir = os.environ.get(CONFIG_DIR_ENV_VAR)
    if env_dir:
        candidate = Path(env_dir).expanduser().resolve()
        if (candidate / DEFAULT_GRID_FILENAME).is_file():
            return candidate
        raise FileNotFoundError(f"Config grid not found in {CONFIG_DIR_ENV_VAR}: {candidate}")

    for parent in Path(__file__).resolve().parents:
        candidate = parent / "config"
        if (candidate / DEFAULT_GRID_FILENAME).is_file():
            return candidate

    prefix_candidate = Path(sys.prefix) / "share" / "claim_consistency_auditor" / "config"
    if (prefix_candidate / DEFAULT_GRID_FILENAME).is_file():
        return prefix_candidate

    raise FileNotFoundError(f"Unable to locate {DEFAULT_GRID_FILENAME}")


@dataclass(frozen=True)
class NodeParameter:
    """Schema descriptor for one tunable axis in a NodeGrid."""

    name: str
    param_type: str
    default: Any
    low: int | None = None
    high: int | None = None
    step: int | None = None
    choices: tuple[Any, ...] = ()

    @classmethod
    def from_dict(cls, name: str, raw: Mapping[str, Any]) -> "NodeParameter":
        param_type = str(raw["type"])
        default = raw["default"]
        if param_type == "integer_range":
            return cls(
                name=name,
                param_type=param_type,
                default=int(default),
                low=int(raw["low"]),
                high=int(raw["high"]),
                step=int(raw.get("step", 1)),
            )
        if param_type == "choice":
            choices = tuple(raw["choices"])
            if default not in choices:
                raise ValueError(f"Axis '{name}' default {default!r} not in choices {choices!r}")
            return cls(name=name, param_type=param_type, default=default, choices=choices)
        if param_type == "boolean":
            return cls(name=name, param_type=param_type, default=bool(default))
        raise ValueError(f"Unsupported parameter type '{param_type}' for axis '{name}'")

    def to_dict(self) -> dict[str, Any]:
        if self.param_type == "integer_range":
            return {
                "type": self.param_type,
                "low": self.low,
                "high": self.high,
                "default": self.default,
                "step": self.step,
            }
        if self.param_type == "choice":
            return {
                "type": self.param_type,
                "choices": list(self.choices),
                "default": self.default,
            }
        return {"type": self.param_type, "default": self.default}


class ParameterBounds:
    """Runtime clamping and validation against declared NodeParameter axes."""

    def __init__(self, axes: Mapping[str, NodeParameter]) -> None:
        self._axes = dict(axes)

    def clamp(self, name: str, value: Any) -> Any:
        if name not in self._axes:
            raise KeyError(f"Unknown configuration axis: {name}")
        param = self._axes[name]
        if param.param_type == "boolean":
            if not isinstance(value, bool):
                raise TypeError(f"Axis '{name}' requires boolean, got {type(value).__name__}")
            return value
        if param.param_type == "integer_range":
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"Axis '{name}' requires integer, got {type(value).__name__}")
            assert param.low is not None and param.high is not None
            if value < param.low:
                return param.low
            if value > param.high:
                return param.high
            return value
        if param.param_type == "choice":
            if value in param.choices:
                return value
            numeric_choices = [
                Decimal(str(choice))
                for choice in param.choices
                if isinstance(choice, (int, float)) and not isinstance(choice, bool)
            ]
            if (
                numeric_choices
                and isinstance(value, (int, float, Decimal))
                and not isinstance(value, bool)
            ):
                target = Decimal(str(value))
                closest = min(numeric_choices, key=lambda item: (abs(item - target), item))
                for choice in param.choices:
                    if (
                        isinstance(choice, (int, float))
                        and not isinstance(choice, bool)
                        and Decimal(str(choice)) == closest
                    ):
                        return choice
            raise ValueError(f"Axis '{name}' value {value!r} not permitted by choices {param.choices!r}")
        raise ValueError(f"Unsupported axis type: {param.param_type}")


class NodeGrid:
    """Immutable multi-dimensional configuration settings grid loaded from JSON."""

    def __init__(self, raw: Mapping[str, Any]) -> None:
        self._raw = copy.deepcopy(dict(raw))
        self.schema_id: str = str(self._raw["schema_id"])
        self.generation: int = int(self._raw["generation"])
        self.epistemic_scope_notice: str = str(self._raw["epistemic_scope_notice"])
        self.intent_inference_prohibited: bool = bool(self._raw["intent_inference_prohibited"])
        self.human_review_required: bool = bool(self._raw["human_review_required"])
        self.allowed_numeric_literals: tuple[Any, ...] = tuple(self._raw["allowed_numeric_literals"])
        self.allowed_statuses: tuple[str, ...] = tuple(str(s) for s in self._raw["allowed_statuses"])
        self.ledger_lifecycle_states: tuple[str, ...] = tuple(
            str(s) for s in self._raw["ledger_lifecycle_states"]
        )
        self.genesis_hash_char: str = str(self._raw["genesis_hash_char"])
        self.genesis_hash_repeat: int = int(self._raw["genesis_hash_repeat"])
        self.disallowed_output_keys: tuple[str, ...] = tuple(
            str(k).lower() for k in self._raw["disallowed_output_keys"]
        )
        self.forbidden_domain_tokens: tuple[str, ...] = tuple(
            str(k).lower() for k in self._raw["forbidden_domain_tokens"]
        )
        self.stealth_codepoints: tuple[str, ...] = tuple(str(c) for c in self._raw["stealth_codepoints"])
        self.allowed_control_chars: tuple[str, ...] = tuple(
            str(c) for c in self._raw["allowed_control_chars"]
        )
        self.polarity_negation_terms: tuple[str, ...] = tuple(
            str(t).lower() for t in self._raw["polarity_negation_terms"]
        )
        self.scope_qualifiers: dict[str, tuple[str, ...]] = {
            str(dim): tuple(str(tok).lower() for tok in tokens)
            for dim, tokens in self._raw["scope_qualifiers"].items()
        }
        self.injection_patterns: tuple[dict[str, str], ...] = tuple(
            {str(k): str(v) for k, v in entry.items()}
            for entry in self._raw["injection_patterns"]
        )
        self.expansion_policy: dict[str, Any] = dict(self._raw["expansion_policy"])
        self.analog_scoring: dict[str, Any] = dict(self._raw.get("analog_scoring", {}))
        self.constraints: tuple[dict[str, str], ...] = tuple(
            {str(k): str(v) for k, v in item.items()} for item in self._raw.get("constraints", ())
        )
        self.regimes: dict[str, dict[str, Any]] = {
            str(name): dict(values) for name, values in self._raw.get("regimes", {}).items()
        }
        self.axes: dict[str, NodeParameter] = {
            str(name): NodeParameter.from_dict(str(name), spec)
            for name, spec in self._raw["axes"].items()
        }
        self.bounds = ParameterBounds(self.axes)
        self.validate_cell(self.resolve_cell("default"))

    @classmethod
    def from_file(cls, path: str | Path) -> "NodeGrid":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(raw)

    @classmethod
    def load_default(cls, grid_path: str | Path | None = None) -> "NodeGrid":
        if grid_path is not None:
            return cls.from_file(grid_path)
        config_dir = resolve_config_dir()
        return cls.from_file(config_dir / DEFAULT_GRID_FILENAME)

    def genesis_hash(self) -> str:
        """Return the configured genesis previous-hash string."""
        return self.genesis_hash_char * self.genesis_hash_repeat

    def resolve_cell(
        self,
        regime: str = "default",
        overrides: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Resolve a bounded, constraint-checked configuration cell for a regime."""
        if regime not in self.regimes:
            raise KeyError(f"Unknown regime '{regime}'. Available: {sorted(self.regimes)}")
        cell: dict[str, Any] = {name: param.default for name, param in self.axes.items()}
        for key, value in self.regimes[regime].items():
            cell[key] = self.bounds.clamp(key, value)
        if overrides:
            for key, value in overrides.items():
                cell[key] = self.bounds.clamp(key, value)
        self.validate_cell(cell)
        return cell

    def validate_cell(self, cell: Mapping[str, Any]) -> None:
        """Enforce declarative cross-parameter constraints."""
        for constraint in self.constraints:
            left = cell[constraint["left"]]
            right = cell[constraint["right"]]
            op = constraint["op"]
            if op == ">=" and not (left >= right):
                raise ValueError(f"Constraint '{constraint['id']}' failed: {left!r} >= {right!r}")
            if op == "<=" and not (left <= right):
                raise ValueError(f"Constraint '{constraint['id']}' failed: {left!r} <= {right!r}")
            if op == ">" and not (left > right):
                raise ValueError(f"Constraint '{constraint['id']}' failed: {left!r} > {right!r}")
            if op == "<" and not (left < right):
                raise ValueError(f"Constraint '{constraint['id']}' failed: {left!r} < {right!r}")
            if op == "==" and not (left == right):
                raise ValueError(f"Constraint '{constraint['id']}' failed: {left!r} == {right!r}")

    def cell_hash(self, cell: Mapping[str, Any]) -> str:
        """Compute canonical SHA-256 hash of a resolved configuration cell."""
        hex_length = int(cell["hash_hex_length"])
        return sha256_hex(canonical_json(dict(cell)), hex_length=hex_length)

    def expand_boundary(self, axis_name: str, direction: str) -> "NodeGrid":
        """Create a next-generation NodeGrid with one axis expanded past its endpoint."""
        if axis_name not in self.axes:
            raise KeyError(f"Unknown axis: {axis_name}")
        if direction not in ("low", "high"):
            raise ValueError("direction must be 'low' or 'high'")
        raw_next = copy.deepcopy(self._raw)
        axis_raw = raw_next["axes"][axis_name]
        param = self.axes[axis_name]
        if param.param_type == "integer_range":
            assert param.low is not None and param.high is not None and param.step is not None
            multiplier = int(self.expansion_policy["integer_step_multiplier"])
            min_step = int(self.expansion_policy["integer_min_step"])
            delta = max(min_step, param.step * multiplier)
            if direction == "high":
                axis_raw["high"] = param.high + delta
            else:
                axis_raw["low"] = max(0, param.low - delta)
        elif param.param_type == "choice":
            scale = Decimal(str(self.expansion_policy["numeric_scale_factor"]))
            numeric_values = sorted(
                Decimal(str(c))
                for c in param.choices
                if isinstance(c, (int, float)) and not isinstance(c, bool)
            )
            if not numeric_values:
                raise ValueError(f"Axis '{axis_name}' has no numeric choices to expand")
            if direction == "high":
                candidate = numeric_values[-1] * scale
                axis_raw["choices"] = list(param.choices) + [float(candidate)]
            else:
                candidate = numeric_values[0] / scale
                axis_raw["choices"] = [float(candidate)] + list(param.choices)
        else:
            raise ValueError(f"Boolean axis '{axis_name}' cannot be boundary-expanded")
        raw_next["generation"] = self.generation + 1
        return NodeGrid(raw_next)


class GridLedger:
    """Tracks configuration cell lifecycle progression and blocks unverified promotion."""

    def __init__(self, grid: NodeGrid) -> None:
        self._states = grid.ledger_lifecycle_states
        self._state_index = {state: idx for idx, state in enumerate(self._states)}
        self._records: dict[str, list[dict[str, Any]]] = {}

    def record(self, cell_id: str, state: str, evidence: Mapping[str, Any] | None = None) -> None:
        if state not in self._state_index:
            raise ValueError(f"Unknown lifecycle state '{state}'")
        history = self._records.setdefault(cell_id, [])
        if not history:
            if self._state_index[state] != 0:
                raise ValueError(
                    f"Initial lifecycle state for '{cell_id}' must be '{self._states[0]}', got '{state}'"
                )
        else:
            prev_state = history[-1]["state"]
            expected_idx = self._state_index[prev_state] + 1
            if self._state_index[state] != expected_idx:
                raise ValueError(
                    f"Invalid lifecycle transition for '{cell_id}': '{prev_state}' -> '{state}'"
                )
        history.append({"state": state, "evidence": dict(evidence or {})})

    def current_state(self, cell_id: str) -> str | None:
        history = self._records.get(cell_id)
        if not history:
            return None
        return str(history[-1]["state"])

    def is_promoted(self, cell_id: str) -> bool:
        return self.current_state(cell_id) == self._states[-1]

    def history(self, cell_id: str) -> list[dict[str, Any]]:
        return copy.deepcopy(self._records.get(cell_id, []))


class OperationCostLedger:
    """Evidence ledger mapping workload signatures to empirical regime costs."""

    def __init__(self) -> None:
        self._entries: list[dict[str, Any]] = []

    def record(
        self,
        workload_signature: str,
        regime: str,
        cost_units: Decimal | float | int,
        sample_count: int,
        verified: bool,
    ) -> None:
        if sample_count <= 0:
            raise ValueError("sample_count must be positive")
        cost_dec = Decimal(str(cost_units))
        if cost_dec < Decimal(0):
            raise ValueError("cost_units must be non-negative")
        self._entries.append(
            {
                "workload_signature": workload_signature,
                "regime": regime,
                "cost_units": cost_dec,
                "sample_count": sample_count,
                "verified": bool(verified),
            }
        )

    def recommend_regime(self, workload_signature: str, fallback: str = "default") -> str:
        """Select the verified regime with lowest total cost per sample for a signature."""
        totals: dict[str, list[Decimal]] = {}
        for entry in self._entries:
            if entry["workload_signature"] != workload_signature or not entry["verified"]:
                continue
            bucket = totals.setdefault(entry["regime"], [Decimal(0), Decimal(0)])
            bucket[0] += entry["cost_units"]
            bucket[1] += Decimal(entry["sample_count"])
        if not totals:
            return fallback
        return min(
            sorted(totals.keys()),
            key=lambda name: (totals[name][0] / totals[name][1], name),
        )


def load_taxonomy(taxonomy_path: str | Path | None = None) -> dict[str, Any]:
    """Load the declarative surface risk signal taxonomy JSON."""
    if taxonomy_path is not None:
        return json.loads(Path(taxonomy_path).read_text(encoding="utf-8"))
    config_dir = resolve_config_dir()
    return json.loads((config_dir / DEFAULT_TAXONOMY_FILENAME).read_text(encoding="utf-8"))
