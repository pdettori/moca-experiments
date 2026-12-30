#!/usr/bin/env python3
"""E25 lease simulator: replay E25's corpus under a lease policy, as moca's worker would apply it (SPEC §4).

A lease runs one MCP session (a session and its subagents) or, with --merge, a group (SPEC §3.2); a lease of
several sessions uses their shared real timeline. The lease ends at its idle timeout after its last Exec end or,
with hints on, once every session on it is past its deadline, on the sweep tick. A call that finds the lease ended
is a wake (a session's first call is not), priced by its command class at E22's costs.

Session states follow remote-worker/internal/vmpool/lease_hints.go:
  Exec start           in turn; Exec end restarts in turn's deadline, and a session after its turn or waiting whose
                       deadline has passed takes that state's value from the end;
  turn_end, interrupt  after the turn;   user, scheduled, steer  in turn;   question  waiting;
  answer               no hint, but marks the gap a user gap.
Entering in turn sets the deadline (none if in_turn is unset); any other state only brings it earlier. Values are
clamped to [30 s, idle]; after_turn off takes in_turn's. A subagent's events are dropped (it sends no hints) and its
calls are its parent's session's. A session joining a lease is unknown (no deadline) until its next event.
--client-exit: a client exits at its last event, is leaving until gone 120 s later, and the lease ends
keepalive_lost 120 s after the last client exits. --background hold: background work holds a session after its turn
or waiting.

Usage: python3 sim.py --corpus DIR --out FILE [--rule A|B] [--tick 5] [--delay 0] [--no-tail] [--merge]
                      [--steer-as-turn-end] [--drop-subagents] [--drop-loops] [--background ignore|hold|drop]
                      [--client-exit] [--per-session] [--grid main|repro] [--jobs N] [--sample F]
"""


import argparse
import hashlib
import json
import math
import multiprocessing
import os
import statistics
import time

RULE_A_TOOLS = frozenset(("Bash", "exec_command"))  # and their chains, which E15 collapses into the command
LEASE_IDLE_MIN_S = 30
SWEEP_S = (30, 60, 90, 120, 150, 180, 210, 240, 270, 300, 600, 1200, 1800)  # SPEC §4
AFTER_S = (30, 60, 120, 180, 300, "off")
WAITING_S = (None, 60, 300)
DROP_S = 30  # the guest's idle page-cache drop
KEEPALIVE_LOSS_S = 120  # the worker marks a session gone this long after its last keepalive
# Host MiB per idle lease VM at reporting order 4, before and after the drop (E21 phase 2, N = 128; as
# analysis/tracelab/analysis/idle_policy.py's CURVES["4"]).
CURVE = {"pre": 318.4, "post": 140.7}
E22_INPUTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "e22-restart-cost", "results",
                          "model-inputs.json")
TRACE_CLASSES = ("shell_read", "read", "write")
PYCACHE = ("py_short", "py_import", "py_grep")

UNKNOWN, IN_TURN, AFTER, WAITING, LEAVING = range(5)
HINT_STATE = {"turn_end": AFTER, "interrupt": AFTER, "user": IN_TURN, "scheduled": IN_TURN, "steer": IN_TURN,
              "question": WAITING}
USER_MARKS = ("user", "answer")  # a gap holding one of these is a user gap
SCHED_MARK = "scheduled"  # one holding only a loop's prompt is a scheduled gap; any other, within a turn
# The order of events at one instant: an Exec end, then hints, then an Exec start; a 0 ms call's start comes before
# the hints at its instant and its end after them.
EXEC_START_0, EXEC_END, HINT, EXEC_START, EXEC_END_0 = range(5)
STARTS = (EXEC_START_0, EXEC_START)
METRICS = ("span_s", "busy_s", "idle_s", "mib_s", "wakes_user", "wakes_within", "wakes_sched", "pen_ms",
           "pen_user_ms", "user_gaps", "within_gaps", "sched_gaps")


