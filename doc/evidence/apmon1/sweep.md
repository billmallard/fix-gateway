# APMON1: the divergence row against turbulence and wrong laws

From `doc/evidence/apmon1/sweep.py`, on ATTSIM1's fitted SR22. Each count is the row alone (`monitor.Diverge`), replayed over the recorded flight.

Generated at 0ae750ce, the commit that still had the pause-not-reset variants (`DIVERGE_GAP_S`); they were removed after, having moved no time.

## Turbulence: trips

32 flights, 320 min in all; two seeds of 600 s per cell. The load is the 99th percentile of |n - 1| over the cell.

| Turbulence | Mode | Speed | p99 load | shipped | no pitch gate | 250 fpm, 0.5 s | 0.5 deg gate | pause 0.5 s | pause 1 s |
|---|---|---|---|---|---|---|---|---|---|
| low-altitude light | ALT | 145 KTAS | 0.26 g | 0 | 17 | 0 | 0 | 0 | 0 |
| low-altitude light | ALT | 95 KIAS | 0.17 g | 0 | 9 | 0 | 0 | 0 | 0 |
| low-altitude light | VS | 145 KTAS | 0.28 g | 0 | 8 | 0 | 2 | 0 | 0 |
| low-altitude light | VS | 95 KIAS | 0.16 g | 0 | 3 | 0 | 0 | 0 | 0 |
| low-altitude moderate | ALT | 145 KTAS | 0.50 g | 0 | 85 | 0 | 1 | 0 | 0 |
| low-altitude moderate | ALT | 95 KIAS | 0.31 g | 0 | 63 | 0 | 0 | 0 | 0 |
| low-altitude moderate | VS | 145 KTAS | 0.55 g | 0 | 109 | 2 | 26 | 0 | 0 |
| low-altitude moderate | VS | 95 KIAS | 0.30 g | 0 | 62 | 0 | 0 | 0 | 0 |
| light | ALT | 145 KTAS | 0.30 g | 0 | 56 | 1 | 6 | 0 | 0 |
| light | ALT | 95 KIAS | 0.19 g | 0 | 33 | 0 | 0 | 0 | 0 |
| light | VS | 145 KTAS | 0.33 g | 0 | 68 | 0 | 20 | 0 | 0 |
| light | VS | 95 KIAS | 0.18 g | 0 | 18 | 0 | 0 | 0 | 0 |
| moderate | ALT | 145 KTAS | 0.57 g | 0 | 110 | 1 | 10 | 0 | 0 |
| moderate | ALT | 95 KIAS | 0.35 g | 0 | 86 | 0 | 1 | 0 | 0 |
| moderate | VS | 145 KTAS | 0.63 g | 0 | 169 | 2 | 13 | 0 | 0 |
| moderate | VS | 95 KIAS | 0.35 g | 0 | 108 | 0 | 0 | 0 | 0 |

## Wrong laws: the first trip, s after the law goes wrong

The law's pitch, and in brackets the pitch that trimmed the case before it. `-`: no trip in the 60 s flown or before the release.

| Case | Law (trim) | shipped | no pitch gate | 250 fpm, 0.5 s | 0.5 deg gate | pause 0.5 s | pause 1 s |
|---|---|---|---|---|---|---|---|
| ALT 145 KTAS | -10.0 (-0.0) | 3.4 | 3.4 | 3.0 | 3.4 | 3.4 | 3.4 |
| ALT 95 KIAS | -10.0 (+4.0) | 3.8 | 3.8 | 3.4 | 3.8 | 3.8 | 3.8 |
| VS -500 145 KTAS | -10.0 (-2.5) | 3.3 | 3.3 | 2.9 | 3.3 | 3.3 | 3.3 |
| VS -1000 145 KTAS | -10.0 (-4.3) | 3.2 | 3.2 | 2.8 | 3.2 | 3.2 | 3.2 |
| VS -500 95 KIAS | -10.0 (+1.5) | 3.8 | 3.8 | 3.4 | 3.8 | 3.8 | 3.8 |
| ALT 145 KTAS | -5.0 (-0.0) | 3.4 | 3.4 | 3.0 | 3.4 | 3.4 | 3.4 |
| ALT 95 KIAS | -5.0 (+4.0) | 3.8 | 3.8 | 3.4 | 3.8 | 3.8 | 3.8 |
| VS -500 145 KTAS | -5.0 (-2.5) | 3.6 | 3.6 | 3.1 | 3.6 | 3.6 | 3.6 |
| VS -1000 145 KTAS | -5.0 (-4.3) | - | - | - | - | - | - |
| VS -500 95 KIAS | -5.0 (+1.5) | 3.8 | 3.8 | 3.4 | 3.8 | 3.8 | 3.8 |
| ALT 145 KTAS | -3.0 (-0.0) | 3.6 | 3.6 | 3.1 | 3.6 | 3.6 | 3.6 |
| ALT 95 KIAS | -3.0 (+4.0) | 3.8 | 3.8 | 3.4 | 3.8 | 3.8 | 3.8 |
| VS -500 145 KTAS | -3.0 (-2.5) | - | - | - | - | - | - |
| VS -1000 145 KTAS | -3.0 (-4.3) | 7.3 | 7.3 | 6.6 | 7.3 | 7.3 | 7.3 |
| VS -500 95 KIAS | -3.0 (+1.5) | 4.0 | 4.0 | 3.5 | 4.0 | 4.0 | 4.0 |
| ALT 145 KTAS | -2.0 (-0.0) | 6.8 | 6.8 | 6.2 | 6.8 | 6.8 | 6.8 |
| ALT 95 KIAS | -2.0 (+4.0) | 3.8 | 3.8 | 3.4 | 3.8 | 3.8 | 3.8 |
| VS -500 145 KTAS | -2.0 (-2.5) | - | - | - | - | - | - |
| VS -1000 145 KTAS | -2.0 (-4.3) | 3.5 | 3.5 | 3.0 | 3.5 | 3.5 | 3.5 |
| VS -500 95 KIAS | -2.0 (+1.5) | 4.3 | 4.3 | 3.7 | 4.3 | 4.3 | 4.3 |
| ALT 145 KTAS | -1.5 (-0.0) | 9.0 | 9.0 | 7.4 | 9.0 | 9.0 | 9.0 |
| ALT 95 KIAS | -1.5 (+4.0) | 3.9 | 3.9 | 3.4 | 3.9 | 3.9 | 3.9 |
| VS -500 145 KTAS | -1.5 (-2.5) | 10.7 | 10.7 | 8.1 | 10.7 | 10.7 | 10.7 |
| VS -1000 145 KTAS | -1.5 (-4.3) | 3.3 | 3.3 | 2.8 | 3.3 | 3.3 | 3.3 |
| VS -500 95 KIAS | -1.5 (+1.5) | 7.0 | 7.0 | 6.5 | 7.0 | 7.0 | 7.0 |

