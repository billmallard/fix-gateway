# APMON1: the divergence row against turbulence and wrong laws

From `doc/evidence/apmon1/sweep.py`, on ATTSIM1's fitted SR22. Each count is the row alone (`monitor.Diverge`), replayed over the recorded flight.

## Turbulence: trips

32 flights, 320 min in all; two seeds of 600 s per cell. The load is the 99th percentile of |n - 1| over the cell.

| Turbulence | Mode | Speed | p99 load | shipped | no pitch gate | 250 fpm, 0.5 s | 0.5 deg gate |
|---|---|---|---|---|---|---|---|
| low-altitude light | ALT | 145 KTAS | 0.21 g | 0 | 11 | 0 | 0 |
| low-altitude light | ALT | 95 KIAS | 0.14 g | 0 | 8 | 0 | 0 |
| low-altitude light | VS | 145 KTAS | 0.21 g | 0 | 4 | 0 | 1 |
| low-altitude light | VS | 95 KIAS | 0.13 g | 0 | 0 | 0 | 0 |
| low-altitude moderate | ALT | 145 KTAS | 0.39 g | 0 | 69 | 1 | 2 |
| low-altitude moderate | ALT | 95 KIAS | 0.26 g | 0 | 49 | 0 | 1 |
| low-altitude moderate | VS | 145 KTAS | 0.41 g | 0 | 80 | 0 | 21 |
| low-altitude moderate | VS | 95 KIAS | 0.26 g | 0 | 47 | 0 | 0 |
| light | ALT | 145 KTAS | 0.23 g | 0 | 40 | 0 | 6 |
| light | ALT | 95 KIAS | 0.16 g | 0 | 25 | 0 | 0 |
| light | VS | 145 KTAS | 0.24 g | 0 | 29 | 0 | 14 |
| light | VS | 95 KIAS | 0.15 g | 0 | 4 | 0 | 0 |
| moderate | ALT | 145 KTAS | 0.44 g | 0 | 91 | 0 | 8 |
| moderate | ALT | 95 KIAS | 0.29 g | 0 | 73 | 0 | 1 |
| moderate | VS | 145 KTAS | 0.46 g | 0 | 132 | 1 | 18 |
| moderate | VS | 95 KIAS | 0.28 g | 0 | 74 | 0 | 0 |

## Wrong laws: the first trip, s after the law goes wrong

The law's pitch, and in brackets the pitch that trimmed the case before it. `-`: no trip in the 60 s flown or before the release.

| Case | Law (trim) | shipped | no pitch gate | 250 fpm, 0.5 s | 0.5 deg gate |
|---|---|---|---|---|---|
| ALT 145 KTAS | -10.0 (-0.0) | 3.4 | 3.4 | 3.0 | 3.4 |
| ALT 95 KIAS | -10.0 (+4.0) | 3.8 | 3.8 | 3.4 | 3.8 |
| VS -500 145 KTAS | -10.0 (-2.5) | 3.3 | 3.3 | 2.9 | 3.3 |
| VS -1000 145 KTAS | -10.0 (-4.3) | 3.2 | 3.2 | 2.8 | 3.2 |
| VS -500 95 KIAS | -10.0 (+1.5) | 3.8 | 3.8 | 3.4 | 3.8 |
| ALT 145 KTAS | -5.0 (-0.0) | 3.4 | 3.4 | 3.0 | 3.4 |
| ALT 95 KIAS | -5.0 (+4.0) | 3.8 | 3.8 | 3.4 | 3.8 |
| VS -500 145 KTAS | -5.0 (-2.5) | 3.6 | 3.6 | 3.1 | 3.6 |
| VS -1000 145 KTAS | -5.0 (-4.3) | - | - | - | - |
| VS -500 95 KIAS | -5.0 (+1.5) | 3.8 | 3.8 | 3.4 | 3.8 |
| ALT 145 KTAS | -3.0 (-0.0) | 3.6 | 3.6 | 3.1 | 3.6 |
| ALT 95 KIAS | -3.0 (+4.0) | 3.8 | 3.8 | 3.4 | 3.8 |
| VS -500 145 KTAS | -3.0 (-2.5) | - | - | - | - |
| VS -1000 145 KTAS | -3.0 (-4.3) | 7.3 | 7.3 | 6.6 | 7.3 |
| VS -500 95 KIAS | -3.0 (+1.5) | 4.0 | 4.0 | 3.5 | 4.0 |
| ALT 145 KTAS | -2.0 (-0.0) | 6.8 | 6.8 | 6.2 | 6.8 |
| ALT 95 KIAS | -2.0 (+4.0) | 3.8 | 3.8 | 3.4 | 3.8 |
| VS -500 145 KTAS | -2.0 (-2.5) | - | - | - | - |
| VS -1000 145 KTAS | -2.0 (-4.3) | 3.5 | 3.5 | 3.0 | 3.5 |
| VS -500 95 KIAS | -2.0 (+1.5) | 4.3 | 4.3 | 3.7 | 4.3 |
| ALT 145 KTAS | -1.5 (-0.0) | 9.0 | 9.0 | 7.4 | 9.0 |
| ALT 95 KIAS | -1.5 (+4.0) | 3.9 | 3.9 | 3.4 | 3.9 |
| VS -500 145 KTAS | -1.5 (-2.5) | 10.7 | 10.7 | 8.1 | 10.7 |
| VS -1000 145 KTAS | -1.5 (-4.3) | 3.3 | 3.3 | 2.8 | 3.3 |
| VS -500 95 KIAS | -1.5 (+1.5) | 7.0 | 7.0 | 6.5 | 7.0 |

