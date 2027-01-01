# AIRLAG1: the air-data check's reference starts on the indicator

fix-gateway#832. The air-data response check (`fixgw.plugins.guidance.monitor.AirData`,
`doc/flight_guidance.md` 3.6.4) compares the change of `VS` with the change of an inertial
vertical speed lagged 1 s as a VSI lags. Before this change the lagged reference started on the
flight path, with no rate. An indicator still catching up at the start read as a disagreement.

## NOPT1 f3, the recorded X-Plane flight

pyEfis `docs/evidence/nopt1/f3/truth.jsonl.gz`, 20 Hz, 660 s unpaused. At the unpause X-Plane's
VSI (`vs_ind`) read -881 fpm against an inertial -1,559 (`vy_ms`): 678 fpm off, and the VSI then
swung 420 fpm past the path the other way while it caught up.

| Check started each 1 s, judged 30 s (641 starts) | dev (`947485c5`) | this branch |
|---|---|---|
| On the flight path | 5 trip, the starts at 0, 1, 4, 5 and 6 s | 0 |
| On an ideal body-normal accelerometer (no `ALONG`) | 0 | 0 |

`replay_f3_dev.txt` and `replay_f3_branch.txt` hold the output, from:

```
PYTHONPATH=<dev>/src python3 doc/evidence/airlag1/replay_f3.py <pyEfis>/docs/evidence/nopt1/f3/truth.jsonl.gz 1 path
PYTHONPATH=src python3 doc/evidence/airlag1/replay_f3.py <pyEfis>/docs/evidence/nopt1/f3/truth.jsonl.gz 1 ANORM
```

The test `test_nopt1_f3s_air_start_is_not_air_data_lost_from_any_start` replays the first 120 s
(`tests/plugins/guidance/data/nopt1_f3_vsi.csv`); the provider's copy is replayed by
`tests/test_inner_loop_bounds.py::test_an_engage_in_nopt1_f3s_air_start_holds`. Both fail on dev.

## Stand-in phases (`tests/plugins/guidance/airlag.py`)

Kinematics every 0.1 s; the accelerometers read the specific force on the body's normal and
forward axes; the VSI is a first-order lag. Engages: a check started each 0.1 s from 2 s before
the manoeuvre (60 starts); takeoff and go-around: each 0.5 s from the phase's start (80 starts);
each judged 30 s. `sweep_dev.txt`, `sweep_branch.txt` and `sweep_branch_along.txt` hold the
output of `PYTHONPATH=src:. python3 doc/evidence/airlag1/sweep_phases.py [--along]`, run on dev's
`src` and this branch's. Starts that trip:

| Phase | VSI | Reference | dev | branch | branch, with `ALONG` |
|---|---|---|---|---|---|
| Engage in a 750 fpm/s pushover | 1 s | path | 34 of 60 | 0 | - |
| | 1 s | ANORM | 24 of 60 | 0 | 0 |
| Engage in LVL's 0.5 g pull from -3,000 fpm | 1 s | path | 36 of 60 | 0 | - |
| | 1 s | ANORM | 28 of 60 | 0 | 0 |
| Takeoff, 5.5 kt/s, 7.5 deg climb | 1 / 2 / 3 s | ANORM | 4 / 9 / 36 of 80 | 0 / 0 / 29 | 0 / 0 / 0 |
| Takeoff, 6 kt/s, 2 deg on the ground | 1 / 2 / 3 s | ANORM | 4 / 8 / 37 | 0 / 0 / 30 | 0 / 0 / 0 |
| Takeoff, 5 kt/s, 10 deg climb | 1 / 2 / 3 s | ANORM | 10 / 44 / 54 | 0 / 38 / 48 | 0 / 0 / 0 |
| Go-around, 1.5 m/s/s to +5 deg | 1 / 2 / 3 s | ANORM | 3 / 7 / 10 | 0 / 0 / 3 | 0 / 0 / 0 |
| Go-around, 2 m/s/s, -4 to +7 deg | 1 / 2 / 3 s | ANORM | 20 / 21 / 24 | 13 / 15 / 18 | 0 / 0 / 0 |
| Engage in the pushover | 2 / 3 s | path | 60 / 60 of 60 | 59 / 60 | - |
| Engage in the pull | 2 / 3 s | path | 60 / 60 | 40 / 60 | - |
| Engage in the pushover | 2 / 3 s | ANORM | 26 / 60 | 0 / 60 | 0 / 60 |
| Engage in the pull | 2 / 3 s | ANORM | 31 / 60 | 0 / 54 | 0 / 54 |

