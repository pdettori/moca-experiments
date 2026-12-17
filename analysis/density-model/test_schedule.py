"""Tests for schedule/ (the Go replica of the driver's draw, send rule and plan). Skipped without a Go toolchain."""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import inputs  # noqa: E402

DRIVER = os.path.join(inputs.REPO, "experiments", "e15-session-density", "driver", "corpus.go")
SCHED = os.path.join(HERE, "schedule")

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="no Go toolchain")


def block(src, start, end):
    i = src.index(start)
    return src[i:src.index(end, i)]


def norm(s):
    s = re.sub(r"//[^\n]*", "", s)
    return re.sub(r"\s+", " ", s).strip()


def test_sampler_is_the_drivers_verbatim():
    drv = open(DRIVER).read()
    mine = open(os.path.join(SCHED, "main.go")).read()
    for start, end in (("type Sampler struct", "\n}\n"), ("func NewSampler(", "\n}\n"),
                       ("func (s *Sampler) shuffle()", "\n}\n"), ("func (s *Sampler) Next(", "\n}\n")):
        assert norm(block(drv, start, end)) == norm(block(mine, start, end)), start


def test_call_seed_and_fill_match_the_driver_up_to_the_step_payload():
    drv = open(DRIVER).read()
    mine = open(os.path.join(SCHED, "plan.go")).read()
    assert norm(block(drv, "func callSeed(", "\n}\n")) == norm(block(mine, "func callSeed(", "\n}\n"))
    d = norm(block(drv, "func fill(", "\n}\n"))
    m = norm(block(mine, "func fill(", "\n}\n"))
    d = d.replace("step{Planned{Cmd: short.Cmd, Exit: short.Exit}, short.Ms()}", "step{short.Ms(), short.cpu()}")
    d = d.replace("step{Planned{Cmd: v.Cmd, Exit: v.Exit}, v.Ms()}", "step{v.Ms(), v.cpu()}")
    d = d.replace("break // zero-length invocation would never make progress", "break")
    assert d == m


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    out = tmp_path_factory.mktemp("bin") / "schedule"
    env = dict(os.environ, GOFLAGS="-mod=mod", GOTOOLCHAIN="local")
    subprocess.run(["go", "build", "-o", str(out), "."], cwd=SCHED, check=True, env=env)
    return str(out)


def write_corpus(path, sessions):
    with open(path, "w") as f:
        for s in sessions:
            f.write(json.dumps(s) + "\n")


def sess(sid, user, calls):
    return {"session": sid, "user": user, "provider": "p",
            "calls": [{"i": i, "class": "interpreter", "dur_ms": d, "work_ms": d, "offset_ms": o, "chain": False}
                      for i, (d, o) in enumerate(calls)]}


def test_send_rule_first_call_at_once_then_max_of_offset_and_end(binary, tmp_path):
    c = tmp_path / "c.jsonl"
    # one session, start index forced to 0 by having exactly 3 calls (Intn(1) == 0)
    write_corpus(c, [sess("s", "u", [(100, 0), (5000, 1000), (10, 2000)])])
    out = subprocess.run([binary, "-corpus", str(c), "-n", "1", "-seed", "1", "-warmup", "0", "-window", "60"],
                         capture_output=True, text=True, check=True).stdout.splitlines()
    rows = [json.loads(x) for x in out]
    first = [r for r in rows if r["seq"] == 0]
    assert [r["send_ms"] for r in first] == [0, 1000, 6000]  # call 2: max(1000 + 2000, 1000 + 5000)


def test_user_cap_keeps_one_user_below_its_share(binary, tmp_path):
    c = tmp_path / "c.jsonl"
    ss = [sess(f"a{i}", "big", [(1000, 0)] * 3) for i in range(10)] + \
         [sess(f"b{i}", f"u{i}", [(1000, 0)] * 3) for i in range(10)]
    write_corpus(c, ss)
    out = subprocess.run([binary, "-corpus", str(c), "-n", "10", "-seed", "3", "-warmup", "0", "-window", "0.5",
                          "-spread", "0"], capture_output=True, text=True, check=True).stdout.splitlines()
    first = {json.loads(x)["slot"]: json.loads(x)["trace"] for x in out}
    assert sum(1 for t in first.values() if t.startswith("a")) <= 1  # floor(0.15 * 10) = 1


def test_plan_fills_greedily_below_the_work(binary, tmp_path):
    c = tmp_path / "c.jsonl"
    write_corpus(c, [sess("s", "u", [(1000, 0), (30, 0), (175, 0)])])
    lib = tmp_path / "lib.json"
    lib.write_text(json.dumps({"version": 1, "standin": {"interpreter_class": "interpreter", "infra_sleep_frac": 0.5},
                               "classes": {"interpreter": [
                                   {"id": "a", "nominal_ms": 0, "run_ms": 300, "cpu_ms": 290},
                                   {"id": "b", "nominal_ms": 0, "run_ms": 100, "cpu_ms": 90}]}}))
    out = subprocess.run([binary, "-plan", "-corpus", str(c), "-library", str(lib), "-seed", "1"],
                         capture_output=True, text=True, check=True).stdout.splitlines()
    got = {json.loads(x)["i"]: (json.loads(x)["run_ms"], json.loads(x)["cpu_ms"]) for x in out}
    assert got[0] == (1000, 960)  # 300 x 3 + 100: remainder 0
    assert got[1] == (100, 90)  # nothing fits under 30 ms: the shortest runs once
    assert got[2] == (100, 90)  # 100 fits, then 75 >= 50 but nothing fits: stop
