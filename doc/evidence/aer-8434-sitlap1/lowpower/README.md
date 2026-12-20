# ALT hold with too little power, or none (AER-8434, Bill's question, 2026-12-20)

What the stage-1 guidance computer's inner loop does when the pilot's power is too
low to hold altitude. ArduPlane 4.7.2 SITL, its own `plane` model (a light model:
`AIRSPEED_MIN` 10 m/s), holding an altitude in GUIDED on pitch alone, the throttle a
pass-through of the pilot's lever (`SERVO3_FUNCTION 1`), as SITLAP1's bench run
configures it. After 20 s settled at 75%, the pilot pulls the lever to 15% or 0%.
One row a second: airspeed (m/s), pitch, ArduPlane's commanded pitch, metres below
the held altitude, ArduPlane's throttle demand, the throttle actually out.

    PYTHONPATH=<pymavlink 2.4.42> python3 lowpower.py <dir> <throttle %> [TECS_SPDWEIGHT]

| File | Lever | TECS_SPDWEIGHT | What happened |
|---|---|---|---|
| `alt_hold_thr15_spdw0.csv` | 15% | 0 (the bench run) | altitude held to 0 m; airspeed fell from 25 to 11.5 m/s and stayed, just above the 10 m/s minimum. No descent was given up. Throttle demand 100%, an output it does not have |
| `alt_hold_thr0_spdw0.csv` | 0% (engine out) | 0 | ArduPlane's own underspeed logic pitched down, but not to a glide: airspeed cycled 7.7 to 12.6 m/s (below the minimum each cycle), pitch +13 to -36 deg on a ~20 s cycle; 192 m lost in 85 s |
| `alt_hold_thr0_spdw1.csv` | 0% | 1 (ArduPlane's default) | the same cycle: 7.7 to 12.6 m/s, pitch +3 to -36 deg; 193 m in 85 s |

The guidance computer sees none of it as a speed problem: it has no speed input in
stage 1. Its response check flags the altitude hold more than 200 ft off for 5 s as a
mistrack, said on `APMSG`, and does not disengage. The X-Plane SR22 is not measured;
on the bench the xplane-bench guard pauses the session below 78 KIAS.
