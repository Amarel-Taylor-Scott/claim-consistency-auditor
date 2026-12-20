"""CLI smoke tests for audit, verify-ledger, calibrate, and sample-plan subcommands."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC_DIR)
    return subprocess.run(
        [sys.executable, "-m", "claim_consistency_auditor", *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def test_cli_end_to_end_smoke(tmp_path: Path) -> None:
    bundle_path = tmp_path / "bundle.json"
    report_path = tmp_path / "report.json"
    tampered_path = tmp_path / "tampered.json"
    cal_path = tmp_path / "cal.json"
    ids_path = tmp_path / "ids.json"

    bundle_path.write_text(
        json.dumps(
            {
                "as_of_date": "2026-12-20",
                "sources": [
                    {
                        "source_id": "s1",
                        "origin_id": "o1",
                        "peer_family": "fam_a",
                        "published_at": "2026-12-10",
                        "text": "Benchmark output remained steady at 250 units per interval.",
                    }
                ],
                "claims": [
                    {
                        "claim_id": "c1",
                        "entity_id": "ent_1",
                        "text": "Benchmark output remained steady at 250 units per interval.",
                        "citations": [
                            {
                                "source_id": "s1",
                                "quote": "steady at 250 units per interval",
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    audit_res = _run_cli("audit", "--input", str(bundle_path), "--output", str(report_path))
    assert audit_res.returncode == 0, audit_res.stderr
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["intent_inference_prohibited"] is True
    assert report["human_review_required"] is True
    assert report["summary"]["ledger_valid"] is True

    verify_ok = _run_cli("verify-ledger", "--input", str(report_path))
    assert verify_ok.returncode == 0, verify_ok.stderr
    assert json.loads(verify_ok.stdout)["valid"] is True

    tampered = json.loads(report_path.read_text(encoding="utf-8"))
    tampered["epistemic_ledger"]["entries"][0]["status"] = "corroborated_independent"
    tampered_path.write_text(json.dumps(tampered), encoding="utf-8")
    verify_bad = _run_cli("verify-ledger", "--input", str(tampered_path))
    assert verify_bad.returncode == 1
    assert json.loads(verify_bad.stdout)["valid"] is False

    cal_path.write_text(
        json.dumps(
            {
                "records": [
                    {"id": "r1", "probability": 0.9, "outcome": 1, "peer_family": "fam_a"},
                    {"id": "r2", "probability": 0.1, "outcome": 0, "peer_family": "fam_b"},
                ]
            }
        ),
        encoding="utf-8",
    )
    cal_res = _run_cli("calibrate", "--input", str(cal_path))
    assert cal_res.returncode == 0, cal_res.stderr
    cal_json = json.loads(cal_res.stdout)
    assert cal_json["calibration_status"] == "within_target_thresholds"
    assert cal_json["intent_inference_prohibited"] is True

    ids_path.write_text(json.dumps([f"id_{i:03d}" for i in range(100)]), encoding="utf-8")
    samp_res = _run_cli(
        "sample-plan",
        "--records",
        str(ids_path),
        "--confidence",
        "0.95",
        "--max-error-rate",
        "0.05",
        "--seed",
        "smoke",
    )
    assert samp_res.returncode == 0, samp_res.stderr
    samp_json = json.loads(samp_res.stdout)
    assert samp_json["population_size"] == 100
    assert len(samp_json["selected_record_ids"]) == samp_json["sample_size"]
