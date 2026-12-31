"""Tests for results.py (SPEC §9, §11): RESULTS.md and the figures from the mini fixture (testdata/make_mini.py).

Run: python3 -m pytest experiments/e26-clock-cells/analysis/test_results.py -q
(E24's analysis has files of the same names: run the two suites in separate pytest invocations.)
"""
import json
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import results as R  # noqa: E402
import test_check_predictions as TC  # noqa: E402
from _e24 import holds  # noqa: E402

RUNS = TC.RUNS
E26 = TC.E26


@pytest.fixture(scope="module")
def meas():
    return R.measure(RUNS, base_khz=2400000)


def report(tmp_path, pred, meas):
    pp = tmp_path / "pred.json"
    pp.write_text(json.dumps(pred))
    out = tmp_path / "out"
    assert R.main([RUNS, str(out), "--predictions", str(pp), "--base-khz", "2400000"], meas=meas) == 0
    return (out / "RESULTS.md").read_text()


def sections(md):
    """{heading: body} for the "## " sections, in order."""
    out, cur = {}, None
    for line in md.splitlines():
        if line.startswith("## "):
            cur = line[3:].strip()
            out[cur] = []
        elif cur:
            out[cur].append(line)
    return {k: "\n".join(v) for k, v in out.items()}


def tables(md):
    """[(rows, the lines after the table up to the next table or heading)] for every markdown table."""
    lines, out, i = md.splitlines(), [], 0
    while i < len(lines):
        if lines[i].startswith("|"):
            j = i
            while j < len(lines) and lines[j].startswith("|"):
                j += 1
            k = j
            while k < len(lines) and not lines[k].startswith(("|", "#")):
                k += 1
            out.append((lines[i:j], "\n".join(lines[j:k])))
            i = k
        else:
            i += 1
    return out


def test_report_leads_with_sealed_table_and_labels_unsealed(tmp_path, meas):
    md = report(tmp_path, TC.filled(("m_sealed", "full_sealed")), meas)
    heads = [line[3:] for line in md.splitlines() if line.startswith("## ")]
    assert heads[0] == R.SEALED_TITLE and heads[1] == R.UNSEALED_TITLE
    s = sections(md)
    sealed, unsealed = s[R.SEALED_TITLE], s[R.UNSEALED_TITLE]
    for part in ("TA", "X1"):
        assert re.search(r"^\| %s \|" % part, sealed, re.M), part
    for part in ("H", "TC", "D", "Cp", "X2"):  # H's rungs wait for h_sealed (ruling R28)
        assert not re.search(r"^\| %s \|" % part, sealed, re.M), part
        assert re.search(r"^\| %s \| UNSEALED" % part, unsealed, re.M), part
    rows = [x for x in unsealed.splitlines() if x.startswith("| ") and not x.startswith("| part")]
    assert rows and all("UNSEALED" in x for x in rows)
    md = report(tmp_path, TC.filled(("m_sealed", "full_sealed", "h_sealed")), meas)
    assert re.search(r"^\| H \|", sections(md)[R.SEALED_TITLE], re.M)
    # with nothing sealed, the sealed table says so and every reading is labelled
    md = report(tmp_path, TC.template(), meas)
    s = sections(md)
    assert "No part is sealed" in s[R.SEALED_TITLE]
    assert "| TA | UNSEALED" in s[R.UNSEALED_TITLE]


def test_report_states_resident_is_level_1(tmp_path, meas):
    md = report(tmp_path, TC.filled(), meas)
    n = 0
    for rows, after in tables(md):
        if any("e24-resident" in r for r in rows[2:]):
            n += 1
            assert R.RESIDENT_NOTE in after, rows[0]
    assert n >= 5
    assert "lease level 1" in R.RESIDENT_NOTE and "killed after each command" in R.RESIDENT_NOTE
    assert md.count(R.RESIDENT_NOTE) >= n
    # every scorecard block (### UNIT) whose figures name e24-resident carries the sentence too (X1, X2 among them)
    blocks = re.split(r"^### ", sections(md)[R.SCORE_TITLE], flags=re.M)[1:]
    named = [b.split("\n", 1)[0] for b in blocks if "e24-resident" in b]
    assert {"X1", "X2", "M", "T1", "Cp"} <= set(named), named
    for b in blocks:
        if "e24-resident" in b:
            assert R.RESIDENT_NOTE in b, b.split("\n", 1)[0]


