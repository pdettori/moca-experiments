| order | profile | best latency gain % | at | best memory gain % | at | outcome |
|---|---|---|---|---|---|---|
| 4 | py_grep | -3.3 | pause at 35 s, kill at 45 s | -0.0 | pause at 35 s, kill at 45 s | kill, with a frontier timeout |
| 4 | py_import | 4.5 | pause at 120 s, kill at 300 s | 4.5 | pause at 120 s, kill at 300 s | kill, with a frontier timeout |
| 4 | py_short | 23.1 | pause at 60 s, kill at 300 s | 17.0 | pause at 60 s, kill at 300 s | step 3: replay the traces under load |
| 4 | read | 22.2 | pause at 120 s, kill at 300 s | 17.0 | pause at 60 s, kill at 300 s | step 3: replay the traces under load |
| 4 | shell_read | 22.9 | pause at 60 s, kill at 300 s | 17.0 | pause at 60 s, kill at 300 s | step 3: replay the traces under load |
| 4 | write | 24.4 | pause at 60 s, kill at 300 s | 17.0 | pause at 60 s, kill at 300 s | step 3: replay the traces under load |
| 4 | trace-weighted | 16.4 | pause at 120 s, kill at 300 s | 11.0 | pause at 120 s, kill at 300 s | step 3: replay the traces under load |
| 0 | py_grep | -3.3 | pause at 35 s, kill at 45 s | -0.2 | pause at 35 s, kill at 45 s | kill, with a frontier timeout |
| 0 | py_import | 3.6 | pause at 120 s, kill at 300 s | 2.8 | pause at 120 s, kill at 300 s | kill, with a frontier timeout |
| 0 | py_short | 22.1 | pause at 120 s, kill at 300 s | 13.2 | pause at 60 s, kill at 300 s | step 3: replay the traces under load |
| 0 | read | 21.5 | pause at 120 s, kill at 300 s | 13.2 | pause at 60 s, kill at 300 s | step 3: replay the traces under load |
| 0 | shell_read | 21.9 | pause at 120 s, kill at 300 s | 13.2 | pause at 60 s, kill at 300 s | step 3: replay the traces under load |
| 0 | write | 22.8 | pause at 120 s, kill at 300 s | 13.2 | pause at 60 s, kill at 300 s | step 3: replay the traces under load |
| 0 | trace-weighted | 15.6 | pause at 120 s, kill at 300 s | 8.5 | pause at 120 s, kill at 300 s | kill, with a frontier timeout |

