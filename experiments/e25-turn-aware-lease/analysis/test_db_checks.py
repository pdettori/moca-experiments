import datetime
import os
import re

import duckdb
import pytest

import db_checks

BASE = datetime.datetime(2026, 4, 1, 9, 0, 0)


@pytest.fixture
def con():
    """Codex session c, one round per row: (turn_id, [(event, ms, tool, is_error)])."""
    c = duckdb.connect()
    c.execute("CREATE TABLE rounds (round_pk BIGINT, session_id VARCHAR, provider VARCHAR, round_index BIGINT,"
              " turn_id VARCHAR, current_user_message_count BIGINT, current_input_event_count BIGINT)")
    c.execute("CREATE TABLE timing_events (round_pk BIGINT, event_index BIGINT, event_type VARCHAR, timestamp TIMESTAMP,"
              " tool_name VARCHAR, is_error BOOLEAN)")
    rounds = [
        ("t1", [("user_message", 0, None, None), ("tool_call", 1_000, "exec_command", None)]),
        ("t2", [("tool_result", 9_000, None, False), ("user_message", 5_000, None, None),  # a steer, new turn
                ("tool_call", 10_000, "exec_command", None)]),
        ("t2", [("tool_result", 12_000, None, True), ("user_message", 12_002, None, None),  # an interrupt
                ("text", 13_000, None, None)]),
        ("t3", [("text", 13_002, None, None)]),  # a new turn_id with no input: the turn's closing text
        ("t4", [("user_message", 100_000, None, None), ("text", 101_000, None, None)]),
    ]
    for i, (turn, evs) in enumerate(rounds):
        users = sum(e[0] == "user_message" for e in evs)
        inputs = sum(e[0] in ("user_message", "tool_result") for e in evs)
        c.execute("INSERT INTO rounds VALUES (?, 'c', 'codex', ?, ?, ?, ?)", [i, i, turn, users, inputs])
        for j, (et, t, tool, err) in enumerate(evs):
            c.execute("INSERT INTO timing_events VALUES (?, ?, ?, ?, ?, ?)",
                      [i, j, et, BASE + datetime.timedelta(milliseconds=t), tool, err])
    return c


def test_human_wait_runs_from_the_previous_event_of_any_type(con):
    w = db_checks.waits(con, {"c"})
    # 1.0 s -> the steer at 5 s: 4 s (from round 0's tool call); 12.0 -> 12.002; 13.002 -> 100 s.
    assert sorted(w[("e25", "codex")]) == pytest.approx([0.002, 4.0, 86.998])
    assert w[("all", "all")] == w[("e25", "all")]


def test_turn_audit_counts_new_turns_by_kind_and_steers_that_start_one(con):
    a = db_checks.turn_audit(con, {"c"})
    assert (a["new_turn_rounds"], a["new_turn_with_user"], a["new_turn_no_input"]) == (3, 2, 1)
    assert (a["steers"], a["steers_starting_new_turn"]) == (1, 1)


def test_turn_end_waits_compare_like_populations(con):
    for i, (et, ms) in enumerate((("usage_report", 13_500), ("tool_result", 13_200))):
        con.execute("INSERT INTO timing_events VALUES (3, ?, ?, ?, NULL, NULL)",
                    [5 + i, et, BASE + datetime.timedelta(milliseconds=ms)])
    w = db_checks.turn_end_waits(con, {"c"})["codex"]
    # Only round 4's message follows a turn end, round 3's closing text at 13.002 s; round 3's last event is at
    # 13.5 s, its usage report.
    assert w["n"] == 1
    assert (w["from_output_p50_p90_s"], w["from_any_event_p50_p90_s"]) == ([86.998] * 2, [86.5] * 2)
    assert w["usage_report_lag_p50_p90_p99_s"] == [0.498] * 3
    assert db_checks.turn_end_waits(con, {"other"})["all"]["n"] == 0


def test_the_manifest_hashes_every_script_and_records_a_git_failure(tmp_path):
    here = tmp_path / "e25"
    for d in ("e25/extract", "e25/analysis", "e15-session-density/extract", "e22-restart-cost/results"):
        (tmp_path / d).mkdir(parents=True)
    for f in ("e25/run.sh", "e25/extract/extract.py", "e25/analysis/sim.py", "e15-session-density/extract/extract.py",
              "e15-session-density/extract/classes.py", "e22-restart-cost/results/model-inputs.json", "db"):
        (tmp_path / f).write_text(f)
    m = db_checks.manifest(str(here), str(tmp_path / "db"), "e15")
    assert sorted(m["scripts_sha256"]) == ["e15-session-density/extract/classes.py",
                                           "e15-session-density/extract/extract.py", "e25/analysis/sim.py",
                                           "e25/extract/extract.py", "e25/run.sh"]
    assert m["scripts_sha256"]["e25/run.sh"] == db_checks.sha256(str(tmp_path / "e25/run.sh"))
    assert m["git_head"] is None and m["git_error"] and m["worktree_changed"] is None  # not a repository


def test_run_sh_keeps_bytecode_off():
    text = open(os.path.join(os.path.dirname(__file__), "..", "run.sh")).read()
    calls = re.findall(r'"\$PY"[^\n]*', text)
    assert calls and all(" -B" in c or "-m pytest" in c for c in calls)
    assert not [c for c in calls if re.search(r"\s-E\b", c)]  # -E would ignore PYTHONDONTWRITEBYTECODE
