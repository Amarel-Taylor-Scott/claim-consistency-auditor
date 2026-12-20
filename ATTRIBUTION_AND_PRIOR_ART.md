# Attribution, Prior Art, and Originality Notice

This repository contains **original, clean-room Python standard library implementations** released under the MIT License (`LICENSE`). No third-party source code is copied or vendored into `src/` or `config/`.

Conceptual inspirations, formal scoring rules, and open standards referenced by `claim-consistency-auditor` are credited below:

| Concept Used | Foundational Author(s) / Standard | Reference | Our Implementation |
| :--- | :--- | :--- | :--- |
| Belief, Disbelief, and Explicit Uncertainty | G. Shafer (1976); A. Josang (2016) | *A Mathematical Theory of Evidence*; *Subjective Logic* | Dual-channel `support_strength_0_100` and `refutation_strength_0_100` plus `tension_index_0_100` and `null` unknowns in `epistemic_ledger.py`. |
| Disconfirmation & Competing Claims | R. J. Heuer Jr. (1999) | *Psychology of Intelligence Analysis* (ACH) | Structural contradiction pairing across numeric, date, polarity, and scope qualifiers. |
| Proper Scoring & Calibration Error | G. W. Brier (1950); C. Guo, G. Pleiss, Y. Sun, K. Q. Weinberger (2017) | *Monthly Weather Review* 78(1); ICML 2017 | Brier score, abstention rate, and calibration reporting in `calibration.py`. |
| Provenance & Lineage Collapse | L. Moreau, P. Missier et al. | W3C PROV-O Recommendation (2013) | Root-origin deduplication (`n_eff` and `echo_duplication_ratio_0_100`) in `lineage_collapse.py`. |
| JSON Canonicalization & Hash Chaining | A. Rundgren, B. Jordan, S. Erdtman | IETF RFC 8785 (JCS); NIST FIPS 180-4 (SHA-256) | Deterministic canonical JSON hash-chaining across append-only epistemic ledger entries. |
| CI Reporting Formats | OASIS SARIF v2.1.0; JUnit XML convention | OASIS Standard (2020) | Machine-readable CI findings export in `report_builder.py` / CI reporters. |

## Scope & Anti-Plagiarism Commitment

- Deterministic consistency, citation-span, lineage, contradiction, and calibration auditing only.
- Zero intent inference, deception scoring, or unattributed third-party text reuse.
- Please report any missing credit or license notice concern via the repository issue tracker.
