import pytest

import sim

S = 1000
FAR = 5000 * S  # a call long after every deadline, to read the lease's end from its idle time


def session(calls, events=(), sid="s", user="u1", provider="claude", group=None, offset=None, parent=None,
            background=(), real=None, loop=False):
    """calls: [(emit_ms, dur_ms, tool[, class])], emits ascending, laid out as E25's corpus (offset_ms from the
    previous emit). real: the real timeline's call emits, if it differs from the replay one."""
    out, prev = [], 0
    for c in calls:
        emit, dur, tool = c[:3]
        out.append({"offset_ms": emit - prev, "dur_ms": dur, "tool": tool, "class": c[3] if len(c) > 3 else "other"})
        prev = emit
    events, background = [list(e) for e in events], [list(w) for w in background]
    return {"session": sid, "user": user, "provider": provider, "calls": out, "events": events, "group": group,
            "group_offset_ms": offset, "parent": parent, "background": background, "loop": loop,
            "real": dict(at=list(real or [c[0] for c in calls]), events=events, background=background)}


def lease_of(*sessions, rule="B", delay_s=0.0, steer=False):
    return sim.timeline(sim.lease_items(list(sessions)), rule, delay_s, steer)


def ended(*sessions, pol, tick=0.0, tail=False, hold=False, exit_=False, **kw):
    """The lease's totals over its units."""
    tot = dict.fromkeys(sim.METRICS, 0.0)
    for m in sim.simulate(lease_of(*sessions, **kw), pol, tick=tick, tail=tail, hold_background=hold,
                          client_exit=exit_):
        for k, v in m.items():
            tot[k] += v
    return tot


def first_end(events, pol, calls=None, tick=0.0):
    """When the lease ends after a 0 ms Exec at 0: the first stretch's held idle."""
    m = ended(session(calls or [(0, 0, "Bash"), (FAR, 1, "Bash")], events), pol=pol, tick=tick)
    assert m["wakes_user"] + m["wakes_within"] == 1
    return round(m["idle_s"], 3)


def turns(*steps):
    """Hint events at the given seconds: [(s, kind)]."""
    return [(t * S, k) for t, k in steps]


# ---- the worker's own cases (remote-worker/internal/vmpool/lease_hints_test.go), the Exec at 0


def test_a_turn_end_ends_the_lease_after_after_turn():
    assert first_end(turns((10, "turn_end")), sim.policy(300, after=60)) == 70


@pytest.mark.parametrize("pol,steps,end", [
    (sim.policy(300, after=60, waiting=120), [(0, "turn_end"), (20, "question")], 60),  # waiting later than after
    (sim.policy(300, after=120, waiting=30), [(0, "turn_end"), (20, "question")], 50),  # waiting earlier
    (sim.policy(300, after=120, waiting=30), [(0, "turn_end"), (20, "question"), (40, "turn_end")], 50),
    (sim.policy(300, after=60, in_turn=200), [(0, "turn_end"), (20, "user")], 220),  # back to in turn
    (sim.policy(300, after=60, in_turn=200), [(0, "turn_end"), (20, "user"), (40, "user")], 220),  # a repeat
    (sim.policy(300, after=60, in_turn=200), [(0, "turn_end"), (20, "user"), (40, "turn_end")], 100),
])
def test_deadlines_never_move_later_except_into_turn(pol, steps, end):
    assert first_end(turns(*steps), pol) == end


def test_unset_waiting_changes_nothing_and_after_turn_off_takes_in_turn():
    assert first_end(turns((0, "turn_end"), (20, "question")), sim.policy(300, after=60)) == 60
    assert first_end(turns((0, "turn_end")), sim.policy(300, after="off", in_turn=100)) == 100
    assert first_end(turns((0, "turn_end")), sim.policy(300, after="off")) == 300  # no deadline: the idle end


def test_after_turn_off_gives_a_joined_session_in_turns_value():
    # b, open at the lease's start, joins it as unknown; its turn end, with after_turn off, takes in_turn's 100 s.
    a = session([(0, 0, "Bash"), (FAR, 1, "Bash")], turns((0, "turn_end")), sid="a", group="g1", offset=0)
    b = session([(500 * S, 0, "Bash")], turns((0, "turn_end")), sid="b", group="g1", offset=0)
    m = ended(a, b, pol=sim.policy(300, after="off", in_turn=100))
    assert m["idle_s"] == 100 + 300  # the second lease, b's, holds to its idle end: a joins it as unknown


