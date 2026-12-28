# ANORMSIGN1 evidence (AER-9261, fix-gateway#812)

ArduPilot SITL's `SCALED_IMU.zacc` reads about -1000 mG in level flight, and
the branch's mavlink plugin writes `ANORM` +1.0 g from it, read against
X-Plane's own normal load factor.

## The kit

| File | What it is |
|---|---|
| `probe.py` | The check: the tree's mavlink plugin, with `accel` on, on SITL's spare SERIAL2 (TCP 6163) beside the flight, into a private fixgw database. Every 0.2 s it logs the last raw `zacc` (mG), the private `ANORM`, and X-Plane's `g_nrml`, `theta` and `phi` over RREF. It writes `probe.csv`, `probe.log` and `summary.json` |
| `drive.py`, `orchestrate.sh`, `profile.yaml` | ATTSRC2's flight (`doc/evidence/aer-9061-attsrc2/`), unchanged but for the paths: ours engaged in HDG and ALT, three headings 90 deg apart. Here it only gives the probe level legs and turns. Its own pass lines are about `HEAD`, not this change. The profile keeps ATTSRC2's name, as flown |

**The bench's own bus cannot show this.** On the standing service the bench
gateway's MAVLink plugin is the inner loop only (every data option off), so
the bench bus's `ANORM` is never mavlink's. The probe runs the branch's `Mav`
class from a copy of the tree, `~/bench-scratch/AER-9261/tree`, so the bench
gateway stayed on `dev` and nothing was staged.

```sh
tar cf - src | ssh ... 'tar xf - -C ~/bench-scratch/AER-9261/tree'
scp -i <key> drive.py probe.py pyefis@10.110.10.241:bench-scratch/AER-9261/
ssh ... '~/pyefis-venv/bin/python ~/sitlbench/bin/sitlbench.py switch ours'
#   then wait for ~/sitlbench/status.json to read "position": "ours"
PROBE_S=200 DRIVE_ARGS="--throttle 0.55" KEY=<key> sh orchestrate.sh xp2
ssh ... '~/pyefis-venv/bin/python ~/sitlbench/bin/sitlbench.py switch attitude'
```

## `xp2/`: passed (session `802d4ff58c14`, 2026-12-28 16:13Z)

997 samples at 5 Hz with all three values fresh, by X-Plane's bank:

| bank | samples | `zacc` median | `ANORM` median | X-Plane `g_nrml` median | worst `ANORM - g_nrml` |
|---|---|---|---|---|---|
| under 2 deg | 379 | -1001 mG | +1.001 | 1.000 | 0.051 |
| 2-10 deg | 163 | -1005 mG | +1.005 | 1.004 | 0.024 |
| 10-20 deg | 105 | -1030 mG | +1.030 | 1.029 | 0.018 |
| 20-35 deg | 255 | -1079 mG | +1.079 | 1.079 | 0.021 |

Over the whole flight `ANORM` ran +0.772 to +1.86 and never read below zero;
the median of `ANORM - g_nrml` was 0.000. The three samples more than 0.03 g
apart were pitch transients (1.86 against 1.81), where a 5 Hz sample of one
stream and a 10 Hz RREF reply of the other fall a few tens of ms apart. On
`dev` the plugin writes `zacc / 1000`, so the same flight would have read
-1.001 g level. The probe ran only the branch.

SITL sent `SCALED_IMU` 1008 times on the spare port. `drive.py`'s three legs
passed on the `xplane` plugin's `HEAD` (above): they show the session flew
level legs and turns.

## `xp1-aborted/`: not flown (session `3eb7c4c7e8e5`)

The same kit, with `switch ours` and the whole flight inside one hold of the
Beelink bench lock. The standing service restarts fixgw under that same lock
itself, so its restart timed out after 300 s ("fixgw restart: exit 1" in
`sitlbench.journal`), the position stayed `attitude`, and the driver stopped
before release ("the standing service is not flying ours", `FAILED`). xp2 ran
the switch with no outer hold and waited for the position.
