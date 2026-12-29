# APMEAS1: 9.11's wrong-law cases by AC 23-17C's method

From `doc/evidence/apmeas1/ac23_17c_loss.py`, on ATTSIM1's fitted SR22 (`tests/sr22_model.py`). The pitch law is replaced by one asking -10 deg, as in `doc/evidence/attbound1/residual.py`. Each row is a moment the pilot's recognition could be claimed; the fault flies on for the delay, then a constant-g pull-out. Rows marked *assumed* are assumptions about a monitoring pilot for Safety and Compliance to accept or change, not measurements. The *release* rows at 0.25 g are residual.py's own figures.

## 1. Out of ALT hold, 145 KTAS (cruise)

AC 23-17C delay for this regime: **3 s**. Loss is below the held altitude or the path it should have flown, in ft, at the bottom of the pull-out.

135 model KIAS when the law goes wrong.

| Recognition | at | then | 1 s, 0.25 g | 1 s, 0.5 g | 3 s, 0.25 g | 3 s, 0.5 g |
|---|---|---|---|---|---|---|
| alert: AP MISTRACK | 3.4 s | 16 ft, -786 fpm, -3.6 deg | 54 | 43 | 141 | 111 |
| release: Past selected altitude | 10.6 s | 247 ft, -2650 fpm, -9.7 deg | 418 | 355 | 517 | 450 |
| assumed: VSI 500 fpm off the mode's rate | 3.5 s | 17 ft, -819 fpm, -3.8 deg | 57 | 45 | 147 | 116 |
| assumed: pitch 5 deg from where it was | 4.5 s | 34 ft, -1164 fpm, -5.1 deg | 96 | 76 | 203 | 161 |
| assumed: 100 ft off the altitude or path | 7.0 s | 101 ft, -2066 fpm, -8.2 deg | 231 | 184 | 337 | 279 |

## 2. VS -500 toward 3,000 ft, 145 KTAS (descent)

AC 23-17C delay for this regime: **3 s**. Loss is below the held altitude or the path it should have flown, in ft, at the bottom of the pull-out.

153 model KIAS when the law goes wrong.

| Recognition | at | then | 1 s, 0.25 g | 1 s, 0.5 g | 3 s, 0.25 g | 3 s, 0.5 g |
|---|---|---|---|---|---|---|
| alert: AP MISTRACK | 3.3 s | 18 ft, -1312 fpm, -5.7 deg | 82 | 58 | 177 | 131 |
| release: Rate far from target | 15.0 s | 402 ft, -2771 fpm, -9.6 deg | 572 | 506 | 649 | 582 |
| assumed: VSI 500 fpm off the mode's rate | 3.3 s | 18 ft, -1312 fpm, -5.7 deg | 82 | 58 | 177 | 131 |
| assumed: pitch 5 deg from where it was | 4.9 s | 47 ft, -1885 fpm, -7.6 deg | 157 | 115 | 253 | 195 |
| assumed: 100 ft off the altitude or path | 6.8 s | 100 ft, -2427 fpm, -9.0 deg | 249 | 191 | 334 | 270 |

## 3. VS -1,000 toward 3,000 ft, 145 KTAS (descent)

AC 23-17C delay for this regime: **3 s**. Loss is below the held altitude or the path it should have flown, in ft, at the bottom of the pull-out.

161 model KIAS when the law goes wrong.

| Recognition | at | then | 1 s, 0.25 g | 1 s, 0.5 g | 3 s, 0.25 g | 3 s, 0.5 g |
|---|---|---|---|---|---|---|
| alert: AP MISTRACK | 3.2 s | 18 ft, -1819 fpm, -7.3 deg | 115 | 75 | 197 | 139 |
| release: Rate far from target | 14.9 s | 333 ft, -2769 fpm, -9.4 deg | 495 | 429 | 555 | 488 |
| assumed: VSI 500 fpm off the mode's rate | 3.2 s | 18 ft, -1819 fpm, -7.3 deg | 115 | 75 | 197 | 139 |
| assumed: pitch 5 deg from where it was | 6.3 s | 84 ft, -2598 fpm, -9.3 deg | 235 | 173 | 299 | 234 |
| assumed: 100 ft off the altitude or path | 6.9 s | 100 ft, -2655 fpm, -9.4 deg | 255 | 192 | 317 | 252 |

## 4. LVL from ATTX1's hand-over, the law asking -10 deg

AC 23-17C delay for this regime: **1 s (manoeuvring)**. Loss is below the altitude at the press, in ft, at the bottom of the pull-out.

103 model KIAS when the law goes wrong.

