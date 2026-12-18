"""Tests for predict.py's calibration-directory input (pytest)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import predict  # noqa: E402


def test_calibration_arm_finds_the_n1_runs_and_skips_superseded_ones(tmp_path):
    root = tmp_path / "long" / "sbx"
    for d in ("N1-s1", "N1-probe-test", "N1-s2.prev-20261216T000000Z", "N1"):
        (root / d).mkdir(parents=True)
    for d in ("N1-s1", "N1-probe-test", "N1-s2.prev-20261216T000000Z"):
        (root / d / "record.json").write_text(json.dumps({"n": 1}))
    (root / "N1" / "baseline.json").write_text(json.dumps({"excess_p95_ms": 100.0}))
    arm = predict.calibration_arm(str(root), "per-exec", None)
    assert [os.path.basename(d) for d in arm.n1_dirs] == ["N1-probe-test", "N1-s1"]
    assert arm.baseline()["excess_p95_ms"] == 100.0
    assert arm.record(arm.n1_dirs[1]) == {"n": 1}
    assert arm.life_core_s > 0 and arm.point == "long" and arm.name == "sbx"


def test_calibration_arm_refuses_an_empty_root(tmp_path):
    (tmp_path / "x").mkdir()
    try:
        predict.calibration_arm(str(tmp_path / "x"), "resident", None)
    except SystemExit as e:
        assert "no N1-*" in str(e)
    else:
        raise AssertionError("expected SystemExit")