def test_an_exec_holds_and_its_end_returns_the_session_to_in_turn():
    calls = [(0, 0, "Bash"), (1 * S, 150 * S, "Bash"), (FAR, 1, "Bash")]
    s = session(calls, turns((0, "turn_end"), (0, "question")))
    m = ended(s, pol=sim.policy(300, after=60, waiting=60, in_turn=120))
    assert round(m["idle_s"], 3) == 1 + 120


def test_a_turn_end_during_an_exec_counts_from_the_exec_end():
    calls = [(0, 0, "Bash"), (1 * S, 90 * S, "Bash"), (FAR, 1, "Bash")]
    m = ended(session(calls, turns((10, "turn_end"))), pol=sim.policy(300, after=60))
    assert round(m["idle_s"], 3) == 1 + 60


def test_the_lease_ends_at_the_last_sessions_deadline():
    a = session([(0, 0, "Bash"), (FAR, 1, "Bash")], turns((0, "turn_end")), sid="a", group="g1", offset=0)
    b = session([(0, 0, "Bash")], turns((30, "turn_end")), sid="b", group="g1", offset=0)
    assert ended(a, b, pol=sim.policy(300, after=60))["idle_s"] == 90


def test_a_session_open_at_a_new_leases_start_joins_as_unknown_and_holds():
    # Both turns end the first lease at 60 s. a's call at 1,000 s starts a second, which b, open until 3,000 s,
    # joins with no hint after: it holds to its idle end. b's call at 3,000 s starts a third, which a joins so.
    a = session([(0, 0, "Bash"), (1000 * S, 0, "Bash"), (FAR, 1, "Bash")],
                turns((0, "turn_end"), (900, "user"), (1000, "turn_end")), sid="a", group="g1", offset=0)
    b = session([(0, 0, "Bash"), (3000 * S, 0, "Bash")], turns((0, "turn_end"), (2900, "user")), sid="b",
                group="g1", offset=0)
    m = ended(a, b, pol=sim.policy(300, after=60))
    assert (m["idle_s"], m["wakes_user"], m["wakes_within"]) == (60 + 300 + 300, 2, 1)  # a's call at FAR: no prompt


def test_a_trailing_turn_end_does_not_keep_a_finished_session_open():
    # b's last call is at 0; its last turn end is placed at 2,000 s. a's call at 1,000 s starts a second lease,
    # which b, gone 120 s after its last call, does not join: a's turn end ends it after 60 s.
    a = session([(0, 0, "Bash"), (1000 * S, 0, "Bash"), (FAR, 1, "Bash")],
                turns((0, "turn_end"), (900, "user"), (1000, "turn_end")), sid="a", group="g1", offset=0)
    b = session([(0, 0, "Bash")], turns((2000, "turn_end")), sid="b", group="g1", offset=0)
    assert ended(a, b, pol=sim.policy(300, after=60))["idle_s"] == 300 + 60  # b in turn holds the first to idle


def test_background_work_holds_a_session_after_its_turn_until_it_ends():
    s = session([(0, 0, "Bash"), (FAR, 1, "Bash")], turns((10, "turn_end")), background=[(0, 200 * S)])
    pol = sim.policy(300, after=60)
    assert (ended(s, pol=pol)["idle_s"], ended(s, pol=pol, hold=True)["idle_s"]) == (70, 200)
    late = session([(0, 0, "Bash"), (FAR, 1, "Bash")], turns((10, "turn_end")), background=[(100 * S, 200 * S)])
    assert ended(late, pol=pol, hold=True)["idle_s"] == 70  # a deadline before the work opens is not held


def test_load_can_leave_out_sessions_with_background_work_or_a_loop(tmp_path):
    rows = [session([(0, 0, "Bash")], sid="a"), session([(0, 0, "Bash")], sid="b", background=[(0, 1)]),
            session([(0, 0, "Bash")], sid="c", loop=True)]
    (tmp_path / "corpus.jsonl").write_text("".join(__import__("json").dumps(r) + "\n" for r in rows))
    assert [s["session"] for s in sim.load(str(tmp_path), drop_background=True)] == ["a", "c"]
    assert [s["session"] for s in sim.load(str(tmp_path), drop_loops=True)] == ["a", "b"]
    assert len(sim.load(str(tmp_path))) == 3


