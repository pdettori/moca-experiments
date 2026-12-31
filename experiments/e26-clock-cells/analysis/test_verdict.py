"""Tests for verdict.py: E26 SPEC §4.1's reading across seeds, the range, the chain's next action and §6.1's age
check."""
import datetime
import io
import json
import os
import sys
from contextlib import redirect_stderr, redirect_stdout

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import verdict as V  # noqa: E402

CP = [768, 1024, 1280, 1536, 1792, 2048, 2560, 3072]
TA = [160, 192, 256, 320]
BASE = {"class_medians": {}, "global_median_ms": 0}  # m_class 0: slowdown = observed / planned
T0 = 1_800_000_000
BASE_PATH = "/srv/e15/runs/lowduty/arm/N1/baseline.json"  # the live N = 1 path; the rung dir holds its copy
NONTAIL_OK = {"no_failures": True, "no_refusals": True, "pace": True, "short_added": True}


def r(reading, *seeds, age=None):
    out = {"reading": reading, "seeds": list(seeds)}
    if age is not None:
        out["age"] = age
    return out


def jdump(obj, *parts):
    with open(os.path.join(*parts), "w") as f:
        json.dump(obj, f)


def jlines(rows, *parts):
    with open(os.path.join(*parts), "w") as f:
        f.writelines(json.dumps(x) + "\n" for x in rows)


def seed_dir(root, name, slow=1.0, traces=4, rules=None, rig_error=None, arm="e24-sbx", seed=1, base=BASE):
    """A judged rung dir: `traces` traces of 30 long build calls at slowdown `slow`, E24's verdict file with the
    rules given (default: every non-tail rule passes) and rig_error."""
    d = os.path.join(str(root), name)
    os.makedirs(d, exist_ok=True)
    if not os.path.exists(os.path.join(d, "params.json")):  # an age_dir keeps its own
        jdump({"arm": arm, "n": 768, "seed": seed, "warmup_s": 100, "window_s": 300,
               "baseline_path": BASE_PATH}, d, "params.json")
    jdump(base, d, "baseline.json")
    jdump({"conditions": {"no_failures": True, "no_refusals": True, "pace": True}}, d, "record.json")
    jlines([{"session": "s%d" % t, "trace": "t%d" % t, "class": "build", "planned_dur_ms": 2000, "tail_ms": 0,
             "observed_ms": 2000 * slow, "status": "ok", "in_window": True}
            for t in range(traces) for _ in range(30)], d, "calls.jsonl")
    rules = dict(NONTAIL_OK, **(rules or {}))
    rules["tail_slowdown"] = slow <= 1.25
    jdump({"holds": None if rig_error else all(rules.values()), "rule": {"rules": rules}, "rig_error": rig_error,
           "label": None, "guard": {"ok": rig_error is None}}, d, "e24-verdict.json")
    return d


# --- next_action: the seed policy ----------------------------------------------------------------------------------

def test_hold_on_one_seed_that_sets_bottom_asks_for_two_more():
    rd = {768: r("hold", 1), 1024: r("fail", 1)}
    assert V.next_action(rd, CP, 768) == {"do": "seed", "n": 768, "seed": 2}
    rd[768] = r("hold", 1, 2)
    assert V.next_action(rd, CP, 768) == {"do": "seed", "n": 768, "seed": 3}
    rd[768] = r("hold", 1, 2, 3)
    assert V.next_action(rd, CP, 768)["do"] == "stop"


def test_hold_that_does_not_set_bottom_climbs_on_one_seed():
    assert V.next_action({768: r("hold", 1)}, CP, 768) == {"do": "rung", "n": 1024, "seed": 1}
    rd = {768: r("hold", 1), 1024: r("hold", 1), 1280: r("fail", 1)}
    assert V.next_action(rd, CP, 768) == {"do": "seed", "n": 1024, "seed": 2}  # 768 is not the bottom


def test_bottom_that_turns_noise_moves_the_bottom_down():
    rd = {768: r("hold", 1), 1024: r("within noise", 1, 2, 3), 1280: r("fail", 1)}
    assert V.next_action(rd, CP, 768) == {"do": "seed", "n": 768, "seed": 2}


