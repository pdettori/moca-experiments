| check | value | verdict |
|---|---|---|
| cross-check (rungs 1-3) | 1.033, 1.038, 0.993 | holds |
| criterion 1 (+45 s saving >= 0.15) | 0.715 (+15 s 0.340) | holds |
| criterion 2 (latency, restore) | 16 + 14 checks, 2 fails | fails |
| criterion 3 (VMM CPU <= 1.10, host busy <= +2) | 1.001, 0.24 points | holds |
| criterion 4 (failures) | 0 | holds |
| control repeatability (rung 1 vs E20 rung 3) | 0.004 | holds |

| prediction | verdict |
|---|---|
| 1 | holds |
| 2 | fails |
| 3 | holds |
| 4 | fails |
| 5 | holds |
| 6 | holds |
| 7 | holds |
| 8 | holds |