- **The start transient is gone** at a 1 s VSI, the done-when's case, on both references.
- **The trips left on `ANORM` alone in a takeoff or a go-around** come from starts on the roll or
  before the go-around as well as in the transient. The reference leaves out `sin(pitch)` times
  the acceleration along the body, 0.03 to 0.06 g here, against the 0.02 g of bias allowed. With
  `ALONG` the vertical acceleration is taken with the ball centred, and none trip at any VSI lag
  from 1 to 3 s. The lateral term, `ALAT sin(bank) cos(pitch)`, is still left out: a straight
  slip held 12 deg wing low or more trips the check with true air data, on dev as here (Safety
  and Compliance's probe on #857).
  Through the guidance computer with the flight director alone and a 3 s VSI
  (`test_fd_alone_keeps_its_bars_through_a_takeoff_and_a_go_around`), the bars stay with `ALONG`
  written. With it left out, the takeoff lost them at 34.1 s and the go-around at 12.0 s.
- **Not fixed: an indicator 2 s or slower in a hard change of rate.** An engage in the 750 fpm/s
  pushover or the 0.5 g pull still trips from nearly any start with a 2 or 3 s VSI, starts long
  before the manoeuvre included, on dev as on this branch. The allowance for an indicator's other
  lag is 1 s of the *reference's* rate at each end of the window, and the 1 s model has settled
  while a slower indicator is still moving. No tolerance was widened.

## A static frozen before the engage

VS 0 from the engage while the chase steepens the descent from -500 fpm at 100 fpm/s:

| Reference | dev | branch |
|---|---|---|
| Flight path | caught at 6.0 s | 6.0 s |
| ANORM | 9.4 s | 12.6 s: no window starts in the first 3 s on `ANORM` |

A static that freezes engaged is caught as before: the ATTLAW2 and FDAIR1 frozen-static tests
(`test_a_frozen_static_port_stops_the_command_air_data_lost`,
`test_fd_alone_takes_its_bars_away_on_a_frozen_static_as_fast_as_the_autopilot` and their
neighbours) pass unchanged.

## A pilot's pitch trim with the autopilot holding

Bill, flying the bench on 2026-12-29 at 00:07:06Z, moved the pitch trim with the autopilot
engaged, and the provider's check released "Air data lost". The bench journal holds only
`guidance: autopilot disconnected: Air data lost`; it logs warnings alone, and the provider gave
no numbers. It now logs them as a warning (`<provider>: inner loop: air data lost: VS ... in ...
s, flight path ...`).

On the SR22 model (`tests/sr22_model.py`), at 140 KTAS, level, the pitch driven 3 or 6 deg off
the held command at 2 or 6 deg/s, held 3 s, then taken back by the servo; at 2 s and 20 s after
the engage, both ways (`trimmed` in `tests/plugins/guidance/test_monitors.py`):

| VSI | path | ANORM |
|---|---|---|
| 1 s, 1.5 s | no trip | no trip |
| 2 s | settled 20 s: the 6 deg kick at 6 deg/s trips, both ways | no trip |
| 3 s | settled 20 s: every kick; 2 s after the engage: all but the 3 deg kicks at 2 deg/s | every 6 deg kick |

These are the same on dev: a settled engagement is not the start transient. X-Plane's `vs_ind`
lags its `vy_ms` by 0.9 to 1.1 s in f3's recovery. The provider reads a different dataref,
`sim/cockpit2/gauges/indicators/vvi_fpm_pilot`, whose lag has not been measured. So the bench
release is not explained: it was either the start transient, which this change removes, or a
pitch disturbance read through an indicator slower than about 2 s. The next release's logged
numbers will tell which.