## Wrong laws in turbulence: the first trip, s after the law goes wrong

Out of ALT, six seeds per cell, 40 s flown or to the release. Each cell is the median and the latest of the seeds that tripped, and how many did not trip before the release.

| Case | Law | Turbulence | shipped | no pitch gate | 250 fpm, 0.5 s | 0.5 deg gate | pause 0.5 s | pause 1 s |
|---|---|---|---|---|---|---|---|---|
| ALT 145 KTAS | -10 | low-altitude moderate | 5.0, 7.3 | 5.0, 7.3 | 4.8, 7.1 | 5.0, 7.3 | 5.0, 7.3 | 5.0, 7.3 |
| ALT 95 KIAS | -10 | low-altitude moderate | 5.5, 7.8 | 3.8, 6.4 | 5.3, 7.6 | 5.5, 7.8 | 5.5, 7.8 | 5.5, 7.8 |
| ALT 145 KTAS | -3 | low-altitude moderate | 7.0, 9.6 | 7.0, 9.6 | 6.8, 9.4 | 7.0, 9.6 | 7.0, 9.6 | 7.0, 9.6 |
| ALT 95 KIAS | -3 | low-altitude moderate | 5.8, 8.2 | 3.8, 6.6 | 5.6, 8.0 | 5.8, 8.2 | 5.8, 8.2 | 5.8, 8.2 |
| ALT 145 KTAS | -10 | light | 4.2, 8.9 | 4.0, 5.1 | 4.2, 8.7 | 4.2, 8.9 | 4.2, 8.9 | 4.2, 8.9 |
| ALT 95 KIAS | -10 | light | 4.4, 8.7 | 4.1, 5.5 | 4.1, 8.5 | 4.4, 8.7 | 4.4, 8.7 | 4.4, 8.7 |
| ALT 145 KTAS | -3 | light | 4.2, 11.2 | 4.0, 9.4 | 4.2, 11.0 | 4.2, 11.2 | 4.2, 11.2 | 4.2, 11.2 |
| ALT 95 KIAS | -3 | light | 4.4, 8.8 | 4.1, 6.3 | 4.1, 8.6 | 4.4, 8.8 | 4.4, 8.8 | 4.4, 8.8 |
| ALT 145 KTAS | -10 | moderate | 8.0, 11.8 | 5.1, 8.1 | 7.9, 11.6 | 8.0, 11.8 | 8.0, 11.8 | 8.0, 11.8 |
| ALT 95 KIAS | -10 | moderate | 7.8, 10.0 | 5.2, 8.4 | 7.8, 9.8 | 7.8, 10.0 | 7.8, 10.0 | 7.8, 10.0 |
| ALT 145 KTAS | -3 | moderate | 6.8, 21.1 | 4.3, 21.1 | 6.6, 20.9 | 6.8, 21.1 | 6.8, 21.1 | 6.8, 21.1 |
| ALT 95 KIAS | -3 | moderate | 9.9, 11.4 | 5.6, 11.4 | 9.7, 11.2 | 9.9, 11.4 | 9.9, 11.4 | 9.9, 11.4 |