def test_a_subagent_sends_no_hints_and_its_calls_are_its_parents():
    # p's turn ends at 10 s; its subagent's Exec at 20 s puts p back in turn, and the subagent's own turn end, at
    # 30 s, is not sent: p holds the lease to its idle end after the subagent's Exec.
    p = session([(0, 0, "Bash"), (FAR, 1, "Bash")], turns((10, "turn_end")), sid="p", group="g1", offset=0)
    c = session([(20 * S, 0, "Bash")], turns((0, "user"), (30, "turn_end")), sid="c", group="g1", offset=0,
                parent="p")
    m = ended(p, c, pol=sim.policy(300, after=60))
    assert (m["idle_s"], m["user_gaps"], m["within_gaps"]) == (20 + 300, 0, 2)  # its prompt is not a person's
    # Without merging, the subagent's calls are on its parent's lease; a session with no parent there is alone.
    other = session([(0, 0, "Bash")], sid="o", group="g1", offset=0)
    assert sorted(len(l[2]) for l in sim.leases([p, c, other])) == [1, 2]
    assert sorted(len(l[2]) for l in sim.leases([p, c, other], families=False)) == [1, 1, 1]  # E15's


def test_a_lease_of_several_sessions_uses_their_real_timeline():
    # a's replay timeline shortened its gap to 100 s; on real time its second call is at 500 s, after b's at 100 s
    # and 350 s.
    a = session([(0, 0, "Bash"), (100 * S, 0, "Bash")], sid="a", group="g1", offset=0, real=[0, 500 * S])
    b = session([(0, 0, "Bash"), (250 * S, 0, "Bash")], sid="b", group="g1", offset=100 * S)
    m = ended(a, b, pol=sim.fixed(300))
    assert (m["wakes_within"], m["idle_s"]) == (0, 100 + 400)
    assert ended(a, pol=sim.fixed(300))["idle_s"] == 100  # alone, its replay timeline


def test_a_later_sessions_first_call_is_no_wake():
    a = session([(0, 0, "Bash")], sid="a", group="g1", offset=0)
    b = session([(0, 0, "Bash"), (10 * S, 0, "Bash")], sid="b", group="g1", offset=1000 * S)
    m = ended(a, b, pol=sim.fixed(300))
    assert m["wakes_user"] + m["wakes_within"] == 0  # b's first call finds the lease ended: a start, as alone


def test_idle_is_charged_to_the_session_whose_exec_opened_it():
    a = session([(0, 0, "Bash"), (150 * S, 0, "Bash")], sid="a", group="g1", offset=0)
    b = session([(0, 0, "Bash")], sid="b", user="u2", group="g1", offset=100 * S)
    res = sim.simulate(lease_of(a, b), sim.fixed(300), tick=0, tail=False)
    assert [m["idle_s"] for m in res] == [100, 50]


def test_a_scheduled_prompt_is_a_turn_start_and_its_gap_neither_a_users_nor_within():
    s = session([(0, 0, "Bash"), (400 * S, 0, "Bash"), (800 * S, 0, "Bash"), (1200 * S, 0, "Bash")],
                turns((10, "turn_end"), (390, "scheduled"), (790, "user"), (1190, "scheduled"), (1195, "answer")))
    m = sim.simulate(lease_of(s), sim.fixed(300), tick=0, tail=False, pen=({}, 90.0))[0]
    assert (m["wakes_sched"], m["wakes_user"], m["wakes_within"]) == (1, 2, 0)
    assert (m["sched_gaps"], m["user_gaps"], m["pen_user_ms"]) == (1, 2, 180.0)
    # In turn from the prompt: the after-turn deadline set at 10 s does not end the lease before the call at 400 s.
    s = session([(0, 0, "Bash"), (100 * S, 0, "Bash"), (FAR, 1, "Bash")],
                turns((10, "turn_end"), (20, "scheduled")))
    assert ended(s, pol=sim.policy(300, after=30))["idle_s"] == 100 + 300


