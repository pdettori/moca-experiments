"""Tests for M, the clock-aware model (fit.py, predict.py, planned.py). Stdlib and pytest only, no rig, no corpus."""
import builtins
import inspect
import io
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fit as F  # noqa: E402
import planned as PL  # noqa: E402
import predict as P  # noqa: E402

CORES = 48
TRUE = {"a": 1.08, "b": 0.35, "f1": 3800.0, "c": 9.5, "d": 7.0, "g0": 0.12, "s": 2.4, "knee": 0.71}
FULL = {"cores": 48, "mem_total_mib": 386535.0, "pin_mhz": None, "smt": True, "warmup_s": 1200}
AB = [128, 192, 256, 320, 384, 448, 512, 576, 640, 768, 896, 1024]


def g_true(occ):
    return TRUE["g0"] + TRUE["s"] * max(0.0, occ - TRUE["knee"])


def synthetic_rows():
    """A, B and C rows from known a, b, c, d (busy and calls varied apart, so they separate), and A' rows on the
    known hinge. Noise-free: the fit must give the parameters back."""
    rows = []
    for k, (busy, calls) in enumerate([(6, 2.5), (10, 9), (14, 4), (18, 13), (22, 6), (26, 17), (30, 8),
                                       (34, 3), (38, 11), (42, 5), (8, 16), (12, 18)]):
        active = TRUE["a"] * busy + TRUE["b"] * calls
        occ = active / CORES
        mhz = TRUE["f1"] - TRUE["c"] * active - TRUE["d"] * calls
        rows.append({"cell": "ABC"[k % 3], "arm": "e24-resident", "n": 100 + k, "seed": 1,
                     "planned_busy": busy, "planned_calls_s": calls, "calls_per_s": calls,
                     "core_occ_lo": occ - 0.01, "core_occ_hi": occ + 0.01, "busy_mhz": mhz,
                     "worst_p95_s41": None})
    for k, occ in enumerate([0.30, 0.38, 0.45, 0.52, 0.60, 0.66, 0.74, 0.78, 0.82, 0.86, 0.90]):
        rows.append({"cell": "Ap", "arm": "e24-sbx", "n": 200 + k, "seed": 1, "core_occ_lo": occ - 0.02,
                     "core_occ_hi": occ + 0.02, "busy_mhz": 2699, "calls_per_s": 5.0,
                     "worst_p95_s41": 1.0 + g_true(occ),
                     "worst_p95_rule4": 1.0 + g_true(occ) + 0.3 * ((-1) ** k)})
    return rows


def flat_cache(cores_ps=0.0896, calls_ps=0.0239):
    """A planned-input cache with one point, every warm-up and seed alike."""
    entry = {"cores_per_session": cores_ps, "calls_per_s_per_session": calls_ps,
             "lease_cold_per_s_per_session": 0.0}
    return {"points": {"default": {"warmups": {"1200": {"1": entry, "2": entry, "3": entry}}},
                       "pin2700": {"same_as": "default"}}}


def test_fit_recovers_synthetic_parameters():
    p = F.fit(synthetic_rows())
    got = {"a": p["occupancy"]["a"], "b": p["occupancy"]["b"], "f1": p["clock"]["f1"], "c": p["clock"]["c"],
           "d": p["clock"]["d"], "g0": p["sharing"]["g0"], "s": p["sharing"]["s"], "knee": p["sharing"]["knee"]}
    for k, v in TRUE.items():
        assert got[k] == pytest.approx(v, rel=0.01), k


def test_fit_ignores_rows_outside_its_cells():
    rows = synthetic_rows()
    wild = dict(rows[0], cell="Ap", worst_p95_s41=9.0, core_occ_lo=0.5, core_occ_hi=0.5)
    wild_abc = dict(rows[0], cell="T", busy_mhz=100.0)  # a cell M is not fitted on
    p = F.fit(rows + [wild_abc])
    assert p["clock"]["f1"] == pytest.approx(TRUE["f1"], rel=0.01)
    assert p["sharing"]["rows"] == 11 and F.fit(rows + [wild])["sharing"]["rows"] == 12


