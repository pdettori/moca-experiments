"""The driver's per-call plans (schedule -plan), computed once per (corpus, seed, library) and cached."""
import hashlib
import json
import os
import subprocess

from inputs import read_jsonl, sha256_plain
from population import SCHEDULE_BIN


class Plans:
    def __init__(self, cache_dir, binary=SCHEDULE_BIN):
        self.cache_dir, self.binary = cache_dir, binary
        os.makedirs(cache_dir, exist_ok=True)
        self.mem = {}

    def get(self, corpus_path, seed, library_path):
        key = (sha256_plain(corpus_path), int(seed), sha256_plain(library_path))
        if key in self.mem:
            return self.mem[key]
        name = hashlib.sha256(json.dumps(key).encode()).hexdigest()[:20] + ".jsonl"
        f = os.path.join(self.cache_dir, name)
        if not os.path.exists(f):
            p = subprocess.run([self.binary, "-plan", "-corpus", corpus_path, "-library", library_path,
                                "-seed", str(seed)], capture_output=True, text=True, check=True)
            tmp = f"{f}.{os.getpid()}.tmp"  # one per process: parallel runs may fill the same entry
            with open(tmp, "w") as w:
                w.write(p.stdout)
            os.replace(tmp, f)
        d = {(r["trace"], r["i"]): r for r in read_jsonl(f)}
        self.mem[key] = d
        return d


def plan_cpu_fn(plan, index):
    """cpu_ms(corpus call) from the plan: the call is found by identity in the corpus index."""
    by_id = {}
    for trace, calls in index.items():
        for i, c in calls.items():
            by_id[id(c)] = (trace, i)

    def cpu_ms(c):
        return float(plan[by_id[id(c)]]["cpu_ms"])
    return cpu_ms
