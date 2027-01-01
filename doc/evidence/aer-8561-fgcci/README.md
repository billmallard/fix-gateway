# FGCCI evidence (AER-8561, fix-gateway#620)

Local runs of the SITL harness (`tests/sitl/`, `python -m tests.sitl.run`) on the
agents' host, 2026-12-20. ArduPlane 4.7.2 official SITL (`tests/sitl/pins.json`),
its own `plane` model, behind the MAVLink plugin with `inner_loop: true` from
`dev` at 5db01c51. Each `summary.json` lists every check with its result and its
measured time.

| File | Run | Result |
|---|---|---|
| `pass_summary.json` | the committed harness: `inner_loop.parm` with `TECS_SINK_MIN 5`, the pilot's lever at 50% | PASS, 29 of 29 checks, 233 s. A second run gave the same, 233 s |
| `planted_ilroll_summary.json` | the same, with `ILROLL` written as `-nav_roll` in `src/fixgw/plugins/mavlink/inner_loop.py` | FAIL on exactly the four ILROLL checks: in the right turn `ILROLL` -20.0 with `ROLL` +19.76, in the left turn +20.0 with -19.68. Everything else passed |
| `stock_lever75_summary.json` | the first run: only `TECS_SPDWEIGHT 0`, the lever at 75% | FAIL on the descent: after VS +500 to 300 ft up, VS -500 never started (VS -7 fpm for 120 s, `ILPITCH` -3.85) |
| `tecs_descent_lever50_stock.csv` | ArduPlane's own dataflash `TECS` record, one row a second, from a run with only `TECS_SPDWEIGHT 0` and the lever at 50%, through the VS -500 descent | see below |

## Why the descent stopped: TECS's throttle demand, which drives nothing

The plugin sent the right targets: the VS ramp moved ArduPlane's altitude target
from 490.8 m to 399.9 m at 500 fpm, every `GUIDED_CHANGE_ALTITUDE` was ACKed
(434 of 434), and `NAV_CONTROLLER_OUTPUT.alt_error` put ArduPlane's target at the
limit. In the CSV, TECS's input height demand (`hin_m`) follows the ramp down to
390.4 m, but its internal demand (`hdem_m`) stops at 417.7 m from the moment its
throttle demand (`th`) reaches 0, and the airplane holds 417.7 m.

`AP_TECS.cpp` at fb773567, lines 1295-1302: while the throttle demand is clipped at
its minimum (or maximum), the height-demand input is held at its last value. In a
pitch-only install the throttle output is the pilot's pass-through
(`SERVO3_FUNCTION 1`), so this throttle demand moves nothing, but it still gates
every climb and descent. Its feed-forward (lines 755-765) is `TRIM_THROTTLE` plus
the demanded energy rate over `g * (TECS_CLMB_MAX + TECS_SINK_MIN)`: with the stock
2 m/s `TECS_SINK_MIN`, a 500 fpm descent (2.5 m/s) asks for less than idle at once.
At a 75% lever the airplane cruised at 27.7 m/s against TECS's 22.5 m/s speed
demand, so the demand sat at idle before any descent began.

Runs that did not pass, all with the lever at 50% unless stated: VS -500 / 300 ft
stopped 90 ft short; `THR_MIN -100` let that descent finish but the climb stopped
135 ft short (and at 75% the descent still never started); VS -300 / 300 ft
stopped 165 ft short; VS -500 / 200 ft stopped 65 ft short; at 55%, VS -300 never
started. `TECS_SINK_MIN` 5, 5 with `TECS_CLMB_MAX` 8, and 8 all passed 29 of 29.
The harness uses 5, the smallest change.

This is for THR0 (ArduPlane as a pitch-only inner loop with the pilot's throttle):
an installation would hit the same freeze on the airplane, and SITLAP1's sequence
climbs but never descends. The harness only needed a profile ArduPlane can fly.