def restart_ms():
    """E22's measured restart cost per command class, after the drop: the trace classes' own, every other class the
    mean of the three Python profiles (as E22 SPEC §7). Returns ({class: ms}, ms for any other class)."""
    with open(E22_INPUTS) as f:
        prof = json.load(f)["profiles"]
    other = sum(prof[p]["restart_post"] for p in PYCACHE) / len(PYCACHE)
    return {c: prof[c]["restart_post"] for c in TRACE_CLASSES}, other


# ---- policies


def policy(idle, after=None, waiting=None, in_turn=None, hints=True):
    return dict(idle=idle, after=after, waiting=waiting, in_turn=in_turn, hints=hints)


def fixed(idle):
    return policy(idle, hints=False)


def value(v, idle):
    """A timing value on a lease (s), clamped as the worker's timingValue; None when unset."""
    return None if v is None else min(max(v, LEASE_IDLE_MIN_S), idle)


def term(pol, st, now):
    """When a session that entered st at now passes its value (the worker's stateTerm); None for no deadline."""
    if st == IN_TURN:
        v = pol["in_turn"]
    elif st == AFTER:
        v = pol["in_turn"] if pol["after"] == "off" else pol["after"]
    elif st == WAITING:
        v = pol["waiting"]
    else:
        v = None
    v = value(v, pol["idle"])
    return None if v is None else now + v


def grid(kind="main"):
    """The policies scored (SPEC §4): fixed timeouts; hints at each idle timeout (in_turn unset), deduplicated by the
    values the worker would apply."""
    if kind == "repro":
        return [fixed(300)]
    out, seen = [fixed(t) for t in SWEEP_S], set()
    for idle in SWEEP_S:
        for a in AFTER_S:
            for w in WAITING_S:
                key = (idle, a if a == "off" else value(a, idle), value(w, idle))
                if key in seen or (key[1] in ("off", idle) and key[2] in (None, idle)):
                    continue  # a duplicate, or the fixed timeout (a value equal to idle never ends a lease sooner)
                seen.add(key)
                out.append(policy(idle, after=key[1], waiting=key[2]))
    return out


# ---- leases


def lease_items(sessions):
    """One lease's sessions, in their order: (sessions, the sid of each, its unit). A subagent's sid is its parent's
    when its parent is on the lease (its commands go through the parent's MCP server)."""
    names = [s["session"] for s in sessions]
    sids = [names.index(s["parent"]) if s.get("parent") in names else k for k, s in enumerate(sessions)]
    return sessions, sids, [(s["user"], s["provider"], s.get("parent") is not None) for s in sessions]


def timeline(lease, rule="B", delay_s=0.0, steer_as_turn_end=False):
    """(events, sessions on the lease, units, {sid: (first event, open until)}, {sid: [(start, end)] of background
    work}). Events are (t_s, order, kind, sid, class, unit index). A subagent's events are dropped. A session is open
    from its first event to its last, but no later than KEEPALIVE_LOSS_S after its last event other than a turn end
    (a trailing turn end can be placed up to H after the last call)."""
    sessions, sids, units = lease
    shared = len(sessions) > 1
    items, bg = [], {}
    for k, s in enumerate(sessions):
        sid = sids[k]
        if shared:
            off, real = s["group_offset_ms"], s["real"]
            ats, events, windows = real["at"], real["events"], real["background"]
        else:
            off, ats, at = 0, [], 0
            for c in s["calls"]:
                at += c["offset_ms"]
                ats.append(at)
            events, windows = s["events"], s.get("background") or ()
        for a, b in windows:
            bg.setdefault(sid, []).append(((off + a) / 1000, (off + b) / 1000))
        for c, at in zip(s["calls"], ats):
            if rule == "B" or c["tool"] in RULE_A_TOOLS:
                at += off
                zero = c["dur_ms"] <= 0
                items.append((at / 1000, EXEC_START_0 if zero else EXEC_START, "exec", sid, c["class"], k))
                items.append(((at + c["dur_ms"]) / 1000, EXEC_END_0 if zero else EXEC_END, "exec", sid, None, k))
        if s.get("parent") is not None:
            continue  # a subagent sends no hints
        for t, kind in events:
            if steer_as_turn_end and kind == "steer":
                kind = "turn_end"
            items.append(((off + t) / 1000 + delay_s, HINT, kind, sid, None, k))
    items.sort(key=lambda e: (e[0], e[1]))
    for w in bg.values():
        w.sort()
    span, act = {}, {}
    for t, _, kind, sid, _, _ in items:
        a, b = span.get(sid, (t, t))
        span[sid] = (min(a, t), max(b, t))
        if kind != "turn_end":
            act[sid] = max(act.get(sid, t), t)
    span = {sid: (a, min(b, act.get(sid, a) + KEEPALIVE_LOSS_S)) for sid, (a, b) in span.items()}
    return items, len(sessions), units, span, bg