def test_top_of_ladder_hold_sets_bottom():
    rd = {n: r("hold", 1) for n in CP}
    assert V.next_action(rd, CP, 768) == {"do": "seed", "n": 3072, "seed": 2}
    rd[3072] = r("hold", 1, 2, 3)
    assert V.next_action(rd, CP, 768)["do"] == "stop"


def test_within_noise_asks_for_more_seeds_up_to_three():
    assert V.next_action({768: r("within noise", 1)}, CP, 768) == {"do": "seed", "n": 768, "seed": 2}
    assert V.next_action({768: r("within noise", 1, 2)}, CP, 768) == {"do": "seed", "n": 768, "seed": 3}
    assert V.next_action({768: r("within noise", 1, 2, 3)}, CP, 768) == {"do": "rung", "n": 1024, "seed": 1}


def test_fail_stops_and_labels_first_fail():
    assert V.ladder_range({768: "hold", 1024: "within noise", 1280: "fail"}) == {"lo": 768, "hi": 1024,
                                                                                 "labelled": 1280}
    assert V.ladder_range({768: "hold", 1024: "hold"}) == {"lo": 1024, "hi": 1024, "labelled": None}
    assert V.ladder_range({768: "fail"}) == {"lo": None, "hi": None, "labelled": 768}
    assert V.ladder_range({768: "within noise", 1024: "fail", 1280: "hold"}) == {"lo": None, "hi": 768,
                                                                                 "labelled": 1024}
    assert V.ladder_range({768: "hold", 1024: "unread", 1280: "hold"}) == {"lo": 768, "hi": 768, "labelled": None}
    rd = {768: r("hold", 1, 2, 3), 1024: r("within noise", 1, 2, 3), 1280: r("fail", 1)}
    assert V.next_action(rd, CP, 768)["do"] == "stop"


def test_start_rung_failing_steps_down():
    assert V.next_action({1024: r("fail", 1)}, CP, 1024) == {"do": "rung", "n": 768, "seed": 1}
    stop = V.next_action({768: r("fail", 1), 1024: r("fail", 1)}, CP, 1024)
    assert stop["do"] == "stop"  # the ladder's first rung fails: below the ladder


def test_noise_then_fail_with_no_hold_steps_down_once():
    """Final review Minor 4: the lowest run rung reads within noise on 3 seeds and the next fail, no hold: one step
    down below the start, seed 1; then, still no hold, a stop with lo None and the reason."""
    rd = {1024: r("within noise", 1, 2, 3), 1280: r("fail", 1)}
    assert V.next_action(rd, CP, 1024) == {"do": "rung", "n": 768, "seed": 1}
    rd[768] = r("hold", 1)  # the step-down holds: it is the bottom, and gets seeds 2 and 3
    assert V.next_action(rd, CP, 1024) == {"do": "seed", "n": 768, "seed": 2}
    rd[768] = r("within noise", 1, 2, 3)  # still no hold: stop once, never a second step down
    stop = V.next_action(rd, CP, 1024)
    assert stop["do"] == "stop" and "no rung holds" in stop["why"] and "once" in stop["why"], stop
    assert V.ladder_range({n: x["reading"] for n, x in rd.items()})["lo"] is None
    # once only: from a start higher up, the stepped-down rung reads within noise too: a stop, not a second step
    rd = {1280: r("within noise", 1, 2, 3), 1536: r("fail", 1)}
    assert V.next_action(rd, CP, 1280) == {"do": "rung", "n": 1024, "seed": 1}
    rd[1024] = r("within noise", 1, 2, 3)
    stop = V.next_action(rd, CP, 1280)
    assert stop["do"] == "stop" and "stepped down once" in stop["why"], stop
    # the start is the ladder's first rung: nothing to step down to
    stop = V.next_action({768: r("within noise", 1, 2, 3), 1024: r("fail", 1)}, CP, 768)
    assert stop["do"] == "stop" and "no rung holds" in stop["why"] and "first rung" in stop["why"], stop


