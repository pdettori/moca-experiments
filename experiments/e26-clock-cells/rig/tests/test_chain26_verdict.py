"""chain26.py verdict: the label E24's judge writes, a string or {"label": ..., "evidence": ...}."""
import json
import os
import subprocess
import sys

C26 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "chain26.py")


def verdict(tmp, v):
    (tmp / "e24-verdict.json").write_text(json.dumps(v))
    return subprocess.run([sys.executable, C26, "verdict", str(tmp)], capture_output=True, text=True)


def test_dict_label_prints_its_name(tmp_path):
    r = verdict(tmp_path, {"holds": False, "label": {"label": "none", "evidence": {"host_cpu_mean": 26.4}}})
    assert r.returncode == 0 and r.stdout.split() == ["false", "none"]


def test_string_label_and_hold(tmp_path):
    r = verdict(tmp_path, {"holds": False, "label": "cpu"})
    assert r.stdout.split() == ["false", "cpu"]
    r = verdict(tmp_path, {"holds": True, "label": None})
    assert r.stdout.split() == ["true", "-"]


def counts(tmp, name, warmup, repeat_required):
    d = tmp / name
    d.mkdir()
    (d / "record.json").write_text(json.dumps({"repeat_required": repeat_required}))
    (d / "params.json").write_text(json.dumps({"warmup_s": warmup}))
    r = subprocess.run([sys.executable, C26, "counts", str(d)], capture_output=True, text=True)
    return r.returncode, r.stdout.strip()


def test_counts_drift_repeat_due_is_not_counted(tmp_path):
    assert counts(tmp_path, "N192-ta-s9", 1200, True) == (0, "no: drift repeat")


def test_counts_otherwise(tmp_path):
    assert counts(tmp_path, "N192-ta-s8", 1200, False) == (0, "yes")
    assert counts(tmp_path, "N192-ta-repeat-s9", 2400, True) == (0, "yes")  # the repeat counts whatever its drift
    assert counts(tmp_path, "N1024-cp", 7200, True) == (0, "yes")  # 3600 s and more: the age check, not the drift repeat
