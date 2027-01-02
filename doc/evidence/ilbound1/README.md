# ILBOUND1: the box's own bounds, limits and attitude (AER-9634)

Backlog item ILBOUND1, built under ILOOP4 (fix-gateway#760) on Bill's ruling of 2027-01-01
(AER-9634): the box goes first, with `OWNATT` declared on the bench.

`box_conformance.txt` is the inner-loop conformance suite (`tests/inner_loop_conformance.py`)
on the box behind its netfix parent (`tests/conformance_rigs.py` `BoxRig`), on this branch. Each
line is `required outcome name | measured`. 75 checks; the required ones fail on three:

| Check | Measured | Wanted |
|---|---|---|
| bounds: a rate 1,100 fpm off: let go 10 s after the rate is 1,000 fpm off | 17.0 s | 10 +/- 1 s |
| the same, the other way | 11.7 s | 10 +/- 1 s |
| limits: a dive past the descent limit | -2,820 fpm | -2,800 or less steep |

**Why the rate cases miss** (traced on the branch before the core's lead was kept to normal flight; the release times did not change, 17.0 and 11.7 s both times). The suite's pitch law flies a
rate from the bus VS, which lags the airplane. The pitch follows at item 2's 0.2 g slew, so the
true VS swings past the law's rate (-2,092 fpm on -1,600) and back inside the 1,000 fpm band
(-1,486). The rate bound resets on that return, as written ("resets only once the rate is back
inside"), and is re-timed from there. The other way, the swing's return closes faster than
100 fpm/s, and the timer pauses for 1.7 s, also as written. The bound is the same code every
gateway-hosted provider runs; the box meets these cases later because its airframe's response is
a real one. Whether the rule, the check or the box should change is Safety and Compliance's.

Before ILBOUND1 (ILMON2's report, `doc/evidence/ilmon2/`): no bounds at all, the bank 40 deg on a
20 deg limit, the dive -2,913 fpm. Now: every bound trips; the bank is 23.3 deg (`ILROLL` 23.0)
on that limit; a 1 deg pitch step is flown at once.

Regenerate: the suite's box run prints these results through a throwaway test that calls
`suite.run(rigs.BoxRig())` and prints each result's name, outcome and measured values.

## The ILOOP4 kit, unpatched

`r4_standin_table.md`: side B of `doc/evidence/iloop4/` rehearsed on this branch against that kit's
stand-in X-Plane, with no declaration patched (the rehearsals before ILBOUND1 had to patch it in a
scratch copy). AP engaged at the guidance computer's default tier, and every step flew to
`FINISHED` with the bounds live and no bound tripped. A stand-in, low fidelity: it shows the
kit and the box, not X-Plane's SR22.
