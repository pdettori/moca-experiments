import pytest

import score
import sim

HOUR = 3600.0


def doc(policies, per_unit):
    """A sim.py result: per_unit {(user, provider, subagent): [metrics dict per policy]}."""
    units = sorted(per_unit)
    per_pv = {}
    for u, pv, _ in units:
        per_pv.setdefault(pv, {})[u] = 1
    return dict(params={}, sessions=len(units), sessions_per_user={u: 1 for u, _, _ in units},
                sessions_per_provider_user=per_pv, policies=policies,
                units=[list(u) for u in units],
                metrics={m: [[per_unit[u][k].get(m, 0.0) for u in units] for k in range(len(policies))]
                         for m in sim.METRICS})


def m(mib_s=0.0, wakes_user=0, wakes_within=0, user_gaps=10, pen_user_ms=0.0, idle_s=0.0, pen_ms=None,
      wakes_sched=0):
    return dict(span_s=HOUR, mib_s=mib_s, wakes_user=wakes_user, wakes_within=wakes_within, user_gaps=user_gaps,
                pen_user_ms=pen_user_ms, pen_ms=pen_user_ms if pen_ms is None else pen_ms, idle_s=idle_s,
                wakes_sched=wakes_sched)


def test_weights_cap_each_user_at_the_share():
    w = score.weights({"big": 60, "a": 20, "b": 20, "c": 20, "d": 20, "e": 20, "f": 20})
    total = 60 * w["big"] + 120
    assert 60 * w["big"] == pytest.approx(0.15 * total)
    assert all(w[u] == 1.0 for u in "abcdef")
    assert score.weights({"a": 1, "b": 1, "c": 1, "d": 1, "e": 1, "f": 1, "g": 1}) == dict.fromkeys("abcdefg", 1.0)


def test_weights_cap_several_users():
    spu = {"x": 50, "y": 40, **{u: 5 for u in "abcdefghij"}}
    w = score.weights(spu)
    total = sum(n * w[u] for u, n in spu.items())
    assert 50 * w["x"] == pytest.approx(0.15 * total) and 40 * w["y"] == pytest.approx(0.15 * total)


def test_metrics_per_session_hour_and_user_gap():
    r = score.metrics(m(mib_s=100 * HOUR, wakes_user=2, wakes_within=4, user_gaps=10, pen_user_ms=160, idle_s=HOUR,
                        pen_ms=500))
    assert (r["mib"], r["flat_mib"], r["wakes_h"], r["user_wake_rate"], r["added_ms_user_gap"], r["added_ms_h"]) == (
        100, 150, 6, 0.2, 16, 500)
    assert r["added_ms_user_gap_at_2000"] == 400
    # A loop's wakes count against the budget, not as replies meeting a cold start.
    r = score.metrics(m(wakes_user=2, wakes_within=4, wakes_sched=3, user_gaps=10))
    assert (r["wakes_h"], r["sched_h"], r["user_wake_rate"]) == (9, 3, 0.2)


def test_pick_takes_the_least_memory_within_the_budget_and_cap():
    rows = [dict(policy="fixed 30s", mib=10, wakes_h=5, added_ms_user_gap=50),
            dict(policy="fixed 300s", mib=50, wakes_h=1, added_ms_user_gap=10),
            dict(policy="hints idle 300s, after 30", mib=30, wakes_h=2, added_ms_user_gap=30)]
    assert score.pick(rows, 5, "fixed")["policy"] == "fixed 30s"
    assert score.pick(rows, 4, "fixed")["policy"] == "fixed 300s"
    assert score.pick(rows, 5, "fixed", gap_cap_ms=20)["policy"] == "fixed 300s"
    assert score.pick(rows, 2, "hints")["mib"] == 30
    assert score.pick(rows, 0.5, "fixed") is None


