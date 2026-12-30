#!/usr/bin/env python3
"""E25's checks against the TraceLab DuckDB (SPEC §6): TraceLab's human input wait, and the label audit on Codex's
turn_id.

Human input wait: as TraceLab's artifacts/human_in_the_loop/human_input_wait (the wait before a user message from
the session's previous event, strictly positive); on every session it gives TraceLab's README medians.
Turn audit: Codex rounds that start a new turn_id, by whether they hold a user message or any input; and how many of
E25's Codex steers start one.
Turn-end waits: user messages whose previous round ended in model output with no tool call, in real time: the wait
from that output and from the previous event of any type; for Codex, the lag of its last usage report.
Manifest (--manifest): the inputs' and every script's sha256, the git head (null, with the error, if git fails),
and the versions.

Usage: python3 db_checks.py --db PATH --corpus DIR
       python3 db_checks.py --db PATH --manifest OUT --e15-corpus-sha256 SHA
"""

import argparse
import hashlib
import json
import os
import statistics
import subprocess
import sys

import duckdb

QUESTION_TOOLS = ("AskUserQuestion", "ExitPlanMode", "request_user_input")
INTERRUPT_WINDOW_MS = 1000


def waits(con, keep):
    ev = {}
    for pk, et, ts in con.execute("SELECT round_pk, event_type, epoch_ms(timestamp) FROM timing_events"
                                  " WHERE timestamp IS NOT NULL ORDER BY round_pk, event_index").fetchall():
        ev.setdefault(pk, []).append((ts, et))
    last, out = {}, {}
    for pk, sid, prov in con.execute("SELECT round_pk, session_id, provider FROM rounds ORDER BY round_pk").fetchall():
        if not sid:
            continue
        prev = last.get(sid)
        for ts, et in sorted(ev.get(pk, [])):
            if et == "user_message" and prev is not None and ts > prev:
                for scope in ("all", "e25") if sid in keep else ("all",):
                    for p in ("all", prov):
                        out.setdefault((scope, p), []).append((ts - prev) / 1000)
            prev = ts
        if prev is not None:
            last[sid] = prev
    return out


def turn_audit(con, keep, window_ms=INTERRUPT_WINDOW_MS):
    """Codex rounds that start a new turn_id, by kind; and E25's Codex steers that do."""
    con.execute("CREATE OR REPLACE TEMP TABLE keep (session_id VARCHAR)")
    con.executemany("INSERT INTO keep VALUES (?)", [[s] for s in keep])
    q = ", ".join("'%s'" % t for t in QUESTION_TOOLS)
    rows = con.execute(f"""
        WITH r AS (
          SELECT r.round_pk, r.session_id, r.round_index, r.turn_id,
                 lag(r.turn_id) OVER w AS prev_turn, lag(r.round_pk) OVER w AS prev_pk,
                 r.current_user_message_count > 0 AS has_user, r.current_input_event_count = 0 AS no_input
          FROM rounds r WHERE r.provider = 'codex' AND r.session_id IN (SELECT session_id FROM keep)
          WINDOW w AS (PARTITION BY r.session_id ORDER BY r.round_index)),
        last AS (
          SELECT round_pk, event_type, tool_name,
                 row_number() OVER (PARTITION BY round_pk ORDER BY timestamp DESC, event_index DESC) AS rn
          FROM timing_events WHERE event_type IN ('text', 'reasoning', 'tool_call')),
        own AS (
          SELECT round_pk,
                 min(epoch_ms(timestamp)) FILTER (WHERE event_type = 'user_message') AS u,
                 max(epoch_ms(timestamp)) FILTER (WHERE event_type = 'tool_result' AND is_error) AS err
          FROM timing_events GROUP BY 1)
        SELECT r.turn_id IS NOT NULL AND r.prev_turn IS NOT NULL AND r.turn_id <> r.prev_turn AS new_turn,
               r.has_user, r.no_input,
               r.has_user AND l.event_type = 'tool_call' AND l.tool_name NOT IN ({q})
                 AND NOT coalesce(o.u - o.err BETWEEN 0 AND {window_ms}, false) AS steer
        FROM r LEFT JOIN last l ON l.round_pk = r.prev_pk AND l.rn = 1 LEFT JOIN own o ON o.round_pk = r.round_pk
    """).fetchall()
    new = [x for x in rows if x[0]]
    steers = [x for x in rows if x[3]]
    return dict(new_turn_rounds=len(new), new_turn_with_user=sum(x[1] for x in new),
                new_turn_no_input=sum(x[2] for x in new),
                new_turn_other=sum(not x[1] and not x[2] for x in new),
                steers=len(steers), steers_starting_new_turn=sum(x[0] for x in steers),
                steer_new_turn_share=sum(x[0] for x in steers) / len(steers) if steers else None)


