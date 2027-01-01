# ATTBOUND1: the provider's bounds and limits, and the residual measured

Board AER-9182, backlog `ATTBOUND1`. The design is `doc/flight_guidance.md` 9.11. Everything here runs
on ATTSIM1's fitted SR22 (`tests/sr22_model.py`) with this branch's guidance computer. No simulator
session was flown.

## The residual: `residual.py`, `residual.md`

```
PYTHONPATH=.:src python3 doc/evidence/attbound1/residual.py doc/evidence/attbound1/residual.md
```

From the repository root, about 10 s. The pitch law is replaced by one that asks -10 deg. The
provider's 0.2 g band slews that command, and the bound named in the table lets go. After the
release, the model flies the last command through the recognition time, as X-Plane holds what it
was last written. The pull-out is a constant 0.25 g from the rate reached, `vs^2 / (2 x 0.25 g)`,
as the estimates on fix-gateway#777 took it.

| Case | Released by | After | At the release | Total, 1 s / 3 s recognition | Estimate (9.11 before) |
|---|---|---|---|---|---|
| Out of ALT hold, 145 KTAS | Past selected altitude | 10.6 s | 205 ft below, -2,650 fpm | 418 / 517 ft lost | 8 s; 350 / 440 ft |
| VS -500 toward 3,000 ft | Rate far from target | 15.0 s | 364 ft below the path | 581 / 657 ft below the path | 13 s; about 400 ft before the pull-out |
| VS -1,000 toward 3,000 ft | Rate far from target | 14.9 s | 304 ft below the path | 512 / 572 ft below the path | as above |
| LVL from ATTX1's hand-over, law at -10 deg (Safety's C1) | Air data lost (the guidance computer's ATTLAW2 check, see below) | 6.1 s | 252 ft below the press | 463 / 556 ft below the press | none (missing from 9.11 before) |
| the same, the provider's bounds alone | Rate far from target | 10.1 s | 430 ft below the press | 649 / 744 ft below the press | |
| LVL from ATTX1's hand-over, law at -2.5 deg | Past selected altitude | 20.6 s | 380 ft below the press | 406 / 425 ft below the press | none |

Measured after ATTLAW2 (#801) was merged in, and again with VSLIM1's vertical-speed limit in (fix-gateway#813): the provider holds the VS cases' rate at about 2,770 fpm, where it reached 2,960 to 3,000, so they are 20 to 50 ft shallower (607 / 691 and 553 / 621 ft before). The ALT and LVL rows did not move: at 145 KTAS and 95 KIAS the rate does not reach the limit before the release. The LVL -10 deg case is released first by the guidance computer's accelerometer air-data check, on air data that is healthy: that check takes the path as the pitch, so in a dive at a held pitch it sees no vertical acceleration while the VS goes on building with the speed (a finding for ATTLAW2). The bounds-alone row is the same flight with that check stubbed out, and is the one to plan on.

The LVL rows are measured from the indicated altitude at the press (8,016 ft, as the guidance computer reads it); Safety's own run measured from the model's 7,984 ft height, 29 ft shallower. The ALT and VS cases are worse than estimated, mostly because the airplane's pitch lags its command (2.1 s on
X-Plane's SR22), which the estimates left out. The bound numbers are proposals for D5.

**What it does not cover.** The speeds pass the model's fit: 155 to 184 KIAS against the fitted 140,
at one density. The recognition time assumes the airplane goes on flying the last command, with
nothing trimming it away. The pull-out is a constant load factor, not flown.

## What the tests show

| Done-when | Test |
|---|---|
| a test for each bound and limit | `tests/test_inner_loop_bounds.py` (28): each bound's trip and the near miss beside it; both load-factor bands; the recovery's entry, unload and exit; per axis |
| the bounds on each provider | `tests/plugins/xplane/test_xplane_inner.py` (X-Plane's own altimeter, VSI, heading, track and TAS); `tests/standin_inner_loop.py` runs them for every attitude-level mode test |
| ALT at idle on ATTSIM1 settles at the minimum speed with no disconnect | `tests/plugins/guidance/test_bounds.py::test_alt_at_idle_on_attsim1_settles_at_the_minimum_speed_with_no_disconnect` |
| the mistrack row replayed on ATTX1's recording does not trip | `test_the_attitude_row_replayed_on_attx1_does_not_trip`: longest run 1.45 s, the bank at both HDG roll-ins; control `test_against_the_raw_command_attx1_would_have_tripped` |
| the residual's two cases measured and written into 9.11 | `residual.py` above; `test_a_law_diving_out_of_alt_hold_is_released_at_200_ft` and `test_a_law_diving_in_vs_toward_a_distant_altsel_is_released_on_the_rate` hold the release in CI |

## Changes beside the provider, and why

- **LVL's vertical target at attitude level** (`computer.py` `_lvl_press`, `laws.arrest_ft`). `VS 0`
  was sent with the altitude at the press as its limit. LVL's attitude-level law flies 0 fpm and
  never comes back to it, so a recovery from a dive overshot that limit, and the altitude bound
  released it: reverted on this branch, LVL from ATTX1's hand-over was let go and went on down
  542 ft. At attitude level the limit is now where the 0.2 g arrest is expected to stop
  (`|vs| x lag + vs^2 / 2a`), still fixed at the press. At target level it is unchanged: a limit
  re-taken from the airplane followed a climb up in SITLAP1's rehearsal (3.1's F10), and
  `test_lvl_holds_its_0_fpm_target_at_the_press_not_where_the_airplane_is` holds that.
- **`VS 0` takes `ALT`'s 200 ft band**, because it holds its limit as `ALT` holds its altitude.
  From ATTX1's hand-over, ATTSIM1's SR22 stopped 70 ft past the estimated stop and ATTLAW1's
  stand-in 13 ft short of it, which is too wide for 100 ft.
- **The altitude bound judges a new vertical target after the arrest time** (3 s, plus the rate at
  the change over 0.1 g). Without it, FGCSPD handing `ALT` back after a glide at idle, with the
  airplane 1,500 ft below and still descending, was released at once
  (`test_alt_and_lvl_at_idle_give_up_altitude_to_hold_the_minimum_speed[attitude-*]`).
- **The attitude row judges the band between the command and its `(s+1)^-2` response.** Against the
  response alone, a provider faster than it was flagged: ROLLIN1's reversal test on a stand-in
  that answers in a cycle sat 8 deg ahead. 3.6.1 makes that response the slowest allowed.
- **The guidance computer's arrest** (`laws.ARREST_ACCEL_G`, 0.25 g to 0.2 g, the provider's band).
  At 0.25 g the provider clipped the arrest, and the law's trim wound against a pitch the airplane
  was not flying. LVL from ATTX1's hand-over on ATTSIM1 rose to +334 fpm, past ATTLAW1's 300. At
  0.2 g it stays under 300 again. The cost: LVL from the -1,900 fpm dive loses 161 ft on ATTLAW1's
  stand-in (ATTX1: 146 at 0.5 g) and 249 ft on ATTSIM1, and ALT pressed at -1,000 fpm stops 45 ft
  past (35 at 0.25 g; ATTX1: 41). Two test bounds moved, to 170 ft and 50 ft, with that reason
  written beside them.
- **ATTSIM1's throttle** (`tests/sr22_model.py`). The thrust runs linearly from a negative idle
  thrust, fitted so the model's best glide is the SR22 POH's 8.8:1 (AERO, AER-9204), to the fitted
  thrust at the recordings' 0.58. The line between is an assumption, because the recordings never
  moved the throttle. With zero-thrust idle the model glided at 14.4:1, which hid the next item.
- **`laws.rate_to_fly`** capped a `VS` target's rate at ALT's 1,000 fpm hold limit however far the
  limit was. At the POH's idle, holding 78 kt takes about 1,100 fpm, so the law flew 1,000 and the
  speed bled to 65 kt with nothing tripped (the idle test fails that way on the old function). The
  bound is now `|a - h| / tau`, uncapped, copied from ATTLAW2's #801, which fixes the same thing.

## Existing tests that changed at attitude level, and why

| Test | Was | Now, at attitude level |
|---|---|---|
| `test_monitors.py` AP LIMIT tests (hardover, heartbeat, inside the limit, CAS) | a hardover in ROL | a hardover toward a heading target. Away from the track held, the provider's lateral bound lets it go about 3 s before AP LIMIT (`test_a_hardover_turning_away_is_released_before_ap_limit`) |
| `WrongBars` (two tests) | FGCFD's "roll command 15 deg from the FD law's" | the attitude row's "bank N deg from its command": FGCFD's row is not judged on an attitude axis (9.11 item 4) |
| `CannotClimb` (two tests) | a VS mistrack | "Air data lost": its nose comes up and its rate never moves, which is a frozen static port to the provider's check |
| blocked pitot in a descent | the protection does not act | the same, and the provider's rate bound then lets go: the attitude-level law takes TAS from the same pitot as a gain and flies about -2,500 fpm for -1,000 (-4,168 on `dev`, with no pitch limit). A finding for ATTLAW2 |
| ROLLIN1's "no roll rate" baseline | the command steps to the limit | the provider's 10 deg/s slew holds the step |
| `test_a_new_altsel_during_the_capture_cancels_it` | steps 0.5 s | steps 0.6 s: the next 2 Hz send whatever its phase, which the provider's pitch slew moved |
