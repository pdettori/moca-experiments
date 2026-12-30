#!/usr/bin/env python3
"""E25 corpus extractor: E15's corpus, plus each session's turn events on the replay timeline (SPEC §3.1).

Runs E15's extractor (experiments/e15-session-density/extract/extract.py, loaded by path) unchanged, so every E15
field is byte-identical to E15's corpus, then adds (definitions in SPEC §3.1):
  per call     tool;
  per session  events: [[at_ms, kind], ...] on the replay timeline (ms from the first emit), kind one of turn_end,
                 question, answer, interrupt, user, scheduled, steer;
               loop: the session made a ScheduleWakeup or CronCreate call;
               group, group_offset_ms: the session's lease group and its first emit's offset from the group's; null
                 when alone;
               real: for a grouped session, {at, events, background} on real time; null when alone;
               background: [[start_ms, end_ms], ...] of background work;
               parent: for a Claude subagent, the session whose Agent or Task call started it; null otherwise.
Times map to the replay timeline as SPEC §3.1 says; a turn end later than its user message is dropped and counted.

Usage: python3 extract.py --db PATH --H 1800 --out DIR [--exclude infra|chains] [--interrupt-window-ms 1000]
"""

import bisect
import importlib.util
import itertools
import json
import os
import sys

import duckdb

QUESTION_TOOLS = ("AskUserQuestion", "ExitPlanMode", "request_user_input")
SUBAGENT_TOOLS = ("Agent", "Task")
BACKGROUND_TOOLS = ("Monitor", "TaskOutput", "TaskStop", "BashOutput", "KillBash", "KillShell")
LOOP_TOOLS = ("ScheduleWakeup", "CronCreate")
KINDS = ("turn_end", "question", "interrupt", "answer", "user", "scheduled", "steer")
INTERRUPT_WINDOW_MS = 1000
SUBAGENT_START_MS = 5000


