"""A rung's population: the calls it sends, which of them its window judges, and the load the plan puts on the host.

Two sources of sends, one evaluation:
  - from_rung(calls.jsonl): a measured rung's own sends (session key e15-<run>-<slot>-<seq>, trace, call, t_ms).
    The fit uses these, so the model sees the population the host actually ran.
  - run_schedule(...): schedule/ (Go), the driver's sampler and send rule replayed without a host. A prediction
    uses it at the sealed seed: the first N draws are the real run's exactly; later draws depend on when sessions
    end, so a jitter ensemble spreads them.

evaluate() applies SPEC §8's population rules (in_window = sent in [warmup, warmup + window); a call whose planned
end is past warmup + window + grace is cut and not judged) and computes the planned load: a call burns cpu_ms(call)
core-ms spread over its first work_ms (a chain idles after its work; driver/corpus.go), and a per-Exec arm pays
life_core_s per call. The load is never a measured host figure.

VM accounting for the memory term: a session holds a VM from its first call until it ends (resident infinity), or
until idle_t_s after a call with no next call inside idle_t_s (resident 300 s, lease); the next call then starts a
new VM and is `cold`.
"""
import json
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEDULE_BIN = os.environ.get("DMODEL_SCHEDULE_BIN", os.path.join(HERE, "schedule", "schedule"))


def from_rung(calls):
    """Sends of a measured rung, in send order. A key that does not parse as e15-...-<slot>-<seq> is an error."""
    out = []
    for c in calls:
        p = c["session"].rsplit("-", 2)
        out.append({"slot": int(p[1]), "seq": int(p[2]), "trace": c["trace"], "i": c["call"],
                    "send_ms": float(c["t_ms"])})
    out.sort(key=lambda x: x["send_ms"])
    return out


def run_schedule(corpus_path, n, seed, warmup_s, window_s, jitter_ms=0.0, jitter_seed=1, durations=None,
                 binary=SCHEDULE_BIN):
    args = [binary, "-corpus", corpus_path, "-n", str(n), "-seed", str(seed), "-warmup", str(warmup_s),
            "-window", str(window_s)]
    if durations:
        args += ["-durations", durations]
    if jitter_ms > 0:
        args += ["-jitter-ms", str(jitter_ms), "-jitter-seed", str(jitter_seed)]
    p = subprocess.run(args, capture_output=True, text=True, check=True)
    return [json.loads(line) for line in p.stdout.splitlines() if line.strip()]


def evaluate(sends, index, cpu_ms, warmup_s, window_s, grace_s=300.0, life_core_s=0.0, idle_t_s=None):
    """index: inputs.index_corpus(). Returns a dict:
      calls        the judged window calls: class, dur_ms, work_ms, cpu_ms, send_ms, cold, trace, i
      cmd_cores    window-average planned CPU of the running calls (cores)
      busy_cores   cmd_cores plus life_core_s per call sent in the window
      execs_per_s  calls sent in the window per second
      held_vms     window-average count of VMs the sessions hold under idle_t_s
      running      window-average count of running calls (a per-command arm's live VMs, standbys aside)
      cut          window calls cut at the grace deadline
    """
    w0, w1 = warmup_s * 1000.0, (warmup_s + window_s) * 1000.0
    grace_end = w1 + grace_s * 1000.0
    by_session = {}
    for s in sends:
        by_session.setdefault((s["slot"], s["seq"]), []).append(s)
    # a slot's session ends when its last call ends, unless the run's end stopped it (its next call was due)
    last_seq = {}
    for slot, seq in by_session:
        last_seq[slot] = max(last_seq.get(slot, -1), seq)

    def overlap(a, b):
        return max(0.0, min(b, w1) - max(a, w0))

    calls, cut, cpu_in, sent_in, held_ms, run_ms = [], 0, 0.0, 0, 0.0, 0.0
    for (slot, seq), ss in by_session.items():
        ss.sort(key=lambda x: x["send_ms"])
        vm_since, prev_end = None, None
        for s in ss:
            c = index[s["trace"]][s["i"]]
            t = s["send_ms"]
            dur, work = float(c["dur_ms"]), float(c.get("work_ms", c["dur_ms"]))
            cold = prev_end is None
            if not cold and idle_t_s is not None and t - prev_end > idle_t_s * 1000.0:
                held_ms += overlap(vm_since, prev_end + idle_t_s * 1000.0)
                cold = True
            if cold:
                vm_since = t
            d = cpu_ms(c)
            run_ms += overlap(t, t + dur)
            if work > 0:
                cpu_in += d * overlap(t, t + work) / work
            if w0 <= t < w1:
                sent_in += 1
                if t + dur > grace_end:
                    cut += 1
                else:
                    calls.append({"class": c["class"], "dur_ms": dur, "work_ms": work, "cpu_ms": d, "send_ms": t,
                                  "cold": cold, "trace": s["trace"], "i": s["i"]})
            prev_end = max(prev_end or 0.0, t + dur)
        sess = index[ss[-1]["trace"]]
        ended = ss[-1]["i"] == max(sess) or seq < last_seq[slot]
        if ended:
            end = prev_end
        elif idle_t_s is None:
            end = max(prev_end, w1)
        else:
            end = prev_end + idle_t_s * 1000.0
        held_ms += overlap(vm_since, end)
    win = window_s * 1000.0
    cmd = cpu_in / win
    return {"calls": calls, "cmd_cores": cmd, "busy_cores": cmd + sent_in * life_core_s / window_s,
            "execs_per_s": sent_in / window_s, "held_vms": held_ms / win, "running": run_ms / win, "cut": cut}
