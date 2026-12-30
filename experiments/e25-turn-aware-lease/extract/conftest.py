"""Fixture DuckDB for E25's extractor tests: E15's tables, plus round_index and timing_events.

Items, in time order per session, one round each: E15's call(...); text(s, t), model output with no tool call;
user(s, t, result=None, more=(), chars=None), a user message after a tool result at result=(t, is_error), more
messages at the times in more, chars each message's length (one for all, or one per message); question(s, emit, res,
name="AskUserQuestion"), a tool call outside the replayed tools. Each round's project is "p" unless projects names
it. Times are ms offsets from BASE.
"""

import datetime
import importlib.util
import os

import duckdb
import pytest

_spec = importlib.util.spec_from_file_location(
    "e15_conftest", os.path.join(os.path.dirname(__file__), "..", "..", "e15-session-density", "extract", "conftest.py"))
_e15 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_e15)
BASE, call, pad = _e15.BASE, _e15.call, _e15.pad  # E15's fixture helpers


def text(session, t):
    return ("text", session, t)


def user(session, t, result=None, more=(), chars=None):
    return ("user", session, t, result, tuple(more), chars)


def question(session, emit, res, name="AskUserQuestion"):
    return ("question", session, emit, res, name)


@pytest.fixture
def make_db(tmp_path):
    def _make(items, name="fixture.duckdb", projects=None):
        path = tmp_path / name
        con = duckdb.connect(str(path))
        con.execute('CREATE TABLE rounds (round_pk BIGINT, session_id VARCHAR, provider VARCHAR, "user" VARCHAR,'
                    " round_index BIGINT, project VARCHAR)")
        con.execute("CREATE TABLE tool_calls (round_pk BIGINT, tool_index BIGINT,"
                    " tool_name VARCHAR, tool_call_id VARCHAR, emitted_at TIMESTAMP,"
                    " result_at TIMESTAMP, tool_wall_latency_ms BIGINT,"
                    " tool_internal_latency_ms BIGINT, is_error BOOLEAN, result_chars BIGINT,"
                    " continuation_of_tool_call_id VARCHAR, command_status VARCHAR,"
                    " executables VARCHAR[], executable_parse_status VARCHAR,"
                    " command_skeleton VARCHAR)")
        con.execute("CREATE TABLE timing_events (round_pk BIGINT, event_index BIGINT, event_type VARCHAR,"
                    " timestamp TIMESTAMP, tool_name VARCHAR, is_error BOOLEAN, content_chars BIGINT)")
        ms = lambda v: BASE + datetime.timedelta(milliseconds=v)
        index = {}
        for pk, item in enumerate(items):
            kind, session = ("call", item["session"]) if isinstance(item, dict) else item[:2]
            c = item if kind == "call" else None
            provider, usr = (c["provider"], c["user"]) if c else ("claude", "u1")
            ri = index[session] = index.get(session, -1) + 1
            con.execute("INSERT INTO rounds VALUES (?, ?, ?, ?, ?, ?)",
                        [pk, session, provider, usr, ri, (projects or {}).get(session, "p")])
            if kind == "call":
                con.execute("INSERT INTO tool_calls VALUES (?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, 'success', ?)",
                            [pk, c["tool"], c["id"] or f"call_{pk}", ms(c["emit"]), ms(c["result_at"]),
                             c["wall"], c["internal"], c["error"], c["chars"], c["cont"], c["exes"], c["skeleton"]])
                con.execute("INSERT INTO timing_events VALUES (?, 0, 'tool_call', ?, ?, NULL, NULL)",
                            [pk, ms(c["emit"]), c["tool"]])
            elif kind == "question":
                _, _, emit, res, name = item
                con.execute("INSERT INTO tool_calls VALUES (?, 0, ?, ?, ?, ?, ?, NULL, false, 0,"
                            " NULL, NULL, NULL, 'success', '')", [pk, name, f"q_{pk}", ms(emit), ms(res), res - emit])
                con.execute("INSERT INTO timing_events VALUES (?, 0, 'tool_call', ?, ?, NULL, NULL)",
                            [pk, ms(emit), name])
            elif kind == "text":
                con.execute("INSERT INTO timing_events VALUES (?, 0, 'text', ?, NULL, NULL, NULL)", [pk, ms(item[2])])
            else:
                _, _, t, result, more, chars = item
                if result:
                    con.execute("INSERT INTO timing_events VALUES (?, 0, 'tool_result', ?, NULL, ?, NULL)",
                                [pk, ms(result[0]), result[1]])
                for i, u in enumerate((t,) + more):
                    c = chars[i] if isinstance(chars, tuple) else chars
                    con.execute("INSERT INTO timing_events VALUES (?, ?, 'user_message', ?, NULL, NULL, ?)",
                                [pk, i + 1, ms(u), c])
        con.close()
        return path
    return _make
