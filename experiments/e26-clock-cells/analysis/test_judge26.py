"""Tests for judge26.py: E24's judge with E26's e26-host arm (chain.sh judges every E26 rung through it).

Run: python3 -m pytest experiments/e26-clock-cells/analysis/test_judge26.py -q
"""
import json
import os
import shutil
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import judge26  # noqa: E402

FIXTURE = os.path.join(HERE, "..", "..", "e24-density-model", "analysis", "testdata", "rung-min")


@pytest.fixture
def rung(tmp_path):
    d = tmp_path / "N16"
    shutil.copytree(FIXTURE, d)
    return str(d)


def verdict(d):
    with open(os.path.join(d, judge26.judge.VERDICT)) as f:
        return json.load(f)


def test_e26_host_is_judged_with_the_guard_recorded_not_judged(rung):
    # rung-min's samples carry lease ends that would trip the resident guard if any lease ended for another reason;
    # for e26-host the guard is recorded with ok true, as for E24's other non-resident arms
    os.remove(os.path.join(rung, "resets.jsonl"))  # optional off e24-resident
    assert judge26.judge.main([rung, "e26-host"]) == 0
    v = verdict(rung)
    assert v["rig_error"] is None and v["guard"]["ok"] is True and isinstance(v["holds"], bool)


def test_e26_host_guard_only(rung):
    assert judge26.judge.main([rung, "e26-host", "--guard-only"]) == 0
    v = verdict(rung)
    assert v["guard_only"] is True and v["holds"] is None and v["guard"]["ok"] is True


def test_e24_arms_unchanged_and_unknown_arm_refused(rung):
    assert set(judge26.judge.ARMS) == {"e24-resident", "e24-sbx", "e24-lease", "control", "e26-host"}
    assert judge26.judge.main([rung, "e24-resident"]) == 0
    with pytest.raises(SystemExit) as e:
        judge26.judge.main([rung, "e26-bogus"])
    assert e.value.code == 2