def leases(corpus, rule="B", delay_s=0.0, merge=False, steer_as_turn_end=False, families=True):
    """The leases to replay: one per MCP session (a session and its subagents), or with merge one per group; without
    families, one per session (E15's)."""
    by_name = {s["session"]: s for s in corpus}

    def root(s):
        while families and s.get("parent") in by_name:
            s = by_name[s["parent"]]
        return s["session"]
    groups = {}
    for s in corpus:
        groups.setdefault(s["group"] if merge and s.get("group") else root(s), []).append(s)
    return [timeline(lease_items(g), rule, delay_s, steer_as_turn_end) for g in groups.values()]


def simulate(lease, pol, tick=5.0, tail=True, pen=None, hold_background=False, client_exit=False):
    """Totals per unit of the lease under pol (METRICS, span_s left 0). pen: ({class: ms}, ms otherwise). With
    hold_background, a session after its turn or waiting holds while its background work is open. With client_exit,
    each session's client exits when it closes (SPEC §4)."""
    items, n, units, span, bg = lease
    by_class, other = pen or ({}, 0.0)
    out = [dict.fromkeys(METRICS, 0.0) for _ in units]
    st, dl, onl = [UNKNOWN] * n, [None] * n, set()
    mark, started, gone = [None] * n, [False] * n, [False] * n
    alive = ended = False
    inflight, idle_start, busy_from, idle, idle_unit = 0, 0.0, 0.0, float(pol["idle"]), 0
    released = 0.0  # when a session last went gone: a hint end comes no earlier
    clients = []  # with client_exit: the spans while some client on the lease sends keepalives
    if client_exit:
        for a, b in sorted((a, b + KEEPALIVE_LOSS_S) for a, b in span.values()):
            if clients and a <= clients[-1][1]:
                clients[-1][1] = max(clients[-1][1], b)
            else:
                clients.append([a, b])
        items = sorted(items + [(b, HINT, "exit", j, None, 0) for j, (_, b) in span.items()]
                       + [(b + KEEPALIVE_LOSS_S, HINT, "gone", j, None, 0) for j, (_, b) in span.items()],
                       key=lambda e: (e[0], e[1]))

    def deadline(i):
        d = dl[i]
        if hold_background and d is not None and st[i] in (AFTER, WAITING):
            for a, b in bg.get(i, ()):
                if a <= d < b:
                    d = b
        return d

    def end_time():
        t = idle_start + idle
        if pol["hints"] and onl and all(dl[i] is not None for i in onl):
            t = min(t, max(max(deadline(i) for i in onl), released))
        if client_exit:  # keepalive_lost: 120 s after the last client exits
            t = min(t, next((b for a, b in clients if a <= idle_start <= b), idle_start))
        t = max(t, idle_start)
        return math.ceil(t / tick - 1e-9) * tick if tick else t

    def hold(t):
        g = t - idle_start
        out[idle_unit]["idle_s"] += g
        out[idle_unit]["mib_s"] += min(g, DROP_S) * CURVE["pre"] + max(0.0, g - DROP_S) * CURVE["post"]

    def wake(u, i, ms):
        out[u]["wakes_" + (mark[i] or "within")] += 1
        out[u]["pen_ms"] += ms
        if mark[i] == "user":
            out[u]["pen_user_ms"] += ms

    def join(i):
        if i not in onl and not gone[i]:
            onl.add(i)
            st[i], dl[i] = UNKNOWN, None

    def enter(i, new, t):
        if st[i] == new:
            return
        st[i] = new
        if alive and i in onl:
            d = term(pol, new, t)
            dl[i] = d if new == IN_TURN or dl[i] is None else (dl[i] if d is None else min(dl[i], d))

    if tail:
        items = items + [(math.inf, EXEC_START, "end", -1, None, 0)]
    else:  # session time ends at the last call's end, as E15's
        last_end = max((e[0] for e in items if e[2] == "exec"), default=0.0)
        items = [e for e in items if e[0] <= last_end]
    for t, order, kind, i, cls, u in items:
        if alive and inflight == 0:
            te = end_time()
            if te < t:
                hold(te)
                alive, ended = False, True
        if kind == "end":
            break
        if kind == "exec" and order in STARTS:
            restart = by_class.get(cls, other)
            if not alive:
                if ended and started[i]:
                    wake(u, i, restart)
                alive, onl = True, set()
                for j, (a, b) in span.items():  # sessions open at the lease's start join it, as unknown
                    if j != i and a <= t <= b:
                        join(j)
            elif inflight == 0:
                hold(t)
            if inflight == 0:
                busy_from = t
            inflight += 1
            if started[i]:
                out[u]["%s_gaps" % (mark[i] or "within")] += 1
            started[i], mark[i] = True, None
            join(i)
            enter(i, IN_TURN, t)
        elif kind == "exec":
            inflight -= 1
            if inflight == 0:
                idle_start, idle_unit = t, u
                out[u]["busy_s"] += t - busy_from
            if st[i] == IN_TURN:
                dl[i] = term(pol, IN_TURN, t)
            elif st[i] in (AFTER, WAITING) and dl[i] is not None and dl[i] <= t:
                dl[i] = term(pol, st[i], t)
        elif kind == "exit":  # session-end: leaving, no deadline of its own
            st[i], dl[i] = LEAVING, None
        elif kind == "gone":  # keepalive loss: it holds nothing
            gone[i] = True
            if i in onl:
                onl.discard(i)
                released = t
        else:
            if gone[i] or st[i] == LEAVING:
                continue  # its client has exited
            if kind in USER_MARKS:
                mark[i] = "user"
            elif kind == SCHED_MARK and mark[i] is None:
                mark[i] = "sched"
            new = HINT_STATE.get(kind)
            if new is None or not pol["hints"]:
                continue
            if alive:
                join(i)
            enter(i, new, t)
    return out