def test_every_n_max_carries_rule_clock_and_host(tmp_path, meas):
    md = report(tmp_path, TC.filled(), meas)
    s = sections(md)
    for title in (R.SEALED_TITLE, R.UNSEALED_TITLE):
        for line in s[title].splitlines():
            if line.startswith("| ") and not line.startswith("| part") and "N_max" not in line:
                if re.search(r"\| (TA|TC|H|D|Cp) \|", line):
                    assert "rule §4.1" in line and re.search(r"clock (shipped|pinned)", line) and "host" in line, line
    assert "clock pinned 2.7 GHz, SMT off" in s[R.SEALED_TITLE]  # X1's SMT-off rows
    # the scorecard's N_max figures: the hand-written tables and M's (first cell D, Cp, H or X1off)
    rows = [x for x in s[R.SCORE_TITLE].splitlines() if re.match(r"\| (D|Cp|H|X1off) \|", x)]
    assert len(rows) >= 10
    for line in rows:
        assert "rule §4.1" in line and re.search(r"clock (shipped|pinned)", line) and "host" in line, line
    for unit in ("X1", "X2"):
        block = re.split(r"^### ", s[R.SCORE_TITLE], flags=re.M)
        b = [x for x in block if x.startswith(unit + "\n")][0]
        assert "rule §4.1" in b and "host" in b, unit
    assert "capped host (mem=192G)" in s[R.SEALED_TITLE]  # D, Cp


def test_capacity_in_calls_and_cores(tmp_path, meas):
    cap = meas["ladders"]["D"]["e24-resident"]["capacity"]
    share = R.cpu_shares({"library": "/srv/e15/src/e15/commands/library.json", "library_sha256": METAL_SHA})
    # per seed: 4 traces x (5 long test calls of 2000 ms + 1 short read call of 500 ms) completed in a 100 s window
    calls_s = 24 / 100.0
    work = (20 * 2000 * share["test"] + 4 * 500 * share["read"]) / 1000.0 / 100.0
    assert share["test"] > 0 and share["read"] > 0
    assert cap["n_max_lo"]["n"] == 384 and cap["n_max_lo"]["calls_s"] == pytest.approx(calls_s)
    assert cap["n_max_lo"]["work_cores"] == pytest.approx(work)
    ns = meas["ladders"]["D"]["e24-resident"]["n_star"]["n"]
    assert 384 < ns < 448 and cap["n_star"]["n"] == pytest.approx(ns)
    assert cap["n_star"]["calls_s"] == pytest.approx(calls_s)  # the same per-seed counts at 384 and 448
    md = report(tmp_path, TC.filled(), meas)
    s = sections(md)[R.CAPACITY_TITLE]
    row = [x for x in s.splitlines() if x.startswith("| D | e24-resident |")]
    assert row and ("%.2f" % calls_s) in row[0] and ("%.3f" % work) in row[0], row
    assert "work-core-seconds per second" in s


METAL_SHA = "3c8251383a81239366d5e9c4781af747f4c67cb18b75dc93de4db7045cce7b5f"  # E15 results/metal/library.json
E15_COMMANDS_SHA = "7c2bdc4bfdda9cb8be8ae0865247fb52f802014dca002ad1d546066b2835ed41"  # commands/library.json


def test_capacity_reads_the_library_the_rig_replayed():
    """Final review Important 2: the rig replays E15's results/metal/library.json (E24 sync.sh stages it as
    commands/library.json), so the work-core-seconds use that file, checked against params.json's library_sha256."""
    assert R.LIB["e15"].endswith(os.path.join("e15-session-density", "results", "metal", "library.json"))
    assert TC.C.sha256(R.LIB["e15"]) == METAL_SHA
    lib = json.load(open(R.LIB["e15"]))
    run = sum(i.get("run_ms", 0) for i in lib["classes"]["test"])
    want = min(1.0, sum(i.get("cpu_ms", 0) for i in lib["classes"]["test"]) / run)
    got = R.cpu_shares({"library": "/srv/e15/src/e15/commands/library.json", "library_sha256": METAL_SHA})
    assert got["test"] == pytest.approx(want)
    pin = {"library": "/srv/e15/src/e24/library/library-pin2700.json", "library_sha256": TC.C.sha256(R.LIB["pin"])}
    assert R.cpu_shares(pin)
    for bad in ({"library": "/srv/e15/src/e15/commands/library.json", "library_sha256": E15_COMMANDS_SHA},
                {"library": "/srv/e15/src/e15/commands/library.json"},
                dict(pin, library_sha256=METAL_SHA)):
        with pytest.raises(ValueError, match="library_sha256"):
            R.cpu_shares(bad)