def test_an_exited_client_holds_until_it_is_gone_and_the_lease_ends_keepalive_lost():
    # a's last event is its call at 0: it exits then, leaving until 120 s. b's turn ends at 10 s: with a gone, b
    # alone is past its 60 s deadline at 120 s.
    a = session([(0, 0, "Bash")], sid="a", group="g1", offset=0)
    b = session([(0, 0, "Bash"), (FAR, 1, "Bash")], turns((10, "turn_end"), (1000, "user")), sid="b", group="g1",
                offset=0)
    pol = sim.policy(300, after=60)
    assert (ended(a, b, pol=pol)["idle_s"], ended(a, b, pol=pol, exit_=True)["idle_s"]) == (300, 120)
    # Leaving holds even past the session's own deadline: a's turn ends at 5 s (deadline 65 s), it exits then and
    # holds until it is gone at 125 s, after b's 70 s.
    a = session([(0, 0, "Bash")], turns((5, "turn_end")), sid="a", group="g1", offset=0)
    assert (ended(a, b, pol=pol)["idle_s"], ended(a, b, pol=pol, exit_=True)["idle_s"]) == (70, 125)
    # One session, fixed 300 s: its client exits at its trailing turn end, 50 s after its last call, so the tail
    # ends keepalive_lost at 170 s.
    s = session([(0, 0, "Bash")], turns((50, "turn_end")))
    assert (ended(s, pol=sim.fixed(300), tail=True)["idle_s"],
            ended(s, pol=sim.fixed(300), tail=True, exit_=True)["idle_s"]) == (300, 170)


# ---- the simulator's own rules


def test_a_value_below_the_floor_is_clamped_to_30_s():
    assert first_end(turns((10, "turn_end")), sim.policy(300, after=10)) == 40


def test_a_fixed_timeout_ignores_hints():
    assert first_end(turns((10, "turn_end")), sim.fixed(120)) == 120


def test_ends_land_on_the_sweep_tick():
    assert first_end(turns((10, "turn_end")), sim.policy(300, after=62), tick=5.0) == 75
    assert first_end([], sim.fixed(122), tick=5.0) == 125


def test_a_hint_delay_moves_every_hint():
    s = session([(0, 0, "Bash"), (FAR, 1, "Bash")], turns((10, "turn_end")))
    assert ended(s, pol=sim.policy(300, after=60), delay_s=5.0)["idle_s"] == 75


def test_the_tail_is_held_until_the_policy_ends_it_with_no_wake():
    s = session([(0, 0, "Bash")], turns((10, "turn_end")))
    for pol, held in ((sim.fixed(300), 300), (sim.policy(300, after=60), 70)):
        m = ended(s, pol=pol, tail=True)
        assert (m["idle_s"], m["wakes_user"] + m["wakes_within"]) == (held, 0)
    assert ended(s, pol=sim.fixed(300))["idle_s"] == 0
    late = session([(0, 0, "Bash")], turns((400, "user")))
    assert ended(late, pol=sim.fixed(300))["idle_s"] == 0  # without the tail, nothing after the last call counts


def test_memory_follows_the_idle_age_curve():
    m = sim.simulate(lease_of(session([(0, 0, "Bash"), (FAR, 1, "Bash")])), sim.fixed(100), tick=0, tail=False)[0]
    assert m["mib_s"] == pytest.approx(30 * sim.CURVE["pre"] + 70 * sim.CURVE["post"])


def test_a_wake_is_priced_by_its_commands_class_and_split_by_gap_type():
    pen = ({"read": 50.0}, 90.0)
    calls = [(0, 1, "Bash"), (400 * S, 1, "Read", "read"), (800 * S, 1, "Bash", "other")]
    s = session(calls, turns((500, "user")))
    m = sim.simulate(lease_of(s), sim.fixed(300), tick=0, tail=False, pen=pen)[0]
    assert (m["wakes_within"], m["wakes_user"], m["pen_ms"], m["pen_user_ms"]) == (1, 1, 140.0, 90.0)
    assert (m["within_gaps"], m["user_gaps"]) == (1, 1)


def test_a_steer_is_a_turn_start_unless_it_is_bounded_as_a_turn_end():
    s = session([(0, 0, "Bash"), (FAR, 1, "Bash")], turns((10, "steer")))
    pol = sim.policy(300, after=60)
    assert (ended(s, pol=pol)["idle_s"], ended(s, pol=pol, steer=True)["idle_s"]) == (300, 70)


def test_rule_a_replays_shell_calls_only():
    calls = [(0, 1, "Bash"), (200 * S, 1, "Read"), (401 * S, 1, "Bash")]
    for rule, wakes in (("A", 1), ("B", 0)):
        m = sim.simulate(lease_of(session(calls), rule=rule), sim.fixed(300), tick=0, tail=False)[0]
        assert m["wakes_within"] == wakes, rule


