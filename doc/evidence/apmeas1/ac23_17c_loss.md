# APMEAS1: 9.11's wrong-law cases by AC 23-17C's method

From `doc/evidence/apmeas1/ac23_17c_loss.py`, on ATTSIM1's fitted SR22 (`tests/sr22_model.py`). The pitch law is replaced by one asking -10 deg, as in `doc/evidence/attbound1/residual.py`. Each row is a moment the pilot's recognition could be claimed; the fault flies on for the delay, then a constant-g pull-out. Rows marked *assumed* are assumptions about a monitoring pilot for Safety and Compliance to accept or change, not measurements. The *release* rows at 0.25 g are residual.py's own figures.

## 1. Out of ALT hold, 145 KTAS (cruise)

AC 23-17C delay for this regime: **3 s**. Loss is below the held altitude or the path it should have flown, in ft, at the bottom of the pull-out.

| Recognition | at | then | 1 s, 0.25 g | 1 s, 0.5 g | 3 s, 0.25 g | 3 s, 0.5 g |
|---|---|---|---|---|---|---|
| alert: none before the release | - | - | - | - | - | - |
| release: Past selected altitude | 10.6 s | 246 ft, -2650 fpm, -9.7 deg | 418 | 355 | 517 | 450 |
| assumed: VSI 500 fpm off the mode's rate | 3.5 s | 17 ft, -819 fpm, -3.8 deg | 57 | 45 | 147 | 116 |
| assumed: pitch 5 deg from where it was | 4.5 s | 34 ft, -1164 fpm, -5.1 deg | 96 | 76 | 203 | 161 |
| assumed: 100 ft off the altitude or path | 7.0 s | 101 ft, -2066 fpm, -8.2 deg | 231 | 184 | 337 | 279 |

## 2. VS -500 toward 3,000 ft, 145 KTAS (descent)

AC 23-17C delay for this regime: **3 s**. Loss is below the held altitude or the path it should have flown, in ft, at the bottom of the pull-out.

| Recognition | at | then | 1 s, 0.25 g | 1 s, 0.5 g | 3 s, 0.25 g | 3 s, 0.5 g |
|---|---|---|---|---|---|---|
| alert: AP MISTRACK | 12.2 s | 299 ft, -2856 fpm, -9.9 deg | 482 | 410 | 565 | 492 |
| release: Rate far from target | 15.0 s | 410 ft, -2914 fpm, -10.0 deg | 599 | 525 | 683 | 607 |
| assumed: VSI 500 fpm off the mode's rate | 3.3 s | 18 ft, -1312 fpm, -5.7 deg | 82 | 58 | 177 | 131 |
| assumed: pitch 5 deg from where it was | 4.9 s | 47 ft, -1885 fpm, -7.6 deg | 157 | 115 | 254 | 195 |
| assumed: 100 ft off the altitude or path | 6.8 s | 100 ft, -2427 fpm, -9.0 deg | 249 | 191 | 338 | 272 |

## 3. VS -1,000 toward 3,000 ft, 145 KTAS (descent)

AC 23-17C delay for this regime: **3 s**. Loss is below the held altitude or the path it should have flown, in ft, at the bottom of the pull-out.

| Recognition | at | then | 1 s, 0.25 g | 1 s, 0.5 g | 3 s, 0.25 g | 3 s, 0.5 g |
|---|---|---|---|---|---|---|
| alert: AP MISTRACK | 12.5 s | 272 ft, -2930 fpm, -10.0 deg | 454 | 379 | 522 | 446 |
| release: Rate far from target | 14.9 s | 350 ft, -2966 fpm, -10.0 deg | 536 | 460 | 605 | 527 |
| assumed: VSI 500 fpm off the mode's rate | 3.2 s | 18 ft, -1819 fpm, -7.3 deg | 115 | 75 | 198 | 139 |
| assumed: pitch 5 deg from where it was | 6.1 s | 79 ft, -2583 fpm, -9.3 deg | 232 | 169 | 304 | 234 |
| assumed: 100 ft off the altitude or path | 6.9 s | 100 ft, -2681 fpm, -9.5 deg | 261 | 195 | 331 | 261 |

## 4. LVL from ATTX1's hand-over, the law asking -10 deg

AC 23-17C delay for this regime: **1 s (manoeuvring)**. Loss is below the altitude at the press, in ft, at the bottom of the pull-out.

