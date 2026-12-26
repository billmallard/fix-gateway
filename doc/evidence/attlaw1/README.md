# ATTLAW1: the vertical law holds the rate, and a large error settles

Backlog item ATTLAW1 (fix-gateway#772). ATTX1 (fix-gateway#771, `../attx1/`) flew the flight director's laws, untuned, as the autopilot's command through X-Plane's servos. This branch changes the laws and flies ATTX1's script again, unchanged, on the same aircraft and air start.

![ATTX1 (orange, dashed) against this branch (blue): LVL from a dive, VS +500, a 60 deg heading change, ALT pressed at -1,000 fpm](attlaw1_vs_attx1.png)

The figure is `plot_attlaw1.py ../attx1/flight f3 attlaw1_vs_attx1.png`, at its native scale.

## Setup

X-Plane 12, Cirrus SR22, ATTX1's `profile.yaml` (the air start 6 nm before RZS at 8,000 ft). Each flight was one xplane-bench external-controller session, submitted with the autopilot epic's any-time pass on 2026-12-26 in daytime. The throttle was not touched: the workstation's hardware axis held it at about 0.586, as in ATTX1. The difference from ATTX1 is where things ran. ATTX1 ran its gateway and the session on the X-Plane machine. Here `orchestrate.sh` submits and releases the session from the agent container, and the gateway and the flight run on the Beelink:

- `gateway.sh` runs this tree as a private gateway beside the bench's own fixgw: `xplane`, `guidance` and `xplane_inner` on, `compute` for the position select, nothing else that writes a flight key or opens a port the bench holds. netfix is on 127.0.0.1:3491, the `xplane` plugin on UDP 49032 (the session's `data_out`), with the bench's standing RREF block. The bench's fixgw was not restarted or reconfigured. The session was listed in `~/sitlbench/flythrough`, so the standing service stayed in its `attitude` position and the line was removed afterwards.
- `attlaw1_flight.py` flies `attx1_flight.Flight`'s steps unchanged, with `attprobe.Sim` as truth (its own RREF socket at 20 Hz). The bus is logged at 5 Hz.

| Run | Session | Tree | What it flew |
|---|---|---|---|
| `f1/` | `0aa6b4940ec6`, 19:32Z | `a3159d40` | The first law: a flight path PI on `VS` with an acceleration limit. The rate and the bank held; the LVL recovery still overshot |
| `f2/` | `f530e7a173dd`, 19:52Z | `6e7a0811` | The same law on `VPATH`, its trim gated at 1 deg of path error |
| `f3/` | `3fa02deba7af`, 20:17Z | `b34caef0` | This branch: the trim's error clamped to 1 deg instead of gated (AERO's review) |

All three ended `FINISHED`, with no `APMSG`, no `APMISTRK` and no guard trip.

## Results: f3 against ATTX1

`table_f3.md` (from `compare.py ../attx1/flight f3`); `table_f2.md` and `table_f1.md` are the earlier runs. f3 differs from f2 only in the `LVL` recovery: peak +14 fpm against f2's +65, and 188 ft lost against 176. Every other row is within 2 fpm, 3 ft or 0.3 s of f2.