def test_cpu_split_section(tmp_path, meas):
    """Final review Important 5 (SPEC §9): CPU per completed call and per session-second from the cgroups, the guest
    share of the VM processes' CPU from threadcpu.jsonl (a ratio only, ruling R18), the sampler's own CPU, and the
    e26-host arm's command CPU from e15-host.slice."""
    r = meas["ladders"]["D"]["e24-resident"]["readings"][384]["cpu"]
    # mini: the worker slice at 384 / 100 = 3.84 cores; 24 completed calls per seed in the 100 s window
    assert r["cores"] == pytest.approx(3.84, rel=1e-6)
    assert r["per_call_s"] == pytest.approx(3.84 * 100 / 24, rel=1e-6)
    assert r["per_session_s"] == pytest.approx(0.01, rel=1e-6)
    assert r["guest_share"] == pytest.approx(0.75) and r["sampler_s"] == pytest.approx(0.75)
    assert r["cmd_cores"] is None
    h = meas["ladders"]["H"]["e26-host"]["readings"][256]["cpu"]
    # e26-host: the worker 256 / 1000 cores plus its commands' 256 / 200 (e15-host.slice, its counter restarted once)
    assert h["cmd_cores"] == pytest.approx(256 / 200.0, rel=1e-6)
    assert h["cores"] == pytest.approx(256 / 1000.0 + 256 / 200.0, rel=1e-6)
    assert h["cmd_per_call_s"] == pytest.approx(256 / 200.0 * 100 / 24, rel=1e-6)
    assert h["guest_share"] is None and h["sampler_s"] is None
    md = report(tmp_path, TC.filled(), meas)
    s = sections(md)[R.CPU_TITLE]
    row = [x for x in s.splitlines() if x.startswith("| D | e24-resident | 384 |")]
    assert row and "3.84" in row[0] and "%.2f" % (3.84 * 100 / 24) in row[0] and "0.0100" in row[0], row
    assert "75%" in row[0] and "0.75" in row[0], row
    hrow = [x for x in s.splitlines() if x.startswith("| H | e26-host | 256 |")]
    assert hrow and "%.2f" % (256 / 200.0 * 100 / 24) in hrow[0], hrow
    for want in ("e15-host.slice", "guest", "ratio", "sampler"):
        assert want in s, want
    # the counter reader: positive steps, a drop or a gap read as the counter restarting
    assert R.counter_s([{"t": 0, "k": 1e6}, {"t": 1, "k": 3e6}, {"t": 2, "k": 1e6}, {"t": 3, "k": None},
                        {"t": 4, "k": 2e6}], "k") == pytest.approx(2 + 1 + 2)
    assert R.counter_s([{"t": 0, "k": None}, {"t": 1}], "k") is None


def test_p95_ms_per_class_table(tmp_path, meas):
    r = meas["ladders"]["D"]["e24-resident"]["readings"][384]
    # test: 2000 x (slowdown - 1) per trace at 1.20 +- 0.01 x (-1, -1/3, 1/3, 1); read: 20 ms added
    vals = [2000 * (round(1.20 + 0.01 * o, 4) - 1) for o in (-1.0, -1.0 / 3, 1.0 / 3, 1.0) for _ in range(5)]
    assert r["class_p95_ms"]["test"] == pytest.approx(holds.percentile(vals, 95))
    assert r["class_p95_ms"]["read"] == pytest.approx(20.0)
    md = report(tmp_path, TC.filled(), meas)
    s = sections(md)[R.CLASS_TITLE]
    head = s.splitlines()[[i for i, x in enumerate(s.splitlines()) if x.startswith("|")][0]]
    assert "test" in head and "read" in head
    row = [x for x in s.splitlines() if x.startswith("| D | e24-resident | 384 |")]
    assert row and "%.0f" % holds.percentile(vals, 95) in row[0] and "| 20 |" in row[0], row