def span_s(session):
    """Session time, as E15's: first emit to the last call's end."""
    at, end = 0, 0
    for c in session["calls"]:
        at += c["offset_ms"]
        end = max(end, at + c["dur_ms"])
    return end / 1000


# ---- label checks (SPEC §7)


def stretches(session, rule="B"):
    """(span_ms, [(start, end, busy_start)]): the idle stretches between merged busy periods of the rule's calls."""
    at, iv = 0, []
    for c in session["calls"]:
        at += c["offset_ms"]
        if rule == "B" or c["tool"] in RULE_A_TOOLS:
            iv.append((at, at + c["dur_ms"]))
    if not iv:
        return 0, []
    iv.sort()
    out, (bs, be) = [], iv[0]
    first = bs
    for a, b in iv[1:]:
        if a > be:
            out.append((be, a, bs))
            bs, be = a, b
        else:
            be = max(be, b)
    return be - first, out


def label(stretch, events):
    """(first user mark in the stretch or None, the last turn end from its busy period's start to the mark or None,
    its kind)."""
    a, b, bs = stretch
    user = next((t for t, k in events if a < t <= b and k in USER_MARKS), None)
    if user is None:
        return None, None, None
    ends = [(t, k) for t, k in events if bs <= t <= user and k in ("turn_end", "interrupt", "question")]
    if not ends:
        return user, None, None
    t, k = ends[-1]
    return user, max(t, a), k