def test_fit_holds_out_the_residency_rows():
    """SPEC §7: the 7 rungs with C-state residency check the calls/s proxy and are not fitted."""
    rows = synthetic_rows()
    # rows that would wreck every part if fitted: a clock 900 MHz off, an occupancy and a tail far off the hinge
    held = [dict(rows[k], ts_c6_pct="40.0", busy_mhz=rows[k]["busy_mhz"] - 900.0, core_occ_lo=0.95,
                 core_occ_hi=0.97) for k in (1, 4, 7)]
    held += [dict(rows[-3], ts_c6_pct="30.0", worst_p95_s41=3.0)]
    p0, p = F.fit(rows), F.fit(rows + held)
    assert p["clock"]["rows"] == p0["clock"]["rows"] == 12 and p["sharing"]["rows"] == 11
    for part in ("occupancy", "clock", "sharing"):
        for k, v in p0[part].items():
            if isinstance(v, float):
                assert p[part][k] == pytest.approx(v, rel=1e-9), (part, k)
    assert F.has_residency({"ts_c6_pct": "72.30"}) and not F.has_residency({"ts_c6_pct": "–"})


def test_fit_clock_uses_the_planned_inputs():
    """Ruling R20: the clock term is fitted on what predict feeds it, the occupancy submodel's active cores and the
    planned calls/s, not the rung's measured calls/s."""
    rows = synthetic_rows()
    for k, r in enumerate(rows):
        r["calls_per_s"] = 1.7 * r["planned_calls_s"] + 3.0 + (k % 4) if "planned_calls_s" in r else 5.0
    # Minor 9 of the final review: the measured active cores differ from the occupancy submodel's prediction too, by
    # a residual orthogonal to its inputs (so a and b are still recovered); the clock fit must not read them
    abc = [r for r in rows if "planned_busy" in r]
    e = _orthogonal_residual([[r["planned_busy"], r["planned_calls_s"]] for r in abc], scale=2.5)
    for r, x in zip(abc, e):
        r["core_occ_lo"] += x / CORES
        r["core_occ_hi"] += x / CORES
    assert max(abs(x) for x in e) > 1.0  # measured active cores off the prediction by more than a core somewhere
    p = F.fit(rows)
    assert p["occupancy"]["a"] == pytest.approx(TRUE["a"], rel=1e-6) and p["occupancy"]["b"] == pytest.approx(
        TRUE["b"], rel=1e-6, abs=1e-9)
    for k in ("f1", "c", "d"):
        assert p["clock"][k] == pytest.approx(TRUE[k], rel=0.01), k


def _orthogonal_residual(A, scale):
    """A vector orthogonal to A's two columns (v less its least-squares projection on them), at most scale."""
    v = [(-1.0) ** k * (1 + k % 3) for k in range(len(A))]
    s11 = sum(x[0] * x[0] for x in A)
    s12 = sum(x[0] * x[1] for x in A)
    s22 = sum(x[1] * x[1] for x in A)
    t1 = sum(x[0] * y for x, y in zip(A, v))
    t2 = sum(x[1] * y for x, y in zip(A, v))
    det = s11 * s22 - s12 * s12
    c1, c2 = (s22 * t1 - s12 * t2) / det, (s11 * t2 - s12 * t1) / det
    e = [y - c1 * x[0] - c2 * x[1] for x, y in zip(A, v)]
    m = max(abs(x) for x in e)
    return [scale * x / m for x in e]


def test_fit_sharing_target_is_the_s41_reading():
    """Review 5106278057: the sharing term is fitted on SPEC §4.1's pooled reading (worst_p95_s41), the one M's N* is
    scored on, not E24's per-seed rule-4 tail. The synthetic A' rows put rule 4 0.3 off the hinge, alternating."""
    p = F.fit(synthetic_rows())
    assert p["sharing"]["target"] == "worst_p95_s41"
    for k in ("g0", "s", "knee"):
        assert p["sharing"][k] == pytest.approx(TRUE[k], rel=0.01), k
    assert p["sharing"]["rmse"] < 1e-6


