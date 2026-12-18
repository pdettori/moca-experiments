"""Tests for population.py (pytest)."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import population as P  # noqa: E402


def corpus(calls):
    """One session 't' with the given (dur_ms, work_ms) calls."""
    return {"t": {i: {"i": i, "class": "interpreter", "dur_ms": d, "work_ms": w} for i, (d, w) in enumerate(calls)}}


def send(slot, seq, i, t_s):
    return {"slot": slot, "seq": seq, "trace": "t", "i": i, "send_ms": t_s * 1000.0}


def cpu(c):
    return float(c["work_ms"])  # one core while it works


def test_window_membership_and_grace_cut():
    idx = corpus([(1000, 1000), (1000, 1000), (400000, 400000), (1000, 1000)])
    sends = [send(0, 0, 0, 5), send(0, 0, 1, 10), send(0, 0, 2, 15), send(0, 0, 3, 30)]
    ev = P.evaluate(sends, idx, cpu, warmup_s=10, window_s=10, grace_s=300)
    # i=0 is before the window; i=1 and i=2 are sent in [10, 20); i=3 after it
    assert [c["i"] for c in ev["calls"]] == [1]  # i=2 ends at 415 s > 20 + 300: cut
    assert ev["cut"] == 1
    assert ev["execs_per_s"] == 2 / 10


def test_load_spreads_cpu_over_work_and_adds_lifecycle():
    idx = corpus([(20000, 10000)])  # a chain: 10 s of work, then idle to 20 s
    ev = P.evaluate([send(0, 0, 0, 0)], idx, cpu, warmup_s=0, window_s=20, life_core_s=0.5)
    assert abs(ev["cmd_cores"] - 0.5) < 1e-9  # 10 core-s over a 20 s window
    assert abs(ev["busy_cores"] - (0.5 + 0.5 / 20)) < 1e-9
    assert abs(ev["running"] - 1.0) < 1e-9


def test_idle_timeout_ends_the_vm_and_marks_the_next_call_cold():
    idx = corpus([(1000, 1000), (1000, 1000), (1000, 1000)])
    # gaps: 1 s end -> 101 s (100 s idle), 102 s end -> 602 s (500 s idle)
    sends = [send(0, 0, 0, 0), send(0, 0, 1, 101), send(0, 0, 2, 602)]
    ev = P.evaluate(sends, idx, cpu, warmup_s=0, window_s=1000, grace_s=0, idle_t_s=300)
    assert [c["cold"] for c in ev["calls"]] == [True, False, True]
    # held: [0, 102 + 300) then [602, 603): the session ended after its last call (i=2 is its last index)
    assert abs(ev["held_vms"] - (402 + 1) / 1000) < 1e-9


def test_resident_infinity_holds_the_vm_to_the_window_end_while_the_session_lives():
    idx = corpus([(1000, 1000), (1000, 1000), (1000, 1000)])
    ev = P.evaluate([send(0, 0, 0, 0), send(0, 0, 1, 10)], idx, cpu, warmup_s=0, window_s=100, grace_s=0)
    assert abs(ev["held_vms"] - 1.0) < 1e-9  # call 2 was due after the end: the session was still live


def test_from_rung_parses_the_slot_and_seq_from_the_session_key():
    calls = [{"session": "e15-default-sbx-n8-17938-3-2", "trace": "t", "call": 4, "t_ms": 12.5}]
    assert P.from_rung(calls) == [{"slot": 3, "seq": 2, "trace": "t", "i": 4, "send_ms": 12.5}]