def test_anchor_rejudge_is_information(tmp_path, meas):
    a = meas["anchor"]
    assert a["baseline"].endswith(os.path.join("anchor", "e24-resident", "N1", "baseline.json"))
    ta = {r["n"]: r for r in a["rows"] if r["part"] == "TA"}
    assert ta[320]["own"] == "fail" and ta[320]["anchor"] == "hold"  # 1.32 x 2000 / 2300 = 1.15
    assert {r["part"] for r in a["rows"]} == {"TA", "D", "E24 A"}
    md = report(tmp_path, TC.filled(), meas)
    s = sections(md)
    info = [h for h in s if h.startswith(R.INFO_PREFIX)]
    assert R.ANCHOR_TITLE in info
    for h, body in s.items():
        if h != R.ANCHOR_TITLE:
            assert "anchor" not in body.lower() or h.startswith(R.INFO_PREFIX) or h == R.METHOD_TITLE, h
    heads = list(s)
    assert heads.index(R.ANCHOR_TITLE) > heads.index(R.SCORE_TITLE)


def test_unread_rung_gives_no_n_star(tmp_path):
    """Review 5106278081: a rung run but unread (a long call without trace) reaches cluster.n_star_interval, so N*
    is all None, not interpolated across the gap from the rungs either side."""
    import shutil
    runs = tmp_path / "runs"
    shutil.copytree(RUNS, runs)
    got = R.measure(str(runs), base_khz=2400000)["ladders"]["TA"]["e24-resident"]
    assert got["n_star"]["n"] is not None  # the fixture's N* crosses between 256 and 320
    for d in ("N192-ta-s7", "N192-ta-s8", "N192-ta-s9"):
        p = runs / "default" / "e24-resident" / d / "calls.jsonl"
        rows = [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
        p.write_text("".join(json.dumps({k: v for k, v in c.items() if k != "trace"}) + "\n" for c in rows))
    got = R.measure(str(runs), base_khz=2400000)["ladders"]["TA"]["e24-resident"]
    assert got["readings"][192]["reading"] == "unread"
    assert got["n_star"] == {"n": None, "lo": None, "hi": None, "censored": None}


def test_label_computed_when_no_failing_seed_carries_one(tmp_path):
    """Ruling R27: C′'s resident 1280 reads fail on the session-cluster reading, but its E24 verdict holds (no seed
    label): the label is E24's label.label on the rung's own seeds (MemAvailable 2 GiB: memory_host)."""
    import shutil
    runs = tmp_path / "runs"
    shutil.copytree(os.path.join(RUNS, "lowduty-pin2700", "e24-resident"), runs / "lowduty-pin2700" / "e24-resident")
    vp = runs / "lowduty-pin2700" / "e24-resident" / "N1280-cp" / "e24-verdict.json"
    v = json.loads(vp.read_text())
    v.update(holds=True, label=None)
    v["rule"]["rules"]["tail_slowdown"] = True
    vp.write_text(json.dumps(v))
    m = R.measure(str(runs))["ladders"]["Cp"]["e24-resident"]
    assert m["range"]["labelled"] == 1280 and m["readings"][1280]["e24"][0]["holds"] is True
    assert m["label"] == "memory_host" and m["readings"][1280]["label_source"] == "label.py"
    # no seed readable either: no label, which the scorers read as not tested (test_check_predictions)
    (runs / "lowduty-pin2700" / "e24-resident" / "N1280-cp" / "record.json").unlink()
    assert R.rung_label([str(runs / "lowduty-pin2700" / "e24-resident" / "N1280-cp")]) is None


def test_public_text_and_figures(tmp_path, meas):
    md = report(tmp_path, TC.filled(), meas)
    assert not re.search(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", md)  # no address
    if R._pyplot() is None:
        assert "figures skipped (matplotlib not installed)" in md


def test_figures_with_a_stub_pyplot(tmp_path, meas, monkeypatch):
    """The figure code path, without matplotlib: a stub records each savefig."""
    saved = []

    class Ax:
        def __getattr__(self, name):
            return lambda *a, **k: None

    class Fig:
        def tight_layout(self):
            pass

        def savefig(self, p, **k):
            saved.append(p)
            open(p, "w").close()

    class Plt:
        def subplots(self, n, m, **k):
            return Fig(), [Ax() for _ in range(n)]

        def close(self, fig):
            pass

    monkeypatch.setattr(R, "_pyplot", lambda: Plt())
    md = report(tmp_path, TC.filled(), meas)
    names = sorted(os.path.basename(p) for p in saved)
    assert names == ["fig-%s.png" % k for k in sorted(R.FIG_PARTS)]
    for k in R.FIG_PARTS:
        assert "](fig-%s.png)" % k in md
    assert R.RESIDENT_NOTE in sections(md)[R.FIG_TITLE]
