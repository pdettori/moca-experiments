"""Tests for results.py (SPEC §10, §11) on testdata/results-mini (testdata/make_results_mini.py writes it)."""
import importlib.util
import json
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import results as R  # noqa: E402
import results_tables as T  # noqa: E402

MINI = os.path.join(HERE, "testdata", "results-mini")
RUNS = os.path.join(MINI, "runs")
SBX_REAL = os.path.join(HERE, "testdata", "sbx-real", "N192-head")  # testdata/make_sbx_real.py writes it
HAVE_MPL = importlib.util.find_spec("matplotlib") is not None


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    out = tmp_path_factory.mktemp("out")
    R.main([RUNS, str(out), "--predictions", os.path.join(MINI, "predictions.json")])
    with open(out / "RESULTS.md") as f:
        return out, f.read()


def section(md, title):
    """The text of the '## title' section."""
    m = re.search(r"^## %s\n(.*?)(?=^## |\Z)" % re.escape(title), md, re.S | re.M)
    assert m, "no section %r" % title
    return m.group(1)


def row(table, *starts):
    """The first markdown table row whose leading cells are starts."""
    for line in table.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells[:len(starts)] == list(starts):
            return cells
    raise AssertionError("no row %r in\n%s" % (starts, table))


def test_chain_dir_defaults_beside_runs():
    assert R.default_chain(RUNS) == os.path.join(MINI, "chain")


def test_rig_paths_map_into_runs_dir():
    assert T.local_dir(RUNS, "/srv/e15/runs/default/e24-sbx/N128") == os.path.join(RUNS, "default", "e24-sbx", "N128")


def test_headline_marks_censored(report):
    _, md = report
    assert md.startswith("# E24")
    head = section(md, "Headline")
    r = row(head, "A", "e24-lease")
    assert r[2] == "≥ 1024" and "ladder top" in r[3]
    assert row(head, "C", "e24-sbx")[2] == "≥ 3072"
    r = row(head, "A", "e24-resident")
    assert r[2] == "192" and r[3] == "cpu" and r[4] == "256"  # N_max, what ran out, at the first failure N
    assert r[5] == "30.0" and r[6] == "0.85" and r[7] == "0.95" and r[8] == "340.0"  # CPU %, occ lo/hi, GiB
    assert row(head, "C", "e24-resident")[3] == "memory_host"
    assert md.index("## Headline") < md.index("## Rungs")


def test_score_out_of_range_steps():
    lad = R.LADDERS["A"]
    assert R.score_range([448, 512], 512, lad) == {"in": True, "steps": 0}
    assert R.score_range([448, 512], 640, lad) == {"in": False, "steps": 2}
    assert R.score_range([448, 512], 320, lad) == {"in": False, "steps": -2}
    assert R.score_range([896, 1024], 1024, lad) == {"in": True, "steps": 0}
    assert R.score_range([768, 896], 1024, lad) == {"in": False, "steps": 1}  # >= 1024: at least one up
    assert R.score_range([128, 192], None, lad) == {"in": False, "steps": -1}  # below the ladder
    assert R.fmt_score({"in": False, "steps": 1}, censored=True) == "out, +1 (at least)"
    assert R.fmt_score({"in": False, "steps": -2}, censored=False) == "out, -2"
    assert R.fmt_score({"in": True, "steps": 0}, censored=False) == "in"


def test_rung_table_has_guard_and_duty_columns(report):
    _, md = report
    rungs = section(md, "Rungs")
    for col in ("E15 cond. 4", "distinct-trace share", "replayed duty (median)", "lease ends",
                "budget evictions", "VM MiB per session", "standby MiB", "p95 tail slowdown", "VM mapping"):
        assert col in rungs, col
    hdr = [c.strip() for c in rungs.split("| cell |", 1)[1].splitlines()[0].strip("|").split("|")]
    hdr = ["cell"] + hdr
    r = row(rungs, "C", "e24-lease", "1280", "1")
    get = dict(zip(hdr, r))
    assert get["budget evictions"] == "7" and get["lease ends"] == "reset=160"
    assert get["distinct-trace share"] == "0.33" and get["replayed duty (median)"] == "0.0150"
    assert get["E15 cond. 4"] == "427 / 379 ms, fail"
    assert get["holds"] == "no (cpu)" and get["p95 tail slowdown"] == "1.27"
    # 2 session VMs of 150 MiB over N = 1280, the standby separately
    assert get["VM MiB per session"] == "0.23" and get["standby MiB"] == "40.0"
    assert get["VM mapping"] == "ok"
    sbx = dict(zip(hdr, row(rungs, "A", "e24-sbx", "128", "1")))
    assert sbx["lease ends"] == "-"
    # e24-sbx (SPEC §11, F3): summed VM memory (2 x 150 + 40 MiB) over N = 128, the mean live and in-Exec counts
    # beside it, no standby figure and no mapping
    assert sbx["VM MiB per session"] == "2.66 summed, median (means: 3.0 live, 2.0 in Exec)"
    assert sbx["standby MiB"] == T.NO_STANDBY == "none: e24-sbx's VMs cannot be identified (SPEC §11)"
    assert sbx["VM mapping"] == "not used (summed)"


def test_memory_per_session_separates_standbys():
    m = T.memory_per_session(os.path.join(RUNS, "default", "e24-resident", "N2-mem"), 2)
    assert m["session_mib_per_session"] == pytest.approx(100.0)
    assert m["standby_mib"] == pytest.approx(50.0)
    assert m["mapping"]["reasons"] == [] and T.mapping_note(m["mapping"]) == "ok"


def test_same_second_restores_logged_swapped_are_reordered():
    # vm-3's restore line precedes vm-2's in the same second, but the allocator gave vm-2 the freed pool-0
    d = os.path.join(RUNS, "lowduty", "e24-lease", "N1-swap")
    m = T.memory_per_session(d, 1)
    mp = m["mapping"]
    assert mp["replay"] == T.REPLAY_E17
    assert mp["reasons"] == [] and len(mp["same_second_reorders"]) == 1
    assert {v["id"]: v["name"] for v in T.identity(d)["vms"]}["vm-2"] == "pool-0"
    assert m["session_mib_per_session"] == pytest.approx(100.0)  # vm-3, the one Exec's VM, on pool-1
    assert m["standby_mib"] == pytest.approx(50.0)
    assert T.mapping_note(mp) == "ok, 1 same-second reorder(s)"


def test_identity_replay_by_arm(tmp_path):
    """F3: an e24-sbx VM is per-Exec, never a lease, so its cgroup always goes back on the free list: E16's vm_age
    replay. The lease-mode arms (e24-resident, e24-lease) keep E17's, which retires lease cgroups."""
    import shutil
    sbx = os.path.join(RUNS, "lowduty", "e24-sbx", "N1-swap")
    assert T.arm_of(sbx) == "e24-sbx" and T.identity(sbx)["replay"] == T.REPLAY_E16
    for arm, rung in (("e24-resident", "N2-mem"), ("e24-lease", "N896")):
        d = os.path.join(RUNS, "default", arm, rung)
        assert T.arm_of(d) == arm and T.identity(d)["replay"] == T.REPLAY_E17
    assert T.identity(sbx, "e24-lease")["replay"] == T.REPLAY_E17  # the caller's arm wins
    d = tmp_path / "lowduty" / "e24-sbx" / "N1-swap"  # no arm in params.json: the <point>/<arm>/<rung> arm dir
    shutil.copytree(sbx, d)
    (d / "params.json").write_text(json.dumps({"n": 1, "warmup_s": 100, "window_s": 25}))
    assert T.arm_of(str(d)) == "e24-sbx" and T.identity(str(d))["replay"] == T.REPLAY_E16