def test_step_down_below_the_start_happens_once_in_total():
    """The PR's open item: a within-noise start steps down once; a fail at the stepped rung then stops (lo None),
    never a second step down, and the reason says what was read."""
    rd = {1280: r("within noise", 1, 2, 3), 1536: r("fail", 1)}
    assert V.next_action(rd, CP, 1280) == {"do": "rung", "n": 1024, "seed": 1}
    rd[1024] = r("fail", 1)
    stop = V.next_action(rd, CP, 1280)
    assert stop["do"] == "stop", stop
    assert stop["why"] == ("no rung holds below the first fail 1024 (stepped down once below the start 1280: "
                           "1024 reads fail on 1 seed, 1280 reads within noise on 3 seeds, 1536 reads fail on 1 seed)"
                           ": the range has no bottom"), stop
    assert V.ladder_range({n: x["reading"] for n, x in rd.items()})["lo"] is None


def test_failing_start_keeps_stepping_down():
    """Coordinator's correction: a failing start steps down one rung at a time until a rung holds or the ladder's
    bottom (E24's rule), so a sealed range set too high still finds N_max; only the noise step is limited to one."""
    rd = {1280: r("fail", 1)}
    assert V.next_action(rd, CP, 1280) == {"do": "rung", "n": 1024, "seed": 1}
    rd[1024] = r("fail", 1)
    assert V.next_action(rd, CP, 1280) == {"do": "rung", "n": 768, "seed": 1}
    rd[768] = r("hold", 1)  # the bottom: seeds 2 and 3, then decided
    assert V.next_action(rd, CP, 1280) == {"do": "seed", "n": 768, "seed": 2}
    rd[768] = r("hold", 1, 2, 3)
    assert V.next_action(rd, CP, 1280) == {"do": "stop", "n": None, "seed": None, "why": "decided"}
    assert V.ladder_range({n: x["reading"] for n, x in rd.items()}) == {"lo": 768, "hi": 768, "labelled": 1024}
    rd[768] = r("fail", 1)  # down to the ladder's bottom: a stop, the reason as read
    stop = V.next_action(rd, CP, 1280)
    assert stop["do"] == "stop" and "stepped down from the start 1280 to the ladder's first rung" in stop["why"], stop
    # a failing start's step reaching a within-noise rung still gets the noise step, once
    rd = {1280: r("fail", 1), 1024: r("within noise", 1, 2, 3)}
    assert V.next_action(rd, CP, 1280) == {"do": "rung", "n": 768, "seed": 1}
    rd[768] = r("fail", 1)
    stop = V.next_action(rd, CP, 1280)
    assert stop["do"] == "stop" and "stepped down once below the start 1280" in stop["why"], stop


def test_unread_rung_halts():
    out = V.next_action({768: r("unread", 1)}, CP, 768)
    assert out["do"] == "halt" and out["n"] == 768


def test_t_seeds_are_7_8_9():
    assert V.next_action({}, TA, 160, part="T") == {"do": "rung", "n": 160, "seed": 7}
    assert V.next_action({160: r("hold", 7)}, TA, 160, part="T") == {"do": "seed", "n": 160, "seed": 8}
    assert V.next_action({160: r("hold", 7, 8)}, TA, 160, part="T") == {"do": "seed", "n": 160, "seed": 9}
    rd = {160: r("hold", 7, 8, 9)}
    assert V.next_action(rd, TA, 160, part="T") == {"do": "rung", "n": 192, "seed": 7}
    rd[192] = r("fail", 7, 8, 9)  # a fail does not end T: 256 is still run on all three seeds
    assert V.next_action(rd, TA, 160, part="T") == {"do": "rung", "n": 256, "seed": 7}
    rd[256] = r("within noise", 7, 8, 9)
    assert V.next_action(rd, TA, 160, part="T") == {"do": "rung", "n": 320, "seed": 7}
    rd[320] = r("hold", 7, 8, 9)
    assert V.next_action(rd, TA, 160, part="T")["do"] == "stop"
    rd = {160: r("hold", 7, 8, 9), 192: r("hold", 7, 8, 9), 256: r("fail", 7, 8, 9)}
    assert V.next_action(rd, TA, 160, part="T")["do"] == "stop"  # 320 only when 256 does not fail


def test_seed_lists():
    assert V.seeds_for("T") == [7, 8, 9]
    assert V.seeds_for("Cp") == V.seeds_for("D") == V.seeds_for(None) == [1, 2, 3]


# --- rung_reading ----------------------------------------------------------------------------------------------------