def checks(sessions, rule="B"):
    """Coverage of user gaps by a turn end, the user wait, and within-turn stretches past 300 s."""
    user_gaps = covered = questions = scheduled = 0
    waits, within = [], []
    for s in sessions:
        _, sts = stretches(s, rule)
        for st in sts:
            user, te, kind = label(st, s["events"])
            if user is None:
                if any(st[0] < t <= st[1] and k == SCHED_MARK for t, k in s["events"]):
                    scheduled += 1
                else:
                    within.append(st[1] - st[0])
                continue
            user_gaps += 1
            if te is not None:
                covered += 1
                questions += kind == "question"
                waits.append(user - te)
    q = lambda xs, p: statistics.quantiles(xs, n=100)[p - 1] / 1000 if len(xs) > 1 else None
    return dict(user_gaps=user_gaps, scheduled_gaps=scheduled, turn_end_coverage=covered / user_gaps if user_gaps else None,
                question_share=questions / covered if covered else None,
                user_wait_p50_s=q(waits, 50), user_wait_p90_s=q(waits, 90), within_turn_gaps=len(within),
                within_turn_over_300s=sum(g > 300_000 for g in within) / len(within) if within else None)


# ---- the run


def load(corpus_dir, sample=None, drop_subagents=False, cap_draws=None, drop_background=False, drop_loops=False):
    with open(os.path.join(corpus_dir, "corpus.jsonl")) as f:
        sessions = [json.loads(line) for line in f]
    if drop_subagents:
        sessions = [s for s in sessions if s.get("parent") is None]
    if drop_background:
        sessions = [s for s in sessions if not s.get("background")]
    if drop_loops:  # the sessions that made a ScheduleWakeup or CronCreate call
        sessions = [s for s in sessions if not s.get("loop")]
    if cap_draws is not None:
        sessions = capped(sessions, cap_draws)
    return pick(sessions, sample) if sample else sessions


def capped(sessions, seed, cap=0.15):
    """E15's cap by draws (its SPEC §5.7): each user above cap of the sessions keeps a seeded draw of them, sized so
    that no user is above cap of what is kept; a group's sessions are kept or dropped together."""
    by_user = {}
    for s in sessions:
        by_user.setdefault(s["user"], []).append(s)
    keep = {u: len(g) for u, g in by_user.items()}
    while True:
        total = sum(keep.values())
        over = [u for u, n in keep.items() if n > cap * total + 1e-9]
        if not over:
            break
        capped_users = {u for u, n in keep.items() if n < len(by_user[u])} | set(over)
        free = sum(n for u, n in keep.items() if u not in capped_users)
        size = int(cap * free / (1 - cap * len(capped_users)))
        for u in capped_users:
            keep[u] = size
    out = []
    for u, g in by_user.items():
        if keep[u] >= len(g):
            out += g
            continue
        units = {}
        for s in g:
            units.setdefault(s.get("group") or s["session"], []).append(s)
        order = sorted(units, key=lambda k: hashlib.sha256(("%d:%s" % (seed, k)).encode()).hexdigest())
        kept = 0
        for k in order:
            if kept >= keep[u]:
                break
            out += units[k]
            kept += len(units[k])
    return out


def pick(sessions, frac):
    """A fixed sample: the first ceil(frac x n) sessions of each (provider, user), by sha256 of the session id."""
    groups = {}
    for s in sessions:
        groups.setdefault((s["provider"], s["user"]), []).append(s)
    out = []
    for g in groups.values():
        g.sort(key=lambda s: hashlib.sha256(s["session"].encode()).hexdigest())
        out += g[:math.ceil(frac * len(g))]
    return out


