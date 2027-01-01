# THR0a: FGCCI's descent after a level hold (AER-8692, fix-gateway#654)

The inner-loop sequence (`tests/sitl/inner_loop_sequence.py`) now holds `ALT`
for 60 s after its climb and descent, then descends at 500 fpm to 300 ft
below. Flown on the stand-in and twice on ArduPlane 4.7.2 SITL (the pinned
build) from this branch, 2026-12-22, in the agents' sandbox.

| Run | Verdict | Descent after the hold | Known |
|---|---|---|---|
| `standin/` | PASS, 36 checks | VS past -250 fpm, at 2700 ft, held | 0 |
| `sitl1/` | PASS, 35 checks | VS 0 fpm at 15 s; 1341 ft (not 1000) at 120 s | 2 |
| `sitl2/` | PASS, 35 checks | VS -3 fpm at 15 s; 1344 ft (not 1000) at 120 s | 2 |

The two known checks are the segment's airplane checks: `the airplane's VS
past -250 fpm` and `at 1000 ft within 50 ft`. Everything else passed,
including the descent straight after the climb.

`tecs_10s.txt` is ArduPlane's own TECS record every 10 s, from the SITL run's
dataflash log. In both runs `TEC3.I` (the throttle integrator) reaches its
limit, -0.500, at about 221 s, as the first descent ends, and stays there.
The throttle demand `th` sits at 0.00, and the height demand TECS flies
(`hdem`, 405.6 m and 406.4 m) never moves while the one it is given (`hin`)
ramps down to about 306 m. That is THR0's mechanism (AER-8617;
`doc/flight_guidance.md` 4.7).

The freeze also starts before the hold: at the end of the first descent
`hdem` stopped about 12 m above `hin`, so the 60 s hold sat 41-44 ft above
the altitude commanded. That is inside the hold check's 100 ft (the 7.2
window) and passes.

## Commands

From the repository root, on this branch:

```sh
python -m tests.sitl.run --inner-loop standin --out runs/standin
python -m tests.sitl.run --inner-loop sitl --instance 17 --out runs/sitl1
python3 doc/evidence/aer-8692-thr0a/tecs_extract.py runs/sitl1/sitl/sitl/logs/00000001.BIN
```

`summary.json` and `sequence.log` are copied from `runs/<run>/sitl/` (or
`standin/`) unchanged.
