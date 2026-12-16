"""Tests for analysis/verdict.py (pytest), on synthetic cell summaries."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import verdict as V  # noqa: E402


def c(own=None, net=None, F=None, Fp=None, Ft=None, Ftp=None, S=None, failed=0, cont=0, share=0.0):
    return {"failed": failed, "contamination": cont, "fault_share": share,
            "before_F_own_mib": {"median": own}, "before_F_net_mib": {"median": net if net is not None else own},
            "F_ms": {"median": F, "p95": Fp}, "F_total_ms": {"median": Ft if Ft is not None else F,
                                                              "p95": Ftp if Ftp is not None else Fp},
            "S_ms": {"median": S, "p95": S}}


def full(zram_net=30.0, zram_short=40.0, zram_short_p95=100.0, zram_short_t0=40.0):
    S = {}
    lat = {"py_short": (7.0, 9.0, 90.0, 120.0), "py_import": (460.0, 480.0, 775.0, 820.0), "py_grep": (110, 120, 300, 320)}
    own = {"py_short": 34.0, "py_import": 72.0, "py_grep": 49.0}
    for cls, (lf, lp, sf, sp) in lat.items():
        S[f"sbx/t0/{cls}"] = c(F=sf, Fp=sp)
        for t in (0, 5, 35):
            S[f"lease/t{t}/{cls}"] = c(own=own[cls], F=lf, Fp=lp, S=lf)
            zt = (zram_short if t else zram_short_t0) if cls == "py_short" else 560.0
            ztp = zram_short_p95 if cls == "py_short" else 700.0
            zn = zram_net if cls == "py_import" else own[cls] * 0.4
            S[f"lease-zram/t{t}/{cls}"] = c(own=10, net=zn, F=zt - 3, Ft=zt, Ftp=ztp, S=lf + 1)
        S[f"lease-pause/t35/{cls}"] = c(own=own[cls] - 1)
        S[f"lease-reclaim-noswap/t35/{cls}"] = c(own=own[cls] * 0.97)
        S[f"lease-dax/t35/{cls}"] = c(own=own[cls] - 5, F=lf)
        S[f"lease-zram-dax/t35/{cls}"] = c(own=8, net=own[cls] * 0.3, Ft=lf + 50)
        S[f"lease-zram-full/t35/{cls}"] = c(own=6, net=own[cls] * 0.42, Ft=lf + 80)
    return S


def test_gate():
    S = full()
    g = V.gate(S)
    assert g["memory"] and g["latency"] and g["passes"] and abs(g["saving_mib"] - 42) < 1e-9
    S["lease-zram/t35/py_import"] = c(own=10, net=60.0, Ft=560, Ftp=700)  # saves 12 MiB: under 15
    assert V.gate(S)["memory"] is False
    S = full()
    S["lease-zram/t35/py_import"] = c(own=10, net=30.0, Ft=800, Ftp=900)  # slower than sbx's 775
    assert V.gate(S)["latency"] is False and V.gate(S)["passes"] is False
    assert V.gate({})["passes"] is None


def test_all_hold():
    r = V.criteria(full())
    assert r["c1"]["holds"] and r["c2"]["holds"] and r["c3"]["holds"]
    assert r["controls"]["pause"]["holds"] and r["controls"]["noswap"]["holds"]
    assert r["decision"].startswith("1, 2 and 3 hold")
    # the midpoint bar: py_short (7 + 90) / 2 = 48.5
    assert r["c2"]["checks"]["py_short/t35"]["median_bar"] == 48.5


def test_c1_needs_the_30_mib_floor_on_py_import():
    # py_import ratio 0.45 (32.4 / 72) but saving 39.6: holds; net 45 -> ratio 0.625 fails
    assert V.c1(full(zram_net=32.4))["holds"]
    assert V.c1(full(zram_net=45.0))["holds"] is False


def test_c1_floor_alone():
    S = full()
    S["lease/t35/py_import"] = c(own=50.0, F=460, Fp=480)
    S["lease-zram/t35/py_import"] = c(own=5, net=24.0, Ft=560, Ftp=700)  # ratio 0.48, saving 26 < 30
    r = V.c1(S)
    assert r["classes"]["py_import"]["ratio"] < 0.5 and r["holds"] is False


def test_c2_median_and_p95_bars():
    r = V.c2(full(zram_short=60.0))  # above 48.5 at every T
    assert r["holds"] is False and r["checks"]["py_short/t35"]["median_ok"] is False
    r = V.c2(full(zram_short_p95=122.5))  # sbx p95 120 + 2 ms floor = 122: fails
    assert r["checks"]["py_short/t35"]["p95_ok"] is False
    r = V.c2(full(zram_short_p95=122.0))
    assert r["checks"]["py_short/t35"]["p95_ok"] is True


def test_decision_rows():
    r = V.criteria(full(zram_short_t0=60.0))  # fails only at T = 0
    assert r["decision"].startswith("1 holds and 2 fails only at T = 0 or 5 s")
    r = V.criteria(full(zram_short=60.0))
    assert r["decision"].startswith("1 holds and 2 fails at T = 35 s")
    r = V.criteria(full(zram_net=50.0))
    assert r["decision"].startswith("1 fails")
    S = full()
    S["lease/t35/py_grep"]["failed"] = 1
    assert V.criteria(S)["c3"]["holds"] is False and V.criteria(S)["decision"].startswith("incomplete")


def test_c3_fault_share():
    S = full()
    S["lease-zram/t5/py_grep"]["fault_share"] = 0.2
    assert V.c3(S)["holds"] is False
    S["lease-zram/t5/py_grep"]["fault_share"] = 0.1
    assert V.c3(S)["holds"] is True


def test_controls_fail():
    S = full()
    S["lease-pause/t35/py_import"] = c(own=60.0)  # returned 12 MiB
    S["lease-reclaim-noswap/t35/py_grep"] = c(own=40.0)  # -18%
    r = V.controls(S)
    assert r["pause"]["holds"] is False and r["noswap"]["holds"] is False


def test_reported_dax_and_s():
    r = V.reported(full())
    d = r["dax"]["py_import"]
    assert abs(d["net_less_than_zram_mib"] - (30.0 - 72 * 0.3)) < 1e-9
    assert r["S_vs_lease"]["py_import/t35"]["zram_S_median"] == 461.0
    assert "py_import/t0" in r["early_T_ratio"] and "py_import/t35" not in r["early_T_ratio"]


def test_reported_full_reclaim():
    r = V.reported(full())
    f = r["full_reclaim"]["py_import"]
    assert f["full_F_total_median"] == 540.0 and f["zram_F_total_median"] == 560.0


def test_predictions_on_the_synthetic_run():
    P = V.criteria(full())["predictions"]
    assert P["P1"]["holds"] and P["P2"]["holds"] and P["P7"]["holds"]
    # py_import ratio 30/72 = 0.417, saving 42; py_grep 0.4
    assert P["P3"]["holds"] is True
    assert P["P5a"]["holds"] is False  # 560 ms in the synthetic run
    assert P["P5b"]["holds"] is False  # criterion 2 holds there
    assert P["P5c"]["holds"] is True   # py_short 40 ms
    assert P["P8"]["holds"] is True    # zram-dax lf + 50 = 510 ms against zram 560 ms