def turn_end_waits(con, keep):
    """{provider or "all": n, the wait from the turn's last output and from the previous event of any type (p50,
    p90 s), and for Codex the lag of its last usage report after that output (p50, p90, p99 s)}."""
    con.execute("CREATE OR REPLACE TEMP TABLE keep (session_id VARCHAR)")
    con.executemany("INSERT INTO keep VALUES (?)", [[s] for s in keep])
    rows = con.execute("""
        WITH ev AS (
          SELECT r.session_id, r.provider, r.round_index, e.event_type, epoch_ms(e.timestamp) AS t, e.event_index
          FROM rounds r JOIN timing_events e USING (round_pk)
          WHERE r.session_id IN (SELECT session_id FROM keep) AND e.timestamp IS NOT NULL),
        lastout AS (
          SELECT session_id, round_index, arg_max(event_type, t * 1000000 + event_index) AS typ, max(t) AS t
          FROM ev WHERE event_type IN ('text', 'reasoning', 'tool_call') GROUP BY 1, 2),
        lastany AS (SELECT session_id, round_index, max(t) AS t FROM ev GROUP BY 1, 2),
        u AS (
          SELECT session_id, any_value(provider) AS p, round_index,
                 min(t) FILTER (WHERE event_type = 'user_message') AS tu
          FROM ev GROUP BY 1, 3 HAVING tu IS NOT NULL),
        pr AS (
          SELECT u.*, (SELECT max(lo.round_index) FROM lastout lo
                       WHERE lo.session_id = u.session_id AND lo.round_index < u.round_index) AS pri
          FROM u)
        SELECT pr.p, (pr.tu - lo.t) / 1000.0, (pr.tu - la.t) / 1000.0,
               ((SELECT max(t) FROM ev WHERE ev.session_id = pr.session_id AND ev.event_type = 'usage_report'
                   AND ev.t >= lo.t AND ev.t < pr.tu) - lo.t) / 1000.0
        FROM pr JOIN lastout lo ON lo.session_id = pr.session_id AND lo.round_index = pr.pri
        JOIN lastany la ON la.session_id = pr.session_id AND la.round_index = pr.pri
        WHERE lo.typ <> 'tool_call' AND pr.tu >= lo.t
    """).fetchall()
    def q(xs, ps):
        if len(xs) < 2:
            return [round(x, 3) for x in xs * len(ps)] or None
        return [round(statistics.quantiles(xs, n=100)[p - 1], 3) for p in ps]
    out = {}
    for prov in ("all", "claude", "codex"):
        sel = [r for r in rows if prov in ("all", r[0])]
        out[prov] = dict(n=len(sel), from_output_p50_p90_s=q([r[1] for r in sel], (50, 90)),
                         from_any_event_p50_p90_s=q([r[2] for r in sel], (50, 90)))
        if prov == "codex":
            out[prov]["usage_report_lag_p50_p90_p99_s"] = q([r[3] for r in sel if r[3] is not None], (50, 90, 99))
    return out


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def manifest(here, db, e15_corpus_sha256):
    """The run's inputs and scripts by sha256, the git head, and the versions; here is E25's directory."""
    import duckdb as _duckdb
    import numpy
    up = os.path.dirname(os.path.abspath(here))
    scripts = [os.path.join(here, "run.sh")] + [
        os.path.join(here, d, f) for d in ("extract", "analysis") for f in sorted(os.listdir(os.path.join(here, d)))
        if f.endswith(".py")] + [os.path.join(up, "e15-session-density", "extract", f)
                                for f in ("extract.py", "classes.py")]
    git = subprocess.run(["git", "-C", here, "rev-parse", "HEAD"], capture_output=True, text=True)
    status = subprocess.run(["git", "-C", here, "status", "--porcelain", "."], capture_output=True, text=True)
    return dict(git_head=git.stdout.strip() if git.returncode == 0 else None,
                git_error=None if git.returncode == 0 else git.stderr.strip(),
                worktree_changed=bool(status.stdout) if status.returncode == 0 else None,
                duckdb_sha256=sha256(db), e15_corpus_sha256=e15_corpus_sha256,
                e22_model_inputs_sha256=sha256(os.path.join(up, "e22-restart-cost", "results", "model-inputs.json")),
                scripts_sha256={os.path.relpath(f, up): sha256(f) for f in scripts},
                python=sys.version.split()[0], duckdb=_duckdb.__version__, numpy=numpy.__version__)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--db", required=True)
    p.add_argument("--corpus")
    p.add_argument("--manifest", metavar="OUT")
    p.add_argument("--e15-corpus-sha256")
    a = p.parse_args(argv)
    if a.manifest:
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(a.manifest, "w") as f:
            json.dump(manifest(here, a.db, a.e15_corpus_sha256), f, indent=1)
            f.write("\n")
        return
    with open(os.path.join(a.corpus, "corpus.jsonl")) as f:
        keep = {json.loads(line)["session"] for line in f}
    con = duckdb.connect(a.db, read_only=True)
    for (scope, prov), xs in sorted(waits(con, keep).items()):
        q = statistics.quantiles(xs, n=100)
        print(json.dumps(dict(sessions=scope, provider=prov, n=len(xs), p50_s=round(q[49]), p90_s=round(q[89]))))
    print(json.dumps(dict(turn_audit=turn_audit(con, keep))))
    print(json.dumps(dict(turn_end_waits=turn_end_waits(con, keep))))


if __name__ == "__main__":
    main()