def _load_analyze():
    """e24-gap/analyze.py, loaded with sys.path and sys.modules put back after (it puts E24's analysis dir first)."""
    import importlib.util
    path, mods = list(sys.path), dict(sys.modules)
    try:
        spec = importlib.util.spec_from_file_location(
            "e26_gap_analyze", os.path.join(HERE, "..", "e24-gap", "analyze.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        sys.path[:] = path
        for k in set(sys.modules) - set(mods):
            del sys.modules[k]
        sys.modules.update(mods)
    return mod


def test_s41_column_pools_seeds_and_classes_under_100():
    """worst_s41 pools the rung's seeds and puts a class under 100 pooled long calls in "pooled" (cluster.MIN_CLASS),
    where rule 4 (per seed, classes >= 20) keeps it apart."""
    A = _load_analyze()
    # per seed 30 "vcs" and 30 "test" long calls; seed 1 has 4 vcs calls at 2.0
    s1 = {"longs": [("vcs", 1.0, 0)] * 26 + [("vcs", 2.0, 0)] * 4 + [("test", 1.0, 0)] * 30}
    s2 = {"longs": [("vcs", 1.0, 0)] * 30 + [("test", 1.0, 0)] * 30}
    assert A.worst(A.rule.group_slowdowns([(c, s) for c, s, _ in s1["longs"]])) == 2.0  # rule 4: vcs alone
    # pooled: vcs (60) and test (60) are under 100 and share "pooled": 120 calls, 4 at 2.0, p95 1.0 (vcs alone: 2.0)
    assert A.worst_s41([s1, s2]) == 1.0
    # a class at 100 pooled long calls is its own group: vcs 100 (6 at 2.0) reads 2.0, not "pooled"'s 1.0
    big = {"longs": [("vcs", 1.0, 0)] * 94 + [("vcs", 2.0, 0)] * 6 + [("test", 1.0, 0)] * 30 + [("lint", 1.0, 0)] * 60}
    assert A.worst_s41([big]) == 2.0


def test_clock_points_s41_is_one_value_per_rung():
    """clock_points.csv: worst_p95_s41 is the rung's (every counted seed of a rung reads the same), and A' resident
    N320 is the gap tables' pooled 1.072 where rule 4 reads 1.192."""
    rows = F.load_rows()
    by = {}
    for r in rows:
        by.setdefault((r["cell"], r["arm"], r["n"], r["counted"]), set()).add(r["worst_p95_s41"])
    assert all(len(v) == 1 and None not in v for v in by.values())
    r320 = [r for r in rows if (r["cell"], r["arm"], r["n"]) == ("Ap", "e24-resident", 320)]
    assert [round(r["worst_p95_s41"], 3) for r in r320] == [1.072]
    assert [round(r["worst_p95_rule4"], 3) for r in r320] == [1.192]


def test_hinge_needs_two_distinct_occupancies():
    with pytest.raises(ValueError, match="at least 2 distinct"):
        F.hinge([0.5, 0.5, 0.5], [0.1, 0.2, 0.3])


def test_sbx_n_mem_does_not_subtract_standbys_twice():
    # sbx's measured per-session MiB is the summed VM memory with the standbys in it (E24 RESULTS.md)
    host = dict(FULL, mem_total_mib=8192 + 1536 + 2 * 20 + 20000.0)
    mem = {"default": {"e24-sbx": 20.0, "e24-resident": 100.0}}
    assert P.n_mem("default", "sbx", host, mem) == pytest.approx((20000 + 40) / 20.0)
    assert P.n_mem("default", "resident-inf", host, mem) == pytest.approx(20000 / 100.0)


def params_true():
    return {"cores": CORES,
            "occupancy": {"a": TRUE["a"], "b": TRUE["b"]},
            "clock": {"f1": TRUE["f1"], "c": TRUE["c"], "d": TRUE["d"]},
            "sharing": {"g0": TRUE["g0"], "s": TRUE["s"], "knee": TRUE["knee"]}}


MEASURED = {"busy_mhz", "host_cpu_pct", "core_occ_lo", "core_occ_hi", "psi_cpu_mean", "slice_cores", "calls_per_s",
            "short_share", "worst_p95_rule4", "worst_p95_s41", "holds", "counted", "dir", "ts_src", "ts_busy_pct", "ts_bzy_mhz",
            "ts_c1_pct", "ts_c1e_pct", "ts_c6_pct"}


def test_predict_uses_planned_inputs_only(monkeypatch):
    sig = inspect.signature(P.predict)
    positional = [n for n, q in sig.parameters.items() if q.kind is not q.KEYWORD_ONLY]
    assert positional == ["params", "point", "arm", "ladder", "host"]
    # keyword-only: the planned-input cache and E24's sealed memory per session (for tests); neither is a rung's counter
    assert [n for n, q in sig.parameters.items() if q.kind is q.KEYWORD_ONLY] == ["planned", "mem_per_session"]
    assert not MEASURED & set(sig.parameters)
    # params carries coefficients only: no fitted row, no measured column, survives a JSON round trip
    params = json.loads(json.dumps(params_true()))

    opened = []
    real_open, real_io_open = builtins.open, io.open

    def spy(file, *a, **k):
        opened.append(os.fspath(file) if not isinstance(file, int) else str(file))
        return real_open(file, *a, **k)

    def spy_io(file, *a, **k):
        opened.append(os.fspath(file) if not isinstance(file, int) else str(file))
        return real_io_open(file, *a, **k)

    monkeypatch.setattr(builtins, "open", spy)
    monkeypatch.setattr(io, "open", spy_io)
    out = P.predict(params, "default", "e24-resident", AB, FULL)  # the default planned cache, read from disk
    assert out["range"]
    names = [os.path.basename(f) for f in opened]
    assert "clock_points.csv" not in names
    assert not [f for f in opened if f"{os.sep}runs{os.sep}" in f]  # no E24 rung directory either
    assert set(names) <= {"planned_inputs.json", "resource-params.json"}, names


def test_predict_censored_at_ladder_top():
    # a light load: every rung's predicted p95 is below 1.25, so N* is only known to be at or above the top
    out = P.predict(params_true(), "default", "e24-resident", [16, 24, 32], FULL,
                    planned=flat_cache(cores_ps=0.01, calls_ps=0.001))
    assert out["n_star"] is None and out["censored"] == ">=32"
    assert out["range"] == [32, 32] and out["label"] is None
    assert max(r["p95"] for r in out["curve"]) < 1.25


def test_predict_censored_below_the_ladder():
    out = P.predict(params_true(), "default", "e24-resident", [4096, 8192], FULL, planned=flat_cache())
    assert out["n_star"] is None and out["censored"] == "<4096"
    assert out["range"] == [4096, 8192] and out["below_ladder"] is True


def test_predict_crossing_is_interior_and_monotone():
    out = P.predict(params_true(), "default", "e24-resident", AB, FULL, planned=flat_cache())
    assert out["censored"] is None and AB[0] < out["n_star"] < AB[-1]
    lo, hi = out["range"]
    assert lo <= out["n_star"] < hi and AB.index(hi) == AB.index(lo) + 1
    p = [r["p95"] for r in out["curve"]]
    assert p == sorted(p)
    # at N*, the model's p95 is the limit
    assert P.p95_at(params_true(), out["n_star"], P.planned_rate("default", "e24-resident", FULL, flat_cache()),
                    FULL) == pytest.approx(1.25, abs=1e-6)


def test_pinned_host_has_no_clock_term():
    pinned = dict(FULL, pin_mhz=2700)
    rate = P.planned_rate("default", "e24-resident", pinned, flat_cache())
    assert P.clock_ratio(params_true(), 400, rate, pinned) == 1.0
    assert P.clock_ratio(params_true(), 400, rate, FULL) > 1.0
    # shipped clocks cross earlier than the pin at the same load
    a = P.predict(params_true(), "default", "e24-resident", AB, FULL, planned=flat_cache())
    b = P.predict(params_true(), "pin2700", "e24-resident", AB, pinned, planned=flat_cache())
    assert a["n_star"] < b["n_star"]


def test_memory_binds_first_labels_memory_host():
    # (MemTotal - reserve - floor - standby) / MiB per session, E24 SPEC §10.2 with the measured per-session MiB
    capped = dict(FULL, mem_total_mib=8192 + 1536 + 2 * 20 + 1000 * 100.0, pin_mhz=2700)
    mem = {"lowduty": {"e24-resident": 100.0}}
    cache = {"points": {"lowduty": {"warmups": {"1200": {"1": {"cores_per_session": 0.016,
                                                               "calls_per_s_per_session": 0.0178}}}}}}
    out = P.predict(params_true(), "lowduty", "resident-inf", [768, 1024, 1280, 1536], capped,
                    planned=cache, mem_per_session=mem)
    assert out["n_mem"] == pytest.approx(1000.0)
    assert out["label"] == "memory_host" and out["range"] == [768, 1024]
    assert out["n_star"] is None or out["n_star"] > out["n_mem"]


def test_smt_off_is_an_extension_sealed_later():
    with pytest.raises(P.NotSealed):
        P.predict(params_true(), "default", "e24-resident", AB, dict(FULL, smt=False), planned=flat_cache())


def test_missing_planned_inputs_name_the_bring_up_step():
    with pytest.raises(PL.MissingPlannedInputs, match="planned.py replica"):
        P.predict(params_true(), "midduty", "e24-sbx", AB, FULL, planned=flat_cache())


def test_planned_lookup_fallbacks():
    e1 = {"cores_per_session": 0.08, "calls_per_s_per_session": 0.02}
    e2 = {"cores_per_session": 0.06, "calls_per_s_per_session": 0.03}
    cache = {"points": {"p": {"warmups": {"1200": {"1": e1, "2": e2}, "3600": {"1": e2}},
                              "lease_cold_per_s_per_session": 0.001},
                        "q": {"same_as": "p"}}}
    got = PL.per_session(cache, "p", 1200, 1)
    assert got["cores_per_session"] == 0.08 and got["how"] == ["exact"]
    assert PL.per_session(cache, "p", 1200, 3)["cores_per_session"] == pytest.approx(0.07)  # mean of seeds
    mid = PL.per_session(cache, "p", 2400, 1)  # half way between the recorded warm-ups
    assert mid["cores_per_session"] == pytest.approx(0.07) and "interpolated between 1200 and 3600" in mid["how"][0]
    assert PL.per_session(cache, "p", 7200, 1)["cores_per_session"] == 0.06  # past the last: the nearest
    assert PL.per_session(cache, "q", 1200, 1)["how"][-1] == "q uses p's planned inputs"
    assert PL.per_session(cache, "p", 1200, 1)["lease_cold_per_s_per_session"] == 0.001  # the point-level figure
    life = {"e24-sbx": 0.031, "e24-lease": 0.031, "e24-resident": 0}
    r = PL.planned(cache, "p", 100, 1, 1200, "e24-sbx", life)
    assert r["busy"] == pytest.approx(100 * (0.08 + 0.031 * 0.02)) and r["calls_s"] == pytest.approx(2.0)
    assert PL.planned(cache, "p", 100, 1, 1200, "e24-lease", life)["busy"] == pytest.approx(100 * (0.08 + 3.1e-5))
    assert PL.planned(cache, "p", 100, 1, 1200, "host", life)["busy"] == pytest.approx(8.0)


def test_recorded_cache_reads_e24s_planning_and_sealed_model():
    c = PL.recorded()
    d = c["points"]["default"]["warmups"]["1200"]["1"]
    assert d["cores_per_session"] == pytest.approx(0.08962557178579415)  # out/planning/warmup.json, N = 128
    lo = c["points"]["lowduty"]["warmups"]["3600"]["1"]
    assert lo["cores_per_session"] == pytest.approx(48 / 2996.104567846076)  # resident's sealed N_cpu
    assert lo["calls_per_s_per_session"] == pytest.approx((48 / 2896.5374710157143 - 48 / 2996.104567846076) / 0.031)
    assert c["points"]["pin2700"]["same_as"] == "default"
    assert c["points"]["lowduty-pin2700"]["same_as"] == "lowduty"
    # the committed cache is this function's output, except the points bring-up's replica runs replaced
    # (source "planned.py replica", README "Before the seal"), which must carry their corpus's sha256
    with open(PL.CACHE) as f:
        cache = json.load(f)
    rec = json.loads(json.dumps(c))
    for name, point in cache["points"].items():
        if point.get("source") == "planned.py replica":
            assert len(point["corpus_sha256"]) == 64 and point["warmups"], name
        else:
            assert point == rec["points"][name], name
    assert set(rec["points"]) <= set(cache["points"])


def test_replica_entry_from_a_probe(monkeypatch):
    """The bring-up path: resource.py's probe and arm demand, one entry per (warm-up, seed)."""
    calls = []

    def fake_probe(corpus, warmup_s, window_s, n_probe, seed, plan=None):
        calls.append((corpus, warmup_s, window_s, n_probe, seed))
        return {"seed": seed}

    def fake_demand(probe_, arm, params):
        s = probe_["seed"]
        return {"e24-resident": {"cores_per_session": 0.01 * s, "calls_per_s_per_session": 0.02 * s,
                                 "life_calls_per_s_per_session": 0.0},
                "e24-lease": {"cores_per_session": 0.0, "calls_per_s_per_session": 0.02 * s,
                              "life_calls_per_s_per_session": 0.003 * s}}[arm]

    monkeypatch.setattr(PL, "_resource", lambda: type("R", (), {"probe": staticmethod(fake_probe),
                                                                 "arm_demand": staticmethod(fake_demand),
                                                                 "WINDOW_S": 900.0, "load_params": lambda p: {},
                                                                 "PARAMS": "x"}))
    e = PL.replica("c.jsonl", [3600, 7200], [1, 2], n_probe=256)
    assert sorted(e["warmups"]) == ["3600", "7200"] and sorted(e["warmups"]["3600"]) == ["1", "2"]
    assert e["warmups"]["7200"]["2"] == {"cores_per_session": 0.02, "calls_per_s_per_session": 0.04,
                                         "lease_cold_per_s_per_session": 0.006}
    assert (("c.jsonl", 3600, 900.0, 256, 1) in calls) and len(calls) == 4


def test_in_sample_report_on_e24():
    rows = F.load_rows()
    assert len(rows) == 71
    params = F.fit(F.attach_planned(rows, PL.load()))
    held = [r for r in rows if F.has_residency(r)]
    assert len(held) == 7  # the 5 N*-info and 2 N*-pwr rungs
    assert params["clock"]["rows"] == params["occupancy"]["rows"] == 45 - 7
    assert params["sharing"]["rows"] == 26
    out = P.predict(params, "default", "e24-resident", AB, FULL)
    lo, hi = out["range"]
    assert lo in AB and hi in AB and lo <= hi
    assert set(out) >= {"n_star", "range", "label", "n_mem"}


def test_h_cell_is_marked_as_the_h_extensions_starting_point():
    """Final review Minor 5: M's base file carries cells.H, but H is scored from its own extension file (ruling R26);
    the base file's H cell says it is that extension's starting point."""
    with open(os.path.join(HERE, "predictions-M.json")) as f:
        m = json.load(f)
    for arm, x in m["cells"]["H"].items():
        assert "starting point" in x.get("role", "") and "extension" in x["role"], (arm, x)
    assert not any("role" in x for c in ("D", "Cp") for x in m["cells"][c].values())
    assert P.H_ROLE == m["cells"]["H"]["host"]["role"]


# --- M's extensions (SPEC §7, ruling R26) -----------------------------------------------------------------------------

BASE_SHA256 = "8a76e649c4ca6cc9de6264143cf4989716a7f1cbbbf47967c3756133bb539f77"  # predictions-M.json, M as sealed
SMT_OFF = dict(FULL, pin_mhz=2700, smt=False, smt_off=True)


def test_smt_off_extension_form():
    """X1off: the sharing term at 48 logical CPUs (SMT_OFF_FORM): occupancy = (a busy + b calls) / 48 single-thread
    cores, clock ratio 1 at the pin, A''s g0, s and knee unchanged."""
    pr, cache = params_true(), flat_cache()
    rate = P.planned_rate("pin2700", "e24-resident", SMT_OFF, cache)
    for n in (384, 448, 512):
        st = P.state(pr, n, rate, SMT_OFF)
        occ = min(48.0, TRUE["a"] * n * rate["busy"] + TRUE["b"] * n * rate["calls_s"]) / 48.0
        assert st["ratio"] == 1.0 and st["occ"] == pytest.approx(occ)
        assert st["p95"] == pytest.approx(1.0 + g_true(occ))
    off = P.predict(pr, "pin2700", "e24-resident", [384, 448, 512], SMT_OFF, planned=cache)
    on = P.predict(pr, "pin2700", "e24-resident", [384, 448, 512], dict(FULL, pin_mhz=2700), planned=cache)
    assert off["n_star"] == pytest.approx(on["n_star"])  # the hypothesis X1 tests: no change without a sibling
    assert [s["p95"] for s in off["curve"]] == pytest.approx([s["p95"] for s in on["curve"]])


def test_smt_off_extension_needs_its_flag_a_pin_and_48_cpus():
    pr, cache = params_true(), flat_cache()
    with pytest.raises(P.NotSealed):
        P.predict(pr, "pin2700", "e24-resident", AB, dict(FULL, pin_mhz=2700, smt=False), planned=cache)
    for bad in (dict(SMT_OFF, pin_mhz=None), dict(SMT_OFF, smt=True), dict(SMT_OFF, cores=96)):
        with pytest.raises(ValueError, match="X1off"):
            P.predict(pr, "pin2700", "e24-resident", AB, bad, planned=cache)


def test_shipped_predictions_unchanged_and_extensions_are_the_scripts_output(tmp_path):
    """predict.py regenerates the sealed base file byte for byte (its sha256 is M.sha256) and the two extension files
    as committed; each extension names the base file's sha256."""
    out = tmp_path / "predictions-M.json"
    assert P.main(["--out", str(out), "--ext-dir", str(tmp_path)]) == 0
    base = os.path.join(HERE, "predictions-M.json")
    with open(base, "rb") as f:
        committed = f.read()
    assert out.read_bytes() == committed
    assert __import__("hashlib").sha256(committed).hexdigest() == BASE_SHA256
    for name, path in P.EXT_FILES.items():
        with open(path, "rb") as f:
            assert (tmp_path / os.path.basename(path)).read_bytes() == f.read(), name
        with open(path) as f:
            x = json.load(f)
        assert x["base"] == {"file": "predictions-M.json", "sha256": BASE_SHA256}
        assert x["extension"] == name
    with open(P.EXT_FILES["X1off"]) as f:
        x1 = json.load(f)
    cell = x1["cells"]["X1off"]["resident-inf"]
    assert sorted(cell["rungs"], key=int) == ["384", "448", "512"] and cell["n_star"] is not None
    assert "encodes the hypothesis X1 tests" in x1["hypothesis"]
    with open(P.EXT_FILES["H"]) as f:
        h = json.load(f)
    with open(base) as f:
        start = json.load(f)["cells"]["H"]["host"]
    assert h["cells"]["H"]["host"] == {k: v for k, v in start.items() if k != "role"}  # the starting point, as is