def test_frontier_drops_dominated_rows():
    rows = [dict(policy="a", mib=10, wakes_h=5), dict(policy="b", mib=20, wakes_h=6), dict(policy="c", mib=30, wakes_h=1)]
    assert [r["policy"] for r in score.frontier(rows)] == ["a", "c"]


def test_hint_gain_is_against_the_fixed_timeout_at_the_same_idle():
    rows = [dict(policy="fixed 300s", mib=50, wakes_h=1), dict(policy="fixed 60s", mib=20, wakes_h=4),
            dict(policy="hints idle 300s, after 30", mib=40, wakes_h=1.5)]
    g = score.hint_gain(rows)
    assert list(g) == ["300s"] and g["300s"][0]["mem_pct"] == pytest.approx(-20)
    assert g["300s"][0]["wakes_h_delta"] == pytest.approx(0.5)


def test_fragility_is_the_cost_that_breaks_each_cap_and_memory_per_wake():
    rows = [dict(policy="fixed 300s", mib=50, wakes_h=1, user_wake_rate=0.5),
            dict(policy="fixed 60s", mib=20, wakes_h=4, user_wake_rate=0.8)]
    f = {r["policy"]: r for r in score.fragility(rows)}
    assert f["fixed 60s"]["breaks_at_ms"][100] == pytest.approx(125)
    assert f["fixed 60s"]["mib_saved_per_extra_wake_h"] == pytest.approx(10)
    assert f["fixed 300s"]["mib_saved_per_extra_wake_h"] is None


def test_bootstrap_re_picks_in_each_resample_and_is_seeded():
    pols = [sim.fixed(60), sim.fixed(300)]
    per_unit = {("a", "claude", False): [m(10 * HOUR, wakes_within=1), m(50 * HOUR)],
                ("b", "claude", False): [m(10 * HOUR, wakes_within=9), m(50 * HOUR)]}
    d = doc(pols, per_unit)
    boot = score.bootstrap(score.Users(d), [3.0], n=200, seed=1)
    # Only a resample of a alone fits 60 s in the budget: about a quarter of the draws.
    assert set(boot[3.0]) == {"fixed 60s", "fixed 300s"}
    assert 0.15 < boot[3.0]["fixed 60s"] < 0.35
    assert boot == score.bootstrap(score.Users(d), [3.0], n=200, seed=1)
    # The added-wait cap holds in each resample too: 60 s's 100 ms per user gap is over a 50 ms cap.
    pens = {u: [m(10 * HOUR, wakes_within=1, pen_user_ms=1000), m(50 * HOUR)] for u in per_unit}
    assert score.bootstrap(score.Users(doc(pols, pens)), [3.0], n=50, seed=1, gap_cap_ms=50) == {
        3.0: {"fixed 300s": 1.0}}


def test_too_few_users_for_the_cap_get_equal_shares():
    assert score.weights({"a": 10, "b": 30, "c": 20}) == {"a": 2.0, "b": pytest.approx(2 / 3), "c": 1.0}


def test_the_cap_is_re_made_on_each_resample_a_user_drawn_twice_counting_as_two():
    users = ["big"] + list("abcdefg")
    d = doc([sim.fixed(60)], {(u, "claude", False): [m(10 * HOUR)] for u in users})
    U = score.Users(d, counts={"big": 30, **dict.fromkeys("abcdefg", 1)})
    c = [{"big": 2, "g": 0}.get(u, 1) for u in U.users]  # big twice, a-f once, g not drawn
    mult = dict(zip(U.users, U.mult(c)))
    assert mult.pop("big") == pytest.approx(2 * (0.15 * 6 / (1 - 0.15 * 2)) / 30)
    assert mult == {**dict.fromkeys("abcdef", 1.0), "g": 0.0}
    assert U.full()[0, 0] == pytest.approx(HOUR * (7 + 0.15 * 7 / 0.85 / 30))  # span_s, on the full sample
    assert list(score.Users(d).mult(c)) == c  # no counts: no cap


