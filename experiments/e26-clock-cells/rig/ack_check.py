#!/usr/bin/env python3
"""ack_check.py RUNG_DIR: does a rung labelled `none` match the user's pre-approved ack signature? Exit 0 yes, 1 no.

The user's ruling (2026-12-31, the full-host stage TA, H, X1 and the anchor): the controller may ack a `none` halt
automatically when the rung matches E24's tail-only signature:
  - only the tail rule failed: e24-verdict.json's rule.rules are all true except tail_slowdown (short_added,
    no_failures, no_refusals and pace hold);
  - no refusals, failed calls, OOM kills or rung failure in record.json;
  - over the measured window (warmup_s <= t <= warmup_s + window_s in samples.jsonl): host CPU busy mean < 50% and
    the mean of core_occ_lo < 0.80;
  - disk await p95 < 3 ms over the same window.
Anything else is not acked and waits for the user. Prints one line: MATCH or NOMATCH, with the readings and the
reasons, for the manifest.
"""
import json
import os
import sys

HOST_CPU_MAX = 50.0
OCC_MAX = 0.80
AWAIT_P95_MAX_MS = 3.0


def p95(v):
    v = sorted(v)
    return v[min(len(v) - 1, max(0, -(-95 * len(v) // 100) - 1))] if v else None


def check(d):
    rec = json.load(open(os.path.join(d, "record.json")))
    ver = json.load(open(os.path.join(d, "e24-verdict.json")))
    why = []
    rules = (ver.get("rule") or {}).get("rules") or {}
    if not rules:
        why.append("no rule.rules in e24-verdict.json")
    bad = sorted(k for k, ok in rules.items() if not ok and k != "tail_slowdown")
    if bad:
        why.append("rules failed besides the tail: " + ",".join(bad))
    lab = ver.get("label")
    if isinstance(lab, dict):  # E24's judge: {"label": ..., "evidence": {...}}
        lab = lab.get("label")
    if lab not in (None, "none"):
        why.append(f"label {lab}")
    for k in ("refusals", "failed_calls", "oom_kills"):
        if rec.get(k):
            why.append(f"{k}={rec.get(k)}")
    if rec.get("rung_failed"):
        why.append(f"rung_failed={rec['rung_failed']}")
    w0 = float(rec.get("warmup_s") or 0)
    w1 = w0 + float(rec.get("window_s") or 0)
    cpu, occ, aw = [], [], []
    with open(os.path.join(d, "samples.jsonl")) as f:
        for line in f:
            s = json.loads(line)
            if not (w0 <= s.get("t", -1) <= w1):
                continue
            if s.get("host_cpu_busy_pct") is not None:
                cpu.append(s["host_cpu_busy_pct"])
            if s.get("core_occ_lo") is not None:
                occ.append(s["core_occ_lo"])
            if s.get("disk_await_ms") is not None:
                aw.append(s["disk_await_ms"])
    cpu_m = sum(cpu) / len(cpu) if cpu else None
    occ_m = sum(occ) / len(occ) if occ else None
    aw_p = p95(aw)
    if cpu_m is None or occ_m is None or aw_p is None:
        why.append("window samples missing")
    else:
        if cpu_m >= HOST_CPU_MAX:
            why.append(f"host CPU {cpu_m:.1f}% >= {HOST_CPU_MAX:g}%")
        if occ_m >= OCC_MAX:
            why.append(f"core_occ_lo {occ_m:.3f} >= {OCC_MAX}")
        if aw_p >= AWAIT_P95_MAX_MS:
            why.append(f"disk await p95 {aw_p:.2f} ms >= {AWAIT_P95_MAX_MS:g}")
    readings = (f"cpu {cpu_m:.1f}% occ_lo {occ_m:.3f} await_p95 {aw_p:.2f} ms" if None not in (cpu_m, occ_m, aw_p)
                else "readings incomplete")
    return (not why), readings, why


def main(argv):
    if len(argv) != 2:
        print("usage: ack_check.py RUNG_DIR", file=sys.stderr)
        return 2
    ok, readings, why = check(argv[1])
    print(("MATCH " if ok else "NOMATCH ") + readings + ("" if ok else " | " + "; ".join(why)))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