| Step | ATTX1 (dev's law) | ATTLAW1, f3 (this branch) |
|---|---|---|
| `LVL` from about -2,000 fpm (truth) | peak +1,114 fpm, then -546; 146 ft lost | peak +14 fpm, then -20; 188 ft lost |
| `VS` -500, 15 to 40 s after the press | bus -488 (-492 to -480), 2.4% over; truth -514 | bus -496 (-499 to -494), 0.8%; truth -523 |
| `VS` +500, 15 to 40 s, IAS 154 to 146 | bus +487 (+482 to +490), 2.6% short; truth +442 | bus +491 (+489 to +493), 1.8% short; truth +444 |
| `VS` -1,000, 10 to 30 s, IAS 163 to 172 | bus -991 (-997 to -980), 0.9%; truth -1,045 | bus -1,000 (-1,005 to -996), 0.0%; truth -1,056 |
| 90% of the rate on the bus, from the press | 4.6 to 4.7 s, then +575 on a +500 | 9.7 to 10.4 s, no overshoot |
| capture at `ALTSEL`, both | began 95 ft out; `ALT` about 10.5 s later; 0 ft over | began 49 ft out; `ALT` 7.1 to 7.4 s later; 5 ft over |
| `HDG` +60 and -90, limit 25 | 26.7 and 26.8 deg at most | 24.5 and 24.5 deg at most |
| `ALT` pressed level | 18 ft low | 3 ft low |
| `ALT` pressed at -1,000 fpm | 38 ft low; still 9 ft low 15 s later | 38 ft low; back on the reference in 14 s |

### The same two cases on ATTSIM1's fitted SR22 (fix-gateway#778)

`tests/sr22_model.py`, the model fitted to ATTPROBE1 and ATTX1. Its `VS` is a 1 s lagged indicator, and it writes no `VPATH`, so this law flies it on `VS` alone. These are the two cases that were strict xfails in `test_attitude.py` before this branch took `dev`.

| Case | dev's law on the model | this branch on the model | X-Plane, f3 |
|---|---|---|---|
| `LVL` from ATTX1's hand-over (-9.4 deg, -1,946 fpm, 95 KIAS): peak climb after | +868 fpm, 76 ft lost | +40 fpm, 144 ft lost | +14 fpm, 188 ft lost |
| `HDG` through 60 deg at 170 KTAS, limit 25: most bank | 26.5 deg | 24.2 deg | 24.5 deg |

The model loses less height than X-Plane under both laws (76 against 146 ft on dev's, 144 against 188 on this branch's). Why is not established; the peak climb and the bank agree with X-Plane.

## What the flights showed

1. **ATTX1's "12% short" was mostly the measurement.** The bus `VS` the law flies on is X-Plane's indicated vertical speed, `sim/flightmodel/position/vh_ind_fpm`. Truth's is `local_vy`, the geometric rate. In both flights the indicator read 27 to 53 fpm above the geometric rate, the same way climbing and descending. On its own sensor, dev's law held +487 for +500, 2.6% short, not 12%. No pitch law can see the rest: it is the difference between the two measures. The selected rate is the indicator's, as on any autopilot's VS mode, so the table judges the rate on the bus and gives truth beside it.
2. **The indicator lags the airplane by about a second.** In f1's LVL recovery the airplane was level at 4.7 s while `VS` still read -753. A law closed on `VS` alone pulls past level for that second, which is most of ATTX1's +1,114 and f1's +870. f2 reads `VPATH`, the flight path X-Plane writes from its velocity, for the fast part of the law, and integrates the trim on `VS` only.
3. **The recovery is slower and loses about 40 ft more.** The rate wanted moves at 0.25 g in `LVL`; dev's law asked for a climb back to the press altitude at whatever the servos gave. 188 ft against 146 (f2: 176).
4. **A new rate takes about 10 s to reach 90%**, against 4.6 s, because it ramps at 0.1 g and the law expects a 2.5 s response. Dev's law got there sooner and overshot by 15%.
5. **The bank stays inside the limit.** X-Plane's inner loop says it flies about a tenth past a commanded bank (`BANK_OVERSHOOT`), and the law commands 25 / 1.1.
6. **The capture starts on X-Plane's own lag** (`CAPTURE_LAG_S` 3.0, so tau 6 s): 48 ft out at 500 fpm, not ArduPlane's 95.

## What was not tested

A hardware yoke, turbulence, NAV (its bank is limited the same way, to 13.6 deg at a 15 deg floor), the speed protection's bounds, a command loss in flight, an inertial source that writes no `VPATH` on X-Plane (the stand-in tests cover it), another aircraft, the Beelink's own gateway with the Tessera. ArduPlane is untouched: its law runs only beside it for the comparison, its trim following the airplane.

## Files

- `orchestrate.sh`, `push.sh`, `gateway.sh`, `attlaw1_flight.py`: the kit (see their headers).
- `compare.py`, `plot_attlaw1.py`: the table and the figure.
- `f1/`, `f2/`, `f3/`: `truth.jsonl.gz` (20 Hz, tagged with the step), `fix.jsonl.gz` (the bus), `steps.jsonl`, `flight.log`, `gateway.log`, `orch.log`, the session record and timeline. The script's own `climb_500` record has no rate in f2: its 90% check reads truth, which reached 444 of 500.

## Regenerate

```sh
cd doc/evidence/attlaw1
python3 compare.py ../attx1/flight f3 > table_f3.md
python3 plot_attlaw1.py ../attx1/flight f3 attlaw1_vs_attx1.png
# a flight, from the agent container, with the bench free:
KEY=<beelink key> sh push.sh
KEY=<beelink key> sh orchestrate.sh f4
```