def test_resampled_users_are_the_kept_units_users_only():
    d = doc([sim.fixed(60)], {("a", "claude", False): [m(10 * HOUR)], ("b", "codex", False): [m(10 * HOUR)]})
    assert score.Users(d, keep=lambda u, p, s: p == "claude").users == ["a"]


def test_totals_weight_users_and_filter_units():
    per_unit = {("a", "claude", False): [m(10 * HOUR)], ("a", "codex", False): [m(30 * HOUR)],
                ("b", "claude", True): [m(100 * HOUR)]}
    d = doc([sim.fixed(60)], per_unit)
    t = score.totals(d, 0, {"a": 0.5, "b": 1.0}, keep=lambda u, p, s: not s)
    assert t["mib_s"] == 0.5 * 40 * HOUR


def test_one_provider_alone_scores_without_the_cross_provider_tables(tmp_path):
    pols = [sim.fixed(60), sim.fixed(300)]
    d = doc(pols, {("a", "claude", False): [m(10 * HOUR), m(50 * HOUR)],
                   ("b", "codex", False): [m(20 * HOUR), m(40 * HOUR)]})
    src, out = tmp_path / "run.json", tmp_path / "score.json"
    src.write_text(__import__("json").dumps(d))
    score.main([str(src), "--provider", "claude", "--boot", "0", "--no-cap", "--out", str(out)])
    res = __import__("json").loads(out.read_text())
    assert (res["transfer"], res["by_provider"]) == ({}, {})
    assert next(r for r in res["rows"] if r["policy"] == "fixed 60s")["mib"] == 10


def test_gain_interval_is_the_memory_change_and_a_user_bootstrap():
    pols = [sim.fixed(300), sim.policy(300, after=30)]
    d = doc(pols, {("a", "claude", False): [m(100 * HOUR), m(50 * HOUR)],
                   ("b", "claude", False): [m(100 * HOUR), m(90 * HOUR)]})
    g = score.gain_interval(score.Users(d), "fixed 300s", "hints idle 300s, after 30", n=200, seed=1)
    assert g["mem_pct"] == pytest.approx(-30)
    lo, hi = g["ci95"]
    assert lo == pytest.approx(-50) and hi == pytest.approx(-10)  # a alone, b alone


# ---- the comparisons added after review


def test_the_fixed_frontier_is_interpolated_between_the_bracketing_timeouts():
    rows = [dict(policy="fixed 60s", mib=40.0, wakes_h=4.0), dict(policy="fixed 300s", mib=60.0, wakes_h=2.0),
            dict(policy="hints idle 300s, after 30", mib=1.0, wakes_h=3.0)]
    assert score.fixed_at(rows, 3.0) == 50 and score.fixed_at(rows, 2.0) == 60
    assert score.fixed_at(rows, 5.0) is None  # beyond every fixed timeout


def test_matched_gain_is_against_the_fixed_frontier_at_the_hint_policys_wakes():
    pols = [sim.fixed(60), sim.fixed(300), sim.policy(300, after=30)]
    unit = [m(40 * HOUR, wakes_user=4), m(60 * HOUR, wakes_user=2), m(45 * HOUR, wakes_user=3, wakes_within=0)]
    unit[2]["wakes_user"], unit[2]["user_gaps"] = 2, 4  # 3 wakes/h, 2 of them in its 4 user gaps
    unit[2]["wakes_within"] = 1
    d = doc(pols, {("a", "claude", False): unit, ("b", "claude", False): unit})
    g = score.matched_gain(score.Users(d), "hints idle 300s, after 30", n=20, seed=1)
    assert (g["wakes_h"], g["mem_pct"]) == (3.0, pytest.approx(-10))  # 45 MiB against 50 at 3 wakes/h
    assert g["ci95"] == [pytest.approx(-10), pytest.approx(-10)]
    # Replies meeting a cold start at the same wake rate: 0.5 against the fixed frontier's 0.3 (0.4 and 0.2).
    assert (g["user_wake_rate"], g["fixed_user_wake_rate"]) == (0.5, pytest.approx(0.3))
    assert g["bracket"] == ["fixed 60s", "fixed 300s"]