def _load_e15():
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "e15-session-density", "extract")
    sys.path.insert(0, d)  # E15's extract.py imports its classes.py
    spec = importlib.util.spec_from_file_location("e15_extract", os.path.join(d, "extract.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


e15 = _load_e15()
_Q = ", ".join("'%s'" % t for t in QUESTION_TOOLS)
_A = ", ".join("'%s'" % t for t in SUBAGENT_TOOLS)
_B = ", ".join("'%s'" % t for t in BACKGROUND_TOOLS)
_L = ", ".join("'%s'" % t for t in LOOP_TOOLS)
_IN = "r.session_id IN (SELECT DISTINCT session_id FROM ordered)"

# Each round's last model output; each round's user messages (with their lengths) and latest error result; question
# calls; background-tool windows; each session's first loop call; each session's project and real span; subagent
# sessions, with the call that started each.
STAGE_TURNS = f"""
CREATE TEMP TABLE outs AS
SELECT session_id, round_index, epoch_ms(e.timestamp) AS t, e.event_type, e.tool_name
FROM (SELECT r.session_id, r.round_index, e.*,
             row_number() OVER (PARTITION BY e.round_pk ORDER BY e.timestamp DESC, e.event_index DESC) AS rn
      FROM rounds r JOIN timing_events e USING (round_pk)
      WHERE e.event_type IN ('text', 'reasoning', 'tool_call') AND {_IN}) e
WHERE rn = 1;
CREATE TEMP TABLE users AS
SELECT r.session_id, r.round_index,
       list(epoch_ms(e.timestamp) ORDER BY e.timestamp, e.event_index)
         FILTER (WHERE e.event_type = 'user_message') AS ts,
       list(coalesce(e.content_chars, -1) ORDER BY e.timestamp, e.event_index)
         FILTER (WHERE e.event_type = 'user_message') AS cs,
       max(epoch_ms(e.timestamp)) FILTER (WHERE e.event_type = 'tool_result' AND e.is_error) AS err
FROM rounds r JOIN timing_events e USING (round_pk)
WHERE {_IN}
GROUP BY 1, 2
HAVING count(*) FILTER (WHERE e.event_type = 'user_message') > 0;
CREATE TEMP TABLE questions AS
SELECT r.session_id, epoch_ms(t.emitted_at) AS emit, epoch_ms(t.result_at) AS res
FROM rounds r JOIN tool_calls t USING (round_pk)
WHERE t.tool_name IN ({_Q}) AND {_IN};
CREATE TEMP TABLE background AS
SELECT r.session_id, min(epoch_ms(t.emitted_at)) AS a, max(epoch_ms(coalesce(t.result_at, t.emitted_at))) AS b
FROM rounds r JOIN tool_calls t USING (round_pk)
WHERE t.tool_name IN ({_B}) AND {_IN}
GROUP BY 1;
CREATE TEMP TABLE loops AS
SELECT r.session_id, min(epoch_ms(t.emitted_at)) AS first_call
FROM rounds r JOIN tool_calls t USING (round_pk)
WHERE t.tool_name IN ({_L}) AND {_IN}
GROUP BY 1;
CREATE TEMP TABLE spans AS
SELECT r.session_id, any_value(r.provider) AS provider, any_value(r."user") AS u, any_value(r.project) AS project,
       min(epoch_ms(e.timestamp)) FILTER (WHERE e.event_type = 'user_message') AS first_user,
       max(epoch_ms(e.timestamp)) AS last_ev
FROM rounds r JOIN timing_events e USING (round_pk)
GROUP BY 1;
CREATE TEMP TABLE subagents AS
SELECT s.session_id, a.parent, a.emit, a.res, s.last_ev
FROM spans s JOIN (SELECT r.session_id AS parent, r."user" AS u, r.project AS p,
                          epoch_ms(t.emitted_at) AS emit, epoch_ms(t.result_at) AS res
                   FROM tool_calls t JOIN rounds r USING (round_pk)
                   WHERE r.provider = 'claude' AND t.tool_name IN ({_A})) a
  ON a.u = s.u AND a.p = s.project AND a.parent <> s.session_id
 AND s.first_user BETWEEN a.emit AND a.emit + {SUBAGENT_START_MS}
WHERE s.provider = 'claude';
"""


def load(db, H_ms, window_ms=INTERRUPT_WINDOW_MS):
    """E15's stages, then the turn stage. Returns (rows as E15's load gives them, plus tool_name and real emit;
    total sessions; E15's stage counts; real-time events per session; turn counts; {session: project, parent})."""
    con = duckdb.connect(db, read_only=True)
    for stage in (e15.STAGE_CALLS, e15.STAGE_CHAINS, e15.STAGE_DURATIONS):
        con.execute(stage)
    con.execute(e15.STAGE_ORDER.replace("$H", str(H_ms)))
    total = con.execute("SELECT count(DISTINCT session_id) FROM rounds").fetchone()[0]
    cur = con.execute(e15.STAGE_COUNTS)
    counts = dict(zip([d[0] for d in cur.description], cur.fetchone()))
    cur = con.execute("""
        SELECT session_id, provider, "user", i, tool_name, executables, skeleton, dur, dur_raw,
               work, gap, gap_raw, emit_delta, out_bytes, chain, is_error, emit
        FROM ordered ORDER BY session_id, i""")
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    con.execute(STAGE_TURNS)
    events, tc = turn_events(con, window_ms)
    meta = {sid: {"project": p, "parent": None, "background": [], "loop": False}
            for sid, p in con.execute("SELECT session_id, project FROM spans").fetchall()}
    for sid, a, b in con.execute("SELECT * FROM background").fetchall():
        meta[sid]["background"].append((a, b))
    calls = {}
    for sid, parent, emit, res, last in con.execute("SELECT * FROM subagents ORDER BY 1, 2, 3").fetchall():
        calls.setdefault(sid, []).append((parent, emit, res, last))
    for sid, found in calls.items():
        parent, emit, res, last = found[0]  # the least parent id, its earliest call
        meta[sid]["parent"] = parent
        if res is None or last > res + SUBAGENT_START_MS:  # outlives the call: background work for the parent
            meta[parent]["background"].append((emit, last))
    for (sid,) in con.execute("SELECT session_id FROM loops").fetchall():
        meta[sid]["loop"] = True
    con.close()
    return rows, total, counts, events, tc, meta


def turn_events(con, window_ms):
    """Real-time events per session, and counts (SPEC §3.1)."""
    outs = {}
    for sid, ri, t, typ, tool in con.execute("SELECT * FROM outs ORDER BY session_id, round_index").fetchall():
        outs.setdefault(sid, {})[ri] = (t, typ, tool)
    events, last_user_round = {}, {}
    tc = dict(user_messages=0, no_prior_output=0, out_of_order=0, questions=0, markers_dropped=0,
              tail_turn_ends=0, scheduled=0, window_ms=window_ms)
    rows = con.execute("SELECT * FROM users ORDER BY session_id, round_index").fetchall()
    first_loop = dict(con.execute("SELECT * FROM loops").fetchall())
    sched = scheduled_prompts(rows, first_loop)
    for sid, ri, ts, cs, err in rows:
        tc["user_messages"] += len(ts)
        last_user_round[sid] = ri
        ev = events.setdefault(sid, [])
        kind = lambda u, c, other="user": "scheduled" if (sid, u, c) in sched else other
        tc["scheduled"] += sum((sid, u, c) in sched for u, c in zip(ts, cs))
        prior = [k for k in outs.get(sid, {}) if k < ri]
        if not prior:
            tc["no_prior_output"] += 1
            ev += [(u, kind(u, c)) for u, c in zip(ts, cs)]
            continue
        t, typ, tool = outs[sid][max(prior)]
        if typ == "tool_call" and tool not in QUESTION_TOOLS:
            marks = [u for u in ts if err is not None and 0 <= u - err <= window_ms]
            if marks:
                tc["markers_dropped"] += len(marks)
                ev += [(err, "interrupt")] + [(u, kind(u, c)) for u, c in zip(ts, cs) if u not in marks]
            else:
                ev += [(u, kind(u, c, "steer")) for u, c in zip(ts, cs)]
            continue
        ev += [(u, kind(u, c)) for u, c in zip(ts, cs)]
        if typ == "tool_call":
            continue  # a question tool: its own question and answer, from the questions table
        if t > ts[0]:
            tc["out_of_order"] += 1
            continue
        ev.append((t, "turn_end"))
    for sid, rounds in outs.items():
        ri = max(rounds)
        t, typ, _ = rounds[ri]
        if typ != "tool_call" and last_user_round.get(sid, -1) < ri:
            events.setdefault(sid, []).append((t, "turn_end"))  # the session's last turn
            tc["tail_turn_ends"] += 1
    for sid, emit, res in con.execute("SELECT * FROM questions").fetchall():
        tc["questions"] += 1
        ev = events.setdefault(sid, [])
        ev.append((emit, "question"))
        if res is not None and res >= emit:
            ev.append((res, "answer"))
    return events, tc


def scheduled_prompts(rows, first_loop):
    """{(session, at, length)} of the user messages a loop sent: after the session's first loop call, a length that
    another such message of the session repeats (a loop sends the same prompt each time)."""
    seen = {}
    for sid, _, ts, cs, _ in rows:
        if sid in first_loop:
            for u, c in zip(ts, cs):
                if u > first_loop[sid] and c >= 0:
                    seen.setdefault((sid, c), []).append(u)
    return {(sid, u, c) for (sid, c), us in seen.items() if len(us) > 1 for u in us}


def place_real(group, real_events, H_ms):
    """Real-time events relative to the session's first emit: an event during a call maps to the call's end, one
    after the last call to at most H after its end."""
    emits = [r["emit"] for r in group]
    out = []
    for t, kind in sorted(real_events):
        k = bisect.bisect_right(emits, t) - 1
        if k < 0:
            continue
        end = group[k]["emit"] + group[k]["dur"]
        t = max(t, end)
        if k == len(group) - 1:
            t = min(t, end + H_ms)
        out.append([t - emits[0], kind])
    out.sort(key=lambda e: (e[0], KINDS.index(e[1]) if e[1] in KINDS else len(KINDS)))
    return out


def place(group, calls, real_events, H_ms):
    """Real-time events onto the replay timeline of one session (group: its E15 rows; calls: its corpus calls);
    kinds outside KINDS sort last at their instant."""
    emits = [r["emit"] for r in group]
    replay_end, at = [], 0
    for c in calls:
        at += c["offset_ms"]
        replay_end.append(at + c["dur_ms"])
    out = []
    for t, kind in sorted(real_events):
        k = bisect.bisect_right(emits, t) - 1
        if k < 0:
            continue  # before the first replayed call
        r = group[k]
        room = r["gap"] if k < len(group) - 1 else H_ms
        out.append([replay_end[k] + min(max(t - (r["emit"] + r["dur"]), 0), room), kind])
    out.sort(key=lambda e: (e[0], KINDS.index(e[1]) if e[1] in KINDS else len(KINDS)))
    return out


def lease_groups(spans, links=()):
    """spans: [(key, real start, real end, session)]; links: [(session, session)] that share a lease (a subagent and
    its parent). Sessions of one key whose spans overlap, or that a link joins, transitively, share a group:
    {session: (group id, start offset ms)}; a session alone is not listed."""
    up = {sid: sid for _, _, _, sid in spans}

    def find(x):
        while up[x] != x:
            up[x] = up[up[x]]
            x = up[x]
        return x
    for _, members in itertools.groupby(sorted(spans), key=lambda x: x[0]):
        end, rep = None, None
        for _, a, b, sid in members:
            if end is not None and a <= end:
                up[find(sid)] = find(rep)
                end = max(end, b)
            else:
                end, rep = b, sid
    for x, y in links:
        if x in up and y in up:
            up[find(x)] = find(y)
    comps = {}
    for key, a, _, sid in sorted(spans):
        comps.setdefault(find(sid), (key, a, []))[2].append((a, sid))
    out = {}
    for n, (_, start, comp) in enumerate(sorted(c for c in comps.values() if len(c[2]) > 1), 1):
        for a, sid in comp:
            out[sid] = ("g%d" % n, a - start)
    return out


def windows(placed):
    """[[start, end]] from placed window marks a<k> and b<k>, sorted; a window placed before the first call, or
    whose start is past its end, is dropped."""
    at = {k: t for t, k in placed}
    return sorted([at["a%s" % k[1:]], t] for k, t in at.items()
                  if k[0] == "b" and "a%s" % k[1:] in at and at["a%s" % k[1:]] <= t)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    window_ms = INTERRUPT_WINDOW_MS
    if "--interrupt-window-ms" in argv:
        i = argv.index("--interrupt-window-ms")
        window_ms = int(argv[i + 1])
        del argv[i:i + 2]
    args = e15.parse_args(argv)
    digest = e15.check_db(args)
    H_ms = args.H * 1000
    rows, total, counts, events, tc, meta = load(args.db, H_ms, window_ms)
    corpus, report = e15.build(rows, total, H_ms, args.exclude)
    groups = {sid: list(g) for sid, g in itertools.groupby(rows, key=lambda r: r["session_id"])}
    spans = [((s["user"], meta[s["session"]]["project"]), groups[s["session"]][0]["emit"],
              groups[s["session"]][-1]["emit"] + groups[s["session"]][-1]["dur"], s["session"])
             for s in corpus if s["provider"] == "claude" and meta.get(s["session"], {}).get("project")]
    links = [(s["session"], meta[s["session"]]["parent"]) for s in corpus if meta[s["session"]]["parent"]]
    lg = lease_groups(spans, links)
    n_events = dict.fromkeys(KINDS, 0)
    for s in corpus:
        group, m = groups[s["session"]], meta[s["session"]]
        for c, r in zip(s["calls"], group):
            c["tool"] = r["tool_name"]
        ev = events.get(s["session"], [])
        s["events"] = place(group, s["calls"], ev, H_ms)
        s["group"], s["group_offset_ms"] = lg.get(s["session"], (None, None))
        s["parent"], s["loop"] = m["parent"], m["loop"]
        wins = [(a, "a%d" % k) for k, (a, _) in enumerate(m["background"])] + [
            (b, "b%d" % k) for k, (_, b) in enumerate(m["background"])]
        s["background"] = windows(place(group, s["calls"], wins, H_ms))
        s["real"] = None if s["group"] is None else dict(
            at=[r["emit"] - group[0]["emit"] for r in group], events=place_real(group, ev, H_ms),
            background=windows(place_real(group, wins, H_ms)))
        for _, kind in s["events"]:
            n_events[kind] += 1
    report.update(counts, duckdb_sha256=digest, H_s=args.H, exclude=args.exclude, turns=tc, events=n_events,
                  grouped_sessions=len(lg), groups=len({g for g, _ in lg.values()}),
                  subagents=sum(s["parent"] is not None for s in corpus),
                  background_sessions=sum(bool(s["background"]) for s in corpus),
                  loop_sessions=sum(s["loop"] for s in corpus))
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "corpus.jsonl"), "w") as f:
        for s in corpus:
            f.write(json.dumps(s, separators=(",", ":")) + "\n")
    with open(os.path.join(args.out, "corpus-report.json"), "w") as f:
        json.dump(report, f, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
