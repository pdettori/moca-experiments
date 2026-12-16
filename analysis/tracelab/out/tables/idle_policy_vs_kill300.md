| order | profile | kill at 300 s: idle MiB | kill at 300 s: added ms | best kill at ≤ that memory: added ms | best kill at ≤ that latency: idle MiB | best pause at ≤ that memory: added ms | best pause at ≤ that latency: idle MiB |
|---|---|---|---|---|---|---|---|
| 4 | py_short | 67.0 | 1.9 | 2.84 ms (kill at 180 s) | 76.6 MiB (kill at 450 s) | 1.64 ms (pause at 60 s, kill at 600 s) | 64.1 MiB (pause at 120 s, kill at 450 s) |
| 4 | py_import | 67.0 | 3.25 | 4.86 ms (kill at 180 s) | 76.6 MiB (kill at 450 s) | 4.59 ms (pause at 120 s, kill at 450 s) | 72.2 MiB (pause at 300 s, kill at 450 s) |
| 4 | py_grep (low) | 67.0 | 1.64 | 2.46 ms (kill at 180 s) | 76.6 MiB (kill at 450 s) | 2.85 ms (pause at 120 s, kill at 450 s) | 72.2 MiB (pause at 300 s, kill at 450 s) |
| 4 | py_grep (high) | 67.0 | 73.4 | 109.91 ms (kill at 180 s) | 76.6 MiB (kill at 450 s) | 44.62 ms (pause at 60 s, kill at 600 s) | 58.0 MiB (pause at 35 s, kill at 450 s) |
| 0 | py_short | 54.1 | 1.9 | 2.84 ms (kill at 180 s) | 60.8 MiB (kill at 450 s) | 1.64 ms (pause at 60 s, kill at 600 s) | 52.6 MiB (pause at 120 s, kill at 450 s) |
| 0 | py_import | 54.1 | 3.25 | 4.86 ms (kill at 180 s) | 60.8 MiB (kill at 450 s) | 4.59 ms (pause at 120 s, kill at 450 s) | 57.9 MiB (pause at 300 s, kill at 450 s) |
| 0 | py_grep (low) | 54.1 | 1.64 | 2.46 ms (kill at 180 s) | 60.8 MiB (kill at 450 s) | 2.85 ms (pause at 120 s, kill at 450 s) | 57.9 MiB (pause at 300 s, kill at 450 s) |
| 0 | py_grep (high) | 54.1 | 73.4 | 109.91 ms (kill at 180 s) | 60.8 MiB (kill at 450 s) | 44.62 ms (pause at 60 s, kill at 600 s) | 48.6 MiB (pause at 35 s, kill at 450 s) |

