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