def test_rung_reading_pools_seeds(tmp_path):
    ds = [seed_dir(tmp_path, "N768", 1.0, seed=1), seed_dir(tmp_path, "N768-s2", 1.1, seed=2)]
    out = V.rung_reading(ds)
    assert out["reading"] == "hold" and out["seeds"] == [1, 2] and out["nontail_fail_seeds"] == []
    assert out["cluster"]["clusters"] == 8
    assert V.rung_reading([seed_dir(tmp_path, "N1024", 2.0)])["reading"] == "fail"


def test_majority_nontail_fail_reads_fail(tmp_path):
    ds = [seed_dir(tmp_path, "N768", 1.0, seed=1, rules={"no_refusals": False}),
          seed_dir(tmp_path, "N768-s2", 1.0, seed=2, rules={"pace": False}),
          seed_dir(tmp_path, "N768-s3", 1.0, seed=3)]
    out = V.rung_reading(ds)
    assert out["reading"] == "fail" and out["nontail_fail_seeds"] == [1, 2]
    assert out["cluster"]["reading"] == "hold"
    one = V.rung_reading(ds[1:])  # one of two: not most
    assert one["reading"] == "hold" and one["nontail_fail_seeds"] == [2]


def test_rung_reading_unread_without_trace(tmp_path):
    d = seed_dir(tmp_path, "N768", 1.0)
    with open(os.path.join(d, "calls.jsonl")) as f:
        rows = [json.loads(x) for x in f]
    jlines([{k: v for k, v in x.items() if k != "trace"} for x in rows], d, "calls.jsonl")
    out = V.rung_reading([d])
    assert out["reading"] == "unread" and out["cluster"] is None


def test_guard_error_is_rig_error(tmp_path):
    ok = seed_dir(tmp_path, "N768", 1.0, arm="e24-resident")
    bad = seed_dir(tmp_path, "N768-s2", 1.0, arm="e24-resident", seed=2,
                   rig_error="resident guard: lease ends idle=3")
    with pytest.raises(V.RigError, match="resident guard"):
        V.rung_reading([ok, bad])
    assert V.RigError is V.judge.RigError


def test_missing_verdict_is_rig_error(tmp_path):
    d = seed_dir(tmp_path, "N768", 1.0)
    os.remove(os.path.join(d, "e24-verdict.json"))
    with pytest.raises(V.RigError):
        V.rung_reading([d])


def test_seeds_on_different_baselines_is_rig_error(tmp_path):
    ds = [seed_dir(tmp_path, "N768", 1.0), seed_dir(tmp_path, "N768-s2", 1.0, seed=2,
                                                    base={"class_medians": {}, "global_median_ms": 50})]
    with pytest.raises(V.RigError, match="baseline"):
        V.rung_reading(ds)


# --- age_check (SPEC §6.1) ------------------------------------------------------------------------------------------

