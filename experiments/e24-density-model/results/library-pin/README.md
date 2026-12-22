# The command library at A′'s pinned clock (SPEC §6, revision 2026-12-22b)

Measured 2026-12-22 20:55–21:10Z on the metal rig with `rig/measure-pin.sh` (6bd7208), which runs E15's
`results/calibration/measure_library.sh` (sha256 `bcecc5b70797…`) on E15's own stack, 5 reps of every invocation in
one resident 1024 MiB VM, timed in the guest:

- `shipped/`: shipped clocks, the control. `library-shipped-control.json` is built from it with E15's
  `results/metal/build_library.py`. Its run_ms matches E15's metal library (`../../e15-session-density/results/metal/library.json`)
  within 1.5% per class (most classes 1.000): the tool measures today what it measured in November.
- `pin2700/`: every cpufreq policy pinned at 2700000 kHz (`turbo.sh pin`). `../../library/library-pin2700.json` is
  built from it the same way: E15's metal library's invocations, exits, nominal times and stand-in block, with run_ms
  and cpu_ms replaced by these medians. That is the library A′'s point replays.

Pinned over shipped run_ms, summed per class: 1.30–1.41 for every CPU-bound class (read 1.33, write 1.30, search 1.36,
test 1.39, interpreter 1.41, lint_check 1.37, vcs 1.38, shell_read 1.39, file_ops 1.38, network 1.41, unparsed 1.41,
other 1.41; the clock ratio 3800/2700 is 1.41), wait 1.00 and process 1.01 (sleep-dominated).
`*-vs-aws.txt` are build_library.py's per-class comparisons with the AWS values, as it prints them.
