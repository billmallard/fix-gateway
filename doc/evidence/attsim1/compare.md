## 1. ATTX1's steps: the guidance computer's law, closed loop

| Step | fpm | 90% after, s | Rate held, fpm | Pitch, deg | IAS, kt | Capture began, ft out | Overshoot, ft |
|---|---|---|---|---|---|---|---|
| descend 500 | -500 | 2.5 / 2.8 | -489 (-516 geometric) / -492 | -2.70 / -2.57 | 140 to 164 / 139 to 157 | 95 / 96 | 0 / 0 |
| climb 500 | 500 | 3.0 / 2.8 | 485 (441 geometric) / 487 | 0.76 / 1.13 | 161 to 145 / 157 to 147 | 95 / 96 | 0 / 0 |
| descend 1000 | -1000 | 2.4 / 2.7 | -990 (-1046 geometric) / -995 | -4.55 / -4.40 | 154 to 175 / 153 to 172 | - / - | - / - |

Each cell is X-Plane / the model.

| Step | Level after, s | Most climb after, fpm | Then most descent, fpm |
|---|---|---|---|
| LVL from the hand-over | 4.1 / 3.0 | 1022 (1114 geometric) / 890 | -421 (-546 geometric) / -332 |

| Step | On the bug after, s | Most bank, deg |
|---|---|---|
| hdg right | 33.4 / 33.1 | 26.7 / 26.0 |
| hdg left | 50.6 / 43.2 | 26.8 / 26.4 |

The model flew these steps, 326 s of flight, in 3.1 s.

## 2. ATTPROBE1's vertical speed loop, closed loop

| Phase | fpm | 90% after, s | Held (second half), fpm | Most past the rate, fpm | IAS, kt |
|---|---|---|---|---|---|
| d500 | -500 | 5.8 / 7.4 | -497 (-397 altimeter) / -496 | 0 / 0 | 157 to 165 / 157 to 165 |
| lvl1 | 0 | - / - | 5 (116 altimeter) / 9 | 81 / 71 | 165 to 159 / 165 to 159 |
| d1000 | -1000 | 5.6 / 5.7 | -991 (-869 altimeter) / -990 | 147 / 136 | 159 to 174 / 159 to 173 |
| lvl2 | 0 | - / - | 28 (167 altimeter) / 36 | 140 / 139 | 174 to 165 / 174 to 165 |
| c500 | 500 | 3.8 / 3.9 | 480 (603 altimeter) / 481 | 63 / 53 | 165 to 148 / 165 to 148 |

Each cell is X-Plane / the model. For a level phase, "most past" is the most rate either way after its first quarter.

## 3. One law change, on X-Plane and on the model

| fpm | X-Plane 90% after, s | Model 90% after, s | X-Plane held, % | Model held, % | Model most past, fpm |
|---|---|---|---|---|---|
| -500 | 2.5 / 5.8 | 2.7 / 7.4 | 98 / 99 | 100 / 99 | 42 / 0 |
| 500 | 3.0 / 3.8 | 2.9 / 3.9 | 97 / 96 | 97 / 96 | 35 / 53 |
| -1000 | 2.4 / 5.6 | 2.8 / 5.7 | 99 / 99 | 100 / 99 | 116 / 136 |

Each cell is the guidance computer's law (`laws.fd_pitch`) / the probe's PI law. X-Plane's are two flights (ATTX1 for the first law, ATTPROBE1 for the second); the model's are one sequence, ATTPROBE1's phases, flown by each law.

