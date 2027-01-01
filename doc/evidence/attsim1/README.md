# ATTSIM1: a fast aircraft model for the guidance laws, fitted to X-Plane's SR22

fix-gateway#774. Every guidance law change used to wait for a simulator session. `tests/sr22_model.py` is X-Plane's SR22 on its own servos as a point mass with a speed. It is fitted to the two recordings of 2026-12-26, ATTPROBE1's flight 1 and ATTX1's flight. The mode tests of `tests/plugins/guidance/test_attitude.py` now run on it as well as on ATTX1's `AttitudeFlown`, on every pull request. It flew ATTX1's 326 s of steps in 3.1 s on the NAS sandbox.

![The model flown open loop on X-Plane's recorded commands, against X-Plane](attsim1_replay.png)

The figure above is the airframe alone. The pitch and bank X-Plane was told went into the model from the recorded state, with nothing closing the loop.

## A finding first: ATTX1's climb was not 12% short on the altimeter

ATTX1 reported VS +500 flying 429 to 445 fpm. That rate came from `local_vy`, the geometric rate. The guidance computer reads `VS`, and on the bus `VS` is X-Plane's VSI (`vh_ind_fpm`), which is the rate of the indicated altitude to within 4 fpm (table below). On the measure the law flies, it held:

| Step | Altimeter rate (what the law read) | Geometric rate (`local_vy`) | d(indicated altitude)/dt |
|---|---|---|---|
| VS -500, steady part | -485 | -511 | -487 |
| VS +500, steady part | +482 | +439 | +482 |
| VS -1,000, steady part | -985 | -1,040 | -989 |

That is 97%, 96% and 98.5%. The two rates parted by 26 to 55 fpm with the speed changing. In level flight they parted by about 60 fpm: the altimeter held while the geometric height fell. That is what holding a pressure altitude through X-Plane's weather looks like. ATTLAW1's first case, "within 5% while the speed changes", already holds on the altimeter, in X-Plane and on the model (`test_vs_holds_the_selected_rate_within_5_percent_while_the_speed_changes`). The 3 to 4% that is left is the pitch lag: the law integrates through X-Plane's 2.1 s attitude lag and trails by that lag times the pitch rate the speed change needs.

## The model

| Part | Form | Constants (`fit.py`, `fit.txt`) | From |
|---|---|---|---|
| Pitch | first-order lag on the commanded pitch, from the next 10 Hz cycle | `PITCH_TAU_S` 2.1 (a transport delay was tried; the best was 0) | ATTPROBE1's six +/-3 deg steps |
| Bank | second-order lag, settling `BANK_PAST` beyond the command | `ROLL_WN` 1.25 rad/s, `ROLL_ZETA` 0.6, `BANK_PAST` 0.03; rms 0.94 deg; peaks +0.5, +0.7 deg on the steps, -0.3 deg on the turns | ATTPROBE1's +/-15 deg steps, ATTX1's two HDG turns |
| Lift | `n = LIFT_K V^2 (alpha - ALPHA0)`, alpha = pitch less flight path | `LIFT_K` 0.002374, `ALPHA0_DEG` -3.95; rms 0.015 g | regression, 17,003 servos-on samples of both flights |
| Speed | `dV/dt = A/V - B V^2 - C n^2/V^2 - g sin(gamma)`, throttle 0.58 | `THRUST_A` 94.95, `DRAG_B` 1.238e-4, `DRAG_C` 942.6; rms 0.031 m/s^2; level at 171 kt TAS | the same samples |
| Trim | X-Plane's electric trim, perfect | a pitch error growing with the speed off a lagging trimmed speed was tried; its best size was none at every lag from 4 to 30 s | ATTX1's three vertical steps, replayed |
| Altimeter | the indicated altitude lags the height; `VS` is its rate | `ALT_LAG_S` 1.0 | the VSI against `local_vy`, both flights |
| IAS | TAS over a constant | `TAS_PER_IAS` 1.123 | both flights (7,200 to 8,100 ft) |

The altimeter lag decided the large errors. Without it, the LVL recovery from ATTX1's hand-over climbed to +162 fpm on the model, against +1,022 on X-Plane, and the rate took 4.2 to 4.6 s to reach 90% against 2.4 to 3.0. With it, the numbers are +890 and 2.7 to 2.8 s. The law reads a rate 1 s old and keeps pulling.

## The model against the two recordings

### 1. ATTX1's steps: the guidance computer's law, closed loop

This branch's guidance computer flew the model through `attx1_flight.py`'s own steps, from the recorded hand-over state. The commands, the waits and the windows are the script's.

| Step | fpm | 90% after, s | Rate held, fpm | Pitch, deg | IAS, kt | Capture began, ft out | Overshoot, ft |
|---|---|---|---|---|---|---|---|
| descend 500 | -500 | 2.5 / 2.8 | -489 (-516 geometric) / -492 | -2.70 / -2.57 | 140 to 164 / 139 to 157 | 95 / 96 | 0 / 0 |
| climb 500 | 500 | 3.0 / 2.8 | 485 (441 geometric) / 487 | 0.76 / 1.13 | 161 to 145 / 157 to 147 | 95 / 96 | 0 / 0 |
| descend 1000 | -1000 | 2.4 / 2.7 | -990 (-1046 geometric) / -995 | -4.55 / -4.40 | 154 to 175 / 153 to 172 | - / - | - / - |

| Step | Level after, s | Most climb after, fpm | Then most descent, fpm |
|---|---|---|---|
| LVL from the hand-over | 4.1 / 3.0 | 1022 (1114 geometric) / 890 | -421 (-546 geometric) / -332 |

| Step | On the bug after, s | Most bank, deg |
|---|---|---|
| hdg right (+60) | 33.4 / 33.1 | 26.7 / 26.0 |
| hdg left (-90) | 50.6 / 43.2 | 26.8 / 26.4 |

Each cell is X-Plane / the model. The model's rate is set beside the altimeter's, which is what the law read.

### 2. ATTPROBE1's vertical speed loop, closed loop

The probe's own law (`attprobe.py` `vs_writes`: a 0.6 deg/s flight path ramp, the level pitch as feed-forward, a PI term on `local_vy`), on the model from the recorded state.

| Phase | fpm | 90% after, s | Held (second half), fpm | Most past the rate, fpm | IAS, kt |
|---|---|---|---|---|---|
| d500 | -500 | 5.8 / 7.4 | -497 (-397 altimeter) / -496 | 0 / 0 | 157 to 165 / 157 to 165 |
| lvl1 | 0 | - / - | 5 (116 altimeter) / 9 | 81 / 71 | 165 to 159 / 165 to 159 |
| d1000 | -1000 | 5.6 / 5.7 | -991 (-869 altimeter) / -990 | 147 / 136 | 159 to 174 / 159 to 173 |
| lvl2 | 0 | - / - | 28 (167 altimeter) / 36 | 140 / 139 | 174 to 165 / 174 to 165 |
| c500 | 500 | 3.8 / 3.9 | 480 (603 altimeter) / 481 | 63 / 53 | 165 to 148 / 165 to 148 |

Each cell is X-Plane / the model. The model's rate is set beside the geometric rate, which is what this law read. For a level phase, "most past" is the most rate either way after its first quarter.

### 3. One law change, on X-Plane and on the model

The change is from the guidance computer's law (`laws.fd_pitch`: the pitch plus the flight path error, no integral) to the probe's PI law. That is the kind of change ATTLAW1 makes. X-Plane flew each law once: ATTX1 the first, ATTPROBE1 the second. The model flew both through ATTPROBE1's phases.

| fpm | X-Plane 90% after, s | Model 90% after, s | X-Plane held, % | Model held, % | Model most past, fpm |
|---|---|---|---|---|---|
| -500 | 2.5 / 5.8 | 2.7 / 7.4 | 98 / 99 | 100 / 99 | 42 / 0 |
| 500 | 3.0 / 3.8 | 2.9 / 3.9 | 97 / 96 | 97 / 96 | 35 / 53 |
| -1000 | 2.4 / 5.6 | 2.8 / 5.7 | 99 / 99 | 100 / 99 | 116 / 136 |

Each cell is `fd_pitch` / the PI law. Both move the same way. The PI law is slower to 90% of the rate on X-Plane (by 0.8 to 3.3 s) and on the model (by 1.0 to 4.7 s), and the held rate is the same within 1 to 3% under either law on both. ATTLAW1's own change is not written yet; its sim-bench flight is the place to set it beside the model the same way.

## What the old stand-in could not show

ATTLAW1's two failing cases run as strict expected failures on the model. Each must pass, and lose its marker, when ATTLAW1 fixes the law:

| Case | `AttitudeFlown` | The model | X-Plane |
|---|---|---|---|
| LVL from ATTX1's hand-over (-9.4 deg, -1,946 fpm, 95 KIAS): most climb after | +25 fpm | +870 fpm | +1,022 fpm |
| HDG through 60 deg, 25 deg limit: most bank | 25.0 deg | 26.5 deg | 26.7 deg |

## The bounds in CI

`test_the_model_flies_attx1s_descent_and_climb_inside_the_fit` flies ATTX1's VS -500 and VS +500 captures from 7,880 ft and 140 KIAS. It holds the model to ATTX1's recording within 3% of the rate, 0.4 deg of the pitch and 8 kt of the IAS at the capture. `test_five_minutes_of_flight_take_under_five_seconds` times 300 s of a climb, a capture and a turn, through the guidance computer and the model: 2.1 s here. Under coverage it runs untimed.

## What it does not get right

- **The left turn is quicker than X-Plane's:** 43 s against 51 s to the bug, while the right turn matches (33 s). X-Plane's left and right turns differ; the model is symmetric.
- **The climb's pitch is 0.37 deg high,** half of it because the model climbs at the altimeter's 487 fpm while X-Plane's geometric rate was 441.
- **X-Plane's steady pitch error.** In ATTPROBE1, X-Plane flew 0.2 to 0.3 deg below its commanded pitch (the right column of the figure). In ATTX1 the bus's `PITCH` read 0.15 to 0.2 deg above the truth `pitch`, so the law saw almost none. The model has neither. Closed loop it does not show: the PI law's integral absorbs it, and `fd_pitch` adds its step to the pitch it reads.
- **The IAS after the 500 fpm descent is 7 kt low,** because X-Plane's geometric descent was steeper than the model's.
- **Out of the fit:** one altitude band (one density), one throttle setting (`power` is not read), no wind, no sideslip, no stall, the weather's gap between the altimeter and the height, a second airframe, speeds below 95 KIAS. JSBSim was not needed.

## Regenerate

From the repository root:

```sh
(cd doc/evidence/attsim1 && python3 fit.py > fit.txt)            # the constants (numpy)
(cd doc/evidence/attsim1 && python3 plot_replay.py attsim1_replay.png > replay.txt)
PYTHONPATH=.:src python3 doc/evidence/attsim1/compare.py doc/evidence/attsim1/compare.md
```

`compare.py` imports the guidance computer and the test harness, so it needs the test environment (the `database` fixture's setup, done in the script).
