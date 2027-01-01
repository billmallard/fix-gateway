# ROLLIN1: smooth roll-in and roll-out on autopilot turns (AER-8980, fix-gateway#719)

![HDG and NAV turns before and after](rollin1.png)

Blue is dev at da7b71a8, orange is this branch, and the dashed aqua line is this
branch with the flight plan engine's turn lead off (`roll_rate_dps: 0` in
`connections/flightplan.yaml`).

## What each panel shows

1. **HDG 90 deg right at 130 kt** on the stand-in inner loop, given
   ArduPlane's GUIDED heading law (0.87 deg of bank per degree of error, clamped
   to the limit sent; `GUIDED_P` 5000, ArduPilot fb773567) and the SR22's roll
   under SITL (30 deg/s). On dev the bank goes from level to the 19.7 deg limit
   in under a second. On the branch it takes 3.9 s at 5 deg/s, and the
   roll-out, ArduPlane's own capture, is unchanged.
2. **HDG +90 on ArduPlane 4.7.2 SITL's own plane model**: the CI harness
   (`tests/sitl`, `--sequence guidance --inner-loop sitl`). SITL's plane flies
   at 42 KTAS, so its standard-rate limit is only 6.7 deg. On dev, `ILROLL`
   (ArduPlane's `nav_roll`) steps the whole 6.8 deg at once, and the airplane
   rolls at 8.1 deg/s and overshoots to 7.9 deg. On the branch, `ILROLL` moves
   at most 1.5 deg per 0.2 s sample, and the airplane rolls at 5.5 deg/s. All
   56 checks pass on the branch, including the two new roll-rate checks
   (`sitl_branch_summary.txt`), and all 52 pass on dev (`sitl_dev_summary.txt`).
3. **NAV through the 90 deg left fly-by at 130 kt**, cross-track from the
   engine (the arc while it is flown), on the stand-in with ArduPlane's law.
4. **The same turn at 100 kt.**

## The turn lead: measured, and not what the scope expected

The scope says to move the fly-by turn start earlier, "so a slower roll does not
swing wide of the next leg". The branch does: by GS x bank / (2 x rate), the
lead a linear roll-in needs to join the arc. The measurements, worst
cross-track by leg, all three turns of `test_nav.route_two_turns`:

| TAS | dev | branch, no lead | branch |
|---|---|---|---|
| 100 kt | +0.018 / -0.019 | +0.035 / -0.036 (wide) | -0.013 / +0.010 |
| 110 kt | -0.036 / +0.018 | +0.013 / -0.024 (wide) | -0.054 / +0.023 |
| 130 kt | -0.142 / +0.066 | -0.107 / +0.031 | -0.149 / +0.076 |
| 150 kt | -0.257 / +0.171 | -0.207 / +0.099 | -0.251 / +0.159 |

Turn 1 is left, so in a left turn negative is inside the arc.

- The slower roll swings wide only where NAV's bank is close to the arc's
  15 deg (100 to 110 kt). There the lead cures it.
- From about 110 kt up, NAV already cuts inside the arc on dev. NAV banks at
  standard rate (19.7 deg at 130 kt, 22 deg at 150), steeper than the arc's
  15 deg, because its target at turn start is the next leg's course and the
  inner loop flies that at the full limit. The slower roll happens to offset
  part of that. The lead gives the offset back, so the branch is about where dev
  was.
- So the inside cut is the NAV law's, not this change's. Measured that way, the
  lead is right for any airplane that flies the arc's bank: a pilot on the
  needle, the FD, GPSS, or NAV once it banks for the arc.

## How it was made

```sh
# the stand-in runs (repo root of each worktree; the same script on both)
PYTHONPATH=.:src python3 doc/evidence/aer-8980-rollin1/standin_turns.py standin_dev.csv 0 100 110 130 150         # on dev
PYTHONPATH=.:src python3 doc/evidence/aer-8980-rollin1/standin_turns.py standin_branch.csv 5 100 110 130 150      # on the branch
PYTHONPATH=.:src python3 doc/evidence/aer-8980-rollin1/standin_turns.py standin_branch_nolead.csv 0 100 110 130 150
# ArduPlane SITL (fetches the pinned 4.7.2 build), on dev and on the branch
python3 -m tests.sitl.run --sequence guidance --inner-loop sitl --out sitl-<dev|branch>
# sitl_hdg_*.csv is keys.csv cut to the two HDG turns; then, in this directory:
python3 plot.py
```

## Not shown here

- **X-Plane's SR22 on the Beelink.** No sim window was open during this run.
  Bill's own flight on the bench is the last line of the definition of done.
- **NAV on ArduPlane SITL.** The SITL harness carries no position or flight
  plan, so NAV ran only on the stand-in, with ArduPlane's law.
