import json

from conftest import call, pad, question, text, user
import extract


def run(make_db, items, H=1800, module=extract, db=None):
    db = db or make_db(items)
    out = db.parent / ("out-" + module.__name__)
    module.main(["--db", str(db), "--H", str(H), "--out", str(out), "--skip-sha-check"])
    corpus = {json.loads(l)["session"]: json.loads(l) for l in (out / "corpus.jsonl").read_text().splitlines()}
    return corpus, json.loads((out / "corpus-report.json").read_text())


def turn(*middle):
    """Session s: 10 Bash calls at 0-9 s (100 ms each, so call 9 ends at 9100), the middle items, 10 more at 100 s.
    On the replay timeline a time in the gap after call 9 keeps its value, up to the gap cap."""
    return pad("s", 10, 0, tool="Bash") + list(middle) + pad("s", 10, 100_000, tool="Bash")


def test_e15_fields_are_e15s(make_db):
    items = (turn(text("s", 11_100), user("s", 69_100))
             + [call("c", "exec_command", emit=0, id="e1", wall=50),
                call("c", "write_stdin", emit=500, cont="e1", wall=50, result_at=4_000)]
             + pad("c", 20, 10_000, step=400_000, provider="codex"))
    db = make_db(items)
    ours, _ = run(make_db, items, H=300, db=db)
    theirs, _ = run(make_db, items, H=300, module=extract.e15, db=db)
    for s in ours.values():
        for k in ("events", "group", "group_offset_ms", "parent", "background", "loop", "real"):  # E25's fields
            del s[k]
        for c in s["calls"]:
            del c["tool"]
    assert ours == theirs


def test_turn_end_and_user_message_on_the_replay_timeline(make_db):
    corpus, report = run(make_db, turn(text("s", 11_100), user("s", 69_100)))
    assert corpus["s"]["events"] == [[11_100, "turn_end"], [69_100, "user"]]
    assert corpus["s"]["calls"][0]["tool"] == "Bash"
    assert report["events"]["turn_end"] == 1


def test_an_event_past_the_gap_cap_lands_at_the_capped_gap_end(make_db):
    corpus, _ = run(make_db, turn(text("s", 11_100), user("s", 69_100)), H=30)
    assert corpus["s"]["events"] == [[11_100, "turn_end"], [9_100 + 30_000, "user"]]


def test_a_question_tool_is_a_question_and_its_result_the_answer(make_db):
    corpus, report = run(make_db, turn(question("s", 11_000, 50_000)))
    assert corpus["s"]["events"] == [[11_000, "question"], [50_000, "answer"]]
    assert report["turns"]["questions"] == 1
    # A user message after it adds no turn end.
    items = turn(question("s", 11_000, 50_000), user("s", 60_000))
    corpus, _ = run(make_db, items, db=make_db(items, name="answered.duckdb"))
    assert corpus["s"]["events"] == [[11_000, "question"], [50_000, "answer"], [60_000, "user"]]


def test_background_work_spans_its_first_call_to_its_last_result(make_db):
    items = turn(question("s", 11_000, 12_000, name="Monitor"), question("s", 40_000, 61_000, name="TaskOutput"),
                 question("s", 70_000, 71_000, name="TaskCreate"))  # a to-do list call, not background work
    corpus, report = run(make_db, items)
    assert corpus["s"]["background"] == [[11_000, 61_000]]
    assert corpus["s"]["events"] == []  # background calls are not question tools
    assert report["background_sessions"] == 1
    corpus, _ = run(make_db, turn(text("s", 11_100)), db=make_db(turn(text("s", 11_100)), name="none.duckdb"))
    assert corpus["s"]["background"] == []


def test_an_interrupt_drops_the_marker_in_its_window_and_keeps_the_prompt(make_db):
    corpus, report = run(make_db, turn(user("s", 9_402, result=(9_400, True), more=(30_000,))))
    assert corpus["s"]["events"] == [[9_400, "interrupt"], [30_000, "user"]]
    assert report["turns"]["markers_dropped"] == 1


def test_every_user_message_of_a_round_is_kept(make_db):
    corpus, _ = run(make_db, turn(text("s", 11_100), user("s", 20_000, more=(40_000,))))
    assert corpus["s"]["events"] == [[11_100, "turn_end"], [20_000, "user"], [40_000, "user"]]


def test_the_last_turn_ends_after_the_last_call_up_to_the_gap_cap(make_db):
    items = pad("s", 20, 0, tool="Bash") + [text("s", 19_100 + 4_000)]
    corpus, report = run(make_db, items)
    assert corpus["s"]["events"] == [[19_100 + 4_000, "turn_end"]]
    assert report["turns"]["tail_turn_ends"] == 1
    corpus, _ = run(make_db, items, H=3, db=make_db(items, name="capped.duckdb"))
    assert corpus["s"]["events"] == [[19_100 + 3_000, "turn_end"]]


def test_any_other_user_message_after_a_tool_call_is_a_steer(make_db):
    for i, result in enumerate([None, (9_400, False), (7_000, True)]):  # no result, a success, an error 2.9 s before
        items = turn(user("s", 9_900, result=result))
        corpus, _ = run(make_db, items, db=make_db(items, name=f"steer{i}.duckdb"))
        assert corpus["s"]["events"] == [[9_900, "steer"]], result


def test_the_interrupt_window_is_a_setting(make_db):
    items = turn(user("s", 9_900, result=(7_000, True)))
    db = make_db(items)
    out = db.parent / "wide"
    extract.main(["--db", str(db), "--H", "1800", "--out", str(out), "--skip-sha-check",
                  "--interrupt-window-ms", "5000"])
    s = json.loads((out / "corpus.jsonl").read_text())
    assert s["events"] == [[7_100, "interrupt"]]  # the result, during call 7, maps to its end; 9.9 s is the marker