_LEASES, _ARGS = None, None


def _run_policy(pol):
    tick, tail, pen, hold, exit_ = _ARGS
    tot = {}
    for lease in _LEASES:
        for unit, m in zip(lease[2], simulate(lease, pol, tick, tail, pen, hold, exit_)):
            acc = tot.setdefault(tuple(unit), dict.fromkeys(METRICS, 0.0))
            for k, v in m.items():
                acc[k] += v
    return tot


def run(corpus, pols, rule="B", tick=5.0, tail=True, delay_s=0.0, merge=False, steer_as_turn_end=False, jobs=1,
        hold_background=False, client_exit=False, families=True):
    """[{unit: metrics} per policy], unit (user, provider, subagent), with each unit's session time."""
    global _LEASES, _ARGS
    _LEASES = leases(corpus, rule, delay_s, merge, steer_as_turn_end, families)
    _ARGS = (tick, tail, restart_ms(), hold_background, client_exit)
    if jobs > 1:
        with multiprocessing.get_context("fork").Pool(jobs) as p:
            res = p.map(_run_policy, pols)
    else:
        res = [_run_policy(p) for p in pols]
    spans = {}
    for s in corpus:
        unit = (s["user"], s["provider"], s.get("parent") is not None)
        spans[unit] = spans.get(unit, 0.0) + span_s(s)
    for tot in res:
        for unit in spans:
            tot.setdefault(unit, dict.fromkeys(METRICS, 0.0))["span_s"] = spans[unit]
    return res


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--corpus", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--rule", choices=("A", "B"), default="B")
    p.add_argument("--tick", type=float, default=5.0)
    p.add_argument("--delay", type=float, default=0.0)
    p.add_argument("--no-tail", action="store_true")
    p.add_argument("--merge", action="store_true")
    p.add_argument("--steer-as-turn-end", action="store_true")
    p.add_argument("--drop-subagents", action="store_true")
    p.add_argument("--drop-loops", action="store_true", help="leave out sessions that made a loop call")
    p.add_argument("--client-exit", action="store_true", help="each client exits at its session's last event")
    p.add_argument("--per-session", action="store_true", help="one lease per session, subagents too (E15's)")
    p.add_argument("--grid", choices=("main", "repro"), default="main")
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--sample", type=float)
    p.add_argument("--cap-draws", type=int, metavar="SEED", help="E15's per-user cap by seeded draws")
    p.add_argument("--background", choices=("ignore", "hold", "drop"), default="ignore",
                   help="sessions with background work: as any other, held while it is open, or left out")
    a = p.parse_args(argv)
    t0 = time.time()
    corpus = load(a.corpus, a.sample, a.drop_subagents, a.cap_draws, a.background == "drop", a.drop_loops)
    pols = grid(a.grid)
    res = run(corpus, pols, a.rule, a.tick, not a.no_tail, a.delay, a.merge, a.steer_as_turn_end, a.jobs,
              a.background == "hold", a.client_exit, not a.per_session)
    per_user, per_provider = {}, {}
    for s in corpus:
        per_user[s["user"]] = per_user.get(s["user"], 0) + 1
        pu = per_provider.setdefault(s["provider"], {})
        pu[s["user"]] = pu.get(s["user"], 0) + 1
    units = sorted(res[0])
    doc = dict(params={k: v for k, v in vars(a).items() if k not in ("corpus", "out")}, sessions=len(corpus),
               sessions_per_user=per_user, sessions_per_provider_user=per_provider, checks=checks(corpus, a.rule),
               policies=pols,
               units=[list(u) for u in units],
               metrics={m: [[tot[u][m] for u in units] for tot in res] for m in METRICS})
    with open(a.out, "w") as f:
        json.dump(doc, f)  # no run time: a rerun writes the same file
    print(json.dumps(dict(sessions=doc["sessions"], policies=len(pols), checks=doc["checks"],
                          runtime_s=round(time.time() - t0, 1))))


if __name__ == "__main__":
    main()
