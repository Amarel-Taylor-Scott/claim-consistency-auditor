# claim-consistency-auditor

Pure-Python (stdlib-only) deterministic auditor for epistemic claim consistency, source lineage collapse, quote span verification, contradiction detection, surface linguistic triage cues, injection quarantine, and probabilistic calibration.

## Honest Anti-Pseudoscience Scope

This package performs **deterministic consistency and provenance auditing only**.

It **DOES NOT** perform and **must never be represented as** performing:
- polygraph or physiological lie detection
- micro-expression analysis
- pronoun-based lie detection or deception heuristics
- deception probability estimation or lie scoring
- speaker intent inference
- individual credibility, honesty, or guilt scoring

Every report, calibration output, ledger verification output, and sample plan carries mandatory scope fields:
- `epistemic_scope_notice`
- `intent_inference_prohibited: true`
- `human_review_required: true`

Runtime output gates fail closed if any disallowed pseudoscience key appears anywhere in a generated report.

## Modules

- `grid_runtime.py`: `NodeGrid`, `NodeParameter`, `ParameterBounds`, `GridLedger` lifecycle enforcement, `OperationCostLedger` regime selection, and boundary auto-expansion.
- `gates.py`: `ZeroHardcodedValuesAstGate`, `DomainAgnosticNamingGate`, disallowed output key checks, and em-dash checks.
- `schema.py`: universal `SourceRecord`, `ClaimRecord`, `CitationSpan`, `AuditInput`, and NFKC/stealth-stripping canonicalization.
- `lineage_collapse.py`: deterministic union-find clustering by `origin_id`, `upstream_id` chains, canonical text SHA-256, and word-shingle Jaccard similarity yielding `n_eff`.
- `quote_span_verifier.py`: exact and normalized quote verification with minimum span length and ISO-date staleness cutoffs.
- `contradiction_checker.py`: exact `Decimal` numeric-tolerance checks, date conflicts, polarity conflicts, and scope-dimension conflicts.
- `linguistic_risk_triage.py`: declarative taxonomy cue matcher (`config/risk_signal_taxonomy.json`) returning rule IDs, spans, and verification triage actions (never a lie score).
- `injection_quarantine.py`: fail-closed prompt-injection and stealth-character scanner treating all untrusted text strictly as data.
- `epistemic_ledger.py`: classification across the 5 permitted statuses (`verified_by_span`, `corroborated_independent`, `single_lineage_uncorroborated`, `contested_conflict`, `insufficient_evidence_abstain`) with dual-channel `0-100%` `analog_profile` calibration (`usable_confidence_floor_0_100 = 70` default) and an append-only SHA-256 hash chain.
- `calibration.py`: exact `Decimal` Brier score, log-loss, abstention rate, peer-family diversity (Simpson effective count), continuous `0-100%` `evaluate_analog_confidence_calibration` (`70%` default usable confidence floor with canonical SHA-256 receipts), `evaluate_calibration_drift` window comparison, and exact hypergeometric zero-acceptance spot-check sample planning.
- `computer_use_verifier.py`: Zero-API Computer-Use screen-claim verification helpers (`scrub_screen_capture_os14`, `detect_human_handoff_gate`, `verify_computer_use_screen_claims`) with monotonic `fencing_token` checks, fail-closed `human_handoff_required` pauses on auth/MFA/CAPTCHA/Turnstile screens, Set-of-Mark `[1..N]` extraction, `OS-14` secret/PII scrubbing, and `0-100%` pre-click confidence receipts.
- `otel_bridge.py`: deterministic zero-LLM atomic claim passage decomposer (`decompose_passage_to_atomic_claims`) and OpenTelemetry `gen_ai.*` / OTLP span bundle extractor and exporter (`extract_audit_bundle_from_otel_spans`, `export_audit_report_to_otel_spans`).
- `ci_reporters.py`: SARIF 2.1.0 and JUnit XML CI reporters (`--format sarif|junit|otel`).
- `report_builder.py`: deterministic pipeline runner returning canonical receipted JSON.
- `mcp_server.py`: 6-tool zero-dependency stdio JSON-RPC 2.0 MCP server (`audit_claim_bundle`, `verify_epistemic_ledger`, `evaluate_calibration`, `evaluate_analog_calibration`, `hypergeometric_sample_plan`, `verify_screen_claims`).
- `cli.py`: `audit`, `audit-otel`, `verify-ledger`, `calibrate`, `calibrate-analog`, `calibration-drift`, `verify-screen-claims`, `sample-plan`, and `serve-mcp` commands.

## Configuration Grids

All thresholds, windows, tolerances, hash lengths, JSON formatting, regex rules, stealth codepoints, and gate token lists live in external declarative JSON:
- `config/claim_audit_grid.json`
- `config/risk_signal_taxonomy.json`

Operational Python modules under `src/` contain zero hardcoded numeric magic literals (only structural identities `{0, 1, -1, 0.0, 1.0}`, booleans, and empty literals).

## Install & Test

```bash
pip install -e .
PYTHONPATH=src python3 -m pytest -q
```

## CLI Usage

```bash
claim-consistency-auditor audit --input bundle.json --output report.json --as-of 2026-12-20
claim-consistency-auditor audit-otel --input otlp_spans.json --format sarif --output audit.sarif
claim-consistency-auditor verify-ledger --input report.json
claim-consistency-auditor calibrate --input calibration.json
claim-consistency-auditor calibrate-analog --input analog_calibration.json --usable-floor 70
claim-consistency-auditor calibration-drift --baseline base_cal.json --candidate cand_cal.json --fail-on-drift
claim-consistency-auditor verify-screen-claims --input screen_payload.json --usable-floor 70 --as-of 2026-12-21
claim-consistency-auditor sample-plan --population 200 --confidence 0.95 --max-error-rate 0.05 --seed run-1
```

You can also invoke via `python3 -m claim_consistency_auditor ...` and select alternate grid regimes with `--regime strict_verification` (`80%` floor) or `--regime high_throughput_triage` (`60%` floor).

## Related Free Teleion Labs Ecosystem

- [org-brain-generator](https://github.com/Amarel-Taylor-Scott/org-brain-generator): Pure-stdlib MIT Analog `0-100` Epistemic Org Brain generator (`70%` default usable confidence floor) with `44` CLI subcommands, `15` STDIO/HTTP `/mcp/v1` tools, and Zero-API Computer-Use onboarding.
- [Teleion Labs 0-100 Analog Confidence & Contention Grader](https://teleionlabs.com/grader): Free continuous `0-100` epistemic confidence and contention evaluator.
- [SKILL.md](SKILL.md) | [llms.txt](llms.txt) | [ATTRIBUTION_AND_PRIOR_ART.md](ATTRIBUTION_AND_PRIOR_ART.md)

## License

MIT