def test_a_turn_end_after_its_user_message_is_dropped(make_db):
    corpus, report = run(make_db, turn(text("s", 70_000), user("s", 69_100)))
    assert corpus["s"]["events"] == [[69_100, "user"]]
    assert report["turns"]["out_of_order"] == 1


def test_overlapping_claude_sessions_of_a_user_and_project_share_a_lease_group(make_db):
    items = (pad("a", 20, 0, tool="Bash") + pad("b", 20, 5_000, tool="Bash") + pad("c", 20, 500_000, tool="Bash")
             + pad("d", 20, 6_000, tool="Bash"))
    db = make_db(items, projects={"d": "other"})
    corpus, report = run(make_db, items, db=db)
    assert [corpus[k]["group"] for k in "abcd"] == ["g1", "g1", None, None]
    assert [corpus[k]["group_offset_ms"] for k in "ab"] == [0, 5_000]
    assert (report["groups"], report["grouped_sessions"]) == (1, 2)


def test_lease_groups_join_transitively_and_per_key():
    spans = [("k", 0, 10, "a"), ("k", 5, 30, "b"), ("k", 20, 40, "c"), ("k", 50, 60, "d"), ("j", 1, 9, "e")]
    assert extract.lease_groups(spans) == {"a": ("g1", 0), "b": ("g1", 5), "c": ("g1", 20)}
    # A span inside an earlier, longer one does not cut the group short.
    spans = [("k", 0, 100, "a"), ("k", 5, 10, "b"), ("k", 50, 60, "c")]
    assert {s for s, (g, _) in extract.lease_groups(spans).items()} == {"a", "b", "c"}
    # A link joins a subagent to its parent's group even where their spans do not overlap.
    spans = [("k", 0, 10, "p"), ("k", 20, 30, "s"), ("k", 25, 40, "t"), ("k", 90, 99, "x")]
    assert extract.lease_groups(spans, links=[("x", "p")]) == {"p": ("g1", 0), "x": ("g1", 90), "s": ("g2", 0),
                                                              "t": ("g2", 5)}


def test_a_session_started_by_an_agent_call_in_another_is_a_subagent(make_db):
    parent = pad("p", 10, 0, tool="Bash") + [call("p", "Agent", emit=10_000, wall=60_000)] + pad(
        "p", 10, 80_000, tool="Bash")
    child = [user("c", 11_000)] + pad("c", 20, 12_000, tool="Bash")
    late = [user("l", 75_000)] + pad("l", 20, 76_000, tool="Bash")  # starts after the call returned
    long = [user("o", 11_000)] + pad("o", 20, 12_000, step=5_000, tool="Bash")  # outlives the call: background
    mid = [user("m", 20_000)] + pad("m", 20, 21_000, tool="Bash")  # starts 10 s after the call
    corpus, report = run(make_db, parent + child + late + long + mid)
    assert [corpus[k]["parent"] for k in "cplom"] == ["p", None, None, "p", None]
    assert report["subagents"] == 2
    # The background subagent is background work for its parent, from the Agent call to its last event (107 s):
    # on p's real timeline, ms from its first emit.
    assert corpus["p"]["real"]["background"] == [[10_000, 107_000]]
    assert corpus["c"]["background"] == [] and corpus["o"]["background"] == []


def test_a_repeated_prompt_after_a_loop_call_is_scheduled(make_db):
    items = turn(user("s", 9_150, chars=50),  # before the loop call: a person
                 question("s", 9_200, 9_300, name="ScheduleWakeup"), text("s", 9_400),
                 user("s", 30_000, chars=50), text("s", 31_000), user("s", 60_000, chars=50), text("s", 61_000),
                 user("s", 70_000, chars=12))  # a length no other prompt repeats: a person
    corpus, report = run(make_db, items)
    kinds = [k for _, k in corpus["s"]["events"] if k != "turn_end"]
    assert kinds == ["steer", "scheduled", "scheduled", "user"]
    assert corpus["s"]["loop"] and report["loop_sessions"] == 1 and report["turns"]["scheduled"] == 2
    corpus, _ = run(make_db, turn(text("s", 11_100)), db=make_db(turn(text("s", 11_100)), name="none.duckdb"))
    assert corpus["s"]["loop"] is False


def test_a_groups_sessions_share_one_real_timeline(make_db):
    # a's 91 s gap is over H = 30 s: its replay timeline shortens it, its real one does not; b, 5 s later, overlaps.
    items = turn(text("a", 40_000), user("a", 50_000))
    items = [dict(c, session="a") if isinstance(c, dict) else c[:1] + ("a",) + c[2:] for c in items]
    items += pad("b", 20, 5_000, step=5_000, tool="Bash")
    corpus, _ = run(make_db, items, H=30)
    a, b = corpus["a"], corpus["b"]
    assert sum(c["offset_ms"] for c in a["calls"][:11]) == 9_100 + 30_000
    assert a["real"]["at"][10] == 100_000 and b["real"]["at"][1] == 5_000
    assert (a["group_offset_ms"], b["group_offset_ms"]) == (0, 5_000)
    assert a["events"] == [[39_100, "turn_end"], [39_100, "user"]]
    assert a["real"]["events"] == [[40_000, "turn_end"], [50_000, "user"]]
    alone, _ = run(make_db, turn(text("s", 11_100)), db=make_db(turn(text("s", 11_100)), name="alone.duckdb"))
    assert alone["s"]["real"] is None