def test_sbx_same_second_swap_is_not_reordered():
    """E16's replay has no same-second reorder (E17B-R53 is E17's): on e24-sbx the swapped fixture's two samples of
    pool-0 after vm-3's destroy stay unattributed, so the mapping is not valid. Memory per session needs none: the
    window's summed VM memory."""
    d = os.path.join(RUNS, "lowduty", "e24-sbx", "N1-swap")
    mp = T.slim(T.identity(d))
    assert mp["replay"] == T.REPLAY_E16 and mp["same_second_reorders"] == []
    assert (mp["attributed_samples"], mp["unattributed_samples"]) == (4, 2)
    assert mp["reasons"] == ["2 of 6 sample(s) of cgroups holding no live VM per E16's LIFO replay"]
    m = T.memory_per_session(d, 1)
    assert m["basis"] == T.SUMMED and m["session_mib_per_session"] == pytest.approx(150.0)
    assert m["standby_mib"] is None and m["mapping"] is None
    assert T.mapping_note(mp) == ("INVALID (1 reason(s), E16 replay): 2 of 6 sample(s) of cgroups holding no live VM "
                                  "per E16's LIFO replay")
    v = T.vm_age_rung(d, RUNS)  # VM age needs the identity e24-sbx lacks: not applicable (SPEC §11)
    assert v == {"rung": "lowduty/e24-sbx/N1-swap", "arm": "e24-sbx", "not_applicable": True, "reason": T.NO_AGE}


def _sbx_real_head(tmp_path, cut_s):
    """SBX_REAL's lines and samples up to cut_s after the rung's start, in a rung dir under tmp_path."""
    import calendar
    import gzip
    import shutil
    import time
    d = tmp_path / "default" / "e24-sbx" / "N192"
    d.mkdir(parents=True)
    shutil.copy(os.path.join(SBX_REAL, "params.json"), d)
    t0 = json.load(open(d / "params.json"))["rung_start_ts"]
    with gzip.open(os.path.join(SBX_REAL, "worker.log.gz"), "rt") as f:
        (d / "worker.log").write_text("".join(
            x for x in f if calendar.timegm(time.strptime(x[:19], "%Y-%m-%dT%H:%M:%S")) - t0 <= cut_s))
    with gzip.open(os.path.join(SBX_REAL, "samples.jsonl.gz"), "rt") as f:
        (d / "samples.jsonl").write_text("".join(x for x in f if json.loads(x)["ts"] - t0 <= cut_s))
    return str(d)


def test_sbx_real_head_is_valid_with_e16(tmp_path):
    """Cell A's real e24-sbx N = 192 rung, its first 58 s: per-Exec VMs recycle pool-N cgroups (1424 restores on 406
    names), and E16's LIFO replay explains every sample."""
    d = _sbx_real_head(tmp_path, 58)
    m = T.identity(d)
    assert m["replay"] == T.REPLAY_E16 and len(m["vms"]) == 1424 and len({v["name"] for v in m["vms"]}) == 406
    assert m["reasons"] == [] and (m["attributed_samples"], m["unattributed_samples"]) == (11294, 0)
    assert T.mapping_note(T.slim(m)) == "ok, E16 replay"


def test_sbx_real_replay_diverges(tmp_path):
    """The same rung to +65 s: from +59 s E16's replay of the real log leaves samples unattributed (on the whole rung,
    half of them: F3's report), so no VM identity for e24-sbx and no session / standby split (SPEC §11)."""
    mp = T.slim(T.identity(SBX_REAL))
    assert mp["replay"] == T.REPLAY_E16 and (mp["attributed_samples"], mp["unattributed_samples"]) == (13836, 6)
    assert T.mapping_note(mp).startswith("INVALID (1 reason(s), E16 replay): 6 of 13842 sample(s)")
    assert T.slim(T.identity(_sbx_real_head(tmp_path, 58)))["reasons"] == []


