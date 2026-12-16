| order | profile | best latency gain % | at | best memory gain % | at | outcome |
|---|---|---|---|---|---|---|
| 4 | py_grep | -3.3 | pause at 35 s, kill at 45 s | -0.0 | pause at 35 s, kill at 45 s | kill, with a frontier timeout |
| 4 | py_import | 0.8 | pause at 35 s, kill at 60 s | 1.3 | pause at 35 s, kill at 60 s | kill, with a frontier timeout |
| 4 | py_short | 13.2 | pause at 35 s, kill at 120 s | 9.8 | pause at 120 s, kill at 300 s | kill, with a frontier timeout |
| 4 | read | 25.0 | pause at 60 s, kill at 300 s | 17.0 | pause at 60 s, kill at 300 s | step 3: replay the traces under load |
| 4 | shell_read | 25.7 | pause at 60 s, kill at 300 s | 17.0 | pause at 60 s, kill at 300 s | step 3: replay the traces under load |
| 4 | write | 26.8 | pause at 60 s, kill at 300 s | 17.5 | pause at 60 s, kill at 300 s | step 3: replay the traces under load |
| 4 | trace-weighted | 14.4 | pause at 120 s, kill at 300 s | 11.0 | pause at 120 s, kill at 300 s | step 3: replay the traces under load |
| 0 | py_grep | -3.3 | pause at 35 s, kill at 45 s | -0.2 | pause at 35 s, kill at 45 s | kill, with a frontier timeout |
| 0 | py_import | 0.8 | pause at 35 s, kill at 60 s | 0.6 | pause at 35 s, kill at 60 s | kill, with a frontier timeout |
| 0 | py_short | 11.2 | pause at 120 s, kill at 300 s | 7.5 | pause at 120 s, kill at 300 s | kill, with a frontier timeout |
| 0 | read | 23.2 | pause at 60 s, kill at 300 s | 13.2 | pause at 60 s, kill at 300 s | step 3: replay the traces under load |
| 0 | shell_read | 23.9 | pause at 60 s, kill at 300 s | 13.2 | pause at 60 s, kill at 300 s | step 3: replay the traces under load |
| 0 | write | 25.1 | pause at 60 s, kill at 300 s | 13.7 | pause at 60 s, kill at 300 s | step 3: replay the traces under load |
| 0 | trace-weighted | 13.5 | pause at 120 s, kill at 300 s | 8.5 | pause at 120 s, kill at 300 s | kill, with a frontier timeout |