def stamp(t):
    return datetime.datetime.fromtimestamp(T0 + t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def age_dir(root, name, vms, warmup=300, window=300):
    """A resident rung dir: vms [(born, end or None)] in rung seconds, each a lease VM (restore, lease start,
    destroy lines; a retired cgroup pool-<i> in restore order, as E17's replay names them), sampled every 10 s from
    0 to the window's end."""
    d = os.path.join(str(root), name)
    os.makedirs(d)
    jdump({"arm": "e24-resident", "n": 3, "warmup_s": warmup, "window_s": window, "baseline_path": BASE_PATH}, d,
          "params.json")
    ev = []
    for i, (born, end) in enumerate(vms):
        ev.append((born, 0, "restore phases id=vm-%d prep_us=1 wsimg_us=1 spawn_us=1" % i))
        ev.append((born, 1, 'lease start workspace_key="k%d" vm=vm-%d mode=lease' % (i, i)))
        if end is not None:
            ev.append((end, 2, "destroy phases id=vm-%d kill_us=1" % i))
    with open(os.path.join(d, "worker.log"), "w") as f:
        f.write("microvm-worker: attached, serving execs\n")
        f.writelines("%s vmpool: %s\n" % (stamp(t), m) for t, _, m in sorted(ev))
    rows = []
    for t in range(0, warmup + window + 1, 10):
        mem = {"pool-%d" % i: 100 << 20 for i, (b, e) in enumerate(vms) if b < t and (e is None or t < e)}
        rows.append({"t": float(t), "ts": float(T0 + t), "vm_mem": mem})
    jlines(rows, d, "samples.jsonl")
    return d


def flat_vms(warmup=300, window=300):
    """Three live VMs at any time, each living 90 s, one born every 30 s: a stationary age distribution."""
    return [(b, b + 90) for b in range(-95, warmup + window, 30)]


def grow_vms(warmup=300):
    """Three VMs born 600 s before the window and never destroyed: their ages rise about 30% across it."""
    return [(warmup - 600, None)] * 3


def test_age_check_stationary_and_growing(tmp_path):
    flat = V.age_check(age_dir(tmp_path, "flat", flat_vms()))
    assert flat["valid"] is True, flat
    a = flat["median_age_s"]
    assert len(a) == 3 and abs(a[2] - a[0]) < 0.1 * a[0]
    grow = V.age_check(age_dir(tmp_path, "grow", grow_vms()))
    assert grow["valid"] is False, grow
    first, _, last = grow["median_age_s"]
    assert 1.25 < last / first < 1.35  # ages rise about 30% across the window

    # next_action: one re-run at double the warm-up, then a halt on a second failure
    rd = {768: r("hold", 1, age={1: [False]})}
    assert V.next_action(rd, CP, 768) == {"do": "rerun", "n": 768, "seed": 1, "warmup_x": 2, "tag": "w2"}
    rd = {768: r("hold", 1, age={1: [False, True]})}
    assert V.next_action(rd, CP, 768) == {"do": "rung", "n": 1024, "seed": 1}
    rd = {768: r("hold", 1, age={1: [False, False]})}
    assert V.next_action(rd, CP, 768)["do"] == "halt"


def test_age_check_threshold_is_ten_percent():
    assert V.age_valid([100.0, 105.0, 109.9]) is True
    assert V.age_valid([100.0, 105.0, 110.0]) is False
    assert V.age_valid([100.0, 100.0, 89.0]) is False  # a fall counts too


def test_age_check_without_samples_is_not_valid(tmp_path):
    d = age_dir(tmp_path, "none", [(-300, None)])
    os.remove(os.path.join(d, "samples.jsonl"))
    out = V.age_check(d)
    assert out["valid"] is None and out["reason"]


# --- the CLI ---------------------------------------------------------------------------------------------------------

def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = V.main([str(a) for a in argv])
    return rc, out.getvalue(), err.getvalue()


def test_cli_next_and_range(tmp_path):
    arm = tmp_path / "e24-sbx"
    arm.mkdir()
    rc, out, _ = run_cli("next", "Cp", "e24-sbx", arm, *CP)
    assert rc == 0 and json.loads(out) == {"do": "rung", "n": 768, "seed": 1}
    seed_dir(arm, "N768", 1.0)
    seed_dir(arm, "N1024", 2.0)
    rc, out, _ = run_cli("next", "Cp", "e24-sbx", arm, *CP)
    assert rc == 0 and json.loads(out) == {"do": "seed", "n": 768, "seed": 2}
    seed_dir(arm, "N768-s2", 1.0, seed=2)
    seed_dir(arm, "N768-s3", 1.0, seed=3)
    rc, out, _ = run_cli("next", "Cp", "e24-sbx", arm, *CP)
    assert rc == 0 and json.loads(out)["do"] == "stop"
    rc, out, _ = run_cli("range", "Cp", "e24-sbx", arm, *CP)
    assert rc == 0 and json.loads(out) == {"lo": 768, "hi": 768, "labelled": 1024}
    rc, out, _ = run_cli("next", "Cp", "e24-sbx", arm, "--start", 1024, *CP)
    assert rc == 0 and json.loads(out)["do"] == "stop"


def test_cli_tag_and_t_seeds(tmp_path):
    arm = tmp_path / "e24-lease"
    arm.mkdir()
    seed_dir(arm, "N160-s7", 1.0, seed=7)
    seed_dir(arm, "N160-x-s7", 2.0, seed=7)  # another tag's rung: not this part's
    rc, out, _ = run_cli("next", "T", "e24-lease", arm, *TA)
    assert rc == 0 and json.loads(out) == {"do": "seed", "n": 160, "seed": 8}
    rc, out, _ = run_cli("next", "T", "e24-lease", arm, "--tag", "x", *TA)
    assert rc == 0 and json.loads(out) == {"do": "seed", "n": 160, "seed": 8}
    rc, out, _ = run_cli("range", "T", "e24-lease", arm, "--tag", "x", *TA)
    assert json.loads(out)["labelled"] == 160


def test_cli_rig_error_exits_3(tmp_path):
    arm = tmp_path / "e24-resident"
    arm.mkdir()
    seed_dir(arm, "N768", 1.0, arm="e24-resident", rig_error="resident guard: guard blind: no worker stats")
    rc, out, err = run_cli("next", "Cp", "e24-resident", arm, *CP)
    assert rc == 3 and out == "" and "guard blind" in err


def test_cli_age_rerun_dir_replaces_first(tmp_path):
    """A resident rung with a 3600 s warm-up gets the age check: an invalid first run asks for its re-run; the re-run
    (N<n>-w2, double the warm-up) is the seed's counted record when its own check passes."""
    arm = tmp_path / "e24-resident"
    arm.mkdir()
    seed_dir(arm, age_dir(arm, "N768", grow_vms(3600), warmup=3600), 2.0, arm="e24-resident")
    rc, out, _ = run_cli("next", "Cp", "e24-resident", arm, *CP)
    assert rc == 0 and json.loads(out) == {"do": "rerun", "n": 768, "seed": 1, "warmup_x": 2, "tag": "w2"}
    rc, out, _ = run_cli("range", "Cp", "e24-resident", arm, *CP)
    assert json.loads(out) == {"lo": None, "hi": None, "labelled": None}  # the invalid run's fail does not count
    seed_dir(arm, age_dir(arm, "N768-w2", flat_vms(7200), warmup=7200), 1.0, arm="e24-resident")
    rc, out, _ = run_cli("next", "Cp", "e24-resident", arm, *CP)
    assert rc == 0 and json.loads(out) == {"do": "rung", "n": 1024, "seed": 1}
    rc, out, _ = run_cli("range", "Cp", "e24-resident", arm, *CP)
    assert json.loads(out) == {"lo": 768, "hi": 768, "labelled": None}  # the re-run's hold counts, not the first fail


def test_cli_age_second_failure_halts(tmp_path):
    arm = tmp_path / "e24-resident"
    arm.mkdir()
    seed_dir(arm, age_dir(arm, "N768", grow_vms(3600), warmup=3600), arm="e24-resident")
    seed_dir(arm, age_dir(arm, "N768-w2", grow_vms(7200), warmup=7200), arm="e24-resident")
    rc, out, _ = run_cli("next", "Cp", "e24-resident", arm, *CP)
    assert rc == 0 and json.loads(out)["do"] == "halt"


def test_cli_age_check_skipped_below_3600_and_off_resident(tmp_path):
    arm = tmp_path / "e24-resident"
    arm.mkdir()
    seed_dir(arm, age_dir(arm, "N768", grow_vms(1200), warmup=1200), arm="e24-resident")
    rc, out, _ = run_cli("next", "H", "e24-resident", arm, *CP)
    assert rc == 0 and json.loads(out) == {"do": "rung", "n": 1024, "seed": 1}


def test_cli_unreadable_age_check_is_rig_error(tmp_path):
    arm = tmp_path / "e24-resident"
    arm.mkdir()
    d = seed_dir(arm, age_dir(arm, "N768", grow_vms(3600), warmup=3600), arm="e24-resident")
    os.remove(os.path.join(d, "worker.log"))
    rc, out, err = run_cli("next", "Cp", "e24-resident", arm, *CP)
    assert rc == 3 and "age check" in err


# --- fix round 1: rig errors before gating, re-run checks, the drift repeat --------------------------------------------

def set_json(d, name, **kv):
    with open(os.path.join(d, name)) as f:
        obj = json.load(f)
    obj.update(kv)
    jdump(obj, d, name)


def test_cli_guard_error_not_masked_by_age_check(tmp_path):
    """The review probe: a resident guard rig error on a run whose age check fails is still a rig error."""
    for a in ("e24-resident", "e24-lease"):
        arm = tmp_path / a
        arm.mkdir()
        seed_dir(arm, age_dir(arm, "N768", grow_vms(3600), warmup=3600), arm=a,
                 rig_error="resident guard: lease ends idle=3")
        rc, out, err = run_cli("next", "Cp", a, arm, *CP)
        assert rc == 3 and out == "" and "resident guard" in err, (a, rc, out, err)


def test_cli_guard_error_not_masked_by_drift(tmp_path):
    arm = tmp_path / "e24-resident"
    arm.mkdir()
    d = seed_dir(arm, "N768", 1.0, arm="e24-resident", rig_error="resident guard: guard blind: no worker stats")
    set_json(d, "params.json", warmup_s=1200)
    set_json(d, "record.json", repeat_required=True)
    rc, out, err = run_cli("next", "Cp", "e24-resident", arm, *CP)
    assert rc == 3 and "guard blind" in err


def test_cli_lease_gets_the_age_check(tmp_path):
    arm = tmp_path / "e24-lease"
    arm.mkdir()
    seed_dir(arm, age_dir(arm, "N768", grow_vms(3600), warmup=3600), arm="e24-lease")
    rc, out, _ = run_cli("next", "Cp", "e24-lease", arm, *CP)
    assert rc == 0 and json.loads(out) == {"do": "rerun", "n": 768, "seed": 1, "warmup_x": 2, "tag": "w2"}
    sbx = tmp_path / "e24-sbx"
    sbx.mkdir()
    seed_dir(sbx, age_dir(sbx, "N768", grow_vms(3600), warmup=3600), arm="e24-sbx")
    rc, out, _ = run_cli("next", "Cp", "e24-sbx", sbx, *CP)
    assert rc == 0 and json.loads(out) == {"do": "rung", "n": 1024, "seed": 1}  # no age check on sbx


def test_cli_rerun_warmup_must_double(tmp_path):
    arm = tmp_path / "e24-resident"
    arm.mkdir()
    seed_dir(arm, age_dir(arm, "N768", grow_vms(3600), warmup=3600), arm="e24-resident")
    seed_dir(arm, age_dir(arm, "N768-w2", flat_vms(3600), warmup=3600), arm="e24-resident")
    rc, _, err = run_cli("next", "Cp", "e24-resident", arm, *CP)
    assert rc == 3 and "warm-up" in err


def test_cli_seed_in_params_must_match_dir_name(tmp_path):
    arm = tmp_path / "e24-sbx"
    arm.mkdir()
    seed_dir(arm, "N768", 1.0)
    seed_dir(arm, "N768-s2", 1.0, seed=3)
    rc, _, err = run_cli("next", "Cp", "e24-sbx", arm, *CP)
    assert rc == 3 and "seed" in err


def test_incomplete_rerun_halts(tmp_path):
    assert V.next_action({768: {"reading": None, "seeds": [], "incomplete": [1]}}, CP, 768) == {
        "do": "halt", "n": 768, "seed": 1, "why": "incomplete rerun"}
    arm = tmp_path / "e24-resident"
    arm.mkdir()
    seed_dir(arm, age_dir(arm, "N768", grow_vms(3600), warmup=3600), arm="e24-resident")
    os.makedirs(os.path.join(str(arm), "N768-w2"))  # the chain started the re-run; it left no record.json
    rc, out, _ = run_cli("next", "Cp", "e24-resident", arm, *CP)
    assert rc == 0 and json.loads(out) == {"do": "halt", "n": 768, "seed": 1, "why": "incomplete rerun"}


def test_drift_repeat_once_then_counted(tmp_path):
    """R13: a 1200 s rung whose record.json says repeat_required (E15 record.py's footprint drift) is re-run once at
    double the warm-up and K; the repeat counts whatever its own drift."""
    rd = {768: {"reading": None, "seeds": [], "drift": [1]}}
    assert V.next_action(rd, CP, 768) == {"do": "rerun", "n": 768, "seed": 1, "warmup_x": 2, "k_x": 2,
                                          "tag": "repeat"}
    arm = tmp_path / "e24-resident"
    arm.mkdir()
    d = seed_dir(arm, "N768", 2.0, arm="e24-resident")
    set_json(d, "params.json", warmup_s=1200)
    set_json(d, "record.json", repeat_required=True)
    rc, out, _ = run_cli("next", "H", "e24-resident", arm, *CP)
    assert rc == 0 and json.loads(out) == {"do": "rerun", "n": 768, "seed": 1, "warmup_x": 2, "k_x": 2,
                                           "tag": "repeat"}
    rc, out, _ = run_cli("range", "H", "e24-resident", arm, *CP)
    assert json.loads(out) == {"lo": None, "hi": None, "labelled": None}  # the drifting run does not count
    r2 = seed_dir(arm, "N768-repeat", 1.0, arm="e24-resident")
    set_json(r2, "params.json", warmup_s=2400)
    set_json(r2, "record.json", repeat_required=True)  # drifts again: counted all the same
    rc, out, _ = run_cli("next", "H", "e24-resident", arm, *CP)
    assert rc == 0 and json.loads(out) == {"do": "rung", "n": 1024, "seed": 1}
    rc, out, _ = run_cli("range", "H", "e24-resident", arm, *CP)
    assert json.loads(out) == {"lo": 768, "hi": 768, "labelled": None}


def test_drift_not_judged_at_3600(tmp_path):
    """At 3600 s and more the age check replaces the drift repeat (SPEC §6)."""
    arm = tmp_path / "e24-resident"
    arm.mkdir()
    d = seed_dir(arm, age_dir(arm, "N768", flat_vms(3600), warmup=3600), arm="e24-resident")
    set_json(d, "record.json", repeat_required=True)
    rc, out, _ = run_cli("next", "Cp", "e24-resident", arm, *CP)
    assert rc == 0 and json.loads(out) == {"do": "rung", "n": 1024, "seed": 1}
    sbx = tmp_path / "e24-sbx"  # an arm without the age check: the warm-up alone keeps the repeat out
    sbx.mkdir()
    d = seed_dir(sbx, "N768", 1.0)
    set_json(d, "params.json", warmup_s=3600)
    set_json(d, "record.json", repeat_required=True)
    rc, out, _ = run_cli("next", "Cp", "e24-sbx", sbx, *CP)
    assert rc == 0 and json.loads(out) == {"do": "rung", "n": 1024, "seed": 1}


def test_cli_rerun_without_reason_is_rig_error(tmp_path):
    arm = tmp_path / "e24-sbx"
    arm.mkdir()
    seed_dir(arm, "N768", 1.0)
    r2 = seed_dir(arm, "N768-repeat", 1.0)
    set_json(r2, "params.json", warmup_s=200)
    rc, _, err = run_cli("next", "Cp", "e24-sbx", arm, *CP)
    assert rc == 3 and "needed none" in err


def test_cli_age_rerun_of_a_passing_first_run_is_rig_error(tmp_path):
    """Review 5106278076: a -w2 re-run whose first run passed its age check has no reason to exist: a rig error,
    never counted in place of the valid first run."""
    arm = tmp_path / "e24-resident"
    arm.mkdir()
    seed_dir(arm, age_dir(arm, "N768", flat_vms(3600), warmup=3600), 1.0, arm="e24-resident")
    rc, out, _ = run_cli("next", "Cp", "e24-resident", arm, *CP)
    assert rc == 0 and json.loads(out) == {"do": "rung", "n": 1024, "seed": 1}  # the first run passes and counts
    seed_dir(arm, age_dir(arm, "N768-w2", flat_vms(7200), warmup=7200), 2.0, arm="e24-resident")  # a stray re-run
    for cmd in ("next", "range"):
        rc, _, err = run_cli(cmd, "Cp", "e24-resident", arm, *CP)
        assert rc == 3 and "age check passed" in err, (cmd, err)


def test_guard_error_not_masked_by_incomplete_rerun(tmp_path):
    arm = tmp_path / "e24-resident"
    arm.mkdir()
    seed_dir(arm, age_dir(arm, "N768", grow_vms(3600), warmup=3600), arm="e24-resident",
             rig_error="resident guard: lease ends idle=3")
    os.makedirs(os.path.join(str(arm), "N768-w2"))
    rc, out, err = run_cli("next", "Cp", "e24-resident", arm, *CP)
    assert rc == 3 and "resident guard" in err