| Recognition | at | then | 1 s, 0.25 g | 1 s, 0.5 g | 3 s, 0.25 g | 3 s, 0.5 g |
|---|---|---|---|---|---|---|
| alert: AP MISTRACK | 4.0 s | 203 ft, -2627 fpm, -9.9 deg | 368 | 307 | 459 | 397 |
| release: Air data lost | 6.1 s | 295 ft, -2660 fpm, -10.0 deg | 463 | 402 | 556 | 493 |
| assumed: no recovery 3 s after the press | 3.0 s | 159 ft, -2606 fpm, -9.9 deg | 322 | 262 | 413 | 352 |

## 5. The same, the provider's bounds alone (the guidance computer's air-data check stubbed)

AC 23-17C delay for this regime: **1 s (manoeuvring)**. Loss is below the altitude at the press, in ft, at the bottom of the pull-out.

103 model KIAS when the law goes wrong.

| Recognition | at | then | 1 s, 0.25 g | 1 s, 0.5 g | 3 s, 0.25 g | 3 s, 0.5 g |
|---|---|---|---|---|---|---|
| alert: AP MISTRACK | 4.0 s | 203 ft, -2627 fpm, -9.9 deg | 368 | 307 | 459 | 397 |
| release: Rate far from target | 10.0 s | 470 ft, -2717 fpm, -10.0 deg | 644 | 580 | 739 | 673 |
| assumed: no recovery 3 s after the press | 3.0 s | 159 ft, -2606 fpm, -9.9 deg | 322 | 262 | 413 | 352 |

## 6. LVL from ATTX1's hand-over, the law asking -2.5 deg

AC 23-17C delay for this regime: **1 s (manoeuvring)**. Loss is below the altitude at the press, in ft, at the bottom of the pull-out.

103 model KIAS when the law goes wrong.

| Recognition | at | then | 1 s, 0.25 g | 1 s, 0.5 g | 3 s, 0.25 g | 3 s, 0.5 g |
|---|---|---|---|---|---|---|
| alert: none before the release | - | - | - | - | - | - |
| release: Past selected altitude | 20.6 s | 390 ft, -595 fpm, -2.5 deg | 406 | 403 | 425 | 422 |
| assumed: no recovery 3 s after the press | 3.0 s | 144 ft, -1833 fpm, -5.5 deg | 211 | 191 | 234 | 224 |

## 7. Approach stand-in: ALT hold at 95 KIAS, as at an MDA, throttle 0.30

AC 23-17C delay for this regime: **1 s (approach)**. Loss is below the held altitude or the path it should have flown, in ft, at the bottom of the pull-out.

95 model KIAS when the law goes wrong.

| Recognition | at | then | 1 s, 0.25 g | 1 s, 0.5 g | 3 s, 0.25 g | 3 s, 0.5 g |
|---|---|---|---|---|---|---|
| alert: AP MISTRACK | 3.8 s | 17 ft, -739 fpm, -1.3 deg | 51 | 42 | 132 | 105 |
| release: Past selected altitude | 11.3 s | 247 ft, -2512 fpm, -9.6 deg | 402 | 345 | 493 | 434 |
| assumed: VSI 500 fpm off the mode's rate | 4.0 s | 20 ft, -801 fpm, -1.7 deg | 58 | 47 | 142 | 113 |
| assumed: pitch 5 deg from where it was | 3.7 s | 16 ft, -709 fpm, -1.1 deg | 49 | 39 | 127 | 101 |
| assumed: 100 ft off the altitude or path | 7.5 s | 100 ft, -1969 fpm, -7.7 deg | 219 | 177 | 318 | 266 |

## 8. Approach stand-in: VS -500 at 95 KIAS, as on a path, throttle 0.18

AC 23-17C delay for this regime: **1 s (approach)**. Loss is below the held altitude or the path it should have flown, in ft, at the bottom of the pull-out.

94 model KIAS when the law goes wrong.

| Recognition | at | then | 1 s, 0.25 g | 1 s, 0.5 g | 3 s, 0.25 g | 3 s, 0.5 g |
|---|---|---|---|---|---|---|
| alert: AP MISTRACK | 3.8 s | 17 ft, -1243 fpm, -3.8 deg | 75 | 54 | 158 | 118 |
| release: Rate far from target | 15.8 s | 379 ft, -2625 fpm, -10.0 deg | 535 | 475 | 607 | 547 |
| assumed: VSI 500 fpm off the mode's rate | 4.0 s | 20 ft, -1305 fpm, -4.2 deg | 82 | 59 | 166 | 125 |
| assumed: pitch 5 deg from where it was | 3.6 s | 15 ft, -1181 fpm, -3.5 deg | 68 | 48 | 149 | 111 |
| assumed: 100 ft off the altitude or path | 7.6 s | 101 ft, -2289 fpm, -8.9 deg | 232 | 182 | 309 | 254 |