def test_overlapping_and_zero_length_calls_merge_into_one_busy_period():
    calls = [(0, 30 * S, "Bash"), (5 * S, 5 * S, "Bash"), (10 * S, 0, "Bash"), (400 * S, 1, "Bash")]
    m = sim.simulate(lease_of(session(calls)), sim.fixed(1800), tick=0, tail=False)[0]
    assert (m["busy_s"], m["idle_s"]) == (pytest.approx(30.001), 370)


def test_the_grid_holds_each_applied_policy_once():
    g = sim.grid()
    keys = [(p["idle"], p["after"], p["waiting"], p["hints"]) for p in g]
    assert len(keys) == len(set(keys))
    assert all(p["after"] in (None, "off") or p["after"] <= p["idle"] for p in g)
    # A hint policy whose values all equal the idle timeout, or are unset, is the fixed timeout: not listed.
    assert not [p for p in g if p["hints"] and p["after"] in ("off", p["idle"]) and p["waiting"] in (None, p["idle"])]
    assert sim.policy(300, after=300, waiting=60) in g
    assert sim.fixed(300) in g and sim.policy(60, after=30) in g
    assert [p["idle"] for p in g if not p["hints"]] == [30, 60, 90, 120, 150, 180, 210, 240, 270, 300, 600, 1200,
                                                        1800]


# ---- label checks


def test_label_takes_the_last_turn_end_before_the_first_user_mark_from_the_busy_start():
    st = (10 * S, 400 * S, 0)
    assert sim.label(st, turns((5, "turn_end"), (20, "user"))) == (20 * S, 10 * S, "turn_end")  # clamped to the start
    assert sim.label(st, turns((20, "user"), (30, "turn_end"))) == (20 * S, None, None)
    assert sim.label(st, turns((15, "question"), (40, "answer"))) == (40 * S, 15 * S, "question")
    assert sim.label(st, turns((15, "steer"))) == (None, None, None)
    assert sim.label(st, turns((500, "user"))) == (None, None, None)  # past the stretch


def test_checks_cover_user_gaps_and_wait_from_the_turn_end():
    two = [(0, 1 * S, "Bash"), (401 * S, 1 * S, "Bash")]
    covered = session(two, turns((11, "turn_end"), (200, "user")), sid="c")
    bare = session(two, turns((200, "user")), sid="b")
    c = sim.checks([covered, bare])
    assert (c["user_gaps"], c["turn_end_coverage"]) == (2, 0.5)


def test_the_sample_is_fixed_and_rounds_up_per_provider_and_user():
    ss = [session([(0, 1, "Bash")], sid=f"s{i}", user=u) for i, u in enumerate(["a"] * 15 + ["b"])]
    picked = sim.pick(list(ss), 0.1)
    assert sorted(s["user"] for s in picked) == ["a", "a", "b"]
    assert {s["session"] for s in picked} == {s["session"] for s in sim.pick(list(reversed(ss)), 0.1)}


def test_run_totals_units_and_their_session_time():
    ss = [session([(0, 1, "Bash"), (400 * S, 1, "Bash")], sid="x"), session([(0, 1, "Bash")], sid="y", user="u2")]
    res = sim.run(ss, [sim.fixed(300)], tick=0, tail=False)
    assert res[0][("u1", "claude", False)]["span_s"] == 400.001
    assert res[0][("u1", "claude", False)]["wakes_within"] == 1
    assert res[0][("u2", "claude", False)]["wakes_within"] == 0


def test_cap_draws_keep_each_user_within_the_share_and_groups_whole():
    ss = [session([(0, 1, "Bash")], sid=f"b{i}", user="big", group=("g" if i < 3 else None)) for i in range(60)]
    ss += [session([(0, 1, "Bash")], sid=f"{u}{i}", user=u) for u in "abcdef" for i in range(20)]
    kept = sim.capped(ss, seed=7)
    n_big = sum(s["user"] == "big" for s in kept)
    assert n_big <= 0.15 * len(kept) + 1e-9 and n_big >= 0.15 * len(kept) - 3
    assert sum(s["user"] != "big" for s in kept) == 120
    assert sum(s["group"] == "g" for s in kept) in (0, 3)
    assert kept == sim.capped(ss, seed=7) and kept != sim.capped(ss, seed=8)