| Recognition | at | then | 1 s, 0.25 g | 1 s, 0.5 g | 3 s, 0.25 g | 3 s, 0.5 g |
|---|---|---|---|---|---|---|
| alert: none before the release | - | - | - | - | - | - |
| release: Air data lost | 6.1 s | 295 ft, -2660 fpm, -10.0 deg | 463 | 402 | 556 | 493 |
| assumed: no recovery 3 s after the press | 3.0 s | 159 ft, -2606 fpm, -9.9 deg | 322 | 262 | 413 | 352 |

## 5. The same, the provider's bounds alone (the guidance computer's air-data check stubbed)

AC 23-17C delay for this regime: **1 s (manoeuvring)**. Loss is below the altitude at the press, in ft, at the bottom of the pull-out.

| Recognition | at | then | 1 s, 0.25 g | 1 s, 0.5 g | 3 s, 0.25 g | 3 s, 0.5 g |
|---|---|---|---|---|---|---|
| alert: none before the release | - | - | - | - | - | - |
| release: Rate far from target | 10.0 s | 470 ft, -2717 fpm, -10.0 deg | 644 | 580 | 739 | 673 |
| assumed: no recovery 3 s after the press | 3.0 s | 159 ft, -2606 fpm, -9.9 deg | 322 | 262 | 413 | 352 |

## 6. LVL from ATTX1's hand-over, the law asking -2.5 deg

AC 23-17C delay for this regime: **1 s (manoeuvring)**. Loss is below the altitude at the press, in ft, at the bottom of the pull-out.

| Recognition | at | then | 1 s, 0.25 g | 1 s, 0.5 g | 3 s, 0.25 g | 3 s, 0.5 g |
|---|---|---|---|---|---|---|
| alert: none before the release | - | - | - | - | - | - |
| release: Past selected altitude | 20.6 s | 390 ft, -595 fpm, -2.5 deg | 406 | 403 | 425 | 422 |
| assumed: no recovery 3 s after the press | 3.0 s | 144 ft, -1833 fpm, -5.5 deg | 211 | 191 | 234 | 224 |

## 7. Approach stand-in: ALT hold at 95 KIAS, as at an MDA

AC 23-17C delay for this regime: **1 s (approach)**. Loss is below the held altitude or the path it should have flown, in ft, at the bottom of the pull-out.

| Recognition | at | then | 1 s, 0.25 g | 1 s, 0.5 g | 3 s, 0.25 g | 3 s, 0.5 g |
|---|---|---|---|---|---|---|
| alert: none before the release | - | - | - | - | - | - |
| release: Past selected altitude | 11.0 s | 247 ft, -2600 fpm, -9.7 deg | 412 | 351 | 509 | 445 |
| assumed: VSI 500 fpm off the mode's rate | 3.7 s | 14 ft, -804 fpm, -3.1 deg | 52 | 41 | 140 | 110 |
| assumed: pitch 5 deg from where it was | 4.1 s | 20 ft, -935 fpm, -3.7 deg | 66 | 52 | 161 | 127 |
| assumed: 100 ft off the altitude or path | 7.4 s | 103 ft, -2079 fpm, -8.3 deg | 231 | 185 | 334 | 277 |

## 8. Approach stand-in: VS -500 at 95 KIAS, as on a 3 deg path

AC 23-17C delay for this regime: **1 s (approach)**. Loss is below the held altitude or the path it should have flown, in ft, at the bottom of the pull-out.

| Recognition | at | then | 1 s, 0.25 g | 1 s, 0.5 g | 3 s, 0.25 g | 3 s, 0.5 g |
|---|---|---|---|---|---|---|
| alert: AP MISTRACK | 12.3 s | 295 ft, -2817 fpm, -9.9 deg | 474 | 404 | 556 | 484 |
| release: Rate far from target | 15.1 s | 405 ft, -2877 fpm, -10.0 deg | 589 | 517 | 672 | 598 |
| assumed: VSI 500 fpm off the mode's rate | 3.4 s | 18 ft, -1310 fpm, -5.6 deg | 82 | 58 | 176 | 130 |
| assumed: pitch 5 deg from where it was | 4.6 s | 38 ft, -1735 fpm, -7.1 deg | 137 | 99 | 232 | 177 |
| assumed: 100 ft off the altitude or path | 7.0 s | 103 ft, -2420 fpm, -9.1 deg | 250 | 193 | 336 | 272 |
