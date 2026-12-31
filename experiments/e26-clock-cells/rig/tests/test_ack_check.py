"""ack_check.py: the user's pre-approved ack signature (2026-12-31)."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import ack_check as A  # noqa: E402


def rung(tmp, rules=None, label="none", rec=None, cpu=20.0, occ=0.4, aw=1.0):
    d = tmp / "N256-ta-s7"
    d.mkdir()
    r = {"warmup_s": 10, "window_s": 20, "refusals": 0, "failed_calls": 0, "oom_kills": 0, "rung_failed": None}
    r.update(rec or {})
    (d / "record.json").write_text(json.dumps(r))
    ru = {"no_failures": True, "no_refusals": True, "pace": True, "short_added": True, "tail_slowdown": False}
    ru.update(rules or {})
    (d / "e24-verdict.json").write_text(json.dumps({"label": label, "rule": {"rules": ru}}))
    with open(d / "samples.jsonl", "w") as f:
        for t in range(0, 40):  # 0..9 warm-up, 10..30 window, 31.. after
            hot = 10 <= t <= 30
            f.write(json.dumps({"t": t, "host_cpu_busy_pct": cpu if hot else 99.0,
                                "core_occ_lo": occ if hot else 0.99, "disk_await_ms": aw if hot else 50.0}) + "\n")
    return str(d)


def test_tail_only_rung_matches(tmp_path):
    ok, readings, why = A.check(rung(tmp_path))
    assert ok and why == [] and readings.startswith("cpu 20.0% occ_lo 0.400 await_p95 1.00")


def test_only_the_window_counts(tmp_path):
    # warm-up and after-window samples are hot (99%, 0.99, 50 ms); the window is not
    assert A.check(rung(tmp_path))[0]


def test_another_rule_failing_does_not_match(tmp_path):
    ok, _, why = A.check(rung(tmp_path, rules={"pace": False}))
    assert not ok and "rules failed besides the tail: pace" in why


def test_resource_label_does_not_match(tmp_path):
    assert not A.check(rung(tmp_path, label="cpu"))[0]


def test_refusals_failures_oom_do_not_match(tmp_path):
    for k in ("refusals", "failed_calls", "oom_kills"):
        d = tmp_path / k
        d.mkdir()
        assert not A.check(rung(d, rec={k: 1}))[0], k


def test_thresholds_are_strict(tmp_path):
    for kw in ({"cpu": 50.0}, {"occ": 0.80}, {"aw": 3.0}):
        d = tmp_path / str(list(kw)[0])
        d.mkdir()
        assert not A.check(rung(d, **kw))[0], kw
    d = tmp_path / "under"
    d.mkdir()
    assert A.check(rung(d, cpu=49.9, occ=0.799, aw=2.99))[0]


def test_cli_exit_codes(tmp_path, capsys):
    assert A.main(["x", rung(tmp_path)]) == 0
    assert capsys.readouterr().out.startswith("MATCH ")
    d = tmp_path / "bad"
    d.mkdir()
    assert A.main(["x", rung(d, cpu=80.0)]) == 1
    assert capsys.readouterr().out.startswith("NOMATCH ")


def test_dict_label_from_e24s_judge(tmp_path):
    d = rung(tmp_path)
    v = json.load(open(os.path.join(d, "e24-verdict.json")))
    v["label"] = {"label": "none", "evidence": {}}
    open(os.path.join(d, "e24-verdict.json"), "w").write(json.dumps(v))
    assert A.check(d)[0]
    v["label"] = {"label": "cpu", "evidence": {}}
    open(os.path.join(d, "e24-verdict.json"), "w").write(json.dumps(v))
    assert not A.check(d)[0]