def test_sbx_memory_is_summed_without_identity(tmp_path):
    """SPEC §11 for e24-sbx (F3): the window median of the summed vm_mem ÷ N, the mean live VM count (vm_mem's
    cgroups) and in-Exec count (the worker's /stats inFlight), all from samples.jsonl, no replay; no standby figure.
    The real rung's 35 window samples (20-55 s): 10.28 MiB per session, 253.5 live VMs, 21.8 in an Exec."""
    m = T.memory_per_session(SBX_REAL, 192)
    assert m["basis"] == T.SUMMED and m["mapping"] is None
    assert (m["window_samples"], m["in_exec_samples"]) == (35, 35)
    assert m["session_mib_per_session"] == pytest.approx(10.2778, abs=1e-4)
    assert m["live_vms_mean"] == pytest.approx(253.514, abs=1e-3) and m["in_exec_mean"] == pytest.approx(21.8)
    assert m["standby_mib"] is None and m["standby_why"] == T.NO_STANDBY
    # it never reads worker.log: the replay's INVALID does not empty it, and no log is needed at all
    d = tmp_path / "default" / "e24-sbx" / "N4"
    d.mkdir(parents=True)
    (d / "params.json").write_text(json.dumps({"n": 4, "arm": "e24-sbx", "warmup_s": 10, "window_s": 20}))
    rows = [{"t": 5.0, "vm_mem": {"pool-0": 900 << 20}, "worker": {"inFlight": 9}},  # warm-up: not counted
            {"t": 10.0, "vm_mem": {"pool-0": 8 << 20, "pool-1": 4 << 20}, "worker": {"inFlight": 1}},
            {"t": 20.0, "vm_mem": {"pool-0": 8 << 20}},  # no /stats answer: live and memory counted, inFlight not
            {"t": 25.0, "worker": {"inFlight": 7}},  # no vm_mem: left out, never read as 0
            {"t": 30.0, "vm_mem": {}, "worker": {"inFlight": 0}}]  # no live VM: 0 MiB, really
    (d / "samples.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    m = T.memory_per_session(str(d), 4)
    assert m["window_samples"] == 3 and m["in_exec_samples"] == 2
    assert m["session_mib_per_session"] == pytest.approx(8 / 4) and m["live_vms_mean"] == pytest.approx(1.0)
    assert m["in_exec_mean"] == pytest.approx(0.5)
    rows = [dict(r, worker={}) for r in rows]
    (d / "samples.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert T.memory_per_session(str(d), 4)["in_exec_mean"] is None


def test_sbx_paths_run_no_replay(tmp_path, monkeypatch):
    """e24-sbx's memory per session and VM age run no VM identity replay at all (SPEC §11): every replay entry point
    raises here. The rung has a worker.log a replay could read and no arm in params.json: the <point>/<arm>/<rung>
    dir names it, in memory_per_session and vm_age_rung alike."""
    def boom(*a, **k):
        raise AssertionError("a VM identity replay ran for e24-sbx")
    for mod, names in ((T, ("identity", "_identity_e16", "_identity_e17", "first_use")),
                       (T.vm_age, ("read_events", "vm_table", "vms_of")),
                       (T.vm_age_lease, ("mapping", "attribute", "read_log", "vm_table_lease"))):
        for name in names:
            monkeypatch.setattr(mod, name, boom)
    d = tmp_path / "default" / "e24-sbx" / "N4"
    d.mkdir(parents=True)
    params = {"n": 4, "warmup_s": 10, "window_s": 20}
    (d / "params.json").write_text(json.dumps(params))
    (d / "worker.log").write_text(
        "2026-12-21T01:49:21Z vmpool: restore phases id=vm-1 \n2026-12-21T01:49:22Z vmpool: destroy phases id=vm-1 \n")
    rows = [{"t": 10.0, "vm_mem": {"pool-0": 8 << 20}, "worker": {"inFlight": 1}},
            {"t": 20.0, "vm_mem": {"pool-0": 8 << 20, "pool-1": 4 << 20}, "worker": {"inFlight": 0}}]
    (d / "samples.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    for p in (None, params):
        m = T.memory_per_session(str(d), 4, p)
        assert m["basis"] == T.SUMMED and m["session_mib_per_session"] == pytest.approx(10 / 4)
    assert R.mem_cells(m) == ("2.50 summed, median (means: 1.5 live, 0.5 in Exec)", T.NO_STANDBY, "not used (summed)")
    assert T.vm_age_rung(str(d), str(tmp_path))["reason"] == T.NO_AGE
    # an empty window: "-" alone, not "- summed (- live, ...)"
    (d / "params.json").write_text(json.dumps(dict(params, warmup_s=100)))
    m = T.memory_per_session(str(d), 4)
    assert m["window_samples"] == 0 and R.mem_cells(m) == ("-", T.NO_STANDBY, "not used (summed)")


def test_invalid_mapping_leaves_memory_empty_and_says_why(tmp_path):
    import shutil
    d = tmp_path / "N1-bad"
    shutil.copytree(os.path.join(RUNS, "lowduty", "e24-lease", "N1-swap"), d)
    with open(d / "samples.jsonl", "a") as fh:  # a cgroup no replay can explain
        fh.write(json.dumps({"t": 110.0, "ts": 1_800_000_110.0, "vm_mem": {"pool-9": 1 << 20}}) + "\n")
    m = T.memory_per_session(str(d), 1)
    assert m["session_mib_per_session"] is None and m["standby_mib"] is None
    assert T.mapping_note(m["mapping"]).startswith("INVALID (")
    v = T.vm_age_rung(str(d), str(tmp_path))
    assert v["mapping_valid"] is False and v["bins_min"] == [] and v["mapping_reasons"]


def test_no_use_lines_is_not_read_as_all_standby(tmp_path):
    import shutil
    d = tmp_path / "N1-nouse"
    shutil.copytree(os.path.join(RUNS, "lowduty", "e24-lease", "N1-swap"), d)
    log = (d / "worker.log").read_text()
    (d / "worker.log").write_text("".join(l for l in log.splitlines(True) if "exec req=" not in l))
    m = T.memory_per_session(str(d), 1)
    assert m["session_mib_per_session"] is None
    assert any("every VM would read as a standby" in r for r in m["mapping"]["reasons"])


def _keys(x):
    """Every dict key anywhere in x."""
    if isinstance(x, dict):
        return set(x) | {k for v in x.values() for k in _keys(v)}
    if isinstance(x, list):
        return {k for v in x for k in _keys(v)}
    return set()


def test_rung_row_keeps_no_samples():
    """A row keeps the mapping's reasons and reorders only, never identity()'s samples or per-VM series (GBs on a
    real cell C rung)."""
    big = {"samples", "obs", "obs_all", "events", "times", "sample_ts", "wl_events", "seen", "born"}
    seed = {"seed": 1, "holds": True, "label": None, "dir": "/srv/e15/runs/lowduty/e24-lease/N1-swap"}
    r = T.rung_row(RUNS, 1, seed)
    mp = r["mem"]["mapping"]
    assert set(mp) == {"error", "no_samples", "replay", "reasons", "same_second_reorders"}
    assert len(mp["same_second_reorders"]) == 1 and T.mapping_note(mp) == "ok, 1 same-second reorder(s)"
    assert not _keys(r) & big
    assert r["mem"]["session_mib_per_session"] == pytest.approx(100.0)
    # e24-sbx's row: summed memory, no mapping, still no samples
    r = T.rung_row(RUNS, 1, dict(seed, dir="/srv/e15/runs/lowduty/e24-sbx/N1-swap"))
    assert r["mem"]["basis"] == T.SUMMED and r["mem"]["mapping"] is None
    assert not _keys(r) & big


def test_rung_without_samples_does_not_abort_the_report(tmp_path):
    """A rung with worker.log but no samples.jsonl: E16's vm_age raises SystemExit. The report is still written, the
    rung reported as "no samples"."""
    import shutil
    runs = tmp_path / "runs"
    shutil.copytree(RUNS, runs)
    shutil.copytree(os.path.join(MINI, "chain"), tmp_path / "chain")
    gone = runs / "lowduty" / "e24-resident" / "N768"
    os.remove(gone / "samples.jsonl")
    assert (gone / "worker.log").exists()
    v = T.vm_age_rung(str(gone), str(runs))
    assert v["no_samples"] is True and "no samples" in v["error"]
    m = T.identity(str(gone))
    assert m["no_samples"] is True and T.mapping_note(T.slim(m)).startswith("no mapping: no samples")
    out = tmp_path / "out"
    assert R.main([str(runs), str(out), "--predictions", os.path.join(MINI, "predictions.json")]) == 0
    md = open(out / "RESULTS.md").read()
    s = section(md, "Cell C: VM memory against age")
    assert row(s, "vm-age-C-e24-resident-N768-s1")[4] == "no samples"
    assert row(s, "vm-age-C-e24-resident-N512-s1")[4] == "ok"  # the other rungs still reported
    assert not os.path.exists(out / "vm-age" / "vm-age-C-e24-resident-N768-s1.json")
    rungs = section(md, "Rungs")
    assert row(rungs, "C", "e24-resident", "768", "1")  # the rung's row is still in the table


def test_two_prediction_sets_scored_separately(report):
    _, md = report
    hand = section(md, "Predictions, hand-written (SPEC §10.1)")
    model = section(md, "Predictions, resource model (SPEC §10.2)")
    # the same cell x arm, in one set and out of the other
    assert row(hand, "A", "e24-resident")[4] == "out, -1"
    assert row(model, "A", "e24-resident")[4] == "in"
    assert row(hand, "C", "e24-sbx")[4] == "out, +1 (at least)"  # 2560 -> 3072
    assert row(model, "C", "e24-sbx")[4] == "in"
    assert row(model, "A", "e24-sbx")[4] == "out, -5"
    assert row(hand, "C", "e24-resident")[6] == "in"  # label memory_host
    assert row(hand, "A", "e24-lease")[6].startswith("not tested")  # censored: no failure to label
    assert "B" not in [l.split("|")[1].strip() for l in model.splitlines() if l.startswith("| ")]
    assert "crossover" in model and "0.0369" in model and "consistent" in model
    assert "crossover" not in hand


def test_claims_and_frequency_scored(report):
    _, md = report
    hand = section(md, "Predictions, hand-written (SPEC §10.1)")
    for key in ("c_resident_memory", "c_others_plus2", "b_within_one_of_a", "a_resident_lease_cpu"):
        assert row(hand, key)[2] == "holds", key
    assert row(hand, "freq N = 160")[3] == "in" and row(hand, "freq N = 256")[3] == "out"
    assert row(hand, "freq N = 160")[2] == "1.005"


def test_freq_reads_the_rung_dirs_baseline_copy(tmp_path):
    """The §9 rows on a pulled tree: params.json's baseline_path is the rig's absolute live path, absent here (and on
    the rig overwritten by cal-capped); rung.sh's copy in the rung dir is the baseline the rung was judged on."""
    import shutil
    d = tmp_path / "N160-noturbo"
    shutil.copytree(os.path.join(RUNS, "default", "e24-resident", "N160-noturbo"), d)
    params = json.load(open(d / "params.json"))
    assert os.path.isabs(params["baseline_path"]) and not os.path.exists(params["baseline_path"])
    fs = T.freq_slowdown(str(d))
    assert fs == {"median": pytest.approx(1.005), "calls": 3}
    os.remove(d / "baseline.json")  # a rung without the copy falls back to baseline_path: missing, so not scored
    assert T.freq_slowdown(str(d)) is None
    rel = tmp_path / "rel"
    shutil.copytree(os.path.join(RUNS, "default", "e24-resident", "N160-noturbo"), rel)
    shutil.move(str(rel / "baseline.json"), str(tmp_path / "live.json"))
    params["baseline_path"] = str(tmp_path / "live.json")
    (rel / "params.json").write_text(json.dumps(params))
    assert T.freq_slowdown(str(rel))["median"] == pytest.approx(1.005)  # the fallback, where it exists


def test_freq_info_beside_the_sealed_rows(report):
    """User ruling 2026-12-25: under the sealed §9 rows (unchanged), each rung's median ÷ the turbo-off N = 1 median,
    the N = 1 calls being the class probes the rung's baseline was built from, renamed .prev-20261225T093420Z by a
    later calibration (testdata: an older and a newer rename and a live dir under the same name do not match)."""
    _, md = report
    hand = section(md, "Predictions, hand-written (SPEC §10.1)")
    assert row(hand, "freq N = 160")[1:] == ["≤ 1.01", "1.005", "in"]
    assert row(hand, "freq N = 256")[1:] == ["≤ 1.03", "1.050", "out"]
    assert R.FREQ_INFO in hand and "information, not a score" in R.FREQ_INFO.lower()
    assert row(hand, "freq N = 160 ÷ N = 1")[1:] == ["1.005", "1.500", "2", "0.670", "2388"]
    assert row(hand, "freq N = 256 ÷ N = 1")[1:] == ["1.050", "1.500", "2", "0.700", "2388"]
    # two window rows per rung (0.99, 1.0) of four: 0.995 x 2400000 kHz
    assert ("Turbo-off busy clock: 2388 MHz, the mean aperf/mperf (0.9950) of the noturbo rungs' 4 window perf rows "
            "× base_frequency 2400000 kHz (the chain's A′ clock checks).") in hand
    assert ("N = 160's and N = 256's N = 1 probes: default/e24-resident/N1-probe-build.prev-20261225T093420Z, "
            "default/e24-resident/N1-probe-test.prev-20261225T093420Z.") in hand


def test_n1_probes_found_by_the_baseline_not_by_name(tmp_path):
    """The probe a baseline lists is the candidate whose calls give the baseline's counts and class median: never the
    live name or the newest rename; none when no candidate or more than one matches, and then no N = 1 median."""
    import shutil
    runs = tmp_path / "runs"
    shutil.copytree(RUNS, runs)
    shutil.copytree(os.path.join(MINI, "chain"), tmp_path / "chain")
    rung = str(runs / "default" / "e24-resident" / "N160-noturbo")
    n1 = T.n1_freq_slowdown(rung, str(runs))
    assert n1["median"] == pytest.approx(1.5) and n1["calls"] == 2
    assert [os.path.basename(p) for p in n1["probes"]] == ["N1-probe-build.prev-20261225T093420Z",
                                                          "N1-probe-test.prev-20261225T093420Z"]
    arm = runs / "default" / "e24-resident"
    shutil.copytree(arm / "N1-probe-build.prev-20261225T093420Z", arm / "N1-probe-build.ap-stopped-20261222T225100Z")
    n1 = T.n1_freq_slowdown(rung, str(runs))
    assert n1["median"] is None and n1["why"].startswith("2 directories match the baseline's N1-probe-build")
    for n in os.listdir(arm):
        if n.startswith("N1-probe-build.") and n != "N1-probe-build.prev-20261220T172204Z":
            shutil.rmtree(arm / n)
    n1 = T.n1_freq_slowdown(rung, str(runs))
    assert n1 == {"median": None, "why": "no directory under N1-probe-build matches the baseline's N1-probe-build"}
    out = tmp_path / "out"
    assert R.main([str(runs), str(out), "--predictions", os.path.join(MINI, "predictions.json"), "--jobs", "1"]) == 0
    hand = section(open(out / "RESULTS.md").read(), "Predictions, hand-written (SPEC §10.1)")
    r = row(hand, "freq N = 160 ÷ N = 1")
    assert r[2].startswith("- (no directory under N1-probe-build") and r[3:5] == ["-", "-"]
    assert row(hand, "freq N = 160")[1:] == ["≤ 1.01", "1.005", "in"]  # the sealed score does not depend on it


def test_freq_clock_needs_a_base_frequency(tmp_path):
    import shutil
    shutil.copytree(os.path.join(MINI, "chain"), tmp_path / "chain")
    assert R.base_khz(str(tmp_path / "chain")) == (2400000, "the chain's A′ clock checks")
    shutil.rmtree(tmp_path / "chain" / "Ap-e24-resident")
    out = tmp_path / "out"
    R.main([RUNS, str(out), "--chain", str(tmp_path / "chain"), "--predictions",
            os.path.join(MINI, "predictions.json"), "--jobs", "1"])
    hand = section(open(out / "RESULTS.md").read(), "Predictions, hand-written (SPEC §10.1)")
    assert row(hand, "freq N = 160 ÷ N = 1")[5] == "-"
    assert "Turbo-off busy clock: - (no A′ clock check in the chain)." in hand
    R.main([RUNS, str(out), "--chain", str(tmp_path / "chain"), "--predictions",
            os.path.join(MINI, "predictions.json"), "--jobs", "1", "--base-khz", "2000000"])
    hand = section(open(out / "RESULTS.md").read(), "Predictions, hand-written (SPEC §10.1)")
    assert row(hand, "freq N = 160 ÷ N = 1")[5] == "1990" and "base_frequency 2000000 kHz (--base-khz)" in hand


def _tree(d):
    """{relative path: bytes} of every file under d."""
    out = {}
    for root, _, files in os.walk(d):
        for name in files:
            p = os.path.join(root, name)
            out[os.path.relpath(p, d)] = open(p, "rb").read()
    return out


def test_parallel_report_is_the_serial_one(tmp_path):
    """--jobs N runs the per-rung readings in worker processes; RESULTS.md and vm-age/ are the serial run's byte for
    byte."""
    trees = {}
    for jobs in ("1", "4"):
        out = tmp_path / ("j" + jobs)
        assert R.main([RUNS, str(out), "--predictions", os.path.join(MINI, "predictions.json"), "--jobs", jobs]) == 0
        trees[jobs] = {k: v for k, v in _tree(out).items() if not k.endswith(".png")}
    assert "RESULTS.md" in trees["1"] and any(k.startswith("vm-age" + os.sep) for k in trees["1"])
    assert trees["4"] == trees["1"]


def test_rung_work_shares_identity_without_leaking_reasons(tmp_path):
    """Cell C's rung_work reads identity() once for its row and its VM age: the same as each reading it alone,
    including when memory_per_session adds a reason of its own (no lease start or exec line), which stays out of the
    VM age's mapping."""
    import shutil
    runs = tmp_path / "runs"
    d = runs / "lowduty" / "e24-lease" / "N1-nouse"
    shutil.copytree(os.path.join(RUNS, "lowduty", "e24-lease", "N1-swap"), d)
    log = (d / "worker.log").read_text()
    (d / "worker.log").write_text("".join(l for l in log.splitlines(True) if "exec req=" not in l))
    for name in ("N1-swap", "N1-nouse"):
        seed = {"seed": 1, "holds": True, "label": None, "dir": "/srv/e15/runs/lowduty/e24-lease/" + name}
        if name == "N1-swap":
            shutil.copytree(os.path.join(RUNS, "lowduty", "e24-lease", name), runs / "lowduty" / "e24-lease" / name)
        alone = (T.rung_row(str(runs), 1, seed), T.vm_age_rung(str(runs / "lowduty" / "e24-lease" / name), str(runs),
                                                               "e24-lease"))
        assert R.rung_work((str(runs), "C", "e24-lease", 1, seed)) == alone
    assert any("every VM would read as a standby" in r for r in alone[0]["mem"]["mapping"]["reasons"])
    assert not any("standby" in r for r in alone[1]["mapping_reasons"])


def test_worker_error_is_raised_in_the_parent(tmp_path):
    with pytest.raises(Exception):
        R.run_jobs([(str(tmp_path), "C", "e24-lease", 1, {"seed": 1, "dir": None}),
                    (str(tmp_path), "C", "e24-lease", 1, {"seed": 1, "dir": None})], 2)


def test_claims_unit():
    m = {"A": {"e24-resident": {"n_max": 192, "censored": False, "label": "cpu"},
               "e24-sbx": {"n_max": 128, "censored": False, "label": "memory_host"}},
         "B": {"e24-resident": {"n_max": 384, "censored": False, "label": "cpu"}},
         "C": {"e24-resident": {"n_max": 512, "censored": False, "label": "cpu"},
               "e24-sbx": {"n_max": 768, "censored": False, "label": "cpu"}}}
    c = R.score_claims(m)
    assert c["a_resident_lease_cpu"] == "holds"  # sbx's memory_host label is not part of the claim (SPEC §10.1)
    assert c["b_within_one_of_a"] == "fails"
    assert c["c_resident_memory"] == "fails" and c["c_others_plus2"] == "fails"  # sbx one rung up, lease missing


def test_crossover_unit():
    assert R.score_crossover(0.0369, "cpu", "memory_host")[0] == "consistent"
    assert R.score_crossover(0.12, "cpu", "memory_host")[0] == "inconsistent"  # B cpu needs d* < 9.54%
    assert R.score_crossover(0.01, "cpu", "memory_host")[0] == "inconsistent"  # C memory needs d* > 1.49%
    assert R.score_crossover(0.0369, None, None)[0] == "not tested"


def test_slowdown_cell_a_at_equal_cpu(report):
    _, md = report
    s = section(md, "Cell A: calls of 30 s or more, e24-sbx against e24-resident at equal host CPU")
    # sbx N = 128 runs at 17 % host CPU: its nearest resident rung is N = 192 (18 %)
    r = row(s, "128")
    assert r[1] == "17.0" and r[3] == "1.100" and r[4] == "192" and r[5] == "18.0" and r[7] == "1.050"
    assert r[9] == "1.048"  # 1.10 / 1.05
    assert r[10] == "1.0"  # CPU gap, 17 against 18


def test_vm_age_for_every_cell_c_rung(report):
    out, md = report
    s = section(md, "Cell C: VM memory against age")
    for arm, n in (("e24-resident", 512), ("e24-resident", 768), ("e24-sbx", 2560), ("e24-sbx", 3072),
                   ("e24-lease", 1024), ("e24-lease", 1280)):
        name = "vm-age-C-%s-N%d-s1" % (arm, n)
        assert name in s
        assert os.path.exists(os.path.join(out, "vm-age", name + ".md"))
        v = json.load(open(os.path.join(out, "vm-age", name + ".json")))
        md = open(os.path.join(out, "vm-age", name + ".md")).read()
        if arm == "e24-sbx":  # SPEC §11: a reason, no bins, no replay
            assert v == {"rung": "lowduty/e24-sbx/N%d" % n, "arm": arm, "not_applicable": True, "reason": T.NO_AGE}
            assert row(s, name)[1:5] == ["-", "-", "-", T.NO_AGE] and T.NO_AGE in md
            assert T.NO_AGE == "not applicable: e24-sbx's VMs live for one Exec and cannot be identified (SPEC §11)"
            continue
        assert v["vms"] == 3 and v["mapping_valid"] is True and v["bins_min"] == [0]
        assert v["replay"] == T.REPLAY_E17 and row(s, name)[4] == "ok" and "E17's vm_age_lease.mapping" in md


def test_figures_skipped_without_matplotlib(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "matplotlib", None)  # import matplotlib raises ImportError
    R.main([RUNS, str(tmp_path), "--predictions", os.path.join(MINI, "predictions.json")])
    assert "figures skipped" in capsys.readouterr().err
    assert not [f for f in os.listdir(tmp_path) if f.endswith(".png")]
    md = open(tmp_path / "RESULTS.md").read()
    assert "figures skipped" in md


@pytest.mark.skipif(not HAVE_MPL, reason="matplotlib is not installed: the skip path is tested instead")
def test_figures_one_per_cell(report):
    out, md = report
    for c in ("A", "B", "C", "Ap"):
        assert os.path.getsize(os.path.join(out, "fig-cell-%s.png" % c)) > 0
        assert "![cell %s](fig-cell-%s.png)" % (c, c) in md


def test_no_chain_output_is_an_error(tmp_path):
    with pytest.raises(SystemExit):
        R.main([RUNS, str(tmp_path), "--chain", str(tmp_path / "missing")])


def test_first_seal_predictions_score_cell_a_only(tmp_path):
    """Before capped_sealed, cells B and C and the crossover may be null (check_predictions): the report scores what is
    predicted and says the rest is not predicted yet."""
    pred = json.load(open(os.path.join(MINI, "predictions.json")))
    pred["capped_sealed"] = False
    for c in ("B", "C"):
        pred["cells"][c] = {a: {"range": None, "label": None} for a in pred["cells"][c]}
    pred["model"]["cells"]["C"] = {a: {"range": None, "label": None} for a in pred["model"]["cells"]["C"]}
    pred["model"]["crossover_duty"] = None
    pf = tmp_path / "pred.json"
    pf.write_text(json.dumps(pred))
    assert R.main([RUNS, str(tmp_path / "out"), "--predictions", str(pf)]) == 0
    md = open(tmp_path / "out" / "RESULTS.md").read()
    hand = section(md, "Predictions, hand-written (SPEC §10.1)")
    model = section(md, "Predictions, resource model (SPEC §10.2)")
    assert row(hand, "A", "e24-resident")[4] == "out, -1"
    assert row(hand, "B", "e24-resident")[2] == "not predicted yet" and row(hand, "B", "e24-resident")[3] == "128"
    assert row(model, "C", "e24-sbx")[2] == "not predicted yet"
    assert row(model, "crossover duty")[1] == "not predicted yet"


def test_invalid_predictions_are_not_scored(tmp_path):
    R.main([RUNS, str(tmp_path), "--predictions", os.path.join(HERE, "testdata", "predictions-template.json")])
    md = open(tmp_path / "RESULTS.md").read()
    assert "| A | e24-resident | 192 | cpu |" in md  # the measurements are still reported
    for t in ("Predictions, hand-written (SPEC §10.1)", "Predictions, resource model (SPEC §10.2)"):
        assert section(md, t).strip().startswith("not scored: the predictions file is not valid")


def test_cell_a_claim_counts_resident_and_lease_only():
    a = {"e24-resident": {"n_max": 384, "censored": False, "label": "cpu"},
         "e24-sbx": {"n_max": 256, "censored": False, "label": "none"}}
    assert R.score_claims({"A": dict(a)})["a_resident_lease_cpu"] == "holds"
    a["e24-lease"] = {"n_max": 320, "censored": False, "label": "none"}
    assert R.score_claims({"A": a})["a_resident_lease_cpu"] == "fails"
    assert R.score_claims({"A": {"e24-sbx": a["e24-sbx"]}})["a_resident_lease_cpu"] == "not tested"


def test_cell_ap_in_the_headline_and_rung_tables(report):
    _, md = report
    head = section(md, "Headline")
    r = row(head, "Ap", "e24-resident")
    assert r[2] == "320" and r[3] == "cpu" and r[4] == "384"  # N_max, what ran out, at the first failure N
    assert r[5] == "49.0" and r[6] == "0.97" and r[7] == "0.99" and r[8] == "330.0"
    assert row(head, "Ap", "e24-sbx")[3].startswith("none: no host resource ran out")
    assert row(head, "A", "e24-resident")[2] == "192"  # cell A's own rows unchanged
    rungs = section(md, "Rungs")
    r = row(rungs, "Ap", "e24-sbx", "256", "1")
    assert r[4] == "no (none)" and r[-1] == "pin2700/e24-sbx/N256-p"  # A′ at its own point: cell A's N256 stays
    assert row(rungs, "A", "e24-resident", "256", "1")[-1] == "default/e24-resident/N256"


def test_cell_ap_predictions_scored_and_model_a_against_ap(report):
    _, md = report
    hand = section(md, "Predictions, hand-written (SPEC §10.1)")
    r = row(hand, "Ap", "e24-resident")
    assert r[2] == "320-384" and r[3] == "320" and r[4] == "in" and r[6] == "in"
    r = row(hand, "Ap", "e24-sbx")
    assert r[4] == "out, -1" and r[5] == "none" and r[6] == "in"
    assert row(hand, "Ap", "e24-lease")[4] == "out, -2"
    model = section(md, "Predictions, resource model (SPEC §10.2)")
    assert "Ap" not in [l.split("|")[1].strip() for l in model.splitlines() if l.startswith("| ")]
    # the sealed model cell A set, scored against A′ as information, in its own row group after cell A's score
    assert row(model, "model cell A vs A′ (information)")
    assert model.index("model cell A vs A′ (information)") > model.index("| A | e24-resident |")
    r = row(model, "A vs A′", "e24-resident")
    assert r[2] == "128-192" and r[3] == "320" and r[4] == "out, +2" and r[6] == "in"
    assert row(model, "A vs A′", "e24-sbx")[4] == "out, -4" and row(model, "A vs A′", "e24-sbx")[6] == "out"
    assert row(model, "A vs A′", "e24-lease")[4] == "out, -9"
    assert row(model, "A", "e24-resident")[4] == "in"  # the sealed score against cell A is unchanged


def test_ap_not_predicted_yet_before_ap_sealed(tmp_path):
    """The committed shape before ap_sealed: cells.Ap null. A′'s rows say not predicted yet; the rest is scored."""
    pred = json.load(open(os.path.join(MINI, "predictions.json")))
    pred["ap_sealed"] = False
    pred["cells"]["Ap"] = {a: {"range": None, "label": None} for a in pred["cells"]["Ap"]}
    pf = tmp_path / "pred.json"
    pf.write_text(json.dumps(pred))
    assert R.main([RUNS, str(tmp_path / "out"), "--predictions", str(pf)]) == 0
    md = open(tmp_path / "out" / "RESULTS.md").read()
    hand = section(md, "Predictions, hand-written (SPEC §10.1)")
    assert row(hand, "Ap", "e24-sbx")[2] == "not predicted yet" and row(hand, "Ap", "e24-sbx")[3] == "192"
    assert row(hand, "A", "e24-resident")[4] == "out, -1"
    model = section(md, "Predictions, resource model (SPEC §10.2)")
    assert row(model, "A vs A′", "e24-resident")[4] == "out, +2"  # information: needs no A′ seal


def test_ap_not_run_reads_not_run(tmp_path):
    import shutil
    shutil.copytree(os.path.join(MINI, "chain"), tmp_path / "chain")
    for a in ("e24-resident", "e24-sbx", "e24-lease"):
        os.remove(tmp_path / "chain" / ("Ap-%s-seeds.json" % a))
    out = tmp_path / "out"
    assert R.main([RUNS, str(out), "--chain", str(tmp_path / "chain"),
                   "--predictions", os.path.join(MINI, "predictions.json")]) == 0
    md = open(out / "RESULTS.md").read()
    assert "| Ap |" not in section(md, "Headline")
    assert row(section(md, "Predictions, hand-written (SPEC §10.1)"), "Ap", "e24-resident")[3] == "not run"
    assert row(section(md, "Predictions, resource model (SPEC §10.2)"), "A vs A′", "e24-lease")[3] == "not run"


def test_figure_title_names_a_prime_once():
    assert "A′" not in R.CELL_TITLE["Ap"]  # the title is "Cell A′, <CELL_TITLE>"


def test_figure_lines_name_the_cell():
    assert R.figure_line("/x/fig-cell-Ap.png") == "![cell Ap](fig-cell-Ap.png)"
    assert R.figure_line("fig-cell-C.png") == "![cell C](fig-cell-C.png)"


# The robustness reading (SPEC §11, not sealed): pooled seeds, classes of >= 100 long calls, a bootstrap interval.

def _robust_rung(runs, name, calls, base=None, point="default", arm="e24-resident", failed=()):
    """A rung dir under runs with what the reading reads (params' baseline_path, rung.sh's baseline.json copy,
    calls.jsonl, e24-verdict.json's rule.rules: the failed rules False, the rest True); its seeds.json rig path."""
    d = runs / point / arm / name
    d.mkdir(parents=True)
    (d / "params.json").write_text(json.dumps({"baseline_path": "/srv/e15/runs/%s/%s/N1/baseline.json" % (point, arm)}))
    (d / "baseline.json").write_text(json.dumps(base or {"global_median_ms": 0.0, "class_medians": {}}))
    (d / "calls.jsonl").write_text("".join(json.dumps(c) + "\n" for c in calls))
    rules = {r: r not in failed for r in ("no_failures", "no_refusals", "pace", "tail_slowdown", "short_added")}
    (d / "e24-verdict.json").write_text(json.dumps({"holds": not failed, "rule": {"rules": rules}}))
    return "/srv/e15/runs/%s/%s/%s" % (point, arm, name)


def _long(cls, observed_ms, planned=10000, **over):
    c = {"class": cls, "planned_dur_ms": planned, "tail_ms": 0, "observed_ms": observed_ms, "status": "ok",
         "in_window": True}
    c.update(over)
    return c


def test_robust_constants():
    assert (T.ROBUST_MIN_CLASS, T.ROBUST_DRAWS, T.ROBUST_SEED, T.ROBUST_CI) == (100, 1000, 1, (2.5, 97.5))


def test_robust_verdict_boundaries():
    import math
    assert T.robust_verdict(1.0, 1.25) == T.HOLD  # the top touching 1.25: hold
    assert T.robust_verdict(1.25, 1.25) == T.HOLD
    assert T.robust_verdict(1.0, math.nextafter(1.25, 2)) == T.NOISE
    assert T.robust_verdict(1.25, 1.3) == T.NOISE  # the bottom touching 1.25: not fail
    assert T.robust_verdict(math.nextafter(1.25, 2), 1.3) == T.FAIL
    assert (T.HOLD, T.FAIL, T.NOISE) == ("hold", "fail", "within noise")


def test_robust_interval_touching_the_limit_each_side():
    """Through the bootstrap: a class whose draws' p95 is 1.0 or exactly 1.25 holds (top = 1.25); one whose draws'
    p95 is exactly 1.25 or 1.4 is within noise (bottom = 1.25)."""
    top = [("vcs", 1.0)] * 142 + [("vcs", 1.25)] * 8
    r = T.robust_reading(top)
    assert (r["lo"], r["hi"], r["reading"]) == (1.0, 1.25, "hold")
    bottom = [("vcs", 1.25)] * 142 + [("vcs", 1.4)] * 8
    r = T.robust_reading(bottom)
    assert (r["lo"], r["hi"], r["reading"]) == (1.25, 1.4, "within noise")
    r = T.robust_reading([("vcs", 1.25)] * 150)
    assert (r["p95"], r["lo"], r["hi"], r["reading"]) == (1.25, 1.25, 1.25, "hold")


def test_robust_statistic_is_the_worst_group():
    """Each draw's statistic is the largest group p95, the classes of >= 100 calls alone and the rest pooled."""
    pairs = [("vcs", 1.1)] * 100 + [("build", 1.3)] * 100 + [("read", 2.0)] * 99
    r = T.robust_reading(pairs)
    assert r["group"] == "pooled" and r["n"] == 99 and (r["lo"], r["hi"], r["reading"]) == (2.0, 2.0, "fail")
    assert r["groups"] == {"build": {"n": 100, "p95": 1.3}, "vcs": {"n": 100, "p95": 1.1},
                           "pooled": {"n": 99, "p95": 2.0}} and r["calls"] == 299
    r = T.robust_reading(pairs[:200])
    assert r["group"] == "build" and (r["lo"], r["hi"], r["reading"]) == (1.3, 1.3, "fail")
    assert T.robust_reading([]) is None


def test_robust_reading_is_deterministic():
    """random.Random(1), a fresh one per reading, the groups drawn in a fixed order: the same pairs give the same
    interval, whatever order the classes arrive in."""
    import random
    g = random.Random(7)
    vcs = [("vcs", 1.0 + g.random() * 0.4) for _ in range(150)]
    build = [("build", 1.0 + g.random() * 0.35) for _ in range(120)]
    a = T.robust_reading(vcs + build)
    assert a == T.robust_reading(vcs + build)
    inter = [p for pair in zip(build, vcs) for p in pair] + vcs[len(build):]
    assert T.robust_reading(inter) == a
    assert a["lo"] <= a["p95"] <= a["hi"] and a["lo"] < a["hi"]


def test_robust_rung_pools_every_counted_seed(tmp_path):
    """Rule 4's calls of every seed record pooled, each slowed against its own record's baseline: 60 vcs calls per
    seed are a class of 120 together. Short, failed and out-of-window calls are not long calls."""
    runs = tmp_path / "runs"
    noise = [_long("vcs", 9000, planned=500), _long("vcs", 99999, status="error"),
             _long("vcs", 99999, in_window=False)]
    s1 = _robust_rung(runs, "N256", [_long("vcs", 11000)] * 60 + noise)
    # seed 2 was judged on a baseline with vcs's N = 1 median at 500 ms: 13650 / (10000 + 500) = 1.3
    s2 = _robust_rung(runs, "N256-s2", [_long("vcs", 13650)] * 60 + noise,
                      base={"global_median_ms": 0.0, "class_medians": {"vcs": 500}})
    seeds = [{"seed": 1, "dir": s1}, {"seed": 2, "dir": s2, "grace_rerun": True}]
    r = T.robust_rung(str(runs), 256, seeds)
    assert r["seeds"] == [1, 2] and r["why"] is None
    x = r["reading"]
    assert (x["group"], x["n"], x["calls"]) == ("vcs", 120, 120)
    assert x["p95"] == pytest.approx(1.3) and x["reading"] == "fail"
    assert T.robust_rung(str(runs), 256, seeds) == r
    assert R.run_jobs([(str(runs), "A", "e24-resident", 256, seeds)] * 2, 2, R.robust_work) == [r, r]


def test_robust_rung_with_a_missing_seed_is_unread(tmp_path):
    runs = tmp_path / "runs"
    s1 = _robust_rung(runs, "N256", [_long("vcs", 11000)] * 3)
    s2 = _robust_rung(runs, "N256-s2", [_long("vcs", 11000)] * 3)
    os.remove(T.local_dir(str(runs), s2) + "/calls.jsonl")
    r = T.robust_rung(str(runs), 256, [{"seed": 1, "dir": s1}, {"seed": 2, "dir": s2}])
    assert r["reading"] is None and r["why"].startswith("seed 2: calls.jsonl")
    assert R.robust_cell_table("A", {"e24-resident": {"robust": [r]}})[2].startswith(
        "| e24-resident | 256 | 1, 2 | - | - | - | - (seed 2: calls.jsonl")
    r = T.robust_rung(str(runs), 256, [{"seed": 1, "dir": s1}])
    assert r["reading"]["n"] == 3


def _nontail_rung(tmp_path, failed):
    """Rung 512 of three seeds whose pooled tail holds (300 vcs calls at slowdown 1.0), seed i failing failed[i]."""
    runs = tmp_path / "runs"
    seeds = [{"seed": i + 1, "dir": _robust_rung(runs, "N512-s%d" % (i + 1), [_long("vcs", 10000)] * 100, failed=f)}
             for i, f in enumerate(failed)]
    return T.robust_rung(str(runs), 512, seeds)


def test_robust_rung_fails_when_most_seeds_failed_a_nontail_rule(tmp_path):
    """The pooled tail holds, but 2 of 3 counted seeds failed no_refusals: the rung reads fail, the rule named in its
    row, and the robustness range ends there."""
    r = _nontail_rung(tmp_path, [("no_refusals",), (), ("no_refusals",)])
    x = r["reading"]
    assert (x["lo"], x["hi"], x["tail_reading"], x["reading"]) == (1.0, 1.0, "hold", "fail")
    assert r["nontail"] == "no_refusals on 2 of 3 seeds" and r["why"] is None
    assert row("\n".join(R.robust_cell_table("A", {"e24-resident": {"robust": [r]}})), "e24-resident", "512") == [
        "e24-resident", "512", "1, 2, 3", "vcs (300)", "1.000", "[1.000, 1.000]", "fail (no_refusals on 2 of 3 seeds)"]
    assert T.robust_range([r]) == {"low": None, "high": None, "end": "fail", "at": 512}
    # different rules on different seeds: still a majority of seeds, each rule counted
    r = _nontail_rung(tmp_path / "mixed", [("pace",), ("no_failures", "short_added"), ()])
    assert r["reading"]["reading"] == "fail" and r["nontail"] == (
        "no_failures on 1 of 3 seeds, pace on 1 of 3 seeds, short_added on 1 of 3 seeds")


def test_robust_rung_a_nontail_failure_on_a_minority_reads_as_the_tail(tmp_path):
    """1 of 3 seeds failed no_refusals (as A′ sbx N = 512's seed 1 failed no_failures): the interval decides. A failed
    tail_slowdown is condition 4's, which the interval already reads; an unjudged rule (None) is not a failure."""
    r = _nontail_rung(tmp_path, [("no_refusals",), (), ()])
    assert r["reading"]["reading"] == "hold" and "tail_reading" not in r["reading"] and r["nontail"] is None
    assert row("\n".join(R.robust_cell_table("A", {"e24-resident": {"robust": [r]}})), "e24-resident", "512")[-1] == "hold"
    r = _nontail_rung(tmp_path / "tail", [("tail_slowdown",)] * 3)
    assert r["reading"]["reading"] == "hold" and r["nontail"] is None
    v = tmp_path / "tail" / "runs" / "default" / "e24-resident" / "N512-s1" / "e24-verdict.json"
    v.write_text(json.dumps({"rule": {"rules": {"no_failures": None, "no_refusals": True, "pace": True,
                                                "short_added": None}}}))
    assert T.seed_nontail_fails(str(v.parent)) == []


def test_robust_rung_without_a_seed_verdict_is_unread(tmp_path):
    runs = tmp_path / "runs"
    s1 = _robust_rung(runs, "N512", [_long("vcs", 10000)])
    os.remove(T.local_dir(str(runs), s1) + "/e24-verdict.json")
    r = T.robust_rung(str(runs), 512, [{"seed": 1, "dir": s1}])
    assert r["reading"] is None and r["why"].startswith("seed 1: e24-verdict.json")


def _ladder(*readings, start=128):
    return [{"n": start + 64 * i, "reading": None if v is None else {"reading": v}} for i, v in enumerate(readings)]


@pytest.mark.parametrize("readings,want,text", [
    (("hold", "hold", "within noise", "fail"), {"low": 192, "high": 256, "end": "fail", "at": 320}, "192–256"),
    # not monotone: a hold above a within-noise rung moves the low end up; a hold above the first fail is not read
    (("hold", "within noise", "hold", "within noise", "fail", "hold"),
     {"low": 256, "high": 320, "end": "fail", "at": 384}, "256–320"),
    (("within noise", "hold", "fail"), {"low": 192, "high": 192, "end": "fail", "at": 256}, "192"),
    (("hold", "hold"), {"low": 192, "high": 192, "end": "top", "at": None}, "192"),
    (("within noise", "within noise"), {"low": None, "high": 192, "end": "top", "at": None}, "(below 128)–192"),
    (("fail", "hold"), {"low": None, "high": None, "end": "fail", "at": 128}, "below 128"),
    (("hold", None, "hold"), {"low": 128, "high": 128, "end": "no reading", "at": 192}, "128"),
])
def test_robust_range(readings, want, text):
    rg = T.robust_range(_ladder(*readings))
    assert rg == want
    assert T.fmt_robust_range(rg, 128) == text
    assert T.robust_range(list(reversed(_ladder(*readings)))) == want  # by N, whatever the order given


def test_robust_section_in_the_report(report):
    _, md = report
    assert md.index("## Rungs") < md.index("## Robustness reading (not sealed)") < md.index("## Cell A: calls")
    sec = section(md, "Robustness reading (not sealed)")
    first = sec.strip().split("\n\n")[0]
    assert first.startswith("Not sealed.") and "after cell C" in first and "unchanged" in first
    a = sec.split("### Cell A:", 1)[1].split("###", 1)[0]
    # 1.25 exactly, the top touching the limit: hold
    assert row(a, "e24-sbx", "192") == ["e24-sbx", "192", "1", "pooled (4)", "1.250", "[1.250, 1.250]", "hold"]
    ap = sec.split("### Cell Ap:", 1)[1].split("###", 1)[0]
    assert row(ap, "e24-sbx", "256")[-1] == "fail"
    summ = sec.split("### Summary", 1)[1]
    assert row(summ, "Ap", "e24-sbx") == ["Ap", "e24-sbx", "192", "192", "fail at 256"]
    assert row(summ, "A", "e24-lease") == ["A", "e24-lease", "≥ 1024", "1024", "none run"]
    assert row(summ, "A", "e24-resident")[2:] == ["192", "256", "none run"]


def test_rule_sealed_results_unchanged():
    """rule.py's verdicts with its sealed MIN_CLASS_LONG, byte for byte as before the robustness reading generalised
    its grouping: every results-mini rung (conditions 1-3 true where the fixture has none) and rung-min, against
    testdata/rule-sealed-golden.json, written by rule.py before the change (key order included)."""
    import judge
    import rule
    ok = {"no_failures": True, "no_refusals": True, "pace": True, "added_latency": True}

    def one(d):
        params = judge._read_json(os.path.join(d, "params.json"))
        rec = judge._read_json(os.path.join(d, "record.json"))
        rec.setdefault("conditions", ok)
        return json.dumps(rule.judge_rule(rec, judge._read_jsonl(os.path.join(d, "calls.jsonl")),
                                          judge._read_json(judge._baseline_path(d, params))))
    got = {"rung-min": one(os.path.join(HERE, "testdata", "rung-min"))}
    for root, dirs, files in os.walk(RUNS):
        dirs.sort()
        if "record.json" in files and "baseline.json" in files:
            got[os.path.relpath(root, RUNS)] = one(root)
    with open(os.path.join(HERE, "testdata", "rule-sealed-golden.json")) as fh:
        want = json.load(fh)
    assert len(got) == 24 and got == want


class _Ax:
    """A stand-in for a matplotlib axis that records the calls _robust_tail makes."""

    def __init__(self):
        self.calls = []

    def errorbar(self, xs, ys, **kw):
        self.calls.append(("errorbar", list(xs), list(ys), kw["yerr"]))

    def plot(self, xs, ys, **kw):
        self.calls.append(("plot", list(xs), list(ys), kw.get("mfc")))


def test_robust_tail_plots_the_pooled_p95_with_its_interval_and_the_rest_hollow():
    reading = lambda p95, lo, hi: {"p95": p95, "lo": lo, "hi": hi}
    x = {"robust": [{"n": 512, "reading": reading(1.20, 1.17, 1.21)}, {"n": 768, "reading": reading(1.23, 1.22, 1.26)},
                    {"n": 1024, "reading": None}],
         "rows": [{"n": 512, "tail_p95": 1.205}, {"n": 768, "tail_p95": 1.27}, {"n": 1024, "tail_p95": 1.28}]}
    ax = _Ax()
    assert R._robust_tail(ax, "e24-lease", x) is True
    kind, ns, vs, yerr = ax.calls[0]
    assert (kind, ns, vs) == ("errorbar", [512, 768], [1.20, 1.23])
    assert [round(e, 6) for e in yerr[0]] == [0.03, 0.01] and [round(e, 6) for e in yerr[1]] == [0.01, 0.03]
    assert ax.calls[1] == ("plot", [1024], [1.28], "none")  # no reading at 1024: the seed median, hollow


def test_robust_tail_falls_back_when_the_arm_has_no_reading():
    ax = _Ax()
    assert R._robust_tail(ax, "e24-sbx", {"robust": [], "rows": [{"n": 128, "tail_p95": 1.1}]}) is False
    assert ax.calls == []