def test_budget_gain_re_picks_and_scores_out_of_bag():
    pols = [sim.fixed(300), sim.policy(300, after=30)]
    # a's hint policy saves and stays in budget; b's goes over it, so a pick made on a alone fails on b.
    d = doc(pols, {("a", "claude", False): [m(100 * HOUR, wakes_within=1), m(50 * HOUR, wakes_within=1)],
                   ("b", "claude", False): [m(100 * HOUR, wakes_within=1), m(90 * HOUR, wakes_within=9)]})
    g = score.budget_gain(score.Users(d), [2.0], n=200, seed=1)[2.0]
    assert (g["fixed"], g["hints"], g["mem_pct"]) == ("fixed 300s", None, None)  # together, over budget
    assert (g["oob_within_budget"], g["share_10pct"]) == (0.0, 1.0)  # a pick on a alone is over budget on b
    assert g["range95"] == [pytest.approx(-50), pytest.approx(-50)]  # only a resample of a alone fits


def test_budget_gain_out_of_bag_scores_the_users_left_out_against_their_own_fixed():
    pols = [sim.fixed(300), sim.policy(300, after=30)]
    # Both in budget: a saves 50%, b 5%, and their fixed memory differs.
    d = doc(pols, {("a", "claude", False): [m(100 * HOUR, wakes_within=1), m(50 * HOUR, wakes_within=1)],
                   ("b", "claude", False): [m(200 * HOUR, wakes_within=1), m(190 * HOUR, wakes_within=1)]})
    g = score.budget_gain(score.Users(d), [2.0], n=400, seed=1)[2.0]
    assert g["oob_range95"] == [pytest.approx(-50), pytest.approx(-5)]  # a left out, or b, each against its own
    assert 0.5 < g["share_10pct"] < 1  # b alone saves under 10%
    assert g["oob_within_budget"] == 1.0


def test_per_user_best_counts_each_users_own_pick():
    pols = [sim.fixed(60), sim.fixed(300)]
    d = doc(pols, {("a", "claude", False): [m(10 * HOUR, wakes_within=1), m(50 * HOUR)],
                   ("b", "codex", False): [m(10 * HOUR, wakes_within=9), m(50 * HOUR)]})
    assert score.per_user_best(d, 3.0) == {"fixed 60s": 1, "fixed 300s": 1}


def test_transfer_interval_resamples_each_provider_on_its_own():
    pols = [sim.fixed(60), sim.fixed(300)]
    d = doc(pols, {("a", "claude", False): [m(10 * HOUR, wakes_within=9), m(80 * HOUR)],
                   ("b", "codex", False): [m(10 * HOUR, wakes_within=1), m(50 * HOUR)],
                   ("c", "codex", False): [m(10 * HOUR, wakes_within=1), m(50 * HOUR)]})
    t = score.transfer_interval(d, 3.0, n=20, seed=1)
    # Claude picks 300 s; on Codex's users it holds 50 MiB against their own pick's 10.
    assert t["mem_pct"] == pytest.approx(400) and t["ci95"] == [pytest.approx(400), pytest.approx(400)]
    assert t["users"] == {"claude": 1, "codex": 2} and t["share_zero"] == 0.0
    # Where both pick the same timeout, the cost is exactly 0.
    d["metrics"]["wakes_within"][0][0] = 1
    assert score.transfer_interval(d, 3.0, n=20, seed=1)["share_zero"] == 1.0


