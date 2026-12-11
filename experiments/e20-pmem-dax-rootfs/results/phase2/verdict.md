| check | value | verdict |
|---|---|---|
| cross-check (rungs 3, 4) | 1.024, 0.991 | holds |
| criterion 1 (+15 s saving >= 0.25) | 0.194 | fails |
| criterion 1b (+45 s saving >= 0.15) | 0.199 | holds |
| criterion 2 (latency, restore) | worst N=128 ('lease', 'py_shmem', 'second', 1.0527068744823431) | fails |
| criterion 3 (failures) | 0 | holds |
| control_nodax | 7 misses | fails |
| control_pin (rungs 4, 6 host totals) | 24497, 23974 MiB | holds |

| prediction | verdict |
|---|---|
| 1 | fails |
| 2 | holds |
| 3 | fails |
| 4 | holds |
| 5 | holds |
| 6 | holds |
| 7 | fails |
| 8 | fails |
| 9 | holds |
| 10 | fails |
