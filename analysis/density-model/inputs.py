"""Readers for the model's inputs: replay corpora, the command library, and E15-style rung directories.

Committed inputs (record.json, params.json, baseline.json, ladder.json, library.json) are read from the repo.
Raw inputs (calls.jsonl, samples.jsonl, corpus.jsonl) come from the release archives listed in data/MANIFEST.md;
their paths are passed in, never assumed.
"""
import glob
import gzip
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(REPO, "experiments", "e15-session-density", "analysis"))
import holds  # noqa: E402  (the sealed "holds N" definitions: added latency, excess, percentile)

E15_METAL = os.path.join(REPO, "experiments", "e15-session-density", "results", "metal")
LIBRARY = os.path.join(E15_METAL, "library.json")
INFRA_CLASS = "host_infra"
INTERP_STANDIN = ("opaque", "build")  # driver/corpus.go interpStandinClasses


def open_any(path):
    return gzip.open(path, "rt") if path.endswith(".gz") else open(path)


def read_jsonl(path):
    with open_any(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def sha256_plain(path):
    """sha256 of the uncompressed bytes (the corpus hashes in record.json are of corpus.jsonl)."""
    h = hashlib.sha256()
    with (gzip.open(path, "rb") if path.endswith(".gz") else open(path, "rb")) as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_corpus(path, expect_sha=None):
    if expect_sha is not None and sha256_plain(path) != expect_sha:
        raise ValueError(f"{path}: corpus sha256 differs from {expect_sha}")
    return read_jsonl(path)


def class_ratios(library_path=LIBRARY):
    """CPU per unit of run time for each class, from the library's measured invocations (cpu_ms / run_ms summed
    over a class's invocations). Stand-ins take the interpreter's; host_infra sleeps infra_sleep_frac of its work
    and runs the interpreter stand-in for the rest (driver/corpus.go Plan)."""
    lib = json.load(open(library_path))
    r = {c: sum(i["cpu_ms"] for i in inv) / float(sum(i["run_ms"] for i in inv)) for c, inv in lib["classes"].items()}
    interp = r[lib["standin"]["interpreter_class"]]
    for c in INTERP_STANDIN:
        r[c] = interp
    r[INFRA_CLASS] = (1.0 - lib["standin"]["infra_sleep_frac"]) * interp
    r["_default"] = interp  # a class with no entry replays as the interpreter stand-in
    return r


def cpu_fn(ratios):
    def cpu_ms(call):
        return float(call.get("work_ms", call["dur_ms"])) * ratios.get(call["class"], ratios["_default"])
    return cpu_ms


def index_corpus(sessions):
    """{session id: {call index: call}}: joins a rung's calls.jsonl (trace, call) back to the corpus."""
    return {s["session"]: {c["i"]: c for c in s["calls"]} for s in sessions}


def rung_calls(rung_dir):
    f = sorted(glob.glob(os.path.join(rung_dir, "calls.jsonl*")))
    if not f:
        raise FileNotFoundError(f"{rung_dir}: no calls.jsonl")
    return read_jsonl(f[0])


def rung_samples(rung_dir):
    f = sorted(glob.glob(os.path.join(rung_dir, "samples.jsonl*")))
    return read_jsonl(f[0]) if f else []


def window_excess(calls, baseline, index, cpu_ms):
    """The window's judged calls (in_window, ok) with their excess exactly as holds.excess_ms computes it, joined
    to the corpus for work and CPU. Returns a list of dicts: class, excess_ms, cpu_ms, dur_ms."""
    med, gm = baseline["class_medians"], baseline["global_median_ms"]
    out = []
    for c in holds.window_ok_calls(calls):
        m = med.get(c["class"])
        e = holds.added_ms(c) - (gm if m is None else m)
        cc = index.get(c["trace"], {}).get(c["call"])
        if cc is None:
            raise KeyError(f"call {c['trace']}#{c['call']} is not in the corpus")
        out.append({"class": c["class"], "excess_ms": e, "cpu_ms": cpu_ms(cc), "dur_ms": float(cc["dur_ms"])})
    return out


def limit_ms(baseline):
    """SPEC §8 condition 4's primary limit: max(3 B, 50 ms), B = the arm's N = 1 excess p95."""
    return max(holds.P95_FACTOR * baseline["excess_p95_ms"], holds.EXCESS_FLOOR_MS)


def window_mean(samples, record, key):
    """Mean of a 1 Hz sample field over the rung's measured window (t in [warmup, warmup + window))."""
    w0, w1 = record["warmup_s"], record["warmup_s"] + record["window_s"]
    v = [s[key] for s in samples if w0 <= s.get("t", -1) < w1 and s.get(key) is not None]
    return sum(v) / len(v) if v else None


def vm_mem_window(samples, record):
    """Window means of the live VMs' summed memory.current (bytes) and of their count."""
    w0, w1 = record["warmup_s"], record["warmup_s"] + record["window_s"]
    tot, cnt, k = 0.0, 0.0, 0
    for s in samples:
        if w0 <= s.get("t", -1) < w1 and isinstance(s.get("vm_mem"), dict):
            tot += sum(s["vm_mem"].values())
            cnt += len(s["vm_mem"])
            k += 1
    return (tot / k, cnt / k) if k else (None, None)