def test_decision_3_is_the_best_hint_policy_at_the_default_within_the_budget():
    pols = [sim.fixed(300), sim.policy(300, after=30), sim.policy(300, after=60), sim.policy(600, after=30)]
    unit = [m(100 * HOUR, wakes_user=1), m(80 * HOUR, wakes_user=2, user_gaps=10),
            m(85 * HOUR, wakes_user=3), m(50 * HOUR, wakes_user=1)]  # over budget; idle 600 s is not the default
    unit[1]["wakes_user"], unit[1]["wakes_within"] = 1, 1
    d = doc(pols, {(u, "claude", False): unit for u in "ab"})
    r = score.decision3(score.Users(d), 300, 2.0, cap=100, n=50, seed=1)
    assert (r["hints"], r["mem_pct"], r["mib"]) == ("hints idle 300s, after 30", pytest.approx(-20), -20)
    assert (r["hint_wakes_h"], r["fixed_wakes_h"]) == (2, 1)
    assert r["breaks_cap_at_ms"] == pytest.approx(1000)  # 100 ms over 0.1 replies meeting a cold start
    assert r["range95"] == [pytest.approx(-20)] * 2 and r["saving_lower_bound_pct"] == pytest.approx(20)
    assert r["clears_10pct"] and r["share_10pct"] == 1.0
    # b saves 5%: the saving's lower bound is the range's upper end, a resample of b alone.
    d["metrics"]["mib_s"][1][1] = 95 * HOUR
    r = score.decision3(score.Users(d), 300, 2.0, cap=100, n=200, seed=1)
    assert r["saving_lower_bound_pct"] == pytest.approx(5) and not r["clears_10pct"]
    over = score.decision3(score.Users(d), 300, 1.0, n=10, seed=1)
    assert (over["hints"], over["none_share"]) == (None, 1.0)


def _res(pick_s, mib, boot):
    row = dict(policy="fixed %ds" % pick_s, mib=mib)
    return dict(picks={2.0: {"fixed": row}}, rows=[row, dict(policy="fixed 300s", mib=100.0)],
                bootstrap={2.0: {row["policy"]: boot}})


def test_the_rule_changes_the_default_only_if_every_criterion_holds():
    v = score.verdict(_res(180, 85.0, 0.9), _res(150, 0, 0), _res(210, 0, 0))
    assert (v["change_default"], v["default"], v["failed"]) == (True, "fixed 180s", [])
    v = score.verdict(_res(270, 96.0, 0.9), _res(270, 0, 0), _res(300, 0, 0))
    assert (v["change_default"], v["failed"]) == (False, ["3_saves_10pct"])
    v = score.verdict(_res(180, 85.0, 0.7), _res(600, 0, 0), _res(180, 0, 0))
    assert v["failed"] == ["4_boot_80pct", "4_rule_a_h1800_near"] and v["default"] == "fixed 300s"
    assert score.verdict(_res(90, 50.0, 0.9), _res(90, 0, 0), _res(90, 0, 0))["failed"] == ["2_at_least_120s"]


def test_a_provider_alone_is_capped_over_its_own_users(tmp_path):
    pols = [sim.fixed(300)]
    users = ["c%d" % i for i in range(30)] + ["k%d" % i for i in range(9)] + ["x"]
    d = doc(pols, {(u, "claude" if u.startswith("c") else "codex", False): [m(10 * HOUR)] for u in users})
    # x: 5 of all 44 sessions (11%, under the cap), but 5 of codex's 14 (36%, over it)
    d["sessions_per_user"]["x"] = d["sessions_per_provider_user"]["codex"]["x"] = 5
    src, out = tmp_path / "run.json", tmp_path / "score.json"
    src.write_text(__import__("json").dumps(d))
    score.main([str(src), "--provider", "codex", "--boot", "0", "--out", str(out)])
    res = __import__("json").loads(out.read_text())
    assert list(res["weights"]) == ["x"]
    assert res["heaviest_share"] == {"1": pytest.approx(5 / 14), "5": pytest.approx(9 / 14)}  # of codex's sessions
